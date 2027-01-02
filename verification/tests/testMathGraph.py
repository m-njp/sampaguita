import json
import re
from decimal import Decimal

import pytest
from testNewWorkbook import save

from sampaguita.accounting import graphBinder
from sampaguita.accounting.accountSolver import TIER1_UNSCOPED, TIER2
from sampaguita.clues import newWorkbook
from sampaguita.commands import lookHere
from sampaguita.core.auditHarness import ABSTAINED, REPAIRED, SYMBOLIC, VERIFIED, AuditHarness, Task
from sampaguita.model.localLlm import ModelRefused, ModelUnavailable
from sampaguita.structure.mathGraph import build_graphs, render_sheet_outline
from sampaguita.structure.workbookPanels import structure
from verification.checks import graphBenchmark

BOOK = dict(book_sha="a" * 64, town="Example", province="Sample")
TITLES = {
    "position": "Statement of Financial Position",
    "performance": "Statement of Financial Performance",
    "changes": "Statement of Changes in Net Assets/Equity",
    "cashflow": "Statement of Cash Flows",
}
POSITION = [
    ("ASSETS",),
    ("Current Assets",),
    ("Cash and Cash Equivalents", "300.25", "200.00"),
    ("Receivables", "100.00", "50.00"),
    ("Inventories", "40.00", "30.00"),
    ("Total Current Assets", "440.25", "280.00"),
    ("Non-Current Assets",),
    ("Property, Plant and Equipment", "1000.00", "900.00"),
    ("Biological Assets", "0.00", "0.00"),
    ("Total Non-Current Assets", "1000.00", "900.00"),
    ("Total Assets", "1440.25", "1180.00"),
    ("LIABILITIES",),
    ("Financial Liabilities", "150.00", "120.00"),
    ("Trust Liabilities", "60.00", "55.00"),
    ("Other Payables", "30.25", "25.00"),
    ("Total Current Liabilities", "240.25", "200.00"),
    ("Total Liabilities", "240.25", "200.00"),
    ("Government Equity", "1200.00", "980.00"),
    ("Total Liabilities and Net Assets/Equity", "1440.25", "1180.00"),
]
PERFORMANCE = [
    ("Tax Revenue", "500.00", "400.00"),
    ("Share from National Taxes", "800.00", "700.00"),
    ("Total Revenue", "1300.00", "1100.00"),
    ("Personnel Services", "400.00", "350.00"),
    ("Maintenance and Other Operating Expenses", "300.00", "310.00"),
    ("Current Operating Expenses", "700.00", "660.00"),
    ("Surplus (Deficit) from Current Operation", "600.00", "440.00"),
    ("Transfers, Assistance and Subsidy From", "20.00", "10.00"),
    ("Transfers, Assistance and Subsidy To", "-120.00", "-90.00"),
    ("Surplus (Deficit) for the Period", "500.00", "360.00"),
]
CHANGES = [("Balance at January 1", "980.00", "620.00"), ("Surplus for the Period", "500.00", "360.00"), ("Other Changes", "-280.00", "0.00"), ("Balance at December 31", "1200.00", "980.00")]
CASHFLOW = [("Cash Inflows", "900.25", "700.00"), ("Cash Outflows", "800.00", "650.00"), ("Net Cash Flow", "100.25", "50.00"), ("Beginning Cash", "200.00", "150.00"), ("Ending Cash", "300.25", "200.00")]
NAMES = {
    "Cash and Cash Equivalents": "cash",
    "Receivables": "receivable",
    "Inventories": "inventories",
    "Total Current Assets": "current_assets",
    "Property, Plant and Equipment": "ppe",
    "Total Non-Current Assets": "noncurrent_assets",
    "Total Assets": "assets",
    "Trust Liabilities": "trust_liabilities",
    "Total Current Liabilities": "current_liabilities",
    "Total Liabilities": "liabilities",
    "Government Equity": "equity",
    "Tax Revenue": "tax",
    "Total Revenue": "revenue",
    "Personnel Services": "personnel",
    "Maintenance and Other Operating Expenses": "mooe",
    "Current Operating Expenses": "expense",
    "Transfers, Assistance and Subsidy From": "transfer_in",
    "Transfers, Assistance and Subsidy To": "transfer_out",
    "Surplus (Deficit) for the Period": "surplus",
}
OUTLINE_ROW = re.compile(r"(?m)^\s*r(\d+) (?:\[HEADER\] )?(.*?)(?: \([^()]*(?:total of|part of|result of|same amount|CLOSING|FLOW|zero)[^\n]*\))?$")
FIRST_ROW = 5


