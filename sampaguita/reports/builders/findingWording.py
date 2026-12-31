"""Plain titles and sentences for the workbook checks and anomaly-ranking leads, shared by every page that shows them.

The records keep their recorded wording (raw ratio formulas, status codes such as CLOSING_BELOW_SENDER); only the
pages use these words. Ratio wording follows the shape of the formula in results/anomalyRanking/schema.json, so every
ratio the ranking can produce has a title and a sentence; only account names are spelled out here.
"""

import re
from decimal import Decimal

CHECK_TITLES = {
    "reciprocal": "Interfund Balances Do Not Offset",
    "drrmf": "DRRMF Balance Below Transfer",
    "drrmf not found": "DRRMF Transfer Not Found",
}
CHECK_CODE = re.compile(r"\s*\([A-Z_]+\)\.$")
ANOMALY_TEXT = re.compile(
    r": (?P<formula>.+?) is (?P<actual>-?\d+\.\d+), expected (?P<expected>-?\d+\.\d+)"
)

ACCOUNTS = {
    "assets": ("Total Assets", "Assets"),
    "liabilities": ("Total Liabilities", "Liabilities"),
    "equity": ("Total Equity", "Equity"),
    "current_assets": ("Current Assets", "Current Assets"),
    "cash": ("Cash and Cash Equivalents", "Cash"),
    "inventory": ("Inventories", "Inventories"),
    "ppe": ("Property, Plant and Equipment", "PPE"),
    "current_liabilities": ("Current Liabilities", "Current Liabilities"),
    "revenue": ("Total Revenue", "Revenue"),
    "expenses": ("Total Expenses", "Expenses"),
    "tax": ("Tax Revenue", "Tax Revenue"),
    "national": ("National Tax Allotment", "National Tax Allotment"),
    "personnel": ("Personnel Services", "Personnel Services"),
    "mooe": ("Maintenance and Other Operating Expenses (MOOE)", "MOOE"),
    "finance": ("Financial Expenses", "Financial Expenses"),
    "noncash": ("Non-Cash Expenses", "Non-Cash Expenses"),
    "transfer_in": ("Transfers In", "Transfers In"),
    "transfer_out": ("Transfers Out", "Transfers Out"),
    "due_from": ("Due from Other Funds", "Due From"),
    "due_to": ("Due to Other Funds", "Due To"),
    "sender": ("General Fund Transfer to DRRMF", "DRRMF Transfer"),
    "closing": ("Trust Fund DRRMF Closing Balance", "DRRMF Balance"),
    "surplus": ("Surplus for the Period", "Surplus"),
    "operating_surplus": ("Surplus from Current Operations", "Operating Surplus"),
}
FUNDS = {"GF": "General Fund", "SEF": "Special Education Fund", "TF": "Trust Fund"}
PERIODS = {"prior": "Prior-Year", "original": "First-Reported"}
NAME = r"(\w+)"
SHAPES = (
    ("restatement", rf"\(prior_{NAME}-original_\1\)/abs\(original_\1\)"),
    ("restatementShare", rf"\(abs\(prior_{NAME}\)-abs\(original_\1\)\)/abs\(original_{NAME}\)"),
    ("velocity", rf"\({NAME}-prior_\1\)/abs\(prior_\1\)"),
    ("gap", rf"positive\({NAME}-{NAME}\)/\(abs\(\1\)\+abs\(\2\)\)"),
    ("offset", rf"\({NAME}-{NAME}\)/\(abs\(\1\)\+abs\(\2\)\)"),
    ("pairShare", rf"{NAME}/\(abs\(\1\)\+abs\({NAME}\)\)"),
    ("fundShare", rf"{NAME}/\({NAME}\+{NAME}\+{NAME}\)"),
    ("balance", rf"\({NAME}-{NAME}-{NAME}\)/\1"),
    ("movement", rf"abs\({NAME}-prior_\1-{NAME}\)/{NAME}"),
    ("operating", rf"\({NAME}-{NAME}\+{NAME}\)/\2"),
    ("share", rf"(?:abs\()?{NAME}\)?/{NAME}"),
)
CHECKS = {("gap", ("sender", "closing")): "drrmf", ("offset", ("due_from", "due_to")): "reciprocal"}


def check_title(kind, text):
    """Title of a deterministic workbook check; a DRRMF check with no transfer found gets its own title."""
    return CHECK_TITLES["drrmf not found" if kind == "drrmf" and "not found" in text else kind]


def check_sentence(text):
    """The recorded check sentence without its trailing status code."""
    return CHECK_CODE.sub(".", text)


