# Copyright (c) 2026 WanGP_QOL - part of WanGP, WanGP Community License 2.0 (see LICENSE.txt)
"""Studio FastAPI web app: serves the UI, model/schema catalog, file uploads, generation queue, gallery, and WebSocket events."""
from __future__ import annotations

import asyncio
import json
import re
from contextlib import suppress
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, File, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from pydantic import BaseModel, Field, field_validator
from starlette.concurrency import run_in_threadpool

from .lipread_dub import MAX_DUB_CUES
from .service import SessionUnavailable

WEB = Path(__file__).with_name("web")
ASSET = re.compile(r"(?:js|css)/[\w.-]+\.(?:js|css)|[\w.-]+\.(?:svg|png|webp|ico)")


class LipSource(BaseModel, extra="forbid", strict=True, allow_inf_nan=False):
    path: str = Field(min_length=1, max_length=512)
    revision: str = Field(pattern=r"^[0-9]{1,32}$")


class LipFrame(LipSource):
    at_ms: int = Field(ge=0)


class LipSpeaker(BaseModel, extra="forbid", strict=True, allow_inf_nan=False):
    at_ms: int = Field(ge=0)
    box: list[float] = Field(min_length=4, max_length=4)


class LipSetup(BaseModel, extra="forbid", strict=True, allow_inf_nan=False):
    target: Literal["lip", "audio", "audiovisual"]


class LipDubCue(BaseModel, extra="forbid", strict=True, allow_inf_nan=False):
    start_ms: int = Field(ge=0)
    end_ms: int = Field(gt=0)
    text: str = Field(min_length=1, max_length=20000)
    speaker_id: str | None = Field(default=None, max_length=64)


class LipDubSpeaker(BaseModel, extra="forbid", strict=True, allow_inf_nan=False):
    id: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=80)
    audio_guide: str | None = Field(default=None, max_length=512)
    muted: bool = False


class LipDubRequest(LipSource):
    cues: list[LipDubCue] = Field(min_length=1, max_length=MAX_DUB_CUES)
    speakers: list[LipDubSpeaker] = Field(default_factory=list, max_length=32)
    model_type: str = Field(min_length=1, max_length=200)
    audio_guide: str | None = Field(default=None, max_length=512)
    mix_mode: Literal["replace", "mix"] = "replace"
    original_volume: int = Field(default=20, ge=0, le=100)
    attach_subtitles: bool = True
    include_speaker_labels: bool = False
    seed: int | None = None


class LipRange(LipSource):
    start_ms: int = Field(ge=0)
    end_ms: int = Field(gt=0)
    speaker: LipSpeaker | None = None
    mode: Literal["lip", "audio", "audiovisual"] = "lip"
    language: str | None = None

    @field_validator("language")
    @classmethod
    def check_language(cls, value: str | None) -> str | None:
        if value is None:
            return None
        from .lipread import WHISPER_LANGUAGES
        allowed = {code for code, _ in WHISPER_LANGUAGES}
        if value not in allowed:
            raise ValueError("Unsupported speech language.")
        return value


