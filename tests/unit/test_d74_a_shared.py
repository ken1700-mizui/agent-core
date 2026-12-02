"""D74 (D73-01, D73-02, D73-04, D73-06): authorization consumed at the
controlled boundary BEFORE the side effect, bounded collection and
encoding, a structured P1 snapshot restored through the product's fixed
schema, and a collision-free typed canonical form.

Synthetic only: in-memory boundaries with action counters, synthetic
bounds, benign synthetic journals in temporary directories. No hostile SQL
is executed (strings that look like SQL are stored as data only)."""

from __future__ import annotations

import dataclasses
import itertools
import json
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from support import e6_harness as harness
from support.e6_observations import (
    Binding,
    CollectorTrust,
    DispatchAuthorization,
    DispatchMonitor,
    DispatchRefusedError,
    Limits,
    ObservationError,
    TrustedCollector,
    canonical,
    digest,
    encode,
    resign,
    verify_stream,
)
from support.e6_p1_journal import P1EvidenceError, dump, from_dump, reconstruct

KEY = b"synthetic-collector-key-d74-shared"
BINDING = Binding("run-d74", "env-d74", "c" * 64, "s" * 64, "rec-d74")
TRUST = CollectorTrust("collector-d74", KEY, "synthetic", "session-d74")


class Boundary:
    """A fake controlled boundary: each method counts its ACTUAL executions."""

    def __init__(self) -> None:
        self.reserved: list[str] = []
        self.ran: list[str] = []

    def reserve(self, target: str) -> int:
        self.reserved.append(target)
        return len(self.reserved)

    def run(self, target: str) -> int:
        self.ran.append(target)
        self.reserve(target)  # a sandbox run reserves inside (nested)
        return len(self.ran)


def _world(limits: Limits | None = None) -> tuple[TrustedCollector, DispatchMonitor, Boundary]:
    clock = itertools.count(1_000).__next__
    col = TrustedCollector(TRUST, BINDING, clock, *(() if limits is None else (limits,)))
    b = Boundary()
    m = DispatchMonitor()
    m.install(b, "reserve", "reserve", target_of=lambda t: t)
    m.install(b, "run", "sandbox_run", target_of=lambda t: t)
    m.define_plan("sandbox_run", ("sandbox_run", "reserve"))
    return col, m, b


def _call(col: Any, m: Any, action: Any, auth: DispatchAuthorization) -> Any:
    return col.call(
        authorization=auth, monitor=m, instance_id="i", slot_id="s",
        record_len=lambda: 0, action=action, refusals=(LookupError,),
    )  # fmt: skip


def _auth(m: DispatchMonitor, op: str, inv: str = "inv-1", **kw: Any) -> DispatchAuthorization:
    return DispatchAuthorization(inv, op, m.plan_for(op), **kw)


# ---------------------------------------------------------------- D73-01


def test_d73_01_expected_reserve_never_runs_a_sandbox() -> None:
    """The D73 counterexample: expected=reserve invoked sandbox_run before
    the mismatch was detected. Now the boundary refuses it first."""
    col, m, b = _world()
    obs = _call(col, m, lambda: (b.run("r1"), {})[1], _auth(m, "reserve"))
    assert (b.ran, b.reserved) == ([], [])
    assert obs.status == "refused"
    assert obs.payload["refused_at_boundary"][0][:2] == ["sandbox_run", "r1"]


def test_d73_01_two_reserves_are_never_collapsed_into_one() -> None:
    """The D73 counterexample: set-based identification collapsed two
    reserve calls into one operation."""
    col, m, b = _world()

    def twice() -> dict[str, Any]:
        b.reserve("r1")
        b.reserve("r2")
        return {}

    obs = _call(col, m, twice, _auth(m, "reserve"))
    assert b.reserved == ["r1"]  # the second was refused before it ran
    assert obs.payload["dispatched"] == [["reserve", "r1"]]
    assert "exhausted" in obs.payload["refused_at_boundary"][0][2]


def test_d73_01_a_wrong_phase_dispatches_nothing() -> None:
    """The D73 counterexample: an incorrect during_stop authorization let
    reserve, sandbox_run and reserve run before the final rejection."""
    col, m, b = _world()

    def sequence() -> dict[str, Any]:
        b.reserve("r1")
        b.run("r2")
        b.reserve("r3")
        return {}

    auth = _auth(m, "sandbox_run", phase="during_stop", phase_now=lambda: "execution")
    obs = _call(col, m, sequence, auth)
    assert (b.reserved, b.ran) == ([], [])
    assert obs.payload["dispatched"] == []


def test_d73_01_the_nested_plan_is_explicit_and_ordered() -> None:
    col, m, b = _world()
    obs = _call(col, m, lambda: (b.run("r1"), {})[1], _auth(m, "sandbox_run"))
    assert (b.ran, b.reserved) == (["r1"], ["r1"])
    assert obs.operation == "sandbox_run"
    assert obs.payload["dispatched"] == [["sandbox_run", "r1"], ["reserve", "r1"]]
    assert "refused_at_boundary" not in obs.payload


