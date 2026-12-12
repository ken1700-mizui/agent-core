"""G11: a fake P1 and a fake P3 joined from the pre-3a parts (G02-G10), for the chain tests.

docs/reviews/G11_CHAIN.md, docs/reviews/G12_GAP_FIXES.md, docs/reviews/G14_SEND_ENTRANCE.md.
Since G14 a call is one call of the parts' own entrance (``SendEntrance.call`` on P1's
side, ``PepEntrance`` on the Gateway's): the order of the stages, the hold and its
return, the approval's use, the hold ids and the start mark are decided there, not
here. This file builds the fakes, hands the entrance its parts and carries values.
Where it still decides something itself the helper is marked ``GAP-n`` (the documents'
list of missing mouths) or ``OWN`` (G14's list of what the glue still decides).
Fakes only: no socket to anything outside the process, no file, no real clock.

One approved call passes, in the entrance's order::

    RESTORE, PEP, BINDING, MONTH, BUILD, SAG, APPROVAL, HOLD   (P1, before the hold)
    EGRESS, RECORD, PERMIT                                     (the hold stands)
    the PEP's send: EgressCheck again, the last look, the gate -> GATE, INSPECT, or sent
"""

from __future__ import annotations

import json
import os
import secrets
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from agent_core.adapters.p1_folder import HeadMark, P1Folder, WitnessFolder
from agent_core.ports.witness import (
    CostCheckpointBody,
    GenerationFloorBody,
    MonthTotal,
    PolicyVersionBody,
    SpendAllocationBody,
    SpendReleaseBody,
    WitnessBody,
    witness_hash,
)
from agent_core.runtime.restore_gate import (
    FirstStart,
    Generations,
    PolicyHead,
    RestoreApplication,
    RestoreDecision,
    RestoredState,
    RestoreRefusedError,
    WitnessHeadMark,
    decide_restore,
    epoch_bound_action,
    first_start,
)
from agent_core.runtime.send_entrance import (
    ApprovalUses,
    CallOutcome,
    EntranceRefusedError,
    HmacReceiptSigner,
    RecordPolicy,
    RequestRecord,
    SagSettings,
    SendEntrance,
    call_action,
    receipt_message,
)
from agent_core.safety.approval import OwnerApprovalChannel
from agent_core.safety.revocation import (
    ConfirmResult,
    Evidence,
    EvidenceKind,
    RevocationBook,
    RevocationCause,
    RevocationRecord,
)
from agent_core.safety.sag_checks import (
    CredentialScanner,
    Label,
    Profile,
    RequestStep,
    SagAuditFacts,
    SagLimits,
    Target,
)
from agent_core.safety.sag_checks import fingerprint as sag_fingerprint
from agent_core.spend.admin_client import LedgerAdminStore
from agent_core.spend.approval import RunPlan, RunRequest, SpendApproval
from agent_core.spend.binding import BindingBook, RunPlanBinding, allocation_for
from agent_core.spend.chain import entry_hash, month_resume_message
from agent_core.spend.errors import SpendRefusedError
from agent_core.spend.ledger import LedgerStart, SpendLedger
from agent_core.spend.month import BudgetMonthConfig, CallGate, budget_month
from agent_core.spend.signer import HmacSha256Signer
from agent_core.spend.state import SpendLedgerState
from agent_core.spend.store import SpendLedgerStore
from agent_core.spend.types import Allocate, MonthStop, SignedEntry
from agent_core.types.ids import ApprovalId, SiteId, TenantId, UserId
from agent_core.types.safety import ApproverRole, ExactApproval, SecretKey, SignedApproval
from agent_core_egress.destination import (
    DataLabel,
    DataPolicy,
    Deployment,
    Destination,
    DestinationRegistry,
    PolicyStatus,
    Purpose,
)
from agent_core_egress.entry import CheckAnswer, HmacReceiptVerifier, PepEntrance, RequestSealer
from agent_core_egress.gate import Ack, Dispatch
from agent_core_egress.inspector import FinalEgressInspector
from agent_core_egress.inspector import fingerprint as inspector_fingerprint
from agent_core_egress.ledger_admin import LedgerAdminService
from agent_core_egress.request import (
    CanonicalRequest,
    Credential,
    SealedRequest,
    canonicalize,
    request_hash,
)
from pre3a_support.admin_fakes import FakeAudit, FakeBackend, SocketPairLink
from pre3a_support.egress_fakes import FakeClock, FakePepInstances, FakeTransport
from pre3a_support.spend_fakes import FakeSpendStore
from pre3a_support.witness_fakes import FakeWitness

# Fake values only. None of these is a real key or a real destination.
T0 = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
DEC = "2026-12"
JAN = "2027-01"
ENV = "env-a"
SITE = "site-1"
LEDGER_ID = "ledger-g11-1"
DEST = "fake-model"
OTHER_DEST = "fake-other"
PATH = "/v1/messages"
JSON_TYPE = "application/json"
EGRESS_ROLE = "egress"
MAX_APPROVAL_TTL_MS = 3_600_000
CALL_SECONDS = 60.0
RECEIPT_KEY_GEN = 1  # G15: the number of the Receipt key (there is no key change here)
CONFIG_HASH = "sha256:" + "1" * 64
POLICY_HASH = "sha256:" + "2" * 64
# A fake registered secret and a fake canary (the same shapes the G05/G08 tests use).
SECRET = "my-registered-secret-value-0001"  # noqa: S105 - a fake registered secret
CANARY = "CANARY-G11-5d1e9b"

