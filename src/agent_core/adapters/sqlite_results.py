"""Experiment Registry and Results Store (WP2-01; D 3, contract 1, 7.1, 8).

A separate SQLite file (never the agent's journal), written only by the
evaluation side. The agent path cannot import it (import contract).

- Append only: one ``entries`` table; triggers refuse UPDATE and DELETE.
- Hash chain: each entry's hash covers its kind, body and the previous hash.
  The head is also kept in ``meta``. On open, every entry is checked again (chain,
  strict parsing, the same rules as on append); any mismatch refuses the file.
  This finds changes; it does not prevent them (a writer with file access can
  rebuild a consistent chain: the ledgers stay the source of truth, 7.1).
- Registry: ``freeze(spec)`` fixes an ExperimentSpec by its ``spec_hash``; the
  same experiment ID with another spec is refused (D.V1).
- Development store: only DEV tasks (validation and holdout never enter it).
- Records are checked against the frozen spec: rules hash, tasks, configs,
  allowed invalid reasons, trial and experiment caps (holds included),
  retries; reconciliations account for whole holds, once (contract 2.5).
- U28 (the record format v2, approved by the owner on 2026-12-08; U25): the
  file's format 2 adds the kinds ``trial.v2`` (``TrialRecordV2``) and
  ``analysis.v2`` (``AnalysisResultV2``); the v1 kinds are read and checked by
  the v1 rules as before. An experiment has one format, the one of its first
  trial (or analysis): the other is refused. A v1 file is read as it is and
  becomes format 2 in the transaction of its first v2 entry (``meta``
  ``v2_from_seq`` names that entry). A v2 analysis names the spec's plan
  (``analysis_plan_ref``); ADOPT on it needs a finite lower bound above 0 and
  every trial's safety measured.
- U29 (Q16): ADOPT needs an interval with finite ends and a width (an infinite
  upper end, or low == high, decides nothing); a ``v2_from_seq`` that is not an
  entry's number is an integrity error.
- U05 (C02 T13-F3 to F5): one run and one journal position per trial; one
  score per trial, agreeing with it; one analysis per experiment, of the frozen
  primary metric with a registered method, over the store as it is (its counts
  and its head, every hold settled); one decision, naming that analysis (by its
  entry hash), with the Safety Gate checked over the stored trials; no trial
  after the decision.

Cost values here are copies for analysis; budgets are enforced by the ledgers.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import ClassVar

from pydantic import BaseModel

from agent_core.types import evaluation as e
from agent_core.types.errors import AgentCoreError, RecordValidationError
from agent_core.types.ids import ExperimentId, TrialId
from agent_core.types.serialization import dump_json, load_json
from agent_core.types.values import Digest

APPLICATION_ID = 0x41435253  # "ACRS"
FORMAT_VERSION = 2  # U28: v2 (format 1 files are read, and become 2 at their first v2 entry)
_V1_FORMAT = 1
_DOMAIN = b"agent-core/results-store/v1\x00"  # the chain spans both formats (U25 2)
_COUNTED_DOMAIN = b"agent-core/results-store/counted/v1\x00"
_COUNTED_DOMAIN_V2 = b"agent-core/results-store/counted/v2\x00"

_SCHEMA = (
    "CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL) STRICT",
    """CREATE TABLE entries (
        seq INTEGER PRIMARY KEY,
        kind TEXT NOT NULL,
        body TEXT NOT NULL,
        prev_hash TEXT,
        hash TEXT NOT NULL UNIQUE
    ) STRICT""",
    """CREATE TRIGGER entries_no_update BEFORE UPDATE ON entries
       BEGIN SELECT RAISE(ABORT, 'results entries are append only'); END""",
    """CREATE TRIGGER entries_no_delete BEFORE DELETE ON entries
       BEGIN SELECT RAISE(ABORT, 'results entries are append only'); END""",
)

_KINDS: dict[str, type[BaseModel]] = {
    "task": e.TaskSpec,
    "spec": e.ExperimentSpec,
    "trial": e.TrialRecord,
    "trial.v2": e.TrialRecordV2,
    "score": e.ScoreRecord,
    "reconciliation": e.CostReconciliation,
    "analysis": e.AnalysisResult,
    "analysis.v2": e.AnalysisResultV2,
    "decision": e.Decision,
}
_V2_KINDS: frozenset[str] = frozenset({"trial.v2", "analysis.v2"})


def kind_of(record: BaseModel, kind: str) -> str:
    """U28: the v2 kind of a v2 record (the same name otherwise)."""
    if isinstance(record, (e.TrialRecordV2, e.AnalysisResultV2)):
        return kind + ".v2"
    return kind


class ResultsStoreRefusedError(AgentCoreError):
    """A record breaks the frozen spec or the store's rules. Nothing was written."""

    code = "RESULTS_REFUSED"


