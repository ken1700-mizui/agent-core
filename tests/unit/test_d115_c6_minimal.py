"""D115 (W-C2): the minimal C6 -- the verified bytes are used inside one process.

Property tests for ``support.e6_c6`` (OD-87-7(a)), written BEFORE the module.
The plan is W49 (``dev/plan-c-sg1`` 541067b) 2.3 stages 1-13 without stage 6's
memfd and without the cross-process part (H-14); OD-87-3 option A (immutable
``bytes`` in the process), OD-87-5 (the stage-12 digest is a detection
layer), OD-87-8 (a WAL-free checkpointed image; the expected head from the DS
record), OD-87-9 (a second or concurrent consumption is refused at once).

Properties (D95 7.4, D99): S-C6-1, 3 (the 2.3 form), 4 (in-process), 5-12,
14, 15, and S-C6-16..20 inherited from C6-A; plus the stage-1 launcher gate,
the stage-3 lock identity (C3) and the C2 refusals (N1-9).

Everything is synthetic. The fixture's DS record holds no ``p1_journal_head``
event (D117, the D116 decision 2: the real DS writes none); since D116 (W3,
the D115 decision 1) C6 does not read one: the expected head comes from the
trusted launcher's operation record, where the authority confirmed the P1
journal head it read itself after the run (``confirm_journal_head``; the
fixture's producer journal stands for P1's). Injection uses
``sys.monitoring``. Every test runs on UID 1000 and 0.
"""

from __future__ import annotations

import copy
import fcntl
import gc
import hashlib
import importlib
import inspect
import os
import pickle
import sqlite3
import sys
import tempfile
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

from agent_core.adapters.sqlite_journal import SqliteJournal
from agent_core.adapters.system import OsRandomSource, SystemClock
from agent_core.types.ids import RunId
from agent_core_supervisor.diagnostic import DiagnosticWriter, RequiredObservation
from agent_core_supervisor.record import FileIdentity, OwnershipPolicy, SupervisorRecord
from prototypes.c6_foundation.foundation import (
    AcquisitionPolicy,
    Budget,
    ClaimStatus,
    OwnershipRegistry,
    Resource,
)
from support import builders as b
from support import e6_harness as harness
from support import e6_launcher as lm
from support import e6_trust as trust
from support import supervisor_world as dsw
from support.e6_identity import TrustAnchor
from support.fakes import append_next

RKEY = b"d115-record-key-0123456789abcdef"  # synthetic DS record key
DKEY = b"d115-diagnostic-key-0123456789ab"  # synthetic DS diagnostic key
RECORD = "ds.log"
JOURNAL = "p1-journal.db"
LOCK = RECORD + ".lock"
FILES = (RECORD, RECORD + ".head", RECORD + ".diag", RECORD + ".diag.head", JOURNAL)
REQ = (RequiredObservation("removal", "r-0", None),)
TENANT = str(b.TENANT)
BIG = 1 << 22
DEADLINE = 1_000_000
OWNER_KEY = bytes(range(32))
NOW = 1_000_000_000_000
HOUR = 3600 * 10**9
HARNESS = 65534 if os.geteuid() != 65534 else 65533
V_SHA = "f" * 40


@pytest.fixture
def c6() -> ModuleType:
    """The C6 module (absent before D115: every test using it fails)."""
    return importlib.import_module("support.e6_c6")


# ---------------------------------------------------------------- fixtures


class Ticks:
    """A synthetic clock in ticks; ``step`` advances it on every reading."""

    def __init__(self, t: int = 0, step: int = 0) -> None:
        self.t, self.step = t, step

    def now(self) -> int:
        value = self.t
        self.t += self.step
        return value


def _fds() -> int:
    return len(os.listdir("/proc/self/fd"))


def _image(producer: Path, events: int) -> bytes:
    """A WAL-free checkpointed image (``VACUUM INTO`` through a read-only
    connection) of a producer journal with ``events`` events."""
    producer.mkdir(mode=0o700, exist_ok=True)
    path = producer / "journal.db"
    journal = SqliteJournal.open(path, clock=SystemClock(), random=OsRandomSource())
    try:
        run = b.new_id(RunId)
        for n in range(events):
            append_next(
                journal, b.event_draft(owner_epoch=journal.owner_epoch, run_id=run if n else None)
            )
        dest = producer / f"image-{events}.db"
        src = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, isolation_level=None)
        try:
            src.execute("VACUUM INTO ?", (str(dest),))
        finally:
            src.close()
    finally:
        journal.close()
    return dest.read_bytes()


def _head(image: bytes) -> tuple[int, str]:
    snap = SqliteJournal.open_verified_bytes(image, max_bytes=BIG)
    try:
        head = snap.verify_tenant(b.TENANT)
        assert head is not None
        return head.tenant_seq, str(head.head_hash)
    finally:
        snap.close()


def _write(path: Path, data: bytes, mode: int = 0o600) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        os.write(fd, data)
    finally:
        os.close(fd)
    os.chmod(path, mode)


def forged_head_event(image: bytes) -> dict[str, Any]:
    """A DS event declaring ``image``'s head: the real DS does not write it
    (D116 decision 2); a test adds it as what the judged side could write."""
    seq, digest = _head(image)
    return {"kind": "p1_journal_head", "journal": JOURNAL, "tenant": TENANT,
            "tenant_seq": seq, "head_hash": digest}  # fmt: skip


def build_source(
    root: Path,
    *,
    events: int = 3,
    image: bytes | None = None,
    head_events: list[dict[str, Any]] | None = None,
    diag_target: str = "r-0",
) -> Path:
    """The retained evidence directory: the DS record, its head and lock, the
    diagnostic and its head, and the P1 journal image (synthetic). The DS
    record holds no ``p1_journal_head`` event unless ``head_events`` gives one
    (D117)."""
    d = root / "retained"
    d.mkdir(mode=0o700, parents=True)
    data = image if image is not None else _image(root / "producer", events)
    _write(d / JOURNAL, data)
    record = SupervisorRecord.create(d / RECORD, RKEY)
    try:
        # D117 (D116 decision 2): the real DS writes no ``p1_journal_head``
        # event, so neither does the fixture; a test that wants one (what the
        # judged side could write) passes it as ``head_events``
        for event in head_events if head_events is not None else ():
            record.append(event)
    finally:
        record.close()
    rid, _, _ = SupervisorRecord.verify_bytes(
        (d / RECORD).read_bytes(), (d / (RECORD + ".head")).read_bytes(), RKEY,
        max_record_bytes=BIG, max_head_bytes=4096, max_lines=1000,
    )  # fmt: skip
    w = DiagnosticWriter(d / RECORD, DKEY, rid, start_thread=False)
    w.begin("s1", required=list(REQ))
    w.submit("removal", site="t", target=diag_target, result="removed_by_ds", start_ns=1,
             return_ns=2)  # fmt: skip
    w.seal("s1")
    assert w.run_pending()
    assert w.close()
    assert w.failed is None
    return d


def inventory(c6: ModuleType, d: Path) -> Any:
    entries = {}
    for name in sorted(os.listdir(d)):
        if name == LOCK:
            continue
        data = (d / name).read_bytes()
        entries[name] = c6.InventoryEntry(len(data), hashlib.sha256(data).hexdigest())
    return c6.RetainedInventory(
        entries=entries,
        directory=FileIdentity.of(os.stat(d)),
        lock=FileIdentity.of(os.stat(d / LOCK)),
    )


def policy(**over: Any) -> AcquisitionPolicy:
    limits = {r: BIG for r in Resource}
    limits.update({Resource.TRAVERSAL_DEPTH: 1, Resource.SCANS: 8, Resource.SQLITE_UNITS: 16,
                   Resource.INVENTORY_ENTRIES: 64})  # fmt: skip
    reserve = {r: 0 for r in Resource}
    reserve.update({Resource.SCANS: 2})
    limits.update(over.pop("limits", {}))
    reserve.update(over.pop("reserve", {}))
    return AcquisitionPolicy(
        limits=limits, cleanup_reserve=reserve, deadline=over.pop("deadline", DEADLINE)
    )


def config(c6: ModuleType, s: SimpleNamespace, **over: Any) -> Any:
    args: dict[str, Any] = {
        "ownership": OwnershipPolicy(uid=os.geteuid(), forbidden_mode=0o077),
        "limits": c6.Limits(
            max_record_bytes=BIG,
            max_head_bytes=4096,
            max_lines=1000,
            max_diagnostic_bytes=BIG,
            max_required=64,
            max_journal_bytes=BIG,
            max_entries=64,
        ),
        "record_key": RKEY,
        "diagnostic_key": DKEY,
        "query": c6.DiagnosticQuery(scope="s1", required=REQ),
        "acquisition": policy(),
        "clock": s.clock,
        "registry": s.registry,
    }
    args.update(over)
    return c6.Config(**args)


class _Identity:
    def __call__(self, anchor: TrustAnchor) -> None:
        return None


