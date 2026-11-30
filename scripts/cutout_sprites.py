"""Chroma-key cutout, despill, 500x500 alignment, and icon generator for Whale Maid sprites."""

from __future__ import annotations

import math
from pathlib import Path
import cv2
import numpy as np
from PIL import Image, ImageDraw

BASE_DIR = Path(__file__).resolve().parent.parent
RAW_DIR = BASE_DIR / "assets" / "raw"
SPRITES_DIR = BASE_DIR / "assets" / "sprites"

CANVAS_SIZE = 500
TARGET_MAX_W = 415
TARGET_MAX_H = 425
ANCHOR_BOTTOM_Y = 476

POSES = [
    ("idle_derpy", ANCHOR_BOTTOM_Y, TARGET_MAX_H),
    ("idle_blink", ANCHOR_BOTTOM_Y, TARGET_MAX_H),
    ("salute_goofy", ANCHOR_BOTTOM_Y, TARGET_MAX_H),
    ("raised_dizzy", 452, 400),
    ("study_blank", ANCHOR_BOTTOM_Y, TARGET_MAX_H),
    ("walk_derpy", ANCHOR_BOTTOM_Y, TARGET_MAX_H),
    ("touch_head", ANCHOR_BOTTOM_Y, TARGET_MAX_H),
    ("sleep", 478, 360),
    ("eat", ANCHOR_BOTTOM_Y, TARGET_MAX_H),
]


def chroma_cutout(img_bgr: np.ndarray) -> np.ndarray:
    """Remove solid green-screen background (including hair/leg pockets) with green despill."""
    b, g, r = cv2.split(img_bgr.astype(np.float32))
    max_rb = np.maximum(r, b)
    g_excess = g - max_rb

    hsv = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2HSV)
    h_ch, s_ch, v_ch = cv2.split(hsv)
    hsv_green = (h_ch >= 35) & (h_ch <= 88) & (s_ch >= 65) & (v_ch >= 65)

    bg_mask = ((g_excess > 22) & (g > 75)) | (hsv_green & (g_excess > 12))

    fg_mask = (~bg_mask).astype(np.uint8)
    n_fg, fg_labels, fg_stats, _ = cv2.connectedComponentsWithStats(fg_mask, connectivity=8)
    for lbl in range(1, n_fg):
        if fg_stats[lbl, cv2.CC_STAT_AREA] < 35:
            fg_mask[fg_labels == lbl] = 0

    dist_inside = cv2.distanceTransform(fg_mask, cv2.DIST_L2, 3)

    alpha = np.where(fg_mask > 0, 255.0, 0.0)
    edge_band = (fg_mask > 0) & (dist_inside <= 2.4)

    spill_ratio = np.clip((g_excess - 4.0) / 30.0, 0.0, 1.0)
    alpha = np.where(edge_band, 255.0 * (1.0 - 0.9 * spill_ratio), alpha)
    alpha = np.clip(alpha, 0, 255)

    blurred_alpha = cv2.GaussianBlur(alpha, (3, 3), 0.6)
    alpha = np.where(dist_inside <= 2.5, np.minimum(alpha, blurred_alpha), alpha)

    despill_band = ((dist_inside <= 4.0) | (alpha < 250)) & (g > max_rb)
    g_despilled = np.where(despill_band, max_rb, g)

    return cv2.merge([
        np.clip(r, 0, 255).astype(np.uint8),
        np.clip(g_despilled, 0, 255).astype(np.uint8),
        np.clip(b, 0, 255).astype(np.uint8),
        np.clip(alpha, 0, 255).astype(np.uint8),
    ])


