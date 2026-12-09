"""D76 (D75-C mandatory corrections and the D75-C developer findings), the
SHARED part, on A first:

- D75C-03 / D75-C 01a-01c: a dispatch authorization is immutable once made,
  OWNED by exactly one invocation and opened at most ONCE (empty, refused,
  failed and abandoned invocations included); the monitor dispatches from
  its own snapshot of the authorization; no authorization stays open after
  its invocation ends;
- D75-C 01d: every synthetic fixture dispatch goes through an installed
  boundary under an explicit authorization (no unmonitored probe, no
  implicit self-authorization of fixture setup);
- D75C-04 / D75-C 02a-02b: outstanding reservations are counted against the
  observation-count and byte capacity, the seal's room included; a
  reservation is released only by its observation; an unobserved
  reservation at the seal is recorded and is never a clean stream;
- D75C-06 (shared part): the stream's chronological order is the recording
  order (``completed_ns``); a retrospective start is not reordered;
- D75-C 04a: the snapshot document's nesting is bounded before it is parsed;
- D75-C 06a-06f: the canonical form's supported types are explicit:
  declared equivalences, enums and scalar subclasses refused, dataclass and
  identity types module-qualified, no internal form accepted from input;
- D75C-02 / D75-C 05a-05b: the authority owns the ledger, the record key and
  the granted collector; the granted RunSpec input IS the approved spec and
  the evidence is of it; the verified evidence is retained by the authority
  for the bundle's lifetime, bound by CONTENT, re-checked at acceptance and
  released explicitly.

Synthetic, bounded fixtures only."""

from __future__ import annotations

import dataclasses
import enum
import itertools
import json
import os
import shutil
import sys
import types
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from support import e6_evidence as e6
from support import e6_harness as harness
from support import e6_trust as trust
from support import supervisor_world as dsw
from support.e6_identity import TrustAnchor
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
    resign,
    verify_stream,
)
from support.e6_p1_journal import P1EvidenceError, dump, from_dump

KEY = b"synthetic-collector-key-d76-shared"
BINDING = Binding("run-d76", "env-d76", "c" * 64, "s" * 64, "rec-d76")
TRUST = CollectorTrust("collector-d76", KEY, "synthetic", "session-d76")
RECORD_FILES = ("deadline-supervisor.log", "deadline-supervisor.log.head",
                "deadline-supervisor.log.diag", "deadline-supervisor.log.diag.head")  # fmt: skip
ANCHOR = trust.OwnerAnchor("anchor-synthetic", b"synthetic-owner-anchor-key-d76-a")


class Boundary:
    def __init__(self) -> None:
        self.reserved: list[str] = []

    def reserve(self, target: str) -> int:
        self.reserved.append(target)
        return len(self.reserved)


def _world(
    limits: Limits | None = None, clock: Any = None
) -> tuple[TrustedCollector, DispatchMonitor, Boundary]:
    tick = clock if clock is not None else itertools.count(1_000).__next__
    col = TrustedCollector(TRUST, BINDING, tick, *(() if limits is None else (limits,)))
    b = Boundary()
    m = DispatchMonitor()
    m.install(b, "reserve", "reserve", target_of=lambda t: t)
    return col, m, b


def _auth(inv: str = "inv-1", plan: tuple[str, ...] = ("reserve",)) -> DispatchAuthorization:
    return DispatchAuthorization(inv, "reserve", plan)


def _call(col: Any, m: Any, action: Any, auth: DispatchAuthorization) -> Any:
    return col.call(
        authorization=auth, monitor=m, instance_id="i", slot_id="s",
        record_len=lambda: 0, action=action, refusals=(LookupError,),
    )  # fmt: skip


def _clean(col: TrustedCollector, limits: Limits | None = None) -> Any:
    col.seal()
    return verify_stream(tuple(col.stream), TRUST, BINDING, 0, limits or Limits())


# ---------------------------------------------------------------- D75C-03: authorization


