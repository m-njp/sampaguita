import re
from dataclasses import dataclass, field
from decimal import Decimal

from sampaguita.accounting.accountSolver import TIER1, TIER1_UNSCOPED, TIER2, candidate
from sampaguita.accounting.brokenTotals import candidates, equations
from sampaguita.core.auditHarness import ABSTAINED, SYMBOLIC, TRACES, AuditHarness, Task
from sampaguita.core.policy import STATEMENTS, load_policy, role_definitions_text
from sampaguita.core.shared import display
from sampaguita.model.auditTools import AuditTools, definitions
from sampaguita.model.classNames import NONE
from sampaguita.readers.statementColumns import norm
from sampaguita.readers.statementScope import NOT_STATED
from sampaguita.structure.mathGraph import MAIN, build_graphs, close, render_sheet_outline

SOURCE = "graph"
SECTION_TOTAL = {"assets": "assets", "liabilities": "liabilities", "equity": "equity", "revenue": "revenue", "expenses": "expense"}
CURRENT = {"assets": "current_assets", "liabilities": "current_liabilities"}
RESULT = "revenue - expense = result"
MOST_CANDIDATES = 8
LONGEST_REASONING = 120
MOST_REFUSALS = 2
NOTE = re.compile(r"\([^()]*\)")
RULES = """How to read the sheet:
- Every row starts with its number, such as r12. A [HEADER] row has words but no amount.
- The notes in brackets come from exact arithmetic. "total of r5, r6" means the amounts of r5 and r6 add up to this row. "part of r9" means this row is one of the lines that add up to r9.
How to choose:
1. Read the words of the row itself. A row holds an account when its own words name that account. Other wording with the same meaning counts.
2. If the words of a row do not name money of any kind, or are nonsense, the row holds nothing, wherever it stands and whatever it adds up to.
3. Accounts called "Total" are groups. They belong to the row with the total of the group, never to one line of it. Almost every sheet has such rows, so look for them first.
4. Accounts such as cash, receivables, property, tax or personnel are usually themselves one line of a bigger total. Being "part of" a total does not stop a row from holding such an account.
5. Every other line, such as investments, other payables or a share from national taxes, holds nothing. Never give it the closest account."""
FIND = """For each account, give the row that holds it. Give "none" only when no row does. In "reasoning", write at most ten words about a row with unusual wording, or "usual wording"."""
LOOK_AGAIN = """Most accounts of this sheet are already settled. Only these rows are still free:
{rows}
Look at the accounts of the answer format once more. For each one, give the free row whose own words name it, or "none" when no free row does. In "reasoning", write at most ten words."""
CONFIRM = """These lines were printed in a financial statement, each on its own row. Judge only the words.
{rows}
For each row, give the account whose meaning its words express, in whatever wording. Give "none" when the words express another kind of money, only one part of an account, or nothing about money. In "reasoning", write at most ten words."""
ONE_LINE = """One line of a financial statement reads: {words}
In "reasoning", say in one short sentence what these words mean. Then give the account with that meaning, in whatever wording. Give "none" when the words express another kind of money, only one part of an account, or nothing about money."""


@dataclass
class Binding:
    graph: object
    rows: dict = field(default_factory=dict)
    provenanceMode: str = ABSTAINED
    runs: tuple = ()
    gear: int = 0
    refused: dict = field(default_factory=dict)


def accounts_of(role):
    return sorted(STATEMENTS[role], key=lambda account: load_policy().accounts[account]["tier"])


def answer_schema(fields):
    fields = dict(reasoning=dict(type="string", maxLength=LONGEST_REASONING)) | fields | dict(confidence=dict(type="number", minimum=0, maximum=1))
    return dict(type="object", properties=fields, required=list(fields), additionalProperties=False)


def find_schema(graph):
    rows = [NONE, *(f"r{row}" for row, node in graph.nodes.items() if node.values or node.caption)]
    return answer_schema({account: dict(type="string", enum=rows) for account in accounts_of(graph.role)})


