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

    def test_add_creative_lora_to_grouped_preset(self):
        self.session.get_model_def.return_value["no_lora"] = False
        self.session.list_loras.return_value = {"loras": ["turbo.safetensors", "art.safetensors"]}
        self.session.get_model_settings.return_value = {
            "settings": [{"id": "preset:Grouped.json", "type": "preset"}],
            "content": {"activated_loras": ["turbo.safetensors"], "loras_multipliers": "0.5,0|", "prompt":"warm light"},
        }
        self.session.submit_task.return_value.result.return_value = SimpleNamespace(success=True)
        page = self.page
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
