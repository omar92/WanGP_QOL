# WanGP Studio — Phase 6: Lip Reading Recognition Accuracy
## Research, Technical Audit and Baseline Benchmarking Report

> **Scope note**: Pure research, audit, and read-only benchmarking report (`v0.61.4` baseline, RTX 4080 SUPER 16 GB). No production code, UI, installed models, or dependencies were modified, and no new models or datasets were downloaded.

---

## 1. Executive Summary

- **Current bottleneck (Verified + Locally measured)**: Studio's Lip Reading pipeline already uses one of the strongest publicly available open-source visual-only checkpoints (**Auto-AVSR** `vsr_trlrs2lrs3vox2avsp_base.pth`, 250M params, **20.3% WER on LRS3** [Published]), so simply swapping to another open visual-only checkpoint will **not** produce a night-and-day leap on English single-speaker video. The largest immediate gains come from **fixing pipeline/preprocessing losses, eliminating boundary-sampling instability, detecting hallucinations/non-speech, exposing honest uncertainty/confidence signals, and adding genuine audio-visual fusion** where audio exists.
- **Top verified local defects**:
  1. **640×640 pre-downscaling** in `plugins/studio/lipread.py` (`video_command`) discards ~31% of linear mouth resolution (~52% of mouth pixels) on 720p/960p clips before `VideoProcess` warps to `88×88` (**Verified + Locally measured**: `57.6 px → 39.9 px` on `tvdl-x-media-720p.mp4`; `62.4 px → 41.6 px` on the `mcp_workspaces` clip).
  2. **Boundary resampling phase shift**: `ffmpeg -ss <start> -i ... -vf fps=25` starts the 25 fps grid at `<start>` instead of a fixed global `t = 0` grid. A **10 ms** shift (`8.630 s` vs `8.640 s`) alters **73 / 216 sampled frames (33.8%)**, flipping Auto-AVSR's prediction from `"AND BOYS KIND OF LIKE THAT DON'T THEY I DON'T KNOW"` to `"AND THEN ONE BOY DIED YOU FEEL LIKE THAT DON'T YOU"` (**Locally measured**).
  3. **Discarded decoder uncertainty signals**: `BatchBeamSearch` already computes `hyp.score`, `hyp.scores["decoder"]`, `hyp.scores["ctc"]`, top-1/top-2 beam margins, and `model.ctc.log_softmax(enc)` blank/entropy statistics at zero extra model cost, but `lipread.py` (`decode_candidates`) discards them all.
  4. **Weak non-speech gate**: `check_motion()` only tests `p95(openings) - p5(openings) < 0.04` over the entire chunk, allowing smiles, yawns, chewing, or brief movements to pass and trigger hallucinated English sentences or repetition loops (`"I DON'T KNOW I DON'T KNOW"`, `"PLEASE STOP PLEASE STOP PLEASE STOP"`).
  5. **No genuine audio-visual fusion**: Current `Audio + tracking` runs Whisper (`whisper-large-v3`, `2.88 GiB`) on the full soundtrack and only overlays MediaPipe boxes; installed `auto_avsr` (`e2e_asr_conformer.py`) only implements `"video"` and `"audio"` modalities, not `"audiovisual"`.
- **Honest assessment of visual-only lip reading**: Visual speech is fundamentally ambiguous because different spoken phonemes share identical visible lip shapes (*visemes*, e.g. `/p, b, m/`, `/t, d, n/`, `/k, g/`, `/f, v/`). Even strong 250M–8B research models sit around **~19–28% WER on clean frontal TED talks (LRS3)** [Published] and degrade sharply on side profiles, low resolution, fast speech, or AI-generated lip motion. The right goal for Phase 6 is **maximum stability + honest uncertainty communication + refusal on insufficient visual evidence**, plus **true audio-visual fusion** when audio is available.

---

## 2. Current Implementation Audit (Verified Facts)

| Pipeline Stage | Current Implementation | Verified Observations |
|---|---|---|
| **Visual checkpoint** | `lipread.py`: `plugins/studio/.lipread/english.pth` (`1,001,892,616` B ≈ `955.5 MiB`), SHA-256 verified | Upstream `vsr_trlrs2lrs3vox2avsp_base.pth` (`mpc001/auto_avsr` commit `182b6283...`), 250M params, ResNet-18 3D/2D frontend + 12-block Conformer (`d=768`, 12 heads, kernel 31) + 6-block Transformer decoder + CTC (`5000` SentencePiece unigrams). Trained on 3,291h (LRS2+LRS3+VoxCeleb2+AVSpeech). |
| **Audio checkpoint** | `lipread.py`: `ckpts/whisper-large-v3/model.safetensors` (`3,087,130,976` B ≈ `2.88 GiB`) + processor in `.lipread/whisper-processor/` | Loaded in FP16 on CUDA via Hugging Face `WhisperForConditionalGeneration`. Word timestamps use `return_timestamps=True, return_token_timestamps=True` with `ts_beams = min(limit, 2)`. |
| **Frame extraction** | `lipread.py` (`video_command`) | `ffmpeg -ss <start> -t <dur> -i <file> -vf "fps=25,scale=640:640:force_original_aspect_ratio=decrease,pad=640:640:..." -frames:v 401`. Downscales all HD/4K frames to `<= 640 px` before face/mouth cropping and ties `fps=25` phase to `-ss`. |
| **Face detection & tracking** | `lipread_tracking.py` | MediaPipe `FaceMesh` (`max_num_faces=2` auto, `5` selected/preview) with `dedupe_faces()` (`v0.61.3`). Upstream Auto-AVSR uses `FaceDetection` (4 keypoints) + `VideoProcess` (`20words_mean_face.npy`). Studio maps 4 FaceMesh anchor means (`[33,133]`, `[362,263]`, `[98,2,327]`, `[61,291,13,14]`) matching the 68-pt reference order. |
| **Mouth crop & alignment** | `preparation/detectors/mediapipe/video_process.py` + `lipread.py` | Linear landmark interpolation + 12-frame moving-average smoothing (`window_margin=12`), `cv2.estimateAffinePartial2D` (similarity transform: translation, scale, 2D in-plane roll—no 3D yaw/pitch correction), grayscale `96×96` patch center-cropped to `88×88` (`[:, 4:92, 4:92]`), normalized `(x/255 - 0.421) / 0.165`. Matches upstream `VideoTransform("test")` normalization exactly. |
| **Chunking & boundaries** | `lipread.py` (`plan_chunks`), `lipread_tracking.py` (`speech_ranges`) | Hard `16.0 s` (`400` frames) max chunk. Multi-chunk selections nudge cuts toward `240 ms` low-activity windows or add `240 ms` overlap context with lexical `remove_overlap()`. |
| **Decoding & LM** | `lipread.py` (`decode_candidates`) | `BatchBeamSearch(beam_size=40, weights={"decoder": 0.9, "ctc": 0.1}, pre_beam_score_key="decoder")`, FP32, no external LM (`lm=None`), no `LengthBonus` (upstream default `penalty=0`). Top-3 unique strings returned; all scores discarded. |
| **GPU memory & isolation** | `lipread_jobs.py` | Runs in an isolated subprocess (`lipread.py --worker`), releasing 100% of VRAM on exit. Auto-AVSR uses `~1.2–1.6 GiB` VRAM; Whisper Large v3 uses `~9.8–14.8 GiB` VRAM (**Locally measured**). |

