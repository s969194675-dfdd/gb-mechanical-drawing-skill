"""Local, read-only discovery. No automation, registry writes or drawing reads."""
from importlib.util import find_spec
import os
from pathlib import Path
import re
import sys

PROGRAMS = {"autocad": ("acad.exe",), "solidworks": ("sldworks.exe",),
            "caxa": ("cdraft_plus.exe", "cdraft.exe")}
BASE = ("fitz", "shapely", "PIL", "numpy", "scipy")
COM = ("win32com", "pythoncom", "win32process")
AUTOCAD_PROGIDS = ("AutoCAD.Application.25.1", "AutoCAD.Application.25.0",
                   "AutoCAD.Application.24.3", "AutoCAD.Application")


def local(value):
    """Reject relative, UNC and device paths. Do not probe network shares."""
    if not value or not isinstance(value, (str, Path)) or "\0" in str(value):
        return None
    p = Path(os.path.expandvars(str(value)))
    if not p.is_absolute() or str(p).startswith(("\\\\", "//")):
        return None
    if os.name == "nt":
        import ctypes
        if ctypes.windll.kernel32.GetDriveTypeW(p.anchor) not in (2, 3, 6):
            return None
    return p


def exists(path, directory=False):
    try:
        return bool(path and (path.is_dir() if directory else path.is_file()))
    except (OSError, ValueError):
        return False


def _executable(value):
    """Use the actual local file for comparison, never a guessed fallback."""
    path = local(value)
    if not exists(path):
        return None
    try:
        return local(path.resolve(strict=True))
    except (OSError, RuntimeError, ValueError):
        return None


def _registry(wanted, warnings):
    import winreg as reg
    machine, user = reg.HKEY_LOCAL_MACHINE, reg.HKEY_CURRENT_USER
    programs, servers, supports = [], {}, {}

    def read(root, key, name="", *, children=False):
        try:
            with reg.OpenKey(root, key) as handle:
                if children:
                    return [reg.EnumKey(handle, i) for i in range(reg.QueryInfoKey(handle)[0])]
                value = reg.QueryValueEx(handle, name)[0]
                return value if isinstance(value, str) else ""
        except FileNotFoundError:
            pass
        except OSError:
            warnings.add("REGISTRY_INCOMPLETE")
        return [] if children else ""

    for product, ids in (("autocad", AUTOCAD_PROGIDS), ("solidworks", ("SldWorks.Application",))):
        if product not in wanted:
            continue
        for name in ids:
            cls = read(reg.HKEY_CLASSES_ROOT, name + r"\CLSID")
            if not cls:
                continue
            raw = read(reg.HKEY_CLASSES_ROOT, "CLSID\\" + cls + r"\LocalServer32")
            match = re.match(r'^\s*"?(.+?\.exe)"?(?:\s|$)', raw, re.I)
            path = local(match[1]) if match else None
            servers[name] = path
            programs.append((product, servers[name]))

    if "autocad" in wanted:
        base = r"Software\Autodesk\AutoCAD"
        for version in read(machine, base, children=True):
            key = base + "\\" + version
            for sku in read(machine, key, children=True):
                root = key + "\\" + sku
                folder = local(read(machine, root, "AcadLocation"))
                if not folder:
                    continue
                exe = folder / "acad.exe"
                programs.append(("autocad", exe))
                profile = root + r"\Profiles"
                active = read(user, profile)
                if active:
                    paths = read(user, profile + "\\" + active + r"\General", "ACAD")
                    key_path = _executable(exe)
                    if key_path:
                        supports.setdefault(key_path, []).extend(
                            p for x in paths.split(";") if (p := local(x.strip())))
    for root in (machine, user):
        for group in ("Software", r"Software\WOW6432Node"):
            base = group + r"\Microsoft\Windows\CurrentVersion"
            for product in wanted:
                for exe in PROGRAMS[product]:
                    path = local(read(root, base + "\\App Paths\\" + exe).strip('"'))
                    programs.append((product, path))
            if "caxa" in wanted:
                for sub in read(root, base + r"\Uninstall", children=True):
                    key = base + "\\Uninstall\\" + sub
                    if "caxa" in read(root, key, "DisplayName").lower():
                        folder = local(read(root, key, "InstallLocation"))
                        if folder:
                            programs.extend(("caxa", folder / "bin" / n) for n in PROGRAMS["caxa"])
    return programs, servers, supports


def _snapshot():
    import ctypes as ct
    from ctypes import wintypes as wt

    class Entry(ct.Structure):
        _fields_ = [("size", wt.DWORD), ("usage", wt.DWORD), ("pid", wt.DWORD),
                    ("heap", ct.c_size_t), ("module", wt.DWORD), ("threads", wt.DWORD),
                    ("parent", wt.DWORD), ("priority", wt.LONG), ("flags", wt.DWORD),
                    ("name", wt.WCHAR * 260)]

    api = ct.WinDLL("kernel32", use_last_error=True)
    api.CreateToolhelp32Snapshot.restype = wt.HANDLE
    handle = api.CreateToolhelp32Snapshot(2, 0)
    if handle == wt.HANDLE(-1).value:
        raise ct.WinError(ct.get_last_error())
    try:
        entry = Entry(size=ct.sizeof(Entry))
        found = set()
        wanted = {name for names in PROGRAMS.values() for name in names}
        read = api.Process32FirstW
        while read(wt.HANDLE(handle), ct.byref(entry)):
            name = entry.name.lower()
            if name in wanted:
                found.add(name)
            read = api.Process32NextW
        if ct.get_last_error() != 18 or read == api.Process32FirstW:
            raise OSError("incomplete process snapshot")
        return found
    finally:
        api.CloseHandle(wt.HANDLE(handle))


