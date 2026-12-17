"""Visual-only worker helpers. Imported only in the lipread subprocess."""
import base64
import json
from time import perf_counter

import cv2
import numpy as np


def emit(**data):
    print(json.dumps(data), flush=True)


def box_for(landmarks):
    lo = landmarks.min(axis=0).clip(0, 640)
    hi = landmarks.max(axis=0).clip(0, 640)
    return np.r_[lo, hi - lo]


def transform_box(box, display, inverse=False):
    size = np.array(display, dtype=float)
    size *= 640 / size.max()
    offset = np.r_[(640 - size) / 2, 0, 0]
    scale = np.tile(size, 2)
    if not inverse:
        return np.asarray(box) * scale + offset
    x, y, w, h = (box - offset) / scale
    left, top = max(0., x), max(0., y)
    return [left, top, min(1., x+w)-left, min(1., y+h)-top]


def center(box):
    return box[:2] + box[2:] / 2


def match(box, candidates, initial=False):
    scores = []
    for face in candidates:
        other = box_for(face)
        delta = np.linalg.norm((center(other) - center(box)) / np.maximum(box[2:], 1))
        ratio = other[2:] / np.maximum(box[2:], 1)
        if initial:
            if np.any(np.abs(center(other)-center(box)) > box[2:] / 2):
                continue
        elif delta > .48 or ratio.min() < .60 or ratio.max() > 1.6:
            continue
        scores.append((delta, face))
    scores.sort(key=lambda pair: pair[0])
    if len(scores) > 1 and scores[1][0] - scores[0][0] < .22:
        raise ValueError("Faces overlap. Pick a clearer frame or shorter range.")
    return scores[0][1] if scores else None


def selected_track(frames, detections, spec):
    choice = spec["speaker"]
    anchor = max(0, min(len(frames)-1, round((choice["at_ms"] - spec["start_ms"]) / 40)))
    box = transform_box(choice["box"], spec["display"])
    track = [None] * len(frames)
    first = track[anchor] = match(box, detections[anchor], True)
    if first is None:
        raise ValueError("No face in the selected area. Pause on a clearer frame and select again.")
    # Check adjacent scene changes in both directions from the chosen frame.
    thumbs = [cv2.resize(frame, (32, 32), interpolation=cv2.INTER_AREA) for frame in frames]
    for step in (-1, 1):
        previous, gap = box_for(first), 0
        for i in range(anchor + step, len(frames) if step > 0 else -1, step):
            stamp = (spec["start_ms"] + i*40) / 1000
            if cv2.absdiff(thumbs[i], thumbs[i-step]).mean() > 38:
                raise ValueError(f"Scene change near {stamp:.2f}s. Shorten the range.")
            try:
                current = match(previous, detections[i])
            except ValueError as exc:
                raise ValueError(f"At {stamp:.2f}s: {exc}") from None
            if current is None:
                gap += 1
                if gap > 2:
                    raise ValueError(f"Speaker lost near {stamp:.2f}s. Shorten the range or reselect.")
                continue
            previous, gap = box_for(current), 0
            track[i] = current
    return track


def detect(frames, spec):
    import mediapipe as mp
    results = []
    limit = 5 if spec.get("preview") or spec.get("speaker") else 2
    with mp.solutions.face_mesh.FaceMesh(max_num_faces=limit, static_image_mode=len(frames)==1) as tracker:
        for frame in frames:
            faces = tracker.process(frame).multi_face_landmarks or []
            results.append([np.array([(p.x, p.y) for p in face.landmark]) * 640 for face in faces])
    return results


def _chunk_label(index, total, text):
    return f"Chunk {index + 1}/{total} · {text}" if total > 1 else text


def _edge_box(track, from_end=True):
    seq = reversed(track) if from_end else track
    for box in seq:
        if box is not None:
            return box
    return None


def _plan_chunks(start_ms, end_ms):
    try:
        from .lipread import plan_chunks
    except ImportError:
        from lipread import plan_chunks
    return plan_chunks(start_ms, end_ms)


