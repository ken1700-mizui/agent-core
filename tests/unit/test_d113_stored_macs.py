"""D113 (T23-F3): stored MACs read back from the liveness file, P2's execution
record and the experiment home chain.

A stored ``mac`` with a non-ASCII character went straight into
``hmac.compare_digest``, which raises ``TypeError`` for non-ASCII text. That
escaped each store's typed integrity result (UNAUTHENTIC, ExecutionRecordError,
ChainIntegrityError): the sandbox admission check (which catches only
``AgentCoreError``) let it through, and P2 failed to start instead of starting
with RECORD_UNAVAILABLE. As in D112 (T23-F1), a MAC that is not 64 lower-case
hex digits is now refused as malformed before the comparison.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from pathlib import Path

import pytest

from agent_core.adapters.heartbeat_file import HeartbeatFile
from agent_core.adapters.sqlite_home_chain import ChainIntegrityError, HomeChainStore
from agent_core.runtime.monitor import assess
from agent_core.types.ids import BrokerInstanceId, ExperimentId
from agent_core.types.monitor import Heartbeat, HeartbeatVerdict, MonitorConfig
from agent_core.types.safety import SecretKey
from agent_core_broker.fake import FakeSandbox
from agent_core_broker.record import ExecutionRecord, ExecutionRecordError, head_path
from agent_core_broker.server import Broker
from support import broker_world as bw
from support import builders as b

NON_ASCII = (
    "0" * 63 + "é",  # the C02 case
    "é" * 64,
    "٣" * 64,  # ARABIC-INDIC DIGIT THREE (a "digit", not ASCII)
    "\uff10" * 64,  # FULLWIDTH DIGIT ZERO
    "0" * 63 + "\udcff",  # a lone surrogate (what a bad decode leaves)
)
ASCII_FORGED = ("0" * 64, "g" * 64, "A" * 64, "0" * 63, "0" * 65, "")
WELL_FORMED = "0" * 64  # the right form, the wrong value: refused by the comparison


def _malformed(mac: str) -> bool:
    return mac != WELL_FORMED


KEY = SecretKey(hashlib.sha256(b"d113-stored-macs").digest())
INSTANCE = "ab" * 16


def _rewrite(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


# ------------------------------------------------------------------ the liveness file


def _heartbeat(directory: Path) -> HeartbeatFile:
    store = HeartbeatFile(directory / "liveness.json", KEY)
    store.write(
        Heartbeat(owner_epoch=1, monitor_instance=INSTANCE, cycle=1, at_ms=1_000, p2_instance=None)
    )
    return store


def _assess(store: HeartbeatFile) -> HeartbeatVerdict:
    return assess(
        store, owner_epoch=1, monitor_instance=INSTANCE, now_ms=1_500, config=MonitorConfig()
    )


def test_t23_f3_a_genuine_liveness_file_is_still_trusted(tmp_path: Path) -> None:
    store = _heartbeat(tmp_path)
    beat, authentic = store.read()
    assert authentic
    assert beat is not None
    assert _assess(store) is HeartbeatVerdict.TRUSTED


@pytest.mark.parametrize("mac", NON_ASCII + ASCII_FORGED)
def test_t23_f3_a_liveness_file_with_a_malformed_mac_is_unauthentic(
    tmp_path: Path, mac: str
) -> None:
    store = _heartbeat(tmp_path)
    path = tmp_path / "liveness.json"
    raw = json.loads(path.read_bytes())
    raw["mac"] = mac
    _rewrite(path, json.dumps(raw).encode())
    assert store.read() == (None, False)
    assert _assess(store) is HeartbeatVerdict.UNAUTHENTIC


# ------------------------------------------------------------------ P2's execution record


def _record(directory: Path) -> Path:
    path = directory / "execution.log"
    ExecutionRecord.create(path, KEY).close()
    return path


def _replace_entry_mac(path: Path, mac: str) -> None:
    lines = path.read_bytes().splitlines()
    entry = json.loads(lines[0])
    entry["mac"] = mac
    _rewrite(path, b"\n".join([json.dumps(entry).encode(), *lines[1:]]) + b"\n")


def _replace_head_mac(path: Path, mac: str) -> None:
    head = head_path(path)
    doc = json.loads(head.read_text())
    doc["mac"] = mac
    _rewrite(head, json.dumps(doc).encode())


def test_t23_f3_a_genuine_execution_record_still_opens(tmp_path: Path) -> None:
    ExecutionRecord.open(_record(tmp_path), KEY).close()


@pytest.mark.parametrize("mac", NON_ASCII + ASCII_FORGED)
@pytest.mark.parametrize("where", ["entry", "head"])
def test_t23_f3_an_execution_record_with_a_malformed_mac_is_a_record_error(
    tmp_path: Path, mac: str, where: str
) -> None:
    path = _record(tmp_path)
    (_replace_entry_mac if where == "entry" else _replace_head_mac)(path, mac)
    with pytest.raises(ExecutionRecordError) as caught:
        ExecutionRecord.open(path, KEY)
    # refused as malformed before any comparison; a well-formed one by the comparison
    expected = "malformed MAC" if _malformed(mac) else "no valid MAC"
    assert expected in str(caught.value)


@pytest.mark.parametrize("where", ["entry", "head"])
def test_t23_f3_p2_still_starts_and_refuses_with_record_unavailable(
    tmp_path: Path, where: str
) -> None:
    path = _record(tmp_path)
    (_replace_entry_mac if where == "entry" else _replace_head_mac)(path, NON_ASCII[0])
    broker = Broker.open(
        record_path=path,
        sandbox=FakeSandbox(),
        key=KEY,
        p1_uid=os.geteuid(),
        instance_id=b.new_id(BrokerInstanceId),
        clock=bw.ManualMonotonic(),
        allowed_profiles=frozenset({bw.PROFILE}),
        supervisor=None,
    )
    assert broker.record_error is not None
    assert "MAC" in broker.record_error
    broker.close()


# ------------------------------------------------------------------ the experiment home chain


def _chain_with_opening_mac(directory: Path, mac: str) -> tuple[HomeChainStore, ExperimentId]:
    path = directory / "chain.db"
    store = HomeChainStore.open(path, key=hashlib.sha256(b"d113-chain").digest())
    experiment = b.new_id(ExperimentId)
    db = sqlite3.connect(path)
    try:
        db.execute(
            "INSERT INTO openings (home_id, experiment_id, idx, prev_closing_hash, body, mac)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            ("h", str(experiment), 0, None, "{}", mac),
        )
        db.commit()
    finally:
        db.close()
    return store, experiment


# SQLite stores text as UTF-8: a lone surrogate cannot be written there at all.
@pytest.mark.parametrize("mac", [m for m in NON_ASCII if "\udcff" not in m] + list(ASCII_FORGED))
def test_t23_f3_a_home_chain_row_with_a_malformed_mac_is_a_chain_integrity_error(
    tmp_path: Path, mac: str
) -> None:
    store, experiment = _chain_with_opening_mac(tmp_path, mac)
    try:
        with pytest.raises(ChainIntegrityError) as caught:
            store.openings(experiment)
        expected = "malformed MAC" if _malformed(mac) else "fails its MAC"
        assert expected in str(caught.value)
    finally:
        store.close()
