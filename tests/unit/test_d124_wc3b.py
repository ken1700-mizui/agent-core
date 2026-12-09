"""D124 (W-C3b; W62 3.3 problem 1, 4.2, 5.3 J and F): the B side of W-C3.

- J (the P1 journal, the real replay, form (c)): the retained journal is the
  very image the authority confirmed the head on (D-3 plan A), and the image,
  the exported snapshot and the last final reading name one digest (J-1);
  P1 writing after its last final reading makes no bundle (J-2).
- F (T17-F7): the authority computes the export digest from the export
  directory itself (F-1); the owner's tool outside the VM
  (``tools/e6/offline_check.py``) believes nothing the VM computed (F-2 ..
  F-6) and, with W62 D-14, replays the export again.

Kinds (W62 5.1, D-12): every test here is "new" (red on B 27d9591; the red
run is in the D124 evidence). Synthetic only: FC-08 over fakes, temporary
directories, the C6 pipeline in this process.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
from pathlib import Path
from typing import Any

import pytest

from agent_core.adapters.sqlite_journal import SqliteJournal
from agent_core.adapters.system import OsRandomSource, SystemClock
from support import builders as b
from support import e6_artifacts as art
from support import e6_evidence as e6
from support import e6_launcher as lm
from support import e6_real_world as rw
from support import e6_replay as replay
from support import e6_trust as trust
from support import supervisor_world as dsw
from support.e6_export import canonical
from support.fakes import append_next

CLEAN = (e6.UNCONFIRMED, rw.SYNTHETIC)


def verdict(v: e6.Verdict) -> tuple[str, tuple[str, ...]]:
    return v.result, tuple(v.reasons)


def ops(w: Any, sealed: bool = False) -> list[dict[str, Any]]:
    return list(lm.verify_record(w.launcher.record.export(), rw.OWNER_KEY, sealed=sealed))


def offline() -> Any:
    from e6 import offline_check as oc  # tools/e6 (absent before D124: the tests fail)

    return oc


# ---------------------------------------------------------------- J (form (c))


def test_j_1_the_retained_journal_is_the_confirmed_image_and_accepted(tmp_path: Path) -> None:
    """J-1 (new; M-C3-12): over the real replay the retained P1 journal is
    the image of the confirmed head, byte for byte, its dump is the exported
    snapshot and the last final reading's; the formal acceptance passes C6
    (before D124: ``E6_C6_PROVENANCE``)."""
    w = rw.make_real_world(tmp_path)
    bundle = w.verify()
    kept = (Path(bundle.evidence_dir) / rw.JOURNAL).read_bytes()
    assert kept == w.image
    (snap,) = bundle.evidence.p1_snapshots
    finals = [o for o in bundle.evidence.observations
              if o.kind == "p1_outcome" and o.payload.get("final") is True]  # fmt: skip
    assert max(finals, key=lambda o: o.seq).payload["snapshot_digest"] == snap.digest
    assert verdict(w.formal(bundle)) == CLEAN


def _p1_writes_again(w: Any) -> None:
    """P1 writes one more event after its last final reading (and after the
    export): the journal the authority confirms is not the one read."""
    journal = SqliteJournal.open(
        Path(w.run.world.st.path), clock=SystemClock(), random=OsRandomSource()
    )
    try:
        append_next(journal, b.event_draft(owner_epoch=journal.owner_epoch))
    finally:
        journal.close()


def test_j_2_p1_writing_after_its_last_final_reading_makes_no_bundle(tmp_path: Path) -> None:
    """J-2 (new; M-C3-13): the confirmed image's dump is not the exported
    snapshot the final reading names: no bundle, nothing retained."""
    w = rw.make_real_world(tmp_path, before_confirm=_p1_writes_again)
    with pytest.raises(trust.TrustError, match="P1 wrote after its last final reading"):
        w.verify()
    assert list(w.root.iterdir()) == []
    assert ops(w)[-1]["op"] == "verify_refused"


def test_j_2_the_image_kept_is_never_the_replays_rebuild(tmp_path: Path) -> None:
    """J-1 (new): the replay's own rebuild of the snapshot has the same dump
    but other bytes than the confirmed image (W62 3.3) -- the reason the image
    replaces it."""
    w = rw.make_real_world(tmp_path)
    work = tmp_path / "rebuild"
    work.mkdir(mode=0o700)
    got = replay.replay_export(
        w.export, approved_spec_digest=w.spec.digest, execution_sha=w.spec.execution_sha,
        approval_commit=rw.V_SHA, expected_digest=w.claimed, key=dsw.DS_KEY,
        trust=w.launch.collector, workdir=work, preflight_ledger=w.run.ledger,
    )  # fmt: skip
    (snap,) = got.evidence.p1_snapshots
    assert Path(snap.path).read_bytes() != w.image
    bundle = w.verify()
    assert bundle.evidence.p1_snapshots[0].digest == snap.digest


# ---------------------------------------------------------------- F-1 (the authority computes)


def test_f_1_the_authority_computes_the_export_digest_from_the_directory(tmp_path: Path) -> None:
    """F-1 (new; M-C3-16): the retained digest is the one the authority
    computed from the export's bytes (here equal to the honest writer's
    claim); the ``retained`` row names it with the files and bytes read."""
    w = rw.make_real_world(tmp_path, retain=False)
    w.launcher.retain_export(w.launch, w.export)
    computed = art.compute_export_digest(w.export)
    assert computed.digest == w.claimed
    assert w.launcher.ledger.check(w.spec.run_id, computed.digest)
    (row,) = [r for r in ops(w) if r["op"] == "retained"]
    assert (row["export_digest"], row["export_files"], row["export_bytes"]) == (
        computed.digest, computed.files, computed.size,
    )  # fmt: skip


def test_f_1_a_digest_given_by_the_caller_is_refused(tmp_path: Path) -> None:
    """F-1 (new; M-C3-16): the caller's digest -- even the right one -- is
    never taken; the refusal is recorded and nothing is retained."""
    w = rw.make_real_world(tmp_path, retain=False)
    with pytest.raises(lm.LaunchRefusedError, match="never by a digest"):
        w.launcher.retain_export(w.launch, w.claimed)
    assert w.launcher.ledger.retained(w.spec.run_id) is None
    assert ops(w)[-1]["op"] == "retain_refused"


def _rewrite_claim(export: Path, claim: str) -> None:
    path = export / art.EXPORT
    doc = json.loads(path.read_bytes())
    doc["manifest"]["manifest_sha256"] = claim
    os.chmod(path, 0o600)
    path.write_bytes(json.dumps(doc, sort_keys=True).encode())


def test_f_1_a_writer_naming_another_digest_is_recorded_and_refused(tmp_path: Path) -> None:
    """F-1 (new): the writer names a digest that is not the bytes' -- both
    are recorded and the export is refused (nothing retained)."""
    w = rw.make_real_world(tmp_path, retain=False)
    _rewrite_claim(w.export, "e" * 64)
    computed = art.compute_export_digest(w.export).digest
    with pytest.raises(lm.LaunchRefusedError, match="the authority computed"):
        w.launcher.retain_export(w.launch, w.export)
    assert w.launcher.ledger.retained(w.spec.run_id) is None
    last = ops(w)[-1]
    assert last["op"] == "retain_refused"
    assert "e" * 64 in last["reason"]
    assert computed in last["reason"]


@pytest.mark.parametrize("change", ["byte", "extra", "missing", "link"])
def test_f_1_bytes_the_manifest_does_not_list_are_refused(tmp_path: Path, change: str) -> None:
    """F-1 (new): the manifest must list exactly the bytes read (a changed
    byte, a file outside it, a file missing, a link): refused."""
    w = rw.make_real_world(tmp_path, retain=False)
    target = w.export / art.REPORT
    if change == "byte":
        os.chmod(target, 0o600)
        data = bytearray(target.read_bytes())
        data[0] ^= 0x01
        target.write_bytes(bytes(data))
    elif change == "extra":
        (w.export / "unlisted.txt").write_bytes(b"x")
    elif change == "missing":
        target.unlink()
    else:
        target.unlink()
        target.symlink_to(w.export / art.FACTS)
    with pytest.raises(lm.LaunchRefusedError, match="the export cannot be read"):
        w.launcher.retain_export(w.launch, w.export)
    assert w.launcher.ledger.retained(w.spec.run_id) is None


def test_f_1_the_verified_row_names_the_bundle_body(tmp_path: Path) -> None:
    """W62 4.2 item 2 (new): the ``verified`` row carries the digest of the
    bundle's body beside its MAC."""
    w = rw.make_real_world(tmp_path)
    bundle = w.verify()
    (row,) = [r for r in ops(w) if r["op"] == "verified"]
    assert row["bundle_body_sha256"] == hashlib.sha256(bundle.body()).hexdigest()
    assert row["bundle_mac"] == bundle.mac


