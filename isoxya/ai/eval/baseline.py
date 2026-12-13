# -*- coding: utf-8 -*-
"""Checked-in golden baselines and regression comparison.

The baseline is deliberately tiny: it records each case's pass/fail state and
scorer details.  Timings and token counts stay in the run report, not the
baseline, so a checked-in artifact is stable across machines.
"""

import json
import os
from dataclasses import dataclass, field


DEFAULT_BASELINE_PATH = os.path.normpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "..", "..", "..", "tests", "ai", "golden", "baseline.json",
))


def baseline_from_report(report):
    cases = {}
    for case in report.get("cases") or []:
        cases[str(case.get("id") or "")] = {
            "passed": bool(case.get("passed")),
            "scores": {
                name: bool((score or {}).get("passed"))
                for name, score in (case.get("scores") or {}).items()
            },
        }
    return {
        "suite": str(report.get("suite") or "golden"),
        "cases": cases,
    }


def load_baseline(path=None):
    path = path or DEFAULT_BASELINE_PATH
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return {"suite": "golden", "cases": {}}
    if not isinstance(data, dict):
        return {"suite": "golden", "cases": {}}
    cases = data.get("cases")
    return {
        "suite": str(data.get("suite") or "golden"),
        "cases": cases if isinstance(cases, dict) else {},
    }


def save_baseline(path, baseline):
    directory = os.path.dirname(os.path.abspath(str(path)))
    if directory:
        os.makedirs(directory, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(baseline, handle, ensure_ascii=False, indent=2,
                  sort_keys=True)
        handle.write("\n")
    return str(path)


@dataclass
class BaselineComparison:
    """The regressions and improvements between two baseline snapshots."""

    regressions: list = field(default_factory=list)
    improvements: list = field(default_factory=list)
    new_cases: list = field(default_factory=list)
    missing_cases: list = field(default_factory=list)

    @property
    def ok(self):
        return not self.regressions

    def as_dict(self):
        return {
            "ok": self.ok,
            "regressions": list(self.regressions),
            "improvements": list(self.improvements),
            "new_cases": list(self.new_cases),
            "missing_cases": list(self.missing_cases),
        }


def compare(baseline, current):
    """Compare stored pass/fail states, case by case."""
    before = (baseline or {}).get("cases") or {}
    after = (current or {}).get("cases") or {}
    comparison = BaselineComparison()
    for case_id, old in before.items():
        if case_id not in after:
            comparison.missing_cases.append(case_id)
            continue
        was_passing = bool((old or {}).get("passed"))
        is_passing = bool((after.get(case_id) or {}).get("passed"))
        if was_passing and not is_passing:
            comparison.regressions.append(case_id)
        elif not was_passing and is_passing:
            comparison.improvements.append(case_id)
    for case_id in after:
        if case_id not in before:
            comparison.new_cases.append(case_id)
    comparison.regressions.sort()
    comparison.improvements.sort()
    comparison.new_cases.sort()
    comparison.missing_cases.sort()
    return comparison
