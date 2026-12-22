"""Sampled first-angle projections of a vectorized boolean predicate.

X right, Y up, Z toward the front observer. Black and blue are estimated
visible and hidden edges. Pink marks material sampled on a section plane.
Grid spacing, slopes and coincident projections can add or omit edges.
Verify critical dimensions independently. Treat X, Y, Z as read-only.
"""
from __future__ import annotations

from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw


def _project_axis(vol: np.ndarray, axis: int, flip_depth: bool = False):
    """Project 3D boolean voxel grid along `axis` to extract crisp silhouette, crease, and occluded edge maps.

    Uses silhouette + depth-step jump + depth-slope (2nd-difference crease) detection so smooth curved
    cylinders stay clean white instead of staircase-banding, while sharp intersections (like plane-cylinder
    y_join=40.55) and internal hidden cavities pop out as crisp 1-px lines!
    """
    v = np.moveaxis(vol, axis, 0)  # depth axis = 0 -> shape (nd, h, w)
    if flip_depth:
        v = v[::-1]
    nd, h, w = v.shape
    any_occ = v.any(axis=0)
    first_d = np.where(any_occ, np.argmax(v, axis=0), nd).astype(np.float32)

    # 1) Visible silhouette + large depth-jump edges (occluding step >= 3 voxels)
    vis = np.zeros((h, w), dtype=bool)
    vis[:-1, :] |= (any_occ[:-1, :] != any_occ[1:, :])
    vis[:, :-1] |= (any_occ[:, :-1] != any_occ[:, 1:])
    both_v = any_occ[:-1, :] & any_occ[1:, :]
    both_h = any_occ[:, :-1] & any_occ[:, 1:]
    vis[:-1, :] |= both_v & (np.abs(first_d[:-1, :] - first_d[1:, :]) >= 3.0)
    vis[:, :-1] |= both_h & (np.abs(first_d[:, :-1] - first_d[:, 1:]) >= 3.0)

    # 2) Visible sharp crease edges (plane-to-cylinder or plane-to-plane slope discontinuity)
    # 2nd difference along Y and X where all 3 neighbors are occupied
    occ3_y = any_occ[:-2, :] & any_occ[1:-1, :] & any_occ[2:, :]
    occ3_x = any_occ[:, :-2] & any_occ[:, 1:-1] & any_occ[:, 2:]
    d2_y = np.abs(first_d[:-2, :] - 2.0 * first_d[1:-1, :] + first_d[2:, :])
    d2_x = np.abs(first_d[:, :-2] - 2.0 * first_d[:, 1:-1] + first_d[:, 2:])
    # Smoothly curved cylinder has tiny curvature except right at tangent; sharp crease has abrupt slope jump
    vis[1:-1, :] |= occ3_y & (d2_y >= 1.5) & (np.abs(first_d[2:, :] - first_d[:-2, :]) >= 2.0)
    vis[:, 1:-1] |= occ3_x & (d2_x >= 1.5) & (np.abs(first_d[:, 2:] - first_d[:, :-2]) >= 2.0)

    # 3) Hidden internal edges: detect depth intervals (back surface, transition count, AND transition depth shifts!)
    # Count how many solid->void->solid transitions occur along each ray (layer count) + rear silhouette + weighted depth sum
    edges_3d = (v[:-1, :, :] != v[1:, :, :])
    trans = edges_3d.sum(axis=0)  # parity/topology change across ray!
    d_idx = np.arange(nd - 1, dtype=np.float32)[:, None, None]
    trans_dsum = np.einsum("ijk,i->jk", edges_3d, d_idx[:, 0, 0], dtype=np.float32)  # catches internal height/step jumps even when transition count is equal!
    last_d = np.where(any_occ, (nd - 1) - np.argmax(v[::-1], axis=0), -1).astype(np.float32)

    hid = np.zeros((h, w), dtype=bool)
    # Topology jump (e.g., entering an internal bore, groove, slot, or hidden boss/column behind front wall!)
    hid[:-1, :] |= (trans[:-1, :] != trans[1:, :])
    hid[:, :-1] |= (trans[:, :-1] != trans[:, 1:])
    # Internal step depth jump >= 3 voxels (e.g., hidden rib/step behind an overhanging boss with equal ray parity!)
    same_tv = (trans[:-1, :] == trans[1:, :]) & (trans[:-1, :] >= 3)
    same_th = (trans[:, :-1] == trans[:, 1:]) & (trans[:, :-1] >= 3)
    hid[:-1, :] |= same_tv & (np.abs(trans_dsum[:-1, :] - trans_dsum[1:, :]) >= 4.0)
    hid[:, :-1] |= same_th & (np.abs(trans_dsum[:, :-1] - trans_dsum[:, 1:]) >= 4.0)
    # Rear-surface depth jump >= 3 voxels (e.g., hidden rear step/column/boss behind flange!)
    hid[:-1, :] |= both_v & (np.abs(last_d[:-1, :] - last_d[1:, :]) >= 3.0)
    hid[:, :-1] |= both_h & (np.abs(last_d[:, :-1] - last_d[:, 1:]) >= 3.0)

    vis_pad = vis.copy()
    vis_pad[1:, :] |= vis[:-1, :]
    vis_pad[:-1, :] |= vis[1:, :]
    vis_pad[:, 1:] |= vis[:, :-1]
    vis_pad[:, :-1] |= vis[:, 1:]
    hid &= (~vis_pad)
    return vis, hid