def cutout_light_bg(img_bgr: np.ndarray) -> np.ndarray:
    """Remove light neutral background, faint gray divider line, and bottom dialog bar from salute_ref."""
    # Crop strictly below the shoes' dark outline (y=200) so the dialog box never leaks in
    img_bgr = img_bgr[:min(201, img_bgr.shape[0]), :]
    arr = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB)
    h, w = arr.shape[:2]

    mx = arr.max(axis=2).astype(np.int16)
    mn = arr.min(axis=2).astype(np.int16)
    is_light_neutral = (mn >= 210) & ((mx - mn) <= 18)

    is_bottom_bar = np.zeros((h, w), dtype=bool)
    if h > 199:
        is_bottom_bar[199:, :] = arr[199:, :, 0] > 170

    cand = (is_light_neutral | is_bottom_bar).astype(np.uint8)
    n_cc, labels, stats, _ = cv2.connectedComponentsWithStats(cand, connectivity=4)

    border_labels = (
        set(np.unique(labels[0, :]))
        | set(np.unique(labels[-1, :]))
        | set(np.unique(labels[:, 0]))
        | set(np.unique(labels[:, -1]))
    )
    border_labels.discard(0)
    bg_mask = np.isin(labels, list(border_labels))

    # Remove enclosed pure-neutral pockets (hair gaps, between socks) while keeping warm white clothes intact
    for lbl in range(1, n_cc):
        if lbl in border_labels or stats[lbl, cv2.CC_STAT_AREA] < 5:
            continue
        mean_rgb = arr[labels == lbl].mean(axis=0)
        if (mean_rgb.max() - mean_rgb.min()) <= 3.0 and mean_rgb.min() >= 232.0:
            bg_mask[labels == lbl] = True

    fg_mask = (~bg_mask).astype(np.uint8)
    n_fg, fg_labels, fg_stats, _ = cv2.connectedComponentsWithStats(fg_mask, connectivity=8)
    for lbl in range(1, n_fg):
        if fg_stats[lbl, cv2.CC_STAT_AREA] < 20:
            fg_mask[fg_labels == lbl] = 0

    dist_inside = cv2.distanceTransform(fg_mask, cv2.DIST_L2, 3)
    alpha = np.where(fg_mask > 0, 255.0, 0.0).astype(np.float32)

    outer_band = (fg_mask > 0) & (dist_inside <= 1.5)
    fringe = outer_band & (mn >= 195) & ((mx - mn) <= 20)
    fringe_alpha = 255.0 * np.clip((250.0 - mn.astype(np.float32)) / 65.0, 0.0, 1.0)
    alpha = np.where(fringe, np.minimum(alpha, fringe_alpha), alpha)

    blurred_alpha = cv2.GaussianBlur(alpha, (3, 3), 0.45)
    alpha = np.where(outer_band, np.minimum(alpha, blurred_alpha), alpha)

    return np.dstack([arr, np.clip(alpha, 0, 255).astype(np.uint8)])


def align_to_canvas(rgba: np.ndarray, bottom_y: int = ANCHOR_BOTTOM_Y, max_h: int = TARGET_MAX_H) -> Image.Image:
    """Crop tightly and anchor bottom-center inside a 500x500 transparent RGBA canvas."""
    pil_img = Image.fromarray(rgba, mode="RGBA")
    alpha_arr = rgba[:, :, 3]
    ys, xs = np.where(alpha_arr > 20)
    if len(xs) == 0 or len(ys) == 0:
        raise ValueError("Empty foreground after chroma-key cutout")

    x0, x1 = int(xs.min()), int(xs.max()) + 1
    y0, y1 = int(ys.min()), int(ys.max()) + 1
    cropped = pil_img.crop((x0, y0, x1, y1))

    cw, ch = cropped.size
    scale = min(TARGET_MAX_W / cw, max_h / ch)
    new_w = max(1, int(round(cw * scale)))
    new_h = max(1, int(round(ch * scale)))
    resized = cropped.resize((new_w, new_h), Image.Resampling.LANCZOS)

    canvas = Image.new("RGBA", (CANVAS_SIZE, CANVAS_SIZE), (0, 0, 0, 0))
    paste_x = (CANVAS_SIZE - new_w) // 2
    paste_y = bottom_y - new_h
    canvas.paste(resized, (paste_x, paste_y), resized)
    return canvas


def _draw_sparkle(draw: ImageDraw.ImageDraw, cx: float, cy: float, r_outer: float, r_inner: float,
                  fill: tuple[int, int, int, int]) -> None:
    """Draw a crisp 4-point sparkle star."""
    pts: list[tuple[float, float]] = []
    for k in range(8):
        ang = -math.pi / 2.0 + k * math.pi / 4.0
        r = r_outer if k % 2 == 0 else r_inner
        pts.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))
    draw.polygon(pts, fill=fill)


