"""D72 (D71-06): P1's outcome from P1's OWN journal records.

The attempt's journal head and its reservation's ledger position are two
identities; the outcome is rebuilt from a read-only snapshot of the journal
with the product's read-only interfaces, never taken from a signed reading.
Synthetic journals in temporary directories only."""

from __future__ import annotations

import hashlib
import itertools
import os
import shutil
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from support import e6_cases as cases
from support import e6_harness as harness
from support import ledger_world as lw
from support.e6_observations import Binding, CollectorTrust, TrustedCollector
from support.e6_p1_journal import P1EvidenceError, P1Snapshot, reading_of, reconstruct

TRUST = CollectorTrust("collector-d72-p1", b"synthetic-collector-key-d72-p1", "synthetic", "s-1")
BINDING = Binding("run-d72", "env", "c" * 64, "s" * 64, "rec")


@pytest.fixture
def p1(tmp_path: Path) -> Iterator[tuple[harness.SyntheticP1, P1Snapshot]]:
    with harness.SyntheticP1.make(tmp_path / "p1", 2) as world:  # D76: closed after the test
        yield world, world.snapshot(tmp_path / "final.db")


def _outcome(
    attempt: str, payloads: list[dict[str, Any]], snapshots: tuple[Any, ...]
) -> tuple[list[str], list[str], Any]:
    col = TrustedCollector(TRUST, BINDING, itertools.count().__next__)
    for n, payload in enumerate(payloads):
        col.observe("p1_outcome", invocation_id=f"inv-{n}", status="completed", payload=payload)
    return cases.journal_outcome(attempt, list(col.stream), -1, snapshots)


def test_d71_06_the_outcome_is_rebuilt_from_the_journal(p1: Any) -> None:
    world, snap = p1
    attempt = world.attempts[0]
    record = reconstruct(snap, attempt)
    # OUTCOME_UNKNOWN and the UNKNOWN cost reservation of the same attempt
    assert (record.attempt_state, record.reservation_state) == ("OUTCOME_UNKNOWN", "UNKNOWN")
    # two identities: the attempt's journal head is not the ledger position
    assert record.attempt_head != record.ledger_position
    assert record.attempt_head <= record.journal_head
    reasons, missing, outcome = _outcome(attempt, [reading_of(record, final=True)], (snap,))
    assert (reasons, missing) == ([], [])
    assert (outcome.attempt_state, outcome.reservation_state) == ("OUTCOME_UNKNOWN", "UNKNOWN")


def test_d71_06_the_old_attempt_head_is_refused(p1: Any) -> None:
    """The D71 counterexample: ``attempt_head`` duplicated the ledger
    position. Before D72 such a reading was accepted as it stood."""
    world, snap = p1
    record = reconstruct(snap, world.attempts[0])
    claim = {**reading_of(record, final=True), "attempt_head": record.ledger_position}
    reasons, _, outcome = _outcome(world.attempts[0], [claim], (snap,))
    assert outcome is None
    assert any("is not P1's journal" in r and "attempt_head" in r for r in reasons)


def test_d71_06_a_correct_ledger_position_with_a_wrong_attempt_head(p1: Any) -> None:
    world, snap = p1
    record = reconstruct(snap, world.attempts[0])
    claim = {**reading_of(record, final=True), "attempt_head": record.attempt_head + 1}
    reasons, _, outcome = _outcome(world.attempts[0], [claim], (snap,))
    assert outcome is None
    assert reasons


@pytest.mark.parametrize("field", ["run_id", "reservation_id", "tenant_id", "journal_head"])
def test_d71_06_cross_run_and_cross_attempt_substitution(p1: Any, field: str) -> None:
    world, snap = p1
    one, two = (reconstruct(snap, a) for a in world.attempts)
    stolen = reading_of(two, final=True)
    claim = {**reading_of(one, final=True), field: stolen[field]}
    if claim[field] == reading_of(one, final=True)[field]:
        claim[field] = f"{claim[field]}-other"
    reasons, _, outcome = _outcome(world.attempts[0], [claim], (snap,))
    assert outcome is None
    assert any(field in r for r in reasons)


def test_d71_06_another_journal_is_not_this_attempts(tmp_path: Path, p1: Any) -> None:
    world, _ = p1
    with harness.SyntheticP1.make(tmp_path / "other", 1) as other:  # D76: closed
        foreign = other.snapshot(tmp_path / "other.db")
    claim = {**reading_of(reconstruct(foreign, other.attempts[0]), final=True)}
    claim["attempt_id"] = world.attempts[0]
    reasons, _, outcome = _outcome(world.attempts[0], [claim], (foreign,))
    assert outcome is None
    assert any("no attempt" in r for r in reasons)


