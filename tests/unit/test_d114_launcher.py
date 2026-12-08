"""D114 (W-C5): the minimal trusted launcher (``support.e6_launcher``), SYNTHETIC
scope (UID 1000 and 0 of this container; the real UID separation is checked in
stage 3, the VM).

1. T17-F4 (C02): ``formal_acceptance`` trusted ``anchor.synthetic`` without
   checking the anchor's type, so a duck-typed anchor or the frozen
   ``OwnerAnchor`` with its flag flipped passed as a non-synthetic anchor. Now
   only an ``OwnerAnchor`` (always synthetic) or a ``LauncherAnchor`` the
   launcher issued is accepted, checked by exact type and by the launcher's
   own record of what it issued.
2. The launcher is the only path to a non-synthetic anchor (L7). It reads the
   owner key from the authority store, which must not be readable or writable
   from the harness UID (L1, synthetic: decided from the owner and mode bits
   the launcher itself checks through the descriptor it reads).
3. A permit (owner-signed: launch id, issue time, expiry, V, E, RunSpec digest,
   collector, closed input list) is verified before use (L2); one use,
   marked atomically in-process, a second or concurrent use refused at once
   (L8, OD-87-9); expiry and revocation refused; the code identity checked
   before any input (L3); inputs read once, bounded, through one descriptor
   (L4); a fresh collector key per launch (L5); the export digest retained
   once (L6); every operation recorded in a MAC chain the owner can check
   (L11); every failure closed (L9).
4. The current behaviour is pinned: a synthetic owner anchor still ends at
   ``E6_NO_TRUSTED_LAUNCHER``, and a launcher that is not in its deployed
   separation never qualifies (``E6_LAUNCHER_NOT_DEPLOYED``).
"""

from __future__ import annotations

import copy
import dataclasses
import importlib
import inspect
import json
import os
import pickle
import pwd
import sys
import threading
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

from support import e6_evidence as e6
from support import e6_formal_world as fw
from support import e6_harness as harness
from support import e6_trust as trust
from support import supervisor_world as dsw
from support.e6_identity import IdentityError, TrustAnchor

V_SHA = "f" * 40
NOW = 1_000_000_000_000
HOUR = 3600 * 10**9
OWNER_KEY = bytes(range(32))  # synthetic: the owner's per-VM key (K-2)
ANCHOR_ID = "anchor-d114"
HARNESS = 65534 if os.geteuid() != 65534 else 65533  # a UID that is not ours
TRUST = harness.SYNTHETIC_TRUST
SYNTH = trust.OwnerAnchor("anchor-synthetic", b"synthetic-owner-anchor-key-d114")
EXTRA = "notes.json"
L_REFUSED = "E6_ANCHOR_REFUSED"  # the prefix of every anchor-type refusal


@pytest.fixture
def lm() -> ModuleType:
    """The launcher module (absent before D114: every test using it fails)."""
    return importlib.import_module("support.e6_launcher")


class _Identity:
    """A synthetic code-identity check (the real one is ``checkout_identity``,
    ``e6_identity.verify_execution`` on the checkout)."""

    def __init__(self) -> None:
        self.seen: list[TrustAnchor] = []
        self.fail = False
        self.block: threading.Event | None = None
        self.entered = threading.Event()

    def __call__(self, anchor: TrustAnchor) -> None:
        self.seen.append(anchor)
        self.entered.set()
        if self.block is not None:
            assert self.block.wait(10)
        if self.fail:
            raise IdentityError("synthetic: the checkout is not V")


def _store(root: Path, key: bytes = OWNER_KEY, mode: int = 0o400) -> Path:
    root.mkdir(mode=0o700, parents=True)
    path = root / "owner.key"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        os.write(fd, key)
    finally:
        os.close(fd)
    os.chmod(path, mode)
    return path


