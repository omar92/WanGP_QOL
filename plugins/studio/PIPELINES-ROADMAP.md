# Studio Pipelines — active Phase 1 plan

**Planned · 19 December 2026 · Studio Dev** · [Design and walkthrough](PIPELINES-DESIGN.md) · [Main tracker](ROADMAP.md#development-tracker)

Build a custom task by linking normal Studio operations. Let the creator choose what appears in Studio. A runner can supply a portrait and motion prompt, then watch the finished video take shape without opening the editor.

## First release

- **Five processing operations** — Text to Image, Image to Image, Text to Video, Image to Video (Animate an image) and Standard Upscale for stills and video. Use the existing spatial enlargement choices. Exclude AI Upscale, Enhance Quality, interpolation, audio and other tasks.
- **Four exposed types** — image, text, size and seed. The Inspector retains the other ordinary settings, including duration, model, presets, LoRAs and advanced controls. Use fixed values for shared constants and Combine Text for explicit prompt templates.
- **One result** — connect Image Output or Video Output to determine task placement. Execute required steps sequentially. Reuse each node's last successful result when its resolved inputs and settings still match. Retry a failed step without repeating completed work.
- **Simple publishing** — keep one editable draft, one published copy and an enabled flag. Freeze each run and save its configuration with the result for Load settings.

## Development tracker

| Milestone | Status | Exit check |
|---|---|---|
| 1A · Foundation | Planned | Unchanged composer tests pass before and after extraction. Hidden intermediate files feed generation and both upscale kinds safely. |
| 1B · Editor | Planned | Build, edit, save and reopen a graph with independent Inspectors, reusable values, Combine Text and the correct exposed form. |
| 1C · Execution | Planned | Run all five operations from the editor. Verify sequential execution, last-result reuse, progress, cancellation and retry. |
| 1D · Studio integration | Planned | Publish and run from Studio, restore from History and verify the three starters, both entry points and existing workflows. |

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

Follow [AGENTS.md](AGENTS.md#5-verification-before-finishing-or-committing). For each milestone update both trackers with status, version or commit, tests, remaining issues and next action. Separate simulated tests, live catalog checks and inspected GPU results. A skipped test is not a pass. All four milestones remain planned.

## Future reference

Phase 2 candidates include number, slider, duration, toggle and choice inputs with shared range validation. Revisit multi-result caching, version browsing, partial execution, groups, minimap, auto-layout and nested pipelines only when needed.

The [earlier roadmap](PIPELINES-ROADMAP-REFERENCE.md) and [extended design](PIPELINES-DESIGN-REFERENCE.md) preserve the previous proposal for future discussion. They do not add requirements to Phase 1.
