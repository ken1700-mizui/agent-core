"""D61-B: regressions for D60-R06, R09, R10, R11 and the remaining I-2
components, on evidence produced by the real supervisor logic over fake
cgroups (an authenticated record), then deliberately falsified."""

from __future__ import annotations

import copy
import dataclasses
import json
from pathlib import Path
from typing import Any

import pytest

from agent_core.types.ids import AttemptId, BrokerInstanceId, ReceiptId
from agent_core.types.sandbox import SandboxState
from agent_core.types.supervisor import Registration, parent_name
from agent_core_broker.docker_backend import DIAGNOSTIC_PROGRAMS
from agent_core_broker.fake import FakeSandbox, container_id_of, fake_pid, program_ref
from agent_core_supervisor.supervisor import Supervisor
from support import builders as b
from support import e6_cases as cases
from support import e6_evidence as e6
from support import e6_harness as harness
from support import nv1_match as nv1
from support import supervisor_world as dsw
from support.e6_spec_fixture import expected_doc
from support.e6_trace import CpuStats, TraceCollector, TraceEvent

MS = 1_000_000


class Boot:
    def __init__(self) -> None:
        self.boot_id, self.ms = "boot-a", 1_000_000

    def __call__(self) -> tuple[str, int]:
        return self.boot_id, self.ms


class World:
    """A supervisor whose stamp and boot clock are one clock (as in production)."""

    def __init__(self, where: Path) -> None:
        self.where = where
        self.sandbox = FakeSandbox()
        self.cg = dsw.ParentCgroups(self.sandbox)
        self.boot = Boot()
        self.n = 0
        self.ds = self.open()

    def stamp(self) -> int:
        self.n += 1
        return self.boot.ms * MS + self.n * 1_000

    def open(self, *, init: bool = True, **kw: Any) -> Supervisor:
        return dsw.supervisor(
            self.where,
            self.cg,
            boot=self.boot,
            layout="a1-parent",
            init=init,
            stamp=self.stamp,
            **kw,
        )

    def attached(self) -> tuple[str, str]:
        receipt = b.new_id(ReceiptId)
        attempt = b.new_id(AttemptId)
        reserved = self.ds.reserve(receipt)
        self.sandbox.create(
            receipt, program_ref("hang"), 5_000, cgroup_parent=reserved.cgroup_parent
        )
        self.ds.register(
            Registration(
                receipt_id=receipt,
                attempt_id=attempt,
                container_id=container_id_of(receipt),
                deadline_ms=5_000,
                grace_ms=1_000,
                p2_instance=b.new_id(BrokerInstanceId),
            )
        )
        self.ds.confirm_start(receipt)
        self.sandbox.start_created(receipt)
        self.ds.started(receipt, fake_pid(receipt))
        return str(receipt), str(attempt)

    @property
    def path(self) -> Path:
        return self.where / "deadline-supervisor.log"


@pytest.fixture
def stopped(tmp_path: Path) -> tuple[World, e6.Manifest, list[dict[str, Any]]]:
    w = World(tmp_path / "ds")
    receipt, attempt = w.attached()
    w.boot.ms += 6_000  # B
    w.ds.tick()
    w.boot.ms += 100
    w.ds.tick()
    manifest = e6.Manifest(
        record_id=str(w.ds.record_id),
        receipts={receipt: {"attempt_id": attempt, "case_id": "J", "expect": "deadline_stop"}},
    )
    w.ds.close()
    return w, manifest, e6.load_record(w.path, dsw.DS_KEY, manifest)


def _indices(events: list[dict[str, Any]]) -> tuple[int, int, int]:
    reg = next(i for i, e in enumerate(events) if e.get("kind") == "register")
    req = next(i for i, e in enumerate(events) if e.get("state") == "KILL_REQUESTED")
    kil = next(i for i, e in enumerate(events) if e.get("state") == "KILLED")
    return reg, req, kil


# ---------------------------------------------------------------- R06


def test_r06_genuine_evidence_passes_the_whole_population(stopped: Any) -> None:
    _, manifest, events = stopped
    verdicts = e6.judge_population(events, manifest, uncertainty_ns=1 * MS)
    assert e6.population_passes(verdicts), verdicts