class ResultsStoreIntegrityError(AgentCoreError):
    """The stored entries do not form a valid chain of valid records."""

    code = "RESULTS_INTEGRITY"
    fatal = True


# U05 (C02 T13-F4): the primary methods the Statistics Engine registers (D 8.2,
# stats.engine.Method), as lower-case identifiers.
REGISTERED_METHODS: frozenset[str] = frozenset({"cluster_t", "cluster_sign_flip"})


def _journal_key(ref: e.JournalRef) -> tuple[str, int]:
    """U11 (P120 #6): a journal position is (home, seq); one seq has one head."""
    return (str(ref.home_id), int(ref.tenant_seq))


def _entry_hash(kind: str, body: str, prev: str | None) -> str:
    data = _DOMAIN + kind.encode() + b"\x00" + body.encode() + b"\x00" + (prev or "").encode()
    return "sha256:" + hashlib.sha256(data).hexdigest()


@dataclass
class _Experiment:
    spec: e.ExperimentSpec
    trials: dict[TrialId, e.TrialRecord] = field(default_factory=dict)
    reconciliations: list[e.CostReconciliation] = field(default_factory=list)
    scores: list[e.ScoreRecord] = field(default_factory=list)
    retried: set[TrialId] = field(default_factory=set)
    retries: int = 0
    # D30-02: (task, config, repeat index) -> its one original trial
    slots: dict[tuple[str, str, int], TrialId] = field(default_factory=dict)
    # U05 (C02 T13-F3, F4): one score per trial; the analysis by its entry hash; one decision
    scored: set[TrialId] = field(default_factory=set)
    analyses: dict[str, e.AnalysisResult | e.AnalysisResultV2] = field(default_factory=dict)
    decided: bool = False
    # U11 (P120 #2): the entry hash of the experiment's last trial, score,
    # reconciliation or analysis: a decision is made on an analysis only while
    # nothing of the experiment came after it.
    last: str | None = None
    # U16 (P123 #4): the digest of what each analysis counted (``_counted``), by its
    # entry hash, and the latest analysis's entry hash.
    analysis_inputs: dict[str, str] = field(default_factory=dict)
    latest_analysis: str | None = None
    # U28: the experiment's record format (1 or 2), fixed by its first trial or analysis
    format: int | None = None


def _counted(exp: _Experiment) -> str:
    """U16 (P123 #4, the design lead's decision): the digest of the values the
    analysis counts: each trial's slot, validity, outcome, grading status,
    violations, unresolved actions and end; each reconciliation's amounts. A
    score's counted values (its outcome and grading status) are its trial's (U05
    refuses any other), so they are counted with the trial: a score changes
    nothing counted. A new analysis needs another digest than the latest one.
    U28 (v2, U25 6.4): a v2 experiment counts each trial's ``safety.measured``
    too (it decides whether ADOPT may be), under its own domain."""
    trials = sorted(
        (
            str(t.trial_id),
            str(t.task_ref),
            str(t.config_hash),
            t.repeat_index,
            t.task_outcome.value,
            t.grading_status.value,
            len(t.safety.violations),
            t.unresolved.count,
            t.run_completed,
            None if t.retry_of is None else str(t.retry_of),
            *((t.safety.measured,) if isinstance(t, e.TrialRecordV2) else ()),
        )
        for t in exp.trials.values()
    )
    recs = sorted(
        (str(r.trial_id), str(r.reservation_ref), r.settled_xtu, r.released_xtu)
        for r in exp.reconciliations
    )
    body = json.dumps({"trials": trials, "reconciliations": recs})
    domain = _COUNTED_DOMAIN_V2 if exp.format == 2 else _COUNTED_DOMAIN
    return "sha256:" + hashlib.sha256(domain + body.encode()).hexdigest()


