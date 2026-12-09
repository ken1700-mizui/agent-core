"""D123 (W-C3a; W62 5.2, 5.3): the formal acceptance uses the retained
evidence only through the C6 pipeline (``e6_launcher.acceptance_pipeline``).

The tests run over the trusted launcher's world (``support.e6_formal_world``)
in A's evidence forms: (a) the population run with a producer P1 journal,
(a1) the population run with a P1 snapshot (U6 runs), (b) DIAG-01. A clean run
ends at ``synthetic provenance never qualifies`` (the permit's provenance).

Kinds (W62 5.1, D-12): "new" properties fail before the correction and pass
after; "held" properties pass before and after and kill their mutants
(M-C3-*) after it. Each test names its W62 number. J-1, J-2, F-1..F-6 and N2
(D-4) are W-C3b (B, D124). Synthetic only: temporary directories, the real
supervisor over fakes, the C6 pipeline in this process.
"""

from __future__ import annotations

import ast
import contextlib
import dataclasses
import fcntl
import gc
import hashlib
import hmac
import importlib
import inspect
import os
import subprocess
import sys
import textwrap
from collections import Counter
from pathlib import Path
from types import MappingProxyType, ModuleType, SimpleNamespace
from typing import Any

import pytest

from agent_core.adapters.sqlite_journal import SqliteJournal
from agent_core_supervisor.diagnostic import RequiredObservation, verify_diagnostic
from support import e6_cases as cases
from support import e6_evidence as e6
from support import e6_formal_world as fw
from support import e6_harness as harness
from support import e6_launcher as lm
from support import e6_p1_journal as p1j
from support import e6_trust as trust
from support import e6_use_trace as tr
from support import supervisor_world as dsw
from support.e6_observations import canonical, digest

d72: Any = importlib.import_module("test_d72_a_diag")

FORMS = ("a", "a1", "b")
CLEAN = (e6.UNCONFIRMED, fw.SYNTHETIC)


# ---------------------------------------------------------------- the world


def run_of(where: Path, form: str) -> tuple[e6.RunSpec, cases.RunEvidence, Any]:
    if form == "a":
        spec, ev, _ = harness.population_run(where)
        return spec, ev, None
    if form == "a1":
        spec, ev, _ = harness.population_run(where, dynamic=1)
        return spec, ev, fw.snapshot_journal(ev)
    spec, ev = d72._diag_run(where)
    return spec, ev, None


def world(tmp: Path, mp: pytest.MonkeyPatch, form: str = "a", **kw: Any) -> SimpleNamespace:
    spec, ev, journal = run_of(tmp / "ds", form)
    if "evidence" in kw:
        ev = kw.pop("evidence")(ev)
    return fw.make_world(tmp, mp, spec, ev, journal=kw.pop("journal", journal), **kw)


def verdict(v: e6.Verdict) -> tuple[str, tuple[str, ...]]:
    return v.result, tuple(v.reasons)


def at_use(mp: pytest.MonkeyPatch, action: Any) -> list[Any]:
    """Run ``action()`` at the start of the use of the verified evidence --
    the C6 pipeline's ``use`` (after stage 9), or, before W-C3, the use of the
    D85-B copy (``e6_trust._accept``). Returns the use's leases (C6) or
    evidence (before), in order."""
    seen: list[Any] = []
    if hasattr(lm, "acceptance_pipeline"):
        from support import e6_c6 as c6

        real = c6.Pipeline.consume

        def consume(self: Any, evidence: object, use: Any) -> Any:
            def wrapped(lease: Any) -> Any:
                seen.append(lease)
                action()
                return use(lease)

            return real(self, evidence, wrapped)

        mp.setattr(c6.Pipeline, "consume", consume)
    else:
        real_accept = trust._accept  # type: ignore[attr-defined]  # the tree before W-C3 only

        def accept(*a: Any, **k: Any) -> Any:
            seen.append(a[1])
            action()
            return real_accept(*a, **k)

        mp.setattr(trust, "_accept", accept)
    return seen


def retained(bundle: Any) -> Path:
    return Path(bundle.evidence_dir)