def build_icon(portrait_canvas: Image.Image, out_path: Path, ico_path: Path | None = None) -> None:
    """Create a 512x512 glossy rounded-square desktop app icon and export 256px PNG + multi-size ICO."""
    size = 512
    margin = 18
    radius = 112
    box = (margin, margin, size - margin, size - margin)

    badge = Image.new("RGBA", (size, size), (0, 0, 0, 0))

    # Soft bottom drop shadow so the icon lifts cleanly on light and dark desktop wallpapers
    shadow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle(
        (margin, margin + 10, size - margin, size - margin + 10),
        radius=radius,
        fill=(30, 20, 40, 55),
    )
    badge = Image.alpha_composite(badge, shadow)

    # Interior rounded-square clip mask
    inner_box = (margin + 6, margin + 6, size - margin - 6, size - margin - 6)
    inner_mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(inner_mask).rounded_rectangle(inner_box, radius=radius - 6, fill=255)

    # Vertical pastel-sky/cream gradient background: top (255, 244, 248) -> bottom (216, 238, 255)
    t_grad = np.linspace(0.0, 1.0, size, dtype=np.float32)[:, None]
    top_col = np.array([255.0, 244.0, 248.0], dtype=np.float32)
    bot_col = np.array([216.0, 238.0, 255.0], dtype=np.float32)
    grad_rows = (top_col * (1.0 - t_grad) + bot_col * t_grad).astype(np.uint8)
    grad_rgb = np.repeat(grad_rows[:, None, :], size, axis=1)
    grad_rgba = np.dstack([grad_rgb, np.full((size, size), 255, dtype=np.uint8)])
    bg_layer = Image.fromarray(grad_rgba, mode="RGBA")

    # Subtle glossy highlight across the top half + golden 4-point corner sparkles
    sparkle_layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sparkle_layer)
    sd.ellipse((margin - 40, margin - 80, size - margin + 40, size // 2 + 20), fill=(255, 255, 255, 70))
    _draw_sparkle(sd, margin + 68, margin + 66, 20, 6.5, (246, 198, 76, 230))
    _draw_sparkle(sd, size - margin - 66, margin + 72, 16, 5.2, (246, 198, 76, 220))
    bg_layer = Image.alpha_composite(bg_layer, sparkle_layer)

    # Tight portrait crop anchored cleanly inside the rounded square
    portrait_size = size - (margin + 12) * 2
    portrait = portrait_canvas.crop((58, 34, 442, 418)).resize(
        (portrait_size, portrait_size), Image.Resampling.LANCZOS
    )
    fg_layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    fg_layer.paste(portrait, (margin + 12, margin + 26), portrait)
    content = Image.alpha_composite(bg_layer, fg_layer)
    badge = Image.composite(content, badge, inner_mask)

    # Crisp crimson outer border + fine golden inner trim
    border = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    bd = ImageDraw.Draw(border)
    bd.rounded_rectangle(box, radius=radius, outline=(204, 46, 72, 255), width=14)
    bd.rounded_rectangle(
        (margin + 12, margin + 12, size - margin - 12, size - margin - 12),
        radius=radius - 12,
        outline=(246, 198, 76, 255),
        width=5,
    )
    master = Image.alpha_composite(badge, border)

    master.resize((256, 256), Image.Resampling.LANCZOS).save(out_path, "PNG")
    if ico_path is not None:
        master.save(
            ico_path,
            format="ICO",
            sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
        )


def _detect_skirt_bottom(arr: np.ndarray) -> np.ndarray:
    """Detect the exact per-column bottom y of the scalloped skirt lace hem (x=0..499)."""
    r = arr[:, :, 0].astype(np.int16)
    g = arr[:, :, 1].astype(np.int16)
    b = arr[:, :, 2].astype(np.int16)
    a = arr[:, :, 3]
    is_lace = (a > 200) & (r > 210) & (g > 200) & (b > 195) & ((r - b) <= 22)

    hem = np.full(arr.shape[1], 426, dtype=np.int32)
    for x in range(150, 342):
        ys = np.where(is_lace[388:432, x])[0]
        if len(ys):
            # Keep the lowest dark outline under the white lace ruffle (+2px)
            y_base = int(ys.max()) + 388
            for dy in range(1, 4):
                if y_base + dy < 434 and a[y_base + dy, x] > 160 and r[y_base + dy, x] < 130:
                    y_base = y_base + dy
            hem[x] = y_base
    hem_s = hem.copy()
    for x in range(151, 341):
        hem_s[x] = int(np.median(hem[x - 1:x + 2]))
    return hem_s


def _extract_and_extend_leg(
    arr: np.ndarray,
    hem: np.ndarray,
    x0: int,
    x1: int,
    y_bot: int,
    y_clean_start: int,
    y_top_target: int = 410,
    fill_to_sock_row: bool = False,
) -> Image.Image:
    """Isolate one leg cleanly below red dress shadow and synthesize a clean tapered thigh upward."""
    h, w = arr.shape[:2]
    leg = np.zeros_like(arr)
    for x in range(x0, x1):
        yt = max(int(hem[x]) + 2, y_clean_start)
        if yt < y_bot:
            leg[yt:y_bot, x] = arr[yt:y_bot, x]

    # Strip any lingering crimson skirt-shadow pixels near top edge (strictly g < 110 so peach skin is untouched)
    r = leg[:, :, 0].astype(np.int16)
    g = leg[:, :, 1].astype(np.int16)
    b = leg[:, :, 2].astype(np.int16)
    top_red = (leg[:, :, 3] > 0) & (g < 110) & (b < 115) & (r > g + 55) & (r > b + 50)
    top_red[438:, :] = False
    leg[top_red] = 0

    # Keep only the largest 8-connected foreground component to eliminate any stray pixels
    fg = (leg[:, :, 3] > 60).astype(np.uint8)
    n_cc, labels, stats, _ = cv2.connectedComponentsWithStats(fg, connectivity=8)
    if n_cc > 1:
        best = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
        leg[labels != best] = 0

    # Locate top rows using ONLY pure peach skin pixels (ignore socks and red shoes!)
    r_leg = leg[:, :, 0].astype(np.int16)
    g_leg = leg[:, :, 1].astype(np.int16)
    b_leg = leg[:, :, 2].astype(np.int16)
    a_leg = leg[:, :, 3]
    is_skin = (a_leg > 180) & (r_leg > 218) & (g_leg > 160) & (g_leg < 236) & (r_leg - b_leg > 18)

    thigh_rows: list[tuple[int, int, int]] = []
    for y in range(424, min(444, y_bot)):
        xs = np.where(is_skin[y, x0:x1])[0]
        if len(xs) >= 12:
            lx = max(x0, int(xs.min()) + x0 - 2)
            rx = min(x1 - 1, int(xs.max()) + x0 + 2)
            if 16 <= (rx - lx) <= 42:
                thigh_rows.append((y, lx, rx))
                if len(thigh_rows) >= 6:
                    break

    if thigh_rows:
        ys_fit = np.array([row[0] for row in thigh_rows], dtype=np.float32)
        lx_fit = np.array([row[1] for row in thigh_rows], dtype=np.float32)
        rx_fit = np.array([row[2] for row in thigh_rows], dtype=np.float32)
        slope_l = float(np.clip(np.polyfit(ys_fit, lx_fit, 1)[0], -0.25, 0.25)) if len(thigh_rows) >= 2 else 0.0
        slope_r = float(np.clip(np.polyfit(ys_fit, rx_fit, 1)[0], -0.25, 0.25)) if len(thigh_rows) >= 2 else 0.0

        anchor_y = int(ys_fit[0])
        anchor_l = float(lx_fit[0])
        anchor_r = float(rx_fit[0])

        # Sample pure peach thigh skin color strictly from verified skin pixels
        skin_mask_band = np.zeros_like(is_skin)
        skin_mask_band[424:min(444, y_bot), x0:x1] = is_skin[424:min(444, y_bot), x0:x1]
        skin_vals = leg[skin_mask_band, :3]
        if len(skin_vals) > 0:
            skin_rgb = np.median(skin_vals, axis=0).astype(np.uint8)
        else:
            skin_rgb = np.array([251, 214, 198], dtype=np.uint8)
        shade_rgb = np.clip(skin_rgb.astype(np.int16) - np.array([10, 18, 16]), 0, 255).astype(np.uint8)
        outline_rgb = np.array([68, 42, 48], dtype=np.uint8)

        # Fill ONLY transparent pixels upward from real thigh/sock without leaving holes or steps
        wide_xs = np.where(leg[min(434, y_bot - 1), x0:x1, 3] > 120)[0]
        if fill_to_sock_row and len(wide_xs) >= 16:
            bot_y = min(434, y_bot - 1)
            bot_l = float(wide_xs.min() + x0)
            bot_r = float(wide_xs.max() + x0)
            top_w = max(24.0, anchor_r - anchor_l)
            mid_top = 0.5 * (anchor_l + anchor_r)
            top_l = mid_top - 0.5 * top_w
            top_r = min(292.0, mid_top + 0.5 * top_w)
            span = max(1.0, float(bot_y - y_top_target))
            for y in range(bot_y, y_top_target - 1, -1):
                t = (bot_y - y) / span
                cur_l = int(round(bot_l + (top_l - bot_l) * t))
                cur_r = int(round(bot_r + (top_r - bot_r) * t))
                cur_l = max(x0, min(w - 2, cur_l))
                cur_r = max(cur_l + 6, min(x1 - 1, cur_r))
                for x in range(cur_l, cur_r + 1):
                    if leg[y, x, 3] > 60:
                        continue
                    if x <= cur_l + 1 or x >= cur_r - 1:
                        leg[y, x] = [*outline_rgb, 240]
                    elif x >= cur_r - 5:
                        leg[y, x] = [*shade_rgb, 255]
                    else:
                        leg[y, x] = [*skin_rgb, 255]
        else:
            for y in range(anchor_y, y_top_target - 1, -1):
                cur_l = int(round(anchor_l + slope_l * (y - anchor_y)))
                cur_r = int(round(anchor_r + slope_r * (y - anchor_y)))
                cur_l = max(x0, min(w - 2, cur_l))
                cur_r = max(cur_l + 6, min(x1 - 1, cur_r))
                for x in range(cur_l, cur_r + 1):
                    if leg[y, x, 3] > 60:
                        continue
                    if x <= cur_l + 1 or x >= cur_r - 1:
                        leg[y, x] = [*outline_rgb, 240]
                    elif x >= cur_r - 5:
                        leg[y, x] = [*shade_rgb, 255]
                    else:
                        leg[y, x] = [*skin_rgb, 255]

    return Image.fromarray(leg, mode="RGBA")


def _place_leg(canvas_size: int, leg_img: Image.Image, hip_x: int, hip_y: int, dx: float, dy: float, angle: float) -> Image.Image:
    """Rotate and translate a leg layer around its hip pivot inside the 500x500 canvas."""
    rotated = leg_img.rotate(angle, resample=Image.Resampling.BICUBIC, center=(hip_x, hip_y))
    out = Image.new("RGBA", (canvas_size, canvas_size), (0, 0, 0, 0))
    out.paste(rotated, (int(round(dx)), int(round(dy))), rotated)
    return out


def _smooth_closed_poly(pts: list[tuple[float, float]], subdivisions: int = 12) -> list[tuple[float, float]]:
    """Subdivide a control polygon with quadratic midpoint smoothing for soft pillowy curves."""
    n = len(pts)
    out: list[tuple[float, float]] = []
    for i in range(n):
        p0 = pts[i]
        p1 = pts[(i + 1) % n]
        p2 = pts[(i + 2) % n]
        m0 = ((p0[0] + p1[0]) * 0.5, (p0[1] + p1[1]) * 0.5)
        m1 = ((p1[0] + p2[0]) * 0.5, (p1[1] + p2[1]) * 0.5)
        for s in range(subdivisions):
            t = s / subdivisions
            u = 1.0 - t
            x = u * u * m0[0] + 2 * u * t * p1[0] + t * t * m1[0]
            y = u * u * m0[1] + 2 * u * t * p1[1] + t * t * m1[1]
            out.append((x, y))
    return out


def _extract_clean_arm(arr: np.ndarray, poly: list[tuple[int, int]]) -> tuple[np.ndarray, np.ndarray]:
    """Extract an arm contour (sleeve + cuff + hand) while excluding blue hair and detached specks."""
    h, w = arr.shape[:2]
    poly_mask = np.zeros((h, w), dtype=np.uint8)
    cv2.fillPoly(poly_mask, [np.array(poly, dtype=np.int32)], 255)

    r = arr[:, :, 0].astype(np.int16)
    g = arr[:, :, 1].astype(np.int16)
    b = arr[:, :, 2].astype(np.int16)
    a = arr[:, :, 3]

    is_blue_hair = (b > r + 18) & (b > g + 4)
    core = ((poly_mask > 0) & (a > 25) & (~is_blue_hair)).astype(np.uint8)
    n_cc, labels, stats, _ = cv2.connectedComponentsWithStats(core, connectivity=8)
    if n_cc > 1:
        best = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
        core = (labels == best).astype(np.uint8)

    arm = np.zeros_like(arr)
    arm[core > 0] = arr[core > 0]
    return arm, core


def _inpaint_arm_backdrop(upper: np.ndarray, mask: np.ndarray) -> None:
    """Restore hair and skirt behind removed arms without bleeding blue into the red skirt or vice versa."""
    h, w = upper.shape[:2]
    torso_skirt_poly = [(174, 278), (298, 278), (296, 315), (328, 368), (146, 368), (180, 315)]
    skirt_poly_mask = np.zeros((h, w), dtype=np.uint8)
    cv2.fillPoly(skirt_poly_mask, [np.array(torso_skirt_poly, dtype=np.int32)], 255)
    is_skirt_region = skirt_poly_mask > 0

    r = upper[:, :, 0].astype(np.int16)
    g = upper[:, :, 1].astype(np.int16)
    b = upper[:, :, 2].astype(np.int16)
    a = upper[:, :, 3]

    skirt_mask = (mask > 0) & (a > 25) & is_skirt_region
    hair_mask = (mask > 0) & (a > 25) & (~is_skirt_region)

    # Restore red skirt region using neighboring red dress pixels only
    if np.any(skirt_mask):
        is_red_known = (a > 160) & (r > g + 35) & (r > b + 30) & (~skirt_mask)
        src_red = upper[:, :, :3].copy()
        src_red[~is_red_known] = [176, 22, 42]
        inpainted_red = cv2.inpaint(src_red, skirt_mask.astype(np.uint8) * 255, 6, cv2.INPAINT_TELEA)
        upper[skirt_mask, :3] = inpainted_red[skirt_mask]

    # Restore blue hair region using neighboring blue hair pixels only
    if np.any(hair_mask):
        is_blue_known = (a > 128) & (b > r + 16) & (b > g + 4) & (~hair_mask)
        src_hair = upper[:, :, :3].copy()
        src_hair[~is_blue_known] = [34, 86, 198]
        inpainted_hair = cv2.inpaint(src_hair, hair_mask.astype(np.uint8) * 255, 6, cv2.INPAINT_TELEA)
        upper[hair_mask, :3] = inpainted_hair[hair_mask]


def _bend_arm_smooth(arm_rgba: np.ndarray, pivot: tuple[int, int], angle_ccw_deg: float) -> Image.Image:
    """Soft-hinge bend an arm around its shoulder pivot so the shoulder seam stays 100% attached."""
    if abs(angle_ccw_deg) < 1e-3:
        return Image.fromarray(arm_rgba, mode="RGBA")

    h, w = arm_rgba.shape[:2]
    ys, xs = np.mgrid[0:h, 0:w].astype(np.float32)
    px, py = float(pivot[0]), float(pivot[1])
    dx = xs - px
    dy = ys - py
    r = np.hypot(dx, dy)

    # Smoothstep hinge weight: 0 at shoulder seam (r <= 6px), ramping smoothly to 1 at r >= 24px
    t = np.clip((r - 6.0) / 18.0, 0.0, 1.0)
    weight = t * t * (3.0 - 2.0 * t)

    # In screen coordinates (y-down), inverse mapping for CCW rotation by angle_ccw_deg
    # uses clockwise rotation by +angle_ccw_deg to sample the source pixel
    theta = np.deg2rad(angle_ccw_deg) * weight
    cos_t = np.cos(theta)
    sin_t = np.sin(theta)
    map_x = px + dx * cos_t - dy * sin_t
    map_y = py + dx * sin_t + dy * cos_t

    warped = cv2.remap(
        arm_rgba,
        map_x.astype(np.float32),
        map_y.astype(np.float32),
        interpolation=cv2.INTER_LANCZOS4,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(0, 0, 0, 0),
    )
    return Image.fromarray(warped, mode="RGBA")


def build_walk_cycle(walk_canvas: Image.Image, out_dir: Path) -> None:
    """Rig walk_derpy.png into 8 smooth, natural footstep + arm-swing frames (walk_left_0..7.png)."""
    arr = np.array(walk_canvas.convert("RGBA"))
    hem = _detect_skirt_bottom(arr)

    # Preserve 100% of the scalloped skirt lace hem by clearing ONLY strictly below hem[x]
    upper = arr.copy()
    for x in range(150, 342):
        upper[int(hem[x]) + 1:, x] = 0

    # Extract each arm tightly along its silhouette while preserving chest/apron/skirt intact
    l_arm_poly = [(186, 280), (168, 282), (122, 315), (122, 368), (169, 368), (176, 336), (186, 316)]
    r_arm_poly = [(290, 282), (312, 286), (340, 322), (336, 368), (306, 364), (298, 332), (290, 315)]
    l_arm_arr, l_arm_mask = _extract_clean_arm(arr, l_arm_poly)
    r_arm_arr, r_arm_mask = _extract_clean_arm(arr, r_arm_poly)

    # Restore hair and red skirt backdrop ONLY outside center apron/torso (x < 185 or x > 292)
    arm_union = (l_arm_mask | r_arm_mask).astype(np.uint8)
    inpaint_mask = cv2.dilate(arm_union, np.ones((3, 3), np.uint8))
    inpaint_mask[:, 185:292] = 0
    _inpaint_arm_backdrop(upper, inpaint_mask)
    upper_img = Image.fromarray(upper, mode="RGBA")

    # Extract clean left and right legs with smooth anatomical upward thigh extensions (centered on thigh tops)
    left_leg = _extract_and_extend_leg(
        arr, hem, x0=162, x1=244, y_bot=478, y_clean_start=424, y_top_target=390, fill_to_sock_row=False
    )
    right_leg = _extract_and_extend_leg(
        arr, hem, x0=245, x1=318, y_bot=474, y_clean_start=424, y_top_target=390, fill_to_sock_row=True
    )

    hip_y = 404
    l_hip_x, r_hip_x = 202, 278
    l_shoulder = (184, 294)
    r_shoulder = (292, 296)

    walk_frames = 8
    for i in range(walk_frames):
        phase = 2.0 * math.pi * i / walk_frames

        # True alternating stride: hips pivot around thigh-top centers and cross smoothly under skirt center
        u = 1.0 - math.cos(phase)
        l_ang = +18.5 * u
        r_ang = -19.0 * u
        l_dx = +20.0 * u
        r_dx = -23.0 * u
        l_dy = -7.0 * max(0.0, -math.sin(phase))
        r_dy = -7.0 * max(0.0, math.sin(phase))

        l_layer = _place_leg(CANVAS_SIZE, left_leg, l_hip_x, hip_y, l_dx, l_dy, l_ang)
        r_layer = _place_leg(CANVAS_SIZE, right_leg, r_hip_x, hip_y, r_dx, r_dy, r_ang)

        # Natural vertical walk bounce: lowest at double-contact (0, pi), highest at passing (pi/2, 3pi/2)
        body_dy = int(round(2.5 * math.cos(2.0 * phase) - 0.5))
        body_ang = 1.3 * math.sin(phase)

        # True anti-顺拐 opposite arm swing: when L-leg is forward (cos=+1), L-arm swings back (+CCW) & R-arm swings forward (-CW)
        l_arm_ang = +2.0 + 11.5 * math.cos(phase) + body_ang * 0.4
        r_arm_ang = -2.0 - 11.5 * math.cos(phase) + body_ang * 0.4

        l_arm_bent = _bend_arm_smooth(l_arm_arr, l_shoulder, l_arm_ang)
        r_arm_bent = _bend_arm_smooth(r_arm_arr, r_shoulder, r_arm_ang)
        l_arm_layer = Image.new("RGBA", (CANVAS_SIZE, CANVAS_SIZE), (0, 0, 0, 0))
        r_arm_layer = Image.new("RGBA", (CANVAS_SIZE, CANVAS_SIZE), (0, 0, 0, 0))
        l_arm_layer.paste(l_arm_bent, (0, body_dy), l_arm_bent)
        r_arm_layer.paste(r_arm_bent, (0, body_dy), r_arm_bent)

        body_rot = upper_img.rotate(body_ang, resample=Image.Resampling.BICUBIC, center=(246, 360))
        body_layer = Image.new("RGBA", (CANVAS_SIZE, CANVAS_SIZE), (0, 0, 0, 0))
        body_layer.paste(body_rot, (0, body_dy), body_rot)

        frame = Image.new("RGBA", (CANVAS_SIZE, CANVAS_SIZE), (0, 0, 0, 0))
        if math.cos(phase) >= 0:
            frame = Image.alpha_composite(frame, r_layer)
            frame = Image.alpha_composite(frame, l_layer)
        else:
            frame = Image.alpha_composite(frame, l_layer)
            frame = Image.alpha_composite(frame, r_layer)
        frame = Image.alpha_composite(frame, body_layer)
        frame = Image.alpha_composite(frame, r_arm_layer)
        frame = Image.alpha_composite(frame, l_arm_layer)
        frame.save(out_dir / f"walk_left_{i}.png", "PNG")


def _draw_star(draw: ImageDraw.ImageDraw, cx: float, cy: float, r_outer: float, r_inner: float,
               fill: tuple[int, int, int, int], outline: tuple[int, int, int, int], width: int) -> None:
    pts: list[tuple[float, float]] = []
    for k in range(10):
        ang = -math.pi / 2.0 + k * math.pi / 5.0
        r = r_outer if k % 2 == 0 else r_inner
        pts.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))
    draw.polygon(pts, fill=fill, outline=outline)
    if width > 1:
        draw.line(pts + [pts[0]], fill=outline, width=width, joint="curve")


