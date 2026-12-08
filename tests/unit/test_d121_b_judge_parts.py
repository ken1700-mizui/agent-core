"""D121 (W61 2.7 and 5, W62 6.1.3 problem 3, D-13; D117 9 judgment 2): B's
parts aligned with the W-C6 judge (W53-W60).

- The run is judged with the out-of-VM operator's preflight record
  (``run_e6(preflight_ledger=...)``), handed in apart from the facts; the
  export carries only its fingerprint (``linkage.json``); the replay takes
  the record as its own input from the AUTHORITY (never from the export)
  and refuses one whose fingerprint is not the one the run named.
- FC-08's real replay reaches the use stage of formal acceptance (W62
  measurement (c): ``_accept`` with ``formal=True``), and stops before it
  when the authority holds no matching record.
- The trace windows are read with the print formats PF-01 saved, in the
  collection and in the replay (``e6_tracefs.formats_of``).

On the frozen tree (B 433b323) with the judge alone (B 0c4ade6): ``run_e6``
takes no ``preflight_ledger`` (TypeError), the linkage has no fingerprint,
``replay_export`` takes no ``preflight_ledger``, ``formats_of`` does not
exist and ``SyntheticLauncher`` keeps no preflight record.
"""

from __future__ import annotations

import importlib
import json
from pathlib import Path
from typing import Any

import pytest

from support import e6_artifacts as art
from support import e6_cases as cases
from support import e6_evidence as e6
from support import e6_replay as replay
from support import e6_tracefs as tf
from support import e6_trust as trust

m67 = importlib.import_module("test_d67_b_export")
m76 = importlib.import_module("test_d76_b_corrections")
fk, dsw, run_e6, SYNTHETIC_TRUST = m67.fk, m67.dsw, m67.run_e6, m67.SYNTHETIC_TRUST
f08 = m76.f08

PF10 = "qualification PF-10: no out-of-VM record of the manifest digest"
PF11 = "qualification PF-11: no out-of-VM record of the procedure digests"


def _run(c: Any, **kw: Any) -> Any:
    args: dict[str, Any] = {"preflight_ledger": c.ledger, **kw}
    return run_e6(
        c.spec, c.plan, adapters=c.adapters, record_path=c.world.path, key=dsw.DS_KEY,
        facts=c.facts, clock=c.clock, finish=c.finish, trust=SYNTHETIC_TRUST, **args,
    )  # fmt: skip


# ---------------------------------------------------------------- the run


def test_the_run_is_judged_with_the_out_of_vm_record(tmp_path: Path) -> None:
    c = fk.coordinated_run(tmp_path / "ds")
    report = _run(c)
    assert report.verdict == e6.PASS, report.as_dict()
    assert report.evidence.preflight_ledger == c.ledger
    assert "preflight_ledger" not in json.dumps(c.facts)  # never part of the facts


@pytest.mark.parametrize("given", [None, {}])
def test_without_the_record_pf10_and_pf11_are_unconfirmed(tmp_path: Path, given: Any) -> None:
    c = fk.coordinated_run(tmp_path / "ds")
    report = _run(c, preflight_ledger=given)
    assert report.verdict == e6.UNCONFIRMED
    assert report.acceptance is not None
    assert report.acceptance.reasons == (PF10, PF11)


@pytest.mark.parametrize(
    ("change", "why"),
    [
        (lambda r: r["PF-10"].update(manifest_sha256="0" * 64),
         "PF-10: the manifest digest differs from the out-of-VM record"),
        (lambda r: r["PF-11"]["procedure_sha256"].update(stop_test="0" * 64),
         "PF-11: a procedure differs from the out-of-VM record"),
    ],
)  # fmt: skip
def test_a_record_that_differs_from_the_facts_fails(tmp_path: Path, change: Any, why: str) -> None:
    c = fk.coordinated_run(tmp_path / "ds")
    record = json.loads(json.dumps(c.ledger))
    change(record)
    report = _run(c, preflight_ledger=record)
    assert report.verdict == e6.FAIL
    assert report.acceptance is not None
    assert any(why in r for r in report.acceptance.reasons), report.acceptance.reasons


def test_the_record_handed_in_is_copied(tmp_path: Path) -> None:
    c = fk.coordinated_run(tmp_path / "ds")
    record = json.loads(json.dumps(c.ledger))
    report = _run(c, preflight_ledger=record)
    record["PF-10"]["manifest_sha256"] = "0" * 64  # the caller's later change
    assert report.evidence.preflight_ledger == c.ledger


