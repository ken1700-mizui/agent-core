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
import importlib
import json
import os
import shutil
import stat
import weakref
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any

from agent_core_supervisor.record import lock_path as record_lock_path
from support.e6_cases import RunEvidence, _accept
from support.e6_evidence import FAIL, PASS, UNCONFIRMED, RunSpec, Verdict
from support.e6_identity import TrustAnchor
from support.e6_observations import CollectorTrust, ObservationError, digest, encode

E6_NO_TRUSTED_LAUNCHER = (
    "E6_NO_TRUSTED_LAUNCHER: no trusted launcher delivers an owner anchor; "
    "formal E-6 acceptance is unavailable"
)
_GRANT_DOMAIN = b"agent-core/e6-launch-grant/v2\n"
_BUNDLE_DOMAIN = b"agent-core/e6-verified-run/v1\n"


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
    # D72 (D71-08): the ONE collection session the authority approved
    collector_session: str = ""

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
                "collector_session": self.collector_session,
            }
        )


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# D76 (D75-C 05b): the granted input that IS the approved RunSpec; a grant
# carries exactly this input (no unrelated granted input)
RUNSPEC_INPUT = "runspec.json"
GRANTED_INPUTS = frozenset({RUNSPEC_INPUT})


def runspec_input(spec: RunSpec) -> bytes:
    """The approved RunSpec document as the authority grants it."""
    from support.e6_evidence import _thaw

    return json.dumps(_thaw(spec.source), sort_keys=True, separators=(",", ":")).encode()


# D83 (D82-02): the bounds of hashing and of the retained-evidence inventory
MAX_RETAINED_FILE = 256 << 20  # bytes per file (the replay's own copy bound)
MAX_RETAINED_ENTRIES = 4096  # files and directories under one retained bundle
MAX_GRANTED_INPUT = 16 << 20  # bytes of one granted input (D83-R1)


def sha256_file(path: Path) -> str:
    """The SHA-256 of a regular file; raises ``TrustError``.

    D83 (D82-02): bounded. The entry is examined without following a link
    and anything but a regular file (a FIFO, a socket, a device) is refused
    BEFORE it is opened; the open itself never follows a link and never
    blocks (``O_NONBLOCK``), so an entry swapped for a special file after
    the check is refused by the opened descriptor, never waited on. The one
    descriptor must be the examined object, is read within
    ``MAX_RETAINED_FILE`` bytes, and the file must not change while it is
    read. The descriptor is closed on every path."""
    try:
        seen = os.lstat(path)
    except OSError as exc:
        raise TrustError(f"{path.name} cannot be examined: {exc.strerror}") from exc
    if not (stat.S_ISREG(seen.st_mode) or stat.S_ISLNK(seen.st_mode)):
        raise TrustError(f"{path.name} is not a regular file")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, "O_CLOEXEC", 0)
    try:
        fd = os.open(path, flags)  # a link is refused here (ELOOP), as before
    except OSError as exc:
        raise TrustError(f"{path.name} cannot be opened safely: {exc.strerror}") from exc
    try:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode):
            raise TrustError(f"{path.name} is not a regular file")
        if (before.st_dev, before.st_ino) != (seen.st_dev, seen.st_ino):
            raise TrustError(f"{path.name} changed while it was examined")
        if before.st_size > MAX_RETAINED_FILE:
            raise TrustError(f"{path.name} is larger than its bound")
        h = hashlib.sha256()
        size = 0
        while chunk := os.read(fd, 1 << 16):
            size += len(chunk)
            if size > MAX_RETAINED_FILE:
                raise TrustError(f"{path.name} is larger than its bound")
            h.update(chunk)
        after = os.fstat(fd)
    finally:
        os.close(fd)
    if size != before.st_size or (after.st_size, after.st_mtime_ns) != (
        before.st_size,
        before.st_mtime_ns,
    ):
        raise TrustError(f"{path.name} changed while it was read")
    return h.hexdigest()


DIRECTORY = "directory"  # D85-A: a directory's inventory value (a file's is its SHA-256)


