# puppet: programmatic 2D presenter (no Cubism)

An in-house Live2D-style puppet built straight from the layered PSD of the
leon_v3 presenter, driven by audio and an idle-behaviour generator instead of
face tracking. No `.moc3` and no Cubism Editor: meshes and keyforms are made in
code, and a small WebGL2 page renders them.

## One command

```bash
python -m content_farm.puppet demo \
  --psd /Users/lileon/project/content-farm/output/20261202_live2d_presenter/presenter_s814716037_draft.psd \
  --audio voice1.wav --audio voice2.wav \
  --out output/puppet_mvp/puppet_demo.mp4
```

In a worktree, prefix with `PYTHONPATH=src` (the shared `.venv` points at the
main checkout). The result is a 1080x1920 mp4 with the voice muxed. Working files
go to `<out stem>_work/web/` (bundle, page, `voice.wav`, `track.json`); to replay
the same performance live in a browser:

```bash
python -m http.server -d output/puppet_mvp/puppet_demo_work/web 8765
```

then open `http://127.0.0.1:8765/index.html?track=track.json&audio=voice.wav` and press play.

`python -m content_farm.puppet build --psd X --out DIR` only writes the bundle.

## Pipeline

| Step | Module | What it does |
|---|---|---|
| PSD | `psd_layers.py` | pixel layers as padded RGBA, clipping masks resolved; `bleed_under` grows the body under the arm-pose cut so no seam shows |
| Mesh | `mesh.py` | alpha contour (simplified, resampled) + interior grid, Delaunay, drops triangles that bridge gaps |
| Rig | `rig.py`, `keyforms.py` | draw order, deformers, per-layer keyforms; parameter IDs are the Live2D rig contract (`presenter_live2d.RIG_PARAMS`) plus `ParamHair*`, `ParamMug`, `ParamPet` |
| Motion | `behavior.py`, `physics.py` | idle (blinks, breath, sway, glances), speech (mouth from loudness, vowel shape per syllable, nod, brows), scripted acts, hair springs |
| Bundle | `bundle.py` | `puppet.json` + `tex/*.png` (format documented in the module) |
| Render | `web/puppet.js`, `render.py` | WebGL2 page; headless Chromium capture piped to ffmpeg |
| Check | `evaluate.py` | the same deformation maths in Python, used by the tests |

### How a frame is posed

1. Each layer's rest vertices get keyform offsets summed over parameters
   (linear between keys, Live2D-style additive).
2. Then the deformer chain: `head` (tilt `ParamAngleZ` about the neck, rides up
   with breath) inside `body` (lean `ParamBodyAngleZ` about the hips, shift
   `ParamBodyAngleX/Y`).
3. Opacity rules and the arm-pose switch decide what is visible; the iris is
   clipped to the eye white with the stencil buffer.

Keyforms in this MVP:

- **Head turn X/Y**: each head vertex gets a depth from an ellipsoid fitted to
  the head plus a per-layer offset (`rig.LAYERS`): back hair < face < eyes/brows
  < bangs. Rotating about the head axis gives parallax. 10 deg at +-30.
- **Blink**: white/iris/lash squash onto a curved lid line; the `eyes_closed`
  patch fades in for the last 12%. `eyes_smile` patch for `ParamEye*Smile`.
- **Eyeballs**: iris translation, clipped.
- **Mouth**: `mouth_a_skin` as the base, `mouth_closed_line` fades out while
  an open mouth grows from a slit (`ParamMouthOpenY`). `ParamMouthForm` picks
  which open mouth shows: `o` (< -0.25), `a` (middle, also narrows/widens) or
  `smile` (> 0.25); speech sets it per syllable from the vowel.
- **Brows**: raise/lower. **Breath**: chest band rises and widens.
- **Hair**: `ParamHairFront/Side/Back` swing tips, roots fixed; values come
  from damped springs fed by head/body angles (lag + overshoot + tilt hang).
- **Arms**: `ParamArmR` picks a pose layer (0 down, .25 palms, .5 chin,
  .75 point, 1 wave); `ParamArmL` (cheer) and `ParamMug` are overrides drawn
  on top. A pose change is an in-between, not a pop: the old arm swings down to
  the down pose and fades, then the new arm swings up from it (0.15 s each).
  `poses.py` measures each swing from where a pose layer differs from
  `arm_down` (the arm), the shoulder and the angle between the arms. The arm is
  cut out into its own `<pose>_limb` layer (the hole in the torso is filled
  from `arm_down`) and turns rigidly with a `@swing` keyform, so nothing
  stretches; the limb is drawn with its pose (`member_of`) and shares its fade.
- **Hand wave**: `ParamHandWave` -1..1 rocks the open hand of the wave pose
  about the wrist; `behavior.hand_wave_track` drives it at 2.2 Hz while the
  wave pose is up.

## Tuning

Everything is data in `rig.py` (depths, opacity rules, hair amplitudes, angle
ranges) and constants at the top of `behavior.py` / `physics.py`. Rebuild with
`build` or `demo`; the page needs no build step.

## Known limits

- Big head turns show the flat 2D art (hair_back fill, cheek edge); kept at 10 deg.
- Swings rotate the drawn arm as one piece about the shoulder, so the elbow does
  not bend mid-swing and small swings (palms) are close to a fade. Drawn
  in-between poses (`output/puppet_mvp/inbetween/make_jobs.py`, not generated
  yet) would give a real arc. Only the wave pose moves its hand; `arm_pet` is
  not rigged.
- The cheer pose art is cut at the left of its layer, visible with body lean.
- Not in this MVP: LLM brain with emotion tags, cat detection, OBS output. The
  page already follows the presenter frame protocol (`window.renderFrame`), so
  it can also become a `kind` in `assembly/edit/presenter_render.py`.