@pytest.fixture
def w(tmp_path: Path, lm: ModuleType) -> Iterator[SimpleNamespace]:
    spec, _, _ = harness.population_run(tmp_path / "ds")
    data = trust.runspec_input(spec)
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    files = {lm.RUNSPEC_INPUT: data, EXTRA: b'{"note":"synthetic"}'}
    for name, content in files.items():
        (inputs / name).write_bytes(content)
        os.chmod(inputs / name, 0o444)
    now = [NOW]
    owner = lm.OwnerAuthority(ANCHOR_ID, OWNER_KEY)
    identity = _Identity()
    s = SimpleNamespace(
        tmp=tmp_path, spec=spec, data=data, inputs=inputs, files=files, now=now,
        owner=owner, identity=identity, key_path=_store(tmp_path / "authority"),
    )  # fmt: skip
    s.launcher = _open(lm, s)
    s.permit = _permit(s)
    yield s
    s.launcher.close()


def _open(lm: ModuleType, s: SimpleNamespace, **kw: Any) -> Any:
    root = s.tmp / f"evidence-{len(list(s.tmp.glob('evidence-*')))}"
    root.mkdir(mode=0o700)
    args: dict[str, Any] = {
        "anchor_id": ANCHOR_ID, "harness_uid": HARNESS, "identity": s.identity,
        "is_revoked": s.owner.is_revoked, "clock_ns": lambda: s.now[0],
        "record_key": dsw.DS_KEY, "evidence_root": root,
    }  # fmt: skip
    key_path = kw.pop("key_path", s.key_path)
    args.update(kw)
    return lm.TrustedLauncher.open(key_path, **args)


def _permit(s: SimpleNamespace, **kw: Any) -> Any:
    args: dict[str, Any] = {
        "launch_id": "launch-1",
        "issued_ns": NOW - 10,
        "not_after_ns": NOW + HOUR,
        "identity": TrustAnchor(V_SHA, s.spec.execution_sha, s.spec.digest),
        "collector_id": "collector-d114",
        "provenance": "synthetic",
        "inputs": s.files,
    }
    args.update(kw)
    return s.owner.authorize(**args)


def _refused(
    lm: ModuleType, s: SimpleNamespace, permit: Any, match: str, launcher: Any = None
) -> None:
    with pytest.raises(lm.LaunchRefusedError, match=match):
        (launcher or s.launcher).launch(permit, s.inputs)


# ---------------------------------------------------------------- pinned behaviour


def test_pin_a_non_synthetic_owner_anchor_is_still_refused() -> None:
    """The current behaviour, kept: ``OwnerAnchor`` is synthetic only; without
    the launcher no non-synthetic anchor exists (``E6_NO_TRUSTED_LAUNCHER``)."""
    with pytest.raises(trust.TrustError, match="E6_NO_TRUSTED_LAUNCHER"):
        trust.OwnerAnchor("anchor-real", b"x" * 32, synthetic=False)
    assert trust.E6_NO_TRUSTED_LAUNCHER.startswith("E6_NO_TRUSTED_LAUNCHER: ")


# ---------------------------------------------------------------- T17-F4 (shared, reason level)


def _forged_bundle(spec: e6.RunSpec, evidence: Any) -> trust.VerifiedRun:
    identity = TrustAnchor(V_SHA, spec.execution_sha, spec.digest)
    grant = trust.SyntheticLauncher(SYNTH).grant(identity, TRUST, {})
    return trust.VerifiedRun(
        grant, spec.run_id, "d" * 64, "0" * 64, evidence, e6.Verdict(e6.PASS, ()), {}, "0" * 64
    )


def _imitations() -> dict[str, Any]:
    duck = SimpleNamespace(anchor_id=SYNTH.anchor_id, key=SYNTH.key, synthetic=False)
    flipped = trust.OwnerAnchor(SYNTH.anchor_id, SYNTH.key)
    object.__setattr__(flipped, "synthetic", False)

    class Sub(trust.OwnerAnchor):
        pass

    sub = Sub(SYNTH.anchor_id, SYNTH.key)
    return {"duck": duck, "flipped": flipped, "subclass": sub}


