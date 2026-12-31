"""The municipality filter must attach a row to the right place, including names shared across regions."""

from sampaguita.reports.builders.places import all_places, places_in


def test_every_municipality_is_listed_once():
    names = [place["name"] for place in all_places()]
    assert len(names) == len(set(names)) == 69
    assert sum(place["region"] == "Cagayan" for place in all_places()) == 29


def test_shared_names_resolve_by_province():
    assert places_in("Alcala (Pangasinan) 2024") == ["Alcala (Pangasinan)"]
    assert places_in("Alcala 2019 revenue") == ["Alcala"]
    assert places_in("Adams, Ilocos Norte") == ["Adams (Ilocos Norte)"]
    assert sorted(places_in("Burgos (Ilocos Sur) and Burgos (Ilocos Norte)")) == [
        "Burgos (Ilocos Norte)",
        "Burgos (Ilocos Sur)",
    ]


def test_spelling_variants_match():
    assert places_in("Penablanca 2016") == ["Peñablanca"]
    assert places_in("Lal-Lo 2018") == ["Lal-Lo"]
    assert places_in("Santo Niño, 2020") == ["Santo Niño"]
