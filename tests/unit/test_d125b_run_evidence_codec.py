"""D125b (D125b-1 1): the closed, typed encoding of the run's values
(``support.e6_run_evidence``): no path and no key is written, the decoder
builds only the closed types and refuses anything else, and the comparison
names the fields that differ.

All "new" (the module does not exist before D125b: A 8f4b7ce, B a9a3dd7).
Synthetic only (the DS world's population run).
"""

from __future__ import annotations

import dataclasses
import json
import types
from pathlib import Path
from typing import Any

import pytest

from agent_core_supervisor.diagnostic import RequiredObservation
from support import e6_cases as cases
from support import e6_harness as harness
from support import e6_run_evidence as rev

KEY = b"k" * 32
PLACE = Path("/nonexistent/e6-c6")


@pytest.fixture(scope="module")
def evidence(tmp_path_factory: pytest.TempPathFactory) -> Any:
    _, ev, _ = harness.population_run(tmp_path_factory.mktemp("ds"))
    source = cases.DiagnosticSource(
        record_path=ev.record_path, key=ev.key, record_id="rec", scope="scope", run_id="run",
        required=(RequiredObservation("kill", "p2", None, fields=("pid",)),),
    )  # fmt: skip
    first = dataclasses.replace(ev.executions[0], diagnostic=source)
    return dataclasses.replace(ev, executions=(first, *ev.executions[1:]))


def _doc(data: bytes) -> Any:
    return json.loads(data)


def _again(doc: Any) -> bytes:
    return json.dumps(doc).encode("ascii")


def test_c_1_round_trip_keeps_every_value_but_paths_and_keys(evidence: Any) -> None:
    """C-1: decode(encode(e)) is e in every value field; its paths name
    files under the place given and its key is the key given."""
    back = rev.decode(rev.encode(evidence), key=KEY, place=PLACE)
    assert rev.differences(back, evidence) == ()
    assert back.key == KEY
    assert back.record_path == PLACE / "record"
    sources = [x.diagnostic for x in back.executions] + [
        getattr(ix, "evidence", None) for ix in back.independents
    ]
    sources = [s for s in sources if isinstance(s, cases.DiagnosticSource)]
    assert sources  # the run has a diagnostic source: its path and key are filled in
    for s in sources:
        assert s.key == KEY
        assert s.record_path == PLACE / "diagnostic"
    assert type(back.facts) is type(evidence.facts)
    assert rev.encode(back) == rev.encode(evidence)


def test_c_2_no_path_and_no_key_is_written(evidence: Any) -> None:
    """C-2: the bytes hold no path of the run and no key (hex or text)."""
    text = rev.encode(evidence).decode("ascii")
    assert str(evidence.record_path.parent) not in text
    assert evidence.key.hex() not in text
    assert "record_path" not in text
    assert '"key"' not in text


def test_c_3_a_path_or_bytes_elsewhere_is_refused(evidence: Any) -> None:
    """C-3: a Path or bytes outside the path and key fields is refused."""
    for bad in (Path("/x"), b"x"):
        changed = dataclasses.replace(evidence, facts={**evidence.facts, "bad": bad})
        with pytest.raises(rev.RunEvidenceError):
            rev.encode(changed)


def test_c_4_a_type_outside_the_closed_set_is_refused(evidence: Any) -> None:
    """C-4: an object of another type is refused when written; a type name
    outside the closed set is refused when read."""
    changed = dataclasses.replace(evidence, facts={"x": types.SimpleNamespace(a=1)})
    with pytest.raises(rev.RunEvidenceError):
        rev.encode(changed)
    doc = _doc(rev.encode(evidence))
    doc["evidence"]["t"] = "os:system"
    with pytest.raises(rev.RunEvidenceError, match="not one of"):
        rev.decode(_again(doc), key=KEY, place=PLACE)


