# -*- coding: utf-8 -*-
"""Page and element screenshots."""

from webstudio.browser.builtin.common import (
    UnsupportedFeatureException, WebDriverException, WebKit,
)


class BuiltinScreenshotMixin:

    def _snapshot_texture(self, view, region, label):
        if not hasattr(view, "get_snapshot") \
                or not hasattr(view, "get_snapshot_finish"):
            raise UnsupportedFeatureException(
                "Screenshots are not supported by this WebKitGTK build.")
        tab_view = getattr(self.window, "browser_tab_view", None)
        page = self._page_for(tab_view, view)
        if tab_view is not None and page is not None \
                and tab_view.get_selected_page() is not page:
            tab_view.set_selected_page(page)
        state = {}

        def _callback(source, result, data=None):
            try:
                state["value"] = view.get_snapshot_finish(result)
            except Exception as exc:
                state["error"] = exc

        view.get_snapshot(region, WebKit.SnapshotOptions.NONE,
                          None, _callback, None)
        self._pump(state, ("value", "error"), 15.0, label)
        if "error" in state:
            err = state["error"]
            raise WebDriverException(
                "Screenshot failed: %s" % (getattr(err, "message", err),))
        return state["value"]

    @staticmethod
    def _save_texture(texture, path):
        save = getattr(texture, "save_to_png", None)
        if not callable(save):
            raise UnsupportedFeatureException(
                "This WebKitGTK build cannot export screenshots to PNG.")
        return bool(save(path))

    def save_screenshot(self, path, region="visible"):
        """Capture the visible viewport or the full scrollable page."""
        full = str(region or "visible").strip().lower() in (
            "full", "full page", "full_page", "full-page", "document")

        def job():
            _handle, view = self._resolve_current_main()
            snapshot_region = (
                WebKit.SnapshotRegion.FULL_DOCUMENT if full
                else WebKit.SnapshotRegion.VISIBLE)
            texture = self._snapshot_texture(
                view, snapshot_region,
                "full-page screenshot" if full else "screenshot")
            return self._save_texture(texture, path)

        return self._submit(job, "screenshot", timeout=20.0)

    def save_element_screenshot(self, element, path):
        """Capture a visible element by cropping a viewport snapshot.

        WebKitGTK snapshots whole regions, not arbitrary element rectangles,
        so the element is scrolled into view and the returned viewport image
        is cropped.  An element larger than the viewport is captured only in
        its visible portion.
        """
        def job():
            _handle, view = self._resolve_current_main()
            try:
                element._run(
                    "var el = wsGet(%s);\n"
                    "try { el.scrollIntoView({block: 'center', inline: 'center'}); }"
                    " catch (e) { el.scrollIntoView(); }\n"
                    "return {ok: true};" % element._token_json(),
                    "scroll element into view")
            except Exception:
                pass
            self.pump_main(0.1)
            rect = element.rect
            texture = self._snapshot_texture(
                view, WebKit.SnapshotRegion.VISIBLE, "element screenshot")

            from gi.repository import Gio, GdkPixbuf
            png = texture.save_to_png_bytes()
            stream = Gio.MemoryInputStream.new_from_bytes(png)
            pixbuf = GdkPixbuf.Pixbuf.new_from_stream(stream, None)
            if pixbuf is None:
                raise WebDriverException(
                    "The browser returned an unreadable screenshot.")
            scale = 1.0
            try:
                scale = float(view.get_scale_factor() or 1)
            except Exception:
                scale = 1.0
            x = int(round(float(rect.get("x") or 0) * scale))
            y = int(round(float(rect.get("y") or 0) * scale))
            width = int(round(float(rect.get("width") or 0) * scale))
            height = int(round(float(rect.get("height") or 0) * scale))
            left = max(0, min(x, pixbuf.get_width()))
            top = max(0, min(y, pixbuf.get_height()))
            right = max(left, min(x + width, pixbuf.get_width()))
            bottom = max(top, min(y + height, pixbuf.get_height()))
            if right <= left or bottom <= top:
                raise WebDriverException(
                    "The element is outside the visible page area, so it "
                    "cannot be captured.")
            crop = pixbuf.new_subpixbuf(
                left, top, right - left, bottom - top)
            return bool(crop.savev(path, "png", [], []))

        return self._submit(job, "element screenshot", timeout=20.0)
