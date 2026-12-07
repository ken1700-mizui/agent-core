"""D121 (W61 2.7 and 5; W53-W60; D117 9 judgment 2): capability discovery
shows the facts the W-C6 judge reads, on FAKE roots only.

- PF-01 saves each required tracepoint's print format (``format`` files);
- PF-05 shows the ``docker-default`` AppArmor profile line and
  ``/etc/docker/daemon.json`` (W53, W55);
- PF-06 (item 14's temporary container): the image ID from ``docker image
  inspect --format '{{.Id}}'`` text (W59, W60: no line is no work image),
  its cgroup under the delegated parent and the parent's owner;
- PF-07: the approved accounts, every group they are in, the docker,
  agentcore-ipc and DS groups, the Docker socket and the authority's store
  and key with their extended-ACL fact (W56), the DS's capabilities.

A fact that cannot be read leaves its item out (UNCONFIRMED); a fact shown
absent is left out of the item and the judge FAILS it. The files a role
must own are owned by the running UID (UID 1000: that UID is given to the
role) or chowned to the role's UID (UID 0). On the frozen tree (B 433b323)
``pf06``, ``pf07``, ``NEEDS_ADAPTERS`` and the ``discover`` arguments do
not exist and PF-01 saves no formats: every test here fails.
"""

from __future__ import annotations

import importlib
import json
import os
import stat
from pathlib import Path
from typing import Any

import pytest

from support import e6_capabilities as cap
from support import e6_evidence as e6
from support.e6_spec_fixture import USERS, WORK_IMAGE_ID
from support.e6_tracefs import DEFAULT_FORMATS

mw = importlib.import_module("test_weekend_capabilities")
EXPECTED = mw.EXPECTED
DS_PID, CONTAINER_PID = 4343, 4444
ROOT_RUN = os.geteuid() == 0
ROLE_UIDS = {"p1": 52001, "p2": 52002, "ds": 52003, "collector": 52004, "authority": 52005,
             "harness": 52006}  # fmt: skip
DOCKER_GID = os.getegid() if not ROOT_RUN else 52999
IPC_GID = 990
CAP_ZERO = "0000000000000000"


def _uids(owner_role: str) -> dict[str, int]:
    """The roles' UIDs: at UID 1000 the role that owns the files is the
    running UID (files cannot be given away); at UID 0 the files are chowned."""
    uids = dict(ROLE_UIDS)
    if not ROOT_RUN:
        uids[owner_role] = os.geteuid()
    return uids


def _own(path: Path, uid: int) -> None:
    if ROOT_RUN:
        os.chown(path, uid, DOCKER_GID, follow_symlinks=False)


def _world(
    tmp_path: Path, *, owner_role: str = "authority", parent_role: str = "ds", **change: Any
) -> dict[str, Any]:
    """A fake root with the approved layout (``change``: relative path ->
    text, or None to leave the file out)."""
    root = mw._root(tmp_path)
    uids = _uids(owner_role)
    primary = {role: 53000 + ROLE_UIDS[role] % 1000 for role in USERS}
    passwd = "".join(
        f"{USERS[r]}:x:{uids[r]}:{primary[r]}::/nonexistent:/usr/sbin/nologin\n" for r in USERS
    )
    groups = "".join(f"{USERS[r]}:x:{primary[r]}:{'agentcore-p2' if r == 'ds' else ''}\n"
                     for r in USERS)  # fmt: skip
    groups += (
        f"docker:x:{DOCKER_GID}:agentcore-p2\nagentcore-ipc:x:{IPC_GID}:agentcore-p1,agentcore-p2\n"
    )
    files: dict[str, Any] = {
        "etc/passwd": "root:x:0:0:root:/root:/bin/bash\n" + passwd,
        "etc/group": "root:x:0:\n" + groups,
        f"proc/{DS_PID}/status": f"Name:\tsupervisor\nCapEff:\t{CAP_ZERO}\nCapBnd:\t0\n",
        f"proc/{CONTAINER_PID}/cgroup": "0::/agentcore.slice/docker-1.scope\n",
        **change,
    }
    for relative, text in files.items():
        path = root / relative
        if text is None:
            path.unlink(missing_ok=True)
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    (root / "run").mkdir(exist_ok=True)
    sock = root / "run/docker.sock"
    os.mknod(sock, 0o600 | stat.S_IFSOCK)
    os.chmod(sock, 0o060)  # the group (docker) alone: P2 reaches it, the owner does not
    store = root / EXPECTED.authority_store_path[1:]
    store.mkdir(parents=True)
    key = root / EXPECTED.anchor_key_path[1:]
    key.write_text("synthetic\n")
    os.chmod(key, 0o400)
    os.chmod(store, 0o700)
    for path in (sock, key, store):
        _own(path, uids["authority"])
    _own(root / "sys/fs/cgroup/agentcore.slice", uids[parent_role])
    return {"root": root, "uids": uids}


