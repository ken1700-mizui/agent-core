"""D125b (P128 #1, D125b-1 1): the formal judgement takes every value from the
verified copy (``VerifiedEvidence``'s bytes) and only COMPARES the replay's.

Before D125b the use judged the ``RunEvidence`` the bundle-time replay
returned: with the retained bytes unchanged, a replay that returned other
facts, executions, traces or preflight record changed the verdict (P128 #1;
the D125 1.1 table). D125b-1 1: the authority writes the run's values, made
from the export with a fixed decoder (never from the replay), as a typed JSON
file without paths or keys (``run-evidence.json``) into the retained
directory; it is one of C6's layout files (read, digested, listed and
consumed like the others); the use rebuilds the values from
``Lease.bytes`` and judges them; the replay's values are compared with
them, and any difference is a FAIL (the closed side).

Kinds (as D123): "new" fails on the trees before D125b (A 8f4b7ce, B
a9a3dd7) and passes after; "held" passes before and after. Synthetic only:
the trusted launcher's world of ``support.e6_formal_world`` (its stand-in
replay and decoder, A's forms a, a1 and b).
"""

from __future__ import annotations

import dataclasses
import json
import os
from pathlib import Path
from typing import Any

import pytest
import test_d123_wc3a as d123  # type: ignore[import-not-found]

from support import e6_evidence as e6
from support import e6_formal_world as fw
from support import e6_launcher as lm

FORMS = ("a", "a1", "b")
NAME = "run-evidence.json"
MISMATCH = "the replay's evidence is not the verified evidence"


def _facts(ev: Any, **changes: Any) -> Any:
    facts = dict(ev.facts)
    for k, v in changes.items():
        if v is None:
            facts.pop(k, None)
        else:
            facts[k] = v
    return dataclasses.replace(ev, facts=facts)


def _timing_bad(ev: Any) -> Any:
    t = dict(ev.facts["timing"])
    t["load"] = 10**9
    return _facts(ev, timing=t)


# the D125 1.1 table: the replay's returned evidence changed, the bytes not
CHANGES: dict[str, Any] = {
    "facts.timing.load outside the approved range": _timing_bad,
    "facts.uncertainty removed": lambda ev: _facts(ev, uncertainty=None),
    "executions removed": lambda ev: dataclasses.replace(ev, executions=()),
    "traces removed": lambda ev: dataclasses.replace(ev, traces=()),
    "preflight_ledger empty": lambda ev: dataclasses.replace(ev, preflight_ledger={}),
}


def _last_byte(path: Path) -> None:
    data = path.read_bytes()
    path.write_bytes(data[:-1] + (b" " if data[-1:] != b" " else b"\n"))


def _retained(bundle: Any) -> dict[str, str]:
    return dict(bundle.retained)


# ---------------------------------------------------------------- the 1.1 table


@pytest.mark.parametrize("form", FORMS)
def test_v_1_control_the_unchanged_replay_ends_clean(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, form: str
) -> None:
    """V-1 (held; the table's control row): the replay's values unchanged:
    the clean end (``synthetic provenance never qualifies``)."""
    w = d123.world(tmp_path, monkeypatch, form)
    assert d123.verdict(w.formal(w.verify())) == d123.CLEAN


@pytest.mark.parametrize("label", list(CHANGES))
@pytest.mark.parametrize("form", FORMS)
def test_v_2_a_replay_value_alone_never_decides_the_verdict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, form: str, label: str
) -> None:
    """V-2 (new; the table's other five rows): the replay returns one value
    changed while the export (and so the retained bytes) is not: FAIL, by
    the comparison with the verified copy -- never the verdict the changed
    value would give (FAIL timing, UNCONFIRMED uncertainty, ...)."""
    w = d123.world(tmp_path, monkeypatch, form)
    w.state["change"] = CHANGES[label]
    v = w.formal(w.verify())
    assert v.result == e6.FAIL, (label, v)
    assert d123.has(v, MISMATCH), (label, v)


@pytest.mark.parametrize("form", ["a", "b"])
def test_v_3_one_retained_copy_two_replays(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, form: str
) -> None:
    """V-3 (new; P128's scene): one world, one export: a bundle whose replay
    returns the out-of-range load, then one whose replay returns the run's
    own values. The retained bytes are the same; the first is the replay's
    mismatch (FAIL), the second the clean end."""
    w = d123.world(tmp_path, monkeypatch, form, max_retained=8)
    w.state["change"] = _timing_bad
    lying = w.verify()
    first = w.formal(lying)
    w.state["change"] = None
    honest = w.verify()
    second = w.formal(honest)
    assert _retained(lying) == _retained(honest)
    assert first.result == e6.FAIL, first
    assert d123.has(first, MISMATCH), first
    assert d123.verdict(second) == d123.CLEAN


