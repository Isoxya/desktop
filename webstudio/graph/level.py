# -*- coding: utf-8 -*-
"""One canvas of the graph: the actions of a single list, as cards.

The whole project is analysed once (:mod:`webstudio.graph.model`).  A
:class:`Level` is what the Graph view shows at a time: the project's top
list, or the contents of one block that was opened.

* A loop, Try, Catch, Finally or group is one card with an Open button.  The
  variables used inside it are summed up on the card, so a wire that comes
  out of a loop is still a wire.
* An If with its Else If and Else is one card with an out path for each, and
  what each path holds is drawn inline.
* In an opened block, an *Inputs* card stands for everything that comes in
  from outside (earlier actions and the project's variables) and an
  *Outputs* card for what goes out to later actions.
"""
from dataclasses import dataclass, field

from webstudio.actions.registry import get_spec
from webstudio.actions.spec import ParamType
from webstudio.graph import ports as kinds
from webstudio.graph.model import IN, OUT, DataEdge, FlowEdge, Port
from webstudio.graph.variable_layout import add_auto_variable_cards

START = "@start"
END = "@end"
INPUTS = "@in"
OUTPUTS = "@out"
SOURCE = "@variables"
PSEUDO = (START, END, INPUTS, OUTPUTS, SOURCE)
BOUNDARY_KINDS_IDS = (SOURCE, INPUTS, OUTPUTS)
# Cards that stand for variables that live outside the actions shown.
BOUNDARY_KINDS = ("source", "inputs", "outputs")
# The out path of a card that has just one.
NEXT = "out"
# The out path of an If that has no Else yet: it leads straight on.
IMPLICIT_ELSE = "else"

@dataclass
class Pin:
    """A place the sequence can leave a card from."""

    key: str
    label: str = ""
    # The action behind the path (an Else If's own action), for editing.
    member: str = ""
    detail: str = ""


@dataclass(eq=False)
class FieldRow:
    """One setting of an action, as a row of its card.

    A setting that reads or fills variables carries their wire ends; one
    that does not has a pin of its own (if it can take a variable at all),
    so every setting can be seen and wired.
    """

    key: str
    label: str
    value: str
    owner: str
    in_ports: list = field(default_factory=list)
    out_ports: list = field(default_factory=list)
    in_stub: object = None
    out_stub: object = None

    @property
    def pin_in(self):
        return self.in_ports[0] if self.in_ports else self.in_stub

    @property
    def pin_out(self):
        return self.out_ports[0] if self.out_ports else self.out_stub


DISPLAY_VALUE_LIMIT = 500


def field_value(action, param):
    """How a setting's value reads in its row.

    Large values are truncated: Pango shaping a multi-megabyte string would
    freeze the window, and a graph card only has room for a short preview.
    """
    value = action.get(param.key, param.default)
    if value is None or value == "":
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (list, tuple, dict)):
        import json
        try:
            value = json.dumps(value, ensure_ascii=False)
        except (TypeError, ValueError, RecursionError):
            value = repr(value)
    text = " ".join(str(value).split())
    if len(text) > DISPLAY_VALUE_LIMIT:
        return text[:DISPLAY_VALUE_LIMIT] + "…"
    return text


def _stub(side, owner, param, label):
    return Port(side, f"~{owner}:{param.key}", (), kinds.ANY, owner=owner,
                params=[param.key], field=param.key, title=label, stub=True)


def build_fields(members):
    """The rows for every setting of the actions behind a card."""
    fields = []
    for index, member in enumerate(members):
        spec = get_spec(member.name)
        if spec is None:
            continue
        head = index == 0
        for param in spec.params:
            output = kinds.is_output_param(param)
            in_ports = [p for p in member.inputs if param.key in p.params]
            out_ports = [p for p in member.outputs if param.key in p.params]
            label = param.label if head else f"{member.title}: {param.label}"
            row = FieldRow(param.key, label,
                           field_value(member.action, param), member.id,
                           in_ports, out_ports)
            takes_variable = (param.type is ParamType.VARIABLE
                              or param.allows_variable)
            # An assignment is both an expression input and a variable output.
            # Keep the input stub even though the same setting is an output.
            if not in_ports and ((not output and takes_variable)
                                 or param.key == "assignment"):
                row.in_stub = _stub(IN, member.id, param, label)
            if not out_ports and output:
                row.out_stub = _stub(OUT, member.id, param, label)
            fields.append(row)
    return fields