def test_d76_an_authorization_is_immutable() -> None:
    a = DispatchAuthorization("inv-1", "reserve", ["reserve"], targets={0: "r1"})  # type: ignore[arg-type]
    with pytest.raises(dataclasses.FrozenInstanceError):
        a.plan = ("reserve", "reserve")  # type: ignore[misc]
    with pytest.raises(TypeError):
        a.targets[1] = "r2"  # type: ignore[index]
    assert a.plan == ("reserve",)
    assert isinstance(a.events, tuple)
    with pytest.raises(ObservationError):
        DispatchAuthorization("inv-1", "reserve", ("reserve",), targets={5: "r1"})


def test_d76_the_monitor_dispatches_from_its_own_snapshot() -> None:
    """D75-C 01b: a plan widened after the authorization was opened (even
    around the frozen dataclass) is not what the boundary consumes."""
    _, m, b = _world()
    a = _auth()
    with m.authorized(a):
        object.__setattr__(a, "plan", ("reserve", "reserve"))  # forced
        b.reserve("r1")
        with pytest.raises(DispatchRefusedError, match="exhausted"):
            b.reserve("r2")
    assert b.reserved == ["r1"]


def test_d76_one_authorization_opened_twice_dispatches_once() -> None:
    """D75C-03 counterexample (one authorization opened twice -> two real
    dispatches) and D75-C 01a (a partly consumed one re-opened later)."""
    _, m, b = _world()
    a = _auth(plan=("reserve", "reserve"))
    with m.authorized(a):
        b.reserve("r1")
    with pytest.raises(ObservationError, match="already opened"), m.authorized(a):
        b.reserve("r2")
    assert b.reserved == ["r1"]
    assert m.active is None


def test_d76_one_invocation_owns_one_authorization() -> None:
    """D75-C 01c: two authorizations with one invocation id."""
    _, m, b = _world()
    with m.authorized(_auth("inv-x")):
        b.reserve("r1")
    with pytest.raises(ObservationError, match="already opened"):
        m.open(_auth("inv-x"))
    other = DispatchMonitor()
    a = _auth("inv-y")
    with m.authorized(a):
        pass
    other.install(Boundary(), "reserve", "reserve")
    with pytest.raises(ObservationError, match="already opened"):
        other.open(a)  # an authorization opened anywhere is used
    assert b.reserved == ["r1"]


@pytest.mark.parametrize("ending", ["empty", "refused", "failed", "abandoned"])
def test_d76_every_invocation_ending_consumes_its_authorization(ending: str) -> None:
    col, m, b = _world()
    a = _auth(f"inv-{ending}")

    def act() -> dict[str, Any]:
        if ending == "refused":
            raise LookupError("expected refusal")
        if ending == "failed":
            raise RuntimeError("failed before dispatch")
        if ending == "abandoned":
            m.close()  # the invocation's code gives up its authorization itself
        return {}

    if ending == "failed":
        with pytest.raises(RuntimeError):
            _call(col, m, act, a)
    elif ending == "abandoned":
        with pytest.raises(ObservationError):
            _call(col, m, act, a)
    else:
        _call(col, m, act, a)
    assert m.active is None  # nothing stays open after the invocation ended
    with pytest.raises(ObservationError, match="already opened"):
        m.open(a)
    with pytest.raises(ObservationError):
        m.open(_auth(f"inv-{ending}"))
    assert b.reserved == []
    assert col.outstanding == frozenset()  # its capacity released by its observation


def test_d76_fixture_dispatches_need_a_boundary_and_an_explicit_authorization(
    tmp_path: Path,
) -> None:
    """D75-C 01d: the harness probe has no unmonitored path, and fixture
    setup is never self-authorized implicitly."""
    run = harness.SyntheticRun(tmp_path / "ds")
    with pytest.raises(harness.UnmonitoredDispatchError):
        harness.probe(run.ds)
    with pytest.raises(DispatchRefusedError, match="no open authorization"):
        run.register(start=False)  # not set up explicitly: refused at the boundary
    with run.setup():
        receipt = run.register(start=False)
    assert receipt
    made = harness.probe(run.ds, monitor=run.monitor)
    assert made.refused is False
    assert run.monitor.active is None


