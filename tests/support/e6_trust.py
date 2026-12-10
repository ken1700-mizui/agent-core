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
- D121 (W62 D-13): the out-of-VM operator's preflight record (W53,
  ``RunEvidence.preflight_ledger``) is kept by the authority
  (``PreflightRecords``) and handed to the replay as its own input; the
  export carries only its fingerprint;
- subject and authority are separate objects: the subject is handed only a
  collector and verified inputs; acceptance is handed the grant, the anchor
  and the ledger by the authority.

No real anchor delivery exists: an ``OwnerAnchor`` can only be SYNTHETIC
(constructing a real one fails with ``E6_NO_TRUSTED_LAUNCHER``). D114 (W-C5):
the only non-synthetic anchor is the ``LauncherAnchor`` the trusted launcher
(``support.e6_launcher``) issues; ``formal_acceptance`` checks the anchor by
its exact type (T17-F4) and qualifies a launcher's run only in the
launcher's deployed separation (stage 3), which does not exist here.
"""

from __future__ import annotations

import hashlib
import hmac
import importlib
import json
import os
import re
import shutil
import stat
import threading
import weakref
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, cast

from agent_core_supervisor.record import lock_path as record_lock_path
from support.e6_cases import DiagnosticSource, RunEvidence
from support.e6_evidence import FAIL, PASS, UNCONFIRMED, RunSpec, Verdict
from support.e6_identity import TrustAnchor
from support.e6_observations import CollectorTrust, ObservationError, digest, encode

if TYPE_CHECKING:
    from support.e6_launcher import LauncherAnchor

E6_NO_TRUSTED_LAUNCHER = (
    "E6_NO_TRUSTED_LAUNCHER: no trusted launcher delivers an owner anchor; "
    "formal E-6 acceptance is unavailable"
)
# D114 (T17-F4): the prefix of every refusal of an anchor by its TYPE -- an
# imitation, a subclass, a changed synthetic flag, an anchor the trusted
# launcher (``support.e6_launcher``) did not issue or no longer stands behind
E6_ANCHOR_REFUSED = "E6_ANCHOR_REFUSED"
_MAC_FORM = re.compile(r"[0-9a-f]{64}")  # D114: as D112/D113, before compare_digest
_GRANT_DOMAIN = b"agent-core/e6-launch-grant/v2\n"
_BUNDLE_DOMAIN = b"agent-core/e6-verified-run/v2\n"  # D123 (W62 3.2): launch, sizes


class TrustError(Exception):
    """A grant, an input or a digest that cannot be trusted."""


class BundleInUseError(TrustError):
    """D87-A: a bundle cannot be released while it is being verified (its
    verification lease is held). Nothing of the bundle was changed."""


class DisposalInProgressError(TrustError):
    """D89-A (D88): another caller owns the disposal of this bundle and is
    disposing of it. This call changed nothing."""


class DisposalError(TrustError):
    """D89-A: a disposal this call owned did not complete (a retained
    descriptor did not close, or the evidence directory was not removed).
    Every other step was done; the holds are gone, so the bundle is never
    accepted again, and a later ``release``/``close`` retries a removal."""


_DISPOSING = "disposing"  # D89-A: an owner is disposing of the bundle
_DISPOSAL_FAILED = "failed"  # D89-A: its directory remains; a later disposal retries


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


_FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, "O_CLOEXEC", 0)
_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
_NEW_FLAGS = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)


def _open_regular(
    name: str, seen: os.stat_result, dir_fd: int | None, target: str | None = None
) -> tuple[int, os.stat_result]:
    """D83 (D82-02): open an entry examined as ``seen`` (``lstat``) without
    following a link and without blocking; anything but a regular file is
    refused, BEFORE it is opened when the examination already shows it, by
    the opened descriptor otherwise. The descriptor must be the examined
    object. ``target`` (default ``name``) is what is opened, relative to
    ``dir_fd``; refusals name ``name``. Returns the open descriptor (the
    caller closes it) and its ``fstat``."""
    if not (stat.S_ISREG(seen.st_mode) or stat.S_ISLNK(seen.st_mode)):
        raise TrustError(f"{name} is not a regular file")
    try:
        fd = os.open(name if target is None else target, _FILE_FLAGS, dir_fd=dir_fd)  # no link
    except OSError as exc:
        raise TrustError(f"{name} cannot be opened safely: {exc.strerror}") from exc
    try:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode):
            raise TrustError(f"{name} is not a regular file")
        if (before.st_dev, before.st_ino) != (seen.st_dev, seen.st_ino):
            raise TrustError(f"{name} changed while it was examined")
    except BaseException:
        os.close(fd)
        raise
    return fd, before


def _hash_fd(fd: int, before: os.stat_result, name: str, sink: int | None = None) -> str:
    """The SHA-256 of the open regular file ``fd``, read within
    ``MAX_RETAINED_FILE`` bytes; it must not change while it is read.
    D85-B: with ``sink``, the SAME bytes that are hashed are written there
    (the copy is made from what is verified, never read again)."""
    if before.st_size > MAX_RETAINED_FILE:
        raise TrustError(f"{name} is larger than its bound")
    h = hashlib.sha256()
    size = 0
    while chunk := os.read(fd, 1 << 16):
        size += len(chunk)
        if size > MAX_RETAINED_FILE:
            raise TrustError(f"{name} is larger than its bound")
        h.update(chunk)
        if sink is not None:
            view = memoryview(chunk)
            while view:
                view = view[os.write(sink, view) :]
    after = os.fstat(fd)
    if size != before.st_size or (after.st_size, after.st_mtime_ns) != (
        before.st_size,
        before.st_mtime_ns,
    ):
        raise TrustError(f"{name} changed while it was read")
    return h.hexdigest()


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
    fd, before = _open_regular(path.name, seen, None, str(path))
    try:
        try:
            return _hash_fd(fd, before, path.name)
        except OSError as exc:
            raise TrustError(f"{path.name} cannot be read: {exc.strerror}") from exc
    finally:
        os.close(fd)


DIRECTORY = "directory"  # D85-A: a directory's inventory value (a file's is its SHA-256)


MAX_RETAINED_DEPTH = 32  # D85-B: directory nesting below one retained bundle


def _unlisted(exc: OSError) -> None:
    """D85-A: a directory that cannot be listed is never skipped silently."""
    raise TrustError(f"the retained evidence cannot be listed: {exc.strerror}") from exc


@dataclass
class _Pass:
    """One pass over a retained tree (D85-A/B): the inventory, and the first
    protection and lock-identity problems found on the way."""

    content: dict[str, str] = field(default_factory=dict)
    protection: str = ""
    identity: str = ""
    entries: int = 0


def _walk(
    top: int,
    *,
    sink: int | None = None,
    lock_rel: str = "",
    held: _HeldLock | None = None,
) -> _Pass:
    """Every entry below the OPEN directory ``top``, through descriptors
    only (no path is reopened): a regular file by its SHA-256, a directory
    as ``DIRECTORY``; a symlink, a special file, an unlistable directory,
    more than ``MAX_RETAINED_ENTRIES`` entries or ``MAX_RETAINED_DEPTH``
    levels are refused (``TrustError``). D85-B: with ``sink`` (an open
    directory), the tree is reproduced there from the same bytes that are
    hashed; ``lock_rel`` names the verification lock (mode 0600, compared
    to the ``held`` object), every other file must be 0400; files must be
    the effective user's."""
    out = _Pass()
    euid = os.geteuid()

    def visit(src: int, dst: int | None, prefix: str, depth: int) -> None:
        if depth > MAX_RETAINED_DEPTH:
            raise TrustError(f"the retained evidence is nested deeper than {MAX_RETAINED_DEPTH}")
        try:
            names = sorted(os.listdir(src))
        except OSError as exc:
            _unlisted(exc)
        out.entries += len(names)
        if out.entries > MAX_RETAINED_ENTRIES:
            raise TrustError(f"the retained evidence has more than {MAX_RETAINED_ENTRIES} entries")
        for name in names:
            rel = prefix + name
            try:
                seen = os.stat(name, dir_fd=src, follow_symlinks=False)
            except OSError as exc:
                raise TrustError(f"{rel} cannot be examined: {exc.strerror}") from exc
            if stat.S_ISLNK(seen.st_mode):
                raise TrustError(f"{name} is a symbolic link in the retained evidence")
            if stat.S_ISDIR(seen.st_mode):
                out.content[rel] = DIRECTORY
                directory(src, dst, name, rel, seen, depth)
            else:
                regular(src, dst, name, rel, seen)

    def directory(
        src: int, dst: int | None, name: str, rel: str, seen: os.stat_result, depth: int
    ) -> None:
        try:
            sub = os.open(name, _DIR_FLAGS | os.O_NONBLOCK, dir_fd=src)
        except OSError as exc:
            raise TrustError(f"{rel} cannot be opened safely: {exc.strerror}") from exc
        try:
            now = os.fstat(sub)
            if (now.st_dev, now.st_ino) != (seen.st_dev, seen.st_ino):
                raise TrustError(f"{rel} changed while it was examined")
            if dst is None:
                visit(sub, None, rel + "/", depth + 1)
                return
            try:
                os.mkdir(name, 0o700, dir_fd=dst)
                made = os.open(name, _DIR_FLAGS, dir_fd=dst)
            except OSError as exc:
                raise TrustError(f"the verified copy cannot be made: {exc.strerror}") from exc
            try:
                visit(sub, made, rel + "/", depth + 1)
            finally:
                os.close(made)
        finally:
            os.close(sub)

    def regular(src: int, dst: int | None, name: str, rel: str, seen: os.stat_result) -> None:
        fd, before = _open_regular(name, seen, src)
        try:
            copy: int | None = None
            if dst is not None:
                try:
                    copy = os.open(name, _NEW_FLAGS, 0o600, dir_fd=dst)
                except OSError as exc:
                    raise TrustError(f"the verified copy cannot be made: {exc.strerror}") from exc
            try:
                try:
                    out.content[rel] = _hash_fd(fd, before, name, copy)
                    if copy is not None:
                        os.fchmod(copy, LOCK_MODE if rel == lock_rel else EVIDENCE_MODE)
                except OSError as exc:
                    raise TrustError(f"{rel} cannot be read or copied: {exc.strerror}") from exc
            finally:
                if copy is not None:
                    os.close(copy)
        finally:
            os.close(fd)
        want = LOCK_MODE if rel == lock_rel else EVIDENCE_MODE
        if not out.protection:
            if before.st_uid != euid:
                out.protection = f"{rel} is not owned by the effective user"
            elif stat.S_IMODE(before.st_mode) != want:
                out.protection = (
                    f"{rel} has permission {stat.S_IMODE(before.st_mode):o}, not {want:o}"
                )
        moved = held is not None and (before.st_dev, before.st_ino) != (held.dev, held.ino)
        if rel == lock_rel and moved and not out.identity:
            out.identity = "the verification lock is not the retained lock object"

    visit(top, sink, "", 0)
    return out


