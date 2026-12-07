"""D116 (Q01): the trusted launcher (``support.e6_launcher``) and the approval MAC.

1. Q01-F1: a ``Permit`` of the exact type could carry any ``Mapping`` as its
   input inventory. The MAC was computed over what ``Permit.body()`` read once,
   while the shape check and the reads read ``items()`` again: a Mapping that
   showed the signed inventory first and another later launched an input the
   owner never authorized. Now every field is checked by exact type, the
   inventory is copied ONCE into a dict, the MAC is computed over that copy and
   only the copy is used afterwards; the ``launched`` row names every input's
   digest.
2. Q01-F3: ``verify_signature`` passed a non-ASCII ``owner_mac`` of a
   ``SignedApproval`` built without validation to ``hmac.compare_digest``
   (``TypeError``). Now it is ``ApprovalRejectedError(FORGED)``.
3. Q01-F4: the record check was semantic only: a duplicated key, another key
   order or white space, and CRLF passed. Now each line must be the canonical
   encoding of what it holds; duplicated keys and ``\\r`` are refused.
4. Q01-F5: the record had no session and no time: another launcher's record
   under the same key passed in place of this one. Now the ``open`` row holds a
   random session id the owner can check, and every row a time.
5. Q01-F6: refusals after authentication did not name the launch or the
   permit; a ``BaseException`` while preparing consumed the permit without a
   row naming it; an identity check raising other than ``IdentityError``
   escaped as itself. Now all three are recorded / wrapped.
6. Q01-F7: the anchor carried the owner key itself, so whoever held the anchor
   (formal acceptance) could sign permits. Now keys are derived per use (HKDF,
   RFC 5869): the anchor holds the bundle key only; permits are signed with
   the permit key, the record with the record key; the launcher keeps no owner
   key.
7. Q01-F8: the account names follow W50 1.1 (``agentcore-e6-*``).
8. Q01-F2 (L1-g): the key owner check is killed here by a descriptor double
   (``os.fstat``) on both UIDs; the real chown form needs root (``privileged``)
   and is stage 3.
"""

from __future__ import annotations

import dataclasses
import hashlib
import hmac
import json
import os
import threading
from collections.abc import Iterator, Mapping
from pathlib import Path
from types import MappingProxyType, SimpleNamespace
from typing import Any

import pytest

from agent_core.safety import approval
from agent_core.types.errors import ApprovalRejectedError
from agent_core.types.safety import ApprovalReason, SecretKey, SignedApproval
from support import e6_harness as harness
from support import e6_launcher as lm
from support import e6_trust as trust
from support import safety_world as sw
from support import supervisor_world as dsw
from support.e6_identity import IdentityError, TrustAnchor
from support.e6_observations import ObservationError, encode

V_SHA = "f" * 40
NOW = 1_000_000_000_000
HOUR = 3600 * 10**9
OWNER_KEY = bytes(range(32))
ANCHOR_ID = "anchor-d116"
HARNESS = 65534 if os.geteuid() != 65534 else 65533
EXTRA = "notes.json"


class _Identity:
    def __init__(self) -> None:
        self.raise_: BaseException | None = None
        self.hook: Any = None

    def __call__(self, anchor: TrustAnchor) -> None:
        if self.hook is not None:
            self.hook()
        if self.raise_ is not None:
            raise self.raise_


def _store(root: Path, key: bytes = OWNER_KEY) -> Path:
    root.mkdir(mode=0o700, parents=True)
    path = root / "owner.key"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        os.write(fd, key)
    finally:
        os.close(fd)
    os.chmod(path, 0o400)
    return path


def _open(s: SimpleNamespace, **kw: Any) -> Any:
    root = s.tmp / f"evidence-{len(list(s.tmp.glob('evidence-*')))}"
    root.mkdir(mode=0o700)
    args: dict[str, Any] = {
        "anchor_id": ANCHOR_ID, "harness_uid": HARNESS, "identity": s.identity,
        "is_revoked": s.owner.is_revoked, "clock_ns": lambda: s.now[0],
        "record_key": dsw.DS_KEY, "evidence_root": root, "p1_root": s.p1_root,
        "run_units": lambda launch_id: dict(s.units),
    }  # fmt: skip
    args.update(kw)
    return lm.TrustedLauncher.open(s.key_path, **args)


@pytest.fixture
def w(tmp_path: Path) -> Iterator[SimpleNamespace]:
    spec, _, _ = harness.population_run(tmp_path / "ds")
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    files = {lm.RUNSPEC_INPUT: trust.runspec_input(spec), EXTRA: b'{"note":"synthetic"}'}
    for name, content in files.items():
        (inputs / name).write_bytes(content)
        os.chmod(inputs / name, 0o444)
    s = SimpleNamespace(
        tmp=tmp_path, spec=spec, inputs=inputs, files=files, now=[NOW],
        owner=lm.OwnerAuthority(ANCHOR_ID, OWNER_KEY), identity=_Identity(),
        key_path=_store(tmp_path / "authority"), p1_root=tmp_path / "p1-homes",
        units={"p1": "inactive", "p2": "inactive"},
    )  # fmt: skip
    s.p1_root.mkdir(mode=0o700)
    s.launcher = _open(s)
    s.permit = _permit(s)
    yield s
    s.launcher.close()


def _permit(s: SimpleNamespace, **kw: Any) -> Any:
    args: dict[str, Any] = {
        "launch_id": "launch-1", "issued_ns": NOW - 10, "not_after_ns": NOW + HOUR,
        "identity": TrustAnchor(V_SHA, s.spec.execution_sha, s.spec.digest),
        "collector_id": "collector-d116", "provenance": "synthetic", "inputs": s.files,
    }  # fmt: skip
    args.update(kw)
    return s.owner.authorize(**args)


def _rows(s: SimpleNamespace, *, sealed: bool = False) -> tuple[dict[str, Any], ...]:
    return lm.verify_record(s.launcher.record.export(), OWNER_KEY, sealed=sealed)


# ---------------------------------------------------------------- F1: one copy of the inventory


class _Shifting(Mapping[str, Any]):
    """Shows the signed inventory to the first ``items()`` and another later
    (Q01 ``x``: ``shifting-inventory-permit``)."""

    def __init__(self, first: dict[str, Any], later: dict[str, Any]) -> None:
        self._first, self._later, self.reads = first, later, 0

    def _now(self) -> dict[str, Any]:
        self.reads += 1
        return self._first if self.reads == 1 else self._later

    def __getitem__(self, key: str) -> Any:
        return self._now()[key] if self.reads else self._first[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._now())

    def __len__(self) -> int:
        return len(self._first)

    def items(self) -> Any:
        return self._now().items()


def _shifting_permit(w: SimpleNamespace) -> tuple[Any, bytes]:
    unauthorized = b"NOT-AUTHORIZED"
    (w.inputs / "data.bin").write_bytes(unauthorized)
    os.chmod(w.inputs / "data.bin", 0o444)
    signed = dict(w.permit.inputs)
    later = {
        **{k: v for k, v in signed.items() if k != EXTRA},
        "data.bin": lm.InputEntry(hashlib.sha256(unauthorized).hexdigest(), len(unauthorized)),
    }
    os.unlink(w.inputs / EXTRA)
    shifting = _Shifting(signed, later)
    forged = lm.Permit(**{**w.permit.__dict__, "inputs": shifting})
    return forged, unauthorized


