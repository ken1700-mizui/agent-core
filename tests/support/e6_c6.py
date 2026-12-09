"""D115 (W-C2): the minimal C6 -- the verified bytes are used inside one process.

A test-side support module (OD-87-7(a)); nothing under ``src/`` imports it and
the formal acceptance path does not use it yet (that re-wiring is W-C3).
It enforces W49 2.3 stages 1-13 as ONE linear path in the authority's
process, without stage 6's memfd (OD-87-3 option A: the verified data stay
immutable ``bytes`` in this process) and without any cross-process part
(H-14):

1.  the trusted launcher stands behind the anchor and the launch (C6-D);
2.  C6-A accounting and deadline are set up BEFORE anything is acquired;
3.  the source is claimed (C6-A ownership) and its lock is taken with C3
    ``acquire_lock_at`` from the retained ``dir_fd``; the lock is the
    retained inventory's lock inode ``(st_dev, st_ino)``;
4.  provenance: the journal images are inventoried, no WAL sidecar is, and
    the expected heads come only from the trusted launcher's operation
    record: the ``p1_journal_head`` rows of THIS launch, which the authority
    wrote after the run from the P1 journal it read itself (D116, W3; the
    D115 decision 1 changes D95 7.2 stage 4, which took them from the DS
    record: the real DS never sees the P1 journal, and a head written into
    the DS record by P1 or P2 would be the judged side declaring its own
    result). A missing row, a row of another launch or a record that does
    not verify is ``E6_C6_PROVENANCE``;
5.  every file is read with C2 ``read_at`` (bounded by its inventoried size,
    each read approved by the budget first) into a provisional acquisition
    that no consumer ever receives;
6.  (in place of the memfd) the bytes' SHA-256 and size equal the inventory,
    and every journal image is WAL-free (header bytes 18/19 == 1);
7.  the directory listing equals the inventory plus the lock: nothing
    missing, nothing extra (S-C6-12);
8.  C1 ``verify_bytes``, C4 ``verify_diagnostic_bytes`` and C5
    ``open_verified_bytes`` verify the same bytes; every one must have run
    and passed (S-C6-14); each journal head equals the confirmed head;
9.  ``VerifiedEvidence`` (bytes and digests, no path) is issued, MACed with
    the launcher anchor's key;
10-11. one consumption, atomically with the lease start; a second or
    concurrent one is refused at once (OD-87-9). The use reads only the
    evidence's bytes: no path is reopened;
12. before release the source is re-read with C2 (same inode) and the
    digests compared: a detection layer (OD-87-5);
13. the lease ends, the disposal authority is taken (C6-A), the lock is
    released, and only a CONFIRMED cleanup releases the claim and allows
    ACCEPTED; otherwise ``CLEANUP_INCOMPLETE`` and a refusal (no retry).

All values (limits, deadlines, keys) are injected and synthetic: none is an
approved production value (OD-87-10). The DS writes no ``p1_journal_head``
event (D117, the D116 decision 2: neither do the synthetic fixtures); one
that the judged side writes is NOT read (D116, W3). Process-local object identity is not OS
isolation: same-UID and in-process tampering are out of scope (N1-12).
"""

from __future__ import annotations

import enum
import hashlib
import hmac
import itertools
import json
import os
import re
import threading
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Final, NoReturn

from agent_core.adapters.sqlite_journal import SqliteJournal, VerifiedJournalSnapshot
from agent_core.types.ids import TenantId
from agent_core_supervisor.diagnostic import RequiredObservation, verify_diagnostic_bytes
from agent_core_supervisor.record import (
    AcquiredBytes,
    FileIdentity,
    OwnershipPolicy,
    RecordLock,
    SupervisorRecord,
    acquire_lock_at,
    read_at,
)
from prototypes.c6_foundation.foundation import (
    AcquisitionPolicy,
    Budget,
    ClaimStatus,
    Clock,
    DeadlineExpired,
    DuplicateOwnership,
    FoundationError,
    OwnershipRegistry,
    OwnershipToken,
    Purpose,
    ReservationHandle,
    Resource,
)
from support import e6_launcher as launchers

_HEX64: Final = re.compile(r"[0-9a-f]{64}")
_HEAD_HASH: Final = re.compile(r"sha256:[0-9a-f]{64}")  # the journal's Digest form
_MAC_DOMAIN: Final = b"agent-core/e6-c6-verified-evidence/v1\x00"
_MINT: Final = object()
_SERIALS = itertools.count(1)


class State(enum.Enum):
    """D95 7.3 (stage 6 / SEALED is not used: OD-87-3 option A)."""

    INPUT_ACCEPTED = "input_accepted"  # stage 1
    BUDGETED = "budgeted"  # stage 2
    SOURCE_RETAINED = "source_retained"  # stage 3
    PROVENANCE_BOUND = "provenance_bound"  # stage 4
    ACQUIRED = "acquired"  # stage 5 (and 6 in place)
    BOUND = "bound"  # stage 7
    VERIFIED = "verified"  # stage 8
    ISSUED = "issued"  # stage 9
    LEASED = "leased"  # stage 10
    IN_USE = "in_use"  # stage 11
    POST_VERIFIED = "post_verified"  # stage 12
    DISPOSING = "disposing"  # stage 13
    DISPOSED = "disposed"
    CLEANUP_INCOMPLETE = "cleanup_incomplete"
    FAILED = "failed"
    ACCEPTED = "accepted"
    REJECTED = "rejected"


_S = State
TRANSITIONS: Final[Mapping[State | None, frozenset[State]]] = MappingProxyType({
    None: frozenset({_S.INPUT_ACCEPTED, _S.FAILED}),
    _S.INPUT_ACCEPTED: frozenset({_S.BUDGETED, _S.FAILED}),
    _S.BUDGETED: frozenset({_S.SOURCE_RETAINED, _S.FAILED}),
    _S.SOURCE_RETAINED: frozenset({_S.PROVENANCE_BOUND, _S.FAILED}),
    _S.PROVENANCE_BOUND: frozenset({_S.ACQUIRED, _S.FAILED}),
    _S.ACQUIRED: frozenset({_S.BOUND, _S.FAILED}),
    _S.BOUND: frozenset({_S.VERIFIED, _S.FAILED}),
    _S.VERIFIED: frozenset({_S.ISSUED, _S.FAILED}),
    _S.ISSUED: frozenset({_S.LEASED, _S.FAILED}),
    _S.LEASED: frozenset({_S.IN_USE, _S.FAILED}),
    _S.IN_USE: frozenset({_S.POST_VERIFIED, _S.FAILED}),
    _S.POST_VERIFIED: frozenset({_S.DISPOSING}),
    _S.FAILED: frozenset({_S.DISPOSING}),
    _S.DISPOSING: frozenset({_S.DISPOSED, _S.CLEANUP_INCOMPLETE}),
    _S.DISPOSED: frozenset({_S.ACCEPTED, _S.REJECTED}),
    _S.CLEANUP_INCOMPLETE: frozenset({_S.REJECTED}),
    _S.ACCEPTED: frozenset(),
    _S.REJECTED: frozenset(),
})  # fmt: skip


