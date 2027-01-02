from sampaguita.accounting import graphBinder
from sampaguita.core.policy import load_policy


def equations_with(term):
    for identity in load_policy().identities:
        terms = {*identity["plus"], *identity["minus"]}
        if term in terms:
            yield identity["total"], terms - {term}


def sums_of_other_terms(graph, rows):
    found = {}
    for term, row in rows.items():
        below = graph.below(row)
        equations = list(equations_with(term))
        inside = sorted({other for _, others in equations for other in others if rows.get(other) in below})
        isTurnedAround = any(rows.get(total) in below for total, _ in equations)
        if inside and not isTurnedAround:
            found[term] = f"r{row} is a sum that contains {' and '.join(inside)}, so it is not {term} alone"
    return found


def refuse_sums(binding):
    refused = sums_of_other_terms(binding.graph, binding.rows)
    binding.rows = {account: row for account, row in binding.rows.items() if account not in refused}
    binding.refused = binding.refused | refused
    return refused


def read_sheet(graph, harness):
    binding = graphBinder.bind_sheet(graph, harness)
    refuse_sums(binding)
    return binding


def read_book(blocks, sheets, harness, reread, years):
    decided, bindings = graphBinder.bind_book(blocks, sheets, harness, reread, years)
    for binding in bindings:
        rowIds = {account: binding.graph.nodes[row].rowId for account, row in binding.rows.items()}
        for account, reason in refuse_sums(binding).items():
            for year in years:
                if decided.get((account, year), {}).get("row") == rowIds[account]:
                    decided[account, year] = dict(reason="unverified", cell="", proposals=[], refused=reason)
    return decided, bindings
