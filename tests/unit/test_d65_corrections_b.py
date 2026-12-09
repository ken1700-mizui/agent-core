"""D65-B: regressions for D64-02, 03, 04 and 07 (the L3 evidence side).

Genuine histories come from the real supervisor logic over fake cgroups
(an authenticated record); negative histories are those records forged,
either appended through the record (still authenticated) or edited after
loading. Synthetic data only; nothing here acts on a real environment."""

from __future__ import annotations

import copy
import dataclasses
import importlib.machinery
import subprocess
import types
from pathlib import Path
from typing import Any

import pytest

from agent_core.types.errors import SandboxUnavailableError
from agent_core.types.ids import AttemptId, BrokerInstanceId, ReceiptId
from agent_core.types.sandbox import SandboxState
from agent_core.types.supervisor import Registration, parent_name
from agent_core.types.supervisor import TargetState as S
from agent_core_broker.fake import FakeSandbox, container_id_of, fake_pid, program_ref
from agent_core_supervisor.record import SupervisorRecord
from agent_core_supervisor.supervisor import DsRefusedError
from support import broker_world as bw
from support import builders as b
from support import e6_cases as cases
from support import e6_evidence as e6
from support import e6_harness as harness
from support import e6_identity
from support import sandbox_world as sw
from support import supervisor_world as dsw
from support.e6_spec_fixture import good_facts, good_ledger, spec_doc
from support.e6_trace import CpuStats, TraceCollector, TraceEvent

MS = 1_000_000


class Boot:
    def __init__(self) -> None:
        self.boot_id, self.ms = "boot-a", 1_000_000

    def __call__(self) -> tuple[str, int]:
        return self.boot_id, self.ms


class World:
    def __init__(self, where: Path) -> None:
        self.where = where
        self.sandbox = FakeSandbox()
        self.cg = dsw.ParentCgroups(self.sandbox)
        self.boot = Boot()
        self.attempts: dict[str, str] = {}
        self.ds = dsw.supervisor(
            where, self.cg, boot=self.boot, layout="a1-parent", invocation="inv-1"
        )

    def registered(self, stage: str = "attached") -> ReceiptId:
        receipt = b.new_id(ReceiptId)
        attempt = b.new_id(AttemptId)
        self.attempts[str(receipt)] = str(attempt)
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
        if stage in ("confirmed", "attached"):
            self.ds.confirm_start(receipt)
        if stage == "attached":
            self.sandbox.start_created(receipt)
            self.ds.started(receipt, fake_pid(receipt))
        return receipt

    def stop_container(self, receipt: ReceiptId) -> None:
        self.sandbox.containers[receipt].state = SandboxState.STOPPED

    def vanish(self, receipt: ReceiptId) -> None:
        self.cg.parents.pop(parent_name(receipt), None)

    @property
    def path(self) -> Path:
        return self.where / "deadline-supervisor.log"

    def manifest(self, expect: dict[str, str]) -> e6.Manifest:
        return e6.Manifest(
            record_id=str(self.ds.record_id),
            receipts={
                r: {"attempt_id": self.attempts.get(r, "none"), "case_id": "C", "expect": x}
                for r, x in expect.items()
            },
        )

    def judge(self, expect: dict[str, str]) -> dict[str, e6.Verdict]:
        manifest = self.manifest(expect)
        self.ds.close()
        events = e6.load_record(self.path, dsw.DS_KEY, manifest)
        return e6.judge_population(events, manifest, uncertainty_ns=MS)

    def events(self, expect: dict[str, str]) -> tuple[list[dict[str, Any]], e6.Manifest]:
        manifest = self.manifest(expect)
        self.ds.close()
        return e6.load_record(self.path, dsw.DS_KEY, manifest), manifest


def _closure_of(events: list[dict[str, Any]], receipt: str, state: str) -> int:
    return next(
        i
        for i, e in enumerate(events)
        if e.get("receipt_id") == receipt and e.get("kind") == "state" and e.get("state") == state
    )


# ---------------------------------------------------------------- D64-02 the counterexample


def test_d64_02_an_authenticated_release_without_closure_evidence_never_passes(
    tmp_path: Path,
) -> None:
    """Before D65: PASS for expect=closure on the label RELEASED alone."""
    w = World(tmp_path / "ds")
    receipt = w.registered("registered")
    manifest = w.manifest({str(receipt): "closure"})
    w.ds.close()
    record = SupervisorRecord.open(w.path, dsw.DS_KEY)
    record.append({"kind": "state", "receipt_id": str(receipt), "state": "RELEASED"})
    record.close()
    events = e6.load_record(w.path, dsw.DS_KEY, manifest)
    verdict = e6.judge_population(events, manifest, uncertainty_ns=MS)[str(receipt)]
    assert verdict.result != e6.PASS
    assert any("no closure evidence" in r for r in verdict.reasons)


# ---------------------------------------------------------------- genuine closures, each branch


def _c2(w: World) -> str:
    receipt = b.new_id(ReceiptId)
    w.attempts[str(receipt)] = str(b.new_id(AttemptId))
    reserved = w.ds.reserve(receipt)
    w.sandbox.create(receipt, program_ref("hang"), 5_000, cgroup_parent=reserved.cgroup_parent)
    w.ds.register(
        Registration(
            receipt_id=receipt,
            attempt_id=AttemptId(w.attempts[str(receipt)]),
            container_id=container_id_of(receipt),
            deadline_ms=5_000,
            grace_ms=1_000,
            p2_instance=b.new_id(BrokerInstanceId),
        )
    )
    w.boot.ms += 60_000  # past its start window
    with pytest.raises(DsRefusedError):
        w.ds.confirm_start(receipt)
    return str(receipt)


def _c1_observed_empty(w: World) -> str:
    receipt = w.registered("confirmed")  # never started: its parent stays empty
    w.boot.ms += 60_000
    w.ds.tick()
    return str(receipt)


def _c1_absent_no_inference(w: World) -> str:
    receipt = w.registered("registered")
    w.vanish(receipt)
    w.boot.ms += 60_000
    w.ds.tick()
    return str(receipt)


