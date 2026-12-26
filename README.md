# IDPhoto_Engine

Pipeline 3 giai đoạn xử lý ảnh thẻ & ảnh hồ sơ chuẩn in lab cho tiệm ảnh:

1. **GĐ1 — `idphoto-retouch`**: Chuẩn hóa `sRGB`, lắp prompt 5 khối qua `build_prompt.py` (3 preset hoặc `Customize` 4 nhóm), retouch / đổi phông / thay áo bằng `image-generator` (giữ nguyên khung rộng & độ phân giải gốc), chống ghi đè (`_retouch_2` cho cả file và folder, kèm `--resume`).
2. **GĐ2 — `idphoto-crop`**: Tự động nhận diện mặt & 5 điểm mốc cục bộ bằng **OpenCV YuNet** (fallback Haar/silhouette), xoay thẳng mắt, **3 kiểm tra chất lượng tự động** (`blur_score`, `yaw_asymmetry`, `overexposed_pct`), preview 1×3 (kèm cache xuất `~20 ms`) và contact sheet duyệt nhanh cho folder, crop song song `ThreadPoolExecutor`, xuất JPEG Baseline `sRGB` chuẩn cm/DPI.
3. **GĐ3 — `idphoto-print-sheet`**: Xếp ảnh thẻ đơn hoặc thư mục hỗn hợp (đọc thẻ `<N>tam`, hỗ trợ NFC/NFD) lên các khổ giấy máy lab trong `lab_config.json` trên nền xám `#CCCCCC` ở `300 DPI sRGB`, tối ưu chi phí (`MaxRects` + block-grid + DP `O(N)`), tuỳ chọn `--cut-marks` và `--sheet-label`.

## Cài đặt nhanh

### macOS / Linux
```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python tests/smoke_test.py
```

### Windows (PowerShell)
```powershell
python -m venv .venv
.venv\Scripts\pip.exe install -r requirements.txt
.venv\Scripts\python.exe tests/smoke_test.py
```

## Các cỡ ảnh thẻ / hộ chiếu / visa hỗ trợ (GĐ2)

| Mã cỡ | Kích thước | DPI | Pixel (W × H) | Giới hạn dung lượng | Ghi chú / Alias chính |
| :--- | :--- | :---: | :---: | :---: | :--- |
| `2x3` | `2.0 × 3.0 cm` | 900 | `709 × 1063` | — | Ảnh thẻ 2×3 VN |
| `3x4` | `3.0 × 4.0 cm` | 600 | `709 × 945` | — | Ảnh thẻ 3×4 VN |
| `4x6` | `4.0 × 6.0 cm` | 600 | `945 × 1417` | — | Ảnh thẻ 4×6 thường |
| `4x6_hc` | `4.0 × 6.0 cm` | 600 | `945 × 1417` | — | Hộ chiếu VN (`hochieu_vn`, mắt `2:3`, diện tích 2D `75/70/65%`) |
| `4x6_online` | `4.0 × 6.0 cm` | 600 | `945 × 1417` | `≤ 500 KB` | Hộ chiếu / Dịch vụ công online (`dvc`, `hochieu_online`) |
| `3.5x4.5` | `3.5 × 4.5 cm` | 600 | `827 × 1063` | — | Visa EU/Schengen, Hàn Quốc (`visa_han`), Úc (`visa_uc`), Hộ chiếu Nhật (`hochieu_nhat`) |
| `3.3x4.8` | `3.3 × 4.8 cm` | 600 | `780 × 1134` | — | Visa Trung Quốc (`visa_tq`, đầu `28–33 mm`) |
| `4.5x4.5` | `4.5 × 4.5 cm` | 600 | `1063 × 1063` | — | Visa Nhật Bản (`visa_nhat`, đầu `32–36 mm`) |
| `5x5` | `5.08 × 5.08 cm` | 300 | `600 × 600` | `≤ 240 KB` | Visa Mỹ `2×2 in` (`visa_my`, `us_visa`) |
| `5x7_ca` | `5.0 × 7.0 cm` | 600 | `1181 × 1654` | `≤ 4 MB` | Hộ chiếu Canada (`hochieu_ca`, `50x70`) |
| `RxC` | `R × C cm` | 600 | Tuỳ biến | — | VD `5x7`, `6x9` |

## Cấu hình giá & khổ giấy in (`lab_config.json`)

Sửa trực tiếp [lab_config.json](./lab_config.json) hoặc tạo bản riêng `lab_config.local.json` (đã có trong `.gitignore`, không bị `git pull` ghi đè) để đổi giá in, lề/khe cắt mặc định, DPI hoặc thêm khổ giấy mới. Mọi cờ CLI (`--config`, `--price KEY=AMOUNT`, `--dpi`, `--margin`, `--gap`, `--cut-marks`, `--sheet-label`) đều ưu tiên ghi đè file cấu hình.

## Cấu trúc thư mục

```text
IDPhoto_Engine/
├── AGENTS.md                                     # Quy tắc bất biến & định tuyến 3 giai đoạn
├── lab_config.json                               # Bảng giá & danh sách khổ giấy máy lab mặc định
├── requirements.txt
├── .github/workflows/test.yml                    # CI đa nền tảng (Ubuntu, macOS, Windows)
├── tests/
│   ├── fixtures/synthetic_portrait.jpg           # Ảnh chân dung AI tổng hợp (~40 KB) test YuNet
│   └── smoke_test.py                             # Bộ kiểm thử tự động toàn pipeline
└── .agents/
    ├── lib/                                      # color_srgb.py, image_io.py dùng chung
    └── skills/
        ├── idphoto-retouch/scripts/              # build_prompt.py, prep_srgb.py, finalize_retouch.py
        ├── idphoto-crop/scripts/                 # crop_idphoto.py + crop_{specs,detector,framing,preview}.py
        └── idphoto-print-sheet/scripts/          # make_print_sheet.py + sheet_{config,io,packer,render}.py
```

## Chuẩn xuất file

Mọi file JPEG đầu ra (cả 3 giai đoạn) đều là **Baseline JPEG (`progressive=False`)**, nhúng **ICC `sRGB`**, mặc định **`quality=100`** và **`subsampling=0` (4:4:4)** *(riêng `5x5`, `4x6_online`, `5x7_ca` chỉ tự hạ nhẹ khi vượt trần dung lượng hồ sơ)*.