def build_sleep_blanket(sleep_canvas: Image.Image, out_path: Path) -> None:
    """Composite a 2x supersampled pillowy crimson-and-cream star quilt over sleep.png."""
    S = 2
    W = CANVAS_SIZE * S  # 1000
    quilt = Image.new("RGBA", (W, W), (0, 0, 0, 0))

    outline = (60, 34, 42, 255)
    crimson = (196, 32, 56, 255)
    crimson_dark = (146, 20, 38, 255)
    crimson_light = (224, 66, 88, 255)
    cream = (255, 246, 244, 255)
    cream_shade = (242, 214, 220, 255)
    gold = (248, 198, 72, 255)
    gold_outline = (142, 86, 20, 255)

    # Smooth pillowy quilt contour covering body & legs while letting face, hand, hair, & tail peek out
    ctrl_body = [
        (136 * S, 352 * S),
        (234 * S, 336 * S),
        (322 * S, 360 * S),
        (344 * S, 412 * S),
        (332 * S, 452 * S),
        (278 * S, 468 * S),
        (216 * S, 480 * S),
        (152 * S, 474 * S),
        (120 * S, 438 * S),
        (114 * S, 392 * S),
    ]
    smooth_body = _smooth_closed_poly(ctrl_body, subdivisions=14)

    shadow = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).polygon([(x + 3 * S, y + 6 * S) for x, y in smooth_body], fill=(45, 18, 28, 75))
    quilt = Image.alpha_composite(quilt, shadow)

    # Paint shaded quilt interior using mask so cel-shading stays cleanly inside smooth boundary
    body_mask = Image.new("L", (W, W), 0)
    ImageDraw.Draw(body_mask).polygon(smooth_body, fill=255)

    body_fill = Image.new("RGBA", (W, W), (0, 0, 0, 0))
    bf_draw = ImageDraw.Draw(body_fill)
    bf_draw.polygon(smooth_body, fill=crimson)
    bf_draw.ellipse((110 * S, 418 * S, 348 * S, 495 * S), fill=crimson_dark)
    bf_draw.ellipse((142 * S, 356 * S, 306 * S, 412 * S), fill=crimson_light)
    # Thin gold ribbon along upper blanket edge (kept inside body width)
    bf_draw.arc((142 * S, 344 * S, 316 * S, 408 * S), start=195, end=348, fill=gold, width=4 * S)
    # Soft fold crease arc
    bf_draw.arc((158 * S, 386 * S, 294 * S, 452 * S), start=15, end=145, fill=crimson_dark, width=4 * S)

    clipped_body = Image.composite(body_fill, Image.new("RGBA", (W, W), (0, 0, 0, 0)), body_mask)
    quilt = Image.alpha_composite(quilt, clipped_body)

    # Crisp smooth dark outline around quilt body
    draw = ImageDraw.Draw(quilt)
    draw.line(smooth_body + [smooth_body[0]], fill=outline, width=3 * S, joint="curve")

    # Pillowy scalloped white top blanket cuff with soft rounded corners
    ctrl_cuff = [
        (134 * S, 348 * S),
        (182 * S, 336 * S),
        (235 * S, 333 * S),
        (286 * S, 344 * S),
        (324 * S, 358 * S),
        (324 * S, 372 * S),
        (280 * S, 362 * S),
        (234 * S, 353 * S),
        (180 * S, 356 * S),
        (134 * S, 368 * S),
    ]
    smooth_cuff = _smooth_closed_poly(ctrl_cuff, subdivisions=10)
    # Draw scalloped puffs along lower edge first, then mask/fill creamy top fold
    for t_idx in range(9):
        t = t_idx / 8.0
        cx = (146 + t * 166) * S
        cy = (364 - 11 * math.sin(t * math.pi) + t * 7) * S
        r = 12 * S
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=cream, outline=outline, width=2 * S)
    draw.polygon(smooth_cuff, fill=cream)
    draw.line([(142 * S, 359 * S), (234 * S, 348 * S), (316 * S, 368 * S)], fill=cream_shade, width=5 * S, joint="curve")
    # Draw smooth top/side edge of cuff
    top_edge = smooth_cuff[:5 * 10]
    draw.line(top_edge, fill=outline, width=3 * S, joint="curve")
    # Cap far left and far right ends smoothly
    draw.line(smooth_cuff[5 * 10 - 1:5 * 10 + 8], fill=outline, width=3 * S, joint="curve")
    draw.line(smooth_cuff[-8:] + [smooth_cuff[0]], fill=outline, width=3 * S, joint="curve")

    # Golden stars on the quilt matching her maid apron
    _draw_star(draw, 224 * S, 416 * S, 21 * S, 9.5 * S, gold, gold_outline, 2 * S)
    _draw_star(draw, 168 * S, 424 * S, 11 * S, 5.0 * S, gold, gold_outline, 2 * S)
    _draw_star(draw, 282 * S, 420 * S, 11 * S, 5.0 * S, gold, gold_outline, 2 * S)

    quilt_1x = quilt.resize((CANVAS_SIZE, CANVAS_SIZE), Image.Resampling.LANCZOS)
    combined = Image.alpha_composite(sleep_canvas.convert("RGBA"), quilt_1x)
    combined.save(out_path, "PNG")


