"""Backend-neutral drawing operations and mechanically shared drafting macros."""
from __future__ import annotations
from dataclasses import dataclass
from typing import Protocol, runtime_checkable
import math

from gb_spec import PAPER_SPECS


@dataclass(frozen=True)
class BackendCapabilities:
    native_dimensions: bool = False
    native_dwg: bool = False
    plotted_pdf: bool = False


@runtime_checkable
class DrawingCanvas(Protocol):
    """Operations required by the first group of portable drawing macros."""
    capabilities: BackendCapabilities

    def line(self, a, b, layer="01_粗实线_轮廓", ltscale=None): ...
    def poly(self, pts, closed=False, layer="01_粗实线_轮廓"): ...
    def circle(self, c, r, layer="01_粗实线_轮廓", ltscale=None): ...
    def arc(self, c, r, a_deg, b_deg, layer="01_粗实线_轮廓"): ...
    def mtext(self, text, xy, height=3.5, width=0., attach=5, layer="10_文字与技术要求", rot_deg=0.): ...
    def hatch_polygon(self, pts, angle_deg=0., scale=1., layer="06_剖面线", inner_loops=None): ...


def valid_radius(value):
    """Validate before recording or mutating a CAD document."""
    try:
        ok = not isinstance(value, bool) and math.isfinite(value) and value > 0
    except (ValueError, TypeError, OverflowError):
        ok = False
    if not ok:
        raise ValueError("expected a positive finite radius")
    return value


def checked_point(point, *, planar=False):
    if isinstance(point, (dict, set, frozenset, str, bytes)):
        raise ValueError("expected ordered coordinates")
    try:
        xyz = tuple(point)
        if len(xyz) in ((2,) if planar else (2, 3)) and all(
                not isinstance(x, bool) and math.isfinite(x) for x in xyz):
            return xyz
    except (TypeError, ValueError, OverflowError):
        pass
    raise ValueError("invalid drawing point")


def checked_hatch(outer, inner, angle, scale):
    """Reject malformed loops before either backend emits the first entity."""
    def ring(points):
        if isinstance(points, (dict, set, frozenset)):
            raise ValueError("expected ordered hatch boundary")
        try:
            coords = tuple(checked_point(p, planar=True) for p in points)
        except TypeError as exc:
            raise ValueError("invalid hatch boundary") from exc
        if len(set(coords)) < 3:
            raise ValueError("expected three distinct boundary points")
        return coords

    checked_point((angle, scale))
    valid_radius(scale)
    outer = ring(outer)
    holes = []
    for loop in (() if inner is None else inner):
        if isinstance(loop, tuple) and len(loop) == 2 and isinstance(loop[1], (int, float)):
            holes.append((checked_point(loop[0]), valid_radius(loop[1])))
        else:
            holes.append(ring(loop))
    return outer, tuple(holes)