def test_d71_06_missing_or_stale_final_records(tmp_path: Path) -> None:
    world = harness.SyntheticP1.make(tmp_path / "p1", 1)
    early = world.snapshot(tmp_path / "early.db")
    final_early = reading_of(reconstruct(early, world.attempts[0]), final=True)
    # no snapshot at all: unknown, never PASS
    reasons, missing, outcome = _outcome(world.attempts[0], [final_early], ())
    assert outcome is None
    assert any("no snapshot" in m for m in missing)
    # the journal goes on; a reading of the later journal exists
    step = lw.step_in(world.st)
    lw.caps(world.st, lw.scopes_of(world.st.sm, step))
    lw.issued(world.st, step)
    late = world.snapshot(tmp_path / "late.db")
    later = reading_of(reconstruct(late, world.attempts[0]), final=False)
    assert later["journal_head"] > final_early["journal_head"]
    for order in ([later, final_early], [final_early, later]):
        reasons, _, outcome = _outcome(world.attempts[0], order, (early, late))
        assert outcome is None  # the final reading names the STALE snapshot
        assert any("stale" in r for r in reasons), reasons
    world.close()  # D76: the world's journal is closed when the test is done


def test_d71_06_a_later_cost_release_is_the_outcome(tmp_path: Path) -> None:
    (tmp_path / "rel").mkdir()
    st = lw.setup(tmp_path / "rel")
    try:  # D78 (D77-02): the world's journal is closed on every path
        step = lw.step_in(st)
        lw.caps(st, lw.scopes_of(st.sm, step))
        attempt = lw.issued(st, step)
        world = harness.SyntheticP1(st, [str(attempt.attempt_id)])
        before = world.snapshot(tmp_path / "before.db")
        earlier = reading_of(reconstruct(before, world.attempts[0]), final=False)
        lw.abort(st, st.sm.state.attempts[attempt.attempt_id], release=True)
        after = world.snapshot(tmp_path / "after.db")
    finally:
        st.close()
    final = reading_of(reconstruct(after, world.attempts[0]), final=True)
    for order in ([earlier, final], [final, earlier]):
        reasons, missing, outcome = _outcome(world.attempts[0], order, (before, after))
        assert (reasons, missing) == ([], [])
        assert outcome.reservation_state == "RELEASED"  # the later release is never hidden


@pytest.mark.parametrize("reverse", [False, True])
def test_d71_06_contradictory_outcomes_in_both_orders(p1: Any, reverse: bool) -> None:
    world, snap = p1
    good = reading_of(reconstruct(snap, world.attempts[0]), final=True)
    contrary = {**good, "final": False, "attempt_state": "COMPLETED"}
    order = [contrary, good][:: -1 if reverse else 1]
    reasons, _, outcome = _outcome(world.attempts[0], order, (snap,))
    assert outcome is None
    assert any("observed as both" in r for r in reasons)


def test_d71_06_a_tampered_snapshot_is_refused(tmp_path: Path, p1: Any) -> None:
    world, snap = p1
    flipped = tmp_path / "flipped.db"
    shutil.copyfile(snap.path, flipped)
    os.chmod(flipped, 0o644)
    data = bytearray(flipped.read_bytes())
    data[-100] ^= 0x01
    flipped.write_bytes(bytes(data))
    with pytest.raises(P1EvidenceError, match="tampered"):
        reconstruct(P1Snapshot(flipped, snap.digest, snap.tenant_id), world.attempts[0])
    # re-identified after an edit of an event: the product's chain check refuses it
    edited = tmp_path / "edited.db"
    shutil.copyfile(snap.path, edited)
    os.chmod(edited, 0o644)
    conn = sqlite3.connect(edited)
    try:
        # an event's stored hash replaced: the chain no longer verifies
        conn.execute(
            "UPDATE events SET event_hash = 'sha256:' || hex(randomblob(32)) WHERE tenant_seq = 2"
        )
        conn.commit()
    finally:
        conn.close()
    from support.e6_p1_journal import dump, from_dump

    rehashed = hashlib.sha256(dump(edited)).hexdigest()
    with pytest.raises(P1EvidenceError):
        reconstruct(P1Snapshot(edited, rehashed, snap.tenant_id), world.attempts[0])
    # the exported text rebuilds to the same identity; an edited text does not verify
    text = dump(snap.path)
    rebuilt = from_dump(text, tmp_path / "rebuilt.db", snap.tenant_id)
    assert rebuilt.digest == snap.digest
    assert reconstruct(rebuilt, world.attempts[0]) == reconstruct(snap, world.attempts[0])
    forged = text.replace(b"OUTCOME_UNKNOWN", b"COMPLETED", 1)
    if forged != text:
        with pytest.raises(P1EvidenceError):
            reconstruct(
                from_dump(forged, tmp_path / "forged.db", snap.tenant_id), world.attempts[0]
            )


def test_d71_06_acceptance_uses_the_rebuilt_outcome(tmp_path: Path) -> None:
    spec, evidence, _ = harness.population_run(tmp_path / "ds", dynamic=1)
    verdict = cases.accept_e6(spec, evidence, trust=harness.SYNTHETIC_TRUST)
    assert verdict.result == "PASS", verdict.reasons
    import dataclasses

    without = dataclasses.replace(evidence, p1_snapshots=())
    verdict = cases.accept_e6(spec, without, trust=harness.SYNTHETIC_TRUST)
    assert verdict.result == "UNCONFIRMED"
    assert any("no snapshot of P1's journal" in r for r in verdict.reasons)
