# AI Agent Guidelines — WanGP Studio

Follow these rules whenever making changes to **WanGP Studio** (`plugins/studio/`):

## 1. Scope & Architecture
- **Keep edits strictly inside `plugins/studio/`**. Do **not** modify core Wan2GP files (`wgp.py`, `models/`, `shared/`, `postprocessing/`, etc.) unless the user explicitly asks to change core Wan2GP.
- Prefer using Wan2GP's existing native session APIs, model capabilities, and post-processors via `plugins/studio/service.py`.

## 2. Start with the current checkout

- Confirm the target in [plugin_info.json](plugin_info.json) and [plugin.py](plugin.py). This checkout is **Studio Dev**, mounted at `/studio-dev`. Check the standalone page and the embedded tab when changing navigation, layout or asset URLs. Keep API and asset paths relative to the plugin.
- Run `git status -sb`, inspect staged and unstaged diffs, and read the relevant [README](README.md) section and latest [changelog](CHANGELOG.md) entries. Preserve existing work, including untracked files. Check old review findings against today's code before acting.
- For roadmap work, check the [development tracker](ROADMAP.md#development-tracker) and the relevant phase before implementation. Update its status, version and verification evidence or remaining work as progress changes.
- For Studio Pipelines, read the [full design and implementation guide](PIPELINES-DESIGN.md), [Phase 1 scope](PIPELINES-ROADMAP.md#first-release) and [implementation handoff](PIPELINES-ROADMAP.md#implementation-handoff). Check the milestone tracker before resuming. Keep the main tracker and milestone evidence in sync.
- For a review or plan, explain the cause and proposed changes. Wait for implementation approval if the user asked for a plan first. For a fix, reproduce the failure, trace the actual request and add a regression that would catch it.
- Read local WanGP handlers and session code as needed. Keep compatibility logic in Studio. Avoid modifying shared model definitions, installed weights, presets, outputs or other plugins during testing.

## 3. Follow the complete task flow

Start with a concrete example, such as opening a gallery image, choosing a tool, switching models and pressing Generate. Check each boundary the change affects.

| Boundary | What to verify |
|---|---|
| Catalog | In [service.py](service.py), trace model metadata through `_editor`, `_capabilities_for` and `list_catalog`. Check the local handler and pipeline for actual accepted modes, input order and limits. |
| Composer | In [app.js](web/js/app.js), check task definitions, `slotCapKey`, `modelCompatibility`, `pickDefaultModel` and `setMode`. Keep media → task → compatible model as the normal workflow. |
| Controls | Wire every new [HTML](web/index.html) control to an event, state, reset/default behavior and payload where applicable. Check gallery and lightbox actions, task switching, draft recovery and narrow layouts in [studio.css](web/css/studio.css). Keep the preview action bar (`.image-actions`) compact, grouped and tidy across **all** media types (image, video, audio, speech, 3D and any future types) — at most ~8 top-level controls per media type (e.g. primary quick action(s), `Edit ▾`, `Enhance ▾` / `Tools ▾`, `Use in ▾` / `Frames ▾`, `Load settings`, `More ▾`, `Details`, divider, `Delete`). Never pile flat buttons onto `.image-actions`; place new actions inside the appropriate grouped popover (`Edit ▾`, `Enhance ▾` / `Tools ▾`, `Use in ▾` / `Frames ▾`, `More ▾`, or a matching grouped menu for other media types) and mirror them cleanly in the Lightbox and History card context menu. |
| Request | Compare `outputRequest()` and `generationPayload()` with the request schema in [api.py](api.py). Confirm the API retains new fields and the backend consumes them. Validate direct API calls too. |
| Sizing and submission | Trace `preview_output` → `_resolve_output` and `_prepare_settings` → `generate`. Compare the displayed size, submitted settings and actual output. A size preview must not generate media or write masks. |
| Completion | Check progress, live previews, cancellation, errors, gallery refresh and **Load settings**. Follow `_watch_job`, `_save_sources` and `image_settings` through the browser's `restoreSettings()`. |

### Model selection and limits

- Separate **compatible**, **installed**, **partially installed** and **missing**. Check Installed, Favorites and search filters before diagnosing a missing model. A weight file alone does not establish that all dependencies are present.
- Respect a remembered compatible model. Use capabilities, availability and speed for general recommendations. Reserve model-specific behavior for verified requirements or explicitly named workflows such as Viggle.
- Use declared limits first and verified handler fallbacks where necessary. Distinguish hard input constraints from training guidance. Count the original when the model does. Keep picker, add/replace controls and backend validation consistent. Never guess a family limit from its name.
- Use the selected model's resolution budget, allowed sizes, block alignment and minimum area. For user-adjustable recommendations, show the expected risk and allow the request. Reject invalid or unsafe input. Explain any required resizing in the readout. Preserve small sources unless the task intentionally resizes them, as Character Swap does.
- Keep native and masked outpainting ahead of experimental general editors. Exclude dedicated swap, layer and cutout models from unrelated tasks. Do not assume all reference editors support masks, denoising or selected-size generation.

### Settings, media and job safety

- The current task owns its attachments. Clear stale preset media and associated flags before applying current inputs. Preserve reference order, custom settings, LoRAs and user overrides unless the task explicitly owns a value. Check a preset created in a different task.
- Resolve paths through Studio's safe-file helpers. Respect gallery revisions, EXIF orientation, pixel limits and missing-source recovery. Never overwrite the original. Only clean up temporary files owned by the job, including on cancellation and exceptions.
- Keep the preview visible during generation when possible. Respect Follow generation and manual browsing. For composites, check intermediate frames, the final blend, cancellation and reconnect. Use [upscale.py](upscale.py) and [outpaint.py](outpaint.py) as examples.
- For derived results, export WanGP settings using the native session with the actual seed and final dimensions. Verify that `has_wangp_settings` and `read_media_settings` accept the result. Keep source paths and task-specific choices in local `.studio-sources` links. Restore the user's prompt without duplicating generated instructions.
- Test a round trip from gallery → task → generation → **Load settings** → next payload. Compare model, prompt, seed, source order, framing, task options and overrides. Existing outputs may lack newer metadata. Keep their fallback behavior usable.

## 4. Documentation & Version Updates (Required)
Whenever you add, modify, or fix features, UI workflows, settings, or API endpoints:

1. **Update [`README.md`](README.md)**:
   - Document any new or changed tasks, buttons/menus, contextual panels, shortcuts, or API endpoints.
   - Keep the Architecture & File Map table up to date if files are added or renamed.
2. **Bump the Version in [`plugin_info.json`](plugin_info.json)**:
   - Increment `"version"` (`0.X.Y`): bump the **minor** version for new features/UI additions, or the **patch** version for bug fixes.
3. **Update [`CHANGELOG.md`](CHANGELOG.md)**:
   - Add a new section at the top (`## vX.Y.Z (YYYY-MM-DD)`) summarizing every feature, fix, and test change.
   - When committing, record or update the commit hash next to the version heading where applicable.

## 5. Verification Before Finishing or Committing
Run these checks in the repository root (`e:\pinokio\api\wan2gp.git\app`) after code edits:

```powershell
env\Scripts\python.exe -m py_compile plugins\studio\__init__.py plugins\studio\plugin.py plugins\studio\service.py plugins\studio\api.py plugins\studio\upscale.py plugins\studio\outpaint.py plugins\studio\video.py plugins\studio\soundtrack.py plugins\studio\download_size.py plugins\studio\tests\test_studio.py plugins\studio\tests\test_studio_ui.py
node --check plugins\studio\web\js\app.js
env\Scripts\python.exe -m unittest plugins.studio.tests.test_studio
env\Scripts\python.exe -u -m unittest plugins.studio.tests.test_studio_ui
```

- Add or update regression tests in [`tests/test_studio.py`](tests/test_studio.py) for backend behavior changes.

- Run all four commands on the **final tree** after code changes. Check each exit code. Compile any other changed Python modules too. Run targeted tests while iterating, then repeat the full checks after the last fix.
- For UI changes, add or update [Playwright tests](tests/test_studio_ui.py) using the isolated catalog/session. Interact with real controls and assert the outgoing payload and queued settings. Check disabled states, errors and browser console failures. A skipped suite is not a pass.
- For visual changes, inspect the affected screens at desktop and narrow widths. Check both themes, clipping, scrolling and keyboard access. Reload the correct Studio Dev instance when checking changed assets. Avoid interrupting active jobs.
- Distinguish simulated outputs, real catalog/metadata checks and real GPU inference in the report. Only claim render quality after inspecting actual output. Report skipped checks, known limitations and any restart needed. Never hardcode historical test counts into acceptance criteria.
- For guidance-only edits, verify links, command paths and the diff. These edits do not require a plugin version bump.

## 6. Git Hygiene
- Only stage `plugins/studio/` files for Studio commits (`git status -sb`).
- Never stage or commit unrelated local plugins (`plugins/ImageSuite-Wan2GP/`, `plugins/Refmods-Studio-For-WanGP/`, `plugins/Video-Editor-For-WanGP/`) or local helper scripts (`pull_latest_main.bat`).
- Review `git diff --check`, `git diff --cached --check` and `git diff --cached --stat` before committing. Stage explicit paths. Include new modules and tests, exclude generated media, caches and local configuration.
- Before an authorized push, verify `git remote -v`, the current branch and its tracking branch. The development target is **omar92/WanGP_QOL**. A routine Studio Dev push does not authorize publishing to the separate public WanGP-Studio repository or pushing to Wan2GP upstream.
- After pushing, confirm the remote branch points at the intended commit. Report the commit, destination, verification results and any remaining local changes.
