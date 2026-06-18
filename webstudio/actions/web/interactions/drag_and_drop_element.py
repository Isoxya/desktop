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
        "Drag source element onto target element",
        (
            Param("source_strategy", "Source Selection Method", ParamType.SELECT,
                  options=DRAG_LOCATOR_STRATEGIES, default="XPath",
                  project_default="default_selector"),
            Param("source_value", "Source Locator Value", ParamType.TEXT),
            Param("target_strategy", "Target Selection Method", ParamType.SELECT,
                  options=DRAG_LOCATOR_STRATEGIES, default="XPath",
                  project_default="default_selector"),
            Param("target_value", "Target Locator Value", ParamType.TEXT),
        ),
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
    if getattr(driver, "IS_BUILTIN", False):
        driver.drag_and_drop(source, target)
    else:
        ActionChains(driver).drag_and_drop(source, target).perform()

ACTION = action(SPEC, run=run)
