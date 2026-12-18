"""Visual-only worker helpers. Imported only in the lipread subprocess."""
import base64
import json
from time import perf_counter

import cv2
import numpy as np


class InsufficientFaceCoverage(ValueError):
    """Too few visible frames to decode a visual segment."""


class MultipleFacesDetected(ValueError):
    """Multiple simultaneous faces prevent automatic single-speaker lip reading."""


def usable_single_face_spans(detections, start_ms, min_frames=13, max_bad_streak=2):
    """Split detections into >=min_frames single-face spans and skipped gap intervals.

    Isolated 1-2 frame detection glitches stay inside surrounding spans for landmark
    interpolation; runs of >=3 missing or multi-face frames split the timeline cleanly.
    """
    n = len(detections)
    good_spans = []
    raw_gaps = []
    seg_start = 0
    i = 0
    while i < n:
        if len(detections[i]) == 1:
            i += 1
            continue
        j = i
        multi = 0
        while j < n and len(detections[j]) != 1:
            if len(detections[j]) > 1:
                multi += 1
            j += 1
        if j - i > max_bad_streak:
            if i > seg_start:
                good_spans.append((seg_start, i))
            reason = "multiple faces" if multi >= (max_bad_streak + 1) or multi >= (j - i - multi) else "no clear face"
            raw_gaps.append((i, j, reason))
            seg_start = j
        i = j
    if seg_start < n:
        good_spans.append((seg_start, n))

    kept = []
    for a, b in good_spans:
        while a < b and len(detections[a]) != 1:
            a += 1
        while b > a and len(detections[b - 1]) != 1:
            b -= 1
        if b - a >= min_frames:
            single = sum(len(detections[k]) == 1 for k in range(a, b))
            if single / (b - a) >= 0.8:
                kept.append((a, b))
                continue
        if b > a:
            raw_gaps.append((a, b, "no clear face"))

    raw_gaps.sort(key=lambda g: g[0])
    merged_gaps = []
    for ga, gb, reason in raw_gaps:
        if merged_gaps and ga <= merged_gaps[-1][1]:
            pa, pb, preason = merged_gaps[-1]
            combined = "multiple faces" if ("multiple faces" in (preason, reason)) else reason
            merged_gaps[-1] = (pa, max(pb, gb), combined)
        else:
            merged_gaps.append((ga, gb, reason))

    skipped_intervals = [
        (start_ms + ga * 40, start_ms + gb * 40, reason)
        for ga, gb, reason in merged_gaps
        if gb > ga
    ]
    return kept, skipped_intervals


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


def selected_track(frames, detections, spec, stop_on_loss=True):
    choice = spec["speaker"]
    anchor = max(0, min(len(frames)-1, round((choice["at_ms"] - spec["start_ms"]) / 40)))
    box = transform_box(choice["box"], spec["display"])
    track = [None] * len(frames)
    first = match(box, detections[anchor], True)
    if first is None and not stop_on_loss:
        for off in (1, -1, 2, -2):
            cand = anchor + off
            if 0 <= cand < len(frames):
                m = match(box, detections[cand], True)
                if m is not None:
                    anchor, first = cand, m
                    break
    if first is None:
        raise ValueError("No face in the selected area. Pause on a clearer frame and select again.")
    track[anchor] = first
    # Check adjacent scene changes in both directions from the chosen frame.
    thumbs = [cv2.resize(frame, (32, 32), interpolation=cv2.INTER_AREA) for frame in frames]
    stops = {}
    for step in (-1, 1):
        direction = "backward" if step < 0 else "forward"
        previous, gap, last_good = box_for(first), 0, anchor
        for i in range(anchor + step, len(frames) if step > 0 else -1, step):
            stamp = (spec["start_ms"] + i*40) / 1000
            if cv2.absdiff(thumbs[i], thumbs[i-step]).mean() > 38:
                if stop_on_loss:
                    raise ValueError(f"Scene change near {stamp:.2f}s. Shorten the range.")
                stops[direction] = (last_good, "scene change")
                break
            try:
                current = match(previous, detections[i])
            except ValueError as exc:
                if stop_on_loss:
                    raise ValueError(f"At {stamp:.2f}s: {exc}") from None
                stops[direction] = (last_good, "faces overlapped")
                break
            if current is None:
                gap += 1
                if gap > 2:
                    if stop_on_loss:
                        raise ValueError(f"Speaker lost near {stamp:.2f}s. Shorten the range or reselect.")
                    stops[direction] = (last_good, "speaker left view")
                    break
                continue
            previous, gap, last_good = box_for(current), 0, i
            track[i] = current
    if stops:
        spec["track_stops"] = stops
    return track


