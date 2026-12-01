"""W16: environment-independent parts of the real adapters -- strict,
bounded parsing of documented formats, missing-data rejection and explicit
unavailability. No systemd, Docker, cgroup or tracefs is touched: inputs
are synthetic texts and temporary directories."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from agent_core.adapters.sqlite_journal import SqliteJournal
from agent_core.types.errors import SandboxUnavailableError
from support import e6_harness as harness
from support import ledger_world as lw
from support import runtime_world as w
from support import sandbox_world as sw
from support.e6_adapters import AdapterMissingError
from support.e6_independent import CpuCounters
from support.e6_real_adapters import (
    AdapterDataError,
    EmergencyStopClient,
    JournalFileP1Reader,
    LocalEvidenceStore,
    UnavailableEmergencyStop,
    UnavailableEvidenceStore,
    UnitPropertiesInspector,
    cgroup_snapshot,
    cleanup_verdict,
    parse_container_inspect,
    parse_cpu_max,
    parse_cpu_stat,
    parse_limit,
    parse_procs,
    parse_unit_show,
)

INV = "0123456789abcdef0123456789abcdef"
UNIT = f"InvocationID={INV}\nResult=watchdog\nActiveState=failed\nMainPID=0\nNRestarts=1\n"


# ---------------------------------------------------------------- systemd


def test_w16_unit_properties_are_parsed_strictly() -> None:
    state = parse_unit_show(UNIT)
    assert (state.invocation_id, state.result, state.active_state) == (INV, "watchdog", "failed")
    inspector = UnitPropertiesInspector(lambda: UNIT)
    assert inspector.invocation_id() == INV
    assert inspector.result_of(INV) == "watchdog"
    assert inspector.result_of("f" * 32) is None  # an older invocation: unknown


@pytest.mark.parametrize(
    "text",
    [
        UNIT.replace("Result=watchdog", "Result=exploded"),  # not a documented value
        UNIT.replace(f"InvocationID={INV}", "InvocationID=xyz"),
        UNIT + "Result=success\n",  # given twice
        UNIT.replace("NRestarts=1\n", ""),  # missing
        UNIT.replace("MainPID=0", "MainPID=-1"),
        UNIT + "garbage\n",
        "x=" + "y" * (70 << 10),  # over the bound
    ],
)
def test_w16_malformed_unit_text_is_refused(text: str) -> None:
    with pytest.raises(AdapterDataError):
        parse_unit_show(text)


def test_w16_a_running_unit_has_no_result_yet() -> None:
    running = UNIT.replace("ActiveState=failed", "ActiveState=active")
    assert UnitPropertiesInspector(lambda: running).result_of(INV) is None


# ---------------------------------------------------------------- cgroup v2


def _cgroup(root: Path, rel: str, **files: str) -> None:
    base = root / rel
    base.mkdir(parents=True)
    defaults = {
        "cpu.stat": "usage_usec 1000\nuser_usec 600\nsystem_usec 400\nnr_periods 10\n"
        "nr_throttled 2\nthrottled_usec 500\n",
        "cpu.max": "100000 100000\n",
        "memory.max": "268435456\n",
        "pids.max": "64\n",
        "memory.events": "low 0\nhigh 0\nmax 0\noom 0\noom_kill 0\n",
        "cgroup.procs": "101\n102\n",
    }
    defaults.update(files)
    for name, text in defaults.items():
        (base / name).write_text(text)


def test_w16_a_cgroup_snapshot(tmp_path: Path) -> None:
    _cgroup(tmp_path, "agent/run-1")
    snap = cgroup_snapshot(tmp_path, "agent/run-1")
    assert snap.cpu == CpuCounters(1000, 10, 2, 500)
    assert (snap.cpu_quota_us, snap.cpu_period_us) == (100_000, 100_000)
    assert (snap.memory_max, snap.pids_max, snap.oom_kills) == (268435456, 64, 0)
    assert snap.procs == (101, 102)
    assert snap.inode == (tmp_path / "agent/run-1").stat().st_ino


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("cpu.stat", "usage_usec 1\nnr_periods 1\nnr_throttled 0\n"),  # missing throttled_usec
        ("cpu.stat", "usage_usec 1\nusage_usec 2\n"),
        ("cpu.max", "100000\n"),
        ("cpu.max", "100000 0\n"),
        ("memory.max", "lots\n"),
        ("memory.events", "oom 0\n"),  # missing oom_kill
        ("cgroup.procs", "101\n101\n"),
    ],
)
def test_w16_malformed_cgroup_files_are_refused(tmp_path: Path, name: str, text: str) -> None:
    _cgroup(tmp_path, "g", **{name: text})
    with pytest.raises(AdapterDataError):
        cgroup_snapshot(tmp_path, "g")


def test_w16_cgroup_reads_never_follow_links_or_leave_the_root(tmp_path: Path) -> None:
    _cgroup(tmp_path, "real")
    (tmp_path / "alias").symlink_to(tmp_path / "real")
    with pytest.raises(AdapterDataError):
        cgroup_snapshot(tmp_path, "alias")
    with pytest.raises(AdapterDataError):
        cgroup_snapshot(tmp_path, "../outside")
    os.remove(tmp_path / "real" / "pids.max")
    (tmp_path / "real" / "pids.max").symlink_to(tmp_path / "real" / "memory.max")
    with pytest.raises(AdapterDataError):
        cgroup_snapshot(tmp_path, "real")


def test_w16_single_value_parsers() -> None:
    assert parse_cpu_max("max 100000\n") == (None, 100000)
    assert parse_limit("max\n", "pids.max") is None
    assert parse_procs("") == ()
    assert parse_cpu_stat("usage_usec 0\nnr_periods 0\nnr_throttled 0\nthrottled_usec 0\n") == (
        CpuCounters(0, 0, 0, 0)
    )


# ---------------------------------------------------------------- Docker


def _inspect(**changes: Any) -> str:
    doc: dict[str, Any] = {
        "Id": "a" * 64,
        "State": {"Status": "running", "Pid": 4242},
        "HostConfig": {
            "CgroupParent": "/agent/run-1",
            "Memory": 268435456,
            "PidsLimit": 64,
            "NanoCpus": 1_000_000_000,
            "ReadonlyRootfs": True,
            "NetworkMode": "none",
            "CapDrop": ["ALL"],
            "SecurityOpt": ["no-new-privileges"],
            "UsernsMode": "",
        },
    }
    for path, value in changes.items():
        target = doc
        *parents, last = path.split("__")
        for p in parents:
            target = target[p]
        if value is KeyError:
            del target[last]
        else:
            target[last] = value
    return json.dumps([doc])


def test_w16_container_facts() -> None:
    facts = parse_container_inspect(_inspect())
    assert facts.pid == 4242
    assert facts.cap_drop == ("ALL",)
    assert facts.readonly_rootfs is True


@pytest.mark.parametrize(
    "text",
    [
        _inspect(Id="short"),
        _inspect(State__Status="zombie"),
        _inspect(State__Pid=True),
        _inspect(HostConfig__Memory=KeyError),
        _inspect(HostConfig__CapDrop=[1]),
        "[]",
        "not json",
        json.dumps([{"Id": "a" * 64}, {"Id": "b" * 64}]),
    ],
)
def test_w16_malformed_docker_inspect_is_refused(text: str) -> None:
    with pytest.raises(AdapterDataError):
        parse_container_inspect(text)


# ---------------------------------------------------------------- P1 journal file


def test_w16_p1_readings_from_the_journal_file(tmp_path: Path) -> None:
    """The product opens P1's journal FILE read-only; the readings match what
    P1's live state held, with the ledger position."""
    st, broker = sw.setup(tmp_path)
    attempt = sw.consumed(st, program="hang")
    with pytest.raises(SandboxUnavailableError):
        sw.run_with(st, broker, attempt, stopped=lambda: True)
    live = harness.p1_outcomes(st, [attempt.attempt_id])[str(attempt.attempt_id)]
    broker.close()
    st.journal.close()
    reader = JournalFileP1Reader(
        st.path,
        lambda p: SqliteJournal.open_read_only(p, clock=lw.ManualClock(), keys=st.keys),
        lambda journal: w.machine(journal).state,
    )
    (reading,) = reader.readings([str(attempt.attempt_id)])
    assert reading["attempt_state"] == live.attempt_state == "OUTCOME_UNKNOWN"
    assert reading["reservation_state"] == live.reservation_state
    assert reading["journal_seq"] == reading["attempt_head"] > 0
    assert reader.readings(["att-unknown"]) == []


