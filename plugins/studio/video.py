"""Bounded local media inspection and cancellable, verified video writes."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
import uuid
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event


def publish_file(src: Path, dest: Path) -> None:
    """Publish src to dest without overwriting, falling back across filesystems or without hardlinks."""
    try:
        dest.hardlink_to(src)
        return
    except FileExistsError:
        raise
    except OSError:
        pass
    if dest.exists():
        raise FileExistsError(dest)
    temp = dest.with_name(f".studio-pub-{uuid.uuid4().hex}{dest.suffix}")
    try:
        shutil.copyfile(src, temp)
        if dest.exists():
            raise FileExistsError(dest)
        temp.replace(dest)
    except Exception:
        temp.unlink(missing_ok=True)
        raise


def _resolve_ffprobe(ffmpeg_hint: str | None = None) -> str | None:
    probe = shutil.which("ffprobe")
    if probe:
        return probe
    try:
        from shared.utils.video_decode import resolve_media_binary
        probe = resolve_media_binary("ffprobe")
        if probe:
            return probe
    except Exception:
        pass
    if ffmpeg_hint:
        exe = "ffprobe.exe" if os.name == "nt" else "ffprobe"
        sibling = Path(ffmpeg_hint).with_name(exe)
        if sibling.is_file():
            return str(sibling)
    return None


def _video_warnings(video: dict, audio: list[dict], width: int, height: int) -> list[str]:
    warnings = []
    if len(audio) > 1:
        warnings.append("Multiple soundtracks. Check track selection before export.")
    if video.get("color_transfer") in ("smpte2084", "arib-std-b67"):
        warnings.append("HDR source. Standard video conversion may change colors.")
    if width % 2 or height % 2:
        warnings.append("Odd dimensions may require padding for some encoders.")
    if video.get("avg_frame_rate") != video.get("r_frame_rate"):
        warnings.append("Frame rates differ. Use timestamps for precise seeking.")
    return warnings


def _inspect_video_pyav(path: Path, revision: str, size: int) -> dict:
    try:
        import av
        with av.open(str(path), options={"protocol_whitelist": "file"}) as clip:
            vstream = next((s for s in clip.streams.video if not s.disposition.attached_pic & s.disposition), None)
            if vstream is None or not vstream.width or not vstream.height:
                raise ValueError("Could not read the video streams.")
            avg_r = vstream.average_rate
            base_r = vstream.base_rate
            avg_str = f"{avg_r.numerator}/{avg_r.denominator}" if avg_r else "0/0"
            r_str = f"{base_r.numerator}/{base_r.denominator}" if base_r else avg_str
            dur = None
            if vstream.duration and vstream.time_base:
                dur = float(vstream.duration * vstream.time_base)
            elif clip.duration:
                dur = float(clip.duration) / 1_000_000.0
            cc = vstream.codec_context
            video = {
                "index": vstream.index,
                "codec_type": "video",
                "codec_name": cc.name if cc else None,
                "width": int(vstream.width),
                "height": int(vstream.height),
                "avg_frame_rate": avg_str,
                "r_frame_rate": r_str,
                "time_base": f"{vstream.time_base.numerator}/{vstream.time_base.denominator}" if vstream.time_base else None,
                "start_time": f"{float(vstream.start_time * vstream.time_base):.6f}" if vstream.start_time is not None and vstream.time_base else None,
                "duration": f"{dur:.6f}" if dur is not None else None,
                "nb_frames": str(vstream.frames) if vstream.frames else None,
                "pix_fmt": getattr(cc, "pix_fmt", None),
                "color_space": getattr(cc, "colorspace", None),
                "color_transfer": getattr(cc, "color_trc", None),
                "color_primaries": getattr(cc, "color_primaries", None),
            }
            audio = []
            for astream in clip.streams.audio:
                acc = astream.codec_context
                audio.append({
                    "index": astream.index,
                    "codec_type": "audio",
                    "codec_name": acc.name if acc else None,
                    "sample_rate": str(astream.rate) if astream.rate else None,
                    "channels": astream.channels,
                    "start_time": f"{float(astream.start_time * astream.time_base):.6f}" if astream.start_time is not None and astream.time_base else None,
                })
            angle = 0
            for sd in getattr(vstream, "side_data", None) or ():
                if "displaymatrix" in str(getattr(sd, "type", sd)).lower() and hasattr(sd, "rotation"):
                    angle = sd.rotation
                    break
            width, height = video["width"], video["height"]
            if angle % 180 == 90:
                width, height = height, width
            return dict(video=video, audio=audio, rotation=angle, display_size=[width, height],
                        warnings=_video_warnings(video, audio, width, height), revision=revision, size=size)
    except Exception as exc:
        raise ValueError("Could not read the video streams.") from exc


def _inspect_video_uncached(path: Path, revision: str, size: int, ffmpeg_hint: str | None = None) -> dict:
    probe = _resolve_ffprobe(ffmpeg_hint)
    if not probe:
        return _inspect_video_pyav(path, revision, size)
    try:
        result = subprocess.run([
            probe, "-v", "error", "-protocol_whitelist", "file", "-show_entries",
            "stream=index,codec_type,codec_name,width,height,avg_frame_rate,r_frame_rate,time_base,"
            "start_time,duration,nb_frames,color_space,color_transfer,color_primaries,pix_fmt,"
            "sample_rate,channels:stream_side_data=rotation:stream_disposition=attached_pic",
            "-of", "json", str(path),
        ], capture_output=True, timeout=15, check=True)
        streams = json.loads(result.stdout)["streams"]
        video = next(s for s in streams if s.get("codec_type") == "video"
                     and not s.get("disposition", {}).get("attached_pic"))
    except (subprocess.SubprocessError, ValueError, KeyError, StopIteration) as exc:
        raise ValueError("Could not read the video streams.") from exc
    audio = [s for s in streams if s.get("codec_type") == "audio"]
    angle = next((x["rotation"] for x in video.get("side_data_list", []) if "rotation" in x), 0)
    width, height = video["width"], video["height"]
    if angle % 180 == 90:
        width, height = height, width
    return dict(video=video, audio=audio, rotation=angle, display_size=[width, height],
                warnings=_video_warnings(video, audio, width, height), revision=revision, size=size)


@lru_cache(maxsize=128)
def inspect_video(path: Path, revision: str, size: int) -> dict:
    """Revision and size are part of the cache key. Do not mutate cached results."""
    return _inspect_video_uncached(path, revision, size)


@lru_cache(maxsize=16)
def frame_times(path: Path, revision: str) -> tuple[float, ...]:
    """Use presentation timestamps, including reordered frames and variable frame rates."""
    import av
    with av.open(str(path), options={"protocol_whitelist": "file"}) as clip:
        track = next((s for s in clip.streams.video if not s.disposition.attached_pic & s.disposition), None)
        if track is None:
            raise ValueError("No video stream.")
        times = set()
        for index, packet in enumerate(clip.demux(track)):
            if index >= 20001:
                raise ValueError("Frame stepping supports clips up to 20,000 frames.")
            if packet.pts is not None:
                times.add(packet.pts)
        if not times:
            raise ValueError("No frame timestamps found.")
        first = min(times)
        return tuple(float((pts - first) * track.time_base) for pts in sorted(times))


@lru_cache(maxsize=8)
def supports_encoder(ffmpeg: str, codec: str) -> bool:
    try:
        return subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                               "color=size=128x128:rate=1", "-frames:v", "1", "-c:v", codec,
                               "-f", "null", "-"], capture_output=True, timeout=15).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def render_copy(ffmpeg: str, args: list[str], destination: Path, cancelled: Event,
                *, timeout: float = 1800, expected_size=None, audio_tracks=None, audio_only=False) -> dict:
    """Only internal argument lists and fresh names are accepted by callers."""
    if cancelled.is_set():
        raise InterruptedError("Cancelled")
    with TemporaryDirectory(dir=destination.parent, prefix=".studio-render-") as folder:
        temp = Path(folder) / destination.name
        with subprocess.Popen([ffmpeg, "-nostdin", "-v", "error", "-xerror", *args, str(temp)],
                              stdout=subprocess.DEVNULL, stderr=subprocess.PIPE) as proc:
            deadline = time.monotonic() + timeout
            while True:
                if cancelled.is_set() or time.monotonic() >= deadline:
                    proc.kill()
                    proc.communicate()
                    if cancelled.is_set():
                        raise InterruptedError("Cancelled")
                    raise ValueError("Video processing timed out.")
                try:
                    _, error = proc.communicate(timeout=0.2)
                    break
                except subprocess.TimeoutExpired:
                    continue
            if proc.returncode:
                raise ValueError(error.decode(errors="replace")[-500:] or "Video processing failed.")
        stat = temp.stat()
        if audio_only:
            import wave
            with wave.open(str(temp), "rb") as wav:
                if not wav.getnframes():
                    raise ValueError("Empty audio output.")
                info = {"duration": wav.getnframes() / wav.getframerate()}
        else:
            info = _inspect_video_uncached(temp, str(stat.st_mtime_ns), stat.st_size, ffmpeg_hint=ffmpeg)
        if expected_size and list(expected_size) != info["display_size"]:
            raise ValueError("Video dimensions differ from the requested size.")
        if audio_tracks is not None and len(info["audio"]) != audio_tracks:
            raise ValueError("Unexpected number of audio tracks.")
        if cancelled.is_set():
            raise InterruptedError("Cancelled")
        # Linking on the same volume publishes atomically and refuses to overwrite.
        publish_file(temp, destination)
        return info


class LocalRender:
    """Adapt local FFmpeg operations to the existing Studio job watcher."""
    def __init__(self, run):
        self.stop = Event()
        self.run = run

    @property
    def cancel_requested(self):
        return self.stop.is_set()

    def cancel(self):
        self.stop.set()

    def result(self):
        from types import SimpleNamespace
        try:
            result = self.run(self.stop)
            return SimpleNamespace(success=True, generated_files=[str(result)], errors=[])
        except InterruptedError:
            return SimpleNamespace(success=False, generated_files=[], errors=["Cancelled"])


def crop_args(source, spec, info):
    width, height = info["display_size"]
    x, y, w, h = (spec[k] for k in ("x", "y", "width", "height"))
    ow, oh = spec["output_width"], spec["output_height"]
    start, end = spec["start"], spec["end"]
    if x + w > width or y + h > height:
        raise ValueError("Crop exceeds the video frame.")
    if ow % 2 or oh % 2 or ow * oh > 4096 * 4096:
        raise ValueError("Choose even output dimensions up to 16 megapixels.")
    if end <= start or end - start > 600:
        raise ValueError("Choose a positive range up to ten minutes.")
    duration = float(info["video"].get("duration") or 0)
    if duration and end > duration + .01:
        raise ValueError("Selection extends beyond the clip.")
    if info["video"].get("color_transfer") in ("smpte2084", "arib-std-b67"):
        raise ValueError("HDR conversion is unavailable. Keep the original file.")
    filters = [f"crop={w}:{h}:{x}:{y}:exact=1"]
    if spec["flip"]:
        filters.append("hflip")
    filters.extend({0: [], 90: ["transpose=clock"], 180: ["hflip", "vflip"], 270: ["transpose=cclock"]}[spec["rotate"]])
    filters += [f"scale={ow}:{oh}:flags=lanczos", "setsar=1"]
    args = ["-protocol_whitelist", "file", "-i", str(source), "-ss", str(start), "-t", str(end-start),
            "-map", "0:V:0", "-vf", ",".join(filters), "-fps_mode", "vfr",
            "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p"]
    keep = spec["audio"] and bool(info["audio"])
    args += ["-map", "0:a", "-c:a", "aac"] if keep else ["-an"]
    return args + ["-map_metadata", "-1", "-movflags", "+faststart"], len(info["audio"]) if keep else 0
