"""D112 (W-C6c): C02 findings T01-F1 and T01-F2, corrected before E-6.

- T01-F1: a deny pattern with a wildcard the matcher does not support (``**``,
  ``workspace/*``, ``workspace/*.key``, ``*/secret.key``, ``workspace/**/x``)
  was accepted and then matched nothing, so the deny failed open. Now such a
  pattern is refused when the Policy or the owner's ``DenyResource`` is
  validated (closed side). The two supported forms are unchanged.
- T01-F2: ``StopScope``/``ResumeScope`` accepted any scope id. A global stop
  under an id other than ``"global"`` was recorded STOPPED while new runs still
  got permits (the readers look only at ``global``, the tenant and the run).
  Now GLOBAL requires ``"global"``, TENANT a tenant id and RUN a run id.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from agent_core.safety.paths import matches
from agent_core.types.ids import RunId, TenantId
from agent_core.types.ledger import DenyResource, ResumeScope, StopScope
from agent_core.types.safety import StopScopeType
from support import builders as b
from support import safety_world as sw

UNSUPPORTED = (
    "**",
    "*",
    "workspace/*",
    "workspace/*.key",
    "*/secret.key",
    "workspace/**/secret.key",
    "workspace/**/**",
    "work*/**",
    "workspace/a*",
    "/**",  # an empty directory (also refused by the path pattern)
)
SUPPORTED = ("workspace/secret/**", "workspace/a.txt", "a", "workspace/sub/**")


# ------------------------------------------------------------------ T01-F1


@pytest.mark.parametrize("pattern", UNSUPPORTED)
def test_t01_f1_a_policy_with_an_unsupported_deny_pattern_is_refused(pattern: str) -> None:
    with pytest.raises(ValidationError):
        sw.policy(deny_resources=(pattern,))


@pytest.mark.parametrize("pattern", UNSUPPORTED)
def test_t01_f1_an_owner_deny_resource_with_an_unsupported_pattern_is_refused(
    pattern: str,
) -> None:
    with pytest.raises(ValidationError):
        DenyResource(op="deny_resource", tenant_id=b.TENANT, path=pattern)


@pytest.mark.parametrize("pattern", SUPPORTED)
def test_t01_f1_the_two_supported_forms_are_still_accepted_and_deny(pattern: str) -> None:
    policy = sw.policy(deny_resources=(pattern,))
    assert policy.deny_resources == (pattern,)
    DenyResource(op="deny_resource", tenant_id=b.TENANT, path=pattern)
    target = pattern[:-2] + "k.txt" if pattern.endswith("/**") else pattern
    assert matches(pattern, target)  # what is accepted denies what it names


def test_t01_f1_every_accepted_pattern_matches_something() -> None:
    """The rule behind the fix: a deny pattern that validates is never one the
    matcher silently ignores (it matches at least one concrete path)."""
    for pattern in (*SUPPORTED, *UNSUPPORTED):
        try:
            DenyResource(op="deny_resource", tenant_id=b.TENANT, path=pattern)
        except ValidationError:
            continue
        concrete = pattern[:-2] + "x" if pattern.endswith("/**") else pattern
        assert "*" not in concrete, pattern
        assert matches(pattern, concrete), pattern


# ------------------------------------------------------------------ T01-F2


@pytest.mark.parametrize("scope_id", ["all", "GLOBAL", "Global", "global ", "*", "tenant-typo"])
def test_t01_f2_a_global_stop_under_another_id_is_refused(scope_id: str) -> None:
    with pytest.raises(ValidationError):
        StopScope(op="stop_scope", scope_type=StopScopeType.GLOBAL, scope_id=scope_id)
    with pytest.raises(ValidationError):
        ResumeScope(
            op="resume_scope", scope_type=StopScopeType.GLOBAL, scope_id=scope_id, stop_seq=1
        )


def test_t01_f2_tenant_and_run_stops_need_ids_of_their_kind() -> None:
    tenant, run = str(b.TENANT), str(b.new_id(RunId))
    bad = [
        (StopScopeType.TENANT, "tenant-typo"),
        (StopScopeType.TENANT, "global"),
        (StopScopeType.TENANT, run),  # a run id is not a tenant id
        (StopScopeType.RUN, "run-typo"),
        (StopScopeType.RUN, tenant),  # a tenant id is not a run id
        (StopScopeType.RUN, "global"),
    ]
    for kind, scope_id in bad:
        with pytest.raises(ValidationError):
            StopScope(op="stop_scope", scope_type=kind, scope_id=scope_id)
        with pytest.raises(ValidationError):
            ResumeScope(op="resume_scope", scope_type=kind, scope_id=scope_id, stop_seq=1)


def test_t01_f2_the_ids_the_readers_query_are_still_accepted() -> None:
    good = [
        (StopScopeType.GLOBAL, "global"),
        (StopScopeType.TENANT, str(b.TENANT)),
        (StopScopeType.TENANT, str(b.new_id(TenantId))),
        (StopScopeType.RUN, str(b.new_id(RunId))),
    ]
    for kind, scope_id in good:
        assert StopScope(op="stop_scope", scope_type=kind, scope_id=scope_id).scope_id == scope_id
        resume = ResumeScope(op="resume_scope", scope_type=kind, scope_id=scope_id, stop_seq=1)
        assert resume.scope_id == scope_id


def test_t01_f2_a_global_stop_with_another_id_cannot_reach_the_ledger() -> None:
    """End to end through the owner's op parser: the JSON form of the C02 case
    (``StopScope(GLOBAL, "all")``) does not validate, so it is never recorded."""
    raw = '{"op": "stop_scope", "scope_type": "GLOBAL", "scope_id": "all"}'
    with pytest.raises(ValidationError):
        StopScope.model_validate_json(raw)
    ok = '{"op": "stop_scope", "scope_type": "GLOBAL", "scope_id": "global"}'
    assert StopScope.model_validate_json(ok).scope_id == "global"
