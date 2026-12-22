"""Layer-2 visual inspection renderer for GB/T drawings (PDF -> 300 DPI full sheet + 600 DPI crops + projection guides).

Usage:
  python render_inspection.py drawing.pdf [--out-dir crops/] [--dpi 300] [--crop-dpi 600]
                              [--auto-crops] [--proj-guides] [--crop name:x0,y0,x1,y1 ...]

Coordinates for --crop are in sheet millimeters with origin at BOTTOM-LEFT (matching AutoCAD ModelSpace!).
Pass --proj-guides to overlay horizontal (red, 高平齐) and vertical (blue, 长对正) projection alignment lines
extracted directly from the matching .dxf file so multi-view height/width discrepancies pop out instantly!
"""
from __future__ import annotations

import argparse
from pathlib import Path

import fitz
from PIL import Image, ImageDraw


def _extract_feature_levels(dxf_path: Path, w_mm: float, h_mm: float):
    """Extract horizontal Y levels and vertical X levels from 01_粗实线_轮廓 & 03_细虚线_不可见."""
    from audit_gb_drawing import parse_dxf, get_tag
    _, ents = parse_dxf(dxf_path)
    ys, xs = [], []
    for e in ents:
        ly = get_tag(e["tags"], 8, "0")
        if ly not in ("01_粗实线_轮廓", "03_细虚线_不可见"):
            continue
        k = e["kind"]
        t = e["tags"]
        if k == "LINE":
            x1, y1 = float(get_tag(t, 10, 0)), float(get_tag(t, 20, 0))
            x2, y2 = float(get_tag(t, 11, 0)), float(get_tag(t, 21, 0))
            if abs(y1 - y2) < 0.05 and abs(x2 - x1) > 4.0:
                ys.append(round(y1, 2))
            if abs(x1 - x2) < 0.05 and abs(y2 - y1) > 4.0:
                xs.append(round(x1, 2))
        elif k == "LWPOLYLINE":
            px = [float(v) for c, v in t if c == 10]
            py = [float(v) for c, v in t if c == 20]
            flg = int(str(get_tag(t, 70, "0")).strip())
            pts = list(zip(px, py))
            if (flg & 1) and len(pts) >= 2:
                pts.append(pts[0])
            for i in range(len(pts) - 1):
                (x1, y1), (x2, y2) = pts[i], pts[i + 1]
                if abs(y1 - y2) < 0.05 and abs(x2 - x1) > 4.0:
                    ys.append(round(y1, 2))
                if abs(x1 - x2) < 0.05 and abs(y2 - y1) > 4.0:
                    xs.append(round(x1, 2))
        elif k == "CIRCLE":
            cx, cy, r = float(get_tag(t, 10, 0)), float(get_tag(t, 20, 0)), float(get_tag(t, 40, 0))
            if r >= 4.0:
                ys.extend([round(cy - r, 2), round(cy + r, 2)])
                xs.extend([round(cx - r, 2), round(cx + r, 2)])

    def _dedup(vals, tol=0.25):
        out = []
        for v in sorted(vals):
            if not out or abs(v - out[-1]) > tol:
                out.append(v)
        return out

    return _dedup(ys), _dedup(xs)