def dedupe_faces(faces):
    """Drop MediaPipe ghost duplicates enclosing the same tighter tracked face."""
    if len(faces) <= 1:
        return faces
    items = sorted(((box_for(f), f) for f in faces), key=lambda pair: float(pair[0][2] * pair[0][3]))
    kept = []
    for box, face in items:
        a1 = float(box[2] * box[3])
        is_dup = False
        for kbox, _ in kept:
            x1 = max(float(box[0]), float(kbox[0]))
            y1 = max(float(box[1]), float(kbox[1]))
            x2 = min(float(box[0] + box[2]), float(kbox[0] + kbox[2]))
            y2 = min(float(box[1] + box[3]), float(kbox[1] + kbox[3]))
            inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
            a2 = float(kbox[2] * kbox[3])
            iou = inter / max(1.0, a1 + a2 - inter)
            contain = inter / max(1.0, min(a1, a2))
            if iou >= 0.35 or contain >= 0.75:
                is_dup = True
                break
        if not is_dup:
            kept.append((box, face))
    return [face for _, face in kept]


def detect(frames, spec):
    import mediapipe as mp
    results = []
    limit = 5 if spec.get("preview") or spec.get("speaker") else 2
    with mp.solutions.face_mesh.FaceMesh(max_num_faces=limit, static_image_mode=len(frames)==1) as tracker:
        for frame in frames:
            faces = tracker.process(frame).multi_face_landmarks or []
            pts = [np.array([(p.x, p.y) for p in face.landmark]) * 640 for face in faces]
            results.append(dedupe_faces(pts))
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


def _segment_mod():
    try:
        from . import lipread_segment
    except ImportError:
        import lipread_segment
    return lipread_segment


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


