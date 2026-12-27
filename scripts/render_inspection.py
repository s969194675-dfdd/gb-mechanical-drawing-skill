"""Layer-2 visual inspection renderer for GB/T drawings (PDF -> full sheet, crops, projection guides & red-box findings).

Usage:
  python render_inspection.py drawing.pdf [--out-dir crops/] [--dpi 300] [--crop-dpi 500]
                              [--auto-crops] [--proj-guides] [--findings scan.json]
                              [--finding-pad 18] [--crop name:x0,y0,x1,y1 ...]

Coordinates for --crop and --findings are in sheet millimeters with origin at BOTTOM-LEFT (matching AutoCAD ModelSpace!).
Pass --proj-guides to overlay horizontal (red, 高平齐) and vertical (blue, 长对正) projection alignment lines
extracted directly from the matching .dxf file so multi-view height/width discrepancies pop out instantly!
Pass --findings with a JSON output from sheet_scan.py (or a list of finding dicts containing xy_mm / bbox_mm /
segments_mm) to overlay numbered red highlight boxes on both the full sheet and zoomed per-finding PNG crops.
"""
from __future__ import annotations

import argparse
import json
import sheet_normalize as sn
import math
import re
from pathlib import Path

import fitz
from PIL import Image, ImageDraw, ImageFont
import drawing_profile as dp


def _load_font(size: int):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _is_finite_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v))


def _ensure_min_box(x0: float, y0: float, x1: float, y1: float, min_w: float = 6.0, min_h: float = 4.0):
    lo_x, hi_x = min(x0, x1), max(x0, x1)
    lo_y, hi_y = min(y0, y1), max(y0, y1)
    cx, cy = 0.5 * (lo_x + hi_x), 0.5 * (lo_y + hi_y)
    if hi_x - lo_x < min_w:
        lo_x, hi_x = cx - min_w * 0.5, cx + min_w * 0.5
    if hi_y - lo_y < min_h:
        lo_y, hi_y = cy - min_h * 0.5, cy + min_h * 0.5
    return (lo_x, lo_y, hi_x, hi_y)


def _normalize_finding_bbox(item: dict) -> tuple[float, float, float, float] | None:
    bb = item.get("bbox_mm")
    if isinstance(bb, (list, tuple)) and len(bb) == 4 and all(_is_finite_num(v) for v in bb):
        return _ensure_min_box(float(bb[0]), float(bb[1]), float(bb[2]), float(bb[3]))

    segs = item.get("segments_mm")
    if isinstance(segs, (list, tuple)) and segs:
        xs, ys = [], []
        for seg in segs:
            if not isinstance(seg, (list, tuple)):
                continue
            for pt in seg:
                if isinstance(pt, (list, tuple)) and len(pt) >= 2 and _is_finite_num(pt[0]) and _is_finite_num(pt[1]):
                    xs.append(float(pt[0]))
                    ys.append(float(pt[1]))
        if xs and ys:
            return _ensure_min_box(min(xs) - 2.0, min(ys) - 2.0, max(xs) + 2.0, max(ys) + 2.0)

    xy = item.get("xy_mm")
    if isinstance(xy, (list, tuple)) and len(xy) == 2 and all(_is_finite_num(v) for v in xy):
        x, y = float(xy[0]), float(xy[1])
        return (x - 5.5, y - 3.5, x + 5.5, y + 3.5)

    return None


