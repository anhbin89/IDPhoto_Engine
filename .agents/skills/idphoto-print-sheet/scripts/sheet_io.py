"""
Data models, header inspection, directory scanning, and `<N>tam` filename quantity
parsing for Stage 3 (`idphoto-print-sheet`).
"""

from __future__ import annotations

import os
import re
import unicodedata
from dataclasses import dataclass, field, replace
from pathlib import Path

from image_io import SUPPORTED_EXTS, inspect_image_header, is_ignored_entry
from sheet_config import DEFAULT_MARGIN_CM, DEFAULT_GAP_CM, PaperSpec, SheetConfig, TOL_CM

# Nhận diện chính xác `<số>tam` viết liền không dấu (không phân biệt hoa/thường)
# ở bất kỳ vị trí nào trong phần stem tên file (không kế thừa thư mục cha).
QTY_PATTERN = re.compile(r"(?<!\d)(\d+)tam(?![a-zA-ZÀ-ỹ\u0300-\u036f])", re.IGNORECASE)


@dataclass
class PhotoItem:
    index: int
    path: Path
    rel_path: str
    orig_w_px: int
    orig_h_px: int
    src_dpi_x: float
    src_dpi_y: float
    w_cm: float
    h_cm: float
    w_px: int  # Kích thước ở DPI của SheetConfig
    h_px: int
    scaled_down: bool = False
    warning: str | None = None

    @property
    def short_cm(self) -> float:
        return min(self.w_cm, self.h_cm)

    @property
    def long_cm(self) -> float:
        return max(self.w_cm, self.h_cm)

    @property
    def area_px(self) -> int:
        return self.w_px * self.h_px

    def fits_paper(self, paper_spec: PaperSpec) -> bool:
        return self.short_cm <= paper_spec.w_cm + TOL_CM and self.long_cm <= paper_spec.h_cm + TOL_CM

    @property
    def is_6x9(self) -> bool:
        return (5.7 <= self.short_cm <= 6.15) and (8.7 <= self.long_cm <= 9.15)

    @property
    def is_9x127(self) -> bool:
        return (8.7 <= self.short_cm <= 9.15) and (12.4 <= self.long_cm <= 12.85)

    @property
    def is_10x15(self) -> bool:
        return (9.7 <= self.short_cm <= 10.15) and (14.7 <= self.long_cm <= 15.15)


@dataclass
class Placement:
    item: PhotoItem
    x: int
    y: int
    w: int
    h: int
    rotated: bool  # True nếu xoay 90° so với ảnh sau EXIF transpose


@dataclass
class SheetPlan:
    kind: str
    width_px: int
    height_px: int
    placements: list[Placement] = field(default_factory=list)
    note: str = ""
    margin_cm: float = DEFAULT_MARGIN_CM
    gap_cm: float = DEFAULT_GAP_CM

    @property
    def is_flush_layout(self) -> bool:
        return self.note == "full-sheet" or self.note.endswith("-flush")

    @property
    def used_area_px(self) -> int:
        return sum(p.w * p.h for p in self.placements)

    @property
    def fill_ratio(self) -> float:
        total = self.width_px * self.height_px
        return (self.used_area_px / total) if total > 0 else 0.0


