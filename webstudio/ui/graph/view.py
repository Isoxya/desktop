# -*- coding: utf-8 -*-
"""The Graph view: one list of the project as cards and wires.

The canvas shows the project's own list; a block (a loop, a Try, ...) has an
Open button that shows what is inside it, and the bar at the top says where
you are.  Cards can be moved, wired, added, edited and deleted; the changes
go through :mod:`webstudio.graph.edit`, so the Edit list always agrees.

Drawing and navigation live here; the pointer and keyboard are in
:mod:`webstudio.ui.graph.interaction`.
"""

from collections import OrderedDict

import cairo
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, GLib, Gtk

from webstudio.app.session import command_target
from webstudio.graph.layout import (
    Box, hit_test, layout_level,
)
from webstudio.graph.level import build_level, find_container
from webstudio.graph.model import build_graph
from webstudio.ui.graph.interaction import GraphInput
from webstudio.ui.graph.subflows import GraphSubflows
from webstudio.ui.graph.painter import (
    DARK, KIND_WORDS, LIGHT, Overlay, Painter, PaintState,
)

MIN_ZOOM = 0.08
MAX_ZOOM = 3.0
# A canvas opens no smaller than this, even when that leaves part of it off
# screen: text too small to read helps nobody.  Fit shows everything.
READABLE_ZOOM = 0.8
# Height taken by the bar along the bottom, with its margin.
CHROME_ROOM = 76
# The picture is cached as square tiles of the zoomed graph, so moving around
# draws only the few tiles that come into view.
TILE = 512
MAX_TILES = 80