class GenerateRequest(BaseModel):
    soundtrack_mode: str = Field(default="auto", pattern="^(auto|mix|replace)$")
    soundtrack_volume: int = Field(default=35, ge=0, le=100)
    soundtrack_download: bool = False
    video_source_revision: str | None = Field(default=None, max_length=32)
    song_draft: bool = False
    audio_prompt_type: str | None = None
    model_mode: str | int | None = None
    alt_prompt: str | None = Field(default=None, max_length=20000)
    audio_duration: float | None = Field(default=None, ge=0)
    audio_scale: float | None = Field(default=None, ge=0, le=1)
    model_type: str = Field(max_length=200)
    prompt: str = Field(default="", max_length=20_000)
    negative_prompt: str | None = Field(default=None, max_length=5_000)
    aspect: str = "16:9"
    resolution_tier: str = Field(default="720p", max_length=32)
    duration_s: float = Field(default=5.0, gt=0, le=600)
    duration_mode: str = Field(default="manual", pattern="^(auto|manual)$")
    video_length: int | None = Field(default=None, ge=1, le=20_000)
    quality: str = "balanced"
    seed: int | None = Field(default=-1, ge=-1, le=2**63 - 1)
    batch_size: int | None = Field(default=1, ge=1, le=4)
    preset_id: str | None = Field(default=None, max_length=500)
    preset_revision: str | None = Field(default=None, max_length=200)
    attachments: dict[str, Any] = Field(default_factory=dict, max_length=32)
    image_ref_meta: list[dict[str, Any]] = Field(default_factory=list, max_length=32)
    prompt_parts: dict[str, Any] | None = None
    prompt_raw: str | None = Field(default=None, max_length=20_000)
    preset_lora_edits: list[dict[str, Any]] = Field(default_factory=list, max_length=128)
    loras: list[Any] = Field(default_factory=list, max_length=32)
    advanced_overrides: dict[str, Any] = Field(default_factory=dict, max_length=128)
    image_controls: dict[str, Any] = Field(default_factory=dict, max_length=64)
    reference_mode: str = ""
    task_name: str = ""
    image_framing: str = Field(default="manual", pattern="^(manual|source|model)$")
    edit_size: str = Field(default="source", pattern="^(source|model)$")
    upscale_scale: float = Field(default=2, gt=1, allow_inf_nan=False)
    upscale_tiled: bool = False
    upscale_detail: str = Field(default="balanced", pattern="^(faithful|balanced|creative)$")
    upscale_preserve: list[str] = Field(default_factory=lambda: ["composition", "style", "identity"], max_length=3)
    video_edit_mode: str = ""
    image_edit_mode: str = ""
    denoising_strength: float | None = Field(default=None, ge=0.05, le=1.0)
    keep_frames_video_source: int | None = Field(default=None, ge=1, le=2000)
    video_outpaint_mode: str = ""
    video_outpaint_ratio: str = ""
    video_outpaint_margins: str = ""


class VideoExport(BaseModel):
    path: str
    revision: str
    preset: str = ""
    quality: int | None = Field(default=None, ge=12, le=35)


class VideoCut(BaseModel):
    path: str
    revision: str
    start: float = Field(ge=0, allow_inf_nan=False)
    end: float = Field(gt=0, allow_inf_nan=False)
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    width: int = Field(ge=2)
    height: int = Field(ge=2)
    output_width: int = Field(ge=2, le=8192)
    output_height: int = Field(ge=2, le=8192)
    audio: bool = True
    rotate: int = Field(default=0, ge=0, le=270, multiple_of=90)
    flip: bool = False


class CropImageRequest(BaseModel):
    rotate: int = Field(default=0, ge=0, le=270, multiple_of=90)
    flip: bool = False
    path: str
    revision: str
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    width: int = Field(ge=16)
    height: int = Field(ge=16)
    output_width: int | None = Field(default=None, ge=1)
    output_height: int | None = Field(default=None, ge=1)


class GalleryImage(BaseModel):
    path: str
    revision: str
    references: list[str] = Field(default_factory=list)
    timestamp: float | None = Field(default=None, ge=0.0)


class RestoreTrashRequest(BaseModel):
    trash_id: str = Field(max_length=64)


class DeleteBatchRequest(BaseModel):
    items: list[GalleryImage] = Field(min_length=1, max_length=200)


class SecondaryProcessor(BaseModel):
    process_id: str
    parameters: dict[str, Any] = Field(default_factory=dict)


class PostprocessRequest(BaseModel):
    secondary: SecondaryProcessor | None = None
    path: str
    revision: str
    process_id: str
    parameters: dict[str, Any] = Field(default_factory=dict)


class EnhanceQualityRequest(BaseModel):
    path: str
    revision: str
    preset: str = Field(default="realistic", pattern="^(realistic|animation|cgi)$")
    engine: str = Field(default="", max_length=64)
    strength: float = Field(default=100, ge=10, le=100)


