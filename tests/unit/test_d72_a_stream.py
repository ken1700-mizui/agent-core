"""D72 (D71-01, D71-02, D71-03): the trusted observation stream -- one
authority-approved collection session, the exact ordered stream under its
seal, the checks made BEFORE an operation runs, the operation named by the
controlled dispatch boundary, and bounded collection and verification.

Synthetic only: in-memory collectors, a fake boundary and synthetic bounds
(``Limits``); not the E-6 resource thresholds."""

from __future__ import annotations

import dataclasses
import itertools
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from support import e6_cases as cases
from support import e6_evidence as e6
from support import e6_harness as harness
from support.e6_observations import (
    Binding,
    CollectorTrust,
    DispatchAuthorization,
    DispatchMonitor,
    Limits,
    ObservationError,
    TrustedCollector,
    canonical,
    reseal,
    resign,
    verify_stream,
)

KEY = b"synthetic-collector-key-d72-stream"
BINDING = Binding("run-d72", "env-d72", "c" * 64, "s" * 64, "rec-d72")


def _trust(session: str = "session-1", key: bytes = KEY) -> CollectorTrust:
    return CollectorTrust("collector-d72", key, "synthetic", session)


class Boundary:
    """A fake controlled boundary: each method counts its actual executions."""

    def __init__(self) -> None:
        self.reserved = 0
        self.ran = 0

    def reserve(self) -> int:
        self.reserved += 1
        return self.reserved

    def run(self) -> int:
        self.reserve()
        self.ran += 1
        return self.ran


def _world(
    session: str = "session-1", limits: Limits | None = None
) -> tuple[TrustedCollector, DispatchMonitor, Boundary]:
    clock = itertools.count(1_000).__next__
    col = TrustedCollector(_trust(session), BINDING, clock, *(() if limits is None else (limits,)))
    target = Boundary()
    monitor = DispatchMonitor()
    monitor.install(target, "reserve", "reserve")
    monitor.install(target, "run", "sandbox_run")
    monitor.define_plan("sandbox_run", ("sandbox_run", "reserve"))  # run() reserves inside
    return col, monitor, target


def _op(
    col: TrustedCollector,
    monitor: DispatchMonitor,
    action: Any,
    *,
    inv: str = "inv-1",
    expected: str = "reserve",
    phase: str | None = None,
    phase_now: Any = None,
) -> Any:
    auth = DispatchAuthorization(inv, expected, monitor.plan_for(expected), phase, phase_now)
    return col.call(
        authorization=auth,
        instance_id="i-1",
        slot_id="s-1",
        monitor=monitor,
        record_len=lambda: 0,
        action=action,
        refusals=(LookupError,),
    )


def _stream(session: str = "session-1", rows: int = 3, tag: str = "a") -> tuple[Any, ...]:
    col, monitor, target = _world(session)
    for n in range(rows):

        def act(n: int = n) -> dict[str, Any]:
            target.reserve()
            return {"n": n, "tag": tag}

        _op(col, monitor, act, inv=f"inv-{n}")
    col.seal()
    return tuple(col.stream)


def _check(stream: Any, trust: CollectorTrust | None = None, **kw: Any) -> Any:
    return verify_stream(stream, trust or _trust(), BINDING, 0, **kw)


def _ok(check: Any) -> bool:
    return not check.contrary and not check.missing


# ---------------------------------------------------------------- D71-01


def test_d71_01_a_sealed_stream_of_the_approved_session_verifies() -> None:
    check = _check(_stream())
    assert _ok(check)
    assert len(check.valid) == 3


def test_d71_01_two_sessions_with_the_same_binding_and_key_are_not_mixed() -> None:
    """The D71 counterexample: rows and a seal of two collection sessions,
    same binding, same collector and key. Before D72 a count-only seal
    accepted the mixture; now each session's stream is only its own."""
    one, two = _stream("session-1", tag="one"), _stream("session-2", tag="two")
    assert not _ok(_check(two))  # session 2 is not the approved session 1
    assert any("another collection session" in r for r in _check(two).contrary)
    mixed = (*two[:-1], one[-1])  # session 2's rows under session 1's seal
    check = _check(mixed)
    assert check.contrary
    assert _ok(_check(two, _trust("session-2")))  # its own authority accepts it


