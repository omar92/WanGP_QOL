"""Deterministic subtitle segmentation for WanGP Studio Lip Reading (Phase 5)."""
from __future__ import annotations

import math
import re

SEGMENT_DEFAULTS = {
    "min_ms": 700,
    "pref_min_ms": 1500,
    "pref_max_ms": 4000,
    "max_ms": 6000,
    "max_lines": 2,
    "max_chars_per_line": 42,
    "pause_ms": 350,
}

_SENTENCE_END = re.compile(r"[.!?؟。！？]+[\"')\]”’»]*$")
_CLAUSE_END = re.compile(r"[,;:،؛—–-]+[\"')\]”’»]*$")
_PHRASE_STARTERS = {
    "and", "but", "or", "so", "then", "because", "when", "while", "if", "unless",
    "although", "though", "since", "until", "that", "which", "who", "where",
    "please", "well", "now", "however", "therefore",
    "و", "لكن", "ثم", "أو", "أم", "إذا", "عندما", "لأن", "حيث", "بينما", "حتى",
}
_CLAUSE_STARTERS = _PHRASE_STARTERS | {
    "i", "you", "he", "she", "it", "we", "they", "there", "here",
    "what", "why", "how",
    "i'm", "you're", "he's", "she's", "it's", "we're", "they're",
    "i'll", "you'll", "we'll", "they'll", "i've", "you've", "we've", "they've",
    "أنا", "أنت", "هو", "هي", "نحن", "هم", "ماذا", "لماذا", "كيف", "أين", "متى", "هل",
}
_SUBJECT_PRONOUNS = {"i", "you", "he", "she", "it", "we", "they", "there", "here", "what", "who"}
_TAG_AUXILIARIES = {
    "don't", "doesn't", "didn't", "won't", "wouldn't", "can't", "couldn't", "shouldn't",
    "isn't", "aren't", "wasn't", "weren't", "haven't", "hasn't", "hadn't",
}
_TIGHT_PRE = {
    "a", "an", "the", "my", "your", "his", "her", "its", "our", "their",
    "some", "any", "no", "every", "each", "one", "two", "three", "another", "such",
    "in", "on", "at", "to", "for", "of", "with", "from", "by", "about",
    "into", "onto", "upon", "over", "under", "through", "between", "against",
    "without", "during", "before", "after", "like", "around", "near",
    "is", "are", "was", "were", "be", "been", "being", "am",
    "do", "does", "did", "have", "has", "had",
    "will", "would", "can", "could", "shall", "should", "may", "might", "must",
    "i'm", "you're", "he's", "she's", "it's", "we're", "they're",
    "gonna", "wanna", "gotta", "not",
    "في", "من", "إلى", "على", "عن", "مع", "أن", "إن", "لا", "لم", "لن", "قد", "سوف",
    "هذا", "هذه", "ذلك", "تلك", "كل", "بعض", "أي",
} | _TAG_AUXILIARIES | _SUBJECT_PRONOUNS


def _cfg(config: dict | None) -> dict:
    merged = dict(SEGMENT_DEFAULTS)
    if config:
        merged.update({k: v for k, v in config.items() if v is not None})
    merged["max_chars"] = int(merged["max_lines"]) * int(merged["max_chars_per_line"])
    return merged


def _strip_punct(word: str) -> str:
    return re.sub(r"^[^\w\u0600-\u06FF']+|[^\w\u0600-\u06FF']+$", "", word).casefold()


def _boundary_bonus(prev_word: str, next_word: str) -> float:
    if _SENTENCE_END.search(prev_word):
        return 3.5
    if _CLAUSE_END.search(prev_word):
        return 2.0
    p = _strip_punct(prev_word)
    n = _strip_punct(next_word)
    if n in _TAG_AUXILIARIES and p not in _SUBJECT_PRONOUNS:
        return 1.6
    if p in _TIGHT_PRE:
        # Don't split determiners, prepositions, or auxiliaries from their following word,
        # unless a conjunction starts a new phrase after a pronoun/aux.
        if n in _PHRASE_STARTERS and p in _SUBJECT_PRONOUNS:
            return 0.4
        return -2.4
    if n in _CLAUSE_STARTERS:
        return 1.8
    return 0.0