def confirm_schema(graph, rows):
    names = [*accounts_of(graph.role), NONE]
    return answer_schema({f"r{row}": dict(type="string", enum=names) for row in rows})


def chosen_rows(graph, answer):
    return {account: int(answer[account][1:]) for account in accounts_of(graph.role) if answer.get(account, NONE) != NONE}


def look_again(graph, harness, question, outline, rows, settledAccounts):
    missing = [account for account in accounts_of(graph.role) if account not in rows and account not in settledAccounts]
    free = [row for row, node in graph.nodes.items() if node.values and node.caption and row not in rows.values() and row not in graph.combined]
    if not missing or not free:
        return {}, ()
    names = [NONE, *(f"r{row}" for row in free)]
    schema = answer_schema({account: dict(type="string", enum=names) for account in missing})
    listed = "\n".join(f"r{row} {words_of(graph, row)}" for row in free)
    found = harness.run(Task(question, schema, outline, request=LOOK_AGAIN.format(rows=listed)), 1)
    return chosen_rows(graph, found.answer or {}), (found.runId,)


def words_of(graph, row, above=None):
    own = " ".join(graph.nodes[row].caption.split())
    heading = "" if above is None else " ".join(graph.nodes[above].caption.split())
    return f'{own} (under the heading "{heading}")' if heading else own


def heading_of_only_line(graph, row):
    header, node = graph.nodes.get(row - 1), graph.nodes[row]
    following = next((graph.nodes[other] for other in sorted(graph.nodes) if other > row and graph.nodes[other].caption), None)
    if header is None or not header.is_header or not header.caption or node.indent <= header.indent:
        return None
    return row - 1 if following is None or following.indent <= header.indent else None


def unfinished_group(graph, rows):
    for identity in load_policy().identities:
        total, parts = rows.get(identity["total"]), [rows.get(name) for name in identity["plus"]]
        rest = [name for name in identity["plus"] if name not in CURRENT.values()]
        if len(rest) != 1 or len(parts) != 2 or None in parts or total not in graph.edges:
            continue
        carrying = {part for _, part in graph.edges[total].parts if not graph.nodes[part].is_zero}
        if set(parts) < carrying:
            yield rest[0]


def usable_rows(graph, rows):
    kept, above, refused = {}, {}, {}
    for account, row in rows.items():
        node, following = graph.nodes[row], graph.nodes.get(row + 1)
        if not node.is_header:
            kept[account] = row
        elif following is not None and following.values and row + 1 not in rows.values():
            kept[account], above[row + 1] = row + 1, row
        else:
            refused[account] = "this line is printed without an amount"
    for account in list(unfinished_group(graph, kept)):
        refused[account] = "the sheet lists more groups, so no single row holds this total"
        del kept[account]
    return kept, above, refused


def may_share(one, other):
    return any(other in identity["plus"] and identity["total"] == one and identity["onlyWithout"] for identity in load_policy().identities)


def shares(rows):
    names = list(rows)
    for position, one in enumerate(names):
        for other in names[position + 1 :]:
            if rows[one] == rows[other] and not (may_share(one, other) or may_share(other, one)):
                yield one, other


def enclosing_total(graph, row):
    for total in graph.parents(row):
        edge = graph.edges[total]
        carrying = [part for _, part in edge.parts if not graph.nodes[part].is_zero]
        if edge.kind != "printed_difference" and all(sign > 0 for sign, _ in edge.parts) and len(carrying) > 1 and total not in graph.combined:
            return total
    return None


