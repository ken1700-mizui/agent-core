"""D63 (D62-04): the owner-approved E-6 run specifications.

The trusted reference: the canonical SHA-256 of each approved run
specification, committed here under the owner's approval (and recorded in
OWNER_DECISIONS). A run whose specification is not listed is refused
whatever it claims. No run is approved: E-6 execution is not authorized.
"""

from __future__ import annotations

APPROVED_RUN_SPECS: frozenset[str] = frozenset()
