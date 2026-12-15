"""Optional browser regressions. Run from the WanGP root with Playwright and Chrome."""
import asyncio
import os
import socket
import threading
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import Mock

from PIL import Image

from plugins.studio.api import create_app
from plugins.studio.service import StudioService
from shared.tinyvae.media import encode_video

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None


@skipUnless(sync_playwright, "Install Playwright to run Studio browser checks")
class StudioBrowserTests(TestCase):
    def setUp(self):
        import uvicorn

        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        for name in ("first.png", "second.png"):
            Image.new("RGB", (80, 80), "red").save(root / name)
        model = dict(model_type="demo", main_output=["video"], availability={"status": "available"},
                     media_inputs={"video": {"control": True, "mask": True}})
        session = Mock()
        session.list_model_metadata.return_value = [model]
        session.get_model_def.return_value = dict(
            metadata=model, guidance_max_phases=2, no_lora=True,
            switch_threshold=dict(type="number", min=0.7, max=1.0, step=0.0001),
            guide_custom_choices={"choices": [["Control", "VG"]]}, video_guide_outpainting=[0])
        session.get_default_settings.return_value = dict(denoising_strength=0.75, switch_threshold=0.7)
        session.get_model_settings.return_value = {"settings": []}
        session.merge_settings_with_defaults.side_effect = lambda settings: dict(settings)
        definitions = {"demo": session.get_model_def.return_value}
        for name in ("rapid_turbo", "cutout", "regular"):
            meta = dict(model_type=name, main_output=["image"], availability={"status": "available"},
                        media_inputs={"image": {"reference": True}})
            session.list_model_metadata.return_value.append(meta)
            definitions[name] = dict(metadata=meta, model_type=name, no_lora=True, matting=name == "cutout",
                                     image_ref_choices={"choices": [["Main", "KI"], ["References", "I"]]},
                                     max_image_refs=2)
        session.get_model_def.side_effect = definitions.get
        self.service = StudioService(session_override=session, outputs_dir_override=str(root))
        self.session = session
        self.clip = encode_video([Image.new("RGB", (96, 64), c) for c in ("red", "blue", "green")], 6, lambda: False)
        self.service.upload_attachment("clip.mp4", self.clip.video)
        self.guide = next((root / "studio_uploads").iterdir()).relative_to(root).as_posix()
        sock = socket.socket()
        self.addCleanup(sock.close)
        sock.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(create_app(self.service), log_level="error", lifespan="off"))
        def serve():
            with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
                runner.run(server.serve(sockets=[sock]))

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(setattr, server, "should_exit", True)
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.05)
        self.assertTrue(server.started)
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        chrome = Path(os.environ.get("ProgramFiles", "")) / "Google/Chrome/Application/chrome.exe"
        browser = pw.chromium.launch(headless=True, executable_path=str(chrome) if chrome.is_file() else None)
        self.addCleanup(browser.close)
        self.page = page = browser.new_page(viewport={"width": 1600, "height": 950})
        self.addCleanup(page.close)
        self.errors = []
        page.on("pageerror", lambda exc: self.errors.append(str(exc)))
        page.set_default_timeout(6000)

        def expose_module(route):
            # Keep test hooks out of the production module.
            response = route.fetch()
            hooks = "\nObject.assign(window, {state, $, restoreSettings, activeProfile, generationPayload, upsertJob, reconcileJobs});"
            route.fulfill(response=response, body=response.text() + hooks)

        page.route("**/assets/js/app.js*", expose_module)
        page.add_init_script("""window.WebSocket = class extends WebSocket {
            constructor(...args) { super(...args); window.testSocket = this; }
        }""")
        with page.expect_response("**/api/jobs"):
            page.goto(f"http://127.0.0.1:{sock.getsockname()[1]}/")
        page.wait_for_function("window.state?.schemas.has('demo') && document.querySelectorAll('.media-card').length === 2")
        self.assertFalse(self.errors)

    def open_image_action(self, action):
        page = self.page
        page.locator(".media-card", has_text="first.png").press("Enter")
        button = page.locator(f'#lightbox [data-image-action="{action}"]')
        button.locator("xpath=ancestor::*[contains(@class,'action-menu')][1]").locator(".menu-trigger").click()
        button.click()
        page.wait_for_function("!$('lightbox').open")

    def submit_image(self):
        with self.page.expect_response("**/api/generate") as response:
            self.page.locator("#generate-btn").click()
        self.assertTrue(response.value.ok, response.value.text())
        self.assertFalse(self.errors)
        return response.value.request.post_data_json, self.session.submit_task.call_args.args[0]

    def test_editor_outpaint_directions(self):
        self.open_image_action("outpaint")
        page = self.page
        page.wait_for_function("$('image-workflow-help').textContent.includes('Experimental')")
        page.locator('#outpaint-directions [data-outpaint-preset="0 0 0 50"]').click()
        page.wait_for_function("$('computed-readout').textContent.includes('80x80')")
        self.assertEqual(page.locator("#outpaint-right").input_value(), "50")
        self.assertEqual(page.locator("#outpaint-left").input_value(), "0")
        self.assertEqual(page.locator("#outpaint-preview-inner").evaluate("e => e.style.left"), "0%")
        payload = page.evaluate("generationPayload()")
        self.assertEqual(payload["task_name"], "Outpaint image")
        self.assertEqual(payload["video_outpaint_mode"], "margins")
        self.assertEqual(payload["video_outpaint_margins"], "0 0 0 50")
        self.assertEqual(payload["attachments"]["image_guide"], "first.png")
        self.assertFalse(self.errors)

    def test_ai_upscale_gallery(self):
        self.open_image_action("ai-upscale")
        page = self.page
        page.select_option("#upscale-scale", "3")
        page.wait_for_function("$('upscale-size').textContent.includes('240x240')")
        payload, queued = self.submit_image()
        self.assertEqual(payload["task_name"], "AI Upscale")
        self.assertEqual(payload["model_type"], "rapid_turbo")
        self.assertEqual(payload["upscale_scale"], 3)
        self.assertEqual(payload["attachments"]["image_guide"], "first.png")
        self.assertEqual(queued["video_prompt_type"], "I")
        self.assertEqual(queued["resolution"], "240x240")
        self.assertEqual(Path(queued["image_refs"][0]).name, "first.png")

    def test_upscale_restore_and_remembered_model(self):
        page = self.page
        page.evaluate("state.lastModelByMode['AI Upscale'] = 'regular'")
        self.open_image_action("ai-upscale")
        page.wait_for_function("state.activeModel === 'regular'")
        page.evaluate("""async () => restoreSettings({
          task:'AI Upscale', media_type:'image', model_type:'regular', seed:123, prompt:'Keep ink.',
          resolution:'208x208', fields:{}, controls:{}, loras:[], upscale_scale:2.6,
          upscale_detail:'faithful', upscale_preserve:['style'], upscale_tiled:true,
          attachments:{image_guide:{name:'first.png', path:'first.png'}}
        }, {})""")
        payload = page.evaluate("generationPayload()")
        self.assertEqual(payload["upscale_scale"], 2.6)
        self.assertTrue(payload["upscale_tiled"])
        self.assertEqual(payload["upscale_preserve"], ["style"])
        self.assertEqual(payload["upscale_detail"], "faithful")
        self.assertEqual(payload["prompt"], "Keep ink.")
        self.assertEqual(payload["seed"], 123)
        self.assertEqual(payload["attachments"]["image_guide"], "first.png")
        self.assertFalse(self.errors)

    def test_ai_edit_ordered_references(self):
        self.open_image_action("AI Edit")
        page = self.page
        page.locator(".media-card", has_text="second.png").drag_to(page.locator('[data-attach-slot="image_refs"]'))
        page.wait_for_function("state.attachments.image_refs.length === 2")
        self.assertTrue(page.locator('[data-attach-slot="image_refs"]').is_disabled())
        page.fill("#prompt-input", "Use the lighting from image 2")
        payload, queued = self.submit_image()
        self.assertEqual(payload["task_name"], "AI Edit")
        self.assertEqual(payload["attachments"]["image_refs"], ["first.png", "second.png"])
        self.assertEqual([Path(p).name for p in queued["image_refs"]], ["first.png", "second.png"])
        self.assertEqual(queued["video_prompt_type"], "KI")

    def test_remove_background(self):
        self.open_image_action("Remove Background")
        payload, queued = self.submit_image()
        self.assertEqual(payload["task_name"], "Remove Background")
        self.assertEqual(payload["model_type"], "cutout")
        self.assertEqual(payload["attachments"]["image_refs"], ["first.png"])
        self.assertEqual(queued["custom_settings"]["rgba"], "Enabled")

    def test_add_creative_lora_to_grouped_preset(self):
        self.session.get_model_def.return_value["no_lora"] = False
        self.session.list_loras.return_value = {"loras": ["turbo.safetensors", "art.safetensors"]}
        self.session.get_model_settings.return_value = {
            "settings": [{"id": "preset:Grouped.json", "type": "preset"}],
            "content": {"activated_loras": ["turbo.safetensors"], "loras_multipliers": "0.5,0|", "prompt":"warm light"},
        }
        self.session.submit_task.return_value.result.return_value = SimpleNamespace(success=True)
        page = self.page
        if page.locator(".workspace.inspector-collapsed").count():
            page.locator("#inspector-toggle").click()
        page.locator("#profile-open").click()
        page.locator(".profile-pick").filter(has_text="Grouped").click()
        page.locator("#apply-profile").click()
        page.locator("#prompt-input").fill("A hill at sunset")
        page.locator("#active-loras input[type=number]").first.fill("0.6")
        page.locator("#preset-version").click()
        page.locator("#profile-form button[type=submit]").click()
        page.reload()
        page.wait_for_function("window.activeProfile?.()?.name === 'Grouped v2' && !state.loadingProfiles")
        self.assertEqual(page.locator("#prompt-input").input_value(), "A hill at sunset")
        # Adding a LoRA that is part of the preset overrides it in place:
        # no duplicate row, strength kept, origin still labelled Preset.
        page.select_option("#lora-select", "turbo.safetensors")
        page.locator("#lora-add-btn").click()
        self.assertEqual(page.locator("#active-loras .lora-row").count(), 1)
        self.assertIn("Preset", page.locator("#active-loras .lora-row").first.inner_text())
        self.assertEqual(page.locator("#active-loras .lora-row").first.get_attribute("data-origin"), "preset")
        self.assertEqual(page.locator("#active-loras input[type=number]").first.input_value(), "0.6")
        page.select_option("#lora-select", "art.safetensors")
        page.locator("#lora-add-btn").click()
        self.assertEqual(page.locator("#active-loras .lora-row").count(), 2)
        self.assertIn("Custom", page.locator("#active-loras .lora-row").nth(1).inner_text())
        self.assertEqual(page.locator("#active-loras .lora-row").nth(1).get_attribute("data-origin"), "added")
        page.locator("#active-loras input[type=range]").nth(1).fill("0.4")
        with page.expect_response("**/api/generate") as response:
            page.locator("#generate-btn").click()
        self.assertTrue(response.value.ok, response.value.text())
        queued = self.session.submit_task.call_args.args[0]
        self.assertEqual(queued["activated_loras"], ["turbo.safetensors", "art.safetensors"])
        self.assertEqual(queued["loras_multipliers"], "0.3,0.0|0.4")
        self.assertEqual(queued["prompt"], "A hill at sunset warm light")
        page.locator("#preset-prompts button").click()
        page.locator("#active-loras .lora-row").first.locator(".section-head button").click()
        with page.expect_response("**/api/generate") as second:
            page.locator("#generate-btn").click()
        self.assertTrue(second.value.ok, second.value.text())
        changed = self.session.submit_task.call_args.args[0]
        self.assertEqual(changed["activated_loras"], ["art.safetensors"])
        self.assertEqual(changed["prompt"], "A hill at sunset")
        page.locator("#preset-reset").click()
        self.assertEqual(page.locator("#preset-prompts textarea").input_value(), "warm light")
        self.assertEqual(page.locator("#active-loras input[type=number]").first.input_value(), "0.6")
        page.locator("#preset-prompts textarea").fill("golden light")
        page.locator("#preset-update").click()
        page.locator("#profile-form button[type=submit]").click()
        self.assertTrue(page.locator("#preset-actions").is_hidden())
        self.assertEqual(page.locator("#preset-prompts textarea").input_value(), "golden light")
        self.assertFalse(self.errors)

    def test_video_history_queue_and_reconnect(self):
        page = self.page
        for i in range(12):
            job = dict(id=str(i), model_type="demo", status="running", progress=20, created_at=i)
            self.service._jobs[str(i)] = job
            self.service.publish({"type": "job", "job": job})
        page.wait_for_function("document.querySelectorAll('#job-list button').length === 12")
        cb = self.service._job_callbacks("0", "video")
        cb.on_preview(SimpleNamespace(video=self.clip.video))
        page.wait_for_function("!$('live-preview-video').paused && $('live-preview-video').currentTime > 0")
        self.assertFalse(page.locator("#zoom-tools").is_visible())
        page.locator(".media-card").nth(1).click()
        self.assertFalse(page.locator("#follow").is_checked())
        self.assertTrue(page.locator("#live-mini").is_visible())
        self.assertFalse(page.locator("#live-mini img").is_visible())
        page.locator("#live-mini").click()
        page.keyboard.press("ArrowLeft")
        self.assertFalse(page.locator("#follow").is_checked())
        page.locator("#compare-menu-trigger").click()
        page.locator("#compare").click()
        page.locator(".media-card").nth(1).click()
        self.assertEqual(page.locator("#preview img").count(), 2)
        page.locator("#live-mini").click()
        cb.on_preview(SimpleNamespace(image=self.clip.image))
        page.wait_for_function("$('live-preview-video').paused && !$('live-preview-video').hasAttribute('src')")
        self.assertTrue(page.locator("#live-preview").is_visible())
        page.locator(".media-card").first.click()
        self.assertFalse(page.locator("#follow").is_checked())
        merged = page.evaluate("""() => {
          const before = new Map(state.jobs.map(j => [j.id,j]));
          upsertJob({id:'1',status:'cancelling',progress:60});
          upsertJob({id:'2',status:'done',progress:100});
          upsertJob({id:'3',status:'running',progress:75});
          upsertJob({id:'new',status:'queued'});
          return reconcileJobs(['1','2','3'].map(id => ({id,status:'running',progress:20})),
            before, new Map([['3',{image:'fresh'}]]));
        }""")
        jobs = {j["id"]: j for j in merged}
        self.assertEqual(set(jobs), {"1", "2", "3", "new"})
        self.assertEqual(jobs["1"]["status"], "cancelling")
        self.assertEqual(jobs["2"]["status"], "done")
        self.assertEqual(jobs["3"]["progress"], 75)
        self.assertEqual(jobs["3"]["preview"]["image"], "fresh")
        # A restarted server has no active jobs. The old preview must also go away.
        self.service._jobs.clear()
        self.service._previews.clear()
        page.evaluate("window.testSocket.close()")
        page.wait_for_function("state.jobs.length === 0 && $('live-mini').classList.contains('hidden')")
        self.assertFalse(self.errors)

    def test_restore_preset_and_mask_submission(self):
        page = self.page
        page.evaluate("""path => restoreSettings({
          model_type:'demo', media_type:'video', task:'Edit a video', video_edit_mode:'VG',
          resolution:'1024x576', denoising_strength:.85, fields:{denoising_strength:.85, switch_threshold:.909375},
          attachments:{video_guide:{name:'clip.mp4',path}, video_mask:{name:'gone.png',missing:true}}, loras:[]
        }, {})""", self.guide)
        self.assertTrue(page.locator("#generate-btn").is_disabled())
        self.assertIn("Missing video mask", page.locator("#attention").inner_text())
        self.assertEqual(page.locator("#t3-denoising_strength").count(), 0)
        with page.expect_file_chooser() as picker:
            page.locator('[data-attach-slot="video_mask"]').click()
        picker.value.set_files({"name": "mask.mp4", "mimeType": "video/mp4", "buffer": self.clip.video})
        page.wait_for_function("!!state.attachments.video_mask.path && !$('generate-btn').disabled")
        page.locator("#profile-save").click()
        page.locator("#profile-name").fill("Exact threshold")
        page.locator("#profile-form button[type=submit]").click()
        page.reload()
        page.wait_for_function("window.activeProfile?.()?.name === 'Exact threshold' && !state.loadingProfiles")
        page.locator("#video-edit-strength").fill("0.3")
        self.assertEqual(page.evaluate("generationPayload().advanced_overrides"), {"switch_threshold": 0.909375})
        self.session.submit_task.return_value.result.return_value = SimpleNamespace(success=True)
        with page.expect_response("**/api/generate") as response:
            page.locator("#generate-btn").click()
        self.assertTrue(response.value.ok, response.value.text())
        queued = self.session.submit_task.call_args.args[0]
        self.assertEqual(queued["switch_threshold"], 0.909375)
        self.assertEqual(queued["denoising_strength"], 0.30)
        self.assertTrue(queued["video_mask"].endswith("mask.mp4"))
        page.select_option("#task", label="Outpaint a video")
        page.select_option("#res-tier-select", "720p")
        page.select_option("#outpaint-ratio", "1:1")
        page.wait_for_function("$('computed-readout').textContent.includes('1024x1024')")
        page.evaluate("""path => {
            state.attachments.video_guide = {name:'clip.mp4', path};
        }""", self.guide)
        page.locator("#outpaint-mode-margins").click()
        page.locator('[data-outpaint-preset="25 25 25 25"]').click()
        page.wait_for_function("$('computed-readout').textContent.includes('1088x720')")
        self.assertFalse(self.errors)

    def test_video_parity_framing_chips_compare_and_menus(self):
        import io, json, wave
        page = self.page
        root = Path(self.service.outputs_dir())
        for name in ("clip_a.mp4", "clip_b.mp4"):
            (root / name).write_bytes(self.clip.video)
            (root / name).with_suffix(".json").write_text(json.dumps({
                "type": "WanGP", "model_type": "demo", "prompt": f"Prompt {name}", "seed": 42, "resolution": "96x64", "video_length": 18,
            }), encoding="utf-8")
        page.reload()
        page.wait_for_function("window.state?.schemas.has('demo') && document.querySelectorAll('.media-card').length === 4")
        self.assertIn("96x64", page.locator(".media-card", has_text="clip_a.mp4").locator(".media-title").get_attribute("title"))

        # Stale attachment must be cleared when sending a video to a task, and framing/duration match source.
        page.evaluate("state.attachments.image_start = {name:'first.png', path:'first.png'}")
        page.locator(".media-card", has_text="clip_a.mp4").press("Enter")
        page.locator("#lb-video-edit-menu .menu-trigger").click()
        page.locator('#lb-video-edit-menu [data-video-action="edit"]').click()
        page.wait_for_function("!$('lightbox').open && $('task').value === 'Edit a video' && !!state.attachments.video_guide?.path")
        self.assertIsNone(page.evaluate("state.attachments.image_start"))
        self.assertEqual(page.locator("#image-framing").input_value(), "source")
        self.assertEqual(page.locator("#duration-select").input_value(), "auto")
        page.wait_for_function("$('computed-readout').textContent.includes('96x64')")
        self.assertEqual(page.locator(".attach-chip.visual video").count(), 1)

        # Custom duration input is wired and clamped by model bounds.
        page.select_option("#duration-select", "custom")
        self.assertFalse(page.locator("#duration-custom-label").is_hidden())
        page.locator("#duration-custom").fill("2.5")
        self.assertEqual(page.evaluate("generationPayload().duration_s"), 2.5)
        self.assertEqual(page.evaluate("generationPayload().duration_mode"), "manual")

        # Audio attachment chip includes an inline audio audition player.
        wav_buf = io.BytesIO()
        with wave.open(wav_buf, "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000); w.writeframes(b"\x00\x00" * 4000)
        with page.expect_file_chooser() as picker:
            page.locator('[data-attach-slot="audio_guide"]').click()
        picker.value.set_files({"name": "voice.wav", "mimeType": "audio/wav", "buffer": wav_buf.getvalue()})
        page.wait_for_function("!!state.attachments.audio_guide?.path")
        self.assertEqual(page.locator(".attach-chip.visual.visual-audio audio[controls]").count(), 1)

        # Synced video compare reuses #compare-banner, pairs 2 video frames, and drives shared controls.
        page.locator(".media-card", has_text="first.png").click()
        page.locator(".media-card", has_text="clip_b.mp4").click()
        page.locator("#compare-menu-trigger").click()
        page.locator("#compare").click()
        page.locator(".media-card", has_text="clip_a.mp4").click()
        page.wait_for_function("document.querySelectorAll('#preview .image-frame > video').length === 2")
        page.wait_for_function(
            "Array.from(document.querySelectorAll('#preview .image-frame > video')).every(v => v.readyState >= 1)"
        )
        self.assertFalse(page.locator("#compare-banner").is_hidden())
        self.assertFalse(page.locator("#compare-mode-btn").is_hidden())
        self.assertFalse(page.locator("#video-compare-bar").is_hidden())

        # Direct seek on either video syncs the other live (via seeking) and both ways.
        page.evaluate("""() => {
          const [v1, v2] = document.querySelectorAll('#preview .image-frame > video');
          v1.currentTime = 0.4;
          v1.dispatchEvent(new Event('seeking'));
        }""")
        page.wait_for_function(
            "Math.abs(document.querySelectorAll('#preview .image-frame > video')[1].currentTime - 0.4) < 0.08"
        )
        page.evaluate("""() => {
          const [v1, v2] = document.querySelectorAll('#preview .image-frame > video');
          v2.currentTime = 0.2;
          v2.dispatchEvent(new Event('seeking'));
        }""")
        page.wait_for_function(
            "Math.abs(document.querySelectorAll('#preview .image-frame > video')[0].currentTime - 0.2) < 0.08"
        )

        # Shared transport bar scrubber, speed, and play/pause drive both videos.
        page.evaluate("""() => {
          const seek = $('video-compare-seek');
          seek.value = '0.35';
          seek.dispatchEvent(new Event('input', { bubbles: true }));
        }""")
        page.wait_for_function("""() => {
          const [v1, v2] = document.querySelectorAll('#preview .image-frame > video');
          return Math.abs(v1.currentTime - 0.35) < 0.08 && Math.abs(v2.currentTime - 0.35) < 0.08;
        }""")
        page.locator("#video-compare-rate").click()
        page.wait_for_function("""() => {
          const [v1, v2] = document.querySelectorAll('#preview .image-frame > video');
          return v1.playbackRate === 1.5 && v2.playbackRate === 1.5 && $('video-compare-rate').textContent.includes('1.5');
        }""")
        page.locator("#video-compare-play").click()
        page.wait_for_function("""() => {
          const [v1, v2] = document.querySelectorAll('#preview .image-frame > video');
          return !v1.paused && !v2.paused;
        }""")
        page.locator("#video-compare-play").click()
        page.wait_for_function("""() => {
          const [v1, v2] = document.querySelectorAll('#preview .image-frame > video');
          return v1.paused && v2.paused;
        }""")

        page.locator("#compare-mode-btn").click()
        self.assertTrue(page.evaluate("$('preview').classList.contains('wiping')"))
        self.assertFalse(page.locator("#video-compare-bar").is_hidden())
        self.assertTrue(page.evaluate(
            "Array.from(document.querySelectorAll('#preview .image-frame > video')).every(v => v.controls === false)"
        ))
        page.locator("#compare-exit-btn").click()
        self.assertTrue(page.locator("#compare-banner").is_hidden())
        self.assertTrue(page.locator("#video-compare-bar").is_hidden())

        # Menu parity: video Variations + Grab frame -> AI Edit + image Use as end frame.
        page.locator("#video-tools-menu .menu-trigger").click()
        page.locator('#video-tools-menu [data-video-action="variation"]').click()
        page.wait_for_function("$('seed-input').value === '-1' && $('prompt-input').value === 'Prompt clip_a.mp4'")

        page.locator(".media-card", has_text="first.png").click()
        page.locator("#image-edit-menu .menu-trigger").click()
        self.assertEqual(page.locator('#image-edit-menu [data-image-action="end-frame"]').count(), 1)
        self.assertEqual(page.locator('#image-edit-menu [data-image-action="ref-video"]').count(), 1)
        self.assertFalse(self.errors)

    def test_lineage_history_multiselect_context_menu_and_lightbox_unification(self):
        import json
        page = self.page
        root = Path(self.service.outputs_dir())

        # Crop currently selected image -> creates .studio-sources lineage & auto-compares when Following.
        orig_name = page.evaluate("document.querySelector('.media-card.selected .media-title')?.textContent.trim()")
        self.assertIn(orig_name, ("first.png", "second.png"))
        page.locator("#image-tools-menu .menu-trigger").click()
        page.locator('#image-tools-menu [data-image-action="crop"]').click()
        page.wait_for_function("$('crop-dialog').open")
        page.locator("#crop-save-btn").click()
        page.wait_for_function("!$('crop-dialog').open && $('preview').classList.contains('wiping')")
        self.assertEqual(page.locator("#download-result").inner_text().strip(), "Download")
        # Preview action bar stays tidy (at most 8 visible top-level controls), with Compare/Lineage grouped under Compare ▾.
        visible_controls = page.evaluate("""() => {
          return Array.from(document.querySelectorAll('.image-actions > button:not(.hidden), .image-actions > .action-menu:not(.hidden)')).length;
        }""")
        self.assertLessEqual(visible_controls, 8)
        page.locator("#compare-menu-trigger").click()
        self.assertFalse(page.locator(".image-actions .compare-source-btn").is_disabled())
        self.assertFalse(page.locator(".image-actions .show-source-btn").is_disabled())

        # Show source selects the original image, where lineage controls are honestly disabled with explanation.
        page.locator(".image-actions .show-source-btn").click()
        page.wait_for_function(f"document.querySelector('.media-card.selected')?.textContent.includes('{orig_name}')")
        page.locator("#compare-menu-trigger").click()
        self.assertTrue(page.locator(".image-actions .compare-source-btn").is_disabled())
        self.assertIn("No original source", page.locator(".image-actions .compare-source-btn").get_attribute("title"))
        page.locator("#image-tools-menu .menu-trigger").click()
        self.assertFalse(page.locator("#image-tools-menu .remix-btn").is_hidden())

        # Card context menu (right-click & ⋮) opens unclipped inside viewport with full height.
        cropped_card = page.locator(".media-card", has_text="-crop-")
        cropped_card.click(button="right")
        menu_box = page.locator("#card-context-menu").bounding_box()
        self.assertIsNotNone(menu_box)
        self.assertGreaterEqual(menu_box["height"], 120)
        self.assertGreaterEqual(menu_box["width"], 150)
        self.assertLessEqual(menu_box["y"] + menu_box["height"], 950)
        page.locator("#card-context-menu button", has_text="Compare with original").click()
        page.wait_for_function("$('preview').classList.contains('wiping')")
        page.locator("#compare-exit-btn").click()

        # Lightbox unification: Prev/Next, Favorite, Compare, and richer details from cached payload.
        page.locator(".media-card", has_text="-crop-").press("Enter")
        page.wait_for_function("$('lightbox').open")
        details = page.locator("#lightbox-details").inner_text()
        self.assertIn("Crop & Resize", details)
        self.assertIn(orig_name, details)
        self.assertIn("File size:", details)
        self.assertIn("Date:", details)
        page.locator("#lb-star-btn").click()
        self.assertEqual(page.locator("#lb-star-btn").inner_text().strip(), "★")
        page.locator("#lb-next-btn").click()
        page.wait_for_function("!$('lightbox-title').textContent.includes('-crop-')")
        page.keyboard.press("ArrowLeft")
        page.wait_for_function("$('lightbox-title').textContent.includes('-crop-')")
        page.locator('#lightbox [data-close-dialog="lightbox"]').click()

        # Postprocess lineage Recreate this reopens Upscale dialog preselected, and catalog errors toast clearly.
        cropped_name = page.evaluate("state.gallery.find(i => i.name.includes('-crop-')).name")
        self.service._save_sources(root / cropped_name, {
            "task": "Post-process",
            "postprocess": {
                "process_id": "lanczos_demo",
                "label": "Lanczos Demo",
                "kind": "image",
                "source": orig_name,
                "parameters": {"multiplier": 4},
            },
        })
        page.route("**/api/postprocess/catalog", lambda r: r.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps({
                "image": [{
                    "id": "lanczos_demo",
                    "label": "Lanczos Demo",
                    "type": "spatial_upsampling",
                    "download_needed": False,
                    "parameters": [{"name": "multiplier", "type": "integer", "enum": [2, 4], "default": 2}],
                }],
                "video": [],
                "error": None,
            }),
        ))
        page.reload()
        page.wait_for_function("document.querySelectorAll('.media-card').length === 3")
        if not page.evaluate("document.querySelector('.media-card.selected')?.textContent.includes('-crop-')"):
            page.locator(".media-card", has_text="-crop-").click()
        page.locator(".image-actions .restore-image").click()
        page.wait_for_function("$('upscale-dialog').open")
        self.assertEqual(page.locator("#upscale-process").input_value(), "lanczos_demo")
        self.assertEqual(page.locator('#upscale-params [data-param-name="multiplier"]').input_value(), "4")
        page.locator('#upscale-dialog .icon-btn[data-close-dialog="upscale-dialog"]').click()

        # History pagination (Load more) + honest counts + multi-select Edit with refs + single-Undo bulk Delete.
        sample_png = (root / "first.png").read_bytes()
        for idx in range(62):
            (root / f"bulk_{idx:03d}.png").write_bytes(sample_png)
        page.reload()
        page.wait_for_function("$('gallery-count').textContent.includes('Showing 60 of 65')")
        self.assertFalse(page.locator("#gallery-load-more").is_hidden())
        page.locator("#gallery-load-more").click()
        page.wait_for_function("document.querySelectorAll('.media-card').length === 65")

        page.locator("#gallery-select-toggle").click()
        page.locator(".media-card").nth(0).click()
        page.locator(".media-card").nth(1).click()
        page.wait_for_function("$('bulk-count').textContent.includes('2 selected')")
        page.locator("#bulk-edit-refs").click()
        page.wait_for_function("$('task').value === 'Edit with references' && state.attachments.image_refs.length === 2")
        page.locator("#bulk-delete").click()
        page.wait_for_function("document.querySelectorAll('.media-card').length === 63")
        page.locator("#toast-stack button", has_text="Undo").click()
        page.wait_for_function("document.querySelectorAll('.media-card').length === 65")
        self.assertFalse(self.errors)