# ---------------------------------------------------------------- D75C-04: capacity


def test_d76_outstanding_reservations_count_against_the_bytes() -> None:
    """D75-C 02a / D75C-04 counterexample: two reservations each admitted
    against the same free bytes; the second observation was then lost."""
    limits = Limits(max_observation_bytes=4096, max_stream_bytes=2 * 4096 + 2000)
    col, _, _ = _world(limits)
    col.reserve("inv-1")
    with pytest.raises(ObservationError, match="byte capacity"):
        col.reserve("inv-2")  # refused BEFORE its operation could be dispatched
    col.observe("operation", invocation_id="inv-1", status="admitted",
                payload={"blob": "y" * 3400}, reserved=True)  # fmt: skip
    check = _clean(col, limits)
    assert (check.contrary, check.missing) == ((), ())


def test_d76_outstanding_reservations_count_against_the_observations() -> None:
    """D75-C 02b: reservations bypassed max_stream_observations."""
    limits = Limits(max_stream_observations=3)
    col, _, _ = _world(limits)
    col.reserve("inv-1")
    col.reserve("inv-2")
    with pytest.raises(ObservationError, match="no room"):
        col.reserve("inv-3")
    for inv in ("inv-1", "inv-2"):
        col.observe("operation", invocation_id=inv, status="admitted", reserved=True)
    check = _clean(col, limits)
    assert len(col.stream) == 3
    assert (check.contrary, check.missing) == ((), ())


def test_d76_a_failed_observation_keeps_its_reservation() -> None:
    limits = Limits(max_observation_bytes=1500, max_stream_bytes=3 * 1500 + 10)
    col, _, _ = _world(limits)
    col.reserve("inv-1")
    with pytest.raises(ObservationError):
        col.observe("operation", invocation_id="inv-1", status="admitted",
                    payload={"blob": "y" * 5000}, reserved=True)  # fmt: skip
    assert col.outstanding == frozenset({"inv-1"})  # still held, still counted
    col.reserve("inv-2")
    with pytest.raises(ObservationError, match="byte capacity"):
        col.reserve("inv-3")
    col.observe("operation", invocation_id="inv-1", status="admitted", reserved=True)
    col.observe("operation", invocation_id="inv-2", status="admitted", reserved=True)
    assert col.outstanding == frozenset()
    check = _clean(col, limits)
    assert (check.contrary, check.missing) == ((), ())


def test_d76_an_unobserved_reservation_at_the_seal_is_never_clean() -> None:
    col, _, _ = _world()
    col.reserve("inv-1")
    col.reserve("inv-lost")
    col.observe("operation", invocation_id="inv-1", status="admitted", reserved=True)
    check = _clean(col)
    assert any("never observed" in r for r in check.contrary)
    assert col.stream[-1].payload["unobserved"] == ["inv-lost"]


def test_d76_authorization_termination_plus_capacity() -> None:
    """Combined: a failure before the dispatch closes the authorization,
    keeps it single-use and releases exactly its own capacity."""
    limits = Limits(max_observation_bytes=4096, max_stream_bytes=3 * 4096)
    col, m, b = _world(limits)
    a = _auth("inv-1")
    with pytest.raises(RuntimeError):
        _call(col, m, lambda: (_ for _ in ()).throw(RuntimeError("before dispatch")), a)
    assert (m.active, col.outstanding, b.reserved) == (None, frozenset(), [])
    obs = _call(col, m, lambda: (b.reserve("r2"), {})[1], _auth("inv-2"))
    assert obs.status == "admitted"
    assert b.reserved == ["r2"]
    with pytest.raises(ObservationError):
        _call(col, m, lambda: (b.reserve("r3"), {})[1], a)
    check = _clean(col, limits)
    assert check.contrary == ()
    assert [o.status for o in check.valid] == ["unknown", "admitted"]


