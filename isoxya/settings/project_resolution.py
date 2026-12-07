# -*- coding: utf-8 -*-
"""The page resolution recorded against a project.

Coordinate actions use pixel positions measured against the project's fixed
browser viewport.  The resolution travels with the project so the editor's
fixed viewport, headless runs, and the coordinate overlay all agree.
"""

import re

DEFAULT_PROJECT_WIDTH = 1024
DEFAULT_PROJECT_HEIGHT = 720
DEFAULT_PROJECT_RESOLUTION = "1024x720"

MIN_PROJECT_WIDTH = 240
MIN_PROJECT_HEIGHT = 240
MAX_PROJECT_WIDTH = 7680
MAX_PROJECT_HEIGHT = 7680

PROJECT_RESOLUTION_ERROR = (
    "Project resolution must be WIDTHxHEIGHT in pixels, from "
    f"{MIN_PROJECT_WIDTH} to {MAX_PROJECT_WIDTH} wide and "
    f"{MIN_PROJECT_HEIGHT} to {MAX_PROJECT_HEIGHT} high, such as 1024x720."
)
SUBFLOW_RESOLUTION_ERROR = (
    "Subflow resolution must be WIDTHxHEIGHT in pixels, from "
    f"{MIN_PROJECT_WIDTH} to {MAX_PROJECT_WIDTH} wide and "
    f"{MIN_PROJECT_HEIGHT} to {MAX_PROJECT_HEIGHT} high, such as 1024x720."
)

_RESOLUTION_PATTERN = re.compile(
    r"\s*(\d+)\s*[xX×]\s*(\d+)\s*\Z")


def parse_project_resolution(value):
    """Return ``(width, height)`` for a resolution, or ``None`` if invalid."""
    if not isinstance(value, str):
        return None
    match = _RESOLUTION_PATTERN.fullmatch(value)
    if match is None:
        return None
    width = int(match.group(1))
    height = int(match.group(2))
    if not (MIN_PROJECT_WIDTH <= width <= MAX_PROJECT_WIDTH):
        return None
    if not (MIN_PROJECT_HEIGHT <= height <= MAX_PROJECT_HEIGHT):
        return None
    return width, height


def format_project_resolution(width, height):
    """The canonical command/config spelling of a resolution."""
    return f"{int(width)}x{int(height)}"


def normalize_project_resolution(
        value, default=DEFAULT_PROJECT_RESOLUTION):
    """Return a valid canonical resolution, or ``default``."""
    parsed = parse_project_resolution(value)
    if parsed is None:
        return default
    return format_project_resolution(*parsed)


def project_resolution(config=None):
    """The ``(width, height)`` stored in a project config."""
    if not isinstance(config, dict):
        return DEFAULT_PROJECT_WIDTH, DEFAULT_PROJECT_HEIGHT
    parsed = parse_project_resolution(config.get("project_resolution"))
    return parsed or (DEFAULT_PROJECT_WIDTH, DEFAULT_PROJECT_HEIGHT)


def project_resolution_text(config=None):
    """The canonical config spelling of a project's resolution."""
    return format_project_resolution(*project_resolution(config))


def resolution_label(width, height):
    """The user-facing dimension label, e.g. ``1024 × 720``."""
    return f"{int(width)} × {int(height)}"


def project_resolution_label(config=None):
    """The user-facing label for the project's configured resolution."""
    return resolution_label(*project_resolution(config))


__all__ = [
    "DEFAULT_PROJECT_HEIGHT", "DEFAULT_PROJECT_RESOLUTION",
    "DEFAULT_PROJECT_WIDTH", "MAX_PROJECT_HEIGHT", "MAX_PROJECT_WIDTH",
    "MIN_PROJECT_HEIGHT", "MIN_PROJECT_WIDTH", "PROJECT_RESOLUTION_ERROR",
    "SUBFLOW_RESOLUTION_ERROR", "format_project_resolution",
    "normalize_project_resolution",
    "parse_project_resolution", "project_resolution",
    "project_resolution_label", "project_resolution_text", "resolution_label",
]