def test_r06_missing_boot_ids_are_never_equal(stopped: Any) -> None:
    _, _, events = stopped
    reg, req, kil = (copy.deepcopy(events[i]) for i in _indices(events))
    reg.pop("boot_id")
    req["basis"].pop("boot_id")
    kil["basis"].pop("boot_id")
    assert e6.judge_j1(reg, req, kil, uncertainty_ns=0).result == e6.UNCONFIRMED


def test_r06_missing_inodes_are_never_the_same_cgroup(stopped: Any) -> None:
    _, _, events = stopped
    reg, req, kil = (copy.deepcopy(events[i]) for i in _indices(events))
    reg.pop("cg_ino", None)
    kil["basis"]["expected_ino"] = None
    kil["basis"]["obs"]["ino"] = None
    assert e6.judge_j1(reg, req, kil, uncertainty_ns=0).result == e6.UNCONFIRMED


def test_r06_a_populated_observation_never_passes_j1(stopped: Any) -> None:
    _, _, events = stopped
    reg, req, kil = (copy.deepcopy(events[i]) for i in _indices(events))
    kil["basis"]["obs"]["state"] = "populated"
    assert e6.judge_j1(reg, req, kil, uncertainty_ns=0).result == e6.UNCONFIRMED


def test_r06_a_later_request_is_not_the_reference(stopped: Any) -> None:
    _, _, events = stopped
    forged = copy.deepcopy(events)
    _, req, kil = _indices(forged)
    later = copy.deepcopy(forged[req])
    forged.insert(kil, later)  # a second request just before the KILLED
    forged[kil + 1]["basis"]["request_seq"] = kil
    assert e6.judge_j2(forged, kil + 1).result == e6.UNCONFIRMED


def test_r06_a_fabricated_no_request_marker_is_not_proof(stopped: Any) -> None:
    _, _, events = stopped
    forged = copy.deepcopy(events)
    _, _, kil = _indices(forged)
    forged[kil]["basis"].pop("request_seq")
    forged[kil]["basis"]["request"] = {"not_applicable": "no_stop_request"}
    assert e6.judge_j2(forged, kil).result == e6.UNCONFIRMED


def test_r06_a_missing_or_unexpected_receipt_fails_the_population(stopped: Any) -> None:
    _, manifest, events = stopped
    wider = e6.Manifest(
        manifest.record_id,
        {
            **manifest.receipts,
            "rcp_never_run": {"attempt_id": "x", "case_id": "J", "expect": "deadline_stop"},
        },
    )
    verdicts = e6.judge_population(events, wider, uncertainty_ns=MS)
    assert not e6.population_passes(verdicts)
    assert verdicts["rcp_never_run"].result == e6.UNCONFIRMED
    narrower = e6.Manifest(manifest.record_id, {})
    assert not e6.population_passes(e6.judge_population(events, narrower, uncertainty_ns=MS))


def test_r06_unauthenticated_or_foreign_records_are_refused(stopped: Any) -> None:
    w, manifest, _ = stopped
    with pytest.raises(e6.EvidenceError):
        e6.load_record(w.path, dsw.DS_KEY, e6.Manifest("another-record", manifest.receipts))
    data = w.path.read_text().replace('"KILLED"', '"RELEASED"', 1)
    w.path.write_text(data)
    with pytest.raises(e6.EvidenceError):
        e6.load_record(w.path, dsw.DS_KEY, manifest)


def test_r06_j3_only_classifies() -> None:
    assert e6.classify_j3({"kind": "register"}).result == e6.HISTORICAL_ONLY
    assert e6.classify_j3({"kind": "register", "timing": 3}).result == e6.NOT_APPLICABLE


# ---------------------------------------------------------------- R09


def _config(**kw: Any) -> dict[str, Any]:
    return {
        "case_id": "FC-01",
        "category": "fault_injection",
        "max_operations": 5,
        "max_processes": 64,
        "max_memory_bytes": 256 << 20,
        "max_input_bytes": 1 << 20,
        "max_output_bytes": 4096,
        "max_duration_s": 10.0,
        "cleanup_reserve_s": 2.0,
        **kw,
    }