def _c3_observed_empty(w: World) -> str:
    receipt = w.registered("attached")
    w.stop_container(receipt)
    w.ds.release(receipt)
    return str(receipt)


def _c3_absent_ended(w: World) -> str:
    receipt = w.registered("attached")
    w.stop_container(receipt)
    w.vanish(receipt)
    w.ds.release(receipt)  # the recorded init ended: namespace_init, this instance
    return str(receipt)


def _c3_absent_no_inference(w: World) -> str:
    receipt = w.registered("registered")
    w.vanish(receipt)
    w.ds.release(receipt)
    return str(receipt)


BRANCHES = {
    "C2 confirm_start_expired": (_c2, "EXPIRED_UNSEEN", "confirm_start_expired"),
    "C1 observed_empty": (_c1_observed_empty, "EXPIRED_UNSEEN", "observed_empty"),
    "C1 absent_no_inference_required": (
        _c1_absent_no_inference,
        "EXPIRED_UNSEEN",
        "absent_no_inference_required",
    ),
    "C3 released_observed_empty": (_c3_observed_empty, "RELEASED", "released_observed_empty"),
    "C3 released_absent_ended": (_c3_absent_ended, "RELEASED", "released_absent_ended"),
    "C3 released_absent_no_inference_required": (
        _c3_absent_no_inference,
        "RELEASED",
        "released_absent_no_inference_required",
    ),
}


@pytest.mark.parametrize("branch", sorted(BRANCHES))
def test_d64_02_each_genuine_closure_branch_passes(tmp_path: Path, branch: str) -> None:
    make, state, closure = BRANCHES[branch]
    w = World(tmp_path / "ds")
    receipt = make(w)
    events, manifest = w.events({receipt: "closure"})
    k = _closure_of(events, receipt, state)
    assert events[k]["basis"]["closure_basis"] == closure
    verdict = e6.judge_population(events, manifest, uncertainty_ns=MS)[receipt]
    assert verdict.result == e6.PASS, verdict


def test_d64_02_a_closure_claims_no_termination(tmp_path: Path) -> None:
    w = World(tmp_path / "ds")
    receipt = _c1_observed_empty(w)
    events, manifest = w.events({receipt: "deadline_stop"})
    verdict = e6.judge_population(events, manifest, uncertainty_ns=MS)[receipt]
    assert verdict.result != e6.PASS  # a closure is never a deadline stop (J1/J2)
    assert not any(e.get("state") == "KILLED" for e in events)


def _forged(tmp_path: Path, branch: str, change: Any) -> e6.Verdict:
    make, state, _ = BRANCHES[branch]
    w = World(tmp_path / "ds")
    receipt = make(w)
    events, manifest = w.events({receipt: "closure"})
    forged = copy.deepcopy(events)
    change(forged[_closure_of(forged, receipt, state)])
    return e6.judge_population(forged, manifest, uncertainty_ns=MS)[receipt]


def _set(path: str, value: Any) -> Any:
    def change(e: dict[str, Any]) -> None:
        node = e
        *head, last = path.split(".")
        for part in head:
            node = node[part]
        node[last] = value

    return change


def _drop(path: str) -> Any:
    def change(e: dict[str, Any]) -> None:
        node = e
        *head, last = path.split(".")
        for part in head:
            node = node[part]
        node.pop(last)

    return change


NEGATIVES = [
    ("C2 confirm_start_expired", _drop("basis.closure_basis")),
    ("C2 confirm_start_expired", _set("closed_at_ms", 1_000_001)),  # before its window ended
    ("C2 confirm_start_expired", _set("basis.obs", {"state": "empty"})),  # an observation claimed
    ("C2 confirm_start_expired", _set("basis.site", "C1")),
    ("C1 observed_empty", _set("basis.obs.ino", 999)),  # another cgroup
    ("C1 observed_empty", _set("basis.expected_ino", 999)),
    ("C1 observed_empty", _set("basis.obs.state", "populated")),
    ("C1 observed_empty", _set("basis.obs.start_ns", -5)),
    ("C1 observed_empty", _set("basis.obs.owned", False)),
    ("C1 observed_empty", _set("closed_at_ms", 1_000_001)),
    ("C1 absent_no_inference_required", _set("basis.state_before", "ATTACHED")),
    ("C1 absent_no_inference_required", _set("basis.obs.state", "empty")),
    ("C3 released_observed_empty", _set("basis.site", "C1")),
    ("C3 released_observed_empty", _set("basis.obs.ino", 999)),
    ("C3 released_absent_ended", _set("basis.branch", "new_boot")),  # no new boot shown
    ("C3 released_absent_ended", _set("basis.supporting.init_recorded", False)),
    ("C3 released_absent_ended", _set("basis.supporting.processes", [])),
    ("C3 released_absent_ended", _set("basis.branch", "guessed")),
    ("C3 released_absent_no_inference_required", _set("basis.state_before", "CONFIRMED")),
    ("C3 released_absent_no_inference_required", _set("basis.closure_basis", "made_up")),
]


@pytest.mark.parametrize(("branch", "change"), NEGATIVES)
def test_d64_02_missing_invalid_or_contradictory_closure_evidence_never_passes(
    tmp_path: Path, branch: str, change: Any
) -> None:
    assert _forged(tmp_path, branch, change).result != e6.PASS


def test_d64_02_a_new_boot_closure_needs_the_boots_to_differ(tmp_path: Path) -> None:
    """The new-boot branch, built on a genuine absent_ended release."""

    def new_boot(e: dict[str, Any]) -> None:
        e["basis"]["branch"] = "new_boot"
        e["basis"]["supporting"] = {"recorded_boot_id": "boot-a", "current_boot_id": "boot-b"}
        e["basis"]["boot_id"] = "boot-b"

    assert _forged(tmp_path / "a", "C3 released_absent_ended", new_boot).result == e6.PASS

    def same_boot(e: dict[str, Any]) -> None:
        new_boot(e)
        e["basis"]["supporting"]["current_boot_id"] = "boot-a"

    assert _forged(tmp_path / "b", "C3 released_absent_ended", same_boot).result == e6.FAIL