def section_problem(graph, account, rows):
    rule, row = load_policy().accounts[account], rows[account]
    if graph.nodes[row].is_zero:
        return None
    total = SECTION_TOTAL.get(rule["requiredSection"])
    required = [total, CURRENT.get(rule["requiredSection"]) if rule["requiredSubsection"] else None]
    for name in required:
        if name and name != account and name in rows and rows[name] in graph.edges and rows[name] != row and row not in graph.below(rows[name]):
            return f"{account}: r{row} is not part of {name} (r{rows[name]})."
    for section in rule["forbiddenSections"]:
        name = SECTION_TOTAL[section]
        if name in rows and (row == rows[name] or row in graph.below(rows[name])):
            return f"{account}: r{row} is a part of {name} (r{rows[name]}), so it cannot be {account}."
    return None


def weights(graph, total):
    found, waiting = {total: 1}, [total]
    while waiting:
        row = waiting.pop()
        for sign, part in graph.edges[row].parts if row in graph.edges else ():
            if part not in found:
                found[part] = found[row] * sign
                waiting.append(part)
    return found


def direction_problems(graph, rows):
    for identity in load_policy().identities:
        if not identity["minus"] or identity["total"] not in rows:
            continue
        final = rows[identity["total"]]
        if later := graph.parents(final):
            yield identity["total"], f"{identity['total']}: r{final} is only an interim result, because r{max(later)} ({words_of(graph, max(later))}) still adds to it or takes from it. Give the final result, or none."
        weight = weights(graph, final)
        for account in identity["optional"]:
            effects = [weight.get(rows[account], 0) * amount for amount in graph.nodes[rows[account]].values.values()] if account in rows else []
            isAdded, isTaken = any(effect > 0 for effect in effects), any(effect < 0 for effect in effects)
            if account in identity["plus"] and isTaken and not isAdded:
                yield account, f"{account}: r{rows[account]} lowers {identity['total']} (r{rows[identity['total']]}), so its money goes out. It cannot be {account}."
            if account in identity["minus"] and isAdded and not isTaken:
                yield account, f"{account}: r{rows[account]} raises {identity['total']} (r{rows[identity['total']]}), so its money comes in. It cannot be {account}."


def is_group_inside_another(graph, account, row):
    isPart = any(account in (*identity["plus"], *identity["minus"]) for identity in load_policy().identities)
    return load_policy().accounts[account]["tier"] == 1 and isPart and row in graph.edges


def detail_problems(graph, rows):
    for account, row in rows.items():
        total = enclosing_total(graph, row)
        if total is not None and total not in rows.values() and not is_group_inside_another(graph, account, row):
            yield f"{account}: r{row} is one line of r{total} ({words_of(graph, total)}), but r{total} got no account. First decide which account r{total} holds. If it holds {account}, give r{total} instead of r{row}."


def bare_name(text):
    return norm(NOTE.sub(" ", text)).removeprefix("total ").strip()


def is_detail_with_group_name(graph, account, rows):
    accounts, row = load_policy().accounts, rows[account]
    total = enclosing_total(graph, row)
    isNamedLikeIt = bare_name(graph.nodes[row].caption) == bare_name(accounts[account]["name"])
    if accounts[account]["tier"] != 1 or row in graph.edges or total is None or isNamedLikeIt:
        return False
    groups = {rows[name] for name in rows if accounts[name]["tier"] == 1}
    carrying = {part for _, part in graph.edges[total].parts if not graph.nodes[part].is_zero}
    return total not in groups or not carrying <= groups


def row_problems(graph, rows):
    for account, row in rows.items():
        node = graph.nodes[row]
        if not node.isReadable:
            yield account, f"{account}: the amount of r{row} cannot be read."
            continue
        if row in graph.combined:
            yield account, f"{account}: r{row} is the total of several groups, equal to another grand total. It is not one account."
            continue
        if is_detail_with_group_name(graph, account, rows):
            total = enclosing_total(graph, row)
            yield account, f"{account}: r{row} is only one line of r{total} ({words_of(graph, total)}). The name of a group never belongs to one of its lines. Give the row with the total of the group, or none."
            continue
        if problem := section_problem(graph, account, rows):
            yield account, problem
    yield from direction_problems(graph, rows)
    for one, other in shares(rows):
        yield one, f"r{rows[one]} was given to both {one} and {other}. Its own words can name only one of them."