@dataclass(eq=False)
class Card:
    id: str
    node: object
    kind: str
    title: str
    subtitle: str = ""
    members: list = field(default_factory=list)
    pins: list = field(default_factory=list)
    inputs: list = field(default_factory=list)
    outputs: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    # For a Call_Subflow: the name of the subflow it runs.
    calls: str = ""
    # Every setting of the action, one row each.
    fields: list = field(default_factory=list)
    # For a variable card: the variable this is an instance of.
    variable: str = ""
    variable_type: str = ""
    copyable: bool = False
    saved_position: tuple = ()
    out_of_tree: bool = False
    # Where the automatic layout puts this instance: a row and one of
    # the variable columns in that row (-1 means not in the grid).
    grid_row: int = -1
    grid_col: int = -1
    # Created by the automatic layout, not saved in the view state.
    auto: bool = False

    @property
    def action(self):
        """The action behind the card; the project-variables card has none."""
        return (self.node.action or None) if self.node is not None else None

    @property
    def openable(self):
        """Whether the card has an Open button: a block, or a subflow call."""
        return self.kind == "block" or bool(self.calls)

    @property
    def flows(self):
        """Whether this card has the input connection point of a step.

        An out-of-tree card keeps that input so it can be wired back in.  It
        has no output pin while it is outside the sequence, so nothing is
        shown as running after it.  The End card only has this input.
        """
        return self.kind in ("action", "block", "branch", "end")

    @property
    def movable(self):
        return self.kind in (
            "action", "block", "branch", "note", "variable", "start", "end")

    @property
    def editable(self):
        return self.kind in ("action", "block", "branch", "note")

    @property
    def deletable(self):
        """Whether this card instance can be removed from the canvas."""
        return self.kind == "variable" or (
            self.kind in ("action", "block", "branch", "note")
            and self.action is not None)

    def port(self, side, root, path):
        ports = self.inputs if side == IN else self.outputs
        wanted = (side, root, tuple(path))
        for port in ports:
            if port.key[:3] == wanted:
                return port
            for child in port.children:
                if child.key[:3] == wanted:
                    return child
        return None


@dataclass(eq=False)
class Unit:
    """A card in its list, with what each of its paths holds."""

    card: Card
    branches: list = field(default_factory=list)   # [(Pin, [Unit])]

    def walk(self):
        yield self
        for _pin, units in self.branches:
            for unit in units:
                yield from unit.walk()


@dataclass
class TransientToken:
    """The small circle that stands for a transient value."""

    id: str
    root: str
    src: str
    src_key: tuple
    dst: str
    dst_key: tuple
    carried: bool = False
    grid: tuple = ()


@dataclass
class Level:
    container: object = None
    cards: dict = field(default_factory=dict)
    units: list = field(default_factory=list)
    flow_edges: list = field(default_factory=list)
    data_edges: list = field(default_factory=list)
    owner: dict = field(default_factory=dict)
    crumbs: list = field(default_factory=list)
    unresolved: int = 0
    # Wires that end at a card standing for variables; they are many, so
    # they are only drawn for what is selected or pointed at.
    quiet: set = field(default_factory=set)
    expanded: frozenset = frozenset()
    expanded_cards: frozenset = frozenset()
    tokens: list = field(default_factory=list)

    @property
    def container_id(self):
        return self.container.id if self.container is not None else ""

    def card_for(self, action_id):
        """The card that shows an action of this level or inside one."""
        return self.owner.get(str(action_id or ""), "")

    def card_connected(self, card_id):
        """Whether any value wire still ends at this exact card instance."""
        if any(edge.src == card_id or edge.dst == card_id
               for edge in self.data_edges):
            return True
        return any(token.src == card_id or token.dst == card_id
                   for token in self.tokens)

    def all_units(self):
        for unit in self.units:
            yield from unit.walk()


