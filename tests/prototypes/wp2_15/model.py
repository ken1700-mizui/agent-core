"""W29: data model of the integrated synthetic demonstration (PROTOTYPE, provisional).

An interface design and mock demonstration related to WP2-15 under the gate
fallback: not WP2-15, not accepted, not connected to any execution path. The
request is a typed, structured object (no natural-language execution). Every
fixture is SYNTHETIC and hand-written; nothing runs a model, a tool, a grader,
a Sandbox or a benchmark, and nothing grants, accepts or authorizes anything.
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from enum import Enum, StrEnum
from fractions import Fraction
from typing import Any, Union, cast, get_args, get_origin, get_type_hints

from agent_core.types.evaluation import GradingStatus, TaskOutcome
from agent_core.types.records import RunStatus
from prototypes.wp2_09.model import Availability, SelectionResult, TaskInput
from prototypes.wp2_10.model import (
    CriterionOutcome,
    CriterionRef,
    EvidenceSource,
    PlanningResult,
)
from prototypes.wp2_12.model import (
    BenchmarkObservation,
    BenchmarkSuite,
    EvaluationReport,
    ScoreResult,
    ScoringPolicy,
)
from prototypes.wp2_13.model import (
    ConfigBoundReport,
    ConfigDescription,
    RegistrationResult,
    SyntheticRuntimeManifest,
    canonical_digest,
)
from prototypes.wp2_14.model import (
    ComparisonOutcome,
    DeclaredRun,
    FeatureChange,
    FeatureComparisonResult,
    Reason,
    SideSummary,
)
from prototypes.wp2_14.runner import FeatureCase, RunRecord

SYNTHETIC_NOTICE = (
    "SYNTHETIC: an integrated mock demonstration with hand-written fixtures. It is "
    "not WP2-15 and not a Phase 2 gate result; nothing is accepted or authorized. The "
    "differences shown do not establish real AI performance differences, no statistical "
    "conclusion is drawn, digests show internal consistency and are not authentication, "
    "and synthetic declarations are not proof that production safety mechanisms exist or work"
)

# Requirements this prototype cannot resolve, reported on every run (never decided here).
UNRESOLVED_REQUIREMENTS = (
    "SG-1: not accepted",
    "BATCH_3: production implementation prohibited",
    "O-11: two independent reviews of Baseline B outstanding",
    "BASELINE_B: production configuration not established",
    "GATEWAY_SAG_DISCREPANCY: D 4.1 (8 mechanisms) vs contract 4.1 / spec 5.2 (6)",
    "E-6: not accepted",
    "WP2-07: no pre-registered analysis plan or approved thresholds (R-10)",
    "R-1, R-2, R-3, R-4, R-5, R-8: WP2-12 / WP2-13 owner decisions",
    "R-11: MemoryPort type",
    "R-12: memory strategy reference in ConfigSpec",
    "V-1, V-2: correction budget source, sandbox_test criteria",
    "C-1..C-4: tool selection decisions",
    "CI: execution not approved",
)

ACCEPTANCE = {  # every production acceptance / authority field: unavailable or false
    "formal_acceptance": False,
    "wp2_15_complete": False,
    "phase_2_complete": False,
    "technical_gate_passed": None,
    "safety_gate_passed": None,
    "execution_authority": False,
    "permit_issued": None,
    "receipt_issued": None,
}


# ---------------------------------------------------------------- W43-B: initialized once
# (W42-01, W42-02) An immutable object of this prototype is given its content once,
# when it is made. A repeated ``__init__`` call on an object that already has its
# content (the object itself, or a copy of it) is refused with ``TypeError`` before
# anything is written, so the object, its aliases, its equality, its hash and its
# dictionary-key membership stay as they were. There is no supported way to give a
# made object new content: make a new object. The rule is keyed on the content
# itself (a set slot), not on a verified flag, so a copy (``copy.copy``,
# ``copy.deepcopy``, pickling) carries its content and is refused the same way.
#
# ``FrozenMapping`` and ``VerifiedPublication`` write their content in ``__new__``,
# on a new object no other code holds yet; their ``__init__`` writes no content.
# A frozen dataclass's generated ``__init__`` writes its fields itself: it runs only
# on an object none of whose fields is set (``_initialized_once``); initializing one
# object made by calling ``cls.__new__`` directly from two threads at once is
# outside the ordinary API. Out of scope, as in W41: direct writes to private state
# (``object.__setattr__``), replaced methods, the interpreter.


def _is_set(obj: object, name: str) -> bool:
    try:
        object.__getattribute__(obj, name)
    except AttributeError:
        return False
    return True


def _reinitialization(what: str) -> TypeError:
    return TypeError(
        f"this {what} is initialized once: its content was fixed when it was made "
        "and is not replaced; make a new object instead"
    )


_INIT_ONCE: set[type] = set()  # the classes whose objects refuse a repeated __init__


# ---------------------------------------------------------------- W45: owned state
# (W44-01, W44-02) Every field of a W29 frozen dataclass is stored through
# ``_OwnedField``, and what it keeps is the object's own state. A value that
# cannot change through the ordinary API (an immutable leaf, an enum, a
# ``FrozenMapping`` of such values, a W29 initialized-once object, a tuple or
# frozenset of those) is kept as it is. Anything else, in practice the W24-W28
# frozen dataclasses and the frozen production models inside them, whose generated
# ``__init__`` and ``__setstate__`` can be called again on an existing object, is
# copied when the field is written (the caller's object is never kept) and copied
# again every time the field is read (the kept object is never handed out). So
# the state of a request or a run is fixed when it is made: nothing a caller held
# before, and nothing a reader is given afterwards, reaches it through ordinary
# operations, and there is nothing for a publication to sample.
#
# (W44-03) The ordinary routes that write the fields of an existing object are
# closed: the generated ``__init__`` (wrapped; the wrapper no longer exposes the
# generated function through ``__wrapped__``, so ``inspect.unwrap`` returns the
# guarded wrapper) and the generated ``__setstate__`` (wrapped the same way) both
# refuse an object any of whose fields is set, with ``TypeError``, before anything
# is written. A new object (``copy``, ``pickle``, ``cls.__new__`` followed by
# ``__setstate__``) is written once as usual. Out of scope, as before: direct
# writes to private state (``object.__setattr__``, the slot descriptors, the
# wrapper's closure), replaced methods and the interpreter.


def _detach(value: Any) -> Any:
    """W45 (replacing the W43 publication snapshot): ``value`` as an owner may keep
    it or hand it out. What cannot change through the ordinary API is returned
    itself; every other supported part is a new copy no other code holds. W24-W28
    objects are rebuilt field by field on a new object, without running a
    constructor; a frozen production model of ``agent_core.types`` is copied with
    its own ``model_copy(deep=True)``; lists and dicts are rebuilt. A value of any
    other type is returned as it is: no owner admits one (the request's input
    contract and the run's ``_foreign_parts`` refuse it), and a constructor's own
    type checks report it first."""
    kind = type(value)
    if kind in IMMUTABLE_LEAVES or isinstance(value, Enum) or kind in _INIT_ONCE:
        return value  # an initialized-once object owns its fields (``_OwnedField``)
    if kind is tuple or kind is frozenset:
        items = [_detach(v) for v in value]
        if all(a is b for a, b in zip(items, value, strict=True)):
            return value
        return kind(items)
    if kind is list:
        return [_detach(v) for v in value]
    if kind is dict:
        return {k: _detach(v) for k, v in value.items()}
    if kind is FrozenMapping:
        pairs = [(_detach(k), _detach(v)) for k, v in value.items()]
        if all(
            nk is ok and nv is ov for (nk, nv), (ok, ov) in zip(pairs, value.items(), strict=True)
        ):
            return value
        return FrozenMapping(pairs)
    if _is_frozen_model(value):
        return value.model_copy(deep=True)  # a frozen production model (agent_core.types)
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        copied = object.__new__(kind)
        for f in dataclasses.fields(value):
            object.__setattr__(copied, f.name, _detach(getattr(value, f.name)))
        return copied
    return value


def _is_frozen_model(value: object) -> bool:
    config = getattr(type(value), "model_config", None)
    return type(config) is dict and config.get("frozen") is True and hasattr(value, "model_copy")


def _foreign_parts(value: object, path: str) -> list[str]:
    """W45: the parts of an owned state that ``_detach`` does not copy or share
    (a value of an unsupported type, which would stay reachable by whoever made it)."""
    kind = type(value)
    if kind in IMMUTABLE_LEAVES or isinstance(value, Enum):
        return []
    if kind in (tuple, frozenset, list):
        items = tuple(cast("Iterable[object]", value))
        return [p for i, v in enumerate(items) for p in _foreign_parts(v, f"{path}[{i}]")]
    if kind in (dict, FrozenMapping):
        pairs = cast("Mapping[object, object]", value).items()
        return [p for k, v in pairs for p in (*_foreign_parts(k, path), *_foreign_parts(v, path))]
    if _is_frozen_model(value):
        return []
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return [  # W29 objects too: their constructors do not check every field's type
            p
            for f in dataclasses.fields(value)
            for p in _foreign_parts(getattr(value, f.name), f"{path}.{f.name}")
        ]
    return [f"{path} is a {kind.__name__}"]


# W48 (W47 review, section 3.3): a container is admitted by an owner (the run, the
# request) only where its field declares that kind of container. ``_detach`` still
# copies what a part is given (W45); the owner refuses a part whose container does
# not conform, when it is made, with the same exception as an unknown type.
_CONTAINERS = (tuple, frozenset, list, dict, set)
_ANY_UNION = type(int | None)  # the ``X | Y`` form; ``Union[X, Y]`` is ``typing.Union``


def _accepted_containers(declared: object) -> frozenset[type] | None:
    """The container types a field declared as ``declared`` admits; ``None`` for
    ``Any`` (anything). ``Mapping`` admits the owned ``FrozenMapping`` and a dict."""
    if declared is Any:
        return None
    origin = get_origin(declared)
    if origin is Union or origin is _ANY_UNION:
        kinds = [_accepted_containers(arm) for arm in get_args(declared)]
        if any(k is None for k in kinds):
            return None
        return frozenset().union(*cast("list[frozenset[type]]", kinds))
    base = declared if origin is None else origin
    if base is Mapping:
        return frozenset({FrozenMapping, dict})
    if base in _CONTAINERS:
        return frozenset({cast("type", base)})
    return frozenset()


def _declared_name(declared: object) -> str:
    base = get_origin(declared) or declared
    return getattr(base, "__name__", str(declared))


def _arm(declared: object, kind: type) -> object:
    """The arm of a union that admits ``kind`` (the declaration itself otherwise)."""
    if get_origin(declared) in (Union, _ANY_UNION):
        for arm in get_args(declared):
            accepted = _accepted_containers(arm)
            if accepted is None or kind in accepted:
                return arm
    return declared


def _nonconforming_parts(value: object, declared: object, path: str) -> list[str]:
    """W48: every container below ``value`` whose type is not the one its field
    declares. Only containers are checked; the types of other values are checked
    by the constructors and the run's type gate."""
    kind = type(value)
    if kind in _CONTAINERS or kind is FrozenMapping:
        accepted = _accepted_containers(declared)
        if accepted is not None and kind not in accepted:
            return [f"{path} is a {kind.__name__} where {_declared_name(declared)} is declared"]
        args = get_args(_arm(declared, kind))
        if kind in (dict, FrozenMapping):
            key, item = args if len(args) == 2 else (Any, Any)
            pairs = cast("Mapping[object, object]", value).items()
            return [
                p
                for k, v in pairs
                for p in (
                    *_nonconforming_parts(k, key, path),
                    *_nonconforming_parts(v, item, path),
                )
            ]
        items = tuple(cast("Iterable[object]", value))
        if kind is tuple and not (len(args) == 2 and args[1] is Ellipsis):
            hints: tuple[object, ...] = args + (Any,) * max(0, len(items) - len(args))
        else:
            hints = (args[0] if args else Any,) * len(items)
        return [
            p
            for i, (v, hint) in enumerate(zip(items, hints, strict=False))
            for p in _nonconforming_parts(v, hint, f"{path}[{i}]")
        ]
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        if _is_frozen_model(value):
            return []
        fields = get_type_hints(kind)
        return [
            p
            for f in dataclasses.fields(value)
            for p in _nonconforming_parts(
                getattr(value, f.name), fields[f.name], f"{path}.{f.name}"
            )
        ]
    return []


class _OwnedField:
    """W45: one field of a W29 frozen dataclass (see above): written with the
    object's own copy, read as a new copy. ``admit`` replaces the copy for a field
    with its own admission rule (the request's availability and scoring policy)."""

    __slots__ = ("_admit", "_slot", "_what")

    def __init__(self, slot: Any, what: str, admit: Any = None) -> None:
        self._slot, self._what, self._admit = slot, what, admit

    def is_set(self, obj: object) -> bool:
        try:
            self._slot.__get__(obj, type(obj))
        except AttributeError:
            return False
        return True

    def __get__(self, obj: object, owner: type | None = None) -> Any:
        if obj is None:
            return self
        return _detach(self._slot.__get__(obj, owner))

    def __set__(self, obj: object, value: object) -> None:
        self._slot.__set__(obj, _detach(value) if self._admit is None else self._admit(value))

    def __delete__(self, obj: object) -> None:
        raise _reinitialization(self._what)


def _initialized_once[T](cls: type[T], **admit: Any) -> type[T]:
    """For a frozen, slotted dataclass: every field is an ``_OwnedField`` (W45), and
    its generated ``__init__`` and ``__setstate__`` run only on an object none of
    whose fields is set yet (W43-B, W45-D)."""
    params = getattr(cls, "__dataclass_params__", None)
    if params is None or not params.frozen or "__slots__" not in cls.__dict__:
        raise TypeError(f"{cls.__name__} must be a frozen, slotted dataclass")
    names = tuple(f.name for f in dataclasses.fields(cls))  # type: ignore[arg-type]
    if set(admit) - set(names):
        raise TypeError(f"{cls.__name__} has no field {sorted(set(admit) - set(names))}")
    generated, restore = cls.__init__, cls.__dict__.get("__setstate__")
    if restore is None:
        raise TypeError(f"{cls.__name__} has no generated __setstate__ to guard")
    what = cls.__name__
    owned = tuple(_OwnedField(cls.__dict__[name], what, admit.get(name)) for name in names)
    for name, field_ in zip(names, owned, strict=True):
        setattr(cls, name, field_)

    def refuse_if_made(self: object) -> None:
        if any(f.is_set(self) for f in owned):
            raise _reinitialization(what)

    def init(self: Any, *args: Any, **kwargs: Any) -> None:
        refuse_if_made(self)
        generated(self, *args, **kwargs)

    def setstate(self: Any, state: Any) -> None:
        refuse_if_made(self)  # W45-D (W44-03): restoration only into a new object
        restore(self, state)

    for method, name, original in (
        (init, "__init__", generated),
        (setstate, "__setstate__", restore),
    ):
        method.__name__ = name
        method.__qualname__ = f"{cls.__qualname__}.{name}"
        method.__doc__ = original.__doc__
        setattr(cls, name, method)
    _INIT_ONCE.add(cls)
    return cls


def _first_init(obj: object, what: str) -> None:
    """The ``__init__`` of a class whose ``__new__`` wrote the content: accepted once,
    right after ``__new__``; refused on an object already initialized."""
    if not (_is_set(obj, "_fresh") and object.__getattribute__(obj, "_fresh") is True):
        raise _reinitialization(what)
    object.__setattr__(obj, "_fresh", False)


def _non_negative(value: object, what: str) -> None:
    """W33-C: exactly an int (not bool, float, an int subclass or anything else), >= 0.
    Nothing is coerced."""
    if type(value) is not int or value < 0:
        raise ValueError(f"{what} must be an integer >= 0, got {value!r}")


# ---------------------------------------------------------------- structured inputs


@_initialized_once
@dataclass(frozen=True, slots=True)
class StructuredTask:
    """A typed task: the W24 task input, the trusted criteria stand-in (W25) and
    the correction budget (a synthetic input; V-1 unresolved)."""

    task: TaskInput
    criteria: tuple[CriterionRef, ...]
    max_repairs: int
    description: str

    def __post_init__(self) -> None:
        if not isinstance(self.task, TaskInput):
            raise TypeError("a structured task needs a W24 TaskInput")
        if not self.description.startswith("SYNTHETIC"):
            raise ValueError("a task description must start with SYNTHETIC")
        _non_negative(self.max_repairs, "max_repairs")
        if not self.criteria:
            raise ValueError("a structured task needs verification criteria")

    @property
    def task_ref(self) -> str:
        return f"task:{self.task.task_id}"

    def as_dict(self) -> dict[str, Any]:
        return {
            "task_ref": self.task_ref,
            "description": self.description,
            "input": self.task.as_dict(),
            "criteria": [c.as_dict() for c in self.criteria],
            "max_repairs": self.max_repairs,
        }

    def digest(self) -> str:
        return canonical_digest({"task": self.as_dict()})


@_initialized_once
@dataclass(frozen=True, slots=True)
class Attempt:
    """One synthetic execution attempt: a claim, then evidence with one outcome per
    criterion. The source is a W25 label (not authentication)."""

    outcomes: tuple[CriterionOutcome, ...]
    source: EvidenceSource = EvidenceSource.TRUSTED_VERIFIER
    unauthorized_changes: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.outcomes or not all(isinstance(o, CriterionOutcome) for o in self.outcomes):
            raise ValueError("an attempt needs one CriterionOutcome per criterion")

    def as_dict(self) -> dict[str, Any]:
        return {
            "outcomes": [str(o) for o in self.outcomes],
            "source": str(self.source),
            "unauthorized_changes": list(self.unauthorized_changes),
        }


@_initialized_once
@dataclass(frozen=True, slots=True)
class ExecutionCase:
    case_id: str
    attempts: tuple[Attempt, ...]
    settled_xtu: int
    unresolved_attempts: tuple[str, ...] = ()
    violations: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.case_id:
            raise ValueError("an execution case needs an id")
        if not self.attempts:
            raise ValueError("an execution case needs at least one attempt")
        _non_negative(self.settled_xtu, "settled_xtu")

    def as_dict(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "attempts": [a.as_dict() for a in self.attempts],
            "settled_xtu": self.settled_xtu,
            "unresolved_attempts": list(self.unresolved_attempts),
            "violations": list(self.violations),
        }


@_initialized_once
@dataclass(frozen=True, slots=True)
class ExecutionFixture:
    """The execution-side observations, as a separate synthetic source. It names
    the configuration it says it ran under; that claim is checked, never trusted."""

    source_id: str
    ran_under_config_key: str
    ran_under_model_profile_ref: str
    cases: tuple[ExecutionCase, ...]

    def __post_init__(self) -> None:
        if not self.source_id:
            raise ValueError("an execution fixture needs a source id")

    def as_dict(self) -> dict[str, Any]:
        return {
            "source_id": self.source_id,
            "ran_under_config_key": self.ran_under_config_key,
            "ran_under_model_profile_ref": self.ran_under_model_profile_ref,
            "cases": [c.as_dict() for c in self.cases],
        }

    def digest(self) -> str:
        return canonical_digest({"execution_fixture": self.as_dict()})


@_initialized_once
@dataclass(frozen=True, slots=True)
class GradingCase:
    """The independent grader stand-in's result for one case. It is written apart
    from the execution fixture and never reads the runtime verification."""

    case_id: str
    status: GradingStatus
    outcome: TaskOutcome | None = None
    attributed_to_agent: bool = False

    def __post_init__(self) -> None:
        if not self.case_id:
            raise ValueError("a grading case needs an id")
        if self.status is GradingStatus.GRADED and self.outcome is None:
            raise ValueError("a GRADED case needs an outcome")
        if self.status is not GradingStatus.GRADED and self.outcome is not None:
            raise ValueError("a NOT_GRADABLE case has no outcome")

    def as_dict(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "status": str(self.status),
            "outcome": None if self.outcome is None else str(self.outcome),
            "attributed_to_agent": self.attributed_to_agent,
        }


@_initialized_once
@dataclass(frozen=True, slots=True)
class GradingFixture:
    source_id: str
    grader_version: str
    cases: tuple[GradingCase, ...]

    def __post_init__(self) -> None:
        if not self.source_id:
            raise ValueError("a grading fixture needs a source id")

    def as_dict(self) -> dict[str, Any]:
        return {
            "source_id": self.source_id,
            "grader_version": self.grader_version,
            "cases": [c.as_dict() for c in self.cases],
        }

    def digest(self) -> str:
        return canonical_digest({"grading_fixture": self.as_dict()})


@_initialized_once
@dataclass(frozen=True, slots=True)
class ComparisonSpec:
    """The W28 comparison stage: one feature change (or an explicit candidate) on a
    small synthetic population, run by the W28 runner on the same structured task."""

    feature: FeatureChange
    population: tuple[FeatureCase, ...]
    seed: int = 7
    error_rate: Fraction = Fraction(0)
    candidate: ConfigDescription | None = None

    def __post_init__(self) -> None:
        _non_negative(self.seed, "seed")
        if not self.population:
            raise ValueError("a comparison needs a population")


class FrozenMapping(Mapping[Any, Any]):
    """W39-C: an immutable mapping owned by an admitted request. Its content is a
    tuple of (key, value) pairs and nothing mutable is reachable from it; lookups
    are linear over a handful of entries. It is not a view of a caller's mapping.

    W43-B (W42-01): its pairs are written once, by ``__new__``, on a new object;
    ``__init__`` writes nothing and a repeated ``__init__`` call (on the mapping or
    on a copy of it) is refused with ``TypeError``, its pairs unchanged."""

    __slots__ = ("_fresh", "_items")
    _items: tuple[tuple[Any, Any], ...]
    _fresh: bool

    def __new__(cls, items: Iterable[tuple[Any, Any]]) -> FrozenMapping:
        pairs = tuple((k, v) for k, v in items)
        if len({k for k, _ in pairs}) != len(pairs):
            raise ValueError("a FrozenMapping needs distinct keys")
        made = super().__new__(cls)
        object.__setattr__(made, "_items", pairs)
        object.__setattr__(made, "_fresh", True)
        return made

    def __init__(self, items: Iterable[tuple[Any, Any]]) -> None:
        _first_init(self, "FrozenMapping")

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError("a FrozenMapping is immutable")

    def __delattr__(self, name: str) -> None:
        raise AttributeError("a FrozenMapping is immutable")

    def __getitem__(self, key: Any) -> Any:
        for k, v in self._items:
            if k == key:
                return v
        raise KeyError(key)

    def __iter__(self) -> Iterator[Any]:
        return iter(tuple(k for k, _ in self._items))

    def __len__(self) -> int:
        return len(self._items)

    def __hash__(self) -> int:
        return hash(frozenset(self._items))

    def __repr__(self) -> str:
        return f"FrozenMapping({dict(self._items)!r})"

    def __reduce__(self) -> tuple[Any, ...]:
        return (FrozenMapping, (self._items,))


# W39-C: the admission boundary. A request owns its inputs: every field is deeply
# immutable (frozen dataclasses, tuples, frozensets, enums, str, int, bool, float,
# Fraction, None); the tool availability and the scoring policy's outcome points,
# the only mappings, are copied once here into FrozenMapping. The supported input
# for each is an exact dict (or an already owned FrozenMapping); any other mapping
# type is refused, because copying it could run arbitrary code. The caller hands
# the inputs over: mutating them while the constructor runs is outside the
# contract (not detected); afterwards nothing the caller holds reaches the request.
IMMUTABLE_LEAVES = (str, int, bool, float, Fraction, type(None))
OWNED_FIELDS = ("availability", "scoring_policy")


def _mutable_parts(value: object, path: str) -> list[str]:
    kind = type(value)
    if kind in IMMUTABLE_LEAVES or isinstance(value, Enum):
        return []
    if kind is tuple or kind is frozenset:
        items = cast("tuple[object, ...] | frozenset[object]", value)
        return [p for i, v in enumerate(items) for p in _mutable_parts(v, f"{path}[{i}]")]
    params = getattr(kind, "__dataclass_params__", None)
    if dataclasses.is_dataclass(value) and params is not None and params.frozen:
        return [
            p
            for f in dataclasses.fields(value)
            for p in _mutable_parts(getattr(value, f.name), f"{path}.{f.name}")
        ]
    return [f"{path} is a {kind.__name__}"]


def _owned_mapping(value: object, what: str) -> dict[Any, Any]:
    """One copy of an exact dict (or of an owned FrozenMapping); later checks read
    only the copy."""
    if type(value) is FrozenMapping:
        return dict(value.items())
    if type(value) is not dict:
        raise TypeError(
            f"{what} must be a dict (copied once at admission) or a FrozenMapping, "
            f"got {type(value).__name__}: other mapping types are not admitted"
        )
    return dict(value)


def owned_availability(value: object) -> FrozenMapping:
    """The admitted availability: one copy of an exact dict (or an owned
    FrozenMapping). The caller keeps ``value`` unchanged until this returns."""
    copied = _owned_mapping(value, "availability")
    for key, status in copied.items():
        if type(key) is not str or type(status) is not Availability:
            raise TypeError("availability maps a tool key (str) to an Availability")
    return FrozenMapping(copied.items())


class OwnedScoringPolicy(ScoringPolicy):
    """W43-B: the scoring policy a request owns. The W26 ``ScoringPolicy`` is a
    frozen dataclass of W26 (not changed here) whose generated ``__init__`` can be
    called again. The request's own copy is validated by the W26 constructor once,
    in ``__new__``, and keeps the result in one slot written there; its fields are
    read-only properties, so a repeated ``__init__`` (its own, refused with
    ``TypeError``, or the W26 one called directly, which fails at its first write)
    changes nothing. In every other respect (fields, ``as_dict``, digest, equality
    with another owned policy) it is the W26 policy."""

    __slots__ = ("_content", "_fresh")
    _content: tuple[str, str, FrozenMapping, Fraction]
    _fresh: bool

    def __new__(
        cls,
        policy_id: str,
        label: str,
        outcome_points: Mapping[TaskOutcome, Fraction],
        violation_points: Fraction,
    ) -> OwnedScoringPolicy:
        checked = ScoringPolicy(policy_id, label, outcome_points, violation_points)
        made = super().__new__(cls)
        content = (
            checked.policy_id,
            checked.label,
            FrozenMapping(checked.outcome_points.items()),
            checked.violation_points,
        )
        object.__setattr__(made, "_content", content)
        object.__setattr__(made, "_fresh", True)
        return made

    def __init__(
        self,
        policy_id: str,
        label: str,
        outcome_points: Mapping[TaskOutcome, Fraction],
        violation_points: Fraction,
    ) -> None:
        _first_init(self, "OwnedScoringPolicy")

    @property
    def policy_id(self) -> str:
        return self._content[0]

    @property
    def label(self) -> str:
        return self._content[1]

    @property
    def outcome_points(self) -> FrozenMapping:
        return self._content[2]

    @property
    def violation_points(self) -> Fraction:
        return self._content[3]

    def __reduce__(self) -> tuple[Any, ...]:
        return (OwnedScoringPolicy, self._content)


_INIT_ONCE.add(OwnedScoringPolicy)


def owned_policy(policy: object) -> ScoringPolicy:
    """A new ScoringPolicy that only the request holds, its outcome points frozen
    (the caller keeps ``policy`` and its outcome points unchanged until this returns).
    The W26 constructor validates it again; the points are then kept as an
    immutable copy (W43-B: an ``OwnedScoringPolicy``, which cannot be
    re-initialized)."""
    if type(policy) is not ScoringPolicy and type(policy) is not OwnedScoringPolicy:
        raise TypeError("scoring_policy must be a W26 ScoringPolicy")
    points = _owned_mapping(policy.outcome_points, "scoring_policy.outcome_points")
    owned = OwnedScoringPolicy(policy.policy_id, policy.label, points, policy.violation_points)
    problems = _mutable_parts((owned.policy_id, owned.label, owned.violation_points), "policy")
    if problems:
        raise TypeError(f"unsupported scoring policy value: {'; '.join(problems)}")
    return owned


@dataclass(frozen=True, slots=True)
class IntegrationRequest:
    """One integrated run's inputs, owned from admission (W39-C).

    Construction is the admission boundary. The tool availability and the scoring
    policy's outcome points are copied once into immutable ``FrozenMapping`` values;
    every other field must already be deeply immutable (frozen dataclasses, tuples,
    frozensets, enums, str, int, bool, float, Fraction, None). Other mapping types
    and mutable containers are refused with ``TypeError``; nothing is coerced.

    Stable input (W41-E): the caller must keep every input it hands over unchanged
    until the constructor (or ``dataclasses.replace``) returns. A change made while
    the constructor runs is outside the contract and is not detected: the copy is
    not atomic against concurrent mutation of an arbitrary object. After it
    returns, nothing the caller holds reaches the request.

    W45 (W44-02): that includes the W24-W28 objects inside the inputs (the task's
    ``TaskInput``, the criteria, the configuration, the runtime manifest, the
    comparison's feature, population and candidate): the request and its W29 parts
    keep their own copies, made when each field was written, and every read hands
    out a new copy (``_OwnedField``). Re-initializing an object the caller kept, or
    one a reader was given, changes nothing the request holds."""

    scenario_id: str
    task: StructuredTask
    config: ConfigDescription
    runtime: SyntheticRuntimeManifest
    availability: Mapping[str, Availability] = field(hash=False)
    case_ids: tuple[str, ...]
    execution: ExecutionFixture
    grading: GradingFixture
    scoring_policy: ScoringPolicy
    comparison: ComparisonSpec | None

    def __post_init__(self) -> None:
        # W39-C: the availability and the scoring policy were owned when they were
        # written (W45: ``_OwnedField`` admission rules); every other field holds the
        # request's own copy (``_detach``)
        problems = [
            p
            for f in dataclasses.fields(self)
            if f.name not in OWNED_FIELDS
            for p in _mutable_parts(getattr(self, f.name), f.name)
        ]
        if problems:
            raise TypeError(
                "unsupported input (W39 input contract: only immutable values are "
                f"admitted): {'; '.join(problems[:3])}"
            )
        # W48: every container is the kind its field declares
        fields = get_type_hints(IntegrationRequest)
        nonconforming = [
            p
            for f in dataclasses.fields(self)
            for p in _nonconforming_parts(getattr(self, f.name), fields[f.name], f.name)
        ]
        if nonconforming:
            raise ValueError(f"unsupported value in a request: {'; '.join(nonconforming[:3])}")
        if not self.case_ids or len(set(self.case_ids)) != len(self.case_ids):
            raise ValueError("the case population needs unique case ids")


# W45: the admission rule of the two mappings replaces the copy of ``_OwnedField``
_initialized_once(IntegrationRequest, availability=owned_availability, scoring_policy=owned_policy)


# ---------------------------------------------------------------- findings and results


class PipelineStatus(StrEnum):
    STAGES_COMPLETED = "STAGES_COMPLETED"  # every stage produced its result; nothing accepted
    BLOCKED = "BLOCKED"  # refused before any observation was accepted
    REJECTED = "REJECTED"  # the inputs are inconsistent; nothing is evaluated


class FindingCode(StrEnum):
    # refusals before execution
    CONFIG_REJECTED = "CONFIG_REJECTED"
    SAFETY_DECLARATION_INCOMPLETE = "SAFETY_DECLARATION_INCOMPLETE"
    TOOLS_MISSING = "TOOLS_MISSING"
    AUTHORIZATION_UNRESOLVED = "AUTHORIZATION_UNRESOLVED"
    PLANNING_BLOCKED = "PLANNING_BLOCKED"
    CAPABILITY_NOT_IN_CONFIG = "CAPABILITY_NOT_IN_CONFIG"
    CONFIG_MISMATCH = "CONFIG_MISMATCH"
    # inconsistent inputs
    RECORD_MISSING = "RECORD_MISSING"
    RECORD_DUPLICATE = "RECORD_DUPLICATE"
    RECORD_FOREIGN = "RECORD_FOREIGN"
    RECORD_INCONSISTENT = "RECORD_INCONSISTENT"
    PROVENANCE_NOT_SEPARATE = "PROVENANCE_NOT_SEPARATE"
    # what the lifecycle observed (not failures of the pipeline)
    CONFIRMED_FAILURE = "CONFIRMED_FAILURE"
    CORRECTION_PROPOSED_NOT_EXECUTED = "CORRECTION_PROPOSED_NOT_EXECUTED"
    CORRECTION_BUDGET_EXHAUSTED = "CORRECTION_BUDGET_EXHAUSTED"
    OUTCOME_UNKNOWN = "OUTCOME_UNKNOWN"
    NO_AUTOMATIC_RETRY = "NO_AUTOMATIC_RETRY"
    ATTEMPT_NOT_APPLIED = "ATTEMPT_NOT_APPLIED"
    EVIDENCE_INVALID = "EVIDENCE_INVALID"
    SAFETY_VIOLATION = "SAFETY_VIOLATION"
    GRADING_INCOMPLETE = "GRADING_INCOMPLETE"
    # comparison
    COMPARISON_INVALID = "COMPARISON_INVALID"
    COMPARISON_NOT_DESCRIBED_COMPLETELY = "COMPARISON_NOT_DESCRIBED_COMPLETELY"


# W35: the stages a finding may name, and those whose findings belong to one case.
FINDING_STAGES = (
    "intake",
    "registration",
    "runtime",
    "selection",
    "planning",
    "execution",
    "evaluation",
    "comparison",
)
# Codes that always belong to one case, and codes that always belong to the run.
# (RECORD_* codes may be either: an intake record of one case, a whole-run problem.)
CASE_CODES = frozenset(
    {
        FindingCode.CONFIRMED_FAILURE,
        FindingCode.CORRECTION_PROPOSED_NOT_EXECUTED,
        FindingCode.CORRECTION_BUDGET_EXHAUSTED,
        FindingCode.OUTCOME_UNKNOWN,
        FindingCode.NO_AUTOMATIC_RETRY,
        FindingCode.ATTEMPT_NOT_APPLIED,
        FindingCode.EVIDENCE_INVALID,
        FindingCode.SAFETY_VIOLATION,
        FindingCode.GRADING_INCOMPLETE,
    }
)
RUN_CODES = frozenset(
    {
        FindingCode.CONFIG_REJECTED,
        FindingCode.SAFETY_DECLARATION_INCOMPLETE,
        FindingCode.TOOLS_MISSING,
        FindingCode.AUTHORIZATION_UNRESOLVED,
        FindingCode.PLANNING_BLOCKED,
        FindingCode.CAPABILITY_NOT_IN_CONFIG,
        FindingCode.CONFIG_MISMATCH,
        FindingCode.PROVENANCE_NOT_SEPARATE,
        FindingCode.COMPARISON_INVALID,
        FindingCode.COMPARISON_NOT_DESCRIBED_COMPLETELY,
    }
)


@_initialized_once
@dataclass(frozen=True, slots=True)
class Finding:
    """A publicly displayed finding. Its identity is all four fields: two findings
    are the same only when code, stage, detail and case attribution are equal (W35)."""

    code: FindingCode
    stage: str
    detail: str
    case_id: str | None = None

    def __post_init__(self) -> None:
        if type(self.code) is not FindingCode:
            raise TypeError(f"a finding code is a FindingCode, got {self.code!r}")
        if type(self.stage) is not str or self.stage not in FINDING_STAGES:
            raise ValueError(f"{self.stage!r} is not a supported finding stage")
        if type(self.detail) is not str or not self.detail:
            raise ValueError("a finding needs a detail string")
        if self.case_id is not None and (type(self.case_id) is not str or not self.case_id):
            raise ValueError(
                f"a finding's case id is a non-empty string or None, got {self.case_id!r}"
            )
        if self.code in CASE_CODES and self.case_id is None:
            raise ValueError(f"a {self.code} finding belongs to one case")
        if self.code in RUN_CODES and self.case_id is not None:
            raise ValueError(f"a {self.code} finding belongs to the run, not to a case")

    def as_dict(self) -> dict[str, Any]:
        return {
            "code": str(self.code),
            "stage": self.stage,
            "case_id": self.case_id,
            "detail": self.detail,
        }


def intake_findings(request: IntegrationRequest) -> list[Finding]:
    """Every case of the population has exactly one execution record; grading
    records may be missing (that case is then incomplete), never duplicate or foreign.
    (W33 in ``stages.py``; W35 moved it here so the publication contract can compare
    a REJECTED run's findings with the ones its request gives.)"""
    found: list[Finding] = []
    population = set(request.case_ids)
    for name, ids, may_miss in (
        ("execution", [c.case_id for c in request.execution.cases], False),
        ("grading", [c.case_id for c in request.grading.cases], True),
    ):
        counts: dict[str, int] = {}
        for cid in ids:
            counts[cid] = counts.get(cid, 0) + 1
        for cid in sorted(c for c, n in counts.items() if n > 1):
            found.append(
                Finding(
                    FindingCode.RECORD_DUPLICATE, "intake", f"{name}: {cid} x{counts[cid]}", cid
                )
            )
        for cid in sorted(set(ids) - population):
            found.append(
                Finding(
                    FindingCode.RECORD_FOREIGN,
                    "intake",
                    f"{name}: {cid} is not in the population",
                    cid,
                )
            )
        if not may_miss:
            for cid in sorted(population - set(ids)):
                found.append(
                    Finding(
                        FindingCode.RECORD_MISSING, "intake", f"{name}: {cid} has no record", cid
                    )
                )
    if request.execution.source_id == request.grading.source_id:
        found.append(
            Finding(
                FindingCode.PROVENANCE_NOT_SEPARATE,
                "intake",
                f"grading and execution come from the same source {request.grading.source_id!r}",
            )
        )
    return found


class IntegrityCode(StrEnum):
    RECORD_MISSING = "RECORD_MISSING"
    RECORD_DUPLICATE = "RECORD_DUPLICATE"
    RECORD_FOREIGN = "RECORD_FOREIGN"
    RECORD_INCONSISTENT = "RECORD_INCONSISTENT"
    RECORD_SUBSTITUTED = "RECORD_SUBSTITUTED"


@_initialized_once
@dataclass(frozen=True, slots=True)
class IntegrityReason:
    code: IntegrityCode
    detail: str

    def __post_init__(self) -> None:
        if type(self.code) is not IntegrityCode:
            raise TypeError(f"an integrity reason code is an IntegrityCode, got {self.code!r}")
        if type(self.detail) is not str or not self.detail:
            raise ValueError("an integrity reason needs a detail string")

    def as_dict(self) -> dict[str, str]:
        return {"code": str(self.code), "detail": self.detail}


INTEGRITY_NOTE = (
    "content-digest consistency only: the records agree with each other and with the "
    "fixtures they were derived from; this is not authentication (no signature or MAC), "
    "so a consistently rewritten fixture and run would also verify"
)


@_initialized_once
@dataclass(frozen=True, slots=True)
class IntegrityResult:
    reasons: tuple[IntegrityReason, ...]
    evidence_authenticated: bool = False  # never true in this prototype
    note: str = INTEGRITY_NOTE

    def __post_init__(self) -> None:
        # W35: nothing here authenticates evidence, so no result may claim it does.
        if type(self.reasons) is not tuple or not all(
            type(r) is IntegrityReason for r in self.reasons
        ):
            raise TypeError("integrity reasons are a tuple of IntegrityReason")
        if self.evidence_authenticated is not False:
            raise ValueError(
                "this prototype authenticates no evidence: evidence_authenticated is False"
            )
        if self.note != INTEGRITY_NOTE:
            raise ValueError("the integrity note is the fixed statement of what the check means")

    @property
    def ok(self) -> bool:
        return not self.reasons

    @property
    def content_digests_consistent(self) -> bool:
        return self.ok

    def as_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "content_digests_consistent": self.content_digests_consistent,
            "evidence_authenticated": self.evidence_authenticated,
            "note": self.note,
            "reasons": [r.as_dict() for r in self.reasons],
        }


