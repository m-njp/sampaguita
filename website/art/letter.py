import math

import flower
import numpy as np
from picture import Picture

WIDTH, HEIGHT = 200, 188
FRAMES = 26
LEFT, TOP, RIGHT, BOTTOM = 20, 90, 180, 174
MIDDLE = (LEFT + RIGHT) // 2
FLAP = 54
POCKET = 46
RAISED = 62
SPRIG = 76
SHAKE = ((0, 0), (0, 0), (1, 0), (0, 0), (0, 1), (-1, 0), (0, 0), (1, 0), (0, 1), (0, 0), (-1, 0), (0, 0), (1, 0))


def _share(frame, start, end):
    return min(1, max(0, (frame - start) / (end - start)))


def _ground(p):
    c = p.c
    near = 1 - np.clip(((c.X - MIDDLE) / 92) ** 2 + ((c.Y - BOTTOM) / 9) ** 2, 0, 1)
    p.dots(c.disc(MIDDLE, BOTTOM, 92, 9), "shadow", near * 0.9)


def _lining(p, within):
    c = p.c
    p.paint(within, "lining")
    u, v = c.X % 18 + 9 * (c.Y // 12 % 2), c.Y % 12
    dots = [(9, 3), (6, 5), (12, 5), (7, 8), (11, 8)]
    flowers = np.zeros_like(within)
    for x, y in dots:
        flowers |= (np.abs(u % 18 - x) < 1.2) & (np.abs(v - y) < 1.2)
    p.paint(within & flowers, "print")


def _flap(p, turned):
    c = p.c
    lean = math.cos(math.pi * turned)
    tip = TOP + FLAP * lean
    body = c.shape([(LEFT, TOP), (MIDDLE - 7, tip - 3 * lean), (MIDDLE, tip), (MIDDLE + 7, tip - 3 * lean), (RIGHT, TOP)])
    if lean > 0:
        below = c.move(body, 0, 4) & ~body & (c.Y > TOP)
        p.dots(below, "edge", 0.55)
        p.paint(body, "flap")
        p.dots(body, "shade", np.clip((c.Y - TOP) / FLAP, 0, 1) * 0.55)
    else:
        _lining(p, body)
        p.paint(c.edge(body, 4), "flap")
    p.paint(c.edge(body, 1) & (c.Y > TOP + 1 if lean > 0 else c.Y < TOP), "edge")
    return tip, lean


def _paper(p, risen):
    c = p.c
    top = round(TOP + 8 - RAISED * (1 - (1 - risen) ** 2))
    left, width = LEFT + 14, RIGHT - LEFT - 28
    p.paint(c.rect(left, top, width, BOTTOM - top - 6), "paper")
    p.paint(c.edge(c.rect(left, top, width, BOTTOM - top - 6)), "shade")
    p.paint(c.rect(left + 12, top + 9, 46, 3), "title")
    for row, share in enumerate((0.6, 0.54, 0.58, 0.5, 0.56, 0.38)):
        p.paint(c.rect(left + 12, top + 19 + row * 7, (width - 24) * share, 1.5), "ink")


def _sprig(p, risen, painted):
    c = p.c
    hidden = (c.Y > TOP) & ((c.X > RIGHT - 6) | (c.Y > BOTTOM - 6))
    p.paste(painted, RIGHT - 72, round(TOP + 14 - 74 * (1 - (1 - risen) ** 2)), hidden)


def _pocket(p):
    c = p.c
    front = c.shape([(LEFT, TOP), (MIDDLE, TOP + POCKET), (RIGHT, TOP), (RIGHT, BOTTOM), (LEFT, BOTTOM)])
    lower = c.shape([(LEFT, BOTTOM), (MIDDLE - 9, TOP + POCKET - 5), (MIDDLE, TOP + POCKET - 9), (MIDDLE + 9, TOP + POCKET - 5), (RIGHT, BOTTOM)]) & front
    p.paint(front, "flap")
    p.dots(front & ~lower, "shade", np.clip(1 - np.abs(c.X - MIDDLE) / 84, 0, 1) * 0.6)
    p.dots(c.move(lower, 0, -3) & front & ~lower, "edge", 0.5)
    p.paint(lower, "cream")
    p.dots(lower, "shade", np.clip((c.Y - BOTTOM + 26) / 60, 0, 1))
    border = front & ~c.rect(LEFT + 5, 0, RIGHT - LEFT - 10, BOTTOM - 5)
    stripe = ((c.X + c.Y) // 6) % 4
    p.paint(border, "cream")
    p.paint(border & (stripe == 0), "green")
    p.paint(border & (stripe == 2), "red")
    p.paint(c.edge(front) | (c.edge(lower) & (c.Y < BOTTOM - 6)), "edge")


def _seal(p, tip, lean):
    c, size = p.c, 17
    if lean < 0.12:
        return
    x, y = MIDDLE, tip - 6 * lean
    for side in (-1, 1):
        flower.paint_leaf(p, (x + side * 6, y + 2), 90 - side * 68, 34, 9 * lean)
    turn = np.arctan2((c.Y - y) / lean, c.X - x)
    far = np.hypot(c.X - x, (c.Y - y) / lean)
    wax = far <= size + 1.1 * np.sin(turn * 5 + 0.6) + 0.7 * np.sin(turn * 9)
    p.paint(c.move(wax, 1, 2) & ~wax, "dark")
    p.paint(wax, "wax")
    lit = np.clip(0.5 - ((c.X - x) + (c.Y - y) / lean) / (size * 2.2), 0, 1)
    p.dots(wax & (far > size * 0.78), "glow", lit * 1.1)
    ring = wax & (np.abs(far - size * 0.74) < 0.8)
    p.paint(ring, "dark")
    for petal in range(6):
        angle = math.tau * petal / 6 - math.pi / 2
        px, py = x + math.cos(angle) * size * 0.37, y + math.sin(angle) * size * 0.37 * lean
        leaflet = c.disc(px, py, size * 0.26, size * 0.17, math.degrees(math.atan2(math.sin(angle) * lean, math.cos(angle))))
        p.paint(c.grow(leaflet, 1) & wax, "dark")
        p.paint(leaflet, "petal")
    p.paint(c.disc(x, y, 2.2, 2.2 * lean), "heart")


def _photograph(c, frame, sprig):
    p = Picture(c)
    turned, risen = _share(frame, 4, 11), _share(frame, 12, FRAMES - 3)
    _ground(p)
    _lining(p, c.rect(LEFT, TOP, RIGHT - LEFT, BOTTOM - TOP))
    if turned > 0.5:
        _flap(p, turned)
        _paper(p, risen)
        _sprig(p, risen, sprig)
    _pocket(p)
    if turned <= 0.5:
        _seal(p, *_flap(p, turned))
    return np.roll(p.colors, SHAKE[frame % len(SHAKE)], (1, 0)) if frame < FRAMES - 2 else p.colors


def envelope(canvas):
    sprig = flower.flower(canvas(SPRIG, SPRIG))
    return np.hstack([_photograph(canvas(WIDTH, HEIGHT), frame, sprig) for frame in range(FRAMES)])
