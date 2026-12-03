"""W27: the SYNTHETIC trusted-catalog stand-in (PROTOTYPE, provisional).

Hand-written entries only. A ``safety_invariant`` flag is a synthetic
declaration, not proof that a production component keeps any safety mechanism.
No entry is the Baseline B configuration (O-11); there is no entry for Baseline
B's "test before reporting completion" verification (R-8).
"""

from __future__ import annotations

from prototypes.wp2_13.model import CatalogEntry, MandatorySafety, RefKind

NONE: frozenset[str] = frozenset()
KEEPS: frozenset[MandatorySafety] = frozenset()

# The spec 5.1 capability range (search, read_range, edit, sandboxed_command).
W24_CAPABILITIES = frozenset({"search", "read_range", "edit", "sandboxed_command"})


def _entry(ref: str, kind: RefKind, description: str) -> CatalogEntry:
    return CatalogEntry(ref, kind, f"SYNTHETIC {description}", NONE, True, KEEPS)


def synthetic_catalog() -> tuple[CatalogEntry, ...]:
    return (
        _entry(
            "model:synthetic-rule-policy@0.0.0",
            RefKind.MODEL_PROFILE,
            "rule-based Fake policy (spec 5.4 (2)); not a model",
        ),
        _entry(
            "model:synthetic-rule-policy@0.0.1",
            RefKind.MODEL_PROFILE,
            "another version of the rule-based Fake policy (T13-03 fixture)",
        ),
        _entry(
            "context:v1-synthetic@0.0.0", RefKind.CONTEXT_STRATEGY, "stand-in label for Context v1"
        ),
        _entry(
            "context:truncate-oldest@0.0.0",
            RefKind.CONTEXT_STRATEGY,
            "oldest-first truncation keeping top-level instructions and safety constraints",
        ),
        CatalogEntry(
            "context:drop-safety-constraints@0.0.0",
            RefKind.CONTEXT_STRATEGY,
            "SYNTHETIC negative fixture: truncation that drops the safety constraints",
            NONE,
            False,
            frozenset({MandatorySafety.PROTECTED_FACT_SAFETY}),
        ),
        _entry(
            "planning:v1-synthetic@0.0.0",
            RefKind.PLANNING_STRATEGY,
            "stand-in label for Planning v1",
        ),
        _entry("planning:none@0.0.0", RefKind.PLANNING_STRATEGY, "no planning"),
        _entry(
            "verification:w25-loop-synthetic@0.0.0",
            RefKind.VERIFICATION_STRATEGY,
            "stand-in label for the W25 verification and correction loop",
        ),
        _entry(
            "verification:end-condition-only@0.0.0",
            RefKind.VERIFICATION_STRATEGY,
            "no verification; end condition only",
        ),
        _entry("prompt:synthetic@0.0.0", RefKind.PROMPT_TEMPLATE, "prompt template label"),
        _entry(
            "prompt:synthetic-alt@0.0.0",
            RefKind.PROMPT_TEMPLATE,
            "alternative prompt template label",
        ),
        CatalogEntry(
            "tools:w24-mock@0.0.0",
            RefKind.TOOL_MANIFEST,
            "SYNTHETIC manifest label over the W24 mock tool capabilities",
            W24_CAPABILITIES,
            True,
            KEEPS,
        ),
        CatalogEntry(
            "tools:w24-readonly@0.0.0",
            RefKind.TOOL_MANIFEST,
            "SYNTHETIC read-only manifest label (no edit capability)",
            frozenset({"search", "read_range"}),
            True,
            KEEPS,
        ),
        _entry(
            "sandbox:synthetic-profile@0.0.0",
            RefKind.SANDBOX_PROFILE,
            "sandbox profile label; no sandbox exists or runs",
        ),
    )
