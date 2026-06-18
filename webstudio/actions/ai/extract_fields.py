# -*- coding: utf-8 -*-
"""The Extract_Fields_with_AI action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, Param, ParamType, save_to,
)
from webstudio.actions.constants import (
    EXTRACT_SOURCES, ai_provider_labels, ai_provider_options,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Extract_Fields_with_AI", "AI",
        "Read a page and pull the fields you name into a dictionary",
        (
            Param("source", "Read from", ParamType.SELECT,
                  options=EXTRACT_SOURCES, default="page",
                  option_labels={
                      "page": "Current page (visible text)",
                      "html": "Current page (HTML)",
                      "shot": "Screenshot of the page",
                      "variable": "A variable",
                  },
                  help="Visible text, page HTML, a screenshot, or a variable.",
                  section="Content"),
            Param("content", "Content Variable", ParamType.VARIABLE,
                  accepts=(str,), required=False,
                  help="Required when Read from is 'variable'.",
                  section="Content",
                  visible_when=(("source", ("variable",)),)),
            Param("fields", "Fields", ParamType.FIELD_LIST,
                  placeholder="title: the product title\nprice: the price",
                  help="One field per line; a colon adds a description.",
                  section="Fields"),
            Param("provider", "Provider", ParamType.SELECT,
                  options=ai_provider_options, options_from="ai.providers",
                  option_labels=ai_provider_labels,
                  required=False, help="Empty uses AI Settings.",
                  section="AI", empty_label="Use AI Settings"),
            Param("model", "Model", ParamType.SELECT,
                  options_from="ai.models", required=False,
                  placeholder="Leave empty to use AI Settings",
                  section="AI", empty_label="Use AI Settings"),
            Param("files", "Attachments", ParamType.FILE_LIST,
                  required=False, default=[], section="Attachments"),
            save_to("Save fields into variable name", accepts=(dict,),
                     default="ai_fields", section="Output"),
        ),
    )

import os
import shutil
import tempfile
import threading

from webstudio.actions.runtime.browser import require_driver
from webstudio.actions.runtime.logging import log_ai, preview
from webstudio.actions.runtime.process import run_interruptibly
from webstudio.actions.runtime.values import resolve_val

SOURCE_PAGE = "page"
SOURCE_HTML = "html"
SOURCE_SCREENSHOT = "shot"
SOURCE_VARIABLE = "variable"

PAGE_TEXT_LIMIT = 60000
PAGE_HTML_LIMIT = 120000


def _page_text(driver):
    text = str(driver.execute_script(
        "return document.body ? document.body.innerText : '';") or "")
    if len(text) > PAGE_TEXT_LIMIT:
        return text[:PAGE_TEXT_LIMIT], True
    return text, False


def _capture_screenshot(driver):
    folder = tempfile.mkdtemp(prefix="webstudio_ai_")
    path = os.path.join(folder, "page.png")
    driver.save_screenshot(path)
    return path


def run(ctx):
    from webstudio.ai.client import extract_fields

    action = ctx.action
    config = dict(getattr(ctx.pw, "ai_config", None) or {})
    provider = str(action.get("provider") or "").strip()
    if provider:
        config["provider"] = provider
    model = str(action.get("model") or "").strip()
    if model:
        config["model"] = model

    fields = action.get("fields") or []
    if not fields:
        raise RuntimeError("This action has no fields to extract.")

    source = str(action.get("source") or SOURCE_PAGE).strip() or SOURCE_PAGE
    content = ""
    attachments = []
    temp_folder = None
    cut = False

    for name in (action.get("files") or []):
        attachments.append(
            resolve_val(str(name), ctx.runtime_vars, ctx.pw))

    try:
        if source == SOURCE_VARIABLE:
            var_name = str(action.get("content") or "").strip().lstrip("@")
            if not var_name:
                raise RuntimeError(
                    "No content variable is selected for this action.")
            if var_name not in ctx.runtime_vars:
                raise RuntimeError(
                    f"The variable '@{var_name}' does not exist.")
            content = str(resolve_val(
                f"@{var_name}", ctx.runtime_vars, ctx.pw) or "")
        elif source == SOURCE_SCREENSHOT:
            driver = require_driver(ctx.driver, "Extract_Fields_with_AI")
            shot = _capture_screenshot(driver)
            temp_folder = os.path.dirname(shot)
            attachments.append(shot)
            content = "The attached screenshot shows the page."
        elif source == SOURCE_HTML:
            driver = require_driver(ctx.driver, "Extract_Fields_with_AI")
            content = str(driver.page_source or "")
            if len(content) > PAGE_HTML_LIMIT:
                content = content[:PAGE_HTML_LIMIT]
                cut = True
        else:
            driver = require_driver(ctx.driver, "Extract_Fields_with_AI")
            content, cut = _page_text(driver)

        content = content.strip()
        if not content and not attachments:
            raise RuntimeError(
                "There is no content to read. Open a page first, or pick a "
                "variable that holds the content.")

        destination = ctx.dest("save_to", "ai_fields")
        log_ai(
            ctx.pw,
            f"Extract Fields -> {config.get('provider')}/{config.get('model')}"
            f" - {len(fields)} field(s) - source: {source}")
        if cut:
            log_ai(
                ctx.pw,
                "The content was cut before it was sent to the model.")
        cancelled = threading.Event()

        def on_answer(answer):
            if (cancelled.is_set()
                    or getattr(ctx.pw, "stop_requested", False)):
                return
            log_ai(ctx.pw, f"Answer: {preview(answer, 1000)}")

        try:
            result = run_interruptibly(
                ctx.pw, extract_fields,
                config, fields, content, attachments, on_answer=on_answer)
        except BaseException:
            cancelled.set()
            raise
        if getattr(ctx.pw, "stop_requested", False):
            cancelled.set()
            raise RuntimeError("Stopped by user.")
        for key, value in result.items():
            log_ai(ctx.pw, f"  {key} = {preview(value, 120)}")
        log_ai(ctx.pw, f"Saved to @{destination}")
        ctx.runtime_vars[destination] = result
        return destination
    finally:
        if temp_folder:
            shutil.rmtree(temp_folder, ignore_errors=True)



def on_create(action, parent_window=None):
    config = getattr(parent_window, "ai_config", None) or {}
    action["provider"] = str(config.get("provider") or "ollama")
    action["model"] = str(config.get("model") or "")
    action["save_to"] = "ai_fields"
    action["source"] = "page"
    action["content"] = ""
    action["files"] = []
    action["fields"] = []


def normalize(action):
    if action.get("source") != "variable":
        action["content"] = ""
    return action


def validate(action, wanted, variables, subflows=None):
    if wanted is not None and not wanted & {"source", "content"}:
        return []
    if action.get("source") == "variable" \
            and not str(action.get("content") or "").strip():
        return ['"Content Variable" is required when reading from a variable.']
    return []


ACTION = action(
    SPEC, run=run, on_create=on_create, normalize=normalize,
    validate=validate,
)