def test_f1_a_shifting_inventory_launches_nothing_unauthorized(w: Any) -> None:
    forged, _unauthorized = _shifting_permit(w)
    with pytest.raises(lm.LaunchRefusedError, match="input inventory"):
        w.launcher.launch(forged, w.inputs)
    assert not any(e["op"] == "launched" for e in _rows(w))


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("anchor_id", type("S", (str,), {})(ANCHOR_ID)),
        ("launch_id", type("S", (str,), {})("launch-1")),
        ("approval_commit", None),
        ("execution_sha", b"e" * 40),
        ("spec_digest", 7),
        ("collector_id", type("S", (str,), {})("collector-d116")),
        ("provenance", None),
        ("mac", type("S", (str,), {})("0" * 64)),
        ("issued_ns", True),
        ("issued_ns", float(NOW - 10)),
        ("not_after_ns", type("I", (int,), {})(NOW + HOUR)),
    ],
)
def test_f1_every_field_is_checked_by_exact_type(w: Any, field: str, value: Any) -> None:
    permit = lm.Permit(**{**w.permit.__dict__, field: value})
    with pytest.raises(lm.LaunchRefusedError, match=f"the permit's {field} is not"):
        w.launcher.launch(permit, w.inputs)


class _DictChild(dict[str, Any]):
    pass


@pytest.mark.parametrize(
    "make",
    [
        lambda d: _DictChild(d),
        lambda d: _Shifting(d, d),
        lambda d: tuple(d.items()),
        lambda d: dict.fromkeys([1], next(iter(d.values()))),  # a name that is not a str
        lambda d: {k: dataclasses.astuple(v) for k, v in d.items()},
        lambda d: {
            k: lm.InputEntry(type("S", (str,), {})(v.sha256), v.max_bytes) for k, v in d.items()
        },
        lambda d: {k: lm.InputEntry(v.sha256, True) for k, v in d.items()},
    ],
    ids=["dict-child", "mapping", "tuple", "int-key", "tuple-entry", "str-child-sha", "bool-bound"],
)
def test_f1_the_inventory_is_a_dict_or_a_mapping_proxy_of_exact_entries(w: Any, make: Any) -> None:
    permit = lm.Permit(**{**w.permit.__dict__, "inputs": make(dict(w.permit.inputs))})
    with pytest.raises(lm.LaunchRefusedError, match="input inventory"):
        w.launcher.launch(permit, w.inputs)


def test_f1_a_plain_dict_inventory_signed_by_the_owner_launches(w: Any) -> None:
    plain = lm.Permit(**{**w.permit.__dict__, "inputs": dict(w.permit.inputs)})
    launch = w.launcher.launch(plain, w.inputs)
    assert set(launch.inputs) == set(w.files)


def test_f1_the_inventory_is_read_once_and_the_copy_is_used(w: Any) -> None:
    """A dict of the owner's inventory changed while the identity check runs:
    the launcher uses its copy (the change neither adds nor drops an input)."""
    inventory = dict(w.permit.inputs)
    permit = lm.Permit(**{**w.permit.__dict__, "inputs": inventory})
    unauthorized = b"NOT-AUTHORIZED"
    (w.inputs / "data.bin").write_bytes(unauthorized)
    os.chmod(w.inputs / "data.bin", 0o444)

    def change() -> None:
        inventory["data.bin"] = lm.InputEntry(
            hashlib.sha256(unauthorized).hexdigest(), len(unauthorized)
        )

    w.identity.hook = change
    with pytest.raises(lm.LaunchRefusedError, match="outside the authorized inventory"):
        w.launcher.launch(permit, w.inputs)


class _ReadOnce(Mapping[str, Any]):
    """Shows ``first`` to the first read (iteration and the look-ups that
    follow it) and ``later`` to every read after."""

    def __init__(self, first: dict[str, Any], later: dict[str, Any]) -> None:
        self._first, self._later, self.reads = first, later, 0

    def _now(self) -> dict[str, Any]:
        return self._first if self.reads <= 1 else self._later

    def __iter__(self) -> Iterator[str]:
        self.reads += 1
        return iter(self._now())

    def __getitem__(self, key: str) -> Any:
        return self._now()[key]

    def __len__(self) -> int:
        return len(self._now())


def test_f1_the_mac_is_computed_over_the_one_copy(w: Any) -> None:
    """A mapping proxy over an inventory that changes after its first read:
    the MAC is checked over the copy of that read, and only the copy is used
    after (a MAC over the permit itself would read the inventory again)."""
    signed = dict(w.permit.inputs)
    later = {k: lm.InputEntry(v.sha256, v.max_bytes + 1) for k, v in signed.items()}
    shifting = _ReadOnce(signed, later)
    permit = lm.Permit(**{**w.permit.__dict__, "inputs": MappingProxyType(shifting)})
    launch = w.launcher.launch(permit, w.inputs)
    assert shifting.reads == 1
    assert set(launch.inputs) == set(signed)
    (row,) = [e for e in _rows(w) if e["op"] == "launched"]
    assert json.loads(row["inputs"]) == {k: v.sha256 for k, v in signed.items()}


@pytest.mark.parametrize("at_ns", ["missing", True, "1"])
def test_f5_an_authentic_row_without_an_int_time_is_refused(at_ns: Any) -> None:
    """A row the record key authenticates but without an int ``at_ns``."""
    key = lm.derive_keys(OWNER_KEY).record
    entry: dict[str, Any] = {"op": "open", "seq": 0, "prev": "", "session": "a" * 32}
    if at_ns != "missing":
        entry["at_ns"] = at_ns
    mac = hmac.new(key, lm._RECORD_DOMAIN + encode(entry), hashlib.sha256).hexdigest()
    data = json.dumps({**entry, "mac": mac}, sort_keys=True, separators=(",", ":")).encode() + b"\n"
    with pytest.raises(lm.RecordError, match="has no time"):
        lm.verify_record(data, OWNER_KEY, sealed=False)


def test_f1_the_launched_row_names_every_input_digest(w: Any) -> None:
    w.launcher.launch(w.permit, w.inputs)
    (row,) = [e for e in _rows(w) if e["op"] == "launched"]
    assert json.loads(row["inputs"]) == {
        name: hashlib.sha256(data).hexdigest() for name, data in w.files.items()
    }
    assert row["inputs"] == json.dumps(json.loads(row["inputs"]), sort_keys=True,
                                       separators=(",", ":"))  # fmt: skip


# ---------------------------------------------------------------- F3: verify_signature


def _unvalidated(mac: object) -> SignedApproval:
    """A ``SignedApproval`` built without validation (``model_construct``):
    the type's pattern never ran on ``owner_mac``."""
    return SignedApproval.model_construct(
        approval=sw.approval("sha256:" + "a" * 64),
        owner_mac=mac,  # type: ignore[arg-type]  # the point: not validated
    )


@pytest.mark.parametrize(
    "mac",
    ["0" * 64 + "é", "é" + "0" * 64, "0" * 63 + "é", "A" * 64, "0" * 64 + "\n", ""],
)
def test_f3_a_malformed_owner_mac_is_forged_not_a_type_error(mac: str) -> None:
    with pytest.raises(ApprovalRejectedError) as caught:
        approval.verify_signature(SecretKey(b"k" * 32), _unvalidated(mac))
    assert caught.value.reasons == (ApprovalReason.FORGED,)


