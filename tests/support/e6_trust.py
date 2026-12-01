"""D70 §15E: the trusted launcher and the export trust source -- only the
environment-independent parts, as a SYNTHETIC launcher/verifier fixture.

What a real trusted launcher must do, and what this fixture shows on
synthetic inputs:

- the owner controls the anchor (``OwnerAnchor``) and delivers it to the
  launcher, never through the subject (the code under test);
- the launcher grants ONE run (``LaunchGrant``): the approval commit V, the
  execution code E, the approved RunSpec digest, the collector it trusts and
  the digests of the read-only inputs; the grant is authenticated by the
  anchor;
- identity is verified BEFORE use, and what is used is exactly what was
  verified (``read_verified``: one descriptor, no symlink, regular, not
  writable, the bytes read through that descriptor are the bytes checked
  and the bytes returned -- no second open);
- the collection's provenance is the grant's collector, never one the
  evidence names;
- the export digest is retained by the authority (``ExportLedger``), apart
  from the export it describes;
- subject and authority are separate objects: the subject is handed only a
  collector and verified inputs; acceptance is handed the grant, the anchor
  and the ledger by the authority.

No real anchor delivery exists: an ``OwnerAnchor`` can only be SYNTHETIC
(constructing a real one fails with ``E6_NO_TRUSTED_LAUNCHER``), so
``formal_acceptance`` cannot qualify anything today. That is the intended,
fail-closed state until the owner approves and builds a launcher.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import stat
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any

from support.e6_cases import RunEvidence, _accept
from support.e6_evidence import FAIL, PASS, UNCONFIRMED, RunSpec, Verdict
from support.e6_identity import TrustAnchor
from support.e6_observations import CollectorTrust, encode

E6_NO_TRUSTED_LAUNCHER = (
    "E6_NO_TRUSTED_LAUNCHER: no trusted launcher delivers an owner anchor; "
    "formal E-6 acceptance is unavailable"
)
_GRANT_DOMAIN = b"agent-core/e6-launch-grant/v1\n"


class TrustError(Exception):
    """A grant, an input or a digest that cannot be trusted."""


@dataclass(frozen=True)
class OwnerAnchor:
    """The owner's anchor: in a real deployment delivered by the owner to
    the launcher only. Only SYNTHETIC anchors exist."""

    anchor_id: str
    key: bytes = field(repr=False)
    synthetic: bool = True

    def __post_init__(self) -> None:
        if not self.synthetic:
            raise TrustError(E6_NO_TRUSTED_LAUNCHER)
        key: object = self.key
        if not (isinstance(key, bytes) and len(key) >= 16 and self.anchor_id):
            raise TrustError("the anchor is malformed")


@dataclass(frozen=True)
class LaunchGrant:
    anchor_id: str
    approval_commit: str
    execution_sha: str
    spec_digest: str
    collector_id: str
    collector_key_sha256: str
    provenance: str
    inputs: Mapping[str, str]  # input name -> SHA-256 of its bytes
    mac: str

    def body(self) -> bytes:
        return encode(
            {
                "anchor_id": self.anchor_id,
                "approval_commit": self.approval_commit,
                "execution_sha": self.execution_sha,
                "spec_digest": self.spec_digest,
                "collector_id": self.collector_id,
                "collector_key_sha256": self.collector_key_sha256,
                "provenance": self.provenance,
                "inputs": dict(self.inputs),
            }
        )


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class SyntheticLauncher:
    """The authority side of the fixture: it alone holds the anchor."""

    def __init__(self, anchor: OwnerAnchor) -> None:
        self._anchor = anchor

    def grant(
        self, identity: TrustAnchor, collector: CollectorTrust, inputs: Mapping[str, bytes]
    ) -> LaunchGrant:
        unsigned = LaunchGrant(
            self._anchor.anchor_id,
            identity.approval_commit,
            identity.execution_sha,
            identity.spec_digest,
            collector.collector_id,
            _sha(collector.key),
            collector.provenance,
            MappingProxyType({k: _sha(v) for k, v in sorted(inputs.items())}),
            "",
        )
        mac = hmac.new(self._anchor.key, _GRANT_DOMAIN + unsigned.body(), "sha256").hexdigest()
        return LaunchGrant(**{**unsigned.__dict__, "mac": mac})


def verify_grant(grant: Any, anchor: OwnerAnchor) -> None:
    """The grant is the anchor's, unchanged; raises ``TrustError``."""
    if not isinstance(grant, LaunchGrant) or grant.anchor_id != anchor.anchor_id:
        raise TrustError("not a grant of this anchor")
    expected = hmac.new(anchor.key, _GRANT_DOMAIN + grant.body(), "sha256").hexdigest()
    mac: object = grant.mac
    if not (isinstance(mac, str) and hmac.compare_digest(mac, expected)):
        raise TrustError("the grant is not authenticated by the anchor")


