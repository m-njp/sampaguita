import re
from decimal import Decimal

MONEY = re.compile(
    r"(?<![\d,.])(\d{1,3}(?:,\s*\d{3})+|\d+)(?:\.\s*(\d{1,2}))?(?!\d|[.,]\d)(?:\s*(million|billion|thousand)\b)?",
    re.IGNORECASE,
)
SCALE = {"": 1, "thousand": 1000, "million": 1000000, "billion": 1000000000}
CAPTION = re.compile(r"comparative (?:figures?|data) (?:for|of) [^\d]{0,22}(\d{4})", re.IGNORECASE)


def clean(text):
    return " ".join(text.replace("\x02", "-").replace("\xad", "-").split())


def amounts(text):
    for match in MONEY.finditer(text):
        scale = SCALE[(match[3] or "").lower()]
        hasSign = text[max(0, match.start() - 2) : match.start()].strip().endswith(("P", "₱"))
        if not match[2] and scale == 1 and "," not in match[1] and not hasSign:
            continue
        value = Decimal(re.sub(r"[,\s]", "", match[1]) + "." + (match[2] or "0")) * scale
        if value:
            yield match, value
