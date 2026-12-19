"""Image canvas placement and experimental reference-editor outpainting."""
import json
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import uuid

from PIL import Image, ImageDraw, ImageFilter, ImageOps


def placement(size, ratio, margins, resolution):
    """Return the fitted original rectangle as x, y, width, height."""
    from shared.utils.utils import resolve_outpainting_dims

    dims = [int(v) for v in margins.split()] if margins else [0, 0, 50, 50]
    w, h = size
    top_pct, bottom_pct, left_pct, right_pct = resolve_outpainting_dims(h, w, dims, ratio)
    top_px = max(0, round(h * top_pct / 100.0))
    bottom_px = max(0, round(h * bottom_pct / 100.0))
    left_px = max(0, round(w * left_pct / 100.0))
    right_px = max(0, round(w * right_pct / 100.0))
    if top_px == 0 and bottom_px == 0 and left_px == 0 and right_px == 0:
        raise ValueError("The source image already matches this aspect ratio. Choose another aspect ratio or use Custom margins.")
    new_w = max(16, w + left_px + right_px)
    new_h = max(16, h + top_px + bottom_px)

    out_w, out_h = map(int, resolution.split("x"))
    uniform_s = min(out_w / max(1, new_w), out_h / max(1, new_h))
    dst_w = max(1, min(out_w, round(w * uniform_s)))
    dst_h = max(1, min(out_h, round(h * uniform_s)))

    pad_x = max(0, out_w - dst_w)
    pad_y = max(0, out_h - dst_h)
    total_x_pad = left_px + right_px
    total_y_pad = top_px + bottom_px
    dst_x = (pad_x // 2 if total_x_pad == 0 else round(pad_x * left_px / total_x_pad)) if pad_x else 0
    dst_y = (pad_y // 2 if total_y_pad == 0 else round(pad_y * top_px / total_y_pad)) if pad_y else 0
    dst_x = max(0, min(out_w - dst_w, dst_x))
    dst_y = max(0, min(out_h - dst_h, dst_y))

    return dst_x, dst_y, dst_w, dst_h


class EditorOutpaintJob:
    """Submit one padded reference and replace its interior in previews and output."""

    def __init__(self, session, settings, root, callbacks, source, box, *, pipeline_prefix=None):
        self.pipeline_prefix = pipeline_prefix
        self.session = session
        self.callbacks = callbacks
        self.root = root
        self.settings = settings.copy()
        if self.settings["seed"] < 0:
            self.settings["seed"] = secrets.randbits(31)
        self.size = tuple(map(int, settings["resolution"].split("x")))
        x, y, w, h = box
        self.origin = x, y
        self.original = source.convert("RGB").resize((w, h), Image.Resampling.LANCZOS)
        # Feather only edges adjoining generated material.
        edge = min(12, w // 8, h // 8)
        matte = Image.new("L", (w, h), 255)
        draw = ImageDraw.Draw(matte)
        for i in range(edge):
            draw.rectangle((i if x else -1, i if y else -1,
                            w-i-1 if x+w < self.size[0] else w,
                            h-i-1 if y+h < self.size[1] else h),
                           outline=round(255 * (i + 1) / (edge + 1)))
        self.matte = matte
        self.cancel_requested = False
        self.prefix = "studioOutpaint_" + uuid.uuid4().hex
        self.tmp = TemporaryDirectory(dir=root, prefix=".studio-outpaint-")
        try:
            guide = Path(self.tmp.name) / "canvas.png"
            canvas = self.original.resize(self.size, Image.Resampling.BILINEAR).filter(ImageFilter.GaussianBlur(24))
            canvas.paste(self.original, self.origin)
            canvas.save(guide)
            canvas.thumbnail((1024, 1024))
            self.initial = canvas
            task = dict(self.settings, image_refs=[str(guide)], output_filename=self.prefix)
            self.handle = session.submit_task(task, callbacks=self)
        except Exception:
            self.tmp.cleanup()
            raise

    def cancel(self):
        self.cancel_requested = True
        self.handle.cancel()

    def composite(self, image, preview=False):
        scale = min(1, 1024 / max(self.size)) if preview else 1

        def scaled(pair):
            return tuple(max(1, round(v * scale)) for v in pair)

        frame = image.convert("RGB").resize(scaled(self.size), Image.Resampling.LANCZOS)
        if scale == 1:
            frame.paste(self.original, self.origin, self.matte)
            return frame
        size = scaled(self.original.size)
        frame.paste(self.original.resize(size), tuple(round(v*scale) for v in self.origin), self.matte.resize(size))
        return frame

    def on_progress(self, update):
        self.callbacks.on_progress(update)
        if self.initial is not None:
            self.callbacks.on_preview(SimpleNamespace(image=self.initial))
            self.initial = None

    def on_preview(self, update):
        self.initial = None
        if isinstance(getattr(update, "image", None), Image.Image):
            self.callbacks.on_preview(SimpleNamespace(image=self.composite(update.image, True)))
        else:
            self.callbacks.on_preview(update)

    def result(self):
        cancelled = SimpleNamespace(success=False, errors=["Cancelled"])
        try:
            result = self.handle.result()
            if self.cancel_requested:
                return cancelled
            if not result.success:
                return result
            raw = next((Path(p) for p in result.generated_files if Path(p).name.startswith(self.prefix)
                        and Path(p).suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")), None)
            if raw is None or raw.resolve().parent != self.root:
                raise ValueError("The editor returned no matching outpaint image.")
            staged = Path(self.tmp.name) / "result.png"
            with Image.open(raw) as image:
                self.composite(ImageOps.exif_transpose(image)).save(staged)
            metadata = self.session.prepare_settings_for_export(self.settings)
            sidecar = staged.with_suffix(".json")
            sidecar.write_text(json.dumps(metadata, ensure_ascii=False), encoding="utf-8")
            if self.cancel_requested:
                return cancelled
            final = self.root / ((self.pipeline_prefix or "AI-Outpaint-" + uuid.uuid4().hex) + ".png")
            sidecar.replace(final.with_suffix(".json"))
            try:
                staged.replace(final)
            except OSError:
                final.with_suffix(".json").unlink(missing_ok=True)
                raise
            return SimpleNamespace(success=True, generated_files=[str(final)])
        finally:
            self.tmp.cleanup()
            for artifact in self.root.glob(self.prefix + "*"):
                if artifact.is_file():
                    artifact.unlink()
