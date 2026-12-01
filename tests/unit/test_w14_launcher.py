"""W14: the synthetic trusted-launcher contract (``e6_launcher``).

Owner authorization, E/V identities, the canonical RunSpec digest, the
closed and bounded input inventory, verification before use, read-only
verified inputs, a per-launch collector, single use, expiry and revocation,
and the independently retained export digest. SYNTHETIC only: formal
acceptance stays unreachable and the real launcher refuses
(``E6_NO_TRUSTED_LAUNCHER``)."""

from __future__ import annotations

import dataclasses
import json
import os
from pathlib import Path
from typing import Any

import pytest

from support import e6_artifacts as art
from support import e6_evidence as e6
from support import e6_fakes as fk
from support import e6_trust as trust
from support import supervisor_world as dsw
from support.e6_coordinator import run_e6
from support.e6_identity import IdentityError, TrustAnchor
from support.e6_launcher import (
    RUNSPEC_INPUT,
    Authorization,
    LaunchRefusedError,
    OwnerAuthority,
    SyntheticTrustedLauncher,
    real_launcher,
)
from support.e6_replay import replay_export

ANCHOR = trust.OwnerAnchor("anchor-synthetic", b"synthetic-owner-anchor-key-w14")
V_SHA = "f" * 40
NOW = 1_000_000


def _plain(value: Any) -> Any:
    if isinstance(value, dict) or hasattr(value, "items"):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return value


class _Identity:
    """A synthetic code-identity verifier (the real one is
    ``e6_identity.verify_execution`` on the checkout)."""

    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.seen: list[TrustAnchor] = []

    def __call__(self, anchor: TrustAnchor) -> None:
        self.seen.append(anchor)
        if self.fail:
            raise IdentityError("synthetic: the checkout is not V")


def _setup(tmp_path: Path, **kw: Any) -> dict[str, Any]:
    c = fk.coordinated_run(tmp_path / "ds")
    runspec = json.dumps(_plain(c.spec.source), sort_keys=True).encode()
    inputs = {RUNSPEC_INPUT: runspec, "facts.json": json.dumps(c.facts).encode()}
    root = tmp_path / "inputs"
    root.mkdir()
    for name, data in inputs.items():
        (root / name).write_bytes(data)
        os.chmod(root / name, 0o444)
    owner = OwnerAuthority(ANCHOR)
    auth = owner.authorize(
        launch_id=kw.get("launch_id", "launch-1"),
        not_after_ns=kw.get("not_after_ns", NOW + 10),
        approval_commit=V_SHA,
        execution_sha=c.spec.execution_sha,
        spec_digest=kw.get("spec_digest", c.spec.digest),
        collector_id="collector-launch-1",
        inputs=inputs,
    )
    identity = _Identity(fail=kw.get("identity_fails", False))
    launcher = SyntheticTrustedLauncher(owner, lambda: NOW, identity)
    return {
        "c": c,
        "root": root,
        "auth": auth,
        "owner": owner,
        "launcher": launcher,
        "identity": identity,
    }


def test_w14_an_authorized_launch_hands_over_verified_inputs(tmp_path: Path) -> None:
    s = _setup(tmp_path)
    session = s["launcher"].launch(s["auth"], s["root"])
    assert session.subject.spec.digest == s["c"].spec.digest
    assert s["identity"].seen == [session.authority.identity]  # verified before use
    assert set(session.subject.inputs) == {RUNSPEC_INPUT, "facts.json"}
    with pytest.raises(TypeError):
        session.subject.inputs["facts.json"] = b"x"  # type: ignore[index,unused-ignore]
    assert session.authority.trust.key not in repr(session.subject).encode()


