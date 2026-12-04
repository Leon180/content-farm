"""Write a ``Puppet`` to disk as ``puppet.json`` plus one PNG texture per layer.

Format (version 1), read by ``web/puppet.js``:

- ``canvas``: [width, height] of the source art; ``params``: {id: [min, default, max]}
- ``deformers``: [{id, parent, pivot, rotate: [param, deg/unit] | null, translate: [[param, axis, px/unit]]}]
- ``layers`` in draw order: {id, texture, deformer, vertices (flat x,y canvas px), uvs (flat),
  indices (flat), keyforms: [{param, keys, offsets: [flat dx,dy | null per key]}],
  clip, opacity: [{params, combine, keys, values}] (multiplied), switch, member_of (a limb drawn with
  that switch option, sharing its alpha and swing)}
- ``switches``: [{id, param, options: [[value, layer id]], fade (s per swing phase), overrides}];
  keyforms on ``@swing`` (rest 1) are driven by the renderer during a pose change; ``framing``: {name: [x0, y0, x1, y1]}
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from PIL import Image

from content_farm.puppet.keyforms import Keyform
from content_farm.puppet.rig import Deformer, Puppet, PuppetLayer

FORMAT_VERSION = 1


def _flat(a: np.ndarray, digits: int = 2) -> list[float]:
    return [round(float(x), digits) for x in np.asarray(a).ravel()]


def _keyform(k: Keyform) -> dict:
    return {"param": k.param, "keys": list(k.keys),
            "offsets": [None if o is None or not np.any(o) else _flat(o) for o in k.offsets]}


def _deformer(d: Deformer) -> dict:
    return {"id": d.id, "parent": d.parent, "pivot": [round(p, 2) for p in d.pivot],
            "rotate": list(d.rotate) if d.rotate else None, "translate": [list(t) for t in d.translate]}


def _layer(layer: PuppetLayer, texture: str) -> dict:
    return {
        "id": layer.id, "texture": texture, "deformer": layer.deformer,
        "vertices": _flat(layer.mesh.vertices), "uvs": _flat(layer.mesh.uvs, 5),
        "indices": [int(i) for i in layer.mesh.triangles.ravel()],
        "keyforms": [_keyform(k) for k in layer.keyforms],
        "clip": layer.clip, "switch": layer.switch, "member_of": layer.member_of,
        "opacity": [{"params": list(r.params), "combine": r.combine, "keys": list(r.keys),
                     "values": list(r.values)} for r in layer.opacity],
    }


def puppet_document(puppet: Puppet) -> dict:
    """The JSON document (textures referenced as ``tex/<layer id>.png``)."""
    return {
        "version": FORMAT_VERSION,
        "canvas": [puppet.width, puppet.height],
        "params": {k: list(v) for k, v in puppet.params.items()},
        "deformers": [_deformer(d) for d in puppet.deformers],
        "layers": [_layer(layer, f"tex/{layer.id}.png") for layer in puppet.layers],
        "switches": [{"id": s.id, "param": s.param, "options": [list(o) for o in s.options], "fade": s.fade,
                      "overrides": list(s.overrides)}
                     for s in puppet.switches],
        "framing": {k: [round(x, 1) for x in v] for k, v in puppet.framing.items()},
    }


def write_bundle(puppet: Puppet, out_dir: Path) -> Path:
    """Write ``out_dir/puppet.json`` and ``out_dir/tex/*.png``; returns the JSON path."""
    tex_dir = out_dir / "tex"
    tex_dir.mkdir(parents=True, exist_ok=True)
    for layer in puppet.layers:
        Image.fromarray(layer.texture, "RGBA").save(tex_dir / f"{layer.id}.png", optimize=False)
    path = out_dir / "puppet.json"
    path.write_text(json.dumps(puppet_document(puppet), separators=(",", ":")), encoding="utf-8")
    return path
