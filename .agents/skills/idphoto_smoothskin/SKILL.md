---
name: idphoto_smoothskin
description: >-
  Use this skill for Stage 1.5 of IDPhoto_Engine (right after Stage 1 idphoto-retouch and before
  Stage 2 idphoto-crop): generates a real 2x2 close-up face+neck comparison preview across 4
  studio skin-smoothing levels (Không / Nhẹ / Vừa / Mạnh) using Frequency Separation + Fast Guided
  Filter + Adaptive Skin & Detail-Protection Mask (keeping eyes, eyebrows, lips, and hair 100%
  sharp), lets the user inspect and choose, and if selected outputs tengoc_retouch_smoothskin.jpg
  (or TenFolder_retouch_smoothskin/) in sRGB Baseline JPEG quality=100, subsampling=0 to feed
  directly into idphoto-crop and idphoto-print-sheet.
---

# Stage 1.5: Studio Skin Smoothing (`idphoto_smoothskin`)

Skill chèn ngay **sau Giai đoạn 1 (`idphoto-retouch`)** và **trước Giai đoạn 2 (`idphoto-crop`)** để làm mịn da chuẩn studio bằng thuật toán **Frequency Separation + Fast Guided Filter + Adaptive Skin & Feature-Protection Mask** (giữ sắc nét 100% mắt, lông mày, mi, môi, tóc, gọng kính, áo và bảo toàn vân da mịn tự nhiên, không bệt nhựa).

Script thực thi: [smooth_skin.py](./scripts/smooth_skin.py) (dùng chung `.agents/lib/color_srgb.py` và `.agents/lib/image_io.py`, tự ưu tiên `.venv`).

## 4 mức làm mịn da

| Mức | Tham số `--level` | Mô tả hiệu quả |
| :--- | :---: | :--- |
| **Không** | `none` | Giữ nguyên ảnh `*_retouch.jpg`, **không tạo thêm file** — chuyển thẳng `*_retouch.jpg` sang `idphoto-crop`. |
| **Nhẹ** | `light` | Làm êm nhẹ vùng da không đều, giữ ~72% vân da tự nhiên — hợp hồ sơ/hộ chiếu/visa khắt khe hoặc da vốn đã mịn. |
| **Vừa** *(Recommended)* | `medium` | Mịn êm cân bằng tự nhiên (chính giữa `Nhẹ` và `Mạnh`), giữ ~60% vân da tự nhiên, mắt/môi/tóc sắc nét 100%. |
| **Mạnh** | `strong` | Chuẩn tiệm ảnh studio mịn màng rõ rệt mặt & cổ, giữ ~48% vân da mịn tự nhiên, không bệt nhựa. |

## Bước 1: Tạo ảnh Preview 2×2 zoom cận mặt + cổ (Bắt buộc trước khi hỏi chọn)

Chạy `smooth_skin.py --mode preview` và lưu ảnh preview vào thư mục artifact của hội thoại (`<artifact_dir>/smoothskin_preview.jpg`) — **tuyệt đối không tạo file preview rác cạnh ảnh gốc của người dùng**:

```bash
python3 .agents/skills/idphoto_smoothskin/scripts/smooth_skin.py \
  --mode preview \
  --input "/path/to/tengoc_retouch.jpg_or_TenFolder_retouch" \
  --preview-out "<artifact_dir>/smoothskin_preview.jpg"
```

- Với **folder nhiều ảnh (`TenFolder_retouch/`)**: script tự lấy ảnh đại diện đầu tiên (`--sample-index 1`, có thể đổi nếu người dùng muốn xem ảnh khác).
- Sau khi script chạy xong:
  1. Mở xem nhanh `<artifact_dir>/smoothskin_preview.jpg` (hoặc nhúng ảnh vào phản hồi/artifact bằng `![So sánh 4 mức làm mịn da](<artifact_dir>/smoothskin_preview.jpg)` kèm link click mở full-size) để người dùng quan sát thực tế sự khác biệt giữa 4 ô: `0. KHÔNG (Gốc Retouch)`, `1. NHẸ (Light)`, `2. VỪA (Medium)`, `3. MẠNH (Strong)`.
  2. **Bắt buộc gọi `ask_question`** (không hỏi chay bắt người dùng gõ chữ) để người dùng bấm chọn 1 trong 4 mức (có sẵn ô `Other` nếu muốn ghi chú thêm):
     - `Vừa (Medium) — Mịn êm cân bằng tự nhiên (~60% vân da) (Recommended)`
     - `Nhẹ (Light) — Giữ tối đa vân da (~72%), hợp hộ chiếu/visa`
     - `Mạnh (Strong) — Mịn rõ chuẩn studio (~48% vân da)`
     - `Không — Giữ nguyên ảnh Retouch gốc`

## Bước 2: Áp dụng mức đã chọn & chuyển tiếp sang GĐ2 (`idphoto-crop`)

- **Nếu người dùng chọn `Nhẹ` / `Vừa` / `Mạnh`**:
  Chạy `smooth_skin.py --mode apply`:
  ```bash
  python3 .agents/skills/idphoto_smoothskin/scripts/smooth_skin.py \
    --mode apply \
    --level medium \
    --input "/path/to/tengoc_retouch.jpg_or_TenFolder_retouch"
  ```
  - **Quy tắc đặt tên ngang hàng (bảo toàn ảnh gốc & ảnh retouch)**:
    - File đơn `/dir/tengoc_retouch.jpg` → **`/dir/tengoc_retouch_smoothskin.jpg`**
    - Folder `/dir/TenFolder_retouch/` → **`/dir/TenFolder_retouch_smoothskin/`** *(chứa `anh1_retouch_smoothskin.jpg`, `anh2_retouch_smoothskin.jpg`..., bảo toàn cấu trúc thư mục con)*
  - **Chuẩn xuất file**: Giữ nguyên chính xác kích thước pixel `(W, H)` và `DPI`, **Baseline JPEG (`progressive=False`)**, `quality=100`, `subsampling=0`, nhúng `sRGB ICC`. **Không chạy lệnh kiểm tra ICC thủ công rời rạc** — đọc thẳng JSON kết quả của script.
  - Mở kiểm tra nhanh ảnh xuất bằng `read_file`, báo link file `*_retouch_smoothskin.jpg` và **dùng chính file/folder `*_retouch_smoothskin` làm đầu vào cho GĐ2 (`idphoto-crop`) và GĐ3 (`idphoto-print-sheet`)**!
- **Nếu người dùng chọn `Không`**:
  - Không tạo thêm file `*_smoothskin`.
  - Dùng nguyên file/folder `*_retouch` chuyển tiếp sang GĐ2 (`idphoto-crop`) và GĐ3 (`idphoto-print-sheet`).
