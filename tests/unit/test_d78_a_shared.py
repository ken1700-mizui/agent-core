"""D78: the shared D77 correction (target A first; cherry-picked to B).

- D77-02 (LOW): SQLite resource lifecycle. The synthetic P1 world, the
  ledger setup and the D63/D65/D72 tests opened journal connections that
  exceptional and early-return paths never closed. Python 3.12 closes a
  dropped connection silently (3.13 warns), so cleanup is verified
  DIRECTLY: a tracker holds every connection opened and checks that each
  was closed by the code under test.
"""

from __future__ import annotations

import importlib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from support import e6_evidence as e6
from support import e6_harness as harness
from support import ledger_world as lw
from support.sqlite_tracking import ConnectionTracker, tracked_connections


@pytest.fixture
def tracker() -> Iterator[ConnectionTracker]:
    with tracked_connections() as t:
        try:
            yield t
        finally:
            t.close_all()


def _malformed(change: str) -> Any:
    def apply(doc: dict[str, Any]) -> None:
        if change == "approval_false":
            doc["diag_approved_empty"] = False
        elif change == "approval_text":
            doc["diag_approved_empty"] = "yes"
        else:
            doc["diag_required"] = [
                {"kind": "removal", "target": "t", "episode": "e", "site": "release"}
            ]

    return apply


# ---------------------------------------------------------------- the tracker itself


def test_d77_02_the_tracker_sees_an_unclosed_connection(tmp_path: Path) -> None:
    """The verification is real: a connection left open is reported, one
    closed is not."""
    import sqlite3

    with tracked_connections() as t:
        left = sqlite3.connect(tmp_path / "left.db")
        closed = sqlite3.connect(tmp_path / "closed.db")
        closed.close()
        assert len(t.still_open()) == 1
        left.close()
        assert t.still_open() == []


# ---------------------------------------------------------------- exceptional paths


@pytest.mark.parametrize("change", ["approval_false", "approval_text", "required"])
def test_d77_02_a_refused_dynamic_spec_leaves_no_connection_open(
    tmp_path: Path, tracker: ConnectionTracker, change: str
) -> None:
    """The reviewer's test_d70_a_malformed_approved_empty_spec_is_refused:
    the refusal is unchanged; P1's journal is closed on the refusal."""
    with pytest.raises(e6.BoundsError):
        harness.dynamic_only_run(tmp_path / "ds", change_doc=_malformed(change))
    assert tracker.opened, "the scenario opened P1's journal"
    assert tracker.still_open() == []


def test_d77_02_a_refused_population_spec_leaves_no_connection_open(
    tmp_path: Path, tracker: ConnectionTracker
) -> None:
    with pytest.raises(e6.BoundsError):
        harness.population_run(tmp_path / "ds", dynamic=1, change_doc=_malformed("approval_text"))
    assert tracker.opened
    assert tracker.still_open() == []


def test_d77_02_a_failure_while_making_the_p1_world_closes_it(
    tmp_path: Path, tracker: ConnectionTracker, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = {"n": 0}
    real = lw.consume

    def failing(*a: Any, **k: Any) -> Any:
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("synthetic failure in the second attempt")
        return real(*a, **k)

    monkeypatch.setattr(lw, "consume", failing)
    with pytest.raises(RuntimeError, match="second attempt") as info:
        harness.SyntheticP1.make(tmp_path / "p1", 2)
    assert calls["n"] == 2
    assert "second attempt" in str(info.value)  # the original failure is raised
    assert tracker.still_open() == []


def test_d77_02_a_failure_while_setting_up_the_ledger_closes_its_journal(
    tmp_path: Path, tracker: ConnectionTracker, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refused(self: Any, *ops: Any) -> None:
        raise RuntimeError("synthetic owner refusal")

    monkeypatch.setattr(lw.Setup, "owner", refused)
    with pytest.raises(RuntimeError, match="owner refusal"):
        lw.setup(tmp_path)
    assert tracker.opened
    assert tracker.still_open() == []


def test_d77_02_a_close_failure_never_replaces_the_original_failure() -> None:
    """The original failure stays the one raised; a failing close is kept
    with it as a note, and every closer still runs."""
    ran: list[str] = []

    def bad() -> None:
        ran.append("bad")
        raise OSError("close failed")

    original = RuntimeError("the original failure")
    lw.close_on_failure(original, bad, lambda: ran.append("good"))
    assert ran == ["bad", "good"]
    assert any("close failed" in n for n in getattr(original, "__notes__", []))


# ---------------------------------------------------------------- the reviewer's tests


@pytest.mark.parametrize(
    ("module", "name"),
    [
        ("test_d72_a_p1", "test_d71_06_a_later_cost_release_is_the_outcome"),
        ("test_d63_corrections_b", "test_fc08_p1_evidence_of_another_execution_is_never_bound"),
        ("test_d65_corrections_b", "test_d64_07_fc08_in_one_execution"),
        ("test_d65_corrections_b", "test_d64_07_fc08_with_the_cost_released_fails"),
    ],
)
def test_d77_02_the_affected_tests_close_every_connection(
    tmp_path: Path, tracker: ConnectionTracker, module: str, name: str
) -> None:
    """Each affected test, run under the tracker, still passes and leaves
    no connection open (they opened P1's journal and never closed it)."""
    test = getattr(importlib.import_module(module), name)
    test(tmp_path)
    assert tracker.opened
    assert tracker.still_open() == []


# ---------------------------------------------------------------- valid positive


def test_d77_02_a_valid_dynamic_run_is_accepted_and_closes_everything(
    tmp_path: Path, tracker: ConnectionTracker
) -> None:
    from support import e6_cases as cases

    spec, evidence, _ = harness.dynamic_only_run(tmp_path / "ds")
    assert tracker.still_open() == []
    assert cases.accept_e6(spec, evidence, trust=harness.SYNTHETIC_TRUST).result == e6.PASS


def test_d77_02_the_setup_closes_once_and_is_idempotent(
    tmp_path: Path, tracker: ConnectionTracker
) -> None:
    st = lw.setup(tmp_path)
    st.close()
    st.close()  # a second close is a no-op, never an error
    assert st.journal.closed
    assert tracker.still_open() == []