@pytest.mark.parametrize("mac", [b"0" * 64, None, 0, type("S", (str,), {})("0" * 64)])
def test_f3_a_non_str_owner_mac_is_forged(mac: object) -> None:
    with pytest.raises(ApprovalRejectedError) as caught:
        approval.verify_signature(SecretKey(b"k" * 32), _unvalidated(mac))
    assert caught.value.reasons == (ApprovalReason.FORGED,)


def test_f3_the_owners_mac_still_verifies() -> None:
    key = SecretKey(b"k" * 32)
    signed = approval.OwnerApprovalChannel(key).approve(sw.approval("sha256:" + "a" * 64))
    assert approval.verify_signature(key, signed) == signed.approval


# ---------------------------------------------------------------- F4: canonical lines


def _closed_record(w: Any) -> bytes:
    w.launcher.launch(w.permit, w.inputs)
    w.launcher.close()
    return bytes(w.launcher.record.export())


def test_f4_the_canonical_record_verifies(w: Any) -> None:
    data = _closed_record(w)
    assert [e["op"] for e in lm.verify_record(data, OWNER_KEY)] == ["open", "launched", "close"]


def _replace_line(data: bytes, n: int, new: bytes) -> bytes:
    lines = data.splitlines(keepends=True)
    lines[n] = new
    return b"".join(lines)


def test_f4_a_duplicated_key_is_refused(w: Any) -> None:
    data = _closed_record(w)
    line = data.splitlines()[1]
    forged = b'{"op":"refused",' + line[1:] + b"\n"
    with pytest.raises(lm.RecordError, match="duplicated key"):
        lm.verify_record(_replace_line(data, 1, forged), OWNER_KEY)


@pytest.mark.parametrize("how", ["spaces", "order", "crlf", "escaped", "trailing"])
def test_f4_a_line_that_is_not_canonical_is_refused(w: Any, how: str) -> None:
    data = _closed_record(w)
    obj = json.loads(data.splitlines()[1])
    new = {
        "spaces": json.dumps(obj, sort_keys=True).encode() + b"\n",
        "order": json.dumps(dict(reversed(list(obj.items()))), separators=(",", ":")).encode()
        + b"\n",
        "crlf": json.dumps(obj, sort_keys=True, separators=(",", ":")).encode() + b"\r\n",
        "escaped": json.dumps(obj, sort_keys=True, separators=(",", ":"))
        .replace('"op"', '"\\u006fp"')
        .encode()
        + b"\n",
        "trailing": json.dumps(obj, sort_keys=True, separators=(",", ":")).encode() + b" \n",
    }[how]
    with pytest.raises(lm.RecordError):
        lm.verify_record(_replace_line(data, 1, new), OWNER_KEY)


def test_f4_a_carriage_return_anywhere_is_refused(w: Any) -> None:
    data = _closed_record(w)
    with pytest.raises(lm.RecordError, match="carriage return"):
        lm.verify_record(data[:-1] + b"\r\n", OWNER_KEY)


# ---------------------------------------------------------------- F5: session and time


def test_f5_the_open_row_has_a_random_session_and_every_row_a_time(w: Any) -> None:
    other = _open(w)
    try:
        assert w.launcher.record.session != other.record.session
        rows = _rows(w)
        assert rows[0]["op"] == "open"
        assert rows[0]["session"] == w.launcher.record.session
        assert len(rows[0]["session"]) == 32
        int(rows[0]["session"], 16)
        w.now[0] = NOW + 5
        w.launcher.launch(w.permit, w.inputs)
        rows = _rows(w)
        assert [type(e["at_ns"]) for e in rows] == [int] * len(rows)
        assert rows[-1]["at_ns"] == NOW + 5
    finally:
        other.close()


def test_f5_another_launchers_record_under_the_same_key_is_refused(w: Any) -> None:
    other = _open(w)
    other.close()
    w.launcher.close()
    data = bytes(w.launcher.record.export())
    session = w.launcher.record.session
    assert lm.verify_record(data, OWNER_KEY, session=session)
    with pytest.raises(lm.RecordError, match="session"):
        lm.verify_record(bytes(other.record.export()), OWNER_KEY, session=session)


# ---------------------------------------------------------------- F6: refusal rows and interrupts


@pytest.mark.parametrize("case", ["used", "revoked", "expired", "early", "lifetime", "shape"])
def test_f6_an_authenticated_refusal_names_the_launch_and_the_permit(w: Any, case: str) -> None:
    permit = w.permit
    if case == "used":
        w.launcher.launch(permit, w.inputs)
    elif case == "revoked":
        w.owner.revoke("launch-1")
    elif case == "expired":
        w.now[0] = NOW + 2 * HOUR
    elif case == "early":
        w.now[0] = NOW - 100
    elif case == "lifetime":
        permit = _permit(w, not_after_ns=NOW + lm.MAX_PERMIT_LIFETIME_NS + 1)
    else:
        permit = _permit(w, inputs={EXTRA: b"x"})  # no RunSpec
    with pytest.raises(lm.LaunchRefusedError):
        w.launcher.launch(permit, w.inputs)
    row = _rows(w)[-1]
    assert row["op"] == "refused"
    assert row["launch_id"] == "launch-1"
    assert row["permit_mac"] == permit.mac


def test_f6_an_unauthenticated_refusal_names_nothing_of_the_permit(w: Any) -> None:
    forged = lm.Permit(**{**w.permit.__dict__, "mac": "0" * 64})
    with pytest.raises(lm.LaunchRefusedError):
        w.launcher.launch(forged, w.inputs)
    row = _rows(w)[-1]
    assert row["op"] == "refused"
    assert "launch_id" not in row
    assert "permit_mac" not in row


@pytest.mark.parametrize("exc", [KeyboardInterrupt(), SystemExit(3)])
def test_f6_an_interrupt_while_preparing_is_recorded_then_raised(
    w: Any, exc: BaseException
) -> None:
    w.identity.raise_ = exc
    with pytest.raises(type(exc)):
        w.launcher.launch(w.permit, w.inputs)
    row = _rows(w)[-1]
    assert row["op"] == "interrupted"
    assert row["launch_id"] == "launch-1"
    assert row["permit_mac"] == w.permit.mac
    assert type(exc).__name__ in row["reason"]
    w.identity.raise_ = None
    with pytest.raises(lm.LaunchRefusedError, match="already used"):
        w.launcher.launch(w.permit, w.inputs)  # consumed: one launch per permit


def test_f6_an_interrupt_in_admission_is_recorded_then_raised(w: Any) -> None:
    def interrupt(launch_id: str) -> bool:
        raise KeyboardInterrupt

    launcher = _open(w, is_revoked=interrupt)
    try:
        with pytest.raises(KeyboardInterrupt):
            launcher.launch(w.permit, w.inputs)
        row = lm.verify_record(launcher.record.export(), OWNER_KEY, sealed=False)[-1]
        assert row["op"] == "interrupted"
        assert row["launch_id"] == "launch-1"
    finally:
        launcher.close()