class GBDraftingMixin:
    """Paper-space macros. Implement the DrawingCanvas primitives and paper settings."""

    def hidden_line(self, a, b):
        """Explicit invisible-outline dashed line (GB/T 4457.4 02.1) with guaranteed visible dashes."""
        return self.line(a, b, "03_细虚线_不可见")

    def rect(self, x0: float, y0: float, x1: float, y1: float, layer: str = "01_粗实线_轮廓"):
        return self.poly([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], True, layer)

    def make_wavy_pts(self, a, b, amp: float = 0.7, cycles: float = 1.5, npts: int = 32):
        dx, dy = b[0] - a[0], b[1] - a[1]
        L = math.hypot(dx, dy)
        if L < 1e-4:
            return [a, b]
        ux, uy = dx / L, dy / L
        nx, ny = -uy, ux
        return [
            (a[0] + dx * (i / npts) + nx * amp * math.sin(2.0 * math.pi * cycles * (i / npts)),
             a[1] + dy * (i / npts) + ny * amp * math.sin(2.0 * math.pi * cycles * (i / npts)))
            for i in range(npts + 1)
        ]

    def wavy_break(self, a, b, amp: float = 0.8, cycles: float = 1.5, layer: str = "02_细实线_一般"):
        pts = self.make_wavy_pts(a, b, amp=amp, cycles=cycles, npts=max(24, int(cycles * 16)))
        return self.poly(pts, False, layer)

    def slot(self, center, half_span: float, radius: float, layer: str = "01_粗实线_轮廓",
             horizontal: bool = True, draw_cl: bool = True, overshoot: float = 2.5):
        """Draw an exact obround slot (长圆槽) with optional thin-chain centerlines."""
        cx, cy = center
        if horizontal:
            c1 = (cx - half_span, cy)
            c2 = (cx + half_span, cy)
            self.line((c1[0], cy + radius), (c2[0], cy + radius), layer)
            self.line((c1[0], cy - radius), (c2[0], cy - radius), layer)
            self.arc(c1, radius, 90.0, 270.0, layer)
            self.arc(c2, radius, -90.0, 90.0, layer)
            if draw_cl:
                self.centerline((c1[0] - radius, cy), (c2[0] + radius, cy), overshoot=overshoot)
                self.centerline((c1[0], cy - radius), (c1[0], cy + radius), overshoot=overshoot)
                self.centerline((c2[0], cy - radius), (c2[0], cy + radius), overshoot=overshoot)
        else:
            c1 = (cx, cy - half_span)
            c2 = (cx, cy + half_span)
            self.line((cx - radius, c1[1]), (cx - radius, c2[1]), layer)
            self.line((cx + radius, c1[1]), (cx + radius, c2[1]), layer)
            self.arc(c1, radius, 180.0, 360.0, layer)
            self.arc(c2, radius, 0.0, 180.0, layer)
            if draw_cl:
                self.centerline((cx, c1[1] - radius), (cx, c2[1] + radius), overshoot=overshoot)
                self.centerline((cx - radius, c1[1]), (cx + radius, c1[1]), overshoot=overshoot)
                self.centerline((cx - radius, c2[1]), (cx + radius, c2[1]), overshoot=overshoot)

    def detail_circle(self, center, radius: float, label: str, label_xy):
        """Draw GB/T 4458.1-2002 thin solid detail callout circle & Roman numeral."""
        self.circle(center, radius, "02_细实线_一般")
        th = 3.5 if self.a4_compact else 5.0
        self.mtext(label, label_xy, height=th, attach=5, layer="10_文字与技术要求")

    def draw_ext_thread_stud(self, tf, r_maj: float, r_min: float, r_groove: float,
                             z_base: float, z_groove: float, z_top: float, chamf: float = 1.0,
                             pointing_up: bool = True):
        """Draw GB/T 4459.1-1995 compliant external thread stud (thick chamfer ridge, exact minor-line stop!)."""
        sgn = 1.0 if pointing_up else -1.0
        z_gr = z_base + sgn * z_groove
        z_ch = z_top - sgn * chamf
        z_hit = z_ch + sgn * (r_maj - r_min)
        if z_groove > 1e-3:
            self.line(tf(-r_groove, z_base), tf(-r_groove, z_gr), "01_粗实线_轮廓")
            self.line(tf(r_groove, z_base), tf(r_groove, z_gr), "01_粗实线_轮廓")
        self.line(tf(-r_maj, z_gr), tf(r_maj, z_gr), "01_粗实线_轮廓")
        self.line(tf(-r_maj, z_gr), tf(-r_maj, z_ch), "01_粗实线_轮廓")
        self.line(tf(r_maj, z_gr), tf(r_maj, z_ch), "01_粗实线_轮廓")
        self.line(tf(-r_maj, z_ch), tf(r_maj, z_ch), "01_粗实线_轮廓")
        self.line(tf(-r_maj, z_ch), tf(-(r_maj - chamf), z_top), "01_粗实线_轮廓")
        self.line(tf(r_maj, z_ch), tf(r_maj - chamf, z_top), "01_粗实线_轮廓")
        self.line(tf(-(r_maj - chamf), z_top), tf(r_maj - chamf, z_top), "01_粗实线_轮廓")
        self.line(tf(-r_min, z_gr), tf(-r_min, z_hit), "02_细实线_一般")
        self.line(tf(r_min, z_gr), tf(r_min, z_hit), "02_细实线_一般")

    def draw_int_thread_hole(self, tf, r_maj: float, r_min: float, depth_thread: float,
                             depth_drill: float | None = None, z_top: float = 0.0,
                             pointing_down: bool = True, through: bool = False,
                             draw_cl: bool = True, overshoot: float = 2.5):
        """Draw GB/T 4459.1-1995 internal tapped hole in section view (through or blind with 120-deg drill cone).
        tf(r, z) maps local (radial, axial) to sheet (x, y).
        """
        sgn = -1.0 if pointing_down else 1.0
        z_th = z_top + sgn * depth_thread
        if through:
            # Minor bore (thick 0.50) + major crest (thin 0.25) all the way through
            self.line(tf(-r_min, z_top), tf(-r_min, z_th), "01_粗实线_轮廓")
            self.line(tf(r_min, z_top), tf(r_min, z_th), "01_粗实线_轮廓")
            self.line(tf(-r_maj, z_top), tf(-r_maj, z_th), "02_细实线_一般")
            self.line(tf(r_maj, z_top), tf(r_maj, z_th), "02_细实线_一般")
            if draw_cl:
                self.centerline(tf(0.0, z_top), tf(0.0, z_th), overshoot=overshoot)
        else:
            d_dr = depth_drill if depth_drill is not None else (depth_thread + max(2.5, r_maj * 0.5))
            z_dr = z_top + sgn * d_dr
            cone_h = r_min / math.tan(math.radians(60.0))  # 120-deg drill point
            z_tip = z_dr + sgn * cone_h
            # Minor bore (thick) to drill cylinder bottom + 120-deg cone
            self.line(tf(-r_min, z_top), tf(-r_min, z_dr), "01_粗实线_轮廓")
            self.line(tf(r_min, z_top), tf(r_min, z_dr), "01_粗实线_轮廓")
            self.line(tf(-r_min, z_dr), tf(r_min, z_dr), "01_粗实线_轮廓")
            self.line(tf(-r_min, z_dr), tf(0.0, z_tip), "01_粗实线_轮廓")
            self.line(tf(r_min, z_dr), tf(0.0, z_tip), "01_粗实线_轮廓")
            # Major thread crest (thin) stopping at thread termination line (thick)
            self.line(tf(-r_maj, z_top), tf(-r_maj, z_th), "02_细实线_一般")
            self.line(tf(r_maj, z_top), tf(r_maj, z_th), "02_细实线_一般")
            self.line(tf(-r_maj, z_th), tf(r_maj, z_th), "01_粗实线_轮廓")
            if draw_cl:
                self.centerline(tf(0.0, z_top), tf(0.0, z_tip), overshoot=overshoot)

    def draw_thread_plan(self, center, r_maj: float, r_min: float, internal: bool = True,
                         draw_cl: bool = True, overshoot: float = 2.5):
        """Draw GB/T 4459.1-1995 end-view thread representation (full thick circle + 3/4 thin arc)."""
        if internal:
            self.circle(center, r_min, "01_粗实线_轮廓")
            self.arc(center, r_maj, -15.0, 255.0, "02_细实线_一般")
        else:
            self.circle(center, r_maj, "01_粗实线_轮廓")
            self.arc(center, r_min, -15.0, 255.0, "02_细实线_一般")
        if draw_cl:
            self.circle_centerlines(center, r_maj, overshoot=overshoot)

    def draw_counterbore_section(self, tf, r_hole: float, r_cbore: float,
                                 z_top: float, depth_cbore: float, z_bot: float,
                                 draw_cl: bool = True, overshoot: float = 2.5,
                                 *, show_rear_edge: bool = True):
        """Separate the two cut lands from the back rim visible in a projected view."""
        if type(show_rear_edge) is not bool:
            raise ValueError("show_rear_edge must be boolean")
        if (any(type(v) not in (int, float) or not math.isfinite(v)
                for v in (z_bot, z_top, r_hole, r_cbore, depth_cbore))
                or not 0 < r_hole < r_cbore or not 0 < depth_cbore < abs(z_bot-z_top)):
            raise ValueError("invalid radii or depth for through-hole counterbore")
        sgn = -1.0 if z_bot < z_top else 1.0
        z_cb = z_top + sgn * depth_cbore
        self.line(tf(-r_cbore, z_top), tf(-r_cbore, z_cb), "01_粗实线_轮廓")
        self.line(tf(r_cbore, z_top), tf(r_cbore, z_cb), "01_粗实线_轮廓")
        # Only the annular shoulders lie in the axial cut. The opening stays clear.
        self.line(tf(-r_cbore, z_cb), tf(-r_hole, z_cb), "01_粗实线_轮廓")
        self.line(tf(r_hole, z_cb), tf(r_cbore, z_cb), "01_粗实线_轮廓")
        if show_rear_edge:
            self.line(tf(-r_hole, z_cb), tf(r_hole, z_cb), "01_粗实线_轮廓")
        self.line(tf(-r_hole, z_cb), tf(-r_hole, z_bot), "01_粗实线_轮廓")
        self.line(tf(r_hole, z_cb), tf(r_hole, z_bot), "01_粗实线_轮廓")
        if draw_cl:
            self.centerline(tf(0.0, z_top), tf(0.0, z_bot), overshoot=overshoot)

    def pcd_holes(self, center, pcd_r: float, hole_r: float, count: int,
                  start_angle_deg: float = 0.0, cbore_r: float | None = None,
                  cbore_hidden: bool = False,
                  internal_thread_r_maj: float | None = None,
                  draw_pcd: bool = True, draw_cl: bool = True):
        """Draw evenly spaced bolt-circle holes (plain, counterbored, or tapped) + PCD & radial centerlines.
        Set cbore_hidden=True when counterbores lie on the FAR side of the flange in First-Angle projection!
        """
        cx, cy = center
        if draw_pcd:
            self.circle(center, pcd_r, "04_细点画线_中心")
        centers = []
        max_r = max(hole_r, cbore_r or 0.0, internal_thread_r_maj or 0.0)
        cb_layer = "03_细虚线_不可见" if cbore_hidden else "01_粗实线_轮廓"
        for i in range(count):
            ang = math.radians(start_angle_deg + i * (360.0 / count))
            hx = cx + pcd_r * math.cos(ang)
            hy = cy + pcd_r * math.sin(ang)
            centers.append((hx, hy))
            if internal_thread_r_maj is not None:
                self.draw_thread_plan((hx, hy), internal_thread_r_maj, hole_r, internal=True, draw_cl=False)
            else:
                self.circle((hx, hy), hole_r, "01_粗实线_轮廓")
                if cbore_r is not None:
                    self.circle((hx, hy), cbore_r, cb_layer)
            if draw_cl:
                ext = max(2.0, min(3.5, max_r * 0.8))
                ux, uy = math.cos(ang), math.sin(ang)
                self.centerline((hx - ux * (max_r + ext), hy - uy * (max_r + ext)),
                                (hx + ux * (max_r + ext), hy + uy * (max_r + ext)), overshoot=0.0)
        return centers

    def project_revolved_left_view(self, center, features: list[tuple[float, float, float, str]],
                                   view_dir: str = "left", draw_cl: bool = True, overshoot: float = 5.0):
        """Single-source First-Angle Left/Right View projector for revolved parts using exact 3D axial solid coverage.

        features: list of (radius, x_min, x_max, kind) where kind in ('outer', 'bore').
        view_dir='left' looks from -X -> +X (placed to the RIGHT of Front View in First-Angle projection);
        view_dir='right' looks from +X -> -X (placed to the LEFT of Front View).
        Correctly handles blind bores behind solid walls (where no bore exists at x < x0 -> solid wall occludes!).
        """
        from revolved_edges import revolved_edges
        drawn = revolved_edges(features, view_dir)
        for radius, _, visibility in drawn:
            layer = "03_细虚线_不可见" if visibility == "hidden" else "01_粗实线_轮廓"
            self.circle(center, radius, layer)
        if draw_cl:
            self.circle_centerlines(center, max(item[0] for item in drawn), overshoot=overshoot)
        return drawn

    def draw_keyway_section(self, center, shaft_r: float, width: float, depth: float,
                            hatch_scale: float = 0.8):
        """Draw GB/T 1095/1096 shaft keyway removed cross-section (移出断面图) with exact chord intersection."""
        cx, cy = center
        hw = width / 2.0
        y_int = math.sqrt(max(0.0, shaft_r * shaft_r - hw * hw))
        y_bot = shaft_r - depth
        a_deg = math.degrees(math.atan2(y_int, hw))
        # Outer circular arc from left keyway corner counter-clockwise around bottom to right corner
        self.arc(center, shaft_r, 180.0 - a_deg, 360.0 + a_deg, "01_粗实线_轮廓")
        # Keyway slot walls & bottom
        self.poly([(cx - hw, cy + y_int), (cx - hw, cy + y_bot),
                   (cx + hw, cy + y_bot), (cx + hw, cy + y_int)], False, "01_粗实线_轮廓")
        # Build closed polygon approximation for hatching
        pts = [(cx - hw, cy + y_int), (cx - hw, cy + y_bot), (cx + hw, cy + y_bot), (cx + hw, cy + y_int)]
        n_arc = 48
        a0 = math.radians(a_deg)
        a1 = math.radians(180.0 - a_deg)
        # Go clockwise from a0 down through 0, -90, -180 to 180-a_deg (i.e. a0 -> -(180+a_deg))
        a_end = math.radians(-(180.0 + a_deg))
        for k in range(1, n_arc):
            ang = a0 + (a_end - a0) * (k / n_arc)
            pts.append((cx + shaft_r * math.cos(ang), cy + shaft_r * math.sin(ang)))
        self.hatch_polygon(pts, angle_deg=0.0, scale=hatch_scale)
        self.circle_centerlines(center, shaft_r, overshoot=3.0)
        return {"y_int": y_int, "y_bot": y_bot}

    def draw_bearing_simplified(self, x0: float, y_cl: float, width: float, r_in: float, r_out: float,
                                side: str = "both"):
        """Draw GB/T 4459.7 simplified rolling bearing (rectangle + crossed thin diagonals) for assemblies."""
        sides = (1.0, -1.0) if side == "both" else ((1.0,) if side == "top" else (-1.0,))
        for s in sides:
            ya = y_cl + s * r_in
            yb = y_cl + s * r_out
            y0, y1 = min(ya, yb), max(ya, yb)
            self.rect(x0, y0, x0 + width, y1, "01_粗实线_轮廓")
            self.line((x0, y0), (x0 + width, y1), "02_细实线_一般")
            self.line((x0, y1), (x0 + width, y0), "02_细实线_一般")

    def draw_hex_bolt_head(self, base_center, flats_s: float, head_h: float, axis_dir=(0.0, 1.0)):
        """Draw simplified GB/T hex bolt head / nut silhouette (unsectioned) for assembly drawings."""
        bx, by = base_center
        ux, uy = axis_dir
        L = math.hypot(ux, uy) or 1.0
        ux, uy = ux / L, uy / L
        tx, ty = -uy, ux
        hw = flats_s / 2.0
        iw = flats_s / 4.0

        def pt(t, a):
            return (bx + tx * t + ux * a, by + ty * t + uy * a)

        self.poly([pt(-hw, 0), pt(hw, 0), pt(hw, head_h), pt(-hw, head_h)], True, "01_粗实线_轮廓")
        self.line(pt(-iw, 0), pt(-iw, head_h), "01_粗实线_轮廓")
        self.line(pt(iw, 0), pt(iw, head_h), "01_粗实线_轮廓")

    def centerline(self, a, b, overshoot: float = 3.0):
        """Draw thin chain centerline (GB/T 4457.4 04.1) extending 2..5 mm past both endpoints."""
        dx, dy = b[0] - a[0], b[1] - a[1]
        L = math.hypot(dx, dy)
        if L < 1e-4:
            return None
        ux, uy = dx / L, dy / L
        p1 = (a[0] - ux * overshoot, a[1] - uy * overshoot)
        p2 = (b[0] + ux * overshoot, b[1] + uy * overshoot)
        total_L = L + 2.0 * overshoot
        lts = round(max(0.08, min(0.42, total_L / 36.0)), 3)
        return self.line(p1, p2, "04_细点画线_中心", ltscale=lts)

    def circle_centerlines(self, c, r: float, overshoot: float = 3.0):
        """Draw thin chain cross centerlines (CENTER2) whose LONG DASHES intersect at the exact circle center."""
        ext = max(2.2, min(overshoot, 4.0))
        total_L = 2.0 * (r + ext)
        lts = round(max(0.09, min(0.40, total_L / 62.0)), 3)
        self.line((c[0] - r - ext, c[1]), (c[0] + r + ext, c[1]), "04_细点画线_中心", ltscale=lts)
        self.line((c[0], c[1] - r - ext), (c[0], c[1] + r + ext), "04_细点画线_中心", ltscale=lts)

    def grouped_plate_projection(self, features, bottom, top):
        """One or two diameters with a unique radius in each projected column."""
        points = [(checked_point(f["center"],planar=True),valid_radius(f["radius"])) for f in features]
        xs = sorted({p[0] for p,r in points})
        ys = sorted({p[1] for p,r in points})
        columns = sorted({(p[0],r) for p,r in points})
        if (not points or len({p for p,r in points})!=len(points) or top<=bottom
                or max(len(xs),len(ys))>4 or len(columns)!=len(xs)
                or (max(len(xs),len(ys))>2 and len(points)!=len(xs)*len(ys))
                or max(p[1]+r for p,r in points)+6+1e-5>=bottom
                or any(b-a<=2*max(r for p,r in points)+6+1e-5
                       for seq in (xs,ys) for a,b in zip(seq,seq[1:]))):
            raise ValueError("ambiguous columns or insufficient centerline clearance")
        for p,r in points:
            self.circle(p,r)
            self.circle_centerlines(p,r)
        for x,r in columns:
            for u in (x-r,x+r):
                self.hidden_line((u,bottom),(u,top))
            factor = round(max(.09,min(.40,(top-bottom+6)/62)),3)
            self.line((x,bottom-3),(x,top+3),"04_细点画线_中心",ltscale=factor)

    def plate_hole_projection(self, centers, radius, bottom, top):
        """Draw equal through holes and their aligned thickness projection in paper mm.

        Supply all face centers together. Rows in a column share one axis and two walls.
        Draw the two rectangular outlines separately. Leave room for both
        3 mm centerline extensions between adjacent holes and between views.
        """
        points = [checked_point(p, planar=True) for p in centers]
        r = valid_radius(radius)
        y0, y1 = checked_point((bottom, top))
        xs = sorted({x for x, y in points})
        ys = sorted({y for x, y in points})
        if (not points or len(points) != len(set(points)) or y1 <= y0
                or len(xs) > 2 or len(ys) > 2 or len(points) != len(xs)*len(ys)
                or any(b-a <= 2*r+6+1e-5 for seq in (xs, ys) for a, b in zip(seq, seq[1:]))
                or not (ys[-1]+r+6+1e-5 < y0 or ys[0]-r-6-1e-5 > y1)):
            raise ValueError("invalid grid or insufficient centerline clearance")
        for p in points:
            self.circle(p, r)
            self.circle_centerlines(p, r)
        for x in xs:
            for u in (x-r, x+r):
                self.hidden_line((u, y0), (u, y1))
            # Keep a long central dash and short strokes on thin plates.
            factor = round(max(.09, min(.40, (y1-y0+6)/62)), 3)
            self.line((x, y0-3), (x, y1+3), "04_细点画线_中心", ltscale=factor)

    def draw_view_title(self, title: str, xy, scale_str: str | None = None, height: float | None = None):
        """Draw GB/T 4458.1 section/detail view caption (e.g. 'A—A', 'Ⅰ', optional scale below)."""
        th = (3.5 if self.a4_compact else 5.0) if height is None else float(height)
        self.mtext(title, xy, height=th, attach=5, layer="10_文字与技术要求")
        if scale_str:
            sh = 2.5 if self.a4_compact else 3.5
            self.mtext(scale_str, (xy[0], xy[1] - th * 1.15), height=sh, attach=5, layer="10_文字与技术要求")

    def _role_text(self, role, *args, **kwargs):
        if role in getattr(self, "font_roles", {}):
            kwargs["role"] = role
        return self.mtext(*args, **kwargs)

    def draw_tech_notes(self, notes: list[str], top_left_xy, width: float = 82.0,
                        heading: str = "技术要求", heading_h: float | None = None,
                        body_h: float | None = None):
        """Draw GB/T-compliant numbered Technical Requirements block with explicit \\P line breaks."""
        hh = (3.5 if self.a4_compact else 5.0) if heading_h is None else float(heading_h)
        bh = (2.5 if self.a4_compact else 3.5) if body_h is None else float(body_h)
        if body_h is None:
            note = getattr(self, "font_roles", {}).get("notes", getattr(self,"lettering",None))
            if note and note.name == "custom":
                bh = note.note
        x0, y0 = top_left_xy
        self._role_text("notes", heading, (x0, y0), height=hh, width=0.0, attach=1, layer="10_文字与技术要求")
        formatted = []
        for idx, line_txt in enumerate(notes, 1):
            s = line_txt.strip()
            if not (len(s) >= 2 and s[0].isdigit() and s[1] in ".、)"):
                s = f"{idx}.{s}"
            formatted.append(s)
        body = "\\P".join(formatted)
        self._role_text("notes", body, (x0, y0 - hh * 1.45), height=bh, width=float(width), attach=1, layer="10_文字与技术要求")

    def draw_frame_and_titleblock(self, title: str, drawing_no: str, material: str,
                                  scale_str: str, project: str = "",
                                  sheet_cur: int = 1, sheet_total: int = 1):
        W, H = self.spec["w"], self.spec["h"]
        a, c = self.spec["a"], self.spec["c"]
        self.rect(0, 0, W, H, "12_图框与标题栏_细")
        self.rect(a, c, W - c, H - c, "11_图框与标题栏_粗")

        if self.a4_compact:
            tb_w, tb_h = 180.0, 32.0
        else:
            tb_w, tb_h = 180.0, 56.0
        tx0, ty0 = (W - c) - tb_w, c
        tx1, ty1 = W - c, c + tb_h

        # Centering marks (GB/T 14689-2008)
        mx, my = W / 2.0, H / 2.0
        self.line((mx, H), (mx, H - c - 5.0), "11_图框与标题栏_粗")
        self.line((W, my), (W - c - 5.0, my), "11_图框与标题栏_粗")
        self.line((a - 5.0, my), (a + 5.0, my), "11_图框与标题栏_粗")
        if tx0 <= mx <= tx1:
            self.line((mx, 0.0), (mx, c), "11_图框与标题栏_粗")
        else:
            self.line((mx, 0.0), (mx, c + 5.0), "11_图框与标题栏_粗")

        # Title block outer border (0.50 mm thick) + inner lines (0.25 mm thin)
        self.rect(tx0, ty0, tx1, ty1, "11_图框与标题栏_粗")
        thin = "12_图框与标题栏_细"

        if self.a4_compact:
            # GB/T 10609.1-2008 compliant 180 x 32 mm A4 simplified title block
            self.line((tx0 + 80, ty0), (tx0 + 80, ty1), thin)
            self.line((tx0 + 130, ty0), (tx0 + 130, ty1), thin)
            for r in (1, 2, 3):
                self.line((tx0, ty0 + r * 8), (tx0 + 130, ty0 + r * 8), thin)
            for x in (12, 28, 40, 52, 68):
                self.line((tx0 + x, ty0), (tx0 + x, ty1), thin)
            for txt, cy in [("设计", 28.0), ("校对", 20.0), ("审核", 12.0), ("批准", 4.0)]:
                self.mtext(txt, (tx0 + 6.0, ty0 + cy), height=2.5, attach=5)
            for txt, cy in [("工艺", 28.0), ("标准化", 20.0), ("制图", 12.0)]:
                self.mtext(txt, (tx0 + 46.0, ty0 + cy), height=2.5, attach=5)

            self.line((tx0 + 96, ty0 + 24), (tx0 + 96, ty1), thin)
            self.line((tx0 + 92, ty0 + 16), (tx0 + 92, ty0 + 24), thin)
            self.line((tx0 + 105, ty0 + 16), (tx0 + 105, ty0 + 24), thin)
            self.line((tx0 + 117, ty0 + 16), (tx0 + 117, ty0 + 24), thin)
            self.line((tx0 + 105, ty0), (tx0 + 105, ty0 + 8), thin)

            self.mtext("材料标记", (tx0 + 88.0, ty0 + 28.0), height=2.5, attach=5)
            self.mtext(material, (tx0 + 113.0, ty0 + 28.0), height=2.5, attach=5)
            self.mtext("比例", (tx0 + 86.0, ty0 + 20.0), height=2.5, attach=5)
            self.mtext(scale_str, (tx0 + 98.5, ty0 + 20.0), height=2.5, attach=5)
            self.mtext("重量", (tx0 + 111.0, ty0 + 20.0), height=2.5, attach=5)
            self.draw_first_angle_symbol(tx0 + 105.0, ty0 + 12.0, H=4.8)
            self.mtext(f"共 {sheet_total} 张", (tx0 + 92.5, ty0 + 4.0), height=2.5, attach=5)
            self.mtext(f"第 {sheet_cur} 张", (tx0 + 117.5, ty0 + 4.0), height=2.5, attach=5)

            self.line((tx0 + 130, ty0 + 24), (tx1, ty0 + 24), thin)
            self.line((tx0 + 130, ty0 + 8), (tx1, ty0 + 8), thin)
            if project:
                self.mtext(project, (tx0 + 155.0, ty0 + 28.0), height=2.5, attach=5)
            title_h = 3.5 if len(title) <= 10 else 2.5
            self._role_text("title", title, (tx0 + 155.0, ty0 + 16.0), height=title_h, attach=5)
            self._role_text("title", drawing_no, (tx0 + 155.0, ty0 + 4.0), height=3.5, attach=5)
        else:
            # Full GB/T 10609.1-2008 180 x 56 mm standard title block (A0-A3)
            self.line((tx0 + 80, ty0), (tx0 + 80, ty1), thin)
            self.line((tx0 + 130, ty0), (tx0 + 130, ty1), thin)

            self.line((tx0, ty0 + 28), (tx0 + 80, ty0 + 28), thin)
            for r in (1, 2, 3):
                self.line((tx0, ty0 + 28 + r * 7), (tx0 + 80, ty0 + 28 + r * 7), thin)
            for x in (10, 20, 30, 50, 66):
                self.line((tx0 + x, ty0 + 28), (tx0 + x, ty1), thin)
            for txt, cx in [("标记", 5), ("处数", 15), ("分区", 25), ("更改文件号", 40), ("签名", 58), ("年月日", 73)]:
                self.mtext(txt, (tx0 + cx, ty0 + 31.5), height=3.5, attach=5)

            for r in (1, 2, 3):
                self.line((tx0, ty0 + r * 7), (tx0 + 80, ty0 + r * 7), thin)
            for x in (12, 28, 40, 52, 68):
                self.line((tx0 + x, ty0), (tx0 + x, ty0 + 28), thin)
            for txt, cy in [("设计", 24.5), ("校对", 17.5), ("审核", 10.5), ("批准", 3.5)]:
                self.mtext(txt, (tx0 + 6.0, ty0 + cy), height=3.5, attach=5)
            for txt, cy in [("工艺", 24.5), ("标准化", 17.5), ("制图", 10.5)]:
                self.mtext(txt, (tx0 + 46.0, ty0 + cy), height=3.5, attach=5)

            for y in (12, 24, 31, 38, 49):
                self.line((tx0 + 80, ty0 + y), (tx0 + 130, ty0 + y), thin)
            self.line((tx0 + 98, ty0 + 24), (tx0 + 98, ty0 + 38), thin)
            self.line((tx0 + 114, ty0 + 24), (tx0 + 114, ty0 + 38), thin)
            self.line((tx0 + 86, ty0 + 24), (tx0 + 86, ty0 + 31), thin)
            self.line((tx0 + 92, ty0 + 24), (tx0 + 92, ty0 + 31), thin)
            self.line((tx0 + 105, ty0), (tx0 + 105, ty0 + 12), thin)

            self.mtext("材料标记", (tx0 + 105, ty0 + 52.5), height=3.5, attach=5)
            if material:
                self.mtext(material, (tx0 + 105, ty0 + 43.5), height=3.5, attach=5)
            self.mtext("阶段标记", (tx0 + 89, ty0 + 34.5), height=3.5, attach=5)
            self.mtext("重量", (tx0 + 106, ty0 + 34.5), height=3.5, attach=5)
            self.mtext("比例", (tx0 + 122, ty0 + 34.5), height=3.5, attach=5)
            self.mtext(scale_str, (tx0 + 122, ty0 + 27.5), height=3.5, attach=5)
            self.draw_first_angle_symbol(tx0 + 105.0, ty0 + 18.0, H=6.0)
            self.mtext(f"共 {sheet_total} 张", (tx0 + 92.5, ty0 + 6.0), height=3.5, attach=5)
            self.mtext(f"第 {sheet_cur} 张", (tx0 + 117.5, ty0 + 6.0), height=3.5, attach=5)

            self.line((tx0 + 130, ty0 + 38), (tx1, ty0 + 38), thin)
            self.line((tx0 + 130, ty0 + 16), (tx1, ty0 + 16), thin)

            if project:
                self.mtext(project, (tx0 + 155, ty0 + 47.0), height=3.5, attach=5)
            title_h = 5.0 if len(title) <= 7 else 3.5
            self._role_text("title", title, (tx0 + 155, ty0 + 27.0), height=title_h, attach=5)
            self._role_text("title", drawing_no, (tx0 + 155, ty0 + 8.0), height=5.0, attach=5)

        return (tx0, ty0, tx1, ty1)

    def draw_first_angle_symbol(self, cx: float, cy: float, H: float = 6.0):
        r_big = H / 2.0
        r_small = H / 4.0
        cone_len = H
        gap = H * 0.45
        total_w = cone_len + gap + H
        x_left = cx - total_w / 2.0
        x_cone_r = x_left + cone_len
        x_circ = x_cone_r + gap + r_big
        ext = max(1.1, H * 0.28)

        self.poly(
            [
                (x_left, cy - r_small),
                (x_cone_r, cy - r_big),
                (x_cone_r, cy + r_big),
                (x_left, cy + r_small),
            ],
            True,
            "12_图框与标题栏_细",
        )
        self.circle((x_circ, cy), r_big, "12_图框与标题栏_细")
        self.circle((x_circ, cy), r_small, "12_图框与标题栏_细")
        self.line((x_left - ext, cy), (x_circ + r_big + ext, cy), "04_细点画线_中心", ltscale=0.14)
        self.line((x_circ, cy - r_big - ext), (x_circ, cy + r_big + ext), "04_细点画线_中心", ltscale=0.11)