def test_d64_02_a_unit_stop_closure_needs_a_new_invocation(tmp_path: Path) -> None:
    def unit_stop(e: dict[str, Any], current: str) -> None:
        e["basis"]["branch"] = "unit_stop"
        e["basis"]["invocation"] = current
        e["basis"]["supporting"] = {
            "recorded_invocation": "inv-1",
            "current_invocation": current,
            "seen_by_this_invocation": False,
            "prior_loss": False,
        }

    ok = _forged(tmp_path / "a", "C3 released_absent_ended", lambda e: unit_stop(e, "inv-2"))
    assert ok.result == e6.PASS
    same = _forged(tmp_path / "b", "C3 released_absent_ended", lambda e: unit_stop(e, "inv-1"))
    assert same.result == e6.FAIL


def test_d64_02_every_closure_event_is_judged_not_only_the_last(tmp_path: Path) -> None:
    """An invalid EXPIRED_UNSEEN followed by a genuine-looking release."""
    w = World(tmp_path / "ds")
    receipt = _c1_observed_empty(w)
    w.ds.release(ReceiptId(receipt))
    events, manifest = w.events({receipt: "closure"})
    assert e6.judge_population(events, manifest, uncertainty_ns=MS)[receipt].result == e6.PASS
    forged = copy.deepcopy(events)
    forged[_closure_of(forged, receipt, "EXPIRED_UNSEEN")]["basis"]["obs"]["ino"] = 999
    assert e6.judge_population(forged, manifest, uncertainty_ns=MS)[receipt].result == e6.FAIL


def test_d64_02_a_stopped_receipt_is_never_a_closure(tmp_path: Path) -> None:
    w = World(tmp_path / "ds")
    receipt = w.registered("attached")
    w.boot.ms += 6_000
    w.ds.tick()
    w.ds.tick()
    assert w.ds.view(receipt).state is S.KILLED
    w.ds.release(receipt)
    verdict = w.judge({str(receipt): "closure"})[str(receipt)]
    assert verdict.result == e6.FAIL
    assert "a closure case was stopped" in verdict.reasons


# ---------------------------------------------------------------- reservations


def _reserved_only(w: World) -> str:
    receipt = b.new_id(ReceiptId)
    w.ds.reserve(receipt)
    w.boot.ms += 60_000  # its window passes: the supervisor removes the parent
    w.ds.tick()
    return str(receipt)


def test_d64_02_a_reserve_only_history_is_part_of_the_population(tmp_path: Path) -> None:
    w = World(tmp_path / "ds")
    receipt = _reserved_only(w)
    events, manifest = w.events({receipt: "reservation_only"})
    assert any(e.get("kind") == "unreserve" for e in events)
    assert e6.judge_population(events, manifest, uncertainty_ns=MS)[receipt].result == e6.PASS
    as_registered = e6.Manifest(
        manifest.record_id, {receipt: {**manifest.receipts[receipt], "expect": "closure"}}
    )
    verdict = e6.judge_population(events, as_registered, uncertainty_ns=MS)[receipt]
    assert verdict.result != e6.PASS


def test_d64_02_a_reserve_only_receipt_outside_the_manifest_fails(tmp_path: Path) -> None:
    w = World(tmp_path / "ds")
    receipt = _reserved_only(w)
    events, manifest = w.events({})
    verdicts = e6.judge_population(events, manifest, uncertainty_ns=MS)
    assert verdicts[receipt].result == e6.FAIL


@pytest.mark.parametrize(
    "removal",
    [
        {"result": "absent_before"},
        {"not_applicable": "not_own_cgroup", "seen": "foreign"},
        {"result": "removed_by_ds", "seen_before": "empty", "seen_after": "absent", "ino": 999},
    ],
)
def test_d64_02_a_reservation_end_needs_the_supervisors_own_removal(
    tmp_path: Path, removal: dict[str, Any]
) -> None:
    w = World(tmp_path / "ds")
    receipt = _reserved_only(w)
    events, manifest = w.events({receipt: "reservation_only"})
    forged = copy.deepcopy(events)
    k = next(i for i, e in enumerate(forged) if e.get("kind") == "unreserve")
    forged[k]["removal"] = removal
    assert e6.judge_population(forged, manifest, uncertainty_ns=MS)[receipt].result != e6.PASS


def test_d64_02_a_reservation_stage_stop_must_be_confirmed(tmp_path: Path) -> None:
    w = World(tmp_path / "ds")
    receipt = b.new_id(ReceiptId)
    w.ds.reserve(receipt)
    target = parent_name(receipt)
    w.cg.extra[target] = {9_401}  # a process in the reservation
    w.cg.fail_kill.add(target)
    w.ds.tick()
    w.boot.ms += 3_000
    w.ds.tick()
    verdict = w.judge({str(receipt): "reservation_only"})[str(receipt)]
    assert verdict.result == e6.FAIL  # KILL_UNCONFIRMED


@pytest.mark.parametrize("order", ["register_after_unreserve", "register_without_reserve"])
def test_d64_02_reservation_and_registration_must_relate(tmp_path: Path, order: str) -> None:
    w = World(tmp_path / "ds")
    receipt = _c3_observed_empty(w)
    events, manifest = w.events({receipt: "closure"})
    forged = copy.deepcopy(events)
    reg = next(i for i, e in enumerate(forged) if e.get("kind") == "register")
    if order == "register_after_unreserve":
        forged.insert(reg, {"kind": "unreserve", "receipt_id": receipt, "removal": {}})
    else:
        forged = [e for e in forged if e.get("kind") != "reserve"]
        forged.insert(0, {"kind": "reserve", "receipt_id": "rcp_other", "target": "x"})
    assert e6.judge_population(forged, manifest, uncertainty_ns=MS)[receipt].result == e6.FAIL


# ---------------------------------------------------------------- D64-03 immutable RunSpec