def _unlisted(exc: OSError) -> None:
    """D85-A: a directory that cannot be listed is never skipped silently."""
    raise TrustError(f"the retained evidence cannot be listed: {exc.strerror}") from exc


def _contents(root: Path) -> dict[str, str]:
    """Every entry under ``root`` with its type (relative path -> the
    SHA-256 of a regular file, or ``DIRECTORY``); a symlink or a special
    file is refused, a directory that cannot be listed is refused, and at
    most ``MAX_RETAINED_ENTRIES`` entries are examined (D83, D82-02; D85-A:
    directories are entries, so an added or removed empty directory changes
    the inventory)."""
    out: dict[str, str] = {}
    entries = 0
    for here, dirs, files in os.walk(root, onerror=_unlisted):
        entries += len(dirs) + len(files)
        if entries > MAX_RETAINED_ENTRIES:
            raise TrustError(f"the retained evidence has more than {MAX_RETAINED_ENTRIES} entries")
        for name in (*dirs, *files):
            if Path(here, name).is_symlink():
                raise TrustError(f"{name} is a symbolic link in the retained evidence")
        for name in dirs:
            out[Path(here, name).relative_to(root).as_posix()] = DIRECTORY
        for name in files:
            full = Path(here, name)
            out[full.relative_to(root).as_posix()] = sha256_file(full)
    return out


# D81 (D80-01): the retained-evidence protection model. Every retained file
# is IMMUTABLE evidence (owner-read only, 0400) except ONE: the verification
# lock of the main record, ``record_lock_path(evidence.record_path)`` (the
# supervisor's ``<record>.lock``). Verifying the record takes that lock, and
# the supervisor opens it read-write, so it is MUTABLE LOCK STATE: an empty
# regular file owned by the effective user with the supervisor's own mode
# 0600. It is created at retention when the replay did not create it, kept
# IN the content inventory and removed with the bundle.
#
# The inventory establishes CONTENT INTEGRITY, not FILE IDENTITY: content
# hashes do not establish inode or file identity.
#
# D83 (D82-01): the lock's IDENTITY from retention to verification. When it
# makes the bundle, the authority opens the lock object (read-only, never
# locking it), records its (device, inode) and KEEPS that descriptor open
# for the whole retention (``ExportLedger``). Device and inode alone prove
# nothing -- a freed inode number is reused at once -- but while the
# authority holds the object open its inode cannot be freed, so no other
# file can carry the same (device, inode): a path whose identity equals the
# held object's names that very object. Verification compares the path to
# the held object and refuses a different one, however equivalent its
# path, content, owner and mode. The hold ends with the bundle (release,
# close, or a failure while making it).
#
# This is retention-to-verification identity only. It does NOT establish
# that the object verified is the object ``_accept`` then opens to take the
# supervisor's lock: verification-to-use consistency is DR-1, unresolved.
# The supervisor's mutual exclusion itself (flock on the lock object) is
# unchanged; the authority's descriptor holds no flock.
EVIDENCE_MODE = 0o400
LOCK_MODE = 0o600


def verification_lock(evidence: RunEvidence) -> Path:
    """The one mutable file a retained bundle permits."""
    return record_lock_path(Path(evidence.record_path))


@dataclass(frozen=True)
class _HeldLock:
    """D83 (D82-01): the retained lock object the authority holds open
    (read-only, no flock) and its identity when the bundle was made."""

    fd: int
    dev: int
    ino: int


def _prepare_lock(lock: Path) -> _HeldLock:
    """Create the verification lock at retention when absent; refuse one
    that is not an empty regular file of the effective user. On success the
    descriptor stays OPEN: the caller holds the lock object for the
    retention (D83); on a refusal it is closed."""
    flags = os.O_RDONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK
    try:
        fd = os.open(lock, flags | getattr(os, "O_CLOEXEC", 0), LOCK_MODE)
    except OSError as exc:
        raise TrustError(f"the verification lock cannot be opened safely: {exc.strerror}") from exc
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise TrustError("the verification lock is not a regular file")
        if info.st_uid != os.geteuid():
            raise TrustError("the verification lock is not owned by the effective user")
        if info.st_size != 0:
            raise TrustError("the verification lock is not empty")
        os.fchmod(fd, LOCK_MODE)
        named = os.lstat(lock)
        if (named.st_dev, named.st_ino) != (info.st_dev, info.st_ino):
            raise TrustError("the verification lock changed while it was opened")
    except BaseException:
        os.close(fd)
        raise
    return _HeldLock(fd, info.st_dev, info.st_ino)


