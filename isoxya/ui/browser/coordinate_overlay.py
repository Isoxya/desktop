# -*- coding: utf-8 -*-
"""Native browser pointer-location overlay for the coordinate picker.

The page itself only uses the operating system's crosshair cursor.  The axes
and the segmented data strip are real GTK widgets drawn over the browser page,
so they match the browser chrome and never become part of the web document.
"""

import math

import cairo


def coordinate_overlay_field_texts(x=None, y=None):
    """The text for each cell of the pointer-location-style data strip."""
    try:
        x_value = 0.0 if x is None else float(x)
    except (TypeError, ValueError):
        x_value = 0.0
    try:
        y_value = 0.0 if y is None else float(y)
    except (TypeError, ValueError):
        y_value = 0.0
    return {
        "x": f"X:{x_value:.1f}",
        "y": f"Y:{y_value:.1f}",
    }


def map_coordinate_to_overlay(css_x, css_y, viewport_width=None,
                              viewport_height=None, view_left=0.0,
                              view_top=0.0, view_width=0.0,
                              view_height=0.0):
    """Map page CSS pixels to the browser overlay widget's coordinates."""
    try:
        x = float(css_x)
        y = float(css_y)
    except (TypeError, ValueError):
        return None
    try:
        css_width = float(viewport_width or 0.0)
        css_height = float(viewport_height or 0.0)
    except (TypeError, ValueError):
        css_width = css_height = 0.0
    try:
        widget_width = float(view_width or 0.0)
        widget_height = float(view_height or 0.0)
    except (TypeError, ValueError):
        widget_width = widget_height = 0.0
    scale_x = (widget_width / css_width
               if css_width > 0.0 and widget_width > 0.0 else 1.0)
    scale_y = (widget_height / css_height
               if css_height > 0.0 and widget_height > 0.0 else 1.0)
    return (float(view_left) + x * scale_x,
            float(view_top) + y * scale_y)


