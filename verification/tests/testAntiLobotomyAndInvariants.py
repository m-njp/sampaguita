import ast
import json
import re
from dataclasses import MISSING
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pytest
from testNamingConventions import PORTABLE_SCRIPTS

from sampaguita.core.auditHarness import ABSTAINED, REPAIRED, SYMBOLIC, VERIFIED, Outcome
from sampaguita.core.policy import FEWEST_REASONING_TOKENS, load_policy

POLICY_HOME = Path("sampaguita/core/policy.py")
ENGINE = [Path("sampaguita") / name for name in ("accounting", "clues", "core", "facts", "model", "pdfReview", "readers", "structure")]
MODEL_CODE = (Path("sampaguita"), Path("foundry"))
SETTING = re.compile(r"(?:^|_)(?:TOLERANCE|CENT|PESO|ALPHA|RISK|CONFIDENCE)(?:_|$)|^MOST_WRONG", re.IGNORECASE)
AWAITING_RETIREMENT = {
    "SequenceClassification": {"sampaguita/model/qwenClassifier.py"},
    "num_labels": {"sampaguita/model/qwenClassifier.py"},
    "LEXICAL_OOD": {
        "sampaguita/model/developmentRun.py",
        "sampaguita/model/freshDecisions.py",
        "sampaguita/model/learningGates.py",
        "sampaguita/model/mondrianConformal.py",
        "sampaguita/model/readerChallenges.py",
    },
    r"\bpossible_changes\b": {"sampaguita/accounting/statementChecks.py"},
    r"(?m)^(?:CROSS|SURPLUS) = ": {"sampaguita/accounting/accountSolver.py"},
    r"(?i)liabilites|financal|recievable|due fom": {"sampaguita/model/faceStatementOntology.py"},
}


def files_in(folders):
    return sorted(path for folder in folders if folder.exists() for path in folder.rglob("*.py"))


def amount_of(node):
    if isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", "")) == "Decimal" and node.args:
        first = node.args[0]
        if isinstance(first, ast.Constant) and isinstance(first.value, (str, float)):
            try:
                return Decimal(str(first.value))
            except InvalidOperation:
                return None
    return None


def repeated_settings(source):
    tolerances = set(load_policy().tolerances.values())
    for node in ast.walk(ast.parse(source)):
        if amount_of(node) in tolerances:
            yield f"{node.lineno}: a tolerance written out"
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, (int, float)):
            for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                if isinstance(target, ast.Name) and SETTING.search(target.id):
                    yield f"{node.lineno}: {target.id} set outside the policy"


@pytest.mark.parametrize("pattern,places", AWAITING_RETIREMENT.items())
def test_retired_ideas_stay_where_they_are_and_never_spread(pattern, places):
    found = {path.as_posix() for path in files_in(MODEL_CODE) if re.search(pattern, path.read_text(encoding="utf8"))}
    assert found == places, f"{pattern}: new in {sorted(found - places)}, gone from {sorted(places - found)}"


def test_zero_duplicated_policy_literals():
    paths = [path for path in files_in((Path("sampaguita"), Path("verification/checks"))) if path != POLICY_HOME and path not in PORTABLE_SCRIPTS]
    found = [f"{path.as_posix()}:{problem}" for path in paths for problem in repeated_settings(path.read_text(encoding="utf8"))]
    assert not found, "\n".join(found)


@pytest.mark.parametrize(
    "source,expected",
    [
        ('TOLERANCE = Decimal("0.05")\n', "a tolerance written out"),
        ('amount.quantize(Decimal(".01"))\n', "a tolerance written out"),
        ("close = gap <= decimal.Decimal('1.00')\n", "a tolerance written out"),
        ("CLASS_RISK = 0.05\n", "CLASS_RISK set outside"),
        ("ALPHA: float = 0.01\n", "ALPHA set outside"),
        ("ONE_PESO = 100\n", "ONE_PESO set outside"),
        ("MOST_WRONG = 0.01\n", "MOST_WRONG set outside"),
    ],
)
def test_each_kind_of_repeated_setting_is_found(source, expected):
    assert any(expected in problem for problem in repeated_settings(source))


def test_other_numbers_are_not_mistaken_for_settings():
    source = 'LABEL_SMOOTHING = 0.05\nlora = dict(lora_dropout=0.05)\nlimit = Decimal("1e13")\nunit = Decimal(1)\nCONFIDENCE = ("low", "high")\nRECENT = 3\n'
    assert not list(repeated_settings(source))


def test_the_bound_on_mistakes_is_computed_in_one_place():
    found = {path.as_posix() for path in files_in((Path("sampaguita"),)) if re.search(r"def upper\w*\(", path.read_text(encoding="utf8"))}
    assert found == {POLICY_HOME.as_posix()}


def test_no_town_is_named_in_the_engine():
    inventory = json.loads(Path("results/regionOnePanel/inventory.json").read_text(encoding="utf8"))
    folds = json.loads(Path("artifacts/model/folds.json").read_text(encoding="utf8"))
    towns = {item["town"] for item in inventory} | {fold.split("|")[1] for fold in folds}
    named = re.compile(rf"(?i)\b(?:{'|'.join(map(re.escape, sorted(towns)))})\b")
    found = [(path.as_posix(), match[0]) for path in files_in(ENGINE) for match in named.finditer(path.read_text(encoding="utf8"))]
    assert len(towns) == 66 and not found, found


def keywords_of(node):
    return {keyword.arg: keyword.value for keyword in node.keywords}


def thinks_under_a_grammar(source):
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call):
            named = keywords_of(node)
            thinks = any(
                isinstance(inner, ast.Call) and getattr(keywords_of(inner).get("enable_thinking"), "value", None) is True for inner in ast.walk(node)
            )
            if thinks and {"response_format", "json_schema", "grammar"} & set(named):
                yield node.lineno


def test_no_request_locks_the_answer_while_the_model_thinks():
    found = [(path.as_posix(), line) for path in files_in(MODEL_CODE) for line in thinks_under_a_grammar(path.read_text(encoding="utf8"))]
    assert not found, found
    assert list(thinks_under_a_grammar("chat(messages, response_format=schema, chat_template_kwargs=dict(enable_thinking=True))\n"))
    assert not list(thinks_under_a_grammar("chat(messages, response_format=schema, chat_template_kwargs=dict(enable_thinking=False))\n"))


def test_the_local_model_cannot_block_or_reach_outside():
    source = Path("sampaguita/model/localLlm.py").read_text(encoding="utf8")
    assert "PIPE" not in source and "ProxyHandler({})" in source and "0.0.0.0" not in source
    callers = {path.as_posix() for path in files_in((Path("sampaguita"),)) if re.search(r"/v1/chat/completions|llama-server", path.read_text(encoding="utf8"))}
    assert callers == {"sampaguita/model/localLlm.py"}


def test_every_outcome_says_where_it_comes_from():
    assert Outcome.__dataclass_fields__["provenanceMode"].default is MISSING
    assert {VERIFIED, REPAIRED, SYMBOLIC, ABSTAINED} == {"llm_verified", "llm_repaired_verified", "symbolic_only_explicit_flag", "abstained_unverified"}


def test_reasoning_is_never_starved_and_the_model_stays_on_this_computer():
    runtime = load_policy().runtime
    assert FEWEST_REASONING_TOKENS == 2048
    assert all(runtime[mode]["reasoningBudgetTokens"] >= FEWEST_REASONING_TOKENS for mode in ("textMode", "visionMode"))
    assert runtime["textMode"]["deepAuditReasoningBudgetTokens"] >= 3072
    assert runtime["host"] == "127.0.0.1"
