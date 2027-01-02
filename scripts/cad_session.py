"""Exclusive hidden AutoCAD sessions and immutable native readback."""

import json
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path

import pythoncom
import win32com.client as com
import win32process

from _common import sha
from gb_cad_engine import AUTOCAD_PROGIDS, GBDrawing, RP


def _idle():
    processes = subprocess.check_output(
        ["tasklist", "/FI", "IMAGENAME eq acad.exe", "/FO", "CSV", "/NH"]
    )
    if "acad.exe" in processes.decode(errors="replace").lower():
        raise RuntimeError("AutoCAD already active")


@contextmanager
def _guard(action, cleanup):
    """Preserve the primary exception and report cleanup failures as notes."""
    try:
        yield
    except BaseException as primary:
        try:
            cleanup()
        except Exception as secondary:
            primary.add_note(f"{action} failed: {type(secondary).__name__}: {secondary}")
        raise
    else:
        cleanup()


def _shutdown(app):
    """Only release the hidden instance we launched, never another ROT entry."""
    time.sleep(3)
    if app.Visible:
        return
    while app.Documents.Count and not app.Visible:
        blank = app.ActiveDocument
        if blank.FullName or blank.ModelSpace.Count or blank.GetVariable("DBMOD"):
            return
        count = int(app.Documents.Count)
        blank.Close(False)
        time.sleep(1)
        if int(app.Documents.Count) >= count:
            raise RuntimeError("dedicated blank document did not close")
    time.sleep(2)
    if not app.Visible and not app.Documents.Count:
        app.Quit()


def _start():
    for progid in AUTOCAD_PROGIDS:
        _idle()
        try:
            starter = com.DispatchEx(progid)
        except pythoncom.com_error as exc:
            if exc.hresult not in (-2147221005, -2147221164):
                raise
            continue
        try:
            for _ in range(80):
                try:
                    app = RP(com.GetActiveObject(progid))
                    handle = int(app.HWND)
                    if handle and handle == int(starter.HWND):
                        return app, win32process.GetWindowThreadProcessId(handle)[1]
                except (pythoncom.com_error, AttributeError):
                    pass
                time.sleep(1)
            raise RuntimeError("no dedicated CAD session")
        except BaseException:
            with _guard("startup rollback", lambda: _shutdown(RP(starter))):
                raise
    raise RuntimeError("no registered AutoCAD version")


def _pdf(app, saved=None):
    probe = app.Documents.Add("acadiso.dwt")
    with _guard("close PDFSHX probe", lambda: probe.Close(False)):
        # Keep the same temporary document. On cold startup late-bound
        # methods can briefly be absent even after Documents.Add succeeds.
        for attempt in range(20):
            time.sleep(.5)
            try:
                value = int(probe.GetVariable("PDFSHX"))
                if saved is None or value == saved:
                    return value
                probe.SetVariable("PDFSHX", com.VARIANT(pythoncom.VT_I2, saved))
                return int(probe.GetVariable("PDFSHX"))
            except (AttributeError, pythoncom.com_error) as exc:
                if attempt == 19 or (not isinstance(exc, AttributeError)
                                     and exc.hresult not in (-2147418111, -2147417846)):
                    raise


