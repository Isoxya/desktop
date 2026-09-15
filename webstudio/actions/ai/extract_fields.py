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
        "Read the current page, its HTML, a screenshot, or a variable, then "
        "ask an AI model to return the named fields as one dictionary. The "
        "result contains every requested field, with null for missing values, "
        "plus any extra keys the model returns.",
        (
            Param("source", "Read from", ParamType.SELECT,
                  options=EXTRACT_SOURCES, default="page",
                  option_labels={
                      "page": "Current page (visible text)",
                      "html": "Current page (HTML)",
                      "shot": "Screenshot of the page",
                      "variable": "A variable",
                  },
                  help="Content sent to the model. Current page uses visible "
                       "body text; Current page (HTML) uses page source; "
                       "Screenshot captures the page and attaches a PNG; A "
                       "variable reads the named variable instead. Page, "
                       "HTML, and screenshot sources need an open browser.",
                  section="Content"),
            Param("content", "Content Variable", ParamType.VARIABLE,
                  accepts=(str,), required=False,
                  placeholder="page_text",
                  help="Variable that holds the content to read when Read "
                       "from is 'variable'. Required for that source, ignored "
                       "and cleared for other sources; the value is converted "
                       "to text.",
                  section="Content",
                  visible_when=(("source", ("variable",)),)),
            Param("fields", "Fields", ParamType.FIELD_LIST,
                  placeholder="title: the product title\nprice: the price",
                  help="One field per line, either name or name: description. "
                       "The name becomes the dictionary key and the "
                       "description tells the model what to collect; blank "
                       "lines and lines starting with # are ignored, and "
                       "duplicate names are dropped. At least one field is "
                       "required.",
                  section="Fields"),
            Param("provider", "Provider", ParamType.SELECT,
                  options=ai_provider_options, options_from="ai.providers",
                  option_labels=ai_provider_labels,
                  required=False,
                  help="Provider used for this call, overriding AI Settings. "
                       "Leave empty to use the provider in AI Settings; the "
                       "options come from the installed provider manifests "
                       "(Ollama, Google Gemini, and OpenAI-compatible "
                       "services such as Groq, plus user-added OpenAI- or "
                       "Anthropic-compatible services).",
                  section="AI", empty_label="Use AI Settings"),
            Param("model", "Model", ParamType.SELECT,
                  options_from="ai.models", required=False,
                  placeholder="Leave empty to use AI Settings",
                  help="Model name for the selected provider, overriding AI "
                       "Settings. Leave empty to use the model in AI "
                       "Settings; if both are empty, the action fails. The "
                       "list comes from the provider, but a model name can be "
                       "entered directly.",
                  section="AI", empty_label="Use AI Settings"),
            Param("files", "Attachments", ParamType.FILE_LIST,
                  required=False, default=[], section="Attachments",
                  help="Variable names, without @, whose values are "
                       "attachment paths, folders, or literal text. Images "
                       "are sent as images to vision-capable models, text "
                       "files and folders are appended to the prompt, and "
                       "other values are attached as literal text. Leave "
                       "empty to add no extra attachments."),
            save_to("Save fields into variable name", accepts=(dict,),
                     default="ai_fields", section="Output"),
        ),
        catalog_summary="Extract named fields from page content with AI",
        notes="Writes to 'ai_fields' by default. Fields are required; each "
              "line is a field name, optionally followed by ': description' "
              "to guide the model, and blank or duplicate names are ignored. "
              "Page, HTML, and screenshot sources need an open browser and "
              "limit content to 60,000 characters of visible text or 120,000 "
              "of HTML, while a variable source must name an existing "
              "variable. The screenshot is saved to a temporary file and "
              "deleted after the call. The provider or model set here "
              "overrides AI Settings; if neither names a model, the action "
              "fails, and the network call is repeated on retry.",
    )

import os
import shutil
import tempfile

from webstudio.actions.runtime.browser import require_driver
from webstudio.actions.runtime.process import run_interruptibly
from webstudio.actions.runtime.values import resolve_val
from webstudio.variables import FileValue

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
            attachments.append(FileValue.from_path("page.png", shot))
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
        result = run_interruptibly(
            ctx.pw, extract_fields,
            config, fields, content, attachments)
        if getattr(ctx.pw, "stop_requested", False):
            raise RuntimeError("Stopped by user.")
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