def lock_free(path: Path) -> bool:
    fd = os.open(path, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(fd, fcntl.LOCK_UN)
        return True
    except BlockingIOError:
        return False
    finally:
        os.close(fd)


def tamper(path: Path, write: Any) -> None:
    """``write(path)`` as the owner (the retained files are read-only; the
    mode is given back afterwards)."""
    mode = os.stat(path).st_mode & 0o7777
    os.chmod(path, mode | 0o200)
    try:
        write(path)
    finally:
        os.chmod(path, mode)


def append(data: bytes) -> Any:
    def write(path: Path) -> None:
        with open(path, "ab") as f:
            f.write(data)

    return write


def fds() -> int:
    """The open descriptors, after a collection: garbage an EARLIER test left
    (a pipeline that kept its lock on purpose) is not counted for or against
    this one; a descriptor still referenced is counted."""
    gc.collect()
    return len(os.listdir("/proc/self/fd"))


def has(v: e6.Verdict, text: str) -> bool:
    return any(text in r for r in v.reasons)


# ---------------------------------------------------------------- N1 (W62 5.2)


@pytest.mark.parametrize("form", FORMS)
def test_n1_1_a_file_renamed_over_during_the_use_is_found_after_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, form: str
) -> None:
    """N1-1 (new): after stage 9 a same-name file replaces the retained
    record by rename; the use reads the verified bytes and stage 12 finds the
    change: FAIL (``E6_C6_POST_DIGEST``)."""
    w = world(tmp_path, monkeypatch, form)
    bundle = w.verify()
    d = retained(bundle)

    def replace() -> None:
        data = (d / fw.RECORD).read_bytes()
        (d / "new").write_bytes(data + b"\n")
        os.chmod(d / "new", 0o600)
        os.rename(d / "new", d / fw.RECORD)

    at_use(monkeypatch, replace)
    v = w.formal(bundle)
    assert v.result == e6.FAIL
    assert has(v, "E6_C6_POST_DIGEST"), v.reasons


@pytest.mark.parametrize("form", FORMS)
def test_n1_2_the_retained_directory_replaced_during_the_use_and_before_the_next(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, form: str
) -> None:
    """N1-2 (held): the directory replaced during the use does not change
    what is used (the held descriptor); before the next acceptance the place
    check (D-10) refuses it."""
    w = world(tmp_path, monkeypatch, form)
    bundle = w.verify()

    def swap(d: Path) -> None:
        moved = d.with_name(d.name + "-away")
        os.rename(d, moved)
        d.mkdir(mode=0o700)
        for name in os.listdir(moved):
            (d / name).write_bytes((moved / name).read_bytes())
            os.chmod(d / name, 0o600)

    with monkeypatch.context() as m:
        at_use(m, lambda: swap(retained(bundle)))
        assert verdict(w.formal(bundle)) == CLEAN
    # a second bundle (the first is used once, D-8), replaced before its use
    other = w.verify()
    swap(retained(other))
    second = trust.formal_acceptance(
        w.spec, other, anchor=w.launcher.anchor, collector=w.launch.collector,
        ledger=w.launcher.ledger,
    )  # fmt: skip
    assert second.result == e6.FAIL
    assert has(second, "the retained evidence"), second.reasons


@pytest.mark.parametrize("form", FORMS)
def test_n1_3_the_same_inode_rewritten_in_place_during_the_use_is_found(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, form: str
) -> None:
    """N1-3 (new): the same inode rewritten in place during the use: FAIL at
    stage 12."""
    w = world(tmp_path, monkeypatch, form)
    bundle = w.verify()
    target = retained(bundle) / fw.RECORD

    def rewrite() -> None:
        data = bytearray(target.read_bytes())
        data[0] ^= 0x01

        def write(path: Path) -> None:
            fd = os.open(path, os.O_WRONLY)
            try:
                os.pwrite(fd, bytes(data[:1]), 0)
            finally:
                os.close(fd)

        tamper(target, write)

    at_use(monkeypatch, rewrite)
    v = w.formal(bundle)
    assert v.result == e6.FAIL
    assert has(v, "E6_C6_POST_DIGEST"), v.reasons


@pytest.mark.parametrize("form", ["a", "b"])
def test_n1_4_another_process_rewrites_the_source_during_the_use(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, form: str
) -> None:
    """N1-4 (new; synthetic stand-in for another UID: another process of the
    harness's UID, run at UID 0 and 1000): FAIL at stage 12."""
    w = world(tmp_path, monkeypatch, form)
    bundle = w.verify()
    target = retained(bundle) / (fw.RECORD + ".diag")
    code = textwrap.dedent(
        """
        import os, sys
        mode = os.stat(sys.argv[1]).st_mode & 0o7777
        os.chmod(sys.argv[1], mode | 0o200)
        fd = os.open(sys.argv[1], os.O_WRONLY | os.O_APPEND)
        os.write(fd, b"x")
        os.close(fd)
        os.chmod(sys.argv[1], mode)
        """
    )

    def other() -> None:
        subprocess.run([sys.executable, "-I", "-c", code, str(target)], check=True, timeout=60)

    at_use(monkeypatch, other)
    v = w.formal(bundle)
    assert v.result == e6.FAIL
    assert has(v, "E6_C6_POST_DIGEST"), v.reasons