@pytest.mark.parametrize("kind", ["duck", "flipped", "subclass"])
def test_t17_f4_an_imitation_anchor_is_refused_before_anything_else(
    tmp_path: Path, kind: str
) -> None:
    spec, evidence, _ = harness.population_run(tmp_path / "ds")
    anchor = _imitations()[kind]
    verdict = trust.formal_acceptance(
        spec, _forged_bundle(spec, evidence), anchor=anchor, collector=TRUST,
        ledger=trust.ExportLedger(),
    )  # fmt: skip
    assert verdict.result == e6.FAIL
    assert verdict.values["qualifying"] is False
    assert verdict.reasons[0].startswith(L_REFUSED)


@pytest.mark.parametrize("kind", ["duck", "flipped", "subclass"])
def test_t17_f4_an_imitation_anchor_neither_verifies_a_grant_nor_makes_an_authority(
    tmp_path: Path, kind: str
) -> None:
    spec, _, _ = harness.population_run(tmp_path / "ds")
    anchor = _imitations()[kind]
    grant = trust.SyntheticLauncher(SYNTH).grant(
        TrustAnchor(V_SHA, spec.execution_sha, spec.digest), TRUST, {}
    )
    with pytest.raises(trust.TrustError, match=L_REFUSED):
        trust.verify_grant(grant, anchor)
    with pytest.raises(trust.TrustError, match=L_REFUSED):
        trust.SyntheticLauncher(anchor)


@pytest.mark.parametrize("kind", ["duck", "flipped", "subclass"])
def test_t17_f4_the_anchor_is_judged_before_the_bundle(tmp_path: Path, kind: str) -> None:
    spec, evidence, _ = harness.population_run(tmp_path / "ds")
    bare: Any = evidence  # not a VerifiedRun, on purpose
    verdict = trust.formal_acceptance(
        spec, bare, anchor=_imitations()[kind], collector=TRUST, ledger=trust.ExportLedger()
    )  # bare evidence AND an imitation anchor: the anchor is named first
    assert verdict.result == e6.FAIL
    assert verdict.reasons[0].startswith(L_REFUSED)


def test_t17_f4_the_synthetic_owner_anchor_still_verifies(tmp_path: Path) -> None:
    spec, _, _ = harness.population_run(tmp_path / "ds")
    grant = trust.SyntheticLauncher(SYNTH).grant(
        TrustAnchor(V_SHA, spec.execution_sha, spec.digest), TRUST, {}
    )
    trust.verify_grant(grant, SYNTH)


# ---------------------------------------------------------------- the authority store (L1)


def test_the_launcher_opens_on_a_store_the_harness_cannot_read(w: Any, lm: ModuleType) -> None:
    anchor = w.launcher.anchor
    assert type(anchor) is lm.LauncherAnchor
    assert anchor.anchor_id == ANCHOR_ID
    assert OWNER_KEY.hex() not in repr(anchor)
    assert repr(OWNER_KEY) not in repr(anchor)
    assert lm.anchor_problem(anchor) == ""
    entries = lm.verify_record(w.launcher.record.export(), OWNER_KEY, sealed=False)
    assert entries[0]["op"] == "open"
    assert entries[0]["harness_uid"] == HARNESS
    assert entries[0]["deployed"] is w.launcher.deployed


@pytest.mark.parametrize(
    "mode", [0o440, 0o404, 0o444, 0o600, 0o640, 0o500, 0o4400], ids=lambda m: f"mode{m:o}"
)
def test_a_key_the_harness_could_read_or_anyone_could_change_is_refused(
    w: Any, lm: ModuleType, mode: int
) -> None:
    path = _store(w.tmp / f"store-{mode:o}", mode=mode)
    with pytest.raises(lm.LaunchRefusedError, match="authority store"):
        _open(lm, w, key_path=path)