def render_first_angle_truth(solid_fn, bounds: tuple[tuple[float, float], tuple[float, float], tuple[float, float]],
                             out_png: Path, step: float = 0.5, front_section_z0: bool = True,
                             left_section_x0: bool = False,
                             title: str = "Sampled First-Angle Projection"):
    """Evaluate solid_fn(X, Y, Z) on a 3D grid and save a crisp First-Angle 3-view reference sheet."""
    if not np.isfinite(step) or step <= 0:
        raise ValueError("step must be positive and finite")
    if any(not np.isfinite([lo, hi]).all() or hi <= lo for lo, hi in bounds):
        raise ValueError("bounds must contain finite increasing pairs")
    (x0, x1), (y0, y1), (z0, z1) = bounds
    xs = np.arange(x0 - 2.0, x1 + 2.0 + step, step)
    ys = np.arange(y0 - 2.0, y1 + 2.0 + step, step)
    zs = np.arange(z0 - 2.0, z1 + 2.0 + step, step)
    # Preserve the full shape without allocating three dense coordinate arrays.
    X, Y, Z = np.broadcast_arrays(xs[:, None, None], ys[None, :, None], zs[None, None, :])
    for grid in (X, Y, Z):
        grid.flags.writeable = False
    vol = np.asarray(solid_fn(X, Y, Z), dtype=bool)
    if vol.shape != X.shape:
        raise ValueError("solid_fn must return a boolean volume matching the coordinate grid")

    # 1) FRONT VIEW: X horizontal (left->right), Y vertical (top=+Y), looking +Z -> -Z (flip_depth=True)
    if front_section_z0:
        z_cut_idx = int(np.argmin(np.abs(zs - 0.0)))
        vol_rear = vol.copy()
        vol_rear[:, :, z_cut_idx + 1:] = False
        f_vis, f_hid = _project_axis(vol_rear, axis=2, flip_depth=True)
        f_cut = vol[:, :, z_cut_idx]
    else:
        f_vis, f_hid = _project_axis(vol, axis=2, flip_depth=True)
        f_cut = np.zeros_like(f_vis)
    # Transpose (nx, ny) -> image (row=y flipped top-down, col=x)
    f_vis = f_vis.T[::-1, :]
    f_hid = f_hid.T[::-1, :]
    f_cut = f_cut.T[::-1, :]

    # 2) TOP VIEW: X horizontal (left->right), Z vertical (top=-Z back, bottom=+Z front), looking +Y -> -Y (flip_depth=True)
    t_vis, t_hid = _project_axis(vol, axis=1, flip_depth=True)
    # t_vis shape (nx, nz) -> transpose (nz, nx): row 0 = z0 (back, top of Top View), row -1 = z1 (front, bottom of Top View)!
    t_vis = t_vis.T
    t_hid = t_hid.T

    # 3) LEFT VIEW: Z horizontal (left=-Z back, right=+Z front), Y vertical (top=+Y), looking -X -> +X (flip_depth=False)
    if left_section_x0:
        x_cut_idx = int(np.argmin(np.abs(xs - 0.0)))
        vol_right = vol.copy()
        vol_right[:x_cut_idx, :, :] = False
        l_vis, l_hid = _project_axis(vol_right, axis=0, flip_depth=False)
        l_cut = vol[x_cut_idx, :, :]
        l_cut = l_cut[::-1, :]
    else:
        l_vis, l_hid = _project_axis(vol, axis=0, flip_depth=False)
        l_cut = None
    # l_vis shape (ny, nz) -> flip Y so row 0 = y1 (top): col 0 = z0 (back, left), col -1 = z1 (front, right)!
    l_vis = l_vis[::-1, :]
    l_hid = l_hid[::-1, :]

    def _to_rgb(vis, hid, cut=None):
        h, w = vis.shape
        arr = np.full((h, w, 3), 255, dtype=np.uint8)
        if cut is not None:
            # Light pink/gray tint for sectioned solid material on cut plane
            arr[cut] = (242, 232, 232)
        arr[hid] = (40, 110, 230)  # Blue = hidden occluded edges (03_细虚线_不可见)
        arr[vis] = (0, 0, 0)       # Black = visible edges (01_粗实线_轮廓)
        return Image.fromarray(arr)

    im_f = _to_rgb(f_vis, f_hid, f_cut if front_section_z0 else None)
    im_t = _to_rgb(t_vis, t_hid)
    im_l = _to_rgb(l_vis, l_hid, l_cut if left_section_x0 else None)

    # Assemble strict First-Angle sheet (Front top-left, Left top-right, Top bottom-left) with 2x scale & alignment guides
    scale = 2
    im_f = im_f.resize((im_f.width * scale, im_f.height * scale), Image.NEAREST)
    im_t = im_t.resize((im_t.width * scale, im_t.height * scale), Image.NEAREST)
    im_l = im_l.resize((im_l.width * scale, im_l.height * scale), Image.NEAREST)

    pad, gap = 40, 50
    W = pad * 2 + im_f.width + gap + im_l.width
    H = pad * 2 + im_f.height + gap + im_t.height + 30
    canvas = Image.new("RGB", (W, H), (255, 255, 255))
    canvas.paste(im_f, (pad, pad + 25))
    canvas.paste(im_l, (pad + im_f.width + gap, pad + 25))
    canvas.paste(im_t, (pad, pad + 25 + im_f.height + gap))

    draw = ImageDraw.Draw(canvas)
    safe_title = title.replace("\u2014", "-").replace("\u2013", "-")
    draw.text((pad, 10), f"{safe_title}  [BLACK=Visible 01 | BLUE=Hidden 03 | PINK=Cut Solid]", fill=(20, 20, 20))
    draw.text((pad, pad + 8), "Front View (Z=0 Section)" if front_section_z0 else "Front View", fill=(80, 0, 0))
    draw.text((pad + im_f.width + gap, pad + 8),
              "Left View (X=0 Section A-A)" if left_section_x0 else "Left View (-X -> +X)", fill=(0, 80, 0))
    draw.text((pad, pad + 25 + im_f.height + gap - 16), "Top View (+Y -> -Y)", fill=(0, 0, 120))

    out_png.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(str(out_png))
    return out_png
