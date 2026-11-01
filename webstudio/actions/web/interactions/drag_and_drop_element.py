# -*- coding: utf-8 -*-
"""The Drag_and_Drop_Element action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, Param, ParamType,
)
from webstudio.actions.constants import (
    DRAG_LOCATOR_STRATEGIES,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Drag_and_Drop_Element", "Browser - Page Interactions",
        "Drag the source element onto the target element with a mouse drag. "
        "Both elements must be present before the drag starts.",
        (
            Param("source_strategy", "Source Selection Method", ParamType.SELECT,
                  options=DRAG_LOCATOR_STRATEGIES, default="XPath",
                  project_default="default_selector",
                  help="How Source Locator Value is read: XPath, CSS Selector, "
                       "Shadow CSS, Shadow Text, ID, Class Name, Name, or Tag "
                       "Name. Shadow strategies search open shadow roots. Link "
                       "text is not offered for drag sources or targets."),
            Param("source_value", "Source Locator Value", ParamType.TEXT,
                  locator=True,
                  placeholder="//div[@id='card']  |  .card  |  @selector",
                  help="Selector text for the source element, or an @variable "
                       "holding it. Do not add xpath= or css=; the method "
                       "already says which kind it is. Match exactly one element."),
            Param("target_strategy", "Target Selection Method", ParamType.SELECT,
                  options=DRAG_LOCATOR_STRATEGIES, default="XPath",
                  project_default="default_selector",
                  help="How Target Locator Value is read: XPath, CSS Selector, "
                       "Shadow CSS, Shadow Text, ID, Class Name, Name, or Tag "
                       "Name. Shadow strategies search open shadow roots. Link "
                       "text is not offered for drag sources or targets."),
            Param("target_value", "Target Locator Value", ParamType.TEXT,
                  locator=True,
                  placeholder="//div[@id='drop-zone']  |  .drop-zone  |  @selector",
                  help="Selector text for the target element, or an @variable "
                       "holding it. Do not add xpath= or css=; the method "
                       "already says which kind it is. Match exactly one element."),
        ),
        catalog_summary="Drag one element onto another",
        notes="Waits up to the project wait timeout for both elements to be "
              "present; hidden elements may still be found but the drag can "
              "fail. It uses a mouse drag, so HTML5 pages that require native "
              "dragstart/dragover data transfer may not respond; use "
              "Execute_JavaScript in that case. Scroll_to_Element first when "
              "either element is off-screen, and verify the result with a wait "
              "or extraction action. No result is stored.",
    )

from webstudio.actions.runtime.browser import (
    EC, ActionChains, WebDriverWait, element_target, require_driver,
)

def run(ctx):
    driver = require_driver(ctx.driver, ctx.name)
    _driver, _by, _sel, source_locator = element_target(
        ctx, strategy_key="source_strategy", value_key="source_value")
    _driver, _by, _sel, target_locator = element_target(
        ctx, strategy_key="target_strategy", value_key="target_value")
    source = WebDriverWait(driver, ctx.timeout).until(
        EC.presence_of_element_located(source_locator))
    target = WebDriverWait(driver, ctx.timeout).until(
        EC.presence_of_element_located(target_locator))
    ActionChains(driver).drag_and_drop(source, target).perform()

ACTION = action(SPEC, run=run)
