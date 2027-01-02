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
    (
        "restatement",
        rf"\(prior_{NAME}-original_\1\)/abs\(original_\1\)",
        "Prior-Year {short[0]} Restated",
        "{report} restates {prior}{short[0]} by {percent:+.1f}% from the amount first reported in {first}.",
    ),
    (
        "restatementShare",
        rf"\(abs\(prior_{NAME}\)-abs\(original_\1\)\)/abs\(original_{NAME}\)",
        "Prior-Year {short[0]} Restated",
        "{report} restates {prior}{short[0]} by an amount equal to {percent:+.1f}% of {prior}{short[1]} as first reported.",
    ),
    (
        "velocity",
        rf"\({NAME}-prior_\1\)/abs\(prior_\1\)",
        "Unusual Year-over-Year Change in {short[0]}",
        "{label[0]} changed by {percent:+.1f}% {period}.",
    ),
    (
        "gap",
        rf"positive\({NAME}-{NAME}\)/\(abs\(\1\)\+abs\(\2\)\)",
        "{short[1]} Below {short[0]}",
        "The {label[1]} is below the {label[0]} (gap ratio {actual:.2f}; 0 means they match).",
    ),
    (
        "offset",
        rf"\({NAME}-{NAME}\)/\(abs\(\1\)\+abs\(\2\)\)",
        "{pair} Do Not Offset",
        "{label[0]} and {label[1]} do not offset (imbalance ratio {actual:+.2f}; 0 means they offset).",
    ),
    (
        "pairShare",
        rf"{NAME}/\(abs\(\1\)\+abs\({NAME}\)\)",
        "Unusual {short[0]} to {short[1]} Mix",
        "{label[0]} is {percent:.1f}% of itself plus {label[1]}.",
    ),
    (
        "fundShare",
        rf"{NAME}/\({NAME}\+{NAME}\+{NAME}\)",
        "Unusual {short[0]} Share Across Funds",
        "The {fund} holds {percent:.1f}% of the {account} of all funds combined.",
    ),
    (
        "balance",
        rf"\({NAME}-{NAME}-{NAME}\)/\1",
        "{short[0]} Differ from {short[1]} plus {short[2]}",
        "{label[0]} differ from {label[1]} plus {label[2]} by {percent:+.1f}% of {label[0]}.",
    ),
    (
        "movement",
        rf"abs\({NAME}-prior_\1-{NAME}\)/{NAME}",
        "{short[0]} Change Not Explained by {short[1]}",
        "The change in {label[0]} differs from {label[1]} by {percent:.1f}% of {label[2]}.",
    ),
    (
        "operating",
        rf"\({NAME}-{NAME}\+{NAME}\)/\2",
        "{short[0]} Differs from {short[1]} less {short[2]}",
        "{label[0]} differs from {label[1]} minus {label[2]} by {percent:+.1f}% of {label[1]}.",
    ),
    (
        "share",
        rf"(?:abs\()?{NAME}\)?/{NAME}",
        "Unusual {short[0]} to {short[1]} Ratio",
        "{label[0]} is {percent:.1f}% of {label[1]}.",
    ),
)
CHECKS = {("gap", ("sender", "closing")): "drrmf", ("offset", ("due_from", "due_to")): "reciprocal"}


def check_title(kind, text):
    return CHECK_TITLES["drrmf not found" if kind == "drrmf" and "not found" in text else kind]


def check_sentence(text):
    return CHECK_CODE.sub(".", text)


def _split(key):
    fund, _, rest = key.partition("_")
    if fund not in FUNDS:
        fund, rest = "", key
    period, _, account = rest.partition("_")
    if period not in PERIODS:
        period, account = "", rest
    return FUNDS.get(fund, ""), PERIODS.get(period, ""), account


def operand_label(key, short=False):
    fund, period, account = _split(key)
    names = ACCOUNTS.get(account, (account.replace("_", " ").title(),) * 2)
    return " ".join(part for part in (fund, period, names[short]) if part)


def restatement_pair(operands):
    for operand in sorted(operands):
        if operand.startswith("original_") and "prior_" + operand.removeprefix("original_") in operands:
            return operand, "prior_" + operand.removeprefix("original_")
    return None


def _shape(formula):
    for shape, pattern, *wording in SHAPES:
        found = re.fullmatch(pattern, formula.replace(" ", ""))
        if found:
            return shape, found.groups(), wording
    return None, (), ("Unusual Account Ratio", "Ratio {formula} is {actual:.4f}.")


def _pair_title(names):
    funds = {_split(name)[0] for name in names}
    fund = funds.pop() if len(funds) == 1 else ""
    shown = [name.split("_", 1)[1] if fund else name for name in names]
    return f"{fund} ".lstrip() + " and ".join(operand_label(name, True) for name in shown)


def ratio_check(formula):
    shape, names, _ = _shape(formula)
    return CHECKS.get((shape, names))


def ratio_wording(formula, actual, year):
    _, names, wording = _shape(formula)
    fund, _, account = _split(names[0]) if names else ("", "", "")
    values = dict(
        formula=formula,
        actual=actual,
        percent=actual * 100,
        label=[operand_label(name) for name in names],
        short=[operand_label(name, short=True) for name in names],
        pair=_pair_title(names),
        fund=fund,
        account=operand_label(account),
        report=f"The {year} report" if year else "The next report",
        first=f"the {year - 1} report" if year else "the original report",
        prior=f"{year - 1} " if year else "prior-year ",
        period=f"from {year - 1} to {year}" if year else "from the prior year",
    )
    return tuple(text.format(**values) for text in wording)


def anomaly_formula(discrepancy):
    found = ANOMALY_TEXT.search(discrepancy.get("text") or discrepancy.get("discrepancy", ""))
    return found["formula"] if found else ""


def describe_anomaly(discrepancy):
    text = discrepancy.get("text") or discrepancy.get("discrepancy", "")
    found = ANOMALY_TEXT.search(text)
    if not found:
        return "Unusual Account Ratio", text
    year = int(discrepancy["year"]) if discrepancy.get("year") else None
    return ratio_wording(found["formula"], float(found["actual"]), year)


def plain_caption(caption):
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
        sentences.append("A typing slip, a late adjustment or a line left off the page can cause this.")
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
