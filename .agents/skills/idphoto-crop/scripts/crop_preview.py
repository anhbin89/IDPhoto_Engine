"""
1x3 preview strip builder (with fast export cache), millimeter verification grid,
and folder contact-sheet preview for Stage 2 (`idphoto-crop`).
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFont

from color_srgb import save_jpeg_srgb
from crop_detector import PortraitLandmarks
from crop_framing import render_single_variant, save_jpeg_with_optional_us_cap
from crop_specs import get_size_variants, max_bytes_for_spec

CACHE_SCHEMA_VERSION = "v2"
CROP_CACHE_DIR = Path(tempfile.gettempdir()) / "idphoto_engine_crop_cache"
_SCRIPT_DIR = Path(__file__).resolve().parent


def _code_mtime_token() -> str:
    mtimes = []
    for name in ("crop_specs.py", "crop_detector.py", "crop_framing.py", "crop_preview.py", "crop_idphoto.py"):
        p = _SCRIPT_DIR / name
        if p.exists():
            mtimes.append(str(p.stat().st_mtime_ns))
    return "|".join(mtimes)


def compute_crop_cache_key(
    img_path: Path,
    size_label: str,
    dpi: int,
    variant_id: int,
    allow_pad: bool,
) -> str:
    st = img_path.stat()
    raw = (
        f"{CACHE_SCHEMA_VERSION}|{img_path}|{st.st_mtime_ns}|{st.st_size}|{_code_mtime_token()}|"
        f"{size_label}|{dpi}|v{variant_id}|pad={int(allow_pad)}"
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:20]


def prune_crop_cache(max_entries: int = 36) -> None:
    try:
        if not CROP_CACHE_DIR.exists():
            return
        files = sorted(CROP_CACHE_DIR.glob("*"), key=lambda p: p.stat().st_mtime)
        if len(files) > max_entries:
            for old in files[: len(files) - max_entries]:
                try:
                    old.unlink()
                except Exception:
                    pass
    except Exception:
        pass


def load_preview_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    win_fonts = Path(os.environ.get("SystemRoot", "C:/Windows")) / "Fonts"
    candidates = [
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/System/Library/Fonts/SFNS.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        str(win_fonts / "segoeuib.ttf"),
        str(win_fonts / "segoeui.ttf"),
        str(win_fonts / "arialbd.ttf"),
        str(win_fonts / "arial.ttf"),
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def draw_dashed_hline(
    draw: ImageDraw.ImageDraw,
    y: int,
    width: int,
    color: Tuple[int, int, int],
    dash: int = 10,
    gap: int = 8,
    line_w: int = 2,
) -> None:
    x = 0
    while x < width:
        draw.line([(x, y), (min(width, x + dash), y)], fill=color, width=line_w)
        x += dash + gap


def build_1x3_preview_strip(
    img: Image.Image,
    landmarks: PortraitLandmarks,
    spec: dict,
    preview_out: Path,
    allow_pad: bool,
    show_guides: bool = True,
    precache_ctx: Optional[dict] = None,
) -> dict:
    """
    Render a crisp, lightweight 1x3 horizontal comparison strip for instant inline chat display,
    while pre-caching all 3 print-ready variant JPEGs (only when no manual overrides are set).
    """
    variants = get_size_variants(spec)
    tile_h = 540
    tile_w = max(260, round(tile_h * (spec["width_px"] / spec["height_px"])))
    banner_h = 66
    gap = 12

    font_title = load_preview_font(19)
    font_sub = load_preview_font(14)
    accents = [(72, 175, 255), (88, 200, 145), (255, 165, 90)]

    tiles: List[Image.Image] = []
    variant_summaries = []
    mode = spec["framing_mode"]

    if precache_ctx is not None:
        CROP_CACHE_DIR.mkdir(parents=True, exist_ok=True)

    for var, accent in zip(variants, accents):
        if precache_ctx is not None:
            full_img, overflow, was_padded, metrics = render_single_variant(
                img=img,
                landmarks=landmarks,
                spec=spec,
                variant=var,
                allow_pad=allow_pad,
                explicit_box=None,
                head_ratio_override=None,
                top_margin_override=None,
                face_area_override=None,
                output_size_override=None,
            )
            ckey = compute_crop_cache_key(
                img_path=precache_ctx["img_path"],
                size_label=spec["label"],
                dpi=spec["dpi"],
                variant_id=var["id"],
                allow_pad=allow_pad,
            )
            c_jpg = CROP_CACHE_DIR / f"{ckey}.jpg"
            c_meta = CROP_CACHE_DIR / f"{ckey}.json"
            max_cap_bytes = max_bytes_for_spec(spec)
            used_q, fsize_bytes, cap_applied, used_sub = save_jpeg_with_optional_us_cap(
                full_img,
                c_jpg,
                dpi=(spec["dpi"], spec["dpi"]),
                explicit_quality=None,
                max_bytes=max_cap_bytes,
            )
            fmt_label = "JPEG (Baseline, 4:4:4)" if used_sub == 0 else "JPEG (Baseline, 4:2:0)"
            cached_entry = {
                "source": str(precache_ctx["img_path"]),
                "size_label": spec["label"],
                "variant_used": var["name"],
                "cm": [spec["width_cm"], spec["height_cm"]],
                "pixels": [spec["width_px"], spec["height_px"]],
                "dpi": [spec["dpi"], spec["dpi"]],
                "icc_profile": "sRGB",
                "format": fmt_label,
                "quality": used_q,
                "size_cap_applied": cap_applied,
                "ds160_240kb_cap_applied": bool(cap_applied and mode == "us_visa_5x5"),
                "face_detected": landmarks.face_detected,
                "eyes_detected": landmarks.eyes_detected,
                "detector_used": landmarks.detector_used,
                "rotation_deg": precache_ctx["applied_rot"],
                "framing_warning": overflow,
                "was_padded": was_padded,
                "file_size_bytes": fsize_bytes,
                "file_size_kb": round(fsize_bytes / 1024.0, 1),
                "cached_from_preview": True,
                "quality_metrics": landmarks.quality_metrics,
                **metrics,
            }
            if mode in ("vn_passport_2d", "vn_passport_online"):
                cached_entry["vn_passport_backdrop"] = precache_ctx["vn_meta"]
            if precache_ctx["f_warns"]:
                cached_entry["warnings"] = list(precache_ctx["f_warns"])
            if metrics.get("upscale_warning"):
                u_msg = (
                    f"Ảnh nguồn độ phân giải thấp cho cỡ {spec['label']} "
                    f"(phóng to {metrics['upscale_factor']}x) — nên dùng ảnh gốc sắc nét hơn hoặc chụp gần hơn."
                )
                cached_entry.setdefault("warnings", []).append(u_msg)
            c_meta.write_text(json.dumps(cached_entry, ensure_ascii=False), encoding="utf-8")

            tile_img = full_img.resize((tile_w, tile_h), Image.Resampling.BILINEAR)
        else:
            tile_img, overflow, was_padded, metrics = render_single_variant(
                img=img,
                landmarks=landmarks,
                spec=spec,
                variant=var,
                allow_pad=allow_pad,
                explicit_box=None,
                head_ratio_override=None,
                top_margin_override=None,
                face_area_override=None,
                output_size_override=(tile_w, tile_h),
            )

        if show_guides:
            draw_g = ImageDraw.Draw(tile_img)
            cx = tile_w // 2
            draw_g.line([(cx, 0), (cx, tile_h)], fill=(215, 90, 195), width=1)
            if mode in ("vn_passport_2d", "vn_passport_online"):
                y_eye = round(metrics["actual_eye_top_ratio"] * tile_h)
                draw_dashed_hline(draw_g, y_eye, tile_w, (0, 155, 215), dash=10, gap=8, line_w=2)
                tag_txt = f"Mắt {metrics['eye_top_mm']:.0f}/{metrics['eye_bottom_mm']:.0f}mm"
                y_tag = max(4, y_eye - 24)
                draw_g.rectangle([(6, y_tag - 2), (168, y_tag + 20)], fill=(255, 255, 255))
                draw_g.text((10, y_tag), tag_txt, fill=(0, 115, 175), font=font_sub)
            elif spec["label"] in ("3.5x4.5", "3.3x4.8", "4.5x4.5"):
                y_top = round(metrics["actual_top_hair_ratio"] * tile_h)
                y_chin = round(metrics["actual_chin_top_ratio"] * tile_h)
                draw_dashed_hline(draw_g, y_top, tile_w, (0, 165, 70), dash=8, gap=6, line_w=2)
                draw_dashed_hline(draw_g, y_chin, tile_w, (0, 165, 70), dash=8, gap=6, line_w=2)
            elif mode == "us_visa_5x5":
                y_eye_hi = round(0.3125 * tile_h)
                y_eye_lo = round(0.4375 * tile_h)
                draw_dashed_hline(draw_g, y_eye_hi, tile_w, (0, 155, 215), dash=8, gap=6, line_w=1)
                draw_dashed_hline(draw_g, y_eye_lo, tile_w, (0, 155, 215), dash=8, gap=6, line_w=1)

                y_top_h = round(metrics["actual_top_hair_ratio"] * tile_h)
                y_eye_a = round(metrics["actual_eye_top_ratio"] * tile_h)
                y_chin_a = round(metrics["actual_chin_top_ratio"] * tile_h)
                draw_g.line([(0, y_top_h), (tile_w, y_top_h)], fill=(0, 165, 70), width=2)
                draw_g.line([(0, y_eye_a), (tile_w, y_eye_a)], fill=(0, 165, 70), width=2)
                draw_g.line([(0, y_chin_a), (tile_w, y_chin_a)], fill=(0, 165, 70), width=2)

                tag_txt = f"Mắt đáy {metrics['eye_from_bottom_in']:.2f}in"
                y_tag = max(4, y_eye_a - 24)
                draw_g.rectangle([(6, y_tag - 2), (168, y_tag + 20)], fill=(255, 255, 255))
                draw_g.text((10, y_tag), tag_txt, fill=(0, 130, 55), font=font_sub)
            elif mode == "ca_passport_5x7":
                y_eye_hi = round((1.0 - 42.0 / 70.0) * tile_h)
                y_eye_lo = round((1.0 - 35.0 / 70.0) * tile_h)
                draw_dashed_hline(draw_g, y_eye_hi, tile_w, (0, 155, 215), dash=8, gap=6, line_w=1)
                draw_dashed_hline(draw_g, y_eye_lo, tile_w, (0, 155, 215), dash=8, gap=6, line_w=1)

                y_top_h = round(metrics["actual_top_hair_ratio"] * tile_h)
                y_eye_a = round(metrics["actual_eye_top_ratio"] * tile_h)
                y_chin_a = round(metrics["actual_chin_top_ratio"] * tile_h)
                draw_g.line([(0, y_top_h), (tile_w, y_top_h)], fill=(0, 165, 70), width=2)
                draw_g.line([(0, y_eye_a), (tile_w, y_eye_a)], fill=(0, 165, 70), width=2)
                draw_g.line([(0, y_chin_a), (tile_w, y_chin_a)], fill=(0, 165, 70), width=2)

                tag_txt = f"Mắt đáy {metrics['eye_from_bottom_mm']:.1f}mm"
                y_tag = max(4, y_eye_a - 24)
                draw_g.rectangle([(6, y_tag - 2), (176, y_tag + 20)], fill=(255, 255, 255))
                draw_g.text((10, y_tag), tag_txt, fill=(0, 130, 55), font=font_sub)

        canvas_tile = Image.new("RGB", (tile_w, tile_h + banner_h), (34, 38, 46))
        canvas_tile.paste(tile_img, (0, banner_h))
        draw_b = ImageDraw.Draw(canvas_tile)
        draw_b.rectangle([(0, 0), (8, banner_h)], fill=accent)
        draw_b.text((16, 8), var["name"], fill=(252, 252, 252), font=font_title)

        if mode in ("vn_passport_2d", "vn_passport_online"):
            sub_txt = (
                f"Mặt: {metrics['actual_face_area_pct']}% | Mắt: {metrics['eye_top_mm']}/{metrics['eye_bottom_mm']}mm"
            )
        elif mode == "us_visa_5x5":
            sub_txt = (
                f"Đầu: {metrics['head_height_in']:.2f}in ({metrics['head_height_pct']}%) | "
                f"Mắt đáy: {metrics['eye_from_bottom_in']:.2f}in"
            )
        elif mode == "ca_passport_5x7":
            sub_txt = (
                f"Đầu: {metrics['head_height_mm']:.1f}mm ({metrics['head_height_pct']:.1f}%) | "
                f"Mắt đáy: {metrics['eye_from_bottom_mm']:.1f}mm"
            )
        else:
            sub_txt = (
                f"Đầu: {metrics.get('actual_head_mm', metrics['target_head_mm'])}mm | "
                f"Lề trên: {metrics.get('actual_top_margin_mm', metrics['target_top_margin_mm'])}mm"
            )
        draw_b.text((16, 38), sub_txt, fill=(195, 205, 218), font=font_sub)

        tiles.append(canvas_tile)
        variant_summaries.append(
            {
                "variant_id": var["id"],
                "name": var["name"],
                "framing_warning": overflow,
                "was_padded": was_padded,
                **metrics,
            }
        )

    full_tile_h = tile_h + banner_h
    grid_w = tile_w * 3 + gap * 4
    grid_h = full_tile_h + gap * 2
    grid = Image.new("RGB", (grid_w, grid_h), (204, 204, 204))
    for i, tile in enumerate(tiles):
        grid.paste(tile, (gap + i * (tile_w + gap), gap))

    save_jpeg_srgb(grid, preview_out, dpi=(150, 150), quality=88)
    prune_crop_cache()
    return {
        "size_label": spec["label"],
        "preview_path": str(preview_out),
        "preview_size": [grid_w, grid_h],
        "variants": variant_summaries,
    }


def build_folder_contact_sheet(
    images: List[Path],
    spec: dict,
    contact_out: Path,
    prepare_fn: Callable[[Path], Tuple[Image.Image, PortraitLandmarks, float, List[str], dict]],
    allow_pad: bool,
    contact_max: int = 12,
) -> dict:
    """
    Build a compact folder review contact sheet (up to `contact_max` portraits at variant 1)
    with filename and OK / WARN / NO FACE status badge on each tile.
    """
    selected = images[: max(1, contact_max)]
    var1 = get_size_variants(spec)[0]

    tile_h = 340
    tile_w = max(180, round(tile_h * (spec["width_px"] / spec["height_px"])))
    banner_h = 46
    gap = 10
    cols = 4 if len(selected) >= 7 else min(3, max(1, len(selected)))
    rows = math.ceil(len(selected) / cols)

    font_name = load_preview_font(13)
    font_badge = load_preview_font(11)

    def render_item(img_path: Path) -> Tuple[Image.Image, dict]:
        img_straight, lm, _, f_warns, _ = prepare_fn(img_path)
        tile_img, overflow, _, metrics = render_single_variant(
            img=img_straight,
            landmarks=lm,
            spec=spec,
            variant=var1,
            allow_pad=allow_pad,
            explicit_box=None,
            head_ratio_override=None,
            top_margin_override=None,
            face_area_override=None,
            output_size_override=(tile_w, tile_h),
        )
        warns_count = len(f_warns) + (1 if overflow else 0) + (1 if metrics.get("upscale_warning") else 0)
        if not lm.face_detected:
            badge_txt, badge_color = "NO FACE", (215, 65, 65)
        elif warns_count > 0:
            badge_txt, badge_color = "WARN", (235, 165, 40)
        else:
            badge_txt, badge_color = "OK", (60, 185, 105)

        card = Image.new("RGB", (tile_w, tile_h + banner_h), (34, 38, 46))
        card.paste(tile_img, (0, banner_h))
        draw = ImageDraw.Draw(card)
        draw.rectangle([(0, 0), (6, banner_h)], fill=badge_color)

        fname = img_path.name
        if len(fname) > 22:
            fname = fname[:19] + "..."
        draw.text((12, 6), fname, fill=(248, 248, 248), font=font_name)
        draw.rectangle([(12, 26), (78, 42)], fill=badge_color)
        draw.text((18, 27), badge_txt, fill=(18, 20, 24), font=font_badge)

        meta = {
            "file": img_path.name,
            "face_detected": lm.face_detected,
            "detector_used": lm.detector_used,
            "warnings_count": warns_count,
        }
        return card, meta

    max_workers = min(4, max(1, os.cpu_count() or 2), len(selected))
    if max_workers > 1:
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            rendered = list(pool.map(render_item, selected))
    else:
        rendered = [render_item(p) for p in selected]

    full_tile_h = tile_h + banner_h
    grid_w = cols * tile_w + (cols + 1) * gap
    grid_h = rows * full_tile_h + (rows + 1) * gap
    grid = Image.new("RGB", (grid_w, grid_h), (204, 204, 204))

    items_meta = []
    for idx, (card, meta) in enumerate(rendered):
        r = idx // cols
        c = idx % cols
        grid.paste(card, (gap + c * (tile_w + gap), gap + r * (full_tile_h + gap)))
        items_meta.append(meta)

    save_jpeg_srgb(grid, contact_out, dpi=(150, 150), quality=86)
    return {
        "contact_sheet_path": str(contact_out),
        "shown_count": len(selected),
        "total_count": len(images),
        "grid_size": [cols, rows],
        "preview_size": [grid_w, grid_h],
        "items": items_meta,
    }


def save_verify_grid(
    resized: Image.Image,
    spec: dict,
    metrics: dict,
    grid_out_path: Path,
) -> None:
    """Optional millimeter verification ruler overlay (--verify-grid) using actual post-clamp ratios."""
    overlay = resized.copy()
    draw = ImageDraw.Draw(overlay)
    w, h = overlay.size
    h_mm = spec["height_cm"] * 10.0
    w_mm = spec["width_cm"] * 10.0
    px_per_mm_y = h / h_mm
    mode = spec["framing_mode"]

    for mm in range(1, int(math.floor(h_mm)) + 1):
        y = round(mm * px_per_mm_y)
        is_major = mm % 5 == 0
        tick_len = 22 if is_major else 10
        color = (120, 120, 120) if is_major else (170, 170, 170)
        draw.line([(0, y), (tick_len, y)], fill=color, width=2 if is_major else 1)
        draw.line([(w - tick_len, y), (w, y)], fill=color, width=2 if is_major else 1)
        if is_major:
            draw.text((tick_len + 4, max(0, y - 6)), f"{mm}mm", fill=(90, 90, 90))

    cx = round(w / 2.0)
    draw.line([(cx, 0), (cx, h)], fill=(220, 0, 180), width=2)
    draw.text((cx + 6, 8), f"CENTER {w_mm/2:.1f}mm", fill=(200, 0, 160))

    if mode in ("vn_passport_2d", "vn_passport_online"):
        eye_ratio = metrics.get("actual_eye_top_ratio", 0.40)
        y_eye = round(eye_ratio * h)
        eye_top_mm = metrics.get("eye_top_mm", round(eye_ratio * h_mm, 1))
        eye_bot_mm = metrics.get("eye_bottom_mm", round(h_mm - eye_top_mm, 1))
        draw_dashed_hline(draw, y_eye, w, (0, 140, 220), line_w=3)
        draw.text((32, max(2, y_eye - 16)), f"EYE ({eye_top_mm:.1f}mm / {eye_bot_mm:.1f}mm)", fill=(0, 110, 190))
    else:
        actual_top_r = metrics.get("actual_top_hair_ratio")
        actual_chin_r = metrics.get("actual_chin_top_ratio")
        if actual_top_r is not None and actual_chin_r is not None:
            top_mm = actual_top_r * h_mm
            chin_mm = actual_chin_r * h_mm
            head_mm = chin_mm - top_mm
        else:
            top_mm = metrics.get("target_top_margin_mm", 4.0)
            head_mm = metrics.get("target_head_mm", 34.0)
            chin_mm = top_mm + head_mm
        y_top = round(top_mm * px_per_mm_y)
        y_chin = round(chin_mm * px_per_mm_y)
        draw.line([(0, y_top), (w, y_top)], fill=(0, 180, 0), width=3)
        draw.text((32, max(2, y_top - 16)), f"TOP HAIR {top_mm:.1f}mm", fill=(0, 140, 0))
        draw.line([(0, y_chin), (w, y_chin)], fill=(0, 180, 0), width=3)
        draw.text((32, min(h - 18, y_chin + 4)), f"CHIN {chin_mm:.1f}mm (head {head_mm:.1f}mm)", fill=(0, 140, 0))
        if mode in ("ca_passport_5x7", "us_visa_5x5") and "actual_eye_top_ratio" in metrics:
            y_eye = round(metrics["actual_eye_top_ratio"] * h)
            draw_dashed_hline(draw, y_eye, w, (0, 140, 220), line_w=3)
            if mode == "ca_passport_5x7":
                eye_bot_mm = metrics.get("eye_from_bottom_mm", round((1.0 - metrics["actual_eye_top_ratio"]) * h_mm, 1))
                draw.text((32, max(2, y_eye - 16)), f"EYE {eye_bot_mm:.1f}mm FROM BOTTOM", fill=(0, 110, 190))
            else:
                eye_bot_in = metrics.get("eye_from_bottom_in", round((1.0 - metrics["actual_eye_top_ratio"]) * 2.0, 2))
                draw.text((32, max(2, y_eye - 16)), f"EYE {eye_bot_in:.2f}in FROM BOTTOM", fill=(0, 110, 190))

    save_jpeg_srgb(overlay, grid_out_path, dpi=(spec["dpi"], spec["dpi"]), quality=92)
