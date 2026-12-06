"""D114 (work 2; the D113 finding): the owner ledger MAC.

``safety.approval.verify_ledger_mac`` passed the caller's ``owner_mac`` straight
to ``hmac.compare_digest``, which raises ``TypeError`` for non-ASCII text. That
escaped the journal's typed refusal (``OwnerAuthorizationError("OWNER_MAC")``)
in ``apply_owner_ledger``. As in D112 (T23-F1) and D113 (T23-F3), a MAC that is
not 64 lower-case hex digits is now refused as malformed before the comparison.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from agent_core.safety.approval import ledger_mac, verify_ledger_mac
from agent_core.types.cost import BudgetScopeType
from agent_core.types.errors import OwnerAuthorizationError
from agent_core.types.ledger import LedgerBatch, SetBudgetCap
from support import ledger_world as lw

NON_ASCII = (
    "0" * 63 + "é",
    "é" * 64,
    "٣" * 64,  # ARABIC-INDIC DIGIT THREE
    "\uff10" * 64,  # FULLWIDTH DIGIT ZERO
    "0" * 63 + "\udcff",  # a lone surrogate
    # D116 (Q01-F2): 64 hex digits and one more character; a search (not a
    # fullmatch) of the form finds the digits and passes them on (mutant A-d)
    "0" * 64 + "é",
    "é" + "0" * 64,
)
ASCII_MALFORMED = ("g" * 64, "A" * 64, "0" * 63, "0" * 65, "", " " + "0" * 63, "0" * 64 + "\n")


@pytest.fixture
def st(tmp_path: Path) -> Any:
    setup = lw.setup(tmp_path)
    yield setup
    if not setup.journal.closed:
        setup.journal.close()


def _batch() -> LedgerBatch:
    op = SetBudgetCap(
        op="set_budget_cap", scope_type=BudgetScopeType.RUN, scope_id="x", cap=lw.xtu(1)
    )
    return LedgerBatch(owner_seq=1, ops=(op,))


@pytest.mark.parametrize(
    "mac", NON_ASCII + ASCII_MALFORMED, ids=lambda m: f"len{len(m)}-{m[-1:]!a}"
)
def test_a_malformed_ledger_mac_is_false_not_an_exception(st: Any, mac: str) -> None:
    assert verify_ledger_mac(st.keys.owner, _batch(), mac) is False


@pytest.mark.parametrize("mac", NON_ASCII, ids=lambda m: f"len{len(m)}-{m[-1:]!a}")
def test_the_journal_refuses_a_non_ascii_owner_mac_as_owner_mac(st: Any, mac: str) -> None:
    with pytest.raises(OwnerAuthorizationError) as caught:
        st.journal.apply_owner_ledger(_batch(), owner_mac=mac)
    assert "OWNER_MAC" in str(caught.value)
    assert st.journal.scope_usage(BudgetScopeType.RUN, "x").cap_micro is None


def test_the_right_mac_still_verifies_and_a_wrong_well_formed_one_does_not(st: Any) -> None:
    batch = _batch()
    good = ledger_mac(st.keys.owner, batch)
    assert verify_ledger_mac(st.keys.owner, batch, good) is True
    wrong = ("0" if good[0] != "0" else "1") + good[1:]
    assert verify_ledger_mac(st.keys.owner, batch, wrong) is False
    assert verify_ledger_mac(st.keys.owner, batch, good.upper()) is False
    assert verify_ledger_mac(st.keys.owner, batch, 7) is False  # type: ignore[arg-type]