def test_the_harness_must_be_another_unprivileged_uid(w: Any, lm: ModuleType) -> None:
    with pytest.raises(lm.LaunchRefusedError, match="the authority's own UID"):
        _open(lm, w, harness_uid=os.geteuid())
    with pytest.raises(lm.LaunchRefusedError, match="not a UID"):
        _open(lm, w, harness_uid=-1)
    if os.geteuid() != 0:  # as root, 0 is the authority's own UID (refused above)
        with pytest.raises(lm.LaunchRefusedError, match="must not be root"):
            _open(lm, w, harness_uid=0)


def test_a_linked_short_or_exposed_store_is_refused(w: Any, lm: ModuleType) -> None:
    link = w.tmp / "link.key"
    link.symlink_to(w.key_path)
    with pytest.raises(lm.LaunchRefusedError, match="authority store"):
        _open(lm, w, key_path=link)
    linked = _store(w.tmp / "hardlinked")
    os.link(linked, linked.parent / "second-name.key")  # one key, two names
    with pytest.raises(lm.LaunchRefusedError, match="authority store"):
        _open(lm, w, key_path=linked)
    short = _store(w.tmp / "short", key=b"k" * 16)
    with pytest.raises(lm.LaunchRefusedError, match="authority store"):
        _open(lm, w, key_path=short)
    exposed = _store(w.tmp / "exposed")
    os.chmod(exposed.parent, 0o777)  # noqa: S103 -- the refused case: anyone may replace the key
    try:
        with pytest.raises(lm.LaunchRefusedError, match="authority store"):
            _open(lm, w, key_path=exposed)
    finally:
        os.chmod(exposed.parent, 0o700)
    with pytest.raises(lm.LaunchRefusedError, match="authority store"):
        _open(lm, w, key_path=w.tmp / "absent.key")


def test_deployment_is_decided_by_the_accounts_not_by_the_caller(w: Any, lm: ModuleType) -> None:
    def uid(name: str) -> int | None:
        try:
            return pwd.getpwnam(name).pw_uid
        except KeyError:
            return None

    expected = uid(lm.AUTHORITY_ACCOUNT) == os.geteuid() != 0 and uid(lm.HARNESS_ACCOUNT) == HARNESS
    assert w.launcher.deployed is expected
    assert lm.deployment_matches(os.geteuid(), HARNESS) is expected
    assert "deployed" not in inspect.signature(lm.TrustedLauncher.open).parameters


# ---------------------------------------------------------------- the anchor type (L7)


def test_a_launcher_anchor_cannot_be_made_copied_changed_or_subclassed(
    w: Any, lm: ModuleType
) -> None:
    anchor = w.launcher.anchor
    with pytest.raises(trust.TrustError, match="launcher"):
        lm.LauncherAnchor(object(), ANCHOR_ID, OWNER_KEY, w.launcher)
    with pytest.raises(AttributeError):
        anchor.anchor_id = "other"
    with pytest.raises(TypeError):
        copy.copy(anchor)
    with pytest.raises(TypeError):
        copy.deepcopy(anchor)
    with pytest.raises(TypeError):
        pickle.dumps(anchor)
    with pytest.raises(TypeError):

        class Sub(lm.LauncherAnchor):  # type: ignore[misc,name-defined]
            pass


def test_formal_acceptance_takes_only_an_issued_and_live_launcher_anchor(
    w: Any, lm: ModuleType
) -> None:
    spec, evidence, _ = harness.population_run(w.tmp / "ds2")
    bundle = _forged_bundle(spec, evidence)
    kw: dict[str, Any] = {"collector": TRUST, "ledger": trust.ExportLedger()}
    issued = trust.formal_acceptance(spec, bundle, anchor=w.launcher.anchor, **kw)
    assert issued.result == e6.FAIL  # past the anchor check, refused by the grant
    assert not issued.reasons[0].startswith(L_REFUSED)
    bare = object.__new__(lm.LauncherAnchor)  # never issued
    for name, value in (("anchor_id", ANCHOR_ID), ("key", OWNER_KEY), ("_launcher", w.launcher)):
        object.__setattr__(bare, name, value)
    forged = trust.formal_acceptance(spec, bundle, anchor=bare, **kw)
    assert forged.result == e6.FAIL
    assert forged.reasons[0].startswith(L_REFUSED)
    assert "not issued" in forged.reasons[0]
    w.launcher.close()
    closed = trust.formal_acceptance(spec, bundle, anchor=w.launcher.anchor, **kw)
    assert closed.result == e6.FAIL
    assert closed.reasons[0].startswith(L_REFUSED)
    assert "closed" in closed.reasons[0]
    assert "closed" in lm.anchor_problem(w.launcher.anchor)