def test_d71_01_a_seal_is_never_reused_for_another_row_population() -> None:
    """Same session, same count, other rows: a count-only seal could not tell."""
    first, second = _stream(tag="first"), _stream(tag="second")
    check = _check((*second[:-1], first[-1]))
    assert any("does not authenticate this stream" in r for r in check.contrary)


@pytest.mark.parametrize("change", ["reorder", "duplicate", "substitute", "add"])
def test_d71_01_a_changed_sealed_stream_is_refused(change: str) -> None:
    rows = list(_stream())
    *body, seal = rows
    if change == "reorder":
        body[0], body[1] = body[1], body[0]
    elif change == "duplicate":
        body.append(body[0])
    elif change == "substitute":
        body[1] = resign(body[1], _trust(), payload={"n": 99, "tag": "a"})  # signed, not sealed
    else:
        body.append(resign(body[0], _trust(), seq=len(body), invocation_id="inv-extra"))
    check = _check((*body, seal))
    assert check.contrary, check


def test_d71_01_a_truncated_or_interrupted_stream_is_explicitly_incomplete() -> None:
    *body, seal = _stream()
    truncated = _check((*body[:-1], seal))
    assert not truncated.contrary  # a lost row is a completeness problem ...
    assert any("incomplete" in m for m in truncated.missing)  # ... never PASS
    interrupted = _check(tuple(body))  # collection stopped before its seal
    assert any("not sealed" in m for m in interrupted.missing)


def test_d71_01_rows_after_the_seal_are_refused() -> None:
    *body, seal = _stream()
    assert any("follow the seal" in r for r in _check((*body, seal, body[0])).contrary)


def test_d71_01_a_resealed_stream_is_the_compromised_collector_case() -> None:
    """A collector with the key can re-chain and re-seal: integrity then
    holds and only the contract (acceptance) can refuse the content."""
    *body, seal = _stream()
    changed = resign(body[1], _trust(), payload={"n": 99, "tag": "a"})
    assert _ok(_check(reseal([body[0], changed, body[2], seal], _trust())))


def test_d71_01_acceptance_refuses_a_stream_of_another_session(tmp_path: Path) -> None:
    spec, evidence, _ = harness.population_run(tmp_path / "ds", dynamic=1)
    assert cases.accept_e6(spec, evidence, trust=harness.SYNTHETIC_TRUST).result == e6.PASS
    other = dataclasses.replace(harness.SYNTHETIC_TRUST, session_id="session-synthetic-2")
    verdict = cases.accept_e6(spec, evidence, trust=other)
    assert verdict.result == e6.FAIL
    assert any("another collection session" in r for r in verdict.reasons)


def test_d71_01_a_session_is_required() -> None:
    with pytest.raises(ObservationError):
        CollectorTrust("collector-d72", KEY, "synthetic", "")


# ---------------------------------------------------------------- D71-02


def test_d71_02_a_duplicate_invocation_never_executes_its_action() -> None:
    """The D71 counterexample: the duplicate executed before it was refused."""
    col, monitor, target = _world()
    _op(col, monitor, lambda: (target.reserve(), {})[1])
    with pytest.raises(ObservationError, match="reused"):
        _op(col, monitor, lambda: (target.reserve(), {})[1])
    assert target.reserved == 1


def test_d71_02_a_call_after_the_seal_never_executes_its_action() -> None:
    col, monitor, target = _world()
    col.seal()
    with pytest.raises(ObservationError, match="sealed"):
        _op(col, monitor, lambda: (target.reserve(), {})[1])
    assert target.reserved == 0


def test_d71_02_duplicate_plus_sealed_session_never_executes() -> None:
    col, monitor, target = _world()
    _op(col, monitor, lambda: (target.reserve(), {})[1])
    col.seal()
    with pytest.raises(ObservationError):
        _op(col, monitor, lambda: (target.reserve(), {})[1])
    assert target.reserved == 1


