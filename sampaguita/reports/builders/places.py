"""The municipalities every report page can be filtered to, and how to recognise each one in a row of text.

Cagayan places are written by name ("Solana"). Region I places carry their province ("Alcala (Pangasinan)"),
because Alcala and Burgos also exist elsewhere. The same patterns run in Python (profile page) and in the
browser (page filter), so a row matches the same place in both.
"""

import json
import re
import unicodedata
from functools import cache
from pathlib import Path

CAGAYAN_FOLDER = Path("data/towns/financial-statements/2024")
REGION_ONE_INVENTORY = Path("results/regionOnePanel/inventory.json")


def plain(text):
    """Lower case without accents, so "Peñablanca" and "Penablanca" match."""
    return unicodedata.normalize("NFD", text).encode("ascii", "ignore").decode().lower()


@cache
def all_places():
    places = []
    for inventoryEntry in sorted(
        json.loads(REGION_ONE_INVENTORY.read_text(encoding="utf8")), key=lambda entry: (entry["province"], entry["town"])
    ):
        town, province = inventoryEntry["town"], inventoryEntry["province"]
        escapedTown, escapedProvince = re.escape(plain(town)), re.escape(plain(province))
        places.append(
            dict(
                name=f"{town} ({province})",
                region="Region I",
                province=province,
                pattern=rf"\b{escapedTown}\s*(?:\(\s*{escapedProvince}\s*\)|,\s*{escapedProvince}\b)",
            )
        )
    for folder in sorted(CAGAYAN_FOLDER.iterdir()):
        town = folder.name.replace("-", " ").replace("Lal Lo", "Lal-Lo")
        words = r"[\s-]+".join(re.escape(word) for word in plain(town).split())
        places.append(dict(name=town, region="Cagayan", province="Cagayan", pattern=rf"\b{words}\b"))
    return sorted(places, key=lambda place: place["region"] != "Cagayan")


def places_in(text):
    """Names of every place a piece of text mentions. Region I matches are removed before Cagayan names are
    looked for, so "Alcala (Pangasinan)" never also counts as Cagayan's Alcala."""
    remaining = plain(text)
    found = []
    for place in sorted(all_places(), key=lambda candidate: candidate["region"] != "Region I"):
        pattern = re.compile(place["pattern"])
        if pattern.search(remaining):
            found.append(place["name"])
            remaining = pattern.sub(" ", remaining)
    return found
