# -*- coding: utf-8 -*-
"""Command-line entry point for the golden evaluation suite.

Usage::

    python -m isoxya.ai.eval run --suite golden --json out.json
    python -m isoxya.ai.eval run --fail-on-regression
    python -m isoxya.ai.eval run --update-baseline
"""

import argparse
import os
import sys

from isoxya.ai.eval.baseline import (
    DEFAULT_BASELINE_PATH, baseline_from_report, compare, load_baseline,
    save_baseline,
)
from isoxya.ai.eval.report import build_report, report_markdown, write_report
from isoxya.ai.eval.runner import run_suite
from isoxya.ai.eval.task import default_suite_dir, load_tasks


def _suite_path(value):
    text = str(value or "golden").strip()
    if os.path.isdir(text):
        return os.path.abspath(text)
    default = default_suite_dir()
    if text in ("golden", os.path.basename(default)):
        return default
    candidate = os.path.join(default, text)
    return candidate if os.path.isdir(candidate) else os.path.abspath(text)


def run_command(args):
    suite_dir = _suite_path(args.suite)
    tasks_path = args.tasks or os.path.join(suite_dir, "tasks.jsonl")
    include_held_out = bool(args.held_out)
    tasks = load_tasks(tasks_path, include_held_out=include_held_out)
    if args.task:
        wanted = set(args.task)
        tasks = [task for task in tasks if task.id in wanted]
        if not tasks:
            print("No matching golden tasks.", file=sys.stderr)
            return 2
    runs = run_suite(tasks, suite_dir=suite_dir)
    report = build_report(runs, suite=os.path.basename(suite_dir))
    if args.json:
        write_report(report, args.json)
    if args.markdown:
        write_report(report, args.markdown)
    print(report_markdown(report), end="")

    baseline_path = args.baseline or DEFAULT_BASELINE_PATH
    current = baseline_from_report(report)
    if args.update_baseline:
        save_baseline(baseline_path, current)
        print(f"Updated baseline: {baseline_path}")
    if args.fail_on_regression:
        comparison = compare(load_baseline(baseline_path), current)
        if not comparison.ok:
            print(
                "Golden regression: " + ", ".join(comparison.regressions),
                file=sys.stderr)
            return 2
        print("No golden regression.")
    failed = [run.id for run in runs if not run.passed]
    if failed:
        print("Failed: " + ", ".join(failed), file=sys.stderr)
        return 1
    return 0


def build_parser():
    parser = argparse.ArgumentParser(
        prog="python -m isoxya.ai.eval",
        description="Run deterministic golden tasks for the AI harness.",
    )
    subparsers = parser.add_subparsers(dest="command")
    run = subparsers.add_parser("run", help="run the golden suite")
    run.add_argument(
        "--suite", default="golden",
        help="suite name under tests/ai/golden, or a directory path")
    run.add_argument("--tasks", default="", help="explicit tasks.jsonl path")
    run.add_argument("--json", default="", help="write the JSON report here")
    run.add_argument(
        "--markdown", default="", help="write the Markdown report here")
    run.add_argument(
        "--baseline", default="", help="baseline JSON path")
    run.add_argument(
        "--fail-on-regression", action="store_true",
        help="exit 2 when a previously passing case fails")
    run.add_argument(
        "--update-baseline", action="store_true",
        help="write the current pass/fail state to the baseline")
    run.add_argument(
        "--held-out", action="store_true",
        help="include held-out tasks (excluded by default)")
    run.add_argument(
        "--task", action="append", default=[],
        help="run only this task id (repeatable)")
    run.set_defaults(handler=run_command)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "handler", None):
        args = parser.parse_args(["run"] + list(argv or []))
    try:
        return args.handler(args)
    except Exception as exc:
        print(f"Golden evaluation failed: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