def _contents(root: Path) -> dict[str, str]:
    """Every entry under ``root`` with its type (relative path -> the
    SHA-256 of a regular file, or ``DIRECTORY``); a symlink or a special
    file is refused, a directory that cannot be listed is refused, and at
    most ``MAX_RETAINED_ENTRIES`` entries are examined (D83, D82-02; D85-A:
    directories are entries, so an added or removed empty directory changes
    the inventory). The tree is read through descriptors (``_walk``)."""
    try:
        top = os.open(root, _DIR_FLAGS)
    except OSError as exc:
        raise TrustError(f"the retained evidence cannot be opened: {exc.strerror}") from exc
    try:
        return _walk(top).content
    finally:
        os.close(top)


def _sizes(root: Path, lock: set[str]) -> dict[str, int]:
    """D123 (W62 3.2): the size of every retained regular file directly in
    the retained directory but the lock (read through its descriptor). A
    directory is left to the content inventory (D85-A); the C6 layout is
    flat, so a bundle holding one is refused at its use
    (``e6_launcher.acceptance_pipeline``)."""
    top = os.open(root, _DIR_FLAGS)
    try:
        out: dict[str, int] = {}
        for name in sorted(os.listdir(top)):
            if name in lock:
                continue
            st = os.stat(name, dir_fd=top, follow_symlinks=False)
            if stat.S_ISDIR(st.st_mode):
                continue
            if not stat.S_ISREG(st.st_mode):
                raise TrustError(f"{name} is not a regular file in the retained evidence")
            out[name] = st.st_size
        return out
    finally:
        os.close(top)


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
# This is retention-to-verification identity only. D85-B (DR-1, see
# ``_use_verified``) adds the verification-to-use boundary: the retained
# DIRECTORY object is held too; acceptance takes the supervisor's lock on
# the HELD lock object (its descriptor holds the flock only for the
# verification and the use), reads every entry once through the held
# directory and uses only a private copy made from those bytes. The
# supervisor's own mutual exclusion (flock on the lock object) is unchanged.
EVIDENCE_MODE = 0o400
LOCK_MODE = 0o600