# GAP-18: the A-side approval takes typed ids (``<kind>_<site>_<hex>``); the pre-3a parts
# take plain strings. These three are composed the A way.
_ID_SITE = SiteId("dev01")
_ID_TS = 1_780_000_000_000
TENANT = TenantId.compose(_ID_SITE, _ID_TS, 0)
OWNER_ID = UserId.compose(_ID_SITE, _ID_TS, 1)

_OWNER_APPROVAL_KEY = SecretKey(b"o" * 32)
SEAL_KEY = b"k" * 32
_SCAN_KEY = b"s" * 32
_AUDIT_KEY = b"a" * 32
_INSPECT_KEY = b"i" * 32
_LIMITS = SagLimits(
    max_bytes={t: 4096 for t in Target},
    max_retention_days={t: 30 for t in Target},
    record_keys=frozenset({"run_id", "event"}),
    max_record_bytes=4096,
)


def p1_signer() -> HmacSha256Signer:
    return HmacSha256Signer(key=b"p" * 32, key_id="p1-spend-1")


def owner_signer() -> HmacSha256Signer:
    return HmacSha256Signer(key=b"w" * 32, key_id="owner-spend-1")


def body_of(text: str) -> bytes:
    """A JSON body holding ``text`` (a request body is application/json, G06c)."""
    return json.dumps({"t": text}).encode()


def destination(destination_id: str = DEST, host: str = "fake.local.test") -> Destination:
    return Destination(
        destination_id=destination_id,
        purpose=Purpose.MODEL,
        deployment=Deployment.LOCAL,
        scheme="https",
        host=host,
        port=8443,
        allowed_methods=frozenset({"POST"}),
        allowed_paths=(PATH, "/v1/files/*"),
        allowed_headers=frozenset({"accept"}),
        allowed_labels=frozenset({DataLabel.PUBLIC, DataLabel.INTERNAL}),
        credential_header="x-api-key",
        data_policy=DataPolicy(
            status=PolicyStatus.VERIFIED,
            verified_at=T0 - timedelta(days=10),
            expires_at=T0 + timedelta(days=80),
            evidence_ref="doc://policy-review-1",
            reviewer="owner",
        ),
        max_request_bytes=4096,
        max_header_count=8,
        max_header_bytes=256,
        max_query_bytes=128,
    )


# ---------------------------------------------------------------- the glue's own small parts


def action_digest(destination_id: str, request_hash_hex: str, max_cost: int) -> str:
    """What one ExactApproval approves for an egress call (was GAP-1: the glue's own
    rule). Since G14 the entrance's part says it: ``call_action``."""
    return call_action(destination_id, request_hash_hex, max_cost)


def bare(digest: str) -> str:
    """GAP-2: ExactApproval carries ``sha256:<hex>``; SealedRequest and Approval take
    the bare 64 hex characters."""
    return digest.removeprefix("sha256:")


def egress_labels(labels: frozenset[DataLabel]) -> frozenset[Label]:
    """GAP-3: the SAG and the Gateway each have their own label enum (same values). The
    tests name the Gateway's; the entrance takes the SAG's and its sealer maps back."""
    return frozenset(Label(label.value) for label in labels)


def evidence_of(pep_instance_id: str, ack: Ack) -> Evidence:
    """GAP-8: the gate's Ack does not name its PEP and is not the book's Evidence."""
    return Evidence(
        kind=EvidenceKind.ACK,
        pep_instance_id=pep_instance_id,
        revocation_gen=ack.revocation_gen,
        started_before=ack.started_before,
        close_failed=ack.close_failed,
    )


def month_totals(state: SpendLedgerState) -> tuple[MonthTotal, ...]:
    """GAP-10: the witness's ``MonthTotal`` from the ledger state. ``confirmed`` is the
    sum of the confirmed charges of the month's allocations; ``held`` is the rest of the
    month's usage (unreleased allocation, pending cost, holds). The state gives no list
    of its months, so they are read off its allocations and holds."""
    months = {a.month for a in state.allocations()} | {h.month for h in state.holds()}
    totals = []
    for month in sorted(months):
        confirmed = sum(a.actual_confirmed for a in state.allocations() if a.month == month)
        totals.append(
            MonthTotal(month=month, confirmed=confirmed, held=state.month_usage(month) - confirmed)
        )
    return tuple(totals)


class EntriesLedger:
    """GAP-11: the restore gate's ``RestoredLedger`` over the restored ledger's records."""

    def __init__(self, entries: tuple[SignedEntry, ...]) -> None:
        self._entries = entries

    @property
    def head_seq(self) -> int:
        return len(self._entries)

    def hash_at(self, seq: int) -> str:
        if not 1 <= seq <= len(self._entries):
            raise IndexError(seq)
        return entry_hash(self._entries[seq - 1])


class WallClock:
    def __init__(self, start: datetime = T0) -> None:
        self.t = start

    def now(self) -> datetime:
        return self.t


class _SagAudit:
    def __init__(self) -> None:
        self.records: list[SagAuditFacts] = []

    def record(self, facts: SagAuditFacts) -> None:
        self.records.append(facts)


class _RequestRecords:
    """The store of request records (a list)."""

    def __init__(self) -> None:
        self.records: list[RequestRecord] = []

    def store(self, record: RequestRecord) -> None:
        self.records.append(record)


