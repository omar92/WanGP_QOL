# Version Notes & Changelog

Version history for the **WanGP_QOL** Studio & Showrunner enhancements, tracked commit by commit.

---

## v0.75.1 (2026-12-19)

### Studio Pipelines safe draft deletion & published Run fix

- **Dedicated `delete_draft` action**: Added `action: "delete_draft"` in `pipelines.py` that rejects records with a published revision, requires `expected_draft_rev` (supporting legacy `null` revisions), rejects stale/deleted records with HTTP `409` conflict, requires strict `confirm_dependents: true` and matching `confirmed_dependent_ids` when referenced by other pipelines, and preserves running-job checks.
- **Revision-guarded full deletion**: `action: "delete"` now requires explicit `expected_draft_rev` and `expected_revision` (using `null` for legacy unversioned or unpublished fields), rejects missing/stale revisions without deleting, and requires strict `confirm_dependents: true` plus `confirmed_dependent_ids` covering all current dependents. Both deletion flows refresh the library and explain conflicts via toast.
- **Published `Run` button fix**: Clicking **Run** on a published pipeline card in the library now opens the Studio published runner (`action: "run"` with `r.published` and `r.revision`) instead of opening `r.draft` and submitting `action: "test"`. **Edit** and **Run draft** continue operating on the draft.
- **Tests**: Added backend regressions for stale draft deletion after publish/edit, legacy `null` revision deletion, stale full deletion, and UI regression verifying **Run** executes the published revision while **Run draft** executes unpublished changes.

## v0.75.0 (2026-12-19)

### Studio Pipelines draft management & deletion safeguards

- **Draft source filters**: Split the pipeline library into **Templates & Drafts** (with persistent **All**, **Studio Templates**, and **My Drafts** filters, live counts, search across active filter, grid/list layout, and empty states) and a separate **Published pipelines** section (with **Enabled**, **Disabled**, **Unpublished changes**, **Favorites**, **Image**, and **Video** filters).
- **Studio Templates**: Built-in starters now display a **Studio Template** badge and **Use Template** action that creates an independent editable user draft copy without modifying or deleting the built-in template.
- **User draft deletion**: Added a discoverable trash button on unpublished draft cards in both grid and list views with a confirmation modal (`openConfirmDialog`) naming the draft, preserving generated media and History, cleaning up recent/viewport/group prefs (`forgetRecent`), blocking deletion during active runs, and preventing pending autosaves from recreating deleted drafts.
- **Published revision recovery & dependency guards**: Added backend `action: "discard_draft"` (restores `draft` from `published` while preserving `id`, `published`, `revision`, `enabled`, and dependencies) and `dependents_of()` checks on `action: "delete"` (returning HTTP `409` with `dependents` unless `confirm_dependents: true` is passed). Library menus clearly distinguish **Delete draft**, **Discard draft changes**, and **Delete pipeline**.
- **Tests**: Added backend and Playwright regression tests for draft filtering, template copying, draft deletion/cancellation, `discard_draft` recovery, and dependent-pipeline delete warnings.

## v0.74.0 (2026-12-19)

### Studio Pipelines Phase 4A–G UI/UX redesign

- **4A — Workspace shell**: Clean single-line header (`Library`, inline name, status pill, save state, `Graph` / `Studio Form` / `Run` view switcher, Undo/Redo, `Save draft`, `Run draft`, `Publish`, overflow menu for Export JSON, sidebar toggles, card density, Fullscreen, and Close), floating zoom/fit/tidy/snap/minimap toolbar, resizable & collapsible sidebars, and persistent `localStorage` preferences (`web/js/pipelines-prefs.js`) kept separate from graph JSON.
- **4B — Node cards & wires**: Redesigned task/input/fixed/utility/output cards with SVG icons (`web/js/pipelines-icons.js`), model & effective-value summaries, status/timing pills, inline previews, `compact` / `normal` / `expanded` density modes, and port-dot aligned cubic bezier wires using actual DOM geometry with large hit targets.
- **4C — Inspector**: Sticky `Run up to here` / `Force` / Duplicate / Delete actions, `Settings` / `Preview` / `Info` tabs, preserved collapsible sections & scroll position, searchable compatible model cards (Installed/Favorites filters, Recommended badge, availability dots, descriptions), compact linked-field chips, override indicators, and local property controls (`Expose to Studio`, `Create fixed value`, `Go to source`, `Disconnect`).
- **4D — Wiring, selection & layout**: Drag-and-click wiring, drag output to blank canvas to open compatible next-node menu and auto-connect, wire click menu with `Insert node on wire…`, path hover/selection highlights, double-click canvas quick-add search, node/canvas context menus, Shift-drag marquee & multi-select, `Ctrl+C`/`V`/`D`/`G`/Delete shortcuts (protected inside text fields), movable collapsible named colored group frames, alignment/distribution bar, auto-tidy, optional minimap, all undoable (`web/js/pipelines-graph.js`, `web/js/pipelines-canvas.js`).
- **4E — Execution drawer & viewer**: Expandable/resizable bottom run drawer with step list, follow mode, live/step previews, actual backend reuse/changed-settings explanations (`sig_parts` / `explain_step_rerun`), large media viewer (`web/js/pipelines-views.js`) with image zoom, video player, before/after compare slider, `Use as fixed input`, and explicit server-verified **Save to History** (`POST /api/pipelines/save-intermediate`, preserving sidecars and `.studio-sources`, rejecting arbitrary/unowned paths).
- **4F — Visual library & Form Builder**: Thumbnail cards, search, favorites (`action: "favorite"`), filter chips, sort, grid/list toggle, recent strip, overflow menu, 9 starter drafts (original 5 + Portrait enhancement, Cinematic scene, AI editor, Background removal) with visual chain diagrams, plus drag-reorder **Studio Form** builder (labels, sections, help text, placeholders, required, `show_if` conditions) with live runner preview and Reset defaults.
- **4G — Autosave, conflict recovery & publish summary**: Debounced draft autosave with `draft_rev` optimistic concurrency (`expected_draft_rev`, HTTP `409` conflict banner with Load server copy / Overwrite with mine / Dismiss), never auto-publishing or overwriting run snapshots, publish summary modal detailing added/removed/changed nodes, wire edits, input changes, dependencies, and warnings, and actionable inline validation chips.
- **Tests**: Added backend regression `test_pipeline_phase4_rerun_reason_save_intermediate_and_draft_conflict` (passed). Full UI/Playwright/manual verification pending.

## v0.73.0 (2026-12-19)

### Studio Pipelines stabilization and Phase 3

- Shared soundtrack preparation with Studio, including download and source checks, processor lookup, automatic mix selection and negative prompt support. Image outpainting now prepares masks on execution and uses Studio’s compositing job for reference editors.
- Resolve Combine Text after upstream processing. Bypassed image operations can use a local source. Preserve sidecars on bypass.
- Validate bundled imports before writing, roll back new records on failure, and keep all imported tasks as drafts. Omit nested local images and covers from shared graphs. Track child publication revisions and surface updates in the Inspector.
- Added draft previews through a selected node, forced regeneration, draggable named groups, expandable child progress, step timings, library thumbnails and conditional form sections.
- Added backend and browser regression cases for bundle handling, prompt composition, soundtrack routing, grouping, previews and forced execution. Manual verification pending at Omar’s request.

## v0.72.0 (2026-12-19)

### Pipelines Phase 2D — Nested Sub-pipeline Nodes

- Added reusable sub-pipeline nodes (`type: "pipeline"`, `local.pipeline_id`) listed under a **My Pipelines** group in the node library when published pipelines exist.
- Sub-pipeline cards expose dynamic input ports (`in_<child_input_id>`) from the child's published graph and output the child's media kind (`image` / `video`), with an **Open sub-pipeline** button in the Inspector.
- Added `expand_graph()` runtime flattening (namespaced IDs, input rebinding, output rewiring), cross-graph cycle detection (`A → B → A`), and `MAX_NESTING_DEPTH = 4` validation so sequential execution, caching/reuse, cancellation, retry, and snapshots work unchanged.
- Updated `action: "export"` / `"import"` to bundle referenced published sub-pipelines and remap their IDs on import.
- Added backend regression `test_pipeline_phase2d_nested_pipelines` and Playwright UI test `test_pipeline_phase2d_nested_pipeline_node`.

## v0.71.0 (2026-12-19)

### Pipelines Phase 2C — Rich Inputs, Node Bypass & JSON Import/Export

- Added **Choice** (`input.choice` / `fixed.choice`, outputs `text`), **Number / Slider** (`input.number` / `fixed.number`, synced range slider + numeric field with min/max/step validation), and **Toggle** (`input.toggle` / `fixed.toggle`, checkbox).
- Added optional `enabled` (`toggle`) bypass ports on optional transform nodes (`upscale`, `interpolate`, `ai_upscale`, `soundtrack`, `outpaint`, `remove_bg`, `enhance_prompt`) — when disabled, primary input passes straight through with 0 native calls and state `Skipped`. Also added optional `duration_s` (`t2v`/`i2v`) and `denoising_strength` (`i2i`) numeric ports.
- Added portable **Export JSON** (`action: "export"`, stripping local file paths) and **Import JSON** (`action: "import"`, fresh ID, missing-model detection with one-click installed fallback recommendations).
- Added backend regression `test_pipeline_phase2c_rich_inputs_bypass_and_io` and Playwright UI test `test_pipeline_phase2c_inputs_and_import_export`.

## v0.70.0 (2026-12-19)

### Pipelines Phase 2B — Soundtrack, Outpaint & Prompt Enhancer Nodes

- Added **Add Soundtrack** (`soundtrack`, using `SoundtrackJob` with `replace` / `mix` / `auto` audio modes and volume control), **Outpaint** (`outpaint`, image/video canvas expansion via target aspect ratio or custom margins), and **Prompt Enhancer** (`enhance_prompt`, `text → text` via `service.enhance()`).
- Added text-step result caching in `Run.valid()` / `Run.step()` / `Run.execute()` so unchanged `Prompt Enhancer` steps are reused without invalidating downstream GPU steps.
- Added backend regression `test_pipeline_phase2b_soundtrack_outpaint_prompt` and Playwright UI test `test_pipeline_phase2b_nodes`.

## v0.69.0 (2026-12-19)

### Pipelines Phase 2A — Media & Specialist Edit Nodes

- Added six processing/utility nodes to Studio Pipelines (`pipelines.py`, `web/js/pipelines.js`): **Remove Background** (`remove_bg`), **Character Swap** (`char_swap`), **Style Transfer** (`style_transfer`), **AI Upscale** (`ai_upscale`), **Frame Interpolation** (`interpolate`, `temporal_upsampling`), and **Grab Frame** (`grab_frame`, deterministic `first` / `last` / `percent` frame extraction via PyAV with ffmpeg fallback).
- Added specialist capability matching (`matting`, `character_swap`, `style_transfer`, `ai_upscale`), port labels (**Character sheet**, **Style reference**), `Scale` / `Detail` controls for AI Upscale, interpolation method picker, and frame position controls.
- Added backend regression `test_pipeline_phase2a_media_and_edit_nodes` and Playwright UI test `test_pipeline_phase2a_nodes`.

## v0.68.0 (2026-12-19)

### Pipelines UI/UX — Phase C: Grouped Library, Live Validation & Inspector Polish

- Grouped the node library into **Inputs**, **Processing**, **Utilities**, and **Outputs** sections (with search hiding empty groups and `display: contents` keeping narrow layouts compact).
- Added live `validateDraft()` status in the editor footer (`#pipe-issues`): shows `Ready to publish` or an expandable issue list where clicking an issue selects and centers the affected node.
- Added Inspector section headings (**Model & Options**, **Inputs & Wiring**), a **🎲** random/fixed seed toggle on seed inputs, and clickable `@Image1`..`@ImageN` mention chips above the Local Prompt textarea when references are available on **AI Edit**, **Image to Image**, and **Image to Video** nodes.
- Polished the `.pipe-image` input card with a compact toolbar (styled **Upload** button, **From History** picker, and inline `×` clear button hidden when empty).
- Added Playwright regression `test_pipeline_phase_c_library_validation_and_inspector` (including narrow `420x850` embedded + light theme zero-overflow check).

## v0.67.0 (2026-12-19)

### Pipelines UI/UX — Phase B: Canvas & Wiring Ergonomics

- Color-coded ports and SVG Bezier wires by data type (`image`, `video`, `text`, `size`, `seed`, `media`) for both dark and light themes, with a live dashed preview wire and `.can-connect` highlights while wiring.
- Added direct wire disconnect on the canvas (wide hover hit-path on wires plus an inline `×` button beside connected inputs).
- Added progressive **Escape** handling (cancel wiring → deselect node → close editor) and canvas shortcuts (`Ctrl+D` duplicate, `Delete`/`Backspace` remove, `F`/`0` fit, `+`/`-` zoom).
- Added one-click **Tidy** topological auto-layout in the editor toolbar (undoable).
- Added subtle category accent headers on node cards (`input`, `fixed`, `process`, `utility`, `output`) and dimmed unreachable nodes with an `Unused` tag while keeping `.pipe-state` dedicated to run progress.
- Added Playwright regression `test_pipeline_phase_b_canvas_ergonomics`.

## v0.66.0 (2026-12-19)

### Pipelines UI/UX — Phase A: Identity, Publishing Clarity & Library Home

