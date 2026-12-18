"""Standalone Studio experiment. Run with the WanGP Python environment."""
import argparse
import hashlib
from functools import lru_cache
from importlib.util import find_spec
import json
from pathlib import Path
import shutil
import subprocess
import sys
from time import perf_counter

APP_ROOT = Path(__file__).resolve().parents[2]
ROOT = Path(__file__).resolve().parent / ".lipread"
SOURCE = ROOT / "auto_avsr"
WEIGHTS = ROOT / "english.pth"
REVISION = "182b62837773ab01052d4ac21ef1d2203ea7d267"
SHA256 = "fbf7cd70ff1c0e694b3030fb779dbb4570f04e4b841d62f9296c229e94878ddb"
MIN_MS = 520
CHUNK_MAX_MS = 16000
RANGE_MAX_MS = 600_000
LOCAL_WHISPER_DIR = APP_ROOT / "ckpts" / "whisper-large-v3"
WHISPER_PROC_DIR = ROOT / "whisper-processor"
WHISPER_MODEL_DIR = ROOT / "whisper-model"
WHISPER_PROC_FILES = (
    "preprocessor_config.json",
    "tokenizer.json",
    "tokenizer_config.json",
    "vocab.json",
    "merges.txt",
    "normalizer.json",
    "added_tokens.json",
    "special_tokens_map.json",
    "generation_config.json",
)
WHISPER_LANGUAGES = (
    ("auto", "Auto-detect"),
    ("en", "English"),
    ("ar", "Arabic"),
    ("fr", "French"),
    ("es", "Spanish"),
    ("de", "German"),
    ("zh", "Chinese"),
    ("ja", "Japanese"),
)


def verify(path):
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != SHA256:
            raise ValueError("Auto-AVSR checkpoint checksum mismatch. Run --setup.")


def setup():
    ROOT.mkdir(exist_ok=True)
    if not SOURCE.exists():
        subprocess.run(["git", "clone", "--no-checkout", "https://github.com/mpc001/auto_avsr", SOURCE], check=True)
    subprocess.run(["git", "-C", SOURCE, "checkout", "--detach", REVISION], check=True)
    subprocess.run([sys.executable, "-m", "pip", "install", "--target", ROOT / "deps",
                    "--no-deps", "--upgrade", "mediapipe==0.10.21", "protobuf==4.25.8"], check=True)
    if WEIGHTS.exists():
        try:
            verify(WEIGHTS)
            return
        except ValueError:
            pass
    part = ROOT / "english.part"
    name = "vsr_trlrs2lrs3vox2avsp_base"
    subprocess.run(["curl.exe", "-fL", "--retry", "3", "-o", part,
                    f"https://huggingface.co/PLB/{name}/resolve/main/{name}.pth"], check=True)
    verify(part)
    part.replace(WEIGHTS)


@lru_cache(maxsize=64)
def _component_ok(path, size, revision):
    if not size:
        return False
    try:
        if path.suffix == ".json":
            return bool(json.loads(path.read_text(encoding="utf8")))
        if path.suffix == ".safetensors":
            from safetensors import safe_open
            with safe_open(str(path), framework="numpy") as weights:
                return bool(weights.keys())
        return bool(path.read_text(encoding="utf8").strip())
    except Exception:
        return False


def component_ok(path):
    try:
        stat = path.stat()
        return _component_ok(path, stat.st_size, stat.st_mtime_ns)
    except OSError:
        return False


def has_local_whisper_weights():
    return all(component_ok(LOCAL_WHISPER_DIR / name) for name in ("model.safetensors", "config.json"))


def whisper_dirs():
    if has_local_whisper_weights():
        return LOCAL_WHISPER_DIR, WHISPER_PROC_DIR
    return WHISPER_MODEL_DIR, WHISPER_MODEL_DIR


