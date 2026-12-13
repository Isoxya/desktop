# -*- coding: utf-8 -*-
"""JSON and Markdown reports for golden-task runs."""

import datetime
import json
import os
import subprocess


def _commit():
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=os.getcwd(), stderr=subprocess.DEVNULL, text=True,
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def build_report(runs, suite="golden"):
    """Return a stable report dictionary for a list of ``TaskRun``s."""
    cases = [run.as_dict() for run in runs]
    passed = sum(1 for case in cases if case.get("passed"))
    total = len(cases)
    return {
        "suite": str(suite),
        "generated_at": datetime.datetime.now(
            datetime.timezone.utc).isoformat(timespec="seconds"),
        "commit": _commit(),
        "summary": {
            "total": total,
            "passed": passed,
            "failed": total - passed,
            "success_rate": (
                round(passed / total, 4) if total else 0.0),
            "turns": sum(int(case.get("turns") or 0) for case in cases),
            "tokens": sum(int(case.get("tokens") or 0) for case in cases),
        },
        "cases": cases,
    }


def report_json(report, indent=2):
    return json.dumps(report, ensure_ascii=False, indent=indent, default=str)


def report_markdown(report):
    """Render a compact Markdown summary plus one row per case."""
    summary = report.get("summary") or {}
    lines = [
        f"# Golden suite: {report.get('suite', '')}",
        "",
        f"- Commit: `{report.get('commit') or 'unknown'}`",
        f"- Generated: {report.get('generated_at', '')}",
        f"- Passed: **{summary.get('passed', 0)}/{summary.get('total', 0)}**"
        f" ({summary.get('success_rate', 0.0):.1%})",
        f"- Turns: {summary.get('turns', 0)}",
        f"- Tokens: {summary.get('tokens', 0)}",
        "",
        "| Task | Result | Turns | Failures |",
        "| --- | --- | ---: | --- |",
    ]
    for case in report.get("cases") or []:
        failures = ", ".join(case.get("failures") or []) or ""
        lines.append(
            f"| `{case.get('id', '')}` | "
            f"{'PASS' if case.get('passed') else 'FAIL'} | "
            f"{case.get('turns', 0)} | {failures} |")
    return "\n".join(lines) + "\n"


def write_report(report, path):
    """Write JSON or Markdown based on the file extension."""
    text = (report_markdown(report) if str(path).lower().endswith(".md")
            else report_json(report))
    directory = os.path.dirname(os.path.abspath(str(path)))
    if directory:
        os.makedirs(directory, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return str(path)
