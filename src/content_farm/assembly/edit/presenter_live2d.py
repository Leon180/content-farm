"""Live2D presenter, pure parts: the rig contract and per-frame Cubism parameter values.

The same ``PresenterTracks`` that drive the VRM presenter (mouth, blink, beat
reactions, gestures, meme expressions) are mapped here to Cubism parameter IDs.
The browser page only applies the resulting dict, so all motion logic is tested
in Python. ``RIG_PARAMS`` is the contract a rigger builds the model against; a
model may implement a subset, the rest are dropped (``filter_params``).
"""

from __future__ import annotations

import json
import math
import os
from collections.abc import Callable, Mapping
from pathlib import Path, PurePosixPath

from content_farm.assembly.edit.presenter import PresenterTracks

FREE_PARAM_LIMIT = 30   # Cubism Editor FREE: max parameters per model
TAU = 2 * math.pi

# id -> (min, default, max). Standard Cubism IDs first, then the custom ones this pipeline needs.
RIG_PARAMS: dict[str, tuple[float, float, float]] = {
    "ParamAngleX": (-30, 0, 30), "ParamAngleY": (-30, 0, 30), "ParamAngleZ": (-30, 0, 30),
    "ParamBodyAngleX": (-10, 0, 10), "ParamBodyAngleY": (-10, 0, 10), "ParamBodyAngleZ": (-10, 0, 10),
    "ParamBreath": (0, 0, 1),
    "ParamEyeLOpen": (0, 1, 1), "ParamEyeROpen": (0, 1, 1),
    "ParamEyeLSmile": (0, 0, 1), "ParamEyeRSmile": (0, 0, 1),
    "ParamEyeBallX": (-1, 0, 1), "ParamEyeBallY": (-1, 0, 1),
    "ParamBrowLY": (-1, 0, 1), "ParamBrowRY": (-1, 0, 1),
    "ParamBrowLForm": (-1, 0, 1), "ParamBrowRForm": (-1, 0, 1),   # -1 furrowed .. +1 worried
    "ParamMouthForm": (-1, 0, 1), "ParamMouthOpenY": (0, 0, 1), "ParamCheek": (0, 0, 1),
    "ParamArmL": (0, 0, 1), "ParamArmR": (0, 0, 1),      # keyforms at ARM_POSE values
    "ParamHandL": (0, 0, 1), "ParamHandR": (0, 0, 1),    # keyforms at HAND_POSE values
    "ParamClap": (0, 0, 1),                              # with arms at chest: 0 apart .. 1 palms touch
    "ParamSweat": (0, 0, 1), "ParamTears": (0, 0, 1), "ParamGloom": (0, 0, 1),  # drawn symbol parts
}
# Driven when present but left out of the streaming-first contract (30-parameter budget, which also
# holds the hair physics outputs); a rig without them gets no warning.
VIDEO_EXTRAS = frozenset({"ParamClap", "ParamGloom"})
ARM_POSE = {"down": 0.0, "chest": 0.25, "chin": 0.5, "point": 0.75, "raised": 1.0}
HAND_POSE = {"open": 0.0, "fist": 1 / 3, "point": 2 / 3, "wave": 1.0}

# Vowel shapes as (open scale, mouth form); the vowel index advances per syllable.
VOWELS = ((1.0, 0.1), (0.5, 0.9), (0.4, -0.7), (0.7, 0.5), (0.85, -0.35))

Params = dict[str, float]


def _both(stem: str, value: float) -> Params:
    """Left and right variants of a parameter: ``_both("Eye*Open", 1)`` sets ParamEyeLOpen and ParamEyeROpen."""
    return {f"Param{stem.replace('*', side)}": value for side in ("L", "R")}


REACTIONS: dict[str, Params] = {
    "happy": {**_both("Eye*Smile", 0.8), "ParamMouthForm": 0.8, "ParamCheek": 0.3},
    "surprised": {**_both("Brow*Y", 0.9), "ParamMouthOpenY": 0.35, "ParamAngleY": 4},
    "relaxed": {**_both("Eye*Open", 0.75), "ParamMouthForm": 0.5, **_both("Brow*Form", 0.3)},
}