def test_d73_01_a_wrong_target_or_no_authorization_dispatches_nothing() -> None:
    col, m, b = _world()
    auth = _auth(m, "reserve", targets={0: "r-approved"})
    obs = _call(col, m, lambda: (b.reserve("r-other"), {})[1], auth)
    assert b.reserved == []
    assert "not the authorized target" in obs.payload["refused_at_boundary"][0][2]
    with pytest.raises(DispatchRefusedError, match="no open authorization"):
        b.reserve("r-outside")  # outside any collected operation
    assert b.reserved == []


def test_d73_01_an_exhausted_authorization_cannot_be_reused() -> None:
    col, m, b = _world()
    auth = _auth(m, "reserve")
    _call(col, m, lambda: (b.reserve("r1"), {})[1], auth)
    with pytest.raises(ObservationError):  # the invocation is consumed
        _call(col, m, lambda: (b.reserve("r2"), {})[1], auth)
    assert b.reserved == ["r1"]


def test_d73_01_repeated_invocation_plus_nested_dispatch() -> None:
    col, m, b = _world()
    _call(col, m, lambda: (b.run("r1"), {})[1], _auth(m, "sandbox_run"))
    with pytest.raises(ObservationError, match="reused"):
        _call(col, m, lambda: (b.run("r2"), {})[1], _auth(m, "sandbox_run"))
    assert (b.ran, b.reserved) == (["r1"], ["r1"])


# ---------------------------------------------------------------- D73-02


def test_d73_02_no_stream_capacity_means_no_dispatch() -> None:
    """The D73 counterexample: max_stream_bytes=1 still let the action run."""
    col, m, b = _world(Limits(max_stream_bytes=1))
    with pytest.raises(ObservationError, match="byte capacity"):
        _call(col, m, lambda: (b.reserve("r1"), {})[1], _auth(m, "reserve"))
    assert b.reserved == []


def test_d73_02_the_seal_always_has_room() -> None:
    limits = Limits(max_observation_bytes=4096, max_stream_bytes=2 * 4096 + 100)
    col, m, b = _world(limits)
    _call(col, m, lambda: (b.reserve("r1"), {})[1], _auth(m, "reserve"))
    with pytest.raises(ObservationError, match="byte capacity"):  # it would leave no seal room
        _call(col, m, lambda: (b.reserve("r2"), {})[1], _auth(m, "reserve", "inv-2"))
    assert b.reserved == ["r1"]
    col.seal()
    check = verify_stream(tuple(col.stream), TRUST, BINDING, 0, limits)
    assert (check.contrary, check.missing) == ((), ())


def test_d73_02_escapes_and_structure_are_counted_exactly() -> None:
    """The D73 counterexample: 100 NUL characters within max_total_bytes=102
    encoded to 602 bytes."""
    with pytest.raises(ObservationError, match="total"):
        encode("\x00" * 100, limits=Limits(max_total_bytes=102))
    exact = len(json.dumps("\x00" * 100))
    assert len(encode("\x00" * 100, limits=Limits(max_total_bytes=exact))) == exact
    with pytest.raises(ObservationError, match="total"):
        encode("\x00" * 100, limits=Limits(max_total_bytes=exact - 1))
    value = {"a": ["é", "\n", 1, None], "b": {"c": True}}
    out = encode(value)
    assert len(encode(value, limits=Limits(max_total_bytes=len(out) + 8))) == len(out)


def test_d73_02_an_oversized_integer_key_is_refused_before_conversion() -> None:
    """The D73 counterexample: a huge integer key raised an uncontrolled
    ValueError while being converted to text."""
    with pytest.raises(ObservationError, match="integer key"):
        canonical({10**5000: 1})
    small = Limits(max_int_bits=8)
    assert canonical({255: 1}, limits=small) == {"\x00i:255": 1}
    with pytest.raises(ObservationError):
        canonical({256: 1}, limits=small)


def test_d73_02_wrong_operation_plus_insufficient_evidence_capacity() -> None:
    col, m, b = _world(Limits(max_observation_bytes=600, max_stream_bytes=1200))

    def act() -> dict[str, Any]:
        b.run("r1")  # not authorized: refused before it runs
        return {"facts": "x" * 2000}

    obs = _call(col, m, act, _auth(m, "reserve"))
    assert (b.ran, b.reserved) == ([], [])
    assert obs.status == "refused"  # the outcome is kept although the facts do not fit


def test_d73_02_uncollectable_facts_keep_the_actual_outcome() -> None:
    col, m, b = _world(Limits(max_observation_bytes=900))
    obs = _call(col, m, lambda: (b.reserve("r1"), {"blob": "y" * 5000})[1], _auth(m, "reserve"))
    assert (obs.status, b.reserved) == ("admitted", ["r1"])  # the side effect is not erased
    assert "evidence_error" in obs.payload


