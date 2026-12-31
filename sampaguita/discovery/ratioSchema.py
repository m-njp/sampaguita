"""The 40 account ratios the anomaly ranking compares, computed in exact Decimal."""

import ast
import operator
import re
from decimal import Decimal, InvalidOperation

FUNDS = ("GF", "SEF", "TF")
DEFINITIONS = [
    ("assets", "(assets-liabilities-equity)/assets"),
    ("liabilities", "liabilities/assets"),
    ("equity", "equity/assets"),
    ("current_assets", "current_assets/assets"),
    ("cash", "cash/assets"),
    ("inventory", "inventory/assets"),
    ("ppe", "ppe/assets"),
    ("current_liabilities", "current_liabilities/liabilities"),
    ("revenue", "revenue/assets"),
    ("expenses", "expenses/revenue"),
    ("tax", "tax/revenue"),
    ("national", "national/revenue"),
    ("personnel", "personnel/expenses"),
    ("mooe", "mooe/expenses"),
    ("finance", "finance/expenses"),
    ("noncash", "noncash/expenses"),
    ("transfer_in", "transfer_in/revenue"),
    ("transfer_out", "abs(transfer_out)/expenses"),
    ("due_from", "(due_from-due_to)/(abs(due_from)+abs(due_to))"),
    ("due_to", "due_to/liabilities"),
    *[
        (fund + "_due_from", f"({fund}_due_from-{fund}_due_to)/(abs({fund}_due_from)+abs({fund}_due_to))")
        for fund in FUNDS
    ],
    *[(fund + "_assets", f"{fund}_assets/(GF_assets+SEF_assets+TF_assets)") for fund in FUNDS],
    ("sender", "sender/expenses"),
    ("closing", "closing/assets"),
    ("sender", "sender/(abs(sender)+abs(closing))"),
    ("closing", "positive(sender-closing)/(abs(sender)+abs(closing))"),
    ("equity", "abs(equity-prior_equity-surplus)/assets"),
    ("operating_surplus", "(operating_surplus-revenue+expenses)/revenue"),
    *[
        (account, f"({account}-prior_{account})/abs(prior_{account})")
        for account in ("assets", "liabilities", "equity", "revenue", "expenses")
    ],
    ("expenses", "(prior_expenses-original_expenses)/abs(original_expenses)"),
    ("mooe", "(prior_mooe-original_mooe)/abs(original_mooe)"),
    ("transfer_out", "(abs(prior_transfer_out)-abs(original_transfer_out))/abs(original_expenses)"),
]
GROUPS = ["balance"] * 8 + ["performance"] * 10 + ["funds"] * 8 + ["articulation"] * 6 + ["velocity"] * 8

OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Div: operator.truediv}


def expression(node):
    if isinstance(node, ast.Name):
        return lambda values: values[node.id]
    if isinstance(node, ast.Call):
        function = {"abs": abs, "positive": lambda number: max(number, Decimal(0))}[node.func.id]
        argument = expression(node.args[0])
        return lambda values: function(argument(values))
    operator = OPS[type(node.op)]
    left, right = expression(node.left), expression(node.right)
    return lambda values: operator(left(values), right(values))


COMPUTE = [expression(ast.parse(formula, mode="eval").body) for _, formula in DEFINITIONS]
SCHEMA = [
    dict(
        group=group,
        account=account,
        formula=formula,
        operands=sorted(set(re.findall(r"[a-zA-Z_]+", formula)) - {"abs", "positive"}),
    )
    for group, (account, formula) in zip(GROUPS, DEFINITIONS, strict=True)
]


def ratios(amounts):
    values = []
    for compute in COMPUTE:
        try:
            values.append(compute(amounts))
        except (KeyError, ZeroDivisionError, InvalidOperation):
            values.append(None)
    return values
