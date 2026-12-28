"""Collect MTEXT bounds for a trusted, existing single-sheet DWG/DXF/PDF set."""
import argparse
import json
import os
from pathlib import Path
import tempfile

from _common import require
from profile_setup import encode
from sheet_scan import native_boxes, recognize
from sheet_snapshot import SheetSnapshot


def _state(cad, app, pid, window=None):
    """Retry only read-only probes of the same dedicated COM object."""
    for attempt in range(24):
        try:
            handle = int(app.HWND)
            require(handle and (window is None or handle == window) and
                    cad.win32process.GetWindowThreadProcessId(handle)[1] == pid,
                    "dedicated window changed")
            window = handle
            require(app.Visible is False, "unexpected visibility")
            if app.GetAcadState().IsQuiescent:
                return handle, int(app.Documents.Count)
        except AttributeError:
            if attempt == 23:
                raise
        cad.time.sleep(.25)
    raise RuntimeError("dedicated CAD still busy")


def _read(dwg, text):
    # Lazy import keeps help and input checks available without Windows COM.
    import cad_session as cad
    stage = "exclusive startup"
    window = None

    def finish():
        # A failed identity or visibility check must not lead to a blind Quit.
        _, count = _state(cad, app, pid, window)
        require(count == 0, "unexpected open document at shutdown")
        app.Quit()

    try:
        cad._idle()
        cad.pythoncom.CoInitialize()
        with cad._guard("COM uninitialize", cad.pythoncom.CoUninitialize):
            app, pid = cad._start()
            with cad._guard("close dedicated CAD", finish):
                stage = "startup state"
                window, count = _state(cad, app, pid)
                if count:
                    # Opening an existing DWG can discard the default untitled
                    # drawing. Establish an empty baseline before the readback.
                    stage = "startup document"
                    require(count == 1, "unexpected startup documents")
                    doc = app.ActiveDocument
                    require(doc.Saved is True and not doc.FullName and
                            int(doc.GetVariable("DWGTITLED")) == 0 and
                            int(doc.GetVariable("DBMOD")) == 0 and
                            int(doc.ModelSpace.Count) == 0, "unsafe startup drawing")
                    require(_state(cad, app, pid, window)[1] == 1, "startup state changed")
                    doc.Close(False)
                    require(_state(cad, app, pid, window)[1] == 0, "startup drawing still open")
                stage = "read-only DWG readback"
                data = cad._readback(app, dwg, mtext=text)
                stage = "post-readback state"
                require(_state(cad, app, pid, window)[1] == 0, "unexpected open document")
                data["session"] = dict(pid=pid, hwnd=window, startup_documents=count,
                                       opened=Path(dwg).name, readonly_reopen=True)
                stage = "dedicated shutdown"
                return data
    except Exception as exc:
        exc.add_note(f"native receipt stage: {stage} ({type(exc).__name__})")
        raise


def _publish(output, payload):
    # Write completely before making the receipt visible. Never replace a
    # competitor's file, including when it appears during the COM operation.
    with tempfile.TemporaryDirectory(dir=output.parent) as directory:
        staged = Path(directory) / "receipt.json"
        staged.write_text(payload, encoding="utf-8", newline="\n")
        if os.name == "nt":
            staged.rename(output)  # Windows refuses an existing destination.
        else:
            os.link(staged, output)


def collect(path, out):
    """Issue only native text evidence, never a sheet or STEP verdict."""
    dxf, output = Path(path).absolute(), Path(out).absolute()
    require(dxf.suffix.lower() == ".dxf" and output.suffix.lower() == ".json",
            "expected DXF and new JSON")
    require(output.parent.is_dir() and not output.exists() and not output.is_symlink(),
            "new output required")
    files = dict(dxf=dxf, dwg=dxf.with_suffix(".dwg"), pdf=dxf.with_suffix(".pdf"))
    require(all(p.is_file() and not p.is_symlink() and p.stat().st_size for p in files.values()),
            "three nonempty files required")
    snap = SheetSnapshot.capture(files, "gb_skill", None)
    norm = snap.normalized.checked()
    require(not norm.normalized and norm.space_mode == "model_1to1", "native model space required")
    info = recognize(dxf, normalized=norm, profile=snap.profile)[0]
    code = info["drawing_no"]
    x0, y0, x1, y1 = info["title"]
    titles, dims, labels = [], [], {}
    for entry in norm.entities:
        if entry["kind"] not in ("MTEXT", "DIMENSION"):
            continue
        tags = dict(entry["tags"])
        if int(tags.get(67, 0)):
            continue
        if entry["kind"] == "DIMENSION":
            dims.append(tags[5])
            continue
        chunks = [(k, v) for k, v in entry["tags"] if k in (1, 3)]
        require(chunks and chunks[-1][0] == 1 and all(k == 3 for k, _ in chunks[:-1]),
                "ambiguous DXF MTEXT content")
        labels[tags[5]] = "".join(value for _, value in chunks)
        if (not int(tags.get(60, 0)) and tags.get(1) == code and 3 not in tags
              and x0 <= float(tags[10]) <= x1 and y0 <= float(tags[20]) <= y1):
            titles.append(tags[5])
    require(len(titles) == 1, "unique plain MTEXT title code required")

    text = {}
    data = _read(files["dwg"], text)
    require(text.get(titles[0]) == code, "native title mismatch")
    require(sorted(dims) == sorted(row[0] for row in data["dims"]), "dimension handles disagree")
    require(set(text) == set(data["labels"]), "native MTEXT set mismatch")
    require(all(text.get(key) == value for key, value in labels.items() if key != titles[0]),
            "native MTEXT content mismatch")
    row = dict(code=code, readonly_reopen=True, labels=data["labels"],
               sha256={p.name: snap.fingerprints[k] for k, p in files.items()})
    receipt = dict(sheets=[row])
    payload = encode(receipt)
    # Run the consumer's exact validation including a second hash of all
    # three files after the read-only document and its session have closed.
    boxes = native_boxes(dxf, code, norm.entities, receipt)
    _publish(output, payload)
    result = dict(status="COLLECTED", code=code, labels=len(boxes), scope="MODEL_SPACE_MTEXT")
    if "session" in data:
        result["session"] = data["session"]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dxf", type=Path, help="trusted gb_skill DXF with sibling DWG and PDF")
    parser.add_argument("--out", type=Path, required=True, help="new receipt JSON")
    args = parser.parse_args()
    try:
        result = collect(args.dxf, args.out)
    except Exception as exc:
        print(json.dumps(dict(status="UNVERIFIED", reason=str(exc) or type(exc).__name__,
                              notes=getattr(exc, "__notes__", []))))
        return 2
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