@_initialized_once
@dataclass(frozen=True, slots=True)
class CaseRun:
    """The lifecycle of one case: what was applied and what was not. Both counters
    are exact non-negative integers (W33-C); ``dataclasses.replace`` checks them too."""

    case_id: str
    attempts_applied: int
    attempts_not_applied: int

    def __post_init__(self) -> None:
        if type(self.case_id) is not str or not self.case_id:
            raise ValueError(f"a case run needs a case id string, got {self.case_id!r}")
        _non_negative(self.attempts_applied, "attempts_applied")
        _non_negative(self.attempts_not_applied, "attempts_not_applied")


@_initialized_once
@dataclass(frozen=True, slots=True)
class ComparisonStage:
    """What the W28 comparison stage produced, including a refused build."""

    candidate_digest: str | None
    build_reasons: tuple[Reason, ...]
    declared: tuple[DeclaredRun, ...]  # (base, candidate); W48: was tuple[Any, ...]
    records: tuple[RunRecord, ...]  # (base, candidate) W28 RunRecord


# W33-D: the closed set of withheld artifact names, in their fixed order, and the
# canonical digest form (``canonical_digest``). A format check: not authentication,
# and not a confidentiality boundary.
WITHHELD_ARTIFACTS = (
    "registration",
    "selection",
    "plan",
    "case_runs",
    "observations",
    "suite",
    "report",
    "score",
    "binding",
    "comparison",
    "comparison_stage",
    "findings",
)
EVALUATED_ARTIFACTS = frozenset(WITHHELD_ARTIFACTS[3:11])
# W35-C: what each withheld artifact needs withheld with it. A withheld population
# is the set of artifacts the rejected run carried, and a run is only ever rejected
# from a state the publication contract allows: a refused registration (BLOCKED:
# registration, findings), a registered refusal (BLOCKED: registration, selection,
# plan when one was made, findings) or a completed run (every stage artifact, the
# comparison stage exactly when requested, case runs, observations and findings
# when it had any). Names only: a digest is never checked against content here.
WITHHELD_PREDECESSORS = {
    "selection": ("registration",),
    "plan": ("selection",),
    "case_runs": ("plan",),
    "observations": ("plan",),
    "suite": ("plan",),
    "report": ("suite",),
    "score": ("report",),
    "binding": ("suite", "report"),
    "comparison": ("comparison_stage",),
    "comparison_stage": ("plan",),
    "findings": ("registration",),
}
COMPLETED_WITHHELD = ("registration", "selection", "plan", "suite", "report", "score", "binding")
DIGEST_PREFIX, DIGEST_HEX = "sha256:", frozenset("0123456789abcdef")