def _loaded(**kw: Any) -> tuple[dict[str, Any], e6.RunSpec]:
    doc = spec_doc(**kw)
    spec = e6.load_run_spec(doc, execution_sha="a" * 40, approved=frozenset({e6.spec_digest(doc)}))
    return doc, spec


def test_d64_03_the_approved_spec_cannot_be_changed_in_place() -> None:
    """Before D65: ``spec.manifest.receipts`` and ``spec.cases`` were the
    caller's dicts: a receipt could be added after approval, digest intact."""
    _, spec = _loaded()
    with pytest.raises(TypeError):
        spec.manifest.receipts["r-extra"] = {"case_id": "FC-01"}  # type: ignore[index]
    with pytest.raises(TypeError):
        spec.manifest.receipts["r1"]["expect"] = "closure"  # type: ignore[index]
    with pytest.raises(TypeError):
        spec.cases["FC-02"] = spec.cases["FC-01"]  # type: ignore[index]
    with pytest.raises(TypeError):
        spec.qualification.sources["timing"] = "elsewhere"  # type: ignore[index]
    with pytest.raises(AttributeError):
        spec.digest = "0" * 64  # type: ignore[misc]
    assert isinstance(spec.source["diag_required"], tuple)
    spec.verify_unchanged()


def test_d64_03_the_input_document_is_never_aliased() -> None:
    doc, spec = _loaded()
    doc["manifest"]["receipts"]["r-extra"] = {"attempt_id": "x", "case_id": "FC-01"}
    doc["cases"]["FC-01"]["max_operations"] = 10_000
    doc["traces_required"].append("w-extra")
    doc["qualification"]["uncertainty_max_ns"] = 1
    assert set(spec.manifest.receipts) == {"r1"}
    assert spec.cases["FC-01"].max_operations == 5
    assert spec.traces_required == frozenset({"w1"})
    assert spec.qualification.uncertainty_max_ns == 2_000_000
    spec.verify_unchanged()


def test_d64_03_a_swapped_field_is_detected() -> None:
    _, spec = _loaded()
    other = e6.Manifest(spec.manifest.record_id, {**spec.manifest.receipts, "r2": {}})
    object.__setattr__(spec, "manifest", other)  # bypassing the frozen dataclass
    with pytest.raises(e6.BoundsError):
        spec.verify_unchanged()


@pytest.mark.parametrize(
    "change",
    [
        {"qualification": {}},
        {"evidence": {"collection_id": "c"}},
        {"execution_sha": "A" * 40},
        {"manifest": {"record_id": "rec-1", "receipts": {"r1": {"case_id": "FC-01"}}}},
    ],
)
def test_d64_03_a_malformed_spec_is_refused_even_if_listed(change: dict[str, Any]) -> None:
    doc = spec_doc(**change)
    with pytest.raises(e6.BoundsError):
        e6.load_run_spec(doc, execution_sha="a" * 40, approved=frozenset({e6.spec_digest(doc)}))


# ---------------------------------------------------------------- D64-03 qualification


def _qualified(change: Any) -> dict[str, e6.Verdict]:
    doc, spec = _loaded()
    facts = good_facts(doc)
    change(facts)
    # W53: the out-of-VM record the PF-10 manifest digest is checked against
    return e6.judge_qualification(facts, spec, ledger=good_ledger())


def test_d64_03_facts_of_the_approved_run_qualify() -> None:
    verdicts = _qualified(lambda f: None)
    assert {k: v.result for k, v in verdicts.items()} == dict.fromkeys(verdicts, e6.PASS)


@pytest.mark.parametrize(
    ("change", "item"),
    [
        (lambda f: f["environment"].update(id="env-other"), "provenance"),
        (lambda f: f["environment"].update(config_digest="cfg-other"), "provenance"),
        (lambda f: f.update(collection_id="col-other"), "provenance"),
        (lambda f: f.update(run_id="run-other"), "provenance"),
        (lambda f: f["sources"].update(timing="src-elsewhere"), "sources"),
        (lambda f: f["timing"].update(load=0.9), "timing"),
        (lambda f: f["timing"].pop("load"), "timing"),
        (lambda f: f["items"]["PF-13"].update(approved_min_trials=3), "timing"),
        (lambda f: f["items"]["PF-13"].update(timing_trials=29), "PF-13"),
        (lambda f: f["uncertainty"].update(measured_ns=2_000_001), "uncertainty"),
        (lambda f: f.pop("uncertainty"), "uncertainty"),
    ],
)
def test_d64_03_separately_supplied_or_smaller_measurements_do_not_qualify(
    change: Any, item: str
) -> None:
    assert _qualified(change)[item].result != e6.PASS


def test_d64_03_j1_uses_the_approved_uncertainty_never_a_smaller_supplied_one() -> None:
    doc, spec = _loaded()
    facts = good_facts(doc)
    facts["uncertainty"]["measured_ns"] = 1  # smaller than approved: still the approved bound
    assert e6.approved_uncertainty_ns(spec, e6.judge_qualification(facts, spec)) == 2_000_000
    facts.pop("uncertainty")
    with pytest.raises(e6.BoundsError):
        e6.approved_uncertainty_ns(spec, e6.judge_qualification(facts, spec))


# ---------------------------------------------------------------- D64-03 execution identity