def amounts(graph, rows, year):
    return {account: graph.nodes[row].values[year] for account, row in rows.items() if year in graph.nodes[row].values}


def combined_amount(graph, year):
    found = [graph.nodes[row].values[year] for row in graph.combined if year in graph.nodes[row].values]
    return found[0] if len(found) == 1 else None


def identity_checks(graph, rows, year):
    values = amounts(graph, rows, year)
    both = combined_amount(graph, year)
    if both is not None:
        values |= {line: both for line in load_policy().combinedLines}
    for identity in load_policy().identities:
        if identity["statement"] != graph.role or identity["total"] not in values or any(name in values for name in identity["onlyWithout"]):
            continue
        needed = {*identity["plus"], *identity["minus"]} - set(identity["optional"])
        plus = [name for name in identity["plus"] if name in values]
        minus = [name for name in identity["minus"] if name in values]
        if not needed <= {*plus, *minus} or len(plus) + len(minus) < identity["fewestParts"]:
            continue
        computed = sum((values[name] for name in plus), Decimal(0)) - sum((abs(values[name]) for name in minus), Decimal(0))
        gap = values[identity["total"]] - computed
        holds = close(computed, values[identity["total"]])
        if holds or not (identity["optional"] or identity["onlyWithout"]):
            isNamed = bool(values[identity["total"]])
            yield dict(name=identity["name"], holds=holds, residual=str(gap), proves=(identity["total"], *plus, *minus) if isNamed else ())


def result_checks(graph, rows, year):
    if "revenue" not in rows or "expense" not in rows:
        return
    for edge in graph.edges.values():
        carrying = {(sign, part) for sign, part in edge.parts if not graph.nodes[part].is_zero}
        if carrying == {(1, rows["revenue"]), (-1, rows["expense"])} and year in edge.holds:
            yield dict(name=RESULT, holds=True, residual="0", proves=("revenue", "expense"))
    surplus = rows.get("surplus")
    if surplus and {rows["revenue"], rows["expense"]} <= graph.below(surplus) and not graph.parents(surplus):
        edges = [graph.edges[row] for row in (surplus, *graph.below(surplus)) if row in graph.edges]
        if all(year in edge.holds for edge in edges):
            yield dict(name="surplus = everything above it", holds=True, residual="0", proves=("surplus",))


def link_checks(graph, rows, year):
    for rule in load_policy().crossLinks:
        row = rows.get(rule["account"]) if rule["statement"] == graph.role else None
        for link in graph.links:
            isFitting = link.row == row and link.year == year and link.otherRole == rule["otherStatement"] and link.tag == rule["tag"]
            if isFitting and (link.isLast or rule["tag"] == "FLOW_MATCH"):
                yield dict(name=rule["name"], holds=True, residual="0", proves=(rule["account"],))
                break


def checks_of(graph, rows, year):
    return [*identity_checks(graph, rows, year), *result_checks(graph, rows, year), *link_checks(graph, rows, year)]


def equation_problems(graph, rows):
    for year in graph.years:
        for check in identity_checks(graph, rows, year):
            if not check["holds"] and all(not edge.fails for edge in graph.edges.values()):
                yield f"{check['name']} does not hold in {year} with these rows, although every total in the sheet adds up. One of these accounts has the wrong row: {', '.join(check['proves'])}."


def find_check(graph):
    tries = []

    def check(answer):
        tries.append(answer)
        rows, _, _ = usable_rows(graph, chosen_rows(graph, answer))
        overlooked = detail_problems(graph, rows) if len(tries) == 1 else ()
        wrong = (*(problem for _, problem in row_problems(graph, rows)), *equation_problems(graph, rows)) if len(tries) <= MOST_REFUSALS else ()
        return [*overlooked, *wrong]

    return check


def question_of(graph):
    return f"{role_definitions_text(load_policy(), graph.role)}\n{RULES}"


