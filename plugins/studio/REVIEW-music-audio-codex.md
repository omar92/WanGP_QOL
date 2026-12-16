# WanGP Studio music and audio review

Static review, 16 December 2026. Ranked by lost workflows and silent changes to user intent. No implementation changes or inference tests. Paths starting with ../../ are relative to Studio. JSON describes shipped starting values. Handler declarations and shared API behavior determine which settings are meaningful at runtime.

## Ranked findings and plan

### 1. High — Voice design and speaker selection are missing

Speech offers text and one recording. The only secondary text box is Music style. The client sends alt_prompt only for music and the service only explicitly applies it there. Neither model_mode nor alt_prompt is a general Advanced field (web/index.html 89–90, web/js/app.js 251–252, 1080–1082, 6582–6588, service.py 108–124, 1888–1904).

Qwen3 VoiceDesign needs words and a separate voice description. CustomVoice defaults to serena and uses instructions for delivery. VoiceDesign defaults to auto language. A sample voice description in JSON is no substitute for user input. MOSS TTS uses English in alt_prompt, while IndexTTS 2.5 starts in EN and Chatterbox in en. See ../../models/TTS/qwen3_handler.py 252–302 and corresponding defaults.

Render the handler's secondary prompt and model_modes choices with their own labels, required state and help. Preserve spoken text separately. Carry both values through request validation, presets and gallery reuse. Test two speakers reading identical text and VoiceDesign with a custom description.

### 2. High — One recording and automatic mode inference hide distinct workflows

Studio has one audio_guide slot. audio_drive tests for any choice containing A. The shared helper selects the first matching mode, then Studio can force literal A or reset unguided audio to 0 or empty. Speech also runs the helper. A single reference therefore can work. Users cannot select the remaining modes (web/js/app.js 53, 251–252, service.py 630–633, 1795–1799, 1880–1904, ../../shared/api.py 101–110).

| Family | Lost choice or input |
|---|---|
| ACE-Step 1.5 | A covers a source using original lyrics. B transfers timbre via audio_guide2. AB needs both. Generic variation hides that distinction. |
| DramaBox | A, AB, ABD condition one to three speakers. Flag 0 independently removes unexpected words and is on in JSON. There is no toggle. Preserve it when changing speaker count. |
| Scenema | A2, AB2, ABD2 convert up to three voices. Keep the conversion flag. |
| Stable Audio 3 | First match AE edits. AI needs an inpaint interval. AC needs total duration longer than the source. Custom interval fields alone cannot activate AI. |
| ACE Music Flash | 0 generates a score, 2 generates directly, 1 takes an ABC score, A derives one from audio. Missing manual score input and refine/keep style choice. |
| YuE2 | Standard instrumental mode 3 needs a mode choice. Hum requires a recording and offers continuation or transcription only via model_mode. |

Use declared choices and independent options, validate required slots and discard stale recordings on mode changes. Restore exact flags and roles instead of collapsing saved jobs into variation or voice reference (service.py 2698–2701). Test each row with and without required inputs.

Evidence in ../../models/TTS/ace_step_handler.py 351–376, stable_audio3_handler.py 173–204, ace_music/sources.py 7–26, yue2/yue2_handler.py 38 and 216, and ../../models/ltx2/ltx_audio_tts_handler.py 185–197 and 296–309.

### 3. High — Blank negative prompt overrides useful defaults

DramaBox ships a negative prompt addressing robotic delivery, noise and distortion. Stable Audio 3 also ships a nonempty negative. The ordinary blank form sends an empty string and the service writes it over any preset value whenever negatives are enabled (web/js/app.js 3338, service.py 1538–1556). This is an explicit empty override at the Studio boundary. Downstream behavior was not rendered.

Distinguish untouched, explicitly cleared and edited. Display the effective default and offer reset. Test all three states with and without a preset. Keep negatives hidden for ACE-Step and MiniMax Music 3, whose handlers disable them.

### 4. High — Stable Audio edit strength starts wrong and reads backwards

All three stable_audio3 JSONs set audio_scale to 0.9. Studio initializes and restores missing values at 0.5, appropriate for ACE-Step. Variation sends the slider even untouched. Stable Audio calls it Edit Noise Level and higher values change more of the source. Source audio strength suggests stronger preservation (web/index.html 103–104, web/js/app.js 1082, 3752, service.py 632, 1903–1904).

Use audio_scale_name and the selected model's effective default. Show the number and direction, validate bounds server-side and restrict to applicable modes. Test switching ACE → Stable → ACE, including an explicit zero.

### 5. Medium — Duration leaks across models and loses automatic semantics

