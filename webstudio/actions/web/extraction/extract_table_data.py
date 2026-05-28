# -*- coding: utf-8 -*-
"""The Extract_Table_Data action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, LOCATOR, save_to,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Extract_Table_Data", "Browser - Data Extraction & Waits",
        "Scrape tabular data structures",
        (*LOCATOR, save_to("Save table rows into variable name",
                            accepts=(list,), default="table_data")),
    )

from webstudio.actions.runtime.browser import By, EC, wait_for

def run(ctx):
    destination = ctx.dest("save_to", "table_data")
    table = wait_for(ctx, EC.presence_of_element_located)
    rows = []
    for row in table.find_elements(By.XPATH, ".//tr"):
        rows.append([
            cell.text.strip()
            for cell in row.find_elements(By.XPATH, "./th|./td")
        ])
    ctx.runtime_vars[destination] = rows
    ctx.notify()
    ctx.log(
        f"[VERBOSE] Extracted {len(rows)} table rows into @{destination}")

ACTION = action(SPEC, run=run)