def _launcher(tmp: Path, name: str) -> tuple[Any, Any, Callable[[str], Any]]:
    spec, _, _ = harness.population_run(tmp / f"ds-{name}")
    inputs = tmp / f"inputs-{name}"
    inputs.mkdir()
    files = {lm.RUNSPEC_INPUT: trust.runspec_input(spec)}
    for n, content in files.items():
        (inputs / n).write_bytes(content)
        os.chmod(inputs / n, 0o444)
    store = tmp / f"authority-{name}"
    store.mkdir(mode=0o700)
    _write(store / "owner.key", OWNER_KEY, 0o400)
    evidence = tmp / f"evidence-{name}"
    evidence.mkdir(mode=0o700)
    owner = lm.OwnerAuthority(f"anchor-{name}", OWNER_KEY)
    homes = tmp / f"p1-homes-{name}"
    homes.mkdir(mode=0o700)
    launcher = lm.TrustedLauncher.open(
        store / "owner.key", anchor_id=f"anchor-{name}", harness_uid=HARNESS,
        identity=_Identity(), is_revoked=owner.is_revoked, clock_ns=lambda: NOW,
        record_key=dsw.DS_KEY, evidence_root=evidence, p1_root=homes,
        run_units=lambda launch_id: {"p1": "inactive", "p2": "inactive"},
    )  # fmt: skip

    def launch(launch_id: str) -> Any:
        permit = owner.authorize(
            launch_id=launch_id, issued_ns=NOW - 10, not_after_ns=NOW + HOUR,
            identity=TrustAnchor(V_SHA, spec.execution_sha, spec.digest),
            collector_id=f"collector-{name}", provenance="synthetic", inputs=files,
        )  # fmt: skip
        return launcher.launch(permit, inputs)

    return launcher, launch(f"launch-{name}"), launch


def _producer(root: Path) -> Path:
    """The P1 journal ``build_source`` made the image from (synthetic P1)."""
    return root / "producer" / "journal.db"


def confirm(s: SimpleNamespace, launch: Any, producer: Path, journal: str = JOURNAL) -> Any:
    """D116 (W3): after the run, the authority reads the P1 journal head
    itself and records it for the launch (the expected head of C6). D118
    (Q02-F3): from its own layout (``p1_root/<launch id>/<journal>``), where
    the producer journal is copied first (synthetic P1's home)."""
    home = s.launcher._p1_root / launch.launch_id
    home.mkdir(mode=0o700, exist_ok=True)
    for suffix in ("", "-wal"):
        if Path(f"{producer}{suffix}").exists():
            (home / f"{journal}{suffix}").write_bytes(Path(f"{producer}{suffix}").read_bytes())
    return s.launcher.confirm_journal_head(launch, journal=journal, tenant=TENANT)


@pytest.fixture
def s(tmp_path: Path, c6: ModuleType) -> Iterator[SimpleNamespace]:
    launcher, launch, again = _launcher(tmp_path, "main")
    ns = SimpleNamespace(
        tmp=tmp_path, launcher=launcher, launch=launch, again=again, clock=Ticks(),
        registry=OwnershipRegistry(), fds=[], dirs={}, launches={},
    )  # fmt: skip
    ns.d = build_source(tmp_path / "src")
    confirm(ns, launch, _producer(tmp_path / "src"))
    ns.launches[ns.d] = launch
    ns.inv = inventory(c6, ns.d)
    yield ns
    for fd in ns.fds:
        os.close(fd)
    launcher.close()


