"""Studio Pipelines. Native job inputs use the same preparation as the composer."""

import copy
import hashlib
import json
import re
import secrets
import shutil
import threading
import time
import uuid
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from .service import _kind_from_suffix, _lora_name


def prepare_step(service, node, payload, session):
    """Return resolved settings, result media kind, and optional postprocessor source."""
    if node["type"] in ("upscale", "interpolate"):
        path = service.resolve_safe_file(payload["media"])
        kind = _kind_from_suffix(path)
        if node["type"] == "interpolate":
            if kind != "video":
                raise ValueError("Frame Interpolation requires a video.")
            proc, params, value, extra, seed = service._processor_settings(path, kind, payload)
            if proc["type"] != "temporal_upsampling" or payload.get("secondary"):
                raise ValueError("Choose a frame interpolation method.")
            return dict(extra, temporal_upsampling=value, seed=seed), kind, path
        if kind not in ("image", "video"):
            raise ValueError("Upscale requires an image or video.")
        proc, params, value, extra, seed = service._processor_settings(path, kind, payload)
        if (
            proc["type"] != "spatial_upsampling"
            or proc.get("category") == "refiner"
            or float(params.get("multiplier", 2)) <= 1
            or payload.get("secondary")
        ):
            raise ValueError("Choose a spatial enlargement method.")
        return dict(extra, spatial_upsampling=value, seed=seed), kind, path
    if node["type"] == "grab_frame":
        path = service.resolve_safe_file(payload["media"])
        if _kind_from_suffix(path) != "video":
            raise ValueError("Grab Frame requires a video.")
        return (
            {
                "position": payload.get("position", "last"),
                "percent": float(payload.get("percent", 50)),
            },
            "image",
            path,
        )
    from .api import GenerateRequest

    request = GenerateRequest.model_validate(payload).model_dump()
    settings, _, kind = service._prepare_settings(session, request, write_temp_media=False)
    return service.single_task_settings(session, settings), kind, None


def submit_step(session, prepared, prefix, callbacks):
    settings, _, source = prepared
    if source:
        return session.submit_media_postprocessing(
            str(source), callbacks=callbacks, output_filename=prefix, **settings
        )
    return session.submit_task(dict(settings, output_filename=prefix), callbacks=callbacks)


POST_SUFFIX = r"_post(?:\([0-9]+\))?"


def discard_step(root, prefix):
    """Only a server-generated attempt prefix may own unpublished media and sidecars."""
    if re.fullmatch(r"studioPipe_[0-9a-f]{32}(?:" + POST_SUFFIX + r"|_tmp)?", prefix):
        for file in root.glob(prefix + ".*"):
            if file.is_file() and not file.is_symlink():
                file.unlink(missing_ok=True)


def extract_video_frame(service, video_path, dest_path, position="last", percent=50.0):
    """Extract a single frame (first / last / percent) from video_path to dest_path (PNG)."""
    if position not in ("first", "last", "percent"):
        raise ValueError("Choose first, last, or percent frame position.")
    pct = max(0.0, min(100.0, float(percent)))
    try:
        import av

        with av.open(str(video_path)) as container:
            stream = next((s for s in container.streams.video), None)
            if stream is None:
                raise ValueError("Video has no readable video stream.")
            chosen = None
            if position == "first":
                for frame in container.decode(stream):
                    chosen = frame
                    break
            elif position == "last":
                for frame in container.decode(stream):
                    chosen = frame
            else:
                duration_s = float(stream.duration * stream.time_base) if stream.duration and stream.time_base else (
                    float(container.duration) / 1_000_000.0 if container.duration else 0.0
                )
                target_t = duration_s * (pct / 100.0)
                if target_t > 0 and stream.time_base:
                    container.seek(int(target_t / float(stream.time_base)), stream=stream, backward=True, any_frame=False)
                for frame in container.decode(stream):
                    chosen = frame
                    if target_t <= 0 or (frame.time is not None and frame.time >= target_t):
                        break
                if chosen is None:
                    container.seek(0)
                    for frame in container.decode(stream):
                        chosen = frame
            if chosen is None:
                raise ValueError("Could not decode a frame from this video.")
            chosen.to_image().save(dest_path, format="PNG")
            return
    except Exception:
        ffmpeg = service._ffmpeg_bin()
        if position == "last":
            args = [ffmpeg, "-nostdin", "-y", "-v", "error", "-sseof", "-1", "-i", str(video_path),
                    "-map", "0:V:0", "-an", "-fps_mode", "passthrough", "-update", "1", str(dest_path)]
        elif position == "first":
            args = [ffmpeg, "-nostdin", "-y", "-v", "error", "-i", str(video_path),
                    "-map", "0:V:0", "-an", "-frames:v", "1", str(dest_path)]
        else:
            meta = service._probe_media_meta(video_path)
            target_t = max(0.0, float(meta.get("duration_s") or 0.0) * (pct / 100.0))
            args = [ffmpeg, "-nostdin", "-y", "-v", "error", "-ss", f"{target_t:.3f}", "-i", str(video_path),
                    "-map", "0:V:0", "-an", "-frames:v", "1", str(dest_path)]
        res = service._run_ffmpeg(args, 120)
        if res.returncode != 0 or not dest_path.is_file() or not dest_path.stat().st_size:
            raise ValueError("Could not extract the requested frame from this video.")


TASKS = {
    "t2i": "Text to image",
    "i2i": "Image to image",
    "ai_edit": "AI Edit",
    "remove_bg": "Remove Background",
    "char_swap": "Character Swap",
    "style_transfer": "Style Transfer",
    "ai_upscale": "AI Upscale",
    "outpaint": "Outpaint",
    "t2v": "Text to video",
    "i2v": "Animate an image",
    "upscale": "Standard Upscale",
    "interpolate": "Frame Interpolation",
    "soundtrack": "Create audio for video",
    "grab_frame": "Grab Frame",
    "enhance_prompt": "Enhance prompt",
}
MAX_NESTING_DEPTH = 4
VALUES = ("text", "image", "size", "seed", "choice", "number", "toggle")
BYPASSABLE_NODES = ("upscale", "interpolate", "ai_upscale", "soundtrack", "outpaint", "remove_bg", "enhance_prompt")
PORT_TYPE_FOR_NODE = {"choice": "text"}
IDENT = re.compile(r"[a-zA-Z0-9_-]{1,64}")
PORTS = {"prompt": "text", "negative_prompt": "text", "size": "size", "seed": "seed"}


def check(ok, message):
    if not ok:
        raise ValueError(message)


def identifier(key):
    check(
        isinstance(key, str) and IDENT.fullmatch(key) and key not in ("__proto__", "constructor", "prototype"),
        "Invalid pipeline identifier.",
    )
    return key


