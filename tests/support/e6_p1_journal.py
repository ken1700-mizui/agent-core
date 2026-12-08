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
import hmac
import json
import os
import shutil
import sqlite3
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from agent_core.adapters.sqlite_journal import SqliteJournal, VerifiedJournalSnapshot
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


SNAPSHOT_FORMAT = "agent-core/e6-p1-snapshot/v1"
_MAX_INT_BITS = 64
_MAX_TEXT = 1 << 20
_MAX_ROWS = 200_000
# D76 (D75-C 04a): the snapshot document's nesting (object/table/rows/row/
# cell are 6 levels); bounded BEFORE the text is parsed, so no input reaches
# the parser's recursion limit
MAX_SNAPSHOT_DEPTH = 8


def nesting_depth(text: bytes, limit: int | None = None) -> int:
    """The deepest bracket nesting of a JSON text, brackets inside strings
    ignored; one linear pass with no recursion. With ``limit`` it stops as
    soon as the depth exceeds it (returning that depth)."""
    depth = deepest = 0
    in_string = escaped = False
    for byte in text:
        if in_string:
            if escaped:
                escaped = False
            elif byte == 0x5C:  # backslash
                escaped = True
            elif byte == 0x22:  # quote
                in_string = False
        elif byte == 0x22:
            in_string = True
        elif byte in (0x5B, 0x7B):  # [ {
            depth += 1
            if depth > deepest:
                deepest = depth
                if limit is not None and deepest > limit:
                    return deepest
        elif byte in (0x5D, 0x7D):  # ] }
            depth -= 1
    return deepest


def _trusted_tables(conn: sqlite3.Connection) -> dict[str, tuple[str, ...]]:
    """Every table of a database and its columns, in order (read with
    fixed statements; identifiers are quoted, never interpolated raw)."""
    names = [
        str(r[0])
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )
    ]
    return {
        n: tuple(str(c[1]) for c in conn.execute(f"PRAGMA table_info({_quote(n)})")) for n in names
    }


