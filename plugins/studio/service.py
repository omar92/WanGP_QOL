# Copyright (c) 2026 WanGP_QOL - part of WanGP, WanGP Community License 2.0 (see LICENSE.txt)
"""Studio backend service: task-first model discovery, 3-tier settings resolution, generation queue, and output gallery."""
from __future__ import annotations

import base64
import copy
import hashlib
import io
import json
import logging
import math
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Callable
from zipfile import BadZipFile

from .soundtrack import SoundtrackJob
from .lipread_dub import MAX_DUB_CUES, build_dub_timeline, format_srt, mux_dubbed_video
from .video import LocalRender, crop_args, frame_times, inspect_video, publish_file, render_copy, supports_encoder
from .outpaint import EditorOutpaintJob, placement
from .upscale import TileJob, positions
from . import enhance as enhance_presets
from shared import extra_settings
from shared.api import _declared_choice_values, apply_media_flag_defaults
from shared.utils.media_settings import has_wangp_settings, media_settings_stamp, read_media_settings
from shared.utils.loras_mutipliers import preparse_loras_multipliers
from shared.utils.setting_names import split_settings

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".avif"}
VIDEO_EXTS = {".mp4", ".webm", ".mov", ".mkv", ".avi", ".gif"}
AUDIO_EXTS = {".mp3", ".wav", ".ogg", ".flac", ".m4a", ".aac"}
MESH_EXTS = {".glb", ".gltf", ".obj", ".ply"}
EXCLUDED_DIRS = {"studio_uploads", "mcp_uploads", "mcp_workspaces"}

# Safety bounds for user-supplied inputs (see REVIEW-2026-12-14.md).
MAX_UPLOAD_BYTES = 512 * 1024 * 1024
MAX_IMAGE_PIXELS = 100_000_000
MAX_CUSTOM_RESOLUTION_PIXELS = 4096 * 4096
MAX_DURATION_S = 600.0
MAX_VIDEO_LENGTH = 20_000
MAX_REFERENCE_IMAGES = 16
# Mirror WanGP ATTACHMENT_KEYS. A preset can tune a task but cannot supply media.
PRESET_MEDIA_KEYS = {
    "image_start", "image_end", "image_refs", "image_guide", "image_mask",
    "video_guide", "video_guide2", "video_guide3", "video_mask", "video_source",
    "audio_guide", "audio_guide2", "audio_guide3", "audio_source",
    "replace_voice_sample", "replace_voice_sample2", "custom_guide",
}
MAX_LORAS = 32
TERMINAL_JOB_STATES = ("done", "error", "cancelled")
MAX_RETAINED_TERMINAL_JOBS = 100

# Preserve image controls that do not have a dedicated Studio widget. Never
# replay routing, output paths, URLs or client identifiers from media metadata.
IMAGE_CONTROLS = {
    "alt_prompt", "config", "model_mode", "image_quality",
    "multi_prompts_gen_type", "multi_images_gen_type", "remove_background_images_ref",
    "image_refs_relative_size", "fit_canvas", "masking_strength", "mask_dilate",
    "self_refiner_setting", "spatial_upsampling", "spatial_postprocessing_parameters",
    "film_grain_intensity", "film_grain_saturation", "guidance3_scale", "model_switch_phase",
    "skip_steps_cache_type", "skip_steps_start_step_perc", "prompt_enhancer",
    "temperature", "top_p", "top_k", "input_video_strength", "overrides",
}

ASPECT_RATIOS = {
    "16:9": (16, 9),
    "9:16": (9, 16),
    "1:1": (1, 1),
    "4:3": (4, 3),
    "2.39:1": (239, 100),
}

STANDARD_RESOLUTIONS = {
    "16:9": {"480p": "832x480", "720p": "1280x720", "1080p": "1920x1088"},
    "9:16": {"480p": "480x832", "720p": "720x1280", "1080p": "1088x1920"},
    "1:1": {"480p": "720x720", "720p": "1024x1024", "1080p": "1440x1440"},
    "4:3": {"480p": "832x624", "720p": "1104x832", "1080p": "1440x1088"},
    "2.39:1": {"480p": "1152x480", "720p": "1280x544", "1080p": "1920x832"},
}

VIDEO_GUIDE_PREPROCESS_LABELS = {
    "UV": "Keep Control Video Unchanged",
    "PV": "Transfer Human Motion",
    "OV": "Transfer Aligned Human Motion",
    "DV": "Transfer Depth",
    "EV": "Transfer Canny Edges",
    "SV": "Transfer Shapes",
    "LV": "Transfer Flow",
    "CV": "Recolorize",
    "MV": "Perform Inpainting",
    "V": "Use Control Video as is",
    "PDV": "Transfer Human Motion & Depth",
    "PSV": "Transfer Human Motion & Shapes",
    "PLV": "Transfer Human Motion & Flow",
    "DSV": "Transfer Depth & Shapes",
    "DLV": "Transfer Depth & Flow",
    "SLV": "Transfer Shapes & Flow",
}

OUTPAINT_ASPECT_RATIOS = {"16:9", "9:16", "1:1", "4:3", "2.39:1"}

TIER_SHORT_SIDE = {"480p": 480, "720p": 720, "1080p": 1088}

CURATED_FIELD_SPECS: tuple[dict[str, Any], ...] = (
    {"key": "num_inference_steps", "label": "Inference Steps", "type": "integer", "min": 1, "max": 100, "step": 1, "description": "Number of denoising steps."},
    {"key": "guidance_scale", "label": "Guidance Scale (CFG)", "type": "number", "min": 0.0, "max": 20.0, "step": 0.1, "description": "Prompt adherence strength."},
    {"key": "guidance2_scale", "label": "Second-Stage Guidance", "type": "number", "min": 0.0, "max": 20.0, "step": 0.1, "description": "Guidance scale for two-stage models."},
    {"key": "guidance_phases", "label": "Guidance Phases", "type": "integer", "min": 1, "max": 4, "step": 1},
    {"key": "switch_threshold", "label": "Phase Switch Threshold", "type": "integer", "min": 0, "max": 1000, "step": 10},
    {"key": "switch_threshold2", "label": "Second Switch Threshold", "type": "integer", "min": 0, "max": 1000, "step": 10},
    {"key": "flow_shift", "label": "Flow Shift", "type": "number", "min": 0.0, "max": 25.0, "step": 0.5, "description": "Scheduler flow-matching time shift."},
    {"key": "sample_solver", "label": "Sample Solver", "type": "string", "choices": ["", "default", "unipc", "dpm++", "euler", "er_sde", "lcm"], "description": "Sampling solver algorithm."},
    {"key": "embedded_guidance_scale", "label": "Embedded Guidance", "type": "number", "min": 0.0, "max": 20.0, "step": 0.5},
    {"key": "nag_scale", "label": "NAG Scale", "type": "number", "min": 0.0, "max": 15.0, "step": 0.1, "description": "Normalized Attention Guidance scale."},
    {"key": "audio_guidance_scale", "label": "Audio Guidance Scale", "type": "number", "min": 0.0, "max": 20.0, "step": 0.1},
    {"key": "denoising_strength", "label": "Denoising Strength", "type": "number", "min": 0.0, "max": 1.0, "step": 0.05},
    {"key": "sliding_window_size", "label": "Sliding Window Frames", "type": "integer", "min": 17, "max": 512, "step": 4},
    {"key": "sliding_window_overlap", "label": "Window Overlap Frames", "type": "integer", "min": 1, "max": 128, "step": 1},
    {"key": "tea_cache_setting", "label": "TeaCache Speedup", "type": "number", "min": 0.0, "max": 1.0, "step": 0.05},
    {"key": "cfg_star_switch", "label": "CFG-Zero* Switch", "type": "integer", "min": 0, "max": 1, "step": 1},
)


def _validate_override_value(key: str, field: dict[str, Any], value: Any) -> Any:
    """Validate an advanced-override value against its field spec.

    The UI only sends in-range values, but the API must not trust that:
    an out-of-range steps/CFG/window value goes straight to the GPU queue.
    """
    field_type = str(field.get("type") or "string")
    if field_type == "boolean":
        if not isinstance(value, bool):
            raise ValueError(f"{key} must be true or false.")
    elif field_type in ("integer", "number"):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"{key} must be a number.")
        if not math.isfinite(float(value)):
            raise ValueError(f"{key} must be a finite number.")
        if field_type == "integer":
            if int(value) != value:
                raise ValueError(f"{key} must be a whole number.")
            value = int(value)
        else:
            value = float(value)
        if field.get("min") is not None and value < field["min"]:
            raise ValueError(f"{key} must be at least {field['min']}.")
        if field.get("max") is not None and value > field["max"]:
            raise ValueError(f"{key} must be at most {field['max']}.")
    elif not isinstance(value, str):
        raise ValueError(f"{key} must be text.")
    choices = field.get("choices")
    if choices:
        # WanGP choice tuples are (label, value) pairs and the UI sends the
        # value (app.js choice[1]), so validate against c[1], not the label.
        allowed = [c[1] if isinstance(c, (list, tuple)) and len(c) >= 2
                   else (c[0] if isinstance(c, (list, tuple)) and c else c) for c in choices]
        if value not in allowed:
            raise ValueError(f"{key} must be one of: {', '.join(str(c) for c in allowed)}.")
    return value


def _load_image(path: str | Path):
    """Open an image with a pixel cap and EXIF orientation applied.

    Returns a detached copy the caller owns. Browsers apply EXIF rotation
    when displaying, so crop/mask coordinates only line up if we do too.
    """
    from PIL import Image, ImageOps

    with Image.open(path) as img:
        if img.width * img.height > MAX_IMAGE_PIXELS:
            raise ValueError("Image dimensions are too large.")
        return ImageOps.exif_transpose(img).copy()


def _exif_orientation(path: str | Path) -> int:
    """EXIF orientation tag (1 = already upright)."""
    from PIL import Image

    with Image.open(path) as img:
        return int(img.getexif().get(274) or 1)

class _JobCallbacks:
    def __init__(self, on_progress_cb: Callable[[Any], None], on_preview_cb: Callable[[Any], None]):
        self._on_progress = on_progress_cb
        self.on_preview = on_preview_cb

    def on_progress(self, update: Any) -> None:
        self._on_progress(update)


def _snap16(value: float) -> int:
    return max(64, int(round(value / 16.0)) * 16)


SOUNDTRACK_TASK = "Create audio for video"
SOUNDTRACK_METHODS = {"studio_mmaudio": "mmaudio", "studio_prismaudio": "prismaudio"}


def _soundtrack_methods() -> dict[str, str]:
    methods = dict(SOUNDTRACK_METHODS)
    try:
        from postprocessing import audio_processors
        for handler in audio_processors.processor_handlers(audio_processors.AUDIO_PROCESSOR_TYPE_SOUNDTRACK, True):
            definition = handler.query_audio_processor_def()
            for _, method in definition.get("methods", ()):
                if not audio_processors.handler_method_available(handler, method):
                    continue
                meta = audio_processors.method_metadata(method)
                if audio_processors.AUDIO_PROCESSOR_TYPE_SOUNDTRACK not in meta.get("types", ()) or meta.get("needs_audio_source"):
                    continue
                methods[f"studio_{method}"] = method
    except Exception:
        pass
    return methods


def _soundtrack_models():
    from postprocessing import audio_processors
    from shared.utils import files_locator

    for key, method in _soundtrack_methods().items():
        handler = audio_processors.find_processor(method)
        if not handler or not handler.enabled():
            continue
        definition = handler.query_audio_processor_def()
        packages = getattr(handler, "query_download_defs", lambda: [])() or []
        files = [os.path.join(folder, name)
                 for package in packages
                 for folder, names in zip(package.get("sourceFolderList", ()), package.get("fileList", ()))
                 for name in names]
        found = sum(bool(files_locator.locate_file(f, error_if_none=False)) for f in files)
        status = "available" if (not files or found == len(files)) else "partial" if found else "missing"
        yield dict(model_type=key, name=definition["name"], media_type="audio", family_label="Video to audio",
                   availability={"status": status}, description=definition["description"],
                   capabilities=dict(soundtrack=True, source_video=True, fixed_steps=True,
                                     negative=audio_processors.method_metadata(method)["needs_negative_prompt"]))


def _soundtrack_model(key):
    for model in _soundtrack_models():
        if model["model_type"] == key:
            return model
    raise ValueError("Choose an enabled video soundtrack processor.")


def _music_model(md, meta):
    alt = md.get("alt_prompt")
    label = alt.get("label", "") if isinstance(alt, dict) else ""
    arch = str((md.get("model") or {}).get("architecture") or md.get("architecture") or "")
    name = str((md.get("model") or {}).get("name") or "")
    return bool((meta.get("capabilities") or {}).get("text_to_music")
                or (md.get("group") == "music" and label == "Keywords / Tags")
                or re.search(r"music (caption|style)|genres / tags", label, re.I)
                or "music" in arch.lower() or "music" in name.lower())


def _classify_media_type(model_def: dict[str, Any], metadata: dict[str, Any]) -> str:
    main_output = [str(x).lower() for x in (metadata.get("main_output") or ())]
    if any(kind in ("3d", "mesh") for kind in main_output):
        return "3d"
    if "audio" in main_output and "video" not in main_output:
        text = " ".join(
            str(v or "").lower()
            for v in (
                metadata.get("model_type"),
                metadata.get("name"),
                metadata.get("family"),
                metadata.get("specialities"),
                model_def.get("description"),
            )
        )
        if _music_model(model_def, metadata):
            return "audio"
        if (metadata.get("capabilities") or {}).get("text_to_speech") or re.search(
                r"(?<![a-z0-9])(tts|speech|voice|chatterbox|kokoro|dia|cosyvoice|f5|orpheus)(?![a-z])", text):
            return "speech"
        return "audio"
    if "image" in main_output and "video" not in main_output:
        return "image"
    return "video"


def _guide_choices_enabled(choices_def: Any) -> bool:
    """Whether a guide selector actually lets the user turn the guide on.

    Some models (Fibo 2.0, Krea 2 Edit) declare a hidden Control Image
    selector that defaults to off: in WanGP's own UI the control image only
    exists in masked/inpaint mode, and plain image-to-image is rejected by
    the model ("requires Reference Images or a Control Image with a mask").
    A hidden selector still counts when it forces a guide mode on (a
    non-empty default, or a selection with no "off" entry), as on
    Qwen Image Layered or Lucy Edit.
    """
    if not isinstance(choices_def, dict):
        return False
    if choices_def.get("visible", True):
        return True
    if str(choices_def.get("default") or "").strip():
        return True
    selection = choices_def.get("selection") or ()
    return bool(selection) and all(str(code or "").strip() for code in selection)


def _forced_video_ref_mode(model_def: dict[str, Any], value: str) -> str:
    val = str(value or "").strip()
    if not val or "I" in val:
        return val
    if (model_def.get("one_image_ref_needed") or model_def.get("at_least_one_image_ref_needed")) and "I" in _declared_choice_values(model_def.get("image_ref_choices")):
        return val + "I"
    return val


def _video_edit_choices(model_def: dict[str, Any]) -> list[dict[str, str]]:
    if model_def.get("image_outputs") or str(model_def.get("model_type", "")).startswith("viggle_remake"):
        return []
    choices: list[dict[str, str]] = []
    seen: set[str] = set()

    def add(label: Any, value: Any) -> None:
        val = str(value or "").strip()
        if not val or val in ("I", "KFI") or val in seen:
            return
        seen.add(val)
        choices.append({"label": str(label or val).strip(), "value": val})

    custom = model_def.get("guide_custom_choices")
    if _guide_choices_enabled(custom):
        forced_hidden = isinstance(custom, dict) and (
            custom.get("visible") is False
            or (len(custom.get("choices") or ()) == 1 and bool(str(custom.get("default") or "").strip()))
        )
        for entry in custom.get("choices") or ():
            if isinstance(entry, (list, tuple)) and len(entry) >= 2:
                val = _forced_video_ref_mode(model_def, entry[1]) if forced_hidden else entry[1]
                add(entry[0], val)
    prep = model_def.get("guide_preprocessing")
    if _guide_choices_enabled(prep):
        labels = prep.get("labels") or {}
        for code in prep.get("selection") or ():
            val = str(code or "").strip()
            if val:
                add(labels.get(val) or VIDEO_GUIDE_PREPROCESS_LABELS.get(val, val), val)
    return choices


def _image_edit_choices(model_def: dict[str, Any]) -> list[dict[str, str]]:
    meta = model_def.get("metadata") or {}
    if _classify_media_type(model_def, meta) != "image" and not model_def.get("image_outputs"):
        return []
    choices: list[dict[str, str]] = []
    seen: set[str] = set()

    def add(label: Any, value: Any) -> None:
        val = str(value or "").strip()
        if not val or val in ("I", "KFI") or val in seen:
            return
        seen.add(val)
        choices.append({"label": str(label or val).strip(), "value": val})

    # Match WanGP core: an image-specific selector replaces the generic one.
    custom = model_def.get("guide_custom_choices_image")
    if custom is None:
        custom = model_def.get("guide_custom_choices")
    if _guide_choices_enabled(custom):
        for entry in custom.get("choices") or ():
            if isinstance(entry, (list, tuple)) and len(entry) >= 2:
                add(entry[0], entry[1])
    prep = model_def.get("guide_preprocessing")
    if _guide_choices_enabled(prep):
        labels = prep.get("labels") or {}
        for code in prep.get("selection") or ():
            val = str(code or "").strip()
            if val:
                lbl = labels.get(val) or VIDEO_GUIDE_PREPROCESS_LABELS.get(val, val)
                add(str(lbl).replace("Motion", "Pose").replace("Video", "Image"), val)
    return choices


def _default_image_edit_mode(model_def: dict[str, Any]) -> str:
    values = [item["value"] for item in _image_edit_choices(model_def)]
    for preferred in ("V", "VG", "UV"):
        if preferred in values:
            return preferred
    if values:
        return values[0]
    return ""


def _default_outpaint_video_prompt_type(model_def: dict[str, Any]) -> str:
    values = {item["value"] for item in _video_edit_choices(model_def)}
    for candidate in ("VG", "GV", "V", "VU"):
        if candidate in values:
            return candidate
    return ""


def _default_edit_video_prompt_type(model_def: dict[str, Any], *, has_refs: bool = False) -> str:
    values = [item["value"] for item in _video_edit_choices(model_def)]
    if "UV" in values and "UVI" in values:
        return "UVI" if has_refs else "UV"
    for preferred in ("GV", "VGI", "UVI", "VU", "VG", "V"):
        if preferred in values:
            return preferred
    if values:
        return values[0]
    if ((model_def.get("metadata") or {}).get("media_inputs") or {}).get("video", {}).get("control"):
        return "V"
    return ""


def _model_max_pixels(model_def: dict[str, Any]) -> int | None:
    budget_val = model_def.get("resolution_budget")
    if not budget_val:
        return None
    from shared.resolutions import resolution_pixels
    px = resolution_pixels(budget_val)
    return int(px) if px and px > 0 else None


def _safe_fps(model_def: dict[str, Any]) -> float:
    raw = model_def.get("fps", 16)
    try:
        val = float(raw)
        return val if math.isfinite(val) and val > 0 else 16.0
    except (TypeError, ValueError):
        return 16.0


