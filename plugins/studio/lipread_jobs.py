"""Bounded, in-memory text jobs for Studio's optional visual speech worker."""
import atexit
from functools import lru_cache
from importlib.util import find_spec
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import threading
import uuid

from . import lipread
from .lipread_dub import MAX_DUB_CUES

WORKER = str(Path(lipread.__file__).resolve())
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@lru_cache(maxsize=1)
def _checked_checkpoint(path, size, modified):
    lipread.verify(path)


def readiness():
    missing = []
    for name in ("ffmpeg", "git"):
        if not shutil.which(name):
            missing.append(name)
    for name in ("torch", "cv2", "skimage", "numpy"):
        if not find_spec(name):
            missing.append(name)
    for name in ("mediapipe", "google/protobuf"):
        if not (lipread.ROOT / "deps" / name / "__init__.py").is_file():
            missing.append(name)
    try:
        rev = subprocess.check_output(["git", "-C", str(lipread.SOURCE), "rev-parse", "HEAD"],
                                      stderr=subprocess.DEVNULL, timeout=5, creationflags=HIDDEN)
        if rev.decode().strip() != lipread.REVISION or not (lipread.SOURCE / "espnet").is_dir():
            missing.append("Auto-AVSR revision")
    except (OSError, subprocess.SubprocessError):
        missing.append("Auto-AVSR source")
    try:
        stat = lipread.WEIGHTS.stat()
        _checked_checkpoint(lipread.WEIGHTS, stat.st_size, stat.st_mtime_ns)
    except (OSError, ValueError):
        missing.append("verified English checkpoint")

    audio_ok, audio_missing, audio_bytes, reuses_local = lipread.whisper_ready()
    lip_bytes = 0 if not missing else (1_050_000_000 if any("checkpoint" in m for m in missing) else 150_000_000)
    lip_ok = not missing
    av_missing = list(dict.fromkeys([*missing, *audio_missing]))
    device = "CPU"
    if lip_ok or audio_ok:
        import torch
        device = "CUDA" if torch.cuda.is_available() else "CPU"
    return dict(
        ready=lip_ok,
        missing=missing,
        language="English",
        device=device,
        min_ms=lipread.MIN_MS,
        max_ms=lipread.RANGE_MAX_MS,
        chunk_ms=lipread.CHUNK_MAX_MS,
        max_dub_cues=MAX_DUB_CUES,
        modes={
            "lip": {
                "label": "Lip motion only",
                "ready": lip_ok,
                "missing": missing,
                "download_bytes": lip_bytes,
            },
            "audio": {
                "label": "Audio only (Whisper)",
                "ready": audio_ok,
                "missing": audio_missing,
                "download_bytes": audio_bytes,
                "reuses_local_weights": reuses_local,
            },
            "audiovisual": {
                "label": "Audio with face tracking",
                "ready": lip_ok and audio_ok,
                "missing": av_missing,
                "download_bytes": lip_bytes + audio_bytes,
                "reuses_local_weights": reuses_local,
            },
        },
        languages=[{"code": code, "label": label} for code, label in lipread.WHISPER_LANGUAGES],
    )


def stop_process(proc):
    if proc.poll() is not None:
        return
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                           capture_output=True, timeout=5, creationflags=HIDDEN)
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        pass
    if proc.poll() is None:
        proc.kill()


def worker(spec, update, cancel):
    if spec.get("setup_target"):
        timeout_s = 900
    elif "start_ms" in spec and "end_ms" in spec:
        timeout_s = max(180, min(1800, 90 * len(lipread.plan_chunks(spec["start_ms"], spec["end_ms"]))))
    else:
        timeout_s = 180
    with subprocess.Popen([sys.executable, "-u", WORKER, "--worker"], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf8",
                          creationflags=HIDDEN, start_new_session=os.name != "nt") as proc:
        def watch():
            if not done.wait(timeout_s):
                stop_process(proc)

        done = threading.Event()
        timer = threading.Thread(target=watch, daemon=True)
        timer.start()
        cancel["process"] = proc
        try:
            if cancel.get("stop"):
                return
            proc.stdin.write(json.dumps(spec))
            proc.stdin.close()
            response = None
            for line in proc.stdout:
                text = line.strip()
                if not text.startswith("{"):
                    continue
                try:
                    event = json.loads(text)
                except json.JSONDecodeError:
                    continue
                if "error" in event:
                    raise ValueError(event["error"])
                if "result" in event or "boxes" in event:
                    response = event
                else:
                    update(event)
            if proc.wait() == 0 and response:
                return response
            raise ValueError("Worker stopped or timed out. Try a shorter range and check setup.")
        finally:
            done.set()
            cancel.pop("process", None)
            if proc.poll() is None:
                stop_process(proc)


