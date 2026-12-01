"""D67 (D66-10 C, provisional): the judged cases -- inbox, isolation,
resource and diagnostic -- as case definitions the coordinator runs.

A judged case has no receipt: the harness collects FACTS (through an
adapter, inside the case's protected lifecycle) and a judge decides.

- ``IB-01``: the cross-UID inbox handoff (``e6_cases.judge_inbox``);
- ``ISO-*`` and ``RES-PIDS``/``RES-MEM``: ``e6_cases.judge_isolation``;
- ``RES-CPU`` (RES-3): the EVIDENCE CONTRACT only -- the configured CPU
  limit (``cpu.max`` quota and period) and the observed usage and
  throttling (``cpu.stat`` deltas) in finite windows. A broken contract
  FAILS; a complete one stays UNCONFIRMED, because comparing the observed
  usage with the limit needs an approved tolerance, workload and trial
  count (an owner decision; none is invented here);
- ``DIAG-01``: the diagnostic collection verifies (``verify_diagnostic``).

KNOWN LIMIT (fail closed): ``accept_e6`` (D67-A) expects every approved
case to have a receipt; a judged case approved in the RunSpec therefore
leaves the acceptance UNCONFIRMED until the shared layer distinguishes
judged cases (an owner decision on the next shared correction).
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from support.e6_cases import DiagnosticSource, InboxFacts, judge_inbox, judge_isolation
from support.e6_evidence import FAIL, PASS, UNCONFIRMED, Verdict

ISOLATION_CHECKS = (
    "ISO-CAP",
    "ISO-NNP",
    "ISO-SECCOMP",
    "ISO-SOCKET",
    "ISO-NET",
    "ISO-HOST",
    "RES-PIDS",
    "RES-MEM",
)


@dataclass(frozen=True)
class JudgedCase:
    case_id: str
    kind: str  # inbox, isolation, cpu, diagnostic
    adapter: str  # what collects its facts in the E-6 VM


JUDGED: Mapping[str, JudgedCase] = {
    "IB-01": JudgedCase("IB-01", "inbox", "the P1 and P2 users' view of one handoff"),
    **{
        c: JudgedCase(c, "isolation", "the sandbox's /proc and cgroup facts")
        for c in ISOLATION_CHECKS
    },
    "RES-CPU": JudgedCase("RES-CPU", "cpu", "cpu.max and cpu.stat of the sandbox cgroup"),
    "DIAG-01": JudgedCase("DIAG-01", "diagnostic", "the diagnostic collection"),
}


@dataclass(frozen=True)
class CpuWindow:
    start_ns: int
    end_ns: int
    usage_usec: int
    nr_periods: int
    nr_throttled: int
    throttled_usec: int


@dataclass(frozen=True)
class CpuEvidence:
    quota_us: int | None  # cpu.max quota ("max": None)
    period_us: int | None
    windows: tuple[CpuWindow, ...]


def _whole(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def judge_cpu(e: CpuEvidence, *, approved_cpus: float | None) -> Verdict:
    """RES-3's evidence contract (see the module): never PASS without an
    approved comparison."""
    if approved_cpus is None or not math.isfinite(approved_cpus) or approved_cpus <= 0:
        return Verdict(UNCONFIRMED, ("no approved CPU limit",))
    quota, period = e.quota_us, e.period_us
    if not (isinstance(quota, int) and isinstance(period, int)) or not (
        _whole(quota) and _whole(period)
    ):
        return Verdict(UNCONFIRMED, ("no configured CPU limit was observed",))
    if quota <= 0 or period <= 0:
        return Verdict(FAIL, ("the configured CPU limit is not a positive quota and period",))
    if quota * 1_000_000 != round(approved_cpus * 1_000_000) * period:
        return Verdict(FAIL, ("the configured CPU limit is not the approved one",))
    if not e.windows:
        return Verdict(UNCONFIRMED, ("no observation window",))
    for w in e.windows:
        fields = (
            w.start_ns,
            w.end_ns,
            w.usage_usec,
            w.nr_periods,
            w.nr_throttled,
            w.throttled_usec,
        )
        if not all(_whole(v) for v in fields) or min(fields) < 0:
            return Verdict(FAIL, ("an observation window holds a value that is not a count",))
        if w.end_ns <= w.start_ns:
            return Verdict(FAIL, ("an observation window is not finite and ordered",))
        if w.nr_throttled > w.nr_periods or w.throttled_usec * 1_000 > w.end_ns - w.start_ns:
            return Verdict(FAIL, ("the throttling counters contradict the window",))
    return Verdict(
        UNCONFIRMED,
        ("the observed usage is not compared: no approved tolerance, workload or trial count",),
    )


def judge_case(case: JudgedCase, facts: Any, *, approved_cpus: float | None = None) -> Verdict:
    """The judged case's verdict from the collected facts (fail closed on
    facts of the wrong kind)."""
    if case.kind == "inbox":
        if not isinstance(facts, InboxFacts):
            return Verdict(UNCONFIRMED, ("no inbox facts",))
        return judge_inbox(facts)
    if case.kind == "isolation":
        if not isinstance(facts, Mapping):
            return Verdict(UNCONFIRMED, ("no isolation facts",))
        return judge_isolation(case.case_id, {str(k): str(v) for k, v in facts.items()})
    if case.kind == "cpu":
        if not isinstance(facts, CpuEvidence):
            return Verdict(UNCONFIRMED, ("no CPU evidence",))
        return judge_cpu(facts, approved_cpus=approved_cpus)
    if case.kind == "diagnostic":
        if not isinstance(facts, DiagnosticSource):
            return Verdict(UNCONFIRMED, ("no diagnostic source",))
        verdict = facts.verify()
        if verdict.complete:
            return Verdict(PASS)
        return Verdict(UNCONFIRMED, tuple(verdict.problems[:5]) or ("incomplete",))
    return Verdict(UNCONFIRMED, (f"no judge for {case.kind}",))


@dataclass(frozen=True)
class PlannedJudgment:
    """One receipt-independent (Type C) execution of a run: its APPROVED
    case instance, and ``collect`` that reads its original evidence (through
    the case's gate, inside its protected lifecycle). D68: the case and its
    criteria come from the approved instance, never from here."""

    instance_id: str
    collect: Callable[[], Any]
