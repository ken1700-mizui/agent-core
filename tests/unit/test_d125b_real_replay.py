"""D125b (P128 #1, D125b-1 1) on B: the REAL replay (``support.e6_replay``)
and its fixed export decoder (``decode_export``).

The authority writes the run's values from ``decode_export`` (the export
alone, never the replay's result); the formal use judges the values it
rebuilds from the verified copy and only compares the real replay's
evidence with them. Forms (c) (FC-08) and (d) (the coordinated run with the
run's diagnostic), ``support.e6_real_world``.

Kinds (as D123): "new" fails on B a9a3dd7 and passes after; "held" passes
before and after. Synthetic only.
"""

from __future__ import annotations

import dataclasses
import tempfile
from pathlib import Path
from typing import Any

import pytest

from support import e6_evidence as e6
from support import e6_real_world as rw
from support import e6_replay as replay

FORMS = ["c", "d"]
NAME = "run-evidence.json"
MISMATCH = "the replay's evidence is not the verified evidence"
CLEAN = (e6.UNCONFIRMED, rw.SYNTHETIC)


def _verdict(v: e6.Verdict) -> tuple[str, tuple[str, ...]]:
    return v.result, tuple(v.reasons)


def _has(v: e6.Verdict, text: str) -> bool:
    return any(text in r for r in v.reasons)


def _timing_bad(ev: Any) -> Any:
    timing = dict(ev.facts["timing"])
    timing["load"] = 10**9
    return dataclasses.replace(ev, facts={**ev.facts, "timing": timing})


# the D125 1.1 table: the REAL replay's returned evidence changed, the bytes not
CHANGES: dict[str, Any] = {
    "facts.timing.load outside the approved range": _timing_bad,
    "facts.uncertainty removed": lambda ev: dataclasses.replace(
        ev, facts={k: v for k, v in ev.facts.items() if k != "uncertainty"}
    ),
    "executions removed": lambda ev: dataclasses.replace(ev, executions=()),
    # forms (c) and (d) have no trace windows (the A forms carry the table's
    # "traces removed" row); a case execution's state stands in its place
    "an execution's state changed": lambda ev: dataclasses.replace(
        ev,
        executions=(
            dataclasses.replace(ev.executions[0], state="released"),
            *ev.executions[1:],
        ),
    ),
    "preflight_ledger empty": lambda ev: dataclasses.replace(ev, preflight_ledger={}),
}


def _changed_replay(monkeypatch: pytest.MonkeyPatch, change: Any) -> None:
    real = replay.replay_export

    def changed(*a: Any, **k: Any) -> Any:
        got = real(*a, **k)
        if got.evidence is None:
            return got
        changed = change(got.evidence)
        assert changed != got.evidence, "the change changes nothing"
        return dataclasses.replace(got, evidence=changed)

    monkeypatch.setattr(replay, "replay_export", changed)


@pytest.mark.parametrize("form", FORMS)
def test_r_1_control_the_real_replay_ends_clean(tmp_path: Path, form: str) -> None:
    """R-1 (held): the real replay, nothing changed: the clean end."""
    w = rw.make_real_world(tmp_path, form=form)
    assert _verdict(w.formal(w.verify())) == CLEAN


@pytest.mark.parametrize("change", list(CHANGES), ids=list(CHANGES))
@pytest.mark.parametrize("form", FORMS)
def test_r_2_the_real_replays_value_alone_never_decides(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, form: str, change: str
) -> None:
    """R-2 (new): the real replay's returned evidence changed (the export
    and the retained bytes unchanged): FAIL, the replay is not the verified
    evidence (before D125b the changed values were judged)."""
    w = rw.make_real_world(tmp_path, form=form)
    _changed_replay(monkeypatch, CHANGES[change])
    v = w.formal(w.verify())
    assert v.result == e6.FAIL, v
    assert _has(v, MISMATCH), v


@pytest.mark.parametrize("form", FORMS)
def test_r_3_the_decoder_gives_the_replays_values_and_leaves_no_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, form: str
) -> None:
    """R-3 (new): ``decode_export`` gives the values the real replay
    reconstructs (no difference, the same key), reads the export only and
    leaves no file behind (its scratch place is empty afterwards)."""
    from support import e6_run_evidence as rev

    w = rw.make_real_world(tmp_path, form=form)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    decoded: list[Any] = []
    real = replay.decode_export

    def spy(*a: Any, **k: Any) -> Any:
        got = real(*a, **k)
        decoded.append((got, k["key"]))
        return got

    monkeypatch.setattr(replay, "decode_export", spy)
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    before = sorted(p.relative_to(w.export) for p in w.export.rglob("*"))
    bundle = w.verify()
    ((got, key),) = decoded
    assert rev.differences(got, bundle.evidence, key=key) == ()
    assert sorted(p.relative_to(w.export) for p in w.export.rglob("*")) == before
    assert list(scratch.iterdir()) == []


@pytest.mark.parametrize("form", FORMS)
def test_r_4_the_run_values_are_retained_without_paths(tmp_path: Path, form: str) -> None:
    """R-4 (new): ``run-evidence.json`` is retained (read-only) and holds
    no path of the run, the export or the retained directory."""
    w = rw.make_real_world(tmp_path, form=form)
    bundle = w.verify()
    assert NAME in bundle.retained
    path = Path(bundle.evidence_dir) / NAME
    assert path.stat().st_mode & 0o777 == 0o400
    text = path.read_text()
    for place in (str(tmp_path), bundle.evidence_dir, str(w.export)):
        assert place not in text


def test_r_5_the_decoder_refuses_an_export_that_is_not_intact(tmp_path: Path) -> None:
    """R-5 (new): the decoder checks the export as the replay does: an export
    whose report was changed after retention is refused (no values)."""
    w = rw.make_real_world(tmp_path, form="c")
    bundle_kw: dict[str, Any] = {}
    real = replay.replay_export

    def keep(*a: Any, **k: Any) -> Any:
        bundle_kw.update(k)
        return real(*a, **k)

    replay_mp = pytest.MonkeyPatch()
    replay_mp.setattr(replay, "replay_export", keep)
    try:
        w.verify()
    finally:
        replay_mp.undo()
    given = {k: v for k, v in bundle_kw.items() if k != "workdir"}
    ok = replay.decode_export(w.export, **given)
    assert ok.facts
    report = next(p for p in w.export.rglob("report.json"))
    report.chmod(0o600)
    report.write_bytes(report.read_bytes() + b" ")
    with pytest.raises(replay.ReplayError):
        replay.decode_export(w.export, **given)