def _split(key):
    """(fund name, period word, account) for an operand key such as GF_due_from or prior_mooe."""
    fund, _, rest = key.partition("_")
    if fund not in FUNDS:
        fund, rest = "", key
    period, _, account = rest.partition("_")
    if period not in PERIODS:
        period, account = "", rest
    return FUNDS.get(fund, ""), PERIODS.get(period, ""), account


def operand_label(key, short=False):
    """Plain name of a ledger operand: fund and period prefixes are spelled out around the account name."""
    fund, period, account = _split(key)
    names = ACCOUNTS.get(account, (account.replace("_", " ").title(),) * 2)
    return " ".join(part for part in (fund, period, names[short]) if part)


def restatement_pair(operands):
    """The (original_x, prior_x) operands of a restatement ratio, or None."""
    for operand in sorted(operands):
        if operand.startswith("original_") and "prior_" + operand.removeprefix("original_") in operands:
            return operand, "prior_" + operand.removeprefix("original_")
    return None


def _shape(formula):
    for shape, pattern in SHAPES:
        found = re.fullmatch(pattern, formula.replace(" ", ""))
        if found:
            return shape, found.groups()
    return None, ()


def _fund_pair(first, second):
    """Shared fund name and the two operand labels without it, so titles name the fund once."""
    firstFund, secondFund = _split(first)[0], _split(second)[0]
    if firstFund and firstFund == secondFund:
        return firstFund + " ", first.split("_", 1)[1], second.split("_", 1)[1]
    return "", first, second


def ratio_check(formula):
    """The deterministic workbook check that tests the same accounts as this ratio, if any."""
    shape, names = _shape(formula)
    return CHECKS.get((shape, names))


def ratio_title(formula):
    shape, names = _shape(formula)
    label = {name: operand_label(name, short=True) for name in names}
    if shape in ("restatement", "restatementShare"):
        return f"Prior-Year {label[names[0]]} Restated"
    if shape == "velocity":
        return f"Unusual Year-over-Year Change in {label[names[0]]}"
    if shape == "gap":
        return f"{label[names[1]]} Below {label[names[0]]}"
    if shape == "offset":
        fund, first, second = _fund_pair(*names)
        return f"{fund}{operand_label(first, True)} and {operand_label(second, True)} Do Not Offset"
    if shape == "pairShare":
        return f"Unusual {label[names[0]]} to {label[names[1]]} Mix"
    if shape == "fundShare":
        return f"Unusual {label[names[0]]} Share Across Funds"
    if shape == "balance":
        return f"{label[names[0]]} Differ from {label[names[1]]} plus {label[names[2]]}"
    if shape == "movement":
        return f"{label[names[0]]} Change Not Explained by {label[names[1]]}"
    if shape == "operating":
        return f"{label[names[0]]} Differs from {label[names[1]]} less {label[names[2]]}"
    if shape == "share":
        return f"Unusual {label[names[0]]} to {label[names[1]]} Ratio"
    return "Unusual Account Ratio"


def ratio_sentence(formula, actual, year=None):
    """One plain sentence for a ratio value; year is the report year the ratio was read from."""
    shape, names = _shape(formula)
    label = {name: operand_label(name) for name in names}
    short = {name: operand_label(name, short=True) for name in names}
    prior = f"{year - 1} " if year else "prior-year "
    if shape == "restatement":
        report = f"The {year} report" if year else "The next report"
        first = f"the {year - 1} report" if year else "the original report"
        return f"{report} restates {prior}{short[names[0]]} by {actual * 100:+.1f}% from the amount first reported in {first}."
    if shape == "restatementShare":
        report = f"The {year} report" if year else "The next report"
        return (
            f"{report} restates {prior}{short[names[0]]} by an amount equal to {actual * 100:+.1f}% of "
            f"{prior}{short[names[1]]} as first reported."
        )
    if shape == "velocity":
        period = f"from {year - 1} to {year}" if year else "from the prior year"
        return f"{label[names[0]]} changed by {actual * 100:+.1f}% {period}."
    if shape == "gap":
        return f"The {label[names[1]]} is below the {label[names[0]]} (gap ratio {actual:.2f}; 0 means they match)."
    if shape == "offset":
        return f"{label[names[0]]} and {label[names[1]]} do not offset (imbalance ratio {actual:+.2f}; 0 means they offset)."
    if shape == "pairShare":
        return f"{label[names[0]]} is {actual * 100:.1f}% of itself plus {label[names[1]]}."
    if shape == "fundShare":
        fund, _, account = _split(names[0])
        return f"The {fund} holds {actual * 100:.1f}% of the {operand_label(account)} of all funds combined."
    if shape == "balance":
        return (
            f"{label[names[0]]} differ from {label[names[1]]} plus {label[names[2]]} "
            f"by {actual * 100:+.1f}% of {label[names[0]]}."
        )
    if shape == "movement":
        return (
            f"The change in {label[names[0]]} differs from {label[names[1]]} "
            f"by {actual * 100:.1f}% of {label[names[2]]}."
        )
    if shape == "operating":
        return (
            f"{label[names[0]]} differs from {label[names[1]]} minus {label[names[2]]} "
            f"by {actual * 100:+.1f}% of {label[names[1]]}."
        )
    if shape == "share":
        return f"{label[names[0]]} is {actual * 100:.1f}% of {label[names[1]]}."
    return f"Ratio {formula} is {actual:.4f}."


