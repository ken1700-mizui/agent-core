"""The P2 broker: request handling and the AF_UNIX serve loop (sandbox design 7.6).

Order of every request (``handle``), refusing at the first failure with
nothing changed:

1. the peer is the P1 user (``SO_PEERCRED``, checked before reading);
2. one frame within the size limit; strict JSON; a MAC that verifies;
   the schema, the fixed kinds, the typed body; envelope and body agree;
3. the execution record is usable (opened, locked, not broken);
4. the owner epoch is not older than the highest one recorded;
5. the kind's own rules (profile and program allowed; at most one start per
   Receipt; collect only when finished; reap only when nothing runs).

Then the epoch high-water mark is raised (an authenticated request only) and,
for a start, ``ACCEPTED`` is recorded and synced before the backend is asked
to run. Deadlines are P2's: an execution past its ``deadline_ms`` (P2's own
monotonic clock) is stopped, independently of P1, by ``tick``. ``tick`` also
runs on its own cycle (``start_watchdog``); requests and ticks share one lock,
so a tick waits at most for the request being handled, whose backend calls
and socket operations all have timeouts (B1A-05).

Containment (B1A-03) is decided at the start from what the backend verified
and kept in the record; every answer about a Receipt carries it.

P2 never reads or writes the Journal or the ledger.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import socket
import stat
import struct
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

from pydantic import BaseModel, ValidationError

from agent_core.types import broker_ipc as ipc
from agent_core.types.ids import AttemptId, BrokerInstanceId, ReceiptId
from agent_core.types.safety import SecretKey
from agent_core.types.sandbox import (
    NOTHING_RUNS,
    CollectRequest,
    CollectResult,
    Containment,
    PrepareRequest,
    PrepareResult,
    ReapRequest,
    ReapResult,
    SandboxState,
    StartRequest,
    StartResult,
    StartStatus,
    StatusRequest,
    StatusResult,
    StopRequest,
    StopResult,
)
from agent_core.types.sandbox_io import DEFAULT_LIMITS, InputBundle, OutputFile, check_limits
from agent_core.types.supervisor import DsHealth, DsRefusal, Registration
from agent_core_broker.bundle import BundleRefusedError, read_bundle
from agent_core_broker.docker_api import DockerError
from agent_core_broker.record import ExecutionRecord, ExecutionRecordError
from agent_core_broker.staging import StagingCleanupError
from agent_core_supervisor.client import DsUnavailableError, SupervisorPort
from agent_core_supervisor.supervisor import DsRefusedError

EMPTY_INPUT_REF = InputBundle(files=()).bundle_ref()  # a program without input

_PEERCRED = struct.Struct("3i")
CONNECTION_TIMEOUT_S = 5.0


class Monotonic(Protocol):
    def monotonic_ms(self) -> int: ...


BootClock = Callable[[], tuple[str, int]]


def system_boot_clock() -> tuple[str, int]:
    """(boot ID, ms since boot): the kernel's CLOCK_BOOTTIME, which wall-clock
    changes do not move and which survives a restart of P2 (not of the host)."""
    boot_id = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    return boot_id, time.clock_gettime_ns(time.CLOCK_BOOTTIME) // 1_000_000


class _RefusedError(Exception):
    def __init__(self, code: ipc.RefusalCode) -> None:
        super().__init__(code.value)
        self.code = code


# D112 (T11-F1, C2-N1): a backend (Docker) call is tried at most this many times
# when it fails with a transient error (a timeout, an unexpected answer).
BACKEND_ATTEMPTS = 3
# D113 (T11-F1 follow-up): the retries of one backend operation (every try after
# the first) take at most this long in total. A retry runs under the sandbox's
# ``time_limit`` of what is left, and none starts once it is spent. Provisional
# (with BACKEND_ATTEMPTS): the production values are decided before B8 (OD-87-10).
RETRY_BUDGET_MS = 3_000
# D118 (P115-N1): the enforcement of due deadlines takes at most DUE_BUDGET_MS in
# one tick (or one request), each receipt at most DUE_TRY_MS (its observe and
# stop together, under the sandbox's time_limit); what does not fit waits for
# the next tick. D118 (P115-N3): a request (the tick before it and its own
# backend calls) ends within REQUEST_BUDGET_MS, shorter than P1's client
# timeout (5 s); the tick before it stops after REQUEST_TICK_MS (the rest is
# the watchdog's). A watchdog tick holds the lock a request waits for: it ends
# within TICK_BUDGET_MS (the rest is its next tick), so a request is answered
# within TICK_BUDGET_MS + REQUEST_BUDGET_MS, still shorter than P1's timeout.
# D120 (P118 #2): "its own backend calls" are every call to the sandbox (Docker),
# the START path's too (create, start_created, start, pid_of). D121 (D120
# decision 1): the Deadline Supervisor's calls during a START (status, reserve,
# register, confirm_start, started) are under REQUEST_BUDGET_MS too: each runs
# within min(the supervisor client's own bound (5 s), what is left of the
# request), and none starts once nothing is left (``_ds``). D121 (P119 #1): the
# discard of a created container after the supervisor refused it is under it
# too; what does not fit is left to the watchdog (``_discard_or_leave``).
# Provisional, like RETRY_BUDGET_MS (OD-87-10).
DUE_BUDGET_MS = 3_000
DUE_TRY_MS = 1_000
REQUEST_BUDGET_MS = 3_000
REQUEST_TICK_MS = 1_000
TICK_BUDGET_MS = 1_500
_KEPT_ERRORS = 100


class _RequestTimeSpentError(Exception):
    """D120 (P118 #2): nothing was left of the request for a START call."""


class _BackendError(Exception):
    """A backend call that still failed after ``BACKEND_ATTEMPTS`` tries or once
    ``RETRY_BUDGET_MS`` was spent (the last error is its ``__cause__``)."""


def _grace(entry: dict[str, Any]) -> int:
    return int(entry.get("grace_ms", 0))


def _keep(errors: list[str], text: str) -> None:
    errors.append(text[:300])
    del errors[:-_KEPT_ERRORS]


_BODIES: dict[ipc.RequestKind, type[BaseModel]] = {
    ipc.RequestKind.PREPARE: PrepareRequest,
    ipc.RequestKind.START: StartRequest,
    ipc.RequestKind.STATUS: StatusRequest,
    ipc.RequestKind.STOP: StopRequest,
    ipc.RequestKind.COLLECT: CollectRequest,
    ipc.RequestKind.REAP: ReapRequest,
}


def peer_uid(sock: socket.socket) -> int:
    _pid, uid, _gid = _PEERCRED.unpack(
        sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, _PEERCRED.size)
    )
    return int(uid)


class Watchdog:
    """Runs ``tick`` every ``cycle_s``; records how late each tick started."""

    def __init__(self, broker: Broker, cycle_s: float) -> None:
        self._broker = broker
        self._cycle = cycle_s
        self._stop = threading.Event()
        self.ticks = 0
        self.max_delay_s = 0.0
        self.errors: list[str] = []
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while True:
            scheduled = time.monotonic() + self._cycle
            if self._stop.wait(self._cycle):
                return
            try:
                self._broker.tick()
            except ExecutionRecordError as exc:
                _keep(self.errors, str(exc))  # the record is then unusable: starts refused
            except Exception as exc:  # noqa: BLE001 -- D112: recorded; starts refused
                # D112 (T11-F1): an unexpected error in one tick never ends the
                # watchdog. Recorded; new starts are refused until a tick succeeds.
                _keep(self.errors, f"{type(exc).__name__}: {exc}")
                self._broker.backend_unhealthy = f"tick: {type(exc).__name__}"
            self.ticks += 1
            self.max_delay_s = max(self.max_delay_s, time.monotonic() - scheduled)

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=5)