def verification_lock(evidence: RunEvidence) -> Path:
    """The one mutable file a retained bundle permits."""
    return record_lock_path(Path(evidence.record_path))


@dataclass(frozen=True)
class _HeldLock:
    """D83 (D82-01): the retained lock object the authority holds open
    (read-only) and its identity when the bundle was made; D85-B: also the
    retained directory object. The lock descriptor holds the supervisor's
    flock only while ``formal_acceptance`` verifies and uses the evidence."""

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


def _prepare_dir(work: Path) -> _HeldLock:
    """D85-B: open the retained directory (never through a link) and keep
    the descriptor; the path must name the object opened."""
    try:
        fd = os.open(work, _DIR_FLAGS)
    except OSError as exc:
        raise TrustError(f"the evidence directory cannot be opened safely: {exc.strerror}") from exc
    try:
        info = os.fstat(fd)
        named = os.lstat(work)
        if (named.st_dev, named.st_ino) != (info.st_dev, info.st_ino):
            raise TrustError("the evidence directory changed while it was opened")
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
        anchor: OwnerAnchor | LauncherAnchor,
        *,
        record_key: bytes | None = None,
        evidence_root: Path | None = None,
        max_retained: int = 4,
    ) -> None:
        anchor_kind(anchor)  # D114 (T17-F4): no authority over an imitation anchor
        self._anchor = anchor
        self._record_key = record_key
        self._root = evidence_root
        self._max = max_retained
        self._ledger = ExportLedger()
        self._preflight = PreflightRecords()
        self._granted: dict[str, CollectorTrust] = {}  # grant MAC -> its collector
        self._replay_module = REPLAY_MODULE
        self._live: set[str] = set()  # retained evidence directories
        self._made = 0

    @property
    def ledger(self) -> ExportLedger:
        """The authority's own record of export digests."""
        return self._ledger

    @property
    def preflight(self) -> PreflightRecords:
        """D121 (D-13): the out-of-VM operator's preflight records."""
        return self._preflight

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
        - D121 (D-13): the out-of-VM preflight record IT keeps for
          ``run_id`` (``preflight``), handed to the replay as its own input
          (an empty one when none is kept: PF-10 and PF-11 stay
          UNCONFIRMED);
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
        replay_export, decode_export = _replay_implementation(self._replay_module)
        if len(self._live) >= self._max:
            raise TrustError(f"the authority retains {self._max} bundles: release one first")
        self._made += 1
        work = self._root / f"{self._made:06d}-{hashlib.sha256(run_id.encode()).hexdigest()[:16]}"
        work.mkdir(mode=0o700)
        self._live.add(str(work))
        try:
            return self._bundle(grant, collector, run_id, retained, verified, work, replay_export,
                                export_dir, decode_export)  # fmt: skip
        except BaseException as exc:
            try:
                self._discard(work)
            except TrustError as cleanup:  # D89-A: recorded, never swallowed
                exc.add_note(f"disposing of the partial bundle also failed: {cleanup}")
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
        decode_export: Callable[..., Any],
    ) -> VerifiedRun:
        from support import e6_run_evidence as run_values  # no import cycle at load

        given = {
            "approved_spec_digest": grant.spec_digest,
            "execution_sha": grant.execution_sha,
            "approval_commit": grant.approval_commit,
            "expected_digest": retained,
            "key": self._record_key,
            "trust": collector,
        }
        replay = replay_export(
            export_dir,
            **given,
            workdir=work,
            preflight_ledger=self._preflight.recorded(run_id) or {},
        )
        a = replay.assessment
        if not (a.integrity and a.completeness and a.authenticity):
            raise TrustError("the export is not the retained, intact and complete one")
        evidence = getattr(replay, "evidence", None)
        if replay.verdict is None or evidence is None:
            raise TrustError("the independent replay did not reconstruct the run")
        # D125b-1 1: the run's values, made by the fixed decoder from the
        # export -- never from the replay's result (the use only compares the
        # replay's with them); after the replay's export checks and its
        # reconstruction, so that those refusals stay as they were
        try:
            decoded = decode_export(
                export_dir, **given, preflight_ledger=self._preflight.recorded(run_id) or {}
            )
        except Exception as exc:
            raise TrustError(f"the fixed decoder refused the export: {exc}") from exc
        try:
            material = run_values.encode(decoded)
        except run_values.RunEvidenceError as exc:
            raise TrustError(f"the run's values cannot be written: {exc}") from exc
        sessions = {getattr(o, "session_id", None) for o in evidence.observations}
        if sessions != {grant.collector_session}:
            raise TrustError("the evidence is not of the granted collection session")
        of = {(getattr(o, "spec_digest", None), getattr(o, "run_id", None))
              for o in evidence.observations}  # fmt: skip
        if of != {(grant.spec_digest, run_id)}:
            raise TrustError("the evidence is not of the approved spec and run")
        _inside(evidence, work)
        _keep_head_image(self._anchor, grant, evidence, work)
        lock = verification_lock(evidence)
        # D81: the one mutable file (see EVIDENCE_MODE); D83: held from here
        # until the bundle ends (a later failure ends it in ``_discard``)
        self._ledger._hold(str(work), _prepare_lock(lock))
        # D85-B: the retained DIRECTORY object too, so that verification
        # and use read the object retained, never a path reopened
        self._ledger._hold_dir(str(work), _prepare_dir(work))
        values = work / run_values.NAME
        # D126 (P132 #2): created in ONE step. ``O_CREAT | O_EXCL`` is the
        # check (it refuses a file, a hard link or a symbolic link already
        # at the name); a separate check before it was a window in which
        # another hand could put the file there. Refused as every other
        # refusal of the bundle: a ``TrustError``
        try:
            fd = os.open(values, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        except FileExistsError as exc:
            raise TrustError(
                f"the replay wrote {run_values.NAME} into the retained evidence"
            ) from exc
        with os.fdopen(fd, "wb") as out:
            out.write(material)
        for here, _, files in os.walk(work):
            for name in files:
                path = Path(here, name)
                if path.is_symlink():
                    raise TrustError(f"{name} is a symbolic link in the retained evidence")
                if path != lock:
                    os.chmod(path, EVIDENCE_MODE)  # owner-read only: never written again
        content = _contents(work)
        sizes = _sizes(work, {lock.relative_to(work).as_posix()})
        launch_id = ""
        if anchor_kind(self._anchor) == "launcher":  # D123 (W62 3.2): the launch named
            admitted = self._anchor._launcher._by_grant.get(grant.mac)  # type: ignore[union-attr]
            if admitted is None:
                raise TrustError("the grant is not of a launch the launcher admitted")
            launch_id = admitted.launch_id
        try:
            bound = digest(evidence)
        except ObservationError as exc:
            raise TrustError(f"the evidence cannot be bound: {exc}") from exc
        fields_ = (grant, run_id, retained, bound, evidence, replay.verdict)
        extra: dict[str, Any] = {
            "inputs": MappingProxyType(verified),
            "evidence_dir": str(work),
            "retained": MappingProxyType(content),
            "launch_id": launch_id,
            "sizes": MappingProxyType(sizes),
        }
        unsigned = VerifiedRun(*fields_, **extra)
        mac = hmac.new(self._anchor.key, _BUNDLE_DOMAIN + unsigned.body(), "sha256").hexdigest()
        return VerifiedRun(*fields_, **extra, mac=mac)

    def release(self, bundle: VerifiedRun) -> bool:
        """End a bundle's lifetime: its retained evidence is removed (a
        later acceptance of it fails). True when THIS call disposed of it;
        False when it is not retained (never, or already disposed of).
        D87-A: ``BundleInUseError`` -- changing nothing -- while the bundle
        is being verified. D89-A: ``DisposalInProgressError`` -- changing
        nothing -- while another caller is disposing of it;
        ``DisposalError`` when this call's disposal did not complete."""
        return self._discard(Path(bundle.evidence_dir))

    def close(self) -> None:
        """Release every retained bundle (and retry every failed removal).
        D87-A: a bundle being verified is not released (nothing of it
        changes); D89-A: neither is one another caller is disposing of.
        Every other bundle is disposed of first; then ``DisposalError``
        (this call's own failures), ``BundleInUseError`` or
        ``DisposalInProgressError`` names what was left, in that order, the
        rest as notes."""
        ledger = self._ledger
        with ledger._mutex:  # retained, being disposed of, or a removal to retry
            wheres = sorted(self._live | set(ledger._disposals))
        own: list[DisposalError] = []
        in_use: list[str] = []
        elsewhere: list[str] = []
        for where in wheres:
            try:
                self._discard(Path(where))
            except BundleInUseError as exc:
                in_use.append(str(exc))
            except DisposalInProgressError as exc:
                elsewhere.append(str(exc))
            except DisposalError as exc:
                own.append(exc)
        error: TrustError
        if own:
            error, notes = own[0], [str(e) for e in own[1:]] + in_use + elsewhere
        elif in_use:
            error, notes = BundleInUseError("; ".join(in_use)), elsewhere
        elif elsewhere:
            error, notes = DisposalInProgressError("; ".join(elsewhere)), []
        else:
            return
        for note in notes:
            error.add_note(note)
        raise error

    def _discard(self, work: Path) -> bool:
        """D89-A (D88): dispose of one bundle. The ownership decision is ONE
        atomic step under the ledger's mutex, together with the D87-A lease
        check (``_claim_disposal``); only the owner recovers the retained
        descriptors and removes the directory, both OUTSIDE the mutex. A
        caller that is not the owner changes nothing.

        D91-B (D90-02): the disposal is complete only when the directory is
        CONFIRMED absent (``_confirmed_absent``); an error that prevents
        telling (a parent without search permission, EIO) is a
        ``DisposalError`` and the retry stays recorded (``failed``). A
        descriptor whose close failed is dropped and never closed again (its
        number may already be reused); the retry only re-attempts the
        removal."""
        where = str(work)
        claimed = self._ledger._claim_disposal(where, self._live)  # may refuse
        if claimed is None:
            return False
        problems: list[BaseException] = []
        remains = True
        try:
            for held in claimed:  # D83/D85-B: the holds end with the bundle
                if held is not None:
                    try:
                        os.close(held.fd)
                    except OSError as exc:
                        problems.append(exc)
            try:
                if not _confirmed_absent(work):
                    shutil.rmtree(work)
            except OSError as exc:
                problems.append(exc)
            try:  # D91-B: completion needs CONFIRMED absence
                remains = not _confirmed_absent(work)
            except OSError as exc:  # cannot tell: not complete, the retry stays recorded
                problems.append(exc)
                remains = True
        finally:
            self._ledger._end_disposal(where, failed=remains)
        if problems or remains:
            detail = "; ".join(f"{type(p).__name__}: {p}" for p in problems)
            if remains:
                detail += (
                    "; the evidence directory remains or its absence is not confirmed"
                    " (a later release retries)"
                )
            error = DisposalError(
                f"the disposal of {where} did not complete: {detail.lstrip('; ')}"
            )
            raise error from (problems[0] if problems else None)
        return True


def _confirmed_absent(path: Path) -> bool:
    """D91-B (D90-02): True only when ``path`` is CONFIRMED absent
    (``FileNotFoundError``); False when it exists. Any other error (EACCES on
    a parent, EIO, ...) means the answer is unknown and is raised, never
    read as absence (``os.path.lexists`` would answer False)."""
    try:
        os.lstat(path)
    except FileNotFoundError:
        return True
    return False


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


def _diagnostic_sources(evidence: RunEvidence) -> list[DiagnosticSource]:
    """Every diagnostic source the evidence names (the executions' and the
    independent executions')."""
    found = [x.diagnostic for x in evidence.executions]
    found += [ix.evidence for ix in evidence.independents]
    return [value for value in found if isinstance(value, DiagnosticSource)]


def _inside(evidence: RunEvidence, work: Path) -> None:
    """The evidence reads only what the authority retained.

    D85-C (DR-2, evidence ownership): a diagnostic source reads the run's
    OWN retained record -- the record the bundle retained, at the place it
    retained it -- or the evidence is not the retained evidence. Before, such
    a source was taken INTO a bundle and refused only at acceptance
    (``contained_diagnostic``); it is now refused when the bundle is made
    and at every verification, like the record and the P1 snapshots. Its
    authenticated content and identity are still verified by acceptance."""
    paths = [evidence.record_path, *(getattr(s, "path", None) for s in evidence.p1_snapshots)]
    for path in paths:
        if not isinstance(path, Path) or work not in path.parents:
            raise TrustError("the evidence is not the evidence the authority retained")
    own = os.path.abspath(evidence.record_path)
    for source in _diagnostic_sources(evidence):
        where: object = source.record_path
        if not isinstance(where, Path) or os.path.abspath(where) != own:
            raise TrustError(
                "a diagnostic source does not read the retained record (unauthorized location)"
            )


def _keep_head_image(
    anchor: OwnerAnchor | LauncherAnchor, grant: LaunchGrant, evidence: RunEvidence, work: Path
) -> None:
    """D124 (W-C3b, W62 3.3 problem 1, D-3 plan A): under a launcher anchor
    the retained P1 journal is the very image the authority confirmed the
    head on (``journal_head_image``), never the replay's own rebuild (whose
    bytes differ from it, so C6 stage 8 would refuse every correct run).

    Before the image takes the place of the replay's snapshot, three digests
    must be one and the same (else ``TrustError``; no bundle is made):

    1. the canonical dump of the image (read by C5, ``dump_verified``);
    2. the exported P1 snapshot the replay rebuilt (``p1_snapshots``);
    3. the ``snapshot_digest`` of the run's last final reading of P1.

    This also shows that P1 wrote nothing after its last final reading (the
    closed side). The evidence's one snapshot must be the confirmed journal
    (its name in the retained directory). An owner anchor, a launch without
    a confirmed head (the formal acceptance refuses it: W62 J-4) or evidence
    without a P1 snapshot keep the replay's files unchanged."""
    if anchor_kind(anchor) != "launcher":
        return
    from agent_core.adapters.sqlite_journal import SqliteJournal
    from support import e6_launcher as lm
    from support import e6_p1_journal as p1j

    launcher = anchor._launcher  # type: ignore[union-attr]
    launch = launcher._by_grant.get(grant.mac)
    if launch is None:
        raise TrustError("the grant is not of a launch the launcher admitted")
    confirmed = launcher._heads.get(launch.launch_id)
    if confirmed is None or not evidence.p1_snapshots:
        return
    try:
        image = lm.journal_head_image(anchor, launch)  # type: ignore[arg-type]
    except lm.RecordError as exc:
        raise TrustError(f"the confirmed P1 journal image: {exc}") from exc
    name = str(confirmed[0])
    if len(evidence.p1_snapshots) != 1 or getattr(evidence.p1_snapshots[0], "path", None) != (
        work / name
    ):
        raise TrustError("the evidence's P1 snapshot is not the confirmed P1 journal")
    exported = str(getattr(evidence.p1_snapshots[0], "digest", ""))
    finals = [
        o for o in evidence.observations
        if o.kind == "p1_outcome" and o.payload.get("final") is True
    ]  # fmt: skip
    if not finals:
        raise TrustError("no final reading of P1's journal names its snapshot")
    final = str(max(finals, key=lambda o: o.seq).payload.get("snapshot_digest"))
    snap = SqliteJournal.open_verified_bytes(image, max_bytes=lm.MAX_JOURNAL_IMAGE)
    try:
        of_image = hashlib.sha256(p1j.dump_verified(snap)).hexdigest()
    finally:
        snap.close()
    if not (hmac.compare_digest(of_image, exported) and hmac.compare_digest(of_image, final)):
        raise TrustError(
            "the confirmed P1 journal is not the exported snapshot the last final reading "
            "names (P1 wrote after its last final reading, or another journal was confirmed)"
        )
    temporary = work / (name + ".image")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        view = memoryview(image)
        while view:
            view = view[os.write(fd, view) :]
        os.fsync(fd)
    finally:
        os.close(fd)
    os.replace(temporary, work / name)


# D74 (D73-05): the ONE independent replay implementation the authority runs
# (with the export code, on the B side); resolved when a bundle is made, so
# the shared module has no import cycle and a branch without it refuses
REPLAY_MODULE = "support.e6_replay"


def _replay_implementation(name: str) -> tuple[Callable[..., Any], Callable[..., Any]]:
    """The module's ``replay_export`` and (D125b-1 1) its fixed export
    decoder ``decode_export``; a module without both is refused."""
    try:
        module = importlib.import_module(name)
    except ModuleNotFoundError as exc:
        raise TrustError(
            "no independent replay implementation: a verified bundle is refused"
        ) from exc
    found: Any = getattr(module, "replay_export", None)
    decoder: Any = getattr(module, "decode_export", None)
    if not callable(found):
        raise TrustError("no independent replay implementation: a verified bundle is refused")
    if not callable(decoder):
        raise TrustError("no fixed export decoder: a verified bundle is refused")
    return found, decoder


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
    # D123 (W62 3.2, v2): the launch the bundle is of (a launcher anchor's;
    # "" under an owner anchor) and the SIZE of every retained file but the
    # lock (C6's inventory needs it; a separate field, so ``retained`` keeps
    # its form)
    launch_id: str = ""
    sizes: Mapping[str, int] = field(default_factory=dict)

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
                "launch_id": self.launch_id,
                "sizes": dict(self.sizes),
            }
        )