def sheet_of(role, lines, formulas=(), shared=()):
    formulas, shared = dict(formulas), dict(shared)

    def text(address, value):
        return dict(address=address, type="s", value=value)

    rows = [
        dict(row="1", cells=[text("A1", TITLES[role])]),
        dict(row="2", cells=[text("A2", "As of December 31, 2024")]),
        dict(row="3", cells=[text("B3", "2024"), text("C3", "2023")]),
    ]
    for position, (caption, *amounts) in enumerate(lines):
        row, cells = FIRST_ROW + position, []
        if caption:
            cells.append(text(f"A{row}", caption))
        for column, amount in zip("BC", amounts, strict=False):
            cell = dict(address=f"{column}{row}", type="n", value=amount)
            if cell["address"] in formulas:
                cell.update(formula=formulas[cell["address"]], attributes={})
            if cell["address"] in shared:
                formula, number = shared[cell["address"]]
                cell.update(formula=formula, attributes=dict(t="shared", si=number))
            cells.append(cell)
        rows.append(dict(row=str(row), cells=cells))
    return dict(sheet=role, state="visible", rows=rows, merges=[])


def graphs_of(*sheets):
    blocks, _ = structure(BOOK, list(sheets))
    return blocks, {graph.role: graph for graph in build_graphs(blocks, list(sheets))}


def place(lines, caption):
    return FIRST_ROW + [line[0] for line in lines].index(caption)


def parts(graph, row):
    return sorted(part for _, part in graph.edges[row].parts)


def changed(lines, **captions):
    swaps = {key.replace("_", " "): value for key, value in captions.items()}
    return [(swaps.get(line[0], line[0]), *line[1:]) for line in lines]


class WordServer:
    Refused = ModelRefused
    settings = dict(ctxSize=16384)

    def __init__(self, names, confirms=None, confidence=0.95):
        self.names, self.confirms, self.confidence = names, confirms or names, confidence
        self.seen = []

    def grammar_completion(self, messages, schema, maxTokens=0):
        self.seen.append(messages)
        text = messages[1]["content"]
        captions = {f"r{row}": caption for row, caption in OUTLINE_ROW.findall(text)}
        fields = [name for name in schema["properties"] if name not in ("reasoning", "confidence")]
        if fields == ["account"]:
            answer = dict(account=self.confirms.get(re.search(r"statement reads: (.*)", text)[1], "none"))
        elif fields[0][1:].isdigit():
            listed = dict(re.findall(r"(?m)^(r\d+) (.*)$", text.rpartition("Judge only the words")[2]))
            answer = {row: self.confirms.get(listed[row], "none") for row in fields}
        else:
            answer = dict.fromkeys(fields, "none")
            for row, caption in captions.items():
                account = self.names.get(caption)
                if account in answer and row in schema["properties"][account]["enum"]:
                    answer[account] = row
        content = json.dumps(dict(reasoning="usual wording") | answer | dict(confidence=self.confidence))
        return dict(content=content, reasoning="", toolCalls=[], finish="stop", usage={}, timings={})

    def thinking_tool_step(self, messages, tools=(), budget=None):
        self.seen.append(messages)
        return dict(content="I looked again.", reasoning="Thinking.", toolCalls=[], finish="stop", usage={}, timings={})


def bind(tmp_path, graph, names=None, confirms=None):
    server = WordServer(NAMES if names is None else names, confirms)
    return graphBinder.bind_sheet(graph, AuditHarness(server, folder=tmp_path)), server


def test_formulas_become_totals_also_when_one_formula_is_shared():
    lines = [("First", "10.00", "20.00"), ("Second", "5.00", "7.00"), ("Whole", "15.00", "27.00")]
    _, graphs = graphs_of(sheet_of("position", lines, shared={"B7": ("SUM(B5:B6)", "0"), "C7": (None, "0")}))
    edge = graphs["position"].edges[7]
    assert edge.kind == "formula" and parts(graphs["position"], 7) == [5, 6]
    assert set(edge.holds) == {2024, 2023}