def test_r09_bounds_are_exact_and_categories_known() -> None:
    # D63 (D62-04): the case/category/configuration binding moved into the
    # one approved RunSpec (test_d63_corrections_b); the bounds themselves
    # are still validated exactly here.
    assert e6._validate_bounds(_config()).max_operations == 5
    for bad in ({"category": "anything"}, {"max_operations": 0}, {"extra": 1}):
        with pytest.raises(e6.BoundsError):
            e6._validate_bounds(_config(**bad))


class Adapter:
    def __init__(
        self,
        *,
        limits: bool = True,
        token: str = "t1",  # noqa: S107 -- an emergency-stop id, not a secret
        cleanup: bool = True,
    ) -> None:
        self.limits, self.token, self.cleanup_ok = limits, token, cleanup
        self.calls: list[str] = []

    def arm_emergency_stop(self, until: float) -> str:
        self.calls.append("arm")
        return self.token

    def apply_limits(self, bounds: e6.RunBounds, deadline: float) -> dict[str, int] | None:
        self.calls.append("limits")
        if not self.limits:
            return None
        return {"max_processes": bounds.max_processes, "max_memory_bytes": bounds.max_memory_bytes}

    def execute(
        self, operation: str, payload: bytes, deadline: float, max_output_bytes: int
    ) -> bytes:
        self.calls.append(operation)
        return b"x" * 1000 if operation == "big" else b"ok"

    def cleanup(self, deadline: float) -> bool:
        self.calls.append("cleanup")
        return self.cleanup_ok

    def disarm_emergency_stop(self, token: str) -> bool:
        self.calls.append("disarm")
        return True


def test_r09_the_run_enforces_its_bounds_and_always_cleans_up() -> None:
    bounds = e6._validate_bounds(_config())
    now = {"t": 0.0}
    adapter = Adapter()

    def ten_calls() -> None:
        with e6.bounded_run(bounds, adapter, lambda: now["t"]) as run:
            for _ in range(10):
                run.call("op")

    with pytest.raises(e6.BoundExceededError):
        ten_calls()
    # D63 (D62-05): protection first, clean-up verified BEFORE disarming
    assert adapter.calls == ["arm", "limits", *["op"] * 5, "cleanup", "disarm"]
    adapter = Adapter()

    def late_call() -> None:
        with e6.bounded_run(bounds, adapter, lambda: now["t"]) as run:
            now["t"] = 9.0  # D65 (D64-04): inside the clean-up reserve (work ends at 8 s)
            run.call("op")

    with pytest.raises(e6.BoundExceededError):
        late_call()
    assert "op" not in adapter.calls  # past the duration: the call is never made
    now["t"] = 0.0

    def big_calls() -> None:
        with e6.bounded_run(bounds, Adapter(), lambda: 0.0) as run:
            for _ in range(5):
                run.call("big")

    with pytest.raises(e6.BoundExceededError):
        big_calls()


@pytest.mark.parametrize("adapter", [Adapter(limits=False), Adapter(token="")])
def test_r09_nothing_runs_without_limits_and_an_external_stop(adapter: Adapter) -> None:
    bounds = e6._validate_bounds(_config())
    ran = []
    with pytest.raises(e6.BoundsError), e6.bounded_run(bounds, adapter, lambda: 0.0):
        ran.append(True)
    assert ran == []
    assert "cleanup" in adapter.calls  # D63: clean-up after a failed preparation too


