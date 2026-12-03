---
name: assembly
description: Assemble final video from voice + visual + subtitles using FFmpeg
allowed-tools: Bash, Read, Glob
argument-hint: "[run-dir] [assembly_timeline|assembly_edit|assembly|template]"
disable-model-invocation: true
---

Assemble the video in: $ARGUMENTS

## Prerequisites

- `$0/script.json` must exist
- `$0/audio/scene_*.mp3` must exist

**Standard mode:** `$0/visual/scene_*.mp4` must exist
**Timeline mode:** `$0/visual/MM:SS~MM:SS.mp4` clips must exist + `$0/audio/full.mp3`

## Execution

Parse arguments:

```bash
# Timeline assembly (default — portrait 1080x1920)
.venv/bin/python scripts/run_stage.py --stage assembly_timeline --run-dir "$0"

# Edit template (opt-in, long-form): timeline base + titles/cards/tags/stickers + SFX
.venv/bin/python scripts/run_stage.py --stage assembly_edit --run-dir "$0"
# Same edit, rendered by HyperFrames (needs Node/npx; keeps an editable project)
.venv/bin/python scripts/run_stage.py --stage assembly_edit --edit-backend hyperframes --run-dir "$0"

# Standard assembly (scene-based, legacy)
.venv/bin/python scripts/run_stage.py --stage assembly --run-dir "$0"

# Template mode (materials pipeline)
.venv/bin/python scripts/run_stage.py --stage template --run-dir "$0"
```

**Default is timeline assembly.** Use `assembly_timeline` unless explicitly asked for standard mode or the edit template.

## Edit template (`assembly_edit`)

Opt-in pass on top of the timeline base, writing `$0/assembly/edited.mp4` (`draft.mp4` is untouched). The edit:

- Applies a slow push-in on every clip.
- Blurs and darkens the background behind section titles and cards.
- Animates the overlays.
- Adds synthesized whoosh, pop and click SFX under the voice.
- Fades out at the end.

Beats come from `$0/edit_plan.json`. When the file is missing, the first run writes a default plan with one section title per chapter. Edit the file and re-run.

```json
{"beats": [
  {"type": "section_title", "text": "為什麼這麼密？", "at": {"scene": 4}, "duration": 2.5},
  {"type": "stat_card", "label": "便利商店密度", "value": "每 2,000 人 1 間", "sub": "全球第一", "at": {"scene": 1, "cue": "平均"}},
  {"type": "duo_card", "label": "比較", "left": ["台灣", "超商更多"], "right": ["新加坡", "密度 10 倍"], "at": {"scene": 4, "cue": "新加坡"}},
  {"type": "tag", "text": "1980・7-ELEVEN 來台", "at": {"seconds": 29.3}},
  {"type": "sticker", "emoji": "⏰", "at": {"scene": 8, "cue": "八小時"}}
]}
```

- `at` takes exactly one of the following:
  - `seconds`: an absolute time.
  - `scene`: the start of that scene, plus an optional `cue` phrase. The cue is looked up in that scene's subtitles, written with Arabic numerals. If it isn't there, it is estimated from the narration text and a warning is logged.
- `duration` defaults: titles 2.5 s, stickers 2 s, everything else 3 s; maximum 30 s.
- Validation errors and unknown scenes name the beat index and stop before rendering.
- Placement:
  - Titles and cards are centred.
  - Tags sit left at about 64% of the frame height, above the subtitles.
  - Stickers sit top-right.

### Presenter (optional, native backend only)

Add a `presenter` block to put a lip-synced VRM character in a bottom corner:

```json
{"presenter": {"model": "output/20261117_editing_replica_demo/presenter/stage.vrm",
               "side": "right", "height": 0.62, "framing": "upper"},
 "beats": [...]}
```

