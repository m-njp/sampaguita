"""Mask entities and years in derived text only. Retain the original source for evidence."""

import re
import unicodedata
from collections.abc import Sequence
from functools import lru_cache

_YEAR = re.compile(
    r"(?<![\w₱$])(?<!\d\.)(?<!PHP )(?<!₱ )(FY|CY)?([12]\d{3})(?!\w|[.,]\d)",
    re.IGNORECASE,
)


def _names(value):
    names = (value,) if isinstance(value, str) else tuple(value)
    if not names or any(not isinstance(name, str) or not re.search(r"\w", name) for name in names):
        raise ValueError("Provide non-empty names for both LGU and province")
    return tuple(sorted(names))


def _variants(name):
    name = " ".join(unicodedata.normalize("NFC", name).casefold().split())
    plain = "".join(character for character in unicodedata.normalize("NFD", name) if not unicodedata.combining(character))
    for spelling in (name, plain):
        yield spelling
        if spelling.endswith(" city"):
            yield spelling.removesuffix(" city")
        if "-" in spelling:
            yield spelling.replace("-", " ")
            yield spelling.replace("-", "")
        for full, short in (("santa ", "sta"), ("santo ", "sto")):
            if spelling.startswith(full):
                yield short + ". " + spelling[len(full) :]
                yield short + " " + spelling[len(full) :]


@lru_cache(maxsize=128)
def _entities(lgus, provinces):
    aliases = {}
    for names, token in ((lgus, "[LGU]"), (provinces, "[PROVINCE]")):
        for name in names:
            for alias in _variants(name):
                if aliases.setdefault(alias, token) != token:
                    raise ValueError(f"Ambiguous LGU/province name {alias!r}")
    ordered = sorted(aliases, key=lambda alias: (-len(alias), alias))
    choices = ["(" + r"\s+".join(map(re.escape, alias.split())) + ")" for alias in ordered]
    pattern = re.compile(r"(?<!\w)(?:" + "|".join(choices) + r")(?!\w)", re.IGNORECASE)
    return pattern, tuple(aliases[alias] for alias in ordered)


def scrub(text: str, lgu: str | Sequence[str], province: str | Sequence[str], year: int) -> str:
    if not isinstance(year, int) or not 1000 <= year <= 2999:
        raise ValueError("Expected a four-digit report year")
    pattern, tokens = _entities(_names(lgu), _names(province))

    def mask_year(match):
        token = "[YEAR_PREV]" if int(match[2]) == year - 1 else "[YEAR]"
        return (match[1] or "") + token

    text = unicodedata.normalize("NFC", text)
    masked = pattern.sub(lambda match: tokens[match.lastindex - 1], text)
    return _YEAR.sub(mask_year, masked)