def asked_rows(graph, rows):
    asked = set(rows.values())
    asked |= {total for row in rows.values() if (total := enclosing_total(graph, row)) is not None}
    return sorted(row for row in asked if graph.nodes[row].caption)


def official_names(graph, asked):
    written = {norm(load_policy().accounts[account]["name"]): account for account in accounts_of(graph.role)}
    return {row: account for row in asked if (account := written.get(norm(graph.nodes[row].caption)))}


def names_by_words(graph, harness, rows, above):
    asked = asked_rows(graph, rows)
    names, runs, meanings = official_names(graph, asked), [], role_definitions_text(load_policy(), graph.role)
    words = {row: words_of(graph, row, above.get(row) or heading_of_only_line(graph, row)) for row in asked if row not in names}
    if words:
        listed = "\n".join(f"r{row} {text}" for row, text in words.items())
        found = harness.run(Task(meanings, confirm_schema(graph, words), request=CONFIRM.format(rows=listed)), 1)
        runs.append(found.runId)
        names |= {int(name[1:]): account for name, account in (found.answer or {}).items() if name[1:].isdigit()}
    for account, row in rows.items():
        if row not in words or names.get(row) == account or may_share(account, names.get(row)):
            continue
        schema = answer_schema(dict(account=dict(type="string", enum=[*accounts_of(graph.role), NONE])))
        alone = harness.run(Task(meanings, schema, request=ONE_LINE.format(words=words[row])), 1)
        runs.append(alone.runId)
        if (alone.answer or {}).get("account") == account:
            names[row] = account
    return names, runs


def confirmed(graph, rows, names):
    kept, refused = {}, {}
    for account, row in rows.items():
        total = enclosing_total(graph, row)
        if total is not None and total not in rows.values() and names.get(total) == account:
            row = total
        if names.get(row) == account or may_share(account, names.get(row)):
            kept[account] = row
        else:
            refused[account] = "the two readings of the words differ"
    return kept, refused


def settled(graph, rows):
    rows, refused = dict(rows), {}
    while found := dict(row_problems(graph, rows)):
        for account, problem in found.items():
            refused[account] = problem
            rows.pop(account, None)
    return rows, refused


def promoted(graph, rows):
    for identity in load_policy().identities:
        part = identity["plus"][0] if identity["onlyWithout"] else None
        if identity["statement"] != graph.role or not part or identity["total"] in rows or part not in rows or any(name in rows for name in identity["onlyWithout"]):
            continue
        attempt = rows | {identity["total"]: rows[part]}
        proven = [check for year in graph.years for check in identity_checks(graph, attempt, year) if check["name"] != identity["name"] and identity["total"] in check["proves"]]
        if proven and all(check["holds"] for check in proven):
            rows = attempt
    return rows


def bind_sheet(graph, harness, gear=None):
    outline, question = render_sheet_outline(graph), question_of(graph)
    found = harness.run(Task(question, find_schema(graph), outline, find_check(graph), request=FIND, symbolic={}, quickRepairs=1), gear)
    binding = Binding(graph, provenanceMode=found.provenanceMode, runs=(found.runId,), gear=found.gear)
    if found.provenanceMode in (ABSTAINED, SYMBOLIC) or not found.answer:
        return binding
    rows, above, headers = usable_rows(graph, chosen_rows(graph, found.answer))
    more, runs = look_again(graph, harness, question, outline, rows, headers)
    binding.runs += runs
    rows, _, unfinished = usable_rows(graph, more | rows)
    headers |= unfinished
    names, runs = names_by_words(graph, harness, rows, above)
    binding.runs += tuple(runs)
    kept, unsure = confirmed(graph, rows, names)
    kept, refused = settled(graph, kept)
    binding.rows, binding.refused = promoted(graph, kept), headers | unsure | refused
    return binding