# meme -> (parameter targets, voice-mouth scale). Overlay symbols are chosen by the page per meme.
MEMES: dict[str, tuple[Params, float]] = {
    "smug": ({**_both("Eye*Smile", 0.6), **_both("Eye*Open", 0.7), "ParamMouthForm": 0.7,
              "ParamAngleZ": 8, "ParamEyeBallX": 0.5, "ParamCheek": 0.5}, 0.6),
    "serious": ({**_both("Brow*Y", -0.8), **_both("Brow*Form", -0.9), **_both("Eye*Open", 0.6),
                 "ParamAngleY": -5, "ParamMouthForm": -0.3}, 0.5),
    "shock": ({**_both("Brow*Y", 1.0), "ParamMouthOpenY": 0.7, "ParamMouthForm": -0.5,
               "ParamAngleY": 5, "ParamGloom": 1.0}, 0.3),
    "dead_eye": ({**_both("Eye*Open", 0.5), "ParamEyeBallY": -0.3, **_both("Brow*Y", -0.2),
                  "ParamMouthForm": -0.2, "ParamSweat": 1.0}, 0.5),
    "wink": ({"ParamEyeLOpen": 0.0, "ParamEyeRSmile": 0.6, "ParamMouthForm": 0.8, "ParamCheek": 0.6,
              "ParamAngleZ": -6}, 0.8),
    "cry": ({**_both("Brow*Form", 1.0), **_both("Brow*Y", 0.3), **_both("Eye*Open", 0.55),
             "ParamMouthForm": -1.0, "ParamAngleY": -6, "ParamTears": 1.0}, 0.6),
    "pout": ({**_both("Brow*Form", -0.6), **_both("Brow*Y", -0.3), "ParamMouthForm": -0.8,
              "ParamCheek": 0.8, "ParamAngleZ": 5}, 0.35),
    "sparkle": ({**_both("Eye*Smile", 1.0), "ParamMouthForm": 1.0, "ParamCheek": 0.5}, 0.8),
    "confused": ({"ParamBrowLY": 0.5, "ParamBrowRY": -0.3, **_both("Brow*Form", 0.5),
                  "ParamEyeBallX": -0.4, "ParamEyeBallY": 0.6, "ParamAngleZ": 10, "ParamMouthForm": -0.3}, 0.6),
}


def _bump(p: float, edge: float) -> float:
    return min(1.0, p / edge, (1 - p) / edge)


def _arm(side: int) -> str:
    """The arm toward the content: presenter on the right (side=+1) points with its right arm."""
    return "R" if side > 0 else "L"


def _sway(p: float, t: float, side: int) -> Params:
    w = TAU * t / 1.6 + 1
    return {"ParamBodyAngleZ": 8 * math.sin(w), "ParamAngleZ": 5 * math.sin(w), "ParamBodyAngleX": 3 * math.sin(w)}


def _clap(p: float, t: float, side: int) -> Params:
    return {**_both("Arm*", ARM_POSE["chest"]), "ParamClap": abs(math.sin(math.pi * 3 * t)), "ParamAngleY": -3}


def _think(p: float, t: float, side: int) -> Params:
    return {"ParamArmR": ARM_POSE["chin"], "ParamHandR": HAND_POSE["fist"], "ParamArmL": ARM_POSE["chest"],
            "ParamAngleZ": 8, "ParamAngleX": 6, "ParamEyeBallX": 0.3, "ParamEyeBallY": 0.5,
            **_both("Brow*Form", 0.3)}


def _serious_study(p: float, t: float, side: int) -> Params:
    return {**_both("Arm*", ARM_POSE["chin"]), **_both("Hand*", HAND_POSE["fist"]),
            "ParamAngleY": -6, "ParamBodyAngleY": -3, "ParamEyeBallY": 0.3}


def _point(p: float, t: float, side: int) -> Params:
    arm = _arm(side)
    return {f"ParamArm{arm}": ARM_POSE["point"], f"ParamHand{arm}": HAND_POSE["point"],
            "ParamAngleX": -10 * side, "ParamBodyAngleX": -4 * side, "ParamEyeBallX": -0.6 * side}


def _nod(p: float, t: float, side: int) -> Params:
    return {"ParamAngleY": -10 * math.sin(math.pi * p * 5) ** 2}


def _shrug(p: float, t: float, side: int) -> Params:
    lift = _bump(p, 0.3)
    return {"ParamAngleZ": 10 * lift, "ParamBodyAngleY": 4 * lift, **_both("Brow*Form", 0.6 * lift),
            "ParamMouthForm": -0.4 * lift}


def _facepalm(p: float, t: float, side: int) -> Params:
    return {"ParamArmR": ARM_POSE["chin"], "ParamHandR": HAND_POSE["open"], "ParamAngleY": -12,
            **_both("Eye*Open", 0.2)}


def _wave(p: float, t: float, side: int) -> Params:
    arm = _arm(side)
    return {f"ParamArm{arm}": ARM_POSE["raised"] - 0.06 * abs(math.sin(TAU * 1.1 * t)),
            f"ParamHand{arm}": HAND_POSE["wave"], "ParamAngleZ": -6 * side}


def _cheer(p: float, t: float, side: int) -> Params:
    pump = 0.08 * abs(math.sin(TAU * 2 * t))
    return {**_both("Arm*", ARM_POSE["raised"] - pump), **_both("Hand*", HAND_POSE["fist"]),
            "ParamAngleY": 6, **_both("Eye*Smile", 0.7)}


GESTURES: dict[str, Callable[[float, float, int], Params]] = {
    "sway": _sway, "clap": _clap, "think": _think, "serious_study": _serious_study, "point": _point,
    "nod": _nod, "shrug": _shrug, "facepalm": _facepalm, "wave": _wave, "cheer": _cheer,
}