# ---------------------------------------------------------------- permits (L2)


def test_an_authorized_launch_hands_over_the_verified_inputs(w: Any, lm: ModuleType) -> None:
    launch = w.launcher.launch(w.permit, w.inputs)
    assert w.identity.seen == [launch.identity]  # checked once, before any input
    assert launch.identity == TrustAnchor(V_SHA, w.spec.execution_sha, w.spec.digest)
    assert launch.spec.digest == w.spec.digest
    assert dict(launch.inputs) == w.files
    with pytest.raises(TypeError):
        launch.inputs[EXTRA] = b"x"  # read-only
    assert launch.collector.provenance == "synthetic"
    assert launch.collector.collector_id == "collector-d114"
    assert launch.collector.key.hex() not in repr(launch.subject)
    assert launch.subject.spec is launch.spec
    trust.verify_grant(launch.grant, w.launcher.anchor)
    assert launch.grant.collector_session == launch.collector.session_id


def test_a_missing_or_imitated_permit_is_refused(w: Any, lm: ModuleType) -> None:
    _refused(lm, w, None, "E6_NO_PERMIT")
    _refused(lm, w, SimpleNamespace(**w.permit.__dict__), "not a permit")
    _refused(lm, w, dataclasses.replace(w.permit, spec_digest="0" * 64), "not the owner's")
    other = lm.OwnerAuthority(ANCHOR_ID, b"another-owner-key-of-32-bytes!!!")
    _refused(lm, w, other.sign(w.permit), "not the owner's")  # another owner's key
    _refused(lm, w, dataclasses.replace(w.permit, anchor_id="anchor-other"), "not the owner's")
    elsewhere = lm.OwnerAuthority("anchor-other", OWNER_KEY)  # the same key, another anchor
    _refused(lm, w, elsewhere.sign(w.permit.__class__(**{**w.permit.__dict__,
             "anchor_id": "anchor-other"})), "not the owner's")  # fmt: skip
    for mac in ("0" * 63 + "é", "é" * 64, "A" * 64, "", 7):
        _refused(lm, w, dataclasses.replace(w.permit, mac=mac), "not the owner's")
    w.launcher.launch(w.permit, w.inputs)  # none of these used the launch id


def test_expired_early_and_long_lived_permits_are_refused(w: Any, lm: ModuleType) -> None:
    _refused(lm, w, _permit(w, launch_id="l-exp", not_after_ns=NOW - 1), "expired")
    _refused(lm, w, _permit(w, launch_id="l-early", issued_ns=NOW + 10), "not yet valid")
    long = _permit(
        w,
        launch_id="l-long",
        issued_ns=NOW - 10,
        not_after_ns=NOW - 10 + lm.MAX_PERMIT_LIFETIME_NS + 1,
    )
    _refused(lm, w, long, "lifetime")
    w.now[0] = NOW + HOUR + 1
    _refused(lm, w, w.permit, "expired")


def test_a_revoked_permit_is_refused(w: Any, lm: ModuleType) -> None:
    w.owner.revoke("launch-1")
    _refused(lm, w, w.permit, "revoked")


def test_a_permit_is_used_once_even_when_the_launch_fails(w: Any, lm: ModuleType) -> None:
    w.launcher.launch(w.permit, w.inputs)
    _refused(lm, w, w.permit, "already used")
    failing = _permit(w, launch_id="launch-2")
    w.identity.fail = True
    _refused(lm, w, failing, "not the authorized identity")
    w.identity.fail = False
    _refused(lm, w, failing, "already used")