@dataclass(frozen=True)
class ApprovedCall:
    """What the owner saw and signed: one body to one destination at one largest cost."""

    signed: SignedApproval
    destination_id: str
    request_hash: str
    max_cost: int

    @property
    def approval_id(self) -> str:
        return self.signed.approval.approval_id


@dataclass
class CallResult:
    """Where a call ended. ``stage`` is ``SENT`` when the request was fully written,
    ``STARTED`` when it was begun and left partly written, else the stage that refused."""

    stage: str
    reason: str
    order: RequestStep | None
    call_id: str = ""
    alloc_id: str = ""
    max_cost: int = 0
    receipt_id: str = ""
    dispatch: Dispatch | None = None
    outcome: CallOutcome | None = None

    @property
    def sent(self) -> bool:
        return self.stage == "SENT"

    @classmethod
    def of(cls, outcome: CallOutcome) -> CallResult:
        """The entrance's outcome, field by field. The attempt is the fake PEP's own
        ``Dispatch`` (the tests step it and read its state)."""
        attempt = outcome.attempt
        assert attempt is None or isinstance(attempt, Dispatch)
        return cls(
            stage=outcome.stage,
            reason=outcome.reason,
            order=outcome.order,
            call_id=outcome.call_id,
            alloc_id=outcome.alloc_id,
            max_cost=outcome.max_cost,
            receipt_id=outcome.receipt_id,
            dispatch=attempt,
            outcome=outcome,
        )


@dataclass(frozen=True)
class Backup:
    """What a backup holds of P1 (E 21.3): the ledger's records, the approvals and
    envelopes, the run ids of the journal, the policy head and the generations, and the
    witness position it saw."""

    entries: tuple[SignedEntry, ...]
    approvals: tuple[SpendApproval, ...]
    envelope_ids: frozenset[str]
    run_ids: frozenset[str]
    policy: PolicyHead
    generations: Generations
    witness_seq: int
    witness_hash: str | None


class FakeP3:
    """One PEP instance: the Gateway's entrance (G14, ``PepEntrance``: EgressCheck, the
    last look and the gate behind two calls) with a fake transport. This class is the
    port P1's entrance calls. OWN-1: it also plays the Supervisor and renews the send
    Lease before every send (E 3.4); and it hands out a fake credential."""

    def __init__(
        self,
        *,
        pep_instance_id: str,
        revocation_gen: int,
        access_epoch: int,
        registry: DestinationRegistry,
        transport: FakeTransport,
        clock: FakeClock,
        wall: WallClock,
        instances: FakePepInstances,
        receipt_key: bytes,
        owner_epoch: int,
        canaries: tuple[str, ...] = (CANARY,),
    ) -> None:
        self.pep_instance_id = pep_instance_id
        # G15: every Receipt P1's entrance handed to this PEP, as it was handed over
        self.receipts: list[Mapping[str, object]] = []
        self.registry = registry
        self.transport = transport
        self.inspector = FinalEgressInspector(
            canaries=canaries,
            fingerprint_key=_INSPECT_KEY,
            fingerprints=frozenset({inspector_fingerprint(SECRET, _INSPECT_KEY)}),
        )
        self.entrance = PepEntrance(
            pep_instance_id=pep_instance_id,
            revocation_gen=revocation_gen,
            access_epoch=access_epoch,
            clock=clock,
            wall=wall.now,
            transport=transport,
            margin=0.5,
            instances=instances,
            registry=registry,
            key=SEAL_KEY,
            inspector=self.inspector,
            credentials=lambda destination_id: Credential(
                destination_id=destination_id, value="fake"
            ),
            # G15: the door verifies P1's mark on the Receipt (OWN-2: a test key)
            receipt_verifier=HmacReceiptVerifier(receipt_key, key_generation=RECEIPT_KEY_GEN),
            ledger_id=LEDGER_ID,
            owner_epoch=owner_epoch,
        )

    @property
    def revocation_gen(self) -> int:
        return self.entrance.revocation_gen

    def check(
        self, sealed: object, *, action_hash: str, request_hash: str, access_epoch: int
    ) -> CheckAnswer:
        return self.entrance.check(
            sealed, action_hash=action_hash, request_hash=request_hash, access_epoch=access_epoch
        )

    def send(
        self,
        receipt: Mapping[str, object],
        mark: object,
        sealed: object,
        *,
        begin_only: bool = False,
    ) -> Dispatch:
        self.entrance.grant_lease(3.0)  # OWN-1: the Supervisor's Lease, renewed for each send
        self.receipts.append(receipt)
        return self.entrance.send(receipt, mark, sealed, begin_only=begin_only)

    def revoke(self, new_gen: int) -> Ack:
        return self.entrance.revoke(new_gen)

    # -------- for tests that leave P1's entrance out (the Gateway's own defence)

    def inspect(self, sealed: SealedRequest) -> None:
        """The Final Egress Inspector alone (the one the gate runs)."""
        self.inspector.inspect(sealed.request)

    def push(self, receipt: Mapping[str, object], sealed: SealedRequest) -> Dispatch:
        """A caller that holds this PEP's port and ran none of P1's stages hands a
        Receipt to the door: it has the door check the sealed request itself (claiming
        the owner approved exactly it) and presents the Receipt with that mark. Since
        G15 the door wants P1's mark on the Receipt."""
        answer = self.entrance.check(
            sealed,
            action_hash=sealed.action_hash,
            request_hash=sealed.request_hash,
            access_epoch=self.entrance.access_epoch,
        )
        self.entrance.grant_lease(3.0)
        return self.entrance.send(receipt, answer.mark, sealed)