# ---------------------------------------------------------------- export and replay


def _exported(tmp_path: Path, **kw: Any) -> tuple[Any, Any, Path, str]:
    c = fk.coordinated_run(tmp_path / "ds")
    report = _run(c, **kw)
    out = tmp_path / "out"
    result = _export(c, report, out)
    assert result.status == "complete", result.problems
    assert result.manifest is not None
    return c, report, out, str(result.manifest["manifest_sha256"])


def _export(c: Any, report: Any, out: Path) -> Any:
    return art.export_run(
        c.spec, report, record_path=c.world.path, facts=c.facts, directory=out,
        execution_sha=c.spec.execution_sha, approval_commit=m67.V_SHA,
        clock_relations=fk.CLOCK_RELATIONS,
    )  # fmt: skip


def _replay(c: Any, out: Path, digest: str, **kw: Any) -> Any:
    return replay.replay_export(
        out, approved_spec_digest=c.spec.digest, execution_sha=c.spec.execution_sha,
        approval_commit=m67.V_SHA, expected_digest=digest, key=dsw.DS_KEY,
        trust=SYNTHETIC_TRUST, **kw,
    )  # fmt: skip


def test_the_export_carries_only_the_fingerprint(tmp_path: Path) -> None:
    c, _, out, _ = _exported(tmp_path)
    linkage = json.loads((out / art.LINKAGE).read_text())
    assert linkage["preflight_ledger_sha256"] == trust.preflight_fingerprint(c.ledger)
    names = {p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()}
    assert names == {a.name for a in art.inventory(c.spec)} | {art.EXPORT}  # no record file
    records = [c.ledger, c.ledger["PF-10"], c.ledger["PF-11"]]
    for path in out.rglob("*.json"):
        assert not _holds(json.loads(path.read_text()), records), path


def _holds(doc: Any, records: list[Any]) -> bool:
    """Whether ``doc`` holds one of the record's own mappings, or a
    ``preflight_ledger`` key, anywhere."""
    if isinstance(doc, dict):
        if doc in records or "preflight_ledger" in doc:
            return True
        return any(_holds(v, records) for v in doc.values())
    if isinstance(doc, list):
        return any(_holds(v, records) for v in doc)
    return False


def test_a_run_without_a_record_names_the_empty_record(tmp_path: Path) -> None:
    _, _, out, _ = _exported(tmp_path, preflight_ledger=None)
    linkage = json.loads((out / art.LINKAGE).read_text())
    assert linkage["preflight_ledger_sha256"] == trust.preflight_fingerprint({})


def test_the_replay_uses_the_record_the_authority_hands_in(tmp_path: Path) -> None:
    c, _, out, digest = _exported(tmp_path)
    found = _replay(c, out, digest, preflight_ledger=c.ledger)
    assert found.verdict is not None
    assert found.verdict.result == e6.PASS, found.verdict.reasons
    assert found.problems == ()


def test_the_replay_copies_the_record_handed_in(tmp_path: Path) -> None:
    """The replay keeps its own copy of the out-of-VM record: a later
    change of the caller's (nested) record is not seen in its evidence."""
    c, _, out, digest = _exported(tmp_path)
    record = json.loads(json.dumps(c.ledger))
    work = tmp_path / "work"
    work.mkdir(mode=0o700)
    found = _replay(c, out, digest, preflight_ledger=record, workdir=work)
    assert found.evidence is not None
    record["PF-10"]["manifest_sha256"] = "0" * 64  # the caller's later change
    assert found.evidence.preflight_ledger == c.ledger


@pytest.mark.parametrize(
    ("given", "why"),
    [
        (None, "is not the one the run named"),
        ({}, "is not the one the run named"),
        ({"PF-10": {"manifest_sha256": "0" * 64}}, "is not the one the run named"),
        (["PF-10"], "is not a mapping"),
        ({"PF-10": {"x": float("nan")}}, "not replayed"),
    ],
)
def test_a_record_that_is_not_the_runs_is_not_replayed(
    tmp_path: Path, given: Any, why: str
) -> None:
    c, _, out, digest = _exported(tmp_path)
    found = _replay(c, out, digest, preflight_ledger=given)
    assert found.verdict is None
    assert found.evidence is None
    assert any(why in p for p in found.problems), found.problems


