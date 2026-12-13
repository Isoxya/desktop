# -*- coding: utf-8 -*-
"""Deterministic golden-task evaluation for the AI harness.

The evaluator is intentionally small and headless.  It uses a scripted model
and an in-memory browser, so a run needs no GTK, display, network, provider
key, or real project window.
"""

from isoxya.ai.eval.fake_browser import FakeBrowser
from isoxya.ai.eval.replay import ReplayModel
from isoxya.ai.eval.runner import TaskRun, run_suite, run_task
from isoxya.ai.eval.task import ExpectedOutcome, GoldenTask, load_tasks

__all__ = [
    "ExpectedOutcome",
    "FakeBrowser",
    "GoldenTask",
    "ReplayModel",
    "TaskRun",
    "load_tasks",
    "run_suite",
    "run_task",
]