@dataclass
class _Durable:
    """What outlives a crash of P1 without being in the backup: the witness, P1's own
    mark of the witness head (G10; where it lives is GAP-12), the PEP instance registry
    and the stored ledger."""

    witness: FakeWitness = field(default_factory=FakeWitness)
    mark: WitnessHeadMark | None = None
    instances: FakePepInstances = field(default_factory=FakePepInstances)
    pep_count: int = 0
    # G15, OWN-2: the test key of the Receipt's mark, made anew for every chain and held
    # in memory only (P1's signer and the PEPs' verifiers get it when they are built)
    receipt_key: bytes = field(default_factory=lambda: secrets.token_bytes(32), repr=False)


class Chain:
    """A fake P1 with its P3. ``via_admin`` puts the ledger behind G07's admin channel."""

    def __init__(
        self,
        *,
        via_admin: bool = False,
        durable: _Durable | None = None,
        entries: tuple[SignedEntry, ...] = (),
        generations: Generations | None = None,
        wall: WallClock | None = None,
        with_pep: bool = True,
        restored: bool = False,
        folder: P1Folder | None = None,
        witness_folder: WitnessFolder | None = None,
    ) -> None:
        self.durable = durable or _Durable()
        # G17: P1's folder (the ledger, the binding book, the checkpoint), or memory only;
        # G18: P1's mark of the witness head in a folder of its own beside it
        if (folder is None) != (witness_folder is None):
            raise ValueError("FOLDERS_COME_TOGETHER")
        self.folder = folder
        self.witness_folder = witness_folder
        if folder is not None:
            restored = restored or folder.start.kind == "RESTART"
        self.wall = wall or WallClock()
        self.mono = FakeClock()
        self.config = BudgetMonthConfig(timezone="UTC", margin=timedelta(minutes=30))
        self.call_gate = CallGate(config=self.config, clock=self.wall)
        # G13: a restore is carried out and kept by the part, not by fields of the glue
        self.restore_app: RestoreApplication | None = None
        self.raw_store = FakeSpendStore()
        self.raw_store.entries.extend(entries)
        self.admin_audit = FakeAudit()
        store: SpendLedgerStore = self.raw_store if folder is None else folder.ledger_store
        if via_admin:
            service = LedgerAdminService(
                backend=FakeBackend(self.raw_store),
                audit=self.admin_audit,
                clock=self.mono,
                p1_uid=os.getuid(),
                is_stopped=lambda: self.stopped,
            )
            store = LedgerAdminStore(SocketPairLink(service))
        # G15, G16: P1 tells its ledger handle which start this is. After a restart the
        # handle gives no new spending before the restore is applied; on a first start
        # the entrance records it in the ledger (``FIRST_START``).
        self.ledger = SpendLedger(
            store=store,
            signer=p1_signer(),
            owner_verifier=owner_signer(),
            ledger_id=LEDGER_ID,
            start=LedgerStart.restart() if restored else LedgerStart.first(),
            checkpoint=None if folder is None else folder.checkpoint,
        )
        self.book: BindingBook = BindingBook() if folder is None else folder.binding_book
        self.approvals: dict[str, SpendApproval] = {}
        self.envelope_ids: set[str] = set()
        self.run_ids: set[str] = set()
        self.policy = PolicyHead(version_seq=1, policy_version="p-1", policy_hash=POLICY_HASH)
        self.generations = generations or Generations(
            owner_epoch=5, access_epoch=6, revocation_gen=9, worker_gen=2
        )
        self.owner_channel = OwnerApprovalChannel(_OWNER_APPROVAL_KEY)
        self.uses = ApprovalUses()
        self.scanner = CredentialScanner(
            scan_key=_SCAN_KEY,
            fingerprints=frozenset({sag_fingerprint(SECRET, _SCAN_KEY)}),
            canaries=(CANARY,),
        )
        self.sag_audit = _SagAudit()
        self.records = _RequestRecords()
        self.registry = DestinationRegistry()
        self.registry.register(destination())
        self.registry.register(destination(OTHER_DEST, "other.local.test"))
        self.sealer = RequestSealer(registry=self.registry, key=SEAL_KEY)
        self.revocations = RevocationBook(revocation_gen=self.generations.revocation_gen)
        self.receipt_signer = HmacReceiptSigner(
            self.durable.receipt_key, key_generation=RECEIPT_KEY_GEN
        )
        self._serial = 0
        # G14: the entrance, or why it did not open (the parts' reason)
        self.entrance: SendEntrance | None = None
        self.entrance_refused = "NOT_OPENED"
        self.p3: FakeP3
        if not restored:
            # a first start: the mark is the part's (it refuses when the witness or P1's
            # own mark of it shows an earlier start)
            try:
                self.open_entrance(first_start(witness=self.witness, seen_head=self.seen_head()))
            except RestoreRefusedError as exc:
                self.entrance_refused = exc.reason
        if with_pep:
            self.start_pep()

    # ------------------------------------------------------------ small helpers

    def open_entrance(self, start: FirstStart | RestoreApplication) -> None:
        """Open P1's entrance on a start mark with this P1's parts. The entrance may
        refuse (the reason is kept and every call then ends ``ENTRANCE``). OWN-2: the
        settings handed over here (the record policy, the call's longest time, the
        owner key, the tenant) are the glue's fake values."""
        try:
            self.entrance = SendEntrance(
                start=start,
                ledger=self.ledger,
                bindings=self.book,
                call_gate=self.call_gate,
                revocations=self.revocations,
                uses=self.uses,
                approval_key=_OWNER_APPROVAL_KEY,
                tenant_id=TENANT,
                max_approval_ttl_ms=MAX_APPROVAL_TTL_MS,
                owner_epoch=self.approval_epoch,
                access_epoch=self.generations.access_epoch,
                sealer=self.sealer,
                sag=SagSettings(
                    scanner=self.scanner,
                    limits=_LIMITS,
                    audit_key=_AUDIT_KEY,
                    audit=self.sag_audit,
                    record=RecordPolicy(
                        encryption_key_id="run-key-1",
                        lineage_ref="lineage-1",
                        retention_days=7,
                        profile=Profile.STANDARD,
                    ),
                ),
                records=self.records,
                wall=self.wall,
                mono=self.mono,
                call_seconds=CALL_SECONDS,
                receipt_signer=self.receipt_signer,
                after_charge=self.witness_checkpoint,
            )
        except (EntranceRefusedError, RestoreRefusedError) as exc:
            self.entrance, self.entrance_refused = None, exc.reason
            return
        if hasattr(self, "p3"):
            self.entrance.use_pep(self.p3)

    def marked_receipt(self, **fields: object) -> dict[str, object]:
        """For tests of the PEP's door alone: a Receipt with P1's mark, signed with this
        chain's test signer outside the entrance (what a P1 that holds the key and ran
        none of its stages could make). ``key_generation`` is the signer's unless given."""
        receipt = {"key_generation": self.receipt_signer.key_generation, **fields}
        receipt["mac"] = self.receipt_signer.sign(receipt_message(receipt))
        return receipt

    @property
    def exact_uses(self) -> dict[str, int]:
        return self.uses.snapshot()

    @property
    def request_records(self) -> list[str]:
        return [record.request_hash for record in self.records.records]

    @property
    def witness(self) -> FakeWitness:
        return self.durable.witness

    @property
    def stopped(self) -> bool:
        return self.restore_app is not None and self.restore_app.stopped

    @property
    def blocked(self) -> tuple[str, ...]:
        return () if self.restore_app is None else self.restore_app.blocked

    def approved_action(
        self,
        destination_id: str,
        request_hash_hex: str,
        max_cost: int,
        *,
        owner_epoch: int | None = None,
    ) -> str:
        """What an ExactApproval is signed for: the entrance's action (``call_action``)
        tied to the owner epoch (G13), so that no approval outlives a restore."""
        epoch = self.generations.owner_epoch if owner_epoch is None else owner_epoch
        return epoch_bound_action(call_action(destination_id, request_hash_hex, max_cost), epoch)

    @property
    def approval_epoch(self) -> int:
        """GAP-13: the witnessed generation floor has no ``approval_epoch``. The glue
        lets it follow ``owner_epoch`` so that a restore raises it."""
        return self.generations.owner_epoch

    def state(self) -> SpendLedgerState:
        return self.ledger.state()

    def _bump(self) -> int:
        self._serial += 1
        return self._serial

    def _next(self, prefix: str) -> str:
        return f"{prefix}-{self._bump()}"

    def _witness(self, body: WitnessBody) -> None:
        """Raise P1's own mark of the witness head, then write to the witness (G10
        chapter 7 point 3; G13: the glue did it the other way round). If P1 is lost
        between the two, the mark is ahead of the witness and the restore stops."""
        record = self.witness.seal(body)
        mark = WitnessHeadMark(seq=record.seq, record_hash=witness_hash(record))
        if self.witness_folder is not None:  # G18: kept in its own folder
            try:
                self.witness_folder.raise_mark(HeadMark(seq=mark.seq, record_hash=mark.record_hash))
            except BaseException:
                # G18: a write of P1's that failed stops its spending until a restart
                self.ledger.stop_spending("MARK_NOT_WRITTEN")
                raise
        else:
            self.durable.mark = mark
        self.witness.append(record)

    def seen_head(self) -> WitnessHeadMark | None:
        """P1's own mark of the witness head: in its own folder (G18), else in memory."""
        if self.witness_folder is None:
            return self.durable.mark
        mark = self.witness_folder.mark()
        if mark is None:
            return None
        return WitnessHeadMark(seq=mark.seq, record_hash=mark.record_hash)

    def witness_checkpoint(self) -> None:
        state = self.state()
        head = state.head_entry
        if head is None:
            return
        self._witness(
            CostCheckpointBody(
                kind="COST_CHECKPOINT",
                ledger_seq=head.seq,
                ledger_hash=entry_hash(head),
                months=month_totals(state),
            )
        )

    def _witness_floor(self, generations: Generations) -> None:
        self._witness(
            GenerationFloorBody(
                kind="GENERATION_FLOOR",
                owner_epoch=generations.owner_epoch,
                access_epoch=generations.access_epoch,
                revocation_gen=generations.revocation_gen,
                worker_gen=generations.worker_gen,
            )
        )

    def boot(self) -> None:
        """A first start: the policy version and the generation floor go to the witness."""
        self._witness(
            PolicyVersionBody(
                kind="POLICY_VERSION",
                version_seq=self.policy.version_seq,
                policy_version=self.policy.policy_version,
                policy_hash=self.policy.policy_hash,
            )
        )
        self._witness_floor(self.generations)

    def start_pep(self, *, canaries: tuple[str, ...] = (CANARY,)) -> FakeP3:
        """A new PEP instance, registered with the revocation book (its id used once).
        ``canaries`` lets a test give the Gateway's inspector a canary P1 does not know."""
        self.durable.pep_count += 1
        pep_id = f"pep-{self.durable.pep_count}"
        gen = self.revocations.register_pep(EGRESS_ROLE, pep_id)
        self.p3 = FakeP3(
            pep_instance_id=pep_id,
            revocation_gen=gen,
            access_epoch=self.generations.access_epoch,
            registry=self.registry,
            transport=FakeTransport(),
            clock=self.mono,
            wall=self.wall,
            instances=self.durable.instances,
            receipt_key=self.durable.receipt_key,
            owner_epoch=self.approval_epoch,
            canaries=canaries,
        )
        if self.entrance is not None:
            self.entrance.use_pep(self.p3)
        return self.p3

    # ------------------------------------------------------------ the owner

    def owner_spend_approval(
        self, *plans: tuple[str, int], approval_id: str = "appr-1", monthly_cap: int = 1000
    ) -> SpendApproval:
        approval = SpendApproval(
            approval_id=approval_id,
            approver="owner",
            approval_epoch=self.approval_epoch,
            valid_from=self.wall.now() - timedelta(hours=1),
            expires_at=self.wall.now() + timedelta(days=40),
            monthly_cap=monthly_cap,
            model_ids=("model-a",),
            environment_id=ENV,
            site_id=SITE,
            run_plans=tuple(
                RunPlan(
                    run_plan_id=plan_id,
                    task_id=f"task-{plan_id}",
                    config_id="cfg-1",
                    config_hash=CONFIG_HASH,
                    model_id="model-a",
                    estimate=max_cost,
                    max_cost=max_cost,
                )
                for plan_id, max_cost in plans
            ),
        )
        self.book.register(approval)
        self.approvals[approval_id] = approval
        return approval

    def owner_opens_envelope(
        self, envelope_id: str, *, month: str = DEC, amount: int, monthly_cap: int
    ) -> None:
        self.ledger.open_envelope(
            envelope_id=envelope_id, env_id=ENV, month=month, amount=amount, monthly_cap=monthly_cap
        )
        self.envelope_ids.add(envelope_id)

    def build(self, body: bytes, path: str = PATH, destination_id: str = DEST) -> CanonicalRequest:
        return canonicalize(
            self.registry.get(destination_id),
            method="POST",
            path=path,
            body=body,
            content_type=JSON_TYPE,
        )

    def owner_approves(
        self, body: bytes, *, max_cost: int, path: str = PATH, destination_id: str = DEST
    ) -> ApprovedCall:
        """The owner reads one request and signs it (ExactApproval, used once)."""
        hash_hex = request_hash(self.build(body, path, destination_id), SEAL_KEY)
        now_ms = int(self.wall.now().timestamp() * 1000)
        approval = ExactApproval(
            approval_version=1,
            approval_id=ApprovalId.compose(_ID_SITE, _ID_TS, self._bump()),
            tenant_id=TENANT,
            action_hash=self.approved_action(destination_id, hash_hex, max_cost),
            approver_id=OWNER_ID,
            approver_role=ApproverRole.OWNER,
            granted_at_ms=now_ms,
            expires_at_ms=now_ms + 600_000,
            max_uses=1,
        )
        return ApprovedCall(
            signed=self.owner_channel.approve(approval),
            destination_id=destination_id,
            request_hash=hash_hex,
            max_cost=max_cost,
        )

    def owner_resumes(self, stop: SignedEntry) -> SignedEntry:
        assert isinstance(stop.body, MonthStop)
        stop_hash = entry_hash(stop)
        signature = owner_signer().sign(
            month_resume_message(
                ledger_id=LEDGER_ID,
                month=stop.body.month,
                stop_no=stop.body.stop_no,
                stop_hash=stop_hash,
            )
        )
        return self.ledger.resume_month(
            month=stop.body.month,
            stop_no=stop.body.stop_no,
            stop_hash=stop_hash,
            owner_signature=signature,
        )

    # ------------------------------------------------------------ a Run

    def start_run(
        self,
        plan_id: str,
        run_id: str,
        *,
        approval_id: str = "appr-1",
        max_cost: int | None = None,
        approval_epoch: int | None = None,
    ) -> RunPlanBinding:
        """Approval -> binding -> witness -> ALLOCATE (E 30.2, 34.3). Returns the binding."""
        # G14: the entrance's start mark is asked (before: the glue asked the restore
        # application itself, and a P1 without one was never asked). The part decides;
        # the glue names the refusal as a spend refusal.
        if self.entrance is None:
            raise SpendRefusedError(self.entrance_refused)
        try:
            self.entrance.check_start()
        except RestoreRefusedError as exc:
            reason = "STOPPED" if exc.reason == "STOPPED" else "RESTORE_BLOCKED"
            raise SpendRefusedError(reason) from exc
        approval = self.approvals.get(approval_id)
        plan = None if approval is None else approval.plan(plan_id)
        request = RunRequest(
            run_id=run_id,
            run_plan_id=plan_id,
            approval_id=approval_id,
            approval_epoch=self.approval_epoch if approval_epoch is None else approval_epoch,
            task_id=f"task-{plan_id}",
            config_id="cfg-1",
            config_hash=CONFIG_HASH,
            model_id="model-a",
            environment_id=ENV,
            site_id=SITE,
            max_cost=max_cost if max_cost is not None else (plan.max_cost if plan else 1),
        )
        try:
            binding = self.book.start(
                request,
                now=self.wall.now(),
                current_epoch=self.approval_epoch,
                run_recovering=False,
            ).binding
        except SpendRefusedError:
            raise
        except BaseException:
            self.ledger.stop_spending("BOOK_NOT_WRITTEN")  # G18
            raise
        month = budget_month(self.wall.now(), self.config)
        body = allocation_for(self.book, binding, alloc_id=f"alloc-{run_id}", month=month)
        self._allocate(run_id, body)
        # The witness learns of the allocation as soon as it is in the ledger (E 29.1).
        self._witness(
            SpendAllocationBody(
                kind="SPEND_ALLOCATION",
                allocation_id=body.alloc_id,
                run_id=run_id,
                month=month,
                amount_max=body.amount_max,
            )
        )
        self.run_ids.add(run_id)
        self.witness_checkpoint()
        return binding

    def _allocate(self, run_id: str, body: Allocate) -> None:
        """The ledger decides (a restore's correction is in it since G12: USAGE_FLOOR).
        When it refuses, the Run's binding is ended as void (G12, was GAP-19), so the
        plan can be bound again under a new approval."""
        try:
            # GAP-14: allocation_for gives an Allocate body; the ledger takes its fields.
            self.ledger.allocate(**body.model_dump(exclude={"kind"}))
        except SpendRefusedError:
            self.book.allocation_refused(run_id)
            raise

    def finish_run(self, run_id: str) -> None:
        """RELEASE what the Run did not use, consume its binding, tell the witness."""
        alloc_id = f"alloc-{run_id}"
        view = self.state().allocation(alloc_id)
        assert view is not None
        used = view.actual_confirmed + view.pending_unknown
        self.ledger.release(
            alloc_id=alloc_id,
            release_id=f"release-{run_id}",
            release_amount=max(0, view.amount_max - used),
        )
        self.book.consume(run_id)
        self._witness(
            SpendReleaseBody(kind="SPEND_RELEASE", allocation_id=alloc_id, amount_used=used)
        )
        self.witness_checkpoint()

    # ------------------------------------------------------------ one call

    def call(
        self,
        run_id: str,
        approved: ApprovedCall,
        *,
        body: bytes,
        path: str = PATH,
        destination_id: str = DEST,
        max_cost: int | None = None,
        labels: frozenset[DataLabel] = frozenset({DataLabel.INTERNAL}),
        begin_only: bool = False,
    ) -> CallResult:
        """One call of the entrance (G14). OWN-3: the allocation's name follows the
        Run's (``alloc-<run>``); the entrance checks that it is that Run's."""
        cost = approved.max_cost if max_cost is None else max_cost
        alloc_id = f"alloc-{run_id}"
        if self.entrance is None:
            return CallResult(
                "ENTRANCE", self.entrance_refused, None, alloc_id=alloc_id, max_cost=cost
            )
        return CallResult.of(
            self.entrance.call(
                run_id,
                approved.signed,
                alloc_id=alloc_id,
                destination_id=destination_id,
                method="POST",
                path=path,
                body=body,
                content_type=JSON_TYPE,
                labels=egress_labels(labels),
                max_cost=cost,
                begin_only=begin_only,
            )
        )

    # ------------------------------------------------------------ after the send

    def _settled(self, result: CallResult) -> tuple[SendEntrance, CallOutcome]:
        assert self.entrance is not None
        assert result.outcome is not None
        return self.entrance, result.outcome

    def answer(self, result: CallResult, *, actual: int) -> None:
        """The answer came: the attempt is COMPLETED and its real cost is charged."""
        entrance, outcome = self._settled(result)
        entrance.answer(outcome, actual=actual)

    def answer_lost(self, result: CallResult) -> None:
        """No answer can be read, or the write ended unknown: OUTCOME_UNKNOWN, and the
        call's largest cost stays held (the hold taken before the permit)."""
        entrance, outcome = self._settled(result)
        entrance.answer_lost(outcome)

    def owner_resumes_after_restore(self) -> None:
        """R5: only the owner lifts the stop a restore leaves (the part refuses a
        blocked restore and one that was not applied)."""
        assert self.restore_app is not None
        self.restore_app.owner_resume()

    def reconcile(self, result: CallResult, *, actual: int) -> None:
        """Later the real cost is learned: the pending amount becomes the confirmed one."""
        entrance, outcome = self._settled(result)
        entrance.reconcile(outcome, actual=actual)

    # ------------------------------------------------------------ revocation

    def record_revocation(self, cause: RevocationCause, *scopes: str) -> RevocationRecord:
        """GAP-16: the book raises the generation inside ``record``; the floor has to be
        witnessed before the raise, so the glue names the next value itself first."""
        raised = self.generations.model_copy(
            update={"revocation_gen": self.revocations.revocation_gen + 1}
        )
        self._witness_floor(raised)
        record = self.revocations.record(cause, scopes)
        assert record.revocation_gen == raised.revocation_gen
        self.generations = raised
        return record

    def revoke_at_pep(self, record: RevocationRecord) -> tuple[Ack, ConfirmResult]:
        ack = self.p3.revoke(record.revocation_gen)
        return ack, self.revocations.confirm(evidence_of(self.p3.pep_instance_id, ack))

    # ------------------------------------------------------------ backup and restore

    def backup(self) -> Backup:
        head = self.witness.head_seq
        return Backup(
            entries=tuple(self.raw_store.entries),
            approvals=tuple(self.approvals.values()),
            envelope_ids=frozenset(self.envelope_ids),
            run_ids=frozenset(self.run_ids),
            policy=self.policy,
            generations=self.generations,
            witness_seq=head,
            witness_hash=self.witness.head_hash if head else None,
        )

    def restore(self, backup: Backup) -> tuple[RestoreDecision, Chain]:
        """P1 is lost and comes back from ``backup``. Returns the gate's decision and
        the restored P1 with the decision applied by ``RestoreApplication`` (G13; was
        GAP-13, GAP-17: the caller's work). The ledger's corrections are written into the
        ledger itself: the unreleased allocations sealed, the months raised (G12, was
        GAP-9), the void envelopes closed. The PEP that outlived P1 is told the new
        revocation generation."""
        restored = Chain(
            durable=self.durable,
            entries=backup.entries,
            generations=backup.generations,
            wall=self.wall,
            with_pep=False,  # R0: no PEP until the gate has decided
            restored=True,  # its start mark is the restore's application, below
        )
        restored.policy = backup.policy
        restored.envelope_ids = set(backup.envelope_ids)
        restored.run_ids = set(backup.run_ids)
        state = restored.state()
        decision = decide_restore(
            RestoredState(
                witness_seq_at_backup=backup.witness_seq,
                witness_hash_at_backup=backup.witness_hash,
                policy_store=backup.policy,
                ledger=EntriesLedger(backup.entries),
                months=month_totals(state),
                journal_run_ids=backup.run_ids,
                approval_ids=frozenset(a.approval_id for a in backup.approvals),
                envelope_ids=backup.envelope_ids,
                generations=backup.generations,
            ),
            witness=self.witness,
            verifier=self.witness.signer,
            seen_head=self.seen_head(),
        )
        for approval in backup.approvals:
            restored.book.register(approval)
            restored.approvals[approval.approval_id] = approval
        return decision, self._carry_out(decision, restored)

    def _carry_out(self, decision: RestoreDecision, restored: Chain) -> Chain:
        """Carry out the gate's decision on ``restored`` (G13): the part applies it."""
        application = RestoreApplication(decision)  # R5: STOPPED until the owner resumes
        restored.restore_app = application
        if not decision.open:
            application.apply(ledger=restored.ledger, bindings=restored.book)  # R7
            restored.open_entrance(application)
            return restored
        assert decision.new_generations is not None
        restored._witness_floor(decision.new_generations)  # the floor first, then the raise
        restored.generations = decision.new_generations
        restored.book.advance_epoch(restored.approval_epoch)
        survivors = [self.p3] if hasattr(self, "p3") else []
        application.apply(ledger=restored.ledger, bindings=restored.book, peps=survivors)
        restored.revocations = RevocationBook(
            revocation_gen=decision.new_generations.revocation_gen
        )
        restored.open_entrance(application)
        restored.start_pep()
        return restored

    def let_folders_go(self) -> None:
        """P1's process ends: it lets both its folders go."""
        assert self.folder is not None
        assert self.witness_folder is not None
        self.folder.close()
        self.witness_folder.close()

    def restart_from_folder(self) -> tuple[RestoreDecision, Chain]:
        """G17: P1's process ends (it lets its folders go) and a new process reads them
        back. The new P1 opens the ledger in a restart and passes the restore gate and
        ``RESTORE_APPLIED`` like any restart (G16): the backup here is what P1's folder
        holds; P1's mark of the witness head is read from its own folder (G18), so a P1
        folder put back from an older copy does not bring an older mark with it.
        OWN-3: what the folders do not hold (the Journal's run and envelope ids, the
        policy head, the generations) the glue takes over from the old P1."""
        assert self.folder is not None
        assert self.witness_folder is not None
        path, witness_path = self.folder.path, self.witness_folder.path
        self.let_folders_go()
        witness_folder = WitnessFolder(witness_path, ledger_id=LEDGER_ID)
        folder = P1Folder(path, ledger_id=LEDGER_ID, witness=witness_folder)
        restored = Chain(
            durable=self.durable,
            folder=folder,
            witness_folder=witness_folder,
            generations=self.generations,
            wall=self.wall,
            with_pep=False,  # R0: no PEP until the gate has decided
        )
        restored.policy = self.policy
        restored.envelope_ids = set(self.envelope_ids)
        restored.run_ids = set(self.run_ids)
        approvals = {b.approval_id for b in restored.book.bindings()}
        for approval_id in approvals:
            approval = restored.book.approval(approval_id)
            assert approval is not None
            restored.approvals[approval_id] = approval
        seen = restored.seen_head()
        state = restored.state()
        decision = decide_restore(
            RestoredState(
                witness_seq_at_backup=0 if seen is None else seen.seq,
                witness_hash_at_backup=None if seen is None else seen.record_hash,
                policy_store=self.policy,
                ledger=EntriesLedger(folder.ledger_store.read(1)),
                months=month_totals(state),
                journal_run_ids=frozenset(self.run_ids),
                approval_ids=frozenset(approvals),
                envelope_ids=frozenset(self.envelope_ids),
                generations=self.generations,
            ),
            witness=self.witness,
            verifier=self.witness.signer,
            seen_head=seen,
        )
        return decision, self._carry_out(decision, restored)