def test_without_a_record_on_either_side_the_replay_is_unconfirmed(tmp_path: Path) -> None:
    c, report, out, digest = _exported(tmp_path, preflight_ledger=None)
    assert report.verdict == e6.UNCONFIRMED
    found = _replay(c, out, digest)
    assert found.verdict is not None
    assert found.verdict.result == e6.UNCONFIRMED
    assert PF10 in found.verdict.reasons
    assert PF11 in found.verdict.reasons


# ---------------------------------------------------------------- FC-08: W62 (c)


def _authority(tmp_path: Path, run: Any, digest: str) -> dict[str, Any]:
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    data = trust.runspec_input(run.spec)
    (inputs / trust.RUNSPEC_INPUT).write_bytes(data)
    (inputs / trust.RUNSPEC_INPUT).chmod(0o444)
    root = tmp_path / "authority"
    root.mkdir(mode=0o700)
    launcher = trust.SyntheticLauncher(m76.ANCHOR, record_key=dsw.DS_KEY, evidence_root=root)
    grant = launcher.grant(
        m76.TrustAnchor(m76.V_SHA, run.spec.execution_sha, run.spec.digest), SYNTHETIC_TRUST,
        {trust.RUNSPEC_INPUT: data},
    )  # fmt: skip
    launcher.ledger.retain(run.spec.run_id, digest)
    return {"launcher": launcher, "grant": grant, "inputs": inputs}


def _accepted_uses(monkeypatch: pytest.MonkeyPatch) -> list[tuple[bool, str]]:
    calls: list[tuple[bool, str]] = []
    real = cases._accept  # what e6_trust imported

    def counted(spec: Any, evidence: Any, collector: Any, *, formal: bool) -> Any:
        verdict = real(spec, evidence, collector, formal=formal)
        calls.append((formal, verdict.result))
        return verdict

    monkeypatch.setattr(trust, "_accept", counted)
    return calls


