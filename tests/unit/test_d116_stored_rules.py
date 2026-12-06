"""D116 (P113-F4): a home written before D112 with rules D112 refuses.

D112 refuses, when they are written, a deny pattern the matcher does not
support (it would match nothing: fail open) and a stop scope whose id is not
of its kind (``StopScope(GLOBAL, 'all')``, a tenant stop under a typo). P113
opened a ledger the earlier code wrote with such rules: the Policy made every
later Policy read fail (``STORED_FORMAT_UNSUPPORTED: POLICY``, no way back by an
owner operation), a recorded ``DenyResource('**')`` stayed unchecked (still
matching nothing), and the stop scopes stayed STOPPED with no ``ResumeScope``
able to name them -- none of it reported.

D116: the journal is not opened when its stored rules hold any of these
(``StoredRuleUnsupportedError``, a ``StoredFormatUnsupportedError``; reasons
``POLICY_DENY_PATTERN``, ``DENY_LIST_PATTERN``, ``STOP_SCOPE_ID``; what was
found in ``found``). Nothing is rewritten or migrated (closed side). There is no
production data yet: a synthetic home is initialised again
(``docs/reviews/D116_Q01_P113_FIXES.md``). A home with only a pre-P-6 Policy
format still opens (that refusal stays at the read, P-6).

The legacy rules are written through the real ledger with D112's two checks
switched off for the writes (what the earlier code did).
"""

from __future__ import annotations

import io
import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from agent_core.types import ledger as ledger_types
from agent_core.types import safety as safety_types
from agent_core.types.errors import StoredFormatUnsupportedError, StoredRuleUnsupportedError
from agent_core.types.ledger import DenyResource, InstallPolicy, StopScope
from agent_core.types.safety import LedgerKeys, SecretKey, StopScopeType
from agent_core_cli import app
from support import builders as b
from support import ledger_world as lw
from support import safety_world as s

KEYS = LedgerKeys(owner=SecretKey(b"o" * 32), permit=SecretKey(b"p" * 32))