def test_w14_a_missing_or_foreign_authorization_is_refused(tmp_path: Path) -> None:
    s = _setup(tmp_path)
    with pytest.raises(LaunchRefusedError, match="E6_NO_AUTHORIZATION"):
        s["launcher"].launch(None, s["root"])
    forged = dataclasses.replace(s["auth"], spec_digest="0" * 64)  # not signed again
    with pytest.raises(LaunchRefusedError, match="not the owner's"):
        s["launcher"].launch(forged, s["root"])
    other = OwnerAuthority(trust.OwnerAnchor("anchor-synthetic", b"another-owner-anchor-key-w14"))
    elsewhere = SyntheticTrustedLauncher(other, lambda: NOW, _Identity())
    with pytest.raises(LaunchRefusedError, match="not the owner's"):
        elsewhere.launch(s["auth"], s["root"])


def test_w14_single_use_expiry_and_revocation(tmp_path: Path) -> None:
    s = _setup(tmp_path)
    s["launcher"].launch(s["auth"], s["root"])
    with pytest.raises(LaunchRefusedError, match="already used"):
        s["launcher"].launch(s["auth"], s["root"])
    late = _setup(tmp_path / "late", not_after_ns=NOW - 1)
    with pytest.raises(LaunchRefusedError, match="expired"):
        late["launcher"].launch(late["auth"], late["root"])
    revoked = _setup(tmp_path / "revoked")
    revoked["owner"].revoke("launch-1")
    with pytest.raises(LaunchRefusedError, match="revoked"):
        revoked["launcher"].launch(revoked["auth"], revoked["root"])


def test_w14_identities_are_verified_before_any_use(tmp_path: Path) -> None:
    s = _setup(tmp_path, identity_fails=True)
    with pytest.raises(LaunchRefusedError, match="not the authorized identity"):
        s["launcher"].launch(s["auth"], s["root"])
    same = _setup(tmp_path / "same")
    bad = same["owner"].authorize(
        launch_id="launch-2",
        not_after_ns=NOW + 10,
        approval_commit=same["c"].spec.execution_sha,  # V == E
        execution_sha=same["c"].spec.execution_sha,
        spec_digest=same["c"].spec.digest,
        collector_id="c",
        inputs={RUNSPEC_INPUT: (same["root"] / RUNSPEC_INPUT).read_bytes()},
    )
    with pytest.raises(LaunchRefusedError, match="malformed"):
        same["launcher"].launch(bad, same["root"])


def test_w14_the_runspec_must_be_the_authorized_digest(tmp_path: Path) -> None:
    s = _setup(tmp_path, spec_digest="a" * 64)
    with pytest.raises(LaunchRefusedError, match="not the authorized one"):
        s["launcher"].launch(s["auth"], s["root"])


@pytest.mark.parametrize("change", ["missing", "extra", "changed", "writable", "link", "oversize"])
def test_w14_the_input_inventory_is_closed_bounded_and_verified(
    tmp_path: Path, change: str
) -> None:
    s = _setup(tmp_path)
    root: Path = s["root"]
    facts = root / "facts.json"
    if change == "missing":
        facts.unlink()
    elif change == "extra":
        (root / "unexpected.bin").write_bytes(b"x")
    elif change == "changed":
        os.chmod(facts, 0o644)
        facts.write_bytes(b"{}")
        os.chmod(facts, 0o444)
    elif change == "writable":
        os.chmod(facts, 0o644)
    elif change == "link":
        target = tmp_path / "real.json"
        target.write_bytes(facts.read_bytes())
        os.chmod(target, 0o444)
        facts.unlink()
        facts.symlink_to(target)
    else:
        entry = s["auth"].inputs["facts.json"]
        s = {
            **s,
            "auth": s["owner"].authorize(
                launch_id="launch-small",
                not_after_ns=NOW + 10,
                approval_commit=V_SHA,
                execution_sha=s["c"].spec.execution_sha,
                spec_digest=s["c"].spec.digest,
                collector_id="c",
                inputs={n: (root / n).read_bytes() for n in (RUNSPEC_INPUT, "facts.json")},
                bounds={"facts.json": max(1, entry.max_bytes - 1)},
            ),
        }
    with pytest.raises(LaunchRefusedError):
        s["launcher"].launch(s["auth"], root)