def _facts(w: dict[str, Any], **kw: Any) -> dict[str, Any]:
    args: dict[str, Any] = {"expected": EXPECTED, "ds_pid": DS_PID, **kw}
    found: dict[str, Any] = mw._discover(w["root"], **args)
    return found


def _judged(facts: dict[str, Any], item: str) -> e6.Verdict:
    return e6.judge_preflight(facts, EXPECTED)[item]


# ---------------------------------------------------------------- PF-01


def test_pf01_saves_each_tracepoints_print_format(tmp_path: Path) -> None:
    facts = mw._discover(mw._root(tmp_path))
    assert facts["PF-01"]["formats"] == DEFAULT_FORMATS


@pytest.mark.parametrize(
    "text",
    [
        None,  # no format file
        'name: x\nprint fmt: "pid=%d\\n"\n',  # an escape that is not \" or \\
        "name: x\nformat:\n",  # no print fmt line
    ],
)
def test_an_unusable_format_is_left_out(tmp_path: Path, text: str | None) -> None:
    root = mw._root(tmp_path)
    path = root / "sys/kernel/tracing/events/signal/signal_generate/format"
    path.unlink()
    if text is not None:
        path.write_text(text)
    saved = mw._discover(root)["PF-01"]["formats"]
    assert "signal:signal_generate" not in saved
    assert set(saved) == set(DEFAULT_FORMATS) - {"signal:signal_generate"}


def test_a_linked_format_file_is_not_read(tmp_path: Path) -> None:
    root = mw._root(tmp_path)
    path = root / "sys/kernel/tracing/events/sched/sched_process_exit/format"
    path.unlink()
    path.symlink_to(root / "sys/kernel/tracing/events/sched/sched_process_fork/format")
    assert "sched:sched_process_exit" not in mw._discover(root)["PF-01"]["formats"]


# ---------------------------------------------------------------- PF-05


def _pf05(tmp_path: Path, **change: str) -> dict[str, Any]:
    found: dict[str, Any] = mw._discover(mw._root(tmp_path, **change))
    return found


PROFILES = "sys/kernel/security/apparmor/profiles"
DAEMON = "etc/docker/daemon.json"


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({PROFILES: f"{mw.PROFILE} (enforce)\ndocker-default (complain)\n"},
         "the docker-default AppArmor profile is not enforcing"),
        ({PROFILES: f"{mw.PROFILE} (enforce)\n"},
         "the docker-default AppArmor profile is not shown"),
        ({DAEMON: json.dumps({**e6.REQUIRED_DAEMON_JSON, "icc": True})},
         "daemon.json is not the approved one"),
        ({DAEMON: '{"icc": false, "icc": false}'}, "daemon.json is not the approved one"),
        ({DAEMON: "not json"}, "daemon.json is not the approved one"),
    ],
)  # fmt: skip
def test_pf05_shows_the_profile_line_and_daemon_json(
    tmp_path: Path, change: dict[str, str], why: str
) -> None:
    verdict = _judged(_pf05(tmp_path, **change), "PF-05")
    assert verdict.result == e6.FAIL
    assert any(why in r for r in verdict.reasons), verdict.reasons


def test_pf05_a_daemon_json_key_given_twice_is_not_the_approved_file(tmp_path: Path) -> None:
    """A key given twice is refused even when its last value would make the
    approved file (JSON keeps the last: the approved one would be shown)."""
    approved = dict(e6.REQUIRED_DAEMON_JSON)
    first = next(iter(approved))
    text = "{" + json.dumps(first) + ': "other", ' + json.dumps(approved)[1:]
    assert json.loads(text) == approved
    facts = _pf05(tmp_path, **{DAEMON: text})
    assert "daemon_json" not in facts["PF-05"]
    verdict = _judged(facts, "PF-05")
    assert verdict.result == e6.FAIL
    assert any("daemon.json is not the approved one" in r for r in verdict.reasons)


