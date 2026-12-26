"""
Module dùng chung cho chuẩn hóa không gian màu sang sRGB (RGB 8-bit)
và xuất JPEG chuẩn in trong dự án IDPhoto_Engine (.agents/lib/color_srgb.py).

Quy chuẩn áp dụng thống nhất:
- Chuyển đổi bằng ICC profile thực sự với Relative Colorimetric + Black Point Compensation (BPC).
- Fast-path: nếu ảnh đã ở mode RGB 8-bit và mang đúng ICC sRGB chuẩn của pipeline, bỏ qua chuyển đổi lại thừa.
- Ảnh RGB/Grayscale không gắn ICC (untagged): mặc định coi là sRGB, không biến đổi màu thừa, nhúng ICC sRGB khi lưu.
- Ảnh CMYK không gắn ICC: chuyển qua profile CMYK hệ thống (macOS ColorSync / Windows RSWOP) trước khi fallback.
- Ảnh có kênh trong suốt (RGBA, LA, P có transparency): chuyển đổi màu sang sRGB trước rồi ghép nền trắng (#FFFFFF).
- ICC profile gốc hỏng/không tương thích: fallback sang chuyển đổi mặc định kèm thông báo cảnh báo (không dừng lô).
- Mọi file ảnh/sheet JPEG xuất ra bắt buộc nhúng ICC profile sRGB (`SRGB_ICC_BYTES`),
  Baseline JPEG (`progressive=False`), `quality=100`, chroma subsampling 4:4:4 (`subsampling=0`).
"""

from __future__ import annotations

import functools
import io
import os
from pathlib import Path

from PIL import Image, ImageCms

WHITE = (255, 255, 255)
GRAY = (204, 204, 204)  # #CCCCCC (nền print sheet xám trung tính tách bạch mép ảnh thẻ phông trắng)

SRGB_PROFILE = ImageCms.createProfile("sRGB")
SRGB_ICC_BYTES = ImageCms.ImageCmsProfile(SRGB_PROFILE).tobytes()

RENDERING_INTENT = ImageCms.Intent.RELATIVE_COLORIMETRIC
CMS_FLAGS = ImageCms.Flags.BLACKPOINTCOMPENSATION


def _load_generic_cmyk_profile() -> ImageCms.ImageCmsProfile | None:
    """Tìm profile CMYK chuẩn sẵn có trên hệ điều hành (macOS, Windows, Linux)."""
    candidates: list[Path] = [
        Path("/System/Library/ColorSync/Profiles/Generic CMYK Profile.icc"),
    ]
    win_root = os.environ.get("SystemRoot")
    if win_root:
        win_color_dir = Path(win_root) / "System32" / "spool" / "drivers" / "color"
        candidates.extend(
            [
                win_color_dir / "RSWOP.icm",
                win_color_dir / "USWebCoatedSWOP.icc",
            ]
        )
    candidates.extend(
        [
            Path("/usr/share/color/icc/colord/FOGRA39L_coated.icc"),
            Path("/usr/share/color/icc/ghostscript/default_cmyk.icc"),
        ]
    )
    for path in candidates:
        if path.exists():
            try:
                return ImageCms.getOpenProfile(str(path))
            except Exception:
                continue
    return None


GENERIC_CMYK_PROFILE = _load_generic_cmyk_profile()


def extract_icc_profile(img: Image.Image) -> bytes | None:
    """Trích xuất ICC profile bytes từ metadata của ảnh (nếu có)."""
    raw = img.info.get("icc_profile")
    if isinstance(raw, (bytes, bytearray)) and raw:
        return bytes(raw)
    return None


def is_pipeline_srgb_icc(icc_bytes: bytes | None) -> bool:
    """
    Kiểm tra nhanh (O(1), không cần parse ICC) xem bytes có đúng ICC sRGB chuẩn
    do pipeline tạo ra hay không (bỏ qua 12 byte timestamp ở offset [24:36] của ICC header).
    """
    if not icc_bytes or len(icc_bytes) != len(SRGB_ICC_BYTES):
        return False
    return icc_bytes[:24] == SRGB_ICC_BYTES[:24] and icc_bytes[36:] == SRGB_ICC_BYTES[36:]


