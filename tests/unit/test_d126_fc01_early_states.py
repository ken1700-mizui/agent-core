"""D126 (4; D125b ch. 11 point 1, P132 (1)): FC-01 run from CONFIRMED and
from ATTACHED leaves NO ``removal`` row of its receipt.

D125b recorded the limit from the supervisor's source: it writes a
``removal`` row for a receipt only where it removes that receipt's closed
target (``closed_target``: the state is RELEASED or KILLED), at ``release``,
or in the clean-up retries. P132 confirmed the reading and noted that
nobody had RUN the two shapes. Here they run on the fake world's real
supervisor (``e6_fc08``'s world: the fake sandbox and cgroups), below the
coordinator: the receipt is brought to the state, FC-01's fault removes
its parent, the deadline passes.

- E-1: from CONFIRMED the stop ends KILL_UNCONFIRMED, from ATTACHED
  EXPIRED_UNSEEN (each a final state FC-01 expects for that state), and
  the sealed diagnostic record holds no ``removal`` row of the receipt.
  The control is KILL_REQUESTED (D125b's coordinated shape): KILLED, with
  the ``closed_target`` row.

The coordinated run of the two shapes is NOT built (D126 record, ch. 4): a
receipt left KILL_UNCONFIRMED refuses every later admission of the run
(FC-08 could not run after it), and the probe slot approved "during the
stop" does not fit a receipt that ends EXPIRED_UNSEEN without a stop.

Synthetic only: temporary directories and fakes."""

from __future__ import annotations

from pathlib import Path

import pytest

from agent_core.types.ids import AttemptId, ReceiptId
from agent_core_supervisor.diagnostic import verify_diagnostic
from support import e6_cases as cases
from support import e6_fc08 as f08
from support import supervisor_world as dsw

FC01 = next(c for c in cases.CASES if c.case_id == "FC-01")


@pytest.mark.parametrize(
    ("state", "final", "sites"),
    [
        ("CONFIRMED", "KILL_UNCONFIRMED", []),
        ("ATTACHED", "EXPIRED_UNSEEN", []),
        ("KILL_REQUESTED", "KILLED", ["closed_target"]),  # the control (D125b)
    ],
)
def test_e_1_fc01_from_an_early_state_leaves_no_removal_row(
    tmp_path: Path, state: str, final: str, sites: list[str]
) -> None:
    run = f08.fc08_run(tmp_path / "run", fault_case=True)
    try:
        w = run.world
        request = next(p.request for p in run.plan if p.request.case_id == "FC-01")
        receipt = ReceiptId(request.receipt)
        f08.start_fault_receipt(w, receipt, AttemptId(str(request.attempt_id)), upto=state)
        run.adapters.fault_adapter.apply(FC01.fault, request.target)  # the parent is removed
        for _ in range(8):  # the deadline and the grace pass
            w.boot.ms += 2_000
            w.ds.tick()
        assert f08._state_of(w.ds, request.receipt) == final
        assert final in FC01.expected[state]
        w.writer.seal(run.spec.diag_scope)
        w.writer.run_pending()
        verdict = verify_diagnostic(
            run.record_path,
            dsw.DS_KEY,
            run.spec.manifest.record_id,
            run.spec.diag_scope,
            run_id=run.spec.run_id,
        )
        # the authenticated rows of the sealed collection were read (its
        # completeness against an inventory is not this test's question)
        assert not any(p.startswith("unreadable") for p in verdict.problems), verdict.problems
        kinds = [r.get("kind") for r in verdict.rows]
        assert (kinds[0], kinds[-1]) == ("begin", "seal")
        assert kinds.count("removal") == len(sites)  # of any receipt or target
        mine = [
            r
            for r in verdict.rows
            if r.get("kind") == "removal"
            and (r.get("receipt_id") == request.receipt or r.get("target") == request.target)
        ]
        assert [r.get("site") for r in mine] == sites
    finally:
        run.close()
