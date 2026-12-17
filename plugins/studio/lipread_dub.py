"""Timed speech timeline alignment and video dubbing helpers for Lip Reading Phase 4."""
from __future__ import annotations

from pathlib import Path
from threading import Event
import wave

from .video import render_copy, supports_encoder


def atempo_chain(factor: float) -> str:
    clamped = max(0.85, min(1.25, float(factor)))
    return f"atempo={clamped:.4f}"


def _format_srt_ts(ms: int) -> str:
    ms = max(0, int(ms))
    hours, rem = divmod(ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    seconds, millis = divmod(rem, 1_000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"


def format_srt(cues: list[dict]) -> str:
    blocks = []
    for idx, cue in enumerate(cues, 1):
        text = str(cue["text"]).strip().replace("\r\n", "\n")
        blocks.append(f"{idx}\n{_format_srt_ts(cue['start_ms'])} --> {_format_srt_ts(cue['end_ms'])}\n{text}")
    return "\n\n".join(blocks) + "\n"


def probe_audio_duration(path: Path) -> float:
    if path.suffix.lower() == ".wav":
        try:
            with wave.open(str(path), "rb") as wav:
                rate = wav.getframerate()
                if rate > 0 and wav.getnframes() > 0:
                    return wav.getnframes() / rate
        except (wave.Error, EOFError, OSError):
            pass
    import av

    with av.open(str(path), options={"protocol_whitelist": "file"}) as container:
        if container.duration:
            return float(container.duration) / 1_000_000.0
        for stream in container.streams.audio:
            if stream.duration and stream.time_base:
                return float(stream.duration * stream.time_base)
    raise ValueError(f"Could not read audio duration for {path.name}.")


def build_dub_timeline(
    ffmpeg: str,
    cue_files: list[tuple[dict, Path]],
    duration_ms: int,
    out_wav: Path,
    stop: Event,
) -> list[str]:
    if not cue_files:
        raise ValueError("Provide at least one dubbed cue.")
    if duration_ms <= 0:
        raise ValueError("Invalid video duration.")
    warnings: list[str] = []
    args: list[str] = []
    chains: list[str] = []
    labels: list[str] = []
    for idx, (cue, audio_path) in enumerate(cue_files):
        args.extend(["-protocol_whitelist", "file", "-i", str(audio_path)])
        actual_s = probe_audio_duration(audio_path)
        slot_s = (int(cue["end_ms"]) - int(cue["start_ms"])) / 1000.0
        if slot_s <= 0:
            raise ValueError("Cue end must follow its start.")
        ratio = actual_s / slot_s
        tempo_filter = ""
        if ratio > 1:
            applied = min(1.25, max(0.85, ratio))
            tempo_filter = "," + atempo_chain(applied)
            if ratio > applied:
                warnings.append(f"Cue {idx + 1} exceeded its slot and was trimmed.")
        delay = max(0, int(cue["start_ms"]))
        label = f"[a{idx}]"
        chains.append(
            f"[{idx}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo"
            f"{tempo_filter},asetpts=PTS-STARTPTS,atrim=duration={slot_s:.3f},"
            f"afade=t=out:st={max(0, slot_s-.012):.3f}:d=0.012,adelay={delay}|{delay}{label}"
        )
        labels.append(label)
    mix_inputs = "".join(labels)
    chains.append(f"{mix_inputs}amix=inputs={len(cue_files)}:duration=longest:normalize=0,apad[out]")
    duration_s = duration_ms / 1000.0
    args.extend([
        "-filter_complex", ";".join(chains),
        "-map", "[out]",
        "-vn",
        "-t", f"{duration_s:.3f}",
        "-ac", "2",
        "-ar", "48000",
        "-c:a", "pcm_s16le",
    ])
    render_copy(ffmpeg, args, out_wav, stop, audio_only=True)
    return warnings


def mux_dubbed_video(
    ffmpeg: str,
    source: Path,
    dub_wav: Path,
    srt_path: Path | None,
    out_video: Path,
    duration_s: float,
    mix_mode: str,
    original_volume: int,
    has_audio: bool,
    codec: str | None,
    stop: Event,
) -> dict:
    args = [
        "-protocol_whitelist", "file", "-i", str(source),
        "-protocol_whitelist", "file", "-i", str(dub_wav),
    ]
    if srt_path is not None:
        args.extend(["-protocol_whitelist", "file", "-i", str(srt_path)])

    if mix_mode == "mix" and has_audio:
        vol = max(0, min(100, int(original_volume))) / 100.0
        args.extend([
            "-filter_complex",
            f"[0:a:0]volume={vol:.3f}[orig];[orig][1:a:0]amix=inputs=2:duration=longest:normalize=0,"
            "alimiter=limit=0.97:level=0:latency=1[mix]",
            "-map", "0:V:0",
            "-map", "[mix]",
        ])
    else:
        args.extend(["-map", "0:V:0", "-map", "1:a:0"])

    if srt_path is not None:
        args.extend(["-map", "2:s:0", "-c:s", "mov_text"])

    if codec == "h264":
        args.extend(["-c:v", "copy"])
    else:
        if not supports_encoder(ffmpeg, "libx264"):
            raise ValueError("This FFmpeg installation cannot encode H.264.")
        args.extend(["-c:v", "libx264", "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", "-pix_fmt", "yuv420p", "-crf", "18"])

    args.extend([
        "-map_metadata", "-1",
        "-c:a", "aac",
        "-b:a", "192k",
        "-movflags", "+faststart",
        "-t", f"{duration_s:.3f}",
    ])
    return render_copy(ffmpeg, args, out_video, stop, audio_tracks=1)
