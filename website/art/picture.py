import numpy as np
from colors import NAMES, in_mood
from inkling import _to_bits, thresholds
from PIL import Image

NUMBER = {name: place + 1 for place, name in enumerate(NAMES)}
SEE_THROUGH = {"shadow": 90}


class Picture:
    def __init__(self, c):
        self.c, self.colors = c, np.zeros((c.h, c.w), np.uint8)

    def paint(self, mask, name):
        self.colors[mask] = NUMBER[name]
        return mask

    def dots(self, mask, name, amount):
        tone = np.where(mask, amount, 0).astype(np.float32)
        return self.paint(_to_bits(tone, thresholds("bayer", self.c.X, self.c.Y)).astype(bool) & mask, name)

    def paste(self, other, left, top, hidden):
        height, width = min(other.c.h, self.c.h - top), min(other.c.w, self.c.w - left)
        piece = other.colors[:height, :width]
        place = self.colors[top : top + height, left : left + width]
        shown = (piece > 0) & ~hidden[top : top + height, left : left + width]
        place[shown] = piece[shown]


def save(colors, path, mood="day"):
    table = np.zeros((len(NAMES) + 1, 4), np.uint8)
    for name, number in NUMBER.items():
        table[number] = (*in_mood(name, mood), SEE_THROUGH.get(name, 255))
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(table[colors], "RGBA").save(path, lossless=True, quality=100, method=6)