def test_pf05_without_daemon_json_fails(tmp_path: Path) -> None:
    root = mw._root(tmp_path)
    (root / DAEMON).unlink()
    facts = mw._discover(root)
    assert "daemon_json" not in facts["PF-05"]
    verdict = _judged(facts, "PF-05")
    assert verdict.result == e6.FAIL
    assert "daemon.json is not the approved one" in verdict.reasons[0]


def test_pf05_shows_the_facts_it_read(tmp_path: Path) -> None:
    pf05 = _pf05(tmp_path)["PF-05"]
    assert pf05["docker_default_profile"] == "docker-default (enforce)"
    assert pf05["daemon_json"] == dict(e6.REQUIRED_DAEMON_JSON)


@pytest.mark.parametrize("kind", ["directory", "link", "two_lines", "no_profiles"])
def test_pf05_is_left_out_when_a_fact_cannot_be_read(tmp_path: Path, kind: str) -> None:
    root = mw._root(tmp_path)
    if kind == "directory":
        (root / DAEMON).unlink()
        (root / DAEMON).mkdir()
    elif kind == "link":
        (root / DAEMON).rename(root / "etc/docker/approved.json")
        (root / DAEMON).symlink_to("approved.json")
    elif kind == "two_lines":
        (root / PROFILES).write_text("docker-default (enforce)\ndocker-default (complain)\n")
    else:
        (root / PROFILES).unlink()
    facts = mw._discover(root)
    assert "PF-05" not in facts
    assert _judged(facts, "PF-05").result == e6.UNCONFIRMED


# ---------------------------------------------------------------- PF-06


def _pf06(w: dict[str, Any], text: str = WORK_IMAGE_ID + "\n", **kw: Any) -> dict[str, Any]:
    return _facts(w, image_inspect=text, container_pid=kw.pop("container_pid", CONTAINER_PID))


def test_pf06_shows_the_temporary_container(tmp_path: Path) -> None:
    w = _world(tmp_path, owner_role="ds")
    facts = _pf06(w)
    assert facts["PF-06"] == {
        "image_id": WORK_IMAGE_ID,
        "container_cgroup_under_parent": True,
        "parent_owner_uid": w["uids"]["ds"],
    }
    assert _judged(facts, "PF-06").result == e6.PASS


def test_pf06_with_no_work_image_is_unconfirmed(tmp_path: Path) -> None:
    facts = _pf06(_world(tmp_path, owner_role="ds"), "")
    assert facts["PF-06"] == {"image_id": None}
    verdict = _judged(facts, "PF-06")
    assert verdict.result == e6.UNCONFIRMED
    assert "no work image" in verdict.reasons[0]


@pytest.mark.parametrize(
    ("text", "cgroup", "why"),
    [
        ("sha256:" + "8" * 64 + "\n", None, "is not the approved work image"),
        ("abc\n", None, "image ID of the temporary container is malformed"),
        (None, "0::/other.slice/docker-1.scope\n", "A1 placement"),
        (None, "0::/agentcore.slice\n", "A1 placement"),
        (None, "0::/agentcore.slicex/docker-1.scope\n", "A1 placement"),
    ],
)
def test_pf06_wrong_facts_fail(
    tmp_path: Path, text: str | None, cgroup: str | None, why: str
) -> None:
    change = {} if cgroup is None else {f"proc/{CONTAINER_PID}/cgroup": cgroup}
    w = _world(tmp_path, owner_role="ds", **change)
    verdict = _judged(_pf06(w, *([text] if text is not None else [])), "PF-06")
    assert verdict.result == e6.FAIL
    assert any(why in r for r in verdict.reasons), verdict.reasons


def test_pf06_parent_not_owned_by_the_ds_fails(tmp_path: Path) -> None:
    w = _world(tmp_path, owner_role="authority", parent_role="authority")  # not the DS's
    verdict = _judged(_pf06(w), "PF-06")
    assert verdict.result == e6.FAIL
    assert verdict.reasons == ("the parent cgroup is not owned by the DS UID",)