def _readable_pin(member):
    role = member.role
    if role == "else":
        return "else"
    if role == "else_if":
        return "else if"
    return "then"


class _LevelBuilder:
    def __init__(self, graph, container, expanded=(), variable_roots=None,
                 bindings=None, expanded_cards=()):
        self.graph = graph
        self.container = container
        self.expanded = frozenset(expanded)
        self.expanded_cards = frozenset(expanded_cards)
        self.variable_roots = set(variable_roots or ())
        self.bindings = dict(bindings or {})
        self.level = Level(container=container, expanded=self.expanded,
                           expanded_cards=self.expanded_cards)
        self.edges = set()
        # ``(variable, row, variable column) -> variable card`` for the
        # automatic aliases placed between action columns.
        self.auto_cards = {}
        self.action_grid = {}

    # -- cards ------------------------------------------------------------- #
    def pseudo(self, card_id, kind, title):
        card = Card(card_id, None, kind, title)
        self.level.cards[card_id] = card
        self.level.owner[card_id] = card_id
        return card

    def variable_card(self, card_id, name):
        """A movable alias of one variable, with write and read pins."""
        if card_id in self.level.cards:
            return self.level.cards[card_id]
        value = self.graph.project.get(name)
        kind = kinds.kind_of_value(value)
        type_name = "any"
        for entry in getattr(self.graph, "registry", ()) or ():
            if str(_entry_attr(entry, "name", "") or "") == name:
                type_name = str(_entry_attr(entry, "type", "any") or "any")
                break
        card = Card(card_id, None, "variable", name, "",
                    variable=name, variable_type=type_name, copyable=True)
        if not card.port(IN, name, ()):
            card.inputs.append(Port(IN, name, (), kind))
        if not card.port(OUT, name, ()):
            card.outputs.append(Port(OUT, name, (), kind,
                                     kinds.value_size(value)))
        self.level.cards[card_id] = card
        self.level.owner[card_id] = card_id
        return card

    def card_of(self, node):
        members = list(node.chain) if node.chain else [node]
        if node.chain:
            kind = "branch"
        elif node.kind == "note":
            kind = "note"
        elif node.kind == "block":
            kind = "block"
        else:
            kind = "action"
        calls = ""
        if kind == "action" and node.name == "Call_Subflow":
            calls = str(node.action.get("subflow") or "").strip()
        card = Card(node.id, node, kind, node.title, node.subtitle,
                    members=members, notes=list(node.notes), calls=calls,
                    out_of_tree=node.out_of_tree)
        card.fields = build_fields(members)
        if card.fields:
            # The rows say what the one-line summary used to.
            card.subtitle = ""
        seen = set()
        for member in members:
            for port in member.inputs:
                if port.key not in seen:
                    seen.add(port.key)
                    card.inputs.append(port)
        seen = set()
        for member in members:
            for port in member.outputs:
                if port.key not in seen:
                    seen.add(port.key)
                    card.outputs.append(port)
        self.level.cards[card.id] = card
        for member in members:
            self.level.owner[member.id] = card.id
        if kind == "block":
            self._claim(node, card.id)
        return card

    def _claim(self, node, card_id):
        for child in node.children:
            self.level.owner[child.id] = card_id
            for member in child.chain[1:]:
                self.level.owner[member.id] = card_id
            self._claim(child, card_id)
            for member in child.chain[1:]:
                self._claim(member, card_id)

    def units(self, nodes):
        units = []
        for node in nodes:
            if node.head is not None:
                continue
            card = self.card_of(node)
            if getattr(node, "out_of_tree", False):
                # Keep the input connection point so the card can be wired
                # back in, but give it no output pin: nothing follows it
                # while it is outside the sequence.
                continue
            unit = Unit(card)
            if card.kind == "branch":
                unit.branches = self._branches(card, node)
            elif card.flows:
                card.pins = [Pin(NEXT)]
            units.append(unit)
        return units

    def _branches(self, card, head):
        branches = []
        has_else = False
        for member in card.members:
            pin = Pin(member.id, _readable_pin(member), member.id,
                      member.subtitle if member is not head else "")
            has_else = has_else or member.role == "else"
            card.pins.append(pin)
            branches.append((pin, self.units(member.children)))
        if not has_else:
            pin = Pin(IMPLICIT_ELSE, "else", "")
            card.pins.append(pin)
            branches.append((pin, []))
        return branches

    # -- the sequence ------------------------------------------------------- #
    def flow(self, units, sources):
        exits = sources
        for unit in units:
            if not unit.card.flows:
                continue
            for source, pin in exits:
                self.level.flow_edges.append(
                    FlowEdge(source, unit.card.id, pin))
            exits = self._exits(unit)
        return exits

    def _exits(self, unit):
        if not unit.branches:
            return [(unit.card.id, NEXT)]
        exits = []
        for pin, inner in unit.branches:
            if any(item.card.flows for item in inner):
                exits += self.flow(inner, [(unit.card.id, pin.key)])
            else:
                exits.append((unit.card.id, pin.key))
        return exits

    # -- variables ------------------------------------------------------------ #
    def _outside(self, node_id, side):
        if node_id in self.level.owner:
            return self.level.owner[node_id]
        return INPUTS if side == OUT else OUTPUTS

    def _port_on(self, card, side, key, kind):
        _side, root, path = key[0], key[1], key[2]
        ports = card.inputs if side == IN else card.outputs
        existing = card.port(side, root, path)
        if existing is not None:
            return existing
        if side == IN:
            port = Port(IN, root, tuple(path), kind)
            ports.append(port)
            return port
        parent = card.port(side, root, ())
        if parent is None:
            parent = Port(side, root, (), kind if not path else kinds.ANY)
            ports.append(parent)
        if not path:
            return parent
        child = Port(side, root, tuple(path), kinds.ANY, parent=parent)
        parent.children.append(child)
        return child

    def _coarse(self, card_id, node_id, key, parts):
        """The pin a wire ends at on a card that sums things up.

        A card for variables shows one pin for each variable until it is
        opened, and a block shows one for each variable used inside it.
        """
        card = self.level.cards.get(card_id)
        if card is None:
            return key
        side, root, path = key[0], key[1], key[2]
        if card.kind in BOUNDARY_KINDS:
            parts.setdefault((card_id, side, root), set()).add(tuple(path))
            return key if card_id in self.expanded_cards \
                or root in self.expanded else (side, root, ())
        if card.kind == "block" and not any(
                member.id == node_id for member in card.members):
            return (side, root, ())
        return key

    def project(self):
        graph = self.graph
        level = self.level
        cards = level.cards
        parts = {}
        feeds = {}
        uses = {}
        for edge in graph.data_edges:
            src = self._outside(edge.src, OUT)
            dst = self._outside(edge.dst, IN)
            if src == dst and not self._own_loop(src, edge):
                continue
            if src == INPUTS and dst == OUTPUTS:
                continue
            if src not in cards or dst not in cards:
                continue
            if self.container is not None and edge.dst == self.container.id:
                # What the block itself reads is not part of its inside.
                continue
            if edge.root in self.variable_roots:
                # Named variables are drawn through their own cards.  The raw
                # writer-to-reader edge must not also be drawn, or one output
                # would appear to have two destinations.  Blocks still need
                # the summarized pin for every value that crosses them.
                kind = self._kind(edge)
                for card_id, side, key in (
                        (src, OUT, edge.src_key),
                        (dst, IN, edge.dst_key)):
                    card = cards.get(card_id)
                    if card is not None \
                            and card.kind in ("block", "branch"):
                        self._port_on(
                            card, side, _summed_key(card, key), kind)
                continue
            kind = self._kind(edge)
            src_key = self._coarse(src, edge.src, edge.src_key, parts)
            dst_key = self._coarse(dst, edge.dst, edge.dst_key, parts)
            self._port_on(cards[src], OUT, src_key, kind)
            self._port_on(cards[dst], IN, dst_key, kind)
            projected = DataEdge(src, src_key, dst, dst_key,
                                 edge.root, edge.carried)
            if projected in self.edges:
                continue
            self.edges.add(projected)
            level.data_edges.append(projected)
            feeds.setdefault((dst, dst_key), set()).add(src)
            uses.setdefault((src, src_key), set()).add(dst)
            if (cards[src].kind in BOUNDARY_KINDS
                    or cards[dst].kind in BOUNDARY_KINDS):
                level.quiet.add(projected)
        self._unresolved_inside()
        self._describe_boundaries(parts)
        self._mark_external(feeds, uses)

    def _describe_boundaries(self, parts):
        """Sizes, how many entries a variable folds away, and an order."""
        level = self.level
        project = self.graph.project
        for card_id in BOUNDARY_KINDS_IDS:
            card = level.cards.get(card_id)
            if card is None:
                continue
            for port in card.inputs + card.outputs:
                if port.parent is not None or port.path:
                    # A part of a variable, not the variable.
                    continue
                if port.root in project:
                    value = project[port.root]
                    port.kind = kinds.kind_of_value(value)
                    port.size = kinds.value_size(value)
                used = parts.get((card_id, port.side, port.root), set())
                port.parts = len([path for path in used if path])
                port.expanded = (card_id in self.expanded_cards
                                 or port.root in self.expanded)
                if port.root not in project and port.parts:
                    # Only parts of it are known, so not what it holds.
                    port.kind = kinds.ANY
            self._order(card)

    def _mark_external(self, feeds, uses):
        """Pins whose wires all go to variables get a different shape."""
        level = self.level
        boundary = {cid for cid, card in level.cards.items()
                    if card.kind in BOUNDARY_KINDS}
        for card_id, card in level.cards.items():
            if card.kind in BOUNDARY_KINDS or card.kind == "start":
                continue
            for port in card.inputs:
                ends = feeds.get((card_id, port.key), ())
                port.external = bool(ends) and ends <= boundary
            for port in card.outputs:
                for each in [port] + list(port.children):
                    ends = uses.get((card_id, each.key), ())
                    each.external = bool(ends) and ends <= boundary

    @staticmethod
    def _order(card):
        card.inputs.sort(key=lambda port: port.label)
        card.outputs.sort(key=lambda port: port.label)

    def _own_loop(self, card_id, edge):
        """A wire from a card back to itself, not one inside a block."""
        card = self.level.cards.get(card_id)
        return (edge.src == edge.dst and card is not None
                and any(member.id == edge.src for member in card.members))

    def _kind(self, edge):
        node = self.graph.nodes.get(edge.src)
        port = node.port(*edge.src_key) if node is not None else None
        return port.kind if port is not None else kinds.ANY

    def _own_or_summed(self, card_id, side, key, kind, node_id):
        card = self.level.cards.get(card_id)
        if card is None:
            return
        self._port_on(card, side, key, kind)

    def _unresolved_inside(self):
        level = self.level
        for node in self.graph.nodes.values():
            card = level.cards.get(level.owner.get(node.id, ""))
            if card is None or card.node is None:
                continue
            for port in node.inputs:
                if not port.unresolved:
                    continue
                if any(member is node for member in card.members):
                    continue
                key = (IN, port.root, ()) if card.kind == "block" \
                    else port.key
                summed = self._port_on(card, IN, key, port.kind)
                summed.unresolved = True
        level.unresolved = sum(
            1 for card in level.cards.values()
            for port in card.inputs if port.unresolved)


