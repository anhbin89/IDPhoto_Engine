---
name: idphoto-crop
description: >-
  Stage 2 of IDPhoto_Engine: fast local OpenCV auto-crop (<0.3s), 1x3 preview strip with ~20ms
  export cache, and physical cm/DPI export (2x3 @ 900 DPI, 3x4, 4x6, 4x6_hc VN Passport, 3.5x4.5
  EU Visa, 5x5 US Visa, custom RxC).
---

# Stage 2: ID Photo Crop — Local Auto-Crop & 3-Preview (`idphoto-crop`)

Xử lý **GĐ2** cục bộ bằng [crop_idphoto.py](./scripts/crop_idphoto.py) (`< 0.3s/ảnh` + cache preview `~20 ms`) trên ảnh đã qua GĐ1 (`*_retouch[_N].jpg` hoặc `TenFolder_retouch/`), giữ nguyên 100% pixel phông nền từ Nano Banana.

> **Express One-Shot**: Nếu có `"không cần preview"` / `"ko preview"` / `"chạy thẳng"` / `"làm gấp"` — HOẶC prompt đã nêu rõ mức crop (VD `"hộ chiếu vn 70%"`, `"5x5 mặc định"`) — **bỏ qua Step 2 (`--mode preview`)**, chạy thẳng **Step 3 (`--mode crop --variant ...`)**.

## Supported Sizes & Framing Specs

| Size | Kích thước (cm) | DPI | Pixel (W × H) | 3 Preview Variants (`--mode preview`) | Ghi chú |
| :--- | :--- | :---: | :---: | :--- | :--- |
| **`2x3`** | `2.0 × 3.0 cm` | **900** | `709 × 1063 px` | `1. Mặc định (56%)` · `2. -10%` · `3. +10%` | Ảnh thẻ 2×3 VN (`900 DPI`) |
| `3x4` | `3.0 × 4.0 cm` | 600 | `709 × 945 px` | `1. Mặc định (56%)` · `2. -10%` · `3. +10%` | Ảnh thẻ 3×4 VN |
| `4x6` | `4.0 × 6.0 cm` | 600 | `945 × 1417 px` | `1. Mặc định (54%)` · `2. -10%` · `3. +10%` | **Ảnh thẻ 4×6 thường** *(mặc định khi chỉ nói `"4x6"`)*, nền `#ffffff` |
| **`4x6_hc`** | `4.0 × 6.0 cm` | 600 | `945 × 1417 px` | **`1. 75% (Mặc định)` · `2. 70%` · `3. 65%`** | **Hộ chiếu VN** *(chỉ dùng khi nêu rõ)* — mắt `2:3`, xem [compliance_checklists.md](./references/compliance_checklists.md) |
| **`3.5x4.5`** | `3.5 × 4.5 cm` | 600 | `827 × 1063 px` | `1. Mặc định 34.5mm` · `2. 32.0mm` · `3. 36.0mm` | **Visa Châu Âu / Schengen** — xem [compliance_checklists.md](./references/compliance_checklists.md) |
| **`5x5`** | `5.08 × 5.08 cm` | **300** | `600 × 600 px` | `1. 1.29in (64.5%)` · `2. 1.16in` · `3. 1.37in` | **Visa Mỹ (`2×2 in`)**, `≤ 240 KB` — xem [compliance_checklists.md](./references/compliance_checklists.md) |
| Custom `RxC` | `R × C cm` | 600 | `round(R/2.54*600) × round(C/2.54*600)` | `1. Mặc định (56%)` · `2. -10%` · `3. +10%` | VD `3.3x4.8`, `4x5` |

Có thể truyền nhiều cỡ cùng lúc (VD `--sizes 4x6_hc 3x4`). Đọc [compliance_checklists.md](./references/compliance_checklists.md) khi xử lý `4x6_hc`, `5x5` hoặc `3.5x4.5` để nhắc đúng cảnh báo hồ sơ.

## Step 1: Confirm Target Size(s) (Skip If Already Specified)

Nếu prompt đã nêu hoặc ngầm định cỡ ảnh (`"visa Mỹ"` → `5x5`, `"hộ chiếu vn"` → `4x6_hc`, `"Schengen"` → `3.5x4.5`, `"2x3"`, `"3x4"`, `"4x6"`), **bỏ qua Step 1** đi thẳng sang Step 2 (hoặc Step 3 nếu Express).

Chỉ hỏi qua `ask_question` (`is_multi_select: true`) khi chưa biết cỡ ảnh:
- `3x4 (3×4 cm @ 600 DPI)`
- `4x6 (Ảnh thẻ 4×6 cm thường @ 600 DPI — mặc định khi không làm hộ chiếu)`
- `4x6_hc (Hộ chiếu Việt Nam 4×6 cm @ 600 DPI — mặt 75%/70%/65%, nền #ffffff)`
- `2x3 (2×3 cm @ 900 DPI)`
- `3.5x4.5 (Visa Châu Âu 35×45 mm @ 600 DPI)`
- `5x5 (Visa Mỹ 2×2 in @ 300 DPI, ≤ 240 KB)`
- `Dừng tại đây (chưa cần crop)`
*(Hoặc nhập `RxC` tuỳ chọn qua `Other`.)*