def _load_findings_for_pdf(findings_source: Path | dict | list | None, pdf_path: Path) -> list[dict]:
    if findings_source is None:
        return []
    data = json.loads(Path(findings_source).read_text(encoding="utf-8-sig")) if isinstance(findings_source, (str, Path)) else findings_source
    raw_items: list = []
    if isinstance(data, list):
        raw_items = data
    elif isinstance(data, dict):
        if isinstance(data.get("sheets"), dict):
            sheets = data["sheets"]
            matched = None
            for k, v in sheets.items():
                if Path(k).stem == pdf_path.stem:
                    matched = v
                    break
            if matched is None:
                stem_low = pdf_path.stem.lower()
                for k, v in sheets.items():
                    if Path(k).stem.lower() == stem_low:
                        matched = v
                        break
            if isinstance(matched, dict) and isinstance(matched.get("findings"), list):
                raw_items = matched["findings"]
        elif isinstance(data.get("findings"), list):
            raw_items = data["findings"]

    out: list[dict] = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        bbox = _normalize_finding_bbox(item)
        if bbox is None:
            continue
        idx = len(out) + 1
        rule = str(item.get("rule") or "ISSUE")
        out.append({"index": idx, "rule": rule, "bbox_mm": bbox, "label": f"#{idx} {rule}"})
    return out


def _overlay_findings(
    img: Image.Image,
    findings: list[dict],
    clip_mm: tuple[float, float, float, float],
    px_mm: float,
    *,
    show_rule: bool = False,
) -> Image.Image:
    cx0, _cy0, _cx1, cy1 = clip_mm
    base = img.convert("RGBA")
    overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    line_w = 3 if show_rule else 2
    font = _load_font(20 if show_rule else 16)

    for f in findings:
        x0, y0, x1, y1 = f["bbox_mm"]
        px0 = (x0 - cx0) * px_mm
        px1 = (x1 - cx0) * px_mm
        py0 = (cy1 - y1) * px_mm
        py1 = (cy1 - y0) * px_mm
        if px1 < 0 or px0 > base.width or py1 < 0 or py0 > base.height:
            continue
        rx0 = max(0, int(round(px0)))
        ry0 = max(0, int(round(py0)))
        rx1 = min(base.width - 1, int(round(px1)))
        ry1 = min(base.height - 1, int(round(py1)))
        draw.rectangle([rx0, ry0, rx1, ry1], fill=(220, 38, 38, 36), outline=(220, 38, 38, 240), width=line_w)

        badge = f"#{f['index']} {f['rule']}" if show_rule else f"#{f['index']}"
        tb = draw.textbbox((0, 0), badge, font=font)
        tw, th = tb[2] - tb[0], tb[3] - tb[1]
        pad_x, pad_y = 6, 3
        bw, bh = tw + pad_x * 2, th + pad_y * 2
        bx0 = min(max(2, rx0), max(2, base.width - bw - 2))
        by0 = ry0 - bh - 2
        if by0 < 2:
            by0 = min(ry1 + 2, max(2, base.height - bh - 2))
        draw.rectangle([bx0, by0, bx0 + bw, by0 + bh], fill=(220, 38, 38, 245))
        draw.text((bx0 + pad_x - tb[0], by0 + pad_y - tb[1]), badge, fill=(255, 255, 255, 255), font=font)

    return Image.alpha_composite(base, overlay).convert("RGB")


def _extract_feature_levels(dxf_path: Path, w_mm: float, h_mm: float, *, profile=None, layout_name=None):
    """Extract horizontal Y levels and vertical X levels from mapped contour & hidden roles."""
    from audit_gb_drawing import get_tag
    norm_dxf = sn.prepare_dxf(dxf_path, layout_name=layout_name)
    tables, ents = norm_dxf.tables, norm_dxf.entities
    ltab = dp.parse_layer_table(tables)
    prof = dp.bind_profile(profile, tables, ents)
    ys, xs = [], []
    for e in ents:
        if not (prof.entity_has_role(e, "contour", layer_table=ltab) or prof.entity_has_role(e, "hidden", layer_table=ltab)):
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


