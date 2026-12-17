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


def run(path, spec, read_frames, mouth_frames, load_model, decode):
    start = perf_counter()
    if spec.get("preview"):
        frames = read_frames(path, spec)
        faces = detect(frames, spec)[0]
        emit(boxes=[transform_box(box_for(face), spec["display"], True) for face in faces])
        return
    emit(stage="Tracking face")
    crops, coverage = mouth_frames(path, spec)
    # A representative aligned input crop for each cue, without writing images to disk.
    preview = base64.b64encode(cv2.imencode(".png", crops[len(crops)//2])[1]).decode()
    emit(stage="Loading Auto-AVSR", mouth=preview)
    import torch
    device = "cuda" if torch.cuda.is_available() else "cpu"
    with torch.inference_mode():
        model, tokens = load_model(torch, device)
        emit(stage="Decoding speech")
        text = decode(torch, model, tokens, crops, device)
    if device == "cuda":
        torch.cuda.synchronize()
    emit(result=dict(estimated_transcript=text, start_ms=spec["start_ms"], end_ms=spec["end_ms"],
                     track=spec["track"],
                     face_coverage=round(coverage, 3), elapsed_s=round(perf_counter()-start, 3),
                     peak_cuda_mib=round(torch.cuda.max_memory_allocated()/2**20) if device=="cuda" else None,
                     warnings=["Some landmarks were interpolated."] if coverage < 1 else []))