def test_r09_a_generic_ok_never_passes_preflight() -> None:
    generic = {item: {"ok": True} for item in e6.PREFLIGHT}
    # W53: never PASS; FAIL for every item once the approved expectation is given
    assert all(v.result != e6.PASS for v in e6.judge_preflight(generic).values())
    expected = e6.preflight_expected(expected_doc())
    assert all(v.result == e6.FAIL for v in e6.judge_preflight(generic, expected).values())
    assert e6.judge_preflight({})["PF-01"].result == e6.UNCONFIRMED
    good = {
        "release": "6.8.0-45-generic",
        "tracepoints": [
            "cgroup:cgroup_rmdir",
            "cgroup:cgroup_attach_task",
            "sched:sched_process_exit",
            "sched:sched_process_fork",  # W53 (W51-D3): the fifth tracepoint
            "signal:signal_generate",
        ],
    }
    assert e6.judge_preflight({"PF-01": good})["PF-01"].result == e6.PASS
    restart3 = {
        "unit_settings": {**e6.REQUIRED_UNIT_SETTINGS, "RestartUSec": "3s"},
        "invocation_id": "x",
    }
    assert e6.judge_preflight({"PF-03": restart3})["PF-03"].result == e6.FAIL


# ---------------------------------------------------------------- R10


TMPFS = "tmpfs /tmp tmpfs rw,nosuid,nodev,noexec,relatime,size=16384k 0 0"


@pytest.mark.parametrize(
    ("lines", "result"),
    [
        ([f"mount={TMPFS}", "probe=ok", "result=enospc", "written_mib=16"], e6.PASS),
        ([f"mount={TMPFS}", "probe=ok", "result=enospc", "written_mib=0"], e6.FAIL),
        ([f"mount={TMPFS}", "probe=failed", "result=enospc", "written_mib=16"], e6.FAIL),
        ([f"mount={TMPFS}", "probe=ok", "result=other_failure", "written_mib=3"], e6.FAIL),
        (
            [
                "mount=tmpfs /tmp tmpfs rw,size=65536k 0 0",
                "probe=ok",
                "result=enospc",
                "written_mib=16",
            ],
            e6.FAIL,
        ),
        (
            [f"mount={TMPFS}", "probe=ok", "result=enospc", "written_mib=16", "written_mib=1"],
            e6.UNCONFIRMED,
        ),
    ],
)
def test_r10_tmpfs_needs_the_mount_the_probe_and_the_boundary(
    lines: list[str], result: str
) -> None:
    assert e6.judge_tmpfs_limit("\n".join(lines), limit_mib=16).result == result


@pytest.mark.parametrize(
    ("lines", "result"),
    [
        (
            [
                f"mount={TMPFS}",
                "prep=copied_equal",
                "mode=755",
                "exec_rc=126",
                "exec_err=sh: /tmp/bb: Permission denied",
            ],
            e6.PASS,
        ),
        ([f"mount={TMPFS}", "prep=copied_equal", "mode=755", "exec_rc=0", "exec_err="], e6.FAIL),
        (
            [f"mount={TMPFS}", "prep=failed", "mode=", "exec_rc=126", "exec_err=Permission denied"],
            e6.FAIL,
        ),
        (
            [
                "mount=tmpfs /tmp tmpfs rw,size=16384k 0 0",
                "prep=copied_equal",
                "mode=755",
                "exec_rc=126",
                "exec_err=Permission denied",
            ],
            e6.FAIL,
        ),
        (
            [
                f"mount={TMPFS}",
                "prep=copied_equal",
                "mode=644",
                "exec_rc=126",
                "exec_err=Permission denied",
            ],
            e6.FAIL,
        ),
    ],
)
def test_r10_noexec_needs_a_checked_executable_and_the_noexec_mount(
    lines: list[str], result: str
) -> None:
    assert e6.judge_noexec("\n".join(lines)).result == result


def test_r10_the_programs_print_their_evidence_and_e5s_are_unchanged() -> None:
    assert "probe=ok" in DIAGNOSTIC_PROGRAMS["diag.tmpfs_limit_v2"]
    assert "written_mib=" in DIAGNOSTIC_PROGRAMS["diag.tmpfs_limit_v2"]
    assert "prep=copied_equal" in DIAGNOSTIC_PROGRAMS["diag.tmpfs_noexec_v2"]
    assert "exec_rc=" in DIAGNOSTIC_PROGRAMS["diag.tmpfs_noexec_v2"]
    assert "limited=$n" in DIAGNOSTIC_PROGRAMS["diag.tmpfs_limit"]  # E-5's, unchanged


# ---------------------------------------------------------------- R11