@pytest.mark.parametrize("exc", [RuntimeError("boom"), OSError(5, "io"), ValueError("v")])
def test_f6_an_identity_check_failure_is_a_launch_refusal(w: Any, exc: Exception) -> None:
    w.identity.raise_ = exc
    with pytest.raises(lm.LaunchRefusedError, match=type(exc).__name__) as caught:
        w.launcher.launch(w.permit, w.inputs)
    assert caught.value.__cause__ is exc
    row = _rows(w)[-1]
    assert row["op"] == "refused"
    assert row["launch_id"] == "launch-1"


def test_f6_an_identity_error_is_still_the_identity_refusal(w: Any) -> None:
    w.identity.raise_ = IdentityError("not V")
    with pytest.raises(lm.LaunchRefusedError, match="not the authorized identity"):
        w.launcher.launch(w.permit, w.inputs)


# ---------------------------------------------------------------- F7: keys per use


def test_f7_hkdf_is_rfc_5869(  # RFC 5869 A.1 (test case 1)
) -> None:
    okm = lm._hkdf(
        bytes.fromhex("0b" * 22), salt=bytes.fromhex("000102030405060708090a0b0c"),
        info=bytes.fromhex("f0f1f2f3f4f5f6f7f8f9"), length=42,
    )  # fmt: skip
    assert okm.hex() == (
        "3cb25f25faacd57a90434f64d0362f2a2d2d0a90cf1a5a4c5db02d56ecc4c5bf34007208d5b887185865"
    )


def test_f7_the_keys_are_derived_per_use_and_differ(w: Any) -> None:
    keys = lm.derive_keys(OWNER_KEY)
    assert len({keys.permit, keys.record, keys.bundle, OWNER_KEY}) == 4
    assert w.launcher.anchor.key == keys.bundle
    assert w.launcher.anchor.key != OWNER_KEY
    held = [v for v in vars(w.launcher).values() if isinstance(v, bytes)]
    assert OWNER_KEY not in held
    assert keys.permit not in (w.launcher.anchor.key,)


def test_f7_a_permit_signed_with_the_anchor_key_is_refused(w: Any) -> None:
    """Q01 ``permit-signed-with-anchor-key``: the acceptance side holds the
    anchor; it must not be able to sign a permit the launcher accepts."""
    forger = lm.OwnerAuthority(ANCHOR_ID, w.launcher.anchor.key)
    forged = forger.authorize(
        launch_id="launch-9", issued_ns=NOW - 10, not_after_ns=NOW + HOUR,
        identity=TrustAnchor(V_SHA, w.spec.execution_sha, w.spec.digest),
        collector_id="collector-d116", provenance="synthetic", inputs=w.files,
    )  # fmt: skip
    with pytest.raises(lm.LaunchRefusedError, match="not the owner's"):
        w.launcher.launch(forged, w.inputs)


def test_f7_the_permit_mac_is_under_the_permit_key(w: Any) -> None:
    keys = lm.derive_keys(OWNER_KEY)
    expected = hmac.new(
        keys.permit, lm._PERMIT_DOMAIN + w.permit.body(), hashlib.sha256
    ).hexdigest()
    assert w.permit.mac == expected


def test_f7_the_record_is_not_under_the_owner_key_or_the_bundle_key(w: Any) -> None:
    w.launcher.close()
    data = bytes(w.launcher.record.export())
    keys = lm.derive_keys(OWNER_KEY)
    lm.verify_record(data, OWNER_KEY)  # the owner derives the record key
    for key in (keys.bundle, keys.permit, keys.record):
        with pytest.raises(lm.RecordError, match="not authentic"):
            lm.verify_record(data, key)


def test_f7_the_launchers_own_record_check_needs_no_owner_key(w: Any) -> None:
    w.launcher.launch(w.permit, w.inputs)
    rows = w.launcher.verified_record()
    assert [e["op"] for e in rows] == ["open", "launched"]


# ---------------------------------------------------------------- F8 and L1-g


def test_f8_the_accounts_are_the_w50_names() -> None:
    assert lm.AUTHORITY_ACCOUNT == "agentcore-e6-authority"
    assert lm.HARNESS_ACCOUNT == "agentcore-e6-harness"
    assert "agentcore-e6-authority" in lm.E6_LAUNCHER_NOT_DEPLOYED
    assert "agentcore-e6-harness" in lm.E6_LAUNCHER_NOT_DEPLOYED


