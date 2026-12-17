"""Stage native video-to-audio jobs and verify private previews before publication."""
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
import json
import shutil

from shared.utils.media_settings import has_wangp_settings, read_media_settings
from .video import publish_file, render_copy


class SoundtrackJob:
    def __init__(self, session, root, job_id, source, revision, meta, method, settings, callbacks, ffmpeg):
        self.stop = Event()
        self.root = root
        self.temp = TemporaryDirectory(dir=root, prefix=".studio-sound-", ignore_cleanup_errors=True)
        self.folder = Path(self.temp.name)
        self.video = self.folder / "preview.mp4"
        self.audio = self.folder / "generated.wav"
        self.source = self.folder / ("studioSound_" + job_id + source.suffix)
        self.meta, self.settings, self.ffmpeg = meta, settings, ffmpeg
        self.native_settings = None
        try:
            # The native remuxer names its output after its input. A unique staging
            # name lets us identify only our own intermediate files in the output root.
            shutil.copyfile(source, self.source)
            if str(source.stat().st_mtime_ns) != revision:
                raise ValueError("The video changed. Select it again.")
            self.handle = session.submit_audio_remux(
                str(self.source), postprocess_audio=method, postprocess_audio_prompt=settings["prompt"],
                postprocess_audio_neg_prompt=settings["negative_prompt"], seed=settings["seed"], callbacks=callbacks)
        except Exception:
            self.close()
            raise

    @property
    def cancel_requested(self):
        return self.stop.is_set() or bool(self.handle.cancel_requested)

    def cancel(self):
        self.stop.set()
        self.handle.cancel()

    def close(self):
        self.temp.cleanup()

    def result(self):
        try:
            result = self.handle.result()
            if not result.success or self.cancel_requested:
                self.close()
                return SimpleNamespace(success=False, generated_files=[], errors=result.errors)
            rendered = next((Path(f).resolve() for f in result.generated_files
                             if Path(f).resolve().parent == self.root and Path(f).stem == self.source.stem + "_post"
                             and Path(f).suffix.lower() in {".mp4", ".mkv", ".mov", ".webm", ".avi"}), None)
            if rendered is None:
                raise ValueError("WanGP did not return the expected soundtrack video.")
            self.native_settings = read_media_settings(str(rendered), "video")
            self._render(rendered)
            return SimpleNamespace(success=True, generated_files=[], errors=[])
        except InterruptedError:
            self.close()
            return SimpleNamespace(success=False, generated_files=[], errors=["Cancelled"])
        except Exception:
            self.close()
            raise
        finally:
            for path in self.root.glob(self.source.stem + "_post.*"):
                if path.suffix.lower() in {".mp4", ".mkv", ".mov", ".webm", ".avi", ".json"}:
                    path.unlink(missing_ok=True)
            self.source.unlink(missing_ok=True)

    def _render(self, rendered):
        duration = self.meta["duration_s"]
        def media(path):
            return ["-protocol_whitelist", "file", "-i", str(path)]
        render_copy(self.ffmpeg, media(rendered) + [
            "-map", "0:a:0", "-vn", "-af", "apad", "-t", str(duration), "-ac", "2",
            "-c:a", "pcm_s16le"], self.audio, self.stop, audio_only=True)
        args = media(self.source) + media(self.audio)
        if self.settings["soundtrack_mode"] == "mix":
            volume = self.settings["soundtrack_volume"] / 100
            args += ["-filter_complex", f"[1:a]volume={volume}[new];[0:a:0][new]amix=inputs=2:duration=longest:normalize=0,alimiter=limit=0.97:level=0:latency=1[mix]",
                     "-map", "0:V:0", "-map", "[mix]"]
        else:
            args += ["-map", "0:V:0", "-map", "1:a:0"]
        codec = ["-c:v", "copy"] if self.meta.get("codec") == "h264" else [
            "-c:v", "libx264", "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", "-pix_fmt", "yuv420p", "-crf", "18"]
        render_copy(self.ffmpeg, args + codec + [
            "-map_metadata", "-1", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
            "-t", str(duration)], self.video, self.stop, audio_tracks=1)

    def publish(self, kind, sources, save_sources):
        staged = self.video if kind == "video" else self.audio
        destination = self.root / ("Soundtrack-" + self.source.stem.split("_")[-1] + staged.suffix)
        sidecar = destination.with_suffix(".json")
        linked = False
        try:
            # Native remux metadata is a Post Processing record, not a base model.
            if has_wangp_settings(self.native_settings):
                values = dict(self.native_settings, postprocess_audio_seed=self.settings["seed"],
                              seed=self.settings["seed"])
                for key in ("video_source", "audio_source"):
                    values.pop(key, None)
                temp = staged.with_suffix(".json")
                temp.write_text(json.dumps(values), encoding="utf-8")
                if not has_wangp_settings(read_media_settings(str(staged), kind)):
                    raise ValueError("Cannot verify soundtrack metadata.")
                publish_file(temp, sidecar)
                linked = True
            publish_file(staged, destination)
            try:
                save_sources(destination, sources)
            except Exception:
                destination.unlink(missing_ok=True)
                raise
        except Exception:
            if linked:
                sidecar.unlink(missing_ok=True)
            raise
        return destination
