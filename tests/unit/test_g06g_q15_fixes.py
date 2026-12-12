"""G06g: the fixes of Q15 (the review of G08b and G06f).

Decision 1 (Q15 2-2, 2-3, 2-4): the mark folder's parent is the real one (``..``
of the opened folder), a path with ``..`` is refused, a sticky parent must belong
to P1 or root. Decision 2 (Q15 3-2): a secret of fewer than two kinds of characters
(once squeezed) is not registered, in G05 and in G08. Decision 3 (Q15 4-3): the
mark's version is under the MAC, and only version 1 is read.

Synthetic data only. The doc is ``docs/reviews/G06G_Q15_FIXES.md``.
"""

from __future__ import annotations

import json
import os
import stat
import threading
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Any

import pytest

from agent_core.adapters import spend_checkpoint_file as scf
from agent_core.adapters.spend_checkpoint_file import CheckpointFileError, SpendCheckpointFile
from agent_core.safety import sag_checks as sag
from agent_core.safety.sag_checks import SagRefusedError
from agent_core.spend import checkpoint as spend_checkpoint
from agent_core.spend.checkpoint import read_checkpoint
from agent_core.spend.errors import SpendIntegrityError
from agent_core.spend.ledger import LedgerStart, SpendLedger
from agent_core.spend.signer import HmacSha256Signer
from agent_core_egress import inspector as g05i
from pre3a_support.spend_fakes import FakeSpendStore

KEY = b"k" * 32
LEDGER_ID = "ledger-a"
DEC = "2026-12"
OPEN = 0o777  # a parent every user may write in: the case under test
STICKY = 0o1777  # the same, sticky


def _reason(fn: Callable[[], object]) -> str:
    with pytest.raises(CheckpointFileError) as exc:
        fn()
    return exc.value.reason


def _private_dir(parent: Path, name: str = "p1") -> Path:
    d = parent / name
    d.mkdir(mode=0o700)
    os.chmod(d, 0o700)
    return d


def _parent(tmp_path: Path, mode: int = 0o700) -> Path:
    parent = tmp_path / "parent"
    parent.mkdir()
    os.chmod(parent, mode)
    return parent


class _Os:
    """The adapter's ``os``: the real one, but for the names given."""

    def __init__(self, **names: object) -> None:
        self._names = names

    def __getattr__(self, name: str) -> object:
        if name in self._names:
            return self._names[name]
        return getattr(os, name)


def _with_uid(info: os.stat_result, uid: int) -> os.stat_result:
    fields = list(info[:10])
    fields[4] = uid  # st_uid
    return os.stat_result(fields)


# ================================================================== 1. the real parent


def test_q15_2_2_a_relative_path_is_checked_against_the_real_parent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    parent = _parent(tmp_path)
    d = _private_dir(parent)
    SpendCheckpointFile(d / "mark.json").save(b"one")
    os.chmod(parent, OPEN)
    monkeypatch.chdir(d)
    f = SpendCheckpointFile(Path("mark.json"))
    try:
        assert _reason(f.load) == "PARENT_NOT_PRIVATE"
        assert _reason(partial(f.save, b"two")) == "PARENT_NOT_PRIVATE"
    finally:
        os.chmod(parent, 0o700)
    assert f.load() == b"one"


@pytest.mark.parametrize("parent_mode", [0o700, OPEN])
def test_q15_2_2_a_path_with_dot_dot_is_refused(tmp_path: Path, parent_mode: int) -> None:
    parent = _parent(tmp_path)
    d = _private_dir(parent)
    _private_dir(d, "sub")
    SpendCheckpointFile(d / "mark.json").save(b"one")
    os.chmod(parent, parent_mode)
    f = SpendCheckpointFile(d / "sub" / ".." / "mark.json")
    try:
        assert _reason(f.load) == "BAD_PATH"
        assert _reason(partial(f.save, b"two")) == "BAD_PATH"
    finally:
        os.chmod(parent, 0o700)
    assert SpendCheckpointFile(d / "mark.json").load() == b"one"


