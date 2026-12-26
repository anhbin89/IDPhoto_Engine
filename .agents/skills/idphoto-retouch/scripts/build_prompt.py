#!/usr/bin/env python3
"""
Stage 1 Prompt Builder CLI for IDPhoto_Engine (`idphoto-retouch`).
Pure Python stdlib (zero Pillow/OpenCV import, instant startup on macOS & Windows).

Assembles the exact 5-block Nano Banana prompt without forcing the agent to carry
or re-emit ~12 KB of English prompt templates on every Stage 1 turn.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

_SCRIPT_DIR = Path(__file__).resolve().parent
_LIB_DIR = _SCRIPT_DIR.parents[2] / "lib"
if str(_LIB_DIR) not in sys.path:
    sys.path.insert(0, str(_LIB_DIR))

from image_io import configure_utf8_io  # noqa: E402

BLOCK_1_IDENTITY_LOCK = (
    "Edit the provided reference portrait photo directly. Preserve 100% of the subject's exact "
    "facial identity, bone structure, exact eye/eyebrow/nose/mouth/ear shapes, facial proportions, "
    "distinctive permanent identity moles/birthmarks, hairstyle shape, and authentic likeness. "
    "CRITICAL FRAMING RULE: Preserve 100% of the exact original wide camera framing, camera distance, "
    "zoom level, head-to-frame proportion, full empty headroom above the hair, and full "
    "shoulders/arms/chest/torso visible in the input photo. DO NOT zoom in, DO NOT crop tighter, "
    "and DO NOT reframe into a close-up passport/ID headshot — keep all original margins wide and "
    "uncropped so the photo can later be cropped into multiple aspect ratios."
)

BLOCK_2_LIGHTING_AND_LASHES = (
    "Use soft, diffused frontal studio beauty lighting with LOW harsh micro-contrast on skin folds "
    "and wrinkles (NEVER apply gritty clarity/high-contrast sharpening that accentuates creases or pores). "
    "Match brightness and skin tone seamlessly across both the face and neck. "
    "CRITICAL EYE/LASH RULE: Keep the subject's exact natural eyelashes and eye makeup from the original "
    "photo — NEVER add false eyelashes, lash extensions, thick/long mascara, or heavy eyeliner in any "
    "preset unless explicitly requested."
)

PRESET_RETOUCH: dict[str, str] = {
    "studio": (
        "Apply clean, flattering Vietnamese photo-studio retouching: soft diffused beauty lighting, "
        "smooth and brighten the complexion cleanly to a luminous, natural light rosy-ivory tone "
        "('sáng mịn trắng hồng nhẹ') matched evenly across face and neck while preserving fine realistic "
        "skin texture (never plastic or waxy); fade temporary blemishes, oil shine, freckles, and uneven "
        "pigmentation by ~65–75% (while keeping distinctive identity moles intact); soften under-eye bags "
        "and dark circles by ~65–70%; softly lift dark contrast in forehead, eye-corner, nasolabial, and "
        "neck lines by ~45–50%; brighten eyes subtly; add a gentle natural healthy rosy lip tint; neatly "
        "tidy stray flyaway hairs; subtly blend exposed pale/gray roots at the crown/front hairline into "
        "the main hair color (unless the subject has naturally uniform gray/white hair); and straighten "
        "minor head/shoulder tilt if needed."
    ),
    "thorough": (
        "Apply polished high-end Vietnamese beauty-studio retouching (soft frequency-separation look) "
        "while keeping 100% authentic likeness and subtle natural skin realism (never cartoonish): brighten "
        "and shift the complexion noticeably fairer, fresher, and more luminous with a healthy "
        "rosy-ivory/rosy-pink studio tone ('da sáng mịn, trắng hồng') seamlessly matched across both face "
        "and neck (removing dull yellowish/tan cast); cleanly remove 85–95% of freckles, melasma patches, "
        "dark spots, and blemishes on cheeks/forehead/temples (still preserving clear distinctive identity "
        "moles); reduce under-eye bags, puffiness, and dark circles by ~75–85%; smoothly soften harsh "
        "forehead, nasolabial, and neck wrinkles by ~60–70% for a genuinely rested, radiant, flattering look; "
        "keep eyes crisp and bright; add a fresh flattering rosy-pink lip tint; neatly tidy stray hairs and "
        "blend exposed pale/gray hairline roots cleanly into the main hair tone."
    ),
    "natural": (
        "Apply subtle, realistic ID-photo retouching suitable for strict passport/visa standards: gentle "
        "balanced studio exposure and neutral white-balance correction, clean even natural skin tone across "
        "face and neck, light temporary blemish and oil-shine reduction while fully preserving real skin "
        "texture and pores, soft lifting of harsh shadows inside under-eye areas (~35–40%), and clean tidy "
        "stray flyaway hairs."
    ),
}

PRESET_GLASSES_SUFFIX = (
    "If the subject wears eyeglasses, cleanly reduce harsh lens glare while keeping the glasses and natural eyes intact."
)

CUSTOM_SKIN: dict[str, str] = {
    "studio": (
        "Smooth and brighten the complexion cleanly to a luminous, natural light rosy-ivory tone "
        "('sáng mịn trắng hồng nhẹ') matched evenly across face and neck while preserving fine realistic "
        "skin texture (never plastic or waxy)."
    ),
    "natural": (
        "Apply gentle balanced studio exposure, neutral white-balance, and clean even natural skin tone "
        "across face and neck while fully preserving real skin texture and pores."
    ),
    "thorough": (
        "Brighten and shift the complexion noticeably fairer, fresher, and more luminous with a healthy "
        "rosy-ivory/rosy-pink studio tone ('da sáng mịn, trắng hồng') seamlessly matched across face and "
        "neck, removing dull yellowish/tan cast while keeping subtle realistic skin texture."
    ),
    "none": (
        "Keep the subject's original skin texture and tone completely intact, only correcting overall "
        "exposure and neutral white balance."
    ),
}

CUSTOM_FACE: dict[str, str] = {
    "blemish": (
        "Cleanly remove temporary blemishes, oil shine, freckles, and dark spots while strictly "
        "preserving distinctive permanent identity moles."
    ),
    "eyebags": "Soften under-eye bags, puffiness, and dark circles naturally (~65–75%).",
    "wrinkles": (
        "Softly lift harsh contrast in forehead, eye-corner, nasolabial, and neck lines (~50–60%) "
        "for a naturally rested look."
    ),
    "eyes_lips": "Brighten eyes subtly and add a gentle natural healthy rosy lip tint.",
    "teeth": "Apply very subtle natural teeth brightening.",
}

CUSTOM_HAIR: dict[str, str] = {
    "flyaways": "Neatly tidy stray flyaway hairs.",
    "roots": "Subtly blend exposed pale/gray roots at the crown and front hairline into the main hair color.",
    "posture": "Subtly straighten minor head and shoulder tilt to level posture.",
    "bangs": "Neatly tidy forehead bangs so the eyes and eyebrows are clearly visible.",
}

CUSTOM_ACC: dict[str, str] = {
    "deglare": (
        "Cleanly remove harsh eyeglass lens glare/reflections while keeping the frames and natural eyes "
        "clearly visible behind the lenses."
    ),
    "remove_glasses": (
        "Cleanly remove the eyeglasses completely and reconstruct natural, authentic eyes, eyebrows, "
        "nose bridge, and skin underneath matching the subject's exact likeness."
    ),
    "remove_jewelry": "Cleanly remove necklaces, pendants, and earrings for a neat studio portrait look.",
    "button_all": "Button ALL shirt buttons neatly and firmly all the way up including the very top collar button.",
}

BG_WHITE = (
    "Replace the background with a completely pure, evenly lit solid white studio portrait backdrop "
    "matching exact hex #ffffff (RGB 255, 255, 255) with zero gray cast, no wall shadows, and soft natural "
    "fine hair-edge blending (no harsh cutout edges). If the subject wears a white shirt, preserve gentle "
    "natural fabric shading and subtle shoulder/collar edge definition so the white shirt remains cleanly "
    "distinguishable against the pure #ffffff white background."
)

BG_BLUE = (
    "Replace the background with a clean, evenly lit studio blue portrait backdrop closely matching hex "
    "#04a5d3, with soft natural studio lighting and realistic fine hair-edge blending (no harsh cutout edges)."
)

BG_KEEP = (
    "Keep the original background intact, only cleaning up distracting marks/seams and evening out "
    "harsh shadows naturally."
)

OUTFIT_WHITE_SHIRT_DEFAULT_COLLAR = (
    "STRICT COLLAR & BUTTON RULE: Button the shirt neatly and firmly all the way up through the second "
    "button right at the base of the throat/collarbone, leaving ONLY the single very top collar button "
    "very slightly unbuttoned to form a tiny, tidy, formal, modest opening at the base of the neck — "
    "NEVER unbutton the second button, NEVER create a wide/deep V-neck, and NEVER expose the upper chest."
)

OUTFIT_WHITE_SHIRT_ALL_BUTTONED = (
    "STRICT COLLAR & BUTTON RULE: Button ALL shirt buttons neatly and firmly all the way up including "
    "the very top collar button."
)

HEX_COLOR_RE = re.compile(r"^#?([0-9a-fA-F]{6})$")


def _parse_multi(values: list[str] | None, allowed: set[str], flag_name: str) -> list[str]:
    if not values:
        return []
    out: list[str] = []
    for raw in values:
        for tok in raw.split(","):
            t = tok.strip().lower()
            if not t or t == "none":
                continue
            if t not in allowed:
                opts = ", ".join(sorted(allowed))
                raise ValueError(f"Giá trị không hợp lệ cho {flag_name}: '{t}'. Chọn trong: {opts}")
            if t not in out:
                out.append(t)
    return out


def _build_backdrop_block(bg: str) -> tuple[str, str]:
    raw = bg.strip()
    low = raw.lower()
    if low in ("white", "#fff", "#ffffff"):
        return BG_WHITE, "#ffffff"
    if low in ("blue", "#04a5d3"):
        return BG_BLUE, "#04a5d3"
    if low == "keep":
        return BG_KEEP, "keep"
    m = HEX_COLOR_RE.fullmatch(raw)
    if m:
        hx = f"#{m.group(1).lower()}"
        return (
            f"Replace the background with a clean, evenly lit studio portrait backdrop closely matching "
            f"hex {hx}, with soft natural studio lighting and realistic fine hair-edge blending.",
            hx,
        )
    raise ValueError(f"Màu phông không hợp lệ: '{bg}'. Dùng '#ffffff', '#04a5d3', 'keep', hoặc mã hex '#RRGGBB'.")


def _build_outfit_block(outfit: str, acc_items: list[str], is_customize: bool) -> tuple[str, str]:
    raw = outfit.strip()
    low = raw.lower()
    button_all = "button_all" in acc_items
    remove_jewelry = "remove_jewelry" in acc_items

    if low == "keep":
        if remove_jewelry:
            base = (
                "Keep the subject's original clothing completely intact (removing necklaces, pendants, "
                "and earrings as specified), only neatening harsh fabric wrinkles and aligning the collar "
                "cleanly under soft studio lighting."
            )
        else:
            base = (
                "Keep the subject's original clothing (and accessories/necklaces if any) completely intact, "
                "only neatening harsh fabric wrinkles and aligning the collar cleanly under soft studio lighting."
            )
        if button_all:
            base = f"{base} {CUSTOM_ACC['button_all']}"
        return base, "keep"

    if low in ("white_shirt", "white-shirt", "somi_trang"):
        collar_rule = OUTFIT_WHITE_SHIRT_ALL_BUTTONED if button_all else OUTFIT_WHITE_SHIRT_DEFAULT_COLLAR
        jewelry_clause = (
            " Cleanly remove distracting necklaces/pendants for a neat studio portrait look."
            if (not is_customize) or remove_jewelry
            else ""
        )
        return (
            "Completely replace the subject's top with a crisp, neat, well-fitting classic white collared "
            "button-up dress shirt tailored to the subject's gender (classic structured men's dress shirt "
            "vs elegant feminine collared white shirt with neat sleeves covering upper arms). "
            f"{collar_rule}{jewelry_clause} Match the subject's exact shoulder frame, neck proportions, "
            "torso framing, and soft studio lighting naturally with realistic fabric texture and shading."
        ), "white_shirt"

    collar_extra = f" {CUSTOM_ACC['button_all']}" if button_all else ""
    jewelry_extra = f" {CUSTOM_ACC['remove_jewelry']}" if remove_jewelry else ""
    return (
        f"Replace the subject's top with: {raw}. Match the subject's exact shoulder frame, neck proportions, "
        f"torso framing, and soft studio lighting naturally with realistic fabric texture and shading."
        f"{collar_extra}{jewelry_extra}"
    ), raw


def build_prompt(
    preset: str,
    bg: str,
    outfit: str,
    skin: str = "studio",
    face: list[str] | None = None,
    hair: list[str] | None = None,
    acc: list[str] | None = None,
    notes: str | None = None,
) -> tuple[str, dict]:
    preset = preset.strip().lower()
    is_customize = preset == "customize"

    face_items = _parse_multi(face, set(CUSTOM_FACE), "--face")
    hair_items = _parse_multi(hair, set(CUSTOM_HAIR), "--hair")
    acc_items = _parse_multi(acc, set(CUSTOM_ACC), "--acc")

    if is_customize:
        skin_key = skin.strip().lower()
        if skin_key not in CUSTOM_SKIN:
            raise ValueError(f"--skin không hợp lệ: '{skin}'. Chọn trong: {', '.join(CUSTOM_SKIN)}")
        parts = [CUSTOM_SKIN[skin_key]]
        parts.extend(CUSTOM_FACE[k] for k in face_items)
        parts.extend(CUSTOM_HAIR[k] for k in hair_items)
        # button_all & remove_jewelry được áp dụng trực tiếp vào Block 5 để không lặp hoặc mâu thuẫn với áo
        parts.extend(CUSTOM_ACC[k] for k in acc_items if k not in ("button_all", "remove_jewelry"))
        block_3 = " ".join(parts)
    else:
        if preset not in PRESET_RETOUCH:
            raise ValueError(f"--preset không hợp lệ: '{preset}'. Chọn trong: studio, thorough, natural, customize")
        block_3 = f"{PRESET_RETOUCH[preset]} {PRESET_GLASSES_SUFFIX}"

    if notes and notes.strip():
        block_3 = f"{block_3} Additional user request: {notes.strip()}"

    block_4, norm_bg = _build_backdrop_block(bg)
    block_5, norm_outfit = _build_outfit_block(outfit, acc_items, is_customize=is_customize)

    full_prompt = " ".join([BLOCK_1_IDENTITY_LOCK, BLOCK_2_LIGHTING_AND_LASHES, block_3, block_4, block_5])
    meta = {
        "preset": preset,
        "bg": norm_bg,
        "outfit": norm_outfit,
        "skin": skin if is_customize else preset,
        "face": face_items,
        "hair": hair_items,
        "acc": acc_items,
        "notes": notes.strip() if notes and notes.strip() else None,
        "prompt_length_chars": len(full_prompt),
        "prompt": full_prompt,
    }
    return full_prompt, meta


def main() -> None:
    configure_utf8_io()
    parser = argparse.ArgumentParser(
        description="Assemble the exact 5-block Nano Banana retouch prompt for Stage 1 (idphoto-retouch)."
    )
    parser.add_argument(
        "--preset",
        choices=["studio", "thorough", "natural", "customize"],
        default="studio",
        help="Retouch direction (default: studio).",
    )
    parser.add_argument(
        "--bg",
        default="#ffffff",
        help="Backdrop: '#ffffff', '#04a5d3', 'keep', or custom '#RRGGBB' (default: #ffffff).",
    )
    parser.add_argument(
        "--outfit",
        default="white_shirt",
        help="Outfit: 'white_shirt', 'keep', or custom outfit description (default: white_shirt).",
    )
    parser.add_argument(
        "--skin",
        choices=["studio", "natural", "thorough", "none"],
        default="studio",
        help="Customize Group 1: skin level (only used with --preset customize).",
    )
    parser.add_argument(
        "--face",
        nargs="*",
        default=None,
        help="Customize Group 2 (comma or space separated): blemish, eyebags, wrinkles, eyes_lips, teeth.",
    )
    parser.add_argument(
        "--hair",
        nargs="*",
        default=None,
        help="Customize Group 3 (comma or space separated): flyaways, roots, posture, bangs.",
    )
    parser.add_argument(
        "--acc",
        nargs="*",
        default=None,
        help="Customize Group 4 (comma or space separated): deglare, remove_glasses, remove_jewelry, button_all.",
    )
    parser.add_argument("--notes", default=None, help="Optional extra user note appended to Retouch Block.")
    parser.add_argument("--json", action="store_true", help="Output structured JSON instead of raw prompt text.")
    args = parser.parse_args()

    prompt, meta = build_prompt(
        preset=args.preset,
        bg=args.bg,
        outfit=args.outfit,
        skin=args.skin,
        face=args.face,
        hair=args.hair,
        acc=args.acc,
        notes=args.notes,
    )
    if args.json:
        print(json.dumps(meta, ensure_ascii=False, indent=2))
    else:
        print(prompt)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
