import numpy as np
from picture import Picture

CRATERS = ((0.36, 0.34, 0.11), (0.6, 0.5, 0.15), (0.38, 0.66, 0.09), (0.64, 0.26, 0.06), (0.24, 0.52, 0.05))
PUFFS = ((26, 30, 13), (44, 23, 17), (67, 20, 19), (91, 25, 16), (112, 31, 11), (78, 30, 15))


def _ball(c, name):
    p, middle = Picture(c), c.w / 2
    body = p.paint(c.disc(middle, middle, middle - 2.5), name)
    away = np.clip(((c.X - middle) + (c.Y - middle)) * 0.7 / (middle - 2), 0, 1) ** 1.6
    p.dots(body, f"{name}Shade", away * 0.7)
    return p, body


def sun(c):
    return _ball(c, "sun")[0]


def moon(c):
    p, body = _ball(c, "moon")
    for x, y, size in CRATERS:
        p.paint(c.disc(c.w * x, c.h * y, c.w * size) & body, "moonShade")
    return p


def cloud(c):
    p, shape = Picture(c), np.zeros((c.h, c.w), bool)
    for x, y, radius in PUFFS:
        shape |= c.disc(x, y, radius, radius * 0.86)
    shape = p.paint(c.rough(shape & (c.Y < 36 + 1.5 * np.sin(c.X / 9)), 1.1, 9, 4), "cloud")
    p.dots(shape, "cloudShade", np.clip((c.Y - 20) / 18, 0, 1) ** 1.5 * 0.42)
    return p
