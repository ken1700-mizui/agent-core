"""D114 (W-C5, W49 4.1 L1-L11): the minimal trusted launcher -- SYNTHETIC scope.

The launcher (and the authority it holds) is the ONLY component that turns an
owner PERMIT into a launch of the execution subject, and the ONLY source of a
non-synthetic anchor (``LauncherAnchor``, L7). In its deployed form it runs in
the VM under its own UID (``e6-authority``), the harness under another
(``e6-harness``); guest root and kernel are TCB (OD-87-1, -2, -13). Here it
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
2. L2 -- a permit (exact type ``Permit``, MAC by the owner key over every
   field: anchor, launch id, issue time, expiry, V, E, the canonical RunSpec
   digest, the collector and its provenance, the closed input list with a
   digest and a bound per input) is verified before anything is used; a MAC
   that is not 64 lower-case hex digits is refused before the comparison.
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
    owner key (``OperationRecord``; ``verify_record`` for the owner, outside
    the VM); a closed record ends with ``close`` (truncation is detected).
    Neither the owner key nor its digest is recorded.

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
import stat
import threading
import time
import weakref
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any

from support import e6_evidence as e6
from support import e6_trust as trust
from support.e6_identity import IdentityError, TrustAnchor, verify_execution
from support.e6_observations import CollectorTrust, ObservationError, encode

E6_LAUNCHER_NOT_DEPLOYED = (
    "E6_LAUNCHER_NOT_DEPLOYED: the trusted launcher does not run in its deployed "
    "separation (accounts e6-authority and e6-harness); its runs never qualify"
)
AUTHORITY_ACCOUNT = "e6-authority"
HARNESS_ACCOUNT = "e6-harness"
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
_HEX64 = re.compile(r"[0-9a-f]{64}")
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
_MINT = object()  # the launcher's own construction token (a contract in one process)
_ISSUED: weakref.WeakSet[LauncherAnchor] = weakref.WeakSet()


class LaunchRefusedError(Exception):
    """The launcher refuses: nothing was handed over."""


class RecordError(Exception):
    """The operation record is not a complete, authentic record."""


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
        self._key = key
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
        return Permit(**{**permit.__dict__, "mac": _permit_mac(self._key, permit)})

    def revoke(self, launch_id: str) -> None:
        self._revoked.add(launch_id)

    def is_revoked(self, launch_id: str) -> bool:
        return launch_id in self._revoked


# ---------------------------------------------------------------- the authority store (L1)


def deployment_matches(euid: int, harness_uid: int) -> bool:
    """The deployed separation: the launcher runs as the ``e6-authority``
    account (not root) and the harness is the ``e6-harness`` account."""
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


# ---------------------------------------------------------------- the record (L11)


class OperationRecord:
    """An append-only MAC chain of the launcher's operations under the owner
    key: entry ``seq`` binds the previous entry's MAC; ``close`` seals it."""

    def __init__(self, key: bytes) -> None:
        self._key = key
        self._lines: list[bytes] = []
        self._prev = ""
        self._sealed = False
        self._lock = threading.Lock()

    @property
    def sealed(self) -> bool:
        return self._sealed

    def append(self, op: str, **fields: str | int | bool) -> None:
        with self._lock:
            if self._sealed:
                raise RecordError("the record is sealed")
            if len(self._lines) >= MAX_RECORD_ENTRIES:
                raise RecordError("the record is full")
            entry: dict[str, str | int | bool] = {
                **fields, "seq": len(self._lines), "op": op, "prev": self._prev,
            }  # fmt: skip
            mac = hmac.new(self._key, _RECORD_DOMAIN + encode(entry), hashlib.sha256).hexdigest()
            line = json.dumps({**entry, "mac": mac}, sort_keys=True, separators=(",", ":"))
            self._lines.append(line.encode("ascii") + b"\n")
            self._prev = mac
            if op == "close":
                self._sealed = True

    def export(self) -> bytes:
        with self._lock:
            return b"".join(self._lines)