def _git(repo: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return done.stdout.strip()


def _repo(tmp_path: Path, *, digests: str = "") -> tuple[Path, str, str]:
    """A throwaway repository: E (code), then V (only the approval list)."""
    repo = tmp_path / "repo"
    (repo / "src" / "pkg").mkdir(parents=True)
    (repo / "tests" / "support").mkdir(parents=True)
    (repo / "src" / "pkg" / "code.py").write_text("X = 1\n")
    approval = repo / "tests" / "support" / "e6_approved_runs.py"
    approval.write_text("APPROVED_RUN_SPECS: frozenset[str] = frozenset()\n")
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "E")
    e_sha = _git(repo, "rev-parse", "HEAD")
    approval.write_text(f"APPROVED_RUN_SPECS: frozenset[str] = frozenset({{{digests}}})\n")
    (repo / "docs").mkdir()
    (repo / "docs" / "approval.md").write_text("approved\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "V")
    return repo, e_sha, _git(repo, "rev-parse", "HEAD")


def _anchor(v_sha: str, e_sha: str, digest: str = "ab" * 32) -> e6_identity.TrustAnchor:
    """D67 (D66-01): the synthetic stand-in for the trusted launcher's anchor."""
    return e6_identity.TrustAnchor(approval_commit=v_sha, execution_sha=e_sha, spec_digest=digest)


def _source_module(name: str, file: Path) -> types.ModuleType:
    module = types.ModuleType(name)
    module.__file__ = str(file)
    module.__loader__ = importlib.machinery.SourceFileLoader(name, str(file))
    return module


def _verify(
    repo: Path,
    anchor: e6_identity.TrustAnchor,
    modules: dict[str, types.ModuleType | None] | None = None,
) -> e6_identity.ExecutionIdentity:
    return e6_identity.verify_execution(
        repo, anchor, modules=modules or {}, path_entries=[], dont_write_bytecode=True
    )


def test_d64_03_e_and_v_verified_from_the_checkout(tmp_path: Path) -> None:
    digest = "ab" * 32
    repo, e_sha, v_sha = _repo(tmp_path, digests=f'"{digest}"')
    found = _verify(repo, _anchor(v_sha, e_sha))
    assert found.execution_sha == e_sha
    assert found.approval_commit == v_sha
    assert found.approved == frozenset({digest})


def test_d64_03_the_checkout_must_not_be_e_itself(tmp_path: Path) -> None:
    repo, e_sha, v_sha = _repo(tmp_path, digests=f'"{"ab" * 32}"')
    _git(repo, "checkout", "-q", e_sha)
    with pytest.raises(e6_identity.IdentityError, match="not the approval commit"):
        _verify(repo, _anchor(v_sha, e_sha))
    with pytest.raises(e6_identity.IdentityError, match="must not be the execution code"):
        _anchor(e_sha, e_sha)


def test_d64_03_code_changed_between_e_and_v_is_not_e(tmp_path: Path) -> None:
    repo, e_sha, _ = _repo(tmp_path, digests=f'"{"ab" * 32}"')
    (repo / "src" / "pkg" / "code.py").write_text("X = 2\n")
    _git(repo, "commit", "-q", "-am", "code after E")
    v_sha = _git(repo, "rev-parse", "HEAD")
    with pytest.raises(e6_identity.IdentityError, match="changed between E and V"):
        _verify(repo, _anchor(v_sha, e_sha))


@pytest.mark.parametrize("kind", ["modified", "untracked", "ignored"])
def test_d64_03_modified_or_stray_inputs_are_refused(tmp_path: Path, kind: str) -> None:
    repo, e_sha, v_sha = _repo(tmp_path, digests=f'"{"ab" * 32}"')
    if kind == "modified":
        (repo / "src" / "pkg" / "code.py").write_text("X = 3\n")
    elif kind == "untracked":
        (repo / "src" / "pkg" / "extra.py").write_text("Y = 1\n")
    else:
        (repo / ".gitignore").write_text("*.pth\n")
        _git(repo, "add", ".gitignore")
        _git(repo, "commit", "-q", "-m", "docs-like ignore")
        v_sha = _git(repo, "rev-parse", "HEAD")
        (repo / "src" / "hook.pth").write_text("import os\n")
    with pytest.raises(e6_identity.IdentityError):
        _verify(repo, _anchor(v_sha, e_sha))


def test_d64_03_a_module_from_elsewhere_is_refused(tmp_path: Path) -> None:
    repo, e_sha, v_sha = _repo(tmp_path, digests=f'"{"ab" * 32}"')
    outside = tmp_path / "elsewhere.py"
    outside.write_text("Z = 1\n")
    planted = _source_module("agent_core.planted", outside)
    with pytest.raises(e6_identity.IdentityError, match="not loaded from the approved code"):
        _verify(repo, _anchor(v_sha, e_sha), {"agent_core.planted": planted})
    inside = _source_module("agent_core.code", repo / "src" / "pkg" / "code.py")
    _verify(repo, _anchor(v_sha, e_sha), {"agent_core.code": inside})


def test_d64_03_an_environment_variable_is_not_an_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, e_sha, v_sha = _repo(tmp_path, digests=f'"{"ab" * 32}"')
    monkeypatch.setenv("AGENTCORE_E6_EXECUTION_SHA", v_sha)  # ignored: never read
    found = _verify(repo, _anchor(v_sha, e_sha))
    assert found.execution_sha == e_sha
    with pytest.raises(e6_identity.IdentityError):
        _verify(repo, _anchor(v_sha, "f" * 40))


@pytest.mark.parametrize(
    "text",
    [
        "APPROVED_RUN_SPECS: frozenset[str] = frozenset(load())\n",
        "APPROVED_RUN_SPECS: frozenset[str] = frozenset({'short'})\n",
        "APPROVED_RUN_SPECS = frozenset()\n",
        "import os\nAPPROVED_RUN_SPECS: frozenset[str] = frozenset({os.environ['X']})\n",
    ],
)
def test_d64_03_the_approval_list_is_read_as_literals_only(text: str) -> None:
    with pytest.raises(e6_identity.IdentityError):
        e6_identity.parse_approved(text)


def test_d64_03_the_repository_approves_nothing() -> None:
    root = Path(__file__).resolve().parents[2]
    text = (root / e6_identity.APPROVAL_FILE).read_text()
    assert e6_identity.parse_approved(text) == frozenset()


# ---------------------------------------------------------------- D64-04 one protected budget


class TimedClock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


class TimedAdapter:
    """A fake that spends fake time in each phase and records the deadlines
    it was given (the CALLER's side of the contract; no real enforcement)."""

    def __init__(self, clock: TimedClock, **spend: Any) -> None:
        self.clock, self.spend = clock, spend
        self.calls: list[tuple[str, float | None]] = []

    def _take(self, phase: str) -> None:
        self.clock.t += float(self.spend.get(phase, 0.0))

    def arm_emergency_stop(self, until: float) -> str:
        self.calls.append(("arm", until))
        self._take("arm")
        if self.spend.get("arm_fails"):
            raise TimeoutError("synthetic: the arm request timed out")
        return "tok"

    def apply_limits(self, bounds: e6.RunBounds, deadline: float) -> dict[str, int]:
        self.calls.append(("limits", deadline))
        self._take("limits")
        return {"max_processes": bounds.max_processes, "max_memory_bytes": bounds.max_memory_bytes}

    def execute(
        self, operation: str, payload: bytes, deadline: float, max_output_bytes: int
    ) -> bytes:
        self.calls.append((operation, deadline))
        self._take("execute")
        return b"x" * int(self.spend.get("output", 2))

    def cleanup(self, deadline: float) -> bool:
        self.calls.append(("cleanup", deadline))
        self._take("cleanup")
        return True

    def disarm_emergency_stop(self, token: str) -> bool:
        self.calls.append(("disarm", None))
        return True


TEN = e6._validate_bounds(
    {
        "case_id": "FC-01",
        "category": "fault_injection",
        "max_operations": 5,
        "max_processes": 64,
        "max_memory_bytes": 256 << 20,
        "max_input_bytes": 64,
        "max_output_bytes": 64,
        "max_duration_s": 10.0,
        "cleanup_reserve_s": 2.0,
    }
)


def _timed(spend: dict[str, Any], body: Any = None) -> tuple[TimedAdapter, Any]:
    clock = TimedClock()
    adapter = TimedAdapter(clock, **spend)
    raised: Any = None
    try:
        with e6.bounded_run(TEN, adapter, clock) as run:
            (body or (lambda r: r.call("work")))(run)
    except Exception as exc:  # noqa: BLE001 -- returned for the assertions
        raised = exc
    return adapter, raised


def test_d64_04_nine_seconds_of_preparation_leave_no_ten_second_execution() -> None:
    """The reported counterexample: protection armed for 10 s, preparation
    takes 9 s. Before D65 the work still got a 10 s timeout and the clean-up
    a separate 30 s. Now nothing that cannot fit is started."""
    adapter, raised = _timed({"limits": 9.0})
    assert isinstance(raised, e6.ContractViolationError)  # the limits overran their deadline
    names = [c[0] for c in adapter.calls]
    assert "work" not in names
    assert ("arm", 10.0) in adapter.calls
    assert ("limits", 8.0) in adapter.calls
    assert ("cleanup", 10.0) in adapter.calls  # inside the protected time, never +30 s
    assert names[-1] == "disarm"


def test_d64_04_the_work_gets_only_what_is_left() -> None:
    adapter, raised = _timed({"limits": 5.0})
    assert raised is None
    assert ("work", 8.0) in adapter.calls  # absolute: 3 s left, not a fresh 10 s


def test_d64_04_a_slow_arm_leaves_no_time_to_prepare() -> None:
    adapter, raised = _timed({"arm": 9.0})
    assert isinstance(raised, e6.BoundExceededError)
    assert [c[0] for c in adapter.calls] == ["arm", "cleanup", "disarm"]


def test_d64_04_work_that_cannot_fit_is_never_started() -> None:
    def two(run: e6.BoundedRun) -> None:
        run.call("first")
        run.call("second")

    adapter, raised = _timed({"execute": 8.5}, two)
    assert isinstance(raised, e6.ContractViolationError)  # the first returned late
    assert "second" not in [c[0] for c in adapter.calls]


def test_d64_04_more_output_than_allowed_is_a_contract_violation() -> None:
    adapter, raised = _timed({"output": 65})
    assert isinstance(raised, e6.ContractViolationError)
    assert [c[0] for c in adapter.calls][-1] == "disarm"  # still cleaned up


def test_d64_04_a_clean_up_past_the_protected_end_keeps_the_protection() -> None:
    adapter, raised = _timed({"cleanup": 3.0, "execute": 7.5})
    assert isinstance(raised, e6.CleanupIncompleteError)
    assert "disarm" not in [c[0] for c in adapter.calls]


def test_d64_04_an_arm_of_unknown_outcome_is_reported_as_unknown() -> None:
    adapter, raised = _timed({"arm_fails": True})
    assert isinstance(raised, e6.ProtectionStateUnknownError)
    assert [c[0] for c in adapter.calls] == ["arm", "cleanup"]  # never "disarmed" blindly


@pytest.mark.parametrize("reserve", [10.0, 0.0, -1.0, float("nan")])
def test_d64_04_the_reserve_must_leave_time_for_work(reserve: float) -> None:
    config = {**TEN.__dict__, "cleanup_reserve_s": reserve}
    with pytest.raises(e6.BoundsError):
        e6._validate_bounds(config)


# ---------------------------------------------------------------- D64-07 original evidence


def _case(case_id: str) -> cases.CaseDef:
    return next(c for c in cases.CASES if c.case_id == case_id)


def test_d64_07_removal_is_derived_from_a_verified_collection(tmp_path: Path) -> None:
    """Before D65 a supplied ``Verdict(PASS)`` stood for the removal
    evidence. Now only a diagnostic SOURCE is accepted, verified here."""
    spec, evidence, _ = harness.synthetic_run(tmp_path / "ds")
    events = e6.load_record(evidence.record_path, evidence.key, spec.manifest)
    stop = evidence.executions[0].receipt
    source = cases.DiagnosticSource(
        evidence.record_path,
        evidence.key,
        spec.manifest.record_id,
        spec.diag_scope,
        spec.run_id,
        spec.diag_required,
        # D125b-1 2: the source names its collection (the .diag's genesis id)
        collection_id=cases.diagnostic_collection_id(evidence.record_path),
    )

    def problem(x: cases.CaseExecution) -> str | None:
        return cases._evidence_problem("removal", [], x, events)

    unnamed = dataclasses.replace(source, collection_id="")
    assert (
        problem(cases.CaseExecution(spec.run_id, "FC-01", stop, "ATTACHED", diagnostic=unnamed))
        or ""
    ).startswith("no complete diagnostic collection")

    assert (
        problem(cases.CaseExecution(spec.run_id, "FC-01", stop, "ATTACHED", diagnostic=source))
        is None
    )
    none = cases.CaseExecution(spec.run_id, "FC-01", stop, "ATTACHED")
    assert (problem(none) or "").startswith("no removal evidence")
    other_run = dataclasses.replace(source, run_id="run-other")
    stale = cases.CaseExecution(spec.run_id, "FC-01", stop, "ATTACHED", diagnostic=other_run)
    assert (problem(stale) or "").startswith("no complete diagnostic collection")


def _window(**kw: Any) -> cases.TraceWindow:
    """D67 (D66-04): built by ``harness.stop_window``: systemd stops the
    workload after the old Supervisor ended (before D67: the harness)."""
    pid = kw.pop("pid", 100)
    who = kw.pop("who", None)
    w = harness.stop_window("systemd", pid=pid, who=who)
    return dataclasses.replace(w, **kw)


SV_EVENTS: list[dict[str, Any]] = [
    {"kind": "register", "receipt_id": "r", "invocation": "inv-1", "boot_id": "boot-a"},
    {"kind": "state", "receipt_id": "r", "state": "ATTACHED", "basis": {"invocation": "inv-2"}},
]


def _sv02(window: cases.TraceWindow) -> e6.Verdict:
    x = cases.CaseExecution("run-1", "SV-02", "r", "ATTACHED", traces=(window,))
    return cases.evaluate_case(_case("SV-02"), x, SV_EVENTS)


def test_d64_07_a_bound_complete_window_shows_the_stop_sender() -> None:
    assert _sv02(_window()).result == e6.PASS


@pytest.mark.parametrize(
    ("change", "result"),
    [
        ({"run_id": "run-old"}, e6.FAIL),  # stale: another run
        ({"receipt": "r-other"}, e6.FAIL),
        ({"boot_id": "boot-z"}, e6.FAIL),
        ({"pid": 999}, e6.UNCONFIRMED),  # a signal to a process outside the workload
        ({"who": {}}, e6.FAIL),  # the sender cannot be attributed: actor_unknown
    ],
)
def test_d64_07_stale_foreign_or_unattributed_signals_are_never_the_sender(
    change: dict[str, Any], result: str
) -> None:
    assert _sv02(_window(**change)).result == result


def test_d64_07_an_incomplete_window_is_no_stop_sender_evidence() -> None:
    w = _window()
    w.collector.stats[0] = CpuStats(2, 0, 0, 1)  # an entry never read
    assert _sv02(w).result == e6.UNCONFIRMED


def test_d64_07_a_member_moved_out_alive_never_ends_the_workload() -> None:
    c = TraceCollector(expected_cpus=frozenset({0}), max_events=10, window=(0, 100))
    c.add(TraceEvent(0, 5, 100, "cgroup:cgroup_attach_task", {"pid": 101, "dst_id": 99}))
    c.add(TraceEvent(0, 8, 100, "sched:sched_process_exit", {}))
    start = {(100, 0), (101, 0)}
    members, exits, moved, consistent = c.membership(7, start)
    assert moved == {(101, 0)}
    verdict = e6.termination_from_trace(
        window_complete=True,
        members_at_start=start,
        created=members,
        exits=exits,
        consistent=consistent,
        moved_out=moved,
    )
    assert verdict.result == e6.UNCONFIRMED


def test_d64_07_a_process_attached_in_is_a_member_that_must_end() -> None:
    c = TraceCollector(expected_cpus=frozenset({0}), max_events=10, window=(0, 100))
    c.add(TraceEvent(0, 5, 1, "cgroup:cgroup_attach_task", {"pid": 300, "dst_id": 7}))
    c.add(TraceEvent(0, 8, 100, "sched:sched_process_exit", {}))
    members, exits, moved, consistent = c.membership(7, {(100, 0)})
    assert (300, 5) in members
    verdict = e6.termination_from_trace(
        window_complete=True,
        members_at_start={(100, 0)},
        created=members,
        exits=exits,
        consistent=consistent,
        moved_out=moved,
    )
    assert verdict.result == e6.UNCONFIRMED  # the joined process never exited


def test_d64_07_probes_outside_the_unconfirmed_stop_do_not_count() -> None:
    events: list[dict[str, Any]] = [
        {"kind": "register", "receipt_id": "r", "target": "t", "invocation": "i"},
        {"kind": "state", "receipt_id": "r", "state": "KILL_REQUESTED", "basis": {}},
        {
            "kind": "state",
            "receipt_id": "r",
            "state": "KILLED",
            "basis": {"confirmation_basis": "same_cgroup_empty"},
        },
    ]
    before = cases.Probe("reserve", 1, "i", refused=True)  # before the stop
    after = cases.Probe("reserve", 3, "i", refused=False)  # after it was confirmed
    during = cases.Probe("reserve", 2, "i", refused=True)
    x = cases.CaseExecution("run-1", "FC-09", "r", "ATTACHED", probes=(before, after))
    assert cases.evaluate_case(_case("FC-09"), x, events).result == e6.UNCONFIRMED
    x = cases.CaseExecution("run-1", "FC-09", "r", "ATTACHED", probes=(before, after, during))
    assert cases.evaluate_case(_case("FC-09"), x, events).result == e6.PASS


# ---------------------------------------------------------------- D64-07 FC-08 integrated


def _fc08(tmp_path: Path) -> tuple[cases.CaseExecution, list[dict[str, Any]]]:
    """FC-08 in ONE synthetic execution: P1 runs through the real broker and
    an A1 supervisor over one FakeSandbox; the parent is removed before the
    start and the start report is lost (the target stays CONFIRMED); the
    owner stops P1. The supervisor's evidence and P1's journal are of the
    same attempt."""
    (tmp_path / "p1").mkdir()
    st, _ = sw.setup(tmp_path / "p1")
    fake = FakeSandbox()
    cg = dsw.ParentCgroups(fake)
    boot = Boot()
    ds = dsw.supervisor(tmp_path / "ds", cg, boot=boot, layout="a1-parent")
    broker = bw.make_broker(tmp_path / "p2", sandbox=fake, supervisor=ds)
    try:  # D78 (D77-02): P1's journal, the broker and the supervisor close on every path
        attempt = sw.consumed(st, program="hang")
        real_start = fake.start

        def start(receipt: Any, *a: Any, **k: Any) -> Any:
            cases.FakeFaultAdapter(cg, fake).apply("remove_parent", parent_name(receipt))
            return real_start(receipt, *a, **k)

        fake.start = start  # type: ignore[assignment]
        fake.pid_of = lambda receipt: None  # type: ignore[assignment,method-assign]
        with pytest.raises(SandboxUnavailableError):
            sw.run_with(st, broker, attempt, stopped=lambda: True)
        boot.ms += 120_000
        ds.tick()
        probed = harness.probe(ds, monitor=harness.monitored(ds))
        events = ds.record_entries()
        receipt = next(e["receipt_id"] for e in events if e.get("kind") == "register")
        x = cases.CaseExecution(
            "run-1",
            "FC-08",
            receipt,
            "CONFIRMED",
            probes=(probed,),
            kills=harness.kills_of(cg),
            p1=harness.p1_outcomes(st, [attempt.attempt_id]),
        )
        return x, events
    finally:
        broker.close()
        ds.close()
        st.close()


def test_d64_07_fc08_in_one_execution(tmp_path: Path) -> None:
    x, events = _fc08(tmp_path)
    register = next(e for e in events if e.get("kind") == "register")
    assert set(x.p1) == {register["attempt_id"]}  # the same attempt on both sides
    verdict = cases.evaluate_case(_case("FC-08"), x, events)
    assert verdict.result == e6.PASS, verdict


def test_d64_07_fc08_with_the_cost_released_fails(tmp_path: Path) -> None:
    x, events = _fc08(tmp_path)
    ((attempt, outcome),) = x.p1.items()
    released = dataclasses.replace(outcome, reservation_state="RELEASED")
    bad = dataclasses.replace(x, p1={attempt: released})
    assert cases.evaluate_case(_case("FC-08"), bad, events).result == e6.FAIL


# ---------------------------------------------------------------- D64-07 the entry point


def test_d64_07_the_whole_synthetic_run_is_accepted(tmp_path: Path) -> None:
    spec, evidence, _ = harness.synthetic_run(tmp_path / "ds")
    assert cases.accept_e6(spec, evidence).result == e6.PASS


def test_d64_07_a_changed_spec_is_refused(tmp_path: Path) -> None:
    spec, evidence, _ = harness.synthetic_run(tmp_path / "ds")
    object.__setattr__(spec, "traces_required", frozenset())
    verdict = cases.accept_e6(spec, evidence)
    assert verdict.result == e6.FAIL


def test_d64_07_facts_of_another_environment_fail(tmp_path: Path) -> None:
    spec, evidence, _ = harness.synthetic_run(tmp_path / "ds")
    facts = copy.deepcopy(dict(evidence.facts))
    facts["environment"]["id"] = "env-other"
    verdict = cases.accept_e6(spec, dataclasses.replace(evidence, facts=facts))
    assert verdict.result == e6.FAIL


def test_d64_07_a_deadline_case_approved_as_a_closure_fails(tmp_path: Path) -> None:
    """A mandatory J2 case cannot be reclassified as a closure to evade J2."""

    def as_closure(doc: dict[str, Any]) -> None:
        for entry in doc["manifest"]["receipts"].values():
            if entry["case_id"] == "J-01":
                entry["expect"] = "closure"

    spec, evidence, _ = harness.synthetic_run(tmp_path / "ds", change_doc=as_closure)
    verdict = cases.accept_e6(spec, evidence)
    assert verdict.result == e6.FAIL
    assert any("is not its case's deadline_stop" in r for r in verdict.reasons)


def test_d64_07_every_approved_case_must_be_executed(tmp_path: Path) -> None:
    spec, evidence, _ = harness.synthetic_run(tmp_path / "ds")
    partial = dataclasses.replace(evidence, executions=evidence.executions[:1])
    verdict = cases.accept_e6(spec, partial)
    assert verdict.result == e6.UNCONFIRMED
    assert any("C-01 was not executed" in r for r in verdict.reasons)


@pytest.mark.parametrize("change", ["other_run", "outside_spec"])
def test_d64_07_an_unbound_execution_fails(tmp_path: Path, change: str) -> None:
    spec, evidence, _ = harness.synthetic_run(tmp_path / "ds")
    first = evidence.executions[0]
    if change == "other_run":
        bad = dataclasses.replace(first, run_id="run-other")
    else:
        bad = dataclasses.replace(first, case_id="FC-01")
    swapped = dataclasses.replace(evidence, executions=(bad, *evidence.executions[1:]))
    assert cases.accept_e6(spec, swapped).result == e6.FAIL


def test_d64_07_an_incomplete_diagnostic_collection_is_not_accepted(tmp_path: Path) -> None:
    def more(doc: dict[str, Any]) -> None:
        doc["diag_required"].append(
            {"kind": "removal", "target": "r-none", "episode": "rcp-none", "site": "release"}
        )

    spec, evidence, _ = harness.synthetic_run(tmp_path / "ds", change_doc=more)
    verdict = cases.accept_e6(spec, evidence)
    assert verdict.result == e6.UNCONFIRMED
    assert any(r.startswith("diagnostic") for r in verdict.reasons)


def test_d64_07_a_missing_adapter_is_an_explicit_blocker() -> None:
    x = cases.CaseExecution("run-1", "SV-02", "r", "ATTACHED")
    verdict = cases.evaluate_case(_case("SV-02"), x, SV_EVENTS)
    assert verdict.result == e6.UNCONFIRMED
    assert any("needs the E-6 tracefs adapter" in r for r in verdict.reasons)
