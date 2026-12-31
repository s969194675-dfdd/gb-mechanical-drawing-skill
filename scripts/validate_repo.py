"""Zero-dependency repository validator (frontmatter, syntax, links, paths, deps, privacy, no-COM import)."""
from __future__ import annotations

import argparse
import ast
import importlib.util
import json
from pathlib import Path
import re
import sys
import tomllib
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[1]

IMPORT_TO_PKG = {
    "fitz": "pymupdf",
    "PIL": "pillow",
    "shapely": "shapely",
    "numpy": "numpy",
    "scipy": "scipy",
    "OCP": "cadquery-ocp-novtk",
    "pythoncom": "pywin32",
    "fontTools": "fonttools",
    "win32api": "pywin32",
    "win32com": "pywin32",
    "win32process": "pywin32",
}


def _unique_object_pairs(pairs):
    obj = {}
    for k, v in pairs:
        if k in obj:
            raise ValueError(f"duplicate JSON key: {k!r}")
        obj[k] = v
    return obj


def _pkg_name(spec: str) -> str:
    s = spec.split("#", 1)[0].split(";", 1)[0].strip()
    if not s:
        return ""
    return re.split(r"[<>=!~\[ ]", s, maxsplit=1)[0].strip().lower()


def _check_frontmatter(repo: Path) -> list[str]:
    issues: list[str] = []
    skill_md = repo / "SKILL.md"
    if not skill_md.is_file():
        return ["missing SKILL.md"]
    text = skill_md.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return ["SKILL.md missing leading YAML frontmatter ---"]
    parts = text.split("---", 2)
    if len(parts) < 3:
        return ["SKILL.md frontmatter not closed by ---"]
    fm = parts[1]
    name_m = re.search(r"(?m)^name:\s*(\S+)\s*$", fm)
    desc_m = re.search(r"(?ms)^description:\s*(?:>-\s*\n|\s*)(.+?)(?:\n[a-zA-Z_-]+:|\Z)", fm)
    if not name_m or name_m.group(1) != "gb-mechanical-drawing":
        issues.append("SKILL.md frontmatter name must be 'gb-mechanical-drawing'")
    desc = " ".join(line.strip() for line in desc_m.group(1).splitlines()) if desc_m else ""
    if len(desc) < 40:
        issues.append(f"SKILL.md frontmatter description too short ({len(desc)} chars)")
    return issues