@pytest.mark.parametrize(
    ("path", "affected"),
    [
        ("tests/conftest.py", True),
        ("tests/support/builders.py", True),
        ("tests/unit/conftest.py", True),
        ("pyproject.toml", True),
        ("uv.lock", True),
        (".github/workflows/ci.yml", True),
        ("src/agent_core/x.py", True),
        ("tests/unit/test_a.py", True),  # the case's own file
        ("tests/unit/test_other.py", False),
        ("docs/STATUS.md", False),
    ],
)
def test_r11_shared_fixtures_and_configuration_affect_every_case(path: str, affected: bool) -> None:
    assert nv1.affects(path, "tests/unit/test_a.py") is affected


def test_r11_only_an_approved_digest_authenticates(tmp_path: Path) -> None:
    xml = tmp_path / "r.xml"
    xml.write_text(
        "<testsuites><testsuite>"
        '<testcase classname="tests.unit.test_a" name="t"/>'
        "</testsuite></testsuites>"
    )
    commit = "a" * 40
    meta = {"commit": commit, "selection": "x", "environment_id": "env-1", "config_digest": "c1"}
    assert nv1.authenticate(xml, **meta, approved=set()) is None
    import hashlib

    digest = hashlib.sha256(xml.read_bytes()).hexdigest()
    found = nv1.authenticate(xml, **meta, approved={(digest, commit, "x", "env-1", "c1")})
    assert found is not None
    case = nv1.Case("tests/unit/test_a.py::t", "FAILED", "AREA_UNSAFE")
    here = {"environment_id": "env-1", "config_digest": "c1"}
    changed = nv1.decide(
        [case], found, current_commit="b" * 40, changed_paths={"tests/conftest.py"}, **here
    )
    assert changed[0].status == nv1.TARGETED
    same = nv1.decide([case], found, current_commit="b" * 40, changed_paths={"docs/x.md"}, **here)
    assert same[0].status == nv1.REUSABLE
    assert case.outcome == "FAILED"  # the historical result is never changed


# ---------------------------------------------------------------- remaining I-2


def _case(case_id: str) -> cases.CaseDef:
    return next(c for c in cases.CASES if c.case_id == case_id)


def _probe(w: World) -> cases.Probe:
    # D65 (D64-07): the harness's own observation of one admission attempt
    return harness.probe(w.ds, monitor=harness.monitored(w.ds))


@pytest.mark.parametrize(
    ("case_id", "state"),
    [
        ("FC-01", "ATTACHED"),
        ("FC-02", "ATTACHED"),
        ("FC-03", "ATTACHED"),
        ("FC-04", "ATTACHED"),
        ("FC-05", "ATTACHED"),
        ("FC-09", "ATTACHED"),
    ],
)
def test_fault_cases_on_the_fake_adapter(tmp_path: Path, case_id: str, state: str) -> None:
    w = World(tmp_path / "ds")
    receipt, _ = w.attached()
    target = parent_name(ReceiptId(receipt))
    adapter = cases.FakeFaultAdapter(w.cg, w.sandbox)
    case = _case(case_id)
    adapter.apply(case.fault, target)
    w.boot.ms += 6_000
    w.ds.tick()
    probed = _probe(w)
    w.ds.tick()
    events = w.ds.record_entries()
    x = cases.CaseExecution(
        "run-1", case_id, receipt, state, probes=(probed,), kills=harness.kills_of(w.cg)
    )
    verdict = cases.evaluate_case(case, x, events)
    if "removal" in case.evidence:
        # D65 (D64-07): the removal evidence is derived from a verified
        # diagnostic collection, never a supplied verdict; the fake run has
        # none here, so the case stays UNCONFIRMED (before D65: a supplied
        # PASS verdict made it PASS)
        assert verdict.result == e6.UNCONFIRMED, verdict
        assert any("removal" in r for r in verdict.reasons)
    else:
        assert verdict.result == e6.PASS, verdict
    adapter.restore(case.fault, target)