def test_d71_02_an_uncontrolled_or_unauthorized_operation_never_executes() -> None:
    col, monitor, target = _world()
    with pytest.raises(ObservationError, match="does not control"):
        _op(col, monitor, lambda: (target.run(), {})[1], expected="shell")

    # D74 (D73-01): a wrong phase is refused AT the boundary, before any effect
    obs = _op(
        col, monitor, lambda: (target.run(), {})[1], inv="inv-2", expected="sandbox_run",
        phase="during_stop", phase_now=lambda: "execution",
    )  # fmt: skip
    assert (target.reserved, target.ran) == (0, 0)
    assert obs.status == "refused"
    assert "not in the authorized phase" in obs.payload["refused_at_boundary"][0][2]


def test_d71_02_a_full_stream_refuses_before_executing() -> None:
    col, monitor, target = _world(limits=Limits(max_stream_observations=2))
    _op(col, monitor, lambda: (target.reserve(), {})[1])
    with pytest.raises(ObservationError, match="no room"):
        _op(col, monitor, lambda: (target.reserve(), {})[1], inv="inv-2")
    assert target.reserved == 1
    col.seal()  # room was kept for the seal


def test_d71_02_the_operation_is_the_one_the_boundary_dispatched() -> None:
    """The D71 counterexample: an actual sandbox execution labelled reserve.
    The label is only the expectation; the boundary names the operation."""
    col, monitor, target = _world()
    obs = _op(col, monitor, lambda: (target.run(), {"receipt": "r-1"})[1], expected="reserve")
    # D74 (D73-01): refused at the boundary BEFORE the sandbox run executed
    assert (target.ran, target.reserved) == (0, 0)
    assert (obs.status, obs.operation) == ("refused", "")
    assert obs.payload["expected"] == "reserve"
    nothing = _op(col, monitor, lambda: {"receipt": "r-2"}, inv="inv-2", expected="reserve")
    assert nothing.operation == ""  # nothing was dispatched: never "reserve"


def test_d71_02_fc08_with_a_reserve_approval_and_a_reserve_label_fails(tmp_path: Path) -> None:
    """FC-08 approved as reserve AND labelled reserve by the caller: the
    boundary saw a sandbox container created, so acceptance fails."""

    def approve(doc: dict[str, Any]) -> None:
        for a in doc["population"]["allocations"]:
            if a["slot_id"] == "s-fc08-0":
                a.update(operation="reserve")

    spec, evidence, run = harness.population_run(tmp_path / "ds", dynamic=1, change_doc=approve)
    verdict = cases.accept_e6(spec, evidence, trust=harness.SYNTHETIC_TRUST)
    assert verdict.result == e6.FAIL
    # D74 (D73-01): the sandbox creation was refused at the boundary, not run
    assert any("the boundary refused" in r for r in verdict.reasons)
    assert (
        run.monitor.refused[0][0],
        run.monitor.refused[0][2][: len("not the authorized")],
    ) == ("sandbox_run", "not the authorized") or run.monitor.refused[0][0] == "sandbox_run"


def test_d71_02_an_interrupted_operation_is_observed_and_raised() -> None:
    class Interrupted(BaseException):
        pass

    col, monitor, target = _world()

    def act() -> dict[str, Any]:
        target.run()
        raise Interrupted

    with pytest.raises(Interrupted):
        _op(col, monitor, act, expected="sandbox_run")
    (obs,) = col.stream
    assert (obs.status, obs.operation) == ("interrupted", "sandbox_run")


def test_d71_02_partial_operation_plus_interrupted_collection_is_never_pass() -> None:
    col, monitor, target = _world()

    def act() -> dict[str, Any]:
        target.reserve()
        raise RuntimeError("the boundary broke after dispatch")

    with pytest.raises(RuntimeError):
        _op(col, monitor, act)
    check = verify_stream(tuple(col.stream), _trust(), BINDING, 0)  # never sealed
    assert check.missing
    assert col.stream[0].status == "unknown"


def test_d71_02_oversized_facts_keep_the_actual_outcome() -> None:
    col, monitor, target = _world(limits=Limits(max_scalar_bytes=64))
    obs = _op(col, monitor, lambda: (target.reserve(), {"blob": "x" * 65})[1])
    assert (obs.status, obs.operation) == ("admitted", "reserve")
    assert "evidence_error" in obs.payload
    assert "blob" not in obs.payload


# ---------------------------------------------------------------- D71-03