The number input keeps any still-valid prior value. A 20-second ACE v1 value can survive a switch to a 120-second model. A blank becomes zero through Number(), and saved zero becomes blank through ||. Preset duration is copied only for music and only when truthy. The generic approximate-seconds readout can show zero seconds for automatic dialogue (web/js/app.js 1080, 1183, 3751, 5877–5879, 6589–6594). The service checks range but not increment (1881–1887).

Initialize per model from effective settings, preserve explicit zero via nullish handling, omit blank overrides and honor increments. Distinguish automatic, target, maximum and continuation total. Test DramaBox auto and half seconds, MiniMax early endings and speech caps. Preserve models without duration_slider.

### 6. Medium — Advanced misses audio-specific guidance and sampling controls

Studio already builds custom_settings and curated scalar controls (service.py 907–978). Steps and CFG are available when defaults and gating permit. Solver choices come from sample_solvers. Do not duplicate these controls.

- DramaBox audio_guidance_scale defaults to 1.5. Studio gates it on audio_guidance, absent in the inspected handler block. Check the merged model definition. Guidance Rescale (alt_scale 0–1, default 0) is absent from the curated list. Generic CFG allows 0 where DramaBox requires at least 1. duration_multiplier 1.1 is already eligible through custom settings (ltx_audio_tts_handler.py 275–296, 450–495).
- ACE-Step 1.5 declares LM guidance (alt_guidance_scale 2.5), temperature 0.85, top_p 0.9 and top_k 0 separately from diffusion CFG (ace_step_handler.py 345–364, 652–660). No corresponding curated controls.
- Expose supported temperature, top_k, top_p and pause_seconds per model. IndexTTS 2.5 uses 0.8/30/0.8 and 0.2 s, MOSS uses 1.7/25/0.8 and 0.2 s, Zonos3 Mini uses 0.75/80/0.69 and 0.3 s. HeartMuLa sets temperature 1. Respect custom controls such as speech speed and exaggeration.
- Avoid generic quality scaling on non-diffusion placeholders. Chatterbox has 0 steps, Fish Drama3 and MOSS have 1. Where unlocked, Studio uses a fallback of 20 for zero and a fast minimum of 4 (service.py 1566–1571). Gate on actual inference support and test effective overrides.

### 7. Medium — Scheduler and shift need explicit compatibility checks

ACE v1 JSON uses scheduler_type=euler. Its handler maps legacy scheduler values to sample_solver and declares solvers (ace_step_handler.py 407, 682, 709). Verify the normalized dropdown and round trip before adding anything. ACE 1.5 JSON contains shift=1 and scheduler_type=euler. Studio exposes flow_shift and sample_solver, with no explicit mapping for shift. The JSON alone does not prove adjustable runtime shift or scheduler support. Trace the installed sampler before exposing either. Do not alias shift to flow_shift by name alone.

### 8. Lower — Prompt guidance is too generic

Music always asks for lyrics or [Instrumental]. Speech only asks for words. Provide handler examples for HeartMuLa genre tags, ACE cover lyrics, DramaBox quoted dialogue with Speaker N blocks and Scenema cues. Explain whether a recording supplies voice, melody or editable audio. Let users explicitly clear preset style (service.py 1896 uses a truthy fallback).

## Baseline for regression checks

From ../../defaults/*.json. Compare fresh selection, model switch, preset, submitted settings and gallery reuse. Values below are baselines, not claims that every control is missing.

| Model | Seconds | Steps | CFG | Other |
|---|---:|---:|---:|---|
| ACE-Step v1 | 20 | 60 | 7 | Euler, scale 0.5 |
| ACE-Step 1.5 including XL and Turbo LM variants | 120 | 8 | 1 | Euler, shift 1, scale 0.5 |
| ACE Music v1 Flash | 120 | 16 | 1 | ab3, temperature 1, top_k 100, top_p 0.95 |
| MiniMax Music 3 | 30 | 30 | 1.7 | Maximum duration, style plus lyrics |
| YuE2 and Hum | 120 | 32 | 1 | Source 0 and A respectively |
| Stable Audio 3 Medium / Small / Small SFX | 60 / 30 / 8 | 8 | 1 | pingpong, scale 0.9 |
| DramaBox | 0 auto | 30 | 2.5 | Audio guidance 1.5, rescale 0 |
| Scenema | 120 | 8 | 1 | Separate voice conversion settings |
| Qwen3 TTS variants | 30 | — | — | Speaker or language depends on variant |

Start with request-level tests for modes, prompts and untouched defaults. Then verify browser state after switching and restoring models. Finally audition short samples for voice identity, edit strength and duration behavior. No GPU results are claimed here.
