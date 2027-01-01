from html import escape

from sampaguita.reports.builders.leadWording import pesos

WIDTH, HEIGHT = 480, 170
SIDE, TOP, BOTTOM = 30, 22, 24
FEWEST_YEARS = 3
BAND = 22


def years_chart(title, history, year, usual):
    if len(history) < FEWEST_YEARS:
        return ""
    if year not in [when for when, _ in history]:
        usual = None
    ends = [usual["low"], usual["high"]] if usual else []
    amounts = [0, *ends, *(amount for _, amount in history)]
    least, most = min(amounts), max(amounts)
    first, last = history[0][0], history[-1][0]

    def across(when):
        return round(SIDE + (when - first) / (last - first) * (WIDTH - 2 * SIDE), 1)

    def level(amount):
        return round(HEIGHT - BOTTOM - (amount - least) / (most - least or 1) * (HEIGHT - TOP - BOTTOM), 1)

    points = [(when, amount, across(when), level(amount)) for when, amount in history]
    parts = []
    if usual:
        height = max(level(usual["low"]) - level(usual["high"]), 3)
        parts.append(f'<rect class="usual" x="{across(year) - BAND / 2}" y="{level(usual["high"])}" width="{BAND}" height="{height}" rx="4"/>')
    parts.append(f'<polyline points="{" ".join(f"{x},{y}" for _, _, x, y in points)}"/>')
    for when, amount, x, y in points:
        name = ' class="now"' if when == year else ""
        parts.append(f'<circle{name} cx="{x}" cy="{y}" r="{5 if name else 3.5}"><title>{when}: {pesos(amount)}</title></circle>')
        parts.append(f'<text{name} x="{x}" y="{HEIGHT - 6}" text-anchor="middle">{when}</text>')
    words = ", ".join(f"{when}: {pesos(amount)}" for when, amount in history)
    return f'<svg class="years" viewBox="0 0 {WIDTH} {HEIGHT}" role="img" aria-label="{escape(title)} by year. {words}">{"".join(parts)}</svg>'