@dataclass
class OptionSummary:
    mode: str
    label: str
    feasible: bool
    reason: str = ""
    sheets_by_size: dict[str, list[SheetPlan]] = field(default_factory=dict)
    prices: dict[str, int] = field(default_factory=dict)
    paper_order: tuple[str, ...] = field(default_factory=tuple)

    def count_for(self, key: str) -> int:
        return len(self.sheets_by_size.get(key, ()))

    @property
    def all_sheets(self) -> list[SheetPlan]:
        keys = self.paper_order if self.paper_order else tuple(self.sheets_by_size.keys())
        out: list[SheetPlan] = []
        for k in reversed(keys):
            out.extend(self.sheets_by_size.get(k, ()))
        return out

    @property
    def total_sheets(self) -> int:
        return sum(len(v) for v in self.sheets_by_size.values())

    @property
    def total_cost(self) -> int:
        return sum(len(sheets) * self.prices.get(k, 0) for k, sheets in self.sheets_by_size.items())

    @property
    def avg_fill(self) -> float:
        sheets = self.all_sheets
        if not sheets:
            return 0.0
        total_used = sum(s.used_area_px for s in sheets)
        total_area = sum(s.width_px * s.height_px for s in sheets)
        return (total_used / total_area) if total_area > 0 else 0.0

    @property
    def _spaced_sheets(self) -> list[SheetPlan]:
        return [s for s in self.all_sheets if not s.is_flush_layout]

    @property
    def min_spacing_cm(self) -> float:
        spaced = self._spaced_sheets
        if not spaced:
            return DEFAULT_MARGIN_CM
        return min(min(s.margin_cm, s.gap_cm) for s in spaced)

    @property
    def max_spacing_cm(self) -> float:
        spaced = self._spaced_sheets
        if not spaced:
            return DEFAULT_MARGIN_CM
        return max(max(s.margin_cm, s.gap_cm) for s in spaced)

    @property
    def avg_spacing_cm(self) -> float:
        spaced = self._spaced_sheets
        if not spaced:
            return DEFAULT_MARGIN_CM
        return sum(min(s.margin_cm, s.gap_cm) for s in spaced) / len(spaced)

    @property
    def spacing_label(self) -> str:
        sheets = self.all_sheets
        if not sheets:
            return "-"
        spaced = self._spaced_sheets
        if not spaced:
            return "sát mép"
        pairs = {(round(s.margin_cm, 2), round(s.gap_cm, 2)) for s in spaced}
        if len(pairs) == 1:
            m, g = next(iter(pairs))
            if abs(m - g) < 1e-6:
                return f"{m:.2f}cm"
            return f"{m:.2f}/{g:.2f}cm"
        lo = min(min(m, g) for m, g in pairs)
        hi = max(max(m, g) for m, g in pairs)
        if abs(lo - hi) < 1e-6:
            return f"{lo:.2f}cm"
        return f"{lo:.2f}-{hi:.2f}cm"


@dataclass
class SourcePhotoEntry:
    path: Path
    rel_path: str
    quantity: int
    matched_token: str | None
    base_item: PhotoItem | None  # None nếu quantity == 0 (bỏ qua)


class MultipleQuantityTagError(ValueError):
    def __init__(self, rel_path: str, tokens: list[str]) -> None:
        self.rel_path = rel_path
        self.tokens = tokens
        super().__init__(
            f"{rel_path}: phát hiện {len(tokens)} cụm số lượng ({', '.join(tokens)})"
        )


def inspect_photo(index: int, path: Path, root: Path, cfg: SheetConfig) -> PhotoItem:
    """Read image header (no pixel decode) and convert physical cm to pixels at `cfg.dpi`."""
    w_px_orig, h_px_orig, exact_dpi, _ = inspect_image_header(path)
    if exact_dpi is not None:
        dx, dy = exact_dpi
        dpi_found = True
    else:
        dx, dy = float(cfg.dpi), float(cfg.dpi)
        dpi_found = False

    w_cm = cfg.px_to_cm(round(w_px_orig * (cfg.dpi / dx))) if dpi_found else cfg.px_to_cm(w_px_orig)
    # Exact float cm calculation using source DPI:
    w_cm = (w_px_orig / dx) * 2.54
    h_cm = (h_px_orig / dy) * 2.54

    short_cm = min(w_cm, h_cm)
    long_cm = max(w_cm, h_cm)

    scaled_down = False
    warnings_list: list[str] = []

    if not dpi_found:
        warnings_list.append(
            f"Thiếu metadata DPI gốc — đang fallback {cfg.dpi} DPI "
            f"(tính thành {w_cm:.2f}x{h_cm:.2f}cm; kiểm tra lại nếu file gốc bị mất header DPI)."
        )

    max_paper = cfg.max_paper
    if short_cm > max_paper.w_cm + TOL_CM or long_cm > max_paper.h_cm + TOL_CM:
        scale = min(max_paper.w_cm / short_cm, max_paper.h_cm / long_cm)
        orig_w_cm, orig_h_cm = w_cm, h_cm
        w_cm *= scale
        h_cm *= scale
        scaled_down = True
        warnings_list.append(
            f"Ảnh vượt khổ {max_paper.label} ({orig_w_cm:.2f}x{orig_h_cm:.2f}cm @ {dx:.0f} DPI) "
            f"-> tự thu nhỏ giữ tỉ lệ thành {w_cm:.2f}x{h_cm:.2f}cm"
        )

    warning: str | None = " | ".join(warnings_list) if warnings_list else None

    w_px = max(1, cfg.cm_to_px(w_cm))
    h_px = max(1, cfg.cm_to_px(h_cm))

    max_w_px = max_paper.w_px(cfg.dpi)
    max_h_px = max_paper.h_px(cfg.dpi)

    matched_std = False
    if w_px <= h_px:
        for spec in cfg.paper_specs:
            if abs(w_cm - spec.w_cm) <= TOL_CM and abs(h_cm - spec.h_cm) <= TOL_CM:
                w_px, h_px = spec.w_px(cfg.dpi), spec.h_px(cfg.dpi)
                matched_std = True
                break
        if not matched_std:
            w_px = min(w_px, max_w_px)
            h_px = min(h_px, max_h_px)
    else:
        for spec in cfg.paper_specs:
            if abs(h_cm - spec.w_cm) <= TOL_CM and abs(w_cm - spec.h_cm) <= TOL_CM:
                w_px, h_px = spec.h_px(cfg.dpi), spec.w_px(cfg.dpi)
                matched_std = True
                break
        if not matched_std:
            w_px = min(w_px, max_h_px)
            h_px = min(h_px, max_w_px)

    rel_path = str(path.relative_to(root))
    return PhotoItem(
        index=index,
        path=path,
        rel_path=rel_path,
        orig_w_px=w_px_orig,
        orig_h_px=h_px_orig,
        src_dpi_x=dx,
        src_dpi_y=dy,
        w_cm=w_cm,
        h_cm=h_cm,
        w_px=w_px,
        h_px=h_px,
        scaled_down=scaled_down,
        warning=warning,
    )


