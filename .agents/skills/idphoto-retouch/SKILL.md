---
name: idphoto-retouch
description: >-
  Use this skill for Stage 1 of IDPhoto_Engine: fast sRGB/<=2MB staging (only converting when
  non-sRGB or untagged >2MB, resizing >2MB files to 2048px optimal Nano Banana ceiling), asking
  backdrop/outfit/retouch options (or running straight through in Express One-Shot mode when all
  options + "no preview" are specified), retouching via image-generator with Vietnamese studio
  beauty lighting while preserving full wide framing, and saving tengoc_retouch.jpg at Nano
  Banana's native resolution (no artificial upscaling, quality=100, subsampling=0, sRGB).
---

# Stage 1: ID Photo Retouch (`idphoto-retouch`)

This skill handles **Stage 1** of the IDPhoto_Engine pipeline: fast smart staging (`<= 2 MB` / `2048 px` optimal ceiling for Nano Banana), visual pre-inspection, Vietnamese studio-grade retouching + backdrop/outfit edits via the `image-generator` subagent, and finalizing outputs at **Nano Banana's native resolution** (never upscaling back to oversized 24–45 MP camera files and never cropping) as `tengoc_retouch.jpg`.

> **Express One-Shot Mode (Khách làm gấp)**: If the user's initial prompt already specifies the needed choices (backdrop, outfit, target crop size, etc. — defaulting to `Chuẩn Studio` retouch if omitted) AND states `"không cần preview"` / `"ko preview"` / `"chạy thẳng"` / `"làm gấp"`, skip all intermediate `ask_question` stops and run Stage 1 → Stage 2 (`idphoto-crop --mode crop --variant 1`) → Stage 3 (if print sheet requested) straight through in one uninterrupted flow!

## Step 1: Collect Stage 1 Configuration (Only Ask Unspecified Items)

Before processing any image, ask the user in **one bundled `ask_question` call** — **skip any item the user has already explicitly specified or implied in their prompt** (for example, `"visa Mỹ"` / `"hộ chiếu vn"` / `"visa Châu Âu"` automatically implies `Phông trắng (#ffffff)`, so do NOT re-ask backdrop):

1. **Màu phông nền** *(skip if backdrop or white-background visa/passport type already specified)*:
   - `Phông trắng (#ffffff)` *(Recommended — trắng tinh hoàn toàn 255, 255, 255 do Nano Banana xử lý)*
   - `Phông xanh (#04a5d3)`
   - `Giữ nguyên nền gốc (chỉ làm sạch/đều ánh sáng)`
   - *(User can type a custom hex color via Other)*
2. **Trang phục** *(strictly 3 choices — skip if already specified)*:
   - `Áo sơ mi trắng` *(Recommended if casual/unsuitable clothing)*
   - `Giữ nguyên áo gốc`
   - `Áo khác tuỳ chọn (nhập mô tả ở Other)`
3. **Mức độ Retouch** *(skip if already specified)*:
   - `Chuẩn Studio (Mặc định)` *(Recommended)*
   - `Tự nhiên (nhẹ — hợp hộ chiếu/visa)`
   - `Kỹ lưỡng (chỉn chu cho hồ sơ/CV)`
   - *(User can add custom notes such as "khử chói kính", "trắng răng nhẹ", "xoá mụn cằm"...)*

If the input is a **folder** with multiple photos, apply the chosen settings to all images in the folder unless the user specifies per-file overrides.

## Step 2: Prepare sRGB Inputs & Visual Pre-Inspection

Run [prep_srgb.py](./scripts/prep_srgb.py) on the user's input path (file or folder). Always stage working copies inside the project workspace under `.tmp_staging/<job_name>` (so the `image-generator` subagent always has direct read permission on the first try — delete `.tmp_staging` cleanly right after Step 4 completes):

```bash
.venv/bin/python .agents/skills/idphoto-retouch/scripts/prep_srgb.py \
  --input "/path/to/input_file_or_folder" \
  --work-dir "/Users/anhbin/Pictures/Project/IDPhoto_Engine/.tmp_staging/<job_name>"
```