def _crumbs(container):
    chain = []
    node = container
    while node is not None:
        if node.head is None:
            chain.append((node.id, node.title))
        node = node.parent
    chain.reverse()
    return [("", "Project")] + chain


def _entry_attr(entry, key, default=None):
    if isinstance(entry, dict):
        return entry.get(key, default)
    return getattr(entry, key, default)


CHILD_ROW_LIMIT = 12


def add_variable_cards(builder, instances=None, hidden_cards=()):
    """Add one movable card per declared variable, plus saved duplicates.

    Each card is a view alias of the same variable.  Transient values have no
    card; they are drawn as a circle in a variable column instead.  Primary cards the
    user removed are in ``hidden_cards`` and are not rebuilt.
    """
    removed = {str(card_id) for card_id in (hidden_cards or ())}
    level = builder.level
    registry = getattr(builder.graph, "registry", None) or []
    visible = []
    seen = set()
    for entry in registry:
        name = str(_entry_attr(entry, "name", "") or "")
        if not name or _entry_attr(entry, "transient", False):
            continue
        if name not in seen:
            seen.add(name)
            visible.append(name)
    # Variables that no registry entry describes still need a card when a
    # wire names them.
    for name in sorted(builder.variable_roots, key=str.lower):
        if name not in seen:
            seen.add(name)
            visible.append(name)
    # Only a loaded registry opts a document into variable cards.  Headless
    # graph tests and embedded callers that pass bare variables keep the old
    # single source card layout.
    made = {}
    for name in visible:
        card_id = f"v:{name}"
        if card_id in removed:
            # Keep the variable in ``made`` so its wires still project to a
            # saved alias, if one exists.
            made.setdefault(name, None)
            continue
        card = builder.variable_card(card_id, name)
        made[name] = card
    for item in instances or ():
        if not isinstance(item, dict):
            continue
        name = str(item.get("variable") or "")
        card_id = str(item.get("id") or "")
        if not name or not card_id or name not in visible \
                or card_id in level.cards or card_id in removed:
            continue
        alias = builder.variable_card(card_id, name)
        point = (item.get("x"), item.get("y"))
        alias.saved_position = point
        made.setdefault(name, alias)
    return made