---

## 3. Identified Technical Weaknesses

### Verified Problems (Observed in Code & Local Runs)
1. **Pre-crop 640×640 downscaling**: Destroys mouth detail on 720p/1080p/4K footage before affine warping to `88×88`.
2. **Non-deterministic / phase-shifted `fps=25` resampling**: `-ss` before `-i` with `fps=25` shifts frame sampling phase whenever a user nudges start time by even `10 ms`.
3. **No head-pose or mouth-resolution quality floor**: Side profiles, tiny distant mouths (`< 24 px`), and heavily interpolated segments are silently decoded without flagging low visual quality.
4. **No speech-vs-expression gate**: `check_motion()` cannot separate speech from smiling, laughing, chewing, or yawning, and in multi-chunk mode `require_motion` is disabled per chunk unless *all* chunks are low-motion.
5. **Repetition-loop hallucinations unchecked**: Both Auto-AVSR (`"I DON'T KNOW I DON'T KNOW"`, `"PLEASE STOP"` ×3) and Whisper (`"Come on, wait, we got it."` ×20 on music/noise) pass directly into subtitles without repetition or entropy checks.
6. **Zero confidence metadata surfaced to UI**: Decoder scores, beam margins, CTC blank/entropy ratios, mouth pixel width, and face-pose proxies are never computed or returned.
7. **Whole-chunk alternatives dropped after segmentation**: When a chunk splits into >1 subtitle, `alternatives` is cleared (`[]`) to avoid misattribution, leaving users with no per-phrase alternatives on segmented cues.

### Hypotheses (Require Controlled Dataset Benchmarking to Confirm)
- **H1**: Using native-resolution frames for `VideoProcess` improves WER across 720p/1080p footage where faces occupy <25% of frame width.
- **H2**: Horizontal-flip TTA + beam score / ROVER consensus reduces single-pass variance on ambiguous phrases.
- **H3**: Adding `LengthBonus` penalty tuning or mild n-gram repetition penalty reduces Auto-AVSR repetition loops without truncating valid long utterances.

---

## 4. Actual Baseline GPU Benchmark Results (Locally Measured — RTX 4080 SUPER 16 GB)

### A. Worker End-to-End Baseline Matrix (`tvdl-x-media-720p.mp4` and `mcp_workspaces` clip, originals untouched)

| Run ID | Video & Range | Mode | Wall Time | Peak CUDA | Cues | Timing Source | Recognized Transcript (and Alternatives where 1 cue) |
|---|---|---|---:|---:|---:|---|---|
| `v1_full_lip` | `tvdl-x-media-720p.mp4` (`0–17.263 s`) | `lip` | `14.89 s` | `1439 MiB` | 3 | `proportional_estimated`, `visual_estimated` | `AND THEN ONE BOY DIED YOU FEEL LIKE THAT DON'T YOU` *(skipped `0.000–8.640 s`, <80% face)* |
| `v1_full_audio` | `tvdl-x-media-720p.mp4` (`0–17.263 s`) | `audio` (`en`) | `195.33 s`* | `10292 MiB` | 9 | `whisper_word` | `They are, look. Stop pulling on them. No, I like it. Jefferson likes them like that. They are lovely. Boys like them like that, don't they? Really sexy. I know, I've got like that. Don't you? Well grown. Now take the whole sheet away from you.` |
| `v1_full_av` | `tvdl-x-media-720p.mp4` (`8.640–17.263 s`) | `audiovisual` (`en`) | `22.72 s` | `10380 MiB` | 5 | `whisper_word` | `Boys like them like that, don't they? Really sexy. I know, I've grown like that. Don't you? I've grown, I've grown. Now take the whole sheet away from you.` |
| `v1_8630_17260` | `tvdl-x-media-720p.mp4` (`8.630–17.260 s`) | `lip` | `13.39 s` | `1527 MiB` | 3 | `proportional_estimated`, `visual_estimated` | `AND BOYS KIND OF LIKE THAT DON'T THEY I DON'T KNOW` |
| `v1_8640_17263` | `tvdl-x-media-720p.mp4` (`8.640–17.263 s`) | `lip` | `12.64 s` | `1439 MiB` | 3 | `proportional_estimated`, `visual_estimated` | `AND THEN ONE BOY DIED YOU FEEL LIKE THAT DON'T YOU` |
| `v1_8680_17263` | `tvdl-x-media-720p.mp4` (`8.680–17.263 s`) | `lip` | `12.27 s` | `1470 MiB` | 3 | `proportional_estimated`, `visual_estimated` | `AND AT ONE POINT I KIND OF LIKE THAT DON'T I` |
| `v1_8720_17263` | `tvdl-x-media-720p.mp4` (`8.720–17.263 s`) | `lip` | `12.14 s` | `1434 MiB` | 3 | `proportional_estimated`, `visual_estimated` | `AND AT ONE POINT I KIND OF LIKE THAT DON'T I I DON'T KNOW` |
| `v1_8640_17223` | `tvdl-x-media-720p.mp4` (`8.640–17.223 s`) | `lip` | `12.12 s` | `1438 MiB` | 3 | `proportional_estimated`, `visual_estimated` | `AND THEN ONE BOY DIED YOU FEEL LIKE THAT DON'T YOU` |
| `v1_8640_12360` | `tvdl-x-media-720p.mp4` (`8.640–12.360 s`) | `lip` | `9.65 s` | `1215 MiB` | 1 | `proportional_estimated` | `AND THEN WHEN BOYS KIND OF LIKE THAT DON'T THEY` *(Alts: `AND THEN ONE BOY IS KIND OF LIKE THAT DON'T YOU`, `AND THEN BOY IT'S KIND OF LIKE THAT DON'T YOU`)* |
| `v1_12360_17263` | `tvdl-x-media-720p.mp4` (`12.360–17.263 s`) | `lip` | `10.13 s` | `1268 MiB` | 1 | `proportional_estimated` | `I DON'T KNOW I DON'T KNOW` *(Alts: repeated 3× and 4×)* |
| `v2_full_lip` | `mcp_workspaces/...generate a video.mp4` (`0–8.667 s`) | `lip` | `14.84 s` | `1636 MiB` | 4 | `proportional_estimated` | `I'M GONNA START A BABY YOU CAN'T START A BABY YOU WANT TO START A BABY YOU WANT TO START A BABY PLEASE STOP PLEASE STOP PLEASE STOP` |
| `v2_500_5500` | `mcp_workspaces/...` (`0.500–5.500 s`) | `lip` | `11.51 s` | `1377 MiB` | 1 | `proportional_estimated` | `BABE YOU CAN'T SEE BABE JOSHUA IT'S BABE JOSHUA` |
| `v2_540_5500` | `mcp_workspaces/...` (`0.540–5.500 s`) | `lip` | `11.27 s` | `1234 MiB` | 1 | `proportional_estimated` | `SPAM YOU INTO THE SPAM TOUCH SPAM TOUCH` |
| `v2_0_4300` | `mcp_workspaces/...` (`0.000–4.300 s`) | `lip` | `7.06 s` | `1353 MiB` | 2 | `visual_estimated` | `I WAS YOUR BABY YOU CAN'T SEE THE BABY YOU WANT TO SEE THE BABY JUST LET ME CONTINUE` |
| `v2_4300_8667` | `mcp_workspaces/...` (`4.300–8.667 s`) | `lip` | `6.41 s` | `1456 MiB` | 1 | `proportional_estimated` | `I'M LISA I'M LISA` *(Alts: `I'M A TEACHER` ×2 / ×3)* |

