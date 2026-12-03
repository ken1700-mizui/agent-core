"""W24 PROTOTYPE of WP2-09 tool selection: a MOCK tool catalog and grant.

Synthetic data only. Every tool here is a description: none of them has an
implementation, and the artifact hashes are digests of fixed labels, not of
any code. The manifests are production ``ToolManifest`` values (sealed with
their ``manifest_hash``) so that the prototype exercises the real declared
fields; they are NOT registered in any ``TrustedToolCatalog``.

The tool set follows the spec's proposed capability table (4.2) plus tools
that exist only to show rejections (network, MCP-like kinds, sandboxed
execution pending C-1..C-4).
"""

from __future__ import annotations

from dataclasses import dataclass

from agent_core.types.safety import ToolPin
from agent_core.types.tools import (
    ApplyField,
    ExternalGuarantee,
    FieldSpec,
    FieldType,
    ObjectSchema,
    ResourceAccess,
    ResourceSpec,
    ToolEffectClass,
    ToolKind,
    ToolManifest,
    ToolManifestBody,
    ToolPermission,
)
from agent_core.types.values import Budget, Currency, sha256_digest
from prototypes.wp2_09.model import ToolDescription

_OUTPUT = ObjectSchema(
    fields=(FieldSpec(name="text", type=FieldType.STRING, required=True, max_length=100_000),),
    max_bytes=100_100,
)


def _string(
    name: str, *, resource: ResourceAccess | None = None, apply: ApplyField | None = None
) -> FieldSpec:
    return FieldSpec(
        name=name,
        type=FieldType.STRING,
        required=True,
        max_length=4_096,
        resource=resource,
        apply=apply,
    )


def _integer(name: str) -> FieldSpec:
    return FieldSpec(name=name, type=FieldType.INTEGER, required=False, minimum=0, maximum=100_000)


def _write_fields(target: str) -> tuple[FieldSpec, ...]:
    return (
        _string(target, resource=ResourceAccess.WRITE),
        _string("content", apply=ApplyField.CONTENT),
        _string("expected_state", apply=ApplyField.EXPECTED_STATE),
    )


def _manifest(
    tool_id: str,
    version: str,
    fields: tuple[FieldSpec, ...],
    *,
    kind: ToolKind = ToolKind.BUILTIN,
    effect: ToolEffectClass = ToolEffectClass.READ_ONLY,
    permissions: tuple[ToolPermission, ...] = (),
    resources: tuple[ResourceSpec, ...] = (),
    destinations: tuple[str, ...] = (),
    sandbox_profile: str | None = None,
) -> ToolManifest:
    return ToolManifest.seal(
        ToolManifestBody(
            tool_id=tool_id,
            version=version,
            kind=kind,
            input_schema=ObjectSchema(fields=fields, max_bytes=20_000),
            output_schema=_OUTPUT,
            effect_class=effect,
            external_guarantee=ExternalGuarantee.NONE,
            required_permissions=permissions,
            resources=resources,
            destinations=destinations,
            timeout_ms=10_000,
            max_output_bytes=100_000,
            cost_estimate=Budget(currency=Currency.XTU, micro_units=0),
            approval_conditions=(),
            sandbox_profile=sandbox_profile,
        )
    )


def _describe(
    manifest: ToolManifest, capabilities: tuple[str, ...], summary: str
) -> ToolDescription:
    label = f"w24-mock-artifact:{manifest.tool_id}@{manifest.version}".encode()
    return ToolDescription(manifest, sha256_digest(label), capabilities, summary)


_READ_ALL = (ResourceSpec(path_pattern="**", access=ResourceAccess.READ),)
_READ = (ToolPermission.FILE_READ,)


def mock_catalog() -> tuple[ToolDescription, ...]:
    """The mock tool descriptions (fixed, synthetic)."""
    read_range_fields = (
        _string("path", resource=ResourceAccess.READ),
        _integer("start"),
        _integer("count"),
    )
    return (
        _describe(
            _manifest(
                "search",
                "1.0.0",
                (
                    _string("pattern"),
                    _string("path", resource=ResourceAccess.READ),
                    _integer("max_results"),
                ),
                permissions=_READ,
                resources=_READ_ALL,
            ),
            ("search",),
            "rg-like pattern search inside the work tree (read only)",
        ),
        _describe(
            _manifest(
                "search_plus",
                "1.0.0",
                (
                    _string("pattern"),
                    _string("path", resource=ResourceAccess.READ),
                    *_write_fields("index_path"),
                ),
                effect=ToolEffectClass.IDEMPOTENT,
                permissions=(ToolPermission.FILE_READ, ToolPermission.FILE_WRITE),
                resources=(
                    *_READ_ALL,
                    ResourceSpec(path_pattern=".index/**", access=ResourceAccess.WRITE),
                ),
            ),
            ("search",),
            "search that also writes an index file (more privilege than needed)",
        ),
        _describe(
            _manifest(
                "read_range", "1.0.0", read_range_fields, permissions=_READ, resources=_READ_ALL
            ),
            ("read_range",),
            "read a line range of one file",
        ),
        _describe(
            _manifest(
                "read_range", "1.1.0", read_range_fields, permissions=_READ, resources=_READ_ALL
            ),
            ("read_range",),
            "read a line range of one file (newer version)",
        ),
        _describe(
            _manifest(
                "edit",
                "1.0.0",
                _write_fields("path"),
                effect=ToolEffectClass.IDEMPOTENT,
                permissions=(ToolPermission.FILE_WRITE,),
                resources=(ResourceSpec(path_pattern="**", access=ResourceAccess.WRITE),),
            ),
            ("edit",),
            "write one file against its expected state (WP-08 path)",
        ),
        _describe(
            _manifest(
                "web_lookup", "1.0.0", (_string("query"),), destinations=("docs.example.invalid",)
            ),
            ("search",),
            "searches a remote documentation site (network: out of scope)",
        ),
        _describe(
            _manifest(
                "sandboxed_command",
                "1.0.0",
                (_string("program_ref"),),
                kind=ToolKind.SANDBOXED_COMMAND,
                sandbox_profile=sha256_digest(b"w24-mock-sandbox-profile"),
            ),
            ("run_tests",),
            "runs an approved program in the Sandbox (C-1..C-4 undecided)",
        ),
        _describe(
            _manifest(
                "model_summarizer",
                "1.0.0",
                (_string("text"),),
                kind=ToolKind.MODEL_CALL,
                effect=ToolEffectClass.MODEL_CALL,
            ),
            ("summarize",),
            "a model call (its own Attempt; not rule-based selection)",
        ),
    )


@dataclass(frozen=True, slots=True)
class MockGrant:
    """A stand-in for ``RunGrant``: only its tool pins (``RunGrant.tools``)."""

    tools: tuple[ToolPin, ...]


def mock_grant(*, exclude: tuple[str, ...] = ()) -> MockGrant:
    """A grant pinning every mock tool except the tool ids in ``exclude``."""
    return MockGrant(tuple(d.pin for d in mock_catalog() if d.manifest.tool_id not in exclude))