def graph_order(graph, draft=False, target=None):
    """Resolve only output dependencies. Links map destination port to a stable node ID."""
    identifier(graph["id"])
    check(0 < len(str(graph["name"]).strip()) <= 120, "Name your pipeline.")
    nodes = graph["nodes"]
    check(isinstance(nodes, list) and len(nodes) <= 100, "Use up to 100 nodes.")
    index = {identifier(n["id"]): n for n in nodes}
    check(len(index) == len(nodes), "Duplicate node identifier.")
    outputs = []
    for n in nodes:
        t = n["type"]
        check(
            isinstance(n.get("label", ""), str) and type(n.get("refs", 0)) is int and 0 <= n.get("refs", 0) <= 32,
            "Invalid node label or reference count.",
        )
        check(
            t in TASKS
            or t in ("combine", "out.image", "out.video", "pipeline")
            or t in [prefix + k for prefix in ("input.", "fixed.") for k in VALUES],
            "Invalid node type.",
        )
        if t.startswith("out."):
            outputs.append(n)
        check(
            isinstance(n.get("links", {}), dict) and isinstance(n.get("local", {}), dict), "Invalid node settings."
        )
        for source in n.get("links", {}).values():
            check(identifier(source) in index, "Missing node.")
        if t == "combine":
            parts = n["local"].get("parts")
            check(
                isinstance(parts, list) and 1 <= len(parts) <= 32 and all(isinstance(p, str) for p in parts),
                "Choose one to 32 text parts.",
            )
        if t in ("upscale", "interpolate"):
            check(not n.get("local", {}).get("secondary"), "Combined processing is not supported.")
        if t in ("input.choice", "fixed.choice"):
            choices = n.get("local", {}).get("choices", [])
            check(
                isinstance(choices, list) and 1 <= len(choices) <= 50 and all(isinstance(c, str) and c for c in choices),
                f"{n.get('label') or t} — add 1 to 50 non-empty choices.",
            )
            val = n.get("local", {}).get("value")
            check(val in (None, "") or val in choices, f"{n.get('label') or t} — default must be one of the choices.")
        if t in ("input.number", "fixed.number"):
            lo = float(n.get("local", {}).get("min", 0))
            hi = float(n.get("local", {}).get("max", 100))
            check(lo < hi, f"{n.get('label') or t} — max must be greater than min.")
            val = n.get("local", {}).get("value")
            if val is not None:
                check(lo <= float(val) <= hi, f"{n.get('label') or t} — value must be between {lo} and {hi}.")
    # Incomplete drafts are fine, cyclic drafts would also break canvas traversal.
    visiting, seen = set(), set()

    def acyclic(key):
        if key in seen:
            return
        check(key not in visiting, "Circular connection. Remove the last link.")
        visiting.add(key)
        for child in index[key].get("links", {}).values():
            acyclic(child)
        visiting.remove(key)
        seen.add(key)

    for key in index:
        acyclic(key)
    if draft:
        return []
    check(target or len(outputs) == 1, "Connect one Image Output or Video Output.")
    kinds, ordered = {}, []

    def visit(key):
        check(key in index, "A connected node is missing.")
        if key in kinds:
            return kinds[key]
        n = index[key]
        t, links, local = n["type"], n.get("links", {}), n.get("local", {})
        label = n.get("label") or t
        ports = {}
        raw_kind = t.split(".")[-1]
        kind = PORT_TYPE_FOR_NODE.get(raw_kind, raw_kind)
        if t in TASKS:
            if t == "upscale":
                ports["media"] = "media"
                check(local.get("process_id"), f"{label} — choose an enlargement method.")
                check("media" in links, f"{label} — connect media.")
            elif t == "interpolate":
                kind = "video"
                ports["media"] = "video"
                check(local.get("process_id"), f"{label} — choose a frame interpolation method.")
                check("media" in links, f"{label} — connect a video.")
            elif t == "grab_frame":
                kind = "image"
                ports["media"] = "video"
                pos = local.get("position", "last")
                check(pos in ("first", "last", "percent"), "Choose first, last, or percent frame position.")
                if pos == "percent":
                    pct = float(local.get("percent", 50))
                    check(0 <= pct <= 100, "Frame percent must be between 0 and 100.")
                check("media" in links, f"{label} — connect a video.")
            elif t == "enhance_prompt":
                kind = "text"
                ports = {"prompt": "text"}
                check(local.get("mode", "image") in ("image", "video"), "Choose image or video prompt mode.")
                check("prompt" in links or str(local.get("prompt") or "").strip(), f"{label} — enter a prompt to enhance.")
            elif t == "soundtrack":
                kind = "video"
                ports = {"media": "video", "prompt": "text", "negative_prompt": "text", "seed": "seed"}
                check(local.get("model_type"), f"{label} — choose a soundtrack model.")
                check(local.get("soundtrack_mode", "replace") in ("auto", "mix", "replace"), "Choose a soundtrack mode.")
                vol = float(local.get("soundtrack_volume", 35))
                check(0 <= vol <= 100, "Soundtrack volume must be between 0 and 100.")
                check("media" in links, f"{label} — connect a video.")
            elif t == "outpaint":
                ports = {"media": "media", "prompt": "text", "negative_prompt": "text", "seed": "seed"}
                check(local.get("model_type"), f"{label} — choose an outpaint model.")
                check(local.get("video_outpaint_mode", "ratio") in ("ratio", "margins"), "Choose ratio or margins outpaint mode.")
                if local.get("video_outpaint_mode", "ratio") == "ratio":
                    check(local.get("video_outpaint_ratio", "16:9") in ("16:9", "9:16", "1:1", "4:3", "2.39:1"), "Choose a target aspect ratio.")
                check("media" in links, f"{label} — connect an image or video.")
            elif t == "remove_bg":
                kind = "image"
                ports = {"image_guide": "image", "seed": "seed"}
                check(local.get("model_type"), f"{label} — choose a compatible model.")
                check("image_guide" in links or local.get("image_guide"), f"{label} — connect a source image.")
            elif t in ("char_swap", "style_transfer"):
                kind = "image"
                ports = {"image_guide": "image", "ref0": "image", "prompt": "text", "seed": "seed"}
                check(local.get("model_type"), f"{label} — choose a compatible model.")
                check("image_guide" in links or local.get("image_guide"), f"{label} — connect a source image.")
                check("ref0" in links, f"{label} — connect the second reference image.")
                if t == "char_swap":
                    check("prompt" in links or str(local.get("prompt") or "").strip(), f"{label} — describe who to replace.")
            elif t == "ai_upscale":
                kind = "image"
                ports = {"image_guide": "image", "seed": "seed"}
                check(local.get("model_type"), f"{label} — choose a compatible model.")
                check("image_guide" in links or local.get("image_guide"), f"{label} — connect a source image.")
                check(local.get("upscale_detail", "balanced") in ("faithful", "balanced", "creative"), "Choose an AI Upscale detail preset.")
                check(float(local.get("upscale_scale", 2)) in (1.5, 2, 4), "Choose a supported AI Upscale scale (1.5, 2, or 4).")
            else:
                kind = "video" if t.endswith("v") else "image"
                ports.update(PORTS)
                if t in ("t2v", "i2v"):
                    ports["duration_s"] = "number"
                if t == "i2i":
                    ports["denoising_strength"] = "number"
                check(local.get("model_type"), f"{label} — choose a compatible model.")
                if t == "ai_edit":
                    ports.pop("size")
                    check(local.get("edit_size", "source") in ("source", "model"), "Choose an AI Edit canvas.")
                    check("prompt" in links or str(local.get("prompt") or "").strip(), "AI Edit — describe the change.")
                    refs = n.get("refs", 0)
                    check(isinstance(refs, int) and not isinstance(refs, bool) and 0 <= refs <= 32, "Invalid AI Edit reference count.")
                    for i in range(refs):
                        ports[f"ref{i}"] = "image"
                        check(f"ref{i}" in links, f"AI Edit — connect or remove reference {i+1}.")
                if t in ("ai_edit", "i2i", "i2v"):
                    slot = "image_start" if t == "i2v" else "image_guide"
                    ports[slot] = "image"
                    if t == "i2v":
                        ports["image_end"] = "image"
                    for port in links:
                        if t != "ai_edit" and re.fullmatch(r"ref[0-9]{1,3}", port):
                            ports[port] = "image"
                    check(slot in links or local.get(slot), f"{label} — connect a source image.")
            if t in BYPASSABLE_NODES:
                ports["enabled"] = "toggle"
        elif t == "combine":
            kind = "text"
            ports = {f"part{i}": "text" for i in range(len(local["parts"]))}
        elif t == "pipeline":
            raise ValueError("Sub-pipeline nodes must be expanded before execution.")
        elif t.startswith("out."):
            ports["media"] = kind
            check(
                links.get("media") in index and index[links["media"]]["type"] in TASKS,
                "Connect a processing step to the output.",
            )
        for port, src in links.items():
            check(port in ports, f"{label} — unsupported connection {port}.")
            source = visit(src)
            if ports[port] == "media":
                check(source in ("image", "video"), "Upscale requires image or video.")
                kind = source
            else:
                check(source == ports[port], f"{label} — {port} needs {ports[port]}.")
        kinds[key] = kind
        ordered.append(n)
        return kind

    visit(target or outputs[0]["id"])
    return ordered


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str, ensure_ascii=False).encode()).hexdigest()


class ConflictError(ValueError):
    """Raised when a draft save conflicts with a newer server revision."""

    def __init__(self, message, payload=None):
        super().__init__(message)
        self.payload = payload or {}


def step_sig_parts(node_type, payload, settings=None, weight_revs=None, file_fps=None, model=None):
    """Build compact per-category digests to explain why a step actually reran."""
    model = model or {}
    settings = settings or {}
    parts = {
        "model": digest([payload.get("model_type"), payload.get("process_id"), model.get("availability"), model.get("base_model_type")]),
        "prompt": digest([payload.get("prompt"), payload.get("negative_prompt"), payload.get("instruction")]),
        "seed": digest(payload.get("seed")),
        "files": digest(file_fps or []),
        "weights": digest(weight_revs if weight_revs is not None else []),
        "size": digest([payload.get("aspect"), payload.get("resolution_tier"), payload.get("image_framing"), payload.get("edit_size"), payload.get("upscale_scale")]),
    }
    other_payload = {
        k: v for k, v in payload.items()
        if k not in ("model_type", "process_id", "prompt", "negative_prompt", "instruction", "seed", "aspect", "resolution_tier", "image_framing", "edit_size", "upscale_scale", "attachments", "media")
    }
    parts["settings"] = digest([node_type, other_payload, settings])
    return parts


def explain_step_rerun(previous, current_parts, *, force=False, retry=False, file_valid=True):
    """Explain the actual runtime reason a step ran instead of reusing cache."""
    if force:
        return "Forced regenerate", ["forced"]
    if retry:
        return "Retried after failure", ["retry"]
    if not previous:
        return "No previous result", []
    if not file_valid:
        return "Previous result file missing or changed", ["cache_file"]
    prev_parts = previous.get("sig_parts")
    if isinstance(prev_parts, dict) and isinstance(current_parts, dict):
        labels = {
            "prompt": "prompt",
            "model": "model",
            "seed": "seed",
            "files": "input media",
            "size": "size",
            "weights": "weights",
            "settings": "settings",
        }
        changed = [k for k in ("prompt", "model", "files", "seed", "size", "settings", "weights") if prev_parts.get(k) != current_parts.get(k)]
        if changed:
            human = ", ".join(labels.get(k, k) for k in changed[:4])
            if len(changed) > 4:
                human += f" +{len(changed) - 4} more"
            return f"Changed: {human}", changed
    return "Inputs or settings changed", []


