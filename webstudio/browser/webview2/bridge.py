# -*- coding: utf-8 -*-
"""GTK-free CDP bridge for recorder and eyedropper page messages.

The existing page scripts post to ``window.webkit.messageHandlers``.  WebView2
does not expose that WebKit object, so a small script shim maps both handlers
onto a CDP binding.  ``Runtime.bindingCalled`` then dispatches the JSON payload
to the same Python callbacks the WebKit user-content manager uses.
"""

import json


BRIDGE_BINDING = "__wsNative"
BRIDGE_SCRIPT = r"""
(function() {
    if (window.__wsNativeBridge) return;
    window.__wsNativeBridge = true;
    function post(handler, payload) {
        try {
            if (typeof window.__wsNative === 'function') {
                window.__wsNative(JSON.stringify({
                    name: String(handler),
                    payload: typeof payload === 'string'
                        ? payload : JSON.stringify(payload)
                }));
                return true;
            }
        } catch (e) {}
        return false;
    }
    try {
        window.webkit = window.webkit || {};
        window.webkit.messageHandlers = window.webkit.messageHandlers || {};
        var names = ['recorderHandler', 'xpathHandler'];
        for (var i = 0; i < names.length; i++) {
            (function(name) {
                if (!window.webkit.messageHandlers[name]) {
                    window.webkit.messageHandlers[name] = {
                        postMessage: function(payload) {
                            return post(name, payload);
                        }
                    };
                }
            })(names[i]);
        }
    } catch (e) {}
    window.__webstudioNativePost = post;
})();
"""


class WebView2ScriptBridge:
    """Install the page shim and dispatch messages from one WebView2 tab."""

    def __init__(self, host):
        self.host = host
        self.handlers = {}
        self.subscriptions = []
        self.installed = False

    def set_handler(self, name, callback):
        self.handlers[str(name)] = callback

    def install(self, cdp):
        if self.installed:
            return
        self.installed = True
        try:
            from webstudio.browser.ui.frame_scripts import (
                FRAME_SCRIPT, NETWORK_IDLE_SCRIPT,
            )
            cdp.call("Page.enable")
            try:
                cdp.call("Runtime.enable")
            except Exception:
                pass
            cdp.call("Runtime.addBinding", {"name": BRIDGE_BINDING})
            self.subscriptions.append(cdp.subscribe(
                "Runtime.bindingCalled", self.on_binding_called))
            for source in (BRIDGE_SCRIPT, FRAME_SCRIPT, NETWORK_IDLE_SCRIPT):
                try:
                    cdp.call("Page.addScriptToEvaluateOnNewDocument",
                             {"source": source})
                except Exception:
                    pass
                try:
                    cdp.call("Runtime.evaluate", {
                        "expression": source,
                        "returnByValue": True,
                    })
                except Exception:
                    pass
        except Exception as exc:
            print("Could not install WebView2 page hooks: %s" % (exc,))

    def close(self):
        self.installed = False
        subscriptions = self.subscriptions
        self.subscriptions = []
        for subscription in subscriptions:
            try:
                subscription.close()
            except Exception:
                pass

    def on_binding_called(self, payload):
        payload = payload or {}
        if str(payload.get("name") or "") != BRIDGE_BINDING:
            return
        try:
            message = json.loads(str(payload.get("payload") or ""))
        except (TypeError, ValueError) as exc:
            print("Ignoring malformed WebView2 bridge message: %s" % (exc,))
            return
        if not isinstance(message, dict):
            return
        handler = self.handlers.get(str(message.get("name") or ""))
        if handler is None:
            return
        try:
            handler(message.get("payload"))
        except Exception as exc:
            print("WebView2 script message handler failed: %s" % (exc,))


__all__ = [
    "BRIDGE_BINDING", "BRIDGE_SCRIPT", "WebView2ScriptBridge",
]
