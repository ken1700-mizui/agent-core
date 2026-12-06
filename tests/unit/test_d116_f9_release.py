"""D116 (F9, B only; a problem from before D114): FC-08's world releases
every descriptor it opened.

``fc08_world`` took P1's set-up from ``sandbox_world.setup``, which also makes
a broker of its own (with its own Deadline Supervisor: an execution record, a
supervisor record and their locks). FC-08 never used that broker and never
closed it: every FC-08 run left three files open (``execution.log.lock``,
``deadline-supervisor.log`` and its lock) until the garbage collector, and the
default set ran out of descriptors on B unless the limit was raised.

D116: the unused broker and its supervisor are closed when the world is made;
a run that is released (``close``) or finished (``finish``) leaves no
descriptor open under its directory, and none more than before it started.
"""

from __future__ import annotations

import gc
import os
from pathlib import Path

from support import e6_fc08 as f08


def _open_under(where: Path) -> list[str]:
    found: list[str] = []
    for name in os.listdir("/proc/self/fd"):
        try:
            target = os.readlink(f"/proc/self/fd/{name}")
        except FileNotFoundError:
            continue  # the descriptor listdir itself used, closed since
        if target.startswith(str(where)):
            found.append(target)
    return sorted(found)


def _count() -> int:
    return len(os.listdir("/proc/self/fd"))


def test_a_released_fc08_run_leaves_no_descriptor_open(tmp_path: Path) -> None:
    gc.collect()
    before = _count()
    run = f08.fc08_run(tmp_path / "run", standalone=True)
    run.close()
    # no collection here: what is still open is what the release left open
    assert _open_under(tmp_path) == []
    assert _count() <= before


def test_a_finished_fc08_run_leaves_no_descriptor_open(tmp_path: Path) -> None:
    gc.collect()
    before = _count()
    run = f08.fc08_run(tmp_path / "run", standalone=True)
    run.finish()
    assert _open_under(tmp_path) == []
    assert _count() <= before


def test_the_world_alone_holds_only_its_own_parts(tmp_path: Path) -> None:
    world = f08.fc08_world(tmp_path / "w")
    try:
        held = _open_under(tmp_path / "w" / "p1" / "p2")
        assert held == []  # the set-up's own broker is closed at once
    finally:
        for part in (world.broker.close, world.ds.close, world.st.close):
            part()
    assert _open_under(tmp_path) == []