@functools.lru_cache(maxsize=64)
def _is_standard_srgb_icc_cached(icc_bytes: bytes) -> bool:
    if is_pipeline_srgb_icc(icc_bytes):
        return True
    # Header ICC chuẩn có chữ ký không gian màu ở offset [16:20] là b"RGB "
    if len(icc_bytes) < 128 or icc_bytes[16:20] != b"RGB ":
        return False
    try:
        prof = ImageCms.ImageCmsProfile(io.BytesIO(icc_bytes))
        desc = (ImageCms.getProfileDescription(prof) or "").strip().lower()
        if "srgb" in desc and "linear" not in desc and "p3" not in desc and "adobe" not in desc:
            return True
    except Exception:
        return False
    return False


def is_standard_srgb_icc(icc_bytes: bytes | None) -> bool:
    """
    Kiểm tra nhanh xem ICC profile có phải sRGB chuẩn hay không (bao gồm cả ICC của pipeline,
    Apple ColorSync sRGB, Windows/IEC 61966-2.1 sRGB, máy ảnh / Nano Banana sRGB).
    Có LRU cache theo bytes để tránh parse ICC lặp lại trên folder nhiều ảnh cùng máy ảnh.
    """
    if not icc_bytes:
        return False
    return _is_standard_srgb_icc_cached(bytes(icc_bytes))


def describe_icc_profile(icc_bytes: bytes | None) -> str:
    """Đọc tên mô tả ngắn gọn của ICC profile (chỉ dùng cho log khi cần)."""
    if not icc_bytes:
        return "Untagged (assumed sRGB)"
    if is_pipeline_srgb_icc(icc_bytes):
        return "sRGB"
    try:
        prof = ImageCms.ImageCmsProfile(io.BytesIO(icc_bytes))
        desc = ImageCms.getProfileDescription(prof)
        return (desc or "Unknown ICC").strip()
    except Exception:
        return "Invalid/Unknown ICC"


def normalize_bit_depth(img: Image.Image) -> Image.Image:
    """Chuyển các mode đặc biệt (16-bit, float, palette, 1-bit...) về mode 8-bit chuẩn."""
    mode = img.mode
    if mode in ("RGB", "RGBA", "CMYK", "L", "LA", "LAB"):
        return img
    if mode == "P":
        if "transparency" in img.info:
            return img.convert("RGBA")
        return img.convert("RGB")
    if mode == "PA":
        return img.convert("RGBA")
    if mode == "RGBa":
        return img.convert("RGBA")
    if mode == "La":
        return img.convert("LA")
    if mode == "1":
        return img.convert("L")
    if mode in ("I;16", "I;16B", "I;16L", "I;16N"):
        import numpy as np

        arr = np.asarray(img, dtype=np.float32)
        arr8 = np.clip(np.rint(arr * (255.0 / 65535.0)), 0, 255).astype(np.uint8)
        return Image.fromarray(arr8, mode="L")
    if mode in ("I", "F"):
        import numpy as np

        arr = np.asarray(img, dtype=np.float32)
        lo = float(np.nanmin(arr))
        hi = float(np.nanmax(arr))
        if hi > lo:
            if hi <= 255.0 and lo >= 0.0:
                arr8 = np.clip(np.rint(arr), 0, 255).astype(np.uint8)
            else:
                arr8 = np.clip(np.rint((arr - lo) * (255.0 / (hi - lo))), 0, 255).astype(np.uint8)
            return Image.fromarray(arr8, mode="L")
        return Image.new("L", img.size, 0)
    return img.convert("RGB")


