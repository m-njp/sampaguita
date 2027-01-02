import re
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from itertools import product

from openpyxl.formula.translate import Translator, TranslatorError

from sampaguita.core.policy import STATEMENT_NAMES, load_policy
from sampaguita.core.shared import display, number
from sampaguita.structure.statementCascade import terms

TOLERANCE = load_policy().tolerances["equationPesos"]
MAIN = tuple(STATEMENT_NAMES)
OTHER_NAMES = {"changes": "Statement of Changes in Net Assets/Equity", "cashflow": "Statement of Cash Flows"}
MOST_UNITS = 60
MOST_SIGNED = 7
LONGEST_CAPTION = 110
ZERO = Decimal(0)
COLUMN = re.compile(r"\$?([A-Z]{1,3})\$?\d+")


@dataclass(frozen=True)
class Node:
    row: int
    rowId: str
    caption: str
    indent: int
    values: dict
    cells: dict
    isReadable: bool = True

    @property
    def is_header(self):
        return not self.values and self.isReadable

    @property
    def is_zero(self):
        return bool(self.values) and not any(self.values.values())


@dataclass(frozen=True)
class Edge:
    kind: str
    total: int
    parts: tuple
    holds: tuple
    fails: tuple = ()


@dataclass(frozen=True)
class Link:
    tag: str
    row: int
    year: int
    otherRole: str
    otherSheet: str
    otherRow: int
    isLast: bool


@dataclass
class MathGraph:
    sheet: str
    blockId: str
    role: str
    years: tuple
    nodes: dict
    edges: dict = field(default_factory=dict)
    singleChildOf: dict = field(default_factory=dict)
    equals: dict = field(default_factory=dict)
    combined: set = field(default_factory=set)
    links: list = field(default_factory=list)

    def parents(self, row):
        return [edge.total for edge in self.edges.values() if any(part == row for _, part in edge.parts)]

    def first_row(self, row):
        seen, waiting, first = {row}, [row], row
        while waiting:
            edge = self.edges.get(waiting.pop())
            for _, part in edge.parts if edge else ():
                if part not in seen:
                    seen.add(part)
                    waiting.append(part)
                    first = min(first, part)
        return first

    def below(self, row):
        seen, waiting = set(), [row]
        while waiting:
            edge = self.edges.get(waiting.pop())
            new = [part for _, part in edge.parts if part not in seen] if edge else []
            seen.update(new)
            waiting += new
        return seen


def close(one, other):
    return abs(one - other) <= TOLERANCE


def node_of(row):
    values, cells, isReadable = {}, {}, True
    for year, amount in row["amounts"].items():
        if len(amount["cells"]) > 1 or amount["errors"] or amount["uncached"]:
            isReadable = False
        elif amount["cells"]:
            values[year] = display(number(amount["cells"][0]))
            cells[year] = amount["cells"][0]["address"]
    return Node(row["row"], row["id"], row["caption"], row["indent"], values, cells, isReadable)


def value(graph, row, year):
    return graph.nodes[row].values.get(year, ZERO)


def checked_edge(graph, kind, total, partsByYear):
    holds, fails = [], []
    for year, parts in partsByYear.items():
        printed = graph.nodes[total].values.get(year)
        if printed is None:
            continue
        computed = sum((sign * value(graph, part, year) for sign, part in parts), ZERO)
        (holds if close(computed, printed) else fails).append(year)
    return Edge(kind, total, next(iter(partsByYear.values())), tuple(holds), tuple(fails))


def shared_masters(sheet):
    return {
        cell["attributes"]["si"]: cell
        for row in sheet["rows"]
        for cell in row["cells"]
        if cell.get("formula") and cell.get("attributes", {}).get("t") == "shared"
    }


def own_formula(cell, masters):
    attributes = cell.get("attributes") or {}
    if cell.get("formula") or attributes.get("t") != "shared":
        return cell.get("formula") or ""
    master = masters.get(attributes.get("si"))
    if master is None:
        return ""
    try:
        return Translator("=" + master["formula"].lstrip("="), origin=master["address"]).translate_formula(cell["address"])
    except TranslatorError:
        return ""