## Step 2: Fast Local 1×3 Preview

Chạy trực tiếp `--mode preview` (không cần mở ảnh gốc đoán toạ độ trước):

```bash
# macOS/Linux (Windows dùng .venv\Scripts\python.exe):
.venv/bin/python .agents/skills/idphoto-crop/scripts/crop_idphoto.py \
  --mode preview \
  --input "/path/to/tengoc_retouch.jpg_or_folder" \
  --sizes 4x6_hc \
  --preview-out "<artifact_dir>/crop_preview_4x6_hc.jpg"
```
*(Nếu preview nhiều cỡ cùng lúc, truyền thư mục cho `--preview-out <artifact_dir>/crop_previews`.)*

Script tự tiền lưu sẵn 3 bản crop chuẩn in vào `<temp>/idphoto_engine_crop_cache/` (`tempfile.gettempdir()`) để Step 3 xuất trong `~20 ms`. Trong cùng lượt:
1. **Không** gọi `read_file` mở ảnh preview trừ khi `face_detected: false` hoặc `warnings` khác rỗng.
2. **Hiển thị trực tiếp trong chat** ngay phía trên `ask_question` bằng `![Preview 3 khung crop](<artifact_dir>/crop_preview_<size>.jpg)` + link `[Mở ảnh lớn](file://...)` (+ cảnh báo hồ sơ nếu có).
3. Gọi **`ask_question`**:
   - Với **`4x6_hc`**:
     - `1. 75% (Mặc định — chuẩn Hộ chiếu VN) (Recommended)`
     - `2. 70% (Rộng hơn nhẹ cho tóc/tai)`
     - `3. 65% (Thoáng hơn)`
     - `Chỉnh lại khung thủ công (nhập ghi chú ở Other)`
   - Với **các cỡ khác**:
     - `1. Mặc định (Chuẩn) (Recommended)`
     - `2. -10% (Khuôn mặt nhỏ/thoáng hơn)`
     - `3. +10% (Khuôn mặt to/cận hơn)`
     - `Chỉnh lại khung thủ công (nhập ghi chú ở Other)`

## Step 3: Fast Local Crop Export

```bash
.venv/bin/python .agents/skills/idphoto-crop/scripts/crop_idphoto.py \
  --mode crop \
  --input "/path/to/tengoc_retouch.jpg_or_folder" \
  --sizes 4x6_hc \
  --variant 1
```

- **Tuỳ chỉnh thủ công** (chỉ dùng khi `face_detected: false` hoặc khách yêu cầu chỉnh tay): `--center-x`, `--head-top`, `--chin-y`, `--eye-y`, `--left-eye`, `--right-eye`, `--rotate-deg`, `--head-ratio`, `--top-margin-ratio`, `--face-area`, `--allow-pad`, `--verify-grid`.
- Output tự động giữ đúng tên bản retouch đầu vào (`tengoc_retouch_2.jpg` → `tengoc_retouch_2_5x5.jpg`).

## Step 4: Report & Stage 3 Transition

1. Xác nhận trực tiếp từ JSON output (`pixel`, `DPI`, `icc_profile: sRGB`, `quality=100`, `elapsed_ms`) — **không** gọi `read_file` lại ảnh đã xuất trừ khi có `warnings`.
2. **Chuyển tiếp GĐ3 (`idphoto-print-sheet`)**:
   - Nếu prompt đầu **chỉ nêu số tấm** (VD `"8 tấm"`) → chạy thẳng `idphoto-print-sheet` `--mode plan --copies N` rồi `ask_question` chọn khổ giấy.
   - Nếu prompt đầu **đã nêu đủ số tấm + khổ giấy** (hoặc `"auto"` / `"khổ rẻ nhất"`, hoặc chỉ nêu khổ giấy trên 1 file) → chạy thẳng `idphoto-print-sheet` xuất ngay.
   - Nếu **chưa nêu yêu cầu GĐ3**, trả link file + tóm tắt thông số và gọi `ask_question`:
     - **File đơn** (chưa có `<số>tam`): `Xếp sheet — 4 tấm (Recommended)` · `Xếp sheet — 8 tấm` · `Xếp đầy 1 tờ (tự chọn khổ in)` · `Crop thêm kích thước khác` · `Dừng tại đây (hoàn tất)`.
     - **Folder / nhiều file / đã có `<số>tam`**: `So sánh 6 phương án xếp khổ in (GĐ3) (Recommended)` · `Crop thêm kích thước khác` · `Dừng tại đây (hoàn tất)`.
