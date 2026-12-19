# Studio Pipelines — product design and implementation guide

**Design only · 19 December 2026 · Studio Dev**
Read this before implementing a milestone. The [roadmap](PIPELINES-ROADMAP.md#development-tracker) owns status and verification. [AGENTS.md](AGENTS.md) owns repository rules. This guide explains what the creator and runner should experience, how to preserve Studio behavior, and which decisions remain open.

## 1. What we are building

A creator can spend an hour configuring several models and publish a task that takes a photo and one sentence. Someone else can run it without knowing how it was built. The same person can use both experiences. These are activities, not account roles or permissions.

**One task node represents one operation already understood by a Studio user.** A Text to Image node contains the model, preset, prompt, sampling options and LoRAs. WanGP handles loading and inference. Do not ask the creator to wire encoders, samplers, latents or model loaders. The graph answers “what happens next?” and the Inspector answers “how should this step work?”

The creator chooses how much control to pass along. A fixed prompt might protect identity, a reusable image might provide a style reference, and one exposed Seed could keep two steps on the same random seed. A graph with no exposed controls is a legitimate one-click tool.

### Phase 1 boundary

| Included | Outside the first release |
|---|---|
| Text to Image, Image to Image, Text to Video, Image to Video | Other generation tasks, specialized editors, first/last-frame task, inpaint, outpaint, audio and 3D tasks |
| Standard spatial enlargement for images and videos | AI Upscale, generative tiling, Enhance Quality, same-size face refinement, interpolation and combined processors |
| Image, text, size and seed inputs, fixed values, Combine Text, one image or video output | Additional input types, batch expansion, conditional execution, loops and multiple final outputs |
| Editable starter drafts, one published copy, enabled state, progress, History, manual retry and automatic reuse across runs | Sub-pipelines, import/export, arbitrary per-node execution, automatic retries |

The six processing operations (including AI Edit) are the agreed scope. Supporting controls and example layouts below are design guidance. The JSON example is illustrative. No graph library, file format, API endpoint or storage location has been committed to yet.

## 2. Starting a pipeline

**Pipelines → New** opens a starter chooser with a short description, exposed fields and graph preview. Offer **Blank canvas** alongside the starters. Picking a card creates an independent editable draft with fresh IDs and valid internal links. Never publish, download weights or start a job on selection.

| Starter | Processing chain and output | Suggested runner fields |
|---|---|---|
| Animate a generated image | Text to Image → Image to Video → Standard Upscale → Video Output | Scene description, Motion description |
| Restore and animate a portrait | Image to Image → Image to Video → Standard Upscale → Video Output | Portrait, Motion description |
| Generate a larger image | Text to Image → Standard Upscale → Image Output | Description, Size |

Use the current catalog to suggest compatible models and a spatial enlargement method. When none is ready, leave the selection visibly unresolved with a repair action. Keep defaults editable. Never ship personal paths, test uploads or a hardcoded local model dependency. Reopening a starter leaves all prior drafts untouched.

### Walkthrough

Build **Animate a portrait** as the reference experience. This exercises both media modes, a fixed prompt, two user inputs and an intermediate result that changes type.

1. Open **Pipelines → New**, choose **Restore and animate a portrait** and name the draft *Animate a portrait*. Inspect the prewired steps below. With **Blank canvas**, build the same links manually.
2. Select **Image to Image**. Select a compatible model. Configure a supported edit mode and strength. Enter “Preserve the face, pose, clothing and colors. Restore fine detail.” in the Inspector. Keep it local because only this step uses it.
3. At **Source image**, inspect the existing input or choose **Expose to Studio** on a blank graph. Name the Image Input to *Portrait*, mark it required and add a short description. Use a sample image for testing. Publishing must never turn that sample into a default by accident.
4. To wire the next step manually, drag from the image result into empty space. Offer compatible destinations. Choose **Image to Video → Starting image**. Select that step's own model, preset, timing, size and LoRAs. Confirm its prompt is exposed as *Motion description*. A good hint is “Describe movement and camera motion.”
5. Check the **Standard Upscale** connection to the video result. Pick a supported enlargement method. Verify the predicted size or show why it is unknown. Verify the link to **Video Output**. Only the three processing nodes count as steps.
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

Show a small connection menu on supported image, text, size and seed properties only. Offer **Expose to Studio**, **Create fixed value**, **Connect existing**, **Show connector**, **Go to source**, **Disconnect** and **Reset** as applicable. Avoid exposing engine internals, paths, read-only fields or unsupported options.

**Expose to Studio** creates a typed input, suggests a human label, copies supported limits and offers the current non-media value as a default. Media defaults require explicit choice. **Create fixed value** copies the value for reuse. Where compatible, **Make fixed** and **Expose to Studio** convert a shared node without rewiring each consumer. Show every affected consumer before changing a shared value. Prevent a required input becoming an empty fixed value at publication.

### Field resolution

1. Start with the selected model and task defaults. Apply the chosen preset and its revision, then explicit settings belonging to this node.
2. Apply connected values last. A linked field shows a read-only source chip and resolved preview when available. Keep its local value underneath. Disconnect restores the prior value, including an explicit override of a preset.
3. A supplied value wins over the Input default. An omitted optional field uses its default if defined, then the destination's local fallback. Treat false, zero and an explicit empty string as supplied. Validate whether the destination permits them. A required source with no usable value blocks submission.
4. Ordinary prompt links replace the entire value. Positive and negative are destination ports. Use **Combine Text** to merge fixed instructions with runner text explicitly. Never append a hidden local prompt.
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
| Seed | Integer or random. A shared random Seed node resolves once per run. Independent random settings resolve separately. Save actual seeds. |

Use separate Image Inputs to fill ordered reference slots. For example, *Identity*, *Outfit* and *Background* can occupy three reference slots only when that specific model supports them alongside the source. Count the source when required. If an optional slot is empty, preserve the identity of remaining references and flag mentions of missing ones. Do not silently bind a prompt mention to a different image.

Duration, strength, steps and other supported controls remain editable in the task Inspector. Phase 1 does not expose them as inputs. For size, distinguish a shared requested framing from actual model-aligned dimensions. Never imply two models will render identical pixel dimensions without checking.

### Combine Text and prompt templates

Combine Text is a Phase 1 text utility. It has ordered literal text and named text slots, and one Text output. It needs no model and adds no processing step. Offer **Insert text** chips for connected Text Inputs or fixed Text values. Let creators reorder parts, edit the separator and preview the exact result using test values. Store slot bindings by stable ID, independently of display labels. Treat entered text as data, never executable template code.

**Example** — Connect fixed Text “Keep the same face, colours and pose.” and optional Text Input *Additional changes* to Combine Text with a single space separator. Connect its output to Image to Image → Prompt. If the runner enters “Improve the jacket texture.”, the resolved prompt is “Keep the same face, colours and pose. Improve the jacket texture.” Leaving the optional field blank produces exactly the fixed sentence. Only *Additional changes* appears as a text field.

Apply input defaults before joining. Skip empty optional parts and their separators. Preserve line breaks inside retained text. A missing required part blocks the run. Flag dangling chips at publication and validate the final length and reference mentions against each destination. Apply the same ordinary override and disconnect rules to the combined output. Save the template, original inputs and resolved prompt separately so **Load settings** never doubles the fixed instructions.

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

**Save draft** can preserve incomplete work. **Run draft** validates the current snapshot and uses temporary test values. **Publish** replaces the published copy after validation. Keep one draft, one published copy and a separate enabled flag. Save the configuration used with each result for Load settings. A revision identifies a snapshot without requiring a version browser. **Enable** makes that revision discoverable. If an enabled pipeline has unpublished edits, Studio keeps using the last published revision until the next publish. A failed publish changes nothing live. If the output kind changes on republish, move the task to the new media group without disturbing existing runs.

Show enabled tasks under **My Pipelines** in the matching media picker. Hide unexposed model, preset, prompt, quality, LoRA, seed and advanced controls. No inputs means description and Generate only. Keep the generated task identifiable in Queue and History. Never merge it with a built-in task just because their names match.

When one image field is unambiguous, dropping an image fills it. With several, highlight valid destinations and let the user choose. Dropping on a named field replaces only that image. Reject incompatible media clearly and retain the task. Preserve per-pipeline drafts separately from built-in tasks and other revisions. If the current revision becomes unavailable, preserve entered values and explain the change before resubmission.

## 7. Sequential execution

1. Freeze the graph and inputs when the creator runs a draft or a runner presses Generate. Resolve the upstream dependencies of the output. Check required media, model compatibility and known dependencies before expensive work. Confirm required downloads for steps that need execution. Never load weights solely to show an existing result.
2. Create one Studio queue entry. Visit required steps in dependency order, one at a time. Resolve inputs, Combine Text and actual seeds, then check the last result. Share an upstream result among all its consumers.
3. On a miss, submit the ordinary Studio operation. Wait for completion and validate its specific output before handing it to the next step. A job ID or preview is not the finished file.
4. Publish only the final result to History. Preserve the source links, run settings and actual dimensions. If every result was reused, show the existing final result without starting any native job. Preserve the correct restore data when the current configuration differs.

### Last successful result

Remember **one successful result per pipeline and stable processing node** across runs. Store the effective request, input media identities and a validated result reference with its kind and revision. Keep this small record with local pipeline data. Compare it with the next resolved request. Never search through historical runs for a match.

- Compare the operation, actual prompt and negative prompt, model and component revisions, effective preset and LoRA settings, seed, size, framing, timing, advanced controls and processor parameters where applicable. Check media content or reliable revision identity, reference order, roles and bindings. A filename alone is insufficient.
- Ignore canvas positions, display labels, timestamps and changes elsewhere in the graph. A shared random seed resolves once per run. Compare the actual number, never the random sentinel. Pin the seed to repeat a result.
- If the values match and the output still exists unchanged, show **Reused** and pass it on. If data changed, the reference is uncertain or the file is missing, run normally. Replace the record only after a successful, verified result. Failure or cancellation never overwrites the prior success.
- Evaluate downstream steps against the actual output they receive. Changing one branch does not invalidate unrelated steps. Returning from settings A to B and back to A recomputes A after B succeeds, because only B remains available for automatic reuse.

| Repeat a fixed-seed still → animation → enlargement run | Expected native work |
|---|---|
| Everything matches | None |
| Only enlargement settings change | Enlargement only |
| Only the motion prompt changes | Animation, then enlargement if its input changed |
| The still's source bytes or seed change | Regenerate the still and check each following step against its actual input |

### Retry from failed step

Show the failing step and native error in Queue and the editor. **Retry from failed step** keeps the same run, frozen settings and resolved seeds. Verify the retained upstream files, submit the failed step again and continue in order. An enlargement failure must not regenerate the clip. Prevent duplicate retry clicks and ignore late callbacks from an earlier attempt. If required media is gone or settings need changing, explain why and offer a new run. A new run still checks each node's last success.

### Intermediate files

**v0.64.0 implementation.** [The runner](pipelines.py) assigns each native attempt a fresh `studioPipe_` filename with a UUID suffix. Studio excludes those filenames from History from the first directory scan. The runner checks the returned path, prefix and kind and uses that exact result with shared generation preparation or internal spatial processor validation. The public gallery endpoint retains its filename and revision checks. A separate final copy and Studio source link preserve the History item independently of last-result replacement.

**v0.64.1** · Native post-processing derives the name from the source, even when given an output filename. Pass a private copy with the attempt's UUID as its stem. Accept that exact stem or its native `_post` and numbered variants only in the expected output directory. Track the actual returned stem to preserve sidecars and clean up only owned artifacts. Remove the staged input after the native handle finishes.

The isolated handoff, mixed video and retry tests use simulated native handles. They verify that unrelated gallery media stays visible, intermediates feed the intended steps and obsolete attempts are removed. Completed results survive scratch cleanup. Retry is limited to the last failed run per pipeline in the current server process.

Keep the last successful file available after temporary scratch cleanup. Retain completed steps needed for an active run or retry. When a record is replaced or a node is deleted, release its obsolete Studio-owned file once no run or other consumer needs it. Preserve originals, fixed assets, referenced sources and History items. Remove failed scratch files only after writers stop. No separate expiry timer or eviction service is required.

### What the user sees

```text
Animate a portrait                 Step 2 of 3
✓ Restore details                  View still
● Animate portrait                 5 of 12 sampling steps
○ Upscale video                    Waiting
[View pipeline]                    [Cancel]
```

Use native progress within the active step. Show an indeterminate indicator if unavailable. Step count is not a reliable elapsed-time estimate. Retain the last good preview when the next model provides none. Respect Follow generation, manual History browsing and the Live return action.

The editor attaches to the same run ID. Show Waiting, Running, Reused, Completed, Failed and Cancelled with icons and text. Clicking a completed node previews its result while retained. If a newer draft exists, open the frozen run view with **Return to draft**. Never silently edit the version being executed.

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

Start at the [1A handoff](PIPELINES-ROADMAP.md#1a--foundation). The following observations refer to Studio Dev at `c264d9c`. Recheck symbols before editing.

| Existing boundary | What to trace and reuse |
|---|---|
| [Composer](web/js/app.js) | Task arrays, `slotCapKey`, `modelCompatibility`, `pickDefaultModel`, `setMode`, `saveDraft`. Separate task capabilities from active DOM selection. |
| [Sizing and payload](web/js/app.js) | `outputRequest`, `generationPayload` and prompt composition read active state. Extract explicit per-task data without driving the live composer. Reuse the same resolver for test and production. |
| [API](api.py) | Compare `GenerateRequest` and `PostprocessRequest` with actual client fields. Check validated values reach the service. Reject unsupported graph fields before they can disappear in request parsing. |
| [Service](service.py) | `list_catalog`, `model_schema`, `preview_output`, `_resolve_output`, `_prepare_settings`, `generate`. A validation or sizing request must never submit work, download weights or write masks. |
| [Post-processing](service.py) | Compare `openUpscaleDialog` and `renderUpscaleParams` in the composer with `list_postprocesses`, `_processor_settings` and `postprocess`. Verify process ID, parameters, media kind and revision. |
| [Jobs](service.py) | `_job_callbacks`, `_watch_job`, `list_jobs`, cancellation, persistence and pruning. Map existing child jobs to the parent without duplicate visible queue entries or lost completion events. |
| [History](service.py) | Trace `_save_sources`, `_read_sources`, `image_settings`, `list_gallery_page` and the browser's `restoreSettings`. Preserve ordinary output behavior when no pipeline metadata exists. |

### Worked data example

This draft uses the v0.64.0 graph shape. Choose compatible models in the Inspector before publishing. Each node has a single result. Its `links` map names the source node for each connected input. The order of reachable input nodes in `nodes` determines form order. The library record holds the publication revision separately.

```json
{
  "id": "portrait-motion",
  "name": "Animate a portrait",
  "nodes": [
    {"id":"photo","type":"input.image","label":"Portrait","required":true,"x":0,"y":0,"local":{},"links":{}},
    {"id":"motion","type":"input.text","label":"Motion description","required":true,"x":250,"y":310,"local":{},"links":{}},
    {"id":"restore","type":"i2i","label":"Restore","x":250,"y":0,"local":{"prompt":"Preserve the face and colors.","seed":42},"links":{"image_guide":"photo"}},
    {"id":"animate","type":"i2v","label":"Animate","x":500,"y":0,"local":{"prompt":"Slow camera push.","seed":43},"links":{"image_start":"restore","prompt":"motion"}},
    {"id":"enlarge","type":"upscale","label":"Enlarge","x":750,"y":0,"local":{"process_id":"lanczos","parameters":{"multiplier":2}},"links":{"media":"animate"}},
    {"id":"result","type":"out.video","label":"Video Output","x":1000,"y":0,"local":{},"links":{"media":"enlarge"}}
  ]
}
```

Rename *Motion description* to *Camera movement*. The ID remains `motion`, and neither the link nor input order changes. Supplying “Pan left” sends only that text to the animation prompt. Disconnect the wire and “Slow camera push.” returns. The now-unused input disappears from the generated form. Undo restores it.

## 9. Delivery and future work

Use the [four milestone checks](PIPELINES-ROADMAP.md#development-tracker) and [Studio verification rules](AGENTS.md#5-verification-before-finishing-or-committing). Keep all implementation inside Studio. Validate graph operations and safe media references on the server. Use the existing [backend tests](tests/test_studio.py) and [browser tests](tests/test_studio_ui.py).

The [extended proposal](PIPELINES-DESIGN-REFERENCE.md) and [former milestone plan](PIPELINES-ROADMAP-REFERENCE.md) are historical references. Phase 1 leaves multi-result storage, eviction policies, a version browser, arbitrary partial execution and advanced canvas organization for future review.


## Phase 2E and Phase 3 runtime additions

See [the editor controls](README.md#editing-and-previewing-steps) and [manual checks](PIPELINES-ROADMAP.md#phase-3). Draft test requests may include `until` to execute only a target and its dependencies, or `force` to ignore a step’s cache during a full run. Preview jobs retain intermediate results and skip final History publication. Step states include elapsed seconds. Flattening records child step owners and labels for the parent canvas. Published child revisions are checked before expansion. Bundle import creates unpublished drafts with fresh IDs and rolls back newly written records on a write error.

Node `group` controls movement. Exposed inputs use `section`, `help` and optional `show_if` pointing to a reachable Toggle Input. A hidden field ignores submitted values. The graph’s optional `cover` is a local History image and is removed during export.

## Phase 4A–G UI/UX architecture (`v0.74.0`)

The editor UI is modularized strictly inside `plugins/studio/web/js/`:

- `pipelines-icons.js` — inline SVG icons inheriting `currentColor` for dark (Studio mint) and light themes.
- `pipelines-prefs.js` — `localStorage` preferences (sidebar widths/collapse, card density, snap-to-grid, minimap, follow-step, drawer height, library view/sort/filter, recents, per-pipeline viewports), kept strictly separate from graph JSON.
- `pipelines-graph.js` — pure helpers for starter graphs (9 total), `groupBounds`, `tidyLayout`, `alignNodes`, `distributeNodes`, `remapNodes`, `diffPipeline`, and `bezierPath`.
- `pipelines-canvas.js` — context menu popover, quick-add / compatible next-node search popover, and optional minimap renderer.
- `pipelines-views.js` — large media viewer (zoom/video/before-after compare slider), publish summary modal, starter chain diagrams, and conflict recovery banner.
- `pipelines.js` — editor shell, redesigned node cards, Inspector tabs (`Settings`/`Preview`/`Info`) & model cards, wiring/marquee/multi-select/group interactions, execution drawer, Form Builder, and debounced conflict-safe draft autosave.

Backend additions (`pipelines.py`, `api.py`):

- `step_sig_parts()` / `explain_step_rerun()` record compact per-category digests alongside the step cache signature to explain actual reruns (`Changed: prompt`, `Forced regenerate`, `Retried after failure`, `Previous result file missing or changed`, `No previous result`) without false predictions.
- `POST /api/pipelines/save-intermediate` (`action: "save_intermediate"`) verifies job ownership, step existence/completion, and safe file location inside `outputs_dir()` before copying to `PipelineStep_<uuid>.<ext>` with sidecars and `.studio-sources` metadata.
- `draft_rev` optimistic concurrency on `action: "save"` (`expected_draft_rev`) returns HTTP `409` (`ConflictError`) when another save updated the draft, never auto-publishing or overwriting run snapshots. `action: "favorite"` toggles library favorite status independently of graph content.