*\*`v1_full_audio` included cold disk load of `3.09 GB` `whisper-large-v3`; warm Whisper run (`v1_full_av`) took `22.72 s`.*

### B. Isolated In-Process Experiments (Auto-AVSR preloaded once)

| Clip & Mouth Resolution | Variant | Decode Time | Peak CUDA | CTC Blank | CTC Entropy | Top1−Top2 Margin | Score/Tok (Dec / CTC) | Top-1 Prediction |
|---|---|---:|---:|---:|---:|---:|---|---|
| `v1_8640_17263` (`924×720`, native `57.6 px`, 640-scaled `39.9 px`) | `640_b40_fp32` | `3.401 s` | `1447 MiB` | `0.940` | `0.467` | `1.333` | `-0.932` (`-0.806` / `-2.074`) | `AND THEN ONE BOY DIED YOU FEEL LIKE THAT DON'T YOU` |
| | `nat_b40_fp32` | `2.871 s` | `1451 MiB` | `0.954` | `0.482` | `0.108` | `-0.741` (`-0.564` / `-2.334`) | `AND AT ONE POINT I KIND OF LIKE THAT DON'T I I DON'T KNOW` |
| | `640_hflip` | `3.322 s` | `1519 MiB` | `0.958` | `0.538` | `0.190` | `-0.854` (`-0.671` / `-2.502`) | `AND AT ONE POINT I KIND OF LIKE THAT DON'T I CAN'T I CAN'T` |
| | `640_b10_fp32` | `1.927 s` | `1256 MiB` | `0.940` | `0.467` | `0.693` | `-0.747` (`-0.581` / `-2.242`) | `AND AT ONE POINT I KIND OF LIKE THAT DON'T I I DON'T KNOW` |
| | `640_b40_fp16` | `3.599 s` | `1436 MiB` | `0.940` | `0.467` | `1.331` | `-0.932` (`-0.805` / `-2.073`) | `AND THEN ONE BOY DIED YOU FEEL LIKE THAT DON'T YOU` |
| `v1_8630_17260` (`924×720`, native `57.6 px`) | `640_b40_fp32` | `3.114 s` | `1537 MiB` | `0.944` | `0.466` | `0.542` | `-0.826` (`-0.661` / `-2.316`) | `AND BOYS KIND OF LIKE THAT DON'T THEY I DON'T KNOW` |
| | `nat_b40_fp32` | `2.865 s` | `1497 MiB` | `0.954` | `0.487` | `0.690` | `-0.870` (`-0.694` / `-2.455`) | `AND BOYS KIND OF LIKE THAT DON'T THEY I DON'T KNOW` |
| | `640_hflip` | `2.363 s` | `1343 MiB` | `0.958` | `0.527` | `4.254` | `-0.841` (`-0.669` / `-2.394`) | `AND THEN BOYS KIND OF LIKE THAT DON'T THEY` |
| `v1_8640_12360` (`924×720`, native `52.4 px`, 640-scaled `36.3 px`) | `640_b40_fp32` | `1.856 s` | `1218 MiB` | `0.915` | `0.649` | `0.790` | `-0.854` (`-0.702` / `-2.218`) | `AND THEN WHEN BOYS KIND OF LIKE THAT DON'T THEY` |
| | `nat_b40_fp32` | `1.835 s` | `1227 MiB` | `0.926` | `0.660` | `0.511` | `-0.947` (`-0.816` / `-2.120`) | `AND THEN BOYS KIND OF LIKE THAT DON'T THEY` |
| | `640_hflip` | `1.779 s` | `1248 MiB` | `0.894` | `0.574` | `0.785` | `-0.868` (`-0.725` / `-2.154`) | `AND THEN BOYS LIKE THAT DON'T THEY` |
| | `640_b10_fp32` | `0.992 s` | `1110 MiB` | `0.915` | `0.649` | `0.286` | `-0.773` (`-0.601` / `-2.315`) | `AND THEN WE PUT THIS GUY IN THE FRONT OF THAT DON'T WE` |
| `v2_0_8667` (`960×416`, native `62.4 px`, 640-scaled `41.6 px`) | `640_b40_fp32` | `2.734 s` | `1638 MiB` | `0.899` | `0.584` | `0.226` | `-0.684` (`-0.506` / `-2.284`) | `I'M GONNA START A BABY ... PLEASE STOP PLEASE STOP PLEASE STOP` |
| | `nat_b40_fp32` | `2.805 s` | `1635 MiB` | `0.889` | `0.603` | `0.214` | `-0.649` (`-0.459` / `-2.355`) | `I'M GONNA START A BABY ... PLEASE STOP PLEASE STOP PLEASE STOP` |
| | `640_b10_fp32` | `1.354 s` | `1259 MiB` | `0.899` | `0.584` | `0.226` | `-0.684` (`-0.506` / `-2.284`) | *(identical to `640_b40_fp32`)* |

