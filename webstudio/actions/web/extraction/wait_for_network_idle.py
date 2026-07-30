# -*- coding: utf-8 -*-
"""The Wait_for_Network_Idle action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, Param, ParamType,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Wait_for_Network_Idle", "Browser - Extraction & Waits",
        "Wait until the page has finished loading and its tracked fetch/XHR "
        "requests have been quiet for the given time.",
        (
            Param("timeout", "Timeout (seconds)", ParamType.NUMBER,
                  required=False, default="10", placeholder="10",
                  help="Seconds to wait for the page and tracked requests to "
                       "settle. This value is used instead of the project "
                       "wait timeout."),
            Param("idle_time", "Idle Time (seconds)", ParamType.NUMBER,
                  required=False, default="0.5", placeholder="0.5",
                  help="How long fetch/XHR activity must stay quiet before the "
                       "wait succeeds."),
        ),
        catalog_summary="Wait for the network to become idle",
        notes="Tracks fetch and XMLHttpRequest calls started by page "
              "JavaScript, together with document.readyState and WebKit's "
              "loading state. This is best effort: WebSocket, EventSource, "
              "beacon, service-worker and traffic outside page JavaScript are "
              "not observed. A page that keeps polling may never become idle.",
    )

from webstudio.actions.runtime.browser import (
    require_driver, wait_for_network_idle,
)


def run(ctx):
    driver = require_driver(ctx.driver, ctx.name)
    timeout = float(ctx.res(ctx.action.get("timeout", ctx.timeout)))
    idle_time = float(ctx.res(ctx.action.get("idle_time", 0.5)))
    wait_for_network_idle(driver, timeout, idle_time)


ACTION = action(SPEC, run=run)