- `model`: a `.vrm` file, absolute or relative to the run dir, then the repo root. A missing file stops the stage before rendering.
- `side`: `right` (default) or `left`. `height`: share of frame height, 0.3–0.9. `framing`: `upper` (waist-up) or `full`.
- The mouth follows the voice loudness, the character blinks and breathes, and reacts to beats: titles and stickers → happy, cards → surprised then relaxed.
- While a title or card is on screen, the presenter slides toward its edge and fades. Stickers move to the opposite side; with `side: left`, tags move right.
- Gestures play automatically from beats: titles → `wave`, stat cards → `think` then `nod`, duo cards → `shrug`, stickers → `clap`. Between gestures the presenter sways gently.
- `cues` (optional) add gestures and meme expressions at chosen moments. They are anchored like beats and override the automatic gestures:

  ```json
  "cues": [
    {"action": "serious_study", "expression": "serious", "at": {"scene": 3, "cue": "經濟"}, "duration": 3.5},
    {"expression": "shock", "at": {"seconds": 41.0}}
  ]
  ```

  - `action`: `sway`, `clap`, `think`, `serious_study` (hands clasped under the chin), `point` (toward the content), `nod`, `shrug`, `facepalm`, `wave`, `cheer`.
  - `expression`: `smug`, `serious`, `shock`, `dead_eye`, `wink`, `cry`, `pout`, `sparkle`, `confused`. Each mixes VRM expressions and adds manga symbols such as sweat drops, anger marks, sparkles, tears, gloom lines, "?" and blush.
  - A cue needs at least one of the two. `duration` is 0.5–10 s (default 2.5). `serious_study` without an expression implies `serious`.
  - A bad scene or cue names the cue index (`presenter cue N`) and stops before rendering.
- The renderer adds rim light, soft shadows, procedural fabric normal maps and bolder lashes at load time, so the VRM file needs no changes.
- **Live2D models**: set `model` to a `.model3.json`. All files it references must sit in its folder. Cues, gestures and meme expressions work the same.
  - Motion is mapped in Python (`presenter_live2d.frame_params`) to the parameters in `RIG_PARAMS` (the rig contract: `output/20261202_live2d_presenter/live2d_rig_contract.md`). Parameters the model lacks are skipped, and a warning lists them.
  - Manga symbols the model doesn't draw itself are composited in 2D around the drawable whose id contains `face`.
  - Needs `CF_LIVE2D_CORE` set to the path of `live2dcubismcore.min.js`, which you download from Live2D after accepting their licence. Without it the stage stops before rendering.
  - The first run clones the Cubism Web Framework at a pinned tag and bundles the page with esbuild into `~/.cache/content-farm/presenter_live2d/`. It needs git and npm.
- Needs the `browser` extra (Playwright) and Node/npm. The first run installs the pinned three.js packages into `~/.cache/content-farm/presenter_web/` (override with `CF_PRESENTER_CACHE`).
- Frames render at about 35 fps on GPU, so a 10-minute video adds roughly 9 minutes.

### Backends (`--edit-backend`)

Both read the same `edit_plan.json` and place every beat at the same time and position.

- `native` (default): numpy + ffmpeg. Subtitles are burned in with the orientation's ASS preset.
- `hyperframes`: writes an HTML project to `$0/assembly/_hyperframes/` and renders it with the HyperFrames CLI, pinned in `hf_render.HYPERFRAMES_VERSION`.
  - Runs through `npx --yes`, so the first run downloads the package.
  - Telemetry is turned off with `HYPERFRAMES_NO_TELEMETRY=1` and `DO_NOT_TRACK=1`.
  - Captions are drawn from the SRT inside the project.
  - Titles shrink to fit the frame width.
  - The project can be opened in the HyperFrames desktop app or `npx hyperframes preview` for hand edits, then re-rendered.

## Output Format

- **Portrait (1080x1920)** — default output for YouTube Shorts
- Landscape source images/videos are centered with black bars top/bottom
- Portrait sources used as-is

## Subtitles

- Rendered via SRT→ASS conversion with `PlayResX:1080` / `PlayResY:1920`
- `Alignment=5` (center of screen), `FontSize=78`, Bold
- Max ~13 Chinese characters per line to avoid overflow
- Line breaks must be at punctuation or semantic boundaries, never mid-word/number
- Numbers like 2031, 2028, 500克 must stay on the same line

## Pre-Assembly Checklist

Before running assembly, verify subtitles:
- [ ] Subtitle timing matches audio (generate a draft check video if needed)
- [ ] Numbers in narration are written in Chinese for TTS (二零三一) but Arabic in subtitles (2031)
- [ ] Lines are short enough (~13 chars) for portrait display at FontSize=78

## Verify

Check `$0/assembly/draft.mp4` (timeline), `$0/assembly/edited.mp4` (edit template) or `$0/assembly/*.mp4` (standard).
