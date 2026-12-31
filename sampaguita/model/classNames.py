"""The 22 + 1 class names, import-free so the neural environment can read them."""

POSITION = (
    "cash",
    "receivable",
    "inventories",
    "current_assets",
    "ppe",
    "noncurrent_assets",
    "assets",
    "trust_liabilities",
    "current_liabilities",
    "noncurrent_liabilities",
    "liabilities",
    "equity",
)
PERFORMANCE = (
    "tax",
    "revenue",
    "personnel",
    "mooe",
    "financial_expenses",
    "noncash_expenses",
    "expense",
    "transfer_in",
    "transfer_out",
    "surplus",
)
EXPANDED = POSITION + PERFORMANCE
NONE = "none"
LABELS = EXPANDED + (NONE,)
SECTIONS = ("assets", "liabilities", "equity", "revenue", "expenses", "other")
POSITION_SECTIONS = ("assets", "liabilities", "equity")
PERFORMANCE_SECTIONS = ("revenue", "expenses")