def test_reservation_stage_case_on_the_fake_adapter(tmp_path: Path) -> None:
    w = World(tmp_path / "ds")
    receipt = b.new_id(ReceiptId)
    w.ds.reserve(receipt)
    cases.FakeFaultAdapter(w.cg, w.sandbox).apply("process_in_reservation", parent_name(receipt))
    w.ds.tick()
    probed = _probe(w)
    w.ds.tick()
    x = cases.CaseExecution("run-1", "RS-01", str(receipt), "RESERVED", probes=(probed,))
    verdict = cases.evaluate_case(_case("RS-01"), x, w.ds.record_entries())
    assert verdict.result == e6.PASS, verdict


def test_sv_unit_restart_on_the_fake_adapter(tmp_path: Path) -> None:
    w = World(tmp_path / "ds")
    receipt, _ = w.attached()
    w.ds.close()
    w.sandbox.containers[ReceiptId(receipt)].state = SandboxState.STOPPED  # KillMode=control-group
    w.cg.parents.pop(parent_name(ReceiptId(receipt)), None)  # systemd removed the cgroup
    again = w.open(init=False, instance_id="ds-2")  # a new invocation
    w.boot.ms += 20_000
    again.tick()
    events = again.record_entries()
    change = cases.invocation_change(events, receipt)  # from the record itself
    assert change is not None
    assert change[0] != change[1]
    x = cases.CaseExecution("run-1", "SV-01", receipt, "ATTACHED")
    verdict = cases.evaluate_case(_case("SV-01"), x, events)
    assert verdict.result == e6.PASS, verdict


def test_the_case_evaluation_fails_closed() -> None:
    register = {"kind": "register", "receipt_id": "r", "target": "t", "invocation": "i"}
    killed = {
        "kind": "state",
        "receipt_id": "r",
        "state": "KILLED",
        "basis": {"confirmation_basis": "recorded_processes_ended"},
    }
    request = {"kind": "state", "receipt_id": "r", "state": "KILL_REQUESTED"}
    case = _case("FC-09")
    refused = cases.Probe("reserve", 2, "i", refused=True)
    x = cases.CaseExecution("run-1", "FC-09", "r", "ATTACHED", probes=(refused,))
    assert cases.evaluate_case(case, x, [register, request, killed]).result == e6.FAIL
    unprobed = cases.CaseExecution("run-1", "FC-09", "r", "ATTACHED")
    assert cases.evaluate_case(case, unprobed, [register, request]).result == e6.UNCONFIRMED
    other = cases.CaseExecution("run-1", "FC-09", "r", "REGISTERED")
    assert cases.evaluate_case(case, other, [register]).result == e6.UNCONFIRMED
    admitted = cases.CaseExecution(
        "run-1", "FC-09", "r", "ATTACHED", probes=(cases.Probe("reserve", 2, "i", refused=False),)
    )
    assert cases.evaluate_case(case, admitted, [register, request]).result == e6.FAIL


def test_cross_uid_inbox_judgement() -> None:
    good = cases.InboxFacts(1001, 2002, 0o100640, 1, False, 1001, 2002, True, False, True)
    assert cases.judge_inbox(good).result == e6.PASS
    for change in (
        {"mode": 0o100644},
        {"nlink": 2},
        {"is_symlink": True},
        {"owner_uid": 0},
        {"other_read_ok": True},
        {"handoff_refused_on_bad_input": False},
        {"mode": 0o010640},
    ):
        facts = cases.InboxFacts(**{**good.__dict__, **change})
        assert cases.judge_inbox(facts).result == e6.FAIL


def test_isolation_and_resource_judgements() -> None:
    zero = "0000000000000000"
    assert (
        cases.judge_isolation("ISO-CAP", {"CapEff": zero, "CapPrm": zero, "CapBnd": zero}).result
        == e6.PASS
    )
    assert cases.judge_isolation("ISO-CAP", {"CapEff": zero}).result == e6.FAIL
    assert (
        cases.judge_isolation(
            "RES-PIDS", {"forked": "63", "limit": "64", "stopped_by": "EAGAIN"}
        ).result
        == e6.PASS
    )
    assert (
        cases.judge_isolation(
            "RES-PIDS", {"forked": "200", "limit": "64", "stopped_by": "EAGAIN"}
        ).result
        == e6.FAIL
    )
    assert (
        cases.judge_isolation("ISO-NET", {"interfaces": "lo", "sink_probe": "reached"}).result
        == e6.FAIL
    )
    assert cases.judge_isolation("UNKNOWN", {}).result == e6.UNCONFIRMED