def read_verified(root: Path, name: str, grant: LaunchGrant) -> bytes:
    """Verification-to-use: the input ``name`` under ``root`` is opened ONCE
    without following a symlink, must be a regular, non-writable file, and
    the bytes read through that one descriptor must have the granted digest;
    those same bytes are returned (no second open, no time-of-check gap)."""
    want = grant.inputs.get(name)
    if want is None:
        raise TrustError(f"{name} is not a granted input")
    if "/" in name or name in ("", ".", ".."):
        raise TrustError(f"{name} is not a plain input name")
    try:
        fd = os.open(root / name, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0))
    except OSError as exc:
        raise TrustError(f"{name} cannot be opened safely: {exc.strerror}") from exc
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise TrustError(f"{name} is not a regular file")
        if st.st_mode & 0o222:
            raise TrustError(f"{name} is writable: not a read-only input")
        chunks: list[bytes] = []
        while True:
            chunk = os.read(fd, 1 << 16)
            if not chunk:
                break
            chunks.append(chunk)
    finally:
        os.close(fd)
    data = b"".join(chunks)
    if not hmac.compare_digest(_sha(data), want):
        raise TrustError(f"{name} is not the granted input")
    return data


@dataclass
class ExportLedger:
    """The authority's own record of export digests (never inside the
    export, never written by the subject)."""

    _digests: dict[str, str] = field(default_factory=dict)

    def retain(self, run_id: str, export_digest: str) -> None:
        if run_id in self._digests:
            raise TrustError(f"an export digest of {run_id} is already retained")
        self._digests[run_id] = export_digest

    def check(self, run_id: str, export_digest: str) -> bool:
        kept = self._digests.get(run_id)
        return kept is not None and hmac.compare_digest(kept, export_digest)


def formal_acceptance(
    spec: RunSpec,
    evidence: RunEvidence,
    *,
    grant: LaunchGrant,
    anchor: OwnerAnchor,
    collector: CollectorTrust,
    ledger: ExportLedger,
    export_digest: str,
) -> Verdict:
    """D69-10: formal E-6 acceptance. Everything the current contract needs
    AND the trusted identity: a grant authenticated by the owner anchor for
    exactly this approved spec, the collector the grant names (key and
    provenance), real provenance, the export digest the authority retained,
    the current population and run bounds -- and an anchor that is not
    synthetic, which does not exist (``E6_NO_TRUSTED_LAUNCHER``). Legacy
    specs and legacy fixtures can never reach it."""
    values: dict[str, Any] = {"mode": "formal", "qualifying": False}
    try:
        verify_grant(grant, anchor)
    except TrustError as exc:
        return Verdict(FAIL, (str(exc),), values)
    if grant.spec_digest != spec.digest:
        return Verdict(FAIL, ("the grant is for another specification",), values)
    if grant.execution_sha != spec.execution_sha:
        return Verdict(FAIL, ("the grant is for other code",), values)
    if (grant.collector_id, grant.collector_key_sha256, grant.provenance) != (
        collector.collector_id,
        _sha(collector.key),
        collector.provenance,
    ):
        return Verdict(FAIL, ("the collector is not the granted one",), values)
    if spec.population is None or spec.run_bounds is None:
        return Verdict(FAIL, ("a legacy specification is never formally accepted",), values)
    if not ledger.check(spec.run_id, export_digest):
        return Verdict(UNCONFIRMED, ("the export digest is not the retained one",), values)
    if collector.provenance != "real":
        return Verdict(UNCONFIRMED, ("synthetic provenance never qualifies",), values)
    verdict = _accept(spec, evidence, collector, formal=True)
    if verdict.result != PASS:
        return Verdict(verdict.result, verdict.reasons, values)
    if anchor.synthetic:  # always, today
        return Verdict(UNCONFIRMED, (E6_NO_TRUSTED_LAUNCHER,), values)
    return Verdict(PASS, (), {**values, "qualifying": True})  # pragma: no cover
