"""W15: a process-separated synthetic collection session -- authority,
launcher (this process), collector and execution subject (child processes),
independent verifier. Synthetic credentials; no OS-isolation claim."""

from __future__ import annotations

import dataclasses
from pathlib import Path

from support.e6_collector_process import MAX_FRAME
from support.e6_observations import Binding
from support.e6_separation import (
    COLLECTOR,
    SUBJECT,
    CollectionSession,
    SessionLimits,
    run_session,
    verify_session,
)

BINDING = Binding("run-1", "env-synthetic", "c" * 64, "d" * 64, "record-1")
RECORD_LEN = 100


def test_w15_a_normal_session_is_sealed_and_verifies() -> None:
    session = CollectionSession.new(BINDING)
    result = run_session(session, "normal")
    assert result.status == "sealed", result.errors
    assert result.errors == []
    check = verify_session(result.stream, session, RECORD_LEN)
    assert check.contrary == ()
    assert check.missing == ()
    assert [o.invocation_id for o in check.valid] == ["inv-0", "inv-1"]


def test_w15_the_subject_never_holds_a_key() -> None:
    session = CollectionSession.new(BINDING)
    result = run_session(session, "probe")
    assert result.probe == {"env_names": [], "argv": ["probe"]}
    assert session.trust.key.hex() not in " ".join(result.subject_argv)
    assert session.trust.key.hex() not in str(result.probe)


def test_w15_another_session_s_key_never_verifies() -> None:
    session = CollectionSession.new(BINDING)
    result = run_session(session, "normal")
    other = CollectionSession.new(BINDING)
    assert verify_session(result.stream, other, RECORD_LEN).contrary
    rebound = dataclasses.replace(session, binding=dataclasses.replace(BINDING, run_id="run-2"))
    assert verify_session(result.stream, rebound, RECORD_LEN).contrary


def test_w15_invocation_reuse_is_refused_by_the_collector() -> None:
    session = CollectionSession.new(BINDING)
    result = run_session(session, "reuse")
    assert result.status == "sealed"
    assert any("reused" in e for e in result.errors)
    check = verify_session(result.stream, session, RECORD_LEN)
    assert [o.invocation_id for o in check.valid] == ["inv-0"]


def test_w15_the_subject_cannot_forge_signed_fields() -> None:
    session = CollectionSession.new(BINDING)
    result = run_session(session, "forge")
    assert any("may not set" in e for e in result.errors)
    check = verify_session(result.stream, session, RECORD_LEN)
    assert check.valid == ()  # nothing forwarded; the empty stream is still sealed


def test_w15_message_and_request_bounds_hold() -> None:
    session = CollectionSession.new(BINDING)
    flooded = run_session(session, "flood", limits=SessionLimits(max_requests=5))
    assert any("too many requests" in e for e in flooded.errors)
    assert len(verify_session(flooded.stream, session, 2000).valid) == 5
    huge = run_session(CollectionSession.new(BINDING), "huge")
    assert any("over the line bound" in e for e in huge.errors)
    assert MAX_FRAME == 64 << 10


def test_w15_an_interrupted_collection_is_never_complete() -> None:
    session = CollectionSession.new(BINDING)
    result = run_session(session, "normal", interrupt_after=1)
    assert result.status == "interrupted"
    assert result.stream == []
    check = verify_session(result.stream, session, RECORD_LEN)
    assert check.missing  # no seal: incomplete, never evidence


def test_w15_record_linkage_is_bounded_by_the_record() -> None:
    session = CollectionSession.new(BINDING)
    result = run_session(session, "normal")
    check = verify_session(result.stream, session, record_len=1)  # positions beyond it
    assert check.contrary


def test_w15_the_children_are_fixed_scripts_of_this_repository() -> None:
    for script in (COLLECTOR, SUBJECT):
        assert script.is_file()
        assert Path(script).parent.name == "support"