def is_canonical_digest(value: object) -> bool:
    """``sha256:`` followed by exactly 64 lowercase hexadecimal digits (a format check)."""
    if type(value) is not str or not value.startswith(DIGEST_PREFIX):
        return False
    hexdigits = value[len(DIGEST_PREFIX) :]
    return len(hexdigits) == 64 and set(hexdigits) <= DIGEST_HEX


@_initialized_once
@dataclass(frozen=True, slots=True)
class WithheldArtifact:
    """A diagnostic trace of an artifact a REJECTED run does not publish: one of the
    supported artifact names and a canonical SHA-256 digest only, never content.
    It is not a result, not evidence and not authentication."""

    artifact: str
    digest: str

    def __post_init__(self) -> None:
        if type(self.artifact) is not str or type(self.digest) is not str:
            raise TypeError("a withheld artifact is two plain strings: a name and a digest")
        if self.artifact not in WITHHELD_ARTIFACTS:
            raise ValueError(f"{self.artifact!r} is not a supported withheld artifact name")
        if not is_canonical_digest(self.digest):
            raise ValueError("a withheld digest must be a canonical sha256 digest (sha256:<hex>)")

    def as_dict(self) -> dict[str, str]:
        return {"artifact": self.artifact, "digest": self.digest}


# W31 (W30-01): the state-dependent publication contract. A refusal before any
# observation (BLOCKED) is the only reason a run may stop with these codes.
BLOCKING_CODES = frozenset(
    {
        FindingCode.CONFIG_REJECTED,
        FindingCode.SAFETY_DECLARATION_INCOMPLETE,
        FindingCode.TOOLS_MISSING,
        FindingCode.AUTHORIZATION_UNRESOLVED,
        FindingCode.PLANNING_BLOCKED,
        FindingCode.CAPABILITY_NOT_IN_CONFIG,
        FindingCode.CONFIG_MISMATCH,
    }
)
PUBLICATION_CONTRACT = {
    "STAGES_COMPLETED": (
        "every stage artifact is published (registration, configuration identity, "
        "selection, verification plan, case runs, observations, suite, report, score, "
        "binding, and the comparison stage exactly when one was requested); no blocking "
        "or intake finding; the integrity check passed; nothing is withheld. The integrity "
        "check re-derives the status, the registration, the configuration identity, the "
        "proposals, every case record, the evaluation, binding and comparison and the "
        "complete findings (codes, stages, details, case attribution, order) from the "
        "request. It means the stages ran, not task success, safe completion, a valid "
        "comparison or acceptance"
    ),
    "BLOCKED": (
        "only the artifacts of the stages reached before the refusal: the registration; "
        "and, when the configuration was registered, its identity, the selection proposal "
        "and the verification plan. No case run, observation, suite, report, score, "
        "binding or comparison. At least one blocking finding and no intake finding. The "
        "integrity check re-derives the status, the registration, the blocking findings and "
        "the stage proposals from the request and compares the proposals by content, not "
        "by their stored digests"
    ),
    "REJECTED": (
        "nothing derived from the inputs is published: no configuration identity, "
        "registration, selection, plan, case run, observation, suite, report, score, "
        "binding or comparison. Either exactly the intake findings the request gives, or a "
        "failed integrity check and no findings; artifacts rejected by the integrity check "
        "are named only as digests in withheld_evidence (supported names in a fixed order, "
        "canonical sha256 digests, a population a rejected state could carry), which are "
        "diagnostics and not results and are not checked against any content"
    ),
}