def test_a_second_launch_during_a_launch_is_refused_at_once(w: Any, lm: ModuleType) -> None:
    w.identity.block = threading.Event()
    done: dict[str, Any] = {}

    def first() -> None:
        try:
            done["launch"] = w.launcher.launch(w.permit, w.inputs)
        except Exception as exc:  # noqa: BLE001 -- kept for the assertion below
            done["error"] = exc

    t = threading.Thread(target=first)
    t.start()
    try:
        assert w.identity.entered.wait(10)
        _refused(lm, w, w.permit, "already used")  # the same permit: never twice
        _refused(lm, w, _permit(w, launch_id="launch-2"), "in progress")  # no waiting
    finally:
        w.identity.block.set()
        t.join(10)
    assert "error" not in done
    assert done["launch"].launch_id == "launch-1"
    w.launcher.launch(_permit(w, launch_id="launch-3"), w.inputs)  # the launcher is free again


def test_a_concurrent_admission_is_refused_without_waiting(w: Any, lm: ModuleType) -> None:
    """Injected with ``sys.monitoring``: the first launch is held INSIDE the
    admission's critical section; a second launch is refused at once."""
    code = lm.TrustedLauncher._admit.__code__
    lines, start = inspect.getsourcelines(lm.TrustedLauncher._admit)
    target = next(start + i for i, text in enumerate(lines) if "self._used.add(" in text)
    entered, release = threading.Event(), threading.Event()
    holder: list[threading.Thread] = []
    mon = sys.monitoring
    tool = next(i for i in range(6) if mon.get_tool(i) is None)
    mon.use_tool_id(tool, "d114-admission")

    def on_line(c: Any, line: int) -> Any:
        if line == target and threading.current_thread() in holder:
            entered.set()
            assert release.wait(10)
        return None

    mon.register_callback(tool, mon.events.LINE, on_line)
    mon.set_local_events(tool, code, mon.events.LINE)
    out: dict[str, Any] = {}
    t = threading.Thread(
        target=lambda: out.setdefault("first", w.launcher.launch(w.permit, w.inputs))
    )
    holder.append(t)
    try:
        t.start()
        assert entered.wait(10)
        _refused(lm, w, _permit(w, launch_id="launch-2"), "admission")
        _refused(lm, w, w.permit, "admission")
    finally:
        release.set()
        t.join(10)
        mon.set_local_events(tool, code, 0)
        mon.register_callback(tool, mon.events.LINE, None)
        mon.free_tool_id(tool)
    assert out["first"].launch_id == "launch-1"
    _refused(lm, w, w.permit, "already used")


# ---------------------------------------------------------------- identity and inputs (L3, L4)


def test_the_code_identity_is_checked_before_any_input(w: Any, lm: ModuleType) -> None:
    w.identity.fail = True
    os.remove(w.inputs / EXTRA)  # a missing input would be refused too -- but later
    _refused(lm, w, w.permit, "not the authorized identity")
    same = w.owner.sign(
        dataclasses.replace(w.permit, launch_id="l-same", approval_commit=w.spec.execution_sha)
    )  # V == E, signed by the owner: still refused
    w.identity.fail = False
    _refused(lm, w, same, "malformed")


def test_the_checkout_identity_is_the_repository_check(w: Any, lm: ModuleType) -> None:
    check = lm.checkout_identity(w.tmp)  # not a repository at all
    with pytest.raises(IdentityError):
        check(TrustAnchor(V_SHA, w.spec.execution_sha, w.spec.digest))
    launcher = _open(lm, w, identity=check)
    try:
        _refused(lm, w, w.permit, "not the authorized identity", launcher)
    finally:
        launcher.close()


def test_the_runspec_must_be_the_authorized_digest(w: Any, lm: ModuleType) -> None:
    other = TrustAnchor(V_SHA, w.spec.execution_sha, "a" * 64)
    _refused(lm, w, _permit(w, launch_id="l-digest", identity=other), "RunSpec")