What `prep_srgb.py` does (using shared `.agents/lib/image_io.py` & `.agents/lib/color_srgb.py`):
- **Zero-Decode Bypass (`~2 ms`)**: If an input `.jpg`/`.jpeg` is **`<= 2 MB`**, upright EXIF (`Orientation=1`), `RGB` mode, and already `sRGB` (or untagged RGB `<= 2 MB`), it copies bytes directly to staging without decoding or re-saving!
- **Smart Resize + sRGB Convert (`> 2 MB` or non-sRGB / non-JPEG / EXIF-rotated)**:
  - Only converts color when non-sRGB (`Display P3`, `Adobe RGB`, `CMYK`, `LAB`, `Grayscale`, alpha...) or untagged `> 2 MB`.
  - Whenever file size **`> 2 MB`** and long edge `> 2048 px`, resizes down to **`2048 px`** (Nano Banana's optimal processing ceiling) **before** running ICC `profileToProfile` (making color conversion & AI upload up to 10× faster).
- Writes `<work-dir>/manifest.json` with original `(width, height)` aspect reference and compact `staged_srgb_path`.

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
   - If `#ffffff` (Phông trắng): *"Replace the background with a completely pure, evenly lit solid white studio portrait backdrop matching exact hex #ffffff (RGB 255, 255, 255) with zero gray cast, no wall shadows, and soft natural fine hair-edge blending (no harsh cutout edges), while strictly keeping the full original wide framing without zooming in. If the subject wears a white shirt, preserve gentle natural fabric shading and subtle shoulder/collar edge definition so the white shirt remains cleanly distinguishable against the pure #ffffff white background."*
   - If `#04a5d3` (Phông xanh): *"Replace the background with a clean, evenly lit studio blue portrait backdrop closely matching hex #04a5d3, with soft natural studio lighting and realistic fine hair-edge blending (no harsh cutout edges), while strictly keeping the full original wide framing without zooming in."*
   - If custom hex `#RRGGBB`: *"Replace the background with a clean, evenly lit studio portrait backdrop closely matching hex #RRGGBB, with soft natural studio lighting and realistic fine hair-edge blending, while strictly keeping the full original wide framing without zooming in."*
   - If keeping original: *"Keep the original background and full original wide framing, only cleaning up distracting marks/seams and evening out harsh shadows naturally."*
5. **Outfit & Accessory Block**:
   - If keeping original: *"Keep the subject's original clothing (and accessories/necklaces if any) completely intact, only neatening harsh fabric wrinkles and aligning the collar cleanly under soft studio lighting."*
   - If `Áo sơ mi trắng`: *"Completely replace the subject's top with a crisp, neat, well-fitting classic white collared button-up dress shirt tailored to the subject's gender (classic structured men's dress shirt vs elegant feminine collared white shirt with neat sleeves covering upper arms). STRICT COLLAR & BUTTON RULE: Button the shirt neatly and firmly all the way up through the second button right at the base of the throat/collarbone, leaving ONLY the single very top collar button very slightly unbuttoned to form a tiny, tidy, formal, modest opening at the base of the neck — NEVER unbutton the second button, NEVER create a wide/deep V-neck, and NEVER expose the upper chest (unless the user explicitly requests all buttons closed including the top collar button). Cleanly remove distracting necklaces/pendants for a neat studio portrait look. Match the subject's exact shoulder frame, neck proportions, torso framing, and soft studio lighting naturally with realistic fabric texture and shading."*
   - If custom outfit: describe the user's exact outfit cleanly with natural studio lighting and realistic collar/shoulder fit.

### Refining Stage 1 (`_retouch_2`, `_retouch_3`... Non-Overwriting Rule)
Keep `.tmp_staging` intact until Stage 1 is approved, or re-stage cleanly if needed. When the user requests a tweak after reviewing `v1` (`tengoc_retouch.jpg`):
- **Never overwrite `tengoc_retouch.jpg`!** `finalize_retouch.py` automatically saves subsequent revisions as `tengoc_retouch_2.jpg`, `tengoc_retouch_3.jpg`, etc., keeping every version available side-by-side.
- If **backdrop, outfit, hair, and identity in `v1` are already great** and the user only wants stronger/softer skin retouching or brighter rosy-ivory tone → stage `v1` inside `.tmp_staging/` and refine directly from `v1` so the approved shirt/backdrop/hair remain locked.
- If the user wants to fix **identity drift, outfit fit, or major hair/lighting issues** → regenerate cleanly from the original `staged_srgb_path`.

> **Tip for folders (batch)**: Process in small parallel subagent batches (2–3 at a time) and track each file's AI output path.

## Step 4: Finalize Native Nano Banana Resolution (No Upscaling, No Cropping, Auto-Versioning, sRGB & Quality=100)

Run [finalize_retouch.py](./scripts/finalize_retouch.py) to save each AI-edited image at **Nano Banana's native resolution** (capped reasonably at `2400 px` long edge if ever larger — **NEVER upscaling back to old huge camera dimensions** and **NEVER cropping**; `--width` and `--height` are used strictly as aspect-ratio reference for smooth top/side backdrop padding if AI ratio drifted slightly), saving to `target_output_path` (`tengoc_retouch.jpg`, automatically auto-versioning to `tengoc_retouch_2.jpg`, `tengoc_retouch_3.jpg`... if that path already exists unless `--overwrite` is passed) as **Baseline JPEG** (`progressive=False`, `quality=100`, `subsampling=0`, embedded `sRGB ICC`, preserved DPI):

```bash
.venv/bin/python .agents/skills/idphoto-retouch/scripts/finalize_retouch.py \
  --ai-image "<ai_generated_image_path>" \
  --target-output "/path/to/tengoc_retouch.jpg" \
  --width <original_width> \
  --height <original_height> \
  --dpi <original_dpi_or_300>
```

After finalizing and Stage 1 approval, remove `/Users/anhbin/Pictures/Project/IDPhoto_Engine/.tmp_staging`. Copy each preview to `<artifact_dir>/retouch_preview_v<N>.jpg` when displaying inline in chat.

## Step 5: Visual Inspection & Checkpoint (Always Wait for Stage 1 Approval Except Express One-Shot)

1. Visually inspect the finalized `*_retouch[_N].jpg` image(s) using `read_file`:
   - **Full-Frame Anti-Crop Check**: Verify headroom above hair and width of shoulders/torso match the original wide framing (no accidental AI zoom-in). If zoomed/cropped tightly, regenerate cleanly!
   - Subject identity, natural eyelashes, soft studio lighting, hair edges, and shirt collar look natural.
2. **If Express One-Shot Mode is active** (user explicitly stated `"không cần preview"` / `"ko preview"` / `"chạy thẳng"` / `"làm gấp"`):
   - Proceed **immediately** without stopping into **Stage 2 (`idphoto-crop --mode crop --variant 1`)** (and Stage 3 if requested)!
3. **Otherwise (Default — ALWAYS pause for Stage 1 approval, display inline & ask via `ask_question`)**:
   - Copy the saved output (`tengoc_retouch.jpg` or `tengoc_retouch_N.jpg`) to `<artifact_dir>/retouch_preview_v<N>.jpg`.
   - **MANDATORY CHAT DISPLAY RULE**: In the **same turn** right above `ask_question`, emit visible markdown text containing `![Kết quả Retouch](<artifact_dir>/retouch_preview_v<N>.jpg)` and clickable `[<ten_file>](file:///...)` link + verified dimensions. **NEVER call `ask_question` with empty text!**
   - Branch `ask_question` cleanly based on whether the prompt ALREADY specified target crop size(s):
     - **Case A — Crop size(s) ALREADY specified in prompt** (e.g., `"visa Mỹ"` → `5x5`, `"hộ chiếu vn"` → `4x6_hc`, `"3x4"`...):
       - **Do NOT ask which crop size to pick!** Call `ask_question` (`is_multi_select: false`) to approve Stage 1 version:
         - `Duyệt bản hiện tại (*_retouch[_N].jpg) → sang Crop <size> (Recommended)`
         - *(Only when `N >= 2`, list earlier kept versions so user can pick e.g. `Chọn bản đầu tiên (*_retouch.jpg) → sang Crop <size>`, `Chọn bản *_retouch_2.jpg → sang Crop <size>`...)*
         - `Dừng tại đây (chỉ giữ ảnh Retouch)`
         - *(User can type retouch revision notes in `Other` to generate the next `_retouch_<N+1>.jpg` version)*
     - **Case B — Crop size(s) NOT yet specified in prompt**:
       - Call `ask_question` (`is_multi_select: true`) bundling Stage 1 version approval & Stage 2 target crop size selection *(user can type retouch revision notes in `Other` to generate `_retouch_<N+1>.jpg`; when `N >= 2`, also include options or let user pick between `*_retouch.jpg` and `*_retouch_N.jpg`)*:
         - `Duyệt → Crop 3x4 (3×4 cm @ 600 DPI) (Recommended)`
         - `Duyệt → Crop 4x6 (Ảnh thẻ 4×6 cm thường @ 600 DPI)`
         - `Duyệt → Crop 4x6_hc (Hộ chiếu VN 4×6 @ 600 DPI — mặt 75%, nền #ffffff)`
         - `Duyệt → Crop 2x3 (2×3 cm @ 900 DPI)`
         - `Duyệt → Crop 3.5x4.5 (Visa Châu Âu @ 600 DPI)`
         - `Duyệt → Crop 5x5 (Visa Mỹ 2×2 in @ 300 DPI, ≤ 240 KB)`
         - `Dừng tại đây (chỉ giữ ảnh Retouch)`
   - Pass the **exact approved retouch file path** (e.g. `tengoc_retouch.jpg` or `tengoc_retouch_2.jpg`) into Stage 2 so the cropped output keeps its exact stem (`tengoc_retouch_2_5x5.jpg`).
