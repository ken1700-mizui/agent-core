"""``python -m agent_core_supervisor serve``: the Deadline Supervisor service.

It refuses to run (exit 2, nothing served) unless all of these hold, because
without them it cannot guarantee anything and P2 must refuse every start:
- it runs under systemd (``INVOCATION_ID`` set and /run/systemd/system exists),
  so ``Restart=`` and ``WatchdogSec=`` apply;
- the delegated cgroup root is on cgroup v2 (A1; ``deploy/deadline-supervisor``).
There is no option to skip these checks.
"""

from __future__ import annotations

import argparse
import json
import os
import posixpath
import socket
import stat
import sys
import threading
import time
from pathlib import Path

from agent_core.types.supervisor import LAYOUTS
from agent_core_supervisor.cgroups import (
    CgroupV2,
    cgroup2_location,
    cgroup_of_pid,
    parse_mountinfo,
    prepare_a1_subtree,
)
from agent_core_supervisor.diagnostic import DiagnosticWriter
from agent_core_supervisor.server import SupervisorServer
from agent_core_supervisor.supervisor import Supervisor, system_boot_clock, system_stamp_ns
from agent_core_supervisor.transition import check_transition


def systemd_unavailable() -> str | None:
    if not os.environ.get("INVOCATION_ID"):
        return "not started by systemd (no INVOCATION_ID)"
    if not Path("/run/systemd/system").is_dir():
        return "systemd is not the init system"
    return None


def a1_root(unit: Path) -> Path | str:
    """The ``sandboxes`` root inside this process's own delegated cgroup, or
    why not (the given directory is not where the kernel says we are, or it
    is not ours)."""
    if systemd_unavailable() is not None:
        return "not started by systemd"
    try:
        mounts = parse_mountinfo(Path("/proc/self/mountinfo").read_text())
    except (OSError, ValueError) as exc:
        return f"no mountinfo: {exc}"
    own = cgroup_of_pid(os.getpid())
    where = cgroup2_location(Path(os.path.realpath(unit)), mounts)
    if own is None or where is None:
        return "the unit's cgroup cannot be located"
    leaf = posixpath.normpath(own)
    if leaf not in (where, posixpath.join(where, "supervisor")):
        return f"--cgroup-root is not this unit's cgroup ({where} vs {leaf})"
    if os.lstat(unit).st_uid != os.geteuid():
        return "the unit's cgroup is not delegated to this user"
    try:
        return prepare_a1_subtree(unit, pid=os.getpid())
    except OSError as exc:
        return f"cannot prepare the delegated subtree: {exc}"


def _notify(message: str) -> None:
    address = os.environ.get("NOTIFY_SOCKET")
    if not address:
        return
    target = "\0" + address[1:] if address.startswith("@") else address
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
        s.sendto(message.encode(), target)


def _key(path: Path) -> bytes:
    if stat.S_IMODE(path.stat().st_mode) & 0o077:
        raise SystemExit("the key file must not be readable by group or others")
    return bytes.fromhex(path.read_text().strip())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="agent_core_supervisor")
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init")  # DS-01: the only way a record is created
    init.add_argument("--record", type=Path, required=True)
    init.add_argument("--key-file", type=Path, required=True)
    serve = commands.add_parser("serve")
    serve.add_argument("--socket", type=Path, required=True)
    serve.add_argument("--record", type=Path, required=True)
    serve.add_argument("--key-file", type=Path, required=True)
    serve.add_argument("--cgroup-root", type=Path, required=True)
    serve.add_argument("--p2-uid", type=int, required=True)
    serve.add_argument("--tick-s", type=float, default=1.0)
    serve.add_argument("--cgroup-layout", choices=LAYOUTS, default="systemd")
    # D59 (D58-04): read-only; run with the service stopped (its lock free)
    check = commands.add_parser("check-transition")
    check.add_argument("--record", type=Path, required=True)
    check.add_argument("--key-file", type=Path, required=True)
    check.add_argument("--cgroup-root", type=Path, required=True)
    check.add_argument("--cgroup-layout", choices=LAYOUTS, default="systemd")
    args = parser.parse_args(argv)
    if args.command == "check-transition":
        report = check_transition(
            args.record,
            _key(args.key_file),
            CgroupV2(args.cgroup_root, require_owner=args.cgroup_layout == "a1-parent"),
            layout=args.cgroup_layout,
            boot=system_boot_clock,
        )
        print(
            json.dumps(
                {
                    "ready": report.ready,
                    "snapshot_clear": report.clear,
                    "reasons": list(report.reasons),
                }
            ),
            flush=True,
        )
        return 0 if report.clear else 3  # a snapshot: never an authorization (D60-R01)
    if args.command == "init":
        Supervisor.initialize(args.record, _key(args.key_file))
        print("record created", flush=True)
        return 0
    root = args.cgroup_root
    if args.cgroup_layout == "a1-parent":
        # A1 (E5-R03): --cgroup-root is this unit's own delegated cgroup. Refuse
        # anything else, then move into a leaf and use <unit>/sandboxes.
        found = a1_root(args.cgroup_root)
        if isinstance(found, str):
            print(f"refused: {found}", file=sys.stderr, flush=True)
            return 2
        root = found
    cgroups = CgroupV2(root, require_owner=args.cgroup_layout == "a1-parent")
    for reason in (systemd_unavailable(), cgroups.unavailable()):
        if reason is not None:
            print(f"refused: {reason}", file=sys.stderr, flush=True)
            return 2
    key = _key(args.key_file)
    instance = f"ds-{os.getpid()}-{time.time_ns()}"
    ds = Supervisor.open(
        record_path=args.record,
        key=key,
        cgroups=cgroups,
        instance_id=instance,
        layout=args.cgroup_layout,
        # D41: systemd's id of this start of the unit (a new one after every stop)
        invocation=os.environ.get("INVOCATION_ID") or None,
    )
    if ds.record_id is not None:
        # D59 (D57 4.4, option A): its own thread; a failure never stops enforcement.
        # D61 (D60-R02): not even a failure to start it.
        try:
            ds.attach_diagnostic(DiagnosticWriter(args.record, key, ds.record_id))
        except Exception as exc:  # noqa: BLE001 -- evidence only (L2)
            print(f"diagnostic record unavailable: {type(exc).__name__}", file=sys.stderr)
    server = SupervisorServer(ds, key=key, p2_uid=args.p2_uid)

    def enforce() -> None:
        # D59: a cycle per period counted from each cycle's start, or sooner at
        # the earliest deadline B (or when a registration re-plans it)
        while True:
            ds.tick(woke_ns=system_stamp_ns())
            _notify("WATCHDOG=1")
            ds.wait_next(args.tick_s)

    threading.Thread(target=enforce, daemon=True).start()
    if args.socket.exists():
        args.socket.unlink()
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
        listener.bind(str(args.socket))
        os.chmod(args.socket, 0o660)
        listener.listen(16)
        _notify("READY=1")
        print(f"serving ({ds.status().health.value})", flush=True)
        while True:
            conn, _ = listener.accept()
            threading.Thread(target=server.serve_connection, args=(conn,), daemon=True).start()


if __name__ == "__main__":
    sys.exit(main())
