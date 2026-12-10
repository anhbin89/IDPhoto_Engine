---
name: idphoto-retouch
description: >-
  Use this skill for Stage 1 of IDPhoto_Engine: converting input photos (single file or folder)
  to sRGB, asking the user for backdrop color (#fafafa, #04a5d3, custom hex, or keep original),
  outfit option (keep original, white dress shirt, or custom), and retouch preset, then retouching
  via the image-generator subagent while strictly preserving identity and original pixel dimensions
  (output named tengoc_retouch.jpg, quality=100, subsampling=0, sRGB).
---

# Stage 1: ID Photo Retouch (`idphoto-retouch`)

This skill handles **Stage 1** of the IDPhoto_Engine pipeline: pre-converting input images to sRGB, performing studio-grade retouching + backdrop/outfit edits via the `image-generator` subagent, and finalizing outputs at the **exact original pixel dimensions** as `tengoc_retouch.jpg`.

## Step 1: Collect Stage 1 Configuration (Mandatory)

Before processing any image, ask the user in **one bundled `ask_question` call** (skip only items the user has already explicitly specified in their message):

1. **Màu phông nền**:
   - `Phông trắng (#fafafa)` *(Recommended)*
   - `Phông xanh (#04a5d3)`
   - `Giữ nguyên nền gốc (chỉ làm sạch/đều ánh sáng)`
   - *(User can type a custom hex color via Other)*
2. **Trang phục** *(strictly 3 choices)*:
   - `Giữ nguyên áo gốc`
   - `Áo sơ mi trắng` *(Recommended if casual/unsuitable clothing)*
   - `Áo khác tuỳ chọn (nhập mô tả ở Other)`
3. **Mức độ Retouch**:
   - `Chuẩn Studio (Mặc định)` *(Recommended)*
   - `Tự nhiên (nhẹ — hợp hộ chiếu/visa)`
   - `Kỹ lưỡng (chỉn chu cho hồ sơ/CV)`
   - *(User can add custom notes such as "khử chói kính", "trắng răng nhẹ", "xoá mụn cằm"...)*

If the input is a **folder** with multiple photos, apply the chosen settings to all images in the folder unless the user specifies per-file overrides.

## Step 2: Prepare sRGB Inputs & Manifest

Run [prep_srgb.py](./scripts/prep_srgb.py) on the user's input path (file or folder). Pass a temporary staging directory under `<artifact_dir>/scratch/stage1_staging` (or `/tmp/idphoto_stage1`).

```bash
python3 .agents/skills/idphoto-retouch/scripts/prep_srgb.py \
  --input "/path/to/input_file_or_folder" \
  --work-dir "/tmp/idphoto_stage1"
```

What `prep_srgb.py` does:
- Discovers all supported images (`.jpg`, `.jpeg`, `.png`, `.webp`, `.tif`, `.tiff`, `.bmp`, `.heic`, `.heif`) recursively for folders.
- Uses macOS `sips` automatically for `.heic`/`.heif` inputs when Pillow cannot decode directly.
- Applies EXIF orientation (`exif_transpose`) so `(width, height)` is the true display orientation.
- Detects existing ICC profile and converts non-sRGB profiles (Display P3, Adobe RGB, ProPhoto, CMYK, Grayscale) accurately into **sRGB**.
- Writes a JSON manifest at `<work-dir>/manifest.json` containing each image's `original_path`, `staged_srgb_path`, `target_output_path` (`tengoc_retouch.jpg` or `TenFolder_retouch/.../anh_retouch.jpg`), `width`, `height`, `dpi`, and `source_profile`.

Never modify or overwrite the original input files.

## Step 3: Retouch with `image-generator` Subagent

For each entry in `manifest.json`, invoke the `image-generator` subagent to edit `staged_srgb_path` and save the edited result inside `<work-dir>/ai_outputs/`.

### Mandatory Prompt Construction Rules

Always include **all** of the following blocks in the brief sent to `image-generator`:

1. **Identity & Framing Lock (Non-Negotiable)**:
   - *"Edit the provided reference portrait photo directly. Preserve 100% of the subject's exact facial identity, bone structure, eye/nose/mouth/ear shapes, facial proportions, permanent moles/birthmarks, hair shape, and natural age. Keep the exact same camera framing, head size, pose, and composition as the input image so the output matches the original aspect ratio and dimensions."*
2. **Retouch Preset Block**:
   - **Tự nhiên**: *"Apply very subtle, realistic ID-photo retouching suitable for strict passport/visa standards: gentle exposure and white-balance correction, even natural skin tone, very light blemish and shine reduction while fully preserving real skin texture and pores, subtle softening of under-eye shadows (~30-40%), and clean tidy stray hairs."*
   - **Chuẩn Studio (Default)**: *"Apply balanced, photorealistic professional studio ID-photo retouching: even studio lighting and accurate natural skin tone, natural skin smoothing that preserves realistic pores and skin texture (never plastic or airbrushed), reduce temporary blemishes and forehead/nose oil shine, reduce under-eye dark circles and puffiness by 50-70% for a fresh rested look, add a very subtle natural healthy rosy tint to the lips, tidy stray flyaway hairs around the silhouette and neaten collar wrinkles, and subtly straighten minor head/shoulder tilt if needed."*
   - **Kỹ lưỡng**: *"Apply polished professional studio portrait retouching for CV/application photos while strictly keeping realistic skin texture (never waxy/plastic): balanced studio lighting, smoother more even skin complexion removing temporary blemishes and shine, brighten eyes subtly and reduce under-eye dark circles by 70-80%, add a clean natural fresh lip tint, neatly clean stray flyaway hairs and clothing creases."*
   - Append any custom user notes (e.g. *"remove eyeglass lens glare cleanly while keeping natural eyes behind the lenses"*, *"very subtle natural teeth brightening"*).
3. **Backdrop Block** *(Natural Studio Lighting — No Hard Cutout)*:
   - If `#fafafa` (Phông trắng): *"Replace the background with a clean, evenly lit off-white studio ID-photo backdrop closely matching hex #fafafa, with soft natural studio lighting and realistic hair-edge blending (no harsh cutout edges)."*
   - If `#04a5d3` (Phông xanh): *"Replace the background with a clean, evenly lit studio blue ID-photo backdrop closely matching hex #04a5d3, with soft natural studio lighting and realistic hair-edge blending (no harsh cutout edges)."*
   - If custom hex `#RRGGBB`: *"Replace the background with a clean, evenly lit studio ID-photo backdrop closely matching hex #RRGGBB, with soft natural studio lighting and realistic hair-edge blending."*
   - If keeping original: *"Keep the original background, only cleaning up distracting marks and evening out harsh shadows naturally."*
4. **Outfit Block**:
   - If keeping original: *"Keep the subject's original clothing intact, only neatening minor wrinkles and aligning the collar cleanly."*
   - If `Áo sơ mi trắng`: *"Replace the subject's top with a crisp, neat, well-fitting classic white collared dress shirt appropriate for the subject's gender and shoulder frame, matching the studio lighting naturally without altering the neck, collarbone, or shoulders unnaturally."*
   - If custom outfit: describe the user's exact outfit cleanly with natural studio lighting and realistic collar/shoulder fit.

> **Tip for folders (batch)**: When processing multiple images in a folder, process them cleanly (or in parallel subagent batches of 2–3) and track each file's `ai_output_path`.

## Step 4: Finalize Exact Original Dimensions, sRGB & Quality=100

Run [finalize_retouch.py](./scripts/finalize_retouch.py) to match each AI-edited image back to the **exact original `(width, height)`**, embed the **sRGB ICC profile**, and save to `target_output_path` (`tengoc_retouch.jpg`) with `quality=100, subsampling=0`:

```bash
python3 .agents/skills/idphoto-retouch/scripts/finalize_retouch.py \
  --ai-image "/tmp/idphoto_stage1/ai_outputs/edited.png" \
  --target-output "/path/to/tengoc_retouch.jpg" \
  --width <original_width> \
  --height <original_height> \
  --dpi <original_dpi_or_300>
```

## Step 5: Visual Inspection & Mandatory Checkpoint

1. Visually inspect the finalized `*_retouch.jpg` image(s) using `read_file` to verify:
   - Subject identity is 100% preserved.
   - Skin texture looks natural (no plastic look), dark circles/lips/flyaway hair look clean.
   - Hair edges blend naturally against the studio backdrop.
   - Shirt collar/shoulders (if swapped) look natural and symmetric.
2. **STOP and report to the user**:
   - Provide clickable links to all `*_retouch.jpg` output files (plus verified dimensions `W × H`, `sRGB`, `quality=100`).
   - Ask the user to approve the Stage 1 result (or tell you what to tweak) AND choose **1 or more Stage 2 crop sizes** (`2x3`, `3x4`, `4x6`, `3.5x4.5`, `5x5 [5.08×5.08cm @ 300 DPI]`, or custom `RxC` cm) before proceeding to the `idphoto-crop` skill.