@pytest.mark.parametrize(
    ("text", "change", "kw"),
    [
        (WORK_IMAGE_ID + "\n" + WORK_IMAGE_ID + "\n", {}, {}),
        (WORK_IMAGE_ID + "\n", {}, {"container_pid": None}),
        (WORK_IMAGE_ID + "\n", {f"proc/{CONTAINER_PID}/cgroup": None}, {}),
        (WORK_IMAGE_ID + "\n", {f"proc/{CONTAINER_PID}/cgroup": "0::/a/b\n0::/c/d\n"}, {}),
        (WORK_IMAGE_ID + "\n", {f"proc/{CONTAINER_PID}/cgroup": "1:cpu:/x\n"}, {}),
    ],
)
def test_pf06_is_left_out_when_it_cannot_be_read(
    tmp_path: Path, text: str, change: dict[str, Any], kw: dict[str, Any]
) -> None:
    facts = _pf06(_world(tmp_path, owner_role="ds", **change), text, **kw)
    assert "PF-06" not in facts
    assert _judged(facts, "PF-06").result == e6.UNCONFIRMED


def test_pf06_needs_its_adapter_text(tmp_path: Path) -> None:
    assert "PF-06" not in _facts(_world(tmp_path, owner_role="ds"))


# ---------------------------------------------------------------- PF-07


def test_pf07_shows_the_approved_layout(tmp_path: Path) -> None:
    w = _world(tmp_path)
    facts = _facts(w)
    pf07 = facts["PF-07"]
    assert pf07["users"] == {r: {"name": USERS[r], "uid": w["uids"][r]} for r in USERS}
    assert pf07["groups"]["p2"]["gids"][0] == pf07["groups"]["p2"]["primary"]
    assert set(pf07["groups"]["p2"]["gids"]) == {53002, DOCKER_GID, IPC_GID, 53003}
    assert pf07["docker_socket"] == {"uid": w["uids"]["authority"], "gid": DOCKER_GID,
                                     "mode": "0060", "extended_acl": False}  # fmt: skip
    assert pf07["protected_stores"]["anchor_key"]["mode"] == "0400"
    assert pf07["protected_stores"]["authority_store"]["is_dir"] is True
    assert (pf07["docker_group_gid"], pf07["ipc_group_gid"], pf07["ds_group_gid"]) == (
        DOCKER_GID, IPC_GID, 53003,
    )  # fmt: skip
    verdict = _judged(facts, "PF-07")
    assert verdict.result == e6.PASS, verdict.reasons


def _without(text: str, name: str) -> str:
    return "".join(ln + "\n" for ln in text.splitlines() if not ln.startswith(f"{name}:"))


@pytest.mark.parametrize(
    ("edit", "why"),
    [
        (lambda r: (r / "etc/group").write_text((r / "etc/group").read_text().replace(
            f"docker:x:{DOCKER_GID}:agentcore-p2\n",
            f"docker:x:{DOCKER_GID}:agentcore-p2,agentcore-p1\n")),
         "P1 is in the docker group"),
        (lambda r: (r / "etc/passwd").write_text(_without((r / "etc/passwd").read_text(),
                                                          USERS["harness"])),
         "the users are not the approved roles"),
        (lambda r: (r / f"proc/{DS_PID}/status").write_text("CapEff:\t0000000000000400\n"),
         "the DS keeps a capability"),
        (lambda r: (r / "etc/group").write_text(_without((r / "etc/group").read_text(),
                                                         "agentcore-ipc")),
         "the agentcore-ipc and agentcore-ds groups are not shown"),
        (lambda r: os.chmod(r / "run/docker.sock", 0o066),  # noqa: S103 -- a fake root
         "can reach the Docker socket"),
        (lambda r: os.chmod(r / EXPECTED.anchor_key_path[1:], 0o440), "the anchor_key"),
    ],
)  # fmt: skip
def test_pf07_wrong_facts_fail(tmp_path: Path, edit: Any, why: str) -> None:
    w = _world(tmp_path)
    edit(w["root"])
    verdict = _judged(_facts(w), "PF-07")
    assert verdict.result == e6.FAIL
    assert any(why in r for r in verdict.reasons), verdict.reasons


def _drop_key(root: Path) -> None:
    (root / EXPECTED.anchor_key_path[1:]).unlink()