def main() -> None:
    SPRITES_DIR.mkdir(parents=True, exist_ok=True)
    for name, bottom_y, max_h in POSES:
        raw_path = RAW_DIR / "salute_base_1024.jpg" if name == "salute_goofy" else RAW_DIR / f"{name}.png"
        bgr = cv2.imread(str(raw_path), cv2.IMREAD_COLOR)
        if bgr is None:
            raise FileNotFoundError(f"Missing raw asset: {raw_path}")
        rgba = chroma_cutout(bgr)
        aligned = align_to_canvas(rgba, bottom_y=bottom_y, max_h=max_h)
        out_path = SPRITES_DIR / f"{name}.png"
        aligned.save(out_path, "PNG")
        arr = np.array(aligned)[:, :, 3]
        ys, xs = np.where(arr > 20)
        print(f"{name:14s} -> bbox=({xs.min()}, {ys.min()}, {xs.max()}, {ys.max()})")

    walk_img = Image.open(SPRITES_DIR / "walk_derpy.png").convert("RGBA")
    build_walk_cycle(walk_img, SPRITES_DIR)
    print("Generated walk_left_0..7.png")

    sleep_img = Image.open(SPRITES_DIR / "sleep.png").convert("RGBA")
    build_sleep_blanket(sleep_img, SPRITES_DIR / "sleep_blanket.png")
    print("Generated sleep_blanket.png")

    salute_img = Image.open(SPRITES_DIR / "salute_goofy.png").convert("RGBA")
    build_icon(salute_img, SPRITES_DIR / "icon.png", ico_path=SPRITES_DIR / "whale_pet.ico")
    print("Generated icon.png and whale_pet.ico")


if __name__ == "__main__":
    main()
