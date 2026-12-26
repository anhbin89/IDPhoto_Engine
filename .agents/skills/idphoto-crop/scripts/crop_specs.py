"""
Preset sizes, aliases, byte-size caps, framing variants, and white-backdrop rules
for Stage 2 (`idphoto-crop`).
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple

# Built-in size definitions:
# token -> (width_cm, height_cm, default_dpi, default_head_ratio, default_top_margin, mode)
PRESET_SIZES: Dict[str, Tuple[float, float, int, float, float, str]] = {
    "2x3": (2.0, 3.0, 900, 0.56, 0.11, "head_ratio"),
    "3x4": (3.0, 4.0, 600, 0.56, 0.11, "head_ratio"),
    "4x6": (4.0, 6.0, 600, 0.54, 0.10, "head_ratio"),
    # Hộ chiếu Việt Nam 4x6 @ 600 DPI (945x1417 px): 2D head+face area 75% (preview 75/70/65%), eye line 2:3 (40% top)
    "4x6_hc": (4.0, 6.0, 600, 0.75, 0.04, "vn_passport_2d"),
    # Ảnh nộp Cổng Dịch vụ công / hộ chiếu online VN: giống 4x6_hc nhưng tự giới hạn <= 500 KB
    "4x6_online": (4.0, 6.0, 600, 0.75, 0.04, "vn_passport_online"),
    # EU / Schengen / Korea / Australia Visa / Japan Passport: 35x45 mm @ 600 DPI (827x1063 px)
    "3.5x4.5": (3.5, 4.5, 600, 34.5 / 45.0, 3.0 / 45.0, "head_ratio"),
    # China Visa: 33x48 mm @ 600 DPI (780x1134 px), head 28-33 mm, top margin 3-5 mm
    "3.3x4.8": (3.3, 4.8, 600, 31.0 / 48.0, 4.0 / 48.0, "cn_visa"),
    # Japan Visa: 45x45 mm @ 600 DPI (1063x1063 px), head 32-36 mm, top margin 2-6 mm
    "4.5x4.5": (4.5, 4.5, 600, 34.0 / 45.0, 4.0 / 45.0, "jp_visa"),
    # US Visa (travel.state.gov + Visafoto): 2x2 in @ 300 DPI (600x600 px), head 1.29 in (64.5%), eyes 1.18 in from bottom (59%)
    "5x5": (5.08, 5.08, 300, 1.29 / 2.0, 0.08, "us_visa_5x5"),
    # Canada Passport (IRCC + vi.visafoto.com/ca-passport-photo): 50x70 mm @ 600 DPI (1181x1654 px),
    # head 35.0 mm (valid IRCC 31-36 mm), eyes 39.0 mm from bottom (55.7%), <= 4 MB
    "5x7_ca": (5.0, 7.0, 600, 35.0 / 70.0, 0.14, "ca_passport_5x7"),
}

SIZE_ALIASES: Dict[str, str] = {
    # VN Passport 4x6_hc
    "4x6_hc": "4x6_hc",
    "4x6hc": "4x6_hc",
    "4x6_hochieu": "4x6_hc",
    "4x6hochieu": "4x6_hc",
    "hochieu": "4x6_hc",
    "hochieu_vn": "4x6_hc",
    "hochieuvn": "4x6_hc",
    "vn_passport": "4x6_hc",
    "passport_vn": "4x6_hc",
    # VN Online Public Service Portal (<= 500 KB)
    "4x6_online": "4x6_online",
    "4x6online": "4x6_online",
    "dvc": "4x6_online",
    "dichvucong": "4x6_online",
    "hochieu_online": "4x6_online",
    "vn_passport_online": "4x6_online",
    # ICAO 35x45 mm (EU / Schengen / Korea / Australia / Japan Passport)
    "3.5x4.5": "3.5x4.5",
    "35x45": "3.5x4.5",
    "35x45mm": "3.5x4.5",
    "visa_eu": "3.5x4.5",
    "schengen": "3.5x4.5",
    "eu_visa": "3.5x4.5",
    "visa_han": "3.5x4.5",
    "visa_hanquoc": "3.5x4.5",
    "kr_visa": "3.5x4.5",
    "korea_visa": "3.5x4.5",
    "visa_uc": "3.5x4.5",
    "au_visa": "3.5x4.5",
    "australia_visa": "3.5x4.5",
    "hochieu_nhat": "3.5x4.5",
    "jp_passport": "3.5x4.5",
    "japan_passport": "3.5x4.5",
    # China Visa 33x48 mm
    "3.3x4.8": "3.3x4.8",
    "33x48": "3.3x4.8",
    "33x48mm": "3.3x4.8",
    "visa_tq": "3.3x4.8",
    "visa_trungquoc": "3.3x4.8",
    "cn_visa": "3.3x4.8",
    "china_visa": "3.3x4.8",
    # Japan Visa 45x45 mm
    "4.5x4.5": "4.5x4.5",
    "45x45": "4.5x4.5",
    "45x45mm": "4.5x4.5",
    "visa_nhat": "4.5x4.5",
    "visa_jp": "4.5x4.5",
    "jp_visa": "4.5x4.5",
    "japan_visa": "4.5x4.5",
    # US Visa 5x5 (2x2 in)
    "5x5": "5x5",
    "2x2": "5x5",
    "us_visa": "5x5",
    "visa_my": "5x5",
    "5x5_us": "5x5",
    # Canada Passport 50x70 mm
    "5x7_ca": "5x7_ca",
    "5x7ca": "5x7_ca",
    "50x70": "5x7_ca",
    "50x70mm": "5x7_ca",
    "50x70_ca": "5x7_ca",
    "hochieu_ca": "5x7_ca",
    "hochieuca": "5x7_ca",
    "hochieu_canada": "5x7_ca",
    "canada_passport": "5x7_ca",
    "ca_passport": "5x7_ca",
    "passport_ca": "5x7_ca",
    "passport_canada": "5x7_ca",
}

US_VISA_MAX_BYTES = 238_000  # Safe margin under DS-160 / DV 240 KB limit (both SI 240kB & IEC 240KiB)
CA_PASSPORT_MAX_BYTES = 4_000_000  # Safe margin under Visafoto / IRCC 4096 KB limit
VN_ONLINE_MAX_BYTES = 495_000  # Safe margin under 500 KB limit for Cổng Dịch vụ công VN

WHITE_BACKDROP_MODES = {
    "vn_passport_2d",
    "vn_passport_online",
    "us_visa_5x5",
    "ca_passport_5x7",
    "cn_visa",
    "jp_visa",
}


def requires_white_backdrop(spec: dict) -> bool:
    """Return True if the preset requires a pure white (#ffffff) studio backdrop."""
    return spec["framing_mode"] in WHITE_BACKDROP_MODES or spec["label"] == "3.5x4.5"


def white_backdrop_warning(spec: dict, backdrop_rgb: List[int]) -> str:
    """Tailored Vietnamese warning message when a white-backdrop preset receives a colored backdrop."""
    lbl = spec["label"]
    if lbl == "4x6_hc":
        return (
            f"Phông nền ảnh gốc là RGB {backdrop_rgb} (không phải nền trắng #ffffff). "
            "Hộ chiếu Việt Nam yêu cầu phông nền trắng tinh #ffffff — nên chạy lại GĐ1 với phông trắng."
        )
    if lbl == "4x6_online":
        return (
            f"Phông nền ảnh gốc là RGB {backdrop_rgb} (không phải nền trắng #ffffff). "
            "Ảnh Hộ chiếu / Dịch vụ công online (4x6_online) yêu cầu phông nền trắng tinh #ffffff."
        )
    if lbl == "5x5":
        return (
            f"Phông nền ảnh gốc là RGB {backdrop_rgb} (không phải nền trắng #ffffff). "
            "Visa Mỹ 5x5 yêu cầu nền trắng #ffffff và không đeo kính."
        )
    if lbl == "5x7_ca":
        return (
            f"Phông nền ảnh gốc là RGB {backdrop_rgb} (không phải nền trắng #ffffff). "
            "Hộ chiếu Canada 5x7 yêu cầu phông nền trắng tinh #ffffff và ưu tiên áo tối màu/trung tính."
        )
    if lbl == "3.5x4.5":
        return (
            f"Phông nền ảnh gốc là RGB {backdrop_rgb} (không phải nền trắng #ffffff). "
            "Visa Châu Âu / Schengen / Hàn Quốc / Úc / Hộ chiếu Nhật (3.5x4.5) yêu cầu phông trắng #ffffff."
        )
    if lbl == "3.3x4.8":
        return (
            f"Phông nền ảnh gốc là RGB {backdrop_rgb} (không phải nền trắng #ffffff). "
            "Visa Trung Quốc (3.3x4.8) yêu cầu phông nền trắng tinh #ffffff."
        )
    if lbl == "4.5x4.5":
        return (
            f"Phông nền ảnh gốc là RGB {backdrop_rgb} (không phải nền trắng #ffffff). "
            "Visa Nhật Bản (4.5x4.5) yêu cầu phông nền trắng tinh #ffffff."
        )
    return (
        f"Phông nền ảnh gốc là RGB {backdrop_rgb} (không phải nền trắng #ffffff). "
        f"Cỡ {lbl} yêu cầu phông nền trắng tinh #ffffff."
    )


def max_bytes_for_spec(spec: dict) -> Optional[int]:
    """Return optional output file-size ceiling in bytes for a size spec."""
    mode = spec["framing_mode"]
    if mode == "us_visa_5x5":
        return US_VISA_MAX_BYTES
    if mode == "ca_passport_5x7":
        return CA_PASSPORT_MAX_BYTES
    if mode == "vn_passport_online":
        return VN_ONLINE_MAX_BYTES
    return None


def parse_size_spec(token: str, dpi_override: Optional[int] = None) -> dict:
    clean = token.strip().lower().replace("cm", "").replace("×", "x").replace(" ", "")
    if clean in SIZE_ALIASES:
        clean = SIZE_ALIASES[clean]

    if clean in PRESET_SIZES:
        w_cm, h_cm, default_dpi, def_head, def_top, framing_mode = PRESET_SIZES[clean]
        dpi = dpi_override if dpi_override else default_dpi
        label = clean
    else:
        m = re.fullmatch(r"(\d+(?:\.\d+)?)x(\d+(?:\.\d+)?)", clean)
        if not m:
            valid = ", ".join(PRESET_SIZES.keys())
            raise ValueError(
                f"Invalid size '{token}'. Use presets ({valid}) or custom RxC in cm."
            )
        w_cm = float(m.group(1))
        h_cm = float(m.group(2))
        if w_cm <= 0 or h_cm <= 0:
            raise ValueError(f"Size dimensions must be positive: '{token}'")
        dpi = dpi_override if dpi_override else 600
        def_head = 0.56
        def_top = 0.11
        framing_mode = "head_ratio"
        label = clean

    w_px = round(w_cm / 2.54 * dpi)
    h_px = round(h_cm / 2.54 * dpi)
    return {
        "label": label,
        "width_cm": w_cm,
        "height_cm": h_cm,
        "dpi": dpi,
        "width_px": w_px,
        "height_px": h_px,
        "default_head_ratio": def_head,
        "default_top_margin": def_top,
        "framing_mode": framing_mode,
    }


def get_size_variants(spec: dict) -> List[dict]:
    """
    Return the 3 framing variants for a size (used by --mode preview and --variant 1|2|3).
    """
    lbl = spec["label"]
    if lbl in ("4x6_hc", "4x6_online"):
        return [
            {"id": 1, "name": "1. 75% (Mặc định)", "face_area": 0.75, "eye_ratio_top": 0.40},
            {"id": 2, "name": "2. 70%", "face_area": 0.70, "eye_ratio_top": 0.40},
            {"id": 3, "name": "3. 65%", "face_area": 0.65, "eye_ratio_top": 0.40},
        ]
    if lbl == "5x5":
        h_def = 1.29 / 2.0  # 0.645
        h_minus = round(h_def * 0.90, 4)  # 0.5805 (1.16 in)
        h_plus = min(round(h_def * 1.10, 4), 0.685)  # 0.685 (1.37 in)
        eye_bot = 1.18 / 2.0  # 0.590
        return [
            {
                "id": 1,
                "name": "1. Mặc định 1.29in (64.5%)",
                "head_ratio": h_def,
                "eye_from_bottom": eye_bot,
            },
            {
                "id": 2,
                "name": f"2. -10% {h_minus*2.0:.2f}in ({h_minus*100:.1f}%)",
                "head_ratio": h_minus,
                "eye_from_bottom": eye_bot,
            },
            {
                "id": 3,
                "name": f"3. +10% {h_plus*2.0:.2f}in ({h_plus*100:.1f}%)",
                "head_ratio": h_plus,
                "eye_from_bottom": eye_bot,
            },
        ]
    if lbl == "3.5x4.5":
        h_def_mm = 34.5
        h_minus_mm = max(round(h_def_mm * 0.90, 1), 32.0)
        h_plus_mm = min(round(h_def_mm * 1.10, 1), 36.0)
        return [
            {
                "id": 1,
                "name": "1. Mặc định 34.5mm (76.7%)",
                "head_ratio": h_def_mm / 45.0,
                "top_margin": 3.0 / 45.0,
            },
            {
                "id": 2,
                "name": f"2. -10% {h_minus_mm:.1f}mm ({h_minus_mm/45.0*100:.1f}%)",
                "head_ratio": h_minus_mm / 45.0,
                "top_margin": 3.8 / 45.0,
            },
            {
                "id": 3,
                "name": f"3. +10% {h_plus_mm:.1f}mm ({h_plus_mm/45.0*100:.1f}%)",
                "head_ratio": h_plus_mm / 45.0,
                "top_margin": 2.5 / 45.0,
            },
        ]
    if lbl == "3.3x4.8":
        return [
            {
                "id": 1,
                "name": "1. Mặc định 31.0mm (64.6%)",
                "head_ratio": 31.0 / 48.0,
                "top_margin": 4.0 / 48.0,
            },
            {
                "id": 2,
                "name": "2. Thoáng 28.5mm (59.4%)",
                "head_ratio": 28.5 / 48.0,
                "top_margin": 4.8 / 48.0,
            },
            {
                "id": 3,
                "name": "3. Cận 33.0mm (68.8%)",
                "head_ratio": 33.0 / 48.0,
                "top_margin": 3.2 / 48.0,
            },
        ]
    if lbl == "4.5x4.5":
        return [
            {
                "id": 1,
                "name": "1. Mặc định 34.0mm (75.6%)",
                "head_ratio": 34.0 / 45.0,
                "top_margin": 4.0 / 45.0,
            },
            {
                "id": 2,
                "name": "2. Thoáng 32.0mm (71.1%)",
                "head_ratio": 32.0 / 45.0,
                "top_margin": 5.0 / 45.0,
            },
            {
                "id": 3,
                "name": "3. Cận 36.0mm (80.0%)",
                "head_ratio": 36.0 / 45.0,
                "top_margin": 3.0 / 45.0,
            },
        ]
    if lbl == "5x7_ca":
        eye_bot = 39.0 / 70.0
        return [
            {
                "id": 1,
                "name": "1. Mặc định 35.0mm (50.0%)",
                "head_ratio": 35.0 / 70.0,
                "eye_from_bottom": eye_bot,
            },
            {
                "id": 2,
                "name": "2. Thoáng 32.5mm (46.4%)",
                "head_ratio": 32.5 / 70.0,
                "eye_from_bottom": eye_bot,
            },
            {
                "id": 3,
                "name": "3. Cận 36.0mm (51.4%)",
                "head_ratio": 36.0 / 70.0,
                "eye_from_bottom": eye_bot,
            },
        ]

    base_h = spec["default_head_ratio"]
    base_t = spec["default_top_margin"]
    h_minus = round(base_h * 0.90, 4)
    h_plus = min(0.84, round(base_h * 1.10, 4))
    t_minus = min(0.20, round(base_t + 0.015, 4))
    t_plus = max(0.05, round(base_t - 0.015, 4))
    return [
        {
            "id": 1,
            "name": f"1. Mặc định ({round(base_h*100)}%)",
            "head_ratio": base_h,
            "top_margin": base_t,
        },
        {
            "id": 2,
            "name": f"2. -10% ({h_minus*100:.1f}%)",
            "head_ratio": h_minus,
            "top_margin": t_minus,
        },
        {
            "id": 3,
            "name": f"3. +10% ({h_plus*100:.1f}%)",
            "head_ratio": h_plus,
            "top_margin": t_plus,
        },
    ]


def parse_point(pt_str: str) -> Tuple[float, float]:
    parts = [float(x.strip()) for x in pt_str.split(",")]
    if len(parts) != 2:
        raise ValueError(f"Expected x,y pair, got: '{pt_str}'")
    return (parts[0], parts[1])


def normalize_face_area_arg(val: Optional[float]) -> Optional[float]:
    if val is None:
        return None
    if val > 1.0:
        val = val / 100.0
    if not (0.30 <= val <= 0.92):
        raise ValueError(f"--face-area must be between 0.30 and 0.92 (or 30..92%), got {val}")
    return float(val)
