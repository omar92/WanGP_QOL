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
from unittest.mock import Mock, patch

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
        song = dict(model_type="music_demo", main_output=["audio"], name="Music with voice", availability={"status":"available"})
        session.list_model_metadata.return_value.append(song)
        definitions["music_demo"] = dict(metadata=song, no_lora=True, alt_prompt={"label":"Music Caption"},
                                         duration_slider=dict(min=5, max=240, default=20, increment=1),
                                         audio_prompt_type_sources={"selection":["","A","B","AB"]}, audio_scale_name="Source strength",
                                         model_modes=dict(choices=[("Compose",0),("Instrumental",3)], default=0))
        if self._testMethodName == "test_video_soundtrack":
            processors = patch("plugins.studio.service._soundtrack_models", return_value=[
                dict(model_type="studio_" + name.lower(), name=name, media_type="audio",
                     availability={"status":"missing"}, capabilities=dict(soundtrack=True,
                     source_video=True, negative=name=="MMAudio", fixed_steps=True))
                for name in ("MMAudio", "PrismAudio")])
            processors.start()
            self.addCleanup(processors.stop)
        if self._testMethodName == "test_music":
            song["media_inputs"] = {"custom_file": {"required": True, "audio_prompt_type": "1"}}
            definitions["music_demo"]["custom_guide"] = dict(file_types=[".abc"], audio_prompt_type="1")
            definitions["music_demo"]["audio_prompt_type_sources"]["selection"].append("1")
            definitions["music_demo"]["custom_settings"] = [
                dict(id="save_score", type="dropdown", label="Save score", default=0, choices=[("Off", 0), ("ABC", 1)])]
        if self._testMethodName in ("test_audio_switch", "test_lip_reading_long_chunking_speech_and_dub", "test_lip_reading_phase5_timeline_and_editing", "test_lip_reading_refresh_id_collision_stale_words_and_dub_limits", "test_lip_reading_reorder_selection_and_keyboard_focus", "test_lip_reading_transactional_timestamp_and_blur_first_click", "test_lip_reading_phase7a_multi_speaker_and_dubbing"):
            for key, seconds, strength in (("stable_demo", 60, .9), ("voice_demo", 0, .5)):
                meta = dict(song, model_type=key, name="Speech" if key == "voice_demo" else "Effects")
                session.list_model_metadata.return_value.append(meta)
                definitions[key] = dict(metadata=meta, no_lora=True,
                    duration_slider=dict(min=0, max=120, increment=.5, default=seconds),
                    audio_prompt_type_sources=dict(selection=["", "AE", "AI", "AC"]),
                    audio_scale_name="Edit Noise Level")
            definitions["stable_demo"]["custom_settings"] = [
                dict(id="inpaint_start_seconds", type="float", default=0.0),
                dict(id="inpaint_end_seconds", type="float", default=10.0)]
            definitions["voice_demo"]["metadata"]["base_model_type"] = "minimax_h3_tts_ref2va_pruned"
            definitions["voice_demo"].update(inference_steps=False, spectrum_cache=True, first_block_cache=True,
                skip_steps_multiplier_choices=[("Balanced", .08), ("High", .1)], alt_prompt=dict(label="Voice instruction"),
                model_modes=dict(label="Language", choices=[("Auto","auto"),("English","en")], default="auto"))
            session.get_default_settings.side_effect = lambda key: dict(
                audio_scale=.9 if key == "stable_demo" else .5, negative_prompt="noise",
                num_inference_steps=8, guidance_scale=1)
        if self._testMethodName == "test_upstream_vidu_s3_wearact_and_fsrcnn":
            vidu_meta = dict(model_type="vidu_edit", name="Vidu S3 Edit", main_output=["video"],
                             availability={"status": "available"},
                             media_inputs={"video": {"control": True}, "image": {"reference": True}})
            wearact_meta = dict(model_type="wearact_demo", name="WearAct", main_output=["video"],
                                availability={"status": "available"},
                                media_inputs={"video": {"control": True}, "image": {"reference": True}})
            session.list_model_metadata.return_value.extend([vidu_meta, wearact_meta])
            definitions["vidu_edit"] = dict(
                metadata=vidu_meta, architecture="vidu_s3_editing_mini",
                lock_inference_steps=True, no_lora=True,
                guide_custom_choices={"choices": [("Edit Control", "UV"), ("Edit with Refs", "UVI")], "default": "UV"},
            )
            definitions["wearact_demo"] = dict(
                metadata=wearact_meta, architecture="wearact",
                lock_inference_steps=True, no_lora=True, one_image_ref_needed=True,
                guide_custom_choices={"choices": [("Virtual Try-On", "UV")], "default": "UV", "visible": False},
                image_ref_choices={"choices": [("Garment Ratio", "KI"), ("Selected", "I")], "default": "I"},
            )
        if self._testMethodName.startswith("test_pipeline"):
            model["media_inputs"]["image"] = {"start": True}
            definitions["regular"]["guide_custom_choices_image"] = {"choices": [["Denoise", "VG"]]}
        session.get_model_def.side_effect = definitions.get
        self.service = StudioService(session_override=session, outputs_dir_override=str(root))
        self.session = session
        self.clip = encode_video([Image.new("RGB", (96, 64), c) for c in ("red", "blue", "green")], 6, lambda: False)
        self.service.upload_attachment("clip.mp4", self.clip.video)
        self.guide = next((root / "studio_uploads").iterdir()).relative_to(root).as_posix()
        sock = socket.socket()
        self.addCleanup(sock.close)
        sock.bind(("127.0.0.1", 0))
        app = create_app(self.service)
        if self._testMethodName == "test_lip_reading_phase7a_multi_speaker_and_dubbing":
            no_voice = dict(song, model_type="no_voice_demo", name="No Voice Clone", capabilities={"audio_drive": False})
            session.list_model_metadata.return_value.append(no_voice)
            definitions["no_voice_demo"] = dict(metadata=no_voice, no_lora=True)
        if self._testMethodName in ("test_video_processor_tools", "test_lip_reading", "test_lip_reading_audio_download_confirm_and_alternatives", "test_lip_reading_long_chunking_speech_and_dub", "test_lip_reading_phase5_timeline_and_editing", "test_lip_reading_refresh_id_collision_stale_words_and_dub_limits", "test_lip_reading_reorder_selection_and_keyboard_focus", "test_lip_reading_transactional_timestamp_and_blur_first_click", "test_lip_reading_phase7a_multi_speaker_and_dubbing"):
            from fastapi import FastAPI
            mounted = FastAPI()
            mounted.mount("/studio-dev", app)
            mounted.mount("/", app)
            app = mounted
        server = uvicorn.Server(uvicorn.Config(app, log_level="error", lifespan="off"))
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
            hooks = "\nObject.assign(window, {state, $, inputsChanged, recordPromptHistory, mutateRefs, recoverMentions, composePrompt, moveReferenceCard, addReference, currentPatch:()=>patch, restoreSettings, activeProfile, generationPayload, upsertJob, reconcileJobs, renderAttachmentChips, selectModel});"
            route.fulfill(response=response, body=response.text() + hooks)

        page.route("**/assets/js/app.js*", expose_module)
        page.add_init_script("""window.WebSocket = class extends WebSocket {
            constructor(...args) { super(...args); window.testSocket = this; }
        }""")
        with page.expect_response("**/api/jobs"):
            page.goto(f"http://127.0.0.1:{sock.getsockname()[1]}/")
        page.wait_for_function("window.state?.schemas.has('demo') && document.querySelectorAll('.media-card').length === 2")
        self.assertFalse(self.errors)

    def history_action(self, title):
        action = self.page.locator("#card-context-menu button", has_text=title)
        action.locator("xpath=ancestor::div[contains(@class,'menu-sub-wrap')]/button").click()
        action.click()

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

    def test_pipeline_composer_baseline(self):
        from postprocessing import catalog
        page = self.page
        self.service._watch_job = Mock()
        for mode, name, slot in [
            ("image", "Text to image", None), ("image", "Image to image", "image_guide"),
            ("video", "Text to video", None), ("video", "Animate an image", "image_start")
        ]:
            page.locator(f'.mode-tab[data-mode="{mode}"]').click()
            page.select_option("#task", value=name)
            if slot:
                page.locator(".media-card", has_text="first.png").drag_to(page.locator(f'[data-attach-slot="{slot}"]'))
            page.fill("#prompt-input", "Clouds over mountains")
            page.fill("#seed-input", "223")
            payload, queued = self.submit_image()
            self.assertEqual(payload["task_name"], name)
            self.assertEqual(queued["seed"], 223)
            self.assertEqual(queued["prompt"], payload["prompt"])
            self.assertTrue(queued["resolution"])
            if slot:
                self.assertEqual(Path(queued[slot]).name, "first.png")
        (self.service.outputs_dir() / "source.mp4").write_bytes(self.clip.video)
        proc = dict(id="large", label="Enlarge", type="spatial_upsampling", download_needed=False,
                    parameters=[dict(name="multiplier", type="number", enum=[2, 4], default=2)])
        self.service.list_postprocesses = lambda: dict(video=[proc], image=[proc])
        self.enterContext(patch.object(catalog, "find_processes", return_value=[proc]))
        self.enterContext(patch.object(catalog, "build_process_value", return_value="large2"))
        page.reload()
        for kind, source in (("image", "first.png"), ("video", "source.mp4")):
            page.locator(".media-card", has_text=source).click()
            page.click(f"#{kind}-enhance-menu .menu-trigger")
            page.click("#image-enhance-menu [data-image-action='upscale']" if kind == "image"
                       else "#video-enhance-menu button:has-text('Upscale resolution')")
            with page.expect_response("**/api/postprocess") as result:
                page.click("#upscale-run-btn")
            self.assertTrue(result.value.ok, result.value.text())
            self.assertEqual(result.value.request.post_data_json["process_id"], "large")
            self.assertEqual(self.session.submit_media_postprocessing.call_args.kwargs["spatial_upsampling"], "large2")
        self.assertFalse(self.errors)

    def test_pipeline_editor(self):
        from postprocessing import catalog
        page = self.page
        proc = dict(id="large", label="Enlarge", type="spatial_upsampling", download_needed=False,
                    parameters=[dict(name="multiplier", type="number", enum=[2, 4], default=2)])
        self.service.list_postprocesses = lambda: dict(video=[proc], image=[proc])
        self.enterContext(patch.object(catalog, "find_processes", return_value=[proc]))
        self.enterContext(patch.object(catalog, "build_process_value", return_value="large2"))
        root = self.service.outputs_dir()
        def fake(prefix):
            path = root / (prefix + ".png")
            Image.new("RGB",(80,80),"green").save(path)
            return SimpleNamespace(result=lambda:SimpleNamespace(success=True, generated_files=[str(path)]))
        self.session.submit_task.side_effect=lambda settings,callbacks:fake(settings["output_filename"])
        self.session.submit_media_postprocessing.side_effect=lambda path,**kw:fake(Path(path).stem+"_post")
        editor = page.locator("#pipeline-editor")
        def click(name):
            if name == "Close":
                editor.get_by_role("button",name="More actions",exact=True).click()
                editor.locator(".pipe-popover").get_by_role("menuitem",name="Close editor").click()
            else:
                editor.get_by_role("button",name=name,exact=True).click()
        def screen(name):
            if os.getenv("STUDIO_PIPELINE_SCREEN"):
                page.screenshot(path=str(Path(os.environ["STUDIO_PIPELINE_SCREEN"])/(name+".png")))
        page.click("#pipelines")
        page.locator(".pipe-starter").nth(3).click()
        page.locator(".pipe-card strong",has_text="Text to Image").click()
        page.locator(".pipe-inspect summary",has_text="Advanced settings").wait_for()
        screen("editor")
        page.locator(".pipe-inspect .pipe-prop",has_text="Local Seed").locator("input").fill("18")
        page.keyboard.press("Tab")
        page.locator(".pipe-card strong",has_text="Scene description").click()
        page.locator(".pipe-inspect").get_by_label("Node name").fill("Describe scene")
        page.keyboard.press("Tab")
        click("Save draft")
        page.get_by_text("Saved draft",exact=True).wait_for()
        click("Publish")
        editor.get_by_role("dialog", name="Publish summary").get_by_role("button", name="Publish to Studio", exact=True).click()
        page.get_by_text("Published in image",exact=True).wait_for()
        click("Close")
        page.click('.mode-tab[data-mode="image"]')
        page.select_option("#task",label="Generate a larger image")
        form=page.locator("#pipeline-form")
        form.get_by_label("Describe scene *").fill("Autumn forest")
        with page.expect_response("**/api/pipelines") as response:
            form.get_by_role("button",name="Generate").click()
        self.assertTrue(response.value.ok,response.value.text())
        page.wait_for_function("state.jobs.some(j=>j.pipeline_id && j.status==='done')")
        self.assertEqual(self.session.submit_task.call_args.args[0]["prompt"],"Autumn forest")
        self.assertEqual(self.session.submit_task.call_args.args[0]["seed"],18)
        self.assertEqual(self.session.submit_media_postprocessing.call_args.kwargs["spatial_upsampling"],"large2")
        screen("form")
        page.locator(".media-card",has_text="Pipeline_").first.wait_for()
        page.locator("#preview .restore-image:visible, .image-actions .restore-image:visible").first.click()
        form.get_by_role("button",name="Open as draft").wait_for()
        self.assertEqual(form.get_by_label("Describe scene *").input_value(),"Autumn forest")
        form.get_by_role("button",name="Generate").click()
        page.wait_for_function("state.jobs.filter(j=>j.pipeline_id && j.status==='done').length===2")
        self.assertEqual(self.session.submit_task.call_count,1)
        self.assertEqual(self.session.submit_media_postprocessing.call_count,1)
        page.click("#pipelines")
        click("Edit")
        page.locator(".pipe-card strong",has_text="Describe scene").wait_for()
        editor.locator(".pipe-state",has_text="Reused").first.wait_for()
        page.locator(".pipe-card strong",has_text="Standard Upscale").click()
        editor.locator('[data-param-name="multiplier"]').select_option("4")
        editor.get_by_text("Settings changed since this run",exact=False).wait_for()
        self.assertEqual(editor.locator(".pipe-state:not(:empty)").count(),0)
        click("Undo")
        editor.locator(".pipe-state",has_text="Reused").first.wait_for()
        page.locator(".pipe-card strong",has_text="Text to Image").click()
        prop = page.locator(".pipe-inspect .pipe-prop",has_text="Describe scene").filter(
            has=page.locator('[data-port="prompt"]'))
        prop.locator(".pipe-prop-menu").click()
        editor.locator(".pipe-popover").get_by_role("menuitem",name="Disconnect").click()
        local_prop = page.locator(".pipe-inspect .pipe-prop",has_text="Local Prompt")
        local_prop.locator(".pipe-prop-menu").click()
        editor.locator(".pipe-popover").get_by_role("menuitem",name="Expose to Studio").click()
        click("Undo")
        click("Undo")
        click("Run draft")
        editor.get_by_label("Describe scene *").wait_for()
        click("Close")
        page.goto(page.url+"?embedded=1")
        page.set_viewport_size(dict(width=420,height=850))
        page.click("#theme-toggle")
        page.click("#pipelines")
        page.locator(".pipe-starter").nth(2).click()
        page.locator(".pipe-card strong",has_text="Image to Video").click()
        editor.locator(".pipe-inspect summary",has_text="Advanced settings").wait_for()
        screen("narrow")
        self.assertTrue(editor.evaluate("e=>e.scrollWidth<=e.clientWidth+1"))
        self.assertFalse(self.errors)

    def test_pipeline_ai_edit_editor_and_run(self):
        page = self.page
        self.service.list_postprocesses = lambda: dict(video=[], image=[])
        root = self.service.outputs_dir()
        def fake(prefix):
            path = root / (prefix + ".png")
            Image.new("RGB", (80, 80), "blue").save(path)
            return SimpleNamespace(result=lambda: SimpleNamespace(success=True, generated_files=[str(path)]))
        self.session.submit_task.side_effect = lambda settings, callbacks: fake(settings["output_filename"])

        editor = page.locator("#pipeline-editor")
        def click(name):
            if name == "Close":
                editor.get_by_role("button", name="More actions", exact=True).click()
                editor.locator(".pipe-popover").get_by_role("menuitem", name="Close editor").click()
            else:
                editor.get_by_role("button", name=name, exact=True).click()

        page.click("#pipelines")
        page.locator(".pipe-starter").nth(0).click()
        # Add Image Input x2, AI Edit, Image Output
        lib = editor.locator(".pipe-library")
        lib.get_by_role("button", name="Image Input", exact=True).click()
        editor.locator(".pipe-inspect").get_by_label("Node name").fill("Original")
        page.keyboard.press("Tab")
        lib.get_by_role("button", name="Image Input", exact=True).click()
        editor.locator(".pipe-inspect").get_by_label("Node name").fill("Style ref")
        page.keyboard.press("Tab")
        lib.get_by_role("button", name="Image Output", exact=True).click()
        lib.get_by_role("button", name="AI Edit", exact=True).click()

        # Verify no Size port, Canvas selector present, and reference limit enforced (limit=2 -> 1 extra ref).
        insp = editor.locator(".pipe-inspect")
        insp.get_by_label("Canvas").wait_for()
        self.assertEqual(insp.locator('[data-port="size"]').count(), 0)
        self.assertEqual(editor.locator(".pipe-card", has_text="AI Edit").locator('[data-port="size"]').count(), 0)
        insp.get_by_role("button", name="Add reference").click()
        insp.locator('[data-port="ref0"]').wait_for()
        self.assertTrue(insp.get_by_role("button", name="Add reference").is_disabled())

        # Wire Original -> Source image, Style ref -> Reference 1, set prompt and Canvas = model.
        insp.locator('[data-port="image_guide"]').select_option(label="Original")
        insp.locator('[data-port="ref0"]').select_option(label="Style ref")
        insp.get_by_label("Canvas").select_option("model")
        insp.locator(".pipe-prop", has_text="Local Prompt").locator("textarea").fill("Edit @Image1 like @Image2")
        page.keyboard.press("Tab")
        insp.get_by_role("button", name="Check output size").click()
        page.wait_for_function("document.querySelector('#pipeline-editor .pipe-inspect')?.textContent.includes('Size depends on the upstream image')")

        # Wire AI Edit -> Image Output.
        editor.locator(".pipe-card strong", has_text="Image Output").click()
        insp.locator('[data-port="media"]').select_option(label="AI Edit")

        click("Save draft")
        page.get_by_text("Saved draft", exact=True).wait_for()
        click("Publish")
        editor.get_by_role("dialog", name="Publish summary").get_by_role("button", name="Publish to Studio", exact=True).click()
        page.get_by_text("Published in image", exact=True).wait_for()
        click("Close")

        page.click('.mode-tab[data-mode="image"]')
        page.select_option("#task", label="Untitled pipeline")
        form = page.locator("#pipeline-form")
        orig_box = form.locator(".pipe-image", has_text="Original *")
        ref_box = form.locator(".pipe-image", has_text="Style ref *")
        orig_box.locator("select").select_option("first.png")
        ref_box.locator("select").select_option("second.png")
        with page.expect_response("**/api/pipelines") as response:
            form.get_by_role("button", name="Generate").click()
        self.assertTrue(response.value.ok, response.value.text())
        page.wait_for_function("state.jobs.some(j => j.pipeline_id && j.status === 'done')")

        self.assertEqual(self.session.submit_task.call_count, 1)
        queued = self.session.submit_task.call_args.args[0]
        self.assertEqual(queued["video_prompt_type"], "KI")
        self.assertEqual([Path(p).name for p in queued["image_refs"]], ["first.png", "second.png"])
        self.assertEqual(queued["prompt"], "Edit image 1 like image 2")
        self.assertFalse(self.errors)

    def test_pipeline_phase_a_identity_and_library(self):
        page = self.page
        proc = dict(id="large", label="Enlarge", type="spatial_upsampling", download_needed=False,
                    parameters=[dict(name="multiplier", type="number", enum=[2, 4], default=2)])
        self.service.list_postprocesses = lambda: dict(video=[proc], image=[proc])
        root = self.service.outputs_dir()
        def fake(prefix):
            path = root / (prefix + ".png")
            Image.new("RGB", (80, 80), "green").save(path)
            return SimpleNamespace(result=lambda: SimpleNamespace(success=True, generated_files=[str(path)]))
        self.session.submit_task.side_effect = lambda settings, callbacks: fake(settings["output_filename"])
        self.session.submit_media_postprocessing.side_effect = lambda path, **kw: fake(Path(path).stem + "_post")
        editor = page.locator("#pipeline-editor")
        def click(name):
            if name == "Close":
                editor.get_by_role("button", name="More actions", exact=True).click()
                editor.locator(".pipe-popover").get_by_role("menuitem", name="Close editor").click()
            else:
                editor.get_by_role("button", name=name, exact=True).click()

        # 5th starter (index 4): Edit and enlarge an image.
        page.click("#pipelines")
        editor.locator(".pipe-starter").first.wait_for()
        self.assertEqual(editor.locator(".pipe-starter").count(), 9)
        editor.locator(".pipe-starter").nth(4).click()
        editor.locator(".pipe-card strong", has_text="AI Edit").wait_for()
        self.assertEqual(page.locator("#pipe-status-pill").inner_text(), "New draft")

        # Inline rename in the top bar.
        page.locator("#pipe-name").fill("Portrait Polish")
        page.keyboard.press("Tab")
        click("Publish")
        editor.get_by_role("dialog", name="Publish summary").get_by_role("button", name="Publish to Studio", exact=True).click()
        page.get_by_text("Published in image", exact=True).wait_for()
        self.assertEqual(page.locator("#pipe-status-pill").inner_text(), "Published")

        # Make an unpublished change -> status pill turns Unpublished changes.
        editor.locator(".pipe-card strong", has_text="Edit instruction").click()
        editor.locator(".pipe-inspect").get_by_label("Default").fill("Very crisp portrait")
        page.keyboard.press("Tab")
        self.assertEqual(page.locator("#pipe-status-pill").inner_text(), "Unpublished changes")
        click("Save draft")
        page.get_by_text("Saved draft", exact=True).wait_for()
        editor.get_by_role("button", name="Library", exact=True).click()

        # Library shows kind badge, status, Unpublished changes badge, and step chain.
        lib_row = editor.locator(".pipe-lib-row", has_text="Portrait Polish")
        lib_row.locator(".pipe-badge-kind", has_text="Image").wait_for()
        lib_row.locator(".pipe-status-pill.is-dirty", has_text="Unpublished changes").wait_for()
        lib_row.locator(".pipe-chain", has_text="AI Edit → Upscale").wait_for()
        click("Back to Studio")

        # Runner shows Edit pipeline button that opens the exact same pipeline.
        page.click('.mode-tab[data-mode="image"]')
        page.select_option("#task", label="Portrait Polish")
        form = page.locator("#pipeline-form")
        form.locator(".pipe-chain", has_text="AI Edit → Upscale").wait_for()
        form.get_by_role("button", name="Edit pipeline").click()
        page.wait_for_function("$('pipeline-editor').open && $('pipe-name').value === 'Portrait Polish'")
        click("Publish")
        editor.get_by_role("dialog", name="Publish summary").get_by_role("button", name="Publish to Studio", exact=True).click()
        page.get_by_text("Published in image", exact=True).wait_for()
        self.assertEqual(page.locator("#pipe-status-pill").inner_text(), "Published")
        click("Close")

        # Open View pipeline from Queue -> opens as (copy) with Edit original button; Edit original updates in place.
        rec = self.service.pipelines.library()[0]
        page.route("**/api/pipelines/jcopy1", lambda route: route.fulfill(json=dict(
            id=rec["id"],
            name="Portrait Polish",
            description="",
            nodes=rec["published"]["nodes"],
        )))
        self.service.publish({"type": "job", "job": dict(
            id="jcopy1", pipeline_id=rec["id"], task_name="Portrait Polish",
            status="done", status_text="Done", progress=100, attempt=1, created_at=1,
        )})
        page.locator(".job-card", has_text="Portrait Polish").get_by_role("button", name="View pipeline").click()
        page.wait_for_function("$('pipeline-editor').open && $('pipe-name').value === 'Portrait Polish (copy)'")
        self.assertEqual(page.locator("#pipe-status-pill").inner_text(), "Run snapshot (copy)")
        editor.get_by_role("button", name="Edit original").click()
        page.wait_for_function("$('pipe-name').value === 'Portrait Polish' && $('pipe-status-pill').textContent === 'Published'")
        click("Publish")
        editor.get_by_role("dialog", name="Publish summary").get_by_role("button", name="Publish to Studio", exact=True).click()
        page.get_by_text("Published in image", exact=True).wait_for()
        self.assertEqual(len(self.service.pipelines.library()), 1)
        self.assertFalse(self.errors)

    def test_pipeline_phase_b_canvas_ergonomics(self):
        page = self.page
        proc = dict(id="large", label="Enlarge", type="spatial_upsampling", download_needed=False,
                    parameters=[dict(name="multiplier", type="number", enum=[2, 4], default=2)])
        self.service.list_postprocesses = lambda: dict(video=[proc], image=[proc])
        editor = page.locator("#pipeline-editor")
        def click(name):
            if name == "Close":
                editor.get_by_role("button", name="More actions", exact=True).click()
                editor.locator(".pipe-popover").get_by_role("menuitem", name="Close editor").click()
            else:
                editor.get_by_role("button", name=name, exact=True).click()

        page.click("#pipelines")
        editor.locator(".pipe-starter").first.wait_for()
        editor.locator(".pipe-starter").nth(4).click()
        editor.locator(".pipe-card strong", has_text="AI Edit").wait_for()

        # Typed ports, wires, and category headers.
        self.assertGreater(editor.locator('.pipe-in[data-type="image"]').count(), 0)
        self.assertGreater(editor.locator('.pipe-in[data-type="text"]').count(), 0)
        self.assertGreater(editor.locator('.pipe-wire[data-type="image"]').count(), 0)
        self.assertEqual(editor.locator('.pipe-card[data-cat="output"]').count(), 1)
        self.assertEqual(editor.locator('.pipe-card[data-cat="input"]').count(), 2)

        # Direct disconnect via wire click context menu marks upstream node as Unused.
        before_wires = editor.locator(".pipe-wire").count()
        editor.locator('.pipe-wire-hit').first.dispatch_event("click")
        editor.locator(".pipe-popover").get_by_role("menuitem", name="Disconnect wire").click()
        page.wait_for_function(f"document.querySelectorAll('#pipeline-editor .pipe-wire').length === {before_wires - 1}")
        self.assertGreaterEqual(editor.locator(".pipe-card.pipe-unused").count(), 1)
        editor.locator(".pipe-unused .pipe-meta", has_text="Unused").first.wait_for()

        # Undo restores the wire and clears Unused.
        click("Undo")
        self.assertEqual(editor.locator(".pipe-wire").count(), before_wires)
        self.assertEqual(editor.locator(".pipe-card.pipe-unused").count(), 0)

        # Progressive Escape: cancels wiring -> deselects node -> closes editor.
        editor.locator('.pipe-card[data-cat="input"]', has_text="Source image").locator(".pipe-out").click()
        page.wait_for_function("document.querySelectorAll('#pipeline-editor .pipe-in.can-connect').length >= 1")
        page.keyboard.press("Escape")
        self.assertTrue(editor.evaluate("e => e.open"))
        self.assertEqual(editor.locator(".pipe-in.can-connect").count(), 0)
        editor.locator(".pipe-card strong", has_text="AI Edit").click()
        editor.locator(".pipe-card.chosen").wait_for()
        page.keyboard.press("Escape")
        self.assertTrue(editor.evaluate("e => e.open"))
        self.assertEqual(editor.locator(".pipe-card.chosen").count(), 0)

        # Ctrl+D duplicates selected node, Delete removes it.
        before_cards = editor.locator(".pipe-card").count()
        editor.locator(".pipe-card strong", has_text="Edit instruction").click()
        editor.locator(".pipe-card.chosen").focus()
        page.keyboard.press("Control+d")
        page.wait_for_function(f"document.querySelectorAll('#pipeline-editor .pipe-card').length === {before_cards + 1}")
        page.locator(".pipe-card.chosen").focus()
        page.keyboard.press("Delete")
        page.wait_for_function(f"document.querySelectorAll('#pipeline-editor .pipe-card').length === {before_cards}")

        # Tidy layout arranges nodes cleanly into topological columns without error.
        click("Auto-tidy layout")
        self.assertFalse(self.errors)

        # Close via Escape (after discarding? undo made it dirty, so accept confirm or undo first).
        page.on("dialog", lambda d: d.accept())
        page.keyboard.press("Escape")
        page.wait_for_function("!$('pipeline-editor').open")
        self.assertFalse(self.errors)

    def test_pipeline_phase_c_library_validation_and_inspector(self):
        page = self.page
        self.service.list_postprocesses = lambda: dict(video=[], image=[])
        editor = page.locator("#pipeline-editor")

        page.click("#pipelines")
        editor.locator(".pipe-starter").first.wait_for()
        editor.locator(".pipe-starter").nth(0).click()
        editor.locator(".pipe-lib-group").first.wait_for()

        # 1. Grouped library (4 groups) + search hides empty groups.
        self.assertEqual(editor.locator(".pipe-lib-group").count(), 4)
        editor.locator(".pipe-library input[type='search']").fill("AI Edit")
        self.assertEqual(editor.locator(".pipe-lib-group:visible").count(), 1)
        editor.locator(".pipe-library input[type='search']").fill("")
        self.assertEqual(editor.locator(".pipe-lib-group:visible").count(), 4)

        # 2. Live validation: blank canvas shows missing output issue; adding AI Edit + Image Output shows source/prompt issues.
        issues = page.locator("#pipe-issues")
        issues.locator("summary", has_text="1 issue").click()
        issues.get_by_role("button", name="Connect one Image Output or Video Output.").wait_for()
        editor.locator(".pipe-library").get_by_role("button", name="Image Output", exact=True).click()
        editor.locator(".pipe-library").get_by_role("button", name="AI Edit", exact=True).click()
        editor.locator(".pipe-card strong", has_text="Image Output").click()
        editor.locator(".pipe-inspect [data-port='media']").select_option(label="AI Edit")

        # Click an issue in #pipe-issues to jump to the AI Edit node.
        issues.locator("summary").click()
        issues.locator(".pipe-issue-link", has_text="describe the change").click()
        editor.locator(".pipe-inspect summary", has_text="Model").first.wait_for()
        editor.locator(".pipe-inspect summary", has_text="Model options").wait_for()
        editor.locator(".pipe-inspect summary", has_text="Inputs & Wiring").wait_for()

        # 3. @Image1 / @Image2 chips on AI Edit append to Local Prompt.
        editor.locator(".pipe-inspect").get_by_role("button", name="Add reference").click()
        editor.locator(".pipe-mention-chip", has_text="@Image1").click()
        editor.locator(".pipe-mention-chip", has_text="@Image2").click()
        prompt_val = editor.locator(".pipe-prop", has_text="Local Prompt").locator("textarea").input_value()
        self.assertEqual(prompt_val, "@Image1 @Image2")

        # 4. Seed randomize toggle button flips -1 -> fixed integer -> -1.
        seed_input = editor.locator(".pipe-seed-row input")
        self.assertEqual(seed_input.input_value(), "-1")
        editor.locator(".pipe-seed-btn").click()
        self.assertGreaterEqual(int(seed_input.input_value()), 0)
        editor.locator(".pipe-seed-btn").click()
        self.assertEqual(seed_input.input_value(), "-1")

        # Fix remaining issues (remove extra ref, add & connect Image Input) -> Ready to publish.
        editor.locator(".pipe-inspect").get_by_role("button", name="Remove last reference").click()
        editor.locator(".pipe-library").get_by_role("button", name="Image Input", exact=True).click()
        editor.locator(".pipe-card strong", has_text="AI Edit").click()
        editor.locator(".pipe-inspect [data-port='image_guide']").select_option(label="Image Input")
        issues.get_by_text("Ready to publish", exact=True).wait_for()

        # 5. Narrow 420x850 embedded + light theme zero horizontal overflow.
        page.on("dialog", lambda d: d.accept())
        page.goto(page.url + "?embedded=1")
        page.set_viewport_size(dict(width=420, height=850))
        page.click("#theme-toggle")
        page.click("#pipelines")
        editor.locator(".pipe-starter").first.wait_for()
        editor.locator(".pipe-starter").nth(4).click()
        editor.locator(".pipe-card strong", has_text="AI Edit").click()
        editor.locator(".pipe-inspect summary", has_text="Model").first.wait_for()
        self.assertTrue(editor.evaluate("e => e.scrollWidth <= e.clientWidth + 1"))
        self.assertFalse(self.errors)

    def test_pipeline_phase2d_nested_pipeline_node(self):
        from postprocessing import catalog
        page = self.page
        proc = dict(id="large", label="Enlarge", type="spatial_upsampling", download_needed=False,
                    parameters=[dict(name="multiplier", type="number", enum=[2, 4], default=2)])
        self.service.list_postprocesses = lambda: dict(video=[proc], image=[proc])
        self.enterContext(patch.object(catalog, "find_processes", return_value=[proc]))
        self.enterContext(patch.object(catalog, "build_process_value", return_value="large2"))
        # Publish a reusable child pipeline B first.
        child = dict(id="sub_finisher", name="Quick Upscaler", nodes=[
            dict(id="m", type="input.image", label="Photo"),
            dict(id="up", type="upscale", local=dict(process_id="large", parameters=dict(multiplier=2)), links=dict(media="m")),
            dict(id="out", type="out.image", links=dict(media="up")),
        ])
        self.service.pipelines.command(dict(action="publish", graph=child))

        root = self.service.outputs_dir()
        def fake(prefix):
            path = root / (prefix + ".png")
            Image.new("RGB", (80, 80), "purple").save(path)
            return SimpleNamespace(result=lambda: SimpleNamespace(success=True, generated_files=[str(path)]))
        self.session.submit_task.side_effect = lambda settings, callbacks: fake(settings["output_filename"])
        self.session.submit_media_postprocessing.side_effect = lambda path, **kw: fake(Path(path).stem + "_post")

        editor = page.locator("#pipeline-editor")
        page.click("#pipelines")
        editor.locator(".pipe-starter").first.wait_for()
        editor.locator(".pipe-starter").nth(0).click()
        editor.locator(".pipe-lib-subs").wait_for()
        lib = editor.locator(".pipe-library")
        lib.locator(".pipe-lib-subs").get_by_role("button", name="Quick Upscaler", exact=True).click()
        # Sub-pipeline node exposes dynamic input port "Photo" from child!
        editor.locator('.pipe-card[data-cat="pipeline"]').locator('[data-port="in_m"]', has_text="Photo").wait_for()
        editor.locator(".pipe-inspect").get_by_role("button", name="Open sub-pipeline").wait_for()

        # Wire Text to Image -> Quick Upscaler -> Image Output, publish and run.
        lib.get_by_role("button", name="Text to Image", exact=True).click()
        editor.locator(".pipe-inspect .pipe-prop", has_text="Local Prompt").locator("textarea").fill("Nested test")
        page.keyboard.press("Tab")
        lib.get_by_role("button", name="Image Output", exact=True).click()
        editor.locator(".pipe-inspect [data-port='media']").select_option(label="Quick Upscaler")
        editor.locator('.pipe-card[data-cat="pipeline"] strong').click()
        editor.locator(".pipe-inspect [data-port='in_m']").select_option(label="Text to Image")

        page.locator("#pipe-name").fill("Parent Nested")
        page.keyboard.press("Tab")
        editor.get_by_role("button", name="Publish", exact=True).click()
        editor.get_by_role("dialog", name="Publish summary").get_by_role("button", name="Publish to Studio", exact=True).click()
        page.get_by_text("Published in image", exact=True).wait_for()
        editor.get_by_role("button", name="More actions", exact=True).click()
        editor.locator(".pipe-popover").get_by_role("menuitem", name="Close editor").click()

        page.click('.mode-tab[data-mode="image"]')
        page.select_option("#task", label="Parent Nested")
        with page.expect_response("**/api/pipelines") as resp:
            page.locator("#pipeline-form").get_by_role("button", name="Generate").click()
        self.assertTrue(resp.value.ok, resp.value.text())
        page.wait_for_function("state.jobs.some(j => j.pipeline_id && j.status === 'done')")
        self.assertEqual(self.session.submit_task.call_count, 1)
        self.assertEqual(self.session.submit_media_postprocessing.call_count, 1)
        self.assertFalse(self.errors)

    def test_pipeline_preview_and_group_controls(self):
        page = self.page
        self.service.list_postprocesses = lambda: dict(video=[], image=[])
        editor = page.locator("#pipeline-editor")
        page.click("#pipelines")
        editor.locator(".pipe-starter").first.click()
        lib = editor.locator(".pipe-library")
        panel = editor.locator(".pipe-inspect")
        lib.get_by_role("button", name="Text Input", exact=True).click()
        panel.get_by_label("Section", exact=True).fill("Creative controls")
        page.keyboard.press("Tab")
        panel.get_by_label("Show when enabled").wait_for()
        lib.get_by_role("button", name="Text to Image", exact=True).click()
        panel.get_by_label("Group", exact=True).fill("Artwork")
        page.keyboard.press("Tab")
        editor.locator(".pipe-group-title", has_text="Artwork").wait_for()
        self.assertTrue(panel.get_by_role("button", name="Force", exact=True).is_disabled())
        panel.locator(".pipe-prop", has_text="Local Prompt").locator("textarea").fill("Forest")
        page.keyboard.press("Tab")
        root = self.service.outputs_dir()
        def submit(settings, callbacks):
            out = root / (settings["output_filename"] + ".png")
            Image.new("RGB", (64, 64)).save(out)
            return SimpleNamespace(result=lambda: SimpleNamespace(success=True, generated_files=[str(out)]))
        self.session.submit_task.side_effect = submit
        panel.get_by_role("button", name="Run up to here").click()
        with page.expect_response("**/api/pipelines") as response:
            editor.locator(".pipe-run-view").get_by_role("button", name="Run preview").click()
        self.assertTrue(response.value.request.post_data_json["until"])
        editor.locator(".pipe-state", has_text="Completed").wait_for()
        self.assertEqual(self.session.submit_task.call_args.args[0]["prompt"], "Forest")
        self.assertFalse(list(root.glob("Pipeline_*")))
        self.assertFalse(self.errors)

    def test_pipeline_phase2c_inputs_and_import_export(self):
        page = self.page
        self.service.list_postprocesses = lambda: dict(video=[], image=[])
        editor = page.locator("#pipeline-editor")
        page.click("#pipelines")
        editor.locator(".pipe-starter").first.wait_for()
        # Import JSON control present in Library header.
        editor.locator("label", has_text="Import JSON").wait_for()
        editor.locator(".pipe-starter").nth(0).click()
        editor.locator(".pipe-lib-group").first.wait_for()
        lib = editor.locator(".pipe-library")
        for label in ("Choice Input", "Number Input", "Toggle Input", "Fixed Choice", "Fixed Number", "Fixed Toggle"):
            lib.get_by_role("button", name=label, exact=True).wait_for()

        # Choice Input edits choices & updates dropdown.
        lib.get_by_role("button", name="Choice Input", exact=True).click()
        editor.locator('.pipe-inspect label.pipe-field:has(span:text-is("Choices (one per line)")) textarea').fill("Alpha\nBeta")
        page.keyboard.press("Tab")
        editor.locator('.pipe-inspect label.pipe-field:has(span:text-is("Default")) select').select_option("Beta")

        # Number Input shows synced range + number controls.
        lib.get_by_role("button", name="Number Input", exact=True).click()
        editor.locator(".pipe-inspect .pipe-number-row input[type='range']").wait_for()
        editor.locator(".pipe-inspect .pipe-number-row input[type='number']").wait_for()

        # Toggle Input renders checkbox.
        lib.get_by_role("button", name="Toggle Input", exact=True).click()
        editor.locator('.pipe-inspect label.pipe-field:has(span:text-is("Default")) input[type="checkbox"]').wait_for()

        # Export JSON action exists in editor overflow menu.
        editor.get_by_role("button", name="More actions", exact=True).click()
        editor.locator(".pipe-popover").get_by_role("menuitem", name="Export JSON").wait_for()
        page.keyboard.press("Escape")

        # Bypassable node shows Enabled toggle port.
        lib.get_by_role("button", name="Standard Upscale", exact=True).click()
        editor.locator(".pipe-card", has_text="Standard Upscale").locator('[data-port="enabled"]').wait_for()
        self.assertFalse(self.errors)

    def test_pipeline_phase4_responsive_viewport_and_autosave(self):
        page = self.page
        proc = dict(id="large", label="Enlarge", type="spatial_upsampling", download_needed=False,
                    parameters=[dict(name="multiplier", type="number", enum=[2, 4], default=2)])
        self.service.list_postprocesses = lambda: dict(video=[proc], image=[proc])
        editor = page.locator("#pipeline-editor")

        # 1. Desktop 1360x780: opening "Animate a generated image" fits full graph inside stage bounds.
        page.set_viewport_size(dict(width=1360, height=780))
        page.click("#pipelines")
        editor.locator(".pipe-starter").nth(1).click()
        editor.locator(".pipe-card strong", has_text="Video Output").wait_for()
        page.wait_for_timeout(150)
        bounds = editor.evaluate("""() => {
            const stage = document.querySelector('#pipeline-editor .pipe-stage').getBoundingClientRect();
            const cards = [...document.querySelectorAll('#pipeline-editor .pipe-card')].map(c => c.getBoundingClientRect());
            return {
                stage: { left: stage.left, right: stage.right, top: stage.top, bottom: stage.bottom },
                minLeft: Math.min(...cards.map(c => c.left)),
                maxRight: Math.max(...cards.map(c => c.right)),
                minTop: Math.min(...cards.map(c => c.top)),
                maxBottom: Math.max(...cards.map(c => c.bottom)),
            };
        }""")
        self.assertGreaterEqual(bounds["minLeft"], bounds["stage"]["left"] - 2)
        self.assertLessEqual(bounds["maxRight"], bounds["stage"]["right"] + 2)
        self.assertGreaterEqual(bounds["minTop"], bounds["stage"]["top"] - 2)
        self.assertLessEqual(bounds["maxBottom"], bounds["stage"]["bottom"] + 2)

        # Save draft and verify silent autosave does not clobber focused textbox.
        editor.get_by_role("button", name="Save draft", exact=True).click()
        page.get_by_text("Saved draft", exact=True).wait_for()
        editor.locator(".pipe-card strong", has_text="Scene description").click()
        name_input = editor.locator(".pipe-inspect").get_by_label("Node name")
        name_input.fill("Opening shot")
        name_input.dispatch_event("change")
        name_input.focus()
        # Wait past 1800ms debounce for silent autosave to complete while focused.
        page.wait_for_function("document.getElementById('pipe-save-state')?.textContent === 'Saved'")
        self.assertTrue(name_input.evaluate("el => document.activeElement === el"))

        # Verify publish conflict banner appears when server draft moved ahead.
        rec = self.service.pipelines.library()[0]
        self.service.pipelines.command({
            "action": "save",
            "graph": dict(rec["draft"], name="Remote edit"),
            "expected_draft_rev": rec["draft_rev"],
            "expected_exists": True,
        })
        editor.get_by_role("button", name="Publish", exact=True).click()
        editor.get_by_role("dialog", name="Publish summary").get_by_role("button", name="Publish to Studio", exact=True).click()
        editor.locator(".pipe-conflict-banner").wait_for()
        self.assertEqual(self.service.pipelines.library()[0]["draft"]["name"], "Remote edit")

        # 2. Narrow 420x820 light theme: opening "Animate a generated image" starts with both drawers closed.
        page.on("dialog", lambda d: d.accept())
        page.goto(page.url)
        page.set_viewport_size(dict(width=420, height=820))
        page.click("#theme-toggle")
        page.click("#pipelines")
        editor.locator(".pipe-starter").nth(1).click()
        editor.locator(".pipe-card strong", has_text="Video Output").wait_for()
        page.wait_for_timeout(150)

        self.assertFalse(editor.locator(".pipe-library").is_visible())
        self.assertFalse(editor.locator(".pipe-inspect").is_visible())
        editor.get_by_role("button", name="Open Nodes library").wait_for()
        editor.get_by_role("button", name="Open Inspector").wait_for()
        self.assertTrue(editor.evaluate("e => e.scrollWidth <= e.clientWidth + 1"))

        # Open Nodes drawer -> visible, Inspector stays closed.
        editor.get_by_role("button", name="Open Nodes library").click()
        self.assertTrue(editor.locator(".pipe-library").is_visible())
        self.assertFalse(editor.locator(".pipe-inspect").is_visible())

        # Open Inspector drawer -> closes Nodes drawer (one at a time).
        editor.locator(".pipe-library").get_by_role("button", name="Collapse library").click()
        self.assertFalse(editor.locator(".pipe-library").is_visible())
        editor.locator(".pipe-card strong", has_text="Image to Video").click()
        self.assertTrue(editor.locator(".pipe-inspect").is_visible())
        self.assertFalse(editor.locator(".pipe-library").is_visible())
        editor.locator(".pipe-inspect").get_by_role("button", name="Collapse Inspector").click()
        self.assertFalse(editor.locator(".pipe-inspect").is_visible())

        # Studio Form view is usable with zero horizontal overflow at 420x820.
        editor.get_by_role("tab", name="Studio Form").click()
        editor.locator(".pipe-form-view").wait_for()
        self.assertTrue(editor.evaluate("e => e.scrollWidth <= e.clientWidth + 1"))
        self.assertFalse(self.errors)

    def test_pipeline_phase4_remaining_review_regressions(self):
        page = self.page
        proc = dict(id="large", label="Enlarge", type="spatial_upsampling", download_needed=False,
                    parameters=[dict(name="multiplier", type="number", enum=[2, 4], default=2)])
        self.service.list_postprocesses = lambda: dict(video=[proc], image=[proc])
        editor = page.locator("#pipeline-editor")

        page.set_viewport_size(dict(width=1360, height=780))
        page.click("#pipelines")
        editor.locator(".pipe-starter").nth(3).click()  # Generate a larger image
        editor.locator(".pipe-card strong", has_text="Standard Upscale").wait_for()

        # 1. Collapsed groups: external wires connect to proxy ports and restore when expanded.
        editor.locator(".pipe-card strong", has_text="Text to Image").click()
        editor.locator(".pipe-inspect").get_by_label("Group", exact=True).fill("Core")
        page.keyboard.press("Tab")
        frame = editor.locator(".pipe-group-frame[data-group='Core']")
        frame.wait_for()
        expanded_wires = editor.locator(".pipe-wire").count()
        frame.get_by_role("button", name="Collapse group").click()
        frame.locator(".pipe-group-proxy.is-in").first.wait_for()
        frame.locator(".pipe-group-proxy.is-out").first.wait_for()
        self.assertEqual(editor.locator(".pipe-wire").count(), expanded_wires)
        frame.get_by_role("button", name="Expand group").click()
        self.assertEqual(frame.locator(".pipe-group-proxy").count(), 0)
        self.assertEqual(editor.locator(".pipe-wire").count(), expanded_wires)

        # 2. Inspector properties: connected local fallback is editable & restored on disconnect.
        editor.locator(".pipe-card strong", has_text="Text to Image").click()
        prompt_prop = editor.locator(".pipe-inspect .pipe-prop").filter(has=page.locator('[data-port="prompt"]'))
        prompt_prop.locator(".pipe-fallback summary").click()
        fb_area = prompt_prop.locator(".pipe-fallback textarea")
        fb_area.fill("Fallback sunset")
        fb_area.dispatch_event("change")
        prompt_prop.locator(".pipe-prop-menu").click()
        editor.locator(".pipe-popover").get_by_role("menuitem", name="Disconnect").click()
        self.assertEqual(editor.locator(".pipe-inspect .pipe-prop").filter(has=page.locator('[data-port="prompt"]')).locator("textarea").input_value(), "Fallback sunset")
        # Restore link via empty input port menu -> Connect existing node.
        editor.locator(".pipe-card", has_text="Text to Image").locator('.pipe-in[data-port="prompt"]').click()
        editor.locator(".pipe-popover").get_by_role("menuitem", name="Connect existing node…").click()
        editor.locator(".pipe-popover .pipe-menu-item", has_text="Scene description").click()
        editor.locator(".pipe-card", has_text="Text to Image").locator('.pipe-in[data-port="prompt"] .pipe-port-dot.is-linked').wait_for()

        # 3. Empty input port menu -> Create compatible node auto-connects.
        before_cards = editor.locator(".pipe-card").count()
        editor.locator(".pipe-card", has_text="Text to Image").locator('.pipe-in[data-port="seed"]').click()
        editor.locator(".pipe-popover").get_by_role("menuitem", name="Create compatible node…").click()
        editor.locator(".pipe-popover .pipe-menu-item", has_text="Seed Input").click()
        page.wait_for_function(f"document.querySelectorAll('#pipeline-editor .pipe-card').length === {before_cards + 1}")
        editor.locator(".pipe-card", has_text="Text to Image").locator('.pipe-in[data-port="seed"] .pipe-port-dot.is-linked').wait_for()

        # 4. Studio Form: edit default directly, drag between sections & unsectioned, hide empty section heading.
        editor.locator(".pipe-library").get_by_role("button", name="Toggle Input", exact=True).click()
        editor.locator(".pipe-inspect").get_by_label("Node name").fill("Show extras")
        page.keyboard.press("Tab")
        # Wire toggle to Text to Image enabled? No, use Prompt Enhancer or just reachability via form preview conditional on another input.
        # Add an input in a section controlled by Show extras via Text Input -> Combine? Simpler: check section hiding with existing reachable inputs.
        editor.get_by_role("tab", name="Studio Form").click()
        fb_sec = editor.locator(".pipe-fb-section[data-section='']")
        scene_item = fb_sec.locator(".pipe-fb-item", has_text="Scene description")
        scene_item.get_by_label("Default value").fill("Misty mountains")
        scene_item.get_by_label("Default value").dispatch_event("change")
        # Live preview reflects updated default.
        self.assertEqual(editor.locator(".pipe-form-panel").nth(1).locator(".pipe-prop", has_text="Scene description").locator("textarea").input_value(), "Misty mountains")
        # Move Scene description into section "A", Output size into section "B", then drag A -> B and B -> Unsectioned.
        editor.locator(".pipe-fb-item", has_text="Scene description").get_by_label("Section").fill("Alpha")
        editor.locator(".pipe-fb-item", has_text="Scene description").get_by_label("Section").dispatch_event("change")
        editor.locator(".pipe-fb-section[data-section='Alpha'] .pipe-fb-item", has_text="Scene description").wait_for()
        editor.locator(".pipe-fb-item", has_text="Output size").get_by_label("Section").fill("Beta")
        editor.locator(".pipe-fb-item", has_text="Output size").get_by_label("Section").dispatch_event("change")
        editor.locator(".pipe-fb-section[data-section='Beta'] .pipe-fb-item", has_text="Output size").wait_for()
        # Drag Scene description from Alpha to Beta.
        editor.evaluate("""() => {
            const dt = new DataTransfer();
            const src = document.querySelector(".pipe-fb-section[data-section='Alpha'] .pipe-fb-item");
            const dst = document.querySelector(".pipe-fb-section[data-section='Beta']");
            src.dispatchEvent(new DragEvent('dragstart', { bubbles: true, cancelable: true, dataTransfer: dt }));
            dst.dispatchEvent(new DragEvent('dragover', { bubbles: true, cancelable: true, dataTransfer: dt }));
            dst.dispatchEvent(new DragEvent('drop', { bubbles: true, cancelable: true, dataTransfer: dt }));
            src.dispatchEvent(new DragEvent('dragend', { bubbles: true, cancelable: true, dataTransfer: dt }));
        }""")
        editor.locator(".pipe-fb-section[data-section='Beta'] .pipe-fb-item", has_text="Scene description").wait_for()
        # Drag Scene description back to Unsectioned.
        editor.evaluate("""() => {
            const dt = new DataTransfer();
            const src = [...document.querySelectorAll(".pipe-fb-section[data-section='Beta'] .pipe-fb-item")].find(el => el.textContent.includes('Scene description'));
            const dst = document.querySelector(".pipe-fb-section[data-section='']");
            src.dispatchEvent(new DragEvent('dragstart', { bubbles: true, cancelable: true, dataTransfer: dt }));
            dst.dispatchEvent(new DragEvent('dragover', { bubbles: true, cancelable: true, dataTransfer: dt }));
            dst.dispatchEvent(new DragEvent('drop', { bubbles: true, cancelable: true, dataTransfer: dt }));
            src.dispatchEvent(new DragEvent('dragend', { bubbles: true, cancelable: true, dataTransfer: dt }));
        }""")
        editor.locator(".pipe-fb-section[data-section=''] .pipe-fb-item", has_text="Scene description").wait_for()

        # 5. Wire reconnection (drag linked input endpoint to blank space preserves wire).
        editor.get_by_role("tab", name="Graph").click()
        before_wires = editor.locator(".pipe-wire").count()
        port_box = editor.locator(".pipe-card", has_text="Text to Image").locator('.pipe-in[data-port="prompt"]').bounding_box()
        page.mouse.move(port_box["x"] + port_box["width"] / 2, port_box["y"] + port_box["height"] / 2)
        page.mouse.down()
        page.mouse.move(port_box["x"] + 20, port_box["y"] - 80, steps=4)
        page.mouse.up()
        self.assertEqual(editor.locator(".pipe-wire").count(), before_wires)
        # Very next click on connected Seed port immediately focuses inspector (no swallowed click).
        editor.locator(".pipe-card", has_text="Text to Image").locator('.pipe-in[data-port="seed"]').click()
        page.wait_for_function("document.activeElement?.dataset?.port === 'seed'")

        # 6. Autosave normalization: server returns normalized graph differing from local -> still clean (Saved, no discard confirm).
        editor.get_by_role("button", name="Save draft", exact=True).click()
        page.get_by_text("Saved draft", exact=True).wait_for()
        def normalize_save(route):
            body = route.request.post_data_json
            if isinstance(body, dict) and body.get("action") == "save":
                resp = route.fetch()
                data = resp.json()
                data["draft"]["_normalized_by_server"] = "yes"
                route.fulfill(response=resp, json=data)
            else:
                route.continue_()
        page.route("**/api/pipelines", normalize_save)
        editor.locator(".pipe-card strong", has_text="Scene description").click()
        name_input = editor.locator(".pipe-inspect").get_by_label("Node name")
        name_input.fill("Prompt normalized")
        name_input.dispatch_event("change")
        name_input.focus()
        page.wait_for_function("document.getElementById('pipe-save-state')?.textContent === 'Saved'")
        self.assertTrue(name_input.evaluate("el => document.activeElement === el"))
        # Closing must NOT show a discard confirm dialog because autosave matched the local snapshot.
        dialogs = []
        page.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))
        editor.get_by_role("button", name="More actions", exact=True).click()
        editor.locator(".pipe-popover").get_by_role("menuitem", name="Close editor").click()
        self.assertFalse(dialogs, f"Unexpected confirm dialog: {dialogs}")
        self.assertFalse(editor.evaluate("e => e.open"))
        self.assertFalse(self.errors)

    def test_pipeline_wire_reconnection_and_click_after_drag(self):
        page = self.page
        proc = dict(id="large", label="Enlarge", type="spatial_upsampling", download_needed=False,
                    parameters=[dict(name="multiplier", type="number", enum=[2, 4], default=2)])
        self.service.list_postprocesses = lambda: dict(video=[proc], image=[proc])
        editor = page.locator("#pipeline-editor")

        page.set_viewport_size(dict(width=1360, height=780))
        page.click("#pipelines")
        editor.locator(".pipe-starter").nth(3).click()  # Generate a larger image
        t2i = editor.locator(".pipe-card", has_text="Text to Image")
        t2i.wait_for()
        # Add a second Text to Image card so we have another compatible target Prompt port.
        editor.locator(".pipe-library").get_by_role("button", name="Text to Image", exact=True).click()
        t2i_cards = editor.locator(".pipe-card", has_text="Text to Image")
        self.assertEqual(t2i_cards.count(), 2)
        t2i_orig = t2i_cards.nth(0)
        t2i_other = t2i_cards.nth(1)
        # Position second card cleanly inside the stage and fit so both ports are unobstructed.
        editor.get_by_role("button", name="Auto-tidy layout", exact=True).click()
        editor.get_by_role("button", name="Fit to view (F)", exact=True).click()

        def drag_between(src_loc, dst_x, dst_y):
            sb = src_loc.bounding_box()
            page.mouse.move(sb["x"] + sb["width"] / 2, sb["y"] + sb["height"] / 2)
            page.mouse.down()
            page.mouse.move(dst_x, dst_y, steps=5)
            page.mouse.up()

        orig_prompt = t2i_orig.locator('.pipe-in[data-port="prompt"]')
        orig_seed = t2i_orig.locator('.pipe-in[data-port="seed"]')
        other_prompt = t2i_other.locator('.pipe-in[data-port="prompt"]')

        # 1. Cancelled reconnection over empty canvas space preserves link & next click opens menu immediately.
        sb = orig_prompt.bounding_box()
        drag_between(orig_prompt, sb["x"] + 20, sb["y"] - 80)
        orig_prompt.locator(".pipe-port-dot.is-linked").wait_for()
        orig_seed.click()
        editor.locator(".pipe-popover").get_by_role("menuitem", name="Edit local value").wait_for()
        page.keyboard.press("Escape")

        # 2. Incompatible drop (text -> seed) preserves original connection & next click opens menu immediately.
        seed_box = orig_seed.bounding_box()
        drag_between(orig_prompt, seed_box["x"] + seed_box["width"] / 2, seed_box["y"] + seed_box["height"] / 2)
        orig_prompt.locator(".pipe-port-dot.is-linked").wait_for()
        self.assertEqual(orig_seed.locator(".pipe-port-dot.is-linked").count(), 0)
        orig_seed.click()
        editor.locator(".pipe-popover").get_by_role("menuitem", name="Edit local value").wait_for()
        page.keyboard.press("Escape")

        # 3. Successful reconnection (orig Prompt -> second Text to Image Prompt) & next click opens menu immediately.
        dst_box = other_prompt.bounding_box()
        drag_between(orig_prompt, dst_box["x"] + dst_box["width"] / 2, dst_box["y"] + dst_box["height"] / 2)
        other_prompt.locator(".pipe-port-dot.is-linked").wait_for()
        self.assertEqual(orig_prompt.locator(".pipe-port-dot.is-linked").count(), 0)
        orig_seed.click()
        editor.locator(".pipe-popover").get_by_role("menuitem", name="Edit local value").wait_for()
        page.keyboard.press("Escape")

        # 4. Undo / Redo after successful reconnection restores and reapplies atomically.
        editor.locator('button[aria-label="Undo"]').click()
        orig_prompt.locator(".pipe-port-dot.is-linked").wait_for()
        self.assertEqual(other_prompt.locator(".pipe-port-dot.is-linked").count(), 0)
        editor.locator('button[aria-label="Redo"]').click()
        other_prompt.locator(".pipe-port-dot.is-linked").wait_for()
        self.assertEqual(orig_prompt.locator(".pipe-port-dot.is-linked").count(), 0)
        self.assertFalse(self.errors)

    def test_pipeline_draft_management_library_flows(self):
        page = self.page
        proc = dict(id="large", label="Enlarge", type="spatial_upsampling", download_needed=False,
                    parameters=[dict(name="multiplier", type="number", enum=[2, 4], default=2)])
        self.service.list_postprocesses = lambda: dict(video=[proc], image=[proc])
        editor = page.locator("#pipeline-editor")

        page.set_viewport_size(dict(width=1360, height=780))
        page.click("#pipelines")
        editor.locator("[data-draft-filter='all']", has_text="All (9)").wait_for()
        editor.locator("[data-draft-filter='templates']", has_text="Studio Templates (9)").wait_for()
        editor.locator("[data-draft-filter='mine']", has_text="My Drafts (0)").wait_for()

        # Empty state on My Drafts.
        editor.locator("[data-draft-filter='mine']").click()
        editor.locator(".pipe-empty-state", has_text="No drafts yet").wait_for()

        # Studio Templates show badge, no delete button, and Use Template creates independent copies.
        editor.locator("[data-draft-filter='templates']").click()
        first_tpl = editor.locator(".pipe-template-card").nth(3)
        first_tpl.locator(".pipe-badge-template", has_text="Studio Template").wait_for()
        self.assertEqual(first_tpl.locator(".pipe-delete-btn").count(), 0)
        first_tpl.get_by_role("button", name="Use Template").click()
        page.locator("#pipe-name").fill("Draft Copy One")
        page.keyboard.press("Tab")
        editor.get_by_role("button", name="Save draft", exact=True).click()
        page.get_by_text("Saved draft", exact=True).wait_for()
        editor.get_by_role("button", name="Library", exact=True).click()

        # Filter selection is remembered as Studio Templates.
        editor.locator("[data-draft-filter='templates'].is-active").wait_for()
        editor.locator(".pipe-template-card").nth(3).get_by_role("button", name="Use Template").click()
        page.locator("#pipe-name").fill("Draft Copy Two")
        page.keyboard.press("Tab")
        editor.get_by_role("button", name="Save draft", exact=True).click()
        page.get_by_text("Saved draft", exact=True).wait_for()
        editor.get_by_role("button", name="Library", exact=True).click()

        # My Drafts shows both independent copies with counts and search.
        editor.locator("[data-draft-filter='mine']", has_text="My Drafts (2)").click()
        editor.locator(".pipe-drafts-wrap .pipe-lib-row", has_text="Draft Copy One").wait_for()
        editor.locator(".pipe-drafts-wrap .pipe-lib-row", has_text="Draft Copy Two").wait_for()
        editor.locator(".pipe-lib-search").fill("Two")
        self.assertEqual(editor.locator(".pipe-drafts-wrap .pipe-lib-row").count(), 1)
        editor.locator(".pipe-lib-search").fill("")

        # Trash icon present in both Grid and List views.
        editor.get_by_role("button", name="Delete draft Draft Copy Two").wait_for()
        editor.get_by_role("button", name="List view").click()
        self.assertTrue(editor.locator(".pipe-drafts-wrap").evaluate("el => el.classList.contains('is-list')"))
        editor.get_by_role("button", name="Delete draft Draft Copy Two").click()

        # Cancel leaves draft intact.
        modal = editor.get_by_role("dialog", name="Delete draft \"Draft Copy Two\"?")
        modal.wait_for()
        modal.get_by_role("button", name="Cancel").click()
        editor.locator(".pipe-drafts-wrap .pipe-lib-row", has_text="Draft Copy Two").wait_for()

        # Confirm deletes draft and refreshes counts.
        editor.get_by_role("button", name="Delete draft Draft Copy Two").click()
        modal = editor.get_by_role("dialog", name="Delete draft \"Draft Copy Two\"?")
        modal.get_by_role("button", name="Delete draft", exact=True).click()
        editor.locator("[data-draft-filter='mine']", has_text="My Drafts (1)").wait_for()
        self.assertEqual(editor.locator(".pipe-drafts-wrap .pipe-lib-row", has_text="Draft Copy Two").count(), 0)

        # Published pipeline with draft changes: Discard draft changes restores published revision.
        editor.locator(".pipe-drafts-wrap .pipe-lib-row", has_text="Draft Copy One").get_by_role("button", name="Edit").click()
        editor.get_by_role("button", name="Publish", exact=True).click()
        editor.get_by_role("dialog", name="Publish summary").get_by_role("button", name="Publish to Studio", exact=True).click()
        page.get_by_text("Published in image", exact=True).wait_for()
        page.locator("#pipe-name").fill("Draft Copy One Dirty")
        page.keyboard.press("Tab")
        editor.get_by_role("button", name="Save draft", exact=True).click()
        page.get_by_text("Saved draft", exact=True).wait_for()
        editor.get_by_role("button", name="Library", exact=True).click()

        pub_row = editor.locator(".pipe-published-wrap .pipe-lib-row", has_text="Draft Copy One Dirty")
        pub_row.locator(".pipe-status-pill.is-dirty", has_text="Unpublished changes").wait_for()
        pub_row.get_by_role("button", name="More actions for Draft Copy One Dirty").click()
        editor.locator(".pipe-popover").get_by_role("menuitem", name="Discard draft changes").click()
        editor.get_by_role("dialog", name="Discard draft changes for \"Draft Copy One Dirty\"?").get_by_role("button", name="Discard draft changes").click()
        restored_row = editor.locator(".pipe-published-wrap .pipe-lib-row", has_text="Draft Copy One")
        editor.locator(".pipe-published-wrap .pipe-lib-row", has_text="Draft Copy One Dirty").wait_for(state="detached")
        restored_row.locator(".pipe-status-pill.is-enabled", has_text="Enabled").wait_for()
        self.assertEqual(restored_row.locator(".pipe-status-pill.is-dirty").count(), 0)

        # Dependent pipeline delete warning.
        child_rec = self.service.pipelines.library()[0]
        self.service.pipelines.command({
            "action": "save",
            "graph": {
                "id": "pipe_parent_dep",
                "name": "Dependent Parent",
                "description": "",
                "nodes": [
                    {"id": "p", "type": "input.text", "label": "Prompt", "x": 0, "y": 0, "local": {"value": "hi"}, "links": {}, "required": True},
                    {"id": "sub", "type": "pipeline", "label": "Sub", "x": 260, "y": 0, "local": {"pipeline_id": child_rec["id"], "child_revision": child_rec["revision"]}, "links": {"in_p": "p"}, "required": False},
                    {"id": "o", "type": "out.image", "label": "Out", "x": 520, "y": 0, "local": {}, "links": {"media": "sub"}, "required": False},
                ],
            },
        })
        editor.get_by_role("button", name="Back to Studio").click()
        page.click("#pipelines")
        restored_row = editor.locator(".pipe-published-wrap .pipe-lib-row", has_text="Draft Copy One")
        restored_row.get_by_role("button", name="More actions for Draft Copy One").click()
        editor.locator(".pipe-popover").get_by_role("menuitem", name="Delete pipeline").click()
        warn_modal = editor.get_by_role("dialog", name="Delete pipeline \"Draft Copy One\"?")
        warn_modal.get_by_text("Dependent Parent", exact=False).wait_for()
        warn_modal.get_by_role("button", name="Cancel").click()
        restored_row.wait_for()

        # Referenced unpublished child draft: warning dialog names parent and Cancel preserves both drafts.
        child_unpub = self.service.pipelines.command({
            "action": "save",
            "graph": {
                "id": "pipe_u_child_ui",
                "name": "Child Draft Ref",
                "description": "",
                "nodes": [
                    {"id": "p", "type": "input.text", "label": "Prompt", "x": 0, "y": 0, "local": {"value": "hi"}, "links": {}, "required": True},
                    {"id": "o", "type": "out.image", "label": "Out", "x": 260, "y": 0, "local": {}, "links": {}, "required": False},
                ],
            },
        })
        self.service.pipelines.command({
            "action": "save",
            "graph": {
                "id": "pipe_u_parent_ui",
                "name": "Parent Draft Ref",
                "description": "",
                "nodes": [
                    {"id": "p", "type": "input.text", "label": "Prompt", "x": 0, "y": 0, "local": {"value": "hi"}, "links": {}, "required": True},
                    {"id": "sub", "type": "pipeline", "label": "Child", "x": 260, "y": 0, "local": {"pipeline_id": child_unpub["id"]}, "links": {"in_p": "p"}, "required": False},
                    {"id": "o", "type": "out.image", "label": "Out", "x": 520, "y": 0, "local": {}, "links": {"media": "sub"}, "required": False},
                ],
            },
        })
        editor.get_by_role("button", name="Back to Studio").click()
        page.click("#pipelines")
        editor.locator("[data-draft-filter='mine']").click()
        editor.get_by_role("button", name="Delete draft Child Draft Ref").click()
        draft_warn = editor.get_by_role("dialog", name="Delete draft \"Child Draft Ref\"?")
        draft_warn.get_by_text("Parent Draft Ref", exact=False).wait_for()
        draft_warn.get_by_role("button", name="Cancel").click()
        editor.locator(".pipe-drafts-wrap .pipe-lib-row", has_text="Child Draft Ref").wait_for()
        editor.locator(".pipe-drafts-wrap .pipe-lib-row", has_text="Parent Draft Ref").wait_for()

        self.assertTrue(editor.evaluate("e => e.scrollWidth <= e.clientWidth + 1"))
        self.assertFalse(self.errors)

    def test_pipeline_published_run_vs_run_draft(self):
        from postprocessing import catalog
        page = self.page
        proc = dict(id="large", label="Enlarge", type="spatial_upsampling", download_needed=False,
                    parameters=[dict(name="multiplier", type="number", enum=[2, 4], default=2)])
        self.service.list_postprocesses = lambda: dict(video=[proc], image=[proc])
        self.enterContext(patch.object(catalog, "find_processes", return_value=[proc]))
        self.enterContext(patch.object(catalog, "build_process_value", return_value="large2"))
        root = self.service.outputs_dir()
        def fake(prefix):
            path = root / (prefix + ".png")
            Image.new("RGB", (80, 80), "green").save(path)
            return SimpleNamespace(result=lambda: SimpleNamespace(success=True, generated_files=[str(path)]))
        self.session.submit_task.side_effect = lambda settings, callbacks: fake(settings["output_filename"])
        self.session.submit_media_postprocessing.side_effect = lambda path, **kw: fake(Path(path).stem + "_post")
        editor = page.locator("#pipeline-editor")

        page.set_viewport_size(dict(width=1360, height=780))
        page.click("#pipelines")
        editor.locator(".pipe-template-card").nth(3).get_by_role("button", name="Use Template").click()
        page.locator("#pipe-name").fill("Pub vs Draft")
        page.keyboard.press("Tab")
        editor.locator(".pipe-card strong", has_text="Scene description").click()
        editor.locator(".pipe-inspect").get_by_label("Default").fill("Published prompt")
        page.keyboard.press("Tab")
        editor.get_by_role("button", name="Publish", exact=True).click()
        editor.get_by_role("dialog", name="Publish summary").get_by_role("button", name="Publish to Studio", exact=True).click()
        page.get_by_text("Published in image", exact=True).wait_for()

        # Make unpublished draft change.
        editor.locator(".pipe-inspect").get_by_label("Default").fill("Draft prompt")
        page.keyboard.press("Tab")
        editor.get_by_role("button", name="Save draft", exact=True).click()
        page.get_by_text("Saved draft", exact=True).wait_for()
        pub_rec = self.service.pipelines.library()[0]
        editor.get_by_role("button", name="Library", exact=True).click()

        # Published Run button opens the Studio published runner and submits action:"run" with published revision.
        pub_row = editor.locator(".pipe-published-wrap .pipe-lib-row", has_text="Pub vs Draft")
        pub_row.locator(".pipe-status-pill.is-dirty", has_text="Unpublished changes").wait_for()
        pub_row.get_by_role("button", name="Run", exact=True).click()
        self.assertFalse(editor.evaluate("e => e.open"))
        form = page.locator("#pipeline-form")
        self.assertEqual(form.get_by_label("Scene description *").input_value(), "Published prompt")
        with page.expect_response("**/api/pipelines") as run_resp:
            form.get_by_role("button", name="Generate").click()
        self.assertTrue(run_resp.value.ok, run_resp.value.text())
        sent = run_resp.value.request.post_data_json
        self.assertEqual(sent["action"], "run")
        self.assertEqual(sent["id"], pub_rec["id"])
        self.assertEqual(sent["revision"], pub_rec["revision"])
        page.wait_for_function("state.jobs.some(j => j.pipeline_id && j.status === 'done')")
        self.assertEqual(self.session.submit_task.call_args.args[0]["prompt"], "Published prompt")

        # Edit -> Run draft continues submitting action:"test" with unpublished draft changes.
        form.get_by_role("button", name="Edit pipeline").click()
        editor.locator(".pipe-card strong", has_text="Scene description").wait_for()
        editor.get_by_role("button", name="Run draft", exact=True).click()
        run_view = editor.locator(".pipe-run-view")
        self.assertEqual(run_view.get_by_label("Scene description *").input_value(), "Draft prompt")
        with page.expect_response("**/api/pipelines") as test_resp:
            run_view.get_by_role("button", name="Run pipeline").click()
        self.assertTrue(test_resp.value.ok, test_resp.value.text())
        sent_test = test_resp.value.request.post_data_json
        self.assertEqual(sent_test["action"], "test")
        page.wait_for_function("state.jobs.filter(j => j.pipeline_id && j.status === 'done').length === 2")
        self.assertEqual(self.session.submit_task.call_args.args[0]["prompt"], "Draft prompt")
        self.assertFalse(self.errors)

    def test_pipeline_phase2b_nodes(self):
        page = self.page
        self.service.list_postprocesses = lambda: dict(video=[], image=[])
        editor = page.locator("#pipeline-editor")
        page.click("#pipelines")
        editor.locator(".pipe-starter").first.wait_for()
        editor.locator(".pipe-starter").nth(0).click()
        editor.locator(".pipe-lib-group").first.wait_for()
        lib = editor.locator(".pipe-library")
        for label in ("Add Soundtrack", "Outpaint", "Prompt Enhancer"):
            lib.get_by_role("button", name=label, exact=True).wait_for()

        lib.get_by_role("button", name="Add Soundtrack", exact=True).click()
        editor.locator(".pipe-inspect").get_by_label("Audio mode").select_option("mix")
        editor.locator(".pipe-inspect").get_by_label("Volume (0–100)").wait_for()

        lib.get_by_role("button", name="Outpaint", exact=True).click()
        editor.locator('.pipe-inspect label.pipe-field:has(span:text-is("Outpaint mode")) select').select_option("margins")
        editor.locator(".pipe-inspect").get_by_label("Margins (top bottom left right)").wait_for()

        lib.get_by_role("button", name="Prompt Enhancer", exact=True).click()
        editor.locator(".pipe-inspect").get_by_label("Mode").select_option("video")
        editor.locator(".pipe-inspect").get_by_label("Guidance (optional)").wait_for()
        self.assertFalse(self.errors)

    def test_pipeline_phase2a_nodes(self):
        page = self.page
        interp = dict(id="rife2x", label="RIFE 2x", type="temporal_upsampling", download_needed=False, parameters=[])
        self.service.list_postprocesses = lambda: dict(video=[interp], image=[])
        editor = page.locator("#pipeline-editor")
        page.click("#pipelines")
        editor.locator(".pipe-starter").first.wait_for()
        editor.locator(".pipe-starter").nth(0).click()
        editor.locator(".pipe-lib-group").first.wait_for()
        lib = editor.locator(".pipe-library")
        for label in ("Remove Background", "Character Swap", "Style Transfer", "AI Upscale", "Frame Interpolation", "Grab Frame"):
            lib.get_by_role("button", name=label, exact=True).wait_for()

        # Add Character Swap and verify port label "Character sheet".
        lib.get_by_role("button", name="Character Swap", exact=True).click()
        editor.locator(".pipe-card", has_text="Character Swap").locator('[data-port="ref0"]', has_text="Character sheet").wait_for()

        # Add AI Upscale and verify Scale & Detail controls.
        lib.get_by_role("button", name="AI Upscale", exact=True).click()
        editor.locator(".pipe-inspect").get_by_label("Scale").wait_for()
        editor.locator(".pipe-inspect").get_by_label("Detail").wait_for()

        # Add Frame Interpolation and verify processor picker lists RIFE 2x.
        lib.get_by_role("button", name="Frame Interpolation", exact=True).click()
        editor.locator(".pipe-inspect").get_by_label("Interpolation method").select_option("rife2x")

        # Add Grab Frame and verify Percent field appears when position = percent.
        lib.get_by_role("button", name="Grab Frame", exact=True).click()
        editor.locator(".pipe-inspect").get_by_label("Frame position").select_option("percent")
        editor.locator(".pipe-inspect").get_by_label("Percent (0–100)").wait_for()
        self.assertFalse(self.errors)

    def test_download_sizes(self):
        page = self.page
        page.evaluate("""() => {
          const demo = state.models.find(m => m.model_type === 'demo');
          for (const status of ['partial', 'missing'])
            state.models.push({...demo, model_type: status, name: status, availability: {status}});
        }""")
        calls = []

        def reply(route):
            calls.append(route.request.url.split("/")[-2])
            route.fulfill(json={"download_size_bytes": 2**30})

        page.route("**/download-size", reply)
        page.click("#model-picker-btn")
        page.uncheck("#installed")
        page.get_by_text("Partially installed", exact=False).filter(has_text="1.0 GB remaining").first.wait_for()
        page.locator(".model-card", has_text="Download needed").filter(has_text="1.0 GB").first.wait_for()
        self.assertCountEqual(calls, ["missing", "partial"])
        page.keyboard.press("Escape")
        self.assertFalse(self.errors)

    def test_download_sizes_everywhere(self):
        page = self.page
        model_calls = []

        def reply_model(route):
            mt = route.request.url.split("/")[-2]
            model_calls.append(mt)
            size = 2 * (2**30) if mt == "missing_active" else 3 * (2**30)
            route.fulfill(json={"model_type": mt, "download_size_bytes": size})

        self.session.list_loras.return_value = {"loras": []}
        self.session.get_model_settings.return_value = {
            "settings": [{"id": "preset:Download Preset.json", "type": "accelerator profile"}],
            "content": {"activated_loras": ["https://example.org/turbo.safetensors"], "loras_multipliers": "1.0"},
        }
        page.route("**/api/models/*/download-size", reply_model)
        page.route("**/api/models/*/presets/**/download-size", lambda route: route.fulfill(
            json={"model_type": "demo", "preset_id": "preset:Download Preset.json", "download_size_bytes": 512 * (1024**2)}
        ))
        page.route("**/api/postprocess/catalog", lambda route: route.fulfill(json={
            "image": [{
                "id": "seedvr2_test", "label": "SeedVR2 3B", "type": "spatial_upsampling",
                "status": "enabled", "parameters": [], "download_needed": True, "download_size_bytes": None,
            }],
            "video": [], "audio": [], "error": None,
        }))
        page.route("**/api/postprocess/image/seedvr2_test/download-size", lambda route: route.fulfill(
            json={"kind": "image", "process_id": "seedvr2_test", "download_size_bytes": 1536 * (1024**2)}
        ))

        page.evaluate("""() => {
          const demo = state.models.find(m => m.model_type === 'demo');
          const schema = state.schemas.get('demo');
          for (const extra of [
            {...demo, model_type: 'missing_active', name: 'Missing Active', family: 'AlphaFamily', family_label: 'AlphaFamily', availability: {status: 'missing'}},
            {...demo, model_type: 'beta_ok', name: 'Beta OK', family: 'BetaFamily', family_label: 'BetaFamily', availability: {status: 'available'}},
            {...demo, model_type: 'collapsed_missing', name: 'Collapsed Missing', family: 'ZebraFamily', family_label: 'ZebraFamily', availability: {status: 'missing'}},
          ]) {
            state.models.push(extra);
            state.schemas.set(extra.model_type, structuredClone(schema));
          }
          schema.presets.push({
            id: 'preset:Download Preset.json',
            name: 'Download Preset',
            type: 'accelerator profile',
            values: {},
            files: [{file: 'turbo_lora.safetensors', multiplier: '1.0', status: 'download', url: 'https://example.org/turbo.safetensors'}],
            prompts: {},
          });
        }""")

        # 1) Active model bar fetches and shows size without opening the model picker.
        page.evaluate("selectModel('missing_active')")
        page.wait_for_function("$('active-model-meta').textContent.includes('Download needed · 2.0 GB')")
        self.assertIn("missing_active", model_calls)

        # 2) Collapsed model family loads download size when expanded.
        page.evaluate("selectModel('demo')")
        page.click("#model-picker-btn")
        page.uncheck("#installed")
        self.assertNotIn("collapsed_missing", model_calls)
        zebra_group = page.locator("#model-list details.model-group", has_text="ZebraFamily")
        zebra_group.locator("summary").click()
        zebra_group.locator(".model-card", has_text="Download needed · 3.0 GB").wait_for()
        page.keyboard.press("Escape")

        # 3) Postprocess / Upscale dialog fetches and displays size on badge and run button.
        page.locator(".media-card", has_text="first.png").click()
        # Clicking an already selected card opens the Lightbox.
        if page.locator("#lightbox").is_visible():
            page.keyboard.press("Escape")
        page.locator("#image-enhance-menu .menu-trigger").click()
        page.locator("#image-enhance-menu [data-image-action='upscale']").click()
        page.wait_for_function("$('upscale-dialog').open")
        page.locator("#upscale-cards .upscale-download", has_text="1.5 GB").wait_for()
        page.wait_for_function("$('upscale-run-btn').textContent.includes('1.5 GB')")
        page.keyboard.press("Escape")
        page.wait_for_function("!$('upscale-dialog').open")

        # 4) Preset download size shows in Preset Browser, Profile Bar, and Generate confirmation dialog.
        page.click("#profile-open")
        page.locator("#profile-list .profile-pick", has_text="Download Preset").filter(has_text="512 MB").wait_for()
        page.locator("#profile-list .profile-pick", has_text="Download Preset").click()
        page.click("#apply-profile")
        page.wait_for_function("$('profile-state').textContent.includes('Download needed · 512 MB')")
        page.fill("#prompt-input", "test download prompt")
        page.click("#generate-btn")
        page.locator("#studio-prompt-dialog").wait_for(state="visible")
        self.assertIn("512 MB", page.locator("#studio-dialog-message").text_content())
        page.click("#studio-dialog-cancel")
        page.wait_for_function("!$('studio-prompt-dialog').open")
        self.assertFalse(self.errors)

    def test_editor_outpaint_directions(self):
        self.open_image_action("outpaint")
        page = self.page
        page.wait_for_function("$('image-workflow-help').textContent.includes('Experimental')")
        page.locator('#outpaint-directions [data-outpaint-preset="0 0 0 50"]').click()
        page.wait_for_function("$('computed-readout').textContent.includes('80x80')", timeout=15000)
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

    def test_queue_recovery_and_setting_filters(self):
        page = self.page
        self.service._watch_job = Mock()
        page.click("#inspector-toggle")
        page.fill("#settings-search", "switch_threshold")
        page.check("#settings-modified")
        self.assertIn("No matching", page.inner_text("#settings-matches"))
        page.uncheck("#settings-modified")
        page.fill("#t3-switch_threshold", "0.8")
        page.locator("#t3-switch_threshold").press("Tab")
        page.check("#settings-modified")
        self.assertTrue(page.is_visible("#t3-switch_threshold"))
        page.fill("#prompt-input", "Original shot")
        page.fill("#seed-input", "314")
        original, _ = self.submit_image()
        job = next(iter(self.service._jobs.values()))
        job.update(status="error", error="Test failure")
        self.service.publish({"type":"job", "job":job})
        page.fill("#prompt-input", "Different draft")
        page.click("#queue-pill")
        with page.expect_response("**/api/generate") as retry:
            page.get_by_role("button", name="Retry", exact=True).click()
        self.assertEqual(retry.value.request.post_data_json, original)
        self.assertEqual(self.session.submit_task.call_args.args[0]["seed"], 314)
        self.assertEqual(page.input_value("#prompt-input"), "Different draft")
        page.get_by_role("button", name="Edit settings", exact=True).click()
        page.wait_for_function("$('prompt-input').value === 'Original shot'")
        page.click("#queue-pill")
        page.click("#clear-finished")
        self.assertEqual(page.locator(".job-card").count(), 1)
        self.assertEqual(page.locator(".media-card").count(), 2)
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
        page.locator("#preview-more-menu .menu-trigger").click()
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

    def test_crop_editor_mobile_and_transform(self):
        page = self.page
        page.goto(page.url + '?embedded=1')
        page.set_viewport_size({"width": 390, "height": 844})
        page.wait_for_function("window.state?.schemas.has('demo')")
        page.click("#image-edit-menu .menu-trigger")
        page.click('#image-edit-menu [data-image-action="crop"]')
        page.locator("#crop-save-btn:enabled").wait_for()
        dialog = page.locator("#crop-dialog")
        self.assertTrue(dialog.evaluate("d=>d.scrollWidth<=d.clientWidth"))
        page.click('[data-crop-aspect="16:9"]')
        page.click('#crop-dialog [data-panel="transform"]')
        dialog.get_by_label("Rotate right").click()
        dialog.get_by_label("Flip horizontally").click()
        page.click('#crop-dialog [data-panel="size"]')
        page.click('#crop-dialog [data-scale="2"]')
        self.assertEqual(page.input_value("#crop-width"), "90")
        page.keyboard.press("Control+z")
        self.assertEqual(page.input_value("#crop-width"), "45")
        page.keyboard.press("Control+y")
        self.assertEqual(page.input_value("#crop-height"), "160")
        page.click('#crop-dialog [data-el="preview"]')
        self.assertTrue(dialog.locator(".me-box").is_hidden())
        self.assertLessEqual(page.locator("#crop-save-btn").evaluate("b=>b.getBoundingClientRect().bottom"), 844)
        with page.expect_response("**/api/gallery/crop") as saved:
            page.click("#crop-save-btn")
        response = saved.value
        self.assertTrue(response.ok, response.text())
        spec = response.request.post_data_json
        self.assertEqual([spec[k] for k in ("width", "height", "rotate", "flip")], [80, 45, 270, True])
        with Image.open(Path(self.service.outputs_dir()) / response.json()["path"]) as output:
            self.assertEqual(output.size, (90, 160))
        page.wait_for_function("$('preview').classList.contains('wiping')")
        page.click(".image-actions .restore-image")
        page.locator("#crop-save-btn:enabled").wait_for()
        with page.expect_response("**/api/gallery/crop") as repeated:
            page.click("#crop-save-btn")
        self.assertEqual(repeated.value.request.post_data_json, spec)
        self.assertTrue(repeated.value.ok)
        self.assertFalse(self.errors)

    @patch("plugins.studio.lipread_jobs.readiness", return_value={"ready": True, "device": "CPU"})
    @patch("plugins.studio.lipread_jobs.worker")
    def test_lip_reading(self, worker, readiness):
        from threading import Event
        page = self.page
        path = Path(self.service.outputs_dir()) / "speaker.mp4"
        path.write_bytes(encode_video([Image.new("RGB", (160, 96), "blue") for _ in range(18)],
                                      6, lambda: False).video)
        box = [.2, .1, .4, .7]
        hold = None
        entered = None

        def simulate(spec, update, cancel):
            if spec["preview"]:
                return {"boxes": [box]}
            if hold is not None and not hold.is_set():
                update(dict(stage="Tracking face"))
                entered.set()
                hold.wait(5)
            return {"result": dict(start_ms=spec["start_ms"], end_ms=spec["end_ms"],
                                   estimated_transcript="Estimate", face_coverage=.95, elapsed_s=1)}
        worker.side_effect = simulate
        page.goto(page.url + "studio-dev/")
        self.assertEqual(page.locator("#lip-open").count(), 0)
        card = page.locator(".media-card", has_text=path.name)
        card.press("Enter")
        page.click("#lb-video-tools-menu .menu-trigger")
        page.click('#lb-video-tools-menu [data-video-action="lipread"]')
        page.locator("#lip-run:enabled").wait_for()
        # Cancel and retry flow.
        track = page.locator("#lip-track")
        track.scroll_into_view_if_needed()
        rect = track.bounding_box()
        y = rect["y"] + rect["height"] / 2
        page.mouse.move(rect["x"] + rect["width"] * .8, y)
        page.mouse.down()
        page.mouse.move(rect["x"] + rect["width"] * .2, y, steps=4)
        page.mouse.up()
        self.assertAlmostEqual(float(page.input_value("#lip-in")), .6, delta=.01)
        self.assertAlmostEqual(float(page.input_value("#lip-out")), 2.4, delta=.01)
        for edge, factor in (("start", .1), ("end", -.1)):
            grip = page.locator("#lip-" + edge)
            grip.hover()
            bounds = grip.bounding_box()
            page.mouse.down()
            page.mouse.move(bounds["x"] + bounds["width"]/2 + factor * rect["width"], y, steps=4)
            page.mouse.up()
        self.assertAlmostEqual(float(page.input_value("#lip-in")), .9, delta=.02)
        self.assertAlmostEqual(float(page.input_value("#lip-out")), 2.1, delta=.02)
        page.locator("#lip-start").press("ArrowRight")
        start = round(float(page.input_value("#lip-in")) * 1000)
        end = round(float(page.input_value("#lip-out")) * 1000)
        self.assertAlmostEqual(start, 940, delta=20)
        page.click("#lip-play")
        page.wait_for_function("document.querySelector('#lip-video').paused && document.querySelector('#lip-video').currentTime >= 2")
        hold, entered = Event(), Event()
        with page.expect_request("**/api/video/lipread") as analysis:
            page.click("#lip-run")
        self.assertTrue(entered.wait(5))
        self.assertEqual(analysis.value.post_data_json["start_ms"], start)
        self.assertEqual(analysis.value.post_data_json["end_ms"], end)
        self.assertEqual(worker.call_args.args[0]["start_ms"], start)
        self.assertEqual(worker.call_args.args[0]["end_ms"], end)
        self.assertTrue(page.is_disabled("#lip-start"))
        page.locator("#lip-cancel:enabled").wait_for()
        page.click("#lip-cancel")
        hold.set()
        page.wait_for_function("document.querySelector('#lip-cancel').hidden")
        self.assertIn("cancelled", page.inner_text("#lip-message").lower())
        hold = None

        page.click("#lip-reset")
        page.wait_for_function("document.querySelector('#lip-video').currentTime === 0")
        page.fill("#lip-out", "0.2")
        self.assertTrue(page.is_disabled("#lip-run"))
        page.fill("#lip-out", "1.25")
        page.click("#lip-select")
        page.locator("#lip-boxes button").press("Enter")
        with page.expect_request("**/api/video/lipread") as req:
            page.click("#lip-run")
        page.locator("#lip-rows textarea").wait_for()
        self.assertEqual(req.value.post_data_json["speaker"]["box"], box)
        self.assertEqual(worker.call_args.args[0]["end_ms"], 1250)
        self.assertEqual(worker.call_args.args[0]["revision"], str(path.stat().st_mtime_ns))
        page.fill("#lip-rows textarea", "Corrected")
        page.click("#lip-next")
        page.click("#lip-run")
        page.locator("#lip-rows textarea").nth(1).wait_for()
        self.assertIsNone(worker.call_args.args[0]["speaker"])
        self.assertEqual(page.locator("#lip-clips .lr-clip").count(), 2)
        page.locator("#lip-end").press("ArrowLeft")
        page.click("#lip-preview")
        self.assertIn("00:00:03,000", page.inner_text("#lip-subtitles"))
        page.click("#lip-edit")
        page.click("#lip-export summary")
        page.click("#lip-copy")
        for kind, expected in (("txt", "Corrected\nEstimate\n"), ("srt",
                "1\n00:00:00,000 --> 00:00:01,250\nCorrected\n\n2\n00:00:01,250 --> 00:00:03,000\nEstimate\n")):
            page.click("#lip-export summary")
            with page.expect_download() as download:
                page.click("#lip-" + kind)
            self.assertEqual(download.value.path().read_text(encoding="utf8"), expected)
        for theme in ("light", "dark"):
            page.evaluate(f"document.documentElement.dataset.theme = '{theme}'")
            for width in (390, 1366):
                page.set_viewport_size({"width": width, "height": 800})
                self.assertTrue(page.locator("#lip-dialog .lr-body").evaluate("d=>d.scrollWidth<=d.clientWidth"))
        page.click("#lip-close")
        page.keyboard.press("Escape")
        card.click(button="right")
        self.history_action("Lip Reading")
        page.locator("#lip-rows textarea").nth(1).wait_for()
        page.click("#lip-close")
        card.click()
        if page.locator("#lightbox").is_visible():
            page.keyboard.press("Escape")
        page.click("#video-enhance-menu .menu-trigger")
        trigger_id = "lipread-trigger"
        page.evaluate(f"document.querySelector('#video-enhance-menu [data-video-action=\"lipread\"]').id = '{trigger_id}'")
        page.click(f"#{trigger_id}")
        page.locator("#lip-run:enabled").wait_for()
        self.assertEqual(page.locator("#lip-rows textarea").first.input_value(), "Corrected")
        page.click("#lip-close")
        self.assertTrue(page.evaluate("document.activeElement && document.activeElement.isConnected"))
        self.assertFalse(self.errors)

    @patch("plugins.studio.lipread_jobs.readiness")
    @patch("plugins.studio.lipread_jobs.worker")
    def test_lip_reading_audio_download_confirm_and_alternatives(self, worker, readiness):
        page = self.page
        silent = Path(self.service.outputs_dir()) / "silent.mp4"
        silent.write_bytes(encode_video([Image.new("RGB", (160, 96), "blue") for _ in range(18)],
                                        6, lambda: False).video)
        talk = Path(self.service.outputs_dir()) / "talk.mp4"
        talk.write_bytes(silent.read_bytes())

        audio_ready = False
        resume_setup = threading.Event()
        resume_setup.set()

        def get_status():
            return {
                "ready": True,
                "missing": [],
                "language": "English",
                "device": "CPU",
                "min_ms": 520,
                "max_ms": 16000,
                "modes": {
                    "lip": {"label": "Lip motion only", "ready": True, "missing": [], "download_bytes": 0},
                    "audio": {
                        "label": "Audio only (Whisper)",
                        "ready": audio_ready,
                        "missing": [] if audio_ready else ["Whisper processor"],
                        "download_bytes": 0 if audio_ready else 3500000,
                        "reuses_local_weights": True,
                    },
                    "audiovisual": {
                        "label": "Audio with face tracking",
                        "ready": audio_ready,
                        "missing": [] if audio_ready else ["Whisper processor"],
                        "download_bytes": 0 if audio_ready else 3500000,
                        "reuses_local_weights": True,
                    },
                },
                "languages": [
                    {"code": "auto", "label": "Auto-detect"},
                    {"code": "en", "label": "English"},
                    {"code": "ar", "label": "Arabic"},
                ],
            }

        readiness.side_effect = get_status

        def simulate(spec, update, cancel):
            nonlocal audio_ready
            if spec.get("setup_target") == "audio":
                update({"stage": "Downloading Whisper processor"})
                resume_setup.wait(12)
                audio_ready = True
                return {"result": {"setup_target": "audio", "ready": True}}
            return {
                "result": {
                    "start_ms": spec["start_ms"],
                    "end_ms": spec["end_ms"],
                    "estimated_transcript": "Primary transcript",
                    "alternatives": ["Second candidate", "Third candidate"],
                    "mode": spec.get("mode", "lip"),
                    "language": spec.get("language", "auto"),
                    "face_coverage": None,
                    "elapsed_s": 0.4,
                }
            }

        worker.side_effect = simulate

        def fake_inspect(path, revision, size):
            has_audio = path.name == "talk.mp4"
            return {
                "video": {"duration": "3.0"},
                "audio": [{"codec_type": "audio"}] if has_audio else [],
                "display_size": [160, 96],
            }

        with patch("plugins.studio.service.inspect_video", side_effect=fake_inspect):
            page.goto(page.url + "studio-dev/")
            # 1) Silent video disables audio modes.
            page.locator(".media-card", has_text="silent.mp4").press("Enter")
            page.click("#lb-video-tools-menu .menu-trigger")
            page.click('#lb-video-tools-menu [data-video-action="lipread"]')
            page.locator("#lip-run:enabled").wait_for()
            page.wait_for_function("document.querySelector('#lip-mode-note').textContent.includes('Silent video')")
            self.assertTrue(page.locator('#lip-mode option[value="audio"]').is_disabled())
            page.click("#lip-close")
            page.keyboard.press("Escape")

            # 2) Audio video enables audio modes + language, prompts to download when missing, then runs with Arabic.
            page.locator(".media-card", has_text="talk.mp4").press("Enter")
            page.click("#lb-video-tools-menu .menu-trigger")
            page.click('#lb-video-tools-menu [data-video-action="lipread"]')
            page.locator("#lip-run:enabled").wait_for()
            page.wait_for_function("!document.querySelector('#lip-mode option[value=\"audio\"]').disabled")
            page.click('[data-lr-mode="audio"]')
            page.select_option("#lip-lang", "ar")
            self.assertTrue(page.is_disabled("#lip-select"))
            page.click("#lip-run")
            page.locator("#lip-download-dialog[open]").wait_for()
            self.assertIn("Whisper processor", page.inner_text("#lip-dl-body"))
            with page.expect_request("**/api/video/lipread") as req:
                page.click("#lip-dl-confirm")
            page.locator("#lip-rows textarea").wait_for()
            self.assertEqual(req.value.post_data_json["mode"], "audio")
            self.assertEqual(req.value.post_data_json["language"], "ar")
            self.assertEqual(page.locator("#lip-rows textarea").input_value(), "Primary transcript")
            page.locator("#lip-rows .lr-alt", has_text="Second candidate").click()
            self.assertEqual(page.locator("#lip-rows textarea").input_value(), "Second candidate")
            page.click('[data-lr-mode="audiovisual"]')
            self.assertIn("whole soundtrack", page.inner_text("#lip-mode-note"))
            self.assertIn("cannot isolate", page.inner_text("#lip-mode-note"))
            self.assertIn("Whisper", page.inner_text("#lip-device"))
            # A setup record has no source revision. Reopening must resume setup
            # polling without passing the record through transcript completion.
            page.once("dialog", lambda dlg: dlg.accept())
            page.click("#lip-close")
            audio_ready = False
            resume_setup.clear()
            page.click("#lb-video-tools-menu .menu-trigger")
            page.click('#lb-video-tools-menu [data-video-action="lipread"]')
            page.locator("#lip-run:enabled").wait_for()
            page.click('[data-lr-mode="audio"]')
            page.once("dialog", lambda dlg: dlg.accept())
            page.click("#lip-run")
            page.click("#lip-dl-confirm")
            page.locator("#lip-cancel:enabled").wait_for()
            page.once("dialog", lambda dlg: dlg.accept())
            page.click("#lip-close")
            page.reload()
            page.locator(".media-card", has_text="talk.mp4").press("Enter")
            page.click("#lb-video-tools-menu .menu-trigger")
            page.click('#lb-video-tools-menu [data-video-action="lipread"]')
            page.locator("#lip-cancel:enabled").wait_for()
            resume_setup.set()
            page.locator("#lip-run:enabled").wait_for()
            self.assertIn("Model ready", page.inner_text("#lip-message"))
            self.assertEqual(page.locator("#lip-rows textarea").input_value(), "Second candidate")
            self.assertFalse(self.errors)

    @patch("plugins.studio.lipread_jobs.readiness", return_value={
        "ready": True, "missing": [], "language": "English", "device": "CPU",
        "min_ms": 520, "max_ms": 600000, "chunk_ms": 16000,
        "modes": {
            "lip": {"label": "Lip motion only", "ready": True, "missing": [], "download_bytes": 0},
            "audio": {"label": "Audio only (Whisper)", "ready": True, "missing": [], "download_bytes": 0},
            "audiovisual": {"label": "Audio with face tracking", "ready": True, "missing": [], "download_bytes": 0},
        },
        "languages": [{"code": "auto", "label": "Auto-detect"}, {"code": "en", "label": "English"}],
    })
    @patch("plugins.studio.lipread_jobs.worker")
    def test_lip_reading_long_chunking_speech_and_dub(self, worker, readiness):
        page = self.page
        long_path = Path(self.service.outputs_dir()) / "long_clip.mp4"
        long_path.write_bytes(encode_video([Image.new("RGB", (64, 48), "blue") for _ in range(150)],
                                           6, lambda: False).video)

        def simulate(spec, update, cancel):
            return {
                "result": {
                    "start_ms": spec["start_ms"],
                    "end_ms": spec["end_ms"],
                    "estimated_transcript": "Part one. Part two.",
                    "cues": [
                        {"start_ms": 0, "end_ms": 12500, "estimated_transcript": "Part one.", "alternatives": [], "track": [], "face_coverage": 1.0},
                        {"start_ms": 12500, "end_ms": spec["end_ms"], "estimated_transcript": "Part two.", "alternatives": [], "track": [], "face_coverage": 1.0},
                    ],
                    "face_coverage": 1.0,
                    "elapsed_s": 1.2,
                }
            }

        worker.side_effect = simulate
        page.goto(page.url + "studio-dev/")
        # Simulate a container with 9 ms of audio after the last video frame.
        page.route("**/api/video/lipread/probe", lambda route: route.fulfill(
            json={"duration_ms": 24991, "has_audio": False, "display_size": [64, 48]}))
        page.locator(".media-card", has_text=long_path.name).press("Enter")
        page.click("#lb-video-tools-menu .menu-trigger")
        page.click('#lb-video-tools-menu [data-video-action="lipread"]')
        page.locator("#lip-run:enabled").wait_for()
        self.assertEqual(page.input_value("#lip-out"), "24.991")
        self.assertIn("2 chunks", page.inner_text("#lip-length"))
        page.click("#lip-run")
        page.locator("#lip-rows textarea").nth(1).wait_for()
        self.assertIn("2 subtitles", page.inner_text("#lip-message"))
        self.assertEqual(worker.call_args.args[0]["end_ms"], 24991)

        # Reanalysis cannot erase the first cue when only the second was readable.
        partial = simulate(worker.call_args.args[0], None, None)["result"]
        partial["cues"] = partial["cues"][1:]
        partial["warnings"] = ["Skipped 0.000–12.500 s"]
        worker.side_effect = None
        worker.return_value = {"result": partial}
        page.once("dialog", lambda dialog: dialog.accept())
        page.click("#lip-run")
        page.locator("#lip-message", has_text="Skipped").wait_for()
        self.assertEqual(page.locator("#lip-rows textarea").count(), 2)
        self.assertEqual(page.locator("#lip-rows textarea").first.input_value(), "Part one.")

        # Test Dub video... dialog submission.
        page.click("#lip-dub-open")
        page.locator("#lip-dub-dialog[open]").wait_for()
        page.route("**/api/video/lipread/dub", lambda route: route.fulfill(
            json={"jobs": [{"id": "dub1", "status": "done", "media_type": "video", "task_name": "Dub video", "prompt": "Part one.", "outputs": []}]}
        ))
        with page.expect_request("**/api/video/lipread/dub") as dub_req:
            page.click("#lip-dub-run")
        page.wait_for_function("!document.querySelector('#lip-dialog').open")
        payload = dub_req.value.post_data_json
        self.assertEqual(payload["model_type"], "voice_demo")
        self.assertEqual(len(payload["cues"]), 2)
        self.assertTrue(payload["attach_subtitles"])

        # Reopen draft from History card menu and test Send to Speech.
        if page.locator("#lightbox").is_visible():
            page.click('[data-close-dialog="lightbox"]')
        page.locator(".media-card", has_text=long_path.name).click(button="right")
        self.history_action("Lip Reading")
        page.locator("#lip-rows textarea").nth(1).wait_for()
        page.click("#lip-export summary")
        page.click("#lip-to-speech")
        page.wait_for_function("!document.querySelector('#lip-dialog').open")
        self.assertEqual(page.evaluate("state.mode"), "speech")
        self.assertEqual(page.input_value("#prompt-input"), "Part one.\nPart two.")
        self.assertFalse(self.errors)

    @patch("plugins.studio.lipread_jobs.readiness", return_value={
        "ready": True, "missing": [], "language": "English", "device": "CPU",
        "min_ms": 520, "max_ms": 600000, "chunk_ms": 16000,
        "modes": {
            "lip": {"label": "Lip motion only", "ready": True, "missing": [], "download_bytes": 0},
            "audio": {"label": "Audio only (Whisper)", "ready": True, "missing": [], "download_bytes": 0},
            "audiovisual": {"label": "Audio + Lips", "ready": True, "missing": [], "download_bytes": 0},
        },
        "languages": [{"code": "auto", "label": "Auto-detect"}, {"code": "en", "label": "English"}],
    })
    @patch("plugins.studio.lipread_jobs.worker")
    def test_lip_reading_phase5_timeline_and_editing(self, worker, readiness):
        page = self.page
        vid = Path(self.service.outputs_dir()) / "phase5.mp4"
        vid.write_bytes(encode_video([Image.new("RGB", (128, 72), "blue") for _ in range(36)],
                                     6, lambda: False).video)  # 6.0 s

        worker.return_value = {
            "result": {
                "start_ms": 0,
                "end_ms": 6000,
                "estimated_transcript": "First hello world. Second phrase here.",
                "cues": [
                    {
                        "start_ms": 200, "end_ms": 2600,
                        "estimated_transcript": "First hello world.",
                        "alternatives": [], "track": [], "face_coverage": 1.0,
                        "timing_source": "whisper_word",
                        "words": [
                            {"text": "First", "start_ms": 200, "end_ms": 900},
                            {"text": "hello", "start_ms": 950, "end_ms": 1700},
                            {"text": "world.", "start_ms": 1750, "end_ms": 2550},
                        ],
                    },
                    {
                        "start_ms": 3000, "end_ms": 5600,
                        "estimated_transcript": "Second phrase here.",
                        "alternatives": [], "track": [], "face_coverage": 1.0,
                        "timing_source": "whisper_word",
                        "words": [
                            {"text": "Second", "start_ms": 3000, "end_ms": 3800},
                            {"text": "phrase", "start_ms": 3850, "end_ms": 4700},
                            {"text": "here.", "start_ms": 4750, "end_ms": 5550},
                        ],
                    },
                ],
                "face_coverage": 1.0,
                "elapsed_s": 0.5,
            }
        }

        page.goto(page.url + "studio-dev/")
        page.locator(".media-card", has_text=vid.name).press("Enter")
        page.click("#lb-video-tools-menu .menu-trigger")
        page.click('#lb-video-tools-menu [data-video-action="lipread"]')
        page.locator("#lip-run:enabled").wait_for()
        # Narrow analysis selection so we can verify subtitle edits never mutate it.
        page.fill("#lip-in", "1.000")
        page.fill("#lip-out", "5.000")
        page.click("#lip-run")
        page.locator("#lip-rows textarea").nth(1).wait_for()
        self.assertEqual(page.locator("#lip-clips .lr-clip").count(), 2)
        self.assertIn("Timed", page.inner_text("#lip-rows .lr-timing >> nth=0"))

        # 1) Zoom in & horizontal scroll, then Fit.
        page.click("#lip-zoom-in")
        self.assertNotEqual(page.inner_text("#lip-zoom-level"), "1×")
        self.assertGreater(
            page.locator("#lip-lanes-inner").evaluate("el => el.getBoundingClientRect().width"),
            page.locator("#lip-lanes-scroll").evaluate("el => el.clientWidth"),
        )
        page.click("#lip-zoom-fit")
        self.assertEqual(page.inner_text("#lip-zoom-level"), "1×")

        # 2) Nudge first subtitle block right; neighbor bound clamps 0.200 + 0.500 -> 0.600 (3.000 - 2.400) without moving analysis range.
        clip0 = page.locator("#lip-clips .lr-clip").first
        clip0.click()
        self.assertEqual(clip0.get_attribute("aria-selected"), "true")
        clip0.press("Shift+ArrowRight")
        self.assertEqual(page.input_value("#lip-in"), "1.000")
        self.assertEqual(page.input_value("#lip-out"), "5.000")
        self.assertEqual(page.locator("#lip-rows input >> nth=0").input_value(), "0.600")

        # Undo restores 0.200, Redo re-applies 0.600, Undo restores 0.200.
        page.click("#lip-undo")
        self.assertEqual(page.locator("#lip-rows input >> nth=0").input_value(), "0.200")
        page.click("#lip-redo")
        self.assertEqual(page.locator("#lip-rows input >> nth=0").input_value(), "0.600")
        page.click("#lip-undo")
        self.assertEqual(page.locator("#lip-rows input >> nth=0").input_value(), "0.200")

        # Pointer drag on right resize handle groups multiple moves into one undo operation.
        handle_r = clip0.locator(".lr-clip-r")
        box = handle_r.bounding_box()
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        page.mouse.down()
        page.mouse.move(box["x"] - 30, box["y"] + box["height"] / 2, steps=5)
        page.mouse.up()
        resized_end = float(page.locator("#lip-rows input >> nth=1").input_value())
        self.assertLess(resized_end, 2.600)
        page.click("#lip-undo")
        self.assertEqual(page.locator("#lip-rows input >> nth=1").input_value(), "2.600")

        # 3) Split selected cue at text cursor (after "First"), then Merge next back.
        ta0 = page.locator("#lip-rows textarea").first
        ta0.click()
        page.evaluate("document.querySelector('#lip-rows textarea').setSelectionRange(5, 5)")
        ta0.dispatch_event("select")
        page.click("#lip-split")
        self.assertEqual(page.locator("#lip-rows textarea").count(), 3)
        self.assertEqual(page.locator("#lip-rows textarea").nth(0).input_value(), "First")
        self.assertEqual(page.locator("#lip-rows textarea").nth(1).input_value(), "hello world.")

        page.click("#lip-merge-prev")
        self.assertEqual(page.locator("#lip-rows textarea").count(), 2)
        self.assertEqual(page.locator("#lip-rows textarea").first.input_value(), "First hello world.")

        # 4) Delete second cue, Add a cue at playhead (0.000 -> wait: seek to 4.000 first), then Undo/export/dub.
        page.locator("#lip-clips .lr-clip").nth(1).click()
        page.click("#lip-delete")
        self.assertEqual(page.locator("#lip-rows textarea").count(), 1)
        page.evaluate("document.querySelector('#lip-video').currentTime = 3.5")
        page.click("#lip-add")
        self.assertEqual(page.locator("#lip-rows textarea").count(), 2)
        page.locator("#lip-rows textarea").nth(1).fill("Added phrase")

        # Verify SRT export + dubbing payload reflect edited cues.
        page.click("#lip-export summary")
        with page.expect_download() as dl:
            page.click("#lip-srt")
        srt_text = dl.value.path().read_text(encoding="utf8")
        self.assertIn("First hello world.", srt_text)
        self.assertIn("Added phrase", srt_text)

        page.click("#lip-dub-open")
        page.locator("#lip-dub-dialog[open]").wait_for()
        page.route("**/api/video/lipread/dub", lambda route: route.fulfill(
            json={"jobs": [{"id": "dub5", "status": "done", "media_type": "video", "task_name": "Dub video", "prompt": "First hello world.", "outputs": []}]}
        ))
        with page.expect_request("**/api/video/lipread/dub") as dub_req:
            page.click("#lip-dub-run")
        page.wait_for_function("!document.querySelector('#lip-dialog').open")
        dub_cues = dub_req.value.post_data_json["cues"]
        self.assertEqual(len(dub_cues), 2)
        self.assertEqual(dub_cues[1]["text"], "Added phrase")

        # Desktop & narrow layout overflow check.
        page.click('[data-close-dialog="lightbox"]') if page.locator("#lightbox").is_visible() else None
        page.locator(".media-card", has_text=vid.name).click(button="right")
        self.history_action("Lip Reading")
        page.locator("#lip-rows textarea").nth(1).wait_for()
        for width in (390, 1366):
            page.set_viewport_size({"width": width, "height": 800})
            self.assertTrue(page.locator("#lip-dialog .lr-body").evaluate("d=>d.scrollWidth<=d.clientWidth"))
        self.assertFalse(self.errors)

    @patch("plugins.studio.lipread_jobs.readiness")
    @patch("plugins.studio.lipread_jobs.worker")
    def test_lip_reading_refresh_id_collision_stale_words_and_dub_limits(self, worker, readiness):
        from threading import Event
        page = self.page
        vid = Path(self.service.outputs_dir()) / "refresh_bug.mp4"
        vid.write_bytes(encode_video([Image.new("RGB", (128, 72), "navy") for _ in range(36)],
                                     6, lambda: False).video)

        max_dub = 600

        def get_status():
            return {
                "ready": True, "missing": [], "language": "English", "device": "CPU",
                "min_ms": 520, "max_ms": 600000, "chunk_ms": 16000, "max_dub_cues": max_dub,
                "modes": {
                    "lip": {"label": "Lip motion only", "ready": True, "missing": [], "download_bytes": 0},
                    "audio": {"label": "Audio only (Whisper)", "ready": True, "missing": [], "download_bytes": 0},
                    "audiovisual": {"label": "Audio with face tracking", "ready": True, "missing": [], "download_bytes": 0},
                },
                "languages": [{"code": "auto", "label": "Auto-detect"}, {"code": "en", "label": "English"}],
            }

        readiness.side_effect = get_status
        worker.return_value = {
            "result": {
                "start_ms": 0, "end_ms": 6000,
                "estimated_transcript": "Alpha beta gamma. Second subtitle.",
                "cues": [
                    {
                        "start_ms": 0, "end_ms": 2800,
                        "estimated_transcript": "Alpha beta gamma.",
                        "alternatives": [], "track": [], "face_coverage": 1.0,
                        "timing_source": "whisper_word",
                        "words": [
                            {"text": "Alpha", "start_ms": 0, "end_ms": 400},
                            {"text": "beta", "start_ms": 420, "end_ms": 900},
                            {"text": "gamma.", "start_ms": 950, "end_ms": 2750},
                        ],
                    },
                    {
                        "start_ms": 3000, "end_ms": 5800,
                        "estimated_transcript": "Second subtitle.",
                        "alternatives": [], "track": [], "face_coverage": 1.0,
                        "timing_source": "whisper_word",
                        "words": [
                            {"text": "Second", "start_ms": 3000, "end_ms": 4300},
                            {"text": "subtitle.", "start_ms": 4350, "end_ms": 5750},
                        ],
                    },
                ],
                "face_coverage": 1.0, "elapsed_s": 0.4,
            }
        }

        # Finding 1 exact reproducer: generate 2 subtitles -> refresh browser -> reopen -> split 1st -> delete newly selected -> 2 remain.
        page.goto(page.url + "studio-dev/")
        page.locator(".media-card", has_text=vid.name).press("Enter")
        page.click("#lb-video-tools-menu .menu-trigger")
        page.click('#lb-video-tools-menu [data-video-action="lipread"]')
        page.locator("#lip-run:enabled").wait_for()
        page.click("#lip-run")
        page.locator("#lip-rows textarea").nth(1).wait_for()
        page.click("#lip-export summary")
        with page.expect_download():
            page.click("#lip-txt")  # Clear dirty flag before reload.

        page.reload()
        page.wait_for_function("window.state?.schemas.has('demo') && document.querySelectorAll('.media-card').length >= 1")
        page.locator(".media-card", has_text=vid.name).click(button="right")
        self.history_action("Lip Reading")
        page.locator("#lip-rows textarea").nth(1).wait_for()

        page.click("#lip-split")
        self.assertEqual(page.locator("#lip-rows textarea").count(), 3)
        page.click("#lip-delete")
        self.assertEqual(page.locator("#lip-rows textarea").count(), 2)
        self.assertEqual(page.locator("#lip-rows textarea").nth(0).input_value(), "Alpha beta")
        self.assertEqual(page.locator("#lip-rows textarea").nth(1).input_value(), "Second subtitle.")

        # Undo restores the split second half cleanly; then Undo again restores pre-split 2 cues.
        page.click("#lip-undo")
        self.assertEqual(page.locator("#lip-rows textarea").count(), 3)
        page.click("#lip-undo")
        self.assertEqual(page.locator("#lip-rows textarea").count(), 2)
        self.assertEqual(page.locator("#lip-rows textarea").nth(0).input_value(), "Alpha beta gamma.")
        self.assertEqual(page.inner_text("#lip-rows .lr-timing >> nth=0"), "Timed")

        # Finding 4: changing text to same word count invalidates stale word timestamps & updates badge immediately.
        ta0 = page.locator("#lip-rows textarea").first
        ta0.fill("One two three.")
        self.assertEqual(page.inner_text("#lip-rows .lr-timing >> nth=0"), "Edited")
        ta0.blur()
        # Because stale word timestamps (which ended word 2 at 900ms) were cleared, midpoint proportional split (~1400ms) is used!
        page.evaluate("const t = document.querySelector('#lip-rows textarea'); t.focus(); t.setSelectionRange(7, 7); t.dispatchEvent(new Event('select'));")
        page.click("#lip-split")
        self.assertEqual(page.locator("#lip-rows textarea").count(), 3)
        self.assertGreater(float(page.locator("#lip-rows input >> nth=1").input_value()), 1.0)
        page.click("#lip-undo")  # back to 2 cues ("One two three." Edited)
        page.click("#lip-undo")  # back to original "Alpha beta gamma." Timed
        self.assertEqual(page.locator("#lip-rows textarea").nth(0).input_value(), "Alpha beta gamma.")
        self.assertEqual(page.inner_text("#lip-rows .lr-timing >> nth=0"), "Timed")

        # Finding 5: Dubbing count display & over-limit validation without truncating.
        page.click("#lip-dub-open")
        page.locator("#lip-dub-dialog[open]").wait_for()
        self.assertEqual(page.inner_text("#lip-dub-count"), "2 / 600 subtitles")
        self.assertFalse(page.is_disabled("#lip-dub-run"))
        page.click("#lip-dub-cancel")

        max_dub = 1
        page.once("dialog", lambda d: d.accept())
        page.click("#lip-close")
        page.wait_for_function("!document.querySelector('#lip-dialog').open")
        page.locator(".media-card", has_text=vid.name).click(button="right")
        self.history_action("Lip Reading")
        page.locator("#lip-run:enabled").wait_for()
        page.click("#lip-dub-open")
        page.locator("#lip-dub-dialog[open]").wait_for()
        self.assertEqual(page.inner_text("#lip-dub-count"), "2 / 1 subtitles")
        self.assertTrue(page.is_disabled("#lip-dub-run"))
        self.assertIn("at most 1", page.inner_text("#lip-dub-msg"))
        page.click("#lip-dub-cancel")
        max_dub = 600

        # Finding 8: Shortcuts ignored while analysis job is running.
        hold, entered = Event(), Event()
        def block(spec, update, cancel):
            update({"stage": "Tracking face"})
            entered.set()
            hold.wait(5)
            return worker.return_value
        worker.side_effect = block
        page.once("dialog", lambda d: d.accept())
        page.click("#lip-run")
        self.assertTrue(entered.wait(5))
        page.locator("#lip-dialog").press("s")
        self.assertEqual(page.locator("#lip-rows textarea").count(), 2)
        page.click("#lip-cancel")
        hold.set()
        page.wait_for_function("document.querySelector('#lip-cancel').hidden")
        self.assertFalse(self.errors)

    @patch("plugins.studio.lipread_jobs.readiness", return_value={
        "ready": True, "missing": [], "language": "English", "device": "CPU",
        "min_ms": 520, "max_ms": 600000, "chunk_ms": 16000, "max_dub_cues": 600,
        "modes": {
            "lip": {"label": "Lip motion only", "ready": True, "missing": [], "download_bytes": 0},
            "audio": {"label": "Audio only (Whisper)", "ready": True, "missing": [], "download_bytes": 0},
            "audiovisual": {"label": "Audio + Lips", "ready": True, "missing": [], "download_bytes": 0},
        },
        "languages": [{"code": "auto", "label": "Auto-detect"}, {"code": "en", "label": "English"}],
    })
    @patch("plugins.studio.lipread_jobs.worker")
    def test_lip_reading_reorder_selection_and_keyboard_focus(self, worker, readiness):
        page = self.page
        vid = Path(self.service.outputs_dir()) / "phase5_reorder_focus.mp4"
        vid.write_bytes(encode_video([Image.new("RGB", (128, 72), "purple") for _ in range(36)],
                                     6, lambda: False).video)  # 6.000 s

        worker.return_value = {
            "result": {
                "start_ms": 0, "end_ms": 6000,
                "estimated_transcript": "First hello world. Second phrase here.",
                "cues": [
                    {
                        "start_ms": 200, "end_ms": 2600,
                        "estimated_transcript": "First hello world.",
                        "alternatives": [], "track": [], "face_coverage": 1.0,
                        "timing_source": "whisper_word",
                        "words": [
                            {"text": "First", "start_ms": 200, "end_ms": 900},
                            {"text": "hello", "start_ms": 950, "end_ms": 1700},
                            {"text": "world.", "start_ms": 1750, "end_ms": 2550},
                        ],
                    },
                    {
                        "start_ms": 3000, "end_ms": 5600,
                        "estimated_transcript": "Second phrase here.",
                        "alternatives": [], "track": [], "face_coverage": 1.0,
                        "timing_source": "whisper_word",
                        "words": [
                            {"text": "Second", "start_ms": 3000, "end_ms": 3800},
                            {"text": "phrase", "start_ms": 3850, "end_ms": 4700},
                            {"text": "here.", "start_ms": 4750, "end_ms": 5550},
                        ],
                    },
                ],
                "face_coverage": 1.0, "elapsed_s": 0.4,
            }
        }

        page.goto(page.url + "studio-dev/")
        page.locator(".media-card", has_text=vid.name).press("Enter")
        page.click("#lb-video-tools-menu .menu-trigger")
        page.click('#lb-video-tools-menu [data-video-action="lipread"]')
        page.locator("#lip-run:enabled").wait_for()
        page.fill("#lip-in", "1.000")
        page.fill("#lip-out", "5.000")
        page.click("#lip-run")
        page.locator("#lip-rows textarea").nth(1).wait_for()

        # BUG 2 reproduction: focus clip once, use page.keyboard.press() repeatedly without refocusing.
        clip0 = page.locator("#lip-clips .lr-clip").first
        cue0_id = clip0.get_attribute("data-cue-id")
        self.assertTrue(cue0_id)
        clip0.focus()
        self.assertEqual(page.evaluate("document.activeElement?.dataset?.cueId"), cue0_id)

        page.keyboard.press("ArrowRight")
        self.assertEqual(page.locator("#lip-rows input >> nth=0").input_value(), "0.240")
        self.assertEqual(page.evaluate("document.activeElement?.dataset?.cueId"), cue0_id)
        self.assertEqual(page.inner_text("#lip-rows .lr-timing >> nth=0"), "Edited")

        page.keyboard.press("ArrowRight")
        self.assertEqual(page.locator("#lip-rows input >> nth=0").input_value(), "0.280")
        self.assertEqual(page.evaluate("document.activeElement?.dataset?.cueId"), cue0_id)

        # Shift+ArrowRight (+500ms, clamped by 3.000 neighbor -> 0.600) + Alt modifiers for end.
        page.keyboard.press("Shift+ArrowRight")
        self.assertEqual(page.locator("#lip-rows input >> nth=0").input_value(), "0.600")
        self.assertEqual(page.locator("#lip-rows input >> nth=1").input_value(), "3.000")
        self.assertEqual(page.evaluate("document.activeElement?.dataset?.cueId"), cue0_id)

        page.keyboard.press("Alt+ArrowLeft")
        self.assertEqual(page.locator("#lip-rows input >> nth=1").input_value(), "2.960")
        self.assertEqual(page.evaluate("document.activeElement?.dataset?.cueId"), cue0_id)

        page.keyboard.press("Alt+Shift+ArrowLeft")
        self.assertEqual(page.locator("#lip-rows input >> nth=1").input_value(), "2.460")
        self.assertEqual(page.evaluate("document.activeElement?.dataset?.cueId"), cue0_id)

        # Zoom in and scroll horizontally, focus clip once, then repeated keyboard presses keep zoom, scroll, and focus.
        page.click("#lip-zoom-in")
        page.click("#lip-zoom-in")
        page.evaluate("document.querySelector('#lip-lanes-scroll').scrollLeft = 40")
        zoom_before = page.inner_text("#lip-zoom-level")
        scroll_before = page.evaluate("document.querySelector('#lip-lanes-scroll').scrollLeft")
        clip0.focus()
        page.keyboard.press("ArrowLeft")
        self.assertEqual(page.locator("#lip-rows input >> nth=0").input_value(), "0.560")
        self.assertEqual(page.evaluate("document.activeElement?.dataset?.cueId"), cue0_id)
        page.keyboard.press("ArrowLeft")
        self.assertEqual(page.locator("#lip-rows input >> nth=0").input_value(), "0.520")
        self.assertEqual(page.inner_text("#lip-zoom-level"), zoom_before)
        self.assertEqual(page.evaluate("document.querySelector('#lip-lanes-scroll').scrollLeft"), scroll_before)
        self.assertEqual(page.evaluate("document.activeElement?.dataset?.cueId"), cue0_id)

        # Space toggles/plays the focused subtitle, Undo/Redo restore 0.200–2.600 with focus preserved.
        page.keyboard.press(" ")
        self.assertFalse(page.evaluate("document.querySelector('#lip-video').paused"))
        page.evaluate("document.querySelector('#lip-video').pause()")
        for _ in range(7):
            page.keyboard.press("Control+z")
        self.assertEqual(page.locator("#lip-rows input >> nth=0").input_value(), "0.200")
        self.assertEqual(page.locator("#lip-rows input >> nth=1").input_value(), "2.600")
        self.assertEqual(page.evaluate("document.activeElement?.dataset?.cueId"), cue0_id)
        self.assertEqual(page.inner_text("#lip-rows .lr-timing >> nth=0"), "Timed")
        page.keyboard.press("Control+y")
        self.assertEqual(page.locator("#lip-rows input >> nth=0").input_value(), "0.240")
        self.assertEqual(page.evaluate("document.activeElement?.dataset?.cueId"), cue0_id)
        page.keyboard.press("Control+z")
        self.assertEqual(page.locator("#lip-rows input >> nth=0").input_value(), "0.200")
        self.assertEqual(page.input_value("#lip-in"), "1.000")
        self.assertEqual(page.input_value("#lip-out"), "5.000")
        page.click("#lip-zoom-fit")

        # BUG 1 reproduction: edit first cue to 5.650–6.000 (after second cue 3.000–5.600).
        start0 = page.locator("#lip-rows article").nth(0).locator("input").nth(0)
        start0.click()
        start0.fill("5.650")
        # Incomplete pair (5.650 > 2.600) flags invalid without reordering #lip-rows yet.
        self.assertEqual(start0.get_attribute("aria-invalid"), "true")
        self.assertEqual(page.locator("#lip-rows textarea").nth(0).input_value(), "First hello world.")

        # Tab stays inside the same cue's end input; filling 6.000 makes the pair valid.
        page.keyboard.press("Tab")
        self.assertEqual(page.evaluate("document.activeElement?.getAttribute('aria-label')"), "Cue end seconds")
        page.keyboard.type("6.000")

        # Click the first chronological subtitle block on timeline ("Second phrase here.").
        first_clip = page.locator("#lip-clips .lr-clip").first
        self.assertIn("Second phrase here.", first_clip.inner_text())
        first_clip.click()

        # Both timeline AND transcript must highlight "Second phrase here." and be in chronological order.
        self.assertEqual(page.locator("#lip-rows textarea").nth(0).input_value(), "Second phrase here.")
        self.assertEqual(page.locator("#lip-rows textarea").nth(1).input_value(), "First hello world.")
        self.assertEqual(page.locator("#lip-clips .lr-clip[aria-selected='true']").count(), 1)
        self.assertIn("Second phrase here.", page.locator("#lip-clips .lr-clip[aria-selected='true']").inner_text())
        self.assertEqual(page.locator("#lip-rows article.lr-selected").count(), 1)
        self.assertEqual(page.locator("#lip-rows article.lr-selected textarea").input_value(), "Second phrase here.")
        self.assertEqual(
            page.locator("#lip-clips .lr-clip[aria-selected='true']").get_attribute("data-cue-id"),
            page.locator("#lip-rows article.lr-selected").get_attribute("data-cue-id"),
        )

        # Pressing Delete removes "Second phrase here.", leaving "First hello world." (5.650–6.000).
        page.click("#lip-delete")
        self.assertEqual(page.locator("#lip-rows textarea").count(), 1)
        self.assertEqual(page.locator("#lip-rows textarea").first.input_value(), "First hello world.")
        self.assertEqual(page.locator("#lip-rows input >> nth=0").input_value(), "5.650")
        self.assertEqual(page.locator("#lip-rows input >> nth=1").input_value(), "6.000")

        # Undo restores both in chronological order; Redo deletes Second again; Undo restores both.
        page.click("#lip-undo")
        self.assertEqual(page.locator("#lip-rows textarea").count(), 2)
        self.assertEqual(page.locator("#lip-rows textarea").nth(0).input_value(), "Second phrase here.")
        self.assertEqual(page.locator("#lip-rows textarea").nth(1).input_value(), "First hello world.")
        page.click("#lip-redo")
        self.assertEqual(page.locator("#lip-rows textarea").count(), 1)
        page.click("#lip-undo")
        self.assertEqual(page.locator("#lip-rows textarea").count(), 2)

        # Invalid overlap recovery: typing overlapping end time on row 0 reverts on blur.
        end_row0 = page.locator("#lip-rows article").nth(0).locator("input").nth(1)
        end_row0.click()
        end_row0.fill("5.800")
        self.assertEqual(end_row0.get_attribute("aria-invalid"), "true")
        end_row0.blur()
        self.assertEqual(end_row0.input_value(), "5.600")
        self.assertIn("reverted", page.inner_text("#lip-message").lower())

        # Playback highlighting matches exact IDs after reordering.
        page.evaluate("const v = document.querySelector('#lip-video'); v.currentTime = 3.5; v.dispatchEvent(new Event('timeupdate'));")
        self.assertEqual(page.locator("#lip-rows article.lr-current textarea").input_value(), "Second phrase here.")
        page.evaluate("const v = document.querySelector('#lip-video'); v.currentTime = 5.8; v.dispatchEvent(new Event('timeupdate'));")
        self.assertEqual(page.locator("#lip-rows article.lr-current textarea").input_value(), "First hello world.")

        # Chronological TXT export, SRT export, Send to Speech, and Dubbing payload after reordering.
        for kind, expected in (
            ("txt", "Second phrase here.\nFirst hello world.\n"),
            ("srt", "1\n00:00:03,000 --> 00:00:05,600\nSecond phrase here.\n\n2\n00:00:05,650 --> 00:00:06,000\nFirst hello world.\n"),
        ):
            page.click("#lip-export summary")
            with page.expect_download() as dl:
                page.click("#lip-" + kind)
            self.assertEqual(dl.value.path().read_text(encoding="utf8"), expected)

        page.click("#lip-dub-open")
        page.locator("#lip-dub-dialog[open]").wait_for()
        page.route("**/api/video/lipread/dub", lambda route: route.fulfill(
            json={"jobs": [{"id": "dub-reordered", "status": "done", "media_type": "video", "task_name": "Dub video", "prompt": "Second phrase here.", "outputs": []}]}
        ))
        with page.expect_request("**/api/video/lipread/dub") as dub_req:
            page.click("#lip-dub-run")
        page.wait_for_function("!document.querySelector('#lip-dialog').open")
        dub_cues = dub_req.value.post_data_json["cues"]
        self.assertEqual([c["text"] for c in dub_cues], ["Second phrase here.", "First hello world."])
        self.assertEqual(dub_cues[0]["start_ms"], 3000)
        self.assertEqual(dub_cues[1]["start_ms"], 5650)

        # Verify Send to Speech and sessionStorage draft restoration + themes/widths.
        page.reload()
        page.wait_for_function("window.state?.schemas.has('demo') && document.querySelectorAll('.media-card').length >= 1")
        page.locator(".media-card", has_text=vid.name).click(button="right")
        self.history_action("Lip Reading")
        page.locator("#lip-rows textarea").nth(1).wait_for()
        self.assertEqual(page.locator("#lip-rows textarea").nth(0).input_value(), "Second phrase here.")
        self.assertEqual(page.locator("#lip-rows textarea").nth(1).input_value(), "First hello world.")
        self.assertEqual(page.input_value("#lip-in"), "1.000")
        self.assertEqual(page.input_value("#lip-out"), "5.000")
        for theme in ("light", "dark"):
            page.evaluate(f"document.documentElement.dataset.theme = '{theme}'")
            for width in (390, 1366):
                page.set_viewport_size({"width": width, "height": 800})
                self.assertTrue(page.locator("#lip-dialog .lr-body").evaluate("d=>d.scrollWidth<=d.clientWidth"))
        # Accurate subtitle selection & delete even when two cues have duplicate transcript text.
        page.locator("#lip-rows textarea").nth(0).fill("Same text")
        page.locator("#lip-rows textarea").nth(1).fill("Same text")
        page.locator("#lip-clips .lr-clip").nth(1).click()
        clip1_id = page.locator("#lip-clips .lr-clip").nth(1).get_attribute("data-cue-id")
        self.assertEqual(page.locator("#lip-rows article.lr-selected").get_attribute("data-cue-id"), clip1_id)
        page.click("#lip-delete")
        self.assertEqual(page.locator("#lip-rows textarea").count(), 1)
        self.assertEqual(float(page.locator("#lip-rows input >> nth=0").input_value()), 3.000)
        page.click("#lip-undo")  # restore deleted 2nd duplicate
        page.click("#lip-undo")  # restore First hello world.
        page.click("#lip-undo")  # restore Second phrase here.

        page.click("#lip-export summary")
        page.click("#lip-to-speech")
        page.wait_for_function("!document.querySelector('#lip-dialog').open")
        self.assertEqual(page.input_value("#prompt-input"), "Second phrase here.\nFirst hello world.")
        self.assertFalse(self.errors)

    @patch("plugins.studio.lipread_jobs.readiness", return_value={
        "ready": True, "missing": [], "language": "English", "device": "CPU",
        "min_ms": 520, "max_ms": 600000, "chunk_ms": 16000, "max_dub_cues": 600,
        "modes": {
            "lip": {"label": "Lip motion only", "ready": True, "missing": [], "download_bytes": 0},
            "audio": {"label": "Audio only (Whisper)", "ready": True, "missing": [], "download_bytes": 0},
            "audiovisual": {"label": "Audio + Lips", "ready": True, "missing": [], "download_bytes": 0},
        },
        "languages": [{"code": "auto", "label": "Auto-detect"}, {"code": "en", "label": "English"}],
    })
    @patch("plugins.studio.lipread_jobs.worker")
    def test_lip_reading_transactional_timestamp_and_blur_first_click(self, worker, readiness):
        page = self.page
        vid = Path(self.service.outputs_dir()) / "txn_blur_clip.mp4"
        vid.write_bytes(encode_video([Image.new("RGB", (128, 72), "teal") for _ in range(36)],
                                     6, lambda: False).video)  # 6.000 s

        worker.return_value = {
            "result": {
                "start_ms": 0, "end_ms": 6000,
                "estimated_transcript": "Alpha beta gamma. Second cue.",
                "cues": [
                    {
                        "start_ms": 200, "end_ms": 2600,
                        "estimated_transcript": "Alpha beta gamma.",
                        "alternatives": [], "track": [], "face_coverage": 1.0,
                        "timing_source": "whisper_word",
                        "words": [
                            {"text": "Alpha", "start_ms": 200, "end_ms": 400},
                            {"text": "beta", "start_ms": 420, "end_ms": 900},
                            {"text": "gamma.", "start_ms": 950, "end_ms": 2550},
                        ],
                    },
                    {
                        "start_ms": 3000, "end_ms": 5600,
                        "estimated_transcript": "Second cue.",
                        "alternatives": [], "track": [], "face_coverage": 1.0,
                        "timing_source": "whisper_word",
                        "words": [
                            {"text": "Second", "start_ms": 3000, "end_ms": 4100},
                            {"text": "cue.", "start_ms": 4150, "end_ms": 5550},
                        ],
                    },
                ],
                "face_coverage": 1.0, "elapsed_s": 0.4,
            }
        }

        page.goto(page.url + "studio-dev/")
        page.locator(".media-card", has_text=vid.name).press("Enter")
        page.click("#lb-video-tools-menu .menu-trigger")
        page.click('#lb-video-tools-menu [data-video-action="lipread"]')
        page.locator("#lip-run:enabled").wait_for()
        page.click("#lip-run")
        page.locator("#lip-rows textarea").nth(1).wait_for()

        # Export TXT once so dirty starts false before transactional timestamp checks.
        page.click("#lip-export summary")
        with page.expect_download():
            page.click("#lip-txt")

        # 1A) Transactional rollback on invalid timestamp after intermediate valid keystroke.
        end0 = page.locator("#lip-rows article").nth(0).locator("input").nth(1)
        end0.click()
        page.keyboard.press("Control+a")
        page.keyboard.type("1.800")  # Intermediate valid value -> badge becomes Edited.
        self.assertEqual(page.inner_text("#lip-rows .lr-timing >> nth=0"), "Edited")
        page.keyboard.press("Control+a")
        page.keyboard.type("5.800")  # Now invalid (overlaps cue 2: 3.000..5.600).
        self.assertEqual(end0.get_attribute("aria-invalid"), "true")
        end0.blur()

        # Must restore complete original 2.600, Timed badge, and original word timestamps (not 1.800 / Edited), with no extra undo entry.
        self.assertEqual(end0.input_value(), "2.600")
        self.assertEqual(page.inner_text("#lip-rows .lr-timing >> nth=0"), "Timed")
        page.click("#lip-undo")
        self.assertEqual(page.locator("#lip-rows textarea").count(), 0)
        page.click("#lip-redo")
        page.locator("#lip-rows textarea").nth(1).wait_for()
        # Verify restored word timestamps drive split boundary (~0.925 <= 1.0s rather than 1.4s midpoint).
        page.evaluate("const t = document.querySelector('#lip-rows textarea'); t.focus(); t.setSelectionRange(10, 10); t.dispatchEvent(new Event('select'));")
        page.click("#lip-split")
        self.assertEqual(page.locator("#lip-rows textarea").count(), 3)
        self.assertLessEqual(float(page.locator("#lip-rows article").nth(0).locator("input").nth(1).input_value()), 1.0)
        page.click("#lip-undo")
        self.assertEqual(page.locator("#lip-rows textarea").count(), 2)
        self.assertEqual(page.inner_text("#lip-rows .lr-timing >> nth=0"), "Timed")

        # 1B) Escape after intermediate valid keystrokes restores original value, badge, and words.
        end0 = page.locator("#lip-rows article").nth(0).locator("input").nth(1)
        end0.click()
        page.keyboard.press("Control+a")
        page.keyboard.type("1.900")
        self.assertEqual(page.inner_text("#lip-rows .lr-timing >> nth=0"), "Edited")
        page.keyboard.press("Escape")
        self.assertEqual(end0.input_value(), "2.600")
        self.assertEqual(page.inner_text("#lip-rows .lr-timing >> nth=0"), "Timed")
        end0.blur()
        self.assertEqual(end0.input_value(), "2.600")
        self.assertEqual(page.inner_text("#lip-rows .lr-timing >> nth=0"), "Timed")
        page.click("#lip-undo")
        self.assertEqual(page.locator("#lip-rows textarea").count(), 0)
        page.click("#lip-redo")
        page.locator("#lip-rows textarea").nth(1).wait_for()
        end0 = page.locator("#lip-rows article").nth(0).locator("input").nth(1)

        # 2A) First click on Play cue button of cue 2 during cue 1 timestamp blur preserves DOM & executes Play.
        page.evaluate("""() => {
            const rows = document.querySelectorAll('#lip-rows article');
            window._row0Ref = rows[0];
            window._row1Ref = rows[1];
        }""")
        end0.click()
        page.keyboard.press("Control+a")
        page.keyboard.type("2.200")
        page.locator("#lip-rows article").nth(1).get_by_label("Play cue").click()
        self.assertFalse(page.evaluate("document.querySelector('#lip-video').paused"))
        self.assertGreaterEqual(page.evaluate("document.querySelector('#lip-video').currentTime"), 2.9)
        self.assertEqual(page.locator("#lip-rows article").nth(0).locator("input").nth(1).input_value(), "2.200")
        self.assertTrue(page.evaluate("document.querySelectorAll('#lip-rows article')[1] === window._row1Ref"))
        page.evaluate("document.querySelector('#lip-video').pause()")

        # 2B) Sequential reordering edit (5.650-6.000) + immediate first click on cue 2 Remove button!
        start0 = page.locator("#lip-rows article").nth(0).locator("input").nth(0)
        start0.click()
        page.keyboard.press("Control+a")
        page.keyboard.type("5.650")
        page.keyboard.press("Tab")
        page.keyboard.type("6.000")
        page.once("dialog", lambda d: d.accept())
        page.locator("#lip-rows article").nth(1).get_by_label("Remove cue").click()
        self.assertEqual(page.locator("#lip-rows textarea").count(), 1)
        self.assertEqual(page.locator("#lip-rows textarea").first.input_value(), "Alpha beta gamma.")
        self.assertEqual(page.locator("#lip-rows input >> nth=0").input_value(), "5.650")
        self.assertEqual(page.locator("#lip-rows input >> nth=1").input_value(), "6.000")

        # Undo removal -> restores both in chronological order [Second cue. (3.0..5.6), Alpha beta gamma. (5.65..6.0)].
        page.click("#lip-undo")
        self.assertEqual(page.locator("#lip-rows textarea").count(), 2)
        self.assertEqual(page.locator("#lip-rows textarea").nth(0).input_value(), "Second cue.")
        self.assertEqual(page.locator("#lip-rows textarea").nth(1).input_value(), "Alpha beta gamma.")

        # 2C) Reorder cue 0 back before cue 1, blur via Enter -> moves existing DOM node without recreating row 1!
        page.evaluate("""() => {
            const rows = document.querySelectorAll('#lip-rows article');
            window._alphaRef = rows[1];
            window._secondRef = rows[0];
        }""")
        alpha_start = page.locator("#lip-rows article").nth(1).locator("input").nth(0)
        alpha_start.click()
        page.keyboard.press("Control+a")
        page.keyboard.type("0.400")
        page.keyboard.press("Tab")
        page.keyboard.type("2.200")
        page.keyboard.press("Enter")
        self.assertEqual(page.locator("#lip-rows textarea").nth(0).input_value(), "Alpha beta gamma.")
        self.assertTrue(page.evaluate("document.querySelectorAll('#lip-rows article')[0] === window._alphaRef"))
        self.assertTrue(page.evaluate("document.querySelectorAll('#lip-rows article')[1] === window._secondRef"))

        # 2D) Edit cue 0 start -> immediate click on cue 1 textarea + type works on first click.
        page.locator("#lip-rows article").nth(0).locator("input").nth(0).click()
        page.keyboard.press("Control+a")
        page.keyboard.type("0.350")
        page.locator("#lip-rows article").nth(1).locator("textarea").click()
        page.keyboard.press("End")
        page.keyboard.type(" Edited!")
        self.assertEqual(page.locator("#lip-rows textarea").nth(0).input_value(), "Alpha beta gamma.")
        self.assertEqual(page.locator("#lip-rows textarea").nth(1).input_value(), "Second cue. Edited!")
        self.assertEqual(page.locator("#lip-rows article").nth(0).locator("input").nth(0).input_value(), "0.350")
        self.assertFalse(self.errors)

    @patch("plugins.studio.lipread_jobs.readiness", return_value={
        "ready": True, "missing": [], "language": "English", "device": "CPU",
        "min_ms": 520, "max_ms": 600000, "chunk_ms": 16000, "max_dub_cues": 600,
        "modes": {
            "lip": {"label": "Lip motion only", "ready": True, "missing": [], "download_bytes": 0},
            "audio": {"label": "Audio only (Whisper)", "ready": True, "missing": [], "download_bytes": 0},
            "audiovisual": {"label": "Audio with face tracking", "ready": True, "missing": [], "download_bytes": 0},
        },
        "languages": [{"code": "auto", "label": "Auto-detect"}, {"code": "en", "label": "English"}],
    })
    @patch("plugins.studio.lipread_jobs.worker")
    def test_lip_reading_phase7a_multi_speaker_and_dubbing(self, worker, _readiness):
        import io
        import json
        import threading
        import wave
        import numpy as np

        page = self.page
        vid = Path(self.service.outputs_dir()) / "duo.mp4"
        vid.write_bytes(encode_video([Image.new("RGB", (160, 96), "navy") for _ in range(48)], 8, lambda: False).video)

        def make_wav_bytes():
            buf = io.BytesIO()
            with wave.open(buf, "wb") as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(16000)
                wav.writeframes((np.zeros(8000, dtype=np.int16)).tobytes())
            return buf.getvalue()

        calls = []
        alice_gate = threading.Event()
        alice_started = threading.Event()
        fail_next_call = {"flag": False}

        def fake_worker(spec, update, cancel):
            if spec.get("preview"):
                return {"boxes": [[0.1, 0.2, 0.2, 0.3], [0.65, 0.2, 0.2, 0.3]]}
            calls.append(dict(spec))
            mode = spec.get("mode", "lip")
            if spec.get("pause_for_switch"):
                alice_started.set()
                alice_gate.wait(5)
            # Detect Alice vs Bob via anchor box x position or explicit trigger
            box_x = ((spec.get("speaker") or {}).get("box") or [0.5])[0]
            if box_x < 0.4:
                if len(calls) == 1:
                    alice_started.set()
                    alice_gate.wait(5)
                if fail_next_call["flag"]:
                    fail_next_call["flag"] = False
                    raise RuntimeError("Face tracking lost in section")
                return {
                    "result": {
                        "start_ms": spec["start_ms"],
                        "end_ms": spec["end_ms"],
                        "mode": mode,
                        "cues": [
                            {
                                "start_ms": spec["start_ms"],
                                "end_ms": min(spec["end_ms"], spec["start_ms"] + 2200),
                                "estimated_transcript": "Alice greets first",
                                "timing_source": "visual_estimated",
                                "track": [[0.1, 0.2, 0.2, 0.3]] * 30,
                            },
                            {
                                "start_ms": spec["start_ms"] + 2400,
                                "end_ms": spec["end_ms"],
                                "estimated_transcript": "Alice continues speaking",
                                "timing_source": "visual_estimated",
                                "track": [[0.12, 0.2, 0.2, 0.3]] * 30,
                            },
                        ] if spec["end_ms"] - spec["start_ms"] >= 4500 else [{
                            "start_ms": spec["start_ms"],
                            "end_ms": spec["end_ms"],
                            "estimated_transcript": "Alice updated range",
                            "timing_source": "visual_estimated",
                        }],
                        "elapsed_s": 0.1,
                    }
                }
            if fail_next_call["flag"]:
                fail_next_call["flag"] = False
                raise RuntimeError("Simulated Bob failure")
            if mode == "audio":
                return {
                    "result": {
                        "start_ms": spec["start_ms"],
                        "end_ms": spec["end_ms"],
                        "mode": "audio",
                        "cues": [{
                            "start_ms": 500,
                            "end_ms": 2000,
                            "estimated_transcript": "Audio unassigned line",
                            "timing_source": "whisper_word",
                        }],
                        "elapsed_s": 0.1,
                    }
                }
            return {
                "result": {
                    "start_ms": spec["start_ms"],
                    "end_ms": spec["end_ms"],
                    "mode": mode,
                    "cues": [{
                        "start_ms": 1000,
                        "end_ms": 3400,
                        "estimated_transcript": "Bob overlaps Alice",
                        "timing_source": "visual_estimated",
                        "track": [[0.65, 0.2, 0.2, 0.3]] * 40,
                    }],
                    "elapsed_s": 0.1,
                }
            }

        worker.side_effect = fake_worker

        with patch("plugins.studio.service.inspect_video", return_value={
            "video": {"duration": "6.0"},
            "audio": [{"codec_type": "audio"}],
            "display_size": [160, 96],
        }):
            page.goto(page.url + "studio-dev/")
            # 1) Legacy draft migration on reload: inject old draft without speakers array.
            page.evaluate("""(name) => {
                const key = location.pathname + ':lip-drafts-v1';
                const card = [...document.querySelectorAll('.media-card')].find(c => c.textContent.includes(name));
                // Will test real reload migration after opening once to get exact source revision.
                window._legacyKey = key;
            }""", vid.name)
            page.locator(".media-card", has_text=vid.name).press("Enter")
            page.click("#lb-video-tools-menu .menu-trigger")
            page.click('#lb-video-tools-menu [data-video-action="lipread"]')
            page.locator("#lip-run:enabled").wait_for()
            page.evaluate("""() => {
                const arr = JSON.parse(sessionStorage.getItem(window._legacyKey) || '[]');
                arr[0] = {
                    name: arr[0].name,
                    source: arr[0].source,
                    speaker: {at_ms: 400, box: [0.1, 0.2, 0.2, 0.3]},
                    rows: [{id: 'c1', start_ms: 200, end_ms: 1500, text: 'Legacy line', timing_source: 'visual_estimated'}],
                };
                sessionStorage.setItem(window._legacyKey, JSON.stringify(arr));
            }""")
            page.reload()
            page.locator(".media-card", has_text=vid.name).press("Enter")
            page.click("#lb-video-tools-menu .menu-trigger")
            page.click('#lb-video-tools-menu [data-video-action="lipread"]')
            page.locator("#lip-rows textarea").wait_for()
            self.assertEqual(page.locator("#lip-speaker-pills button").count(), 1)
            self.assertIn("Speaker 1", page.locator("#lip-speaker-pills button").first.inner_text())
            self.assertIn("0.400", page.inner_text("#lip-speaker"))
            # Clear legacy line so we can test fresh analysis cleanly.
            page.once("dialog", lambda d: d.accept())
            page.locator("#lip-rows article").first.get_by_label("Remove cue").click()

            # 2) Rename Speaker 1 -> Alice, add Speaker 2 -> Bob, test undo/redo on speaker ops.
            page.click("#lip-speaker-edit")
            page.fill("#lip-speaker-name", "Alice")
            page.locator("#lip-speaker-name").press("Enter")
            self.assertIn("Alice", page.locator("#lip-speaker-pills button").first.inner_text())

            page.click("#lip-speaker-add")
            page.fill("#lip-speaker-name", "Bob")
            page.locator("#lip-speaker-name").press("Enter")
            self.assertEqual(page.locator("#lip-speaker-pills button").count(), 2)
            self.assertIn("Bob", page.locator("#lip-speaker-pills button").nth(1).inner_text())

            # Test Remove speaker dialog: Cancel keeps Bob; Undo/Redo works after Delete.
            page.click("#lip-speaker-remove")
            page.locator("#lip-speaker-remove-dialog[open]").wait_for()
            page.click("#lip-rm-cancel")
            self.assertEqual(page.locator("#lip-speaker-pills button").count(), 2)

            # 3) Select separate face anchors for Alice & Bob; verify job stays bound to Alice even if user switches to Bob!
            page.locator("#lip-speaker-pills button", has_text="Alice").click()
            page.evaluate("document.querySelector('#lip-video').currentTime = 0.5")
            page.click("#lip-select")
            page.locator("#lip-boxes button", has_text="Face 1").click()
            self.assertIn("Alice", page.inner_text("#lip-speaker"))

            page.locator("#lip-speaker-pills button", has_text="Bob").click()
            self.assertIn("Automatic face", page.inner_text("#lip-speaker"))
            page.click("#lip-select")
            page.locator("#lip-boxes button", has_text="Face 2").click()
            self.assertIn("Bob", page.inner_text("#lip-speaker"))
            # Switch back to Alice, adjust range slightly while keeping 0.5s inside range: Bob's anchor must survive too.
            page.locator("#lip-speaker-pills button", has_text="Alice").click()
            self.assertIn("Alice", page.inner_text("#lip-speaker"))

            # Start Alice full-range run; while running, switch pill to Bob!
            page.click("#lip-run")
            self.assertTrue(alice_started.wait(5))
            page.locator("#lip-speaker-pills button", has_text="Bob").click()
            self.assertEqual(page.locator("#lip-speaker-pills button[aria-pressed='true'] .lr-spk-text").inner_text(), "Bob")
            alice_gate.set()
            page.locator("#lip-run:enabled").wait_for()
            self.assertEqual(page.locator("#lip-rows article").count(), 2)
            self.assertEqual(page.locator("#lip-rows .lr-cue-speaker").nth(0).evaluate("s => s.selectedOptions[0].textContent"), "Alice")

            # Now analyze Bob (who overlaps Alice at 1.0..3.4s!)
            page.locator("#lip-speaker-pills button", has_text="Bob").click()
            page.click("#lip-run")
            page.locator("#lip-run:enabled").wait_for()
            self.assertEqual(page.locator("#lip-rows article").count(), 3)
            # Chronological order: [Alice 0..2.2, Bob 1.0..3.4, Alice 2.4..6.0]
            self.assertEqual(page.locator("#lip-rows textarea").nth(1).input_value(), "Bob overlaps Alice")
            # Cross-speaker overlap must be visible on 2 multi-lanes and NO validation error!
            self.assertTrue(page.locator("#lip-clips.lr-multilane").is_visible())
            self.assertEqual(page.locator("#lip-clips .lr-lane").count(), 2)
            self.assertEqual(page.locator("#lip-clips .lr-clip").count(), 3)

            # 4) Safe reanalysis: reanalyze Alice on 2.4..5.5s keeps outside tail [5.5..6.0]; 2.4..6.0s replaces cleanly while keeping Alice 0..2.2s and Bob 1.0..3.4s!
            page.locator("#lip-speaker-pills button", has_text="Alice").click()
            page.fill("#lip-in", "2.400")
            page.fill("#lip-out", "5.500")
            page.evaluate("document.querySelector('#lip-video').currentTime = 3.0")
            page.click("#lip-select")
            page.locator("#lip-boxes button", has_text="Face 1").click()
            page.once("dialog", lambda d: d.accept())
            page.click("#lip-run")
            page.locator("#lip-run:enabled").wait_for()
            self.assertEqual(page.locator("#lip-rows article").count(), 4)
            self.assertEqual(page.locator("#lip-rows article").nth(3).locator("input").nth(0).input_value(), "5.500")

            page.fill("#lip-out", "6.000")
            page.once("dialog", lambda d: d.accept())
            page.click("#lip-run")
            page.locator("#lip-run:enabled").wait_for()
            texts = [page.locator("#lip-rows textarea").nth(i).input_value() for i in range(page.locator("#lip-rows textarea").count())]
            self.assertIn("Alice greets first", texts)
            self.assertIn("Bob overlaps Alice", texts)
            self.assertIn("Alice updated range", texts)
            self.assertNotIn("Alice continues speaking", texts)

            # 5) Simultaneous captions with speaker names + tracking box in speaker color during overlap at 1.5s!
            page.evaluate("""() => {
                const v = document.querySelector('#lip-video');
                v.currentTime = 1.5;
                v.dispatchEvent(new Event('timeupdate'));
            }""")
            cap_text = page.inner_text("#lip-caption")
            self.assertIn("Alice:", cap_text)
            self.assertIn("Bob:", cap_text)
            self.assertGreaterEqual(page.locator("#lip-caption .lr-cap-line").count(), 2)
            page.click("#lip-cc-names")
            cap_plain = page.inner_text("#lip-caption")
            self.assertNotIn("Alice:", cap_plain)
            page.click("#lip-cc-names")

            # 6) Transcript filter, same-speaker overlap prevention, split keeps speaker, merge requires same speaker!
            page.select_option("#lip-filter", "selected")  # Selected = Alice
            self.assertEqual(page.locator("#lip-rows article").count(), 2)
            page.select_option("#lip-filter", "all")
            self.assertEqual(page.locator("#lip-rows article").count(), 3)

            # In unfiltered list, adjacent rows are Alice(0), Bob(1), Alice(2) -> selecting Bob(1) disables merge-prev & merge-next!
            page.locator("#lip-clips .lr-clip", has_text="Bob overlaps Alice").click()
            self.assertTrue(page.is_disabled("#lip-merge-prev"))
            self.assertTrue(page.is_disabled("#lip-merge-next"))

            # Same-speaker overlap check when editing Alice(2)'s start timestamp to 1.000 (overlaps Alice 0..2.2s): rejected cleanly!
            a2_start = page.locator("#lip-rows article").nth(2).locator("input").nth(0)
            a2_start.click()
            page.keyboard.press("Control+a")
            page.keyboard.type("1.000")
            a2_start.blur()
            self.assertIn("same speaker", page.inner_text("#lip-message"))
            self.assertEqual(a2_start.input_value(), "2.400")

            # Split keeps speaker_id (Alice), +Cue adds to active speaker (Bob)!
            page.locator("#lip-clips .lr-clip", has_text="Alice greets first").click()
            page.click("#lip-split")
            self.assertEqual(page.locator("#lip-rows article").count(), 4)
            self.assertEqual(page.locator("#lip-rows .lr-cue-speaker").nth(1).evaluate("s => s.selectedOptions[0].textContent"), "Alice")
            page.click("#lip-undo")  # Undo split back to 3 cues
            self.assertEqual(page.locator("#lip-rows article").count(), 3)

            # Collapse a lane cleanly
            page.locator("#lip-clips .lr-lane-toggle").first.click()
            self.assertTrue(page.locator("#lip-clips .lr-lane").first.evaluate("n => n.classList.contains('collapsed')"))
            page.locator("#lip-clips .lr-lane-toggle").first.click()

            # 7) Analyze All in lip mode keeps Alice if Bob fails; Analyze All in audio mode runs Whisper ONCE -> Unassigned!
            page.click("#lip-reset")
            page.fill("#lip-in", "0.000")
            page.fill("#lip-out", "6.000")
            # Put fresh anchors for both
            page.locator("#lip-speaker-pills button", has_text="Alice").click()
            page.click("#lip-select")
            page.locator("#lip-boxes button", has_text="Face 1").click()
            page.locator("#lip-speaker-pills button", has_text="Bob").click()
            page.click("#lip-select")
            page.locator("#lip-boxes button", has_text="Face 2").click()
            calls_before = len(calls)
            fail_next_call["flag"] = True  # Second speaker (Bob) fails!
            page.once("dialog", lambda d: d.accept())
            page.click("#lip-run-all")
            page.locator("#lip-run:enabled").wait_for()
            self.assertEqual(len(calls) - calls_before, 2)
            self.assertIn("Failed", page.inner_text("#lip-message"))
            self.assertTrue(any("Alice" in page.locator("#lip-rows .lr-cue-speaker").nth(i).evaluate("s => s.selectedOptions[0].textContent")
                                for i in range(page.locator("#lip-rows article").count())))

            calls_before = len(calls)
            page.click('[data-lr-mode="audio"]')
            page.click("#lip-run-all")
            page.locator("#lip-run:enabled").wait_for()
            self.assertEqual(len(calls) - calls_before, 1)  # Whisper runs ONLY ONCE!
            self.assertIn("Audio unassigned line", [page.locator("#lip-rows textarea").nth(i).input_value()
                                                    for i in range(page.locator("#lip-rows textarea").count())])

            # 8) Reassign cue to Bob, test mute/vis toggles and Remove speaker modal (Move to Unassigned, Delete, Undo), then Exports!
            page.locator("#lip-rows .lr-cue-speaker").first.select_option(label="Bob")
            page.locator("#lip-speaker-pills button", has_text="Bob").click()
            if page.locator("#lip-speaker-panel").is_hidden():
                page.click("#lip-speaker-edit")
            page.click("#lip-speaker-mute")
            self.assertIn("🔇", page.locator("#lip-speaker-pills button", has_text="Bob").inner_text())
            page.click("#lip-speaker-mute")

            # Remove Bob -> Move to Unassigned -> Undo restores Bob and Bob's cue assignment!
            page.click("#lip-speaker-remove")
            page.locator("#lip-speaker-remove-dialog[open]").wait_for()
            page.click("#lip-rm-unassign")
            self.assertEqual(page.locator("#lip-speaker-pills button").count(), 1)
            page.click("#lip-undo")
            self.assertEqual(page.locator("#lip-speaker-pills button").count(), 2)
            # Reassign first cue back to Bob or Alice cleanly: notice Audio+AnalyzeAll put "Audio unassigned line" at idx 0 -> assign 1st cue to Bob for clean dub!
            page.locator("#lip-rows .lr-cue-speaker").first.select_option(label="Bob")

            # Exports (with/without names, selected scope, JSON never exposes file paths)
            page.click("#lip-export summary")
            page.check("#lip-export-names")
            page.select_option("#lip-export-scope", "all")
            with page.expect_download() as dl_json:
                page.click("#lip-json")
            exported_json = json.loads(dl_json.value.path().read_text(encoding="utf-8"))
            self.assertTrue(all("voice_reference" not in spk for spk in exported_json["speakers"]))
            self.assertFalse("studio_uploads" in json.dumps(exported_json))
            page.click("#lip-export summary")
            with page.expect_download() as dl_srt:
                page.click("#lip-srt")
            srt_content = dl_srt.value.path().read_text(encoding="utf-8")
            self.assertIn("Alice:", srt_content)
            self.assertIn("Bob:", srt_content)

            # 9) Multi-voice dubbing dialog: voice gating on no_voice_demo, expired ref warning, per-speaker upload, mute exclusion!
            page.click("#lip-dub-open")
            page.locator("#lip-dub-dialog[open]").wait_for()
            self.assertTrue(page.locator("#lip-dub-speakers").is_visible())
            page.select_option("#lip-dub-model", "no_voice_demo")
            self.assertTrue(page.locator("#lip-dub-speakers .lr-dub-spk-voice").first.is_disabled())
            page.select_option("#lip-dub-model", "voice_demo")
            self.assertFalse(page.locator("#lip-dub-speakers .lr-dub-spk-voice").first.is_disabled())

            # Upload voice ref for Alice and Bob, then delete Alice's uploaded file to verify expired/missing ref detection!
            wav_bytes = make_wav_bytes()
            with page.expect_file_chooser() as fc:
                page.locator("#lip-dub-speakers .lr-dub-spk", has_text="Alice").locator(".lr-dub-spk-voice").click()
            fc.value.set_files({"name": "alice_ref.wav", "mimeType": "audio/wav", "buffer": wav_bytes})
            page.locator("#lip-dub-speakers .lr-dub-spk", has_text="Alice").locator(".lr-dub-spk-name", has_text="alice_ref.wav").wait_for()
            with page.expect_file_chooser() as fc2:
                page.locator("#lip-dub-speakers .lr-dub-spk", has_text="Bob").locator(".lr-dub-spk-voice").click()
            fc2.value.set_files({"name": "bob_ref.wav", "mimeType": "audio/wav", "buffer": wav_bytes})
            page.locator("#lip-dub-speakers .lr-dub-spk", has_text="Bob").locator(".lr-dub-spk-name", has_text="bob_ref.wav").wait_for()

            # Mute Bob inside dub dialog -> count reflects muted excluded!
            bob_mute = page.locator("#lip-dub-speakers .lr-dub-spk", has_text="Bob").locator("input[type='checkbox']")
            bob_mute.check()
            self.assertIn("muted excluded", page.inner_text("#lip-dub-count"))
            bob_mute.uncheck()

            page.route("**/api/video/lipread/dub", lambda route: route.fulfill(
                json={"jobs": [{"id": "dub7a", "status": "done", "media_type": "video", "task_name": "Dub video", "prompt": "Alice", "outputs": []}]}
            ))
            with page.expect_request("**/api/video/lipread/dub") as dub_req:
                page.click("#lip-dub-run")
            page.wait_for_function("!document.querySelector('#lip-dialog').open")
            dub_payload = dub_req.value.post_data_json
            self.assertEqual(len(dub_payload["speakers"]), 2)
            self.assertTrue(dub_payload["include_speaker_labels"])
            self.assertIsNone(dub_payload["audio_guide"])
            self.assertTrue(all("speaker_id" in c for c in dub_payload["cues"]))

            # Reload persists speakers, voice refs & cues cleanly, and deleting uploaded ref triggers clear missing error!
            page.reload()
            page.locator(".media-card", has_text=vid.name).press("Enter")
            page.click("#lb-video-tools-menu .menu-trigger")
            page.click('#lb-video-tools-menu [data-video-action="lipread"]')
            page.locator("#lip-rows textarea").first.wait_for()
            self.assertEqual(page.locator("#lip-speaker-pills button").count(), 2)
            for p in (Path(self.service.outputs_dir()) / "studio_uploads").glob("*alice_ref*"):
                p.unlink()
            page.click("#lip-dub-open")
            page.locator("#lip-dub-dialog[open]").wait_for()
            self.assertIn("missing / expired", page.inner_text("#lip-dub-speakers"))
            self.assertTrue(page.is_disabled("#lip-dub-run"))
            page.click("#lip-dub-cancel")

        self.assertFalse(self.errors)

    def test_video_cut(self):
        page = self.page
        (Path(self.service.outputs_dir()) / "scene.mp4").write_bytes(self.clip.video)
        page.reload()
        page.locator(".media-card", has_text="scene.mp4").press("Enter")
        page.click("#lb-video-edit-menu .menu-trigger")
        page.click('#lb-video-edit-menu [data-video-action="cut"]')
        page.locator("#cut-save:enabled").wait_for()
        for w, h in [(390, 844), (1366, 768)]:
            page.set_viewport_size({"width": w, "height": h})
            self.assertTrue(page.locator("#video-cut").evaluate("d=>d.scrollWidth<=d.clientWidth"))
            self.assertLessEqual(page.locator("#cut-save").evaluate("b=>b.getBoundingClientRect().bottom"), h)
        page.click('[data-cut-aspect="1:1"]')
        page.locator("#cut-handle-end").press("Home")
        self.assertTrue(page.is_disabled("#cut-save"))
        page.click("#cut-reset")
        self.assertEqual(page.locator('[data-cut-aspect="Free"]').get_attribute("aria-pressed"), "true")
        self.assertTrue(page.is_disabled("#cut-audio"))
        page.click("#cut-next-frame")
        page.click("#cut-in")
        self.assertGreater(float(page.input_value("#cut-start")), 0)
        page.click("#cut-clear")
        page.get_by_label("Output width", exact=True).fill("48")
        page.get_by_label("Output width", exact=True).press("Tab")
        page.click('[data-cut-aspect="1:1"]')
        self.assertEqual(page.input_value("#cut-width"), "48")
        page.locator("#video-cut").get_by_label("Rotate right").click()
        box = page.locator("#video-cut .me-box").bounding_box()
        page.mouse.move(box["x"]+box["width"]/2, box["y"]+box["height"]/2)
        page.mouse.down()
        page.mouse.move(box["x"]+box["width"]/2, box["y"]+box["height"]*0.625, steps=4)
        page.mouse.up()
        page.locator("#video-cut").get_by_label("Rotate left").click()
        page.click('#video-cut [data-el="options"]')
        self.assertTrue(page.locator('#video-cut [data-el="actions"]').is_visible())
        page.keyboard.press("Escape")
        with page.expect_response("**/api/video/cut") as result:
            page.click("#cut-save")
        self.assertTrue(result.value.ok, result.value.text())
        spec = result.value.request.post_data_json
        self.assertEqual([spec[k] for k in ("x","width","height","output_height")], [24,64,64,48])
        page.locator(".media-card", has_text="-trim-").wait_for()
        import av
        with av.open(str(next(Path(self.service.outputs_dir()).glob("*-trim-*.mp4")))) as output:
            self.assertEqual((output.streams.video[0].width, output.streams.video[0].height), (48, 48))
            self.assertEqual(len(list(output.decode(video=0))), 3)
        page.click(".image-actions .restore-image")
        page.locator("#cut-save:enabled").wait_for()
        with page.expect_response("**/api/video/cut") as repeated:
            page.click("#cut-save")
        self.assertEqual(repeated.value.request.post_data_json, spec)
        self.assertTrue(repeated.value.ok)
        page.locator(".media-card", has_text="-trim-").nth(1).wait_for()
        self.assertFalse(self.errors)

    def test_audio_switch(self):
        page = self.page
        self.service._watch_job = Mock()
        page.click(".mode-tab[data-mode=audio]")
        page.select_option("#task", "Audio variation")
        for key, duration, strength in (("music_demo","20","0.5"), ("stable_demo","60","0.9"), ("music_demo","20","0.5")):
            page.evaluate("key => selectModel(key)", key)
            self.assertEqual(page.input_value("#audio-duration"), duration)
            self.assertEqual(page.input_value("#audio-strength"), strength)
            if key == "stable_demo":
                if page.locator(".workspace.inspector-collapsed").count():
                    page.click("#inspector-toggle")
                timing = page.locator('[data-key="inpaint_end_seconds"] input')
                self.assertTrue(timing.is_hidden())
                page.select_option("#audio-source", "AI")
                page.click("#tier3-fields details:not([open]) summary")
                timing.fill("6")
                timing.press("Tab")
                self.assertEqual(page.evaluate("generationPayload().advanced_overrides.inpaint_end_seconds"), 6)
                page.select_option("#audio-source", "AE")
                self.assertTrue(timing.is_hidden())
                self.assertNotIn("inpaint_end_seconds", page.evaluate("generationPayload().advanced_overrides"))
            page.locator("#audio-strength").press("Home")
            self.assertEqual(page.evaluate("generationPayload().audio_scale"), 0)
            page.fill("#audio-duration", "")
            self.assertNotIn("audio_duration", page.evaluate("generationPayload()"))
        page.click(".mode-tab[data-mode=speech]")
        page.wait_for_function("!state.loadingProfiles && state.activeModel === 'voice_demo'")
        self.assertIn("Speaker 1:", page.inner_text("#audio-help"))
        page.click("#tier3-fields details:not([open]) summary")
        self.assertTrue(page.is_hidden("#t3-skip_steps_multiplier"))
        page.select_option("#t3-skip_steps_cache_type", "first_block")
        page.select_option("#t3-skip_steps_multiplier", "0.1")
        page.fill("#t3-skip_steps_start_step_perc", "30")
        page.locator("#t3-skip_steps_start_step_perc").press("Tab")
        page.select_option("#t3-skip_steps_cache_type", "spectrum")
        self.assertNotIn("skip_steps_multiplier", page.evaluate("generationPayload().advanced_overrides"))
        page.select_option("#t3-skip_steps_cache_type", "first_block")
        self.assertNotIn("steps", page.inner_text("#profile-summary"))
        page.fill("#prompt-input", "Hello")
        self.assertTrue(page.is_disabled("#generate-btn"))
        page.fill("#music-style", "Warm and slow")
        page.select_option("#audio-mode", "en")
        self.assertEqual(page.input_value("#neg-prompt-input"), "noise")
        page.fill("#neg-prompt-input", "")
        request, settings = self.submit_image()
        self.assertEqual(request["audio_duration"], 0)
        self.assertEqual(settings["skip_steps_multiplier"], .1)
        self.assertEqual(settings["skip_steps_start_step_perc"], 30)
        self.assertEqual(settings["negative_prompt"], "")
        self.assertEqual(settings["model_mode"], "en")
        self.assertEqual(settings["alt_prompt"], "Warm and slow")
        import wave
        with wave.open(str(self.service.outputs_dir() / "voice.wav"), "wb") as wav:
            wav.setparams((1, 2, 16000, 0, "NONE", "NONE"))
            wav.writeframes(bytes(64000))
        page.reload()
        page.click(".mode-tab[data-mode=speech]")
        page.locator(".media-card", has_text="voice.wav").click(button="right")
        self.history_action("Use as audio reference")
        page.wait_for_function("state.attachments.audio_guide?.path === 'voice.wav'")
        self.assertEqual(page.input_value("#task"), "Voice reference")
        self.assertFalse(self.errors)

    def test_song_tools(self):
        page = self.page
        self.service._watch_job = Mock()
        page.click(".mode-tab[data-mode=audio]")
        page.click("#song-tools summary", timeout=5000)
        self.assertTrue(page.is_disabled("#song-write"))
        self.assertEqual(page.locator("#song-cards button").count(), 8)
        page.click("#song-cards button:text-is('Egyptian pop')")
        page.fill("#music-style", page.input_value("#music-style") + ", flute")
        for label in ("Happy", "Fast", "Slow", "Female"):
            page.click(f"#song-chips button:text-is('{label}')")
        style = page.input_value("#music-style")
        self.assertIn("oud", style)
        self.assertIn("flute, happy, 70 BPM, female vocals", style)
        self.assertNotIn("145 BPM", style)
        page.fill("#song-idea", "Coming home")
        draft = dict(prompt="[Verse]\nHome\n[Chorus]\nHere", alt_prompt="pop, flute")
        self.service.enhance = Mock(return_value=draft)
        page.click("#song-write")
        page.wait_for_function("$('music-style').value === 'pop, flute'", timeout=5000)
        sent = self.service.enhance.call_args.args[0]
        self.assertTrue(sent["song_draft"])
        self.assertEqual(sent["prompt"], "Coming home")
        self.assertEqual(sent["task_name"], "Music")
        page.click("#song-tools summary")
        request, settings = self.submit_image()
        for key, value in draft.items():
            self.assertEqual(request[key], value)
            self.assertEqual(settings[key], value)

    def test_music_picker_filters(self):
        page = self.page
        page.click("#model-picker-btn")
        page.fill("#model-search-input", "demo")
        page.click('[data-close-dialog="model-picker"]')
        page.click(".mode-tab[data-mode=audio]")
        page.wait_for_function("state.activeModel === 'music_demo'")
        page.click("#model-picker-btn")
        self.assertEqual(page.input_value("#model-search-input"), "")
        page.check("#favorites")
        page.get_by_role("button", name="Clear filters", exact=True).click()
        self.assertFalse(page.is_checked("#favorites"))
        page.locator("#model-list .model-card", has_text="Music with voice").click()
        self.assertFalse(self.errors)

    def test_music(self):
        page = self.page
        self.service._watch_job = Mock()
        page.click(".mode-tab[data-mode=audio]")
        page.wait_for_function("state.activeModel === 'music_demo'")
        self.assertEqual(page.input_value("#task"), "Music")
        if page.locator(".workspace.inspector-collapsed").count():
            page.click("#inspector-toggle")
        page.locator('#tier3-fields select').select_option("1", timeout=5000)
        page.select_option("#audio-mode", "3")
        page.select_option("#audio-source", "1")
        self.assertTrue(page.is_visible('[data-attach-slot="custom_guide"]'))
        self.assertTrue(page.is_disabled("#generate-btn"))
        page.select_option("#audio-source", "B")
        self.assertTrue(page.is_visible('[data-attach-slot="audio_guide2"]'))
        self.assertFalse(page.is_visible("#audio-strength"))
        page.select_option("#audio-source", "AB")
        self.assertTrue(page.is_visible("#audio-strength"))
        self.assertTrue(page.is_disabled("#generate-btn"))
        page.select_option("#audio-source", "")
        page.fill("#music-style", "Soft piano")
        page.fill("#prompt-input", "")
        page.click("#lyrics-buttons button:last-child")
        page.click("#duration-chips button:nth-child(2)")
        self.assertEqual(page.input_value("#audio-duration"), "60")
        page.fill("#audio-duration", "31")
        request, settings = self.submit_image()
        self.assertNotIn("negative_prompt", request)
        self.assertEqual(request["advanced_overrides"]["save_score"], 1)
        self.assertEqual(settings["custom_settings"]["save_score"], 1)
        self.assertEqual(settings["model_mode"], 3)
        self.assertEqual(request["audio_duration"], 31)
        self.assertEqual(settings["duration_seconds"], 31)
        self.assertEqual(settings["alt_prompt"], "Soft piano")
        self.assertEqual(settings["prompt"], "[Instrumental]")
        page.click(".mode-tab[data-mode=video]")
        page.click(".mode-tab[data-mode=audio]")
        self.assertEqual(page.input_value("#music-style"), "Soft piano")
        page.wait_for_function("!state.loadingProfiles")
        self.assertEqual(page.input_value("#audio-mode"), "3")
        page.click("#reset-negative")
        page.fill("#neg-prompt-input", "noise")
        page.fill("#neg-prompt-input", "")
        self.assertEqual(page.evaluate("generationPayload().negative_prompt"), "")
        page.click("#reset-negative")
        self.assertNotIn("negative_prompt", page.evaluate("generationPayload()"))

    def test_video_soundtrack(self):
        import subprocess
        page = self.page
        root = self.service.outputs_dir()
        exe = self.service._ffmpeg_bin()
        source = root / "street.mp4"
        subprocess.run([exe, "-v", "error", "-f", "lavfi", "-i", "color=blue:s=128x80:r=12:d=2",
                        "-f", "lavfi", "-i", "sine=frequency=220:duration=2", "-c:v", "libx264",
                        "-c:a", "aac", str(source)], check=True)
        original = source.read_bytes()

        def submit(path, **args):
            # Simulate only the native processor. Preview, mix and publication use real FFmpeg.
            target = root / (Path(path).stem + "_post.mp4")
            subprocess.run([exe, "-v", "error", "-i", path, "-f", "lavfi", "-i",
                            "sine=frequency=880:duration=2", "-map", "0:v", "-map", "1:a",
                            "-c:v", "copy", "-c:a", "aac", str(target)], check=True)
            return SimpleNamespace(cancel_requested=False, result=lambda: SimpleNamespace(
                success=True, errors=[], generated_files=[str(target)]))
        self.session.submit_audio_remux.side_effect = submit
        page.reload()
        page.click(".mode-tab[data-mode=audio]")
        page.select_option("#task", "Create audio for video")
        self.assertTrue(page.is_disabled("#generate-btn"))
        with page.expect_file_chooser() as picker:
            page.locator('[data-attach-slot="video_source"]').click()
        picker.value.set_files({"name":"silent.mp4", "mimeType":"video/mp4", "buffer":self.clip.video})
        page.wait_for_function("!!state.attachments.video_source?.path")
        self.assertEqual(page.input_value("#sound-mode"), "replace")
        self.assertTrue(page.is_disabled("#sound-mode"))
        self.assertTrue(page.is_disabled("#generate-btn"))
        page.locator(".media-card", has_text="street.mp4").click()
        if page.is_visible("#lightbox"):
            page.keyboard.press("Escape")
        page.click("#video-enhance-menu .menu-trigger")
        page.click('#video-enhance-menu [data-video-action="soundtrack"]')
        page.wait_for_function("state.attachments.video_source?.path === 'street.mp4' && !state.loadingProfiles")
        self.assertEqual(page.input_value("#sound-mode"), "mix")
        self.assertEqual(page.input_value("#sound-volume"), "35")
        page.get_by_role("button", name="Footsteps", exact=True).click()
        page.click("#generate-btn")
        page.click("#studio-dialog-cancel")
        self.session.submit_audio_remux.assert_not_called()
        for action in ("video", "audio"):
            if action == "audio":
                page.select_option("#sound-mode", "replace")
                page.click("#model-picker-btn")
                page.locator(".model-card", has_text="PrismAudio").click()
                page.wait_for_function("!state.loadingProfiles")
                self.assertTrue(page.is_disabled("#neg-toggle-btn"))
            page.click("#generate-btn")
            with page.expect_response("**/api/generate") as response:
                page.click("#studio-dialog-ok")
            self.assertTrue(response.value.ok, response.value.text())
            request = response.value.request.post_data_json
            self.assertEqual(request["attachments"]["video_source"], source.name)
            self.assertTrue(request["soundtrack_download"])
            args = self.session.submit_audio_remux.call_args.kwargs
            self.assertEqual(args["postprocess_audio"], "mmaudio" if action == "video" else "prismaudio")
            self.assertIn("Footsteps", args["postprocess_audio_prompt"])
            page.wait_for_function("$('sound-video').readyState >= 1 && $('sound-audio').readyState >= 1", timeout=15000)
            self.assertAlmostEqual(page.evaluate("$('sound-video').duration"), 2, delta=.1)
            self.assertEqual(len(list(root.glob("Soundtrack-*"))), int(action == "audio"))
            with page.expect_response("**/api/soundtracks/*/" + action) as saved:
                page.click('[data-sound-save="' + action + '"]')
            self.assertTrue(saved.value.ok, saved.value.text())
            file = Path(saved.value.json()["job"]["outputs"][0])
            self.assertEqual(file.suffix, ".mp4" if action == "video" else ".wav")
            recipe = self.service.image_settings(file.name, str(file.stat().st_mtime_ns))
            self.assertEqual(recipe["soundtrack_mode"], request["soundtrack_mode"] if request["soundtrack_mode"] != "auto" else "mix")
            self.assertEqual(recipe["attachments"]["video_source"]["path"], source.name)
            page.wait_for_function("!$('sound-review').open")
        self.assertEqual(source.read_bytes(), original)
        self.assertFalse(self.errors)

    def test_video_export(self):
        page = self.page
        (Path(self.service.outputs_dir()) / "scene.mp4").write_bytes(self.clip.video)
        page.reload()
        page.locator(".media-card", has_text="scene.mp4").click(button="right")
        self.history_action("Export copy")
        page.wait_for_function("!$('export-run').disabled")
        self.assertEqual(page.locator("#export-preset option[value=audio]").count(), 0)
        page.select_option("#export-preset", "small")
        with page.expect_response("**/api/video/export") as result:
            page.click("#export-run")
        self.assertEqual(result.value.request.post_data_json["preset"], "small")
        page.locator(".media-card", has_text="-export-").wait_for()
        self.assertFalse(self.errors)

    def test_frame_picker(self):
        page = self.page
        (Path(self.service.outputs_dir()) / "frames.mp4").write_bytes(self.clip.video)
        page.reload()
        page.locator(".media-card", has_text="frames.mp4").click(button="right")
        self.history_action("Choose frame")
        middle = page.locator("#frame-strip canvas").nth(1)
        middle.wait_for()
        self.assertGreater(middle.evaluate("c => c.getContext('2d').getImageData(64,36,1,1).data[2]"), 200)
        page.click("#frame-last")
        page.keyboard.press("ArrowLeft")
        self.assertIn("2/3", page.inner_text("#frame-time"))
        with page.expect_response("**/api/gallery/save-frame") as saved:
            page.click("#frame-use")
        self.assertTrue(saved.value.ok, saved.value.text())
        self.assertAlmostEqual(saved.value.request.post_data_json["timestamp"], 1/6)
        page.locator(".media-card", has_text="-frame.png").wait_for()
        self.assertFalse(self.errors)

    def test_video_processor_tools(self):
        from postprocessing import catalog
        page = self.page
        root = Path(self.service.outputs_dir())
        (root / "source.mp4").write_bytes(self.clip.video)
        base = page.url + "studio-dev/"
        spatial, temporal = "spatial_upsampling", "temporal_upsampling"

        def processor(key, label, kind, download=None):
            return dict(id=key, label=label, type=kind, download_needed=download,
                        parameters=[dict(name="multiplier", type="number", enum=[2, 4], default=2)])

        video = [processor("large", "RIFE spatial", spatial), processor("rife", "Lanczos motion", temporal),
                 processor("extra", "Z extra", spatial, True),
                 dict(processor("off", "Disabled", temporal), status="disabled")]
        video[0]["parameters"][0].pop("default")
        video[0]["parameters"][0]["enum"] = [1, 2, 4]
        self.service.list_postprocesses = lambda: dict(video=video, image=[])
        self.service._watch_job = Mock()
        self.enterContext(patch.object(catalog, "find_processes",
                                       side_effect=lambda kind, key, **kw: [p for p in video if p["id"] == key]))
        self.enterContext(patch.object(catalog, "build_process_value",
                                       side_effect=lambda p, params: p["id"] + str(int(params["multiplier"]))))
        page.evaluate("""localStorage.setItem('studio.postprocess.last.v1', JSON.stringify({
            image:{processId:'still'},video:{processId:'rife',parameters:{multiplier:4}}}))""")

        def open_tool(menu, title):
            page.locator(menu + " .menu-trigger").click()
            page.locator(menu + " button", has_text=title).click()
            page.locator("#upscale-dialog").wait_for()
            self.assertEqual(page.inner_text("#upscale-title"), title)
            self.assertTrue(page.eval_on_selector("#upscale-form", "e=>e.scrollWidth<=e.clientWidth+1"))

        card = page.locator(".media-card", has_text="source.mp4")
        field = page.locator('#upscale-params [data-param-name="multiplier"]')
        for narrow in (False, True):
            page.set_viewport_size(dict(width=420 if narrow else 1600, height=820 if narrow else 950))
            page.goto(base + ("?embedded=1" if narrow else ""))
            if narrow:
                page.locator("#theme-toggle").click()
            card.wait_for()
            if "selected" not in card.get_attribute("class").split():
                card.click()
            self.assertIn("96x64", page.inner_text("#preview-video-info"))
            for title, key, slot, factor in [("Upscale resolution", "large", spatial, "4"),
                                             ("Interpolate frames", "rife", temporal, "2")]:
                open_tool("#video-enhance-menu", title)
                self.assertEqual(page.input_value("#upscale-process"), key)
                self.assertEqual(field.input_value(), factor if narrow else ("4" if key == "rife" else "2"))
                self.assertIn("Unknown", page.inner_text("#upscale-cards"))
                page.check("#processor-installed")
                self.assertEqual(page.locator(".upscale-card:visible").count(), 1)
                page.fill("#processor-search", "absent")
                self.assertTrue(page.is_disabled("#upscale-run-btn"))
                page.fill("#processor-search", "")
                field.select_option(factor)
                self.assertIn("384 × 256" if key == "large" else "5 frames", page.inner_text("#processor-output"))
                with page.expect_response("**/api/postprocess") as result:
                    page.click("#upscale-run-btn")
                self.assertTrue(result.value.ok, result.value.text())
                self.assertEqual(result.value.request.post_data_json["process_id"], key)
                kwargs = self.session.submit_media_postprocessing.call_args.kwargs
                self.assertEqual(kwargs[slot], key + factor)
                self.assertEqual(kwargs[temporal if slot == spatial else spatial], "")
                page.locator("#upscale-dialog").wait_for(state="hidden")
                card.press("Enter")
                open_tool("#lb-video-tools-menu", title)
                self.assertEqual(field.input_value(), factor)
                page.click('#upscale-dialog .icon-btn')
                page.click('#lightbox [data-close-dialog="lightbox"]')
                card.click(button="right")
                self.history_action(title)
                page.locator("#upscale-dialog").wait_for()
                self.assertEqual(page.inner_text("#upscale-title"), title)
                page.keyboard.press("Escape")
        self.assertEqual(page.evaluate("JSON.parse(localStorage.getItem('studio.postprocess.last.v1')).image.processId"), "still")
        result_file = root / "interpolated.mp4"
        result_file.write_bytes(self.clip.video)
        self.service._save_sources(result_file, {"task": "Post-process", "postprocess": {
            "process_id": "rife", "label": "Motion", "kind": "video", "source": "source.mp4",
            "parameters": {"multiplier": 4}}})
        page.reload()
        page.locator(".media-card", has_text="interpolated.mp4").press("Enter")
        page.locator("#lightbox .restore-image:visible").first.click()
        page.locator("#upscale-dialog").wait_for()
        self.assertEqual(page.inner_text("#upscale-title"), "Interpolate frames")
        self.assertIn("source.mp4", page.inner_text("#upscale-target-name"))
        self.assertEqual(field.input_value(), "4")
        page.click("#upscale-dialog .icon-btn")
        open_tool("#video-enhance-menu", "Upscale resolution")
        page.check("#pair-toggle")
        self.assertEqual(page.input_value("#pair-select"), "rife")
        self.assertIn("12 fps", page.inner_text("#processor-output"))
        before = self.session.submit_media_postprocessing.call_count
        with page.expect_response("**/api/postprocess") as both:
            page.click("#upscale-run-btn")
        self.assertTrue(both.value.ok, both.value.text())
        self.assertEqual(both.value.request.post_data_json["secondary"]["process_id"], "rife")
        self.assertEqual(self.session.submit_media_postprocessing.call_count, before + 1)
        kwargs = self.session.submit_media_postprocessing.call_args.kwargs
        self.assertEqual((kwargs[spatial], kwargs[temporal]), ("large4", "rife2"))
        page.locator("#upscale-dialog").wait_for(state="hidden")
        video.clear()
        page.click("#video-enhance-menu .menu-trigger")
        page.click('#video-enhance-menu [data-video-action="interpolate"]')
        page.locator(".toast", has_text="No enabled processors").wait_for()
        self.assertFalse(page.is_visible("#upscale-dialog"))
        self.assertFalse(self.errors)

    def test_smart_comparison(self):
        page = self.page
        root = Path(self.service.outputs_dir())
        source = root / "first.png"
        self.service.crop_image(source.name, str(source.stat().st_mtime_ns), 8, 16, 40, 24, rotate=90, flip=True)
        extended = root / "expanded.png"
        Image.new("RGB", (160, 80), "blue").save(extended)
        self.service._save_sources(extended, {"image_guide": source.name, "outpaint": {"box": [80, 0, 80, 80]}})
        page.goto(page.url + "?embedded=1")
        for title in ("-crop-", "expanded.png"):
            page.locator(".media-card", has_text=title).click(button="right")
            self.history_action("Compare with original")
            page.wait_for_function("document.querySelectorAll('#preview.registered img').length===2 && [...document.querySelectorAll('#preview img')].every(m=>m.complete)")
            a, b = [m.bounding_box() for m in page.locator("#preview img").all()]
            if title == "-crop-":
                self.assertAlmostEqual(b["x"], a["x"] + a["width"]*.1, delta=1)
                self.assertAlmostEqual(b["height"], a["height"]*.3, delta=1)
            else:
                self.assertAlmostEqual(a["x"], b["x"] + b["width"]*.5, delta=1)
                self.assertAlmostEqual(a["width"], b["width"]*.5, delta=1)
                self.assertGreater(int(page.input_value("#divider")), 50)
                page.locator("#divider").press("ArrowLeft")
                split = page.input_value("#divider")
                page.click("#compare-mode-btn")
                page.click("#compare-mode-btn")
                self.assertEqual(page.input_value("#divider"), split)
            page.click("#compare-options")
            page.select_option("#compare-align", "overlap")
            self.assertTrue(page.locator("#preview img").evaluate_all("ms=>ms.some(m=>m.style.clipPath)"))
            page.check("#compare-difference")
            self.assertTrue(page.locator("#divider").is_hidden())
            page.uncheck("#compare-difference")
            page.select_option("#compare-align", "manual")
            self.assertFalse(page.is_checked("#compare-link"))
            page.check("#compare-magnify")
            page.keyboard.press("Escape")
            page.click("#compare-swap")
            self.assertTrue(page.locator("#preview .image-frame").first.evaluate("f=>f.classList.contains('front')"))
            page.locator("#preview").hover(position={"x": 110, "y": 110})
            self.assertTrue(page.is_visible("#compare-lens"))
            page.mouse.down()
            page.mouse.move(page.locator("#preview").bounding_box()["x"]+140,
                            page.locator("#preview").bounding_box()["y"]+120)
            page.mouse.up()
            self.assertIn("translate", page.locator("#preview img").last.evaluate("m=>m.style.transform"))
            page.keyboard.down("Space")
            self.assertTrue(page.locator("#preview .front").evaluate("f=>f.dataset.label==='B'"))
            page.keyboard.up("Space")
            self.assertTrue(page.locator("#preview .front").evaluate("f=>f.dataset.label==='A'"))
            page.click("#compare-full")
            page.wait_for_function("!!document.fullscreenElement")
            page.click("#compare-exit-btn")
            page.wait_for_function("!document.fullscreenElement")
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
        with page.expect_response("**/api/video/details?*") as details:
            page.locator("#lightbox-details summary").click()
        self.assertEqual(details.value.json()["display_size"], [96, 64])
        page.locator("#lightbox-details", has_text="96 × 64 display").wait_for()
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
        page.locator("#preview-more-menu .menu-trigger").click()
        page.locator("#compare").click()
        page.locator(".media-card", has_text="clip_a.mp4").click()
        page.wait_for_function("document.querySelectorAll('#preview .image-frame > video').length === 2")
        page.wait_for_function(
            "Array.from(document.querySelectorAll('#preview .image-frame > video')).every(v => v.readyState >= 1)"
        )
        self.assertFalse(page.locator("#compare-banner").is_hidden())
        self.assertFalse(page.locator("#compare-mode-btn").is_hidden())
        self.assertFalse(page.locator("#video-compare-bar").is_hidden())

        page.click("#compare-next")
        page.wait_for_function("Array.from(document.querySelectorAll('#preview video')).every(v=>v.paused && v.currentTime>0)")
        page.click("#compare-prev")
        page.wait_for_function("Array.from(document.querySelectorAll('#preview video')).every(v=>v.currentTime<.001)")
        box = page.locator("#preview .image-frame").first.bounding_box()
        x, y = box["x"] + box["width"]*.4, box["y"] + box["height"]*.4
        page.mouse.move(x, y)
        page.mouse.wheel(0, -180)
        page.wait_for_function("$('compare-zoom').textContent !== '100%'")
        page.mouse.down()
        page.mouse.move(x+35, y+25, steps=4)
        page.mouse.up()
        transforms = page.locator("#preview video").evaluate_all("vs=>vs.map(v=>v.style.transform)")
        self.assertEqual(transforms[0], transforms[1])
        self.assertIn("translate", transforms[0])
        page.click("#compare-mode-btn")
        self.assertIn("translate", page.locator("#preview video").first.evaluate("v=>v.style.transform"))
        self.assertEqual(page.locator("#compare-zoom").inner_text(), "131%")
        page.mouse.move(x,y)
        page.mouse.wheel(0, 90)
        page.wait_for_function("$('compare-zoom').textContent==='114%'")
        page.mouse.dblclick(x,y)
        self.assertEqual(page.locator("#compare-zoom").inner_text(), "100%")
        page.click("#compare-mode-btn")
        page.click("#compare-audio")
        self.assertTrue(page.evaluate("Array.from(document.querySelectorAll('#preview video')).every(v=>v.muted)"))
        page.click("#compare-audio")
        self.assertTrue(page.evaluate("!document.querySelector('#preview video').muted"))
        page.click("#compare-zoom")
        self.assertTrue(page.evaluate("Array.from(document.querySelectorAll('#preview video')).every(v=>v.style.transform==='scale(2)')"))
        for selector in ("#compare-relative", "#compare-loop"):
            page.click(selector)
            self.assertEqual(page.get_attribute(selector, "aria-pressed"), "true")
            page.click(selector)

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
        page.locator("#preview-more-menu .menu-trigger").click()
        page.locator('#preview-variation-btn').click()
        page.wait_for_function("$('seed-input').value === '-1' && $('prompt-input').value === 'Prompt clip_a.mp4'")

        page.locator(".media-card", has_text="first.png").click()
        page.locator("#image-use-menu .menu-trigger").click()
        self.assertEqual(page.locator('#image-use-menu [data-image-action="end-frame"]').count(), 1)
        self.assertEqual(page.locator('#image-use-menu [data-image-action="ref-video"]').count(), 1)
        self.assertFalse(self.errors)

    def test_lineage_history_multiselect_context_menu_and_lightbox_unification(self):
        import json
        page = self.page
        root = Path(self.service.outputs_dir())

        # Crop currently selected image -> creates .studio-sources lineage & auto-compares when Following.
        orig_name = page.evaluate("document.querySelector('.media-card.selected .media-title')?.textContent.trim()")
        self.assertIn(orig_name, ("first.png", "second.png"))
        page.locator("#image-edit-menu .menu-trigger").click()
        page.locator('#image-edit-menu [data-image-action="crop"]').click()
        page.wait_for_function("$('crop-dialog').open")
        page.locator("#crop-save-btn").click()
        page.wait_for_function("!$('crop-dialog').open && $('preview').classList.contains('wiping')")
        self.assertEqual(page.locator("#download-result").inner_text().strip(), "Download")
        # Preview action bar stays tidy (at most 8 visible top-level controls), with Compare/Lineage grouped under Compare ▾.
        visible_controls = page.evaluate("""() => {
          return Array.from(document.querySelectorAll('.image-actions > button:not(.hidden), .image-actions > .action-menu:not(.hidden)')).length;
        }""")
        self.assertLessEqual(visible_controls, 8)
        page.locator("#preview-more-menu .menu-trigger").click()
        self.assertFalse(page.locator(".image-actions .compare-source-btn").is_disabled())
        self.assertFalse(page.locator(".image-actions .show-source-btn").is_disabled())

        # Show source selects the original image, where lineage controls are honestly disabled with explanation.
        page.locator(".image-actions .show-source-btn").click()
        page.wait_for_function(f"document.querySelector('.media-card.selected')?.textContent.includes('{orig_name}')")
        page.locator("#preview-more-menu .menu-trigger").click()
        self.assertTrue(page.locator(".image-actions .compare-source-btn").is_disabled())
        self.assertIn("No original source", page.locator(".image-actions .compare-source-btn").get_attribute("title"))
        page.locator("#preview-more-menu .remix-btn").wait_for()
        self.assertFalse(page.locator("#preview-more-menu .remix-btn").is_hidden())

        # Card context menu (right-click & ⋮) opens unclipped inside viewport with full height.
        cropped_card = page.locator(".media-card", has_text="-crop-")
        cropped_card.click(button="right")
        menu_box = page.locator("#card-context-menu").bounding_box()
        self.assertIsNotNone(menu_box)
        self.assertGreaterEqual(menu_box["height"], 120)
        self.assertGreaterEqual(menu_box["width"], 150)
        self.assertLessEqual(menu_box["y"] + menu_box["height"], 950)
        self.history_action("Compare with original")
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
        page.locator("#toast-stack .toast", has_text="items to trash").get_by_role("button", name="Undo").click()
        page.wait_for_function("document.querySelectorAll('.media-card').length === 65")
        self.assertFalse(self.errors)

    def test_phase1_reference_tray_drops_limits_pinned_and_mobile(self):
        page = self.page
        root = Path(self.service.outputs_dir())
        sample_png = (root / "first.png").read_bytes()

        # Enter Edit with references where rapid_turbo has limit 2 (or add 3rd -> over-limit on switch).
        page.locator(".mode-tab[data-mode='image']").click()
        page.select_option("#task", label="Edit with references")

        # Synthesize OS Files drop (multi-file on tray -> appends in selection order, stops at limit=2 + reports partial).
        page.evaluate("""() => {
          const dt = new DataTransfer();
          const png = new Uint8Array([
            137,80,78,71,13,10,26,10,0,0,0,13,73,72,68,82,0,0,0,1,0,0,0,1,8,2,0,0,0,144,119,83,222,
            0,0,0,12,73,68,65,84,8,215,99,248,207,192,0,0,3,1,1,0,24,221,141,176,0,0,0,0,73,69,78,68,174,66,96,130
          ]);
          dt.items.add(new File([png], 'one.png', { type: 'image/png' }));
          dt.items.add(new File([png], 'two.png', { type: 'image/png' }));
          dt.items.add(new File([png], 'three.png', { type: 'image/png' }));
          $('attachment-chips').dispatchEvent(new DragEvent('drop', { bubbles: true, cancelable: true, dataTransfer: dt }));
        }""")
        page.wait_for_function("state.attachments.image_refs.length === 2")
        page.wait_for_function("$('toast-stack').textContent.includes('Added 2 of 3')")
        self.assertIn("2 of 2 references", page.locator("#ref-tray-count").inner_text())

        # Dropping a File directly onto filled Card #1 replaces ONLY Card #1 (does not append or bounce).
        page.evaluate("""() => {
          const dt = new DataTransfer();
          const png = new Uint8Array([
            137,80,78,71,13,10,26,10,0,0,0,13,73,72,68,82,0,0,0,1,0,0,0,1,8,2,0,0,0,144,119,83,222,
            0,0,0,12,73,68,65,84,8,215,99,248,207,192,0,0,3,1,1,0,24,221,141,176,0,0,0,0,73,69,78,68,174,66,96,130
          ]);
          dt.items.add(new File([png], 'replaced.png', { type: 'image/png' }));
          const card0 = document.querySelectorAll('.ref-card')[0];
          card0.dispatchEvent(new DragEvent('dragover', { bubbles: true, cancelable: true, dataTransfer: dt }));
          if (!card0.classList.contains('drop-replace')) throw new Error('missing drop-replace highlight');
          card0.dispatchEvent(new DragEvent('drop', { bubbles: true, cancelable: true, dataTransfer: dt }));
        }""")
        page.wait_for_function("state.attachments.image_refs[0]?.name.includes('replaced.png') && state.attachments.image_refs.length === 2")

        # Keyboard Alt+ArrowRight reorders Card 0 <-> Card 1 and preserves DOM/count.
        first_uid = page.evaluate("state.attachments.image_refs[0].uid")
        page.locator(".ref-card").nth(0).focus()
        page.keyboard.press("Alt+ArrowRight")
        page.wait_for_function("uid => state.attachments.image_refs[1].uid === uid", arg=first_uid)

        # AI Edit pins Original (#1), role lives on tray card #2, and switching to limit-1 model shows over-limit without truncating.
        self.open_image_action("AI Edit")
        page.locator(".media-card", has_text="second.png").drag_to(page.locator('#attachment-chips .ref-add-tile[data-attach-slot="image_refs"]'))
        page.wait_for_function("state.attachments.image_refs.length === 2")
        self.assertTrue(page.locator(".ref-card").nth(0).locator(".ref-drag-handle").is_hidden())
        role_sel = page.locator(".ref-card").nth(1).locator("select.ref-field")
        role_sel.select_option("character")
        self.assertEqual(page.evaluate("generationPayload().image_ref_meta[1].role"), "character")

        # Removing Original when >1 image leaves Missing Original placeholder, then drag-append fills it first.
        page.locator(".ref-card").nth(0).locator('[data-ctrl="remove"]').click()
        page.wait_for_function("state.attachments.image_refs[0]?.missing === true")
        page.locator(".media-card", has_text="first.png").drag_to(page.locator('#attachment-chips .ref-add-tile[data-attach-slot="image_refs"]'))
        page.wait_for_function("state.attachments.image_refs.length === 2 && !state.attachments.image_refs[0]?.missing")

        # Switching to a lower-limit model (limit=1) keeps all cards & flags Over limit instead of truncating.
        page.evaluate("""async () => {
          const m = state.models.find(x => x.model_type === 'regular');
          m.reference_limit = 1;
          m.editor = { kind: 'general', route: 'KI', limit: 1, limit_verified: true };
          await selectModel('regular');
        }""")
        page.wait_for_function("state.attachments.image_refs.length === 2 && document.querySelectorAll('.ref-card.over-limit').length === 1")
        self.assertTrue(page.locator("#generate-btn").is_disabled())

        # 16-reference tray stays scrollable & compact on narrow 480x800 viewport.
        page.set_viewport_size({"width": 480, "height": 800})
        page.select_option("#task", label="Edit with references")
        page.evaluate("""async () => {
          state.models.find(m => m.model_type === state.activeModel).reference_limit = null;
          state.models.find(m => m.model_type === state.activeModel).editor = { kind: 'general', route: 'I', limit: 16, limit_verified: false };
          state.attachments.image_refs = Array.from({ length: 16 }, (_, i) => ({ path: 'first.png', name: `r${i}.png` }));
          renderAttachmentChips();
        }""")
        page.wait_for_function("document.querySelectorAll('.ref-card').length === 16")
        tray_box = page.locator("#attachment-chips").bounding_box()
        self.assertIsNotNone(tray_box)
        self.assertLessEqual(tray_box["height"], 300)
        self.assertLessEqual(tray_box["width"], 480)
        self.assertTrue(page.evaluate("$('attachment-chips').scrollHeight > $('attachment-chips').clientHeight"))
        self.assertFalse(self.errors)

    def test_enhance_recovery(self):
        page = self.page
        page.locator(".mode-tab[data-mode='image']").click()
        page.select_option("#task", label="Edit with references")
        page.wait_for_function("!$('enhance-btn').disabled")
        page.evaluate("""() => {
          addReference({path:'first.png', name:'first.png'});
          addReference({path:'second.png', name:'second.png'});
          renderAttachmentChips();
        }""")
        replies = []
        requests = []

        def enhance(route):
            requests.append(route.request.post_data_json)
            route.fulfill(json={"prompt": replies.pop()})

        page.route("**/api/enhance", enhance)
        prompt = page.locator("#prompt-input")
        for response in ["<image1>", "@Image1", "@image 1", "@Img1", "[image 1]", "image #1", "image 1",
                         "photo 1", "picture 1", "reference 1", "image 1 and image 1", "صورة image 1",
                         "the first image", "the character", "nothing", "@Image2", "image 3",
                         "image 1:1", "image 1.5", "image 1 px", "image 1080p"]:
            prompt.fill("لون @Image1")
            replies.append(response)
            page.locator("#enhance-btn").click()
            page.wait_for_function("!$('enhance-btn').disabled")
            self.assertEqual(requests[-1]["prompt"], "لون image 1")
            self.assertNotIn("prompt_parts", requests[-1])
            if response in ["the first image","the character","nothing","@Image2","image 3",
                            "image 1:1","image 1.5","image 1 px","image 1080p"]:
                self.assertTrue(page.locator("#enhance-review").is_visible(), response)
                self.assertEqual(prompt.input_value(), "لون @Image1")
            else:
                self.assertEqual(prompt.input_value().count("@Image1"), 2 if "and" in response else 1, response)
        prompt.fill("literal image 1 plus @Image1")
        replies.append("image 1 plus literal image 1")
        page.locator("#enhance-btn").click()
        page.wait_for_selector("#enhance-review")
        page.get_by_text("Keep original prompt", exact=True).click()
        prompt.fill("use @Image1")
        replies.append("enhanced image 1")
        page.locator("#enhance-btn").click()
        page.wait_for_function("$('prompt-input').value === 'enhanced @Image1'")
        page.evaluate("moveReferenceCard(0,1)")
        page.locator("#undo-enhance").click()
        self.assertEqual(prompt.input_value(), "use @Image2")
        self.assertFalse(self.errors)

    def test_embedded_keyboard_and_preview(self):
        page = self.page
        page.goto(page.url + '?embedded=1')
        page.set_viewport_size({"width":420,"height":820})
        page.locator(".mode-tab[data-mode='image']").click()
        page.select_option("#task", label="Edit with references")
        page.wait_for_function("!$('enhance-btn').disabled")
        page.locator("#ref-tools summary").first.press("Enter")
        page.locator("#browse-history").press("Enter")
        page.locator("#previous-uploads button").first.press("Enter")
        page.locator(".ref-label").fill("Bag <b>x</b>")
        page.locator("#mention-hint").press("Enter")
        page.keyboard.type("bag")
        self.assertEqual(page.locator("#mention-picker b").count(),0)
        self.assertIn("Bag <b>",page.locator("#mention-picker").inner_text())
        page.keyboard.press("Enter")
        page.locator(".ref-badge").first.press("Enter")
        self.assertEqual(page.locator("#prompt-input").input_value().count("@Image1"),2)
        page.locator(".ref-mention-badge").press("Enter")
        self.assertEqual(page.evaluate("$('prompt-input').selectionEnd - $('prompt-input').selectionStart"),7)
        page.locator("#submitted summary").press("Enter")
        page.wait_for_function("$('submitted-text').innerText.includes('image 1 image 1')")
        self.assertFalse(self.errors)

    def test_preset_only_recreate_twice_and_stale_enhance(self):
        page = self.page
        saved = dict(model_type='rapid_turbo', media_type='image', task='Edit with references',
                     prompt='Use @Image1', resolution='80x80', fields={}, controls={}, loras=[],
                     prompt_parts=dict(authored='', preset='Use @Image1', custom=True, bindings={'1':'a'}),
                     attachments=dict(image_refs=[dict(path='first.png',name='first.png',uid='a',label='Bag'),
                                                  dict(path='second.png',name='second.png',uid='b')]))
        for _ in range(2):
            page.evaluate("saved => restoreSettings(saved, {})", saved)
            payload = page.evaluate("generationPayload()")
            self.assertEqual(payload['prompt'], 'Use image 1')
            self.assertEqual(payload['prompt_raw'], 'Use @Image1')
            self.assertEqual(payload['image_ref_meta'][0]['label'], 'Bag')
            saved['prompt_parts'] = payload['prompt_parts']
        pending = []
        page.route("**/api/enhance", lambda route: pending.append(route))
        for change in ['edit','move','task']:
            page.fill('#prompt-input','Use @Image1')
            with page.expect_request('**/api/enhance'):
                page.locator('#enhance-btn').click()
            page.wait_for_function("$('enhance-btn').disabled")
            if change == 'edit':
                page.fill('#prompt-input','Later edits')
            elif change == 'move':
                page.evaluate('moveReferenceCard(0,1)')
            else:
                page.select_option('#task',label='AI Edit')
            before = page.input_value('#prompt-input')
            route = pending.pop()
            self.assertNotIn('Use image 1 Use',route.request.post_data_json['prompt'])
            route.fulfill(json={'prompt':'Stale image 1'})
            page.wait_for_function("!$('enhance-btn').textContent.includes('Enhancing')")
            self.assertEqual(page.input_value('#prompt-input'), before)
        self.assertFalse(self.errors)

    def test_startup_with_saved_prompt_references(self):
        page = self.page
        page.evaluate("""recordPromptHistory({text:'Use @Image1', task:'Edit with references',
                         refs:[{name:'first.png', path:'first.png', label:'Bag'}]})""")
        for suffix in ("?embedded=1", ""):
            page.goto(page.url.split("?")[0] + suffix)
            page.wait_for_function("window.state?.activeModel && document.querySelectorAll('.media-card').length === 2")
            page.locator(".mode-tab[data-mode='image']").click()
            page.select_option("#task", label="Edit with references")
            page.click("#prompt-history-btn")
            self.assertIn("Restore with references", page.inner_text("#prompt-history-list"))
            self.assertFalse(self.errors)

    def test_saved_bindings_and_sets(self):
        page = self.page
        page.locator(".mode-tab[data-mode='image']").click()
        page.select_option("#task", label="Edit with references")
        page.wait_for_function("!$('enhance-btn').disabled")
        page.evaluate("""() => {
          addReference({path:'first.png',name:'Hero', label:'Hero'});
          addReference({path:'first.png',name:'Bag', label:'Bag'});
          inputsChanged();
        }""")
        page.locator("#ref-tools summary").last.click()
        for button, name in [('save-set','Pair'), ('rename-set','Duo')]:
            page.locator('#' + button).click()
            page.locator('#studio-dialog-input').fill(name)
            page.locator('#studio-dialog-ok').click()
        page.locator('#update-set').click()
        page.locator('#studio-dialog-ok').click()
        saved = page.evaluate("JSON.parse(localStorage['studio.referenceSets'])[0]")
        self.assertEqual(saved["name"], "Duo")
        self.assertNotEqual(saved["refs"][0]["uid"], saved["refs"][1]["uid"])
        page.locator('#prompt-input').fill('@Image1')
        page.evaluate("""() => {
          const record = () => recordPromptHistory({text:'@Image1', task:$('task').value, refs:structuredClone(state.attachments.image_refs)});
          record();
          moveReferenceCard(0,1);
          record();
        }""")
        for _ in range(2):
            page.locator('#load-set').click()
            page.locator('#studio-dialog-ok').click()
            self.assertEqual(page.locator('#prompt-input').input_value(), '@Image1')
        page.locator('#prompt-history-btn').click()
        page.get_by_text('Use text only', exact=False).first.click()
        self.assertEqual(page.locator('#prompt-input').input_value(), '@Image2')
        page.locator('#prompt-history-btn').click()
        page.get_by_text('Restore with references', exact=False).first.click()
        page.wait_for_function("state.attachments.image_refs[0].label === 'Bag'")
        self.assertEqual(page.locator('#prompt-input').input_value(), '@Image1')
        page.route('**/api/media-meta*', lambda route: route.fulfill(status=404, json={'detail':'missing'}))
        page.locator('#load-set').click()
        page.get_by_text('A saved reference is unavailable.', exact=False).wait_for()
        self.assertEqual(page.evaluate("state.attachments.image_refs[0].label"), 'Bag')
        self.assertFalse(self.errors)

    def test_mutation_bindings(self):
        self.page.locator(".mode-tab[data-mode='image']").click()
        self.page.select_option("#task", label="Edit with references")
        rows = self.page.evaluate("""() => {
          const refs = ['a','b','c'].map(uid => ({uid,path:'first.png'}));
          const text = '@Image2 @Image3 @Image2';
          const input = $('prompt-input');
          const results = {};
          for (const type of ['append','move','remove','replace','set','bulk','history','reuse','preset','restore']) {
            mutateRefs({type:'restore', refs});
            input.value = text;
            currentPatch().prompts.prompt = '';
            const reverse = [...refs].reverse();
            if (type === 'append') mutateRefs({type, change:r=>r.push({path:'first.png'})});
            if (type === 'move') moveReferenceCard(2,0);
            if (type === 'remove') {
              mutateRefs({type,index:1,change:r=>r.splice(1,1)});
              mutateRefs({type:'append',change:r=>r.push({path:'first.png'})});
            }
            if (type === 'replace') addReference({path:'second.png'},state.attachments.image_refs[1]);
            if (type === 'set') for (let i=0;i<2;i++) mutateRefs({type,refs:reverse});
            if (type === 'bulk') mutateRefs({type,refs:[{path:'first.png'}]});
            if (['history','reuse'].includes(type)) mutateRefs({type,text,origin:reverse});
            if (type === 'preset') {
              currentPatch().prompts.prompt = '@Image1';
              mutateRefs({type,refs:reverse,presetOrigin:reverse});
            }
            if (type === 'restore') mutateRefs({type,refs:reverse});
            results[type] = composePrompt().raw;
          }
          return results;
        }""")
        for kind, expected in dict(append='232', move='313', remove='M2 2 M2', replace='232',
                                   set='212', bulk='M2 M3 M2', history='212', reuse='212',
                                   preset='2121', restore='232').items():
            self.assertEqual(rows[kind].replace('@MissingImage','M').replace('@Image','').replace(' ',''),
                             expected.replace(' ',''), kind)

    def test_phase2_mentions_picker_reorder_submit_and_recreate(self):
        page = self.page

        # Mention picker must NOT open in non-mention tasks (e.g., Text to image or Image to image).
        page.locator(".mode-tab[data-mode='image']").click()
        page.select_option("#task", label="Text to image")
        page.locator("#prompt-input").type("Try @")
        self.assertTrue(page.locator("#mention-picker").is_hidden())
        page.select_option("#task", label="Edit with references")

        # Attach first.png (#1) and second.png (#2).
        page.locator(".media-card", has_text="first.png").drag_to(page.locator('#attachment-chips .ref-add-tile[data-attach-slot="image_refs"]'))
        page.wait_for_function("state.attachments.image_refs.length === 1")
        page.locator(".media-card", has_text="second.png").drag_to(page.locator('#attachment-chips .ref-add-tile[data-attach-slot="image_refs"]'))
        page.wait_for_function("state.attachments.image_refs.length === 2")

        # Email '@' does not open picker; word-boundary '@' opens picker and Enter inserts @Image2.
        prompt = page.locator("#prompt-input")
        prompt.fill("mail@Image1.com ")
        prompt.press("End")
        prompt.type("blend @")
        page.wait_for_function("!$('mention-picker').classList.contains('hidden')")
        page.keyboard.press("ArrowDown")
        page.keyboard.press("Enter")
        page.wait_for_function("$('prompt-input').value.includes('@Image2') && $('mention-picker').classList.contains('hidden')")

        # Enhance works with mentions; card #2 gets mentioned badge; caret inside @Image2 highlights card #2.
        self.assertFalse(page.locator("#enhance-btn").is_disabled())
        self.assertIn("mentioned ×1", page.locator(".ref-card").nth(1).inner_text())
        page.evaluate("""() => {
          const el = $('prompt-input');
          const idx = el.value.indexOf('@Image2');
          el.focus();
          el.setSelectionRange(idx + 3, idx + 3);
          el.dispatchEvent(new Event('click'));
        }""")
        page.wait_for_function("document.querySelectorAll('.ref-card')[1].classList.contains('mention-active')")

        # Repeated moves must retain the same target without a pending permutation.
        for direction, number in [("left", 1), ("right", 2), ("left", 1)]:
            page.locator(".ref-card").nth(2-number).locator(f'[data-ctrl="{direction}"]').click()
            self.assertIn(f"@Image{number}", prompt.input_value())

        # Submitting resolves @Image1 -> 'image 1' ONCE while preserving unresolved prompt_raw and matching image_refs[0].
        payload, queued = self.submit_image()
        self.assertIn("image 1", payload["prompt"])
        self.assertIn("@Image1", payload["prompt_raw"])
        self.assertEqual(payload["attachments"]["image_refs"], ["second.png", "first.png"])
        self.assertEqual([Path(p).name for p in queued["image_refs"]], ["second.png", "first.png"])

        # Prompt history recall includes unresolved @Image1, and missing mention @Image5 warns in #mention-status.
        page.locator("#prompt-history-btn").click()
        self.assertIn("@Image1", page.locator("#prompt-history-list").inner_text())
        page.locator("#prompt-history-btn").click()
        prompt.fill("Missing @Image5")
        page.wait_for_function("!$('mention-status').classList.contains('hidden') && $('mention-status').textContent.includes('@Image5')")

        # Recreate (restoreSettings) restores unresolved @Image2 + role/who metadata into tray.
        page.evaluate("""() => restoreSettings({
          model_type: 'rapid_turbo', media_type: 'image', task: 'AI Edit',
          prompt: 'Give @Image2 hat', resolution: '80x80', fields: {}, controls: {}, loras: [],
          attachments: {
            image_refs: [
              { name: 'first.png', path: 'first.png', uid: 'u1' },
              { name: 'second.png', path: 'second.png', role: 'character', uid: 'u2' },
            ]
          }
        }, {})""")
        page.wait_for_function("$('task').value === 'AI Edit' && $('prompt-input').value === 'Give @Image2 hat'")
        self.assertEqual(page.locator(".ref-card").nth(1).locator("select.ref-field").input_value(), "character")
        self.assertFalse(self.errors)

    def test_mentions_across_reference_tasks_and_model_gating(self):
        import io, wave
        page = self.page
        vid_refs_meta = dict(
            model_type="vid_refs", main_output=["video"], availability={"status": "available"},
            media_inputs={"image": {"start": True, "reference": True}, "video": {"control": True, "mask": True}},
        )
        vid_refs_def = dict(
            metadata=vid_refs_meta, model_type="vid_refs", no_lora=True, max_image_refs=4,
            guide_custom_choices={"choices": [["Control", "VG"]]},
            audio_prompt_type_sources={"choices": [["Audio", "A"]]},
            video_guide_outpainting=[0],
        )
        vid_noref_meta = dict(
            model_type="vid_noref", main_output=["video"], availability={"status": "available"},
            media_inputs={"image": {"start": True}},
        )
        vid_noref_def = dict(metadata=vid_noref_meta, model_type="vid_noref", no_lora=True)
        img_ctrl_meta = dict(
            model_type="img_ctrl", main_output=["image"], availability={"status": "available"},
            media_inputs={"image": {"reference": True}},
        )
        img_ctrl_def = dict(
            metadata=img_ctrl_meta, model_type="img_ctrl", no_lora=True, max_image_refs=4,
            guide_custom_choices_image={"choices": [["Control", "VG"]]},
            image_ref_choices={"choices": [["Main", "KI"], ["References", "I"]]},
        )
        extra_defs = {"vid_refs": vid_refs_def, "vid_noref": vid_noref_def, "img_ctrl": img_ctrl_def}
        orig_get_def = self.session.get_model_def.side_effect
        self.session.get_model_def.side_effect = lambda k: extra_defs[k] if k in extra_defs else orig_get_def(k)
        self.session.list_model_metadata.return_value.extend([vid_refs_meta, vid_noref_meta, img_ctrl_meta])

        wav_buf = io.BytesIO()
        with wave.open(wav_buf, "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000); w.writeframes(b"\x00\x00" * 4000)
        wav_path = self.service.upload_attachment("voice.wav", wav_buf.getvalue())["path"]

        page.reload()
        page.wait_for_function("window.state?.models?.some(m => m.model_type === 'vid_refs') && document.querySelectorAll('.media-card').length === 2")

        # 1. Animate an image without image_refs: start frame alone must NOT open mention picker.
        page.locator(".mode-tab[data-mode='video']").click()
        page.select_option("#task", label="Animate an image")
        page.evaluate("selectModel('vid_refs')")
        page.wait_for_function("state.activeModel === 'vid_refs' && state.schemas.has('vid_refs')")
        page.evaluate("""() => {
          state.attachments.image_start = { name: 'first.png', path: 'first.png', kind: 'image' };
          renderAttachmentChips();
        }""")
        prompt = page.locator("#prompt-input")
        prompt.fill("")
        prompt.type("Start @")
        self.assertTrue(page.locator("#mention-picker").is_hidden())

        # 2. Attach image_refs in Animate an image: @Image1 maps to image_refs[0] (not image_start).
        page.evaluate("""() => {
          state.attachments.image_refs = [
            { name: 'second.png', path: 'second.png', uid: 'r1' },
            { name: 'first.png', path: 'first.png', uid: 'r2' },
          ];
          renderAttachmentChips();
        }""")
        prompt.fill("")
        prompt.type("Animate with @")
        page.wait_for_function("!$('mention-picker').classList.contains('hidden')")
        picker_text = page.locator("#mention-picker").inner_text()
        self.assertIn("@Image1", picker_text)
        self.assertIn("second.png", picker_text)
        self.assertIn("@Image2", picker_text)
        page.keyboard.press("Enter")
        page.wait_for_function("$('prompt-input').value.includes('@Image1') && $('mention-picker').classList.contains('hidden')")
        payload, queued = self.submit_image()
        self.assertIn("image 1", payload["prompt"])
        self.assertIn("@Image1", payload["prompt_raw"])
        self.assertEqual(payload["attachments"]["image_start"], "first.png")
        self.assertEqual(payload["attachments"]["image_refs"], ["second.png", "first.png"])
        self.assertEqual([Path(p).name for p in queued["image_refs"]], ["second.png", "first.png"])

        # 3. Switching to a model that does not accept references blocks picker, warns, and never resolves mentions.
        page.evaluate("selectModel('vid_noref')")
        page.wait_for_function("state.activeModel === 'vid_noref' && state.schemas.has('vid_noref')")
        page.wait_for_function("!$('mention-status').classList.contains('hidden') && $('mention-status').textContent.includes('does not accept reference images')")
        prompt.fill("Try @Image1 and @")
        self.assertTrue(page.locator("#mention-picker").is_hidden())
        page.evaluate("""() => {
          state.attachments.image_refs = [];
          renderAttachmentChips();
        }""")
        prompt.fill("Keep @Image1 literal")
        self.assertTrue(page.locator("#generate-btn").is_disabled())
        self.assertEqual(page.evaluate("generationPayload().prompt"), "Keep @Image1 literal")

        # 4. Resolved mention N targets payload.attachments.image_refs[N-1] in Image to image, Edit a video, and Audio-driven video.
        page.locator(".mode-tab[data-mode='image']").click()
        page.select_option("#task", label="Image to image")
        page.evaluate("selectModel('img_ctrl')")
        page.wait_for_function("state.activeModel === 'img_ctrl' && state.schemas.has('img_ctrl')")
        page.evaluate("""() => {
          state.attachments.image_guide = { name: 'first.png', path: 'first.png', kind: 'image' };
          state.attachments.image_refs = [
            { name: 'first.png', path: 'first.png', uid: 'i1' },
            { name: 'second.png', path: 'second.png', uid: 'i2' },
          ];
          renderAttachmentChips();
        }""")
        prompt.fill("Blend guide with @Image2")
        p_i2i, q_i2i = self.submit_image()
        self.assertEqual(p_i2i["prompt"], "Blend guide with image 2")
        self.assertEqual(p_i2i["attachments"]["image_refs"][1], "second.png")
        self.assertEqual(Path(q_i2i["image_refs"][1]).name, "second.png")

        page.locator(".mode-tab[data-mode='video']").click()
        page.select_option("#task", label="Edit a video")
        page.evaluate("selectModel('vid_refs')")
        page.wait_for_function("state.activeModel === 'vid_refs'")
        page.evaluate(f"""() => {{
          state.attachments.video_guide = {{ name: 'clip.mp4', path: {self.guide!r}, kind: 'video' }};
          state.attachments.image_refs = [
            {{ name: 'first.png', path: 'first.png', uid: 'v1' }},
            {{ name: 'second.png', path: 'second.png', uid: 'v2' }},
          ];
          renderAttachmentChips();
        }}""")
        prompt.fill("Style clip from @Image2")
        p_vedit, q_vedit = self.submit_image()
        self.assertEqual(p_vedit["prompt"], "Style clip from image 2")
        self.assertEqual(p_vedit["attachments"]["image_refs"][1], "second.png")
        self.assertEqual(Path(q_vedit["image_refs"][1]).name, "second.png")

        page.select_option("#task", label="Audio-driven video")
        page.wait_for_function("$('task').value === 'Audio-driven video' && state.activeModel === 'vid_refs' && state.schemas.has('vid_refs')")
        page.evaluate(f"""() => {{
          state.attachments.audio_guide = {{ name: 'voice.wav', path: {wav_path!r}, kind: 'audio' }};
          state.attachments.image_refs = [
            {{ name: 'first.png', path: 'first.png', uid: 'a1' }},
            {{ name: 'second.png', path: 'second.png', uid: 'a2' }},
          ];
          renderAttachmentChips();
        }}""")
        prompt.fill("Speak with @Image2")
        p_aud, q_aud = self.submit_image()
        self.assertEqual(p_aud["prompt"], "Speak with image 2")
        self.assertEqual(p_aud["attachments"]["image_refs"][1], "second.png")
        self.assertEqual(Path(q_aud["image_refs"][1]).name, "second.png")
        self.assertFalse(self.errors)

    def test_ui_regressions_top_layer_menus_compare_and_recovery(self):
        import wave
        page = self.page
        root = Path(self.service.outputs_dir())

        # 1. Toast renders in Top Layer (:popover-open) while #lightbox is open, and Escape closes menu before Lightbox.
        page.locator(".media-card", has_text="first.png").press("Enter")
        page.wait_for_function("$('lightbox').open")
        page.locator("#lb-image-edit-menu .menu-trigger").click()
        popover = page.locator("#lb-image-edit-menu .menu-popover")
        self.assertTrue(popover.is_visible())
        box = popover.bounding_box()
        self.assertIsNotNone(box)
        self.assertGreaterEqual(box["y"], 0)
        self.assertGreaterEqual(box["x"], 0)
        self.assertLessEqual(box["x"] + box["width"], 1600)
        self.assertLessEqual(box["y"] + box["height"], 950)
        page.keyboard.press("Escape")
        self.assertTrue(page.evaluate("$('lightbox').open"))
        self.assertTrue(popover.is_hidden())
        page.locator(".lightbox-actions .compare-source-btn").wait_for()
        page.evaluate("state.lightboxItem.settings = { prompt: 'Copy me' }; $('lb-copy-prompt-btn').disabled = false;")
        page.locator("#lb-copy-prompt-btn").click()
        page.wait_for_function("$('toast-stack').matches(':popover-open') && /Prompt copied|Clipboard unavailable/.test($('toast-stack').textContent)")
        toast_box = page.locator("#toast-stack .toast").first.bounding_box()
        self.assertIsNotNone(toast_box)
        self.assertGreater(toast_box["height"], 10)
        page.keyboard.press("Escape")
        page.wait_for_function("!$('lightbox').open")

        # 2. Background WS preview with #follow unchecked does NOT close open .action-menu popovers.
        page.uncheck("#follow")
        page.locator("#image-edit-menu .menu-trigger").click()
        self.assertTrue(page.locator("#image-edit-menu .menu-popover").is_visible())
        job = dict(id="bg1", model_type="demo", status="running", progress=25, created_at=1)
        self.service._jobs["bg1"] = job
        self.service.publish({"type": "job", "job": job})
        self.service._job_callbacks("bg1", "image").on_preview(SimpleNamespace(image=self.clip.image))
        page.wait_for_function("$('live-mini').textContent.includes('25%')")
        self.assertTrue(page.locator("#image-edit-menu .menu-popover").is_visible())
        page.keyboard.press("Escape")

        # 3. Gallery Grid + Focus mode (via Space) keeps stage preview visible instead of hiding all children.
        page.locator("#gallery-layout-toggle").click()
        self.assertTrue(page.locator("#stage").evaluate("el => el.classList.contains('gallery-expanded')"))
        page.evaluate("document.activeElement?.blur()")
        page.keyboard.press("Space")
        self.assertTrue(page.locator("#stage").evaluate("el => el.classList.contains('focus')"))
        self.assertTrue(page.locator(".preview-stage").is_visible())
        page.keyboard.press("Escape")
        self.assertFalse(page.locator("#stage").evaluate("el => el.classList.contains('focus')"))
        page.locator("#gallery-layout-toggle").click()

        # 4. Prompt history popover stays within viewport/dock bounds and doesn't overflow right edge.
        page.evaluate("recordPromptHistory({text:'Bounded popover prompt', task:'Text to video', refs:[]})")
        page.locator("#prompt-history-btn").click()
        hist_box = page.locator("#prompt-history-list").bounding_box()
        self.assertIsNotNone(hist_box)
        self.assertGreaterEqual(hist_box["x"], 0)
        self.assertLessEqual(hist_box["x"] + hist_box["width"], 1600)
        page.keyboard.press("Escape")

        # 5. restoreSettings handles partial/legacy metadata without throwing.
        page.evaluate("""async () => {
          await restoreSettings({ model_type: 'rapid_turbo', media_type: 'image', task: 'Text to image', prompt: 'Legacy shot' }, {});
        }""")
        page.wait_for_function("$('prompt-input').value === 'Legacy shot' && state.activeModel === 'rapid_turbo'")

        # 6. Audio items disable Compare buttons & deduplicate context menu "Compare with another".
        with wave.open(str(root / "tone.wav"), "wb") as wav:
            wav.setparams((1, 2, 16000, 0, "NONE", "NONE"))
            wav.writeframes(bytes(16000))
        page.evaluate("window.testSocket.close()")
        page.locator(".media-card", has_text="tone.wav").wait_for()
        page.locator(".media-card", has_text="tone.wav").click()
        self.assertTrue(page.locator("#compare").is_disabled())
        page.locator(".media-card", has_text="tone.wav").click(button="right")
        self.assertEqual(page.locator("#card-context-menu button", has_text="Compare with another").count(), 1)
        page.keyboard.press("Escape")

        # 7. Missing-reference model shows quick "Remove @Image1" button in #mention-status.
        page.locator(".mode-tab[data-mode='video']").click()
        page.select_option("#task", label="Edit a video")
        page.fill("#prompt-input", "Describe @Image1")
        page.wait_for_function("!$('mention-status').classList.contains('hidden')")
        page.locator("#mention-status button", has_text="Remove @Image1").click()
        self.assertNotIn("@Image1", page.input_value("#prompt-input"))

        # 8. Reference tray drop with insertAfter moves Card 0 after Card 1.
        page.locator(".mode-tab[data-mode='image']").click()
        page.select_option("#task", label="Edit with references")
        page.evaluate("""() => {
          addReference({path:'first.png', name:'first.png', uid:'u1'});
          addReference({path:'second.png', name:'second.png', uid:'u2'});
          renderAttachmentChips();
        }""")
        page.evaluate("""() => {
          const cards = document.querySelectorAll('.ref-card');
          const dt = new DataTransfer();
          dt.setData('application/x-studio-index', '0');
          cards[1].dataset.insertAfter = '1';
          cards[1].dispatchEvent(new DragEvent('drop', { bubbles: true, cancelable: true, dataTransfer: dt }));
        }""")
        page.wait_for_function("state.attachments.image_refs[0].name === 'second.png' && state.attachments.image_refs[1].name === 'first.png'")
        self.assertFalse(self.errors)

    def test_upstream_vidu_s3_wearact_and_fsrcnn(self):
        page = self.page
        page.locator(".mode-tab[data-mode='video']").click()
        page.select_option("#task", label="Edit a video")
        page.evaluate(f"""async () => {{
          state.attachments.video_guide = {{ path: {self.guide!r}, name: 'clip.mp4' }};
          inputsChanged();
          await selectModel('vidu_edit');
        }}""")
        page.wait_for_function("$('video-edit-mode').value === 'UV'")

        # Adding 1 reference switches Vidu S3 Edit from UV -> UVI; removing switches back to UV.
        page.evaluate("""() => {
          addReference({ path: 'first.png', name: 'first.png' });
          inputsChanged();
        }""")
        page.wait_for_function("$('video-edit-mode').value === 'UVI'")
        page.evaluate("""() => {
          addReference({ path: 'second.png', name: 'second.png' });
          state.attachments.image_refs.push({ path: 'first.png', name: 'third.png' });
          inputsChanged();
        }""")
        page.wait_for_function("$('attention').textContent.includes('Maximum 2 images') && $('generate-btn').disabled")
        page.evaluate("""() => {
          state.attachments.image_refs = [];
          inputsChanged();
        }""")
        page.wait_for_function("$('video-edit-mode').value === 'UV'")

        # WearAct requires 1 reference image and exposes UVI.
        page.evaluate("selectModel('wearact_demo')")
        page.wait_for_function("$('video-edit-mode').value === 'UVI' && $('attention').textContent.includes('Add a reference image') && $('generate-btn').disabled")
        page.evaluate("""() => {
          addReference({ path: 'first.png', name: 'garment.png' });
          inputsChanged();
        }""")
        page.wait_for_function("!$('generate-btn').disabled")

        # FSRCNN catalog payload with extra 'realtime' key renders cleanly in Upscale dialog.
        page.route("**/api/postprocess/catalog*", lambda route: route.fulfill(
            status=200,
            content_type="application/json",
            body='{"image":[{"id":"fsrcnn","label":"FSRCNN","description":"Lightweight neural upscaler.","type":"spatial_upsampling","media":["image","video"],"realtime":true,"download_needed":true,"parameters":[{"name":"multiplier","type":"number","enum":[1.5,2],"required":true}]}],"video":[],"error":null}',
        ))
        page.locator(".mode-tab[data-mode='image']").click()
        if page.locator(".media-card.selected", has_text="first.png").count() == 0:
            page.locator(".media-card", has_text="first.png").click()
        page.locator("#image-enhance-menu .menu-trigger").click()
        page.locator("#image-enhance-menu [data-image-action='upscale']").click()
        page.wait_for_function("$('upscale-dialog').open && $('upscale-process').value === 'fsrcnn'")
        self.assertEqual(page.locator("#upscale-run-btn").text_content(), "Download & run")
        self.assertEqual(page.locator("[data-param-name='multiplier']").input_value(), "2")
        page.select_option("[data-param-name='multiplier']", "1.5")
        self.assertEqual(page.locator("[data-param-name='multiplier']").input_value(), "1.5")
        self.assertFalse(self.errors)

    def test_3d_preview_and_sidecar_pairing(self):
        page = self.page
        out_dir = self.service.outputs_dir()
        (out_dir / "model.glb").write_bytes(b"glTF\x02\x00\x00\x00")
        Image.new("RGB", (64, 64), "navy").save(out_dir / "model.png")
        (out_dir / "model_cameras.json").write_text("[]", encoding="utf-8")
        with patch("shared.utils.mesh_outputs.asset_summary", return_value={"kind": "mesh", "faces": 400, "vertices": 220, "textured": True, "frame_count": 1}), \
             patch("shared.utils.mesh_outputs.render_asset_views", return_value=[Image.new("RGBA", (64, 64), (40, 120, 200, 255))]):
            self.service.publish({"type": "gallery", "image": "model.glb"})
            page.locator(".media-card", has_text="model.glb").wait_for()
            # Paired model.png is hidden from gallery cards and rendered as model.glb thumbnail.
            self.assertEqual(page.locator(".media-card", has_text="model.png").count(), 0)
            self.assertEqual(page.locator(".media-card[data-id='model.glb'] img").count(), 1)

            page.wait_for_function("document.querySelector('#preview .mesh-preview') !== null")
            self.assertIn("400 faces", page.locator("#preview-video-info").text_content())

            # Clicking Front fetches /api/3d/view cleanly.
            with page.expect_response("**/api/3d/view*") as view_res:
                page.locator("#preview .mesh-angle-btn", has_text="Front").click()
            self.assertEqual(view_res.value.status, 200)

            # Lightbox also renders .mesh-preview and 3D Geometry details.
            page.locator("#inspect").click()
            page.wait_for_function("$('lightbox').open && document.querySelector('#lightbox-media .mesh-preview') !== null")
            self.assertIn("400 faces", page.locator("#lightbox-details").text_content())
            page.keyboard.press("Escape")
        self.assertFalse(self.errors)

    def test_persistent_queue_recovery_and_cancel_all(self):
        page = self.page
        page.locator("#queue-pill").click()
        page.wait_for_function("document.querySelector('#queue-section') && !$('queue-section').closest('.inspector')?.classList.contains('hidden')")

        # Cancel all stops active jobs cleanly.
        handles = []
        done_event = threading.Event()
        self.addCleanup(done_event.set)
        def fake_submit(*args, **kwargs):
            def wait_res():
                done_event.wait(5)
                return SimpleNamespace(success=False, generated_files=[], errors=["Cancelled"])
            h = SimpleNamespace(result=wait_res, cancel=done_event.set)
            handles.append(h)
            return h
        self.session.submit_task.side_effect = fake_submit
        page.select_option("#batch-select", "2")
        page.fill("#prompt-input", "Cancel batch test")
        page.locator("#generate-btn").click()
        page.wait_for_function("!$('cancel-all-jobs').classList.contains('hidden') && !$('cancel-all-jobs').disabled")
        with page.expect_response("**/api/jobs/cancel-all") as cancel_res:
            page.locator("#cancel-all-jobs").click()
        self.assertEqual(cancel_res.value.status, 200)
        self.assertEqual(cancel_res.value.json()["count"], 2)

        # Failed postprocess job persists recovery snapshot across page.reload().
        from postprocessing import catalog
        img_procs = [{"id": "lanczos", "label": "Lanczos", "description": "Fast resize",
                      "type": catalog.PROCESS_TYPE_SPATIAL_UPSAMPLING, "media": ["image"], "download_needed": False,
                      "parameters": [{"name": "multiplier", "type": "number", "enum": [2], "required": True}]}]
        self.service.list_postprocesses = lambda: {"image": img_procs, "video": [], "error": None}
        self.enterContext(patch.object(catalog, "find_processes", return_value=img_procs))
        self.enterContext(patch.object(catalog, "build_process_value", return_value="lanczos2"))
        self.session.submit_media_postprocessing.return_value = SimpleNamespace(
            result=lambda: SimpleNamespace(success=False, generated_files=[], errors=["Simulated upscale error"]),
            cancel=lambda: None,
        )
        page.locator(".mode-tab[data-mode='image']").click()
        page.locator("#image-enhance-menu .menu-trigger").click()
        page.locator("#image-enhance-menu [data-image-action='upscale']").click()
        page.wait_for_function("$('upscale-dialog').open")
        with page.expect_response("**/api/postprocess") as pp_res:
            page.locator("#upscale-run-btn").click()
        self.assertEqual(pp_res.value.status, 200)
        pp_id = pp_res.value.json()["jobs"][0]["id"]
        page.wait_for_function(f"state.jobs.find(j => j.id === {pp_id!r})?.status === 'error'")

        page.reload()
        page.wait_for_function("window.state?.schemas.size > 0")
        page.locator("#queue-pill").click()
        page.wait_for_function("document.querySelectorAll('#job-list .job-actions button').length >= 2")
        page.locator("#job-list .job-actions button", has_text="Edit settings").first.click()
        page.wait_for_function("$('upscale-dialog').open && $('upscale-process').value === 'lanczos'")
        self.assertFalse(self.errors)

    def test_audio_and_voice_postprocess_tools(self):
        import wave
        from postprocessing import catalog
        page = self.page
        root = self.service.outputs_dir()
        with wave.open(str(root / "tone.wav"), "wb") as wav:
            wav.setparams((1, 2, 16000, 0, "NONE", "NONE"))
            wav.writeframes(bytes(16000))
        (root / "clip_pp.mp4").write_bytes(self.clip.video)

        audio_procs = [{"id": "remove_vocals", "label": "Remove Vocals", "description": "Strip vocals",
                        "type": catalog.PROCESS_TYPE_AUDIO_EDIT, "media": ["audio"], "download_needed": False, "parameters": []}]
        voice_procs = [{"id": "seedvc_one_speaker", "label": "Replace Voice", "description": "Swap speaker",
                        "type": catalog.PROCESS_TYPE_VOICE_REPLACEMENT, "media": ["video"], "download_needed": False,
                        "parameters": [{"name": "voice_sample_media_id", "type": "string", "required": True}]}]
        self.service.list_postprocesses = lambda: {"image": [], "video": voice_procs, "audio": audio_procs, "error": None}
        self.enterContext(patch.object(catalog, "find_processes",
                                       side_effect=lambda kind, pid, **kw: [p for p in (audio_procs if kind == "audio" else voice_procs) if p["id"] == pid]))
        self.session.submit_audio_postprocessing.return_value = SimpleNamespace(
            result=lambda: SimpleNamespace(success=True, generated_files=[str(root / "tone.wav")], errors=[]),
            cancel=lambda: None,
        )

        self.service.publish({"type": "gallery", "image": "tone.wav"})
        page.locator(".media-card", has_text="tone.wav").wait_for()
        page.wait_for_function("!$('audio-enhance-btn').classList.contains('hidden')")
        page.locator("#audio-enhance-btn").click()
        page.wait_for_function("$('upscale-dialog').open && $('upscale-title').textContent === 'Audio tools'")
        with page.expect_response("**/api/postprocess") as audio_res:
            page.locator("#upscale-run-btn").click()
        self.assertEqual(audio_res.value.status, 200)
        self.session.submit_audio_postprocessing.assert_called_once()
        pp_id = audio_res.value.json()["jobs"][0]["id"]
        page.wait_for_function(f"state.jobs.find(j => j.id === {pp_id!r})?.status === 'done'")
        page.locator("#upscale-dialog").wait_for(state="hidden")

        self.service.publish({"type": "gallery", "image": "clip_pp.mp4"})
        page.locator(".media-card", has_text="clip_pp.mp4").wait_for()
        page.wait_for_function("!$('video-enhance-menu').classList.contains('hidden')")
        page.locator("#video-enhance-menu .menu-trigger").click()
        page.locator("#video-enhance-menu [data-video-action='voice-tools']").click()
        page.wait_for_function("$('upscale-dialog').open && $('upscale-title').textContent === 'Voice & Audio tools'")
        self.assertTrue(page.locator("#pair-row").evaluate("el => el.classList.contains('hidden')"))
        self.assertEqual(page.locator("[data-param-name='voice_sample_media_id'][data-media-kind='audio']").count(), 1)
        page.keyboard.press("Escape")
        self.assertFalse(self.errors)

    def test_action_parity_mask_painter_zoom_and_keyboard_a11y(self):
        import wave
        from postprocessing import catalog
        page = self.page
        root = self.service.outputs_dir()
        with wave.open(str(root / "ref_tone.wav"), "wb") as wav:
            wav.setparams((1, 2, 16000, 0, "NONE", "NONE"))
            wav.writeframes(bytes(8000))

        img_inpaint_meta = dict(model_type="regular", main_output=["image"], availability={"status": "available"},
                                media_inputs={"image": {"reference": True, "control": True, "mask": True}})
        orig_get_def = self.session.get_model_def.side_effect
        regular_def = dict(orig_get_def("regular"), inpaint_support=True, metadata=img_inpaint_meta)
        self.session.get_model_def.side_effect = lambda k: regular_def if k == "regular" else orig_get_def(k)
        page.reload()
        page.wait_for_function("window.state?.models?.some(m => m.model_type === 'regular' && m.capabilities?.inpaint)")

        # 1. Verify preview / lightbox / history context-menu parity & capability guards.
        page.locator("#preview-more-menu .menu-trigger").click()
        page.wait_for_function("!$('preview-more-menu').querySelector('.menu-popover').classList.contains('hidden')")
        self.assertTrue(page.locator("#preview-variation-btn").is_visible())
        page.keyboard.press("Escape")

        self.assertEqual(page.locator("#lb-image-edit-menu [data-image-action='add-ref']").count(), 1)
        for act in ("continue-current", "save-frame", "last-frame-edit"):
            self.assertEqual(page.locator(f"#lb-video-edit-menu [data-video-action='{act}']").count(), 1)

        card = page.locator(".media-card", has_text="first.png")
        card.click(button="right")
        page.wait_for_function("!$('card-context-menu').classList.contains('hidden')")
        ctx_text = page.locator("#card-context-menu").inner_text()
        self.assertIn("Edit", ctx_text)
        page.keyboard.press("Escape")
        page.wait_for_function("$('card-context-menu').classList.contains('hidden')")

        # Audio preview + lightbox "Use as audio ref" and non-AV variation button.
        self.service.publish({"type": "gallery", "image": "ref_tone.wav"})
        page.locator(".media-card", has_text="ref_tone.wav").wait_for()
        page.wait_for_function("!$('audio-use-ref-btn').classList.contains('hidden')")
        page.locator("#inspect").click()
        page.wait_for_function("$('lightbox').open")
        self.assertTrue(page.locator("#lb-audio-use-ref-btn").is_visible())
        self.assertTrue(page.locator("#lb-variation-btn").is_visible())
        page.locator("#lb-audio-use-ref-btn").click()
        page.wait_for_function("state.attachments.audio_guide?.name === 'ref_tone.wav' && !$('lightbox').open")

        # 2. Mask Painter zoom/fit & live brush cursor via real UI Inpaint action.
        page.locator(".media-card", has_text="first.png").click()
        page.wait_for_function("document.querySelector('.media-card.selected')?.textContent.includes('first.png')")
        page.locator("#image-edit-menu .menu-trigger").click()
        page.wait_for_function("!$('image-edit-menu').querySelector('.menu-popover').classList.contains('hidden')")
        page.locator("#image-edit-menu [data-image-action='inpaint']").click()
        page.wait_for_function("$('mask-painter').open")
        self.assertEqual(page.locator("#mask-zoom-label").inner_text(), "100%")
        page.locator("#mask-zoom-in").click()
        self.assertEqual(page.locator("#mask-zoom-label").inner_text(), "125%")
        self.assertIn("scale(1.25)", page.locator("#mask-canvas-wrap").evaluate("el => el.style.transform"))
        page.locator("#mask-zoom-fit").click()
        self.assertEqual(page.locator("#mask-zoom-label").inner_text(), "100%")
        box = page.locator("#mask-draw-canvas").bounding_box()
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        page.wait_for_function("!$('mask-cursor').classList.contains('hidden')")
        self.assertEqual(page.locator("#mask-cursor").evaluate("el => el.style.width"), "44px")
        page.keyboard.press("Escape")
        page.wait_for_function("!$('mask-painter').open")

        # 3. Keyboard navigation & ARIA polish: action menu, ArrowRight guard, mention picker, upscale listbox.
        page.wait_for_function("document.querySelector('.media-card.selected')?.textContent.includes('first.png')")
        trigger = page.locator("#image-edit-menu .menu-trigger")
        trigger.focus()
        page.keyboard.press("ArrowRight")
        self.assertTrue(page.evaluate("document.querySelector('.media-card.selected')?.textContent.includes('first.png')"))

        trigger.click()
        page.wait_for_function("!$('image-edit-menu').querySelector('.menu-popover').classList.contains('hidden')")
        page.keyboard.press("ArrowDown")
        self.assertEqual(page.evaluate("document.activeElement?.getAttribute('role')"), "menuitem")
        page.keyboard.press("Escape")
        page.wait_for_function("$('image-edit-menu').querySelector('.menu-popover').classList.contains('hidden')")
        self.assertTrue(page.evaluate("document.activeElement === $('image-edit-menu').querySelector('.menu-trigger')"))

        page.select_option("#task", label="Edit with references")
        page.evaluate("""() => {
          state.attachments.image_refs = [
            { name: 'first.png', path: 'first.png', uid: 'm1' },
            { name: 'second.png', path: 'second.png', uid: 'm2' },
          ];
          renderAttachmentChips();
        }""")
        prompt = page.locator("#prompt-input")
        prompt.fill("")
        prompt.type("Mix @")
        page.wait_for_function("!$('mention-picker').classList.contains('hidden')")
        self.assertEqual(prompt.get_attribute("aria-activedescendant"), "mention-opt-0")
        page.keyboard.press("ArrowDown")
        self.assertEqual(prompt.get_attribute("aria-activedescendant"), "mention-opt-1")
        page.keyboard.press("Escape")
        self.assertIsNone(prompt.get_attribute("aria-activedescendant"))

        img_procs = [
            {"id": "lanczos", "label": "Lanczos", "description": "Fast resize",
             "type": catalog.PROCESS_TYPE_SPATIAL_UPSAMPLING, "media": ["image"], "download_needed": False, "parameters": []},
            {"id": "realesrgan_x2", "label": "Real-ESRGAN", "description": "Photo upscale",
             "type": catalog.PROCESS_TYPE_SPATIAL_UPSAMPLING, "media": ["image"], "download_needed": False, "parameters": []},
        ]
        self.service.list_postprocesses = lambda: {"image": img_procs, "video": [], "error": None}
        page.locator("#image-enhance-menu .menu-trigger").click()
        page.locator("#image-enhance-menu [data-image-action='upscale']").click()
        page.wait_for_function("$('upscale-dialog').open && document.querySelectorAll('#upscale-cards .upscale-card').length === 2")
        self.assertEqual(page.locator("#upscale-cards .upscale-group-head").first.get_attribute("role"), "presentation")
        page.locator("#upscale-cards .upscale-card").first.focus()
        page.keyboard.press("ArrowDown")
        self.assertEqual(page.locator("#upscale-cards .upscale-card").nth(1).get_attribute("aria-selected"), "true")
        page.keyboard.press("Escape")
        self.assertFalse(self.errors)

    def test_enhance_quality_submenus_submit_and_no_dialog(self):
        Image.new("RGB", (64, 64), "#556677").save(Path(self.service.outputs_dir()) / "enhance_src.png")
        page = self.page
        self.service.publish({"type": "gallery", "image": "enhance_src.png"})
        self.assertEqual(page.locator("#enhance-dialog").count(), 0)
        submitted = []
        self.service.enhance_quality_catalog = lambda: {
            "presets": [
                {
                    "id": "realistic",
                    "label": "Realistic",
                    "best": "Cleaner photo, same size.",
                    "engines": [
                        {"id": "faithful", "label": "Faithful & fast", "best": "Fast", "default": True,
                         "download_needed": False, "available": True, "note": ""},
                        {"id": "cleanest", "label": "Cleanest", "best": "Sharp", "default": False,
                         "download_needed": None, "available": False, "note": "Processor not enabled"},
                    ],
                },
                {
                    "id": "animation",
                    "label": "Animation",
                    "best": "Clean lines.",
                    "engines": [
                        {"id": "animation_fibo", "label": "Clean animation", "best": "Crisp", "default": True,
                         "download_needed": True, "download_size_bytes": 1024, "available": True, "note": ""},
                    ],
                },
            ]
        }
        self.service.enhance_quality = lambda payload: (submitted.append(dict(payload)) or {"jobs": []})

        page.wait_for_function("document.querySelector('.media-card.selected')?.textContent.includes('enhance_src.png')")
        page.locator("#image-enhance-menu .menu-trigger").click()
        eq_btn = page.locator("#image-enhance-menu .enhance-quality-sub-wrap > button")
        eq_btn.click()
        page.wait_for_function("document.querySelectorAll('#image-enhance-menu .enhance-quality-sub [data-enhance-preset]').length === 2")
        # Adjust inline strength slider without closing the menu.
        slider = page.locator("#image-enhance-menu .enhance-menu-strength input[type='range']")
        slider.fill("75")
        slider.dispatch_event("input")
        # Open Realistic submenu and check disabled state for unavailable engine.
        page.locator("#image-enhance-menu .enhance-quality-sub [data-enhance-preset='realistic']").click()
        page.wait_for_function("!document.querySelector('#image-enhance-menu .enhance-quality-sub [data-enhance-engine=\"faithful\"]')?.closest('.menu-sub').classList.contains('hidden')")
        self.assertTrue(page.locator("#image-enhance-menu .enhance-quality-sub [data-enhance-engine='cleanest']").is_disabled())
        page.locator("#image-enhance-menu .enhance-quality-sub [data-enhance-engine='faithful']").click()
        page.wait_for_timeout(150)
        self.assertEqual(len(submitted), 1)
        self.assertEqual(submitted[0]["path"], "enhance_src.png")
        self.assertEqual(submitted[0]["preset"], "realistic")
        self.assertEqual(submitted[0]["engine"], "faithful")
        self.assertEqual(submitted[0]["strength"], 75)
        self.assertFalse(self.errors)
