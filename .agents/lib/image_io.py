"""
Module dùng chung cho các script xử lý ảnh trong dự án IDPhoto_Engine (.agents/lib/image_io.py):
- Chuẩn hóa UTF-8 cho stdout/stderr trên Windows CMD/PowerShell & luôn ưu tiên `.venv` của dự án.
- Lọc file/thư mục ẩn và file rác hệ thống (macOS `._*`, `.DS_Store`, Windows `Thumbs.db`, `desktop.ini`).
- Đọc thống nhất mọi định dạng ảnh (.psd, .psb, .heic, .heif, .tif, .tiff, .png, .jpg, .jpeg, .jfif, .webp, .bmp, .gif)
  kèm EXIF orientation, DPI gốc, ICC profile thực và chuẩn hóa sang sRGB qua `color_srgb.py`.
- Tiện ích chung: phân tích kích thước `cm` (`parse_size_cm`), quy đổi pixel (`cm_to_px`),
  quét thư mục đệ quy an toàn (`collect_images_recursive`), và tạo đường dẫn ngang hàng chống ghi đè.

Lưu ý: Top-level chỉ import thư viện chuẩn Python để các script gọi `ensure_venv()` an toàn
trước khi nạp Pillow / psd-tools / pillow-heif / numpy.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from PIL import Image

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

SIZE_PATTERN = re.compile(
    r"^\s*(\d+(?:[.,]\d+)?)\s*(?:cm)?\s*[xX×*]\s*(\d+(?:[.,]\d+)?)\s*(?:cm)?\s*$",
    re.IGNORECASE,
)

_BACKENDS_INITIALIZED = False
HEIF_AVAILABLE = False
PSD_AVAILABLE = False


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


def init_image_backends() -> tuple[bool, bool]:
    """
    Khởi tạo Pillow (tắt giới hạn DecompressionBomb cho ảnh độ phân giải lớn),
    đăng ký pillow-heif và kiểm tra psd-tools.
    Trả về `(heif_available, psd_available)`.
    """
    global _BACKENDS_INITIALIZED, HEIF_AVAILABLE, PSD_AVAILABLE
    if _BACKENDS_INITIALIZED:
        return HEIF_AVAILABLE, PSD_AVAILABLE

    from PIL import Image as PilImage

    PilImage.MAX_IMAGE_PIXELS = None

    try:
        import pillow_heif  # type: ignore

        pillow_heif.register_heif_opener()
        HEIF_AVAILABLE = True
    except Exception:
        HEIF_AVAILABLE = False

    try:
        import psd_tools  # noqa: F401

        PSD_AVAILABLE = True
    except Exception:
        PSD_AVAILABLE = False

    _BACKENDS_INITIALIZED = True
    return HEIF_AVAILABLE, PSD_AVAILABLE


def is_ignored_entry(name: str) -> bool:
    """
    Bỏ qua mọi file/thư mục ẩn (`.` / AppleDouble `._*`) và file rác hệ thống
    (`.DS_Store`, `Thumbs.db`, `desktop.ini`).
    """
    if not name or name.startswith("."):
        return True
    return name.lower() in SYSTEM_JUNK_NAMES


def is_supported_image(path: Path) -> bool:
    """Kiểm tra file có thuộc định dạng ảnh hỗ trợ và không phải file rác hệ thống."""
    if not path.is_file() or is_ignored_entry(path.name):
        return False
    return path.suffix.lower() in SUPPORTED_EXTS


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


def cm_to_px(cm: float, dpi: int = DPI_DEFAULT) -> int:
    return max(1, round((cm / CM_PER_INCH) * dpi))


def px_to_cm(px: int, dpi: float = DPI_DEFAULT) -> float:
    return (px / dpi) * CM_PER_INCH


def format_cm(value: float) -> str:
    """Định dạng số cm gọn gàng cho tên thư mục (vd 15.20 -> '15.2', 21.0 -> '21')."""
    text = f"{value:.4f}".rstrip("0").rstrip(".")
    return text or "0"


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

    candidate = parent_dir / f"{prefix}{ext}"
    counter = 2
    while candidate.exists():
        candidate = parent_dir / f"{prefix}_{counter}{ext}"
        counter += 1
    return candidate


def parse_size_cm(size_str: str) -> tuple[float, float, str]:
    """
    Phân tích chuỗi kích thước cm (vd '15.2x21', '15,2 x 21', '15.2cmx21cm').
    Trả về `(w_cm, h_cm, size_tag)`.
    """
    match = SIZE_PATTERN.match(size_str.strip())
    if not match:
        raise ValueError(
            f"Kích thước không hợp lệ: '{size_str}'. "
            "Hãy nhập theo dạng '<rộng>x<cao>' tính bằng cm (ví dụ: 15.2x21)."
        )
    w_cm = float(match.group(1).replace(",", "."))
    h_cm = float(match.group(2).replace(",", "."))
    if w_cm <= 0 or h_cm <= 0:
        raise ValueError(f"Kích thước phải lớn hơn 0 cm (nhận được: {w_cm}x{h_cm}).")
    size_tag = f"{format_cm(w_cm)}x{format_cm(h_cm)}"
    return w_cm, h_cm, size_tag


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
    from psd_tools.constants import Resource

    try:
        res_info = psd.image_resources.get_data(Resource.RESOLUTION_INFO)
        if res_info is not None:
            dx = res_info.horizontal / 65536.0
            dy = res_info.vertical / 65536.0
            return parse_exact_dpi((dx, dy))
    except Exception:
        pass
    return None


def _extract_psd_exif(psd: Any) -> bytes | None:
    from PIL import Image as PilImage
    from psd_tools.constants import Resource

    for res_id in (Resource.EXIF_DATA_1, Resource.EXIF_DATA_3):
        try:
            raw = psd.image_resources.get_data(res_id)
            if isinstance(raw, (bytes, bytearray)) and raw:
                exif = PilImage.Exif()
                exif.load(bytes(raw))
                cleaned = sanitize_exif(exif)
                if cleaned:
                    return cleaned
        except Exception:
            continue
    return None


def _extract_psd_icc(psd: Any) -> bytes | None:
    from psd_tools.constants import Resource

    try:
        raw_icc = psd.image_resources.get_data(Resource.ICC_PROFILE)
        if isinstance(raw_icc, (bytes, bytearray)) and raw_icc:
            return bytes(raw_icc)
    except Exception:
        pass
    return None


def load_image_raw_with_meta(
    path: Path,
) -> tuple["Image.Image", bytes | None, tuple[int, int], bytes | None]:
    """
    Đọc ảnh (bao gồm PSD/PSB/HEIC/TIFF/PNG/JPG...) chưa chuyển đổi màu,
    đã áp dụng EXIF orientation.
    Trả về `(pil_img, icc_bytes, dpi_tuple, exif_bytes)`.
    """
    init_image_backends()
    from PIL import Image as PilImage, ImageOps

    lib_dir = Path(__file__).resolve().parent
    if str(lib_dir) not in sys.path:
        sys.path.insert(0, str(lib_dir))
    from color_srgb import extract_icc_profile

    ext = path.suffix.lower()
    if ext in PSD_EXTS:
        if not PSD_AVAILABLE:
            raise RuntimeError(
                "Thiếu thư viện 'psd-tools' để đọc file PSD/PSB. "
                "Hãy chạy bằng .venv của dự án hoặc cài đặt requirements.txt."
            )
        from psd_tools import PSDImage

        psd = PSDImage.open(path)
        exact_dpi = _extract_psd_dpi_exact(psd)
        dpi = valid_dpi(exact_dpi)
        exif_bytes = _extract_psd_exif(psd)
        icc_bytes = _extract_psd_icc(psd)
        img = psd.composite(apply_icc=False)
        if img is None:
            raise ValueError("Không thể trích xuất dữ liệu ảnh từ file PSD/PSB.")
        return img, icc_bytes, dpi, exif_bytes

    if ext in HEIF_EXTS and not HEIF_AVAILABLE:
        if os.path.exists("/usr/bin/sips"):
            import tempfile

            with tempfile.TemporaryDirectory() as tmpd:
                tmp_tiff = Path(tmpd) / f"{path.stem}.tiff"
                res = subprocess.run(
                    ["/usr/bin/sips", "-s", "format", "tiff", str(path), "--out", str(tmp_tiff)],
                    capture_output=True,
                    text=True,
                )
                if res.returncode == 0 and tmp_tiff.exists():
                    with PilImage.open(tmp_tiff) as opened:
                        dpi = valid_dpi(opened.info.get("dpi"))
                        icc_bytes = extract_icc_profile(opened)
                        img = ImageOps.exif_transpose(opened)
                        img.load()
                        return img.copy(), icc_bytes, dpi, None
        raise RuntimeError(
            "Thiếu thư viện 'pillow-heif' để đọc file HEIC/HEIF (và không tìm thấy macOS sips)."
        )

    with PilImage.open(path) as opened:
        try:
            opened.seek(0)
        except Exception:
            pass
        dpi = valid_dpi(opened.info.get("dpi"))
        icc_bytes = extract_icc_profile(opened)

        exif_obj = None
        orientation = 1
        try:
            exif_obj = opened.getexif()
            if exif_obj:
                orientation = int(exif_obj.get(ORIENTATION_TAG, 1) or 1)
        except Exception:
            exif_obj = None

        img = ImageOps.exif_transpose(opened)
        img.load()
        if orientation in (5, 6, 7, 8):
            dpi = (dpi[1], dpi[0])
        exif_bytes = sanitize_exif(exif_obj)
        return img.copy(), icc_bytes, dpi, exif_bytes


def load_image_srgb(path: Path) -> tuple["Image.Image", str | None]:
    """
    Đọc bất kỳ ảnh hỗ trợ nào (kể cả PSD/PSB/HEIC), áp dụng EXIF orientation và
    chuẩn hóa về sRGB (RGB 8-bit) qua `color_srgb.py` (ghép nền trắng cho alpha).
    """
    lib_dir = Path(__file__).resolve().parent
    if str(lib_dir) not in sys.path:
        sys.path.insert(0, str(lib_dir))
    from color_srgb import WHITE, convert_to_srgb_rgb

    img, icc_bytes, _, _ = load_image_raw_with_meta(path)
    return convert_to_srgb_rgb(img, icc_bytes=icc_bytes, alpha_bg_color=WHITE)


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
