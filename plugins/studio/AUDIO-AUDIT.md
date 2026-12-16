# Audio and Speech settings audit

Studio Dev v0.49.1 · WanGP 21.32 · 2026-12-16

## Scope and evidence

The native session returned 38 audio-output entries. Two are transcription engines (`nemotron_transcribe` and `nemotron_transcribe_q4`). Studio excludes them from generation. The table covers the other 36, including variants without local weights. Availability is the native catalog snapshot for this machine. Only the rows marked available were rendered.

For each row, the audit compared Studio fields with WanGP's visible extra settings, source choices and custom definitions. The browser loaded all 36 models, checked for missing model settings controls and verified that text-only requests could reach Generate. It checked nonblank field defaults and choice values against Studio validation. All 118 source combinations passed request preparation with temporary WAV and ABC inputs. This checks input routing and required fields through the API schema and service. It does not establish output quality or whether every pipeline honors every value.

| GPU check | Observed WAV | Recreate check |
|---|---|---|
| ZONOS3 Mini | 1.67 s at 44.1 kHz | Restored temperature 0.74, Top K 78, Top P 0.68 and built-in voice settings. Native export omitted Top K and Top P. |
| MiniMax Music 3 | 4.99 s at 44.1 kHz | Restored instrumental prompt, soft solo piano style, 30 steps and CFG 1.7. |
| MiniMax H3 TTS | 5.17 s at 32 kHz | Recovered 5 seconds from frame-aligned media metadata. The original off-grid value failed submission before correction. |

All four files had readable WanGP settings and nonzero signal variance. Recreate loaded the files through Studio's settings service and browser restoration, then the next payload passed request preparation with seed 42 and a five-second target on desktop and narrow embedded layouts. The next payload was validated without resubmission. Listening confirmed spoken words from ZONOS3 and instrumental music from MiniMax Music 3. The first H3 clip contained music instead of the intended speech. The H3 pipeline treats free text as a general audio description. A second H3 render with `Speaker 1: [English] Welcome to the studio.` produced a 1.54-second spoken line at 32 kHz. Listening confirmed the scripted words.

## Model checklist

Source codes are native values. **text** means the empty source code. A, B and D identify recording slots one, two and three. Other characters are model-specific. **alt** is the secondary text field, **mode** selects a speaker, language or planning mode, **option** represents an independent model checkbox. Strength and inpaint controls depend on source mode. Fixed steps may appear as a readout. Seed, batch, presets and applicable LoRAs are shared controls.

