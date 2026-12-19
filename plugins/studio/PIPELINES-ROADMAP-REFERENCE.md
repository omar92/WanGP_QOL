> **Archived proposal · `b36f12d` · Reference only.** Follow the [active four-milestone plan](PIPELINES-ROADMAP.md) and [current design](PIPELINES-DESIGN.md) for implementation. Historical instructions, milestone numbers and acceptance criteria below are superseded.

# Studio Pipelines

**Start with the [full product design and implementation guide](PIPELINES-DESIGN-REFERENCE.md).** It includes the creator walkthrough, editor and Inspector behavior, example graph, execution rules, recovery cases and milestone tests. Use this roadmap to track delivery.

Phase 1 · Planned · 19 December 2026 · [Studio development tracker](ROADMAP.md#development-tracker)

Build a reusable task in a visual editor. Choose exactly what the person running it can change. Publish it under **Image** or **Video** and run it from the usual Studio workspace.

## First release

**Example — Animate a portrait.** The creator connects an Image Input to Image to Image, sends the result to Image to Video, then connects Standard Upscale to Video Output. They set the models, restoration instructions, LoRAs and upscale method once. They expose only **Portrait** and **Motion description**. In Studio, a user drops a photo, describes the motion and presses Generate. They see the restored still, the animation preview when available and the finished enlarged clip.

| Processing node | Existing Studio operation | Inputs and result |
|---|---|---|
| Text to Image | Text to image | Prompt and image settings → image |
| Image to Image | Image to image | Source image (`image_guide`), prompt and edit settings → image |
| Text to Video | Text to video | Prompt, size and timing → video |
| Image to Video | Animate an image | Starting image (`image_start`), motion prompt and timing → video |
| Standard Upscale | Upscale & Post-Process | Image or video → larger media of the same type |

**Standard Upscale** uses the existing spatial post-processing choices compatible with the incoming media. Show the method, supported scale or parameters, availability and expected dimensions. Some standard methods require downloaded weights. Exclude the separate generative **AI Upscale** task, its tiled workflow, **Enhance Quality** and temporal interpolation. Never silently substitute a different method.

Phase 1 supports one result per step and one connected Image Output or Video Output. A graph can mix image and video steps. Its output determines where it appears, regardless of canvas position. Run only the steps needed by that output, once each, in dependency order.

**Phase 1 utilities** include Combine Text, editable starter drafts, manual retry from failure and automatic reuse of unchanged results across runs. The five processing operations above remain the complete processing scope.

## Building a task

- Open **Pipelines** to create, duplicate, rename, enable, disable or delete a pipeline. Keep the editor separate from the normal composer. Confirm deletion. Start with an editable unpublished draft from one of [three starters](PIPELINES-DESIGN-REFERENCE.md#2-starting-a-pipeline) or a blank canvas.
- Use a searchable node library on the left, a zoomable canvas in the center and an Inspector on the right. Support pan, fit, move, connect, disconnect, duplicate, delete and undo/redo. Offer a keyboard-accessible connection picker.
- Select a task to see its own model, preset, prompt, supported negative prompt, size, framing, seed, quality, steps, LoRAs, advanced settings and task-specific options. Show strength, duration, ordered image references and end frame only where supported. Keep model selection inside each task for Phase 1. Exclude audio attachments and batch expansion.
- Keep nodes compact. Show the name, model or method, important connections, status and optional preview. Reveal additional connectors from the Inspector.
- Set a value directly, and for image, text, size or seed choose **Expose to Studio** to create a named Input, or **Create fixed value** to share a constant. A connection overrides the local setting. Disconnecting restores it. An omitted optional input falls back to the saved setting. Preserve intentionally empty text.
- Support only image, text, size and seed inputs. Duration remains editable in the task Inspector. Text can drive positive or negative prompts. Size can be fixed, chosen at run time or derived from a connected image. Show any model-required resizing. Allow one value to feed several nodes. Preserve reference order and identify inputs by stable IDs when renamed.
- Ordinary prompt links replace the prompt. Use [Combine Text](PIPELINES-DESIGN-REFERENCE.md#combine-text-and-prompt-templates) to join fixed instructions and user text explicitly. Preview the resolved prompt and preserve slot identities when renamed.
- Give each exposed input a label, help text, default, required flag and display order. Let the creator preview and reorder the generated form. Keep test uploads separate from published defaults. Store fixed images as pipeline-owned copies so deleting a gallery source cannot break the task.
- Select empty canvas to edit the name, description and publication settings. **Save draft** preserves work in progress. **Publish to Studio** validates and freezes a revision. Invalid drafts leave the working revision intact.

## Running a task

1. Choose **My Pipelines** in the Image or Video task picker. Show only connected exposed inputs. With zero inputs, show the description and Generate. Keep normal gallery attachment, paste and drop behavior without switching away from the pipeline.
2. Validate the graph at publication and check actual inputs and dependencies again before execution. Highlight cycles, incompatible types, incomplete required inputs, conflicting limits and unsupported settings at the affected node. Identify missing or partial models, LoRAs, presets and processors before spending GPU time. Require confirmation for downloads.
3. Submit one queue entry with a frozen revision and resolved inputs. Resolve steps sequentially. [Reuse unchanged results](PIPELINES-DESIGN-REFERENCE.md#automatic-reuse-across-runs) by default, including final outputs. Check resolved seeds, settings, model dependencies and actual input media. Show **Reused** and submit only misses. Show step number, name and native progress when available. Preserve the last preview between steps and respect **Follow generation** and manual browsing.
4. Open the editor during execution to inspect the running revision, active node and completed previews. Reconnect after browser reload. Cancel stops the active operation and all remaining steps. On failure, identify the step and reason. Offer [Retry from failed step](PIPELINES-DESIGN-REFERENCE.md#retry-from-failed-step) with the same run, frozen settings, seeds and retained results. Do not rerun completed steps. Protect cached and retry-pinned files during cleanup.
5. Save the final result to History by default. Preserve native settings where supported and store the pipeline revision, sources, input values, per-step settings, actual seeds and dimensions in Studio metadata. **Load settings** restores the original run even after a newer revision is published. Explain missing sources and allow replacement.

## Development tracker

All milestones belong to Phase 1. Record the release version and verification evidence as each milestone closes.

| Milestone | Status | User-visible acceptance check |
|---|---|---|
| 1A · Composer and intermediate files | Planned | Configure two nodes using the same model with different prompts, seeds and LoRAs. Switching nodes preserves both and leaves the regular Studio draft unchanged. Equivalent native and pipeline steps submit equivalent settings. Require unchanged before/after composer tests and a verified hidden intermediate handoff, retention and cache proof before 1B. |
| 1B · Editor and drafts | Planned | Build, save and reopen a graph. Share a value, override a field, disconnect it and recover the original. Preview the exposed form. Invalid links explain how to fix them. Check all three starter drafts, the four input types and Combine Text. |
| 1C · First published image task | Planned | Publish Text to Image → Image to Image → Standard Upscale → Image Output. Run from Studio, inspect progress, load the result settings and run again. Disable the task without losing the draft. Repeat with fixed seeds and verify zero new processing jobs. |
| 1D · Video and mixed pipelines | Planned | Run Text to Video → Standard Upscale → Video Output and the portrait example above. Verify the correct starting frame, output dimensions, duration, frame rate and preservation of any existing audio. Change only motion or enlargement and verify which results are reused. |
| 1E · Recovery and release checks | Planned | Verify cancellation, manual retry, expired results, cache invalidation and eviction, reconnect, missing assets, revision recovery, zero-input tasks and both Studio entry points. Complete the checks below before marking Phase 1 done. |

## Implementation handoff

**Starting point** · Studio Dev v0.63.0 at `c264d9c`, mounted at `/studio-dev`. This document describes planned behavior. No pipeline code shipped with the plan. When asked to implement, verify the current checkout against [AGENTS.md](AGENTS.md) and resume the first unfinished milestone unless the request specifies another one.

### First change for 1A

1. Capture the existing request and queued settings for each of the four built-in tasks with the isolated session. Include an Image to Image case with a source, an override and a preset. Record what happens when a control is unsupported or left blank. Include both standard upscale media types. Turn these cases into passing characterization tests before extraction. Rerun the same tests unchanged after extraction. If ordinary composer behavior regresses, stop and report the failing evidence. Do not change expectations or proceed to the editor.
2. Trace [app.js](web/js/app.js) from `setMode`, `modelCompatibility` and `pickDefaultModel` through `outputRequest` and `generationPayload`. Separate reading the current controls from building a request using explicit task configuration. Keep the existing composer as the first caller.
3. Exercise two independent configurations in the order A → B → A. Assert that A produces the same request both times, B retains its own settings and neither changes the open composer. Include a preset with stale attachments. Compare resolved settings as well as browser payloads.
4. Follow `GenerateRequest` in [api.py](api.py) through `_resolve_output`, `_prepare_settings` and `generate` in [service.py](service.py). Trace `PostprocessRequest` separately to `postprocess` with spatial upsampling. Keep native validation and sizing. Avoid simulating a graph by switching the visible task between steps.
5. Complete the [intermediate-file proof](PIPELINES-DESIGN-REFERENCE.md#intermediate-files-and-retention) inside 1A. Demonstrate a hidden output feeding another generation step and image/video Standard Upscale. Verify reuse after cleanup. Record the proven storage mechanism, retention, eviction and cleanup rules in the design guide before editor work.

### Decisions to carry across milestones

| Area | What the next milestone needs |
|---|---|
| Saved graph | Schema version, pipeline ID, revision, stable node IDs, typed ports, connections, per-node local settings, input display order and canvas positions. Renaming a field must preserve its connections and saved values. |
| Inspector | A connected value wins over the stored local setting, followed by preset and model defaults. Show the source and retain the local setting on disconnect. When a model changes, flag incompatible links and block invalid runs. |
| Publishing | Keep the editable draft, published revision and enabled state separate. Validate required ports, types, cycles and the single output on the server. A disabled task remains editable. |
| Execution | Record the parent run, revision, resolved inputs, step IDs, native job IDs and results. Wait for each actual output before feeding it to the next step. Use safe Studio file references and revisions. Never infer an output from the newest History item. |
| Recovery | Trace `_watch_job`, `_save_sources`, `image_settings` and `restoreSettings`. Test publishing revision B while A runs, then loading A from History. Keep the actual seeds and original exposed labels and values for A. |

Storage layout, graph UI library and API route names remain open implementation choices. Document the choices when made. Keep speculative features in [Beyond Phase 1](#beyond-phase-1).

### Leaving work for another model

Update the [milestone tracker](#development-tracker) and [main tracker](ROADMAP.md#development-tracker) when progress changes. Record the version or commit, what works, checks actually run, remaining failures and the next concrete action. For partial work, name the affected files and a reproducible test case. Keep unverified GPU behavior explicit.

## Implementation and verification

Keep changes inside Studio. Share task definitions, compatibility, settings and request building with the composer. Use independent configuration per node and the existing [Studio service](service.py) for generation and spatial post-processing. Validate versioned graph data on the server and allow only supported operations. Never execute arbitrary code from a graph.

- Compare [composer](web/js/app.js) payloads, [API](api.py) validation and queued settings for all four tasks and both upscale media types. Check preset overrides, reference order, seed resolution and model switches. Size preview must produce no files or jobs.
- Test backend validation directly and use isolated browser tests for publication, real controls, progress, errors and History → Load settings → next payload. Include a fixed-only task and a graph sharing the same input across multiple steps.
- Inspect standalone and embedded Studio Dev at desktop and narrow widths, in both themes, with keyboard navigation. Check that ordinary tasks and gallery browsing still work.
- Run the [Studio verification checks](AGENTS.md#5-verification-before-finishing-or-committing). Report simulated runs, installed dependency checks and real GPU results separately. Inspect actual image and video outputs for the milestone examples before claiming end-to-end readiness.

## Beyond Phase 1

Phase 2 adds number, slider, duration, toggle and choice inputs with scalar range intersection. Later candidates include branch switches, arbitrary partial execution, additional Studio tasks, multiple outputs, batches, import/export and nested pipelines.
