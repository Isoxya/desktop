# -*- coding: utf-8 -*-
"""The Run_Python_Code action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, Param, ParamType,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Run_Python_Code", "Scripting & Automation",
        "Execute custom inline Python code with access to workflow variables",
        (
            Param("code", "Python Code", ParamType.CODE,
                  placeholder="variables['total'] = 1 + 2",
                  help="Read and write workflow variables through the "
                       "`variables` dictionary. Full Python builtins are "
                       "available.",
                  danger=True),
        ),
        danger=True,
        notes="Runs arbitrary code in the app's process.",
    )

import datetime
import glob
import hashlib
import json
import os
import pathlib
import random
import re
import shutil
import sys
import time

def run(ctx):
    code = ctx.action.get("code", "")
    ctx.log(f"[VERBOSE] Running Python Code Snippet:\n{code}")
    scope = {
        "__builtins__": __builtins__, "variables": ctx.runtime_vars,
        "driver": ctx.driver, "os": os, "sys": sys, "re": re, "json": json,
        "time": time, "datetime": datetime, "random": random,
        "hashlib": hashlib, "pathlib": pathlib, "glob": glob,
        "shutil": shutil,
    }
    exec(code, scope)
    ctx.notify()

ACTION = action(SPEC, run=run)