class LipJobs:
    def __init__(self, service):
        self.service = service
        self.lock = threading.Lock()
        self.records = {}
        self.active = None
        self.cancel = {}

    def prepare(self, spec, preview):
        info = self.service.lip_probe(spec["path"], spec["revision"])
        path, size, duration = info["path"], info["display_size"], info["duration_ms"]
        mode = spec.get("mode", "lip")
        if preview:
            if spec["at_ms"] >= duration:
                raise ValueError("Choose a frame inside the video.")
            spec = dict(spec, start_ms=spec["at_ms"])
        else:
            start, end = spec["start_ms"], spec["end_ms"]
            if not lipread.MIN_MS <= end - start <= lipread.RANGE_MAX_MS or end > duration:
                raise ValueError("Select 0.52 to 600 seconds inside the video.")
            if mode in ("audio", "audiovisual") and not info["has_audio"]:
                raise ValueError("This video has no audio track. Use Lip motion only.")
            if mode == "audio":
                spec = dict(spec, speaker=None)
            else:
                choice = spec.get("speaker")
                if choice:
                    x, y, w, h = choice["box"]
                    if not (start <= choice["at_ms"] < end and x >= 0 and y >= 0 and
                            w > 0 and h > 0 and x+w <= 1.000001 and y+h <= 1.000001):
                        raise ValueError("Select a face inside the frame and time range.")
        status = readiness()
        modes = status.get("modes")
        check_mode = "lip" if preview else mode
        if modes is not None:
            mode_info = modes.get(check_mode, {})
            if not mode_info.get("ready"):
                raise ValueError(f"Download required for {mode_info.get('label', check_mode)}.")
        elif not status.get("ready"):
            raise ValueError("Lip reading is unavailable. Check setup.")
        return dict(spec, file=str(path), display=size, preview=preview)

    def submit_setup(self, target):
        if target not in ("lip", "audio", "audiovisual"):
            raise ValueError("Unsupported setup target.")
        with self.lock:
            if self.active:
                raise ValueError("Lip reading is busy. Wait for the current task or cancel it.")
            if any(j["status"] in ("queued", "running", "cancelling")
                   for j in self.service.list_jobs()):
                raise ValueError("Wait for Studio generation to finish before downloading.")
            while len(self.records) >= 32:
                self.records.pop(next(iter(self.records)))
            jid = self.active = uuid.uuid4().hex
            self.cancel = {}
            self.records[jid] = dict(id=jid, status="running", stage="Preparing download", setup_target=target,
                                     revision="", path="")
        payload = {"setup_target": target}
        threading.Thread(target=self._run, args=(jid, {}, False, payload), daemon=True).start()
        return dict(id=jid)

    def submit(self, spec, preview=False):
        payload = self.prepare(spec, preview)
        with self.lock:
            if self.active:
                raise ValueError("Lip reading is busy. Wait for the current analysis or cancel it.")
            if not preview and any(j["status"] in ("queued", "running", "cancelling")
                                   for j in self.service.list_jobs()):
                raise ValueError("Wait for Studio generation to finish before analyzing.")
            while len(self.records) >= 32:
                self.records.pop(next(iter(self.records)))
            jid = self.active = uuid.uuid4().hex
            self.cancel = {}
            self.records[jid] = dict(id=jid, status="running", stage="Preparing",
                                     revision=spec["revision"], path=spec["path"])
        if preview:
            self._run(jid, spec, True, payload)
            result = self.get(jid)
            if "boxes" not in result:
                raise ValueError(result.get("error", "Face detection stopped."))
            return {"boxes": result["boxes"]}
        threading.Thread(target=self._run, args=(jid, spec, False, payload), daemon=True).start()
        return dict(id=jid)

    def _run(self, jid, spec, preview, payload):
        def update(event):
            with self.lock:
                self.records[jid].update(event)

        is_setup = bool(payload.get("setup_target"))
        atexit.register(self.shutdown)
        try:
            if not is_setup:
                self.service.lip_source(spec["path"], spec["revision"])
            result = worker(payload, update, self.cancel)
            if is_setup:
                _checked_checkpoint.cache_clear()
                target = payload["setup_target"]
                info = readiness()["modes"][target]
                if not info["ready"]:
                    raise ValueError("Setup incomplete. Still missing: " + ", ".join(info["missing"]))
            else:
                self.service.lip_source(spec["path"], spec["revision"])
            final = dict(result or {}, status="completed")
        except (ValueError, FileNotFoundError, PermissionError) as exc:
            final = dict(status="failed", error=str(exc))
        except Exception:
            final = dict(status="failed", error="Analysis unavailable. Check the worker and video.")
        finally:
            atexit.unregister(self.shutdown)
        with self.lock:
            self.records[jid].update(dict(status="cancelled") if self.cancel.get("stop") else final)
            self.active = None

    def get(self, jid, stop=False):
        with self.lock:
            record = dict(self.records[jid])
            if not stop or self.active != jid:
                return record
            self.cancel["stop"] = True
            proc = self.cancel.get("process")
        if proc:
            stop_process(proc)
        return dict(record, status="cancelling")

    def shutdown(self):
        jid = self.active
        if jid:
            self.get(jid, True)