def render_pdf(pdf_path: Path, out_dir: Path | None = None, dpi: int = 300,
               crop_dpi: int = 600, crops: dict[str, tuple[float, float, float, float]] | None = None,
               auto_crops: bool = True, proj_guides: bool = False) -> dict[str, str]:
    out_dir = out_dir or pdf_path.parent / "inspect_png"
    out_dir.mkdir(parents=True, exist_ok=True)
    doc = fitz.open(str(pdf_path))
    page = doc[0]
    w_mm = page.rect.width * 25.4 / 72.0
    h_mm = page.rect.height * 25.4 / 72.0
    mm2pt = 72.0 / 25.4

    outputs: dict[str, str] = {}
    full_path = out_dir / f"{pdf_path.stem}_full.png"
    eff_dpi = dpi
    if w_mm > 800.0 and dpi > 180:
        eff_dpi = 180
    elif w_mm > 500.0 and dpi > 220:
        eff_dpi = 220
    pix = page.get_pixmap(dpi=eff_dpi, alpha=False)
    pix.save(str(full_path))
    outputs["full"] = str(full_path)

    if proj_guides:
        dxf_path = pdf_path.with_suffix(".dxf")
        if dxf_path.is_file():
            ys, xs = _extract_feature_levels(dxf_path, w_mm, h_mm)
            gdpi = min(eff_dpi, 220)
            gpix = page.get_pixmap(dpi=gdpi, alpha=False)
            img = Image.frombytes("RGB", [gpix.width, gpix.height], gpix.samples)
            draw = ImageDraw.Draw(img)
            px_mm = gdpi / 25.4
            c = 5.0 if w_mm < 450.0 else 10.0
            for yv in ys:
                py = int(round((h_mm - yv) * px_mm))
                draw.line([(int(25 * px_mm), py), (int((w_mm - c) * px_mm), py)], fill=(255, 60, 60), width=1)
            for xv in xs:
                px = int(round(xv * px_mm))
                draw.line([(px, int(c * px_mm)), (px, int((h_mm - c) * px_mm))], fill=(60, 120, 255), width=1)
            gpath = out_dir / f"{pdf_path.stem}_proj_guides.png"
            img.save(str(gpath))
            outputs["proj_guides"] = str(gpath)

    crop_specs: dict[str, tuple[float, float, float, float]] = {}
    if auto_crops:
        c = 5.0 if w_mm < 450.0 else 10.0
        tb_h = 36.0 if w_mm < 310.0 else 64.0
        crop_specs["titleblock"] = (max(0.0, w_mm - c - 185.0), 0.0, w_mm, tb_h + c)
        crop_specs["upper_right"] = (max(0.0, w_mm - 80.0), max(0.0, h_mm - 50.0), w_mm, h_mm)
    if crops:
        crop_specs.update(crops)

    for name, (x0, y0, x1, y1) in crop_specs.items():
        clip = fitz.Rect(
            max(0.0, x0 * mm2pt),
            max(0.0, (h_mm - y1) * mm2pt),
            min(page.rect.width, x1 * mm2pt),
            min(page.rect.height, (h_mm - y0) * mm2pt),
        )
        if clip.width <= 1.0 or clip.height <= 1.0:
            continue
        cpix = page.get_pixmap(dpi=crop_dpi, clip=clip, alpha=False)
        cpath = out_dir / f"{pdf_path.stem}_{name}.png"
        cpix.save(str(cpath))
        outputs[name] = str(cpath)

    doc.close()
    return outputs


def main():
    ap = argparse.ArgumentParser(description="Render GB/T drawing PDF(s) or directory to full, projection-guide & zoomed PNGs.")
    ap.add_argument("pdfs", type=Path, nargs="+", help="Input PDF path(s) or directory of PDFs")
    ap.add_argument("--out-dir", "--out", dest="out_dir", type=Path, default=None)
    ap.add_argument("--dpi", type=int, default=300)
    ap.add_argument("--crop-dpi", type=int, default=500)
    ap.add_argument("--no-auto-crops", action="store_true")
    ap.add_argument("--proj-guides", action="store_true", help="Overlay red H / blue V projection guides from DXF")
    ap.add_argument("--crop", action="append", default=[], help="name:x0,y0,x1,y1 (bottom-left mm)")
    args = ap.parse_args()

    crops = {}
    for spec in args.crop:
        nm, coords = spec.split(":", 1)
        vals = tuple(float(v) for v in coords.split(","))
        if len(vals) != 4:
            raise ValueError(f"Invalid crop spec: {spec}")
        crops[nm] = vals

    pdf_list: list[Path] = []
    for p in args.pdfs:
        if p.is_dir():
            pdf_list.extend(sorted(p.glob("*.pdf")))
        else:
            pdf_list.append(p)

    for pdf_path in pdf_list:
        outs = render_pdf(
            pdf_path,
            out_dir=args.out_dir,
            dpi=args.dpi,
            crop_dpi=args.crop_dpi,
            crops=crops,
            auto_crops=not args.no_auto_crops,
            proj_guides=args.proj_guides,
        )
        for k, v in outs.items():
            print(f"  [{k}] {v}")


if __name__ == "__main__":
    main()