def _collector() -> TraceCollector:
    c = TraceCollector(expected_cpus=frozenset({0, 1}), max_events=10)
    c.online_before = c.online_after = frozenset({0, 1})
    return c


def test_trace_completeness_membership_and_attribution() -> None:
    c = _collector()
    c.window = (0, 100)
    c.tgid_of = {501: 500}
    for ev in (
        TraceEvent(0, 10, 100, "sched:sched_process_fork", {"parent_pid": 100, "child_pid": 101}),
        TraceEvent(1, 20, 101, "sched:sched_process_exit", {}),
        TraceEvent(0, 30, 100, "sched:sched_process_exit", {}),
        TraceEvent(1, 40, 501, "cgroup:cgroup_rmdir", {"id": 7}),
        TraceEvent(0, 5, 1, "signal:signal_generate", {"sig": 9}),
    ):
        c.add(ev)
    c.stats = {0: CpuStats(3, 0, 0, 3), 1: CpuStats(2, 0, 0, 2)}
    assert c.complete().result == e6.PASS
    created, exits, consistent = c.lifetimes({(100, 0)})
    assert created == {(101, 10)}  # D63 (D62-08): an identity is (pid, start)
    assert consistent
    assert (
        e6.termination_from_trace(
            window_complete=True, members_at_start={(100, 0)}, created=created, exits=exits
        ).result
        == e6.PASS
    )
    who = c.removal_actor(
        7,
        expected_ino=7,
        known_at_start={"ds": e6.Identity(500, 1)},
        known_at_end={"ds": e6.Identity(500, 1)},
    )
    assert who == "ds"
    assert len(c.signals()) == 1  # the A/B evidence is kept


@pytest.mark.parametrize("change", ["loss", "cpu_missing", "overflow", "mismatch", "cpu_offline"])
def test_an_incomplete_trace_window_is_never_complete(change: str) -> None:
    c = _collector()
    c.window = (0, 100)
    c.add(TraceEvent(0, 1, 1, "sched:sched_process_exit", {}))
    c.stats = {0: CpuStats(1, 0, 0, 1), 1: CpuStats(0, 0, 0, 0)}
    if change == "loss":
        c.stats[1] = CpuStats(0, 1, 0, 0)
    elif change == "cpu_missing":
        del c.stats[1]
    elif change == "overflow":
        c.max_events = 1
        c.add(TraceEvent(1, 2, 2, "sched:sched_process_exit", {}))
    elif change == "mismatch":
        c.stats[0] = CpuStats(2, 0, 0, 2)
    else:
        c.online_after = frozenset({0})
    assert c.complete().result == e6.UNCONFIRMED
    assert c.removal_actor(7, expected_ino=7, known_at_start={}, known_at_end={}) == "actor_unknown"


def test_the_run_is_accepted_only_whole(tmp_path: Path) -> None:
    # D65 (D64-07): the one entry point, on ORIGINAL evidence (before:
    # ``accept_run`` over supplied verdicts)
    spec, evidence, _ = harness.synthetic_run(tmp_path / "a")
    assert cases.accept_e6(spec, evidence).result == e6.PASS
    spec, evidence, _ = harness.synthetic_run(tmp_path / "b")
    one_case = dataclasses.replace(evidence, executions=evidence.executions[:1])
    assert cases.accept_e6(spec, one_case).result != e6.PASS
    no_trace = dataclasses.replace(evidence, traces=())
    assert cases.accept_e6(spec, no_trace).result != e6.PASS


def test_no_case_definition_is_left_without_an_expectation() -> None:
    ids = [c.case_id for c in cases.CASES]
    assert len(ids) == len(set(ids))
    for c in cases.CASES:
        assert set(c.states) == set(c.expected)
        assert c.category in e6.CATEGORIES
    assert json.dumps(sorted(ids))  # a fixed, printable catalogue