def anchor_kind(anchor: object) -> str:
    """D114 (T17-F4, W49 L7): what the anchor IS, by its exact type -- never
    by an attribute a caller can set. ``"synthetic"`` for an ``OwnerAnchor``
    (which exists only synthetic: one whose flag was changed is refused),
    ``"launcher"`` for a ``LauncherAnchor`` the trusted launcher issued and
    still stands behind; anything else raises ``TrustError``
    (``E6_ANCHOR_REFUSED``). In one process this is a contract against
    imitation and mistakes, not isolation (the separate UID is stage 3)."""
    if type(anchor) is OwnerAnchor:
        if anchor.synthetic is not True:
            raise TrustError(
                f"{E6_ANCHOR_REFUSED}: the owner anchor's synthetic flag was changed; "
                "only synthetic owner anchors exist"
            )
        return "synthetic"
    from support import e6_launcher  # the launcher builds on this module

    if type(anchor) is e6_launcher.LauncherAnchor:
        problem = e6_launcher.anchor_problem(anchor)
        if problem:
            raise TrustError(f"{E6_ANCHOR_REFUSED}: {problem}")
        return "launcher"
    raise TrustError(
        f"{E6_ANCHOR_REFUSED}: the anchor is neither an owner anchor nor one the "
        "trusted launcher issued"
    )


