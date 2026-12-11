---
name: idphoto-crop
description: >-
  Use this skill for Stage 2 of IDPhoto_Engine: visually framing and cropping Stage 1 retouched
  ID photos (tengoc_retouch.jpg or TenFolder_retouch/) into one or multiple print-ready ID photo
  sizes in cm (5x5 = 5.08x5.08 cm @ 300 DPI; 3.5x4.5 EU/Schengen Visa 34.5mm head / 3.0mm top
  margin @ 600 DPI; 2x3, 3x4, 4x6, and custom RxC @ 600 DPI), outputting
  tengoc_retouch_<kichthuoc>.jpg with sRGB ICC, quality=100, subsampling=0.
---

# Stage 2: ID Photo Crop (`idphoto-crop`)

This skill handles **Stage 2** of the IDPhoto_Engine pipeline: framing and cropping approved Stage 1 retouched images (`*_retouch.jpg`) **or** Stage 1.5 smoothed images (`*_retouch_smoothskin.jpg`, whenever `idphoto_smoothskin` was applied) into exact physical `cm` print dimensions with proper DPI, biometric millimeter precision, sRGB ICC (via shared `.agents/lib/color_srgb.py` & `.agents/lib/image_io.py`, auto `.venv`), and Baseline JPEG (`progressive=False`, `quality=100`, `subsampling=0`).

## Supported Sizes & Mandatory DPI / Biometric Framing Rules

| Size Token | Physical Size (cm) | DPI | Output Pixels (W × H) | Default Head / Top Margin | Standard / Notes |
| :--- | :--- | :---: | :---: | :---: | :--- |
| `2x3` | `2.0 × 3.0 cm` | 600 | `472 × 709 px` | `56%` / `11%` | Ảnh thẻ 2×3 VN |
| `3x4` | `3.0 × 4.0 cm` | 600 | `709 × 945 px` | `56%` / `11%` | Ảnh thẻ 3×4 VN |
| `4x6` | `4.0 × 6.0 cm` | 600 | `945 × 1417 px` | `54%` / `10%` | Ảnh thẻ 4×6 VN |
| **`3.5x4.5`** | **`3.5 × 4.5 cm`** | **600** | **`827 × 1063 px`** | **`34.5 mm` (`76.7%`) / `3.0 mm` (`6.7%`)** | **Visa Châu Âu / Schengen** — xem [eu_visa_35x45.md](./references/eu_visa_35x45.md) |
| **`5x5`** | **`5.08 × 5.08 cm`** | **300** | **`600 × 600 px`** | **`60%` / `10%`** | **Visa Mỹ (2×2 inch @ 300 DPI)** |
| Custom `RxC` | `R × C cm` | 600 | `round(R/2.54*600) × round(C/2.54*600)` | `56%` / `11%` | Ví dụ `3.3x4.8`, `4x5` |

Users may select **one or multiple sizes in a single run** (e.g., `3.5x4.5` and `5x5` at once).

> **Quan trọng khi crop `3.5x4.5` (Visa Châu Âu / Schengen)**: Luôn đọc thêm [references/eu_visa_35x45.md](./references/eu_visa_35x45.md) để áp dụng đúng quy chuẩn `34.5 mm` đầu (dải `32–36 mm`), `3.0 mm` lề trên, quy tắc tóc cao, và checklist cảnh báo rủi ro hồ sơ Schengen.

## Step 1: Confirm Target Size(s)

If the user has not yet selected Stage 2 size(s), ask via `ask_question` with `is_multi_select: true`:
- `3x4 (3×4 cm @ 600 DPI)`
- `4x6 (4×6 cm @ 600 DPI)`
- `2x3 (2×3 cm @ 600 DPI)`
- `3.5x4.5 (Visa Châu Âu 35×45 mm @ 600 DPI — đầu 34.5 mm, lề trên 3 mm)`
- `5x5 (Visa Mỹ 5.08×5.08 cm @ 300 DPI)`
- `Dừng tại đây (chưa cần crop)`
*(User can also specify custom `RxC` cm via Other.)*

## Step 2: Visual Framing Inspection & Eye-Roll Check (Before Cropping)

Before running the crop script on a photo (or representative photos in a folder):
1. Inspect the Stage 1 image (`*_retouch.jpg`) with `read_file`.
2. Estimate normalized coordinates (`0.0` to `1.0`) of the subject:
   - `--center-x`: horizontal center along the nose bridge / midpoint between the eyes.
   - `--head-top`: Y position of the top of the hair/head.
   - `--chin-y`: Y position of the bottom of the chin.
   - Optional `--left-eye x,y` & `--right-eye x,y`: if the head tilts slightly, supply both pupil positions so the script straightens the eye line to `0.0°` automatically before cropping.
3. For `3.5x4.5` (EU Schengen Visa):
   - Do **not** override `--head-ratio` or `--top-margin-ratio` unless adjusting for extremely tall/voluminous hair (see [eu_visa_35x45.md](./references/eu_visa_35x45.md)); the script automatically targets **`34.5 mm` head height** and **`3.0 mm` top margin**.
   - Run a quick **Schengen Compliance Pre-Check** (neutral mouth closed, bright uniform backdrop, no eyeglass glare/obscured eyes, straight gaze). Still export the photo, but report any compliance warnings clearly to the user.