@pytest.mark.parametrize(
    "change", ["missing", "extra", "changed", "writable", "link", "oversize", "fifo"]
)
def test_the_input_inventory_is_closed_bounded_and_verified(
    w: Any, lm: ModuleType, change: str
) -> None:
    target = w.inputs / EXTRA
    permit = w.permit
    if change == "missing":
        target.unlink()
    elif change == "extra":
        (w.inputs / "unexpected.bin").write_bytes(b"x")
    elif change == "changed":
        os.chmod(target, 0o644)
        target.write_bytes(b'{"note":"other"}')
        os.chmod(target, 0o444)
    elif change == "writable":
        os.chmod(target, 0o644)
    elif change == "link":
        real = w.tmp / "real.json"
        real.write_bytes(target.read_bytes())
        os.chmod(real, 0o444)
        target.unlink()
        target.symlink_to(real)
    elif change == "fifo":
        target.unlink()
        os.mkfifo(target, 0o444)
    else:
        permit = _permit(w, launch_id="l-small", bounds={EXTRA: len(w.files[EXTRA]) - 1})
    expected = {
        "missing": "input notes.json: cannot be opened",
        "extra": "outside the authorized inventory",
        "changed": "input notes.json: not the authorized input",
        "writable": "input notes.json: writable",
        "link": "input notes.json: cannot be opened",
        "oversize": "input notes.json: larger than its authorized bound",
        "fifo": "input notes.json: not a regular file",
    }
    _refused(lm, w, permit, expected[change])


def test_unbounded_empty_or_runspec_less_inventories_are_refused(w: Any, lm: ModuleType) -> None:
    huge = _permit(w, launch_id="l-huge", bounds={EXTRA: lm.MAX_INPUT_BYTES + 1})
    _refused(lm, w, huge, "bound")
    _refused(lm, w, _permit(w, launch_id="l-empty", inputs={}), "inventory")
    _refused(lm, w, _permit(w, launch_id="l-nospec", inputs={EXTRA: w.files[EXTRA]}), "inventory")
    _refused(lm, w, _permit(w, launch_id="l-slash", inputs={**w.files, "a/b": b"x"}), "input name")


def test_each_launch_has_its_own_collector_key_and_session(w: Any, lm: ModuleType) -> None:
    a = w.launcher.launch(w.permit, w.inputs)
    b = w.launcher.launch(_permit(w, launch_id="launch-2"), w.inputs)
    assert a.collector.key != b.collector.key
    assert a.collector.session_id != b.collector.session_id
    assert len(a.collector.key) >= 32


# ---------------------------------------------------------------- export digest, verification (L6)


def _export_dir(w: Any, name: str = "export") -> tuple[Path, str]:
    """D124 (W-C3b): an export directory (one file and its envelope) and the
    digest of its manifest."""
    export = w.tmp / name
    export.mkdir()
    (export / "a.txt").write_bytes(b"synthetic export content")
    return export, fw.write_envelope(export, w.spec, ["a.txt"])


def test_the_export_digest_is_retained_once_for_the_launch(w: Any, lm: ModuleType) -> None:
    """D124 (W-C3b, W62 4.2): the authority computes the digest from the
    export directory; a digest given by the caller is refused (before D124 a
    malformed digest was refused and a well-formed one retained as given)."""
    launch = w.launcher.launch(w.permit, w.inputs)
    with pytest.raises(lm.LaunchRefusedError, match="never by a digest"):
        w.launcher.retain_export(launch, "d" * 64)
    export, digest = _export_dir(w)
    w.launcher.retain_export(launch, export)
    assert w.launcher.ledger.check(w.spec.run_id, digest)
    with pytest.raises(lm.LaunchRefusedError, match="already retained"):
        w.launcher.retain_export(launch, export)
    foreign = dataclasses.replace(launch)
    with pytest.raises(lm.LaunchRefusedError, match="not a launch of this launcher"):
        w.launcher.retain_export(foreign, export)