def _close_held(locks: dict[str, _HeldLock]) -> None:
    """End every hold; every descriptor is closed, and the first failure
    is raised after all of them (with the others as notes)."""
    failure: OSError | None = None
    for where in sorted(locks):
        held = locks.pop(where)
        try:
            os.close(held.fd)
        except OSError as exc:
            if failure is None:
                failure = exc
            else:
                failure.add_note(f"closing the held lock of {where} also failed: {exc}")
    if failure is not None:
        raise failure


def _protection_problem(work: Path, lock: Path) -> str:
    """Why the retained files are not protected as retained ("" when they
    are): each is the effective user's; the lock is exactly 0600 and every
    other file exactly 0400."""
    euid = os.geteuid()
    for here, _, files in os.walk(work):
        for name in files:
            path = Path(here, name)
            rel = path.relative_to(work).as_posix()
            try:
                info = path.lstat()
            except OSError as exc:
                return f"{rel} cannot be examined: {exc.strerror}"
            if info.st_uid != euid:
                return f"{rel} is not owned by the effective user"
            want = LOCK_MODE if path == lock else EVIDENCE_MODE
            if stat.S_IMODE(info.st_mode) != want:
                return f"{rel} has permission {stat.S_IMODE(info.st_mode):o}, not {want:o}"
    return ""