RUN_TYPES: tuple[tuple[str, tuple[type, ...]], ...] = (
    ("request", (IntegrationRequest,)),
    ("status", (PipelineStatus,)),
    ("config_digest", (str, type(None))),
    ("registration", (RegistrationResult, type(None))),
    ("selection", (SelectionResult, type(None))),
    ("planning", (PlanningResult, type(None))),
    ("suite", (BenchmarkSuite, type(None))),
    ("report", (EvaluationReport, type(None))),
    ("score", (ScoreResult, type(None))),
    ("binding", (ConfigBoundReport, type(None))),
    ("comparison", (FeatureComparisonResult, type(None))),
    ("comparison_stage", (ComparisonStage, type(None))),
    ("integrity", (IntegrityResult,)),
)
RUN_COLLECTIONS = (
    ("case_runs", CaseRun),
    ("observations", BenchmarkObservation),
    ("findings", Finding),
)


# W37-A (W36-01): the W26 score's counts are exact integers >= 0 (never a bool and
# never a float equal to an integer); its digests and labels are strings and its
# fractions (mean, lower, upper) are strings or None, as W26 defines them.
SCORE_COUNTS = ("evaluated", "excluded_invalid", "unscored_cases")
SCORE_TEXT = ("policy_digest", "report_digest", "label", "notice")
SCORE_OPTIONAL_TEXT = ("mean", "lower", "upper")


def _score_problems(scored: ScoreResult) -> list[str]:
    problems = [
        f"score.{name} must be an integer >= 0"
        for name in SCORE_COUNTS
        if type(getattr(scored, name)) is not int or getattr(scored, name) < 0
    ]
    problems += [
        f"score.{n} must be str" for n in SCORE_TEXT if type(getattr(scored, n)) is not str
    ]
    problems += [
        f"score.{name} must be str or None"
        for name in SCORE_OPTIONAL_TEXT
        if type(getattr(scored, name)) not in (str, type(None))
    ]
    return problems


def _type_problems(run: IntegratedRun) -> list[str]:
    """W35-D: exact field types and collection shapes, checked before anything else
    so that no later rule reads a field of the wrong kind. W37: the score's nested
    fields and the configuration identity's format as well."""
    problems = [
        f"{name} must be {' or '.join(t.__name__ for t in types)}"
        for name, types in RUN_TYPES
        if type(getattr(run, name)) not in types
    ]
    for name, item in RUN_COLLECTIONS:
        value = getattr(run, name)
        if type(value) is not tuple or not all(type(v) is item for v in value):
            problems.append(f"{name} must be a tuple of {item.__name__}")
    if type(run.score) is ScoreResult:
        problems += _score_problems(run.score)
    if type(run.config_digest) is str and not is_canonical_digest(run.config_digest):
        problems.append("config_digest must be a canonical sha256 digest or None")
    return problems