---

## 5. Explanation of Recognition Instability (Verified + Locally Measured)

Why did a **10 ms** shift (`8.630 s` vs `8.640 s`) change the transcript completely, while a **−40 ms** end shift (`17.223 s`) did not?

1. **FFmpeg `fps=25` phase shift (Primary verified cause)**: `video_command()` places `-ss <start>` *before* `-i` and then applies `-vf fps=25`. FFmpeg initializes the `fps=25` output timeline relative to `<start>`. Comparing `f8630` and `f8640` frame-by-frame revealed **73 of 216 frames differed** (`first5 = [1, 2, 4, 6, 7]`) despite both clips having `len = 216`. On non-25 fps sources (e.g. 29.97/30 fps), shifting `-ss` by 10 ms changes which source frames are duplicated or dropped throughout the entire window.
2. **Asymmetric boundary smoothing**: `VideoProcess.crop_patch()` uses `window_margin = min(6, frame_idx, N-1-frame_idx)`, so shifting start by 1 frame changes the affine alignment of the first 6 frames.
3. **Global Conformer self-attention + autoregressive prefix lock-in**: The 12-layer Conformer attends across all 216 frames simultaneously, and the 6-layer Transformer decoder (`decoder` weight `0.9`) conditions every subsequent token on earlier tokens. Notice that in `v1_8640_17263` (`640`), the early viseme ambiguity (`"BOYS"` vs `"BOY DIED"`) had a narrow margin vs `"ONE POINT I KIND OF LIKE THAT"`, so a subtle temporal phase change flipped the winning beam prefix, cascading through the entire sentence.
4. **Fix**: Anchor FFmpeg resampling to a **global `t = 0` 25 fps grid** (e.g., snapping seek to `40 ms` boundaries and trimming after `fps=25:start_time=0` / PTS-aligned resampling), so small UI handle edits only add/remove boundary frames without shifting interior frames.

---

## 6. Comparison Table of Alternative Models

*(Legend: **[P]** = Published paper/repo figure; **[V]** = Verified on official repo/local disk; **[E]** = Engineering estimate; **[U]** = Unverified/not publicly released)*