def evidence_of(account, checks, scope):
    failed = [check for check in checks if not check["holds"] and account in check["proves"]]
    if any(check["holds"] and account in check["proves"] for check in checks):
        return TIER1_UNSCOPED if scope == NOT_STATED else TIER1, []
    return (TIER2, []) if not failed else ("", failed)


def typo_candidates(block, year):
    return candidates(equations(block, year))[:MOST_CANDIDATES]


def decision(block, binding, account, year, reread):
    row = binding.rows.get(account)
    if row is None:
        return dict(reason="unverified" if account in binding.refused else "no_candidate", cell="", proposals=[], refused=binding.refused.get(account, ""))
    source = next(item for item in block["rows"] if item["row"] == row)
    found = candidate(block, source, account, year, SOURCE)
    if found is None:
        return dict(reason="no_amount", cell="", proposals=[])
    checks = checks_of(binding.graph, binding.rows, year)
    evidence, failed = evidence_of(account, checks, block.get("scope", ""))
    if failed:
        return dict(reason="identity_failed", cell="", proposals=[], failed_equations=failed, candidates=typo_candidates(block, year))
    again = reread(found["sheet"], found["cell"])
    isSame = again is not None and display(again) == found["value"]
    mine = [dict(name=check["name"], holds=check["holds"], residual=check["residual"]) for check in checks if account in check["proves"]]
    return found | dict(
        cell=found["cell"] if isSame else "",
        value=str(found["value"]),
        children=[part for _, part in binding.graph.edges[row].parts] if row in binding.graph.edges else [],
        status="semantic",
        evidence=evidence,
        checked=isSame,
        source=str(again),
        checks=mine,
        reason="" if isSame else "reread_mismatch",
        provenanceMode=binding.provenanceMode,
    )


def sheet_harness(server, source, sheets, raw, folder=TRACES):
    tools = AuditTools((source,), (source.province, source.town, source.year), {source: (sheets, raw)})
    offered = [tool for tool in definitions() if tool["function"]["name"] == "inspect_sheet_window"]
    return AuditHarness(server, tools, offered, folder=folder)


def is_doubtful(binding, account):
    graph = binding.graph
    failed = [check for year in graph.years for check in identity_checks(graph, binding.rows, year) if not check["holds"] and account in check["proves"]]
    return bool(failed) and all(not edge.fails for edge in graph.edges.values())


def name_rows(blocks, bindings):
    blockById = {block["id"]: block for block in blocks}
    for binding in bindings:
        if binding.provenanceMode == ABSTAINED:
            continue
        names = {}
        for account in accounts_of(binding.graph.role):
            if account in binding.rows and not is_doubtful(binding, account):
                names.setdefault(binding.rows[account], account)
        for row in blockById[binding.graph.blockId]["rows"]:
            row["account"] = dict(cls=names.get(row["row"]), tier=SOURCE, tried=[])


def new_meanings(lines, bindings):
    named = {binding.graph.nodes[row].rowId: account for binding in bindings for account, row in binding.rows.items() if not is_doubtful(binding, account)}
    unknown = [line for line in lines if line["label"] is None and line["caption"] and not (line["votes"] or {}).get("T")]
    return [(line, named[line["id"]]) for line in unknown if line["id"] in named]


def bind_book(blocks, sheets, harness, reread, years):
    graphs = build_graphs(blocks, sheets)
    blockById = {block["id"]: block for block in blocks}
    bindings = [bind_sheet(graph, harness) for graph in graphs if graph.role in MAIN]
    out = {}
    for binding in bindings:
        block = blockById[binding.graph.blockId]
        for account in accounts_of(binding.graph.role):
            for year in years:
                answer = decision(block, binding, account, year, reread)
                before = out.get((account, year))
                if before is None or (answer.get("cell") and not before.get("cell")):
                    out[account, year] = answer
                elif answer.get("cell") and before.get("cell"):
                    isSame = answer["value"] == before["value"]
                    out[account, year] = dict(reason="ambiguous" if isSame else "sheets_disagree", cell="", proposals=[])
    return out, bindings