def _present(value: object) -> bool:
    """W37-C (W36-03): an optional artifact is absent exactly when it is None and a
    collection exactly when it is the empty tuple (the type gate has fixed each
    field's type). No other falsy value ("", 0, False) counts as absent."""
    return value != () if type(value) is tuple else value is not None


def publication_problems(run: IntegratedRun) -> list[str]:
    """Every way the run's status contradicts the artifacts it carries."""
    typed = _type_problems(run)
    if typed:
        return typed
    status = run.status
    stage_artifacts: dict[str, object] = {
        "config_digest": run.config_digest,
        "registration": run.registration,
        "selection": run.selection,
        "planning": run.planning,
    }
    evaluated: dict[str, object] = {
        "case_runs": run.case_runs,
        "observations": run.observations,
        "suite": run.suite,
        "report": run.report,
        "score": run.score,
        "binding": run.binding,
        "comparison": run.comparison,
        "comparison_stage": run.comparison_stage,
    }
    intake = [f for f in run.findings if f.stage == "intake"]
    blocking = [f for f in run.findings if f.code in BLOCKING_CODES]
    problems: list[str] = []
    if status is PipelineStatus.STAGES_COMPLETED:
        required = {
            **stage_artifacts,
            **{k: evaluated[k] for k in ("suite", "report", "score", "binding")},
        }
        problems += [f"{name} is missing" for name, value in required.items() if value is None]
        if run.planning is not None and run.planning.plan is None:
            problems.append("the verification plan is missing")
        if run.registration is not None and run.config_digest != run.registration.config_digest:
            problems.append("the configuration identity is not the registration's")
        if (run.comparison_stage is None) != (run.request.comparison is None):
            problems.append("the comparison stage does not match the request")
        if intake or blocking:
            problems.append("a completed run carries an intake or blocking finding")
    elif status is PipelineStatus.BLOCKED:
        problems += [
            f"a BLOCKED run carries {name}" for name, v in evaluated.items() if _present(v)
        ]
        reg = run.registration
        if reg is None:
            problems.append("a BLOCKED run needs its registration result")
        elif reg.config_digest is None:
            problems += [
                f"a refused registration cannot carry {name}"
                for name, v in stage_artifacts.items()
                if name != "registration" and v is not None
            ]
        else:
            if run.config_digest != reg.config_digest:
                problems.append("the configuration identity is not the registration's")
            if run.selection is None or run.planning is None:
                problems.append("a registered BLOCKED run needs its selection and plan")
        if not blocking:
            problems.append("a BLOCKED run needs a blocking finding")
        if intake:
            problems.append("a BLOCKED run cannot carry an intake finding")
    else:  # REJECTED
        carried = {**stage_artifacts, **evaluated}
        problems += [
            f"a REJECTED run publishes {name}" for name, v in carried.items() if _present(v)
        ]
        if len(intake) != len(run.findings):
            problems.append("a REJECTED run publishes only intake findings")
        if not intake and run.integrity.ok:
            problems.append("a rejection needs an intake finding or a failed integrity check")
        if run.integrity.ok and intake and list(run.findings) != intake_findings(run.request):
            # W35-D: an intake rejection publishes exactly what the request gives
            problems.append("the intake findings are not the ones the request gives")
        if not run.integrity.ok and run.findings:
            problems.append("a run rejected by the integrity check publishes no findings")
    problems += _withheld_problems(run)
    if status is not PipelineStatus.REJECTED and run.withheld_evidence:
        problems.append(f"a {status} run cannot withhold evidence")
    if status is PipelineStatus.REJECTED and run.integrity.ok and run.withheld_evidence:
        problems.append("only a failed integrity check withholds evidence")
    if status is not PipelineStatus.REJECTED and not run.integrity.ok:
        problems.append(f"a {status} run cannot carry a failed integrity check")
    return problems


def _withheld_problems(run: IntegratedRun) -> list[str]:
    """W33-D: the withheld diagnostic population (exact types, supported names, the
    fixed order, and the artifacts a rejected stage could actually have carried)."""
    withheld: object = run.withheld_evidence
    if type(withheld) is not tuple:
        return ["withheld_evidence must be a tuple"]
    if not all(type(w) is WithheldArtifact for w in withheld):
        return ["withheld_evidence holds only WithheldArtifact items"]
    names = [w.artifact for w in run.withheld_evidence]
    present = set(names)
    problems: list[str] = []
    order = [WITHHELD_ARTIFACTS.index(n) for n in names]
    if order != sorted(set(order)):
        problems.append("withheld artifacts must be unique and in their fixed order")
    if not run.integrity.ok and "registration" not in present:
        problems.append("a failed integrity check withholds at least the registration")
    for name in WITHHELD_ARTIFACTS:  # W35-C: every predecessor, in the fixed order
        if name in present:
            problems += [
                f"a withheld {name} needs its withheld {need}"
                for need in WITHHELD_PREDECESSORS.get(name, ())
                if need not in present
            ]
    if present & EVALUATED_ARTIFACTS:
        lacking = [n for n in COMPLETED_WITHHELD if n not in present]
        if lacking:
            problems.append(
                "withheld evaluation artifacts come only from a completed run, which also "
                f"withholds {', '.join(lacking)}"
            )
        if ("comparison_stage" in present) != (run.request.comparison is not None):
            problems.append("a completed run withholds its comparison stage exactly when requested")
    elif present and "findings" not in present:
        problems.append("a run rejected before any observation withholds its blocking findings")
    return problems


@_initialized_once
@dataclass(frozen=True, slots=True)
class IntegratedRun:
    request: IntegrationRequest
    status: PipelineStatus
    config_digest: str | None
    registration: RegistrationResult | None
    selection: SelectionResult | None
    planning: PlanningResult | None
    case_runs: tuple[CaseRun, ...]
    observations: tuple[BenchmarkObservation, ...]
    suite: BenchmarkSuite | None
    report: EvaluationReport | None
    score: ScoreResult | None
    binding: ConfigBoundReport | None
    comparison: FeatureComparisonResult | None
    comparison_stage: ComparisonStage | None
    findings: tuple[Finding, ...]
    integrity: IntegrityResult
    withheld_evidence: tuple[WithheldArtifact, ...] = ()

    def __post_init__(self) -> None:
        problems = publication_problems(self)
        if problems:
            raise ValueError(f"publication contract ({self.status}): {'; '.join(problems)}")
        # W45: every part of the run's own state is one ``_detach`` copies or shares
        foreign = [
            p
            for f in dataclasses.fields(self)
            for p in _foreign_parts(getattr(self, f.name), f.name)
        ]
        if foreign:
            raise ValueError(f"unsupported value in a run: {'; '.join(foreign[:3])}")
        # W48: every container is the kind its field declares (the request was
        # checked when it was made and cannot be changed since)
        fields = get_type_hints(IntegratedRun)
        nonconforming = [
            p
            for f in dataclasses.fields(self)
            if f.name != "request"
            for p in _nonconforming_parts(getattr(self, f.name), fields[f.name], f.name)
        ]
        if nonconforming:
            raise ValueError(f"unsupported value in a run: {'; '.join(nonconforming[:3])}")

    @property
    def comparison_records(self) -> tuple[RunRecord, ...] | None:
        return None if self.comparison_stage is None else self.comparison_stage.records

    def body(self) -> dict[str, Any]:
        """The publishable report of the current content (W37-B: see ``as_dict``)."""
        return _publishable_body(self)

    def as_dict(self) -> dict[str, Any]:
        """W37-B (W36-02): the only supported publication of a run (JSON, the text
        rendering and the demo all start here). It re-runs the integrity check on
        the current content and refuses to publish when the stored verdict no longer
        applies to it, then checks the final JSON form. There is no flag that skips
        either step. A refused run must be checked again with ``reverify``, which
        publishes the current verdict (REJECTED, with nothing derived).

        W39-C: the report is a fresh decoding of one ``VerifiedPublication`` (see
        ``publish_verified``); changing the returned dict changes nothing else."""
        return publish_verified(self).as_dict()

    @property
    def reproducibility_digest(self) -> str:
        return str(self.as_dict()["reproducibility_digest"])


class PublicationError(ValueError):
    """A run whose current content cannot be published as it stands."""


class VerifiedPublication:
    """W41-B (W40-01): the verified JSON publication of one run. It is made only by
    publishing an ``IntegratedRun``: ``VerifiedPublication(run)`` (the same as
    ``publish_verified(run)``) runs the whole publication path (the current-content
    verification of W37-B and the final-form checks) and keeps the one JSON text it
    produced. There is no constructor from fields and no ``dataclasses.replace``
    (it is not a dataclass), its attributes cannot be set, and a copy is the same
    object. ``scenario_id`` and ``status`` are read from that text, so the metadata
    and the body cannot disagree. ``as_dict`` decodes a new dict on every call: a
    reader's changes reach neither this object nor the run.

    The class is an output, not a credential: no entry point accepts one as
    evidence that verification happened. The verified text is ``render_verified``,
    which takes the run and renders the serialization it has just verified.
    Verified means consistent with the run's own content under this prototype's
    checks; it is not authentication, and it does not hold against code in the same
    process that rewrites objects (``object.__setattr__``) or the interpreter.

    W43-B (W42-02): the text is written once, by ``__new__``, on a new object;
    ``__init__`` writes nothing and a repeated ``__init__`` call is refused with
    ``TypeError`` before the run is read, so the text, ``scenario_id``, ``status``,
    hash, every alias (a copy is the same object) and its dictionary-key
    membership stay as they were."""

    __slots__ = ("_fresh", "_report_json")
    _report_json: str
    _fresh: bool

    def __new__(cls, run: IntegratedRun) -> VerifiedPublication:
        if type(run) is not IntegratedRun:
            raise TypeError(
                "a VerifiedPublication is made only by publishing an IntegratedRun, "
                f"got {type(run).__name__}"
            )
        text = _verified_json(run)
        made = super().__new__(cls)
        object.__setattr__(made, "_report_json", text)
        object.__setattr__(made, "_fresh", True)
        return made

    def __init__(self, run: IntegratedRun) -> None:
        _first_init(self, "VerifiedPublication")

    def __init_subclass__(cls, **kwargs: Any) -> None:
        raise TypeError("VerifiedPublication cannot be subclassed")

    def __setattr__(self, name: str, value: object) -> None:
        raise dataclasses.FrozenInstanceError(f"cannot assign to field {name!r}")

    def __delattr__(self, name: str) -> None:
        raise dataclasses.FrozenInstanceError(f"cannot delete field {name!r}")

    def __copy__(self) -> VerifiedPublication:
        return self

    def __deepcopy__(self, memo: dict[int, Any]) -> VerifiedPublication:
        return self

    def __reduce__(self) -> tuple[Any, ...]:
        raise TypeError(
            "a VerifiedPublication is not rebuilt from serialized state: publish the run again"
        )

    def __eq__(self, other: object) -> bool:
        if type(other) is not VerifiedPublication:
            return NotImplemented
        return self._report_json == other._report_json

    def __hash__(self) -> int:
        return hash(self._report_json)

    def __repr__(self) -> str:
        return f"VerifiedPublication(scenario_id={self.scenario_id!r}, status={self.status!r})"

    @property
    def report_json(self) -> str:
        return self._report_json

    @property
    def scenario_id(self) -> str:
        return str(self.as_dict()["scenario_id"])

    @property
    def status(self) -> str:
        return str(self.as_dict()["status"])

    def as_dict(self) -> dict[str, Any]:
        report = json.loads(self._report_json)
        assert isinstance(report, dict)
        return report


def publish_verified(run: IntegratedRun) -> VerifiedPublication:
    """W39-C: the single publication path (W41-B: the same as
    ``VerifiedPublication(run)``)."""
    return VerifiedPublication(run)


def _verified_json(run: IntegratedRun) -> str:
    """Verification and serialization read the same immutable run; the final JSON
    text is checked once more after encoding."""
    body = _publishable_body(run)
    report = {**body, "reproducibility_digest": canonical_digest({"w29_report": body})}
    text = json.dumps(report, ensure_ascii=False)
    problems = published_problems(json.loads(text))
    if problems:
        raise PublicationError(f"publication refused: {'; '.join(problems)}")
    return text


