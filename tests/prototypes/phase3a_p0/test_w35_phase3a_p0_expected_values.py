"""W35-E: bounded structural checks of the Phase 3A P0 data (DRAFT, data only).

This file checks that the synthetic scenario table is well formed and agrees with
rules written here independently from E 3.1, E 3.4, E 4.1, E 34.2 and E 38. It
executes no Phase 3A implementation: there is none. It opens no socket, reads no
credential and calls no API. The only production names it imports are five enums,
compared by value, so that the table cannot drift from the existing vocabulary.

Nothing in W24-W29 imports this directory; deleting it removes P0 completely.

W37 (W36-04): the billing possibility is its own expected field, separate from the
transport outcome, the Attempt state, the reservation state and the held amount. E 4.1
makes FAILED_DEFINITE RELEASED (hold 0) only when the BillingScheme says such a failure
is not billable, and UNKNOWN (upper-bound hold) when it may be billed; no BillingScheme
is approved, so P0-09 leaves all three undecided and P0-31 / P0-32 show each condition
under a synthetic, unapproved BillingScheme.

W39 (W38-04, W38-05): the Attempt outcome, the Run's state, the ledger effect and
execution authorization are separate fields. A future Attempt's eligibility (W22 7)
is not an authorization and does not decide the Run's state; a duplicate ledger
operation's no-op is a ledger effect, not a Run state; a found or rewritten ledger
record (E 34.5) is only the ledger step of starting a Run, never an Attempt
authorization or a send permission.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
from typing import Any

import pytest

from agent_core.types.cost import ReservationState
from agent_core.types.model import CostStatus, ModelCallOutcome, UsageStatus
from agent_core.types.records import AttemptState

HERE = Path(__file__).parent
DATA = json.loads((HERE / "w35_p0_scenarios.json").read_text(encoding="utf-8"))
SCENARIOS: list[dict[str, Any]] = DATA["scenarios"]
IDS = [s["id"] for s in SCENARIOS]
UNDECIDED, NOT_APPLICABLE = "UNDECIDED", "NOT_APPLICABLE"
BASES = {"APPROVED", "EXISTING_TYPE", "PROPOSED", "SYNTHETIC", UNDECIDED, NOT_APPLICABLE}
FIELDS = (
    "attempt_state",
    "port_outcome",
    "billing_possibility",
    "reservation_state",
    "hold_xtu",
    "usage_status",
    "cost_status",
    "run_effect",
    "execution_authorization",
    "ledger_effect",
)

# E 3.1 design order of the main line (written here, not read from the data).
MAIN_LINE = (
    "PROPOSED",
    "VALIDATED",
    "CONTENT_FIXED",
    "POLICY_ALLOWED",
    "APPROVAL_PENDING",
    "APPROVED",
    "BUDGET_RESERVED",
    "INTENT_RECORDED",
    "PERMIT_ISSUED",
    "PERMIT_CONSUMED",
    "DISPATCH_AUTHORIZED",
    "DISPATCH_STARTED",
)
OPTIONAL = {"APPROVAL_PENDING", "APPROVED"}
# Which state a terminal may follow: E 3.1 (abort before DISPATCH_STARTED), E 35.2
# (COMPLETED / FAILED_DEFINITE after DISPATCH_STARTED) and E 3.4 (OUTCOME_UNKNOWN from
# PERMIT_CONSUMED when the PEP never reported).
TERMINAL_FROM = {
    "ABORTED_BEFORE_DISPATCH": set(MAIN_LINE[: MAIN_LINE.index("DISPATCH_STARTED")]),
    "COMPLETED": {"DISPATCH_STARTED"},
    "FAILED_DEFINITE": {"DISPATCH_STARTED"},
    "OUTCOME_UNKNOWN": {"PERMIT_CONSUMED", "DISPATCH_AUTHORIZED", "DISPATCH_STARTED"},
}
# E 4.1 with E 38.1/38.4 (ID_ALLOCATED when the activation never happened).
LEDGER_FOR = {
    "BUDGET_RESERVED": {"RESERVED"},
    "PERMIT_CONSUMED": {"CONSUMED"},
    "DISPATCH_STARTED": {"ACTIVE"},
    "ABORTED_BEFORE_DISPATCH": {"RELEASED", "ID_ALLOCATED"},
    "FAILED_DEFINITE": {"RELEASED", "UNKNOWN"},
    "OUTCOME_UNKNOWN": {"UNKNOWN"},
    "COMPLETED": {"USAGE_REPORTED", "RECONCILED"},
}
ZERO_HOLD = {"RELEASED", "ID_ALLOCATED", "VOID"}
# W37: E 4.1 written here. No existing type names a billing possibility.
BILLING = ("NOT_BILLABLE", "MAY_BE_BILLED")
# The existing typed contract (model_errors): outcome -> (usage status, cost status).
PORT_USAGE = {"NOT_SENT": ("FINAL", "FINAL"), "FAILED_DEFINITE": ("FINAL", "UNKNOWN")}


def _value(scenario: dict[str, Any], name: str) -> Any:
    return scenario["expected"][name]["value"]


def _decided(scenario: dict[str, Any], name: str) -> bool:
    return _value(scenario, name) not in (UNDECIDED, NOT_APPLICABLE)


def test_the_table_is_a_draft_that_claims_no_approval_and_no_full_coverage() -> None:
    assert DATA["status"] == "DRAFT"
    notice = " ".join(DATA["notice"])
    for phrase in (
        "Data only",
        "not formal Phase 3A",
        "$0",
        "Anthropic Claude API",
        "Model Router stays out of scope",
        "No owner decision is resolved",
    ):
        assert phrase in notice
    assert DATA["coverage"]["full_coverage_claimed"] is False


def test_the_vocabulary_matches_the_existing_types_by_value() -> None:
    vocabulary = DATA["vocabulary"]
    assert vocabulary["attempt_states"] == [s.value for s in AttemptState]
    assert vocabulary["reservation_states"] == [s.value for s in ReservationState]
    assert vocabulary["usage_status"] == [s.value for s in UsageStatus]
    assert vocabulary["cost_status"] == [s.value for s in CostStatus]
    assert vocabulary["port_outcomes"] == [*(o.value for o in ModelCallOutcome), "RESPONSE"]
    assert vocabulary["billing_possibilities"] == list(BILLING)
    assert set(DATA["bases"]) == BASES
    assert tuple(DATA["expected_fields"]) == FIELDS


def test_the_inventories_are_the_w22_lists() -> None:
    assert DATA["failure_matrix"] == [f"F-{i:02d}" for i in range(1, 23)]
    assert DATA["tests"] == [f"T3A-{i:02d}" for i in range(1, 15)]
    assert DATA["requirements"] == [f"3A-{i:02d}" for i in range(1, 17)]


def test_the_scenario_ids_are_unique_and_ordered() -> None:
    assert [f"P0-{i:02d}" for i in range(1, len(IDS) + 1)] == IDS
    assert len(IDS) == 32  # W35's 30, then the W37 conditional rows P0-31 and P0-32


@pytest.mark.parametrize("scenario", SCENARIOS, ids=IDS)
def test_each_scenario_has_every_part_the_assignment_names(scenario: dict[str, Any]) -> None:
    assert set(scenario) == {
        "id",
        "title",
        "category",
        "requirement_refs",
        "failure_refs",
        "test_refs",
        "preconditions",
        "input_fixture",
        "attempt_path",
        "expected",
        "permitted_next",
        "prohibited_automatic",
        "owner_decisions",
        "notes",
    }
    assert scenario["title"]
    assert scenario["requirement_refs"]
    assert scenario["preconditions"]
    assert scenario["prohibited_automatic"]
    assert tuple(scenario["expected"]) == FIELDS


@pytest.mark.parametrize("scenario", SCENARIOS, ids=IDS)
def test_each_reference_exists_in_its_inventory(scenario: dict[str, Any]) -> None:
    assert set(scenario["failure_refs"]) <= set(DATA["failure_matrix"])
    assert set(scenario["test_refs"]) <= set(DATA["tests"])
    assert set(scenario["owner_decisions"]) <= set(DATA["decisions"])
    assert set(scenario["permitted_next"]) <= set(DATA["vocabulary"]["permitted_next"])
    assert set(scenario["prohibited_automatic"]) <= set(DATA["vocabulary"]["prohibited_automatic"])
    for ref in scenario["requirement_refs"]:
        assert ref in DATA["requirements"] or ref.startswith(("E ", "E.Z", "W22 ")), ref


@pytest.mark.parametrize("scenario", SCENARIOS, ids=IDS)
def test_each_expected_value_states_its_basis(scenario: dict[str, Any]) -> None:
    vocabulary = DATA["vocabulary"]
    allowed = {
        "attempt_state": vocabulary["attempt_states"],
        "port_outcome": vocabulary["port_outcomes"],
        "billing_possibility": vocabulary["billing_possibilities"],
        "reservation_state": vocabulary["reservation_states"],
        "usage_status": vocabulary["usage_status"],
        "cost_status": vocabulary["cost_status"],
        "run_effect": vocabulary["run_effects"],
        "execution_authorization": vocabulary["execution_authorizations"],
        "ledger_effect": vocabulary["ledger_effects"],
    }
    for name in FIELDS:
        entry = scenario["expected"][name]
        assert set(entry) == {"value", "basis", "source"}
        assert entry["basis"] in BASES
        assert entry["source"]
        # An undecided value carries the undecided basis and names its decision.
        assert (entry["value"] == UNDECIDED) == (entry["basis"] == UNDECIDED), name
        assert (entry["value"] == NOT_APPLICABLE) == (entry["basis"] == NOT_APPLICABLE), name
        if entry["value"] == UNDECIDED:
            assert scenario["owner_decisions"], name
        elif entry["value"] != NOT_APPLICABLE:
            if name == "hold_xtu":
                assert type(entry["value"]) is int
                assert entry["value"] >= 0
            else:
                assert entry["value"] in allowed[name], name


@pytest.mark.parametrize("scenario", SCENARIOS, ids=IDS)
def test_the_attempt_path_follows_the_e_3_1_order(scenario: dict[str, Any]) -> None:
    path = scenario["attempt_path"]
    if not path:
        return
    *steps, last = path
    line = steps if last in TERMINAL_FROM else path
    positions = [MAIN_LINE.index(state) for state in line]
    assert positions == sorted(set(positions))
    skipped = set(MAIN_LINE[: positions[-1] + 1]) - set(line)
    assert skipped <= OPTIONAL, skipped
    if last in TERMINAL_FROM:
        assert steps[-1] in TERMINAL_FROM[last]
    if _decided(scenario, "attempt_state"):
        assert last == _value(scenario, "attempt_state")
    else:
        assert last not in TERMINAL_FROM  # an undecided state is not reached in the path


@pytest.mark.parametrize("scenario", SCENARIOS, ids=IDS)
def test_the_attempt_and_reservation_states_agree_with_e_4_1(scenario: dict[str, Any]) -> None:
    if _decided(scenario, "attempt_state") and _decided(scenario, "reservation_state"):
        assert (
            _value(scenario, "reservation_state") in LEDGER_FOR[_value(scenario, "attempt_state")]
        )
    if _decided(scenario, "reservation_state") and _decided(scenario, "hold_xtu"):
        hold = _value(scenario, "hold_xtu")
        if _value(scenario, "reservation_state") in ZERO_HOLD:
            assert hold == 0
        elif _value(scenario, "reservation_state") == "UNKNOWN":
            assert hold == scenario["input_fixture"]["upper_estimate_xtu"]


@pytest.mark.parametrize("scenario", SCENARIOS, ids=IDS)
def test_the_usage_and_cost_follow_the_existing_port_contract(scenario: dict[str, Any]) -> None:
    outcome = _value(scenario, "port_outcome")
    if outcome in PORT_USAGE:
        usage, cost = PORT_USAGE[outcome]
        assert _value(scenario, "usage_status") in (usage, UNDECIDED)
        assert _value(scenario, "cost_status") in (cost, UNDECIDED)


@pytest.mark.parametrize("scenario", SCENARIOS, ids=IDS)
def test_an_unknown_or_possibly_sent_outcome_is_never_retried_released_or_settled(
    scenario: dict[str, Any],
) -> None:
    unknown = _value(scenario, "port_outcome") == "UNKNOWN" or _value(
        scenario, "attempt_state"
    ) == ("OUTCOME_UNKNOWN")
    if unknown:
        assert {"AUTOMATIC_RETRY", "RELEASE_HOLD"} <= set(scenario["prohibited_automatic"])
        assert _value(scenario, "cost_status") != "FINAL"
        assert _value(scenario, "reservation_state") not in ZERO_HOLD
    if _value(scenario, "port_outcome") != NOT_APPLICABLE:
        assert "AUTOMATIC_RETRY" in scenario["prohibited_automatic"] or (
            _value(scenario, "attempt_state") == "COMPLETED"
        )


@pytest.mark.parametrize("scenario", SCENARIOS, ids=IDS)
def test_the_reservation_and_hold_follow_the_billing_possibility(scenario: dict[str, Any]) -> None:
    """W37 (E 4.1): nothing billable holds nothing; a possible charge is held; an
    undecided billing possibility never asserts a release or a zero hold."""
    billing = _value(scenario, "billing_possibility")
    reservation, hold = _value(scenario, "reservation_state"), _value(scenario, "hold_xtu")
    if billing == "NOT_BILLABLE":
        assert reservation in ZERO_HOLD | {NOT_APPLICABLE}
        assert hold == 0
    if billing == "MAY_BE_BILLED" and _value(scenario, "attempt_state") != "COMPLETED":
        assert reservation not in ZERO_HOLD
        assert hold == UNDECIDED or (type(hold) is int and hold > 0)
    if billing == UNDECIDED:
        assert reservation != "RELEASED"
        assert hold != 0
        assert "RELEASE_HOLD" in scenario["prohibited_automatic"]


@pytest.mark.parametrize("scenario", SCENARIOS, ids=IDS)
def test_a_definite_failure_is_released_only_under_a_stated_billing_scheme(
    scenario: dict[str, Any],
) -> None:
    """W36-04: FAILED_DEFINITE -> RELEASED / 0 is conditional (E 4.1), and no
    BillingScheme is approved, so it is never an APPROVED expectation."""
    if _value(scenario, "attempt_state") != "FAILED_DEFINITE":
        return
    scheme = scenario["input_fixture"].get("billing_scheme")
    if scheme is None:
        for name in ("billing_possibility", "reservation_state", "hold_xtu"):
            assert _value(scenario, name) == UNDECIDED, name
        assert "GAP-FAILED-DEFINITE-BILLING" in scenario["owner_decisions"]
        return
    assert scheme["approval"] == "SYNTHETIC_NOT_APPROVED"
    assert any("CONDITIONAL" in p for p in scenario["preconditions"])
    for name in ("billing_possibility", "reservation_state", "hold_xtu"):
        assert scenario["expected"][name]["basis"] == "SYNTHETIC", name
    expected = (
        ("MAY_BE_BILLED", "UNKNOWN", scenario["input_fixture"]["upper_estimate_xtu"])
        if scheme["failed_definite_may_be_billed"]
        else ("NOT_BILLABLE", "RELEASED", 0)
    )
    names = ("billing_possibility", "reservation_state", "hold_xtu")
    assert tuple(_value(scenario, n) for n in names) == expected


def test_the_w37_billing_rows_by_hand() -> None:
    by_id = {s["id"]: s for s in SCENARIOS}
    p09, p31, p32 = by_id["P0-09"], by_id["P0-31"], by_id["P0-32"]
    assert _value(p09, "attempt_state") == "FAILED_DEFINITE"
    assert p09["expected"]["attempt_state"]["basis"] == "APPROVED"  # E 35.2 still holds
    assert _value(p09, "reservation_state") == UNDECIDED  # W35 had RELEASED, APPROVED
    assert _value(p09, "hold_xtu") == UNDECIDED  # W35 had 0, APPROVED
    assert {"P-2", "A-P4", "GAP-FAILED-DEFINITE-BILLING"} <= set(p09["owner_decisions"])
    assert (_value(p31, "reservation_state"), _value(p31, "hold_xtu")) == ("RELEASED", 0)
    assert (_value(p32, "reservation_state"), _value(p32, "hold_xtu")) == ("UNKNOWN", 100)
    assert _value(p32, "cost_status") == "UNKNOWN"
    assert p32["permitted_next"] == ["RECONCILE"]
    assert {"AUTOMATIC_RETRY", "RELEASE_HOLD"} <= set(p32["prohibited_automatic"])
    assert _value(p32, "run_effect") == UNDECIDED


def test_the_w37_failed_activation_separates_its_four_questions() -> None:
    p05 = {s["id"]: s for s in SCENARIOS}["P0-05"]
    # (1) the failed activation aborts the Attempt (E 38.1)
    assert _value(p05, "attempt_state") == "ABORTED_BEFORE_DISPATCH"
    # (2) the reservation is ID_ALLOCATED at the failure; its later disposition is open
    assert (_value(p05, "reservation_state"), _value(p05, "hold_xtu")) == ("ID_ALLOCATED", 0)
    assert "GAP-FAILED-ACTIVATION-DISPOSITION" in p05["owner_decisions"]
    # (3) the id never serves another Attempt; its expiry is open
    assert "REUSE_RESERVATION_ID" in p05["prohibited_automatic"]
    assert "GAP-ID-EXPIRY" in p05["owner_decisions"]
    # (4) another Attempt needs a new id and a new approval; the Run's course is open
    assert p05["permitted_next"] == ["NEW_ATTEMPT_NEW_RESERVATION_ID_NEW_APPROVAL"]
    assert _value(p05, "run_effect") == UNDECIDED
    assert _value(p05, "billing_possibility") == "NOT_BILLABLE"


# ---------------------------------------------------------------- W39 authorization

RUN_GAP = "GAP-RUN-STATE-AFTER-ATTEMPT-END"
# W39 by hand: the rows whose Run state W35/W37 called CONTINUES on a future Attempt's
# eligibility (W22 7) or on a ledger no-op (E 34.1), and what each is now.
W39_RUN_ROWS = {
    "P0-01": UNDECIDED,
    "P0-02": UNDECIDED,
    "P0-03": UNDECIDED,
    "P0-08": UNDECIDED,
    "P0-09": UNDECIDED,
    "P0-17": NOT_APPLICABLE,
    "P0-18": NOT_APPLICABLE,
    "P0-31": UNDECIDED,
}
# E 34.1-34.6 and E 41 by hand: the ledger effect of each ledger row
W39_LEDGER_ROWS = {
    "P0-17": "APPLIED_ONCE",
    "P0-18": "APPLIED_ONCE_EXCESS_REFUSED",
    "P0-19": "NOT_WRITTEN",
    "P0-20": "ALLOCATE_CONFIRMED",
    "P0-21": "REWRITE_SAME_ALLOC_ID",
    "P0-22": "UNCONFIRMED",
    "P0-23": "TREATED_AS_FULLY_USED",
    "P0-27": "NOT_WRITTEN",
    "P0-29": "NOT_WRITTEN",
}
BY_ID = {s["id"]: s for s in SCENARIOS}


def test_w38_04_no_run_continuation_rests_on_future_eligibility() -> None:
    for sid, value in W39_RUN_ROWS.items():
        assert _value(BY_ID[sid], "run_effect") == value, sid
        if value == UNDECIDED:
            assert RUN_GAP in BY_ID[sid]["owner_decisions"], sid
    # the only CONTINUES left is a fixture assumption, never an approved expectation
    continues = {
        s["id"]: s["expected"]["run_effect"]["basis"]
        for s in SCENARIOS
        if _value(s, "run_effect") == "CONTINUES"
    }
    assert continues == {"P0-16": "SYNTHETIC"}


@pytest.mark.parametrize("scenario", SCENARIOS, ids=IDS)
def test_no_outcome_authorizes_execution(scenario: dict[str, Any]) -> None:
    entry = scenario["expected"]["execution_authorization"]
    assert (entry["value"], entry["basis"]) == ("NONE", "APPROVED")


@pytest.mark.parametrize("scenario", SCENARIOS, ids=IDS)
def test_future_eligibility_is_never_automatic_or_an_authorization(
    scenario: dict[str, Any],
) -> None:
    eligible = [n for n in scenario["permitted_next"] if n.startswith("NEW_ATTEMPT")]
    if eligible:
        assert _value(scenario, "execution_authorization") == "NONE"
        assert "AUTOMATIC_RETRY" in scenario["prohibited_automatic"]
        assert _value(scenario, "run_effect") in (UNDECIDED, "RECONCILIATION_REQUIRED"), scenario[
            "id"
        ]


def test_continuing_an_attempt_needs_its_established_authorization() -> None:
    users = [s for s in SCENARIOS if "CONTINUE_EXISTING_ATTEMPT" in s["permitted_next"]]
    assert [s["id"] for s in users] == ["P0-06"]
    for scenario in users:
        assert {"APPROVED", "BUDGET_RESERVED"} <= set(scenario["attempt_path"])
        assert _value(scenario, "attempt_state") not in TERMINAL_FROM


def test_w38_05_ledger_recovery_is_not_execution_authorization() -> None:
    p20, p21, p22 = BY_ID["P0-20"], BY_ID["P0-21"], BY_ID["P0-22"]
    # E 34.5: a found record satisfies the ledger step of starting the Run, nothing more
    assert _value(p20, "run_effect") == "RUN_START_MAY_PROCEED"
    assert _value(p20, "ledger_effect") == "ALLOCATE_CONFIRMED"
    assert p20["permitted_next"] == ["PROCEED_TO_REMAINING_RUN_START_CHECKS"]
    # an absent record is not a successful append: rewrite under the same key, then confirm
    assert _value(p21, "run_effect") == "RUN_START_PENDING_LEDGER"
    assert _value(p21, "ledger_effect") == "REWRITE_SAME_ALLOC_ID"
    assert p21["permitted_next"] == ["REWRITE_SAME_IDEMPOTENCY_KEY", "REREAD_LEDGER"]
    # unreadable: the Run does not start
    assert (_value(p22, "run_effect"), _value(p22, "ledger_effect")) == (
        "RUN_NOT_STARTED",
        "UNCONFIRMED",
    )
    assert p22["permitted_next"] == []
    for scenario in (p20, p21, p22):
        assert _value(scenario, "execution_authorization") == "NONE"
        assert {
            "START_RUN_UNCONFIRMED",
            "NEW_IDEMPOTENCY_KEY",
            "TREAT_LEDGER_RECORD_AS_AUTHORIZATION",
            "AUTOMATIC_RETRY",
        } <= set(scenario["prohibited_automatic"])
        assert "CONTINUE_EXISTING_ATTEMPT" not in scenario["permitted_next"]
        assert scenario["expected"]["run_effect"]["basis"] == "APPROVED"
        assert "E 34.5" in scenario["expected"]["run_effect"]["source"]


def test_ledger_effects_are_separate_from_run_state() -> None:
    effects = {
        s["id"]: _value(s, "ledger_effect")
        for s in SCENARIOS
        if _value(s, "ledger_effect") != NOT_APPLICABLE
    }
    assert effects == W39_LEDGER_ROWS
    for sid in ("P0-17", "P0-18"):  # a no-op or a refused excess changes no Run state
        assert _value(BY_ID[sid], "run_effect") == NOT_APPLICABLE


def test_the_stop_scope_keeps_every_dispatch_refused() -> None:
    p02 = BY_ID["P0-02"]
    assert p02["permitted_next"] == ["NEW_ATTEMPT_AFTER_STOP_LIFTED"]
    assert {"DISPATCH_WHILE_STOPPED", "AUTOMATIC_RETRY"} <= set(p02["prohibited_automatic"])
    assert "E 3.4" in p02["expected"]["execution_authorization"]["source"]
    assert "ALLOCATE" in BY_ID["P0-27"]["prohibited_automatic"]  # stopped: no ALLOCATE (E 41)


def test_the_w37_billing_distinctions_survive_w39() -> None:
    p09, p31, p32 = BY_ID["P0-09"], BY_ID["P0-31"], BY_ID["P0-32"]
    assert [_value(s, "billing_possibility") for s in (p09, p31, p32)] == [
        UNDECIDED,
        "NOT_BILLABLE",
        "MAY_BE_BILLED",
    ]
    assert [_value(s, "run_effect") for s in (p09, p31, p32)] == [UNDECIDED] * 3
    assert p31["permitted_next"] == ["NEW_ATTEMPT_WITH_NEW_AUTHORIZATION"]
    assert p32["permitted_next"] == ["RECONCILE"]


def _ledgers(fixture: dict[str, Any]) -> list[dict[str, int]]:
    return [value for key, value in fixture.items() if key.startswith("ledger")]


@pytest.mark.parametrize("scenario", SCENARIOS, ids=IDS)
def test_each_synthetic_ledger_row_obeys_e_34_2(scenario: dict[str, Any]) -> None:
    for row in _ledgers(scenario["input_fixture"]):
        remainder = (
            row["amount_max"] - row["actual_confirmed"] - row["pending_unknown"] - row["released"]
        )
        assert remainder >= 0
        assert row["unreleased_remainder"] == remainder
        assert row["month_usage"] == row["actual_confirmed"] + row["pending_unknown"] + remainder


def test_the_hand_computed_ledger_values() -> None:
    by_id = {s["id"]: s for s in SCENARIOS}
    assert by_id["P0-17"]["input_fixture"]["ledger_after"]["month_usage"] == 100
    assert by_id["P0-18"]["input_fixture"]["ledger_before"]["month_usage"] == 100
    assert by_id["P0-18"]["input_fixture"]["ledger_after"]["month_usage"] == 40
    assert by_id["P0-18"]["input_fixture"]["ledger_after"]["unreleased_remainder"] == 0
    assert by_id["P0-23"]["expected"]["hold_xtu"]["value"] == 100


def test_the_coverage_statement_is_derived_from_the_rows() -> None:
    coverage = DATA["coverage"]
    failures = sorted({r for s in SCENARIOS for r in s["failure_refs"]})
    tests = sorted({r for s in SCENARIOS for r in s["test_refs"]})
    assert coverage["failure_refs_referenced"] == failures
    assert coverage["failure_refs_not_referenced"] == [
        f for f in DATA["failure_matrix"] if f not in failures
    ]
    assert coverage["test_refs_touched"] == tests
    assert coverage["test_refs_not_touched"] == [t for t in DATA["tests"] if t not in tests]
    assert coverage["failure_refs_not_referenced"]  # representative, not complete


def test_the_undecided_values_name_the_open_decisions() -> None:
    by_id = {s["id"]: s for s in SCENARIOS}
    assert _value(by_id["P0-09"], "port_outcome") == UNDECIDED  # P-2 discrepancy
    assert "P-2" in by_id["P0-09"]["owner_decisions"]
    assert _value(by_id["P0-15"], "attempt_state") == UNDECIDED  # P-3 / A-P4
    assert {"A-P4", "P-3"} <= set(by_id["P0-15"]["owner_decisions"])
    assert _value(by_id["P0-16"], "hold_xtu") == UNDECIDED  # E 4.2 condition 1 is external
    assert by_id["P0-24"]["input_fixture"]["month_margin"] == UNDECIDED


def test_p0_is_data_and_is_imported_by_nothing_in_w24_to_w29() -> None:
    assert sorted(p.name for p in HERE.iterdir() if p.name != "__pycache__") == [
        "test_w35_phase3a_p0_expected_values.py",
        "w35_p0_scenarios.json",
    ]
    prototypes = HERE.parent
    for module in sorted(prototypes.glob("wp2_*/*.py")):
        assert "phase3a_p0" not in module.read_text(encoding="utf-8"), module


def test_this_file_imports_no_network_or_process_module() -> None:
    tree = ast.parse(Path(__file__).read_text(encoding="utf-8"))
    imported = {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    imported |= {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    }
    assert imported == {
        "__future__",
        "ast",
        "json",
        "pathlib",
        "typing",
        "pytest",
        "agent_core.types.cost",
        "agent_core.types.model",
        "agent_core.types.records",
    }