def test_a_parent_reached_through_a_symlink_is_the_real_one(tmp_path: Path) -> None:
    parent = _parent(tmp_path, 0o700)
    d = _private_dir(parent)
    SpendCheckpointFile(d / "mark.json").save(b"one")
    closed = tmp_path / "closed"
    closed.mkdir(mode=0o700)
    (closed / "link").symlink_to(parent)
    f = SpendCheckpointFile(closed / "link" / "p1" / "mark.json")
    assert f.load() == b"one"
    os.chmod(parent, OPEN)
    try:
        assert _reason(f.load) == "PARENT_NOT_PRIVATE"
    finally:
        os.chmod(parent, 0o700)


def _sticky_parent_owned_by(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, uid: int, mode: int = 0o1777
) -> SpendCheckpointFile:
    parent = _parent(tmp_path)
    f = SpendCheckpointFile(_private_dir(parent) / "mark.json")
    f.save(b"one")
    os.chmod(parent, mode)
    real = os.stat(parent)

    def fake_stat(path: Any, *args: Any, **kwargs: Any) -> os.stat_result:
        info = os.stat(path, *args, **kwargs)
        if (info.st_dev, info.st_ino) == (real.st_dev, real.st_ino):
            return _with_uid(info, uid)
        return info

    monkeypatch.setattr(scf, "os", _Os(stat=fake_stat))
    return f


def test_q15_2_3_a_sticky_parent_of_another_uid_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    f = _sticky_parent_owned_by(tmp_path, monkeypatch, os.geteuid() + 1)
    assert _reason(f.load) == "PARENT_NOT_PRIVATE"
    assert _reason(partial(f.save, b"two")) == "PARENT_NOT_PRIVATE"


@pytest.mark.parametrize("mode", [0o1777, 0o1755])
def test_a_sticky_parent_of_another_uid_is_refused_whatever_its_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: int
) -> None:
    f = _sticky_parent_owned_by(tmp_path, monkeypatch, os.geteuid() + 1, mode)
    assert _reason(f.load) == "PARENT_NOT_PRIVATE"