def test_the_total_of_a_single_line_is_found_before_any_sum():
    lines = [("Land", "90.00", "80.00"), ("Note",), ("Nothing here", "0.00", "0.00"), ("Whole group", "90.00", "80.00"), ("Other", "10.00", "5.00"), ("Everything", "100.00", "85.00")]
    _, graphs = graphs_of(sheet_of("position", lines))
    graph = graphs["position"]
    assert graph.edges[8].kind == "single_child" and graph.singleChildOf == {5: 8}
    assert parts(graph, 10) == [8, 9]


def test_typed_totals_are_found_without_formulas():
    _, graphs = graphs_of(sheet_of("position", POSITION))
    graph = graphs["position"]
    assert parts(graph, place(POSITION, "Total Current Assets")) == [7, 8, 9]
    assert parts(graph, place(POSITION, "Total Assets")) == [place(POSITION, "Total Current Assets"), place(POSITION, "Total Non-Current Assets")]
    assert graph.combined == {place(POSITION, "Total Liabilities and Net Assets/Equity")}
    assert place(POSITION, "Government Equity") not in graph.edges


def test_results_are_found_with_the_right_signs():
    _, graphs = graphs_of(sheet_of("performance", PERFORMANCE))
    graph = graphs["performance"]
    interim, final = place(PERFORMANCE, "Surplus (Deficit) from Current Operation"), place(PERFORMANCE, "Surplus (Deficit) for the Period")
    assert graph.edges[interim].kind == "printed_difference"
    assert set(graph.edges[interim].parts) == {(1, 7), (-1, 10)}
    assert parts(graph, final) == [interim, interim + 1, interim + 2]


def test_a_year_that_does_not_add_up_is_reported():
    lines = [("First", "10.00", "20.00"), ("Second", "5.00", "7.00"), ("Whole", "15.00", "28.00")]
    _, graphs = graphs_of(sheet_of("position", lines))
    edge = graphs["position"].edges[7]
    assert edge.holds == (2024,) and edge.fails == (2023,)


def test_other_statements_are_linked_only_in_the_same_year():
    _, graphs = graphs_of(*(sheet_of(role, lines) for role, lines in zip(TITLES, (POSITION, PERFORMANCE, CHANGES, CASHFLOW), strict=True)))
    equity, cash = place(POSITION, "Government Equity"), place(POSITION, "Cash and Cash Equivalents")
    last = {(link.tag, link.row, link.year, link.otherRole) for link in graphs["position"].links if link.isLast}
    assert ("CLOSING_MATCH", equity, 2024, "changes") in last and ("CLOSING_MATCH", cash, 2024, "cashflow") in last
    for link in graphs["position"].links:
        assert graphs["position"].nodes[link.row].values[link.year] == graphs[link.otherRole].nodes[link.otherRow].values[link.year]
    assert {link.tag for link in graphs["performance"].links} == {"FLOW_MATCH"}


@pytest.mark.parametrize("role,lines", [("position", POSITION), ("performance", PERFORMANCE)])
def test_the_graph_never_depends_on_the_words(role, lines):
    renamed = [(f"Line {chr(65 + position)}", *amounts) for position, (_, *amounts) in enumerate(lines)]
    one, other = (graphs_of(sheet_of(role, version))[1][role] for version in (lines, renamed))
    assert one.edges == other.edges and one.combined == other.combined and one.equals == other.equals


def test_the_outline_shows_every_line_and_no_amount():
    _, graphs = graphs_of(sheet_of("position", POSITION))
    outline = render_sheet_outline(graphs["position"])
    assert all(caption in outline for caption, *_ in POSITION)
    assert "r5 [HEADER] ASSETS" in outline
    for _, *amounts in POSITION:
        assert not any(amount in outline for amount in amounts if Decimal(amount))


def test_a_whole_sheet_is_bound_at_once_and_details_stay_none(tmp_path):
    _, graphs = graphs_of(sheet_of("position", POSITION))
    binding, server = bind(tmp_path, graphs["position"])
    assert binding.provenanceMode == VERIFIED
    assert binding.rows == {account: place(POSITION, caption) for caption, account in NAMES.items() if caption in dict.fromkeys(line[0] for line in POSITION)}
    unnamed = {place(POSITION, caption) for caption in ("Financial Liabilities", "Other Payables", "Biological Assets")}
    assert not unnamed & set(binding.rows.values())
    outline = render_sheet_outline(graphs["position"])
    finding, judging = ([messages[1]["content"] for messages in server.seen if ("Judge only the words" in messages[1]["content"]) == isWordCheck] for isWordCheck in (False, True))
    assert finding and all(outline in text for text in finding)
    assert judging and not any("(part of r" in text or outline in text for text in judging)


