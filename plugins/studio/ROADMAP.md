# WanGP Studio • A creator’s roadmap
Created 16 December 2026 · Studio Dev v0.34.0 baseline · No release dates assigned

The goal is to go from an idea to a finished, shareable clip without losing your original work or learning a professional editing suite.

Use the phase numbers below to track development. Older codes in parentheses connect to the original notes. Each phase describes a target outcome and may include features already partly available. See the [changelog](CHANGELOG.md) for shipped changes.

## What you can do at each milestone

| After | What you can finish |
|---|---|
| 2 | Choose the right enhancement, understand settings and recover from failures. |
| 5 | Find the best frame, remove a bad ending and reframe a clip for a phone. |
| 8 | Enhance, compare and export a finished single shot. Review readiness for the plugin catalog here. |
| 11 | Generate music, reuse a narrator and mix sound with a video. |
| 14 | Assemble several shots, change timing and process groups of files. |
| 18 | Inspect 3D assets, organize a project and trace its earlier versions. |
| 20 | Repair selected video problems and back up your setup. |
| 21 | Pick optional improvements from real usage. This is a backlog, not a release requirement. |

**Example project.** You generate three shots of a cat returning home. One has a bad ending. Trim it, take the last good frame into the next generation, smooth the motion, compare, then join the shots. Add one soundtrack across the joined video and export an MP4. Development order and the order you use the tools can differ.

## How Studio should feel

- Choose media, then a task, then a compatible model. Keep the selected model when it still works.
- Keep the preview bar compact. Put actions in Edit, Enhance / Tools, Use in / Frames and More. Show Join when several clips are selected. Mirror relevant actions in Details (Lightbox) and History.
- Start with sensible defaults and one main action. Use Advanced for exact numbers. Reuse one player, one frame picker, one Audio tool and one enhancement dialog.
- Show the expected change before running and measured results afterward. Give estimates only with a reliable basis. A missing value stays unknown.
- Keep originals. Save a new result. Respect manual browsing while jobs run. Restore settings and sources whenever available.

## Development tracker

Update the relevant row when work starts, pauses or finishes. Use **Planned**, **In progress**, **Blocked**, **In review** or **Done**. Keep optional experiments separate. Record the remaining work or blocker for partial phases. Mark a phase Done only after checking its acceptance criteria. Include the version and a link to verification notes or the relevant changelog entry. A completed phase does not imply public release.