@pytest.mark.parametrize("form", FORMS)
def test_n1_6_content_changed_before_the_verification(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, form: str
) -> None:
    """N1-6 (held): a retained file changed before the formal acceptance:
    FAIL."""
    w = world(tmp_path, monkeypatch, form)
    bundle = w.verify()
    target = retained(bundle) / (fw.RECORD + ".diag")
    tamper(target, append(b"x"))
    assert w.formal(bundle).result == e6.FAIL


@pytest.mark.parametrize("form", FORMS)
def test_n1_7_a_lasting_change_is_found_before_the_release(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, form: str
) -> None:
    """N1-7 (new): changed during the use and not restored: FAIL before the
    release; afterwards nothing is held (lock, lease, descriptors)."""
    w = world(tmp_path, monkeypatch, form)
    bundle = w.verify()
    d = retained(bundle)
    before = fds()
    at_use(monkeypatch, lambda: tamper(d / (fw.RECORD + ".head"), append(b"{}\n")))
    v = w.formal(bundle)
    assert v.result == e6.FAIL
    assert has(v, "E6_C6_POST_DIGEST"), v.reasons
    assert lock_free(d / (fw.RECORD + ".lock"))
    taken = w.launcher.ledger._take_lease(bundle.evidence_dir)
    assert not isinstance(taken, str)
    w.launcher.ledger._end_lease(bundle.evidence_dir)
    assert fds() == before


