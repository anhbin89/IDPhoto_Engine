---
name: idphoto-crop
description: >-
  Use this skill for Stage 2 of IDPhoto_Engine: fast local OpenCV auto-framing (<0.3s), instant
  inline-chat 1x3 comparison preview with pre-rendered ~20ms export cache, and cropping of Stage 1
  ID photos (tengoc_retouch.jpg or TenFolder_retouch/) into one or multiple print-ready ID photo
  sizes in cm — including 2x3 @ 900 DPI (709x1063 px), regular 4x6 vs Vietnamese Passport 4x6_hc
  (4x6 cm @ 600 DPI, 2D face area 75%/70%/65% previews, 2:3 eye line), 5x5 US Visa (5.08x5.08 cm
  @ 300 DPI, <=240KB), 3.5x4.5 EU/Schengen Visa, 3x4, and custom RxC @ 600 DPI — preserving 100%
  original Nano Banana backdrop pixels (#ffffff white rendered in Stage 1) and outputting sRGB
  Baseline JPEG quality=100, subsampling=0.
---

# Stage 2: ID Photo Crop — Local Auto-Crop & 3-Preview (`idphoto-crop`)

This skill handles **Stage 2** of the IDPhoto_Engine pipeline using **100% local OpenCV landmark detection (`< 0.3s/photo`) + pre-rendered ~20ms preview cache** to frame and crop approved Stage 1 (`*_retouch.jpg`) images into exact physical `cm` print dimensions with proper DPI, sRGB ICC (`.agents/lib/color_srgb.py` & `.agents/lib/image_io.py`), and Baseline JPEG (`progressive=False`, `quality=100`, `subsampling=0`).

> **Express One-Shot Mode (Khách làm gấp)**: If the user explicitly requested `"không cần preview"` / `"ko preview"` / `"chạy thẳng"` / `"làm gấp"` — OR explicitly specified the exact crop variant/percentage in the prompt (e.g., `"hộ chiếu vn 70%"`, `"5x5 mặc định"`) — **skip Step 2 (`--mode preview`)** and run **Step 3 (`--mode crop --variant ...`)** directly! Otherwise, ALWAYS run Step 2 (`--mode preview`) and display the 1×3 preview image inline in chat before asking the user to pick `1 / 2 / 3`.

## Supported Sizes & Mandatory DPI / Framing Specs

| Size Token | Physical Size (cm) | DPI | Output Pixels (W × H) | 3 Preview Variants (`--mode preview`) | Standard / Notes |
| :--- | :--- | :---: | :---: | :--- | :--- |
| **`2x3`** | **`2.0 × 3.0 cm`** | **900** | **`709 × 1063 px`** | `1. Mặc định (56%)` · `2. -10% (50.4%)` · `3. +10% (61.6%)` | Ảnh thẻ 2×3 VN (**900 DPI** siêu nét; khi ráp sheet GĐ3 tự quy đổi đúng `2.0×3.0 cm` @ 300 DPI) |
| `3x4` | `3.0 × 4.0 cm` | 600 | `709 × 945 px` | `1. Mặc định (56%)` · `2. -10% (50.4%)` · `3. +10% (61.6%)` | Ảnh thẻ 3×4 VN |
| `4x6` | `4.0 × 6.0 cm` | 600 | `945 × 1417 px` | `1. Mặc định (54%)` · `2. -10% (48.6%)` · `3. +10% (59.4%)` | **Ảnh thẻ 4×6 thường** *(dùng mặc định khi user chỉ nói `"4x6"` mà không nhắc hộ chiếu)*, phông trắng `#ffffff` |
| **`4x6_hc`** | **`4.0 × 6.0 cm`** | **600** | **`945 × 1417 px`** | **`1. 75% (Mặc định)` · `2. 70%` · `3. 65%`** *(diện tích 2D đầu+mặt)* | **Hộ chiếu Việt Nam** *(CHỈ dùng khi user nhắc rõ `"4x6 hộ chiếu"` / `"hộ chiếu VN"` / `"4x6_hc"`)* — mắt `2:3` (`40%` từ mép trên), phông trắng tinh **`#ffffff`**, lộ 2 tai, đầu trần, không kính — xem [vn_passport_4x6.md](./references/vn_passport_4x6.md) |
| **`3.5x4.5`** | **`3.5 × 4.5 cm`** | **600** | **`827 × 1063 px`** | **`1. Mặc định 34.5mm` · `2. -10% 32.0mm` · `3. +10% 36.0mm`** *(kẹp chuẩn EU 32–36 mm)* | **Visa Châu Âu / Schengen**, phông trắng `#ffffff` — xem [eu_visa_35x45.md](./references/eu_visa_35x45.md) |
| **`5x5`** | **`5.08 × 5.08 cm`** | **300** | **`600 × 600 px`** | **`1. Mặc định 1.29in (64.5%)` · `2. -10% 1.16in (58.1%)` · `3. +10% 1.37in (68.5%)`** *(kẹp chuẩn Mỹ 50–69%)* | **Visa Mỹ (`2×2 in`)** — mắt từ đáy `1.18 in` (`59%`), phông trắng **`#ffffff`**, không kính, tự giữ `quality=100` nếu `≤ 240 KB` (hạ nhẹ nếu vượt) — xem [us_visa_5x5.md](./references/us_visa_5x5.md) |
| Custom `RxC` | `R × C cm` | 600 | `round(R/2.54*600) × round(C/2.54*600)` | `1. Mặc định (56%)` · `2. -10% (50.4%)` · `3. +10% (61.6%)` | Ví dụ `3.3x4.8`, `4x5` |

> **Phân biệt bắt buộc `4x6` thường vs `4x6_hc` Hộ chiếu VN & chuẩn phông trắng `#ffffff`**:
> - **User chỉ nói `"4x6"`** (không đề cập `"4x6 hộ chiếu"` / `"hộ chiếu VN"` / `"4x6_hc"`) → **LUÔN dùng `4x6` thường** (`*_4x6.jpg`).
> - **User đề cập rõ `"4x6 hộ chiếu"` / `"hộ chiếu VN"` / `"hộ chiếu Việt Nam"` / `"4x6_hc"`** → mới dùng **`4x6_hc`** (`*_4x6_hc.jpg`).
> - **Phông trắng tinh `#ffffff` (`RGB 255, 255, 255`)**: do model Nano Banana xử lý trực tiếp ở GĐ1; `crop_idphoto.py` **giữ nguyên 100% pixel nền gốc** (không chỉnh màu nền bằng script, chỉ in cảnh báo nếu ảnh nền màu được crop sang `4x6_hc` hoặc `5x5`).

Users may select **one or multiple sizes in a single run** (e.g., `4x6_hc` and `3x4` at once).

## Step 1: Confirm Target Size(s) (Skip If Already Specified in Prompt!)

Auto-map size keywords directly from the user's prompt without asking again:
- `"visa Mỹ"` / `"5x5"` / `"2x2"` → **`5x5`**
- `"hộ chiếu vn"` / `"hộ chiếu Việt Nam"` / `"4x6 hộ chiếu"` / `"4x6_hc"` → **`4x6_hc`**
- `"visa Châu Âu"` / `"Schengen"` / `"3.5x4.5"` → **`3.5x4.5`**
- `"2x3"`, `"3x4"`, `"4x6"` *(without hộ chiếu)* → exact size token (`2x3`, `3x4`, `4x6`).

**Skip Step 1 completely** when the size(s) were already specified in the prompt (go straight to Step 2 `--mode preview`, or Step 3 if Express/exact variant was specified).

Only if the user has NOT yet specified Stage 2 size(s), ask via `ask_question` with `is_multi_select: true`:
- `3x4 (3×4 cm @ 600 DPI)`
- `4x6 (Ảnh thẻ 4×6 cm thường @ 600 DPI — mặc định khi không làm hộ chiếu)`
- `4x6_hc (Hộ chiếu Việt Nam 4×6 cm @ 600 DPI — mặt 75%/70%/65%, mắt 2:3, nền #ffffff)`
- `2x3 (2×3 cm @ 900 DPI)`
- `3.5x4.5 (Visa Châu Âu 35×45 mm @ 600 DPI — đầu 34.5 mm, lề trên 3 mm)`
- `5x5 (Visa Mỹ 2×2 in @ 300 DPI — đầu 1.29in, mắt đáy 1.18in, ≤ 240 KB)`
- `Dừng tại đây (chưa cần crop)`
*(User can also type any custom `RxC` cm via `Other`.)*

## Step 2: Fast Local 1×3 Preview (1 Single Command, `< 0.5s`)

**Speed Rule — Do NOT waste turns eyeballing coordinates from the source image first!**
Run [crop_idphoto.py](./scripts/crop_idphoto.py) directly with `--mode preview` using `.venv/bin/python` (fallback `python3`):

```bash
.venv/bin/python .agents/skills/idphoto-crop/scripts/crop_idphoto.py \
  --mode preview \
  --input "/path/to/tengoc_retouch.jpg_or_folder" \
  --sizes 4x6_hc \
  --preview-out "<artifact_dir>/crop_preview_4x6_hc.jpg"
```
*(When previewing multiple sizes at once, pass a directory to `--preview-out <artifact_dir>/crop_previews`.)*

What `--mode preview` does locally in `< 0.3s`:
1. Detects face, paired eyes (auto-levels head roll to `0.0°`), exact hair crown, chin bottom, and ear-to-ear head width using OpenCV 4.14 + LAB studio backdrop analysis.
2. Pre-renders and caches all 3 full-DPI print-ready JPEGs (`v1`, `v2`, `v3`) in `/tmp/idphoto_engine_crop_cache/` so the subsequent `--mode crop` finishes in **`~20 ms`** without re-decoding or re-detecting!
3. Saves a compact, crisp **1×3 horizontal preview strip** (`~100–140 KB`) inside `<artifact_dir>/crop_preview_<size>.jpg` (MUST be inside `<artifact_dir>/` so Antigravity renders it inline in chat!).

Next (still in the same turn):
1. Do **NOT** call `read_file` on the preview unless `face_detected: false` or `warnings` is non-empty (saves an entire LLM round-trip!).
2. **MANDATORY CHAT DISPLAY RULE**: You **MUST** emit visible markdown text in the **same turn** right above `ask_question` embedding the preview image on its own line:
   `![Preview 3 khung crop](/Users/anhbin/.gemini/antigravity/brain/<conversation-id>/crop_preview_4x6_hc.jpg)`
   (plus clickable `[Mở ảnh lớn](file://...)` link and any VN Passport / US Visa / Schengen compliance notes). **NEVER call `ask_question` with empty assistant text!**
3. **Immediately call `ask_question`** to let the user pick one of the 3 options:
   - For **`4x6_hc`**:
     - `1. 75% (Mặc định — chuẩn Hộ chiếu VN) (Recommended)`
     - `2. 70% (Rộng hơn nhẹ cho tóc/tai)`
     - `3. 65% (Thoáng hơn)`
     - `Chỉnh lại khung thủ công (nhập ghi chú ở Other)`
   - For **all other sizes (`5x5`, `3.5x4.5`, `2x3`, `3x4`, `4x6`, custom)**:
     - `1. Mặc định (Chuẩn) (Recommended)`
     - `2. -10% (Khuôn mặt nhỏ/thoáng hơn)`
     - `3. +10% (Khuôn mặt to/cận hơn)`
     - `Chỉnh lại khung thủ công (nhập ghi chú ở Other)`

*(Skip Step 2 preview ONLY if Express One-Shot `"không cần preview"` / `"làm gấp"` is active OR the prompt explicitly specified the crop variant/percentage, e.g. `"hộ chiếu vn 70%"`, `"5x5 mặc định"`.)*

## Step 3: Fast Local Crop Export (1 Single Command, `< 0.3s`)

Run `crop_idphoto.py --mode crop` passing the chosen `--variant 1|2|3` (or `--face-area 0.75|0.70|0.65` for `4x6_hc`):

```bash
.venv/bin/python .agents/skills/idphoto-crop/scripts/crop_idphoto.py \
  --mode crop \
  --input "/path/to/tengoc_retouch.jpg_or_folder" \
  --sizes 4x6_hc \
  --variant 1
```

### Optional Manual Overrides (Only If User Asks to Tweak Framing)
Only pass `--center-x`, `--head-top`, `--chin-y`, `--eye-y`, `--left-eye`, `--right-eye`, `--rotate-deg`, `--head-ratio`, `--top-margin-ratio`, `--face-area`, `--allow-pad`, or `--verify-grid` if auto-detection missed (`face_detected: false`) or the user explicitly requests a fine tweak.

### Naming Rules Enforced Automatically
- Single file `/dir/tengoc_retouch.jpg` + `4x6_hc` → `/dir/tengoc_retouch_4x6_hc.jpg`
- Selected revision `/dir/tengoc_retouch_2.jpg` + `5x5` → `/dir/tengoc_retouch_2_5x5.jpg` *(always preserves the exact selected retouch stem)*
- Folder `/dir/KhachA_retouch/` + `4x6_hc` → `/dir/KhachA_retouch_4x6_hc/anh1_retouch_4x6_hc.jpg`

## Step 4: Final Report & Stage 3 Transition (No Redundant `read_file`!)

1. Confirm directly from `crop_idphoto.py`'s JSON output (do **NOT** call `read_file` on the exported JPEG unless `warnings` occurred, and do **not** run extra standalone ICC check commands):
   - Exact pixel dimensions (`709×1063 @ 900 DPI` for `2x3`; `945×1417 @ 600 DPI` for `4x6_hc` / `4x6`; `827×1063 @ 600 DPI` for `3.5x4.5`; `600×600 @ 300 DPI` for `5x5`).
   - `icc_profile: sRGB`, `JPEG (Baseline, 4:4:4)`, `quality=100`, plus `elapsed_ms`.
2. **Stage 3 Transition**:
   - **If the initial prompt ALREADY specified Stage 3 print-sheet details**:
     - Specified **quantity ONLY** (e.g., `"8 tấm"`, without paper size) → proceed straight to `idphoto-print-sheet` **`--mode plan --copies N`** to show the 6-option cost table and call `ask_question` to choose paper size (do NOT re-ask quantity!).
     - Specified **both quantity + paper size** (or `"khổ rẻ nhất"` / `"auto"`) OR **paper size only on a single file** → proceed straight to `idphoto-print-sheet` to export immediately.
   - **Otherwise** (Stage 3 was NOT yet mentioned), present clickable file links + verified spec summary (+ any compliance warnings), then **immediately call `ask_question`** to transition to **Stage 3 (`idphoto-print-sheet`)** (NEVER ask in plain text):
   - **Single cropped file** (not yet tagged with `<số>tam`):
     - `Xếp sheet — 4 tấm (Recommended)`
     - `Xếp sheet — 8 tấm`
     - `Xếp đầy 1 tờ (tự chọn khổ in)`
     - `Crop thêm kích thước khác`
     - `Dừng tại đây (hoàn tất)`
   - **Folder** (or multiple cropped files / files already tagged with `<số>tam`):
     - `So sánh 6 phương án xếp khổ in (GĐ3) (Recommended)`
     - `Crop thêm kích thước khác`
     - `Dừng tại đây (hoàn tất)`