class RecordingCanvas(GBDraftingMixin):
    """Record requested operations for offline tests. No drawing or approval output."""
    capabilities = BackendCapabilities()

    def __init__(self, paper="A4", a4_compact=True):
        self.paper = paper
        self.spec = PAPER_SPECS[paper]
        self.a4_compact = bool(a4_compact and paper in ("A4", "A4V"))
        self.operations = []

    def line(self, a, b, layer="01_粗实线_轮廓", ltscale=None):
        self.operations.append(("line", tuple(a), tuple(b), layer, ltscale))

    def poly(self, pts, closed=False, layer="01_粗实线_轮廓"):
        self.operations.append(("poly", tuple(map(tuple, pts)), closed, layer))

    def circle(self, c, r, layer="01_粗实线_轮廓", ltscale=None):
        self.operations.append(("circle", checked_point(c), valid_radius(r), layer, ltscale))

    def arc(self, c, r, a_deg, b_deg, layer="01_粗实线_轮廓"):
        checked_point((a_deg, b_deg))
        self.operations.append(("arc", checked_point(c), valid_radius(r), a_deg, b_deg, layer))

    def mtext(self, text, xy, height=3.5, width=0., attach=5, layer="10_文字与技术要求", rot_deg=0.):
        self.operations.append(("mtext", text, tuple(xy), height, width, attach, layer, rot_deg))

    def hatch_polygon(self, pts, angle_deg=0., scale=1., layer="06_剖面线", inner_loops=None):
        pts, loops = checked_hatch(pts, inner_loops, angle_deg, scale)
        self.operations.append(("hatch_polygon", pts, angle_deg, scale, layer, loops))