def verify_record(data: bytes, key: bytes, *, sealed: bool = True) -> tuple[dict[str, Any], ...]:
    """The owner's check of an exported record (outside the VM): every entry
    authentic, in order, chained; with ``sealed``, ending with ``close``."""
    if type(data) is not bytes or (data and not data.endswith(b"\n")):
        raise RecordError("the record is not a sequence of lines")
    entries: list[dict[str, Any]] = []
    prev = ""
    for seq, raw in enumerate(data.splitlines()):
        try:
            obj = json.loads(raw.decode("ascii"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise RecordError(f"entry {seq} is not an ASCII JSON line") from exc
        if not isinstance(obj, dict):
            raise RecordError(f"entry {seq} is not an object")
        mac = obj.pop("mac", None)
        if not (isinstance(mac, str) and _HEX64.fullmatch(mac)):
            raise RecordError(f"entry {seq} has no well-formed MAC")
        if obj.get("seq") != seq or obj.get("prev") != prev:
            raise RecordError(f"entry {seq} is out of order or not chained")
        try:
            body = encode(obj)
        except ObservationError as exc:
            raise RecordError(f"entry {seq} cannot be encoded: {exc}") from exc
        expected = hmac.new(key, _RECORD_DOMAIN + body, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(mac, expected):
            raise RecordError(f"entry {seq} is not authentic")
        if entries and entries[-1]["op"] == "close":
            raise RecordError("an entry follows the close")
        entries.append(obj)
        prev = mac
    if sealed and (not entries or entries[-1]["op"] != "close"):
        raise RecordError("the record is not closed (truncated or still open)")
    return tuple(entries)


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
        self._record = OperationRecord(key)
        self._anchor = LauncherAnchor(_MINT, anchor_id, key, self)
        _ISSUED.add(self._anchor)
        self._authority = trust.SyntheticLauncher(
            self._anchor, record_key=record_key, evidence_root=evidence_root
        )
        self._record.append(
            "open", anchor_id=anchor_id, euid=os.geteuid(), harness_uid=harness_uid,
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
    ) -> TrustedLauncher:
        given: object = anchor_id
        if not (isinstance(given, str) and _ID.fullmatch(given)):
            raise LaunchRefusedError("the anchor id is malformed")
        key = read_authority_key(Path(key_path), harness_uid)
        return cls(
            _MINT, key, anchor_id=anchor_id, harness_uid=harness_uid,
            deployed=deployment_matches(os.geteuid(), harness_uid), identity=identity,
            is_revoked=is_revoked, clock_ns=clock_ns, record_key=record_key,
            evidence_root=evidence_root,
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
    def record(self) -> OperationRecord:
        return self._record

    # ------------------------------------------------------------ admission

    def _authenticate(self, permit: object) -> Permit:
        if permit is None:
            raise LaunchRefusedError("E6_NO_PERMIT: no owner permit")
        if type(permit) is not Permit:
            raise LaunchRefusedError("not a permit")
        mac: object = permit.mac
        try:
            expected = _permit_mac(self._anchor.key, permit)
        except (ObservationError, TypeError, ValueError, AttributeError) as exc:
            raise LaunchRefusedError(f"the permit is not the owner's ({exc})") from exc
        if not (
            permit.anchor_id == self._anchor.anchor_id
            and isinstance(mac, str)
            and _HEX64.fullmatch(mac)
            and hmac.compare_digest(mac, expected)
        ):
            raise LaunchRefusedError("the permit is not the owner's")
        return permit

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

    def _admit(self, permit: object) -> tuple[Permit, TrustAnchor]:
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
            self._record.append(op, **fields)

    def launch(self, permit: Permit | None, input_root: Path) -> Launch:
        try:
            checked, identity = self._admit(permit)
        except Exception as exc:
            self._note("refused", reason=_reason(exc))
            raise
        try:
            launch = self._prepare(checked, identity, Path(input_root))
        except Exception as exc:
            self._note("refused", launch_id=checked.launch_id, reason=_reason(exc))
            raise
        finally:
            self._active = None
        self._launches[launch.launch_id] = launch
        self._by_grant[launch.grant.mac] = launch
        self._record.append(
            "launched", launch_id=launch.launch_id, permit_mac=checked.mac,
            approval_commit=identity.approval_commit, execution_sha=identity.execution_sha,
            spec_digest=identity.spec_digest, collector_id=launch.collector.collector_id,
            collector_key_sha256=hashlib.sha256(launch.collector.key).hexdigest(),
            collector_session=launch.collector.session_id,
            provenance=launch.collector.provenance, not_after_ns=checked.not_after_ns,
        )  # fmt: skip
        return launch

    # ------------------------------------------------------------ after the run

    def _own(self, launch: object) -> Launch:
        if self._closed:
            raise LaunchRefusedError("the launcher is closed")
        if type(launch) is not Launch or self._launches.get(launch.launch_id) is not launch:
            raise LaunchRefusedError("not a launch of this launcher")
        return launch

    def retain_export(self, launch: Launch, export_digest: str) -> None:
        """L6: the export digest of the launch's run, retained once."""
        try:
            own = self._own(launch)
            given: object = export_digest
            if not (isinstance(given, str) and _HEX64.fullmatch(given)):
                raise LaunchRefusedError("the export digest is not a SHA-256")
            if own.launch_id in self._retained:
                raise LaunchRefusedError("the export digest of this launch is already retained")
            try:
                self._authority.ledger.retain(own.spec.run_id, export_digest)
            except trust.TrustError as exc:
                raise LaunchRefusedError(f"the export digest is already retained: {exc}") from exc
        except Exception as exc:
            self._note("retain_refused", reason=_reason(exc))
            raise
        self._retained.add(own.launch_id)
        self._record.append(
            "retained", launch_id=own.launch_id, run_id=own.spec.run_id, export_digest=export_digest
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
        self._record.append(
            "verified", launch_id=own.launch_id, run_id=own.spec.run_id,
            export_digest=bundle.export_digest, bundle_mac=bundle.mac,
        )  # fmt: skip
        return bundle

    def close(self) -> None:
        """Ends the launcher: its anchor is no longer stood behind, its
        retained bundles are released, the record is sealed. Idempotent."""
        if self._closed:
            return
        self._closed = True
        try:
            self._authority.close()
        except Exception as exc:
            self._record.append("close", complete=False, reason=_reason(exc))
            raise
        self._record.append("close", complete=True)