def run(path, spec, read_frames, mouth_frames, load_model, decode_candidates,
        read_audio=None, decode_whisper=None, load_whisper=None):
    start = perf_counter()
    if spec.get("preview"):
        frames = read_frames(path, spec)
        faces = detect(frames, spec)[0]
        emit(boxes=[transform_box(box_for(face), spec["display"], True) for face in faces])
        return
    mode = spec.get("mode", "lip")
    language = spec.get("language")
    import torch
    device = "cuda" if torch.cuda.is_available() else "cpu"
    chunks = _plan_chunks(spec["start_ms"], spec["end_ms"])
    total = len(chunks)

    if mode == "audio":
        whisper_loaded = None
        cues = []
        for idx, (c_start, c_end) in enumerate(chunks):
            chunk_spec = dict(spec, start_ms=c_start, end_ms=c_end)
            emit(stage=_chunk_label(idx, total, "Extracting audio"))
            audio = read_audio(path, chunk_spec)
            if whisper_loaded is None:
                emit(stage=_chunk_label(idx, total, "Loading Whisper"))
                if load_whisper is not None:
                    whisper_loaded = load_whisper(torch, device)
            emit(stage=_chunk_label(idx, total, "Decoding speech"))
            with torch.inference_mode():
                if whisper_loaded is not None:
                    text, alternatives = decode_whisper(torch, audio, device, language, loaded=whisper_loaded)
                else:
                    text, alternatives = decode_whisper(torch, audio, device, language)
            cues.append(dict(
                start_ms=c_start,
                end_ms=c_end,
                estimated_transcript=text,
                alternatives=alternatives,
                mode="audio",
                language=language or "auto",
                track=[],
                face_coverage=None,
                warnings=[],
            ))
        if device == "cuda":
            torch.cuda.synchronize()
        merged = " ".join(c["estimated_transcript"] for c in cues if c["estimated_transcript"] and c["estimated_transcript"] != "[unclear]")
        emit(result=dict(
            estimated_transcript=merged or "[unclear]",
            alternatives=cues[0]["alternatives"] if total == 1 else [],
            mode="audio",
            language=language or "auto",
            start_ms=spec["start_ms"],
            end_ms=spec["end_ms"],
            track=[],
            face_coverage=None,
            cues=cues,
            elapsed_s=round(perf_counter() - start, 3),
            peak_cuda_mib=round(torch.cuda.max_memory_allocated() / 2**20) if device == "cuda" else None,
            warnings=[],
        ))
        return

    # Lip or audiovisual mode: track chunks around the anchored speaker when given.
    anchor_idx = 0
    speaker = spec.get("speaker")
    if speaker:
        for idx, (c_start, c_end) in enumerate(chunks):
            if c_start <= speaker["at_ms"] < c_end:
                anchor_idx = idx
                break

    tracked = [None] * total
    require_motion = mode == "lip"

    def track_one(idx, chunk_speaker):
        c_start, c_end = chunks[idx]
        chunk_spec = dict(spec, start_ms=c_start, end_ms=c_end, speaker=chunk_speaker)
        if "display" in chunk_spec:
            chunk_spec["track"] = []
        emit(stage=_chunk_label(idx, total, "Tracking face"))
        crops, coverage = mouth_frames(path, chunk_spec, require_motion=require_motion)
        preview = base64.b64encode(cv2.imencode(".png", crops[len(crops) // 2])[1]).decode()
        emit(stage=_chunk_label(idx, total, "Face tracked"), mouth=preview)
        tracked[idx] = (crops, coverage, chunk_spec)

    track_one(anchor_idx, speaker)
    for idx in range(anchor_idx + 1, total):
        prev_box = _edge_box(tracked[idx - 1][2].get("track") or [], from_end=True) if speaker else None
        seed = {"at_ms": chunks[idx][0], "box": prev_box} if prev_box else None
        track_one(idx, seed)
    for idx in range(anchor_idx - 1, -1, -1):
        next_box = _edge_box(tracked[idx + 1][2].get("track") or [], from_end=False) if speaker else None
        seed = {"at_ms": max(chunks[idx][0], chunks[idx][1] - 40), "box": next_box} if next_box else None
        track_one(idx, seed)

    cues = []
    all_warnings = []
    avsr_loaded = None
    whisper_loaded = None
    for idx, (c_start, c_end) in enumerate(chunks):
        crops, coverage, chunk_spec = tracked[idx]
        if mode == "audiovisual":
            emit(stage=_chunk_label(idx, total, "Extracting audio"))
            audio = read_audio(path, chunk_spec)
            if whisper_loaded is None:
                emit(stage=_chunk_label(idx, total, "Loading Whisper"))
                if load_whisper is not None:
                    whisper_loaded = load_whisper(torch, device)
            emit(stage=_chunk_label(idx, total, "Decoding speech"))
            with torch.inference_mode():
                if whisper_loaded is not None:
                    text, alternatives = decode_whisper(torch, audio, device, language, loaded=whisper_loaded)
                else:
                    text, alternatives = decode_whisper(torch, audio, device, language)
            warnings = []
            if chunk_spec.get("low_motion"):
                warnings.append("Low visible mouth movement for selected speaker; transcript came from audio.")
            if coverage < 1:
                warnings.append("Some landmarks were interpolated.")
            all_warnings.extend(warnings)
            cues.append(dict(
                start_ms=c_start,
                end_ms=c_end,
                estimated_transcript=text,
                alternatives=alternatives,
                mode="audiovisual",
                language=language or "auto",
                track=chunk_spec.get("track", []),
                face_coverage=round(coverage, 3),
                warnings=warnings,
            ))
        else:
            if avsr_loaded is None:
                emit(stage=_chunk_label(idx, total, "Loading Auto-AVSR"))
                with torch.inference_mode():
                    avsr_loaded = load_model(torch, device)
            model, tokens = avsr_loaded
            emit(stage=_chunk_label(idx, total, "Decoding speech"))
            with torch.inference_mode():
                candidates = decode_candidates(torch, model, tokens, crops, device)
            warnings = ["Some landmarks were interpolated."] if coverage < 1 else []
            all_warnings.extend(warnings)
            cues.append(dict(
                start_ms=c_start,
                end_ms=c_end,
                estimated_transcript=candidates[0],
                alternatives=candidates[1:],
                mode="lip",
                language="en",
                track=chunk_spec.get("track", []),
                face_coverage=round(coverage, 3),
                warnings=warnings,
            ))

    if device == "cuda":
        torch.cuda.synchronize()
    merged = " ".join(c["estimated_transcript"] for c in cues if c["estimated_transcript"] and c["estimated_transcript"] != "[unclear]")
    avg_cov = round(sum(c["face_coverage"] for c in cues) / len(cues), 3)
    dedup_warnings = list(dict.fromkeys(all_warnings))
    emit(result=dict(
        estimated_transcript=merged or "[unclear]",
        alternatives=cues[0]["alternatives"] if total == 1 else [],
        mode=mode,
        language=language or "auto" if mode == "audiovisual" else "en",
        start_ms=spec["start_ms"],
        end_ms=spec["end_ms"],
        track=cues[0]["track"] if total == 1 else [],
        face_coverage=avg_cov,
        cues=cues,
        elapsed_s=round(perf_counter() - start, 3),
        peak_cuda_mib=round(torch.cuda.max_memory_allocated() / 2**20) if device == "cuda" else None,
        warnings=dedup_warnings,
    ))