class SyntheticLauncher:
    """The authority side of the fixture: it alone holds the anchor.

    D76 (D75-C 05a, D75C-02): it also OWNS what verification relies on --
    the export ledger (``ledger``), the record key, the collector trust it
    granted (kept per grant, never handed in again) and the replay
    implementation (fixed when it is made) -- and the directory where the
    evidence it verified is RETAINED for the lifetime of each bundle
    (``evidence_root``; at most ``max_retained`` bundles, released
    explicitly with ``release`` or all with ``close``)."""

    def __init__(
        self,
        anchor: OwnerAnchor,
        *,
        record_key: bytes | None = None,
        evidence_root: Path | None = None,
        max_retained: int = 4,
    ) -> None:
        self._anchor = anchor
        self._record_key = record_key
        self._root = evidence_root
        self._max = max_retained
        self._ledger = ExportLedger()
        self._granted: dict[str, CollectorTrust] = {}  # grant MAC -> its collector
        self._replay_module = REPLAY_MODULE
        self._live: set[str] = set()  # retained evidence directories
        self._made = 0

    @property
    def ledger(self) -> ExportLedger:
        """The authority's own record of export digests."""
        return self._ledger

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
            collector.session_id,
        )
        mac = hmac.new(self._anchor.key, _GRANT_DOMAIN + unsigned.body(), "sha256").hexdigest()
        self._granted[mac] = collector
        return LaunchGrant(**{**unsigned.__dict__, "mac": mac})

    def verify_run(
        self,
        grant: LaunchGrant,
        *,
        run_id: str,
        input_root: Path,
        export_dir: Path,
    ) -> VerifiedRun:
        """D72 (D71-08), D74 (D73-05), D76 (D75C-02, D75-C 05): the
        authority's ONE verified bundle of a run, made from what the
        authority ITSELF verified and holds:

        - its own grant, and the collector (key, provenance, session) IT
          granted with it;
        - the granted RunSpec input READ by the authority from
          ``input_root`` (``read_verified``) and confirmed to BE the
          approved spec (its digest, its code, its run); no other input;
        - the export digest IT retained for ``run_id`` (its ledger), its
          record key and its FIXED replay implementation, run on the export
          at ``export_dir`` into a directory the authority owns;
        - the reconstructed evidence of THAT spec and run, of the granted
          session, bound by its canonical digest and by the CONTENT of
          every retained file (record, snapshots), kept for the bundle's
          lifetime.

        Nothing is accepted from a caller beyond the grant, the run, the
        input directory and the export. Raises ``TrustError``; nothing
        partial is returned or kept. The anchor is SYNTHETIC."""
        verify_grant(grant, self._anchor)
        collector = self._granted.get(grant.mac)
        if collector is None:
            raise TrustError("the collector is not the granted one")
        if (grant.collector_id, grant.collector_key_sha256, grant.provenance) != (
            collector.collector_id,
            _sha(collector.key),
            collector.provenance,
        ) or grant.collector_session != collector.session_id:
            raise TrustError("the collector is not the granted one")
        if set(grant.inputs) != GRANTED_INPUTS:
            raise TrustError(f"the grant does not carry exactly the RunSpec input {RUNSPEC_INPUT}")
        verified: dict[str, str] = {}
        spec_bytes = read_verified(input_root, RUNSPEC_INPUT, grant)
        verified[RUNSPEC_INPUT] = _sha(spec_bytes)
        _approved_spec(spec_bytes, grant, run_id)
        retained = self._ledger.retained(run_id)
        if retained is None:
            raise TrustError("the authority retained no export digest for this run")
        if self._record_key is None or self._root is None:
            raise TrustError("the authority holds no record key or evidence store")
        replay_export = _replay_implementation(self._replay_module)
        if len(self._live) >= self._max:
            raise TrustError(f"the authority retains {self._max} bundles: release one first")
        self._made += 1
        work = self._root / f"{self._made:06d}-{hashlib.sha256(run_id.encode()).hexdigest()[:16]}"
        work.mkdir(mode=0o700)
        self._live.add(str(work))
        try:
            return self._bundle(grant, collector, run_id, retained, verified, work, replay_export,
                                export_dir)  # fmt: skip
        except BaseException:
            self._discard(work)
            raise

    def _bundle(
        self,
        grant: LaunchGrant,
        collector: CollectorTrust,
        run_id: str,
        retained: str,
        verified: dict[str, str],
        work: Path,
        replay_export: Callable[..., Any],
        export_dir: Path,
    ) -> VerifiedRun:
        replay = replay_export(
            export_dir,
            approved_spec_digest=grant.spec_digest,
            execution_sha=grant.execution_sha,
            approval_commit=grant.approval_commit,
            expected_digest=retained,
            key=self._record_key,
            trust=collector,
            workdir=work,
        )
        a = replay.assessment
        if not (a.integrity and a.completeness and a.authenticity):
            raise TrustError("the export is not the retained, intact and complete one")
        evidence = getattr(replay, "evidence", None)
        if replay.verdict is None or evidence is None:
            raise TrustError("the independent replay did not reconstruct the run")
        sessions = {getattr(o, "session_id", None) for o in evidence.observations}
        if sessions != {grant.collector_session}:
            raise TrustError("the evidence is not of the granted collection session")
        of = {(getattr(o, "spec_digest", None), getattr(o, "run_id", None))
              for o in evidence.observations}  # fmt: skip
        if of != {(grant.spec_digest, run_id)}:
            raise TrustError("the evidence is not of the approved spec and run")
        _inside(evidence, work)
        lock = verification_lock(evidence)
        # D81: the one mutable file (see EVIDENCE_MODE); D83: held from here
        # until the bundle ends (a later failure ends it in ``_discard``)
        self._ledger._hold(str(work), _prepare_lock(lock))
        for here, _, files in os.walk(work):
            for name in files:
                path = Path(here, name)
                if path.is_symlink():
                    raise TrustError(f"{name} is a symbolic link in the retained evidence")
                if path != lock:
                    os.chmod(path, EVIDENCE_MODE)  # owner-read only: never written again
        content = _contents(work)
        try:
            bound = digest(evidence)
        except ObservationError as exc:
            raise TrustError(f"the evidence cannot be bound: {exc}") from exc
        fields_ = (grant, run_id, retained, bound, evidence, replay.verdict)
        extra: dict[str, Any] = {
            "inputs": MappingProxyType(verified),
            "evidence_dir": str(work),
            "retained": MappingProxyType(content),
        }
        unsigned = VerifiedRun(*fields_, **extra)
        mac = hmac.new(self._anchor.key, _BUNDLE_DOMAIN + unsigned.body(), "sha256").hexdigest()
        return VerifiedRun(*fields_, **extra, mac=mac)

    def release(self, bundle: VerifiedRun) -> bool:
        """End a bundle's lifetime: its retained evidence is removed (a
        later acceptance of it fails). False when it was not retained."""
        where = bundle.evidence_dir
        if where not in self._live:
            return False
        self._discard(Path(where))
        return True

    def close(self) -> None:
        """Release every retained bundle."""
        for where in sorted(self._live):
            self._discard(Path(where))

    def _discard(self, work: Path) -> None:
        self._live.discard(str(work))
        try:
            self._ledger._end(str(work))  # D83: the hold ends with the bundle
        finally:
            if work.exists():
                shutil.rmtree(work)