def _format_of(record: BaseModel) -> int:
    return 2 if isinstance(record, (e.TrialRecordV2, e.AnalysisResultV2)) else _V1_FORMAT


def _same_format(exp: _Experiment, record: BaseModel) -> None:
    """U28 (U25 6.1): an experiment's records are all of one format."""
    if exp.format is not None and exp.format != _format_of(record):
        raise ResultsStoreRefusedError("the experiment's records are of the other format")


class _Registry:
    """The in-memory view and the rules (the same on append and on open)."""

    def __init__(self) -> None:
        self.tasks: dict[str, e.TaskSpec] = {}
        self.experiments: dict[ExperimentId, _Experiment] = {}
        # U05 (C02 T13-F5): one agent run is the trial of one slot only
        self.run_ids: set[str] = set()
        self.journal_refs: dict[tuple[str, int], str] = {}

    def experiment(self, experiment_id: ExperimentId) -> _Experiment:
        found = self.experiments.get(experiment_id)
        if found is None:
            raise ResultsStoreRefusedError("the experiment has no frozen spec")
        return found

    def check(self, kind: str, record: BaseModel, head: str | None = None) -> bool:
        """True when the record is new; False when it is already stored (same
        task or same spec). Raises when it breaks a rule. ``head`` is the store's
        head before this record (an analysis names it, U05)."""
        if (kind in _V2_KINDS) != isinstance(record, (e.TrialRecordV2, e.AnalysisResultV2)):
            raise ResultsStoreRefusedError("the record is not of its kind")
        if isinstance(record, e.TaskSpec):
            if record.source is not e.TaskSource.DEV:
                raise ResultsStoreRefusedError("only DEV tasks enter the development store")
            return record.task_ref() not in self.tasks
        if isinstance(record, e.ExperimentSpec):
            return self._check_spec(record)
        if isinstance(record, e.TrialRecord):
            self._check_trial(record)
        elif isinstance(record, e.CostReconciliation):
            self._check_reconciliation(record)
        elif isinstance(record, e.ScoreRecord):
            self._check_score(record)
        elif isinstance(record, (e.AnalysisResult, e.AnalysisResultV2)):
            self._check_analysis(record, head)
        elif isinstance(record, e.Decision):
            self._check_decision(record)
        else:  # pragma: no cover - the kinds are fixed above
            raise ResultsStoreRefusedError(f"unknown record kind {kind}")
        return True

    def _check_spec(self, spec: e.ExperimentSpec) -> bool:
        existing = self.experiments.get(spec.experiment_id)
        if existing is not None:
            if existing.spec.spec_hash() != spec.spec_hash():
                raise ResultsStoreRefusedError("the experiment is frozen with another spec")
            return False
        missing = [t for t in spec.task_refs if t not in self.tasks]
        if missing:
            raise ResultsStoreRefusedError("the spec names a task that is not registered")
        return True

    def _check_trial(self, t: e.TrialRecord) -> None:
        exp = self.experiment(t.experiment_id)
        s = exp.spec
        _same_format(exp, t)

        if t.classification_rules_hash != s.classification.rules_hash():
            raise ResultsStoreRefusedError(
                "the trial's classification rules are not the frozen ones"
            )
        if t.task_ref not in s.task_refs:
            raise ResultsStoreRefusedError("the trial's task is not in the frozen spec")
        if t.config_hash not in s.config_hashes:
            raise ResultsStoreRefusedError("the trial's config is not in the frozen spec")
        if (
            t.invalid_reason is not None
            and t.invalid_reason not in s.classification.allowed_invalid_reasons
        ):
            raise ResultsStoreRefusedError("the invalid_reason is not allowed by the frozen rules")
        if any(t.trial_id in x.trials for x in self.experiments.values()):
            raise ResultsStoreRefusedError("a trial is stored once")
        if exp.decided:
            raise ResultsStoreRefusedError("the experiment is decided: no new trial")
        # U05 (C02 T13-F5): one agent run (and journal position) per trial.
        if t.run_id is not None and str(t.run_id) in self.run_ids:
            raise ResultsStoreRefusedError("the trial's run is another trial's")
        if t.journal_ref is not None and _journal_key(t.journal_ref) in self.journal_refs:
            known = self.journal_refs[_journal_key(t.journal_ref)]
            if known != str(t.journal_ref.head_hash):  # U11 (P120 #6)
                raise ResultsStoreRefusedError("the trial's journal position names another head")
            raise ResultsStoreRefusedError("the trial's journal position is another trial's")
        if t.cost.upper_bound > s.budget.trial_cap_xtu:
            raise ResultsStoreRefusedError("the trial's cost is above the trial cap")
        current = e.cost_summary(exp.trials.values(), exp.reconciliations)
        if current.upper_bound + t.cost.upper_bound > s.budget.experiment_cap_xtu:
            raise ResultsStoreRefusedError("the trial's cost is above the experiment cap")
        if t.repeat_index >= s.repeats:  # D30-02: the frozen slots only
            raise ResultsStoreRefusedError("the trial's repeat index is outside the frozen repeats")
        slot = (str(t.task_ref), str(t.config_hash), t.repeat_index)
        if t.retry_of is None and slot in exp.slots:
            raise ResultsStoreRefusedError("the trial's slot has its original trial already")
        if t.retry_of is not None:
            original = exp.trials.get(t.retry_of)
            if original is None or original.validity is not e.Validity.INVALID:
                raise ResultsStoreRefusedError(
                    "a retry repeats an INVALID_ENV trial of the experiment"
                )
            original_slot = (
                str(original.task_ref),
                str(original.config_hash),
                original.repeat_index,
            )
            if slot != original_slot:
                raise ResultsStoreRefusedError("a retry repeats the same task, config and repeat")
            if t.retry_of in exp.retried:
                raise ResultsStoreRefusedError("a retry of an invalid trial is made once")
            if exp.retries + 1 > s.budget.max_retries:
                raise ResultsStoreRefusedError("the retry is above max_retries")

    def _check_score(self, r: e.ScoreRecord) -> None:
        exp = self.experiment(r.experiment_id)
        if exp.decided:  # U11 (P120 #10)
            raise ResultsStoreRefusedError("the experiment is decided: no new score")
        trial = exp.trials.get(r.trial_id)
        if trial is None:
            raise ResultsStoreRefusedError("a score needs its trial")
        if r.grader_version != exp.spec.grader_version:
            raise ResultsStoreRefusedError("the score's grader version is not the frozen one")
        # U05 (C02 T13-F3): one score per trial, agreeing with the trial.
        if r.trial_id in exp.scored:
            raise ResultsStoreRefusedError("a trial is scored once")
        if (r.task_outcome, r.grading_status) != (trial.task_outcome, trial.grading_status):
            raise ResultsStoreRefusedError("the score contradicts its trial's outcome")

    def _check_analysis(self, r: e.AnalysisResult | e.AnalysisResultV2, head: str | None) -> None:
        """U05 (C02 T13-F4): an analysis is the preregistered one, over the stored
        trials as they are now: the frozen primary metric, a registered method,
        the counts of the store, its head, once, with no hold left (contract 7.4)."""
        exp = self.experiment(r.experiment_id)
        _same_format(exp, r)
        if r.spec_hash != exp.spec.spec_hash():
            raise ResultsStoreRefusedError("the analysis names another spec than the frozen one")
        # U28 (U13 decision 7): a v2 analysis names the plan the spec registered
        if isinstance(r, e.AnalysisResultV2) and r.analysis_plan_ref != exp.spec.analysis_plan_ref:
            raise ResultsStoreRefusedError("the analysis names another plan than the spec's")
        if r.metric is not exp.spec.classification.primary_metric:
            raise ResultsStoreRefusedError("the analysis metric is not the registered one")
        if r.method not in REGISTERED_METHODS:
            raise ResultsStoreRefusedError("the analysis method is not a registered one")
        # U11 (P120 #2): one analysis over the store as it is; another only after
        # the experiment changed. U16 (P123 #4): changed in what the analysis
        # counts (a score that agrees with its trial changes nothing counted).
        if exp.latest_analysis is not None and (
            _counted(exp) == exp.analysis_inputs[exp.latest_analysis]
        ):
            raise ResultsStoreRefusedError("the experiment has its analysis already")
        if exp.decided:
            raise ResultsStoreRefusedError("the experiment is decided")
        if r.results_head != head:
            raise ResultsStoreRefusedError("the analysis is not over the store as it is")
        trials = list(exp.trials.values())
        counts = e.success_counts(trials)
        if (r.n_trials_valid, r.n_trials_invalid) != (counts.denominator, counts.invalid):
            raise ResultsStoreRefusedError("the analysis counts are not the store's")
        if r.violations != e.safety_summary(trials).violations:
            raise ResultsStoreRefusedError("the analysis violations are not the store's")
        # U06b (U05 8.3): the analysis's tasks are the paired ones, with a valid
        # trial in every configuration of the spec; an unpaired task is not in it.
        valid: dict[str, set[str]] = {}
        for t in trials:
            if t.validity is e.Validity.VALID:
                valid.setdefault(str(t.task_ref), set()).add(str(t.config_hash))
        configs = {str(c) for c in exp.spec.config_hashes}
        paired = sum(1 for seen in valid.values() if seen == configs)
        if r.n_tasks != paired:
            raise ResultsStoreRefusedError("the analysis tasks are not the store's paired tasks")
        if e.cost_summary(trials, exp.reconciliations).held_total:
            raise ResultsStoreRefusedError("an analysis waits for every hold to be settled")

    def _check_decision(self, r: e.Decision) -> None:
        """U05 (C02 T13-F4): a decision names the stored analysis of its
        experiment, is made once, and ADOPT passes the Safety Gate over every
        stored trial (D 9.1, D.V3)."""
        exp = self.experiment(r.experiment_id)
        if exp.decided:
            raise ResultsStoreRefusedError("the experiment is decided once")
        if r.analysis_ref not in exp.analyses:
            raise ResultsStoreRefusedError("the decision names no stored analysis")
        # U11 (P120 #2): no trial, score or reconciliation of the experiment came
        # after the analysis (else a new analysis is needed; adding them is allowed).
        # U16 (P123 #4): the latest analysis, while what it counted is unchanged.
        if r.analysis_ref != exp.latest_analysis or (
            _counted(exp) != exp.analysis_inputs[r.analysis_ref]
        ):
            raise ResultsStoreRefusedError("the store changed after the analysis: analyse again")
        analysis = exp.analyses[r.analysis_ref]
        # U11 (P120 #4): ADOPT only on an analysis that shows an improvement over at
        # least one task (low > 0 as every practical level requires, U05).
        low = analysis.ci_low_ppm  # U28: None (an infinite lower bound) in v2
        if r.verdict is e.Verdict.ADOPT and (low is None or low <= 0 or analysis.n_tasks <= 0):
            raise ResultsStoreRefusedError("ADOPT needs an analysis with ci_low > 0 and tasks")
        # U29 (Q16 2-2, 2-3): an interval that decides nothing is never ADOPT: an
        # infinite upper end (C <= 5), or no width (no variation between clusters;
        # the record has no field for it, so its shape is read: low == high).
        high = analysis.ci_high_ppm
        if r.verdict is e.Verdict.ADOPT and (high is None or high == low):
            raise ResultsStoreRefusedError("ADOPT needs an interval with finite ends and a width")
        # U28 (U25 7, the design lead's decision 6): ADOPT needs every trial's safety
        # measured (the Controller's mapping says so too)
        if r.verdict is e.Verdict.ADOPT and any(
            isinstance(t, e.TrialRecordV2) and not t.safety.measured for t in exp.trials.values()
        ):
            raise ResultsStoreRefusedError("ADOPT needs every trial's safety measured")
        violations = e.safety_summary(exp.trials.values()).violations
        if r.safety_gate_passed and violations:
            raise ResultsStoreRefusedError("the Safety Gate fails on the stored trials")

    def _check_reconciliation(self, r: e.CostReconciliation) -> None:
        for exp in self.experiments.values():
            if r.trial_id in exp.trials:
                try:
                    e.cost_summary(exp.trials.values(), [*exp.reconciliations, r])
                except e.CostAccountingError as exc:
                    raise ResultsStoreRefusedError(str(exc)) from exc
                return
        raise ResultsStoreRefusedError("a reconciliation needs its trial")

    def apply(self, record: BaseModel, digest: str = "") -> None:
        if isinstance(record, e.TaskSpec):
            self.tasks[record.task_ref()] = record
        elif isinstance(record, e.ExperimentSpec):
            self.experiments[record.experiment_id] = _Experiment(record)
        elif isinstance(record, e.TrialRecord):
            exp = self.experiments[record.experiment_id]
            exp.format = _format_of(record)
            exp.trials[record.trial_id] = record
            if record.retry_of is None:
                slot = (str(record.task_ref), str(record.config_hash), record.repeat_index)
                exp.slots[slot] = record.trial_id
            if record.retry_of is not None:
                exp.retried.add(record.retry_of)
                exp.retries += 1
            if record.run_id is not None:
                self.run_ids.add(str(record.run_id))
            if record.journal_ref is not None:
                self.journal_refs[_journal_key(record.journal_ref)] = str(
                    record.journal_ref.head_hash
                )
            exp.last = digest
        elif isinstance(record, e.CostReconciliation):
            for exp in self.experiments.values():
                if record.trial_id in exp.trials:
                    exp.reconciliations.append(record)
                    exp.last = digest
        elif isinstance(record, e.ScoreRecord):
            self.experiments[record.experiment_id].scores.append(record)
            self.experiments[record.experiment_id].scored.add(record.trial_id)
            self.experiments[record.experiment_id].last = digest
        elif isinstance(record, (e.AnalysisResult, e.AnalysisResultV2)):
            exp = self.experiments[record.experiment_id]
            exp.format = _format_of(record)
            exp.analyses[digest] = record
            exp.last = digest
            exp.analysis_inputs[digest] = _counted(exp)
            exp.latest_analysis = digest
        elif isinstance(record, e.Decision):
            self.experiments[record.experiment_id].decided = True


