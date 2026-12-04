"""Reference evaluation of a puppet pose in Python; ``web/puppet.js`` implements the same maths.

Used by tests (and handy for debugging) so the deformation rules are checked
without a browser: keyform offsets are summed, then the deformer chain is
applied from the layer's own deformer up to the root.
"""

from __future__ import annotations

import math
from collections.abc import Mapping

import numpy as np

from content_farm.puppet.poses import SWING_PARAM
from content_farm.puppet.rig import Deformer, OpacityRule, Puppet, PuppetLayer


def _param(params: Mapping[str, float], puppet: Puppet, name: str) -> float:
    if name in params:
        return float(params[name])
    if name == SWING_PARAM:
        return 1.0
    return float(puppet.params.get(name, (0, 0, 0))[1])


def apply_deformer(points: np.ndarray, d: Deformer, value) -> np.ndarray:
    """Rotate about the pivot, then translate; ``value(name)`` reads a parameter."""
    out = points.copy()
    if d.rotate is not None:
        angle = math.radians(value(d.rotate[0]) * d.rotate[1])
        c, s = math.cos(angle), math.sin(angle)
        rel = out - np.asarray(d.pivot)
        out = np.asarray(d.pivot) + np.stack([rel[:, 0] * c - rel[:, 1] * s,
                                              rel[:, 0] * s + rel[:, 1] * c], axis=1)
    for name, axis, scale in d.translate:
        out[:, 0 if axis == "x" else 1] += value(name) * scale
    return out


def deform_layer(puppet: Puppet, layer: PuppetLayer, params: Mapping[str, float]) -> np.ndarray:
    """Posed vertex positions (canvas pixels) of ``layer``."""
    def value(name: str) -> float:
        return _param(params, puppet, name)

    rest = layer.mesh.vertices
    points = rest + sum((k.at(value(k.param), len(rest)) for k in layer.keyforms), np.zeros_like(rest))
    by_id = {d.id: d for d in puppet.deformers}
    current = by_id.get(layer.deformer)
    while current is not None:
        points = apply_deformer(points, current, value)
        current = by_id.get(current.parent) if current.parent else None
    return points


def _rule_value(rule: OpacityRule, params: Mapping[str, float], puppet: Puppet) -> float:
    values = [_param(params, puppet, p) for p in rule.params]
    x = min(values) if rule.combine == "min" else max(values)
    return float(np.interp(x, rule.keys, rule.values))


def opacity(rules: tuple[OpacityRule, ...], params: Mapping[str, float], puppet: Puppet) -> float:
    """Product of the layer's opacity rules (1 with no rules)."""
    return float(np.prod([_rule_value(r, params, puppet) for r in rules])) if rules else 1.0
