import json
from dataclasses import FrozenInstanceError
from decimal import Decimal
from pathlib import Path

import pytest

from sampaguita.accounting import (
    accountSolver,
    brokenTotals,
    interfundReciprocals,
    statementChecks,
    staticRollup,
    summaryGaps,
    tableSlips,
)
from sampaguita.blindValidation import highlightScoring
from sampaguita.blindValidation.preBlindFreeze import frozen_files
from sampaguita.core import shared
from sampaguita.core.policy import (
    POLICY_PATH,
    load_policy,
    read_policy,
    role_definitions_text,
    upper_bound,
)
from sampaguita.model import matchingScores
from sampaguita.model.classNames import LABELS, NONE, PERFORMANCE, POSITION
from sampaguita.model.faceStatementOntology import (
    CLASS,
    FORBIDDEN,
    HIGHLIGHTS,
    OUTSIDE,
    ROLE,
    SECTION,
    SUBSECTION,
)
from sampaguita.reports.builders import panelReading, tracedFindings
from sampaguita.structure import statementCascade
from verification.checks import rangeReview

POLICY = load_policy()


def saved_policy():
    return json.loads(POLICY_PATH.read_text(encoding="utf8"))


def profile_of(record):
    return record["profiles"][record["activeProfile"]]


def test_policy_loads_under_arbitrary_cwd(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    assert read_policy(POLICY_PATH) == POLICY
    assert POLICY.policySha256 == shared.sha(POLICY_PATH)


def test_every_level_of_the_policy_is_frozen():
    with pytest.raises(FrozenInstanceError):
        POLICY.profile = "other"
    for frozen in (POLICY.tolerances, POLICY.accounts, POLICY.accounts["cash"], POLICY.runtime["textMode"], POLICY.identities[0]):
        with pytest.raises(TypeError):
            frozen["added"] = 1
    assert isinstance(POLICY.accounts["cash"]["meanings"], tuple) and isinstance(POLICY.identities[0]["plus"], tuple)


def test_ontology_section_and_subsection_parity():
    accounts = POLICY.accounts
    assert tuple(accounts) == LABELS
    assert {label: account["statement"] for label, account in accounts.items() if label != NONE} == ROLE
    assert {label: account["requiredSection"] for label, account in accounts.items() if account["requiredSection"]} == SECTION
    assert {label: account["requiredSubsection"] for label, account in accounts.items() if account["requiredSubsection"]} == SUBSECTION
    assert {label: frozenset(account["forbiddenSections"]) for label, account in accounts.items() if account["forbiddenSections"]} == FORBIDDEN
    assert set(ROLE) == {*POSITION, *PERFORMANCE} and ROLE["cash"] == "position" and ROLE["tax"] == "performance"
    assert SUBSECTION == dict.fromkeys(("cash", "receivable", "inventories"), "current")
    assert SECTION["trust_liabilities"] == "liabilities" and FORBIDDEN["surplus"] == {"assets", "liabilities", "equity", "revenue"}
    assert accounts["ppe"]["subsection"] == "noncurrent" and not accounts["ppe"]["requiredSubsection"]
    assert POLICY.highlights == HIGHLIGHTS and POLICY.highlightClassMap == CLASS
    assert POLICY.outsideAccounts == OUTSIDE and all(OUTSIDE.values())


def test_only_the_meaning_of_expense_differs_from_the_recorded_definitions():
    written = json.loads(Path("reference/accountDefinitions.json").read_text(encoding="utf8"))
    current = {label: dict(name=account["name"], meanings=list(account["meanings"])) for label, account in POLICY.accounts.items()}
    assert current.keys() == written.keys() and [label for label in current if current[label] != written[label]] == ["expense"]
    assert current["expense"]["name"] == written["expense"]["name"] and "before transfers" in current["expense"]["meanings"][0]


def test_equations_agree_with_the_account_solver():
    equations = {identity["name"]: identity for identity in POLICY.identities}
    assert len(equations) == 8
    for parent, children in accountSolver.PARENTS.items():
        assert equations[f"{parent}_split"]["total"] == parent and equations[f"{parent}_split"]["plus"] == children
    assert equations["expense_composition"]["plus"] == accountSolver.COMPONENTS
    links = {link["name"]: link for link in POLICY.crossLinks}
    assert len(links) == 3
    assert set(accountSolver.CLOSING) == {"equity", "cash"}
    for account, (statement, _) in accountSolver.CLOSING.items():
        assert links[f"closing_{account}"]["account"] == account and links[f"closing_{account}"]["otherStatement"] == statement


def test_every_consumer_reads_its_tolerance_from_the_policy():
    equation, peso, line, cent = (POLICY.tolerances[name] for name in ("equationPesos", "summaryPesos", "lineHintPesos", "cent"))
    assert (equation, peso, line, cent) == (Decimal("0.05"), Decimal("1.00"), Decimal("0.005"), Decimal("0.01"))
    for module in (accountSolver, brokenTotals, interfundReciprocals, staticRollup, statementCascade, highlightScoring):
        assert module.TOLERANCE is equation, module.__name__
    assert rangeReview.LIMIT is equation and brokenTotals.LINE_TOLERANCE is line and shared.CENT is cent
    assert panelReading.PESO is peso and tracedFindings.ONE_PESO is peso
    assert statementChecks.ONE_PESO == tableSlips.PESO == 100 and summaryGaps.SMALLEST_GAP == 5


def test_matching_limits_keep_their_values():
    assert matchingScores.MOST_WRONG == 0.01


@pytest.mark.parametrize("trials", [1, 30, 300])
def test_upper_bound_matches_the_closed_form_without_mistakes(trials):
    assert upper_bound(0, trials) == pytest.approx(1 - 0.05 ** (1 / trials))
    assert upper_bound(0, trials, 0.9) == pytest.approx(1 - 0.1 ** (1 / trials))


def test_upper_bound_has_one_home_and_admits_ignorance():
    assert upper_bound(0, 0) == upper_bound(5, 5) == upper_bound(6, 5) == 1.0
    assert upper_bound(1, 300) > upper_bound(0, 300)


@pytest.mark.parametrize("role,labels,others", [("position", POSITION, PERFORMANCE), ("performance", PERFORMANCE, POSITION)])
def test_definitions_name_one_statement_and_no_amount(role, labels, others):
    text = role_definitions_text(POLICY, role)
    assert [line.split(":")[0].removeprefix("- ") for line in text.splitlines()[1:]] == [*labels, NONE]
    assert not any(f"- {label}:" in text for label in others)
    assert not any(letter.isdigit() for letter in text)


def without_cash(record):
    del profile_of(record)["accounts"]["cash"]


def tolerance_as_number(record):
    profile_of(record)["tolerances"]["cent"] = 0.01


def open_to_the_network(record):
    record["runtime"]["host"] = "0.0.0.0"


def starved_reasoning(record):
    record["runtime"]["textMode"]["reasoningBudgetTokens"] = 512


def starved_vision(record):
    record["runtime"]["visionMode"]["reasoningBudgetTokens"] = 2047


def answers_from_memory(record):
    record["runtime"]["reusePromptState"] = True


def nameless_alias(record):
    profile_of(record)["otherNames"]["goodwill"] = ["Goodwill"]


def unknown_line(record):
    profile_of(record)["identities"][0]["plus"] = ["liabilities", "goodwill"]


def wrong_statement(record):
    profile_of(record)["accounts"]["tax"]["statement"] = "position"


def certain_risk(record):
    profile_of(record)["risk"]["classRisk"] = "1.0"


@pytest.mark.parametrize(
    "spoil,problem",
    [
        (without_cash, "exactly the labels"),
        (tolerance_as_number, "written as text"),
        (open_to_the_network, "only listen on this computer"),
        (starved_reasoning, "too few tokens"),
        (starved_vision, "too few tokens"),
        (answers_from_memory, "questions asked before it"),
        (nameless_alias, "unknown account"),
        (unknown_line, "unknown line"),
        (wrong_statement, "wrong statement"),
        (certain_risk, "below one"),
    ],
)
def test_a_spoiled_policy_is_refused(tmp_path, spoil, problem):
    record, path = saved_policy(), tmp_path / "policy.json"
    spoil(record)
    path.write_text(json.dumps(record), encoding="utf8")
    with pytest.raises(ValueError, match=problem):
        read_policy(path)


@pytest.mark.parametrize(
    "name,value",
    [
        ("seed", None),
        ("seed", -1),
        ("maxToolTurns", 0),
        ("maxToolTurns", True),
        ("maxSymbolicRepairs", -1),
        ("toolResultBudgetChars", 499),
        ("startupTimeoutSeconds", 0),
        ("requestTimeoutSeconds", 0),
        ("requestTimeoutSeconds", "240"),
    ],
)
def test_a_runtime_limit_out_of_range_is_refused(tmp_path, name, value):
    record, path = saved_policy(), tmp_path / "policy.json"
    record["runtime"][name] = value
    path.write_text(json.dumps(record), encoding="utf8")
    with pytest.raises(ValueError, match=f"{name} must be a whole number"):
        read_policy(path)


@pytest.mark.parametrize("mode", ["textMode", "visionMode"])
@pytest.mark.parametrize("value", ["-0.1", "NaN", "Infinity", "warm", 0.0, None])
def test_a_temperature_that_is_no_number_is_refused(tmp_path, mode, value):
    record, path = saved_policy(), tmp_path / "policy.json"
    record["runtime"][mode]["temperature"] = value
    path.write_text(json.dumps(record), encoding="utf8")
    with pytest.raises(ValueError, match="temperature"):
        read_policy(path)


def test_a_setting_written_twice_is_refused(tmp_path):
    path = tmp_path / "policy.json"
    path.write_text(POLICY_PATH.read_text(encoding="utf8").replace('"cent": "0.01"', '"cent": "0.01", "cent": "0.02"'), encoding="utf8")
    with pytest.raises(ValueError, match="written twice"):
        read_policy(path)


def test_the_freeze_covers_the_policy():
    assert "reference/auditPolicy.json" in frozen_files()