# ---------------------------------------------------------------- emergency stop


class _Service:
    def __init__(self, **answers: Any) -> None:
        self.answers = answers
        self.calls: list[dict[str, Any]] = []

    def __call__(self, request: Any) -> Any:
        self.calls.append(dict(request))
        return self.answers[request["op"]]


GOOD = {"token": "tok-12345678", "armed_until": 100.0}


def test_w16_the_emergency_stop_client_validates_every_answer() -> None:
    service = _Service(
        arm={**GOOD, "state": "armed"},
        disarm={**GOOD, "state": "released"},
        status={**GOOD, "state": "fired"},
    )
    client = EmergencyStopClient(service)
    assert client.arm_emergency_stop(90.0) == "tok-12345678"
    assert client.disarm_emergency_stop("tok-12345678") is True
    assert client.emergency_fired("tok-12345678") is True


@pytest.mark.parametrize(
    "arm",
    [
        {**GOOD, "state": "released"},  # not armed
        {**GOOD, "state": "armed", "armed_until": 10.0},  # shorter than asked
        {**GOOD, "state": "maybe"},
        {"token": "x", "state": "armed", "armed_until": 100.0},
        {**GOOD, "state": "armed", "extra": 1},
        None,
    ],
)
def test_w16_an_invalid_arm_answer_is_of_unknown_outcome(arm: Any) -> None:
    client = EmergencyStopClient(_Service(arm=arm))
    with pytest.raises(AdapterDataError):
        client.arm_emergency_stop(90.0)


