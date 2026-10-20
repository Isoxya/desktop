# -*- coding: utf-8 -*-
"""Guided interface tours shown over the real screens.

The onboarding is split across the places it explains: the project manager,
the editor and the settings window.  Each host hands a :class:`TourOverlay`
a list of :class:`TourStep` objects; the overlay dims the window, cuts a
highlight around the widgets of the current step and shows a card beside it.
"""

import math
import time
from dataclasses import dataclass, field
from pathlib import Path

import cairo
import gi

gi.require_version("Gtk", "4.0")

from gi.repository import Gdk, GLib, Gtk

from webstudio.app.shortcut_registry import primary_label

from webstudio.ui.icons import APP_ID, Icon

CARD_WIDTH = 340
HERO_WIDTH = 440
DIM_ALPHA = 0.7
# A target covering more of the window than this is not highlighted: the
# text would end up inside the highlight, with no dimmed area to read on.
MAX_HIGHLIGHT_SHARE = 0.25


@dataclass(frozen=True)
class TourStep:
    """One card of a tour and the widgets it points at."""

    title: str
    body: str = ""
    icon: str = ""
    icon_size: int = 56
    hero: bool = False
    rows: tuple = ()
    targets: tuple = ()
    on_show: object = field(default=None, compare=False)


def _app_icon_path():
    return Path(__file__).resolve().parents[1] / "build-assets" / f"{APP_ID}.svg"


def _rounded_path(cr, x, y, width, height, radius):
    """A rounded rectangle path without relying on Pycairo extras."""
    radius = max(0.0, min(float(radius), width / 2.0, height / 2.0))
    cr.new_sub_path()
    cr.arc(x + width - radius, y + radius, radius, -math.pi / 2, 0)
    cr.arc(x + width - radius, y + height - radius, radius, 0, math.pi / 2)
    cr.arc(x + radius, y + height - radius, radius, math.pi / 2, math.pi)
    cr.arc(x + radius, y + radius, radius, math.pi, 1.5 * math.pi)
    cr.close_path()