| Model | Section | Native availability | Source modes and composer fields | Model settings |
|---|---|---|---|---|
| ace_music_v1_flash | audio | missing | 0, 2, 1, A, duration, mode, alt | bpm, keyscale, timesignature, target_duration, save_score, temperature, top_k, top_p, num_inference_steps, guidance_scale (fixed), sample_solver |
| ace_step_v1 | audio | missing | text, A, duration, alt, strength | num_inference_steps, guidance_scale, sample_solver |
| ace_step_v1_5 | audio | missing | text, A, B, AB, duration, alt, strength | bpm, keyscale, timesignature, language, alt_guidance_scale, temperature, top_k, top_p, guidance_scale (fixed) |
| ace_step_v1_5_turbo_lm_0_6b | audio | missing | text, A, B, AB, duration, mode, alt, strength | bpm, keyscale, timesignature, language, alt_guidance_scale, temperature, top_k, top_p, guidance_scale (fixed) |
| ace_step_v1_5_turbo_lm_1_7b | audio | missing | text, A, B, AB, duration, mode, alt, strength | bpm, keyscale, timesignature, language, alt_guidance_scale, temperature, top_k, top_p, guidance_scale (fixed) |
| ace_step_v1_5_turbo_lm_4b | audio | missing | text, A, B, AB, duration, mode, alt, strength | bpm, keyscale, timesignature, language, alt_guidance_scale, temperature, top_k, top_p, guidance_scale (fixed) |
| ace_step_v1_5_xl | audio | missing | text, A, B, AB, duration, alt, strength | bpm, keyscale, timesignature, language, alt_guidance_scale, temperature, top_k, top_p, guidance_scale (fixed) |
| ace_step_v1_5_xl_turbo_lm_0_6b | audio | missing | text, A, B, AB, duration, mode, alt, strength | bpm, keyscale, timesignature, language, alt_guidance_scale, temperature, top_k, top_p, guidance_scale (fixed) |
| ace_step_v1_5_xl_turbo_lm_1_7b | audio | missing | text, A, B, AB, duration, mode, alt, strength | bpm, keyscale, timesignature, language, alt_guidance_scale, temperature, top_k, top_p, guidance_scale (fixed) |
| ace_step_v1_5_xl_turbo_lm_4b | audio | missing | text, A, B, AB, duration, mode, alt, strength | bpm, keyscale, timesignature, language, alt_guidance_scale, temperature, top_k, top_p, guidance_scale (fixed) |
| auk | speech | missing | text, A, duration | num_inference_steps, guidance_scale |
| auk_flash | speech | missing | text, A, duration | guidance_scale (fixed) |
| chatterbox | speech | missing | text, A, mode | exaggeration, pace, temperature, guidance_scale (fixed) |
| dramabox_audio | speech | missing | text, A, AB, ABD, duration, option, negative | duration_multiplier, alt_scale, num_inference_steps, guidance_scale, audio_guidance_scale |
| fish_drama3 | speech | missing | text, A, AB, ABD, duration, alt | dialogue_cut_lines, dialogue_history_seconds, temperature, top_k, top_p, guidance_scale (fixed) |
| fish_drama3_int4 | speech | missing | text, A, AB, ABD, duration, alt | dialogue_cut_lines, dialogue_history_seconds, temperature, top_k, top_p, guidance_scale (fixed) |
| heartmula_oss_3b | audio | missing | text, duration, alt | temperature, top_k, guidance_scale |
| heartmula_rl_oss_3b_20260123 | audio | missing | text, duration, alt | temperature, top_k, guidance_scale |
| index_tts2 | speech | missing | A, AB, AB2, ABD2, duration, alt | temperature, top_k, top_p, pause_seconds, guidance_scale (fixed) |
| index_tts25 | speech | missing | A, AB, AB2, ABD2, duration, mode, alt | speech_speed, text_normalization, temperature, top_k, top_p, pause_seconds, guidance_scale (fixed) |
| kugelaudio_0_open | speech | missing | text, A, AB, ABD, duration | auto_split_every_s, temperature, pause_seconds, guidance_scale |
| minimax_h3_tts_ref2va_pruned | speech | available | text, A, AB, ABD, duration | num_inference_steps, guidance_scale, flow_shift, sample_solver, skip_steps_cache_type, skip_steps_multiplier, skip_steps_start_step_perc |
| minimax_music3 | audio | available | text, duration, alt | num_inference_steps, guidance_scale |
| moss_tts_local_v1_5 | speech | missing | text, A, AB, ABD, duration, mode, alt | temperature, top_k, top_p, pause_seconds, guidance_scale (fixed) |
| moss_tts_v1_5 | speech | missing | text, A, AB, ABD, duration, mode, alt | temperature, top_k, top_p, pause_seconds, guidance_scale (fixed) |
| omnivoice | speech | missing | text, A, AB, ABD, duration, mode, alt, option | auto_split_every_s, adjust_speed_to_max_duration, pause_seconds, num_inference_steps, guidance_scale |
| qwen3_tts_base | speech | missing | A, AB, ABD, duration, mode, alt | auto_split_every_s, temperature, top_k, pause_seconds, guidance_scale (fixed) |
| qwen3_tts_customvoice | speech | missing | text, duration, mode, alt | temperature, top_k, guidance_scale (fixed) |
| qwen3_tts_voicedesign | speech | missing | text, duration, mode, alt | temperature, top_k, guidance_scale (fixed) |
| scenema_audio | speech | missing | text, A2, AB2, ABD2, duration | vc_steps, vc_cfg_rate, pace, guidance_scale (fixed) |
| stable_audio3_medium | audio | missing | text, AE, AI, AC, duration, strength, negative | inpaint_start_seconds, inpaint_end_seconds, num_inference_steps, guidance_scale, sample_solver |
| stable_audio3_small | audio | missing | text, AE, AI, AC, duration, strength, negative | inpaint_start_seconds, inpaint_end_seconds, num_inference_steps, guidance_scale, sample_solver |
| stable_audio3_small_sfx | audio | missing | text, AE, AI, AC, duration, strength, negative | inpaint_start_seconds, inpaint_end_seconds, num_inference_steps, guidance_scale, sample_solver |
| yue2 | audio | missing | 0, 1, 12, A, A2, duration, mode, alt | save_score, temperature, top_k, top_p, num_inference_steps, guidance_scale |
| yue2_hum | audio | missing | A, duration, mode, alt | save_score, temperature, top_k, top_p, num_inference_steps, guidance_scale |
| zonos3_mini | speech | available | text, A, AB, ABD, duration, alt | voice, dialogue_voices, language, speaking_rate, temperature, top_k, top_p, pause_seconds, guidance_scale (fixed) |

## Corrections and limits

- Source routing now distinguishes reference-only voices from text-capable models. ACE Music and YuE2 expose the ABC file requirement only in the relevant source modes. The Music API accepts numeric score choices, and ACE-Step uses native defaults for missing planning and solver values.
- Studio hides unsupported controls and inactive inpaint times, applies native sampling ranges and restores missing metadata through local links. Fish Drama3 Top P is supported by its pipeline despite the missing slider declaration.
- The generation controls do not expose every engine tuning option. H3 exposes native Spectrum and First Block Cache options. Their performance and quality effects were not benchmarked. The enhanced player, editing, voice library and comparison work are outside Phase 0.

## Remaining verification

- The 33 missing model variants need real inference, including reference and score workflows. Native preparation alone cannot verify the effect of each setting.
- Audio formats, sample rates, channel counts, precision, memory and attention implementation remain under native output, engine or model control. Sol3 Tau applies to the Sol3 attention backend. This audit did not exercise that backend.
- Live prompt enhancement, third-party LoRAs, every preset, and cancellation or reconnection during real audio inference remain unverified. Browser tests use isolated sessions. The installed host was not restarted.
- Local source links retain omitted sampling and guidance overrides and requested duration. Older files and files copied without these links may lack that information. Recreate uses available metadata and model defaults.
