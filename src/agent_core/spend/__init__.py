"""The independent Spend Ledger (G02; E 34, E 4.1, 4.3; E.Z27, E.Z28, E.Z37).

A ledger separate from the Journal's budget ledger. Only P1 writes it, through a
conditional append on the head ``seq`` (E 34.3). Every record is chained (``seq``
and ``prev_hash``) and signed through the ``Signer`` interface (HMAC-SHA-256
until an asymmetric signature is approved). Reading the ledger re-checks the
chain, every signature and every record against the rules in force when it was
written (``state.fold``), so a record that is signed but breaks a rule is not
trusted.

This package imports only the standard library, pydantic and itself (the
``spend-ledger-independent`` import contract and a unit test keep it so).

Not here (later work): the store behind the ledger admin channel (E 41, G07),
the external witness that detects a truncated or rolled-back ledger (E 21.4,
G09), and the wiring into the Run start and the reconciliation (after Phase 3A
starts). A month stopped by an overrun is stopped by a record (``MONTH_STOP``) and
lifted by the next month or an owner-signed ``MONTH_RESUME`` (G06b).
"""