- Added explicit `(copy)` branching and **Edit original** navigation on **Queue → View pipeline** and **History → Load settings** so editing a run snapshot no longer silently creates duplicate pipelines with the same name.
- Replaced the static editor title with an inline-editable `#pipe-name` input and added a live status pill (`New draft`, `Draft`, `Unpublished changes`, `Published`, `Run snapshot (copy)`).
- Enriched **My pipelines** rows in the Library with output kind badge (`Image` / `Video`), status pill, `Unpublished changes` badge, and compact step-chain summary (`Text → Image → Upscale`), and added a 5th starter card: **Edit and enlarge an image** (`Image → AI Edit → Upscale`).
- Added a quick **Edit pipeline** button and step-chain readout to the Studio runner header (`#pipeline-form`).
- Added Playwright regression `test_pipeline_phase_a_identity_and_library`.

## v0.65.0 (2026-12-19)

### Pipeline AI Edit Node

- Finished adding the **AI Edit** processing node to Studio Pipelines (`pipelines.py`, `web/js/pipelines.js`).
- Fixed invalid UTF-8 bytes (`0x97`) in `pipelines.py` error messages, validated `refs` count type and bounds (`0..32`), guarded missing `editor` metadata in `Pipelines.validate()`, and stripped stale `denoising_strength` alongside `image_edit_mode` in `Run.payload()`.
- Wired `ai_edit` into `pipelines.js` across the node library, `runConfig`, compatible model filtering, node defaults (`edit_size: 'source'`, no `size` port), port definitions, missing-model warnings, `Check output size` (`api/output-size` with `image_refs`), `Canvas` selector, hidden `denoising_strength` override, model-change handling, and reference add/remove controls capped at `editor.limit - 1`.
- Added backend regression `test_pipeline_ai_edit_node` in `tests/test_studio.py` and Playwright UI test `test_pipeline_ai_edit_editor_and_run` in `tests/test_studio_ui.py`.

## v0.64.1 (2026-12-19)

### Pipeline Standard Upscale

- Fixed “Unexpected native output location” when WanGP appends `_post` or a numbered suffix to an image or video. Each attempt now uses a private source copy. Studio validates the returned filename, preserves native sidecars and reuses the result on unchanged runs.
- The editor hides previous results and retry controls when the graph differs from the submitted snapshot. Undoing the edit restores matching progress.
- Added image and video filename regressions, unrelated-file rejection, metadata and reuse checks, and browser coverage for changing an upscale setting after completion.

## v0.64.0 (2026-12-19)

### Studio Pipelines

- Added a graph editor with three starter drafts, per-node model settings, typed links, shared fixed values, named image/text/size/seed controls, Combine Text, undo/redo and Studio form preview.
- Added local draft and publication management, generated Image and Video tasks, frozen run snapshots, sequential execution, live Queue progress, cancellation, manual retry and one reusable last successful result per processing node.
- Connected ordinary Text to Image, Image to Image, Text to Video, Animate an image and standard spatial enlargement to the existing Studio service. Only the final result appears in History. Load settings recognizes local pipeline recipes even without an embedded generation model.
- Added isolated tests for ordinary composer behavior, file handoff, image/video execution, reuse, retry, cancellation, publication, form round trips and narrow layouts. Native GPU verification remains outstanding.

## v0.63.0 (2026-12-18)

### Enhance quality (same-size cleanup presets)

- **Enhance quality ›** cascading submenu inside Preview **Enhance ▾**, Lightbox **Tools ▾**, and History right-click **Enhance ›** (no separate modal dialog): same size, cleaner image — not an enlargement. Hover or click **Realistic › / Animation › / CGI ›** to pick a plain-language method, adjust the inline **Strength** slider (blend back toward the original, persisted locally), see Installed / download / unavailable badges, and click to run. Output is saved as a new history item linked to its source for Compare and **Load settings**.
- Realistic methods: **Faithful & fast** (FlashVSR+ restorer at 1×, default), **Cleanest** (SeedVR2 3B at 1×), **Realistic texture** (MiniMax H3-Image + MysticXXX + turbo 4-step LoRAs with a built-in generic texture prompt), and a Fibo texture option with an honest shrink/colour note. Animation and CGI use generic clean-up prompts through Fibo edit. Prompts are generic and hidden; multiplier, seeds and LoRA internals are not exposed.
- Uses dedicated `GET /api/enhance-quality/catalog` / `POST /api/enhance-quality` routes and `StudioService.enhance_quality()` so existing prompt enhancer `POST /api/enhance` / `StudioService.enhance()` is untouched.
- Fixed `blend_with_source()` to preserve PNG text metadata (including WanGP settings), EXIF/ICC profiles, EXIF orientation, and alpha transparency when blending `strength < 100`.
- Added `enhance` round-trip handling in `image_settings()` and `restoreSettings()` (and Details/tooltip support) so **Load settings** restores the preset/strength without exposing hidden prompts or reopening the Upscale dialog.

---

## v0.62.0 (2026-12-18)

### Phase 7A — Multi-Speaker Lip Reading and Dubbing

- **Multi-speaker strip, data model & migration (`web/js/lipSpeakers.js`, `web/js/lipread.js`, `web/index.html`, `web/css/studio.css`)**: Added a compact speaker strip (`+ Speaker`, **Manage ▾** panel for renaming, recoloring, timeline visibility, dub mute, cue counts, and **Remove speaker** modal offering Reassign / Move to Unassigned / Delete subtitles without silently losing dialogue). Legacy single-speaker drafts migrate automatically on restore, and undo/redo snapshots track `{rows, speakers, activeSpeakerId}` together.
- **Per-speaker anchors, safe reanalysis & honest mode controls (`web/js/lipread.js`, `web/index.html`)**: Each speaker stores its own face anchor (`speaker.anchors`) with speaker-colored selection and playback overlays. Moving the speaker selector during an active job keeps the running job bound to its target speaker, and reanalysis replaces only overlapping cues of that speaker (preserving other speakers, outside cues, boundary tails, and skipped gaps). Added **Analyze all** (sequential cancellable per-speaker batch in **Lip motion** mode; single Whisper pass in **Audio** modes assigning **Audio only** cues to `Unassigned` and documenting that Whisper does not isolate voices).
- **Multi-lane timeline, simultaneous captions & speaker-aware exports (`web/js/lipTimeline.js`, `web/js/lipSpeakers.js`, `web/js/lipread.js`)**: Automatically expands into sticky-labeled collapsible color lanes when multiple speakers or unassigned cues exist while keeping single-speaker view compact. Allows cross-speaker overlaps and simultaneous stacked captions (with optional **Names** toggle) while blocking same-speaker overlaps across drag, keyboard nudge, manual timestamps, and cue speaker reassignment; **Split** keeps speaker ownership, **Merge ↑/↓** is restricted to adjacent same-speaker cues, **+ Cue** inserts inside the active speaker's lane, Export adds **Include names**, scope filtering (`all`, `selected`, `unassigned`), **Export JSON** (without exposing local paths), and clicking inside the Export menu no longer collapses it prematurely.
- **Multi-voice dubbing pipeline (`api.py`, `service.py`, `lipread_dub.py`, `web/js/lipread.js`, `web/index.html`)**: Extended `LipDubRequest` / `dub_video()` with `speakers`, per-cue `speaker_id`, and `include_speaker_labels` while keeping legacy single-speaker payloads compatible. Validates unique speaker IDs, same-speaker non-overlap, all-muted rejection, and safe per-speaker `audio_guide` lookup; skips muted speakers; synthesizes each cue with only its speaker's voice reference (zero cross-speaker leakage) or the model default; applies `alimiter` on overlapping mixes; enforces `capabilities.audio_drive` and missing/expired reference checks in the Dubbing modal; and outputs one combined History MP4 with optional `Speaker: ` SRT prefixes.
- **Automatic multi-face & selected-speaker face-loss recovery (`lipread.py`, `lipread_tracking.py`)**: Added `MultipleFacesDetected`, `usable_single_face_spans()`, nearby-frame (`±2`) anchor fallback, and partial tracking recovery (`stop_on_loss=False`, `allow_partial_track`). In **Audio + tracking**, multi-face shots, scene cuts, or a selected speaker leaving view pause only the visual tracking overlay while Whisper continues transcribing the entire soundtrack cleanly. In **Lip motion only**, Automatic mode splits around multi-face or missing-face gaps and decodes usable `>= 520 ms` spans, while a manually selected speaker decodes all frames where that speaker remains continuously visible without switching to another person or aborting the job, merging adjacent skipped intervals into concise warnings.
- **Verification & Regressions (`tests/test_studio.py`, `tests/test_studio_ui.py`)**: Added backend tests `test_lip_reading_multi_speaker_dubbing_and_validation`, `test_lip_reading_auto_splits_and_pauses_on_multi_face_shots`, and `test_lip_reading_selected_speaker_graceful_face_loss`, plus Playwright browser test `test_lip_reading_phase7a_multi_speaker_and_dubbing`; verified real CUDA GPU runs on `.lipread/conversation.mp4`, `outputs/tvdl-x-media-720p.mp4`, `outputs/mcp_workspaces/2026-11-08-16h33m50s_seed735285245_generate a video.mp4`, `outputs/tvdl-x-clashreport-720p.mp4` (`0.489–33.625 s`, both Automatic and selected-speaker `audiovisual`/`lip` modes), and `9xF35z.mp4` (`0–71.147 s`), plus real two-voice overlapping `zonos3_mini` GPU dubbing to a verified MP4 in an isolated temp output directory.

---

## v0.61.4 (2026-12-18)

### Subtitle Editor — Transactional Timestamp Recovery & Non-Destructive Blur Reordering

- **Transactional timestamp editing (`web/js/lipread.js`)**: Captures the complete pre-edit snapshot (`pairTxn` with `start_ms`, `end_ms`, `timing_source`, `words`, `dirty`, and `beforeRows`) once on focus into a row's start/end pair. Intermediate valid keystrokes update the live timeline and `"Edited"` badge without overwriting `pairTxn` or pushing undo history; invalid/overlapping blur, `Escape`, or unchanged commit restores the full original timestamp pair, `"Timed"` / prior badge, `words` metadata, and timeline state cleanly.
- **Preserve transcript DOM elements across blur & reordering (`web/js/lipread.js`)**: Added `moveRowNode(movedId)` (reordering existing `<article>` elements in place with `moveBefore` / `insertBefore` rather than rebuilding `#lip-rows`), deferred chronological row moves across active pointer gestures in `#lip-rows` until `pointerup` + `click` complete so the first click on **Remove**, **Play**, or another cue's `<textarea>` executes reliably during timestamp blur, and switched `remove.onclick` to ID-based filtering (`r.id !== row.id`).
- **Playwright regressions (`tests/test_studio_ui.py`)**: Added `test_lip_reading_transactional_timestamp_and_blur_first_click` testing sequential typing + invalid blur rollback (verifying restored `words` via word-timed Split), sequential typing + `Escape` rollback, immediate first-click **Play cue**, immediate first-click **Remove cue** after reordering, `Enter` commit preserving DOM node references (`moveRowNode`), and immediate click + typing into another `<textarea>`.

---

## v0.61.3 (2026-12-18)

### Face Tracking Deduplication for Selected-Speaker Lip Reading

- **Suppress MediaPipe same-face duplicate detections (`lipread_tracking.py`)**: Added `dedupe_faces(faces)` inside `detect()` (sorting by face-box area ascending and suppressing inflated ghost boxes with `IoU >= 0.35` or `containment >= 0.75` against a tighter tracked face). Prevents MediaPipe's spurious video-tracking double detections from falsely triggering `"Faces overlap"` when a single speaker is selected on multi-face clips, while keeping genuine overlapping-person guards intact.
- **Verification & Regressions (`tests/test_studio.py`)**: Added `test_lip_reading_dedupes_mediapipe_same_face_ghosts`, and verified selected-speaker lip reading (`0–10 s`) end-to-end both in the CLI worker (`9.82 s`, `99.2%` face coverage, `1475 MiB`) and in the Studio Dev Playwright UI (`9.399 s`, 4 segmented cues) on `outputs/_____________-________________________________________________________________________9xF35z.mp4`.

---

## v0.61.2 (2026-12-18)

### Phase 5 — UI Selection & Keyboard Focus Fixes

- **ID-authoritative subtitle mapping & chronological timestamp commits (`web/js/lipread.js`, `web/js/lipTimeline.js`)**: Attached `data-cue-id` attributes to every timeline block (`.lr-clip`) and transcript row (`article`), and replaced all array-index `children[idx]` lookups across `syncSelectedRow()`, `timeline.position()`, `timeline.setSelected()`, `onEditCue()`, `addCueAtPlayhead()`, and pointer/keyboard clip handlers. Manual timestamp inputs now validate as a start/end pair (`validateCueRange()`), defer transcript DOM reordering until `Enter` or blur outside the pair (preserving Tab navigation and safely reverting invalid/overlapping timestamps), keep transcript, timeline, playback highlighting, exports, Send to Speech, and dubbing payloads synchronized in chronological order, and delete only the intended subtitle.
- **In-place keyboard adjustments & focus preservation (`web/js/lipTimeline.js`, `web/js/lipread.js`)**: Added `timeline.updateCueBounds()` and `timeline.focusCue()` plus `describeFocus()` / `restoreFocus()` across `renderRows()`. Non-reordering keyboard adjustments (`ArrowLeft`/`ArrowRight`, `Shift` 500 ms, `Alt` end trim) update the existing block, transcript inputs, and `"Edited"` timing badge in place without rebuilding DOM or losing zoom/scroll position, and timeline/transcript rebuilds (such as `Ctrl+Z` / `Ctrl+Y` or reordered timestamps) restore focus to the same logical subtitle via `data-cue-id`.
- **Browser regression tests (`tests/test_studio_ui.py`)**: Added `test_lip_reading_reorder_selection_and_keyboard_focus` reproducing both reported bugs directly (post-reorder timeline click + `Delete` + `Undo`/`Redo` + chronological TXT/SRT/Speech/Dubbing + invalid overlap revert + playback highlighting + duplicate-text selection, plus consecutive unrefocused `page.keyboard.press` checks for arrows, `Shift`, `Alt`, zoom/scroll, and undo/redo).

