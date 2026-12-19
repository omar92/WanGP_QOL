"""Enhance quality presets: same-size cleanup, not upscaling.

Each preset is a plain-language card backed by a generic prompt and/or a
restorer processor run at multiplier 1.0. Prompts are intentionally generic
(no subject-specific wording) so they work on any image.
"""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

REALISTIC_PROMPT = (
    "Make only a subtle texture correction to this image: remove airbrushed, "
    "beautified or plastic-looking smoothness and restore natural, realistic "
    "surface texture. Where skin is present, add back fine natural skin texture "
    "with visible pores and very subtle grain. Preserve the original colours, "
    "skin tone, lighting, background and every existing detail and marking "
    "exactly; do not tan, recolour, relight or beautify anything. Keep exactly "
    "the same person, face and identity, expression, pose, clothing and "
    "composition unchanged, with sharp clean edges and no blur, noise or halo. "
    "Photorealistic, like a real photograph. Make no other changes."
)
REALISTIC_NEGATIVE = (
    "anime, cartoon, CGI, plastic skin, airbrushed, beautified, overly smooth "
    "skin, tanned skin, changed colours, changed lighting, blurry, noise, "
    "deformed, changed face, different person"
)
ANIMATION_PROMPT = (
    "Clean up this animation image only: remove noise, compression artifacts, "
    "blur and fuzzy edge halos, and restore crisp clean line art with smooth "
    "flat colours and clean cel shading. Keep exactly the same characters, "
    "faces, expressions, poses, clothing, composition, colours and background "
    "unchanged. No photorealistic texture, no skin pores, no film grain, no "
    "3D rendering. Make no other changes."
)
ANIMATION_NEGATIVE = (
    "photorealistic, realistic skin, skin pores, film grain, CGI, 3D render, "
    "noise, blurry, compression artifacts, changed face, different character, "
    "changed colours"
)
CGI_PROMPT = (
    "Clean up this 3D render only: remove noise, compression artifacts, blur "
    "and fuzzy edge halos, and restore a clean render finish with smooth "
    "shading, crisp edges and clean material detail. Keep exactly the same "
    "scene, characters, faces, expressions, poses, clothing, composition, "
    "colours, lighting and background unchanged. No photographic film grain, "
    "no flat 2D cartoon look. Make no other changes."
)
CGI_NEGATIVE = (
    "flat cartoon, 2D animation, film grain, noise, blurry, compression "
    "artifacts, changed face, different character, changed colours, "
    "changed lighting"
)

# Engine kinds:
#  restorer - WanGP postprocess processor at multiplier 1.0 (same size)
#  edit     - reference-edit model with the preset's generic prompt
PRESETS: list[dict[str, Any]] = [
    {
        "id": "realistic",
        "label": "Realistic",
        "best": "Cleaner photo, same size. Removes blur and noise, keeps real texture.",
        "prompt": REALISTIC_PROMPT,
        "negative_prompt": REALISTIC_NEGATIVE,
        "engines": [
            {
                "id": "faithful",
                "label": "Faithful & fast",
                "best": "Keeps face, expression and colours closest to the original. About 8 seconds.",
                "kind": "restorer",
                "processor_match": "flashvsr",
                "processor_exclude": "two pass",
                "default": True,
            },
            {
                "id": "cleanest",
                "label": "Cleanest",
                "best": "Sharpest, cleanest edges. Skin may look a little smoother. About 35 seconds.",
                "kind": "restorer",
                "processor_match": "seedvr2",
                "processor_exclude": "7b",
            },
            {
                "id": "texture",
                "label": "Realistic texture",
                "best": "Strongest natural skin texture at the same size. Face may drift slightly. About 20 seconds.",
                "kind": "edit",
                "model_type": "minimax_h3_image_pruned",
                "loras": [
                    {"match": "MysticXXX-H3i-v1", "multiplier": 1.0},
                    {"match": "minimax_h3_turbo_4step_pruned", "multiplier": 1.0},
                ],
                "steps": 4,
            },
            {
                "id": "texture_fibo",
                "label": "Realistic texture (Fibo)",
                "best": "Fast texture restore. Large images may shrink and colours may warm. About 9 seconds.",
                "kind": "edit",
                "model_type": "fibo2_edit_turbo",
                "loras": [],
                "steps": 4,
            },
        ],
    },
    {
        "id": "animation",
        "label": "Animation",
        "best": "Clean lines and flat colours for cartoon/anime images, same size.",
        "prompt": ANIMATION_PROMPT,
        "negative_prompt": ANIMATION_NEGATIVE,
        "engines": [
            {
                "id": "animation_fibo",
                "label": "Clean animation",
                "best": "Crisp line art, flat colours, no photographic grain. Large images may shrink.",
                "kind": "edit",
                "model_type": "fibo2_edit_turbo",
                "loras": [],
                "steps": 4,
                "default": True,
            },
        ],
    },
    {
        "id": "cgi",
        "label": "CGI",
        "best": "Clean 3D-render finish: smooth shading, crisp edges, same size.",
        "prompt": CGI_PROMPT,
        "negative_prompt": CGI_NEGATIVE,
        "engines": [
            {
                "id": "cgi_fibo",
                "label": "Clean render",
                "best": "Render-clean shading and edges, no film grain. Large images may shrink.",
                "kind": "edit",
                "model_type": "fibo2_edit_turbo",
                "loras": [],
                "steps": 4,
                "default": True,
            },
        ],
    },
]


