from __future__ import annotations

import argparse
import itertools
import json
import math
import os
import re
import sys
import unicodedata
from dataclasses import dataclass, field, replace
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
_LIB_DIR = _SCRIPT_DIR.parents[2] / "lib"
if str(_LIB_DIR) not in sys.path:
    sys.path.insert(0, str(_LIB_DIR))

from image_io import (  # noqa: E402
    ensure_venv,
    init_image_backends,
    is_ignored_entry,
    resolve_sibling_output_dir,
    resolve_sibling_output_file,
)

ensure_venv(__file__, project_root=_SCRIPT_DIR.parents[3])
HAS_HEIF, HAS_PSD = init_image_backends()

from PIL import Image, ImageOps  # noqa: E402

if HAS_PSD:
    from psd_tools import PSDImage  # type: ignore  # noqa: E402

from color_srgb import (  # noqa: E402
    GRAY,
    SRGB_ICC_BYTES,
    WHITE,
    convert_to_srgb_rgb,
    extract_icc_profile,
)

DPI = 300
CM_PER_INCH = 2.54

DEFAULT_MARGIN_CM = 0.20
DEFAULT_GAP_CM = 0.20
DEFAULT_MIN_MARGIN_CM = 0.05
SPACING_STEP_CM = 0.05


def build_spacing_levels(
    max_cm: float = DEFAULT_MARGIN_CM,
    min_cm: float = DEFAULT_MIN_MARGIN_CM,
    step_cm: float = SPACING_STEP_CM,
) -> list[float]:
    """Tạo danh sách các nấc lề/khe cắt giảm dần từ max_cm xuống min_cm theo bước step_cm."""
    max_v = round(max(0.0, max_cm), 4)
    min_v = round(max(0.0, min_cm), 4)
    if min_v >= max_v or step_cm <= 0:
        return [round(max_v, 2)]
    levels: list[float] = []
    cur = max_v
    while cur > min_v + 1e-6:
        val = round(cur, 2)
        if not levels or abs(levels[-1] - val) > 1e-6:
            levels.append(val)
        cur -= step_cm
    min_r = round(min_v, 2)
    if not levels or abs(levels[-1] - min_r) > 1e-6:
        levels.append(min_r)
    return levels

# Nhận diện chính xác `<số>tam` viết liền không dấu (không phân biệt hoa/thường)
# ở bất kỳ vị trí nào trong phần stem tên file (không kế thừa thư mục cha).
QTY_PATTERN = re.compile(r"(?<!\d)(\d+)tam(?![a-zA-ZÀ-ỹ\u0300-\u036f])", re.IGNORECASE)

SUPPORTED_EXTS = {
    ".jpg",
    ".jpeg",
    ".jfif",
    ".png",
    ".webp",
    ".tif",
    ".tiff",
    ".bmp",
    ".gif",
}
if HAS_HEIF or os.path.exists("/usr/bin/sips"):
    SUPPORTED_EXTS.update({".heic", ".heif"})
if HAS_PSD:
    SUPPORTED_EXTS.update({".psd", ".psb"})


def cm_to_px(cm: float, dpi: int | None = None) -> int:
    d = DPI if dpi is None else dpi
    return round((cm / CM_PER_INCH) * d)


def px_to_cm(px: int, dpi: float | None = None) -> float:
    d = DPI if dpi is None else dpi
    return (px / d) * CM_PER_INCH


TOL_CM = 0.06  # Dung sai 0.6mm cho sai số làm tròn pixel/DPI


@dataclass(frozen=True)
class PaperSpec:
    key: str  # "9x12.7" | "10x15" | "12.7x18" | "15x21"
    label: str
    w_cm: float
    h_cm: float
    default_price: int
    output_dir_name: str
    file_prefix: str

    @property
    def w_px(self) -> int:
        return cm_to_px(self.w_cm)

    @property
    def h_px(self) -> int:
        return cm_to_px(self.h_cm)

    @property
    def area_px(self) -> int:
        return self.w_px * self.h_px


# 5 khổ giấy in chuẩn (luôn xuất dọc ở DPI mục tiêu, mặc định 300 DPI), sắp xếp từ nhỏ -> lớn
PAPER_SPECS: tuple[PaperSpec, ...] = (
    PaperSpec(
        key="9x12.7",
        label="9x12.7cm",
        w_cm=9.0,
        h_cm=12.7,
        default_price=2700,
        output_dir_name="output_9x12.7",
        file_prefix="sheet_9x12.7",
    ),
    PaperSpec(
        key="10x15",
        label="10x15cm",
        w_cm=10.0,
        h_cm=15.0,
        default_price=3200,
        output_dir_name="output_10x15",
        file_prefix="sheet_10x15",
    ),
    PaperSpec(
        key="11x15",
        label="11x15cm",
        w_cm=11.0,
        h_cm=15.0,
        default_price=3200,
        output_dir_name="output_11x15",
        file_prefix="sheet_11x15",
    ),
    PaperSpec(
        key="12.7x18",
        label="12.7x18cm",
        w_cm=12.7,
        h_cm=18.0,
        default_price=3700,
        output_dir_name="output_12.7x18",
        file_prefix="sheet_12.7x18",
    ),
    PaperSpec(
        key="15x21",
        label="15x21cm",
        w_cm=15.0,
        h_cm=21.0,
        default_price=4800,
        output_dir_name="output_15x21",
        file_prefix="sheet_15x21",
    ),
)

PAPER_BY_KEY: dict[str, PaperSpec] = {p.key: p for p in PAPER_SPECS}
PAPER_KEYS: tuple[str, ...] = tuple(p.key for p in PAPER_SPECS)
DEFAULT_PRICES: dict[str, int] = {p.key: p.default_price for p in PAPER_SPECS}
MAX_PAPER: PaperSpec = PAPER_SPECS[-1]  # 15x21cm

# Hằng số pixel nhanh cho từng khổ (tự cập nhật khi đổi --dpi)
P9_W_PX, P9_H_PX = PAPER_BY_KEY["9x12.7"].w_px, PAPER_BY_KEY["9x12.7"].h_px  # 1063 x 1500
P10_W_PX, P10_H_PX = PAPER_BY_KEY["10x15"].w_px, PAPER_BY_KEY["10x15"].h_px  # 1181 x 1772
P11_W_PX, P11_H_PX = PAPER_BY_KEY["11x15"].w_px, PAPER_BY_KEY["11x15"].h_px  # 1299 x 1772
P13_W_PX, P13_H_PX = PAPER_BY_KEY["12.7x18"].w_px, PAPER_BY_KEY["12.7x18"].h_px  # 1500 x 2126
P15_W_PX, P15_H_PX = PAPER_BY_KEY["15x21"].w_px, PAPER_BY_KEY["15x21"].h_px  # 1772 x 2480


def set_sheet_dpi(new_dpi: int) -> None:
    global DPI, P9_W_PX, P9_H_PX, P10_W_PX, P10_H_PX, P11_W_PX, P11_H_PX, P13_W_PX, P13_H_PX, P15_W_PX, P15_H_PX
    DPI = int(new_dpi)
    P9_W_PX, P9_H_PX = PAPER_BY_KEY["9x12.7"].w_px, PAPER_BY_KEY["9x12.7"].h_px
    P10_W_PX, P10_H_PX = PAPER_BY_KEY["10x15"].w_px, PAPER_BY_KEY["10x15"].h_px
    P11_W_PX, P11_H_PX = PAPER_BY_KEY["11x15"].w_px, PAPER_BY_KEY["11x15"].h_px
    P13_W_PX, P13_H_PX = PAPER_BY_KEY["12.7x18"].w_px, PAPER_BY_KEY["12.7x18"].h_px
    P15_W_PX, P15_H_PX = PAPER_BY_KEY["15x21"].w_px, PAPER_BY_KEY["15x21"].h_px


# Ánh xạ tên chế độ cũ -> mới (giữ tương thích ngược)
MODE_ALIASES: dict[str, str] = {
    "all-small": "all-9x12.7",
    "all-large": "all-12.7x18",
}

ALL_MODE_CHOICES: tuple[str, ...] = (
    "plan",
    "all-9x12.7",
    "all-10x15",
    "all-11x15",
    "all-12.7x18",
    "all-15x21",
    "hybrid",
    "auto",
    "all-small",
    "all-large",
)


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
    w_px: int  # Kích thước ở 300 DPI
    h_px: int  # Kích thước ở 300 DPI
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

    def fits_paper(self, paper_key: str) -> bool:
        spec = PAPER_BY_KEY[paper_key]
        return self.short_cm <= spec.w_cm + TOL_CM and self.long_cm <= spec.h_cm + TOL_CM

    @property
    def fits_small(self) -> bool:
        return self.fits_paper("9x12.7")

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
    kind: str  # "9x12.7" | "10x15" | "12.7x18" | "15x21"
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
    prices: dict[str, int] = field(default_factory=lambda: dict(DEFAULT_PRICES))

    def count_for(self, key: str) -> int:
        return len(self.sheets_by_size.get(key, ()))

    @property
    def all_sheets(self) -> list[SheetPlan]:
        out: list[SheetPlan] = []
        for k in reversed(PAPER_KEYS):
            out.extend(self.sheets_by_size.get(k, ()))
        return out

    @property
    def total_sheets(self) -> int:
        return sum(len(v) for v in self.sheets_by_size.values())

    @property
    def total_cost(self) -> int:
        return sum(
            len(sheets) * self.prices.get(k, PAPER_BY_KEY[k].default_price)
            for k, sheets in self.sheets_by_size.items()
        )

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


# ---------------------------------------------------------------------------
# Đọc ảnh, DPI và chuẩn hóa kích thước vật lý
# ---------------------------------------------------------------------------


def _parse_dpi_with_flag(info: dict) -> tuple[float, float, bool]:
    raw = info.get("dpi")
    if isinstance(raw, (tuple, list)) and len(raw) >= 2:
        try:
            dx = float(raw[0])
            dy = float(raw[1])
            if 10.0 <= dx <= 10000.0 and 10.0 <= dy <= 10000.0:
                return dx, dy, True
        except Exception:
            pass
    return float(DPI), float(DPI), False


def _parse_dpi(info: dict) -> tuple[float, float]:
    dx, dy, _ = _parse_dpi_with_flag(info)
    return dx, dy


def _get_exif_orientation(img: Image.Image) -> int:
    try:
        exif = img.getexif()
        if exif:
            return int(exif.get(274, 1))
    except Exception:
        pass
    return 1


def _open_raw_image(path: Path) -> tuple[Image.Image, bytes | None, tuple[float, float]]:
    ext = path.suffix.lower()
    if ext in {".psd", ".psb"} and HAS_PSD:
        psd = PSDImage.open(str(path))
        composite = psd.composite()
        dpi = (float(DPI), float(DPI))
        try:
            res = psd.image_resources.get_data(1005)
            if res and hasattr(res, "horizontal") and hasattr(res, "vertical"):
                dx = float(res.horizontal)
                dy = float(res.vertical)
                if 10.0 <= dx <= 10000.0 and 10.0 <= dy <= 10000.0:
                    dpi = (dx, dy)
        except Exception:
            pass
        icc = None
        try:
            icc_raw = psd.image_resources.get_data(1039)
            if isinstance(icc_raw, (bytes, bytearray)) and icc_raw:
                icc = bytes(icc_raw)
        except Exception:
            pass
        return composite, icc, dpi

    with Image.open(path) as opened:
        dpi = _parse_dpi(opened.info)
        orientation = _get_exif_orientation(opened)
        icc = extract_icc_profile(opened)
        img = ImageOps.exif_transpose(opened)
        img.load()
        if orientation in (5, 6, 7, 8):
            dpi = (dpi[1], dpi[0])
        return img, icc, dpi


def load_image_srgb(path: Path) -> tuple[Image.Image, str | None]:
    img, icc, _ = _open_raw_image(path)
    return convert_to_srgb_rgb(img, icc_bytes=icc, alpha_bg_color=WHITE)


def inspect_photo(index: int, path: Path, root: Path) -> PhotoItem:
    ext = path.suffix.lower()
    dpi_found = True
    if ext in {".psd", ".psb"} and HAS_PSD:
        img, _, (dx, dy) = _open_raw_image(path)
        w_px_orig, h_px_orig = img.size
    else:
        with Image.open(path) as opened:
            dx, dy, dpi_found = _parse_dpi_with_flag(opened.info)
            orientation = _get_exif_orientation(opened)
            w_px_orig, h_px_orig = opened.size
            if orientation in (5, 6, 7, 8):
                w_px_orig, h_px_orig = h_px_orig, w_px_orig
                dx, dy = dy, dx

    w_cm = px_to_cm(w_px_orig, dx)
    h_cm = px_to_cm(h_px_orig, dy)

    short_cm = min(w_cm, h_cm)
    long_cm = max(w_cm, h_cm)

    scaled_down = False
    warnings_list: list[str] = []

    if not dpi_found:
        warnings_list.append(
            f"Thiếu metadata DPI gốc — đang fallback {DPI} DPI "
            f"(tính thành {w_cm:.2f}x{h_cm:.2f}cm; kiểm tra lại nếu file gốc bị mất header DPI)."
        )

    if short_cm > MAX_PAPER.w_cm + TOL_CM or long_cm > MAX_PAPER.h_cm + TOL_CM:
        scale = min(MAX_PAPER.w_cm / short_cm, MAX_PAPER.h_cm / long_cm)
        orig_w_cm, orig_h_cm = w_cm, h_cm
        w_cm *= scale
        h_cm *= scale
        scaled_down = True
        warnings_list.append(
            f"Ảnh vượt khổ {MAX_PAPER.label} ({orig_w_cm:.2f}x{orig_h_cm:.2f}cm @ {dx:.0f} DPI) "
            f"-> tự thu nhỏ giữ tỉ lệ thành {w_cm:.2f}x{h_cm:.2f}cm"
        )

    warning: str | None = " | ".join(warnings_list) if warnings_list else None

    w_px = max(1, cm_to_px(w_cm))
    h_px = max(1, cm_to_px(h_cm))

    # Kẹp sai số làm tròn 1-2px với 4 khổ chuẩn
    matched_std = False
    if w_px <= h_px:
        for spec in PAPER_SPECS:
            if abs(w_cm - spec.w_cm) <= TOL_CM and abs(h_cm - spec.h_cm) <= TOL_CM:
                w_px, h_px = spec.w_px, spec.h_px
                matched_std = True
                break
        if not matched_std:
            w_px = min(w_px, MAX_PAPER.w_px)
            h_px = min(h_px, MAX_PAPER.h_px)
    else:
        for spec in PAPER_SPECS:
            if abs(h_cm - spec.w_cm) <= TOL_CM and abs(w_cm - spec.h_cm) <= TOL_CM:
                w_px, h_px = spec.h_px, spec.w_px
                matched_std = True
                break
        if not matched_std:
            w_px = min(w_px, MAX_PAPER.h_px)
            h_px = min(h_px, MAX_PAPER.w_px)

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
        # Bỏ qua thư mục ẩn/rác và mọi thư mục output_*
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


