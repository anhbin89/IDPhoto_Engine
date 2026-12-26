---
name: idphoto-crop
description: >-
  Stage 2 of IDPhoto_Engine: fast local OpenCV YuNet auto-crop (<0.3s, Haar fallback), 1x3 preview
  strip with ~20ms export cache, smooth border padding, anti-overwrite versioning, and physical
  cm/DPI export (2x3 @ 900 DPI, 3x4, 4x6, 4x6_hc VN Passport, 3.5x4.5 EU Visa, 5x5 US Visa, custom RxC).
---

# Stage 2: ID Photo Crop — Local YuNet Auto-Crop & 3-Preview (`idphoto-crop`)

Xử lý **GĐ2** cục bộ bằng [crop_idphoto.py](./scripts/crop_idphoto.py) (nhận diện chính bằng **OpenCV YuNet** + fallback Haar, `< 0.3s/ảnh`, cache preview `~20 ms`, smooth padding dùng chung) trên ảnh `*_retouch[_N].jpg` hoặc `TenFolder_retouch/`. Giữ nguyên 100% pixel phông nền từ Nano Banana và tự tăng hậu tố `_2, _3...` khi crop lại (`--overwrite` để ghi đè).

> **Express One-Shot**: Khi đã bật chạy thẳng (hoặc prompt nêu rõ mức crop như `"hộ chiếu vn 70%"`, `"5x5 mặc định"`) → bỏ qua `--mode preview`, chạy thẳng `--mode crop --variant ...`.
> Mọi lệnh dùng `.venv/bin/python` (macOS/Linux) hoặc `.venv\Scripts\python.exe` (Windows) trên **1 dòng**.

## Supported Sizes & Framing Specs

| Size | Kích thước (cm) | DPI | Pixel (W × H) | 3 Preview Variants (`--mode preview`) | Ghi chú |
| :--- | :--- | :---: | :---: | :--- | :--- |
| **`2x3`** | `2.0 × 3.0 cm` | **900** | `709 × 1063 px` | `1. Mặc định (56%)` · `2. -10%` · `3. +10%` | Ảnh thẻ 2×3 VN |
| `3x4` | `3.0 × 4.0 cm` | 600 | `709 × 945 px` | `1. Mặc định (56%)` · `2. -10%` · `3. +10%` | Ảnh thẻ 3×4 VN |
| `4x6` | `4.0 × 6.0 cm` | 600 | `945 × 1417 px` | `1. Mặc định (54%)` · `2. -10%` · `3. +10%` | Ảnh thẻ 4×6 thường |
| **`4x6_hc`** | `4.0 × 6.0 cm` | 600 | `945 × 1417 px` | **`1. 75% (Mặc định)` · `2. 70%` · `3. 65%`** | Hộ chiếu VN — mắt `2:3` |
| **`3.5x4.5`** | `3.5 × 4.5 cm` | 600 | `827 × 1063 px` | `1. Mặc định 34.5mm` · `2. 32.0mm` · `3. 36.0mm` | Visa Châu Âu / Schengen |
| **`5x5`** | `5.08 × 5.08 cm` | **300** | `600 × 600 px` | `1. 1.29in (64.5%)` · `2. 1.16in` · `3. 1.37in` | Visa Mỹ (`2×2 in`), `≤ 240 KB` |
| **`5x7_ca`** | `5.0 × 7.0 cm` | 600 | `1181 × 1654 px` | `1. 35.0mm (50%)` · `2. 32.5mm` · `3. 36.0mm` | Hộ chiếu Canada — mắt đáy `39mm`, `≤ 4 MB` |
| Custom `RxC` | `R × C cm` | 600 | `round(R/2.54*600) × round(C/2.54*600)` | `1. Mặc định (56%)` · `2. -10%` · `3. +10%` | VD `3.3x4.8`, `5x7` |

Đọc [compliance_checklists.md](./references/compliance_checklists.md) khi xử lý `4x6_hc`, `5x5`, `3.5x4.5` hoặc `5x7_ca` để nhắc đúng cảnh báo hồ sơ.

