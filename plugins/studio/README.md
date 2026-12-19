# WanGP Studio

### The easy way to use Wan2GP — start from what you want to make, not from a model list.

Studio is a task-first workspace for [WanGP](https://github.com/deepbeepmeep/Wan2GP). Pick **Video, Image, Audio, Speech or 3D**, choose a plain-language task like *Animate an image* or *Edit with references*, drop your media, and Studio shows only the models and controls that actually fit — with honest install status and download sizes before you commit. Same WanGP engine, same models and LoRAs you already have; a workflow built around finishing the shot: **make it, fix it, enhance it, compare it, export it — without leaving the workspace.**

![WanGP Studio composer: task picker, prompt, preview and model settings in one workspace](docs/screenshots/studio-composer.png)

**Install in one minute:** in WanGP's Plugin Manager choose **Add from GitHub URL**, enter `https://github.com/omar92/WanGP-Studio`, enable **Studio** and restart WanGP. That's it — your installed models and LoRAs are picked up automatically. Details in [Setup](#setup).

## ✨ New: Studio Pipelines — build your own tasks

Ever wished WanGP had *your* button? **Pipelines** let you chain whole Studio tasks together in a friendly node editor — no ComfyUI-style model plumbing, each node is a complete task you already know.

![Redesigned pipeline editor: task nodes wired together with colour-coded ports, Inspector and floating canvas toolbar](docs/screenshots/pipeline-editor.png)

- **Build once, use like a task.** Wire Text to Image → Animate → Upscale, publish, and your pipeline appears in Studio's task picker with only the inputs you chose to expose. Next time it's one form and one Generate button.
- **Ask or fix every value.** *Ask for image / text / choice / number / toggle / size / seed* inputs become the pipeline's Studio form (name them: *Portrait*, *Motion*, *Reference 1*…). *Fixed* values stay baked in and can feed several steps at once — change once, changed everywhere. **Combine Text** merges your fixed instructions ("keep the same face, colors and pose") with whatever the user types.
- **A real Inspector per step.** Click any node to set its model, preset, LoRAs and advanced settings. Connect a wire and it overrides the Inspector value; disconnect and your local value comes back.
- **Unchanged steps are never re-run.** Same inputs, same settings, same seed → the stored result is reused instantly and labelled **Reused**. Change only the motion text and only the animation and upscale redo their work.
- **Start from a recipe, not a blank canvas.** Nine Studio Templates — *Animate a generated image*, *Restore and animate a portrait*, *Edit and enlarge an image*, *Portrait enhancement*, *Cinematic scene*, *AI editor*, *Background removal* and more. **Use Template** makes your own editable copy; the template itself never changes.
- **An editor that feels like a workspace, not a diagram tool.** Graph / Studio Form / Run views, colour-coded typed wires you can drag onto empty canvas to get only the compatible next steps, insert-a-node-on-a-wire, groups, multi-select, auto-tidy, snap-to-grid and an optional minimap. Unused nodes dim and tell you why they won't run.
- **Design the form your users see.** The **Studio Form** builder lets you drag inputs into sections, rename labels, add help text and placeholders, mark fields required, and show fields conditionally — with a live preview of the exact form Studio will render.
- **Drafts you can't lose, publishing you can review.** Drafts autosave with conflict recovery, the library separates Templates, My Drafts and Published pipelines with search, filters and favorites, and **Publish** first shows a summary of what changed. Deleting a draft or pipeline is guarded — published work and pipelines other pipelines depend on can't vanish by accident.
- **Watch it work.** Step previews appear on the canvas as each node finishes, and if a step fails, **Retry from failed step** keeps the finished work instead of starting over.
- **More nodes as you grow:** AI Edit with ordered `@Image1` references, AI Upscale, Frame Interpolation, Remove Background, Character Swap, Style Transfer, Outpaint, Add Soundtrack, Prompt Enhancer, Grab Frame — plus choice/number/toggle inputs, node bypass, reusable sub-pipelines, and JSON export/import to share workflows.

![Pipelines library: Studio Templates, your drafts and published pipelines with search and filters](docs/screenshots/pipelines-library.png)

## Why Studio over the main WanGP UI?

- **Start from the task, not the model.** The model picker filters to compatible models, recommends picks for the task, and tells you what is installed or **Download needed — with the download size** before you commit. No silent downloads, ever.
- **Everything continues from your result.** Every preview and History item carries the same grouped actions: **Animate / Extend, Edit, Enhance / Tools, Use in / Frames, Load settings, More, Details**. Upscale, interpolate, crop, outpaint, add audio, or turn a frame into a new shot without re-uploading anything.
- **References that just work.** Drag from History, disk or clipboard; drop media on the wrong task and Studio switches to the right one. Point at exact references with `@Image1`, `@Image2` mentions in your prompt — prompt Enhance understands them too.
- **Enhance quality at the same size.** Realistic / Animation / CGI preset cards with a Strength slider clean up soft, noisy or haloed results without upscaling — plus a full upscale toolbox (AI and classic processors) with plain guidance on which is fast, which is best, and what each is good for.
- **Music for non-musicians.** Pick a recipe card (Calm piano, Egyptian pop, Game boss battle…), tap mood/tempo/vocal chips, or describe the song in one sentence and let Enhance write structured lyrics and style.
- **Sound for your videos.** Synchronized sound effects and ambience (MMAudio) or a generated soundtrack (PrismAudio), matched to your video's timing, with mix/replace, volume, preview and export.
- **A real editor, not a form.** Unified crop/resize/trim with aspect presets and frame stepping; aligned A/B comparison with wipe slider and difference overlay; masks and canvas extension; verified shareable exports.
- **Never lose work.** Queue with progress, cancel, retry and edit-settings recovery; History with search, favorites and lineage; **Load settings** reopens exactly what made a result — prompt, model, LoRAs, seed and references.
- **Honest controls.** Names say what actually happens. Model-specific settings follow WanGP's own declarations, fixed values show as readouts, and nothing is silently truncated or downloaded.

> If you already use WanGP, Studio is the same engine with the friction removed. If WanGP's main UI ever made you hunt through settings pages, Studio is the workspace you were looking for.

[Setup](#setup) · [Quick start](#quick-start) · [Pipelines](#studio-pipelines) · [Inputs](#adding-media) · [Tasks](#media-modes--tasks) · [Gallery tools](#preview--lightbox-action-bars) · [Presets](#models-and-presets) · [Shortcuts](#shortcuts) · [Troubleshooting](#troubleshooting) · [API](#api-reference) · [Tests](#running-tests) | [Roadmap](ROADMAP.md#development-tracker)

## Setup

| Edition | How to open it | Standalone path |
|---|---|---|
| Public release | In WanGP’s Plugin Manager, choose **Add from GitHub URL**, enter `https://github.com/omar92/WanGP-Studio`, enable **Studio** and restart WanGP. | `/studio` |
| Development checkout | If your checkout contains `plugins/studio/` with **Studio Dev** in [plugin_info.json](plugin_info.json), enable that plugin and restart WanGP. | `/studio-dev` |

Use the tab inside WanGP or append the matching path to your running server address. For manual installation, place the standalone plugin repository in its own folder under WanGP’s `plugins/`. Keep the two editions in separate folders. Development features can precede the public release.

Studio uses WanGP’s runtime dependencies. Individual models, LoRAs and processors may need additional files. See the [changelog](CHANGELOG.md) for version history.

## Quick start

1. Choose **Video**, **Image**, **Audio**, **Speech** or **3D**, then choose a task. You can also start with an item in **History**.
2. Add the required media. Open the model picker to check compatibility and installation status. Select a preset if you want a starting configuration.
3. Write a prompt, check the size or frame count and press **Generate**. Open **Queue** for progress and cancellation.
4. Inspect the result in **History**. Use **Download** to save it, **Load settings** to reopen its settings or **Edit** and **Enhance** / **Tools** to continue working where available.

| Goal | Start here |
|---|---|
| Change a scene, combine references, swap a character or transfer style | [Image editing](#image-editing) |
| Make an image larger | [AI Upscale](#ai-upscale) for generated detail, [Upscale & Post-Process or Crop & Resize](#preview--lightbox-action-bars) for processor-based or conventional resizing |
| Make an image cleaner at the same size | **Enhance quality ›** submenu (Preview **Enhance ▾**, Lightbox **Tools ▾**, or History right-click **Enhance ›**) with Realistic / Animation / CGI submenus and Strength slider |
| Replace part of a picture or extend its edges | [Masks and canvas extension](#masks-and-canvas-extension) |
| Animate a still, edit footage or continue a shot | [Video](#video) |
| Generate a sound, reuse a voice or create a mesh | [Audio, speech and 3D](#audio-speech-and-3d) |
| Repeat a result, change the seed or recover references | [Reuse, lineage and recovery](#reuse-lineage-and-recovery) |

## Studio Pipelines

### Editing and previewing steps

- **Editor workspace (v0.74.0)**: Switch between **Graph**, **Studio Form** (drag inputs to reorder across sections, edit labels/placeholders/help/required/conditions with live preview and **Reset defaults**), and **Run** views from the header. Sidebars are resizable and collapsible, with persistent layout/viewport preferences stored separately from the graph JSON. Use the floating bottom toolbar for zoom, fit, auto-tidy, snap-to-grid, and the optional minimap. Secondary actions (Export JSON, card density: compact/normal/expanded, sidebar toggles, fullscreen) live in the header overflow menu.
- **Wiring & layout**: Drag or click output ports to connect. Drop a wire on blank canvas to open a compatible next-node menu that auto-connects. Click a wire to disconnect, jump to source, or **Insert node on wire…**. Double-click blank canvas to search and add nodes. Shift-click or Shift-drag to multi-select/marquee, use the alignment & distribute bar, `Ctrl+C`/`Ctrl+V`/`Ctrl+D`/`Ctrl+G`, and drag named collapsible colored group frames.
- **Inspector**: Includes **Settings**, **Preview**, and **Info** tabs, sticky quick actions, collapsible sections with preserved scroll position, searchable compatible model cards (Installed/Favorites filters, Recommended badge, availability dots), compact linked-field chips, and override markers.
- **Execution drawer & viewer**: Expand **Run details** to inspect each step's state, timing, preview, and actual reuse/changed-settings reason. Double-click a step result (or click **Open viewer**) for a large viewer with zoom, video playback, before/after compare slider, **Use as fixed input**, and server-verified **Save to History** (`POST /api/pipelines/save-intermediate`, preserving sidecars and source links).
- **Autosave & publish summary**: Existing drafts autosave with conflict detection (`draft_rev` / HTTP `409` recovery banner). **Publish** opens a change & dependency summary modal before updating the live task.
- Select a processing node and choose **Run up to here**. Fill in the upstream inputs and choose **Run preview**. Results appear on the canvas, including Prompt Enhancer text. This draft action does not publish a result to History. It also works before attaching an output.
- **Force regenerate** opens a full draft run. Confirm with **Regenerate and run**. It ignores the selected node’s last result once. A selected sub-pipeline regenerates its active steps. Other nodes use normal reuse rules. Use fixed seeds for repeatable upstream inputs. Disabled steps still pass through.
- Enter the same **Group** name on several nodes. Drag one to move the group or Shift-drag to move just that card. Click the background for the group list and **Ungroup**. Groups only affect layout.
- Each completed step shows elapsed seconds, including time spent checking cached results. Expand a sub-pipeline’s step summary for progress, timings and previews. The Inspector lists child steps before execution. **Open sub-pipeline** opens its draft.
- A saved parent remembers the published child revision. After changing and republishing a child, review the parent’s wiring, choose **Use latest version** and republish the parent. Work from the deepest child outward. History recipes retain expanded run settings.
- In pipeline settings choose a **Library thumbnail** from History, or leave it on **Latest result** to use the latest successful job still in the queue records. Custom covers are omitted from exports.
- On an exposed input, set **Section** and **Help text**. **Show when enabled** links field visibility to a connected Toggle Input. Hidden fields use their defaults or the unconnected local fallback. Put the toggle on the relevant step’s **Enabled** port to skip processing as well.
- **Import JSON** saves a parent and its bundled children as separate unpublished drafts. Review model availability, reattach images, and publish the children before the parent. Imports do not enable tasks automatically. Export bundles require published children.
- API clients may supply an **until** node ID or **force** node ID to the pipeline **test** action. Published runs keep their ordinary behavior.

### Building a pipeline

Choose **Pipelines** in the top bar and start with **Generate a larger image**, **Animate a generated image**, **Restore and animate a portrait**, **Edit and enlarge an image** or a blank canvas. Each starter makes an independent editable draft. Select compatible models for unresolved steps. Ordinary **Image to Image** needs a model with image control support. **AI Edit** accepts a source image, optional ordered references up to the selected model's image limit (supporting `@Image1`, `@Image2`, ... mentions in the prompt) and a **Canvas** sizing choice (*Source size if it fits* or *Model budget*). Use the inline title field in the top bar to rename a pipeline, check the status pill (**New draft** / **Draft** / **Unpublished changes** / **Published** / **Run snapshot (copy)**), and jump straight back to editing from the Studio runner via **Edit pipeline**. Opening a Queue snapshot or History recipe labels the branch `(copy)` and provides **Edit original** when the source pipeline still exists.

1. Add nodes from the grouped library (**Inputs**, **Processing**, **Utilities**, **Outputs**, plus **My Pipelines** for published reusable sub-pipelines) by clicking or dragging. Drag a card to move it, drag the background to pan, and use the wheel, **+**, **−**, **Fit** (`F`/`0`) or **Tidy** to organize and zoom. Ports and wires are color-coded by type (`image`, `video`, `text`, `size`, `seed`, `number`, `toggle`, `media`); click an output port to preview a live dashed wire and highlight compatible inputs. Click a wire (or the **×** beside a connected input) to disconnect. Outside text fields, **Escape** cancels wiring, then deselects, then closes; **Ctrl+D** duplicates and **Delete** removes the selected node. Unreachable nodes dim with an **Unused** label. The footer displays **Ready to publish** or a clickable issue list that jumps straight to the affected node. Use Undo/Redo or Ctrl+Z / Ctrl+Y outside fields.
2. Select a card to edit its settings (**Model & Options** and **Inputs & Wiring**), including model, preset, LoRAs and model-specific fields. Use the **🎲** toggle on seed fields to switch between random (`-1`) and a fixed seed, and click `@Image1`/`@Image2` chips to insert reference mentions into **AI Edit**, **Image to Image** and **Image to Video** prompts. **Expose to Studio** creates a named image, text, choice, number/slider, toggle, size or seed input. **Create fixed value** shares a constant. Optional transform nodes accept an **Enabled** toggle port to bypass execution at run time (`Skipped`). Use **Export JSON** / **Import JSON** to share workflows safely without local file paths. Connecting overrides the local value and disconnecting restores it. Use **Combine Text** to join instructions and user text. A direct prompt link replaces the prompt.
3. Finish with one **Image Output** or **Video Output**. **Standard Upscale** uses normal spatial enlargement methods such as Lanczos, **Frame Interpolation** uses temporal upsampling methods (e.g., RIFE), **Grab Frame** extracts the first, last or percentage frame from a video as a PNG, **Prompt Enhancer** expands text prompts (cached across unchanged runs), **Add Soundtrack** attaches generated audio to videos (`replace` / `mix` / `auto`), **Outpaint** expands image or video canvases, and **Remove Background**, **Character Swap**, **Style Transfer** and **AI Upscale** expose the matching Studio editing tasks as pipeline nodes.
4. Click the background to rename the pipeline, reorder fields and preview the form. **Run draft** tests it. **Save draft** preserves edits separately from the published task. **Publish** enables the task under **My Pipelines** in the corresponding Studio task picker. Manage, duplicate, disable or delete it from the Pipelines library.
5. Open **Queue → View pipeline** to inspect a run. Cancel from Queue or the editor. **Retry from failed step** uses completed results in the same run until a newer run starts or the server restarts. **Load settings** on a result restores its saved configuration and resolved seeds.

Changing a method or connection hides results for the previous configuration. Use **Run draft** for the edited graph. Retry always uses the original run settings. Standard Upscale temporarily copies its input to an isolated work directory so WanGP can derive an output name safely. Allow temporary space for a copy of the input, especially for video.

Only the last successful result of each processing node is reusable. Keep the seed fixed to reuse unchanged steps. A new random seed, changed input or missing result can trigger fresh processing. Run one instance of a given pipeline at a time. Studio stores the library, last-result records and run snapshots under `outputs/.studio-pipelines`, fixed image copies under `studio_uploads` and intermediate media with reserved `studioPipe_` filenames outside normal History. Allow disk space for one result per processing step and final outputs.

## Workspace Layout

Studio is organized as a focused 3-column workspace (with collapsible sidebars and draggable split grips):

- **Top Bar**: Media mode tabs (**Video**, **Image**, **Audio**, **Speech**, **3D**), **Create** panel toggle, live **Queue** pill (showing active count, live percentage, and progress bar fill), **Settings** inspector toggle (with active override and LoRA count badge), **Light / Dark** theme toggle, and **?** shortcuts & tips guide.
- **Left — Composer Dock**:
  - **Task selector** (grouped by **Create**, **AI Edit**, **Canvas & Upscale**, **Edit & Extend**, and **Audio**) & dynamic **Attachment slots** (drag-and-drop from gallery cards, drag from disk onto the composer or preview stage, paste from clipboard, or click to upload; dropping media on a text-only task auto-switches to the best matching task with quick-switch toast buttons; tasks with missing required inputs display a dashed drop/paste zone).
  - **Contextual task subpanels** (appear only when relevant: *Overlap frames* for Extend, *Edit mode & Strength* for Video Edit / Image-to-Image, *Outpaint framing* for Image / Video Outpaint).
  - **Prompt** & collapsible **Negative prompt**, **✦ Enhance prompt** (with **Undo**), **History ▾** (last 20 submitted prompts, with reference restoration available after selecting the matching task), **Model picker** (with top **Recommended for this task** picks), **Generation preset** bar, universal **Size / Quality / Batch / Seed** controls (with one-click **🎲 Random seed**), and live **Computed resolution / frame readout**.
    - Missing and partially installed items show estimated remaining bytes across the Active Model Bar, Model Picker (including newly expanded collapsed families and soundtrack models), Image Editor header, Upscale & Post-Process / Audio & Voice tools dialog, Preset bar/browser, and Download confirmation dialogs through `GET /api/models/{model_type}/download-size`, `GET /api/postprocess/{kind}/{process_id}/download-size`, and `GET /api/models/{model_type}/presets/{preset_id:path}/download-size`. Estimates resolve HuggingFace `X-Linked-Size` headers, repo trees for unlisted missing folders, and remote HEAD sizes in parallel, and persist in `outputs/.studio-download-sizes.json` keyed by a SHA-256 fingerprint of the exact missing URLs so cached sizes survive restarts and invalidate automatically whenever what needs to be downloaded changes. Installed files are excluded. Offline lookups without a matching cached fingerprint or unavailable metadata leave the status alone and retry after 30 seconds.
- **Center — Preview Stage & History Strip**:
  - Live preview during generation for every media type WanGP provides frames for — image, video (frame strip or looping TinyVAE MP4 clip), and SVG post-processor previews (`Follow generation` toggle + clickable mini preview if browsing history while generating).
  - Interactive image **zoom / pan**, `100%` / `Fit`, **Focus mode** (`Space` / `Esc`), and **Details** lightbox (`Enter` on a focused History card).
  - **Compare** mode (persistent floating Compare banner, side-by-side or draggable wipe **Slider**, and quick exit).
  - Clean grouped action bars under Preview (`Extend`/`Animate`, `Edit`, `Enhance`/`Tools`, `Use in`/`Frames`, `Load settings`, `More`, `Details`, `Delete`) and inside the **Details** Lightbox (`Load prompt + seed`, `Copy prompt`, `Load settings`, `Compare with original`, `Show source`, `Delete`, `Animate`/`Extend`, `Edit`, `Tools`, `Download`).
  - Filterable **History** strip or expandable **Grid** view (`Grid` / `Strip` toggle, **Select** multi-select mode, `☆` Favorites only, server-backed search by prompt/model/filename/task across the full gallery, filter by media type, `Showing N of M` count, and **Load more** pagination), with card type icons, hover quick-actions (`☆/★` favorite, `⇔` compare, `⋮` actions menu), and right-click / long-press context menus.
- **Right — Inspector** (collapsed by default on first visit; state persisted in `localStorage`):
  - **Settings** tab: Active preset summary, **Creative LoRAs** (with per-LoRA strength sliders), and **Model settings** (core settings upfront + collapsible **Advanced settings** section that auto-expands when modified, with per-model overrides memory).
  - **Queue** shows every active job and up to eight recent finished jobs with elapsed time (persisted in `.studio-jobs.json` across restarts; interrupted active jobs are flagged clearly). Choose **View result →** on a completed job to open its output in the preview; failed or cancelled jobs — including generation batches, post-processing, video crops/trims, and exports — persist recovery snapshots in `localStorage` across page reloads and offer **Retry** or **Edit settings** (reopening the composer draft or matching tool dialog). Known seeds are reused. Random seeds can change. Memory errors can offer **Switch to 720p** or **Enable tiled upscale** on the recovered draft. Use **Cancel all** when active jobs are running, or **Clear finished** to hide completed entries for this page without deleting media.
  - **Model settings** supports search by label, key or description and **Modified only** for overrides. Installation badges are separate from task compatibility. Incompatible choices are disabled. Studio explains automatic same-mode model changes. Cancel remains available until cancellation starts. Progress can reset when the generation phase or video window changes. Reconnecting refreshes the job list and keeps updates received during the refresh.

Drag a divider to resize a panel. Double-click it to reset the width. Studio remembers panel sizes, theme, task drafts and model choices in the current browser.

## Adding media

Click an attachment button, drag a History card to the composer, drop a file from disk onto the composer or preview stage, or paste a clipboard image when no dialog is open. Drop directly on a labeled input to specify its role. Add files one at a time.

When you drop a file without targeting a slot, Studio first looks for an input on the current task. If it needs to switch tasks, it checks model capabilities.

| Input | What happens |
|---|---|
| Image | A guide, reference or frame slot takes priority. In Inpaint, a second image can supply the mask. With no matching slot, Studio opens **Animate an image** in Video, **Image to 3D** in 3D when supported, or **AI Edit** / **Edit with references**. |
| Video | Uses the guide or continuation slot. Otherwise Studio tries **Edit a video**, then **Extend a video**. |
| Audio | **Music** (lyrics or [Instrumental] plus a Music style field, duration where the model allows), **Sound effects** and **Audio variation** (source-audio strength) are separate tasks. Uses the current audio slot. Otherwise Studio selects **Voice reference**, **Audio variation** or **Audio-driven video** according to mode and support. |

After an automatic switch, hover over the notification to keep it open. Depending on the input and available tasks, choose **Edit with refs**, **Inpaint**, **AI Upscale**, **Animate**, **Ref to video**, **Extend instead** or **Edit instead** to reuse that file immediately.

### Files and reference sets

| Media | Supported extensions |
|---|---|
| Images | PNG, JPG/JPEG, WebP, BMP, AVIF |
| Video | MP4, WebM, MOV, MKV, AVI, GIF |
| Audio | MP3, WAV, OGG, FLAC, M4A, AAC |
| 3D gallery files | GLB, glTF, OBJ, PLY |

Uploads are limited to 512 MiB each. Studio checks image readability and limits uploaded images to 100 million pixels. GIFs use the video workflow. Playback and model support vary by format.

- **Previous uploads** lets you reuse an uploaded image. Click a reference thumbnail to inspect it. Replace missing inputs in their original positions to retain ordering.
- **Save set** stores ordered reference links, roles and Character Swap `who` labels in this browser. Choose **Load set** to reuse them (replacing current references). **Forget set** removes the saved list and leaves its files in place.
- **Save sheets** in Character Swap excludes the original scene, so you can use the same characters in a new scene. Keep the underlying files available.
- Changing an image guide clears a mask belonging to the old picture. Mask controls live directly on the paired guide card overlay (**Paint mask** / **Repaint**, upload, or clear).

### References and @ mentions

- **Unified tray**: `image_refs` cards, single-slot inputs (`Start Frame`, `End Frame`, `Original video`, `Source image`, `Audio`), inline `role` / `who` fields, paired masks, and the **+** add tile live in one compact scrollable grid (up to 16 references, sized for both desktop and narrow layouts).
- **Add vs. replace**: Dropping OS files or a History card directly onto a filled card replaces that card (`Replace Image N` / `Replace Original`). Dropping on the **+** tile, tray background, using multi-file picker/paste, **Previous uploads**, or History **Add as reference** appends cleanly (filling missing placeholders first). Reordering uses the `⋮⋮` drag handle or `←` / `→` (`Alt+←` / `Alt+→`), never accidental whole-card drag.
- **Pinned slots & limits**: Editor tasks pin **Original** at `@Image1` (and **Style** at `@Image2` in **Style Transfer**). Control-route (`V`) editors and single-reference models enforce 1 image; switching to a lower-limit model flags extra cards `Over limit` without deleting them. Where no per-model limit is verified, Studio shows your attached count with a 16-card Studio fallback cap.
- **Positional `@ImageN` mentions**: Mentions work automatically in every instruction-based task that accepts reference images (**AI Edit**, **Style Transfer**, **Character Swap**, **Edit with references**, **Image to image**, **Animate an image**, **Reference to video**, **Edit a video**, **Outpaint a video**, **Remake a video**, and **Audio-driven video**), whenever at least one reference image is attached and the selected model accepts references. Start/end frames, guide images, source video/audio, and masks stay unnumbered (`@Image1` always targets the first `image_refs` item). Mentions stay off in Speech, negative prompts, **Remove Background**, **Layer Decomposition**, **AI Upscale**, **Inpaint**, **Image to 3D**, **Extend a video**, and **First and last frame**. Type `@` at a word boundary to pick `@Image1`, `@Image2`, … (emails and ordinary `@` prose are unaffected). Search by number, filename, role or label. Use arrows and Enter to pick, Escape to close. A card badge inserts its token. Select a token to locate the card or use its mention count to cycle through the text. Labels such as Bag help you search. Roles can supply instructions, and Swap keeps its own person description.
- **Links and repairs**. Each card has its own identity, even for duplicate files. Reordering follows the card. Replacement keeps its links. Undo restores the previous tray and text. Removal creates an explicit broken token such as `@MissingImage2`. Remove it or insert the intended card again from the picker. A broken or unsupported link anywhere in the composition blocks submission. Unmentioned cards are allowed.
- **Instructions and preview**. Automatic instructions adapt to supported editor roles. Typing a mention switches to Custom. Preview generated instructions before inserting them alongside your description. Inserting switches off automatic additions. Expand **Submitted prompt** to see the resolved text and contributions from your description, references, preset and task. `POST /api/prompt-preview` shares generation's prompt preparation. Background removal shows its fixed text. Layer Decomposition uses its default only for empty text.
- **Sets and History**. Save, rename, update, load or delete browser-local sets. Loading checks sources and model limits and previews affected links or task changes. Swap saves sheets separately from Original. Prompt History can reuse text against current cards or restore the recorded references in the same task. Older text without verified links needs repair. **Load settings** keeps authored text, preset contribution, instruction mode, submitted text and card metadata separate.
- **Enhance with mentions**. Enhance sends your description with numbered references. Review missing, invented or ambiguous links before applying. Insert missing mentions, keep the original or apply and repair. Undo follows reordered cards and asks before discarding later edits. Check meaning yourself, especially with start/end frames or control images. Matching numbers cannot detect a reversed relationship.

## Generation settings and history

- **Enhance prompt** uses the configured WanGP enhancer and supported inputs. **Undo** restores your previous text. Expand **Negative prompt** to describe unwanted details when supported.
- **Quality** offers Fast, Balanced and High. A model, preset, task or explicit step count can take control of sampling steps and disable the selector. **Batch** creates one to four queue entries. Seed `-1` requests a random seed. A fixed seed increments by one for each additional batch item.
- If only part of a batch was accepted, check the queued entries before retrying. Some models only report progress without intermediate images.
- **Size & Length** use the same server calculation for the readout and submission. **Animate an image**, **First and last frame**, **Edit a video**, **Remake a video**, and **Extend a video** support **Match original** / **Original aspect · model budget** / **Custom aspect and size** framing, and **Edit a video**, **Remake a video**, and **Outpaint a video** default to **Match source** length. **Length** also offers **Custom…** seconds constrained by the active model's min/max/locked frame bounds. The readout warns whenever manual aspect or duration differs from the source or hits model limits. Outpainting uses the target ratio or source dimensions plus custom margins. Changing the framing of an exact restored size returns to the 720p tier. The readout flags adjustments for pixel budgets, width and height limits, and VAE alignment.
- **Strength** controls image-to-image and video edits, including restored jobs and personal presets. The inspector hides the duplicate control. Phase switch fields use model-specific labels, limits and steps. Fractional MiniMax H3 preset values retain their full precision.
- On supported video guide tasks, choose **+ Video mask** or drop an image or clip on that button. Restoring a missing mask blocks generation until you replace it or remove its chip.
- Click a history card or use the left and right arrow keys to stop following a live image or MP4. Click the floating **Live** button to resume. A clip without a poster shows a progress label. Switching to a still releases the video player. Studio combines pending preview updates for slow clients.
- Gallery metadata refreshes when the media or its adjacent JSON file changes. Search updates after a short pause. Deleting an attached gallery item updates the current task.

## Media Modes & Tasks

The task selector adapts to the catalog. The following sections cover all 28 tasks across five modes. Optional inputs depend on the chosen model.

### Video

- **Text to video**: Generate from prompt (optional audio guide if supported).
- **Animate an image**: Start frame (`image_start`), optional end frame, reference images, or audio drive.
- **First and last frame**: Interpolate motion between `image_start` and `image_end`.
- **Reference to video**: Condition video generation on one or more `image_refs`.
- **Edit a video** (*Video-to-Video / Control*): Guided video editing via `video_guide`. Exposes model-specific **Edit mode** options (e.g., *Denoise Control Video*, *In-Context Guide*, *Transfer Human Motion / Depth / Canny*) and **Strength** (`denoising_strength`), with optional image/video masks and references.
- **Outpaint a video**: Expand a video canvas using Wan2GP's native spatial outpainting (`video_guide_outpainting` / `video_guide_outpainting_ratio`) across supported models (`LTX-2.3 / 2.5`, `MiniMax H3`, `Wan VACE`; excludes `FastH3`).
  - **Target aspect mode**: Choose output aspect (`16:9`, `9:16`, `1:1`, `4:3`, `2.39:1`) and video placement anchor (`Center`, `Left`, `Right`, `Top`, `Bottom`).
  - **Custom margins mode**: Fine-tune `Top %`, `Bottom %`, `Left %`, `Right %` with `+25% all` / `+50% all` presets and a live canvas framing preview.
- **Extend a video**: Continue an existing video (`video_source`) with an optional **Overlap frames** (`keep_frames_video_source`) setting.
- **Audio-driven video**: Drive generation from an `audio_guide` (with optional start frame or references).
- **Remake a video** uses Viggle Remake. Attach the source clip and at least one painted reference frame. The task requests the original soundtrack unless you supply an audio guide.

For **Reference to video**, a start frame and audio guide are optional. **Edit a video** and **Outpaint a video** can also take a mask, ordered references and audio. **Extend a video** accepts an optional end frame and audio. For a new shot starting on or editing a specific frame, open the video’s **Frames ▾** menu in Preview (or **Edit ▾** in Lightbox / **Frames** in History) and choose **Animate current frame** / **AI Edit current frame** or **Animate last frame** / **AI Edit last frame**.

### Image editing

Start with **Text to image** for a new picture. For an existing image, choose the kind of change you want.

| Task | Input and purpose |
|---|---|
| AI Edit | Original first, optional supporting images and an instruction describing the change |
| Character Swap | Original followed by one character sheet per person |
| Style Transfer | Original followed by a style image |
| Layer Decomposition | One image to separate into layers |
| Remove Background | One image for a transparent cutout |
| Edit with references | Ordered references for a model’s reference workflow |
| Image to image | A guide image and optional references for control or restyling |
| AI Upscale | One source to regenerate at a larger size |
| Inpaint | A source and a painted or uploaded mask |
| Outpaint image | A source and a target aspect or expansion margins |

**Framing** in Edit with references, Image to image and Inpaint defaults to **Match original**. Studio preserves the source aspect, fits the model budget and rounds to supported dimensions. **Original aspect · model budget** fills the available area. **Custom aspect and size** restores manual controls. Recreated settings open in manual mode. The picker shows recommended sizes and groups native, masked and experimental editor outpainting. The outpaint preview places the original picture inside the proposed canvas. Starting from a different picture clears old attachments. Animate and Turn into 3D include task-specific input tips.

Select **Edit → AI Edit** in the preview or lightbox to start from the displayed picture. The original stays in slot 1. Use ↺ to replace it, drag subsequent references to reorder them, and click a thumbnail to inspect it. **Follow generation** opens a slider comparison against the original when the result is visible. **Load settings** uses Studio’s local source links to recover the task and ordered inputs.

- **AI Edit** accepts a change request and optional references. Assign character, style, background or object roles and use **Add reference instructions** to review the prompt. The picker groups fast, high-resolution, reference and control editors. The canvas preserves the source proportions and uses either the source size within budget or the model budget. Actual dimensions depend on native model behavior. Adjustable denoising appears for supported modes.
- **Reference limits** include the original. Studio uses model declarations and native handler limits for both the picker and generation. Ming takes one image, Krea 2 takes two, Flux USO takes a subject and up to two styles, Fibo and MOSS take four, P-H3 takes eight, and Flux 3 and Qwen Image 2.1 take ten. Studio allows up to 16 where no smaller count is declared. Original Qwen Image Edit and standard Flux Kontext stitch multiple images internally. Separate pixel and token budgets still apply.
- **Character Swap · Viggle** opens the dedicated Qwen Image 2.1 swap model. Add one 3:2 character sheet per person after the original. Use a portrait on the left and front, side and back full-body views on the right (1536×1024 recommended). The aspect warning checks shape only. Identify each person by clothing and position. **Build swap prompt** previews numbered instructions before adding them to your text. Automatic instructions track sheet changes until you switch to Custom. **Enhance swap prompt** uses WanGP’s configured prompt enhancer. **Save sheets** stores links in this browser for reuse with a different original. Defaults are six steps, CFG 1 and Viggle Turbo at about 1 MP. The adapter is licensed for non-commercial research and evaluation.
- **Quick Edit · Viggle Turbo** selects Qwen Image 2.1 base and its six-step v0.2.1 acceleration profile for general edits. Compatible Viggle and Pruna profiles appear as shortcuts with file status. Complex edits, more than three references and 2K output are unverified with Viggle Turbo.
- **Style Transfer** expects the original followed by a style image. **Layer Decomposition** routes a single image to Ming Design-Layer or Qwen Layered. Describe visible layers from front to back or leave the prompt empty. **Remove Background** uses Fibo RMBG-3.0’s native prompt and transparent PNG output. Layer Decomposition and Remove Background keep small inputs at source scale subject to model block alignment. Larger images are fitted within the model budget and 1 MP. Remove Background enables RGBA while preserving other preset options. Studio takes media inputs from the current task and ignores files stored in presets. Partial and missing models may need downloads.

- **Text to image**: Generate images from prompt.
- **Edit with references**: Multi-reference editing (`image_refs`) with reference drag-reordering, **Reference sets** (save/load sets in browser storage), and **Previous uploads** picker.
- **Image to image**: Guided `image_guide` control / restyling with model-aware **Edit mode** and, for modes that allow denoising, **Strength** (`denoising_strength`).

### AI Upscale

- **AI Upscale** opens a single-source composer. Drop an image, or choose **Enhance ▾ → AI Upscale** in Preview (or **Tools ▾ → AI Upscale** in Lightbox / **Enhance → AI Upscale** in History). The picker recommends fast reference editors and also lists other reference, denoising and experimental plain-control models. Your last compatible AI Upscale selection takes priority. **Show incompatible** reveals disabled alternatives. Installed and Favorites still filter the list. Cards estimate whether the current scale fits a single pass. Eligibility reflects model declarations, and individual editors may interpret the picture differently.
  - Select **1.5×**, **2×** (default), **3×**, **4×** or **Custom** (any finite scale above 1). Studio rounds each dimension to the model block size and displays source → target above **Generate**. Studio checks the output against the selected model’s recommended pixel area, declared width and height bounds, minimum area and fixed sizes. A 4480×4480 budget allows an equivalent pixel area in other shapes unless dimensions are restricted. Models without an explicit budget show the WanGP default. Scale alone does not trigger a warning. Studio checks individual tiles separately from the RAM needed to blend the full canvas. Generate remains available without confirmation and submits the displayed dimensions. WanGP may resize or run out of memory. The job reports any returned size change. Invalid dimensions and Pillow decoding safety limits still apply.
  - **Faithful**, **Balanced** and **Creative** change the detail instructions. When the editor exposes a plain denoising mode they also set **Strength** to 0.20, 0.30 or 0.55. Reference editors such as Fibo Edit Turbo use prompt guidance. **Framing**, **Style** and **Face** add preservation requests. They cannot guarantee identity or exact details. The prompt is optional.
  - **Render overlapping tiles** (experimental) resizes the source for conditioning, submits overlapping crops (warnings above 64 tiles or below 256 px per tile side) to the selected generation model with a shared seed, then blends the results into one RGB PNG. Tile count and dimensions appear before submission. Cancelling stops the active tile and pending work. Tiles can introduce seams, inconsistent details or color differences. Studio saves WanGP settings in a matching JSON file beside the composite PNG. Keep the pair together.
  - **Load settings** reopens new single-pass and tiled results in AI Upscale. Studio uses the local `.studio-sources` link to recover the original picture, scale, tiling, detail, preservation choices and your unexpanded prompt. The native settings provide the model, resolved seed and generation parameters. Older composites without saved settings cannot recover them retroactively.
  - During tiled generation, **Follow generation** shows the source with the current tile outlined in mint. Intermediate model previews appear inside that outline when available. Completed pieces stay visible as the next tile renders. The heading shows the tile number and overall progress. Turn following off to keep browsing with the live thumbnail. The outline is never saved in the output.
  - With **Follow generation** enabled, a visible completed result opens against the source in slider comparison. Drag the divider, choose **Side by side**, or use **Exit comparison**. **Upscale & Post-Process** remains available separately.

### Masks and canvas extension

- **Inpaint**: Interactive **Mask Painter** (`Paint mask`) supporting brush/eraser, pixel size, adjustable overlay opacity, pointer-down single-click dabs, undo (Ctrl+Z), redo (Ctrl+Y or Ctrl+Shift+Z), clear, invert, empty selection checks, mask persistence when reopening, and automatic server-side RGBA-to-grayscale normalization (`_normalize_mask_image`).
- **Outpaint image**: Expand an image canvas cleanly to your selected **Size** tier (`480p` / `720p` / `1080p`) using **Outpaint framing** (Target aspect + anchor, or Custom margins):
  - Choose **Left**, **Right**, **Top** or **Bottom** to extend that side by 50% and reset the other sides. Fine-tune the percentages in **Custom margins**. The hatched preview shows the area to generate. Size feedback includes model-specific warnings and the adjusted target.
  - The picker groups models by method. Your last compatible choice takes priority. Otherwise Studio favors installed native and masked models. Dedicated cutout, swap and layer tools are excluded.
  - **AI editor · Experimental** uses a general reference editor (including Ming Image Design and H3 Image) when native outpainting and masks are unavailable. Studio submits one blurred-border canvas, blends the fitted original back over the generated interior and softens up to 12 pixels at the join. Describe the desired surroundings. Large extensions can produce seams or inconsistent geometry. The original file stays untouched.
  - **Follow generation** shows the padded canvas when progress starts and composites incoming image previews. **Load settings** uses the final PNG, WanGP JSON and local source link to restore the source, user prompt, seed and framing.
  - **Native outpaint** uses `video_guide_outpainting` on models that support it (`Flux`, `Flux 2`, `Krea 2`, etc.).
  - **Masked outpaint** automatically builds a blurred-border padded canvas and grayscale border mask (`_build_padded_outpaint_inputs`) for inpaint-capable models (`Fibo 2.0 Dev`, `Fibo 2.0 Edit Turbo`), scaling the source image proportionally (`LANCZOS`) and capping output dimensions to the model's `resolution_budget`, `max_width`/`max_height`, and `vae_block_size`.

### Audio, speech and 3D

| Mode | Task | How to start |
|---|---|---|
| Audio | **Music** | Write lyrics or insert **[Instrumental]**. Describe genre, BPM, key and vocal style separately. |
| Audio | **Sound effects** | Describe the sound you want to generate. |
| Audio | **Audio variation** | Attach an audio guide and describe the desired variation. |
| Audio | **Create audio for video** | Attach a video of at least one second or use **Tools ▾ → Generate audio** in Preview/Lightbox (or **Enhance → Generate audio** in History). |
| Speech | **Text to speech** | Enter the words to speak and choose a speech model. |
| Speech | **Voice reference** | Attach reference audio and enter the text to speak. |
| 3D | **Image to 3D** | Supply a clear reference image or choose **Use in ▾ → Turn into 3D** in Preview/History (or **Edit ▾ → Turn into 3D** in Lightbox). |
| 3D | **Text to 3D** | Describe the object and select a text-capable 3D model. |

**Create audio for video** uses MMAudio or PrismAudio to follow the source video’s timing. Start in Audio or choose **Generate audio** from the video preview, lightbox or History menu. Choose Rain ambience, Footsteps, City street or Epic soundtrack to fill the editable prompt, or leave it blank. MMAudio also accepts a negative prompt. Studio asks before downloading missing processor files.

With an audio track, Studio defaults to **Mix** with generated volume at 35%. Change the level or choose **Replace**. A video without an audio track uses Replace. Mix uses the first original track. **Generate preview** prepares a temporary video and a separate generated audio track. **Later** keeps the preview in Queue until you save, discard, restart WanGP or the job expires. **Save new video** publishes the reviewed MP4. **Save audio only** publishes just the generated WAV at full level. Choose one per preview. The source stays unchanged. H.264 video is copied, other video is converted to H.264. The MP4 contains one AAC track. Requires FFmpeg, ffprobe and local hard-link support.

The model picker clears its search when you switch tasks. If Installed, Favorites or a search hides all compatible models, choose **Clear filters** to see them again. Music includes HeartMuLa models with a separate Keywords / Tags field.

In **Audio → Music**, open **Make a song**. Choose Calm piano, Epic trailer, Egyptian pop, Lo-fi chill, Kids happy, Wedding romantic, Game boss battle or Instrumental cinematic to replace the style. Edit it freely. Mood, tempo and vocal chips replace their own tags. Click again to remove one. Instrumental fills empty lyrics with [Instrumental]. Clear existing words yourself for a wordless track.

In **Describe it simply**, try “A happy Egyptian Arabic song about coming home to Cairo.” **Write lyrics & style** uses the Wan2GP Prompt Enhancer (enable it in Configuration) and current style hints to replace both fields. Review them before Generate. POST `/api/enhance` with `song_draft: true` on Music takes the idea in `prompt` and returns lyrics in `prompt` and style in `alt_prompt`.

Use **[Verse]**, **[Chorus]** and **[Instrumental]** to insert sections at the cursor. Music shortcuts set 30, 60, 120 or 240 seconds within the model range. Blank duration uses the preset or model default. DramaBox accepts zero for automatic timing and half-second increments. A maximum duration can end early.

Select a source mode to reveal the required recordings. Switching modes removes unused inputs. ACE-Step cover uses the original lyrics and source audio. Timbre transfer uses the second recording, alone or alongside the cover. Stable Audio **Edit Noise Level** changes more at higher values. Set inpaint start and end in Advanced settings, or enter a continuation total longer than the source. ACE Music Flash and YuE2 expose planning choices and accept a UTF-8 **.abc** score (up to 1 MB) in score modes. Choose **Audio variation** for YuE2 Hum.

**Speech model selection.** Text to speech starts without a recording. Choose Voice reference for reference-only models such as IndexTTS and Qwen3 Base. For MiniMax H3 speech, write `Speaker 1: [English] Welcome to the studio.` Plain descriptions can generate music or sound effects. MiniMax H3 needs at least two seconds per recording. Its frame alignment can change the actual length. Load settings retains your requested duration locally and aligns older durations to the input slider. Transcription engines are excluded from generation. In History, **Use as audio reference** fills an available recording slot or switches to a compatible task.

**Model settings.** Studio follows WanGP sampling limits, including model-specific temperature bounds. Fish Drama3 exposes Top P. For H3, Advanced settings offers Spectrum or First Block Cache step skipping. Choose the warmup percentage and, for First Block Cache, a threshold. Skipping steps may reduce quality. Stable Audio inpaint times appear only in Inpaint mode. ACE Music and YuE2 require a score only in ABC input modes. Score export choices retain their numeric values. Load settings uses local source links for sampling and guidance overrides omitted by native metadata. Older or moved files may lack those values. See the [Audio and Speech audit](AUDIO-AUDIT.md).

For speech, keep the words separate from the voice description or delivery instruction. Choose a speaker or language where available. VoiceDesign requires a description. DramaBox and Scenema can use up to three ordered speakers. DramaBox **Remove Unexpected Words** is independent of speaker count.

**Settings** shows steps and guidance where available, including fixed values. Advanced settings can include LM or audio guidance, rescale, temperature, Top K, Top P and sentence pauses. Clear the negative prompt to suppress it or choose **Reset negative prompt** to restore the preset or model value. Personal presets store audio mode and duration with settings and secondary text with prompts. **Load settings** restores recording roles and source choices.

For API clients, `POST /api/generate` accepts `model_mode`, `alt_prompt`, `audio_prompt_type`, `audio_duration` and `audio_scale`. Use the catalog’s `audio_controls` for source codes and required attachment keys (`audio_guide`, `audio_guide2`, `audio_guide3`, `custom_guide`). Append the independent option flag when enabled. Omit `negative_prompt` to inherit or send an empty string to clear it.

Play supported audio and speech results in the preview. For 3D outputs (`.glb`/`.ply`), Studio pairs WanGP's `<stem>.png` preview thumbnail and `<stem>_cameras.json` sidecars cleanly (moving and restoring them together on Delete/Undo), shows mesh/splat geometry stats in Preview and Details, and provides angle view buttons (`Front`, `3/4`, `Left`, `Right`, `Back`, `Top`) alongside a `Download` link.

---

## Preview & Lightbox Action Bars

Quick workflows are grouped under consistent action bars in both the main Preview Stage and the Lightbox:

- **For Videos** — `[ Extend ]  [ Edit ▾ ]  [ Tools ▾ ]  [ Frames ▾ ]  [ Load settings ]  [ More ▾ ]  [ Details ]  |  [ 🗑 ]`:
  - **Extend**: Sends video straight to `Extend a video`.
  - **Edit ▾**: *Edit / Restyle video*, *Remake a video*, *Outpaint canvas*, *Crop, resize & trim*, *Trim here & Extend*.
  - **Tools ▾**: *Upscale resolution* (grouped upscaler cards with output-quality stars, speed tags, best-for guidance, and Installed/Download-needed badges), *Generate audio*, *Voice & Audio tools…* (native voice replacement & external soundtrack remux), *Interpolate frames*.
- **Audio** — Preview, Lightbox, and History menus expose **Audio tools…** for native audio post-processing (such as removing vocals or background noise), **Use as audio ref** / **Use as audio reference** to attach directly into compatible audio/speech/video slots, and **Load with new seed**.
  - **Frames ▾**: *Choose frame…*, *Animate current frame* / *AI Edit current frame* / *Save frame as PNG* (extracts the exact frame at the player's current timestamp), *Animate last frame* / *AI Edit last frame* (decodes the true terminal frame via FFmpeg). (In Lightbox, frame extraction actions, *Trim here & Extend*, and *Crop, resize & trim* all live inside **Edit ▾**.)
  - **More ▾**: Unified *Load with new seed* across all media types (images, videos, audio, and 3D), *Load prompt + seed*, *Copy prompt*, *Compare with another…*, *Compare with original*, *Show source*, and *Export copy…* (in Lightbox, *Load with new seed* and *Export copy…* live inside **Tools ▾** for images/videos, or top-level **Load with new seed** for audio/3D).
- **Images & History Card Menu** — Use **Animate** to send a picture to video. **Edit → Crop & Resize** opens the [shared editor](#crop-resize--trim). In the Lightbox, **Edit ▾** also includes **Add as reference**, and **Tools ▾** includes the cascading **Enhance quality ›** submenu, Crop & Resize, Upscale & Post-Process, and AI Upscale. Right-clicking any History card exposes the same capability-checked editors (*AI Edit*, *Edit with references*, *Character Swap*, *Quick Edit (Viggle Turbo)*, *Style Transfer*, *Inpaint*, *Outpaint canvas*, *Image to image / Control*, *Remove Background*, *Layer Decomposition*, *Enhance quality ›*, *AI Upscale*), video/audio actions, and `Load`/`Compare` tools.
  - **Enhance quality ›** cleans an image at the same size (it does not enlarge) directly from cascading submenus — no separate dialog window. Hover or click **Enhance quality ›** → **Realistic ›** (*Faithful & fast*, *Cleanest*, *Realistic texture*, *Realistic texture (Fibo)*), **Animation ›** (*Clean animation*), or **CGI ›** (*Clean render*), adjust **Strength** right inside the submenu, and click a method to run. Prompts and model internals stay hidden, missing downloads are badged, and the result is a new History item linked to its source for Compare and **Load settings**.
- For images, **Upscale & Post-Process** supports search, **Installed only**, remembers your last-used processor and parameters per media kind, and reports catalog load failures separately from empty processor lists. Image and video spatial multipliers default to 2× when available and no native default is specified. The displayed dimensions are estimates. **Download & run** indicates missing checkpoints. **Load settings** on a postprocessed output reopens the dialog with the recorded processor and parameters. Follow generation compares completed image/video edits, outpaints (native, masked, and editor), crops, extends, and processor results against their source.
- **Video** — Open **Tools ▾** in Preview or Lightbox, or right-click a History card (**Enhance**). **Upscale resolution** offers spatial processors, including a separate Face refinement group. **Interpolate frames** creates intermediate frames for smoother motion at the same playback speed. Complex motion can warp. Run one tool or enable the other in the same job.
  - Check the estimates before running. Resolution, FPS, frame count and duration can vary with alignment, timing and endpoint handling. Preview and the **Details** Lightbox show available output dimensions, frame rate, duration, video codec, first audio codec or absence of audio, and file size. **Hide known downloads** keeps processors with **Unknown** installation status visible. Video tools remember their last submitted options independently. Load settings uses the saved processor’s catalog type.
### Reuse, lineage and recovery

| Action | What it does |
|---|---|
| **Download** | Downloads the selected file from the preview, lightbox, or card context menu (with unified naming everywhere). Keep the original output and its metadata if you want to recreate it later. |
| **Load prompt + seed** | Available in Preview (`More ▾ → Load prompt + seed`), Lightbox (`Load prompt + seed`), and History (`Load → Load prompt + seed`): loads saved prompt text, negative prompt and seed without changing your current task or attachments (unlike **Load settings** or **Load with new seed**). |
| **Load settings** | Restores the full task, model settings, prompts, seed, resolution, LoRAs, exact video frame count, edit/outpaint settings, and linked inputs — or reopens the matching processor dialog with the saved processor and parameters for postprocessed results. |
| **Load with new seed** | Available in Preview (`More ▾ → Load with new seed`) for all media types, Lightbox (`Tools ▾ → Load with new seed` for image/video, or top-level **Load with new seed** for audio/3D), and History (`Load → Load with new seed`): reopens model settings with a random seed (`-1`). |
| **Compare with original** | Inside **More ▾** (`Compare & Source`) in Preview, top-level in Lightbox, and inside **Compare** in the card context menu; disabled when no `.studio-sources` link exists or the original file is missing; opens Slider / Side-by-side comparison directly against the recorded source. |
| **Show source** | Inside **More ▾** (`Compare & Source`) in Preview, top-level in Lightbox, and inside **Compare** in the card context menu; selects the recorded parent item in History/Lightbox, previews uploaded source files in a modal, or explains clearly when the source file was deleted or unlinked. |
| **Compare** | Open **More ▾ → Compare with another…** in Preview, then pick another History item (or click **Compare** in Lightbox / `⇔` on a card / **Compare with another…** in the card menu). Two images support **Slider** and **Side by side** with shared zoom and pan; two videos support **Slider** and **Side by side** with live synced play/pause, timeline scrubbing, drift correction, playback speed, and a shared transport bar. Completed edits, outpaints, crops, extends, and upscales auto-compare when following generation. Use **Exit** to return. |
| **Delete** / **Bulk Delete** | Immediately moves one or multiple selected outputs and associated JSON and Studio source links into `.studio-trash` in the output folder, with a single one-click **Undo** toast restoring everything deleted together. |

In the Lightbox, use **‹** / **›** (or `←` / `→` keys), **☆/★**, **Compare**, and **Download** from the unified header/action bars; Lightbox details display **Task**, **Source**, **Model**, **Dimensions**, **Duration**, **FPS**, **Frames**, **File size**, **Date**, **Seed**, and **Prompt** directly from the cached gallery payload. In **History**, click **Select** (or `Shift`/`Ctrl`-click cards) to **Favorite**, pass multiple images to **Edit with refs**, **Download**, or batch **Delete** with one Undo.

Studio reads WanGP metadata embedded in the media or stored in a matching JSON sidecar. Local `.studio-sources` links connect results to original inputs. Moving just the output to another installation can break those links. Crops, uploads and older composites may have no generation settings. You can still send a picture to **AI Edit**.

## Models and presets

Open the model picker to search by name, family or speciality. **Installed** and **Favorites** narrow the list. **Show incompatible** exposes disabled models and the reason they cannot use the current inputs. A model can support the task and still need a download. Adding an input can change which model Studio selects.

Open **Generation preset** to inspect a preset before applying it. Use **Refresh** to reload the list and **Compare** to check differences. **Duplicate** starts a copy. Personal presets also support **Edit**, **Export** and **Delete**. Importing JSON does not install missing models, LoRAs or reference files.

### Settings and overrides

1. **Tier 1 (Universal Controls)**: Media type, task, attachments, prompt, aspect/outpaint framing, size tier (`480p`/`720p`/`1080p`), duration, quality preset (`Fast`/`Balanced`/`High`), batch size (`1×`–`4×`), seed.
2. **Tier 2 (Presets & Creative LoRAs)**:
   - Full **Generation Presets** browser (`Accelerators`, `Built-in presets`, `WanGP user settings`, `My presets`, `Favorites`, `Recent`, `Changed`), search, comparison diff view, and JSON import/export.
   - **Preset prompts** appear in editable boxes below your prompt. Use × to omit the text or Restore to bring it back. Generation appends the preset text once, including for supported negative prompts. Enhance edits your own text.
   - **Preset LoRAs** have purple accents and sit in the same LoRA section as your additions, each LoRA its own row labelled `Preset` or `Custom`. Adjust the slider or numeric strength, remove with ×, or restore the original. For schedules the control scales every phase together. Removing an accelerator may require more sampling steps. Missing LoRAs can be removed before submitting. Blue cards are your additions.
   - **Overrides** show changes to included settings. Use individual resets, View changes or Reset all. Studio remembers unsaved adjustments per model and preset in this browser. Reset all keeps your main prompt.
   - **Update preset** edits a personal preset or saves a personal override of a native preset. **Create new version** suggests a separate name. Choose which settings, LoRAs, prompts, references, size, duration and seed to include. Personal presets remain linked to their base and use browser storage. Export JSON to move them to another browser. WanGP files stay unchanged.
   - The model catalog includes preset prompt text in `prompts`. Generation and enhancement accept `preset_lora_edits` with a zero-based `index`, matching local `file` and either `removed: true` or a numeric `strength` from -5 to 5. The generation client sends the combined prompt.
   - **Creative LoRAs** can be added to presets with grouped weights. Studio keeps the preset's LoRAs, their strength schedules and the `|` separator, then appends your selections to the creative group. For example, adding a LoRA at strength `0.4` changes `0.5,0|` to `0.5,0|0.4` for the job. The original preset stays unchanged. Adding a LoRA that is already part of the preset (marked `(preset)` in the dropdown) overrides that preset entry in place, keeping its strength, instead of duplicating it. Studio filters out non-setting directives such as `merge_loras`.
3. **Tier 3 (Model Settings)**: Curated model fields and dynamic `custom_settings` persisted per model/preset in `localStorage`.
4. **Fast-Model Preference**: When auto-selecting a model for any task (`pickDefaultModel()`), Studio scores compatible installed models and prefers accelerated/fast variants (e.g., `Fibo 2.0 Edit Turbo`, `LTX-2.5 Distilled`) ahead of slower base models unless you explicitly chose another model for that task.

---

### Lip Reading (Studio dialog & command line)

Estimate speech from **lip motion only** (English via Auto-AVSR), **Audio with face tracking** (Whisper transcription with speaker face/mouth tracking), or **Audio only** (multilingual Whisper including Arabic and Auto-detect) on any Studio video or local video upload:

- **Open in Studio**: Open a gallery video → **Tools ▾ → Lip Reading…** in Preview or Lightbox, or choose **Enhance → Lip Reading…** in the video History card context menu (you can also switch to an uploaded local clip inside the dialog).
- **Recognition mode**. Choose **Lip motion** for English visual estimates. **Audio only** and **Audio + tracking** use Whisper and both transcribe the whole soundtrack, including other speakers. Face tracking adds a visual overlay and movement warnings. It cannot separate voices or change the recognized words. Audio languages include Auto-detect, English, Arabic, French, Spanish, German, Chinese and Japanese.
- **Timeline**. Drag in either direction across the upper lane to select 0.52–600 seconds. Drag either handle or type exact **Start** and **End** times in seconds. A focused handle moves by 40 ms with the arrow keys or one second with Shift + arrow. Home and End move it to its limits. Click to seek and use **Set in** or **Set out** to mark the playhead. Use **− / + / Fit** (or `Ctrl + Wheel`) to zoom `1×–20×` and scroll horizontally across long timelines while keeping waveform, ruler, playhead, selection, and subtitle blocks aligned.
- **Speakers & safe reanalysis**. Manage one or multiple named speakers (`+ Speaker`, **Manage ▾**) with distinct colors, per-speaker face anchors, lane visibility toggles, dub-mute toggles, and cue counts. Removing a speaker prompts to reassign cues, move them to **Unassigned**, or delete them (never silently deleting dialogue). Reanalysis binds each job to its target speaker and replaces only overlapping cues for that speaker, preserving other speakers, outside intervals, boundary tails, and skipped sections. **Analyze all** runs sequentially per speaker in **Lip motion** mode (cancellable while preserving completed speakers) and runs Whisper **once** in **Audio only** (results go to **Unassigned** for manual assignment) or **Audio + tracking**. Manual re-anchoring is needed across scene cuts; face tracking never isolates voices in audio modes.
- **Interactive Subtitle Lanes & Editing**. Recognition chunks are automatically segmented into natural sentences or short phrases (0.7–6 s, ≤42 chars/line × 2 lines target) using Whisper word timestamps (`Timed`), visual mouth-movement/pause evidence (`Est. visual`), audio pauses (`Est. audio`), or proportional text-length fallback (`Est. prop.`). Single-speaker projects keep one compact timeline row; multi-speaker or unassigned drafts expand into collapsible sticky-labeled color lanes (`lipTimeline.js`) allowing cross-speaker overlaps while preventing same-speaker overlaps. Click a block or row to sync selection, double-click or press `Enter` to replay, drag to move or trim within the lane, nudge with `ArrowLeft`/`ArrowRight` (`Shift` 500 ms, `Alt` end trim) keeping focus, and edit manual timestamps transactionally (`Enter`/blur commits chronologically while `Escape`/invalid overlap restores `words` and timing badges). Filter rows (**All speakers**, **Active speaker**, **Unassigned**), reassign cue speakers inline, **Split** (`S`) keeping speaker ownership, **Merge ↑/↓** adjacent cues of the same speaker, **+ Cue** inside the active speaker's lane, and **Undo/Redo** speaker and subtitle snapshots together.
- **Play range** previews the selection. **Reset** returns to the first 600 seconds or the entire video if shorter. Moving the handles leaves existing subtitle times unchanged. Toggle **CC** to show stacked speaker-colored captions (and **Names** to toggle `Speaker:` prefixes when multiple speakers exist), plus speaker-colored face tracking boxes when valid tracking exists for an interval.
- **Analyze range** runs recognition on the selected interval for the active speaker (or **Unassigned** in Audio only). For a single speaker, leave **Automatic · one face** selected. Otherwise pause on a clear frame, click **Select face** and choose a detection or draw a box in that speaker's color. Use **+ Add range** for another interval.
- **Full video & automatic shot recovery**. Uses the video track duration when audio runs longer. When **Automatic · one face** encounters `>= 3`-frame multi-face shots or missing faces, **Audio + tracking** keeps Whisper transcribing the full soundtrack while pausing the visual overlay on those intervals, and **Lip motion** automatically splits around problematic shots to decode each clean `>= 520 ms` single-face span (listing skipped intervals, and failing only if no readable single-face span exists). A manually selected speaker likewise decodes the visible intervals before a scene cut or face disappearance (or pauses tracking in **Audio + tracking**) without switching to another person; select a new frame/anchor in later scenes to continue lip-reading that speaker there.
- **Long selections** over 16 seconds reuse the model across cues. Studio looks for quiet audio or low mouth movement near each boundary. When a pause is unavailable, the decoder sees up to 240 ms of context on either side and removes exact matching multi-word overlaps. Subtitle times remain separate. Review cuts for missed words, duplicated text and repetition. Completely silent audio chunks may be omitted.
- **Model downloads** require confirmation. Studio reuses the local Whisper weights when available, checks the processor files and reports incomplete setup. Close and reopen the same video in this tab to reconnect during a download. After reconnecting, click Analyze again once setup finishes.
- **Dubbing timing**. Multi-voice dubbing uses one installed Speech (TTS) model with per-speaker voice references (checked against `capabilities.audio_drive`, with missing/expired references flagged clearly and never silently replaced) and per-speaker mute exclusions. Each cue synthesizes isolated from other speakers' voices, mixes overlapping dialogue with `ffmpeg` (`amix` + `alimiter`) into one combined History MP4 (up to `600` active timed subtitles, single-speaker requests remain compatible), optionally embeds speaker-prefixed `mov_text` SRT subtitles, accelerates up to 1.25×, and fades/trims overlong lines while reporting them in the queue.
- **Transcript**, **Preview** and **Export**. Under **Export**, choose **Include names**, scope (**All speakers**, **Active speaker**, **Unassigned**), **Copy text**, **Export TXT**, **Export SRT**, **Export JSON** (without exposing local file paths), or **Send to Speech**. In the transcript, preview the midpoint aligned mouth crop, replay individual cues, or pick from alternative beam hypotheses when available. Drafts (including speakers, anchors, cue ownership, visibility/mute state, and legacy single-speaker migration) persist per tab in `sessionStorage` with compact fallback storage if track curves exceed quota.
- **Setup**: Checks per-mode readiness via `GET /api/video/lipread/status` without modifying server imports. Restart WanGP (and reload Studio) after updating Studio routes or frontend assets.

#### Lip reading experiment (command line)

Estimate English speech from **one clearly visible person** in a short local clip. From the Studio plugin folder in PowerShell, run the first command once on a fresh installation.

```powershell
..\..\env\Scripts\python.exe lipread.py --setup
..\..\env\Scripts\python.exe lipread.py "E:\Videos\speaker.mp4"
```

The Windows prototype uses the WanGP Python 3.11 environment with PyTorch, OpenCV, NumPy and scikit-image, plus Git, curl.exe and FFmpeg on PATH. Setup downloads [Auto-AVSR](https://github.com/mpc001/auto_avsr), a [SHA-256 checked 1 GB English checkpoint](https://huggingface.co/PLB/vsr_trlrs2lrs3vox2avsp_base), MediaPipe and protobuf into the ignored `.lipread/` folder. Check upstream weight and dataset terms before redistribution. No Studio restart required.

Pass one or more clips lasting 0.52–16 seconds each. FFmpeg extracts only video at 25 fps. Face tracking stabilizes mouth crops, then the visual model runs locally on CUDA or CPU. Processing stops on the first unsupported clip. The motion check can reject subtle speech and cannot distinguish all non-speech movements. Keep one speaker in view without cuts.

If the tracker sees two faces for one or two frames, the tool interpolates landmarks from nearby frames. Three consecutive frames with multiple faces stop analysis and report where to check. At least 80% of frames need a single face.

Each JSON line gives an **estimated transcript**, duration, processing time excluding startup, peak PyTorch CUDA allocation and the fraction of frames with one detected face. Face coverage does not measure accuracy. Review every result, especially names, numbers and similar mouth shapes. The experiment has no gallery controls or subtitle export.

### Video details

In the **Details** Lightbox, expand **Video and audio streams** for display size, exact average frame rate, color information and audio tracks. Studio uses ffprobe on demand and caches results by file revision. Warnings flag odd dimensions, HDR and multiple audio tracks. Basic preview information remains available without ffprobe.

### Choose frame

In a video’s **Frames ▾** menu in Preview, **Edit ▾** in Lightbox, or **Frames** in the History card menu, choose **Choose frame…**. Scrub, click a thumbnail, jump to First or Last, or step with the left and right arrows. Speed, volume and loop affect playback only. Save a PNG in History, download it, or send the selected frame to a compatible task. The picker indexes up to 20,000 video packets using presentation timestamps. Clips without playable streams or timestamps may require conversion.

### Crop, resize & trim

Open **Edit → Crop, resize & trim** for video or **Edit → Crop & Resize** for an image. Both are also available from History. On narrow screens use the Crop, Resize and Transform tabs below the preview. The footer shows the final dimensions and stays visible while settings scroll.

- Drag the selection or any corner or edge. Pick Free, Original, a preset or Custom. **Exact crop in pixels** uses the displayed orientation. Rotate in quarter turns or flip horizontally or vertically. **Preview** hides guides and shows the output framing, including stretching.
- Scroll to zoom, click the percentage for actual pixels, hold Space and drag to pan, or choose **Fit**. With the canvas focused, Alt + arrows move the selection (Shift for ten pixels). Use **Grid** to toggle guides. Undo and redo with Ctrl/Cmd+Z and Ctrl/Cmd+Y or Ctrl/Cmd+Shift+Z.
- Type an output dimension or choose 50%, 100% or 2× of the current crop. The chain links dimensions. Unlock it to stretch. A manually entered dimension survives crop changes. Video presets set the short edge from 480p through 4K and round dimensions to even pixels. Reset crop, size or trim separately, or **Reset all**.
- **Save copy** writes a separate Lanczos-resized PNG for images. The adjacent arrow can continue to AI Edit, Animate or Upscale. Video destinations include Edit, Extend, Outpaint, Upscale and Interpolate when supported.

For video, click or drag in the filmstrip to seek. Drag either handle, drag the blue top edge to move the selection, or enter seconds in the In and Out fields. Use **I** and **O** to set endpoints, Left/Right to step (Shift for ten frames), and Space with the canvas focused to play or pause. Frame stepping uses presentation timestamps when available, otherwise average frame rate. Toggle Loop, Keep audio, or timeline zoom (1×–8×). A waveform appears for browser-decodable audio in clips up to 120 seconds and 24 MiB.

**Save copy** queues a separate H.264 MP4 with optional AAC audio. Use the adjacent menu to continue into a task after saving. **Load settings** reopens the saved crop for video and new PNG copies if the original is unchanged. Keep the local `.studio-sources` link. Older PNG copies may only link to their source. Requires ffprobe, FFmpeg with libx264 and a volume supporting hard links. HDR conversion is blocked. The maximum selected length is ten minutes.

### Enhance picture and motion together

Enable **Also interpolate frames** or **Also upscale resolution** to add the other tool to one native job. Each tool remembers its submitted settings. Face refinement stays separate. If a combination is unsupported, uncheck the second tool and use two passes. `POST /api/postprocess` accepts an optional `secondary` object with `process_id` and `parameters` for videos.

### Inspect two images or videos

Choose **Compare with original** or pin an item with **Compare with another** and pick a second History item of the same type. Scroll over either pane to zoom around the pointer, drag to pan, and double-click or use **Fit** to reset. **Slider** and **Side by side** keep the current view. Drag the white handle or focus it and use arrow keys. **Swap** exchanges positions while A and B retain their identities and audio. Hold **Space** with the preview focused to swap temporarily while paused. The fullscreen button expands the comparison. Press Escape to leave fullscreen.

Open **Inspect** for the following controls.

- **Auto** places a crop inside the original canvas, reversing resize, rotation and flip for comparison. For image outpaints it places the original inside the expanded canvas. The checkerboard marks uncovered space. The initial divider targets the shared area. Studio reads the direct source link in either order, with placement in gallery `lineage.alignment`. New image outpaints store the fitted or native guide rectangle in local source metadata. Older editor outputs can recover placement from saved margins. Missing or invalid geometry falls back to independent fitting. This aligns the canvas and cannot correct changes to scene content made by a model.
- **Fit independently** fills each pane as far as its aspect allows. **Aligned** uses recorded geometry or stretches both to B framing. **Overlap only** fits and clips to the saved shared rectangle. **Manual** starts with separate movement. Turn **Link pan and zoom** back on to keep your adjustments while moving both views.
- **Difference overlay** shows absolute color differences, with black for matching pixels. **Magnifying lens** enlarges the area under the pointer 3 times. Turn either off in **Inspect**. Selecting a new pair resets these tools.

### Compare video timing

A and B show dimensions and FPS. **Audio B** cycles through muted, A and B. **Time** matches elapsed seconds and compensates for recorded direct trim offsets. Toggle **Relative** to compare progress through different lengths. This aligns progress, not scene content. **Loop** repeats the shared segment. **Fit** resets the view. Click the zoom percentage for 2x, 4x and reset. Previous and next frame pause both clips and move by one nominal B frame using the current timing mode. These buttons require a known B frame rate. Variable-rate clips can land between frames. Different aspect ratios default to side by side. Select **Manual** or **Aligned** to enable the slider for those clips.

### Export a shareable copy

Use **More ▾ → Export copy…** in Preview, **Tools ▾ → Export copy…** in Lightbox, or **Export copy…** in the History card menu. Compatible, High quality and Smaller MP4 use H.264. Advanced allows CRF 12–35. Silent MP4 drops audio. Animated GIF takes the first 15 seconds at 12 fps and up to 640 pixels wide. Audio only extracts the first soundtrack to WAV. Availability depends on input tracks, HDR and installed encoders. Download original keeps the original file bytes.

## Shortcuts

| Key or gesture | Action |
|---|---|
| `?` outside inputs and open dialogs | Open **Shortcuts & Tips** |
| Ctrl or Cmd + Enter in the main prompt | Generate |
| Paste a clipboard image with no dialog open | Attach it or switch to a supported task |
| `Alt + Left / Right` on a reference card | Reorder reference image |
| Left / Right arrow outside input and playback controls | Browse the filtered History list (ignored inside action menus, reference cards, listboxes, and open dialogs) |
| Up / Down / Home / End in open action or card menus | Navigate menu items (plus Left / Right on submenus); `Esc` closes and returns focus to the menu button |
| Up / Down / Home / End in Post-Process cards | Switch selected processor card with keyboard focus |
| Left / Right arrow in Lightbox or Choose frame | Previous / next History item (Lightbox) or step frame (Choose frame) |
| Enter or Space on a focused History card | Open the **Details** lightbox |
| Space outside controls | Toggle focus mode (or hold while paused in Compare to blink-swap A and B) |
| Esc | Leave focus mode or dismiss an active menu or dialog |
| Mouse wheel over History | Scroll the strip horizontally |
| Mouse wheel over an image / drag | Zoom / pan |
| Mouse wheel / `Space + drag` / `+` `-` `Fit` in Mask Painter | Zoom (`100%`–`600%`) and pan while painting masks with a live scaled brush cursor |
| Double-click the image preview | Fit the image |
| Double-click a panel divider | Reset its size |
| Ctrl or Cmd + Z in Mask Painter or Crop editor | Undo a stroke / edit |
| Ctrl/Cmd + Y or Ctrl/Cmd + Shift + Z in Mask Painter or Crop editor | Redo a stroke / edit |
| `I` / `O` and Left / Right (`Shift` for 10 frames) in Crop, resize & trim | Set In/Out trim endpoints and step frames (`Space` plays/pauses) |
| `Alt + Arrows` (`Shift` for 10 px) on focused Crop canvas | Nudge crop selection |

## Troubleshooting

| Symptom | What to check |
|---|---|
| A task or model is missing | Check the media tab, required inputs, filters and **Show incompatible**. Clear a search or remove an optional input to see whether it was restricting the list. |
| Generate is disabled | Read the message by the composer. Check required slots, missing masks or references, model availability, prompt requirements and preset dependencies. |
| Output dimensions changed | Compare the source, requested size and computed readout. Model budgets, fixed sizes, alignment and native resizing can affect the result. AI Upscale warnings allow you to proceed but cannot guarantee enough memory. |
| Live previews are hidden | Turn on **Follow generation** or click **Live**. Check **Queue** if the model has not provided a preview. |
| A result cannot be recreated | Check the matching settings JSON or embedded metadata, the model and the original files. Reattach missing sources where possible. |
| Personal presets or favorites disappeared | Check the browser profile and server address. Browser storage holds personal presets, drafts, saved sets and stars. Export important presets before clearing site data. |

## Architecture & File Map

| File | Purpose |
|---|---|
| [`__init__.py`](__init__.py) | Package marker for `plugins.studio` imports |
| [`pipelines.py`](pipelines.py) | Graph validation, saved drafts, publication, sequential execution, retry and reuse |
| [`web/js/pipelines.js`](web/js/pipelines.js) and [`web/css/pipelines.css`](web/css/pipelines.css) | Pipeline library, graph canvas, Inspector, generated task forms and run status |
| [`lipread.py`](lipread.py) | Optional standalone English visual speech experiment, worker CLI, and local setup |
| [`lipread_tracking.py`](lipread_tracking.py) | Isolated MediaPipe face detection, manual speaker tracking, and Auto-AVSR worker runner |
| [`lipread_jobs.py`](lipread_jobs.py) | Bounded in-memory text-only lip-reading job registry, subprocess worker lifecycle, and readiness checks |
| [`lipread_segment.py`](lipread_segment.py) | Deterministic post-recognition subtitle segmentation (Whisper word timestamps, visual/audio pauses, proportional fallback, invariants) |
| [`lipread_dub.py`](lipread_dub.py) | Timed TTS audio alignment (`atempo`, `adelay`, `amix`), SRT formatting, and MP4 dubbing/subtitle muxing |
| [`plugin.py`](plugin.py) | Plugin registration, standalone route and embedded Gradio tab |
| [`plugin_info.json`](plugin_info.json) | Plugin metadata & current Studio version |
| [`api.py`](api.py) | FastAPI routes, Pydantic request schemas, WebSocket `/api/events` |
| [`outpaint.py`](outpaint.py) | Canvas placement, experimental reference jobs, preview and final image blending |
| [`enhance.py`](enhance.py) | Enhance quality preset definitions, generic prompts, processor matching and strength blending |
| [`upscale.py`](upscale.py) | Cancellable native tile jobs, overlap planning, blending and temporary file cleanup |
| [`soundtrack.py`](soundtrack.py) | Native soundtrack staging, local mix, video and audio preview, and publication |
| [`video.py`](video.py) | Stream inspection, encoder checks and verified temporary renders |
| [`download_size.py`](download_size.py) | Missing model files and cached HEAD size estimates |
| [`service.py`](service.py) | Catalog/capability discovery, settings resolution, mask/outpaint/crop/frame helpers, generation queue, trash/restore |
| [`web/index.html`](web/index.html) | Workspace shell, composer panels, preview/lightbox bars, Model Picker, Presets, Mask Painter, Upscale/Post-Process, Crop/Trim, Frame Picker, Soundtrack Review, Export, Shortcuts and modal dialogs |
| [`web/js/app.js`](web/js/app.js) | Client state, draft persistence, task compatibility, live framing previews, cropper, mask painter |
| [`web/js/lipread.js`](web/js/lipread.js) | Lip Reading dialog state, speaker selection/management, safe reanalysis, cue editing, dubbing dialog, and TXT/SRT/JSON export |
| [`web/js/lipSpeakers.js`](web/js/lipSpeakers.js) | Multi-speaker state helpers, legacy draft migration, face anchor storage, and formatted TXT/SRT/JSON speaker exports |
| [`web/js/lipTimeline.js`](web/js/lipTimeline.js) | Waveform, range handles, zoom/scroll, playhead, simultaneous captions, and collapsible multi-speaker subtitle lanes |
| [`web/css/studio.css`](web/css/studio.css) | Responsive light/dark studio styling |
| [`AUDIO-AUDIT.md`](AUDIO-AUDIT.md) | Phase 0 model coverage, checks and limitations |
| [`tests/test_studio.py`](tests/test_studio.py) | Unit and API regression suite |
| [`tests/test_studio_ui.py`](tests/test_studio_ui.py) | Optional browser checks against an isolated Studio server and simulated model session |
| [`AGENTS.md`](AGENTS.md) (development checkout) | Contributor guidance on model compatibility, documentation, testing and Git scope |
| [`ROADMAP.md`](ROADMAP.md) | Development tracker, user workflows and acceptance checks for each phase |
| [`README.md`](README.md) / [`CHANGELOG.md`](CHANGELOG.md) | User/developer documentation and commit-by-commit version notes |
| [`tools/publish-studio.ps1`](tools/publish-studio.ps1) | Syncs `plugins/studio` (dev) to the public `WanGP-Studio` clone for release |
| [`LICENSE.txt`](LICENSE.txt) / [`screenshot.png`](screenshot.png) | WanGP Community License 2.0 and workspace preview screenshot |

## API reference

**GET api/pipelines** lists local drafts and published copies. **POST api/pipelines** accepts JSON with an `action`. Use `save`, `publish` or `test` with a graph, `discard_draft` to restore a published pipeline's draft from its published revision (preserving `id`, `revision`, `enabled`, and dependencies), `delete_draft` to delete an unpublished draft safely (requires `expected_draft_rev`, rejects published or stale records with HTTP `409`), `toggle` or `delete` with an ID (requires explicit `expected_draft_rev` and `expected_revision`, using `null` for legacy unversioned or unpublished fields; both `delete` and `delete_draft` return HTTP `409` with `dependents` unless `confirm_dependents: true` and `confirmed_dependent_ids` cover every current dependent pipeline), `run` with the enabled pipeline ID and current revision, or `retry` with the failed job ID in `job`. Supply `values` keyed by input node ID for test/run and `download: true` only after confirming missing downloads. **GET api/pipelines/{job_id}** returns the frozen graph for a retained job. Progress and cancellation use the regular jobs API.

In the Pipelines library, **Templates & Drafts** provides **All**, **Studio Templates**, and **My Drafts** filters with live counts, search, grid/list layout, and persisted selection. Built-in starters carry a **Studio Template** badge and **Use Template** creates an independent editable draft copy. Unpublished drafts expose a trash button (disabled while running) with a confirmation dialog that preserves generated media and History and removes the draft from recents. **Published pipelines** are managed separately, clearly distinguishing **Discard draft changes** (restores published revision) from **Delete pipeline** (warns about dependent pipelines).

Paths below are relative to the plugin mount. For example, the development catalog is at `/studio-dev/api/catalog`. Use the `path` returned by an upload or gallery listing for an attachment. Gallery changes and post-processing require the current `path` and `revision` so an outdated selection cannot silently act on a replaced file.

For **Outpaint image**, send `attachments.image_guide`, `model_type`, `task_name` and `video_outpaint_mode` to the size and generation endpoints. Use `ratio` with `video_outpaint_ratio` and anchor weights, or `margins` with `video_outpaint_margins` in top, bottom, left, right order. For example, `0 0 0 50` in margins mode extends the right side by 50%. The catalog reports `image_outpaint`, `image_outpaint_native` and `image_outpaint_editor` under capabilities. The preview can include `source`, `warnings` and the editor’s `placement` rectangle in output pixels.

For **Create audio for video**, send `task_name`, `model_type` (`studio_mmaudio` or `studio_prismaudio`), `attachments.video_source` and the gallery `video_source_revision` to **POST /api/output-size** or **POST /api/generate**. Generation accepts `prompt`, MMAudio’s `negative_prompt`, `seed`, `soundtrack_mode` (auto, mix or replace), and `soundtrack_volume` (0–100). Set `soundtrack_download=true` only after confirming a required download. When the job has `soundtrack_ready=true`, **GET /api/soundtracks/{job_id}/video** or **/audio** to review. **POST** to the same video or audio route to save one output, or to **/api/soundtracks/{job_id}/discard** to remove the preview. Studio retains the original source revision and recipe in local source links.

For Inpaint, Image to image and Edit with references, **POST /api/output-size** and **POST /api/generate** accept `image_framing` of `source`, `model`, or `manual` (API default). Automatic modes require `attachments.image_guide` or the first `attachments.image_refs` entry. **GET /api/gallery** includes EXIF-oriented image `dimensions` when readable.

For the image editors, **GET /api/catalog** exposes `editor` (kind, route, limit and optional swap prompt template) and task capabilities. **POST /api/output-size** and **POST /api/generate** accept `task_name` of `AI Edit`, `Character Swap`, `Style Transfer`, `Layer Decomposition` or `Remove Background`, with `model_type` and `attachments.image_refs` ordered original first. Set `edit_size` to `source` or `model` for AI Edit and Style Transfer. Studio maps the list to native reference or control inputs. Submit a prompt for AI Edit and Character Swap. The preview returns `source`, `resolution` and `edit_route`. Jobs include `edit_source` for comparison. Quick Edit uses AI Edit with a native preset.

For **AI Upscale**, send `task_name="AI Upscale"`, `model_type`, `attachments.image_guide`, `upscale_scale` and `upscale_tiled` to **POST /api/output-size** or **POST /api/generate**. The size preview returns `source`, `resolution`, `route` and optional `tile` and `count`. The model catalog and preview expose `upscale_limits` with pixel budget, fallback flag, minimum, optional axis bounds and fixed sizes. The preview returns advisory messages in `warnings` for requests over recommended limits. Generation accepts `upscale_detail` (faithful, balanced or creative), `upscale_preserve` (a list of composition, style and identity), optional `prompt` and mode-dependent `denoising_strength`. Jobs expose `upscale_source` and `upscale_target`. **GET /api/catalog** reports `capabilities.ai_upscale`, `upscale_route`, pixel and dimension limits. The server routes the source to a selected-size reference (`I`) or a control image (`VG`, `GV`, `V`) and checks the generated dimensions.

| Method & Path | Description |
|---|---|
| `GET /` & `GET /assets/{name:path}` | Serves Studio UI HTML and cache-busted JS/CSS assets |
| `GET /api/catalog` | Lists models, media types, capabilities, edit modes, `max_pixels`, `vae_block_size` |
| `GET /api/models/{model_type}/download-size` | Estimates missing model, soundtrack, and dependency download bytes using HuggingFace `X-Linked-Size`/tree APIs and persistent fingerprint-cached sizes (`outputs/.studio-download-sizes.json`) |
| `GET /api/postprocess/{kind}/{process_id}/download-size` | Estimates and fingerprint-caches missing download bytes for an image, video, or audio post-processor |
| `GET /api/models/{model_type}/presets/{preset_id:path}/download-size` | Estimates and fingerprint-caches missing LoRA download bytes for a model preset |
| `GET /api/models/{model_type}` | Returns model defaults, presets, installed LoRAs, and Tier 3 field schema |
| `POST /api/upload` | Uploads reference/guide media into `outputs/studio_uploads/` (512 MiB cap, images are decode-checked) |
| `POST /api/output-size` | Accepts model, size, task, duration and framing fields from a generation request. For custom margins include the guide attachment. Returns `resolution`, optional `adjusted_from` and video frame count `video_length` without queueing a job or writing masks. |
| `POST /api/prompt-preview` | Resolves authored prompt, reference instructions, preset text and task defaults without queueing a job |
| `POST /api/generate` | Validates inputs and queues generation batch jobs; a partial batch returns the queued jobs plus `partial`/`error` instead of failing the whole request |
| `POST /api/enhance` | Runs Wan2GP's native prompt enhancer on the current prompt and attachments (or drafts lyrics + style when `song_draft: true` on Music) |
| `GET /api/jobs` / `POST /api/jobs/{job_id}/cancel` / `POST /api/jobs/cancel-all` | Lists active/recent jobs (persisted across restarts), cancels a running job, or cancels all active jobs |
| `GET /api/soundtracks/{job_id}/{kind}` | Streams staged soundtrack review `video` (MP4) or `audio` (WAV) for a completed soundtrack job |
| `POST /api/soundtracks/{job_id}/{action}` | Publishes `video` or `audio` to History or `discard`s a staged soundtrack preview |
| `GET /api/gallery` / `GET /api/reference-uploads` | Lists outputs (`limit`, `q`, `kind`) with cached image/video/audio metadata (`dimensions`, `duration_s`, `fps`, `frames`), `.studio-sources` `lineage`, `total`, `filtered_total`, `has_more`, or uploaded reference images |
| `POST /api/gallery/frame-times`, `POST /api/gallery/save-frame` | Read presentation timestamps or save a selected PNG with its source link. Supply path, revision and timestamp for saving. |
| `POST /api/video/export-options`, `POST /api/video/export` | Check available formats or queue an export from the selected file revision |
| `POST /api/video/cut` | Queue one crop, trim and resize render from a revision-checked video |
| `GET /api/video/details` | Inspect a gallery video by path and revision using ffprobe |
| `GET /api/video/lipread/status` | Check per-mode Auto-AVSR / Whisper / MediaPipe / FFmpeg readiness, download estimates, languages, limits, and compute device |
| `POST /api/video/lipread/probe` | Probe a Studio video or upload for `display_size`, `duration_ms`, and `has_audio` |
| `POST /api/video/lipread/setup` | Start a cancellable background download/setup job for `lip`, `audio`, or `audiovisual` mode |
| `POST /api/video/lipread/faces` | Detect normalized selectable face boxes on a single frame at `at_ms` without running speech inference |
| `POST /api/video/lipread` | Validate range, mode, language, and optional speaker box; enqueue text-only analysis (auto-chunked if >16 s) and return job ID |
| `GET /api/video/lipread/{job_id}` / `POST /api/video/lipread/{job_id}/cancel` | Poll lip-reading stage, mouth crop preview, and transcript/cues result, or cancel only this analysis |
| `POST /api/video/lipread/dub` | Synthesize timed Speech (TTS) per cue across one or multiple speakers (`speakers`, `speaker_id`, optional per-speaker `audio_guide` and mute flags), mix overlaps with limiter, and mux optional speaker-labeled SRT subtitles onto a combined MP4 in History |
| `GET /api/media-meta` | Safely probes and returns cached `dimensions`, `duration_s`, `fps`, `frames`, `has_audio`, `mesh_summary`, and `viewer_options` for an output or upload path |
| `GET /api/3d/view` | Renders a cached PNG view (`angle`: `front`, `three_quarter`/`iso`, `left`, `right`, `back`, `top`, `bottom`; `mode`: `shaded`, `normal`, `depth`) for a `.glb`/`.ply` gallery item |
| `POST /api/gallery/crop` | Crops an image in `outputs/` and saves a new PNG with a `.studio-sources` link and `edit_source`. Optional `flip` mirrors horizontally before clockwise `rotate` (0, 90, 180 or 270 degrees). Optional `output_width` and `output_height` resize after transforming (100 MP maximum). Specify one to preserve aspect ratio |
| `POST /api/gallery/{action}` | `settings` (restore, including postprocess lineage), `delete` (trash, returning `trash_id`), `link` (relink refs), `last-frame`, `frame` (timestamped frame extraction) |
| `POST /api/gallery/delete-batch` | Moves multiple selected outputs and sidecars into a single `.studio-trash/<trash_id>` folder for atomic one-click Undo |
| `POST /api/gallery/restore-trash` | Restores one or more deleted media items and their `.json` / `.studio-sources` sidecars from `outputs/.studio-trash/<trash_id>` |
| `GET /api/enhance-quality/catalog` / `POST /api/enhance-quality` | Lists Enhance quality presets/methods with download badges and submits a same-size enhance (`path`, `revision`, `preset`, `engine`, `strength`). Separate from prompt enhancer `POST /api/enhance` |
| `GET /api/postprocess/catalog` / `POST /api/postprocess` | Lists enabled image, video (spatial, temporal, voice replacement, custom audio remux), and audio (`audio_edit`) processors and submits a selected process with its parameters and reference image or audio files |
| `GET /api/file` | Serves media from the output folder. Use `download=true` to save the file |
| `WS /api/events` | Streams real-time `job`, `preview`, `gallery`, and `deleted` events |

---

## Running Tests

Run these commands from the WanGP application root on Windows with the development plugin in `plugins/studio/`. The browser suite uses Playwright and Chrome or Playwright Chromium. It starts an isolated local server with a simulated model session. It checks the interface and submitted settings without running GPU inference.

```powershell
env\Scripts\python.exe -m py_compile plugins\studio\__init__.py plugins\studio\plugin.py plugins\studio\service.py plugins\studio\api.py plugins\studio\upscale.py plugins\studio\outpaint.py plugins\studio\video.py plugins\studio\soundtrack.py plugins\studio\download_size.py plugins\studio\lipread.py plugins\studio\lipread_tracking.py plugins\studio\lipread_jobs.py plugins\studio\lipread_dub.py plugins\studio\lipread_segment.py plugins\studio\tests\test_studio.py plugins\studio\tests\test_studio_ui.py
node --check plugins\studio\web\js\app.js
node --check plugins\studio\web\js\lipread.js
node --check plugins\studio\web\js\lipTimeline.js
node --check plugins\studio\web\js\lipSpeakers.js
env\Scripts\python.exe -m unittest plugins.studio.tests.test_studio
env\Scripts\python.exe -u -m unittest plugins.studio.tests.test_studio_ui
```


## Feedback & issues

Found a bug or have an idea? Open an issue at https://github.com/omar92/WanGP-Studio/issues — include your WanGP version, Studio version (shown in the top bar), the task/model you used, and what you expected to happen. Screenshots help; please check them for anything personal before posting.