# ---------------------------------------------------------------- D75C-06 (shared)


def test_d76_a_retrospective_start_in_an_advancing_stream_is_accepted() -> None:
    """D75C-06: an observation recorded later whose interval began earlier
    (a lifecycle) is chronological; a recording that goes back is not."""
    now = itertools.count(1_000_000, 1_000_000)
    col, _, _ = _world(clock=now.__next__)
    started = col.observe("operation", invocation_id="inv-1", status="completed").started_ns
    col.observe("operation", invocation_id="inv-2", status="completed")
    col.observe("lifecycle", invocation_id="lifecycle:x", status="completed",
                started_ns=started - 1)  # fmt: skip
    check = _clean(col)
    assert (check.contrary, check.missing) == ((), ())
    back = resign(check.valid[1], TRUST, completed_ns=check.valid[0].completed_ns - 1,
                  started_ns=check.valid[0].completed_ns - 1)  # fmt: skip
    from support.e6_observations import reseal

    stream = reseal((check.valid[0], back, check.valid[2], col.stream[-1]), TRUST)
    bad = verify_stream(stream, TRUST, BINDING, 0)
    assert any("recorded before" in r for r in bad.contrary)


def test_d76_the_collector_refuses_impossible_times() -> None:
    now = itertools.count(1_000_000, 1_000_000)
    col, _, _ = _world(clock=now.__next__)
    col.observe("operation", invocation_id="inv-1", status="completed")
    with pytest.raises(ObservationError, match="time"):
        col.observe("lifecycle", invocation_id="lifecycle:f", status="completed",
                    completed_ns=10**15)  # fmt: skip
    with pytest.raises(ObservationError, match="time"):
        col.observe("lifecycle", invocation_id="lifecycle:g", status="completed",
                    started_ns=10**15)  # fmt: skip


# ---------------------------------------------------------------- D75-C 04a: bounded parse


@pytest.fixture
def p1(tmp_path: Path) -> Iterator[tuple[Any, Any]]:
    with harness.SyntheticP1.make(tmp_path / "p1", 1) as world:
        yield world, world.snapshot(tmp_path / "final.db")


def test_d76_deep_nesting_is_refused_before_parsing(tmp_path: Path, p1: Any) -> None:
    _, snap = p1
    for text in (b"[" * 200_000 + b"]" * 200_000, b'{"a":' * 5_000 + b"1" + b"}" * 5_000):
        with pytest.raises(P1EvidenceError, match="nest"):
            from_dump(text, tmp_path / f"deep-{len(text)}.db", snap.tenant_id)
        assert not (tmp_path / f"deep-{len(text)}.db").exists()


def test_d76_brackets_inside_text_are_data(tmp_path: Path, p1: Any) -> None:
    _, snap = p1
    doc = json.loads(dump(snap.path))
    assert doc["tables"]  # a real snapshot
    text = json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()
    rebuilt = from_dump(text, tmp_path / "same.db", snap.tenant_id)
    assert rebuilt.digest == snap.digest
    from support import e6_p1_journal as pj

    assert pj.nesting_depth(b'["[[[[[[[[", "]]]]]]"]') == 1
    assert pj.nesting_depth(b'[{"a": "\\"[[["}]') == 2