# ---------------------------------------------------------------- F-2 .. F-6 (outside the VM)


def _outputs(tmp: Path) -> tuple[Any, Any, bytes]:
    w = rw.make_real_world(tmp)
    bundle = w.verify()
    w.launcher.close()
    return w, bundle, w.launcher.record.export()


def _replay_check(w: Any) -> Any:
    return offline().ReplayCheck(replay.replay_export, dsw.DS_KEY, w.launch.collector, w.run.ledger)


def test_f_5_an_untampered_run_passes_the_check_outside_the_vm(tmp_path: Path) -> None:
    """F-5 (new): record, export and bundle agree; with W62 D-14 the replay
    run again outside the VM gives the bundle's evidence digest and verdict."""
    w, bundle, record = _outputs(tmp_path)
    oc = offline()
    session = w.launcher.record.session
    result = oc.offline_check(record, w.export, bundle.body(), rw.OWNER_KEY, session=session,
                              replay=_replay_check(w))  # fmt: skip
    assert result.problems == ()
    assert result.ok


def test_f_2_an_export_changed_after_it_was_retained_fails(tmp_path: Path) -> None:
    """F-2 (new; M-C3-17): one byte of the export changed after it left the
    VM (its manifest fixed up to match): the digest computed again is not the
    retained one."""
    w, bundle, record = _outputs(tmp_path)
    target = w.export / art.REPORT
    os.chmod(target, 0o600)
    data = bytearray(target.read_bytes())
    data[1] ^= 0x01
    target.write_bytes(bytes(data))
    path = w.export / art.EXPORT
    doc = json.loads(path.read_bytes())
    manifest = doc["manifest"]
    for entry in manifest["files"]:
        if entry["path"] == art.REPORT:
            entry["sha256"] = hashlib.sha256(bytes(data)).hexdigest()
    body = {k: v for k, v in manifest.items() if k != "manifest_sha256"}
    manifest["manifest_sha256"] = hashlib.sha256(canonical(body)).hexdigest()
    os.chmod(path, 0o600)
    path.write_bytes(json.dumps(doc, sort_keys=True).encode())
    result = offline().offline_check(record, w.export, bundle.body(), rw.OWNER_KEY)
    assert "the retained export digest is not the digest of the exported bytes" in result.problems
    assert not result.ok