def whisper_ready():
    missing = []
    if not shutil.which("ffmpeg"):
        missing.append("ffmpeg")
    for name in ("torch", "transformers", "numpy"):
        if not find_spec(name):
            missing.append(name)
    reuses_local = has_local_whisper_weights()
    model_dir, proc_dir = whisper_dirs()
    required = ("preprocessor_config.json", "tokenizer_config.json", "vocab.json",
                "merges.txt", "generation_config.json")
    absent = [name for name in required if not component_ok(proc_dir / name)]
    if absent:
        missing.append("Whisper processor: " + ", ".join(absent))
    if not reuses_local and not all(component_ok(model_dir / name) for name in ("model.safetensors", "config.json")):
        missing.append("Whisper model (whisper-large-v3-turbo)")
    estimate = 3_500_000 if reuses_local else 1_620_000_000
    return not missing, missing, estimate if missing else 0, reuses_local


def setup_audio(emit=None):
    ROOT.mkdir(exist_ok=True)
    from huggingface_hub import hf_hub_download, snapshot_download

    if has_local_whisper_weights():
        if emit:
            emit(stage="Downloading Whisper processor")
        WHISPER_PROC_DIR.mkdir(parents=True, exist_ok=True)
        for name in WHISPER_PROC_FILES:
            dest = WHISPER_PROC_DIR / name
            if component_ok(dest):
                continue
            try:
                hf_hub_download(repo_id="openai/whisper-large-v3", filename=name, local_dir=str(WHISPER_PROC_DIR),
                                force_download=dest.exists())
            except Exception:
                if name in ("preprocessor_config.json", "tokenizer_config.json", "vocab.json", "merges.txt", "generation_config.json"):
                    raise
        return
    if emit:
        emit(stage="Downloading Whisper model")
    WHISPER_MODEL_DIR.mkdir(parents=True, exist_ok=True)
    # Remove only damaged files in the plugin-owned download cache before retry.
    for name in (*WHISPER_PROC_FILES, "model.safetensors", "config.json"):
        target = WHISPER_MODEL_DIR / name
        if target.is_file() and not component_ok(target):
            target.unlink()
    snapshot_download(
        repo_id="openai/whisper-large-v3-turbo",
        local_dir=str(WHISPER_MODEL_DIR),
        allow_patterns=["*.json", "*.txt", "*.safetensors"],
    )


