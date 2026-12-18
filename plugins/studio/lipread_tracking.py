"""Visual-only worker helpers. Imported only in the lipread subprocess."""
import base64
import json
from time import perf_counter

import cv2
import numpy as np


class InsufficientFaceCoverage(ValueError):
    """Too few visible frames to decode a visual segment."""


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


def speech_ranges(chunks, activity):
    """Move internal boundaries toward 240 ms pauses, with context at hard cuts.

    Activity is sampled every 40 ms. Return non-overlapping subtitle ranges
    and separate decoder ranges, each bounded by the model's 16 second limit.
    """
    start, end = chunks[0][0], chunks[-1][1]
    if len(chunks) == 1:
        return [(start, end, start, end)]
    # Reserve headroom for edits even when the original duration is a
    # multiple of 16 seconds. Never emit an extra tiny trailing cue.
    count = (end-start+14999)//15000
    edges = [start]
    pads = [0]
    for i in range(1, count):
        ideal = start + round((end-start)*i/count)
        remaining = count-i
        lo = max(edges[-1]+520, end-remaining*15520, ideal-1600)
        hi = min(edges[-1]+15520, end-remaining*520, ideal+1600)
        candidates = []
        for k in range(max(3,(lo-start+39)//40), min(len(activity)-2,(hi-start)//40+1)):
            window = activity[k-3:k+3]
            if np.isfinite(window).all() and np.max(window) <= 1:
                candidates.append(start+k*40)
        if candidates:
            edges.append(min(candidates, key=lambda t:abs(t-ideal)))
            pads.append(0)
        else:
            edges.append(max(lo, min(ideal, hi)))
            pads.append(240)
    edges.append(end)
    pads.append(0)
    return [(a,b,a-pads[i],b+pads[i+1]) for i,(a,b) in enumerate(zip(edges, edges[1:]))]


def remove_overlap(previous, text):
    # Only remove exact multi-word matches at overlapping decoder windows.
    a, b = previous.split(), text.split()
    for n in range(min(4, len(a), len(b)-1), 1, -1):
        if [w.casefold() for w in a[-n:]] == [w.casefold() for w in b[:n]]:
            return " ".join(b[n:])
    return text


def audio_activity(audio):
    samples = audio[:len(audio)//640*640].reshape(-1,640)
    if not len(samples):
        return np.array([])
    rms = np.sqrt(np.mean(samples**2, axis=1))
    return rms / max(.0001, float(np.percentile(rms, 80))*.12)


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
    # Keep internal video reads aligned to the 25 fps sampling grid.
    origin = spec["start_ms"]
    boundaries = [origin] + [origin + 40*round((b-origin)/40) for _, b in chunks[:-1]] + [spec["end_ms"]]
    chunks = list(zip(boundaries, boundaries[1:]))
    total = len(chunks)

    audio = None
    if mode != "lip":
        emit(stage="Finding audio pauses")
        audio = read_audio(path, spec)

    # Lip or audiovisual mode: track chunks around the anchored speaker when given.
    anchor_idx = 0
    speaker = spec.get("speaker")
    if speaker:
        for idx, (c_start, c_end) in enumerate(chunks):
            if c_start <= speaker["at_ms"] < c_end:
                anchor_idx = idx
                break

    skipped = []
    tracked = [None] * total
    require_motion = mode == "lip" and total == 1

    def track_one(idx, chunk_speaker):
        c_start, c_end = chunks[idx]
        chunk_spec = dict(spec, start_ms=c_start, end_ms=c_end, speaker=chunk_speaker)
        if "display" in chunk_spec:
            chunk_spec["track"] = []
        emit(stage=_chunk_label(idx, total, "Tracking face"))
        try:
            crops, coverage = mouth_frames(path, chunk_spec, require_motion=require_motion)
        except InsufficientFaceCoverage:
            if speaker or mode != "lip" or total == 1:
                raise
            skipped.append(f"Skipped {c_start/1000:.3f}–{c_end/1000:.3f} s (face visible in under 80% of frames).")
            return
        preview = base64.b64encode(cv2.imencode(".png", crops[len(crops) // 2])[1]).decode()
        emit(stage=_chunk_label(idx, total, "Face tracked"), mouth=preview)
        tracked[idx] = (crops, coverage, chunk_spec)

    if mode != "audio":
        track_one(anchor_idx, speaker)
        for idx in range(anchor_idx + 1, total):
            prev_box = _edge_box(tracked[idx - 1][2].get("track") or [], from_end=True) if speaker else None
            seed = {"at_ms": chunks[idx][0], "box": prev_box} if prev_box else None
            track_one(idx, seed)
        for idx in range(anchor_idx - 1, -1, -1):
            next_box = _edge_box(tracked[idx + 1][2].get("track") or [], from_end=False) if speaker else None
            seed = {"at_ms": max(chunks[idx][0], chunks[idx][1] - 40), "box": next_box} if next_box else None
            track_one(idx, seed)

    first_ms = spec["start_ms"]
    track = []
    if skipped:
        # A gap breaks context. Decode surviving chunks independently in source time.
        partial = {a: entry for (a, _), entry in zip(chunks, tracked) if entry is not None}
        if not partial:
            raise InsufficientFaceCoverage("No consistent face in any section. Try a shorter frontal view.")
        if all(entry[2].get("low_motion") for entry in partial.values()):
            raise ValueError("Too little visible mouth movement to estimate speech.")
        ranges = [(a,b,a,b) for a,b in chunks if a in partial]
    elif mode != "audio":
        track = [box for _, _, chunk in tracked for box in chunk.get("track", [])]
        crops = np.concatenate([entry[0] for entry in tracked]) if total > 1 else tracked[0][0]
        if total > 1 and mode == "lip" and all(entry[2].get("low_motion") for entry in tracked):
            raise ValueError("Too little visible mouth movement to estimate speech.")
        # Frame-to-frame changes in the aligned central mouth region. Ignore gaps.
        center = crops[:, 30:58, 20:68]
        activity = np.mean(np.abs(np.diff(center.astype(np.int16),axis=0)), axis=tuple(range(1,center.ndim)))
        if len(activity):
            activity = activity / max(1., float(np.percentile(activity,75))*.45)
            if len(track) == len(crops):
                activity[[box is None for box in track[1:]]] = np.inf
        low_motion = any(entry[2].get("low_motion") for entry in tracked)
        del tracked
    if audio is not None:
        activity = audio_activity(audio)
    if not skipped:
        ranges = speech_ranges(chunks, activity)
    total = len(ranges)
    cues = []
    all_warnings = skipped.copy()
    loaded = None
    for idx, (a,b,left,right) in enumerate(ranges):
        warnings = []
        if audio is not None:
            segment = audio[(left-first_ms)*16:(right-first_ms)*16]
            if not len(segment) or (total > 1 and np.max(np.abs(segment)) < 1e-5):
                all_warnings.append("Skipped a silent or empty audio range.")
                continue
            if loaded is None and load_whisper is not None:
                emit(stage=_chunk_label(idx,total,"Loading Whisper"))
                loaded = load_whisper(torch, device)
            emit(stage=_chunk_label(idx,total,"Decoding speech"))
            with torch.inference_mode():
                kwargs = {"loaded":loaded} if loaded is not None else {}
                text, alternatives = decode_whisper(torch, segment, device, language, **kwargs)
            if mode == "audiovisual" and low_motion:
                warnings.append("Low visible mouth movement. Transcript came from the full soundtrack.")
        else:
            if loaded is None:
                emit(stage=_chunk_label(idx,total,"Loading Auto-AVSR"))
                with torch.inference_mode():
                    loaded = load_model(torch, device)
            emit(stage=_chunk_label(idx,total,"Decoding speech"))
            if skipped:
                crops, _, chunk = partial[a]
                track = chunk.get("track", [])
                first_ms = a
            start_frame = round((left-first_ms)/40)
            end_frame = min(start_frame+400, round((right-first_ms)/40))
            with torch.inference_mode():
                text, *alternatives = decode_candidates(torch, *loaded, crops[start_frame:end_frame], device)
        if left < a:
            previous = cues[-1]["estimated_transcript"]
            text = remove_overlap(previous, text)
            alternatives = [remove_overlap(previous, alt) for alt in alternatives]
        boxes = track[round((a-first_ms)/40):round((b-first_ms)/40)]
        coverage = None
        if mode != "audio":
            coverage = round(sum(box is not None for box in boxes)/len(boxes),3) if boxes else 1.
            if coverage < 1:
                warnings.append("Some landmarks were interpolated.")
        all_warnings.extend(warnings)
        cues.append(dict(start_ms=a, end_ms=b, estimated_transcript=text, alternatives=alternatives,
                         mode=mode, language="en" if mode=="lip" else language or "auto",
                         track=boxes, face_coverage=coverage, warnings=warnings))

    if not cues:
        raise ValueError("No audible speech in this range. Try lip motion only.")
    if device == "cuda":
        torch.cuda.synchronize()
    merged = " ".join(c["estimated_transcript"] for c in cues if c["estimated_transcript"] and c["estimated_transcript"] != "[unclear]")
    avg_cov = round(sum(box is not None for box in track)/len(track),3) if track else None
    if skipped:
        avg_cov = None  # Per-cue coverage excludes gaps. Do not claim full-video coverage.
    dedup_warnings = list(dict.fromkeys(all_warnings))
    emit(result=dict(
        estimated_transcript=merged or "[unclear]",
        alternatives=cues[0]["alternatives"] if total == 1 else [],
        mode=mode,
        language=cues[0]["language"],
        start_ms=spec["start_ms"],
        end_ms=spec["end_ms"],
        track=cues[0]["track"] if total == 1 and not skipped else [],
        face_coverage=avg_cov,
        cues=cues,
        elapsed_s=round(perf_counter() - start, 3),
        peak_cuda_mib=round(torch.cuda.max_memory_allocated() / 2**20) if device == "cuda" else None,
        warnings=dedup_warnings,
    ))
