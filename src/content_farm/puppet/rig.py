"""The leon_v3 rig: which PSD layers are drawn, in what order, on which deformer, with which keyforms.

Everything here is data plus a builder: ``build_puppet(doc)`` meshes each layer
and attaches procedural keyforms. Parameter IDs follow the Live2D rig contract
(``presenter_live2d.RIG_PARAMS``) so the same per-frame parameter dicts drive
both a Cubism model and this puppet; the hair physics outputs are added here.

Left/right follow the character: ``_L`` layers are on screen right.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np

from content_farm.assembly.edit.presenter_live2d import RIG_PARAMS
from content_farm.puppet import keyforms as kf
from content_farm.puppet import poses
from content_farm.puppet.mesh import Mesh, build_mesh
from content_farm.puppet.psd_layers import ArtDocument, ArtLayer, bleed_under

PARAMS: dict[str, tuple[float, float, float]] = {
    **RIG_PARAMS,
    "ParamMug": (0, 0, 1), "ParamPet": (0, 0, 1), "ParamHandWave": (-1, 0, 1),
    "ParamHairFront": (-1, 0, 1), "ParamHairSide": (-1, 0, 1), "ParamHairBack": (-1, 0, 1),
}

HEAD_TURN_RAD = math.radians(10)   # ParamAngleX = +-30
HEAD_NOD_RAD = math.radians(8)    # ParamAngleY = +-30
BREATH_PX = 4.0
ARM_SWING_S = 0.15                 # per phase: old arm swings down, new arm swings up
ARM_MESH_STEP = 24                 # finer mesh on arm layers so the swing bends smoothly


@dataclass(frozen=True)
class OpacityRule:
    params: tuple[str, ...]
    combine: str                     # "min" or "max" over params
    keys: tuple[float, ...]
    values: tuple[float, ...]


@dataclass(frozen=True)
class Deformer:
    id: str
    parent: str | None
    pivot: tuple[float, float]
    rotate: tuple[str, float] | None = None              # (param, degrees per unit)
    translate: tuple[tuple[str, str, float], ...] = ()    # (param, "x"|"y", pixels per unit)


@dataclass(frozen=True)
class Switch:
    id: str
    param: str
    options: tuple[tuple[float, str], ...]   # (param value, layer id)
    fade: float                              # seconds per swing phase
    overrides: tuple[str, ...] = ()          # layers that hide this switch once fully shown


@dataclass(frozen=True)
class PuppetLayer:
    id: str
    deformer: str
    mesh: Mesh
    texture: np.ndarray
    keyforms: tuple[kf.Keyform, ...] = ()
    clip: str | None = None
    opacity: tuple[OpacityRule, ...] = ()    # multiplied together
    switch: str | None = None
    member_of: str | None = None             # drawn right after this switch option, with its swing


@dataclass(frozen=True)
class Puppet:
    width: int
    height: int
    params: dict[str, tuple[float, float, float]]
    deformers: tuple[Deformer, ...]
    layers: tuple[PuppetLayer, ...]
    switches: tuple[Switch, ...]
    framing: dict[str, tuple[float, float, float, float]] = field(default_factory=dict)


@dataclass(frozen=True)
class Context:
    """Geometry the keyform builders need, measured from the art."""
    head: kf.HeadGeometry
    boxes: dict[str, kf.Box]     # alpha bboxes by layer id
    chest: kf.Box


def layer_id(name: str) -> str:
    """``"arm_down (default)"`` -> ``"arm_down"``."""
    return name.split(" (")[0].strip()


ARM_OPTIONS = ((0.0, "arm_down"), (0.25, "arms_chest_palms"), (0.5, "arm_chin"),
               (0.75, "arm_point"), (1.0, "arm_wave"))
MOUTH_SHAPES = ("a", "o", "smile")
MOUTH_PARTS = tuple(f"{shape}_{part}" for shape in MOUTH_SHAPES for part in ("cavity", "line"))
HEAD_LAYERS = ("hair_back", "face", "hair_side_L", "hair_side_R", "hair_front")

# PSD layer name -> (deformer, depth for head turn or None). Draw order is this order.
LAYERS: dict[str, tuple[str, kf.Depth | None]] = {
    "hair_back": ("head", kf.Depth(-0.25, 0.0)),
    "body (arms + head cleared)": ("body", None),
    **{name: ("body", None) for name in ("arm_down (default)", "arms_chest_palms", "arm_chin",
                                         "arm_point", "arm_wave", "arms_chest_mug", "arms_cheer")},
    "face": ("head", kf.Depth(1.0, 0.0)),
    "face_shadow": ("head", kf.Depth(1.0, 0.04)),
    "brow_L": ("head", kf.Depth(1.0, 0.06)), "brow_R": ("head", kf.Depth(1.0, 0.06)),
    **{f"eye_{s}_{p}": ("head", kf.Depth(1.0, 0.03)) for s in "LR" for p in ("white", "iris", "lash")},
    "eyes_closed": ("head", kf.Depth(1.0, 0.03)), "eyes_smile": ("head", kf.Depth(1.0, 0.03)),
    **{f"mouth_{p}": ("head", kf.Depth(1.0, 0.03))
       for p in ("a_skin", "closed_line", *MOUTH_PARTS)},
    "hair_side_L": ("head", kf.Depth(0.5, 0.1)), "hair_side_R": ("head", kf.Depth(0.5, 0.1)),
    "hair_front": ("head", kf.Depth(1.0, 0.14)),
}

def _rule(param: str, keys: tuple[float, ...], values: tuple[float, ...]) -> OpacityRule:
    return OpacityRule((param,), "max", keys, values)


MOUTH_OPEN = _rule("ParamMouthOpenY", (0.0, 0.12), (0.0, 1.0))
# ParamMouthForm picks the open shape: narrow -> o, middle -> a, wide -> smile (e/i)
MOUTH_SHAPE_RULES = {
    "o": _rule("ParamMouthForm", (-0.6, -0.25), (1.0, 0.0)),
    "a": _rule("ParamMouthForm", (-0.6, -0.25, 0.25, 0.6), (0.0, 1.0, 1.0, 0.0)),
    "smile": _rule("ParamMouthForm", (0.25, 0.6), (0.0, 1.0)),
}
OPACITY: dict[str, tuple[OpacityRule, ...]] = {
    "eyes_closed": (OpacityRule(("ParamEyeLOpen", "ParamEyeROpen"), "min", (0.0, 0.12), (1.0, 0.0)),),
    "eyes_smile": (OpacityRule(("ParamEyeLSmile", "ParamEyeRSmile"), "max", (0.35, 0.65), (0.0, 1.0)),),
    "mouth_closed_line": (_rule("ParamMouthOpenY", (0.05, 0.3), (1.0, 0.0)),),
    **{f"mouth_{part}": (MOUTH_OPEN, MOUTH_SHAPE_RULES[part.rsplit("_", 1)[0]]) for part in MOUTH_PARTS},
    "arms_cheer": (_rule("ParamArmL", (0.3, 0.7), (0.0, 1.0)),),
    "arms_chest_mug": (_rule("ParamMug", (0.3, 0.7), (0.0, 1.0)),),
}

# hair layer id -> (physics output param, root y share of the layer box, swing amplitude px)
HAIR: dict[str, tuple[str, float, float]] = {
    "hair_front": ("ParamHairFront", 0.15, 9.0),
    "face_shadow": ("ParamHairFront", 0.0, 9.0),
    "hair_side_L": ("ParamHairSide", 0.2, 14.0),
    "hair_side_R": ("ParamHairSide", 0.2, 14.0),
    "hair_back": ("ParamHairBack", 0.55, 12.0),
}


def _union(boxes: list[kf.Box]) -> kf.Box:
    return (min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes))


def measure(doc: ArtDocument) -> Context:
    boxes = {layer_id(name): doc.get(name).alpha_bbox() for name in LAYERS if name in doc.layers}
    head = kf.head_from_box(_union([boxes[n] for n in HEAD_LAYERS]))
    body = boxes["body"]
    face = boxes["face"]
    chest = (body[0], face[3] + 10, body[2], face[3] + 480)
    return Context(head=head, boxes=boxes, chest=chest)


def deformers(ctx: Context) -> tuple[Deformer, ...]:
    face, body = ctx.boxes["face"], ctx.boxes["body"]
    neck = ((face[0] + face[2]) / 2, face[3] - 12)
    hips = ((body[0] + body[2]) / 2, face[3] + 1050)
    return (
        Deformer("body", None, hips, ("ParamBodyAngleZ", 0.3),
                 (("ParamBodyAngleX", "x", 2.5), ("ParamBodyAngleY", "y", -1.5))),
        Deformer("head", "body", neck, ("ParamAngleZ", 0.5), (("ParamBreath", "y", -BREATH_PX),)),
    )


def _eye_keyforms(lid: str, part: str, v: np.ndarray, ctx: Context) -> list[kf.Keyform]:
    eye = ctx.boxes[f"eye_{lid}_white"]
    out = [kf.blink(v, eye, f"ParamEye{lid}Open", 0.18 if part == "lash" else 0.0)]
    if part == "iris":
        out += kf.eyeball(v, eye)
    return out


def _mouth_keyforms(lid: str, v: np.ndarray, ctx: Context) -> list[kf.Keyform]:
    part = lid.removeprefix("mouth_")
    if part not in MOUTH_PARTS:
        return []
    shape = part.rsplit("_", 1)[0]
    box = _union([ctx.boxes[f"mouth_{shape}_cavity"], ctx.boxes[f"mouth_{shape}_line"]])
    out = [kf.mouth_open(v, box)]
    if shape == "a":
        out.append(kf.mouth_form(v, box))
    return out


def _hair_keyforms(lid: str, v: np.ndarray, ctx: Context) -> list[kf.Keyform]:
    if lid not in HAIR:
        return []
    param, root_share, amp = HAIR[lid]
    box = ctx.boxes[lid]
    return [kf.hair_swing(v, param, box[1] + root_share * (box[3] - box[1]), box[3], amp)]


def layer_keyforms(lid: str, deformer: str, depth: kf.Depth | None, v: np.ndarray,
                   ctx: Context) -> tuple[kf.Keyform, ...]:
    """All keyforms for one layer, from its id and rest vertices."""
    out: list[kf.Keyform] = []
    if depth is not None:
        out += [kf.head_turn(v, ctx.head, depth, HEAD_TURN_RAD, "x"),
                kf.head_turn(v, ctx.head, depth, HEAD_NOD_RAD, "y")]
    if deformer == "body":
        out.append(kf.breath(v, ctx.chest, BREATH_PX))
    if lid.startswith("eye_"):
        _, lid_side, part = lid.split("_")
        out += _eye_keyforms(lid_side, part, v, ctx)
    if lid.startswith("brow_"):
        out.append(kf.brow_raise(v, f"ParamBrow{lid[-1]}Y", 6.0))
    out += _mouth_keyforms(lid, v, ctx) + _hair_keyforms(lid, v, ctx)
    return tuple(out)


MeshBuilder = Callable[[np.ndarray, int, int, int | None], Mesh]


BODY_LAYER = "body (arms + head cleared)"
ARM_LAYERS = ("arm_down (default)", "arms_chest_palms", "arm_chin", "arm_point", "arm_wave",
              "arms_chest_mug", "arms_cheer")


def shoulders(ctx: Context) -> tuple[tuple[float, float], ...]:
    """Shoulder joints (screen left = character's right first), estimated from face and body."""
    face, body = ctx.boxes["face"], ctx.boxes["body"]
    centre, reach = (body[0] + body[2]) / 2, 0.91 * (face[2] - face[0])
    return (centre - reach, face[3] + 90), (centre + reach, face[3] + 90)


def split_x(ctx: Context) -> float:
    body = ctx.boxes["body"]
    return (body[0] + body[2]) / 2


SWUNG_POSES = frozenset(layer for _, layer in ARM_OPTIONS[1:])


def _pose_layers(doc: ArtDocument, name: str, deformer: str, depth: kf.Depth | None,
                 ctx: Context, mesher: MeshBuilder) -> list[PuppetLayer]:
    """A swung arm pose as two layers: the torso (in the switch) and the rigid limb drawn with it."""
    lid, base = layer_id(name), doc.get(ARM_LAYERS[0])
    swings = poses.arm_swings(doc.get(name), base, shoulders(ctx), split_x(ctx))
    if not swings:
        return [_plain_layer(doc, name, deformer, depth, ctx, mesher)]
    torso, limb = poses.split_pose(doc.get(name), base, swings)
    out = []
    for art, member in ((torso, None), (limb, lid)):
        mesh = mesher(art.alpha, art.left, art.top, ARM_MESH_STEP)
        keyforms = list(layer_keyforms(lid, deformer, depth, mesh.vertices, ctx))
        if member:
            keyforms.append(poses.rigid_swing_keyform(mesh.vertices, swings, split_x(ctx)))
            wave = poses.hand_wave(mesh.vertices, art, base) if lid == "arm_wave" else None
            keyforms += [wave] if wave is not None else []
        out.append(PuppetLayer(id=f"{lid}_limb" if member else lid, deformer=deformer, mesh=mesh,
                               texture=art.rgba, keyforms=tuple(keyforms), opacity=OPACITY.get(lid, ()),
                               switch=None if member else "arm_pose", member_of=member))
    return out


def _plain_layer(doc: ArtDocument, name: str, deformer: str, depth: kf.Depth | None,
                 ctx: Context, mesher: MeshBuilder) -> PuppetLayer:
    art, lid = prepared_art(doc, name), layer_id(name)
    mesh = mesher(art.alpha, art.left, art.top, ARM_MESH_STEP if name in ARM_LAYERS else None)
    return PuppetLayer(
        id=lid, deformer=deformer, mesh=mesh, texture=art.rgba,
        keyforms=layer_keyforms(lid, deformer, depth, mesh.vertices, ctx),
        clip=layer_id(art.clip_to) if art.clip_to else None,
        opacity=OPACITY.get(lid, ()), switch="arm_pose" if lid in {layer for _, layer in ARM_OPTIONS} else None,
    )


def prepared_art(doc: ArtDocument, name: str) -> ArtLayer:
    """The layer's art, with the body grown under the arm-pose cut so no seam shows."""
    art = doc.get(name)
    if name == BODY_LAYER:
        return bleed_under(art, [doc.get(a) for a in ARM_LAYERS if a in doc.layers])
    return art


def build_puppet(doc: ArtDocument, mesher: MeshBuilder = build_mesh) -> Puppet:
    """Mesh every rigged layer present in ``doc`` and attach its keyforms."""
    ctx = measure(doc)
    layers: list[PuppetLayer] = []
    for name, (deformer, depth) in LAYERS.items():
        if name not in doc.layers:
            raise KeyError(f"PSD is missing rigged layer {name!r}")
        if layer_id(name) in SWUNG_POSES:
            layers += _pose_layers(doc, name, deformer, depth, ctx, mesher)
        else:
            layers.append(_plain_layer(doc, name, deformer, depth, ctx, mesher))
    return Puppet(
        width=doc.width, height=doc.height, params=dict(PARAMS), deformers=deformers(ctx),
        layers=tuple(layers), switches=(Switch("arm_pose", "ParamArmR", ARM_OPTIONS, ARM_SWING_S,
                                  ("arms_chest_mug", "arms_cheer")),),
        framing={"upper": upper_framing(ctx)},
    )


def upper_framing(ctx: Context, aspect: float = 9 / 16, height: float = 1760) -> kf.Box:
    """Portrait crop: a little air above the hair, head-to-thigh, centred on the head."""
    top = ctx.boxes["hair_back"][1] - 60
    width = height * aspect
    return (ctx.head.cx - width / 2, top, ctx.head.cx + width / 2, top + height)