def test_without_the_replay_no_bundle_is_made_and_the_refusal_is_recorded(
    w: Any, lm: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(trust, "REPLAY_MODULE", "support.e6_no_such_replay")
    launcher = _open(lm, w)
    try:
        launch = launcher.launch(w.permit, w.inputs)
        launcher.retain_export(launch, _export_dir(w)[0])
        with pytest.raises(trust.TrustError, match="no independent replay implementation"):
            launcher.verify(launch, w.tmp / "export")
        ops = [e["op"] for e in lm.verify_record(launcher.record.export(), OWNER_KEY, sealed=False)]
        assert ops[-1] == "verify_refused"
    finally:
        launcher.close()


# ---------------------------------------------------------------- the operation record (L11)


def test_every_operation_and_refusal_is_recorded_and_checkable(w: Any, lm: ModuleType) -> None:
    _refused(lm, w, None, "E6_NO_PERMIT")
    launch = w.launcher.launch(w.permit, w.inputs)
    w.launcher.retain_export(launch, _export_dir(w)[0])
    w.launcher.close()
    data = w.launcher.record.export()
    entries = lm.verify_record(data, OWNER_KEY)
    ops = [e["op"] for e in entries]
    assert ops == ["open", "refused", "launched", "retained", "close"]
    assert "E6_NO_PERMIT" in entries[1]["reason"]
    assert entries[2]["launch_id"] == "launch-1"
    assert entries[2]["collector_key_sha256"] == trust._sha(launch.collector.key)
    assert OWNER_KEY.hex() not in data.decode()
    assert launch.collector.key.hex() not in data.decode()
    lines = data.splitlines(keepends=True)
    with pytest.raises(lm.RecordError):
        lm.verify_record(data, b"another-owner-key-of-32-bytes!!!")
    with pytest.raises(lm.RecordError):
        lm.verify_record(b"".join(lines[:-1]), OWNER_KEY)  # truncated: no close
    with pytest.raises(lm.RecordError):
        lm.verify_record(b"".join([lines[0], lines[2], lines[1], *lines[3:]]), OWNER_KEY)
    changed = json.loads(lines[2])
    changed["launch_id"] = "launch-9"
    with pytest.raises(lm.RecordError):
        lm.verify_record(
            b"".join([*lines[:2], json.dumps(changed).encode() + b"\n", *lines[3:]]), OWNER_KEY
        )
    with pytest.raises(lm.RecordError):
        lm.verify_record(data.replace(b"\n", b"\xff\n", 1), OWNER_KEY)


def test_a_closed_launcher_refuses_everything(w: Any, lm: ModuleType) -> None:
    w.launcher.close()
    _refused(lm, w, w.permit, "closed")
    w.launcher.close()  # idempotent, recorded once
    ops = [e["op"] for e in lm.verify_record(w.launcher.record.export(), OWNER_KEY)]
    assert ops.count("close") == 1


# ---------------------------------------------------------------- MAC form (found in D114)


@pytest.mark.parametrize(
    "mac",
    ["0" * 63 + "\u00e9", "\u00e9" * 64, "\uff10" * 64, "0" * 63 + "\udcff"],
    ids=["last-e-acute", "e-acute", "fullwidth", "surrogate"],
)
def test_a_non_ascii_grant_or_bundle_mac_is_refused_not_raised(tmp_path: Path, mac: str) -> None:
    """As D112/D113: a non-ASCII MAC reached ``hmac.compare_digest`` (TypeError)."""
    spec, evidence, _ = harness.population_run(tmp_path / "ds")
    bundle = _forged_bundle(spec, evidence)
    with pytest.raises(trust.TrustError, match="not authenticated"):
        trust.verify_grant(dataclasses.replace(bundle.grant, mac=mac), SYNTH)
    kw: dict[str, Any] = {"anchor": SYNTH, "collector": TRUST, "ledger": trust.ExportLedger()}
    verdict = trust.formal_acceptance(spec, dataclasses.replace(bundle, mac=mac), **kw)
    assert verdict.result == e6.FAIL
    assert "not authenticated" in verdict.reasons[0]