def find_preset(preset_id: str) -> dict[str, Any]:
    for preset in PRESETS:
        if preset["id"] == preset_id:
            return preset
    raise ValueError(f"Unknown enhance preset: {preset_id}")


def find_engine(preset: dict[str, Any], engine_id: str | None) -> dict[str, Any]:
    engines = preset["engines"]
    if engine_id:
        for engine in engines:
            if engine["id"] == engine_id:
                return engine
        raise ValueError(f"Unknown enhance engine for {preset['label']}: {engine_id}")
    return next((e for e in engines if e.get("default")), engines[0])


def match_processor(processes: list[dict[str, Any]], engine: dict[str, Any]) -> dict[str, Any] | None:
    """Pick the catalog processor for a restorer engine by id/label text."""
    wanted = str(engine.get("processor_match") or "").casefold()
    excluded = str(engine.get("processor_exclude") or "").casefold()
    candidates = []
    for proc in processes or []:
        haystack = f"{proc.get('id') or ''} {proc.get('label') or ''}".casefold()
        if wanted and wanted in haystack and not (excluded and excluded in haystack):
            candidates.append(proc)
    if not candidates:
        return None
    # Prefer the plain/turbo variant over two-pass or larger variants.
    candidates.sort(key=lambda p: (
        "two pass" in str(p.get("label") or "").casefold(),
        "7b" in str(p.get("label") or "").casefold(),
        len(str(p.get("label") or "")),
    ))
    return candidates[0]


def public_catalog(availability: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Preset cards for the UI; prompts stay server-side."""
    presets = []
    for preset in PRESETS:
        engines = []
        for engine in preset["engines"]:
            info = availability.get(engine["id"]) or {}
            engines.append({
                "id": engine["id"],
                "label": engine["label"],
                "best": engine["best"],
                "default": bool(engine.get("default")),
                "download_needed": info.get("download_needed"),
                "download_size_bytes": info.get("download_size_bytes"),
                "available": info.get("available", True),
                "note": info.get("note") or "",
            })
        presets.append({
            "id": preset["id"],
            "label": preset["label"],
            "best": preset["best"],
            "engines": engines,
        })
    return {"presets": presets}


def blend_with_source(output: Path, source: Path, strength: float) -> None:
    """Blend an enhanced image back toward its source (strength 0..1).

    Preserves embedded image metadata (PNG text chunks such as WanGP settings,
    EXIF, ICC profile), EXIF orientation, and alpha transparency.
    """
    if strength >= 0.999:
        return
    from PIL import Image, ImageOps, PngImagePlugin

    alpha_strength = max(0.0, min(1.0, strength))
    with Image.open(output) as enhanced_raw, Image.open(source) as original_raw:
        img_format = enhanced_raw.format or output.suffix.lstrip(".").upper()
        info = dict(enhanced_raw.info or {})
        exif = info.get("exif")
        icc_profile = info.get("icc_profile")
        enhanced = ImageOps.exif_transpose(enhanced_raw)
        original = ImageOps.exif_transpose(original_raw)
        has_alpha = enhanced.mode in ("RGBA", "LA")
        alpha = enhanced.getchannel("A") if has_alpha else None
        enhanced_rgb = enhanced.convert("RGB")
        original_rgb = original.convert("RGB")
        if original_rgb.size != enhanced_rgb.size:
            original_rgb = original_rgb.resize(enhanced_rgb.size, Image.LANCZOS)
        blended = Image.blend(original_rgb, enhanced_rgb, alpha_strength)
        if alpha is not None:
            blended.putalpha(alpha)

        save_kwargs: dict[str, Any] = {}
        if img_format == "PNG" or output.suffix.casefold() == ".png":
            pnginfo = PngImagePlugin.PngInfo()
            for key, value in info.items():
                if isinstance(key, str) and isinstance(value, str):
                    pnginfo.add_text(key, value)
            save_kwargs["pnginfo"] = pnginfo
        if exif and img_format != "PNG":
            save_kwargs["exif"] = exif
        if icc_profile:
            save_kwargs["icc_profile"] = icc_profile
        if img_format in ("JPEG", "JPG") or output.suffix.casefold() in (".jpg", ".jpeg"):
            if blended.mode != "RGB":
                blended = blended.convert("RGB")
            save_kwargs.setdefault("quality", 95)
        blended.save(output, **save_kwargs)


def preset_copy() -> list[dict[str, Any]]:
    return copy.deepcopy(PRESETS)