def validate_segments(
    segments: list[dict],
    original_text: str,
    start_ms: int,
    end_ms: int,
) -> list[dict]:
    """Guarantee chronological non-overlapping bounds and exact word preservation."""
    clean_orig = original_text.split()
    if not clean_orig or end_ms <= start_ms:
        return []
    fallback = [{
        "start_ms": int(start_ms),
        "end_ms": int(end_ms),
        "text": " ".join(clean_orig),
        "timing_source": segments[0].get("timing_source", "chunk") if segments else "chunk",
        **({"words": segments[0]["words"]} if len(segments) == 1 and segments[0].get("words") else {}),
    }]
    if not segments:
        return fallback
    reconstructed: list[str] = []
    prev_end = int(start_ms)
    cleaned: list[dict] = []
    for seg in segments:
        text = " ".join(str(seg.get("text") or "").split())
        if not text:
            continue
        s = int(seg["start_ms"])
        e = int(seg["end_ms"])
        if s < prev_end or e <= s or e > int(end_ms):
            return fallback
        prev_end = e
        reconstructed.extend(text.split())
        item = {
            "start_ms": s,
            "end_ms": e,
            "text": text,
            "timing_source": seg.get("timing_source", "estimated"),
        }
        if seg.get("words"):
            item["words"] = seg["words"]
        cleaned.append(item)
    if not cleaned or reconstructed != clean_orig:
        return fallback
    return cleaned


def _normalize_words(words: list[dict], start_ms: int, end_ms: int) -> list[dict]:
    out: list[dict] = []
    cursor = int(start_ms)
    limit = int(end_ms)
    for raw in words or []:
        text = " ".join(str(raw.get("text") or "").split())
        if not text:
            continue
        ws = max(cursor, min(limit, int(round(raw["start_ms"]))))
        we = max(ws, min(limit, int(round(raw["end_ms"]))))
        if we <= ws:
            we = min(limit, ws + 40)
        if we <= ws:
            if out:
                out[-1]["text"] = f"{out[-1]['text']} {text}"
            continue
        out.append({"text": text, "start_ms": ws, "end_ms": we})
        cursor = ws
    # Ensure non-decreasing end times without dropping words.
    for i in range(1, len(out)):
        if out[i]["start_ms"] < out[i - 1]["start_ms"]:
            out[i]["start_ms"] = out[i - 1]["start_ms"]
        if out[i]["end_ms"] < out[i]["start_ms"]:
            out[i]["end_ms"] = out[i]["start_ms"]
    return out