def fingerprint(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def weight_revisions(session, settings):
    """Use native file selection and stat the selected weights, never hash entire checkpoints."""
    if not settings.get("model_type"):
        return []
    if hasattr(type(session), "_ensure_session"):
        session = session._ensure_session()
    if not hasattr(type(session), "_ensure_runtime"):
        return []
    from shared import model_dropdowns

    model = settings["model_type"]
    try:
        host = session._ensure_runtime().module
        deps = host._get_dropdown_deps()
        files = model_dropdowns.get_expected_core_file_entries_for_status(deps, model)
        files += model_dropdowns.get_expected_secondary_file_entries_for_status(deps, model)
        paths = [
            f.get("path") or deps.get_local_model_filename(f["filename"], extra_paths=f.get("extra_paths"))
            for f in files
        ]
        paths.extend(
            deps.get_lora_local_path(deps.get_lora_dir(model), name)
            for name in settings.get("activated_loras") or []
        )
        revisions = []
        for path in paths:
            if path:
                stat = Path(path).stat()
                revisions.append((str(path), stat.st_size, stat.st_mtime_ns))
        return revisions
    except (AttributeError, TypeError, ValueError, OSError, KeyError):
        # A failed lookup cannot establish equivalence.
        return uuid.uuid4().hex


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix("." + uuid.uuid4().hex + ".tmp")
    try:
        tmp.write_text(json.dumps(data, allow_nan=False), encoding="utf-8")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def child_inputs_and_output(child_graph):
    """Return (ordered reachable input nodes, output kind 'image'|'video', output media source id)."""
    nodes = {n["id"]: n for n in child_graph.get("nodes", [])}
    out = next((n for n in child_graph.get("nodes", []) if n.get("type", "").startswith("out.")), None)
    check(out and out.get("links", {}).get("media") in nodes, "Sub-pipeline has no valid output.")
    seen = set()

    def walk(nid):
        if nid in seen or nid not in nodes:
            return
        seen.add(nid)
        for src in (nodes[nid].get("links") or {}).values():
            walk(src)

    walk(out["id"])
    inputs = [n for n in child_graph.get("nodes", []) if n["id"] in seen and n.get("type", "").startswith("input.")]
    return inputs, out["type"].split(".")[1], out["links"]["media"]


def expand_graph(graph, library_map, stack=None, depth=0, groups=None, targets=None):
    """Flatten nested type=='pipeline' nodes into a standard flat graph with namespaced IDs."""
    check(depth <= MAX_NESTING_DEPTH, f"Sub-pipeline nesting exceeds the maximum depth of {MAX_NESTING_DEPTH}.")
    if not any(n.get("type") == "pipeline" for n in graph.get("nodes", [])):
        return graph
    active_stack = set(stack or (graph["id"],))
    flat_nodes = []
    rewire = {}

    def ns_id(parent_nid, child_nid):
        raw = f"{parent_nid}__{child_nid}"
        return raw if len(raw) <= 64 and IDENT.fullmatch(raw) else "s_" + hashlib.sha256(raw.encode()).hexdigest()[:24]

    for n in graph["nodes"]:
        if n.get("type") != "pipeline":
            flat_nodes.append(copy.deepcopy(n))
            continue
        cid = (n.get("local") or {}).get("pipeline_id")
        check(cid and isinstance(cid, str), f"{n.get('label') or 'Sub-pipeline'} — choose a published pipeline.")
        check(cid not in active_stack, "Circular sub-pipeline reference detected.")
        rec = library_map.get(cid)
        child = (rec or {}).get("published")
        check(child, f"{n.get('label') or 'Sub-pipeline'} — referenced pipeline is missing or unpublished.")
        pinned = n["local"].get("child_revision")
        check(not pinned or pinned == rec.get("revision"),
              f"{n.get('label') or 'Sub-pipeline'} changed. Review and update it in the Inspector.")
        expanded_child = expand_graph(child, library_map, active_stack | {cid}, depth + 1)
        check(len(flat_nodes) + len(expanded_child["nodes"]) <= 101, "Use up to 100 expanded nodes.")
        inputs, _, out_media = child_inputs_and_output(expanded_child)
        parent_links = n.get("links") or {}
        parent_local = n.get("local") or {}
        child_input_map = {}
        for inp in inputs:
            port = f"in_{inp['id']}"
            if port in parent_links:
                child_input_map[inp["id"]] = parent_links[port]
            else:
                raw_type = inp["type"].split(".")[1]
                local_copy = copy.deepcopy(inp.get("local") or {})
                if port in parent_local and parent_local[port] not in (None, ""):
                    local_copy["value"] = copy.deepcopy(parent_local[port])
                new_id = ns_id(n["id"], inp["id"])
                flat_nodes.append({
                    "id": new_id,
                    "type": f"fixed.{raw_type}",
                    "label": inp.get("label") or port,
                    "x": n.get("x", 0),
                    "y": n.get("y", 0),
                    "local": local_copy,
                    "links": {},
                    "required": bool(inp.get("required")),
                })
                child_input_map[inp["id"]] = new_id
        for cn in expanded_child["nodes"]:
            if cn.get("type", "").startswith("out.") or cn["id"] in child_input_map:
                continue
            new_cn = copy.deepcopy(cn)
            new_cn["id"] = ns_id(n["id"], cn["id"])
            new_cn["links"] = {
                p: child_input_map[src] if src in child_input_map else ns_id(n["id"], src)
                for p, src in (cn.get("links") or {}).items()
            }
            flat_nodes.append(new_cn)
            if groups is not None and cn["type"] in TASKS:
                groups[new_cn["id"]] = n["id"]
        rewire[n["id"]] = child_input_map[out_media] if out_media in child_input_map else ns_id(n["id"], out_media)

    if targets is not None:
        targets.update(rewire)
    for fn in flat_nodes:
        if fn.get("links"):
            fn["links"] = {p: rewire.get(src, src) for p, src in fn["links"].items()}
    result = copy.deepcopy(graph)
    result["nodes"] = flat_nodes
    return result


def collect_subpipelines(graph, library_map, found=None, stack=None):
    """Collect cleaned published graphs for all nested sub-pipelines referenced by graph."""
    found = found if found is not None else {}
    active = set(stack or (graph["id"],))
    for n in graph.get("nodes", []):
        if n.get("type") != "pipeline":
            continue
        cid = (n.get("local") or {}).get("pipeline_id")
        if not cid or cid in found or cid in active:
            continue
        child = (library_map.get(cid) or {}).get("published")
        check(child, "Publish referenced children before exporting.")
        pinned = n.get("local", {}).get("child_revision")
        check(not pinned or pinned == library_map[cid].get("revision"),
              "Review updated child versions before exporting.")
        cleaned, _ = strip_graph_paths(child, {k: v.get("published") for k,v in library_map.items()})
        found[cid] = cleaned
        collect_subpipelines(child, library_map, found, active | {cid})
    return found


def image_fields(node, children):
    if node["type"] in ("fixed.image", "input.image"):
        return ["value"]
    if node["type"] == "pipeline":
        child = children.get(node.get("local", {}).get("pipeline_id")) or {}
        return ["in_" + n["id"] for n in child.get("nodes", []) if n["type"] == "input.image"]
    return ["image_start", "image_guide", "image_end"]


def strip_graph_paths(graph, children=None):
    """Strip host/outputs file references so exported pipeline JSON is portable."""
    cleaned = copy.deepcopy(graph)
    stripped = int(bool(cleaned.pop("cover", None)))
    for node in cleaned.get("nodes", []):
        local = node.get("local") or {}
        fields = image_fields(node, children or {})
        if node["type"] == "pipeline":
            local.pop("child_revision", None)
            child = (children or {}).get(local.get("pipeline_id")) or {}
            known = {"in_" + n["id"] for n in child.get("nodes", []) if n["type"].startswith("input.")}
            fields.extend(k for k in local if k.startswith("in_") and k not in known)
        for field in fields:
            if local.get(field):
                local[field] = ""
                stripped += 1
    return cleaned, stripped


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


class Pipelines:
    def __init__(self, service):
        self.service = service
        self.lock = threading.RLock()
        self.running = set()
        self.failed = {}

    @property
    def folder(self):
        return self.service.outputs_dir() / ".studio-pipelines"

    def library(self):
        with self.lock:
            return [read_json(p) for p in self.folder.glob("*.json") if not p.is_symlink()]

    def dependents_of(self, pid):
        """Return saved pipelines whose draft or published graph references pid."""
        found = []
        for parent in self.library():
            if parent.get("id") == pid:
                continue
            branches = []
            for branch in ("draft", "published"):
                for item in (parent.get(branch) or {}).get("nodes", []):
                    if item.get("type") == "pipeline" and (item.get("local") or {}).get("pipeline_id") == pid:
                        branches.append(branch)
                        break
            if branches:
                name = (parent.get("draft") or parent.get("published") or {}).get("name") or parent.get("id")
                found.append({"id": parent["id"], "name": name, "branches": branches})
        return found

    def command(self, data):
        with self.lock:
            action = data["action"]
            if action == "save_intermediate":
                job_id = str(data.get("job_id") or data.get("job") or "")
                step_id = str(data.get("step_id") or data.get("step") or "")
                check(bool(re.fullmatch(r"[0-9a-f]{32}", job_id)), "Invalid job identifier.")
                check(bool(step_id), "Choose a completed step.")
                with self.service._lock:
                    job = self.service._jobs.get(job_id)
                    check(job and job.get("pipeline_id"), "Pipeline job not found.")
                    step_info = (job.get("pipeline_steps") or {}).get(step_id)
                    check(isinstance(step_info, dict) and step_info.get("path"), "Step has no saved media result.")
                    check(step_info.get("state") in ("Completed", "Reused", "Skipped"), "Step result is not ready to save.")
                    rel_path = step_info["path"]
                    step_label = (job.get("pipeline_labels") or {}).get(step_id) or step_id
                    pipeline_id = job["pipeline_id"]
                    pipeline_name = job.get("model_name") or "Pipeline"
                source = self.service.resolve_safe_file(rel_path)
                root = self.service.outputs_dir().resolve()
                check(source.is_file() and not source.is_symlink(), "Intermediate result is no longer available.")
                check(root in source.resolve().parents, "Intermediate result is outside the outputs folder.")
                kind = _kind_from_suffix(source)
                check(kind in ("image", "video"), "Only image and video results can be saved to History.")
                dest = root / ("PipelineStep_" + uuid.uuid4().hex + source.suffix)
                temp = root / ("." + dest.name)
                try:
                    shutil.copyfile(source, temp)
                    for sidecar in (source.with_suffix(".json"), Path(str(source) + ".json")):
                        if sidecar.is_file() and not sidecar.is_symlink():
                            shutil.copyfile(sidecar, root / sidecar.name.replace(source.stem, dest.stem))
                    temp.replace(dest)
                    snapshot_path = self.folder / "runs" / (job_id + ".json")
                    meta = {
                        "task": f"{pipeline_name} · {step_label}",
                        "pipeline_intermediate": {
                            "job_id": job_id,
                            "pipeline_id": pipeline_id,
                            "step_id": step_id,
                            "step_label": step_label,
                        },
                    }
                    if snapshot_path.is_file() and not snapshot_path.is_symlink():
                        meta["pipeline_snapshot"] = job_id
                    self.service._save_sources(dest, meta)
                finally:
                    temp.unlink(missing_ok=True)
                self.service.publish({"type": "gallery", "image": dest.name})
                return {"path": dest.name, "name": dest.name, "kind": kind}
            if action == "retry":
                run = self.failed.get(data["job"])
                check(run, "Retry unavailable. Start a new run.")
                return self.start(run, retry=True)
            if action == "import":
                envelope = data.get("envelope") or data
                check(
                    envelope.get("format") == "wangp-studio-pipeline" and isinstance(envelope.get("graph"), dict),
                    "Not a valid Studio pipeline JSON file.",
                )
                bundled = envelope.get("subpipelines") or {}
                check(isinstance(bundled, dict) and len(bundled) <= 100, "Invalid sub-pipeline bundle.")
                mapping = {key: "p_" + uuid.uuid4().hex[:12] for key in bundled}
                pending = {}
                stripped = 0

                def prepare_import(raw, new_id, ancestors):
                    nonlocal stripped
                    check(isinstance(raw, dict), "Invalid pipeline draft.")
                    graph_order(raw, draft=True)
                    draft, count = strip_graph_paths(raw, bundled)
                    stripped += count
                    draft["id"] = new_id
                    for node in draft["nodes"]:
                        if node["type"] != "pipeline":
                            continue
                        ref = node["local"]["pipeline_id"]
                        check(ref in mapping, "Missing bundled sub-pipeline.")
                        check(ref not in ancestors, "Circular sub-pipeline reference detected.")
                        check(len(ancestors) < MAX_NESTING_DEPTH, "Too many nested pipelines.")
                        if ref not in pending:
                            pending[ref] = prepare_import(bundled[ref], mapping[ref], ancestors | {ref})
                        node["local"]["pipeline_id"] = mapping[ref]
                    return draft

                imported = prepare_import(envelope["graph"], "p_" + uuid.uuid4().hex[:12], set())
                check(len(pending) == len(mapping), "Bundle contains unrelated pipelines.")
                catalog = self.service.list_catalog()["models"]
                by_id = {m["model_type"]: m for m in catalog}
                missing, suggestions = [], {}
                for node in imported.get("nodes", []):
                    t = node.get("type", "")
                    mt = (node.get("local") or {}).get("model_type")
                    if not mt:
                        continue
                    m = by_id.get(mt)
                    if not m or m.get("availability", {}).get("status") not in ("available",):
                        if mt not in missing:
                            missing.append(mt)
                        cap = {
                            "i2v": "start_frame", "i2i": "image_edit", "ai_edit": "ai_edit",
                            "remove_bg": "matting", "char_swap": "character_swap",
                            "style_transfer": "style_transfer", "ai_upscale": "ai_upscale",
                            "soundtrack": "soundtrack",
                        }.get(t, "text")
                        want = "video" if t.endswith("v") else "audio" if t == "soundtrack" else "image"
                        alt = next(
                            (
                                c["model_type"] for c in catalog
                                if c.get("availability", {}).get("status") == "available"
                                and c.get("media_type") == want
                                and c.get("capabilities", {}).get(cap)
                            ),
                            None,
                        )
                        if alt:
                            suggestions[mt] = alt
                created = []
                try:
                    for draft in [*pending.values(), imported]:
                        path = self.folder / (draft["id"] + ".json")
                        check(not path.exists(), "Draft identifier already exists.")
                        write_json(path, dict(id=draft["id"], draft=draft, enabled=False))
                        created.append(path)
                except Exception:
                    for path in created:
                        path.unlink(missing_ok=True)
                    raise
                return {
                    "children": len(pending),
                    "graph": imported,
                    "missing_models": missing,
                    "remapped_suggestions": suggestions,
                    "stripped_paths": stripped,
                }
            graph = data.get("graph") or {}
            pid = identifier(graph.get("id") or data.get("id"))
            path = self.folder / (pid + ".json")
            record = read_json(path)
            if action in ("save", "publish"):
                graph_order(graph, draft=True)
                has_expected_rev = "expected_draft_rev" in data
                expected_rev = data.get("expected_draft_rev") or None
                expected_exists = bool(data.get("expected_exists"))
                if has_expected_rev or expected_exists:
                    server_rev = record.get("draft_rev") or None
                    if not record:
                        if expected_rev or expected_exists:
                            raise ConflictError(
                                "This draft was deleted elsewhere. Choose whether to reload the library or overwrite it.",
                                {
                                    "deleted": True,
                                    "server_draft": None,
                                    "server_draft_rev": None,
                                    "server_updated_at": None,
                                },
                            )
                    elif expected_rev != server_rev:
                        raise ConflictError(
                            "This draft was updated elsewhere. Choose whether to load the server copy or overwrite it.",
                            {
                                "deleted": False,
                                "server_draft": record.get("draft"),
                                "server_draft_rev": server_rev,
                                "server_updated_at": record.get("updated_at"),
                            },
                        )
                    elif not expected_exists and not expected_rev:
                        raise ConflictError(
                            "A draft with this ID already exists. Choose whether to load the server copy or overwrite it.",
                            {
                                "deleted": False,
                                "server_draft": record.get("draft"),
                                "server_draft_rev": server_rev,
                                "server_updated_at": record.get("updated_at"),
                            },
                        )
                self.keep_images(graph)
                now = time.time()
                record.update(id=pid, draft=graph, draft_rev=uuid.uuid4().hex, updated_at=now)
                if action == "publish":
                    self.validate(graph)
                    # Record the old child version in parents made before revision tracking.
                    if record.get("revision"):
                        for parent in self.library():
                            changed = False
                            for branch in ("published", "draft"):
                                for item in (parent.get(branch) or {}).get("nodes", []):
                                    local = item.get("local", {})
                                    if (item["type"] == "pipeline" and local.get("pipeline_id") == pid
                                            and not local.get("child_revision")):
                                        local["child_revision"] = record["revision"]
                                        changed = True
                            if changed:
                                write_json(self.folder / (identifier(parent["id"]) + ".json"), parent)
                    record.update(published=graph, enabled=True, revision=uuid.uuid4().hex, published_at=now)
                write_json(path, record)
                if pid not in self.running:
                    self.prune(pid, record)
                return record
            if action == "favorite":
                check(bool(record), "Save this pipeline first.")
                if "favorite" in data:
                    record["favorite"] = bool(data["favorite"])
                else:
                    record["favorite"] = not bool(record.get("favorite"))
                write_json(path, record)
                return record
            if action == "toggle":
                check(record.get("published"), "Publish first.")
                record["enabled"] = not record.get("enabled")
                write_json(path, record)
                return record
            if action == "export":
                source = data.get("graph") or record.get("published") or record.get("draft")
                check(isinstance(source, dict) and isinstance(source.get("nodes"), list), "Pipeline not found.")
                lib_map = {r["id"]: r for r in self.library()}
                cleaned, stripped = strip_graph_paths(source, {k: v.get("published") for k,v in lib_map.items()})
                subs = collect_subpipelines(source, lib_map)
                out = {
                    "format": "wangp-studio-pipeline",
                    "version": 1,
                    "graph": cleaned,
                    "stripped_paths": stripped,
                }
                if subs:
                    out["subpipelines"] = subs
                return out
            if action == "discard_draft":
                check(pid not in self.running, "Wait for the current run to finish.")
                check(bool(record), "Pipeline not found.")
                check(bool(record.get("published")), "No published revision to restore.")
                has_expected_rev = "expected_draft_rev" in data
                expected_rev = data.get("expected_draft_rev") or None
                server_rev = record.get("draft_rev") or None
                if has_expected_rev and expected_rev != server_rev:
                    raise ConflictError(
                        "This draft was updated elsewhere. Reload the library before discarding changes.",
                        {
                            "deleted": False,
                            "server_draft": record.get("draft"),
                            "server_draft_rev": server_rev,
                            "server_updated_at": record.get("updated_at"),
                        },
                    )
                record["draft"] = copy.deepcopy(record["published"])
                record["draft_rev"] = uuid.uuid4().hex
                record["updated_at"] = time.time()
                write_json(path, record)
                self.prune(pid, record)
                return record
            if action == "delete_draft":
                check(pid not in self.running, "Wait for the current run to finish.")
                if not record:
                    raise ConflictError(
                        "This draft was already deleted elsewhere.",
                        {"deleted": True, "server_draft": None, "server_draft_rev": None, "server_updated_at": None},
                    )
                if record.get("published"):
                    raise ConflictError(
                        "This draft has been published elsewhere and cannot be deleted as a draft. Refresh the library to manage the published pipeline.",
                        {
                            "deleted": False,
                            "published": True,
                            "server_draft": record.get("draft"),
                            "server_draft_rev": record.get("draft_rev") or None,
                            "server_revision": record.get("revision") or None,
                            "server_updated_at": record.get("updated_at"),
                        },
                    )
                check("expected_draft_rev" in data, "Refresh the library and retry deleting this draft.")
                expected_rev = data.get("expected_draft_rev") or None
                server_rev = record.get("draft_rev") or None
                if expected_rev != server_rev:
                    raise ConflictError(
                        "This draft was updated elsewhere. Refresh the library before deleting it.",
                        {
                            "deleted": False,
                            "server_draft": record.get("draft"),
                            "server_draft_rev": server_rev,
                            "server_updated_at": record.get("updated_at"),
                        },
                    )
                dependents = self.dependents_of(pid)
                if dependents:
                    dep_ids = {d["id"] for d in dependents}
                    raw_confirmed = data.get("confirmed_dependent_ids")
                    confirmed_ids = {x for x in raw_confirmed if isinstance(x, str)} if isinstance(raw_confirmed, list) else set()
                    if data.get("confirm_dependents") is not True or not dep_ids.issubset(confirmed_ids):
                        names = ", ".join(d["name"] for d in dependents)
                        raise ConflictError(
                            f"This draft is referenced by: {names}. Confirm deletion to proceed.",
                            {"dependents": dependents, "has_dependents": True},
                        )
                self.forget_failed(pid)
                self.prune(pid, {})
                path.unlink(missing_ok=True)
                return {"id": pid, "deleted": True, "dependents": dependents}
            if action == "delete":
                check(pid not in self.running, "Wait for the current run to finish.")
                check(
                    "expected_draft_rev" in data and "expected_revision" in data,
                    "Refresh the library and reconfirm before deleting this pipeline.",
                )
                if not record:
                    raise ConflictError(
                        "This pipeline was already deleted elsewhere.",
                        {
                            "deleted": True,
                            "server_draft": None,
                            "server_draft_rev": None,
                            "server_revision": None,
                            "server_updated_at": None,
                        },
                    )
                server_draft_rev = record.get("draft_rev") or None
                server_pub_rev = record.get("revision") or None
                if (
                    (data.get("expected_draft_rev") or None) != server_draft_rev
                    or (data.get("expected_revision") or None) != server_pub_rev
                ):
                    raise ConflictError(
                        "This pipeline was updated elsewhere. Refresh the library and reconfirm before deleting it.",
                        {
                            "deleted": False,
                            "server_draft": record.get("draft"),
                            "server_draft_rev": server_draft_rev,
                            "server_revision": server_pub_rev,
                            "server_updated_at": record.get("updated_at"),
                        },
                    )
                dependents = self.dependents_of(pid)
                if dependents:
                    dep_ids = {d["id"] for d in dependents}
                    raw_confirmed = data.get("confirmed_dependent_ids")
                    confirmed_ids = {x for x in raw_confirmed if isinstance(x, str)} if isinstance(raw_confirmed, list) else set()
                    if data.get("confirm_dependents") is not True or not dep_ids.issubset(confirmed_ids):
                        names = ", ".join(d["name"] for d in dependents)
                        raise ConflictError(
                            f"This pipeline is referenced by: {names}. Confirm deletion to proceed.",
                            {"dependents": dependents, "has_dependents": True},
                        )
                self.forget_failed(pid)
                self.prune(pid, {})
                path.unlink(missing_ok=True)
                return {"id": pid, "deleted": True, "dependents": dependents}
            check(action in ("test", "run"), "Unknown pipeline command.")
            if action == "run":
                check(
                    record.get("enabled") and data.get("revision") == record.get("revision"),
                    "The published task changed. Reopen it.",
                )
                graph = record["published"]
            target = data.get("until") if action == "test" else None
            force = data.get("force") if action == "test" else None
            groups, targets = {}, {}
            lib_map = {r["id"]: r for r in self.library()}
            graph_order(graph, draft=True)
            execution = graph
            if target:
                by_id = {n["id"]: n for n in graph["nodes"]}
                check(target in by_id and by_id[target]["type"] in (*TASKS, "pipeline"), "Choose a processing node.")
                needed = set()
                def include(key):
                    if key not in needed:
                        needed.add(key)
                        for source in by_id[key].get("links", {}).values():
                            include(source)
                include(target)
                execution = dict(graph, nodes=[n for n in graph["nodes"] if n["id"] in needed])
            expanded = expand_graph(execution, lib_map, groups=groups, targets=targets)
            order = self.validate(expanded, targets.get(target, target))
            run = Run(self, copy.deepcopy(expanded), order, data.get("values", {}), data.get("download") is True)
            run.snapshot = copy.deepcopy(graph)
            run.job["pipeline_groups"] = groups
            run.job["pipeline_labels"] = {n["id"]: n.get("label") or TASKS[n["type"]] for n in run.steps}
            run.job["partial"] = bool(target)
            if force:
                run.force = {n["id"] for n in run.steps if groups.get(n["id"], n["id"]) == force}
                check(run.force, "Choose a connected processing step.")
            return self.start(run)

    def keep_images(self, graph):
        if graph.get("cover"):
            cover = self.service.resolve_safe_file(graph["cover"])
            check(_kind_from_suffix(cover) == "image", "Select a thumbnail image.")
            graph["cover"] = cover.relative_to(self.service.outputs_dir()).as_posix()
        records = {r["id"]: r for r in self.library()}
        children = {k: r.get("published") or r.get("draft") for k,r in records.items()}
        for node in graph["nodes"]:
            local = node.get("local", {})
            if node["type"] == "pipeline":
                child = records.get(local.get("pipeline_id"))
                if child and child.get("published"):
                    local.setdefault("child_revision", child["revision"])
            fields = image_fields(node, children)
            for field in fields:
                if local.get(field):
                    src = self.service.resolve_safe_file(local[field])
                    check(_kind_from_suffix(src) == "image", "Choose an image.")
                    target = self.service.uploads_dir() / ("pipe-" + fingerprint(src) + src.suffix)
                    if not target.exists():
                        shutil.copyfile(src, target)
                    local[field] = target.relative_to(self.service.outputs_dir()).as_posix()

    def validate(self, graph, target=None):
        lib_map = {r["id"]: r for r in self.library()}
        expanded = expand_graph(graph, lib_map)
        order = graph_order(expanded, target=target)
        models = {m["model_type"]: m for m in self.service.list_catalog()["models"]}
        kinds = {}
        processes = None
        for node in order:
            t, local = node["type"], node.get("local", {})
            if t == "grab_frame":
                kinds[node["id"]] = "image"
                continue
            if t == "enhance_prompt":
                kinds[node["id"]] = "text"
                continue
            if t == "soundtrack":
                kinds[node["id"]] = "video"
                model = models.get(local["model_type"])
                check(
                    model and model.get("capabilities", {}).get("soundtrack"),
                    "Soundtrack — incompatible model.",
                )
                continue
            if t == "outpaint":
                src_kind = kinds[node["links"]["media"]]
                kinds[node["id"]] = src_kind
                model = models.get(local["model_type"])
                need_cap = "video_outpaint" if src_kind == "video" else "image_outpaint"
                check(
                    model and model["media_type"] == src_kind and model["capabilities"].get(need_cap),
                    "Outpaint — incompatible model.",
                )
                continue
            if t == "interpolate":
                kinds[node["id"]] = "video"
                if processes is None:
                    processes = self.service.list_postprocesses()
                proc = next((p for p in processes.get("video", []) if p["id"] == local["process_id"]), None)
                check(
                    proc
                    and proc["type"] == "temporal_upsampling"
                    and proc.get("status") != "disabled",
                    "Select a supported frame interpolation method.",
                )
                from postprocessing import catalog

                params, error = catalog.normalize_parameters(proc, local.get("parameters", {}))
                check(not error and params is not None, error or "Invalid interpolation parameters.")
                continue
            if t == "upscale":
                kind = kinds[node["links"]["media"]]
                kinds[node["id"]] = kind
                if processes is None:
                    processes = self.service.list_postprocesses()
                proc = next((p for p in processes.get(kind, []) if p["id"] == local["process_id"]), None)
                check(
                    proc
                    and proc["type"] == "spatial_upsampling"
                    and proc.get("status") != "disabled"
                    and proc.get("category") != "refiner",
                    f"Select a supported {kind} enlargement method.",
                )
                from postprocessing import catalog

                params, error = catalog.normalize_parameters(proc, local.get("parameters", {}))
                check(
                    not error and params is not None and float(params.get("multiplier", 2)) > 1,
                    error or "Select an enlargement greater than 1×.",
                )
                continue
            if t not in TASKS:
                kinds[node["id"]] = t.split(".")[-1]
                if t == "fixed.image":
                    check(local.get("value"), "Select a fixed image.")
                continue
            model = models.get(local["model_type"])
            cap = {
                "i2v": "start_frame",
                "i2i": "image_edit",
                "ai_edit": "ai_edit",
                "remove_bg": "matting",
                "char_swap": "character_swap",
                "style_transfer": "style_transfer",
                "ai_upscale": "ai_upscale",
            }.get(t, "text")
            kind = "video" if t.endswith("v") else "image"
            kinds[node["id"]] = kind
            blocked_caps = [k for k in ("matting", "layers", "character_swap", "required_file") if k != cap]
            check(
                model
                and model["media_type"] == kind
                and model["capabilities"].get(cap)
                and not any(model["capabilities"].get(k) for k in blocked_caps),
                f"{TASKS[t]} — incompatible model.",
            )
            links = node.get("links", {})
            caps = model["capabilities"]
            for port, key in (("negative_prompt", "negative"), ("image_end", "end_frame")):
                check(caps.get(key) or not (links.get(port) or local.get(port)), f"Unsupported {port}.")
            refs = sum(k.startswith("ref") for k in links)
            limit = 1 if caps.get("single_reference") else model.get("reference_limit") or 32
            if t == "style_transfer":
                editor = model.get("editor") or {}
                check((editor.get("limit") or 1) >= 2, "Style Transfer requires a model accepting at least 2 images.")
                continue
            if t in ("remove_bg", "char_swap", "ai_upscale"):
                continue
            if t == "ai_edit":
                editor = model.get("editor") or {}
                editor_limit = editor.get("limit") or 1
                check(refs + 1 <= editor_limit, f"AI Edit accepts {editor_limit} images including the original.")
                continue
            check(not refs or caps.get("ref_images") and refs <= limit, "Unsupported reference count.")
        return order

    def forget_failed(self, pid):
        for key, run in list(self.failed.items()):
            if run.pid == pid:
                self.failed.pop(key)
                if run.job.get("retryable"):
                    with self.service._lock:
                        run.job["retryable"] = False
                    self.service.publish({"type": "job", "job": copy.deepcopy(run.job)})

    def prune(self, pid, record):
        keep = set()
        lib_map = None
        for g in (record.get("draft"), record.get("published")):
            if not g:
                continue
            keep.update(n["id"] for n in g["nodes"])
            if any(n.get("type") == "pipeline" for n in g["nodes"]):
                try:
                    if lib_map is None:
                        lib_map = {r["id"]: r for r in self.library()}
                    keep.update(n["id"] for n in expand_graph(g, lib_map)["nodes"])
                except ValueError:
                    pass
        for run in self.failed.values():
            if run.pid == pid:
                keep.update(run.results)
        for entry in (self.folder / "last" / pid).glob("*.json"):
            if entry.stem not in keep:
                saved = read_json(entry)
                if saved.get("prefix"):
                    discard_step(self.service.outputs_dir(), saved["prefix"])
                entry.unlink(missing_ok=True)

    def start(self, run, retry=False):
        check(run.pid not in self.running, "This pipeline is already running.")
        if retry:
            run.check_results()
            self.failed.pop(run.id, None)
        write_json(self.folder / "runs" / (run.id + ".json"), run.snapshot)
        self.forget_failed(run.pid)
        with self.service._lock:
            self.service._ensure_storage_initialized_locked()
            for snapshot in (self.folder / "runs").glob("*.json"):
                if snapshot.stem != run.id and snapshot.stem not in self.service._jobs:
                    snapshot.unlink(missing_ok=True)
            self.running.add(run.pid)
            self.service._jobs[run.id] = run.job
            self.service._job_handles[run.id] = run
            run.job.update(status="queued", error=None, status_text="Queued", retryable=False, progress=0)
            run.job.pop("finished_at", None)
            self.service._save_jobs_locked()
            snap = copy.deepcopy(run.job)
        self.service.publish({"type": "job", "job": snap})
        threading.Thread(target=run.execute, daemon=True).start()
        return snap


class Run:
    def __init__(self, owner, graph, order, values, download):
        self.owner, self.service, self.graph = owner, owner.service, graph
        self.order, self.pid, self.id = order, graph["id"], uuid.uuid4().hex
        self.values, self.download = copy.deepcopy(values), download
        check(isinstance(values, dict), "Supply named input values.")
        self.results, self.resolved, self.seeds = {}, {}, {}
        self.cancelled = threading.Event()
        self.handle = None
        self.snapshot = graph
        self.force = set()
        self._last_step_meta = {"reason": "", "changed_keys": []}
        self.steps = [n for n in order if n["type"] in TASKS]
        self.job = {
            "id": self.id,
            "model_type": "pipeline",
            "model_name": graph["name"],
            "media_type": self.output_kind(order),
            "prompt": "",
            "seed": -1,
            "pipeline_id": self.pid,
            "pipeline_steps": {},
            "attempt": 0,
            "task_name": "Pipeline",
            "created_at": time.time(),
            "outputs": [],
        }
        for n in order:
            t, key = n["type"], n["id"]
            if t in TASKS or t.startswith("out."):
                continue
            local = n.get("local", {})
            value = self.values.get(key, local.get("value")) if t.startswith("input.") else local.get("value")
            if t.startswith("input.") and t != "input.toggle" and n.get("show_if"):
                control = next((a for a in order if a["id"] == n["show_if"] and a["type"] == "input.toggle"), None)
                if control and not self.values.get(control["id"], control.get("local", {}).get("value", True)):
                    value = local.get("value")
                    if value in ("", None):
                        continue
            if t == "combine":
                continue
            if t.endswith(".seed") and value is not None:
                value = self.seed(key, value)
            if t.endswith(".size") and value is not None:
                check(isinstance(value, dict), "Choose a size.")
            if t.endswith(".text") and value is not None:
                check(isinstance(value, str) and len(value) <= 20000, "Invalid text input.")
            if t.endswith(".choice") and value is not None:
                choices = local.get("choices", [])
                check(value == "" or value in choices, f"Choose a valid option for {n.get('label') or t}.")
            if t.endswith(".number") and value is not None:
                value = float(value)
                lo = float(local.get("min", 0))
                hi = float(local.get("max", 100))
                check(lo <= value <= hi, f"{n.get('label') or t} must be between {lo} and {hi}.")
            if t.endswith(".toggle") and value is not None:
                check(type(value) is bool, "Choose an on or off value.")
            if t.endswith(".image") and value:
                check(_kind_from_suffix(self.service.resolve_safe_file(value)) == "image", "Choose an image.")
            check(not n.get("required") or value not in ("", None), f"Fill in {n.get('label') or t}.")
            if value is not None:
                self.resolved[key] = value
        # Keep static combinations available for preflight and direct payload callers.
        for item in order:
            if item["type"] == "combine" and all(src in self.resolved for src in item.get("links", {}).values()):
                self.resolve_text(item)
        self.job["attempt"] = 1

    @staticmethod
    def output_kind(order):
        index = {n["id"]: n for n in order}
        n = order[-1]
        while n["type"] in ("upscale", "outpaint"):
            n = index[n["links"]["media"]]
        if n["type"] == "enhance_prompt":
            return "text"
        return "video" if n["type"] in ("out.video", "t2v", "i2v", "soundtrack", "interpolate") else "image"

    def seed(self, key, value):
        if key not in self.seeds:
            self.seeds[key] = secrets.randbelow(2**31) if int(value) == -1 else int(value)
        return self.seeds[key]

    def cancel(self):
        self.cancelled.set()
        handle = self.handle
        if handle:
            handle.cancel()

    def check_results(self):
        for record in self.results.values():
            check(self.valid(record), "An earlier result changed. Start a new run.")
        self.job["attempt"] += 1

    def valid(self, record):
        if "text" in record and isinstance(record.get("text"), str):
            return True
        try:
            path = self.service.resolve_safe_file(record["file"])
            return path.stem == record["prefix"] and fingerprint(path) == record["digest"]
        except (OSError, KeyError):
            return False

    def resolve_text(self, node):
        local = node["local"]
        parts = [self.resolved.get(node.get("links", {}).get(f"part{i}"), default)
                 for i, default in enumerate(local["parts"])]
        separator = local.get("separator", " ")
        check(isinstance(separator, str) and len(separator) <= 100 and
              all(isinstance(p, str) for p in parts), "Invalid text parts.")
        text = separator.join(p for p in parts if p)
        check(len(text) <= 20000, "Combined text is too long.")
        self.resolved[node["id"]] = text

    def payload(self, n):
        t, key = n["type"], n["id"]
        local = dict(n.get("local", {}))
        for port, src in n.get("links", {}).items():
            if src in self.resolved:
                local[port] = self.resolved[src]
        if t in ("upscale", "interpolate"):
            return {k: local[k] for k in ("media", "parameters", "process_id") if k in local}
        if t == "grab_frame":
            return {
                "media": local.get("media"),
                "position": local.get("position", "last"),
                "percent": float(local.get("percent", 50)),
            }
        if t == "enhance_prompt":
            return {
                "prompt": str(local.get("prompt") or ""),
                "mode": local.get("mode", "image"),
                "model_type": local.get("model_type") or "",
                "instruction": str(local.get("instruction") or ""),
            }
        if t == "soundtrack":
            return {
                "media": local.get("media"),
                "model_type": local.get("model_type"),
                "prompt": str(local.get("prompt") or ""),
                "negative_prompt": str(local.get("negative_prompt") or ""),
                "seed": self.seed(key, local.get("seed", -1)),
                "soundtrack_mode": local.get("soundtrack_mode", "replace"),
                "soundtrack_volume": int(local.get("soundtrack_volume", 35)),
            }
        if t == "outpaint":
            src = self.service.resolve_safe_file(local["media"])
            src_kind = _kind_from_suffix(src)
            slot = "video_guide" if src_kind == "video" else "image_guide"
            return {
                "model_type": local["model_type"],
                "task_name": "Outpaint a video" if src_kind == "video" else "Outpaint image",
                "prompt": str(local.get("prompt") or ""),
                "negative_prompt": str(local.get("negative_prompt") or ""),
                "seed": self.seed(key, local.get("seed", -1)),
                "video_outpaint_mode": local.get("video_outpaint_mode", "ratio"),
                "video_outpaint_ratio": local.get("video_outpaint_ratio", "16:9"),
                "video_outpaint_margins": local.get("video_outpaint_margins", "0 0 50 50"),
                "attachments": {slot: local["media"]},
            }
        payload = {
            k: local[k]
            for k in (
                "model_type",
                "prompt",
                "negative_prompt",
                "preset_id",
                "preset_revision",
                "loras",
                "preset_lora_edits",
                "advanced_overrides",
                "quality",
                "duration_s",
                "image_edit_mode",
                "denoising_strength",
            )
            if k in local
        }
        size = {} if t in ("ai_edit", "remove_bg", "char_swap", "style_transfer", "ai_upscale") else local.get("size") or {}
        payload.update({k: size[k] for k in ("aspect", "resolution_tier", "image_framing") if k in size})
        attachments = {}
        if t == "remove_bg":
            check(local.get("image_guide"), "Supply a source image.")
            attachments["image_refs"] = [local["image_guide"]]
            payload["edit_size"] = "source"
            payload.pop("image_edit_mode", None)
            payload.pop("denoising_strength", None)
            payload["prompt"] = ""
        elif t in ("char_swap", "style_transfer"):
            check(local.get("image_guide") and local.get("ref0"), "Supply both images.")
            attachments["image_refs"] = [local["image_guide"], local["ref0"]]
            payload["image_ref_meta"] = [
                {"uid": f"{key}-image_guide", "label": "Image 1"},
                {"uid": f"{key}-ref0", "label": "Image 2"},
            ]
            payload["edit_size"] = local.get("edit_size", "source")
            payload.pop("image_edit_mode", None)
            payload.pop("denoising_strength", None)
        elif t == "ai_upscale":
            check(local.get("image_guide"), "Supply a source image.")
            attachments["image_guide"] = local["image_guide"]
            payload["upscale_detail"] = local.get("upscale_detail", "balanced")
            payload["upscale_scale"] = float(local.get("upscale_scale", 2))
            payload.pop("image_edit_mode", None)
            payload.pop("denoising_strength", None)
            payload["prompt"] = ""
        elif t == "ai_edit":
            ports = ["image_guide", *(f"ref{i}" for i in range(n.get("refs", 0)))]
            check(all(local.get(p) for p in ports), "Supply the original and all AI Edit references.")
            attachments["image_refs"] = [local[p] for p in ports]
            payload["image_ref_meta"] = [
                {"uid": f"{key}-{port}", "label": f"Image {i}"} for i, port in enumerate(ports, 1)
            ]
            payload["edit_size"] = local.get("edit_size", "source")
            payload.pop("image_edit_mode", None)
            payload.pop("denoising_strength", None)
        elif t in ("i2i", "i2v"):
            slots = ("image_guide",) if t == "i2i" else ("image_start", "image_end")
            attachments = {slot: local[slot] for slot in slots if local.get(slot)}
            check(slots[0] in attachments, "Choose a source image.")
            refs = sorted((p for p in n.get("links", {}) if p.startswith("ref")), key=lambda p: int(p[3:]))
            if refs:
                check(all(local.get(p) for p in refs), "Supply all connected references to preserve their order.")
                attachments["image_refs"] = [local[p] for p in refs]
                payload["image_ref_meta"] = [{"uid": n["links"][p], "label": p} for p in refs]
        payload.update(task_name=TASKS[t], seed=self.seed(key, local.get("seed", -1)), attachments=attachments)
        if t in ("ai_edit", "char_swap", "style_transfer", "i2i", "i2v") and "@Image" in payload.get("prompt", ""):
            payload["prompt_raw"] = payload["prompt"]
            payload["prompt"] = re.sub(
                r"(?<![\w@])@Image([1-9]\d*)(?!\w)", r"image \1", payload["prompt"], flags=re.ASCII
            )
        return payload

    def update(self, **fields):
        with self.service._lock:
            if self.cancelled.is_set():
                raise InterruptedError()
            self.job.update(fields)
            snap = copy.deepcopy(self.job)
        self.service.publish({"type": "job", "job": snap})

    def step(self, node, session, previous, models):
        payload = self.payload(node)
        if node["type"] == "enhance_prompt":
            sig_parts = step_sig_parts("enhance_prompt", payload)
            signature = digest(["enhance_prompt", payload])
            file_ok = self.valid(previous) if previous else False
            if node["id"] not in self.force and not self.retry_step and previous.get("signature") == signature and file_ok:
                self._last_step_meta = {"reason": "Matched previous inputs & settings", "changed_keys": []}
                return previous, "Reused"
            reason, changed_keys = explain_step_rerun(
                previous, sig_parts, force=node["id"] in self.force, retry=self.retry_step, file_valid=file_ok
            )
            self._last_step_meta = {"reason": reason, "changed_keys": changed_keys}
            self.retry_step = False
            mode = payload.get("mode", "image")
            mt = payload.get("model_type") or next(
                (k for k, m in models.items() if m.get("media_type") == mode and m.get("availability", {}).get("status") == "available"),
                next((k for k, m in models.items() if m.get("media_type") == mode), ""),
            )
            check(mt, "Select a model for Prompt Enhancer.")
            prompt_text = payload["prompt"]
            if payload.get("instruction"):
                prompt_text = f"{prompt_text}\n({payload['instruction']})"
            enhanced = self.service.enhance({
                "model_type": mt,
                "task_name": "Text to video" if mode == "video" else "Text to image",
                "prompt": prompt_text,
            })["prompt"]
            return {"signature": signature, "sig_parts": sig_parts, "text": enhanced}, "Completed"
        if node["type"] == "soundtrack":
            from .service import SOUNDTRACK_TASK, _soundtrack_methods
            from .soundtrack import SoundtrackJob

            model, src, revision, meta, audio_settings = self.service.prepare_soundtrack(dict(
                payload, task_name=SOUNDTRACK_TASK, attachments={"video_source": payload["media"]},
                soundtrack_download=self.download,
            ))
            src_fp = fingerprint(src)
            sig_parts = step_sig_parts("soundtrack", payload, audio_settings, [], [src_fp], model)
            signature = digest(["soundtrack", payload, src_fp, model.get("availability")])
            file_ok = self.valid(previous) if previous else False
            if node["id"] not in self.force and not self.retry_step and previous.get("signature") == signature and file_ok:
                self._last_step_meta = {"reason": "Matched previous inputs & settings", "changed_keys": []}
                return previous, "Reused"
            reason, changed_keys = explain_step_rerun(
                previous, sig_parts, force=node["id"] in self.force, retry=self.retry_step, file_valid=file_ok
            )
            self._last_step_meta = {"reason": reason, "changed_keys": changed_keys}
            self.retry_step = False
            method = _soundtrack_methods()[payload["model_type"]]
            prefix = "studioPipe_" + uuid.uuid4().hex
            root = self.service.outputs_dir()
            dest = root / (prefix + ".mp4")
            callbacks = self.service._job_callbacks(self.id, "video")
            sj = SoundtrackJob(
                session, root, uuid.uuid4().hex, src, revision, meta, method, audio_settings,
                callbacks, self.service._ffmpeg_bin(),
            )
            self.handle = sj
            try:
                if self.cancelled.is_set():
                    sj.cancel()
                result = sj.result()
                if self.cancelled.is_set():
                    raise InterruptedError()
                check(result.success, " ".join(map(str, getattr(result, "errors", []) or [])) or "Soundtrack generation failed.")
                shutil.copyfile(sj.video, dest)
                return {
                    "signature": signature,
                    "sig_parts": sig_parts,
                    "file": dest.name,
                    "prefix": dest.stem,
                    "digest": fingerprint(dest),
                }, "Completed"
            except Exception:
                discard_step(root, prefix)
                raise
            finally:
                sj.close()
                self.handle = None
        prepared = prepare_step(self.service, node, payload, session)
        settings, kind, source = prepared
        files = (
            [source]
            if source
            else [
                self.service.resolve_safe_file(name)
                for value in payload["attachments"].values()
                for name in (value if isinstance(value, list) else [value])
            ]
        )
        model = models.get(payload.get("model_type"), {})
        w_revs = weight_revisions(session, settings)
        file_fps = [fingerprint(f) for f in files]
        sig_parts = step_sig_parts(node["type"], payload, settings, w_revs, file_fps, model)
        signature = digest(
            [
                settings,
                payload,
                w_revs,
                file_fps,
                model.get("availability"),
                model.get("base_model_type"),
            ]
        )
        file_ok = self.valid(previous) if previous else False
        if node["id"] not in self.force and not self.retry_step and previous.get("signature") == signature and file_ok:
            self._last_step_meta = {"reason": "Matched previous inputs & settings", "changed_keys": []}
            return previous, "Reused"
        reason, changed_keys = explain_step_rerun(
            previous, sig_parts, force=node["id"] in self.force, retry=self.retry_step, file_valid=file_ok
        )
        self._last_step_meta = {"reason": reason, "changed_keys": changed_keys}
        self.retry_step = False
        if node["type"] == "grab_frame":
            prefix = "studioPipe_" + uuid.uuid4().hex
            root = self.service.outputs_dir()
            dest = root / (prefix + ".png")
            try:
                if self.cancelled.is_set():
                    raise InterruptedError()
                extract_video_frame(
                    self.service, source, dest,
                    settings.get("position", "last"), settings.get("percent", 50.0),
                )
                return {
                    "signature": signature,
                    "sig_parts": sig_parts,
                    "file": dest.name,
                    "prefix": dest.stem,
                    "digest": fingerprint(dest),
                }, "Completed"
            except Exception:
                discard_step(root, prefix)
                raise
        if source:
            proc = next(
                (p for p in self.service.list_postprocesses()[kind] if p["id"] == payload["process_id"]), {}
            )
            check(self.download or not proc.get("download_needed"), "Confirm processor download before running.")
        else:
            check(
                self.download or model.get("availability", {}).get("status") not in ("missing", "partial"),
                "Confirm model download before running.",
            )
        prefix = "studioPipe_" + uuid.uuid4().hex
        callbacks = self.service._job_callbacks(self.id, kind)
        root = self.service.outputs_dir()
        staging = None
        artifacts = []
        try:
            if self.cancelled.is_set():
                raise InterruptedError()
            if source:
                # WanGP derives postprocessor filenames from the source basename,
                # ignoring output_filename. Give this attempt a unique input stem.
                staging = TemporaryDirectory(dir=self.service._work_dir())
                staged = Path(staging.name) / (prefix + source.suffix)
                shutil.copyfile(source, staged)
                prepared = settings, kind, staged
            if self.cancelled.is_set():
                raise InterruptedError()
            if node["type"] == "outpaint" and kind == "image":
                from .api import GenerateRequest
                from .outpaint import EditorOutpaintJob
                from .service import _load_image

                request = GenerateRequest.model_validate(payload).model_dump()
                native, definition, _ = self.service._prepare_settings(
                    session, request, write_temp_media=True, temp_artifacts=artifacts
                )
                settings = self.service.single_task_settings(session, native)
                box = self.service._resolve_output(request, definition, kind).get("placement")
                if box:
                    with _load_image(settings["image_refs"][0]) as original:
                        self.handle = EditorOutpaintJob(
                            session, settings, root, callbacks, original, box, pipeline_prefix=prefix
                        )
                else:
                    self.handle = submit_step(session, (settings, kind, None), prefix, callbacks)
            else:
                self.handle = submit_step(session, prepared, prefix, callbacks)
            if self.cancelled.is_set():
                self.handle.cancel()
            result = self.handle.result()
            if self.cancelled.is_set():
                raise InterruptedError()
            check(result.success, " ".join(map(str, getattr(result, "errors", []) or [])) or "Generation failed.")
            paths = [Path(f) for f in result.generated_files if _kind_from_suffix(Path(f)) == kind]
            check(len(paths) == 1, "Expected one primary result.")
            path = self.service.resolve_safe_file(paths[0])
            native_post = source and re.fullmatch(prefix + POST_SUFFIX, path.stem)
            check(
                path.parent == root.resolve() and (path.stem == prefix or native_post),
                "Unexpected native output location.",
            )
            return {
                "signature": signature,
                "sig_parts": sig_parts,
                "file": path.name,
                "prefix": path.stem,
                "digest": fingerprint(path),
            }, "Completed"
        except Exception:
            discard_step(root, prefix)
            if source:
                for candidate in root.glob(prefix + "_post*"):
                    stem = candidate.name.split(".", 1)[0]
                    if re.fullmatch(prefix + POST_SUFFIX, stem):
                        discard_step(root, stem)
                discard_step(root, prefix + "_tmp")
            raise
        finally:
            self.handle = None
            for artifact in artifacts:
                artifact.unlink(missing_ok=True)
            if staging:
                staging.cleanup()

    def finish(self):
        root = self.service.outputs_dir()
        last = self.steps[-1]
        record = self.results.get(last["id"])
        recipe = {"graph": self.graph, "values": self.values, "seeds": self.seeds}
        if record is None:
            # Final step was bypassed. Preserve the original media metadata.
            source = self.service.resolve_safe_file(self.resolved[last["id"]])
            path = root / ("Pipeline_" + uuid.uuid4().hex + source.suffix)
            temp = root / ("." + path.name)
            try:
                shutil.copyfile(source, temp)
                for sidecar in (source.with_suffix(".json"), Path(str(source) + ".json")):
                    if sidecar.is_file() and not sidecar.is_symlink():
                        shutil.copyfile(sidecar, root / sidecar.name.replace(source.stem, path.stem))
                temp.replace(path)
                self.service._save_sources(path, {"pipeline": recipe, "task": self.graph["name"]})
            finally:
                temp.unlink(missing_ok=True)
            return path
        source = self.service.resolve_safe_file(record["file"])
        saved = record.get("published")
        if saved:
            path = root / saved
            if (
                path.is_file()
                and not path.is_symlink()
                and fingerprint(path) == record["digest"]
                and self.service._read_sources(path).get("pipeline") == recipe
            ):
                return path
        path = root / ("Pipeline_" + uuid.uuid4().hex + source.suffix)
        temp = root / ("." + path.name)
        try:
            shutil.copyfile(source, temp)
            for sidecar in (source.with_suffix(".json"), Path(str(source) + ".json")):
                if sidecar.is_file() and not sidecar.is_symlink():
                    shutil.copyfile(sidecar, root / sidecar.name.replace(source.stem, path.stem))
            temp.replace(path)
            self.service._save_sources(path, {"pipeline": recipe, "task": self.graph["name"]})
        finally:
            temp.unlink(missing_ok=True)
        record["published"] = path.name
        write_json(self.cache_file(self.steps[-1]), record)
        return path

    def cache_file(self, node):
        return self.owner.folder / "last" / self.pid / (node["id"] + ".json")

    def execute(self):
        svc = self.service
        active = None
        label = "Pipeline"
        try:
            session = svc._session()
            models = {m["model_type"]: m for m in svc.list_catalog()["models"]}
            def node_enabled(node):
                if node["type"] not in BYPASSABLE_NODES:
                    return True
                link = node.get("links", {}).get("enabled")
                if link and link in self.resolved:
                    return bool(self.resolved[link])
                return node.get("local", {}).get("enabled", True) is not False

            if not self.download and any(n["type"] in ("upscale", "interpolate") and node_enabled(n) for n in self.steps):
                catalog = svc.list_postprocesses()
                for n in self.steps:
                    if n["type"] in ("upscale", "interpolate") and node_enabled(n) and n["id"] not in self.results:
                        check(
                            not any(
                                p.get("download_needed") and p["id"] == n["local"]["process_id"]
                                for kind in ("image", "video")
                                for p in catalog.get(kind, [])
                            ),
                            "Confirm the processor download before running.",
                        )
            for node in self.steps:
                if node["id"] in self.results or not node_enabled(node) or node["type"] in ("upscale", "interpolate", "grab_frame", "enhance_prompt", "soundtrack"):
                    continue
                local = node["local"]
                model = models[local["model_type"]]
                check(
                    self.download or model.get("availability", {}).get("status") not in ("missing", "partial"),
                    f"{model.get('name') or local['model_type']} needs a download. Confirm before running.",
                )
                if local.get("preset_id") or local.get("loras"):
                    schema = svc.model_schema(local["model_type"])
                    preset = next((p for p in schema["presets"] if p["id"] == local.get("preset_id")), {})
                    check(
                        not local.get("preset_id") or preset and not preset.get("error"),
                        "Check the selected preset.",
                    )
                    check(
                        not local.get("preset_revision") or preset.get("revision") == local["preset_revision"],
                        "Preset changed. Select it again.",
                    )
                    check(
                        all(_lora_name(item["file"]) in schema["loras"] for item in local.get("loras", [])),
                        "Select installed LoRAs.",
                    )
                    check(
                        self.download or not any(f.get("status") == "download" for f in preset.get("files", [])),
                        "Confirm the preset LoRA download.",
                    )
            self.retry_step = self.job["attempt"] > 1
            states = dict(self.job["pipeline_steps"])
            i = 0
            for node in self.order:
                if node["type"] == "combine":
                    self.resolve_text(node)
                if node["type"] not in TASKS:
                    continue
                i += 1
                key = node["id"]
                if key in self.results:
                    continue
                if not node_enabled(node):
                    links = node.get("links", {})
                    primary = {"remove_bg": "image_guide", "ai_upscale": "image_guide",
                               "enhance_prompt": "prompt"}.get(node["type"], "media")
                    src_val = self.resolved.get(links.get(primary), node.get("local", {}).get(primary))
                    check(src_val not in (None, ""), f"{node.get('label') or node['type']} — nothing to pass through when bypassed.")
                    self.resolved[key] = src_val
                    states[key] = {"state": "Skipped", "seconds": 0}
                    if node["type"] == "enhance_prompt":
                        states[key]["text"] = src_val[:2000]
                    else:
                        states[key]["path"] = src_val
                    self.update(pipeline_steps=copy.deepcopy(states), status_text="Skipped")
                    continue
                active = key
                started = time.monotonic()
                label = f"{i}/{len(self.steps)} · {node.get('label') or TASKS[node['type']]}"
                states[key] = {"state": "Running"}
                self.update(
                    status="running",
                    task_name=label,
                    progress=0,
                    status_text="Preparing",
                    pipeline_steps=copy.deepcopy(states),
                )
                file = self.cache_file(node)
                old = read_json(file)
                record, status = self.step(node, session, old, models)
                if status != "Reused":
                    write_json(file, record)
                    if old and old.get("prefix"):
                        discard_step(svc.outputs_dir(), old["prefix"])
                self.results[key] = record
                if "text" in record:
                    self.resolved[key] = record["text"]
                    states[key] = {"state": status, "text": record["text"][:2000]}
                else:
                    self.resolved[key] = record["file"]
                    if record["file"].lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
                        from PIL import Image

                        with Image.open(svc.resolve_safe_file(record["file"])) as still:
                            svc._job_callbacks(self.id, "image").on_preview(SimpleNamespace(image=still))
                    states[key] = {"state": status, "path": record["file"]}
                states[key]["seconds"] = round(time.monotonic() - started, 2)
                step_meta = getattr(self, "_last_step_meta", None) or {}
                if step_meta.get("reason"):
                    states[key]["reason"] = step_meta["reason"]
                if step_meta.get("changed_keys"):
                    states[key]["changed_keys"] = step_meta["changed_keys"]
                self.update(pipeline_steps=copy.deepcopy(states), status_text=status)
                active = None
            if self.cancelled.is_set():
                raise InterruptedError()
            output = None if self.job.get("partial") else self.finish()
            end = {
                "status": "done",
                "progress": 100,
                "outputs": [str(output)] if output else [],
                "status_text": " · ".join(f"{i + 1} {v['state']}" for i, v in enumerate(states.values())),
            }
        except Exception as exc:  # noqa: BLE001 - native failures must always conclude the queue entry
            cancelled = self.cancelled.is_set()
            message = "Cancelled" if cancelled else f"{label} — {exc}"
            end = {
                "status": "cancelled" if cancelled else "error",
                "error": message,
                "status_text": message,
                "retryable": bool(active and not cancelled),
            }
            if active:
                states[active] = {"state": "Cancelled" if cancelled else "Failed", "seconds": round(time.monotonic() - started, 2)}
                end["pipeline_steps"] = states
        with self.owner.lock, svc._lock:
            self.owner.running.discard(self.pid)
            if end.get("retryable"):
                self.owner.failed[self.id] = self
            self.job.update(end, finished_at=time.time())
            svc._job_handles.pop(self.id, None)
            svc._cancel_requested.discard(self.id)
            svc._previews.pop(self.id, None)
            svc._prune_jobs_locked()
            for expired in set(self.owner.failed).difference(svc._jobs):
                self.owner.failed.pop(expired, None)
            svc._save_jobs_locked()
            snap = copy.deepcopy(self.job)
        svc.publish({"type": "job", "job": snap})
        if snap["status"] == "done" and output:
            svc.publish({"type": "gallery", "image": output.name})
