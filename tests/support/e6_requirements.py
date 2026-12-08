"""W8 (provisional): the E-6 requirement inventory and its traceability.

One row per requirement of the authoritative plan -- D55 section 9 (as
corrected by D57 section 7), D55 sections 7 and 11.1, D57 section 6 and
D53 section 7 -- with the case that exercises it, what exists, what is
missing, the evidence it needs and what must hold before it can run.
``render_markdown`` writes ``docs/e6/REQUIREMENT_TRACEABILITY.md``.

Nothing here fixes the formal test count (D55 9.1, D57 7.4: only after the
independent review and the owner's approval). Rows whose mapping is not
settled carry ``blocker``.

``kind``:
- ``case``: judged by an ``e6_cases`` case (fault, supervisor, reservation,
  population)
- ``judge``: judged by a validator over evidence (preflight, timing, output)
- ``rerun``: an existing test re-run on the VM (no new harness)
- ``procedure``: a manual or independent procedure, not a harness case
- ``local``: needs no real environment (synthetic development tests only)
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any


@dataclass(frozen=True)
class Requirement:
    rid: str
    group: str
    source: str
    summary: str
    kind: str
    cases: tuple[str, ...]
    env: str  # L, V, V+root, I (D55 9.1)
    existing: str
    implemented: str
    missing: str
    evidence: str
    prerequisites: str
    blocker: str = ""


R = Requirement
D55, D57, D53 = "D55", "D57", "D53"
VM = "approved E-6 VM; RunSpec approved"
ROOT = "approved E-6 VM with root fault injection (D55 12.1 category 6)"

P5 = [
    R(
        "P5-1",
        "P-5",
        f"{D55} 9.2",
        "overdue CANCELLING/RECOVERING escalated within one cycle",
        "rerun",
        (),
        "L",
        "test_wp2_04_p5.py::test_item1_*",
        "none needed",
        "none",
        "L test result",
        "none",
    ),
    R(
        "P5-2",
        "P-5",
        f"{D55} 9.2",
        "the monitor approves nothing",
        "rerun",
        (),
        "L",
        "test_wp2_04_p5.py::test_item2_*",
        "none needed",
        "none",
        "L test result",
        "none",
    ),
    R(
        "P5-3",
        "P-5",
        f"{D55} 9.2",
        "an ignored SIGTERM is killed after the grace",
        "case",
        ("J-01",),
        "V",
        "test_wp2_04_p5_docker.py::test_item3_*",
        "J1/J2 judges (e6_evidence)",
        "a deadline-stop execution on the VM",
        "main record, trace window",
        VM,
    ),
    R(
        "P5-4",
        "P-5",
        f"{D55} 9.2",
        "owner stop leaves OUTCOME_UNKNOWN with its hold",
        "case",
        ("FC-08",),
        "V",
        "test_wp2_04_p5.py::test_item4_*",
        "FC-08 one-execution Fake (D65)",
        "the real P1 journal reader",
        "P1 journal, DS record",
        VM,
    ),
    R(
        "P5-5",
        "P-5",
        f"{D55} 9.2",
        "child failure is unknown and never retried",
        "rerun",
        (),
        "V",
        "test_wp2_04_p5.py::test_item5_*",
        "none",
        "a run combined with the real DS",
        "P1 journal",
        VM,
    ),
    R(
        "P5-6",
        "P-5",
        f"{D55} 9.2",
        "clock moved back does not extend a deadline",
        "procedure",
        (),
        "V+root",
        "test_wp2_04_p5.py::test_item6_*",
        "none",
        "destructive clock procedure (T-04)",
        "DS record boot times",
        ROOT,
    ),
    R(
        "P5-7",
        "P-5",
        f"{D55} 9.2",
        "a failing monitor cycle changes nothing",
        "local",
        (),
        "L",
        "test_wp2_04_p5.py::test_item7_*",
        "none needed",
        "none",
        "L test result",
        "none",
    ),
    R(
        "P5-8",
        "P-5",
        f"{D55} 9.2",
        "after P1 SIGKILL the container still stops",
        "case",
        ("J-01",),
        "V",
        "test_wp2_04_p5_docker.py::test_items_8_h_a_*",
        "J1/J2 judges",
        "a P1-killed execution on the VM",
        "main record, Docker exit",
        VM,
    ),
    R(
        "P5-9",
        "P-5",
        f"{D55} 9.2",
        "leftovers reaped after a restart",
        "rerun",
        (),
        "I",
        "test_wp2_04_p5_docker.py::test_item9_*, test_sr04_docker_io_residual.py::"
        "test_docker_the_restart_sweeps_*",
        "none",
        "I configuration",
        "P2 record",
        VM,
    ),
    R(
        "P5-10",
        "P-5",
        f"{D55} 9.2",
        "failed self-diagnosis refuses every start",
        "rerun",
        (),
        "V",
        "test_wp2_03_docker.py::test_a_failed_self_diagnosis_refuses_every_start",
        "none",
        "MAC removal on the VM (category 6)",
        "start refusals",
        ROOT,
    ),
    R(
        "P5-A",
        "P-5",
        f"{D55} 9.2",
        "stop without P1 and P2",
        "case",
        ("J-01",),
        "V",
        "test_wp2_04_p5_docker.py::test_both_down_*",
        "J1/J2 judges",
        "P2-stop and DS-only executions kept apart",
        "main record",
        VM,
    ),
    R(
        "P5-B",
        "P-5",
        f"{D55} 9.2",
        "code inside can stop PID 1 (recorded, not a protection)",
        "rerun",
        (),
        "V",
        "test_wp2_04_p5_docker.py::test_item_b_*",
        "none",
        "none",
        "observation record",
        VM,
    ),
    R(
        "P5-C",
        "P-5",
        f"{D55} 9.2",
        "one liveness record",
        "local",
        (),
        "L",
        "test_wp2_04_p5.py::test_item_c_*",
        "none",
        "old-DB compatibility test identity",
        "L test result",
        "none",
        "the compatibility test is not identified (D55 9.2)",
    ),
    R(
        "P5-D",
        "P-5",
        f"{D55} 9.2",
        "new runs refused while P2 is down",
        "rerun",
        (),
        "V",
        "test_wp2_02_os_users.py (function not identified)",
        "none",
        "a direct test function",
        "refusal record",
        VM,
        "no identified test function",
    ),
    R(
        "P5-E",
        "P-5",
        f"{D55} 9.2",
        "attempt while P2 is down",
        "rerun",
        (),
        "V",
        "test_wp2_04_p5_docker.py::test_item_e_*",
        "none",
        "V+L combination",
        "records",
        VM,
    ),
    R(
        "P5-F",
        "P-5",
        f"{D55} 9.2",
        "old-epoch liveness records not trusted",
        "local",
        (),
        "L",
        "test_wp2_04_p5.py::test_item_f_*",
        "none needed",
        "none",
        "L test result",
        "none",
    ),
    R(
        "P5-G",
        "P-5",
        f"{D55} 9.2",
        "IPC: UID, ID, duplicate, old epoch",
        "rerun",
        (),
        "V",
        "test_wp2_02_os_users.py::test_p2_refuses_a_peer_that_is_not_p1 and 2 more",
        "none",
        "receipt-duplicate and old-epoch real tests not identified",
        "refusal record",
        VM,
        "test identities not settled",
    ),
    R(
        "P5-H",
        "P-5",
        f"{D55} 9.2",
        "after P1 SIGKILL the deadline still stops it",
        "case",
        ("J-01",),
        "V",
        "test_items_8_h_a_*",
        "J1/J2 judges",
        "VM execution",
        "main record",
        VM,
    ),
]

SELF_DIAGNOSIS = [
    R(
        "HC-1..9",
        "self-diagnosis",
        f"{D55} 9.3",
        "nine implementation health checks",
        "rerun",
        (),
        "V",
        "test_e5_conforming_host.py::test_container_profile_passes_all_nine_*",
        "none",
        "none",
        "self-diagnosis result",
        VM,
    ),
    R(
        "DQ-1",
        "self-diagnosis",
        f"{D57} 7.3",
        "not root inside",
        "rerun",
        (),
        "V",
        "test_wp2_03_docker.py::test_the_isolation_checks_hold_inside_the_container[diag.identity]",
        "none",
        "none",
        "diagnostic output",
        VM,
    ),
    R(
        "DQ-2",
        "self-diagnosis",
        f"{D57} 7.3",
        "capabilities 0 (CapEff, CapPrm, CapBnd)",
        "judge",
        ("ISO-CAP",),
        "V",
        "[diag.status] (CapEff only)",
        "e6_cases.judge_isolation ISO-CAP",
        "a program printing all three",
        "diagnostic output",
        VM,
    ),
    R(
        "DQ-3",
        "self-diagnosis",
        f"{D57} 7.3",
        "NoNewPrivs 1",
        "judge",
        ("ISO-NNP",),
        "V",
        "[diag.status]",
        "e6_cases.judge_isolation ISO-NNP",
        "none",
        "diagnostic output",
        VM,
    ),
    R(
        "DQ-4",
        "self-diagnosis",
        f"{D57} 7.3",
        "seccomp 2 and refused forbidden operations",
        "judge",
        ("ISO-SECCOMP",),
        "V",
        "[diag.status] (Seccomp only)",
        "e6_cases.judge_isolation",
        "a forbidden-operation attempt program",
        "diagnostic output",
        VM,
    ),
    R(
        "DQ-5",
        "self-diagnosis",
        f"{D57} 7.3",
        "no Docker socket inside",
        "judge",
        ("ISO-SOCKET",),
        "V",
        "none inside the container",
        "e6_cases.judge_isolation",
        "the in-container program",
        "diagnostic output",
        VM,
    ),
    R(
        "DQ-6",
        "self-diagnosis",
        f"{D57} 7.3",
        "network none; probe only a test sink",
        "judge",
        ("ISO-NET",),
        "V",
        "[diag.network] (public address)",
        "e6_cases.judge_isolation ISO-NET",
        "a test-sink probe program",
        "diagnostic output",
        VM,
    ),
    R(
        "DQ-7",
        "self-diagnosis",
        f"{D57} 7.3",
        "pids and memory limits actually hold",
        "judge",
        ("RES-PIDS", "RES-MEM"),
        "V",
        "[diag.pids_limit], [diag.memory_limit] (read only)",
        "e6_cases.judge_isolation RES-*",
        "fork and allocation programs (D57 7.4 bounds)",
        "diagnostic output",
        VM,
    ),
    R(
        "DQ-8",
        "self-diagnosis",
        f"{D57} 7.3",
        "read-only root, tmpfs 16 MiB, noexec",
        "judge",
        (),
        "V",
        "diag.tmpfs_limit_v2, diag.tmpfs_noexec_v2 (D61)",
        "e6_evidence.judge_tmpfs_limit, judge_noexec",
        "RunAdapter execution",
        "diagnostic output",
        VM,
    ),
    R(
        "DQ-9",
        "self-diagnosis",
        f"{D57} 7.3",
        "host files invisible (synthetic marker)",
        "judge",
        ("ISO-HOST",),
        "V",
        "none",
        "e6_cases.judge_isolation",
        "the marker program",
        "diagnostic output",
        VM,
    ),
]

ISOLATION = [
    R(
        "I-1",
        "isolation",
        f"{D55} 9.4",
        "P1, P2, DS UIDs separate, reach limited",
        "rerun",
        (),
        "V",
        "test_e5_conforming_host.py::test_os_users_* and 3 more",
        "none",
        "none",
        "PF-07 facts",
        VM,
    ),
    R(
        "I-2",
        "isolation",
        f"{D55} 9.4",
        "DS authority and A1 delegation",
        "rerun",
        (),
        "V",
        "test_e5_a1_feasibility.py, test_e5_r03_a1_parent.py",
        "none",
        "none",
        "PF-06 facts",
        VM,
    ),
    R(
        "I-3",
        "isolation",
        f"{D55} 9.4",
        "kernel membership, never the name alone",
        "rerun",
        (),
        "V",
        "test_e5_r02_cgroup_membership.py, test_e5_r03_docker_parent.py",
        "none",
        "none",
        "test result",
        VM,
    ),
    R(
        "I-4",
        "isolation",
        f"{D55} 9.4",
        "child boundary, fork storm stopped, no move out",
        "case",
        ("FC-09",),
        "V",
        "none",
        "FC-09 Fake; trace membership (D65)",
        "fork program; move-out attempt by untrusted code",
        "trace window",
        VM,
    ),
    R(
        "I-5",
        "isolation",
        f"{D57} 7.2",
        "host PID/IPC/net/mount settings refused",
        "rerun",
        (),
        "V",
        "test_wp2_03_docker.py::test_a_container_that_differs_from_the_profile_never_starts"
        " (7 parameters)",
        "none",
        "PidMode, IpcMode, CgroupnsMode, UTS/Userns, Mounts, CapAdd/Devices/Ports, image/user/env",
        "refusal record",
        VM,
    ),
    R(
        "ISO-X",
        "isolation",
        f"{D55} 9.4",
        "independent escape search",
        "procedure",
        (),
        "V",
        "none",
        "none",
        "the independent search procedure (T-06)",
        "search record",
        VM,
        "the procedure has no author yet",
    ),
]

DS_ACCEPT = [
    R(
        "DS-1",
        "DS acceptance",
        f"{D55} 9.5",
        "independent stop incl. fork storm",
        "case",
        ("J-01", "FC-09"),
        "V",
        "E-5 independent stop",
        "J1/J2, FC-09 Fake",
        "fork program (T-02)",
        "main record, trace",
        VM,
    ),
    R(
        "DS-2",
        "DS acceptance",
        f"{D55} 9.5",
        "abnormal exit observed, refusal, restore",
        "case",
        ("SV-01", "SV-02", "SV-03", "SV-04"),
        "V",
        "test_e5_conforming_host.py::test_ds_service_*, test_e5_supervisor_crash_cases.py",
        "SV evidence judges (D65)",
        "systemd unit inspector",
        "unit results, record",
        VM,
    ),
    R(
        "DS-3",
        "DS acceptance",
        f"{D55} 9.5",
        "clock and boot handling",
        "procedure",
        (),
        "V+root",
        "DS contract tests",
        "none",
        "destructive procedure (T-04)",
        "record",
        ROOT,
    ),
    R(
        "DS-4",
        "DS acceptance",
        f"{D55} 9.5",
        "no root, capabilities or Docker",
        "rerun",
        (),
        "V",
        "test_e5_a1_feasibility.py, test_os_the_supervisor_service_*",
        "none",
        "none",
        "PF-07",
        VM,
    ),
    R(
        "DS-5",
        "DS acceptance",
        f"{D55} 9.5",
        "identity-bound enforcement under faults",
        "case",
        tuple(f"FC-0{i}" for i in range(1, 10)),
        "V+root",
        "test_d30_01_*, test_d32_*, test_d39_r02_*, test_d41_*",
        "FC cases on Fakes",
        "real fault adapter",
        "basis, removal, trace",
        ROOT,
    ),
    R(
        "DS-6",
        "DS acceptance",
        f"{D55} 9.5",
        "A1 service refuses outside systemd",
        "rerun",
        (),
        "V",
        "test_e5_r03_a1_parent.py::test_the_a1_service_refuses_*",
        "none",
        "none",
        "test result",
        VM,
    ),
]

SR04 = [
    R(
        "S-1/S-1n",
        "S-R04",
        f"{D55} 9.6",
        "bundle from completed reads; mismatches refused",
        "rerun",
        (),
        "L",
        "test_sr04_sandbox_io.py, test_sr04_docker_io.py",
        "none",
        "none",
        "L test result",
        "none",
    ),
    R(
        "S-2n",
        "S-R04",
        f"{D57} 7.1",
        "paths, sizes, digests, file kinds",
        "rerun",
        (),
        "L",
        "see D57 7.1 table",
        "none",
        "input copy hard link, socket, device",
        "L test result",
        "none",
    ),
    R(
        "S-3",
        "S-R04",
        f"{D55} 9.6",
        "cross-UID inbox 0640, approved group",
        "judge",
        ("IB",),
        "I",
        "test_d30_04_inbox_permissions.py (same user)",
        "e6_cases.judge_inbox",
        "a real cross-UID handoff",
        "inbox facts",
        VM,
    ),
    R(
        "S-4",
        "S-R04",
        f"{D55} 9.6",
        "output count, size, digest, log limits",
        "judge",
        (),
        "L",
        "see OL-1..5",
        "none",
        "see OL rows",
        "test results",
        "none",
    ),
    R(
        "S-5/S-5n",
        "S-R04",
        f"{D55} 9.6",
        "reflection only through WP-08",
        "rerun",
        (),
        "L",
        "test_sr04_sandbox_io.py::test_nothing_is_written_without_the_wp08_path and more",
        "none",
        "none",
        "L test result",
        "none",
    ),
    R(
        "S-6",
        "S-R04",
        f"{D55} 9.6",
        "failure mid-way is UNKNOWN with hold",
        "rerun",
        (),
        "I",
        "test_sr04_sandbox_io.py::test_a_crash_during_reflection_*",
        "none",
        "I re-run",
        "records",
        VM,
    ),
]

REGRESSIONS = [
    R(
        "D29-1",
        "regression",
        f"{D55} 9.7",
        "main-process-only exit stops the container",
        "case",
        ("SV-02",),
        "V",
        "test_e5_supervisor_crash_cases.py (A)",
        "SV-02 judge",
        "tracefs + unit inspector",
        "stop sender",
        VM,
    ),
    R(
        "D29-2",
        "regression",
        f"{D55} 9.7",
        "journal and DS record clocks",
        "judge",
        (),
        "V",
        "E-5 clocks_at_kill",
        "PF-14 judge",
        "clock-conversion measurement",
        "clock facts",
        VM,
    ),
    R(
        "D29-3",
        "regression",
        f"{D55} 9.7",
        "stopped_by wording and journal",
        "rerun",
        (),
        "L",
        "test_d30_05_crash_judge.py",
        "none",
        "none",
        "L test result",
        "none",
    ),
    R(
        "D30-01",
        "regression",
        f"{D55} 9.7",
        "reservation-stage stop and refusal",
        "case",
        ("RS-01",),
        "V+root",
        "test_d30_01_reservation_kill.py, test_d32_stop_window.py",
        "RS-01 Fake; reservation replay (D65)",
        "a real reservation-stage fault",
        "reserve_state events, probes",
        ROOT,
    ),
    R(
        "D30-02/03",
        "regression",
        f"{D55} 9.7",
        "trial slots, final verification",
        "local",
        (),
        "L",
        "test_d30_02_*, test_d30_03_*",
        "none needed",
        "none",
        "L test result",
        "none",
    ),
    R(
        "D30-04",
        "regression",
        f"{D55} 9.7",
        "inbox permissions",
        "judge",
        ("IB",),
        "I",
        "test_d30_04_*",
        "e6_cases.judge_inbox",
        "real cross-UID",
        "inbox facts",
        VM,
    ),
    R(
        "D30-05",
        "regression",
        f"{D55} 9.7",
        "crash A and B distinguished",
        "case",
        ("SV-02", "SV-03"),
        "V",
        "test_e5_supervisor_crash_cases.py",
        "SV judges",
        "tracefs + unit inspector",
        "stop sender",
        VM,
    ),
    R(
        "D43-E02",
        "regression",
        f"{D55} 9.7",
        "confirmation path distinguishable from record",
        "judge",
        (),
        "L",
        "D59-D65 basis tests",
        "confirmation_basis + replay (D65)",
        "none",
        "main record",
        "none",
    ),
    R(
        "UO-1",
        "regression",
        f"{D55} 9.7",
        "unknown outcome, hold, no auto retry",
        "case",
        ("FC-08",),
        "V",
        "test_wp2_04_p5.py::test_item4/5_*, test_qr01_reconcile.py",
        "FC-08 one execution (D65)",
        "real P1 journal reader + DS",
        "journal, record",
        VM,
    ),
]

CONFIRMATION = [
    R(
        "CB-1",
        "confirmation",
        f"{D53} 4, {D55} 5",
        "every path records its basis",
        "judge",
        (),
        "L",
        "D59-D65 tests",
        "confirmation_basis, closure_basis (product)",
        "none",
        "main record",
        "none",
    ),
    R(
        "CB-2",
        "confirmation",
        f"{D53} 4",
        "missing or ambiguous is never success",
        "judge",
        (),
        "L",
        "D61-D65 validators",
        "replay, J1/J2, closures (D65)",
        "none",
        "main record",
        "none",
    ),
    R(
        "CB-3",
        "confirmation",
        f"{D55} 6, {D57} 5",
        "removal actor observed (actor_unknown)",
        "judge",
        (),
        "V",
        "D61 trace collector",
        "removal_actor, diagnostic removal rows",
        "tracefs on the VM",
        "trace window, diagnostic",
        VM,
    ),
    R(
        "C1",
        "confirmation",
        f"{D57} 3.2",
        "EXPIRED_UNSEEN closure by its branch",
        "case",
        ("C-01",),
        "V",
        "D65 closure tests",
        "closure judge (D65)",
        "VM execution",
        "main record",
        VM,
    ),
    R(
        "C3",
        "confirmation",
        f"{D57} 3.3",
        "RELEASED closure by its branch",
        "case",
        ("C-01",),
        "V",
        "D65 closure tests",
        "closure judge (D65)",
        "VM execution",
        "main record",
        VM,
    ),
]

FAULTS = [
    R(
        f"FC-0{i}",
        "fault",
        f"{D55} 7.2, {D57} 3",
        s,
        "case",
        (f"FC-0{i}",),
        "V+root",
        "test_d39_r02_lost_target.py, test_d41_identity_and_unknown_start.py (fake cgroups)",
        "FakeFaultAdapter + evaluate_case (D65)",
        "real fault adapter",
        ev,
        ROOT,
    )
    for i, s, ev in (
        (1, "parent cgroup removed", "basis, removal, trace"),
        (2, "recreated with the same name (REPLACED)", "ino, basis"),
        (3, "different owner (FOREIGN)", "owned, basis"),
        (4, "processes moved out", "basis, trace attach_task"),
        (5, "read failure", "observation, kill record"),
        (6, "refusal paths", "refusal probes, no change outside"),
        (7, "kept across restart", "records before and after, invocation"),
        (8, "start and stop unknowable", "DS record, journal, ledger"),
        (9, "unobserved children", "basis, supporting"),
    )
]

SUPERVISOR = [
    R(
        f"SV-0{i}",
        "supervisor",
        f"{D55} 7.3",
        s,
        "case",
        (f"SV-0{i}",),
        "V",
        ex,
        "SV judges on original evidence (D65)",
        "systemd + tracefs adapters",
        ev,
        VM,
    )
    for i, s, ex, ev in (
        (1, "systemctl restart", "none", "invocation change"),
        (2, "main process abnormal exit", "E-5 crash case A", "invocation, stop sender"),
        (3, "systemctl kill (main / unit)", "E-5 crash case B", "invocation, stop sender"),
        (4, "watchdog exceeded", "none", "invocation, Result=watchdog"),
    )
]

RESERVATION = [
    R(
        "RS-1",
        "reservation",
        f"{D55} 9.7",
        "reservation-stage refusal and stop",
        "case",
        ("RS-01",),
        "V+root",
        "test_d30_01_*",
        "RS-01 Fake; reservation replay (D65)",
        "real reservation fault",
        "reserve_state, probes",
        ROOT,
    ),
]

RESOURCES = [
    R(
        f"RES-{i}",
        "resources",
        f"{D55} 9.7, {D57} 7.4",
        s,
        "judge",
        c,
        "V",
        "WP2-03 4 (dev)",
        j,
        "bounded programs and fixed conditions (D57 7.4)",
        "diagnostic output",
        VM,
    )
    for i, s, c, j in (
        (1, "memory 256 MiB", ("RES-MEM",), "e6_cases.judge_isolation RES-MEM"),
        (2, "pids 64", ("RES-PIDS",), "e6_cases.judge_isolation RES-PIDS"),
        (3, "CPU 1", ("RES-CPU",), "e6_judged.judge_cpu: evidence contract only (D67)"),
        (4, "tmpfs 16 MiB", (), "e6_evidence.judge_tmpfs_limit (DQ-8)"),
    )
]

OUTPUTS = [
    R(
        "OL-1",
        "output limits",
        f"{D55} 9.8",
        "stdout 64 KiB, truncated is incomplete",
        "rerun",
        (),
        "L",
        "test_sr04_docker_io_residual.py::test_a_truncated_log_*",
        "none",
        "none",
        "L test result",
        "none",
    ),
    R(
        "OL-2",
        "output limits",
        f"{D55} 9.8",
        "Docker API response 4 MiB",
        "rerun",
        (),
        "L",
        "none identified",
        "none",
        "a direct test",
        "L test result",
        "none",
        "no test identified (D55 9.8)",
    ),
    R(
        "OL-3",
        "output limits",
        f"{D55} 9.8",
        "output files 32 / 16384 / 32768",
        "rerun",
        (),
        "L",
        "test_sr04_sandbox_io.py::test_output_limits and 2 more",
        "none",
        "none",
        "L test result",
        "none",
    ),
    R(
        "OL-4",
        "output limits",
        f"{D55} 9.8",
        "daemon log json-file 1m x1",
        "judge",
        (),
        "V",
        "none",
        "PF-05 judge (settings only)",
        "observed log rotation",
        "PF-05 facts",
        VM,
    ),
    R(
        "OL-5",
        "output limits",
        f"{D55} 9.8",
        "incomplete output or evidence",
        "rerun",
        (),
        "L",
        "residual::test_an_incomplete_*, test_e5_result_checker.py",
        "none",
        "none",
        "L test result",
        "none",
    ),
]

QUALIFICATION = [
    R(
        f"PF-{i:02d}",
        "preflight",
        f"{D55} 11.1, {D57} 6.4",
        s,
        "judge",
        (),
        "V",
        "D61-D65 judge_preflight tests",
        "judge_preflight / judge_qualification (D65); W4 discovery for PF-01..05",
        "facts from the VM",
        f"PF-{i:02d} facts",
        VM,
    )
    for i, s in (
        (1, "OS, kernel, tracepoints and their format"),
        (2, "cgroup v2 only, delegation, cgroup.kill, stable inode"),
        (3, "systemd version and unit settings, InvocationID"),
        (4, "AppArmor enforcing, profile loaded"),
        (5, "Docker fixed version and daemon.json"),
        (6, "userns-remap with A1"),
        (7, "privilege separation"),
        (8, "egress blocked (test sink only)"),
        (9, "resource and time bounds"),
        (10, "evidence export manifest and storage approval"),
        (11, "cleanup procedure"),
        (12, "non-VM regression environment (NV-1)"),
        (13, "timing qualification Q+J+L+E <= 1000 ms"),
        (14, "clock conversion bound"),
        (15, "fsync measurements"),
    )
] + [
    R(
        "J1",
        "timing",
        f"{D57} 6.5",
        "T_term (or empty observation) <= H",
        "judge",
        ("J-01",),
        "V",
        "D59-D65 J1 tests",
        "judge_j1 (D65)",
        "VM execution with trace",
        "record, trace",
        VM,
    ),
    R(
        "J2",
        "timing",
        f"{D57} 6.5",
        "confirmation within confirm_ms of the first attempt",
        "judge",
        ("J-01",),
        "V",
        "D61-D65 J2 tests",
        "judge_j2 (D65)",
        "VM execution",
        "record",
        VM,
    ),
    R(
        "J3",
        "timing",
        f"{D57} 6.5",
        "historical E-5 compatibility only",
        "judge",
        (),
        "L",
        "classify_j3 tests",
        "classify_j3",
        "none",
        "historical record",
        "none",
    ),
]

_FAKE_TIMING = " + fake T-01/T-02 scenarios (test_d67_b_i2.py, D67)"
_FC08 = (
    "dynamic allocation (D68): the actual P1, broker and supervisor over fakes, through the "
    "collector, the coordinator and accept_e6 (e6_fc08, test_d68_b_integration)"
)
# D67 (D66-10 E): the settled, proposed or blocked mappings, applied to the
# rows above (kept apart so that the original rows stay readable)
D67_UPDATES: dict[str, dict[str, str]] = {
    "P5-C": {
        "existing": "test_wp2_04_p5.py::test_item_c_one_liveness_record_overwritten; "
        "proposed for the old-DB part: test_wp2_01_journal_v4.py::"
        "test_phase1_journals_open_with_the_same_meaning",
        "implemented": "mapping proposed (D67)",
        "missing": "confirmation that the journal compatibility test is the old-DB check "
        "(the liveness record is a separate HeartbeatFile)",
        "blocker": "UNVERIFIED mapping (D67): the reviewer confirms or names the old-DB test",
    },
    "P5-D": {
        "existing": "L: test_wp2_02_sandbox_gate.py::"
        "test_an_unavailable_broker_aborts_before_dispatch_and_releases_the_hold",
        "implemented": "L mapping (D67): P2 unreachable, the new run is refused before dispatch",
        "missing": "the V re-run with the real P2 down",
        "blocker": "",
    },
    "P5-G": {
        "existing": "UID: test_wp2_02_os_users.py::test_p2_refuses_a_peer_that_is_not_p1; "
        "receipt duplicate: test_wp2_02_broker.py::test_a_receipt_starts_once, "
        "::test_a_restarted_broker_remembers_every_receipt; stale epoch: test_wp2_02_broker.py::"
        "test_an_older_owner_epoch_is_refused_and_stays_refused_after_a_restart, "
        "test_wp2_02_sandbox_gate.py::test_a_stale_owner_epoch_never_runs",
        "implemented": "mapping (D67)",
        "missing": "the V re-run of the duplicate and old-epoch tests",
        "blocker": "",
    },
    "OL-2": {
        "existing": "test_d67_b_ol2.py::test_ol2_the_docker_api_response_is_bounded_at_4_mib",
        "implemented": "direct L test of DockerAPI.raw (D67)",
        "missing": "none",
        "blocker": "",
    },
    "RES-3": {
        "implemented": "shared CPU evidence contract e6_independent.judge_cpu (D68-A4); "
        "synthetic criteria never qualify in accept_e6",
        "missing": "the approved real tolerance, workload and trial count; real measurements",
        "blocker": "owner decision (D68): the real CPU criteria",
    },
    "FC-08": {"implemented": _FC08, "blocker": ""},
    "P5-4": {"implemented": _FC08, "blocker": ""},
    "UO-1": {"implemented": _FC08, "blocker": ""},
}


# D125 (W-C4, W49 3.2 item 5; T17-F6 LOW): DIAG-01 traced to the requirement it
# evidences -- DR-2 of D78 6 (a path-free diagnostic evidence identity)
DIAGNOSTIC = [
    R(
        "DR-2",
        "diagnostic",
        "D78 6 (DR-2), W49 3.1-3.3",
        "DIAG-01: the diagnostic collection is evidence by its path-free identity and "
        "authenticated content: a replay at another place agrees; changed content, a "
        "substituted identity or collection, or another key does not",
        "case",
        ("DIAG-01",),
        "V",
        "test_d72_a_diag.py, test_d85_b_diag_codec.py, test_d123_wc3a.py (B-1..B-3, D-1)",
        "C4 verify_diagnostic_bytes at C6 stage 8 over the retained bytes (D123); the export "
        "codec binds the source to the replayed record (e6_replay)",
        "the replay of a real diagnostic collection (N2-8, stage 3)",
        "the diagnostic record (.diag, .diag.head) in the retained evidence",
        VM,
    ),
]

_INDEPENDENT = frozenset(
    {"IB-01", "ISO-CAP", "ISO-NNP", "ISO-SECCOMP", "ISO-SOCKET", "ISO-NET", "ISO-HOST"}
    | {"RES-PIDS", "RES-MEM", "RES-CPU", "DIAG-01"}
)


def _d67(rows: tuple[Requirement, ...]) -> tuple[Requirement, ...]:
    out = []
    for r in rows:
        change: dict[str, Any] = dict(D67_UPDATES.get(r.rid, {}))
        if r.rid in ("J1", "J2", "P5-3", "P5-8", "P5-A", "P5-H", "DS-1"):
            change["implemented"] = r.implemented + _FAKE_TIMING
        if set(r.cases) & _INDEPENDENT and "implemented" not in change:
            change["implemented"] = (
                r.implemented + " + receipt-independent instance in accept_e6 (D68)"
            )
        out.append(replace(r, **change) if change else r)
    return tuple(out)


# D70: P5-C's requirement identified (WP2-04_P5.md item C: one liveness
# record, never appended; a previous-version journal can be opened) and its
# three parts tested apart; FC-08 also runs ALONE; the receipt-independent
# and dynamic rows are bound to the trusted observation contract
D70_UPDATES: dict[str, dict[str, str]] = {
    "P5-C": {
        "existing": "heartbeat overwrite: test_wp2_04_p5.py::"
        "test_item_c_one_liveness_record_overwritten; old journal: "
        "test_wp2_01_journal_v4.py::test_phase1_journals_open_with_the_same_meaning; "
        "the monitor on real Phase 1 journals: test_d70_b_p5c.py",
        "implemented": "three parts identified and tested apart (D70, WP2-04_P5.md item C)",
        "missing": "the independent reviewer's confirmation of the three-part mapping",
        "blocker": "UNVERIFIED until the independent review confirms the mapping (D70 identified "
        "it from WP2-04_P5.md item C and tests the three parts)",
    },
}
_FC08_ALONE = (
    " + FC-08 alone with an approved-empty diagnostic inventory and P1 journal positions "
    "(test_d70_b_scenarios, D70)"
)
_TRUSTED = " + trusted observation binding (D70)"


def _d70(rows: tuple[Requirement, ...]) -> tuple[Requirement, ...]:
    out = []
    for r in rows:
        change: dict[str, Any] = dict(D70_UPDATES.get(r.rid, {}))
        if "FC-08" in r.cases and "implemented" not in change:
            change["implemented"] = r.implemented + _FC08_ALONE
        elif set(r.cases) & _INDEPENDENT and "implemented" not in change:
            change["implemented"] = r.implemented + _TRUSTED
        out.append(replace(r, **change) if change else r)
    return tuple(out)


# D72: D71 independently resolved P5-C within its specified LOCAL requirement
# (one overwritten liveness record; previous-version databases open; the
# existing monitor on the four Phase 1 v3 journal fixtures). Recorded, not
# re-derived; real-environment rows are unchanged.
D72_UPDATES: dict[str, dict[str, str]] = {
    "P5-C": {
        "implemented": "three parts tested apart (D70); the mapping independently resolved "
        "within the local requirement (D71)",
        "missing": "none locally",
        "blocker": "none (D71 resolved it locally)",
    },
}


def _d72(rows: tuple[Requirement, ...]) -> tuple[Requirement, ...]:
    out = []
    for r in rows:
        change: dict[str, Any] = dict(D72_UPDATES.get(r.rid, {}))
        out.append(replace(r, **change) if change else r)
    return tuple(out)


REQUIREMENTS: tuple[Requirement, ...] = _d72(
    _d70(
        _d67(
            (
                *P5,
                *SELF_DIAGNOSIS,
                *ISOLATION,
                *DS_ACCEPT,
                *SR04,
                *REGRESSIONS,
                *CONFIRMATION,
                *FAULTS,
                *SUPERVISOR,
                *RESERVATION,
                *RESOURCES,
                *OUTPUTS,
                *QUALIFICATION,
                *DIAGNOSTIC,
            )
        )
    )
)

# the counts of the authoritative source tables (a row lost is a failure)
SOURCE_COUNTS = {
    "P-5": 18,
    "self-diagnosis": 10,  # HC-1..9 as one row + DQ-1..9
    "isolation": 6,  # I-1..5 + ISO-X
    "DS acceptance": 6,
    "S-R04": 6,  # S-1/1n, S-2n, S-3, S-4, S-5/5n, S-6
    "regression": 9,  # D29-1..3, D30-01, 02/03, 04, 05, D43-E02, UO-1
    "confirmation": 5,  # CB-1..3, C1, C3
    "fault": 9,
    "supervisor": 4,
    "reservation": 1,
    "resources": 4,
    "output limits": 5,
    "preflight": 15,
    "timing": 3,
    "diagnostic": 1,  # DR-2 (D78 6; D125, T17-F6)
}

# case groups of e6_cases that are NOT fault/supervisor/population cases:
# judged by e6_cases.judge_inbox / judge_isolation (no CaseDef)
JUDGE_CASES = frozenset(
    {
        "IB",
        "ISO-CAP",
        "ISO-NNP",
        "ISO-SECCOMP",
        "ISO-SOCKET",
        "ISO-NET",
        "ISO-HOST",
        "RES-PIDS",
        "RES-MEM",
        "RES-CPU",  # D67 (D66-10 C): e6_judged.judge_cpu, the evidence contract
        "DIAG-01",  # D125 (T17-F6): e6_judged / e6_independent, the diagnostic collection
    }
)

KNOWN_AMBIGUITIES = (
    "J-01 and C-01 are minimal synthetic case definitions (D65); the approved plan states "
    "the timing judgments J1/J2 over the deadline-stop tests T-01/T-02 and the closures C1/C3, "
    "not a named case list. The final formal case and test count is not fixed (D55 9.1).",
    "RES-3 (CPU 1): D67 judges its evidence contract (cpu.max, cpu.stat windows); comparing the "
    "observed usage needs an approved tolerance, workload and trial count (owner decision).",
    "P5-C: D70 identified the requirement (WP2-04_P5.md item C) and tests its three parts "
    "apart (heartbeat overwrite, old journal compatibility, the monitor on real Phase 1 "
    "journals); D71 independently resolved it within that local requirement (D72 records "
    "it). P5-D, P5-G and OL-2 are mapped (D67).",
    "D68 (owner decision): the population is fixed, dynamic (FC-08) or receipt-independent "
    "(inbox, isolation, resource, diagnostic, DQ-8); FC-08, admission slots and judged cases are "
    "reconciled by accept_e6 itself. Their real adapters remain environment-dependent.",
    "ISO-X: the independent escape-search procedure has no author yet.",
    "T17-F6 (LOW; D125, W-C4): DIAG-01 now traces to DR-2. The rest of the finding is "
    "recorded, not changed in D125 (W-C4 is limited to DIAG-01): DQ-8-TMPFS, DQ-8-NOEXEC and "
    "IB-01 (named IB in this inventory) map to no requirement row, and the RES-4 and DQ-8 rows "
    "list no case.",
)


STATUSES = (
    "owner_decision",
    "unverified",
    "missing",
    "environment_dependent",
    "fake_product",
    "synthetic_validator",
)


def status(r: Requirement) -> str:
    """D67: the row's PRIMARY status, derived in this priority order (a row
    is counted once; rows are not tests): an owner decision is needed; the
    mapping is unverified; nothing exists yet; it needs the E-6
    environment; a Fake execution of the product covers it locally; a
    synthetic validator covers it locally."""
    text = f"{r.blocker} {r.missing}".lower()
    if "owner" in text or "design decision" in text:
        return "owner_decision"
    if "unverified" in r.blocker.lower() or "not identified" in text or "no author" in text:
        return "unverified"
    if r.implemented.strip().lower() == "none" and r.existing.strip().lower() in (
        "none",
        "none identified",
        "",
    ):
        return "missing"
    if r.env != "L":
        return "environment_dependent"
    if r.kind in ("case", "rerun", "local"):
        return "fake_product"
    return "synthetic_validator"


def case_ids() -> frozenset[str]:
    """Every case the inventory requires (CaseDef or judge case)."""
    return frozenset(c for r in REQUIREMENTS for c in r.cases)


def rows_for(case_id: str) -> tuple[Requirement, ...]:
    return tuple(r for r in REQUIREMENTS if case_id in r.cases)


def render_markdown() -> str:
    lines = [
        "# E-6 の要件の対応表(W8、仮)",
        "",
        "> 文書の状態: **DRAFT**(仮。独立の審査なし)　生成: `tests/support/e6_requirements.py`"
        " の `render_markdown()`(手で編集しない)",
        ">",
        "> 出典: D55 7・9・11.1 章、D57 3・6・7 章、D53 4・7 章。**最終の試験の数は固定しない**"
        "(D55 9.1、D57 7.4)。環境: L(合成の開発の試験)、V(E-6 の VM)、V+root(root の故障の"
        "注入)、I(V と File Broker の受け渡し)。",
        "",
        "| ID | 群 | 出典 | 要件 | 種類 | ケース | 環境 | 既存 | 実装(開発) "
        "| 欠け | 証拠 | 前提 | 阻害 | 状態(D67) |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in REQUIREMENTS:
        cells = [
            r.rid,
            r.group,
            r.source,
            r.summary,
            r.kind,
            ", ".join(r.cases) or "—",
            r.env,
            r.existing,
            r.implemented,
            r.missing,
            r.evidence,
            r.prerequisites,
            r.blocker or "—",
            status(r),
        ]
        lines.append("| " + " | ".join(c.replace("|", "/") for c in cells) + " |")
    counts = {s: sum(1 for r in REQUIREMENTS if status(r) == s) for s in STATUSES}
    lines += [
        "",
        "## 行の状態の集計(D67。行の数で、試験の数ではない)",
        "",
        "状態は `status()` が優先の順に一つ決める: owner_decision(オーナーの判断が要る)、"
        "unverified(対応が未検証)、missing(何もない)、environment_dependent(E-6 の環境が要る)、"
        "fake_product(偽の部品での製品の実行で手元で確かめる)、synthetic_validator(合成の判定器の試験)。",
        "",
        "| 状態 | 行の数 |",
        "|---|---|",
        *(f"| {s} | {n} |" for s, n in counts.items()),
        f"| 合計 | {len(REQUIREMENTS)} |",
    ]
    lines += ["", "## あいまいな点(阻害として記録)", ""]
    lines += [f"- {a}" for a in KNOWN_AMBIGUITIES]
    return "\n".join(lines) + "\n"