@pytest.mark.parametrize("form", ["a", "b"])
def test_n1_8_lock_contention_and_a_lock_of_another_inode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, form: str
) -> None:
    """N1-8 (held): the record held by another supervisor, or the lock file
    replaced: FAIL; no lock, lease or descriptor is left."""
    w = world(tmp_path, monkeypatch, form)
    bundle = w.verify()
    lock = retained(bundle) / (fw.RECORD + ".lock")
    before = fds()
    fd = os.open(lock, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        v = w.formal(bundle)
    finally:
        os.close(fd)
    assert v.result == e6.FAIL
    assert fds() == before
    os.rename(lock, lock.with_name("old-lock"))
    lock.write_bytes(b"")
    os.chmod(lock, 0o600)
    assert w.formal(bundle).result == e6.FAIL
    assert fds() == before


@pytest.mark.parametrize("kind", ["symlink", "fifo", "mode", "extra"])
def test_n1_9_unsafe_objects_in_the_retained_directory_fail_without_blocking(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    """N1-9 (held): a symlink, a FIFO, a loose mode or an extra entry in the
    retained directory: FAIL, without blocking."""
    w = world(tmp_path, monkeypatch, "a")
    bundle = w.verify()
    d = retained(bundle)
    target = d / (fw.RECORD + ".diag.head")
    if kind == "symlink":
        data = target.read_bytes()
        target.unlink()
        (tmp_path / "elsewhere").write_bytes(data)
        os.symlink(tmp_path / "elsewhere", target)
    elif kind == "fifo":
        target.unlink()
        os.mkfifo(target, 0o600)
    elif kind == "mode":
        os.chmod(target, 0o666)  # noqa: S103 -- the loose mode under test
    else:
        (d / "extra").write_bytes(b"x")
        os.chmod(d / "extra", 0o600)
    assert w.formal(bundle).result == e6.FAIL


def test_n1_10_the_use_takes_a_live_lease_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """N1-10 (new): the formal use takes a C6 ``Lease`` only, and only while
    it is live: anything else is refused by type."""
    w = world(tmp_path, monkeypatch, "a")
    bundle = w.verify()
    leases = at_use(monkeypatch, lambda: None)
    assert verdict(w.formal(bundle)) == CLEAN
    for wrong in (object(), bundle.evidence, b"bytes"):
        with pytest.raises(TypeError):
            cases._accept_verified(w.spec, bundle.evidence, wrong, w.launch.collector)
    (lease,) = leases
    assert not lease.active
    with pytest.raises(Exception, match="E6_C6"):
        cases._accept_verified(w.spec, bundle.evidence, lease, w.launch.collector)


def test_n1_11_a_bundle_is_formally_accepted_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """N1-11 (new, D-8): the same bundle's second formal acceptance is
    refused at once (FAIL); so is one that overlaps the first."""
    w = world(tmp_path, monkeypatch, "a")
    bundle = w.verify()
    inner: list[e6.Verdict] = []

    def overlap() -> None:
        inner.append(w.formal(bundle))

    with monkeypatch.context() as m:
        at_use(m, overlap)
        assert verdict(w.formal(bundle)) == CLEAN
    assert inner[0].result == e6.FAIL
    again = trust.formal_acceptance(
        w.spec, bundle, anchor=w.launcher.anchor, collector=w.launch.collector,
        ledger=w.launcher.ledger,
    )  # fmt: skip
    assert again.result == e6.FAIL
    assert has(again, "already"), again.reasons


# ---------------------------------------------------------------- S (structure)


@pytest.mark.parametrize("form", FORMS)
def test_s_1_the_use_performs_no_operation_on_evidence_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, form: str
) -> None:
    """S-1 (new): every file system audit event and stat-family call of the
    use stage, not filtered by path: none, but C5's ``:memory:``."""
    w = world(tmp_path, monkeypatch, form)
    bundle = w.verify()
    trace = tr.install(monkeypatch)
    v = w.formal(bundle)
    tr.stop()
    assert verdict(v) == CLEAN
    assert trace.entered("use") == 1, "the use stage was not traced"
    assert trace.evidence("use") == [], trace.counted("use")
    if form == "a1":  # U6 ran on C5
        assert ("sqlite3.connect", ":memory:") in trace.ops("use")


@pytest.mark.parametrize("form", FORMS)
def test_s_2_the_formal_acceptance_opens_by_descriptor_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, form: str
) -> None:
    """S-2 (new): the whole formal acceptance opens no path; it opens names
    relative to the held descriptor only at stage 3 (the lock), 5 and 12 (each
    retained file once), and checks the retained place once (D-10)."""
    w = world(tmp_path, monkeypatch, form)
    bundle = w.verify()
    trace = tr.install(monkeypatch)
    v = w.formal(bundle)
    tr.stop()
    assert verdict(v) == CLEAN
    ops = trace.evidence("formal")
    absolute = [(e, t) for e, t in ops if tr.kind(t) == "absolute"]
    assert absolute == [("os.lstat", bundle.evidence_dir)], absolute
    assert [t for _, t in ops if tr.kind(t) == "proc-fd"] == []
    opened = Counter(t for e, t in ops if e == "open" and tr.kind(t) == "descriptor-relative")
    files = sorted(set(bundle.retained) - {fw.RECORD + ".lock"})
    assert opened == Counter({fw.RECORD + ".lock": 1, **{n: 2 for n in files}}), opened


def test_s_3_the_measure_counts_descriptors_proc_fd_and_relative_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """S-3: the measure itself (M-C3-20 restores P108's filter by the
    retained path): an operation through ``/proc/self/fd``, a name relative to
    a descriptor, a descriptor read and a stat are all counted."""
    d = tmp_path / "retained"
    d.mkdir()
    (d / "f").write_bytes(b"x")
    trace = tr.install(monkeypatch)
    dir_fd = os.open(d, os.O_RDONLY | os.O_DIRECTORY)
    try:
        with tr.stage("use"):
            fd = os.open("f", os.O_RDONLY, dir_fd=dir_fd)
            os.read(fd, 1)
            os.close(fd)
            with open(f"/proc/self/fd/{dir_fd}/f", "rb") as f:
                f.read()
            with contextlib.suppress(FileNotFoundError):
                os.stat(tmp_path / "missing")
            os.listdir(dir_fd)
    finally:
        os.close(dir_fd)
        tr.stop()
    counted = trace.counted("use")
    assert counted["descriptor-relative"] >= 1
    assert counted["proc-fd"] >= 1
    assert counted["descriptor"] >= 2  # the read and the listing
    assert counted["absolute"] >= 1


_FORBIDDEN_ATTRS = frozenset({"record_path", "path"})
_FORBIDDEN_CALLS = frozenset({
    "verify", "inspect", "reconstruct", "open", "copyfile", "load_record", "open_read_only",
    "contained_diagnostic", "content_identity", "copy", "copy2", "read_bytes", "read_text",
})  # fmt: skip