@pytest.mark.parametrize(
    ("edit", "kw"),
    [
        (lambda r: (r / f"proc/{DS_PID}/status").unlink(), {}),
        (lambda r: None, {"ds_pid": None}),
        (lambda r: (r / "run/docker.sock").unlink(), {}),
        (_drop_key, {}),
        (lambda r: (r / "etc/passwd").write_text("a:x:1:1::/:/bin/sh\na:x:2:2::/:/bin/sh\n"), {}),
        (lambda r: (r / "etc/passwd").write_text("a:x:1:1\n"), {}),
        (lambda r: (r / "etc/group").write_text("docker:x:abc:\n"), {}),
    ],
)  # fmt: skip
def test_pf07_is_left_out_when_it_cannot_be_read(tmp_path: Path, edit: Any, kw: Any) -> None:
    w = _world(tmp_path)
    edit(w["root"])
    facts = _facts(w, **kw)
    assert "PF-07" not in facts
    assert _judged(facts, "PF-07").result == e6.UNCONFIRMED


def _linked_key(root: Path) -> None:
    key = root / EXPECTED.anchor_key_path[1:]
    key.rename(key.with_name("real.key"))
    key.symlink_to("real.key")  # a link to a key that would pass


def _plain_socket(root: Path) -> None:
    sock = root / "run/docker.sock"
    stats = sock.stat()
    sock.unlink()
    sock.write_text("")  # a regular file where the socket is
    os.chmod(sock, 0o060)
    if ROOT_RUN:
        os.chown(sock, stats.st_uid, stats.st_gid)


def _two_cap_lines(root: Path) -> None:
    (root / f"proc/{DS_PID}/status").write_text(f"CapEff:\t{CAP_ZERO}\nCapEff:\t{CAP_ZERO}\n")


@pytest.mark.parametrize("edit", [_linked_key, _plain_socket, _two_cap_lines])
def test_pf07_is_left_out_for_a_link_a_non_socket_or_two_cap_lines(
    tmp_path: Path, edit: Any
) -> None:
    """A protected store that is a link (never followed), a Docker socket
    that is not a socket, or a status with two ``CapEff`` lines: unknown,
    never a fact (the item is left out)."""
    w = _world(tmp_path)
    edit(w["root"])
    facts = _facts(w)
    assert "PF-07" not in facts
    assert _judged(facts, "PF-07").result == e6.UNCONFIRMED


def test_pf07_needs_the_approved_expectation(tmp_path: Path) -> None:
    w = _world(tmp_path)
    assert "PF-07" not in mw._discover(w["root"], ds_pid=DS_PID)


@pytest.mark.parametrize(
    ("acl_on", "names", "why"),
    [
        ("docker.sock", ["system.posix_acl_access"], "the Docker socket has an extended ACL"),
        ("agentcore-e6-authority", ["system.posix_acl_default"],
         "the authority_store has an extended ACL"),
        ("anchor.key", ["system.posix_acl_access", "user.x"], "the anchor_key has an extended ACL"),
        ("docker.sock", OSError("not supported"), "the ACL of the Docker socket is not shown"),
    ],
)  # fmt: skip
def test_pf07_reads_the_acl_fact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, acl_on: str, names: Any, why: str
) -> None:
    w = _world(tmp_path)
    real = cap._xattr_names

    def listed(path: str) -> list[str]:
        if path.rpartition("/")[2] == acl_on:
            if isinstance(names, OSError):
                raise names
            return list(names)
        return real(path)

    monkeypatch.setattr(cap, "_xattr_names", listed)
    verdict = _judged(_facts(w), "PF-07")
    assert verdict.result == e6.UNCONFIRMED
    assert verdict.reasons == (why,)


def test_the_acl_fact_is_read_from_the_entry_not_its_link(tmp_path: Path) -> None:
    w = _world(tmp_path)
    sock = w["root"] / "run/docker.sock"
    sock.unlink()
    sock.symlink_to("/run/docker.sock")  # a link is never followed: no socket shown
    assert "PF-07" not in _facts(w)


def test_discover_names_what_needs_adapters() -> None:
    assert cap.NEEDS_ADAPTERS == ("PF-06", "PF-07")
    assert tuple(f"PF-{n:02d}" for n in range(8, 16)) == cap.NOT_DISCOVERABLE