def formula_edges(graph, rows, sheet):
    masters = shared_masters(sheet)
    for row in rows:
        partsByYear = {}
        for year, amount in row["amounts"].items():
            if len(amount["cells"]) != 1:
                continue
            cell = amount["cells"][0]
            found = terms(own_formula(cell, masters))
            column = COLUMN.fullmatch(cell["address"])[1]
            if not found or any(name != column for _, name, _, _ in found):
                continue
            parts = tuple(
                (-1 if sign == "-" else 1, part)
                for sign, _, first, last in found
                for part in range(first, last + 1)
                if part in graph.nodes and part != row["row"] and not graph.nodes[part].is_header
            )
            if parts:
                partsByYear[year] = parts
        if partsByYear:
            graph.edges[row["row"]] = checked_edge(graph, "formula", row["row"], partsByYear)


def mark_single_child_totals(graph):
    numeric = [node for node in graph.nodes.values() if any(node.values.values())]
    for before, node in zip(numeric, numeric[1:], strict=False):
        isSame = all(close(before.values.get(year, ZERO), node.values.get(year, ZERO)) for year in graph.years)
        edge = graph.edges.get(node.row)
        if isSame and edge is None:
            graph.edges[node.row] = checked_edge(graph, "single_child", node.row, {year: ((1, before.row),) for year in graph.years})
    for total, edge in graph.edges.items():
        carrying = [part for _, part in edge.parts if any(graph.nodes[part].values.values())]
        if len(carrying) == 1 and edge.holds and not edge.fails and edge.parts[0][0] == 1:
            graph.singleChildOf[carrying[0]] = total


def units_above(graph, row):
    found, cursor = [], row - 1
    while cursor > 0 and len(found) < MOST_UNITS:
        node = graph.nodes.get(cursor)
        if node is None or not node.values:
            cursor -= 1
            continue
        found.append(cursor)
        cursor = graph.first_row(cursor) - 1
    return found


def holding_years(graph, row, parts):
    held = []
    for year in graph.years:
        printed = graph.nodes[row].values.get(year)
        if not printed or sum(bool(value(graph, part, year)) for _, part in parts) < 2:
            continue
        if close(sum((sign * value(graph, part, year) for sign, part in parts), ZERO), printed):
            held.append(year)
    return held


def best_reading(graph, row, readings):
    printed = [year for year in graph.years if graph.nodes[row].values.get(year)]
    partial = None
    for parts in readings:
        held = holding_years(graph, row, parts)
        if held and len(held) == len(printed):
            return parts
        partial = partial or (parts if held else None)
    return partial


def zero_lines(graph, first):
    found, cursor = [], first - 1
    while (node := graph.nodes.get(cursor)) is not None and node.is_zero:
        found.append((1, cursor))
        cursor -= 1
    return found


def add_printed(graph, row, parts, kind):
    parts = tuple(sorted([*parts, *zero_lines(graph, min(graph.first_row(part) for _, part in parts))], key=lambda part: part[1]))
    graph.edges[row] = checked_edge(graph, kind, row, dict.fromkeys(graph.years, parts))


def printed_sum_edges(graph):
    for row, node in graph.nodes.items():
        if row in graph.edges or not any(node.values.values()):
            continue
        units = units_above(graph, row)
        readings = ([(1, unit) for unit in units[:count]] for count in range(2, len(units) + 1))
        if parts := best_reading(graph, row, readings):
            add_printed(graph, row, parts, "printed_sum")


def restates(graph, row, parts):
    top = parts[-1][1]
    members = {row, *(part for sign, part in parts if sign < 0)}
    return any(
        members <= graph.below(total) and all(close(value(graph, total, year), value(graph, top, year)) for year in graph.years)
        for total in graph.edges
        if total > row
    )


def printed_difference_edges(graph):
    for row, node in graph.nodes.items():
        if row in graph.edges or not any(node.values.values()):
            continue
        units = [unit for unit in units_above(graph, row) if not graph.nodes[unit].is_zero][:MOST_SIGNED]
        readings = (
            [*zip(signs, units[: count - 1], strict=True), (1, units[count - 1])]
            for count in range(2, len(units) + 1)
            for signs in product((1, -1), repeat=count - 1)
        )
        parts = best_reading(graph, row, readings)
        if parts and not restates(graph, row, parts):
            kind = "printed_difference" if any(sign < 0 for sign, _ in parts) else "printed_sum"
            add_printed(graph, row, parts, kind)


def chained(graph, row, other):
    return other in graph.below(row) or row in graph.below(other)