def test_a_detail_never_gets_the_name_of_its_group(tmp_path):
    _, graphs = graphs_of(sheet_of("position", POSITION))
    names = {**NAMES, "Other Payables": "current_liabilities"}
    names.pop("Total Current Liabilities")
    binding, server = bind(tmp_path, graphs["position"], names, NAMES)
    assert binding.rows["current_liabilities"] == place(POSITION, "Total Current Liabilities")
    refused = [messages[-1]["content"] for messages in server.seen if "The check refused" in str(messages[-1]["content"])]
    assert any("is only one line of" in text for text in refused)


def test_a_detail_is_dropped_when_both_readings_give_it_the_group_name(tmp_path):
    _, graphs = graphs_of(sheet_of("position", changed(POSITION, Total_Current_Liabilities="Group B")))
    binding, _ = bind(tmp_path, graphs["position"], {**NAMES, "Other Payables": "current_liabilities"})
    assert place(POSITION, "Other Payables") not in binding.rows.values()
    assert "never belongs to one of its lines" in binding.refused["current_liabilities"]


def test_a_group_printed_as_a_single_line_keeps_its_name(tmp_path):
    lines = [
        ("Cash and Cash Equivalents", "50.00", "44.00"), ("Receivables", "10.00", "7.00"), ("Total Assets", "60.00", "51.00"),
        ("Current Liabilities (Note 11)", "10.00", "9.00"), ("Long-term Liabilities", "5.00", "4.00"),
        ("Deferred Credits", "5.00", "3.00"), ("Total Liabilities", "20.00", "16.00"), ("Government Equity", "40.00", "35.00"), ("Both", "60.00", "51.00"),
    ]  # fmt: skip
    _, graphs = graphs_of(sheet_of("position", lines))
    binding, server = bind(tmp_path, graphs["position"], {**NAMES, "Current Liabilities (Note 11)": "current_liabilities", "Long-term Liabilities": "noncurrent_liabilities"})
    assert binding.rows["current_liabilities"] == 8 and binding.gear == 1
    assert "more groups" in binding.refused["noncurrent_liabilities"]


def test_the_official_name_of_a_total_wins_over_a_slip_of_the_model(tmp_path):
    _, graphs = graphs_of(sheet_of("position", POSITION))
    names = {**NAMES, "Other Payables": "current_liabilities"}
    names.pop("Total Current Liabilities")
    binding, _ = bind(tmp_path, graphs["position"], names)
    assert binding.rows["current_liabilities"] == place(POSITION, "Total Current Liabilities")


@pytest.mark.parametrize("account", ["current_liabilities", "noncurrent_liabilities", "liabilities", "equity"])
def test_no_group_name_ever_lands_on_a_detail(tmp_path, account):
    _, graphs = graphs_of(sheet_of("position", POSITION))
    names = {words: name for words, name in NAMES.items() if name != account} | {"Other Payables": account}
    binding, _ = bind(tmp_path, graphs["position"], names)
    assert place(POSITION, "Other Payables") not in binding.rows.values()


def test_nonsense_is_refused_even_where_the_arithmetic_holds(tmp_path):
    lines = changed(POSITION, Total_Assets="The kettle whistled in the kitchen")
    _, graphs = graphs_of(sheet_of("position", lines))
    row = place(lines, "The kettle whistled in the kitchen")
    binding, _ = bind(tmp_path, graphs["position"], {**NAMES, "The kettle whistled in the kitchen": "assets"}, NAMES)
    assert row not in binding.rows.values()
    assert {"cash", "current_assets", "liabilities", "equity"} <= binding.rows.keys()


def test_a_line_without_an_amount_is_never_bound(tmp_path):
    lines = [(caption, *(() if caption == "Transfers, Assistance and Subsidy From" else amounts)) for caption, *amounts in PERFORMANCE]
    _, graphs = graphs_of(sheet_of("performance", lines))
    binding, _ = bind(tmp_path, graphs["performance"])
    assert "transfer_in" not in binding.rows and "without an amount" in binding.refused["transfer_in"]
    assert binding.rows["transfer_out"] == place(lines, "Transfers, Assistance and Subsidy To")


