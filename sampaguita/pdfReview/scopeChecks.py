"""PDF-only scope and arithmetic checks. No fitted parameters or place names."""

import re

INTERNAL = re.compile(
    r"\b(?:intra[ -]*agency|inter[ -]*funds?|due (?:from|to)(?:/(?:from|to))? other funds?|(?:among|between) (?:the )?(?:three |different |various )?funds?)\b",
    re.IGNORECASE,
)
FUND = r"(?:general|(?:special )?trust|special education) funds?"
MOVEMENT = re.compile(r"\b(?:transfer\w*|deposit\w*)\b", re.IGNORECASE)
ACCOUNT = re.compile(rf"\b(?:{FUND}|trust liabilit\w*|l?drrm\w*|qrf|sef)\b", re.IGNORECASE)
CONTRAST = re.compile(
    rf"\b({FUND})\b.{{0,85}}?\b(?:instead of|rather than|in lieu of)\b.{{0,70}}?\b({FUND})\b",
    re.IGNORECASE,
)


def contrasts(text):
    for contrastMatch in CONTRAST.finditer(text):
        if contrastMatch[1].lower().split()[-2] != contrastMatch[2].lower().split()[-2]:
            yield contrastMatch


def scope(text):
    """A general phrase about another account is insufficient on its own."""
    for clause in re.split(r"(?:\.\s+|;|\[…\])", text):
        if INTERNAL.search(clause):
            return "internal balance"
        if any(contrasts(clause)):
            return "different fund books"
        if MOVEMENT.search(clause) and ACCOUNT.search(clause):
            return "named fund movement"
    return "no internal anchor"


def candidates(pages):
    for page in pages:
        text = " ".join(page["text"].replace("\x02", "-").replace("\xad", "-").split())
        for contrast in contrasts(text):
            yield {field: page[field] for field in ("town", "year", "file", "sha256", "page")} | {
                "excerpt": text[max(0, contrast.start() - 180) : contrast.end() + 110]
            }