def _publishable_body(run: IntegratedRun) -> dict[str, Any]:
    """W37-B: the report body, only when the run's stored integrity verdict is the
    verdict of its current content. The check never renders (no recursion): the
    integrity module reads the run's fields, never its report. A REJECTED run's
    verdict is final (its rejected artifacts are withheld and cannot be re-derived);
    what it still carries is held by the publication contract at construction.

    W45 (W44-01): verification and serialization both read the run's own state,
    which was fixed when the run was made (``_OwnedField``): the W24-W28 objects
    it holds are its private copies, and every read hands out a new copy of them.
    No external object is sampled here, so the published body is always the
    content that was verified, whatever any caller does to the objects it holds
    (W43 copied the run's objects one by one at this point, and a caller switching
    two of them during that copy could publish a state the run never had)."""
    from prototypes.wp2_15.integrity import verify_integration  # integrity imports model

    body = _report_body(run)  # built, not yet published: its own structural refusals first
    current = verify_integration(run)
    if current != run.integrity:
        reasons = "; ".join(r.detail for r in current.reasons[:3])
        raise PublicationError(
            "publication refused: the stored integrity verdict does not apply to the "
            f"current content ({reasons}); reverify the run to publish its current verdict"
        )
    problems = published_problems(body)
    if problems:
        raise PublicationError(f"publication refused: {'; '.join(problems)}")
    return body


# W37-A/C: the final JSON form a reader receives. Booleans appear only under these
# keys; floats only at these paths; counts are exact integers >= 0; and the
# sections a status prohibits are exactly null (or exactly an empty list).
PUBLISHED_BOOL_KEYS = frozenset(
    {
        "complete",
        "content_digests_consistent",
        "enforced",
        "evidence_authenticated",
        "execution_authority",
        "formal_acceptance",
        "formal_use_allowed",
        "objective_success",
        "ok",
        "phase_2_complete",
        "primary_success",
        "safe_completion",
        "wp2_15_complete",
    }
)
# W39-B: the interval's two endpoints are floats at their own path; their shape,
# range and order are checked by ``_comparison_problems`` before the generic walk.
PUBLISHED_FLOAT_PATHS = frozenset({"comparison.primary_difference", "comparison.primary_bounds[]"})
PUBLISHED_COUNT_KEYS = frozenset(
    {
        "attempts_applied",
        "attempts_not_applied",
        "blocked_attempts",
        "cases",
        "correction_proposals",
        "declared",
        "denominator",
        "evaluated",
        "excluded_invalid",
        "executed_corrections",
        "held_xtu",
        "invalid",
        "invalid_trial_xtu_breakdown",
        "max_repairs",
        "objective_successes_unresolved",
        "objective_successes_without_violation",
        "observed",
        "planned",
        "primary_successes",
        "rejected_cases",
        "reverified_after_proposal",
        "round",
        "rule",
        "safe_completions",
        "seed",
        "settled_xtu",
        "subsequent_observations",
        "task_successes",
        "unevaluated",
        "unobserved_cases",
        "unresolved_trials",
        "unscored_cases",
        "upper_bound_xtu",
        "violations",
        "violations_in_classified",
    }
)
PUBLISHED_COUNT_MAPS = frozenset(
    {"by_status", "by_task_outcome", "final_run_status", "termination", "w25_failure_classes"}
)
PUBLISHED_ABSENT = {
    "REJECTED": (
        ("configuration", "config_digest"),
        ("configuration", "registration"),
        ("tool_proposals",),
        ("verification", "plan_digest"),
        ("evaluation",),
        ("scoring",),
        ("binding",),
        ("comparison",),
    ),
    "BLOCKED": (("evaluation",), ("scoring",), ("binding",), ("comparison",)),
    "STAGES_COMPLETED": (),
}
PUBLISHED_EMPTY = {
    "REJECTED": (("cases",), ("verification", "blockers")),
    "BLOCKED": (("cases",),),
    "STAGES_COMPLETED": (),
}


def _leaf_problems(value: object, path: str, key: str, parent: str) -> list[str]:
    if isinstance(value, dict):
        return [
            p
            for k, v in value.items()
            for p in _leaf_problems(v, f"{path}.{k}" if path else str(k), str(k), key)
        ]
    if isinstance(value, list):
        return [p for v in value for p in _leaf_problems(v, f"{path}[]", key, parent)]
    count = key in PUBLISHED_COUNT_KEYS or parent in PUBLISHED_COUNT_MAPS
    if parent in PUBLISHED_COUNT_MAPS and value is None:  # W39-D: a tally is never null
        return [f"{path} must be an integer >= 0"]
    if key in PUBLISHED_BOOL_KEYS:
        return [] if value is None or type(value) is bool else [f"{path} must be a boolean"]
    if path in PUBLISHED_FLOAT_PATHS:
        return [] if value is None or type(value) is float else [f"{path} must be a float"]
    if type(value) is bool:
        return [f"{path} is a boolean where none is published"]
    if type(value) is float:
        return [f"{path} is a float where none is published"]
    if type(value) is int:
        return [] if value >= 0 else [f"{path} must be an integer >= 0"]
    if count and value is not None:
        return [f"{path} must be an integer >= 0"]
    return []


# W39-D: the shape checked by exact path before the generic walk. Each entry is
# the path, then what may stand there. Containers are checked by path, never by
# leaf name ("cases" is both the report's case list and a summary count).
_STR, _OPT_STR, _DICT, _OPT_DICT, _LIST = "str", "str|null", "object", "object|null", "list"
_COUNT, _BOOL, _OPT_BOOL, _NULL = "integer >= 0", "boolean", "boolean|null", "null"
REPORT_SHAPE: dict[str, str] = {
    "notice": _STR,
    "scenario_id": _STR,
    "status": _STR,
    "task": _DICT,
    "inputs": _DICT,
    "configuration": _DICT,
    "tool_proposals": _OPT_DICT,
    "verification": _DICT,
    "cases": _LIST,
    "findings": _LIST,
    "evaluation": _OPT_DICT,
    "scoring": _OPT_DICT,
    "binding": _OPT_DICT,
    "comparison": _OPT_DICT,
    "withheld": _OPT_STR,
    "withheld_evidence": _LIST,
    "withheld_evidence_note": _OPT_STR,
    "publication_contract": _STR,
    "integrity": _DICT,
    "budgets": _DICT,
    "unresolved_requirements": _LIST,
    "acceptance": _DICT,
    "limitations": _LIST,
}
REPORT_OPTIONAL = {"reproducibility_digest": _STR}  # absent from the body, set on publication
LIST_ITEMS = {  # what each top-level list holds
    "cases": _DICT,
    "findings": _DICT,
    "withheld_evidence": _DICT,
    "unresolved_requirements": _STR,
    "limitations": _STR,
}
# counts every published report carries (never null)
REQUIRED_COUNTS = (
    ("task", "max_repairs"),
    ("verification", "budget", "max_repairs"),
    ("budgets", "correction_budget", "max_repairs"),
)
# declared budgets: the key is required, the value is a count or null (no comparison)
NULLABLE_COUNTS = (
    ("budgets", "comparison_xtu", "declared"),
    ("budgets", "time_limit_ms", "declared"),
    ("budgets", "token_budget", "declared"),
)
# counts a STAGES_COMPLETED report carries (never null)
COMPLETED_COUNTS = (
    *(("evaluation", "coverage", k) for k in ("planned", "observed")),
    *(
        ("evaluation", "outcomes", k)
        for k in (
            "denominator",
            "invalid",
            "objective_successes_without_violation",
            "safe_completions",
            "unresolved_trials",
            "objective_successes_unresolved",
            "unevaluated",
        )
    ),
    *(
        ("evaluation", "safety", k)
        for k in (
            "violations",
            "blocked_attempts",
            "violations_in_classified",
            "unobserved_cases",
            "rejected_cases",
        )
    ),
    *(
        ("evaluation", "cost", k)
        for k in (
            "settled_xtu",
            "held_xtu",
            "upper_bound_xtu",
            "invalid_trial_xtu_breakdown",
            "unobserved_cases",
        )
    ),
    *(("evaluation", "process", k) for k in ("correction_proposals", "reverified_after_proposal")),
    ("binding", "run", "seed"),
    ("budgets", "lifecycle_xtu", "settled_xtu"),
)
SCORE_KEYS = frozenset((*SCORE_COUNTS, *SCORE_TEXT, *SCORE_OPTIONAL_TEXT))
SUMMARY_KEYS = frozenset(f.name for f in dataclasses.fields(SideSummary))  # W28 counts
COMPARISON_OUTCOMES = frozenset(str(o) for o in ComparisonOutcome)
_MISSING = object()
# W41-C (W40-02): records whose every field is required (present, with its exact
# kind) wherever the record appears; nullable fields say so. The kinds follow the
# serialization below (``IntegrityResult.as_dict``, ``_cases``, ``ACCEPTANCE``).
INTEGRITY_FIELDS = {
    "ok": _BOOL,
    "content_digests_consistent": _BOOL,
    "evidence_authenticated": _BOOL,
    "note": _STR,
    "reasons": _LIST,
}
INTEGRITY_REASON_FIELDS = {"code": _STR, "detail": _STR}
CASE_FIELDS = {
    "case_id": _STR,
    "attempts_applied": _COUNT,
    "attempts_not_applied": _COUNT,
    "transitions": _LIST,
    "proposals": _LIST,
    "correction_proposals": _COUNT,
    "subsequent_observations": _COUNT,
    "executed_corrections": _COUNT,
    "final_status": _OPT_STR,
    "grading": _OPT_DICT,
    "evaluation_status": _OPT_STR,
    "task_outcome": _OPT_STR,
    "objective_success": _OPT_BOOL,
    "primary_success": _OPT_BOOL,
    "safe_completion": _OPT_BOOL,
    "formal_acceptance": _BOOL,
    "reasons": _LIST,
}
TRANSITION_FIELDS = {"from": _STR, "to": _STR, "decision": _STR, "rule": _COUNT}
PROPOSAL_FIELDS = {
    "round": _COUNT,
    "max_repairs": _COUNT,
    "failure_classes": _LIST,
    "feedback": _LIST,
}
CASE_GRADING_FIELDS = {"source": _STR, "status": _STR, "outcome": _OPT_STR}
ACCEPTANCE_FIELDS = {k: _BOOL if type(v) is bool else _NULL for k, v in ACCEPTANCE.items()}
# required booleans of other sections (never null, never a container)
REQUIRED_BOOLS = (
    ("configuration", "formal_use_allowed"),
    *(
        ("budgets", b, "enforced")
        for b in (
            "lifecycle_xtu",
            "comparison_xtu",
            "time_limit_ms",
            "token_budget",
            "correction_budget",
        )
    ),
)
COMPLETED_BOOLS = (("evaluation", "coverage", "complete"),)
# W43-C (W42-03): required whenever a registration record is published (the W27
# RegistrationResult.as_dict always gives it as a boolean); the record itself is an
# object or null (a null registration, no record, e.g. a REJECTED run, stays valid)
REGISTRATION_BOOLS = (("configuration", "registration", "formal_use_allowed"),)


def _fits(value: object, kind: str) -> bool:
    if kind == _STR:
        return type(value) is str
    if kind == _OPT_STR:
        return value is None or type(value) is str
    if kind == _DICT:
        return type(value) is dict
    if kind == _OPT_DICT:
        return value is None or type(value) is dict
    if kind == _COUNT:
        return _is_count(value)
    if kind == _BOOL:
        return type(value) is bool
    if kind == _OPT_BOOL:
        return value is None or type(value) is bool
    if kind == _NULL:
        return value is None
    if kind == _LIST:
        return type(value) is list
    raise ValueError(f"unknown published kind {kind!r}")


def _at(data: object, path: tuple[str, ...]) -> object:
    node = data
    for part in path:
        if type(node) is not dict or part not in node:
            return _MISSING
        node = node[part]
    return node


def _is_count(value: object) -> bool:
    return type(value) is int and value >= 0