| Phase | User outcome | Status | Version | Verification or remaining work |
|---|---|---|---|---|
| [Pipelines Phase 4](PIPELINES-ROADMAP.md#phase-4) | Phase 4A–G UI/UX redesign: mint editor shell, redesigned cards/wires, Inspector tabs & model cards, wiring/groups/minimap, execution drawer & viewer, visual library & form builder, autosave & publish diff | In review | 0.74.0 | Implemented in `v0.74.0` with targeted backend test (`test_pipeline_phase4_rerun_reason_save_intermediate_and_draft_conflict`). Full Playwright & manual verification pending. |
| [Pipelines Phase 3](PIPELINES-ROADMAP.md#phase-3) | Preview and force controls, groups, child progress, timings, thumbnails and input organization | In review | 0.73.0 | Manual checks pending |
| [Pipelines Phase 2](PIPELINES-ROADMAP.md#phase-2-plan) | Specialist edit, AI upscale, interpolation, grab frame, soundtrack, outpaint, prompt enhancer, rich inputs, JSON import/export, and nested pipelines | In review | 0.73.0 | [Stabilization](PIPELINES-ROADMAP.md#phase-2e) implemented. Manual checks pending. |
| [Pipelines Phase 1](PIPELINES-ROADMAP.md) | Publish reusable image and video tasks with custom inputs and standard upscaling | Done | 0.68.0 | [Milestone evidence](PIPELINES-ROADMAP.md#tracking-and-verification) · Closed after verified GPU smoke, native round trip, AI Edit node (`v0.65.0`), and UI/UX polish (`v0.66.0`–`v0.68.0`). |
| Lip Reading Phase 7A | Multi-speaker workspace, multi-lane timeline, safe reanalysis & multi-voice dubbing | In review | 0.62.0 | [Phase 7A changelog](CHANGELOG.md#v0620-2026-12-18) · Unit, API, Playwright multi-speaker/dubbing regressions, real CUDA two-speaker recognition on `.lipread/conversation.mp4`, and real two-voice `zonos3_mini` overlapping dubbing passed; manual anchors & tracking across scene cuts remain user-guided |
| Lip Reading Phase 6 | Recognition accuracy research, audit & baseline benchmarking (implementation deferred) | Deferred | - | [Phase 6 research & baseline audit](PHASE-6-RESEARCH.md) · Deferred in favor of Phase 7A multi-speaker fun workflow |
| Lip Reading Phase 5 | Automatic phrase segmentation, interactive subtitle lane, zoom & editing | In review | 0.61.4 | [Transactional timestamps & blur-safe DOM](CHANGELOG.md#v0614-2026-12-18) · [Same-face ghost dedup](CHANGELOG.md#v0613-2026-12-18) · [Phase 5 UI bug fixes](CHANGELOG.md#v0612-2026-12-18) · Transactional timestamp rollback (`Escape`/invalid blur preserves `words` + badge), non-destructive `moveRowNode` reordering preserving first-click Remove/Play/control targets |
| Lip Reading workspace | Select and replay a range on the timeline, review captions and export | In review | 0.60.0 | [Workspace checks](CHANGELOG.md#v0600-2026-12-18) · Browser range and worker request tests, desktop and narrow layout checks. Review on touch hardware remains open. |
| Optional lip reading 4 | Long selections, Send to Speech and timed video dubbing | In review | 0.59.1 | [Native dubbing and tracking](CHANGELOG.md#v0591-2026-12-18-34f6770) · Verify accuracy on natural long conversations |
| Optional lip reading 3A | On-demand downloads, Whisper with optional face tracking, Arabic and alternatives | In review | 0.59.1 | [Setup recovery](CHANGELOG.md#v0591-2026-12-18-34f6770) · Whisper hears the whole soundtrack. Voice isolation remains outside this mode. |
| Optional lip reading 2 | Select a speaker, edit and export subtitles | In review | 0.57.0 | [Phase 2 checks](CHANGELOG.md#v0570-2026-12-18) · Worker, text-only API, dialog, speaker tracking, exports, and real GPU checks verified |
| Optional lip reading 1 | Estimate English speech from a short silent clip | In review | 0.56.1 | [Seven GPU tests](CHANGELOG.md#v0560-2026-12-17) · [Duplicate face fix](CHANGELOG.md#v0561-2026-12-18) · Poor command recognition. Review representative footage before UI work. |
| Audio 0 | Audit existing Audio and Speech settings | In review | 0.49.1 | [Catalog and GPU checks](AUDIO-AUDIT.md) · Missing models still need inference checks |
| 1 | [Separate video enhancements](#phase-1) | In review | 0.35.0 | [VT-1 checks](CHANGELOG.md#v0350-2026-12-16) · Verify a real GPU result |
| 2 | [Recover work and understand settings](#phase-2) | In review | 0.50.2 | [Recovery and filters](CHANGELOG.md#v0360-2026-12-16), [queue dismiss](CHANGELOG.md#v0431-2026-12-16), [download sizes](CHANGELOG.md#v0502-2026-12-16) · Recovery lasts for the open page |
| 3 | [Reliable video details and saving](#phase-3) | In review | 0.43.2 | [Checks and scope](CHANGELOG.md#v0370-2026-12-16), [LoRA & reference details](CHANGELOG.md#v0432-2026-12-16) |
| 4 | [Find and reuse the right frame](#phase-4) | In review | 0.38.0 | [Checks and scope](CHANGELOG.md#v0380-2026-12-16) |
| 5 | [Crop, resize and trim together](#phase-5) | In review | 0.46.0 | [Shared editor and checks](CHANGELOG.md#v0460-2026-12-16) |
| 6 | [Enhance picture and motion together](#phase-6) | In review | 0.40.0 | [Checks and scope](CHANGELOG.md#v0400-2026-12-16) |
| 7 | [Compare the same moment](#phase-7) | In review | 0.47.0 | [Comparison gestures and placement](CHANGELOG.md#v0470-2026-12-16) |
| 8 | [Export a shareable copy](#phase-8) | In review | 0.42.0 | [Checks and scope](CHANGELOG.md#v0420-2026-12-16) |
| 9 | [Make music and sound effects](#phase-9) | In review | 0.49.2 | [Music task](CHANGELOG.md#v0430-2026-12-16), [recipes & song drafting](CHANGELOG.md#v0490-2026-12-16), [HeartMuLa & picker filter reset](CHANGELOG.md#v0492-2026-12-16) · Verify a real music generation |
| 10 | [Reuse voices and preserve scripts](#phase-10) | In progress | 0.48.0 | [Voice controls, speaker roles & script options](CHANGELOG.md#v0480-2026-12-16) · Saved reusable voice library still planned |
| 11 | [Put sound on a video](#phase-11) | In progress | 0.50.0 | [Video-conditioned sound, mix, preview and export](CHANGELOG.md#v0500-2026-12-16) · Verify GPU sync and add imported tracks and narration timing |
| 12 | [Join clips in order](#phase-12) | Planned | - | - |
| 13 | [Change speed and create loops](#phase-13) | Planned | - | - |
| 14 | [Process several files at once](#phase-14) | Planned | - | - |
| 15 | [View and create 3D assets](#phase-15) | Planned | - | - |
| 16 | [Browse audio and 3D results](#phase-16) | Planned | - | - |
| 17 | [Organize projects and pin favorites](#phase-17) | Planned | - | - |
| 18 | [Trace how a result was made](#phase-18) | Planned | - | - |
| 19 | [Fix flicker and continue a shot](#phase-19) | Planned | - | - |
| 20 | [Back up and polish the workspace](#phase-20) | Planned | - | - |
| 21 | [Optional experiments](#phase-21) | Optional | - | - |

Cross-phase polish and fixes shipped outside individual phases: [preview & History menu reorganization](CHANGELOG.md#v0450-2026-12-16) (`0.44.0`–`0.45.0`) and [audit, documentation & metadata fixes](CHANGELOG.md#v0505-2026-12-17) (`0.50.3`–`0.50.5`).

## Part 1 — Finish a single shot

<a id="phase-1"></a>

### 1. Separate video enhancements (VT-1)

**I want sharper footage or smoother motion**

Open Tools on a video in Preview, Lightbox or History. Choose **Upscale resolution** for more pixels or **Interpolate frames** for smoother motion at the same playback speed. See the expected change before running.

**Try it** — A 1280×720 clip at 24 fps could become 2560×1440 at 24 fps, or stay 1280×720 and become 48 fps. Switching tools remembers each choice.

<details>
<summary>Implementation and acceptance checks</summary>

Filter by catalog type even with misleading names. Separate image, video and interpolation preferences. Migrate old choices by type. Restore saved processors via Load settings. Label face refinement accurately. Keep image behavior and single-job requests intact. Show Unknown separately and label the video filter Hide known downloads. Estimate frames according to the processor and label approximate duration. Warn about motion artifacts.

</details>

<a id="phase-2"></a>

### 2. Recover work and understand settings (D-1)

**My generation failed. Can I fix it without starting over?**

See the failed task, model and error. Choose **Edit settings** or **Retry**. Search advanced settings, show only changed values and see why Studio switched models.

**Try it** — After a memory error, reopen the same prompt and references, reduce the size and try again. Clear finished jobs without deleting results.

<details>
<summary>Implementation and acceptance checks</summary>

Audit existing controls first. Preserve the actual seed for repeatable retries when known. Identify missing files before submission. Distinguish compatible, installed, partial, missing and unknown. Keep remembered compatible models. Unify source and output size wording, show fixed rules, preserve prompt previews and check required prompts. Use accessible notices and keyboard controls.

</details>

<a id="phase-3"></a>

### 3. Reliable video details and saving (VT-3A)

**I want to know what I’m opening and whether it saved**

See size, frame rate and length at a glance. Open details for codec, sound and file size when known. Cancel an edit without leaving a broken copy in History.

**Try it** — A phone clip opens upright. Cancelling an export leaves the original playable and no half-finished result.

<details>
<summary>Implementation and acceptance checks</summary>

Probe on demand and cache by revision. Handle fractional rates, variable timestamps, rotation, audio offsets, multiple tracks, odd sizes and color metadata. Test actual encoder availability. Warn before unsupported conversions or track loss. Verify temporary results before publishing. Record versioned source links and actual output metadata. Resolve parents beyond the loaded History page.

</details>

<a id="phase-4"></a>

### 4. Find and reuse the right frame (VT-5A)

**I want to animate the exact moment she turns around**

Pause, step through frames, scrub a thumbnail strip or jump to the first or last frame. Save a PNG, download it, edit it, animate it or use it as a start or end frame.

**Try it** — Open Details (Lightbox) halfway through a clip and stay at that moment. Pick a frame for the next shot without taking a screenshot.

<details>
<summary>Implementation and acceptance checks</summary>

Share playback controls across views. Support keyboard, volume, speed, loop and precise time. Pause other players and offscreen previews. Open a player for History actions needing a playhead. Verify numbered frames near the end and report extraction failures instead of returning another frame. Record the timestamp and source. Add lightweight duration and resolution badges.

</details>

<a id="phase-5"></a>

### 5. Crop, resize and trim together (VT-4)

**I want a vertical clip without the bad ending**

Drag a crop box, choose an aspect ratio and move the trim handles. Preview the selected range. Keep sound by default. **Save copy** is the main action. Its menu can send the saved result to Extend, Edit, Outpaint, Upscale or Interpolate.

**Try it** — Take an eight-second landscape clip, keep seconds two through seven and save a five-second portrait copy in one render.

<details>
<summary>Implementation and acceptance checks</summary>

Reuse playback and a live crop overlay. Keep aspect locked by default. Put exact coordinates, dimensions, times, grid, rotate and flip under Advanced. Show aligned output size, enlargement warnings and re-encoding. Verify retained frames, audio sync and actual pixels. Restore the recipe and trim offset. Default to accurate trimming.

</details>

<a id="phase-6"></a>

### 6. Enhance picture and motion together (VT-2)

**I want a sharper, smoother clip in one run**

In either enhancement tool, tick **Also interpolate frames** or **Also upscale resolution**. The second set of options appears only when needed.

**Try it** — Request 720p at 24 fps → 1440p at 48 fps once. Review both changes before spending GPU time.

<details>
<summary>Implementation and acceptance checks</summary>

Keep single-processor requests working. Validate both catalog types, parameters and pair support. Verify native order and one session submission with real supported pairs. Measure sound, duration, dimensions and frame rate. Restore both choices. Explain unsupported pairs and offer separate passes without starting them automatically.

</details>

<a id="phase-7"></a>

### 7. Compare the same moment (VT-7A)

**Did the enhancement actually improve my clip?**

Play before and after together. Choose which side to hear, zoom together and use a wipe when framing matches. See dimensions and fps on both sides.

**Try it** — Compare the first second of a trimmed clip with the corresponding moment in the longer original. Watch the hands for interpolation artifacts.

<details>
<summary>Implementation and acceptance checks</summary>

Extend existing Compare. Respect recorded trim offsets and retiming. Loop shared content, correct drift after seeks and offer relative progress for unrelated durations. Label unavailable alignment and avoid false synchronization. Test different rates and avoid duplicate audio.

</details>

<a id="phase-8"></a>

### 8. Export a shareable copy (VT-6A)

**I want a file that plays on another device**

Choose **Compatible MP4**, **High quality**, **Smaller file**, **Animated GIF**, **Audio only** or **Silent video** where supported. Download original stays separate.

**Try it** — Send a smaller MP4 to a friend and keep the full-quality original. See when sound will be removed or the picture re-encoded.

<details>
<summary>Implementation and acceptance checks</summary>

Expose only verified formats. Hide technical codec and quality controls under Advanced. Explain size and quality tradeoffs, GIF limits and any stream changes. Decode each preset and verify duration, audio and byte-identical original downloads. Reuse audio operations in phase 11.

</details>

### Release checkpoint after phase 8

Walk through a clean install or update, image and video generation, references and mentions, Enhance after an authorized restart, saved settings, failure recovery, trim, enhancement, comparison and export. Verify documentation and fresh screenshots. Resolve serious data-loss, accessibility or reliability problems first. Review catalog submission with Omar separately. No automatic publication.

## Part 2 — Sound and assembly

<a id="phase-9"></a>

### 9. Make music and sound effects (C-1)

**I want a soundtrack for my scene**

Open **Audio → Music** for lyrics or instrumental music. Use Sound effects for ambience. Choose variations and duration only where supported.

**Try it** — Generate a short instrumental theme, listen in History and reopen the settings to try another version.

<details>
<summary>Implementation and acceptance checks</summary>

Prefer declared capabilities over names. Verify lyrics, duration limits, variation strength and reference order through submission, presets, drafts and Load settings. Show when duration is approximate or fixed. Keep Music easy to find inside Audio initially.

</details>

<a id="phase-10"></a>

### 10. Reuse voices and preserve scripts (C-3)

**I want the same narrator across several clips**

Save a named voice reference, preview it and reuse it in supported speech tasks. Supply a transcript when required. Keep the words you wrote.

**Try it** — Save a narrator once, then generate three lines without uploading the sample again.

<details>
<summary>Implementation and acceptance checks</summary>

Reuse reference storage. Allow rename and delete. Validate task-specific audio flags. Hide unsupported controls and require deliberate opt-in for rewriting. Verify script and reference restoration. Explain missing samples. Use only voices you have permission to use.

</details>

<a id="phase-11"></a>

### 11. Put sound on a video (C-2 + VT-6D)

**I want music behind the original dialogue**

Open **Audio** on a video. Generate music, effects or voiceover, upload a track or pick from History. Replace or mix, adjust volumes, remove sound or extract it.

**Try it** — Lower the music beneath dialogue. If narration runs past the end, choose how to handle it before saving. Keep generated audio as a separate reusable item.

<details>
<summary>Implementation and acceptance checks</summary>

Share one audio tool with Export. Preview levels and timing. Offer explicit trim, fade, loop or silence options appropriate to the source. Never silently cut speech. Preserve original video streams where possible. Record generated sound, source tracks, prompts and mix settings. Verify sync, cancellation and recovery.

</details>

<a id="phase-12"></a>

### 12. Join clips in order (VT-6B)

**I want one video from several shots**

Select clips in History, choose **Join**, drag them into order and preview the total length. Straight cuts are the default. Crossfade is optional.

**Try it** — Join three five-second shots with two half-second overlaps. The estimate shows 14 seconds.

<details>
<summary>Implementation and acceptance checks</summary>

Show how mismatched aspect ratios will fit. Avoid silent cropping. Normalize rates, sizes and audio as needed. Handle silent clips and per-clip mute. Validate overlaps. Restore clip order, sources and transitions. Keep the interface a simple list.

</details>

<a id="phase-13"></a>

### 13. Change speed and create loops (VT-6C)

**I want slow motion I can save**

Choose **Change speed**, **Reverse** or **Boomerang**. For slow motion, optionally generate extra frames. Choose pitch preservation or mute where available.

**Try it** — Watching at 0.5× leaves a six-second file alone. Saving at 0.5× creates a roughly twelve-second copy. Interpolating alone keeps it around six seconds.

<details>
<summary>Implementation and acceptance checks</summary>

Show predicted duration and sound behavior. Verify pitch, timing, reverse audio policy and loop endpoints. Use a single managed job for supported interpolation and retiming. Avoid promising seamless loops.

</details>

<a id="phase-14"></a>

### 14. Process several files at once (Batch tools)

**I want the same edit on ten files**

Multi-select results, choose a compatible action and review which files will run or be skipped. Start once and track each item separately.

**Try it** — Upscale ten images, cancel one and retry only the failed item. Completed copies remain available.

<details>
<summary>Implementation and acceptance checks</summary>

Start with upscale, interpolation and export. Add background removal after validation. Reuse queue limits, avoid duplicate submissions, preserve per-item settings and lineage, and disclose downloads. Never silently change incompatible inputs.

</details>

## Part 3 — Manage a larger creative library

<a id="phase-15"></a>

### 15. View and create 3D assets (C-4)

**I want to inspect my model before downloading it**

Orbit and zoom supported GLB or glTF results. Upload supported mesh files. Supply named views when a model requires them. Send a cutout to 3D generation.

**Try it** — Remove an image background, send the cutout to a compatible model and rotate the result in Studio.

<details>
<summary>Implementation and acceptance checks</summary>

Check actual input modes, optional references, order and limits. Avoid invented view labels. Support local assets safely and explain missing dependencies. Provide format, size and download fallback for unsupported previews. Verify Load settings and cleanup of viewer resources.

</details>

<a id="phase-16"></a>

### 16. Browse audio and 3D results (C-5)

**I want to find a sound or model quickly**

See audio duration, waveform and play controls. Recognize 3D models from thumbnails. Compare two sounds and reuse compatible audio by dragging it.

**Try it** — Listen to two narration takes at the same point and send the better one into a video.

<details>
<summary>Implementation and acceptance checks</summary>

Load and cache visible previews lazily. Avoid decoding the whole library. Pause competing players. Keep context actions consistent and explain unavailable Load settings. Verify navigation with large histories.

</details>

<a id="phase-17"></a>

### 17. Organize projects and pin favorites (Organization)

**I want to keep different films separate**

Create virtual collections for a project, add related media and pin a result for quick comparison or reuse. All media remains available.

**Try it** — Keep one character portrait pinned while making variations. Collect the chosen images, clips and soundtrack under one film.

<details>
<summary>Implementation and acceptance checks</summary>

Start with collections and one pin. Keep files in place. Removing an item from a collection must never delete media. Handle missing files and persistence. Add project drafts or project-specific preferences only if needed.

</details>

<a id="phase-18"></a>

### 18. Trace how a result was made (VT-7B)

**I want to go back to the version before upscaling**

Open **Source history** for a readable list of operations. Open an earlier result, compare it or recreate an operation. Expand joined clips to see their sources.

**Try it** — Go from an interpolated video back to the trimmed copy and try a different upscaler.

<details>
<summary>Implementation and acceptance checks</summary>

Reuse existing links. Distinguish immediate parent from original generation settings. Support older results with partial history. Resolve unloaded sources first. If missing, offer explicit replacement or applying to the current item. Avoid accidentally processing a result twice.

</details>

## Part 4 — Refinement

<a id="phase-19"></a>

### 19. Fix flicker and continue a shot (VT-8A)

**I want to rescue an almost-good generation**

Try deflicker or temporal denoise on a short range, compare the sample and decide whether to process the full clip. Choose a frame to continue from where supported.

**Try it** — Keep a good opening, choose the frame before motion breaks and create a new continuation.

<details>
<summary>Implementation and acceptance checks</summary>

Expose only verified processors and extension modes. Show which footage is kept and whether the next action animates a still or extends a clip with context. Check detail loss, motion artifacts, sound and sample timing. Keep full processing explicit.

</details>

<a id="phase-20"></a>

### 20. Back up and polish the workspace (D-2)

**I want my setup to be easy to move and use**

Export preferences, favorites, presets and reference sets. Preview conflicts before importing. Get shortcut help, better History sorting, a transparency checkerboard and simpler mask controls.

**Try it** — Move presets to another PC and see which models or reference files still need attention. Feather an inpaint mask without leaving Studio.

<details>
<summary>Implementation and acceptance checks</summary>

Make inclusion of private media and voice samples opt-in. Report links versus bundled files. Test merge, skip and recovery. Add mask expansion and shrink, compact crop destination menus and optional onboarding. Finish the accessibility audit and verify documentation links.

</details>

## Part 5 — Decide from experience

<a id="phase-21"></a>

### 21. Optional experiments (Later)

**Which extras are worth building next?**

Choose individual improvements based on actual requests. Each gets its own small trial before becoming a permanent control.

**Try it** — If creators repeatedly need the same cover picker, add Set as History cover to the existing frame picker.

<details>
<summary>Implementation and acceptance checks</summary>

Consider poster selection, safe zones, advanced formats, fast keyframe trim, color presets, scene splitting, loudness normalization, backward extension, automatic continuation and workflow templates. Verify capabilities and demand separately. Keep experimental controls out of the default view.

</details>

## What stays out of the default experience

- Keep the full timeline, manual AI processing order and elaborate lineage graphs out of the default experience. The optional [Pipeline Editor](PIPELINES-ROADMAP.md) lives in a separate workspace. Published pipelines appear as ordinary Studio tasks.
- Defer tracking, keyframed reframing, video matting, masked video edits and stabilization until a verified model and a recurring use case justify them.
- Keep professional encoding controls, detailed mesh inspection and advanced transitions out of the main workflow. Evaluate them individually.
- Avoid duplicate tools. Extend presets before adding workflow templates. Add runtime estimates only when enough comparable local job measurements exist.
- If development time is limited, ship the smallest complete user journey. Split large phases into tested increments. Never require a whole phase to fit one coding session.

## Delivery checklist for every phase

1. Check Studio Dev at `/studio-dev`, version, changelog, status and both diffs. Preserve existing work. Verify current behavior before changing it. Do not automatically finish unrelated changes.
2. Follow the local AGENTS.md. Keep implementation inside `plugins/studio/`. Reuse WanGP session APIs and processors. Verify model capabilities against handlers, declared limits and available dependencies. Avoid downloading weights or touching real outputs during tests.
3. Test the user journey from source through controls, request, queued settings, completion and Load settings. Check errors, cancellation, missing sources, old results and original preservation. For video use numbered frames, audio timing markers, unusual frame rates, rotation and silent inputs.
4. Inspect standalone and embedded views, desktop and narrow widths, both themes, keyboard interaction, scroll and browser errors. Update documentation, changelog and version for shipped changes.
5. Run the following from the app root on the final tree, plus compilation of any other changed Python modules. Report skipped checks, simulated tests, real media tests and GPU inference separately.

```powershell
env\Scripts\python.exe -m py_compile plugins\studio\__init__.py plugins\studio\plugin.py plugins\studio\service.py plugins\studio\api.py plugins\studio\upscale.py plugins\studio\outpaint.py plugins\studio\video.py plugins\studio\soundtrack.py plugins\studio\download_size.py plugins\studio\tests\test_studio.py plugins\studio\tests\test_studio_ui.py
node --check plugins\studio\web\js\app.js
env\Scripts\python.exe -m unittest plugins.studio.tests.test_studio
env\Scripts\python.exe -u -m unittest plugins.studio.tests.test_studio_ui
```

6. Report what already existed, what changed, known limits and what remains. Restart, commit, push, publish or submit a catalog entry only on Omar’s explicit direction.