def _check_syntax_and_json(repo: Path) -> list[str]:
    issues: list[str] = []
    for p in sorted((repo / "scripts").glob("*.py")):
        try:
            ast.parse(p.read_text(encoding="utf-8"), filename=str(p))
        except SyntaxError as exc:
            issues.append(f"Python syntax error in {p.relative_to(repo).as_posix()}: {exc}")
    for dname in ("references", "examples"):
        base = repo / dname
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*.json")):
            try:
                json.loads(p.read_text(encoding="utf-8"), object_pairs_hook=_unique_object_pairs)
            except (ValueError, json.JSONDecodeError) as exc:
                issues.append(f"JSON error in {p.relative_to(repo).as_posix()}: {exc}")
    toml_path = repo / "pyproject.toml"
    try:
        tomllib.loads(toml_path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        issues.append(f"TOML error in pyproject.toml: {exc}")
    return issues


def _check_links_and_refs(repo: Path) -> list[str]:
    issues: list[str] = []
    scripts = {p.name for p in (repo / "scripts").glob("*.py")}
    md_files = [repo / "SKILL.md", repo / "README.md"] + sorted((repo / "references").glob("*.md"))
    link_re = re.compile(r"!\[[^\]]*\]\(([^)]+)\)|\[[^\]]*\]\(([^)]+)\)")
    for f in md_files:
        text = f.read_text(encoding="utf-8")
        for i, line in enumerate(text.splitlines(), 1):
            for m in link_re.finditer(line):
                target = (m.group(1) or m.group(2)).strip()
                if target.startswith(("http://", "https://", "mailto:", "#")):
                    continue
                tp = target.split("#", 1)[0]
                if tp and not (f.parent / tp).resolve().exists():
                    issues.append(f"Broken link {f.relative_to(repo).as_posix()}:L{i} -> {target}")
    for f in (repo / "SKILL.md", repo / "README.md"):
        refs = sorted(set(re.findall(r"\b[a-z_][a-z0-9_]*\.py\b", f.read_text(encoding="utf-8"))))
        for r in refs:
            if r not in scripts:
                issues.append(f"Missing script referenced in {f.name}: {r}")
    return issues


def _check_skill_paths(repo: Path) -> list[str]:
    issues: list[str] = []
    bad_re = re.compile(
        r'\$s\s*=\s*["\']\.(?:["\']|/)|\$skill\s*=\s*["\']\.["\']|'
        r'\$src\s*=\s*["\']scripts["\']|\$s\s*=\s*["\']scripts["\']|'
        r'\$tests\s*=\s*["\']scripts/|python\s+(?:-B\s+)?scripts/'
    )
    for f in [repo / "SKILL.md"] + sorted((repo / "references").glob("*.md")):
        for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            if bad_re.search(line):
                issues.append(
                    f"Relative repo-root path assumption {f.relative_to(repo).as_posix()}:L{i}: {line.strip()}"
                )
    return issues


def _check_dependencies(repo: Path) -> list[str]:
    issues: list[str] = []
    scripts_dir = repo / "scripts"
    stdlib = set(sys.stdlib_module_names)
    local_stems = {p.stem for p in scripts_dir.glob("*.py")}
    discovered_pkgs: set[str] = set()
    for p in sorted(scripts_dir.glob("*.py")):
        tree = ast.parse(p.read_text(encoding="utf-8"), filename=str(p))
        for node in ast.walk(tree):
            tops: list[str] = []
            if isinstance(node, ast.Import):
                tops.extend(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                tops.append(node.module.split(".")[0])
            for top in tops:
                if top in stdlib or top in local_stems:
                    continue
                if top not in IMPORT_TO_PKG:
                    issues.append(f"Unmapped third-party import '{top}' in {p.name}")
                else:
                    discovered_pkgs.add(IMPORT_TO_PKG[top])

    req_pkgs = {
        _pkg_name(line)
        for line in (repo / "requirements.txt").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    }
    toml = tomllib.loads((repo / "pyproject.toml").read_text(encoding="utf-8"))
    proj_deps = {_pkg_name(s) for s in toml.get("project", {}).get("dependencies", [])}
    opt_deps = {
        _pkg_name(s)
        for grp in toml.get("project", {}).get("optional-dependencies", {}).values()
        for s in grp
    }
    all_declared = proj_deps | opt_deps
    for pkg in sorted(discovered_pkgs):
        if pkg not in all_declared:
            issues.append(f"Imported package '{pkg}' missing from pyproject.toml")
    for pkg in sorted(proj_deps):
        if pkg not in req_pkgs:
            issues.append(f"Core package '{pkg}' in pyproject.toml missing from requirements.txt")
    for pkg in sorted(req_pkgs):
        if pkg and pkg not in proj_deps:
            issues.append(f"Package '{pkg}' in requirements.txt missing from pyproject.toml dependencies")
    return issues


def _check_hygiene_and_privacy(repo: Path) -> list[str]:
    issues: list[str] = []
    banned_suffixes = {".pyc", ".pyo", ".bak", ".dwl", ".dwl2"}
    for p in sorted(repo.rglob("*")):
        rel_parts = p.relative_to(repo).parts
        if ".git" in rel_parts:
            continue
        if p.name == "__pycache__":
            issues.append(f"Stray cache dir: {p.relative_to(repo).as_posix()}")
        elif p.is_file() and p.suffix.lower() in banned_suffixes:
            issues.append(f"Stray artifact file: {p.relative_to(repo).as_posix()}")

    # Build tokens indirectly so validator doesn't self-match
    legacy_words = ("CD" + "IO", "黄豆" + "筛选机", "工作" + "资料", "outputs/" + "历史版本")
    pat = re.compile(
        r"E:\\CAXACAD|C:\\Users|/Users/|/home/|"
        r"AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9]{20,}|PRIVATE KEY|"
        + "|".join(re.escape(w) for w in legacy_words)
    )
    text_exts = {".py", ".md", ".json", ".toml", ".txt", ".yml", ".yaml", ".sh"}
    skip_files = {"scripts/validate_repo.py"}
    for p in sorted(repo.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(repo).as_posix()
        if rel.startswith(".git/") or rel in skip_files:
            continue
        if p.suffix.lower() not in text_exts and p.name not in (".gitignore", ".gitattributes"):
            continue
        text = p.read_text(encoding="utf-8", errors="ignore")
        for i, line in enumerate(text.splitlines(), 1):
            m = pat.search(line)
            if m:
                issues.append(f"Privacy/path hit in {rel}:L{i} ({m.group(0)})")
    return issues


def _check_no_com_import(repo: Path) -> list[str]:
    engine_path = repo / "scripts" / "gb_cad_engine.py"
    spec = importlib.util.spec_from_file_location("gb_cad_engine_validate_nocom", engine_path)
    if spec is None or spec.loader is None:
        return ["Could not load gb_cad_engine.py spec"]
    mod = importlib.util.module_from_spec(spec)
    try:
        with patch.dict(sys.modules, {"pythoncom": None, "win32com": None, "win32com.client": None}):
            spec.loader.exec_module(mod)
        out = mod.sanitize_gb_text("Ø10")
        if not out:
            return ["sanitize_gb_text returned empty output"]
    except Exception as exc:
        return [f"gb_cad_engine failed to import without pywin32: {type(exc).__name__}: {exc}"]
    return []


def validate(repo: Path = REPO_ROOT) -> dict:
    checks = {
        "frontmatter": _check_frontmatter(repo),
        "syntax_and_json": _check_syntax_and_json(repo),
        "links_and_script_refs": _check_links_and_refs(repo),
        "skill_path_conventions": _check_skill_paths(repo),
        "dependencies_alignment": _check_dependencies(repo),
        "hygiene_and_privacy": _check_hygiene_and_privacy(repo),
        "no_com_import_smoke": _check_no_com_import(repo),
    }
    failures = [f"[{name}] {msg}" for name, errs in checks.items() for msg in errs]
    return {
        "passed": not failures,
        "checks": {k: {"passed": not v, "issues": v} for k, v in checks.items()},
        "failures": failures,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--json", action="store_true", help="Print full JSON report")
    args = ap.parse_args(argv)
    result = validate(REPO_ROOT)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        for name, info in result["checks"].items():
            tag = "PASS" if info["passed"] else "FAIL"
            print(f"{tag} {name} ({len(info['issues'])} issues)")
            for msg in info["issues"]:
                print(f"  - {msg}")
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