def binding_key(side, root, path=()):
    """The view-state key for the card instance a variable port attaches to.

    This is the legacy, variable-wide key.  It is still read so projects saved
    before per-wire bindings keep their layout, but new moves write
    :func:`wire_binding_key` instead.
    """
    return ":".join([side, str(root)] + [str(part) for part in path])


# Kept for callers that still use the old private name.
_binding_key = binding_key


def wire_binding_key(side, root, path, owner, port_key):
    """The view-state key for one wire's variable-card endpoint.

    A port binding used to be keyed only by the variable and path, so moving
    one wire to another instance took every other wire for that variable
    along with it.  The key now also names the action and port at the other
    end of the wire, which keeps each wire on its own instance.
    """
    import json

    return "wire:" + json.dumps([
        str(side), str(root), [str(part) for part in path],
        str(owner), [str(part) for part in port_key],
    ], separators=(",", ":"))


def _chosen_variable_card(builder, name, side, path=(), wire=None,
                          auto_key=None):
    """The one card instance a particular wire attaches to.

    A per-wire binding wins.  Next comes the automatic alias for the
    variable column at the action's end, then the primary card.  ``wire``
    is ``(owner, port_key)`` for the non-variable end of the wire.
    """
    cards = builder.level.cards
    keys = []
    if wire is not None:
        owner, port_key = wire
        keys.append(wire_binding_key(side, name, path, owner, port_key))
    keys.append(binding_key(side, name, path))
    for key in keys:
        binding = builder.bindings.get(key)
        if binding in cards and getattr(cards[binding], "variable", "") == name:
            return cards[binding]
    auto_id = builder.auto_cards.get(auto_key) \
        if auto_key is not None else None
    if auto_id in cards and getattr(cards[auto_id], "variable", "") == name:
        return cards[auto_id]
    primary = cards.get(f"v:{name}")
    if primary is not None:
        return primary
    for card in cards.values():
        if getattr(card, "variable", "") == name:
            return card
    return None