@contextmanager
def _earlier_code(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """The writes of the code before D112: neither check runs."""
    with monkeypatch.context() as m:
        m.setattr(safety_types, "require_supported_deny_patterns", lambda values: None)
        m.setattr(ledger_types, "require_supported_deny_patterns", lambda values: None)
        m.setattr(ledger_types, "_scope_id_fits", lambda scope_type, scope_id: None)
        yield


def _legacy_home(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    policy: bool = False,
    deny: bool = False,
    scopes: bool = False,
) -> Path:
    st = lw.setup(tmp_path, keys=KEYS)
    with _earlier_code(monkeypatch):
        if policy:
            st.owner(
                InstallPolicy(
                    op="install_policy",
                    policy=s.policy(
                        policy_version="pol-legacy-2",
                        deny_resources=("workspace/secret/**", "workspace/*"),
                    ),
                )
            )
        if deny:
            st.owner(DenyResource(op="deny_resource", tenant_id=b.TENANT, path="**"))
        if scopes:
            st.owner(
                StopScope(op="stop_scope", scope_type=StopScopeType.GLOBAL, scope_id="all"),
                StopScope(op="stop_scope", scope_type=StopScopeType.TENANT, scope_id="tenant-typo"),
            )
    st.journal.close()
    return tmp_path / "journal.db"


def _refusal(path: Path) -> StoredRuleUnsupportedError:
    with pytest.raises(StoredRuleUnsupportedError) as caught:
        lw.open_journal(path, lw.ManualClock(), KEYS)
    return caught.value


def test_a_home_without_legacy_rules_opens(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = _legacy_home(tmp_path, monkeypatch)
    lw.open_journal(path, lw.ManualClock(), KEYS).close()


def test_a_stored_policy_with_an_unsupported_deny_is_reported_at_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _legacy_home(tmp_path, monkeypatch, policy=True)
    refused = _refusal(path)
    assert isinstance(refused, StoredFormatUnsupportedError)
    assert refused.code == "STORED_RULE_UNSUPPORTED"
    assert refused.reasons == ("POLICY_DENY_PATTERN",)
    assert refused.found == (("POLICY_DENY_PATTERN", str(b.TENANT), "workspace/*"),)


def test_a_recorded_deny_resource_that_matches_nothing_is_reported_at_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _legacy_home(tmp_path, monkeypatch, deny=True)
    refused = _refusal(path)
    assert refused.reasons == ("DENY_LIST_PATTERN",)
    assert refused.found == (("DENY_LIST_PATTERN", str(b.TENANT), "**"),)


def test_stop_scopes_under_ids_not_of_their_kind_are_reported_at_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _legacy_home(tmp_path, monkeypatch, scopes=True)
    refused = _refusal(path)
    assert refused.reasons == ("STOP_SCOPE_ID",)
    assert refused.found == (
        ("STOP_SCOPE_ID", "GLOBAL", "all"),
        ("STOP_SCOPE_ID", "TENANT", "tenant-typo"),
    )


def test_every_kind_is_reported_together_in_a_fixed_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _legacy_home(tmp_path, monkeypatch, policy=True, deny=True, scopes=True)
    refused = _refusal(path)
    assert refused.reasons == ("POLICY_DENY_PATTERN", "DENY_LIST_PATTERN", "STOP_SCOPE_ID")
    assert [kind for kind, _where, _what in refused.found] == [
        "POLICY_DENY_PATTERN",
        "DENY_LIST_PATTERN",
        "STOP_SCOPE_ID",
        "STOP_SCOPE_ID",
    ]


def test_the_refused_home_is_left_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _legacy_home(tmp_path, monkeypatch, policy=True, deny=True, scopes=True)
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir() if p.is_file()}
    for _ in range(2):
        _refusal(path)
    after = {p.name: p.read_bytes() for p in tmp_path.iterdir() if p.is_file()}
    assert after == before  # not rewritten, migrated or read into a new epoch


def test_a_repair_of_the_journal_does_not_pass_legacy_rules_either(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from agent_core.adapters.sqlite_journal import SqliteJournal

    path = _legacy_home(tmp_path, monkeypatch, deny=True)
    with pytest.raises(StoredRuleUnsupportedError):
        SqliteJournal.repair_projections(path, clock=lw.ManualClock(), keys=KEYS)


# ------------------------------------------------------------------ the CLI


def _cli(*argv: str) -> tuple[int, str]:
    out, err = io.StringIO(), io.StringIO()
    code = app.main(list(argv), stdout=out, stderr=err, reader=lambda: "", clock=lw.ManualClock())
    return code, err.getvalue()


def test_the_cli_reports_the_legacy_rules_by_fixed_codes(tmp_path: Path) -> None:
    home = tmp_path / "home"
    assert _cli("init", "--home", str(home))[0] == 0
    import sqlite3

    conn = sqlite3.connect(home / "journal.db")
    try:  # the earlier version's Policy: one more deny that matches nothing
        for key, body in conn.execute("SELECT rowid, body FROM policies").fetchall():
            data: dict[str, Any] = json.loads(body)
            data["deny_resources"] = [*data["deny_resources"], "workspace/*"]
            conn.execute(
                "UPDATE policies SET body = ? WHERE rowid = ?",
                (json.dumps(data, separators=(",", ":"), sort_keys=True), key),
            )
        conn.commit()
    finally:
        conn.close()
    before = (home / "journal.db").read_bytes()
    for command in ("status", "shell"):
        code, err = _cli(command, "--home", str(home))
        assert code != 0
        assert "STORED_RULE_UNSUPPORTED (POLICY_DENY_PATTERN)" in err
        assert "workspace/*" not in err  # fixed codes only, never stored text
    assert (home / "journal.db").read_bytes() == before
