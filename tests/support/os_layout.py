"""The OS layout the P1/P2 OS-user tests need (E-2, D17; E5-R04, D24).

Defined once here: ``os_world`` checks it before a test and names exactly
what is missing; ``tools/e5/setup_host.sh`` applies it inside the disposable
E-5 runner (``python -m support.os_layout apply``). Nothing wider than this:
each state directory is its user's own (0700); the socket directory belongs
to P2 with the shared ``agentcore-ipc`` group (setgid, no access for others).
The development environment already has it (made for E-2); this module never
changes a host by itself outside the runner.
"""

from __future__ import annotations

import grp
import os
import pwd
import stat
import sys
from dataclasses import dataclass
from pathlib import Path

IPC_GROUP = "agentcore-ipc"
IPC_MEMBERS = ("agentcore-p1", "agentcore-p2")


@dataclass(frozen=True)
class Entry:
    path: Path
    owner: str
    group: str
    mode: int


LAYOUT = (
    Entry(Path("/var/lib/agentcore-p1"), "agentcore-p1", "agentcore-p1", 0o700),
    Entry(Path("/var/lib/agentcore-p2"), "agentcore-p2", "agentcore-p2", 0o700),
    Entry(Path("/run/agentcore"), "agentcore-p2", IPC_GROUP, 0o2750),
)


def problems() -> list[str]:
    """What differs from the layout (empty: usable)."""
    found = []
    try:
        members = set(grp.getgrnam(IPC_GROUP).gr_mem)
    except KeyError:
        return [f"no group {IPC_GROUP}"]
    for user in IPC_MEMBERS:
        if user not in members:
            found.append(f"{user} is not in {IPC_GROUP}")
    for entry in LAYOUT:
        try:
            st = os.lstat(entry.path)
        except FileNotFoundError:
            found.append(f"{entry.path} is missing")
            continue
        if not stat.S_ISDIR(st.st_mode) or stat.S_ISLNK(st.st_mode):
            found.append(f"{entry.path} is not a directory")
            continue
        try:
            owner = pwd.getpwuid(st.st_uid).pw_name
            group = grp.getgrgid(st.st_gid).gr_name
        except KeyError:
            found.append(f"{entry.path} has an unknown owner")
            continue
        if (owner, group) != (entry.owner, entry.group):
            found.append(f"{entry.path} is {owner}:{group}, not {entry.owner}:{entry.group}")
        if stat.S_IMODE(st.st_mode) != entry.mode:
            found.append(f"{entry.path} has mode {stat.S_IMODE(st.st_mode):o}, not {entry.mode:o}")
    return found


def apply() -> None:
    """Make the layout (root; only inside the disposable E-5 runner)."""
    if os.environ.get("GITHUB_ACTIONS") != "true" or os.geteuid() != 0:
        raise SystemExit("refused: only as root inside the E-5 runner")
    for entry in LAYOUT:
        entry.path.mkdir(exist_ok=True)
        os.chown(entry.path, pwd.getpwnam(entry.owner).pw_uid, grp.getgrnam(entry.group).gr_gid)
        entry.path.chmod(entry.mode)


if __name__ == "__main__":
    if sys.argv[1:] == ["apply"]:
        apply()
    left = problems()
    print("\n".join(left) if left else "layout ok")
    sys.exit(1 if left else 0)
