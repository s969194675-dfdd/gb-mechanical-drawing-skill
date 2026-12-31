"""Read-only L1/L2 checks. Header and cmap evidence cannot certify CAD rendering."""
import hashlib
import os
from pathlib import Path

from cad_environment import local, exists
from drawing_fonts import resolve

SAMPLE = "机械制图0123456789×±°"
SYMBOLS = "nvwx"
CATALOG = {"simfang.ttf": "FangSong", "simsun.ttc": "SimSun", "simhei.ttf": "SimHei",
           "simkai.ttf": "KaiTi", "gdt_____.ttf": "GDT", "isocp.shx": "",
           "gbenor.shx": "", "gbcbig.shx": ""}


def directories(env, extra=()):
    ac = env["applications"]["autocad"]
    exe = local(ac["exe"])
    system = local(os.environ.get("SystemRoot"))
    user = local(os.environ.get("LOCALAPPDATA"))
    roots = [p for p in (system/"Fonts" if system else None,
                         user/"Microsoft"/"Windows"/"Fonts" if user else None) if p]
    support = [local(d) for d in ac["support"]]
    if exe:
        support.append(exe.parent / "Fonts")
    requested = list(extra)
    if os.environ.get("AUTOCAD_FONT_DIR"):
        requested.append(os.environ["AUTOCAD_FONT_DIR"])
    paths = [local(d) for d in requested]
    invalid = [n for n, p in enumerate(paths) if not exists(p, True)]
    return roots, support, [p for p in paths if exists(p, True)], invalid


def faces(path, sample):
    from fontTools.ttLib import TTFont, TTCollection
    many = path.suffix.lower() == ".ttc"
    with (TTCollection(path, lazy=True) if many else TTFont(path, lazy=True)) as obj:
        result = []
        for face in (obj.fonts if many else [obj]):
            names = sorted({x.toUnicode() for x in face["name"].names if x.nameID in (1, 16)})
            cmap = face.getBestCmap() or {}
            missing = sorted({x for x in sample if not cmap.get(ord(x))
                              or cmap[ord(x)] == ".notdef"})
            result.append(dict(families=names, missing=missing))
        return result


def inspect_file(path, family="", big=False, sample=SAMPLE):
    if path.suffix.lower() == ".shx":
        with path.open("rb") as stream:
            header = stream.read(32)
        kinds = (b"bigfont",) if big else (b"unifont", b"shapes")
        if not any(header.startswith(b"AutoCAD-86 "+kind+b" ") for kind in kinds):
            return "SHX_ROLE_OR_HEADER", {}
        if b"\x1a" not in header or path.stat().st_size < 64:
            return "DAMAGED", {}
        return "HEADER_ONLY", {"glyphs": "UNVERIFIED"}
    if path.suffix.lower() not in (".ttf", ".ttc"):
        return "UNSUPPORTED", {}
    try:
        info = faces(path, sample)
    except ImportError:
        return "NO_FONTTOOLS", {}
    except Exception as exc:
        return "DAMAGED", {"error": type(exc).__name__}
    matches = [x for x in info if family.casefold() in {n.casefold() for n in x["families"]}]
    evidence = dict(faces=info, sample=sample)
    if not matches:
        return "FAMILY_MISMATCH", evidence
    if len(matches) != 1:
        return "FACE_CONFLICT", evidence
    return ("MISSING_GLYPHS" if matches[0]["missing"] else "CMAP_ONLY"), evidence


def resource(name, dirs, extra=(), *, family="", big=False, sample=SAMPLE):
    record = dict(file=name, family=family, L1="NOT_FOUND", L2="UNVERIFIED",
                  L3="UNVERIFIED", L4="UNVERIFIED", paths=[])
    paths = {}
    try:
        for folder in dict.fromkeys([*dirs, *extra]):
            if not folder:
                continue
            path = folder/name
            try:
                size = path.stat().st_size
            except (FileNotFoundError, NotADirectoryError):
                continue
            if not path.is_file() or size > 128*1024*1024:
                return dict(record, reason="INVALID_FILE")
            with path.open("rb") as stream:
                paths[path] = hashlib.file_digest(stream, "sha256").hexdigest()
        if not paths:
            return dict(record, reason="MISSING")
        record.update(L1="DETECTED", paths=list(map(str, paths)))
        if len(set(paths.values())) > 1:
            return dict(record, reason="NAME_CONFLICT")
        p = next(iter(paths))
        status, proof = inspect_file(p, family, big, sample)
        record.update(L2=status, sha256=paths[p], evidence=proof)
        if p.parent not in dirs:
            return dict(record, reason="OUTSIDE_SEARCH_PATH")
        return dict(record, reason=status)
    except (OSError, ValueError) as exc:
        return dict(record, reason="UNREADABLE", error=type(exc).__name__)


def inventory(env, profile, *, extra=(), exchange=False, catalog=False, text=""):
    spec = resolve(profile)
    roots, support, other, invalid = directories(env, extra)
    def item(name, family="", *, big=False):
        shx = name.endswith(".shx")
        return resource(name, support if shx else roots, other, family=family, big=big,
                        sample=SYMBOLS if family == "GDT" else SAMPLE+text)
    required = [item(spec.primary, spec.family)]
    if spec.big:
        required.append(item(spec.big, big=True))
    gdt = item("gdt_____.ttf", "GDT")
    if not spec.big:
        required.append(gdt)
    result = dict(invalid_directories=invalid, required=required, engineering=gdt,
                  binding="UNVERIFIED", printed="UNVERIFIED")
    if catalog:
        result["catalog"] = [item(k, v, big=k == "gbcbig.shx") for k, v in CATALOG.items()]
    if exchange and spec.big:
        folders = [local(d) for d in env["applications"]["caxa"]["fonts"]]
        result["exchange"] = []
        for src in required:
            dest = resource(src["file"], folders, big=src["file"] == spec.big)
            dest["same_bytes"] = bool(src.get("sha256") and src["sha256"] == dest.get("sha256"))
            result["exchange"].append(dest)
    return result
