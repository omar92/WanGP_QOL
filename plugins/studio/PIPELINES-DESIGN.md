# Studio Pipelines — product design and implementation guide

**Design only · 19 December 2026 · Studio Dev**
Read this before implementing a milestone. The [roadmap](PIPELINES-ROADMAP.md#development-tracker) owns status and verification. [AGENTS.md](AGENTS.md) owns repository rules. This guide explains what the creator and runner should experience, how to preserve Studio behavior, and which decisions remain open.

## 1. What we are building

A creator can spend an hour configuring several models and publish a task that takes a photo and one sentence. Someone else can run it without knowing how it was built. The same person can use both experiences. These are activities, not account roles or permissions.

**One task node represents one operation already understood by a Studio user.** A Text to Image node contains the model, preset, prompt, sampling options and LoRAs. WanGP handles loading and inference. Do not ask the creator to wire encoders, samplers, latents or model loaders. The graph answers “what happens next?” and the Inspector answers “how should this step work?”

The creator chooses how much control to pass along. A fixed prompt might protect identity, a reusable image might provide a style reference, and a single exposed slider might change strength in two steps. A graph with no exposed controls is a legitimate one-click tool.

### Phase 1 boundary

| Included | Outside the first release |
|---|---|
| Text to Image, Image to Image, Text to Video, Image to Video | Other generation tasks, specialized editors, first/last-frame task, inpaint, outpaint, audio and 3D tasks |
| Standard spatial enlargement for images and videos | AI Upscale, generative tiling, Enhance Quality, same-size face refinement, interpolation and combined processors |
| Named inputs, fixed values, shared connections, per-task Inspector, one image or video result | Collections of generated results, automatic batch expansion, conditional execution, loops, multiple final outputs |
| Local saved drafts, published revisions, enabled state, testing the whole graph, progress and History | Reusable sub-pipelines, import/export, per-node execution, persistent result caching and automatic retries |

The five processing operations are the agreed scope. Supporting controls and example layouts below are design guidance. The JSON example is illustrative. No graph library, file format, API endpoint or storage location has been committed to yet.

## 2. Walkthrough from a blank canvas

Build **Animate a portrait** as the reference experience. This exercises both media modes, a fixed prompt, two user inputs and an intermediate result that changes type.

1. Open **Pipelines → New**. Name it *Animate a portrait*. Start with an empty canvas and a hint to add a task. A draft may be incomplete.
2. Add **Image to Image**. Select a compatible model. Configure a supported edit mode and strength. Enter “Preserve the face, pose, clothing and colors. Restore fine detail.” in the Inspector. Keep it local because only this step uses it.
3. At **Source image**, choose **Expose to Studio**. Rename the generated Image Input to *Portrait*, mark it required and add a short description. Use a sample image for testing. Publishing must never turn that sample into a default by accident.
4. Drag from the image result into empty space. Offer compatible destinations. Choose **Image to Video → Starting image**. Select that step's own model, preset, timing, size and LoRAs. Expose its prompt as *Motion description*. A good hint is “Describe movement and camera motion.”
5. Add **Standard Upscale** to the video result. Pick a supported enlargement method. Verify the predicted size or show why it is unknown. Connect **Video Output**. Only the three processing nodes count as steps.
6. Select the canvas. Put *Portrait* first and *Motion description* second. **Preview Studio Interface** shows exactly those controls. Test the draft without changing any published revision.
7. **Publish to Studio** and enable the task. Open **Video → My Pipelines → Animate a portrait**. Drop a gallery image, type “She turns slightly toward the window” and press **Generate**.
8. Follow the restored image, then the video preview, then enlargement. Open the editor during step two and inspect the same run. Return to Studio and browse History while it completes.
9. Open the final clip and choose **Load settings**. Recover the input photo, motion text and revision that produced the clip. Changing the motion text and generating again leaves the original intact.

```text
[Portrait] ──────────► [Image to Image] ──────────► [Image to Video]
                              fixed instructions          ▲     │
[Motion description] ─────────────────────────────────────┘     │
                                                                ▼
[Video Output] ◄────────────────────────────────── [Standard Upscale]
```

## 3. Editor and navigation

Keep the current media tabs and ordinary composer intact. Provide an entry to **Pipelines** and **Create pipeline** / **Manage pipelines** in the task picker. Return to the previous Studio mode, draft, selection and preview when leaving the editor. Keep URLs relative so standalone and embedded Studio Dev both work. Avoid adding another flat gallery action.

```text
┌─────────────────────────────────────────────────────────────────────────┐
│ ← Studio   Pipelines / Animate a portrait   Saved   Run draft   Publish │
├──────────────┬───────────────────────────────────────┬──────────────────┤
│ Search nodes │                                       │ Inspector        │
│              │ [Portrait] ───► [Restore details]     │ Restore details  │
│ Inputs       │                       │               │ Model            │
│ Values       │                       ▼               │ Preset           │
│ Image        │ [Motion] ─────► [Animate portrait]    │ Linked source    │
│ Video        │                       │               │ Prompt           │
│ Upscale      │                       ▼               │ Strength         │
│ Outputs      │                 [Upscale video]       │ Size and seed    │
│              │                       │               │ LoRAs            │
│              │                 [Video Output]        │ Advanced         │
├──────────────┴───────────────────────────────────────┴──────────────────┤
│ 3 steps    Check pipeline    Fit    100%     Preview / Run details  ↑   │
└─────────────────────────────────────────────────────────────────────────┘
```

### Library and canvas

- Search by task label and familiar aliases such as T2I and Animate an image. Add by click, drag or canvas context menu. Dropping a wire on empty space filters choices by type and shows which destination field will be connected.
- Show a card title, task type, model or processor, a short settings summary, essential ports, status and optional thumbnail. Keep detailed controls in the Inspector. A compact card hides the thumbnail. A custom title never hides the actual task type.
- Support selection, moving, multi-select, duplicate, delete, undo/redo, wheel zoom, pan and fit. Duplicate with new identities. Preserve edges internal to the copied selection. Do not silently reroute an existing consumer. Deleting an attached node identifies affected fields and can be undone.
- Give ports text labels and distinguish types by more than color. Highlight valid targets during a drag. Explain rejected links at the target. A keyboard user can choose a source from the field menu, disconnect and navigate to the linked node. Keep shortcuts out of focused inputs.
- On narrow screens let the library and Inspector open as drawers. Keep the selected node visible on return. Give the preview its own expandable area. Test long names, large LoRA lists, both themes, focus restoration and scrolling inside the embedded tab.
- Empty selection opens pipeline settings. Clicking a node opens its Inspector. Clicking a run result opens its preview without replacing a draft field. Keep unsaved, saving, saved and save-failed states visible. Preserve edits on failed saves and warn before discarding them.

### Library management

Show name, output kind, description, draft changes, enabled state and dependency warnings. Support search, create, open, duplicate, rename, enable, disable and confirmed deletion. Duplicating creates an independent unpublished copy. Disabling removes it from task selection without deleting anything or stopping a run. Protect assets used by active runs and retained History records. Favorites, groups on the canvas, automatic layout and a minimap are later conveniences.

## 4. Inspector and data flow

### Three ways to set a property

| Creator's need | Action | What the runner sees |
|---|---|---|
| Use the same prompt every time in one step | Type it directly into that step | Nothing |
| Use the same prompt in several steps | Create a fixed Text value and connect it to each | Nothing |
| Let someone supply a prompt once for several steps | Create one Text Input and connect it to each | One named field |

Show a small connection menu on each meaningful editable property. Offer **Expose to Studio**, **Create fixed value**, **Connect existing**, **Show connector**, **Go to source**, **Disconnect** and **Reset** as applicable. Avoid exposing engine internals, paths, read-only fields or unsupported options.

**Expose to Studio** creates a typed input, suggests a human label, copies supported limits and offers the current scalar value as a default. Media defaults require explicit choice. **Create fixed value** copies the value for reuse. Where compatible, **Make fixed** and **Expose to Studio** convert a shared node without rewiring each consumer. Show every affected consumer before changing a shared value. Prevent a required input becoming an empty fixed value at publication.

### Field resolution

1. Start with the selected model and task defaults. Apply the chosen preset and its revision, then explicit settings belonging to this node.
2. Apply connected values last. A linked field shows a read-only source chip and resolved preview when available. Keep its local value underneath. Disconnect restores the prior value, including an explicit override of a preset.
3. A supplied value wins over the Input default. An omitted optional field uses its default if defined, then the destination's local fallback. Treat false, zero and an explicit empty string as supplied. Validate whether the destination permits them. A required source with no usable value blocks submission.
4. Replace a connected prompt as a whole. Do not concatenate it with hidden local text. Positive and negative are destination ports. If the creator needs both fixed and editable instructions in the same prompt, explicit text composition is a future utility.
5. Apply native validation to the resolved result. An override cannot authorize unsupported settings. Preserve normal prompt composition, ordered reference identities and preset LoRA edits. Do not apply instructions twice during restore.

### Task Inspector

| Section | Content and behavior |
|---|---|
| Identity | Editable step name, actual task and validation state. Use the step name in progress and errors. |
| Model | Existing compatibility, search, Favorites, Installed filter, recommendations, missing and partial status. Keep a compatible remembered choice. Pin selections to this step. |
| Preset | Select the generation preset or profile. Show inherited values, overrides and reset behavior. Clear stale task media and flags before applying this step's attachments. |
| Inputs | Required source, optional supported image references, positive and supported negative prompts. Preserve ordered references and mention bindings. |
| Task settings | Supported edit mode, strength, source framing, size, timing and computed resolution or frame count. Explain required alignment and resize. |
| Generation | Quality, seed and supported step controls. One result per node. Suppress batch expansion and enforce it on the server. |
| LoRAs | Inherited and added LoRAs, weights, enabled state and edits using Studio's existing model-specific rules. |
| Advanced | Render the active Studio schema, visibility conditions, limits and reset behavior. Avoid a second hardcoded list of sampling settings. |

Changing a model recomputes ports, limits, preset and LoRA compatibility. Retain valid values. Flag incompatible links with a repair action instead of silently dropping them or submitting stale overrides. Switching quickly between nodes must never apply an old schema response to the newly selected node. Key asynchronous updates by node, selected model and request revision.

### Input and fixed value palette

| Type | Inspector and generated control |
|---|---|
| Image | Named drop, paste, upload or gallery picker. Fixed Image uses a managed still. Test selections stay separate. |
| Text | Short or multiline input, optional hint and default. Use for positive or negative prompts. Preserve authored line breaks. |
| Size | Supported aspect, resolution and framing choices. For match-source mode, identify the exact source. Show the resulting dimensions per consumer. |
| Number / slider | Label, unit, integer or decimal, minimum, maximum, step and default constrained by the connected field. |
| Seed | Integer or random. A shared random Seed node resolves once per run. Independent random settings resolve separately. Save actual seeds. |
| Duration | Seconds or a supported native timing mode. Show derived frame count and any rounding. |
| Toggle / choice | Boolean or allowed option IDs with readable labels. A toggle sets a supported property. It cannot skip a processing node in Phase 1. |

Use separate Image Inputs to fill ordered reference slots. For example, *Identity*, *Outfit* and *Background* can occupy three reference slots only when that specific model supports them alongside the source. Count the source when required. If an optional slot is empty, preserve the identity of remaining references and flag mentions of missing ones. Do not silently bind a prompt mention to a different image.

For a shared scalar use the intersection of valid options, ranges and increments. For example, if two steps accept integers 1–20 and 5–30, expose 5–20. If no value works for both, explain which connections conflict and offer separate inputs. For size, distinguish a shared requested framing from actual model-aligned dimensions. Never imply two models will render identical pixel dimensions without checking.

## 5. Processing nodes and connections

| Node | Data in | Result and special checks |
|---|---|---|
| Text to Image | Prompt, supported negative prompt, size and generation settings | One image. Do not inherit source attachments from another task. |
| Image to Image | One required source → `image_guide`, supported ordered `image_refs`, prompt, edit and generation settings | One image. Check the actual handler for strength, reference and size support. |
| Text to Video | Prompt, supported negative prompt, size, duration and generation settings | One video. Exclude audio guide controls in Phase 1. |
| Image to Video | Studio's **Animate an image**. Required still → `image_start`, optional `image_end` and `image_refs` only when supported by that task and model | One video. Never map the starting image to the generic image guide. Do not switch to another task implicitly. |
| Standard Upscale | One image or video, method and supported spatial parameters | One result of the same kind. Revalidate processor and scale when input kind changes. |
| Image Output / Video Output | One matching result | Defines task placement and final History item. No extra inference step. |

**Standard Upscale** means the normal Studio spatial processor path. Some methods use learned weights. Reuse the catalog's media support, availability and parameter definitions. Check actual enlargement capability. The image dialog can include refiners. A spatial type alone does not prove a method enlarges. Exclude disabled, temporal, same-size and combined operations on the server too. Omit the secondary processor. Keep the dedicated AI Upscale composer and its generative settings out of this node.

### Graph rules and validation timing

- A typed output can supply multiple consumers. A scalar port accepts one wire. Replacing it is explicit and undoable. Ordered references have separate positions. Never guess a conversion from video to still or text to number.
- Reject self-links and cycles, including indirect ones. A visual crossing has no meaning. Canvas position never defines order. Walk upstream from the one connected output to determine the executable graph. Execute each required node once, even if its result is reused.
- Permit disconnected experiments in drafts. Warn about unused nodes at publication. Exclude them from the Studio form, dependency check, cost and execution. Require one unambiguous output and a processing step. A missing output or multiple outputs blocks publishing.
- At edit time, highlight local incompatibilities. At publication, validate structure, supported settings and whether required values have a provider. An exposed required photo needs no sample to publish. At run time, validate supplied values, current assets, installed dependencies and computed sizes. Repeat data-dependent checks when actual upstream metadata becomes available.
- Make errors actionable. For example, **Restore details → Negative prompt** can say “The selected model does not accept negative prompts. Disconnect Instructions or choose a compatible model.” Clicking the error selects the exact field.

## 6. Publishing and the generated Studio task

```text
PIPELINE SETTINGS                         STUDIO FORM PREVIEW
Name       Animate a portrait             Video / My Pipelines
Output     Video (from graph)             Animate a portrait
Enabled    On                             [ Drop a portrait here      ]
                                          Motion description
Visible fields                            [                           ]
≡ Portrait             Required           [                           ]
≡ Motion description   Required           3 processing steps
                                          [ Generate                  ]
[Run draft] [Publish to Studio]
```

Set the description, display order, labels, help, defaults, required flags and optional Advanced grouping from pipeline settings. A shared Input appears once regardless of wire count. Use stable IDs for data binding and allow friendly labels to change. Warn about duplicate labels that would confuse the runner. Preview and live task must use the same renderer and validation.

**Save draft** can preserve incomplete work. **Run draft** validates the current snapshot and uses temporary test values. **Publish** records a validated revision. **Enable** makes that revision discoverable. If an enabled pipeline has unpublished edits, Studio keeps using the last published revision until the next publish. A failed publish changes nothing live. If the output kind changes on republish, move the task to the new media group without disturbing existing runs.

Show enabled tasks under **My Pipelines** in the matching media picker. Hide unexposed model, preset, prompt, quality, LoRA, seed and advanced controls. No inputs means description and Generate only. Keep the generated task identifiable in Queue and History. Never merge it with a built-in task just because their names match.

When one image field is unambiguous, dropping an image fills it. With several, highlight valid destinations and let the user choose. Dropping on a named field replaces only that image. Reject incompatible media clearly and retain the task. Preserve per-pipeline drafts separately from built-in tasks and other revisions. If the current revision becomes unavailable, preserve entered values and explain the change before resubmission.

## 7. Runtime, progress and recovery

### Run lifecycle

1. Freeze the requested revision and input values on the backend. Check that a live submission is still enabled and matches the revision the user saw. If it changed, offer to reload before spending GPU time. A draft test uses its own snapshot.
2. Resolve reachable nodes, input defaults, fixed assets and compatible choices. Preflight model components, presets, LoRAs and post-processors together. Deduplicate shared downloads, distinguish partial from missing installs, show unknown sizes honestly and require confirmation before downloading. Recheck after a download or file change.
3. Create one parent run. Count processing steps only. Submit one ready step at a time using Studio's native service. Wait for completion and verify the expected output before scheduling the next step. A returned job ID is only a submission receipt.
4. Map native progress and preview events to that run and step. Ignore late previews from a finished or cancelled step. Never display another concurrent job's file. Keep preview frames distinct from the actual finished output passed downstream.
5. On success, confirm the primary media exists and matches the output kind. Save source links, resolved settings and final dimensions. Expose one final History item. Release only temporary resources owned by the run once consumers have finished.
6. On error, mark the failing node and stop scheduling. Distinguish a generation failure from a missing file or a metadata write failure. Preserve usable finished media if saving its restore information fails. Explain what is recoverable.

### What the user sees

```text
Animate a portrait                 Step 2 of 3
✓ Restore details                  View still
● Animate portrait                 5 of 12 sampling steps
○ Upscale video                    Waiting
[View pipeline]                    [Cancel]
```

Use native progress within the active step. Show an indeterminate indicator if unavailable. Step count is not a reliable elapsed-time estimate. Retain the last good preview when the next model provides none. Respect Follow generation, manual History browsing and the Live return action.

The editor attaches to the same run ID. Show Waiting, Running, Completed, Failed and Cancelled with icons and text. Clicking a completed node previews its result while retained. If a newer draft exists, open the frozen run view with **Return to draft**. Never silently edit the version being executed.

| Situation | Required behavior |
|---|---|
| Browser reload or editor closed | Continue server-side. Restore the queue item, active node and latest available preview on reconnect. |
| Server restarts | Mark unfinished work interrupted unless native state is verifiably recoverable. Never resubmit automatically. |
| Cancel while queued, running or between steps | Record cancellation first, cancel the active child when possible and prevent every subsequent submission. Repeated requests are safe. A late success cannot start another node. |
| Cancel all | Include pipeline parents and avoid double-cancelling children. Cancelling one parent must leave unrelated jobs alone. |
| Shared upstream result | Keep it until all consumers finish. Passing the same attachment twice must never cause double cleanup. |
| Step returns no matching primary result or several ambiguous results | Fail with the step name. Do not choose the most recent gallery file. Distinguish native sidecars from real media. |
| Asset disappears after preflight | Stop at the affected step, identify the missing input and offer replacement. Do not substitute another source. |

### History and reproducibility

Keep final media compatible with native WanGP settings readers. Record the actual seed and dimensions for each generation and preserve the native final operation's metadata. A processor without a generation seed should not invent one. Keep the graph snapshot, resolved inputs, ordered source references, model/preset identifiers, overrides, processor parameters and revisions in local Studio records. Verify native settings with `has_wangp_settings` and `read_media_settings` where applicable.

**Load settings** restores the original revision and effective inputs. Preserve the authored prompt separately from expanded instructions. If the current publication differs, offer to open it explicitly. A historical snapshot can be inspected even when disabled. Do not silently republish a deleted task. Identify missing dependencies and let the user repair or duplicate the configuration. A shared random seed should restore its realized value for replay and allow a fresh random choice. Reproducible settings cannot guarantee identical pixels after model or environment changes.

## 8. Implementation map for the next developer

Start at the [1A handoff](PIPELINES-ROADMAP.md#first-change-for-1a). The following observations refer to Studio Dev at `c264d9c`. Recheck symbols before editing.

| Existing boundary | What to trace and reuse |
|---|---|
| [Composer](web/js/app.js) | Task arrays, `slotCapKey`, `modelCompatibility`, `pickDefaultModel`, `setMode`, `saveDraft`. Separate task capabilities from active DOM selection. |
| [Sizing and payload](web/js/app.js) | `outputRequest`, `generationPayload` and prompt composition read active state. Extract explicit per-task data without driving the live composer. Reuse the same resolver for test and production. |
| [API](api.py) | Compare `GenerateRequest` and `PostprocessRequest` with actual client fields. Check validated values reach the service. Reject unsupported graph fields before they can disappear in request parsing. |
| [Service](service.py) | `list_catalog`, `model_schema`, `preview_output`, `_resolve_output`, `_prepare_settings`, `generate`. A validation or sizing request must never submit work, download weights or write masks. |
| [Post-processing](service.py) | Compare `openUpscaleDialog` and `renderUpscaleParams` in the composer with `list_postprocesses`, `_processor_settings` and `postprocess`. Verify process ID, parameters, media kind and revision. |
| [Jobs](service.py) | `_job_callbacks`, `_watch_job`, `list_jobs`, cancellation, persistence and pruning. Map existing child jobs to the parent without duplicate visible queue entries or lost completion events. |
| [History](service.py) | Trace `_save_sources`, `_read_sources`, `image_settings`, `list_gallery_page` and the browser's `restoreSettings`. Preserve ordinary output behavior when no pipeline metadata exists. |

### Intermediate files need deliberate handling

Current `postprocess` validates a gallery filename and revision through `_gallery_media`. That helper checks the output directory, filename, media kind and file modification revision. An arbitrary staging path cannot be sent through the public endpoint. Native jobs may also write directly to the output gallery before the parent run finishes.

Investigate this before promising hidden intermediates. Prefer a private, validated run-owned media reference passed to shared processor logic. Preserve the public gallery checks. If native outputs must remain in the gallery directory, track exact run-owned intermediate files and exclude them from normal listings while they are temporary. Test concurrent gallery refresh, failure and reconnect. Never infer ownership from a filename pattern, delete originals or weaken the public path restrictions. Decide and document retention and cleanup before finishing 1C.

### Worked data example

This abbreviated graph shows identity and wiring, not a request to submit. Model and processor selections are deliberately omitted. A runnable revision must resolve real compatible selections. Positions are editor metadata. Each link lists source node, output, target node and input.

```json
{
  "schemaVersion": 1,
  "pipelineId": "portrait-motion",
  "revision": 3,
  "name": "Animate a portrait",
  "inputOrder": ["photo", "motion"],
  "nodes": [
    {"id": "photo", "kind": "input.image", "label": "Portrait", "required": true},
    {"id": "motion", "kind": "input.text", "label": "Motion description", "required": true},
    {"id": "restore", "kind": "imageToImage", "local": {"prompt": "Preserve the face and colors."}},
    {"id": "animate", "kind": "imageToVideo", "local": {"prompt": "Slow camera push."}},
    {"id": "enlarge", "kind": "standardUpscale"},
    {"id": "result", "kind": "output.video"}
  ],
  "links": [
    ["photo", "value", "restore", "image_guide"],
    ["restore", "image", "animate", "image_start"],
    ["motion", "value", "animate", "prompt"],
    ["animate", "video", "enlarge", "media"],
    ["enlarge", "video", "result", "media"]
  ]
}
```

Rename *Motion description* to *Camera movement*. The ID remains `motion`, and neither the link nor input order changes. Supplying “Pan left” sends only that text to the animation prompt. Disconnect the wire and “Slow camera push.” returns. The now-unused input disappears from the generated form. Undo restores it.

### Persistence and service responsibilities

- Save drafts atomically. Use revision checks to avoid overwriting changes from another tab. Reject unsupported future schema versions without modifying the original. Keep revision identity independent of display names. Validate unique IDs, known node kinds, port types, graph size and references server-side.
- Keep fixed assets independent of temporary test media. Resolve user media through Studio's safe-file helpers. Respect revisions, EXIF orientation and pixel limits. Never accept an arbitrary file path or executable expression in a graph. Render labels and errors as plain text.
- Provide operations to list enabled tasks, manage drafts, validate, publish, toggle availability, run a draft or published revision, inspect a run and cancel it. Reuse existing queue and History surfaces. Document actual routes and request schemas in the README as they ship.
- A run record needs its own ID, frozen revision, input values, ordered step IDs, active native job ID, status, result references, resolved seeds and failure detail. Persist enough to reconnect even if a short-lived child is pruned. Keep preview bytes out of the graph document.
- Before adding a canvas dependency, check repository conventions, licensing, local/offline loading, keyboard support, standalone and embedded paths. Keep graph data independent of any library's internal state.

## 9. Test recipes and release gates

Use the isolated session in [backend tests](tests/test_studio.py) and real browser controls in [UI tests](tests/test_studio_ui.py). Assert both outward request data and queued native settings. Never mark a skipped suite as passed.

| Milestone | Scenario | Expected evidence |
|---|---|---|
| 1A | Capture native requests for all four tasks and both upscale kinds. Alternate two same-model nodes with different prompts, seeds, presets and LoRAs. | A → B → A preserves A and B independently. The ordinary draft remains unchanged. Foreign preset media is absent. Size preview submits nothing. |
| 1B | Save and reopen the sample graph. Rename and reorder inputs, reconnect, undo, duplicate, change models and introduce a cycle. | Stable IDs, correct fallback, no lost local values, understandable validation, no stale Inspector response. Invalid draft saves without replacing publication. |
| 1C | Text to Image → Image to Image → Standard Upscale → Image Output. Connect one Text Input to both prompts. | One visible prompt, three steps. Both prompts update once. Actual first output feeds the second. Final image alone appears in normal History. |
| 1C | Fixed Text → Text to Image → Image Output. Publish and disable. | No prompt or settings in Studio. Generate works while enabled. Disabling hides the task and preserves the graph. |
| 1C | Three named image references on a verified compatible model. Replace the middle one. | Slot order, labels and mention identities survive save, submission and restore. Unsupported limits fail before generation. |
| 1D | Text to Video → Standard Upscale → Video Output. Repeat with the portrait walkthrough. | Verify actual media dimensions, frame count, duration, FPS and any existing audio. Compare the still submitted as the animation start with the intended intermediate. |
| 1D | Submit a temporal processor, refiner, combined processor or incompatible media directly. | Reject the request before queueing. Matching image and video enlargement methods still work. |
| 1E | Start revision A, publish B, refresh the browser and load A from History. | The run stays on A. Recovered inputs, labels, prompt, source order, settings and seeds produce the expected next payload. B remains published. |
| 1E | Cancel during inference and between steps. Fail a dependency check. Remove a source. Run an unrelated job concurrently. | No unintended downstream work, cross-job preview, deletion of unrelated files or silent substitution. Actionable error names the affected step. |
| 1E | Test standalone and embedded at desktop and narrow widths, light and dark, keyboard only and pointer. | Inspector, preview and generated controls remain accessible. No clipped actions, browser errors, broken asset paths or changes to built-in workflows. |

For each milestone, record which cases used simulated results, real catalog checks and actual GPU inference. Record specific blockers and inspected output dimensions. Follow [Studio verification and release rules](AGENTS.md#5-verification-before-finishing-or-committing). Update the tracker with evidence and the next unfinished action. A successful queue submission alone cannot establish media quality or continuity.

## 10. Later ideas and why they are separate

Keep these design intentions available for future planning. They are not prerequisites for Phase 1.

- **Text templates and Combine Text** could let a creator insert named inputs into fixed instructions. Use clickable chips and a resolved prompt preview. Preserve replacement semantics for ordinary prompt links.
- **Run until here, Run this node and Run from here** could reuse valid test results. A changed processor should invalidate its own result and downstream results while preserving an expensive upstream video. Account for sources, effective settings, model revisions and actual seeds. Ordinary Generate stays fresh.
- **Switch and Bypass** need type-safe passthrough and lazy execution. A disabled upscale branch should consume no GPU time or downloads. A simple boolean property is insufficient.
- **Frame extraction, crop, resize, join and audio tools** could support consecutive shots. Feed the actual last frame into the next animation and inspect the boundary, motion, timing and audio before claiming continuity.
- **Save current task as pipeline** could copy the active configuration into a draft and ask which values to expose. **Sub-pipelines** could show published inputs as ports and pin the referenced revision. Prevent recursive dependencies.
- **Multiple outputs, batch handling and sharing** need explicit choices about result selection, output count, retention, packaged media and dependencies. Avoid surprise multiplication of generation jobs.