def _container_paths(value):
    """The top-level entries of a dictionary or list, as port paths."""
    if isinstance(value, dict):
        return [(key,) for key in value if isinstance(key, str)]
    if isinstance(value, list):
        return [(index,) for index in range(len(value))]
    return []


def expand_variable_cards(builder):
    """Give an expanded card its child pins.

    ``expanded_cards`` names individual card instances, so opening one alias
    leaves the other cards for the same variable alone.  ``expanded`` still
    names variables for callers that want every instance open.  The
    whole-value (parent) input and output stay on each card, and one input
    and one output are added per top-level entry.
    """
    for card in builder.level.cards.values():
        if card.kind != "variable":
            continue
        name = card.variable
        value = builder.graph.project.get(name)
        paths = _container_paths(value)
        if not paths:
            continue
        expanded = card.id in builder.expanded_cards \
            or name in builder.expanded
        for side, ports in ((IN, card.inputs), (OUT, card.outputs)):
            root = next((port for port in ports
                         if port.root == name and not port.path), None)
            if root is None:
                continue
            root.parts = len(paths)
            root.expanded = expanded
            if not expanded:
                continue
            existing = {child.path for child in root.children}
            for path in paths:
                if path in existing:
                    continue
                part = value[path[0]]
                root.children.append(Port(
                    side, name, path, kinds.kind_of_value(part),
                    kinds.value_size(part), parent=root))


