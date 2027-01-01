import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path[:0] = [sys.argv[1], str(Path(__file__).parent)]

import flower  # noqa: E402
import letter  # noqa: E402
import meadow  # noqa: E402
import sky  # noqa: E402
from colors import MOODS  # noqa: E402
from inkling import Canvas  # noqa: E402
from picture import save  # noqa: E402


def canvas(width, height):
    c = Canvas(width, height)
    c.light = meadow.LIGHT
    return c


def painted(name):
    if name == "hills":
        return meadow.meadow(canvas(meadow.WIDTH, meadow.HEIGHT)).colors, MOODS
    if name == "flower":
        return flower.growing(canvas, flower.LARGE), MOODS
    if name == "sprout":
        return flower.growing(canvas, flower.SMALL), MOODS
    if name == "cloud":
        return sky.cloud(canvas(136, 44)).colors, ("day", "night")
    if name == "sun":
        return sky.sun(canvas(48, 48)).colors, ("day",)
    if name == "moon":
        return sky.moon(canvas(48, 48)).colors, ("night",)
    if name == "lowSun":
        return sky.sun(canvas(80, 80)).colors, ("dusk", "afterglow")
    return letter.envelope(canvas), ("day",)


def paint(name):
    colors, moods = painted(name)
    for mood in moods:
        save(colors, Path(sys.argv[2]) / mood / f"{name}.webp", mood)


if __name__ == "__main__":
    with ProcessPoolExecutor(4) as painters:
        list(painters.map(paint, ("hills", "flower", "envelope", "sprout", "cloud", "sun", "moon", "lowSun")))