class C6RefusedError(Exception):
    """A refusal with its code (``E6_C6_*``) and, when the pipeline ended,
    its ``Outcome``."""

    def __init__(self, code: str, detail: str, outcome: Outcome | None = None) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail
        self.outcome = outcome


def _released(lock: RecordLock) -> bool:
    """The lock's state, read anew (after a ``release``)."""
    return lock.released


def _reason(exc: BaseException) -> str:
    if isinstance(exc, C6RefusedError):
        return str(exc)
    return f"E6_C6_ERROR: {type(exc).__name__}: {exc}"


def _no_copy(what: str) -> Callable[..., NoReturn]:
    def refuse(*_: object) -> NoReturn:
        raise TypeError(f"a {what} is never copied or serialized")

    return refuse


# ---------------------------------------------------------------- trusted inputs


@dataclass(frozen=True)
class InventoryEntry:
    """One retained file: its size and SHA-256 (D85-A)."""

    size: int
    sha256: str

    def __post_init__(self) -> None:
        if type(self.size) is not int or self.size < 0:
            raise ValueError("the size is a non-negative int")
        if type(self.sha256) is not str or not _HEX64.fullmatch(self.sha256):
            raise ValueError("the digest is a lowercase SHA-256")


@dataclass(frozen=True)
class RetainedInventory:
    """The authority's retained inventory (trusted): the files, the retained
    directory's identity and the lock inode."""

    entries: Mapping[str, InventoryEntry]
    directory: FileIdentity
    lock: FileIdentity

    def __post_init__(self) -> None:
        entries = dict(self.entries)
        for name, entry in entries.items():
            if type(name) is not str or type(entry) is not InventoryEntry:
                raise TypeError("the inventory maps names to InventoryEntry")
        if type(self.directory) is not FileIdentity or type(self.lock) is not FileIdentity:
            raise TypeError("the directory and the lock are FileIdentity")
        object.__setattr__(self, "entries", MappingProxyType(entries))


@dataclass(frozen=True)
class JournalEntry:
    name: str
    tenant: str


@dataclass(frozen=True)
class Layout:
    """The DS layout of the retained directory: ``<record>``, ``.head``,
    ``.diag``, ``.diag.head``, ``.lock``, the journal images, and (D125b-1)
    the authority's run-values material file when one is named."""

    record: str
    journals: tuple[JournalEntry, ...]
    material: str | None = None

    def __post_init__(self) -> None:
        if not self.journals or any(type(j) is not JournalEntry for j in self.journals):
            raise TypeError("the layout names at least one JournalEntry")
        if self.material is not None:
            m = self.material
            if type(m) is not str or not m or m in (".", "..") or "/" in m or "\x00" in m:
                raise TypeError("the material file is one plain name")
            r = self.record
            taken = {r, r + ".head", r + ".diag", r + ".diag.head", r + ".lock"}
            taken.update(j.name for j in self.journals)
            if m in taken:
                raise TypeError("the material file collides with a layout file")

    @property
    def lock(self) -> str:
        return self.record + ".lock"

    def files(self) -> tuple[str, ...]:
        r = self.record
        names = (r, r + ".head", r + ".diag", r + ".diag.head", *(j.name for j in self.journals))
        return names if self.material is None else (*names, self.material)


@dataclass(frozen=True)
class DiagnosticQuery:
    scope: str
    required: tuple[RequiredObservation, ...]
    approved_empty: bool = False
    run_id: str = ""


@dataclass(frozen=True)
class Limits:
    """Synthetic bounds of C1, C4, C5 and the listing (not approved values)."""

    max_record_bytes: int
    max_head_bytes: int
    max_lines: int
    max_diagnostic_bytes: int
    max_required: int
    max_journal_bytes: int
    max_entries: int


@dataclass(frozen=True, eq=False)
class Config:
    """What the authority injects: none of it comes from the evidence."""

    ownership: OwnershipPolicy
    limits: Limits
    record_key: bytes
    diagnostic_key: bytes
    query: DiagnosticQuery
    acquisition: AcquisitionPolicy
    clock: Clock
    registry: OwnershipRegistry


@dataclass(frozen=True)
class Outcome:
    accepted: bool
    state: State
    reason: str
    result: Any
    history: tuple[State, ...]
    cleanup_confirmed: bool


# ---------------------------------------------------------------- the acquisition


class _Provisional:
    """Stage 5's provisional acquisition: held by the pipeline only, never
    handed to a consumer, dropped at issuance."""

    __slots__ = ("_got",)

    def __init__(self) -> None:
        self._got: dict[str, AcquiredBytes] = {}

    def put(self, name: str, got: AcquiredBytes) -> None:
        self._got[name] = got

    def items(self) -> Iterator[tuple[str, AcquiredBytes]]:
        return iter(tuple(self._got.items()))

    def data(self, name: str) -> bytes:
        return self._got[name].data


def _mac(key: bytes, launch_id: str, serial: int, digests: Mapping[str, str],
         record_id: str, heads: Mapping[str, tuple[str, int, str]]) -> str:  # fmt: skip
    body = json.dumps(
        {"launch": launch_id, "serial": serial, "digests": dict(digests),
         "record_id": record_id, "heads": {k: list(v) for k, v in heads.items()}},
        sort_keys=True, separators=(",", ":"),
    ).encode()  # fmt: skip
    return hmac.new(key, _MAC_DOMAIN + body, "sha256").hexdigest()