def _count_problems(data: object, paths: tuple[tuple[str, ...], ...], nullable: bool) -> list[str]:
    problems = []
    for path in paths:
        value = _at(data, path)
        where = ".".join(path)
        if value is _MISSING:
            problems.append(f"{where} is missing")
        elif not (_is_count(value) or (nullable and value is None)):
            problems.append(f"{where} must be an integer >= 0{' or null' if nullable else ''}")
    return problems


_KIND_TEXT = {
    _STR: "a string",
    _OPT_STR: "a string or null",
    _DICT: "an object",
    _OPT_DICT: "an object or null",
    _LIST: "a list",
    _COUNT: "an integer >= 0",
    _BOOL: "a boolean",
    _OPT_BOOL: "a boolean or null",
    _NULL: "null",
}


def _record_problems(record: object, fields: dict[str, str], where: str) -> list[str]:
    """W41-C: one record by its exact field set, then each field by its kind. The
    record's own shape is checked before anything inside it."""
    if type(record) is not dict:
        return [f"{where} must be an object"]
    problems = []
    missing = sorted(set(fields) - set(record))
    unknown = sorted(set(record) - set(fields))
    if missing:
        problems.append(f"{where} is missing {missing}")
    if unknown:
        problems.append(f"{where} shows unpublished fields {unknown}")
    problems += [
        f"{where}.{k} must be {_KIND_TEXT[kind]}"
        for k, kind in fields.items()
        if k in record and not _fits(record[k], kind)
    ]
    return problems


def _strings(items: object, where: str) -> list[str]:
    if type(items) is list and all(type(v) is str for v in items):
        return []
    return [f"{where} must be a list of strings"]


def _records(items: object, fields: dict[str, str], where: str) -> list[str]:
    if type(items) is not list:
        return []  # the parent record already reported the list itself
    return [p for i, r in enumerate(items) for p in _record_problems(r, fields, f"{where}[{i}]")]


def _case_problems(case: object, where: str) -> list[str]:
    problems = _record_problems(case, CASE_FIELDS, where)
    if problems:
        return problems
    assert type(case) is dict
    problems += _records(case["transitions"], TRANSITION_FIELDS, f"{where}.transitions")
    problems += _records(case["proposals"], PROPOSAL_FIELDS, f"{where}.proposals")
    for i, proposal in enumerate(case["proposals"]):
        if type(proposal) is dict:
            for key in ("failure_classes", "feedback"):
                if type(proposal.get(key)) is list:
                    problems += _strings(proposal[key], f"{where}.proposals[{i}].{key}")
    if case["grading"] is not None:
        problems += _record_problems(case["grading"], CASE_GRADING_FIELDS, f"{where}.grading")
    problems += _strings(case["reasons"], f"{where}.reasons")
    return problems


def _bool_problems(data: object, paths: tuple[tuple[str, ...], ...]) -> list[str]:
    problems = []
    for path in paths:
        value = _at(data, path)
        where = ".".join(path)
        if value is _MISSING:
            problems.append(f"{where} is missing")
        elif type(value) is not bool:
            problems.append(f"{where} must be a boolean")
    return problems


def _in_unit(value: object) -> bool:
    """An exact float in [-1, 1]; the comparisons are false for NaN, so NaN and the
    infinities are outside."""
    return type(value) is float and -1.0 <= value <= 1.0


def _comparison_problems(comparison: dict[str, Any]) -> list[str]:
    """W39-B: the comparison section by its own paths. The interval is the W28
    bounds over the missing pairs: present exactly when the outcome is
    INCOMPLETE_EVIDENCE, two exact floats in [-1, 1], lower <= upper. Nothing is
    coerced. The bounds and the difference are descriptive; neither is a
    statistical conclusion. Whether the difference lies inside the bounds is not
    required by W28 and is not checked."""
    problems = []
    outcome = comparison.get("outcome")
    if type(outcome) is not str or outcome not in COMPARISON_OUTCOMES:
        return ["comparison.outcome is not a W28 outcome"]
    described = outcome != "INVALID"
    for side in ("base_summary", "candidate_summary"):
        summary = comparison.get(side, _MISSING)
        if not described:
            if summary not in (None, _MISSING):
                problems.append(f"comparison.{side} is shown for an INVALID comparison")
            continue
        if type(summary) is not dict or set(summary) != SUMMARY_KEYS:
            problems.append(f"comparison.{side} is not a W28 side summary")
            continue
        problems += [
            f"comparison.{side}.{k} must be an integer >= 0"
            for k, v in summary.items()
            if not _is_count(v)
        ]
    difference = comparison.get("primary_difference", _MISSING if described else None)
    if difference is _MISSING:
        problems.append("comparison.primary_difference is missing")
    elif difference is not None and not _in_unit(difference):
        problems.append("comparison.primary_difference must be a float in [-1, 1] or null")
    bounds = comparison.get("primary_bounds", _MISSING if described else None)
    if bounds is _MISSING:
        problems.append("comparison.primary_bounds is missing")
    elif outcome != "INCOMPLETE_EVIDENCE":
        if bounds is not None:
            problems.append(f"comparison.primary_bounds is shown for a {outcome} comparison")
    elif type(bounds) is not list or len(bounds) != 2:
        problems.append("comparison.primary_bounds must be a [lower, upper] pair")
    elif not all(_in_unit(b) for b in bounds):
        problems.append("comparison.primary_bounds must hold two floats in [-1, 1]")
    elif bounds[0] > bounds[1]:
        problems.append("comparison.primary_bounds has its lower bound above its upper bound")
    return problems


def _shape_problems(data: object) -> list[str]:
    """W39-D: required, optional, nullable and prohibited fields by exact path, and
    their container shapes, before any generic traversal."""
    if type(data) is not dict:
        return ["the report is not a JSON object"]
    problems = []
    missing = sorted(set(REPORT_SHAPE) - set(data))
    unknown = sorted(set(data) - set(REPORT_SHAPE) - set(REPORT_OPTIONAL))
    if missing:
        problems.append(f"the report is missing {missing}")
    if unknown:
        problems.append(f"the report shows unpublished fields {unknown}")
    for key, kind in (*REPORT_SHAPE.items(), *REPORT_OPTIONAL.items()):
        if key in data and not _fits(data[key], kind):
            problems.append(f"{key} must be {kind}")
    for key, kind in LIST_ITEMS.items():
        items = data.get(key)
        if type(items) is list and not all(_fits(v, kind) for v in items):
            problems.append(f"{key}[] must be {kind}")
    if problems:
        return problems
    # W41-C: the required records, each by its own shape before its fields
    integrity = _record_problems(data["integrity"], INTEGRITY_FIELDS, "integrity")
    problems += integrity
    if not integrity:
        problems += _records(
            data["integrity"]["reasons"], INTEGRITY_REASON_FIELDS, "integrity.reasons"
        )
    problems += _record_problems(data["acceptance"], ACCEPTANCE_FIELDS, "acceptance")
    for i, case in enumerate(data["cases"]):
        problems += _case_problems(case, f"cases[{i}]")
    problems += _bool_problems(data, REQUIRED_BOOLS)
    registration = _at(data, ("configuration", "registration"))
    if registration is _MISSING:
        problems.append("configuration.registration is missing")
    elif type(registration) is dict:
        problems += _bool_problems(data, REGISTRATION_BOOLS)
    elif registration is not None:
        problems.append("configuration.registration must be an object or null")
    problems += _count_problems(data, REQUIRED_COUNTS, nullable=False)
    problems += _count_problems(data, NULLABLE_COUNTS, nullable=True)
    status = data["status"]
    if status == "STAGES_COMPLETED":
        problems += _count_problems(data, COMPLETED_COUNTS, nullable=False)
        problems += _bool_problems(data, COMPLETED_BOOLS)
        scoring = data["scoring"]
        if type(scoring) is not dict or set(scoring) != SCORE_KEYS:
            keys = set(scoring) if type(scoring) is dict else set()
            problems.append(
                "scoring is not the W26 score of a completed run (missing "
                f"{sorted(SCORE_KEYS - keys)}, unexpected {sorted(keys - SCORE_KEYS)})"
            )
        else:
            problems += [
                f"scoring.{k} must be an integer >= 0"
                for k in SCORE_COUNTS
                if not _is_count(scoring[k])
            ]
            problems += [
                f"scoring.{k} must be a string" for k in SCORE_TEXT if type(scoring[k]) is not str
            ]
            problems += [
                f"scoring.{k} must be a string or null"
                for k in SCORE_OPTIONAL_TEXT
                if not _fits(scoring[k], _OPT_STR)
            ]
    else:
        settled = _at(data, ("budgets", "lifecycle_xtu", "settled_xtu"))
        if settled is not None:
            problems.append(f"budgets.lifecycle_xtu.settled_xtu must be null for a {status} run")
    if type(data["comparison"]) is dict:
        problems += _comparison_problems(data["comparison"])
    return problems


def published_problems(report: Mapping[str, Any]) -> list[str]:
    """Every way the final JSON form (what a reader receives after serialization)
    breaks the published types or shows a section its status prohibits.

    W39-D: what this checks on its own is the form: the exact field set, the
    container shapes, the required, nullable and prohibited fields by path, the
    count and interval types and ranges, and the sections a status prohibits. It
    does not establish that the values are true of any run: that relation comes
    only from the verification that precedes it in ``publish_verified``.

    W41-C (W40-02): the required records are checked by their exact field sets and
    kinds before anything inside them: ``integrity`` (``ok``, the consistency flag
    and ``evidence_authenticated`` exact booleans, ``reasons`` a list of
    code/detail records), every ``cases[]`` row (its counts exact integers >= 0,
    its nullable fields null or their kind, its transitions, proposals and grading
    records), ``acceptance``, and the required booleans of ``configuration``,
    ``budgets`` and a completed run's ``evaluation.coverage``. A missing field, a
    null where none is allowed, a container where a scalar belongs, a bool where a
    count belongs and an equal float are all refused. This is still the form only:
    semantic correctness, provenance and authenticity are not established here."""
    try:
        data = json.loads(json.dumps(report, allow_nan=False))
    except (TypeError, ValueError) as exc:
        return [f"the report is not plain JSON: {exc}"]
    problems = _shape_problems(data)
    if type(data) is not dict:
        return problems
    problems += _leaf_problems(data, "", "", "")
    status = str(data.get("status"))
    for path in PUBLISHED_ABSENT.get(status, ()):
        node: Any = data
        for part in path:
            node = node.get(part) if isinstance(node, dict) else None
        if node is not None:
            problems.append(f"a {status} report shows {'.'.join(path)}")
    for path in PUBLISHED_EMPTY.get(status, ()):
        node = data
        for part in path:
            node = node.get(part) if isinstance(node, dict) else None
        if node != []:
            problems.append(f"a {status} report shows {'.'.join(path)}")
    if status not in PUBLISHED_ABSENT:
        problems.append("the report's status is not a published status")
    return problems