def _approved_spec(data: bytes, grant: LaunchGrant, run_id: str) -> None:
    """D76 (D75-C 05b): the granted RunSpec input is the APPROVED spec of
    this grant (its canonical digest), for the granted code and this run."""
    from support.e6_evidence import BoundsError, load_run_spec

    try:
        doc = json.loads(data)
        spec = load_run_spec(
            doc, execution_sha=grant.execution_sha, approved=frozenset({grant.spec_digest})
        )
    except (ValueError, TypeError, KeyError, RecursionError, BoundsError) as exc:
        raise TrustError(f"the granted RunSpec is not the approved spec: {exc}") from exc
    if spec.run_id != run_id:
        raise TrustError("the granted RunSpec is of another run")


def _inside(evidence: RunEvidence, work: Path) -> None:
    """The evidence reads only what the authority retained."""
    paths = [evidence.record_path, *(getattr(s, "path", None) for s in evidence.p1_snapshots)]
    for path in paths:
        if not isinstance(path, Path) or work not in path.parents:
            raise TrustError("the evidence is not the evidence the authority retained")


# D74 (D73-05): the ONE independent replay implementation the authority runs
# (with the export code, on the B side); resolved when a bundle is made, so
# the shared module has no import cycle and a branch without it refuses
REPLAY_MODULE = "support.e6_replay"


def _replay_implementation(name: str) -> Callable[..., Any]:
    try:
        module = importlib.import_module(name)
    except ModuleNotFoundError as exc:
        raise TrustError(
            "no independent replay implementation: a verified bundle is refused"
        ) from exc
    found: Any = getattr(module, "replay_export", None)
    if not callable(found):
        raise TrustError("no independent replay implementation: a verified bundle is refused")
    return found  # type: ignore[no-any-return]