def verify_grant(grant: Any, anchor: OwnerAnchor | LauncherAnchor) -> None:
    """The grant is the anchor's, unchanged; raises ``TrustError``. D114: the
    anchor is checked by its type first (``anchor_kind``)."""
    anchor_kind(anchor)
    if not isinstance(grant, LaunchGrant) or grant.anchor_id != anchor.anchor_id:
        raise TrustError("not a grant of this anchor")
    expected = hmac.new(anchor.key, _GRANT_DOMAIN + grant.body(), "sha256").hexdigest()
    mac: object = grant.mac
    if not (
        isinstance(mac, str)
        and _MAC_FORM.fullmatch(mac) is not None
        and hmac.compare_digest(mac, expected)
    ):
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
    # D85-B: the retained directory object held for each bundle
    _dirs: dict[str, _HeldLock] = field(default_factory=dict, repr=False, compare=False)
    # D87-A: the bundles whose verification lease is held, and the mutex
    # that makes taking a lease, holding and ending holds atomic
    _leases: set[str] = field(default_factory=set, repr=False, compare=False)
    # D89-A: the bundles a disposal owns (being disposed of, or whose removal
    # failed and is retried by a later disposal)
    _disposals: dict[str, str] = field(default_factory=dict, repr=False, compare=False)
    _mutex: Any = field(default_factory=threading.Lock, repr=False, compare=False)
    # D123 (W62 D-8): the bundles (by MAC) formally accepted once already
    _accepted: set[str] = field(default_factory=set, repr=False, compare=False)

    def __post_init__(self) -> None:
        weakref.finalize(self, _close_held, self._locks)
        weakref.finalize(self, _close_held, self._dirs)

    def retained_lock(self, where: str) -> tuple[int, int] | None:
        """The (device, inode) of the lock object held for ``where``."""
        held = self._locks.get(where)
        return None if held is None else (held.dev, held.ino)

    def _hold(self, where: str, held: _HeldLock) -> None:
        with self._mutex:
            if where in self._locks:
                os.close(held.fd)
                raise TrustError(f"a lock object is already held for {where}")
            self._locks[where] = held

    def _hold_dir(self, where: str, held: _HeldLock) -> None:
        with self._mutex:
            if where in self._dirs:
                os.close(held.fd)
                raise TrustError(f"a directory object is already held for {where}")
            self._dirs[where] = held

    def _claim_disposal(
        self, where: str, live: set[str]
    ) -> tuple[_HeldLock | None, _HeldLock | None] | None:
        """D89-A (D88): THE disposal ownership decision for ``where``, taken
        atomically under the mutex together with the D87-A lease check.

        - leased (being verified): ``BundleInUseError``, nothing changes;
        - another owner is disposing of it: ``DisposalInProgressError``,
          nothing changes;
        - not retained (``live``) and no failed removal to retry: ``None``;
        - otherwise THIS caller becomes the owner: the bundle leaves
          ``live``, its holds leave the ledger (so no lease can be taken on
          it again) and are handed to the owner, who alone closes them and
          removes the directory -- outside the mutex -- and then reports
          through ``_end_disposal``."""
        with self._mutex:
            if where in self._leases:
                raise BundleInUseError(
                    "the bundle is being verified: it is released only after the "
                    f"verification ends ({where})"
                )
            state = self._disposals.get(where)
            if state == _DISPOSING:
                raise DisposalInProgressError(
                    f"the bundle is being disposed of by another caller ({where})"
                )
            if state is None and where not in live:
                return None
            live.discard(where)
            self._disposals[where] = _DISPOSING
            return self._locks.pop(where, None), self._dirs.pop(where, None)

    def _end_disposal(self, where: str, *, failed: bool) -> None:
        """D89-A: the owner's report -- done, or its directory remains."""
        with self._mutex:
            if failed:
                self._disposals[where] = _DISPOSAL_FAILED
            else:
                self._disposals.pop(where, None)

    def _take_lease(self, where: str) -> tuple[_HeldLock, _HeldLock] | str:
        """D87-A: the verification lease of one bundle, or why it cannot be
        taken (never waiting). While it is held, the held descriptors of
        ``where`` are neither closed nor replaced and no other verification
        of the bundle starts; it covers everything up to the unlock."""
        with self._mutex:
            if where in self._leases:
                return "a verification of this bundle is already in progress"
            held = self._locks.get(where)
            kept = self._dirs.get(where)
            if held is None or kept is None:
                return "the verification lock is not retained by the authority"
            self._leases.add(where)
            return held, kept

    def _accept_once(self, mac: str) -> bool:
        """D123 (W62 D-8, OD-87-9): a bundle is formally used once; False
        when it already was."""
        with self._mutex:
            if mac in self._accepted:
                return False
            self._accepted.add(mac)
            return True

    def _accepted_before(self, mac: str) -> bool:
        with self._mutex:
            return mac in self._accepted

    def _end_lease(self, where: str) -> None:
        with self._mutex:
            self._leases.discard(where)

    def _held_problem(self, where: str) -> str:
        """Why the objects held for ``where`` cannot be used ("" when they
        can): the lock and directory objects are held (D83, D85-B), and the
        path ``where`` still names the held directory object
        (retention-to-verification identity; the lock's is checked in the
        verification pass)."""
        held = self._locks.get(where)
        kept = self._dirs.get(where)
        if held is None or kept is None:
            return "the verification lock is not retained by the authority"
        try:
            lock_now = os.fstat(held.fd)
            dir_now = os.fstat(kept.fd)
            named = os.lstat(where)
        except OSError as exc:
            return f"the retained objects cannot be examined: {exc.strerror}"
        if (lock_now.st_dev, lock_now.st_ino) != (held.dev, held.ino):
            return "the held lock object is not the one retained"
        if (dir_now.st_dev, dir_now.st_ino) != (kept.dev, kept.ino):
            return "the held directory object is not the one retained"
        if (named.st_dev, named.st_ino) != (kept.dev, kept.ino):
            return "the evidence directory is not the retained directory object"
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


