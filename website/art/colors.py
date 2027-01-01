MOODS = ("day", "night", "dusk", "afterglow")
COLORS = {
    "far": ("#a9c9a0", "#1c4a43", "#c9a67a", "#3a2a3f"),
    "farLight": ("#c6dcb8", "#2f6a5b", "#f0cd94", "#6b4150"),
    "middle": ("#5f9d68", "#15443a", "#6f8f58", "#1d3134"),
    "middleLight": ("#8cbd7c", "#32785e", "#c4b96a", "#5b4a4a"),
    "middleShade": ("#3f8157", "#0f332c", "#4d7550", "#15262a"),
    "near": ("#1f6147", "#0c2a24", "#1f5240", "#0b1c20"),
    "nearLight": ("#3f8a58", "#1f5f49", "#6d8c4c", "#2c4a42"),
    "nearShade": ("#164d3b", "#081d19", "#163f35", "#071417"),
    "wall": ("#fbf7ea", "#cfd3c4", "#ffe9cf", "#c9a896"),
    "wallShade": ("#dccfb0", "#9fa99c", "#e3b994", "#96766f"),
    "roof": ("#b4573c", "#9c5240", "#b4573c", "#9c5240"),
    "roofLight": ("#d98462", "#b8705a", "#e08f63", "#b8705a"),
    "window": ("#3f5a52", "#ffd873", "#8a4a34", "#ffd27a"),
    "cloud": ("#eef4f0", "#29444d"),
    "cloudShade": ("#c3d5cd", "#1a2f37"),
    "sun": ("#f6b73c", "#f6b73c", "#fff3c4", "#ffc27a"),
    "sunShade": ("#e39a2b", "#e39a2b", "#ffe09a", "#f2a45c"),
    "moon": ("#f3ead2",),
    "moonShade": ("#cfc5ab",),
    "petal": ("#ffffff", "#f3f7ee", "#fffaf0", "#f3e3d8"),
    "petalShade": ("#a9bdb2", "#7f9c92", "#d9ae94", "#8f6f73"),
    "leaf": ("#2b7350", "#1f6650", "#2b7350", "#1f6650"),
    "leafLine": ("#1a5039", "#123f32", "#1a5039", "#123f32"),
    "vein": ("#79b36f", "#4aa37f", "#79b36f", "#4aa37f"),
    "heart": ("#e9c45b", "#ffd873", "#e9c45b", "#ffd873"),
    "shadow": ("#000000",),
    "lining": ("#1f6147",),
    "print": ("#7eb88f",),
    "cream": ("#f6eedb",),
    "flap": ("#ece0c6",),
    "shade": ("#dbcba8",),
    "edge": ("#bca87c",),
    "paper": ("#fffdf4",),
    "ink": ("#96aca0",),
    "title": ("#006647",),
    "green": ("#007a54",),
    "red": ("#c45438",),
    "wax": ("#ac3e2a",),
    "glow": ("#e27a5c",),
    "dark": ("#78261c",),
}
NAMES = tuple(COLORS)


def in_mood(name, mood):
    colors = COLORS[name]
    color = colors[MOODS.index(mood)] if len(colors) == len(MOODS) else colors[min(MOODS.index(mood), len(colors) - 1)]
    return tuple(int(color[place : place + 2], 16) for place in (1, 3, 5))