# ---------------------------------------------------------------- D73-04


@pytest.fixture
def p1(tmp_path: Path) -> Iterator[tuple[Any, Any]]:
    with harness.SyntheticP1.make(tmp_path / "p1", 1) as world:  # D76: closed after the test
        yield world, world.snapshot(tmp_path / "final.db")


def _doc(snap: Any) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(dump(snap.path))
    return loaded


def _rebuild(doc: dict[str, Any], dest: Path, snap: Any) -> Any:
    text = json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()
    return from_dump(text, dest, snap.tenant_id)


def test_d73_04_the_snapshot_is_data_restored_through_the_fixed_schema(
    tmp_path: Path, p1: Any
) -> None:
    world, snap = p1
    doc = _doc(snap)
    assert doc["format"] == "agent-core/e6-p1-snapshot/v1"
    rebuilt = _rebuild(doc, tmp_path / "rebuilt.db", snap)
    assert rebuilt.digest == snap.digest
    assert reconstruct(rebuilt, world.attempts[0]) == reconstruct(snap, world.attempts[0])


@pytest.mark.parametrize("change", ["unknown_table", "missing_table", "extra_column", "bad_field"])
def test_d73_04_unknown_incomplete_or_malformed_snapshots_are_refused(
    tmp_path: Path, p1: Any, change: str
) -> None:
    _, snap = p1
    doc = _doc(snap)
    tables = doc["tables"]
    if change == "unknown_table":
        tables["attacker"] = {"columns": ["x"], "rows": []}
    elif change == "missing_table":
        tables.pop(sorted(tables)[0])
    elif change == "extra_column":
        name = sorted(tables)[0]
        tables[name]["columns"] = [*tables[name]["columns"], "extra"]
    else:
        name = next(n for n in sorted(tables) if tables[n]["rows"])
        tables[name]["rows"][0][0] = {"nested": ["not", "a", "cell"]}
    with pytest.raises(P1EvidenceError):
        _rebuild(doc, tmp_path / "bad.db", snap)


def test_d73_04_sql_looking_text_is_stored_as_data_never_executed(tmp_path: Path, p1: Any) -> None:
    """Benign: a text cell that LOOKS like SQL is inserted as a parameter;
    the rebuilt journal then fails the product's chain check (the content
    changed), and nothing else happens."""
    world, snap = p1
    doc = _doc(snap)
    events = doc["tables"]["events"]
    col = events["columns"].index("event_id")
    events["rows"][0][col] = "x'); DROP TABLE events; --"
    rebuilt = _rebuild(doc, tmp_path / "sqlish.db", snap)
    with pytest.raises(P1EvidenceError):
        reconstruct(rebuilt, world.attempts[0])
    assert "events" in _doc(rebuilt)["tables"]  # the table is still there


def test_d73_04_another_version_is_refused(tmp_path: Path, p1: Any) -> None:
    _, snap = p1
    doc = _doc(snap)
    doc["user_version"] = doc["user_version"] + 1
    with pytest.raises(P1EvidenceError, match="version"):
        _rebuild(doc, tmp_path / "v.db", snap)


# ---------------------------------------------------------------- D73-06


def test_d73_06_integer_and_text_keys_never_collide() -> None:
    """The D73 counterexample: key 1 and the text NUL + "int:1" had one digest."""
    assert digest({1: "a"}) != digest({"\x00int:1": "a"})
    assert digest({1: "a"}) != digest({"\x00i:1": "a"})
    assert digest({"1": "a"}) != digest({1: "a"})
    assert digest({"a": {2: [1]}}) != digest({"a": {"\x00i:2": [1]}})


def test_d73_06_typed_values_never_collide_with_plain_mappings() -> None:
    @dataclass(frozen=True)
    class Thing:
        x: int

    tag = "\x00t"
    assert digest(Thing(1)) != digest({"type": "Thing", "fields": {"x": 1}})
    assert digest(Thing(1)) != digest({tag: "dataclass", "type": "Thing", "fields": {"x": 1}})
    assert digest(b"k") != digest({"bytes_sha256": "x", "len": 1})
    assert digest(Path("/p")) != digest({"path": "/p"})
    assert digest({1, 2}) != digest([1, 2])


def test_d73_06_canonical_collision_plus_authenticated_substitution() -> None:
    col, _, _ = _world()
    keyed: dict[Any, Any] = {1: "real"}
    obs = col.observe("p1_outcome", invocation_id="i1", status="completed", payload=keyed)
    forged = dataclasses.replace(obs, payload={"\x00int:1": "real"})  # same text before D74
    assert forged.body() != obs.body()
    col.seal()
    stream = [forged, *col.stream[1:]]
    check = verify_stream(stream, TRUST, BINDING, 0)
    assert check.contrary  # the MAC no longer authenticates the substitute
    assert resign(obs, TRUST).mac == obs.mac