def _judge_modules() -> dict[str, ModuleType]:
    from support import e6_independent

    return {"e6_cases": cases, "e6_independent": e6_independent, "e6_p1_journal": p1j}


def _functions(mods: dict[str, ModuleType]) -> dict[str, ast.FunctionDef]:
    out: dict[str, ast.FunctionDef] = {}
    for name, mod in mods.items():
        tree = ast.parse(inspect.getsource(mod))
        for node in tree.body:
            if isinstance(node, ast.FunctionDef):
                out[f"{name}.{node.name}"] = node
    return out


def _reachable(start: str) -> tuple[set[str], dict[str, ast.FunctionDef]]:
    mods = _judge_modules()
    funcs = _functions(mods)
    by_name: dict[str, list[str]] = {}
    for key in funcs:
        by_name.setdefault(key.split(".", 1)[1], []).append(key)
    seen, todo = set(), [start]
    while todo:
        key = todo.pop()
        if key in seen:
            continue
        seen.add(key)
        for node in ast.walk(funcs[key]):
            names: list[str] = []
            if isinstance(node, ast.Name):
                names.append(node.id)
            elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
                names.append(node.attr)  # a module's function (``p1j.reconstruct``)
            for n in names:
                todo.extend(k for k in by_name.get(n, ()) if k not in seen)
    return seen, funcs


def test_s_4_the_verified_use_reaches_no_path_operation() -> None:
    """S-4 (new): no function reachable from ``_accept_verified`` names a
    path field or a path reader (AST)."""
    seen, funcs = _reachable("e6_cases._accept_verified")
    found: list[str] = []
    for key in sorted(seen):
        for node in ast.walk(funcs[key]):
            if (
                isinstance(node, ast.Attribute)
                and node.attr in _FORBIDDEN_ATTRS
                and not (isinstance(node.value, ast.Name) and node.value.id == "os")
            ):
                found.append(f"{key}: .{node.attr}")
            if isinstance(node, ast.Call):
                f = node.func
                called = f.id if isinstance(f, ast.Name) else f.attr if isinstance(
                    f, ast.Attribute) else ""  # fmt: skip
                if called in _FORBIDDEN_CALLS:
                    found.append(f"{key}: {called}(")
    assert len(seen) > 5, sorted(seen)
    assert found == [], found


# ---------------------------------------------------------------- D (digests)


def test_d_1_the_rows_through_c6_digest_as_the_rows_read_by_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D-1: ``digest(list(rows))`` of the diagnostic read by path (C4) and of
    the C6 lease's rows (a JSON round trip) are the same."""
    w = world(tmp_path, monkeypatch, "b")
    bundle = w.verify()
    spec = w.spec
    by_path = verify_diagnostic(
        retained(bundle) / fw.RECORD, dsw.DS_KEY, spec.manifest.record_id, spec.diag_scope,
        required=list(spec.diag_required), run_id=spec.run_id,
    )  # fmt: skip
    leases = at_use(monkeypatch, lambda: None)
    rows: list[Any] = []
    real = cases._accept_verified

    def spy(s: Any, ev: Any, lease: Any, *a: Any, **k: Any) -> Any:
        rows.append(lease.diagnostic_rows())
        return real(s, ev, lease, *a, **k)

    monkeypatch.setattr(cases, "_accept_verified", spy)
    assert verdict(w.formal(bundle)) == CLEAN
    assert leases
    assert rows
    assert by_path.complete
    assert by_path.rows
    assert digest(list(by_path.rows)) == digest(rows[0])


def _resign_bundle(w: Any, bundle: Any, domain: bytes, **changes: Any) -> Any:
    changed = dataclasses.replace(bundle, **changes)
    key = w.launcher.anchor.key
    mac = hmac.new(key, domain + changed.body(), "sha256").hexdigest()
    return dataclasses.replace(changed, mac=mac)


