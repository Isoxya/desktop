# -*- coding: utf-8 -*-
"""Page screenshots."""

from webstudio.browser.builtin.common import WebDriverException, WebKit


class BuiltinScreenshotMixin:

    def save_screenshot(self, path):
        def job():
            handle, view = self._resolve_current_main()
            if not hasattr(view, "get_snapshot") or not hasattr(view, "get_snapshot_finish"):
                raise WebDriverException("Screenshots are not supported by this WebKitGTK build.")
            tab_view = getattr(self.window, "browser_tab_view", None)
            page = self._page_for(tab_view, view)
            if tab_view is not None and page is not None and tab_view.get_selected_page() is not page:
                tab_view.set_selected_page(page)
            state = {}

            def _callback(source, result, data=None):
                try:
                    state["value"] = view.get_snapshot_finish(result)
                except Exception as exc:
                    state["error"] = exc

            view.get_snapshot(WebKit.SnapshotRegion.VISIBLE, WebKit.SnapshotOptions.NONE,
                              None, _callback, None)
            self._pump(state, ("value", "error"), 15.0, "screenshot")
            if "error" in state:
                err = state["error"]
                raise WebDriverException("Screenshot failed: %s" % (getattr(err, "message", err),))
            texture = state["value"]
            save = getattr(texture, "save_to_png", None)
            if not callable(save):
                raise WebDriverException("This WebKitGTK build cannot export screenshots to PNG.")
            return bool(save(path))

        return self._submit(job, "screenshot", timeout=20.0)