@pytest.mark.parametrize("form", ["a", "b"])
def test_v_4_a_replay_lying_toward_pass_does_not_reach_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, form: str
) -> None:
    """V-4 (new; W62 D-9): the run's own values (the export) are out of
    range; a replay returning in-range values does not change the verdict to
    the clean end: FAIL by the comparison. A replay returning the export's
    values gives the verified copy's verdict (FAIL timing)."""
    w = d123.world(tmp_path, monkeypatch, form, max_retained=8)
    w.state["export_change"] = _timing_bad  # the run's own (exported) values
    w.state["change"] = None  # the replay hides them
    v = w.formal(w.verify())
    assert v.result == e6.FAIL, v
    assert d123.has(v, MISMATCH), v
    w.state["change"] = _timing_bad  # the replay returns what was exported
    v = w.formal(w.verify())
    assert v.result == e6.FAIL, v
    assert d123.has(v, "qualification timing"), v
    assert not d123.has(v, MISMATCH)


# ---------------------------------------------------------------- the material file


@pytest.mark.parametrize("form", FORMS)
def test_v_5_the_retained_directory_holds_the_run_values_without_paths_or_keys(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, form: str
) -> None:
    """V-5 (new): the bundle retains ``run-evidence.json`` (in its inventory,
    read-only), a typed JSON document of the run's values that names no path
    of the retained directory, the export or the run, and holds no key."""
    w = d123.world(tmp_path, monkeypatch, form)
    bundle = w.verify()
    assert NAME in _retained(bundle)
    path = d123.retained(bundle) / NAME
    assert os.stat(path).st_mode & 0o777 == 0o400
    data = path.read_bytes()
    doc = json.loads(data)
    assert isinstance(doc, dict)
    assert doc.get("format") == "agent-core/e6-run-evidence/v1"
    text = data.decode()
    for place in (str(tmp_path), str(d123.retained(bundle)), str(w.export)):
        assert place not in text
    for key in (fw.OWNER_KEY, w.launch.collector.key, w.launcher._authority._record_key):
        assert key.hex() not in text
    assert '"__path__"' not in text


@pytest.mark.parametrize("form", ["a", "b"])
def test_v_6_the_run_values_changed_after_the_bundle_fail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, form: str
) -> None:
    """V-6 (new): the retained run values changed after the bundle (one
    byte): C6 refuses the digest (FAIL), before any use."""
    w = d123.world(tmp_path, monkeypatch, form)
    bundle = w.verify()
    path = d123.retained(bundle) / NAME
    d123.tamper(path, _last_byte)  # the same size: the digest, not the bound
    v = w.formal(bundle)
    assert v.result == e6.FAIL, v
    assert d123.has(v, "E6_C6_DIGEST"), v


def test_v_7_c6_reads_and_lists_the_run_values_as_a_layout_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """V-7 (new): the formal pipeline's layout names ``run-evidence.json``
    (stage 5 reads it, stage 6 digests it, stage 7 lists it): removed from
    the retained directory, the formal acceptance FAILs; an extra file
    beside it still FAILs (stage 7 stays closed)."""
    w = d123.world(tmp_path, monkeypatch, "a", max_retained=8)
    bundle = w.verify()
    seen: list[Any] = []
    real = lm.acceptance_pipeline

    def spy(*a: Any, **k: Any) -> Any:
        made = real(*a, **k)
        seen.append(made.pipeline._layout)
        return made

    monkeypatch.setattr(lm, "acceptance_pipeline", spy)
    d123.verdict(w.formal(bundle))
    (layout,) = seen
    assert NAME in layout.files()
    gone = w.verify()
    os.unlink(d123.retained(gone) / NAME)
    v = w.formal(gone)  # refused by the retained-content check before C6, or by C6
    assert v.result == e6.FAIL, v
    assert d123.has(v, "E6_C6_") or d123.has(v, NAME), v
    extra = w.verify()
    (d123.retained(extra) / "extra").write_bytes(b"x")
    os.chmod(d123.retained(extra) / "extra", 0o600)
    v = w.formal(extra)
    assert v.result == e6.FAIL, v


