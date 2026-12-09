"""D114 (W-C5, W49 4.1 L1-L11): the minimal trusted launcher -- SYNTHETIC scope.

The launcher (and the authority it holds) is the ONLY component that turns an
owner PERMIT into a launch of the execution subject, and the ONLY source of a
non-synthetic anchor (``LauncherAnchor``, L7). In its deployed form it runs in
the VM under its own UID (``agentcore-e6-authority``, W50 1.1), the harness
under another (``agentcore-e6-harness``); guest root and kernel are TCB (OD-87-1, -2, -13). Here it
runs in one process of this container (UID 1000 or 0): what that can show,
and what only stage 3 (the VM) can, is listed in
``docs/reviews/D114_TRUSTED_LAUNCHER_MINIMAL.md``.

1. L1 -- the authority store: the owner key (made outside the VM per VM
   lifetime, W50 K-2..K-4) is read ONCE through one descriptor that does not
   follow links: a regular file with one link, owned by the launcher's own
   UID, mode exactly 0400, 32..1024 bytes; every directory above it owned by
   root or the launcher, not the harness, and not writable by group or others
   (a root-owned sticky directory excepted). The harness UID must be another
   UID and not root. Hence, by the owner and mode bits the launcher checked on
   that descriptor, the harness can neither read nor change the key.
   ``deployed`` is decided by the accounts (``deployment_matches``), never by
   a caller: outside its deployed separation nothing the launcher made ever
   qualifies (``E6_LAUNCHER_NOT_DEPLOYED``).
2. L2 -- a permit (exact type ``Permit``, MAC by the permit key over every
   field: anchor, launch id, issue time, expiry, V, E, the canonical RunSpec
   digest, the collector and its provenance, the closed input list with a
   digest and a bound per input) is verified before anything is used; a MAC
   that is not 64 lower-case hex digits is refused before the comparison.
   D116 (Q01-F1): every field is checked by EXACT type (``str``, ``int``; the
   inventory a ``dict`` or ``MappingProxyType`` of ``str`` to ``InputEntry``
   of ``str`` and ``int``); the inventory is copied ONCE, the MAC is computed
   over a permit rebuilt from that copy, and only that copy is used after.
   D116 (Q01-F7): the keys are derived per use from the owner key (HKDF-SHA256,
   RFC 5869; ``derive_keys``): the permit key signs permits, the record key
   the record (L11), the bundle key grants, bundles and evidence. The
   launcher keeps the derived keys only; the anchor (handed to formal
   acceptance) holds the bundle key only, so whoever holds it can neither
   sign a permit nor forge the record.
3. L8 -- one launch per permit, marked ATOMICALLY in this process: the
   admission holds a lock it never waits for (OD-87-9), so a concurrent
   admission is refused at once; a launch id is consumed when admitted (a
   later refusal never frees it); while a launch is being prepared, any other
   is refused at once. An unauthenticated permit consumes nothing. Across a
   restart this is replaced by the operating procedure (W49 4.4: short
   expiry, the owner's ledger outside the VM, one formal run per VM).
4. Expiry (``not_after_ns``), a permit not yet valid, a lifetime longer than
   ``MAX_PERMIT_LIFETIME_NS`` (provisional; fixed at B8, OD-87-10) and
   revocation (``is_revoked``, the owner's list) are refused.
5. L3 -- the code identity (V, E, digest) is checked BEFORE any input is read
   (``identity``; in deployment ``checkout_identity``, i.e.
   ``e6_identity.verify_execution`` on the checkout).
6. L4 -- the input directory holds exactly the permitted names; each input is
   read once through one descriptor (no link, regular, not writable, within
   its bound) and must have its permitted digest; the verified bytes are what
   the subject receives (read-only). The RunSpec input is the permitted spec
   (canonical digest) loaded for exactly E.
7. L5 -- a fresh collector key and session per launch; the collector trust is
   held on the authority side of the ``Launch`` (in one process this is a
   contract, W15 shows the process-separated shape).
8. L6 -- the export digest is retained by the authority once per launch;
   the authority's verified bundle is made from what it verified itself
   (``e6_trust.SyntheticLauncher.verify_run``).
9. L9 -- every failure raises (``LaunchRefusedError`` or the authority's
   ``TrustError``) and is recorded; nothing partial is handed over.
10. L11 -- every operation and refusal is recorded in a MAC chain under the
    record key (``OperationRecord``; ``verify_record`` for the owner, outside
    the VM, from the owner key); a closed record ends with ``close``
    (truncation is detected). No key nor its digest is recorded. D116: each
    line must be the canonical encoding of what it holds (no duplicated key,
    no ``\r``, Q01-F4); the ``open`` row holds a random session id the owner
    checks (``session=``) and every row a time ``at_ns`` (Q01-F5); a refusal
    after authentication names the launch and the permit MAC, and an
    interrupt (``BaseException``) is recorded before it is raised again
    (``interrupted``, Q01-F6). D116 (W3): ``confirm_journal_head`` records the
    P1 journal head the authority read itself after the run
    (``p1_journal_head``, bound to the launch id); C6 takes its expected heads
    only from those rows (``journal_head_rows``).

Formal acceptance (``e6_trust.formal_acceptance``) takes only an
``OwnerAnchor`` (synthetic) or a ``LauncherAnchor`` this module issued and
still stands behind (``anchor_problem``), checked by exact type (T17-F4); for
a launcher anchor it accepts only the collector issued for that launch and
qualifies only in the deployed separation (``qualification``).

In one process none of this is isolation: code in the same process can reach
any object. The claim here is the CONTRACT (types, single use, checks,
records) and its failure behaviour; the separation itself is stage 3.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import pwd
import re
import secrets
import sqlite3
import stat
import tempfile
import threading
import time
import weakref
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any

from agent_core.adapters.sqlite_journal import SqliteJournal
from agent_core.types.ids import TenantId
from support import e6_evidence as e6
from support import e6_trust as trust
from support.e6_identity import IdentityError, TrustAnchor, verify_execution
from support.e6_observations import CollectorTrust, ObservationError, encode

E6_LAUNCHER_NOT_DEPLOYED = (
    "E6_LAUNCHER_NOT_DEPLOYED: the trusted launcher does not run in its deployed "
    "separation (accounts agentcore-e6-authority and agentcore-e6-harness); its "
    "runs never qualify"
)
# D116 (Q01-F8): the account names of W50 1.1
AUTHORITY_ACCOUNT = "agentcore-e6-authority"
HARNESS_ACCOUNT = "agentcore-e6-harness"
RUNSPEC_INPUT = trust.RUNSPEC_INPUT
MAX_INPUT_BYTES = trust.MAX_GRANTED_INPUT  # the largest bound a permit may name
MAX_INPUTS = 64
# PROVISIONAL (OD-87-10, fixed at B8): the longest a permit may be valid --
# the planned run time plus a margin (W49 4.4 step 1)
MAX_PERMIT_LIFETIME_NS = 4 * 3600 * 10**9
MAX_RECORD_ENTRIES = 4096
MAX_REASON = 1000
MIN_KEY, MAX_KEY = 32, 1024

_PERMIT_DOMAIN = b"agent-core/e6-launch-permit/v1\n"
_RECORD_DOMAIN = b"agent-core/e6-launcher-record/v1\n"
# D116 (Q01-F7): HKDF (RFC 5869) salt and the per-use labels
_HKDF_SALT = b"agent-core/e6-launcher-keys/v1"
_INFO_PERMIT = b"agent-core/e6/permit-key/v1"
_INFO_RECORD = b"agent-core/e6/record-key/v1"
_INFO_BUNDLE = b"agent-core/e6/bundle-key/v1"
# D118 addendum: the MAC of a confirmed head row, a key domain of its own
_INFO_HEAD = b"agent-core/e6/journal-head-key/v1"
_HEAD_DOMAIN = b"agent-core/e6-journal-head/v1\n"
HEAD_FIELDS = (
    "launch_id", "journal", "image_sha256", "image_bytes", "tenant", "owner_epoch",
    "tenant_seq", "head_hash",
)  # fmt: skip
_PERMIT_STR_FIELDS = (
    "anchor_id", "launch_id", "approval_commit", "execution_sha", "spec_digest",
    "collector_id", "provenance", "mac",
)  # fmt: skip
_PERMIT_INT_FIELDS = ("issued_ns", "not_after_ns")
_SESSION = re.compile(r"[0-9a-f]{32}")
JOURNAL_HEAD_OP = "p1_journal_head"
_STOPPED = frozenset({"inactive", "failed"})  # systemd ActiveState of a stopped unit
MAX_JOURNAL_IMAGE = 1 << 30
_HEX64 = re.compile(r"[0-9a-f]{64}")
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
_MINT = object()  # the launcher's own construction token (a contract in one process)
_ISSUED: weakref.WeakSet[LauncherAnchor] = weakref.WeakSet()


class LaunchRefusedError(Exception):
    """The launcher refuses: nothing was handed over."""


class RecordError(Exception):
    """The operation record is not a complete, authentic record."""


# ---------------------------------------------------------------- keys per use (Q01-F7)


def _hkdf(ikm: bytes, *, salt: bytes, info: bytes, length: int = 32) -> bytes:
    """HKDF-SHA256 (RFC 5869): extract, then expand to ``length`` bytes."""
    if not 0 < length <= 255 * 32:
        raise ValueError("HKDF: the length is out of range")
    prk = hmac.new(salt or bytes(32), ikm, hashlib.sha256).digest()
    out, block = b"", b""
    for counter in range(1, -(-length // 32) + 1):
        block = hmac.new(prk, block + info + bytes([counter]), hashlib.sha256).digest()
        out += block
    return out[:length]


@dataclass(frozen=True, repr=False)
class DerivedKeys:
    """The per-use keys derived from the owner key (never the owner key)."""

    permit: bytes
    record: bytes
    bundle: bytes
    head: bytes  # D118 addendum: the confirmed head rows' MAC


def derive_keys(owner_key: bytes) -> DerivedKeys:
    return DerivedKeys(
        _hkdf(owner_key, salt=_HKDF_SALT, info=_INFO_PERMIT),
        _hkdf(owner_key, salt=_HKDF_SALT, info=_INFO_RECORD),
        _hkdf(owner_key, salt=_HKDF_SALT, info=_INFO_BUNDLE),
        _hkdf(owner_key, salt=_HKDF_SALT, info=_INFO_HEAD),
    )


def journal_head_mac(key: bytes, row: Mapping[str, Any]) -> str:
    """D118 addendum: the MAC binding a confirmed head (``HEAD_FIELDS``: the
    launch, the journal and the image it was computed on, the tenant, the
    owner epoch, the sequence and the head hash) under the head key, in its
    own domain (a field missing is bound as ``null``)."""
    body = {name: row.get(name) for name in HEAD_FIELDS}
    return hmac.new(key, _HEAD_DOMAIN + _canonical(body), hashlib.sha256).hexdigest()


# ---------------------------------------------------------------- the owner side (outside the VM)


@dataclass(frozen=True)
class InputEntry:
    sha256: str
    max_bytes: int


@dataclass(frozen=True)
class Permit:
    """What the owner signs for ONE launch."""

    anchor_id: str
    launch_id: str
    issued_ns: int
    not_after_ns: int
    approval_commit: str  # V
    execution_sha: str  # E
    spec_digest: str
    collector_id: str
    provenance: str
    inputs: Mapping[str, InputEntry]
    mac: str = ""

    def body(self) -> bytes:
        return encode(
            {
                "anchor_id": self.anchor_id,
                "launch_id": self.launch_id,
                "issued_ns": self.issued_ns,
                "not_after_ns": self.not_after_ns,
                "approval_commit": self.approval_commit,
                "execution_sha": self.execution_sha,
                "spec_digest": self.spec_digest,
                "collector_id": self.collector_id,
                "provenance": self.provenance,
                "inputs": {
                    name: {"sha256": e.sha256, "max_bytes": e.max_bytes}
                    for name, e in sorted(self.inputs.items())
                },
            }
        )


def _permit_mac(key: bytes, permit: Permit) -> str:
    return hmac.new(key, _PERMIT_DOMAIN + permit.body(), hashlib.sha256).hexdigest()


class OwnerAuthority:
    """The OWNER side (synthetic): holds the owner's copy of the per-VM key
    (W50 K-3), signs permits and keeps the revocation list."""

    def __init__(self, anchor_id: str, key: bytes) -> None:
        given: object = key
        if not (isinstance(given, bytes) and MIN_KEY <= len(given) <= MAX_KEY):
            raise LaunchRefusedError("the owner key is malformed")
        self._anchor_id = anchor_id
        self._permit_key = derive_keys(key).permit  # Q01-F7: the permit key only
        self._revoked: set[str] = set()

    def authorize(
        self,
        *,
        launch_id: str,
        issued_ns: int,
        not_after_ns: int,
        identity: TrustAnchor,
        collector_id: str,
        provenance: str,
        inputs: Mapping[str, bytes],
        bounds: Mapping[str, int] | None = None,
    ) -> Permit:
        entries = {
            name: InputEntry(
                hashlib.sha256(data).hexdigest(), (bounds or {}).get(name, max(1, len(data)))
            )
            for name, data in sorted(inputs.items())
        }
        unsigned = Permit(
            self._anchor_id, launch_id, issued_ns, not_after_ns, identity.approval_commit,
            identity.execution_sha, identity.spec_digest, collector_id, provenance,
            MappingProxyType(entries),
        )  # fmt: skip
        return self.sign(unsigned)

    def sign(self, permit: Permit) -> Permit:
        return Permit(**{**permit.__dict__, "mac": _permit_mac(self._permit_key, permit)})

    def revoke(self, launch_id: str) -> None:
        self._revoked.add(launch_id)

    def is_revoked(self, launch_id: str) -> bool:
        return launch_id in self._revoked


# ---------------------------------------------------------------- the authority store (L1)


def deployment_matches(euid: int, harness_uid: int) -> bool:
    """The deployed separation: the launcher runs as the
    ``agentcore-e6-authority`` account (not root) and the harness is the
    ``agentcore-e6-harness`` account (W50 1.1)."""
    try:
        authority = pwd.getpwnam(AUTHORITY_ACCOUNT).pw_uid
        harness = pwd.getpwnam(HARNESS_ACCOUNT).pw_uid
    except KeyError:
        return False
    return authority == euid != 0 and harness == harness_uid


def _check_harness(harness_uid: object, euid: int) -> None:
    if type(harness_uid) is not int or harness_uid < 0:
        raise LaunchRefusedError("the harness UID is not a UID")
    if harness_uid == euid:
        raise LaunchRefusedError("the harness would run under the authority's own UID")
    if harness_uid == 0:
        raise LaunchRefusedError("the harness must not be root")


def _check_directories(path: Path, euid: int, harness_uid: int) -> None:
    for directory in reversed(path.parents):
        try:
            st = os.lstat(directory)
        except OSError as exc:
            raise LaunchRefusedError(
                f"the authority store: {directory} cannot be examined ({exc.strerror})"
            ) from exc
        if not stat.S_ISDIR(st.st_mode):
            raise LaunchRefusedError(f"the authority store: {directory} is not a directory")
        if st.st_uid not in (0, euid) or st.st_uid == harness_uid:
            raise LaunchRefusedError(f"the authority store: {directory} has another owner")
        sticky_root = st.st_uid == 0 and bool(st.st_mode & stat.S_ISVTX)
        if st.st_mode & 0o022 and not sticky_root:
            raise LaunchRefusedError(f"the authority store: {directory} is writable by others")


def read_authority_key(path: Path, harness_uid: int) -> bytes:
    """The owner key from the authority store, checked on the descriptor it
    is read through (L1; W50 K-4: owner authority, mode 0400)."""
    euid = os.geteuid()
    _check_harness(harness_uid, euid)
    path = Path(os.path.abspath(path))
    _check_directories(path, euid, harness_uid)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError as exc:
        raise LaunchRefusedError(f"the authority store: cannot be opened ({exc.strerror})") from exc
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
            raise LaunchRefusedError("the authority store: the key is not one regular file")
        if st.st_uid != euid:
            raise LaunchRefusedError("the authority store: the key is not the authority's")
        if stat.S_IMODE(st.st_mode) != 0o400:
            raise LaunchRefusedError(
                f"the authority store: mode {stat.S_IMODE(st.st_mode):o}, not 400"
            )
        if not MIN_KEY <= st.st_size <= MAX_KEY:
            raise LaunchRefusedError("the authority store: the key has the wrong size")
        key = os.read(fd, MAX_KEY + 1)
    finally:
        os.close(fd)
    if not MIN_KEY <= len(key) <= MAX_KEY:
        raise LaunchRefusedError("the authority store: the key has the wrong size")
    return key


# ---------------------------------------------------------------- the anchor (L7)


class LauncherAnchor:
    """The only non-synthetic anchor: issued by ``TrustedLauncher.open``, never
    constructed, copied, pickled, changed or subclassed. Its repr has no key."""

    __slots__ = ("__weakref__", "_launcher", "anchor_id", "key")
    anchor_id: str
    key: bytes
    _launcher: TrustedLauncher

    def __init__(self, token: object, anchor_id: str, key: bytes, launcher: TrustedLauncher):
        if token is not _MINT:
            raise trust.TrustError("only the trusted launcher issues a launcher anchor")
        object.__setattr__(self, "anchor_id", anchor_id)
        object.__setattr__(self, "key", key)
        object.__setattr__(self, "_launcher", launcher)

    def __init_subclass__(cls, **kwargs: Any) -> None:
        raise TypeError("a launcher anchor has no subclasses")

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError("a launcher anchor is immutable")

    def __delattr__(self, name: str) -> None:
        raise AttributeError("a launcher anchor is immutable")

    def __copy__(self) -> LauncherAnchor:
        raise TypeError("a launcher anchor is not copied")

    def __deepcopy__(self, memo: object) -> LauncherAnchor:
        raise TypeError("a launcher anchor is not copied")

    def __reduce_ex__(self, protocol: object) -> Any:
        raise TypeError("a launcher anchor is not serialized")

    def __repr__(self) -> str:
        return f"LauncherAnchor({getattr(self, 'anchor_id', '?')!r})"


def anchor_problem(anchor: LauncherAnchor) -> str:
    """Why the launcher does not stand behind this anchor ("" when it does)."""
    launcher = getattr(anchor, "_launcher", None)
    if anchor not in _ISSUED or type(launcher) is not TrustedLauncher:
        return "the launcher anchor was not issued by the trusted launcher"
    if launcher._anchor is not anchor:
        return "the launcher anchor was not issued by the trusted launcher"
    if launcher._closed:
        return "the launcher that issued the anchor is closed"
    return ""


def launch_problem(anchor: LauncherAnchor, launch: object) -> str:
    """D115 (C6 stage 1): why the trusted launcher does not stand behind this
    launch ("" when it does): the anchor is issued and live
    (``anchor_problem``) and the launch is the very one its launcher admitted."""
    problem = anchor_problem(anchor)
    if problem:
        return problem
    launcher = anchor._launcher
    if type(launch) is not Launch or launcher._launches.get(launch.launch_id) is not launch:
        return "the launch was not admitted by the launcher that issued the anchor"
    return ""


def journal_head_rows(anchor: LauncherAnchor, launch: object) -> tuple[dict[str, Any], ...]:
    """D116 (W3, the D115 decision 1): the ``p1_journal_head`` rows the
    authority recorded for THIS launch (``confirm_journal_head``), from its
    operation record verified by the launcher itself (chain, canonical form,
    its own session). C6 takes its expected heads from these rows only.
    Raises ``RecordError`` when the launcher does not stand behind the anchor
    and the launch, or the record does not verify."""
    problem = launch_problem(anchor, launch)
    if problem:
        raise RecordError(problem)
    assert type(launch) is Launch
    launcher = anchor._launcher
    rows = launcher.verified_record()
    # D118 (Q02-F1): the launch's own ``launched`` row (its collector session
    # and key) must be in the record: a launch without it is not given rows
    launched = [
        row for row in rows
        if row.get("op") == "launched" and row.get("launch_id") == launch.launch_id
    ]  # fmt: skip
    key_digest = hashlib.sha256(launch.collector.key).hexdigest()
    if not (
        len(launched) == 1
        and launched[0].get("collector_session") == launch.collector.session_id
        and launched[0].get("collector_key_sha256") == key_digest
    ):
        raise RecordError("no launched row of the launch in the launcher's record")
    heads = tuple(
        row for row in rows
        if row.get("op") == JOURNAL_HEAD_OP and row.get("launch_id") == launch.launch_id
    )  # fmt: skip
    # D118 addendum: one confirmation per launch; none or more is refused
    if len(heads) != 1:
        raise RecordError(f"not exactly one p1_journal_head row of the launch ({len(heads)})")
    (row,) = heads
    confirmed = launcher._heads.get(launch.launch_id)
    if confirmed is None:  # D118 (Q02-F2): only what the authority confirmed itself
        raise RecordError("a p1_journal_head row not confirmed by the authority")
    mac = row.get("head_mac")
    if not (
        type(mac) is str and hmac.compare_digest(mac, journal_head_mac(launcher._head_key, row))
    ):
        raise RecordError("the head MAC of the p1_journal_head row does not verify")
    if row.get("journal") != confirmed[0]:
        raise RecordError("a p1_journal_head row not confirmed by the authority")
    return heads


def journal_head_image(anchor: LauncherAnchor, launch: object) -> bytes:
    """D118 addendum: the very image the authority computed the confirmed head
    on (kept by the launcher, never read again from P1's files), checked
    against the launch's one verified head row (its size and SHA-256). C6
    compares the evidence journal with it and verifies it."""
    (row,) = journal_head_rows(anchor, launch)
    assert type(launch) is Launch
    _journal, image = anchor._launcher._heads[launch.launch_id]
    if not (
        len(image) == row.get("image_bytes")
        and hmac.compare_digest(hashlib.sha256(image).hexdigest(), str(row.get("image_sha256")))
    ):
        raise RecordError("the kept image is not the image of the confirmed head row")
    return image


def qualification(
    anchor: LauncherAnchor, collector: CollectorTrust, grant: trust.LaunchGrant
) -> tuple[str, str] | None:
    """The last gates of formal acceptance for a launcher anchor (``None``
    when both hold): the collector is the very one the launcher issued for
    the launch of this grant (L5), and the launcher runs in its deployed
    separation (stage 3)."""
    launcher = anchor._launcher
    mac: object = grant.mac
    launch = launcher._by_grant.get(mac) if isinstance(mac, str) else None
    if launch is None or launch.collector is not collector:
        return (
            e6.FAIL,
            "the collector is not the one the trusted launcher issued for this launch",
        )
    if not launcher._deployed:
        return (e6.UNCONFIRMED, E6_LAUNCHER_NOT_DEPLOYED)
    return None


# ---------------------------------------------------------------- the C6 pipeline (W-C3)

# D123 (W62 2.1): the formal acceptance's C6 configuration, made by the
# authority alone (synthetic bounds, not approved values). The tests change
# ``ACCEPTANCE_READ_BYTES`` and ``ACCEPTANCE_DEADLINE_MS`` to run the budget
# and the deadline out (W62 C-1).
RECORD_NAME = "deadline-supervisor.log"  # the DS record the export carries
ACCEPTANCE_READ_BYTES = 1 << 30
ACCEPTANCE_DEADLINE_MS = 10 * 60 * 1000
_ACCEPTANCE_BIG = 1 << 40


def _registry() -> Any:
    from prototypes.c6_foundation.foundation import OwnershipRegistry

    return OwnershipRegistry()


class _MonotonicMs:
    """The C6 accounting clock: monotonic milliseconds."""

    def now(self) -> int:
        return time.monotonic_ns() // 1_000_000


def acceptance_query(spec: e6.RunSpec) -> Any:
    """W62 D-5: the one diagnostic query, from the approved spec only."""
    import dataclasses

    from support import e6_c6 as c6

    # C4 (bytes) takes each observation's fields as a tuple; the approved
    # spec, read from its JSON document, holds them as a list (same values)
    required = tuple(dataclasses.replace(r, fields=tuple(r.fields)) for r in spec.diag_required)
    return c6.DiagnosticQuery(
        scope=spec.diag_scope, required=required,
        approved_empty=spec.diag_approved_empty, run_id=spec.run_id,
    )  # fmt: skip


def _acceptance_policy(clock: _MonotonicMs) -> Any:
    from prototypes.c6_foundation.foundation import AcquisitionPolicy, Resource

    limits = {r: _ACCEPTANCE_BIG for r in Resource}
    limits.update({
        Resource.READ_BYTES: ACCEPTANCE_READ_BYTES, Resource.TRAVERSAL_DEPTH: 1,
        Resource.SCANS: 8, Resource.SQLITE_UNITS: 16, Resource.INVENTORY_ENTRIES: 64,
    })  # fmt: skip
    reserve = {r: 0 for r in Resource}
    reserve[Resource.SCANS] = 2
    return AcquisitionPolicy(
        limits=limits, cleanup_reserve=reserve, deadline=clock.now() + ACCEPTANCE_DEADLINE_MS
    )


@dataclass(frozen=True)
class Acceptance:
    """``acceptance_pipeline``'s result: the pipeline, and what the use reads
    with it (the launch's confirmed P1 journal in the lease, the record key)."""

    pipeline: Any
    journal: str
    record_key: bytes = field(repr=False)


def acceptance_pipeline(
    anchor: LauncherAnchor,
    bundle: trust.VerifiedRun,
    spec: e6.RunSpec,
    *,
    dir_fd: int,
    directory: tuple[int, int],
    lock: tuple[int, int],
) -> Acceptance:
    """D123 (W-C3a, W62 2.1): the C6 pipeline of one formal acceptance.
    Everything it is configured with comes from the authority: the launch
    (the one the launcher admitted for the bundle's grant, named by the
    bundle), the retained inventory (the bundle's sizes and SHA-256s, the
    held directory and lock identities), the layout (the DS record and the
    launch's one confirmed P1 journal), the keys (the authority's record
    key), the diagnostic query (the approved spec), the bounds, the clock and
    the launcher's own claim registry. Raises ``RecordError`` when the
    launcher does not stand behind the bundle's launch or no P1 journal head
    was confirmed for it (W62 D-2)."""
    from agent_core_supervisor.record import FileIdentity, OwnershipPolicy
    from support import e6_c6 as c6
    from support import e6_run_evidence as run_values

    problem = anchor_problem(anchor)
    if problem:
        raise RecordError(problem)
    launcher = anchor._launcher
    mac: object = bundle.grant.mac
    launch = launcher._by_grant.get(mac) if isinstance(mac, str) else None
    if launch is None or launch.launch_id != bundle.launch_id:
        raise RecordError("the bundle is not of a launch the launcher admitted")
    try:
        (row,) = journal_head_rows(anchor, launch)
    except ValueError as exc:  # pragma: no cover -- journal_head_rows returns one
        raise RecordError("not exactly one confirmed P1 journal head") from exc
    layout = c6.Layout(
        record=RECORD_NAME,
        journals=(c6.JournalEntry(str(row["journal"]), str(row["tenant"])),),
        material=run_values.NAME,  # D125b-1 1: the run's values, a layout file
    )
    lock_name = RECORD_NAME + ".lock"
    sizes, digests = dict(bundle.sizes), dict(bundle.retained)
    if any(v == trust.DIRECTORY for v in digests.values()):
        raise RecordError("the retained evidence holds a directory (the C6 layout is flat)")
    if set(sizes) != set(digests) - {lock_name}:
        raise RecordError("the bundle's sizes and contents name other files")
    inventory = c6.RetainedInventory(
        entries={n: c6.InventoryEntry(sizes[n], digests[n]) for n in sorted(sizes)},
        directory=FileIdentity(*directory), lock=FileIdentity(*lock),
    )  # fmt: skip
    key = launcher._authority._record_key
    if key is None:
        raise RecordError("the authority holds no record key")
    clock = _MonotonicMs()
    config = c6.Config(
        ownership=OwnershipPolicy(uid=os.geteuid(), forbidden_mode=0o077),
        limits=c6.Limits(
            max_record_bytes=1 << 26, max_head_bytes=1 << 16, max_lines=1 << 20,
            max_diagnostic_bytes=1 << 26, max_required=1 << 12,
            max_journal_bytes=MAX_JOURNAL_IMAGE, max_entries=64,
        ),
        record_key=key, diagnostic_key=key, query=acceptance_query(spec),
        acquisition=_acceptance_policy(clock), clock=clock, registry=launcher._registry,
    )  # fmt: skip
    pipeline = c6.Pipeline(anchor, launch, dir_fd, inventory, layout, config)
    return Acceptance(pipeline, layout.journals[0].name, key)


# ---------------------------------------------------------------- the record (L11)


def _canonical(obj: Mapping[str, Any]) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("ascii") + b"\n"


class OperationRecord:
    """An append-only MAC chain of the launcher's operations under the record
    key: entry ``seq`` binds the previous entry's MAC; ``close`` seals it.
    D116 (Q01-F5): the record has a random session id (in its ``open`` row)
    and every row the time ``at_ns`` of the launcher's clock."""

    def __init__(self, key: bytes, clock_ns: Callable[[], int] = time.time_ns) -> None:
        self._key = key
        self._clock = clock_ns
        self._session = secrets.token_hex(16)
        self._lines: list[bytes] = []
        self._prev = ""
        self._sealed = False
        self._lock = threading.Lock()

    @property
    def sealed(self) -> bool:
        return self._sealed

    @property
    def session(self) -> str:
        """The id the owner notes outside the VM and checks the record against."""
        return self._session

    def append(self, token: object, op: str, /, **fields: str | int | bool) -> None:
        """D118 (Q02-F2): only the launcher writes its record (its private
        token); a row written otherwise is refused, not recorded."""
        if token is not _MINT:
            raise RecordError("only the launcher writes its record")
        with self._lock:
            if self._sealed:
                raise RecordError("the record is sealed")
            if len(self._lines) >= MAX_RECORD_ENTRIES:
                raise RecordError("the record is full")
            at_ns = self._clock()
            if type(at_ns) is not int:
                raise RecordError("the launcher's clock did not give an int")
            entry: dict[str, str | int | bool] = {
                **fields, "seq": len(self._lines), "op": op, "prev": self._prev, "at_ns": at_ns,
            }  # fmt: skip
            if not self._lines:
                entry["session"] = self._session
            mac = hmac.new(self._key, _RECORD_DOMAIN + encode(entry), hashlib.sha256).hexdigest()
            self._lines.append(_canonical({**entry, "mac": mac}))
            self._prev = mac
            if op == "close":
                self._sealed = True

    def export(self) -> bytes:
        with self._lock:
            return b"".join(self._lines)


class RecordView:
    """D118 (Q02-F2): the read-only window on the launcher's record that its
    callers get: the session, whether it is sealed, and the export."""

    __slots__ = ("_record",)

    def __init__(self, record: OperationRecord) -> None:
        self._record = record

    @property
    def session(self) -> str:
        return self._record.session

    @property
    def sealed(self) -> bool:
        return self._record.sealed

    def export(self) -> bytes:
        return self._record.export()


def _no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for key, value in pairs:
        if key in obj:
            raise RecordError(f"a duplicated key {key[:40]!r}")
        obj[key] = value
    return obj


def _verify_record(
    data: bytes, record_key: bytes, *, sealed: bool, session: str | None
) -> tuple[dict[str, Any], ...]:
    if type(data) is not bytes or (data and not data.endswith(b"\n")):
        raise RecordError("the record is not a sequence of lines")
    if b"\r" in data:
        raise RecordError("the record holds a carriage return")
    entries: list[dict[str, Any]] = []
    prev = ""
    for seq, raw in enumerate(data.split(b"\n")[:-1]):
        try:
            obj = json.loads(raw.decode("ascii"), object_pairs_hook=_no_duplicates)
        except RecordError as exc:
            raise RecordError(f"entry {seq}: {exc}") from exc
        except (UnicodeDecodeError, ValueError) as exc:
            raise RecordError(f"entry {seq} is not an ASCII JSON line") from exc
        if not isinstance(obj, dict):
            raise RecordError(f"entry {seq} is not an object")
        if raw + b"\n" != _canonical(obj):  # Q01-F4: the bytes, not only the meaning
            raise RecordError(f"entry {seq} is not in the canonical form")
        mac = obj.pop("mac", None)
        if not (isinstance(mac, str) and _HEX64.fullmatch(mac)):
            raise RecordError(f"entry {seq} has no well-formed MAC")
        if obj.get("seq") != seq or obj.get("prev") != prev:
            raise RecordError(f"entry {seq} is out of order or not chained")
        if type(obj.get("at_ns")) is not int:
            raise RecordError(f"entry {seq} has no time")
        try:
            body = encode(obj)
        except ObservationError as exc:
            raise RecordError(f"entry {seq} cannot be encoded: {exc}") from exc
        expected = hmac.new(record_key, _RECORD_DOMAIN + body, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(mac, expected):
            raise RecordError(f"entry {seq} is not authentic")
        if entries and entries[-1]["op"] == "close":
            raise RecordError("an entry follows the close")
        if seq == 0:
            found: object = obj.get("session")
            if obj.get("op") != "open" or not (
                isinstance(found, str) and _SESSION.fullmatch(found)
            ):
                raise RecordError("the record does not open with a session")
            if session is not None and not hmac.compare_digest(found, session):
                raise RecordError("the record is of another session")
        elif "session" in obj:
            raise RecordError(f"entry {seq} names a session")
        entries.append(obj)
        prev = mac
    if session is not None and not entries:
        raise RecordError("the record is of another session")
    if sealed and (not entries or entries[-1]["op"] != "close"):
        raise RecordError("the record is not closed (truncated or still open)")
    return tuple(entries)


def verify_record(
    data: bytes, owner_key: bytes, *, sealed: bool = True, session: str | None = None
) -> tuple[dict[str, Any], ...]:
    """The owner's check of an exported record (outside the VM), from the
    owner key (the record key is derived): every entry canonical, authentic,
    in order, chained, with a time; the first is ``open`` with a session id
    (equal to ``session`` when given); with ``sealed``, ending with ``close``."""
    if type(owner_key) is not bytes:
        raise RecordError("the owner key is not bytes")
    return _verify_record(data, derive_keys(owner_key).record, sealed=sealed, session=session)


# ---------------------------------------------------------------- the launcher


def checkout_identity(root: Path) -> Callable[[TrustAnchor], object]:
    """The deployed code-identity check (L3): ``verify_execution`` on the
    checkout at ``root`` (raises ``IdentityError``)."""

    def check(anchor: TrustAnchor) -> object:
        return verify_execution(Path(root), anchor)

    return check


@dataclass(frozen=True)
class SubjectView:
    """What the execution subject receives: the approved spec and the
    verified, read-only inputs (no key)."""

    launch_id: str
    spec: e6.RunSpec
    inputs: Mapping[str, bytes]


@dataclass(frozen=True)
class Launch:
    """One admitted launch. ``collector`` (its key) belongs to the collector
    and the verifier side only; ``subject`` is what the subject gets."""

    launch_id: str
    identity: TrustAnchor
    spec: e6.RunSpec
    inputs: Mapping[str, bytes]
    collector: CollectorTrust
    grant: trust.LaunchGrant
    input_root: Path
    subject: SubjectView = field(repr=False)


def _read_input(root: Path, name: str, entry: InputEntry) -> bytes:
    """One permitted input, opened once without following a link, regular,
    not writable, read through that descriptor up to its bound, with the
    permitted digest; those same bytes are returned (L4)."""
    try:
        fd = os.open(root / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError as exc:
        raise LaunchRefusedError(f"input {name}: cannot be opened safely ({exc.strerror})") from exc
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise LaunchRefusedError(f"input {name}: not a regular file")
        if st.st_mode & 0o222:
            raise LaunchRefusedError(f"input {name}: writable, not a read-only input")
        if st.st_size > entry.max_bytes:
            raise LaunchRefusedError(f"input {name}: larger than its authorized bound")
        chunks: list[bytes] = []
        size = 0
        while chunk := os.read(fd, 1 << 16):
            size += len(chunk)
            if size > entry.max_bytes:
                raise LaunchRefusedError(f"input {name}: larger than its authorized bound")
            chunks.append(chunk)
    finally:
        os.close(fd)
    data = b"".join(chunks)
    if not hmac.compare_digest(hashlib.sha256(data).hexdigest(), entry.sha256):
        raise LaunchRefusedError(f"input {name}: not the authorized input")
    return data


def _read_at(dir_fd: int, name: str, *, missing_ok: bool = False) -> bytes | None:
    """One file of the P1 home, opened through ``dir_fd`` without following a
    link, regular, within ``MAX_JOURNAL_IMAGE``, read through that descriptor."""
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
                     dir_fd=dir_fd)  # fmt: skip
    except FileNotFoundError:
        if missing_ok:
            return None
        raise LaunchRefusedError(f"the P1 journal {name} is missing") from None
    except OSError as exc:
        raise LaunchRefusedError(f"{name}: cannot be opened safely ({exc.strerror})") from exc
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise LaunchRefusedError(f"{name}: not a regular file")
        chunks: list[bytes] = []
        size = 0
        while chunk := os.read(fd, 1 << 20):
            size += len(chunk)
            if size > MAX_JOURNAL_IMAGE:
                raise LaunchRefusedError(f"{name}: larger than the launcher reads")
            chunks.append(chunk)
    finally:
        os.close(fd)
    return b"".join(chunks)


@dataclass(frozen=True, repr=False)
class _ConfirmedHead:
    """D118 addendum: a head the authority computed, with the image it was
    computed on (the image is kept; the row carries its digest and size)."""

    image: bytes
    owner_epoch: int
    tenant_seq: int
    head_hash: str


def _checkpointed_image(data: bytes, wal: bytes | None) -> bytes:
    """The authority's own WAL-free image of P1's journal: the copied main
    file (and its WAL, if P1 left one) in a private directory, checkpointed
    by ``VACUUM INTO`` and read back without following a link."""
    with tempfile.TemporaryDirectory(prefix="e6-head-") as private:
        copy = Path(private) / "journal.db"
        copy.write_bytes(data)
        if wal is not None:
            Path(f"{copy}-wal").write_bytes(wal)
        image = Path(private) / "image.db"
        src = sqlite3.connect(f"{copy.as_uri()}?mode=rw", uri=True, isolation_level=None)
        try:
            src.execute("VACUUM INTO ?", (str(image),))
        finally:
            src.close()
        fd = os.open(image, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            if os.fstat(fd).st_size > MAX_JOURNAL_IMAGE:
                raise LaunchRefusedError("the P1 journal image is larger than the launcher reads")
            chunks: list[bytes] = []
            while chunk := os.read(fd, 1 << 20):
                chunks.append(chunk)
        finally:
            os.close(fd)
    return b"".join(chunks)


def _read_journal_head(root: Path, launch_id: str, journal: str, tenant: str) -> _ConfirmedHead:
    """W3: the head of ``tenant`` in the P1 journal, computed by the authority
    itself. D118 (Q02-F3): from its layout ``<root>/<launch id>/<journal>``,
    each step opened without following a link; the journal (and its WAL, if
    P1 left one) is copied through those descriptors; a hot rollback journal
    is refused. D118 addendum: the head is computed only from the
    authority's own WAL-free image (``_checkpointed_image``; C5 refuses an
    image in WAL mode), and that very image is returned with it to be kept;
    no value from P1 or the caller is used."""
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    try:
        root_fd = os.open(root, flags)
    except OSError as exc:
        raise LaunchRefusedError(f"the P1 homes cannot be opened safely ({exc.strerror})") from exc
    try:
        try:
            home_fd = os.open(launch_id, flags, dir_fd=root_fd)
        except OSError as exc:
            raise LaunchRefusedError(
                f"the P1 home of the launch cannot be opened safely ({exc.strerror})"
            ) from exc
        try:
            data = _read_at(home_fd, journal)
            wal = _read_at(home_fd, journal + "-wal", missing_ok=True)
            if _read_at(home_fd, journal + "-journal", missing_ok=True) is not None:
                raise LaunchRefusedError("the P1 journal has a hot rollback journal")
        finally:
            os.close(home_fd)
    finally:
        os.close(root_fd)
    assert data is not None
    image = _checkpointed_image(data, wal)
    snap = SqliteJournal.open_verified_bytes(image, max_bytes=MAX_JOURNAL_IMAGE)
    try:
        head = snap.verify_tenant(TenantId(tenant))
        epoch = snap.owner_epoch
    finally:
        snap.close()
    if head is None:
        raise LaunchRefusedError("the P1 journal has no head for the tenant")
    return _ConfirmedHead(image, epoch, head.tenant_seq, str(head.head_hash))


def _reason(exc: BaseException) -> str:
    text = str(exc) if isinstance(exc, LaunchRefusedError) else f"{type(exc).__name__}: {exc}"
    return text[:MAX_REASON]


class TrustedLauncher:
    """The launcher over the owner key read from the authority store; made
    only by ``open``."""

    def __init__(
        self,
        token: object,
        key: bytes,
        *,
        anchor_id: str,
        harness_uid: int,
        deployed: bool,
        identity: Callable[[TrustAnchor], object],
        is_revoked: Callable[[str], bool],
        clock_ns: Callable[[], int],
        record_key: bytes | None,
        evidence_root: Path | None,
        p1_root: Path | None = None,
        run_units: Callable[[str], Mapping[str, str]] | None = None,
    ) -> None:
        if token is not _MINT:
            raise LaunchRefusedError("a launcher is made only by TrustedLauncher.open")
        self._closed = False
        self._deployed = deployed
        self._identity = identity
        self._is_revoked = is_revoked
        self._clock = clock_ns
        self._gate = threading.Lock()  # never waited for (OD-87-9)
        self._used: set[str] = set()
        self._active: str | None = None
        self._launches: dict[str, Launch] = {}
        self._by_grant: dict[str, Launch] = {}
        self._retained: set[str] = set()
        # D118 addendum: launch id -> (journal, the image its head was computed on)
        self._heads: dict[str, tuple[str, bytes]] = {}
        # D123 (W62 2.1): the C6 source claims, one registry per authority
        self._registry = _registry()
        self._p1_root = None if p1_root is None else Path(p1_root)
        self._run_units = run_units
        keys = derive_keys(key)  # Q01-F7: the owner key itself is not kept
        self._permit_key = keys.permit
        self._record_key = keys.record
        self._head_key = keys.head
        self._record = OperationRecord(keys.record, clock_ns)
        self._anchor = LauncherAnchor(_MINT, anchor_id, keys.bundle, self)
        _ISSUED.add(self._anchor)
        self._authority = trust.SyntheticLauncher(
            self._anchor, record_key=record_key, evidence_root=evidence_root
        )
        self._record.append(
            _MINT, "open", anchor_id=anchor_id, euid=os.geteuid(), harness_uid=harness_uid,
            deployed=deployed,
        )  # fmt: skip

    @classmethod
    def open(
        cls,
        key_path: Path,
        *,
        anchor_id: str,
        harness_uid: int,
        identity: Callable[[TrustAnchor], object],
        is_revoked: Callable[[str], bool],
        clock_ns: Callable[[], int] = time.time_ns,
        record_key: bytes | None = None,
        evidence_root: Path | None = None,
        p1_root: Path | None = None,
        run_units: Callable[[str], Mapping[str, str]] | None = None,
    ) -> TrustedLauncher:
        """D118 (Q02-F3): ``p1_root`` is the authority's layout of the P1
        homes (``<p1_root>/<launch id>/<journal>``); ``run_units`` gives the
        state of the launch's P1 and P2 units (``{"p1": ..., "p2": ...}``, the
        systemd ``ActiveState`` in deployment). Without them no journal head
        can be confirmed."""
        given: object = anchor_id
        if not (isinstance(given, str) and _ID.fullmatch(given)):
            raise LaunchRefusedError("the anchor id is malformed")
        key = read_authority_key(Path(key_path), harness_uid)
        return cls(
            _MINT, key, anchor_id=anchor_id, harness_uid=harness_uid,
            deployed=deployment_matches(os.geteuid(), harness_uid), identity=identity,
            is_revoked=is_revoked, clock_ns=clock_ns, record_key=record_key,
            evidence_root=evidence_root, p1_root=p1_root, run_units=run_units,
        )  # fmt: skip

    @property
    def anchor(self) -> LauncherAnchor:
        return self._anchor

    @property
    def deployed(self) -> bool:
        return self._deployed

    @property
    def ledger(self) -> trust.ExportLedger:
        """The authority's own record of export digests."""
        return self._authority.ledger

    @property
    def record(self) -> RecordView:
        """D118 (Q02-F2): a read-only window (session, sealed, export)."""
        return RecordView(self._record)

    def verified_record(self) -> tuple[dict[str, Any], ...]:
        """The launcher's own check of its record so far (its record key; no
        owner key): canonical, authentic, chained, of its own session."""
        return _verify_record(
            self._record.export(), self._record_key, sealed=False, session=self._record.session
        )

    # ------------------------------------------------------------ admission

    @staticmethod
    def _exact_copy(permit: Permit) -> Permit:
        """Q01-F1: every field by exact type; the inventory read ONCE into a
        dict of rebuilt entries. Only the returned permit is used after.

        D118 (Q02-F1): every field is read ONCE, before the inventory is read
        (user code may run inside that read), and the copy is made from what
        was read and checked, never from the permit again."""
        got: dict[str, Any] = {name: getattr(permit, name, None)
               for name in (*_PERMIT_STR_FIELDS, *_PERMIT_INT_FIELDS, "inputs")}  # fmt: skip
        for name in _PERMIT_STR_FIELDS:
            if type(got[name]) is not str:
                owner = "the permit is not the owner's: " if name == "mac" else ""
                raise LaunchRefusedError(f"{owner}the permit's {name} is not a str")
        for name in _PERMIT_INT_FIELDS:
            if type(got[name]) is not int:
                raise LaunchRefusedError(f"the permit's {name} is not an int")
        given: object = got["inputs"]
        if type(given) not in (dict, MappingProxyType):
            raise LaunchRefusedError("the input inventory is not a dict or a mapping proxy")
        assert isinstance(given, Mapping)
        try:
            copied = dict(given)  # the one read of the owner's inventory
        except Exception as exc:  # a proxy over a mapping that fails: refused, recorded
            raise LaunchRefusedError(f"the input inventory cannot be read: {exc!r}") from exc
        if not 1 <= len(copied) <= MAX_INPUTS:
            raise LaunchRefusedError("the input inventory is empty or too large")
        entries: dict[str, InputEntry] = {}
        for name, entry in copied.items():
            if type(name) is not str:
                raise LaunchRefusedError("the input inventory has a name that is not a str")
            if not (
                type(entry) is InputEntry
                and type(entry.sha256) is str
                and type(entry.max_bytes) is int
            ):
                raise LaunchRefusedError(f"the input inventory: {name[:128]!r} is malformed")
            entries[name] = InputEntry(entry.sha256, entry.max_bytes)
        return Permit(
            got["anchor_id"], got["launch_id"], got["issued_ns"], got["not_after_ns"],
            got["approval_commit"], got["execution_sha"], got["spec_digest"],
            got["collector_id"], got["provenance"], MappingProxyType(entries), got["mac"],
        )  # fmt: skip

    def _authenticate(self, permit: object) -> Permit:
        if permit is None:
            raise LaunchRefusedError("E6_NO_PERMIT: no owner permit")
        if type(permit) is not Permit:
            raise LaunchRefusedError("not a permit")
        copy = self._exact_copy(permit)
        try:
            expected = _permit_mac(self._permit_key, copy)
        except (ObservationError, TypeError, ValueError) as exc:
            raise LaunchRefusedError(f"the permit is not the owner's ({exc})") from exc
        if not (
            copy.anchor_id == self._anchor.anchor_id
            and _HEX64.fullmatch(copy.mac)
            and hmac.compare_digest(copy.mac, expected)
        ):
            raise LaunchRefusedError("the permit is not the owner's")
        return copy

    @staticmethod
    def _check_shape(permit: Permit) -> TrustAnchor:
        launch_id: object = permit.launch_id
        if not (isinstance(launch_id, str) and _ID.fullmatch(launch_id)):
            raise LaunchRefusedError("the launch id is malformed")
        if any(type(v) is not int for v in (permit.issued_ns, permit.not_after_ns)):
            raise LaunchRefusedError("the permit's times are malformed")
        inputs: object = permit.inputs
        if not isinstance(inputs, Mapping) or not 1 <= len(inputs) <= MAX_INPUTS:
            raise LaunchRefusedError("the input inventory is empty or too large")
        if RUNSPEC_INPUT not in inputs:
            raise LaunchRefusedError("the input inventory has no RunSpec")
        for name, entry in inputs.items():
            plain: object = name
            if not (isinstance(plain, str) and _NAME.fullmatch(plain)):
                raise LaunchRefusedError(f"{name!r} is not a plain input name")
            if type(entry) is not InputEntry or type(entry.max_bytes) is not int:
                raise LaunchRefusedError(f"input {name}: a malformed entry")
            if not 0 < entry.max_bytes <= MAX_INPUT_BYTES:
                raise LaunchRefusedError(f"input {name}: its bound is not within the launcher's")
            sha: object = entry.sha256
            if not (isinstance(sha, str) and _HEX64.fullmatch(sha)):
                raise LaunchRefusedError(f"input {name}: a malformed digest")
        try:
            return TrustAnchor(permit.approval_commit, permit.execution_sha, permit.spec_digest)
        except IdentityError as exc:
            raise LaunchRefusedError(f"the identities are malformed: {exc}") from exc

    def _admit(self, permit: object, seen: list[Permit]) -> tuple[Permit, TrustAnchor]:
        """Admission, atomic in this process: refused at once when another
        admission holds the gate (never waits), when the permit is not the
        owner's, used, revoked, expired, not yet valid or too long-lived,
        malformed, or when another launch is in progress. The launch id is
        consumed here."""
        if not self._gate.acquire(blocking=False):
            raise LaunchRefusedError("another launch is in admission (refused without waiting)")
        try:
            if self._closed:
                raise LaunchRefusedError("the launcher is closed")
            checked = self._authenticate(permit)
            seen.append(checked)  # Q01-F6: a later refusal names the launch and the permit
            if checked.launch_id in self._used:
                raise LaunchRefusedError("the permit was already used (one launch per permit)")
            if self._is_revoked(checked.launch_id):
                raise LaunchRefusedError("the permit was revoked")
            now = self._clock()
            if now < checked.issued_ns:
                raise LaunchRefusedError("the permit is not yet valid")
            if now > checked.not_after_ns:
                raise LaunchRefusedError("the permit has expired")
            if checked.not_after_ns - checked.issued_ns > MAX_PERMIT_LIFETIME_NS:
                raise LaunchRefusedError("the permit's lifetime is longer than the launcher allows")
            identity = self._check_shape(checked)
            if self._active is not None:
                raise LaunchRefusedError("another launch is in progress (refused without waiting)")
            self._used.add(checked.launch_id)
            self._active = checked.launch_id
            return checked, identity
        finally:
            self._gate.release()

    def _prepare(self, permit: Permit, identity: TrustAnchor, root: Path) -> Launch:
        try:
            self._identity(identity)  # L3: BEFORE any input is read
        except IdentityError as exc:
            raise LaunchRefusedError(f"the code is not the authorized identity: {exc}") from exc
        except Exception as exc:  # Q01-F6: L9, refused as the launcher's own refusal
            raise LaunchRefusedError(
                f"the code identity check failed: {type(exc).__name__}: {exc}"
            ) from exc
        try:
            present = {entry.name for entry in os.scandir(root)}
        except OSError as exc:
            raise LaunchRefusedError(f"the input directory cannot be listed ({exc})") from exc
        extra = present - set(permit.inputs)
        if extra:
            raise LaunchRefusedError(f"{len(extra)} input file(s) outside the authorized inventory")
        verified = {name: _read_input(root, name, e) for name, e in sorted(permit.inputs.items())}
        try:
            doc = json.loads(verified[RUNSPEC_INPUT])
            if not isinstance(doc, dict) or e6.spec_digest(doc) != permit.spec_digest:
                raise LaunchRefusedError("the RunSpec is not the authorized one")
            spec = e6.load_run_spec(
                doc, execution_sha=permit.execution_sha, approved=frozenset({permit.spec_digest})
            )
        except (ValueError, TypeError, KeyError, e6.BoundsError, ObservationError) as exc:
            raise LaunchRefusedError(f"the RunSpec cannot be loaded: {exc}") from exc
        try:  # L5: a fresh key and session for this launch only
            collector = CollectorTrust(
                permit.collector_id, secrets.token_bytes(32), permit.provenance,
                f"launch-{secrets.token_hex(16)}",
            )  # fmt: skip
        except ObservationError as exc:
            raise LaunchRefusedError(f"the collector is malformed: {exc}") from exc
        grant = self._authority.grant(identity, collector, {RUNSPEC_INPUT: verified[RUNSPEC_INPUT]})
        inputs = MappingProxyType(verified)
        return Launch(
            permit.launch_id, identity, spec, inputs, collector, grant, root,
            SubjectView(permit.launch_id, spec, inputs),
        )  # fmt: skip

    def _note(self, op: str, **fields: str | int | bool) -> None:
        if not self._record.sealed:
            self._record.append(_MINT, op, **fields)

    @staticmethod
    def _named(permit: Permit) -> dict[str, str | int | bool]:
        return {"launch_id": permit.launch_id[:128], "permit_mac": permit.mac}

    def launch(self, permit: Permit | None, input_root: Path) -> Launch:
        seen: list[Permit] = []
        try:
            checked, identity = self._admit(permit, seen)
        except BaseException as exc:  # Q01-F6: recorded, then raised again
            named = self._named(seen[0]) if seen else {}
            op = "refused" if isinstance(exc, Exception) else "interrupted"
            self._note(op, reason=_reason(exc), **named)
            raise
        try:
            launch = self._prepare(checked, identity, Path(input_root))
        except BaseException as exc:
            op = "refused" if isinstance(exc, Exception) else "interrupted"
            self._note(op, reason=_reason(exc), **self._named(checked))
            raise
        finally:
            self._active = None
        # D118 (Q02-F1): registered only once its ``launched`` row is written;
        # a row that cannot be written is a refusal (the launch id stays used)
        try:
            self._record.append(
                _MINT, "launched", launch_id=launch.launch_id, permit_mac=checked.mac,
                approval_commit=identity.approval_commit, execution_sha=identity.execution_sha,
                spec_digest=identity.spec_digest, collector_id=launch.collector.collector_id,
                collector_key_sha256=hashlib.sha256(launch.collector.key).hexdigest(),
                collector_session=launch.collector.session_id,
                provenance=launch.collector.provenance, not_after_ns=checked.not_after_ns,
                inputs=json.dumps(
                    {name: e.sha256 for name, e in checked.inputs.items()},
                    sort_keys=True, separators=(",", ":"),
                ),
            )  # fmt: skip
        except BaseException as exc:
            op = "refused" if isinstance(exc, Exception) else "interrupted"
            self._note(op, reason=_reason(exc), **self._named(checked))
            if isinstance(exc, Exception):
                raise LaunchRefusedError(
                    f"the launched row cannot be written: {type(exc).__name__}: {exc}"
                ) from exc
            raise
        self._launches[launch.launch_id] = launch
        self._by_grant[launch.grant.mac] = launch
        return launch

    # ------------------------------------------------------------ after the run

    def _own(self, launch: object) -> Launch:
        if self._closed:
            raise LaunchRefusedError("the launcher is closed")
        if type(launch) is not Launch or self._launches.get(launch.launch_id) is not launch:
            raise LaunchRefusedError("not a launch of this launcher")
        return launch

    def retain_export(self, launch: Launch, export_dir: Path) -> None:
        """L6: the export digest of the launch's run, retained once.

        D124 (W-C3b, W62 4.2, T17-F7): the authority computes the digest
        ITSELF from the export directory (``e6_artifacts.compute_export_digest``:
        every file read once through descriptors, bounded); no digest is
        taken from the caller (a ``str`` is refused, never read as a path)
        and the digest the writer names in its manifest is never used: when
        it is not the computed one, both are recorded (``retain_refused``)
        and the export is refused."""
        from support import e6_artifacts as art  # it builds on the trust module too
        from support.e6_export import ExportError

        try:
            own = self._own(launch)
            given: object = export_dir
            if not isinstance(given, os.PathLike):
                raise LaunchRefusedError(
                    "the export is named by its directory, never by a digest or a string"
                )
            if own.launch_id in self._retained:
                raise LaunchRefusedError("the export digest of this launch is already retained")
            try:
                computed = art.compute_export_digest(Path(given))
            except ExportError as exc:
                raise LaunchRefusedError(f"the export cannot be read: {exc}") from exc
            if computed.claimed != computed.digest:
                claimed = computed.claimed
                shown = claimed if isinstance(claimed, str) and _HEX64.fullmatch(claimed) else "?"
                raise LaunchRefusedError(
                    f"the export names the digest {shown}, the authority computed "
                    f"{computed.digest}: refused"
                )
            export_digest = computed.digest
            try:
                self._authority.ledger.retain(own.spec.run_id, export_digest)
            except trust.TrustError as exc:
                raise LaunchRefusedError(f"the export digest is already retained: {exc}") from exc
        except Exception as exc:
            self._note("retain_refused", reason=_reason(exc))
            raise
        self._retained.add(own.launch_id)
        self._record.append(
            _MINT,
            "retained",
            launch_id=own.launch_id,
            run_id=own.spec.run_id,
            export_digest=export_digest,
            export_files=computed.files,
            export_bytes=computed.size,
        )

    def record_preflight(self, launch: Launch, ledger: Mapping[str, Any]) -> None:
        """D121 (W62 D-13): the out-of-VM operator's preflight record of the
        launch's run, kept once by the authority (never in the export) and
        handed to the replay as its own input when the run is verified."""
        try:
            own = self._own(launch)
            try:
                fingerprint = self._authority.preflight.record(own.spec.run_id, ledger)
            except trust.TrustError as exc:
                raise LaunchRefusedError(f"the preflight record is refused: {exc}") from exc
        except Exception as exc:
            self._note("preflight_refused", reason=_reason(exc))
            raise
        self._record.append(
            _MINT,
            "preflight_recorded",
            launch_id=own.launch_id,
            run_id=own.spec.run_id,
            preflight_sha256=fingerprint,
        )

    def verify(self, launch: Launch, export_dir: Path) -> trust.VerifiedRun:
        """The authority's verified bundle of the launch's run (L6)."""
        try:
            own = self._own(launch)
            bundle = self._authority.verify_run(
                own.grant, run_id=own.spec.run_id, input_root=own.input_root,
                export_dir=Path(export_dir),
            )  # fmt: skip
        except Exception as exc:
            self._note("verify_refused", reason=_reason(exc))
            raise
        # D124 (W-C3b, W62 4.2 item 2): the bundle BODY's digest too, so that
        # the owner outside the VM rebuilds the MAC from the body it is given
        self._record.append(
            _MINT, "verified", launch_id=own.launch_id, run_id=own.spec.run_id,
            export_digest=bundle.export_digest, bundle_mac=bundle.mac,
            bundle_body_sha256=hashlib.sha256(bundle.body()).hexdigest(),
        )  # fmt: skip
        return bundle

    def confirm_journal_head(self, launch: Launch, *, journal: str, tenant: str) -> tuple[int, str]:
        """D116 (W3): when the run has ended (P1 and P2 stopped, before C6),
        the authority reads the P1 journal head ITSELF and records it, bound to
        the launch id (``p1_journal_head``). C6's expected head comes only from
        this row: the DS never sees the P1 journal, and a head written by P1 or
        P2 would be the judged side declaring its own result.

        D118 addendum: one confirmation per launch (a second one, of any
        journal, is refused); the head is computed by the authority from its
        own WAL-free image, which it keeps (``journal_head_image``); the row
        binds ``HEAD_FIELDS`` under the head key (``head_mac``).

        D118 (Q02-F3): the authority checks that the launch's P1 and P2 units
        have stopped (``inactive`` or ``failed``) and writes their states in
        the row; the journal is taken from its own layout
        (``<p1_root>/<launch id>/<journal>``, no path from the caller), every
        step opened without following a link."""
        try:
            own = self._own(launch)
            name: object = journal
            if not (isinstance(name, str) and _NAME.fullmatch(name)):
                raise LaunchRefusedError("the journal name is not a plain name")
            given: object = tenant
            if type(given) is not str:
                raise LaunchRefusedError("the tenant is not a str")
            if own.launch_id in self._heads:  # D118 addendum: one per launch
                raise LaunchRefusedError("the head of the launch is already confirmed")
            p1_state, p2_state = self._stopped(own.launch_id)
            if self._p1_root is None:
                raise LaunchRefusedError("the launcher has no layout of the P1 homes")
            try:
                head = _read_journal_head(self._p1_root, own.launch_id, journal, tenant)
            except LaunchRefusedError:
                raise
            except Exception as exc:  # L9: refused as the launcher's own refusal
                raise LaunchRefusedError(
                    f"the P1 journal head cannot be read: {type(exc).__name__}: {exc}"
                ) from exc
        except BaseException as exc:
            op = "head_refused" if isinstance(exc, Exception) else "interrupted"
            self._note(op, reason=_reason(exc))
            raise
        fields: dict[str, Any] = {
            "launch_id": own.launch_id, "journal": journal,
            "image_sha256": hashlib.sha256(head.image).hexdigest(),
            "image_bytes": len(head.image), "tenant": tenant, "owner_epoch": head.owner_epoch,
            "tenant_seq": head.tenant_seq, "head_hash": head.head_hash,
        }  # fmt: skip
        self._heads[own.launch_id] = (journal, head.image)
        self._record.append(
            _MINT, JOURNAL_HEAD_OP, **fields, head_mac=journal_head_mac(self._head_key, fields),
            p1_state=p1_state, p2_state=p2_state,
        )  # fmt: skip
        return head.tenant_seq, head.head_hash

    def _stopped(self, launch_id: str) -> tuple[str, str]:
        """D118 (Q02-F3): the states of the launch's P1 and P2 units, both
        stopped; otherwise refused (closed side: no probe, a probe that fails,
        or a state that is not a stopped one)."""
        probe = self._run_units
        if probe is None:
            raise LaunchRefusedError("no probe of the run's units: P1 and P2 not shown stopped")
        try:
            got = dict(probe(launch_id))
        except Exception as exc:
            raise LaunchRefusedError(
                f"the run's units cannot be read ({type(exc).__name__}): "
                "P1 and P2 not shown stopped"
            ) from exc
        states = (got.get("p1"), got.get("p2"))
        if not all(type(s) is str and s in _STOPPED for s in states):
            raise LaunchRefusedError(f"P1 and P2 have not stopped: {states!r}"[:MAX_REASON])
        return str(states[0]), str(states[1])

    def close(self) -> None:
        """Ends the launcher: its anchor is no longer stood behind, its
        retained bundles are released, the record is sealed. Idempotent."""
        if self._closed:
            return
        self._closed = True
        try:
            self._authority.close()
        except Exception as exc:
            self._record.append(_MINT, "close", complete=False, reason=_reason(exc))
            raise
        self._record.append(_MINT, "close", complete=True)
