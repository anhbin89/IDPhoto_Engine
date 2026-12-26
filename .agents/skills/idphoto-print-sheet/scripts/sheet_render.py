"""
Rendering (with bounded LRU tile cache, optional --cut-marks & --sheet-label)
and dynamic reporting / JSON payload builders for Stage 3 (`idphoto-print-sheet`).
"""

from __future__ import annotations

import os
from collections import OrderedDict
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from color_srgb import GRAY, save_jpeg_srgb
from image_io import (
    load_image_srgb,
    resolve_sibling_output_dir,
    resolve_sibling_output_file,
)
from sheet_config import SheetConfig
from sheet_io import OptionSummary, PhotoItem, SheetPlan, SourcePhotoEntry
from sheet_packer import pick_cheapest_mode

MAX_TILE_CACHE_ENTRIES = 64
CUT_MARK_COLOR = (90, 90, 90)
LABEL_COLOR = (85, 85, 85)


def _load_label_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    win_fonts = Path(os.environ.get("SystemRoot", "C:/Windows")) / "Fonts"
    candidates = [
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        str(win_fonts / "segoeui.ttf"),
        str(win_fonts / "arial.ttf"),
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


def _draw_cut_marks(
    draw: ImageDraw.ImageDraw,
    rect: tuple[int, int, int, int],
    canvas_w: int,
    canvas_h: int,
    gap_px: int,
    dpi: int,
) -> None:
    """
    Draw subtle 1px corner crop ticks strictly OUTSIDE a placed photo rectangle
    inside the #CCCCCC background (offset >= 2px from photo edge, never over photo pixels).
    """
    if gap_px < 6:
        return
    offset = 2
    tick_len = min(max(4, gap_px // 2 - 2), max(4, round(dpi * 0.05)))
    x1, y1, x2, y2 = rect

    # Helper to draw a line only if both endpoints stay strictly inside canvas bounds
    def draw_seg(px1: int, py1: int, px2: int, py2: int) -> None:
        cx1 = max(0, min(canvas_w - 1, px1))
        cy1 = max(0, min(canvas_h - 1, py1))
        cx2 = max(0, min(canvas_w - 1, px2))
        cy2 = max(0, min(canvas_h - 1, py2))
        if cx1 == cx2 and cy1 == cy2:
            return
        draw.line([(cx1, cy1), (cx2, cy2)], fill=CUT_MARK_COLOR, width=1)

    # Top-left corner
    if x1 - offset >= 1:
        draw_seg(x1 - offset - tick_len, y1, x1 - offset, y1)
    if y1 - offset >= 1:
        draw_seg(x1, y1 - offset - tick_len, x1, y1 - offset)
    # Top-right corner
    if x2 + offset <= canvas_w - 2:
        draw_seg(x2 + offset, y1, x2 + offset + tick_len, y1)
    if y1 - offset >= 1:
        draw_seg(x2 - 1, y1 - offset - tick_len, x2 - 1, y1 - offset)
    # Bottom-left corner
    if x1 - offset >= 1:
        draw_seg(x1 - offset - tick_len, y2 - 1, x1 - offset, y2 - 1)
    if y2 + offset <= canvas_h - 2:
        draw_seg(x1, y2 + offset, x1, y2 + offset + tick_len)
    # Bottom-right corner
    if x2 + offset <= canvas_w - 2:
        draw_seg(x2 + offset, y2 - 1, x2 + offset + tick_len, y2 - 1)
    if y2 + offset <= canvas_h - 2:
        draw_seg(x2 - 1, y2 + offset, x2 - 1, y2 + offset + tick_len)


def render_and_save_plan(
    input_path: Path,
    plan: OptionSummary,
    cfg: SheetConfig,
    quality: int = 100,
    center: bool = True,
    cut_marks: bool = False,
    sheet_label: bool = False,
) -> tuple[dict[str, list[Path]], list[str]]:
    saved_by_size: dict[str, list[Path]] = {k: [] for k in cfg.paper_keys}
    warnings: list[str] = []
    warned_paths: set[Path] = set()
    # Bounded LRU cache prevents RAM spikes on large 600 DPI mixed folders
    tile_cache: OrderedDict[tuple[Path, bool, int, int], Image.Image] = OrderedDict()
    is_single_file_single_sheet = input_path.is_file() and plan.total_sheets == 1
    label_font = _load_label_font(max(10, round(cfg.dpi * 0.036))) if sheet_label else None

    def get_placed_tile(path: Path, rotated: bool, w: int, h: int) -> Image.Image:
        key = (path, rotated, w, h)
        tile = tile_cache.get(key)
        if tile is not None:
            tile_cache.move_to_end(key)
            return tile
        src, warn = load_image_srgb(path)
        if warn and path not in warned_paths:
            warnings.append(f"{path.name}: {warn}")
            warned_paths.add(path)
        work = src.rotate(-90, expand=True) if rotated else src
        if work.size != (w, h):
            work = work.resize((w, h), Image.Resampling.LANCZOS)
        tile_cache[key] = work
        if len(tile_cache) > MAX_TILE_CACHE_ENTRIES:
            tile_cache.popitem(last=False)
        return work

    def export_sheets(sheets: list[SheetPlan], size_key: str, size_label: str, prefix: str) -> list[Path]:
        if not sheets:
            return []
        paths: list[Path] = []
        if is_single_file_single_sheet:
            out_path = resolve_sibling_output_file(input_path, f"sheet_{size_key}", ext=".jpg")
            out_path.parent.mkdir(parents=True, exist_ok=True)
            targets = [out_path]
        else:
            out_dir = resolve_sibling_output_dir(input_path, f"sheet_{size_key}")
            out_dir.mkdir(parents=True, exist_ok=True)
            targets = [out_dir / f"{prefix}_{idx:03d}.jpg" for idx in range(1, len(sheets) + 1)]

        total_of_size = len(sheets)
        for sheet_idx, (sheet, out_path) in enumerate(zip(sheets, targets), start=1):
            canvas = Image.new("RGB", (sheet.width_px, sheet.height_px), GRAY)
            dx = 0
            dy = 0
            max_y_shifted = 0
            if sheet.placements:
                min_x = min(p.x for p in sheet.placements)
                min_y = min(p.y for p in sheet.placements)
                max_x = max(p.x + p.w for p in sheet.placements)
                max_y = max(p.y + p.h for p in sheet.placements)
                if center:
                    dx = (sheet.width_px - (max_x - min_x)) // 2 - min_x
                    dy = (sheet.height_px - (max_y - min_y)) // 2 - min_y
                max_y_shifted = max_y + dy

            placed_rects: list[tuple[int, int, int, int]] = []
            for p in sheet.placements:
                work = get_placed_tile(p.item.path, p.rotated, p.w, p.h)
                px = p.x + dx
                py = p.y + dy
                canvas.paste(work, (px, py))
                placed_rects.append((px, py, px + p.w, py + p.h))

            if (cut_marks or sheet_label) and not sheet.is_flush_layout:
                draw = ImageDraw.Draw(canvas)
                if cut_marks:
                    gap_px = max(0, cfg.cm_to_px(sheet.gap_cm))
                    for rect in placed_rects:
                        _draw_cut_marks(draw, rect, sheet.width_px, sheet.height_px, gap_px, cfg.dpi)
                if sheet_label and label_font is not None:
                    bottom_clearance = sheet.height_px - max_y_shifted
                    if bottom_clearance >= 14:
                        txt = f"{size_label} | To {sheet_idx}/{total_of_size} | {len(sheet.placements)} tam | {cfg.dpi} DPI"
                        bbox = draw.textbbox((0, 0), txt, font=label_font)
                        tw = bbox[2] - bbox[0]
                        th = bbox[3] - bbox[1]
                        if tw < sheet.width_px - 8 and th + 2 <= bottom_clearance:
                            tx = (sheet.width_px - tw) // 2
                            ty = max_y_shifted + max(1, (bottom_clearance - th) // 2) - bbox[1]
                            draw.text((tx, ty), txt, fill=LABEL_COLOR, font=label_font)

            save_jpeg_srgb(canvas, out_path, dpi=(cfg.dpi, cfg.dpi), quality=quality)
            paths.append(out_path)
        return paths

    for spec in reversed(cfg.paper_specs):
        sheets = plan.sheets_by_size.get(spec.key, [])
        saved_by_size[spec.key] = export_sheets(sheets, spec.key, spec.label, spec.file_prefix)

    return saved_by_size, warnings


def fmt_vnd(amount: int) -> str:
    return f"{amount:,}đ".replace(",", ".")


def format_sheet_breakdown(opt: OptionSummary, cfg: SheetConfig) -> str:
    parts = [
        f"{opt.count_for(spec.key)} tờ {spec.label}"
        for spec in reversed(cfg.paper_specs)
        if opt.count_for(spec.key) > 0
    ]
    return " + ".join(parts) if parts else "0 tờ"


def print_comparison_table(plans: dict[str, OptionSummary], cfg: SheetConfig) -> None:
    cheapest_mode = pick_cheapest_mode(plans, cfg)
    cheapest_cost = plans[cheapest_mode].total_cost
    n_papers = len(cfg.paper_specs)

    print(f"\nSO SÁNH CÁC PHƯƠNG ÁN GHÉP ({n_papers} KHỔ GIẤY):")
    cols_desc = list(reversed(cfg.paper_specs))
    paper_hdr = " | ".join(f"{s.key:>{max(5, len(s.key))}}" for s in cols_desc)
    header = (
        f"{'Phương án':<28} | {paper_hdr} | "
        f"{'Lề/Khe':>11} | {'Tổng tiền':>11} | {'Lấp đầy':>7} | Ghi chú"
    )
    print("-" * len(header))
    print(header)
    print("-" * len(header))

    display_order = [f"all-{s.key}" for s in cfg.paper_specs] + ["hybrid"]
    for mode_key in display_order:
        opt = plans[mode_key]
        if not opt.feasible:
            dash_cols = " | ".join(f"{'-':>{max(5, len(s.key))}}" for s in cols_desc)
            print(
                f"{opt.label:<28} | {dash_cols} | "
                f"{'-':>11} | {'N/A':>11} | {'-':>7} | {opt.reason}"
            )
            continue

        note_parts: list[str] = []
        if opt.total_cost == cheapest_cost:
            note_parts.append("★ RẺ NHẤT")
        else:
            diff = opt.total_cost - cheapest_cost
            note_parts.append(f"+{fmt_vnd(diff)}")

        if mode_key == "hybrid":
            used_sizes = [spec.key for spec in cfg.paper_specs if opt.count_for(spec.key) > 0]
            if len(used_sizes) == 1:
                note_parts.append(f"(trùng Toàn {cfg.paper_by_key[used_sizes[0]].label})")

        val_cols = " | ".join(f"{opt.count_for(s.key):>{max(5, len(s.key))}}" for s in cols_desc)
        print(
            f"{opt.label:<28} | {val_cols} | "
            f"{opt.spacing_label:>11} | "
            f"{fmt_vnd(opt.total_cost):>11} | "
            f"{opt.avg_fill * 100:>6.1f}% | "
            f"{' '.join(note_parts)}"
        )

    print("-" * len(header))
    best = plans[cheapest_mode]
    print(
        f"-> Gợi ý tối ưu: {best.label} "
        f"({format_sheet_breakdown(best, cfg)} = {fmt_vnd(best.total_cost)}, lề/khe: {best.spacing_label})"
    )


def print_plan_report(
    input_dir: Path,
    items: list[PhotoItem],
    plans: dict[str, OptionSummary],
    cfg: SheetConfig,
    margin_cm: float,
    gap_cm: float,
    entries: list[SourcePhotoEntry] | None = None,
    spacing_levels_cm: list[float] | None = None,
) -> None:
    multiplied = [e for e in (entries or []) if e.quantity > 1]
    skipped = [e for e in (entries or []) if e.quantity == 0]
    has_qty_tags = bool(multiplied or skipped)

    if spacing_levels_cm and len(spacing_levels_cm) > 1:
        hi = max(spacing_levels_cm)
        lo = min(spacing_levels_cm)
        spacing_info = f"Lề/khe tự động: {hi:.2f}->{lo:.2f}cm (ưu tiên rộng)"
    else:
        spacing_info = f"Lề cố định: {margin_cm:g}cm | Khe cắt: {gap_cm:g}cm"

    print("=" * 94)
    print(f"PHÂN TÍCH RÁP ẢNH TỐI ƯU CHI PHÍ ({len(cfg.paper_specs)} KHỔ GIẤY) — {input_dir}")
    if has_qty_tags and entries is not None:
        normal_count = sum(1 for e in entries if e.quantity == 1)
        print(
            f"File nguồn: {len(entries)} file "
            f"(thường: {normal_count}, nhân bản: {len(multiplied)}, bỏ qua 0tam: {len(skipped)})"
        )
        print(f"Tổng số tấm cần ráp: {len(items)} tấm | {spacing_info} | {cfg.dpi} DPI sRGB")
    else:
        print(f"Tổng số ảnh: {len(items)} ảnh | {spacing_info} | {cfg.dpi} DPI sRGB")
    print("=" * 94)

    if multiplied:
        print("Chi tiết file nhân bản (<số>tam):")
        for e in multiplied:
            assert e.base_item is not None
            s_cm = min(e.base_item.w_cm, e.base_item.h_cm)
            l_cm = max(e.base_item.w_cm, e.base_item.h_cm)
            print(
                f"  - {e.rel_path} [{e.matched_token}] -> {e.quantity} tấm "
                f"({s_cm:.1f}x{l_cm:.1f}cm)"
            )

    if skipped:
        print("File bỏ qua (0tam):")
        for e in skipped:
            print(f"  - {e.rel_path} [{e.matched_token}] -> 0 tấm (bỏ qua)")

    size_buckets: dict[str, int] = {}
    unique_items: list[PhotoItem] = []
    seen_paths: set[str] = set()
    for it in items:
        s_cm = min(it.w_cm, it.h_cm)
        l_cm = max(it.w_cm, it.h_cm)
        key = f"{s_cm:.1f}x{l_cm:.1f}cm"
        size_buckets[key] = size_buckets.get(key, 0) + 1
        if it.rel_path not in seen_paths:
            seen_paths.add(it.rel_path)
            unique_items.append(it)
    bucket_str = ", ".join(f"{k}: {v} tấm" for k, v in sorted(size_buckets.items()))
    label = "Phân loại kích thước (sau nhân bản)" if has_qty_tags else "Phân loại kích thước"
    print(f"{label}: {bucket_str}")

    if unique_items:
        print(f"Quy đổi kích thước vật lý (từ DPI gốc -> sheet {cfg.dpi} DPI):")
        for it in unique_items[:15]:
            dpi_str = (
                f"{it.src_dpi_x:.0f} DPI"
                if abs(it.src_dpi_x - it.src_dpi_y) < 0.5
                else f"{it.src_dpi_x:.0f}x{it.src_dpi_y:.0f} DPI"
            )
            print(
                f"  - {it.rel_path}: {it.orig_w_px}x{it.orig_h_px} px @ {dpi_str} "
                f"-> {it.w_cm:.2f}x{it.h_cm:.2f} cm -> {it.w_px}x{it.h_px} px @ {cfg.dpi} DPI"
            )
        if len(unique_items) > 15:
            print(f"  ... và {len(unique_items) - 15} file khác")

    warns = [it for it in unique_items if it.warning]
    if warns:
        print("\n[CẢNH BÁO KÍCH THƯỚC / DPI]:")
        for it in warns:
            print(f"  - {it.rel_path}: {it.warning}")

    print_comparison_table(plans, cfg)


def build_json_payload(
    input_dir: Path,
    items: list[PhotoItem],
    plans: dict[str, OptionSummary],
    cfg: SheetConfig,
    entries: list[SourcePhotoEntry] | None = None,
) -> dict:
    cheapest_mode = pick_cheapest_mode(plans, cfg)
    payload: dict = {
        "input_dir": str(input_dir),
        "total_images": len(items),
        "dpi": cfg.dpi,
        "recommended_mode": cheapest_mode,
        "config_source": cfg.config_source,
        "warnings": [{"file": it.rel_path, "warning": it.warning} for it in items if it.warning],
        "plans": {
            k: {
                "mode": p.mode,
                "label": p.label,
                "feasible": p.feasible,
                "reason": p.reason,
                "sheets_by_size": {sz: p.count_for(sz) for sz in cfg.paper_keys},
                "total_sheets": p.total_sheets,
                "total_cost": p.total_cost if p.feasible else None,
                "avg_fill_percent": round(p.avg_fill * 100, 1) if p.feasible else None,
                "spacing_label": p.spacing_label if p.feasible else None,
                "min_spacing_cm": round(p.min_spacing_cm, 2) if p.feasible else None,
                "max_spacing_cm": round(p.max_spacing_cm, 2) if p.feasible else None,
            }
            for k, p in plans.items()
        },
    }
    if entries is not None:
        payload["source_files_count"] = len(entries)
        payload["total_copies"] = len(items)
        payload["multiplied_files"] = [
            {"file": e.rel_path, "token": e.matched_token, "quantity": e.quantity}
            for e in entries
            if e.quantity > 1
        ]
        payload["skipped_files"] = [
            {"file": e.rel_path, "token": e.matched_token, "quantity": 0}
            for e in entries
            if e.quantity == 0
        ]
    return payload