def test_fc08_real_replay_reaches_the_use_stage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W62 measurement (c): the formal acceptance of FC-08's real replay is
    no longer stopped at stage e (the replay's verdict): it uses the
    verified evidence (``_accept``, formal) and that use is PASS."""
    run = f08.fc08_run(tmp_path / "run", standalone=True)
    report = m76._run(run)
    assert report.verdict == e6.PASS, report.as_dict()
    digest = m76._export(run, report, tmp_path / "export")
    a = _authority(tmp_path, run, digest)
    a["launcher"].preflight.record(run.spec.run_id, run.ledger)
    bundle = a["launcher"].verify_run(
        a["grant"], run_id=run.spec.run_id, input_root=a["inputs"], export_dir=tmp_path / "export"
    )
    assert bundle.replay.result == e6.PASS, bundle.replay.reasons
    assert bundle.evidence.preflight_ledger == run.ledger
    uses = _accepted_uses(monkeypatch)
    verdict = trust.formal_acceptance(
        run.spec, bundle, anchor=m76.ANCHOR, collector=SYNTHETIC_TRUST,
        ledger=a["launcher"].ledger,
    )  # fmt: skip
    assert uses == [(True, e6.PASS)]
    # the synthetic anchor never qualifies: the stage after the use
    assert verdict.result == e6.UNCONFIRMED
    assert verdict.reasons == ("synthetic provenance never qualifies",)
    assert a["launcher"].release(bundle)
    a["launcher"].close()


def test_fc08_without_the_authoritys_record_never_reaches_the_use(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = f08.fc08_run(tmp_path / "run", standalone=True)
    report = m76._run(run)
    digest = m76._export(run, report, tmp_path / "export")
    a = _authority(tmp_path, run, digest)
    uses = _accepted_uses(monkeypatch)
    with pytest.raises(trust.TrustError, match="did not reconstruct the run"):
        a["launcher"].verify_run(
            a["grant"], run_id=run.spec.run_id, input_root=a["inputs"],
            export_dir=tmp_path / "export",
        )  # fmt: skip
    assert uses == []
    a["launcher"].close()


def test_fc08_judged_without_any_record_stops_at_the_replay_stage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Neither the run nor the authority holds a record: the replay is
    complete but UNCONFIRMED (PF-10, PF-11), and formal acceptance stops at
    stage e without using the evidence (W62's JB state)."""
    run = f08.fc08_run(tmp_path / "run", standalone=True)
    report = m76._run(run, preflight_ledger=None)
    assert report.verdict == e6.UNCONFIRMED
    digest = m76._export(run, report, tmp_path / "export")
    a = _authority(tmp_path, run, digest)
    bundle = a["launcher"].verify_run(
        a["grant"], run_id=run.spec.run_id, input_root=a["inputs"], export_dir=tmp_path / "export"
    )
    uses = _accepted_uses(monkeypatch)
    verdict = trust.formal_acceptance(
        run.spec, bundle, anchor=m76.ANCHOR, collector=SYNTHETIC_TRUST,
        ledger=a["launcher"].ledger,
    )  # fmt: skip
    assert uses == []
    assert verdict.result == e6.UNCONFIRMED
    assert verdict.reasons[0] == "the independent replay is not complete"
    assert PF10 in verdict.reasons
    assert PF11 in verdict.reasons
    assert a["launcher"].release(bundle)
    a["launcher"].close()


# ---------------------------------------------------------------- PF formats


def test_formats_of_reads_what_pf01_saved() -> None:
    """D122 (D122-1 decision 1): a run whose PF-01 saved no formats gets none
    (UNCONFIRMED); before D122 the expectation here was ``DEFAULT_FORMATS``
    for the three facts without formats."""
    saved = {"sched:sched_process_exit": "comm=%s pid=%d prio=%d"}
    assert tf.formats_of({"items": {"PF-01": {"formats": saved}}}) == saved
    assert tf.formats_of({"items": {"PF-01": {"release": "6.8"}}}) == {}
    assert tf.formats_of({"items": {}}) == {}
    assert tf.formats_of({}) == {}
    for bad in (["x"], {"e": 1}, {1: "x"}, None, "comm=%s"):
        assert tf.formats_of({"items": {"PF-01": {"formats": bad}}}) == {}
    # D124 (P126 LOW #1): a copy -- the saved facts are never changed
    # through it. The facts hold their own mapping and are read back
    # directly (before D124 the check read them through ``formats_of``
    # again, so a returned original emptied by ``clear`` still compared
    # equal to the emptied ``saved``: the P126 mutant Y1 survived).
    facts = {"items": {"PF-01": {"formats": dict(saved)}}}
    copy = tf.formats_of(facts)
    assert copy is not facts["items"]["PF-01"]["formats"]
    copy.clear()
    assert facts["items"]["PF-01"]["formats"] == saved


@pytest.mark.parametrize(
    ("formats", "why"),
    [
        ({}, "no usable print format (no print format)"),
        ({**tf.DEFAULT_FORMATS, "signal:signal_generate": "sig=%d"},
         "no usable print format (no numeric pid (for pid))"),
    ],
)  # fmt: skip
def test_the_collection_reads_with_the_saved_formats(
    tmp_path: Path, formats: dict[str, str], why: str
) -> None:
    c = fk.coordinated_run(tmp_path / "ds", sv03=True)
    c.facts["items"]["PF-01"]["formats"] = formats
    report = _run(c)
    assert report.verdict == e6.FAIL
    (sv,) = [o for o in report.outcomes if o.case_id == "SV-03"]
    assert any(why in r for r in sv.reasons), sv.reasons


def test_saved_formats_equal_to_the_defaults_read_as_before(tmp_path: Path) -> None:
    c = fk.coordinated_run(tmp_path / "ds", sv03=True)
    c.facts["items"]["PF-01"]["formats"] = dict(tf.DEFAULT_FORMATS)
    report = _run(c)
    assert report.verdict == e6.PASS, report.as_dict()


def test_the_replay_reads_with_the_exported_formats(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # the defaults and one more event no window holds: read as before, and
    # told apart from the defaults (a replay that read with them is seen)
    saved = {**tf.DEFAULT_FORMATS, "sched:sched_wakeup": "comm=%s pid=%d"}
    c = fk.coordinated_run(tmp_path / "ds", sv03=True)
    c.facts["items"]["PF-01"]["formats"] = saved
    report = _run(c)
    assert report.verdict == e6.PASS, report.as_dict()
    out = tmp_path / "out"
    result = _export(c, report, out)
    assert result.manifest is not None
    seen: list[Any] = []
    real = tf.parse_raw  # what e6_replay imported

    def recorded(*args: Any, **kw: Any) -> Any:
        seen.append(kw.get("formats"))
        return real(*args, **kw)

    monkeypatch.setattr(replay, "parse_raw", recorded)
    found = _replay(c, out, str(result.manifest["manifest_sha256"]), preflight_ledger=c.ledger)
    assert found.verdict is not None
    assert found.verdict.result == e6.PASS, found.verdict.reasons
    assert seen == [saved]
