"""The 22 + 1 face-statement ontology of Sampaguita 2.5P and its exact aliases."""

from sampaguita.model.classNames import EXPANDED, LABELS, NONE, PERFORMANCE, POSITION
from sampaguita.readers.statementColumns import norm

__all__ = ["EXPANDED", "LABELS", "NONE", "PERFORMANCE", "POSITION"]

ROLE = {accountClass: "position" for accountClass in POSITION} | {accountClass: "performance" for accountClass in PERFORMANCE}
HIGHLIGHTS = ("assets", "liabilities", "equity", "revenue", "expenses")
CLASS = {line: ("expense" if line == "expenses" else line) for line in HIGHLIGHTS}

SECTION = {
    **dict.fromkeys(
        ("cash", "receivable", "inventories", "current_assets", "ppe", "noncurrent_assets", "assets"),
        "assets",
    ),
    **dict.fromkeys(
        ("trust_liabilities", "current_liabilities", "noncurrent_liabilities", "liabilities"),
        "liabilities",
    ),
    "equity": "equity",
    "tax": "revenue",
    "revenue": "revenue",
    **dict.fromkeys(
        ("personnel", "mooe", "financial_expenses", "noncash_expenses", "expense"), "expenses"
    ),
}
FORBIDDEN = {
    "transfer_in": frozenset(("assets", "liabilities", "equity", "revenue")),
    "transfer_out": frozenset(("assets", "liabilities", "equity", "revenue")),
    "surplus": frozenset(("assets", "liabilities", "equity", "revenue")),
}
SUBSECTION = {"cash": "current", "receivable": "current", "inventories": "current"}

ALIASES = {
    "assets": ("total assets",),
    "liabilities": ("total liabilities",),
    "current_assets": ("total current assets",),
    "noncurrent_assets": ("total non-current assets", "total noncurrent assets"),
    "current_liabilities": ("total current liabilities", "total current liabilites"),
    "noncurrent_liabilities": ("total non-current liabilities", "total noncurrent liabilities"),
    "equity": ("total net assets/equity", "total government equity", "total equity"),
    "revenue": ("total revenue", "total revenues", "total income"),
    "expense": ("total expenses", "total operating expenses", "total current operating expenses"),
    "transfer_in": (
        "transfers, assistance and subsidy from",
        "total transfers, assistance and subsidy from",
    ),
    "transfer_out": (
        "transfers, assistance and subsidy to",
        "total transfers, assistance and subsidy to",
    ),
    "receivable": (
        "accounts receivable",
        "accounts receivables",
        "receivables",
        "receivables - net",
        "total receivables",
    ),
    "cash": (
        "total cash",
        "total cash and cash equivalents",
        "total cash & cash equivalents",
        "cash and cash equivalents",
        "cash & cash equivalents",
    ),
    "inventories": ("total inventories", "inventories"),
    "ppe": (
        "total property, plant and equipment",
        "total property, plant & equipment",
        "property, plant and equipment",
        "property, plant and equipment - net",
    ),
    "trust_liabilities": ("trust liabilities", "total trust liabilities"),
    "surplus": (
        "surplus (deficit) for the period",
        "surplus(deficit) for the period",
        "surplus/(deficit) for the period",
    ),
    "personnel": (
        "total personal services",
        "total personnel services",
        "personal services",
        "personnel services",
    ),
    "mooe": (
        "total maintenance and other operating expenses",
        "total mooe",
        "total maintenance & other operating expenses",
        "total maint. & other operating expenses",
        "maintenance and other operating expenses",
    ),
    "tax": ("total tax revenue", "total tax revenues", "tax revenue"),
    "financial_expenses": ("total financial expenses", "financial expenses", "financal expenses"),
    "noncash_expenses": ("total non-cash expenses", "non-cash expenses", "non - cash expenses"),
}
OUTSIDE = {
    "due_from_funds": ("due from other funds", "due fom other funds", "due from other fund"),
    "due_to_funds": ("due to other funds", "due to other fund", "due to other funds (sef)"),
    "subsidy_in": ("subsidy from other funds", "subsidies from other funds"),
    "subsidy_out": ("subsidy to other funds", "subsidies to other funds"),
    "drrmf_sender": (
        "transfers of unspent current year drrm funds to the trust funds",
        "transfer of unspent current year drrm funds to the trust fund",
        "transfers of unspent current year drrm funds to the trust fund",
    ),
    "drrmf_closing": (
        "trust liabilities - disaster risk reduction and management fund",
        "trust liabilities - ldrrmf",
        "trust liabilities - drrmf",
        "trust liabilities-ldrrmf",
    ),
    "payable": ("accounts payable",),
    "cash_inflow": ("total cash inflows", "total cash inflow"),
    "cash_outflow": ("total cash outflows", "total cash outflow"),
    "nontax": ("total non-tax revenue", "total non-tax revenues"),
    "beginning_equity": (
        "government equity - beg.",
        "government equity - beg",
        "government equity, beginning",
        "government equity - beginning",
        "net assets/equity - beg.",
        "net assets/equity, beginning",
        "beginning balance",
    ),
}


def _lookup():
    table = {}
    if set(OUTSIDE) & set(LABELS):
        raise ValueError("An outside line shares a name with an ontology class")
    for cls, aliases in [*ALIASES.items(), *OUTSIDE.items()]:
        if cls not in EXPANDED and cls not in OUTSIDE:
            raise ValueError(f"Alias for a class outside the ontology: {cls}")
        for alias in aliases:
            key = norm(alias)
            if table.setdefault(key, cls) != cls:
                raise ValueError(f"Alias collision: {key}")
    return table


LOOKUP = _lookup()