def test_d76_synthetic_runs_leave_no_sqlite_connection_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The SQLite ResourceWarning (Python 3.13, D75-C) is a real lifecycle
    defect of the synthetic P1 world: its journal connection was never
    closed. Every connection a run opens is closed when it returns."""
    import sqlite3

    opened: list[sqlite3.Connection] = []
    real = sqlite3.connect

    def connect(*args: Any, **kwargs: Any) -> sqlite3.Connection:
        conn: sqlite3.Connection = real(*args, **kwargs)
        opened.append(conn)
        return conn

    monkeypatch.setattr(sqlite3, "connect", connect)
    harness.population_run(tmp_path / "ds", dynamic=1)
    with harness.SyntheticP1.make(tmp_path / "p1", 1) as world:
        world.snapshot(tmp_path / "s.db")
    assert opened
    still_open = []
    for conn in opened:
        try:
            conn.execute("SELECT 1")
        except sqlite3.ProgrammingError:
            continue  # closed
        still_open.append(conn)
    assert still_open == []


# ---------------------------------------------------------------- D75-C 06: canonical types


class Small(enum.IntEnum):
    ONE = 1


class Word(str):
    pass


def test_d76_declared_equivalences_are_explicit() -> None:
    from support.e6_observations import CANONICAL_TYPES

    assert CANONICAL_TYPES["sequence"] == ("list", "tuple")
    assert CANONICAL_TYPES["set"] == ("set", "frozenset")
    assert digest((1, 2)) == digest([1, 2])  # one JSON array: export/replay stable
    assert digest(frozenset({1})) == digest({1})
    assert digest([1, 2]) == digest(json.loads(json.dumps((1, 2))))


@pytest.mark.parametrize("value", [Small.ONE, Word("x"), {"k": Small.ONE}, [Word("y")]])
def test_d76_enums_and_scalar_subclasses_are_refused(value: Any) -> None:
    """D75-C 06b: an IntEnum and an int had one form."""
    with pytest.raises(ObservationError, match="unsupported"):
        canonical(value)
    assert digest(1) != digest(True)


def test_d76_dataclass_and_identity_types_are_module_qualified() -> None:
    """D75-C 06c: two dataclass types with one name had one form."""
    a = dataclasses.make_dataclass("Same", [("v", int)], module="m.one")
    b = dataclasses.make_dataclass("Same", [("v", int)], module="m.two")
    assert digest(a(1)) != digest(b(1))

    def ident(cls_module: str) -> Any:
        ns = {"__module__": cls_module, "evidence_identity": lambda self: "x"}
        return type("Source", (), ns)()

    assert digest(ident("m.one")) != digest(ident("m.two"))


def test_d76_internal_forms_cannot_come_from_input() -> None:
    """D75-C 06e/06f: internal objects in the input bypassed the checks or
    forged a tag key."""
    import support.e6_observations as obs

    for name in ("_Raw", "_Fields"):
        assert not hasattr(obs, name)  # no internal value type is reachable
    forged = {"\x00t": "bytes", "len": 1, "sha256": "0" * 64}
    assert digest(forged) != digest(b"x")
    with pytest.raises(ObservationError, match="unsupported"):
        canonical(types.SimpleNamespace(value=float("nan")))


# ---------------------------------------------------------------- D75C-02 / 05: authority


def _identity(spec: e6.RunSpec) -> TrustAnchor:
    return TrustAnchor("f" * 40, spec.execution_sha, spec.digest)


@pytest.fixture
def stub_replay(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """A STAND-IN for the independent replay (it lives with the export code
    on B): it copies the exported main record into the authority's working
    directory and returns the evidence bound to that copy. It exercises the
    AUTHORITY's ownership, binding and lifetime only."""
    state: dict[str, Any] = {}

    def replay_export(directory: Path, *, workdir: Path, **kw: Any) -> Any:
        state.update(kw, directory=directory, workdir=workdir)
        for name in RECORD_FILES:
            shutil.copyfile(directory / name, workdir / name)
        evidence = dataclasses.replace(
            state["evidence"], record_path=workdir / "deadline-supervisor.log"
        )
        ok = types.SimpleNamespace(integrity=True, completeness=True, authenticity=True)
        return types.SimpleNamespace(
            assessment=ok, verdict=e6.Verdict(e6.PASS, ()), evidence=evidence
        )

    def decode_export(directory: Path, **kw: Any) -> Any:
        # D125b-1 1: the fixed decoder the authority writes the run's values
        # with (the stand-in: the run's evidence and the authority's record)
        return dataclasses.replace(state["evidence"], preflight_ledger=dict(kw["preflight_ledger"]))

    module = types.ModuleType("d76_stub_replay")
    module.replay_export = replay_export  # type: ignore[attr-defined]
    module.decode_export = decode_export  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "d76_stub_replay", module)
    monkeypatch.setattr(trust, "REPLAY_MODULE", "d76_stub_replay")
    return state


