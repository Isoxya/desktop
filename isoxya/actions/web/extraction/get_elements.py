# -*- coding: utf-8 -*-
"""The Get_Elements action: collect reusable locators or records."""

from isoxya.actions.registry import action
from isoxya.actions.runtime.browser import (
    TimeoutException, element_target, wait_for_all,
)
from isoxya.actions.spec import (
    ActionSpec, LOCATOR, Param, ParamType, save_to,
)
from isoxya.actions.runtime.element_locators import describe_elements
from isoxya.utils.text import truthy

OUTPUT_LOCATORS = "Locators"
OUTPUT_RECORDS = "Records"
OUTPUT_FORMATS = (OUTPUT_LOCATORS, OUTPUT_RECORDS)

LOCATOR_CSS = "CSS Selector"
LOCATOR_XPATH = "XPath"
LOCATOR_FORMATS = (LOCATOR_CSS, LOCATOR_XPATH)

MAX_ELEMENTS = 10000

SPEC = ActionSpec(
    "Get_Elements", "Browser - Extraction & Waits",
    "Find every element matching one locator and save reusable locator "
    "strings or records for later actions. Waits for at least one match "
    "unless Allow Empty Result is on.",
    (*LOCATOR,
     Param(
         "output_format", "Output Format", ParamType.SELECT,
         options=OUTPUT_FORMATS, default=OUTPUT_LOCATORS,
         help="Locators saves one CSS selector or XPath string per match. "
              "Records also saves tag, text, and selected attributes."),
     Param(
         "output_locator", "Generated Locator Format", ParamType.SELECT,
         options=LOCATOR_FORMATS, default=LOCATOR_CSS,
         help="The format of each generated locator. Records always include "
              "the XPath as a separate field as well."),
     Param(
         "limit", "Maximum Matches", ParamType.INTEGER,
         required=False, default=0,
         placeholder="0",
         help="Maximum number of matches to save; 0 saves all matches up to "
              "the safety cap of 10000."),
     Param(
         "attributes", "Record Attributes", ParamType.TEXT,
         required=False, default="",
         placeholder="data-id, href",
         help="Comma-separated attribute names copied into each Records item. "
              "Ignored when Output Format is Locators. An @variable may hold "
              "the comma-separated names."),
     Param(
         "allow_empty", "Allow Empty Result", ParamType.BOOLEAN,
         required=False, default=False,
         help="When off, wait for at least one match and fail if none appear. "
              "When on, save an empty list immediately if nothing matches."),
     save_to("Save elements into variable name", accepts=(list,),
             default="elements")),
    catalog_summary="Find all matches and save reusable locators",
    notes="Uses the current frame only; run Switch_to_Frame first for a "
          "frame, consistent with the other browser actions. Locators are "
          "generated from unique IDs and nth-of-type paths so later actions "
          "can re-resolve them. Records contain index, locator, xpath, tag, "
          "text, and the selected attributes. Results are capped at 10000. "
          "Elements inside an open shadow root cannot be given a reusable "
          "page locator; target the shadow host or a page-level locator "
          "instead. The default variable is elements and an existing variable "
          "is replaced.",
)


def _attribute_names(ctx):
    raw = ctx.res(ctx.action.get("attributes", ""))
    if isinstance(raw, (list, tuple)):
        pieces = raw
    else:
        pieces = str(raw or "").split(",")
    names = []
    for piece in pieces:
        name = str(piece or "").strip()
        if name and name not in names:
            names.append(name)
    return names


def _choice(ctx, key, default, allowed, label):
    value = str(ctx.res(ctx.action.get(key, default)) or "").strip()
    if value not in allowed:
        raise ValueError(
            f"{label} must be one of {', '.join(allowed)}; got '{value}'.")
    return value


def run(ctx):
    destination = ctx.dest("save_to", "elements")
    output_format = _choice(
        ctx, "output_format", OUTPUT_LOCATORS, OUTPUT_FORMATS,
        "Output Format")
    locator_format = _choice(
        ctx, "output_locator", LOCATOR_CSS, LOCATOR_FORMATS,
        "Generated Locator Format")
    allow_empty = truthy(ctx.res(ctx.action.get("allow_empty", False)))
    limit = ctx.to_int(ctx.res(ctx.action.get("limit", 0)) or 0)
    if limit < 0:
        raise ValueError("Maximum Matches must be 0 or more.")
    driver, strategy, selector, _locator = element_target(ctx)
    matches = wait_for_all(ctx, timeout=0 if allow_empty else None)
    if not matches:
        if not allow_empty:
            raise TimeoutException(
                f"No elements matched {strategy} '{selector}' within "
                f"{ctx.timeout:g} seconds. Set Allow Empty Result to save an "
                "empty list, or check the locator and frame.")
        ctx.runtime_vars[destination] = []
        ctx.notify()
        return
    wanted = min(limit or MAX_ELEMENTS, MAX_ELEMENTS)
    matches = matches[:wanted]
    attributes = (_attribute_names(ctx)
                  if output_format == OUTPUT_RECORDS else [])
    described = describe_elements(driver, matches, attributes)
    key = "xpath" if locator_format == LOCATOR_XPATH else "css"
    if output_format == OUTPUT_RECORDS:
        output = [{
            "index": item["index"],
            "locator": item[key],
            "xpath": item["xpath"],
            "tag": item["tag"],
            "text": item["text"],
            "attributes": item["attributes"],
        } for item in described]
    else:
        output = [item[key] for item in described]
    ctx.runtime_vars[destination] = output
    ctx.notify()


ACTION = action(SPEC, run=run)