def convert_to_srgb_rgb(
    img: Image.Image,
    icc_bytes: bytes | None = None,
    alpha_bg_color: tuple[int, int, int] = WHITE,
) -> tuple[Image.Image, str | None]:
    """
    Chuyển ảnh về không gian màu sRGB (RGB 8-bit) bằng ICC profile
    (Relative Colorimetric + Black Point Compensation), đồng thời ghép nền trắng (#FFFFFF)
    sau khi chuyển màu nếu ảnh có kênh alpha trong suốt.

    Trả về `(rgb_image, warning_message)`.
    """
    if icc_bytes is None:
        icc_bytes = extract_icc_profile(img)

    img = normalize_bit_depth(img)
    warning: str | None = None

    alpha: Image.Image | None = None
    working = img
    if working.mode == "RGBA":
        alpha = working.getchannel("A")
        working = working.convert("RGB")
    elif working.mode == "LA":
        alpha = working.getchannel("A")
        working = working.convert("L")

    rgb: Image.Image | None = None

    if icc_bytes:
        # Fast-path: bỏ qua profileToProfile nếu ảnh RGB đã mang bất kỳ ICC sRGB chuẩn nào
        if working.mode == "RGB" and is_standard_srgb_icc(icc_bytes):
            rgb = working
        else:
            try:
                in_profile = ImageCms.ImageCmsProfile(io.BytesIO(icc_bytes))
                rgb = ImageCms.profileToProfile(
                    working,
                    in_profile,
                    SRGB_PROFILE,
                    renderingIntent=RENDERING_INTENT,
                    outputMode="RGB",
                    flags=CMS_FLAGS,
                )
            except Exception as exc:
                warning = (
                    f"ICC profile gốc bị lỗi hoặc không tương thích ({exc}), "
                    "đã fallback sang chuyển đổi mặc định."
                )
                rgb = None

    if rgb is None:
        if working.mode == "CMYK":
            if GENERIC_CMYK_PROFILE is not None:
                try:
                    rgb = ImageCms.profileToProfile(
                        working,
                        GENERIC_CMYK_PROFILE,
                        SRGB_PROFILE,
                        renderingIntent=RENDERING_INTENT,
                        outputMode="RGB",
                        flags=CMS_FLAGS,
                    )
                except Exception as exc:
                    fallback_msg = (
                        f"Không thể chuyển CMYK bằng Generic CMYK Profile ({exc}), "
                        "đã fallback convert('RGB')."
                    )
                    warning = f"{warning} | {fallback_msg}" if warning else fallback_msg
                    rgb = working.convert("RGB")
            else:
                fallback_msg = (
                    "Ảnh CMYK không có ICC profile và máy không có Generic CMYK Profile, "
                    "đã fallback convert('RGB')."
                )
                warning = f"{warning} | {fallback_msg}" if warning else fallback_msg
                rgb = working.convert("RGB")
        elif working.mode == "LAB":
            try:
                lab_profile = ImageCms.createProfile("LAB")
                rgb = ImageCms.profileToProfile(
                    working,
                    lab_profile,
                    SRGB_PROFILE,
                    renderingIntent=RENDERING_INTENT,
                    outputMode="RGB",
                    flags=CMS_FLAGS,
                )
            except Exception as exc:
                fallback_msg = f"Không thể chuyển LAB bằng ICC ({exc}), đã fallback convert('RGB')."
                warning = f"{warning} | {fallback_msg}" if warning else fallback_msg
                rgb = working.convert("RGB")
        elif working.mode == "RGB":
            rgb = working
        else:
            rgb = working.convert("RGB")

    if alpha is not None:
        bg = Image.new("RGB", rgb.size, alpha_bg_color)
        bg.paste(rgb, mask=alpha)
        return bg, warning

    return rgb, warning


def save_jpeg_srgb(
    img: Image.Image,
    out_path: Path,
    dpi: tuple[int, int] = (300, 300),
    quality: int = 100,
    exif: bytes | None = None,
    subsampling: int = 0,
) -> None:
    """
    Lưu ảnh JPEG chuẩn in IDPhoto_Engine:
    - Baseline JPEG (`progressive=False`)
    - Chroma subsampling mặc định `0` (4:4:4; staging tạm cho AI có thể truyền `2` = 4:2:0)
    - `quality=100` mặc định (chỉ đổi khi người dùng yêu cầu rõ hoặc file staging tạm)
    - Bắt buộc nhúng ICC profile `sRGB` và metadata `dpi`.
    """
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    save_kwargs: dict = {
        "format": "JPEG",
        "quality": int(quality),
        "subsampling": int(subsampling),
        "progressive": False,
        "dpi": (int(dpi[0]), int(dpi[1])),
        "icc_profile": SRGB_ICC_BYTES,
    }
    if exif:
        save_kwargs["exif"] = exif
    img.save(out_path, **save_kwargs)
