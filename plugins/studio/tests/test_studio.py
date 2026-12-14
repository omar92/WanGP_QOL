import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
from PIL import Image

from plugins.studio.api import create_app
from plugins.studio.service import StudioService
from shared.utils.setting_names import settings_error


class StudioTests(TestCase):
    def setUp(self):
        self.session = Mock()
        self.session.get_model_def.return_value = {
            "metadata": {"main_output": ["image"]}, "lock_inference_steps": True, "no_lora": True,
        }
        self.session.get_default_settings.return_value = {
            "num_inference_steps": 8, "guidance2_scale": 3, "sample_solver": "",
            "guidance_scale": 1, "custom_settings": {"style": "plain"},
            "batch_size": 2, "repeat_generation": 4,
        }
        self.session.get_model_settings.return_value = {"content": {"repeat_generation": 4, "batch_size": 3}}
        self.session.merge_settings_with_defaults.side_effect = lambda settings: {
            **self.session.get_default_settings.return_value, **settings,
        }
        self.service = StudioService(session_override=self.session)

    @patch("plugins.studio.service.threading.Thread")
    def test_batch_and_preview(self, thread):
        result = self.service.generate({
            "model_type": "example", "seed": 42, "batch_size": 2, "preset_id": "example",
            "image_controls": {"repeat_generation": 4, "batch_size": 4},
        })
        calls = self.session.submit_task.call_args_list
        self.assertEqual([(c.args[0]["seed"], c.args[0]["batch_size"], c.args[0]["repeat_generation"])
                          for c in calls], [(42, 1, 1), (43, 1, 1)])
        preview = calls[0].kwargs["callbacks"].on_preview
        job = result["jobs"][0]["id"]
        preview(None)
        preview(SimpleNamespace(image=object()))
        broken = Mock()
        broken.convert.side_effect = ValueError("invalid frame")
        with self.assertLogs("plugins.studio.service", "WARNING"):
            preview(SimpleNamespace(image=broken))
        update = SimpleNamespace(image=Image.new("RGB", (8, 8)))
        preview(update)
        self.assertTrue(self.service._previews.pop(job).startswith("data:image/jpeg;base64,"))
        del self.service._jobs[job]
        preview(update)
        self.assertNotIn(job, self.service._previews)

    def test_schema_and_overrides_agree(self):
        fields = self.service.model_schema("example")["fields"]
        self.assertEqual({field["key"] for field in fields}, {"style", "guidance_scale"})
        for key in ("num_inference_steps", "guidance2_scale", "sample_solver"):
            with self.assertRaisesRegex(ValueError, "Unsupported setting"):
                self.service._prepare_settings(self.session, {"model_type": "example", "advanced_overrides": {key: 1}})
        settings, _, _ = self.service._prepare_settings(self.session, {
            "model_type": "example", "advanced_overrides": {"style": "ink", "guidance_scale": 2},
        })
        self.assertEqual(settings["guidance_scale"], 2)
        self.assertEqual(settings["custom_settings"]["style"], "ink")

    def test_startup(self):
        plugin = Mock()
        plugin.deepy.web_session.side_effect = RuntimeError("not attached")
        client = TestClient(create_app(StudioService(plugin)))
        for response in (client.get("/api/catalog"), client.get("/api/models/example"),
                         client.post("/api/generate", json={"model_type": "example"})):
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.headers["Retry-After"], "2")
        plugin.deepy.web_session.side_effect = None
        plugin.deepy.web_session.return_value = self.session
        self.assertEqual(client.get("/api/models/example").status_code, 200)

    def test_restore_references_and_wrong_slot(self):
        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            result = Path(directory) / "result.png"
            Image.new("RGB", (8, 8)).save(result)
            source = service.upload_attachment("ref.PNG", result.read_bytes())
            result.with_suffix(".json").write_text(json.dumps({
                "type": "WanGP", "model_type": "example", "batch_size": 3, "repeat_generation": 4,
                "image_refs": [source["path"], "missing.png"],
            }), encoding="utf8")
            request = {"path": result.name, "revision": str(result.stat().st_mtime_ns)}
            client = TestClient(create_app(service))
            response = client.post("/api/gallery/settings", json=request)
            self.assertEqual(response.status_code, 200, response.text)
            restored = response.json()
            self.assertFalse({"batch_size", "repeat_generation"} & restored["controls"].keys())
            refs = restored["attachments"]["image_refs"]
            self.assertEqual(refs[0]["path"], source["path"])
            self.assertEqual(refs[1], {"name": "missing.png", "missing": True})
            self.session.get_model_def.return_value["inpaint_support"] = True
            wrong = service.upload_attachment("track.flac", b"test")
            with self.assertRaisesRegex(ValueError, "Wrong file type for image_mask"):
                service._prepare_settings(self.session, {"model_type": "example", "attachments": {
                    "image_guide": source["path"], "image_mask": wrong["path"],
                }})
            plugin = Mock()
            plugin.deepy.web_session.side_effect = RuntimeError("not attached")
            offline = TestClient(create_app(StudioService(plugin, outputs_dir_override=directory)))
            self.assertEqual(offline.post("/api/gallery/settings", json=request).status_code, 503)


    def test_accelerator_settings_and_creative_loras(self):
        self.session.get_model_def.return_value = {"metadata": {"main_output": ["video"]}}
        self.session.get_default_settings.return_value = {"num_inference_steps": 30, "guidance_scale": 6}
        self.session.list_loras.return_value = {"loras": ["turbo.safetensors", "art.safetensors"]}
        key = "accelerator_profile:demo/Turbo 4 Steps.json"
        profile = {"activated_loras": ["https://example.org/turbo.safetensors"],
                   "loras_multipliers": "0.9", "num_inference_steps": 4, "guidance_scale": 1,
                   "merge_loras": "merge before"}
        def get_settings(model, setting_id=None, **kwargs):
            return {"content": profile} if setting_id else {"settings": [{"id": key, "type": "accelerator profile"}]}
        self.session.get_model_settings.side_effect = get_settings
        entry, = self.service.model_schema("example")["presets"]
        self.assertEqual(entry["name"], "Turbo 4 Steps")
        self.assertEqual(entry["files"][0]["status"], "installed")
        payload = {"model_type": "example", "preset_id": key, "preset_revision": entry["revision"],
                   "loras": ["turbo.safetensors", {"file": "art.safetensors", "multiplier": .4}],
                   "advanced_overrides": {"guidance_scale": 6}}
        settings, _, _ = self.service._prepare_settings(self.session, payload)
        self.assertNotIn("merge_loras", settings)
        self.assertEqual(settings_error(settings), "")
        self.assertEqual(settings["activated_loras"], [profile["activated_loras"][0], "art.safetensors"])
        self.assertEqual(settings["loras_multipliers"], "0.9 0.4")
        self.assertEqual(settings["guidance_scale"], 6)
        self.assertEqual(settings["num_inference_steps"], 4)
        profile["num_inference_steps"] = 8
        with self.assertRaisesRegex(ValueError, "preset changed"):
            self.service._prepare_settings(self.session, payload)

    def test_profile_refresh_and_missing_files(self):
        self.session.get_model_def.return_value["no_lora"] = False
        self.session.list_loras.return_value = {"loras": []}
        profiles = {"preset:Demo.json": {"activated_loras": ["https://example.org/a.safetensors","b.safetensors"]},
                    "user_settings:Other.json": {"model_type": "other"}}
        def get_settings(model, setting_id=None, **kwargs):
            if setting_id:
                return {"content": profiles[setting_id]}
            return {"settings": [{"id": k, "type": "preset"} for k in profiles]}
        self.session.get_model_settings.side_effect = get_settings
        entry, = self.service.model_schema("example")["presets"]
        self.assertEqual([f["status"] for f in entry["files"]], ["download","missing"])
        profiles["preset:New.json"] = {"custom_settings": {"style": "ink"}}
        updated = self.service.model_schema("example")["presets"]
        self.assertEqual(updated[-1]["values"]["style"], "ink")

    def test_last_frame_uses_terminal_image(self):
        with TemporaryDirectory() as directory:
            service = StudioService(outputs_dir_override=directory)
            try:
                ffmpeg = service._ffmpeg_bin()
            except RuntimeError as error:
                self.skipTest(str(error))
            clip = Path(directory) / "last.mkv"
            # Only the last frame is blue. Seeking near the end alone returns red.
            subprocess.run([ffmpeg, "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                            "-s", "32x32", "-r", "10", "-i", "-", "-c:v", "ffv1", str(clip)],
                           input=(bytes([255, 0, 0]) * (19*32*32) + bytes([0, 0, 255]) * (32*32)),
                           capture_output=True, check=True)
            frame = service.extract_last_frame(clip.name, str(clip.stat().st_mtime_ns))
            with Image.open(service.resolve_safe_file(frame["path"])) as image:
                self.assertEqual(image.convert("RGB").getpixel((0, 0)), (0, 0, 255))

    def test_exact_video_restore_and_duration_edit(self):
        self.session.get_model_def.return_value = {
            "metadata": {"main_output": ["video"]}, "fps": 30, "frames_steps": 1,
        }
        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            self.session.submit_task.return_value.result.return_value = SimpleNamespace(success=True)
            client = TestClient(create_app(service))
            clip = Path(directory) / "test.mp4"
            clip.touch()
            raw = dict(type="WanGP", model_type="example", resolution="1024x576", video_length=61)
            with patch("plugins.studio.service.read_media_settings", return_value=raw):
                saved = service.media_settings(clip.name, str(clip.stat().st_mtime_ns))
            self.assertEqual(saved["video_length"], 61)
            payload = dict(model_type="example", video_length=saved["video_length"],
                           duration_s=saved["duration_s"], resolution_tier=saved["resolution"])
            self.assertEqual(client.post("/api/generate", json=payload).status_code, 200)
            settings = self.session.submit_task.call_args.args[0]
            self.assertEqual((settings["resolution"], settings["video_length"]), ("1024x576", 61))
            del payload["video_length"]
            payload["duration_s"] = 3
            self.assertEqual(client.post("/api/generate", json=payload).status_code, 200)
            self.assertEqual(self.session.submit_task.call_args.args[0]["video_length"], 90)

    def test_reference_relink_preserves_other_sources(self):
        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            client = TestClient(create_app(service))
            root = Path(directory)
            (root / "ref.png").touch()
            (root / "sound.wav").touch()
            for kind, ext, task in (("3d", "glb", "Image to 3D"), ("video", "mp4", "Reference to video"),
                                    ("image", "png", "Edit with references")):
                with self.subTest(kind=kind):
                    self.session.get_model_def.return_value = {"metadata": {"main_output": [kind]}}
                    path = root / ("output." + ext)
                    path.touch()
                    request = dict(path=path.name, revision=str(path.stat().st_mtime_ns))
                    inputs = {"image_refs": ["lost.png"]}
                    if kind == "video":
                        inputs["audio_guide"] = "sound.wav"
                    service._jobs["job"] = {}
                    handle = Mock(cancel_requested=False)
                    handle.result.return_value = SimpleNamespace(success=True, generated_files=[str(path)])
                    service._watch_job("job", handle, inputs)
                    raw = dict(type="WanGP", model_type="example")
                    with patch("plugins.studio.service.read_media_settings", return_value=raw):
                        saved = client.post("/api/gallery/settings", json=request).json()
                        self.assertEqual(saved["task"], task)
                        self.assertTrue(saved["attachments"]["image_refs"][0]["missing"])
                        linked = client.post("/api/gallery/link", json={**request, "references": ["ref.png"]})
                        self.assertEqual(linked.status_code, 200, linked.text)
                        after = client.post("/api/gallery/settings", json=request).json()["attachments"]
                        self.assertEqual(after["image_refs"][0]["path"], "ref.png")
                        if kind == "video":
                            self.assertEqual(after["audio_guide"]["path"], "sound.wav")

    def test_postprocess_image_references(self):
        from postprocessing import catalog
        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            source = Path(directory) / "video.mp4"
            source.touch()
            ref = service.upload_attachment("face.png", b"test")
            process = {"id": "example", "type": catalog.PROCESS_TYPE_SPATIAL_UPSAMPLING,
                       "parameters": [{"name": "reference_images", "component": "images",
                                       "type": "array", "media_type": "image"}]}
            payload = dict(path=source.name, revision=str(source.stat().st_mtime_ns),
                           process_id="example", parameters={"reference_images": [ref["path"]]})
            with patch.object(catalog, "find_processes", return_value=[process]), \
                 patch.object(catalog, "build_process_value", return_value="example"), \
                 patch("plugins.studio.service.threading.Thread"):
                service.postprocess(payload)
                kwargs = self.session.submit_media_postprocessing.call_args.kwargs
                self.assertEqual(kwargs["postprocessing_reference_images"], [ref["abs_path"]])
                for invalid in ([source.name], [], [42], ["../outside.png"]):
                    payload["parameters"]["reference_images"] = invalid
                    with self.assertRaises((ValueError, PermissionError)):
                        service.postprocess(payload)