class PreflightRecords:
    """D121 (W62 D-13): the authority's store of the out-of-VM operator's
    preflight records (W53: ``{"PF-10": {"manifest_sha256": ...},
    "PF-11": {"procedure_sha256": {...}}}``), never inside the export and
    never written by the subject. One record per run, kept as canonical JSON
    (a later change of the caller's mapping changes nothing); ``recorded``
    returns a fresh copy each time."""

    def __init__(self) -> None:
        self._records: dict[str, bytes] = {}
        self._mutex = threading.Lock()

    def record(self, run_id: str, ledger: Mapping[str, Any]) -> str:
        """Keep ``ledger`` for ``run_id`` once; returns its fingerprint
        (``preflight_fingerprint``). ``TrustError`` when it is not a JSON
        object or a record of the run is already kept."""
        given, named = cast(object, ledger), cast(object, run_id)
        if not isinstance(named, str) or not named or not isinstance(given, Mapping):
            raise TrustError("a preflight record is a mapping kept for a named run")
        try:
            body = json.dumps(dict(ledger), sort_keys=True, separators=(",", ":"),
                              allow_nan=False).encode()  # fmt: skip
        except (TypeError, ValueError) as exc:
            raise TrustError(f"the preflight record is not JSON: {exc}") from exc
        with self._mutex:
            if run_id in self._records:
                raise TrustError(f"a preflight record of {run_id} is already kept")
            self._records[run_id] = body
        return hashlib.sha256(body).hexdigest()

    def recorded(self, run_id: str) -> dict[str, Any] | None:
        with self._mutex:
            body = self._records.get(run_id)
        return None if body is None else cast(dict[str, Any], json.loads(body))