def _variable_port_key(card, side, name, path):
    """The closest port on ``card`` for a wire that uses ``name`` at ``path``."""
    if card is not None:
        for length in range(len(path or ()), 0, -1):
            key = (side, name, tuple(path[:length]))
            if card.port(*key) is not None:
                return key
    return (side, name, ())


def _auto_key(builder, name, anchor, side):
    """The variable column a wire end uses, or ``None`` outside the grid."""
    position = builder.action_grid.get(anchor)
    if position is None:
        return None
    row, column = position
    if side == IN:
        column += 1
    return (name, row, column)


def _summed_key(card, key):
    """A row pin stays a row pin; a value crossing a border is summed."""
    if card is None or card.kind not in ("block", "branch"):
        return key
    if len(key) >= 4:
        for row in card.fields:
            if row.key == key[3] and any(
                    port.key == key
                    for port in row.in_ports + row.out_ports):
                return key
    return (key[0], key[1], ())


def _prune_auto_variable_cards(builder):
    """Drop automatic aliases that no projected wire ended up using."""
    level = builder.level
    used = set()
    for edge in level.data_edges:
        for card_id in (edge.src, edge.dst):
            card = level.cards.get(card_id)
            if card is not None and card.kind == "variable":
                used.add(card_id)
    for card_id, card in list(level.cards.items()):
        if card.kind != "variable" or not getattr(card, "auto", False) \
                or card_id in used:
            continue
        del level.cards[card_id]
        level.owner.pop(card_id, None)
    for key, card_id in list(builder.auto_cards.items()):
        if card_id not in level.cards:
            del builder.auto_cards[key]


def project_variable_cards(builder, cards):
    """Draw every named-variable wire through exactly one card instance."""
    level = builder.level
    seen = set(builder.edges)
    for edge in builder.graph.data_edges:
        name = edge.root
        if name not in cards:
            continue
        src_path = tuple(edge.src_key[2]) if len(edge.src_key) > 2 else ()
        dst_path = tuple(edge.dst_key[2]) if len(edge.dst_key) > 2 else ()
        src_card = level.owner.get(edge.src)
        dst_card = level.owner.get(edge.dst)
        # The variable-card end is chosen per wire, not per variable: moving
        # one wire must leave every other wire on its own instance.
        writer = _chosen_variable_card(
            builder, name, IN, src_path, (edge.src, tuple(edge.src_key)),
            auto_key=_auto_key(builder, name, src_card, IN))
        reader = _chosen_variable_card(
            builder, name, OUT, dst_path, (edge.dst, tuple(edge.dst_key)),
            auto_key=_auto_key(builder, name, dst_card, OUT))
        if writer is None or reader is None:
            continue
        writer_key = _variable_port_key(writer, IN, name, src_path)
        reader_key = _variable_port_key(reader, OUT, name, dst_path)
        kind = builder._kind(edge)
        src_key = _summed_key(level.cards.get(src_card), edge.src_key)
        dst_key = _summed_key(level.cards.get(dst_card), edge.dst_key)
        projected = []
        if src_card in level.cards and src_card != writer.id:
            builder._port_on(level.cards[src_card], OUT, src_key, kind)
            projected.append(DataEdge(
                src_card, src_key, writer.id, writer_key, name,
                edge.carried))
        if dst_card in level.cards and dst_card != reader.id:
            builder._port_on(level.cards[dst_card], IN, dst_key, kind)
            projected.append(DataEdge(
                reader.id, reader_key, dst_card, dst_key, name,
                edge.carried))
        for item in projected:
            if item in seen:
                continue
            seen.add(item)
            builder.edges.add(item)
            level.data_edges.append(item)


