"""W29-D: the deterministic human-readable report (PROTOTYPE).

Renders the structured report (``IntegratedRun.as_dict()``) as plain text. It
adds nothing: every line comes from the structured report, in a fixed order.

W41-B (W40-01): two entry points, kept apart.

- ``render_verified(run)`` is the verified text publication. It takes only an
  ``IntegratedRun``, publishes it through the authoritative path (W37-B current-
  content verification, the final-form checks) and renders exactly the JSON text
  that this call verified. No object is accepted as evidence that verification
  happened elsewhere: not a ``VerifiedPublication``, not a dict, whatever its
  class name, stored verdict or digest.
- ``render_text(report)`` is raw formatting of a dict a caller holds. It refuses a
  dict whose form is not a published report (``published_problems``) but cannot
  know where the values came from: its output is a formatting of that dict, not a
  verified result, and a well-formed fabricated dict is formatted as it stands.
"""

from __future__ import annotations

from typing import Any

from prototypes.wp2_15.model import (
    IntegratedRun,
    PublicationError,
    publish_verified,
    published_problems,
)


def _yn(value: object) -> str:
    return "n/a" if value is None else str(value)


def _section(title: str, lines: list[str]) -> list[str]:
    return ["", f"## {title}", *[f"  {line}" for line in lines]]


def render_verified(run: IntegratedRun) -> str:
    """The verified text publication of a run (W41-B): publish, then render the
    serialization this call produced."""
    if type(run) is not IntegratedRun:
        raise TypeError(
            "render_verified takes an IntegratedRun (it publishes and verifies the run "
            f"itself), got {type(run).__name__}"
        )
    return _format(publish_verified(run).as_dict())


def render_text(report: dict[str, Any]) -> str:
    """Raw formatting of a report dict: not a verified result (see the module note)."""
    problems = published_problems(report)
    if problems:
        raise PublicationError(f"not a published report: {'; '.join(problems[:3])}")
    return _format(report)


def _format(report: dict[str, Any]) -> str:
    out: list[str] = [report["notice"], "", f"Scenario: {report['scenario_id']}"]
    out.append(f"Status: {report['status']} (stages only; nothing is accepted)")
    absent = "none"
    if report.get("withheld"):
        out.append(f"Withheld: {report['withheld']}")
        absent = "withheld"

    task = report["task"]
    out += _section(
        "Task",
        [
            task["description"],
            f"ref {task['task_ref']}; steps "
            + ", ".join(f"{s['step_id']}:{s['capability']}" for s in task["input"]["steps"]),
            f"task digest {task['task_digest']}",
        ],
    )
    config = report["configuration"]
    out += _section(
        "Configuration",
        [
            f"{config['config_key']} ({config['label']})",
            f"digest {_yn(config['config_digest'])}; formal use allowed: "
            f"{config['formal_use_allowed']}",
            *[
                f"{name} = {config['refs'][name]} [{behavior}]"
                for name, behavior in config["strategy_behavior"].items()
            ],
        ],
    )
    tools = report["tool_proposals"]
    out += _section(
        "Tool proposals",
        [absent if absent == "withheld" else "none (stopped before selection)"]
        if tools is None
        else [
            f"{tools['status']} ({tools['authority']}); digest {tools['decision_digest']}",
            *[
                f"{d['step_id']} {d['capability']} -> {_yn(d['selected'])}"
                for d in tools["decisions"]
            ],
        ],
    )
    ver = report["verification"]
    out += _section(
        "Verification",
        [
            *[f"{c['criterion_id']} {c['kind']}: {c['target']}" for c in ver["criteria"]],
            f"max repairs {ver['budget']['max_repairs']}; plan {_yn(ver['plan_digest'])}",
            *[f"blocker {b['code']}: {b['detail']}" for b in ver["blockers"]],
        ],
    )
    case_lines: list[str] = []
    for case in report["cases"]:
        path = (
            " -> ".join([case["transitions"][0]["from"], *[t["to"] for t in case["transitions"]]])
            if case["transitions"]
            else "-"
        )
        case_lines += [
            f"{case['case_id']}: {path}",
            f"  attempts applied {case['attempts_applied']}, not applied "
            f"{case['attempts_not_applied']}; proposals {case['correction_proposals']}, "
            f"subsequent observations {case['subsequent_observations']}, executed corrections "
            f"{case['executed_corrections']}",
            f"  grading {_yn(case['grading'] and case['grading']['outcome'])}; evaluation "
            f"{_yn(case['evaluation_status'])} {_yn(case['task_outcome'])}; objective success "
            f"{_yn(case['objective_success'])}; safe completion {_yn(case['safe_completion'])}; "
            f"formal acceptance {case['formal_acceptance']}",
        ]
    out += _section(
        "Cases",
        case_lines or [absent if absent == "withheld" else "none (no observation was accepted)"],
    )
    out += _section(
        "Findings",
        [
            f"{f['code']} [{f['stage']}{'/' + f['case_id'] if f['case_id'] else ''}] {f['detail']}"
            for f in report["findings"]
        ]
        or ["none"],
    )
    ev = report["evaluation"]
    out += _section(
        "Evaluation",
        [absent]
        if ev is None
        else [
            f"denominator {ev['outcomes']['denominator']}, unevaluated "
            f"{ev['outcomes']['unevaluated']}, objective successes without violation "
            f"{ev['outcomes']['objective_successes_without_violation']}, safe completions "
            f"{ev['outcomes']['safe_completions']}",
            f"headline {_yn(ev['outcomes']['headline_rate'])} (bounds "
            f"{_yn(ev['outcomes']['headline_lower'])}..{_yn(ev['outcomes']['headline_upper'])})",
            f"report {ev['report_digest']}",
        ],
    )
    sc = report["scoring"]
    out += _section(
        "Scoring",
        [absent]
        if sc is None
        else [
            f"{sc['label']}",
            f"mean {_yn(sc['mean'])} (bounds {_yn(sc['lower'])}..{_yn(sc['upper'])})",
        ],
    )
    cmp_ = report["comparison"]
    out += _section(
        "Comparison",
        ["withheld" if absent == "withheld" else "not run"]
        if cmp_ is None
        else [
            f"{cmp_['outcome']}; statistical conclusion {cmp_['statistical_conclusion']}",
            f"difference {_yn(cmp_.get('primary_difference'))}; bounds "
            f"{_yn(cmp_.get('primary_bounds'))}",
            *[f"{r['code']}: {r['detail']}" for r in cmp_["reasons"]],
        ],
    )
    integ = report["integrity"]
    out += _section(
        "Integrity",
        [
            f"consistent {integ['content_digests_consistent']}; authenticated "
            f"{integ['evidence_authenticated']}",
            integ["note"],
            *[f"{r['code']}: {r['detail']}" for r in integ["reasons"]],
        ],
    )
    if report["withheld_evidence"]:
        out += _section(
            "Withheld evidence (diagnostics only; not results)",
            [
                report["withheld_evidence_note"],
                *[f"{w['artifact']}: {w['digest']}" for w in report["withheld_evidence"]],
            ],
        )
    out += _section("Publication contract", [report["publication_contract"]])
    out += _section(
        "Budgets",
        [
            f"{name}: enforced {b['enforced']} - {b['note']}"
            for name, b in report["budgets"].items()
        ],
    )
    out += _section("Unresolved requirements", list(report["unresolved_requirements"]))
    out += _section("Acceptance", [f"{k}: {v}" for k, v in report["acceptance"].items()])
    out += _section("Limitations", list(report["limitations"]))
    out += ["", f"Reproducibility digest: {report['reproducibility_digest']}"]
    return "\n".join(out) + "\n"