def segment_timed_words(
    words: list[dict],
    start_ms: int,
    end_ms: int,
    config: dict | None = None,
) -> list[dict]:
    """Build subtitle segments from Whisper word-level timestamps."""
    cfg = _cfg(config)
    norm = _normalize_words(words, start_ms, end_ms)
    if not norm:
        return []
    original_text = " ".join(w["text"] for w in norm)
    if int(end_ms) - int(start_ms) < cfg["min_ms"]:
        return validate_segments([{
            "start_ms": int(start_ms),
            "end_ms": int(end_ms),
            "text": original_text,
            "words": norm,
            "timing_source": "whisper_word",
        }], original_text, start_ms, end_ms)

    groups: list[list[dict]] = []
    cur: list[dict] = []
    for idx, w in enumerate(norm):
        cur.append(w)
        if idx == len(norm) - 1:
            groups.append(cur)
            break
        nxt = norm[idx + 1]
        dur = cur[-1]["end_ms"] - cur[0]["start_ms"]
        chars = sum(len(x["text"]) for x in cur) + max(0, len(cur) - 1)
        gap = max(0, nxt["start_ms"] - w["end_ms"])
        next_chars = chars + 1 + len(nxt["text"])
        next_dur = nxt["end_ms"] - cur[0]["start_ms"]

        sentence_end = bool(_SENTENCE_END.search(w["text"]))
        clause_end = bool(_CLAUSE_END.search(w["text"]))
        starter = _strip_punct(nxt["text"]) in _PHRASE_STARTERS

        should_split = False
        if sentence_end and (dur >= cfg["min_ms"] or gap >= 200):
            should_split = True
        elif gap >= cfg["pause_ms"] and dur >= cfg["min_ms"]:
            should_split = True
        elif clause_end and dur >= cfg["pref_min_ms"]:
            should_split = True
        elif dur >= cfg["pref_max_ms"] and (starter or gap >= 140):
            should_split = True
        elif (next_dur > cfg["max_ms"] or next_chars > cfg["max_chars"]) and dur >= cfg["min_ms"]:
            should_split = True

        if should_split:
            groups.append(cur)
            cur = []

    # Merge tiny trailing/orphan fragments into an adjacent cue if no big pause separates them.
    merged_groups: list[list[dict]] = []
    for grp in groups:
        dur = grp[-1]["end_ms"] - grp[0]["start_ms"]
        if merged_groups and dur < cfg["min_ms"]:
            prev = merged_groups[-1]
            gap = grp[0]["start_ms"] - prev[-1]["end_ms"]
            comb_dur = grp[-1]["end_ms"] - prev[0]["start_ms"]
            comb_chars = sum(len(x["text"]) for x in prev) + sum(len(x["text"]) for x in grp) + len(prev) + len(grp) - 1
            if gap < 600 and comb_dur <= cfg["max_ms"] + 1000 and comb_chars <= cfg["max_chars"] + 16:
                merged_groups[-1] = prev + grp
                continue
        merged_groups.append(grp)

    if len(merged_groups) >= 2:
        first_dur = merged_groups[0][-1]["end_ms"] - merged_groups[0][0]["start_ms"]
        if first_dur < cfg["min_ms"]:
            nxt = merged_groups[1]
            gap = nxt[0]["start_ms"] - merged_groups[0][-1]["end_ms"]
            comb_dur = nxt[-1]["end_ms"] - merged_groups[0][0]["start_ms"]
            if gap < 600 and comb_dur <= cfg["max_ms"] + 1000:
                merged_groups[1] = merged_groups[0] + nxt
                merged_groups.pop(0)

    segments: list[dict] = []
    for i, grp in enumerate(merged_groups):
        if i == 0:
            lead_gap = grp[0]["start_ms"] - int(start_ms)
            seg_start = int(start_ms) if lead_gap < cfg["pause_ms"] else max(int(start_ms), grp[0]["start_ms"] - 80)
        else:
            prev_grp = merged_groups[i - 1]
            gap = max(0, grp[0]["start_ms"] - prev_grp[-1]["end_ms"])
            if gap >= cfg["pause_ms"]:
                pad = min(80, gap // 3)
                seg_start = max(segments[-1]["end_ms"], grp[0]["start_ms"] - pad)
            else:
                seg_start = max(segments[-1]["end_ms"], (prev_grp[-1]["end_ms"] + grp[0]["start_ms"]) // 2)

        if i == len(merged_groups) - 1:
            tail_gap = int(end_ms) - grp[-1]["end_ms"]
            seg_end = int(end_ms) if tail_gap < cfg["pause_ms"] else min(int(end_ms), grp[-1]["end_ms"] + 80)
        else:
            nxt_grp = merged_groups[i + 1]
            gap = max(0, nxt_grp[0]["start_ms"] - grp[-1]["end_ms"])
            if gap >= cfg["pause_ms"]:
                pad = min(80, gap // 3)
                seg_end = min(int(end_ms), grp[-1]["end_ms"] + pad)
            else:
                seg_end = min(int(end_ms), max(seg_start + 40, (grp[-1]["end_ms"] + nxt_grp[0]["start_ms"]) // 2))

        if seg_end <= seg_start:
            seg_end = min(int(end_ms), seg_start + 40)
        segments.append({
            "start_ms": seg_start,
            "end_ms": seg_end,
            "text": " ".join(w["text"] for w in grp),
            "words": grp,
            "timing_source": "whisper_word",
        })

    return validate_segments(segments, original_text, start_ms, end_ms)


def _find_pause_runs(
    activity,
    start_ms: int,
    end_ms: int,
    step_ms: int,
    min_pause_ms: int,
    valid_mask: list[bool] | None = None,
) -> tuple[int, int, list[tuple[int, int]]]:
    """Detect sustained low-activity or missing-face pauses without splitting brief closures."""
    active_start = int(start_ms)
    active_end = int(end_ms)
    min_frames = max(4, int(round(min_pause_ms / max(1, step_ms))))

    if valid_mask:
        n_mask = len(valid_mask)
        # Trim leading/trailing sustained missing-face spans.
        lead = 0
        while lead < n_mask and not valid_mask[lead]:
            lead += 1
        trail = n_mask
        while trail > lead and not valid_mask[trail - 1]:
            trail -= 1
        if lead >= min_frames and (active_end - (start_ms + lead * step_ms)) >= 700:
            active_start = min(active_end - 700, int(start_ms) + lead * step_ms)
        if (n_mask - trail) >= min_frames and ((start_ms + trail * step_ms) - active_start) >= 700:
            active_end = max(active_start + 700, int(start_ms) + trail * step_ms)

    pauses: list[tuple[int, int]] = []
    if activity is not None and len(activity) > 0:
        n = len(activity)
        i = 0
        while i < n:
            val = float(activity[i])
            is_low = math.isfinite(val) and val <= 1.0
            if valid_mask is not None and i < len(valid_mask) and not valid_mask[i]:
                is_low = True
            if not is_low:
                i += 1
                continue
            j = i
            while j < n:
                v = float(activity[j])
                low_j = (math.isfinite(v) and v <= 1.0) or (valid_mask is not None and j < len(valid_mask) and not valid_mask[j])
                if not low_j:
                    break
                j += 1
            if j - i >= min_frames:
                ps = int(start_ms) + i * step_ms
                pe = min(int(end_ms), int(start_ms) + j * step_ms)
                if ps > active_start + 350 and pe < active_end - 350:
                    pauses.append((ps, pe))
            i = j
    elif valid_mask:
        n = len(valid_mask)
        i = 0
        while i < n:
            if valid_mask[i]:
                i += 1
                continue
            j = i
            while j < n and not valid_mask[j]:
                j += 1
            if j - i >= min_frames:
                ps = int(start_ms) + i * step_ms
                pe = min(int(end_ms), int(start_ms) + j * step_ms)
                if ps > active_start + 350 and pe < active_end - 350:
                    pauses.append((ps, pe))
            i = j
    return active_start, active_end, pauses


def segment_from_activity(
    text: str,
    start_ms: int,
    end_ms: int,
    activity=None,
    step_ms: int = 40,
    valid_mask: list[bool] | None = None,
    source: str = "visual_estimated",
    config: dict | None = None,
) -> list[dict]:
    """Split recognized text into natural subtitles using pauses, punctuation, and phrase cues."""
    cfg = _cfg(config)
    words = text.split()
    if not words or int(end_ms) <= int(start_ms):
        return []
    clean_text = " ".join(words)
    if clean_text == "[unclear]":
        return [{
            "start_ms": int(start_ms),
            "end_ms": int(end_ms),
            "text": clean_text,
            "timing_source": source,
        }]

    active_start, active_end, pauses = _find_pause_runs(
        activity, int(start_ms), int(end_ms), step_ms, cfg["pause_ms"], valid_mask=valid_mask,
    )
    active_dur = active_end - active_start

    # Count clear sentence boundaries.
    sent_breaks = [i for i in range(1, len(words)) if _SENTENCE_END.search(words[i - 1])]
    if len(words) <= 3 or (
        active_dur <= cfg["max_ms"]
        and len(clean_text) <= cfg["max_chars"]
        and not pauses
        and len(sent_breaks) == 0
    ):
        return validate_segments([{
            "start_ms": active_start,
            "end_ms": active_end,
            "text": clean_text,
            "timing_source": source if (pauses or active_start != int(start_ms) or active_end != int(end_ms)) else "proportional_estimated",
        }], clean_text, start_ms, end_ms)

    # Cumulative character weights at each word boundary 0..len(words).
    weights = [0.0]
    for w in words:
        weights.append(weights[-1] + max(1, len(w)) + 1.0)
    total_w = weights[-1] or 1.0

    # Build candidate split points from detected pauses snapped to nearby linguistic/punctuation boundaries.
    splits: list[tuple[int, int, int, str]] = []  # (word_idx, pause_start, pause_end, timing_source)
    used_word_idx: set[int] = set()
    for ps, pe in pauses:
        mid = (ps + pe) / 2.0
        frac = (mid - active_start) / max(1, active_dur)
        target_w = frac * total_w
        best_idx = None
        best_score = -1e9
        for wi in range(1, len(words)):
            if wi in used_word_idx:
                continue
            dist = abs(weights[wi] - target_w) / total_w
            if dist > 0.22:
                continue
            score = _boundary_bonus(words[wi - 1], words[wi]) - dist * 8.0
            if score > best_score:
                best_score = score
                best_idx = wi
        if best_idx is not None:
            used_word_idx.add(best_idx)
            splits.append((best_idx, ps, pe, source))

    splits.sort(key=lambda item: item[0])

    # Recursively subdivide any remaining overlong segment (> max_ms, > max_chars,
    # sentence boundary, or > pref_max_ms with a strong clause boundary).
    def build_segments(w_lo: int, w_hi: int, t_lo: int, t_hi: int, t_source: str) -> list[dict]:
        seg_words = words[w_lo:w_hi]
        seg_text = " ".join(seg_words)
        seg_dur = t_hi - t_lo
        has_sentence_break = any(_SENTENCE_END.search(seg_words[k]) for k in range(len(seg_words) - 1))
        has_clause_break = seg_dur > cfg["pref_max_ms"] and any(
            _boundary_bonus(seg_words[k], seg_words[k + 1]) >= 1.5
            for k in range(len(seg_words) - 1)
        )
        if (
            len(seg_words) <= 3
            or seg_dur < cfg["min_ms"] * 2
            or (seg_dur <= cfg["max_ms"] and len(seg_text) <= cfg["max_chars"]
                and not has_sentence_break and not has_clause_break)
        ):
            return [{"start_ms": t_lo, "end_ms": t_hi, "text": seg_text, "timing_source": t_source}]

        local_w0 = weights[w_lo]
        local_span = max(1.0, weights[w_hi] - local_w0)
        best_split = None
        best_score = -1e9
        for wi in range(w_lo + 1, w_hi):
            frac = (weights[wi] - local_w0) / local_span
            d1 = round(seg_dur * frac)
            d2 = seg_dur - d1
            if d1 < cfg["min_ms"] or d2 < cfg["min_ms"]:
                continue
            bonus = _boundary_bonus(words[wi - 1], words[wi])
            if has_clause_break and seg_dur <= cfg["max_ms"] and len(seg_text) <= cfg["max_chars"] and bonus < 1.5:
                continue
            balance = 1.0 - abs(frac - 0.5) * 1.2
            score = bonus + balance
            if score > best_score:
                best_score = score
                best_split = wi
        if best_split is None:
            return [{"start_ms": t_lo, "end_ms": t_hi, "text": seg_text, "timing_source": t_source}]

        frac = (weights[best_split] - local_w0) / local_span
        t_mid = max(t_lo + cfg["min_ms"], min(t_hi - cfg["min_ms"], t_lo + round(seg_dur * frac)))
        sub_src = t_source if t_source != source else "proportional_estimated"
        return (
            build_segments(w_lo, best_split, t_lo, t_mid, sub_src)
            + build_segments(best_split, w_hi, t_mid, t_hi, sub_src)
        )

    final_segments: list[dict] = []
    cur_w = 0
    cur_t = active_start
    for split_w, ps, pe, src in splits:
        if split_w <= cur_w or ps - cur_t < cfg["min_ms"]:
            continue
        # Ensure remaining part also fits minimum duration.
        if active_end - pe < cfg["min_ms"]:
            continue
        final_segments.extend(build_segments(cur_w, split_w, cur_t, ps, src))
        cur_w = split_w
        cur_t = pe

    if cur_w < len(words):
        tail_src = source if splits else "proportional_estimated"
        final_segments.extend(build_segments(cur_w, len(words), cur_t, active_end, tail_src))

    if len(final_segments) == 1 and not pauses and active_start == int(start_ms) and active_end == int(end_ms):
        final_segments[0]["timing_source"] = source if activity is not None else "proportional_estimated"

    return validate_segments(final_segments, clean_text, start_ms, end_ms)