class BrowserCoordinateOverlayMixin:
    """Show and animate the native overlay while picking a coordinate."""

    def _sync_coordinate_picker_overlay_axis(self, axis=None):
        """Highlight the X or Y cell currently being picked."""
        if axis is not None:
            chosen = str(axis or "X").strip().upper()
            self.coordinate_picker_overlay_axis = (
                "Y" if chosen == "Y" else "X")
        active_axis = (
            "Y" if getattr(self, "coordinate_picker_overlay_axis", "X") == "Y"
            else "X")
        labels = getattr(self, "coordinate_picker_overlay_labels", None) or {}
        for key, label in labels.items():
            if label is None:
                continue
            is_active = str(key).strip().upper() == active_axis
            try:
                if is_active:
                    label.add_css_class(
                        "coordinate-picker-overlay-cell-active")
                else:
                    label.remove_css_class(
                        "coordinate-picker-overlay-cell-active")
            except Exception:
                pass

    def _set_coordinate_picker_overlay_active(self, active, axis=None):
        active = bool(active)
        was_active = bool(getattr(
            self, "coordinate_picker_overlay_active", False))
        self.coordinate_picker_overlay_active = active
        self._sync_coordinate_picker_overlay_axis(axis)
        bar = getattr(self, "coordinate_picker_overlay_bar", None)
        if bar is not None:
            bar.set_visible(active)
        canvas = getattr(self, "coordinate_picker_overlay_canvas", None)
        if canvas is not None:
            canvas.set_visible(active)
        if not active:
            self.coordinate_picker_overlay_point = None
            self.coordinate_picker_overlay_widget_point = None
            if canvas is not None:
                canvas.queue_draw()
            return
        if not was_active:
            self.coordinate_picker_overlay_point = None
            self.coordinate_picker_overlay_widget_point = None
            self._sync_coordinate_picker_overlay_texts(None, None)
        if canvas is not None:
            canvas.queue_draw()

    def on_coordinate_picker_overlay_motion(self, _controller, x, y):
        """Track the real GTK pointer so the crosshair matches the cursor."""
        if not getattr(self, "coordinate_picker_overlay_active", False):
            return
        try:
            widget_x = float(x)
            widget_y = float(y)
        except (TypeError, ValueError):
            return
        self.coordinate_picker_overlay_widget_point = (widget_x, widget_y)
        canvas = getattr(self, "coordinate_picker_overlay_canvas", None)
        if canvas is not None:
            canvas.queue_draw()

    def _sync_coordinate_picker_overlay_texts(self, x=None, y=None):
        labels = getattr(self, "coordinate_picker_overlay_labels", None)
        if not labels:
            return
        texts = coordinate_overlay_field_texts(x, y)
        for key, label in labels.items():
            text = texts.get(key)
            if text is None or label is None:
                continue
            try:
                label.set_text(text)
            except Exception:
                pass

    def _update_coordinate_picker_overlay_point(self, x, y, axis=None,
                                                 viewport_width=None,
                                                 viewport_height=None):
        if not getattr(self, "coordinate_picker_overlay_active", False):
            return
        try:
            point_x = float(x)
            point_y = float(y)
        except (TypeError, ValueError):
            return
        if axis is not None:
            self._sync_coordinate_picker_overlay_axis(axis)
        self.coordinate_picker_overlay_point = (
            point_x, point_y, viewport_width, viewport_height)
        self._sync_coordinate_picker_overlay_texts(point_x, point_y)
        canvas = getattr(self, "coordinate_picker_overlay_canvas", None)
        if canvas is not None:
            canvas.queue_draw()

    def _coordinate_picker_overlay_draw_point(self, width, height):
        # Prefer the real GTK pointer position: it is already in this overlay's
        # coordinate system, so the axes and marker stay exactly under the OS
        # crosshair cursor, including in the letterboxed fixed viewport.
        widget_point = getattr(
            self, "coordinate_picker_overlay_widget_point", None)
        if widget_point is not None:
            x, y = widget_point
            return (max(0.0, min(float(width), float(x))),
                    max(0.0, min(float(height), float(y))))

        # Fallback for a move reported only by the page bridge.  The fixed
        # viewport is centred inside the browser overlay, so map CSS pixels
        # into the actual page allocation after subtracting the letterbox.
        point = getattr(self, "coordinate_picker_overlay_point", None)
        if not point:
            return None
        css_x, css_y, viewport_width, viewport_height = point
        overlay_width = float(width or 0.0)
        overlay_height = float(height or 0.0)
        view_left = 0.0
        view_top = 0.0
        view_width = overlay_width
        view_height = overlay_height
        overlay = getattr(self, "browser_page_overlay", None)
        if overlay is not None:
            try:
                overlay_width = float(overlay.get_width() or overlay_width)
                overlay_height = float(overlay.get_height() or overlay_height)
            except Exception:
                pass
        web_view = getattr(self, "web_view", None)
        if web_view is not None:
            try:
                widget_width = float(web_view.get_width())
                widget_height = float(web_view.get_height())
                if widget_width > 0.0 and widget_height > 0.0:
                    view_width = widget_width
                    view_height = widget_height
                    view_left = max(
                        0.0, (overlay_width - widget_width) / 2.0)
                    view_top = max(
                        0.0, (overlay_height - widget_height) / 2.0)
            except Exception:
                pass
        mapped = map_coordinate_to_overlay(
            css_x, css_y, viewport_width, viewport_height,
            view_left, view_top, view_width, view_height)
        if mapped is None:
            return None
        x, y = mapped
        x = max(0.0, min(float(width), x))
        y = max(0.0, min(float(height), y))
        return x, y

    def _draw_coordinate_picker_overlay(self, _area, cr, width, height):
        point = self._coordinate_picker_overlay_draw_point(width, height)
        if point is None:
            return
        x, y = point
        cr.save()

        # Full-page blue axes, like a pointer-location developer overlay.
        cr.set_source_rgba(0.09, 0.60, 0.95, 0.95)
        cr.set_line_width(1.5)
        cr.move_to(x, 0.0)
        cr.line_to(x, float(height))
        cr.stroke()
        cr.move_to(0.0, y)
        cr.line_to(float(width), y)
        cr.stroke()

        # Yellow marker at the pointer intersection.
        cr.set_source_rgb(1.0, 0.84, 0.0)
        cr.arc(x, y, 7.0, 0.0, math.tau)
        cr.fill_preserve()
        cr.set_source_rgba(0.16, 0.16, 0.16, 0.9)
        cr.set_line_width(1.5)
        cr.stroke()
        cr.set_source_rgba(0.16, 0.16, 0.16, 0.85)
        cr.arc(x, y, 1.8, 0.0, math.tau)
        cr.fill()

        cr.restore()