def test_l1g_a_key_owned_by_another_uid_is_refused(w: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """L1-g without chown: the descriptor reports another owner (a double of
    ``os.fstat`` for the key's descriptor only). The real form (a key chowned
    to another UID, mode 0400) needs root: ``privileged``, stage 3."""
    real = os.fstat
    target = os.stat(w.key_path)

    def fstat(fd: int) -> os.stat_result:
        st = real(fd)
        if (st.st_dev, st.st_ino) != (target.st_dev, target.st_ino):
            return st
        fields = list(st)
        fields[4] = os.geteuid() + 1  # st_uid
        return os.stat_result(fields)

    monkeypatch.setattr(os, "fstat", fstat)
    with pytest.raises(lm.LaunchRefusedError, match="not the authority's"):
        _open(w)


def test_concurrent_launches_still_refuse_at_once(w: Any) -> None:
    """Unchanged by F1/F6: a second launch while one is prepared is refused."""
    entered, release = threading.Event(), threading.Event()

    def block() -> None:
        entered.set()
        assert release.wait(10)

    w.identity.hook = block
    t = threading.Thread(target=w.launcher.launch, args=(w.permit, w.inputs))
    t.start()
    try:
        assert entered.wait(10)
        with pytest.raises(lm.LaunchRefusedError, match="in progress"):
            w.launcher.launch(_permit(w, launch_id="launch-2"), w.inputs)
    finally:
        release.set()
        t.join(10)


def test_mapping_proxy_is_accepted_as_the_owner_makes_it(w: Any) -> None:
    assert type(w.permit.inputs) is MappingProxyType
    w.launcher.launch(w.permit, w.inputs)


# ---------------------------------------------------------------- W3: the confirmed P1 journal head


def _p1_journal(root: Path, events: int = 3) -> Path:
    """A synthetic P1 journal (WAL mode, as P1 leaves it) with ``events``."""
    from agent_core.adapters.sqlite_journal import SqliteJournal
    from agent_core.adapters.system import OsRandomSource, SystemClock
    from agent_core.types.ids import RunId
    from support import builders as b
    from support.fakes import append_next

    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = root / "journal.db"
    journal = SqliteJournal.open(path, clock=SystemClock(), random=OsRandomSource())
    try:
        run = b.new_id(RunId)
        for n in range(events):
            append_next(
                journal, b.event_draft(owner_epoch=journal.owner_epoch, run_id=run if n else None)
            )
        head = journal.verify_tenant(b.TENANT)
    finally:
        journal.close()
    assert head is not None
    return path


def _tenant() -> str:
    from support import builders as b

    return str(b.TENANT)


def _place(w: Any, launch_id: str, path: Path, journal: str = "p1-journal.db") -> Path:
    """D118 (Q02-F3): the P1 journal at the authority's layout
    (``p1_root/<launch id>/<journal>``): a copy of ``path`` (and its WAL)."""
    home = w.p1_root / launch_id
    home.mkdir(mode=0o700, exist_ok=True)
    for suffix in ("", "-wal"):
        if Path(f"{path}{suffix}").exists():
            (home / f"{journal}{suffix}").write_bytes(Path(f"{path}{suffix}").read_bytes())
    return Path(home / journal)


def test_w3_the_authority_reads_and_records_the_p1_head_for_the_launch(w: Any) -> None:
    launch = w.launcher.launch(w.permit, w.inputs)
    _place(w, launch.launch_id, _p1_journal(w.tmp / "p1"))
    seq, digest = w.launcher.confirm_journal_head(launch, journal="p1-journal.db", tenant=_tenant())
    row = _rows(w)[-1]
    assert row["op"] == lm.JOURNAL_HEAD_OP == "p1_journal_head"
    assert (row["launch_id"], row["journal"], row["tenant"]) == (
        "launch-1", "p1-journal.db", _tenant(),
    )  # fmt: skip
    assert (row["tenant_seq"], row["head_hash"]) == (seq, digest)
    assert digest.startswith("sha256:")
    assert seq >= 1
    rows = lm.journal_head_rows(w.launcher.anchor, launch)
    assert [r["head_hash"] for r in rows] == [digest]


def test_w3_a_second_confirmation_of_the_same_journal_is_refused(w: Any) -> None:
    launch = w.launcher.launch(w.permit, w.inputs)
    _place(w, launch.launch_id, _p1_journal(w.tmp / "p1"))
    kw = {"journal": "p1-journal.db", "tenant": _tenant()}
    w.launcher.confirm_journal_head(launch, **kw)
    with pytest.raises(lm.LaunchRefusedError, match="already confirmed"):
        w.launcher.confirm_journal_head(launch, **kw)
    assert _rows(w)[-1]["op"] == "head_refused"
    assert [r["op"] for r in _rows(w)].count("p1_journal_head") == 1


@pytest.mark.parametrize("case", ["foreign-launch", "missing", "no-tenant", "bad-name", "closed"])
def test_w3_a_confirmation_that_cannot_be_made_is_refused_and_recorded(w: Any, case: str) -> None:
    launch = w.launcher.launch(w.permit, w.inputs)
    _place(w, launch.launch_id, _p1_journal(w.tmp / "p1"))
    kw: dict[str, Any] = {"journal": "p1-journal.db", "tenant": _tenant()}
    target: Any = launch
    if case == "foreign-launch":
        target = dataclasses.replace(launch)
    elif case == "missing":
        kw["journal"] = "absent.db"
    elif case == "no-tenant":
        kw["tenant"] = "tnt_" + "0" * 26
    elif case == "bad-name":
        kw["journal"] = "../p1.db"
    else:
        w.launcher.close()
    with pytest.raises(lm.LaunchRefusedError):
        w.launcher.confirm_journal_head(target, **kw)
    assert lm.JOURNAL_HEAD_OP not in [r["op"] for r in _rows(w, sealed=case == "closed")]


def test_w3_the_rows_of_another_launch_are_not_this_launchs(w: Any) -> None:
    first = w.launcher.launch(w.permit, w.inputs)
    second = w.launcher.launch(_permit(w, launch_id="launch-2"), w.inputs)
    _place(w, first.launch_id, _p1_journal(w.tmp / "p1"))
    w.launcher.confirm_journal_head(first, journal="p1-journal.db", tenant=_tenant())
    # D118 addendum: a launch without its one confirmed row is refused (was: no rows)
    with pytest.raises(lm.RecordError, match="not exactly one"):
        lm.journal_head_rows(w.launcher.anchor, second)
    assert len(lm.journal_head_rows(w.launcher.anchor, first)) == 1


def test_w3_rows_are_given_only_for_an_issued_live_anchor_and_its_launch(w: Any) -> None:
    launch = w.launcher.launch(w.permit, w.inputs)
    with pytest.raises(lm.RecordError, match="not admitted"):
        lm.journal_head_rows(w.launcher.anchor, dataclasses.replace(launch))
    w.launcher.close()
    with pytest.raises(lm.RecordError, match="closed"):
        lm.journal_head_rows(w.launcher.anchor, launch)


# ---------------------------------------------------------------- D118 (Q02-F1..F3, F5, F6)


class _SwappingInputs(Mapping[str, Any]):
    """An inventory whose reading runs ``act`` first (user code inside the
    launcher's one read of it)."""

    def __init__(self, data: dict[str, Any], act: Any) -> None:
        self.data, self.act = data, act

    def __getitem__(self, key: str) -> Any:
        self.act()
        return self.data[key]

    def __iter__(self) -> Any:
        self.act()
        return iter(self.data)

    def __len__(self) -> int:
        return len(self.data)


class _Str(str):
    __slots__ = ()


def test_d118_f1_a_field_swapped_while_the_inventory_is_read_is_not_used(w: Any) -> None:
    """Q02-F1: the permit's ``mac`` swapped for a ``str`` subclass inside the
    one read of the inventory. Before D118 the field was read again after:
    admitted and prepared, then the ``launched`` row failed (a launch with no
    row, ACCEPTED by C6). Now each field is read once, before."""
    permit = _permit(w)
    mac = permit.mac

    def swap() -> None:
        object.__setattr__(permit, "mac", _Str(mac))

    object.__setattr__(
        permit, "inputs", MappingProxyType(_SwappingInputs(dict(permit.inputs), swap))
    )
    launch = w.launcher.launch(permit, w.inputs)
    launched = [r for r in _rows(w) if r["op"] == "launched"]
    assert [(r["launch_id"], r["permit_mac"]) for r in launched] == [(launch.launch_id, mac)]
    assert lm.launch_problem(w.launcher.anchor, launch) == ""


def test_d118_f1_a_launch_is_registered_only_after_its_launched_row(
    w: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = lm.OperationRecord.append

    def append(self: Any, *args: Any, **fields: Any) -> None:
        if "launched" in args:
            raise ObservationError("the launched row cannot be encoded")
        real(self, *args, **fields)

    monkeypatch.setattr(lm.OperationRecord, "append", append)
    with pytest.raises(lm.LaunchRefusedError, match="launched row"):
        w.launcher.launch(w.permit, w.inputs)
    monkeypatch.undo()
    last = _rows(w)[-1]
    assert (last["op"], last["launch_id"]) == ("refused", "launch-1")
    assert w.launcher._launches == {}
    with pytest.raises(lm.LaunchRefusedError, match="already used"):
        w.launcher.launch(w.permit, w.inputs)  # the launch id stays consumed


def test_d118_f2_the_record_is_read_only_outside_the_launcher(w: Any) -> None:
    """Q02-F2: the public ``record`` is a read-only window; the record itself
    takes rows only with the launcher's private token."""
    view = w.launcher.record
    assert not hasattr(view, "append")
    assert view.session == _rows(w)[0]["session"]
    before = view.export()
    with pytest.raises(lm.RecordError, match="only the launcher"):
        lm.OperationRecord.append(w.launcher._record, "token", lm.JOURNAL_HEAD_OP, journal="x")
    with pytest.raises(TypeError):  # the old form (no token) does not write either
        lm.OperationRecord.append(w.launcher._record, lm.JOURNAL_HEAD_OP, journal="x")  # type: ignore[call-arg]
    with pytest.raises(lm.RecordError, match="only the launcher"):
        w.launcher._record.append(object(), "launched", launch_id="launch-1")
    assert view.export() == before


def test_d118_f2_a_head_row_the_authority_did_not_confirm_is_refused(w: Any) -> None:
    """Defence in depth: a ``p1_journal_head`` row of the launch that the
    authority did not confirm itself (``_heads``) is not given to C6."""
    launch = w.launcher.launch(w.permit, w.inputs)
    w.launcher._record.append(
        lm._MINT, lm.JOURNAL_HEAD_OP, launch_id=launch.launch_id, journal="p1-journal.db",
        tenant=_tenant(), tenant_seq=1, head_hash="sha256:" + "0" * 64,
    )  # fmt: skip
    with pytest.raises(lm.RecordError, match="not confirmed by the authority"):
        lm.journal_head_rows(w.launcher.anchor, launch)


def test_d118_f1_rows_are_given_only_for_a_launch_with_its_launched_row(w: Any) -> None:
    """C6 stage 4 asks for the ``launched`` row of the launch too (its
    collector session and key digest): a launch registered without it (the
    Q02-F1 state) gives no rows."""
    launch = w.launcher.launch(w.permit, w.inputs)
    ghost = dataclasses.replace(launch, launch_id="launch-ghost")
    w.launcher._launches[ghost.launch_id] = ghost
    with pytest.raises(lm.RecordError, match="no launched row"):
        lm.journal_head_rows(w.launcher.anchor, ghost)
    other = dataclasses.replace(
        launch, collector=dataclasses.replace(launch.collector, session_id="launch-" + "0" * 32)
    )
    w.launcher._launches[launch.launch_id] = other
    with pytest.raises(lm.RecordError, match="no launched row"):
        lm.journal_head_rows(w.launcher.anchor, other)
    rekeyed = dataclasses.replace(
        launch, collector=dataclasses.replace(launch.collector, key=b"\x01" * 32)
    )
    w.launcher._launches[launch.launch_id] = rekeyed
    with pytest.raises(lm.RecordError, match="no launched row"):
        lm.journal_head_rows(w.launcher.anchor, rekeyed)


def _confirm(w: Any, launch: Any, journal: str = "p1-journal.db") -> Any:
    return w.launcher.confirm_journal_head(launch, journal=journal, tenant=_tenant())


def test_d118_f3_the_confirmation_takes_no_path_from_its_caller() -> None:
    import inspect

    params = inspect.signature(lm.TrustedLauncher.confirm_journal_head).parameters
    assert "path" not in params


def test_d118_f3_the_confirmation_records_that_p1_and_p2_have_stopped(w: Any) -> None:
    launch = w.launcher.launch(w.permit, w.inputs)
    _place(w, launch.launch_id, _p1_journal(w.tmp / "p1"))
    _confirm(w, launch)
    row = _rows(w)[-1]
    assert row["op"] == lm.JOURNAL_HEAD_OP
    assert (row["p1_state"], row["p2_state"]) == ("inactive", "inactive")


@pytest.mark.parametrize(
    "units",
    [{"p1": "active", "p2": "inactive"}, {"p1": "inactive", "p2": "deactivating"},
     {"p1": "inactive"}, {"p1": "inactive", "p2": 0}, "raises", "absent"],
    ids=["p1-running", "p2-stopping", "p2-unknown", "not-a-state", "raises", "no-probe"],
)  # fmt: skip
def test_d118_f3_f6_no_confirmation_while_p1_or_p2_may_run(w: Any, units: Any) -> None:
    """Q02-F3/F6: the authority confirms only once both units are stopped
    (inactive or failed); otherwise refused and recorded (before: confirmed
    while P1 still ran)."""
    if units == "absent":
        w.launcher.close()
        w.launcher = _open(w, run_units=None)
    launch = w.launcher.launch(w.permit, w.inputs)
    _place(w, launch.launch_id, _p1_journal(w.tmp / "p1"))
    if units == "raises":
        w.units = None  # dict(None) raises inside the probe
    elif units != "absent":
        w.units = units
    with pytest.raises(lm.LaunchRefusedError, match="stopped"):
        _confirm(w, launch)
    assert _rows(w)[-1]["op"] == "head_refused"
    assert lm.JOURNAL_HEAD_OP not in [r["op"] for r in _rows(w)]


@pytest.mark.parametrize("where", ["journal", "home", "wal"])
def test_d118_f3_f6_a_symlink_in_the_layout_is_refused(w: Any, where: str) -> None:
    """The journal is opened from the authority's layout without following a
    link (before: ``path.resolve()`` followed it)."""
    launch = w.launcher.launch(w.permit, w.inputs)
    real = _p1_journal(w.tmp / "p1")
    home = w.p1_root / launch.launch_id
    if where == "home":
        other = w.tmp / "elsewhere"
        other.mkdir(mode=0o700)
        _place(w, "elsewhere", real)
        os.symlink(w.p1_root / "elsewhere", home)
    else:
        home.mkdir(mode=0o700)
        if where == "journal":
            os.symlink(real, home / "p1-journal.db")
        else:
            _place(w, launch.launch_id, real)
            (home / "p1-journal.db-wal").unlink(missing_ok=True)
            os.symlink(real, home / "p1-journal.db-wal")
    with pytest.raises(lm.LaunchRefusedError):
        _confirm(w, launch)
    assert lm.JOURNAL_HEAD_OP not in [r["op"] for r in _rows(w)]


def test_d118_f3_a_hot_rollback_journal_is_refused(w: Any) -> None:
    """A ``-journal`` file beside the journal: P1 stopped in a write that is
    not rolled back yet, so the head read would not be P1's last state."""
    launch = w.launcher.launch(w.permit, w.inputs)
    placed = _place(w, launch.launch_id, _p1_journal(w.tmp / "p1"))
    Path(f"{placed}-journal").write_bytes(b"\xd9\xd5\x05\xf9\x20\xa1\x63\xd7" + b"\0" * 504)
    with pytest.raises(lm.LaunchRefusedError, match="hot rollback journal"):
        _confirm(w, launch)
    assert _rows(w)[-1]["op"] == "head_refused"


def test_d118_w04_a_journal_name_with_a_plain_prefix_is_refused(w: Any) -> None:
    launch = w.launcher.launch(w.permit, w.inputs)
    _place(w, launch.launch_id, _p1_journal(w.tmp / "p1"), journal="p1 journal.db")
    with pytest.raises(lm.LaunchRefusedError, match="plain name"):
        _confirm(w, launch, journal="p1 journal.db")


# ---------------------------------------------------------------- D118 addendum (P115 item 6)
# The confirmed head: computed by the authority from a WAL-free image it
# made itself, MACed under its own key domain, one row per launch, and the
# very image kept for C6.


_HEAD_FIELDS = (
    "launch_id", "journal", "image_sha256", "image_bytes", "tenant", "owner_epoch",
    "tenant_seq", "head_hash",
)  # fmt: skip


def _live_p1(w: Any, events: int = 3) -> tuple[Any, Path]:
    """A P1 journal still open (its last commits only in the WAL)."""
    from agent_core.adapters.sqlite_journal import SqliteJournal
    from agent_core.adapters.system import OsRandomSource, SystemClock
    from agent_core.types.ids import RunId
    from support import builders as b
    from support.fakes import append_next

    root = w.tmp / "live-p1"
    root.mkdir(mode=0o700, exist_ok=True)
    path = root / "journal.db"
    journal = SqliteJournal.open(path, clock=SystemClock(), random=OsRandomSource())
    run = b.new_id(RunId)
    for n in range(events):
        append_next(
            journal, b.event_draft(owner_epoch=journal.owner_epoch, run_id=run if n else None)
        )
    return journal, path


def _builders() -> Any:
    from support import builders

    return builders


def _snap_head(image: bytes) -> tuple[int, int, str]:
    from agent_core.adapters.sqlite_journal import SqliteJournal
    from agent_core.types.ids import TenantId

    snap = SqliteJournal.open_verified_bytes(image, max_bytes=lm.MAX_JOURNAL_IMAGE)
    try:
        head = snap.verify_tenant(TenantId(_tenant()))
        epoch = snap.owner_epoch
    finally:
        snap.close()
    assert head is not None
    return epoch, head.tenant_seq, str(head.head_hash)


def _confirmed(w: Any) -> tuple[Any, dict[str, Any]]:
    launch = w.launcher.launch(w.permit, w.inputs)
    _place(w, launch.launch_id, _p1_journal(w.tmp / "p1"))
    _confirm(w, launch)
    return launch, _rows(w)[-1]


def test_d118_h1_the_head_is_the_authoritys_own_from_the_wal_p1_left(w: Any) -> None:
    """P1 stopped with its last commits only in the WAL: the authority
    checkpoints them into its own WAL-free image and computes the head from
    it (the image it keeps), the very head of P1's journal."""
    launch = w.launcher.launch(w.permit, w.inputs)
    journal, path = _live_p1(w)
    try:
        assert Path(f"{path}-wal").stat().st_size > 0
        _place(w, launch.launch_id, path)
        live = journal.verify_tenant(_builders().TENANT)
    finally:
        journal.close()
    assert live is not None
    seq, digest = _confirm(w, launch)
    assert (seq, digest) == (live.tenant_seq, str(live.head_hash))
    image = lm.journal_head_image(w.launcher.anchor, launch)
    assert image[18:20] == b"\x01\x01"  # the kept image is WAL-free
    assert _snap_head(image)[1:] == (seq, digest)


def test_d118_h1_a_wal_mode_image_gives_no_head(w: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """The head is computed only from a WAL-free image: an image still in
    WAL mode (its committed WAL content may be missing) is refused."""
    real = lm._checkpointed_image

    def wal_mode(data: bytes, wal: bytes | None) -> bytes:
        image = real(data, wal)
        return image[:18] + b"\x02\x02" + image[20:]

    monkeypatch.setattr(lm, "_checkpointed_image", wal_mode)
    launch = w.launcher.launch(w.permit, w.inputs)
    _place(w, launch.launch_id, _p1_journal(w.tmp / "p1"))
    with pytest.raises(lm.LaunchRefusedError, match="cannot be read"):
        _confirm(w, launch)
    assert lm.JOURNAL_HEAD_OP not in [r["op"] for r in _rows(w)]


def test_d118_h1_no_head_value_is_taken_from_the_caller(w: Any) -> None:
    import inspect

    params = inspect.signature(lm.TrustedLauncher.confirm_journal_head).parameters
    assert list(params) == ["self", "launch", "journal", "tenant"]
    launch = w.launcher.launch(w.permit, w.inputs)
    _place(w, launch.launch_id, _p1_journal(w.tmp / "p1"))
    with pytest.raises(TypeError):
        w.launcher.confirm_journal_head(
            launch, journal="p1-journal.db", tenant=_tenant(), tenant_seq=1,
            head_hash="sha256:" + "0" * 64,
        )  # fmt: skip


def test_d118_h2_the_row_binds_the_head_under_its_own_key_domain(w: Any) -> None:
    keys = lm.derive_keys(OWNER_KEY)
    assert len({keys.permit, keys.record, keys.bundle, keys.head}) == 4
    assert lm._INFO_HEAD not in (lm._INFO_PERMIT, lm._INFO_RECORD, lm._INFO_BUNDLE)
    launch, row = _confirmed(w)
    image = lm.journal_head_image(w.launcher.anchor, launch)
    epoch, seq, digest = _snap_head(image)
    assert lm.HEAD_FIELDS == _HEAD_FIELDS
    assert {k: row[k] for k in _HEAD_FIELDS} == {
        "launch_id": launch.launch_id, "journal": "p1-journal.db",
        "image_sha256": hashlib.sha256(image).hexdigest(), "image_bytes": len(image),
        "tenant": _tenant(), "owner_epoch": epoch, "tenant_seq": seq, "head_hash": digest,
    }  # fmt: skip
    assert row["head_mac"] == lm.journal_head_mac(keys.head, row)
    body = json.dumps({k: row[k] for k in _HEAD_FIELDS}, sort_keys=True, separators=(",", ":"))
    spec = b"agent-core/e6-journal-head/v1\n" + body.encode("ascii") + b"\n"
    assert row["head_mac"] == hmac.new(keys.head, spec, hashlib.sha256).hexdigest()
    assert epoch >= 1
    assert row["head_mac"] != lm.journal_head_mac(keys.record, row)


def _served(w: Any, monkeypatch: pytest.MonkeyPatch, change: Any) -> None:
    """The launcher's verified record as ``change`` (rows -> rows) makes it:
    one check of ``journal_head_rows`` at a time."""
    real = w.launcher.verified_record

    def rows() -> tuple[dict[str, Any], ...]:
        return tuple(change([dict(r) for r in real()]))

    monkeypatch.setattr(w.launcher, "verified_record", rows)


@pytest.mark.parametrize(
    "field", [*_HEAD_FIELDS[1:], "head_mac", "no-mac", "record-key-mac"]
)  # fmt: skip
def test_d118_h2_a_row_whose_head_mac_does_not_verify_is_refused(
    w: Any, monkeypatch: pytest.MonkeyPatch, field: str
) -> None:
    launch, _row = _confirmed(w)
    keys = lm.derive_keys(OWNER_KEY)

    def change(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        row = rows[-1]
        if field == "no-mac":
            del row["head_mac"]
        elif field == "record-key-mac":
            row["head_mac"] = lm.journal_head_mac(keys.record, row)
        elif isinstance(row[field], int):
            row[field] += 1
        else:
            row[field] = row[field][:-1] + ("0" if row[field][-1] != "0" else "1")
        return rows

    _served(w, monkeypatch, change)
    with pytest.raises(lm.RecordError, match="head MAC"):
        lm.journal_head_rows(w.launcher.anchor, launch)


def test_d118_h3_one_confirmation_per_launch(w: Any) -> None:
    """A second confirmation of the launch is refused, for any journal."""
    launch, _row = _confirmed(w)
    _place(w, launch.launch_id, _p1_journal(w.tmp / "p1-other"), journal="other.db")
    with pytest.raises(lm.LaunchRefusedError, match="already confirmed"):
        _confirm(w, launch, journal="other.db")
    assert _rows(w)[-1]["op"] == "head_refused"
    assert [r["op"] for r in _rows(w)].count(lm.JOURNAL_HEAD_OP) == 1


def test_d118_h3_a_launch_without_its_confirmed_row_gets_none(w: Any) -> None:
    launch = w.launcher.launch(w.permit, w.inputs)
    with pytest.raises(lm.RecordError, match="not exactly one"):
        lm.journal_head_rows(w.launcher.anchor, launch)
    with pytest.raises(lm.RecordError, match="not exactly one"):
        lm.journal_head_image(w.launcher.anchor, launch)


def test_d118_h3_two_rows_of_a_launch_are_refused(w: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    launch, _row = _confirmed(w)
    _served(w, monkeypatch, lambda rows: [*rows, dict(rows[-1])])
    with pytest.raises(lm.RecordError, match="not exactly one"):
        lm.journal_head_rows(w.launcher.anchor, launch)
    with pytest.raises(lm.RecordError, match="not exactly one"):
        lm.journal_head_image(w.launcher.anchor, launch)


def test_d118_h4_the_image_kept_is_the_one_the_head_was_computed_from(w: Any) -> None:
    """After the confirmation, P1's files change: the kept image does not
    (the authority never reads them again), and it gives the row's head."""
    launch, row = _confirmed(w)
    before = lm.journal_head_image(w.launcher.anchor, launch)
    _place(w, launch.launch_id, _p1_journal(w.tmp / "p1-later", events=6))
    after = lm.journal_head_image(w.launcher.anchor, launch)
    assert after == before
    assert hashlib.sha256(after).hexdigest() == row["image_sha256"]
    assert _snap_head(after) == (row["owner_epoch"], row["tenant_seq"], row["head_hash"])


def test_d118_h4_a_kept_image_that_is_not_the_rows_is_refused(w: Any) -> None:
    launch, _row = _confirmed(w)
    journal, image = w.launcher._heads[launch.launch_id]
    w.launcher._heads[launch.launch_id] = (journal, image[:-1] + bytes([image[-1] ^ 1]))
    with pytest.raises(lm.RecordError, match="not the image"):
        lm.journal_head_image(w.launcher.anchor, launch)


def test_d118_h4_the_image_is_given_only_for_an_issued_live_anchor_and_its_launch(
    w: Any,
) -> None:
    launch, _row = _confirmed(w)
    with pytest.raises(lm.RecordError, match="not admitted"):
        lm.journal_head_image(w.launcher.anchor, dataclasses.replace(launch))
    w.launcher.close()
    with pytest.raises(lm.RecordError, match="closed"):
        lm.journal_head_image(w.launcher.anchor, launch)


# ---------------------------------------------------------------- Q02-F5: the launcher's gaps


def _record(session: str | None = None) -> Any:
    """A record under the launcher's record key (what a holder of that key
    could write)."""
    record = lm.OperationRecord(lm.derive_keys(OWNER_KEY).record, lambda: NOW)
    if session is not None:
        record._session = session
    record.append(lm._MINT, "open", anchor_id=ANCHOR_ID)
    record.append(lm._MINT, "note", n=1)
    return record


@pytest.mark.parametrize("digits", [16, 31, 33])
def test_d118_l10_a_session_id_of_another_length_is_refused(digits: int) -> None:
    data = _record("a" * digits).export()
    with pytest.raises(lm.RecordError, match="session"):
        lm.verify_record(data, OWNER_KEY, sealed=False)


def test_d118_l16_a_session_with_the_same_prefix_is_not_the_session() -> None:
    record = _record()
    other = record.session[:8] + ("0" if record.session[8] != "0" else "1") + record.session[9:]
    with pytest.raises(lm.RecordError, match="session"):
        lm.verify_record(record.export(), OWNER_KEY, sealed=False, session=other)
    assert lm.verify_record(record.export(), OWNER_KEY, sealed=False, session=record.session)


def test_d118_l17_a_later_row_naming_a_session_is_refused() -> None:
    record = _record()
    record.append(lm._MINT, "note", session="b" * 32)
    with pytest.raises(lm.RecordError, match="session"):
        lm.verify_record(record.export(), OWNER_KEY, sealed=False)


@pytest.mark.parametrize("line", [0, 1, -1])
def test_d118_l11_every_line_must_be_canonical(line: int) -> None:
    """The first, a middle and the LAST line re-encoded with white space (its
    MAC still verifies: it is over the content)."""
    record = _record()
    record.append(lm._MINT, "note", n=2)
    lines = record.export().splitlines(keepends=True)
    lines[line] = json.dumps(json.loads(lines[line])).encode() + b"\n"
    with pytest.raises(lm.RecordError, match="canonical"):
        lm.verify_record(b"".join(lines), OWNER_KEY, sealed=False)


def test_d118_l15_the_launchers_own_check_binds_its_session(w: Any) -> None:
    """Another record under the same key (another session) in place of the
    launcher's: its own check refuses it, so C6 gets no rows."""
    launch = w.launcher.launch(w.permit, w.inputs)
    w.launcher._record._lines[:] = _record().export().splitlines(keepends=True)
    with pytest.raises(lm.RecordError, match="session"):
        w.launcher.verified_record()
    with pytest.raises(lm.RecordError):
        lm.journal_head_rows(w.launcher.anchor, launch)


def _inputs_dir(w: Any, n: int) -> tuple[Path, dict[str, bytes]]:
    root = w.tmp / f"inputs-{n}"
    root.mkdir()
    files = {lm.RUNSPEC_INPUT: w.files[lm.RUNSPEC_INPUT]}
    files.update({f"extra-{i:02d}.json": b"{}" for i in range(n - 1)})
    for name, content in files.items():
        (root / name).write_bytes(content)
        os.chmod(root / name, 0o444)
    return root, files


def test_d118_l04_exactly_max_inputs_are_admitted(w: Any) -> None:
    root, files = _inputs_dir(w, lm.MAX_INPUTS)
    launch = w.launcher.launch(_permit(w, inputs=files), root)
    assert len(launch.inputs) == lm.MAX_INPUTS
    root2, files2 = _inputs_dir(w, lm.MAX_INPUTS + 1)
    with pytest.raises(lm.LaunchRefusedError, match="too large"):
        w.launcher.launch(_permit(w, launch_id="launch-2", inputs=files2), root2)


@pytest.mark.parametrize("case", ["lifetime", "not-after", "issued"])
def test_d118_l05_l07_the_permit_bounds_are_inclusive(w: Any, case: str) -> None:
    if case == "lifetime":
        permit = _permit(w, issued_ns=NOW - 10, not_after_ns=NOW - 10 + lm.MAX_PERMIT_LIFETIME_NS)
    elif case == "not-after":
        permit = _permit(w, issued_ns=NOW - 10, not_after_ns=NOW)
    else:
        permit = _permit(w, issued_ns=NOW, not_after_ns=NOW + HOUR)
    assert w.launcher.launch(permit, w.inputs).launch_id == "launch-1"
    over = {
        "lifetime": {"not_after_ns": NOW - 9 + lm.MAX_PERMIT_LIFETIME_NS},
        "not-after": {"not_after_ns": NOW - 1},
        "issued": {"issued_ns": NOW + 1},
    }[case]
    with pytest.raises(lm.LaunchRefusedError):
        w.launcher.launch(_permit(w, launch_id="launch-2", **{**{"issued_ns": NOW - 10}, **over}),
                          w.inputs)  # fmt: skip