def video_command(path, spec=None):
    seek = []
    if spec:
        seek = ["-ss", str(spec["start_ms"]/1000)]
        if not spec.get("preview"):
            seek += ["-t", str((spec["end_ms"] - spec["start_ms"])/1000)]
    return ["ffmpeg", "-nostdin", "-v", "error", "-protocol_whitelist", "file",
            *seek, "-i", str(path.resolve()),
            "-map", "0:v:0", "-an", "-vf",
            "fps=25,scale=640:640:force_original_aspect_ratio=decrease,pad=640:640:(ow-iw)/2:(oh-ih)/2",
            "-frames:v", "1" if spec and spec.get("preview") else "401", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"]


def plan_chunks(start_ms, end_ms, chunk_ms=CHUNK_MAX_MS, min_ms=MIN_MS):
    total = int(end_ms) - int(start_ms)
    if total < min_ms:
        raise ValueError("Choose a clip at least 0.52 seconds long.")
    if total <= chunk_ms:
        return [(int(start_ms), int(end_ms))]
    count = (total + chunk_ms - 1) // chunk_ms
    base, rem = divmod(total, count)
    chunks, pos = [], int(start_ms)
    for i in range(count):
        step = base + (1 if i < rem else 0)
        chunks.append((pos, pos + step))
        pos += step
    return chunks


def audio_command(path, spec=None):
    seek = []
    if spec:
        seek = ["-ss", str(spec["start_ms"] / 1000), "-t", str((spec["end_ms"] - spec["start_ms"]) / 1000)]
    return ["ffmpeg", "-nostdin", "-v", "error", "-protocol_whitelist", "file",
            *seek, "-i", str(path.resolve()),
            "-map", "0:a:0", "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "-"]


def read_audio(path, spec=None):
    import numpy as np
    if not path.is_file():
        raise ValueError("Missing local clip.")
    raw = subprocess.run(audio_command(path, spec), stdout=subprocess.PIPE, check=True, timeout=90).stdout
    audio = np.frombuffer(raw, dtype=np.float32)
    if not len(audio):
        raise ValueError("No readable audio in the selected range.")
    return audio.copy()


def check_motion(openings):
    import numpy as np

    # Lip gap relative to mouth width. A motion filter, not a speech classifier.
    low, high = np.percentile(openings, [5, 95])
    if high - low < 0.04:
        raise ValueError("Too little visible mouth movement to estimate speech.")


def single_faces(detections, start_ms=0):
    try:
        from .lipread_tracking import MultipleFacesDetected
    except ImportError:
        from lipread_tracking import MultipleFacesDetected

    # Leave isolated tracker glitches for Auto-AVSR's landmark interpolation.
    streak = 0
    for index, faces in enumerate(detections):
        streak = streak + 1 if len(faces) > 1 else 0
        if streak >= 3:
            raise MultipleFacesDetected(
                f"Multiple faces detected near {start_ms/1000 + (index - 2)/25:.2f}s. Crop to one speaker."
            )
        yield faces[0] if len(faces) == 1 else None


def read_frames(path, spec=None):
    import numpy as np
    if not path.is_file():
        raise ValueError("Missing local clip.")
    raw = subprocess.run(video_command(path, spec), stdout=subprocess.PIPE, check=True, timeout=90).stdout
    frames = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 640, 640, 3)
    if not len(frames):
        raise ValueError("No frame here. Seek earlier in the clip.")
    return frames


def _collect_track_metrics(track, spec):
    import numpy as np
    try:
        from .lipread_tracking import box_for, transform_box
    except ImportError:
        from lipread_tracking import box_for, transform_box

    points, openings = [], []
    if "display" in spec:
        spec["track"] = []
        spec["openings"] = []
    for landmarks in track:
        if "track" in spec:
            spec["track"].append(None if landmarks is None else
                                 [round(v, 4) for v in transform_box(box_for(landmarks), spec["display"], True)])
        if landmarks is None:
            points.append(None)
            if "openings" in spec:
                spec["openings"].append(None)
            continue
        width = np.linalg.norm(landmarks[61] - landmarks[291])
        opening = float(np.linalg.norm(landmarks[13] - landmarks[14]) / max(width, 1))
        openings.append(opening)
        if "openings" in spec:
            spec["openings"].append(round(opening, 5))
        # Match the four anchors of Auto-AVSR's MediaPipe reference.
        points.append(np.array([landmarks[[33, 133]].mean(0),
                                landmarks[[362, 263]].mean(0),
                                landmarks[[98, 2, 327]].mean(0),
                                landmarks[[61, 291, 13, 14]].mean(0)]))
    return points, openings


def _build_mouth_crops(frames, track, spec, require_motion=True, run_process=True):
    import numpy as np
    try:
        from .lipread_tracking import InsufficientFaceCoverage
    except ImportError:
        from lipread_tracking import InsufficientFaceCoverage

    points, openings = _collect_track_metrics(track, spec)
    coverage = sum(p is not None for p in points) / max(1, len(frames))
    if coverage >= 0.8:
        try:
            check_motion(openings)
        except ValueError:
            if require_motion:
                raise
            spec["low_motion"] = True
        if run_process:
            from preparation.detectors.mediapipe.video_process import VideoProcess
            crops = VideoProcess()(frames, points)[:, 4:92, 4:92]
        else:
            crops = np.empty((0, 88, 88, 3), dtype=np.uint8)
        return crops, coverage
    raise InsufficientFaceCoverage("No consistent face. Use a clear frontal view of one speaker.")


def mouth_frames(path, spec=None, require_motion=True):
    import numpy as np
    try:
        from .lipread_tracking import (
            InsufficientFaceCoverage,
            MultipleFacesDetected,
            detect,
            selected_track,
            usable_single_face_spans,
        )
    except ImportError:
        from lipread_tracking import (
            InsufficientFaceCoverage,
            MultipleFacesDetected,
            detect,
            selected_track,
            usable_single_face_spans,
        )

    frames = read_frames(path, spec)
    if not 13 <= len(frames) <= 400:
        raise ValueError("Choose a clip between 0.52 and 16 seconds.")
    spec = spec or {}
    detections = detect(frames, spec)
    mode = spec.get("mode", "lip")
    if spec.get("speaker"):
        allow_partial = bool(spec.get("allow_partial_track"))
        track = list(selected_track(frames, detections, spec, stop_on_loss=not allow_partial))
        stops = spec.get("track_stops") or {}
        if not stops:
            return _build_mouth_crops(frames, track, spec, require_motion=require_motion, run_process=(mode == "lip"))
        start_ms = spec.get("start_ms", 0)
        end_ms = spec.get("end_ms", start_ms + len(frames) * 40)
        valid_idx = [idx for idx, lm in enumerate(track) if lm is not None]
        f0 = valid_idx[0]
        f1 = valid_idx[-1] + 1
        skipped_intervals = []
        if "backward" in stops and f0 > 0:
            skipped_intervals.append((start_ms, start_ms + f0 * 40, stops["backward"][1]))
        if "forward" in stops and f1 < len(frames):
            skipped_intervals.append((start_ms + f1 * 40, end_ms, stops["forward"][1]))
        if not skipped_intervals:
            if f0 > 0:
                skipped_intervals.append((start_ms, start_ms + f0 * 40, "speaker not visible"))
            if f1 < len(frames):
                skipped_intervals.append((start_ms + f1 * 40, end_ms, "speaker not visible"))
        spec["skipped_intervals"] = skipped_intervals
        if mode == "audiovisual":
            points, openings = _collect_track_metrics(track, spec)
            if len(openings) >= 13:
                try:
                    check_motion(openings)
                except ValueError:
                    spec["low_motion"] = True
            return np.empty((0, 88, 88, 3), dtype=np.uint8), sum(p is not None for p in points) / max(1, len(frames))
        if f1 - f0 < 13:
            raise InsufficientFaceCoverage("Selected face was visible for less than 0.52 s. Pick a clearer section.")
        sub_spec = {k: v for k, v in spec.items() if k not in ("track", "openings", "split_segments", "skipped_intervals", "track_stops")}
        sub_start = start_ms + f0 * 40
        sub_end = min(end_ms, start_ms + f1 * 40)
        sub_spec.update(start_ms=sub_start, end_ms=sub_end)
        sub_crops, sub_cov = _build_mouth_crops(frames[f0:f1], track[f0:f1], sub_spec, require_motion=False, run_process=True)
        spec["split_segments"] = [(sub_start, sub_end, sub_crops, sub_cov, sub_spec)]
        return np.empty((0, 88, 88, 3), dtype=np.uint8), sub_cov

    try:
        track = list(single_faces(detections, spec.get("start_ms", 0)))
        return _build_mouth_crops(frames, track, spec, require_motion=require_motion, run_process=(mode == "lip"))
    except (MultipleFacesDetected, InsufficientFaceCoverage) as exc:
        if not spec.get("allow_split"):
            raise
        start_ms = spec.get("start_ms", 0)
        end_ms = spec.get("end_ms", start_ms + len(frames) * 40)
        good_spans, skipped_intervals = usable_single_face_spans(detections, start_ms)
        spec["skipped_intervals"] = skipped_intervals

        if mode == "audiovisual":
            # Whisper transcribes the whole soundtrack; pause face tracking during bad shots.
            track = [faces[0] if len(faces) == 1 else None for faces in detections]
            points, openings = _collect_track_metrics(track, spec)
            if len(openings) >= 13:
                try:
                    check_motion(openings)
                except ValueError:
                    spec["low_motion"] = True
            return np.empty((0, 88, 88, 3), dtype=np.uint8), sum(p is not None for p in points) / max(1, len(frames))

        if not good_spans:
            raise exc
        split_segments = []
        for f0, f1 in good_spans:
            sub_start = start_ms + f0 * 40
            sub_end = min(end_ms, start_ms + f1 * 40)
            sub_spec = {k: v for k, v in spec.items() if k not in ("track", "openings", "split_segments", "skipped_intervals")}
            sub_spec.update(start_ms=sub_start, end_ms=sub_end)
            sub_track = [detections[k][0] if len(detections[k]) == 1 else None for k in range(f0, f1)]
            try:
                sub_crops, sub_cov = _build_mouth_crops(frames[f0:f1], sub_track, sub_spec, require_motion=False, run_process=True)
            except InsufficientFaceCoverage:
                spec["skipped_intervals"].append((sub_start, sub_end, "no clear face"))
                continue
            split_segments.append((sub_start, sub_end, sub_crops, sub_cov, sub_spec))
        if not split_segments:
            raise exc
        spec["split_segments"] = split_segments
        return np.empty((0, 88, 88, 3), dtype=np.uint8), 0.0


def load_model(torch, device):
    from espnet.nets.pytorch_backend.e2e_asr_conformer import E2E

    units = (SOURCE / "spm/unigram/unigram5000_units.txt").read_text(encoding="utf8")
    tokens = ["<blank>"] + [line.split()[0] for line in units.splitlines()] + ["<eos>"]
    model = E2E(len(tokens), "video")
    model.load_state_dict(torch.load(WEIGHTS, map_location="cpu", weights_only=True))
    return model.eval().to(device), tokens


def decode_candidates(torch, model, tokens, crops, device, limit=3):
    from espnet.nets.batch_beam_search import BatchBeamSearch

    x = torch.as_tensor(crops, device=device).float().div_(255).sub_(0.421).div_(0.165)
    encoded, _ = model.encoder(model.proj_encoder(model.frontend(x[None, :, None])), None)
    end = len(tokens) - 1
    search = BatchBeamSearch(beam_size=40, vocab_size=len(tokens), scorers=model.scorers(),
                             weights={"decoder": 0.9, "ctc": 0.1}, sos=end, eos=end,
                             token_list=tokens, pre_beam_score_key="decoder")
    hypotheses = search(encoded[0])
    if not hypotheses:
        return ["[unclear]"]
    out, seen = [], set()
    for hyp in hypotheses:
        pieces = [tokens[int(i)] for i in hyp.yseq[1:] if int(i) != end]
        text = "".join(pieces).replace("\u2581", " ").strip()
        if text and text.lower() not in seen:
            seen.add(text.lower())
            out.append(text)
            if len(out) >= limit:
                break
    return out or ["[unclear]"]


def decode(torch, model, tokens, crops, device):
    return decode_candidates(torch, model, tokens, crops, device, limit=1)[0]


def load_whisper(torch, device):
    from transformers import GenerationConfig, WhisperForConditionalGeneration, WhisperProcessor

    model_dir, proc_dir = whisper_dirs()
    processor = WhisperProcessor.from_pretrained(str(proc_dir), local_files_only=True)
    dtype = torch.float16 if device == "cuda" else torch.float32
    model = WhisperForConditionalGeneration.from_pretrained(
        str(model_dir), local_files_only=True, torch_dtype=dtype,
    ).to(device).eval()
    gen_cfg = (GenerationConfig.from_pretrained(str(proc_dir), local_files_only=True)
               if (proc_dir / "generation_config.json").is_file() else None)
    return model, processor, gen_cfg, dtype


def decode_whisper(torch, audio, device, language=None, limit=3, loaded=None, return_words=False):
    model, processor, gen_cfg, dtype = loaded or load_whisper(torch, device)
    inputs = processor(audio, sampling_rate=16000, return_tensors="pt", return_attention_mask=True)
    feats = inputs.input_features.to(device=device, dtype=dtype)
    mask = inputs.attention_mask.to(device=device) if getattr(inputs, "attention_mask", None) is not None else None
    gen_kwargs = dict(num_beams=limit, num_return_sequences=limit, task="transcribe")
    if mask is not None:
        gen_kwargs["attention_mask"] = mask
    if gen_cfg is not None:
        gen_kwargs["generation_config"] = gen_cfg
    if language and language != "auto":
        gen_kwargs["language"] = language

    words = None
    decoded = None
    if return_words:
        ts_beams = min(limit, 2)
        ts_kwargs = dict(gen_kwargs, num_beams=ts_beams, num_return_sequences=ts_beams)
        try:
            out = model.generate(
                feats,
                **ts_kwargs,
                return_timestamps=True,
                return_token_timestamps=True,
                return_dict_in_generate=True,
            )
            seqs = out["sequences"]
            decoded = processor.batch_decode(seqs, skip_special_tokens=True)
            tok_ts = out.get("token_timestamps")
            if tok_ts is not None and len(seqs) and len(tok_ts):
                asr = processor.tokenizer._decode_asr(
                    [{"tokens": seqs[0].unsqueeze(0), "token_timestamps": tok_ts[0].unsqueeze(0)}],
                    return_timestamps="word",
                    return_language=None,
                    time_precision=0.02,
                )
                raw_chunks = (asr[1] or {}).get("chunks") if isinstance(asr, (list, tuple)) and len(asr) > 1 else None
                if raw_chunks:
                    parsed = []
                    for ch in raw_chunks:
                        w_text = " ".join(str(ch.get("text") or "").split())
                        ts = ch.get("timestamp")
                        if not w_text or not ts or ts[0] is None:
                            continue
                        ws = round(float(ts[0]) * 1000)
                        we = round(float(ts[1] if ts[1] is not None else ts[0] + 0.16) * 1000)
                        parsed.append({"text": w_text, "start_ms": ws, "end_ms": max(ws + 20, we)})
                    if parsed:
                        words = parsed
            del out, seqs, tok_ts
        except Exception:
            decoded = None
            words = None

    if decoded is None:
        ids = model.generate(feats, **gen_kwargs)
        decoded = processor.batch_decode(ids, skip_special_tokens=True)
        del ids
    del feats, mask, inputs
    if device == "cuda":
        torch.cuda.empty_cache()

    out_texts, seen = [], set()
    for raw in decoded:
        text = " ".join(raw.strip().split())
        if text and text.lower() not in seen:
            seen.add(text.lower())
            out_texts.append(text)
            if len(out_texts) >= limit:
                break
    if not out_texts:
        return ("[unclear]", [], None) if return_words else ("[unclear]", [])
    primary = out_texts[0]
    if words is not None and " ".join(w["text"] for w in words).split() != primary.split():
        words = None
    if return_words:
        return primary, out_texts[1:], words
    return primary, out_texts[1:]


def main():
    parser = argparse.ArgumentParser(description="Estimate English speech from a single visible speaker, ignoring audio.")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--setup", action="store_true")
    parser.add_argument("clips", nargs="*", type=Path)
    args = parser.parse_args()
    if args.worker:
        sys.path[:0] = [str(ROOT / "deps"), str(SOURCE)]
        try:
            from lipread_tracking import emit, run
            spec = json.load(sys.stdin)
            target = spec.get("setup_target")
            if target:
                if target in ("lip", "audiovisual"):
                    emit(stage="Downloading Auto-AVSR")
                    setup()
                if target in ("audio", "audiovisual"):
                    setup_audio(emit)
                emit(result={"setup_target": target, "ready": True})
                return
            run(Path(spec.pop("file")), spec, read_frames, mouth_frames, load_model,
                decode_candidates, read_audio=read_audio, decode_whisper=decode_whisper,
                load_whisper=load_whisper)
        except (ValueError, OverflowError) as exc:
            print(json.dumps({"error": str(exc)}))
        except ImportError:
            print(json.dumps({"error": "Missing dependencies. Install the required model first."}))
        except Exception:
            print(json.dumps({"error": "Analysis failed. Check video format, model setup and free GPU memory."}))
        return
    if args.setup:
        setup()
    if not args.clips:
        if not args.setup:
            parser.error("Provide a local video or --setup")
        return
    start = perf_counter()
    if not WEIGHTS.exists():
        parser.error("Run --setup first")
    verify(WEIGHTS)
    sys.path[:0] = [str(ROOT / "deps"), str(SOURCE)]
    import torch
    device = "cuda" if torch.cuda.is_available() else "cpu"
    model, tokens = load_model(torch, device)
    print(f"Auto-AVSR {device}, startup {perf_counter() - start:.2f}s", file=sys.stderr)
    with torch.inference_mode():
        for path in args.clips:
            if device == "cuda":
                torch.cuda.reset_peak_memory_stats()
            start = perf_counter()
            crops, coverage = mouth_frames(path)
            text = decode(torch, model, tokens, crops, device)
            if device == "cuda":
                torch.cuda.synchronize()
            print(json.dumps(dict(clip=path.name, estimated_transcript=text, seconds=len(crops)/25,
                                  face_coverage=round(coverage, 3), elapsed_s=round(perf_counter()-start, 3),
                                  peak_cuda_mib=round(torch.cuda.max_memory_allocated()/2**20) if device == "cuda" else None)))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OverflowError, subprocess.SubprocessError, FileNotFoundError) as exc:
        sys.exit(str(exc))