def _finish(app, saved, out, report, complete=True):
    time.sleep(2)
    report["PDFSHX"] = [saved, _pdf(app, saved)]
    if not complete:
        if report["PDFSHX"][1] != saved:
            raise RuntimeError("PDFSHX restore failed")
        return
    with (out / "native_readback.json").open("x", encoding="utf8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2, allow_nan=False)
    if report["PDFSHX"][1] != saved:
        raise RuntimeError("PDFSHX restore failed")


def _ready(app):
    """Wait for late-bound read-only members. Never retry Add, Open, or Save."""
    for attempt in range(40):
        try:
            if app.Visible:
                raise RuntimeError("unexpected visible instance")
            version = app.Version
            if not version or int(app.Documents.Count) < 0:
                raise AttributeError("CAD properties unavailable")
            return version
        except (AttributeError, pythoncom.com_error) as exc:
            if attempt == 39 or (not isinstance(exc, AttributeError)
                                 and exc.hresult not in (-2147418111, -2147417846)):
                raise
            time.sleep(.5)


@contextmanager
def session(out):
    out = Path(out).resolve()
    _idle()
    if out.exists():
        raise FileExistsError(out)
    pythoncom.CoInitialize()
    with _guard("COM uninitialize", pythoncom.CoUninitialize):
        app, pid = _start()
        with _guard("close dedicated CAD", lambda: _shutdown(app)):
            report = dict(version=_ready(app), sheets=[])
            print("Started", report["version"], pid, flush=True)
            saved = _pdf(app)
            # Reserve only after startup. If another job wins the race, never reuse it.
            out.mkdir(exist_ok=False)
            complete = False
            with _guard("restore PDFSHX or write receipt", lambda: _finish(app, saved, out, report, complete)):
                yield app, report
                complete = True


def _drawing(app, paper, *, font_profile=None):
    for attempt in range(2):
        before = int(app.Documents.Count)
        time.sleep(3)
        try:
            return GBDrawing(app, paper=paper, **({"font_profile":font_profile} if font_profile else {}))
        except BaseException as failure:
            # DBMOD can reflect just the layer/style edits made by the constructor.
            # Only roll back the extra blank in this dedicated, still-hidden instance.
            try:
                time.sleep(1)
                if app.Visible or int(app.Documents.Count) != before + 1:
                    raise RuntimeError("no single new hidden document")
                blank = app.ActiveDocument
                if blank.FullName or blank.ModelSpace.Count or app.Visible:
                    raise RuntimeError("not an empty initialization document")
                blank.Close(False)
                time.sleep(1)
                if int(app.Documents.Count) != before:
                    raise RuntimeError("initialization document did not close")
            except Exception as cleanup:
                failure.add_note(f"initialization rollback skipped or failed: {cleanup}")
                raise failure from cleanup
            if attempt or not isinstance(failure, AttributeError):
                raise
            time.sleep(4)


def _readback(app, path, *, mtext=None, font_profile=None):
    time.sleep(3)
    for attempt in range(35):
        # Late-bound COM name lookup can turn RPC_E_CALL_REJECTED into
        # AttributeError. Retry only this read, never Documents.Open.
        try:
            if app.GetAcadState().IsQuiescent:
                break
        except AttributeError:
            if attempt == 34:
                raise
        time.sleep(0.4)
    else:
        raise RuntimeError("AutoCAD busy")
    path = Path(path).resolve()
    opened = app.Documents.Open(str(path), True)
    if mtext is not None:
        # The active drawing alone cannot authenticate the return value of Open.
        # Never close an unverified document, nor repeat the Open call.
        for attempt in range(20):
            try:
                if opened.ReadOnly is not True or Path(opened.FullName).resolve(strict=True) != path:
                    raise RuntimeError("unexpected Documents.Open identity")
                break
            except AttributeError:
                if attempt == 19:
                    raise
                time.sleep(.25)
    with _guard("close readback", lambda: opened.Close(False)):
        time.sleep(3)
        active = app.ActiveDocument
        if not active.ReadOnly or Path(active.FullName).resolve() != path:
            raise RuntimeError("unexpected readback identity")
        if mtext is None:
            opened = active
        if font_profile is not None:
            from drawing_fonts import resolve, verify_style
            verify_style(opened.TextStyles.Item("GB_FS"), resolve(font_profile))
        opened.Regen(1)
        dims = []
        labels = {}
        hatches = []
        for i in range(opened.ModelSpace.Count):
            e = opened.ModelSpace.Item(i)
            name = e.ObjectName
            if "Dim" in name:
                dims.append(
                    [
                        str(e.Handle),
                        name,
                        float(e.Measurement),
                        float(e.LinearScaleFactor),
                        str(e.TextOverride),
                    ]
                )
            if name == "AcDbHatch":
                try:
                    area = float(e.Area)
                except Exception:
                    e.Evaluate()
                    opened.Regen(1)
                    time.sleep(0.5)
                    area = float(e.Area)
                hatches.append([str(e.Handle), area])
            if name == "AcDbMText":
                if mtext is not None:
                    mtext[str(e.Handle)] = str(e.TextString)
                a, b = e.GetBoundingBox()
                labels[str(e.Handle)] = [a[0], a[1], b[0], b[1]]
        return dict(count=opened.ModelSpace.Count, dims=dims, labels=labels, hatches=hatches)



def render(app, report, code, paper, stem, emit, source, digest, *, answer=False):
    paths = [stem.with_suffix(ext) for ext in (".dwg", ".pdf", ".dxf")]
    if any(p.exists() for p in paths):
        raise FileExistsError(stem)
    if sha(source) != digest:
        raise RuntimeError("changed source")
    time.sleep(2)
    draw = _drawing(app, paper)
    try:
        layout = emit(draw)
        draw.save_and_plot(*paths)
    except BaseException:
        with _guard("close failed drawing", lambda: draw.doc.Close(False)):
            raise
    sig = {p.name: sha(p) for p in paths}
    row = _readback(app, paths[0])
    time.sleep(2)
    if sha(source) != digest or not all(sig[p.name] == sha(p) for p in paths):
        raise RuntimeError("unexpected mutation")
    row.update(code=code, sha256=sig, layout=layout, readonly_reopen=True)
    if answer:
        row.pop("hatches")
        row["answer_sha256"] = digest
    else:
        row["source_sha256"] = digest
    report["sheets"].append(row)
    print(code, row["count"], len(row["dims"]), flush=True)


def review_batch(out, batch, review):
    bad = []
    for code, path, _, _ in batch:
        result = review(out, code, path)
        with (out / (code + "_check.json")).open("x", encoding="utf8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2, allow_nan=False)
        print(code, result["status"], flush=True)
        if not result["status"].startswith("PASS_"):
            bad.append(code)
    if bad:
        print("Review required:", ",".join(bad))
    return int(bool(bad))