def idle_params(t: float, mouth: float) -> Params:
    """Defaults plus breathing, a slow side-to-side sway and small head drift."""
    sway = math.sin(TAU * t / 3.2)
    return {
        **{name: spec[1] for name, spec in RIG_PARAMS.items()},
        "ParamBreath": 0.5 + 0.5 * math.sin(TAU * t * 0.25),
        "ParamBodyAngleZ": 3.5 * sway,
        "ParamBodyAngleX": 2 * math.sin(TAU * t * 0.07),
        "ParamAngleX": 6 * math.sin(TAU * t * 0.11),
        "ParamAngleY": 3 * math.sin(TAU * t * 0.3) + 4 * mouth,
        "ParamAngleZ": 2.5 * math.sin(TAU * t * 0.21 + 1) - 1.5 * sway,
    }


def _blend(params: Params, target: Mapping[str, float], weight: float) -> Params:
    if weight <= 0 or not target:
        return params
    return {**params, **{k: params[k] * (1 - weight) + v * weight for k, v in target.items()}}


def _at(track: tuple, i: int, default=None):
    return track[i] if i < len(track) else default


def _clamp(params: Params) -> Params:
    return {k: min(max(v, RIG_PARAMS[k][0]), RIG_PARAMS[k][2]) for k, v in params.items()}


def frame_params(tracks: PresenterTracks, i: int, fps: int, side: str = "right") -> Params:
    """All contract parameters for frame ``i``: idle, voice, reaction, meme, gesture, then blink."""
    t, mouth = i / fps, tracks.mouth[i]
    sign = 1 if side == "right" else -1
    meme, meme_w = _at(tracks.meme, i), _at(tracks.meme_weight, i, 0.0)
    meme_target, meme_mouth = MEMES.get(meme, ({}, 1.0))
    meme_w = meme_w if meme in MEMES else 0.0
    open_scale, form = VOWELS[tracks.vowel[i] % len(VOWELS)]
    params = idle_params(t, mouth)
    params["ParamMouthOpenY"] = mouth * open_scale * (1 - meme_w * (1 - meme_mouth))
    params["ParamMouthForm"] = form * mouth
    params = _blend(params, REACTIONS.get(tracks.expr[i], {}), tracks.expr_weight[i])
    params = _blend(params, meme_target, meme_w)
    action = _at(tracks.action, i)
    if action in GESTURES:
        gesture = GESTURES[action](_at(tracks.action_phase, i, 0.0), t, sign)
        params = _blend(params, gesture, _at(tracks.action_weight, i, 0.0))
    open_eyes = 1 - tracks.blink[i]
    params["ParamEyeLOpen"] *= open_eyes
    params["ParamEyeROpen"] *= open_eyes
    return _clamp(params)


def filter_params(params: Mapping[str, float], available: frozenset[str]) -> Params:
    """Keep only the parameters the loaded model actually has."""
    return {k: v for k, v in params.items() if k in available}


def missing_contract_params(available: frozenset[str]) -> tuple[str, ...]:
    """Contract parameters the model lacks, in contract order (logged once per render)."""
    return tuple(name for name in RIG_PARAMS if name not in available and name not in VIDEO_EXTRAS)


CORE_HELP = (
    "set CF_LIVE2D_CORE to the path of live2dcubismcore.min.js. Download 'Cubism SDK for Web' from "
    "https://www.live2d.com/en/sdk/download/web/ (you accept Live2D's Proprietary Software License "
    "there); the file is in Core/."
)


def core_path() -> Path:
    """The user-supplied Cubism Core for Web (proprietary, not redistributed by this repo)."""
    raw = os.environ.get("CF_LIVE2D_CORE")
    if not raw:
        raise FileNotFoundError(f"the Live2D presenter needs Cubism Core: {CORE_HELP}")
    path = Path(raw).expanduser()
    if not path.is_file():
        raise FileNotFoundError(f"Cubism Core not found at {path}: {CORE_HELP}")
    return path


def _references(refs: Mapping) -> list[str]:
    files = [refs["Moc"], *refs.get("Textures", [])]
    files += [refs[key] for key in ("Physics", "Pose", "DisplayInfo", "UserData") if refs.get(key)]
    files += [e["File"] for e in refs.get("Expressions", [])]
    files += [m["File"] for group in refs.get("Motions", {}).values() for m in group]
    return files


def model_files(model3: Path) -> tuple[str, ...]:
    """Relative paths of the ``.model3.json`` and every file it references, all inside its folder."""
    refs = json.loads(model3.read_text(encoding="utf-8")).get("FileReferences", {})
    if not refs.get("Moc"):
        raise ValueError(f"{model3.name}: FileReferences.Moc is missing")
    files = [model3.name, *_references(refs)]
    for name in files:
        pure = PurePosixPath(name)
        if pure.is_absolute() or ".." in pure.parts:
            raise ValueError(f"{model3.name}: {name!r} points outside the model folder")
    return tuple(files)