def _video_frame_bounds(model_def: dict[str, Any]) -> tuple[int, int, int, int | None]:
    locked_raw = model_def.get("video_length_locked")
    locked = int(locked_raw) if isinstance(locked_raw, (int, float)) and locked_raw > 0 else None
    minimum = int(locked or model_def.get("frames_minimum") or 17)
    step = max(1, int(model_def.get("frames_steps") or 4))
    if locked is not None:
        return locked, locked, step, locked
    raw_max = model_def.get("frames_selection_maximum") or model_def.get("frames_maximum")
    if not isinstance(raw_max, (int, float)) or raw_max <= 0:
        raw_max = 737 if model_def.get("sliding_window") else 337
    raw_max = max(minimum, min(MAX_VIDEO_LENGTH, int(raw_max)))
    k = max(0, (raw_max - minimum) // step)
    maximum = minimum + k * step
    return minimum, max(minimum, maximum), step, None


def _video_max_pixels(model_def: dict[str, Any]) -> int:
    explicit = _model_max_pixels(model_def)
    if explicit:
        return explicit
    areas = []
    for entry in model_def.get("resolutions") or ():
        text = entry[1] if isinstance(entry, (list, tuple)) and len(entry) >= 2 else str(entry)
        match = re.fullmatch(r"\s*(\d+)\s*x\s*(\d+)\s*", text)
        if match:
            areas.append(int(match.group(1)) * int(match.group(2)))
    return max(areas) if areas else 1280 * 720


def _upscale_limits(md):
    from shared.resolutions import resolution_metadata
    limits = resolution_metadata(md)
    return {
        "pixels": limits["resolution_budget"],
        "fallback": not md.get("resolution_budget"),
        "minimum": limits.get("resolution_min", 0),
        "width": limits.get("max_width"),
        "height": limits.get("max_height"),
        "allowed": limits.get("allowed_resolutions"),
    }


def _fit_dimensions_to_budget(w: int, h: int, model_def: dict[str, Any] | None, *, upscale=False, budget_override: int | None = None) -> tuple[int, int]:
    md = model_def or {}
    block = max(16, int(md.get("vae_block_size") or 16))
    if upscale:
        limits = _upscale_limits(md)
        budget = limits["pixels"]
        max_w = limits["width"] or max(w, block)
        max_h = limits["height"] or max(h, block)
    else:
        budget = min(budget_override or _model_max_pixels(md) or MAX_CUSTOM_RESOLUTION_PIXELS, MAX_CUSTOM_RESOLUTION_PIXELS)
        max_w = min(int(md.get("max_width") or 8192), 8192)
        max_h = min(int(md.get("max_height") or 8192), 8192)
    if block * block > budget or min(max_w, max_h) < block:
        raise ValueError("Model limits cannot accommodate one VAE block.")
    scale = 1.0
    if budget and w * h > budget:
        scale = min(scale, math.sqrt(budget / max(1, w * h)))
    if max_w > 0 and w * scale > max_w:
        scale = min(scale, max_w / max(1, w))
    if max_h > 0 and h * scale > max_h:
        scale = min(scale, max_h / max(1, h))
    if scale < 1.0:
        out_w = max(block, int((w * scale) // block) * block)
        out_h = max(block, int((h * scale) // block) * block)
    else:
        out_w = max(block, int(round(w / block)) * block)
        out_h = max(block, int(round(h / block)) * block)
    if max_w > 0:
        out_w = min(out_w, max(block, (max_w // block) * block))
    if max_h > 0:
        out_h = min(out_h, max(block, (max_h // block) * block))
    while budget and out_w * out_h > budget and max(out_w, out_h) > block:
        if out_w >= out_h:
            out_w = max(block, out_w - block)
        else:
            out_h = max(block, out_h - block)
    return out_w, out_h


def _outpaint_box(geometry, size):
    """Map the guide to the saved canvas using the route's preprocessing rules."""
    sw, sh = map(int, geometry["source"].split("x"))
    w, h = size
    margins, ratio = geometry["margins"], geometry["ratio"]
    if geometry["native"]:
        from shared.utils.utils import get_outpainting_frame_location
        height, width, y, x = get_outpainting_frame_location(
            h, w, list(map(int, margins.split())), 1, ratio, sh, sw,
            quantize_margins=geometry["quantum"])
        return [x, y, width, height]
    rw, rh = map(int, geometry["resolution"].split("x"))
    x, y, width, height = placement((sw, sh), ratio, margins, geometry["resolution"])
    return [x*w/rw, y*h/rh, width*w/rw, height*h/rh]


def _normalize_outpaint_margins(raw: Any) -> str:
    text = str(raw or "").strip()
    if not text:
        return ""
    parts = text.split()
    if len(parts) != 4:
        raise ValueError("Outpaint margins must contain 4 integers (top bottom left right).")
    nums: list[int] = []
    for part in parts:
        if not re.fullmatch(r"\d+", part):
            raise ValueError("Outpaint margins must be non-negative integers.")
        val = int(part)
        if val < 0 or val > 200:
            raise ValueError("Outpaint margins must be between 0 and 200.")
        nums.append(val)
    return " ".join(str(v) for v in nums)


def _normalize_outpaint_ratio(raw: Any) -> str:
    ratio = str(raw or "").strip()
    if not ratio:
        return ""
    if ratio in OUTPAINT_ASPECT_RATIOS:
        return ratio
    match = re.fullmatch(r"(\d+(?:\.\d+)?):(\d+(?:\.\d+)?)", ratio)
    if not match or float(match.group(1)) <= 0 or float(match.group(2)) <= 0:
        raise ValueError("Invalid outpaint aspect ratio.")
    return ratio


def _upscale_route(md, meta):
    """Only plain control modes and selected-size references can re-render a single image."""
    if _classify_media_type(md, meta) != "image":
        return ""
    if (md.get("matting") or "decompos" in str(md.get("specialities", "")).lower()
            or "decompose" in str(md.get("image_ref_choices", "")).lower()):
        return ""
    refs = ((meta.get("media_inputs") or {}).get("image") or {}).get("reference")
    modes = {choice["value"] for choice in _image_edit_choices(md)}
    if md.get("one_image_ref_needed") or md.get("at_least_one_image_ref_needed"):
        modes.clear()
    # WanGP resets denoising strength to 1 unless the mode includes G.
    for mode in ("VG", "GV"):
        if mode in modes:
            return mode
    if refs and "I" in _declared_choice_values(md.get("image_ref_choices")):
        return "I"
    return "V" if "V" in modes else ""


EDIT_TASKS = {"AI Edit": "ai_edit", "Character Swap": "character_swap", "Style Transfer": "style_transfer",
              "Layer Decomposition": "layers", "Remove Background": "matting"}
VIDEO_SOURCE_FRAMING_TASKS = {
    "Animate an image": ("image_start", "image"),
    "First and last frame": ("image_start", "image"),
    "Edit a video": ("video_guide", "video"),
    "Remake a video": ("video_guide", "video"),
    "Extend a video": ("video_source", "video"),
}
VIDEO_MATCH_LENGTH_TASKS = {"Edit a video", "Remake a video", "Outpaint a video"}


def _reference_limit_info(md, image, architecture, kind, route) -> tuple[int, bool]:
    if (image.get("single_reference") or image.get("multiple_references") is False
            or md.get("one_image_ref_only") or md.get("one_image_ref_needed")
            or kind in ("layers", "matte") or "V" in route):
        return 1, True
    limits = [MAX_REFERENCE_IMAGES]
    for declaration in (image, md, md.get("image_ref_choices") or {}):
        if isinstance(declaration, dict):
            for key in ("max_references", "max_reference_images", "max_image_refs", "reference_limit"):
                value = str(declaration.get(key, ""))
                if value.isdecimal() and int(value) > 0:
                    limits.append(int(value))
    # Flux 3 and MOSS publish the count directly in their KI/I choice labels.
    choices = md.get("image_ref_choices") or {}
    if isinstance(choices, dict):
        for choice in choices.get("choices") or []:
            if isinstance(choice, (list, tuple)) and len(choice) == 2 and choice[1] == route:
                match = re.search(r"\bup to\s+([1-9]\d*)\s*(?:images?\b|\)|$)", str(choice[0]), re.I)
                if match:
                    limits.append(int(match[1]))
    if len(limits) > 1:
        return min(limits), True
    # Handler checks for models without a numeric declaration. Kontext and
    # original Qwen Edit stitch the inputs and impose no smaller count.
    if kind == "swap":
        return 10, True
    for prefix, count in (("fibo2", 4), ("qwen_image_21", 10), ("krea2", 2),
                          ("minimax_p_h3_image", 8), ("flux3_", 10), ("moss_image", 4),
                          ("flux_dev_uso", 3), ("ming_image_", 1), ("vidu_s3_editing_mini", 2)):
        if architecture.startswith(prefix):
            return count, True
    return MAX_REFERENCE_IMAGES, False


def _reference_limit(md, image, architecture, kind, route):
    return _reference_limit_info(md, image, architecture, kind, route)[0]


def _editor(md, meta):
    if _classify_media_type(md, meta) != "image":
        return {}
    image = (meta.get("media_inputs") or {}).get("image") or {}
    modes = _declared_choice_values(md.get("image_ref_choices"))
    architecture = str(md.get("architecture") or md.get("model_type") or "")
    kind = "general"
    if md.get("qwen21_variant") == "viggle_image_swap":
        kind = "swap"
    elif md.get("matting"):
        kind = "matte"
    elif "decompos" in str(md.get("specialities", "")).lower() or architecture.endswith("_design_layer"):
        kind = "layers"
    route = next((m for m in ("KI", "I") if m in modes and image.get("reference")), "")
    if not route:
        route = _upscale_route(md, meta)
    if kind == "layers" and not route and any(v["value"] == "V" for v in _image_edit_choices(md)):
        route = "V"
    if not route:
        return {}
    limit, verified = _reference_limit_info(md, image, architecture, kind, route)
    return dict(kind=kind, route=route, limit=limit, limit_verified=verified, swap_prompt=md.get("character_swap_prompt"))


def _capabilities_for(model_def: dict[str, Any], metadata: dict[str, Any]) -> dict[str, bool]:
    inputs = metadata.get("media_inputs") or {}
    image = inputs.get("image", {})
    video = inputs.get("video", {})
    caps = metadata.get("capabilities", {})
    flags = str(model_def.get("image_prompt_types_allowed") or "")
    audio = _declared_choice_values(model_def.get("audio_prompt_type_sources"))
    remake = str(model_def.get("model_type", "")).startswith("viggle_remake")
    media_type = _classify_media_type(model_def, metadata)
    if media_type in ("audio", "speech") and not audio and model_def.get("any_audio_prompt") and model_def.get("audio_guide_label"):
        audio = ["", "A"]
    text_key = f"text_to_{media_type}"
    vgo = model_def.get("video_guide_outpainting") or ()
    editor = _editor(model_def, metadata)
    kind = editor.get("kind")
    native = media_type == "image" and any(m in vgo for m in (1, 2))
    masked = media_type == "image" and bool(model_def.get("inpaint_support"))
    # Specialists cannot follow arbitrary scene extension instructions.
    allowed = kind in (None, "general") and not (inputs.get("custom_file") or {}).get("required")
    experimental = allowed and not (native or masked) and editor.get("route") in ("KI", "I")
    return {
        "ai_edit": kind == "general",
        "style_transfer": kind == "general" and editor["limit"] > 1,
        "character_swap": kind == "swap",
        "layers": kind == "layers",
        "matting": kind == "matte",
        "ai_upscale": bool(_upscale_route(model_def, metadata)),
        "required_file": bool((inputs.get("custom_file") or {}).get("required")),
        "fixed_steps": bool(model_def.get("lock_inference_steps")),
        "inpaint": bool(model_def.get("inpaint_support")),
        "image_edit": bool(media_type == "image" and bool(_image_edit_choices(model_def))),
        "image_outpaint_native": allowed and native,
        "image_outpaint_editor": experimental,
        "image_outpaint": allowed and (native or masked or experimental),
        "remake": remake,
        "video_edit": bool(not remake and media_type == "video" and (video.get("control") or bool(_video_edit_choices(model_def)))),
        "video_outpaint": bool(media_type == "video" and 0 in vgo
                               and not model_def.get("fasth3") and bool(_default_outpaint_video_prompt_type(model_def))),
        "video_mask": bool(media_type == "video" and (video.get("mask") or model_def.get("mask_preprocessing") or model_def.get("video_mask_label"))),
        "negative": not model_def.get("no_negative_prompt", False),
        "text": bool(not remake and caps.get(text_key, True) and not model_def.get("one_image_ref_needed")
                     and not model_def.get("at_least_one_image_ref_needed")
                     and (not flags or "T" in flags)),
        "start_frame": image.get("start", "S" in flags),
        "end_frame": image.get("end", "E" in flags),
        "source_video": video.get("continue", "V" in flags),
        "ref_images": image.get("reference", False),
        "single_reference": bool(image.get("single_reference") or model_def.get("one_image_ref_needed")
                                 or model_def.get("one_image_ref_only")),
        "ref_needed": bool(model_def.get("one_image_ref_needed") or model_def.get("at_least_one_image_ref_needed")),
        "music": media_type == "audio" and _music_model(model_def, metadata),
        "music_text": media_type == "audio" and _music_model(model_def, metadata) and
                      (not audio or "" in audio or "0" in audio),
        "audio_scale": bool(model_def.get("audio_scale_name")),
        "audio_drive": any("A" in choice for choice in audio),
        "loras": not model_def.get("no_lora"),
    }


def _infer_field(key: str, default: Any, *, custom: bool = False) -> dict[str, Any]:
    label = key.replace("_", " ").strip().title()
    if isinstance(default, bool):
        return {"key": key, "label": label, "type": "boolean", "default": default, "custom": custom}
    if isinstance(default, int):
        return {"key": key, "label": label, "type": "integer", "default": default, "step": 1, "custom": custom}
    if isinstance(default, float):
        return {"key": key, "label": label, "type": "number", "default": default, "step": 0.1, "custom": custom}
    return {"key": key, "label": label, "type": "string", "default": "" if default is None else str(default), "custom": custom}


def _transcription_only(md):
    return md.get("architecture") == "nemotron_transcribe"


def _audio_controls(md):
    sources = md.get("audio_prompt_type_sources") or {}
    modes = md.get("model_modes") or {}
    alt = md.get("alt_prompt") or {}
    if not isinstance(alt, dict):
        alt = {}
    option = md.get("audio_prompt_type_custom_option") or {}
    guide = md.get("custom_guide") or {}
    score = guide.get("audio_prompt_type") if ".abc" in guide.get("file_types", []) else None
    labels = dict(sources.get("labels") or {})
    labels.update({str(c[1]): c[0] for c in sources.get("choices", []) if isinstance(c, (list, tuple))})
    slots = {"A": "audio_guide", "B": "audio_guide2", "D": "audio_guide3"}
    choices = []
    codes = _declared_choice_values(sources)
    if not codes and md.get("any_audio_prompt") and md.get("audio_guide_label"):
        codes = ["", "A"]
        labels["A"] = md["audio_guide_label"]
    for code in codes or [""]:
        required = {key: (md.get(key + "_label") or fallback).replace(" (optional)", "")
                    for (flag, key), fallback in zip(slots.items(), ("Source audio", "Reference audio 2", "Reference audio 3"))
                    if flag in code}
        if score and score in code:
            required["custom_guide"] = "ABC score (.abc)"
        choices.append(dict(code=code, label=labels.get(code, code or "Text only"), slots=required,
                            strength=bool(md.get("audio_scale_name") and "A" in code and code not in ("AI", "AC"))))
    return dict(sources=choices, default=sources.get("default"), label=sources.get("label"),
                modes=modes, option=option, scale=md.get("audio_scale_name"), alt=alt,
                required=bool(alt.get("required") or alt.get("label") == "Voice instruction"))


def _audio_steps(md, defaults):
    return md.get("inference_steps", True) and (defaults.get("num_inference_steps") or 0) > 1


def _kind_from_suffix(path: Path) -> str | None:
    suffix = path.suffix.lower()
    if suffix == ".abc":
        return "custom"
    if suffix in VIDEO_EXTS:
        return "video"
    if suffix in IMAGE_EXTS:
        return "image"
    if suffix in AUDIO_EXTS:
        return "audio"
    if suffix in MESH_EXTS:
        return "3d"
    return None


def _lora_name(file):
    source, _, folder = file.partition("|")
    if source.startswith(("http:", "https:")):
        source = source.split("?")[0].rsplit("/", 1)[-1]
        if folder:
            source = folder.strip("/") + "/" + source
    return source.replace(chr(92), "/")


def _profile_weights(content):
    files = content.get("activated_loras") or []
    if not isinstance(files, list) or any(not isinstance(f, str) or not f for f in files):
        raise ValueError("Invalid profile LoRA list.")
    weights = preparse_loras_multipliers(content.get("loras_multipliers") or "")
    return [(file, str(weights[i] if i < len(weights) else 1)) for i, file in enumerate(files)]


def _combined_lora_weights(raw, inherited, additions, removed=()):
    weights = [weight for i, (_, weight) in enumerate(inherited) if i not in removed]
    weights.extend(weight for _, weight in additions)
    if isinstance(raw, str) and "|" in raw:
        # WanGP's parser flattens the accelerator | creative boundary. Restore
        # it after aligning preset weights so omitted values cannot shift new LoRAs.
        active = "\n".join(line for line in raw.splitlines() if not line.lstrip().startswith("#"))
        before, separator, after = active.partition("|")
        if "|" in after:
            raise ValueError("Preset LoRA weights can contain only one group separator (|).")
        if separator:
            split = min(len(preparse_loras_multipliers(before)), len(inherited))
            split -= sum(i < split for i in removed)
            return " ".join(weights[:split]) + "|" + " ".join(weights[split:])
    return " ".join(weights)


def _revision(content):
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()[:16]


def _profile(session, model, profile_id):
    # Ranking the full list on each individual read would reread every profile.
    content = session.get_model_settings(model, profile_id).get("content")
    if not isinstance(content, dict):
        raise ValueError("Invalid preset.")
    if profile_id.startswith("user_settings:") and content.get("model_type") not in (None, "", model):
        raise ValueError("This preset belongs to another model.")
    return {k: v for k, v in content.items() if k != "profile_priority"}


def _preset_catalog(session, model, defaults, loras):
    installed = {_lora_name(file) for file in loras}
    presets = []
    try:
        entries = session.get_model_settings(model, include_selection=True)
    except (OSError, ValueError, TypeError, AttributeError):
        # A partially installed profile can prevent native ranking during an update.
        entries = session.get_model_settings(model)
    for entry in entries.get("settings") or []:
        key = entry["id"]
        name = Path(key.partition(":")[2]).stem
        try:
            content = _profile(session, model, key)
            files = []
            for file, weight in _profile_weights(content):
                local = _lora_name(file)
                status = "installed" if local in installed else (
                    "download" if file.startswith(("http:", "https:")) else "missing")
                entry_file = dict(file=local, multiplier=weight, status=status)
                if status == "download":
                    entry_file["url"] = file
                files.append(entry_file)
            prompts = {key: content[key] for key in ("prompt", "negative_prompt", "alt_prompt")
                       if isinstance(content.get(key), str) and (content[key].strip() or key != "prompt")}
            values = {k: v for k, v in content.items()
                      if (k in defaults or k in {"model_mode", "audio_prompt_type", "audio_scale", "duration_seconds", "merge_loras", "custom_sigmas", "num_inference_steps2",
                                                 "skip_steps_cache_type", "sample_solver", "flow_shift"})
                      and isinstance(v, (int, float, bool, str))
                      and k not in {"prompt", "negative_prompt", "alt_prompt", "seed", "batch_size",
                                    "repeat_generation", "model_type", "resolution", "video_length",
                                    "loras_multipliers", "output_filename", "output_dir", "settings_version"}
                      and not k.startswith(("image_", "video_", "audio_guide", "file", "output"))}
            custom = content.get("custom_settings") or {}
            if not isinstance(custom, dict):
                raise ValueError("Invalid custom settings.")
            values.update({k: v for k, v in custom.items() if isinstance(v, (int, float, bool, str))})
            presets.append(dict(entry, name=name, prompts=prompts, values=values, files=files, revision=_revision(content)))
        except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError, BadZipFile):
            if not key.startswith("user_settings:"):
                presets.append(dict(entry, name=name, values={}, files=[], error="Profile could not be read."))
    return presets


class SessionUnavailable(RuntimeError):
    """WanGP has not attached the web queue yet."""


class StudioService:
    def __init__(self, plugin=None, *, session_override=None, outputs_dir_override: str | os.PathLike | None = None):
        self.plugin = plugin
        self._session_override = session_override
        self._outputs_dir_override = Path(outputs_dir_override).resolve() if outputs_dir_override else None
        self._standalone_session = None
        self._lock = threading.RLock()
        self._enhance_lock = threading.Lock()
        from .lipread_jobs import LipJobs
        self.lip_jobs = LipJobs(self)
        from .pipelines import Pipelines
        self.pipelines = Pipelines(self)
        self._jobs: dict[str, dict[str, Any]] = {}
        self._soundtracks = {}
        self._job_handles: dict[str, Any] = {}
        self._cancel_requested: set[str] = set()
        self._previews: dict[str, dict[str, str | None]] = {}
        self._listeners: list[Callable[[dict[str, Any]], None]] = []
        self._gallery_meta_cache: dict[tuple[Path, tuple], dict[str, Any]] = {}
        self._media_meta_cache: dict[tuple[str, int, int], dict[str, Any]] = {}
        self._mesh_view_cache: dict[tuple[str, str, str, str, int], bytes] = {}
        self._size_cache: Any = None
        self._size_cache_path: Path | None = None
        self._storage_initialized = False

    def _download_size_cache(self):
        from collections.abc import Mapping
        from .download_size import DownloadSizeCache

        cfg = getattr(self.plugin, "server_config", None)
        can_disk = self._outputs_dir_override is not None or (
            self.plugin is not None and (cfg is None or isinstance(cfg, Mapping))
        )
        target_path = (self.outputs_dir() / ".studio-download-sizes.json") if can_disk else None
        with self._lock:
            if self._size_cache is None or self._size_cache_path != target_path:
                self._size_cache_path = target_path
                self._size_cache = DownloadSizeCache(target_path)
            return self._size_cache

    def _can_persist_storage(self) -> bool:
        return self.plugin is not None or self._outputs_dir_override is not None

    def _ensure_storage_initialized_locked(self) -> None:
        if self._storage_initialized:
            return
        self._storage_initialized = True
        if not self._can_persist_storage():
            return
        try:
            self._sweep_stale_temp_dirs(max_age_s=3600.0)
        except OSError:
            pass
        try:
            self._load_jobs_locked()
        except (OSError, ValueError):
            pass

    def _sweep_stale_temp_dirs(self, max_age_s: float = 3600.0) -> int:
        out_root = self.outputs_dir()
        now = time.time()
        removed = 0
        temp_re = re.compile(r"^(?:\.studio-(?:verify|render|sound|outpaint|tile)-|studio(?:Tile|Outpaint|Sound)_[0-9a-f]{32}$)")
        for entry in out_root.iterdir():
            if entry.is_symlink() or not entry.is_dir():
                continue
            if not temp_re.match(entry.name):
                continue
            try:
                if (now - entry.stat().st_mtime) >= max_age_s:
                    shutil.rmtree(entry, ignore_errors=True)
                    if not entry.exists():
                        removed += 1
            except OSError:
                continue
        work_dir = out_root / ".studio-work"
        if work_dir.is_dir() and not work_dir.is_symlink():
            for entry in work_dir.iterdir():
                if entry.is_symlink() or not entry.is_file():
                    continue
                try:
                    if (now - entry.stat().st_mtime) >= max_age_s:
                        entry.unlink(missing_ok=True)
                        removed += 1
                except OSError:
                    continue
        return removed

    def _jobs_store_path(self) -> Path:
        return self.outputs_dir() / ".studio-jobs.json"

    def _load_jobs_locked(self) -> None:
        path = self._jobs_store_path()
        if not path.is_file() or path.is_symlink():
            return
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, list):
            return
        now = time.time()
        dirty = False
        for item in raw:
            if not isinstance(item, dict):
                continue
            jid = str(item.get("id") or "")
            if not jid or jid in self._jobs:
                continue
            if item.get("status") in ("queued", "running", "cancelling"):
                item["status"] = "error"
                item["status_text"] = "Interrupted by server restart."
                item["error"] = "Interrupted by server restart."
                item["soundtrack_ready"] = False
                item["finished_at"] = item.get("finished_at") or now
                dirty = True
            if item.get("pipeline_id"):
                item["retryable"] = False
            self._jobs[jid] = item
        if dirty:
            self._save_jobs_locked()

    def _save_jobs_locked(self) -> None:
        if not self._can_persist_storage():
            return
        try:
            out_root = self.outputs_dir()
            recent = sorted(self._jobs.values(), key=lambda job: job.get("created_at") or 0, reverse=True)
            kept: list[dict[str, Any]] = []
            terminal_count = 0
            for job in recent:
                if job.get("status") in TERMINAL_JOB_STATES:
                    if terminal_count >= MAX_RETAINED_TERMINAL_JOBS:
                        continue
                    terminal_count += 1
                clean = {k: copy.deepcopy(v) for k, v in job.items() if k != "preview"}
                kept.append(clean)
            store = out_root / ".studio-jobs.json"
            tmp = out_root / f".studio-jobs-{uuid.uuid4().hex[:8]}.tmp"
            tmp.write_text(json.dumps(kept, default=str), encoding="utf-8")
            os.replace(tmp, store)
        except OSError:
            pass

    def _session(self):
        if self._session_override is not None:
            return self._session_override
        if self.plugin is not None:
            try:
                return self.plugin.deepy.web_session()
            except (RuntimeError, AttributeError) as error:
                raise SessionUnavailable("WanGP is not ready yet. Try again in a moment.") from error
        with self._lock:
            if self._standalone_session is None:
                from shared.api import init
                root = Path(__file__).resolve().parents[2]
                self._standalone_session = init(root=root, console_output=False, console_isatty=False)
            return self._standalone_session

    def outputs_dir(self) -> Path:
        if self._outputs_dir_override is not None:
            self._outputs_dir_override.mkdir(parents=True, exist_ok=True)
            return self._outputs_dir_override
        config = getattr(self.plugin, "server_config", None) or {}
        raw = str(config.get("save_path") or "outputs")
        root = Path(__file__).resolve().parents[2]
        path = Path(raw) if Path(raw).is_absolute() else (root / raw)
        path = path.resolve()
        path.mkdir(parents=True, exist_ok=True)
        return path

    def uploads_dir(self) -> Path:
        folder = self.outputs_dir() / "studio_uploads"
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def _work_dir(self) -> Path:
        folder = self.outputs_dir() / ".studio-work"
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    # Events -----------------------------------------------------------------------------------------------------------------
    def subscribe(self, listener: Callable[[dict[str, Any]], None]) -> Callable[[], None]:
        with self._lock:
            self._listeners.append(listener)

        def unsubscribe() -> None:
            with self._lock:
                if listener in self._listeners:
                    self._listeners.remove(listener)

        return unsubscribe

    def publish(self, event: dict[str, Any]) -> None:
        with self._lock:
            listeners = list(self._listeners)
        for listener in listeners:
            try:
                listener(event)
            except Exception as error:
                print(f"[Studio] Event listener failed: {error}")

    # Catalog & Schema -------------------------------------------------------------------------------------------------------
    def list_catalog(self) -> dict[str, Any]:
        from .download_size import remaining_bytes, remaining_soundtrack_bytes

        session = self._session()
        cache = self._download_size_cache()
        host = None
        host_loaded = False
        records = session.list_model_metadata(include_availability=True, include_selection=True)
        models: list[dict[str, Any]] = []
        for meta in records:
            model_type = str(meta.get("model_type") or "")
            if not model_type:
                continue
            model_def = session.get_model_def(model_type) or {}
            if _transcription_only(model_def):
                continue
            media_type = _classify_media_type(model_def, meta)
            caps = _capabilities_for(model_def, meta)
            editor = _editor(model_def, meta)
            image_input = (meta.get("media_inputs") or {}).get("image") or {}
            ref_lim, ref_verified = _reference_limit_info(
                model_def, image_input, str(model_def.get("architecture") or model_type),
                editor.get("kind") or "general", editor.get("route") or "",
            )
            availability = meta.get("availability") or {}
            dl_bytes = None
            if availability.get("status") in ("missing", "partial") and cache.has_target(f"model:{model_type}"):
                if not host_loaded:
                    host_loaded = True
                    try:
                        host = session._ensure_runtime().module
                    except Exception:
                        host = None
                if host is not None:
                    try:
                        dl_bytes = remaining_bytes(host, model_type, cache=cache, cache_only=True)
                    except Exception:
                        dl_bytes = None
            models.append(
                {
                    "model_type": model_type,
                    "name": meta.get("name") or model_type,
                    "media_type": media_type,
                    "audio_controls": _audio_controls(model_def) if media_type in ("audio", "speech") else None,
                    "duration_slider": model_def.get("duration_slider") if media_type in ("audio", "speech") else None,
                    "family": meta.get("family") or "",
                    "family_label": meta.get("family_label") or meta.get("family") or "",
                    "base_model_type": meta.get("base_model_type") or "",
                    "description": str(model_def.get("description") or "").strip(),
                    "accelerated": meta.get("accelerated") or "none",
                    "specialities": meta.get("specialities") or [],
                    "availability": availability,
                    "download_size_bytes": dl_bytes,
                    "capabilities": caps,
                    "video_edit_modes": _video_edit_choices(model_def),
                    "image_edit_modes": _image_edit_choices(model_def),
                    "editor": editor,
                    "reference_limit": ref_lim if ref_verified else None,
                    "image_reference_modes": _declared_choice_values(model_def.get("image_ref_choices")),
                    "upscale_route": _upscale_route(model_def, meta),
                    "max_width": model_def.get("max_width"),
                    "max_height": model_def.get("max_height"),
                    "upscale_limits": _upscale_limits(model_def) if media_type == "image" else None,
                    "max_pixels": _model_max_pixels(model_def),
                    "vae_block_size": max(16, int(model_def.get("vae_block_size") or 16)),
                    "fps": _safe_fps(model_def),
                    "frames_minimum": _video_frame_bounds(model_def)[0],
                    "frames_maximum": _video_frame_bounds(model_def)[1],
                    "frames_steps": _video_frame_bounds(model_def)[2],
                    "video_length_locked": _video_frame_bounds(model_def)[3],
                    "resolutions": model_def.get("resolutions") or [],
                }
            )
        soundtrack_methods = _soundtrack_methods()
        for sm in _soundtrack_models():
            key = sm["model_type"]
            method = soundtrack_methods.get(key)
            dl_bytes = None
            if (sm.get("availability") or {}).get("status") in ("missing", "partial") and method and cache.has_target(f"model:{key}"):
                try:
                    dl_bytes = remaining_soundtrack_bytes(method, key, cache=cache, cache_only=True)
                except Exception:
                    dl_bytes = None
            sm["download_size_bytes"] = dl_bytes
            models.append(sm)
        return {"models": models}

    def download_size(self, model_type: str) -> dict[str, Any]:
        from .download_size import remaining_bytes, remaining_soundtrack_bytes

        cache = self._download_size_cache()
        size = None
        try:
            soundtrack_methods = _soundtrack_methods()
            if model_type in soundtrack_methods:
                size = remaining_soundtrack_bytes(soundtrack_methods[model_type], model_type, cache=cache)
            else:
                size = remaining_bytes(self._session()._ensure_runtime().module, model_type, cache=cache)
        except Exception:
            logging.getLogger(__name__).debug("Download estimate unavailable for %s", model_type, exc_info=True)
        return {"model_type": model_type, "download_size_bytes": size}

    def preset_download_size(self, model_type: str, preset_id: str) -> dict[str, Any]:
        from .download_size import remaining_preset_bytes

        session = self._session()
        model_def = session.get_model_def(model_type)
        if model_def is None or _transcription_only(model_def):
            raise KeyError(f"Unknown model_type: {model_type}")
        loras = [] if model_def.get("no_lora") else list(session.list_loras(model_type).get("loras") or [])
        installed = {_lora_name(file) for file in loras}
        try:
            content = _profile(session, model_type, preset_id)
        except Exception as error:
            raise KeyError(f"Unknown preset: {preset_id}") from error
        urls = [
            file for file, _ in _profile_weights(content)
            if _lora_name(file) not in installed and file.startswith(("http:", "https:"))
        ]
        size = None
        try:
            size = remaining_preset_bytes(model_type, preset_id, urls, cache=self._download_size_cache())
        except Exception:
            logging.getLogger(__name__).debug("Preset download estimate unavailable for %s/%s", model_type, preset_id, exc_info=True)
        return {"model_type": model_type, "preset_id": preset_id, "download_size_bytes": size}

    def model_schema(self, model_type: str) -> dict[str, Any]:
        from .download_size import remaining_preset_bytes, remaining_soundtrack_bytes

        session = self._session()
        cache = self._download_size_cache()
        if model_type in _soundtrack_methods():
            sm = _soundtrack_model(model_type)
            method = _soundtrack_methods().get(model_type)
            if (sm.get("availability") or {}).get("status") in ("missing", "partial") and method and cache.has_target(f"model:{model_type}"):
                try:
                    sm["download_size_bytes"] = remaining_soundtrack_bytes(method, model_type, cache=cache, cache_only=True)
                except Exception:
                    sm["download_size_bytes"] = None
            return dict(sm, defaults={}, fields=[], loras=[], presets=[])
        model_def = session.get_model_def(model_type)
        if model_def is None or _transcription_only(model_def):
            raise KeyError(f"Unknown model_type: {model_type}")
        defaults = session.get_default_settings(model_type)
        loras = [] if model_def.get("no_lora") else list(session.list_loras(model_type).get("loras") or [])
        presets = _preset_catalog(session, model_type, defaults, loras)
        for preset in presets:
            dl_urls = [f["url"] for f in preset.get("files") or () if f.get("status") == "download" and f.get("url")]
            pid = str(preset.get("id") or "")
            if dl_urls and pid and cache.has_target(f"preset:{model_type}:{pid}"):
                try:
                    preset["download_size_bytes"] = remaining_preset_bytes(model_type, pid, dl_urls, cache=cache, cache_only=True)
                except Exception:
                    preset["download_size_bytes"] = None
            else:
                preset["download_size_bytes"] = None
        min_f, max_f, step_f, locked_f = _video_frame_bounds(model_def)

        return {
            "model_type": model_type,
            "name": model_def.get("name") or model_type,
            "defaults": defaults,
            "presets": presets,
            "loras": loras,
            "fields": self._model_fields(model_def, defaults),
            "locked_audio_steps": (defaults.get("num_inference_steps") if model_def.get("lock_inference_steps")
                                   and _audio_steps(model_def, defaults) else None),
            "fps": _safe_fps(model_def),
            "frames_minimum": min_f,
            "frames_maximum": max_f,
            "frames_steps": step_f,
            "video_length_locked": locked_f,
            "capabilities": _capabilities_for(model_def, model_def.get("metadata") or {}),
            "video_edit_modes": _video_edit_choices(model_def),
            "image_edit_modes": _image_edit_choices(model_def),
        }

    @staticmethod
    def _model_fields(model_def, defaults):
        fields: list[dict[str, Any]] = []
        seen_custom: set[str] = set()

        raw_custom_defs = model_def.get("custom_settings")
        custom_defaults = defaults.get("custom_settings") if isinstance(defaults.get("custom_settings"), dict) else {}

        if isinstance(raw_custom_defs, list):
            for entry in raw_custom_defs:
                if not isinstance(entry, dict):
                    continue
                key = str(entry.get("id") or entry.get("key") or "").strip()
                if not key or key in seen_custom:
                    continue
                seen_custom.add(key)
                default_val = custom_defaults.get(key, entry.get("default"))
                field = _infer_field(key, default_val, custom=True)
                if entry.get("label"):
                    field["label"] = str(entry["label"])
                if entry.get("type"):
                    t = str(entry["type"]).lower()
                    field["type"] = "integer" if t in ("int", "integer") else "number" if t in ("float", "number") else "boolean" if t in ("bool", "boolean") else "string"
                for attr in ("min", "max", "step"):
                    if entry.get(attr) is not None:
                        field[attr] = entry[attr]
                if "inc" in entry:
                    field["step"] = entry["inc"]
                choices = entry.get("choices") or entry.get("selection")
                if isinstance(choices, (list, tuple)) and choices:
                    field["choices"] = list(choices)
                if entry.get("description"):
                    field["description"] = str(entry["description"])
                fields.append(field)

        for key, default_val in custom_defaults.items():
            if key in seen_custom:
                continue
            seen_custom.add(key)
            fields.append(_infer_field(key, default_val, custom=True))

        audio = _classify_media_type(model_def, model_def.get("metadata") or {}) in ("audio", "speech")
        drama = audio and (model_def.get("audio_prompt_type_custom_option") or {}).get("label") == "Remove Unexpected Words"
        if audio:
            for field in fields:
                choices = field.get("choices") or []
                if choices and all(isinstance(x, (tuple, list)) and len(x) == 2 and type(x[1]) is int for x in choices):
                    field["type"] = "integer"
            # ZONOS3 Mini passes top_k and top_p to Sampling without declaring sliders.
            zonos = "zonos3_mini" in (model_def.get("architecture"), defaults.get("model_type"),
                                      (model_def.get("metadata") or {}).get("base_model_type"))
            switches = {"alt_guidance_scale": "alt_guidance", "temperature": "temperature",
                        "top_k": "top_k_slider", "top_p": "top_p_slider", "pause_seconds": "pause_between_sentences",
                        "alt_scale": "alt_scale"}
            for key, label, maximum, step in (
                ("alt_guidance_scale", "LM guidance", 20, .1), ("temperature", "Temperature", None, .01),
                ("top_k", "Top K", None, 1), ("top_p", "Top P", 1, .01),
                ("pause_seconds", "Sentence pause (seconds)", None, .01),
                ("alt_scale", "Guidance rescale", 1, .01),
            ):
                enabled = (model_def.get(switches[key]) or (drama and key == "alt_scale")
                           or (zonos and key in ("top_k", "top_p"))
                           or (key == "top_p" and model_def.get("architecture") == "fish_drama3"))
                if enabled and key in defaults and key not in seen_custom:
                    fields.append(dict(key=key, label=label, min=0, max=maximum, step=step,
                                       type="integer" if step == 1 else "number", default=defaults[key], custom=False))
        phases = model_def.get("guidance_max_phases", 0)
        supported = {
            "num_inference_steps": not model_def.get("lock_inference_steps") and (not audio or _audio_steps(model_def, defaults)),
            "guidance_phases": phases >= 2 and not model_def.get("lock_guidance_phases"),
            "guidance2_scale": phases >= 2,
            "switch_threshold": phases >= 2,
            "switch_threshold2": phases >= 3,
            "audio_guidance_scale": drama or model_def.get("audio_guidance"),
            "embedded_guidance_scale": model_def.get("embedded_guidance"),
            "sliding_window_size": model_def.get("sliding_window"),
            "sliding_window_overlap": model_def.get("sliding_window"),
        }
        for spec in CURATED_FIELD_SPECS:
            key = spec["key"]
            if key not in defaults or not supported.get(key, True):
                continue
            field = dict(spec)
            if audio and (key == "denoising_strength" or
                          (key == "flow_shift" and not model_def.get("flow_shift")) or
                          (key == "cfg_star_switch" and not model_def.get("cfg_star"))):
                continue
            if audio and key == "guidance_scale" and model_def.get("guidance_max_phases") == 0 and not drama:
                field["readonly"] = True
            if audio and key in seen_custom:
                continue
            if drama and key == "guidance_scale":
                field["min"] = 1
            if key in ("switch_threshold", "switch_threshold2"):
                declared = model_def.get(key)
                if isinstance(declared, dict):
                    for attr in ("min", "max", "step", "label"):
                        if declared.get(attr) is not None:
                            field[attr] = declared[attr]
                    if declared.get("type") in ("number", "float"):
                        field["type"] = "number"
            if key == "guidance_phases":
                field["max"] = phases
            if key == "sample_solver":
                if not model_def.get("sample_solvers"):
                    continue
                field["choices"] = model_def["sample_solvers"]
            field["default"] = defaults[key]
            field["custom"] = False
            fields.append(field)

        if audio:
            cache_choices = [("None", "")]
            if model_def.get("spectrum_cache"):
                cache_choices.append(("Spectrum Feature Forecasting", "spectrum"))
            thresholds = model_def.get("skip_steps_multiplier_choices")
            if model_def.get("first_block_cache") and thresholds:
                cache_choices.append(("First Block Cache", "first_block"))
                fields.append(dict(key="skip_steps_multiplier", label=model_def.get("skip_steps_multiplier_label") or "First Block Cache threshold",
                                   type="number", choices=thresholds, custom=False, default=defaults.get("skip_steps_multiplier")))
            if len(cache_choices) > 1:
                fields.extend([
                    dict(key="skip_steps_cache_type", label="Step skipping", type="string", choices=cache_choices,
                         description="Skipping steps can reduce quality. Keep an initial warmup.",
                         custom=False, default=defaults.get("skip_steps_cache_type") or ""),
                    dict(key="skip_steps_start_step_perc", label="Start skipping at (%)", type="integer",
                         min=0, max=100, step=1, custom=False, default=defaults.get("skip_steps_start_step_perc")),
                ])
            native = extra_settings.iter_defs(model_def)
            for field in fields:
                if field["custom"] or field.get("readonly"):
                    continue
                key = field["key"]
                if key in native:
                    spec = native[key]
                    field.update(min=spec.min, max=spec.max, step=spec.step)
                if key == "pause_seconds":
                    field.update(max=2, step=.05)
                if key == "sample_solver" and not field["default"] and model_def.get("architecture") == "ace_step_v1":
                    field["default"] = "euler"
                if key == "num_inference_steps" and model_def.get("architecture") == "ace_music_v1_flash":
                    field["min"] = 2
        return fields

    # Universal Adaptation ---------------------------------------------------------------------------------------------------
    def resolve_resolution(self, aspect: str, tier: str, model_def: dict[str, Any]) -> str:
        aspect_key = aspect if aspect in ASPECT_RATIOS else "16:9"
        tier_key = tier if tier in TIER_SHORT_SIDE else "720p"
        target = STANDARD_RESOLUTIONS.get(aspect_key, {}).get(tier_key)
        if not target:
            w_r, h_r = ASPECT_RATIOS[aspect_key]
            short = TIER_SHORT_SIDE[tier_key]
            if w_r >= h_r:
                h = _snap16(short)
                w = _snap16(short * (w_r / h_r))
            else:
                w = _snap16(short)
                h = _snap16(short * (h_r / w_r))
            target = f"{w}x{h}"

        allowed = model_def.get("resolutions") or []
        parsed_allowed: list[tuple[str, int, int]] = []
        for entry in allowed:
            text = entry[1] if isinstance(entry, (list, tuple)) and len(entry) >= 2 else str(entry)
            match = re.fullmatch(r"\s*(\d+)\s*x\s*(\d+)\s*", text)
            if match:
                parsed_allowed.append((f"{match.group(1)}x{match.group(2)}", int(match.group(1)), int(match.group(2))))
        if not parsed_allowed:
            return target
        tw, th = (int(v) for v in target.split("x"))
        target_ratio = tw / max(1, th)
        target_area = tw * th
        best = min(
            parsed_allowed,
            key=lambda item: (abs((item[1] / max(1, item[2])) - target_ratio) * 2.0) + abs(math.log(max(1, item[1] * item[2]) / max(1, target_area))),
        )
        return best[0]

    @staticmethod
    def _snap_video_length(frames: int, model_def: dict[str, Any]) -> int:
        minimum = int(model_def.get("frames_minimum") or 17)
        step = max(1, int(model_def.get("frames_steps") or 4))
        raw = max(minimum, int(frames))
        k = max(0, round((raw - minimum) / step))
        snapped = minimum + k * step
        if snapped > MAX_VIDEO_LENGTH:
            k_max = max(0, (MAX_VIDEO_LENGTH - minimum) // step)
            snapped = min(MAX_VIDEO_LENGTH, minimum + k_max * step)
        return snapped

    def resolve_video_length(self, duration_s: float, model_def: dict[str, Any]) -> int:
        fps = _safe_fps(model_def)
        return self._snap_video_length(round(float(duration_s) * fps), model_def)

    def _probe_media_meta(self, path: Path) -> dict[str, Any]:
        kind = _kind_from_suffix(path)
        if not kind or not path.is_file():
            return {}
        try:
            stat = path.stat()
        except OSError:
            return {}
        cache_key = (str(path), stat.st_mtime_ns, stat.st_size)
        with self._lock:
            cached = self._media_meta_cache.get(cache_key)
        if cached is not None:
            return dict(cached)
        meta: dict[str, Any] = {}
        if kind == "image":
            from PIL import Image
            try:
                with Image.open(path) as img:
                    w, h = img.size[::-1] if img.getexif().get(274) in (5, 6, 7, 8) else img.size
                    meta["dimensions"] = f"{w}x{h}"
            except (OSError, ValueError, Image.DecompressionBombError):
                pass
        elif kind == "video":
            try:
                import av
                with av.open(str(path), options={"protocol_whitelist": "file"}) as clip:
                    meta["has_audio"] = bool(clip.streams.audio)
                    stream = clip.streams.video[0] if clip.streams.video else None
                    if stream is not None:
                        meta["codec"] = stream.codec_context.name
                        meta["audio_codec"] = clip.streams.audio[0].codec_context.name if clip.streams.audio else None
                        if stream.width and stream.height:
                            w, h = int(stream.width), int(stream.height)
                            for sd in getattr(stream, "side_data", None) or ():
                                if "displaymatrix" in str(getattr(sd, "type", sd)).lower() and hasattr(sd, "rotation"):
                                    if sd.rotation % 180 == 90:
                                        w, h = h, w
                                    break
                            meta["dimensions"] = f"{w}x{h}"
                        rate = float(stream.average_rate or stream.base_rate or 0)
                        if rate > 0 and math.isfinite(rate):
                            meta["fps"] = round(rate, 2)
                        frames = int(stream.frames or 0)
                        dur = None
                        if stream.duration and stream.time_base:
                            dur = float(stream.duration * stream.time_base)
                        elif clip.duration:
                            dur = float(clip.duration) / 1_000_000.0
                        if frames <= 0 and dur and rate > 0:
                            frames = round(dur * rate)
                        if frames > 0:
                            meta["frames"] = frames
                        if (not dur or dur <= 0) and frames > 0 and rate > 0:
                            dur = frames / rate
                        if dur and dur > 0 and math.isfinite(dur):
                            meta["duration_s"] = round(dur, 2)
            except Exception:
                pass
        elif kind == "audio":
            try:
                import av
                with av.open(str(path), options={"protocol_whitelist": "file"}) as clip:
                    dur = float(clip.duration) / 1_000_000.0 if clip.duration else None
                    if (not dur or dur <= 0) and clip.streams.audio:
                        astream = clip.streams.audio[0]
                        if astream.duration and astream.time_base:
                            dur = float(astream.duration * astream.time_base)
                    if dur and dur > 0 and math.isfinite(dur):
                        meta["duration_s"] = round(dur, 2)
            except Exception:
                pass
        elif kind == "3d":
            try:
                from shared.utils.mesh_outputs import asset_summary, splat_viewer_options
                summary = asset_summary(str(path))
                if isinstance(summary, dict):
                    meta["mesh_summary"] = summary
                if path.suffix.lower() == ".ply":
                    opts = splat_viewer_options(str(path))
                    if isinstance(opts, dict):
                        meta["viewer_options"] = opts
            except Exception:
                pass
        with self._lock:
            if len(self._media_meta_cache) >= 1000:
                self._media_meta_cache.pop(next(iter(self._media_meta_cache)))
            self._media_meta_cache[cache_key] = dict(meta)
        return meta

    def lip_probe(self, name, revision):
        if name.startswith("studio_uploads/"):
            path = self.resolve_safe_file(name)
            if (path.parent != self.uploads_dir().resolve() or name != f"studio_uploads/{path.name}"
                    or _kind_from_suffix(path) != "video"):
                raise PermissionError("Choose a Studio video upload.")
            if str(path.stat().st_mtime_ns) != revision:
                raise ValueError("Upload changed. Select it again.")
        else:
            path, _ = self._gallery_media(name, revision, ("video",))
        details = inspect_video(path, revision, path.stat().st_size)
        duration = details["video"].get("duration")
        if not duration or duration == "N/A":
            import av
            with av.open(str(path), options={"protocol_whitelist": "file"}) as clip:
                duration = (clip.duration or 0) / 1_000_000
        if not duration:
            raise ValueError("Could not determine video duration.")
        return {
            "path": path,
            "display_size": details["display_size"],
            "duration_ms": round(float(duration) * 1000),
            "has_audio": bool(details.get("audio")),
        }

    def lip_source(self, name, revision):
        info = self.lip_probe(name, revision)
        return info["path"], info["display_size"], info["duration_ms"]

    def dub_video(self, spec: dict[str, Any]) -> dict[str, Any]:
        session = self._session()
        info = self.lip_probe(spec["path"], spec["revision"])
        source = info["path"]
        duration_ms = info["duration_ms"]
        has_audio = info["has_audio"]
        details = inspect_video(source, spec["revision"], source.stat().st_size)
        codec = details["video"].get("codec_name")

        cues = sorted(spec.get("cues") or [], key=lambda c: (int(c["start_ms"]), int(c["end_ms"])))
        if not cues:
            raise ValueError("Provide at least one subtitle cue to dub.")
        if len(cues) > MAX_DUB_CUES:
            raise ValueError(f"Dubbing supports at most {MAX_DUB_CUES} subtitles (received {len(cues)}).")

        raw_speakers = spec.get("speakers") or []
        speaker_map: dict[str, dict[str, Any]] = {}
        for spk in raw_speakers:
            sid = str(spk.get("id") or "").strip()
            sname = str(spk.get("name") or "").strip()
            if not sid or not sname:
                raise ValueError("Each speaker needs a valid ID and name.")
            if sid in speaker_map:
                raise ValueError(f"Duplicate speaker ID '{sid}'.")
            spk_guide = spk.get("audio_guide")
            if spk_guide:
                try:
                    guide_path = self.resolve_safe_file(spk_guide)
                except Exception:
                    raise ValueError(f"Voice reference for {sname} is missing or invalid. Re-upload or clear it.") from None
                if _kind_from_suffix(guide_path) != "audio":
                    raise ValueError(f"Voice reference for {sname} must be an audio file.")
            speaker_map[sid] = {
                "id": sid,
                "name": sname,
                "audio_guide": spk_guide or None,
                "muted": bool(spk.get("muted", False)),
            }

        prev_end_by_speaker: dict[str | None, int] = {}
        for cue in cues:
            start_ms, end_ms = int(cue["start_ms"]), int(cue["end_ms"])
            text = str(cue.get("text") or "").strip()
            sid = cue.get("speaker_id")
            if sid is not None and sid not in speaker_map:
                raise ValueError(f"Unknown speaker ID '{sid}'.")
            prev_end = prev_end_by_speaker.get(sid, 0)
            if start_ms < prev_end or end_ms <= start_ms or end_ms > duration_ms or not text:
                raise ValueError("Check cue timestamps, same-speaker overlaps, and empty text before dubbing.")
            prev_end_by_speaker[sid] = end_ms

        mix_mode = spec.get("mix_mode", "replace")
        if mix_mode == "mix" and not has_audio:
            raise ValueError("Mixing requires an original audio track.")
        original_volume = int(spec.get("original_volume", 20))
        attach_subtitles = bool(spec.get("attach_subtitles", True))
        include_speaker_labels = bool(spec.get("include_speaker_labels", False))
        model_type = str(spec["model_type"])
        model_def = session.get_model_def(model_type)
        if model_def is None or _classify_media_type(model_def, model_def.get("metadata") or {}) != "speech":
            raise ValueError("Choose an installed Speech model.")

        audio_guide = spec.get("audio_guide")
        if audio_guide:
            try:
                guide_path = self.resolve_safe_file(audio_guide)
            except Exception:
                raise ValueError("Voice reference is missing or invalid. Re-upload or clear it.") from None
            if _kind_from_suffix(guide_path) != "audio":
                raise ValueError("Voice reference must be an audio file.")

        active_cues = [
            cue for cue in cues
            if not (cue.get("speaker_id") and speaker_map[cue["speaker_id"]]["muted"])
        ]
        if not active_cues:
            raise ValueError("All subtitles are muted. Unmute at least one speaker to dub.")

        def cue_voice_for(cue: dict[str, Any]) -> str | None:
            sid = cue.get("speaker_id")
            if sid and sid in speaker_map:
                return speaker_map[sid]["audio_guide"]
            return audio_guide or None

        seed_val = spec.get("seed")
        seed = int(seed_val if seed_val is not None else -1)

        # Validate Speech settings upfront for every distinct voice configuration before queueing.
        checked_guides: set[str | None] = set()
        for cue in active_cues:
            cue_guide = cue_voice_for(cue)
            if cue_guide in checked_guides:
                continue
            checked_guides.add(cue_guide)
            probe_payload = {
                "model_type": model_type,
                "task_name": "Voice reference" if cue_guide else "Text to speech",
                "prompt": cue["text"].strip(),
                "seed": seed,
                "attachments": {"audio_guide": cue_guide} if cue_guide else {},
            }
            self._prepare_settings(session, probe_payload, write_temp_media=False)

        speaker_names = {sid: info_s["name"] for sid, info_s in speaker_map.items()}
        ffmpeg = self._ffmpeg_bin()
        job_holder: list[str] = []

        def set_status(pct: int, text: str):
            if not job_holder:
                return
            jid = job_holder[0]
            with self._lock:
                cur = self._jobs.get(jid)
                if cur is None:
                    return
                cur["progress"] = pct
                cur["status_text"] = text
                snap = copy.deepcopy(cur)
            self.publish({"type": "job", "job": snap})

        def render(stop):
            work_root = self.outputs_dir() / ".studio-work"
            work_root.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(dir=work_root, prefix="dub-") as tmp_dir:
                tmp_path = Path(tmp_dir)
                cue_files: list[tuple[dict, Path]] = []
                for idx, cue in enumerate(active_cues):
                    if stop.is_set():
                        raise InterruptedError("Cancelled")
                    set_status(int((idx / max(1, len(active_cues))) * 75), f"Synthesizing cue {idx + 1}/{len(active_cues)}")
                    prefix = f"studioDub_{job_id}_{idx:03d}"
                    cue_artifacts: list[Path] = []
                    cue_guide = cue_voice_for(cue)
                    cue_payload = {
                        "model_type": model_type,
                        "task_name": "Voice reference" if cue_guide else "Text to speech",
                        "prompt": cue["text"].strip(),
                        "seed": seed + idx if seed >= 0 else seed,
                        "attachments": {"audio_guide": cue_guide} if cue_guide else {},
                    }
                    try:
                        settings, _, _ = self._prepare_settings(
                            session, cue_payload, write_temp_media=True, temp_artifacts=cue_artifacts,
                        )
                        settings["output_filename"] = prefix
                        tts_handle = session.submit_task(settings)
                        done_evt = threading.Event()
                        def watch_cancel():
                            while not done_evt.wait(0.15):
                                if stop.is_set():
                                    try:
                                        tts_handle.cancel()
                                    except Exception:
                                        pass
                                    return
                        watcher = threading.Thread(target=watch_cancel, daemon=True)
                        watcher.start()
                        try:
                            tts_result = tts_handle.result()
                        finally:
                            done_evt.set()
                            watcher.join(timeout=1.0)
                        if stop.is_set():
                            raise InterruptedError("Cancelled")
                        if not getattr(tts_result, "success", False):
                            errs = getattr(tts_result, "errors", None) or ["Speech synthesis failed."]
                            raise ValueError(str(errs[0]))
                        gen_files = [Path(str(p)) for p in (getattr(tts_result, "generated_files", None) or [])]
                        audio_out = next((p for p in gen_files if _kind_from_suffix(p) == "audio"), None)
                        if audio_out is None:
                            raise ValueError("Speech model did not produce an audio file.")
                        resolved_audio = self.resolve_safe_file(str(audio_out))
                        local_audio = tmp_path / f"cue_{idx}{resolved_audio.suffix}"
                        shutil.copy2(resolved_audio, local_audio)
                        cue_files.append((cue, local_audio))
                    finally:
                        for artifact in cue_artifacts:
                            artifact.unlink(missing_ok=True)
                        # The private cue prefix also covers sidecars and cancelled renders.
                        for artifact in self.outputs_dir().glob(prefix + "*"):
                            if artifact.is_file():
                                artifact.unlink(missing_ok=True)

                if stop.is_set():
                    raise InterruptedError("Cancelled")
                set_status(80, "Aligning speech timeline")
                dub_wav = tmp_path / "dub.wav"
                warnings = build_dub_timeline(ffmpeg, cue_files, duration_ms, dub_wav, stop)
                if warnings:
                    with self._lock:
                        self._jobs[job_id]["warnings"] = warnings

                srt_path = None
                if attach_subtitles:
                    srt_path = tmp_path / "subtitles.srt"
                    srt_path.write_text(
                        format_srt(active_cues, speaker_names if include_speaker_labels else None),
                        encoding="utf-8",
                    )

                set_status(90, "Muxing dubbed video")
                staged_mp4 = tmp_path / f"Dubbed-{source.stem[:60]}-{uuid.uuid4().hex[:8]}.mp4"
                mux_dubbed_video(
                    ffmpeg, source, dub_wav, srt_path, staged_mp4,
                    duration_ms / 1000.0, mix_mode, original_volume, has_audio, codec, stop,
                )
                if stop.is_set():
                    raise InterruptedError("Cancelled")
                self.lip_source(spec["path"], spec["revision"])
                destination = self.outputs_dir() / staged_mp4.name
                publish_file(staged_mp4, destination)
                return destination

        first_guide = cue_voice_for(active_cues[0]) or audio_guide
        links = {
            "video_source": spec["path"],
            "task": "Lip dubbing",
            "dub_model": model_type,
            **({"audio_guide": first_guide} if first_guide else {}),
        }
        job_id = uuid.uuid4().hex
        job_holder.append(job_id)
        record = dict(
            id=job_id,
            media_type="video",
            model_type=model_type,
            model_name=str(model_def.get("name") or model_type),
            task_name="Dub video",
            prompt=active_cues[0]["text"].strip()[:200],
            edit_source=spec["path"],
            status="running",
            phase="render",
            status_text="Synthesizing speech",
            progress=0,
            outputs=[],
            error=None,
            created_at=time.time(),
        )
        handle = LocalRender(render)
        with self._lock:
            self._ensure_storage_initialized_locked()
            self._jobs[job_id] = record
            self._job_handles[job_id] = handle
            snapshot = dict(record)
            self._save_jobs_locked()
        self.publish({"type": "job", "job": snapshot})
        threading.Thread(target=self._watch_job, args=(job_id, handle, links),
                         name=f"StudioDub-{job_id}", daemon=True).start()
        return {"jobs": [snapshot]}

    def video_details(self, name: str, revision: str) -> dict:
        path, _ = self._gallery_media(name, revision, ("video",))
        details = inspect_video(path, revision, path.stat().st_size)
        self._gallery_media(name, revision, ("video",))
        return details

    def media_meta(self, raw_path: str) -> dict[str, Any]:
        path = self.resolve_safe_file(raw_path)
        meta = self._probe_media_meta(path)
        return {k: meta[k] for k in ("dimensions", "duration_s", "fps", "frames", "has_audio", "mesh_summary", "viewer_options") if k in meta}

    def render_3d_view(self, name: str, revision: str, angle: str = "front", mode: str = "shaded", resolution: int = 512) -> bytes:
        path, _ = self._gallery_media(name, revision, allowed_kinds=("3d",))
        if path.suffix.lower() not in (".glb", ".ply"):
            raise ValueError("3D angle rendering is only supported for GLB meshes and PLY splats.")
        angle_key = "three_quarter" if str(angle or "").strip().lower() in ("iso", "three_quarter", "3/4") else str(angle or "front").strip().lower()
        if angle_key not in ("front", "back", "left", "right", "top", "bottom", "three_quarter"):
            raise ValueError("Unsupported 3D view angle.")
        mode_key = str(mode or "shaded").strip().lower()
        if mode_key not in ("shaded", "normal", "depth"):
            raise ValueError("Unsupported 3D render mode.")
        res = max(128, min(int(resolution), 1024))
        cache_key = (str(path), str(revision), angle_key, mode_key, res)
        with self._lock:
            cached = self._mesh_view_cache.get(cache_key)
        if cached is not None:
            return cached
        from shared.utils.mesh_outputs import render_asset_views
        views = render_asset_views(str(path), [angle_key], res, mode=mode_key)
        if not views:
            raise ValueError("Could not render 3D view.")
        buf = io.BytesIO()
        views[0].save(buf, format="PNG")
        data = buf.getvalue()
        with self._lock:
            if len(self._mesh_view_cache) >= 64:
                self._mesh_view_cache.pop(next(iter(self._mesh_view_cache)))
            self._mesh_view_cache[cache_key] = data
        return data

    # Uploads & Safe File Access ---------------------------------------------------------------------------------------------
    def upload_attachment(self, filename: str, data: bytes) -> dict[str, Any]:
        safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(filename or "upload.bin").name).strip("._") or "upload.bin"
        kind = _kind_from_suffix(Path(safe_name))
        if not kind:
            raise ValueError("Choose an image, video, audio or mesh file.")
        if len(data) > MAX_UPLOAD_BYTES:
            raise ValueError(f"File is too large (limit {MAX_UPLOAD_BYTES // (1024 * 1024)} MB).")
        if kind == "custom":
            if len(data) > 1048576 or not data.decode("utf-8-sig").strip() or b"\0" in data:
                raise ValueError("Choose a UTF-8 ABC score up to 1 MB.")
        if kind == "image":
            # Extension alone is not proof: decode-check images and cap pixels
            # so a mislabelled or decompression-bomb file cannot reach PIL later.
            from PIL import Image
            try:
                with Image.open(io.BytesIO(data)) as probe:
                    if probe.width * probe.height > MAX_IMAGE_PIXELS:
                        raise ValueError("Image dimensions are too large.")
                    probe.verify()
            except ValueError:
                raise
            except Exception as error:
                raise ValueError("That file is not a readable image.") from error
        dest = self.uploads_dir() / f"{uuid.uuid4().hex[:8]}-{safe_name}"
        dest.write_bytes(data)
        rel = dest.relative_to(self.outputs_dir()).as_posix()
        meta = self._probe_media_meta(dest)
        return {
            "path": rel,
            "abs_path": str(dest),
            "revision": str(dest.stat().st_mtime_ns),
            "name": safe_name,
            "kind": _kind_from_suffix(dest) or "file",
            **{k: meta[k] for k in ("dimensions", "duration_s", "fps", "frames", "has_audio") if k in meta},
        }

    def resolve_safe_file(self, raw_path: str) -> Path:
        if not raw_path or not str(raw_path).strip():
            raise FileNotFoundError("Empty file path.")
        out_root = self.outputs_dir().resolve()
        candidate = Path(raw_path)
        resolved = candidate.resolve() if candidate.is_absolute() else (out_root / candidate).resolve()
        if not resolved.is_relative_to(out_root):
            raise PermissionError("File path is outside the WanGP outputs directory.")
        if any(part.startswith(".") for part in resolved.relative_to(out_root).parts):
            # Deleted media (.studio-trash) and Studio internals
            # (.studio-sources) must not be downloadable by path.
            raise PermissionError("File path is inside a hidden Studio folder.")
        if not resolved.is_file() or not _kind_from_suffix(resolved):
            raise FileNotFoundError("File not found.")
        return resolved

    # Generation & Queue -----------------------------------------------------------------------------------------------------
    def _soundtrack_source(self, payload):
        if payload.get("task_name") != SOUNDTRACK_TASK:
            raise ValueError("Choose Create audio for video.")
        raw = (payload.get("attachments") or {}).get("video_source")
        if not isinstance(raw, str) or not raw:
            raise ValueError("Add a reference video.")
        path = self.resolve_safe_file(raw)
        if _kind_from_suffix(path) != "video":
            raise ValueError("Choose a video file.")
        revision = str(path.stat().st_mtime_ns)
        if payload.get("video_source_revision") not in (None, revision):
            raise ValueError("The video changed. Select it again.")
        meta = self._probe_media_meta(path)
        if not meta.get("dimensions") or (meta.get("duration_s") or 0) < 1:
            raise ValueError("Use a readable video at least one second long.")
        return path, revision, meta

    def preview_output(self, payload):
        if payload["model_type"] in _soundtrack_methods():
            _soundtrack_model(payload["model_type"])
            _, _, meta = self._soundtrack_source(payload)
            return dict(resolution=meta["dimensions"], duration_s=meta["duration_s"], warnings=[])
        model_def = self._session().get_model_def(payload["model_type"])
        if model_def is None:
            raise ValueError("Unknown model.")
        media_type = _classify_media_type(model_def, model_def.get("metadata") or {})
        return self._resolve_output(payload, model_def, media_type)

    def _probe_video_guide(self, raw_path: Any) -> tuple[int | None, bool]:
        """Return (frame_count_or_none, has_audio) for a video attachment without full decode."""
        if not raw_path:
            return None, False
        try:
            path = self.resolve_safe_file(str(raw_path))
            if _kind_from_suffix(path) != "video":
                return None, False
            meta = self._probe_media_meta(path)
            frames = meta.get("frames")
            return (int(frames) if frames and int(frames) > 0 else None), bool(meta.get("has_audio"))
        except Exception:
            return None, False

    def _slot_media_size(self, source: str, expected_kind: str) -> tuple[int, int]:
        path = self.resolve_safe_file(source)
        if _kind_from_suffix(path) != expected_kind:
            raise ValueError(f"Wrong file type for {expected_kind}.")
        if expected_kind == "image":
            from PIL import Image
            try:
                with Image.open(path) as img:
                    return img.size[::-1] if img.getexif().get(274) in (5, 6, 7, 8) else img.size
            except OSError as error:
                raise ValueError("Cannot read the source image dimensions.") from error
        meta = self._probe_media_meta(path)
        dims = meta.get("dimensions")
        if dims and "x" in dims:
            w, h = map(int, dims.split("x"))
            if w > 0 and h > 0:
                return w, h
        raise ValueError("Cannot read the source video dimensions.")

    def _guide_size(self, payload, media_type):
        slot = media_type + "_guide"
        source = (payload.get("attachments") or {}).get(slot)
        if not source:
            raise ValueError(f"Add a source {media_type} to calculate margins.")
        return self._slot_media_size(source, media_type)

    @staticmethod
    def _tile_size(width, height, md):
        tw, th = _fit_dimensions_to_budget(min(width, 1024), min(height, 1024), md, upscale=True)
        return min(width, tw), min(height, th)

    def _upscale_plan(self, payload, md):
        meta = md.get("metadata") or {}
        route = _upscale_route(md, meta)
        if not route or _capabilities_for(md, meta)["required_file"]:
            raise ValueError("Select a plain image editor or a selected-size reference model.")
        if not (payload.get("attachments") or {}).get("image_guide"):
            raise ValueError("Add a source image to upscale.")
        w, h = self._guide_size(payload, "image")
        scale = float(payload.get("upscale_scale", 2))
        if not math.isfinite(scale) or scale <= 1:
            raise ValueError("Choose a scale above 1.")
        if max(w, h) * scale >= 2**31:
            raise ValueError("Dimensions exceed the image library's integer range.")
        block = max(16, int(md.get("vae_block_size") or 16))
        width, height = (max(block, round(d * scale / block) * block) for d in (w, h))
        if width <= w or height <= h:
            raise ValueError("Increase the scale to enlarge both dimensions.")
        from PIL import Image
        pixel_limit = min(MAX_IMAGE_PIXELS, 2 * Image.MAX_IMAGE_PIXELS) if Image.MAX_IMAGE_PIXELS else MAX_IMAGE_PIXELS
        if width * height > pixel_limit:
            raise ValueError("The resulting image would exceed the pixel safety limit.")
        warnings = []
        plan = dict(resolution=f"{width}x{height}", source=f"{w}x{h}", route=route, warnings=warnings)
        limits = _upscale_limits(md)
        plan["upscale_limits"] = limits
        tw, th = width, height
        if payload.get("upscale_tiled"):
            tw, th = self._tile_size(width, height, md)
            if min(tw, th) < 256:
                warnings.append("Tiles smaller than 256 px may lose detail or fail.")
            plan.update(tile=(tw, th), count=len(positions(width, tw)) * len(positions(height, th)))
            if plan["count"] > 64:
                warnings.append("Over 64 tiles. This may take a long time.")
            if width * height > max(MAX_CUSTOM_RESOLUTION_PIXELS, limits["pixels"]):
                warnings.append("Large tiled canvas. Blending may use substantial RAM.")
        else:
            fitted = _fit_dimensions_to_budget(width, height, md, upscale=True)
            if fitted != (width, height):
                source = "WanGP default" if limits["fallback"] else "model"
                warnings.append(f"Above the {source} recommendation ({fitted[0]}x{fitted[1]} at this aspect). "
                                "WanGP may resize or run out of VRAM. Tiles are optional.")
        if limits["allowed"] is not None and f"{tw}x{th}" not in limits["allowed"]:
            warnings.append(f"{tw}x{th} is outside this model’s fixed sizes. WanGP may reject it.")
        elif tw * th < limits["minimum"]:
            warnings.append(f"{tw}x{th} is below this model’s recommended minimum.")
        return plan

    def _edit_plan(self, payload, md):
        task = payload["task_name"]
        meta = md.get("metadata") or {}
        caps = _capabilities_for(md, meta)
        if not caps[EDIT_TASKS[task]] or caps["required_file"]:
            raise ValueError(f"Select a compatible model for {task}.")
        editor = _editor(md, meta)
        refs = (payload.get("attachments") or {}).get("image_refs")
        if not isinstance(refs, list) or not refs or not all(isinstance(r, str) and r for r in refs):
            raise ValueError("Add the original picture first.")
        if len(refs) > editor["limit"]:
            raise ValueError(f"This editor accepts up to {editor['limit']} images including the original.")
        w, h = self._guide_size({"attachments": {"image_guide": refs[0]}}, "image")
        budget = _upscale_limits(md)["pixels"]
        ratio = min(1, math.sqrt(budget / (w*h)))
        if task in ("Character Swap", "Layer Decomposition", "Remove Background"):
            ratio = math.sqrt(min(budget, 1024**2) / (w*h))
            if task != "Character Swap":
                ratio = min(1, ratio)
        elif payload.get("edit_size") == "model":
            ratio = math.sqrt(budget / (w*h))
        width, height = _fit_dimensions_to_budget(round(w*ratio), round(h*ratio), md, upscale=True)
        return dict(resolution=f"{width}x{height}", edit_route=editor["route"], source=f"{w}x{h}")

    def _resolve_video_timing(self, payload: dict[str, Any], model_def: dict[str, Any], mode: str, warnings: list[str]) -> dict[str, Any]:
        fps = _safe_fps(model_def)
        min_f, max_f, _, locked_f = _video_frame_bounds(model_def)
        duration_s = float(payload.get("duration_s") or 5.0)
        if not math.isfinite(duration_s) or not 0 < duration_s <= MAX_DURATION_S:
            raise ValueError(f"Duration must be between 0 and {MAX_DURATION_S:g} seconds.")
        duration_mode = str(payload.get("duration_mode") or "manual").strip()
        task_name = str(payload.get("task_name") or "").strip()
        attachments = payload.get("attachments") or {}
        src_path = attachments.get("video_guide") or attachments.get("video_source")
        src_meta: dict[str, Any] = {}
        if src_path:
            try:
                src_meta = self._probe_media_meta(self.resolve_safe_file(str(src_path)))
            except (OSError, ValueError, PermissionError):
                src_meta = {}
        src_frames = src_meta.get("frames")
        src_dur = src_meta.get("duration_s")
        if attachments.get("video_guide") and not src_frames:
            probed_frames, _ = self._probe_video_guide(attachments["video_guide"])
            if probed_frames:
                src_frames = probed_frames

        # Preserve the original integer count until the duration is edited.
        explicit_length = payload.get("video_length")
        if locked_f is not None:
            video_length = locked_f
            if explicit_length is not None and int(explicit_length) != locked_f:
                warnings.append(f"Model locks length to {locked_f}f ({locked_f / fps:.1f}s).")
            elif duration_mode == "manual" and abs(duration_s - locked_f / fps) > 0.4:
                warnings.append(f"Model locks length to {locked_f}f ({locked_f / fps:.1f}s).")
        elif explicit_length is not None:
            video_length = int(explicit_length)
            if not 1 <= video_length <= MAX_VIDEO_LENGTH:
                raise ValueError(f"Video length must be between 1 and {MAX_VIDEO_LENGTH} frames.")
        elif (duration_mode == "auto" or mode) and (task_name in VIDEO_MATCH_LENGTH_TASKS or mode) and attachments.get("video_guide") and (src_frames or src_dur):
            if src_dur and src_meta.get("fps") and "force_fps" not in model_def and abs(src_meta["fps"] - fps) > 1.5:
                raw_target = round(src_dur * fps)
            else:
                raw_target = int(src_frames or round(src_dur * fps))
            snapped = self._snap_video_length(raw_target, model_def)
            if snapped > max_f:
                video_length = max_f
                src_label = f"{src_dur:.1f}s" if src_dur else f"{raw_target}f"
                warnings.append(f"Source length ({src_label}) exceeds model max; clamped to {max_f / fps:.1f}s ({max_f}f).")
            else:
                video_length = snapped
        else:
            raw_dur_frames = self.resolve_video_length(duration_s, model_def)
            if raw_dur_frames > max_f:
                video_length = max_f
                warnings.append(f"Requested {duration_s:g}s exceeds model max ({max_f / fps:.1f}s / {max_f}f); clamped.")
            else:
                video_length = raw_dur_frames

        if (task_name in VIDEO_MATCH_LENGTH_TASKS or mode) and attachments.get("video_guide") and (src_frames or src_dur) and duration_mode != "auto" and not mode:
            src_fps_val = float(src_meta.get("fps") or fps)
            src_s = float(src_dur or (src_frames / max(1.0, src_fps_val)))
            out_s = video_length / fps
            cmp_frames = int(src_frames or round(src_s * fps))
            if abs(out_s - src_s) / max(0.5, src_s) > 0.15 and abs(video_length - cmp_frames) > 4:
                warnings.append(f"Output length ({out_s:.1f}s / {video_length}f) differs from source ({src_s:.1f}s).")

        return {
            "video_length": video_length,
            "fps": fps,
            "frames_minimum": min_f,
            "frames_maximum": max_f,
            "duration_min": round(min_f / fps, 2),
            "duration_max": round(max_f / fps, 2),
            "video_length_locked": locked_f,
        }

    def _resolve_output(self, payload, model_def, media_type):
        """Resolve output geometry without generating media or writing masks."""
        if payload.get("task_name") in EDIT_TASKS:
            return self._edit_plan(payload, model_def)
        if payload.get("task_name") == "AI Upscale":
            return self._upscale_plan(payload, model_def)
        if media_type not in ("image", "video"):
            return {}
        task_name = str(payload.get("task_name") or "").strip()
        framing = payload.get("image_framing")
        if (media_type == "image" and framing in ("source", "model")
                and task_name in ("Edit with references", "Image to image", "Inpaint")):
            attachments = payload.get("attachments") or {}
            refs = attachments.get("image_refs") or []
            source = refs[0] if task_name == "Edit with references" and isinstance(refs, list) and refs else attachments.get("image_guide")
            if not isinstance(source, str) or not source:
                raise ValueError("Add a source image to calculate framing.")
            w, h = self._guide_size({"attachments": {"image_guide": source}}, "image")
            ratio = math.sqrt(_upscale_limits(model_def)["pixels"] / (w * h)) if framing == "model" else 1
            tw, th = _fit_dimensions_to_budget(round(w*ratio), round(h*ratio), model_def, upscale=True)
            return {"source": f"{w}x{h}", "resolution": f"{tw}x{th}"}
        settings: dict[str, Any] = {}
        warnings: list[str] = []
        tier = str(payload.get("resolution_tier") or "720p")
        aspect = str(payload.get("aspect") or "16:9")
        mode = str(payload.get("video_outpaint_mode") or "").strip()
        ratio = str(payload.get("video_outpaint_ratio") or "").strip()
        margins = str(payload.get("video_outpaint_margins") or "").strip()
        if mode or ratio or margins or task_name in ("Outpaint image", "Outpaint a video"):
            mode = mode or ("margins" if margins and not ratio else "ratio")
            if mode == "ratio":
                aspect = ratio = _normalize_outpaint_ratio(ratio)
                if not ratio:
                    raise ValueError(f"Choose a target aspect ratio for {media_type} outpainting.")
                margins = _normalize_outpaint_margins(margins) or "0 0 50 50"
            elif mode == "margins":
                ratio = ""
                margins = _normalize_outpaint_margins(margins)
                if not margins or margins == "0 0 0 0":
                    raise ValueError("Set at least one non-zero outpaint margin.")
            else:
                raise ValueError(f"Unsupported {media_type} outpainting mode.")
            settings.update(mode=mode, ratio=ratio, margins=margins)

        video_source_spec = VIDEO_SOURCE_FRAMING_TASKS.get(task_name) if media_type == "video" and not mode else None
        if video_source_spec and framing in ("source", "model"):
            slot, expected_kind = video_source_spec
            source = (payload.get("attachments") or {}).get(slot)
            if not isinstance(source, str) or not source:
                raise ValueError(f"Add a source {expected_kind} to calculate framing.")
            sw, sh = self._slot_media_size(source, expected_kind)
            budget = _video_max_pixels(model_def)
            scale = min(1.0, math.sqrt(budget / max(1, sw * sh))) if framing == "source" else math.sqrt(budget / max(1, sw * sh))
            w, h = _fit_dimensions_to_budget(round(sw * scale), round(sh * scale), model_def, budget_override=budget)
            settings["source"] = f"{sw}x{sh}"
            settings["resolution"] = f"{w}x{h}"
            if (round(sw * scale), round(sh * scale)) != (w, h):
                settings["adjusted_from"] = f"{round(sw * scale)}x{round(sh * scale)}"
        else:
            if re.fullmatch(r"\d{2,5}x\d{2,5}", tier):
                width, height = map(int, tier.split("x"))
                if min(width, height) < 16 or max(width, height) > 8192 or width * height > MAX_CUSTOM_RESOLUTION_PIXELS:
                    raise ValueError("Invalid saved image dimensions.")
            elif mode == "margins" or (mode == "ratio" and aspect not in ASPECT_RATIOS):
                if mode == "margins":
                    w, h = self._guide_size(payload, media_type)
                    top, bottom, left, right = map(int, margins.split())
                    w += round(w * left / 100) + round(w * right / 100)
                    h += round(h * top / 100) + round(h * bottom / 100)
                else:
                    w, h = map(float, aspect.split(":"))
                    if not math.isfinite(w / h) or not 0.001 <= w / h <= 1000:
                        raise ValueError("Invalid outpaint aspect ratio.")
                short = TIER_SHORT_SIDE.get(tier, 720)
                width, height = round(short * w / min(w, h)), round(short * h / min(w, h))
            else:
                width, height = map(int, self.resolve_resolution(aspect, tier, model_def).split("x"))
            w, h = _fit_dimensions_to_budget(width, height, model_def)
            settings["resolution"] = f"{w}x{h}"
            if (width, height) != (w, h):
                settings["adjusted_from"] = f"{width}x{height}"
            if video_source_spec:
                slot, expected_kind = video_source_spec
                source = (payload.get("attachments") or {}).get(slot)
                if isinstance(source, str) and source:
                    try:
                        sw, sh = self._slot_media_size(source, expected_kind)
                        settings["source"] = f"{sw}x{sh}"
                        out_ratio = w / max(1, h)
                        src_ratio = sw / max(1, sh)
                        if abs(out_ratio - src_ratio) / max(out_ratio, src_ratio) > 0.08:
                            warnings.append(f"Output aspect ({w}x{h}) differs from source ({sw}x{sh}) and may crop or stretch.")
                    except ValueError:
                        pass

        if media_type == "image" and mode:
            limits = _upscale_limits(model_def)
            if limits["allowed"] is not None and settings["resolution"] not in limits["allowed"]:
                warnings.append("Outside this model’s fixed sizes. WanGP may resize or reject it.")
            elif w*h < limits["minimum"]:
                warnings.append("Below this model’s recommended minimum.")
            if (payload.get("attachments") or {}).get("image_guide"):
                source = self._guide_size(payload, media_type)
                settings["source"] = f"{source[0]}x{source[1]}"
                if _capabilities_for(model_def, model_def.get("metadata") or {})["image_outpaint_editor"]:
                    settings["placement"] = placement(source, ratio, margins, settings["resolution"])
                    if settings["placement"][2] * settings["placement"][3] < w*h / 2:
                        warnings.append("More than half the canvas is new. Large extensions may drift.")
            settings["warnings"] = warnings
        if media_type == "video":
            settings.update(self._resolve_video_timing(payload, model_def, mode, warnings))
            if warnings:
                settings["warnings"] = warnings

        return settings

    @staticmethod
    def _submitted_prompt(payload, defaults, sizing, caps, media_type):
        prompt = (payload.get("prompt") or "").strip()
        task = payload.get("task_name")
        if task == "Remove Background":
            return defaults.get("prompt") or "Remove the background."
        if task == "Layer Decomposition" and not prompt:
            return defaults.get("prompt") or "Decompose this image into 4 layers."
        if task == "Style Transfer":
            instruction = "Apply the style of image 2 to image 1. Preserve the composition and subjects of image 1."
            if not prompt.startswith(instruction):
                return (instruction + " " + prompt).strip()
        if "route" in sizing:
            preset = payload.get("upscale_detail", "balanced")
            detail = {"faithful": "Restore only existing edges and textures. Avoid invented detail.",
                      "balanced": "Refine existing textures and fine edges naturally.",
                      "creative": "Add plausible fine textures and intricate surface detail."}
            preserve = {"composition": "framing and composition", "style": "art style, colors and lighting",
                        "identity": "facial identity and expression"}
            keep = [preserve[k] for k in payload.get("upscale_preserve", list(preserve)) if k in preserve]
            subject = "this local crop without adding whole objects" if "tile" in sizing else "this image"
            instructions = [f"Recreate {subject} at higher resolution.", detail[preset]]
            if keep:
                instructions.append("Preserve " + ", ".join(keep) + ".")
            return " ".join(instructions + [prompt]).strip()
        if sizing.get("mode"):
            if media_type == "video":
                return prompt or "generate a video"
            if caps.get("image_outpaint_editor"):
                return (
                    "Extend this scene into the blurred borders. Replace the blur with a natural continuation "
                    "of the scene, matching perspective, lighting and texture. Keep the sharp original region "
                    "in its exact position. Do not add a frame or duplicate the subject. " + prompt).strip()
            return prompt or "generate an image"
        return prompt

    def preview_prompt(self, payload):
        if payload["model_type"] in _soundtrack_methods():
            return {"prompt": payload.get("prompt", ""), "task": SOUNDTRACK_TASK}
        session = self._session()
        model = payload["model_type"]
        definition = session.get_model_def(model)
        if not definition:
            raise ValueError("Unknown model.")
        meta = definition.get("metadata") or {}
        media = _classify_media_type(definition, meta)
        if payload.get("task_name") == "Remove Background":
            sizing = {}
        else:
            try:
                sizing = self._resolve_output(payload, definition, media)
            except ValueError:
                sizing = {}
        prompt = self._submitted_prompt(payload, session.get_default_settings(model), sizing,
                                        _capabilities_for(definition, meta), media)
        original = (payload.get("prompt") or "").strip()
        return {"prompt": prompt, "task": prompt.removesuffix(original).strip() if original else prompt}

    def _prepare_settings(self, session, payload, *, write_temp_media: bool = True, temp_artifacts: list[Path] | None = None):
        model_type = str(payload.get("model_type") or "").strip()
        if not model_type:
            raise ValueError("model_type is required.")
        model_def = session.get_model_def(model_type)
        if model_def is None:
            raise ValueError(f"Unknown model_type: {model_type}")
        if _transcription_only(model_def):
            raise ValueError("Transcription models cannot generate speech.")
        defaults = session.get_default_settings(model_type)
        meta = model_def.get("metadata") or {}
        media_type = _classify_media_type(model_def, meta)
        caps = _capabilities_for(model_def, meta)

        settings: dict[str, Any] = {"model_type": model_type}
        if media_type == "image":
            for key, value in (payload.get("image_controls") or {}).items():
                if key in IMAGE_CONTROLS and key in defaults:
                    settings[key] = value
        preset_id = str(payload.get("preset_id") or "").strip()
        if preset_id:
            preset_content = _profile(session, model_type, preset_id)
            if payload.get("preset_revision") and payload["preset_revision"] != _revision(preset_content):
                raise ValueError("This preset changed. Refresh the preset browser before generating.")
            usable_preset, _ = split_settings(preset_content)
            for key in ("image_prompt_type", "video_prompt_type", "audio_prompt_type"):
                if media_type not in ("audio", "speech") or key != "audio_prompt_type":
                    usable_preset.pop(key, None)
            if any(usable_preset.get(key) for key in PRESET_MEDIA_KEYS):
                usable_preset.pop("audio_prompt_type", None)
            for key in PRESET_MEDIA_KEYS:
                usable_preset.pop(key, None)
            settings.update(copy.deepcopy(usable_preset))
            settings["model_type"] = model_type
            if media_type == "image":
                settings["image_mode"] = 1
            elif media_type in ("video", "3d"):
                settings.update(image_prompt_type="", video_prompt_type="", audio_prompt_type="")

        prompt = str(payload.get("prompt") or "").strip()
        if caps["negative"] and payload.get("negative_prompt") is not None:
            settings["negative_prompt"] = str(payload.get("negative_prompt") or "").strip()

        sizing = self._resolve_output(payload, model_def, media_type)
        settings["prompt"] = self._submitted_prompt(payload, defaults, sizing, caps, media_type)
        for key in ("resolution", "video_length"):
            if key in sizing:
                settings[key] = sizing[key]

        advanced = dict(payload.get("advanced_overrides") or {})
        quality = str(payload.get("quality") or "balanced").lower()
        is_audio = media_type in ("audio", "speech")
        if (not caps["fixed_steps"] and "num_inference_steps" in defaults and "num_inference_steps" not in advanced
                and not preset_id and (not is_audio or _audio_steps(model_def, defaults))):
            base_steps = int(defaults.get("num_inference_steps") or 20)
            if quality == "fast":
                settings["num_inference_steps"] = max(4, round(base_steps * 0.6))
            elif quality == "high":
                settings["num_inference_steps"] = min(80, round(base_steps * 1.4))

        # Apply attachments non-destructively according to model capabilities
        attachments = dict(payload.get("attachments") or {})
        if "edit_route" in sizing:
            edit_task = payload["task_name"]
            route = sizing["edit_route"]
            refs = attachments["image_refs"]
            if len(refs) < 2 and edit_task in ("Character Swap", "Style Transfer"):
                raise ValueError("Add a character sheet." if edit_task == "Character Swap" else "Add a style reference.")
            settings.update(image_mode=1, image_prompt_type="", video_prompt_type=route)
            attachments = {"image_guide": refs[0]} if "V" in route else {"image_refs": refs}
            payload = dict(payload, reference_mode=route, image_edit_mode=route)
            advanced.pop("denoising_strength", None)
            if "G" not in route:
                payload["denoising_strength"] = None
            if edit_task == "AI Edit" and not prompt:
                raise ValueError("Describe the change to make.")
            if edit_task == "Character Swap":
                settings.update(num_inference_steps=6, guidance_scale=1, sample_solver="viggle_v02")
                for key in ("sample_solver", "num_inference_steps", "guidance_scale"):
                    advanced.pop(key, None)
                if not prompt:
                    raise ValueError("Describe who to replace or build a swap prompt.")
            elif edit_task == "Remove Background":
                settings.update(num_inference_steps=4,
                                guidance_scale=1)
                settings["custom_settings"] = {**(settings.get("custom_settings") or {}), "rgba": "Enabled"}
                for key in ("rgba", "num_inference_steps", "guidance_scale"):
                    advanced.pop(key, None)
        if "route" in sizing:
            route = sizing["route"]
            source = attachments["image_guide"]
            attachments = {"image_refs": [source]} if route == "I" else {"image_guide": source}
            payload = dict(payload, reference_mode=route, image_edit_mode=route,
                           denoising_strength=payload.get("denoising_strength") if "G" in route else None)
            settings.update(image_mode=1, image_prompt_type="", video_prompt_type=route,
                            spatial_upsampling="", temporal_upsampling="")
            advanced.pop("denoising_strength", None)
            preset = payload.get("upscale_detail", "balanced")
            if "G" in route:
                if "denoising_strength" not in defaults:
                    raise ValueError("Model lacks denoising strength. Choose another editor.")
                if payload["denoising_strength"] is None:
                    payload["denoising_strength"] = {"faithful": 0.2, "balanced": 0.3, "creative": 0.55}[preset]
        if media_type == "image" and not any(attachments.values()):
            if not caps["text"]:
                raise ValueError("Choose an image editing task and add the required input, or select a text-to-image model.")
            # The task owns input selection even when a saved preset was made during editing.
            settings.update(image_mode=1, image_prompt_type="", video_prompt_type="", audio_prompt_type="")
        def attachment_path(slot, value):
            path = self.resolve_safe_file(value)
            if _kind_from_suffix(path) != slot.split("_", 1)[0]:
                raise ValueError(f"Wrong file type for {slot}.")
            return str(path)

        unsupported_attachments: list[str] = []
        task_name = str(payload.get("task_name") or "").strip()
        mode = sizing.get("mode")
        ratio, margins = sizing.get("ratio"), sizing.get("margins")
        is_image_outpaint = media_type == "image" and bool(mode)
        is_video_outpaint = media_type == "video" and bool(mode)
        custom_defaults = defaults.get("custom_settings") if isinstance(defaults.get("custom_settings"), dict) else {}

        if attachments.get("image_mask") or task_name == "Inpaint":
            if not caps["inpaint"] or not all(attachments.get(k) for k in ("image_guide", "image_mask")):
                raise ValueError("Inpainting requires a supported model, source image and mask.")
            settings["image_mode"] = 2
            settings["video_prompt_type"] = model_def.get("inpaint_video_prompt_type", "VAG")
            settings["image_guide"] = attachment_path("image_guide", attachments["image_guide"])
            mask_path = attachment_path("image_mask", attachments["image_mask"])
            if write_temp_media:
                settings["image_mask"] = self._normalize_mask_image(mask_path, temp_artifacts=temp_artifacts)
            else:
                with _load_image(mask_path):
                    pass
                settings["image_mask"] = mask_path
        elif is_image_outpaint:
            if not caps["image_outpaint"] or not attachments.get("image_guide"):
                raise ValueError("Image outpainting requires a supported model and a source image.")
            src_path = attachment_path("image_guide", attachments["image_guide"])
            if caps["image_outpaint_editor"]:
                if task_name != "Outpaint image":
                    raise ValueError("Choose Outpaint image to extend a canvas with a reference editor.")
                route = _editor(model_def, meta)["route"]
                settings.update(image_mode=1, image_prompt_type="", video_prompt_type=route,
                                image_refs=[src_path], spatial_upsampling="", temporal_upsampling="",
                                video_guide_outpainting="", video_guide_outpainting_ratio="")
            elif caps["image_outpaint_native"]:
                vgo = model_def.get("video_guide_outpainting") or ()
                settings["image_mode"] = 1 if 1 in vgo else 2
                settings["image_guide"] = src_path
                settings["video_prompt_type"] = _default_image_edit_mode(model_def) or "V"
                settings["video_guide_outpainting"] = margins
                settings["video_guide_outpainting_ratio"] = ratio
                if "denoising_strength" in defaults:
                    settings["denoising_strength"] = 1.0
            elif write_temp_media:
                padded_path, mask_path = self._build_padded_outpaint_inputs(
                    Path(src_path), ratio, margins, settings["resolution"], temp_artifacts=temp_artifacts,
                )
                settings["image_mode"] = 2
                settings["video_prompt_type"] = model_def.get("inpaint_video_prompt_type", "VAG")
                settings["image_guide"] = padded_path
                settings["image_mask"] = mask_path
            else:
                settings["image_mode"] = 2
                settings["video_prompt_type"] = model_def.get("inpaint_video_prompt_type", "VAG")
                settings["image_guide"] = src_path
        elif attachments.get("image_guide"):
            if media_type != "image":
                if not caps["inpaint"]:
                    raise ValueError("Inpainting requires a supported model, source image and mask.")
                raise ValueError("Inpainting requires a supported model, source image and mask.")
            if not caps["image_edit"]:
                raise ValueError("This model does not support image-to-image control.")
            settings["image_mode"] = 1
            settings["image_guide"] = attachment_path("image_guide", attachments["image_guide"])
            choices = _image_edit_choices(model_def)
            allowed_modes = {item["value"] for item in choices}
            edit_mode = str(payload.get("image_edit_mode") or "").strip()
            if edit_mode:
                if allowed_modes and edit_mode not in allowed_modes:
                    raise ValueError(f"Unsupported image edit mode: {edit_mode}")
                chosen_mode = edit_mode
            else:
                chosen_mode = _default_image_edit_mode(model_def)
                if not chosen_mode:
                    raise ValueError("This model does not expose an image edit mode.")
            settings["video_prompt_type"] = chosen_mode
            if payload.get("denoising_strength") is not None and "denoising_strength" in defaults:
                strength = float(payload["denoising_strength"])
                if not 0.05 <= strength <= 1.0:
                    raise ValueError("denoising_strength must be between 0.05 and 1.0.")
                settings["denoising_strength"] = strength
                advanced.pop("denoising_strength", None)
        if caps["remake"]:
            if not attachments.get("video_guide") or not attachments.get("image_refs"):
                raise ValueError("Video remake requires a source video and a painted reference frame.")
            settings["video_guide"] = attachment_path("video_guide", attachments["video_guide"])
            settings["video_prompt_type"] = "IVU"
            settings["audio_prompt_type"] = "A" if attachments.get("audio_guide") else "K"
        elif task_name == "Remake a video":
            raise ValueError("Video remake requires a Viggle Remake model.")
        elif is_video_outpaint:
            if not caps["video_outpaint"] or not attachments.get("video_guide"):
                raise ValueError("Video outpainting requires a supported model and a source video.")
            settings["video_guide"] = attachment_path("video_guide", attachments["video_guide"])
            settings["video_prompt_type"] = _default_outpaint_video_prompt_type(model_def)
            if "denoising_strength" in defaults:
                settings["denoising_strength"] = 1.0
            if "force_fps" in defaults:
                settings["force_fps"] = "control"
            if not attachments.get("audio_guide"):
                audio_choices = _declared_choice_values(model_def.get("audio_prompt_type_sources"))
                if any("K" in str(choice) for choice in audio_choices):
                    _, has_audio = self._probe_video_guide(attachments["video_guide"])
                    if has_audio:
                        settings["audio_prompt_type"] = "K"
            if "h3_mask_mode" in custom_defaults:
                settings.setdefault("custom_settings", {})["h3_mask_mode"] = "grouped_rows"
            settings["video_guide_outpainting_ratio"] = ratio
            settings["video_guide_outpainting"] = margins
        elif attachments.get("video_guide"):
            if not caps["video_edit"]:
                raise ValueError("This model does not support video editing.")
            settings["video_guide"] = attachment_path("video_guide", attachments["video_guide"])
            choices = _video_edit_choices(model_def)
            allowed_modes = {item["value"] for item in choices}
            edit_mode = str(payload.get("video_edit_mode") or "").strip()
            has_refs_input = bool(attachments.get("image_refs"))
            if edit_mode:
                forced_mode = _forced_video_ref_mode(model_def, edit_mode)
                if forced_mode in allowed_modes and edit_mode not in allowed_modes:
                    chosen_mode = forced_mode
                elif allowed_modes and edit_mode not in allowed_modes:
                    raise ValueError(f"Unsupported video edit mode: {edit_mode}")
                else:
                    chosen_mode = edit_mode
            else:
                chosen_mode = _default_edit_video_prompt_type(model_def, has_refs=has_refs_input)
                if not chosen_mode:
                    raise ValueError("This model does not expose a video edit mode.")
            settings["video_prompt_type"] = chosen_mode
            if payload.get("denoising_strength") is not None and "denoising_strength" in defaults:
                strength = float(payload["denoising_strength"])
                if not 0.05 <= strength <= 1.0:
                    raise ValueError("denoising_strength must be between 0.05 and 1.0.")
                settings["denoising_strength"] = strength
                advanced.pop("denoising_strength", None)
        if attachments.get("video_mask"):
            if not attachments.get("video_guide"):
                raise ValueError("A video mask requires a source video.")
            if not caps["video_mask"]:
                unsupported_attachments.append("video_mask")
            else:
                mask_path = self.resolve_safe_file(attachments["video_mask"])
                mask_kind = _kind_from_suffix(mask_path)
                if mask_kind not in ("image", "video"):
                    raise ValueError("Wrong file type for video_mask.")
                if write_temp_media and mask_kind == "image":
                    settings["video_mask"] = self._normalize_mask_image(str(mask_path), temp_artifacts=temp_artifacts)
                else:
                    if mask_kind == "image":
                        with _load_image(mask_path):
                            pass
                    settings["video_mask"] = str(mask_path)
                vpt = str(settings.get("video_prompt_type") or "")
                if "A" not in vpt:
                    settings["video_prompt_type"] = vpt + "A"
        if attachments.get("image_start"):
            if caps["start_frame"]:
                settings["image_start"] = attachment_path("image_start", attachments["image_start"])
            else:
                unsupported_attachments.append("image_start")
        if attachments.get("image_end"):
            if caps["end_frame"]:
                settings["image_end"] = attachment_path("image_end", attachments["image_end"])
            else:
                unsupported_attachments.append("image_end")
        if attachments.get("video_source"):
            if caps["source_video"]:
                settings["video_source"] = attachment_path("video_source", attachments["video_source"])
                keep_frames = payload.get("keep_frames_video_source")
                if keep_frames is not None and str(keep_frames).strip() != "":
                    keep_val = int(keep_frames)
                    if keep_val < 1 or keep_val > 2000:
                        raise ValueError("Overlap frames must be between 1 and 2000.")
                    settings["keep_frames_video_source"] = str(keep_val)
            else:
                unsupported_attachments.append("video_source")
        if attachments.get("image_refs"):
            if caps["ref_images"]:
                refs = attachments["image_refs"]
                image_input = (meta.get("media_inputs") or {}).get("image") or {}
                arch = str(model_def.get("architecture") or model_type)
                editor_info = _editor(model_def, meta)
                limit = _reference_limit(
                    model_def, image_input, arch,
                    editor_info.get("kind") or "general", editor_info.get("route") or "",
                )
                if not isinstance(refs, (list, tuple)) or len(refs) > limit or not all(isinstance(p, str) for p in refs):
                    noun = "file" if limit == 1 else "files"
                    raise ValueError(f"Reference images must be a list of at most {limit} {noun}.")
                settings["image_refs"] = [attachment_path("image_refs", p) for p in refs if p]
                ref_mode = payload.get("reference_mode")
                if task_name == "Edit with references" and not ref_mode:
                    ref_mode = "KI" if payload.get("image_framing") in ("source", "model") else ""
                if media_type == "image" and ref_mode in _declared_choice_values(model_def.get("image_ref_choices")):
                    settings["video_prompt_type"] = ref_mode
            else:
                unsupported_attachments.append("image_refs")
        if attachments.get("video_guide") and not caps["remake"] and not is_video_outpaint:
            video_choices = {item["value"] for item in _video_edit_choices(model_def)}
            has_refs = bool(settings.get("image_refs"))
            vpt = str(settings.get("video_prompt_type") or "")
            mask_suffix = "A" if vpt.endswith("A") else ""
            core_vpt = vpt[:-1] if mask_suffix else vpt
            if "UV" in video_choices and "UVI" in video_choices and core_vpt in ("UV", "UVI", ""):
                settings["video_prompt_type"] = ("UVI" if has_refs else "UV") + mask_suffix
            elif has_refs and (model_def.get("one_image_ref_needed") or model_def.get("at_least_one_image_ref_needed")):
                if "I" in _declared_choice_values(model_def.get("image_ref_choices")) and "I" not in core_vpt and core_vpt:
                    settings["video_prompt_type"] = core_vpt + "I" + mask_suffix
        if not is_audio and attachments.get("audio_guide"):
            if caps["audio_drive"]:
                settings["audio_guide"] = attachment_path("audio_guide", attachments["audio_guide"])
            else:
                unsupported_attachments.append("audio_guide")

        if unsupported_attachments:
            raise ValueError("Unsupported inputs: " + ", ".join(unsupported_attachments))
        if caps["single_reference"] and len(settings.get("image_refs") or []) > 1:
            raise ValueError("This model accepts one reference image.")
        if model_def.get("one_image_ref_needed") and not settings.get("image_refs") and not settings.get("image_mask"):
            raise ValueError("This model requires a reference image.")

        # LoRAs
        loras = payload.get("loras") or []
        if not isinstance(loras, (list, tuple)) or len(loras) > MAX_LORAS:
            raise ValueError(f"Choose at most {MAX_LORAS} LoRAs.")
        edits = payload.get("preset_lora_edits") or []
        if not isinstance(edits, list):
            raise ValueError("Invalid preset LoRA edits.")
        if caps["loras"] and (loras or edits):
            installed = set(session.list_loras(model_type).get("loras") or [])
            files = [item.get("file") if isinstance(item, dict) else item for item in loras]
            if any(file not in installed for file in files):
                raise ValueError("Choose LoRAs installed for this model.")
            inherited = _profile_weights(settings)
            removed = set()
            seen = set()
            for edit in edits:
                i = edit.get("index") if isinstance(edit, dict) else None
                if (type(i) is not int or not 0 <= i < len(inherited) or i in seen
                        or edit.get("file") != _lora_name(inherited[i][0])):
                    raise ValueError("Preset LoRAs changed. Reset the preset and try again.")
                seen.add(i)
                if edit.get("removed") is True:
                    removed.add(i)
                    continue
                value = edit.get("strength")
                if type(value) not in (float, int) or not -5 <= value <= 5:
                    raise ValueError("Preset LoRA strength must be between -5 and 5.")
                file, weight = inherited[i]
                if any(mark in weight for mark in ",;:"):
                    # A scheduled strength is a gain across all phases and branches.
                    weight = "".join(token if token in (",", ";", ":") else str(float(token) * value)
                                     for token in re.split(r"([,;:])", weight))
                else:
                    weight = str(value)
                inherited[i] = file, weight
            kept = [pair for i, pair in enumerate(inherited) if i not in removed]
            used = {_lora_name(file) for file, _ in kept}
            additions = []
            for file, item in zip(files, loras):
                if _lora_name(file) in used:
                    continue
                used.add(_lora_name(file))
                raw_multiplier = item.get("multiplier", 1.0) if isinstance(item, dict) else 1.0
                try:
                    multiplier = float(raw_multiplier)
                except (TypeError, ValueError) as error:
                    raise ValueError("LoRA multiplier must be a number.") from error
                if not math.isfinite(multiplier) or not -5.0 <= multiplier <= 5.0:
                    raise ValueError("LoRA multiplier must be between -5 and 5.")
                additions.append((file, str(multiplier)))
            if additions or edits:
                settings["activated_loras"] = [file for file, _ in kept + additions]
                settings["loras_multipliers"] = _combined_lora_weights(
                    settings.get("loras_multipliers"), inherited, additions, removed)

        # Tier 3 overrides (split custom_settings keys vs top-level scalar keys)
        fields = {field["key"]: field for field in self._model_fields(model_def, defaults)}
        custom_overrides = dict(settings.get("custom_settings") or {})
        for key, value in advanced.items():
            field = fields.get(key)
            if field is None or field.get("readonly"):
                raise ValueError(f"Unsupported setting: {key}")
            value = _validate_override_value(key, field, value)
            if field["custom"]:
                custom_overrides[key] = value
            else:
                settings[key] = value
        if is_video_outpaint and "h3_mask_mode" in custom_defaults:
            custom_overrides["h3_mask_mode"] = "grouped_rows"
        if custom_overrides:
            settings["custom_settings"] = {**custom_defaults, **custom_overrides}

        if not is_audio:
            apply_media_flag_defaults(settings, model_def)
        else:
            if task_name == "Sound effects" and caps["music"]:
                raise ValueError("Use Music or Audio variation for this model.")
            if task_name in ("Music", "Audio variation", "Sound effects") and media_type != "audio":
                raise ValueError("Choose an audio model.")
            if task_name in ("Text to speech", "Voice reference") and media_type != "speech":
                raise ValueError("Choose a speech model.")
            controls = _audio_controls(model_def)
            flag = controls["option"].get("flag")
            raw = payload.get("audio_prompt_type")
            implied = settings.get("audio_prompt_type", defaults.get("audio_prompt_type", controls["default"])) or ""
            if raw is None:
                raw = str(implied)
                if task_name == "Text to speech" and not attachments.get("audio_guide"):
                    plain = next((c for c in controls["sources"] if not c["slots"]), None)
                    if plain:
                        raw = plain["code"] + (flag if flag and flag in raw else "")
                if attachments.get("audio_guide") and "A" not in raw:
                    raw = next((c["code"] for c in controls["sources"] if "A" in c["code"]), raw)
                    if flag and flag in implied:
                        raw += flag
                elif not raw:
                    raw = controls["sources"][0]["code"]
            code = raw.replace(flag, "", 1) if flag else raw
            source = next((c for c in controls["sources"] if c["code"] == code), None)
            if not source:
                raise ValueError("Unsupported audio source mode.")
            if task_name in ("Audio variation", "Voice reference") and not source["slots"]:
                raise ValueError("Choose a source recording.")
            settings["audio_prompt_type"] = raw
            for slot, label in source["slots"].items():
                if not attachments.get(slot):
                    raise ValueError(f"Add {label}.")
                settings[slot] = attachment_path(slot, attachments[slot])
                if model_def.get("architecture") == "minimax_h3_tts_ref2va_pruned":
                    duration = self._probe_media_meta(Path(settings[slot])).get("duration_s")
                    if duration is None or duration < 2:
                        raise ValueError(f"{label} must be at least 2 seconds long.")
            modes = controls["modes"]
            mode = payload.get("model_mode")
            if mode is None:
                mode = settings.get("model_mode", defaults.get("model_mode"))
                if mode is None:
                    mode = modes.get("default")
            if modes or payload.get("model_mode") is not None:
                allowed = [c[1] if isinstance(c, (list, tuple)) else c for c in modes.get("choices", [])]
                if str(mode) not in map(str, allowed):
                    raise ValueError("Unsupported speaker or model mode.")
                settings["model_mode"] = next(c for c in allowed if str(c) == str(mode))
            if code == "AI":
                custom = settings.get("custom_settings") or custom_defaults
                end = custom.get("inpaint_end_seconds")
                if end is None or float(end) <= float(custom.get("inpaint_start_seconds", 0)):
                    raise ValueError("Inpaint end must be after the start.")
            alt_flag = controls["alt"].get("audio_prompt_type")
            if alt_flag and alt_flag not in code:
                settings["alt_prompt"] = ""
            elif controls["alt"] or caps["music"]:
                alt = payload.get("alt_prompt")
                if alt is None:
                    alt = settings.get("alt_prompt", "" if controls["required"] else defaults.get("alt_prompt", ""))
                if controls["required"] and not (alt or "").strip():
                    raise ValueError("Enter a voice description.")
                settings["alt_prompt"] = alt or ""
            if task_name == "Music" and not caps["music_text"]:
                raise ValueError("This model cannot compose music from text.")
            if caps["music"] and not settings["prompt"]:
                raise ValueError("Enter lyrics or [Instrumental].")
            scale = payload.get("audio_scale")
            if source["strength"]:
                if scale is None:
                    scale = settings.get("audio_scale", defaults.get("audio_scale"))
                if scale is not None:
                    if not 0 <= scale <= 1:
                        raise ValueError("Audio strength must be between 0 and 1.")
                    settings["audio_scale"] = scale
            else:
                settings.pop("audio_scale", None)
            slider = model_def.get("duration_slider")
            if slider:
                duration = payload.get("audio_duration")
                if duration is None:
                    duration = settings.get("duration_seconds", defaults.get("duration_seconds", slider.get("default")))
                if duration is not None:
                    duration = float(duration)
                    low = float(slider["min"])
                    if not low <= duration <= float(slider["max"]):
                        raise ValueError("Audio duration outside the selected model range.")
                    if slider.get("increment"):
                        units = (duration - low) / float(slider["increment"])
                        if abs(units - round(units)) > 1e-6:
                            raise ValueError("Invalid duration increment.")
                    settings["duration_seconds"] = duration
                    if code == "AC":
                        length = self._probe_media_meta(Path(settings["audio_guide"])).get("duration_s")
                        if length and duration <= length:
                            raise ValueError("Total duration must exceed the source length.")
        settings["seed"] = int(payload.get("seed") if payload.get("seed") is not None else -1)
        if payload.get("task_name") in {
            "AI Edit", "Character Swap", "Style Transfer", "Edit with references", "Image to image",
            "Animate an image", "Reference to video", "Edit a video", "Outpaint a video",
            "Remake a video", "Audio-driven video",
        } or payload.get("prompt_parts") or payload.get("prompt_raw"):
            refs = settings.get("image_refs") or []
            if "V" in sizing.get("edit_route", "") and settings.get("image_guide"):
                refs = [settings["image_guide"]]
            self._validate_mentions(payload, len(refs))
        return settings, model_def, media_type

    @staticmethod
    def _validate_mentions(payload, count):
        raw = payload.get("prompt_raw") or ""
        submitted = payload.get("prompt") or ""
        parts = payload.get("prompt_parts")
        token = re.compile(r"(?<![\w@])@Image([1-9]\d*)(?!\w)", re.ASCII)
        if token.search(submitted) or re.search(r"(?<![\w@])@MissingImage\d+\b", raw + " " + submitted, re.ASCII):
            raise ValueError("Repair unresolved image mentions before generating.")
        if parts is not None:
            fields = [parts.get(k, "") for k in ("instructions", "authored", "preset")]
            if not all(isinstance(x, str) for x in fields) or raw != " ".join(dict.fromkeys(x.strip() for x in fields if x.strip())):
                raise ValueError("Prompt parts do not match the composed prompt.")
        if raw and token.sub(r"image \1", raw).strip() != submitted.strip():
            raise ValueError("Submitted prompt does not match image mentions.")
        meta = payload.get("image_ref_meta") or []
        expected = {}
        for n in token.findall(raw):
            if int(n) > count:
                raise ValueError(f"@Image{n} is not attached.")
            if parts is not None:
                uid = meta[int(n)-1].get("uid") if len(meta) >= int(n) else None
                if not uid or len(meta) != count or sum(item.get("uid") == uid for item in meta) != 1:
                    raise ValueError("Missing or duplicate reference identity.")
                expected[n] = uid
        if parts is not None and parts.get("bindings") != expected:
            raise ValueError("Image bindings do not match attached references.")

    def enhance(self, payload: dict[str, Any]) -> dict[str, str]:
        from shared.gradio.progress import WangpProgress
        from shared.prompt_enhancer import chaining
        from shared.utils import prompt_parser

        prompt = str(payload.get("prompt") or "").strip()
        if not prompt:
            raise ValueError("Enter a prompt to enhance.")
        if not self._enhance_lock.acquire(blocking=False):
            raise ValueError("Studio is already enhancing a prompt.")
        try:
            session = self._session()
            host = self.plugin or session._ensure_runtime().module
            if not host.server_config.get("enhancer_enabled"):
                raise ValueError("Enable Prompt Enhancer in Wan2GP Configuration first.")
            settings, _, _ = self._prepare_settings(session, payload, write_temp_media=False)
            model_type = settings["model_type"]
            model_def = host.get_model_def(model_type)
            inputs = session.merge_settings_with_defaults(settings)
            # The manual enhancer expects Gradio gallery pairs and the current form's media.
            for key in ("image_start", "image_end", "image_refs"):
                paths = settings.get(key)
                if isinstance(paths, str):
                    paths = [paths]
                inputs[key] = [(path, None) for path in paths] if paths else None
            for key in ("image_guide", "video_source", "video_guide", "audio_guide"):
                inputs[key] = settings.get(key)
            if inputs["image_guide"]:
                inputs["image_guide"] = _load_image(inputs["image_guide"]).convert("RGB")
            choices, default, _ = host.get_prompt_enhancer_choices(
                model_def, model_def.get("audio_only", False), inputs["image_mode"],
                include_disabled=False, video_prompt_type=inputs["video_prompt_type"], inputs=inputs,
            )
            modes = [mode for _, mode in choices if mode and "A" not in mode
                     and any(step.output_field == "prompt" for step in chaining.parse_mode(mode))]
            if not modes:
                raise ValueError("This model has no enhancer for the main prompt.")
            visual = any(inputs[key] for key in ("image_start", "image_end", "image_refs", "image_guide", "video_guide", "video_source"))
            preferred = [mode for mode in modes if ("I" in mode) == visual] or modes
            mode = chaining.normalize_choice(inputs.get("prompt_enhancer") or "", preferred, default, require_choice=True)
            # Share WanGP's GPU coordination while keeping Studio's form isolated.
            # Deep-copy: nested dicts must not be shared with the live WanGP form.
            state = dict(copy.deepcopy(session._state), active_form="add", model_type=model_type, all_settings={model_type: inputs})
            if payload.get("song_draft"):
                if payload.get("task_name") != "Music" or not _music_model(model_def, model_def):
                    raise ValueError("Choose a Music model to draft a song.")
                # Music handlers normally instruct Enhance to return lyrics only.
                # Keep the shared model definition intact for ordinary Enhance.
                song = dict(model_def, text_prompt_enhancer_max_tokens=1024,
                            text_prompt_enhancer_instructions=(
                                "Write an original song matching the idea and any style hints. "
                                "First line: Style: followed by genre, mood, BPM, instruments and vocal sound in English. "
                                "Then write [Verse] and [Chorus] on separate lines each followed by short singable "
                                "lines in the requested language or the language of the idea. For instrumental "
                                "requests write only [Instrumental] after the style line. No commentary or markdown."))
                brief = f"Idea: {prompt}\nStyle hints: {inputs.get('alt_prompt') or ''}"
                outputs = host.exec_prompt_enhancer_engine(
                    state, model_type, song, "T", [brief], [None], None, False, True,
                    inputs.get("seed", -1), WangpProgress(), -1,
                    enhancer_kwargs={"duration_seconds": inputs.get("duration_seconds")})
                raw = outputs[0][0] if outputs and outputs[0] else ""
                first, _, lyrics = (raw or "").strip().partition("\n")
                style = re.sub(r"^style\s*:\s*", "", first, flags=re.I).strip()
                lyrics = lyrics.strip()
                if not style or style == first or not (lyrics.lower() == "[instrumental]" or all(
                        re.search(rf"(?im)^\[{tag}(?: \d+)?\]\s*[^\s\[]", lyrics) for tag in ("Verse", "Chorus"))):
                    raise ValueError("Enhance returned an incomplete song. Try a simpler idea or retry.")
                return {"prompt": lyrics, "alt_prompt": style}
            result, _, _ = host.enhance_prompt(
                state, prompt, inputs.get("alt_prompt", ""), mode,
                inputs["multi_images_gen_type"], inputs["multi_prompts_gen_type"], inputs.get("overrides", ""),
                inputs["video_prompt_type"], inputs["image_prompt_type"], inputs["audio_prompt_type"],
                progress=WangpProgress(),
            )
        finally:
            self._enhance_lock.release()
        if not isinstance(result, str) or not result.strip() or result == prompt:
            raise ValueError("Wan2GP returned no new prompt. Check the enhancer settings and input media.")
        lines = [line for line in result.splitlines() if not line.startswith(prompt_parser.PROMPT_UNIT_PREFIX)]
        return {"prompt": "\n".join(lines).strip()}

    @staticmethod
    def single_task_settings(session, settings):
        """Resolve one independent composer or pipeline task without mutating the draft."""
        merged = session.merge_settings_with_defaults(copy.deepcopy(settings))
        merged.update(batch_size=1, repeat_generation=1)
        return merged

    def prepare_soundtrack(self, payload):
        model_def = _soundtrack_model(payload["model_type"])
        source, revision, meta = self._soundtrack_source(payload)
        if model_def["availability"]["status"] != "available" and not payload.get("soundtrack_download"):
            raise ValueError(f"Confirm the {model_def['name']} download before generating.")
        mode = payload.get("soundtrack_mode", "auto")
        if mode == "auto":
            mode = "mix" if meta.get("has_audio") else "replace"
        if mode not in ("replace", "mix") or (mode == "mix" and not meta.get("has_audio")):
            raise ValueError("Mix requires an original audio track.")
        if not 0 <= payload.get("soundtrack_volume", 35) <= 100:
            raise ValueError("Set generated volume between 0 and 100 percent.")
        if payload.get("negative_prompt") and not model_def["capabilities"]["negative"]:
            raise ValueError("This processor does not support a negative prompt.")
        if payload.get("preset_id") or payload.get("loras") or payload.get("advanced_overrides"):
            raise ValueError("Use the soundtrack processor settings only.")
        seed_val = payload.get("seed")
        settings = dict(model_type=payload["model_type"], prompt=payload.get("prompt", "").strip(),
                        soundtrack_mode=mode, soundtrack_volume=payload.get("soundtrack_volume", 35),
                        negative_prompt=payload.get("negative_prompt") or "",
                        seed=int(seed_val if seed_val is not None else -1))
        return model_def, source, revision, meta, settings

    def generate(self, payload: dict[str, Any]) -> dict[str, Any]:
        session = self._session()
        soundtrack_methods = _soundtrack_methods()
        soundtrack = payload.get("task_name") == SOUNDTRACK_TASK or payload.get("model_type") in soundtrack_methods
        temp_artifacts: list[Path] = []
        try:
            if soundtrack:
                model_def, source, revision, meta, settings = self.prepare_soundtrack(payload)
                mode = settings["soundtrack_mode"]
                media_type = "video"
            else:
                settings, model_def, media_type = self._prepare_settings(
                    session, payload, write_temp_media=True, temp_artifacts=temp_artifacts,
                )
            model_type = settings["model_type"]
            prompt = settings.get("prompt", "")

            upscale = payload.get("task_name") == "AI Upscale"
            editor_outpaint = None
            canvas = {}
            if payload.get("task_name") == "Outpaint image":
                canvas = self._resolve_output(payload, model_def, media_type)
                editor_outpaint = canvas.get("placement")
                quantum = model_def.get("outpainting_quantize_margins", 0)
                if quantum is True:
                    quantum = model_def.get("vae_block_size", 16)
                geometry = dict(source=canvas["source"], resolution=settings["resolution"],
                                ratio=canvas["ratio"], margins=canvas["margins"],
                                native=bool(settings.get("video_guide_outpainting")),
                                quantum=int(quantum or 0))
            tile = None
            if upscale and payload.get("upscale_tiled"):
                width, height = map(int, settings["resolution"].split("x"))
                tile = self._tile_size(width, height, model_def)
        except Exception:
            for artifact in temp_artifacts:
                artifact.unlink(missing_ok=True)
            raise

        base_seed = settings["seed"]
        batch_size = max(1, min(int(payload.get("batch_size") or 1), 4))
        created_jobs: list[dict[str, Any]] = []
        cleanup_lock = threading.Lock()
        remaining = [0]

        def release_temp_artifacts():
            with cleanup_lock:
                remaining[0] -= 1
                if remaining[0] > 0:
                    return
                paths = list(temp_artifacts)
                temp_artifacts.clear()
            for artifact in paths:
                try:
                    artifact.unlink(missing_ok=True)
                except OSError:
                    pass

        for idx in range(batch_size):
            item_settings = copy.deepcopy(settings)
            if base_seed < 0:
                item_settings["seed"] = base_seed
            elif base_seed <= 0xFFFFFFFF and base_seed + idx > 0xFFFFFFFF:
                item_settings["seed"] = (base_seed + idx) & 0xFFFFFFFF
            elif base_seed + idx > 2**63 - 1:
                item_settings["seed"] = (base_seed + idx) % (2**31)
            else:
                item_settings["seed"] = base_seed + idx
            if soundtrack and item_settings["seed"] < 0:
                item_settings["seed"] = uuid.uuid4().int % 1_000_000_000
            merged = {} if soundtrack else self.single_task_settings(session, item_settings)
            job_id = uuid.uuid4().hex
            record = {
                "id": job_id,
                "model_type": model_type,
                "model_name": model_def.get("name") or model_type,
                "media_type": media_type,
                "prompt": prompt[:160],
                "seed": item_settings["seed"],
                "task_name": payload.get("task_name") or media_type,
                "status": "queued",
                "phase": "queued",
                "status_text": "Queued",
                "progress": 0,
                "outputs": [],
                "error": None,
                "created_at": time.time(),
            }
            if payload.get("task_name") in EDIT_TASKS:
                record["edit_source"] = payload["attachments"]["image_refs"][0]
            elif media_type == "image" and payload.get("task_name") in ("Edit with references", "Image to image", "Inpaint", "Outpaint image"):
                inputs = payload.get("attachments") or {}
                record["edit_source"] = inputs.get("image_guide") or (inputs.get("image_refs") or [None])[0]
            elif media_type == "video" and payload.get("task_name") in ("Edit a video", "Outpaint a video", "Remake a video", "Extend a video"):
                inputs = payload.get("attachments") or {}
                record["edit_source"] = inputs.get("video_guide") or inputs.get("video_source")
            if soundtrack:
                record.update(soundtrack_mode=mode, soundtrack_volume=settings["soundtrack_volume"])
                record["edit_source"] = payload["attachments"]["video_source"]
            if editor_outpaint:
                record["edit_source"] = payload["attachments"]["image_guide"]
            if upscale:
                record.update(upscale_source=payload["attachments"]["image_guide"], upscale_target=settings["resolution"])
            if isinstance(payload.get("_enhance"), dict):
                record["edit_source"] = payload["_enhance"].get("source")
                record["task_name"] = "Enhance quality"
            with self._lock:
                self._ensure_storage_initialized_locked()
                self._jobs[job_id] = record
                self._prune_jobs_locked()
                self._save_jobs_locked()

            try:
                callbacks = self._job_callbacks(job_id, media_type)
                if soundtrack:
                    handle = SoundtrackJob(session, self.outputs_dir(), job_id, source, revision, meta,
                                           soundtrack_methods[model_type], item_settings, callbacks, self._ffmpeg_bin())
                elif editor_outpaint:
                    with _load_image(settings["image_refs"][0]) as source:
                        handle = EditorOutpaintJob(session, merged, self.outputs_dir(), callbacks,
                                                   source, editor_outpaint)
                elif tile:
                    handle = TileJob(session, merged, self.outputs_dir(), callbacks, tile)
                else:
                    handle = session.submit_task(merged, callbacks=callbacks)
            except Exception as error:
                with self._lock:
                    self._previews.pop(job_id, None)
                    self._cancel_requested.discard(job_id)
                    record.update(status="error", status_text=str(error), error=str(error), finished_at=time.time())
                    self._save_jobs_locked()
                self.publish({"type": "job", "job": copy.deepcopy(record)})
                if created_jobs:
                    # Earlier batch items really are queued: report them
                    # instead of raising, or a retry would duplicate work.
                    return {"jobs": created_jobs, "partial": True,
                            "error": f"{len(created_jobs)} of {batch_size} queued before error: {error}"}
                for artifact in temp_artifacts:
                    artifact.unlink(missing_ok=True)
                temp_artifacts.clear()
                raise ValueError(f"Queue error: {error}") from error
            with self._lock:
                self._job_handles[job_id] = handle
                cancel_now = job_id in self._cancel_requested
                if cancel_now and record["status"] in ("queued", "running"):
                    record.update(status="cancelling", status_text="Cancelling…")
            if cancel_now:
                # Cancel arrived before the handle existed; honour it now.
                handle.cancel()

            try:
                sources = {key: value for key, value in payload.get("attachments", {}).items()
                           if key in ("image_refs", "image_guide", "image_mask", "image_start", "image_end",
                                      "video_source", "video_guide", "video_mask", "audio_guide", "audio_guide2", "audio_guide3", "custom_guide") and value}
                if payload.get("task_name"):
                    sources["task"] = payload["task_name"]
                if media_type in ("audio", "speech"):
                    sources = {key: value for key, value in sources.items() if settings.get(key)}
                    sources["audio_task"] = payload.get("task_name")
                    if settings.get("duration_seconds") is not None:
                        sources["audio_duration"] = settings["duration_seconds"]
                    # Native export strips undeclared sampling sliders and DramaBox guidance.
                    sources["audio_fields"] = {k: settings[k] for k in (
                        "top_k", "top_p", "guidance_scale", "audio_guidance_scale", "alt_scale"
                    ) if k in settings}
                if payload.get("task_name") in EDIT_TASKS:
                    sources = {"edit_task": payload["task_name"], "image_refs": payload["attachments"]["image_refs"],
                               "edit_size": payload.get("edit_size", "source")}
                if upscale:
                    sources = {
                        "task": "AI Upscale", "image_guide": payload["attachments"]["image_guide"],
                        "upscale_scale": payload.get("upscale_scale", 2),
                        "upscale_detail": payload.get("upscale_detail", "balanced"),
                        "upscale_tiled": bool(tile),
                        "upscale_preserve": payload.get("upscale_preserve", ["composition", "style", "identity"]),
                        "prompt": payload.get("prompt", ""),
                    }
                if payload.get("task_name") in ("Outpaint image", "Outpaint a video"):
                    if editor_outpaint:
                        sources = {"task": payload["task_name"],
                                   "image_guide": payload["attachments"]["image_guide"],
                                   "editor_prompt": payload.get("prompt", "")}
                    outpaint_mode = canvas.get("mode") if payload["task_name"] == "Outpaint image" else (
                        str(payload.get("video_outpaint_mode") or "").strip()
                        or ("margins" if payload.get("video_outpaint_margins") and not payload.get("video_outpaint_ratio") else "ratio")
                    )
                    sources["outpaint"] = {
                        "mode": str(outpaint_mode or "ratio"),
                        "ratio": str(payload.get("video_outpaint_ratio") or ""),
                        "margins": str(payload.get("video_outpaint_margins") or ""),
                    }
                    if payload["task_name"] == "Outpaint image":
                        sources["outpaint"]["geometry"] = geometry
                raw_meta = payload.get("image_ref_meta") or []
                if isinstance(raw_meta, list) and sources.get("image_refs"):
                    clean_meta = [
                        {k: str(v)[:160] for k, v in item.items() if k in ("role", "who", "uid", "label") and v}
                        if isinstance(item, dict) else {}
                        for item in raw_meta[:32]
                    ]
                    if any(clean_meta):
                        sources["image_ref_meta"] = clean_meta
                if isinstance(payload.get("_enhance"), dict):
                    sources = {"task": "Enhance quality", "image_refs": payload["attachments"]["image_refs"],
                               "enhance": payload["_enhance"]}
                if payload.get("prompt_parts"):
                    sources["prompt_parts"] = payload["prompt_parts"]
                    sources["effective_prompt"] = prompt
                prompt_raw = payload.get("prompt_raw")
                if isinstance(prompt_raw, str) and prompt_raw.strip() and not upscale and not editor_outpaint:
                    sources["prompt_raw"] = prompt_raw[:20_000]
                if soundtrack:
                    sources = dict(task=SOUNDTRACK_TASK, video_source=source.relative_to(self.outputs_dir()).as_posix(),
                                   video_source_revision=revision, soundtrack=item_settings)
                with cleanup_lock:
                    remaining[0] += 1
                threading.Thread(
                    target=self._watch_job,
                    args=(job_id, handle, sources, release_temp_artifacts if temp_artifacts else None),
                    name=f"StudioJob-{job_id}", daemon=True,
                ).start()
            except Exception:
                with cleanup_lock:
                    if remaining[0] > len(created_jobs):
                        remaining[0] -= 1
                handle.cancel()
                if not created_jobs:
                    for artifact in temp_artifacts:
                        artifact.unlink(missing_ok=True)
                    temp_artifacts.clear()
                raise
            created_jobs.append(copy.deepcopy(record))
            self.publish({"type": "job", "job": copy.deepcopy(record)})

        return {"jobs": created_jobs}

    def _job_callbacks(self, job_id: str, media_type: str) -> _JobCallbacks:
        def on_progress(update, jid=job_id):
            with self._lock:
                cur = self._jobs.get(jid)
                if cur is None or cur["status"] not in ("queued", "running"):
                    return
                phase = getattr(update, "phase", None) or "running"
                window = getattr(update, "window_index", None)
                same_phase = phase == cur.get("phase") and window == cur.get("window_index")
                cur.update(status="running", phase=phase, window_index=window,
                           status_text=getattr(update, "status", None) or phase)
                if getattr(update, "progress", None) is not None:
                    floor = cur.get("progress", 0) if same_phase else 0
                    cur["progress"] = max(floor, min(100, int(update.progress)))
                snap = copy.deepcopy(cur)
            self.publish({"type": "job", "job": snap})

        def on_preview(update, jid=job_id):
            # Every media type: WanGP sends a preview image (frame strip for
            # video), an MP4 clip for TinyVAE video previews, or SVG markup
            # from post-processors. Show whatever the model provides.
            try:
                image = getattr(update, "image", None)
                image_uri = None
                if callable(getattr(image, "convert", None)):
                    frame = image.convert("RGB")
                    frame.thumbnail((1024, 1024))
                    buffer = io.BytesIO()
                    frame.save(buffer, format="JPEG", quality=85)
                    image_uri = "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")
                elif callable(getattr(image, "data_uri", None)):
                    image_uri = image.data_uri()
                video = getattr(update, "video", None)
                video_uri = None
                if isinstance(video, (bytes, bytearray)) and 0 < len(video) <= 16 * 1024 * 1024:
                    video_uri = "data:video/mp4;base64," + base64.b64encode(bytes(video)).decode("ascii")
                if image_uri is None and video_uri is None:
                    return
                preview = {"image": image_uri, "video": video_uri}
                with self._lock:
                    job = self._jobs.get(jid)
                    if not job or job["status"] not in ("queued", "running"):
                        return
                    if self._previews.get(jid) == preview:
                        return
                    self._previews[jid] = preview
                self.publish({"type": "preview", "id": jid, **preview})
            except Exception:
                logging.getLogger(__name__).warning("Skipped preview for job %s", jid, exc_info=True)

        return _JobCallbacks(on_progress, on_preview)

    def _watch_job(self, job_id: str, handle: Any, sources: dict, on_finish: Callable[[], None] | None = None) -> None:
        snap = None
        try:
            try:
                result = handle.result()
                success = bool(getattr(result, "success", False))
                files = [str(p) for p in (getattr(result, "generated_files", None) or [])]
                target = self._jobs.get(job_id, {}).get("upscale_target")
                size_warning = None
                from PIL import Image
                if target and success:
                    output = next((f for f in files if _kind_from_suffix(Path(f)) == "image"), None)
                    if not output:
                        raise ValueError("Model returned no upscaled image.")
                    with Image.open(self.resolve_safe_file(output)) as img:
                        if f"{img.width}x{img.height}" != target:
                            size_warning = f"Completed at {img.width}x{img.height}. Requested {target}."
                if success and sources:
                    enhance_info = sources.get("enhance") if isinstance(sources.get("enhance"), dict) else None
                    if enhance_info and float(enhance_info.get("strength") or 100) < 100:
                        for filename in files:
                            try:
                                out_path = self.resolve_safe_file(filename)
                                if _kind_from_suffix(out_path) == "image":
                                    enhance_presets.blend_with_source(
                                        out_path,
                                        self.resolve_safe_file(str(enhance_info.get("source") or "")),
                                        float(enhance_info["strength"]) / 100.0,
                                    )
                            except Exception as error:
                                print(f"[Studio] Enhance strength blend skipped: {error}")
                    for filename in files:
                        try:
                            path = self.resolve_safe_file(filename)
                            if path.parent == self.outputs_dir() and _kind_from_suffix(path) in ("image", "video", "audio", "3d"):
                                # WanGP strips input paths from media metadata. Keep a local
                                # link to those inputs without embedding them in shared files.
                                links = sources
                                geometry = sources.get("outpaint", {}).get("geometry")
                                if geometry and _kind_from_suffix(path) == "image":
                                    try:
                                        with Image.open(path) as output:
                                            box = _outpaint_box(geometry, output.size)
                                        links = {**sources, "outpaint": {**sources["outpaint"], "box": box}}
                                    except (OSError, ValueError, TypeError, ImportError) as error:
                                        print(f"[Studio] Could not determine outpaint placement: {error}")
                                self._save_sources(path, links)
                        except OSError as error:
                            print(f"[Studio] Could not save media input links: {error}")
                errors = [str(e) for e in (getattr(result, "errors", None) or [])]
                cancelled = bool(getattr(handle, "cancel_requested", False))
                with self._lock:
                    cancelled = cancelled or job_id in self._cancel_requested
                    cur = self._jobs.get(job_id)
                    if cur is not None:
                        if success and isinstance(handle, SoundtrackJob):
                            if cancelled:
                                handle.close()
                                success = False
                            else:
                                self._soundtracks[job_id] = (handle, sources)
                                cur["soundtrack_ready"] = True
                                size_warning = "Preview ready · choose video or audio to save"
                        cur["status"] = "cancelled" if cancelled and not success else "done" if success else "error"
                        cur["progress"] = 100 if success else cur.get("progress", 0)
                        cur["status_text"] = (size_warning or "Completed") if success else ("Cancelled" if cancelled else (errors[0] if errors else "Failed"))
                        if success and cur.get("task_name") == "Dub video" and cur.get("warnings"):
                            cur["status_text"] = "Completed · " + " ".join(cur["warnings"]) + " Shorten the text or extend the cue."
                        cur["outputs"] = files
                        cur["error"] = None if success else ("; ".join(errors) or cur["status_text"])
                        snap = copy.deepcopy(cur)
            except Exception as error:
                with self._lock:
                    cur = self._jobs.get(job_id)
                    if cur is not None:
                        cur["status"] = "error"
                        cur["status_text"] = str(error)
                        cur["error"] = str(error)
                        snap = copy.deepcopy(cur)
                    else:
                        snap = None
            with self._lock:
                self._job_handles.pop(job_id, None)
                self._previews.pop(job_id, None)
                self._cancel_requested.discard(job_id)
                cur = self._jobs.get(job_id)
                if cur is not None and cur.get("status") in TERMINAL_JOB_STATES:
                    cur["finished_at"] = cur.get("finished_at") or time.time()
                    if snap is not None:
                        snap["finished_at"] = cur["finished_at"]
                self._prune_jobs_locked()
                self._save_jobs_locked()
            if snap is not None:
                self.publish({"type": "job", "job": snap})
                if snap["status"] == "done" and not snap.get("soundtrack_ready"):
                    output = next((Path(path).name for path in snap["outputs"]
                                   if _kind_from_suffix(Path(path)) is not None), None)
                    self.publish({"type": "gallery", "image": output})
        finally:
            if on_finish is not None:
                on_finish()

    def soundtrack_preview(self, job_id, kind):
        with self._lock:
            handle, _ = self._soundtracks[job_id]
            return {"video": handle.video, "audio": handle.audio}[kind]

    def finish_soundtrack(self, job_id, action):
        if action not in ("video", "audio", "discard"):
            raise ValueError("Choose video, audio or discard.")
        with self._lock:
            handle, sources = self._soundtracks[job_id]
            output = None if action == "discard" else handle.publish(action, sources, self._save_sources)
            del self._soundtracks[job_id]
            record = self._jobs[job_id]
            record.update(soundtrack_ready=False, status_text="Saved" if output else "Discarded",
                          media_type=action if output else "video", outputs=[str(output)] if output else [])
            snapshot = copy.deepcopy(record)
            self._save_jobs_locked()
        handle.close()
        self.publish({"type": "job", "job": snapshot})
        if output:
            self.publish({"type": "gallery", "image": output.name})
        return {"job": snapshot}

    def list_jobs(self) -> list[dict[str, Any]]:
        with self._lock:
            self._ensure_storage_initialized_locked()
            recent = sorted(self._jobs.values(), key=lambda job: job["created_at"], reverse=True)
            return [
                {**copy.deepcopy(job), "preview": self._previews.get(job["id"])}
                for index, job in enumerate(recent)
                if index < 30 or job["status"] in ("queued", "running", "cancelling")
            ]

    def cancel_job(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            self._ensure_storage_initialized_locked()
            cur = self._jobs.get(job_id)
            if cur is None:
                raise KeyError(f"Unknown job: {job_id}")
            if cur["status"] in TERMINAL_JOB_STATES or cur["status"] == "cancelling":
                return copy.deepcopy(cur)
            # Record the request even if submit_task has not returned a
            # handle yet; generate()/postprocess() honour it on arrival.
            self._cancel_requested.add(job_id)
            cur["status"] = "cancelling"
            cur["status_text"] = "Cancelling…"
            handle = self._job_handles.get(job_id)
            snap = copy.deepcopy(cur)
            self._save_jobs_locked()
        if handle is not None:
            handle.cancel()
        self.publish({"type": "job", "job": snap})
        return snap

    def cancel_all_jobs(self) -> dict[str, Any]:
        with self._lock:
            self._ensure_storage_initialized_locked()
            active_ids = [
                jid for jid, job in self._jobs.items()
                if job.get("status") in ("queued", "running")
            ]
        for jid in active_ids:
            self.cancel_job(jid)
        return {"cancelled": active_ids, "count": len(active_ids), "jobs": self.list_jobs()}

    def _prune_jobs_locked(self) -> None:
        """Bound the job registry; caller must hold self._lock."""
        terminal = [job for job in self._jobs.values() if job["status"] in TERMINAL_JOB_STATES]
        if len(terminal) <= MAX_RETAINED_TERMINAL_JOBS:
            return
        terminal.sort(key=lambda job: job["created_at"], reverse=True)
        for job in terminal[MAX_RETAINED_TERMINAL_JOBS:]:
            preview = self._soundtracks.pop(job["id"], None)
            if preview:
                preview[0].close()
            self._jobs.pop(job["id"], None)
            self._job_handles.pop(job["id"], None)
            self._previews.pop(job["id"], None)
            self._cancel_requested.discard(job["id"])

    # Gallery ----------------------------------------------------------------------------------------------------------------
    @staticmethod
    def _source_links(path: Path) -> Path:
        folder = path.parent / ".studio-sources"
        if folder.resolve() != folder:
            raise PermissionError("Invalid Studio source folder.")
        stat = path.stat()
        identity = f"{path.name}:{stat.st_mtime_ns}:{stat.st_size}"
        return folder / (hashlib.sha256(identity.encode()).hexdigest() + ".json")

    def _read_sources(self, path: Path) -> dict:
        links = self._source_links(path)
        sources: dict[str, Any] = {}
        if links.is_file() and not links.is_symlink():
            try:
                sources = json.loads(links.read_text(encoding="utf-8"))
            except (ValueError, OSError):
                pass
        if not isinstance(sources, dict):
            sources = {}
        return sources

    def _save_sources(self, path: Path, sources: dict) -> None:
        with self._lock:
            links = self._source_links(path)
            links.parent.mkdir(exist_ok=True)
            temp = links.with_suffix(f".{uuid.uuid4().hex}.tmp")
            try:
                temp.write_text(json.dumps({"source_version": 1, **sources}), encoding="utf-8")
                temp.replace(links)
            finally:
                temp.unlink(missing_ok=True)

    def _extract_lineage(self, path: Path, sources: dict | None = None) -> dict[str, Any] | None:
        if sources is None:
            sources = self._read_sources(path)
        if not sources:
            return None
        pp = sources.get("postprocess") if isinstance(sources.get("postprocess"), dict) else None
        if pp:
            primary_raw = pp.get("source")
            task = pp.get("label") or pp.get("process_id") or "Post-process"
        else:
            task = sources.get("task") or sources.get("edit_task") or ("Outpaint" if sources.get("outpaint") else None)
            refs = sources.get("image_refs") if isinstance(sources.get("image_refs"), list) else []
            primary_raw = (
                sources.get("image_guide")
                or sources.get("video_guide")
                or sources.get("video_source")
                or sources.get("image_start")
                or (refs[0] if refs else None)
                or sources.get("image_end")
                or sources.get("audio_guide")
                or sources.get("audio_guide2")
            )
        if not primary_raw and not pp:
            return None
        resolved = self._restore_source(path, primary_raw, ("image", "video", "audio", "3d"))
        resolved_path = None if resolved.get("missing") else resolved.get("path")
        raw_name = Path(str(primary_raw).replace("\\", "/")).name if isinstance(primary_raw, str) and primary_raw else ""
        source_name = resolved.get("name") or raw_name
        references = []
        for raw in (sources.get("image_refs") if isinstance(sources.get("image_refs"), list) else []):
            ref = self._restore_source(path, raw, ("image", "video"))
            references.append({
                "path": None if ref.get("missing") else ref.get("path"),
                "name": ref.get("name") or (Path(str(raw).replace("\\", "/")).name if isinstance(raw, str) else ""),
                "exists": not ref.get("missing"),
            })
        alignment = None
        crop, extension = sources.get("crop_image"), sources.get("outpaint")
        if isinstance(crop, dict):
            alignment = dict(kind="crop", box=[crop.get(k) for k in ("x", "y", "width", "height")],
                             rotate=crop.get("rotate", 0), flip=bool(crop.get("flip")))
        elif isinstance(extension, dict) and _kind_from_suffix(path) == "image":
            box = extension.get("box")
            if not box and resolved_path and "editor_prompt" in sources:
                # Legacy reference editors used the same fitted canvas.
                try:
                    from PIL import Image
                    with Image.open(path) as result, Image.open(self.resolve_safe_file(resolved_path)) as guide:
                        size = guide.size[::-1] if guide.getexif().get(274) in (5, 6, 7, 8) else guide.size
                        box = placement(size, extension.get("ratio", ""), extension.get("margins", ""),
                                        f"{result.width}x{result.height}")
                except (OSError, ValueError, TypeError, ImportError, AttributeError):
                    pass
            if box:
                alignment = dict(kind="outpaint", box=box)
        return {
            "references": references, "alignment": alignment,
            "trim_offset": (sources.get("crop_video") or {}).get("start", 0),
            "has_crop": bool(sources.get("crop_video") or sources.get("crop_image")),
            "source": resolved_path,
            "source_name": source_name,
            "source_exists": bool(resolved_path),
            "source_in_gallery": bool(resolved_path and "/" not in resolved_path),
            "source_is_upload": bool(resolved_path and resolved_path.startswith("studio_uploads/")),
            "task": task,
            "postprocess": pp,
        }

    def reference_uploads(self) -> list[dict]:
        folder = self.uploads_dir()
        stamped = []
        for p in folder.iterdir():
            try:
                if (p.is_file() and not p.is_symlink() and not p.name.startswith(".")
                        and not p.name.endswith(("-mask.png", "-outpaint-base.png", "-outpaint-mask.png"))
                        and _kind_from_suffix(p) == "image"):
                    stamped.append((p.stat().st_mtime, p))
            except OSError:
                continue
        stamped.sort(key=lambda item: item[0], reverse=True)
        return [{"path": p.relative_to(folder.parent).as_posix(), "name": p.name}
                for _, p in stamped[:200]]

    def link_references(self, name: str, revision: str, references: list[str]) -> dict:
        with self._lock:
            path, _ = self._gallery_media(name, revision, ("image", "video", "3d"))
            saved = self.media_settings(name, revision)
            if not saved["attachments"].get("image_refs"):
                raise ValueError("This result was not saved with image references.")
            links = []
            for ref in references:
                source = self.resolve_safe_file(ref)
                if source == path or source.parent not in (path.parent, self.uploads_dir()) or _kind_from_suffix(source) != "image":
                    raise ValueError("Choose a different gallery image or Studio upload as the reference.")
                links.append(source.relative_to(path.parent).as_posix())
            if not links:
                raise ValueError("Add the original reference first.")
            self._save_sources(path, {**self._read_sources(path), "image_refs": links})
            return {"linked": len(links)}

    def _gallery_media(self, name: str, revision: str, allowed_kinds: tuple[str, ...] = ("image", "video", "audio", "3d")) -> tuple[Path, str]:
        path = self.resolve_safe_file(name)
        kind = _kind_from_suffix(path)
        if path.parent != self.outputs_dir() or path.name != name or kind not in allowed_kinds:
            raise PermissionError("Select a media file in the output gallery.")
        if str(path.stat().st_mtime_ns) != revision:
            raise ValueError("The file changed. Refresh the gallery and select it again.")
        return path, kind

    def _gallery_image(self, name: str, revision: str) -> Path:
        path, _ = self._gallery_media(name, revision, allowed_kinds=("image",))
        return path

    def _restore_source(self, result: Path, source, expected_kind: str | tuple[str, ...] = "image") -> dict:
        if isinstance(source, dict):
            source = source.get("path") or source.get("name")
        if not isinstance(source, str) or not source.strip():
            return {"missing": True, "name": ""}
        expected_kinds = (expected_kind,) if isinstance(expected_kind, str) else tuple(expected_kind)
        original = Path(source.replace("\\", "/"))
        # Older records may include the old installation path or the outputs prefix.
        candidates = [original]
        if original.is_absolute() or original.parent.name == result.parent.name:
            candidates.append(Path(original.name))
        if original.parent.name == "studio_uploads":
            candidates.append(Path("studio_uploads") / original.name)
        for candidate in candidates:
            try:
                media = self.resolve_safe_file(str(candidate))
            except (OSError, ValueError):
                continue
            relative = media.relative_to(result.parent)
            if media != result and not relative.parts[0].startswith(".") and _kind_from_suffix(media) in expected_kinds:
                return {"path": relative.as_posix(), "name": media.name}
        return {"missing": True, "name": original.name}

    def _collect_trash_files(self, path: Path) -> list[Path]:
        files = [path]
        sidecar = path.with_suffix(".json")
        if sidecar.is_file() and not sidecar.is_symlink():
            try:
                if has_wangp_settings(json.loads(sidecar.read_text(encoding="utf-8-sig"))):
                    files.append(sidecar)
            except (ValueError, OSError):
                pass
        links = self._source_links(path)
        if links.is_file() and not links.is_symlink():
            files.append(links)
        if _kind_from_suffix(path) == "3d":
            for extra in (path.with_suffix(".png"), path.with_name(f"{path.stem}_cameras.json")):
                if extra.is_file() and not extra.is_symlink():
                    files.append(extra)
        return files

    def delete_image(self, name: str, revision: str) -> dict:
        with self._lock:
            path, _ = self._gallery_media(name, revision)
            trash = path.parent / ".studio-trash"
            if trash.resolve().parent != path.parent or trash.resolve() != trash:
                raise PermissionError("Invalid Studio trash location.")
            target = trash / uuid.uuid4().hex
            target.mkdir(parents=True)
            files = self._collect_trash_files(path)
            moved = []
            try:
                for file in files:
                    file.rename(target / file.name)
                    moved.append(file)
            except OSError:
                for file in reversed(moved):
                    (target / file.name).rename(file)
                raise
        self.publish({"type": "deleted", "path": name})
        return {"deleted": name, "trash_id": target.name}

    delete_media = delete_image

    def delete_batch(self, items: list[dict[str, str]]) -> dict[str, Any]:
        if not items or len(items) > 200:
            raise ValueError("Choose between 1 and 200 gallery items to delete.")
        seen: set[str] = set()
        deleted_names: list[str] = []
        with self._lock:
            outputs = self.outputs_dir()
            trash = outputs / ".studio-trash"
            if trash.resolve().parent != outputs or trash.resolve() != trash:
                raise PermissionError("Invalid Studio trash location.")
            files_to_move: list[Path] = []
            for entry in items:
                name = str(entry.get("path") or "")
                revision = str(entry.get("revision") or "")
                if name in seen:
                    continue
                seen.add(name)
                path, _ = self._gallery_media(name, revision)
                deleted_names.append(name)
                files_to_move.extend(self._collect_trash_files(path))
            target = trash / uuid.uuid4().hex
            target.mkdir(parents=True)
            moved: list[Path] = []
            try:
                for file in files_to_move:
                    dest = target / file.name
                    if dest.exists():
                        continue
                    file.rename(dest)
                    moved.append(file)
            except OSError:
                for file in reversed(moved):
                    (target / file.name).rename(file)
                raise
        for name in deleted_names:
            self.publish({"type": "deleted", "path": name})
        return {"deleted": deleted_names, "trash_id": target.name, "count": len(deleted_names)}

    def restore_trash(self, trash_id: str) -> dict:
        if not re.fullmatch(r"[0-9a-f]{32}", str(trash_id or "")):
            raise ValueError("Invalid Studio trash ID.")
        with self._lock:
            outputs = self.outputs_dir()
            trash = outputs / ".studio-trash"
            if trash.resolve().parent != outputs or trash.resolve() != trash:
                raise PermissionError("Invalid Studio trash location.")
            folder = trash / trash_id
            if not folder.is_dir() or folder.is_symlink():
                raise FileNotFoundError("Trashed item is no longer available to restore.")
            if folder.resolve().parent != trash:
                raise PermissionError("Invalid Studio trash location.")
            files = [p for p in folder.iterdir() if p.is_file() and not p.is_symlink()]
            media_files = [p for p in files if _kind_from_suffix(p) in ("image", "video", "audio", "3d")]
            if not media_files:
                raise FileNotFoundError("Trashed media file is missing.")
            sidecar_names = {p.with_suffix(".json").name for p in media_files}
            sources_dir = outputs / ".studio-sources"
            planned: list[tuple[Path, Path]] = []
            for file in files:
                if file.name not in sidecar_names and re.fullmatch(r"[0-9a-f]{64}\.json", file.name):
                    sources_dir.mkdir(exist_ok=True)
                    if sources_dir.resolve() != sources_dir:
                        raise PermissionError("Invalid Studio source folder.")
                    dest = sources_dir / file.name
                else:
                    dest = outputs / file.name
                if dest.exists():
                    raise ValueError(f"Cannot restore because {dest.name} already exists.")
                planned.append((file, dest))
            moved: list[tuple[Path, Path]] = []
            try:
                for orig, dest in planned:
                    orig.rename(dest)
                    moved.append((dest, orig))
            except (OSError, ValueError):
                for dest, orig in reversed(moved):
                    dest.rename(orig)
                raise
            try:
                folder.rmdir()
            except OSError:
                pass
            restored_names = sorted(p.name for p in media_files)
        for name in restored_names:
            self.publish({"type": "gallery", "image": name})
        if len(restored_names) == 1:
            return {"restored": restored_names[0]}
        return {"restored": restored_names[0], "restored_items": restored_names, "count": len(restored_names)}

    def image_settings(self, name: str, revision: str) -> dict:
        path, kind = self._gallery_media(name, revision)
        sources = self._read_sources(path)
        if sources.get("pipeline"):
            return {"kind": "pipeline", "recipe": sources["pipeline"]}
        pp = sources.get("postprocess") if isinstance(sources.get("postprocess"), dict) else None
        if isinstance(sources.get("soundtrack"), dict):
            recipe = sources["soundtrack"]
            video = self._restore_source(path, sources.get("video_source"), "video")
            if not video.get("missing"):
                original = self.resolve_safe_file(video["path"])
                video["revision"] = str(original.stat().st_mtime_ns)
                if video["revision"] != sources.get("video_source_revision"):
                    video = dict(name=video["name"], missing=True)
                else:
                    video.update(self._probe_media_meta(original))
            return dict(recipe, task=SOUNDTRACK_TASK, media_type="audio", attachments={"video_source": video},
                        fields={}, controls={}, loras=[], reference_mode="")
        for recipe_kind, expected_media in (("export_video", "video"), ("crop_image", "image"), ("crop_video", "video")):
            if sources.get(recipe_kind):
                spec = sources[recipe_kind]
                try:
                    self._gallery_media(spec["path"], spec["revision"], (expected_media,))
                    return {"kind": recipe_kind, "recipe": spec}
                except (FileNotFoundError, PermissionError, ValueError):
                    raw_self = read_media_settings(str(path), kind)
                    if has_wangp_settings(raw_self) and raw_self.get("model_type") and self._session().get_model_def(raw_self["model_type"]):
                        break
                    return {"kind": recipe_kind, "recipe": {**spec, "source_missing": True}, "source_missing": True}
        enhance_meta = sources.get("enhance") if isinstance(sources.get("enhance"), dict) else None
        if enhance_meta and enhance_meta.get("preset"):
            source = self._restore_source(path, enhance_meta.get("source"), ("image",))
            return {
                "kind": "enhance",
                "media_type": "image",
                "task": "Enhance quality",
                "preset": enhance_meta["preset"],
                "preset_label": enhance_meta.get("preset_label") or enhance_meta["preset"],
                "engine": enhance_meta.get("engine") or "",
                "engine_label": enhance_meta.get("engine_label") or enhance_meta.get("engine") or "",
                "strength": float(enhance_meta.get("strength", 100)),
                "source": source,
            }
        if pp and pp.get("process_id"):
            source = self._restore_source(path, pp.get("source"), ("image", "video"))
            if kind == "video" and source.get("path") == source.get("name") and source.get("path"):
                original = self.resolve_safe_file(source["path"])
                stat = original.stat()
                source.update(kind="video", revision=str(stat.st_mtime_ns), size=stat.st_size,
                              **self.media_meta(source["path"]))
            return {
                "kind": "postprocess",
                "media_type": pp.get("kind") or kind,
                "task": "Post-process",
                "process_id": pp["process_id"],
                "label": pp.get("label") or pp["process_id"],
                "parameters": dict(pp.get("parameters") or {}),
                **({"secondary": pp["secondary"]} if pp.get("secondary") else {}),
                "source": source,
            }
        raw = read_media_settings(str(path), kind)
        if not has_wangp_settings(raw) or not raw.get("model_type"):
            raise ValueError(f"This {kind} has no saved Wan2GP generation settings.")
        model = raw["model_type"]
        session = self._session()
        model_def = session.get_model_def(model)
        if not model_def:
            raise ValueError(f"The saved model {model} is unavailable.")
        saved = session.merge_settings_with_defaults(raw)
        media_type = _classify_media_type(model_def, model_def.get("metadata") or {})
        flags = str(saved.get("video_prompt_type") or "")
        img_flags = str(saved.get("image_prompt_type") or "")
        audio_flags = str(saved.get("audio_prompt_type") or "")

        refs = sources.get("image_refs") or raw.get("image_refs") or []
        if not isinstance(refs, list):
            refs = [refs]

        def has_src(slot: str) -> bool:
            return bool(sources.get(slot) or raw.get(slot))

        outpaint_meta = sources.get("outpaint") if isinstance(sources.get("outpaint"), dict) else {}
        outpaint_margins_val = str(saved.get("video_guide_outpainting") or outpaint_meta.get("margins") or "").strip()
        outpaint_ratio_val = str(saved.get("video_guide_outpainting_ratio") or outpaint_meta.get("ratio") or "").strip()
        is_outpainting = bool(
            outpaint_meta
            or (outpaint_margins_val and not outpaint_margins_val.startswith("#") and outpaint_margins_val != "0 0 0 0")
            or outpaint_ratio_val
        )
        caps = _capabilities_for(model_def, model_def.get("metadata") or {})

        recorded_task = sources.get("task")
        if media_type == "image":
            task = "Text to image"
            if recorded_task == "AI Upscale":
                task = "AI Upscale"
                refs = []
            elif sources.get("edit_task") in EDIT_TASKS and caps.get(EDIT_TASKS[sources["edit_task"]]):
                task = sources["edit_task"]
            elif caps["character_swap"] and refs:
                task = "Character Swap"
            elif (has_src("image_guide") or sources.get("image_guide")) and is_outpainting:
                task = "Outpaint image"
                refs = []
            elif recorded_task in ("Text to image", "Edit with references", "Image to image", "Inpaint", "Outpaint image"):
                task = recorded_task
                if task == "Outpaint image":
                    refs = []
            elif has_src("image_mask") or saved.get("image_mode") == 2 or ("V" in flags and "A" in flags):
                task = "Inpaint"
            elif has_src("image_guide"):
                task = "Image to image"
            elif "I" in flags or refs:
                task = "Edit with references"
        elif media_type == "video":
            if caps["remake"] or str(model).startswith("viggle_remake"):
                task = "Remake a video"
            elif recorded_task in (
                "Text to video", "Animate an image", "First and last frame", "Reference to video",
                "Edit a video", "Outpaint a video", "Extend a video", "Audio-driven video",
            ):
                task = recorded_task
            elif has_src("video_guide") and is_outpainting:
                task = "Outpaint a video"
            elif has_src("video_guide"):
                task = "Edit a video"
            elif has_src("video_source") or "V" in img_flags:
                task = "Extend a video"
            elif (has_src("image_start") or "S" in img_flags) and (has_src("image_end") or "E" in img_flags):
                task = "First and last frame"
            elif has_src("image_start") or "S" in img_flags:
                task = "Animate an image"
            elif refs or "I" in flags:
                task = "Reference to video"
            elif has_src("audio_guide") or "A" in audio_flags:
                task = "Audio-driven video"
            else:
                task = "Text to video"
        elif media_type == "audio":
            task = "Audio variation" if (has_src("audio_guide") or "A" in audio_flags) else (
                "Music" if caps["music"] else "Sound effects")
        elif media_type == "speech":
            task = "Voice reference" if (has_src("audio_guide") or "A" in audio_flags) else "Text to speech"
        else:
            if recorded_task in ("Image to 3D", "Text to 3D"):
                task = recorded_task
            else:
                task = "Image to 3D" if (refs or "I" in flags) else "Text to 3D"

        weights = preparse_loras_multipliers(saved.get("loras_multipliers") or "")
        if media_type == "audio" and sources.get("audio_task") in ("Music", "Sound effects", "Audio variation"):
            task = sources["audio_task"]
        if media_type == "speech" and sources.get("audio_task") in ("Voice reference", "Text to speech"):
            task = sources["audio_task"]
        loras = [{"file": file, "multiplier": weights[i] if i < len(weights) else 1}
                 for i, file in enumerate(saved.get("activated_loras") or [])]
        values = {key: saved.get(key) for key in ("prompt", "negative_prompt", "seed", "resolution")}
        fields = {spec["key"]: saved[spec["key"]] for spec in CURATED_FIELD_SPECS if spec["key"] in raw}
        fields.update(raw.get("custom_settings") or {})
        controls = {key: saved[key] for key in IMAGE_CONTROLS if key in raw and key in saved}
        attachments: dict[str, Any] = {}
        if refs or task in ("Edit with references", "Reference to video", "Remake a video", "Image to 3D"):
            restored_refs = [self._restore_source(path, ref, "image") for ref in (refs or [None])]
            raw_meta = sources.get("image_ref_meta") if isinstance(sources.get("image_ref_meta"), list) else []
            for idx, entry in enumerate(restored_refs):
                meta_item = raw_meta[idx] if idx < len(raw_meta) and isinstance(raw_meta[idx], dict) else {}
                for key in ("role", "who", "uid", "label"):
                    if isinstance(meta_item.get(key), str) and meta_item[key]:
                        entry[key] = meta_item[key]
            attachments["image_refs"] = restored_refs
        extra: dict[str, Any] = {}
        if isinstance(sources.get("prompt_raw"), str) and sources["prompt_raw"].strip() and task != "AI Upscale":
            values["prompt"] = sources["prompt_raw"]
        if isinstance(sources.get("prompt_parts"), dict):
            extra["prompt_parts"] = sources["prompt_parts"]
            extra["effective_prompt"] = sources.get("effective_prompt", saved.get("prompt"))
        for slot, expected in (("image_guide", "image"), ("image_mask", "image"), ("image_start", "image"), ("image_end", "image"),
                               ("video_source", "video"), ("video_guide", "video"), ("video_mask", ("image", "video")), ("audio_guide", "audio"),
                               ("audio_guide2", "audio"), ("audio_guide3", "audio"), ("custom_guide", "custom")):
            if task != "AI Upscale" and task not in EDIT_TASKS and (has_src(slot) or (task == "Inpaint" and slot in ("image_guide", "image_mask"))):
                attachments[slot] = self._restore_source(path, sources.get(slot) or raw.get(slot), expected)
        duration_s = None
        if media_type in ("audio", "speech"):
            local = sources.get("audio_fields")
            recorded = {**(local if isinstance(local, dict) else {}), **raw}
            fields = {field["key"]: recorded[field["key"]] for field in self._model_fields(model_def, saved)
                      if not field["custom"] and not field.get("readonly") and field["key"] in recorded}
            fields.update(raw.get("custom_settings") or {})
            # H3 exports the frame-aligned result, which can be off the input slider grid.
            duration_s = sources.get("audio_duration", saved.get("duration_seconds"))
            slider = model_def.get("duration_slider")
            if slider and duration_s is not None:
                try:
                    low, high = float(slider["min"]), float(slider["max"])
                    duration_s = min(high, max(low, float(duration_s)))
                    if slider.get("increment"):
                        step = float(slider["increment"])
                        duration_s = round(low + step * round((duration_s - low) / step), 8)
                except (TypeError, ValueError, OverflowError):
                    duration_s = slider.get("default")
            values.update(audio_prompt_type=audio_flags, model_mode=saved.get("model_mode"),
                          alt_prompt=saved.get("alt_prompt"), audio_scale=saved.get("audio_scale"))
        if media_type == "video" and saved.get("video_length"):
            fps = float(model_def.get("fps") or 16)
            values["video_length"] = int(saved["video_length"])
            duration_s = values["video_length"] / max(1.0, fps)
        if media_type == "image":
            if task == "AI Upscale":
                attachments = {"image_guide": self._restore_source(path, sources.get("image_guide"))}
                # Native metadata holds the expanded instruction. Rebuild it once on submit.
                values["prompt"] = sources.get("prompt", "")
                for key in ("upscale_scale", "upscale_detail", "upscale_tiled", "upscale_preserve"):
                    extra[key] = sources.get(key)
                extra["denoising_strength"] = saved.get("denoising_strength")
            if task in EDIT_TASKS:
                extra["edit_size"] = sources.get("edit_size", "source")
            if task == "Image to image":
                if flags:
                    extra["image_edit_mode"] = flags
                if saved.get("denoising_strength") is not None:
                    extra["denoising_strength"] = float(saved["denoising_strength"])
            elif task == "Outpaint image":
                values["prompt"] = sources.get("editor_prompt", values["prompt"])
                mode = str(outpaint_meta.get("mode") or ("ratio" if outpaint_ratio_val else "margins"))
                extra["video_outpaint_mode"] = mode
                if mode == "ratio":
                    extra["video_outpaint_ratio"] = outpaint_ratio_val
                    if outpaint_margins_val and not outpaint_margins_val.startswith("#"):
                        extra["video_outpaint_margins"] = outpaint_margins_val
                else:
                    extra["video_outpaint_margins"] = outpaint_margins_val
        elif media_type == "video":
            if task == "Extend a video" and saved.get("keep_frames_video_source") not in (None, ""):
                try:
                    extra["keep_frames_video_source"] = int(saved["keep_frames_video_source"])
                except (TypeError, ValueError):
                    pass
            elif task == "Edit a video":
                # Studio adds A to the selected mode when submitting a mask.
                modes = {choice["value"] for choice in _video_edit_choices(model_def)}
                if has_src("video_mask") and flags not in modes and flags.endswith("A"):
                    flags = flags[:-1]
                if flags:
                    extra["video_edit_mode"] = flags
                if saved.get("denoising_strength") is not None:
                    extra["denoising_strength"] = float(saved["denoising_strength"])
            elif task == "Outpaint a video":
                if outpaint_ratio_val:
                    extra["video_outpaint_mode"] = "ratio"
                    extra["video_outpaint_ratio"] = outpaint_ratio_val
                    if outpaint_margins_val and not outpaint_margins_val.startswith("#"):
                        extra["video_outpaint_margins"] = outpaint_margins_val
                else:
                    extra["video_outpaint_mode"] = "margins"
                    extra["video_outpaint_margins"] = outpaint_margins_val
        return dict(values, model_type=model, media_type=media_type, duration_s=duration_s, task=task, fields=fields, loras=loras,
                    controls=controls, attachments=attachments, reference_mode=flags, **extra)

    media_settings = image_settings

    @staticmethod
    def _run_ffmpeg(args: list[str], timeout_s: float):
        """Run ffmpeg with a hard timeout so a bad video cannot pin a thread."""
        try:
            return subprocess.run(args, capture_output=True, timeout=timeout_s)
        except subprocess.TimeoutExpired as error:
            raise ValueError("Timed out decoding this video.") from error

    @staticmethod
    def _ffmpeg_bin() -> str:
        exe = shutil.which("ffmpeg")
        if exe:
            return exe
        try:
            import imageio_ffmpeg
            return imageio_ffmpeg.get_ffmpeg_exe()
        except Exception as error:
            raise RuntimeError("ffmpeg is not available in this environment.") from error

    def extract_last_frame(self, name: str, revision: str) -> dict[str, Any]:
        path, _ = self._gallery_media(name, revision, allowed_kinds=("video",))
        ffmpeg = self._ffmpeg_bin()
        out = self.uploads_dir() / f"{uuid.uuid4().hex[:8]}-{path.stem}-last.png"
        # Decode through EOF. The image2 muxer replaces the same PNG on each
        # frame, so the last decoded frame wins even for variable-rate video.
        for seek, timeout_s in ((["-sseof", "-1"], 120), ([], 600)):
            result = self._run_ffmpeg(
                [ffmpeg, "-nostdin", "-y", "-v", "error", *seek, "-i", str(path),
                 "-map", "0:V:0", "-an", "-fps_mode", "passthrough", "-update", "1", str(out)],
                timeout_s,
            )
            if result.returncode == 0 and out.is_file() and out.stat().st_size:
                break
            out.unlink(missing_ok=True)
        else:
            raise ValueError("Could not decode the last frame of this video.")
        rel = out.relative_to(self.outputs_dir()).as_posix()
        return {"path": rel, "abs_path": str(out), "name": out.name, "kind": "image"}

    def _queue_local(self, name, label, source, render, links, media_type="video"):
        job_id = uuid.uuid4().hex
        record = dict(id=job_id, media_type=media_type, model_type="ffmpeg", model_name=label,
                      task_name=label, prompt=name, edit_source=source, status="running", phase="render",
                      status_text="Processing", progress=0, outputs=[], error=None, created_at=time.time())
        handle = LocalRender(render)
        with self._lock:
            self._ensure_storage_initialized_locked()
            self._jobs[job_id] = record
            self._job_handles[job_id] = handle
            snapshot = dict(record)
            self._save_jobs_locked()
        self.publish({"type": "job", "job": snapshot})
        threading.Thread(target=self._watch_job, args=(job_id, handle, links),
                         name=f"StudioRender-{job_id}", daemon=True).start()
        return {"jobs": [snapshot]}

    def _video_copy(self, source, spec, args, tracks, stop, operation):
        ffmpeg = self._ffmpeg_bin()
        if not supports_encoder(ffmpeg, "libx264"):
            raise ValueError("This FFmpeg installation cannot encode H.264.")
        destination = source.parent / f"{source.stem[:70]}-{operation}-{uuid.uuid4().hex[:10]}.mp4"
        expected = (spec["output_width"], spec["output_height"])
        with TemporaryDirectory(dir=source.parent, prefix=".studio-verify-") as directory:
            staged = Path(directory) / destination.name
            info = render_copy(ffmpeg, args, staged, stop, expected_size=expected, audio_tracks=tracks)
            self._gallery_media(spec["path"], spec["revision"], ("video",))
            settings = read_media_settings(str(source), "video")
            if has_wangp_settings(settings) and settings.get("model_type"):
                session = self._session()
                if session.get_model_def(settings["model_type"]) is not None:
                    values = dict(settings, resolution="x".join(map(str, expected)))
                    values.pop("video_length", None)
                    if info["video"].get("nb_frames"):
                        values["video_length"] = int(info["video"]["nb_frames"])
                    exported = session.prepare_settings_for_export(values)
                    if not has_wangp_settings(exported):
                        raise ValueError("Could not export WanGP settings.")
                    staged.with_suffix(".json").write_text(json.dumps(exported), encoding="utf-8")
                    if not has_wangp_settings(read_media_settings(str(staged), "video")):
                        raise ValueError("Could not verify WanGP settings.")
            if stop.is_set():
                raise InterruptedError("Cancelled")
            sidecar = staged.with_suffix(".json")
            if sidecar.exists():
                publish_file(sidecar, destination.with_suffix(".json"))
            try:
                publish_file(staged, destination)
            except Exception:
                if sidecar.exists():
                    destination.with_suffix(".json").unlink(missing_ok=True)
                raise
        return destination

    def export_options(self, name, revision):
        info = self.video_details(name, revision)
        exe = self._ffmpeg_bin()
        audio = bool(info["audio"])
        hdr = info["video"].get("color_transfer") in ("smpte2084", "arib-std-b67")
        choices = {}
        if not hdr and supports_encoder(exe, "libx264"):
            choices.update(compatible="Compatible MP4", quality="High quality MP4", small="Smaller MP4")
            if audio:
                choices["silent"] = "Silent MP4"
        if not hdr and supports_encoder(exe, "gif"):
            choices["gif"] = "Animated GIF"
        if audio:
            choices["audio"] = "Audio only (WAV)"
        return {"choices": choices, "warnings": info["warnings"]}

    def export_video(self, spec):
        name, revision, preset = spec["path"], spec["revision"], spec["preset"]
        path, _ = self._gallery_media(name, revision, ("video",))
        options = self.export_options(name, revision)["choices"]
        if preset not in options:
            raise ValueError("Choose a supported export preset.")
        info = self.video_details(name, revision)
        w, h = info["display_size"]
        args = ["-protocol_whitelist", "file", "-i", str(path)]
        links = {"task": options[preset], "video_source": name, "export_video": spec}
        if preset in ("gif", "audio"):
            audio = preset == "audio"
            ext = ".wav" if audio else ".gif"
            if audio:
                args += ["-map", "0:a:0", "-vn", "-c:a", "pcm_s16le"]
            else:
                args += ["-map", "0:V:0", "-an", "-t", "15", "-vf",
                         "fps=12,scale=w='min(iw,640)':h=-1:flags=lanczos", "-loop", "0"]
            def render(stop):
                destination = path.parent / f"{path.stem[:60]}-export-{uuid.uuid4().hex[:10]}{ext}"
                render_copy(self._ffmpeg_bin(), args, destination, stop, audio_only=audio)
                return destination
        else:
            crf = spec.get("quality") or {"compatible": 20, "quality": 16, "small": 28, "silent": 20}[preset]
            width, height = w + w % 2, h + h % 2
            args += ["-map", "0:V:0", "-vf", f"pad={width}:{height}", "-c:v", "libx264",
                     "-pix_fmt", "yuv420p", "-crf", str(crf), "-map_metadata", "-1", "-movflags", "+faststart"]
            tracks = 0 if preset == "silent" else len(info["audio"])
            args += ["-map", "0:a", "-c:a", "aac"] if tracks else ["-an"]
            def render(stop):
                return self._video_copy(path, dict(spec, output_width=width, output_height=height),
                                        args, tracks, stop, "export")
        out_media_type = "audio" if preset == "audio" else "image" if preset == "gif" else "video"
        return self._queue_local(name, options[preset], name, render, links, media_type=out_media_type)

    def crop_video(self, spec):
        path, _ = self._gallery_media(spec["path"], spec["revision"], ("video",))
        info = self.video_details(path.name, spec["revision"])
        args, tracks = crop_args(path, spec, info)
        links = {"task": "Crop, resize and trim", "video_source": path.name, "crop_video": spec}
        return self._queue_local(path.name, links["task"], path.name,
                                 lambda stop: self._video_copy(path, spec, args, tracks, stop, "trim"), links)

    def video_times(self, name: str, revision: str):
        path, _ = self._gallery_media(name, revision, ("video",))
        return frame_times(path, revision)

    def save_frame(self, name: str, revision: str, timestamp: float) -> dict:
        frame = self.extract_frame(name, revision, timestamp)
        temp = self.resolve_safe_file(frame["path"])
        out = self.outputs_dir() / temp.name
        try:
            self._gallery_media(name, revision, ("video",))
            publish_file(temp, out)
            try:
                self._save_sources(out, {"task": "Grab frame", "video_source": name,
                                         "source_revision": revision, "timestamp": frame["timestamp"]})
            except Exception:
                out.unlink(missing_ok=True)
                raise
        finally:
            temp.unlink(missing_ok=True)
        self.publish({"type": "gallery", "image": out.name})
        return {"name": out.name, "path": out.name, "kind": "image", "timestamp": frame["timestamp"]}

    def extract_frame(self, name: str, revision: str, timestamp: float | None = None) -> dict[str, Any]:
        if timestamp is None:
            return self.extract_last_frame(name, revision)
        path, _ = self._gallery_media(name, revision, allowed_kinds=("video",))
        from bisect import bisect_right
        ts = float(timestamp)
        if not math.isfinite(ts) or ts < 0:
            raise ValueError("Invalid frame timestamp.")
        duration = self._probe_media_meta(path).get("duration_s")
        if duration and ts > duration + 0.005:
            raise ValueError("The requested time is outside the video.")
        times = frame_times(path, revision)
        ts = times[max(0, bisect_right(times, ts + 1e-7) - 1)]
        ffmpeg = self._ffmpeg_bin()
        out = self.uploads_dir() / f"{uuid.uuid4().hex[:8]}-{path.stem}-frame.png"
        try:
            result = self._run_ffmpeg(
                [ffmpeg, "-nostdin", "-y", "-v", "error", "-protocol_whitelist", "file",
                 "-ss", f"{math.floor(ts * 1e6) / 1e6:.6f}", "-i", str(path),
                 "-map", "0:V:0", "-an", "-frames:v", "1", str(out)], 120,
            )
            if result.returncode or not out.is_file() or not out.stat().st_size:
                raise ValueError("Could not decode the requested frame.")
            self._gallery_media(name, revision, ("video",))
            rel = out.relative_to(self.outputs_dir()).as_posix()
            return {"path": rel, "abs_path": str(out), "name": out.name, "kind": "image", "timestamp": ts}
        except Exception:
            out.unlink(missing_ok=True)
            raise

    def _download_needed(self, label: str, *, process_id: str = "", process_type: str = "") -> bool | None:
        """Best-effort: does this processor's model still need downloading?

        Matches the processor label against handler checkpoint inventories
        and checks whether the listed files exist under the WanGP root.
        Returns None when it cannot tell (UI then shows no badge).
        """
        try:
            from postprocessing import audio_processors, spatial_upsamplers, temporal_upsamplers
            if process_type in ("voice_replacement", "audio_edit", "soundtrack") and process_id:
                handler = audio_processors.find_processor(process_id)
                if handler is not None:
                    dl_fn = getattr(handler, "query_download_defs", None)
                    if dl_fn:
                        from shared.utils import files_locator
                        packages = dl_fn() or []
                        files = [os.path.join(folder, name)
                                 for pkg in packages
                                 for folder, names in zip(pkg.get("sourceFolderList", ()), pkg.get("fileList", ()))
                                 for name in names]
                        if not files:
                            return False
                        return not all(bool(files_locator.locate_file(f, error_if_none=False)) for f in files)
            handlers = []
            for module, kind in ((spatial_upsamplers, "spatial"), (temporal_upsamplers, "temporal")):
                fn = getattr(module, "upsampler_handlers", None)
                if fn:
                    handlers += list(fn(getattr(module, "UPSAMPLER_TYPE_POSTPROCESSING", kind), True))
            wanted = label.strip().casefold()
            if wanted == "lanczos":
                return False
            if not wanted:
                return None
            # A processor may offer several checkpoint variants (e.g. BF16 and INT8).
            matched = False
            for handler in handlers:
                inventory_fn = getattr(handler, "query_checkpoint_inventory", None)
                if not inventory_fn:
                    continue
                for entry in inventory_fn() or []:
                    name = str(entry.get("name") or "").strip().casefold()
                    variant = str(entry.get("variant") or "").casefold()
                    if not name:
                        continue
                    if "pid upsampler" in name:
                        if not variant or variant not in wanted or name != wanted.replace(variant, "").replace("  ", " "):
                            continue
                    elif name not in wanted:
                        continue
                    if variant and variant not in wanted and "seedvr2" in wanted:
                        continue
                    files = []
                    for download_def in entry.get("download_defs", []):
                        for group in download_def.get("fileList", []):
                            files += [str(f) for f in (group if isinstance(group, (list, tuple)) else [group])]
                    if not files:
                        continue
                    root = Path(__file__).resolve().parents[2]
                    matched = True
                    search_dirs = [root / "ckpts", root / "models"]
                    if all(any((d / f).is_file() or any(d.rglob(f)) for d in search_dirs if d.is_dir()) for f in files):
                        return False
            return True if matched else None
        except Exception:
            return None
        return None

    def list_postprocesses(self) -> dict[str, Any]:
        try:
            from postprocessing import catalog as pp_catalog
            allowed_by_kind = {
                "image": {pp_catalog.PROCESS_TYPE_SPATIAL_UPSAMPLING},
                "video": {
                    pp_catalog.PROCESS_TYPE_SPATIAL_UPSAMPLING,
                    pp_catalog.PROCESS_TYPE_TEMPORAL_UPSAMPLING,
                    pp_catalog.PROCESS_TYPE_VOICE_REPLACEMENT,
                    pp_catalog.PROCESS_TYPE_SOUNDTRACK,
                },
                "audio": {pp_catalog.PROCESS_TYPE_AUDIO_EDIT},
            }
            result: dict[str, Any] = {"image": [], "video": [], "audio": [], "error": None}
            for kind, allowed in allowed_by_kind.items():
                processes = []
                for p in pp_catalog.query_processes(kind, enabled_only=True):
                    ptype = p.get("type")
                    if ptype not in allowed:
                        continue
                    if ptype == pp_catalog.PROCESS_TYPE_SOUNDTRACK and not any(
                        param.get("name") == "audio_media_id" for param in (p.get("parameters") or ())
                    ):
                        continue
                    processes.append(dict(p))
                processes = pp_catalog.call_processes(processes)
                from .download_size import remaining_postprocess_bytes
                cache = self._download_size_cache()
                for process in processes:
                    pid = str(process.get("id") or "")
                    ptype = str(process.get("type") or "")
                    label = str(process.get("label") or pid or "")
                    needed = self._download_needed(label, process_id=pid, process_type=ptype)
                    process["download_needed"] = needed
                    dl_bytes = None
                    if needed is True and pid and cache.has_target(f"postprocess:{kind}:{pid}"):
                        try:
                            dl_bytes = remaining_postprocess_bytes(
                                kind, pid, label, process_type=ptype, cache=cache, cache_only=True,
                            )
                        except Exception:
                            dl_bytes = None
                    process["download_size_bytes"] = dl_bytes
                result[kind] = processes
            return result
        except Exception as error:
            return {"image": [], "video": [], "audio": [], "error": f"Could not load post-processing catalog: {error}"}

    def postprocess_download_size(self, kind: str, process_id: str) -> dict[str, Any]:
        from postprocessing import catalog as pp_catalog
        from .download_size import remaining_postprocess_bytes

        if kind not in ("image", "video", "audio"):
            raise KeyError(f"Unknown post-process kind: {kind}")
        matches = pp_catalog.find_processes(kind, process_id, enabled_only=True)
        if not matches or matches[0].get("status") == "disabled":
            raise KeyError(f"Unknown or disabled post-process for {kind}: {process_id}")
        process = matches[0]
        try:
            called = pp_catalog.call_processes([process])
            if called:
                process = called[0]
        except Exception:
            pass
        label = str(process.get("label") or process.get("id") or process_id)
        ptype = str(process.get("type") or "")
        size = None
        if self._download_needed(label, process_id=process_id, process_type=ptype) is not False:
            try:
                size = remaining_postprocess_bytes(
                    kind, process_id, label, process_type=ptype, cache=self._download_size_cache(),
                )
            except Exception:
                logging.getLogger(__name__).debug("Postprocess download estimate unavailable for %s/%s", kind, process_id, exc_info=True)
        return {"kind": kind, "process_id": process_id, "download_size_bytes": size}

    def _processor_settings(self, path, kind, payload):
        from postprocessing import catalog as pp_catalog
        process_id = payload["process_id"]
        allowed_types = (
            pp_catalog.PROCESS_TYPE_SPATIAL_UPSAMPLING,
            pp_catalog.PROCESS_TYPE_TEMPORAL_UPSAMPLING,
            pp_catalog.PROCESS_TYPE_VOICE_REPLACEMENT,
            pp_catalog.PROCESS_TYPE_AUDIO_EDIT,
            pp_catalog.PROCESS_TYPE_SOUNDTRACK,
        )
        matches = pp_catalog.find_processes(kind, process_id, enabled_only=True)
        if not matches or matches[0].get("status") == "disabled" or matches[0].get("type") not in allowed_types:
            raise KeyError(f"Unknown or disabled post-process for {kind}: {process_id}")
        process = matches[0]
        raw_params = dict(payload.get("parameters") or {})
        normalized, err = pp_catalog.normalize_parameters(process, raw_params)
        if err or normalized is None:
            raise ValueError(err or "Invalid post-process parameters.")
        saved_params = copy.deepcopy(normalized)
        audio_param_names = {"audio_media_id", "voice_sample_media_id", "voice_sample2_media_id"}
        for param in process.get("parameters", ()):
            key = param["name"]
            if param.get("media_type") == "audio" or key in audio_param_names:
                raw_audio = normalized.get(key)
                if not raw_audio:
                    if param.get("required", True):
                        raise ValueError("Choose the required audio file.")
                    continue
                if not isinstance(raw_audio, str):
                    raise ValueError("Invalid audio file.")
                source = self.resolve_safe_file(raw_audio)
                if _kind_from_suffix(source) != "audio":
                    raise ValueError("Choose an audio file from the gallery or Studio uploads.")
                normalized[key] = str(source)
                saved_params[key] = source.relative_to(self.outputs_dir()).as_posix() if source.is_relative_to(self.outputs_dir()) else source.name
                continue
            if param.get("media_type") != "image":
                continue
            refs = normalized.get(key, [])
            if not isinstance(refs, list) or (param.get("required", True) and not refs):
                raise ValueError("Choose the required reference images.")
            paths = []
            rel_paths = []
            for ref in refs:
                if not isinstance(ref, str):
                    raise ValueError("Invalid reference image.")
                source = self.resolve_safe_file(ref)
                if _kind_from_suffix(source) != "image" or source.parent not in (path.parent, self.uploads_dir()):
                    raise ValueError("Choose an image from the gallery or Studio uploads.")
                paths.append(str(source))
                rel_paths.append(source.relative_to(path.parent).as_posix())
            normalized[key] = paths
            saved_params[key] = rel_paths
        is_audio_proc = process.get("type") in (
            pp_catalog.PROCESS_TYPE_VOICE_REPLACEMENT,
            pp_catalog.PROCESS_TYPE_AUDIO_EDIT,
            pp_catalog.PROCESS_TYPE_SOUNDTRACK,
        )
        if is_audio_proc:
            return process, saved_params, process_id, dict(normalized), normalized.get("seed", -1)
        value = pp_catalog.build_process_value(process, normalized)
        if not value:
            raise ValueError(f"Invalid parameters for {process.get('label') or process_id}.")
        extra = pp_catalog.task_parameters(process, normalized)
        return process, saved_params, value, extra, normalized.get("seed", -1)

    def postprocess(self, payload: dict[str, Any], enhance: dict[str, Any] | None = None) -> dict[str, Any]:
        from postprocessing import catalog as pp_catalog

        name = str(payload.get("path") or "")
        revision = str(payload.get("revision") or "")
        process_id = str(payload.get("process_id") or "").strip()
        if not process_id:
            raise ValueError("process_id is required.")
        path, kind = self._gallery_media(name, revision, allowed_kinds=("image", "video", "audio"))
        session = self._session()
        process, saved_params, value, extra, seed = self._processor_settings(path, kind, payload)
        ptype = process["type"]
        is_audio_proc = ptype in (
            pp_catalog.PROCESS_TYPE_VOICE_REPLACEMENT,
            pp_catalog.PROCESS_TYPE_AUDIO_EDIT,
            pp_catalog.PROCESS_TYPE_SOUNDTRACK,
        )
        secondary = payload.get("secondary")
        pair = None
        if secondary:
            if kind != "video" or is_audio_proc:
                raise ValueError("Combined processing is only supported for video upscaling and interpolation.")
            other, params, value2, extra2, seed2 = self._processor_settings(path, kind, secondary)
            if other["type"] == ptype or any(p.get("category") == "refiner" for p in (other, process)):
                raise ValueError("Choose one upscaler and one interpolator. Run refinement separately.")
            if extra.keys() & extra2.keys() or (seed >= 0 and seed2 >= 0 and seed != seed2):
                raise ValueError("These processors require conflicting settings. Run them in separate passes.")
            kwargs_secondary = {other["type"]: value2, **extra2}
            pair = {"process_id": other["id"], "parameters": params, "label": other.get("label") or other["id"]}
        else:
            kwargs_secondary = {}
            seed2 = -1
        if not is_audio_proc:
            is_spatial = ptype == pp_catalog.PROCESS_TYPE_SPATIAL_UPSAMPLING
            kwargs = {"spatial_upsampling": value if is_spatial else "",
                      "temporal_upsampling": "" if is_spatial else value, "seed": seed if seed >= 0 else seed2,
                      **extra, **kwargs_secondary}
        label = process.get("label") or process_id
        if pair:
            label += " + " + pair["label"]
        job_id = uuid.uuid4().hex
        record = {
            "id": job_id,
            "model_type": process_id,
            "edit_source": name if kind in ("image", "video", "audio") else None,
            "model_name": label,
            "media_type": kind,
            "prompt": (f"Enhance quality · {enhance['preset_label']} · {enhance['engine_label']}: {path.name}"
                       if enhance else f"{label}: {path.name}")[:160],
            **({"task_name": "Enhance quality"} if enhance else {}),
            "status": "queued",
            "phase": "queued",
            "status_text": "Queued",
            "progress": 0,
            "outputs": [],
            "error": None,
            "created_at": time.time(),
        }
        pp_sources = {
            "task": "Enhance quality" if enhance else "Post-process",
            **({"enhance": enhance, "image_refs": [name]} if enhance else {}),
            "postprocess": {
                "process_id": process_id,
                "label": label,
                "kind": kind,
                "source": name,
                "parameters": saved_params,
                **({"secondary": pair} if pair else {}),
            },
        }
        with self._lock:
            self._ensure_storage_initialized_locked()
            self._jobs[job_id] = record
            self._prune_jobs_locked()
            self._save_jobs_locked()
        try:
            callbacks = self._job_callbacks(job_id, kind)
            if ptype == pp_catalog.PROCESS_TYPE_AUDIO_EDIT:
                handle = session.submit_audio_postprocessing(
                    str(path),
                    postprocess_audio=process_id,
                    replace_voice_sample=extra.get("voice_sample_media_id"),
                    replace_voice_sample2=extra.get("voice_sample2_media_id"),
                    callbacks=callbacks,
                )
            elif is_audio_proc:
                handle = session.submit_audio_remux(
                    str(path),
                    postprocess_audio=process_id,
                    audio_source=extra.get("audio_media_id"),
                    postprocess_audio_prompt=str(extra.get("prompt") or ""),
                    postprocess_audio_neg_prompt=str(extra.get("negative_prompt") or ""),
                    seed=int(seed if seed is not None else -1),
                    replace_voice_sample=extra.get("voice_sample_media_id"),
                    replace_voice_sample2=extra.get("voice_sample2_media_id"),
                    callbacks=callbacks,
                )
            else:
                handle = session.submit_media_postprocessing(str(path), callbacks=callbacks, **kwargs)
        except Exception as error:
            with self._lock:
                self._cancel_requested.discard(job_id)
                record.update(status="error", status_text=str(error), error=str(error), finished_at=time.time())
                self._save_jobs_locked()
            self.publish({"type": "job", "job": copy.deepcopy(record)})
            raise ValueError(f"Post-process failed to queue: {error}") from error
        with self._lock:
            self._job_handles[job_id] = handle
            cancel_now = job_id in self._cancel_requested
            if cancel_now and record["status"] in ("queued", "running"):
                record.update(status="cancelling", status_text="Cancelling…")
        if cancel_now:
            handle.cancel()
        self.publish({"type": "job", "job": copy.deepcopy(record)})
        threading.Thread(target=self._watch_job, args=(job_id, handle, pp_sources), name=f"StudioPP-{job_id}", daemon=True).start()
        return {"jobs": [copy.deepcopy(record)]}


    def _enhance_quality_availability(self) -> dict[str, dict[str, Any]]:
        """Download/availability badges per enhance engine; never downloads."""
        availability: dict[str, dict[str, Any]] = {}
        try:
            processes = self.list_postprocesses().get("image") or []
        except Exception:
            processes = []
        edit_models = {
            engine["model_type"]
            for preset in enhance_presets.PRESETS
            for engine in preset["engines"]
            if engine["kind"] == "edit"
        }
        lora_models = {
            engine["model_type"]
            for preset in enhance_presets.PRESETS
            for engine in preset["engines"]
            if engine["kind"] == "edit" and engine.get("loras")
        }
        model_status: dict[str, str] = {}
        lora_files: dict[str, list[str]] = {}
        try:
            session = self._session()
            for record in session.list_model_metadata(include_availability=True) or []:
                model_type = str(record.get("model_type") or "")
                if model_type in edit_models:
                    model_status[model_type] = str((record.get("availability") or {}).get("status") or "")
            for model_type in lora_models:
                try:
                    lora_files[model_type] = list(session.list_loras(model_type).get("loras") or [])
                except Exception:
                    lora_files[model_type] = []
        except Exception:
            pass
        for preset in enhance_presets.PRESETS:
            for engine in preset["engines"]:
                if engine["kind"] == "restorer":
                    proc = enhance_presets.match_processor(processes, engine)
                    if proc is None:
                        availability[engine["id"]] = {"available": False, "download_needed": None,
                                                      "note": "Processor not enabled in WanGP."}
                    else:
                        availability[engine["id"]] = {
                            "available": True,
                            "download_needed": proc.get("download_needed"),
                            "download_size_bytes": proc.get("download_size_bytes"),
                        }
                else:
                    status = model_status.get(engine["model_type"], "")
                    missing_loras = [
                        spec["match"] for spec in engine.get("loras") or []
                        if not any(spec["match"].casefold() in str(f).casefold()
                                   for f in lora_files.get(engine["model_type"], []))
                    ]
                    if status in ("missing", "partial"):
                        availability[engine["id"]] = {"available": True, "download_needed": True,
                                                      "note": "Model download needed."}
                    elif missing_loras:
                        availability[engine["id"]] = {"available": False, "download_needed": None,
                                                      "note": "Missing LoRA: " + ", ".join(missing_loras)}
                    else:
                        availability[engine["id"]] = {"available": True, "download_needed": False if status else None}
        return availability

    def enhance_quality_catalog(self) -> dict[str, Any]:
        return enhance_presets.public_catalog(self._enhance_quality_availability())

    def enhance_quality(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Enhance quality: same-size cleanup via a preset engine."""
        name = str(payload.get("path") or "")
        revision = str(payload.get("revision") or "")
        preset = enhance_presets.find_preset(str(payload.get("preset") or "realistic"))
        engine = enhance_presets.find_engine(preset, str(payload.get("engine") or "") or None)
        try:
            strength = float(payload.get("strength", 100))
        except (TypeError, ValueError):
            raise ValueError("Strength must be a number.") from None
        if not 10 <= strength <= 100:
            raise ValueError("Strength must be between 10 and 100 percent.")
        path, kind = self._gallery_media(name, revision, allowed_kinds=("image",))
        info = {
            "preset": preset["id"], "preset_label": preset["label"],
            "engine": engine["id"], "engine_label": engine["label"],
            "strength": strength, "source": name,
        }
        if engine["kind"] == "restorer":
            processes = self.list_postprocesses().get("image") or []
            proc = enhance_presets.match_processor(processes, engine)
            if proc is None:
                raise ValueError(f"{engine['label']} processor is not enabled in WanGP.")
            parameters = {}
            for param in proc.get("parameters") or ():
                if param.get("name") == "multiplier":
                    parameters["multiplier"] = 1
            return self.postprocess(
                {"path": name, "revision": revision, "process_id": proc["id"], "parameters": parameters},
                enhance=info,
            )
        session = self._session()
        installed = list(session.list_loras(engine["model_type"]).get("loras") or [])
        loras = []
        for spec in engine.get("loras") or []:
            match = next((f for f in installed if spec["match"].casefold() in str(f).casefold()), None)
            if match is None:
                raise ValueError(f"Missing LoRA for {engine['label']}: {spec['match']}")
            loras.append({"file": match, "multiplier": spec.get("multiplier", 1.0)})
        return self.generate({
            "model_type": engine["model_type"],
            "task_name": "AI Edit",
            "prompt": preset["prompt"],
            "negative_prompt": preset.get("negative_prompt") or "",
            "attachments": {"image_refs": [name]},
            "edit_size": "source",
            "seed": -1,
            "batch_size": 1,
            "quality": "balanced",
            "loras": loras,
            "advanced_overrides": {"num_inference_steps": engine["steps"]} if engine.get("steps") else {},
            "_enhance": info,
        })

    def list_gallery_page(self, limit: int = 60, query: str = "", kind: str = "all") -> dict[str, Any]:
        out_root = self.outputs_dir()
        entries: list[tuple[float, int, int, Path, str]] = []
        for entry in out_root.iterdir():
            if entry.name in EXCLUDED_DIRS or entry.name.startswith(".") or re.match(r"studio(?:Tile|Outpaint|Sound|Dub|Pipe)_[0-9a-f]{32}", entry.name):
                continue
            if entry.is_file():
                entry_kind = _kind_from_suffix(entry)
                if entry_kind:
                    try:
                        stat = entry.stat()
                        entries.append((stat.st_mtime, stat.st_mtime_ns, stat.st_size, entry, entry_kind))
                    except OSError:
                        continue
        mesh_stems = {entry.stem for _, _, _, entry, entry_kind in entries if entry_kind == "3d"}
        if mesh_stems:
            entries = [
                item for item in entries
                if not (item[4] == "image" and item[3].suffix.lower() == ".png" and item[3].stem in mesh_stems)
            ]
        entries.sort(key=lambda item: item[0], reverse=True)
        total = len(entries)
        needle = str(query or "").strip().lower()
        kind_filter = str(kind or "all").strip().lower()
        eff_limit = max(1, min(int(limit), 1000))

        candidates = [entry for entry in entries if kind_filter == "all" or entry[4] == kind_filter]
        matched: list[tuple[float, int, int, Path, str, dict[str, Any], dict[str, Any]]] = []
        for mtime, mtime_ns, size, path, entry_kind in candidates:
            if not needle and len(matched) >= eff_limit:
                break
            try:
                stamp = media_settings_stamp(path)
                links = self._source_links(path)
                links_mtime_ns = links.stat().st_mtime_ns if links.is_file() else 0
            except OSError:
                continue
            if stamp[:2] != (mtime_ns, size):
                continue
            cache_key = (path, stamp, links_mtime_ns)
            with self._lock:
                cached = self._gallery_meta_cache.get(cache_key)
            if cached is not None:
                meta = dict(cached.get("meta") or {})
                cached_sources = dict(cached.get("sources") or {})
            else:
                meta = {}
                try:
                    raw = read_media_settings(str(path), entry_kind)
                    if isinstance(raw, dict):
                        meta = {
                            k: raw.get(k)
                            for k in ("prompt", "negative_prompt", "model_type", "resolution", "video_length", "seed", "num_inference_steps", "guidance_scale")
                            if raw.get(k) is not None
                        }
                except Exception:
                    meta = {}
                if entry_kind in ("image", "video", "audio", "3d"):
                    probed = self._probe_media_meta(path)
                    for k in ("dimensions", "duration_s", "fps", "frames", "codec", "audio_codec", "has_audio", "mesh_summary", "viewer_options"):
                        if k in probed:
                            meta[k] = probed[k]
                cached_sources = self._read_sources(path) if links_mtime_ns else {}
                with self._lock:
                    if len(self._gallery_meta_cache) >= 2000:
                        self._gallery_meta_cache.pop(next(iter(self._gallery_meta_cache)))
                    self._gallery_meta_cache[cache_key] = {"meta": dict(meta), "sources": dict(cached_sources)}
            if isinstance(cached_sources.get("soundtrack"), dict):
                meta.update(cached_sources["soundtrack"])
            if needle:
                pp_label = (cached_sources.get("postprocess") or {}).get("label") if isinstance(cached_sources.get("postprocess"), dict) else ""
                task_label = cached_sources.get("task") or cached_sources.get("edit_task") or pp_label or ""
                hay = f"{path.name} {meta.get('prompt') or ''} {meta.get('model_type') or ''} {task_label}".lower()
                if needle not in hay:
                    continue
            matched.append((mtime, mtime_ns, size, path, entry_kind, meta, cached_sources))

        filtered_total = len(matched) if needle else len(candidates)
        items: list[dict[str, Any]] = []
        for mtime, mtime_ns, size, path, entry_kind, meta, cached_sources in matched[:eff_limit]:
            rel = path.relative_to(out_root).as_posix()
            lineage = self._extract_lineage(path, cached_sources) if cached_sources else None
            if cached_sources.get("pipeline"):
                lineage = {"task": cached_sources.get("task"), "pipeline": True}
            extra_fields: dict[str, Any] = {
                k: meta.pop(k)
                for k in ("codec", "audio_codec", "has_audio", "mesh_summary", "viewer_options")
                if k in meta
            }
            if entry_kind == "3d":
                preview_file = path.with_suffix(".png")
                cameras_file = path.with_name(f"{path.stem}_cameras.json")
                extra_fields["preview_path"] = preview_file.relative_to(out_root).as_posix() if preview_file.is_file() else None
                extra_fields["has_cameras"] = cameras_file.is_file()
            items.append(
                {
                    "id": rel,
                    "name": path.name,
                    "path": rel,
                    "kind": entry_kind,
                    "size": size,
                    "revision": str(mtime_ns),
                    "mtime": mtime,
                    "dimensions": meta.pop("dimensions", None),
                    "duration_s": meta.pop("duration_s", None),
                    "fps": meta.pop("fps", None),
                    "frames": meta.pop("frames", None),
                    **extra_fields,
                    "lineage": lineage,
                    "settings": meta,
                }
            )
        return {
            "items": items,
            "total": total,
            "filtered_total": filtered_total,
            "has_more": len(items) < filtered_total,
            "limit": eff_limit,
        }

    def list_gallery(self, limit: int = 60) -> list[dict[str, Any]]:
        return self.list_gallery_page(limit=limit)["items"]

    def _build_padded_outpaint_inputs(
        self,
        source_path: Path,
        ratio: str,
        margins: str,
        resolution: str,
        *,
        temp_artifacts: list[Path] | None = None,
    ) -> tuple[str, str]:
        from PIL import Image, ImageFilter
        with _load_image(source_path) as src:
            out_w, out_h = map(int, resolution.split("x"))
            dst_x, dst_y, dst_w, dst_h = placement(src.size, ratio, margins, resolution)
            w, h = src.size
            rgb = src.convert("RGB")
            if (dst_w, dst_h) != (w, h):
                rgb = rgb.resize((dst_w, dst_h), Image.Resampling.LANCZOS)
            canvas = rgb.resize((out_w, out_h), Image.Resampling.BILINEAR).filter(ImageFilter.GaussianBlur(radius=24))
            canvas.paste(rgb, (dst_x, dst_y))

            mask = Image.new("L", (out_w, out_h), 255)
            mask.paste(Image.new("L", (dst_w, dst_h), 0), (dst_x, dst_y))

            stem = source_path.stem
            tag = uuid.uuid4().hex[:8]
            work_dir = self._work_dir()
            padded_out = work_dir / f"{tag}-{stem}-outpaint-base.png"
            mask_out = work_dir / f"{tag}-{stem}-outpaint-mask.png"
            canvas.save(padded_out, format="PNG")
            mask.save(mask_out, format="PNG")
            if temp_artifacts is not None:
                temp_artifacts.extend((padded_out, mask_out))
        return str(padded_out), str(mask_out)

    def crop_image(self, name: str, revision: str, x: int, y: int, width: int, height: int,
                   output_width: int | None = None, output_height: int | None = None,
                   rotate: int = 0, flip: bool = False) -> dict[str, Any]:
        from PIL import Image

        path, _ = self._gallery_media(name, revision, allowed_kinds=("image",))
        with _load_image(path) as img:
            if img.width < 16 or img.height < 16:
                raise ValueError("Image is too small to crop.")
            x0 = max(0, min(int(x), img.width - 16))
            y0 = max(0, min(int(y), img.height - 16))
            w = max(16, min(int(width), img.width - x0))
            h = max(16, min(int(height), img.height - y0))
            cropped = img.crop((x0, y0, x0 + w, y0 + h))
            if cropped.mode not in ("RGB", "RGBA", "L"):
                cropped = cropped.convert("RGBA" if "transparency" in cropped.info or "A" in cropped.getbands() else "RGB")
            if flip:
                cropped = cropped.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
            if rotate not in (0, 90, 180, 270):
                raise ValueError("Rotation must be a quarter turn.")
            if rotate:
                cropped = cropped.rotate(-rotate, expand=True)
            if output_width is not None or output_height is not None:
                ow = output_width if output_width is not None else max(1, round(cropped.width * output_height / cropped.height))
                oh = output_height if output_height is not None else max(1, round(cropped.height * output_width / cropped.width))
                if min(ow, oh) < 1 or ow * oh > MAX_IMAGE_PIXELS:
                    raise ValueError("Choose positive output dimensions up to 100 megapixels.")
                cropped = cropped.resize((ow, oh), Image.Resampling.LANCZOS)
            out = self.outputs_dir() / f"{path.stem[:90]}-crop-{uuid.uuid4().hex[:8]}.png"
            cropped.save(out, format="PNG")
        self._save_sources(out, {
            "task": "Crop & Resize", "image_guide": name,
            "crop_image": dict(path=name, revision=revision, x=x0, y=y0,
                               width=w, height=h,
                               rotate=rotate, flip=flip, output_width=cropped.width, output_height=cropped.height),
        })
        stat = out.stat()
        rel = out.relative_to(self.outputs_dir()).as_posix()
        self.publish({"type": "gallery", "image": out.name})
        return {
            "id": rel,
            "name": out.name,
            "path": rel,
            "kind": "image",
            "size": stat.st_size,
            "revision": str(stat.st_mtime_ns),
            "mtime": stat.st_mtime,
            "dimensions": f"{cropped.width}x{cropped.height}",
            "edit_source": name,
            "lineage": self._extract_lineage(out),
            "settings": {},
        }

    def _normalize_mask_image(self, raw_path: str, *, temp_artifacts: list[Path] | None = None) -> str:
        from PIL import Image

        path = Path(raw_path)
        if _kind_from_suffix(path) != "image":
            return raw_path
        with _load_image(path) as img:
            if img.mode in ("L", "1", "RGB") and _exif_orientation(path) == 1:
                return str(path)
            rgba = img.convert("RGBA")
            bg = Image.new("RGB", rgba.size, (0, 0, 0))
            bg.paste(rgba, mask=rgba.getchannel("A"))
            gray = bg.convert("L")
            out = self._work_dir() / f"{uuid.uuid4().hex[:8]}-{path.stem}-mask.png"
            gray.save(out, format="PNG")
            if temp_artifacts is not None:
                temp_artifacts.append(out)
        return str(out)