def test_a_caption_over_two_rows_is_read_as_one(tmp_path):
    lines = [*PERFORMANCE[:4], ("Maintenance and Other",), ("Operating Expenses", *PERFORMANCE[4][1:]), *PERFORMANCE[5:]]
    _, graphs = graphs_of(sheet_of("performance", lines))
    joined = {**NAMES, 'Operating Expenses (under the heading "Maintenance and Other")': "mooe"}
    binding, _ = bind(tmp_path, graphs["performance"], {**NAMES, "Maintenance and Other": "mooe"}, joined)
    assert binding.rows["mooe"] == place(lines, "Operating Expenses")


def test_unusual_wording_gets_a_question_of_its_own_before_it_is_refused(tmp_path):
    _, graphs = graphs_of(sheet_of("position", changed(POSITION, Inventories="Goods Kept for Use", Receivables="Birds on a wire")))

    class Strict(WordServer):
        def grammar_completion(self, messages, schema, maxTokens=0):
            reply = super().grammar_completion(messages, schema, maxTokens)
            answer = json.loads(reply["content"])
            return reply | dict(content=json.dumps({name: "none" if name[1:].isdigit() else value for name, value in answer.items()}))

    named = {**NAMES, "Goods Kept for Use": "inventories", "Birds on a wire": "receivable"}
    server = Strict(named, {**named, "Birds on a wire": "none"})
    binding = graphBinder.bind_sheet(graphs["position"], AuditHarness(server, folder=tmp_path))
    assert binding.rows["inventories"] == 9 and "receivable" in binding.refused
    alone = [messages[1]["content"] for messages in server.seen if "statement reads:" in messages[1]["content"]]
    assert any("Goods Kept for Use" in text for text in alone) and not any("Total Assets" in text.partition("statement reads:")[2] for text in alone)


@pytest.mark.parametrize("caption,account", [("Transfers, Assistance and Subsidy To", "transfer_in"), ("Transfers, Assistance and Subsidy From", "transfer_out")])
def test_money_going_out_is_never_money_coming_in(tmp_path, caption, account):
    lines = [("Aid" if line[0] == caption else line[0], *line[1:]) for line in PERFORMANCE]
    _, graphs = graphs_of(sheet_of("performance", lines))
    names = {words: name for words, name in NAMES.items() if not words.startswith("Transfers")} | {"Aid": account}
    binding, _ = bind(tmp_path, graphs["performance"], names)
    assert account not in binding.rows and "cannot be" in binding.refused[account]


def test_an_interim_result_is_not_the_final_one(tmp_path):
    _, graphs = graphs_of(sheet_of("performance", PERFORMANCE))
    names = {**NAMES, "Surplus (Deficit) from Current Operation": "surplus"}
    names.pop("Surplus (Deficit) for the Period")
    binding, _ = bind(tmp_path, graphs["performance"], names)
    assert "surplus" not in binding.rows and "interim" in binding.refused["surplus"]


def test_the_total_of_both_sides_is_no_account(tmp_path):
    _, graphs = graphs_of(sheet_of("position", POSITION))
    names = {**NAMES, "Total Liabilities and Net Assets/Equity": "liabilities"}
    names.pop("Total Liabilities")
    binding, _ = bind(tmp_path, graphs["position"], names)
    assert place(POSITION, "Total Liabilities and Net Assets/Equity") not in binding.rows.values()


def test_one_group_of_several_is_not_the_total_of_the_rest(tmp_path):
    lines = [
        ("Cash and Cash Equivalents", "10.00", "9.00"), ("Receivables", "5.00", "4.00"), ("Total Current Assets", "15.00", "13.00"),
        ("Total Non-Current Assets", "40.00", "41.00"), ("Other Assets", "3.00", "2.00"), ("Total Assets", "58.00", "56.00"),
    ]  # fmt: skip
    _, graphs = graphs_of(sheet_of("position", lines))
    binding, server = bind(tmp_path, graphs["position"])
    assert "noncurrent_assets" not in binding.rows and "more groups" in binding.refused["noncurrent_assets"]
    assert binding.rows["current_assets"] == 7 and not any("Thinking" in str(messages) for messages in server.seen)


