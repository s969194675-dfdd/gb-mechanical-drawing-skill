"""Independent synthetic inputs for the four section exercises. No CAD application required."""
import json
from math import cos, pi, sin
from pathlib import Path

import folded_sections as fs
import offset_plate as plate
import step_views as sv
from _common import require, sha


def sample(code):
    if code in ("N39", "N40"):
        job = dict(kind="rotated", angle=36.86989764584402)
        holes = [[-43, 0, [[9, 18], [5, 0]]], [32, 24, [[8, 7]]]]
        if code == "N40":
            job.update(kind="combined", jogs=[[-30, -10, 14]])
            holes.append([-20, 14, [[6, 0]]])
        return fs.disk(dict(size=[120, 120, 26], holes=holes)), job
    if code == "N41":
        # One continuous freehand curve from the top edge around the blind pocket.
        points = [(40+.9*sin(i*pi/4), 31-i) for i in range(17)]
        for i in range(1, 49):
            t = pi*i/48
            points.append((55-(15+sin(8*t))*cos(t), 15-(11+sin(8*t))*sin(t)))
        points += [(70+.85*sin(i*pi/5), 15+i) for i in range(1, 17)]
        return plate.solid(plate.fixture()), dict(kind="local", depth=40, boundary=points)
    require(code == "N42", "unknown specimen")
    blank = sv.BRepPrimAPI_MakeBox(124, 50, 32).Shape()
    tool = sv.BRepPrimAPI_MakeBox(sv.gp_Pnt(47, 23, 11), 30, 28, 10).Shape()
    pocket = plate.BRepAlgoAPI_Cut(blank, tool)
    require(pocket.IsDone(), "pocket subtraction")
    points = []
    for i in range(144):
        t = 2*pi*i/144
        points.append((62+(28+1.3*sin(13*t))*cos(t), 16+(12+sin(13*t))*sin(t)))
    return pocket.Shape(), dict(kind="local", depth=35, boundary=points)


def generate(out):
    out.mkdir(parents=True, exist_ok=False)
    for code in ("N39", "N40", "N41", "N42"):
        body, job = sample(code)
        step = out/(code+".step")
        plate.write_step(body, step)
        spec = dict(step_sha256=sha(step), section=job)
        (out/(code+".json")).write_text(json.dumps(spec, indent=2), encoding="utf8")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    generate(parser.parse_args().out)
