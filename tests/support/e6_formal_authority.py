"""D123 (W-C3a step 8, W62 K and D-1): the D76 ``authority`` fixture over the
TRUSTED LAUNCHER, for the regressions of the retained evidence (D81, D83,
D85-A, D87-A, D89-A, D91-B).

Those tests examine the authority that retains, verifies, leases and
disposes of the evidence (``SyntheticLauncher`` and its ``ExportLedger``)
and observe it through the formal acceptance. Since W-C3 a formal acceptance
with the synthetic ``OwnerAnchor`` ends at ``E6_NO_TRUSTED_LAUNCHER`` before
the evidence is used (D-1), so the fixture is now ``e6_formal_world``'s
launcher world, kept in the D76 dict shape:

- ``launcher`` is the authority the trusted launcher drives
  (``TrustedLauncher._authority``: ``release``, ``close``, ``ledger``,
  ``verify_run`` and ``grant`` as before);
- ``grant`` and ``inputs`` are the launch's; ``export`` and ``root`` as
  before; ``evidence`` is the run's evidence as P2 left it (the stand-in
  replay returns it signed by the launch's collector: ``stub_replay``'s
  ``evidence``);
- ``verify`` is ``TrustedLauncher.verify`` of the launch (a ``grant`` given
  verifies through the authority directly, as before); ``formal`` is the
  formal acceptance with the launcher's anchor and the launch's collector.

The stand-in replay keeps its D76 module name (``d76_stub_replay``) and its
state dict is ``stub_replay``, so ``verifying_replay`` (D81) wraps it as
before. At most two bundles are retained (D76). Synthetic only.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from support import e6_evidence as e6
from support import e6_formal_world as fw
from support import e6_harness as harness
from support import e6_trust as trust

REPLAY = "d76_stub_replay"

# D123: the reasons of the formal path over the launcher (W62 2.4, D-8)
ACCEPTED_ONCE = ("the bundle was already formally accepted",)
NOT_HELD = "the retained evidence: the verification lock is not retained by the authority"
FLAT = (
    "the retained evidence: E6_C6_LAUNCH: the retained evidence holds a directory "
    "(the C6 layout is flat)"
)
C6_BUSY = "the retained evidence: E6_C6_SOURCE: the lock: another holder holds the record lock"


def c6_digest(name: str) -> str:
    return f"the retained evidence: E6_C6_DIGEST: {name} does not match the retained inventory"


def c6_extra(*names: str) -> str:
    return f"the retained evidence: E6_C6_INVENTORY: missing [], extra {sorted(names)!r}"


@pytest.fixture
def stub_replay() -> dict[str, Any]:
    """The stand-in replay's state (filled by ``authority``)."""
    return {}


@pytest.fixture
def authority(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stub_replay: dict[str, Any]
) -> dict[str, Any]:
    return make_authority(tmp_path, monkeypatch, stub_replay)


def make_authority(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, state: dict[str, Any]
) -> dict[str, Any]:
    """The fixture's dict (``state`` is the stand-in replay's state)."""
    spec, evidence, _ = harness.population_run(tmp_path / "ds")
    w = fw.make_world(
        tmp_path, monkeypatch, spec, evidence, max_retained=2, replay=REPLAY, state=state
    )
    return {
        "spec": spec, "launcher": w.launcher._authority, "grant": w.launch.grant,
        "inputs": w.inputs, "export": w.export, "root": w.root, "evidence": evidence,
        "world": w,
    }  # fmt: skip


def verify(a: dict[str, Any], **kw: Any) -> trust.VerifiedRun:
    w = a["world"]
    if not kw:
        bundle: trust.VerifiedRun = w.verify()
        return bundle
    out: trust.VerifiedRun = a["launcher"].verify_run(
        kw.pop("grant", a["grant"]), run_id=a["spec"].run_id, input_root=a["inputs"],
        export_dir=a["export"], **kw,
    )  # fmt: skip
    return out


def formal(a: dict[str, Any], bundle: Any) -> e6.Verdict:
    verdict: e6.Verdict = a["world"].formal(bundle)
    return verdict


def collector(a: dict[str, Any]) -> Any:
    """The launch's collector (the one the formal acceptance trusts)."""
    return a["world"].launch.collector
