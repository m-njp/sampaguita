import numpy as np
from picture import Picture

WIDTH, HEIGHT = 860, 150
LIGHT = (-0.55, -0.7)
HOUSES = ((648, 12, 8), (666, 10, 7), (742, 11, 8), (757, 13, 9), (776, 9, 6))


def ridges(c):
    x = np.arange(c.w, dtype=np.float32)
    far = 40 + 9 * np.sin(x / 96 + 0.6) + 5 * np.sin(x / 41 + 2.1) + 2 * np.sin(x / 17)
    middle = 72 + 13 * np.sin(x / 133 + 2.5) + 5 * np.sin(x / 57 + 0.4) + 1.5 * np.sin(x / 23)
    near = 108 + 11 * np.sin(x / 171 + 4.4) + 6 * np.sin(x / 83 + 1.2)
    return {"far": far, "middle": middle, "near": near}


def tufts(c, ridge, count, height, seed):
    rng = np.random.default_rng(seed)
    mask = np.zeros((c.h, c.w), bool)
    for center in rng.uniform(0, c.w, count):
        for _ in range(rng.integers(2, 5)):
            foot = int(np.clip(center + rng.normal(0, 2.4), 0, c.w - 1))
            lean = rng.normal(0, 1.6)
            tall = height * rng.uniform(0.5, 1.1)
            top = ridge[foot]
            mask |= c.stroke([(foot, top + 2), (foot + lean, top - tall)], 1, smooth=False)
    return mask


def lit_side(c, ridge, reach):
    facing = np.clip(0.5 - np.gradient(ridge) * 1.6, 0, 1)[None, :]
    depth = np.clip((c.Y - ridge[None, :]) / reach, 0, 1)
    return np.clip((1 - depth) ** 1.3 * (0.35 + 0.75 * facing), 0, 1)


def blades(c, ridge, density, height, seed, limit):
    rng = np.random.default_rng(seed)
    mask = np.zeros((c.h, c.w), bool)
    for _ in range(density):
        x = rng.uniform(0, c.w)
        y = ridge[int(x)] + 4 + rng.uniform(0, 1) ** 1.4 * limit
        mask |= c.stroke([(x, y), (x + rng.normal(0, 1.2), y - height * rng.uniform(0.6, 1.2))], 1, smooth=False)
    return mask


def _hill(p, ridge, name, tuft, seed):
    c = p.c
    body = p.paint(c.below(ridge) | tufts(c, ridge, *tuft, 3), name)
    clumps = c.noise((34, 12), seed)
    return body, clumps, np.clip((c.Y - ridge[None, :]) / 60, 0, 1) * clumps


def _town(p, ridge):
    c = p.c

    def house(x, wide, tall):
        foot = ridge[x - wide // 2 : x + wide // 2].max() + 2
        wall = p.paint(c.rect(x - wide // 2, foot - tall, wide, tall), "wall")
        p.dots(wall, "wallShade", np.clip((c.X - x + 1) / wide * 1.6, 0, 1))
        roof = p.paint(c.shape([(x - wide // 2 - 2, foot - tall), (x, foot - tall - wide * 0.45), (x + wide // 2 + 2, foot - tall)]), "roof")
        p.dots(roof & (c.X < x), "roofLight", 0.5)
        p.paint(c.rect(x - 1, foot - tall + 3, 2, 3), "window")

    for x, wide, tall in HOUSES:
        house(x, wide, tall)
    x, foot = 704, ridge[684:726].max() + 2
    wall = p.paint(c.rect(x - 20, foot - 15, 40, 15), "wall")
    p.dots(wall, "wallShade", np.clip((c.X - x) / 30, 0, 1))
    roof = c.rect(x - 22, foot - 17, 44, 2) | c.shape([(x - 10, foot - 17), (x, foot - 25), (x + 10, foot - 17)])
    p.paint(roof, "roof")
    p.dots(roof & (c.X < x), "roofLight", 0.5)
    p.paint(c.rect(x, foot - 39, 1, 15) | c.shape([(x + 1, foot - 39), (x + 9, foot - 37), (x + 1, foot - 34)]), "roof")
    for column in range(-16, 18, 6):
        p.paint(c.rect(x + column, foot - 12, 2, 5), "window")
    p.paint(c.rect(x - 2, foot - 7, 4, 7), "window")


def meadow(c):
    p, lines = Picture(c), ridges(c)
    ridge = lines["far"]
    body, clumps, _ = _hill(p, ridge, "far", (46, 2), 1)
    p.paint(body & (c.flow(c.Y - ridge[None, :] * 0.92 + 5 * clumps, 7) < 0.2) & (lit_side(c, ridge, 46) > 0.16), "farLight")
    ridge = lines["middle"]
    body, clumps, hollow = _hill(p, ridge, "middle", (80, 4), 2)
    p.dots(body, "middleLight", lit_side(c, ridge, 52) * (0.45 + 0.55 * clumps))
    p.dots(body, "middleShade", hollow * 0.62)
    _town(p, ridge)
    ridge = lines["near"]
    body, _, hollow = _hill(p, ridge, "near", (120, 8), 3)
    p.paint(blades(c, ridge, 620, 8, 7, 44) & body, "nearLight")
    p.dots(body, "nearShade", hollow * 0.34)
    return p
