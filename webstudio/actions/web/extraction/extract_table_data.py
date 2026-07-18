# -*- coding: utf-8 -*-
"""The Extract_Table_Data action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, LOCATOR, save_to,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Extract_Table_Data", "Browser - Extraction & Waits",
        "Read an HTML table into a list of rows, with each row a list of cell "
        "text. Waits for the table element to be present before reading.",
        (*LOCATOR, save_to("Save table rows into variable name",
                            accepts=(list,), default="table_data")),
        catalog_summary="Extract an HTML table into rows",
        notes="Point the locator at the <table> element or its container; "
              "every descendant <tr> becomes a row and each <th> or <td> "
              "becomes a cell. Cell text is stripped, and a header row is "
              "included as the first row with no special handling. The result "
              "is a list of lists of strings in table_data. The wait covers "
              "presence only, so wait for dynamic rows with another action first.",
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

ACTION = action(SPEC, run=run)
