"""D124 (P126 INFO #5): a Docker error in P2's restart recovery ends P2 with
a reason, on the closed side.

``python -m agent_core_broker serve`` runs ``recover_backend`` before
``serve`` (D122-1 decision 10). ``recover_backend`` catches only the
staging clean-up error; a Docker error of a removal (a DELETE answered 500)
left ``main`` as an exception (a traceback), with the broker still open.
Now ``main`` ends with a reason (``SystemExit`` carrying the text, exit
status 1), closes the broker, and never serves: no START is taken while a
leftover may still exist (the closed side, as before). Any other exception
is not caught here (it is not a backend's answer; never swallowed).
Synthetic: the fake backend, a temporary record; nothing is served."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

from agent_core_broker import __main__ as broker_main
from agent_core_broker.docker_api import DockerError
from agent_core_broker.server import Broker


def _args(tmp: Path) -> list[str]:
    key = tmp / "broker.key"
    key.write_text("11" * 32)
    os.chmod(key, 0o600)
    record = tmp / "p2.db"
    assert broker_main.main(["init", "--record", str(record), "--key-file", str(key)]) == 0
    return [
        "serve", "--socket", str(tmp / "p2.sock"), "--record", str(record),
        "--key-file", str(key), "--p1-uid", str(os.getuid()),
        "--diagnostics-without-supervisor",
    ]  # fmt: skip


@pytest.fixture
def seen(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    seen: dict[str, Any] = {"served": 0, "closed": 0}
    real_close = Broker.close

    def serve(self: Broker, *a: Any, **k: Any) -> None:
        seen["served"] += 1

    def close(self: Broker) -> None:
        seen["closed"] += 1
        real_close(self)

    monkeypatch.setattr(Broker, "serve", serve)
    monkeypatch.setattr(Broker, "close", close)
    return seen


def test_d124_a_docker_error_in_the_recovery_ends_p2_with_a_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, seen: dict[str, Any]
) -> None:
    def recover(self: Broker) -> list[str]:
        raise DockerError("synthetic: Docker DELETE answered 500", 500)

    monkeypatch.setattr(Broker, "recover_backend", recover)
    with pytest.raises(SystemExit) as ended:
        broker_main.main(_args(tmp_path))
    reason = ended.value.code
    assert isinstance(reason, str)  # printed to stderr, exit status 1
    assert reason.startswith("the backend recovery failed (nothing is served): DockerError: ")
    assert "Docker DELETE answered 500" in reason
    assert seen["served"] == 0
    assert seen["closed"] == 1


def test_d124_another_exception_of_the_recovery_is_not_caught(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, seen: dict[str, Any]
) -> None:
    def recover(self: Broker) -> list[str]:
        raise RuntimeError("synthetic: not a backend answer")

    monkeypatch.setattr(Broker, "recover_backend", recover)
    with pytest.raises(RuntimeError, match="not a backend answer"):
        broker_main.main(_args(tmp_path))
    assert seen["served"] == 0


def test_d124_a_clean_recovery_still_serves(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, seen: dict[str, Any]
) -> None:
    assert broker_main.main(_args(tmp_path)) == 0
    assert seen["served"] == 1
