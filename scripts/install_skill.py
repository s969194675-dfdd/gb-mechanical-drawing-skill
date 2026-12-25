"""Cross-platform zero-dependency installer for gb-mechanical-drawing-skill."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import sys
import tempfile
import tomllib

REPO_ROOT = Path(__file__).resolve().parents[1]
SKILL_NAME = "gb-mechanical-drawing"
MANIFEST_NAME = ".skill-install-manifest.json"
TOP_FILES = ("SKILL.md", "README.md", "README_EN.md", "CHANGELOG.md", "LICENSE", "requirements.txt", "pyproject.toml")
TOP_DIRS = ("references", "scripts", "examples")
SKIP_NAMES = {"__pycache__", ".DS_Store", "Thumbs.db", ".git", ".github"}
SKIP_SUFFIXES = {".pyc", ".pyo", ".bak", ".dwl", ".dwl2"}


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _read_version(repo_root: Path) -> str:
    toml_path = repo_root / "pyproject.toml"
    if toml_path.is_file():
        data = tomllib.loads(toml_path.read_text(encoding="utf-8"))
        return str(data.get("project", {}).get("version", "0.0.0"))
    return "0.0.0"


def resolve_target(target: str | None, project: Path | None, dest: Path | None) -> Path:
    if dest is not None:
        return dest.expanduser()
    if target is None:
        raise ValueError("Provide either --target or --dest.")
    home = Path.home()
    user_map = {
        "codex": home / ".codex" / "skills" / SKILL_NAME,
        "claude-user": home / ".claude" / "skills" / SKILL_NAME,
        "antigravity-user": home / ".gemini" / "antigravity" / "skills" / SKILL_NAME,
    }
    if target in user_map:
        return user_map[target]
    if project is None:
        raise ValueError(f"--target {target} requires --project <dir>.")
    proj = project.expanduser().resolve()
    proj_map = {
        "codex-project": proj / ".codex" / "skills" / SKILL_NAME,
        "claude-project": proj / ".claude" / "skills" / SKILL_NAME,
        "antigravity-project": proj / ".agents" / "skills" / SKILL_NAME,
    }
    if target not in proj_map:
        raise ValueError(f"Unknown target: {target}")
    return proj_map[target]


def _validate_dest(dest: Path, repo_root: Path = REPO_ROOT) -> Path:
    # Keep final path component un-followed if it is a symlink
    parent_resolved = dest.parent.resolve()
    normalized = parent_resolved / dest.name
    repo_resolved = repo_root.resolve()
    home_resolved = Path.home().resolve()
    if normalized == normalized.parent:
        raise ValueError(f"Refusing to operate on filesystem root: {normalized}")
    if normalized == home_resolved:
        raise ValueError(f"Refusing to operate on home directory: {normalized}")
    if normalized == repo_resolved:
        raise ValueError(f"Refusing to install into repository root: {normalized}")
    if repo_resolved in normalized.parents:
        raise ValueError(f"Refusing to install inside repository tree: {normalized}")
    if normalized in repo_resolved.parents:
        raise ValueError(f"Refusing to operate on parent of repository: {normalized}")
    return normalized


def collect_files(
    repo_root: Path = REPO_ROOT, *, minimal: bool = False, with_assets: bool | None = None
) -> list[Path]:
    include_assets = (not minimal) if with_assets is None else bool(with_assets)
    files: list[Path] = []
    for name in TOP_FILES:
        p = repo_root / name
        if p.is_file():
            files.append(p)
    dirs = list(TOP_DIRS) + (["assets"] if include_assets else [])
    for dname in dirs:
        base = repo_root / dname
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*")):
            if not p.is_file():
                continue
            rel_parts = p.relative_to(repo_root).parts
            if any(part in SKIP_NAMES for part in rel_parts):
                continue
            if p.suffix.lower() in SKIP_SUFFIXES:
                continue
            if minimal and dname == "scripts":
                if p.name.startswith("regression_") or p.name == "_synthetic_fixtures.py":
                    continue
            files.append(p)
    return sorted(files, key=lambda x: x.relative_to(repo_root).as_posix())


def _prune_empty_dirs(root: Path) -> None:
    if not root.exists():
        return
    for p in sorted(root.rglob("*"), key=lambda x: len(x.parts), reverse=True):
        if p.is_dir():
            try:
                p.rmdir()
            except OSError:
                pass
    try:
        root.rmdir()
    except OSError:
        pass


def uninstall_skill(dest: Path, *, dry_run: bool = False, repo_root: Path = REPO_ROOT) -> dict:
    dest = _validate_dest(dest, repo_root)
    if not dest.exists() and not dest.is_symlink():
        return {"action": "uninstall", "status": "ABSENT", "dest": str(dest), "removed": 0}
    if dest.is_symlink():
        target = dest.resolve()
        if target != repo_root.resolve():
            raise ValueError(f"Refusing to remove symlink pointing elsewhere: {dest} -> {target}")
        if not dry_run:
            dest.unlink()
        return {"action": "uninstall", "status": "DRY_RUN" if dry_run else "REMOVED_SYMLINK", "dest": str(dest), "removed": 1}

    manifest_path = dest / MANIFEST_NAME
    if not manifest_path.is_file():
        raise ValueError(f"Refusing to uninstall unmanaged directory (missing {MANIFEST_NAME}): {dest}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    managed = list(manifest.get("files", {}).keys())
    if dry_run:
        return {"action": "uninstall", "status": "DRY_RUN", "dest": str(dest), "removed": len(managed) + 1}

    removed = 0
    for rel in managed:
        p = (dest / rel).resolve()
        if dest.resolve() not in p.parents:
            continue
        if p.is_file() or p.is_symlink():
            p.unlink()
            removed += 1
    manifest_path.unlink()
    removed += 1
    _prune_empty_dirs(dest)
    return {"action": "uninstall", "status": "REMOVED", "dest": str(dest), "removed": removed}


def install_skill(
    dest: Path,
    *,
    mode: str = "copy",
    minimal: bool = False,
    with_assets: bool | None = None,
    dry_run: bool = False,
    force: bool = False,
    repo_root: Path = REPO_ROOT,
) -> dict:
    include_assets = (not minimal) if with_assets is None else bool(with_assets)
    dest = _validate_dest(dest, repo_root)
    files = collect_files(repo_root, minimal=minimal, with_assets=include_assets)
    total_bytes = sum(p.stat().st_size for p in files)
    exists = dest.exists() or dest.is_symlink()

    if dry_run:
        return {
            "action": "install",
            "status": "DRY_RUN",
            "dest": str(dest),
            "mode": mode,
            "minimal": minimal,
            "with_assets": include_assets,
            "files_count": len(files),
            "total_bytes": total_bytes,
            "would_overwrite": exists,
        }

    if mode == "symlink":
        if exists:
            if not force:
                raise ValueError(f"Destination exists ({dest}); pass --force to replace symlink.")
            if not dest.is_symlink():
                raise ValueError(f"Refusing to replace real directory with symlink: {dest}")
            dest.unlink()
        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.symlink(repo_root.resolve(), dest, target_is_directory=True)
        except OSError as exc:
            raise RuntimeError(
                f"Symlink failed ({exc}). On Windows enable Developer Mode or use --mode copy."
            ) from exc
        return {
            "action": "install",
            "status": "INSTALLED_SYMLINK",
            "dest": str(dest),
            "mode": "symlink",
            "files_count": len(files),
            "total_bytes": total_bytes,
        }

    if dest.is_symlink():
        raise ValueError(f"Refusing to copy over existing symlink: {dest}")
    if exists and any(dest.iterdir()) and not force:
        raise ValueError(f"Destination exists ({dest}); pass --force to upgrade/overwrite.")

    dest.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".gb-skill-stage-", dir=dest.parent))
    try:
        hashes: dict[str, str] = {}
        for src in files:
            rel = src.relative_to(repo_root).as_posix()
            dst = stage / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            if rel == "README.md" and (minimal or not include_assets):
                # Keep copied documentation honest without weakening the link checker.
                text = dst.read_text(encoding="utf-8")
                if not include_assets:
                    text = re.sub(r"!\[([^\]]+)\]\(assets/[^)]+\)", r"\1（完整安装提供预览）", text)
                if minimal:
                    text = text.replace("_synthetic_fixtures.py", "合成回归生成器（完整版）")
                    text = "> 精简安装保留训练数据。运行回归测试请使用完整安装。\n\n" + text
                dst.write_text(text, encoding="utf-8", newline="\n")
            hashes[rel] = _sha256(dst)
        if not (stage / "SKILL.md").is_file():
            raise RuntimeError("Staging verification failed: SKILL.md missing.")
        manifest = {
            "schema": 1,
            "name": SKILL_NAME,
            "version": _read_version(repo_root),
            "installed_at": datetime.now(timezone.utc).isoformat(),
            "mode": "copy",
            "minimal": minimal,
            "with_assets": include_assets,
            "files": hashes,
        }
        (stage / MANIFEST_NAME).write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

        if dest.exists():
            old_manifest = dest / MANIFEST_NAME
            if old_manifest.is_file():
                uninstall_skill(dest, dry_run=False, repo_root=repo_root)
            else:
                shutil.rmtree(dest)

        if not dest.exists():
            stage.rename(dest)
        else:
            # Preserved unmanaged user files inside dest; move staged files alongside them
            for item in stage.rglob("*"):
                rel = item.relative_to(stage)
                target = dest / rel
                if item.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(item), str(target))
    finally:
        if stage.exists():
            shutil.rmtree(stage, ignore_errors=True)

    return {
        "action": "install",
        "status": "INSTALLED",
        "dest": str(dest),
        "mode": "copy",
        "minimal": minimal,
        "with_assets": include_assets,
        "files_count": len(files),
        "total_bytes": total_bytes,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    where = ap.add_mutually_exclusive_group(required=True)
    where.add_argument(
        "--target",
        choices=[
            "codex",
            "codex-project",
            "claude-user",
            "claude-project",
            "antigravity-user",
            "antigravity-project",
        ],
    )
    where.add_argument("--dest", type=Path, help="Explicit installation directory")
    ap.add_argument("--project", type=Path, help="Project root (required for *-project targets)")
    ap.add_argument("--mode", choices=["copy", "symlink"], default="copy")
    ap.add_argument("--minimal", action="store_true", help="Omit regression scripts and synthetic generator; keep training JSON. Preview assets are off by default.")
    assets_grp = ap.add_mutually_exclusive_group()
    assets_grp.add_argument("--with-assets", action="store_true", help="Include assets/ preview images")
    assets_grp.add_argument("--no-assets", action="store_true", help="Exclude assets/ preview images")
    ap.add_argument("--dry-run", action="store_true", help="Show plan without writing anything")
    ap.add_argument("--force", action="store_true", help="Overwrite/upgrade an existing installation")
    ap.add_argument("--uninstall", action="store_true", help="Remove only manifest-managed files")
    ap.add_argument("--json", action="store_true", help="Emit JSON output")
    args = ap.parse_args(argv)

    with_assets: bool | None = None
    if args.with_assets:
        with_assets = True
    elif args.no_assets:
        with_assets = False

    try:
        dest = resolve_target(args.target, args.project, args.dest)
        if args.uninstall:
            result = uninstall_skill(dest, dry_run=args.dry_run)
        else:
            result = install_skill(
                dest,
                mode=args.mode,
                minimal=args.minimal,
                with_assets=with_assets,
                dry_run=args.dry_run,
                force=args.force,
            )
    except (ValueError, RuntimeError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"{result['action']} [{result['status']}]: {result['dest']}")
        if "files_count" in result:
            print(
                f"  mode={result['mode']} files={result['files_count']} "
                f"bytes={result['total_bytes']:,}"
            )
        if "removed" in result:
            print(f"  removed={result['removed']}")
        if result["status"] in ("INSTALLED", "INSTALLED_SYMLINK"):
            print("  PowerShell: $env:GB_SKILL_DIR = '" + result["dest"] + "'")
            print("  bash:       export GB_SKILL_DIR='" + result["dest"] + "'")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