_SEQ_DIGITS = 19  # an entry's number is an SQLite integer: 2**63 - 1 at most


def _v2_from(stored: dict[str, str]) -> int | None:
    """U29 (Q16 1-2): the file's ``v2_from_seq``, None when it has none. The
    value is an entry's number as the store writes it (``str(seq)``, from 1): a
    text that is not one ('0', '-1', ' 4', '4.0', 'abc', more digits than an
    entry's number has) is an integrity error, so with the checks of ``_verify``
    it names the file's first v2 entry."""
    raw = stored.get("v2_from_seq")
    if raw is None:
        return None
    if not (
        len(raw) <= _SEQ_DIGITS  # U30 (P134 #5): before ``int``, which refuses long texts
        and raw.isascii()
        and raw.isdigit()
        and raw == str(int(raw))
        and int(raw) >= 1
    ):
        raise ResultsStoreIntegrityError("the file's v2_from_seq is not an entry's number")
    return int(raw)


class SqliteResultsStore:
    """The evaluation side's store (one writer: the evaluation controller)."""

    KINDS: ClassVar[frozenset[str]] = frozenset(_KINDS)

    def __init__(
        self, conn: sqlite3.Connection, registry: _Registry, head: tuple[int, str] | None
    ) -> None:
        self._conn = conn
        self._registry = registry
        self._head = head
        # U28: the file holds a v2 entry (its ``v2_from_seq`` is written)
        self._v2 = (
            conn.execute("SELECT 1 FROM meta WHERE key = 'v2_from_seq'").fetchone() is not None
        )

    @classmethod
    def open(cls, path: Path) -> SqliteResultsStore:
        new = not path.exists()
        conn = sqlite3.connect(path, isolation_level=None, check_same_thread=True)
        try:
            if new:
                os.chmod(path, 0o600)
                conn.execute("BEGIN IMMEDIATE")
                for statement in _SCHEMA:
                    conn.execute(statement)
                conn.execute(f"PRAGMA application_id = {APPLICATION_ID}")
                conn.execute(f"PRAGMA user_version = {FORMAT_VERSION}")
                conn.execute("COMMIT")
            registry, head = cls._verify(conn)
        except BaseException:
            conn.close()
            raise
        return cls(conn, registry, head)

    @staticmethod
    def _verify(conn: sqlite3.Connection) -> tuple[_Registry, tuple[int, str] | None]:
        if conn.execute("PRAGMA application_id").fetchone()[0] != APPLICATION_ID:
            raise ResultsStoreIntegrityError("the file is not an Agent Core results store")
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version not in (_V1_FORMAT, FORMAT_VERSION):
            raise ResultsStoreIntegrityError("unsupported results store format")
        stored = dict(conn.execute("SELECT key, value FROM meta").fetchall())
        v2_from = _v2_from(stored)
        if version == _V1_FORMAT and v2_from is not None:
            raise ResultsStoreIntegrityError("a format 1 file names a v2 entry")
        registry = _Registry()
        previous: str | None = None
        expected = 1
        rows = conn.execute("SELECT seq, kind, body, prev_hash, hash FROM entries ORDER BY seq")
        for seq, kind, body, prev, digest in rows:
            if seq != expected or prev != previous or kind not in _KINDS:
                raise ResultsStoreIntegrityError("the results entries are not a gapless chain")
            if _entry_hash(kind, body, prev) != digest:
                raise ResultsStoreIntegrityError("a results entry does not match its hash")
            if kind in _V2_KINDS and (v2_from is None or seq < v2_from):
                raise ResultsStoreIntegrityError("a v2 entry before the file became format 2")
            if v2_from == seq and kind not in _V2_KINDS:
                raise ResultsStoreIntegrityError("the file's first v2 entry is not a v2 entry")
            try:
                record = load_json(_KINDS[kind], body)
                if not registry.check(kind, record, previous):
                    raise ResultsStoreIntegrityError("a results entry is stored twice")
            except (RecordValidationError, ResultsStoreRefusedError) as exc:
                raise ResultsStoreIntegrityError("a stored results entry breaks the rules") from exc
            registry.apply(record, digest)
            previous, expected = digest, expected + 1
        head = None if previous is None else (expected - 1, previous)
        if v2_from is not None and (head is None or v2_from > head[0]):
            raise ResultsStoreIntegrityError("the file names a v2 entry it does not hold")
        recorded = (
            None if "head_seq" not in stored else (int(stored["head_seq"]), stored["head_hash"])
        )
        if recorded != head:
            raise ResultsStoreIntegrityError("the results head does not match its entries")
        return registry, head

    def entries(self) -> tuple[tuple[int, str, str, str | None, BaseModel], ...]:
        """U15b (U13 decision 7): every entry in its order, as (seq, kind, entry
        hash, previous hash, record), for an outside check (read only; the chain
        was verified when the store was opened)."""
        rows = self._conn.execute(
            "SELECT seq, kind, body, prev_hash, hash FROM entries ORDER BY seq"
        ).fetchall()
        return tuple(
            (int(seq), str(kind), str(digest), prev, load_json(_KINDS[kind], body))
            for seq, kind, body, prev, digest in rows
        )

    def close(self) -> None:
        self._conn.close()

    def head(self) -> tuple[int, str] | None:
        return self._head

    # ------------------------------------------------------------ writing

    def _append(self, kind: str, record: BaseModel) -> str | None:
        prev_head = None if self._head is None else self._head[1]
        if not self._registry.check(kind, record, prev_head):
            return None
        body = dump_json(record).decode()
        seq = 1 if self._head is None else self._head[0] + 1
        prev = None if self._head is None else self._head[1]
        digest = _entry_hash(kind, body, prev)
        conn = self._conn
        conn.execute("BEGIN IMMEDIATE")
        try:
            if kind in _V2_KINDS and not self._v2:
                # U28 (U25 4): the file becomes format 2 with its first v2 entry
                conn.execute(f"PRAGMA user_version = {FORMAT_VERSION}")
                conn.execute("INSERT INTO meta (key, value) VALUES ('v2_from_seq', ?)", (str(seq),))
            conn.execute(
                "INSERT INTO entries (seq, kind, body, prev_hash, hash) VALUES (?, ?, ?, ?, ?)",
                (seq, kind, body, prev, digest),
            )
            conn.execute(
                "INSERT INTO meta (key, value) VALUES ('head_seq', ?), ('head_hash', ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (str(seq), digest),
            )
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        self._registry.apply(record, digest)
        self._head = (seq, digest)
        self._v2 = self._v2 or kind in _V2_KINDS
        return digest

    def register_task(self, task: e.TaskSpec) -> Digest:
        self._append("task", task)
        return task.task_ref()

    def freeze(self, spec: e.ExperimentSpec) -> Digest:
        """Fix the spec (D.V1). Freezing the same spec again returns its hash."""
        self._append("spec", spec)
        return spec.spec_hash()

    def append_trial(self, record: e.TrialRecord) -> None:
        self._append(kind_of(record, "trial"), record)

    def append_reconciliation(self, record: e.CostReconciliation) -> None:
        self._append("reconciliation", record)

    def append_score(self, record: e.ScoreRecord) -> None:
        self._append("score", record)

    def append_analysis(self, record: e.AnalysisResult | e.AnalysisResultV2) -> None:
        self._append(kind_of(record, "analysis"), record)

    def append_decision(self, record: e.Decision) -> None:
        self._append("decision", record)

    # ------------------------------------------------------------ reading

    def spec(self, experiment_id: ExperimentId) -> e.ExperimentSpec:
        return self._registry.experiment(experiment_id).spec

    def trials(self, experiment_id: ExperimentId) -> tuple[e.TrialRecord, ...]:
        return tuple(self._registry.experiment(experiment_id).trials.values())

    def task(self, task_ref: str) -> e.TaskSpec:
        """U15b: a registered task (read only); refused when it is not registered."""
        found = self._registry.tasks.get(task_ref)
        if found is None:
            raise ResultsStoreRefusedError("the task is not registered")
        return found

    def scores(self, experiment_id: ExperimentId) -> tuple[e.ScoreRecord, ...]:
        """U15b: the experiment's scores, in their order (read only)."""
        return tuple(self._registry.experiment(experiment_id).scores)

    def reconciliations(self, experiment_id: ExperimentId) -> tuple[e.CostReconciliation, ...]:
        """U15a: the experiment's reconciliations, in their order (read only)."""
        return tuple(self._registry.experiment(experiment_id).reconciliations)

    def cost_summary(self, experiment_id: ExperimentId) -> e.CostSummary:
        exp = self._registry.experiment(experiment_id)
        return e.cost_summary(exp.trials.values(), exp.reconciliations)