@pytest.fixture
def authority(tmp_path: Path, stub_replay: dict[str, Any]) -> dict[str, Any]:
    spec, evidence, _ = harness.population_run(tmp_path / "ds")
    stub_replay["evidence"] = evidence
    export = tmp_path / "export"
    export.mkdir()
    for name in RECORD_FILES:
        shutil.copyfile(evidence.record_path.parent / name, export / name)
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    data = trust.runspec_input(spec)
    (inputs / trust.RUNSPEC_INPUT).write_bytes(data)
    os.chmod(inputs / trust.RUNSPEC_INPUT, 0o444)
    root = tmp_path / "authority"
    root.mkdir(mode=0o700)
    launcher = trust.SyntheticLauncher(
        ANCHOR, record_key=dsw.DS_KEY, evidence_root=root, max_retained=2
    )
    grant = launcher.grant(_identity(spec), harness.SYNTHETIC_TRUST, {trust.RUNSPEC_INPUT: data})
    launcher.ledger.retain(spec.run_id, "d" * 64)
    return {"spec": spec, "launcher": launcher, "grant": grant, "inputs": inputs,
            "export": export, "root": root, "evidence": evidence}  # fmt: skip


@pytest.fixture
def launcher_authority(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """D123 (W-C3a, W62 D-1): the authority over the TRUSTED LAUNCHER, for
    the tests below that observe the retained evidence through a formal
    acceptance (with the synthetic owner anchor it ends at
    ``E6_NO_TRUSTED_LAUNCHER`` before the evidence is used). The D76 dict
    shape (``e6_formal_authority``); ``_verify``/``_formal`` take it too."""
    from support import e6_formal_authority as fa

    return fa.make_authority(tmp_path, monkeypatch, {})


def _verify(a: dict[str, Any], **kw: Any) -> trust.VerifiedRun:
    if "world" in a:  # D123: the launcher authority
        from support import e6_formal_authority as fa

        return fa.verify(a, **kw)
    bundle: trust.VerifiedRun = a["launcher"].verify_run(
        kw.pop("grant", a["grant"]), run_id=a["spec"].run_id, input_root=a["inputs"],
        export_dir=a["export"], **kw,
    )  # fmt: skip
    return bundle


def _formal(a: dict[str, Any], bundle: Any) -> e6.Verdict:
    if "world" in a:  # D123: the launcher authority
        from support import e6_formal_authority as fa

        return fa.formal(a, bundle)
    return trust.formal_acceptance(
        a["spec"], bundle, anchor=ANCHOR, collector=harness.SYNTHETIC_TRUST,
        ledger=a["launcher"].ledger,
    )  # fmt: skip


def test_d76_the_authority_owns_its_ledger_key_and_collector() -> None:
    """D75-C 05a: a caller-built ledger, key or collector cannot be handed in."""
    import inspect

    params = set(inspect.signature(trust.SyntheticLauncher.verify_run).parameters)
    assert params == {"self", "grant", "run_id", "input_root", "export_dir"}


def test_d76_the_granted_runspec_is_the_approved_spec(authority: Any) -> None:
    """D75-C 05b: an unrelated granted input was accepted."""
    a = authority
    for name, data in ((trust.RUNSPEC_INPUT, b'{"unrelated": true}'), ("other.json", b"{}")):
        inputs = a["inputs"].parent / f"inputs-{name}"
        inputs.mkdir()
        (inputs / name).write_bytes(data)
        os.chmod(inputs / name, 0o444)
        grant = a["launcher"].grant(_identity(a["spec"]), harness.SYNTHETIC_TRUST, {name: data})
        with pytest.raises(trust.TrustError, match="RunSpec"):
            a["launcher"].verify_run(grant, run_id=a["spec"].run_id, input_root=inputs,
                                     export_dir=a["export"])  # fmt: skip
    assert list(a["root"].iterdir()) == []  # nothing retained for a refused bundle


def test_d76_evidence_of_another_spec_is_refused(authority: Any, stub_replay: Any) -> None:
    a = authority
    other = [resign(o, harness.SYNTHETIC_TRUST, spec_digest="0" * 64)
             for o in a["evidence"].observations]  # fmt: skip
    stub_replay["evidence"] = dataclasses.replace(a["evidence"], observations=tuple(other))
    with pytest.raises(trust.TrustError, match="approved spec"):
        _verify(a)


def test_d76_verified_evidence_is_retained_and_bound_by_content(
    launcher_authority: Any,
) -> None:
    """D75C-02 counterexample: the replay's directory was deleted when the
    bundle was returned, and the same path with other bytes still matched.
    D123: over the trusted launcher (W62 D-1); a bundle is accepted once
    (D-8), so the same path with other bytes is shown on a second bundle
    (it was the first one, accepted again)."""
    a = launcher_authority
    bundle = _verify(a)
    record = Path(bundle.evidence.record_path)
    assert record.is_file()
    assert Path(bundle.evidence_dir) in record.parents
    assert Path(bundle.evidence_dir).parent == a["root"]
    assert dict(bundle.retained)["deadline-supervisor.log"] == trust.sha256_file(record)
    verdict = _formal(a, bundle)
    assert verdict.result == e6.UNCONFIRMED, verdict.reasons  # the evidence accepted, then:
    assert verdict.reasons == ("synthetic provenance never qualifies",)
    bundle = _verify(a)
    record = Path(bundle.evidence.record_path)
    os.chmod(record, 0o644)
    data = bytearray(record.read_bytes())
    data[-2] ^= 0x01
    record.write_bytes(bytes(data))  # same path, other bytes
    changed = _formal(a, bundle)
    assert changed.result == e6.FAIL
    assert "retained evidence" in changed.reasons[0]


def test_d76_missing_or_released_evidence_is_never_accepted(launcher_authority: Any) -> None:
    a = launcher_authority  # D123: over the trusted launcher (W62 D-1)
    bundle = _verify(a)
    os.remove(bundle.evidence.record_path)
    assert _formal(a, bundle).result == e6.FAIL
    second = _verify(a)
    assert a["launcher"].release(second) is True
    assert not Path(second.evidence_dir).exists()
    released = _formal(a, second)
    assert released.result == e6.FAIL
    assert "retained evidence" in released.reasons[0]
    assert a["launcher"].release(second) is False


def test_d76_the_retained_evidence_has_a_bounded_lifetime(launcher_authority: Any) -> None:
    a = launcher_authority  # D123: over the trusted launcher (W62 D-1)
    first, _ = _verify(a), _verify(a)
    with pytest.raises(trust.TrustError, match="retains"):
        _verify(a)  # max_retained=2: release before verifying more
    a["launcher"].release(first)
    third = _verify(a)
    a["launcher"].close()
    assert list(a["root"].iterdir()) == []
    assert _formal(a, third).result == e6.FAIL


def test_d76_the_evidence_used_is_the_evidence_verified(authority: Any) -> None:
    a = authority
    bundle = _verify(a)
    other = dataclasses.replace(
        bundle.evidence, record_path=a["export"] / "deadline-supervisor.log"
    )
    swapped = dataclasses.replace(bundle, evidence=other)
    verdict = _formal(a, swapped)
    assert verdict.result == e6.FAIL