class VerifiedEvidence:
    """Stage 9: the verified bytes and their digests (no path), issued only
    by a pipeline after stages 1-8 and MACed with the launcher anchor's key."""

    __slots__ = ("_digests", "_events", "_heads", "_items", "_launch_id", "_mac",
                 "_pipeline", "_record_id", "_rows", "_serial")  # fmt: skip
    _digests: Mapping[str, str]
    _events: str
    _heads: Mapping[str, tuple[str, int, str]]
    _items: Mapping[str, bytes]
    _launch_id: str
    _mac: str
    _pipeline: Pipeline
    _record_id: str
    _rows: str
    _serial: int

    def __init__(self, *_: object, **__: object) -> None:
        raise TypeError("VerifiedEvidence is issued by a C6 pipeline only")

    @classmethod
    def _issue(cls, pipeline: Pipeline, key: bytes, **fields: Any) -> VerifiedEvidence:
        evidence = object.__new__(cls)
        for name, value in fields.items():
            object.__setattr__(evidence, "_" + name, value)
        object.__setattr__(evidence, "_pipeline", pipeline)
        object.__setattr__(evidence, "_mac", _mac(
            key, evidence._launch_id, evidence._serial, evidence._digests,
            evidence._record_id, evidence._heads,
        ))  # fmt: skip
        return evidence

    def __setattr__(self, name: str, value: object) -> NoReturn:
        raise AttributeError("VerifiedEvidence is immutable")

    def __delattr__(self, name: str) -> NoReturn:
        raise AttributeError("VerifiedEvidence is immutable")

    __copy__ = __deepcopy__ = __reduce_ex__ = _no_copy("VerifiedEvidence")

    @property
    def launch_id(self) -> str:
        return self._launch_id

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(self._digests)

    def digest(self, name: str) -> str:
        return self._digests[name]

    def __repr__(self) -> str:
        return f"VerifiedEvidence({self._launch_id!r}, {len(self._items)} files)"