@pytest.mark.parametrize("change", ["truncate", "reorder", "unseal"])
def test_f_3_a_cut_reordered_or_unsealed_record_fails(tmp_path: Path, change: str) -> None:
    """F-3 (new): the record cut short, two lines swapped, the close removed."""
    w, bundle, record = _outputs(tmp_path)
    lines = record.splitlines(keepends=True)
    if change == "truncate":
        record = b"".join(lines[:3])
    elif change == "reorder":
        lines[1], lines[2] = lines[2], lines[1]
        record = b"".join(lines)
    else:
        record = b"".join(lines[:-1])
    result = offline().offline_check(record, w.export, bundle.body(), rw.OWNER_KEY)
    assert len(result.problems) == 1
    assert result.problems[0].startswith("the record does not verify")


@pytest.mark.parametrize("field", ["evidence_digest", "export_digest", "replay"])
def test_f_4_a_changed_bundle_body_fails(tmp_path: Path, field: str) -> None:
    """F-4 (new; M-C3-18): one field of the body changed; its MAC rebuilt
    from the owner key is not the recorded one (the body's digest names no
    ``verified`` row either)."""
    w, bundle, record = _outputs(tmp_path)
    body = json.loads(bundle.body())
    body[field] = "0" * 64 if field != "replay" else ["PASS", ["changed"]]
    changed = json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
    result = offline().offline_check(record, w.export, changed, rw.OWNER_KEY)
    assert not result.ok
    assert "not exactly one verified (naming this body) row of the launch (0)" in result.problems


