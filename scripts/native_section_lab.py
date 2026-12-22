"""Native oblique-section extraction and four-cell layout lab. No publishing actions."""

import json
import time
from pathlib import Path

from _common import drawing_no, read_json
from cad_section import extract as native_cut
from section_paths import inspect, reconstruct
from solid_intervals import compile_solid


def recut(app, out, path, analytic, frames=None):
    sample = out / "working.dwg"
    with sample.open("xb") as f:
        f.write(path.read_bytes())
    time.sleep(3)
    doc = app.Documents.Open(str(sample), True)
    time.sleep(3)
    cuts = []
    try:
        active = app.ActiveDocument
        if not active.ReadOnly or Path(active.FullName).resolve() != sample:
            raise RuntimeError("wrong copy")
        doc = active
        solids = [
            doc.ModelSpace.Item(i)
            for i in range(doc.ModelSpace.Count)
            if doc.ModelSpace.Item(i).ObjectName == "AcDb3dSolid"
        ]
        (solid,) = solids
        before = int(doc.ModelSpace.Count)
        if frames is None:
            # Default demo frames for the reference CSG solid (two intersecting bores + pocket).
            import numpy as np

            one = analytic["left"]["left"]["left"]["left"]["right"]
            two = analytic["left"]["left"]["left"]["right"]

            def axis(c):
                u = np.subtract(c["b"], c["a"])
                return u / np.linalg.norm(u)

            u, v = axis(one), axis(two)
            a, b = map(np.array, [one["a"], two["a"]])
            p, q = np.linalg.lstsq(np.array([u, -v]).T, b - a, rcond=None)[0]
            origin = np.round(a + p * u, 8).tolist()
            if np.linalg.norm(a + p * u - b - q * v) > 1e-6:
                raise ValueError("skew axes")
            frames = [
                ("AX", origin, u.tolist(), v.tolist()),
                ("NORMAL", origin, np.cross(v, u).tolist(), v.tolist()),
                ("T36", [0, 0, 36], [1, 0, 0], [0, 0.96, 0.28]),
                ("POCKET", [0, analytic["right"]["center"][1], 0], [1, 0, 0], [0, 0, 1]),
            ]
        for name, o, r, t in frames:
            sec = native_cut(solid, o, r, t)
            sec["label"] = name
            cuts.append(sec)
            print(name, sec["area"], len(sec["edges"]), flush=True)
        if int(doc.ModelSpace.Count) != before:
            raise RuntimeError("transient geometry")
    finally:
        doc.Close(False)
    (out / "native_sections.json").write_text(json.dumps(dict(sections=cuts), indent=2), "utf8")
    probe = compile_solid(analytic)
    checks = [inspect(c, probe) for c in cuts]
    return dict(cuts=cuts, checks=checks)


def oblique(draw, data, code="N18"):
    draw.draw_frame_and_titleblock("多孔槽体断面", drawing_no(code), "待定", "1:1", "断面复核")
    cells = [
        (94, 157, "相贯孔轴面"),
        (221, 157, "斜孔法向断面"),
        (94, 77, "倾斜断面"),
        (221, 77, "球窝与侧槽断面"),
    ]
    hatches = []
    for cut, (x, y, title) in zip(data["cuts"], cells, strict=True):
        l, b, r, t = reconstruct(cut).bounds
        if r - l > 112 or t - b > 68:
            raise ValueError("section exceeds cell")
        pos = (x - (l + r) / 2, y - (b + t) / 2)
        hatches.extend(draw.draw_section_from_cut(cut, pos))
        draw.mtext(title, (x, y + 38), height=3.5, attach=5)
    return dict(checks=data["checks"], hatches=hatches, scope="sections only")


def prepare(app, out, path, solid_model=None, frames=None):
    model_path = (
        Path(solid_model)
        if solid_model is not None
        else Path(__file__).resolve().parents[1] / "references/fixtures/n05_solid.json"
    )
    node = read_json(model_path)
    return recut(app, out, path, node, frames=frames)
