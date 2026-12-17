# Phase 2 handoff — Lip Reading in WanGP Studio

**Plan only · 18 December 2026 · Studio Dev v0.56.1**

When the owner approves implementation, build the workflow below inside [Studio](README.md). Read [AGENTS.md](AGENTS.md) first. Keep all edits inside this plugin. Leave WanGP core, shared Python packages, other plugins and user outputs untouched. Keep the Phase 1 CLI working.

## Start here

Check git status, staged and unstaged changes, and untracked files. **Phase 1 is still local.** At handoff, [lipread.py](lipread.py) and [.gitignore](.gitignore) are untracked. README, CHANGELOG, ROADMAP, plugin metadata and backend tests have uncommitted changes. Preserve them. A fresh clone may lack the prototype. Transfer the source changes with this plan if switching machines. Keep the ignored .lipread/ directory, model, samples and dependencies out of Git.

Read the [CLI instructions](README.md#lip-reading-experiment-command-line), [test results](CHANGELOG.md#v0560-2026-12-17) and [tracker](ROADMAP.md#development-tracker). The optional lip-reading phases are separate from the numbered creator roadmap. Confirm the mount in [plugin.py](plugin.py) and [plugin_info.json](plugin_info.json).

## What the user should be able to do

Open a gallery video → **Tools → Lip Reading…** → select the speaker and time range → **Analyze speech** → replay, correct and export the estimated speech. The same action belongs in Lightbox Tools and the History card context menu. Keep the preview bar compact. Leave the current composer, attachments, gallery selection and original file intact.

Proposed dialog

    Lip Reading                             English · Lip motion only
    [ Video preview with selectable speaker rectangle ]  [Mouth preview]
    [ Play / Pause ]   [ In 00:00.000 ]   [ Out 00:08.667 ]   [ Reset ]
    Speaker   [ Automatic — one face ]   [ Select face ]   [ Clear ]
    [ Analyze speech ]   [ Cancel analysis ]   Tracking face…
    Estimated transcript · Review before using
    [ ▶ 00:00.000 – 00:08.667 ]  [ Editable text                    ]
    [ + Add range ]   [ Copy ]   [ Export TXT ]   [ Export SRT ]

- Use the whole clip when eligible. For longer videos preselect the first 16 seconds visibly, allow moving both endpoints and show the selected duration. Reject ranges outside the source or outside 0.52–16 seconds. Never silently truncate. Let users analyze additional ranges in the same video and retain prior edits.
- Default to one automatic speaker. For several people, pause at a clear frame and click a detected face or draw a box. Show the chosen face overlay and stabilized mouth preview. Track that selection through the range. If tracking is lost, pause with the problem time and let the user adjust the range or reselect. Never silently switch people. One selected speaker per analysis. Automatic speaker switching belongs to Phase 3.
- Keep the preview usable while running. Show real stages such as Preparing, Tracking and Decoding. Disable duplicate submissions. Cancel only this analysis. Preserve edits on errors or cancellation. On close, warn about unsaved edits and provide a way back to running work.
- Clicking a row plays its range. Use editable plain text. Confirm before replacing edited rows. Copy and export the corrected text in chronological order. Export UTF-8 TXT and numbered SRT with source-relative HH:MM:SS,mmm timestamps. Validate nonempty text, positive durations and nonoverlap. **One analyzed range gives one cue.** Auto-AVSR returns a sentence without word timings. Let users refine cue boundaries manually. Never invent word timings or confidence percentages.
- Label results as estimates. Face coverage measures detection only. Audio is ignored during inference even when the source has sound. Keep audio-assisted analysis, translation, TTS, dubbing and automatic long-video transcription outside Phase 2.

## Implementation order

### 1. Isolate the existing inference process

- Inspect [lipread.py](lipread.py) functions video_command, single_faces, check_motion, mouth_frames, load_model, decode and main. Retain the current invocation and JSON output. Add an internal worker mode with validated range and optional face selection. Share preprocessing and decoding between CLI and worker.
- Keep imports from .lipread/deps and auto_avsr in a separate process using the current WanGP Python executable. Never change the server's import paths or run setup on page load. Verify the pinned source, local dependencies, model SHA-256 and FFmpeg. Cache expensive verification by file revision. Provide a setup status and show the README command if missing. This machine already has the model.
- Seek and bound decoding before buffering. Use presentation timestamps, account for rotation, preserve aspect ratio and map the selected displayed frame to the 25 fps samples. Keep video-only mapping and the existing frame cap. Limit decoded memory and remove only job-owned temporary files.
- For manual selection, return normalized face boxes from a preview frame. Map coordinates through display letterboxing and model padding. Track forward and backward from the selected time using spatial continuity and landmarks. Reject ambiguous crossings or scene cuts. Preserve automatic mode's one- or two-frame interpolation, sustained multiple-face warning, 80% single-face coverage requirement and mouth-motion guard. In selected mode measure coverage of the chosen track.
- Prove parity on the original short clip before adding UI. Reuse a loaded model across ranges within one batch if practical. Release GPU resources after processing.

### 2. Add a text-result analysis API

Use [api.py](api.py) and [service.py](service.py). Follow video_details and _gallery_media with allowed_kinds=("video",). Validate path and revision at submission and again before processing. Use Studio upload handling for imported videos. Reject stale revisions, arbitrary filesystem paths, URLs, invalid time values, malformed boxes and unsupported media on direct API calls too.

Proposed relative endpoints, adaptable to existing job infrastructure

| Method and path | Purpose |
|---|---|
| GET api/video/lipread/status | Readiness, missing components, English language, limits and device |
| POST api/video/lipread/faces | Detect selectable faces at a requested source time without running speech inference |
| POST api/video/lipread | Validate and enqueue a range, return a job ID |
| GET api/video/lipread/{id} | Retrieve stage, progress, result or actionable error after reconnect |
| POST api/video/lipread/{id}/cancel | Request cancellation of this job only |

Example submission with a manual selection. Omit speaker for automatic mode.

```json
{
  "path": "example.mp4",
  "revision": "revision-from-gallery",
  "start_ms": 1000,
  "end_ms": 8200,
  "speaker": {"at_ms": 2300, "box": [0.30, 0.12, 0.28, 0.54]}
}
```

Box order is left, top, width, height in normalized upright video coordinates. Keep the box inside the frame and the anchor time inside the range. Return source revision, actual source timestamps, estimated_transcript, face_coverage, elapsed_s, peak_cuda_mib and warnings. Bind results to job ID and source revision so browsing cannot redirect a late result.

Review _queue_local, _watch_job and cancel_job before reuse. The existing local render path assumes a media output and labels jobs as FFmpeg. Support text-only completion explicitly or use a small separate analysis job registry with bounded retention. Avoid fake gallery outputs, generation settings and source links. Coordinate with active GPU work, serialize analyses, drain worker stderr separately from JSON, terminate child FFmpeg on cancel and clean up on failure or shutdown. Do not log transcripts or raw local paths. Keep transcript edits local to the dialog/session until export.

### 3. Wire and test the dialog

- [web/index.html](web/index.html) — add data-video-action="lipread" beside voice-tools in both video Tools popovers and one reusable dialog.
- [web/js/app.js](web/js/app.js) — follow the cut action, History menu and openCut for source details, preview timing and range controls. Use the relative api() helper. Clean up listeners, object URLs and polling on close. Ignore stale responses. Render model text as plain text.
- [web/css/studio.css](web/css/studio.css) — stack controls on narrow screens, preserve preview aspect, keep actions reachable, support both themes, keyboard selection, focus return and accessible progress.
- Deliver the automatic short-clip flow first, then speaker selection and tracking, then multiple ranges, editing and exports. Phase 2 requires all three.

## Verification and handoff

1. [Backend tests](tests/test_studio.py) should cover schema retention, unsafe paths, stale revisions, invalid ranges, normalized selection, rotation, multiple faces, one-frame duplicates, tracking loss, no motion, setup failures, cancellation, reconnect and cleanup. Test the actual worker boundary with a fake decoder. Retain Phase 1 tests.
2. [Browser tests](tests/test_studio_ui.py) should exercise all three entry points with isolated data, inspect outgoing requests and queued values, verify cancel/retry, changing sources mid-job, editing, copying and exact TXT/SRT downloads. Include a nonzero start time and two cues. Check disabled states, console errors and keyboard access.
3. Run real local inference on a muted known-transcript clip, the same clip with audio, a longer source with a selected range and a two-person example. Check speaker continuity visually and compare text against known speech. Record timing, peak memory and failures separately from simulated tests.
4. Local regression clip if available under the WanGP app root — outputs/mcp_workspaces/2026-11-08-16h33m50s_seed735285245_generate a video.mp4. The original 960×416 clip had one duplicate detection at 3.92 seconds. v0.56.1 completed with 99.5% coverage. The owner judged the estimate close. No verified reference transcript exists for this clip. Do not commit it or hardcode its filename into tests.
5. Inspect standalone /studio-dev and embedded Studio Dev on desktop and narrow layouts in both themes. Run all four commands in [AGENTS.md](AGENTS.md) from the app root and compile lipread.py plus any added modules. Report each exit code. Baseline on v0.56.1 was 86 backend passes and one browser failure out of 39. test_download_sizes_everywhere timed out around line 277 because the lightbox intercepted an image upscale click, also on isolated retry. Recheck before attributing failures to new work.
6. Update README, file map, CHANGELOG, tracker and plugin metadata when implementing. Use the next minor version (0.57.0 if still on 0.56.1). Document restart requirements. Keep commits and publishing separate from implementation unless requested.

**Completion criterion** — A user can select a person and a time range from a Studio video, run lip-only analysis locally, replay and correct the estimate, and export usable subtitles without opening PowerShell on this configured machine.
