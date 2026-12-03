"""W24 PROTOTYPE of WP2-09 tool selection: the deterministic selector.

PROVISIONAL mock demonstration, not WP2-09 (see ``model.py``). A pure
function: it reads a task, tool descriptions, a grant's pins and a mock
availability report, and returns a PROPOSAL with an explicit reason for
every selection and every rejection. It executes nothing and grants nothing.

What is decided here and what is NOT (spec 3 and 7):
- Screening uses only requirements the spec already states: pins inside the
  grant (``RunGrant.tools``), the pinned manifest and artifact hashes, no
  network destinations, MCP out of scope, a self-diagnostic failure rejects
  the tool, and the task's permitted permissions and effects.
- ``SANDBOXED_COMMAND`` tools and manifests with a ``sandbox_profile`` are
  rejected as PENDING_OWNER_DECISION: C-1..C-4 are undecided.
- The RANKING among eligible providers is ILLUSTRATIVE ONLY (the owner has
  not approved an initial rule set): fewer required permissions, then the
  lower effect class, then the tool id, then the newer version, then the
  manifest hash. It exists to make the prototype deterministic.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence

from agent_core.types.tools import ToolEffectClass, ToolKind
from prototypes.wp2_09.model import (
    Availability,
    GrantView,
    ReasonCode,
    Rejection,
    SelectionResult,
    SelectionStatus,
    StepDecision,
    TaskInput,
    ToolCandidate,
    ToolDescription,
    ToolScreen,
    canonical_digest,
)

EFFECT_RANK = {
    ToolEffectClass.READ_ONLY: 0,
    ToolEffectClass.IDEMPOTENT: 1,
    ToolEffectClass.COMPENSATABLE: 2,
    ToolEffectClass.IRREVERSIBLE: 3,
    ToolEffectClass.MODEL_CALL: 4,
}
RANK_RULE = (
    "illustrative least-privilege rule (not owner-approved): fewer permissions, "
    "then the lower effect class, then the tool id, then the newer version"
)
PENDING = (
    "pending owner decisions C-1 (registry phase check), C-2 (manifest form), "
    "C-3 (sandbox execution permission) and C-4 (time and output limits)"
)


def _version(text: str) -> tuple[int, ...]:
    return tuple(int(part) for part in text.split("."))


def _rank(tool: ToolDescription) -> tuple[object, ...]:
    m = tool.manifest
    newest_first = tuple(-n for n in _version(m.version))
    return (
        len(m.required_permissions),
        EFFECT_RANK[m.effect_class],
        m.tool_id,
        newest_first,
        m.manifest_hash,
    )


def _screen(
    tool: ToolDescription,
    task: TaskInput,
    grant_pins: frozenset[tuple[str, str, str, str]],
    granted_versions: frozenset[tuple[str, str]],
    availability: Mapping[str, Availability],
) -> ToolScreen:
    m = tool.manifest
    found: list[tuple[ReasonCode, str]] = []
    if m.compute_hash() != m.manifest_hash:
        found.append(
            (ReasonCode.PIN_MISMATCH, "the manifest no longer recomputes its manifest_hash")
        )
    pin = (m.tool_id, m.version, m.manifest_hash, tool.artifact_hash)
    if pin not in grant_pins:
        if (m.tool_id, m.version) in granted_versions:
            found.append(
                (ReasonCode.PIN_MISMATCH, "the grant pins another manifest or artifact hash")
            )
        else:
            found.append((ReasonCode.NOT_IN_GRANT, "the grant does not pin this tool"))
    if m.kind in (ToolKind.MCP, ToolKind.MODEL_CALL):
        found.append(
            (
                ReasonCode.KIND_OUT_OF_SCOPE,
                f"{m.kind} tools are outside WP2-09 rule-based selection",
            )
        )
    elif m.kind is ToolKind.SANDBOXED_COMMAND or m.sandbox_profile is not None:
        found.append((ReasonCode.PENDING_OWNER_DECISION, f"sandboxed execution is {PENDING}"))
    if m.destinations:
        found.append(
            (
                ReasonCode.NETWORK_DESTINATION,
                f"declares network destinations {list(m.destinations)}; "
                "network tools are out of scope",
            )
        )
    status = availability.get(tool.key)
    if status is None:
        found.append((ReasonCode.TOOL_UNAVAILABLE, "no availability report (fail-closed)"))
    elif status is Availability.UNAVAILABLE:
        found.append((ReasonCode.TOOL_UNAVAILABLE, "reported unavailable"))
    elif status is Availability.SELF_DIAGNOSTIC_FAILED:
        found.append((ReasonCode.TOOL_UNAVAILABLE, "its self-diagnostic failed"))
    missing = sorted(set(m.required_permissions) - task.permitted_permissions)
    if missing:
        found.append(
            (
                ReasonCode.PERMISSION_NOT_PERMITTED,
                f"requires {', '.join(missing)}, which the task does not permit",
            )
        )
    if m.effect_class not in task.permitted_effects:
        found.append(
            (
                ReasonCode.EFFECT_NOT_PERMITTED,
                f"its effect class {m.effect_class} is not permitted by the task",
            )
        )
    return ToolScreen(
        tool=tool.key,
        eligible=not found,
        reason_codes=tuple(code for code, _ in found),
        reasons=tuple(text for _, text in found),
    )


def _decide(
    step_id: str,
    capability: str,
    providers: Sequence[ToolDescription],
    screens: Mapping[str, ToolScreen],
) -> StepDecision:
    if not providers:
        return StepDecision(step_id, capability, None, (), f"no tool declares {capability!r}")
    eligible = sorted((t for t in providers if screens[t.key].eligible), key=_rank)
    chosen = eligible[0] if eligible else None
    rejected: list[Rejection] = []
    for tool in providers:
        if tool is chosen:
            continue
        screen = screens[tool.key]
        if screen.eligible:
            assert chosen is not None  # an eligible provider exists, so one is chosen
            rejected.append(
                Rejection(
                    tool.key,
                    (ReasonCode.OUTRANKED,),
                    f"eligible, but ranked below {chosen.key} by the {RANK_RULE}",
                )
            )
        else:
            rejected.append(Rejection(tool.key, screen.reason_codes, "; ".join(screen.reasons)))
    if chosen is None:
        return StepDecision(
            step_id,
            capability,
            None,
            tuple(rejected),
            f"no eligible tool for {capability!r}: the step is left unmet "
            "(never replaced by an ineligible tool)",
        )
    candidate = ToolCandidate(
        step_id=step_id,
        capability=capability,
        pin=chosen.pin,
        reason_code=ReasonCode.SELECTED,
        reason=(
            f"declares {capability!r}; in the grant with a verified pin, available, and its "
            f"permissions and effect class are permitted; ranked first of {len(eligible)} "
            f"eligible provider(s) by the {RANK_RULE}"
        ),
    )
    note = f"selected {chosen.key} from {len(providers)} provider(s); a proposal, not a Permit"
    return StepDecision(step_id, capability, candidate, tuple(rejected), note)


def select_tools(
    task: TaskInput,
    catalog: Iterable[ToolDescription],
    grant: GrantView,
    availability: Mapping[str, Availability],
) -> SelectionResult:
    """Select one pinned tool per task step, deterministically. Unknown or
    unavailable tools are rejected (fail-closed); a step without an eligible
    provider is left unmet, and the result is UNSATISFIED."""
    tools = sorted(catalog, key=lambda t: (t.manifest.tool_id, _version(t.manifest.version)))
    keys = [t.key for t in tools]
    duplicates = sorted({k for k in keys if keys.count(k) > 1})
    if duplicates:
        raise ValueError(f"duplicate tool in the catalog: {duplicates}")
    grant_pins = frozenset(
        (p.tool_id, p.version, p.manifest_hash, p.artifact_hash) for p in grant.tools
    )
    granted_versions = frozenset((p.tool_id, p.version) for p in grant.tools)
    screens = {t.key: _screen(t, task, grant_pins, granted_versions, availability) for t in tools}
    decisions = tuple(
        _decide(
            s.step_id, s.capability, [t for t in tools if s.capability in t.capabilities], screens
        )
        for s in task.steps
    )
    unmet = tuple(d.step_id for d in decisions if d.selected is None)
    draft = SelectionResult(
        task_id=task.task_id,
        status=SelectionStatus.UNSATISFIED if unmet else SelectionStatus.ALL_SELECTED,
        decisions=decisions,
        unmet=unmet,
        screening=tuple(screens[k] for k in sorted(screens)),
        decision_digest="",
    )
    body = draft.as_dict()
    del body["decision_digest"]
    return SelectionResult(
        task_id=draft.task_id,
        status=draft.status,
        decisions=draft.decisions,
        unmet=draft.unmet,
        screening=draft.screening,
        decision_digest=canonical_digest(body),
    )
