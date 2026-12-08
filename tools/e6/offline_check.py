"""D124 (W-C3b, W62 4.2, T17-F7): the owner's check OUTSIDE the VM of what
left it -- the launcher's operation record, the export and the verified
bundle's body -- from the owner's copy of the owner key. Nothing the VM
computed is believed:

1. the record: every entry canonical, authentic under the record key derived
   from the owner key, in order, chained, opened with its session and sealed
   (``e6_launcher.verify_record``);
2. the export: its digest is COMPUTED AGAIN from the exported bytes
   (``e6_artifacts.compute_export_digest``: every file read once through
   descriptors, the manifest listing exactly those bytes) and compared with
   the launch's one ``retained`` row, the ``verified`` row and the body's
   ``export_digest``;
3. the bundle: its body is the one a ``verified`` row of the launch names
   (``bundle_body_sha256``), and its MAC is REBUILT with the bundle key
   derived from the owner key and compared with that row's ``bundle_mac``;
4. (W62 D-14, optional) the independent replay is run again on the export
   with the record key, the launch's collector (its key must be the one the
   ``launched`` row names) and the preflight record, and its evidence digest
   and verdict compared with the body.

PROVISIONAL, synthetic only: where the tool runs, who runs it, how the record
and the export leave the VM and how the keys are kept are B10 (W-C13;
OD-W49-8b, OD-W49-13, W50 K-3, K-8). It finds a change made after the
outputs left the VM and any disagreement between record, export and bundle;
it does not find a VM root or guest kernel that forged the content before
the export was written, nor a compromise of the authority's UID (W62 4.2).

usage (synthetic): offline_check.py RECORD EXPORT_DIR BUNDLE_BODY OWNER_KEY_FILE
prints PASS, or FAIL and one problem per line (exit status 0 / 1).
"""

from __future__ import annotations

import dataclasses
import hashlib
import hmac
import json
import sys
import tempfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

if __package__ in (None, ""):  # run as a script: the support package beside the tests
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests"))

from support import e6_artifacts as art
from support import e6_cases as cases
from support import e6_launcher as lm
from support import e6_trust as trust
from support.e6_export import ExportError
from support.e6_observations import CollectorTrust, ObservationError, digest


@dataclass(frozen=True)
class OfflineResult:
    problems: tuple[str, ...]

    @property
    def ok(self) -> bool:
        return not self.problems


@dataclass(frozen=True)
class ReplayCheck:
    """W62 D-14: what the owner needs to replay the export again outside the
    VM (the replay implementation, the DS record key, the launch's collector
    and the preflight record the authority kept)."""

    replay_export: Callable[..., Any]
    record_key: bytes
    collector: CollectorTrust
    preflight_ledger: Mapping[str, Any]


def _one(rows: list[dict[str, Any]], what: str, problems: list[str]) -> dict[str, Any] | None:
    if len(rows) != 1:
        problems.append(f"not exactly one {what} row of the launch ({len(rows)})")
        return None
    return rows[0]


def offline_check(
    record_bytes: bytes,
    export_dir: Path,
    bundle_body: bytes,
    owner_key: bytes,
    *,
    session: str | None = None,
    replay: ReplayCheck | None = None,
) -> OfflineResult:
    """The checks of the module text; every problem found is returned (an
    empty tuple: PASS). Raises nothing for a bad input: it is a problem."""
    problems: list[str] = []
    try:
        rows = list(lm.verify_record(record_bytes, owner_key, sealed=True, session=session))
    except (lm.RecordError, TypeError) as exc:
        return OfflineResult((f"the record does not verify: {exc}",))
    try:
        body = json.loads(bundle_body)
        grant = json.loads(body["grant"])
        launch_id, run_id = str(body["launch_id"]), str(body["run_id"])
        claimed_export = str(body["export_digest"])
    except (ValueError, KeyError, TypeError) as exc:
        return OfflineResult((f"the bundle body is malformed: {type(exc).__name__}",))
    of_launch = [r for r in rows if r.get("launch_id") == launch_id]
    retained = _one([r for r in of_launch if r.get("op") == "retained"], "retained", problems)
    body_sha = hashlib.sha256(bundle_body).hexdigest()
    named = [
        r for r in of_launch
        if r.get("op") == "verified" and r.get("bundle_body_sha256") == body_sha
    ]  # fmt: skip
    verified = _one(named, "verified (naming this body)", problems)
    launched = _one([r for r in of_launch if r.get("op") == "launched"], "launched", problems)
    try:
        computed = art.compute_export_digest(Path(export_dir)).digest
    except (ExportError, OSError) as exc:
        computed = None
        problems.append(f"the export digest cannot be computed: {exc}")
    if computed is not None:
        if retained is not None and retained.get("export_digest") != computed:
            problems.append("the retained export digest is not the digest of the exported bytes")
        if verified is not None and verified.get("export_digest") != computed:
            problems.append("the verified row's export digest is not that of the exported bytes")
        if claimed_export != computed:
            problems.append("the bundle's export digest is not that of the exported bytes")
    for row in (retained, verified):
        if row is not None and row.get("run_id") != run_id:
            problems.append(f"the {row.get('op')} row is of another run")
    if verified is not None:
        key = lm.derive_keys(owner_key).bundle
        mac = hmac.new(key, trust._BUNDLE_DOMAIN + bundle_body, "sha256").hexdigest()
        if not hmac.compare_digest(mac, str(verified.get("bundle_mac"))):
            problems.append("the bundle's MAC rebuilt from the owner key is not the recorded one")
    if launched is not None and (
        launched.get("spec_digest"), launched.get("execution_sha"),
        launched.get("collector_session"), launched.get("collector_key_sha256"),
    ) != (
        grant.get("spec_digest"), grant.get("execution_sha"),
        grant.get("collector_session"), grant.get("collector_key_sha256"),
    ):  # fmt: skip
        problems.append("the bundle's grant is not the launch the record names")
    if replay is not None and computed is not None:
        problems.extend(_replayed(replay, export_dir, body, grant, computed, launched))
    return OfflineResult(tuple(problems))