def scan_images_recursive(input_dir: Path) -> list[Path]:
    found: list[Path] = []
    for root, dirs, files in os.walk(input_dir):
        dirs[:] = sorted(
            d
            for d in dirs
            if not is_ignored_entry(d) and not d.lower().startswith("output_")
        )
        for fname in sorted(files, key=str.lower):
            if is_ignored_entry(fname):
                continue
            fpath = Path(root) / fname
            if fpath.suffix.lower() in SUPPORTED_EXTS:
                found.append(fpath)
    return found


def parse_quantity_from_filename(
    path: Path, rel_path: str | None = None
) -> tuple[int, str | None]:
    """
    Đọc số lượng tấm từ tên file (chỉ phần stem, chuẩn hóa NFC để khớp cả NFD macOS).
    """
    stem_nfc = unicodedata.normalize("NFC", path.stem)
    matches = list(QTY_PATTERN.finditer(stem_nfc))
    if not matches:
        return 1, None
    if len(matches) > 1:
        tokens = [m.group(0) for m in matches]
        raise MultipleQuantityTagError(rel_path or path.name, tokens)
    m = matches[0]
    return int(m.group(1)), m.group(0)


def expand_photos_by_filename(
    image_paths: list[Path],
    base_root: Path,
    cfg: SheetConfig,
    ignore_qty: bool = False,
    copies_override: int | None = None,
) -> tuple[list[SourcePhotoEntry], list[PhotoItem], list[MultipleQuantityTagError]]:
    """Expand photo list according to `<N>tam` tags or explicit `--copies`/`--fill`."""
    errors: list[MultipleQuantityTagError] = []
    parsed: list[tuple[Path, str, int, str | None]] = []

    for p in image_paths:
        rel_path = str(p.relative_to(base_root))
        if copies_override is not None:
            parsed.append((p, rel_path, copies_override, f"{copies_override}tam (override)"))
            continue
        if ignore_qty:
            parsed.append((p, rel_path, 1, None))
            continue
        try:
            qty, token = parse_quantity_from_filename(p, rel_path=rel_path)
            parsed.append((p, rel_path, qty, token))
        except MultipleQuantityTagError as exc:
            errors.append(exc)

    if errors:
        return [], [], errors

    entries: list[SourcePhotoEntry] = []
    expanded_items: list[PhotoItem] = []
    next_index = 0

    for p, rel_path, qty, token in parsed:
        if qty == 0:
            entries.append(
                SourcePhotoEntry(
                    path=p,
                    rel_path=rel_path,
                    quantity=0,
                    matched_token=token,
                    base_item=None,
                )
            )
            continue

        base = inspect_photo(next_index, p, base_root, cfg)
        entries.append(
            SourcePhotoEntry(
                path=p,
                rel_path=rel_path,
                quantity=qty,
                matched_token=token,
                base_item=base,
            )
        )

        expanded_items.append(base)
        next_index += 1
        for _ in range(qty - 1):
            clone = replace(base, index=next_index, warning=None)
            expanded_items.append(clone)
            next_index += 1

    return entries, expanded_items, []
