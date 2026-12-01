"""W14 (provisional, SYNTHETIC): a locally testable contract of the trusted
launcher, built on ``e6_trust`` (owner anchor, grant MAC, verified reading,
export ledger) and ``e6_identity`` (``TrustAnchor``, ``verify_execution``).

The launcher is the only component that turns an OWNER AUTHORIZATION into a
run of the execution subject:

1. an authorization must be present; it is authenticated by the owner
   anchor (never by anything the subject can write), names ONE launch id
   (single use), an expiry, the approval commit V and execution code E
   (``TrustAnchor``: full SHAs, V != E), the canonical RunSpec digest, the
   collector identity and the CLOSED inventory of execution inputs (name,
   SHA-256, byte bound);
2. revoked or expired authorizations and replayed launch ids are refused;
3. the code identity is verified BEFORE anything is used (``identity``: by
   default ``e6_identity.verify_execution`` on the checkout; tests inject a
   synthetic verifier);
4. every input is read ONCE, bounded, through one descriptor (no link,
   regular, not writable, within its bound), and must have the authorized
   digest; an input directory holding anything outside the inventory is
   refused; the verified bytes are what the subject receives (read-only
   mapping) -- verification and use cannot diverge;
5. the RunSpec input's canonical digest must be the authorized one and the
   spec is loaded for exactly E;
6. a fresh collector key is created per launch and handed ONLY to the
   collector and the verifier side (``LaunchSession.authority``); the
   subject side (``LaunchSession.subject``) gets the verified inputs, the
   spec and a collector handle;
7. the export digest is retained by the launcher's ledger once per run.

Nothing here enables formal acceptance: the owner anchor can only be
synthetic (``e6_trust.OwnerAnchor``), and ``real_launcher()`` refuses with
``E6_NO_TRUSTED_LAUNCHER``. In-process separation is a CONTRACT, not
isolation: a Python object handed over is not protected from code in the
same process (W15 shows the process-separated shape).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import stat
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any

from support import e6_evidence as e6
from support.e6_cases import binding_of
from support.e6_identity import IdentityError, TrustAnchor
from support.e6_observations import CollectorTrust, TrustedCollector, encode
from support.e6_trust import E6_NO_TRUSTED_LAUNCHER, ExportLedger, OwnerAnchor

_AUTH_DOMAIN = b"agent-core/e6-launch-authorization/v1\n"
RUNSPEC_INPUT = "runspec.json"
MAX_INPUT_BYTES = 16 << 20  # the largest bound an authorization may name
MAX_INPUTS = 64


class LaunchRefusedError(Exception):
    """The launcher refuses: nothing was handed to the subject."""


@dataclass(frozen=True)
class InputEntry:
    sha256: str
    max_bytes: int


@dataclass(frozen=True)
class Authorization:
    """What the owner signs for ONE launch (synthetic anchor only)."""

    anchor_id: str
    launch_id: str
    not_after_ns: int
    approval_commit: str  # V
    execution_sha: str  # E
    spec_digest: str
    collector_id: str
    inputs: Mapping[str, InputEntry]
    mac: str = ""

    def body(self) -> bytes:
        return encode(
            {
                "anchor_id": self.anchor_id,
                "launch_id": self.launch_id,
                "not_after_ns": self.not_after_ns,
                "approval_commit": self.approval_commit,
                "execution_sha": self.execution_sha,
                "spec_digest": self.spec_digest,
                "collector_id": self.collector_id,
                "inputs": {
                    k: {"sha256": v.sha256, "max_bytes": v.max_bytes}
                    for k, v in sorted(self.inputs.items())
                },
            }
        )


def _mac(key: bytes, body: bytes) -> str:
    return hmac.new(key, _AUTH_DOMAIN + body, hashlib.sha256).hexdigest()


class OwnerAuthority:
    """The OWNER side (synthetic): the only holder of the anchor key; it
    signs authorizations and keeps the revocation list."""

    def __init__(self, anchor: OwnerAnchor) -> None:
        self._anchor = anchor
        self.revoked: set[str] = set()

    def authorize(
        self,
        *,
        launch_id: str,
        not_after_ns: int,
        approval_commit: str,
        execution_sha: str,
        spec_digest: str,
        collector_id: str,
        inputs: Mapping[str, bytes],
        bounds: Mapping[str, int] | None = None,
    ) -> Authorization:
        entries = {
            name: InputEntry(
                hashlib.sha256(data).hexdigest(),
                (bounds or {}).get(name, max(1, len(data))),
            )
            for name, data in sorted(inputs.items())
        }
        unsigned = Authorization(
            self._anchor.anchor_id,
            launch_id,
            not_after_ns,
            approval_commit,
            execution_sha,
            spec_digest,
            collector_id,
            MappingProxyType(entries),
        )
        return Authorization(
            **{**unsigned.__dict__, "mac": _mac(self._anchor.key, unsigned.body())}
        )

    def revoke(self, launch_id: str) -> None:
        self.revoked.add(launch_id)

    def verifies(self, auth: Authorization) -> bool:
        mac: object = auth.mac
        return (
            auth.anchor_id == self._anchor.anchor_id
            and isinstance(mac, str)
            and hmac.compare_digest(mac, _mac(self._anchor.key, auth.body()))
        )


def read_bounded(root: Path, name: str, entry: InputEntry) -> bytes:
    """One authorized input, opened once without following a link, regular,
    not writable, read through that descriptor up to its bound, with the
    authorized digest; those same bytes are returned."""
    if "/" in name or name in ("", ".", ".."):
        raise LaunchRefusedError(f"{name!r} is not a plain input name")
    try:
        fd = os.open(root / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError as exc:
        raise LaunchRefusedError(f"{name}: cannot be opened safely ({exc.strerror})") from exc
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise LaunchRefusedError(f"{name}: not a regular file")
        if st.st_mode & 0o222:
            raise LaunchRefusedError(f"{name}: writable, not a read-only input")
        if st.st_size > entry.max_bytes:
            raise LaunchRefusedError(f"{name}: larger than its authorized bound")
        chunks: list[bytes] = []
        size = 0
        while chunk := os.read(fd, 1 << 16):
            size += len(chunk)
            if size > entry.max_bytes:
                raise LaunchRefusedError(f"{name}: larger than its authorized bound")
            chunks.append(chunk)
    finally:
        os.close(fd)
    data = b"".join(chunks)
    if not hmac.compare_digest(hashlib.sha256(data).hexdigest(), entry.sha256):
        raise LaunchRefusedError(f"{name}: not the authorized input")
    return data


@dataclass(frozen=True)
class SubjectView:
    """What the execution subject receives: verified, read-only inputs, the
    approved spec and a collector HANDLE (its key is not part of this view;
    in-process this is a contract, not isolation)."""

    launch_id: str
    spec: e6.RunSpec
    inputs: Mapping[str, bytes]
    collector: TrustedCollector


@dataclass(frozen=True)
class AuthorityView:
    """What only the launcher, the collector and the verifier hold."""

    launch_id: str
    trust: CollectorTrust
    identity: TrustAnchor


@dataclass
class LaunchSession:
    subject: SubjectView
    authority: AuthorityView
    retained: str | None = None


@dataclass
class SyntheticTrustedLauncher:
    """The launcher contract over a SYNTHETIC owner authority."""

    authority: OwnerAuthority
    clock_ns: Callable[[], int]
    identity: Callable[[TrustAnchor], Any]
    ledger: ExportLedger = field(default_factory=ExportLedger)
    _used: set[str] = field(default_factory=set)

    def launch(self, auth: Authorization | None, input_root: Path) -> LaunchSession:
        if auth is None:
            raise LaunchRefusedError("E6_NO_AUTHORIZATION: no owner authorization")
        if not self.authority.verifies(auth):
            raise LaunchRefusedError("the authorization is not the owner's")
        if auth.launch_id in self.authority.revoked:
            raise LaunchRefusedError("the authorization was revoked")
        if auth.launch_id in self._used:
            raise LaunchRefusedError("the authorization was already used (single launch)")
        if self.clock_ns() > auth.not_after_ns:
            raise LaunchRefusedError("the authorization has expired")
        if not 1 <= len(auth.inputs) <= MAX_INPUTS or RUNSPEC_INPUT not in auth.inputs:
            raise LaunchRefusedError("the input inventory is empty, too large or has no RunSpec")
        if any(not 0 < e.max_bytes <= MAX_INPUT_BYTES for e in auth.inputs.values()):
            raise LaunchRefusedError("an input bound is not within the launcher's limit")
        try:
            anchor = TrustAnchor(auth.approval_commit, auth.execution_sha, auth.spec_digest)
        except IdentityError as exc:
            raise LaunchRefusedError(f"the identities are malformed: {exc}") from exc
        self._used.add(auth.launch_id)  # consumed: even a refusal below never re-runs it
        try:
            self.identity(anchor)  # BEFORE any input is used
        except IdentityError as exc:
            raise LaunchRefusedError(f"the code is not the authorized identity: {exc}") from exc
        present = {p.name for p in input_root.iterdir()}
        extra = sorted(present - set(auth.inputs))
        if extra:
            raise LaunchRefusedError(f"{len(extra)} file(s) outside the authorized inventory")
        verified = {name: read_bounded(input_root, name, e) for name, e in auth.inputs.items()}
        try:
            doc = json.loads(verified[RUNSPEC_INPUT])
            if e6.spec_digest(doc) != auth.spec_digest:
                raise LaunchRefusedError("the RunSpec is not the authorized one")
            spec = e6.load_run_spec(
                doc, execution_sha=auth.execution_sha, approved=frozenset({auth.spec_digest})
            )
        except (ValueError, e6.BoundsError, TypeError, KeyError) as exc:
            raise LaunchRefusedError(f"the RunSpec cannot be loaded: {exc}") from exc
        trust = CollectorTrust(auth.collector_id, secrets.token_bytes(32), "synthetic")
        collector = TrustedCollector(trust, binding_of(spec), self.clock_ns)
        return LaunchSession(
            SubjectView(auth.launch_id, spec, MappingProxyType(verified), collector),
            AuthorityView(auth.launch_id, trust, anchor),
        )

    def retain_export(self, session: LaunchSession, export_digest: str) -> None:
        """The export digest of the session's run, retained once."""
        if session.retained is not None:
            raise LaunchRefusedError("the export digest of this launch is already retained")
        self.ledger.retain(session.subject.spec.run_id, export_digest)
        session.retained = export_digest


def real_launcher() -> SyntheticTrustedLauncher:
    """The real launcher does not exist: refused explicitly."""
    raise LaunchRefusedError(E6_NO_TRUSTED_LAUNCHER)