class Lease:
    """Stages 10-11: the one consumption's view of the evidence. Every access
    is refused once the lease ended (after stage 12)."""

    __slots__ = ("_active", "_evidence", "_guard", "_open", "_pipeline")
    _active: bool
    _evidence: VerifiedEvidence
    _guard: threading.Lock
    _open: list[VerifiedJournalSnapshot]
    _pipeline: Pipeline

    def __init__(self, *_: object, **__: object) -> None:
        raise TypeError("a Lease is started by a C6 consumption only")

    @classmethod
    def _start(cls, pipeline: Pipeline, evidence: VerifiedEvidence) -> Lease:
        lease = object.__new__(cls)
        lease._pipeline, lease._evidence = pipeline, evidence
        lease._guard, lease._open, lease._active = threading.Lock(), [], True
        return lease

    __copy__ = __deepcopy__ = __reduce_ex__ = _no_copy("Lease")

    def _live(self) -> VerifiedEvidence:
        with self._guard:
            if not self._active:
                raise C6RefusedError("E6_C6_LEASE_ENDED", "the lease has ended")
            return self._evidence

    @property
    def active(self) -> bool:
        with self._guard:
            return self._active

    @property
    def record_id(self) -> str:
        return self._live()._record_id

    def bytes(self, name: str) -> bytes:
        return self._live()._items[name]

    def digest(self, name: str) -> str:
        return self._live()._digests[name]

    def events(self) -> list[dict[str, Any]]:
        """The C1-verified DS events (a fresh copy on every call)."""
        events: list[dict[str, Any]] = json.loads(self._live()._events)
        return events

    def diagnostic_rows(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = json.loads(self._live()._rows)
        return rows

    def journal_head(self, name: str) -> tuple[str, int, str]:
        return self._live()._heads[name]

    @contextmanager
    def journal(self, name: str) -> Iterator[VerifiedJournalSnapshot]:
        """C5 over the verified image, only while the lease is active (S-C6-10);
        closed when the block ends, or at the latest when the lease ends."""
        evidence = self._live()
        self._pipeline._approve(Resource.SQLITE_UNITS, 1)
        snap = SqliteJournal.open_verified_bytes(
            evidence._items[name], max_bytes=self._pipeline._config.limits.max_journal_bytes
        )
        with self._guard:
            if not self._active:
                snap.close()
                raise C6RefusedError("E6_C6_LEASE_ENDED", "the lease has ended")
            self._open.append(snap)
        try:
            yield snap
        finally:
            snap.close()

    def _end(self) -> list[str]:
        """Ends the lease once; closes every snapshot still open. Returns the
        problems (an unclosed snapshot is an unconfirmed cleanup)."""
        with self._guard:
            self._active = False
            snaps, self._open = self._open, []
        problems: list[str] = []
        for snap in snaps:
            try:
                snap.close()
            except Exception as exc:  # noqa: BLE001 -- recorded as a cleanup problem (CLEANUP_INCOMPLETE), never swallowed
                problems.append(f"a journal snapshot did not close: {exc}")
            if not snap.closed:
                problems.append("a journal snapshot is still open")
        return problems


# ---------------------------------------------------------------- the pipeline


class Pipeline:
    """One verification of one retained source, stages 1-13, in this process.

    ``verify()`` runs stages 1-9 and returns the ``VerifiedEvidence``;
    ``consume(evidence, use)`` runs stages 10-13 and returns the ``Outcome``
    (``use(lease)``'s result only when ACCEPTED); ``abandon()`` disposes an
    issued, unconsumed pipeline. Any failure disposes and refuses; an
    ``Exception`` becomes ``C6RefusedError`` (with the ``Outcome``), a
    ``BaseException`` propagates after the disposal. The ``dir_fd`` is
    borrowed: the pipeline never closes it."""

    __slots__ = (
        "_anchor", "_budget", "_checks", "_claim_committed", "_config", "_consumed", "_copy",
        "_digests", "_dir_fd", "_events", "_evidence", "_expected", "_failure", "_gate",
        "_head_image", "_heads", "_history", "_identities", "_inventory", "_launch", "_layout",
        "_lease", "_lock",
        "_outcome", "_post_ok", "_provisional", "_record_id", "_result", "_rows", "_state",
        "_token", "_trace",
    )  # fmt: skip

    def __init__(
        self,
        anchor: object,
        launch: object,
        dir_fd: int,
        inventory: RetainedInventory,
        layout: Layout,
        config: Config,
    ) -> None:
        if type(dir_fd) is not int or dir_fd < 0:
            raise TypeError("the retained directory is an open descriptor (int)")
        if type(inventory) is not RetainedInventory or type(layout) is not Layout:
            raise TypeError("a RetainedInventory and a Layout are required")
        if type(config) is not Config:
            raise TypeError("a Config is required")
        self._anchor, self._launch, self._dir_fd = anchor, launch, dir_fd
        self._inventory, self._layout, self._config = inventory, layout, config
        self._gate = threading.Lock()  # never waited for (OD-87-9)
        self._state: State | None = None
        self._history: list[State] = []
        self._trace: list[str] = []
        self._budget: Budget | None = None
        self._copy: ReservationHandle | None = None
        self._token: OwnershipToken | None = None
        self._claim_committed = False
        self._lock: RecordLock | None = None
        self._provisional: _Provisional | None = None
        self._digests: dict[str, str] = {}
        self._identities: dict[str, FileIdentity] = {}
        self._checks: set[str] = set()
        self._record_id = ""
        self._events = "[]"
        self._rows = "[]"
        self._heads: dict[str, tuple[str, int, str]] = {}
        self._expected: dict[str, tuple[str, int, str]] = {}  # stage 4 (W3)
        self._head_image = b""  # stage 4 (D118 addendum): the image the head was computed on
        self._evidence: VerifiedEvidence | None = None
        self._lease: Lease | None = None
        self._consumed = False
        self._post_ok = False
        self._failure: str | None = None
        self._result: Any = None
        self._outcome: Outcome | None = None

    __copy__ = __deepcopy__ = __reduce_ex__ = _no_copy("C6 pipeline")

    # ------------------------------------------------------------ views

    @property
    def state(self) -> State | None:
        return self._state

    @property
    def history(self) -> tuple[State, ...]:
        return tuple(self._history)

    @property
    def trace(self) -> tuple[str, ...]:
        return tuple(self._trace)

    @property
    def budget(self) -> Budget | None:
        return self._budget

    @property
    def outcome(self) -> Outcome | None:
        return self._outcome

    # ------------------------------------------------------------ the table

    def _move(self, target: State, outcome: Outcome | None = None) -> None:
        if target not in TRANSITIONS.get(self._state, frozenset()):
            raise C6RefusedError("E6_C6_STATE", f"{self._state} -> {target} is not in the table")
        if target is State.ACCEPTED and not (
            self._post_ok and self._failure is None and State.POST_VERIFIED in self._history
        ):
            raise C6RefusedError("E6_C6_STATE", "ACCEPTED needs a successful stage 12")
        if outcome is not None:
            # D122 (P119 #3): the last move and the outcome in one statement
            # (no line between them, no call): an interruption sees both or
            # neither -- never ACCEPTED with no outcome (``_cut_short`` would
            # make one not accepted).
            self._state, self._history, self._outcome = target, [*self._history, target], outcome
            return
        self._state = target
        self._history.append(target)

    # ------------------------------------------------------------ accounting

    def _approve(self, resource: Resource, amount: int, purpose: Purpose = Purpose.WORK) -> None:
        """Account ``amount`` before the operation it approves (S-C6-20)."""
        budget = self._budget
        if budget is None:
            raise C6RefusedError("E6_C6_BUDGET", "no accounting was set up")
        try:
            budget.spend(resource, amount, purpose)
        except DeadlineExpired as exc:
            raise C6RefusedError("E6_C6_DEADLINE", f"{resource.value}: {exc}") from exc
        except FoundationError as exc:
            raise C6RefusedError("E6_C6_BUDGET", f"{resource.value}: {exc}") from exc

    def _read(self, name: str, size: int, expected: FileIdentity | None = None) -> AcquiredBytes:
        """One C2 read, approved first and settled after (C6-A)."""
        budget = self._budget
        assert budget is not None
        amount = max(size, 1)
        try:
            handle = budget.reserve(Resource.READ_BYTES, amount)
            budget.begin(handle)
        except DeadlineExpired as exc:
            raise C6RefusedError("E6_C6_DEADLINE", f"reading {name}: {exc}") from exc
        except FoundationError as exc:
            raise C6RefusedError("E6_C6_BUDGET", f"reading {name}: {exc}") from exc
        got: AcquiredBytes | None = None
        try:
            got = read_at(
                self._dir_fd, name, name, limit=amount, policy=self._config.ownership,
                expected=expected, dir_identity=self._inventory.directory,
            )  # fmt: skip
            budget.settle(handle, len(got.data))
        except BaseException as exc:
            budget.abandon(handle, None if got is None else len(got.data))
            if isinstance(exc, Exception):
                raise C6RefusedError("E6_C6_ACQUIRE", f"{name}: {exc}") from exc
            raise
        return got

    # ------------------------------------------------------------ stages 1-9

    def verify(self) -> VerifiedEvidence:
        if not self._gate.acquire(blocking=False):
            raise C6RefusedError("E6_C6_BUSY", "another operation of this pipeline is running")
        try:
            if self._state is not None:
                raise C6RefusedError("E6_C6_STATE", "a pipeline verifies once")
            try:
                self._stage1()
                self._stage2()
                self._stage3()
                self._stage4()
                self._stage5()
                self._stage6()
                self._stage7()
                self._stage8()
                return self._stage9()
            except BaseException as exc:
                self._fail(exc)
                self._dispose()
                if isinstance(exc, Exception):
                    if isinstance(exc, C6RefusedError):
                        raise C6RefusedError(exc.code, exc.detail, self._outcome) from exc
                    raise C6RefusedError("E6_C6_ERROR", _reason(exc), self._outcome) from exc
                raise
        finally:
            self._gate.release()

    def _stage1(self) -> None:
        """The trusted launcher stands behind the anchor and the launch."""
        anchor = self._anchor
        if type(anchor) is not launchers.LauncherAnchor:
            raise C6RefusedError("E6_C6_LAUNCH", "the anchor is not a trusted launcher anchor")
        problem = launchers.launch_problem(anchor, self._launch)
        if problem:
            raise C6RefusedError("E6_C6_LAUNCH", problem)
        self._trace.append("launch")
        self._move(State.INPUT_ACCEPTED)

    def _stage2(self) -> None:
        """C6-A accounting and the deadline, before any acquisition."""
        acquisition = self._config.acquisition
        if acquisition.cleanup_reserve[Resource.SCANS] < 1:
            raise C6RefusedError(
                "E6_C6_BUDGET", "no cleanup reserve: the disposal could not be approved"
            )
        budget = Budget(acquisition, self._config.clock)
        self._budget = budget
        if budget.expired():
            raise C6RefusedError("E6_C6_DEADLINE", "the deadline passed before the start")
        total = sum(e.size for e in self._inventory.entries.values())
        try:
            budget.check_ceiling(Resource.TRAVERSAL_DEPTH, 1)  # one flat directory
            self._copy = budget.reserve(Resource.WRITE_COPY_BYTES, max(total, 1))
        except DeadlineExpired as exc:
            raise C6RefusedError("E6_C6_DEADLINE", f"the evidence assembly: {exc}") from exc
        except FoundationError as exc:
            raise C6RefusedError("E6_C6_BUDGET", f"the evidence assembly: {exc}") from exc
        self._trace.append("budget")
        self._move(State.BUDGETED)

    def _stage3(self) -> None:
        """The source claim (C6-A) and the lock (C3) on the retained inode."""
        inv, registry = self._inventory, self._config.registry
        try:
            here = FileIdentity.of(os.fstat(self._dir_fd))
        except OSError as exc:
            raise C6RefusedError("E6_C6_SOURCE", f"the retained directory: {exc}") from exc
        if here != inv.directory:
            raise C6RefusedError("E6_C6_SOURCE", "the descriptor is not the retained directory")
        token = registry.prepare_claim(f"e6-retained:{here.dev}:{here.ino}", self)
        self._token = token  # kept BEFORE the commit (C6-A): recoverable by status
        self._trace.append("claim_prepared")
        try:
            registry.commit_claim(token, self)
        except DuplicateOwnership as exc:
            self._token = None
            raise C6RefusedError(
                "E6_C6_SOURCE",
                f"the source is claimed by another pipeline (DuplicateOwnership: {exc})",
            ) from exc
        self._trace.append("claim_committed")
        self._claim_committed = True
        try:
            self._lock = acquire_lock_at(
                self._dir_fd, self._layout.record, policy=self._config.ownership,
                expected=inv.lock, dir_identity=inv.directory,
            )  # fmt: skip
        except Exception as exc:
            raise C6RefusedError("E6_C6_SOURCE", f"the lock: {exc}") from exc
        if self._lock.identity != inv.lock:
            raise C6RefusedError("E6_C6_SOURCE", "the lock is not the retained lock inode")
        self._trace.append("lock")
        self._move(State.SOURCE_RETAINED)

    def _stage4(self) -> None:
        """Provenance (OD-87-8): the images are inventoried, no WAL sidecar
        is, and the expected heads are the launcher's confirmed heads of this
        launch (D116, W3). D118 addendum: exactly one confirmed head (a launch
        has one), and the image the authority computed it on (kept by the
        launcher) is taken with it; stage 8 compares and verifies that image."""
        entries = self._inventory.entries
        if self._layout.record not in entries:
            raise C6RefusedError("E6_C6_PROVENANCE", "the DS record is not in the inventory")
        for journal in self._layout.journals:
            if journal.name not in entries:
                raise C6RefusedError("E6_C6_PROVENANCE", f"{journal.name} is not in the inventory")
            for suffix in ("-wal", "-shm", "-journal"):
                if journal.name + suffix in entries:
                    raise C6RefusedError(
                        "E6_C6_PROVENANCE", f"{journal.name}{suffix}: a sidecar is not a snapshot"
                    )
        anchor = self._anchor
        assert type(anchor) is launchers.LauncherAnchor
        try:
            rows = launchers.journal_head_rows(anchor, self._launch)
        except launchers.RecordError as exc:
            raise C6RefusedError("E6_C6_PROVENANCE", f"the launcher's record: {exc}") from exc
        self._expected = self._expected_heads(rows)
        try:
            self._head_image = launchers.journal_head_image(anchor, self._launch)
        except launchers.RecordError as exc:
            raise C6RefusedError("E6_C6_PROVENANCE", f"the launcher's image: {exc}") from exc
        self._trace.append("provenance")
        self._move(State.PROVENANCE_BOUND)

    def _stage5(self) -> None:
        """C2 bounded reads into the provisional acquisition."""
        provisional = _Provisional()
        for name in self._layout.files():
            entry = self._inventory.entries.get(name)
            if entry is None:
                raise C6RefusedError("E6_C6_INVENTORY", f"{name} is not in the retained inventory")
            provisional.put(name, self._read(name, entry.size))
        self._provisional = provisional
        self._trace.append("acquired")
        self._move(State.ACQUIRED)

    def _stage6(self) -> None:
        """In place of the memfd: the immutable bytes equal the inventory, and
        every journal image is WAL-free (rollback-journal header)."""
        provisional = self._provisional
        assert provisional is not None
        digests: dict[str, str] = {}
        for name, got in provisional.items():
            entry = self._inventory.entries[name]
            digest = hashlib.sha256(got.data).hexdigest()
            if len(got.data) != entry.size or not hmac.compare_digest(digest, entry.sha256):
                raise C6RefusedError(
                    "E6_C6_DIGEST", f"{name} does not match the retained inventory"
                )
            digests[name] = digest
            self._identities[name] = got.identity
        for journal in self._layout.journals:
            if provisional.data(journal.name)[18:20] != b"\x01\x01":
                raise C6RefusedError("E6_C6_PROVENANCE", f"{journal.name} is not a WAL-free image")
        self._digests = digests
        self._trace.append("digests")

    def _list(self) -> set[str]:
        limit = self._config.limits.max_entries
        self._approve(Resource.SCANS, 1)
        names: list[str] = []
        with os.scandir(self._dir_fd) as entries:
            for entry in entries:
                names.append(entry.name)
                if len(names) > limit:
                    raise C6RefusedError("E6_C6_INVENTORY", f"more than {limit} entries")
        self._approve(Resource.INVENTORY_ENTRIES, max(len(names), 1))
        return set(names)

    def _stage7(self) -> None:
        """The inventory binding: nothing missing, nothing extra."""
        expected = set(self._layout.files())
        if set(self._inventory.entries) != expected:
            raise C6RefusedError("E6_C6_INVENTORY", "the inventory is not the layout")
        try:
            listed = self._list()
        except OSError as exc:
            raise C6RefusedError("E6_C6_INVENTORY", f"the listing: {exc}") from exc
        expected.add(self._layout.lock)
        missing, extra = sorted(expected - listed), sorted(listed - expected)
        if missing or extra:
            raise C6RefusedError("E6_C6_INVENTORY", f"missing {missing}, extra {extra}")
        self._trace.append("inventory")
        self._move(State.BOUND)

    def _expected_heads(self, rows: tuple[dict[str, Any], ...]) -> dict[str, tuple[str, int, str]]:
        """The trusted expected heads: the launcher's confirmed rows of this
        launch only (W3), one per journal of the layout."""
        found: dict[str, tuple[str, int, str]] = {}
        for event in rows:
            if type(event) is not dict or event.get("op") != launchers.JOURNAL_HEAD_OP:
                continue
            journal, tenant = event.get("journal"), event.get("tenant")
            seq, digest = event.get("tenant_seq"), event.get("head_hash")
            if not (
                type(journal) is str
                and type(tenant) is str
                and type(seq) is int
                and seq >= 0
                and type(digest) is str
                and _HEAD_HASH.fullmatch(digest) is not None
            ):
                raise C6RefusedError(
                    "E6_C6_PROVENANCE",
                    "a malformed confirmed journal head in the launcher's record",
                )
            if journal in found:
                raise C6RefusedError("E6_C6_PROVENANCE", f"two confirmed heads of {journal}")
            found[journal] = (tenant, seq, digest)
        names = {j.name for j in self._layout.journals}
        if set(found) != names:
            raise C6RefusedError(
                "E6_C6_PROVENANCE",
                f"the launcher's confirmed heads {sorted(found)} are not {sorted(names)}",
            )
        if len(found) != 1:  # D118 addendum: one confirmed head per launch
            raise C6RefusedError(
                "E6_C6_PROVENANCE",
                f"not exactly one confirmed head of the launch: {sorted(found)}",
            )
        return found

    def _stage8(self) -> None:
        """C1, C4 and C5 on the same bytes; all must run and pass."""
        provisional, limits, config = self._provisional, self._config.limits, self._config
        assert provisional is not None
        record = self._layout.record
        try:
            record_id, events, partial = SupervisorRecord.verify_bytes(
                provisional.data(record), provisional.data(record + ".head"), config.record_key,
                max_record_bytes=limits.max_record_bytes, max_head_bytes=limits.max_head_bytes,
                max_lines=limits.max_lines,
            )  # fmt: skip
        except Exception as exc:
            raise C6RefusedError("E6_C6_VERIFY", f"C1: {exc}") from exc
        if partial:
            raise C6RefusedError("E6_C6_VERIFY", "C1: the record ends with a partial line")
        self._checks.add("C1")
        self._trace.append("C1")
        query = config.query
        verdict = verify_diagnostic_bytes(
            provisional.data(record + ".diag"), provisional.data(record + ".diag.head"),
            config.diagnostic_key, record_id, query.scope,
            max_diagnostic_bytes=limits.max_diagnostic_bytes,
            max_head_bytes=limits.max_head_bytes, max_lines=limits.max_lines,
            max_required=limits.max_required, required=list(query.required),
            approved_empty=query.approved_empty, run_id=query.run_id,
        )  # fmt: skip
        if not verdict.complete or verdict.problems:
            raise C6RefusedError("E6_C6_VERIFY", f"C4: {list(verdict.problems)}")
        self._checks.add("C4")
        self._trace.append("C4")
        heads = self._expected  # stage 4: the launcher's confirmed heads (W3)
        for journal in self._layout.journals:
            # D118 addendum: the evidence journal is the very image the
            # authority computed the head on, and C5 runs on that image
            if not hmac.compare_digest(provisional.data(journal.name), self._head_image):
                raise C6RefusedError(
                    "E6_C6_PROVENANCE",
                    f"{journal.name}: not the image of the confirmed head",
                )
            self._approve(Resource.SQLITE_UNITS, 1)
            try:
                snap = SqliteJournal.open_verified_bytes(
                    self._head_image, max_bytes=limits.max_journal_bytes
                )
                try:
                    got = snap.verify_tenant(TenantId(journal.tenant))
                finally:
                    snap.close()
            except Exception as exc:
                raise C6RefusedError("E6_C6_VERIFY", f"C5 {journal.name}: {exc}") from exc
            tenant, seq, digest = heads[journal.name]
            if (
                got is None
                or tenant != journal.tenant
                or got.tenant_seq != seq
                or str(got.head_hash) != digest
            ):
                raise C6RefusedError(
                    "E6_C6_PROVENANCE", f"{journal.name}: the head is not the confirmed head"
                )
            self._heads[journal.name] = (tenant, seq, digest)
            self._checks.add("C5:" + journal.name)
            self._trace.append("C5:" + journal.name)
        required = {"C1", "C4", *("C5:" + j.name for j in self._layout.journals)}
        if self._checks != required:
            raise C6RefusedError("E6_C6_VERIFY", f"verification incomplete: {sorted(self._checks)}")
        self._record_id = record_id
        self._events = json.dumps(events, sort_keys=True)
        self._rows = json.dumps(list(verdict.rows), sort_keys=True, default=str)
        self._move(State.VERIFIED)

    def _stage9(self) -> VerifiedEvidence:
        """Issue the evidence: only now, only from the verified bytes."""
        provisional, budget, copy = self._provisional, self._budget, self._copy
        assert provisional is not None
        assert budget is not None
        assert copy is not None
        anchor = self._anchor
        assert type(anchor) is launchers.LauncherAnchor
        try:
            budget.begin(copy)  # the assembly, approved at stage 2, begins now
        except DeadlineExpired as exc:
            raise C6RefusedError("E6_C6_DEADLINE", f"the evidence assembly: {exc}") from exc
        items = {name: got.data for name, got in provisional.items()}
        evidence = VerifiedEvidence._issue(
            self, anchor.key, launch_id=getattr(self._launch, "launch_id", ""),
            serial=next(_SERIALS), items=MappingProxyType(items),
            digests=MappingProxyType(dict(self._digests)), record_id=self._record_id,
            events=self._events, rows=self._rows, heads=MappingProxyType(dict(self._heads)),
        )  # fmt: skip
        budget.settle(copy, sum(len(data) for data in items.values()))
        self._provisional = None  # dropped: the consumer never receives it
        self._evidence = evidence
        self._trace.append("issued")
        self._move(State.ISSUED)
        return evidence

    # ------------------------------------------------------------ stages 10-13

    def _check_evidence(self, evidence: object) -> VerifiedEvidence:
        if type(evidence) is not VerifiedEvidence or evidence is not self._evidence:
            raise C6RefusedError("E6_C6_EVIDENCE", "not the evidence this pipeline issued")
        anchor = self._anchor
        assert type(anchor) is launchers.LauncherAnchor
        # the anchor is live: consume checked it just before, under the gate
        # (D118, P115-I1)
        for name, data in evidence._items.items():
            if hashlib.sha256(data).hexdigest() != evidence._digests.get(name):
                raise C6RefusedError("E6_C6_EVIDENCE", f"{name} does not match its digest")
        if set(evidence._items) != set(evidence._digests):
            raise C6RefusedError("E6_C6_EVIDENCE", "the digests are not the items")
        mac = _mac(anchor.key, evidence._launch_id, evidence._serial, evidence._digests,
                   evidence._record_id, evidence._heads)  # fmt: skip
        if not hmac.compare_digest(mac, evidence._mac):
            raise C6RefusedError("E6_C6_EVIDENCE", "the evidence MAC does not verify")
        return evidence

    def consume(self, evidence: object, use: Callable[[Lease], Any]) -> Outcome:
        if not self._gate.acquire(blocking=False):
            raise C6RefusedError("E6_C6_BUSY", "another operation of this pipeline is running")
        try:
            if self._consumed:
                raise C6RefusedError("E6_C6_CONSUMED", "the evidence was already consumed")
            if self._state is not State.ISSUED:
                raise C6RefusedError("E6_C6_NOT_ISSUED", f"nothing is issued (state {self._state})")
            if type(evidence) is not VerifiedEvidence or evidence is not self._evidence:
                raise C6RefusedError("E6_C6_EVIDENCE", "not the evidence this pipeline issued")
            anchor = self._anchor
            assert type(anchor) is launchers.LauncherAnchor
            ended = launchers.anchor_problem(anchor)
            if ended:
                # D118 (P115-I1): the launcher behind this pipeline's own
                # evidence ended: it can never be consumed. Disposed now, not
                # left to the caller's abandon().
                refused = C6RefusedError("E6_C6_EVIDENCE", ended)
                self._consumed = True
                self._fail(refused)
                self._dispose()
                raise C6RefusedError(refused.code, refused.detail, self._outcome)
            checked = self._check_evidence(evidence)
            # one atomic step under the gate: consumed, and the lease started
            self._consumed = True
            self._lease = Lease._start(self, checked)
            self._trace.append("leased")
            self._move(State.LEASED)
            return self._use(use)
        except BaseException as exc:
            # D120 (P118 #5): an interruption once the evidence is consumed and
            # before its disposal began (around the lease's start, between the
            # use and stage 13): never left without an outcome, the lock, or
            # the claim's disposal (the pipeline cannot be abandoned any more).
            if self._consumed and self._outcome is None:
                self._fail(exc)
                self._dispose()
            raise
        finally:
            self._gate.release()

    def _use(self, use: Callable[[Lease], Any]) -> Outcome:
        lease = self._lease
        assert lease is not None
        try:
            self._move(State.IN_USE)
            try:
                result = use(lease)
            except Exception as exc:
                raise C6RefusedError("E6_C6_USE", f"{type(exc).__name__}: {exc}") from exc
            self._stage12()
            self._result = result  # D120 (P118 #5): inside, an interruption here is a failure
        except BaseException as exc:
            self._fail(exc)
            self._dispose()
            if not isinstance(exc, Exception):
                raise
            assert self._outcome is not None
            return self._outcome
        self._dispose()  # D118 (P115-C1): the lease ends inside stage 13
        assert self._outcome is not None
        return self._outcome

    def _stage12(self) -> None:
        """Before release: re-read the source with C2 (the same inodes) and
        compare the digests -- detection, not prevention (OD-87-5)."""
        lock = self._lock
        assert lock is not None
        try:
            if lock.released:
                raise C6RefusedError("E6_C6_POST_DIGEST", "the lock was released before stage 12")
            try:
                lock.verify_named(self._dir_fd, dir_identity=self._inventory.directory)
            except Exception as exc:
                raise C6RefusedError("E6_C6_POST_DIGEST", f"the lock: {exc}") from exc
            for name in self._layout.files():
                try:
                    got = self._read(
                        name, self._inventory.entries[name].size, self._identities[name]
                    )
                except C6RefusedError as exc:
                    if exc.code != "E6_C6_ACQUIRE":
                        raise
                    raise C6RefusedError("E6_C6_POST_DIGEST", exc.detail) from exc
                digest = hashlib.sha256(got.data).hexdigest()
                if not hmac.compare_digest(digest, self._digests[name]):
                    raise C6RefusedError("E6_C6_POST_DIGEST", f"{name} changed after verification")
        except BaseException:
            self._trace.append("post_verify_failed")
            raise
        self._post_ok = True
        self._trace.append("post_verified")
        self._move(State.POST_VERIFIED)

    def abandon(self) -> Outcome:
        """Dispose an issued evidence that will not be consumed (REJECTED)."""
        if not self._gate.acquire(blocking=False):
            raise C6RefusedError("E6_C6_BUSY", "another operation of this pipeline is running")
        try:
            if self._state is not State.ISSUED or self._consumed:
                raise C6RefusedError(
                    "E6_C6_STATE", "only an issued, unconsumed pipeline is abandoned"
                )
            self._consumed = True
            self._fail(C6RefusedError("E6_C6_ABANDONED", "the evidence was not consumed"))
            self._dispose()
            assert self._outcome is not None
            return self._outcome
        finally:
            self._gate.release()

    def _fail(self, exc: BaseException) -> None:
        if self._failure is None:
            self._failure = _reason(exc)
        self._trace.append("failed")
        if State.FAILED in TRANSITIONS.get(self._state, frozenset()):
            self._move(State.FAILED)

    def _end_lease(self) -> list[str]:
        lease = self._lease
        if lease is None or not lease.active:
            return []
        problems = lease._end()
        self._trace.append("lease_end")
        return problems

    def _unlock(self) -> None:
        lock = self._lock
        assert lock is not None
        lock.release()
        if not lock.released:
            raise C6RefusedError("E6_C6_CLEANUP_INCOMPLETE", "the lock is not released")
        self._trace.append("unlock")

    def _claim_held(self) -> bool:
        """Whether this pipeline's claim is committed, recovered by ``status``
        when the commit was interrupted before it was noted (C6-A)."""
        token = self._token
        if token is None:
            return False
        if self._claim_committed:
            return True
        self._trace.append("claim_status")
        status = self._config.registry.status(token, self)
        self._claim_committed = status in (ClaimStatus.HELD, ClaimStatus.DISPOSING)
        return self._claim_committed

    def _dispose(self) -> None:
        """Stage 13: end the lease, take the disposal authority, release the
        lock; release the claim only when the cleanup is confirmed. Never
        retried: an unconfirmed step is CLEANUP_INCOMPLETE and a refusal.

        D118 (P115-C1, C2): every step is tried on every exit, whatever an
        earlier one did; each failure (an error or an interruption) is a
        problem of the disposal (CLEANUP_INCOMPLETE, an Outcome), never a raw
        error that skips the rest. An interruption leaves after the disposal.
        The claim's release is confirmed by its status (RELEASED).

        D120 (P118 #5): the whole disposal is one ``try``/``finally``: an
        interruption between its steps (outside ``step``) never leaves it
        without an outcome; ``_cut_short`` leaves CLEANUP_INCOMPLETE and
        returns the lock (kept only when the disposal authority was refused,
        as before).

        D122 (P119 #2): an interruption inside the disposal authority is not
        a refusal (``authority`` stays None): the lock is returned, as
        ``_cut_short`` does; an interruption inside the lock's release is
        followed by one more release, checked anew. Either is still a
        problem of the disposal (CLEANUP_INCOMPLETE, the claim not
        released)."""
        problems: list[str] = []
        interrupted: list[BaseException] = []
        authority: bool | None = None  # None: not asked for (yet)

        def step(what: str, call: Callable[[], Any]) -> tuple[bool, Any]:
            try:
                return True, call()
            except BaseException as exc:  # noqa: BLE001 -- recorded as a cleanup problem (CLEANUP_INCOMPLETE); an interruption is raised after the disposal
                problems.append(f"{what}: {_reason(exc)}")
                if not isinstance(exc, Exception):
                    interrupted.append(exc)
                return False, None

        try:
            self._move(State.DISPOSING)
            ended, lease_problems = step("the lease end", self._end_lease)
            if ended:
                problems.extend(lease_problems)
            budget, copy = self._budget, self._copy
            if budget is not None and copy is not None:
                step("the budget", lambda: budget.abandon(copy))  # an unbegun assembly is released
            _, held = step("the claim status", self._claim_held)
            if held or self._lock is not None:
                token = self._token
                before = len(interrupted)
                authority, _ = step("the disposal is not authorized", self._authorize)
                if not authority and len(interrupted) > before:
                    authority = None  # D122 (P119 #2): interrupted, not refused
                if authority is not False and self._lock is not None:
                    before = len(interrupted)
                    step("the lock", self._unlock)
                    if len(interrupted) > before and not _released(self._lock):
                        step("the lock (again)", self._unlock)  # D122 (P119 #2)
                if authority and not problems and token is not None and self._claim_committed:
                    step("the claim", lambda: self._release_claim(token))
            self._move(State.CLEANUP_INCOMPLETE if problems else State.DISPOSED)
            self._finish(problems)
        finally:
            if self._outcome is None:
                self._cut_short(problems, authority)
        if interrupted:
            raise interrupted[0]

    def _cut_short(self, problems: list[str], authority: bool | None) -> None:
        """D120 (P118 #5): the disposal was cut short (an interruption outside
        its steps) before it gave an outcome. CLEANUP_INCOMPLETE is left
        (never accepted, the claim is not released) and the lock is returned,
        unless the disposal authority was refused (C6-A: then the lock is
        kept). Recorded; the interruption itself goes on."""
        reasons = [*problems, "the disposal was interrupted before its outcome"]
        lock = self._lock
        if authority is not False and lock is not None and not lock.released:
            try:
                lock.release()
            except BaseException as exc:  # noqa: BLE001 -- recorded as a cleanup problem (CLEANUP_INCOMPLETE); the interruption that cut the disposal short goes on
                reasons.append(f"the lock: {_reason(exc)}")
            else:
                if _released(lock):  # read again: ``release`` changed it
                    self._trace.append("unlock")
                else:
                    reasons.append("the lock: not released")
        for target in (State.DISPOSING, State.CLEANUP_INCOMPLETE, State.REJECTED):
            if target in TRANSITIONS.get(self._state, frozenset()):
                self._move(target)
        reason = "E6_C6_CLEANUP_INCOMPLETE: " + "; ".join(reasons)
        self._outcome = Outcome(
            accepted=False, state=self._state or State.REJECTED,
            reason="; ".join(r for r in (self._failure, reason) if r), result=None,
            history=tuple(self._history), cleanup_confirmed=False,
        )  # fmt: skip

    def _authorize(self) -> None:
        self._approve(Resource.SCANS, 1, Purpose.CLEANUP)
        token = self._token
        if token is not None and self._claim_committed:
            self._config.registry.begin_disposal(token, self)
        self._trace.append("disposal_authority")

    def _release_claim(self, token: Any) -> None:
        registry = self._config.registry
        registry.release(token, self)
        if registry.status(token, self) is not ClaimStatus.RELEASED:
            raise C6RefusedError("E6_C6_CLEANUP_INCOMPLETE", "the claim is not released")
        self._trace.append("claim_released")

    def _finish(self, problems: list[str]) -> None:
        """D122 (P119 #3): the outcome is made first, for the state it names;
        ``_move`` then sets both at once."""
        accepted = self._state is State.DISPOSED and self._post_ok and self._failure is None
        target = State.ACCEPTED if accepted else State.REJECTED
        reasons = [] if accepted else [self._failure] if self._failure else []
        if problems:
            reasons.append("E6_C6_CLEANUP_INCOMPLETE: " + "; ".join(problems))
        outcome = Outcome(
            accepted=accepted, state=target,
            reason="; ".join(r for r in reasons if r), result=self._result if accepted else None,
            history=(*self._history, target), cleanup_confirmed=not problems,
        )  # fmt: skip
        self._move(target, outcome)


__all__ = [
    "TRANSITIONS", "C6RefusedError", "Config", "DiagnosticQuery", "InventoryEntry",
    "JournalEntry", "Layout", "Lease", "Limits", "Outcome", "Pipeline", "RetainedInventory",
    "State", "VerifiedEvidence", "read_at",
]  # fmt: skip