def test_w14_unbounded_or_empty_inventories_are_refused(tmp_path: Path) -> None:
    s = _setup(tmp_path)
    huge = s["owner"].authorize(
        launch_id="launch-huge",
        not_after_ns=NOW + 10,
        approval_commit=V_SHA,
        execution_sha=s["c"].spec.execution_sha,
        spec_digest=s["c"].spec.digest,
        collector_id="c",
        inputs={RUNSPEC_INPUT: (s["root"] / RUNSPEC_INPUT).read_bytes()},
        bounds={RUNSPEC_INPUT: 1 << 40},
    )
    with pytest.raises(LaunchRefusedError, match="bound"):
        s["launcher"].launch(huge, s["root"])
    empty = Authorization(**{**huge.__dict__, "inputs": {}})
    with pytest.raises(LaunchRefusedError):
        s["launcher"].launch(empty, s["root"])


def test_w14_the_full_synthetic_flow_retains_the_export_digest(tmp_path: Path) -> None:
    s = _setup(tmp_path)
    c = s["c"]
    session = s["launcher"].launch(s["auth"], s["root"])
    report = run_e6(
        session.subject.spec,
        c.plan,
        adapters=c.adapters,
        record_path=c.world.path,
        key=dsw.DS_KEY,
        facts=c.facts,
        clock=c.clock,
        finish=c.finish,
        trust=session.authority.trust,  # the per-launch collector trust
    )
    assert report.verdict == e6.PASS, report.as_dict()
    result = art.export_run(
        session.subject.spec,
        report,
        record_path=c.world.path,
        facts=c.facts,
        directory=tmp_path / "out",
        execution_sha=c.spec.execution_sha,
        approval_commit=V_SHA,
        clock_relations=fk.CLOCK_RELATIONS,
    )
    assert result.manifest is not None
    digest = str(result.manifest["manifest_sha256"])
    s["launcher"].retain_export(session, digest)
    with pytest.raises(LaunchRefusedError, match="already retained"):
        s["launcher"].retain_export(session, digest)
    assert s["launcher"].ledger.check(c.spec.run_id, digest)
    replay = replay_export(
        tmp_path / "out",
        approved_spec_digest=session.authority.identity.spec_digest,
        execution_sha=session.authority.identity.execution_sha,
        approval_commit=session.authority.identity.approval_commit,
        expected_digest=digest,
        key=dsw.DS_KEY,
        trust=session.authority.trust,
    )
    assert replay.verdict is not None
    assert replay.verdict.result == e6.PASS
    # a synthetic launch never qualifies
    grant = trust.SyntheticLauncher(ANCHOR).grant(
        session.authority.identity, session.authority.trust, {}
    )
    verdict = trust.formal_acceptance(
        session.subject.spec,
        report.evidence,
        grant=grant,
        anchor=ANCHOR,
        collector=session.authority.trust,
        ledger=s["launcher"].ledger,
        export_digest=digest,
    )
    assert verdict.result == e6.UNCONFIRMED
    assert verdict.values["qualifying"] is False


def test_w14_each_launch_has_its_own_collector_key(tmp_path: Path) -> None:
    a = _setup(tmp_path / "a")
    b = _setup(tmp_path / "b", launch_id="launch-2")
    ka = a["launcher"].launch(a["auth"], a["root"]).authority.trust.key
    kb = b["launcher"].launch(b["auth"], b["root"]).authority.trust.key
    assert ka != kb


def test_w14_the_real_launcher_still_refuses() -> None:
    with pytest.raises(LaunchRefusedError, match="E6_NO_TRUSTED_LAUNCHER"):
        real_launcher()
    with pytest.raises(trust.TrustError, match="E6_NO_TRUSTED_LAUNCHER"):
        trust.OwnerAnchor("anchor-real", b"x" * 32, synthetic=False)
