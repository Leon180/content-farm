"""Live2D presenter, pure parts: rig contract, per-frame parameter mapping, model filtering."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from content_farm.assembly.edit import presenter_live2d as l2d
from content_farm.assembly.edit.plan import PresenterSpec
from content_farm.assembly.edit.presenter import PresenterTracks


def _tracks(n: int = 1, **over) -> PresenterTracks:
    base = {
        "mouth": (0.0,) * n, "vowel": (0,) * n, "blink": (0.0,) * n,
        "expr": (None,) * n, "expr_weight": (0.0,) * n,
    }
    return PresenterTracks(**{**base, **over})


def _in_range(params: dict[str, float]) -> bool:
    return all(l2d.RIG_PARAMS[k][0] <= v <= l2d.RIG_PARAMS[k][2] for k, v in params.items())


# --- schema ---------------------------------------------------------------------------------

def test_spec_accepts_live2d_model_and_derives_kind() -> None:
    assert PresenterSpec(model="a/b/hero.model3.json").kind == "live2d"
    assert PresenterSpec(model="a/stage.VRM").kind == "vrm"


def test_spec_rejects_other_files_naming_both_formats() -> None:
    with pytest.raises(ValueError, match=r"\.vrm or \.model3\.json"):
        PresenterSpec(model="hero.moc3")


# --- rig contract ---------------------------------------------------------------------------

def test_rig_contract_fits_the_free_editor_limit() -> None:
    assert len(l2d.RIG_PARAMS) <= l2d.FREE_PARAM_LIMIT == 30
    for low, default, high in l2d.RIG_PARAMS.values():
        assert low <= default <= high


# --- mapping --------------------------------------------------------------------------------

def test_idle_frame_has_open_eyes_closed_mouth_and_stays_in_range() -> None:
    params = l2d.frame_params(_tracks(), 0, 30)
    assert params["ParamEyeLOpen"] == params["ParamEyeROpen"] == 1.0
    assert params["ParamMouthOpenY"] == 0.0
    assert params["ParamArmL"] == params["ParamArmR"] == 0.0
    assert _in_range(params)


def test_mouth_and_blink_follow_the_tracks() -> None:
    params = l2d.frame_params(_tracks(mouth=(0.8,), blink=(1.0,)), 0, 30)
    assert params["ParamMouthOpenY"] == pytest.approx(0.8 * l2d.VOWELS[0][0])
    assert params["ParamEyeLOpen"] == 0.0


def test_vowel_cycles_mouth_form() -> None:
    forms = {l2d.frame_params(_tracks(mouth=(1.0,), vowel=(v,)), 0, 30)["ParamMouthForm"] for v in range(5)}
    assert len(forms) == 5


def test_idle_sway_moves_over_time() -> None:
    a = l2d.frame_params(_tracks(2), 0, 30)
    b = l2d.frame_params(_tracks(40), 30, 30)
    assert a["ParamBodyAngleZ"] != b["ParamBodyAngleZ"]
    assert a["ParamBreath"] != b["ParamBreath"]


@pytest.mark.parametrize("meme", sorted(l2d.MEMES))
def test_every_meme_changes_the_face_and_stays_in_range(meme: str) -> None:
    idle = l2d.frame_params(_tracks(), 0, 30)
    params = l2d.frame_params(_tracks(meme=(meme,), meme_weight=(1.0,)), 0, 30)
    assert params != idle
    assert _in_range(params)


def test_meme_weight_blends_from_idle() -> None:
    idle = l2d.frame_params(_tracks(), 0, 30)["ParamBrowLY"]
    full = l2d.frame_params(_tracks(meme=("serious",), meme_weight=(1.0,)), 0, 30)["ParamBrowLY"]
    half = l2d.frame_params(_tracks(meme=("serious",), meme_weight=(0.5,)), 0, 30)["ParamBrowLY"]
    assert half == pytest.approx((idle + full) / 2)


def test_meme_damps_voice_mouth() -> None:
    loud = _tracks(mouth=(1.0,))
    plain = l2d.frame_params(loud, 0, 30)["ParamMouthOpenY"]
    shocked = l2d.frame_params(_tracks(mouth=(1.0,), meme=("serious",), meme_weight=(1.0,)), 0, 30)
    assert shocked["ParamMouthOpenY"] < plain


def test_symbol_params_switch_on_with_their_meme() -> None:
    params = l2d.frame_params(_tracks(meme=("cry",), meme_weight=(1.0,)), 0, 30)
    assert params["ParamTears"] == 1.0
    assert l2d.frame_params(_tracks(), 0, 30)["ParamTears"] == 0.0


@pytest.mark.parametrize("reaction", sorted(l2d.REACTIONS))
def test_beat_reactions_change_the_face(reaction: str) -> None:
    idle = l2d.frame_params(_tracks(), 0, 30)
    params = l2d.frame_params(_tracks(expr=(reaction,), expr_weight=(1.0,)), 0, 30)
    assert params != idle
    assert _in_range(params)


def test_unknown_names_are_ignored() -> None:
    idle = l2d.frame_params(_tracks(), 0, 30)
    odd = _tracks(expr=("nope",), expr_weight=(1.0,), meme=("nope",), meme_weight=(1.0,),
                  action=("nope",), action_weight=(1.0,), action_phase=(0.5,))
    assert l2d.frame_params(odd, 0, 30) == idle


def _gesture(action: str, side: str = "right", phase: float = 0.5, i: int = 0) -> dict[str, float]:
    tracks = _tracks(i + 1, action=(action,) * (i + 1), action_weight=(1.0,) * (i + 1),
                     action_phase=(phase,) * (i + 1))
    return l2d.frame_params(tracks, i, 30, side)


@pytest.mark.parametrize("action", sorted(l2d.GESTURES))
def test_every_gesture_moves_something_and_stays_in_range(action: str) -> None:
    idle = l2d.frame_params(_tracks(), 0, 30)
    params = _gesture(action)
    assert params != idle
    assert _in_range(params)


def test_serious_study_raises_both_arms_to_the_chin() -> None:
    params = _gesture("serious_study")
    assert params["ParamArmL"] == params["ParamArmR"] == l2d.ARM_POSE["chin"]


def test_point_and_wave_use_the_arm_on_the_content_side() -> None:
    # Presenter on the right -> content is to its right hand side on screen (character's right arm).
    right = _gesture("point", side="right")
    left = _gesture("point", side="left")
    assert right["ParamArmR"] > 0 and right["ParamArmL"] == 0
    assert left["ParamArmL"] > 0 and left["ParamArmR"] == 0
    assert right["ParamAngleX"] == pytest.approx(-left["ParamAngleX"])
    assert _gesture("wave", side="left")["ParamHandL"] == l2d.HAND_POSE["wave"]


def test_clap_oscillates_the_hands() -> None:
    values = {round(_gesture("clap", i=i)["ParamClap"], 3) for i in range(0, 10)}
    assert len(values) > 2


def test_action_weight_zero_is_idle() -> None:
    tracks = _tracks(action=("clap",), action_weight=(0.0,), action_phase=(0.5,))
    assert l2d.frame_params(tracks, 0, 30) == l2d.frame_params(_tracks(), 0, 30)


def test_short_optional_tracks_fall_back_to_idle() -> None:
    tracks = _tracks(3, action=("clap",), action_weight=(1.0,), action_phase=(0.5,))
    assert l2d.frame_params(tracks, 2, 30) == l2d.frame_params(_tracks(3), 2, 30)


# --- model filtering ------------------------------------------------------------------------

def test_filter_params_keeps_only_model_ids() -> None:
    kept = l2d.filter_params({"ParamAngleX": 3.0, "ParamArmL": 0.5}, frozenset({"ParamAngleX"}))
    assert kept == {"ParamAngleX": 3.0}


def test_missing_contract_params_lists_what_the_rig_lacks() -> None:
    have = frozenset(l2d.RIG_PARAMS) - {"ParamArmL", "ParamTears"}
    assert l2d.missing_contract_params(have) == ("ParamArmL", "ParamTears")
    assert l2d.missing_contract_params(have - l2d.VIDEO_EXTRAS) == ("ParamArmL", "ParamTears")


# --- runtime setup ----------------------------------------------------------------------------

def test_core_path_requires_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CF_LIVE2D_CORE", raising=False)
    with pytest.raises(FileNotFoundError, match="CF_LIVE2D_CORE"):
        l2d.core_path()


def test_core_path_requires_existing_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("CF_LIVE2D_CORE", str(tmp_path / "missing.js"))
    with pytest.raises(FileNotFoundError, match="live2dcubismcore"):
        l2d.core_path()
    core = tmp_path / "live2dcubismcore.min.js"
    core.write_text("//core")
    monkeypatch.setenv("CF_LIVE2D_CORE", str(core))
    assert l2d.core_path() == core


def test_model_files_lists_everything_the_model3_references(tmp_path: Path) -> None:
    folder = tmp_path / "hero"
    (folder / "tex").mkdir(parents=True)
    model3 = {
        "Version": 3,
        "FileReferences": {
            "Moc": "hero.moc3", "Textures": ["tex/t0.png"], "Physics": "hero.physics3.json",
            "Expressions": [{"Name": "smug", "File": "exp/smug.exp3.json"}],
            "Motions": {"Idle": [{"File": "m/idle.motion3.json"}]},
        },
    }
    (folder / "hero.model3.json").write_text(json.dumps(model3))
    files = l2d.model_files(folder / "hero.model3.json")
    assert files == (
        "hero.model3.json", "hero.moc3", "tex/t0.png", "hero.physics3.json",
        "exp/smug.exp3.json", "m/idle.motion3.json",
    )


def test_model_files_rejects_paths_outside_the_model_folder(tmp_path: Path) -> None:
    bad = {"Version": 3, "FileReferences": {"Moc": "../evil.moc3", "Textures": []}}
    (tmp_path / "m.model3.json").write_text(json.dumps(bad))
    with pytest.raises(ValueError, match="outside the model folder"):
        l2d.model_files(tmp_path / "m.model3.json")


def test_model_files_requires_a_moc(tmp_path: Path) -> None:
    (tmp_path / "m.model3.json").write_text(json.dumps({"Version": 3, "FileReferences": {}}))
    with pytest.raises(ValueError, match="Moc"):
        l2d.model_files(tmp_path / "m.model3.json")