def test_w16_an_answer_for_another_token_is_refused() -> None:
    client = EmergencyStopClient(
        _Service(status={"token": "tok-other-0001", "state": "armed", "armed_until": 1.0})
    )
    with pytest.raises(AdapterDataError):
        client.emergency_fired("tok-12345678")


# ---------------------------------------------------------------- clean-up and storage


def test_w16_cleanup_needs_an_explicit_proof_per_resource() -> None:
    proof = {"container": True, "cgroup": True, "unit": True, "trace_instance": True}
    assert cleanup_verdict(proof) == (True, [])
    for name in proof:
        for value in (False, None):
            ok, problems = cleanup_verdict({**proof, name: value})
            assert not ok
            assert problems
    ok, _ = cleanup_verdict({k: v for k, v in proof.items() if k != "unit"})
    assert not ok
    ok, problems = cleanup_verdict({**proof, "elsewhere": True})
    assert not ok


def test_w16_the_local_evidence_store_is_write_once_and_verified(tmp_path: Path) -> None:
    store = LocalEvidenceStore(tmp_path, max_bytes=1024)
    digest = store.put("run-1", b"evidence")
    assert store.put("run-1", b"evidence") == digest  # idempotent, never overwritten
    assert store.get("run-1", digest) == b"evidence"
    target = tmp_path / "run-1" / digest
    os.chmod(target, 0o600)
    target.write_bytes(b"changed")
    with pytest.raises(AdapterDataError):
        store.get("run-1", digest)
    with pytest.raises(AdapterDataError):
        store.put("run-1", b"x" * 2048)
    with pytest.raises(AdapterDataError):
        store.get("run-1", "not-a-digest")


def test_w16_environment_dependent_adapters_stay_blocked() -> None:
    with pytest.raises(AdapterMissingError, match="E6_ADAPTER_MISSING"):
        UnavailableEmergencyStop().arm_emergency_stop(1.0)
    with pytest.raises(AdapterMissingError, match="E6_ADAPTER_MISSING"):
        UnavailableEvidenceStore().put("run-1", b"")
