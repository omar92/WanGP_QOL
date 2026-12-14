import io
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


def _png_bytes(size=(8, 8)):
    """Real PNG bytes: upload_attachment decode-checks images since v0.8.1."""
    buffer = io.BytesIO()
    Image.new("RGB", size).save(buffer, format="PNG")
    return buffer.getvalue()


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
        self.assertTrue(self.service._previews.pop(job)["image"].startswith("data:image/jpeg;base64,"))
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
            ref = service.upload_attachment("face.png", _png_bytes())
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

    def test_video_extend_settings_and_restore(self):
        self.session.get_model_def.return_value = {
            "metadata": {"main_output": ["video"], "media_inputs": {"video": {"continue": True}}},
            "image_prompt_types_allowed": "TSEVL",
        }
        self.session.get_default_settings.return_value = {"keep_frames_video_source": ""}
        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            src = service.upload_attachment("clip.mp4", b"video")
            settings, _, _ = service._prepare_settings(self.session, {
                "model_type": "example",
                "task_name": "Extend a video",
                "keep_frames_video_source": 24,
                "attachments": {"video_source": src["path"]},
            })
            self.assertEqual(settings["video_source"], src["abs_path"])
            self.assertEqual(settings["keep_frames_video_source"], "24")
            self.assertEqual(settings["image_prompt_type"], "V")
            out = Path(directory) / "extended.mp4"
            out.touch()
            raw = {
                "type": "WanGP", "model_type": "example", "video_source": src["abs_path"],
                "image_prompt_type": "V", "keep_frames_video_source": "24",
            }
            with patch("plugins.studio.service.read_media_settings", return_value=raw):
                saved = service.media_settings(out.name, str(out.stat().st_mtime_ns))
            self.assertEqual(saved["task"], "Extend a video")
            self.assertEqual(saved["keep_frames_video_source"], 24)
            self.assertEqual(saved["attachments"]["video_source"]["path"], src["path"])

    def test_video_outpaint_ltx_minimax_and_fasth3_rejection(self):
        from plugins.studio.service import _capabilities_for
        ltx_def = {
            "metadata": {"main_output": ["video"], "media_inputs": {"video": {"control": True}}},
            "video_guide_outpainting": [0, 1],
            "guide_custom_choices": {"choices": [["LTX2 Control", "VG"]]},
        }
        h3_def = {
            "metadata": {"main_output": ["video"], "media_inputs": {"video": {"control": True}}},
            "video_guide_outpainting": [0],
            "guide_custom_choices": {"choices": [["In-Context Guide", "VU"], ["V2V Edit", "GV"]]},
        }
        fasth3_def = {**h3_def, "fasth3": True}
        self.assertTrue(_capabilities_for(ltx_def, ltx_def["metadata"])["video_outpaint"])
        self.assertTrue(_capabilities_for(h3_def, h3_def["metadata"])["video_outpaint"])
        self.assertFalse(_capabilities_for(fasth3_def, fasth3_def["metadata"])["video_outpaint"])

        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            guide = service.upload_attachment("clip.mp4", b"video")

            self.session.get_model_def.return_value = ltx_def
            self.session.get_default_settings.return_value = {"video_guide_outpainting": "#"}
            s_ltx, _, _ = service._prepare_settings(self.session, {
                "model_type": "ltx", "task_name": "Outpaint a video",
                "video_outpaint_mode": "ratio", "video_outpaint_ratio": "16:9", "video_outpaint_margins": "0 0 0 100",
                "attachments": {"video_guide": guide["path"]},
            })
            self.assertEqual(s_ltx["video_prompt_type"], "VG")
            self.assertEqual(s_ltx["video_guide_outpainting_ratio"], "16:9")
            self.assertEqual(s_ltx["video_guide_outpainting"], "0 0 0 100")

            self.session.get_model_def.return_value = h3_def
            self.session.get_default_settings.return_value = {"custom_settings": {"h3_mask_mode": "shared_timestep"}}
            s_h3, _, _ = service._prepare_settings(self.session, {
                "model_type": "h3", "task_name": "Outpaint a video",
                "video_outpaint_mode": "margins", "video_outpaint_margins": "25 25 25 25",
                "attachments": {"video_guide": guide["path"]},
            })
            self.assertEqual(s_h3["video_prompt_type"], "VU")
            self.assertEqual(s_h3["custom_settings"]["h3_mask_mode"], "grouped_rows")
            self.assertEqual(s_h3["video_guide_outpainting"], "25 25 25 25")
            self.assertEqual(s_h3["video_guide_outpainting_ratio"], "")

            with self.assertRaisesRegex(ValueError, "non-zero outpaint margin"):
                service._prepare_settings(self.session, {
                    "model_type": "h3", "task_name": "Outpaint a video",
                    "video_outpaint_mode": "margins", "video_outpaint_margins": "0 0 0 0",
                    "attachments": {"video_guide": guide["path"]},
                })

            self.session.get_model_def.return_value = fasth3_def
            with self.assertRaisesRegex(ValueError, "Video outpainting requires a supported model"):
                service._prepare_settings(self.session, {
                    "model_type": "fasth3", "task_name": "Outpaint a video",
                    "video_outpaint_mode": "ratio", "video_outpaint_ratio": "16:9",
                    "attachments": {"video_guide": guide["path"]},
                })

            out = Path(directory) / "outpainted.mp4"
            out.touch()
            raw = {
                "type": "WanGP", "model_type": "h3", "video_guide": guide["abs_path"],
                "video_prompt_type": "VU", "video_guide_outpainting": "25 25 25 25", "video_guide_outpainting_ratio": "",
            }
            self.session.get_model_def.return_value = h3_def
            with patch("plugins.studio.service.read_media_settings", return_value=raw):
                saved = service.media_settings(out.name, str(out.stat().st_mtime_ns))
            self.assertEqual(saved["task"], "Outpaint a video")
            self.assertEqual(saved["video_outpaint_mode"], "margins")
            self.assertEqual(saved["video_outpaint_margins"], "25 25 25 25")

    def test_video_edit_modes_strength_and_restore(self):
        v2v_def = {
            "metadata": {"main_output": ["video"], "media_inputs": {"video": {"control": True}}},
            "guide_custom_choices": {"choices": [["In-Context Guide", "VU"], ["V2V Edit", "GV"]]},
        }
        remake_def = {
            "model_type": "viggle_remake_test",
            "metadata": {"main_output": ["video"], "media_inputs": {"video": {"control": True}, "image": {"reference": True}}},
        }
        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            guide = service.upload_attachment("clip.mp4", b"video")
            ref = service.upload_attachment("ref.png", _png_bytes())

            self.session.get_model_def.return_value = v2v_def
            self.session.get_default_settings.return_value = {"denoising_strength": 1.0}
            s_edit, _, _ = service._prepare_settings(self.session, {
                "model_type": "v2v", "task_name": "Edit a video",
                "video_edit_mode": "GV", "denoising_strength": 0.65,
                "attachments": {"video_guide": guide["path"]},
            })
            self.assertEqual(s_edit["video_guide"], guide["abs_path"])
            self.assertEqual(s_edit["video_prompt_type"], "GV")
            self.assertEqual(s_edit["denoising_strength"], 0.65)

            with self.assertRaisesRegex(ValueError, "Unsupported video edit mode"):
                service._prepare_settings(self.session, {
                    "model_type": "v2v", "task_name": "Edit a video",
                    "video_edit_mode": "BAD", "attachments": {"video_guide": guide["path"]},
                })

            self.session.get_model_def.return_value = remake_def
            s_remake, _, _ = service._prepare_settings(self.session, {
                "model_type": "viggle_remake_test",
                "attachments": {"video_guide": guide["path"], "image_refs": [ref["path"]]},
            })
            self.assertEqual(s_remake["video_prompt_type"], "IVU")

            out = Path(directory) / "edited.mp4"
            out.touch()
            self.session.get_model_def.return_value = v2v_def
            raw = {
                "type": "WanGP", "model_type": "v2v", "video_guide": guide["abs_path"],
                "video_prompt_type": "GV", "denoising_strength": 0.65,
            }
            with patch("plugins.studio.service.read_media_settings", return_value=raw):
                saved = service.media_settings(out.name, str(out.stat().st_mtime_ns))
            self.assertEqual(saved["task"], "Edit a video")
            self.assertEqual(saved["video_edit_mode"], "GV")
            self.assertEqual(saved["denoising_strength"], 0.65)

    def test_extract_frame_at_timestamp(self):
        with TemporaryDirectory() as directory:
            service = StudioService(outputs_dir_override=directory)
            try:
                ffmpeg = service._ffmpeg_bin()
            except RuntimeError as error:
                self.skipTest(str(error))
            clip = Path(directory) / "frames.mkv"
            # 10 frames red (0.0s..1.0s), then 10 frames green (1.0s..2.0s) at 10 fps.
            subprocess.run([ffmpeg, "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                            "-s", "32x32", "-r", "10", "-i", "-", "-c:v", "ffv1", str(clip)],
                           input=(bytes([255, 0, 0]) * (10 * 32 * 32) + bytes([0, 255, 0]) * (10 * 32 * 32)),
                           capture_output=True, check=True)
            client = TestClient(create_app(service))
            resp = client.post("/api/gallery/frame", json={
                "path": clip.name, "revision": str(clip.stat().st_mtime_ns), "timestamp": 1.3,
            })
            self.assertEqual(resp.status_code, 200, resp.text)
            with Image.open(service.resolve_safe_file(resp.json()["path"])) as image:
                self.assertEqual(image.convert("RGB").getpixel((0, 0)), (0, 255, 0))

    def test_image_outpaint_native_and_inpaint_padded_fallback(self):
        from io import BytesIO
        from plugins.studio.service import _capabilities_for
        native_def = {
            "metadata": {"main_output": ["image"]},
            "image_outputs": True,
            "inpaint_support": True,
            "video_guide_outpainting": [1, 2],
            "guide_preprocessing": {"selection": ["", "PV", "MV"]},
        }
        inpaint_only_def = {
            "metadata": {"main_output": ["image"]},
            "image_outputs": True,
            "inpaint_support": True,
            "inpaint_video_prompt_type": "VA",
        }
        self.assertTrue(_capabilities_for(native_def, native_def["metadata"])["image_outpaint_native"])
        self.assertTrue(_capabilities_for(inpaint_only_def, inpaint_only_def["metadata"])["image_outpaint"])
        self.assertFalse(_capabilities_for(inpaint_only_def, inpaint_only_def["metadata"])["image_outpaint_native"])

        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            buf = BytesIO()
            Image.new("RGB", (128, 128), (20, 120, 220)).save(buf, format="PNG")
            src = service.upload_attachment("square.png", buf.getvalue())

            self.session.get_model_def.return_value = native_def
            self.session.get_default_settings.return_value = {"image_mode": 1, "video_guide_outpainting": "#"}
            s_nat, _, _ = service._prepare_settings(self.session, {
                "model_type": "flux2_dev", "task_name": "Outpaint image",
                "video_outpaint_mode": "ratio", "video_outpaint_ratio": "16:9", "video_outpaint_margins": "0 0 50 50",
                "attachments": {"image_guide": src["path"]},
            })
            self.assertEqual(s_nat["image_mode"], 1)
            self.assertEqual(s_nat["image_guide"], src["abs_path"])
            self.assertEqual(s_nat["video_guide_outpainting_ratio"], "16:9")

            self.session.get_model_def.return_value = inpaint_only_def
            self.session.get_default_settings.return_value = {"image_mode": 1}
            s_pad, _, _ = service._prepare_settings(self.session, {
                "model_type": "fibo2_dev", "task_name": "Outpaint image",
                "video_outpaint_mode": "margins", "video_outpaint_margins": "25 25 25 25",
                "attachments": {"image_guide": src["path"]},
            })
            self.assertEqual(s_pad["image_mode"], 2)
            self.assertEqual(s_pad["video_prompt_type"], "VA")
            self.assertEqual(s_pad["resolution"], "720x720")
            with Image.open(s_pad["image_mask"]) as mask_img:
                self.assertEqual(mask_img.size, (720, 720))
                self.assertEqual(mask_img.getpixel((0, 0)), 255)
                self.assertEqual(mask_img.getpixel((360, 360)), 0)

            out = Path(directory) / "outpainted.png"
            out.touch()
            service._save_sources(out, {
                "image_guide": src["path"],
                "outpaint": {"mode": "margins", "ratio": "", "margins": "25 25 25 25"},
            })
            raw = {"type": "WanGP", "model_type": "fibo2_dev", "image_mode": 2, "video_prompt_type": "VA"}
            with patch("plugins.studio.service.read_media_settings", return_value=raw):
                saved = service.media_settings(out.name, str(out.stat().st_mtime_ns))
            self.assertEqual(saved["task"], "Outpaint image")
            self.assertEqual(saved["video_outpaint_mode"], "margins")
            self.assertEqual(saved["video_outpaint_margins"], "25 25 25 25")
            self.assertEqual(saved["attachments"]["image_guide"]["path"], src["path"])

    def test_image_to_image_control_and_restore(self):
        img_def = {
            "metadata": {"main_output": ["image"]},
            "image_outputs": True,
            "inpaint_support": True,
            "guide_custom_choices_image": {"choices": [["Control Image", "V"], ["Masked Control", "VG"]]},
        }
        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            guide = service.upload_attachment("src.png", _png_bytes())
            self.session.get_model_def.return_value = img_def
            self.session.get_default_settings.return_value = {"image_mode": 1, "denoising_strength": 1.0}
            s_img, _, _ = service._prepare_settings(self.session, {
                "model_type": "krea", "task_name": "Image to image",
                "image_edit_mode": "VG", "denoising_strength": 0.55,
                "attachments": {"image_guide": guide["path"]},
            })
            self.assertEqual(s_img["image_mode"], 1)
            self.assertEqual(s_img["image_guide"], guide["abs_path"])
            self.assertEqual(s_img["video_prompt_type"], "VG")
            self.assertEqual(s_img["denoising_strength"], 0.55)

            with self.assertRaisesRegex(ValueError, "Unsupported image edit mode"):
                service._prepare_settings(self.session, {
                    "model_type": "krea", "task_name": "Image to image",
                    "image_edit_mode": "BAD", "attachments": {"image_guide": guide["path"]},
                })

            out = Path(directory) / "styled.png"
            out.touch()
            raw = {
                "type": "WanGP", "model_type": "krea", "image_mode": 1,
                "image_guide": guide["abs_path"], "video_prompt_type": "VG", "denoising_strength": 0.55,
            }
            with patch("plugins.studio.service.read_media_settings", return_value=raw):
                saved = service.media_settings(out.name, str(out.stat().st_mtime_ns))
            self.assertEqual(saved["task"], "Image to image")
            self.assertEqual(saved["image_edit_mode"], "VG")
            self.assertEqual(saved["denoising_strength"], 0.55)

    def test_crop_image_endpoint(self):
        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            src = Path(directory) / "quadrants.png"
            canvas = Image.new("RGB", (64, 64), (255, 0, 0))
            canvas.paste(Image.new("RGB", (32, 32), (0, 200, 50)), (32, 32))
            canvas.save(src, format="PNG")
            client = TestClient(create_app(service))
            resp = client.post("/api/gallery/crop", json={
                "path": src.name, "revision": str(src.stat().st_mtime_ns),
                "x": 32, "y": 32, "width": 32, "height": 32,
            })
            self.assertEqual(resp.status_code, 200, resp.text)
            data = resp.json()
            self.assertEqual(data["kind"], "image")
            with Image.open(service.resolve_safe_file(data["path"])) as cropped:
                self.assertEqual(cropped.size, (32, 32))
                self.assertEqual(cropped.getpixel((10, 10)), (0, 200, 50))

    def test_inpaint_rgba_mask_normalized_to_grayscale(self):
        from io import BytesIO
        self.session.get_model_def.return_value = {
            "metadata": {"main_output": ["image"]}, "image_outputs": True, "inpaint_support": True,
        }
        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            gbuf = BytesIO()
            Image.new("RGB", (32, 32), (10, 20, 30)).save(gbuf, format="PNG")
            guide = service.upload_attachment("base.png", gbuf.getvalue())

            for name, bg_rgba in (("opaque.png", (0, 0, 0, 255)), ("alpha.png", (255, 255, 255, 0))):
                with self.subTest(name=name):
                    mbuf = BytesIO()
                    rgba = Image.new("RGBA", (32, 32), bg_rgba)
                    rgba.paste(Image.new("RGBA", (12, 12), (255, 255, 255, 255)), (10, 10))
                    rgba.save(mbuf, format="PNG")
                    mask = service.upload_attachment(name, mbuf.getvalue())
                    settings, _, _ = service._prepare_settings(self.session, {
                        "model_type": "example", "task_name": "Inpaint",
                        "attachments": {"image_guide": guide["path"], "image_mask": mask["path"]},
                    })
                    with Image.open(settings["image_mask"]) as normalized:
                        self.assertEqual(normalized.mode, "L")
                        self.assertEqual(normalized.getpixel((0, 0)), 0)
                        self.assertEqual(normalized.getpixel((15, 15)), 255)

    def test_image_outpaint_resolution_tier_and_budget_cap(self):
        from io import BytesIO
        fibo_def = {
            "metadata": {"main_output": ["image"]},
            "image_outputs": True,
            "inpaint_support": True,
            "inpaint_video_prompt_type": "VA",
            "resolution_budget": "1152x1024",
            "vae_block_size": 16,
        }
        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            buf = BytesIO()
            Image.new("RGB", (720, 1280), (40, 80, 120)).save(buf, format="PNG")
            src = service.upload_attachment("portrait.png", buf.getvalue())
            self.session.get_model_def.return_value = fibo_def
            self.session.get_default_settings.return_value = {"image_mode": 1}

            for tier, expected_res in (("480p", "720x720"), ("720p", "1024x1024"), ("1080p", "1072x1072")):
                with self.subTest(tier=tier):
                    s, _, _ = service._prepare_settings(self.session, {
                        "model_type": "fibo2_edit_turbo", "task_name": "Outpaint image",
                        "resolution_tier": tier,
                        "video_outpaint_mode": "ratio", "video_outpaint_ratio": "1:1", "video_outpaint_margins": "0 0 50 50",
                        "attachments": {"image_guide": src["path"]},
                    })
                    self.assertEqual(s["resolution"], expected_res)
                    w, h = map(int, s["resolution"].split("x"))
                    self.assertLessEqual(w * h, 1152 * 1024)
                    self.assertEqual((w % 16, h % 16), (0, 0))
                    with Image.open(s["image_mask"]) as mask_img, Image.open(s["image_guide"]) as guide_img:
                        self.assertEqual(mask_img.size, (w, h))
                        self.assertEqual(guide_img.size, (w, h))
                        self.assertEqual(mask_img.getpixel((w // 2, h // 2)), 0)
                        self.assertEqual(mask_img.getpixel((0, h // 2)), 255)
                        self.assertEqual(mask_img.getpixel((w - 1, h // 2)), 255)

            s_margin, _, _ = service._prepare_settings(self.session, {
                "model_type": "fibo2_edit_turbo", "task_name": "Outpaint image",
                "resolution_tier": "480p",
                "video_outpaint_mode": "margins", "video_outpaint_margins": "25 25 25 25",
                "attachments": {"image_guide": src["path"]},
            })
            mw, mh = map(int, s_margin["resolution"].split("x"))
            self.assertEqual(mw, 480)
            self.assertLessEqual(mw * mh, 1152 * 1024)
            self.assertEqual((mw % 16, mh % 16), (0, 0))

    @patch("plugins.studio.service.threading.Thread")
    def test_cancel_before_handle_progress_monotonic_and_partial_batch(self, thread):
        handle = Mock()
        def submit_then_cancel(settings, callbacks=None):
            job_id = next(reversed(self.service._jobs))
            self.service.cancel_job(job_id)
            return handle
        self.session.submit_task.side_effect = submit_then_cancel
        result = self.service.generate({"model_type": "example", "seed": 1})
        job_id = result["jobs"][0]["id"]
        handle.cancel.assert_called_once_with()
        self.assertEqual(self.service._jobs[job_id]["status"], "cancelling")
        callbacks = self.session.submit_task.call_args.kwargs["callbacks"]
        callbacks.on_progress(SimpleNamespace(phase="running", status="Working", progress=50))
        self.assertEqual(self.service._jobs[job_id]["status"], "cancelling")
        self.service._jobs[job_id]["status"] = "done"
        callbacks.on_progress(SimpleNamespace(phase="running", status="Working", progress=60))
        self.assertEqual(self.service._jobs[job_id]["status"], "done")
        # Cancelling a finished job must not poke its handle again.
        self.service.cancel_job(job_id)
        handle.cancel.assert_called_once_with()

        self.session.submit_task.side_effect = [Mock(), RuntimeError("queue full")]
        partial = self.service.generate({"model_type": "example", "seed": 2, "batch_size": 2})
        self.assertTrue(partial["partial"])
        self.assertEqual(len(partial["jobs"]), 1)
        self.assertIn("1 of 2 queued", partial["error"])

    def test_upload_and_override_bounds(self):
        with TemporaryDirectory() as directory:
            service = StudioService(session_override=self.session, outputs_dir_override=directory)
            with self.assertRaisesRegex(ValueError, "not a readable image"):
                service.upload_attachment("fake.png", b"not an image")
            import io
            buffer = io.BytesIO()
            Image.new("RGB", (8, 8)).save(buffer, format="PNG")
            uploaded = service.upload_attachment("real.png", buffer.getvalue())
            self.assertEqual(uploaded["kind"], "image")
            trash = Path(directory) / ".studio-trash" / "abc"
            trash.mkdir(parents=True)
            (trash / "gone.png").write_bytes(buffer.getvalue())
            with self.assertRaises(PermissionError):
                service.resolve_safe_file(".studio-trash/abc/gone.png")
        with self.assertRaisesRegex(ValueError, "guidance_scale must be at most"):
            self.service._prepare_settings(self.session, {
                "model_type": "example", "advanced_overrides": {"guidance_scale": 999},
            })
        with self.assertRaisesRegex(ValueError, "must be text"):
            self.service._prepare_settings(self.session, {
                "model_type": "example", "advanced_overrides": {"style": 3},
            })

    def test_plugin_version_matches_plugin_info(self):
        from plugins.studio.plugin import StudioPlugin
        info = json.loads((Path(__file__).parents[1] / "plugin_info.json").read_text(encoding="utf-8"))
        self.assertEqual(StudioPlugin().version, info["version"])

    def test_override_choices_validate_values_not_labels(self):
        # WanGP custom-setting choices are (label, value) pairs; the UI
        # sends the value, so validation must accept values, not labels.
        self.session.get_model_def.return_value = {
            "metadata": {"main_output": ["image"]}, "lock_inference_steps": True, "no_lora": True,
            "custom_settings": [{
                "id": "mask_mode", "type": "string",
                "choices": [("Grouped Rows", "grouped_rows"), ("Enabled (Transparent PNG Cutout)", "Enabled")],
            }],
        }
        self.session.get_default_settings.return_value = {
            "num_inference_steps": 8, "guidance_scale": 1,
            "custom_settings": {"mask_mode": "grouped_rows"},
        }
        settings, _, _ = self.service._prepare_settings(self.session, {
            "model_type": "example", "advanced_overrides": {"mask_mode": "Enabled"},
        })
        self.assertEqual(settings["custom_settings"]["mask_mode"], "Enabled")
        with self.assertRaisesRegex(ValueError, "mask_mode must be one of"):
            self.service._prepare_settings(self.session, {
                "model_type": "example", "advanced_overrides": {"mask_mode": "Enabled (Transparent PNG Cutout)"},
            })

    @patch("plugins.studio.service.threading.Thread")
    def test_video_and_svg_live_previews(self, thread):
        # Video jobs preview too: TinyVAE sends an MP4 clip plus a poster
        # frame; post-processors may send SVG markup instead of an image.
        self.session.get_model_def.return_value = {
            "metadata": {"main_output": ["video"]}, "lock_inference_steps": True, "no_lora": True,
        }
        result = self.service.generate({"model_type": "example", "seed": 7})
        job = result["jobs"][0]["id"]
        preview = self.session.submit_task.call_args.kwargs["callbacks"].on_preview
        preview(SimpleNamespace(image=Image.new("RGB", (16, 9)), video=b"fake-mp4"))
        stored = self.service._previews[job]
        self.assertTrue(stored["image"].startswith("data:image/jpeg;base64,"))
        self.assertTrue(stored["video"].startswith("data:video/mp4;base64,"))
        svg = SimpleNamespace(data_uri=lambda: "data:image/svg+xml;base64,PHN2Zz48L3N2Zz4=")
        preview(SimpleNamespace(image=svg, video=None))
        self.assertEqual(self.service._previews[job]["image"], "data:image/svg+xml;base64,PHN2Zz48L3N2Zz4=")
        self.assertIsNone(self.service._previews[job]["video"])