## Step 1: Confirm Target Size(s) (Skip If Already Specified)

Chỉ gọi `ask_question` (`is_multi_select: true`) khi chưa biết cỡ ảnh: `3x4` · `4x6` · `4x6_hc` · `2x3` · `3.5x4.5` · `5x5` · `5x7_ca` · `Dừng tại đây` *(hoặc nhập `RxC` qua `Other`)*.

## Step 2: Fast Local 1×3 Preview

```bash
.venv/bin/python .agents/skills/idphoto-crop/scripts/crop_idphoto.py --mode preview --input "/path/to/tengoc_retouch.jpg_or_folder" --sizes 4x6_hc --preview-out "<artifact_dir>/crop_preview_4x6_hc.jpg"
```
*(Nhiều cỡ cùng lúc: truyền thư mục cho `--preview-out`.)*

- Đường gióng trên preview được vẽ theo **vị trí thực sau clamp**. Script tiền lưu sẵn 3 bản chuẩn in vào `<temp>/idphoto_engine_crop_cache/` cho Step 3 xuất `~20 ms`.
- **Không** gọi `read_file` mở preview trừ khi `face_detected: false` hoặc `warnings` khác rỗng.
- Xuất Markdown `![Preview 3 khung crop](<artifact_dir>/crop_preview_<size>.jpg)` + link `[Mở ảnh lớn](file://...)` (+ cảnh báo hồ sơ nếu có) ngay phía trên `ask_question`:
  - **`4x6_hc`**: `1. 75% (Mặc định) (Recommended)` · `2. 70%` · `3. 65%` · `Chỉnh lại khung thủ công (Other)`.
  - **`5x7_ca`**: `1. Mặc định 35.0mm (50% — chuẩn Visafoto/IRCC) (Recommended)` · `2. Thoáng 32.5mm (cho tóc dày)` · `3. Cận 36.0mm (sát trần IRCC)` · `Chỉnh lại khung thủ công (Other)`.
  - **Cỡ khác**: `1. Mặc định (Chuẩn) (Recommended)` · `2. -10%` · `3. +10%` · `Chỉnh lại khung thủ công (Other)`.

## Step 3: Fast Local Crop Export

```bash
.venv/bin/python .agents/skills/idphoto-crop/scripts/crop_idphoto.py --mode crop --input "/path/to/tengoc_retouch.jpg_or_folder" --sizes 4x6_hc --variant 1
```

- Tuỳ chỉnh thủ công (chỉ khi `face_detected: false` hoặc khách yêu cầu): `--center-x`, `--head-top`, `--chin-y`, `--eye-y`, `--left-eye`, `--right-eye`, `--rotate-deg`, `--head-ratio`, `--top-margin-ratio`, `--face-area`, `--allow-pad`, `--verify-grid`, `--overwrite`.

## Step 4: Report & Stage 3 Transition

1. Xác nhận từ JSON output (`pixel`, `DPI`, `detector_used`, `icc_profile`, `elapsed_ms`) — không gọi `read_file` lại ảnh trừ khi có `warnings`.
2. **Chuyển tiếp GĐ3 (`idphoto-print-sheet`)**:
   - Prompt đầu chỉ nêu số tấm → chạy `make_print_sheet.py --mode plan --copies N` rồi `ask_question` chọn khổ giấy.
   - Đã nêu đủ số tấm + khổ giấy (hoặc `auto` / `"khổ rẻ nhất"`, hoặc chỉ nêu khổ trên 1 file) → xuất thẳng GĐ3.
   - Chưa nêu GĐ3 → gọi `ask_question`:
     - **File đơn** (chưa có `<số>tam`): `Xếp sheet — 4 tấm (Recommended)` · `8 tấm` · `Xếp đầy 1 tờ` · `Crop thêm kích thước khác` · `Dừng tại đây`.
     - **Folder / nhiều file / đã có `<số>tam`**: `So sánh 6 phương án xếp khổ in (GĐ3) (Recommended)` · `Crop thêm kích thước khác` · `Dừng tại đây`.