class GraphView(GraphInput, GraphSubflows, Gtk.Box):
    """A pannable, zoomable, editable picture of a project's actions."""

    def __init__(self, host):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.host = host
        self.graph = None
        self.level = None
        self.layout = None
        self.path = []
        # Variables whose parts are shown on the cards for variables.
        self.expanded = set()
        # Cards picked together (Ctrl+click), for acting on several at once.
        self.selection = set()
        self.state = PaintState()
        self.overlay = Overlay()
        self.scale = 1.0
        self.tx = 24.0
        self.ty = 24.0
        self._viewports = {}
        self._shown = None
        self._dirty = True
        self._idle = None
        self._fit_pending = True
        self._readers = {}
        self._edges_of = {}
        self._pointer = (0.0, 0.0)
        self._tiles = OrderedDict()
        self._prefetch_id = None
        self._prefetch_around = None
        self._tile_key = None
        self._backdrop = None
        self._backdrop_key = None
        self._focus = None
        self._version = 0
        self.set_hexpand(True)
        self.set_vexpand(True)

        self.area = Gtk.DrawingArea()
        self.area.set_hexpand(True)
        self.area.set_vexpand(True)
        self.area.set_focusable(True)
        self.area.set_draw_func(self._draw)
        self.area.set_has_tooltip(True)
        self.area.connect("query-tooltip", self._on_query_tooltip)
        self.area.add_css_class("graph-canvas")
        self._wire_input()

        overlay = Gtk.Overlay()
        overlay.set_child(self.area)
        overlay.add_overlay(self._build_chrome())

        self.empty = Adw.StatusPage()
        self.empty.set_icon_name("view-list-symbolic")
        self.empty.set_title("No Actions Yet")
        self.empty.set_description(
            "Add an action to start building the workflow here.")
        add = Gtk.Button(label="Add Action")
        add.add_css_class("suggested-action")
        add.add_css_class("pill")
        add.set_halign(Gtk.Align.CENTER)
        add.connect("clicked", lambda *_a: self.add_here())
        self.empty.set_child(add)
        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack.add_named(overlay, "graph")
        self.stack.add_named(self.empty, "empty")
        self.stack.set_vexpand(True)
        self.append(self.stack)

        manager = Adw.StyleManager.get_default()
        manager.connect("notify::dark", lambda *_args: self._restyle())
        self.connect("map", self._on_map)
        self.painter = Painter(DARK, self._font_family())
        self._restyle()

    # -- setup ----------------------------------------------------------------- #
    @property
    def target(self):
        return command_target(self.host)

    def _font_family(self):
        try:
            return self.get_pango_context().get_font_description() \
                .get_family() or "Sans"
        except Exception:
            return "Sans"

    def _restyle(self):
        dark = Adw.StyleManager.get_default().get_dark()
        self.painter.theme = DARK if dark else LIGHT
        self._content_changed()

    def _content_changed(self):
        """Something that changes the picture itself, not just where it is."""
        self._version += 1
        self.state.selection = frozenset(self.selection)
        self._focus = (
            self.painter.focus_for(self.level, self.state.selected)
            if self.level is not None else None)
        self.area.queue_draw()

    def _build_chrome(self):
        """One bar along the bottom: where you are, then the tools."""
        chrome = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        chrome.add_css_class("toolbar")
        chrome.add_css_class("osd")
        chrome.set_halign(Gtk.Align.CENTER)
        chrome.set_valign(Gtk.Align.END)
        chrome.set_margin_bottom(16)
        chrome.set_margin_start(16)
        chrome.set_margin_end(16)

        self.bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        chrome.append(self.bar)
        chrome.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL))
        for icon, tooltip, handler in (
                ("list-add-symbolic", "Add an Action Here",
                 lambda *_a: self.add_here()),
                ("view-refresh-symbolic", "Arrange Cards Automatically",
                 lambda *_a: self.arrange())):
            chrome.append(self._tool(icon, tooltip, handler))
        chrome.append(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL))
        for icon, tooltip, handler in (
                ("zoom-out-symbolic", "Zoom Out (-)",
                 lambda *_a: self.zoom_by(1 / 1.25)),
                ("zoom-fit-best-symbolic", "Fit Everything (0)",
                 lambda *_a: self.fit()),
                ("zoom-in-symbolic", "Zoom In (+)",
                 lambda *_a: self.zoom_by(1.25))):
            chrome.append(self._tool(icon, tooltip, handler))
        self.controls = chrome
        return chrome

    @staticmethod
    def _tool(icon, tooltip, handler):
        button = Gtk.Button(icon_name=icon)
        button.add_css_class("circular")
        button.add_css_class("raised")
        button.set_tooltip_text(tooltip)
        button.connect("clicked", handler)
        return button

    def _crumbs(self):
        """Where you are: the project, a subflow of it if one is open, then
        the blocks opened inside."""
        crumbs = list(self.level.crumbs) if self.level is not None else []
        name = getattr(self.host, "active_local_subflow", "")
        if name and crumbs:
            crumbs[0] = ("", name)
            return [("@back", "Project")] + crumbs
        return crumbs

    def _fill_bar(self):
        child = self.bar.get_first_child()
        while child is not None:
            following = child.get_next_sibling()
            self.bar.remove(child)
            child = following
        crumbs = self._crumbs()
        shift = 1 if crumbs and crumbs[0][0] == "@back" else 0
        last = len(crumbs) - 1
        for depth, (crumb_id, title) in enumerate(crumbs):
            if depth:
                separator = Gtk.Label(label="›")
                separator.add_css_class("dim-label")
                self.bar.append(separator)
            if depth == last:
                label = Gtk.Label(label=title)
                label.add_css_class("heading")
                label.set_margin_start(8)
                label.set_margin_end(8)
                self.bar.append(label)
                continue
            button = Gtk.Button(label=title)
            button.add_css_class("flat")
            button.set_tooltip_text("Go back to " + title)
            if crumb_id == "@back":
                button.connect(
                    "clicked", lambda _b: self.host.back_from_subflow())
            else:
                button.connect(
                    "clicked",
                    lambda _b, d=depth - shift: self.go_to_depth(d))
            self.bar.append(button)

    # -- data -------------------------------------------------------------------- #
    def invalidate(self):
        """The project changed: rebuild the graph when it is next needed."""
        self._dirty = True
        if self.get_mapped():
            self._schedule()

    def _schedule(self):
        if self._idle is None:
            self._idle = GLib.idle_add(self._rebuild_idle)

    def _rebuild_idle(self):
        self._idle = None
        self.refresh()
        return False

    def _on_map(self, *_args):
        if self._dirty:
            self._schedule()

    def refresh(self):
        """Build the graph now."""
        self._dirty = False
        actions = getattr(self.host, "actions", None) or []
        variables = getattr(self.host, "variables", None) or {}
        if not actions and not self.path:
            self.graph = self.level = self.layout = None
            self.stack.set_visible_child_name("empty")
            return
        self.graph = build_graph(actions, variables)
        while self.path and find_container(self.graph, self.path[-1]) is None:
            self.path.pop()
        self._build_level()
        self.stack.set_visible_child_name("graph")

    def _build_level(self):
        previous = self._shown
        container = self.path[-1] if self.path else ""
        self.level = build_level(
            self.graph, container, frozenset(self.expanded))
        editing = getattr(self.host, "editing_subflow", None)
        if callable(editing) and editing() and "@variables" in self.level.cards:
            self.level.cards["@variables"].title = "Subflow variables"
        self.layout = layout_level(self.level)
        self._index_wires()
        if self.state.selected not in self.level.cards:
            self.state.selected = ""
        self.selection &= set(self.level.cards)
        self.overlay.hover = None
        if previous != container:
            self._remember_viewport(previous)
            self._restore_viewport(container)
        self._shown = container
        self._fill_bar()
        self._sync_running()
        self._content_changed()

    def _index_wires(self):
        self._readers = {}
        self._edges_of = {}
        for edge in self.level.data_edges:
            self._readers.setdefault(
                (edge.src, edge.src_key), []).append(edge.dst)
            self._edges_of.setdefault(edge.src, []).append(edge)
            if edge.dst != edge.src:
                self._edges_of.setdefault(edge.dst, []).append(edge)

    # -- levels ---------------------------------------------------------------------- #
    def _remember_viewport(self, container):
        if container is not None:
            self._viewports[container] = (self.scale, self.tx, self.ty)

    def _restore_viewport(self, container):
        saved = self._viewports.get(container)
        if saved is None:
            self._fit_pending = True
        else:
            self.scale, self.tx, self.ty = saved

    def open_container(self, card_id):
        """Show what is inside a block."""
        if self.graph is None or find_container(self.graph, card_id) is None:
            return
        self.path.append(card_id)
        self.state.selected = ""
        self._build_level()

    def toggle_variable(self, root):
        """Show or hide the parts of one variable on its card."""
        if root in self.expanded:
            self.expanded.discard(root)
        else:
            self.expanded.add(root)
        if self.graph is not None:
            self._build_level()

    def go_up(self):
        if self.path:
            self.go_to_depth(len(self.path) - 1)

    def go_to_depth(self, depth):
        """Go back to the canvas at ``depth`` (0 is the project)."""
        if depth >= len(self.path) + 1 or depth < 0:
            return
        del self.path[depth:]
        self.state.selected = ""
        if self.graph is not None:
            self._build_level()

    def reset_view(self):
        """Start again on the project's own canvas, after the document under
        the graph was swapped for a subflow's or back."""
        self.path.clear()
        self.state.selected = ""
        self.selection = set()
        self._viewports.clear()
        self._shown = None
        self._fit_pending = True
        self.invalidate()

    def open_card(self, card_id):
        """Open what a card holds: a block's inside, or the subflow a call
        runs."""
        card = self.level.cards.get(card_id) if self.level else None
        if card is None:
            return
        if card.kind == "block":
            self.open_container(card_id)
        elif card.calls:
            if not self.host.open_subflow(card.calls):
                self._toast(f'There is no subflow called "{card.calls}".')

    def current_container(self):
        return self.path[-1] if self.path else ""

    # -- state seen from outside ------------------------------------------------- #
    def _sync_running(self):
        action = getattr(self.host, "current_running_action", None)
        running = ""
        if getattr(self.host, "is_running", False) and action:
            running = self.level.card_for(action.get("id")) \
                if self.level is not None else ""
        self.overlay.running = running

    def set_running(self, action_id):
        action_id = str(action_id or "")
        running = self.level.card_for(action_id) \
            if self.level is not None and action_id else ""
        if running != self.overlay.running:
            self.overlay.running = running
            self.area.queue_draw()

    def select(self, action_id, reveal=False):
        card_id = self.level.card_for(action_id) \
            if self.level is not None else ""
        self.state.selected = card_id
        self.selection = {card_id} if card_id else set()
        if reveal and card_id and self.layout is not None:
            self.reveal(card_id)
        self._content_changed()

    def reveal(self, card_id):
        """Pan so the card is in view."""
        box = self.layout.boxes.get(card_id) if self.layout else None
        if box is None:
            return
        width, height = self.area.get_width(), self.area.get_height()
        left = box.x * self.scale + self.tx
        top = box.y * self.scale + self.ty
        right = box.right * self.scale + self.tx
        bottom = box.bottom * self.scale + self.ty
        if left < 0 or right > width:
            self.tx -= left - 40 if left < 0 else right - width + 40
        if top < 0 or bottom > height:
            self.ty -= top - 40 if top < 0 else bottom - height + 40
        self.area.queue_draw()

    def fit(self, readable=False):
        """Show the whole canvas; with ``readable``, not smaller than text
        can be read, starting from the top left."""
        if self.layout is None:
            return
        width, height = self.area.get_width(), self.area.get_height()
        if width <= 0 or height <= 0:
            self._fit_pending = True
            return
        # Keep clear of the bar along the bottom.
        height -= CHROME_ROOM
        scale = min(width / max(self.layout.width, 1),
                    height / max(self.layout.height, 1), 1.0)
        if readable and scale < READABLE_ZOOM:
            self.scale = READABLE_ZOOM
            self.tx, self.ty = 16.0, 0.0
        else:
            self.scale = max(MIN_ZOOM, scale)
            self.tx = (width - self.layout.width * self.scale) / 2
            self.ty = max(12.0, (height - self.layout.height * self.scale) / 2)
        self._fit_pending = False
        self.area.queue_draw()

    def zoom_by(self, factor, center=None):
        width, height = self.area.get_width(), self.area.get_height()
        cx, cy = center if center else (width / 2, height / 2)
        new = max(MIN_ZOOM, min(MAX_ZOOM, self.scale * factor))
        factor = new / self.scale
        self.tx = cx - (cx - self.tx) * factor
        self.ty = cy - (cy - self.ty) * factor
        self.scale = new
        self.area.queue_draw()

    def to_graph(self, x, y):
        return (x - self.tx) / self.scale, (y - self.ty) / self.scale

    def hit_at(self, x, y):
        """What is under a point of the widget (screen units)."""
        if self.level is None or self.layout is None:
            return None
        return hit_test(self.level, self.layout, *self.to_graph(x, y))

    # -- drawing ----------------------------------------------------------------------- #
    def _draw(self, _area, cr, width, height):
        if self.layout is None or self.level is None:
            return
        if self._fit_pending:
            self.fit(readable=True)
        shift_x, shift_y = round(self.tx), round(self.ty)
        if self.overlay.moving:
            self._draw_live(cr, width, height, shift_x, shift_y)
            return
        factor = self.area.get_scale_factor()
        key = (self.scale, self._version, factor)
        if key != self._tile_key:
            self._tiles.clear()
            self._tile_key = key
        first_i = int((-shift_x) // TILE)
        last_i = int((width - shift_x) // TILE)
        first_j = int((-shift_y) // TILE)
        last_j = int((height - shift_y) // TILE)
        for j in range(first_j, last_j + 1):
            for i in range(first_i, last_i + 1):
                tile = self._tile(i, j, factor)
                cr.set_source_surface(
                    tile, i * TILE + shift_x, j * TILE + shift_y)
                cr.paint()
        self._trim_tiles((first_i, last_i, first_j, last_j))
        self._prefetch_around = (first_i, last_i, first_j, last_j)
        if self._prefetch_id is None:
            self._prefetch_id = GLib.idle_add(
                self._prefetch, priority=GLib.PRIORITY_LOW)
        self._draw_overlay(cr, width, height, shift_x, shift_y)

    def _view_box(self, width, height, shift_x, shift_y):
        return Box(-shift_x / self.scale, -shift_y / self.scale,
                   width / self.scale, height / self.scale)

    def _draw_overlay(self, cr, width, height, shift_x, shift_y):
        cr.save()
        cr.translate(shift_x, shift_y)
        cr.scale(self.scale, self.scale)
        self.state.zoom = self.scale
        self.painter.paint_overlay(
            cr, self.level, self.layout,
            self._view_box(width, height, shift_x, shift_y),
            self.state, self.overlay, self._edges_of)
        cr.restore()

    def _draw_live(self, cr, width, height, shift_x, shift_y):
        """While a card is dragged, everything else is kept as one picture
        and only the card and its own wires are drawn again."""
        factor = self.area.get_scale_factor()
        key = (self.overlay.moving, self.scale, self._version, factor,
               width, height, shift_x, shift_y)
        if self._backdrop_key != key:
            surface = cairo.ImageSurface(
                cairo.FORMAT_ARGB32, int(width * factor), int(height * factor))
            surface.set_device_scale(factor, factor)
            back = cairo.Context(surface)
            back.translate(shift_x, shift_y)
            back.scale(self.scale, self.scale)
            self.state.zoom = self.scale
            self.painter.paint(
                back, self.level, self.layout,
                self._view_box(width, height, shift_x, shift_y), self.state,
                self._focus, skip=self.overlay.moving)
            self._backdrop = surface
            self._backdrop_key = key
        cr.set_source_surface(self._backdrop, 0, 0)
        cr.paint()
        self._draw_overlay(cr, width, height, shift_x, shift_y)

    def _tile(self, i, j, factor):
        tile = self._tiles.get((i, j))
        if tile is not None:
            self._tiles.move_to_end((i, j))
            return tile
        tile = cairo.ImageSurface(
            cairo.FORMAT_ARGB32, int(TILE * factor), int(TILE * factor))
        tile.set_device_scale(factor, factor)
        cr = cairo.Context(tile)
        cr.translate(-i * TILE, -j * TILE)
        cr.scale(self.scale, self.scale)
        # A little extra so a pin or a wire on the edge of a tile is whole.
        pad = 16 / self.scale
        view = Box(i * TILE / self.scale - pad, j * TILE / self.scale - pad,
                   TILE / self.scale + 2 * pad, TILE / self.scale + 2 * pad)
        self.state.zoom = self.scale
        self.painter.paint(
            cr, self.level, self.layout, view, self.state, self._focus)
        self._tiles[(i, j)] = tile
        return tile

    def _prefetch(self):
        """Draw one tile just outside the window while nothing else is going
        on, so that panning finds the next tiles ready."""
        around = self._prefetch_around
        if around is None or self.level is None or not self.get_mapped() \
                or self.overlay.moving:
            self._prefetch_id = None
            return False
        first_i, last_i, first_j, last_j = around
        factor = self.area.get_scale_factor()
        if (self.scale, self._version, factor) != self._tile_key:
            self._prefetch_id = None
            return False
        limit_i = int(self.layout.width * self.scale // TILE)
        limit_j = int(self.layout.height * self.scale // TILE)
        for j in range(max(0, first_j - 1), min(limit_j, last_j + 1) + 1):
            for i in range(max(0, first_i - 1), min(limit_i, last_i + 1) + 1):
                if (i, j) not in self._tiles:
                    self._tile(i, j, factor)
                    return True
        self._prefetch_id = None
        return False

    def _trim_tiles(self, visible):
        """Keep memory bounded: forget the oldest tiles that are off screen."""
        first_i, last_i, first_j, last_j = visible
        while len(self._tiles) > MAX_TILES:
            for key in list(self._tiles):
                i, j = key
                if not (first_i <= i <= last_i and first_j <= j <= last_j):
                    del self._tiles[key]
                    break
            else:
                break

    # -- tooltips ------------------------------------------------------------------------------ #
    def _on_query_tooltip(self, _area, x, y, _keyboard, tooltip):
        text = self.tooltip_text(x, y)
        if not text or self.overlay.moving or self.overlay.wire is not None:
            return False
        tooltip.set_text(text)
        return True

    def tooltip_text(self, x, y):
        """What to say about the card or port under a point (screen units)."""
        hit = self.hit_at(x, y)
        if hit is None:
            return ""
        card = self.level.cards[hit.card]
        if hit.kind == "open":
            if card.calls:
                return f"Open the subflow {card.calls}"
            return "Open what is inside " + card.title
        if hit.kind == "flow_in":
            return "Runs after the card that is wired here."
        if hit.kind == "pin":
            return ("Drag to a card to run it next, or drop on an empty "
                    "place to add an action here.")
        if hit.kind == "branch":
            return "Double-click to edit this path."
        if hit.kind == "port":
            return self._port_tooltip(card, hit.port)
        if card.kind == "start":
            return "The first action runs after this."
        if card.editable:
            return card.title + "\nDouble-click to edit"
        return card.title

    def _port_tooltip(self, card, port):
        if port.stub:
            if port.side == "out":
                return (f"{port.title}\nNo variable yet. Drag to a "
                        "variable to save the result there.")
            return (f"{port.title}\nDrag a variable here to use it for "
                    "this setting.")
        name = port.root + port.label if port.parent is not None \
            else port.label
        lines = [f"{name} · {KIND_WORDS.get(port.kind, 'value')}"
                 + (f" {port.size}" if port.size else "")]
        if port.unresolved:
            lines.append("Nothing sets this before the action runs.")
        readers = self._readers.get((card.id, port.key), [])
        if readers:
            names = []
            for reader in readers:
                title = self.level.cards[reader].title
                if title not in names:
                    names.append(title)
            more = len(names) - 4
            shown = ", ".join(names[:4]) + (
                f" and {more} more" if more > 0 else "")
            lines.append(f"Read by {shown}")
        if port.parts or port.expanded:
            lines.append("Click to hide its parts." if port.expanded
                         else "Click to show the parts that are used.")
        if port.external and card.kind not in ("source", "inputs", "outputs"):
            lines.append("A project variable. Its wire shows when this "
                         "card is selected or pointed at.")
        if port.side == "in" and port.owner:
            lines.append("Drag from a variable here to read it instead.")
        elif port.side == "in" and card.kind in ("source", "outputs"):
            lines.append("Drag an action's result here to save it into "
                         "this variable.")
        elif port.side == "out" and port.owner:
            lines.append("Drag to a variable to save the result there.")
        return "\n".join(lines)
