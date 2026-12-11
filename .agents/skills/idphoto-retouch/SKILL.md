---
name: idphoto-retouch
description: >-
  Use this skill for Stage 1 of IDPhoto_Engine: converting input photos (single file or folder)
  to sRGB, asking the user for backdrop color (#fafafa, #04a5d3, custom hex, or keep original),
  outfit option (keep original, white dress shirt, or custom), and retouch preset, then retouching
  via the image-generator subagent with soft low-contrast Vietnamese studio beauty lighting while
  strictly preserving identity and original pixel dimensions (output named tengoc_retouch.jpg,
  quality=100, subsampling=0, sRGB).
---

# Stage 1: ID Photo Retouch (`idphoto-retouch`)

This skill handles **Stage 1** of the IDPhoto_Engine pipeline: pre-converting input images to sRGB, inspecting the subject visually, performing Vietnamese studio-grade retouching + backdrop/outfit edits via the `image-generator` subagent, and finalizing outputs at the **exact original pixel dimensions** as `tengoc_retouch.jpg`.

## Step 1: Collect Stage 1 Configuration (Mandatory)

Before processing any image, ask the user in **one bundled `ask_question` call** (skip only items the user has already explicitly specified in their message):

1. **Màu phông nền**:
   - `Phông trắng (#fafafa)` *(Recommended)*
   - `Phông xanh (#04a5d3)`
   - `Giữ nguyên nền gốc (chỉ làm sạch/đều ánh sáng)`
   - *(User can type a custom hex color via Other)*
2. **Trang phục** *(strictly 3 choices)*:
   - `Áo sơ mi trắng` *(Recommended if casual/unsuitable clothing)*
   - `Giữ nguyên áo gốc`
   - `Áo khác tuỳ chọn (nhập mô tả ở Other)`
3. **Mức độ Retouch**:
   - `Chuẩn Studio (Mặc định)` *(Recommended)*
   - `Tự nhiên (nhẹ — hợp hộ chiếu/visa)`
   - `Kỹ lưỡng (chỉn chu cho hồ sơ/CV)`
   - *(User can add custom notes such as "khử chói kính", "trắng răng nhẹ", "xoá mụn cằm"...)*

If the input is a **folder** with multiple photos, apply the chosen settings to all images in the folder unless the user specifies per-file overrides.

## Step 2: Prepare sRGB Inputs & Visual Pre-Inspection

Run [prep_srgb.py](./scripts/prep_srgb.py) on the user's input path (file or folder). Always stage working copies inside the project workspace under `.tmp_staging/<job_name>` (so the `image-generator` subagent always has direct read permission on the first try — delete `.tmp_staging` cleanly right after Step 4 completes):

```bash
python3 .agents/skills/idphoto-retouch/scripts/prep_srgb.py \
  --input "/path/to/input_file_or_folder" \
  --work-dir "/Users/anhbin/Pictures/Project/IDPhoto_Engine/.tmp_staging/<job_name>"
```

What `prep_srgb.py` does (using shared `.agents/lib/image_io.py` & `.agents/lib/color_srgb.py`, auto-using `.venv`, UTF-8, `MAX_IMAGE_PIXELS=None`):
- Discovers all supported images (`.psd`, `.psb`, `.jpg`, `.jpeg`, `.jfif`, `.png`, `.webp`, `.tif`, `.tiff`, `.bmp`, `.gif`, `.heic`, `.heif`) recursively for folders, skipping hidden files/dirs (`.*`, `._*`) and system junk (`.DS_Store`, `Thumbs.db`, `desktop.ini`).
- Decodes HEIC/HEIF via `pillow-heif` (with macOS `sips` fallback) and PSD/PSB via `psd-tools`.
- Applies EXIF orientation (`exif_transpose`) so `(width, height)` is the true display orientation.
- Normalizes any input color space (`Display P3`, `Adobe RGB`, `CMYK`, `LAB`, `Grayscale`, `16-bit`, alpha channels...) to **sRGB (RGB 8-bit)** using **Relative Colorimetric + BPC** (fast-path skipping redundant transforms when already pipeline sRGB; untagged RGB/Grayscale treated as sRGB; untagged CMYK via system CMYK profile; alpha flattened onto `#FFFFFF` after color conversion; corrupt ICC falls back with warning without halting batch).
- Saves staged Baseline JPEG (`quality=100`, `subsampling=0`, `progressive=False`, `sRGB ICC`) and writes `<work-dir>/manifest.json`.

> **Không kiểm tra ICC thủ công rời rạc**: Không chạy thêm lệnh kiểm tra ICC trước hoặc sau `prep_srgb.py` — script đã tự động chuẩn hóa và nhúng `sRGB ICC` trong 1 lượt.

**Mandatory Visual Pre-Inspection**: Before writing the prompt for `image-generator`, open each `staged_srgb_path` via `read_file` to observe the subject's gender, age, hairstyle, pale/gray crown roots, glasses, necklaces, distinctive identity moles, and specific skin blemishes/eye bags so the prompt targets real details on the first try.

Never modify or overwrite the original input files.

## Step 3: Retouch with `image-generator` Subagent

For each entry in `manifest.json`, invoke the `image-generator` subagent referencing the staged file inside `.tmp_staging/<job_name>/staged_srgb/`.

### Mandatory Prompt Construction Rules

Always include **all** of the following blocks in the brief sent to `image-generator`:

1. **Identity & STRICT Full-Frame Anti-Crop Lock (Non-Negotiable)**:
   - *"Edit the provided reference portrait photo directly. Preserve 100% of the subject's exact facial identity, bone structure, exact eye/eyebrow/nose/mouth/ear shapes, facial proportions, distinctive permanent identity moles/birthmarks, hairstyle shape, and authentic likeness. CRITICAL FRAMING RULE: Preserve 100% of the exact original wide camera framing, camera distance, zoom level, head-to-frame proportion, full empty headroom above the hair, and full shoulders/arms/chest/torso visible in the input photo. DO NOT zoom in, DO NOT crop tighter, and DO NOT reframe into a close-up passport/ID headshot — keep all original margins wide and uncropped so the photo can later be cropped into multiple aspect ratios."*
2. **Global Vietnamese Studio Lighting, Anti-Harsh-Contrast & Natural-Lashes Rule (Always Include in ALL Presets)**:
   - *"Use soft, diffused frontal studio beauty lighting with LOW harsh micro-contrast on skin folds and wrinkles (NEVER apply gritty clarity/high-contrast sharpening that accentuates creases or pores). Match brightness and skin tone seamlessly across both the face and neck. CRITICAL EYE/LASH RULE: Keep the subject's exact natural eyelashes and eye makeup from the original photo — NEVER add false eyelashes, lash extensions, thick/long mascara, or heavy eyeliner in any preset unless explicitly requested."*
3. **Retouch Preset Block (3 Calibrated Tiers)**:
   - **Tự nhiên *(Hộ chiếu / Visa khắt khe)***:
     - *"Apply subtle, realistic ID-photo retouching suitable for strict passport/visa standards: gentle balanced studio exposure and neutral white-balance correction, clean even natural skin tone across face and neck, light temporary blemish and oil-shine reduction while fully preserving real skin texture and pores, soft lifting of harsh shadows inside under-eye areas (~35–40%), and clean tidy stray flyaway hairs."*
   - **Chuẩn Studio *(Mặc định — Chuẩn ảnh thẻ sáng mịn tự nhiên)***:
     - *"Apply clean, flattering Vietnamese photo-studio retouching: soft diffused beauty lighting, smooth and brighten the complexion cleanly to a luminous, natural light rosy-ivory tone ('sáng mịn trắng hồng nhẹ') matched evenly across face and neck while preserving fine realistic skin texture (never plastic or waxy); fade temporary blemishes, oil shine, freckles, and uneven pigmentation by ~65–75% (while keeping distinctive identity moles intact); soften under-eye bags and dark circles by ~65–70%; softly lift dark contrast in forehead, eye-corner, nasolabial, and neck lines by ~45–50%; brighten eyes subtly; add a gentle natural healthy rosy lip tint; neatly tidy stray flyaway hairs; subtly blend exposed pale/gray roots at the crown/front hairline into the main hair color (unless the subject has naturally uniform gray/white hair); and straighten minor head/shoulder tilt if needed."*
   - **Kỹ lưỡng *(Làm đẹp tiệm ảnh VN cho hồ sơ / CV)***:
     - *"Apply polished high-end Vietnamese beauty-studio retouching (soft frequency-separation look) while keeping 100% authentic likeness and subtle natural skin realism (never cartoonish): brighten and shift the complexion noticeably fairer, fresher, and more luminous with a healthy rosy-ivory/rosy-pink studio tone ('da sáng mịn, trắng hồng') seamlessly matched across both face and neck (removing dull yellowish/tan cast); cleanly remove 85–95% of freckles, melasma patches, dark spots, and blemishes on cheeks/forehead/temples (still preserving clear distinctive identity moles); reduce under-eye bags, puffiness, and dark circles by ~75–85%; smoothly soften harsh forehead, nasolabial, and neck wrinkles by ~60–70% for a genuinely rested, radiant, flattering look; keep eyes crisp and bright; add a fresh flattering rosy-pink lip tint; neatly tidy stray hairs and blend exposed pale/gray hairline roots cleanly into the main hair tone."*
   - Append any custom user notes (e.g., *"remove eyeglass lens glare cleanly while keeping natural eyes behind the lenses"*, *"very subtle natural teeth brightening"*).
4. **Backdrop Block** *(Natural Studio Lighting — No Hard Cutout, No Auto-Zoom)*:
   - If `#fafafa` (Phông trắng): *"Replace the background with a clean, evenly lit off-white studio portrait backdrop closely matching hex #fafafa, with soft natural studio lighting and realistic fine hair-edge blending (no harsh cutout edges or wall shadows), while strictly keeping the full original wide framing without zooming in."*
   - If `#04a5d3` (Phông xanh): *"Replace the background with a clean, evenly lit studio blue portrait backdrop closely matching hex #04a5d3, with soft natural studio lighting and realistic fine hair-edge blending (no harsh cutout edges), while strictly keeping the full original wide framing without zooming in."*
   - If custom hex `#RRGGBB`: *"Replace the background with a clean, evenly lit studio portrait backdrop closely matching hex #RRGGBB, with soft natural studio lighting and realistic fine hair-edge blending, while strictly keeping the full original wide framing without zooming in."*
   - If keeping original: *"Keep the original background and full original wide framing, only cleaning up distracting marks/seams and evening out harsh shadows naturally."*
5. **Outfit & Accessory Block**:
   - If keeping original: *"Keep the subject's original clothing (and accessories/necklaces if any) completely intact, only neatening harsh fabric wrinkles and aligning the collar cleanly under soft studio lighting."*
   - If `Áo sơ mi trắng`: *"Completely replace the subject's top with a crisp, neat, well-fitting classic white collared button-up dress shirt tailored to the subject's gender (classic structured men's dress shirt vs elegant feminine collared white shirt with neat sleeves covering upper arms), with the **top collar button left comfortably unbuttoned** forming a clean, neat, modest open-collar V at the base of the throat (NEVER buttoned tightly all the way to the top neck button when not wearing a necktie), and cleanly remove distracting necklaces/pendants for a neat studio portrait look. Match the subject's exact shoulder frame, neck proportions, torso framing, and soft studio lighting naturally with realistic fabric texture and shading."*
   - If custom outfit: describe the user's exact outfit cleanly with natural studio lighting and realistic collar/shoulder fit.

### Refining Stage 1 (`v2` Iteration Rule)
When the user requests a tweak after reviewing `v1`:
- If **backdrop, outfit, hair, and identity in `v1` are already great** and the user only wants stronger/softer skin retouching or brighter rosy-ivory tone → stage `v1` inside `.tmp_staging/` and refine directly from `v1` so the approved shirt/backdrop/hair remain locked.
- If the user wants to fix **identity drift, outfit fit, or major hair/lighting issues** → regenerate cleanly from the original `staged_srgb_path`.

> **Tip for folders (batch)**: Process in small parallel subagent batches (2–3 at a time) and track each file's AI output path.

## Step 4: Finalize Full-Frame Uncropped Output, sRGB & Quality=100

Run [finalize_retouch.py](./scripts/finalize_retouch.py) to finalize each AI-edited image **WITHOUT EVER CROPPING** (if AI aspect ratio drifts slightly, it smoothly pads uniform top/side backdrop to match `(width, height)`, or preserves the full uncropped AI aspect ratio with a warning when shoulders touch side edges), normalize via shared `.agents/lib/color_srgb.py` (Relative Colorimetric + BPC), and save to `target_output_path` (`tengoc_retouch.jpg`) as **Baseline JPEG** (`progressive=False`, `quality=100`, `subsampling=0`, embedded `sRGB ICC`, preserved DPI). Do **not** run extra standalone commands to inspect ICC afterward — rely directly on the script's JSON output.

```bash
python3 .agents/skills/idphoto-retouch/scripts/finalize_retouch.py \
  --ai-image "<ai_generated_image_path>" \
  --target-output "/path/to/tengoc_retouch.jpg" \
  --width <original_width> \
  --height <original_height> \
  --dpi <original_dpi_or_300>
```

After finalizing, remove `/Users/anhbin/Pictures/Project/IDPhoto_Engine/.tmp_staging` so the workspace stays spotless.

## Step 5: Visual Inspection, Anti-Crop Verification & Mandatory Checkpoint

1. Visually inspect the finalized `*_retouch.jpg` image(s) using `read_file` and compare against the original framing:
   - **Full-Frame Anti-Crop Check**: Verify headroom above hair and width of shoulders/torso match the original wide framing (no accidental AI zoom-in or cropped margins; check `framing_drift_warning` from JSON). If the AI zoomed in tightly and cut headroom/shoulders, regenerate cleanly before presenting!
   - Subject identity & distinctive moles are 100% preserved.
   - Lighting is soft and flattering (no harsh wrinkle contrast), face & neck skin tones match cleanly, blemishes/eye bags are appropriately softened without looking plastic.
   - Hair edges blend naturally against the studio backdrop and exposed roots/flyaways look clean.
   - Shirt collar/shoulders (if swapped) look natural, symmetric, and free of leftover necklace artifacts.
2. **STOP, report & ask via `ask_question` (NEVER ask in plain text)**:
   - Provide clickable links to all `*_retouch.jpg` output files (plus verified dimensions `W × H`, `DPI`, `sRGB`, `quality=100`).
   - Immediately call `ask_question` (so the user clicks to continue or uses `Other` to submit revision notes without typing "tiếp"/"dừng" into chat):
     - `Duyệt → Xem preview Làm mịn da (GĐ1.5) (Recommended)`
     - `Duyệt → Bỏ qua làm mịn da, Crop ngay (GĐ2)`
     - `Dừng tại đây (chỉ giữ ảnh Retouch)`
     - *(User can type specific retouch tweaks in `Other` to trigger a `v2` pass.)*
   - Follow the user's choice immediately (`idphoto_smoothskin` preview, direct `idphoto-crop`, stop cleanly, or `v2` refinement).
