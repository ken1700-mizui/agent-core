"""W15 (provisional, SYNTHETIC): a stand-in EXECUTION SUBJECT as its own
process. It receives only a scenario name (never a key) and writes
observation REQUESTS, one JSON object per line, on stdout; the launcher
decides what reaches the collector. ``probe`` reports what the subject can
see of any key in its own environment and arguments."""

from __future__ import annotations

import json
import os
import sys


def _op(n: int, **extra: object) -> dict[str, object]:
    return {
        "kind": "operation",
        "invocation_id": f"inv-{n}",
        "status": "admitted",
        "instance_id": "i-1",
        "slot_id": f"s-{n}",
        "operation": "reserve",
        "record_before": n,
        "record_after": n + 1,
        "payload": {"receipt": f"r-{n}"},
        **extra,
    }


def main(scenario: str) -> None:
    out: list[object] = []
    if scenario == "normal":
        out = [_op(0), _op(1)]
    elif scenario == "reuse":
        out = [_op(0), {**_op(1), "invocation_id": "inv-0"}]
    elif scenario == "forge":
        out = [_op(0, mac="0" * 64, seq=7, collector_id="collector-forged")]
    elif scenario == "flood":
        out = [_op(n) for n in range(1000)]
    elif scenario == "huge":
        out = [_op(0, payload={"pad": "x" * 100_000})]
    elif scenario == "probe":
        visible = [k for k in os.environ if "KEY" in k.upper() or "SECRET" in k.upper()]
        out = [{"probe": {"env_names": visible, "argv": sys.argv[1:]}}, _op(0)]
    for item in out:
        sys.stdout.write(json.dumps(item) + "\n")
    sys.stdout.flush()


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "normal")