def _same_origin(headers) -> bool:
    """CSRF guard: a browser Origin, when present, must match the Host.

    Requests without an Origin (curl, MCP, same-origin GETs) are allowed;
    cross-site form/fetch posts always carry a foreign Origin and are refused.
    """
    origin = headers.get("origin")
    if not origin:
        return True
    from urllib.parse import urlsplit
    host = (headers.get("host") or "").strip().lower()
    return bool(host) and urlsplit(origin).netloc.lower() == host


def create_app(service, *, title: str = "WanGP Studio") -> FastAPI:
    app = FastAPI(title=title, docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def csrf_guard(request: Request, call_next):
        if request.method not in ("GET", "HEAD", "OPTIONS") and not _same_origin(request.headers):
            return JSONResponse({"detail": "Cross-origin request refused."}, status_code=403)
        return await call_next(request)

    @app.exception_handler(SessionUnavailable)
    async def unavailable(request, error):
        return JSONResponse({"detail": str(error)}, status_code=503, headers={"Retry-After": "2"})

    @app.get("/", response_class=HTMLResponse)
    def index():
        page = (WEB / "index.html").read_text(encoding="utf-8")
        try:
            version = json.loads((WEB.parent / "plugin_info.json").read_text(encoding="utf-8")).get("version", "")
        except Exception:
            version = ""
        page = page.replace("__STUDIO_VERSION__", str(version))
        page = re.sub(
            r'(href|src)="(assets/)([^"?]+)"',
            lambda m: f'{m[1]}="{m[2]}{m[3]}?v={(WEB / m[3]).stat().st_mtime_ns}"' if (WEB / m[3]).is_file() else m[0],
            page,
        )
        return HTMLResponse(page, headers={"Cache-Control": "no-cache"})

    @app.get("/assets/{name:path}")
    def asset(name: str):
        if not ASSET.fullmatch(name) or not (WEB / name).is_file():
            raise HTTPException(404)
        return FileResponse(WEB / name, headers={"Cache-Control": "no-cache"})

    @app.get("/api/catalog")
    async def catalog():
        return await run_in_threadpool(service.list_catalog)

    @app.get("/api/models/{model_type}/download-size")
    async def download_size(model_type: str):
        return await run_in_threadpool(service.download_size, model_type)

    @app.get("/api/postprocess/{kind}/{process_id}/download-size")
    async def postprocess_download_size(kind: str, process_id: str):
        try:
            return await run_in_threadpool(service.postprocess_download_size, kind, process_id)
        except KeyError as error:
            raise HTTPException(404, error.args[0]) from None

    @app.get("/api/models/{model_type}/presets/{preset_id:path}/download-size")
    async def preset_download_size(model_type: str, preset_id: str):
        try:
            return await run_in_threadpool(service.preset_download_size, model_type, preset_id)
        except KeyError as error:
            raise HTTPException(404, error.args[0]) from None

    @app.get("/api/models/{model_type}")
    async def model_schema(model_type: str):
        try:
            return await run_in_threadpool(service.model_schema, model_type)
        except KeyError as error:
            raise HTTPException(404, error.args[0]) from None

    @app.post("/api/upload")
    async def upload(file: UploadFile = File(...)):
        # Stream with a hard cap instead of reading an unbounded upload.
        from .service import MAX_UPLOAD_BYTES

        chunks = bytearray()
        while chunk := await file.read(1024 * 1024):
            chunks.extend(chunk)
            if len(chunks) > MAX_UPLOAD_BYTES:
                raise HTTPException(413, f"File is too large (limit {MAX_UPLOAD_BYTES // (1024 * 1024)} MB).")
        data = bytes(chunks)
        if not data:
            raise HTTPException(400, "Uploaded file is empty.")
        try:
            return await run_in_threadpool(service.upload_attachment, file.filename or "upload.bin", data)
        except ValueError as error:
            raise HTTPException(400, str(error)) from None

    @app.post("/api/output-size")
    async def output_size(request: GenerateRequest):
        return await submit(service.preview_output, request)

    @app.post("/api/prompt-preview")
    async def prompt_preview(request: GenerateRequest):
        return await submit(service.preview_prompt, request)

    @app.post("/api/generate")
    async def generate(request: GenerateRequest):
        return await submit(service.generate, request)

    @app.post("/api/enhance")
    async def enhance(request: GenerateRequest):
        return await submit(service.enhance, request)

    async def submit(action, request):
        try:
            return await run_in_threadpool(action, request.model_dump())
        except (KeyError, FileNotFoundError) as error:
            raise HTTPException(404, str(error)) from None
        except PermissionError as error:
            raise HTTPException(403, str(error)) from None
        except (ValueError, TypeError) as error:
            raise HTTPException(400, str(error)) from None

    @app.get("/api/pipelines")
    def pipelines():
        return service.pipelines.library()

    @app.get("/api/pipelines/{job_id}")
    def pipeline_snapshot(job_id: str):
        if not re.fullmatch(r"[0-9a-f]{32}", job_id):
            raise HTTPException(404)
        path = service.pipelines.folder / "runs" / (job_id + ".json")
        if not path.is_file() or path.is_symlink():
            raise HTTPException(404, "Run snapshot unavailable.")
        return json.loads(path.read_text(encoding="utf-8"))

    @app.post("/api/pipelines")
    def pipeline_action(data: dict[str, Any]):
        from .pipelines import ConflictError
        try:
            if len(json.dumps(data)) > 2_000_000:
                raise ValueError("Pipeline configuration too large.")
            return service.pipelines.command(data)
        except ConflictError as error:
            return JSONResponse({"detail": str(error), "conflict": True, **error.payload}, status_code=409)
        except (KeyError, AttributeError, TypeError, ValueError, OSError) as error:
            raise HTTPException(400, str(error)) from None

    @app.post("/api/pipelines/save-intermediate")
    def pipeline_save_intermediate(data: dict[str, Any]):
        try:
            payload = {k: v for k, v in data.items() if k != "action"}
            payload["action"] = "save_intermediate"
            return service.pipelines.command(payload)
        except (KeyError, AttributeError, TypeError, ValueError, OSError) as error:
            raise HTTPException(400, str(error)) from None

    @app.get("/api/jobs")
    def jobs():
        return {"jobs": service.list_jobs()}

    @app.post("/api/jobs/cancel-all")
    def cancel_all_jobs():
        return service.cancel_all_jobs()

    @app.post("/api/jobs/{job_id}/cancel")
    def cancel_job(job_id: str):
        try:
            return service.cancel_job(job_id)
        except KeyError as error:
            raise HTTPException(404, error.args[0]) from None

    @app.get("/api/soundtracks/{job_id}/{kind}")
    def preview_soundtrack(job_id: str, kind: str):
        try:
            return FileResponse(service.soundtrack_preview(job_id, kind), headers={"Cache-Control": "no-store"})
        except (KeyError, ValueError):
            raise HTTPException(404, "Soundtrack preview is no longer available.") from None

    @app.post("/api/soundtracks/{job_id}/{action}")
    def finish_soundtrack(job_id: str, action: str):
        try:
            return service.finish_soundtrack(job_id, action)
        except (KeyError, ValueError, OSError) as exc:
            raise HTTPException(400, str(exc)) from None

    @app.get("/api/gallery")
    async def gallery(limit: int = 60, q: str = "", kind: str = "all"):
        limit = max(1, min(int(limit), 1000))
        return await run_in_threadpool(service.list_gallery_page, limit, q, kind)

    @app.get("/api/reference-uploads")
    def reference_uploads():
        return {"items": service.reference_uploads()}

    @app.post("/api/gallery/crop")
    def crop_gallery_image(request: CropImageRequest):
        try:
            return service.crop_image(request.path, request.revision, request.x, request.y, request.width, request.height, request.output_width, request.output_height, request.rotate, request.flip)
        except FileNotFoundError:
            raise HTTPException(404, "This item is no longer in the gallery.") from None
        except PermissionError as error:
            raise HTTPException(403, str(error)) from None
        except (ValueError, OSError) as error:
            raise HTTPException(400, str(error)) from None

    @app.post("/api/gallery/restore-trash")
    def restore_gallery_trash(request: RestoreTrashRequest):
        try:
            return service.restore_trash(request.trash_id)
        except FileNotFoundError as error:
            raise HTTPException(404, str(error)) from None
        except PermissionError as error:
            raise HTTPException(403, str(error)) from None
        except (ValueError, OSError) as error:
            raise HTTPException(400, str(error)) from None

    @app.post("/api/gallery/delete-batch")
    def delete_gallery_batch(request: DeleteBatchRequest):
        try:
            return service.delete_batch([item.model_dump() for item in request.items])
        except FileNotFoundError:
            raise HTTPException(404, "One or more selected items are no longer in the gallery.") from None
        except PermissionError as error:
            raise HTTPException(403, str(error)) from None
        except (ValueError, OSError) as error:
            raise HTTPException(400, str(error)) from None

    @app.post("/api/gallery/{action}")
    def image_action(action: str, image: GalleryImage):
        try:
            if action == "settings":
                return service.image_settings(image.path, image.revision)
            if action == "delete":
                return service.delete_image(image.path, image.revision)
            if action == "link":
                return service.link_references(image.path, image.revision, image.references)
            if action == "last-frame":
                return service.extract_last_frame(image.path, image.revision)
            if action == "frame-times":
                return {"times": service.video_times(image.path, image.revision)}
            if action == "save-frame":
                if image.timestamp is None:
                    raise ValueError("Choose a frame first.")
                return service.save_frame(image.path, image.revision, image.timestamp)
            if action == "frame":
                return service.extract_frame(image.path, image.revision, image.timestamp)
            raise HTTPException(404)
        except FileNotFoundError:
            raise HTTPException(404, "This item is no longer in the gallery.") from None
        except PermissionError as error:
            raise HTTPException(403, str(error)) from None
        except (ValueError, OSError) as error:
            raise HTTPException(400, str(error)) from None
        except SessionUnavailable:
            raise
        except RuntimeError as error:
            raise HTTPException(500, str(error)) from None

    @app.get("/api/postprocess/catalog")
    async def postprocess_catalog():
        return await run_in_threadpool(service.list_postprocesses)

    @app.post("/api/postprocess")
    async def postprocess(request: PostprocessRequest):
        return await submit(service.postprocess, request)

    @app.get("/api/enhance-quality/catalog")
    async def enhance_quality_catalog():
        return await run_in_threadpool(service.enhance_quality_catalog)

    @app.post("/api/enhance-quality")
    async def enhance_quality(request: EnhanceQualityRequest):
        return await submit(service.enhance_quality, request)

    @app.get("/api/file")
    def media_file(path: str, download: bool = False):
        try:
            file = service.resolve_safe_file(path)
        except PermissionError as error:
            raise HTTPException(403, str(error)) from None
        except FileNotFoundError as error:
            raise HTTPException(404, str(error)) from None
        return FileResponse(file, filename=file.name if download else None, headers={"Cache-Control": "no-cache"})

    @app.get("/api/video/lipread/status")
    def lip_status():
        from .lipread_jobs import readiness
        return readiness()

    @app.post("/api/video/lipread/probe")
    async def lip_probe(request: LipSource):
        def check(spec):
            info = service.lip_probe(spec["path"], spec["revision"])
            return {
                "display_size": info["display_size"],
                "duration_ms": info["duration_ms"],
                "has_audio": info["has_audio"],
            }
        return await submit(check, request)

    @app.post("/api/video/lipread/setup")
    async def lip_setup(request: LipSetup):
        return await submit(lambda spec: service.lip_jobs.submit_setup(spec["target"]), request)

    @app.post("/api/video/lipread/dub")
    async def lip_dub(request: LipDubRequest):
        return await submit(service.dub_video, request)

    @app.post("/api/video/lipread/faces")
    async def lip_faces(request: LipFrame):
        return await submit(lambda spec: service.lip_jobs.submit(spec, True), request)

    @app.post("/api/video/lipread")
    async def lip_start(request: LipRange):
        return await submit(service.lip_jobs.submit, request)

    def lip_record(job_id, cancel):
        try:
            return service.lip_jobs.get(job_id, cancel)
        except KeyError:
            raise HTTPException(404, "Analysis expired. Analyze this range again.") from None

    @app.get("/api/video/lipread/{job_id}")
    def lip_result(job_id: str):
        return lip_record(job_id, False)

    @app.post("/api/video/lipread/{job_id}/cancel")
    def lip_cancel(job_id: str):
        return lip_record(job_id, True)

    @app.post("/api/video/export-options")
    async def export_options(request: VideoExport):
        return await submit(lambda spec: service.export_options(spec["path"], spec["revision"]), request)

    @app.post("/api/video/export")
    async def export_video(request: VideoExport):
        return await submit(service.export_video, request)

    @app.post("/api/video/cut")
    async def cut_video(request: VideoCut):
        return await submit(service.crop_video, request)

    @app.get("/api/video/details")
    def video_details(path: str, revision: str):
        try:
            return service.video_details(path, revision)
        except PermissionError as error:
            raise HTTPException(403, str(error)) from None
        except FileNotFoundError:
            raise HTTPException(404, "Video no longer available.") from None
        except (OSError, ValueError) as error:
            raise HTTPException(400, str(error)) from None

    @app.get("/api/media-meta")
    async def media_meta(path: str):
        try:
            return await run_in_threadpool(service.media_meta, path)
        except PermissionError as error:
            raise HTTPException(403, str(error)) from None
        except FileNotFoundError as error:
            raise HTTPException(404, str(error)) from None

    @app.get("/api/3d/view")
    async def view_3d(path: str, revision: str, angle: str = "front", mode: str = "shaded", resolution: int = 512):
        try:
            data = await run_in_threadpool(service.render_3d_view, path, revision, angle, mode, resolution)
            return Response(content=data, media_type="image/png", headers={"Cache-Control": "no-cache"})
        except PermissionError as error:
            raise HTTPException(403, str(error)) from None
        except FileNotFoundError:
            raise HTTPException(404, "3D asset no longer available.") from None
        except (ValueError, OSError) as error:
            raise HTTPException(400, str(error)) from None

    @app.websocket("/api/events")
    async def events(socket: WebSocket):
        if not _same_origin(getattr(socket, "headers", {})):
            await socket.close(code=1008)
            return
        await socket.accept()
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue = asyncio.Queue(maxsize=256)
        # Only one queued preview per job. A slow client needs the newest clip,
        # while progress, completion and gallery events keep their ordering.
        previews = {}

        def enqueue(event):
            if event["type"] == "preview":
                jid = event["id"]
                if jid in previews:
                    previews[jid] = event
                    return
                if queue.full():
                    return
                previews[jid] = event
                queue.put_nowait({"type": "preview", "id": jid})
            elif queue.full():
                # Reconnect and resync instead of silently losing a terminal event.
                send_task.cancel()
            else:
                queue.put_nowait(event)

        async def sender():
            while True:
                event = await queue.get()
                if event["type"] == "preview":
                    event = previews.pop(event["id"])
                await socket.send_text(json.dumps(event, default=str))

        async def receiver():
            if hasattr(socket, "receive"):
                while True:
                    message = await socket.receive()
                    if message.get("type") == "websocket.disconnect":
                        break
            else:
                with suppress(KeyError):
                    async for _ in socket.iter_text():
                        pass

        send_task = asyncio.create_task(sender())
        recv_task = asyncio.create_task(receiver())
        unsubscribe = service.subscribe(lambda ev: loop.call_soon_threadsafe(enqueue, ev))
        try:
            done, _ = await asyncio.wait([send_task, recv_task], return_when=asyncio.FIRST_COMPLETED)
            if send_task.cancelled():
                with suppress(WebSocketDisconnect, RuntimeError):
                    await socket.close(code=1013)
            for task in done:
                with suppress(WebSocketDisconnect, RuntimeError, asyncio.CancelledError):
                    task.result()
        finally:
            unsubscribe()
            for task in (send_task, recv_task):
                task.cancel()
            await asyncio.gather(send_task, recv_task, return_exceptions=True)

    return app