def anomaly_formula(discrepancy):
    """The ratio formula recorded in an anomaly lead's text, or an empty string."""
    found = ANOMALY_TEXT.search(discrepancy.get("text") or discrepancy.get("discrepancy", ""))
    return found["formula"] if found else ""


def describe_anomaly(discrepancy):
    """Title and sentence for an anomaly lead recorded by the audit explainer."""
    text = discrepancy.get("text") or discrepancy.get("discrepancy", "")
    found = ANOMALY_TEXT.search(text)
    if not found:
        return "Unusual Account Ratio", text
    year = int(discrepancy["year"]) if discrepancy.get("year") else None
    return ratio_title(found["formula"]), ratio_sentence(found["formula"], float(found["actual"]), year)


def plain_caption(caption):
    """A printed caption without its note number, in title case when the statement prints it in capitals."""
    text = re.sub(r"\s*\((?:see )?notes?[^)]*\)", "", " ".join(caption.split()), flags=re.IGNORECASE)
    return text.title() if text.isupper() else text


def _pesos(amount):
    return f"₱{abs(Decimal(amount)):,.2f}" if Decimal(amount) >= 0 else f"-₱{abs(Decimal(amount)):,.2f}"


def _more_or_less(gap):
    return f"{_pesos(abs(Decimal(gap)))} {'more' if Decimal(gap) > 0 else 'less'}"


def broken_total_proven(record, laterReports):
    first, *others = record["failed"]
    printed, gap = Decimal(first["total"]["value"]), Decimal(first["gap"])
    caption = plain_caption(first["total"]["caption"])
    sentences = [
        f"The lines that make up {caption} add up to {_pesos(printed - gap)}, but the report prints {_pesos(printed)}. "
        f"The printed total is {_more_or_less(gap)}."
    ]
    for item in others:
        other = plain_caption(item["total"]["caption"])
        parts = " plus ".join(plain_caption(part["caption"]) for part in item["parts"][:3])
        if len(item["parts"]) <= 3:
            sentences.append(f"{other} is also {_more_or_less(item['gap'])} than {parts}.")
        else:
            sentences.append(f"{other} is also {_more_or_less(item['gap'])} than its lines.")
    if laterReports:
        years = " and ".join(str(year) for year in laterReports)
        sentences.append(f"The {years} report prints the same figures again.")
    return " ".join(sentences)


def broken_total_reason(record):
    """What could settle the gap. Every fitting figure is listed, and none is called the error."""
    choices = [
        " and ".join(
            f"{plain_caption(reading['caption'])} (cell {reading['cell']}) at {_pesos(reading['settles'])} instead of "
            f"{_pesos(reading['value'])}" + (f", {reading['hint']}" if reading["hint"] else "")
            for reading in group
        )
        for group in record["candidates"][:3]
    ]
    sentences = []
    if abs(Decimal(record["failed"][0]["gap"])) < 1:
        sentences.append("A gap this small is usually rounding or a typing slip.")
    else:
        sentences.append("A typing slip, a late adjustment or a line left off the page can cause this. It is not proof of wrongdoing.")
    lineHint = record.get("line_hint")
    if lineHint:
        how = "left out of the total" if lineHint["kind"] == "left out" else "counted twice"
        sentences.append(f"The gap equals {plain_caption(lineHint['line']['caption'])}, which may have been {how}.")
    if len(choices) == 1 and record["candidate_count"] == 1:
        sentences.append(f"The page would add up with {choices[0]}.")
    elif choices:
        sentences.append("The page would add up with any one of these: " + "; ".join(choices) + ".")
        if record["candidate_count"] > len(choices):
            sentences.append(f"{record['candidate_count'] - len(choices)} other figures would also fit.")
    return " ".join(sentences)


def broken_total_open(record):
    caption = plain_caption(record["failed"][0]["total"]["caption"])
    return (
        f"Needs explanation. Ask the municipal accountant for the ledger balance behind {caption} and its lines at the "
        f"end of {record['year']}, and which printed figure is correct."
    )
