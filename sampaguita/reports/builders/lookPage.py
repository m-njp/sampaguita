"""The first page: a map of towns and years, and for each square what looks odd, why, and which cell to open."""

import json
from collections import defaultdict
from html import escape
from pathlib import Path
from urllib.parse import quote

from sampaguita.clues.leads import LEVELS
from sampaguita.clues.reportContents import SMALLEST_GAP
from sampaguita.reports.builders import brokenTotalCards, leadWording
from sampaguita.reports.builders.branding import asset, report_page
from sampaguita.reports.builders.pageFrame import finish

LEADS = Path("results/whereToLook/leads.json")
TESTS = Path("results/whereToLook/tests.json")
LIKELY = Path("results/whereToLook/likelyMeanings.json")
DEFINITIONS = Path("reference/accountDefinitions.json")
PLACE = "LOOK_DATA_GOES_HERE"
CAGAYAN = "Cagayan"
MAP_NOTE = "A number says how many things to look at. An empty place means no report. "
LUCK = 0.05
NOT_PROVEN = ("Cagayan Anomaly", "Region I Anomaly")
ERRORS = {
    "one page 30% higher": "One page 30% higher than the others",
    "one page, two digits swapped": "Two digits swapped on one page",
    "last year 10% higher": "Last year's figure changed by 10%",
    "30% of personnel booked as other expenses": "Part of salaries booked as other expenses",
    "property and equity 30% higher": "Property and equity raised together",
}


def proven_errors(findings):
    """(place, report year) to the proven differences, each title once, broken totals first and the largest on top.
    Explained transfers and older rankings are not errors."""
    out = defaultdict(dict)
    for finding in sorted(findings, key=lambda finding: -float(finding["amount"]) if finding["kind"] == brokenTotalCards.KIND else 0):
        if finding["kind"] in NOT_PROVEN or finding["status"] == "Explained":
            continue
        error = dict(title=finding["title"], text="", rows=[])
        printed = int(finding.get("report_year", finding["year"]))
        if finding["kind"] == brokenTotalCards.KIND:
            year = f" in the {finding['year']} Column" if int(finding["year"]) != printed else ""
            error |= dict(title=finding["title"] + year, text=finding["proven"], gap=float(finding["amount"]))
        out[finding["town"], printed].setdefault(error["title"], error)
    return {place: list(found.values()) for place, found in out.items()}


def link(file, back):
    """From the page to a workbook of the project, or to a workbook anywhere else on this computer."""
    path = Path(file)
    return path.as_uri() if path.is_absolute() else back + quote(file)


def printed_row(printed, back, isNamed):
    words = leadWording.MEASURES.get(printed["measure"], "")
    year = f" for {printed['year']}" if printed["year"] != printed["report_year"] else ""
    page = leadWording.page_name(printed) + leadWording.fund_words(printed) + (f", {words}" if words else "") + year
    return dict(
        amount=leadWording.exact(printed["amount"]),
        page=f"{leadWording.line_name(printed['caption'])}, {page}" if isNamed else page,
        where=f"{printed['report_year']} report, sheet {printed['sheet'].strip()}, cell {printed['cell']}",
        href=link(printed["file"], back),
    )


def lead(record, place, back):
    """One thing to look at, as the page shows it. Lines are named in the table when it holds more than one kind."""
    clues = place["clues"]
    cells = {(printed["file"], printed["sheet"], printed["cell"]): printed for clue in reversed(clues) for printed in reversed(clue["printed"])}
    isNamed = any(clue["kind"] in ("money moved", "property not explained") for clue in clues)
    rows = [printed_row(printed, back, isNamed) for printed in reversed(cells.values())]
    return dict(
        id=f"{record['province']}|{record['town']}|{record['year']}|{place['statement']}|{place['name']}",
        title=leadWording.line_name(clues[0]["printed"][-1]["caption"]),
        level=place["level"],
        kinds=[clue["kind"] for clue in clues],
        clues=[dict(name=leadWording.NAMES[clue["kind"]], text=leadWording.sentence(clue)) for clue in clues],
        rows=rows,
        history=[[year, amount, leadWording.pesos(amount)] for year, amount in place["history"]],
        expected=place["expected"] and place["expected"] | dict(words=[leadWording.pesos(place["expected"][name]) for name in ("low", "high")]),
        moved=[dict(name=leadWording.line_name(line["caption"]), amount=leadWording.pesos(line["amount"])) for line in place["moved_with"]],
        reasons=leadWording.reasons(clues),
    )


def place_name(record):
    return record["town"] if record["province"] in (CAGAYAN, "") else f"{record['town']} ({record['province']})"


def strength(record, gap):
    """The order in which reports deserve a look: a large proven gap, then level, kinds of clues that agree and size,
    then the small proven gaps, which are often rounding. None when there is nothing to look at."""
    if gap >= SMALLEST_GAP:
        return 0, -gap
    if record["places"]:
        first = record["places"][0]
        return 1, -LEVELS.index(record["level"]), -first["kinds"], -first["size"]
    return (2, -gap) if gap else None