def intra_sheet_equality_edges(graph):
    numeric = [node for node in graph.nodes.values() if any(node.values.values())]
    for position, node in enumerate(numeric):
        for other in numeric[position + 1 :]:
            isSame = all(close(node.values.get(year, ZERO), other.values.get(year, ZERO)) for year in graph.years)
            if not isSame or chained(graph, node.row, other.row):
                continue
            graph.equals.setdefault(node.row, set()).add(other.row)
            graph.equals.setdefault(other.row, set()).add(node.row)
            edge = graph.edges.get(other.row)
            if edge and len([part for _, part in edge.parts if any(graph.nodes[part].values.values())]) > 1 and node.row in graph.edges:
                graph.combined.add(other.row)


def last_row(graph, year):
    return max((row for row, node in graph.nodes.items() if node.values.get(year)), default=None)


def cross_sheet_edges(graphs):
    tags = {(link["statement"], link["otherStatement"]): link["tag"] for link in load_policy().crossLinks}
    for graph in graphs:
        for other in graphs:
            tag = tags.get((graph.role, other.role))
            if tag is None:
                continue
            for year in set(graph.years) & set(other.years):
                places, last = defaultdict(list), last_row(other, year)
                for row, node in other.nodes.items():
                    if node.values.get(year):
                        places[node.values[year]].append(row)
                for row, node in graph.nodes.items():
                    for otherRow in places.get(node.values.get(year), ()):
                        graph.links.append(Link(tag, row, year, other.role, other.sheet, otherRow, otherRow == last))


def build_graph(block, sheet):
    years = tuple(year for year, axis in block["axes"].items() if axis["columns"])
    graph = MathGraph(block["sheet"], block["id"], block["role"], years, {row["row"]: node_of(row) for row in block["rows"]})
    formula_edges(graph, block["rows"], sheet)
    mark_single_child_totals(graph)
    printed_sum_edges(graph)
    printed_difference_edges(graph)
    intra_sheet_equality_edges(graph)
    return graph


def build_graphs(blocks, sheets):
    sheetByName = {sheet["sheet"]: sheet for sheet in sheets}
    roles = (*MAIN, *OTHER_NAMES)
    graphs = [build_graph(block, sheetByName[block["sheet"]]) for block in blocks if block.get("status") == "ok" and block["role"] in roles]
    cross_sheet_edges(graphs)
    return graphs


def row_list(rows):
    return ", ".join(f"r{row}" for row in rows)


def notes_on(graph, node):
    edge = graph.edges.get(node.row)
    if edge:
        carrying = [(sign, part) for sign, part in edge.parts if not graph.nodes[part].is_zero]
        plus, minus = [part for sign, part in carrying if sign > 0], [part for sign, part in carrying if sign < 0]
        if minus:
            yield f"result of {row_list(plus)} less {row_list(minus)}" if plus else f"takes away {row_list(minus)}"
        elif len(plus) == 1:
            yield f"total of its only line {row_list(plus)}"
        elif plus:
            yield f"total of {row_list(plus)}"
        if edge.fails:
            yield "does not add up in every year"
    parents = graph.parents(node.row)
    if parents:
        yield f"part of {row_list(parents)}"
    if same := graph.equals.get(node.row):
        yield f"same amount as {row_list(sorted(same))}"
    for tag, role in sorted({(link.tag, link.otherRole) for link in graph.links if link.row == node.row and (link.isLast or link.tag == "FLOW_MATCH")}):
        place = "last line of the" if tag == "CLOSING_MATCH" else "also in the"
        yield f"[{tag}] {place} {OTHER_NAMES[role]}"
    if node.is_zero:
        yield "zero"
    if not node.isReadable:
        yield "amount cannot be read"


def render_sheet_outline(graph):
    lines = [f"{STATEMENT_NAMES.get(graph.role) or OTHER_NAMES[graph.role]}, sheet \"{graph.sheet}\""]
    shallowest = min((node.indent for node in graph.nodes.values() if node.caption), default=0)
    for node in graph.nodes.values():
        if not node.caption and not node.values:
            continue
        words = " ".join(node.caption.split())[:LONGEST_CAPTION] or "(no words)"
        space = "  " * min((node.indent - shallowest) // 4, 4) if node.caption else ""
        if node.is_header:
            lines.append(f"{space}r{node.row} [HEADER] {words}")
            continue
        notes = "; ".join(notes_on(graph, node))
        lines.append(f"{space}r{node.row} {words}" + (f" ({notes})" if notes else ""))
    return "\n".join(lines)
