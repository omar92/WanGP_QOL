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
    device = "CPU"
    if not missing:
        import torch
        device = "CUDA" if torch.cuda.is_available() else "CPU"
    return dict(ready=not missing, missing=missing, language="English", device=device,
                min_ms=520, max_ms=16000)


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
    with subprocess.Popen([sys.executable, "-u", WORKER, "--worker"], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf8",
                          creationflags=HIDDEN, start_new_session=os.name != "nt") as proc:
        def watch():
            if not done.wait(180):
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
        path, size, duration = self.service.lip_source(spec["path"], spec["revision"])
        if preview:
            if spec["at_ms"] >= duration:
                raise ValueError("Choose a frame inside the video.")
            spec = dict(spec, start_ms=spec["at_ms"])
        else:
            start, end = spec["start_ms"], spec["end_ms"]
            if not 520 <= end - start <= 16000 or end > duration:
                raise ValueError("Select 0.52 to 16 seconds inside the video.")
            choice = spec.get("speaker")
            if choice:
                x, y, w, h = choice["box"]
                if not (start <= choice["at_ms"] < end and x >= 0 and y >= 0 and
                        w > 0 and h > 0 and x+w <= 1.000001 and y+h <= 1.000001):
                    raise ValueError("Select a face inside the frame and time range.")
        if not readiness()["ready"]:
            raise ValueError("Lip reading is unavailable. Check setup.")
        return dict(spec, file=str(path), display=size, preview=preview)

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
            record = self.records[jid] = dict(id=jid, status="running", stage="Preparing",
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

        atexit.register(self.shutdown)
        try:
            self.service.lip_source(spec["path"], spec["revision"])
            result = worker(payload, update, self.cancel)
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