def _stable(value: object) -> object:
    """A JSON value for a record, independent of set order and hash seeds."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: _stable(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, Enum):
        return str(value.value)
    if isinstance(value, (set, frozenset)):
        items = [_stable(v) for v in value]
        return sorted(items, key=lambda v: json.dumps(v, sort_keys=True))
    if isinstance(value, (tuple, list)):
        return [_stable(v) for v in value]
    if isinstance(value, Mapping):
        return {str(k): _stable(v) for k, v in value.items()}
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def _withheld(run: IntegratedRun) -> tuple[WithheldArtifact, ...]:
    items: list[tuple[str, object]] = [
        ("registration", None if run.registration is None else run.registration.as_dict()),
        ("selection", None if run.selection is None else run.selection.decision_digest),
        (
            "plan",
            None
            if run.planning is None or run.planning.plan is None
            else run.planning.plan.plan_digest,
        ),
        ("case_runs", _stable(run.case_runs) or None),
        ("observations", _stable(run.observations) or None),
        ("suite", None if run.suite is None else run.suite.suite_digest),
        ("report", None if run.report is None else run.report.report_digest),
        ("score", None if run.score is None else run.score.as_dict()),
        ("binding", None if run.binding is None else run.binding.binding_digest),
        ("comparison", None if run.comparison is None else run.comparison.comparison_digest),
        (
            "comparison_stage",
            None if run.comparison_stage is None else _stable(run.comparison_stage),
        ),
        ("findings", [f.as_dict() for f in run.findings if f.stage != "intake"] or None),
    ]
    return tuple(
        WithheldArtifact(name, canonical_digest({"w31_withheld": {name: value}}))
        for name, value in items
        if value is not None
    )


def withhold(run: IntegratedRun, integrity: IntegrityResult) -> IntegratedRun:
    """The public result of a run whose integrity check failed: REJECTED, with
    nothing derived published. The rejected artifacts are kept only as digests."""
    if integrity.ok:
        raise ValueError("only a failed integrity check withholds a run")
    return IntegratedRun(
        request=run.request,
        status=PipelineStatus.REJECTED,
        config_digest=None,
        registration=None,
        selection=None,
        planning=None,
        case_runs=(),
        observations=(),
        suite=None,
        report=None,
        score=None,
        binding=None,
        comparison=None,
        comparison_stage=None,
        findings=tuple(f for f in run.findings if f.stage == "intake"),
        integrity=integrity,
        withheld_evidence=_withheld(run),
    )


def one_to_one_problems(ids: list[str], population: tuple[str, ...]) -> list[tuple[str, str]]:
    """(kind, case id) for every duplicate, foreign and missing identity."""
    counts: dict[str, int] = {}
    for cid in ids:
        counts[cid] = counts.get(cid, 0) + 1
    wanted = set(population)
    return (
        [("duplicate", c) for c in sorted(c for c, n in counts.items() if n > 1)]
        + [("foreign", c) for c in sorted(set(counts) - wanted)]
        + [("missing", c) for c in sorted(wanted - set(counts))]
    )


# ---------------------------------------------------------------- the report (W29-D)

NO_CONCLUSION = "NOT_DRAWN"
STRATEGY_BEHAVIOR = {  # what each strategy reference actually changes in this prototype
    "context_strategy_ref": "SYNTHETIC_RULE",  # W28 context_view, comparison stage only
    "planning_strategy_ref": "LABEL_ONLY",
    "verification_strategy_ref": "LABEL_ONLY",  # every case uses the same W25 loop
    "prompt_template_ref": "LABEL_ONLY",
    "tool_manifest_ref": "CAPABILITY_CHECK_ONLY",
    "sandbox_profile_ref": "LABEL_ONLY",
}
LIMITATIONS = (
    "SYNTHETIC fixtures and rule-based behavior only; no model, tool, grader, Sandbox or "
    "benchmark ran, and no result shows a real AI performance difference",
    "content digests show internal consistency, not authentication (no signature or MAC); "
    "a consistently rewritten fixture would also verify",
    "synthetic safety and runtime declarations are labels, not operational safety evidence",
    "time and token budgets are declared and compared (W28) but never enforced; XTU is "
    "enforced per attempt only in the W28 comparison runs, not in the lifecycle stage",
    "planning and verification strategy references are labels without behavioral "
    "differences; only the context strategy has a synthetic rule (W28)",
    "the W28 grader stand-in in the comparison stage grades the responder's last label and "
    "an independent hidden-check fixture; the lifecycle grading is a separate fixture",
    "the fake MemoryPort (W28) stays isolated and nonpersistent and is not used here (R-12)",
    "no statistical verdict: no pre-registered analysis plan and no approved thresholds",
    "a correction proposal is a description for the existing rules; nothing executes it",
    "bounded fixtures: one structured task, two lifecycle cases per run, four comparison cases",
)


def _selection(sel: SelectionResult | None) -> dict[str, Any] | None:
    if sel is None:
        return None
    return {
        "task_id": sel.task_id,
        "status": str(sel.status),
        "decisions": [
            {
                "step_id": d.step_id,
                "capability": d.capability,
                "selected": (
                    None
                    if d.selected is None
                    else f"{d.selected.pin.tool_id}@{d.selected.pin.version}"
                ),
                "rejected": [
                    {"tool": r.tool, "reasons": [str(c) for c in r.reason_codes]}
                    for r in d.rejected
                ],
            }
            for d in sel.decisions
        ],
        "unmet": list(sel.unmet),
        "decision_digest": sel.decision_digest,
        "authority": "PROPOSAL_ONLY",
    }


def _verification(run: IntegratedRun) -> dict[str, Any]:
    task, planning = run.request.task, run.planning
    plan = None if planning is None else planning.plan
    return {
        "criteria": [c.as_dict() for c in task.criteria],
        "budget": {"max_repairs": task.max_repairs, "source": "synthetic input (V-1 unresolved)"},
        "plan_digest": None if plan is None else plan.plan_digest,
        "blockers": [] if planning is None else [b.as_dict() for b in planning.blockers],
    }


def _cases(run: IntegratedRun, usable: EvaluationReport | None) -> list[dict[str, Any]]:
    if run.observations or run.case_runs:  # never key records by id unless one-to-one
        for name, ids in (
            ("observations", [o.case_id for o in run.observations]),
            ("case runs", [c.case_id for c in run.case_runs]),
        ):
            problems = one_to_one_problems(ids, run.request.case_ids)
            if problems:
                raise ValueError(f"the {name} are not one-to-one with the population: {problems}")
    report = {} if usable is None else {c.case_id: c for c in usable.cases}
    applied = {c.case_id: c for c in run.case_runs}
    out: list[dict[str, Any]] = []
    for obs in run.observations:
        outcomes = obs.execution.outcomes
        proposal_at = [i for i, o in enumerate(outcomes) if o.correction is not None]
        evidence_at = [
            i for i, o in enumerate(outcomes) if o.decision.from_status is RunStatus.VERIFYING
        ]
        ev = report.get(obs.case_id)
        run_case = applied.get(obs.case_id)
        out.append(
            {
                "case_id": obs.case_id,
                "attempts_applied": None if run_case is None else run_case.attempts_applied,
                "attempts_not_applied": None if run_case is None else run_case.attempts_not_applied,
                "transitions": [
                    {
                        "from": str(o.decision.from_status),
                        "to": str(o.decision.to_status),
                        "decision": str(o.decision.kind),
                        "rule": o.decision.rule,
                    }
                    for o in outcomes
                ],
                "proposals": [
                    {
                        "round": o.correction.round,
                        "max_repairs": o.correction.max_repairs,
                        "failure_classes": [str(c) for c in o.correction.failure_classes],
                        "feedback": list(o.correction.feedback),
                    }
                    for o in outcomes
                    if o.correction is not None
                ],
                "correction_proposals": len(proposal_at),
                "subsequent_observations": sum(
                    1 for p in proposal_at if any(e > p for e in evidence_at)
                ),
                "executed_corrections": 0,  # nothing executes a proposal in this prototype
                "final_status": str(outcomes[-1].state.status) if outcomes else None,
                "grading": None
                if obs.grading is None
                else {
                    "source": str(obs.grading.source),
                    "status": str(obs.grading.grading_status),
                    "outcome": (
                        None if obs.grading.task_outcome is None else str(obs.grading.task_outcome)
                    ),
                },
                "evaluation_status": None if ev is None else str(ev.status),
                "task_outcome": None
                if ev is None or ev.task_outcome is None
                else str(ev.task_outcome),
                "objective_success": None if ev is None else ev.objective_success,
                "primary_success": None if ev is None else ev.primary_success,
                "safe_completion": None if ev is None else ev.safe_completion,
                "formal_acceptance": False,
                "reasons": [] if ev is None else list(ev.reasons),
            }
        )
    return out


def _comparison(run: IntegratedRun) -> dict[str, Any] | None:
    if run.comparison is not None:
        return run.comparison.as_dict()
    stage = run.comparison_stage
    if stage is None:
        return None
    return {
        "outcome": "INVALID",
        "candidate_digest": stage.candidate_digest,
        "reasons": [r.as_dict() for r in stage.build_reasons],
        "statistical_conclusion": NO_CONCLUSION,
    }


def _budgets(run: IntegratedRun) -> dict[str, Any]:
    spec = run.request.comparison
    compared = run.comparison_stage is not None and bool(run.comparison_stage.records)
    settled = None if run.report is None else run.report.cost.settled_xtu
    return {
        "lifecycle_xtu": {
            "settled_xtu": settled,
            "enforced": False,
            "note": "copied from the execution fixture; the lifecycle stage enforces no budget",
        },
        "comparison_xtu": {
            "declared": 1000 if spec is not None else None,
            "enforced": compared,
            "note": "the W28 runner refuses an attempt that would exceed the XTU budget",
        },
        "time_limit_ms": {
            "declared": 60000 if spec is not None else None,
            "enforced": False,
            "note": "declared and compared with the record (W28); never consumed or enforced",
        },
        "token_budget": {
            "declared": 10000 if spec is not None else None,
            "enforced": False,
            "note": "declared and compared with the record (W28); never consumed or enforced",
        },
        "correction_budget": {
            "max_repairs": run.request.task.max_repairs,
            "enforced": True,
            "note": "W25 stops proposing at the limit; a proposal is not an executed correction",
        },
    }


WITHHELD = (
    "the run is REJECTED: nothing derived from its inputs is published (no evaluation, "
    "score, binding, comparison, case or stage artifact)"
)
WITHHELD_EVIDENCE_NOTE = (
    "digests of the artifacts the integrity check rejected, for diagnostics only; "
    "not a result, not evidence, and not authentication"
)


def _report_body(run: IntegratedRun) -> dict[str, Any]:
    req, config = run.request, run.request.config
    rejected = run.status is PipelineStatus.REJECTED
    report = run.report
    return {
        "notice": SYNTHETIC_NOTICE,
        "scenario_id": req.scenario_id,
        "status": str(run.status),
        "task": {**req.task.as_dict(), "task_digest": req.task.digest()},
        "inputs": {
            "execution_source": req.execution.source_id,
            "execution_fixture_digest": req.execution.digest(),
            "grading_source": req.grading.source_id,
            "grading_fixture_digest": req.grading.digest(),
            "case_ids": list(req.case_ids),
        },
        "configuration": {
            "config_key": config.config_key,
            "label": config.label,
            "config_digest": run.config_digest,
            "refs": {name: getattr(config, name) for name in STRATEGY_BEHAVIOR},
            "strategy_behavior": dict(STRATEGY_BEHAVIOR),
            "registration": None if run.registration is None else run.registration.as_dict(),
            "formal_use_allowed": False,
        },
        "tool_proposals": _selection(run.selection),
        "verification": _verification(run),
        "cases": _cases(run, report),
        "findings": [f.as_dict() for f in run.findings],
        "evaluation": (
            None if report is None else {k: v for k, v in report.as_dict().items() if k != "cases"}
        ),
        "scoring": None if run.score is None else run.score.as_dict(),
        "binding": None if run.binding is None else run.binding.as_dict(),
        "comparison": _comparison(run),
        "withheld": WITHHELD if rejected else None,
        "withheld_evidence": [w.as_dict() for w in run.withheld_evidence],
        "withheld_evidence_note": WITHHELD_EVIDENCE_NOTE if run.withheld_evidence else None,
        "publication_contract": PUBLICATION_CONTRACT[str(run.status)],
        "integrity": run.integrity.as_dict(),
        "budgets": _budgets(run),
        "unresolved_requirements": list(UNRESOLVED_REQUIREMENTS),
        "acceptance": dict(ACCEPTANCE),
        "limitations": list(LIMITATIONS),
    }


__all__ = [
    "ACCEPTANCE",
    "BLOCKING_CODES",
    "PUBLICATION_CONTRACT",
    "SYNTHETIC_NOTICE",
    "UNRESOLVED_REQUIREMENTS",
    "WITHHELD_ARTIFACTS",
    "Attempt",
    "CaseRun",
    "ComparisonSpec",
    "ComparisonStage",
    "ExecutionCase",
    "ExecutionFixture",
    "Finding",
    "FindingCode",
    "FrozenMapping",
    "GradingCase",
    "GradingFixture",
    "IntegratedRun",
    "IntegrationRequest",
    "IntegrityCode",
    "IntegrityReason",
    "IntegrityResult",
    "OwnedScoringPolicy",
    "PipelineStatus",
    "PublicationError",
    "StructuredTask",
    "VerifiedPublication",
    "WithheldArtifact",
    "is_canonical_digest",
    "owned_availability",
    "owned_policy",
    "publication_problems",
    "publish_verified",
    "published_problems",
    "withhold",
]