@pytest.mark.parametrize(
    "change",
    [
        lambda d: d["evidence"]["f"].pop("facts"),
        lambda d: d["evidence"]["f"].__setitem__("key", "00"),
        lambda d: d["evidence"]["f"].__setitem__("facts", {"a": 1}),
        lambda d: d["evidence"]["f"].__setitem__("facts", {"$": "zz", "v": []}),
        lambda d: d["evidence"]["f"].__setitem__("facts", [1]),
        lambda d: d.__setitem__("format", "other"),
        lambda d: d.__setitem__("more", 1),
    ],
    ids=[
        "missing field",
        "key field",
        "untagged object",
        "unknown tag",
        "untagged list",
        "other format",
        "extra member",
    ],
)
def test_c_5_the_decoder_refuses_what_is_not_the_encoding(evidence: Any, change: Any) -> None:
    """C-5: a missing or extra field, an untagged object or list, an
    unknown tag, another format or an extra member is refused."""
    doc = _doc(rev.encode(evidence))
    change(doc)
    with pytest.raises(rev.RunEvidenceError):
        rev.decode(_again(doc), key=KEY, place=PLACE)


def test_c_6_numbers_are_finite(evidence: Any) -> None:
    """C-6: a non-finite number is refused, written or read."""
    with pytest.raises(rev.RunEvidenceError):
        rev.encode(dataclasses.replace(evidence, facts={"x": float("nan")}))
    data = rev.encode(dataclasses.replace(evidence, facts={"x": 1.5}))
    with pytest.raises(rev.RunEvidenceError):
        rev.decode(data.replace(b"1.5", b"NaN"), key=KEY, place=PLACE)
    with pytest.raises(rev.RunEvidenceError):
        rev.decode(data.replace(b"1.5", b"1e999"), key=KEY, place=PLACE)


def test_c_7_bounds(evidence: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """C-7: depth, size and node bounds are refusals, not crashes."""
    deep: Any = 1
    for _ in range(rev.MAX_DEPTH + 2):
        deep = [deep]
    with pytest.raises(rev.RunEvidenceError, match="deep"):
        rev.encode(dataclasses.replace(evidence, facts={"x": deep}))
    data = rev.encode(evidence)
    monkeypatch.setattr(rev, "MAX_BYTES", len(data) - 1)
    with pytest.raises(rev.RunEvidenceError):
        rev.decode(data, key=KEY, place=PLACE)
    monkeypatch.setattr(rev, "MAX_BYTES", 1 << 26)
    monkeypatch.setattr(rev, "MAX_NODES", 10)
    with pytest.raises(rev.RunEvidenceError, match="bounds"):
        rev.decode(data, key=KEY, place=PLACE)


def test_c_8_kinds_stay_distinct(evidence: Any) -> None:
    """C-8: list and tuple, set and frozenset, dict and mappingproxy are
    kept apart, and the comparison sees a change of kind."""
    facts = {"l": [1], "t": (1,), "s": {1}, "f": frozenset({1}),
             "m": types.MappingProxyType({1: 2}), "d": {(1, 2): "x"}}  # fmt: skip
    ev = dataclasses.replace(evidence, facts=facts)
    back = rev.decode(rev.encode(ev), key=KEY, place=PLACE)
    assert {k: type(v) for k, v in back.facts.items()} == {k: type(v) for k, v in facts.items()}
    assert back.facts["d"] == {(1, 2): "x"}
    other = dataclasses.replace(ev, facts={**facts, "t": [1]})
    assert rev.differences(back, other) == ("facts.t",)


def test_c_9_differences_name_the_fields(evidence: Any) -> None:
    """C-9: the comparison names each differing field (facts by key) and
    ignores the path and key fields; a replay that is not a RunEvidence
    differs as a whole."""
    moved = dataclasses.replace(evidence, record_path=Path("/elsewhere"), key=b"other")
    assert rev.differences(evidence, moved) == ()
    changed = dataclasses.replace(evidence, executions=(), facts={**evidence.facts, "extra": 1})
    assert rev.differences(evidence, changed) == ("facts.extra", "executions")
    assert rev.differences(evidence, object()) == ("evidence",)
    assert rev.differences(evidence, evidence, key=evidence.key) == ()
    assert rev.differences(evidence, evidence, key=b"other") == ("key",)
    (first, *rest) = evidence.executions
    other = dataclasses.replace(first.diagnostic, key=b"other")
    foreign = dataclasses.replace(
        evidence, executions=(dataclasses.replace(first, diagnostic=other), *rest)
    )
    assert rev.differences(evidence, foreign) == ()  # keys are not values
    assert rev.differences(evidence, foreign, key=evidence.key) == ("key",)
    assert rev.differences(evidence, dataclasses.replace(evidence, facts={})) != ()