def render_pdf(
    pdf_path: Path,
    out_dir: Path | None = None,
    dpi: int = 300,
    crop_dpi: int = 500,
    crops: dict[str, tuple[float, float, float, float]] | None = None,
    auto_crops: bool = True,
    proj_guides: bool = False,
    findings: Path | dict | list | None = None,
    finding_pad_mm: float = 18.0,
    profile=None, layout_name=None,
) -> dict[str, str]:
    pdf_path = Path(pdf_path)
    out_dir = Path(out_dir) if out_dir is not None else pdf_path.parent / "inspect_png"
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
            ys, xs = _extract_feature_levels(dxf_path, w_mm, h_mm, profile=profile, layout_name=layout_name)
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

    norm_findings = _load_findings_for_pdf(findings, pdf_path)
    if norm_findings:
        fpix = page.get_pixmap(dpi=eff_dpi, alpha=False, annots=False)
        fimg = Image.frombytes("RGB", [fpix.width, fpix.height], fpix.samples)
        fimg = _overlay_findings(fimg, norm_findings, (0.0, 0.0, w_mm, h_mm), eff_dpi / 25.4, show_rule=False)
        fpath = out_dir / f"{pdf_path.stem}_findings_full.png"
        fimg.save(str(fpath))
        outputs["findings_full"] = str(fpath)

        for f in norm_findings:
            x0, y0, x1, y1 = f["bbox_mm"]
            cx0 = max(0.0, x0 - finding_pad_mm)
            cy0 = max(0.0, y0 - finding_pad_mm)
            cx1 = min(w_mm, x1 + finding_pad_mm)
            cy1 = min(h_mm, y1 + finding_pad_mm)
            clip = fitz.Rect(
                cx0 * mm2pt,
                (h_mm - cy1) * mm2pt,
                cx1 * mm2pt,
                (h_mm - cy0) * mm2pt,
            )
            if clip.width <= 1.0 or clip.height <= 1.0:
                continue
            cpix = page.get_pixmap(dpi=crop_dpi, clip=clip, alpha=False, annots=False)
            cimg = Image.frombytes("RGB", [cpix.width, cpix.height], cpix.samples)
            cimg = _overlay_findings(cimg, [f], (cx0, cy0, cx1, cy1), crop_dpi / 25.4, show_rule=True)
            safe_rule = re.sub(r"[^A-Za-z0-9_-]+", "_", f["rule"]).strip("_") or "ISSUE"
            key = f"finding_{f['index']:02d}"
            cpath = out_dir / f"{pdf_path.stem}_{key}_{safe_rule}.png"
            cimg.save(str(cpath))
            outputs[key] = str(cpath)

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
    ap = argparse.ArgumentParser(description="Render GB/T drawing PDF(s) or directory to full, projection-guide, red-box finding & zoomed PNGs.")
    ap.add_argument("pdfs", type=Path, nargs="+", help="Input PDF path(s) or directory of PDFs")
    ap.add_argument("--out-dir", "--out", dest="out_dir", type=Path, default=None)
    ap.add_argument("--dpi", type=int, default=300)
    ap.add_argument("--crop-dpi", type=int, default=500)
    ap.add_argument("--no-auto-crops", action="store_true")
    ap.add_argument("--proj-guides", action="store_true", help="Overlay red H / blue V projection guides from DXF")
    ap.add_argument("--findings", type=Path, default=None, help="Findings JSON from sheet_scan.py or custom list to overlay red boxes & numbered crops")
    ap.add_argument("--finding-pad", type=float, default=18.0, help="Crop padding around each finding in mm")
    ap.add_argument("--crop", action="append", default=[], help="name:x0,y0,x1,y1 (bottom-left mm)")
    dp.add_profile_args(ap)
    args = ap.parse_args()
    prof = dp.profile_from_args(args)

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
            findings=args.findings,
            finding_pad_mm=args.finding_pad,
            profile=prof, layout_name=args.layout_name,
        )
        for k, v in outs.items():
            print(f"  [{k}] {v}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, TypeError, KeyError, IndexError, ArithmeticError) as exc:
        print(json.dumps({"status": "UNVERIFIED", "reason": str(exc)}, ensure_ascii=False))
        raise SystemExit(2)