| Model | Official Repo & Weights | Date | Languages | V-Only | AV Fusion | Weight Download | Deps Size [E] | Est. VRAM [E] | Speed [E] | Win / CUDA | License & Restrictions | Reported LRS3 WER [P] | Training Data | Integration Difficulty | WanGP Fit |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| **Auto-AVSR** (`vsr_trlrs2lrs3vox2avsp_base`, **installed**) | [mpc001/auto_avsr](https://github.com/mpc001/auto_avsr) / [HF mirror](https://huggingface.co/PLB/vsr_trlrs2lrs3vox2avsp_base) [V] | 2023 | English | Yes [V] | No in this repo [V] | **955 MiB** (installed) [V] | ~80 MB (`mediapipe`) [V] | **1.2–1.6 GiB** [V] | ~0.25–0.4× RT [V] | Excellent [V] | Code Apache-2.0; weights non-commercial (LRS2/LRS3/Vox2/AVSpeech) [V] | **20.3%** VSR [P] | 3,291h | Already integrated | Baseline |
| **VSRiW (`LRS3_V_WER19.1` / `LRS3_AV_WER0.9`)** | [mpc001/Visual_Speech_Recognition_for_Multiple_Languages](https://github.com/mpc001/Visual_Speech_Recognition_for_Multiple_Languages) [V] | 2022–2024 | EN + ZH (CMLR), FR/ES/IT/PT (no official AR) [P] | Yes [P] | **Yes (`LRS3_AV_WER0.9`)** [P] | ~1.0–1.5 GB per lang/mode [E] | ~100 MB (reuses espnet/torch) [E] | **1.5–2.5 GiB** [E] | ~0.3–0.5× RT [E] | Good (same ESPnet core) [E] | Code Apache-2.0; **non-commercial research only** [P] | **19.1%** VSR; **0.9%** AVSR [P] | LRS2, LRS3, Vox2, AVSpeech, CMLR | **Low–Medium** (same frontend/Conformer family) | **High** |
| **AV-HuBERT (Base / Large)** | [facebookresearch/av_hubert](https://github.com/facebookresearch/av_hubert) [V] | 2022 | English (multilingual via MuAViC) | Yes [P] | Yes [P] | ~1.2–1.7 GB (Large) [E] | High (`fairseq` legacy builds) [E] | 2–4 GiB [E] | ~0.3–0.6× RT [E] | **Poor** (`fairseq` on Win/Py3.11+Torch 2.x breaks often) | AV-HuBERT License (non-commercial research) [P] | **26.9–28.6%** VSR (Large) [P] | LRS3 + VoxCeleb2 (1,759h) | **High** (fairseq pin conflicts) | Low |
| **RAVEN / BRAVEn** | [ahaliassos/raven](https://github.com/ahaliassos/raven) [V] | 2023–2024 | English | Yes [P] | No (separate V/A) [P] | ~1.0–1.5 GB [E] | ~150 MB [E] | 2–3 GiB [E] | ~0.3–0.5× RT [E] | Moderate [E] | Research / dataset-restricted [P] | **27.8%** (Large LRS3+Vox2) [P] | LRS3 + Vox2 | Medium | Low (weaker than installed Auto-AVSR 20.3%) |
| **SynthVSR** | Paper only (https://arxiv.org/abs/2304.07287); no turnkey official weights [U] | 2023 | English | Yes [P] | No [P] | N/A (not publicly released) [U] | N/A | N/A | N/A | N/A | N/A | **16.9%** (with pseudo-labels) [P] | LRS3 + synthetic | **Blocked** (no public checkpoint) | Not usable |
| **Whisper-Flamingo / mWhisper-Flamingo** | [roudimit/whisper-flamingo](https://github.com/roudimit/whisper-flamingo) [V] | 2024–2025 | **9 langs** (MuAViC) [P] | Partial (mWhisper modality dropout) [P] | **Yes (SOTA noisy AVSR)** [P] | ~3–5 GB (Whisper + AV-HuBERT + cross-attn) [E] | High (fairseq/AV-HuBERT + Whisper) [E] | **6–10 GiB** FP16 [E] | ~0.5–1.0× RT [E] | Moderate–Hard (fairseq visual encoder on Windows) [E] | Code BSD-3-Clause; inherits Whisper + AV-HuBERT + MuAViC terms [P] | **0.72%** clean AVSR; SOTA noisy AVSR [P] | LRS2, LRS3, Vox2, MuAViC | **High** | **High for AVSR** (if visual encoder decoupled from fairseq) |
| **Llama-AVSR** | [umbertocappellazzo/Llama-AVSR](https://github.com/umbertocappellazzo/Llama-AVSR) [V] | 2025 | English | Yes [P] | Yes [P] | ~16+ GB (Llama-3.1-8B + encoders + LoRA) [E] | Medium (PEFT/bitsandbytes) [E] | **12–24+ GiB** (tight on 16 GB unless 4-bit) [E] | Slow (LLM autoregressive) [E] | Moderate [E] | Meta Llama Community + encoder licenses [P] | **0.77%** AVSR; ~23–25% VSR [P] | LRS3 + Vox2 | High | Low for 16 GB (heavy, LLM hallucination risk) |
| **VSP-LLM** | [Sally-SH/VSP-LLM](https://github.com/Sally-SH/VSP-LLM) [V] | 2024 | Multilingual (MuAViC) | Yes [P] | No [P] | ~15+ GB (LLaMA-2-7B + AV-HuBERT) [E] | High (fairseq + LLaMA) [E] | **14–20 GiB** [E] | Slow [E] | Poor (fairseq + LLaMA) [E] | LLaMA-2 + AV-HuBERT [P] | Competitive on LRS3/MuAViC [P] | LRS3, MuAViC | High | Low (heavy, hallucination-prone) |
| **ViSpeR** | [YasserdahouML/visper](https://github.com/YasserdahouML/visper) [V] | 2024–2025 | **EN, AR, ZH, FR, ES** [P] | Yes [P] | No [P] | Check HF repo [U] | Medium [E] | ~2–4 GiB [E] | ~0.4× RT [E] | Needs verification [U] | Needs HF model-card check [U] | Needs verification [U] | ViSpeR corpus | Medium | **Promising candidate for Arabic VSR** (verify weights first) |
| **Light-ASD / TalkNet-ASD** *(Active Speaker Detection, not VSR)* | [Junhua-Liao/Light-ASD](https://github.com/Junhua-Liao/Light-ASD) / [TaoRuijie/TalkNet-ASD](https://github.com/TaoRuijie/TalkNet-ASD) [V] | 2021–2023 | Language-agnostic | No (AV ASD only) | AV sync / ASD | **~2–60 MB** [E] | Minimal (PyTorch/OpenCV) [E] | **< 0.5 GiB** [E] | Very fast (>10× RT) [E] | Easy [E] | MIT / Research [P] | SOTA on AVA-ActiveSpeaker [P] | AVA / TalkSet | **Low** | **Excellent** for Phase 6 active speaker detection |

### Best Realistic Recommendations
- **A. Highest visual-only accuracy (public weights)**: `VSRiW LRS3_V_WER19.1` (**19.1% WER**) marginally edges out installed Auto-AVSR (**20.3% WER**) — only ~1.2% WER gap, same architecture family.
- **B. Best accuracy within 16 GB VRAM**: Installed **Auto-AVSR** (or optional `VSRiW LRS3_V_WER19.1`) for visual-only; **VSRiW `LRS3_AV_WER0.9`** or **Whisper-Flamingo** for audio-visual.
- **C. Best lightweight alternative**: Installed **Auto-AVSR with `beam_size=10`** (`1.1–1.25 GiB` VRAM, ~2× faster decode, zero extra download).
- **D. Best multilingual visual recognition**: **VSRiW** (EN/ZH/FR/ES/IT/PT) + investigate **ViSpeR** (`YasserdahouML/visper`) for **Arabic** visual-only once weights/license are verified.
- **E. Best genuine audio-visual recognition**: **VSRiW `LRS3_AV_WER0.9`** (easiest Windows integration, ~1.5–2.5 GiB VRAM, same ESPnet stack) or **mWhisper-Flamingo** (best multilingual noisy AVSR, harder fairseq-free port).
- **F. Best improvement with ZERO additional model downloads**: Fix `fps=25` phase alignment + native-resolution mouth cropping + decoder score/entropy/repetition gating + multi-pass consensus (`hflip` / shifted window) on the already-installed Auto-AVSR + Whisper Large v3.

---

## 7. Verified Model Download Sizes & Dependencies

- **Already installed (0 B download)**:
  - Auto-AVSR `english.pth`: `1,001,892,616 B` (`955.5 MiB`) [V]
  - Whisper Large v3 `model.safetensors`: `3,087,130,976 B` (`2.88 GiB`) + processor (`~3.5 MiB`) [V]
  - Isolated deps in `plugins/studio/.lipread/deps/`: `mediapipe==0.10.21`, `protobuf==4.25.8` [V]
- **Optional Phase 6E/6F downloads (on-demand with confirmation popup)**:
  - `VSRiW LRS3_V_WER19.1` or `LRS3_AV_WER0.9`: ~`1.0–1.5 GB` [E], reuses existing PyTorch/ESPnet/MediaPipe deps (0 new conflicting packages).
  - `Light-ASD`: ~`2–5 MB` [E] weights, pure PyTorch + OpenCV (0 new packages).
  - `Whisper-Flamingo`: ~`3–5 GB` [E] (unless reusing local Whisper weights), requires porting AV-HuBERT visual encoder out of `fairseq` or an isolated venv.

---

## 8. Recommended Preprocessing & Decoding Improvements (Existing Auto-AVSR)

| Improvement | Why It Helps | Supported? | Extra Weights? | Overhead | Risks / Side Effects | How to Measure |
|---|---|---|---|---|---|---|
| **1. Global `t=0` `fps=25` grid** | Eliminates the 73/216 frame phase shift on 10 ms seek changes (**Verified**). | Yes | None | 0% | Slightly slower seek if `-ss` is placed after `-i` on 10-min clips (mitigate with fast `-ss` snapped to 40 ms grid + `fps=25:start_time=0`). | Boundary-shift stability test (`±10 ms`, `±40 ms` WER/edit distance). |
| **2. Native-resolution mouth cropping** | Preserves 100% of original mouth pixels (`57.6 px` vs `39.9 px` on 720p) before `VideoProcess` warps to `88×88`. | Yes | None | +5–15% CPU decode (0% GPU) | Higher RAM on 4K frames (mitigate by detecting on 640px proxy, then cropping ROI from native frame or capping native decode to 1080p). | Evaluation WER + mouth sharpness/stability across 720p/1080p clips. |
| **3. Face pose & mouth-width QC** | Measures yaw/pitch proxy (nose-to-eye asymmetry) & native mouth width (`< 24 px` = too small) to flag bad frames before decoding. | Yes (FaceMesh 468 pts) | None | <1% CPU | Too-strict thresholds could reject usable medium shots -> warn first, refuse only when extreme. | False-positive refusal rate on valid speech vs hallucination reduction on side profiles. |
| **4. Adaptive window sizing (4–10 s speech bursts)** | Auto-AVSR was trained mainly on 1–6 s utterances (LRS2/LRS3); 16 s chunks suffer attention dilution & repetition loops (`v1_8640_12360` beat `v1_8640_17263`). | Yes | None | 0% (fewer wasted blank frames) | Splitting mid-word hurts boundary words -> split only at >= 350 ms visual pauses or use 0.5 s overlap. | Compare WER on 4–10 s pause-split chunks vs 16 s chunks. |
| **5. Horizontal-flip TTA + 2-pass consensus** | ResNet/Conformer was trained with random horizontal flip; flipping gives a second independent view. | Yes | None | 2× GPU decode (~2–3 s/chunk) | Can occasionally hallucinate differently; use only to **score agreement / rank** or in `ACCURATE` preset / selective retry. | Measure WER & confidence calibration on benchmark set. |
| **6. Beam size tuning (`10` vs `40`) + `LengthBonus` / repetition penalty** | `beam_size=10` is ~2× faster for `FAST` mode; mild repetition check suppresses `"I DON'T KNOW I DON'T KNOW"` loops. | Yes (`BatchBeamSearch`) | None | −45% time (b=10) | `beam_size=10` loses accuracy on hard clips (**Locally measured**); aggressive repetition penalty can drop legitimate repeats (`"no, no"`). | Benchmark WER + repetition-loop rate. |
| **7. Sharpening / SR / Frontalization** | **Not recommended without proof**: can hallucinate artificial lip shapes and add heavy latency. | N/A | Yes | High | High risk of synthetic mouth artifacts. | Do not add in Phase 6. |

---

## 9. Hallucination Reduction Strategy

A multi-signal gate (no LLM rewriting) that prefers admitting uncertainty over fabricating speech:

1. **Visual Speech Activity Detection (VSAD)** — replace single `p95-p5 < 0.04` check with a combined per-window classifier:
   - **Lip opening oscillation frequency** (`2–7 Hz` syllabic modulation vs static smile or slow yawn `< 1 Hz`).
   - **Mouth-width vs mouth-height covariance** (distinguishes wide static smile from vertical speech articulation; chewing shows periodic low-variation jaw cycles with minimal lip-corner/protrusion diversity).
   - **CTC non-blank activation density**: `1 - blank_ratio` from `model.ctc.log_softmax(enc)` directly measures whether Auto-AVSR's own visual encoder sees phonetic events.
2. **Visual quality floor**:
   - Native mouth width `< 20 px` -> flag `Insufficient visual information`.
   - Severe yaw/profile or `< 80%` uninterpolated face visibility -> downgrade confidence or skip.
3. **Decoder & stability checks**:
   - **Repetition-loop detector**: flag any 1–4 word n-gram repeating `>= 3` consecutive times (catches `"PLEASE STOP PLEASE STOP PLEASE STOP"`, `"I DON'T KNOW"` ×3, and Whisper's `"Come on, wait, we got it."` ×20).
   - **Beam agreement & margin**: low `top1 - top2` margin (`< 0.3`) + high token edit distance between top-3 beams -> `Uncertain speech`.
   - **Perturbation stability** (`ACCURATE` preset): compare original vs `hflip` (or `±80 ms` shifted window); high disagreement -> `Uncertain speech`.
4. **Structured outcome states**:
   - `recognized` (Recognized speech)
   - `uncertain` (Uncertain speech — shown with warning & alternatives)
   - `insufficient_visual` (Insufficient visual information — mouth too small / profile / occluded)
   - `no_speech` (No visible speech detected — silent / expression only)
   - `tracking_lost` (Speaker tracking lost)

---

## 10. Confidence & Uncertainty UI Design

Never display raw uncalibrated percentages like `"95% accurate"`. Separate signals internally, and surface a clean 5-level badge in the existing `.lr-timing` / row header area:

- **Internal dimensions**:
  - **Visual quality**: native mouth px width, face coverage %, head yaw/profile score.
  - **Recognition uncertainty**: normalized per-token score (`score / n_tokens`), `top1 − top2` beam margin, top-3 beam word-agreement, CTC frame entropy, repetition-loop flag, TTA agreement (in `ACCURATE` mode).
  - **Tracking quality**: interpolated frame %, scene-cut proximity, deduped ghost count.
  - **Timing accuracy**: existing `Timed` / `Est. visual` / `Est. audio` / `Est. prop.` / `Edited`.
  - **Audio quality** (audio/AV modes): SNR / RMS floor, Whisper `avg_logprob` / `no_speech_prob` / compression ratio.
- **User-facing labels** (compact pill + hover tooltip explaining *why*, e.g. *"Low confidence · narrow beam margin, 38 px mouth"*):
  - **High** (subtle neutral/green indicator)
  - **Moderate** (amber tint)
  - **Low** (amber/orange border on timeline block + row)
  - **Unclear** (muted italic + alternatives shown)
  - **Insufficient evidence** (placeholder non-speech block, excluded from export/dub by default unless edited)
- **Selective retry**: One compact **"Retry low-confidence"** button (or per-row retry icon) that re-runs only `Low` / `Unclear` ranges in `ACCURATE` mode without touching accepted cues.

---

## 11. Genuine Audio-Visual Recognition Recommendations

### Clear Distinction of Modes
- **Audio transcription**: Whisper on full audio (ignores video).
- **Lip reading**: Auto-AVSR on video only (**never silently uses audio**).
- **Audio with face tracking** *(current)*: Whisper on full audio + visual face box overlay (no fusion, cannot isolate speaker).
- **Audio-visual fusion**: Jointly uses audio + mouth video to improve transcription in noise (e.g. `VSRiW LRS3_AV_WER0.9` or `Whisper-Flamingo`).
- **Active Speaker Detection (ASD)**: Determines *which* visible face is currently speaking in sync with the audio (e.g. `Light-ASD`, ~2–5 MB).
- **Speaker isolation / target-speaker extraction**: Separates one person's voice from overlapping speech using their face — **belongs in Phase 7**.

### Phase 6 vs Phase 7 Split
- **Phase 6**:
  1. **Zero-extra-model AV cross-check**: Run Whisper + Auto-AVSR independently on the selected speaker, compare word-level viseme/lexical alignment to detect dubbed/mismatched audio or off-screen speakers, and flag when the selected face isn't speaking.
  2. **Lightweight Active Speaker Detection (`Light-ASD`)** (~2–5 MB, fast on GPU/CPU): Marks exactly when the selected face is actively speaking vs silent/background chatter.
  3. **Optional genuine AV-ASR checkpoint (`VSRiW LRS3_AV_WER0.9`)**: Reuses the installed ESPnet Conformer stack (~`1.5 GB`, `0.9%` LRS3 WER) for noisy English audio-visual fusion.
- **Phase 7**: Multi-speaker diarization, neural target-speaker audio separation (AV-SepFormer), and multilingual `mWhisper-Flamingo` (after decoupling AV-HuBERT from `fairseq`).

---

## 12. Recognition Quality Presets

| Preset | Exact Steps | Models Required | Extra Download | Est. VRAM | Overhead vs Current | Best For / Little Benefit |
|---|---|---|---:|---:|---:|---|
| **FAST** | Global-grid `fps=25`, 640px proxy detect + native ROI crop, single pass `beam_size=10`, basic VSAD + repetition check | Installed Auto-AVSR (or Whisper `beam=1`) | **0 B** | ~1.2 GiB (lip) / ~9.8 GiB (audio) | **~0.55×** (nearly 2× faster) | Quick drafts & long clips. Little benefit on hard/ambiguous speech. |
| **BALANCED** *(Default)* | Global-grid `fps=25`, native ROI crop, pause-adaptive 4–10 s windows, `beam_size=40`, full VSAD + repetition/entropy/margin confidence scoring, auto-retry only `Low`/`Unclear` cues with `hflip` | Installed Auto-AVSR / Whisper | **0 B** | ~1.5 GiB (lip) / ~10.3 GiB (audio) | **~1.0–1.25×** | Everyday use; best speed/accuracy/reliability balance. |
| **ACCURATE** | Everything in `BALANCED` + mandatory `hflip` TTA + overlapping shifted-window pass (`±80 ms`) + beam/ROVER candidate consensus + optional stronger checkpoint (`VSRiW LRS3_V_WER19.1` or `LRS3_AV_WER0.9`) | Installed + optional VSRiW checkpoint | **0 B** (or ~1–1.5 GB optional) | ~1.6–2.5 GiB | **~2.5–3.5×** | Short critical clips (1–20 s) with clear frontal faces. Little benefit on tiny/blurry/profile mouths where visual evidence is absent. |

---

## 13. Accuracy Benchmark Design (Evaluation Plan)

### Representative Evaluation Set (30–50 short clips, verified human transcripts — never Whisper pseudo-GT)
- **Categories (3–4 clips each)**: clear frontal EN, 30–60° side profile, low-res (`< 25 px` mouth), fast speech, slow/articulated speech, partial hand/mic occlusion, dim/backlit lighting, diverse speakers, silent facial movement, smiling/laughing/chewing (ground truth = empty), AI-generated talking video, noisy/music audio, multi-face scenes.
- **Public datasets & licenses** [P]:
  - **LRS3** (TED/TEDx): CC BY-NC-ND 4.0 (academic/non-commercial, requires access form).
  - **LRS2** (BBC): BBC non-commercial academic agreement.
  - **GRID**: Non-commercial academic corpus (constrained 6-word grammar).
  - **MuAViC**: Multilingual (9 langs), non-commercial research.
  - **Practical local alternative**: Curate a local `plugins/studio/.lipread/eval/` suite of Creative Commons / public-domain / user-recorded clips with manually verified `.txt` transcripts so every Phase 6 change can be regression-benchmarked offline without dataset license blockers.
- **Metrics**: WER, CER, **Hallucination Rate on Non-Speaking Clips** (false-positive words/min), **Boundary Stability** (mean WER between `t` and `t ± 40 ms`), Usable Face Coverage %, Subtitle Timing Error (ms), Real-Time Factor (RTF), Peak VRAM (MiB).

---

## 14. Model Management & Architecture Compatibility

- Keep **all** recognition inference inside the existing subprocess boundary (`lipread.py --worker`) so VRAM is freed immediately on completion/cancellation and WanGP core stays untouched.
- Extend `GET /api/video/lipread/status` with a per-model registry (`models: {auto_avsr, vsriw_en, vsriw_av, light_asd, whisper_large_v3}`) reporting `status` (`ready`/`missing`/`partial`), exact verified `download_bytes`, SHA-256 verification, and explicit confirmation popup before download.
- **Dependency isolation**:
  - `VSRiW` and `Light-ASD` reuse the existing WanGP PyTorch + `.lipread/deps` MediaPipe environment (no extra venv needed).
  - Any `fairseq`-dependent model (`AV-HuBERT`, unmodified `Whisper-Flamingo`) must **not** be installed into WanGP's main Python env; either port the encoder to pure PyTorch or use an isolated venv under `.lipread/venv/`.

---

## 15. Proposed Phased Implementation Roadmap

| Phase | User Benefit | Key Technical Changes | Likely Files | Extra Deps / Downloads | Complexity | Perf Impact | Key Risks | Acceptance Criteria |
|---|---|---|---|---|---|---|---|---|
| **6A — Preprocessing & Stability** *(Start here)* | Consistent transcripts when nudging start/end handles; sharper mouth crops on HD/4K video | Global `t=0` `fps=25` resampling; 640px proxy detect + native-res `VideoProcess` crop; native mouth px & pose metrics | `lipread.py`, `lipread_tracking.py`, `test_studio.py` | None / **0 B** | **Low** | ~0–10% CPU | Higher RAM on 4K (cap native decode at 1080p) | `±10 ms` start shift produces `0` interior frame diffs; `8.630` vs `8.640` stability improved; all tests pass |
| **6B — Hallucination Reduction & VSAD** | Fewer fabricated sentences & repetition loops on silent/expression/music clips | Multi-feature VSAD (syllabic oscillation + CTC non-blank density), n-gram repetition-loop detector (lip + Whisper), structured status (`no_speech`, `insufficient_visual`, `uncertain`) | `lipread.py`, `lipread_tracking.py`, `lipread_segment.py`, `test_studio.py` | None / **0 B** | **Low–Med** | <2% | Over-filtering quiet valid speech -> tune against eval set | >= 80% drop in false speech on silent/smile/music clips; repetition loops flagged; zero loss on clear frontal clips |
| **6C — Confidence Indicators & Selective Retry** | Users see which cues are trustworthy, why, and can retry weak ones | Expose `hyp.score/tok`, beam margin, CTC entropy, mouth px, coverage; 5-level badge + tooltip; per-cue / low-confidence retry action | `lipread.py`, `lipread_tracking.py`, `api.py`, `web/js/lipread.js`, `lipTimeline.js`, `studio.css`, `test_studio_ui.py` | None / **0 B** | **Medium** | 0% (free signals) | UI clutter -> reuse compact pill + tooltip | Confidence metadata persisted in drafts; retry updates only target cues; Playwright + backend tests pass |
| **6D — Quality Presets (`FAST` / `BALANCED` / `ACCURATE`)** | Fast previews on long videos or high-effort multi-pass consensus on tough clips | `FAST` (`beam=10`), `BALANCED` (`beam=40` + selective `hflip` retry), `ACCURATE` (`hflip` + shifted-window consensus) | `lipread.py`, `lipread_tracking.py`, `api.py`, `index.html`, `lipread.js`, `test_studio*.py` | None / **0 B** | **Medium** | 0.55× / 1.1× / 2.8× | Preset drift / unclear UX | Measurable speed/VRAM separation across presets; `ACCURATE` improves stability on benchmark set |
| **6E — Optional Stronger / AV Models (`VSRiW` + `Light-ASD`)** | Genuine noisy audio-visual fusion (`0.9%` LRS3 WER) & active speaker detection on multi-face clips | On-demand model manager (`VSRiW LRS3_AV_WER0.9`, `LRS3_V_WER19.1`, `Light-ASD`), confirmation popup, SHA-256 verification | `lipread.py`, `lipread_tracking.py`, `lipread_jobs.py`, `api.py`, `lipread.js`, `test_studio*.py` | None / ~`5 MB` (`Light-ASD`), ~`1–1.5 GB` (`VSRiW`) | **Med–High** | +0.2–0.5× RT | Non-commercial model license notice; AV sync drift | Active speaker filtering eliminates off-screen speech in multi-face clips; AVSR beats Whisper on noisy audio |
| **6F — Multilingual Visual (`ViSpeR` / `VSRiW` EU/ZH)** | Optional non-English lip reading (Arabic, Chinese, FR/ES/IT/PT) | Verify `ViSpeR` / `VSRiW` checkpoints & licenses, add language-specific VSR model selector | Same + `lipread_segment.py` | Per-model (~1 GB) | **High** | Similar | Unverified Arabic VSR quality on real-world video | Verified WER & RTL subtitle rendering on curated test clips |

### Recommended First Implementation Phase
Start with **Phase 6A + 6B** together (zero new downloads, zero new dependencies, lowest risk, highest immediate real-world impact): fix the `fps=25` phase-shift instability, upgrade to native-resolution mouth cropping, extract the already-computed Auto-AVSR decoder/CTC scores, and add repetition-loop + VSAD hallucination gating.

---

## 16. Sources & Direct Links

- **Auto-AVSR (installed)**: https://github.com/mpc001/auto_avsr · Checkpoint: https://huggingface.co/PLB/vsr_trlrs2lrs3vox2avsp_base
- **VSRiW (Multilingual VSR & AV-ASR)**: https://github.com/mpc001/Visual_Speech_Recognition_for_Multiple_Languages
- **AV-HuBERT**: https://github.com/facebookresearch/av_hubert · https://facebookresearch.github.io/av_hubert/
- **RAVEN / BRAVEn**: https://github.com/ahaliassos/raven
- **SynthVSR (paper)**: https://arxiv.org/abs/2304.07287
- **Whisper-Flamingo / mWhisper-Flamingo**: https://github.com/roudimit/whisper-flamingo
- **MuAViC**: https://github.com/facebookresearch/MuAViC
- **Llama-AVSR**: https://github.com/umbertocappellazzo/Llama-AVSR
- **VSP-LLM**: https://github.com/Sally-SH/VSP-LLM
- **ViSpeR (multilingual incl. Arabic)**: https://github.com/YasserdahouML/visper
- **Light-ASD / TalkNet-ASD**: https://github.com/Junhua-Liao/Light-ASD · https://github.com/TaoRuijie/TalkNet-ASD

---

## 17. Unknowns & Remaining Questions

1. **Ground-truth evaluation set**: Should we assemble a small local curated benchmark set (e.g., 10–20 short clips with verified transcripts, including Arabic if desired) before Phase 6A/6B tuning so we measure real WER/hallucination deltas instead of relying on two clips?
2. **Non-commercial model licenses**: Most open-source VSR/AVSR checkpoints (`Auto-AVSR`, `VSRiW`, `AV-HuBERT`, `Whisper-Flamingo`) inherit non-commercial academic dataset terms (LRS2/LRS3). Are on-demand optional downloads with a license note acceptable for Studio Dev?
3. **Arabic visual-only priority**: Should **Phase 6A–6D** focus on English visual accuracy + hallucination/confidence + `Light-ASD`/`VSRiW` AVSR first, and verify `ViSpeR` Arabic visual-only weights afterward, or should we inspect `ViSpeR`'s Hugging Face weights immediately before starting 6A?