def test_an_overlooked_account_is_asked_for_once_more(tmp_path):
    _, graphs = graphs_of(sheet_of("position", POSITION))

    class Forgetful(WordServer):
        def grammar_completion(self, messages, schema, maxTokens=0):
            reply = super().grammar_completion(messages, schema, maxTokens)
            answer = json.loads(reply["content"])
            if "assets" in answer:
                answer["cash"] = "none"
            return reply | dict(content=json.dumps(answer))

    server = Forgetful(NAMES)
    binding = graphBinder.bind_sheet(graphs["position"], AuditHarness(server, folder=tmp_path))
    assert binding.rows["cash"] == place(POSITION, "Cash and Cash Equivalents")
    asked = next(messages[1]["content"] for messages in server.seen if "still free" in messages[1]["content"])
    assert "Other Payables" in asked.rpartition("still free")[2] and "Total Assets" not in asked.rpartition("still free")[2]


def decided(tmp_path, *sheets, names=None):
    blocks, _ = structure(BOOK, list(sheets))
    cells = {(sheet["sheet"], cell["address"]): cell for sheet in sheets for row in sheet["rows"] for cell in row["cells"]}

    def reread(sheet, cell):
        return Decimal(cells[sheet, cell]["value"])

    return graphBinder.bind_book(blocks, list(sheets), AuditHarness(WordServer(names or NAMES), folder=tmp_path), reread, (2024, 2023))


def test_arithmetic_proves_and_words_alone_say_so(tmp_path):
    found, _ = decided(tmp_path, *(sheet_of(role, lines) for role, lines in zip(TITLES, (POSITION, PERFORMANCE, CHANGES, CASHFLOW), strict=True)))
    assert {found[account, 2024]["evidence"] for account in ("assets", "liabilities", "equity", "cash", "revenue", "expense", "surplus")} == {TIER1_UNSCOPED}
    assert found["inventories", 2024]["evidence"] == TIER2
    assert found["cash", 2023]["value"] == "200.00" and found["cash", 2023]["checked"]
    assert found["cash", 2024]["provenanceMode"] == VERIFIED


def test_a_failed_equation_leaves_the_amount_out_and_names_the_cells(tmp_path):
    lines = [(caption, *(("1210.00", "980.00") if caption == "Government Equity" else amounts)) for caption, *amounts in POSITION]
    formulas = {"B23": "B21+B22", "C23": "C21+C22"}
    found, _ = decided(tmp_path, sheet_of("position", lines, formulas))
    answer = found["equity", 2024]
    assert not answer["cell"] and answer["reason"] == "identity_failed" and answer["failed_equations"]
    assert any(reading["cell"] == "B22" for group in answer["candidates"] for reading in group)
    assert found["equity", 2023]["value"] == "980.00"


def test_liabilities_may_be_taken_from_their_only_group(tmp_path):
    lines = [line for line in POSITION if line[0] != "Total Liabilities"]
    found, _ = decided(tmp_path, sheet_of("position", lines))
    assert found["liabilities", 2024]["cell"] == found["current_liabilities", 2024]["cell"]
    assert found["liabilities", 2024]["evidence"] == TIER1_UNSCOPED


def test_without_the_model_nothing_is_called_verified(tmp_path):
    _, graphs = graphs_of(sheet_of("position", POSITION))
    binding = graphBinder.bind_sheet(graphs["position"], AuditHarness(None, folder=tmp_path, offlineNoLlm=True))
    assert binding.provenanceMode == SYMBOLIC and not binding.rows


def test_the_request_follows_the_document_and_a_quick_repair_needs_no_thinking(tmp_path):
    server = WordServer(NAMES)
    schema = dict(properties=dict(reasoning={}, cash=dict(enum=["none", "r5"]), confidence={}))
    refusals = [["Look at r5 again."], []]
    task = Task("Question", schema, "r5 Cash and Cash Equivalents", lambda answer: refusals.pop(0), request="Which row?", quickRepairs=1)
    outcome = AuditHarness(server, folder=tmp_path).run(task)
    assert outcome.provenanceMode == REPAIRED and outcome.gear == 1 and outcome.repairs == 1
    assert server.seen[0][1]["content"].endswith("</document>\nWhich row?")
    unsure = AuditHarness(WordServer(NAMES, confidence=0.5), folder=tmp_path).run(Task("Question", schema, request="Which row?"), gear=1)
    assert unsure.provenanceMode == ABSTAINED and unsure.answer is None


