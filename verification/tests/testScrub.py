"""Ensure source identities disappear without changing accounting language."""

import pytest

from sampaguita.core.entityScrub import scrub


@pytest.mark.parametrize(
    ("town", "display"),
    [
        ("Peñablanca", "PENABLANCA"),
        ("Santo Niño", "Sto.\nNiño"),
        ("Santa Ana", "STA ANA"),
        ("Lal-Lo", "Lallo"),
        ("Tuguegarao City", "Tuguegarao"),
        ("Sanchez Mira", "Sanchez  Mira"),
    ],
)
def test_variants_and_adjacent_years(town, display):
    raw = f"Municipality of {display}, CAGAYAN. FY2025 vs CY 2024 (2019)"
    masked = scrub(raw, town, "Cagayan", 2025)
    assert masked == "Municipality of [LGU], [PROVINCE]. FY[YEAR] vs CY [YEAR_PREV] ([YEAR])"
    assert scrub(masked, town, "Cagayan", 2025) == masked


def test_swaps_preserve_polarity_amounts_and_account_codes():
    def sample(town, province, year):
        raw = (
            f"{town}, {province} {year}/{year - 1} Due from Other Funds 1-03-04-050 "
            "₱2024.00 vs Due to Other Funds 2-03-01-010 2,025.00"
        )
        return scrub(raw, town, province, year)

    assert (
        sample("Solana", "Cagayan", 2025)
        == sample("Zambo_X", "Elsewhere", 2032)
        == (
            "[LGU], [PROVINCE] [YEAR]/[YEAR_PREV] Due from Other Funds 1-03-04-050 "
            "₱2024.00 vs Due to Other Funds 2-03-01-010 2,025.00"
        )
    )


def test_longest_names_and_escaped_aliases_only_at_word_boundaries():
    raw = "Cagayan de Oro, Cagayan. Rizal's Rizalian A+B AB 12025 2025A"
    masked = scrub(raw, ["Rizal", "Cagayan de Oro", "A+B"], "Cagayan", 2025)
    assert masked == "[LGU], [PROVINCE]. [LGU]'s Rizalian [LGU] AB 12025 2025A"


def test_empty_or_ambiguous_names_fail_closed():
    with pytest.raises(ValueError, match="non-empty"):
        scrub("Raw", "", "Cagayan", 2023)
    with pytest.raises(ValueError, match="Ambiguous"):
        scrub("Raw", "Rizal", "Rizal", 2023)


def test_fractional_digits_and_bare_currency_amounts_are_preserved():
    amounts = "P1,000.2024 ₱2025 PHP 2024 2024.00"
    assert scrub(amounts, "Abulug", "Cagayan", 2025) == amounts