def test_a_sticky_parent_of_p1_is_taken(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    f = _sticky_parent_owned_by(tmp_path, monkeypatch, os.geteuid())
    assert f.load() == b"one"
    f.save(b"two")
    assert f.load() == b"two"


def test_a_sticky_parent_of_root_is_taken(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    f = _sticky_parent_owned_by(tmp_path, monkeypatch, 0)
    assert f.load() == b"one"


P1_UID = 4242  # a P1 that is not root, so P1 and root differ under both UIDs


@pytest.mark.parametrize(("owner", "taken"), [(P1_UID, True), (0, True), (P1_UID + 1, False)])
def test_a_sticky_parent_is_taken_from_p1_or_root_only_when_p1_is_not_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, owner: int, taken: bool
) -> None:
    """Added after the dev pass of the mutants (K04, K05): run as root, P1 is root."""
    parent = _parent(tmp_path)
    f = SpendCheckpointFile(_private_dir(parent) / "mark.json")
    f.save(b"one")
    os.chmod(parent, STICKY)
    real = os.stat(parent)

    def fake_stat(path: Any, *args: Any, **kwargs: Any) -> os.stat_result:
        info = os.stat(path, *args, **kwargs)
        if (info.st_dev, info.st_ino) == (real.st_dev, real.st_ino):
            return _with_uid(info, owner)
        return info

    def fstat(fd: int) -> os.stat_result:
        return _with_uid(os.fstat(fd), P1_UID)  # the folder and the file are P1's

    monkeypatch.setattr(scf, "os", _Os(stat=fake_stat, fstat=fstat, geteuid=lambda: P1_UID))
    if taken:
        assert f.load() == b"one"
    else:
        assert _reason(f.load) == "PARENT_NOT_PRIVATE"


@pytest.mark.parametrize("mode", [0o600, 0o644])
def test_a_file_in_the_mark_folders_place_is_unavailable(tmp_path: Path, mode: int) -> None:
    """A file is not a folder, whatever its mode (it is not looked at as a folder)."""
    place = _parent(tmp_path) / "p1"
    place.write_bytes(b"")
    os.chmod(place, mode)
    f = SpendCheckpointFile(place / "mark.json")
    assert _reason(f.load) == "DIR_UNAVAILABLE"
    assert _reason(partial(f.save, b"one")) == "DIR_UNAVAILABLE"


def test_a_fifo_in_the_mark_folders_place_is_refused_at_once(tmp_path: Path) -> None:
    """Added after the dev pass of the mutants (K15): the folder is opened with
    ``O_DIRECTORY``, so a FIFO in its place does not make the open wait for a writer."""
    place = _parent(tmp_path) / "p1"
    os.mkfifo(place, 0o600)
    f = SpendCheckpointFile(place / "mark.json")
    box: dict[str, object] = {}

    def load() -> None:
        try:
            box["result"] = f.load()
        except CheckpointFileError as exc:
            box["result"] = exc.reason

    worker = threading.Thread(target=load, daemon=True)
    worker.start()
    worker.join(2.0)
    if worker.is_alive():
        try:  # let the waiting open go, so the test does not hang
            fd = os.open(place, os.O_WRONLY | os.O_NONBLOCK)
            os.close(fd)
        except OSError:
            pass
        worker.join(5.0)
        pytest.fail("the load waited for a writer")
    assert box["result"] == "DIR_UNAVAILABLE"


def test_q15_2_4_a_closed_parent_of_another_uid_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """G10 (G06g-add1) changed this expectation: G06g pinned the limit here (the
    load was taken; the owner was a deployment condition). The owner is now asked
    of a parent that is not sticky too. More in ``test_g10_add1_parent_owner.py``."""
    f = _sticky_parent_owned_by(tmp_path, monkeypatch, os.geteuid() + 1, 0o755)
    assert _reason(f.load) == "PARENT_NOT_PRIVATE"
    assert _reason(partial(f.save, b"two")) == "PARENT_NOT_PRIVATE"


def test_the_mark_folder_is_checked_on_the_folder_opened(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    f = SpendCheckpointFile(_private_dir(_parent(tmp_path)) / "mark.json")
    f.save(b"one")

    def fstat(fd: int) -> os.stat_result:
        info = os.fstat(fd)
        return _with_uid(info, info.st_uid + 1) if stat.S_ISDIR(info.st_mode) else info

    monkeypatch.setattr(scf, "os", _Os(fstat=fstat))
    assert _reason(f.load) == "DIR_NOT_PRIVATE"
    assert _reason(partial(f.save, b"two")) == "DIR_NOT_PRIVATE"


def test_a_mark_folder_that_is_a_symlink_is_still_refused(tmp_path: Path) -> None:
    d = _private_dir(_parent(tmp_path))
    link = tmp_path / "parent" / "link"
    link.symlink_to(d)
    f = SpendCheckpointFile(link / "mark.json")
    assert _reason(f.load) == "DIR_UNAVAILABLE"
    assert _reason(partial(f.save, b"one")) == "DIR_UNAVAILABLE"


# ================================================================== 2. weak secrets

WEAK = {
    "common-words": "synthetic-evidence",
    "upper-only": "SYNTHETICEVIDENCE",
    "digits-only": "12345678",
    "dashed-lower": "abcd-efgh",
    "separators-not-a-kind": "abc-def-ghi",
    "kana-only": "パスワードパスワード",
}
STRONG = {
    "lower-digit": "abcd1234",
    "upper-lower": "ABCDefgh",
    "dashed-upper-lower": "abcd-EFGH",
    "lower-other": "abcdefg#",
    "words-and-digits": "pass word value0123",
}


@pytest.mark.parametrize("secret", list(WEAK.values()), ids=list(WEAK))
def test_q15_3_2_a_secret_of_one_kind_of_characters_is_not_registered(secret: str) -> None:
    with pytest.raises(ValueError, match="SECRET_TOO_WEAK"):
        g05i.fingerprint(secret, KEY)
    with pytest.raises(SagRefusedError, match="SECRET_TOO_WEAK"):
        sag.fingerprint(secret, KEY)


@pytest.mark.parametrize("secret", list(STRONG.values()), ids=list(STRONG))
def test_a_secret_of_two_kinds_of_characters_is_registered(secret: str) -> None:
    for fingerprint in (g05i.fingerprint, sag.fingerprint):
        registration = fingerprint(secret, KEY)
        assert registration.split(":")[0] == str(len(secret.replace(" ", "").replace("-", "")))


def test_a_short_secret_is_still_too_short_before_it_is_weak() -> None:
    with pytest.raises(ValueError, match="SECRET_TOO_SHORT"):
        g05i.fingerprint("abc", KEY)
    with pytest.raises(SagRefusedError, match="SECRET_TOO_SHORT"):
        sag.fingerprint("abc", KEY)


# ================================================================== 3. the version under the MAC

_DOMAIN = b"agent-core/v1/spend-ledger/checkpoint\x00"


def _canonical(obj: object) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                      allow_nan=False).encode("ascii")  # fmt: skip


def _p1() -> HmacSha256Signer:
    return HmacSha256Signer(key=b"k" * 32, key_id="spend-test-1")


def _owner() -> HmacSha256Signer:
    return HmacSha256Signer(key=b"o" * 32, key_id="owner-1")


def _body() -> dict[str, Any]:
    store = FakeSpendStore()
    ledger = SpendLedger(
        store=store,
        signer=_p1(),
        owner_verifier=_owner(),
        ledger_id=LEDGER_ID,
        start=LedgerStart.first(),
    )
    ledger.open_envelope(envelope_id=f"env-a-{DEC}", env_id="env-a", month=DEC,
                         amount=10_000, monthly_cap=10_000)  # fmt: skip
    ledger.allocate(alloc_id="alloc-1", run_plan_id="plan-1", run_id="run-1",
                    env_id="env-a", month=DEC, amount_max=100)  # fmt: skip
    body: dict[str, Any] = ledger.state().to_checkpoint_body()
    return body


def _sealed(v: int, body: dict[str, Any], message: bytes) -> bytes:
    mac = _p1().sign(message)
    return _canonical({"v": v, "body": body, "mac": mac.model_dump(mode="json")})


def _read(data: bytes) -> str:
    with pytest.raises(SpendIntegrityError) as exc:
        read_checkpoint(data, _p1(), owner_verifier=_owner(), ledger_id=LEDGER_ID)
    return exc.value.reason


def test_q15_4_3_a_mark_of_version_two_sealed_with_the_key_is_refused() -> None:
    body = _body()
    data = _sealed(2, body, _DOMAIN + _canonical({"body": body, "v": 2}))
    assert _read(data) == "CHECKPOINT_BROKEN"


def test_a_mark_whose_mac_covers_the_body_only_is_refused() -> None:
    body = _body()
    data = _sealed(1, body, _DOMAIN + _canonical(body))  # the form before G06g
    assert _read(data) == "CHECKPOINT_SIGNATURE"


def test_a_mark_whose_version_was_changed_after_sealing_is_refused() -> None:
    body = _body()
    good = _sealed(1, body, _DOMAIN + _canonical({"body": body, "v": 1}))
    doc = json.loads(good)
    doc["v"] = 2
    assert _read(_canonical(doc)) == "CHECKPOINT_BROKEN"


def test_the_mac_covers_the_version_and_the_body() -> None:
    body = _body()
    message = spend_checkpoint.checkpoint_message(1, body)
    assert message == _DOMAIN + _canonical({"body": body, "v": 1})
    assert message != spend_checkpoint.checkpoint_message(2, body)
    data = spend_checkpoint.seal_checkpoint(body, _p1())
    assert json.loads(data)["v"] == 1
    state = read_checkpoint(data, _p1(), owner_verifier=_owner(), ledger_id=LEDGER_ID)
    assert state.head_seq == body["head_seq"]
