"""Embed shared branding so every report also works inside its extracted ZIP."""

from html import escape
from pathlib import Path
from string import Template

REPORTS = Path(__file__).resolve().parents[1]
VERSION = "2.5P"
ASSET_FOLDERS = ("pages", "scripts", "styles", "assets")


def asset(name):
    """A hand-written page, script, style or image from sampaguita/reports, as text."""
    assetPath = next(REPORTS / folder / name for folder in ASSET_FOLDERS if (REPORTS / folder / name).is_file())
    return assetPath.read_text(encoding="utf8").strip()


def screen(title, body, controls, kind):
    return Template(asset("screen.html")).substitute(
        title=escape(title),
        version=VERSION,
        theme=asset("theme.js"),
        base=asset("theme.css"),
        css=asset(kind + ".css"),
        kind=kind,
        flower=asset("sampaguita.svg"),
        controls=controls,
        body=body,
    )


def report_page(title, body):
    back = """<a class="back" id="back" href="../index.html" hidden>
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20 12H4m7-7-7 7 7 7"/></svg>Dashboard</a>"""
    filters = f"<script>{asset('studyFilters.js')}</script>" if 'class="filters"' in body else ""
    content = Template(asset("report.html")).substitute(
        title=escape(title), landscape=asset("landscape.svg"), body=body, filters=filters
    )
    return screen(title, content, back, "study")
