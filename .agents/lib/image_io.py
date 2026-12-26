"""
Module dùng chung cho các script xử lý ảnh trong dự án IDPhoto_Engine (.agents/lib/image_io.py):
- Chuẩn hóa UTF-8 cho stdout/stderr trên Windows CMD/PowerShell & luôn ưu tiên `.venv` của dự án.
- Lọc file/thư mục ẩn và file rác hệ thống (macOS `._*`, `.DS_Store`, Windows `Thumbs.db`, `desktop.ini`).
- Đọc thống nhất mọi định dạng ảnh (.psd, .psb, .heic, .heif, .tif, .tiff, .png, .jpg, .jpeg, .jfif, .webp, .bmp, .gif)
  kèm EXIF orientation, DPI gốc, ICC profile thực và chuẩn hóa sang sRGB qua `color_srgb.py`.
- Tiện ích chung: đọc header ảnh nhanh (`inspect_image_header`), quét thư mục đệ quy an toàn
  (`collect_images_recursive`), padding mượt dùng chung (`strip_is_uniform_backdrop`, `pad_top_smooth`,
  `pad_sides_smooth`, `pad_borders_smooth`), và tạo đường dẫn ngang hàng chống ghi đè.

Lưu ý: Top-level chỉ import thư viện chuẩn Python để các script gọi `ensure_venv()` an toàn
trước khi nạp Pillow / psd-tools / pillow-heif / numpy.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from PIL import Image

_LIB_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT = _LIB_DIR.parents[1]
if str(_LIB_DIR) not in sys.path:
    sys.path.insert(0, str(_LIB_DIR))

STAGING_DIR_NAME = ".tmp_staging"

DPI_DEFAULT = 300
CM_PER_INCH = 2.54
ORIENTATION_TAG = 274  # EXIF Orientation (0x0112)

SYSTEM_JUNK_NAMES = {
    ".ds_store",
    "thumbs.db",
    "desktop.ini",
    "icon\r",
}

PSD_EXTS = {".psd", ".psb"}
HEIF_EXTS = {".heic", ".heif"}
SUPPORTED_EXTS = {
    ".psd",
    ".psb",
    ".jpg",
    ".jpeg",
    ".jfif",
    ".png",
    ".tif",
    ".tiff",
    ".webp",
    ".bmp",
    ".gif",
    ".heic",
    ".heif",
}

_BACKENDS_INITIALIZED = False
_HEIF_INITIALIZED = False
_PSD_INITIALIZED = False
HEIF_AVAILABLE = False
PSD_AVAILABLE = False

_PIL_IMAGE: Any = None
_PIL_IMAGE_OPS: Any = None
_PSD_IMAGE: Any = None
_PSD_RESOURCE: Any = None
_COLOR_SRGB: Any = None


def configure_utf8_io() -> None:
    """Đảm bảo in tiếng Việt có dấu không lỗi UnicodeEncodeError trên Windows CMD/PowerShell."""
    for stream in (sys.stdout, sys.stderr):
        try:
            if hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def ensure_venv(script_path: Path | str, project_root: Path | None = None) -> None:
    """
    Luôn ưu tiên chạy bằng `.venv` của dự án nếu tồn tại (tránh trường hợp Python hệ thống
    có Pillow nhưng thiếu psd-tools / pillow-heif / numpy).
    Nếu chưa có `.venv`, vẫn cho chạy nếu Pillow đã sẵn sàng; ngược lại in hướng dẫn cài đặt.
    """
    configure_utf8_io()
    script_resolved = Path(script_path).resolve()
    if project_root is None:
        # .agents/lib/image_io.py -> gốc dự án là 2 cấp phía trên (.agents -> root)
        project_root = Path(__file__).resolve().parents[2]
    else:
        project_root = Path(project_root).resolve()

    venv_dir = (project_root / ".venv").resolve()
    candidates = [
        venv_dir / "bin" / "python",
        venv_dir / "Scripts" / "python.exe",
    ]
    in_project_venv = os.path.normcase(str(Path(sys.prefix).resolve())) == os.path.normcase(
        str(venv_dir)
    )

    if not in_project_venv:
        for venv_python in candidates:
            if venv_python.exists():
                if os.name == "nt":
                    env = os.environ.copy()
                    env.setdefault("PYTHONUTF8", "1")
                    raise SystemExit(
                        subprocess.call(
                            [str(venv_python), str(script_resolved), *sys.argv[1:]],
                            env=env,
                        )
                    )
                os.execv(
                    str(venv_python),
                    [str(venv_python), str(script_resolved), *sys.argv[1:]],
                )

    try:
        import PIL  # noqa: F401
        return
    except ImportError:
        pass

    req_path = project_root / "requirements.txt"
    if os.name == "nt":
        hint = (
            f"Hãy chạy lệnh sau để cài đặt môi trường ảo:\n"
            f'  python -m venv "{venv_dir}"\n'
            f'  "{venv_dir / "Scripts" / "pip.exe"}" install -r "{req_path}"'
        )
    else:
        hint = (
            f"Hãy chạy lệnh sau để cài đặt môi trường ảo:\n"
            f'  python3 -m venv "{venv_dir}"\n'
            f'  "{venv_dir / "bin" / "pip"}" install -r "{req_path}"'
        )
    print(f"[LỖI] Thiếu thư viện Python (Pillow, psd-tools, pillow-heif, numpy).\n{hint}", file=sys.stderr)
    sys.exit(1)


def _ensure_heif_backend() -> bool:
    """Lazy-import `pillow_heif` chỉ khi thực sự gặp file `.heic/.heif`."""
    global _HEIF_INITIALIZED, HEIF_AVAILABLE
    if _HEIF_INITIALIZED:
        return HEIF_AVAILABLE
    try:
        import pillow_heif  # type: ignore

        pillow_heif.register_heif_opener()
        HEIF_AVAILABLE = True
    except Exception:
        HEIF_AVAILABLE = False
    _HEIF_INITIALIZED = True
    return HEIF_AVAILABLE


def _ensure_psd_backend() -> bool:
    """Lazy-import `psd_tools` chỉ khi thực sự gặp file `.psd/.psb`."""
    global _PSD_INITIALIZED, PSD_AVAILABLE, _PSD_IMAGE, _PSD_RESOURCE
    if _PSD_INITIALIZED:
        return PSD_AVAILABLE
    try:
        from psd_tools import PSDImage
        from psd_tools.constants import Resource

        _PSD_IMAGE = PSDImage
        _PSD_RESOURCE = Resource
        PSD_AVAILABLE = True
    except Exception:
        _PSD_IMAGE = None
        _PSD_RESOURCE = None
        PSD_AVAILABLE = False
    _PSD_INITIALIZED = True
    return PSD_AVAILABLE


def init_image_backends() -> None:
    """
    Khởi tạo nhẹ Pillow (tắt giới hạn DecompressionBomb cho ảnh độ phân giải lớn)
    và nạp `color_srgb`. KHÔNG nạp sẵn `pillow-heif` hay `psd-tools` để giữ startup nhanh.
    """
    global _BACKENDS_INITIALIZED, _PIL_IMAGE, _PIL_IMAGE_OPS, _COLOR_SRGB
    if _BACKENDS_INITIALIZED:
        return

    from PIL import Image as PilImage, ImageOps

    PilImage.MAX_IMAGE_PIXELS = None
    _PIL_IMAGE = PilImage
    _PIL_IMAGE_OPS = ImageOps

    import color_srgb as color_srgb_mod

    _COLOR_SRGB = color_srgb_mod
    _BACKENDS_INITIALIZED = True


def is_ignored_entry(name: str) -> bool:
    """
    Bỏ qua mọi file/thư mục ẩn (`.` / AppleDouble `._*`) và file rác hệ thống
    (`.DS_Store`, `Thumbs.db`, `desktop.ini`).
    """
    if not name or name.startswith("."):
        return True
    return name.lower() in SYSTEM_JUNK_NAMES


def collect_images_recursive(input_path: Path) -> list[Path]:
    """
    Thu thập danh sách ảnh hợp lệ từ 1 file đơn hoặc quét đệ quy 1 thư mục,
    tự động bỏ qua cả thư mục ẩn lẫn file rác hệ thống (`.*`, `._*`, `Thumbs.db`, `desktop.ini`, `.DS_Store`).
    """
    input_path = Path(input_path)
    if input_path.is_file():
        if is_ignored_entry(input_path.name):
            raise ValueError(f"File đầu vào là file ẩn/rác hệ thống: {input_path.name}")
        if input_path.suffix.lower() not in SUPPORTED_EXTS:
            raise ValueError(f"Định dạng file không được hỗ trợ: {input_path.suffix}")
        return [input_path]

    if input_path.is_dir():
        files: list[Path] = []
        for dirpath, dirnames, filenames in os.walk(input_path):
            # Lọc thư mục ẩn ngay tại chỗ để os.walk không chui vào (vd .Spotlight-V100, .git, .Trashes)
            dirnames[:] = sorted(d for d in dirnames if not is_ignored_entry(d))
            base = Path(dirpath)
            for fname in sorted(filenames):
                if is_ignored_entry(fname):
                    continue
                p = base / fname
                if p.suffix.lower() in SUPPORTED_EXTS and p.is_file():
                    files.append(p)
        if not files:
            raise ValueError(f"Không tìm thấy ảnh hợp lệ trong thư mục: {input_path}")
        return files

    raise FileNotFoundError(f"Đường dẫn đầu vào không tồn tại: {input_path}")


def resolve_non_overwriting_path(target_path: Path) -> Path:
    """Trả về `target_path` nếu chưa tồn tại, ngược lại tự tăng hậu tố `_2`, `_3`, ... trước đuôi file."""
    if not target_path.exists():
        return target_path
    idx = 2
    while True:
        candidate = target_path.with_name(f"{target_path.stem}_{idx}{target_path.suffix}")
        if not candidate.exists():
            return candidate
        idx += 1


def resolve_sibling_output_dir(input_path: Path, suffix: str) -> Path:
    """
    Tạo đường dẫn thư mục đích ngang hàng `<tengoc>_<suffix>` (cùng thư mục cha với nguồn).
    Nếu đã tồn tại thì tự động tăng hậu tố `_2`, `_3`, ... để không bao giờ ghi đè lần chạy trước.
    """
    base_name = input_path.name if input_path.is_dir() else input_path.stem
    parent_dir = input_path.parent
    prefix = f"{base_name}_{suffix}"

    candidate = parent_dir / prefix
    counter = 2
    while candidate.exists():
        candidate = parent_dir / f"{prefix}_{counter}"
        counter += 1
    return candidate


def resolve_sibling_output_file(input_path: Path, suffix: str, ext: str = ".jpg") -> Path:
    """
    Tạo đường dẫn file đích ngang hàng `<tengoc>_<suffix>.jpg` (cùng thư mục cha với nguồn).
    Nếu đã tồn tại thì tự động tăng hậu tố `_2`, `_3`, ... trước phần mở rộng để không ghi đè.
    """
    base_name = input_path.name if input_path.is_dir() else input_path.stem
    parent_dir = input_path.parent
    prefix = f"{base_name}_{suffix}"
    return resolve_non_overwriting_path(parent_dir / f"{prefix}{ext}")


def valid_dpi(raw_dpi: Any, default: tuple[int, int] = (DPI_DEFAULT, DPI_DEFAULT)) -> tuple[int, int]:
    """Chuẩn hóa tuple DPI hợp lệ; nếu thiếu hoặc bất thường thì dùng mặc định 300 DPI."""
    if isinstance(raw_dpi, (tuple, list)) and len(raw_dpi) >= 2:
        try:
            dx = float(raw_dpi[0])
            dy = float(raw_dpi[1])
            if 1.0 <= dx <= 10000.0 and 1.0 <= dy <= 10000.0:
                return (max(1, round(dx)), max(1, round(dy)))
        except (TypeError, ValueError):
            pass
    return default


def parse_exact_dpi(raw_dpi: Any) -> tuple[float, float] | None:
    """Trả về `(dpi_x, dpi_y)` float nếu metadata DPI hợp lệ, ngược lại trả về `None`."""
    if isinstance(raw_dpi, (tuple, list)) and len(raw_dpi) >= 2:
        try:
            dx = float(raw_dpi[0])
            dy = float(raw_dpi[1])
            if 10.0 <= dx <= 10000.0 and 10.0 <= dy <= 10000.0:
                return (dx, dy)
        except (TypeError, ValueError):
            pass
    return None


def sanitize_exif(exif_obj: Any) -> bytes | None:
    """Giữ lại EXIF gốc nhưng đặt Orientation = 1 vì pixel đã được xoay đúng chiều."""
    if not exif_obj:
        return None
    try:
        if ORIENTATION_TAG in exif_obj:
            exif_obj[ORIENTATION_TAG] = 1
        data = exif_obj.tobytes()
        # JPEG APP1 segment giới hạn 65533 bytes (bao gồm header Exif\x00\x00)
        if data and len(data) <= 65000:
            return data
    except Exception:
        return None
    return None


def _extract_psd_dpi_exact(psd: Any) -> tuple[float, float] | None:
    if _PSD_RESOURCE is None:
        return None
    try:
        res_info = psd.image_resources.get_data(_PSD_RESOURCE.RESOLUTION_INFO)
        if res_info is not None:
            dx = res_info.horizontal / 65536.0
            dy = res_info.vertical / 65536.0
            return parse_exact_dpi((dx, dy))
    except Exception:
        pass
    return None


def _extract_psd_exif(psd: Any) -> bytes | None:
    if _PSD_RESOURCE is None or _PIL_IMAGE is None:
        return None
    for res_id in (_PSD_RESOURCE.EXIF_DATA_1, _PSD_RESOURCE.EXIF_DATA_3):
        try:
            raw = psd.image_resources.get_data(res_id)
            if isinstance(raw, (bytes, bytearray)) and raw:
                exif = _PIL_IMAGE.Exif()
                exif.load(bytes(raw))
                cleaned = sanitize_exif(exif)
                if cleaned:
                    return cleaned
        except Exception:
            continue
    return None


def _extract_psd_icc(psd: Any) -> bytes | None:
    if _PSD_RESOURCE is None:
        return None
    try:
        raw_icc = psd.image_resources.get_data(_PSD_RESOURCE.ICC_PROFILE)
        if isinstance(raw_icc, (bytes, bytearray)) and raw_icc:
            return bytes(raw_icc)
    except Exception:
        pass
    return None


def inspect_image_header(
    path: Path,
) -> tuple[int, int, tuple[float, float] | None, int]:
    """
    Đọc header ảnh KHÔNG giải mã pixel (hỗ trợ cả PSD/PSB & HEIC/HEIF qua lazy-import):
    - PSD/PSB: đọc kích thước và `RESOLUTION_INFO` (chia đúng fixed-point `65536.0`).
    - Ảnh khác: đọc kích thước, metadata DPI và EXIF Orientation (hoán vị W/H & DPI nếu orientation 5..8).
    Trả về `(width_px, height_px, exact_dpi_or_none, orientation)`.
    """
    init_image_backends()
    ext = path.suffix.lower()
    if ext in PSD_EXTS:
        if not _ensure_psd_backend() or _PSD_IMAGE is None:
            raise RuntimeError(
                "Thiếu thư viện 'psd-tools' để đọc file PSD/PSB. "
                "Hãy chạy bằng .venv của dự án hoặc cài đặt requirements.txt."
            )
        psd = _PSD_IMAGE.open(path)
        exact_dpi = _extract_psd_dpi_exact(psd)
        return int(psd.width), int(psd.height), exact_dpi, 1

    if ext in HEIF_EXTS and not _ensure_heif_backend():
        raise RuntimeError(
            "Thiếu thư viện 'pillow-heif' để đọc file HEIC/HEIF. "
            "Hãy chạy bằng .venv của dự án hoặc cài đặt: pip install pillow-heif (hoặc pip install -r requirements.txt)."
        )

    with _PIL_IMAGE.open(path) as opened:
        try:
            opened.seek(0)
        except Exception:
            pass
        w_px, h_px = opened.size
        exact_dpi = parse_exact_dpi(opened.info.get("dpi"))
        orientation = 1
        try:
            exif_obj = opened.getexif()
            if exif_obj:
                orientation = int(exif_obj.get(ORIENTATION_TAG, 1) or 1)
        except Exception:
            orientation = 1
        if orientation in (5, 6, 7, 8):
            w_px, h_px = h_px, w_px
            if exact_dpi is not None:
                exact_dpi = (exact_dpi[1], exact_dpi[0])
        return int(w_px), int(h_px), exact_dpi, orientation


def load_image_raw_with_meta(
    path: Path,
    include_exif: bool = False,
) -> tuple["Image.Image", bytes | None, tuple[int, int], bytes | None]:
    """
    Đọc ảnh (bao gồm PSD/PSB/HEIC/TIFF/PNG/JPG...) chưa chuyển đổi màu,
    đã áp dụng EXIF orientation.
    Mặc định `include_exif=False` để bỏ qua bước parse/serialize EXIF không cần thiết.
    Trả về `(pil_img, icc_bytes, dpi_tuple, exif_bytes)`.
    """
    init_image_backends()

    ext = path.suffix.lower()
    if ext in PSD_EXTS:
        if not _ensure_psd_backend() or _PSD_IMAGE is None:
            raise RuntimeError(
                "Thiếu thư viện 'psd-tools' để đọc file PSD/PSB. "
                "Hãy chạy bằng .venv của dự án hoặc cài đặt requirements.txt."
            )

        psd = _PSD_IMAGE.open(path)
        exact_dpi = _extract_psd_dpi_exact(psd)
        dpi = valid_dpi(exact_dpi)
        exif_bytes = _extract_psd_exif(psd) if include_exif else None
        icc_bytes = _extract_psd_icc(psd)
        img = psd.composite(apply_icc=False)
        if img is None:
            raise ValueError("Không thể trích xuất dữ liệu ảnh từ file PSD/PSB.")
        return img, icc_bytes, dpi, exif_bytes

    if ext in HEIF_EXTS and not _ensure_heif_backend():
        raise RuntimeError(
            "Thiếu thư viện 'pillow-heif' để đọc file HEIC/HEIF. "
            "Hãy chạy bằng .venv của dự án hoặc cài đặt: pip install pillow-heif (hoặc pip install -r requirements.txt)."
        )

    with _PIL_IMAGE.open(path) as opened:
        try:
            opened.seek(0)
        except Exception:
            pass
        dpi = valid_dpi(opened.info.get("dpi"))
        icc_bytes = _COLOR_SRGB.extract_icc_profile(opened)

        exif_obj = None
        orientation = 1
        try:
            exif_obj = opened.getexif()
            if exif_obj:
                orientation = int(exif_obj.get(ORIENTATION_TAG, 1) or 1)
        except Exception:
            exif_obj = None

        img = _PIL_IMAGE_OPS.exif_transpose(opened)
        img.load()
        if orientation in (5, 6, 7, 8):
            dpi = (dpi[1], dpi[0])
        exif_bytes = sanitize_exif(exif_obj) if include_exif else None
        return img.copy(), icc_bytes, dpi, exif_bytes


def load_image_srgb(path: Path) -> tuple["Image.Image", str | None]:
    """
    Đọc bất kỳ ảnh hỗ trợ nào (kể cả PSD/PSB/HEIC), áp dụng EXIF orientation và
    chuẩn hóa về sRGB (RGB 8-bit) qua `color_srgb.py` (ghép nền trắng cho alpha).
    """
    img, icc_bytes, _, _ = load_image_raw_with_meta(path, include_exif=False)
    return _COLOR_SRGB.convert_to_srgb_rgb(img, icc_bytes=icc_bytes, alpha_bg_color=_COLOR_SRGB.WHITE)


def strip_is_uniform_backdrop(strip: Any, ref_color: Any) -> bool:
    """Kiểm tra một dải pixel biên có phải phông studio đồng nhất quanh `ref_color` không."""
    import numpy as np

    if strip.size == 0:
        return False
    arr = strip.astype(np.float32)
    std_max = float(np.max(np.std(arr, axis=(0, 1))))
    diff = np.linalg.norm(arr - ref_color[None, None, :], axis=2)
    p98_diff = float(np.percentile(diff, 98))
    return std_max <= 18.0 and p98_diff <= 32.0


def _smooth_1d_profile(profile: Any, kernel: int) -> Any:
    import numpy as np

    pad_k = kernel // 2
    padded = np.pad(profile, ((pad_k, pad_k), (0, 0)), mode="edge")
    cumsum = np.cumsum(np.vstack([np.zeros((1, 3), dtype=np.float32), padded]), axis=0)
    return (cumsum[kernel:] - cumsum[:-kernel]) / float(kernel)


def pad_top_smooth(img: "Image.Image", pad_top: int) -> "Image.Image":
    """Mở rộng mượt mép trên (fade từ profile mép trên về màu trung bình)."""
    if pad_top <= 0:
        return img
    import numpy as np

    init_image_backends()
    arr = np.asarray(img, dtype=np.uint8)
    h, w, _ = arr.shape
    sample_h = max(4, min(16, h // 40 or 4))
    top_profile = arr[:sample_h, :, :].mean(axis=0, dtype=np.float32)
    kernel = max(5, min(31, (w // 40) | 1))
    smooth_prof = _smooth_1d_profile(top_profile, kernel)
    mean_color = smooth_prof.mean(axis=0, keepdims=True)
    t = np.linspace(0.0, 1.0, pad_top, dtype=np.float32)[:, None, None]
    top_pad = (1.0 - t) * mean_color[None, :, :] + t * smooth_prof[None, :, :]
    top_pad_u8 = np.clip(np.rint(top_pad), 0, 255).astype(np.uint8)
    return _PIL_IMAGE.fromarray(np.vstack([top_pad_u8, arr]), mode="RGB")


def pad_sides_smooth(img: "Image.Image", pad_left: int, pad_right: int) -> "Image.Image":
    """Mở rộng mượt mép trái/phải."""
    if pad_left <= 0 and pad_right <= 0:
        return img
    import numpy as np

    init_image_backends()
    arr = np.asarray(img, dtype=np.uint8)
    h, w, _ = arr.shape
    sample_w = max(4, min(16, w // 40 or 4))

    def build_side(edge_strip: Any, pad_w: int, is_left: bool) -> Any:
        prof = edge_strip.mean(axis=1, dtype=np.float32)
        kernel = max(5, min(31, (h // 40) | 1))
        smooth_prof = _smooth_1d_profile(prof, kernel)
        mean_color = smooth_prof.mean(axis=0, keepdims=True)
        t = (
            np.linspace(0.0, 1.0, pad_w, dtype=np.float32)[None, :, None]
            if is_left
            else np.linspace(1.0, 0.0, pad_w, dtype=np.float32)[None, :, None]
        )
        pad_block = (1.0 - t) * mean_color[:, None, :] + t * smooth_prof[:, None, :]
        return np.clip(np.rint(pad_block), 0, 255).astype(np.uint8)

    parts = []
    if pad_left > 0:
        parts.append(build_side(arr[:, :sample_w, :], pad_left, is_left=True))
    parts.append(arr)
    if pad_right > 0:
        parts.append(build_side(arr[:, w - sample_w :, :], pad_right, is_left=False))
    return _PIL_IMAGE.fromarray(np.hstack(parts), mode="RGB")


def pad_borders_smooth(
    img: "Image.Image",
    pad_left: int = 0,
    pad_top: int = 0,
    pad_right: int = 0,
    pad_bottom: int = 0,
) -> "Image.Image":
    """Mở rộng mượt cả 4 cạnh (top, left/right, và bottom nếu cần)."""
    out = img
    if pad_top > 0:
        out = pad_top_smooth(out, pad_top)
    if pad_left > 0 or pad_right > 0:
        out = pad_sides_smooth(out, pad_left, pad_right)
    if pad_bottom > 0:
        import numpy as np

        init_image_backends()
        arr = np.asarray(out, dtype=np.uint8)
        h, w, _ = arr.shape
        sample_h = max(4, min(16, h // 40 or 4))
        bot_profile = arr[h - sample_h :, :, :].mean(axis=0, dtype=np.float32)
        kernel = max(5, min(31, (w // 40) | 1))
        smooth_prof = _smooth_1d_profile(bot_profile, kernel)
        # Mép dưới fade nhẹ theo cột để không lộ đường nối với áo/vai
        mean_color = smooth_prof.mean(axis=0, keepdims=True)
        t = np.linspace(0.0, 0.35, pad_bottom, dtype=np.float32)[:, None, None]
        bot_pad = (1.0 - t) * smooth_prof[None, :, :] + t * mean_color[None, :, :]
        bot_pad_u8 = np.clip(np.rint(bot_pad), 0, 255).astype(np.uint8)
        out = _PIL_IMAGE.fromarray(np.vstack([arr, bot_pad_u8]), mode="RGB")
    return out


def get_staging_root(project_root: Path | None = None) -> Path:
    """Trả về đường dẫn gốc `<project_root>/.tmp_staging` đã resolve."""
    root = _PROJECT_ROOT if project_root is None else Path(project_root).resolve()
    return (root / STAGING_DIR_NAME).resolve()


def _latest_mtime(path: Path) -> float:
    latest = path.stat().st_mtime
    if path.is_dir():
        for dirpath, _, filenames in os.walk(path):
            try:
                latest = max(latest, Path(dirpath).stat().st_mtime)
            except OSError:
                pass
            for fname in filenames:
                try:
                    latest = max(latest, (Path(dirpath) / fname).stat().st_mtime)
                except OSError:
                    pass
    return latest


def cleanup_staging_dir(
    target: Path | str | None = None,
    project_root: Path | None = None,
) -> list[str]:
    """
    Xoá an toàn thư mục/file nằm BẮT BUỘC bên trong `<project_root>/.tmp_staging`.
    - Nếu `target` là `None` hoặc trùng `.tmp_staging`: xoá toàn bộ `.tmp_staging`.
    - Nếu `target` nằm ngoài `.tmp_staging`: ném `ValueError` (chống xoá nhầm).
    """
    staging_root = get_staging_root(project_root)
    if target is None:
        resolved = staging_root
    else:
        raw = Path(target).expanduser()
        if not raw.is_absolute():
            root = _PROJECT_ROOT if project_root is None else Path(project_root).resolve()
            raw = root / raw
        resolved = raw.resolve()

    if resolved != staging_root and not resolved.is_relative_to(staging_root):
        raise ValueError(
            f"Từ chối xoá đường dẫn ngoài '{staging_root}': {resolved}"
        )

    removed: list[str] = []
    if resolved.exists():
        if resolved.is_dir():
            shutil.rmtree(resolved)
        else:
            resolved.unlink()
        removed.append(str(resolved))

    # Nếu vừa xoá 1 job con và `.tmp_staging` đã rỗng thì dọn luôn thư mục cha rỗng
    if resolved != staging_root and staging_root.is_dir():
        try:
            if not any(staging_root.iterdir()):
                staging_root.rmdir()
        except OSError:
            pass

    return removed


def prune_stale_staging(
    max_age_hours: float = 24.0,
    exclude: Path | str | None = None,
    project_root: Path | None = None,
) -> list[str]:
    """
    Tự động dọn các job cũ hơn `max_age_hours` bên trong `<project_root>/.tmp_staging`.
    Bỏ qua đường dẫn `exclude` (thư mục job hiện tại đang chạy).
    """
    if max_age_hours <= 0:
        return []
    staging_root = get_staging_root(project_root)
    if not staging_root.is_dir():
        return []

    exclude_resolved: Path | None = None
    if exclude is not None:
        raw = Path(exclude).expanduser()
        if not raw.is_absolute():
            root = _PROJECT_ROOT if project_root is None else Path(project_root).resolve()
            raw = root / raw
        exclude_resolved = raw.resolve()

    cutoff = time.time() - max_age_hours * 3600.0
    removed: list[str] = []
    for child in sorted(staging_root.iterdir()):
        child_resolved = child.resolve()
        if exclude_resolved is not None and (
            child_resolved == exclude_resolved or exclude_resolved.is_relative_to(child_resolved)
        ):
            continue
        try:
            if _latest_mtime(child_resolved) < cutoff:
                if child_resolved.is_dir():
                    shutil.rmtree(child_resolved)
                else:
                    child_resolved.unlink()
                removed.append(str(child_resolved))
        except OSError:
            continue

    return removed


def plan_directory_outputs(files: list[Path]) -> list[tuple[Path, str]]:
    """
    Lập danh sách tên file xuất `.jpg` trong cùng một thư mục:
    - Không trùng stem (không phân biệt hoa/thường): giữ nguyên `<stem>.jpg`.
    - Trùng stem khác đuôi (vd IMG_001.psd và IMG_001.jpg): thêm hậu tố `_<ext>` (`IMG_001_psd.jpg`).
    """
    stem_groups: dict[str, list[Path]] = defaultdict(list)
    for f in files:
        stem_groups[f.stem.lower()].append(f)

    planned: list[tuple[Path, str]] = []
    used_names: set[str] = set()

    for f in files:
        group = stem_groups[f.stem.lower()]
        if len(group) == 1:
            base = f.stem
        else:
            ext_clean = f.suffix.lstrip(".").lower()
            base = f"{f.stem}_{ext_clean}"

        candidate = f"{base}.jpg"
        counter = 2
        while candidate.lower() in used_names:
            candidate = f"{base}_{counter}.jpg"
            counter += 1

        used_names.add(candidate.lower())
        planned.append((f, candidate))

    return planned