def _add_transient_tokens(builder):
    """One token per transient, on its first visible data edge."""
    level = builder.level
    registry = getattr(builder.graph, "registry", None) or []
    transient = {str(_entry_attr(entry, "name", "")): entry
                 for entry in registry if _entry_attr(
                 entry, "transient", False)}
    if not transient:
        return
    seen = set()
    for edge in level.data_edges:
        root = edge.root
        if root in seen or root not in transient \
                or edge.src not in level.cards or edge.dst not in level.cards:
            continue
        seen.add(root)
        level.tokens.append(TransientToken(
            id=f"token:{root}:{edge.src}:{edge.dst}", root=root,
            src=edge.src, src_key=edge.src_key, dst=edge.dst,
            dst_key=edge.dst_key, carried=edge.carried))

def find_container(graph, container_id):
    """The block node that can be opened, or ``None`` for the top list."""
    node = graph.nodes.get(str(container_id or ""))
    if node is None or node.kind != "block" or node.chain:
        return None
    return node


def build_level(graph, container_id="", expanded=(), card_instances=None,
                port_bindings=None, hidden_cards=(), variable_cards=False,
                expanded_cards=()):
    """The canvas for ``container_id`` (``""`` for the project's own list).

    ``expanded`` names the variables whose parts every card shows.
    ``expanded_cards`` names individual card instances to open instead.
    ``card_instances`` are saved variable-card aliases from view state.
    ``port_bindings`` maps port keys to the one card instance a wire uses.
    """
    container = find_container(graph, container_id)
    registry = getattr(graph, "registry", None) or []
    transient_roots = {
        str(_entry_attr(entry, "name", ""))
        for entry in registry
        if _entry_attr(entry, "transient", False)
    }
    variable_roots = {
        str(_entry_attr(entry, "name", ""))
        for entry in registry
        if _entry_attr(entry, "name", "") and not _entry_attr(
            entry, "transient", False)
    }
    if variable_cards:
        # Every declared variable named by a wire gets a card; the card is
        # where its connections meet even if the registry missed the name.
        for edge in graph.data_edges:
            name = str(edge.root or "")
            if name and name not in transient_roots \
                    and not name.startswith("__"):
                variable_roots.add(name)
    builder = _LevelBuilder(
        graph, container, expanded, variable_roots, port_bindings,
        expanded_cards)
    level = builder.level
    builder.pseudo(START, "start",
                   "Start" if container is None else "Start of block")
    if container is not None:
        builder.pseudo(INPUTS, "inputs", "Inputs")
        builder.pseudo(OUTPUTS, "outputs", "Outputs")
    items = container.children if container is not None else graph.top
    level.units = builder.units(items)
    exits = builder.flow(level.units, [(START, NEXT)])
    for source, pin in exits:
        level.flow_edges.append(FlowEdge(source, END, pin))
    level.cards[START].pins = [Pin(NEXT)]
    if (not variable_cards and container is None
            and graph.source is not None and not variable_roots):
        source = graph.source
        card = Card(SOURCE, source, "source", source.title)
        level.cards[SOURCE] = card
        level.owner[SOURCE] = SOURCE
    builder.project()
    cards = add_variable_cards(builder, card_instances, hidden_cards)
    add_auto_variable_cards(builder, cards)
    expand_variable_cards(builder)
    project_variable_cards(builder, cards)
    _prune_auto_variable_cards(builder)
    _add_transient_tokens(builder)
    builder.pseudo(END, "end",
                   "End" if container is None else "End of block")
    if container is not None:
        # Cards that nothing connects to would only be clutter.
        for card_id in (INPUTS, OUTPUTS):
            card = level.cards[card_id]
            if not card.inputs and not card.outputs:
                del level.cards[card_id]
    level.crumbs = _crumbs(container)
    return level