---

## v0.61.1 (2026-12-18)

### Phase 5 Review Fixes — Subtitle Intelligence, Dubbing Scale & Test Stability

- **Unique draft-restored cue IDs (`web/js/lipread.js`)**: Seed `cueSeq` from all restored drafts on load and inside `ensureRowIds(rows)`, enforce collision-free generation in `nextId(extraUsed)`, and repair duplicate row IDs when reopening drafts so `splitSelected()`, `mergeSelected()`, deletion, and undo/redo target only the intended subtitle after browser refresh.
- **Chunk-level overlap deduplication & skipped-section visual activity (`lipread_tracking.py`)**: Track raw recognition-level overlap (`prev_chunk_text`, `prev_chunk_end`) prior to phrase segmentation, trim `words` timestamps in lockstep after `remove_overlap`, and reset overlap context across silent or skipped gaps. Extracted shared `visual_activity(crops, track, openings_seq)` helper and wired it for surviving chunks in `if skipped:` aligned to `first_ms = a`.
- **Word-timestamp invalidation & timing badges (`lipread.js`, `lipTimeline.js`)**: Clear stale `row.words`, reset `timing_source` to `"manual"`, and update the `.lr-timing` badge immediately on inline text edits, time edits, alternative chip picks, and merges; clamp split `row.words` within `[start_ms, end_ms]`; keep `words` and `timing_source` snapshots intact across undo/redo; update timeline cue labels in place via `lipTimeline.updateCueText()`.
- **Natural clause & phrase segmentation (`lipread_segment.py`)**: Tightened `_TIGHT_PRE`, `_CLAUSE_STARTERS`, `_TAG_AUXILIARIES`, `_SUBJECT_PRONOUNS`, and `_boundary_bonus` / `has_clause_break` scoring so unpunctuated transcripts split along clauses and tag questions (`AND THEN ONE BOY DIED` / `YOU FEEL LIKE THAT` / `DON'T YOU`) while preserving word order and Arabic/RTL preposition attachments.
- **Dubbing 600-cue support & live FFmpeg fix (`lipread_dub.py`, `api.py`, `service.py`, `lipread_jobs.py`, `web/index.html`, `web/js/lipread.js`)**: Raised `MAX_DUB_CUES = 600` (`api.LipDubRequest`, `service.dub_video`, `lipread_jobs.readiness().max_dub_cues`), added `#lip-dub-count` readout and over-limit validation in `#lip-dub-dialog`, and switched `build_dub_timeline` to hierarchical 24-cue batches (`DUB_BATCH_SIZE = 24`) using inline `-filter_complex` after live `zonos3_mini` dubbing revealed that WanGP's bundled runtime/FFmpeg 8.1.1 rejected `-filter_complex_script`.
- **Interaction guards & storage fallback (`web/js/lipread.js`, `web/js/lipTimeline.js`)**: Guard `dialog.onkeydown` shortcuts while jobs are active, guard `box.onkeydown` when `#lip-timeline` is disabled, and retry `sessionStorage` draft persistence without `track` curves on `QuotaExceededError`.
- **Failing browser test fix (`tests/test_studio_ui.py`)**: Fixed `test_upstream_vidu_s3_wearact_and_fsrcnn` clicking an already-selected `first.png` `.media-card` (which intentionally opened `#lightbox` per `app.js` and intercepted `#image-enhance-menu .menu-trigger`).
- **Verification & Real GPU Checks**: Added regressions in `tests/test_studio.py` (`test_multi_subtitle_chunk_overlap_and_skipped_visual_activity`, `test_natural_sentence_boundaries_and_dub_limit_boundaries`) and `tests/test_studio_ui.py` (`test_lip_reading_refresh_id_collision_stale_words_and_dub_limits`), verified real GPU recognition (`tvdl-x-media-720p.mp4` and `2026-11-08-16h33m50s_seed735285245_generate a video.mp4`, full + ranged, lip + audio-only, zero words lost/invented) and real GPU dubbing with `zonos3_mini` (`Dubbed-clip-0803d75d.mp4`, 6.08s), and passed full `test_studio` and `test_studio_ui` suites on the final tree.

---

## v0.61.0 (2026-12-18)

- **Lip Reading Phase 5 — Subtitle Intelligence & Interactive Timeline Editing** (`lipread_segment.py`, `lipread.py`, `lipread_tracking.py`, `web/js/lipTimeline.js`, `web/js/lipread.js`, `web/index.html`, `web/css/studio.css`, `tests/test_studio.py`, `tests/test_studio_ui.py`):
  - **Post-recognition subtitle segmentation (`lipread_segment.py`)**: Preserves long-chunk recognition context while splitting chunks into readable sentences/phrases (0.7 s min, 1.5–4 s preferred, 6 s max, ≤42 chars/line × 2 lines, ~350 ms pause sensitivity) with strict word preservation, chronological non-overlapping bounds, and whole-chunk alternative suppression on split cues.
  - **Whisper word timestamps & visual/fallback timing**: Extracted word-level timestamps in `decode_whisper(..., return_words=True)` (`return_token_timestamps=True`, `ts_beams = min(limit, 2)`, and `torch.cuda.empty_cache()` between chunks to prevent multi-chunk VRAM spikes); combined mouth pixel motion with normalized mouth-opening velocity and missing-face masks (`valid_mask`) for `Lip motion` cues (`visual_estimated`) with explicit proportional fallback (`proportional_estimated`) and `Timed` / `Est.` badges.
  - **Interactive subtitle lane, zoom & editing (`lipTimeline.js`, `lipread.js`)**: Added `1×–20×` timeline zoom (`−`/`+`/`Fit`, `Ctrl+Wheel`, horizontal scroll), independent upper analysis selection vs lower draggable/resizable subtitle blocks (clamped to neighboring cues), selected vs playing highlights with auto-scroll, `+ Cue`, `Split` (playhead or text cursor, shortcut `S`), `Merge ↑`/`Merge ↓`, `Delete`, `▶ Cue`, and grouped `Undo`/`Redo` (`Ctrl+Z`/`Ctrl+Y`) synchronized across Transcript, SRT Preview, captions, TXT/SRT exports, Send to Speech, Dubbing, and `sessionStorage` drafts.
  - **Automated tests**: Added `SubtitleSegmentationTests` (3 tests) in `tests/test_studio.py` and `test_lip_reading_phase5_timeline_and_editing` in `tests/test_studio_ui.py`.
  - **Real GPU inference checks (RTX 4080 SUPER)**:
    - `tvdl-x-media-720p.mp4` full (`0..17.263 s`, `audio`): `20.252 s`, `10,294 MiB` peak CUDA, `9` `whisper_word` cues (`word_match=True`).
    - `tvdl-x-media-720p.mp4` range (`1.000..7.000 s`, `audio`): `23.101 s`, `9,824 MiB` peak CUDA, `3` `whisper_word` cues (`word_match=True`).
    - `2026-11-08-16h33m50s_seed735285245_generate a video.mp4` full (`0..8.667 s`, `lip`): `12.969 s`, `1,642 MiB` peak CUDA, `0.995` coverage, `3` `proportional_estimated` cues (`word_match=True`).

## v0.60.1 (2026-12-18)

- Cap timeline selections at the video track duration when audio extends beyond the final frame.
- Keep readable sections in automatic multi-section lip reading. Report skipped times, isolate decoding across gaps and preserve cues outside returned intervals.
- Added worker and browser regressions for partial coverage, selected speakers, duration mismatch and retained subtitles.

## v0.60.0 (2026-12-18)

- Added a Lip Reading timeline with a waveform when available, two draggable range handles, keyboard adjustments, exact time inputs, playhead marking, selection playback and reset. Range changes keep subtitle boundaries independent.
- Placed video and recognition controls beside the transcript, with a stacked layout on small screens. Added caption playback, cue navigation, an SRT preview and grouped export actions.
- Expanded Playwright coverage for reverse selection, dragging each handle, keyboard adjustments, playback, worker timestamps, busy controls, reset, preview and export.

## v0.59.1 (2026-12-18) [34f6770](https://github.com/omar92/WanGP_QOL/commit/34f67706acba3b20c84e49eb1f55a4992d2be3c4)

- Dubs of uploaded videos now appear in History with source links. Recheck the source before publishing and clean only job-owned cue files. Bound each voice to its cue with a short fade and report overlong lines in the queue.
- Renamed the Whisper tracking option to **Audio with face tracking**. Show the active decoder and explain that selecting a face does not isolate its voice.
- On long selections, prefer pauses in audio or aligned mouth motion near cue boundaries. Use overlapping decoder windows at hard cuts, remove matching multi-word overlaps and skip silent audio chunks.
- Check Whisper model and processor components, repair incomplete downloads and resume setup separately from transcription after reopening or reloading the tab.
- Added backend and browser regressions for timing, publishing, installation, setup recovery, labels, silence and segmentation. Native ZONOS3 testing confirmed a two-cue uploaded MP4 in History with subtitles, a warning for the trimmed second cue and silence after it. Two side-by-side LRS2 clips gave distinct lip-only estimates. The repeated 20.64-second fixture still produced inaccurate words.

## v0.59.0 (2026-12-18)

- **Automatic multi-chunk long-range analysis & Milestone 4 Speech Reconstruction / Dubbing** (`lipread.py`, `lipread_tracking.py`, `lipread_jobs.py`, `lipread_dub.py`, `service.py`, `api.py`, `web/index.html`, `web/js/app.js`, `web/js/lipread.js`, `web/css/studio.css`):
  - **Multi-chunk long-range lip reading (up to 600 s)**: Added `plan_chunks()` to split ranges >16 s evenly into ≤16 s chunks without tiny trailing slivers, reused a single loaded Auto-AVSR or Whisper model across all chunks in one job, propagated manual speaker boxes across adjacent chunks around the anchor chunk, and returned per-chunk `cues` plus a merged `estimated_transcript` in `#lip-dialog`.
  - **Send to Speech & Timed Video Dubbing (`lipread_dub.py`, `POST /api/video/lipread/dub`)**: Added **Send to Speech** (switches Studio to `Speech → Text to speech` with the merged transcript) and **Dub video…** (`#lip-dub-dialog` with Speech TTS model picker, optional voice reference upload, `replace`/`mix` audio + volume slider, and optional embedded `mov_text` SRT subtitles). Synthesizes each cue through Studio's Speech generation pipeline, aligns timing via bounded FFmpeg `atempo` (`0.85x–1.25x`) + `adelay` + `amix`, cleans intermediate cue files, and publishes a new `Dubbed-*.mp4` in History with `.studio-sources` lineage.
  - **Simulated tests**: Added `test_lip_reading_chunking_and_multi_chunk_tracking` and `test_lip_reading_dubbing_timeline_and_api` in `tests/test_studio.py`, and `test_lip_reading_long_chunking_speech_and_dub` in `tests/test_studio_ui.py`.
  - **Real GPU check (RTX 4080 SUPER, `long.mp4`, 0–20.640 s)**: Single request automatically balanced into 2 chunks (`0–10.320 s` and `10.320–20.640 s`), loaded Auto-AVSR once (`Chunk 1/2 · Loading Auto-AVSR`), and merged `"THANK YOU THANK YOU"` (`1.0` coverage, `10.79 s`, `1,401 MiB` peak CUDA).

## v0.58.0 (2026-12-18)