class Broker:
    def __init__(
        self,
        *,
        record: ExecutionRecord | None,
        record_error: str | None,
        sandbox: Any,
        key: SecretKey,
        p1_uid: int,
        instance_id: BrokerInstanceId,
        clock: Monotonic,
        allowed_profiles: frozenset[str],
        supervisor: SupervisorPort | None,
        diagnostics_without_supervisor: bool = False,
        boot: BootClock = system_boot_clock,
        inbox: Path | None = None,
        require_bounded_supervisor: bool = True,
    ) -> None:
        # S-R04 (D21): where P1 places input bundles (named by workspace_ref).
        self._inbox = inbox
        self._inputs: dict[str, Path] = {}
        # S-R01 (D20): every start is registered with the Deadline Supervisor
        # first. Without one, nothing starts, unless this broker was explicitly
        # opened for the dev environment's fixed diagnostics (D17): never a
        # formal path, never untrusted code.
        self._supervisor = supervisor
        self._diagnostics_only = diagnostics_without_supervisor
        # D122 (D122-1 decision 4): a supervisor port without ``time_limit``
        # (an in-process supervisor: tests only) cannot be bounded by the
        # request; every START is refused with it, before anything is
        # created or registered. D128 (B5): the requirement is the DEFAULT
        # (D122: an option that only P2's own launch, ``python -m
        # agent_core_broker``, turned on); only a caller that says
        # ``require_bounded_supervisor=False`` -- the tests' in-process
        # broker -- takes an unbounded port.
        self._unbounded_supervisor = (
            require_bounded_supervisor
            and supervisor is not None
            and not callable(getattr(supervisor, "time_limit", None))
        )
        self._boot = boot
        self._record = record
        self._opened = record  # closed by ``close`` even after the record broke
        self.record_error = record_error
        self.sandbox: Any = sandbox  # a SandboxBackend (fake or Docker)
        self._key = key
        self._p1_uid = p1_uid
        self._instance = instance_id
        self._clock = clock
        self._profiles = allowed_profiles
        self._lock = threading.Lock()
        # Connections that ended before the answer was sent (last 100 kinds).
        self.connection_errors: list[str] = []
        # D112: backend errors (each failed try), replies too large for the frame,
        # and why the last tick could not enforce every deadline (None: it could;
        # otherwise new starts are refused before acceptance).
        self.backend_errors: list[str] = []
        self.response_errors: list[str] = []
        self.backend_unhealthy: str | None = None
        # D113: receipts whose expiry this tick already handled (None outside a
        # tick) and failures of the deadline enforcement done between retries.
        # D118: in a request, the receipts tried by its tick and by its own
        # operations (one set for the whole request).
        self._handled: set[ReceiptId] | None = None
        self._due_failure: str | None = None
        # D118 (P115-N1): what the enforcement of this tick (or request) spent,
        # the receipts whose last enforcement failed (tried after the others),
        # and when each deadline stop was first asked for (its grace counts
        # from then, across stops cut short).
        self._due_spent = 0
        self._due_failed_last: set[ReceiptId] = set()
        self._stop_asked: dict[ReceiptId, int] = {}
        # D120 (P118 #1): when each receipt's enforcement was last tried (the
        # order of the tries: a number that only grows), so the failed ones
        # take turns, the one tried longest ago first.
        self._due_tried: dict[ReceiptId, int] = {}
        self._due_tries = 0
        # D118 (P115-N3): the end of the current request and of the tick before
        # it (broker clock, ms; None outside a request).
        self._request_end: int | None = None
        self._tick_end: int | None = None
        self._observe_failed_last: set[ReceiptId] = set()
        # D121 (P119 #1): created containers (never started) whose discard did
        # not end within their START request: every tick tries them again
        # (within the tick), and a START of such a receipt is refused. In the
        # order of their last try (a failed one goes last: they take turns).
        # D122 (D122-1 decision 9): while one is left, every new START is
        # refused (any receipt). Decision 10: also the never-started leftovers
        # of a restart whose removal failed (``recover_backend``).
        self._left_to_discard: dict[ReceiptId, None] = {}
        # D122 (D122-1 decision 8): the supervisor's ``release`` the same way:
        # within what is left of the request (or tick); one that cannot end
        # there is left to the watchdog (every tick tries it again).
        self._left_to_release: dict[ReceiptId, None] = {}

    @classmethod
    def open(
        cls,
        *,
        record_path: Path,
        sandbox: Any,
        key: SecretKey,
        p1_uid: int,
        instance_id: BrokerInstanceId,
        clock: Monotonic,
        allowed_profiles: frozenset[str],
        supervisor: SupervisorPort | None,
        diagnostics_without_supervisor: bool = False,
        boot: BootClock = system_boot_clock,
        inbox: Path | None = None,
        require_bounded_supervisor: bool = True,
    ) -> Broker:
        """A broker whose record cannot be opened (missing, broken, held by another
        broker) still answers, refusing everything."""
        try:
            record: ExecutionRecord | None = ExecutionRecord.open(record_path, key)
            error = None
        except ExecutionRecordError as exc:
            record, error = None, f"{exc.code}: {exc}"
        return cls(
            record=record,
            record_error=error,
            sandbox=sandbox,
            key=key,
            p1_uid=p1_uid,
            instance_id=instance_id,
            clock=clock,
            allowed_profiles=allowed_profiles,
            supervisor=supervisor,
            diagnostics_without_supervisor=diagnostics_without_supervisor,
            boot=boot,
            inbox=inbox,
            require_bounded_supervisor=require_bounded_supervisor,
        )

    def _boot_now(self) -> tuple[str, int] | None:
        try:
            return self._boot()
        except (OSError, ValueError):
            return None  # cannot restore deadlines across a restart: stop them (S-R02)

    def close(self) -> None:
        with self._lock:
            if self._opened is not None:
                self._opened.close()
            self._record = None

    def record_state(self, receipt_id: ReceiptId) -> SandboxState:
        with self._lock:
            record = self._opened
            return SandboxState.NOT_SEEN if record is None else record.state(receipt_id)

    @property
    def discards_left(self) -> frozenset[ReceiptId]:
        """D121 (P119 #1): the created containers (never started) whose discard
        is left to the watchdog."""
        with self._lock:
            return frozenset(self._left_to_discard)

    @property
    def releases_left(self) -> frozenset[ReceiptId]:
        """D122 (D122-1 decision 8): the supervisor releases left to the watchdog."""
        with self._lock:
            return frozenset(self._left_to_release)

    def start_watchdog(self, cycle_s: float) -> Watchdog:
        return Watchdog(self, cycle_s)

    def recover_backend(self) -> list[str]:
        """After a restart: record the result of leftovers that ended while P2 was
        down, then reap every leftover whose result is recorded (or that the record
        does not know); keep the running ones, whose deadlines ``tick`` enforces by
        wall clock. Returns what was done, for the log."""
        adopt = getattr(self.sandbox, "adopt", None)
        if adopt is None:
            return []
        done: list[str] = []
        with self._lock:
            record = self._usable_record()
            never_started = getattr(self.sandbox, "never_started", None)
            for receipt, _cid, running, _deadline in adopt():
                state = record.state(receipt)
                if (
                    state is SandboxState.ACCEPTED
                    and not running
                    and never_started is not None
                    and never_started(receipt)
                ):
                    # Created and accepted, but P2 died before the start (D22): the
                    # container is removed and must never start now. Nothing ran.
                    record.stopped(receipt, reason="never-started-before-restart")
                    done.append(self._reap_left(receipt, record, "never started"))
                    continue
                if state is SandboxState.ACCEPTED and running:
                    done.append(f"kept {receipt} (running; its deadline is enforced)")
                    continue
                if state is SandboxState.ACCEPTED:
                    state = self._observe(receipt, record)  # records the result first
                    if state not in NOTHING_RUNS:
                        done.append(f"kept {receipt} ({state.value})")
                        continue
                if running:
                    self.sandbox.stop(receipt, 0)
                try:
                    self.sandbox.reap(receipt)
                except StagingCleanupError as exc:
                    done.append(f"clean-up failed {receipt}: {exc}")  # retried by a reap
                    if state is SandboxState.NOT_SEEN:
                        # D122 (D122-1 decision 10): a container the record does
                        # not know was never accepted (a START's discard that a
                        # restart cut short): left to discard, so no START is
                        # taken until it is gone (decision 9)
                        self._left_to_discard[receipt] = None
                    continue
                self._release(receipt)
                done.append(f"reaped {receipt} ({state.value})")
            sweep = getattr(self.sandbox, "sweep_staging", None)
            if sweep is not None:
                done.extend(f"swept {name}" for name in sweep())
        return done

    def _reap_left(self, receipt: ReceiptId, record: ExecutionRecord, why: str) -> str:
        try:
            self.sandbox.reap(receipt)
        except StagingCleanupError as exc:
            record.update(receipt, cleanup_error=type(exc).__name__)
            self._left_to_discard[receipt] = None  # D122 (decision 10): never started
            return f"clean-up failed {receipt} ({why}): {exc}"
        record.reaped(receipt, reason="never-started-before-restart")
        self._release(receipt)
        return f"reaped {receipt} ({why})"

    def record_latest(self, receipt_id: ReceiptId) -> dict[str, Any] | None:
        with self._lock:
            record = self._opened
            return None if record is None else record.latest(receipt_id)

    # ------------------------------------------------------------ responses

    def _response(
        self,
        request: ipc.BrokerRequest | None,
        *,
        refusal: ipc.RefusalCode | None = None,
        body: BaseModel | dict[str, Any] | None = None,
    ) -> bytes:
        if isinstance(body, BaseModel):
            body = body.model_dump(mode="json")
        attempt = None if request is None or request.attempt_id is None else request.attempt_id
        data: dict[str, Any] = {
            "version": ipc.PROTOCOL_VERSION,
            "kind": None if request is None else request.kind.value,
            "request_id": None if request is None else str(request.request_id),
            "attempt_id": None if attempt is None else str(attempt),
            "broker_instance_id": str(self._instance),
            "ok": refusal is None,
            "refusal": None if refusal is None else refusal.value,
            "body": body if refusal is None else None,
        }
        payload = ipc.encode_request(ipc.sign_response(data, self._key))
        if len(payload) > ipc.MAX_MESSAGE_BYTES and refusal is None:
            # D112 (T11-F5): a reply too large for the frame (e.g. COLLECT within
            # P2's own output limits, non-ASCII paths) is found before it is sent
            # and answered as a refusal; nothing is copied out.
            kind = "" if request is None else request.kind.value
            _keep(self.response_errors, f"{kind}: reply too large ({len(payload)} bytes)")
            return self._response(request, refusal=ipc.RefusalCode.SANDBOX_FAILURE)
        return ipc.frame(payload)

    # ------------------------------------------------------------ handling

    def handle(self, data: bytes, *, peer_uid: int) -> bytes:
        if peer_uid != self._p1_uid:
            return self._response(None, refusal=ipc.RefusalCode.PEER)
        try:
            request = ipc.decode_request(ipc.unframe(data), self._key)
        except ipc.IpcAuthenticationError:
            return self._response(None, refusal=ipc.RefusalCode.AUTHENTICATION)
        except ipc.IpcFormatError:
            return self._response(None, refusal=ipc.RefusalCode.MALFORMED)
        with self._lock:
            # D118 (P115-N3): the request ends within REQUEST_BUDGET_MS; every
            # receipt is tried at most once by its enforcement (P115-N1).
            self._request_end = self._clock.monotonic_ms() + REQUEST_BUDGET_MS
            self._handled, self._due_spent, self._due_failure = set(), 0, None
            try:
                body = self._body(request)
                record = self._usable_record()
                if request.owner_epoch < record.epoch:
                    raise _RefusedError(ipc.RefusalCode.STALE_EPOCH)
                self._tick_before(record)
                result = self._dispatch(request, body, record)
            except _RefusedError as refused:
                return self._response(request, refusal=refused.code)
            except ExecutionRecordError as exc:
                self._record, self.record_error = None, f"{exc.code}: {exc}"
                return self._response(request, refusal=ipc.RefusalCode.RECORD_UNAVAILABLE)
            finally:
                self._request_end = self._tick_end = None
                self._handled = None
        return self._response(request, body=result)

    def _tick_before(self, record: ExecutionRecord) -> None:
        """D116 (P113-F1): the tick before a request. A record error is the
        record's (RECORD_UNAVAILABLE); any other error that still escapes the
        tick is recorded, keeps new starts refused, and the request is answered
        with a refusal (SANDBOX_FAILURE) -- never left unanswered.

        D118 (P115-N3): the tick before a request ends after REQUEST_TICK_MS;
        what does not fit is the watchdog's next tick."""
        self._tick_end = self._clock.monotonic_ms() + REQUEST_TICK_MS
        try:
            self._tick(record)
        except (ExecutionRecordError, _RefusedError):
            raise
        except Exception as exc:
            _keep(self.backend_errors, f"tick: {type(exc).__name__}: {exc}")
            self.backend_unhealthy = self.backend_unhealthy or f"tick: {type(exc).__name__}"
            raise _RefusedError(ipc.RefusalCode.SANDBOX_FAILURE) from exc
        finally:
            self._tick_end = None

    def _backend(self, what: str, call: Callable[..., Any], *args: Any) -> Any:
        """D112 (T11-F1, C2-N1): one backend call, tried at most
        ``BACKEND_ATTEMPTS`` times on a transient error; every failed try is
        recorded in ``backend_errors``. A failure that remains raises
        ``_BackendError``: a request is answered SANDBOX_FAILURE, a tick keeps
        new starts refused. Nothing ends the watchdog or ``serve()`` silently.

        D113: the retries (every try after the first) take at most
        ``RETRY_BUDGET_MS`` in total: each runs under the sandbox's
        ``time_limit`` of what is left, and none starts once it is spent (the
        failure that remains is recorded and raised as before). Before every
        retry, every other execution already past its deadline is stopped first
        (``_enforce_due``), so a due deadline never waits for these retries.

        D116 (P113-F1): an error that is neither a Docker nor an OS error is
        recorded and raised as ``_BackendError`` at once (not retried).

        D118 (P115-N1): once the budget (or the time of the request or tick)
        is spent no enforcement starts (the operation ends). D118 (P115-N3):
        every try, the first too, runs within what is left of the request and
        of the tick (the tick before a request, or the watchdog's); none
        starts once nothing is left. The retry budget still bounds the retries
        where no request or tick bounds them."""
        last: Exception | None = None
        spent = 0
        for attempt in range(BACKEND_ATTEMPTS):
            left = RETRY_BUDGET_MS - spent
            if attempt and left <= 0:
                _keep(self.backend_errors, f"{what}: the retry budget is spent")
                break
            if self._time_spent(what):
                break
            if attempt:
                self._enforce_due()
                if self._time_spent(what):
                    break
            cap = self._cap_ms()
            limit = left if attempt else None
            if cap is not None:
                limit = cap if limit is None else min(limit, cap)
            began = self._clock.monotonic_ms()
            try:
                if limit is None:
                    return call(*args)  # nothing bounds it but Docker's own timeout
                with self.sandbox.time_limit(limit / 1000):
                    return call(*args)
            except (StagingCleanupError, ExecutionRecordError):
                raise  # its own rule (D22): recorded, refused, retried by the next reap
            except (DockerError, OSError) as exc:
                last = exc
                _keep(self.backend_errors, f"{what}: {type(exc).__name__}: {exc}")
            except Exception as exc:
                # D116 (P113-F1): any other error (an answer the backend cannot
                # parse, a bug) is not transient: recorded, not retried, and it
                # is this call's failure like a Docker error that remains.
                _keep(self.backend_errors, f"{what}: {type(exc).__name__}: {exc}")
                raise _BackendError(what) from exc
            if attempt:
                spent += self._clock.monotonic_ms() - began
        raise _BackendError(what) from last

    def _time_spent(self, what: str) -> bool:
        """D118: whether nothing is left of the current request or tick (then
        recorded: no try, and no enforcement, starts)."""
        cap = self._cap_ms()
        if cap is not None and cap <= 0:
            _keep(self.backend_errors, f"{what}: the time of the request or tick is spent")
            return True
        return False

    def _cap_ms(self) -> int | None:
        """D118: what is left of the current request and of the current tick
        (the tick before a request, or the watchdog's), or None outside both."""
        ends = [end for end in (self._request_end, self._tick_end) if end is not None]
        return None if not ends else min(ends) - self._clock.monotonic_ms()

    def _within_request(self, what: str, call: Callable[..., Any], *args: Any, **kw: Any) -> Any:
        """D120 (P118 #2): one backend call of the START path (``create``,
        ``start_created``, ``start``, ``pid_of``, a stop of an unsupervised
        container), run once within what is left of the request (the
        sandbox's ``time_limit``); none starts once nothing is left
        (``_RequestTimeSpentError``). The caller answers it as before: a
        refusal before the acceptance is "not run", after it SANDBOX_FAILURE."""
        cap = self._cap_ms()
        if cap is None:
            return call(*args, **kw)  # outside a request (not on the START path)
        if cap <= 0:
            _keep(self.backend_errors, f"{what}: the time of the request is spent")
            raise _RequestTimeSpentError(what)
        with self.sandbox.time_limit(cap / 1000):
            return call(*args, **kw)

    def _ds(self, what: str, call: Callable[..., Any], *args: Any) -> Any:
        """D121 (D120 decision 1): one Deadline Supervisor call of the START
        path (``status``, ``reserve``, ``register``, ``confirm_start``,
        ``started``; D122: ``release``, in a request or a tick), run within
        what is left of the request (or tick): the supervisor
        client's ``time_limit`` cuts the call's own bound (5 s) to it. None
        starts once nothing is left: that is ``DsUnavailableError``, answered
        as any unavailable supervisor (before the acceptance
        DEADLINE_UNAVAILABLE, "not run"; ``started`` records it). A port with
        no ``time_limit`` is an in-process supervisor (tests): no socket to
        wait on."""
        cap = self._cap_ms()
        if cap is None:
            return call(*args)  # outside a request (not on the START path)
        if cap <= 0:
            raise DsUnavailableError(f"{what}: the time of the request is spent")
        limit = getattr(self._supervisor, "time_limit", None)
        if limit is None:
            return call(*args)
        with limit(cap / 1000):
            return call(*args)

    def _answering(self, what: str, call: Callable[..., Any], *args: Any) -> Any:
        """A backend call while answering a request: a failure that remains is
        the request's SANDBOX_FAILURE (nothing is changed by it)."""
        try:
            return self._backend(what, call, *args)
        except _BackendError as exc:
            raise _RefusedError(ipc.RefusalCode.SANDBOX_FAILURE) from exc

    def _usable_record(self) -> ExecutionRecord:
        if self._record is None or self._record.broken is not None:
            raise _RefusedError(ipc.RefusalCode.RECORD_UNAVAILABLE)
        return self._record

    def _body(self, request: ipc.BrokerRequest) -> BaseModel | None:
        model = _BODIES.get(request.kind)
        if model is None:  # SELF_DIAGNOSE has no body fields
            if request.body:
                raise _RefusedError(ipc.RefusalCode.MALFORMED)
            return None
        try:
            body = model.model_validate_json(json.dumps(request.body))
        except ValidationError as exc:
            raise _RefusedError(ipc.RefusalCode.MALFORMED) from exc
        same_ids = (
            getattr(body, "request_id", None) == request.request_id
            and getattr(body, "attempt_id", None) == request.attempt_id
        )
        if not same_ids:
            raise _RefusedError(ipc.RefusalCode.MALFORMED)
        if isinstance(body, StartRequest) and body.owner_epoch != request.owner_epoch:
            raise _RefusedError(ipc.RefusalCode.MALFORMED)
        return body

    def _dispatch(
        self, request: ipc.BrokerRequest, body: BaseModel | None, record: ExecutionRecord
    ) -> BaseModel | dict[str, Any]:
        if body is None:
            record.raise_epoch(request.owner_epoch)
            return {"record_usable": True}
        if isinstance(body, StartRequest):
            return self._start(body, record)  # raises the epoch itself, before ACCEPTED
        handlers: dict[ipc.RequestKind, Callable[[Any, ExecutionRecord], BaseModel]] = {
            ipc.RequestKind.PREPARE: self._prepare,
            ipc.RequestKind.STATUS: self._status,
            ipc.RequestKind.STOP: self._stop,
            ipc.RequestKind.COLLECT: self._collect,
            ipc.RequestKind.REAP: self._reap,
        }
        result = handlers[request.kind](body, record)
        record.raise_epoch(request.owner_epoch)
        return result

    # ------------------------------------------------------------ kinds

    def _prepare(self, body: PrepareRequest, record: ExecutionRecord) -> PrepareResult:
        del record
        ready = bool(getattr(self.sandbox, "ready", True))  # Docker: self-diagnosis passed
        ready = ready and self._boot_now() is not None  # S-R02: a restorable deadline
        prepared = ready and body.sandbox_profile_hash in self._profiles
        if prepared:
            prepared = self._stage_input(body)
        return PrepareResult(
            request_id=body.request_id, attempt_id=body.attempt_id, prepared=prepared
        )

    def _stage_input(self, body: PrepareRequest) -> bool:
        """S-R04: a bundle named by the approved workspace_ref, checked (regular
        file, size, digests, reference) and staged read-only; False refuses.

        D120 (C02 T11-F4): without an inbox no input can be delivered: only a
        program without input is prepared (never run without its input)."""
        if body.workspace_ref == EMPTY_INPUT_REF:
            return True  # the approved program has no input
        if self._inbox is None:
            return False  # the input cannot be delivered (the closed side)
        path = self._inbox / (body.workspace_ref.split(":", 1)[1] + ".json")
        if not path.exists():
            return False  # named by the approval but not delivered: never run without it
        stage = getattr(self.sandbox, "stage_bundle", None)
        if stage is None:
            return False
        try:
            bundle = read_bundle(path, body.workspace_ref)
            self._inputs[str(body.attempt_id)] = stage(str(body.attempt_id).split("_")[-1], bundle)
        except (BundleRefusedError, OSError, ValueError):
            return False
        return True

    @staticmethod
    def _containment(receipt_id: ReceiptId, record: ExecutionRecord) -> Containment:
        found = record.latest(receipt_id)
        if found is None:
            return Containment.UNKNOWN
        return Containment(found.get("containment", Containment.UNKNOWN.value))

    def _start(self, body: StartRequest, record: ExecutionRecord) -> StartResult:
        known = record.latest(body.receipt_id)
        if known is not None:
            if known["attempt_id"] != str(body.attempt_id):
                raise _RefusedError(ipc.RefusalCode.MALFORMED)
            return StartResult(
                request_id=body.request_id,
                attempt_id=body.attempt_id,
                receipt_id=body.receipt_id,
                status=StartStatus.DUPLICATE,
                state=self._observe(body.receipt_id, record),
            )
        if body.sandbox_profile_hash not in self._profiles:
            raise _RefusedError(ipc.RefusalCode.PROFILE_REFUSED)
        if not self.sandbox.knows_program(body.program_ref):
            raise _RefusedError(ipc.RefusalCode.PROGRAM_REFUSED)
        record.raise_epoch(body.owner_epoch)
        if self.backend_unhealthy is not None:
            # D112 (T11-F1): the last tick could not enforce every deadline
            raise _RefusedError(ipc.RefusalCode.DEADLINE_UNAVAILABLE)  # before acceptance
        if self._unbounded_supervisor:
            # D122 (D122-1 decision 4): its calls could not be bounded
            raise _RefusedError(ipc.RefusalCode.DEADLINE_UNAVAILABLE)  # before acceptance
        if self._left_to_discard:
            # D122 (D122-1 decision 9): a created container (never started) is
            # still to be discarded: no new START of any receipt until it is
            # gone (D121 refused only that receipt's)
            raise _RefusedError(ipc.RefusalCode.DEADLINE_UNAVAILABLE)  # before acceptance
        boot = self._boot_now()
        if boot is None:
            raise _RefusedError(ipc.RefusalCode.DEADLINE_UNAVAILABLE)  # before acceptance
        supervised = self._supervise(body)  # before acceptance: a refusal is "not run"
        record.accept(  # synced before the run
            body,
            started_ms=self._clock.monotonic_ms(),
            accepted_by=str(self._instance),
            boot_id=boot[0],
            started_boot_ms=boot[1],
        )
        # From here on the backend may have run something: no failure may be
        # answered as "not run" (RECORD_UNAVAILABLE is for before this point).
        try:
            if supervised:
                containment = self._within_request(
                    "start_created", self.sandbox.start_created, body.receipt_id
                )
            else:
                staged = self._inputs.get(str(body.attempt_id))
                containment = self._within_request(
                    "start",
                    self.sandbox.start,
                    body.receipt_id,
                    body.program_ref,
                    body.deadline_ms,
                    **({} if staged is None else {"input_dir": staged}),
                )
            record.update(body.receipt_id, containment=containment.value)
            self._report_started(body.receipt_id, record)
            state = self._observe(body.receipt_id, record)
        except Exception as exc:
            with contextlib.suppress(ExecutionRecordError):  # best effort; the reply says it
                record.update(body.receipt_id, start_error=type(exc).__name__)
            if record.broken is not None:
                self._record, self.record_error = None, record.broken
            raise _RefusedError(ipc.RefusalCode.SANDBOX_FAILURE) from exc
        return StartResult(
            request_id=body.request_id,
            attempt_id=body.attempt_id,
            receipt_id=body.receipt_id,
            status=StartStatus.STARTED,
            state=state,
        )

    def _supervise(self, body: StartRequest) -> bool:
        """DS-04: create the container (not started), register it with the
        Deadline Supervisor by its container ID, and confirm the start. Any
        refusal or failure here is DEADLINE_UNAVAILABLE: nothing started, and
        the created container is discarded. True: supervised (start_created)."""
        ds = self._supervisor
        if ds is None:
            if not self._diagnostics_only:
                raise _RefusedError(ipc.RefusalCode.DEADLINE_UNAVAILABLE)
            return False
        create = getattr(self.sandbox, "create", None)
        if create is None:
            raise _RefusedError(ipc.RefusalCode.DEADLINE_UNAVAILABLE)  # no supervised target
        try:
            if self._ds("status", ds.status).health is not DsHealth.OK:
                raise _RefusedError(ipc.RefusalCode.DEADLINE_UNAVAILABLE)
        except (DsRefusedError, DsUnavailableError) as exc:
            raise _RefusedError(ipc.RefusalCode.DEADLINE_UNAVAILABLE) from exc
        try:
            # A1 (E5-R03): the supervisor's parent for this Receipt, before the
            # container exists (None in the layouts without a parent).
            reservation = self._ds("reserve", ds.reserve, body.receipt_id)
        except (DsRefusedError, DsUnavailableError, ValueError) as exc:
            raise _RefusedError(ipc.RefusalCode.DEADLINE_UNAVAILABLE) from exc
        staged = self._inputs.get(str(body.attempt_id))
        extra: dict[str, Any] = {} if staged is None else {"input_dir": staged}
        if reservation.cgroup_parent is not None:
            extra["cgroup_parent"] = reservation.cgroup_parent
        try:
            container_id = self._within_request(
                "create", create, body.receipt_id, body.program_ref, body.deadline_ms, **extra
            )
        except Exception as exc:
            raise _RefusedError(ipc.RefusalCode.DEADLINE_UNAVAILABLE) from exc
        try:
            self._ds(
                "register",
                ds.register,
                Registration(
                    receipt_id=body.receipt_id,
                    attempt_id=body.attempt_id,
                    container_id=container_id,
                    deadline_ms=body.deadline_ms,
                    grace_ms=body.grace_ms,
                    p2_instance=self._instance,
                ),
            )
            self._ds("confirm_start", ds.confirm_start, body.receipt_id)
        except (DsRefusedError, DsUnavailableError, ValueError) as exc:
            self._discard_or_leave(body.receipt_id)  # never started
            raise _RefusedError(ipc.RefusalCode.DEADLINE_UNAVAILABLE) from exc
        return True

    def _discard_or_leave(self, receipt_id: ReceiptId) -> None:
        """D121 (P119 #1): discard a created container that never started,
        within what is left of the request (``_within_request``). If it fails,
        or nothing is left, it is recorded and left to the watchdog (every tick
        tries it again); the request is still answered within its bound. Before
        D121 the discard was bounded by nothing but Docker's own timeout."""
        try:
            self._within_request("discard", self.sandbox.discard, receipt_id)
        except Exception as exc:  # noqa: BLE001 -- recorded; the watchdog's now
            _keep(self.backend_errors, f"discard {receipt_id}: {type(exc).__name__}: {exc}")
            self._left_to_discard[receipt_id] = None

    def _discard_left(self) -> None:
        """D121 (P119 #1): one try (with the backend's retries) of each discard
        left by a START, within what is left of the tick (and of the request,
        for the tick before one); none starts once nothing is left. Done ones
        are forgotten; a failed one is kept and goes last, so one that keeps
        hanging cannot keep the others from being tried. A created container
        never started: nothing runs meanwhile. D122 (D122-1 decision 9): while
        any is left, every new START is refused (``_start``)."""
        for receipt in list(self._left_to_discard):
            if self._time_spent(f"discard {receipt}"):
                return
            del self._left_to_discard[receipt]
            try:
                self._backend("discard", self.sandbox.discard, receipt)
            except ExecutionRecordError:
                self._left_to_discard[receipt] = None
                raise
            except Exception as exc:  # noqa: BLE001 -- recorded; kept for the next tick
                _keep(self.backend_errors, f"discard {receipt}: {type(exc).__name__}: {exc}")
                self._left_to_discard[receipt] = None  # last: they take turns

    def _report_started(self, receipt_id: ReceiptId, record: ExecutionRecord) -> None:
        """After the start, report the container's init process. If the
        supervisor finds it outside the registered cgroup, the container is not
        supervised: P2 stops it now and the outcome stays unknown."""
        if self._supervisor is None:
            record.update(receipt_id, supervised="dev-diagnostics-without-supervisor")
            return
        pid = self._within_request("pid_of", self.sandbox.pid_of, receipt_id)
        if pid is None:
            record.update(receipt_id, supervisor_report="no-pid")  # finished or not seen
            return
        try:
            self._ds("started", self._supervisor.started, receipt_id, pid)
        except DsRefusedError as exc:
            if exc.code is DsRefusal.NOT_A_MEMBER:
                self._within_request("stop", self.sandbox.stop, receipt_id, 0)
                record.update(receipt_id, supervisor_report="NOT_A_MEMBER", stopped_by="p2")
                raise
            record.update(receipt_id, supervisor_report=exc.code.value)
        except DsUnavailableError as exc:
            record.update(receipt_id, supervisor_report=type(exc).__name__)

    def _release(self, receipt_id: ReceiptId) -> None:
        self._stop_asked.pop(receipt_id, None)
        self._due_failed_last.discard(receipt_id)
        self._due_tried.pop(receipt_id, None)
        self._observe_failed_last.discard(receipt_id)
        if self._supervisor is None:
            return
        self._release_or_leave(self._supervisor, receipt_id)

    def _release_or_leave(self, ds: SupervisorPort, receipt_id: ReceiptId) -> None:
        """D122 (D122-1 decision 8): the supervisor's ``release`` as the
        discard (D121): within what is left of the request or tick (``_ds``);
        when the supervisor cannot be reached, or nothing is left, it is
        recorded and left to the watchdog. Refused: it stays enforced (as
        before). Before D122 it was bounded by nothing but the supervisor
        client's own bound (5 s)."""
        try:
            self._ds("release", ds.release, receipt_id)
        except DsRefusedError:
            self._left_to_release.pop(receipt_id, None)  # refused: it stays enforced
        except DsUnavailableError as exc:
            _keep(self.backend_errors, f"release {receipt_id}: {type(exc).__name__}: {exc}")
            self._left_to_release[receipt_id] = None  # last: they take turns
        else:
            self._left_to_release.pop(receipt_id, None)

    def _release_left(self) -> None:
        """D122 (D122-1 decision 8): one try of each release left, within what
        is left of the tick; none starts once nothing is left. A release left
        over refuses nothing: the supervisor keeps enforcing that receipt's
        deadline meanwhile."""
        if self._supervisor is None:
            return
        for receipt in list(self._left_to_release):
            if self._time_spent(f"release {receipt}"):
                return
            del self._left_to_release[receipt]
            self._release_or_leave(self._supervisor, receipt)

    def _observe(self, receipt_id: ReceiptId, record: ExecutionRecord) -> SandboxState:
        """The record's state, completed with what the live backend reports."""
        state = record.state(receipt_id)
        if state is not SandboxState.ACCEPTED:
            return state
        seen = self._answering("observe", self.sandbox.observe, receipt_id)
        if seen is None:
            return state  # nothing live (e.g. after a restart): stays ACCEPTED (unknown)
        if seen.state is SandboxState.FINISHED:
            if seen.exit_code is None or seen.output_ref is None or seen.wall_ms is None:
                return SandboxState.RUNNING  # not complete yet: not reported as finished
            record.finished(
                receipt_id,
                exit_code=seen.exit_code,
                output_ref=seen.output_ref,
                wall_ms=seen.wall_ms,
            )
            return SandboxState.FINISHED
        if seen.state is SandboxState.STOPPED:
            record.stopped(receipt_id, reason="stop")
            return SandboxState.STOPPED
        return SandboxState.RUNNING

    def _known(self, receipt_id: ReceiptId, attempt_id: AttemptId, record: ExecutionRecord) -> None:
        found = record.latest(receipt_id)
        if found is None or found["attempt_id"] != str(attempt_id):
            raise _RefusedError(ipc.RefusalCode.UNKNOWN_RECEIPT)

    def _status(self, body: StatusRequest, record: ExecutionRecord) -> StatusResult:
        state = self._observe(body.receipt_id, record)
        found = record.latest(body.receipt_id)
        if found is not None and found["attempt_id"] != str(body.attempt_id):
            raise _RefusedError(ipc.RefusalCode.UNKNOWN_RECEIPT)
        exit_code = None
        if found is not None and state in (SandboxState.FINISHED, SandboxState.REAPED):
            exit_code = found.get("exit_code")
        return StatusResult(
            request_id=body.request_id,
            attempt_id=body.attempt_id,
            receipt_id=body.receipt_id,
            state=state,
            exit_code=exit_code,
            containment=self._containment(body.receipt_id, record),
        )

    def _stop(self, body: StopRequest, record: ExecutionRecord) -> StopResult:
        self._known(body.receipt_id, body.attempt_id, record)
        state = self._observe(body.receipt_id, record)
        live = self._answering("observe", self.sandbox.observe, body.receipt_id) is not None
        if (
            state is SandboxState.RUNNING
            and live
            and self._answering("stop", self.sandbox.stop, body.receipt_id, body.grace_ms)
        ):
            state = self._observe(body.receipt_id, record)
        return StopResult(
            request_id=body.request_id,
            attempt_id=body.attempt_id,
            state=state,
            stop_confirmed=state in NOTHING_RUNS,
            containment=self._containment(body.receipt_id, record),
        )

    def _collect(self, body: CollectRequest, record: ExecutionRecord) -> CollectResult:
        self._known(body.receipt_id, body.attempt_id, record)
        self._observe(body.receipt_id, record)
        found = record.latest(body.receipt_id)
        if found is None or "exit_code" not in found:
            raise _RefusedError(ipc.RefusalCode.NOT_FINISHED)
        return CollectResult(
            request_id=body.request_id,
            attempt_id=body.attempt_id,
            receipt_id=body.receipt_id,
            exit_code=found["exit_code"],
            output_ref=found["output_ref"],
            wall_ms=found["wall_ms"],
            containment=self._containment(body.receipt_id, record),
            outputs=self._outputs(body.receipt_id),
        )

    def _outputs(self, receipt_id: ReceiptId) -> tuple[OutputFile, ...]:
        """S-R04: P2's own limits on what is copied out (P1 checks again)."""
        outputs_of = getattr(self.sandbox, "outputs_of", None)
        try:
            found = () if outputs_of is None else tuple(outputs_of(receipt_id))
            check_limits(found, DEFAULT_LIMITS)
        except (ValueError, OSError, DockerError) as exc:
            # truncated, incomplete, corrupt or over the limits: nothing is copied out
            raise _RefusedError(ipc.RefusalCode.SANDBOX_FAILURE) from exc
        return found

    def _reap(self, body: ReapRequest, record: ExecutionRecord) -> ReapResult:
        self._known(body.receipt_id, body.attempt_id, record)
        state = self._observe(body.receipt_id, record)
        if state not in NOTHING_RUNS:
            raise _RefusedError(ipc.RefusalCode.NOT_FINISHED)
        if state is not SandboxState.REAPED:
            try:
                self._backend("reap", self.sandbox.reap, body.receipt_id)
            except StagingCleanupError as exc:
                # not reaped: recorded, refused, retried by the next reap (D22)
                record.update(body.receipt_id, cleanup_error=type(exc).__name__)
                raise _RefusedError(ipc.RefusalCode.SANDBOX_FAILURE) from exc
            except _BackendError as exc:
                # D112 (C2-N1): the same rule for a Docker error in the removal
                cause = exc.__cause__
                record.update(body.receipt_id, cleanup_error=type(cause).__name__)
                raise _RefusedError(ipc.RefusalCode.SANDBOX_FAILURE) from exc
            record.reaped(body.receipt_id)
            self._release(body.receipt_id)
        return ReapResult(
            request_id=body.request_id, attempt_id=body.attempt_id, state=SandboxState.REAPED
        )

    # ------------------------------------------------------------ deadlines

    def tick(self) -> None:
        """Stop every live execution past its deadline (P2's own clock).

        D118 (P115-N3): the watchdog's tick holds the lock a request waits for,
        so it ends within TICK_BUDGET_MS; what does not fit is its next tick."""
        with self._lock:
            record = self._record
            if record is not None and record.broken is None:
                self._tick_end = self._clock.monotonic_ms() + TICK_BUDGET_MS
                try:
                    self._tick(record)
                finally:
                    self._tick_end = None

    def _left_ms(self, entry: dict[str, Any], now: int, boot: tuple[str, int] | None) -> int | None:
        """What is left of an execution's deadline (``<= 0``: expired), or None
        when the deadline cannot be restored safely (stopped at once)."""
        if entry.get("accepted_by", str(self._instance)) == str(self._instance):
            return int(entry["deadline_ms"]) - (now - int(entry["started_ms"]))
        if boot is not None and entry.get("boot_id") == boot[0]:
            # Accepted before a restart of P2: the boot clock still counts (S-R02).
            return int(entry["deadline_ms"]) - (boot[1] - int(entry["started_boot_ms"]))
        return None

    def _expired(self, entry: dict[str, Any]) -> bool:
        left = self._left_ms(entry, self._clock.monotonic_ms(), self._boot_now())
        return left is None or left <= 0

    def _urgency(self, entry: dict[str, Any], now: int, boot: tuple[str, int] | None) -> float:
        try:
            left = self._left_ms(entry, now, boot)
        except Exception:  # noqa: BLE001 -- D116: judged (and recorded) in its turn
            return float("-inf")  # an unreadable deadline goes first (closed side)
        return float("-inf") if left is None else float(left)

    def _due_left_ms(self) -> int:
        """D118: what is left of this tick's (or request's) enforcement budget,
        within what is left of the request."""
        left = DUE_BUDGET_MS - self._due_spent
        cap = self._cap_ms()
        return left if cap is None else min(left, cap)

    def _enforce_due(self) -> None:
        """D113: stop every live execution already past its deadline (and not
        handled by the current tick), with one try of each backend call and no
        retries (it calls the sandbox directly, so it never nests); a failure is
        recorded and keeps new starts refused (the next tick tries again).
        Called at the start and the end of a tick, before every retry, and
        when the tick reaches an execution that is past its deadline.

        D118 (P115-N1): bounded. Each receipt gets at most DUE_TRY_MS (its
        observe and stop under the sandbox's ``time_limit``), the whole
        enforcement of a tick or request at most DUE_BUDGET_MS (and what is
        left of the request); a receipt is tried at most once per tick or
        request. What does not fit is deferred to the next tick: recorded, new
        starts refused meanwhile. Receipts whose last try failed go after the
        others, so a hanging one cannot hold the others' deadlines tick after
        tick. A deadline that cannot be read is due (closed side).

        D120 (P118 #1): among the receipts whose last try failed, the one
        tried longest ago goes first (not the most urgent): they take turns,
        so two or more that never answer cannot keep one that answers again
        from ever being tried."""
        record = self._record
        if record is None or record.broken is not None:
            return
        handled = self._handled if self._handled is not None else set()
        due: list[dict[str, Any]] = []
        for entry in record.accepted():
            receipt = ReceiptId(entry["receipt_id"])
            if record.state(receipt) is not SandboxState.ACCEPTED or receipt in handled:
                continue
            try:
                expired = self._expired(entry)
            except ExecutionRecordError:
                raise
            except Exception as exc:  # noqa: BLE001 -- D116: this receipt's failure; due
                self._due_failed(f"due {receipt}", exc)
                expired = True
            if expired:
                due.append(entry)
        if not due:
            return
        now, boot = self._clock.monotonic_ms(), self._boot_now()
        due.sort(key=lambda e: self._due_order(ReceiptId(e["receipt_id"]), e, now, boot))
        for index, entry in enumerate(due):
            receipt = ReceiptId(entry["receipt_id"])
            left = self._due_left_ms()
            if left <= 0:
                waiting = len(due) - index
                _keep(self.backend_errors, f"due: {waiting} deferred to the next tick")
                self._due_failure = self._due_failure or f"due {receipt} deferred"
                self.backend_unhealthy = self.backend_unhealthy or f"due {receipt} deferred"
                return
            handled.add(receipt)
            self._due_tries += 1
            self._due_tried[receipt] = self._due_tries
            began = self._clock.monotonic_ms()
            try:
                end = began + min(left, DUE_TRY_MS)
                with self.sandbox.time_limit((end - began) / 1000):
                    failed = self._stop_due_once(record, receipt, entry, end)
            finally:
                self._due_spent += self._clock.monotonic_ms() - began
            if failed:
                self._due_failed_last.add(receipt)
            else:
                self._due_failed_last.discard(receipt)

    def _due_order(
        self, receipt: ReceiptId, entry: dict[str, Any], now: int, boot: tuple[str, int] | None
    ) -> tuple[bool, int, float]:
        """D120 (P118 #1): the order of the enforcement. The receipts whose
        last try failed go after the others and, among themselves, by when
        they were last tried (longest ago first); then by urgency."""
        failed = receipt in self._due_failed_last
        return (
            failed,
            self._due_tried.get(receipt, 0) if failed else 0,
            self._urgency(entry, now, boot),
        )

    def _grace_left(self, receipt: ReceiptId, entry: dict[str, Any]) -> int:
        """D118: the grace still owed to a deadline stop: counted from when the
        first stop of this receipt was asked for, so a stop cut short by its
        time limit is followed by one for what is left, then for none. A grace
        that cannot be read is none (closed side)."""
        try:
            grace = _grace(entry)
        except Exception as exc:  # noqa: BLE001 -- D116: this receipt's failure; no grace
            self._due_failed(f"grace {receipt}", exc)
            grace = 0
        now = self._clock.monotonic_ms()
        asked = self._stop_asked.setdefault(receipt, now)
        return max(0, grace - (now - asked))

    def _due_call(self, what: str, end: int, call: Callable[..., Any], *args: Any) -> Any:
        """D118: one backend call of the enforcement, under the receipt's time
        limit: a Docker or OS error is retried (D112: a transient error does
        not wait for the next tick) while time is left before ``end``, at
        most ``BACKEND_ATTEMPTS`` tries. Every failed try is recorded; the
        error that remains is raised. Any other error is not retried
        (D116)."""
        for attempt in range(BACKEND_ATTEMPTS):
            try:
                return call(*args)
            except ExecutionRecordError:
                raise
            except (DockerError, OSError) as exc:
                _keep(self.backend_errors, f"{what}: {type(exc).__name__}: {exc}")
                if attempt == BACKEND_ATTEMPTS - 1 or self._clock.monotonic_ms() >= end:
                    raise
        raise AssertionError("unreachable")  # pragma: no cover

    def _stop_due_once(
        self, record: ExecutionRecord, receipt: ReceiptId, entry: dict[str, Any], end: int
    ) -> bool:
        """One receipt's deadline enforcement (bounded by ``end``); True when
        it failed. D116 (P113-F1): any error of the backend (not only Docker's
        or the OS's) is this receipt's failure: recorded, new starts refused.
        An execution that cannot be observed is stopped all the same.

        D118: the observe takes at most half of what is left before ``end``,
        so the stop that follows a failed observe still has time (the closed
        side within the receipt's own time)."""
        failed = False
        now = self._clock.monotonic_ms()
        half = now + max(0, end - now) // 2
        try:
            with self.sandbox.time_limit((half - now) / 1000):
                seen = self._due_call(f"observe {receipt}", half, self.sandbox.observe, receipt)
        except ExecutionRecordError:
            raise
        except Exception as exc:  # noqa: BLE001 -- recorded; stopped all the same
            self._due_failed(
                f"observe {receipt}", exc, kept=isinstance(exc, (DockerError, OSError))
            )
            failed = True
        else:
            if seen is None or seen.state is not SandboxState.RUNNING:
                return False
        try:
            grace = self._grace_left(receipt, entry)
            stopped = self._due_call(f"stop {receipt}", end, self.sandbox.stop, receipt, grace)
        except ExecutionRecordError:
            raise
        except Exception as exc:  # noqa: BLE001 -- recorded; the next tick tries again
            self._due_failed(f"stop {receipt}", exc, kept=isinstance(exc, (DockerError, OSError)))
            return True
        if stopped:
            record.stopped(receipt, reason="deadline")
            self._stop_asked.pop(receipt, None)
            self._observe_failed_last.discard(receipt)
        return failed

    def _due_failed(self, what: str, exc: Exception, *, kept: bool = False) -> None:
        if not kept:  # a failed Docker try is recorded by ``_due_call`` already
            _keep(self.backend_errors, f"{what}: {type(exc).__name__}: {exc}")
        self._due_failure = self._due_failure or what
        self.backend_unhealthy = self.backend_unhealthy or what

    def _tick(self, record: ExecutionRecord) -> None:
        """D112 (T11-F1): a backend call that still fails after its retries is
        recorded and leaves ``backend_unhealthy`` set (new starts refused) until
        a tick succeeds; an expired execution that cannot be observed is
        stopped all the same (closed side). Nothing is raised for it.

        D113: expired executions are handled first, then the others by what is
        left of their deadlines; each one's expiry is judged when it is reached,
        and deadlines that fall due during the tick are enforced before every
        retry and once more at its end.

        D118 (P115-N1): every execution past its deadline is handled by the
        (bounded) enforcement only; the tick's own operations are the observes
        of the others. D118 (P115-N3): in a request the tick ends after
        REQUEST_TICK_MS; an incomplete tick clears no failure (the watchdog's
        next tick does the rest)."""
        unhealthy: str | None = None
        complete = True
        handled = self._handled
        own = handled is None  # a watchdog tick (a request has its own set)
        if handled is None:
            handled = set()
            self._handled, self._due_spent, self._due_failure = handled, 0, None
        try:
            self._enforce_due()  # what is already past its deadline, first
            now, boot = self._clock.monotonic_ms(), self._boot_now()
            entries = [e for e in record.accepted() if e["state"] == SandboxState.ACCEPTED.value]
            # D118: receipts whose observe failed in the last tick go after the
            # others, so a hanging one cannot keep the others unobserved.
            order = sorted(
                entries,
                key=lambda e: (
                    ReceiptId(e["receipt_id"]) in self._observe_failed_last,
                    self._urgency(e, now, boot),
                ),
            )
            for entry in order:
                receipt = ReceiptId(entry["receipt_id"])
                if receipt in handled:  # stopped (or tried) already
                    continue
                cap = self._cap_ms()
                if cap is not None and cap <= 0:
                    complete = False  # the rest is the watchdog's
                    break
                try:
                    failed = self._tick_one(record, entry, receipt)
                except ExecutionRecordError:
                    raise
                except Exception as exc:  # noqa: BLE001 -- D116: this receipt's failure
                    # D116 (P113-F1): anything else that fails while this
                    # receipt is handled is this receipt's failure: recorded,
                    # new starts refused; if it is (or cannot be shown not to
                    # be) past its deadline it is stopped all the same (one
                    # try, closed side). The other receipts are still enforced.
                    _keep(self.backend_errors, f"tick {receipt}: {type(exc).__name__}: {exc}")
                    failed = f"tick {receipt}"
                    self._enforce_due()
                if failed:
                    self._observe_failed_last.add(receipt)
                else:
                    self._observe_failed_last.discard(receipt)
                unhealthy = unhealthy or failed
            # D122 (P122 #1): what fell due during the tick is enforced before
            # the clean-ups left by earlier requests, so one that keeps hanging
            # cannot spend the tick before a deadline (D121 had it after them).
            self._enforce_due()  # what fell due during the tick
            self._discard_left()  # D121 (P119 #1): after the deadlines and observes
            self._release_left()  # D122 (D122-1 decision 8)
            found = unhealthy or self._due_failure
            self.backend_unhealthy = found if complete else found or self.backend_unhealthy
        finally:
            if own:
                self._handled = None

    def _tick_one(
        self, record: ExecutionRecord, entry: dict[str, Any], receipt: ReceiptId
    ) -> str | None:
        """One receipt of a tick: past its deadline, it is left to the bounded
        enforcement (D118); otherwise observed (with retries). Returns what
        failed (``None`` when nothing did)."""
        if self._expired(entry):
            self._enforce_due()
            return None
        try:
            self._backend("observe", self.sandbox.observe, receipt)
        except _BackendError:
            return f"observe {receipt}"
        return None

    # ------------------------------------------------------------ sockets

    def serve_connection(self, sock: socket.socket) -> None:
        """One request and its response on a connected AF_UNIX stream socket."""
        try:
            sock.settimeout(CONNECTION_TIMEOUT_S)
            uid = peer_uid(sock)
            if uid != self._p1_uid:
                sock.sendall(self._response(None, refusal=ipc.RefusalCode.PEER))
                return
            try:
                data = ipc.read_frame(sock)
            except ipc.IpcFormatError:
                sock.sendall(self._response(None, refusal=ipc.RefusalCode.MALFORMED))
                return
            sock.sendall(self.handle(data, peer_uid=uid))
        except OSError as exc:
            # The peer went away (the answer may be lost). Recorded, not retried:
            # the execution record already says what was done; P1 asks with status.
            self.connection_errors.append(type(exc).__name__)
            del self.connection_errors[:-100]
        except Exception as exc:  # noqa: BLE001 -- D112: recorded; serve() continues
            # D112 (T11-F1, T11-F5, T23-F1): any other error while answering one
            # connection is recorded and the connection dropped without an answer
            # (P1 asks with status); serve() continues with the next connection.
            _keep(self.connection_errors, f"{type(exc).__name__}: {exc}")
        finally:
            sock.close()

    def serve(
        self,
        path: Path,
        *,
        ready: Callable[[], None] | None = None,
        tick_cycle_s: float = 1.0,
    ) -> None:
        """Serve on a socket path that only the P1 and P2 users can use.

        One broker per socket: an exclusive lock on ``<socket>.lock`` is held while
        serving (released by the OS when the process dies). Only the lock holder
        removes a socket file left by a broker that was killed. The record has its
        own lock (B1A-02)."""
        lock = os.open(path.with_name(path.name + ".lock"), os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            os.close(lock)
            raise SystemExit("another broker serves this socket") from exc
        if path.exists() or path.is_symlink():
            if not stat.S_ISSOCK(path.lstat().st_mode):
                os.close(lock)
                raise SystemExit("the socket path is not a socket")
            path.unlink()  # left by a broker that was killed (we hold the lock)
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        previous = os.umask(0o117)
        try:
            server.bind(str(path))
        finally:
            os.umask(previous)
        watchdog = self.start_watchdog(tick_cycle_s)
        try:
            server.listen(8)
            server.settimeout(0.2)
            if ready is not None:
                ready()
            while True:
                try:
                    conn, _ = server.accept()
                except TimeoutError:
                    continue
                self.serve_connection(conn)
        finally:
            watchdog.stop()
            server.close()
            with contextlib.suppress(FileNotFoundError):
                path.unlink()
            os.close(lock)
