"""CAXA CAD bridge for AutoCAD -> CAXA DWG review & GB/T font synchronization.

Usage:
  python caxa_bridge.py status [--caxa-exe PATH] [--autocad-fonts DIR]
  python caxa_bridge.py sync-fonts [--caxa-exe PATH] [--autocad-fonts DIR]
  python caxa_bridge.py open <path/to/drawing.dwg> [--caxa-exe PATH]

Environment variables:
  CAXA_EXE          Explicit path to CDRAFT_Plus.exe
  AUTOCAD_FONT_DIR  Explicit path to AutoCAD Fonts directory
"""
from __future__ import annotations

import argparse
import json
import hashlib
import os
import shutil
import subprocess
from pathlib import Path

REQUIRED_SHX_FONTS = ("gbenor.shx", "gbcbig.shx", "isocp.shx")

CAXA_EXE_CANDIDATES = (
    Path(r"C:\Program Files\CAXA\CAXA CAD\2026 Plus\bin\CDRAFT_Plus.exe"),
    Path(r"C:\Program Files\CAXA\CAXA CAD\2025 Plus\bin\CDRAFT_Plus.exe"),
    Path(r"C:\Program Files\CAXA\CAXA CAD\2024 Plus\bin\CDRAFT_Plus.exe"),
)

AUTOCAD_FONT_CANDIDATES = (
    Path(r"C:\Program Files\Autodesk\AutoCAD 2026\Fonts"),
    Path(r"C:\Program Files\Autodesk\AutoCAD 2025\Fonts"),
    Path(r"C:\Program Files\Autodesk\AutoCAD 2024\Fonts"),
)


def find_caxa_install(exe_override: Path | None = None) -> dict:
    """Locate CAXA CAD executable and Font directory.

    When exe_override is explicitly supplied (and does not exist), this returns
    found=False without falling back to default installation paths.
    """
    exe = None
    if exe_override is not None:
        exe = exe_override if Path(exe_override).is_file() else None
    else:
        env_exe = os.environ.get("CAXA_EXE", "").strip()
        if env_exe:
            cand = Path(env_exe)
            exe = cand if cand.is_file() else None
        else:
            for cand in CAXA_EXE_CANDIDATES:
                if cand.is_file():
                    exe = cand
                    break
    if exe is None:
        return {"found": False, "exe": None, "font_dir": None}
    root = exe.parent.parent
    font_dir = None
    for sub in (
        root / "bin" / "CAXADraft" / "Font",
        root / "Fonts",
        root / "Userfont",
    ):
        if sub.is_dir():
            font_dir = sub
            break
    return {"found": True, "exe": str(exe), "root": str(root), "font_dir": str(font_dir) if font_dir else None}


def find_autocad_fonts(font_dir_override: Path | None = None) -> Path | None:
    if font_dir_override is not None:
        p = Path(font_dir_override)
        return p if p.is_dir() and (p / "gbenor.shx").is_file() else None
    env_dir = os.environ.get("AUTOCAD_FONT_DIR", "").strip()
    if env_dir:
        p = Path(env_dir)
        return p if p.is_dir() and (p / "gbenor.shx").is_file() else None
    for cand in AUTOCAD_FONT_CANDIDATES:
        if cand.is_dir() and (cand / "gbenor.shx").is_file():
            return cand
    return None


def check_caxa_env(exe_override: Path | None = None, font_dir_override: Path | None = None) -> dict:
    # Status can discover nonstandard paths. Never expand implicit launch/copy targets.
    from cad_environment import discover
    auto_fonts = font_dir_override is None and not os.environ.get("AUTOCAD_FONT_DIR", "").strip()
    if exe_override is None or auto_fonts:
        apps = discover()["applications"]
    if exe_override is None:
        exe = apps["caxa"]["exe"]
        info = find_caxa_install(Path(exe)) if exe else dict(found=False, exe=None, font_dir=None)
    else:
        info = find_caxa_install(exe_override)
    if auto_fonts:
        exe = apps["autocad"]["exe"]
        acad_fonts = find_autocad_fonts(Path(exe).parent / "Fonts") if exe else None
    else:
        acad_fonts = find_autocad_fonts(font_dir_override)
    return _font_status(info, acad_fonts)


