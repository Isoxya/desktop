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

START = "@start"
INPUTS = "@in"
OUTPUTS = "@out"
SOURCE = "@variables"
PSEUDO = (START, INPUTS, OUTPUTS, SOURCE)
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


def field_value(action, param):
    """How a setting's value reads in its row."""
    value = action.get(param.key, param.default)
    if value is None or value == "":
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (list, tuple, dict)):
        import json
        try:
            value = json.dumps(value, ensure_ascii=False)
        except (TypeError, ValueError):
            value = str(value)
    return " ".join(str(value).split())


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
            if not in_ports and not output and takes_variable:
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
        """Whether the sequence enters this card."""
        return self.kind in ("action", "block", "branch")

    @property
    def movable(self):
        return self.kind in ("action", "block", "branch", "note")

    @property
    def editable(self):
        return self.kind in ("action", "block", "branch", "note")

    def port(self, side, root, path):
        ports = self.inputs if side == IN else self.outputs
        wanted = (side, root, tuple(path))
        for port in ports:
            if port.key == wanted:
                return port
            for child in port.children:
                if child.key == wanted:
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

    @property
    def container_id(self):
        return self.container.id if self.container is not None else ""

    def card_for(self, action_id):
        """The card that shows an action of this level or inside one."""
        return self.owner.get(str(action_id or ""), "")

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
    def __init__(self, graph, container, expanded=()):
        self.graph = graph
        self.container = container
        self.expanded = frozenset(expanded)
        self.level = Level(container=container, expanded=self.expanded)
        self.edges = set()

    # -- cards ------------------------------------------------------------- #
    def pseudo(self, card_id, kind, title):
        card = Card(card_id, None, kind, title)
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
                    members=members, notes=list(node.notes), calls=calls)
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
        _side, root, path = key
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
        side, root, path = key
        if card.kind in BOUNDARY_KINDS:
            parts.setdefault((card_id, side, root), set()).add(tuple(path))
            return key if root in self.expanded else (side, root, ())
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
            if self.container is not None and edge.dst == self.container.id:
                # What the block itself reads is not part of its inside.
                continue
            kind = self._kind(edge)
            src_key = self._coarse(src, edge.src, edge.src_key, parts)
            dst_key = self._coarse(dst, edge.dst, edge.dst_key, parts)
            self._port_on(cards[src], OUT, src_key, kind) \
                if src in cards else None
            self._port_on(cards[dst], IN, dst_key, kind) \
                if dst in cards else None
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
        """Sizes, how much is hidden under a variable, and an order."""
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
                port.expanded = port.root in self.expanded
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


def find_container(graph, container_id):
    """The block node that can be opened, or ``None`` for the top list."""
    node = graph.nodes.get(str(container_id or ""))
    if node is None or node.kind != "block" or node.chain:
        return None
    return node


def build_level(graph, container_id="", expanded=()):
    """The canvas for ``container_id`` (``""`` for the project's own list).

    ``expanded`` names the variables whose parts a variables card shows.
    """
    container = find_container(graph, container_id)
    builder = _LevelBuilder(graph, container, expanded)
    level = builder.level
    builder.pseudo(START, "start",
                   "Start" if container is None else "Start of block")
    if container is not None:
        builder.pseudo(INPUTS, "inputs", "Inputs")
        builder.pseudo(OUTPUTS, "outputs", "Outputs")
    items = container.children if container is not None else graph.top
    level.units = builder.units(items)
    builder.flow(level.units, [(START, NEXT)])
    level.cards[START].pins = [Pin(NEXT)]
    if container is None and graph.source is not None:
        source = graph.source
        card = Card(SOURCE, source, "source", source.title)
        level.cards[SOURCE] = card
        level.owner[SOURCE] = SOURCE
    builder.project()
    if container is not None:
        # Cards that nothing connects to would only be clutter.
        for card_id in (INPUTS, OUTPUTS):
            card = level.cards[card_id]
            if not card.inputs and not card.outputs:
                del level.cards[card_id]
    level.crumbs = _crumbs(container)
    return level