def test_f_4_a_body_with_a_forged_row_digest_fails_on_the_mac(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F-4 (new; M-C3-18): even when the ``verified`` row is matched to the
    body by its digest, the MAC is rebuilt and compared: a key other than
    the owner's gives another MAC."""
    w, bundle, record = _outputs(tmp_path)
    other = bytes(32)
    result = offline().offline_check(record, w.export, bundle.body(), other)
    assert not result.ok  # another owner key: the record does not verify either
    oc = offline()
    real = lm.derive_keys

    def wrong_bundle_key(owner: bytes) -> Any:
        keys = real(owner)
        return lm.DerivedKeys(keys.permit, keys.record, bytes(32), keys.head)

    monkeypatch.setattr(lm, "derive_keys", wrong_bundle_key)
    result = oc.offline_check(record, w.export, bundle.body(), rw.OWNER_KEY)
    monkeypatch.undo()
    assert result.problems == (
        "the bundle's MAC rebuilt from the owner key is not the recorded one",
    )


def test_f_6_the_tool_computes_the_export_digest_itself(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F-6 (new; M-C3-17): the tool reads the export's bytes itself (the
    computation is called on the exported directory) and believes no digest
    the VM computed: the export replaced by another run's export with a
    consistent manifest fails, though every recorded digest agrees."""
    _w, bundle, record = _outputs(tmp_path)
    other = rw.make_real_world(tmp_path / "other")
    seen: list[Path] = []
    real = art.compute_export_digest

    def spy(directory: Path, **kw: Any) -> Any:
        seen.append(Path(directory))
        return real(directory, **kw)

    monkeypatch.setattr(art, "compute_export_digest", spy)
    result = offline().offline_check(record, other.export, bundle.body(), rw.OWNER_KEY)
    assert seen == [other.export]
    assert "the retained export digest is not the digest of the exported bytes" in result.problems


def test_f_d14_a_replay_that_differs_from_the_bundle_fails(tmp_path: Path) -> None:
    """W62 D-14 (new): the replay run again outside the VM with another
    collector is refused; with a replay whose verdict differs, the verdicts
    are compared."""
    w, bundle, record = _outputs(tmp_path)
    oc = offline()
    from support.e6_harness import SYNTHETIC_TRUST

    wrong = oc.ReplayCheck(replay.replay_export, dsw.DS_KEY, SYNTHETIC_TRUST, w.run.ledger)
    result = oc.offline_check(record, w.export, bundle.body(), rw.OWNER_KEY, replay=wrong)
    assert result.problems == ("the collector given for the replay is not the launch's",)

    def other_verdict(*a: Any, **k: Any) -> Any:
        got = replay.replay_export(*a, **k)
        return dataclasses.replace(got, verdict=e6.Verdict(e6.FAIL, ("changed",)))

    changed = oc.ReplayCheck(other_verdict, dsw.DS_KEY, w.launch.collector, w.run.ledger)
    result = oc.offline_check(record, w.export, bundle.body(), rw.OWNER_KEY, replay=changed)
    assert result.problems == ("the replayed verdict is not the bundle's",)


# ---------------------------------------------------------------- S (forms (c), (d))


@pytest.mark.parametrize("form", ["c", "d"])
def test_s_1_the_use_performs_no_operation_on_evidence_files_real_replay(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, form: str
) -> None:
    """S-1 (W62 5.3) in the B forms: (c) the real replay of FC-08, (d) the
    coordinated run whose C-01 execution carries the run's diagnostic. Every
    file system audit event and stat-family call of the use stage, not
    filtered by path: none, but C5's ``:memory:`` (P1's journal is read by
    C5 from the lease's bytes)."""
    from support import e6_use_trace as tr

    w = rw.make_real_world(tmp_path, form=form)
    bundle = w.verify()
    if form == "d":
        # D125b (D125-1 1): (d) also runs the FC-01 fault case, whose
        # execution carries the diagnostic (C-01, FC-01, FC-08)
        assert [x.diagnostic is not None for x in bundle.evidence.executions] == [
            True,
            True,
            False,
        ]
    trace = tr.install(monkeypatch)
    v = w.formal(bundle)
    tr.stop()
    assert verdict(v) == CLEAN
    assert trace.entered("use") == 1, "the use stage was not traced"
    assert trace.evidence("use") == [], trace.counted("use")
    assert ("sqlite3.connect", ":memory:") in trace.ops("use")


@pytest.mark.parametrize("form", ["c", "d"])
def test_s_2_the_formal_acceptance_opens_by_descriptor_only_real_replay(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, form: str
) -> None:
    """S-2 (W62 5.3) in the B forms (c) and (d): the whole formal acceptance
    opens no path; it opens names relative to the held descriptor only at
    stage 3 (the lock), 5 and 12 (each retained file once), and checks the
    retained place once (D-10)."""
    from collections import Counter

    from support import e6_use_trace as tr

    w = rw.make_real_world(tmp_path, form=form)
    bundle = w.verify()
    trace = tr.install(monkeypatch)
    v = w.formal(bundle)
    tr.stop()
    assert verdict(v) == CLEAN
    ops_ = trace.evidence("formal")
    absolute = [(e, t) for e, t in ops_ if tr.kind(t) == "absolute"]
    assert absolute == [("os.lstat", bundle.evidence_dir)], absolute
    assert [t for _, t in ops_ if tr.kind(t) == "proc-fd"] == []
    opened = Counter(t for e, t in ops_ if e == "open" and tr.kind(t) == "descriptor-relative")
    lock = "deadline-supervisor.log.lock"
    files = sorted(set(bundle.retained) - {lock})
    assert opened == Counter({lock: 1, **{n: 2 for n in files}}), opened


def test_n1_7_form_d_a_lasting_change_of_the_diagnostic_is_found_before_the_release(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """N1-7 (W62 5.2) in form (d): the diagnostic the C-01 execution carries
    is changed while the lease is used; the use had the verified bytes and
    stage 12 finds the lasting change: FAIL (``E6_C6_POST_DIGEST``)."""
    import importlib

    d85a: Any = importlib.import_module("test_d85_a_use")
    w = rw.make_real_world(tmp_path, form="d")
    bundle = w.verify()
    name = "deadline-supervisor.log.diag"
    used: list[str] = []

    def around(use: Any, lease: Any) -> Any:
        used.append(lease.digest(name))
        out = use(lease)
        d85a._flip(Path(bundle.evidence_dir, name))
        return out

    d85a._wrap(monkeypatch, around)
    v = w.formal(bundle)
    assert verdict(v) == (e6.FAIL, (d85a._post(name),))
    assert used == [dict(bundle.retained)[name]]
