"""D72 (D71-06): AUTHORITATIVE evidence of P1's journal.

A signed reading ("attempt X is OUTCOME_UNKNOWN at entry N") is a claim of
the collection path; it is not P1's journal. The evidence here is the
journal itself: a read-only SNAPSHOT of P1's journal file taken at the final
reading (``take_snapshot``), identified by the SHA-256 of its bytes and its
tenant (never its location). Acceptance and the independent replay
reconstruct the attempt's outcome FROM THE ORIGINAL RECORDS
(``reconstruct``) with the product's own read-only interfaces
(``SqliteJournal.open_read_only``, ``verify_tenant``, ``read_tenant``,
``rebuild_with_head``, ``apply_event``, ``reservation``,
``ledger_entries``) and compare the reading with it.

Two different identities are kept apart (D71-06): the ATTEMPT's journal
position (``attempt_head``: the tenant sequence of the last event that
changed the attempt) and the COST ledger's position (``ledger_position``:
the last ledger entry of the attempt's reservation). The journal's own
chain is unkeyed (``event_hash``), so verifying it needs no secret; the
ledger keys are never exported (the read-only open is made without them).

Reuse: the reading shape follows W16's ``JournalFileP1Reader``
(``tests/support/e6_real_adapters.py`` on ``dev/parallel-infrastructure-
development`` at ``b263024``), which duplicated the ledger position as the
attempt head -- the defect D71-06 names; that is corrected here.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import sqlite3
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from agent_core.adapters.sqlite_journal import SqliteJournal
from agent_core.runtime.state_machine import RuntimeState, apply_event, rebuild_with_head
from agent_core.types.event_hash import event_hash
from agent_core.types.ids import AttemptId, TenantId

_PAGE = 500
MAX_SNAPSHOT_BYTES = 64 << 20  # synthetic local bound (not an E-6 threshold)


class P1EvidenceError(Exception):
    """A snapshot that is not P1's authentic, complete journal, or that
    does not hold the attempt."""


@dataclass(frozen=True)
class P1Snapshot:
    """A read-only copy of P1's journal file at the final reading."""

    path: Path = field(compare=False)
    digest: str  # SHA-256 of the snapshot's canonical SQL text (``dump``)
    tenant_id: str

    def evidence_identity(self) -> dict[str, Any]:
        """What this evidence IS, independent of where it is."""
        return {"digest": self.digest, "tenant_id": self.tenant_id}


@dataclass(frozen=True)
class P1Record:
    """An attempt's outcome reconstructed from the original records."""

    tenant_id: str
    run_id: str
    attempt_id: str
    reservation_id: str | None
    attempt_state: str
    attempt_head: int  # the tenant sequence of the last event that changed the attempt
    reservation_state: str | None
    ledger_position: int  # the last ledger entry of the attempt's reservation (0: none)
    journal_head: int
    journal_head_hash: str
    snapshot_digest: str


class _Clock:
    def now_ms(self) -> int:
        return 0


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def dump(path: Path) -> bytes:
    """The snapshot's canonical SQL TEXT (SQLite's own dump, through a
    read-only connection): what is exported (text, never a binary file) and
    what the snapshot's identity is computed over."""
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        header = [
            f"PRAGMA {name}={int(conn.execute(f'PRAGMA {name}').fetchone()[0])};"
            for name in ("application_id", "user_version")
        ]  # the file's identity, which SQLite's dump omits
        return "\n".join([*header, *conn.iterdump()]).encode()
    finally:
        conn.close()


def from_dump(text: bytes, dest: Path, tenant_id: str) -> P1Snapshot:
    """A snapshot rebuilt from its exported SQL text; its identity is
    recomputed from the rebuilt database, so a text that does not rebuild
    to itself is refused."""
    if len(text) > MAX_SNAPSHOT_BYTES:
        raise P1EvidenceError("the journal snapshot is larger than its bound")
    conn = sqlite3.connect(dest)
    try:
        conn.executescript(text.decode())
    except (sqlite3.Error, UnicodeDecodeError) as exc:
        raise P1EvidenceError(f"the journal snapshot does not rebuild: {exc}") from exc
    finally:
        conn.close()
    os.chmod(dest, 0o444)
    rebuilt = dump(dest)
    if rebuilt != text:
        raise P1EvidenceError("the journal snapshot does not rebuild to itself")
    return P1Snapshot(dest, hashlib.sha256(rebuilt).hexdigest(), tenant_id)