- **Lip Reading Milestone 3A — On-demand downloads, audio-assisted & Arabic Whisper modes, and alternative predictions** (`lipread.py`, `lipread_tracking.py`, `lipread_jobs.py`, `service.py`, `api.py`, `web/index.html`, `web/js/lipread.js`, `web/css/studio.css`):
  - **On-demand model setup with confirmation popup**: Replaced manual CLI setup notices with `#lip-download-dialog` confirmation before downloading missing Auto-AVSR or Whisper files (`POST /api/video/lipread/setup` + `GET /api/video/lipread/{id}` polling and cancellation). Automatically detects and reuses local `ckpts/whisper-large-v3/model.safetensors` (`~3.5 MB` processor download into `.lipread/whisper-processor/`) or downloads `openai/whisper-large-v3-turbo` when local weights are absent.
  - **Audio-assisted (`Audio + Lips`) & `Audio only (Whisper)` modes + Multilingual / Arabic**: Added `StudioService.lip_probe()`, `POST /api/video/lipread/probe`, `audio_command()` (`-vn -ac 1 -ar 16000 -f f32le`), and `decode_whisper()` supporting `Auto-detect`, `English`, `Arabic` (`ar`), `French`, `Spanish`, `German`, `Chinese`, and `Japanese`. Silent videos disable audio modes; `Audio + Lips` runs face/mouth tracking alongside Whisper and warns without failing on low visible mouth movement.
  - **Alternative sentence predictions**: Added `decode_candidates()` in `lipread.py` (Auto-AVSR beam hypotheses) and multi-beam Whisper candidate deduplication, surfaced as clickable `.lr-alt` chips below each cue textarea.
  - **Simulated tests**: Added `test_lip_reading_audio_modes_probe_setup_and_alternatives` in `tests/test_studio.py` and `test_lip_reading_audio_download_confirm_and_alternatives` in `tests/test_studio_ui.py`.
  - **Real GPU inference checks (RTX 4080 SUPER, `00003.mp4`, 0–1.72 s)**:
    - On-demand setup downloaded the Whisper processor into `.lipread/whisper-processor/` while reusing local `ckpts/whisper-large-v3`.
    - `lip` mode: `"THROUGH WHAT THEY CALL A KNIFE BLOCK"` + 2 alternatives (`"TO WHAT THEY CALL A KNIFE BLOCK"`, `"SO WHAT THEY CALL A KNIFE BLOCK"`), `1.0` coverage, `7.419 s`, `1,150 MiB` peak CUDA.
    - `audio` mode: `"Through what they call a knife block."`, `16.185 s`, `5,157 MiB` peak CUDA.
    - `audiovisual` mode: `"Through what they call a knife block."`, `1.0` coverage, `13.582 s`, `5,157 MiB` peak CUDA.

## v0.57.0 (2026-12-18)

- **Lip Reading Phase 2 in Studio** (`lipread.py`, `lipread_tracking.py`, `lipread_jobs.py`, `service.py`, `api.py`, `web/index.html`, `web/js/app.js`, `web/js/lipread.js`, `web/css/studio.css`):
  - **Isolated subprocess worker & speaker tracking**: Added `--worker` mode to `lipread.py` (preserving Phase 1 CLI output and adding standalone import fallback), `lipread_tracking.py` for normalized face detection (`preview`), bidirectional spatial + landmark tracking with overlap/scene-cut/loss rejection (`selected_track`), CUDA synchronization before timing/memory readouts, and `lipread_jobs.py` for bounded in-memory text-only jobs (`LipJobs`), cached checkpoint readiness (`readiness()`), non-JSON stdout filtering, generation-queue serialization, and child-process cancellation/cleanup.
  - **Text-only Lip Reading API & source validation**: Added `StudioService.lip_source()` (validating gallery videos and `studio_uploads/` videos by path/revision, with PyAV duration fallback) and `GET /api/video/lipread/status`, `POST /api/video/lipread/faces`, `POST /api/video/lipread`, `GET /api/video/lipread/{job_id}`, and `POST /api/video/lipread/{job_id}/cancel`.
  - **Lip Reading Studio dialog & exports**: Added **Tools ▾ → Lip Reading…** in Preview and Lightbox, and **Enhance → Lip Reading…** in the video History card context menu; added `#lip-dialog` with 0.52–16 s range controls, **+ Add range**, frame-level **Select face** click/drag bounding box, live tracked face overlay during cue playback, midpoint mouth crop preview, inline cue editing, Copy, and chronological UTF-8 `.txt` / `.srt` export with session-scoped draft/job recovery and focus restoration on close.
  - **Simulated tests**: Added backend (`LipReadTests` covering selection/discontinuities, API validation/cancel/upload/generation-guard, and real subprocess worker boundary) and Playwright UI (`test_lip_reading` covering all 3 entry points, cancel/retry, manual speaker selection, editing, copy, TXT/SRT downloads, focus return, and 390px/1366px light/dark layouts) regressions.
  - **Real GPU inference checks (RTX 4080 SUPER, visual-only)**:
    - Muted clip `00003.mkv` (0–1.72 s): `"THROUGH WHAT THEY CALL A KNIFE BLOCK"` (exact match to reference), 100.0% face coverage, 5.116 s, 1,150 MiB peak CUDA.
    - Same clip with audio `00003.mp4` (0–1.72 s): identical `"THROUGH WHAT THEY CALL A KNIFE BLOCK"`, 100.0% coverage, 5.016 s, 1,150 MiB peak CUDA.
    - Two-person clip `pair.mp4` (0.08–1.40 s, manual speaker box at 0.60 s): `"THROUGH WHAT THEY CALL A KNIFE"`, 100.0% coverage, 4.848 s, 1,075 MiB peak CUDA.
    - Long >16 s clip `long.mp4` in Playwright: preselected `16.000` s, cancelled cleanly, analyzed `17.200`–`18.920` s across page reload/reconnect (`"THROUGH WHAT THEY CALL A KNIFE BLOCK"`, 100.0% coverage, 5.19 s, 0 JS errors).
    - Local regression clip (0–8.667 s): completed with 99.5% face coverage (matching v0.56.1 single-duplicate tolerance), 8.228 s, 1,642 MiB peak CUDA.
  - **Restart note**: Restart WanGP (and reload Studio) after pulling these changes so FastAPI mounts the new `/api/video/lipread*` endpoints and serves updated `web/` assets.

## v0.56.1 (2026-12-18)

- Lip reading now tolerates one or two consecutive ambiguous frames and reports the time of sustained multiple detections. Added regression coverage for both cases after reproducing a single duplicate detection at 3.92 seconds.

## v0.56.0 (2026-12-17)