def test_d71_03_scalar_bounds_are_exact() -> None:
    small = Limits(max_scalar_bytes=8, max_int_bits=16)
    assert canonical("x" * 8, limits=small) == "x" * 8
    with pytest.raises(ObservationError):
        canonical("x" * 9, limits=small)
    with pytest.raises(ObservationError):
        canonical("é" * 5, limits=small)  # 5 characters, 10 bytes
    assert canonical(b"\0" * 8, limits=small)["len"] == 8
    with pytest.raises(ObservationError):
        canonical(b"\0" * 9, limits=small)
    assert canonical(2**15, limits=small) == 2**15
    with pytest.raises(ObservationError):
        canonical(2**16, limits=small)
    with pytest.raises(ObservationError):
        canonical({"k" * 9: 1}, limits=small)


def test_d71_03_item_depth_and_total_bounds_are_exact() -> None:
    assert len(canonical([0] * 9, limits=Limits(max_items=10))) == 9
    with pytest.raises(ObservationError):
        canonical([0] * 10, limits=Limits(max_items=10))
    deep: Any = 0
    for _ in range(4):
        deep = [deep]
    canonical(deep, limits=Limits(max_depth=4))
    with pytest.raises(ObservationError):
        canonical([deep], limits=Limits(max_depth=4))
    with pytest.raises(ObservationError, match="total"):
        canonical(["x" * 100] * 10, limits=Limits(max_total_bytes=1_000))


def test_d71_03_an_oversized_scalar_is_refused_before_it_is_encoded() -> None:
    class Huge(str):
        def encode(self, *a: Any, **k: Any) -> bytes:
            raise AssertionError("encoded before its size was checked")

    with pytest.raises(ObservationError):
        canonical(Huge("x" * 100), limits=Limits(max_scalar_bytes=10))


def test_d71_03_the_stream_count_bound_is_exact_and_consumed_lazily() -> None:
    stream = _stream(rows=3)  # 4 observations with the seal
    assert _ok(_check(stream, limits=Limits(max_stream_observations=4)))
    pulled = []

    def lazy() -> Iterator[Any]:
        for o in stream:
            pulled.append(o)
            yield o
        raise AssertionError("consumed beyond the bound")

    check = _check(lazy(), limits=Limits(max_stream_observations=3))
    assert any("more observations than its bound" in r for r in check.contrary)
    assert len(pulled) == 4  # one past the bound, then it stopped


def test_d71_03_the_stream_and_observation_byte_bounds() -> None:
    stream = _stream(rows=3)
    sizes = [len(o.body()) for o in stream]
    assert _ok(_check(stream, limits=Limits(max_stream_bytes=sum(sizes))))
    over = _check(stream, limits=Limits(max_stream_bytes=sum(sizes) - 1))
    assert any("larger than its bound" in r for r in over.contrary)
    one = _check(stream, limits=Limits(max_observation_bytes=max(sizes) - 1))
    assert one.contrary


def test_d71_03_many_duplicate_identities_are_found_in_one_pass() -> None:
    *body, seal = _stream(rows=2)
    many = [body[0]] * 2_000 + [body[1], seal]
    check = _check(many)
    assert any("present more than once" in r for r in check.contrary)
    assert sum("present more than once" in r for r in check.contrary) == 1


def test_d71_02_a_reserved_invocation_is_observed_once_and_never_after_the_seal() -> None:
    col, monitor, target = _world()
    col.reserve("inv-r")
    with pytest.raises(ObservationError):
        col.reserve("inv-r")  # reserved: never a second dispatch
    obs = col.observe("operation", invocation_id="inv-r", status="admitted", reserved=True)
    assert obs.invocation_id == "inv-r"
    with pytest.raises(ObservationError):
        col.observe("operation", invocation_id="inv-r", status="admitted", reserved=True)
    with pytest.raises(ObservationError):
        col.observe("operation", invocation_id="inv-never", status="admitted", reserved=True)
    col.reserve("inv-late")
    col.seal()
    assert col.sealed
    with pytest.raises(ObservationError):
        col.observe("operation", invocation_id="inv-late", status="admitted", reserved=True)
    assert target.reserved == 0
    assert monitor.refused == []