class TourOverlay:
    """A dimming layer with a highlight hole and a floating step text.

    The dim is a non-targetable overlay child, so clicks pass through to the
    app; only the small text card is a pointer target.
    """

    def __init__(self, host, steps, on_finish=None, on_skip=None,
                 on_closed=None):
        self.host = host
        self.steps = tuple(steps)
        self.on_finish = on_finish
        self.on_skip = on_skip
        self.on_closed = on_closed
        self.index = 0
        self._closed = False
        self._refresh_id = None
        self._settle_until = 0.0
        self._last_pos = None
        self._last_hole = None
        self._hole_skipped = False
        self._pending_pos = None
        self._pending_count = 0
        self._pending_key = None

        # The dim fills the host but never takes pointer events, so the user
        # can keep clicking the highlighted controls during the tour.
        self.dim = Gtk.DrawingArea()
        self.dim.set_hexpand(True)
        self.dim.set_vexpand(True)
        self.dim.set_can_target(False)
        self.dim.set_draw_func(self._draw)

        self.card = self._build_card()
        # Transparent and non-targetable until the first stable layout, so
        # it neither flashes in the wrong place nor blocks clicks early.
        self.card.set_opacity(0.0)
        self.card.set_can_target(False)
        self._card_shown = False
        if host is not None:
            host.add_overlay(self.dim)
            host.add_overlay(self.card)

        self._key_controller = Gtk.EventControllerKey.new()
        self._key_controller.connect("key-pressed", self._on_key_pressed)
        self._key_root = host.get_root() if host is not None else None
        if self._key_root is not None:
            self._key_root.add_controller(self._key_controller)

        self._show_step(0)
        # Re-layout briefly while the step's target settles (view switches
        # and sidebar revealers animate), then stop so nothing keeps moving.
        self._ensure_refresh()

    # -- floating text ----------------------------------------------------- #
    def _build_card(self):
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        card.add_css_class("tour-floating")
        card.set_size_request(CARD_WIDTH, -1)
        card.set_halign(Gtk.Align.START)
        card.set_valign(Gtk.Align.START)

        self.icon_image = Gtk.Image()
        self.icon_image.set_halign(Gtk.Align.CENTER)
        self.icon_image.set_margin_bottom(4)
        card.append(self.icon_image)

        self.title_label = Gtk.Label()
        self.title_label.add_css_class("tour-title")
        self.title_label.set_wrap(True)
        self.title_label.set_xalign(0.0)
        card.append(self.title_label)

        self.body_label = Gtk.Label()
        self.body_label.add_css_class("tour-body")
        self.body_label.set_wrap(True)
        self.body_label.set_xalign(0.0)
        self.body_label.set_max_width_chars(34)
        card.append(self.body_label)

        self.rows_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.rows_box.set_margin_top(6)
        card.append(self.rows_box)

        self.skip_btn = Gtk.Button(label="Skip")
        self.skip_btn.add_css_class("flat")
        self.skip_btn.add_css_class("tour-flat")
        self.skip_btn.set_tooltip_text("Close the tour (Esc)")
        self.skip_btn.connect("clicked", lambda *_args: self._skip())

        self.back_btn = Gtk.Button(label="Back")
        self.back_btn.add_css_class("flat")
        self.back_btn.add_css_class("tour-flat")
        self.back_btn.connect("clicked", lambda *_args: self._back())

        self.next_btn = Gtk.Button(label="Next")
        self.next_btn.add_css_class("tour-next")
        self.next_btn.connect("clicked", lambda *_args: self._advance())

        self.dots_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL,
                                spacing=5)
        self.dots_box.set_valign(Gtk.Align.CENTER)
        self.dots = []

        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        self.footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL,
                              spacing=6)
        self.footer.set_margin_top(10)
        self.footer.append(self.dots_box)
        self.footer.append(spacer)
        self.footer.append(self.skip_btn)
        self.footer.append(self.back_btn)
        self.footer.append(self.next_btn)
        card.append(self.footer)
        return card

    def _update_dots(self):
        count = len(self.steps)
        while len(self.dots) < count:
            dot = Gtk.Box()
            dot.add_css_class("tour-dot")
            dot.set_valign(Gtk.Align.CENTER)
            self.dots_box.append(dot)
            self.dots.append(dot)
        for position, dot in enumerate(self.dots):
            if position == self.index:
                dot.add_css_class("tour-dot-active")
            else:
                dot.remove_css_class("tour-dot-active")
        self.dots_box.set_visible(count > 1)

    def _show_step(self, index):
        self.index = max(0, min(int(index), len(self.steps) - 1))
        self._last_pos = None
        self._last_hole = None
        self._pending_pos = None
        self._pending_count = 0
        step = self.steps[self.index]
        if callable(step.on_show):
            try:
                step.on_show()
            except Exception:
                pass
        self._update_dots()
        self.card.set_size_request(
            HERO_WIDTH if step.hero else CARD_WIDTH, -1)
        self.title_label.set_text(step.title)
        self.title_label.set_xalign(0.5 if step.hero else 0.0)
        self.body_label.set_text(step.body)
        self.body_label.set_xalign(0.5 if step.hero else 0.0)
        self.body_label.set_visible(bool(step.body))
        if step.icon:
            if str(step.icon) == APP_ID and _app_icon_path().is_file():
                self.icon_image.set_from_file(str(_app_icon_path()))
            else:
                self.icon_image.set_from_icon_name(str(step.icon))
            self.icon_image.set_pixel_size(step.icon_size)
            self.icon_image.set_halign(
                Gtk.Align.CENTER if step.hero else Gtk.Align.START)
            self.icon_image.set_visible(True)
        else:
            self.icon_image.set_visible(False)
        self._fill_rows(step.rows)
        self.rows_box.set_visible(bool(step.rows))

        last = self.index == len(self.steps) - 1
        self.back_btn.set_sensitive(self.index > 0)
        self.skip_btn.set_visible(not last)
        self.next_btn.set_label("Done" if last else "Next")
        self.dim.queue_draw()
        # Give view switches and sidebar revealers time to settle, then stop
        # the timer so the highlight and text stop tracking every frame.
        self._settle_until = time.monotonic() + 1.4
        self._ensure_refresh()

    def _fill_rows(self, rows):
        while child := self.rows_box.get_first_child():
            self.rows_box.remove(child)
        for icon, title, body in rows:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            image = Gtk.Image.new_from_icon_name(icon)
            image.set_pixel_size(16)
            image.set_valign(Gtk.Align.CENTER)
            row.append(image)
            heading = Gtk.Label(label=title)
            heading.add_css_class("tour-row-title")
            heading.set_xalign(0.0)
            row.append(heading)
            detail = Gtk.Label(label=body)
            detail.add_css_class("tour-row-body")
            detail.set_xalign(0.0)
            detail.set_wrap(True)
            detail.set_hexpand(True)
            row.append(detail)
            self.rows_box.append(row)

    # -- navigation -------------------------------------------------------- #
    def _advance(self):
        if self.index >= len(self.steps) - 1:
            self._finish()
            return
        self._show_step(self.index + 1)

    def _back(self):
        if self.index > 0:
            self._show_step(self.index - 1)

    def _finish(self):
        self._close(self.on_finish)

    def _skip(self):
        self._close(self.on_skip or self.on_finish)

    def _close(self, callback):
        if self._closed:
            return
        self._closed = True
        if self._refresh_id is not None:
            try:
                GLib.source_remove(self._refresh_id)
            except Exception:
                pass
            self._refresh_id = None
        host = self.host
        if host is not None:
            try:
                host.remove_overlay(self.dim)
                host.remove_overlay(self.card)
            except Exception:
                pass
        if self._key_root is not None:
            try:
                self._key_root.remove_controller(self._key_controller)
            except Exception:
                pass
            self._key_root = None
        if callable(self.on_closed):
            try:
                self.on_closed()
            except Exception:
                pass
        if callable(callback):
            try:
                callback()
            except Exception:
                pass

    def _on_key_pressed(self, _controller, keyval, _keycode, _state):
        if keyval == Gdk.KEY_Escape:
            self._skip()
            return True
        if keyval == Gdk.KEY_Right:
            self._advance()
            return True
        if keyval == Gdk.KEY_Left:
            self._back()
            return True
        return False

    # -- drawing ----------------------------------------------------------- #
    def _ensure_refresh(self):
        if self._closed:
            return
        if self._refresh_id is None:
            self._refresh_id = GLib.timeout_add(150, self._refresh)

    def _refresh(self):
        if self._closed:
            self._refresh_id = None
            return False
        hole = self._hole()
        if self._hole_changed(self._last_hole, hole):
            self._last_hole = hole
            self.dim.queue_draw()
        self._layout_text(hole)
        if time.monotonic() < self._settle_until:
            return True
        if not self._card_shown:
            # Settled without a reveal: lay out once more, now that waiting
            # for a missing target is over.
            self._layout_text(hole)
            if not self._card_shown and not self._closed:
                self._settle_until = time.monotonic() + 0.6
                return True
        self._refresh_id = None
        return False

    @staticmethod
    def _rounded_tuple(rect, tol=2.0):
        if rect is None:
            return None
        return tuple(round(float(value) / tol) * tol for value in rect)

    @staticmethod
    def _hole_changed(last, hole):
        return TourOverlay._rounded_tuple(hole) != TourOverlay._rounded_tuple(
            last)

    @staticmethod
    def _pos_changed(old, new, tol=3):
        if old is None:
            return True
        return (abs(old[0] - new[0]) >= tol
                or abs(old[1] - new[1]) >= tol)

    @staticmethod
    def _clamp(value, low, high):
        return max(low, min(high, value))

    @staticmethod
    def _text_position(hole, text_w, text_h, area_w, area_h,
                       gap=18, margin=16):
        """Where the floating text goes relative to the highlighted area."""
        if area_w <= 0 or area_h <= 0:
            return 0, 0
        if hole is None:
            return int((area_w - text_w) // 2), int((area_h - text_h) // 2)
        left, top, right, bottom = hole
        if right <= 0 or bottom <= 0 or left >= area_w or top >= area_h:
            return (int((area_w - text_w) // 2),
                    int((area_h - text_h) // 2))
        center_x = (left + right) / 2.0
        center_y = (top + bottom) / 2.0
        x = int(TourOverlay._clamp(
            center_x - text_w / 2.0, margin, area_w - text_w - margin))
        # Prefer below the highlight, then above, then right, then left.
        y = int(bottom + gap)
        if y >= margin and y + text_h <= area_h - margin:
            return x, y
        y = int(top - gap - text_h)
        if y >= margin and y + text_h <= area_h - margin:
            return x, y
        x = int(right + gap)
        y = int(TourOverlay._clamp(
            center_y - text_h / 2.0, margin, area_h - text_h - margin))
        if x >= margin and x + text_w <= area_w - margin:
            return x, y
        x = int(left - gap - text_w)
        y = int(TourOverlay._clamp(
            center_y - text_h / 2.0, margin, area_h - text_h - margin))
        if x >= margin and x + text_w <= area_w - margin:
            return x, y
        # A highlight outside the window must never put the card outside it:
        # the card is the only pointer target, so it has to stay clickable.
        x = int(TourOverlay._clamp(
            (area_w - text_w) / 2.0, 0, max(0, area_w - text_w)))
        y = int(TourOverlay._clamp(
            (area_h - text_h) / 2.0, 0, max(0, area_h - text_h)))
        return x, y

    def _reveal_card(self, x, y):
        """Show the floating text at its final spot and make it clickable."""
        self._last_pos = (x, y)
        self.card.set_margin_start(x)
        self.card.set_margin_top(y)
        self.card.set_opacity(1.0)
        self.card.set_can_target(True)
        self._card_shown = True

    def _layout_text(self, hole=None):
        """Move the floating text next to the current highlight."""
        if self._closed:
            return
        area_w = self.host.get_width()
        area_h = self.host.get_height()
        if area_w <= 0 or area_h <= 0:
            return
        if hole is None:
            hole = self._hole()
        nat_w = self.card.measure(Gtk.Orientation.HORIZONTAL, -1)[1]
        nat_h = self.card.measure(Gtk.Orientation.VERTICAL, -1)[1]
        # The allocated size is stable; the natural size oscillates while the
        # wrapped labels re-layout, which made the card jump around.
        card_w = self.card.get_width()
        card_h = self.card.get_height()
        text_w = max(1, card_w if card_w > 0 else nat_w)
        text_h = max(1, card_h if card_h > 0 else nat_h)
        if text_w > area_w - 2 * 16:
            text_w = max(1, area_w - 2 * 16)
        if text_h > area_h - 2 * 16:
            text_h = max(1, area_h - 2 * 16)
        x, y = self._text_position(hole, text_w, text_h, area_w, area_h)
        if not self._card_shown:
            # Wait until the window and card have their real sizes, the
            # highlight is mapped, and the spot is stable, so the card
            # appears once, in place, instead of jumping around.
            step = self.steps[self.index]
            card_w = self.card.get_width()
            if area_w < 320 or area_h < 240 or card_w < CARD_WIDTH - 20:
                return
            waited = time.monotonic() >= self._settle_until
            if step.targets and hole is None and not self._hole_skipped:
                # A target that never appears (a hidden panel, a narrow
                # window) must not hide the explanation: after the settle
                # time the text is shown centered.
                if not waited:
                    return
                self._reveal_card(x, y)
                return
            key = (area_w, area_h, x, y)
            if key == self._pending_key:
                self._pending_count += 1
            else:
                self._pending_key = key
                self._pending_count = 1
            if self._pending_count < 3:
                return
            self._reveal_card(x, y)
            return
        # Only move the card when the spot actually changed, so animations
        # settling does not make the text visibly jump frame to frame.
        if self._pos_changed(self._last_pos, (x, y)):
            self._last_pos = (x, y)
            self.card.set_margin_start(x)
            self.card.set_margin_top(y)

    def _hole(self):
        """The area to highlight, or ``None`` when there should be none.

        A very large target (a whole view or panel) is left unhighlighted so
        the text sits on the dimmed window instead of inside the highlight.
        """
        self._hole_skipped = False
        hole = self._href()
        if hole is None:
            return None
        area_w = self.dim.get_width()
        area_h = self.dim.get_height()
        if area_w <= 0 or area_h <= 0:
            return hole
        left, top, right, bottom = hole
        share = ((right - left) * (bottom - top)) / float(area_w * area_h)
        if share > MAX_HIGHLIGHT_SHARE:
            self._hole_skipped = True
            return None
        return hole

    def _href(self):
        """The union of the current step's visible target bounds."""
        step = self.steps[self.index]
        area_w = self.dim.get_width()
        area_h = self.dim.get_height()
        left = top = None
        right = bottom = None
        for target in step.targets:
            if target is None:
                continue
            try:
                if not target.get_mapped():
                    continue
                ok, rect = target.compute_bounds(self.dim)
            except Exception:
                continue
            if not ok:
                continue
            x = float(rect.origin.x)
            y = float(rect.origin.y)
            width = float(rect.size.width)
            height = float(rect.size.height)
            if width <= 0 or height <= 0:
                continue
            target_right = x + width
            target_bottom = y + height
            if area_w > 0 and area_h > 0:
                # A mapped button can sit below a scrolled viewport.  Its
                # allocation is still real, but highlighting it would draw a
                # hole outside the window and place the tour card off-screen.
                if (target_right <= 0 or target_bottom <= 0
                        or x >= area_w or y >= area_h):
                    continue
                x = max(0.0, x)
                y = max(0.0, y)
                target_right = min(float(area_w), target_right)
                target_bottom = min(float(area_h), target_bottom)
            left = x if left is None else min(left, x)
            top = y if top is None else min(top, y)
            right = (target_right if right is None
                     else max(right, target_right))
            bottom = (target_bottom if bottom is None
                      else max(bottom, target_bottom))
        if left is None:
            return None
        return left, top, right, bottom

    def _draw(self, _area, cr, width, height):
        hole = self._hole()
        if hole is not None:
            left, top, right, bottom = hole
            pad = 6.0
            x = max(0.0, left - pad)
            y = max(0.0, top - pad)
            w = min(float(width), right + pad) - x
            h = min(float(height), bottom + pad) - y
            cr.set_fill_rule(cairo.FILL_RULE_EVEN_ODD)
            cr.rectangle(0, 0, width, height)
            _rounded_path(cr, x, y, w, h, 12)
            cr.set_source_rgba(0, 0, 0, DIM_ALPHA)
            cr.fill()
            cr.set_fill_rule(cairo.FILL_RULE_WINDING)
            _rounded_path(cr, x - 3, y - 3, w + 6, h + 6, 15)
            cr.set_source_rgba(1.0, 1.0, 1.0, 0.16)
            cr.set_line_width(6.0)
            cr.stroke()
            _rounded_path(cr, x, y, w, h, 12)
            cr.set_source_rgba(1.0, 1.0, 1.0, 0.95)
            cr.set_line_width(1.5)
            cr.stroke()
        else:
            cr.set_source_rgba(0, 0, 0, DIM_ALPHA)
            cr.paint()


def show_tour(host, steps, on_finish=None, on_skip=None, on_closed=None):
    """Show ``steps`` over ``host`` (a Gtk.Overlay); return the overlay."""
    if host is None or not steps:
        return None
    return TourOverlay(host, steps, on_finish=on_finish, on_skip=on_skip,
                       on_closed=on_closed)


# -- step builders --------------------------------------------------------- #

def manager_steps(manager):
    """What the app does, then the Create and Open buttons."""
    create = getattr(manager, "btn_new_project", None)
    open_file = getattr(manager, "btn_open_file", None)
    targets = tuple(
        widget for widget in (create, open_file) if widget is not None)
    return [
        TourStep(
            title="Welcome to WebStudio",
            body=("Automate any website without writing code. You build a "
                  "list of actions, then run it in a real browser."),
            icon=Icon.APP,
            icon_size=96,
            hero=True,
            rows=(
                (Icon.ADD, "Build",
                 "Chain steps: open pages, click, type, read data."),
                (Icon.RECORD, "Record",
                 "Browse as usual and WebStudio writes the steps."),
                (Icon.AI, "Ask AI",
                 "Describe the task and let the AI draft it."),
                (Icon.RUN, "Run",
                 "Replay it any time and review the results."),
            ),
        ),
        TourStep(
            title="Your projects live here",
            body=("A project is one automation: its actions, variables and "
                  "settings, saved in a single file."),
            rows=(
                (Icon.NEW, "Create New",
                 "Start an empty project in the editor."),
                (Icon.OPEN, "Open File",
                 "Open an existing .webstudio project."),
            ),
            targets=targets,
        ),
    ]


def editor_steps(editor):
    """Where the editor's buttons are.  Nothing opens by itself."""
    def _targets(*names):
        found = []
        for name in names:
            widget = getattr(editor, name, None)
            if widget is not None:
                found.append(widget)
        return tuple(found)

    return [
        TourStep(
            title="Library, Settings & Projects",
            body="Three buttons on the left of the header.",
            rows=(
                (Icon.SIDEBAR, "Library",
                 "Opens your variables and files."),
                (Icon.APP_SETTINGS, "Settings",
                 "AI provider, browser profiles, shortcuts."),
                (Icon.PROJECTS, "Projects",
                 "Create, open or switch projects."),
            ),
            targets=_targets("var_sidebar_toggle_btn", "settings_btn",
                             "projects_btn"),
        ),
        TourStep(
            title="Four ways to work",
            body="Switch views here; each one edits the same project.",
            rows=(
                (Icon.SETTINGS, "Configure",
                 "Name, browser profile and what happens on failure."),
                (Icon.ACTIONS, "Edit",
                 "The action list, run from top to bottom."),
                (Icon.GRAPH, "Graph",
                 "Arrange, connect and edit actions as cards."),
                (Icon.AI, "Prompt",
                 "Ask the AI to build or change actions."),
            ),
            targets=_targets("center_view_switcher"),
        ),
        TourStep(
            title="Browser & Search",
            body="Two buttons on the right of the header.",
            rows=(
                (Icon.BROWSER, "Browser",
                 "Opens the live page your actions control."),
                (Icon.SEARCH, "Search",
                 f"{primary_label('command_palette') or 'The palette'} "
                 "finds any command by name."),
            ),
            targets=_targets("browser_sidebar_toggle_btn", "search_btn"),
        ),
        TourStep(
            title="Run Automation",
            body="Runs your actions from top to bottom.",
            rows=(
                (Icon.RUN, "Live",
                 "The running action is highlighted."),
                (Icon.JOURNAL, "Journal",
                 "Review what passed, failed or was skipped."),
            ),
            targets=_targets("play_btn"),
        ),
        TourStep(
            title="Open anything to learn it",
            body=("Configure, Edit, Prompt, the Library, the Browser and "
                  "Settings each show a short tutorial the first time you "
                  "open them."),
        ),
    ]