def _replayed(
    r: ReplayCheck,
    export_dir: Path,
    body: Mapping[str, Any],
    grant: Mapping[str, Any],
    computed: str,
    launched: Mapping[str, Any] | None,
) -> list[str]:
    """W62 D-14: the replay run again outside the VM."""
    key_sha = hashlib.sha256(r.collector.key).hexdigest()
    if launched is None or launched.get("collector_key_sha256") != key_sha:
        return ["the collector given for the replay is not the launch's"]
    with tempfile.TemporaryDirectory(prefix="e6-offline-") as d:
        work = Path(d) / "work"
        work.mkdir(mode=0o700)
        result = r.replay_export(
            Path(export_dir), approved_spec_digest=grant.get("spec_digest"),
            execution_sha=grant.get("execution_sha"),
            approval_commit=grant.get("approval_commit"), expected_digest=computed,
            key=r.record_key, trust=r.collector, workdir=work,
            preflight_ledger=dict(r.preflight_ledger),
        )  # fmt: skip
        evidence = getattr(result, "evidence", None)
        if result.verdict is None or evidence is None:
            return ["the replay outside the VM did not reconstruct the run"]
        out: list[str] = []
        try:
            again = digest(_rebased(evidence, work, Path(str(body.get("evidence_dir")))))
        except ObservationError as exc:
            return [f"the replayed evidence cannot be bound: {exc}"]
        if again != body.get("evidence_digest"):
            out.append("the replayed evidence digest is not the bundle's")
        if [result.verdict.result, list(result.verdict.reasons)] != body.get("replay"):
            out.append("the replayed verdict is not the bundle's")
        return out


def _rebased(evidence: Any, work: Path, retained: Path) -> Any:
    """The replayed evidence bound to the place the authority retained its
    files (the bundle's ``evidence_dir``; the same names), as the authority's
    own replay bound it: every path under ``work`` moved there."""

    def moved(path: Any) -> Any:
        if isinstance(path, Path) and work in path.parents:
            return retained / path.relative_to(work)
        return path

    def source(value: Any) -> Any:
        if isinstance(value, cases.DiagnosticSource):
            return dataclasses.replace(value, record_path=moved(value.record_path))
        return value

    return dataclasses.replace(
        evidence,
        record_path=moved(evidence.record_path),
        executions=tuple(
            dataclasses.replace(x, diagnostic=source(x.diagnostic)) for x in evidence.executions
        ),
        independents=tuple(
            dataclasses.replace(ix, evidence=source(ix.evidence))
            if isinstance(getattr(ix, "evidence", None), cases.DiagnosticSource)
            else ix
            for ix in evidence.independents
        ),
        p1_snapshots=tuple(
            dataclasses.replace(s, path=moved(s.path)) for s in evidence.p1_snapshots
        ),
    )


def main(argv: list[str]) -> int:
    if len(argv) != 4:
        print(__doc__.split("usage")[1].strip(), file=sys.stderr)
        return 2
    record, export, body, key = argv
    result = offline_check(
        Path(record).read_bytes(), Path(export), Path(body).read_bytes(), Path(key).read_bytes()
    )
    print("PASS" if result.ok else "FAIL")
    for problem in result.problems:
        print(problem)
    return 0 if result.ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
