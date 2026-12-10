"""D128 (B5): P2 takes only a Deadline Supervisor port its requests can
bound, BY DEFAULT.

D122 (D122-1 decision 4) made the requirement an option of ``Broker.open``
that P2's own launch (``python -m agent_core_broker``) turned on; a caller
that said nothing got a broker that accepted an unbounded (in-process) port.
Now the requirement is the default of ``Broker.open`` and of ``Broker``: a
port without ``time_limit`` refuses every START unless the caller says, in
so many words, that it does not require one -- which only the tests'
in-process broker (``broker_world.make_broker``) does.

Synthetic only: the fake sandbox and the in-process supervisor."""

from __future__ import annotations

import ast
import inspect
from pathlib import Path
from typing import Any

import pytest
import test_d122_p2_cleanup as d122  # type: ignore[import-not-found]

from agent_core.types.ids import BrokerInstanceId
from agent_core_broker import __main__ as broker_main
from agent_core_broker.server import Broker
from support import broker_world as bw
from support import builders as b

m21 = d122.m21


def _reopened(tmp_path: Path, wrap: bool, **kw: Any) -> tuple[Broker, Any]:
    """P2 opened again over the same record and supervisor, as a caller that
    passes only ``kw`` about the requirement would open it."""
    first = bw.make_broker(tmp_path / "p2")
    ds, sandbox = first.ds, first.sandbox  # type: ignore[attr-defined]
    first.close()
    broker = Broker.open(
        record_path=bw.record_path(tmp_path / "p2"),
        sandbox=sandbox,
        key=bw.KEY,
        p1_uid=bw.UID,
        instance_id=b.new_id(BrokerInstanceId),
        clock=bw.ManualMonotonic(),
        allowed_profiles=frozenset({bw.PROFILE}),
        supervisor=d122._Bounded(ds) if wrap else ds,
        **kw,
    )
    return broker, sandbox


@pytest.mark.parametrize("function", [Broker.open, Broker.__init__])
def test_b_1_the_requirement_is_the_default(function: Any) -> None:
    """B-1 (new): the default of ``require_bounded_supervisor`` is True."""
    assert inspect.signature(function).parameters["require_bounded_supervisor"].default is True


def test_b_2_by_default_an_unbounded_port_refuses_every_start(tmp_path: Path) -> None:
    """B-2 (new): a broker opened without a word about the requirement, over
    a port without ``time_limit``, refuses the START before anything is
    created or registered."""
    broker, sandbox = _reopened(tmp_path, wrap=False)
    assert m21._start(broker) == m21.DEADLINE_UNAVAILABLE
    assert sandbox.created == {}
    assert sandbox.runs == {}
    broker.close()


def test_b_3_by_default_a_bounded_port_starts(tmp_path: Path) -> None:
    """B-3 (held): the same broker over a port with ``time_limit`` starts."""
    broker, sandbox = _reopened(tmp_path, wrap=True)
    assert m21._start(broker) == "answered"
    assert len(sandbox.runs) == 1
    broker.close()


def test_b_4_only_an_explicit_word_takes_an_unbounded_port(tmp_path: Path) -> None:
    """B-4 (held): ``require_bounded_supervisor=False``, said by the caller,
    is the one way to a broker that starts over an unbounded port."""
    broker, sandbox = _reopened(tmp_path, wrap=False, require_bounded_supervisor=False)
    assert m21._start(broker) == "answered"
    assert len(sandbox.runs) == 1
    broker.close()


def _flags(function: Any) -> list[ast.expr]:
    tree = ast.parse(inspect.getsource(function))
    return [
        kw.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        for kw in node.keywords
        if kw.arg == "require_bounded_supervisor"
    ]


def test_b_5_the_tests_broker_says_so_and_p2s_launch_never_does() -> None:
    """B-5 (new): the tests' in-process broker passes the requirement as a
    named argument (its own parameter, False unless a test asks); P2's own
    launch passes the constant True and nothing in ``src`` passes False."""
    builder = _flags(bw.make_broker)
    assert len(builder) == 1
    assert isinstance(builder[0], ast.Name)
    assert builder[0].id == "require_bounded_supervisor"
    assert (
        inspect.signature(bw.make_broker).parameters["require_bounded_supervisor"].default is False
    )
    launch = _flags(broker_main.main)
    assert len(launch) == 1
    assert isinstance(launch[0], ast.Constant)
    assert launch[0].value is True
    src = Path(inspect.getfile(Broker)).resolve().parents[1]
    said: list[str] = []
    for path in sorted(src.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Call):
                said += [
                    f"{path.name}:{node.lineno}"
                    for kw in node.keywords
                    if kw.arg == "require_bounded_supervisor"
                    and not (isinstance(kw.value, ast.Constant) and kw.value.value is True)
                    and not (isinstance(kw.value, ast.Name) and path.name == "server.py")
                ]
    assert said == []
