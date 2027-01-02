import re
from base64 import b64encode
from hashlib import sha256
from html import escape
from pathlib import Path
from string import Template

REPORTS = Path(__file__).resolve().parents[1]
WEBSITE = REPORTS.parents[1] / "website"
FONTS = {"400 500": "geist-500.woff2", "600 700": "geist-700.woff2"}


def asset(name):
    return next(REPORTS.glob(f"*/{name}")).read_text(encoding="utf8").strip()


def tokens():
    text = (WEBSITE / "src/styles/tokens.css").read_text(encoding="utf8")
    return re.sub(r"^\s*--[\w-]+-\*: initial;\n", "", text, flags=re.M).replace("@theme {", ":root {", 1)


def fonts():
    faces = []
    for weight, name in FONTS.items():
        content = b64encode((WEBSITE / "src/assets/fonts" / name).read_bytes()).decode()
        faces.append(f'@font-face {{ font-family: "Geist"; font-weight: {weight}; src: url("data:font/woff2;base64,{content}") format("woff2"); }}')
    return "\n".join(faces)


def _allowed(text):
    return f"'sha256-{b64encode(sha256(text.encode()).digest()).decode()}'"


def report_page(title, body, style, script, connect=False):
    light = (WEBSITE / "public/light.js").read_text(encoding="utf8").strip()
    css = "\n".join((fonts(), tokens(), asset("frame.css"), asset(style)))
    code = "\n".join((asset("light.js"), asset(script)))
    policy = f"default-src 'none'; font-src data:; style-src {_allowed(css)}; script-src {_allowed(light)} {_allowed(code)}; base-uri 'none'; form-action 'none'"
    if connect:
        policy += "; connect-src 'self'"
    return Template(asset("frame.html")).substitute(
        title=escape(title),
        policy=policy,
        light=light,
        css=css,
        logo=(WEBSITE / "src/assets/sampaguita.svg").read_text(encoding="utf8").strip(),
        body=body,
        code=code,
    )


def write_page(path, page):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(page, encoding="utf8", newline="\n")
    return path
