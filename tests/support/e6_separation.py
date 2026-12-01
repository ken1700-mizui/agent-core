"""W15 (provisional, SYNTHETIC): the launcher's side of a process-separated
collection session, and the independent verifier.

Roles (each in its own place):

- owner approval authority -- ``e6_launcher.OwnerAuthority`` (W14);
- trusted launcher -- this module's ``run_session`` (the parent process): it
  creates ONE collection session (a fresh session id and collector key),
  delivers the key to the collector over a pipe, starts the execution
  subject WITHOUT any key (empty environment, scenario argument only),
  relays only whitelisted observation-request fields within bounds
  (request count, line size), finalizes the session (the collector seals)
  and hands the sealed stream to the verifier side;
- evidence collector -- ``e6_collector_process.py`` (a child process);
- execution subject -- ``e6_subject_process.py`` (a child process);
- independent verifier -- ``verify_session``: authenticity with the key
  from the AUTHORITY side, session identity, stream completeness (seal,
  contiguous numbers), invocation uniqueness, record bounds.

Synthetic credentials only. This shows the CONTRACT and its failure
behaviour (interruption, oversized or forged requests, reuse); it does not
claim OS isolation or production key protection.
"""

from __future__ import annotations

import json
import secrets
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any

from support.e6_collector_process import FrameError, read_frame, write_frame
from support.e6_observations import (
    Binding,
    CollectorTrust,
    Observation,
    StreamCheck,
    verify_stream,
)

_HERE = Path(__file__).resolve().parent
COLLECTOR = _HERE / "e6_collector_process.py"
SUBJECT = _HERE / "e6_subject_process.py"
REQUEST_FIELDS = frozenset(
    {
        "kind",
        "invocation_id",
        "status",
        "instance_id",
        "slot_id",
        "operation",
        "record_before",
        "record_after",
        "payload",
    }
)
TIMEOUT_S = 20.0


@dataclass(frozen=True)
class SessionLimits:
    max_requests: int = 64
    max_line_bytes: int = 8 << 10


@dataclass(frozen=True)
class CollectionSession:
    """The authority-side identity of one collection session."""

    session_id: str
    trust: CollectorTrust
    binding: Binding

    @staticmethod
    def new(binding: Binding) -> CollectionSession:
        session = secrets.token_hex(8)
        return CollectionSession(
            session, CollectorTrust(f"collector-{session}", secrets.token_bytes(32), "synthetic"),
            binding,
        )  # fmt: skip


@dataclass
class SessionResult:
    status: str  # "sealed" or "interrupted"
    stream: list[dict[str, Any]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    probe: dict[str, Any] | None = None
    subject_argv: list[str] = field(default_factory=list)


def _child(script: Path, *args: str) -> subprocess.Popen[bytes]:
    return subprocess.Popen(  # a fixed local script of this repository, no shell
        [sys.executable, "-I", "-B", str(script), *args],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env={},  # nothing inherited: no key, no credential
    )


def _ask(collector: subprocess.Popen[bytes], doc: dict[str, Any]) -> dict[str, Any] | None:
    if collector.stdin is None or collector.stdout is None:
        return None
    try:
        write_frame(collector.stdin, doc)
        return read_frame(collector.stdout)
    except (OSError, FrameError, ValueError):
        return None


def run_session(
    session: CollectionSession,
    scenario: str,
    *,
    limits: SessionLimits = SessionLimits(),
    interrupt_after: int | None = None,
) -> SessionResult:
    """One collection session for the synthetic subject ``scenario``."""
    result = SessionResult("interrupted")
    collector = _child(COLLECTOR)
    subject_args = [scenario]
    subject = _child(SUBJECT, *subject_args)
    result.subject_argv = subject_args
    try:
        init = {
            "op": "init",
            "collector_id": session.trust.collector_id,
            "key": session.trust.key.hex(),  # delivered over the collector's pipe only
            "binding": session.binding.__dict__,
        }
        reply = _ask(collector, init)
        if not reply or not reply.get("ok"):
            result.errors.append("the collector refused its key delivery")
            return result
        assert subject.stdout is not None
        forwarded = 0
        for n in range(limits.max_requests + 1):
            line = subject.stdout.readline(limits.max_line_bytes + 1)
            if not line:
                break
            if n == limits.max_requests:
                result.errors.append("too many requests: the rest is refused")
                break
            if len(line) > limits.max_line_bytes or not line.endswith(b"\n"):
                result.errors.append("a request over the line bound: refused")
                break
            try:
                request = json.loads(line)
            except ValueError:
                result.errors.append("a malformed request: refused")
                continue
            if isinstance(request, dict) and set(request) == {"probe"}:
                result.probe = request["probe"]
                continue
            if not isinstance(request, dict) or not set(request) <= REQUEST_FIELDS:
                result.errors.append("a request with fields the subject may not set: refused")
                continue
            if interrupt_after is not None and forwarded == interrupt_after:
                collector.kill()  # the collection is interrupted mid-session
                result.errors.append("the collector was interrupted")
                return result
            reply = _ask(collector, {"op": "observe", "request": request})
            forwarded += 1
            if reply is None:
                result.errors.append("the collector went away")
                return result
            if not reply.get("ok"):
                result.errors.append(str(reply.get("error")))
        sealed = _ask(collector, {"op": "seal"})
        if sealed and sealed.get("ok") and isinstance(sealed.get("stream"), list):
            result.status, result.stream = "sealed", sealed["stream"]
        else:
            result.errors.append("the collector did not seal")
        return result
    finally:
        for proc in (subject, collector):
            if proc.poll() is None:
                proc.kill()
            proc.wait(timeout=TIMEOUT_S)
            for pipe in (proc.stdin, proc.stdout):
                if pipe is not None:
                    pipe.close()


def verify_session(
    stream: list[dict[str, Any]], session: CollectionSession, record_len: int
) -> StreamCheck:
    """The INDEPENDENT verifier: the stream with the authority's key."""
    observations: list[Any] = []
    for doc in stream:
        try:
            observations.append(
                Observation(**{**doc, "payload": MappingProxyType(dict(doc["payload"]))})
            )
        except (TypeError, KeyError):
            observations.append(doc)
    return verify_stream(observations, session.trust, session.binding, record_len)