## Step 3: Run Crop Script + Biometric Grid Verification Loop

Run [crop_idphoto.py](./scripts/crop_idphoto.py), passing `--verify-grid <artifact_dir>/scratch/verify_grids` whenever cropping biometric visa sizes (`3.5x4.5`, `5x5`):

### Single Image Example (with biometric verification grid)
```bash
python3 .agents/skills/idphoto-crop/scripts/crop_idphoto.py \
  --input "/path/to/anh1_retouch.jpg" \
  --sizes 3.5x4.5 \
  --center-x 0.50 \
  --head-top 0.18 \
  --chin-y 0.56 \
  --verify-grid "/path/to/scratch/verify_grids"
```

### Biometric Self-Correction Loop (Mandatory for `3.5x4.5` & `5x5`)
1. Open the temporary grid image (`*_grid.jpg` inside `scratch/verify_grids/`) via `read_file`.
2. Verify millimeter alignment against the drawn ruler lines:
   - For **`3.5x4.5` (EU Schengen)**: top of hair aligns cleanly with the green **`TOP HAIR 3.0mm`** line; chin bottom aligns cleanly with **`CHIN 37.5mm (head 34.5mm)`** inside the cyan **`EU min 32mm`–`EU max 36mm`** zone; nose bridge aligns on the magenta **`CENTER 17.5mm`** axis.
   - For **`5x5` (US Visa)**: eyes sit squarely inside the cyan **`US eye band`** (`56%–69%` from bottom), head ~60% of frame height.
3. If off by `> 1 mm` (or face is slightly off-center / tilted), refine `--head-top`, `--chin-y`, `--center-x`, or `--left-eye`/`--right-eye` and re-run until the grid lines hit dead-on. *(The final user output `*_3.5x4.5.jpg` is always clean with NO grid lines.)*

### Folder Batch Example
```bash
python3 .agents/skills/idphoto-crop/scripts/crop_idphoto.py \
  --input "/path/to/KhachA_retouch" \
  --sizes 3x4 3.5x4.5
```
*(For folders where subjects stand at different positions, inspect each image and run per-file with tailored coordinates into the sibling folder `KhachA_retouch_<size>/` using `--output-dir`.)*

### Naming Rules Enforced Automatically
- Single file `/dir/tengoc_retouch.jpg` (or `tengoc_retouch_smoothskin.jpg`) + size `3.5x4.5` → `/dir/tengoc_retouch_3.5x4.5.jpg` (or `/dir/tengoc_retouch_smoothskin_3.5x4.5.jpg`)
- Folder `/dir/KhachA_retouch/` (or `KhachA_retouch_smoothskin/`) + size `3.5x4.5` → `/dir/KhachA_retouch_3.5x4.5/anh1_retouch_3.5x4.5.jpg` (or `/dir/KhachA_retouch_smoothskin_3.5x4.5/anh1_retouch_smoothskin_3.5x4.5.jpg`)

### Handling Tight Source Photos
If `crop_idphoto.py` reports `"framing_warning": true`:
- Inspect the output visually via `read_file`.
- Either refine parameters, pass `--allow-pad` ONLY if the backdrop is clean and uniform, or inform the user if extra headroom/shoulders are needed.

## Step 4: Final Visual & Metadata Verification

1. Open the clean cropped output file(s) with `read_file` to visually verify clean framing and zero artifacts.
2. Confirm directly from `crop_idphoto.py`'s JSON output (do **not** run extra standalone ICC check commands — `.agents/lib/color_srgb.py` already enforces sRGB ICC + Baseline JPEG `quality=100`, `subsampling=0`, `progressive=False` in one pass):
   - Exact pixel dimensions match the table (`827×1063 @ 600 DPI` for `3.5x4.5`; `600×600 @ 300 DPI` for `5x5`).
   - `icc_profile` confirms `sRGB` and format is `JPEG (Baseline, 4:4:4)`.
3. Present clickable file links + verified spec summary (+ any Schengen compliance warnings if applicable), then **immediately call `ask_question`** to transition to **Stage 3 (`idphoto-print-sheet`)** (NEVER ask in plain text):
   - **Single cropped file** (not yet tagged with `<số>tam`): bundle quick copy counts in 1 step *(built-in `Other` accepts any custom count like `6 tấm`, `12 tấm`)*:
     - `Xếp sheet — 4 tấm (Recommended)`
     - `Xếp sheet — 8 tấm`
     - `Xếp đầy 1 tờ (tự chọn khổ in)`
     - `Crop thêm kích thước khác`
     - `Dừng tại đây (hoàn tất)`
   - **Folder** (or multiple cropped files / files already tagged with `<số>tam`):
     - `So sánh 6 phương án xếp khổ in (GĐ3) (Recommended)`
     - `Crop thêm kích thước khác`
     - `Dừng tại đây (hoàn tất)`