- Added an optional [English lip reading CLI](README.md#lip-reading-experiment-command-line) with isolated downloads, face mesh tracking, mouth motion checks, Auto-AVSR decoding and per-clip timing and memory reports. Added tests for visual-only extraction, duration bounds, motion filtering and checkpoint rejection.
- Tested on an RTX 4080 SUPER using seven video-only clips. The four [LRS2 samples](https://huggingface.co/datasets/zhangbo2008/LRS2_partly) (00001–00004) had 8 word edits over 30 reference words (26.7% WER). The three [GRID commands](https://huggingface.co/datasets/wissemkarous/lipreading) (s1 bbaf2n, bbaf3s, bbaf4p) had 17 over 18 (94.4% WER). Scoring used uppercase whitespace tokens without number expansion. Only one sentence matched exactly. These small development samples cannot establish general accuracy.
- 17.24 seconds of video took 15.84 seconds after 5.00 seconds of startup. Peak PyTorch CUDA allocation was 1,167 MiB. A repeated still frame was rejected.

## v0.55.0 (2026-12-17)

- Universal download size estimates & persistent fingerprint caching (`download_size.py`, `service.py`, `api.py`, `web/js/app.js`, `tests/test_studio.py`, `tests/test_studio_ui.py`):
  - **Persistent fingerprint cache (`outputs/.studio-download-sizes.json`)**: Added `DownloadSizeCache` storing per-URL byte sizes, HuggingFace repo tree listings, and target entries keyed by the SHA-256 fingerprint of the sorted missing URLs. Cached totals survive restarts and return immediately (even offline) as long as what will be downloaded has not changed; adding or installing files updates only the changed URLs. `list_catalog()`, `model_schema()`, and `list_postprocesses()` hydrate cached `download_size_bytes` without network calls.
  - **Faster & broader backend resolution**: Read HuggingFace `X-Linked-Size` without redirects, resolved unlisted repository folders via the HuggingFace repo tree API, parallelized multi-file lookups with `ThreadPoolExecutor` (`BoundedSemaphore(4)` with brief wait), and added download-size resolution for soundtrack models (`studio_mmaudio`, `studio_prismaudio`, etc.), post-processors (`GET /api/postprocess/{kind}/{process_id}/download-size`), and preset LoRAs (`GET /api/models/{model_type}/presets/{preset_id:path}/download-size`).
  - **Universal Studio UI display**: Automatically fetch and show download sizes on the Active Model Bar (`#active-model-meta`), Image Editor header (`#editor-model`), collapsed Model Picker groups on `toggle`, Upscale & Post-Process / Audio & Voice tools (`#upscale-dialog` badges and `#upscale-run-btn`), Preset Bar/Browser/quick-preset buttons (`#profile-state`, `#profile-list`, `#editor-fast`), and `Download needed` confirmation dialogs.
  - Added backend (`DownloadSizeTests`) and Playwright (`test_download_sizes_everywhere`) regressions.

## v0.54.1 (2026-12-17)

- Header now shows the Studio version next to the WanGP Studio name, read live from `plugin_info.json`, and the version badge links to the GitHub repo (https://github.com/omar92/WanGP-Studio) in a new tab.

## v0.54.0 (2026-12-17)

- Action-bar parity, Mask Painter zoom/cursor & keyboard/ARIA polish (`web/index.html`, `web/css/studio.css`, `web/js/app.js`, `tests/test_studio_ui.py`):
  - **Preview / Lightbox / History action parity**: Unified **Load with new seed** across Preview (`#preview-variation-btn` for image, video, audio, and 3D) and Lightbox (`#lb-variation-btn` for audio/3D alongside image/video `Tools ▾`); added **Use as audio ref** (`#audio-use-ref-btn`, `#lb-audio-use-ref-btn`) to Preview and Lightbox for audio items; added **Add as reference** (`add-ref`) to Lightbox image `Edit ▾` and **Trim here & Extend**, **Save frame as PNG**, and **Use last frame → AI Edit** to Lightbox video `Edit ▾`.
  - **History context-menu parity & bug fix**: Added missing image editors (*Character Swap*, *Quick Edit (Viggle Turbo)* via shared `runViggleTurbo()`, *Style Transfer*, *Image to image / Control*, *Remove Background*, *Layer Decomposition*) and capability-disabled guards across image/video items (`ai_upscale`, `end_frame`, `ref_images`, `remake`, `soundtrack`, `ai_edit`), fixing a broken `openAiUpscale(item)` call in `openCardContextMenu` to invoke `sendImageToAiUpscale(item)`.
  - **Mask Painter zoom/pan & live brush cursor**: Added `#mask-zoom-out`, `#mask-zoom-label`, `#mask-zoom-in`, `#mask-zoom-fit`, wheel zoom (`100%`–`600%`), `Space + drag` / middle-mouse panning, and a live circular `#mask-cursor` tracking brush size over `#mask-draw-canvas`.
  - **Keyboard & ARIA polish**: Added `ArrowDown`/`ArrowUp`/`Home`/`End`/`Escape` navigation + focus restoration to `.menu-trigger` for `.action-menu` popovers and `#card-context-menu` (with `ArrowRight`/`ArrowLeft` submenu support), `ArrowDown`/`ArrowUp`/`Home`/`End` selection and `role="presentation"` group headers in `#upscale-cards`, `aria-activedescendant` tracking on `#prompt-input` for `@` mentions, and guarded global `ArrowLeft`/`ArrowRight` gallery browsing inside buttons/menus/listboxes/dialogs.
  - Added Playwright regression (`test_action_parity_mask_painter_zoom_and_keyboard_a11y`).

## v0.53.0 (2026-12-17)

- Native Voice Replacement, Audio Edit & dynamic Soundtrack discovery (`service.py`, `web/index.html`, `web/js/app.js`):
  - Replaced hardcoded soundtrack model discovery with dynamic `_soundtrack_methods()` discovery from `postprocessing.audio_processors` (`AUDIO_PROCESSOR_TYPE_SOUNDTRACK`), keeping `SOUNDTRACK_METHODS` as fallback.
  - Expanded `/api/postprocess/catalog` and `/api/postprocess` (`_processor_settings`, `_download_needed`, `postprocess`) to expose and run `audio_edit` processors on audio items (`session.submit_audio_postprocessing`) and `voice_replacement` / external `audio_media_id` soundtrack remux processors on video items (`session.submit_audio_remux`), with safe audio attachment resolution.
  - Added **Audio tools…** for audio items (Preview, Lightbox, and History context menu), **Voice & Audio tools…** under Video `Tools ▾` / Lightbox / History `Enhance`, and audio file parameter uploaders inside `#upscale-dialog`.
  - Added backend (`test_dynamic_soundtrack_and_audio_voice_postprocessors`) and Playwright (`test_audio_and_voice_postprocess_tools`) regressions under simulated sessions.

## v0.52.0 (2026-12-17)

- Persistent Queue recovery, `Cancel all` & stale temp sweep (`service.py`, `api.py`, `web/index.html`, `web/js/app.js`):
  - Added `.studio-jobs.json` job history persistence across server restarts (marking interrupted `queued`/`running`/`cancelling` jobs as `error` with `"Interrupted by server restart."`) and automatic startup cleanup of stale `.studio-*` / `studioTile_*` / `studioOutpaint_*` / `studioSound_*` temp directories (`_sweep_stale_temp_dirs`).
  - Added `cancel_all_jobs()`, `POST /api/jobs/cancel-all`, and the Queue header **Cancel all** button to stop all active jobs at once.
  - Persisted job recovery snapshots in `localStorage` (`studio.jobRecovery.v1`, guarded until `api/jobs` hydrates) so **Retry** and **Edit settings** survive page reloads, and extended recovery to `postprocess`, `cut`, and `export` jobs alongside generation jobs.
  - Added backend (`test_queue_persistence_cancel_all_and_temp_sweep`) and Playwright (`test_persistent_queue_recovery_and_cancel_all`) regressions under simulated sessions.

## v0.51.0 (2026-12-17)

- 3D gallery preview, paired sidecar management & trash cleanup (`service.py`, `api.py`, `web/js/app.js`, `web/css/studio.css`):
  - Paired WanGP's `<stem>.png` thumbnail and `<stem>_cameras.json` sidecars with `.glb`/`.ply` outputs: hid `<stem>.png` from duplicate standalone image cards, rendered `<stem>.png` thumbnails on 3D History cards, and moved/restored `.png` and `_cameras.json` together in `.studio-trash` / `restore_trash`.
  - Probed `mesh_summary` (`asset_summary`) and `viewer_options` (`splat_viewer_options`) on 3D gallery items and surfaced mesh/splat geometry stats in Preview, Lightbox Details, and `GET /api/media-meta`.
  - Added cached on-demand 3D angle rendering via `GET /api/3d/view` (`render_asset_views`) and `.mesh-preview` angle controls (`Preview`, `Front`, `3/4`, `Left`, `Right`, `Back`, `Top`, `Download`) in Preview and Lightbox.
  - Added backend (`test_3d_gallery_pairing_trash_and_view_endpoint`) and Playwright (`test_3d_preview_and_sidecar_pairing`) regressions under mocked 3D rendering.

## v0.50.6 (2026-12-17)

- Upstream compatibility crash-proofing (`service.py`, `web/js/app.js`, `tests/test_studio.py`, `tests/test_studio_ui.py`):
  - **WearAct video-edit mode (`UV` → `UVI`)**: `_video_edit_choices` emits `"UVI"` when a hidden/forced guide choice requires a reference image and declares `"I"` in `image_ref_choices`; `_prepare_settings` enforces `"UVI"` when references are attached (preserving any `"A"` mask suffix) even if `"UV"` was submitted; added `capabilities.ref_needed` so `Edit a video` requires the garment reference before enabling Generate.
  - **Vidu S3 Edit (`UV` ↔ `UVI`)**: Default to `"UV"` when no reference images are attached and `"UVI"` when references are attached; auto-correct `#video-edit-mode` when references are added or removed and enforce matching `"UV"`/`"UVI"` on the backend.
  - **Reference-count guards**: Added verified `("vidu_s3_editing_mini", 2)` handler fallback, aligned `capabilities.single_reference` with `one_image_ref_needed`, and enforced `_reference_limit(...)` in `_prepare_settings` for video-edit models (failing early with the exact limit instead of falling back to 16).
  - **FSRCNN & tests**: Verified dynamic post-process catalog handling ignores extra fields (`realtime`), normalizes `[1.5, 2.0]` multipliers, and handles checkpoint inventories cleanly; added unit and Playwright regressions under simulated sessions.

## v0.50.5 (2026-12-17)

- Backend & API fixes (`plugin.py`, `api.py`, `video.py`, `soundtrack.py`, `service.py`):
  - Requested `exec_prompt_enhancer_engine` in `plugin.py` so live Music `Write lyrics & style` (`song_draft=True`) no longer fails with `AttributeError`.
  - Added `-map_metadata -1` in `crop_args` and `export_video` so cropped/exported MP4s do not retain stale embedded source tags over updated `.json` sidecars; resolved `ffprobe` via sibling binaries / `resolve_media_binary` with PyAV fallback (`_inspect_video_pyav`) and uncached `render_copy` probing; added `publish_file` atomic copy fallback when `hardlink_to` fails; guarded `_video_copy` against unknown `model_type`s and used `.get("codec")` in `soundtrack.py`.
  - Stopped `enhance()` from writing temporary mask/outpaint PNGs (`write_temp_media=False`), moved synthesized mask/outpaint inputs into `.studio-work/` with ref-counted batch cleanup on completion/error/cancel, and excluded internal generated files from `reference_uploads()`.
  - Cleared stale preset prompt-type flags on non-audio tasks before applying current attachments; recorded `task` and `canvas["mode"]` in `.studio-sources` (fixing `Load settings` for `Audio-driven video` with visual inputs) and fell back cleanly when crop/export sources were deleted or changed.
  - Accepted `None` for `GenerateRequest.seed`/`batch_size`, handled non-text WebSocket frames in `/api/events`, capped `_upscale_plan` pixel bounds, rotated EXIF dimensions in `_probe_media_meta`, degraded `preview_prompt` gracefully without attachments, sliced `list_gallery_page` before probing when `needle == ""`, clamped batch seeds, published `gallery` events in `save_frame`, and recorded accurate `media_type` in `export_video`.
- Frontend & UI/UX fixes (`web/index.html`, `web/css/studio.css`, `web/js/app.js`):
  - Added `popover="manual"` Top Layer toast rendering so notices stay visible above open `<dialog>.showModal()` modals; fixed 14 UTF-8 mojibake strings in `web/index.html`.
  - Improved light-theme WCAG contrast (`.upscale-best`, `.upscale-download`, `.preset-part`, `.compare-banner .small-btn:hover`), viewport-clamped `.action-menu` popovers, upward Lightbox popovers, right-aligned `#prompt-history-popover`, Grid + Focus visibility (`.stage.gallery-expanded:not(.focus)`), and mobile Inspector ordering.
  - Stopped background WS `preview` events from closing open `.action-menu` popovers when `Follow generation` is off; unified `Escape` menu precedence in Lightbox and Focus mode; added explicit `<video>`/`<audio>` teardown (`pause`/`removeAttribute('src')`/`load()`); added `refreshGallery()` on WS reconnect.
  - Guarded `restoreSettings()` against partial metadata and out-of-order audio/preset state; disabled `#song-write` until schema loads and guarded `Edit a video` Strength visibility, `mediaSize()` / `layoutPair()` / `updateView()` zero-dimension math, `audio`/`3d` Compare gating, Crop/Trim inputs and `timeline.key()`, `paintLens()`, `syncVideoPair()` `ended` rewind, `continueCut()` Windows paths, embedded-tab grip resizing, and Model Picker bounds; added `Remove @ImageN` quick repair, `insertAfter` tray DnD, `removeGalleryImage()` count sync, and History context-menu Compare deduplication.
- Docs & metadata (`README.md`, `ROADMAP.md`, `AGENTS.md`, `plugin_info.json`):
  - Updated `README.md` (28-task count, `#reuse-lineage-and-recovery` anchor, current Preview/Lightbox/History action bars & menu labels, shortcuts table, Architecture & File Map, full `py_compile` module list, and the 4 missing API reference table routes), aligned `ROADMAP.md` tracker/labels and `AGENTS.md` guidance, and bumped `plugin_info.json` (`0.50.5`, `2026-12-17`, `wan2gp_version` `21.32`).
- Tests (`tests/test_studio.py`, `tests/test_studio_ui.py`):
  - Added 6 backend regression tests and `test_ui_regressions_top_layer_menus_compare_and_recovery` in Playwright (75 backend tests and 33 UI tests passing under simulated model sessions).

## v0.50.4 (2026-12-16)

- README: selling-page opening highlighting best features and why Studio over the main WanGP UI.

## v0.50.3 (2026-12-16)

- README: updated stale menu names (Tools/Recreate this/Full size) to Enhance/Load settings/Details.

## v0.50.2 (2026-12-16)

- Fixed module startup and limited size checks to two visible models at once. Update badges in place.
- Estimate missing WanGP variants and dependencies using HEAD only. Cache successful metadata and allow retries.
- Added backend and browser regressions for size estimates and picker startup.

## v0.50.1 (2026-12-16)

- Download-needed model tags now show the required download size (computed from model file URLs, cached; loaded lazily so the catalog stays fast).

## v0.50.0 (2026-12-16)

- Added Audio → Create audio for video and video Enhance → Generate audio, including the lightbox and History. MMAudio and PrismAudio use native remuxing, source timing, editable prompts and download confirmation.
- Added four sound presets, automatic mix or replace, adjustable generated volume, temporary playback, Queue review, MP4 or generated WAV saving, discard and local settings recovery.
- Added API validation and browser coverage using simulated processor output with real FFmpeg mixing, preview and save. No model downloads or GPU inference.

## v0.49.2 (2026-12-16)

- Clear stale model searches on task changes. Show the hidden compatible count and a Clear filters button when a filter empties the picker.
- Recognize HeartMuLa song models under Music. Added catalog and picker regressions.

## v0.49.1 (2026-12-16)

- Audited Audio and Speech against the native catalog. Excluded transcription engines from generation, routed reference-only speech models to Voice reference, clarified H3 script syntax, checked recording length and corrected History audio routing.
- Fixed conditional ABC score requirements in the picker, numeric score export, ACE-Step planning and solver defaults, Fish Drama3 Top P, H3 step-skipping controls, sampling bounds and local recovery of omitted sampling and guidance overrides. Removed unrelated controls and placeholder step counts, limited inpaint timings to Inpaint and restored requested duration when native output lengths differ.
- Added API and browser regressions for audio controls, source switching, History and queued settings. See the [model checklist](AUDIO-AUDIT.md) for verification limits.

## v0.49.0 (2026-12-16)

- Added eight editable Music recipes, mood, tempo and vocal chips, and one-sentence lyrics and style drafting through Enhance.
- Added backend song response checks and browser coverage for editing and submitting drafts.

## v0.48.0 (2026-12-16)

- Added model-specific speech instructions, language and speaker selection, music planning, source modes, up to three recording roles, ABC upload and independent dialogue cleanup. Presets and Recreate this retain the selected settings.
- Added lyric section buttons, style hints, duration shortcuts and model-specific duration, strength and negative prompt defaults. Validate increments, continuation length, edit strength and required inputs.
- Show inference steps, CFG and supported sampling controls. Preserve fixed settings and skip quality scaling for placeholder step counts.
- Added backend and browser regressions for audio sources, voice settings, negative prompts, sampling, model switches and music shortcuts.

## v0.47.0 (2026-12-16)

- Added shared pointer zoom, independent or linked pan, Fit, fullscreen, persistent view across layouts, Swap, paused Space preview, A/B labels, a difference overlay and a 3x inspection lens.
- Added automatic crop and image outpaint registration, overlap clipping, manual alignment and independent fitting. Saved output placement in local source links and exposed it through gallery lineage.
- Unified video playback controls, added nominal frame steps and millisecond timing, and kept media transforms separate from controls.
- Added backend placement checks and isolated browser regressions for transformed crops, outpaint positioning, divider state, manual movement, Space, fullscreen, inspection controls, video wheel zoom, dragging and stepping. Real GPU render quality remains unverified.

## v0.46.0 (2026-12-16)

- Unified image and video cropping with a persistent Save copy footer, continuation menu, responsive settings, eight handles, exact coordinates, aspect presets, zoom, pan, grid, preview, transforms, undo and redo.
- Added horizontal flip and clockwise rotation to the image crop API. Keep custom resize settings across framing changes and restore aspect and transform state on reset.
- Replaced duplicate video sliders with one filmstrip, optional short-clip waveform, draggable range, editable endpoints, keyboard stepping, looping and timeline zoom. Use the original video cut API and queue.
- Enabled Load settings for crop recipes, saved image recipes alongside source links and preserved image comparison across duplicate gallery events. Tested save → reopen → save for both formats.
- Fixed startup without a saved draft. Added PNG pixel and validation checks, desktop and narrow editor tests, payload and save checks, and updated browser tests for the current menu groups.
- Verified an eight-second synthetic clip trimmed to seconds 2–7 with 120 frames and one audio stream at 204 × 360. Remaining review covers real-world multi-track audio sync, variable frame rates and touch-device ergonomics.

## v0.45.0 (2026-12-16)

- Applied Antigravity menu review: image Enhance on preview bar, Use in menu for handoffs, Frames menu for video with Save frame as PNG, Trim here & Extend in video Edit, More menu Load/Compare & Source/Share groups without Favorite/Download duplicates, Load with new seed, honest Load prompt + seed tooltip, History menu mirrors preview structure, Lightbox names unified.

## v0.44.0 (2026-12-16)

- Reorganised preview bar and History menu with Omar: one-row bar (Animate/Extend, Edit, Enhance, Load settings, Load prompt + seed, More, Details, delete icon), grouped Edit/Enhance/More menus, Current frame and Last frame submenus (Animate, Continue from here, AI Edit), History menu submenus, honest names (Load settings instead of Recreate, Details instead of Full size), Copy prompt/Download/Favorite/Add as reference where missing, duplicates removed.

## v0.43.2 (2026-12-16)

- Full size details now show the LoRAs used with weights, negative prompt, steps and guidance, plus reference thumbnails labelled @ImageN (missing references shown as missing, not broken). Requested by Omar during the phase 3 review.

## v0.43.1 (2026-12-16)

- Finished and failed queue cards now have a dismiss button, so individual cards can be cleared without using Clear finished. Requested by Omar during the phase 2 review.

## v0.43.0 (2026-12-16)

- Music is now a first-class Audio task: music models are detected by declared capability or music-style prompt, with separate Music, Sound effects and Audio variation routing instead of falling into Speech.
- Added lyrics plus Music style fields, model-range duration control and source-audio strength for variations, with backend validation and Recreate restoring duration, style and strength.
- Added backend and browser regressions for music classification, parameters and queued settings. Finished and committed by Syl after Codex hit its usage limit mid-phase; no real music generation run yet.

## v0.42.0 (2026-12-16)

- Added export presets, optional CRF, encoder checks and Recreate. Original download remains unchanged.
- Tests decode all six output formats, check audio, compare original bytes and drive export from History.

## v0.41.0 (2026-12-16)

- Added video A/B details, audio selection, shared looping, linked zoom and proportional playback. Align direct trim results to their parent and avoid wipes for differing aspect ratios.
- Extended playback regressions for audio, zoom and timing controls.

## v0.40.0 (2026-12-16)

- Added optional combined video upscaling and interpolation, separate parameter sets and a combined estimate. Preserve the single-tool request and save both processors for Recreate.
- Browser tests assert one queue submission. Backend tests reject duplicate types and verify both processors are recorded.

## v0.39.0 (2026-12-16)

- Added a shared video crop, resize and trim editor with aspect presets, range preview, output transforms, audio handling, cancellation and optional next tasks.
- Verify staged H.264 output before publishing, keep source links and restore editing recipes. Added real rendering, metadata, validation and browser payload tests.

## v0.38.0 (2026-12-16)

- Added Choose frame with a filmstrip, precise seeking, keyboard stepping, speed, loop, PNG save/download and composer destinations. Transfer playback position between Preview and Full size. Stop offscreen History playback.
- Frame extraction now reports invalid positions and decode failures. Added tests for frame boundaries, source timestamps and the History picker.

## v0.37.0 (2026-12-16)

- Added on-demand video and audio stream inspection, conversion warnings, versioned source links and off-page video processor source recovery.
- Added cancellable local render helpers, real encoder checks and atomic publication. Tested fractional frame rates, audio, stale revisions, invalid sizes, cancellation and the Full size details control.

## v0.36.0 (2026-12-16)

- Added page-local recovery for failed and cancelled generation jobs, one-item retry, seed and task details, queue error notices and Clear finished. Memory recovery actions now target the submitted draft.
- Added model setting search and override filtering, consistent availability badges, incompatible choice gating and model switch notices.
- Added batch seed assertions and a browser regression for filters, retry after composer changes, draft recovery and clearing finished entries.

## v0.35.1 (2026-12-16)

- Fixed Studio startup when a saved prompt contains image references. Prompt History now waits for task selection so the model picker, media History and other controls can load.
- Added a browser regression for embedded and standalone startup with saved references and switching back to the matching task.

## v0.35.0 (2026-12-16)

- Split video enhancement into Upscale resolution and Interpolate frames across Preview, Lightbox and History. Filter by native type, keep independent settings and route Recreate to the saved tool.
- Prefer 2× for spatial upscaling when offered without an explicit or saved default.
- Added video estimates, explicit unknown installation status, download filtering and compact media details using the existing probe. Image processing and single-processor submission remain separate.
- Added video metadata and browser regressions covering both layouts, processor isolation, search, saved options, Recreate and queued settings.

## v0.34.0 (2026-12-15)

- Unified authored text, editor instructions and presets for generation, submitted prompt preview and Recreate. Added server validation, explicit missing links, persistent card identities, automatic renumbering and reference Undo.
- Enabled Enhance with linked references, conservative recovery including WanGP visual tags, repair review and Undo across edits and moves.
- Added searchable labels, keyboard navigation, mention counts, pinned-slot hints, Add and Sets controls, history restoration and task-aware set management.
- Added backend validation and preview comparisons plus browser regressions for mutations, recovery, embedded keyboard use, saved sets and history.

## v0.33.1 (2026-12-15)

**Capability-Driven `@ImageN` Mentions Across All Reference-Taking Tasks**

- **Expanded `@ImageN` task eligibility**: Replaced the hardcoded 6-task `MENTION_TASKS` allowlist in `web/js/app.js` with capability-driven gating (`mentionsEnabledForTask` + `modelAcceptsRefs`), enabling positional `@ImageN` mentions across **Animate an image**, **Image to image**, **Edit a video**, **Outpaint a video**, and **Audio-driven video** alongside the existing six tasks (**AI Edit**, **Style Transfer**, **Character Swap**, **Edit with references**, **Reference to video**, **Remake a video**), while keeping mentions off in Speech, negative prompts, **Remove Background**, **Layer Decomposition**, **AI Upscale**, **Inpaint**, **Image to 3D**, **Extend a video**, and **First and last frame**.
- **Model-capability gating**: When the active model does not accept reference images, the `@` picker will not open, existing `@ImageN` tokens display a broken-mention warning explaining the model ignores references, and submit never rewrites `@ImageN` into `image N` without submitted `image_refs`.
- **Tests & Docs**: Added Playwright UI and backend regression tests covering **Animate an image**, **Image to image**, **Edit a video**, **Outpaint a video**, **Audio-driven video**, missing-ref and unsupported-model gating, and `@ImageN` → `image_refs[N-1]` payload alignment, plus updated `README.md`.

## v0.33.0 (2026-12-15)

**Reference UX Polish — Unified Reference Tray & `@ImageN` Mentions**

- **Unified Reference Tray (Phase 1)**:
  - Replaced separate trigger buttons, chips, empty dropzones, and duplicate editor role rows with one DOM-reusing reference tray (`#attachment-chips`) handling `image_refs`, single slots (`image_start`, `image_end`, `image_guide`, `video_guide`, `video_source`, `audio_guide`), and paired `image_mask` / `video_mask` guide overlays (`Paint mask` / `Repaint`, upload, remove, Ignored status).
  - Video cards use `preload="none"` + hover-play + click-to-inspect; audio cards include inline playback and duration; all 16-reference cards stay compact inside a scrollable grid even at narrow widths (`<= 520px`).
  - Verified limits (`reference_limit`, `editor.limit_verified`, control-route `V` limit = `1`) show `"N of M images including the original"` in editor tasks and plain count without invented caps when unverified; switching to a lower-limit model marks extra cards `Over limit` without truncating.
  - Enforced positional pinning (`Original` `#1` in editors, `Style` `#2` in `Style Transfer`), drag-handle-only reorder + keyboard `←`/`→` / `Alt+Arrow` + `aria-live` announcements, drop-type discrimination (drag-on-card replaces that card; drag-on-tray/add-tile appends and fills missing slots first; multi-file append keeps selection order, reports partial appends at limit, and isolates per-file failures), and added History card `Add as reference`.
- **`@ImageN` Mentions & Metadata Persistence (Phase 2)**:
  - Plain `<textarea>` `#prompt-input` with word-boundary `@` combobox picker (`AI Edit`, `Style Transfer`, `Character Swap`, `Edit with references`, `Reference to video`, `Remake a video` only; IME-safe, non-intrusive on emails).
  - Positional `@ImageN` tokens show `"mentioned ×N"` card badges and caret highlight, surface one-click **Update mentions** (`#mention-banner`) when cards reorder/remove, suppress automatic `Build prompt` overwrite, disable **Enhance prompt** with a tooltip while mentions exist, warn on broken mentions (including Prompt History / Preset recall) and dismissibly on unmentioned editor refs, and resolve `@ImageN` → `image N` once on submit after preset-prompt merge.
  - Persisted `image_ref_meta` (`role`, `who`, `uid`) and `prompt_raw` end-to-end across drafts, presets, reference sets (`who` now saved), `api/generate`, `.studio-sources`, `image_settings`, and `restoreSettings()`.
- Added Phase 1 & Phase 2 backend and Playwright UI regression tests in `tests/test_studio.py` and `tests/test_studio_ui.py`, plus a new **References and @ mentions** section in `README.md`.

## v0.32.0 (2026-12-15)

**Batch B — Lineage & History**

- **Lineage & source navigation**: `list_gallery` / `list_gallery_page` cache and expose `.studio-sources` lineage (`source`, `source_name`, `source_exists`, `source_is_upload`, `task`, `postprocess`). Grouped **Compare with another…**, **Compare with original**, and **Show source** under a single tidy **Compare ▾** menu in Preview (plus matching buttons in Lightbox and card context menu), disabled with explanatory tooltips when unlinked; deleted sources warn clearly; upload sources open in Preview.
- **Auto-compare & crop lineage**: Native/masked `Outpaint image` now sets `edit_source`, and `Crop & Resize` (`crop_image`) records `.studio-sources` lineage, returns `edit_source`, and auto-compares saved crops against the original when following generation.
- **Postprocess lineage, memory & catalog error surfacing**: `postprocess()` records `process_id`, `label`, `source`, and normalized `parameters` in `.studio-sources`; **Recreate this** on a postprocessed result reopens **Upscale & Post-Process** preselected with that processor and parameters; last-used processor and parameters are remembered per media kind in `localStorage`; `list_postprocesses()` returns an explicit `error` field when catalog loading fails instead of silently returning empty lists.
- **Honest History pagination & server search**: Added `total`, `filtered_total`, `has_more`, server-side `q`/`kind` search, `#gallery-count`, **Load more** (`limit` up to `1000`), and honest scope notices when Favorites (`☆`) filters only the loaded subset.
- **Card context menu & multi-select**: History cards add a `⋮` menu button, right-click menu, and touch long-press menu reusing capability-gated Edit / Tools / Lineage / Recreate / Reuse prompt / Download / Delete actions. Added **Select** mode with Shift-click range selection and bulk **Select all**, **Favorite**, **Edit with refs**, **Download**, and single-**Undo** atomic **Delete** (`POST /api/gallery/delete-batch` + multi-item `restore_trash`).
- **Unified Preview & Lightbox + Tidy Action Bar**: Unified **Download** naming, placed **Reuse prompt & seed** inside Preview `Tools ▾`, added **Prev** (`‹`) / **Next** (`›`) / `ArrowLeft` / `ArrowRight` navigation, **Favorite** (`☆`/`★`), and **Compare** in Lightbox, enriched Lightbox details with cached Task, Source, File size, and Date, and added preview action-bar hygiene rules to `AGENTS.md`.
- Added backend and Playwright UI regression tests in `tests/test_studio.py` and `tests/test_studio_ui.py`.

## v0.31.0 (2026-12-15)

**Batch A — Video parity**

- **Match-source framing & length**: Extended `Match original` / `Original aspect · model budget` / `Custom` framing to `Animate an image`, `First and last frame`, `Edit a video`, `Remake a video`, and `Extend a video`. Defaulted `Edit a video`, `Remake a video`, and `Outpaint a video` duration to `Match source`, and added clear aspect/length mismatch and limit-clamping warnings in the readout.
- **Clean video task handoff**: `sendVideoToTask`, `grabVideoFrame`, and `useLastFrame` now clear stale draft attachments/restored state and reset framing/duration defaults cleanly.
- **Rich video & audio attachment chips**: Video chips show a hover-playable thumbnail, dimensions, duration, click-to-inspect preview modal, and replace button; audio chips include an inline `<audio controls>` audition player and duration.
- **Auto-compare & synced video comparison**: Video Edit/Outpaint/Extend/Remake/postprocess results auto-compare against their source when following generation; two-video comparison in `#compare-banner` keeps both videos tightly synchronized on play/pause, live `seeking`/`seeked` scrubbing, `timeupdate` drift correction, and `ratechange`, with a shared bottom transport bar (`▶`/`❚❚`, scrubber, timecode, speed toggle) across both `Slider` and `Side by side` modes.
- **Menu parity**: Added video `Variations`, `Remake a video` and `Grab current frame → AI Edit` in the video Edit/Tools menus (Preview & Lightbox), and `Use as end frame` / `Reference to video` in the image Edit menu.
- **Custom duration & cached video metadata**: Added a `Custom…` seconds input constrained by per-model `frames_minimum`, `frames_maximum` (`frames_selection_maximum` / `sliding_window`), and `video_length_locked` bounds; probed and cached video `dimensions`, `duration_s`, `fps`, and `frames` in `/api/gallery`, `/api/upload`, and `GET /api/media-meta` for History cards and Lightbox details.
- Added backend and Playwright UI regression tests in `tests/test_studio.py` and `tests/test_studio_ui.py`.

## v0.30.0 (2026-12-15) · `6426a5d`

- Added **Prompt History** (`History ▾` in the composer storing the last 20 submitted prompts in `localStorage`) and a **Copy prompt** button in the Lightbox.
- Added a **?** **Shortcuts & Tips** modal dialog in the top bar (also opened with `?`).
- Surfaced a top **Recommended for this task** group (top 3 compatible installed picks) in the Model Picker.
- Added one-click error recovery actions on failed Queue job cards (`Switch to 720p`, `Enable tiled upscale`, and `Retry`).

## v0.29.0 (2026-12-15) · `4049164`

- Grouped secondary Tier 3 model parameters under a collapsible **Advanced settings** section in the Inspector (automatically expanding when any advanced setting has an active override).
- Added a live override and LoRA count badge on the top-bar **Settings** button.
- Persisted Inspector open/closed state in `localStorage` (defaulting to collapsed on first visit for a cleaner workspace) and updated `test_add_creative_lora_to_grouped_preset` to open Settings.

## v0.28.0 (2026-12-15) · `bc5b30b`

- Added a persistent floating **Compare** banner inside the preview stage showing comparison status, a `Slider` / `Side by side` toggle, and `Exit`.
- Added a **Grid / Strip** toggle in the History header (persisted in `localStorage`) to expand History into a full multi-column gallery grid.
- Added hover quick-action buttons (`☆/★` favorite and `⇔` compare) on History cards.

## v0.27.0 (2026-12-15) · `b18eb46`

- Grouped Video and Image tasks in the task selector under clear categories (`Create`, `AI Edit`, `Canvas & Upscale`, `Edit & Extend`, `Audio`).
- Added section headers (`AI Editors`, `Canvas & Mask`, `3D`) inside the Preview and Lightbox `Edit ▾` popovers for faster scanning.
- Added a visual divider separating `Delete` from view/compare controls on the preview action bar.

## v0.26.0 (2026-12-15) · `be3cdf0`

- Made gallery **Delete** instant (moving media and sidecars to `outputs/.studio-trash`) with a one-click **Undo** toast backed by `POST /api/gallery/restore-trash` (`StudioService.restore_trash`).
- Replaced blocking native browser `confirm()` and `prompt()` popups (download confirmations, reference set naming/removal, personal preset deletion) with a non-blocking in-app Studio modal dialog.
- Added backend unit and API regression tests for `delete_image` → `restore_trash` roundtrip, sidecar/source-link recovery, invalid trash ID rejection, and missing trash handling.

## v0.25.0 (2026-12-15) · `23d13d3`

- Compacted composer spacing and default prompt height so `Aspect`, `Size`, `Length`, `Quality`, `Batch`, and `Seed` stay visible above the fold.
- Added a one-click `🎲` random seed button next to the Seed input.
- Added a dashed upload/drop/paste prompt zone (`#attach-dropzone`) when a task has empty required media slots.

## v0.24.0 (2026-12-15) · `db05d4d`

- Added live progress percentage and progress fill to the top-bar `Queue` pill while jobs are running.
- Added elapsed time on Queue job cards and made completed job cards clickable (`View result →`) to open their generated output directly in the Preview stage.

## v0.23.0 (2026-12-15) · `3b8c946`

- Added drop-anywhere file handling across both the composer and preview stage, with automatic task switching when dropping or pasting media onto a text-only or incompatible task.
- Added interactive toast action buttons (with hover-pause) so auto-switched drops offer one-click shortcuts to alternative tasks (`Edit with refs`, `Inpaint`, `AI Upscale`, `Animate`, `Extend instead`, etc.).

## v0.22.0 (2026-12-15) · `f208dc4`

- Grouped image outpainting by native, masked and experimental AI editor methods. Added support for general reference editors and excluded specialist models.
- Added one-click directional expansion, a larger canvas preview and size warnings. The output-size response includes source size, warnings and experimental placement.
- Added padded reference generation, live preview blending, original image preservation, cancellation cleanup and recreation of editor outpaints.
- Added backend coverage for routing, geometry, blending, cancellation and restoration, plus a Playwright gallery and direction check.

## v0.21.1 (2026-12-15) · `95aed7c`

- Added native WanGP JSON settings for blended PNGs and restored the AI Upscale workflow for both single-pass and tiled results, including source links, user prompt and detail controls.
- Applied declared and verified image counts to model selection, reference input and generation. AI Upscale recommends fast reference editors and respects the remembered model.
- Removed preset media from all tasks. Preserved other custom settings when enabling RGBA for Remove Background.
- Kept small Layer Decomposition and Remove Background inputs at source scale while retaining Character Swap’s intentional 1 MP target.
- Added backend regressions for restore, reference limits, preset isolation, RGBA and sizing. Added Playwright coverage for gallery upscale, remembered model and restore, ordered AI Edit references and Remove Background.

## v0.21.0 (2026-12-15) · `3b4a112`

**Image tool review and improvements**

- Added source-aware framing and model recommendations for reference editing, control images and inpainting. Show adjustable control strength only in supported image modes. Added prompts for animation and 3D, original-image placement in outpainting, and capability checks for both action menus.
- Added mask redo, keyboard shortcuts, adjustable overlay opacity, pixel-size feedback and empty selection validation. Switching pictures clears stale inputs.
- Added actual Lanczos resizing to Crop & Resize, locked and independent pixel dimensions, reset, 4:5 and 3:2 framing, alpha preservation and Crop & AI Edit.
- Added processor search, installed filtering, explicit download actions, 2× image defaults where available, estimated size and automatic comparison. Corrected built-in Lanczos status and unrelated checkpoint matches.
- Report actual image dimensions in the gallery API and lightbox. Disable unavailable history actions, refresh reused prompts and extend comparison to inpainting, references and image control.
- Added regression tests for frame selection, crop resizing, alpha, gallery dimensions and checkpoint indicators.

## v0.20.0 (2026-12-15) · `d2436a1`

**Image editing and Viggle shortcuts**

- Added one-click AI Edit and new preview and lightbox Edit actions for Viggle Character Swap, Quick Edit with Viggle Turbo, Style Transfer, Layer Decomposition and Remove Background.
- Added role-based references, ordered character sheets, layout warnings, reusable sheet sets, an editable swap prompt builder and direct accelerator profile choices. The composer shows installation status, source framing, recommended area and applicable controls.
- Added native per-task input mapping, model filtering and validation, automatic source comparison and task restoration using local source links. Updated catalog, size preview and generation fields.
- Added regression tests for Viggle ordering, defaults and restore, editor routing, reference limits, style prompts, layer decomposition and RGBA cutouts.

## v0.19.1 (2026-12-15) · `c74ecb4`

**Model-specific AI Upscale recommendations**

- Use WanGP model recommendations for the picker and output preview. Respect high pixel budgets and explicit axis bounds without imposing the generic 16 MP, 8192 px or 4× thresholds on single-pass generation. Label fallback budgets and distinguish tile size from canvas RAM warnings.
- Added regression coverage for 4480×4480 at 5×, wide outputs beyond 8192 px, per-axis bounds, catalog consistency and tile checks.

## v0.19.0 (2026-12-15)

**AI Upscale size warnings**

- Keep Generate available above model and Studio recommendations, including custom scales beyond 4×, large canvases and tile counts above 64. Preview responses include warnings. Preserve the requested block-aligned size and report any model resizing on completion.
- Updated regression coverage for advisory limits, custom scale validation and unchanged submitted dimensions.

## v0.18.0 (2026-12-15) · `8679980`

**Live AI Upscale tile previews**

- Show the source while waiting, outline the active region, and place model previews and completed pieces in the full image. Report tile number and overall progress through existing job and preview events.
- Extended the tile regression test to check live frames, completed regions, progress and cancellation.

## v0.17.0 (2026-12-15) · `5c78a7a`

**Dedicated AI Upscale task**

- Replaced the fixed-size shortcut with a combined model picker, installed and download indicators, editing methods, single-pass fit badges, custom scaling and a persistent size preview. Excluded mask-only, layer decomposition and matting workflows.
- Added Faithful, Balanced and Creative detail instructions, optional framing, style and facial identity guidance, and a strength slider for denoising modes. Studio sends the selected-size reference flag for reference editors.
- Added model-aware size validation, generated dimension checks and optional cancellable native tile generation with overlap blending. Completed upscales open in slider comparison when following generation.
- Extended catalog, output-size and generation payloads. Added tests for routing, unsupported modes, dimensions, API preview, blending, cleanup and cancellation. Verified Fibo 2.0 Edit Turbo at 2× single pass and 4× tiled on a synthetic illustration.

## v0.16.0 (2026-12-15) · `37af2fa`

**AI Upscale (re-render), and reference editors are no longer offered as img2img**

- New image Tools action **AI Upscale (re-render)**: sets the picture up in the composer (like the outpaint flow) with a "recreate this exact image at higher resolution" prompt and an exact target size in the source's own aspect at a 1080p-class short side, never smaller than the source. The model repaints, so detail can improve beyond a true upscaler, but small details may drift.
- Fix: models whose Control Image selector is hidden and defaults to off (Fibo 2.0 Edit Turbo, Krea 2 Edit) were classified as image-to-image models, but they reject a plain control image ("requires Reference Images or a Control Image with a mask"). They no longer appear under Image to image; a hidden selector that forces the guide on (Qwen Image Layered) still counts.
- AI Upscale therefore routes by the current model: control image at 0.65 strength on img2img models, or the picture as a reference edited at the selected size (`I` mode) on reference editors like Fibo Edit/Ming. Stale draft inputs are cleared so an old mask/guide cannot hijack the setup.

---

## v0.15.0 (2026-12-15)

**Upscaler picker: grouped cards with output quality and download badges**

- The upscale/post-process dialog replaces the plain dropdown with grouped cards: Recommended, Fast & light, Maximum quality (slow), Face refinement, Frame interpolation, Classic/older, Other.
- Every card shows output-quality stars with plain wording (Best/High/Good/Basic output quality, or No detail recovery), speed/age tags, a "best for" line, and a BEST QUALITY badge on the 5-star options (SeedVR2 7B, PiD, FlashVSR Two Pass). Recommended cards (SeedVR2 3B, FlashVSR, LTX) show their ★★★★☆ High output quality too.
- Cards show Installed vs ⬇ Download needed, checked against each processor's own checkpoint list on disk.
- Unknown/future WanGP processors still appear under Other with their catalog description.

---

## v0.14.2 (2026-12-15)

**"Restore settings" is now "Recreate this"**

- The action that loads the prompt, model and settings that made a result is renamed to friendlier words, with an explanatory tooltip.

---

## v0.14.1 (2026-12-15)

**Outpaint framing preview tells the truth**

- The framing diagram labels the source Image or Video correctly, and the inner box uses the source file's real aspect ratio (read from the attached image/video) in both Custom margins and Target aspect modes.

---

## v0.14.0 (2026-12-15)

**Publish blockers + CSRF + first-run (review batch 1)**

- Plugin metadata completed in the dev tree (date, WanGP version, catalog screenshot), overclaim softened, plugin is uninstallable; README install section and LICENSE.txt synced in.
- CSRF guard: mutating routes and the events WebSocket refuse cross-origin browser requests; FastAPI docs/openapi endpoints disabled.
- First-run: text tasks require a prompt before Generate enables; model picker empty states explain whether no model exists, none is installed, or filters hide them; load failures show a persistent error with Retry instead of a dead UI.

---

## v0.13.1 (2026-12-15)

**Outpaint parity with Media Flow (`GV` on MiniMax H3, denoising strength, source FPS/length/audio, neutral prompt)**

- **MiniMax H3 video outpaint mode** (`plugins/studio/service.py`): `_default_outpaint_video_prompt_type()` now prioritizes `("VG", "GV", "V", "VU")`, selecting `GV` (*Denoise Control Video*) on MiniMax H3 FL2VA instead of `VU` (*In-Context Guide*).
- **Full denoising, source FPS, frame count & audio preservation** (`plugins/studio/service.py`):
  - Outpainting now sets `denoising_strength = 1.0` (video & native image outpaint) and `force_fps = "control"` (video outpaint) when supported by the model.
  - Added `_probe_video_guide()` and `_snap_video_length()` so video outpaint automatically matches the source `video_guide`'s frame count (snapped to the model's `frames_minimum`/`frames_steps`) in both `/api/output-size` and job submission, and sets `audio_prompt_type = "K"` when the source clip has an audio track and the model supports control-video audio preservation.
  - Empty prompts during outpainting now fall back to `"generate a video"` / `"generate an image"` instead of an empty string.
- **Tests**: 38 total (updated `test_video_outpaint_ltx_minimax_and_fasth3_rejection` and added `test_video_and_image_outpaint_mediaflow_parity`).

---

## v0.13.0 (2026-12-15)

**One LoRA section, preset overrides**

- Preset LoRAs and added LoRAs now live in one section, each LoRA its own row, labelled `Preset` or `Custom` so the origin is always clear.
- The add dropdown no longer hides preset LoRAs (they are marked `(preset)`); adding one overrides the preset entry in place, keeping its strength, instead of creating a duplicate. Removed preset LoRAs come back as overrides the same way, and Reset returns the preset value.

---

## v0.12.0 (2026-12-15)

- Added separate editable preset prompts and negative prompts, removable preset LoRAs, numeric and slider controls, schedule scaling and missing-file recovery.
- Added override indicators, individual resets, change summaries, Reset all, Update preset and Create new version. Preserved unsaved work locally and extended personal preset import and export.
- Added preset prompts to model responses and validated LoRA edits to generation and enhancement requests.
- Added backend tests for grouped removals, schedule scaling and mismatched files. Extended Chrome coverage for prompt composition, versioning, reload, queue submission, reset and updates.

---

## v0.11.1 (2026-12-15)

- Fixed generation with extra Creative LoRAs on presets that use grouped weights. Studio preserves the accelerator and creative groups, existing schedules and default strengths.
- Added a queue regression test that checks the submitted weights with WanGP's parser, including two-phase schedules, missing weights, duplicate files and empty groups.
- Added a browser test that applies a grouped preset, adds a LoRA, changes its strength and checks the generation request.

---

## v0.11.0 (2026-12-15)

**Generation settings, video masks and live queue reliability**

- Added `POST /api/output-size`. The readout and submission now share the same resolution and frame calculation for standard sizes, exact restores, target ratios and custom margins. Native and padded outpainting both apply model limits and block alignment.
- Preserved fractional H3 thresholds using model metadata. Made the edit slider authoritative for image and video edits, including personal presets and restored settings.
- Added the **+ Video mask** input for supported tasks, including image and clip uploads, restoration and missing-mask recovery.
- Fixed MP4 history browsing, comparison, zoom, posterless previews and playback cleanup. Suppressed identical previews, combined pending clips per job and removed the duplicate initial jobs fetch.
- Show all active jobs. Reconcile snapshots with live events, remove stale jobs after a restart and preserve cancellation text. Progress stays monotonic within each phase and video window.
- Refresh cached gallery settings when media or JSON sidecars change. Debounce searches, clear deleted attachments and take the enhancer lock before preparing inputs.
- Expanded backend and API coverage to 35 tests, including threshold precision, strength conflicts, masks, size limits, progress, slow preview clients, metadata changes, deletion rollback, enhancer concurrency and file routes. Added two optional Chrome tests covering presets, masks, sizing, real MP4 playback, queue visibility and reconnects.

---

## v0.10.1 (2026-12-15)

**Empty prompt no longer falls back to model factory/preset defaults**

- **Prompt & negative prompt override** (`plugins/studio/service.py`): `_prepare_settings()` now always sets `settings["prompt"]` (and `settings["negative_prompt"]` when negative prompts are supported) even when empty, so submitting with an empty Studio prompt box overwrites the model's factory demo prompt and any preset prompt instead of silently inheriting them (e.g. when outpainting or animating with no prompt).
- **Tests**: 34 total (added `test_empty_prompt_clears_factory_and_preset_defaults`).

---

## v0.10.0 (2026-12-15)

**History type icons**

- Each history card now shows a small type icon in the top-right corner of its thumbnail: play triangle for video, picture for image, waveform for audio, cube for 3D, with a tooltip naming the type. The badge is click-through, so card selection and hover-to-play are unaffected.

---

## v0.9.0 (2026-12-14)

**Live preview for video and everything else**

- Studio previously discarded preview frames for non-image jobs. It now shows whatever WanGP provides for any media type: the frame-strip image for video models, a looping muted MP4 clip when TinyVAE sends a video preview (with the poster frame in the mini preview), and SVG markup previews from post-processors.
- Preview payloads are now `{image, video}` over the WebSocket and in `GET /api/jobs`; video clips are capped at 16 MB.
- Note: whether a preview appears still depends on the model — WanGP only sends frames for models with latent-preview support, so some audio/3D models may show progress only.
- Tests: 24 total (new video/SVG live-preview regression test).

---

## v0.8.1 (2026-12-14)

**Review fixes: queue races, input bounds, and safety hardening** (see `REVIEW-2026-12-14.md`)

- **Cancel/progress races fixed** (`plugins/studio/service.py`): cancelling before the queue handle exists is now honoured when the handle arrives; progress callbacks can no longer overwrite `cancelling`/terminal states; cancelling a finished job no longer pokes its handle. Job IDs are full UUIDs and the registry prunes terminal jobs beyond the newest 100.
- **Partial batches report honestly**: if a later batch item fails to queue, `POST /api/generate` returns the jobs that did queue with `partial: true` and an `error` message (shown as a toast) instead of an error that hid running jobs and invited duplicate retries.
- **Input bounds**: uploads stream with a 512 MB cap and images are decode-checked with a pixel ceiling; prompt/duration/frame/resolution/LoRA/override values are validated against field specs and hard limits; malformed payloads return 400 instead of 500.
- **Safety**: ffmpeg frame extraction has hard timeouts; deleted media in `.studio-trash` (and other hidden Studio folders) is no longer downloadable by path; image loading applies EXIF orientation for crop/outpaint/mask/enhance.
- **Integration hygiene**: `plugin.py` reads its version from `plugin_info.json` (no more 0.1.0 vs 0.8.x drift) and requests only the globals the service uses.
- **Tests**: 4 new regression tests (cancel-before-handle + monotonic progress + partial batch, upload/override bounds + trash exclusion, version consistency, (label, value) choice validation) — 23 total.

---

## v0.8.0 (2026-12-14)

**Categorized Model Selection Panel**

- **Collapsible Model Family Groups** (`plugins/studio/web/js/app.js`, `plugins/studio/web/css/studio.css`):
  - Grouped models in the **Select Model** dialog by family (`LTX-2`, `MiniMax H3`, `Wan2.2`, `Qwen Image`, `Fibo 2.0`, `Flux 2`, etc.) under collapsible `<details>` headers with installed/total count badges (`e.g. 2 installed / 28`).
  - Ordered groups by installed models → active model → favorites → alphabetical, and auto-expanded installed/active/searched families while keeping download-only families collapsed by default.
  - Kept models inside each group ordered by **Compatible → Installed → Fast → Name** and removed duplicate per-card family labels.

---

## v0.7.0 — `10bdccd` (2026-12-14)

**Outpaint Resolution Control, Budget Capping & Fast-Model Priority**

- **Outpaint Size Control & Auto-Downscaling** (`plugins/studio/service.py`):
  - `_build_padded_outpaint_inputs` now respects the user's selected **Size** tier (`480p` / `720p` / `1080p`) for both Target Aspect and Custom Margins outpainting, proportionally scaling down large source images (`LANCZOS`) to fit clean outputs (e.g. creating a small `720×720` square from a tall portrait).
  - Added `_model_max_pixels()` and `_fit_dimensions_to_budget()` using each model's `resolution_budget`, `max_width`/`max_height`, and `vae_block_size` so outpaint never triggers `"Resolution ... is outside the accepted range"` errors (e.g. automatically capping `1080p` square on Fibo 2.0's `1.18 MP` budget to `1072×1072`).
- **Cleaner Outpaint UI & Readout** (`plugins/studio/web/js/app.js`, `plugins/studio/service.py`):
  - Exposed `max_pixels` and `vae_block_size` in `/api/catalog`.
  - Hid the redundant top `Aspect` dropdown when `Outpaint image` or `Outpaint a video` is active so **Outpaint framing** is the single place controlling shape.
  - Updated `renderReadout()` (`fitResToBudget`) to reflect outpaint ratio and model pixel budget accurately before generation.
- **Prefer Fast Models by Default** (`plugins/studio/web/js/app.js`):
  - Added `isFastModel()` detection (`accelerated !== 'none'` or turbo/distilled/fast/lightning/flash/schnell variants) and prioritized fast compatible installed models in both `pickDefaultModel()` and `renderModelPickerList()`.
- **Documentation & Version Notes** (`plugins/studio/README.md`, `plugins/studio/CHANGELOG.md`, `plugins/studio/plugin_info.json`):
  - Added full Studio documentation, updated plugin version to `0.7.0`, and recorded commit-by-commit release notes.
- **Tests** (`plugins/studio/tests/test_studio.py`):
  - Added `test_image_outpaint_resolution_tier_and_budget_cap` (19 tests total passing).

---

## v0.6.0 — `fe330ad` (2026-12-14)

**Video & Image Editing Suite + Unified Action Bars + Mask Normalization** (`fe330ad`: *image settings toolbar*)

- **Video Editing Suite** (`plugins/studio/`):
  - Added **Extend a video** quick action and contextual **Overlap frames** (`keep_frames_video_source`) control.
  - Added **Outpaint a video** (`video_guide_outpainting` / `video_guide_outpainting_ratio` with Target Aspect + Anchor placement and Custom Margins + live framing preview) supporting `LTX-2.3/2.5`, `MiniMax H3` (forcing `h3_mask_mode="grouped_rows"`), and `Wan VACE`, while excluding `FastH3`.
  - Added **Edit a video** (`video_edit` capability + model-aware `video_edit_modes` selector + `denoising_strength` slider), lifting the Viggle-only restriction on `video_guide` without breaking `Remake a video`.
  - Added **Grab current frame** (`POST /api/gallery/frame`) to extract the video frame at `<video>.currentTime` directly into `Start Frame`.
- **Image Editing Suite** (`plugins/studio/`):
  - Added **Outpaint image** (native `video_guide_outpainting` support + blurred-border padded inpaint fallback for inpaint-capable models like Fibo 2.0, with `.studio-sources` restore parity).
  - Added **Image to image / Control** (`image_edit` + `image_edit_modes` + `denoising_strength`).
  - Added interactive **Crop & Resize** modal (`POST /api/gallery/crop`) with `Free`, `16:9`, `9:16`, `1:1`, `4:3`, and `2.39:1` aspect presets, **Save copy**, and **Crop & Animate**.
  - Added **Turn into 3D** 1-click shortcut to `3D → Image to 3D`.
- **Organized Action Bars**:
  - Grouped preview and lightbox actions into `[ Extend ] [ Edit ▾ ] [ Tools ▾ ]` (videos) and `[ Animate ] [ Edit ▾ ] [ Tools ▾ ]` (images).
- **RGBA Inpaint Mask Fix**:
  - Added `_normalize_mask_image()` in `plugins/studio/service.py` to convert 4-channel RGBA masks exported by browser `<canvas>` into single-channel grayscale (`"L"`) PNGs, fixing `(H, W, 4, 1)` vs `(H, W, 3)` numpy broadcast errors in Wan2GP.
- **Tests**:
  - Added regression coverage for Extend, Video Outpaint, Video Edit, timestamped frame extraction, Image Outpaint (native + padded), Image-to-Image, Crop endpoint, and RGBA mask normalization (expanded suite from 10 to 18 tests).

---

## v0.5.0 — `1a3cddd` (2026-12-14)

**Inpaint Mask Painter, Media Parity, Post-Processing & Preset Directive Filtering** (`1a3cddd`: *Add Studio mask painter, media parity, postprocess, and preset directive filtering*)

- **Inpaint Mask Painter**: Added built-in canvas mask painter dialog with brush/eraser tools, single-click dab painting, bounded memory/undo history, invert, clear, mask re-edit persistence, and PNG export (`plugins/studio/web/`).
- **Video / Audio / 3D Parity**: Generalized `media_settings()`, `delete_media()`, and `.studio-sources` reference linking across video, audio, and 3D outputs, preserving exact video dimensions and exact integer `video_length` frame counts on restore.
- **Use Last Frame**: Added `POST /api/gallery/last-frame` using FFmpeg EOF decoding (`-update 1`) so variable-framerate clips extract the true terminal frame.
- **1-Click Upscale & Post-Process**: Added `GET /api/postprocess/catalog` and `POST /api/postprocess` backed by `postprocessing.catalog`, including reference-image parameter uploads (`h3facerefine`, `taomatefvsr`).
- **Preset Directive Filtering**: Used `split_settings()` when applying presets in `_prepare_settings` to strip non-setting preset directives such as `merge_loras`.
- **Tests**: Added tests for terminal frame extraction, exact video restore, multi-media reference relinking, postprocess reference parameters, and `merge_loras` filtering (10 tests passing).

---

## v0.4.0 — `4c46747` (2026-12-14)

**Studio Preset Browser, Linked Personal Presets & Accelerator-Safe LoRA Merging** (`4c46747`: *Add Studio preset browser, linked personal presets and accelerator-safe LoRA merging*)

- Added full **Generation Presets** browser (`Accelerators`, `Built-in presets`, `WanGP user settings`, `My presets`, `Favorites`, `Recent`, `Changed`), search, and side-by-side comparison diff view.
- Added browser-saved **Personal presets** with import/export JSON support and selective section saving (`fields`, `loras`, `size`, `duration`, `prompt`, `seed`, `refs`).
- Implemented accelerator-safe LoRA merging in `service.py` preventing duplicate/conflicting LoRAs when layering Creative LoRAs on top of preset/accelerator LoRAs (1637-line diff across 6 Studio files; added LoRA & profile refresh unit tests).

---

## v0.3.0 — `586ea22` (2026-12-14)

**Expanded Preview Stage, Creative Actions & Reference Sets** (`586ea22`: *Expand Studio preview, add creative actions and organize reference sets*)

- Added **Focus mode** (`Space` / `Esc`), interactive image **zoom / pan**, `100%` / `Fit`, **Compare** mode with draggable comparison **Slider**, and output **lightbox**.
- Added one-click creative action buttons (**Variations**, **Edit**, **Animate**, **Inpaint**) and prompt enhancement (`POST /api/enhance`) with **Undo**.
- Added gallery **favorites** (`☆`/`★`), search/media-type filters, saved browser **Reference sets**, **Previous uploads** browser, and missing-reference recovery/relinking (`POST /api/gallery/link`).

---

## v0.2.0 — `bf78b51` (2026-12-14)

**Initial Standalone Task-First Studio Workspace** (`bf78b51`: *Add standalone task-first Studio workspace, generation previews and image restore*)

- Introduced [`plugins/studio/`](.) mounted at `/studio` and added as the **Studio** tab in Wan2GP.
- Implemented task-first UI across **Video**, **Image**, **Audio**, **Speech**, and **3D** modes with Smart Model Picker compatibility filtering.
- Built the **3-tier settings engine** (Universal → Presets/LoRAs → Model-specific overrides), universal resolution/duration adaptation, live JPEG generation previews, WebSocket queue events (`/api/events`), and gallery restore / `.studio-trash` deletion.

---

## v0.1.0 — `f3ae81f` (2026-12-14)

**Showrunner MCP Support & Cross-Process UI Sync** (`f3ae81f`: *Add full Showrunner MCP support and cross-process UI sync*)

- Added MCP toolbox support for **Showrunner** (`plugins/showrunner/toolbox.py`) and cross-process store/API synchronization (`plugins/showrunner/store.py`, `plugins/showrunner/api.py`, `shared/mcp/`) so edits pushed via MCP stay synced with the Web UI without stale cached views.