def _running():
    try:
        return _snapshot()
    except OSError:
        return None


def _version(path):
    try:
        import win32api
        data = win32api.GetFileVersionInfo(str(path), "\\")
        ms = data["ProductVersionMS"]
        return f"{ms >> 16}.{ms & 65535}"
    except Exception:  # pywintypes.error on binaries without VERSIONINFO
        return None


def _program(kind, candidates, servers, running, override, deps):
    names = PROGRAMS[kind]
    # Keep one spelling per path, including Windows case and short-name aliases.
    valid = {}
    for key, raw in candidates:
        if key == kind and raw and raw.name.lower() in names:
            p = _executable(raw)
            if p and p.name.lower() in names:
                valid.setdefault(p, p)
    prefix = "sldworks" if kind == "solidworks" else kind
    bindings = {k: v for k, v in servers.items() if k.lower().startswith(prefix + ".")}
    first = next(iter(bindings.values()), None)
    default = valid.get(_executable(first))
    chosen = default or (next(iter(valid)) if len(valid) == 1 else None)
    state = "NOT_FOUND" if not valid else "DETECTED"
    reason = "MISSING" if not valid else "SELECT_VERSION"
    if override is not None:
        chosen = _executable(override)
        if not chosen or chosen.name.lower() not in names:
            chosen, state, reason = None, "FAILED", "INVALID_OVERRIDE"
        else:
            chosen = valid.setdefault(chosen, chosen)
    busy = None if running is None else bool(set(names) & running)
    versions = {p: _version(p) for p in valid}
    if chosen:
        if busy is None:
            state, reason = "UNVERIFIED", "SESSION_UNKNOWN"
        elif busy:
            state, reason = "BUSY", "SESSION_ACTIVE"
        elif kind == "solidworks":
            state, reason = "DETECTED", "REVIEW_ONLY"
        elif not versions[chosen]:
            state, reason = "UNVERIFIED", "VERSION_UNKNOWN"
        elif kind == "autocad" and chosen != default:
            state, reason = "UNVERIFIED", "COM_TARGET_MISMATCH"
        elif kind == "autocad" and not all(deps[x] for x in COM):
            state, reason = "UNVERIFIED", "PYWIN32_REQUIRED"
        else:
            state, reason = "READY", "STATIC_ONLY"
    return dict(state=state, reason=reason, versions={str(p): v for p, v in versions.items()}, busy=busy,
                exe=str(chosen) if chosen else None, registered={k: str(v) if v else None
                for k, v in bindings.items()}, launch="UNVERIFIED", functional="UNVERIFIED")


def discover(*, caxa=True, overrides=None):
    overrides = overrides or {}
    wanted = [k for k in PROGRAMS if k != "caxa" or caxa]
    deps = {n: find_spec(n) is not None for n in (*BASE, *COM, "OCP", "fontTools")}
    warnings = set()
    win = os.name == "nt"
    programs, servers, supports = _registry(wanted, warnings) if win else ([], {}, {})
    root = local(os.environ.get("ProgramFiles")) if win else None
    if root:
        for key, pattern in (("autocad", "Autodesk/AutoCAD */acad.exe"),
                             ("solidworks", "SOLIDWORKS Corp*/SOLIDWORKS/SLDWORKS.exe"),
                             ("caxa", "CAXA/CAXA CAD/*/bin/CDRAFT*.exe")):
            if key in wanted:
                programs.extend((key, p) for p in root.glob(pattern))
    running = _running() if win else None
    apps = {}
    for k in wanted:
        override = overrides.get(k, os.environ.get(k.upper()+"_EXE"))
        apps[k] = _program(k, programs, servers, running, override, deps)
    acad = apps["autocad"]
    exe = local(acad["exe"])
    acad.update(console=console_info(exe, acad["versions"].get(str(exe))),
                support=[str(p) for p in supports.get(exe, []) if exists(p, True)])
    if caxa:
        cx = local(apps["caxa"]["exe"])
        apps["caxa"]["fonts"] = [str(p) for p in caxa_fonts(cx)] if cx else []
    return dict(platform=sys.platform, python=sys.version.split()[0], dependencies=deps,
                applications=apps, warnings=sorted(warnings))


def console_info(exe, product):
    console = exe.with_name("accoreconsole.exe") if exe else None
    if not exists(console):
        return dict(state="NOT_FOUND", version=None, path=None)
    ver = _version(console)
    state = "UNVERIFIED" if not ver or not product else ("DETECTED" if ver == product else "FAILED")
    return dict(state=state, version=ver, path=str(console))


def caxa_fonts(exe):
    return [p for p in (exe.parent/"CAXADraft"/"Font", exe.parent.parent/"Fonts",
                        exe.parent.parent/"Userfont") if exists(p, True)]