def preflight_fingerprint(ledger: Mapping[str, Any]) -> str:
    """D121 (D-13): the fingerprint of a preflight record, as the export
    carries it (SHA-256 of its canonical JSON)."""
    body = json.dumps(dict(ledger), sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(body.encode()).hexdigest()


def formal_acceptance(
    spec: RunSpec,
    bundle: VerifiedRun,
    *,
    anchor: OwnerAnchor | LauncherAnchor,
    collector: CollectorTrust,
    ledger: ExportLedger,
) -> Verdict:
    """D69-10, D72 (D71-08): formal E-6 acceptance evaluates ONE verified
    bundle. In this order, each failing check ending the judgement:

    - the anchor, by its exact type (``anchor_kind``, D114): an
      ``OwnerAnchor`` (which exists only synthetic) or a ``LauncherAnchor``
      the trusted launcher issued and still stands behind; anything else is
      FAIL;
    - a grant authenticated by that anchor, the bundle authenticated by the
      same anchor, its evidence the one it binds (re-digested); the grant
      for exactly this approved spec and code; the granted collector (key,
      provenance, session); the granted inputs; the current population and
      run bounds: FAIL otherwise;
    - the export digest the authority retained for this run, and a COMPLETE
      replay verdict (PASS): UNCONFIRMED otherwise, with the replay's
      reasons;
    - with an ``OwnerAnchor`` the judgement ends here, UNCONFIRMED
      (``E6_NO_TRUSTED_LAUNCHER``, D123): a synthetic anchor never reaches
      the use;
    - with a ``LauncherAnchor``: once per bundle (D123), the retained
      evidence used through the C6 pipeline only (``_formal_use``, D123:
      the evidence used is the evidence verified), whose verdict is
      returned when it is not PASS;
    - PASS (``qualifying``) only for a collector of ``real`` provenance
      (a synthetic one: UNCONFIRMED) that the launcher issued for THIS
      launch in its deployed separation (``e6_launcher.qualification``,
      D114).

    A RunEvidence handed in beside an approved digest string is not
    accepted: there is no such parameter. (D128: this text follows the
    implementation; before, it said a non-synthetic anchor "does not
    exist", which the ``LauncherAnchor`` path replaced in D114 and D123.)"""
    values: dict[str, Any] = {"mode": "formal", "qualifying": False}
    try:  # D114 (T17-F4): the anchor by its exact type, before anything else
        kind = anchor_kind(anchor)
    except TrustError as exc:
        return Verdict(FAIL, (str(exc),), values)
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
    if not (
        isinstance(mac, str)
        and _MAC_FORM.fullmatch(mac) is not None
        and hmac.compare_digest(mac, expected)
    ):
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
    if kind == "synthetic":  # D123 (W62 D-1): an owner anchor never reaches the use
        return Verdict(UNCONFIRMED, (E6_NO_TRUSTED_LAUNCHER,), values)
    if ledger._accepted_before(bundle.mac):  # D123 (W62 D-8): once per bundle
        return Verdict(FAIL, ("the bundle was already formally accepted",), values)
    # D76 (D75C-02), D123 (W-C3): the evidence used is the evidence verified,
    # through the C6 pipeline only
    problem = _retained_problem(bundle)
    if problem:
        return Verdict(FAIL, (f"the retained evidence: {problem}",), values)
    verdict = _formal_use(spec, bundle, cast("LauncherAnchor", anchor), collector, ledger)
    if verdict.result != PASS:
        return Verdict(verdict.result, verdict.reasons, values)
    if collector.provenance != "real":
        return Verdict(UNCONFIRMED, ("synthetic provenance never qualifies",), values)
    # D114 (W49 L5, L7): the launcher's anchor -- only the collector it issued
    # for THIS launch, and only in its deployed separation (stage 3)
    from support import e6_launcher

    gate = e6_launcher.qualification(cast("LauncherAnchor", anchor), collector, grant)
    if gate is not None:
        return Verdict(gate[0], (gate[1],), values)
    return Verdict(PASS, (), {**values, "qualifying": True})


def _retained_problem(bundle: VerifiedRun) -> str:
    """Why the bundle retains nothing to use ("" when it does; the held
    objects and the place are examined under the lease, ``_formal_use``)."""
    where: object = bundle.evidence_dir
    if not (isinstance(where, str) and where and bundle.retained):
        return "the bundle retains no evidence"
    return ""


# D123 (W-C3a, W62 2.1-2.4): the verification-to-use boundary is the C6
# pipeline. Under the bundle's lease (D87-A) the authority examines the held
# lock and directory objects and checks ONCE, with one lstat and nothing
# opened, that the bundle's place still names the held directory (D-10);
# then ``e6_launcher.acceptance_pipeline`` makes the pipeline from what the
# authority holds (the held directory descriptor, the bundle's inventory, the
# launch's confirmed P1 head, the record key, the approved query). Stages 1-9
# read the retained files through the descriptor (C2) and verify them (C1,
# C4, C5); the use (``e6_cases._accept_verified``) reads ONLY the lease of
# the verified bytes; stage 12 reads the source again (the same inodes) and
# stage 13 disposes. The D85-B private copy and ``/proc/self/fd`` are gone.
# The C6 outcome maps to the verdict by the W62 2.4 table (``_c6_verdict``);
# a ``BaseException`` propagates after the disposal.
#
# Not established: protection from the same effective user changing a file
# while it is used and restoring it before stage 12 (N1-12, N4), production
# adversaries.

_C6_REASON = "the retained evidence: "
_C6_UNCONFIRMED = frozenset({"E6_C6_BUDGET", "E6_C6_DEADLINE"})


def _c6_verdict(reason: str) -> Verdict:
    """W62 2.4: a C6 refusal's verdict. A budget or a deadline that ran out,
    or an incomplete collection (C4 at stage 8, D-6): UNCONFIRMED. Every
    other refusal and any incomplete cleanup: FAIL."""
    text = reason or "E6_C6_ERROR: no reason"
    code = text.split(":", 1)[0]
    if "E6_C6_CLEANUP_INCOMPLETE" in text:
        result = FAIL
    elif code in _C6_UNCONFIRMED or text.startswith("E6_C6_VERIFY: C4:"):
        result = UNCONFIRMED
    else:
        result = FAIL
    return Verdict(result, (_C6_REASON + text,))


def _retained_shape(dir_fd: int, bundle: VerifiedRun, held: _HeldLock) -> str:
    """D123 (W-C3a step 8): the D81/D83 protection of the retained files,
    examined through the held directory descriptor with one ``lstat`` per
    retained name and nothing opened ("" when it holds): each is a regular
    file of the effective user with the retention mode (0400; the lock 0600,
    empty, and the held lock object -- D83). The contents are C6's (stages 5
    and 12). A retained directory is not examined here (the C6 layout is
    flat: ``acceptance_pipeline`` refuses the bundle)."""
    lock = os.path.relpath(verification_lock(bundle.evidence), bundle.evidence_dir)
    euid = os.geteuid()
    for name, value in sorted(dict(bundle.retained).items()):
        if value == DIRECTORY or "/" in name:
            continue
        try:
            st = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
        except OSError as exc:
            return f"{name} cannot be examined: {exc.strerror}"
        if not stat.S_ISREG(st.st_mode):
            return f"{name} is not a regular file"
        if st.st_uid != euid:
            return f"{name} is not owned by the effective user"
        want = LOCK_MODE if name == lock else EVIDENCE_MODE
        if stat.S_IMODE(st.st_mode) != want:
            return f"{name} has permission {stat.S_IMODE(st.st_mode):o}, not {want:o}"
        if name == lock and (st.st_dev, st.st_ino) != (held.dev, held.ino):
            return "the verification lock is not the retained lock object"
        if name == lock and st.st_size != 0:
            return "the verification lock is not empty"
    return ""


def _formal_use(
    spec: RunSpec,
    bundle: VerifiedRun,
    anchor: LauncherAnchor,
    collector: CollectorTrust,
    ledger: ExportLedger,
) -> Verdict:
    """The lease, the place check, the C6 pipeline and its use (above)."""
    from support import e6_c6, e6_cases, e6_launcher

    where = bundle.evidence_dir
    taken = ledger._take_lease(where)
    if isinstance(taken, str):
        return Verdict(FAIL, (_C6_REASON + taken,))
    try:
        problem = ledger._held_problem(where)
        if problem:
            return Verdict(FAIL, (_C6_REASON + problem,))
        held, kept = taken
        problem = _retained_shape(kept.fd, bundle, held)
        if problem:
            return Verdict(FAIL, (_C6_REASON + problem,))
        try:
            made = e6_launcher.acceptance_pipeline(
                anchor, bundle, spec, dir_fd=kept.fd, directory=(kept.dev, kept.ino),
                lock=(held.dev, held.ino),
            )  # fmt: skip
        except (e6_launcher.RecordError, TypeError, ValueError) as exc:
            return Verdict(FAIL, (f"{_C6_REASON}E6_C6_LAUNCH: {exc}",))
        pipeline = made.pipeline
        try:
            evidence = pipeline.verify()
        except e6_c6.C6RefusedError as exc:
            return _c6_verdict(exc.outcome.reason if exc.outcome else str(exc))
        if not ledger._accept_once(bundle.mac):  # D-8: marked once verified
            pipeline.abandon()
            return Verdict(FAIL, ("the bundle was already formally accepted",))
        try:
            outcome = pipeline.consume(
                evidence,
                lambda lease: e6_cases._accept_verified(
                    spec,
                    bundle.evidence,
                    lease,
                    collector,
                    record_key=made.record_key,
                    journal=made.journal,
                ),
            )
        except e6_c6.C6RefusedError as exc:
            return _c6_verdict(exc.outcome.reason if exc.outcome else str(exc))
        if not outcome.accepted:
            return _c6_verdict(outcome.reason)
        result: object = outcome.result
        if not isinstance(result, Verdict):
            return Verdict(FAIL, (f"{_C6_REASON}the use gave no verdict",))
        return result
    finally:
        ledger._end_lease(where)