def region_of(record):
    return CAGAYAN if record["province"] == CAGAYAN else "Region I"


def likely_lines(found, back="../../"):
    """(place, report year) to the unread lines and what they likely mean. Suggestions never count as something to look at."""
    names = json.loads(DEFINITIONS.read_text(encoding="utf8"))
    out = defaultdict(list)
    for line in found:
        out[place_name(line), line["year"]].append(
            dict(
                caption=line["caption"],
                meaning=names[line["label"]]["name"],
                where=f"{line['year']} report, sheet {line['sheet']}, row {line['row']}",
                href=link(line["file"], back),
            )
        )
    return out


def look_data(records, proven, back="../../", region=region_of, likely=None):
    """Every report as the script reads it. The proven errors are {(place, year): [title, text, rows and gap]}."""
    likely = likely or {}
    strengths = [
        strength(record, max((error.get("gap", 0) for error in proven.get((place_name(record), record["year"]), [])), default=0))
        for record in records
    ]
    order = sorted((position for position, found in enumerate(strengths) if found), key=strengths.__getitem__)
    reports = []
    for position, record in enumerate(records):
        name = place_name(record)
        reports.append(
            dict(
                region=region(record),
                town=name,
                year=record["year"],
                level=record["level"],
                order=order.index(position) if strengths[position] else None,
                proven=proven.get((name, record["year"]), []),
                leads=[lead(record, place, back) for place in record["places"]],
                likely=likely.get((name, record["year"]), []),
            )
        )
    return reports


def test_table():
    """What the clues catch and miss, from the last saved test."""
    if not TESTS.exists():
        return ""
    tests = json.loads(TESTS.read_text(encoding="utf8"))
    rows = "".join(
        f"<tr><td>{escape(ERRORS[name])}</td><td>{result['noticed']} of {result['reports']}</td></tr>" for name, result in tests["planted"].items()
    )
    coa = tests["coa"]
    verdict = "So these marks do not predict what COA writes." if coa["chance_of_this_or_more"] > LUCK else ""
    return f"""<details class="look-tests"><summary>What It Catches and Misses</summary>
<p>Errors were planted on purpose, one at a time, and the page had to notice them.</p>
<div><table><thead><tr><th>Planted Error</th><th>Noticed</th></tr></thead><tbody>{rows}</tbody></table></div>
<p>COA wrote an observation that a statement could show in {coa["rate"]:.0%} of the reports marked here. Marking reports at random would give {coa["by_chance"]:.0%}. {verdict}</p>
</details>"""


def render(reports, below="", review=""):
    """The page around the reports. What stands below them and the page with the proven errors differ by use."""
    unread = '<li><i class="square unread"></i>Can’t Tell</li>' if any(report["level"] == "Can't Tell" for report in reports) else ""
    regions = list(dict.fromkeys(report["region"] for report in reports))
    switches = "".join(f'<button type="button" data-region="{escape(region)}" aria-pressed="false">{escape(region)}</button>' for region in regions)
    return f"""<style>{asset("look.css")}</style>
<div class="look{" alone" if len(reports) == 1 else ""}" id="look" data-review="{review}">
  <div class="look-bar">
    <div class="look-switch" role="group" aria-label="Region"{"" if len(regions) > 1 else " hidden"}>{switches}</div>
    <ul class="look-key">
      <li><i class="square very"></i>Very Unusual</li><li><i class="square odd"></i>Unusual</li>
      <li><i class="square usual"></i>As Expected</li>{unread}
      <li><i class="square usual proven"></i>Proven Error</li>
    </ul>
    <button type="button" class="look-save" id="look-save" hidden>Save Answers</button>
  </div>
  <p class="look-note">{"" if len(reports) == 1 else MAP_NOTE}Unusual is a reason to look. It is not proof of a mistake or wrongdoing.</p>
  <div class="look-body">
    <div class="look-map"><table id="look-map" aria-label="Towns and years"></table></div>
    <div class="look-side" id="look-side"><div class="look-detail" id="look-detail"></div></div>
  </div>
  <div>{below}</div>
</div>
<dialog class="look look-sheet" id="look-sheet" aria-label="Details"></dialog>
<script type="application/json" id="look-data">{PLACE}</script>
<script>{asset("look.js")}</script>"""


def finished(reports, **parts):
    """The whole page. The data is added after the page text is tidied, so labels and file names stay as printed."""
    payload = json.dumps(reports, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    return finish(report_page("Where to Look", render(reports, **parts))).replace(PLACE, payload)


def build(records, findings):
    """The first page of the dashboard, with Cagayan shown first."""
    found = json.loads(LIKELY.read_text(encoding="utf8")) if LIKELY.exists() else []
    reports = look_data(records, proven_errors(findings), likely=likely_lines(found))
    reports.sort(key=lambda report: report["region"] != CAGAYAN)
    return finished(reports, below=test_table(), review="Findings.html")