@dataclass(frozen=True)
class VerifiedRun:
    """D72 (D71-08): what formal acceptance evaluates -- the ORIGINAL
    evidence the independent replay reconstructed from the export the
    authority retained, bound under the owner anchor to the verified grant
    (anchor, E, V, spec digest, collector, session, inputs), the export
    digest and the complete replay verdict. Only the authority holding the
    anchor can make one that verifies; a caller-built object does not (its
    MAC fails). The anchor here is SYNTHETIC: this shows the contract, not
    authority or provenance."""

    grant: LaunchGrant
    run_id: str
    export_digest: str
    evidence_digest: str
    evidence: RunEvidence = field(compare=False)
    replay: Verdict = field(compare=False)
    # D74 (D73-05): the inputs the authority READ and verified (name -> SHA-256)
    inputs: Mapping[str, str] = field(default_factory=dict)
    mac: str = ""
    # D76 (D75C-02): where the authority retains the verified evidence for
    # the bundle's lifetime, and the CONTENT of every retained file
    evidence_dir: str = ""
    retained: Mapping[str, str] = field(default_factory=dict)

    def body(self) -> bytes:
        return encode(
            {
                "grant": self.grant.body().decode(),
                "grant_mac": self.grant.mac,
                "run_id": self.run_id,
                "inputs": dict(self.inputs),
                "export_digest": self.export_digest,
                "evidence_digest": self.evidence_digest,
                "replay": [self.replay.result, list(self.replay.reasons)],
                "evidence_dir": self.evidence_dir,
                "retained": dict(self.retained),
            }
        )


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
    those same bytes are returned (no second open, no time-of-check gap).
    D83-R1: the open never blocks (a FIFO or other special file is refused
    by the opened descriptor, never waited on) and at most
    ``MAX_GRANTED_INPUT`` bytes are read."""
    want = grant.inputs.get(name)
    if want is None:
        raise TrustError(f"{name} is not a granted input")
    if "/" in name or name in ("", ".", ".."):
        raise TrustError(f"{name} is not a plain input name")
    try:
        fd = os.open(
            root / name,
            os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, "O_CLOEXEC", 0),
        )
    except OSError as exc:
        raise TrustError(f"{name} cannot be opened safely: {exc.strerror}") from exc
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise TrustError(f"{name} is not a regular file")
        if st.st_mode & 0o222:
            raise TrustError(f"{name} is writable: not a read-only input")
        chunks: list[bytes] = []
        size = 0
        while True:
            chunk = os.read(fd, 1 << 16)
            if not chunk:
                break
            size += len(chunk)
            if size > MAX_GRANTED_INPUT:
                raise TrustError(f"{name} is larger than its bound")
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
    export, never written by the subject) and, D83 (D82-01), of the lock
    object it holds for each retained bundle (evidence directory -> held
    lock). The holds are ended by the launcher (``release``/``close``), and
    at the latest when the ledger itself is collected."""

    _digests: dict[str, str] = field(default_factory=dict)
    _locks: dict[str, _HeldLock] = field(default_factory=dict, repr=False, compare=False)

    def __post_init__(self) -> None:
        weakref.finalize(self, _close_held, self._locks)

    def retained_lock(self, where: str) -> tuple[int, int] | None:
        """The (device, inode) of the lock object held for ``where``."""
        held = self._locks.get(where)
        return None if held is None else (held.dev, held.ino)

    def _hold(self, where: str, held: _HeldLock) -> None:
        if where in self._locks:
            os.close(held.fd)
            raise TrustError(f"a lock object is already held for {where}")
        self._locks[where] = held

    def _end(self, where: str) -> None:
        held = self._locks.pop(where, None)
        if held is not None:
            os.close(held.fd)

    def _identity_problem(self, where: str, lock: Path) -> str:
        """Why ``lock`` is not the lock object held for ``where`` ("" when
        it is): retention-to-verification identity, not DR-1."""
        held = self._locks.get(where)
        if held is None:
            return "the verification lock is not retained by the authority"
        try:
            kept = os.fstat(held.fd)
            named = os.lstat(lock)
        except OSError as exc:
            return f"the verification lock cannot be examined: {exc.strerror}"
        if (kept.st_dev, kept.st_ino) != (held.dev, held.ino):
            return "the held lock object is not the one retained"
        if (named.st_dev, named.st_ino) != (held.dev, held.ino):
            return "the verification lock is not the retained lock object"
        return ""

    def retain(self, run_id: str, export_digest: str) -> None:
        if run_id in self._digests:
            raise TrustError(f"an export digest of {run_id} is already retained")
        self._digests[run_id] = export_digest

    def check(self, run_id: str, export_digest: str) -> bool:
        kept = self._digests.get(run_id)
        return kept is not None and hmac.compare_digest(kept, export_digest)

    def retained(self, run_id: str) -> str | None:
        return self._digests.get(run_id)