def visual_activity(crops, track, openings_seq):
    """Compute per-frame (40 ms) mouth pixel + landmark velocity; mask missing faces."""
    if len(crops) < 2:
        return np.array([])
    center_crop = crops[:, 30:58, 20:68]
    activity = np.mean(np.abs(np.diff(center_crop.astype(np.int16), axis=0)), axis=tuple(range(1, center_crop.ndim)))
    if not len(activity):
        return activity
    activity = activity / max(1.0, float(np.percentile(activity, 75)) * 0.45)
    if len(openings_seq) == len(crops):
        diffs = np.array([
            0.0 if (openings_seq[i] is None or openings_seq[i + 1] is None)
            else abs(openings_seq[i + 1] - openings_seq[i])
            for i in range(len(openings_seq) - 1)
        ], dtype=float)
        valid_diffs = diffs[diffs > 0]
        if len(valid_diffs):
            open_act = diffs / max(0.004, float(np.percentile(valid_diffs, 75)) * 0.45)
            activity = np.maximum(activity, open_act)
    if len(track) == len(crops):
        activity[[box is None for box in track[1:]]] = np.inf
    return activity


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

    skip_ranges = []
    pause_ranges = []
    split_parts = {}
    all_warnings = []
    tracked = [None] * total
    require_motion = mode == "lip" and total == 1

    def _format_gap_warnings(items, fmt):
        if not items:
            return []
        ordered = sorted(items, key=lambda x: x[0])
        merged = []
        for s_ms, e_ms, reason in ordered:
            if merged and s_ms <= merged[-1][1] and reason == merged[-1][2]:
                merged[-1] = (merged[-1][0], max(merged[-1][1], e_ms), reason)
            else:
                merged.append((s_ms, e_ms, reason))
        return [fmt(s_ms, e_ms, reason) for s_ms, e_ms, reason in merged]

    def track_one(idx, chunk_speaker, is_seam=False):
        c_start, c_end = chunks[idx]
        chunk_spec = dict(spec, start_ms=c_start, end_ms=c_end, speaker=chunk_speaker,
                          allow_split=(not chunk_speaker), allow_partial_track=bool(chunk_speaker))
        if "display" in chunk_spec:
            chunk_spec["track"] = []
        emit(stage=_chunk_label(idx, total, "Tracking face"))
        try:
            crops, coverage = mouth_frames(path, chunk_spec, require_motion=require_motion)
        except (InsufficientFaceCoverage, MultipleFacesDetected) as exc:
            if is_seam and chunk_speaker:
                return _handle_untracked_chunk(idx, c_start, c_end, "selected speaker not visible")
            if speaker or mode != "lip" or total == 1:
                raise
            reason = "multiple faces detected" if isinstance(exc, MultipleFacesDetected) else "face visible in under 80% of frames"
            skip_ranges.append((c_start, c_end, reason))
            return None
        except ValueError:
            if is_seam and chunk_speaker:
                return _handle_untracked_chunk(idx, c_start, c_end, "selected speaker not visible")
            raise
        if chunk_spec.get("split_segments"):
            for gs, ge, reason in chunk_spec.get("skipped_intervals") or []:
                skip_ranges.append((gs, ge, reason))
            preview_crops = None
            for sa, sb, sub_crops, sub_cov, sub_spec in chunk_spec["split_segments"]:
                split_parts[sa] = (sb, sub_crops, sub_cov, sub_spec)
                if preview_crops is None and len(sub_crops):
                    preview_crops = sub_crops
            if preview_crops is not None:
                preview = base64.b64encode(cv2.imencode(".png", preview_crops[len(preview_crops) // 2])[1]).decode()
                emit(stage=_chunk_label(idx, total, "Face tracked"), mouth=preview)
            return chunk_spec
        if mode == "audiovisual" and chunk_spec.get("skipped_intervals"):
            pause_ranges.extend(chunk_spec["skipped_intervals"])
        if len(crops):
            preview = base64.b64encode(cv2.imencode(".png", crops[len(crops) // 2])[1]).decode()
            emit(stage=_chunk_label(idx, total, "Face tracked"), mouth=preview)
        tracked[idx] = (crops, coverage, chunk_spec)
        return chunk_spec

    def _handle_untracked_chunk(idx, c_start, c_end, reason):
        if mode == "audiovisual":
            pause_ranges.append((c_start, c_end, reason))
            n_frames = max(1, round((c_end - c_start) / 40))
            tracked[idx] = (np.empty((0, 88, 88, 3), dtype=np.uint8), 0.0, {"track": [None] * n_frames, "track_stops": {"forward": (0, reason), "backward": (0, reason)}})
        else:
            skip_ranges.append((c_start, c_end, reason))
        return None

    if mode != "audio":
        anchor_spec = track_one(anchor_idx, speaker)
        fwd_stops = set((anchor_spec or {}).get("track_stops", {}).keys())
        fwd_active = speaker is None or "forward" not in fwd_stops
        for idx in range(anchor_idx + 1, total):
            if speaker:
                prev_spec = tracked[idx - 1][2] if tracked[idx - 1] is not None else None
                prev_box = _edge_box(prev_spec.get("track") or [], from_end=True) if (fwd_active and prev_spec) else None
                if not prev_box or "forward" in (prev_spec or {}).get("track_stops", {}):
                    fwd_active = False
                    _handle_untracked_chunk(idx, chunks[idx][0], chunks[idx][1], "selected speaker not visible")
                    continue
                res_spec = track_one(idx, {"at_ms": chunks[idx][0], "box": prev_box}, is_seam=True)
                if res_spec is None or "forward" in res_spec.get("track_stops", {}):
                    fwd_active = False
            else:
                track_one(idx, None)
        bwd_active = speaker is None or "backward" not in fwd_stops
        for idx in range(anchor_idx - 1, -1, -1):
            if speaker:
                next_spec = tracked[idx + 1][2] if tracked[idx + 1] is not None else None
                next_box = _edge_box(next_spec.get("track") or [], from_end=False) if (bwd_active and next_spec) else None
                if not next_box or "backward" in (next_spec or {}).get("track_stops", {}):
                    bwd_active = False
                    _handle_untracked_chunk(idx, chunks[idx][0], chunks[idx][1], "selected speaker not visible")
                    continue
                res_spec = track_one(idx, {"at_ms": max(chunks[idx][0], chunks[idx][1] - 40), "box": next_box}, is_seam=True)
                if res_spec is None or "backward" in res_spec.get("track_stops", {}):
                    bwd_active = False
            else:
                track_one(idx, None)

    first_ms = spec["start_ms"]
    track = []
    openings_seq = []
    activity = np.array([])
    has_gaps = bool(skip_ranges or split_parts)
    partial = {}
    low_motion = False
    if has_gaps:
        # A gap breaks context. Decode surviving continuous segments independently in source time.
        for (a, b), entry in zip(chunks, tracked):
            if entry is not None:
                partial[a] = (b, entry[0], entry[2])
        for sa, (sb, sub_crops, _cov, sub_spec) in split_parts.items():
            partial[sa] = (sb, sub_crops, sub_spec)
        if not partial:
            raise InsufficientFaceCoverage("No consistent face in any section. Try a shorter frontal view.")
        if all(entry[2].get("low_motion") for entry in partial.values()):
            raise ValueError("Too little visible mouth movement to estimate speech.")
        ranges = [(a, partial[a][0], a, partial[a][0]) for a in sorted(partial)]
    elif mode != "audio":
        track = [box for _, _, chunk in tracked for box in chunk.get("track", [])]
        openings_seq = [val for _, _, chunk in tracked for val in chunk.get("openings", [])]
        low_motion = any(entry[2].get("low_motion") for entry in tracked)
        if mode == "lip":
            crops = np.concatenate([entry[0] for entry in tracked]) if total > 1 else tracked[0][0]
            if total > 1 and low_motion:
                raise ValueError("Too little visible mouth movement to estimate speech.")
            activity = visual_activity(crops, track, openings_seq)
        del tracked
    if audio is not None:
        activity = audio_activity(audio)
    if not has_gaps:
        ranges = speech_ranges(chunks, activity)
    seg_mod = _segment_mod()
    total = len(ranges)
    cues = []
    skipped_warnings = _format_gap_warnings(
        skip_ranges, lambda gs, ge, reason: f"Skipped {gs/1000:.3f}–{ge/1000:.3f} s ({reason}).",
    )
    paused_warnings = _format_gap_warnings(
        pause_ranges,
        lambda gs, ge, reason: (
            f"Face tracking paused during {gs/1000:.3f}–{ge/1000:.3f} s ({reason}). "
            "Transcript came from the full soundtrack."
        ),
    )
    all_warnings = skipped_warnings + paused_warnings + all_warnings
    loaded = None
    prev_chunk_text = ""
    prev_chunk_end = None
    for idx, (a,b,left,right) in enumerate(ranges):
        if prev_chunk_end is not None and a > prev_chunk_end:
            prev_chunk_text = ""
        warnings = []
        words = None
        if audio is not None:
            segment = audio[(left-first_ms)*16:(right-first_ms)*16]
            if not len(segment) or (total > 1 and np.max(np.abs(segment)) < 1e-5):
                all_warnings.append("Skipped a silent or empty audio range.")
                prev_chunk_text = ""
                prev_chunk_end = None
                continue
            if loaded is None and load_whisper is not None:
                emit(stage=_chunk_label(idx,total,"Loading Whisper"))
                loaded = load_whisper(torch, device)
            emit(stage=_chunk_label(idx,total,"Decoding speech"))
            with torch.inference_mode():
                if load_whisper is not None:
                    kwargs = {"loaded": loaded} if loaded is not None else {}
                    decoded_wh = decode_whisper(torch, segment, device, language, return_words=True, **kwargs)
                    text, alternatives, words = decoded_wh
                else:
                    text, alternatives = decode_whisper(torch, segment, device, language)
            if mode == "audiovisual" and low_motion:
                warnings.append("Low visible mouth movement. Transcript came from the full soundtrack.")
        else:
            if loaded is None:
                emit(stage=_chunk_label(idx,total,"Loading Auto-AVSR"))
                with torch.inference_mode():
                    loaded = load_model(torch, device)
            emit(stage=_chunk_label(idx,total,"Decoding speech"))
            if has_gaps:
                _, crops, chunk = partial[a]
                track = chunk.get("track", [])
                openings_seq = chunk.get("openings", [])
                first_ms = a
                activity = visual_activity(crops, track, openings_seq)
            start_frame = round((left-first_ms)/40)
            end_frame = min(start_frame+400, round((right-first_ms)/40))
            with torch.inference_mode():
                text, *alternatives = decode_candidates(torch, *loaded, crops[start_frame:end_frame], device)
        raw_chunk_text = text
        if left < a and prev_chunk_text:
            before_count = len(text.split())
            text = remove_overlap(prev_chunk_text, text)
            removed = before_count - len(text.split())
            alternatives = [remove_overlap(prev_chunk_text, alt) for alt in alternatives]
            if words is not None and removed > 0:
                words = words[removed:]
        prev_chunk_text = raw_chunk_text
        prev_chunk_end = b
        if words is not None:
            shifted_words = [
                {"text": w["text"], "start_ms": left + int(w["start_ms"]), "end_ms": left + int(w["end_ms"])}
                for w in words
            ]
            if " ".join(w["text"] for w in shifted_words).split() != text.split():
                shifted_words = None
        else:
            shifted_words = None

        boxes = track[round((a-first_ms)/40):round((b-first_ms)/40)]
        valid_mask = [box is not None for box in boxes] if (mode != "audio" and boxes) else None
        if shifted_words:
            sub_segments = seg_mod.segment_timed_words(shifted_words, a, b)
        else:
            act_slice = None
            if len(activity):
                act_lo = max(0, round((a - first_ms) / 40))
                act_hi = max(act_lo, round((b - first_ms) / 40))
                act_slice = activity[act_lo:act_hi]
            seg_source = "audio_estimated" if audio is not None else "visual_estimated"
            sub_segments = seg_mod.segment_from_activity(
                text, a, b, activity=act_slice, step_ms=40, valid_mask=valid_mask, source=seg_source,
            )
        if not sub_segments:
            sub_segments = [{"start_ms": a, "end_ms": b, "text": text, "timing_source": "chunk"}]

        chunk_lang = "en" if mode == "lip" else language or "auto"
        for sub in sub_segments:
            sa, sb = sub["start_ms"], sub["end_ms"]
            sub_boxes = track[round((sa - first_ms) / 40):round((sb - first_ms) / 40)] if mode != "audio" else []
            coverage = None
            sub_warnings = list(warnings)
            if mode != "audio":
                coverage = round(sum(box is not None for box in sub_boxes) / len(sub_boxes), 3) if sub_boxes else 1.0
                if coverage < 1:
                    sub_warnings.append("Some landmarks were interpolated.")
            all_warnings.extend(sub_warnings)
            cue_item = dict(
                start_ms=sa,
                end_ms=sb,
                estimated_transcript=sub["text"],
                alternatives=alternatives if len(sub_segments) == 1 else [],
                mode=mode,
                language=chunk_lang,
                track=sub_boxes,
                face_coverage=coverage,
                timing_source=sub.get("timing_source", "estimated"),
                warnings=sub_warnings,
            )
            if sub.get("words"):
                cue_item["words"] = sub["words"]
            cues.append(cue_item)

    if not cues:
        raise ValueError("No audible speech in this range. Try lip motion only.")
    if device == "cuda":
        torch.cuda.synchronize()
    merged = " ".join(c["estimated_transcript"] for c in cues if c["estimated_transcript"] and c["estimated_transcript"] != "[unclear]")
    avg_cov = round(sum(box is not None for box in track)/len(track),3) if track else None
    if has_gaps:
        avg_cov = None  # Per-cue coverage excludes gaps. Do not claim full-video coverage.
    dedup_warnings = list(dict.fromkeys(all_warnings))
    emit(result=dict(
        estimated_transcript=merged or "[unclear]",
        alternatives=cues[0]["alternatives"] if total == 1 else [],
        mode=mode,
        language=cues[0]["language"],
        start_ms=spec["start_ms"],
        end_ms=spec["end_ms"],
        track=cues[0]["track"] if total == 1 and not has_gaps else [],
        face_coverage=avg_cov,
        cues=cues,
        elapsed_s=round(perf_counter() - start, 3),
        peak_cuda_mib=round(torch.cuda.max_memory_allocated() / 2**20) if device == "cuda" else None,
        warnings=dedup_warnings,
    ))
