# Studio Pipelines — active Phase 1 plan

**Published · v0.68.0 · 19 December 2026 · Studio Dev** · [Design and walkthrough](PIPELINES-DESIGN.md) · [Main tracker](ROADMAP.md#development-tracker)

Build a custom task by linking normal Studio operations. Let the creator choose what appears in Studio. A runner can supply a portrait and motion prompt, then watch the finished video take shape without opening the editor.

## First release

- **Six processing operations** — Text to Image, Image to Image, AI Edit, Text to Video, Image to Video (Animate an image) and Standard Upscale for stills and video. Use the existing spatial enlargement choices. Exclude AI Upscale, Enhance Quality, interpolation, audio and other tasks.
- **Four exposed types** — image, text, size and seed. The Inspector retains the other ordinary settings, including duration, model, presets, LoRAs and advanced controls. Use fixed values for shared constants and Combine Text for explicit prompt templates.
- **One result** — connect Image Output or Video Output to determine task placement. Execute required steps sequentially. Reuse each node's last successful result when its resolved inputs and settings still match. Retry a failed step without repeating completed work.
- **Simple publishing** — keep one editable draft, one published copy and an enabled flag. Freeze each run and save its configuration with the result for Load settings.

## Development tracker

| Milestone | Status | Exit check |
|---|---|---|
| 1A · Foundation | Published | Ordinary composer checks passed. Native Lanczos files confirmed the source-derived naming convention. [File handoff](PIPELINES-DESIGN.md#intermediate-files) now tested with those names in isolated image and video sessions. |
| 1B · Editor | Published | Browser checks covered editing, connections, drafts, exposing fields, Combine Text, undo and form preview. Check model-specific settings against additional installed models. |
| 1C · Execution | Published | Simulated all six operations, last-result reuse, failed-step retry and cancellation. GPU smoke 19 Dec 2026 (Generate a larger image starter, fixed seed): run 1 completed in 86.6s, unchanged run 2 all steps Reused in 6.8s with the same output file, changed-prompt run 3 reran both steps. Omar also tested himself. |
| 1D · Studio integration | Published | Studio publication, disable, History restore, repeated Generate and narrow layouts exercised. Native round trip verified after restart; published as Studio v0.68.0 (public 6b3fcff) including AI Edit node and UI/UX polish v0.66-v0.68. |

### 1A — Foundation

1. Capture the ordinary composer before changing it. Use the isolated session and real controls for all four generation tasks and both upscale media types. Cover sizing, presets with stale media, ordered references, seed, LoRAs, payload and queued settings. Establish a passing baseline.
2. Extract explicit per-task configuration while keeping the ordinary composer as a caller. Follow the [existing implementation map](PIPELINES-DESIGN.md#8-implementation-map-for-the-next-developer). Alternate configurations A → B → A using the same model. Neither may change the open Studio draft.
3. Rerun the original characterization tests unchanged. **Stop and report any composer regression** with the failing case and before/after evidence. Do not weaken the tests or proceed to editor development.
4. Prove the [intermediate file handoff](PIPELINES-DESIGN.md#intermediate-files) before 1B. Record the working mechanism, ownership, retention and cleanup there. Check concurrent History refresh, failure and replacement of a previous result. No general cache service is needed.

### 1B — Editor

Build the library, canvas, Inspector and local draft persistence. Support pan, zoom, selection, connect, disconnect, move, duplicate, delete and undo/redo. Validate types and cycles. Preview the generated form using the same controls that Studio will show.

**Check** — Connect one named Text Input to two steps. Combine it with a fixed instruction on one step. Rename and reorder inputs, disconnect a field, change models and reopen the draft. Verify stable links, fallback values, reference identities and the exact combined prompt. Confirm that no unexposed settings appear.

### 1C — Execution

Use the existing Studio service and job callbacks. Resolve required steps from the output, run one at a time and [reuse the last result](PIPELINES-DESIGN.md#last-successful-result). Attach the editor to the same backend run after a browser refresh. Show each step's status and available previews.

**Check** — Test Text to Image → Image to Image → Standard Upscale, Text to Video → Standard Upscale and Image to Video from a generated still. Count actual native submissions. Repeat unchanged with fixed seeds, then change motion alone, replace source bytes, remove a result and roll a seed. Fail enlargement and retry only that step. Cancel between steps and verify no downstream job starts.

### 1D — Studio integration

Provide the [three starter drafts](PIPELINES-DESIGN.md#2-starting-a-pipeline) and a blank canvas. Add publish, enable and disable, My Pipelines in both media pickers, gallery attachments, Queue, Follow generation, History and Load settings.

**Check** — Open each starter twice. Confirm independent unpublished drafts. Run a zero-input task and a portrait task. Publish changed settings during a run, then restore the earlier result and compare the next payload. Verify image dimensions, starting frame, video timing and existing audio where applicable. Check standalone and embedded Studio Dev, narrow and desktop layouts, both themes, keyboard access and browser errors.

## Tracking and verification

**v0.64.1** · The recorded Lanczos 2× run produced 3072×5440 files but failed Studio's filename check. Regression tests reproduce native suffixes, validate ownership and check stale editor state. Confirm the patched handoff on a fresh native run after restarting Studio Dev.

Follow [AGENTS.md](AGENTS.md#5-verification-before-finishing-or-committing). For each milestone update both trackers with status, version or commit, tests, remaining issues and next action. A skipped test is not a pass.

**v0.64.0** · [Backend tests](tests/test_studio.py) exercise simulated handoffs, reference changes, job counts, retry, cancellation and restore data. [Playwright checks](tests/test_studio_ui.py) exercise the ordinary composer and pipeline controls. A separate isolated browser check at `/studio-dev/?embedded=1` wired Text Input → Combine Text → Text to Video → Video Output, published and disabled it. The live catalog reported available text and animation models but no installed ordinary Image to Image model at inspection time. CPU Lanczos doubled a one-frame and a three-frame 96×64 tensor to 192×128. No GPU generation or native video quality claim. Next check after a server restart is the generated-still animation starter using installed models and fixed seeds.

## Phase 2 plan

**Planned · 19 December 2026 · Studio Dev**

Expand Studio Pipelines with the remaining native Studio media/edit/audio/text operations, richer exposed inputs with node bypass, portable JSON import/export, and nested sub-pipeline nodes.

| Milestone | Status | Scope |
|---|---|---|
| 2A · Media & Edit nodes | Done (v0.69.0) | `Remove Background`, `Character Swap`, `Style Transfer`, `AI Upscale`, `Frame Interpolation`, `Grab Frame` |
| 2B · Audio, Outpaint & Text nodes | Done (v0.70.0) | `Add Soundtrack`, `Outpaint`, `Prompt Enhancer` (with text-step caching) |
| 2C · Rich inputs & sharing | Done (v0.71.0) | `Choice`, `Number / Slider`, `Toggle` (with optional node bypass), and `Import / Export JSON` (path stripping & model fallback) |
| 2D · Nested pipelines | Done (v0.72.0) | `"My Pipelines"` library group, dynamic sub-pipeline ports, cycle/depth validation, runtime graph flattening, and bundled export |

### Later candidates

Revisit multi-result caching, version browsing, minimap, auto-layout enhancements and runner batch variations in a future release.

## Phase 2E

**v0.73.0 · In review** — Soundtrack uses Studio’s processor registry and source checks. Outpaint uses real mask preparation on submission and reference editor compositing. Additional fixes cover dynamic Combine Text, local bypass, imported drafts, nested path stripping and child revision updates. Earlier suite results apply only to the original versions. Manual verification pending.

## Phase 3

**v0.73.0 · In review** — Implemented [preview controls and editor improvements](README.md#editing-and-previewing-steps). Manual verification pending. Suggested checks follow.

1. Run Prompt Enhancer → Combine Text → Text to Image → AI Edit with fixed seeds. Preview through generation before connecting an output. Check that no History item appears. Run fully, repeat, then force only AI Edit.
2. Bypass an image operation with a local source. Try masked and reference-editor outpaint separately. Check soundtrack Auto on silent and voiced clips.
3. Export a parent with a local child image, import it and check that all copies are drafts. Republish a child and confirm its parent asks for review.
4. Drag a named group, Shift-drag one member, expand child timing details, choose a thumbnail and toggle a conditional section. Check standalone and embedded layouts.

## Phase 4

**v0.74.0 · In review** — Implemented Studio Pipelines Phase 4A–G UI/UX redesign:

| Milestone | Status | Scope |
|---|---|---|
| 4A · Shell & header | In review | Clean header, `Graph`/`Studio Form`/`Run` view switcher, overflow menu, floating zoom/fit/tidy/snap/minimap bar, resizable/collapsible sidebars, fullscreen, persistent prefs separate from graph JSON (`pipelines-prefs.js`) |
| 4B · Cards & wires | In review | Redesigned cards with SVG icons (`pipelines-icons.js`), model/effective summaries, status/timing pills, inline previews, density modes, geometry-aligned cubic bezier wires with wide hit targets |
| 4C · Inspector | In review | Sticky actions, `Settings`/`Preview`/`Info` tabs, collapsible preserved sections & scroll, searchable compatible model cards, compact linked chips, override indicators |
| 4D · Wiring & layout | In review | Drag/click wiring, drag-to-blank compatible next-node menu, insert-on-wire, path highlight, double-click quick-add, context menus, marquee/multi-select, copy/paste/group/align/distribute, collapsible colored group frames, tidy, optional minimap |
| 4E · Execution drawer & viewer | In review | Expandable/resizable drawer, follow step, actual rerun/reuse explanations (`sig_parts` / `explain_step_rerun`), large viewer with zoom/video/before-after compare, `Use as fixed input`, server-verified **Save to History** (`POST /api/pipelines/save-intermediate`) |
| 4F · Library & Form Builder | In review | Visual thumbnails, search, favorites, filters, sort, grid/list, recents, 9 starters with chain diagrams, drag-reorder Studio Form builder with live preview |
| 4G · Autosave & publish diff | In review | Debounced draft autosave with `draft_rev` conflict recovery (HTTP `409` banner), publish change/dependency summary modal, actionable inline validation |

Targeted checks completed: `py_compile`, `node --check` on all 6 JS modules, and `test_pipeline_phase4_rerun_reason_save_intermediate_and_draft_conflict`. Full Playwright UI, theme, responsive, embedded, and manual verification pending.

## Draft Management (v0.75.0)

**v0.75.0 · In review** — Separated **Templates & Drafts** (**All**, **Studio Templates**, **My Drafts** filters with counts and persisted selection) from **Published pipelines**. Added **Studio Template** badges with **Use Template** independent copying, trash deletion with confirmation modal on user drafts (grid & list views, recents cleanup, active-run & autosave guards), `action: "discard_draft"` published revision recovery, and `dependents_of()` delete warnings (`confirm_dependents`).

The [earlier roadmap](PIPELINES-ROADMAP-REFERENCE.md) and [extended design](PIPELINES-DESIGN-REFERENCE.md) preserve the previous proposal for future discussion. They do not add requirements to Phase 1 or Phase 2.