def dir_fd(s: SimpleNamespace, d: Path | None = None) -> int:
    fd = os.open(d or s.d, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    s.fds.append(fd)
    return fd


def pipeline(c6: ModuleType, s: SimpleNamespace, **over: Any) -> Any:
    d = over.pop("d", None)
    return c6.Pipeline(
        over.pop("anchor", s.launcher.anchor),
        over.pop("launch", s.launches.get(d or s.d, s.launch)),  # the launch of that source
        over.pop("dir_fd", None) or dir_fd(s, d),
        over.pop("inventory", s.inv),
        over.pop("layout", c6.Layout(record=RECORD, journals=(c6.JournalEntry(JOURNAL, TENANT),))),
        over.pop("config", None) or config(c6, s, **over),
    )


def _use_all(lease: Any) -> dict[str, Any]:
    out: dict[str, Any] = {name: lease.bytes(name) for name in FILES}
    out["events"] = lease.events()
    out["rows"] = lease.diagnostic_rows()
    with lease.journal(JOURNAL) as snap:
        out["epoch"], out["instance"] = snap.owner_epoch, snap.instance_id
        out["journal_head"] = snap.verify_tenant(b.TENANT)
    return out


def _lock_is_free(d: Path) -> bool:
    fd = os.open(d / LOCK, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(fd, fcntl.LOCK_UN)
        return True
    except BlockingIOError:
        return False
    finally:
        os.close(fd)


class Monitor:
    """``sys.monitoring`` LINE injection in one code object at the first line
    containing ``marker`` (the D114 pattern)."""

    def __init__(self, func: Callable[..., Any], marker: str, nth: int = 0) -> None:
        self.code = func.__code__
        lines, start = inspect.getsourcelines(func)
        hits = [start + i for i, text in enumerate(lines) if marker in text]
        assert hits, f"no line with {marker!r} in {func.__qualname__}"
        self.line = hits[nth]
        self.action: Callable[[], None] = lambda: None
        self.only: set[threading.Thread] | None = None
        self.calls = 0

    def __enter__(self) -> Monitor:
        mon = sys.monitoring
        self.tool = next(i for i in range(6) if mon.get_tool(i) is None)
        mon.use_tool_id(self.tool, "d115")

        def on_line(code: Any, line: int) -> Any:
            if (
                code is self.code
                and line == self.line
                and (self.only is None or threading.current_thread() in self.only)
            ):
                self.calls += 1
                self.action()
            return None

        mon.register_callback(self.tool, mon.events.LINE, on_line)
        mon.set_local_events(self.tool, self.code, mon.events.LINE)
        return self

    def __exit__(self, *exc: object) -> None:
        mon = sys.monitoring
        mon.set_local_events(self.tool, self.code, 0)
        mon.register_callback(self.tool, mon.events.LINE, None)
        mon.free_tool_id(self.tool)


def _raise(exc: BaseException) -> Callable[[], None]:
    def go() -> None:
        raise exc

    return go


_OPENS: list[str] = []
_WATCH = threading.local()


def _audit(event: str, args: tuple[Any, ...]) -> None:
    if getattr(_WATCH, "on", False) and event == "open":
        _OPENS.append(repr(args[:1]))


sys.addaudithook(_audit)


# ---------------------------------------------------------------- the path (S-C6-1, 15)


def test_the_environment_is_recorded() -> None:
    print(f"\nD115 euid={os.geteuid()} sqlite={sqlite3.sqlite_version}")


def test_s1_the_happy_path_runs_stages_1_to_13_in_order(c6: ModuleType, s: Any) -> None:
    before = _fds()
    p = pipeline(c6, s)
    assert p.state is None
    assert p.history == ()
    evidence = p.verify()
    st = c6.State
    linear = [st.INPUT_ACCEPTED, st.BUDGETED, st.SOURCE_RETAINED, st.PROVENANCE_BOUND,
              st.ACQUIRED, st.BOUND, st.VERIFIED, st.ISSUED]  # fmt: skip
    assert list(p.history) == linear
    outcome = p.consume(evidence, _use_all)
    assert outcome.accepted is True
    assert outcome.reason == ""
    assert list(p.history) == [
        *linear,
        st.LEASED,
        st.IN_USE,
        st.POST_VERIFIED,
        st.DISPOSING,
        st.DISPOSED,
        st.ACCEPTED,
    ]
    assert outcome.state is st.ACCEPTED
    assert outcome.cleanup_confirmed is True
    result = outcome.result
    for name in FILES:
        assert result[name] == (s.d / name).read_bytes()
    assert result["events"] == []  # the DS writes no head event (D117)
    assert result["rows"]
    assert result["journal_head"].tenant_seq == 3
    assert _fds() == before + 1  # only the test's own directory descriptor
    assert _lock_is_free(s.d)
    assert s.registry.held() == ()
    trace = list(p.trace)
    order = ["launch", "budget", "claim_prepared", "claim_committed", "lock", "provenance",
             "acquired", "digests", "inventory", "C1", "C4", "C5:" + JOURNAL, "issued",
             "leased", "post_verified", "lease_end", "disposal_authority", "unlock",
             "claim_released"]  # fmt: skip
    assert [t for t in trace if t in order] == order


STAGE_FUNCS = ["_stage1", "_stage2", "_stage3", "_stage4", "_stage5", "_stage6", "_stage7",
               "_stage8", "_stage9"]  # fmt: skip
# the line each stage completes on (stage 6 has no state of its own: no memfd)
MARKER = {name: "self._move(" for name in STAGE_FUNCS} | {"_stage6": '"digests"'}


@pytest.mark.parametrize("stage", STAGE_FUNCS)
@pytest.mark.parametrize("kind", ["error", "interrupt"])
def test_s1_no_descriptor_lock_or_claim_is_left_on_any_failure(
    c6: ModuleType, s: Any, stage: str, kind: str
) -> None:
    p = pipeline(c6, s)
    before = _fds()
    func = getattr(c6.Pipeline, stage)
    exc: BaseException = RuntimeError("injected") if kind == "error" else KeyboardInterrupt()
    with Monitor(func, MARKER[stage]) as m:
        m.action = _raise(exc)
        if kind == "error":
            with pytest.raises(c6.C6RefusedError) as info:
                p.verify()
            assert info.value.outcome.accepted is False
        else:
            with pytest.raises(KeyboardInterrupt):
                p.verify()
    assert _fds() == before
    assert _lock_is_free(s.d)
    assert s.registry.held() == ()
    assert p.history[-1] is c6.State.REJECTED
    assert c6.State.ISSUED not in p.history
    assert p.budget is None or p.budget.outstanding() == 0


def test_s1_consumers_cannot_receive_the_provisional_acquisition(c6: ModuleType, s: Any) -> None:
    with pytest.raises(TypeError):
        c6.VerifiedEvidence()
    with pytest.raises(TypeError):
        c6.Lease()
    p = pipeline(c6, s)
    evidence = p.verify()
    seen: list[Any] = []

    def use(lease: Any) -> None:
        stack, found = [evidence, lease], set()
        while stack:
            obj = stack.pop()
            if id(obj) in found or isinstance(obj, (type, ModuleType)):
                continue
            found.add(id(obj))
            if type(obj).__name__ == "_Provisional":
                seen.append(obj)
            if isinstance(obj, c6.Pipeline):
                continue  # the pipeline is the authority, not the consumer's view
            stack.extend(r for r in gc.get_referents(obj) if not isinstance(r, c6.Pipeline))
        for name in dir(lease):
            if not name.startswith("__"):
                value = getattr(lease, name)
                if type(value).__name__ == "_Provisional":
                    seen.append(value)

    assert p.consume(evidence, use).accepted
    assert seen == []


# ---------------------------------------------------------------- stage 1 (C6-D issuance)


def test_stage1_only_a_live_launcher_anchor_and_its_own_launch_start(
    c6: ModuleType, s: Any
) -> None:
    synthetic = trust.OwnerAnchor("anchor-synthetic", b"synthetic-owner-anchor-key-d115")
    other_launcher, other_launch, _ = _launcher(s.tmp, "other")
    try:
        cases = {
            "synthetic": dict(anchor=synthetic),
            "foreign-launch": dict(launch=other_launch),
            "foreign-anchor": dict(anchor=other_launcher.anchor),
            "not-a-launch": dict(launch=object()),
        }
        for name, over in cases.items():
            p = pipeline(c6, s, **over)
            with pytest.raises(c6.C6RefusedError, match="E6_C6_LAUNCH") as info:
                p.verify()
            assert info.value.outcome.accepted is False, name
            assert c6.State.BUDGETED not in p.history, name
    finally:
        other_launcher.close()
    closed_launcher, closed_launch, _ = _launcher(s.tmp, "closed")
    closed_launcher.close()
    p = pipeline(c6, s, anchor=closed_launcher.anchor, launch=closed_launch)
    with pytest.raises(c6.C6RefusedError, match="E6_C6_LAUNCH"):
        p.verify()
    assert _lock_is_free(s.d)
    assert s.registry.held() == ()


# ---------------------------------------------------------------- S-C6-3 (the used bytes)


def test_s3_the_used_bytes_are_the_verified_bytes(c6: ModuleType, s: Any) -> None:
    p = pipeline(c6, s)
    evidence = p.verify()
    for name in FILES:
        assert evidence.digest(name) == s.inv.entries[name].sha256

    def use(lease: Any) -> None:
        for name in FILES:
            data = lease.bytes(name)
            assert type(data) is bytes
            assert data is lease.bytes(name)
            assert hashlib.sha256(data).hexdigest() == s.inv.entries[name].sha256
            assert lease.digest(name) == s.inv.entries[name].sha256

    assert p.consume(evidence, use).accepted


def test_s3_no_path_is_opened_during_consumption(c6: ModuleType, s: Any) -> None:
    p = pipeline(c6, s)
    evidence = p.verify()

    def use(lease: Any) -> dict[str, Any]:
        _OPENS.clear()
        _WATCH.on = True
        try:
            return _use_all(lease)
        finally:
            _WATCH.on = False

    assert p.consume(evidence, use).accepted
    assert _OPENS == []


@pytest.mark.parametrize("how", ["rename", "in-place", "directory"])
def test_s3_replacing_the_source_after_verification_does_not_reach_the_use(
    c6: ModuleType, s: Any, how: str
) -> None:
    """N1-1, N1-2, N1-3: the use keeps the verified bytes; stage 12 detects."""
    p = pipeline(c6, s)
    evidence = p.verify()
    original = (s.d / RECORD).read_bytes()

    def use(lease: Any) -> bytes:
        if how == "rename":
            _write(s.d / "tmp", b"replaced")
            os.rename(s.d / "tmp", s.d / RECORD)
        elif how == "in-place":
            fd = os.open(s.d / RECORD, os.O_WRONLY)
            try:
                os.pwrite(fd, b"X", 0)
            finally:
                os.close(fd)
        else:
            os.rename(s.d, s.d.with_name("moved"))
            s.d.mkdir(mode=0o700)
            _write(s.d / RECORD, b"replaced")
        data: bytes = lease.bytes(RECORD)
        return data

    outcome = p.consume(evidence, use)
    if how == "directory":
        # the held directory descriptor still names the original directory
        assert outcome.accepted is True
        assert outcome.result == original
        return
    assert outcome.accepted is False
    assert "E6_C6_POST_DIGEST" in outcome.reason
    assert outcome.result is None
    assert p.trace.index("post_verify_failed") < p.trace.index("unlock")


def test_n1_6_content_changed_before_verification_is_refused(c6: ModuleType, s: Any) -> None:
    fd = os.open(s.d / (RECORD + ".diag"), os.O_WRONLY)
    try:
        os.pwrite(fd, b"Y", 3)
    finally:
        os.close(fd)
    p = pipeline(c6, s)
    with pytest.raises(c6.C6RefusedError, match="E6_C6_DIGEST"):
        p.verify()
    assert c6.State.BOUND not in p.history


# ---------------------------------------------------------------- S-C6-4 (one consumption)


def test_s4_a_second_consumption_is_refused_at_once(c6: ModuleType, s: Any) -> None:
    p = pipeline(c6, s)
    evidence = p.verify()
    assert p.consume(evidence, lambda lease: 1).accepted
    history = p.history
    with pytest.raises(c6.C6RefusedError, match="E6_C6_CONSUMED"):
        p.consume(evidence, lambda lease: 2)
    assert p.history == history


def test_s4_a_concurrent_consumption_is_refused_without_waiting(c6: ModuleType, s: Any) -> None:
    p = pipeline(c6, s)
    evidence = p.verify()
    entered, release = threading.Event(), threading.Event()

    def slow(lease: Any) -> int:
        entered.set()
        assert release.wait(10)
        return 1

    out: dict[str, Any] = {}
    t = threading.Thread(target=lambda: out.setdefault("first", p.consume(evidence, slow)))
    t.start()
    try:
        assert entered.wait(10)
        refused = threading.Event()

        def second() -> None:
            with pytest.raises(c6.C6RefusedError, match=r"E6_C6_BUSY|E6_C6_CONSUMED"):
                p.consume(evidence, lambda lease: 2)
            refused.set()

        t2 = threading.Thread(target=second)
        t2.start()
        t2.join(2)
        assert refused.is_set(), "the second consumption waited"
    finally:
        release.set()
        t.join(10)
    assert out["first"].accepted
    assert out["first"].result == 1


def test_s4_foreign_or_altered_evidence_is_refused(c6: ModuleType, s: Any) -> None:
    other_d, other_inv = _source_with(c6, s, "src2")
    p, q = pipeline(c6, s), pipeline(c6, s, d=other_d, inventory=other_inv)
    ep, eq = p.verify(), q.verify()
    with pytest.raises(c6.C6RefusedError, match="E6_C6_EVIDENCE"):
        p.consume(eq, lambda lease: 1)
    assert p.state is c6.State.ISSUED
    name = next(n for n in type(ep).__slots__ if "digest" in n)
    digests = dict(getattr(ep, name))
    digests[RECORD] = "0" * 64
    object.__setattr__(ep, name, digests)
    with pytest.raises(c6.C6RefusedError, match="E6_C6_EVIDENCE"):
        p.consume(ep, lambda lease: 1)
    assert p.abandon().accepted is False
    assert q.consume(eq, lambda lease: 1).accepted


# ---------------------------------------------------------------- S-C6-5/6/8 (the lease, disposal)


def test_s5_the_lease_ends_only_after_stage_12(c6: ModuleType, s: Any) -> None:
    p = pipeline(c6, s)
    evidence = p.verify()
    kept: list[Any] = []
    observed: list[tuple[bool, bool]] = []
    with Monitor(c6.Pipeline._stage12, "self._read(") as m:
        m.action = lambda: observed.append((kept[0].active, p._lock.released))
        assert p.consume(evidence, lambda lease: kept.append(lease)).accepted
    assert observed
    assert all(active and not released for active, released in observed)
    assert p.trace.index("post_verified") < p.trace.index("lease_end")
    lease = kept[0]
    assert lease.active is False
    calls = (
        lambda: lease.bytes(RECORD),
        lease.events,
        lease.diagnostic_rows,
        lambda: lease.digest(RECORD),
        lambda: lease.journal(JOURNAL).__enter__(),
    )
    for call in calls:
        with pytest.raises(c6.C6RefusedError, match="E6_C6_LEASE_ENDED"):
            call()


def test_s6_disposal_follows_stage_12(c6: ModuleType, s: Any) -> None:
    p = pipeline(c6, s)
    assert p.consume(p.verify(), lambda lease: None).accepted
    t = list(p.trace)
    assert t.index("post_verified") < t.index("disposal_authority") < t.index("unlock")
    assert t.index("unlock") < t.index("claim_released")


def test_s6_a_cleanup_failure_is_cleanup_incomplete_not_retried_and_refused(
    c6: ModuleType, s: Any
) -> None:
    p = pipeline(c6, s)
    evidence = p.verify()
    with Monitor(c6.Pipeline._unlock, "release()") as m:
        m.action = _raise(OSError("injected close failure"))
        outcome = p.consume(evidence, lambda lease: 1)
    assert m.calls == 1  # never retried
    assert outcome.accepted is False
    assert outcome.cleanup_confirmed is False
    assert "E6_C6_CLEANUP_INCOMPLETE" in outcome.reason
    st = c6.State
    assert list(p.history[-3:]) == [st.DISPOSING, st.CLEANUP_INCOMPLETE, st.REJECTED]
    assert s.registry.held() != ()  # the responsibility stays explicit
    assert outcome.result is None
    p._lock.release()  # the test's own cleanup of the injected leftover


def test_s8_a_post_use_digest_mismatch_is_detected_before_release(c6: ModuleType, s: Any) -> None:
    p = pipeline(c6, s)
    evidence = p.verify()

    def use(lease: Any) -> None:
        fd = os.open(s.d / JOURNAL, os.O_RDWR)
        try:
            os.pwrite(fd, bytes([os.pread(fd, 1, 200)[0] ^ 0xFF]), 200)  # one byte changed
        finally:
            os.close(fd)

    outcome = p.consume(evidence, use)
    assert outcome.accepted is False
    assert "E6_C6_POST_DIGEST" in outcome.reason
    t = list(p.trace)
    assert t.index("post_verify_failed") < t.index("lease_end") < t.index("unlock")
    assert c6.State.POST_VERIFIED not in p.history


# ------------------------------------------------- S-C6-7, 14 (issuance needs checks)


def test_s7_issuance_requires_binding_and_verification(c6: ModuleType, s: Any) -> None:
    p = pipeline(c6, s)
    with pytest.raises(c6.C6RefusedError, match="E6_C6_NOT_ISSUED"):
        p.consume(object(), lambda lease: 1)
    for stage in ("_stage7", "_stage8"):
        q = pipeline(c6, s)
        with Monitor(getattr(c6.Pipeline, stage), "self._move(") as m:
            m.action = _raise(RuntimeError("injected"))
            with pytest.raises(c6.C6RefusedError):
                q.verify()
        assert c6.State.ISSUED not in q.history
        assert not any(type(o).__name__ == "VerifiedEvidence" and o._pipeline is q
                       for o in gc.get_objects())  # fmt: skip
    evidence = p.verify()
    with pytest.raises(c6.C6RefusedError, match="E6_C6_STATE"):
        p.verify()
    assert p.consume(evidence, lambda lease: 1).accepted


@pytest.mark.parametrize(
    "case", ["diag-incomplete", "record-partial", "diag-wrong-key", "record-wrong-key"]
)
def test_s14_incomplete_verification_never_issues(
    c6: ModuleType, s: Any, case: str, tmp_path: Path
) -> None:
    d = s.d
    over: dict[str, Any] = {}
    if case == "diag-incomplete":
        d, _ = _source_with(c6, s, "x", diag_target="r-9")
    elif case == "record-partial":
        with open(d / RECORD, "ab") as f:
            f.write(b'{"partial')
    elif case == "diag-wrong-key":
        over["diagnostic_key"] = b"another-diagnostic-key-0123456789"
    else:
        over["record_key"] = b"another-record-key-0123456789abcd"
    p = pipeline(c6, s, d=d, inventory=inventory(c6, d), **over)
    with pytest.raises(c6.C6RefusedError, match="E6_C6_VERIFY"):
        p.verify()
    assert c6.State.VERIFIED not in p.history


def test_s14_every_verification_ran_before_issuance(c6: ModuleType, s: Any) -> None:
    p = pipeline(c6, s)
    p.verify()
    t = list(p.trace)
    for check in ("C1", "C4", "C5:" + JOURNAL):
        assert t.index(check) < t.index("issued")
    p.abandon()


# ---------------------------------------------------------------- S-C6-9, 16, 20 (accounting)


def _counting(c6: ModuleType, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    reads: list[str] = []
    real = c6.read_at

    def counted(dir_fd: int, name: str, *a: Any, **k: Any) -> Any:
        reads.append(name)
        return real(dir_fd, name, *a, **k)

    monkeypatch.setattr(c6, "read_at", counted)
    return reads


def _sizes(s: Any) -> int:
    return sum(e.size for e in s.inv.entries.values())


BUDGET_CASES = ["exact", "one-over", "cumulative", "scans", "cleanup-reserve",
                "expired-before-start", "expired-during-work", "write-copy-short"]  # fmt: skip


@pytest.mark.parametrize("case", BUDGET_CASES)
def test_s9_s20_the_budget_is_checked_before_every_operation(
    c6: ModuleType, s: Any, case: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    total = _sizes(s)
    largest = max(e.size for e in s.inv.entries.values())
    acq: AcquisitionPolicy
    if case == "exact":  # stage 5 and stage 12 each read every file once
        acq = policy(limits={Resource.READ_BYTES: 2 * total, Resource.WRITE_COPY_BYTES: total})
    elif case == "one-over":
        acq = policy(limits={Resource.READ_BYTES: 2 * total - 1})
    elif case == "cumulative":
        acq = policy(limits={Resource.READ_BYTES: total - 1})
    elif case == "scans":
        acq = policy(limits={Resource.SCANS: 2}, reserve={Resource.SCANS: 2})
    elif case == "cleanup-reserve":  # work uses everything but the reserve
        acq = policy(limits={Resource.SCANS: 3}, reserve={Resource.SCANS: 2})
    elif case == "expired-before-start":
        acq = policy(deadline=0)
    elif case == "expired-during-work":
        acq = policy(deadline=5)
        s.clock.step = 1
    else:
        acq = policy(limits={Resource.WRITE_COPY_BYTES: total - 1})
    reads = _counting(c6, monkeypatch)
    p = pipeline(c6, s, acquisition=acq)
    accepted = None
    refused = None
    try:
        accepted = p.consume(p.verify(), lambda lease: None).accepted
    except c6.C6RefusedError as exc:
        refused = exc
    if refused is not None:
        assert refused.outcome.accepted is False
        reason = refused.code
    else:
        reason = p.outcome.reason
    assert _lock_is_free(s.d)
    assert s.registry.held() == ()
    if case in ("exact", "cleanup-reserve"):
        assert accepted is True
        return
    assert accepted is not True
    if case == "one-over":  # the last stage-12 read was refused BEFORE reading
        assert "E6_C6_BUDGET" in reason
        assert reads.count(JOURNAL) == 1
        assert len(reads) == 2 * len(FILES) - 1
    elif case == "cumulative":
        assert "E6_C6_BUDGET" in reason
        assert len(reads) < len(FILES)
    elif case == "scans":
        assert "E6_C6_BUDGET" in reason
        assert "inventory" not in p.trace
    elif case == "expired-before-start":
        assert "E6_C6_DEADLINE" in reason
        assert reads == []
        assert c6.State.BUDGETED not in p.history
    elif case == "expired-during-work":
        assert "E6_C6_DEADLINE" in reason
    else:
        assert "E6_C6_BUDGET" in reason
        assert reads == []
    assert largest > 0


def test_s20_a_missing_cleanup_reserve_is_refused_before_anything(
    c6: ModuleType, s: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    reads = _counting(c6, monkeypatch)
    p = pipeline(c6, s, acquisition=policy(reserve={Resource.SCANS: 0}))
    with pytest.raises(c6.C6RefusedError, match="E6_C6_BUDGET"):
        p.verify()
    assert reads == []
    assert "lock" not in p.trace


@pytest.mark.parametrize("point", ["read_at(", "settle("])
def test_s16_an_interrupted_read_settles_all_or_nothing(c6: ModuleType, s: Any, point: str) -> None:
    p = pipeline(c6, s)
    with Monitor(c6.Pipeline._read, point) as m:
        m.action = _raise(KeyboardInterrupt())
        with pytest.raises(KeyboardInterrupt):
            p.verify()
    assert m.calls == 1
    budget = p.budget
    assert budget.held(Resource.READ_BYTES) == 0
    assert budget.outstanding() == 0
    first = s.inv.entries[RECORD].size
    if point == "read_at(":  # interrupted before the read returned: unknown actual
        assert budget.unresolved(Resource.READ_BYTES) == first
        assert budget.consumed(Resource.READ_BYTES) == 0
    else:  # the read returned: its known actual is settled, never lost
        assert budget.unresolved(Resource.READ_BYTES) == 0
        assert budget.consumed(Resource.READ_BYTES) == first
    assert _lock_is_free(s.d)
    assert s.registry.held() == ()
    assert p.history[-1] is c6.State.REJECTED


def test_s16_an_interruption_inside_the_budget_commit_is_atomic(c6: ModuleType, s: Any) -> None:
    from prototypes.c6_foundation import foundation as fd

    p = pipeline(c6, s)
    with Monitor(fd.Budget._commit, "self._ledger = nxt") as m:
        m.only = {threading.current_thread()}
        fired: list[int] = []

        def once() -> None:  # the 4th commit (the first read's settlement), once
            fired.append(1)
            if len(fired) == 4:
                raise KeyboardInterrupt

        m.action = once
        with pytest.raises(KeyboardInterrupt):
            p.verify()
    assert p.budget.held(Resource.READ_BYTES) == 0
    assert p.budget.outstanding() == 0
    assert _lock_is_free(s.d)
    assert s.registry.held() == ()


# ---------------------------------------------------------------- S-C6-17, 18 (ownership)


def test_s17_a_second_pipeline_on_the_same_source_is_refused_and_never_releases_it(
    c6: ModuleType, s: Any
) -> None:
    p = pipeline(c6, s)
    evidence = p.verify()
    q = pipeline(c6, s)
    with pytest.raises(c6.C6RefusedError, match="E6_C6_SOURCE") as info:
        q.verify()
    assert "DuplicateOwnership" in repr(info.value.__cause__) or "claimed" in str(info.value)
    assert len(s.registry.held()) == 1  # p's claim survives q's disposal
    assert "lock" not in q.trace
    assert p.consume(evidence, lambda lease: 1).accepted
    assert s.registry.held() == ()
    t = list(p.trace)
    assert t.index("claim_prepared") < t.index("claim_committed") < t.index("lock")


def test_s17_an_interruption_after_the_claim_commit_is_recovered_by_status(
    c6: ModuleType, s: Any
) -> None:
    p = pipeline(c6, s)
    with Monitor(c6.Pipeline._stage3, "claim_committed") as m:
        m.action = _raise(KeyboardInterrupt())
        with pytest.raises(KeyboardInterrupt):
            p.verify()
    assert s.registry.held() == ()
    assert _lock_is_free(s.d)
    assert "claim_status" in p.trace


def test_s18_disposal_is_exclusive_and_blocks_acquisition(c6: ModuleType, s: Any) -> None:
    p = pipeline(c6, s)
    evidence = p.verify()
    entered, release = threading.Event(), threading.Event()
    results: dict[str, Any] = {}
    worker = threading.Thread(target=lambda: results.setdefault("c", p.consume(evidence, len)))
    with Monitor(c6.Pipeline._unlock, "release()") as m:
        m.only = {worker}

        def hold() -> None:
            entered.set()
            assert release.wait(10)

        m.action = hold
        worker.start()
        try:
            assert entered.wait(10)
            assert p.state is c6.State.DISPOSING
            done = threading.Event()

            def second() -> None:
                with pytest.raises(c6.C6RefusedError, match="E6_C6_BUSY"):
                    p.abandon()
                done.set()

            t2 = threading.Thread(target=second)
            t2.start()
            t2.join(2)
            assert done.is_set(), "a concurrent disposal waited"
            q = pipeline(c6, s)
            with pytest.raises(c6.C6RefusedError, match="E6_C6_SOURCE"):
                q.verify()
            assert "lock" not in q.trace
        finally:
            release.set()
            worker.join(10)
    assert results["c"].accepted is False  # len(lease) is a TypeError: the use failed
    assert "E6_C6_USE" in results["c"].reason
    assert s.registry.held() == ()
    assert _lock_is_free(s.d)


# ---------------------------------------------------------------- S-C6-19 (no copies)


def test_s19_pipelines_evidence_and_leases_are_never_copied(c6: ModuleType, s: Any) -> None:
    p = pipeline(c6, s)
    evidence = p.verify()
    kept: list[Any] = []
    assert p.consume(evidence, kept.append).accepted
    for obj in (p, evidence, kept[0]):
        for op in (copy.copy, copy.deepcopy, pickle.dumps):
            with pytest.raises(TypeError):
                op(obj)


# ---------------------------------------------------------------- S-C6-10 (C5 in the lease)


def test_s10_c5_consumption_happens_only_during_the_lease(c6: ModuleType, s: Any) -> None:
    p = pipeline(c6, s)
    evidence = p.verify()
    snaps: list[Any] = []
    facts: dict[str, Any] = {}

    def use(lease: Any) -> None:
        with lease.journal(JOURNAL) as snap:
            snaps.append(snap)
            facts["epoch"], facts["instance"] = snap.owner_epoch, snap.instance_id
            head = snap.verify_tenant(b.TENANT)
            facts["direct"] = (TENANT, head.tenant_seq, str(head.head_hash))
        assert snap.closed  # closed when the use leaves the block
        facts["head"] = lease.journal_head(JOURNAL)
        facts["kept"] = snap

    assert p.consume(evidence, use).accepted
    assert all(snap.closed for snap in snaps)
    assert type(facts["epoch"]) is int
    assert type(facts["instance"]) is str
    assert facts["head"] == facts["direct"]
    assert facts["head"][1] == 3
    from agent_core.types.errors import JournalError

    with pytest.raises(JournalError):
        facts["kept"].read_tenant(b.TENANT, after_tenant_seq=0, limit=1)


def test_s10_a_journal_left_open_by_the_use_is_closed_by_the_lease_end(
    c6: ModuleType, s: Any
) -> None:
    p = pipeline(c6, s)
    evidence = p.verify()
    held: list[Any] = []

    def use(lease: Any) -> None:
        cm = lease.journal(JOURNAL)
        held.append(cm.__enter__())  # never exited by the use

    assert p.consume(evidence, use).accepted
    assert held[0].closed


# ---------------------------------------------------------------- S-C6-11 (provenance)


def _source_with(
    c6: ModuleType, s: Any, name: str, *, producer: Path | None = None, **kw: Any
) -> tuple[Path, Any]:
    """Another retained source, with its own launch whose P1 journal head the
    authority confirmed from ``producer`` (by default the journal the image
    was made from)."""
    d = build_source(s.tmp / name, **kw)
    launch = s.again(f"launch-{name}")
    confirm(s, launch, producer or _producer(s.tmp / name))
    s.launches[d] = launch
    return d, inventory(c6, d)


def test_s11_a_wal_image_is_refused(c6: ModuleType, s: Any) -> None:
    # The same image with only the header changed to WAL: its head equals the
    # confirmed head, so only the WAL check can refuse it (D115: M-C2-11a survived when the
    # WAL image came from another journal and the head mismatch refused it).
    clean = _image(s.tmp / "w", 3)
    image = clean[:18] + b"\x02\x02" + clean[20:]
    d, inv = _source_with(c6, s, "wal", image=image, producer=s.tmp / "w" / "journal.db")
    p = pipeline(c6, s, d=d, inventory=inv)
    with pytest.raises(c6.C6RefusedError, match=r"E6_C6_PROVENANCE: .* is not a WAL-free image"):
        p.verify()
    assert c6.State.VERIFIED not in p.history
    assert "C5:" + JOURNAL not in p.trace


def test_s11_an_older_image_than_the_confirmed_head_is_refused(c6: ModuleType, s: Any) -> None:
    _image(s.tmp / "o3", 3)
    d, inv = _source_with(c6, s, "old", image=_image(s.tmp / "o", 2),
                          producer=s.tmp / "o3" / "journal.db")  # fmt: skip
    p = pipeline(c6, s, d=d, inventory=inv)
    with pytest.raises(c6.C6RefusedError, match="E6_C6_PROVENANCE"):
        p.verify()


@pytest.mark.parametrize("case", ["none", "other-launch", "other-journal", "mismatch"])
def test_s11_the_expected_head_comes_only_from_the_launchers_confirmation(
    c6: ModuleType, s: Any, case: str
) -> None:
    """D116 (W3): stage 4 takes the expected head from the launcher's record
    (the ``p1_journal_head`` row of THIS launch). The DS record of every case
    holds a head event equal to the retained image (what the judged side could
    write; the real DS writes none, D117): before D116 that was the expected
    head, and these cases were accepted."""
    root = s.tmp / f"head-{case}"
    root.mkdir(mode=0o700)
    image = _image(root / "producer", 3)
    d = build_source(root, image=image, head_events=[forged_head_event(image)])
    launch = s.again(f"launch-head-{case}")
    if case == "other-launch":
        confirm(s, s.again(f"launch-other-{case}"), _producer(root))
    elif case == "other-journal":
        confirm(s, launch, _producer(root), journal="other.db")
    elif case == "mismatch":
        _image(s.tmp / "mm", 3)
        confirm(s, launch, s.tmp / "mm" / "journal.db")
    p = pipeline(c6, s, d=d, inventory=inventory(c6, d), launch=launch)
    with pytest.raises(c6.C6RefusedError, match="E6_C6_PROVENANCE") as info:
        p.verify()
    assert info.value.outcome.accepted is False
    assert c6.State.VERIFIED not in p.history
    if case != "mismatch":  # decided at stage 4, before any acquisition
        assert c6.State.ACQUIRED not in p.history
        assert "provenance" not in p.trace


@pytest.mark.parametrize("how", ["another-journal", "later-state"])
def test_w3_a_journal_replaced_after_the_confirmation_is_refused(
    c6: ModuleType, s: Any, how: str
) -> None:
    """D116 (W3): the authority confirmed P1's head after the run; then the
    journal is replaced (by another journal's image, or by a later state of
    the same journal) and the DS record's head event declares the replacement
    (what the judged side could write). The confirmed head refuses it."""
    root = s.tmp / f"replaced-{how}"
    root.mkdir(mode=0o700)
    _image(root / "producer", 3)
    launch = s.again(f"launch-replaced-{how}")
    confirm(s, launch, _producer(root))
    if how == "another-journal":
        image = _image(s.tmp / f"other-p1-{how}", 3)
    else:
        image = _image(root / "producer", 1)  # one more event after the confirmation
    d = build_source(root, image=image, head_events=[forged_head_event(image)])
    p = pipeline(c6, s, d=d, inventory=inventory(c6, d), launch=launch)
    with pytest.raises(c6.C6RefusedError, match=r"E6_C6_PROVENANCE: .*confirmed head"):
        p.verify()
    assert c6.State.VERIFIED not in p.history


def test_w3_a_launcher_record_that_does_not_verify_is_refused(c6: ModuleType, s: Any) -> None:
    """The expected head is taken only from a record that verifies (chain)."""
    record = s.launcher._record
    lines = record._lines
    last = lines[-1]
    lines[-1] = last.replace(b'"tenant_seq":', b'"tenant_seq":1', 1)
    try:
        p = pipeline(c6, s)
        with pytest.raises(c6.C6RefusedError, match="E6_C6_PROVENANCE: the launcher's record"):
            p.verify()
        assert c6.State.ACQUIRED not in p.history
    finally:
        lines[-1] = last
    assert pipeline(c6, s).verify() is not None  # the restored record verifies again


def test_s11_a_wal_sidecar_in_the_source_is_refused(c6: ModuleType, s: Any) -> None:
    _write(s.d / (JOURNAL + "-wal"), b"\x37\x7f\x06\x82")
    p = pipeline(c6, s)  # the inventory was taken before the sidecar appeared
    with pytest.raises(c6.C6RefusedError, match="E6_C6_INVENTORY"):
        p.verify()
    inv = inventory(c6, s.d)  # an inventory that lists it: not part of the layout
    with pytest.raises(c6.C6RefusedError, match=r"E6_C6_INVENTORY|E6_C6_PROVENANCE"):
        pipeline(c6, s, inventory=inv).verify()


# ---------------------------------------------------------------- S-C6-12 (inventory binding)


@pytest.mark.parametrize("case", ["missing", "extra", "inventory-missing", "inventory-extra"])
def test_s12_the_inventory_is_complete(c6: ModuleType, s: Any, case: str) -> None:
    inv = s.inv
    if case == "missing":
        os.unlink(s.d / (RECORD + ".diag.head"))
    elif case == "extra":
        _write(s.d / "notes.txt", b"extra")
    elif case == "inventory-missing":
        entries = dict(inv.entries)
        del entries[RECORD + ".diag.head"]
        inv = c6.RetainedInventory(entries=entries, directory=inv.directory, lock=inv.lock)
    else:
        _write(s.d / "notes.txt", b"extra")
        inv = inventory(c6, s.d)
    p = pipeline(c6, s, inventory=inv)
    with pytest.raises(c6.C6RefusedError, match=r"E6_C6_INVENTORY|E6_C6_ACQUIRE"):
        p.verify()
    assert c6.State.BOUND not in p.history
    assert _lock_is_free(s.d)


def test_s12_a_file_removed_after_acquisition_is_missing_at_binding(c6: ModuleType, s: Any) -> None:
    p = pipeline(c6, s)
    with Monitor(c6.Pipeline._stage7, "expected = set(") as m:
        m.action = lambda: os.unlink(s.d / (RECORD + ".diag.head"))
        with pytest.raises(c6.C6RefusedError, match="E6_C6_INVENTORY"):
            p.verify()
    assert m.calls == 1
    assert c6.State.BOUND not in p.history
    assert _lock_is_free(s.d)


# ---------------------------------------------------------------- stage 3 (C3) and C2 (N1-8, N1-9)


def test_stage3_the_lock_must_be_the_retained_inode(c6: ModuleType, s: Any) -> None:
    os.link(s.d / LOCK, s.tmp / "old-lock")  # keeps the old inode (no number reuse)
    _write(s.d / "new.lock", b"")
    os.rename(s.d / "new.lock", s.d / LOCK)
    p = pipeline(c6, s)  # s.inv names the old lock inode
    with pytest.raises(c6.C6RefusedError, match="E6_C6_SOURCE"):
        p.verify()
    assert "lock" not in p.trace
    assert c6.State.SOURCE_RETAINED not in p.history
    assert _lock_is_free(s.d)


def test_stage3_a_held_lock_is_refused_without_waiting(c6: ModuleType, s: Any) -> None:
    fd = os.open(s.d / LOCK, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        p = pipeline(c6, s)
        before = _fds()
        with pytest.raises(c6.C6RefusedError, match="E6_C6_SOURCE"):
            p.verify()
        assert _fds() == before
        assert s.registry.held() == ()
    finally:
        os.close(fd)


@pytest.mark.parametrize("case", ["symlink", "fifo", "hardlink", "loose-mode", "other-owner"])
def test_c2_unsafe_files_are_refused_without_blocking(c6: ModuleType, s: Any, case: str) -> None:
    target = s.d / (RECORD + ".diag")
    over: dict[str, Any] = {}
    if case == "symlink":
        os.rename(target, s.d.parent / "outside")
        os.symlink(s.d.parent / "outside", target)
    elif case == "fifo":
        os.unlink(target)
        os.mkfifo(target, 0o600)
    elif case == "hardlink":
        os.link(target, s.d.parent / "second-name")
    elif case == "loose-mode":
        os.chmod(target, 0o644)
    elif os.geteuid() == 0:  # one evidence file owned by another account
        os.chown(target, 1000, 1000)
    else:  # UID 1000 cannot give a file away: the authority is another account
        over["ownership"] = OwnershipPolicy(uid=0, forbidden_mode=0o077)
    p = pipeline(c6, s, **over)
    done = threading.Event()
    box: dict[str, Any] = {}

    def run() -> None:
        try:
            p.verify()
        except c6.C6RefusedError as exc:
            box["exc"] = exc
        done.set()

    t = threading.Thread(target=run, daemon=True)  # a blocked open must not hang the run
    t.start()
    t.join(10)
    assert done.is_set(), "C2 blocked"
    if case == "other-owner" and os.geteuid() != 0:  # the lock (C3) is refused first
        assert box["exc"].code == "E6_C6_SOURCE"
    else:
        assert box["exc"].code == "E6_C6_ACQUIRE"
    assert c6.State.ACQUIRED not in p.history
    assert _lock_is_free(s.d)


# ---------------------------------------------------------------- S-C6-15 (the table)


TABLE = {
    None: {"INPUT_ACCEPTED", "FAILED"},
    "INPUT_ACCEPTED": {"BUDGETED", "FAILED"},
    "BUDGETED": {"SOURCE_RETAINED", "FAILED"},
    "SOURCE_RETAINED": {"PROVENANCE_BOUND", "FAILED"},
    "PROVENANCE_BOUND": {"ACQUIRED", "FAILED"},
    "ACQUIRED": {"BOUND", "FAILED"},
    "BOUND": {"VERIFIED", "FAILED"},
    "VERIFIED": {"ISSUED", "FAILED"},
    "ISSUED": {"LEASED", "FAILED"},
    "LEASED": {"IN_USE", "FAILED"},
    "IN_USE": {"POST_VERIFIED", "FAILED"},
    "POST_VERIFIED": {"DISPOSING"},
    "FAILED": {"DISPOSING"},
    "DISPOSING": {"DISPOSED", "CLEANUP_INCOMPLETE"},
    "DISPOSED": {"ACCEPTED", "REJECTED"},
    "CLEANUP_INCOMPLETE": {"REJECTED"},
    "ACCEPTED": set(),
    "REJECTED": set(),
}


def _check_history(history: tuple[Any, ...]) -> None:
    prev: str | None = None
    for state in history:
        assert state.name in TABLE[prev], f"{prev} -> {state.name}"
        prev = state.name
    if history and history[-1].name == "ACCEPTED":
        names = [x.name for x in history]
        assert "POST_VERIFIED" in names
        assert names[-2] == "DISPOSED"
        assert "FAILED" not in names


def test_s15_the_table_is_the_d95_table(c6: ModuleType) -> None:
    got = {(k.name if k else None): {v.name for v in vs} for k, vs in c6.TRANSITIONS.items()}
    assert got == TABLE


def test_s15_every_history_follows_the_table(c6: ModuleType, s: Any, tmp_path: Path) -> None:
    histories = []
    p = pipeline(c6, s)
    p.consume(p.verify(), lambda lease: None)
    histories.append(p.history)
    q = pipeline(c6, s)
    q.verify()
    q.abandon()
    histories.append(q.history)
    r = pipeline(c6, s)
    r.consume(r.verify(), lambda lease: 1 / 0)
    histories.append(r.history)
    d, inv = _source_with(c6, s, "t1", diag_target="r-9")
    t = pipeline(c6, s, d=d, inventory=inv)
    with pytest.raises(c6.C6RefusedError):
        t.verify()
    histories.append(t.history)
    for h in histories:
        _check_history(h)
    assert histories[0][-1].name == "ACCEPTED"
    assert all(h[-1].name == "REJECTED" for h in histories[1:])


def test_s15_a_transition_outside_the_table_is_refused(c6: ModuleType, s: Any) -> None:
    p = pipeline(c6, s)
    p.verify()
    with pytest.raises(c6.C6RefusedError, match="E6_C6_STATE"):
        p._move(c6.State.ACCEPTED)
    with pytest.raises(c6.C6RefusedError, match="E6_C6_STATE"):
        p._move(c6.State.POST_VERIFIED)
    assert p.state is c6.State.ISSUED
    assert p.abandon().accepted is False
    _check_history(p.history)


def test_s15_accepted_needs_a_successful_stage_12(c6: ModuleType, s: Any) -> None:
    """Even from DISPOSED (a table edge), ACCEPTED is refused after a failure."""
    p = pipeline(c6, s)
    evidence = p.verify()
    tried: list[str] = []

    def attempt() -> None:
        try:
            p._move(c6.State.ACCEPTED)
        except c6.C6RefusedError as exc:
            tried.append(exc.code)
        else:
            tried.append("moved")

    with Monitor(c6.Pipeline._finish, "accepted = self._state is") as m:
        m.action = attempt
        outcome = p.consume(evidence, lambda lease: 1 / 0)
    assert p.history[-2] is c6.State.DISPOSED
    assert tried == ["E6_C6_STATE"]
    assert outcome.accepted is False


# ------------------------------------------------ D118 (P115-C1, C2, I1): stage 13 on every exit


def _disposed_with_problems(c6: ModuleType, s: Any, p: Any, outcome: Any, *words: str) -> None:
    """Refused with CLEANUP_INCOMPLETE: every other step of stage 13 still ran
    (the lock is free) and the claim, unconfirmed, stays explicit."""
    assert outcome is not None
    assert outcome.accepted is False
    assert outcome.cleanup_confirmed is False
    assert outcome.result is None
    assert "E6_C6_CLEANUP_INCOMPLETE" in outcome.reason
    for word in words:
        assert word in outcome.reason, outcome.reason
    st = c6.State
    assert list(p.history[-3:]) == [st.DISPOSING, st.CLEANUP_INCOMPLETE, st.REJECTED]
    assert _lock_is_free(s.d)
    assert s.registry.status(p._token, p) is ClaimStatus.DISPOSING


def test_d118_c1_a_snapshot_left_open_that_does_not_close_on_the_success_path(
    c6: ModuleType, s: Any
) -> None:
    """P115-C1 (D1): the lease end of the success path is part of stage 13;
    its problems are the disposal's (before: discarded, ACCEPTED)."""
    p = pipeline(c6, s)
    evidence = p.verify()
    held: list[Any] = []

    def use(lease: Any) -> str:
        cm = lease.journal(JOURNAL)
        held.append(cm.__enter__())  # never exited by the use
        return "r"

    with Monitor(c6.Lease._end, "snap.close()") as m:
        m.action = _raise(OSError("injected close failure"))
        outcome = p.consume(evidence, use)
    assert m.calls == 1
    _disposed_with_problems(c6, s, p, outcome, "did not close")
    held[0].close()  # the test's own cleanup of the injected leftover


@pytest.mark.parametrize("exc", [RuntimeError("injected"), KeyboardInterrupt()])
def test_d118_c1_a_lease_end_that_raises_is_disposed_like_any_exit(
    c6: ModuleType, s: Any, exc: BaseException
) -> None:
    """P115-C1 (D7, D8): an error at the success path's lease end is a cleanup
    problem (an Outcome); an interruption leaves after the disposal (before:
    POST_VERIFIED, no outcome, the lock and the claim held)."""
    p = pipeline(c6, s)
    evidence = p.verify()
    with Monitor(c6.Lease._end, "with self._guard") as m:
        m.action = _raise(exc)
        if isinstance(exc, Exception):
            outcome = p.consume(evidence, lambda lease: "r")
        else:
            with pytest.raises(type(exc)):
                p.consume(evidence, lambda lease: "r")
            outcome = p.outcome
    assert m.calls == 1
    _disposed_with_problems(c6, s, p, outcome, "the lease")


class _FailingRelease(OwnershipRegistry):
    def release(self, token: object, owner: object) -> None:
        raise RuntimeError("injected release failure")


class _SilentRelease(OwnershipRegistry):
    def release(self, token: object, owner: object) -> None:
        return None  # returns, releases nothing


def test_d118_c2_a_claim_release_that_fails_is_an_outcome(c6: ModuleType, s: Any) -> None:
    """P115-C2 (D4): recorded like every other step (before: the raw error)."""
    s.registry = _FailingRelease()
    p = pipeline(c6, s)
    outcome = p.consume(p.verify(), lambda lease: "r")
    _disposed_with_problems(c6, s, p, outcome, "the claim", "injected release failure")


def test_d118_c2_the_claim_release_is_confirmed_by_its_status(c6: ModuleType, s: Any) -> None:
    """A release that returns but leaves the claim unreleased is not a
    confirmed cleanup (``status`` is asked, as for the lock)."""
    s.registry = _SilentRelease()
    p = pipeline(c6, s)
    outcome = p.consume(p.verify(), lambda lease: "r")
    _disposed_with_problems(c6, s, p, outcome, "the claim is not released")


def test_d118_c2_the_confirmed_release_leaves_the_claim_released(c6: ModuleType, s: Any) -> None:
    p = pipeline(c6, s)
    outcome = p.consume(p.verify(), lambda lease: "r")
    assert outcome.accepted
    assert outcome.cleanup_confirmed
    assert s.registry.status(p._token, p) is ClaimStatus.RELEASED
    assert list(p.trace).index("claim_released") > list(p.trace).index("unlock")


def test_d118_c2_a_budget_abandon_that_fails_still_tries_the_rest(c6: ModuleType, s: Any) -> None:
    """P115-C2 (D5): recorded, and the approval, the lock and the claim steps
    are still tried (before: the raw error, the rest skipped)."""
    p = pipeline(c6, s)
    evidence = p.verify()
    with Monitor(Budget.abandon, "with self._lock") as m:
        m.action = _raise(RuntimeError("injected abandon failure"))
        outcome = p.consume(evidence, lambda lease: "r")
    assert m.calls == 1
    _disposed_with_problems(c6, s, p, outcome, "the budget", "injected abandon failure")
    t = list(p.trace)
    assert "disposal_authority" in t
    assert "unlock" in t


def test_d118_i1_a_consume_refused_after_the_launcher_closed_disposes(
    c6: ModuleType, s: Any
) -> None:
    """P115-I1: this pipeline's own evidence refused (its launcher ended) can
    never be consumed: the refusal disposes (before: ISSUED, the lock and the
    claim held until the caller's abandon())."""
    p = pipeline(c6, s)
    evidence = p.verify()
    s.launcher.close()
    with pytest.raises(c6.C6RefusedError) as e:
        p.consume(evidence, lambda lease: "r")
    assert e.value.code == "E6_C6_EVIDENCE"
    assert e.value.outcome is not None
    assert e.value.outcome.accepted is False
    assert e.value.outcome.cleanup_confirmed is True
    assert p.state is c6.State.REJECTED
    assert _lock_is_free(s.d)
    assert s.registry.status(p._token, p) is ClaimStatus.RELEASED
    with pytest.raises(c6.C6RefusedError):
        p.abandon()  # nothing is left to abandon


def test_d118_i1_a_foreign_evidence_leaves_the_pipeline_issued(c6: ModuleType, s: Any) -> None:
    """Only this pipeline's own evidence disposes it: a foreign object is
    refused and changes nothing (the holder still consumes)."""
    p = pipeline(c6, s)
    evidence = p.verify()
    with pytest.raises(c6.C6RefusedError) as e:
        p.consume("evidence", lambda lease: "r")
    assert e.value.code == "E6_C6_EVIDENCE"
    assert p.state is c6.State.ISSUED
    assert p.consume(evidence, lambda lease: "r").accepted


# ---------------------------------------- D118 (P115-C3): the 15 test gaps of P115's mutants


def _rows_with(c6: ModuleType, monkeypatch: pytest.MonkeyPatch, change: Callable[..., Any]) -> None:
    """The launcher's confirmed rows of the launch, changed by ``change``
    (rows -> rows): what stage 4 sees, to test one comparison at a time."""
    real = c6.launchers.journal_head_rows

    def rows(anchor: Any, launch: Any) -> tuple[dict[str, Any], ...]:
        return tuple(change([dict(r) for r in real(anchor, launch)]))

    monkeypatch.setattr(c6.launchers, "journal_head_rows", rows)


def test_d118_c3_z01_a_wal_read_version_alone_is_refused(c6: ModuleType, s: Any) -> None:
    """Bytes 18 (write) and 19 (read) both say rollback; 19 alone set to WAL."""
    clean = _image(s.tmp / "w19", 3)
    image = clean[:18] + b"\x01\x02" + clean[20:]
    d, inv = _source_with(c6, s, "wal19", image=image, producer=s.tmp / "w19" / "journal.db")
    with pytest.raises(c6.C6RefusedError, match=r"E6_C6_PROVENANCE: .* is not a WAL-free image"):
        pipeline(c6, s, d=d, inventory=inv).verify()


def test_d118_c3_z03_two_confirmed_heads_of_one_journal_are_refused(
    c6: ModuleType, s: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A wrong head first, the right one last: the last does not win."""

    def twice(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        (row,) = rows
        return [row | {"tenant_seq": row["tenant_seq"] + 1}, row]

    _rows_with(c6, monkeypatch, twice)
    p = pipeline(c6, s)
    with pytest.raises(c6.C6RefusedError, match=r"E6_C6_PROVENANCE: two confirmed heads of "):
        p.verify()
    assert c6.State.ACQUIRED not in p.history


def test_d118_c3_z04_an_extra_confirmed_head_of_another_journal_is_refused(
    c6: ModuleType, s: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D118 addendum: the launcher confirms one journal per launch, so the
    extra row of another journal is given to stage 4 directly (it was
    confirmed through the launcher before)."""

    def extra(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        (row,) = rows
        return [row, row | {"journal": "other.db"}]

    _rows_with(c6, monkeypatch, extra)
    p = pipeline(c6, s)
    with pytest.raises(
        c6.C6RefusedError, match=r"E6_C6_PROVENANCE: the launcher's confirmed heads"
    ):
        p.verify()
    assert c6.State.ACQUIRED not in p.history


@pytest.mark.parametrize("field", ["tenant", "tenant_seq"])
def test_d118_c3_z05_z06_every_field_of_the_confirmed_head_is_compared(
    c6: ModuleType, s: Any, monkeypatch: pytest.MonkeyPatch, field: str
) -> None:
    """Only one field of the confirmed row differs from the image's head."""

    def change(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        (row,) = rows
        value = "other-tenant" if field == "tenant" else row["tenant_seq"] + 1
        return [row | {field: value}]

    _rows_with(c6, monkeypatch, change)
    p = pipeline(c6, s)
    with pytest.raises(c6.C6RefusedError, match=r"E6_C6_PROVENANCE: .*not the confirmed head"):
        p.verify()
    assert c6.State.VERIFIED not in p.history


@pytest.mark.parametrize("over", [0, 1])
def test_d118_c3_z07_the_listing_limit_is_exact(c6: ModuleType, s: Any, over: int) -> None:
    on_disk = len(os.listdir(s.d))
    base = config(c6, s).limits
    limits = c6.Limits(**{f: getattr(base, f) for f in base.__dataclass_fields__}
                       | {"max_entries": on_disk - over})  # fmt: skip
    p = pipeline(c6, s, limits=limits)
    if not over:
        assert p.verify() is not None
        return
    with pytest.raises(c6.C6RefusedError, match=rf"E6_C6_INVENTORY: more than {on_disk - 1}"):
        p.verify()


def test_d118_c3_z12_a_lock_name_replaced_during_use_is_detected(c6: ModuleType, s: Any) -> None:
    p = pipeline(c6, s)
    evidence = p.verify()

    def use(lease: Any) -> int:
        os.rename(s.d / LOCK, s.d / "lock.moved")
        _write(s.d / LOCK, b"")
        return 1

    outcome = p.consume(evidence, use)
    assert outcome.accepted is False
    assert "E6_C6_POST_DIGEST" in outcome.reason
    assert "the lock" in outcome.reason
    assert outcome.result is None


def test_d118_c3_z13_a_lock_released_before_stage_12_is_detected(c6: ModuleType, s: Any) -> None:
    p = pipeline(c6, s)
    evidence = p.verify()

    def use(lease: Any) -> int:
        p._lock.release()
        return 1

    outcome = p.consume(evidence, use)
    assert outcome.accepted is False
    assert "the lock was released before stage 12" in outcome.reason
    assert outcome.result is None


def test_d118_c3_z14_a_same_content_replacement_during_use_is_detected(
    c6: ModuleType, s: Any
) -> None:
    """Stage 12 re-reads the stage-5 inodes: equal bytes in a new inode are
    not the verified file."""
    p = pipeline(c6, s)
    evidence = p.verify()

    def use(lease: Any) -> int:
        _write(s.d / "tmp", (s.d / RECORD).read_bytes())
        os.rename(s.d / "tmp", s.d / RECORD)
        return 1

    outcome = p.consume(evidence, use)
    assert outcome.accepted is False
    assert "E6_C6_POST_DIGEST" in outcome.reason
    assert outcome.result is None


def test_d118_c3_z16_the_depth_ceiling_is_checked(c6: ModuleType, s: Any) -> None:
    p = pipeline(c6, s, acquisition=policy(limits={Resource.TRAVERSAL_DEPTH: 0}))
    with pytest.raises(c6.C6RefusedError, match=r"E6_C6_BUDGET: the evidence assembly"):
        p.verify()
    assert c6.State.BUDGETED not in p.history


def test_d118_c3_z20_the_leases_c5_open_is_accounted(c6: ModuleType, s: Any) -> None:
    """Stage 8 approves one SQLITE unit; the limit leaves one for the use."""
    p = pipeline(c6, s, acquisition=policy(limits={Resource.SQLITE_UNITS: 2}))
    evidence = p.verify()

    def use(lease: Any) -> int:
        with lease.journal(JOURNAL):
            pass
        with lease.journal(JOURNAL):
            pass
        return 1

    outcome = p.consume(evidence, use)
    assert outcome.accepted is False
    assert "E6_C6_USE" in outcome.reason
    assert outcome.result is None


def test_d118_c3_z22_an_inventory_entry_outside_the_layout_is_refused(
    c6: ModuleType, s: Any
) -> None:
    """An entry that is not on disk either: only the layout check sees it."""
    entries = dict(s.inv.entries) | {"notes.txt": c6.InventoryEntry(1, "0" * 64)}
    inv = c6.RetainedInventory(entries=entries, directory=s.inv.directory, lock=s.inv.lock)
    p = pipeline(c6, s, inventory=inv)
    with pytest.raises(
        c6.C6RefusedError, match=r"E6_C6_INVENTORY: the inventory is not the layout"
    ):
        p.verify()
    assert c6.State.BOUND not in p.history


class _GateSpy:
    """The pipeline's gate, recording how it is acquired."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.calls: list[tuple[bool, float]] = []

    def acquire(self, blocking: bool = True, timeout: float = -1) -> bool:
        self.calls.append((blocking, timeout))
        return self.lock.acquire(blocking, timeout)

    def release(self) -> None:
        self.lock.release()


def test_d118_c3_z23_z24_the_gate_is_never_waited_for(c6: ModuleType, s: Any) -> None:
    """OD-87-9: verify, consume and abandon try the gate once, without waiting."""
    p = pipeline(c6, s)
    spy = _GateSpy()
    object.__setattr__(p, "_gate", spy)
    evidence = p.verify()
    assert p.consume(evidence, lambda lease: 1).accepted
    d, inv = _source_with(c6, s, "gate")
    q = pipeline(c6, s, d=d, inventory=inv)
    object.__setattr__(q, "_gate", spy)
    q.verify()
    assert q.abandon().accepted is False
    assert len(spy.calls) == 4
    assert all(call == (False, -1) for call in spy.calls), spy.calls


def test_d118_q02_f1_stage_4_asks_for_the_launched_row_of_the_launch(
    c6: ModuleType, s: Any
) -> None:
    """A launch the launcher holds without its ``launched`` row (the Q02-F1
    state: before D118 it was ACCEPTED) is refused at stage 4."""
    ghost = c6.launchers.Launch(**{**s.launch.__dict__, "launch_id": "launch-ghost"})
    s.launcher._launches[ghost.launch_id] = ghost
    confirm(s, ghost, _producer(s.tmp / "src"))
    p = pipeline(c6, s, launch=ghost)
    with pytest.raises(c6.C6RefusedError, match=r"E6_C6_PROVENANCE: .*no launched row"):
        p.verify()
    assert c6.State.ACQUIRED not in p.history


# ---------------------------------------- D118 addendum: C6 checks the head's own image


def _repaged(monkeypatch: pytest.MonkeyPatch) -> None:
    """The authority's image made with another page size: the same journal
    content and head, other bytes than the evidence image."""
    real = lm._checkpointed_image

    def repaged(data: bytes, wal: bytes | None) -> bytes:
        image = real(data, wal)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "x.db"
            path.write_bytes(image)
            conn = sqlite3.connect(path, isolation_level=None)
            try:
                conn.execute("PRAGMA page_size=8192")
                conn.execute("VACUUM")
            finally:
                conn.close()
            return path.read_bytes()

    monkeypatch.setattr(lm, "_checkpointed_image", repaged)


def test_d118_h4_the_evidence_is_the_image_the_head_was_confirmed_on(
    c6: ModuleType, s: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Stage 8 compares the evidence journal with the image the authority
    computed the head from (kept by the launcher), not only the heads: an
    image of the same journal with the same head but other bytes is refused."""
    _repaged(monkeypatch)
    d, inv = _source_with(c6, s, "repaged")
    launch = s.launches[d]
    kept = lm.journal_head_image(s.launcher.anchor, launch)
    assert kept != (d / JOURNAL).read_bytes()
    assert _head(kept) == _head((d / JOURNAL).read_bytes())
    p = pipeline(c6, s, d=d, inventory=inv)
    with pytest.raises(
        c6.C6RefusedError, match=r"E6_C6_PROVENANCE: .*not the image of the confirmed head"
    ):
        p.verify()
    assert c6.State.VERIFIED not in p.history


def test_d118_h4_the_fixture_evidence_is_the_authoritys_image(c6: ModuleType, s: Any) -> None:
    """The evidence image (the DS side's ``VACUUM INTO``) and the authority's
    image of the same P1 journal are the same bytes: what stage 8 requires."""
    kept = lm.journal_head_image(s.launcher.anchor, s.launch)
    assert kept == (s.d / JOURNAL).read_bytes()
    assert pipeline(c6, s).verify() is not None


@pytest.mark.parametrize("field", ["image_sha256", "image_bytes"])
def test_d118_h4_the_kept_image_must_be_the_rows(
    c6: ModuleType, s: Any, monkeypatch: pytest.MonkeyPatch, field: str
) -> None:
    """C6 checks the kept image against the row it takes the head from."""

    def change(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        (row,) = rows
        value = "0" * 64 if field == "image_sha256" else row["image_bytes"] + 1
        return [row | {field: value}]

    _rows_with(c6, monkeypatch, change)
    p = pipeline(c6, s)
    with pytest.raises(c6.C6RefusedError, match=r"E6_C6_PROVENANCE: .*image"):
        p.verify()
    assert c6.State.ACQUIRED not in p.history


def test_d118_h3_c6_takes_exactly_one_confirmed_head(
    c6: ModuleType, s: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """C6's own checks, behind the launcher's: no row is refused at stage 4;
    so are rows of two journals even when the layout has both (a launch has
    one confirmed head; a layout of two journals cannot be accepted)."""
    _rows_with(c6, monkeypatch, lambda rows: [])
    p = pipeline(c6, s)
    with pytest.raises(
        c6.C6RefusedError, match=r"E6_C6_PROVENANCE: the launcher's confirmed heads \[\]"
    ):
        p.verify()
    assert c6.State.ACQUIRED not in p.history


def test_d118_h3_a_layout_of_two_journals_is_refused(
    c6: ModuleType, s: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    d = build_source(s.tmp / "two")
    _write(d / "other.db", (d / JOURNAL).read_bytes())
    launch = s.again("launch-two")
    confirm(s, launch, _producer(s.tmp / "two"))
    s.launches[d] = launch

    def both(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        (row,) = rows
        return [row, row | {"journal": "other.db"}]

    _rows_with(c6, monkeypatch, both)
    layout = c6.Layout(
        record=RECORD,
        journals=(c6.JournalEntry(JOURNAL, TENANT), c6.JournalEntry("other.db", TENANT)),
    )
    p = pipeline(c6, s, d=d, inventory=inventory(c6, d), layout=layout)
    with pytest.raises(
        c6.C6RefusedError, match=r"E6_C6_PROVENANCE: not exactly one confirmed head"
    ):
        p.verify()
    assert c6.State.ACQUIRED not in p.history


def test_d118_h3_a_second_journal_cannot_be_confirmed_for_the_launch(
    c6: ModuleType, s: Any
) -> None:
    d, _inv = _source_with(c6, s, "second")
    with pytest.raises(lm.LaunchRefusedError, match="already confirmed"):
        confirm(s, s.launches[d], _producer(s.tmp / "second"), journal="other.db")
