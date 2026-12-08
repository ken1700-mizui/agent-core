"""Which time zone table ``zoneinfo`` uses here, and its version (G06b, Q07 item 7).

``zoneinfo`` reads the first table it finds on ``zoneinfo.TZPATH`` and falls back to
the ``tzdata`` package. The version is the ``# version`` line of ``tzdata.zi`` (a
system table) or the package version. Tests print it so that their logs record the
table the results were produced with; which table to pin is decided on integration.
"""

from __future__ import annotations

import importlib.metadata
import zoneinfo
from pathlib import Path

PROBE_ZONE = "America/Winnipeg"


def tzdata_version() -> str:
    """``"<source> <version>"``, for example ``"system:/usr/share/zoneinfo 2026e"``."""
    for root in zoneinfo.TZPATH:
        base = Path(root)
        if (base / PROBE_ZONE).is_file():
            version = "unknown"
            zi = base / "tzdata.zi"
            if zi.is_file():
                with zi.open(encoding="ascii", errors="replace") as handle:
                    first = handle.readline().strip()
                if first.startswith("# version "):
                    version = first.removeprefix("# version ")
            return f"system:{base} {version}"
    try:
        return f"package:tzdata {importlib.metadata.version('tzdata')}"
    except importlib.metadata.PackageNotFoundError:
        return "none unknown"
