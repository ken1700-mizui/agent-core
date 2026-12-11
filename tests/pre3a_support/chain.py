"""G11: a fake P1 and a fake P3 joined from the pre-3a parts (G02-G10), for the chain tests.

docs/reviews/G11_CHAIN.md, docs/reviews/G12_GAP_FIXES.md. G12 closed five of the missing
mouths (GAP-4/6 at the gate, GAP-5, GAP-7, GAP-9, GAP-19): the checks this file did in
their place are gone and the parts decide. Nothing here is a new rule: every decision
is taken by a part under ``src``. This file only carries values from one part to the
next, in the order of C2 4.3 and E 34.3. Where the parts have no mouth of their own for
that, the helper is marked ``GAP-n``; the numbers are the document's list of missing
mouths. Fakes only: no socket to anything outside the process, no file, no real clock.

One approved call passes, in order::

    CallGate (month)            -> stage MONTH
    canonicalize                -> stage BUILD
    SAG admit (head and body)   -> stage SAG
    ExactApproval check         -> stage APPROVAL
    EgressCheck                 -> stage EGRESS
    (the request record is kept)
    SpendLedger.hold_call       -> stage HOLD     (the ledger's own reason, G12)
    RevocationBook.check_issue  -> stage PERMIT
    Final Egress Inspector      -> stage INSPECT
    SendGate                    -> stage GATE, or sent
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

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
    Generations,
    PolicyHead,
    RestoreApplication,
    RestoreDecision,
    RestoredState,
    RestoreRefusedError,
    WitnessHeadMark,
    decide_restore,
    epoch_bound_action,
)
from agent_core.safety.approval import OwnerApprovalChannel, check_approval
from agent_core.safety.revocation import (
    ConfirmResult,
    Evidence,
    EvidenceKind,
    RevocationBook,
    RevocationCause,
    RevocationRecord,
    RevocationRefusedError,
)
from agent_core.safety.sag_checks import (
    CredentialScanner,
    Form,
    Label,
    Profile,
    RequestRecordOrder,
    RequestStep,
    SagAuditFacts,
    SagLimits,
    SagRefusedError,
    StoreRequest,
    Target,
    admit,
    request_head,
)
from agent_core.safety.sag_checks import fingerprint as sag_fingerprint
from agent_core.spend.admin_client import LedgerAdminStore
from agent_core.spend.approval import RunPlan, RunRequest, SpendApproval
from agent_core.spend.binding import BindingBook, RunPlanBinding, allocation_for
from agent_core.spend.chain import entry_hash, month_resume_message
from agent_core.spend.errors import SpendRefusedError
from agent_core.spend.ledger import SpendLedger
from agent_core.spend.month import BudgetMonthConfig, CallGate, budget_month
from agent_core.spend.signer import HmacSha256Signer
from agent_core.spend.state import SpendLedgerState
from agent_core.spend.store import SpendLedgerStore
from agent_core.spend.types import Allocate, MonthStop, SignedEntry
from agent_core.types.errors import ApprovalRejectedError
from agent_core.types.ids import ApprovalId, SiteId, TenantId, UserId
from agent_core.types.safety import ApproverRole, ExactApproval, SecretKey, SignedApproval
from agent_core_egress.check import Approval, egress_check
from agent_core_egress.destination import (
    DataLabel,
    DataPolicy,
    Deployment,
    Destination,
    DestinationRegistry,
    PolicyStatus,
    Purpose,
)
from agent_core_egress.errors import EgressRefusedError
from agent_core_egress.gate import Ack, AttemptState, Dispatch, Receipt, SendGate
from agent_core_egress.inspector import FinalEgressInspector
from agent_core_egress.inspector import fingerprint as inspector_fingerprint
from agent_core_egress.ledger_admin import LedgerAdminService
from agent_core_egress.request import (
    CanonicalRequest,
    Credential,
    SealedRequest,
    canonicalize,
    request_hash,
    seal,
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
# Attempt ends at which nothing left the host: the call's hold is given back.
_NOTHING_SENT = frozenset({AttemptState.ABORTED_BEFORE_DISPATCH, AttemptState.FAILED_DEFINITE})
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
    """GAP-1: what one ExactApproval approves for an egress call. The parts name an
    ``action_hash`` on both sides (ExactApproval, SealedRequest) but none says what it
    covers. Here: the destination, the keyed request hash (so the path and the body) and
    the largest cost of the call."""
    text = json.dumps(
        {"destination_id": destination_id, "max_cost": max_cost, "request_hash": request_hash_hex},
        sort_keys=True,
        separators=(",", ":"),
    )
    return "sha256:" + hashlib.sha256(text.encode()).hexdigest()


def bare(digest: str) -> str:
    """GAP-2: ExactApproval carries ``sha256:<hex>``; SealedRequest and Approval take
    the bare 64 hex characters."""
    return digest.removeprefix("sha256:")


def egress_labels(labels: frozenset[DataLabel]) -> frozenset[Label]:
    """GAP-3: the SAG and the Gateway each have their own label enum (same values)."""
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

    @property
    def sent(self) -> bool:
        return self.stage == "SENT"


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
    """The Gateway side of one PEP instance. GAP-4 (what is left of it): the parts have
    EgressCheck, the inspector and the gate, but no one entry that runs them in order.
    Since G12 the gate builds the bytes itself from the sealed request and sends only the
    request and the destination its Receipt names, so this class keeps no table."""

    def __init__(
        self,
        *,
        pep_instance_id: str,
        revocation_gen: int,
        registry: DestinationRegistry,
        transport: FakeTransport,
        clock: FakeClock,
        instances: FakePepInstances,
    ) -> None:
        self.pep_instance_id = pep_instance_id
        self.registry = registry
        self.transport = transport
        self.inspector = FinalEgressInspector(
            canaries=(CANARY,),
            fingerprint_key=_INSPECT_KEY,
            fingerprints=frozenset({inspector_fingerprint(SECRET, _INSPECT_KEY)}),
        )
        self.gate = SendGate(
            pep_instance_id=pep_instance_id,
            revocation_gen=revocation_gen,
            clock=clock,
            transport=transport,
            margin=0.5,
            instances=instances,
            registry=registry,
            key=SEAL_KEY,
        )

    def check(
        self,
        sealed: SealedRequest,
        approval: Approval,
        *,
        now: datetime,
        access_epoch: int,
        current_access_epoch: int,
    ) -> Destination:
        return egress_check(
            self.registry,
            sealed,
            key=SEAL_KEY,
            now=now,
            content_refs=frozenset(),
            denylist=frozenset(),
            access_epoch=access_epoch,
            current_access_epoch=current_access_epoch,
            approval=approval,
        )

    def inspect(self, sealed: SealedRequest) -> None:
        self.inspector.inspect(sealed.request)

    def send(self, sealed: SealedRequest, receipt_id: str, *, begin_only: bool = False) -> Dispatch:
        """``begin_only`` starts the attempt and leaves the writes to the caller
        (``Dispatch.step``), so a test can act while a request is partly written."""
        credential = Credential(destination_id=sealed.request.destination_id, value="fake")
        self.gate.grant_lease(3.0)  # the Supervisor's Lease (E 3.4), renewed for each send
        if begin_only:
            return self.gate.begin(receipt_id, sealed, credential)
        return self.gate.send(receipt_id, sealed, credential)


@dataclass
class _Durable:
    """What outlives a crash of P1 without being in the backup: the witness, P1's own
    mark of the witness head (G10; where it lives is GAP-12), the PEP instance registry
    and the stored ledger."""

    witness: FakeWitness = field(default_factory=FakeWitness)
    mark: WitnessHeadMark | None = None
    instances: FakePepInstances = field(default_factory=FakePepInstances)
    pep_count: int = 0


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
    ) -> None:
        self.durable = durable or _Durable()
        self.wall = wall or WallClock()
        self.mono = FakeClock()
        self.config = BudgetMonthConfig(timezone="UTC", margin=timedelta(minutes=30))
        self.call_gate = CallGate(config=self.config, clock=self.wall)
        # G13: a restore is carried out and kept by the part, not by fields of the glue
        self.restore_app: RestoreApplication | None = None
        self.raw_store = FakeSpendStore()
        self.raw_store.entries.extend(entries)
        self.admin_audit = FakeAudit()
        store: SpendLedgerStore = self.raw_store
        if via_admin:
            service = LedgerAdminService(
                backend=FakeBackend(self.raw_store),
                audit=self.admin_audit,
                clock=self.mono,
                p1_uid=os.getuid(),
                is_stopped=lambda: self.stopped,
            )
            store = LedgerAdminStore(SocketPairLink(service))
        self.ledger = SpendLedger(
            store=store, signer=p1_signer(), owner_verifier=owner_signer(), ledger_id=LEDGER_ID
        )
        self.book = BindingBook()
        self.approvals: dict[str, SpendApproval] = {}
        self.envelope_ids: set[str] = set()
        self.run_ids: set[str] = set()
        self.policy = PolicyHead(version_seq=1, policy_version="p-1", policy_hash=POLICY_HASH)
        self.generations = generations or Generations(
            owner_epoch=5, access_epoch=6, revocation_gen=9, worker_gen=2
        )
        self.owner_channel = OwnerApprovalChannel(_OWNER_APPROVAL_KEY)
        self.exact_uses: dict[str, int] = {}
        self.exact_revoked: set[str] = set()
        self.scanner = CredentialScanner(
            scan_key=_SCAN_KEY,
            fingerprints=frozenset({sag_fingerprint(SECRET, _SCAN_KEY)}),
            canaries=(CANARY,),
        )
        self.sag_audit = _SagAudit()
        self.request_records: list[str] = []
        self.registry = DestinationRegistry()
        self.registry.register(destination())
        self.registry.register(destination(OTHER_DEST, "other.local.test"))
        self.revocations = RevocationBook(revocation_gen=self.generations.revocation_gen)
        self._serial = 0
        self._call_pending: dict[str, int] = {}
        self.p3: FakeP3
        if with_pep:
            self.start_pep()

    # ------------------------------------------------------------ small helpers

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
        """G13: what an ExactApproval is signed for and checked against: the glue's
        action (GAP-1) tied to the owner epoch, so that no approval outlives a restore."""
        epoch = self.generations.owner_epoch if owner_epoch is None else owner_epoch
        return epoch_bound_action(action_digest(destination_id, request_hash_hex, max_cost), epoch)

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
        self.durable.mark = WitnessHeadMark(seq=record.seq, record_hash=witness_hash(record))
        self.witness.append(record)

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

    def start_pep(self) -> FakeP3:
        """A new PEP instance, registered with the revocation book (its id used once)."""
        self.durable.pep_count += 1
        pep_id = f"pep-{self.durable.pep_count}"
        gen = self.revocations.register_pep(EGRESS_ROLE, pep_id)
        self.p3 = FakeP3(
            pep_instance_id=pep_id,
            revocation_gen=gen,
            registry=self.registry,
            transport=FakeTransport(),
            clock=self.mono,
            instances=self.durable.instances,
        )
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
        if self.restore_app is not None:
            try:
                self.restore_app.check()
            except RestoreRefusedError as exc:  # the part decides; the glue names it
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
        binding = self.book.start(
            request, now=self.wall.now(), current_epoch=self.approval_epoch, run_recovering=False
        ).binding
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
        order = RequestRecordOrder()
        cost = approved.max_cost if max_cost is None else max_cost
        alloc_id = f"alloc-{run_id}"

        def end(stage: str, reason: str) -> CallResult:
            return CallResult(stage, reason, order.state, alloc_id=alloc_id, max_cost=cost)

        if self.restore_app is not None:
            try:
                self.restore_app.check()
            except RestoreRefusedError as exc:
                return end("RESTORE", exc.reason)
        # G13: a call needs the live binding of its Run (void after a restore).
        try:
            self.book.check_call(run_id, current_epoch=self.approval_epoch)
        except SpendRefusedError as exc:
            return end("BINDING", exc.reason)
        # E 39.2: the month and the time left before its boundary.
        try:
            window = self.call_gate.check(timedelta(seconds=CALL_SECONDS))
        except SpendRefusedError as exc:
            return end("MONTH", exc.reason)
        # C2 4.3, step by step.
        try:
            request = self.build(body, path, destination_id)
        except EgressRefusedError as exc:
            return end("BUILD", exc.reason)
        order.advance(RequestStep.BUILT)
        try:
            admit(
                StoreRequest(
                    target=Target.REQUEST_RECORD,
                    form=Form.BODY,
                    data=request.body,
                    # G12 (was GAP-7): the SAG is shown the head as well as the body
                    head=request_head(
                        method=request.method,
                        path=request.path,
                        query=request.query,
                        headers=request.headers,
                    ),
                    labels=egress_labels(labels),
                    encryption_key_id="run-key-1",
                    lineage_ref="lineage-1",
                    retention_days=7,
                    profile=Profile.STANDARD,
                ),
                scanner=self.scanner,
                limits=_LIMITS,
                audit_key=_AUDIT_KEY,
                audit=self.sag_audit,
            )
        except SagRefusedError as exc:
            order.sag_refused()
            return end("SAG", exc.reasons[0])
        order.advance(RequestStep.SAG_ADMITTED)
        hash_hex = request_hash(request, SEAL_KEY)
        action = self.approved_action(destination_id, hash_hex, cost)
        now = self.wall.now()
        try:
            exact = check_approval(
                approved.signed,
                key=_OWNER_APPROVAL_KEY,
                action_hash=action,
                tenant_id=TENANT,
                now_ms=int(now.timestamp() * 1000),
                max_ttl_ms=MAX_APPROVAL_TTL_MS,
                uses=self.exact_uses.get(approved.approval_id, 0),
                revoked=approved.approval_id in self.exact_revoked,
            )
        except ApprovalRejectedError as exc:
            return end("APPROVAL", exc.reasons[0])
        sealed = seal(request, labels=labels, action_hash=bare(action), key=SEAL_KEY)
        try:
            self.p3.check(
                sealed,
                Approval(action_hash=bare(exact.action_hash), request_hash=approved.request_hash),
                now=now,
                access_epoch=self.generations.access_epoch,
                current_access_epoch=self.generations.access_epoch,
            )
        except EgressRefusedError as exc:
            return end("EGRESS", exc.reason)
        order.advance(RequestStep.EGRESS_CHECKED)
        self.request_records.append(hash_hex)
        order.advance(RequestStep.RECORD_STORED)
        return self._permit_and_send(
            order, sealed, exact, end, alloc_id, cost, begin_only, window.month
        )

    def _permit_and_send(
        self,
        order: RequestRecordOrder,
        sealed: SealedRequest,
        exact: ExactApproval,
        end: Callable[[str, str], CallResult],
        alloc_id: str,
        cost: int,
        begin_only: bool,
        month: str,
    ) -> CallResult:
        # The id names the PEP instance (used once, also over a restore): a hold id of
        # before a restore never comes again (the ledger refuses a reused one).
        call_id = self._next(f"call-{self.p3.pep_instance_id}")
        # G12 (was GAP-5): the ledger holds the call's largest cost, and refuses a
        # stopped month, another month, a released or unknown allocation and a cost above
        # what is left. Taken before the approval is used; given back if nothing is sent.
        try:
            self.ledger.hold_call(alloc_id=alloc_id, hold_id=call_id, month=month, amount=cost)
        except SpendRefusedError as exc:
            return end("HOLD", exc.reason)
        self._call_pending[call_id] = cost
        held = CallResult("", "", None, call_id=call_id, alloc_id=alloc_id, max_cost=cost)
        scope = f"egress:{sealed.request.destination_id}"  # GAP-8: the scope's name
        try:
            gen = self.revocations.check_issue(scope)
        except RevocationRefusedError as exc:
            self._charge(held, confirmed=0, pending=0, phase="not-sent")
            return end("PERMIT", exc.reason)
        # The approval is used now, whatever happens after (max_uses 1).
        self.exact_uses[exact.approval_id] = self.exact_uses.get(exact.approval_id, 0) + 1
        now_mono = self.mono.now()
        left_s = (exact.expires_at_ms - int(self.wall.now().timestamp() * 1000)) / 1000
        receipt = Receipt(
            receipt_id=f"rcpt-{call_id}",
            permit_id=f"permit-{call_id}",
            attempt_id=f"att-{call_id}",
            pep_instance_id=self.p3.pep_instance_id,
            revocation_gen=gen,
            expires_mono=now_mono + CALL_SECONDS,
            approval_expires_mono=now_mono + left_s,  # GAP-6 (rest): wall time to the gate's clock
            request_hash=sealed.request_hash,
            destination_id=sealed.request.destination_id,
        )
        self.p3.gate.accept_receipt(receipt)
        order.advance(RequestStep.PERMIT_CONSUMED)
        try:
            self.p3.inspect(sealed)
        except EgressRefusedError as exc:
            self._charge(held, confirmed=0, pending=0, phase="not-sent")
            return end("INSPECT", exc.reason)
        order.advance(RequestStep.INSPECTED)
        assert order.may_send()
        dispatch = self.p3.send(sealed, receipt.receipt_id, begin_only=begin_only)
        if dispatch.written:
            order.advance(RequestStep.SENT)
        stage = "SENT" if dispatch.written else ("STARTED" if dispatch.unfinished else "GATE")
        if stage == "GATE" and dispatch.state in _NOTHING_SENT:
            # nothing left the host: the hold is given back (the approval stays used)
            self._charge(held, confirmed=0, pending=0, phase="not-sent")
        return CallResult(
            stage=stage,
            reason=dispatch.reason or "",
            order=order.state,
            call_id=call_id,
            alloc_id=alloc_id,
            max_cost=cost,
            receipt_id=receipt.receipt_id,
            dispatch=dispatch,
        )

    # ------------------------------------------------------------ after the send

    def _charge(self, result: CallResult, *, confirmed: int, pending: int, phase: str) -> None:
        """The CHARGE of the Spend Ledger is the allocation's totals, not a difference:
        the caller keeps the sums (GAP-15)."""
        view = self.state().allocation(result.alloc_id)
        assert view is not None
        before = self._call_pending.pop(result.call_id, 0)
        self.ledger.charge(
            alloc_id=result.alloc_id,
            charge_id=f"charge-{result.call_id}-{phase}",
            actual_confirmed=view.actual_confirmed + confirmed,
            pending_unknown=view.pending_unknown - before + pending,
        )
        if pending:
            self._call_pending[result.call_id] = pending
        self.witness_checkpoint()

    def answer(self, result: CallResult, *, actual: int) -> None:
        """The answer came: the attempt is COMPLETED and its real cost is charged."""
        assert result.dispatch is not None
        result.dispatch.complete()
        self._charge(result, confirmed=actual, pending=0, phase="done")

    def answer_lost(self, result: CallResult) -> None:
        """No answer can be read, or the write ended unknown: OUTCOME_UNKNOWN, and the
        call's largest cost stays held (the hold taken before the permit)."""
        assert result.dispatch is not None
        if result.dispatch.written:
            result.dispatch.receive_failed()
        self._charge(result, confirmed=0, pending=result.max_cost, phase="unknown")

    def owner_resumes_after_restore(self) -> None:
        """R5: only the owner lifts the stop a restore leaves (the part refuses a
        blocked restore and one that was not applied)."""
        assert self.restore_app is not None
        self.restore_app.owner_resume()

    def reconcile(self, result: CallResult, *, actual: int) -> None:
        """Later the real cost is learned: the pending amount becomes the confirmed one."""
        self._charge(result, confirmed=actual, pending=0, phase="reconciled")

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
        ack = self.p3.gate.revoke(record.revocation_gen)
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
            seen_head=self.durable.mark,
        )
        application = RestoreApplication(decision)  # R5: STOPPED until the owner resumes
        restored.restore_app = application
        for approval in backup.approvals:
            restored.book.register(approval)
            restored.approvals[approval.approval_id] = approval
        if not decision.open:
            application.apply(ledger=restored.ledger, bindings=restored.book)  # R7
            return decision, restored
        assert decision.new_generations is not None
        restored._witness_floor(decision.new_generations)  # the floor first, then the raise
        restored.generations = decision.new_generations
        restored.book.advance_epoch(restored.approval_epoch)
        survivors = [self.p3.gate] if hasattr(self, "p3") else []
        application.apply(ledger=restored.ledger, bindings=restored.book, peps=survivors)
        restored.revocations = RevocationBook(
            revocation_gen=decision.new_generations.revocation_gen
        )
        restored.start_pep()
        return decision, restored