PRINTED = [("Municipality of Sta. Example",), ("Province of Sample",)]


def workbook_pages(position):
    def page(title, lines):
        amounts = [(caption, *map(float, values)) for caption, *values in lines]
        return [*PRINTED, (title,), ("As of December 31, 2031",), (None, 2031, 2030), *amounts]

    return page(TITLES["position"], position), page(TITLES["performance"], PERFORMANCE)


def test_a_new_workbook_can_be_read_with_the_graph_engine(tmp_path, monkeypatch):
    monkeypatch.setattr("sampaguita.accounting.graphBinder.TRACES", tmp_path / "traces")
    path = save(tmp_path / "new.xlsx", *workbook_pages(changed(POSITION, Inventories="Goods Kept for Use")))
    names = {**NAMES, "Goods Kept for Use": "inventories"}
    found = newWorkbook.read_workbook(path, known=[("Sample", "Santa Example")], server=WordServer(names))
    read = {(answer["account"], answer["year"]): answer.get("value") for answer in found["accounts"] if answer.get("cell")}
    assert read["inventories", 2031] == "40.00" and read["assets", 2030] == "1180.00"
    assert [reading["provenanceMode"] for reading in found["readings"]] == [VERIFIED, VERIFIED]
    assert [(line["caption"], line["label"]) for line in found["likely"]] == [("Goods Kept for Use", "inventories")]
    assert found["broken"] == []
    plain = newWorkbook.read_workbook(path, known=[("Sample", "Santa Example")])
    assert not {"accounts", "readings", "likely"} & plain.keys()


def test_a_broken_balance_is_found_through_new_wording(tmp_path):
    lines = [(caption, *(("1290.00", "980.00") if caption == "Government Equity" else amounts)) for caption, *amounts in changed(POSITION, Total_Assets="Everything Owned")[:-1]]
    path = save(tmp_path / "new.xlsx", *workbook_pages(lines))
    names = {**NAMES, "Everything Owned": "assets"}
    harnessed = newWorkbook.read_workbook(path, known=[("Sample", "Santa Example")], server=WordServer(names))
    answers = {(answer["account"], answer["year"]): answer for answer in harnessed["accounts"]}
    assert answers["equity", 2031]["reason"] == "identity_failed" and answers["equity", 2030]["cell"]


def test_the_command_never_falls_back_in_silence(tmp_path, monkeypatch):
    class Missing:
        def __enter__(self):
            raise ModelUnavailable("The model is not here.")

        def __exit__(self, *problem):
            return None

    monkeypatch.setattr("sampaguita.model.localLlm.LocalServer", Missing)
    path = save(tmp_path / "new.xlsx", *workbook_pages(POSITION))
    with pytest.raises(SystemExit, match="Nothing was read"):
        lookHere.analyse([str(path), "--engine", "graph"])
    with pytest.raises(SystemExit):
        lookHere.analyse([str(path), "--engine", "graph", "--each"])


def test_the_benchmark_counts_a_second_name_as_wrong_and_starts_with_every_phrase():
    def answer(expect, *given):
        return dict(expect=expect, given=list(given))

    assert graphBenchmark.outcome(answer("cash", "cash")) == "right"
    assert graphBenchmark.outcome(answer("cash")) == "missed"
    assert graphBenchmark.outcome(answer("cash", "cash", "equity")) == "wrong"
    assert graphBenchmark.outcome(answer("none", "cash")) == "wrong" and graphBenchmark.outcome(answer(None)) == "right"
    rows = [dict(phrase=phrase, number=number) for phrase in "abc" for number in range(3)]
    ordered = graphBenchmark.spread(rows, lambda row: row["phrase"])
    assert {row["phrase"] for row in ordered[:3]} == set("abc") and len(ordered) == 9


def test_the_benchmark_changes_one_cell_and_leaves_the_original_alone():
    sheets = [sheet_of("position", POSITION)]
    blocks, _ = structure(BOOK, sheets)
    row = place(POSITION, "Inventories")
    where = graphBenchmark.caption_cell(blocks, blocks[0]["id"], row)
    after = graphBenchmark.reworded(sheets, *where, "Goods")
    assert where == ("position", f"A{row}")
    assert [cell["value"] for line in after[0]["rows"] for cell in line["cells"] if cell["address"] == where[1]] == ["Goods"]
    assert "Goods" not in json.dumps(sheets)