def _font_status(info, acad_fonts):
    info["autocad_font_dir"] = str(acad_fonts) if acad_fonts else None
    font_status = {}
    caxa_fdir = Path(info["font_dir"]) if info.get("font_dir") else None
    for fn in REQUIRED_SHX_FONTS:
        font_status[fn] = {
            "in_caxa": bool(caxa_fdir and (caxa_fdir / fn).is_file()),
            "in_autocad": bool(acad_fonts and (acad_fonts / fn).is_file()),
        }
        record = font_status[fn]
        for key,base in (("caxa",caxa_fdir),("autocad",acad_fonts)):
            if record["in_"+key]:
                with (base/fn).open("rb") as stream:
                    record[key+"_sha256"] = hashlib.file_digest(stream,"sha256").hexdigest()
        record["identical"] = bool(record["in_caxa"] and record["in_autocad"] and
                                    record["caxa_sha256"]!=hashlib.sha256(b"").hexdigest() and
                                    record["caxa_sha256"]==record["autocad_sha256"])
    info["all_shx_identical"] = all(v["identical"] for v in font_status.values())
    info["fonts"] = font_status
    info["all_gbt_shx_ready_in_caxa"] = all(v["in_caxa"] for v in font_status.values())
    return info


def sync_fonts_to_caxa(exe_override: Path | None = None, font_dir_override: Path | None = None) -> dict:
    explicit = find_caxa_install(exe_override)
    original = find_autocad_fonts(font_dir_override)
    env = _font_status(explicit, original)
    if not env["found"] or not env["font_dir"]:
        return {"status": "error", "reason": "CAXA CAD font directory not found", "env": env}
    if not env["autocad_font_dir"]:
        return {"status": "error", "reason": "AutoCAD Fonts directory not found", "env": env}

    src_dir = Path(env["autocad_font_dir"])
    dst_dir = Path(env["font_dir"])
    copied, skipped, denied = [], [], []
    for fn in REQUIRED_SHX_FONTS:
        src = src_dir / fn
        dst = dst_dir / fn
        if dst.is_file():
            skipped.append(fn)
            continue
        if not src.is_file():
            continue
        try:
            shutil.copy2(src, dst)
            copied.append(fn)
        except PermissionError:
            denied.append(fn)

    res = {"copied": copied, "already_present": skipped, "permission_denied": denied, "dst_dir": str(dst_dir)}
    if denied:
        cmds = "; ".join(f'Copy-Item "{src_dir / fn}" "{dst_dir / fn}"' for fn in denied)
        res["status"] = "needs_admin_copy"
        res["admin_powershell_cmd"] = cmds
    else:
        res["status"] = "ok"
    return res


def open_in_caxa(dwg_path: Path, exe_override: Path | None = None) -> dict:
    env = find_caxa_install(exe_override)
    if not env["found"]:
        return {"status": "error", "reason": "CAXA CAD executable not found"}
    dwg = dwg_path.resolve()
    if not dwg.is_file():
        return {"status": "error", "reason": f"DWG not found: {dwg}"}
    proc = subprocess.Popen([env["exe"], str(dwg)])
    return {"status": "launched", "pid": proc.pid, "exe": env["exe"], "dwg": str(dwg)}


def main():
    ap = argparse.ArgumentParser(description="CAXA CAD bridge for GB/T drawing skill.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, help_text in (
        ("status", "Inspect CAXA CAD installation & GB/T SHX font sync status"),
        ("sync-fonts", "Copy AutoCAD gbenor.shx/gbcbig.shx/isocp.shx into CAXA Font dir"),
    ):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("--caxa-exe", type=Path, default=None, help="Explicit path to CDRAFT_Plus.exe")
        p.add_argument("--autocad-fonts", type=Path, default=None, help="Explicit AutoCAD Fonts directory")
    p_open = sub.add_parser("open", help="Open a DWG file in CAXA CAD")
    p_open.add_argument("dwg", type=Path)
    p_open.add_argument("--caxa-exe", type=Path, default=None, help="Explicit path to CDRAFT_Plus.exe")
    args = ap.parse_args()

    if args.cmd == "status":
        print(json.dumps(check_caxa_env(args.caxa_exe, args.autocad_fonts), ensure_ascii=False, indent=2))
    elif args.cmd == "sync-fonts":
        print(json.dumps(sync_fonts_to_caxa(args.caxa_exe, args.autocad_fonts), ensure_ascii=False, indent=2))
    elif args.cmd == "open":
        print(json.dumps(open_in_caxa(args.dwg, args.caxa_exe), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