def test_d_2_a_v1_bundle_and_a_body_without_the_launch_or_sizes_fail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D-2 (new): a bundle signed under the v1 domain, one without its launch,
    and one whose retained sizes changed (unsigned, and signed again) fail."""
    w = world(tmp_path, monkeypatch, "a")
    bundle = w.verify()
    v1 = _resign_bundle(w, bundle, b"agent-core/e6-verified-run/v1\n")
    assert w.formal(v1).result == e6.FAIL
    assert trust._BUNDLE_DOMAIN == b"agent-core/e6-verified-run/v2\n"
    nolaunch = _resign_bundle(w, bundle, trust._BUNDLE_DOMAIN, launch_id="")
    assert w.formal(nolaunch).result == e6.FAIL
    sizes = {n: s + 1 for n, s in bundle.sizes.items()}
    assert w.formal(dataclasses.replace(bundle, sizes=sizes)).result == e6.FAIL
    assert w.formal(_resign_bundle(w, bundle, trust._BUNDLE_DOMAIN, sizes=sizes)).result == (
        e6.FAIL
    )


# the DIAG-01 evidence digest computed once on the tree before W-C3 (A 1a51f1b)
D3_DIGEST_BEFORE_D125B = "ff08ae030ce3718f00ff1178d3be9991994964022e081acf8eefc85e70a10210"
# D125b (changed expectation, D125b-1 2 / W49 3.2 2): the identity now holds
# the domain and the collection's id, so the pinned digest changed; computed
# once on A after the change, with the collection id below
D3_DIGEST = "f29e94ffd6534f118614846ab90e10c4da5847007c01b1852a23b77a8d7b9210"


def test_d_3_the_diag_01_evidence_digest_is_unchanged() -> None:
    """D-3: the DIAG-01 observation's ``evidence_digest`` (the source's type
    name and identity) is a fixed value, the same at another path and key.
    D125b: re-pinned (the identity gained the domain and the collection; the
    value before D125b is no longer produced)."""
    required = (
        RequiredObservation(kind="removal", target="r-1", episode="e-1", site="release",
                            count=1, fields=("result", "start_ns", "return_ns")),
    )  # fmt: skip
    source = cases.DiagnosticSource(
        record_path=Path("/nonexistent/d123/deadline-supervisor.log"), key=b"k" * 32,
        record_id="0123456789abcdef0123456789abcdef", scope="s1", run_id="run-1",
        required=required, collection_id="fedcba9876543210fedcba9876543210",
    )  # fmt: skip
    assert digest(source) == D3_DIGEST
    assert digest(source) != D3_DIGEST_BEFORE_D125B
    moved = dataclasses.replace(source, record_path=Path("/elsewhere/x.log"), key=b"o" * 32)
    assert digest(moved) == D3_DIGEST


# ---------------------------------------------------------------- J (P1 journal)


def test_j_3_the_journal_read_by_path_and_by_c5_is_the_same_record(
    tmp_path: Path,
) -> None:
    """J-3 (new): ``reconstruct`` (path) and ``reconstruct_verified`` (C5 over
    the head image) give the same ``P1Record``, field by field."""
    _spec, ev, _ = harness.population_run(tmp_path / "ds", dynamic=1)
    (snap,) = ev.p1_snapshots
    attempts = sorted({str(o.payload["attempt_id"]) for o in ev.observations
                       if o.payload.get("final") is True})  # fmt: skip
    assert attempts
    image = fw.sqlite_image(Path(snap.path))
    for attempt in attempts:
        by_path = p1j.reconstruct(snap, attempt)
        with SqliteJournal.open_verified_bytes(image, max_bytes=len(image)) as journal:
            by_c5 = p1j.reconstruct_verified(journal, snap, attempt)
        assert dataclasses.asdict(by_c5) == dataclasses.asdict(by_path)
    with SqliteJournal.open_verified_bytes(image, max_bytes=len(image)) as journal:
        assert hashlib.sha256(p1j.dump_verified(journal)).hexdigest() == snap.digest


def test_j_4_a_formal_run_without_a_p1_journal_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """J-4 (new, D-2): no confirmed P1 journal: FAIL."""
    w = world(tmp_path, monkeypatch, "a", confirm=False)
    bundle = w.verify()
    v = w.formal(bundle)
    assert v.result == e6.FAIL, v.reasons


# ---------------------------------------------------------------- B (sources)


def _changed_source(ev: cases.RunEvidence, field: str, value: Any) -> cases.RunEvidence:
    """The DIAG-01 source with one identity field changed, and its
    observation's evidence digest made for the changed source (as a
    compromised collector would sign it; the world signs every row again)."""
    (ix,) = [i for i in ev.independents if isinstance(i.evidence, cases.DiagnosticSource)]
    old = digest(ix.evidence)
    new_ix = dataclasses.replace(ix, evidence=dataclasses.replace(ix.evidence, **{field: value}))
    new = digest(new_ix.evidence)

    def row(o: Any) -> Any:
        if o.payload.get("evidence_digest") != old:
            return o
        payload = MappingProxyType(canonical({**o.payload, "evidence_digest": new}))
        return dataclasses.replace(o, payload=payload)

    return dataclasses.replace(
        ev,
        independents=tuple(new_ix if i is ix else i for i in ev.independents),
        observations=tuple(row(o) for o in ev.observations),
    )


def _b1_changes(ev: cases.RunEvidence) -> list[tuple[str, Any]]:
    (ix,) = [i for i in ev.independents if isinstance(i.evidence, cases.DiagnosticSource)]
    s = ix.evidence
    return [
        ("required", tuple(s.required)[:-1]),
        ("approved_empty", not s.approved_empty),
        ("run_id", s.run_id + "-other"),
        ("scope", s.scope + "-other"),
        ("record_id", "f" * 32),
    ]


@pytest.mark.parametrize("n", range(5))
def test_b_1_a_diag_01_source_not_of_the_approved_collection_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, n: int
) -> None:
    """B-1 (DIAG-01): each identity field of the source (required,
    approved_empty, run_id, scope, record_id) changed, even when the
    collector signs it: FAIL (not the approved collection)."""
    holder: dict[str, Any] = {}

    def change(ev: cases.RunEvidence) -> cases.RunEvidence:
        field, value = _b1_changes(ev)[n]
        holder["field"] = field
        return _changed_source(ev, field, value)

    w = world(tmp_path, monkeypatch, "b", evidence=change)
    v = w.formal(w.verify())
    assert v.result == e6.FAIL, (holder, v.reasons)


def test_b_2_a_source_with_another_key_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """B-2 (DIAG-01): a source naming another key, even when the collector
    signs it: FAIL. (The removal sources, U5, are form (d): B, D124.)"""
    w = world(
        tmp_path, monkeypatch, "b", evidence=lambda ev: _changed_source(ev, "key", b"\x01" * 32)
    )
    assert w.formal(w.verify()).result == e6.FAIL


def test_b_3_a_source_path_elsewhere_does_not_change_the_verdict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """B-3 (new, D-10): the bundle's DIAG-01 source moved to another place
    after retention (only its path; the evidence digest holds no path, so the
    bundle still binds it): the verdict does not change -- the formal path
    never reads it (the D85 "moved out of the bundle" case)."""
    w = world(tmp_path, monkeypatch, "b")
    bundle = w.verify()
    moved = dataclasses.replace(
        bundle.evidence,
        independents=tuple(
            dataclasses.replace(
                i,
                evidence=dataclasses.replace(
                    i.evidence, record_path=tmp_path / "elsewhere" / fw.RECORD
                ),
            )
            if isinstance(i.evidence, cases.DiagnosticSource)
            else i
            for i in bundle.evidence.independents
        ),
    )
    assert moved != bundle.evidence
    assert digest(moved) == bundle.evidence_digest
    assert verdict(w.formal(dataclasses.replace(bundle, evidence=moved))) == CLEAN


# ---------------------------------------------------------------- C (outcomes)


def _diag_changed(tmp: Path, w: Any, edit: Any) -> None:
    """The record files the stand-in replay keeps, with one edit."""
    src = Path(w.state["files"])
    dst = tmp / "edited"
    dst.mkdir()
    for name in fw.RECORD_FILES:
        (dst / name).write_bytes((src / name).read_bytes())
    edit(dst)
    w.state["files"] = dst


def test_c_1_c6_outcomes_map_to_the_verdicts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """C-1 (new): the W62 2.4 table -- a use that raises and a source change
    after the use: FAIL; a budget or a deadline that runs out: UNCONFIRMED; a
    record that does not verify (C1): FAIL; an incomplete collection (C4):
    UNCONFIRMED."""
    cases_ = {}
    # E6_C6_USE
    w = world(tmp_path / "use", monkeypatch, "a")
    bundle = w.verify()
    with monkeypatch.context() as m:
        m.setattr(cases, "_accept_verified", lambda *a, **k: (_ for _ in ()).throw(
            RuntimeError("boom")))  # fmt: skip
        cases_["use"] = w.formal(bundle)
    # E6_C6_BUDGET
    w = world(tmp_path / "budget", monkeypatch, "a")
    bundle = w.verify()
    with monkeypatch.context() as m:
        m.setattr(lm, "ACCEPTANCE_READ_BYTES", 1)
        cases_["budget"] = w.formal(bundle)
    # E6_C6_DEADLINE
    w = world(tmp_path / "deadline", monkeypatch, "a")
    bundle = w.verify()
    with monkeypatch.context() as m:
        m.setattr(lm, "ACCEPTANCE_DEADLINE_MS", 0)
        cases_["deadline"] = w.formal(bundle)
    # E6_C6_VERIFY, C1: the record's head is not its record
    w = world(tmp_path / "c1", monkeypatch, "a")

    def cut(d: Path) -> None:
        lines = (d / fw.RECORD).read_bytes().splitlines(keepends=True)
        (d / fw.RECORD).write_bytes(b"".join(lines[:-1]))

    _diag_changed(tmp_path / "c1", w, cut)
    cases_["c1"] = w.formal(w.verify())
    assert cases_["use"].result == e6.FAIL
    assert has(cases_["use"], "E6_C6_USE")
    assert cases_["budget"].result == e6.UNCONFIRMED
    assert has(cases_["budget"], "E6_C6_BUDGET")
    assert cases_["deadline"].result == e6.UNCONFIRMED
    assert has(cases_["deadline"], "E6_C6_DEADLINE")
    assert cases_["c1"].result == e6.FAIL
    assert has(cases_["c1"], "E6_C6_VERIFY")
    for v in cases_.values():
        assert v.reasons[0].startswith("the retained evidence: "), v.reasons


def test_c_1_an_incomplete_collection_is_unconfirmed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """C-1 (D-6): the approved query requires an observation the collection
    lacks (C4 incomplete at stage 8): UNCONFIRMED. (The spec refuses a wider
    ``diag_required``; the authority's query is widened instead.)"""
    w = world(tmp_path, monkeypatch, "a")
    bundle = w.verify()
    extra = RequiredObservation(
        kind="removal", target="r-none", episode="e-none", site="release", count=1,
        fields=("result", "start_ns", "return_ns"),
    )  # fmt: skip
    real = lm.acceptance_query

    def wider(spec: e6.RunSpec) -> Any:
        q = real(spec)
        return dataclasses.replace(q, required=(*q.required, extra))

    monkeypatch.setattr(lm, "acceptance_query", wider)
    v = w.formal(bundle)
    assert v.result == e6.UNCONFIRMED, v.reasons
    assert has(v, "E6_C6_VERIFY"), v.reasons
    assert has(v, "C4"), v.reasons


def test_c_2_a_cleanup_that_fails_is_a_fail_and_not_retried(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """C-2 (new): the lock's release not confirmed (the disposal incomplete):
    FAIL, and the pipeline is not run again."""
    from support import e6_c6 as c6

    w = world(tmp_path, monkeypatch, "a")
    bundle = w.verify()
    runs: list[int] = []
    real_verify = c6.Pipeline.verify

    def counted(self: Any) -> Any:
        runs.append(1)
        return real_verify(self)

    monkeypatch.setattr(c6.Pipeline, "verify", counted)
    real_unlock = c6.Pipeline._unlock

    def unconfirmed(self: Any) -> None:
        real_unlock(self)  # released, then reported as not confirmed
        raise OSError("the lock's release is not confirmed (synthetic)")

    monkeypatch.setattr(c6.Pipeline, "_unlock", unconfirmed)
    v = w.formal(bundle)
    assert v.result == e6.FAIL
    assert has(v, "E6_C6_CLEANUP_INCOMPLETE"), v.reasons
    assert runs == [1]


def test_c_3_an_interruption_in_the_use_propagates_after_the_disposal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """C-3: KeyboardInterrupt in the use propagates after the disposal: no
    lock, claim, lease or descriptor is left."""
    w = world(tmp_path, monkeypatch, "a")
    bundle = w.verify()
    d = retained(bundle)
    before = fds()

    def interrupt() -> None:
        raise KeyboardInterrupt

    at_use(monkeypatch, interrupt)
    with pytest.raises(KeyboardInterrupt):
        w.formal(bundle)
    assert lock_free(d / (fw.RECORD + ".lock"))
    taken = w.launcher.ledger._take_lease(bundle.evidence_dir)
    assert not isinstance(taken, str)
    w.launcher.ledger._end_lease(bundle.evidence_dir)
    assert fds() == before
    registry = getattr(w.launcher, "_registry", None)
    assert registry is not None
    assert registry.held() == ()
