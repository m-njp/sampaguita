import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path
from types import MappingProxyType

from sampaguita.model.classNames import LABELS, NONE, PERFORMANCE, POSITION, SECTIONS

POLICY_PATH = Path(__file__).resolve().parents[2] / "reference" / "auditPolicy.json"
SCHEMA_VERSION = 1
LOOPBACK = ("127.0.0.1", "localhost")
FEWEST_REASONING_TOKENS = 2048
MODES = ("textMode", "visionMode")
LEAST_ALLOWED = dict(seed=0, maxToolTurns=1, maxSymbolicRepairs=0, toolResultBudgetChars=500, startupTimeoutSeconds=1, requestTimeoutSeconds=1)
STATEMENTS = {"position": POSITION, "performance": PERFORMANCE}
STATEMENT_NAMES = {"position": "Statement of Financial Position", "performance": "Statement of Financial Performance"}


@dataclass(frozen=True)
class AuditPolicy:
    profile: str
    policySha256: str
    tolerances: Mapping
    risk: Mapping
    highlights: tuple
    highlightClassMap: Mapping
    sections: Mapping
    combinedLines: tuple
    identities: tuple
    crossLinks: tuple
    outsideAccounts: Mapping
    otherNames: Mapping
    accounts: Mapping
    runtime: Mapping


def _require(condition, problem):
    if not condition:
        raise ValueError(f"Audit policy: {problem}")


def _without_repeats(pairs):
    found = dict(pairs)
    _require(len(found) == len(pairs), f"a key is written twice among {[key for key, _ in pairs]}")
    return found


def _freeze(value):
    if isinstance(value, dict):
        return MappingProxyType({key: _freeze(item) for key, item in value.items()})
    return tuple(map(_freeze, value)) if isinstance(value, list) else value


def _decimals(name, values):
    found = {}
    for key, text in values.items():
        _require(isinstance(text, str), f"{name}.{key} must be written as text, not as a number")
        try:
            found[key] = Decimal(text)
        except InvalidOperation:
            raise ValueError(f"Audit policy: {name}.{key} is not a number") from None
        _require(found[key].is_finite() and found[key] > 0, f"{name}.{key} must be above zero")
    return found


def _check_accounts(accounts):
    _require(tuple(accounts) == LABELS, "the accounts must be exactly the labels of the model, in the same order")
    for label, account in accounts.items():
        statement = next((name for name, labels in STATEMENTS.items() if label in labels), "")
        _require(account["statement"] == statement, f"{label} stands in the wrong statement")
        _require(account["name"] and account["meanings"], f"{label} has no name or meaning")
        sections = {account["requiredSection"], *account["forbiddenSections"]} - {""}
        _require(sections <= set(SECTIONS), f"{label} names an unknown section")
        _require(account["requiredSubsection"] in ("", account["subsection"]), f"{label} requires a subsection it does not describe")


def _check_equations(profile):
    lines = {*profile["accounts"], *profile["combinedLines"]} - {NONE}
    for identity in profile["identities"]:
        parts = [*identity["plus"], *identity["minus"]]
        named = {identity["total"], *parts, *identity["optional"], *identity["onlyWithout"]}
        _require(named <= lines, f"{identity['name']} names an unknown line")
        _require(identity["total"] not in parts and len(set(parts)) == len(parts), f"{identity['name']} counts a line twice")
        _require(1 <= identity["fewestParts"] <= len(parts), f"{identity['name']} can never be complete")
    for link in profile["crossLinks"]:
        _require(link["account"] in STATEMENTS[link["statement"]], f"{link['name']} names an account of another statement")
    names = [item["name"] for item in (*profile["identities"], *profile["crossLinks"])]
    _require(len(set(names)) == len(names), "two equations share a name")


def _check_lines(profile):
    _require(tuple(profile["highlightClassMap"]) == tuple(profile["highlights"]), "every highlight needs its account")
    _require(set(profile["highlightClassMap"].values()) <= set(LABELS), "a highlight names an unknown account")
    _require({section for sections in profile["sections"].values() for section in sections} == set(SECTIONS), "the sections differ from the model")
    outside = profile["outsideAccounts"]
    _require(not set(outside) & set(LABELS), "an outside account repeats a name")
    _require(set(profile["otherNames"]) <= set(LABELS) - {NONE}, "other names belong to an unknown account")
    _require(all((*outside.values(), *profile["otherNames"].values())), "an account is listed without any other name")


def _is_temperature(text):
    try:
        value = Decimal(text) if isinstance(text, str) else Decimal("NaN")
    except InvalidOperation:
        return False
    return value.is_finite() and value >= 0


def _check_runtime(runtime):
    _require(runtime["host"] in LOOPBACK, "the model may only listen on this computer")
    for name, least in LEAST_ALLOWED.items():
        _require(type(runtime[name]) is int and runtime[name] >= least, f"{name} must be a whole number of at least {least}")
    _require(runtime["reusePromptState"] is False, "an answer may not depend on the questions asked before it")
    for mode in MODES:
        _require(_is_temperature(runtime[mode]["temperature"]), f"{mode} has a temperature that is no number of at least zero")
        _require(runtime[mode]["reasoningBudgetTokens"] >= FEWEST_REASONING_TOKENS, f"{mode} leaves too few tokens for reasoning")
    text = runtime["textMode"]
    _require(text["deepAuditReasoningBudgetTokens"] >= text["reasoningBudgetTokens"], "a deep audit may not reason less than a quick one")


def read_policy(path):
    data = Path(path).read_bytes()
    record = json.loads(data, object_pairs_hook=_without_repeats)
    _require(record["schemaVersion"] == SCHEMA_VERSION, "unknown schema version")
    _require(record["activeProfile"] in record["profiles"], "the active profile is missing")
    profile = record["profiles"][record["activeProfile"]]
    tolerances, risk = (_decimals(name, profile[name]) for name in ("tolerances", "risk"))
    _require(all(value < 1 for value in risk.values()), "every risk and confidence must be below one")
    _check_accounts(profile["accounts"])
    _check_equations(profile)
    _check_lines(profile)
    _check_runtime(record["runtime"])
    parsed = profile | dict(
        tolerances=tolerances, risk={name: float(value) for name, value in risk.items()}, runtime=record["runtime"]
    )
    return AuditPolicy(
        profile=record["activeProfile"],
        policySha256=hashlib.sha256(data).hexdigest(),
        **{name: _freeze(value) for name, value in parsed.items()},
    )


@lru_cache(maxsize=1)
def load_policy():
    return read_policy(POLICY_PATH)


def role_definitions_text(policy, role):
    lines = [f"Accounts of the {STATEMENT_NAMES[role]}:"]
    for label in (*STATEMENTS[role], NONE):
        account = policy.accounts[label]
        lines.append(f"- {label}: {account['name']}. {' '.join(account['meanings'])}")
    return "\n".join(lines) + "\n"


def upper_bound(errors, trials, confidence=None):
    from scipy.stats import beta

    if trials == 0 or errors >= trials:
        return 1.0
    level = load_policy().risk["confidenceDefault"] if confidence is None else confidence
    return float(beta.ppf(level, errors + 1, trials - errors))
