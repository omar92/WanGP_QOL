"""Studio model re-rendering and overlapping native image jobs."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import json
import math
import secrets
import threading
import uuid


def positions(length, tile):
    if length <= tile:
        return [0]
    steps = math.ceil((length - tile) / (tile - min(96, tile // 2)))
    return [round(i * (length - tile) / steps) for i in range(steps + 1)]


def feather(size, left, top):
    from PIL import Image, ImageChops
    w, h = size
    def ramp(n, overlap):
        strip = Image.new("L", (n, 1), 255)
        for i in range(overlap):
            strip.putpixel((i, 0), round(255 * (i + 1) / (overlap + 1)))
        return strip
    return ImageChops.multiply(ramp(w, left).resize(size),
                               ramp(h, top).transpose(Image.Transpose.TRANSPOSE).resize(size))


class TilePreview:
    """Map one native job's frames and progress onto a shared, preview-only mosaic."""
    def __init__(self, callbacks, mosaic, size, box, index, count):
        self.callbacks = callbacks
        self.mosaic = mosaic
        w, h = size
        x, y, right, bottom = box
        left = min(mosaic.width - 1, round(x * mosaic.width / w))
        top = min(mosaic.height - 1, round(y * mosaic.height / h))
        self.box = (left, top, max(left + 1, round(right * mosaic.width / w)),
                    max(top + 1, round(bottom * mosaic.height / h)))
        self.index = index
        self.count = count
        self.finished = False
        self.percent = -1

    def on_progress(self, update):
        if self.finished:
            return
        fraction = min(99, max(0, getattr(update, "progress", 0) or 0))
        percent = int((100 * self.index + fraction) / self.count)
        if percent <= self.percent:
            return
        self.percent = percent
        self.callbacks.on_progress(SimpleNamespace(
            phase="tiles", progress=percent, status=f"Rendering tile {self.index+1} of {self.count}"))

    def on_preview(self, update):
        from PIL import Image, ImageDraw
        if self.finished:
            return
        frame = self.mosaic.copy()
        x, y, right, bottom = self.box
        image = getattr(update, "image", None)
        if isinstance(image, Image.Image):
            frame.paste(image.convert("RGB").resize((right-x, bottom-y)), (x, y))
        draw = ImageDraw.Draw(frame)
        draw.rectangle((x, y, right-1, bottom-1), outline="#112c30", width=4)
        draw.rectangle((x, y, right-1, bottom-1), outline="#73f0ca", width=2)
        self.callbacks.on_preview(SimpleNamespace(image=frame))

    def finish(self, blended):
        self.finished = True
        x, y, right, bottom = self.box
        self.mosaic.paste(blended.resize((right-x, bottom-y)), (x, y))
        self.callbacks.on_preview(SimpleNamespace(image=self.mosaic.copy()))


class TileJob:
    """A single cancellable Studio handle. Only the watcher thread waits on WanGP."""
    def __init__(self, session, settings, output_dir, callbacks, tile):
        self.tile = tile
        self.session = session
        self.settings = settings
        self.root = output_dir
        self.callbacks = callbacks
        self.cancel_requested = False
        self.active = None
        self.lock = threading.Lock()

    def cancel(self):
        with self.lock:
            self.cancel_requested = True
            active = self.active
        if active:
            active.cancel()

    def result(self):
        from PIL import Image, ImageOps
        settings = self.settings.copy()
        w, h = map(int, settings["resolution"].split("x"))
        tw, th = self.tile
        xs, ys = positions(w, tw), positions(h, th)
        count = len(xs) * len(ys)
        if settings["seed"] < 0:
            settings["seed"] = secrets.randbits(31)
        export_settings = settings.copy()
        settings["resolution"] = f"{tw}x{th}"
        ref = bool(settings.get("image_refs"))
        source = settings["image_refs"][0] if ref else settings["image_guide"]
        cancelled = SimpleNamespace(success=False, errors=["Cancelled"])
        with TemporaryDirectory(dir=self.root, prefix=".studio-tiles-") as tmp:
            with Image.open(source) as img:
                base = ImageOps.exif_transpose(img).convert("RGB").resize((w, h), Image.Resampling.LANCZOS)
            canvas = Image.new("RGB", (w, h))
            scale = min(1, 1024 / max(w, h))
            mosaic = base.resize((max(1, round(w * scale)), max(1, round(h * scale))))
            for row, y in enumerate(ys):
                for col, x in enumerate(xs):
                    if self.cancel_requested:
                        return cancelled
                    i = row * len(xs) + col
                    box = (x, y, x + tw, y + th)
                    preview = TilePreview(self.callbacks, mosaic, base.size, box, i, count)
                    preview.on_progress(None)
                    preview.on_preview(None)
                    path = Path(tmp) / f"{i}.png"
                    base.crop(box).save(path)
                    key = "image_refs" if ref else "image_guide"
                    settings[key] = [str(path)] if ref else str(path)
                    prefix = "studioTile_" + uuid.uuid4().hex
                    settings["output_filename"] = prefix
                    try:
                        handle = self.session.submit_task(settings.copy(), callbacks=preview)
                        with self.lock:
                            self.active = handle
                        if self.cancel_requested:
                            handle.cancel()
                        result = handle.result()
                        with self.lock:
                            self.active = None
                        if self.cancel_requested:
                            return cancelled
                        if not result.success:
                            return result
                        files = [Path(f) for f in result.generated_files if Path(f).stem.startswith(prefix)]
                        if len(files) != 1:
                            raise ValueError("Expected one named tile image. Use single-pass generation for this model.")
                        with Image.open(files[0]) as output:
                            if output.size != (tw, th):
                                raise ValueError(f"Model returned {output.size} instead of {tw}x{th}. Try another model.")
                            tile = output.convert("RGB")
                        left = xs[col-1] + tw - x if col else 0
                        top = ys[row-1] + th - y if row else 0
                        canvas.paste(tile, (x, y), feather(tile.size, left, top))
                        preview.finish(canvas.crop(box))
                    finally:
                        # Only files named with this private per-tile token belong to us.
                        for artifact in self.root.glob(prefix + "*"):
                            if artifact.is_file():
                                artifact.unlink()
            final = self.root / ("AI-Upscale-" + uuid.uuid4().hex + ".png")
            staged = Path(tmp) / "result.png"
            canvas.save(staged)
            if self.cancel_requested:
                return cancelled
            metadata = self.session.prepare_settings_for_export(export_settings)
            sidecar = staged.with_suffix(".json")
            sidecar.write_text(json.dumps(metadata, ensure_ascii=False), encoding="utf-8")
            if self.cancel_requested:
                return cancelled
            # Publish the image last so gallery readers always see its metadata.
            sidecar.replace(final.with_suffix(".json"))
            try:
                staged.replace(final)
            except OSError:
                final.with_suffix(".json").unlink(missing_ok=True)
                raise
            return SimpleNamespace(success=True, generated_files=[str(final)])