def formal_acceptance(
    spec: RunSpec,
    bundle: VerifiedRun,
    *,
    anchor: OwnerAnchor,
    collector: CollectorTrust,
    ledger: ExportLedger,
) -> Verdict:
    """D69-10, D72 (D71-08): formal E-6 acceptance evaluates ONE verified
    bundle: a grant authenticated by the owner anchor for exactly this
    approved spec and code, the bundle authenticated by the same anchor, its
    evidence the one it binds (re-digested), the export digest the
    authority retained for this run, the granted collector (key,
    provenance, session), a COMPLETE replay verdict, the current population
    and run bounds -- and an anchor that is not synthetic, which does not
    exist (``E6_NO_TRUSTED_LAUNCHER``). A RunEvidence handed in beside an
    approved digest string is not accepted: there is no such parameter."""
    values: dict[str, Any] = {"mode": "formal", "qualifying": False}
    given: object = bundle  # a caller may hand anything; only a bundle is evaluated
    if not isinstance(given, VerifiedRun):
        return Verdict(FAIL, ("not a verified run bundle",), values)
    grant = bundle.grant
    try:
        verify_grant(grant, anchor)
    except TrustError as exc:
        return Verdict(FAIL, (str(exc),), values)
    expected = hmac.new(anchor.key, _BUNDLE_DOMAIN + bundle.body(), "sha256").hexdigest()
    mac: object = bundle.mac
    if not (isinstance(mac, str) and hmac.compare_digest(mac, expected)):
        return Verdict(FAIL, ("the bundle is not authenticated by the anchor",), values)
    try:
        if digest(bundle.evidence) != bundle.evidence_digest:
            return Verdict(FAIL, ("the evidence is not the bundle's evidence",), values)
    except ObservationError as exc:
        return Verdict(FAIL, (f"the evidence cannot be bound: {exc}",), values)
    if grant.spec_digest != spec.digest or bundle.run_id != spec.run_id:
        return Verdict(FAIL, ("the grant is for another specification",), values)
    if grant.execution_sha != spec.execution_sha:
        return Verdict(FAIL, ("the grant is for other code",), values)
    if (
        grant.collector_id,
        grant.collector_key_sha256,
        grant.provenance,
        grant.collector_session,
    ) != (
        collector.collector_id,
        _sha(collector.key),
        collector.provenance,
        collector.session_id,
    ):
        return Verdict(FAIL, ("the collector is not the granted one",), values)
    if dict(bundle.inputs) != dict(grant.inputs):
        return Verdict(FAIL, ("the bundle's verified inputs are not the granted ones",), values)
    if spec.population is None or spec.run_bounds is None:
        return Verdict(FAIL, ("a legacy specification is never formally accepted",), values)
    if not ledger.check(spec.run_id, bundle.export_digest):
        return Verdict(UNCONFIRMED, ("the export digest is not the retained one",), values)
    if bundle.replay.result != PASS:
        return Verdict(
            UNCONFIRMED, ("the independent replay is not complete", *bundle.replay.reasons), values
        )
    # D76 (D75C-02): the evidence used is the evidence verified -- still
    # retained, unchanged in content, and the only thing it reads
    problem = _retained_problem(bundle, ledger)
    if problem:
        return Verdict(FAIL, (f"the retained evidence: {problem}",), values)
    verdict = _accept(spec, bundle.evidence, collector, formal=True)
    if verdict.result != PASS:
        return Verdict(verdict.result, verdict.reasons, values)
    if collector.provenance != "real":
        return Verdict(UNCONFIRMED, ("synthetic provenance never qualifies",), values)
    if anchor.synthetic:  # always, today
        return Verdict(UNCONFIRMED, (E6_NO_TRUSTED_LAUNCHER,), values)
    return Verdict(PASS, (), {**values, "qualifying": True})  # pragma: no cover


def _retained_problem(bundle: VerifiedRun, ledger: ExportLedger) -> str:
    """Why the bundle's retained evidence cannot be used ("" when it can)."""
    where: object = bundle.evidence_dir
    if not (isinstance(where, str) and where and bundle.retained):
        return "the bundle retains no evidence"
    work = Path(where)
    if work.is_symlink() or not work.is_dir():
        return "unavailable (released or removed)"
    try:
        _inside(bundle.evidence, work)
        content = _contents(work)
    except TrustError as exc:
        return str(exc)
    if content != dict(bundle.retained):
        return "its content is not the verified content"
    lock = verification_lock(bundle.evidence)
    # D83 (D82-01): content and protection, then the lock OBJECT's identity
    return _protection_problem(work, lock) or ledger._identity_problem(str(work), lock)