def take_snapshot(journal: Path, dest: Path, tenant_id: str) -> P1Snapshot:
    """A consistent copy of P1's journal (SQLite's online backup, read from a
    read-only connection: nothing is written to the journal), made
    read-only, identified by its bytes."""
    src = sqlite3.connect(f"{journal.resolve().as_uri()}?mode=ro", uri=True)
    try:
        dst = sqlite3.connect(dest)
        try:
            src.backup(dst)
            dst.execute("PRAGMA journal_mode=DELETE")  # one self-contained file
        finally:
            dst.close()
    finally:
        src.close()
    os.chmod(dest, 0o444)
    return P1Snapshot(dest, hashlib.sha256(dump(dest)).hexdigest(), tenant_id)


def reconstruct(snapshot: P1Snapshot, attempt_id: str) -> P1Record:
    """The attempt's outcome FROM THE SNAPSHOT: its bytes are the identified
    ones; the product verifies the whole tenant chain and the ledger's
    agreement with it; the state is rebuilt from every event; the attempt's
    head is the last event that changed it; the cost position is its
    reservation's last ledger entry. Raises ``P1EvidenceError``."""
    path: object = snapshot.path
    if not isinstance(path, Path) or path.is_symlink() or not path.is_file():
        raise P1EvidenceError("the journal snapshot is not a regular file")
    if path.stat().st_size > MAX_SNAPSHOT_BYTES:
        raise P1EvidenceError("the journal snapshot is larger than its bound")
    with tempfile.TemporaryDirectory(prefix="e6-p1-") as work:
        copy = Path(work) / "journal.db"
        shutil.copyfile(path, copy)  # the exported snapshot itself is never opened for writing
        if hashlib.sha256(dump(copy)).hexdigest() != snapshot.digest:
            raise P1EvidenceError("the journal snapshot is not the identified one (tampered)")
        try:
            journal = SqliteJournal.open_read_only(copy, clock=_Clock())
        except Exception as exc:
            raise P1EvidenceError(f"the journal snapshot does not verify: {exc}") from exc
        try:
            return _read(journal, snapshot, attempt_id)
        finally:
            journal.close()


def _read(journal: SqliteJournal, snapshot: P1Snapshot, attempt_id: str) -> P1Record:
    tenant = TenantId(snapshot.tenant_id)
    try:
        head = journal.verify_tenant(tenant)
    except Exception as exc:
        raise P1EvidenceError(f"the journal chain does not verify: {exc}") from exc
    if head is None:
        raise P1EvidenceError("the journal holds no events of the tenant")
    events: list[Any] = []
    while True:
        page = journal.read_tenant(tenant, after_tenant_seq=len(events), limit=_PAGE)
        if not page:
            break
        events.extend(page)
    state, last, last_hash = rebuild_with_head(events)
    if last is None or (last.tenant_seq, last_hash) != (head.tenant_seq, head.head_hash):
        raise P1EvidenceError("the events read are not the whole verified journal")
    if event_hash(last) != head.head_hash:
        raise P1EvidenceError("the journal head is not its last event")
    wanted = AttemptId(attempt_id)
    attempt = state.attempts.get(wanted)
    if attempt is None:
        raise P1EvidenceError(f"the journal holds no attempt {attempt_id}")
    attempt_head = 0
    folded = RuntimeState.empty()
    for e in events:
        after = apply_event(folded, e)
        if after.attempts.get(wanted) != folded.attempts.get(wanted):
            attempt_head = int(e.tenant_seq)
        folded = after
    step = state.steps[attempt.step_id]
    reservation_state: str | None = None
    position = 0
    if attempt.reservation_id is not None:
        view = journal.reservation(attempt.reservation_id)
        reservation_state = None if view is None else view.state.value
        entries = journal.ledger_entries(attempt.reservation_id)
        position = max((int(x.entry_seq) for x in entries), default=0)
    return P1Record(
        str(tenant),
        str(step.run_id),
        attempt_id,
        None if attempt.reservation_id is None else str(attempt.reservation_id),
        attempt.state.value,
        attempt_head,
        reservation_state,
        position,
        int(head.tenant_seq),
        str(head.head_hash),
        snapshot.digest,
    )


def reading_of(record: P1Record, *, final: bool) -> dict[str, Any]:
    """The collection path's reading of one attempt, with BOTH positions and
    the snapshot it was taken from."""
    return {
        "attempt_id": record.attempt_id,
        "tenant_id": record.tenant_id,
        "run_id": record.run_id,
        "reservation_id": record.reservation_id,
        "journal_seq": record.ledger_position,
        "attempt_head": record.attempt_head,
        "journal_head": record.journal_head,
        "attempt_state": record.attempt_state,
        "reservation_state": record.reservation_state,
        "snapshot_digest": record.snapshot_digest,
        "final": final,
    }
