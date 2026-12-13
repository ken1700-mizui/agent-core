"""The SNS harness's stop, in two levels (S2): one account, or the whole harness.

A stop is set, and lifted, only by an owner-signed record of the account book (``STOP``
and ``RESUME``, scope an account id or ``ALL``); the book keeps it in the harness's
folder, so it outlives a restart. S3: the stop holds in memory first, then finishes the
SNS Runs it covers, then its record is kept (a record that cannot be kept leaves the
stop held until a restart). It finishes the SNS Runs it covers at P1's send entrance
(``finish_run``): every account's post Run for ``ALL`` (and the model Run), the
account's post Run for one account. A call of such a
Run that waits at the PEP's check is then refused at the permit step (``RUN_FINISHED``,
G20) and is not sent.

The stop never touches the ledger: stopping the ledger as a whole stays the month stop
(``MONTH_STOP``), the owner's record of the ledger. A Run outside the SNS harness goes
on.

Lifting a stop does not reopen a finished Run: the owner starts a new Run (with a spend
approval that lists it) and it is attached (``SnsRuns.attach``). A folder whose write
failed (``STORE_STOPPED``) stops the harness as well.
"""

from __future__ import annotations

import threading
from typing import Protocol

from agent_core.runtime.send_entrance import EntranceRefusedError
from agent_core.spend.types import Signature
from agent_core_harness.accounts import ALL, AccountBook
from agent_core_harness.errors import HarnessRefusedError


class RunCloser(Protocol):
    def finish_run(self, run_id: str) -> None: ...


class SnsRuns:
    """The SNS harness's Runs at the entrance: the model Run and one post Run per
    account. Only these are finished by an SNS stop."""

    def __init__(self, *, model_run: str | None = None) -> None:
        self._lock = threading.Lock()
        self._model: str | None = model_run
        self._posts: dict[str, str] = {}

    def attach(self, account_id: str, run_id: str) -> None:
        with self._lock:
            if run_id in self._posts.values() or run_id == self._model:
                raise HarnessRefusedError("RUN_TAKEN")
            self._posts[account_id] = run_id

    def attach_model(self, run_id: str) -> None:
        with self._lock:
            if run_id in self._posts.values():
                raise HarnessRefusedError("RUN_TAKEN")
            self._model = run_id

    def post_run(self, account_id: str) -> str | None:
        with self._lock:
            return self._posts.get(account_id)

    @property
    def model_run(self) -> str | None:
        with self._lock:
            return self._model

    def detach(self, account_id: str | None) -> tuple[str, ...]:
        """Take the Runs a stop of ``account_id`` (``None``: the whole harness) covers."""
        with self._lock:
            if account_id is not None:
                run = self._posts.pop(account_id, None)
                return (run,) if run is not None else ()
            runs = tuple(self._posts.values())
            self._posts.clear()
            if self._model is not None:
                runs += (self._model,)
                self._model = None
            return runs


class SnsStop:
    """The stops (see the module text)."""

    def __init__(self, *, book: AccountBook, runs: SnsRuns, closer: RunCloser) -> None:
        self._book = book
        self._runs = runs
        self._closer = closer
        self._lock = threading.Lock()

    def stopped(self, account_id: str | None = None) -> str | None:
        """Why the whole harness, or else ``account_id``, is stopped (or the folder)."""
        if self._book.store_stopped is not None:
            return f"STORE_STOPPED: {self._book.store_stopped}"
        return self._book.stopped(account_id)

    def check(self, account_id: str | None = None) -> None:
        """Raise ``STORE_STOPPED``, ``SNS_STOPPED`` or ``ACCOUNT_STOPPED``."""
        if self._book.store_stopped is not None:
            raise HarnessRefusedError("STORE_STOPPED")
        if self._book.stopped() is not None:
            raise HarnessRefusedError("SNS_STOPPED")
        if account_id is not None and self._book.stopped(account_id) is not None:
            raise HarnessRefusedError("ACCOUNT_STOPPED")

    def stop(self, scope: str, reason: str, *, owner_signature: Signature) -> None:
        """S3 (P140 low 2): hold the owner's stop in memory, finish the Runs it covers,
        then keep its ``STOP`` record (also when finishing a Run failed). A record that
        cannot be kept leaves the stop held, the Runs finished."""
        with self._lock:
            self._book.stop(
                scope,
                reason,
                owner_signature=owner_signature,
                before_write=lambda: self._finish(scope),
            )

    def _finish(self, scope: str) -> None:
        for run_id in self._runs.detach(None if scope == ALL else scope):
            try:
                self._closer.finish_run(run_id)
            except EntranceRefusedError as exc:
                if exc.reason != "RUN_NOT_OPEN":  # finished already: nothing to do
                    raise

    def resume(self, scope: str, *, owner_signature: Signature) -> None:
        """Keep the owner's ``RESUME`` record. Finished Runs stay finished."""
        with self._lock:
            self._book.resume(scope, owner_signature=owner_signature)
