"""D121 (W62 D-13, W49 6.1.3 problem 3): the out-of-VM operator's preflight
record (W53, ``RunEvidence.preflight_ledger``) is kept by the AUTHORITY and
handed to the independent replay as its own input; the subject never
writes it and the export carries only its fingerprint (B's replay checks
that). On the frozen tree (A 51b5fa9) ``SyntheticLauncher`` has no
``preflight`` store, ``preflight_fingerprint`` does not exist, the replay
is called without ``preflight_ledger`` and the trusted launcher has no
``record_preflight``: every test here fails.
"""

from __future__ import annotations

import dataclasses
import importlib
import json
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from support import e6_trust as trust

m76 = importlib.import_module("test_d76_a_shared")
m114 = importlib.import_module("test_d114_launcher")
stub_replay, authority, _verify = m76.stub_replay, m76.authority, m76._verify
lm, w, OWNER_KEY = m114.lm, m114.w, m114.OWNER_KEY

LEDGER = {
    "PF-10": {"manifest_sha256": "1" * 64},
    "PF-11": {"procedure_sha256": {"destruction": "a" * 64, "stop_test": "b" * 64,
                                   "vm_lifetime": "c" * 64}},
}  # fmt: skip


def _canonical_sha(doc: Any) -> str:
    import hashlib

    return hashlib.sha256(
        json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def test_a_record_is_kept_once_as_a_copy_and_returned_as_a_fresh_copy() -> None:
    store = trust.PreflightRecords()
    assert store.recorded("run-1") is None
    given = json.loads(json.dumps(LEDGER))
    fingerprint = store.record("run-1", given)
    assert fingerprint == trust.preflight_fingerprint(LEDGER) == _canonical_sha(LEDGER)
    given["PF-10"]["manifest_sha256"] = "2" * 64  # the caller's later change
    first = store.recorded("run-1")
    assert first == LEDGER
    assert first is not None
    first["PF-10"]["manifest_sha256"] = "3" * 64  # a reader's change
    assert store.recorded("run-1") == LEDGER
    with pytest.raises(trust.TrustError, match="already kept"):
        store.record("run-1", LEDGER)
    assert store.recorded("run-1") == LEDGER
    assert store.recorded("run-2") is None


@pytest.mark.parametrize(
    ("run_id", "ledger", "why"),
    [
        ("", LEDGER, "named run"),
        ("run-1", [("PF-10", {})], "named run"),
        ("run-1", {"PF-10": {"x": float("nan")}}, "not JSON"),
        ("run-1", {"PF-10": {"x": object()}}, "not JSON"),
    ],
)
def test_a_record_that_is_not_a_json_object_of_a_named_run_is_refused(
    run_id: str, ledger: Any, why: str
) -> None:
    store = trust.PreflightRecords()
    with pytest.raises(trust.TrustError, match=why):
        store.record(run_id, ledger)
    assert store.recorded(run_id) is None


def test_the_fingerprint_follows_the_content_not_the_order() -> None:
    reordered = {"PF-11": LEDGER["PF-11"], "PF-10": LEDGER["PF-10"]}
    assert trust.preflight_fingerprint(reordered) == trust.preflight_fingerprint(LEDGER)
    changed = {**LEDGER, "PF-10": {"manifest_sha256": "2" * 64}}
    assert trust.preflight_fingerprint(changed) != trust.preflight_fingerprint(LEDGER)


def test_the_authority_hands_its_record_to_the_replay(
    authority: dict[str, Any], stub_replay: dict[str, Any]
) -> None:
    authority["launcher"].preflight.record(authority["spec"].run_id, LEDGER)
    bundle = _verify(authority)
    assert stub_replay["preflight_ledger"] == LEDGER
    assert authority["launcher"].release(bundle)


def test_without_a_record_the_replay_gets_an_empty_one(
    authority: dict[str, Any], stub_replay: dict[str, Any]
) -> None:
    """Nothing kept: the replay is still given its own (empty) input, so
    PF-10 and PF-11 stay UNCONFIRMED there; never taken from the export."""
    bundle = _verify(authority)
    assert stub_replay["preflight_ledger"] == {}
    assert authority["launcher"].release(bundle)


def test_a_record_of_another_run_is_not_handed_over(
    authority: dict[str, Any], stub_replay: dict[str, Any]
) -> None:
    authority["launcher"].preflight.record("run-other", LEDGER)
    bundle = _verify(authority)
    assert stub_replay["preflight_ledger"] == {}
    assert authority["launcher"].release(bundle)


def test_the_replay_cannot_change_the_kept_record(
    authority: dict[str, Any], stub_replay: dict[str, Any]
) -> None:
    run_id = authority["spec"].run_id
    authority["launcher"].preflight.record(run_id, LEDGER)
    bundle = _verify(authority)
    stub_replay["preflight_ledger"]["PF-10"]["manifest_sha256"] = "9" * 64
    assert authority["launcher"].preflight.recorded(run_id) == LEDGER
    assert authority["launcher"].release(bundle)


def test_the_trusted_launcher_keeps_the_record_once_and_records_it(w: Any, lm: ModuleType) -> None:
    launch = w.launcher.launch(w.permit, w.inputs)
    w.launcher.record_preflight(launch, LEDGER)
    assert w.launcher._authority.preflight.recorded(w.spec.run_id) == LEDGER
    with pytest.raises(lm.LaunchRefusedError, match="already kept"):
        w.launcher.record_preflight(launch, LEDGER)
    foreign = dataclasses.replace(launch)
    with pytest.raises(lm.LaunchRefusedError, match="not a launch of this launcher"):
        w.launcher.record_preflight(foreign, LEDGER)
    with pytest.raises(lm.LaunchRefusedError, match="not JSON"):
        w.launcher.record_preflight(w.launcher.launch(m114._permit(w, launch_id="launch-2"),
                                                      w.inputs), {"x": float("inf")})  # fmt: skip
    w.launcher.close()
    entries = lm.verify_record(w.launcher.record.export(), OWNER_KEY)
    ops = [e["op"] for e in entries]
    assert ops == ["open", "launched", "preflight_recorded", "preflight_refused",
                   "preflight_refused", "launched", "preflight_refused", "close"]  # fmt: skip
    recorded = entries[2]
    assert recorded["run_id"] == w.spec.run_id
    assert recorded["launch_id"] == launch.launch_id
    assert recorded["preflight_sha256"] == trust.preflight_fingerprint(LEDGER)
    assert "manifest_sha256" not in json.dumps(entries)  # only the fingerprint


def test_a_closed_launcher_keeps_no_record(w: Any, lm: ModuleType, tmp_path: Path) -> None:
    launch = w.launcher.launch(w.permit, w.inputs)
    w.launcher.close()
    with pytest.raises(lm.LaunchRefusedError, match="closed"):
        w.launcher.record_preflight(launch, LEDGER)
    assert w.launcher._authority.preflight.recorded(w.spec.run_id) is None