@pytest.mark.parametrize("form", FORMS)
def test_v_8_the_use_judges_the_rebuilt_values(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, form: str
) -> None:
    """V-8 (held): the evidence the formal judgement judges is not the
    bundle's object: its record path names no file, and on a clean run its
    values equal the bundle's (after D125b: rebuilt from the lease's bytes;
    before: the bundle's object with its paths replaced)."""
    from support import e6_cases as cases

    judged: list[Any] = []
    real = cases._judge

    def spy(spec: Any, evidence: Any, *a: Any, **k: Any) -> Any:
        if k.get("formal"):
            judged.append(evidence)
        return real(spec, evidence, *a, **k)

    monkeypatch.setattr(cases, "_judge", spy)
    w = d123.world(tmp_path, monkeypatch, form)
    bundle = w.verify()
    assert d123.verdict(w.formal(bundle)) == d123.CLEAN
    (ev,) = judged
    assert ev is not bundle.evidence
    assert not os.path.exists(ev.record_path)
    assert ev.facts == bundle.evidence.facts
    assert len(ev.executions) == len(bundle.evidence.executions)


@pytest.mark.parametrize("form", FORMS)
def test_v_11_the_judged_values_are_rebuilt_not_the_replays_objects(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, form: str
) -> None:
    """V-11 (new): the values the formal judgement judges are the ones
    decoded from the lease's bytes: none of their facts, executions or
    observations is an object of the replay's ``RunEvidence`` (judging the
    replay's values after an equal comparison would hand them over)."""
    from support import e6_cases as cases
    from support import e6_run_evidence as run_values

    judged: list[Any] = []
    decoded: list[Any] = []
    real, real_decode = cases._judge, run_values.decode

    def spy(spec: Any, evidence: Any, *a: Any, **k: Any) -> Any:
        if k.get("formal"):
            judged.append(evidence)
        return real(spec, evidence, *a, **k)

    def decode(data: bytes, **kw: Any) -> Any:
        decoded.append(real_decode(data, **kw))
        return decoded[-1]

    monkeypatch.setattr(cases, "_judge", spy)
    monkeypatch.setattr(run_values, "decode", decode)
    w = d123.world(tmp_path, monkeypatch, form)
    bundle = w.verify()
    assert d123.verdict(w.formal(bundle)) == d123.CLEAN
    (ev,), (rebuilt,) = judged, decoded
    replay = bundle.evidence
    assert ev.facts is rebuilt.facts
    assert ev.facts is not replay.facts
    mine = {id(x) for x in (*ev.executions, *ev.observations)}
    theirs = {id(x) for x in (*replay.executions, *replay.observations)}
    assert mine
    assert not mine & theirs


@pytest.mark.parametrize(
    "material", ["", ".", "..", "a/b", "x\x00", "rec", "rec.head", "rec.diag", "rec.lock", "j.db"]
)
def test_v_9_the_material_name_is_one_plain_name_of_its_own(material: str) -> None:
    """V-9 (new): ``Layout.material`` is one plain name that is none of the
    layout's other files (nor the lock); a layout without it is as before."""
    from support import e6_c6 as c6

    journals = (c6.JournalEntry("j.db", "t"),)
    with pytest.raises(TypeError):
        c6.Layout(record="rec", journals=journals, material=material)
    plain = c6.Layout(record="rec", journals=journals)
    assert plain.files() == ("rec", "rec.head", "rec.diag", "rec.diag.head", "j.db")
    named = c6.Layout(record="rec", journals=journals, material=NAME)
    assert named.files() == (*plain.files(), NAME)


def test_v_10_no_fixed_decoder_or_a_refusing_one_is_no_bundle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """V-10 (new): the authority makes no bundle when the replay module has
    no fixed export decoder, or when the decoder refuses the export (a
    ``TrustError`` naming it); nothing is left retained."""
    import sys

    from support import e6_trust as trust

    w = d123.world(tmp_path, monkeypatch, "a", max_retained=8)
    module = sys.modules[trust.REPLAY_MODULE]

    def refuse(directory: Path, **kw: Any) -> Any:
        raise ValueError("the export cannot be decoded")

    monkeypatch.setattr(module, "decode_export", refuse)
    with pytest.raises(trust.TrustError, match="fixed decoder refused"):
        w.verify()
    monkeypatch.delattr(module, "decode_export")
    with pytest.raises(trust.TrustError, match="no fixed export decoder"):
        w.verify()
    assert list(w.root.iterdir()) == []


@pytest.mark.parametrize("planted", [b"{}", b""])
def test_v_12_a_replay_that_writes_the_run_values_is_no_bundle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, planted: bytes
) -> None:
    """V-12 (new): the run values are the authority's alone: when the
    replay leaves a ``run-evidence.json`` in the retained directory, the
    authority refuses (a ``TrustError`` naming it) and never writes over it;
    nothing is left retained."""
    from support import e6_trust as trust

    w = d123.world(tmp_path, monkeypatch, "a", max_retained=8)
    w.state["extra"] = {NAME: planted}
    with pytest.raises(trust.TrustError, match=f"the replay wrote {NAME}"):
        w.verify()
    assert list(w.root.iterdir()) == []