def parse_quantity_from_filename(
    path: Path, rel_path: str | None = None
) -> tuple[int, str | None]:
    """
    Đọc số lượng tấm từ tên file (chỉ phần stem, bỏ qua tên thư mục cha).
    - Không có `<số>tam` -> trả về (1, None).
    - Có đúng 1 cụm `<số>tam` -> trả về (int(số), token_khớp).
    - Có từ 2 cụm `<số>tam` trở lên -> ném MultipleQuantityTagError.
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
    ignore_qty: bool = False,
    copies_override: int | None = None,
) -> tuple[list[SourcePhotoEntry], list[PhotoItem], list[MultipleQuantityTagError]]:
    """
    Quét và nhân bản danh sách PhotoItem trong bộ nhớ theo `<số>tam` trong tên file
    (hoặc theo `copies_override` nếu được truyền qua `--copies` / `--fill`).
    """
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

        base = inspect_photo(next_index, p, base_root)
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


# ---------------------------------------------------------------------------
# Thuật toán 2D Bin Packing (MaxRects + xoay 90° tự do)
# ---------------------------------------------------------------------------


class MaxRectsBin:
    """Một thùng chữ nhật dùng thuật toán MaxRects với khả năng xoay 90° tự do."""

    def __init__(self, width: int, height: int) -> None:
        self.width = width
        self.height = height
        self.free_rects: list[tuple[int, int, int, int]] = [(0, 0, width, height)]
        self.used_rects: list[tuple[int, int, int, int]] = []

    def find_position(
        self, w: int, h: int, heuristic: str = "bssf", allow_rotate: bool = True
    ) -> tuple[int, int, int, int, bool, tuple[int, int]] | None:
        """Tìm vị trí tốt nhất (x, y, placed_w, placed_h, rotated, score)."""
        best: tuple[int, int, int, int, bool, tuple[int, int]] | None = None
        orientations = [(w, h, False)]
        if allow_rotate and w != h:
            orientations.append((h, w, True))

        for fx, fy, fw, fh in self.free_rects:
            for pw, ph, rot in orientations:
                if pw <= fw and ph <= fh:
                    leftover_h = abs(fw - pw)
                    leftover_v = abs(fh - ph)
                    short_side = min(leftover_h, leftover_v)
                    long_side = max(leftover_h, leftover_v)
                    area_fit = fw * fh - pw * ph

                    if heuristic == "bssf":
                        score = (short_side, long_side)
                    elif heuristic == "blsf":
                        score = (long_side, short_side)
                    elif heuristic == "baf":
                        score = (area_fit, short_side)
                    elif heuristic == "bl":
                        score = (fy + ph, fx)
                    else:
                        score = (short_side, long_side)

                    if best is None or score < best[5]:
                        best = (fx, fy, pw, ph, rot, score)
        return best

    def place_rect(self, x: int, y: int, w: int, h: int) -> None:
        new_free: list[tuple[int, int, int, int]] = []
        for fx, fy, fw, fh in self.free_rects:
            if not self._split_free_node(fx, fy, fw, fh, x, y, w, h, new_free):
                new_free.append((fx, fy, fw, fh))
        self.free_rects = self._prune_free_list(new_free)
        self.used_rects.append((x, y, w, h))

    @staticmethod
    def _split_free_node(
        fx: int,
        fy: int,
        fw: int,
        fh: int,
        x: int,
        y: int,
        w: int,
        h: int,
        out: list[tuple[int, int, int, int]],
    ) -> bool:
        if x >= fx + fw or x + w <= fx or y >= fy + fh or y + h <= fy:
            return False

        if x < fx + fw and x + w > fx:
            if y > fy and y < fy + fh:
                out.append((fx, fy, fw, y - fy))
            if y + h < fy + fh:
                out.append((fx, y + h, fw, (fy + fh) - (y + h)))

        if y < fy + fh and y + h > fy:
            if x > fx and x < fx + fw:
                out.append((fx, fy, x - fx, fh))
            if x + w < fx + fw:
                out.append((x + w, fy, (fx + fw) - (x + w), fh))

        return True

    @staticmethod
    def _prune_free_list(
        rects: list[tuple[int, int, int, int]]
    ) -> list[tuple[int, int, int, int]]:
        n = len(rects)
        keep = [True] * n
        for i in range(n):
            if not keep[i]:
                continue
            ax, ay, aw, ah = rects[i]
            for j in range(i + 1, n):
                if not keep[j]:
                    continue
                bx, by, bw, bh = rects[j]
                if ax >= bx and ay >= by and ax + aw <= bx + bw and ay + ah <= by + bh:
                    keep[i] = False
                    break
                if bx >= ax and by >= ay and bx + bw <= ax + aw and by + bh <= ay + ah:
                    keep[j] = False
        return [rects[i] for i in range(n) if keep[i]]


def _orient_for_box(item: PhotoItem, target_w: int, target_h: int) -> tuple[int, int, bool]:
    """Trả về (w, h, rotated) sao cho khớp hướng với hộp đích (target_w, target_h)."""
    want_landscape = target_w >= target_h
    is_landscape = item.w_px >= item.h_px
    if want_landscape == is_landscape:
        return item.w_px, item.h_px, False
    return item.h_px, item.w_px, True


def _fit_proportional(w: int, h: int, max_w: int, max_h: int) -> tuple[int, int]:
    """Nếu vượt quá hộp tối đa thì thu nhỏ đúng tỉ lệ gốc (không bóp méo, không cắt)."""
    if w <= max_w and h <= max_h:
        return w, h
    scale = min(max_w / w, max_h / h)
    return max(1, round(w * scale)), max(1, round(h * scale))


def _make_full_sheet(item: PhotoItem, kind: str) -> SheetPlan:
    spec = PAPER_BY_KEY[kind]
    sheet_w, sheet_h = spec.w_px, spec.h_px
    pw, ph, rot = _orient_for_box(item, sheet_w, sheet_h)
    pw, ph = _fit_proportional(pw, ph, sheet_w, sheet_h)
    x = (sheet_w - pw) // 2
    y = (sheet_h - ph) // 2
    return SheetPlan(
        kind=kind,
        width_px=sheet_w,
        height_px=sheet_h,
        placements=[Placement(item=item, x=x, y=y, w=pw, h=ph, rotated=rot)],
        note="full-sheet",
    )


def _make_pair_6x9_on_9x127(a: PhotoItem, b: PhotoItem) -> SheetPlan:
    """Ngoại lệ: 2 ảnh 6x9cm trên 1 tờ 9x12.7cm (sát lề trái/phải, chia đều 3 khoảng dọc)."""
    w1, h1, r1 = _orient_for_box(a, P9_W_PX, 1)  # ngang ~1063x709
    w2, h2, r2 = _orient_for_box(b, P9_W_PX, 1)
    w1, h1 = _fit_proportional(w1, h1, P9_W_PX, P9_H_PX // 2)
    w2, h2 = _fit_proportional(w2, h2, P9_W_PX, P9_H_PX // 2)

    rem_y = max(0, P9_H_PX - h1 - h2)
    g1 = rem_y // 3
    g2 = (rem_y - g1) // 2

    x1 = (P9_W_PX - w1) // 2
    x2 = (P9_W_PX - w2) // 2
    y1 = g1
    y2 = g1 + h1 + g2

    return SheetPlan(
        kind="9x12.7",
        width_px=P9_W_PX,
        height_px=P9_H_PX,
        placements=[
            Placement(item=a, x=x1, y=y1, w=w1, h=h1, rotated=r1),
            Placement(item=b, x=x2, y=y2, w=w2, h=h2, rotated=r2),
        ],
        note="2x6x9-flush",
    )


def _make_quad_6x9_on_127x18(items: list[PhotoItem]) -> SheetPlan:
    """Ngoại lệ: 4 ảnh 6x9cm trên 1 tờ 12.7x18cm (2 cột x 2 hàng, sát mép trên/dưới, chia đều 3 khe ngang)."""
    assert len(items) == 4
    oriented = [_orient_for_box(it, 1, P13_H_PX) for it in items]  # dọc ~709x1063
    fitted = [_fit_proportional(w, h, P13_W_PX // 2, P13_H_PX // 2) for w, h, _ in oriented]
    ws = [w for w, _ in fitted]

    col_w0 = max(ws[0], ws[2])
    col_w1 = max(ws[1], ws[3])
    rem_x = max(0, P13_W_PX - col_w0 - col_w1)
    gx1 = rem_x // 3
    gx2 = (rem_x - gx1) // 2

    col_xs = [gx1, gx1 + col_w0 + gx2]
    row_ys = [0, P13_H_PX // 2]

    placements: list[Placement] = []
    for idx, (it, (_, _, rot), (cw, ch)) in enumerate(zip(items, oriented, fitted)):
        r = idx // 2
        c = idx % 2
        cx = col_xs[c] + ((col_w0 if c == 0 else col_w1) - cw) // 2
        cy = row_ys[r] + (P13_H_PX // 2 - ch) // 2
        placements.append(Placement(item=it, x=cx, y=cy, w=cw, h=ch, rotated=rot))

    return SheetPlan(
        kind="12.7x18",
        width_px=P13_W_PX,
        height_px=P13_H_PX,
        placements=placements,
        note="4x6x9-flush",
    )


def _make_pair_9x127_on_127x18(a: PhotoItem, b: PhotoItem) -> SheetPlan:
    """Ngoại lệ: 2 ảnh 9x12.7cm trên 1 tờ 12.7x18cm (sát lề mép và sát nhau)."""
    w1, h1, r1 = _orient_for_box(a, P13_W_PX, 1)  # ngang 1500x1063
    w2, h2, r2 = _orient_for_box(b, P13_W_PX, 1)
    w1, h1 = _fit_proportional(w1, h1, P13_W_PX, P13_H_PX // 2)
    w2, h2 = _fit_proportional(w2, h2, P13_W_PX, P13_H_PX - h1)

    x1 = (P13_W_PX - w1) // 2
    x2 = (P13_W_PX - w2) // 2
    return SheetPlan(
        kind="12.7x18",
        width_px=P13_W_PX,
        height_px=P13_H_PX,
        placements=[
            Placement(item=a, x=x1, y=0, w=w1, h=h1, rotated=r1),
            Placement(item=b, x=x2, y=h1, w=w2, h=h2, rotated=r2),
        ],
        note="2x9x12.7-flush",
    )


def _make_pair_10x15_on_15x21(a: PhotoItem, b: PhotoItem) -> SheetPlan:
    """Ngoại lệ: 2 ảnh 10x15cm trên 1 tờ 15x21cm (xoay ngang, sát mép trái/phải, chia đều 3 khe dọc ~0.33cm)."""
    w1, h1, r1 = _orient_for_box(a, P15_W_PX, 1)  # ngang ~1772x1181
    w2, h2, r2 = _orient_for_box(b, P15_W_PX, 1)
    w1, h1 = _fit_proportional(w1, h1, P15_W_PX, P15_H_PX // 2)
    w2, h2 = _fit_proportional(w2, h2, P15_W_PX, P15_H_PX - h1)

    rem_y = max(0, P15_H_PX - h1 - h2)
    g1 = rem_y // 3
    g2 = (rem_y - g1) // 2

    x1 = (P15_W_PX - w1) // 2
    x2 = (P15_W_PX - w2) // 2
    y1 = g1
    y2 = g1 + h1 + g2

    return SheetPlan(
        kind="15x21",
        width_px=P15_W_PX,
        height_px=P15_H_PX,
        placements=[
            Placement(item=a, x=x1, y=y1, w=w1, h=h1, rotated=r1),
            Placement(item=b, x=x2, y=y2, w=w2, h=h2, rotated=r2),
        ],
        note="2x10x15-flush",
    )


def _make_five_6x9_on_15x21(items: list[PhotoItem]) -> SheetPlan | None:
    """
    Ngoại lệ: 5 ảnh 6x9cm trên 1 tờ 15x21cm (6cm + 9cm = 15cm):
    - Cột trái: 2 tấm dọc (6x9cm), chia đều 3 khoảng trống dọc (~1.0cm).
    - Cột phải: 3 tấm ngang (9x6cm), chia đều 4 khoảng trống dọc (~0.75cm).
    Trả về None nếu ảnh thực tế hơi vượt 6.0x9.0cm khiến tổng ngang vượt quá 15.0cm (tránh thu nhỏ/cắt).
    """
    assert len(items) == 5
    left_items = items[:2]
    right_items = items[2:]

    left_oriented = [_orient_for_box(it, 1, P15_H_PX) for it in left_items]  # dọc ~709x1063
    right_oriented = [_orient_for_box(it, P15_W_PX, 1) for it in right_items]  # ngang ~1063x709

    left_col_w = max(w for w, _, _ in left_oriented)
    right_col_w = max(w for w, _, _ in right_oriented)
    left_total_h = sum(h for _, h, _ in left_oriented)
    right_total_h = sum(h for _, h, _ in right_oriented)

    # Dung sai tối đa 2px (~0.17mm) cho sai số làm tròn DPI
    if left_col_w + right_col_w > P15_W_PX + 2:
        return None
    if left_total_h > P15_H_PX or right_total_h > P15_H_PX:
        return None

    # Phân bổ ngang (nếu tổng nhỏ hơn 1772px thì chia đều 3 khoảng ngang; nếu vừa khít 1772px thì sát nhau)
    rem_x = max(0, P15_W_PX - left_col_w - right_col_w)
    gx1 = rem_x // 3
    gx2 = (rem_x - gx1) // 2
    left_x0 = gx1
    right_x0 = min(P15_W_PX - right_col_w, gx1 + left_col_w + gx2)

    placements: list[Placement] = []

    # Cột trái: 2 tấm dọc, chia đều 3 khe dọc
    rem_ly = max(0, P15_H_PX - left_total_h)
    ly_gap1 = rem_ly // 3
    ly_gap2 = (rem_ly - ly_gap1) // 2
    cur_y = ly_gap1
    for idx, (it, (w, h, rot)) in enumerate(zip(left_items, left_oriented)):
        if left_x0 + w > right_x0:
            w, h = _fit_proportional(w, h, max(1, right_x0 - left_x0), h)
        cx = left_x0 + (left_col_w - w) // 2
        placements.append(Placement(item=it, x=cx, y=cur_y, w=w, h=h, rotated=rot))
        cur_y += h + (ly_gap2 if idx == 0 else 0)

    # Cột phải: 3 tấm ngang, chia đều 4 khe dọc
    rem_ry = max(0, P15_H_PX - right_total_h)
    ry_gaps = [rem_ry // 4] * 4
    for i in range(rem_ry % 4):
        ry_gaps[i] += 1
    cur_y = ry_gaps[0]
    for idx, (it, (w, h, rot)) in enumerate(zip(right_items, right_oriented)):
        max_rw = P15_W_PX - right_x0
        if w > max_rw:
            w, h = _fit_proportional(w, h, max_rw, h)
        cx = right_x0 + max(0, (right_col_w - w) // 2)
        placements.append(Placement(item=it, x=cx, y=cur_y, w=w, h=h, rotated=rot))
        cur_y += h + ry_gaps[idx + 1]

    return SheetPlan(
        kind="15x21",
        width_px=P15_W_PX,
        height_px=P15_H_PX,
        placements=placements,
        note="5x6x9-flush",
    )


def _pack_with_maxrects(
    items: list[PhotoItem],
    kind: str,
    margin_px: int,
    gap_px: int,
    heuristic: str,
    sort_key: str,
    initial_sheets: list[tuple[SheetPlan, MaxRectsBin, int, int]] | None = None,
) -> list[SheetPlan]:
    """
    Xếp danh sách ảnh vào các tờ khổ `kind` bằng MaxRects.
    Mọi ảnh thông thường tuân thủ lề `margin_px` và khe hở `gap_px`.
    """
    spec = PAPER_BY_KEY[kind]
    sheet_w, sheet_h = spec.w_px, spec.h_px
    usable_w = max(1, sheet_w - 2 * margin_px)
    usable_h = max(1, sheet_h - 2 * margin_px)
    bin_w = usable_w + gap_px
    bin_h = usable_h + gap_px

    if sort_key == "area":
        ordered = sorted(items, key=lambda it: (it.area_px, max(it.w_px, it.h_px)), reverse=True)
    elif sort_key == "max_side":
        ordered = sorted(items, key=lambda it: (max(it.w_px, it.h_px), it.area_px), reverse=True)
    elif sort_key == "perimeter":
        ordered = sorted(items, key=lambda it: (it.w_px + it.h_px, it.area_px), reverse=True)
    elif sort_key == "min_side":
        ordered = sorted(items, key=lambda it: (min(it.w_px, it.h_px), it.area_px), reverse=True)
    elif sort_key == "group_size":
        ordered = sorted(
            items,
            key=lambda it: (
                -it.area_px,
                -max(it.w_px, it.h_px),
                -min(it.w_px, it.h_px),
                it.rel_path,
                it.index,
            ),
        )
    else:
        ordered = list(items)

    # Mỗi phần tử: (SheetPlan, MaxRectsBin, offset_x, offset_y)
    open_bins: list[tuple[SheetPlan, MaxRectsBin, int, int]] = []
    if initial_sheets:
        open_bins.extend(initial_sheets)
    full_sheets: list[SheetPlan] = []

    for it in ordered:
        short_px = min(it.w_px, it.h_px)
        long_px = max(it.w_px, it.h_px)

        # Kiểm tra xem ảnh có vừa vùng khả dụng có margin hay không
        fits_with_margin = short_px <= min(usable_w, usable_h) and long_px <= max(usable_w, usable_h)
        if not fits_with_margin:
            # Ảnh lớn hơn vùng có margin nhưng vẫn vừa khổ giấy -> đặt sát mép 1 tờ riêng
            full_sheets.append(_make_full_sheet(it, kind))
            continue

        req_w = it.w_px + gap_px
        req_h = it.h_px + gap_px

        best_bin_idx = -1
        best_pos: tuple[int, int, int, int, bool, tuple[int, int]] | None = None

        for b_idx, (_, mr_bin, _, _) in enumerate(open_bins):
            pos = mr_bin.find_position(req_w, req_h, heuristic=heuristic)
            if pos is not None:
                if best_pos is None or pos[5] < best_pos[5]:
                    best_pos = pos
                    best_bin_idx = b_idx

        if best_pos is None:
            new_sheet = SheetPlan(kind=kind, width_px=sheet_w, height_px=sheet_h)
            new_bin = MaxRectsBin(bin_w, bin_h)
            pos = new_bin.find_position(req_w, req_h, heuristic=heuristic)
            if pos is None:
                full_sheets.append(_make_full_sheet(it, kind))
                continue
            open_bins.append((new_sheet, new_bin, margin_px, margin_px))
            best_bin_idx = len(open_bins) - 1
            best_pos = pos

        sheet, mr_bin, off_x, off_y = open_bins[best_bin_idx]
        fx, fy, pw_gap, ph_gap, rot, _ = best_pos
        mr_bin.place_rect(fx, fy, pw_gap, ph_gap)
        actual_w = pw_gap - gap_px
        actual_h = ph_gap - gap_px
        sheet.placements.append(
            Placement(
                item=it,
                x=off_x + fx,
                y=off_y + fy,
                w=actual_w,
                h=actual_h,
                rotated=rot,
            )
        )

    return full_sheets + [s for s, _, _, _ in open_bins if s.placements]


def pack_single_size(
    items: list[PhotoItem],
    kind: str,
    margin_px: int,
    gap_px: int,
) -> list[SheetPlan]:
    """
    Xếp toàn bộ `items` vào 1 khổ giấy duy nhất (`9x12.7`, `10x15`, `12.7x18`, hoặc `15x21`),
    tự động áp dụng các ngoại lệ sát mép phù hợp và chạy nhiều heuristic MaxRects để chọn phương án ít tờ nhất.
    """
    if not items:
        return []

    fixed_sheets: list[SheetPlan] = []
    remaining: list[PhotoItem] = []
    initial_open: list[tuple[SheetPlan, MaxRectsBin, int, int]] = []

    if kind == "9x12.7":
        # Ngoại lệ: gom từng cặp 6x9 vào 9x12.7 (sát mép trái/phải, 3 khe dọc đều)
        six_nine = [it for it in items if it.is_6x9]
        others = [it for it in items if not it.is_6x9]
        pair_count = len(six_nine) // 2
        for i in range(pair_count):
            fixed_sheets.append(_make_pair_6x9_on_9x127(six_nine[2 * i], six_nine[2 * i + 1]))
        if len(six_nine) % 2 == 1:
            odd_6x9 = six_nine[-1]
            w1, h1, r1 = _orient_for_box(odd_6x9, P9_W_PX, 1)
            w1, h1 = _fit_proportional(w1, h1, P9_W_PX, P9_H_PX)
            x1 = (P9_W_PX - w1) // 2
            y1 = margin_px if (h1 + 2 * margin_px <= P9_H_PX) else 0
            s = SheetPlan(
                kind="9x12.7",
                width_px=P9_W_PX,
                height_px=P9_H_PX,
                placements=[Placement(item=odd_6x9, x=x1, y=y1, w=w1, h=h1, rotated=r1)],
                note="1x6x9+mix",
            )
            rem_y_start = y1 + h1 + gap_px
            rem_h = P9_H_PX - rem_y_start - margin_px
            rem_w = P9_W_PX - 2 * margin_px
            if rem_h > 20 and rem_w > 20 and others:
                initial_open.append(
                    (s, MaxRectsBin(rem_w + gap_px, rem_h + gap_px), margin_px, rem_y_start)
                )
            else:
                fixed_sheets.append(s)
        remaining = others

    elif kind in ("10x15", "11x15"):
        # Trên 10x15cm & 11x15cm: 2 ảnh 6x9 đã vừa thoải mái với lề/khe 0.2cm (12.6<=15, 9.4<=10);
        # ảnh đơn vừa khít khổ giấy sẽ tự đi qua full-sheet flush trong _pack_with_maxrects.
        remaining = list(items)

    elif kind == "12.7x18":
        # Ngoại lệ: gom từng cặp 9x12.7 sát lề và sát nhau; gom bộ 4 ảnh 6x9
        nines = [it for it in items if it.is_9x127]
        six_nine = [it for it in items if it.is_6x9]
        others = [it for it in items if not it.is_9x127 and not it.is_6x9]

        pair_9 = len(nines) // 2
        for i in range(pair_9):
            fixed_sheets.append(_make_pair_9x127_on_127x18(nines[2 * i], nines[2 * i + 1]))

        if len(nines) % 2 == 1:
            odd_9 = nines[-1]
            w1, h1, r1 = _orient_for_box(odd_9, P13_W_PX, 1)
            w1, h1 = _fit_proportional(w1, h1, P13_W_PX, P13_H_PX // 2)
            x1 = (P13_W_PX - w1) // 2
            s = SheetPlan(
                kind="12.7x18",
                width_px=P13_W_PX,
                height_px=P13_H_PX,
                placements=[Placement(item=odd_9, x=x1, y=0, w=w1, h=h1, rotated=r1)],
                note="1x9x12.7+mix",
            )
            if len(six_nine) >= 2:
                a6, b6 = six_nine[0], six_nine[1]
                six_nine = six_nine[2:]
                wa, ha, ra = _orient_for_box(a6, 1, P13_H_PX // 2)
                wb, hb, rb = _orient_for_box(b6, 1, P13_H_PX // 2)
                wa, ha = _fit_proportional(wa, ha, P13_W_PX // 2, P13_H_PX - h1)
                wb, hb = _fit_proportional(wb, hb, P13_W_PX // 2, P13_H_PX - h1)
                rem_x = max(0, P13_W_PX - wa - wb)
                gx1 = rem_x // 3
                gx2 = (rem_x - gx1) // 2
                s.placements.append(Placement(item=a6, x=gx1, y=h1, w=wa, h=ha, rotated=ra))
                s.placements.append(
                    Placement(item=b6, x=gx1 + wa + gx2, y=h1, w=wb, h=hb, rotated=rb)
                )
                s.note = "1x9x12.7+2x6x9-flush"
                fixed_sheets.append(s)
            else:
                rem_y_start = h1 + gap_px
                rem_h = P13_H_PX - rem_y_start - margin_px
                rem_w = P13_W_PX - 2 * margin_px
                if rem_h > 20 and rem_w > 20 and (six_nine or others):
                    initial_open.append(
                        (s, MaxRectsBin(rem_w + gap_px, rem_h + gap_px), margin_px, rem_y_start)
                    )
                else:
                    fixed_sheets.append(s)

        quad_count = len(six_nine) // 4
        for i in range(quad_count):
            fixed_sheets.append(_make_quad_6x9_on_127x18(six_nine[4 * i : 4 * i + 4]))
        leftover_6x9 = six_nine[4 * quad_count :]

        if len(leftover_6x9) >= 2:
            a6, b6 = leftover_6x9[0], leftover_6x9[1]
            leftover_6x9 = leftover_6x9[2:]
            wa, ha, ra = _orient_for_box(a6, 1, P13_H_PX // 2)
            wb, hb, rb = _orient_for_box(b6, 1, P13_H_PX // 2)
            wa, ha = _fit_proportional(wa, ha, P13_W_PX // 2, P13_H_PX // 2)
            wb, hb = _fit_proportional(wb, hb, P13_W_PX // 2, P13_H_PX // 2)
            rem_x = max(0, P13_W_PX - wa - wb)
            gx1 = rem_x // 3
            gx2 = (rem_x - gx1) // 2
            top_h = max(ha, hb)
            s = SheetPlan(
                kind="12.7x18",
                width_px=P13_W_PX,
                height_px=P13_H_PX,
                placements=[
                    Placement(item=a6, x=gx1, y=0, w=wa, h=ha, rotated=ra),
                    Placement(item=b6, x=gx1 + wa + gx2, y=0, w=wb, h=hb, rotated=rb),
                ],
                note="2x6x9+mix",
            )
            rem_y_start = top_h + gap_px
            rem_h = P13_H_PX - rem_y_start - margin_px
            rem_w = P13_W_PX - 2 * margin_px
            if rem_h > 20 and rem_w > 20 and (leftover_6x9 or others):
                initial_open.append(
                    (s, MaxRectsBin(rem_w + gap_px, rem_h + gap_px), margin_px, rem_y_start)
                )
            else:
                fixed_sheets.append(s)

        remaining = leftover_6x9 + others

    elif kind == "15x21":
        # Ngoại lệ 1: 2 ảnh 10x15cm trên 1 tờ 15x21cm (xoay ngang sát mép trái/phải, chia đều 3 khe dọc)
        tens = [it for it in items if it.is_10x15]
        six_nine = [it for it in items if it.is_6x9]
        others = [it for it in items if not it.is_10x15 and not it.is_6x9]

        pair_10 = len(tens) // 2
        for i in range(pair_10):
            fixed_sheets.append(_make_pair_10x15_on_15x21(tens[2 * i], tens[2 * i + 1]))

        if len(tens) % 2 == 1:
            odd_10 = tens[-1]
            w1, h1, r1 = _orient_for_box(odd_10, P15_W_PX, 1)  # ngang ~1772x1181
            w1, h1 = _fit_proportional(w1, h1, P15_W_PX, P15_H_PX // 2)
            x1 = (P15_W_PX - w1) // 2
            s = SheetPlan(
                kind="15x21",
                width_px=P15_W_PX,
                height_px=P15_H_PX,
                placements=[Placement(item=odd_10, x=x1, y=0, w=w1, h=h1, rotated=r1)],
                note="1x10x15+mix",
            )
            rem_y_start = h1 + gap_px
            rem_h = P15_H_PX - rem_y_start - margin_px
            rem_w = P15_W_PX - 2 * margin_px
            if rem_h > 20 and rem_w > 20 and (six_nine or others):
                initial_open.append(
                    (s, MaxRectsBin(rem_w + gap_px, rem_h + gap_px), margin_px, rem_y_start)
                )
            else:
                fixed_sheets.append(s)

        # Ngoại lệ 2: gom từng bộ 5 ảnh 6x9cm trên 1 tờ 15x21cm (2 dọc + 3 ngang, 6+9=15cm)
        leftover_6x9: list[PhotoItem] = []
        idx = 0
        while idx + 5 <= len(six_nine):
            sheet_5 = _make_five_6x9_on_15x21(six_nine[idx : idx + 5])
            if sheet_5 is not None:
                fixed_sheets.append(sheet_5)
                idx += 5
            else:
                leftover_6x9.append(six_nine[idx])
                idx += 1
        leftover_6x9.extend(six_nine[idx:])

        remaining = leftover_6x9 + others

    else:
        raise ValueError(f"Khổ giấy không hỗ trợ: {kind}")

    if not remaining:
        return fixed_sheets + [s for s, _, _, _ in initial_open]

    best_packed: list[SheetPlan] | None = None
    best_score: tuple[int, float] | None = None

    heuristics = ("bssf", "baf", "blsf", "bl")
    sort_keys = ("area", "max_side", "perimeter", "min_side")

    for h_name in heuristics:
        for s_key in sort_keys:
            cloned_open: list[tuple[SheetPlan, MaxRectsBin, int, int]] = []
            for s0, b0, ox, oy in initial_open:
                s_copy = SheetPlan(
                    kind=s0.kind,
                    width_px=s0.width_px,
                    height_px=s0.height_px,
                    placements=list(s0.placements),
                    note=s0.note,
                )
                b_copy = MaxRectsBin(b0.width, b0.height)
                b_copy.free_rects = list(b0.free_rects)
                b_copy.used_rects = list(b0.used_rects)
                cloned_open.append((s_copy, b_copy, ox, oy))

            packed = _pack_with_maxrects(
                remaining,
                kind=kind,
                margin_px=margin_px,
                gap_px=gap_px,
                heuristic=h_name,
                sort_key=s_key,
                initial_sheets=cloned_open,
            )
            min_fill = min((s.fill_ratio for s in packed), default=0.0)
            score = (len(packed), min_fill)
            if best_score is None or score < best_score:
                best_score = score
                best_packed = packed

    if not initial_open and best_packed and len(best_packed) > 1:
        spec = PAPER_BY_KEY[kind]
        usable_area = max(0, spec.w_px - 2 * margin_px) * max(0, spec.h_px - 2 * margin_px)
        if sum(it.area_px for it in remaining) <= usable_area:
            block_one = _layout_single_sheet_block_grid(
                remaining, kind, px_to_cm(margin_px), px_to_cm(gap_px)
            )
            if block_one is not None:
                best_packed = [block_one[0]]

    return fixed_sheets + (best_packed or [])


# ---------------------------------------------------------------------------
# Tính 5 phương án: Toàn từng khổ (4 khổ) + Kết hợp tối ưu tự do cả 4 khổ
# ---------------------------------------------------------------------------


def _sheets_cost(sheets: list[SheetPlan], prices: dict[str, int]) -> int:
    return sum(prices[s.kind] for s in sheets)


def _sheets_fill(sheets: list[SheetPlan]) -> float:
    if not sheets:
        return 0.0
    used = sum(s.used_area_px for s in sheets)
    total = sum(s.width_px * s.height_px for s in sheets)
    return (used / total) if total > 0 else 0.0


def _group_sheets_by_size(sheets: list[SheetPlan]) -> dict[str, list[SheetPlan]]:
    grouped: dict[str, list[SheetPlan]] = {k: [] for k in PAPER_KEYS}
    for s in sheets:
        grouped[s.kind].append(s)
    return grouped


def _cheapest_single_sheet_for(
    items: list[PhotoItem],
    prices: dict[str, int],
    margin_px: int,
    gap_px: int,
    max_cost: int | None = None,
) -> SheetPlan | None:
    """Tìm 1 tờ đơn rẻ nhất (trong 4 khổ) có thể chứa hết `items`."""
    ordered_keys = sorted(PAPER_KEYS, key=lambda k: (prices[k], PAPER_BY_KEY[k].area_px))
    for k in ordered_keys:
        if max_cost is not None and prices[k] >= max_cost:
            continue
        if not all(it.fits_paper(k) for it in items):
            continue
        packed = pack_single_size(items, k, margin_px, gap_px)
        if len(packed) == 1:
            return packed[0]
    return None


def _downgrade_each_sheet(
    sheets: list[SheetPlan],
    prices: dict[str, int],
    margin_px: int,
    gap_px: int,
) -> list[SheetPlan]:
    """Hạ cấp từng tờ riêng lẻ sang khổ rẻ hơn nếu toàn bộ ảnh trên tờ đó vẫn vừa 1 tờ khổ rẻ hơn."""
    result: list[SheetPlan] = []
    for s in sheets:
        s_items = [p.item for p in s.placements]
        cheaper = _cheapest_single_sheet_for(
            s_items, prices, margin_px, gap_px, max_cost=prices[s.kind]
        )
        result.append(cheaper if cheaper is not None else s)
    return result


def _improve_plan(
    sheets: list[SheetPlan],
    prices: dict[str, int],
    margin_px: int,
    gap_px: int,
) -> list[SheetPlan]:
    """
    Tối ưu cục bộ trên danh sách tờ in (lặp đến khi không còn giảm được tổng tiền):
    1. Hạ cấp từng tờ sang khổ rẻ hơn nếu vừa.
    2. Thử gộp cặp 2 tờ ít đầy thành 1 tờ duy nhất (rẻ hơn tổng 2 tờ cũ) hoặc xếp lại cặp đó.
    3. Thử xếp lại 2-3 tờ ít đầy nhất sang các khổ giấy khác (kèm hạ cấp tờ dư).
    """
    current = _downgrade_each_sheet(sheets, prices, margin_px, gap_px)
    if len(current) <= 1:
        return current

    for _ in range(12):
        improved = False

        # Bước 1: Thử gộp cặp 2 tờ (ưu tiên các tờ có độ lấp đầy thấp trước)
        indices = sorted(range(len(current)), key=lambda i: current[i].fill_ratio)
        check_indices = indices[: min(8, len(indices))]

        best_pair_move: tuple[int, int, list[SheetPlan], int] | None = None
        for a_pos in range(len(check_indices)):
            i = check_indices[a_pos]
            for b_pos in range(a_pos + 1, len(check_indices)):
                j = check_indices[b_pos]
                old_cost = prices[current[i].kind] + prices[current[j].kind]
                pair_items = [p.item for p in current[i].placements] + [
                    p.item for p in current[j].placements
                ]

                # 1a. Thử gộp gọn 2 tờ thành đúng 1 tờ
                merged_one = _cheapest_single_sheet_for(
                    pair_items, prices, margin_px, gap_px, max_cost=old_cost
                )
                if merged_one is not None:
                    new_cost = prices[merged_one.kind]
                    if best_pair_move is None or (new_cost - old_cost) < best_pair_move[3]:
                        best_pair_move = (i, j, [merged_one], new_cost - old_cost)
                    continue

                # 1b. Thử xếp lại 2 tờ đó bằng 1 khổ khác (kèm hạ cấp từng tờ)
                for k in PAPER_KEYS:
                    if not all(it.fits_paper(k) for it in pair_items):
                        continue
                    repacked = pack_single_size(pair_items, k, margin_px, gap_px)
                    repacked = _downgrade_each_sheet(repacked, prices, margin_px, gap_px)
                    new_cost = _sheets_cost(repacked, prices)
                    if new_cost < old_cost:
                        if best_pair_move is None or (new_cost - old_cost) < best_pair_move[3]:
                            best_pair_move = (i, j, repacked, new_cost - old_cost)

        if best_pair_move is not None:
            i, j, replacement, _ = best_pair_move
            hi, lo = max(i, j), min(i, j)
            current = [s for idx, s in enumerate(current) if idx not in (lo, hi)] + replacement
            current = _downgrade_each_sheet(current, prices, margin_px, gap_px)
            improved = True
            continue

        # Bước 2: Thử xếp lại 3 tờ ít đầy nhất
        if len(current) >= 3:
            tail_idxs = indices[:3]
            tail_set = set(tail_idxs)
            old_tail_cost = sum(prices[current[idx].kind] for idx in tail_idxs)
            tail_items = [p.item for idx in tail_idxs for p in current[idx].placements]
            best_tail: list[SheetPlan] | None = None
            best_tail_cost = old_tail_cost
            for k in PAPER_KEYS:
                if not all(it.fits_paper(k) for it in tail_items):
                    continue
                repacked = pack_single_size(tail_items, k, margin_px, gap_px)
                repacked = _downgrade_each_sheet(repacked, prices, margin_px, gap_px)
                c = _sheets_cost(repacked, prices)
                if c < best_tail_cost:
                    best_tail_cost = c
                    best_tail = repacked
            if best_tail is not None:
                current = [s for idx, s in enumerate(current) if idx not in tail_set] + best_tail
                current = _downgrade_each_sheet(current, prices, margin_px, gap_px)
                improved = True

        if not improved:
            break

    return current


def _pack_n_primary_then_rest(
    items: list[PhotoItem],
    primary_key: str,
    n_primary: int,
    prices: dict[str, int],
    margin_px: int,
    gap_px: int,
) -> list[SheetPlan] | None:
    """
    Ép chặt tối đa `n_primary` tờ khổ `primary_key` (ưu tiên ảnh lớn nhất),
    phần dư còn lại xếp vào khổ rẻ nhất khả dụng (kèm hạ cấp).
    """
    # Các ảnh vượt khổ primary_key thì không áp dụng được chiến lược này (nếu primary != 15x21)
    if not all(it.fits_paper(primary_key) for it in items):
        return None

    smaller_keys = [
        k for k in PAPER_KEYS if PAPER_BY_KEY[k].area_px < PAPER_BY_KEY[primary_key].area_px
    ]
    if not smaller_keys:
        return None
    largest_smaller = smaller_keys[-1]

    must_primary = [it for it in items if not it.fits_paper(largest_smaller)]
    flexible = [it for it in items if it.fits_paper(largest_smaller)]

    ordered_flex = sorted(
        flexible, key=lambda it: (it.area_px, max(it.w_px, it.h_px)), reverse=True
    )

    primary_only = pack_single_size(must_primary, primary_key, margin_px, gap_px)
    if len(primary_only) > n_primary:
        return None

    if n_primary == 0:
        if must_primary:
            return None
        return _downgrade_each_sheet(
            pack_single_size(items, largest_smaller, margin_px, gap_px),
            prices,
            margin_px,
            gap_px,
        )

    if not ordered_flex:
        return primary_only

    all_test = pack_single_size(must_primary + ordered_flex, primary_key, margin_px, gap_px)
    if len(all_test) <= n_primary:
        return all_test

    lo, hi = 0, len(ordered_flex)
    best_prefix = 0
    best_sheets = primary_only
    while lo <= hi:
        mid = (lo + hi) // 2
        cand = pack_single_size(must_primary + ordered_flex[:mid], primary_key, margin_px, gap_px)
        if len(cand) <= n_primary:
            best_prefix = mid
            best_sheets = cand
            lo = mid + 1
        else:
            hi = mid - 1

    chosen_flex = ordered_flex[:best_prefix]
    leftover_flex = ordered_flex[best_prefix:]

    still_left: list[PhotoItem] = []
    if leftover_flex:
        primary_area = PAPER_BY_KEY[primary_key].area_px
        failed_dims: set[tuple[int, int]] = set()
        for it in leftover_flex:
            dim_key = (min(it.w_px, it.h_px), max(it.w_px, it.h_px))
            is_special = it.is_6x9 or it.is_9x127 or it.is_10x15
            can_skip = (not is_special) and (dim_key in failed_dims)
            if (not can_skip) and it.area_px < primary_area * 0.25:
                cand = pack_single_size(
                    must_primary + chosen_flex + [it], primary_key, margin_px, gap_px
                )
                if len(cand) <= n_primary:
                    chosen_flex.append(it)
                    best_sheets = cand
                    continue
                if not is_special:
                    failed_dims.add(dim_key)
            still_left.append(it)

    # Xếp phần dư bằng khổ nhỏ hơn rẻ nhất
    best_rem: list[SheetPlan] | None = None
    best_rem_cost: int | None = None
    for k in smaller_keys:
        if all(it.fits_paper(k) for it in still_left):
            rem_sheets = _downgrade_each_sheet(
                pack_single_size(still_left, k, margin_px, gap_px),
                prices,
                margin_px,
                gap_px,
            )
            c = _sheets_cost(rem_sheets, prices)
            if best_rem_cost is None or c < best_rem_cost:
                best_rem_cost = c
                best_rem = rem_sheets

    if best_rem is None:
        return None
    return best_sheets + best_rem


def _dim_key_px(item: PhotoItem) -> tuple[int, int]:
    return (min(item.w_px, item.h_px), max(item.w_px, item.h_px))


def _validate_sheet_placements(
    sheet: SheetPlan,
    expected_count: int,
    margin_px: int,
    gap_px: int,
) -> bool:
    """Kiểm tra an toàn: đủ số tấm, nằm gọn trong lề, không chồng lấn và đủ khe cắt."""
    if len(sheet.placements) != expected_count:
        return False
    min_x = margin_px
    min_y = margin_px
    max_x = sheet.width_px - margin_px
    max_y = sheet.height_px - margin_px
    for p in sheet.placements:
        if p.w <= 0 or p.h <= 0:
            return False
        if p.x < min_x or p.y < min_y or p.x + p.w > max_x or p.y + p.h > max_y:
            return False
    n = len(sheet.placements)
    for i in range(n):
        a = sheet.placements[i]
        ax2 = a.x + a.w
        ay2 = a.y + a.h
        for j in range(i + 1, n):
            b = sheet.placements[j]
            bx2 = b.x + b.w
            by2 = b.y + b.h
            sep_x = (b.x - ax2) if b.x >= ax2 else ((a.x - bx2) if a.x >= bx2 else -1)
            sep_y = (b.y - ay2) if b.y >= ay2 else ((a.y - by2) if a.y >= by2 else -1)
            if sep_x < gap_px and sep_y < gap_px:
                return False
    return True


def _count_unique_coords(coords: list[int], tol: int = 2) -> int:
    if not coords:
        return 0
    s = sorted(coords)
    count = 1
    last = s[0]
    for v in s[1:]:
        if v - last > tol:
            count += 1
            last = v
    return count


def _layout_quality_score(
    sheet: SheetPlan,
    gap_px: int,
    *,
    block_tier: int = 2,
) -> tuple[int, int, int, int, int, int]:
    """
    Chấm điểm độ gọn gàng của bố cục trên 1 tờ (nhỏ hơn = tốt hơn):
    1. block_tier: 0 = block lưới nguyên cho mỗi cỡ, 1 = block lưới có tách sub-block, 2 = MaxRects tự do
    2. extra_components: số mảnh rời rạc thừa trong từng nhóm cùng kích thước (0 = mỗi cỡ tụ thành 1 khối liền)
    3. orientation_splits: số lần các ảnh cùng kích thước bị xoay khác hướng nhau (0 = xoay đồng nhất)
    4. alignment_lines: tổng số đường biên X/Y phân biệt (ít = thẳng hàng, dễ xén 1 đường dao)
    5. bbox_waste: diện tích trống vụn nằm bên trong bounding-box bao quanh khối ảnh
    6. bbox_height: tổng chiều cao khối ảnh từ trên xuống (ưu tiên dồn gọn lên trên)
    """
    pls = sheet.placements
    if not pls:
        return (block_tier, 0, 0, 0, 0, 0)

    by_dim: dict[tuple[int, int], list[Placement]] = {}
    for p in pls:
        by_dim.setdefault(_dim_key_px(p.item), []).append(p)

    extra_components = 0
    orientation_splits = 0
    tol_align = 3
    tol_gap = 3

    for group in by_dim.values():
        orientations = {(p.w, p.h) for p in group}
        orientation_splits += max(0, len(orientations) - 1)

        m = len(group)
        if m <= 1:
            continue
        parent = list(range(m))

        def find(u: int) -> int:
            while parent[u] != u:
                parent[u] = parent[parent[u]]
                u = parent[u]
            return u

        def union(u: int, v: int) -> None:
            ru, rv = find(u), find(v)
            if ru != rv:
                parent[ru] = rv

        for i in range(m):
            a = group[i]
            for j in range(i + 1, m):
                b = group[j]
                same_row = abs(a.y - b.y) <= tol_align and (
                    abs((a.x + a.w + gap_px) - b.x) <= tol_gap
                    or abs((b.x + b.w + gap_px) - a.x) <= tol_gap
                )
                same_col = abs(a.x - b.x) <= tol_align and (
                    abs((a.y + a.h + gap_px) - b.y) <= tol_gap
                    or abs((b.y + b.h + gap_px) - a.y) <= tol_gap
                )
                if same_row or same_col:
                    union(i, j)

        comps = len({find(i) for i in range(m)})
        extra_components += max(0, comps - 1)

    xs = [p.x for p in pls] + [p.x + p.w for p in pls]
    ys = [p.y for p in pls] + [p.y + p.h for p in pls]
    alignment_lines = _count_unique_coords(xs) + _count_unique_coords(ys)

    min_x = min(p.x for p in pls)
    min_y = min(p.y for p in pls)
    max_x = max(p.x + p.w for p in pls)
    max_y = max(p.y + p.h for p in pls)
    bbox_area = (max_x - min_x) * (max_y - min_y)
    bbox_waste = max(0, bbox_area - sheet.used_area_px)
    bbox_height = max_y - min_y

    return (
        block_tier,
        extra_components,
        orientation_splits,
        alignment_lines,
        bbox_waste,
        bbox_height,
    )


def _generate_group_block_candidates(
    count: int,
    short_px: int,
    long_px: int,
    usable_w: int,
    usable_h: int,
    gap_px: int,
    *,
    allow_split: bool = True,
) -> list[tuple[int, list[tuple[int, int, int, int, int]]]]:
    """
    Sinh các ứng viên block lưới thẳng cho một nhóm `count` ảnh cùng cỡ (short_px, long_px).
    Trả về danh sách `(tier, subblocks)`, trong đó:
      - tier = 0 nếu là 1 block nguyên, 1 nếu tách thành 2 sub-block đặc.
      - mỗi subblock = (n_items, cols, rows, cell_w, cell_h).
    """
    orientations = [(short_px, long_px)]
    if short_px != long_px:
        orientations.append((long_px, short_px))

    single_cands: list[tuple[int, int, int, int, int, int, int]] = []
    # Tuple: (waste_cells, bw*bh, bh, -bw, cols, rows, cw, ch)
    seen_single: set[tuple[int, int, int, int]] = set()

    for cw, ch in orientations:
        if cw > usable_w or ch > usable_h:
            continue
        max_cols = min(count, (usable_w + gap_px) // (cw + gap_px))
        if max_cols <= 0:
            continue
        for cols in range(1, max_cols + 1):
            rows = math.ceil(count / cols)
            bw = cols * cw + (cols - 1) * gap_px
            bh = rows * ch + (rows - 1) * gap_px
            if bw <= usable_w and bh <= usable_h:
                key = (cols, rows, cw, ch)
                if key in seen_single:
                    continue
                seen_single.add(key)
                waste = rows * cols - count
                single_cands.append((waste, bw * bh, bh, -bw, cols, rows, cw, ch))

    # Chọn lọc top ứng viên đại diện cho 1 block nguyên (ưu tiên không khuyết ô, rộng toàn băng, thấp nhất)
    chosen_single: list[tuple[int, int, int, int, int, int, int]] = []
    seen_chosen: set[tuple[int, int, int, int]] = set()

    def add_single(cand: tuple[int, int, int, int, int, int, int]) -> None:
        key = (cand[4], cand[5], cand[6], cand[7])
        if key not in seen_chosen:
            seen_chosen.add(key)
            chosen_single.append(cand)

    # 1. Tất cả hình dạng đặc 100% (waste == 0) — ưu tiên ít chiều cao, rộng băng
    full_rects = [c for c in single_cands if c[0] == 0]
    full_rects.sort(key=lambda c: (c[2], c[3], c[1]))
    for c in full_rects[:6]:
        add_single(c)

    # 2. Luôn thêm ứng viên rộng nhất và thấp nhất của từng hướng (kể cả khi count lẻ)
    for cw, ch in orientations:
        orient_cands = [c for c in single_cands if c[6] == cw and c[7] == ch]
        if orient_cands:
            add_single(min(orient_cands, key=lambda c: (c[0], c[2], c[3])))
            add_single(min(orient_cands, key=lambda c: (c[3], c[2])))
            add_single(min(orient_cands, key=lambda c: (c[1], c[0], c[2])))

    chosen_single.sort(key=lambda c: (c[0], c[1], c[2], c[3]))
    result: list[tuple[int, list[tuple[int, int, int, int, int]]]] = [
        (0, [(count, c[4], c[5], c[6], c[7])]) for c in chosen_single[:7]
    ]

    # 3. Tách thành 2 sub-block chữ nhật đặc (chỉ khi count lẻ tạo hàng khuyết)
    if allow_split and count >= 3:
        seen_split: set[tuple[int, int, int, int, int]] = set()
        for cw, ch in orientations:
            if cw > usable_w or ch > usable_h:
                continue
            max_cols = min(count - 1, (usable_w + gap_px) // (cw + gap_px))
            if max_cols < 2:
                continue
            full_rows = count // max_cols
            rem = count % max_cols
            if full_rows >= 1 and rem > 0:
                bh_main = full_rows * ch + (full_rows - 1) * gap_px
                if bh_main <= usable_h:
                    skey = (max_cols, full_rows, rem, cw, ch)
                    if skey not in seen_split:
                        seen_split.add(skey)
                        result.append(
                            (
                                1,
                                [
                                    (full_rows * max_cols, max_cols, full_rows, cw, ch),
                                    (rem, rem, 1, cw, ch),
                                ],
                            )
                        )

    return result


def _place_subblocks_on_sheet(
    kind: str,
    sheet_w: int,
    sheet_h: int,
    margin_px: int,
    gap_px: int,
    margin_cm: float,
    gap_cm: float,
    block_entries: list[tuple[list[PhotoItem], int, int, int, int]],
    order_mode: str,
) -> SheetPlan | None:
    """
    Đặt danh sách sub-block (items_slice, cols, rows, cell_w, cell_h) vào 1 tờ
    bằng MaxRectsBin(..., heuristic='bl', allow_rotate=False) để dồn gọn góc trên-trái.
    """
    usable_w = sheet_w - 2 * margin_px
    usable_h = sheet_h - 2 * margin_px
    if usable_w <= 0 or usable_h <= 0:
        return None

    indexed_blocks: list[tuple[int, int, int, list[PhotoItem], int, int, int, int]] = []
    total_block_area = 0
    for idx, (its, cols, rows, cw, ch) in enumerate(block_entries):
        bw = cols * cw + (cols - 1) * gap_px
        bh = rows * ch + (rows - 1) * gap_px
        if bw > usable_w or bh > usable_h:
            return None
        total_block_area += bw * bh
        indexed_blocks.append((idx, bw, bh, its, cols, rows, cw, ch))

    if total_block_area > usable_w * usable_h:
        return None

    if order_mode == "wide":
        ordered = sorted(indexed_blocks, key=lambda x: (-x[1], -x[2], x[0]))
    else:
        ordered = sorted(indexed_blocks, key=lambda x: (-(x[1] * x[2]), -x[1], x[0]))

    mr_bin = MaxRectsBin(usable_w + gap_px, usable_h + gap_px)
    placements: list[Placement] = []

    for _, bw, bh, its, cols, rows, cw, ch in ordered:
        pos = mr_bin.find_position(bw + gap_px, bh + gap_px, heuristic="bl", allow_rotate=False)
        if pos is None:
            return None
        bx, by, pw_gap, ph_gap, _, _ = pos
        mr_bin.place_rect(bx, by, pw_gap, ph_gap)

        for item_i, it in enumerate(its):
            r = item_i // cols
            c = item_i % cols
            px = margin_px + bx + c * (cw + gap_px)
            py = margin_px + by + r * (ch + gap_px)
            rot = not (it.w_px == cw and it.h_px == ch)
            placements.append(Placement(item=it, x=px, y=py, w=cw, h=ch, rotated=rot))

    return SheetPlan(
        kind=kind,
        width_px=sheet_w,
        height_px=sheet_h,
        placements=placements,
        note="block-grid",
        margin_cm=margin_cm,
        gap_cm=gap_cm,
    )


def _layout_single_sheet_block_grid(
    items: list[PhotoItem],
    kind: str,
    margin_cm: float,
    gap_cm: float,
) -> tuple[SheetPlan, tuple[int, int, int, int, int, int]] | None:
    """
    Thử xếp toàn bộ `items` vào đúng 1 tờ `kind` bằng cách gom nhóm các ảnh cùng kích thước
    (cùng file gốc đứng liền nhau) thành các block lưới thẳng hàng/thẳng cột, dồn gọn góc trên-trái.
    """
    if not items:
        return None
    spec = PAPER_BY_KEY[kind]
    sheet_w, sheet_h = spec.w_px, spec.h_px
    margin_px = max(0, cm_to_px(margin_cm))
    gap_px = max(0, cm_to_px(gap_cm))
    usable_w = sheet_w - 2 * margin_px
    usable_h = sheet_h - 2 * margin_px
    if usable_w <= 0 or usable_h <= 0:
        return None

    # Gom nhóm theo kích thước pixel chuẩn hóa, trong mỗi nhóm xếp các tấm cùng file gốc liền nhau
    grouped: dict[tuple[int, int], list[PhotoItem]] = {}
    for it in items:
        grouped.setdefault(_dim_key_px(it), []).append(it)

    groups_sorted: list[tuple[tuple[int, int], list[PhotoItem]]] = []
    for dk, grp in grouped.items():
        grp_ordered = sorted(grp, key=lambda it: (it.rel_path, it.index))
        groups_sorted.append((dk, grp_ordered))
    groups_sorted.sort(key=lambda pair: (-(pair[0][0] * pair[0][1]), -pair[0][1], -pair[0][0]))

    allow_split = len(groups_sorted) <= 4
    cand_lists: list[list[tuple[int, list[tuple[int, int, int, int, int]]]]] = []
    for (s_px, l_px), grp in groups_sorted:
        cands = _generate_group_block_candidates(
            len(grp), s_px, l_px, usable_w, usable_h, gap_px, allow_split=allow_split
        )
        if not cands:
            return None
        cand_lists.append(cands)

    best_sheet: SheetPlan | None = None
    best_score: tuple[int, int, int, int, int, int] | None = None

    if len(groups_sorted) <= 5:
        # Cắt số ứng viên mỗi nhóm để tổng tích Đề-các luôn nhanh (< vài trăm tổ hợp)
        cap = 7 if len(groups_sorted) <= 3 else (4 if len(groups_sorted) == 4 else 3)
        trimmed = [cl[:cap] for cl in cand_lists]
        checked = 0
        for combo in itertools.product(*trimmed):
            checked += 1
            if checked > 650:
                break
            tier = max(t for t, _ in combo)
            if best_score is not None and tier > best_score[0]:
                continue
            block_entries: list[tuple[list[PhotoItem], int, int, int, int]] = []
            for (_, grp), (_, subblocks) in zip(groups_sorted, combo):
                offset = 0
                for n_sub, cols, rows, cw, ch in subblocks:
                    block_entries.append((grp[offset : offset + n_sub], cols, rows, cw, ch))
                    offset += n_sub

            for order_mode in ("wide", "area"):
                sheet = _place_subblocks_on_sheet(
                    kind,
                    sheet_w,
                    sheet_h,
                    margin_px,
                    gap_px,
                    margin_cm,
                    gap_cm,
                    block_entries,
                    order_mode,
                )
                if sheet is None:
                    continue
                if not _validate_sheet_placements(sheet, len(items), margin_px, gap_px):
                    continue
                sc = _layout_quality_score(sheet, gap_px, block_tier=tier)
                if best_score is None or sc < best_score:
                    best_score = sc
                    best_sheet = sheet
    else:
        # Nhiều hơn 5 nhóm kích thước khác nhau: chọn hình dạng gọn nhất cho từng nhóm
        for pick_idx in range(min(3, min(len(cl) for cl in cand_lists))):
            combo = [cl[min(pick_idx, len(cl) - 1)] for cl in cand_lists]
            tier = max(t for t, _ in combo)
            block_entries = []
            for (_, grp), (_, subblocks) in zip(groups_sorted, combo):
                offset = 0
                for n_sub, cols, rows, cw, ch in subblocks:
                    block_entries.append((grp[offset : offset + n_sub], cols, rows, cw, ch))
                    offset += n_sub
            for order_mode in ("wide", "area"):
                sheet = _place_subblocks_on_sheet(
                    kind,
                    sheet_w,
                    sheet_h,
                    margin_px,
                    gap_px,
                    margin_cm,
                    gap_cm,
                    block_entries,
                    order_mode,
                )
                if sheet is None:
                    continue
                if not _validate_sheet_placements(sheet, len(items), margin_px, gap_px):
                    continue
                sc = _layout_quality_score(sheet, gap_px, block_tier=tier)
                if best_score is None or sc < best_score:
                    best_score = sc
                    best_sheet = sheet

    if best_sheet is None or best_score is None:
        return None
    return best_sheet, best_score


def _optimize_single_sheet_layout(
    items: list[PhotoItem],
    kind: str,
    margin_cm: float,
    gap_cm: float,
) -> SheetPlan | None:
    """
    Thử xếp toàn bộ `items` lên đúng 1 tờ `kind` ở mức (margin_cm, gap_cm),
    ưu tiên bố cục block lưới thẳng (cùng kích thước & cùng file gốc đứng liền nhau,
    dồn góc trên-trái), chỉ fallback sang MaxRects nếu block lưới không nhét vừa.
    """
    if not items:
        return None

    margin_px = max(0, cm_to_px(margin_cm))
    gap_px = max(0, cm_to_px(gap_cm))

    best_sheet: SheetPlan | None = None
    best_score: tuple[int, int, int, int, int, int] | None = None

    block_res = _layout_single_sheet_block_grid(items, kind, margin_cm, gap_cm)
    if block_res is not None:
        best_sheet, best_score = block_res
        # Nếu đã đạt block lưới nguyên 100% không mảnh rời & không lệch hướng thì nhận luôn
        if best_score[0] == 0 and best_score[1] == 0 and best_score[2] == 0:
            return best_sheet

    # Thử thêm MaxRects với ưu tiên sort gom theo nhóm kích thước + dồn góc trên-trái
    for h_name in ("bl", "bssf", "baf", "blsf"):
        for s_key in ("group_size", "area", "max_side"):
            packed = _pack_with_maxrects(
                items,
                kind=kind,
                margin_px=margin_px,
                gap_px=gap_px,
                heuristic=h_name,
                sort_key=s_key,
            )
            if len(packed) != 1 or packed[0].is_flush_layout:
                continue
            cand = packed[0]
            cand.margin_cm = margin_cm
            cand.gap_cm = gap_cm
            if not _validate_sheet_placements(cand, len(items), margin_px, gap_px):
                continue
            sc = _layout_quality_score(cand, gap_px, block_tier=2)
            if best_score is None or sc < best_score:
                best_score = sc
                best_sheet = cand

    return best_sheet


def _stamp_sheets_spacing(
    sheets: list[SheetPlan], margin_cm: float, gap_cm: float
) -> list[SheetPlan]:
    for s in sheets:
        if not s.is_flush_layout:
            s.margin_cm = margin_cm
            s.gap_cm = gap_cm
    return sheets


def _refine_sheets_spacing_and_layout(
    sheets: list[SheetPlan],
    spacing_pairs_desc: list[tuple[float, float]],
) -> list[SheetPlan]:
    """
    Tinh chỉnh từng tờ thường trong một phương án:
    - Thử nới rộng lề/khe cắt lên mức rộng nhất có thể trong `spacing_pairs_desc` (từ lớn -> nhỏ).
    - Tại mức rộng nhất đó, tối ưu bố cục sang block lưới thẳng gọn gàng dồn góc trên-trái.
    - Giữ nguyên các tờ ngoại lệ sát mép (`*-flush`, `full-sheet`) và các tờ bán cố định (`*+mix`).
    """
    refined: list[SheetPlan] = []
    for s in sheets:
        if s.note not in ("", "block-grid"):
            refined.append(s)
            continue
        s_items = [p.item for p in s.placements]
        if not s_items:
            refined.append(s)
            continue

        chosen_sheet: SheetPlan | None = None
        for m_cm, g_cm in spacing_pairs_desc:
            cand = _optimize_single_sheet_layout(s_items, s.kind, m_cm, g_cm)
            if cand is not None:
                chosen_sheet = cand
                break

        refined.append(chosen_sheet if chosen_sheet is not None else s)
    return refined


def _plan_rank_key(
    sheets: list[SheetPlan],
    prices: dict[str, int],
) -> tuple[int, int, float, float, tuple[int, int, int, int, int, int], float]:
    """
    Thứ tự ưu tiên chuẩn khi so sánh 2 bộ tờ:
    1. Rẻ nhất (total_cost nhỏ nhất)
    2. Ít tờ nhất (total_sheets nhỏ nhất)
    3. Lề/khe nhỏ nhất rộng nhất (-min_spacing_cm)
    4. Lề/khe trung bình rộng nhất (-avg_spacing_cm)
    5. Độ gọn block lưới tổng hợp tốt nhất
    6. Độ lấp đầy trung bình cao nhất (-avg_fill)
    """
    cost = _sheets_cost(sheets, prices)
    n_sheets = len(sheets)
    spaced = [s for s in sheets if not s.is_flush_layout]
    min_sp = min((min(s.margin_cm, s.gap_cm) for s in spaced), default=DEFAULT_MARGIN_CM)
    avg_sp = (
        sum(min(s.margin_cm, s.gap_cm) for s in spaced) / len(spaced)
        if spaced
        else DEFAULT_MARGIN_CM
    )
    # Tổng hợp điểm gọn gàng trên tất cả các tờ thường
    sum_tier = 0
    sum_comp = 0
    sum_ori = 0
    sum_lines = 0
    sum_waste = 0
    sum_h = 0
    for s in sheets:
        if s.note in ("", "block-grid"):
            tier = 0 if s.note == "block-grid" else 2
            sc = _layout_quality_score(s, max(0, cm_to_px(s.gap_cm)), block_tier=tier)
            sum_tier += sc[0]
            sum_comp += sc[1]
            sum_ori += sc[2]
            sum_lines += sc[3]
            sum_waste += sc[4]
            sum_h += sc[5]
    layout_agg = (sum_tier, sum_comp, sum_ori, sum_lines, sum_waste, sum_h)
    return (
        cost,
        n_sheets,
        -round(min_sp, 4),
        -round(avg_sp, 4),
        layout_agg,
        -round(_sheets_fill(sheets), 6),
    )


def _compute_plans_fixed_spacing(
    items: list[PhotoItem],
    margin_cm: float,
    gap_cm: float,
    price_map: dict[str, int],
) -> dict[str, OptionSummary]:
    margin_px = max(0, cm_to_px(margin_cm))
    gap_px = max(0, cm_to_px(gap_cm))

    plans: dict[str, OptionSummary] = {}
    pure_sheets: dict[str, list[SheetPlan]] = {}

    # 1. Tính 4 phương án thuần 1 khổ giấy
    for spec in PAPER_SPECS:
        mode_key = f"all-{spec.key}"
        oversized = [it for it in items if not it.fits_paper(spec.key)]
        if oversized:
            plans[mode_key] = OptionSummary(
                mode=mode_key,
                label=f"Toàn {spec.label}",
                feasible=False,
                reason=f"Có {len(oversized)} ảnh vượt khổ {spec.label}",
                sheets_by_size={k: [] for k in PAPER_KEYS},
                prices=price_map,
            )
        else:
            packed = _stamp_sheets_spacing(
                pack_single_size(items, spec.key, margin_px, gap_px), margin_cm, gap_cm
            )
            pure_sheets[spec.key] = packed
            plans[mode_key] = OptionSummary(
                mode=mode_key,
                label=f"Toàn {spec.label}",
                feasible=True,
                sheets_by_size=_group_sheets_by_size(packed),
                prices=price_map,
            )

    # 2. Phương án Kết hợp tối ưu tự do cả 4 khổ
    candidates: list[list[SheetPlan]] = []

    # Chiến lược A: xuất phát từ mỗi phương án thuần 1 khổ rồi tối ưu cục bộ
    for _, sheets in pure_sheets.items():
        candidates.append(sheets)
        candidates.append(_improve_plan(sheets, price_map, margin_px, gap_px))

    # Chiến lược B: tách riêng ảnh vượt khổ P (xếp khổ lớn hơn) và ảnh vừa khổ P (xếp vào khổ P)
    for p_key in ("12.7x18", "11x15", "10x15", "9x12.7"):
        over = [it for it in items if not it.fits_paper(p_key)]
        fit = [it for it in items if it.fits_paper(p_key)]
        if not over or not fit:
            continue
        over_packed: list[SheetPlan] | None = None
        for bigger in PAPER_KEYS:
            if all(it.fits_paper(bigger) for it in over):
                over_packed = pack_single_size(over, bigger, margin_px, gap_px)
                break
        if over_packed is not None:
            fit_packed = pack_single_size(fit, p_key, margin_px, gap_px)
            combined = _improve_plan(over_packed + fit_packed, price_map, margin_px, gap_px)
            candidates.append(combined)

    # Chiến lược C: ép chặt L-1, L-2 tờ của khổ lớn rồi đẩy phần dư sang khổ nhỏ hơn
    for primary_key in ("15x21", "12.7x18", "11x15", "10x15"):
        if primary_key not in pure_sheets:
            continue
        total_p = len(pure_sheets[primary_key])
        for n_try in range(max(0, total_p - 2), total_p):
            res = _pack_n_primary_then_rest(
                items, primary_key, n_try, price_map, margin_px, gap_px
            )
            if res is not None:
                candidates.append(_improve_plan(res, price_map, margin_px, gap_px))

    # Chiến lược D: tách riêng ảnh 10x15 (cặp trên 15x21) và ảnh 6x9 / còn lại trên khổ tối ưu
    tens = [it for it in items if it.is_10x15]
    non_tens = [it for it in items if not it.is_10x15]
    if len(tens) >= 2 and non_tens:
        pair_count = len(tens) // 2
        ten_pairs = tens[: 2 * pair_count]
        ten_rem = tens[2 * pair_count :]
        s_tens = pack_single_size(ten_pairs, "15x21", margin_px, gap_px)
        rest = ten_rem + non_tens
        for rest_key in ("12.7x18", "15x21", "11x15", "10x15"):
            if all(it.fits_paper(rest_key) for it in rest):
                s_rest = pack_single_size(rest, rest_key, margin_px, gap_px)
                candidates.append(_improve_plan(s_tens + s_rest, price_map, margin_px, gap_px))

    best_sheets = min(
        candidates,
        key=lambda sh: (
            _sheets_cost(sh, price_map),
            len(sh),
            -_sheets_fill(sh),
        ),
    )
    _stamp_sheets_spacing(best_sheets, margin_cm, gap_cm)

    plans["hybrid"] = OptionSummary(
        mode="hybrid",
        label="Kết hợp tối ưu (5 khổ)",
        feasible=True,
        sheets_by_size=_group_sheets_by_size(best_sheets),
        prices=price_map,
    )

    return plans


def _uniform_sheet_slots(
    iw: int,
    ih: int,
    paper_key: str,
    margin_px: int,
    gap_px: int,
    target_count: int | None = None,
) -> list[tuple[int, int, int, int, bool]]:
    """
    O(1) tính nhanh danh sách vị trí tối đa `(x, y, w, h, rotated)` cho các ảnh đồng kích thước `(iw, ih)`
    trên 1 tờ khổ `paper_key` với lề `margin_px` và khe `gap_px`.
    Thử cả lưới thuần đứng, lưới thuần xoay ngang, và tách 2 vùng dọc/ngang;
    ưu tiên số lượng nhiều nhất (hoặc vừa đủ `target_count` với lưới thuần thẳng hàng) -> gọn diện tích.
    """
    spec = PAPER_BY_KEY[paper_key]
    usable_w = max(0, spec.w_px - 2 * margin_px)
    usable_h = max(0, spec.h_px - 2 * margin_px)
    if usable_w <= 0 or usable_h <= 0:
        return []

    def grid_count(w: int, h: int, rw: int, rh: int) -> tuple[int, int]:
        if w <= 0 or h <= 0 or rw < w or rh < h:
            return 0, 0
        c = (rw + gap_px) // (w + gap_px)
        r = (rh + gap_px) // (h + gap_px)
        return max(0, c), max(0, r)

    def make_grid(
        ox: int, oy: int, cols: int, rows: int, w: int, h: int, rot: bool
    ) -> list[tuple[int, int, int, int, bool]]:
        out: list[tuple[int, int, int, int, bool]] = []
        for r in range(rows):
            y = oy + r * (h + gap_px)
            for c in range(cols):
                x = ox + c * (w + gap_px)
                out.append((x, y, w, h, rot))
        return out

    best_key = (-1, -1, 0)
    best_slots: list[tuple[int, int, int, int, bool]] = []

    def consider(slots: list[tuple[int, int, int, int, bool]], is_pure: int) -> None:
        nonlocal best_key, best_slots
        cnt = len(slots)
        if cnt <= 0:
            return
        eff_slots = slots[:target_count] if (target_count is not None and cnt >= target_count) else slots
        eff_cnt = min(cnt, target_count) if target_count is not None else cnt
        max_x = max(x + w for x, y, w, h, _ in eff_slots) - margin_px
        max_y = max(y + h for x, y, w, h, _ in eff_slots) - margin_px
        key = (eff_cnt, is_pure, -(max_x * max_y))
        if key > best_key:
            best_key = key
            best_slots = eff_slots if target_count is not None else slots

    cu, ru = grid_count(iw, ih, usable_w, usable_h)
    if cu * ru > 0:
        consider(make_grid(margin_px, margin_px, cu, ru, iw, ih, False), 1)
    cr, rr = grid_count(ih, iw, usable_w, usable_h)
    if cr * rr > 0:
        consider(make_grid(margin_px, margin_px, cr, rr, ih, iw, True), 1)

    if iw != ih:
        for (w1, h1, rot1, w2, h2, rot2, max_r1) in (
            (iw, ih, False, ih, iw, True, ru),
            (ih, iw, True, iw, ih, False, rr),
        ):
            c1, _ = grid_count(w1, h1, usable_w, usable_h)
            if c1 <= 0:
                continue
            for r1 in range(1, max_r1 + 1):
                used_h1 = r1 * h1 + (r1 - 1) * gap_px
                rem_h = usable_h - used_h1 - gap_px
                c2, r2 = grid_count(w2, h2, usable_w, rem_h)
                if c2 * r2 > 0:
                    s1 = make_grid(margin_px, margin_px, c1, r1, w1, h1, rot1)
                    s2 = make_grid(margin_px, margin_px + used_h1 + gap_px, c2, r2, w2, h2, rot2)
                    consider(s1 + s2, 0)

        for (w1, h1, rot1, w2, h2, rot2, max_c1) in (
            (iw, ih, False, ih, iw, True, cu),
            (ih, iw, True, iw, ih, False, cr),
        ):
            _, r1 = grid_count(w1, h1, usable_w, usable_h)
            if r1 <= 0:
                continue
            for c1 in range(1, max_c1 + 1):
                used_w1 = c1 * w1 + (c1 - 1) * gap_px
                rem_w = usable_w - used_w1 - gap_px
                c2, r2 = grid_count(w2, h2, rem_w, usable_h)
                if c2 * r2 > 0:
                    s1 = make_grid(margin_px, margin_px, c1, r1, w1, h1, rot1)
                    s2 = make_grid(margin_px + used_w1 + gap_px, margin_px, c2, r2, w2, h2, rot2)
                    consider(s1 + s2, 0)

    return best_slots


def _make_uniform_sheet(
    batch: list[PhotoItem],
    paper_key: str,
    spacing_pairs: list[tuple[float, float]],
    fallback_margin_cm: float,
    fallback_gap_cm: float,
) -> SheetPlan:
    """
    Tạo 1 tờ SheetPlan gọn đẹp nhất cho `len(batch)` ảnh đồng kích thước trên khổ `paper_key`,
    tự động nới lề/khe lên mức rộng nhất trong `spacing_pairs` mà vẫn chứa đủ `len(batch)` tấm.
    """
    spec = PAPER_BY_KEY[paper_key]
    n = len(batch)
    base = batch[0]

    # Giữ nguyên các ngoại lệ sát mép chuẩn
    if n == 1 and abs(base.short_cm - spec.w_cm) <= TOL_CM and abs(base.long_cm - spec.h_cm) <= TOL_CM:
        sh = _make_full_sheet(base, paper_key)
        sh.margin_cm, sh.gap_cm = 0.0, 0.0
        return sh
    if paper_key == "9x12.7" and n == 2 and base.is_6x9:
        sh = _make_pair_6x9_on_9x127(batch[0], batch[1])
        sh.margin_cm, sh.gap_cm = 0.0, 0.0
        return sh
    if paper_key == "12.7x18" and n == 2 and base.is_9x127:
        sh = _make_pair_9x127_on_127x18(batch[0], batch[1])
        sh.margin_cm, sh.gap_cm = 0.0, 0.0
        return sh
    if paper_key == "12.7x18" and n == 4 and base.is_6x9:
        sh = _make_quad_6x9_on_127x18(batch)
        sh.margin_cm, sh.gap_cm = 0.0, 0.0
        return sh
    if paper_key == "15x21" and n == 2 and base.is_10x15:
        sh = _make_pair_10x15_on_15x21(batch[0], batch[1])
        sh.margin_cm, sh.gap_cm = 0.0, 0.0
        return sh
    if paper_key == "15x21" and n == 5 and base.is_6x9:
        sh5 = _make_five_6x9_on_15x21(batch)
        if sh5 is not None:
            sh5.margin_cm, sh5.gap_cm = 0.0, 0.0
            return sh5

    ordered_pairs = sorted(spacing_pairs, key=lambda pair: (min(pair), sum(pair)), reverse=True)
    chosen_slots: list[tuple[int, int, int, int, bool]] | None = None
    chosen_m, chosen_g = fallback_margin_cm, fallback_gap_cm
    for m_cm, g_cm in ordered_pairs:
        m_px = max(0, cm_to_px(m_cm))
        g_px = max(0, cm_to_px(g_cm))
        slots = _uniform_sheet_slots(base.w_px, base.h_px, paper_key, m_px, g_px, target_count=n)
        if len(slots) >= n:
            chosen_slots = slots[:n]
            chosen_m, chosen_g = m_cm, g_cm
            break

    if chosen_slots is None:
        m_px = max(0, cm_to_px(fallback_margin_cm))
        g_px = max(0, cm_to_px(fallback_gap_cm))
        slots = _uniform_sheet_slots(base.w_px, base.h_px, paper_key, m_px, g_px, target_count=n)
        if len(slots) >= n:
            chosen_slots = slots[:n]
        else:
            sh = _make_full_sheet(base, paper_key)
            sh.margin_cm, sh.gap_cm = 0.0, 0.0
            return sh

    placements = [
        Placement(item=it, x=x, y=y, w=w, h=h, rotated=rot)
        for it, (x, y, w, h, rot) in zip(batch, chosen_slots)
    ]
    return SheetPlan(
        kind=paper_key,
        width_px=spec.w_px,
        height_px=spec.h_px,
        placements=placements,
        note="uniform-grid",
        margin_cm=chosen_m,
        gap_cm=chosen_g,
    )


def _uniform_sheet_capacity(
    base: PhotoItem,
    paper_key: str,
    margin_px: int,
    gap_px: int,
) -> int:
    """Trả về sức chứa tối đa của 1 tờ khổ `paper_key` cho ảnh đồng kích thước `base` (tính cả ngoại lệ sát mép)."""
    if not base.fits_paper(paper_key):
        return 0
    spec = PAPER_BY_KEY[paper_key]
    cap = len(_uniform_sheet_slots(base.w_px, base.h_px, paper_key, margin_px, gap_px))
    if abs(base.short_cm - spec.w_cm) <= TOL_CM and abs(base.long_cm - spec.h_cm) <= TOL_CM:
        cap = max(cap, 1)
    if paper_key == "9x12.7" and base.is_6x9:
        cap = max(cap, 2)
    elif paper_key == "12.7x18" and base.is_9x127:
        cap = max(cap, 2)
    elif paper_key == "12.7x18" and base.is_6x9:
        cap = max(cap, 4)
    elif paper_key == "15x21" and base.is_10x15:
        cap = max(cap, 2)
    elif paper_key == "15x21" and base.is_6x9:
        cap = max(cap, 5)
    return max(cap, 1)


def _compute_uniform_all_plans(
    items: list[PhotoItem],
    spacing_pairs: list[tuple[float, float]],
    price_map: dict[str, int],
) -> dict[str, OptionSummary]:
    """
    Fast-path O(N) quy hoạch động (chạy < 1 ms cho cả 500 tấm!) khi toàn bộ `items` có cùng kích thước
    (ví dụ clone 1 ảnh thẻ ra 8, 18, 36 tấm hoặc thư mục nhiều ảnh cùng 1 cỡ thẻ).
    Đảm bảo chính xác tối ưu tuyệt đối theo đúng thứ tự: Rẻ nhất -> Ít tờ nhất -> Lề/khe rộng nhất.
    """
    n_total = len(items)
    base = items[0]
    ordered_pairs = sorted(spacing_pairs, key=lambda pair: (min(pair), sum(pair)), reverse=True)

    caps_by_level: list[tuple[float, float, dict[str, int]]] = []
    for m_cm, g_cm in ordered_pairs:
        m_px, g_px = max(0, cm_to_px(m_cm)), max(0, cm_to_px(g_cm))
        caps = {spec.key: _uniform_sheet_capacity(base, spec.key, m_px, g_px) for spec in PAPER_SPECS}
        caps_by_level.append((m_cm, g_cm, caps))

    final_plans: dict[str, OptionSummary] = {}

    # 1. 5 phương án thuần 1 khổ giấy
    for spec in PAPER_SPECS:
        mode_key = f"all-{spec.key}"
        if not base.fits_paper(spec.key):
            final_plans[mode_key] = OptionSummary(
                mode=mode_key,
                label=f"Toàn {spec.label}",
                feasible=False,
                reason=f"Có {n_total} ảnh vượt khổ {spec.label}",
                sheets_by_size={k: [] for k in PAPER_KEYS},
                prices=price_map,
            )
            continue

        best_choice: tuple[int, int, float, float, int] | None = None
        best_cap = 1
        best_m, best_g = ordered_pairs[0]
        for m_cm, g_cm, caps in caps_by_level:
            cap = caps[spec.key]
            n_sheets = math.ceil(n_total / cap)
            cost = n_sheets * price_map[spec.key]
            cand = (cost, n_sheets, -min(m_cm, g_cm), -(m_cm + g_cm), cap)
            if best_choice is None or cand < best_choice:
                best_choice = cand
                best_cap = cap
                best_m, best_g = m_cm, g_cm

        sheets: list[SheetPlan] = []
        idx = 0
        while idx < n_total:
            batch = items[idx : idx + best_cap]
            sheets.append(_make_uniform_sheet(batch, spec.key, ordered_pairs, best_m, best_g))
            idx += best_cap

        final_plans[mode_key] = OptionSummary(
            mode=mode_key,
            label=f"Toàn {spec.label}",
            feasible=True,
            sheets_by_size=_group_sheets_by_size(sheets),
            prices=price_map,
        )

    # 2. Phương án hybrid tối ưu toàn cục qua 1D Unbounded Knapsack DP (cả 5 khổ & mọi mức lề)
    sheet_actions: list[tuple[str, int, int, float, float]] = []
    seen_action: set[tuple[str, int]] = set()
    for m_cm, g_cm, caps in caps_by_level:
        for spec in PAPER_SPECS:
            cap = caps[spec.key]
            if cap <= 0:
                continue
            key_act = (spec.key, cap)
            if key_act in seen_action:
                continue
            seen_action.add(key_act)
            sheet_actions.append((spec.key, cap, price_map[spec.key], m_cm, g_cm))

    INF = 10**18
    dp: list[tuple[int, int, float, float]] = [(INF, INF, 0.0, 0.0)] * (n_total + 1)
    parent: list[tuple[int, tuple[str, int, int, float, float]] | None] = [None] * (n_total + 1)
    dp[0] = (0, 0, -999.0, 0.0)

    for i in range(1, n_total + 1):
        best_val = (INF, INF, 0.0, 0.0)
        best_par = None
        for act in sheet_actions:
            p_key, cap, price, m_cm, g_cm = act
            prev = max(0, i - cap)
            p_cost, p_sh, p_neg_min, p_neg_sum = dp[prev]
            if p_cost >= INF:
                continue
            sp = min(m_cm, g_cm)
            new_min = sp if prev == 0 else min(-p_neg_min, sp)
            cand = (p_cost + price, p_sh + 1, -round(new_min, 4), round(p_neg_sum - sp, 4))
            if cand < best_val:
                best_val = cand
                best_par = (prev, act)
        dp[i] = best_val
        parent[i] = best_par

    chosen_acts: list[tuple[str, int, int, float, float]] = []
    cur = n_total
    while cur > 0 and parent[cur] is not None:
        prev, act = parent[cur]  # type: ignore[misc]
        chosen_acts.append(act)
        cur = prev

    chosen_acts.sort(key=lambda a: (-a[1], -a[2]))
    hybrid_sheets: list[SheetPlan] = []
    idx = 0
    for p_key, cap, _, m_cm, g_cm in chosen_acts:
        if idx >= n_total:
            break
        batch = items[idx : idx + cap]
        hybrid_sheets.append(_make_uniform_sheet(batch, p_key, ordered_pairs, m_cm, g_cm))
        idx += len(batch)

    hybrid_candidates = [hybrid_sheets] + [
        final_plans[f"all-{s.key}"].all_sheets for s in PAPER_SPECS if final_plans[f"all-{s.key}"].feasible
    ]
    best_hybrid_sheets = min(hybrid_candidates, key=lambda sh: _plan_rank_key(sh, price_map))
    final_plans["hybrid"] = OptionSummary(
        mode="hybrid",
        label="Kết hợp tối ưu (5 khổ)",
        feasible=True,
        sheets_by_size=_group_sheets_by_size(best_hybrid_sheets),
        prices=price_map,
    )
    return final_plans


def compute_all_plans(
    items: list[PhotoItem],
    margin_px: int | None = None,
    gap_px: int | None = None,
    prices: dict[str, int] | None = None,
    *,
    margin_cm: float | None = None,
    gap_cm: float | None = None,
    spacing_levels_cm: list[float] | None = None,
) -> dict[str, OptionSummary]:
    """
    Tính 6 phương án ghép tối ưu:
    - Tự động kích hoạt fast-path O(N) (< 1 ms!) khi toàn bộ `items` có cùng kích thước vật lý
      (clone 1 tấm thành nhiều tấm hoặc thư mục ảnh thẻ cùng cỡ).
    - Nếu `spacing_levels_cm` được truyền (chế độ tự co giãn mặc định 0.20 -> 0.05cm):
      mỗi phương án tự tìm mức lề/khe rộng nhất đạt chi phí thấp nhất & ít tờ nhất,
      sau đó từng tờ còn dư chỗ tự nới rộng lề/khe tối đa và gom block lưới thẳng gọn gàng.
    - Nếu dùng `margin_cm`/`gap_cm` hoặc `margin_px`/`gap_px` cố định:
      giữ nguyên mức lề/khe đó và vẫn tối ưu bố cục block lưới thẳng trên từng tờ.
    """
    price_map = dict(DEFAULT_PRICES)
    if prices:
        price_map.update(prices)

    if spacing_levels_cm:
        ordered_levels = sorted({round(max(0.0, v), 2) for v in spacing_levels_cm}, reverse=True)
        spacing_pairs = [(v, v) for v in ordered_levels]
    else:
        m_cm = (
            round(margin_cm, 4)
            if margin_cm is not None
            else (round(px_to_cm(margin_px), 4) if margin_px is not None else DEFAULT_MARGIN_CM)
        )
        g_cm = (
            round(gap_cm, 4)
            if gap_cm is not None
            else (round(px_to_cm(gap_px), 4) if gap_px is not None else DEFAULT_GAP_CM)
        )
        spacing_pairs = [(m_cm, g_cm)]

    # Fast-path O(N) cho toàn bộ trường hợp ảnh đồng kích thước (nhanh gấp >1000 lần với 18–500 tấm clone!)
    if items and len({(min(it.w_px, it.h_px), max(it.w_px, it.h_px)) for it in items}) == 1:
        return _compute_uniform_all_plans(items, spacing_pairs, price_map)

    plans_by_level = [
        _compute_plans_fixed_spacing(items, m_cm, g_cm, price_map)
        for m_cm, g_cm in spacing_pairs
    ]

    all_mode_keys = ("all-9x12.7", "all-10x15", "all-11x15", "all-12.7x18", "all-15x21", "hybrid")
    final_plans: dict[str, OptionSummary] = {}

    for mode_key in all_mode_keys:
        feasible_opts = [pl[mode_key] for pl in plans_by_level if pl[mode_key].feasible]
        if not feasible_opts:
            final_plans[mode_key] = plans_by_level[0][mode_key]
            continue

        # Bước 1: Chọn các ứng viên đạt chi phí rẻ nhất & số tờ ít nhất
        best_cost_sheets = min((opt.total_cost, opt.total_sheets) for opt in feasible_opts)
        top_opts = [
            opt
            for opt in feasible_opts
            if (opt.total_cost, opt.total_sheets) == best_cost_sheets
        ]

        # Bước 2: Nới rộng lề từng tờ còn dư chỗ & gom block lưới thẳng cho các ứng viên tốt nhất
        # (chỉ cần tinh chỉnh ứng viên có lề rộng nhất và ứng viên kế cận nếu khác bố cục tờ)
        refined_candidates: list[list[SheetPlan]] = []
        seen_sig: set[tuple[tuple[str, tuple[int, ...]], ...]] = set()
        for opt in top_opts:
            raw_sheets = opt.all_sheets
            sig = tuple(
                sorted(
                    (s.kind, tuple(sorted(p.item.index for p in s.placements)))
                    for s in raw_sheets
                )
            )
            if sig in seen_sig:
                continue
            seen_sig.add(sig)
            refined = _refine_sheets_spacing_and_layout(raw_sheets, spacing_pairs)
            refined_candidates.append(refined)

        best_sheets = min(
            refined_candidates,
            key=lambda sh: _plan_rank_key(sh, price_map),
        )
        template = top_opts[0]
        final_plans[mode_key] = OptionSummary(
            mode=template.mode,
            label=template.label,
            feasible=True,
            sheets_by_size=_group_sheets_by_size(best_sheets),
            prices=price_map,
        )

    # Đảm bảo phương án hybrid luôn ít nhất bằng hoặc tốt hơn mọi phương án thuần theo đúng thứ tự ưu tiên
    hybrid_candidates = [final_plans["hybrid"].all_sheets]
    for k in ("all-9x12.7", "all-10x15", "all-11x15", "all-12.7x18", "all-15x21"):
        if final_plans[k].feasible:
            hybrid_candidates.append(final_plans[k].all_sheets)
    best_hybrid_sheets = min(
        hybrid_candidates,
        key=lambda sh: _plan_rank_key(sh, price_map),
    )
    final_plans["hybrid"] = OptionSummary(
        mode="hybrid",
        label="Kết hợp tối ưu (5 khổ)",
        feasible=True,
        sheets_by_size=_group_sheets_by_size(best_hybrid_sheets),
        prices=price_map,
    )

    return final_plans


def pick_cheapest_mode(plans: dict[str, OptionSummary]) -> str:
    feasible = [p for p in plans.values() if p.feasible]
    priority = {
        "hybrid": 0,
        "all-15x21": 1,
        "all-12.7x18": 2,
        "all-11x15": 3,
        "all-10x15": 4,
        "all-9x12.7": 5,
    }
    best = min(
        feasible,
        key=lambda p: (
            p.total_cost,
            p.total_sheets,
            -round(p.min_spacing_cm, 4),
            -round(p.avg_spacing_cm, 4),
            priority.get(p.mode, 9),
        ),
    )
    return best.mode


# ---------------------------------------------------------------------------
# Xuất file ảnh sheet 300 DPI sRGB (quality=100)
# ---------------------------------------------------------------------------


def render_and_save_plan(
    input_path: Path,
    plan: OptionSummary,
    quality: int = 100,
    center: bool = True,
) -> tuple[dict[str, list[Path]], list[str]]:
    saved_by_size: dict[str, list[Path]] = {k: [] for k in PAPER_KEYS}
    warnings: list[str] = []
    img_cache: dict[Path, Image.Image] = {}
    tile_cache: dict[tuple[Path, bool, int, int], Image.Image] = {}
    is_single_file_single_sheet = input_path.is_file() and plan.total_sheets == 1

    def get_srgb_img(path: Path) -> Image.Image:
        if path not in img_cache:
            im, warn = load_image_srgb(path)
            if warn:
                warnings.append(f"{path.name}: {warn}")
            img_cache[path] = im
        return img_cache[path]

    def get_placed_tile(path: Path, rotated: bool, w: int, h: int) -> Image.Image:
        key = (path, rotated, w, h)
        tile = tile_cache.get(key)
        if tile is None:
            src = get_srgb_img(path)
            work = src.rotate(-90, expand=True) if rotated else src
            if work.size != (w, h):
                work = work.resize((w, h), Image.Resampling.LANCZOS)
            tile_cache[key] = work
            tile = work
        return tile

    def export_sheets(sheets: list[SheetPlan], size_key: str, prefix: str) -> list[Path]:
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

        for sheet, out_path in zip(sheets, targets):
            canvas = Image.new("RGB", (sheet.width_px, sheet.height_px), GRAY)
            dx = 0
            dy = 0
            if center and sheet.placements:
                min_x = min(p.x for p in sheet.placements)
                min_y = min(p.y for p in sheet.placements)
                max_x = max(p.x + p.w for p in sheet.placements)
                max_y = max(p.y + p.h for p in sheet.placements)
                dx = (sheet.width_px - (max_x - min_x)) // 2 - min_x
                dy = (sheet.height_px - (max_y - min_y)) // 2 - min_y

            for p in sheet.placements:
                work = get_placed_tile(p.item.path, p.rotated, p.w, p.h)
                canvas.paste(work, (p.x + dx, p.y + dy))

            canvas.save(
                out_path,
                format="JPEG",
                quality=quality,
                subsampling=0,
                progressive=False,
                dpi=(DPI, DPI),
                icc_profile=SRGB_ICC_BYTES,
            )
            paths.append(out_path)
        return paths

    for spec in reversed(PAPER_SPECS):
        sheets = plan.sheets_by_size.get(spec.key, [])
        saved_by_size[spec.key] = export_sheets(sheets, spec.key, spec.file_prefix)

    return saved_by_size, warnings


# ---------------------------------------------------------------------------
# Hiển thị báo cáo & CLI
# ---------------------------------------------------------------------------


def fmt_vnd(amount: int) -> str:
    return f"{amount:,}đ".replace(",", ".")


def format_sheet_breakdown(opt: OptionSummary) -> str:
    parts = [
        f"{opt.count_for(spec.key)} tờ {spec.label}"
        for spec in reversed(PAPER_SPECS)
        if opt.count_for(spec.key) > 0
    ]
    return " + ".join(parts) if parts else "0 tờ"


def print_comparison_table(plans: dict[str, OptionSummary]) -> None:
    cheapest_mode = pick_cheapest_mode(plans)
    cheapest_cost = plans[cheapest_mode].total_cost

    print("\nSO SÁNH CÁC PHƯƠNG ÁN GHÉP (5 KHỔ GIẤY):")
    header = (
        f"{'Phương án':<28} | {'15x21':>5} | {'12.7x18':>7} | {'11x15':>5} | {'10x15':>5} | {'9x12.7':>6} | "
        f"{'Lề/Khe':>11} | {'Tổng tiền':>11} | {'Lấp đầy':>7} | Ghi chú"
    )
    print("-" * len(header))
    print(header)
    print("-" * len(header))

    display_order = ("all-9x12.7", "all-10x15", "all-11x15", "all-12.7x18", "all-15x21", "hybrid")
    for mode_key in display_order:
        opt = plans[mode_key]
        if not opt.feasible:
            print(
                f"{opt.label:<28} | {'-':>5} | {'-':>7} | {'-':>5} | {'-':>5} | {'-':>6} | "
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
            used_sizes = [spec.key for spec in PAPER_SPECS if opt.count_for(spec.key) > 0]
            if len(used_sizes) == 1:
                note_parts.append(f"(trùng Toàn {PAPER_BY_KEY[used_sizes[0]].label})")

        print(
            f"{opt.label:<28} | "
            f"{opt.count_for('15x21'):>5} | "
            f"{opt.count_for('12.7x18'):>7} | "
            f"{opt.count_for('11x15'):>5} | "
            f"{opt.count_for('10x15'):>5} | "
            f"{opt.count_for('9x12.7'):>6} | "
            f"{opt.spacing_label:>11} | "
            f"{fmt_vnd(opt.total_cost):>11} | "
            f"{opt.avg_fill * 100:>6.1f}% | "
            f"{' '.join(note_parts)}"
        )

    print("-" * len(header))
    best = plans[cheapest_mode]
    print(
        f"-> Gợi ý tối ưu: {best.label} "
        f"({format_sheet_breakdown(best)} = {fmt_vnd(best.total_cost)}, lề/khe: {best.spacing_label})"
    )


def print_plan_report(
    input_dir: Path,
    items: list[PhotoItem],
    plans: dict[str, OptionSummary],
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
    print(f"PHÂN TÍCH RÁP ẢNH TỐI ƯU CHI PHÍ (5 KHỔ GIẤY) — {input_dir}")
    if has_qty_tags and entries is not None:
        normal_count = sum(1 for e in entries if e.quantity == 1)
        print(
            f"File nguồn: {len(entries)} file "
            f"(thường: {normal_count}, nhân bản: {len(multiplied)}, bỏ qua 0tam: {len(skipped)})"
        )
        print(f"Tổng số tấm cần ráp: {len(items)} tấm | {spacing_info} | {DPI} DPI sRGB")
    else:
        print(f"Tổng số ảnh: {len(items)} ảnh | {spacing_info} | {DPI} DPI sRGB")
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
        print(f"Quy đổi kích thước vật lý (từ DPI gốc -> sheet {DPI} DPI):")
        for it in unique_items[:15]:
            dpi_str = (
                f"{it.src_dpi_x:.0f} DPI"
                if abs(it.src_dpi_x - it.src_dpi_y) < 0.5
                else f"{it.src_dpi_x:.0f}x{it.src_dpi_y:.0f} DPI"
            )
            print(
                f"  - {it.rel_path}: {it.orig_w_px}x{it.orig_h_px} px @ {dpi_str} "
                f"-> {it.w_cm:.2f}x{it.h_cm:.2f} cm -> {it.w_px}x{it.h_px} px @ {DPI} DPI"
            )
        if len(unique_items) > 15:
            print(f"  ... và {len(unique_items) - 15} file khác")

    warns = [it for it in unique_items if it.warning]
    if warns:
        print("\n[CẢNH BÁO KÍCH THƯỚC / DPI]:")
        for it in warns:
            print(f"  - {it.rel_path}: {it.warning}")

    print_comparison_table(plans)


def build_json_payload(
    input_dir: Path,
    items: list[PhotoItem],
    plans: dict[str, OptionSummary],
    entries: list[SourcePhotoEntry] | None = None,
) -> dict:
    cheapest_mode = pick_cheapest_mode(plans)
    payload: dict = {
        "input_dir": str(input_dir),
        "total_images": len(items),
        "recommended_mode": cheapest_mode,
        "warnings": [{"file": it.rel_path, "warning": it.warning} for it in items if it.warning],
        "plans": {
            k: {
                "mode": p.mode,
                "label": p.label,
                "feasible": p.feasible,
                "reason": p.reason,
                "sheets_by_size": {sz: p.count_for(sz) for sz in PAPER_KEYS},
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


def compute_max_fill_copies(
    base_item: PhotoItem,
    paper_key: str,
    spacing_levels_cm: list[float] | None,
    margin_cm: float,
    gap_cm: float,
) -> int:
    """O(1) tính số tấm tối đa của 1 ảnh đơn vừa khít trên đúng 1 tờ giấy khổ `paper_key`."""
    if not base_item.fits_paper(paper_key):
        return 1
    if spacing_levels_cm:
        min_sp = min(spacing_levels_cm)
        m_px = max(0, cm_to_px(min_sp))
        g_px = max(0, cm_to_px(min_sp))
    else:
        m_px = max(0, cm_to_px(margin_cm))
        g_px = max(0, cm_to_px(gap_cm))
    return max(1, _uniform_sheet_capacity(base_item, paper_key, m_px, g_px))


def add_common_cli_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "input_path",
        type=str,
        help="Đường dẫn 1 file ảnh đơn HOẶC 1 thư mục chứa ảnh đầu vào",
    )
    parser.add_argument(
        "--mode",
        choices=list(ALL_MODE_CHOICES),
        default="plan",
        help=(
            "Chế độ chạy: plan (chỉ tính toán so sánh 6 phương án), "
            "all-9x12.7, all-10x15, all-11x15, all-12.7x18, all-15x21, hybrid, auto (xuất phương án rẻ nhất)"
        ),
    )
    parser.add_argument(
        "--price-9x12.7",
        "--price-small",
        dest="price_9x127",
        type=int,
        default=DEFAULT_PRICES["9x12.7"],
        help=f"Giá 1 tờ 9x12.7cm (mặc định {DEFAULT_PRICES['9x12.7']})",
    )
    parser.add_argument(
        "--price-10x15",
        dest="price_10x15",
        type=int,
        default=DEFAULT_PRICES["10x15"],
        help=f"Giá 1 tờ 10x15cm (mặc định {DEFAULT_PRICES['10x15']})",
    )
    parser.add_argument(
        "--price-11x15",
        dest="price_11x15",
        type=int,
        default=DEFAULT_PRICES["11x15"],
        help=f"Giá 1 tờ 11x15cm (mặc định {DEFAULT_PRICES['11x15']})",
    )
    parser.add_argument(
        "--price-12.7x18",
        "--price-large",
        dest="price_127x18",
        type=int,
        default=DEFAULT_PRICES["12.7x18"],
        help=f"Giá 1 tờ 12.7x18cm (mặc định {DEFAULT_PRICES['12.7x18']})",
    )
    parser.add_argument(
        "--price-15x21",
        dest="price_15x21",
        type=int,
        default=DEFAULT_PRICES["15x21"],
        help=f"Giá 1 tờ 15x21cm (mặc định {DEFAULT_PRICES['15x21']})",
    )
    parser.add_argument(
        "--copies",
        type=int,
        default=None,
        help="Số tấm cần nhân bản cho mỗi ảnh (rất tiện khi input là 1 file đơn chưa có thẻ <số>tam)",
    )
    parser.add_argument(
        "--fill",
        choices=list(PAPER_KEYS),
        default=None,
        help="Chỉ dùng cho 1 file đơn: tự tính số tấm tối đa xếp đầy đúng 1 tờ của khổ giấy chỉ định",
    )
    parser.add_argument(
        "--dpi",
        type=int,
        default=300,
        help="DPI của tờ Print Sheet xuất ra (mặc định 300 DPI chuẩn lab; hỗ trợ --dpi 600 khi cần)",
    )
    parser.add_argument(
        "--margin",
        type=float,
        default=None,
        help="Khóa cố định lề mép giấy theo cm (bỏ trống để tự co giãn 0.20 -> --min-margin)",
    )
    parser.add_argument(
        "--gap",
        type=float,
        default=None,
        help="Khóa cố định khe cắt giữa các ảnh theo cm (bỏ trống để tự co giãn 0.20 -> --min-margin)",
    )
    parser.add_argument(
        "--min-margin",
        type=float,
        default=DEFAULT_MIN_MARGIN_CM,
        help=f"Ngưỡng lề/khe cắt tối thiểu theo cm khi tự co giãn (mặc định {DEFAULT_MIN_MARGIN_CM:.2f}, tối đa {DEFAULT_MARGIN_CM:.2f})",
    )
    parser.add_argument(
        "--center",
        dest="center",
        action="store_true",
        default=True,
        help="Căn giữa khối ảnh trên từng tờ giấy (bật mặc định)",
    )
    parser.add_argument(
        "--top-left",
        "--no-center",
        dest="center",
        action="store_false",
        help="Dồn khối ảnh về góc trên-trái thay vì căn giữa mặc định",
    )
    parser.add_argument("--quality", type=int, default=100, help="Chất lượng JPEG xuất ra (mặc định 100)")
    parser.add_argument(
        "--ignore-qty",
        action="store_true",
        help="Bỏ qua thẻ `<số>tam` trong tên file và coi mỗi file là đúng 1 tấm",
    )
    parser.add_argument("--json", action="store_true", help="In kết quả phân tích dạng JSON (dùng với --mode plan)")


def prices_from_args(args: argparse.Namespace) -> dict[str, int]:
    return {
        "9x12.7": args.price_9x127,
        "10x15": args.price_10x15,
        "11x15": args.price_11x15,
        "12.7x18": args.price_127x18,
        "15x21": args.price_15x21,
    }


def resolve_target_mode(mode: str, plans: dict[str, OptionSummary]) -> str:
    canonical = MODE_ALIASES.get(mode, mode)
    return pick_cheapest_mode(plans) if canonical == "auto" else canonical


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Ráp ảnh thẻ / đa kích thước tối ưu chi phí in trên 5 khổ giấy "
            "(9x12.7, 10x15, 11x15, 12.7x18, 15x21 cm) nền #CCCCCC, 300 DPI sRGB, quality=100."
        )
    )
    add_common_cli_args(parser)
    args = parser.parse_args()

    if args.dpi <= 0:
        print("[LỖI] --dpi phải lớn hơn 0.", file=sys.stderr)
        sys.exit(1)
    if args.dpi != DPI:
        set_sheet_dpi(args.dpi)

    if args.min_margin < 0:
        print("[LỖI] --min-margin không được âm.", file=sys.stderr)
        sys.exit(1)
    if args.margin is not None and args.margin < 0:
        print("[LỖI] --margin không được âm.", file=sys.stderr)
        sys.exit(1)
    if args.gap is not None and args.gap < 0:
        print("[LỖI] --gap không được âm.", file=sys.stderr)
        sys.exit(1)
    if args.copies is not None and args.copies <= 0:
        print("[LỖI] --copies phải lớn hơn 0.", file=sys.stderr)
        sys.exit(1)

    input_path = Path(args.input_path).expanduser().resolve()
    if not input_path.exists():
        print(f"[LỖI] Không tìm thấy đường dẫn: {input_path}", file=sys.stderr)
        sys.exit(1)

    if input_path.is_file():
        if input_path.suffix.lower() not in SUPPORTED_EXTS:
            print(f"[LỖI] Định dạng file không được hỗ trợ: {input_path.suffix}", file=sys.stderr)
            sys.exit(1)
        image_paths = [input_path]
        base_root = input_path.parent
    else:
        if args.fill is not None:
            print("[LỖI] Cờ --fill chỉ áp dụng khi đầu vào là 1 file ảnh đơn.", file=sys.stderr)
            sys.exit(1)
        image_paths = scan_images_recursive(input_path)
        base_root = input_path

    if not image_paths:
        print(f"[CẢNH BÁO] Không tìm thấy file ảnh hỗ trợ nào trong: {input_path}")
        sys.exit(0)

    if args.margin is None and args.gap is None:
        spacing_levels: list[float] | None = build_spacing_levels(
            DEFAULT_MARGIN_CM, args.min_margin, SPACING_STEP_CM
        )
        report_margin_cm = DEFAULT_MARGIN_CM
        report_gap_cm = DEFAULT_GAP_CM
    else:
        spacing_levels = None
        report_margin_cm = args.margin if args.margin is not None else DEFAULT_MARGIN_CM
        report_gap_cm = args.gap if args.gap is not None else DEFAULT_GAP_CM

    copies_override = args.copies
    if args.fill is not None and input_path.is_file():
        probe_item = inspect_photo(0, input_path, base_root)
        copies_override = compute_max_fill_copies(
            probe_item, args.fill, spacing_levels, report_margin_cm, report_gap_cm
        )

    entries, items, tag_errors = expand_photos_by_filename(
        image_paths,
        base_root,
        ignore_qty=args.ignore_qty,
        copies_override=copies_override,
    )
    if tag_errors:
        print(
            "[LỖI] Phát hiện tên file chứa nhiều hơn 1 cụm `<số>tam`. "
            "Vui lòng sửa lại tên file trước khi chạy (hoặc thêm --ignore-qty):",
            file=sys.stderr,
        )
        for err in tag_errors:
            print(f"  - {err}", file=sys.stderr)
        sys.exit(1)

    if not items:
        print(
            f"[CẢNH BÁO] Toàn bộ {len(entries)} file trong {input_path} đều được đánh dấu 0tam (bỏ qua). "
            "Không có ảnh nào để ráp."
        )
        sys.exit(0)

    prices = prices_from_args(args)
    if spacing_levels is not None:
        plans = compute_all_plans(
            items,
            prices=prices,
            spacing_levels_cm=spacing_levels,
        )
    else:
        plans = compute_all_plans(
            items,
            prices=prices,
            margin_cm=report_margin_cm,
            gap_cm=report_gap_cm,
        )

    if args.mode == "plan":
        if args.json:
            print(
                json.dumps(
                    build_json_payload(input_path, items, plans, entries=entries),
                    ensure_ascii=False,
                    indent=2,
                )
            )
        else:
            print_plan_report(
                input_path,
                items,
                plans,
                report_margin_cm,
                report_gap_cm,
                entries=entries,
                spacing_levels_cm=spacing_levels,
            )
        return

    target_mode = resolve_target_mode(args.mode, plans)
    chosen = plans[target_mode]
    if not chosen.feasible:
        print(
            f"[LỖI] Phương án '{chosen.label}' không khả dụng: {chosen.reason}",
            file=sys.stderr,
        )
        sys.exit(1)

    print_plan_report(
        input_path,
        items,
        plans,
        report_margin_cm,
        report_gap_cm,
        entries=entries,
        spacing_levels_cm=spacing_levels,
    )
    print(
        f"\nĐang xuất file theo phương án đã chọn: {chosen.label} "
        f"(lề/khe: {chosen.spacing_label}, JPEG quality={args.quality}, {DPI} DPI, sRGB)..."
    )

    saved_by_size, color_warns = render_and_save_plan(
        input_path, chosen, quality=args.quality, center=args.center
    )

    if color_warns:
        print("\n[CẢNH BÁO MÀU SẮC]:")
        for w in color_warns:
            print(f"  - {w}")

    print("\nHOÀN TẤT XUẤT FILE (ngang hàng với nguồn):")
    for spec in reversed(PAPER_SPECS):
        saved = saved_by_size.get(spec.key, [])
        if saved:
            if input_path.is_file() and chosen.total_sheets == 1:
                out_file = saved[0]
                print(
                    f"  - {out_file.name:<34} 1 tờ "
                    f"({fmt_vnd(prices[spec.key])})  -> {out_file}"
                )
            else:
                out_dir = saved[0].parent
                print(
                    f"  - {out_dir.name + '/':<34} {len(saved)} tờ "
                    f"({fmt_vnd(len(saved) * prices[spec.key])})  -> {out_dir}"
                )
    if any(e.quantity != 1 for e in entries):
        print(f"  - Tổng số tấm đã ghép: {len(items)} tấm (từ {len(entries)} file nguồn)")
    print(f"  - Tổng chi phí in: {fmt_vnd(chosen.total_cost)}")


if __name__ == "__main__":
    main()