def _quote(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def _value(v: Any) -> Any:
    if isinstance(v, (bytes, bytearray)):
        return {"hex": bytes(v).hex()}
    return v


def dump(path: Path) -> bytes:
    """D74 (D73-04): the snapshot's canonical STRUCTURED form -- the file's
    application id and version, and every table's columns and rows (sorted)
    as JSON data, read through a read-only connection. It is what is
    exported (text, never a binary file, never SQL) and what the snapshot's
    identity is computed over."""
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        tables = {
            name: (columns, conn.execute(f"SELECT * FROM {_quote(name)}").fetchall())  # noqa: S608
            for name, columns in _trusted_tables(conn).items()
        }
        application_id = int(conn.execute("PRAGMA application_id").fetchone()[0])
        user_version = int(conn.execute("PRAGMA user_version").fetchone()[0])
    finally:
        conn.close()
    return _canonical(application_id, user_version, tables)


def _canonical(
    application_id: int, user_version: int, tables: Mapping[str, tuple[Any, Any]]
) -> bytes:
    """The canonical JSON of a database's structured content (``dump``)."""
    out: dict[str, Any] = {}
    for name, (columns, found) in tables.items():
        rows = [[_value(v) for v in row] for row in found]
        rows.sort(key=lambda r: json.dumps(r, sort_keys=True))
        out[name] = {"columns": list(columns), "rows": rows}
    doc = {
        "format": SNAPSHOT_FORMAT,
        "application_id": application_id,
        "user_version": user_version,
        "tables": out,
    }
    return json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()


def dump_verified(journal: VerifiedJournalSnapshot) -> bytes:
    """D123 (W62 3.4, D-3): ``dump`` of a C5 snapshot -- the same canonical
    form, read only through C5's ``tables`` (no path, no file)."""
    t = journal.tables()
    return _canonical(t.application_id, t.user_version, t.tables)


def _checked(v: Any) -> Any:
    """One exported cell: only the plain SQLite value types, bounded."""
    if v is None or isinstance(v, float):
        return v
    if isinstance(v, bool):
        raise P1EvidenceError("a malformed field (a boolean)")
    if isinstance(v, int):
        if v.bit_length() > _MAX_INT_BITS:
            raise P1EvidenceError("a malformed field (an integer out of range)")
        return v
    if isinstance(v, str):
        if len(v) > _MAX_TEXT:
            raise P1EvidenceError("a malformed field (a text out of range)")
        return v
    if isinstance(v, dict) and set(v) == {"hex"} and isinstance(v["hex"], str):
        try:
            return bytes.fromhex(v["hex"])
        except ValueError as exc:
            raise P1EvidenceError("a malformed field (bytes)") from exc
    raise P1EvidenceError("a malformed field")


def from_dump(text: bytes, dest: Path, tenant_id: str) -> P1Snapshot:
    """D74 (D73-04): a snapshot rebuilt from its exported STRUCTURED data.
    The database is created only from the product's own fixed schema
    (``SCHEMA_DDL``) and application id and version; the exported tables
    must be exactly the schema's tables with exactly its columns; every
    cell is a bounded plain value; rows are inserted with parameterized
    statements into the schema's own (quoted) identifiers. No exported text
    is ever executed. Unknown tables, malformed fields, a missing table or
    a text that does not rebuild to itself are refused."""
    from agent_core.adapters.sqlite_journal import (
        APPLICATION_ID,
        JOURNAL_SCHEMA_VERSION,
        SCHEMA_DDL,
    )

    if len(text) > MAX_SNAPSHOT_BYTES:
        raise P1EvidenceError("the journal snapshot is larger than its bound")
    if nesting_depth(text, MAX_SNAPSHOT_DEPTH) > MAX_SNAPSHOT_DEPTH:
        raise P1EvidenceError("the journal snapshot is nested deeper than its bound")
    try:
        doc = json.loads(text)
    except (ValueError, UnicodeDecodeError, RecursionError) as exc:
        raise P1EvidenceError("the journal snapshot is not structured data") from exc
    if not isinstance(doc, dict) or set(doc) != {
        "format",
        "application_id",
        "user_version",
        "tables",
    }:
        raise P1EvidenceError("the journal snapshot is not a snapshot document")
    if doc["format"] != SNAPSHOT_FORMAT:
        raise P1EvidenceError("an unknown snapshot format")
    if (doc["application_id"], doc["user_version"]) != (APPLICATION_ID, JOURNAL_SCHEMA_VERSION):
        raise P1EvidenceError("the snapshot is not of this journal's version")
    tables = doc["tables"]
    if not isinstance(tables, dict):
        raise P1EvidenceError("the snapshot's tables are malformed")
    conn = sqlite3.connect(dest)
    try:
        for ddl in SCHEMA_DDL:  # the product's fixed schema, never the export's
            conn.execute(ddl)
        conn.execute(f"PRAGMA application_id = {int(APPLICATION_ID)}")
        conn.execute(f"PRAGMA user_version = {int(JOURNAL_SCHEMA_VERSION)}")
        trusted = _trusted_tables(conn)
        if set(tables) != set(trusted):
            unknown, absent = sorted(set(tables) - set(trusted)), sorted(set(trusted) - set(tables))
            raise P1EvidenceError(f"unknown tables {unknown} or incomplete snapshot {absent}")
        total = 0
        for name, columns in trusted.items():
            part = tables[name]
            if not isinstance(part, dict) or set(part) != {"columns", "rows"}:
                raise P1EvidenceError(f"table {name}: malformed")
            if part["columns"] != list(columns):
                raise P1EvidenceError(f"table {name}: not the schema's columns")
            rows = part["rows"]
            if not isinstance(rows, list):
                raise P1EvidenceError(f"table {name}: malformed rows")
            total += len(rows)
            if total > _MAX_ROWS:
                raise P1EvidenceError("the snapshot has more rows than its bound")
            sql = (
                f"INSERT INTO {_quote(name)} ({', '.join(_quote(c) for c in columns)}) "  # noqa: S608
                f"VALUES ({', '.join('?' for _ in columns)})"
            )
            for row in rows:
                if not isinstance(row, list) or len(row) != len(columns):
                    raise P1EvidenceError(f"table {name}: a malformed row")
                conn.execute(sql, [_checked(v) for v in row])
        conn.commit()
    except sqlite3.Error as exc:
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


def reconstruct_verified(
    journal: VerifiedJournalSnapshot, snapshot: P1Snapshot, attempt_id: str
) -> P1Record:
    """D123 (W62 U6): ``reconstruct`` over the C5 snapshot of the verified
    image (the C6 lease's ``journal``): the image's canonical dump must be
    the identified snapshot (its digest), then the same reading. Never a
    path, a copy or a file. Raises ``P1EvidenceError``."""
    try:
        text = dump_verified(journal)
    except Exception as exc:
        raise P1EvidenceError(f"the journal snapshot does not verify: {exc}") from exc
    if not hmac.compare_digest(hashlib.sha256(text).hexdigest(), str(snapshot.digest)):
        raise P1EvidenceError("the journal snapshot is not the identified one (tampered)")
    return _read(journal, snapshot, attempt_id)


def _read(
    journal: SqliteJournal | VerifiedJournalSnapshot, snapshot: P1Snapshot, attempt_id: str
) -> P1Record:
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
