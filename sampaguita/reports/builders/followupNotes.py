"""Formatting helpers for printed prior-change evidence notes."""

from decimal import Decimal


def peso(value):
    return f"{Decimal(value):,.2f}" if value != "" else "N/A"


def prior_change_note(row):
    flag = str(row["repeat"])
    if flag not in ("True", "False"):
        raise ValueError("Missing or invalid prior change flag")
    year = int(row["year"]) - 1
    if flag == "True":
        if not (
            row["previous_file"]
            and row["previous_page"]
            and row["previous_change"]
            and Decimal(row["previous_change"]) == Decimal(row["change"]) != 0
        ):
            raise ValueError("Missing supporting evidence for a repeated change")
        return f"The same increase or decrease appeared in the {year} report."
    if not row["previous_file"]:
        return f"The archive has no {year} report for comparison."
    if not row["previous_change"] or not row["previous_page"]:
        return f"The {year} change could not be read reliably."
    if Decimal(row["previous_change"]) == Decimal(row["change"]):
        return f"The {year} change is the same, but a verified repeat could not be established."
    return f"The {year} report printed a different change of ₱{peso(row['previous_change'])}."


def outcome_title(value):
    return "Next Report Kept the Amount" if value == "amount repeated" else value.title()
