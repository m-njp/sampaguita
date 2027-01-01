import math

import numpy as np
from picture import NUMBER, Picture

LARGE, SMALL = 150, 86
FRAMES = 24
OUTER = ((-92, 39), (-44, 41), (4, 38), (52, 40), (101, 37), (148, 41), (-138, 38))
INNER = ((-66, 25), (-8, 26), (47, 24), (112, 25), (172, 26))
LEAVES = (((75, 104), 28, 62, 19), ((74, 112), 158, 64, 20), ((74, 134), 8, 50, 14))
STEM = ((72, 150), (76, 100), (70, 62))
UPWARD = -92


def ease(growth, start, end):
    share = min(1, max(0, (growth - start) / (end - start)))
    return 1 - (1 - share) ** 3


def _petal(c, center, angle, length, wide):
    u, v = c.uv(*center, angle)
    along = np.clip(u / length, 0, 1)
    half = wide * np.sqrt(np.clip(np.sin(math.pi * along**0.72), 0, 1))
    return (u >= 0) & (u <= length) & (np.abs(v) <= np.maximum(half, 1.5)), along, v / max(wide, 1)


def paint_petal(p, center, angle, length, wide):
    body, along, across = _petal(p.c, center, angle, length, wide)
    p.paint(p.c.grow(body, 1) & ~body, "petalShade")
    p.paint(body, "petal")
    p.dots(body, "petalShade", (np.clip(1 - along * 1.55, 0, 1) * 0.8 + np.clip(across, 0, 1) * 0.28) * 0.6)


def paint_leaf(p, foot, angle, length, wide):
    c = p.c
    u, v = c.uv(*foot, angle)
    along = np.clip(u / length, 0, 1)
    half = wide * np.sin(math.pi * along**0.8)
    body = (u >= 0) & (u <= length) & (np.abs(v) <= half)
    p.paint(c.grow(body, 1) & ~body, "leafLine")
    p.paint(body, "leaf")
    p.dots(body & (v < 0), "vein", np.clip(-v / max(wide, 1), 0, 1) * 0.7)
    p.paint(body & ((np.abs(v) < 0.7) | ((((u + np.abs(v) * 0.9) % 9) < 1) & (np.abs(v) > 1))), "vein")


def _stem(p, grown, scale):
    foot, bend, top = (np.array(point, float) * scale for point in STEM)
    thin, thick = max(2, round(3 * scale)), max(2, round(4 * scale))
    if grown < 0.5:
        tip = foot + (bend - foot) * grown * 2
        line = p.c.stroke([tuple(tip), tuple(foot)], [thin, thick])
    else:
        tip = bend + (top - bend) * (grown * 2 - 1)
        line = p.c.stroke([tuple(tip), tuple(bend), tuple(foot)], [thin, thin, thick])
    p.paint(p.c.grow(line, 1) & ~line, "leafLine")
    p.paint(line, "leaf")
    return tuple(tip)


def flower(c, growth=1):
    p, scale = Picture(c), c.w / LARGE
    center = _stem(p, ease(growth, 0, 0.5), scale)
    for (foot, angle, length, wide), start in zip(LEAVES, (0.28, 0.22, 0.12), strict=True):
        size = ease(growth, start, start + 0.4) * scale
        if size > 0.05:
            paint_leaf(p, (foot[0] * scale, foot[1] * scale), angle, length * size, max(1, wide * size))
    opened = ease(growth, 0.5, 1)
    for group, wide, start in ((OUTER, 16, 0.42), (INNER, 11, 0.55)):
        size = ease(growth, start, start + 0.45) * scale
        if size < 0.05:
            continue
        for angle, length in group:
            shown = UPWARD + ((angle - UPWARD + 180) % 360 - 180) * opened
            paint_petal(p, center, shown, length * size, wide * size * (0.45 + 0.55 * opened))
    if opened >= 0.5:
        p.paint(c.ring(*center, 5 * scale, 1) & (p.colors == NUMBER["petal"]), "petalShade")
        p.paint(c.disc(*center, max(2, 4 * scale) * opened), "heart")
    return p


def growing(canvas, size):
    return np.hstack([flower(canvas(size, size), (frame + 1) / FRAMES).colors for frame in range(FRAMES)])
