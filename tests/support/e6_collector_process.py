"""W15 (provisional, SYNTHETIC): the evidence COLLECTOR as its own process.

Run as ``python -I -B e6_collector_process.py``. It speaks length-prefixed
JSON frames on stdin/stdout (4-byte big-endian length, at most
``MAX_FRAME`` bytes). The FIRST frame must deliver its key and binding
(``init``); a second ``init`` is refused. Then ``observe`` frames are signed
and numbered by ``e6_observations.TrustedCollector`` (invocation reuse is
refused), and one ``seal`` frame ends the session: the sealed stream is
returned and the process exits 0. A frame over the bound, an unknown
operation or malformed input ends the process WITHOUT sealing (exit 3): an
interrupted collection is never complete.

The key reaches this process only through its stdin pipe from the launcher
(never argv or the environment). This is a prototype of the contract, not
OS isolation: a same-user process may still inspect this one.
"""

from __future__ import annotations

import json
import struct
import sys
from pathlib import Path
from typing import IO, Any

_ROOT = Path(__file__).resolve().parents[2]
for _p in (_ROOT / "src", _ROOT / "tests"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from support.e6_observations import (  # noqa: E402 -- after the path set-up
    Binding,
    CollectorTrust,
    ObservationError,
    TrustedCollector,
)

MAX_FRAME = 64 << 10
_OBSERVE_FIELDS = frozenset(
    {
        "kind",
        "invocation_id",
        "status",
        "instance_id",
        "slot_id",
        "operation",
        "record_before",
        "record_after",
        "payload",
    }
)


class FrameError(Exception):
    """A frame that cannot be read within its bound."""


def read_frame(stream: IO[bytes], limit: int = MAX_FRAME) -> dict[str, Any] | None:
    header = stream.read(4)
    if not header:
        return None
    if len(header) != 4:
        raise FrameError("a cut frame header")
    (size,) = struct.unpack(">I", header)
    if size > limit:
        raise FrameError(f"a frame of {size} bytes, over the bound {limit}")
    body = stream.read(size)
    if len(body) != size:
        raise FrameError("a cut frame")
    doc = json.loads(body)
    if not isinstance(doc, dict):
        raise FrameError("a frame that is not an object")
    return doc


def write_frame(stream: IO[bytes], doc: dict[str, Any], limit: int = MAX_FRAME) -> None:
    body = json.dumps(doc, sort_keys=True).encode()
    if len(body) > limit:
        raise FrameError("a reply over the bound")
    stream.write(struct.pack(">I", len(body)) + body)
    stream.flush()


def _doc(o: Any) -> dict[str, Any]:
    return {**o.__dict__, "payload": dict(o.payload)}


def serve(inp: IO[bytes], out: IO[bytes]) -> int:
    collector: TrustedCollector | None = None
    clock = iter(range(1, 1 << 62)).__next__  # a monotonic synthetic clock
    try:
        while True:
            frame = read_frame(inp)
            if frame is None:
                return 3  # the launcher went away: interrupted, never sealed
            op = frame.get("op")
            if op == "init":
                if collector is not None:
                    write_frame(out, {"ok": False, "error": "the key was already delivered"})
                    continue
                try:
                    trust = CollectorTrust(
                        str(frame["collector_id"]), bytes.fromhex(str(frame["key"])), "synthetic"
                    )
                    collector = TrustedCollector(trust, Binding(**frame["binding"]), clock)
                except (ObservationError, TypeError) as exc:
                    write_frame(out, {"ok": False, "error": f"no valid key delivery: {exc}"})
                    return 3
                write_frame(out, {"ok": True})
            elif op == "observe" and collector is not None:
                request = frame.get("request")
                if not isinstance(request, dict) or not set(request) <= _OBSERVE_FIELDS:
                    write_frame(out, {"ok": False, "error": "a malformed observation request"})
                    continue
                kind = str(request.pop("kind", ""))
                try:
                    obs = collector.observe(kind, **request)
                except (ObservationError, TypeError) as exc:
                    write_frame(out, {"ok": False, "error": f"refused: {exc}"})
                    continue
                write_frame(out, {"ok": True, "observation": _doc(obs)})
            elif op == "seal" and collector is not None:
                collector.seal()
                write_frame(out, {"ok": True, "stream": [_doc(o) for o in collector.stream]})
                return 0
            else:
                write_frame(out, {"ok": False, "error": "an unknown or premature operation"})
                return 3
    except (FrameError, ValueError, KeyError) as exc:
        try:
            write_frame(out, {"ok": False, "error": f"interrupted: {exc}"[:500]})
        except (OSError, FrameError):
            return 3
        return 3


if __name__ == "__main__":
    sys.exit(serve(sys.stdin.buffer, sys.stdout.buffer))
