# -*- coding: utf-8 -*-
"""The graph of a project: cards, the order they run in, and the variables
that travel between them.

Each action becomes a :class:`Node`.  *Flow* edges follow the order the
actions run in, exactly like the list.  *Data* edges connect the card that
last wrote a variable to the cards that read it, found by walking the
workflow the way it runs: in order, through both sides of an If, around a
loop, and into a Try's Catch.

A variable is one port.  When only part of it is used (``@user.name``,
``@items[0]``), the writer's port grows a sub-port for that part, so a
dictionary or list is drawn as one value that fans out into the pieces that
are actually read.
"""

from dataclasses import dataclass, field

from isoxya.actions.registry import get_spec
from isoxya.actions.tree import is_out_of_tree, iter_actions
from isoxya.graph import ports as ports_module
from isoxya.graph.refs import path_label

IN = "in"
OUT = "out"

ORGANIZATION = ("Comment", "Comment_Note")
_FLOWLESS = ORGANIZATION


def role_of(action):
    """The block role of an action, or an empty string."""
    spec = get_spec(str(action.get("name") or ""))
    return spec.block_role if spec is not None else ""



@dataclass(eq=False)
class Port:
    side: str
    root: str
    path: tuple = ()
    kind: str = ports_module.ANY
    # Something worth knowing about the value: "{3}", "[12]".
    size: str = ""
    # An input nothing writes before this card runs.
    unresolved: bool = False
    children: list = field(default_factory=list)
    parent: object = None
    # For an input: the settings of its action that read this variable.
    params: list = field(default_factory=list)
    # The action the port belongs to, or "" for a port summed up from the
    # actions inside a block.
    owner: str = ""
    # Only wired to project variables or to the edge of an opened block, so
    # its wires are not drawn until asked for.
    external: bool = False
    # On a card that stands for variables: how many parts of the value are
    # used, and whether they are shown.
    parts: int = 0
    expanded: bool = False
    # A pin for a setting that no variable touches yet: the setting it
    # stands for, and what to call it.
    field: str = ""
    title: str = ""
    stub: bool = False
    # The one setting this port belongs to, when several read the same
    # variable.  It keeps each row's wire end distinct.
    param: str = ""

    @property
    def key(self):
        base = (self.side, self.root, tuple(self.path))
        return base + (self.param,) if self.param else base

    @property
    def label(self):
        """The name on the card: the variable, or just the part for a child."""
        if self.parent is not None:
            return path_label("", self.path[len(self.parent.path):]) \
                or self.root
        return path_label(self.root, self.path)


@dataclass(eq=False)
class Node:
    id: str
    action: dict
    name: str
    title: str
    kind: str = "action"            # action | block | note | source
    role: str = ""
    subtitle: str = ""
    depth: int = 0
    children: list = field(default_factory=list)
    inputs: list = field(default_factory=list)
    outputs: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    parent: object = None
    # An If's Else If / Else (and the If itself, first) as one chain.
    chain: list = field(default_factory=list)
    head: object = None
    out_of_tree: bool = False

    @property
    def has_flow(self):
        return (not self.out_of_tree and self.kind in ("action", "block")
                and self.name not in _FLOWLESS)

    def port(self, side, root, path):
        wanted = (side, root, tuple(path))
        ports = self.inputs if side == IN else self.outputs
        for port in ports:
            if port.key[:3] == wanted:
                return port
            for child in port.children:
                if child.key[:3] == wanted:
                    return child
        return None


@dataclass(frozen=True)
class FlowEdge:
    src: str
    dst: str
    kind: str = "next"              # next | body | repeat


@dataclass(frozen=True)
class DataEdge:
    src: str
    src_key: tuple
    dst: str
    dst_key: tuple
    root: str
    carried: bool = False           # from an earlier trip around a loop


@dataclass
class Graph:
    nodes: dict = field(default_factory=dict)
    top: list = field(default_factory=list)
    flow_edges: list = field(default_factory=list)
    data_edges: list = field(default_factory=list)
    source: object = None
    unresolved: int = 0
    # The project's variables as they were when the graph was built.
    project: dict = field(default_factory=dict)
    # Variable registry entries (including transient generated values).
    registry: list = field(default_factory=list)

    def node_list(self):
        """Every node in the order the list shows them."""
        out = []

        def walk(items):
            for node in items:
                out.append(node)
                walk(node.children)

        walk(self.top)
        return out


@dataclass(frozen=True)
class _Writer:
    node: str
    order: int


def _covers(shorter, longer):
    return longer[:len(shorter)] == shorter


class _State:
    """Which writers may hold the latest value of each variable here.

    ``roots[name][path]`` is the set of writers of exactly that path.  A
    write replaces everything at and below its path, and leaves what covers
    it (writing ``user.name`` keeps the writer of ``user``, which still
    supplies every other key).
    """

    def __init__(self, roots=None):
        self.roots = roots or {}

    def copy(self):
        return _State({root: dict(paths)
                       for root, paths in self.roots.items()})

    def write(self, root, path, writer):
        paths = self.roots.setdefault(root, {})
        for existing in [p for p in paths if _covers(path, p)]:
            del paths[existing]
        paths[path] = frozenset((writer,))

    def delete(self, root, path):
        paths = self.roots.get(root)
        if not paths:
            return
        for existing in [p for p in paths if _covers(path, p)]:
            del paths[existing]
        if not paths:
            del self.roots[root]

    def covering(self, root, path):
        """The writers that supply ``path`` itself: the most specific entry
        that covers it.  Returns ``(entry_path, writers)`` or ``None``."""
        best = None
        for entry, writers in self.roots.get(root, {}).items():
            if _covers(entry, path) and (best is None
                                         or len(entry) > len(best[0])):
                best = (entry, writers)
        return best

    def inside(self, root, path):
        """Writers of parts of ``path`` (deeper entries)."""
        return [(entry, writers)
                for entry, writers in self.roots.get(root, {}).items()
                if len(entry) > len(path) and _covers(path, entry)]


def _merge(*states):
    """What may hold after alternative paths join (the two sides of an If)."""
    states = [state for state in states if state is not None]
    if not states:
        return _State()
    if len(states) == 1:
        return states[0].copy()
    merged = _State()
    for root in {root for state in states for root in state.roots}:
        every_path = {p for state in states
                      for p in state.roots.get(root, {})}
        target = merged.roots.setdefault(root, {})
        for path in every_path:
            writers = set()
            for state in states:
                found = state.covering(root, path)
                if found is not None:
                    writers |= found[1]
            target[path] = frozenset(writers)
    return merged


class _Builder:
    def __init__(self, project_variables, actions=()):
        self.project = dict(project_variables or {})
        self.graph = Graph()
        self.order = 0
        self.edges = set()
        self.source_ports = {}
        # Ids are resolved locally without touching the live action tree.
        # Actions loaded from a project already have stable ids; older callers
        # and tests may pass dictionaries without one.
        self.used_ids = set()
        self.next_id = 0
        for action in iter_actions(actions):
            match = str(action.get("id") or "")
            if match.startswith("a") and match[1:].isdigit():
                self.next_id = max(self.next_id, int(match[1:]))

    # -- nodes ----------------------------------------------------------- #
    def _node_id(self, action):
        """A stable, unique id for ``action`` without mutating it."""
        marker = id(action)
        known = getattr(self, "_local_ids", None)
        if known is None:
            known = self._local_ids = {}
        if marker in known:
            return known[marker]
        candidate = str(action.get("id") or "").strip()
        if not candidate or candidate in self.used_ids:
            while True:
                self.next_id += 1
                candidate = f"a{self.next_id}"
                if candidate not in self.used_ids:
                    break
        self.used_ids.add(candidate)
        known[marker] = candidate
        return candidate

    def make_node(self, action, depth, parent):
        name = str(action.get("name") or "")
        spec = get_spec(name)
        kind = "block" if spec is not None and spec.is_block else "action"
        if name in ORGANIZATION:
            kind = "note"
        node = Node(
            id=self._node_id(action), action=action, name=name,
            title=_readable(name), kind=kind,
            role=(spec.block_role if spec is not None else ""),
            subtitle=_subtitle(action, spec), depth=depth, parent=parent,
            out_of_tree=is_out_of_tree(action))
        self.graph.nodes[node.id] = node
        return node

    def ports_for(self, node):
        io = ports_module.analyze(node.action)
        node.notes = list(io.notes)
        for access in io.reads:
            param = access.param or ""
            port = next((p for p in node.inputs
                         if p.key[:3] == (IN, access.root,
                                          tuple(access.path))
                         and p.param == param), None)
            if port is None:
                port = Port(IN, access.root, access.path, owner=node.id,
                            param=param)
                node.inputs.append(port)
            if param and param not in port.params:
                port.params.append(param)
        for write in io.writes:
            if write.mode != "set":
                continue
            port = node.port(OUT, write.access.root, write.access.path)
            if port is None:
                port = Port(OUT, write.access.root, write.access.path,
                            write.kind, owner=node.id)
                node.outputs.append(port)
            if write.access.param and write.access.param not in port.params:
                port.params.append(write.access.param)
        return io

    # -- variables --------------------------------------------------------- #
    def read(self, node, state, io, carried=False):
        for access in io.reads:
            param = access.param or ""
            target = next((p for p in node.inputs
                           if p.key[:3] == (IN, access.root,
                                            tuple(access.path))
                           and p.param == param), None)
            if target is None:
                continue
            sources = self._sources(state, access)
            if not sources:
                target.unresolved = True
                continue
            for src_node, src_key, kind in sources:
                if target.kind == ports_module.ANY:
                    target.kind = kind
                self._connect(src_node, src_key, node, target, carried)

    def _sources(self, state, access):
        """``[(node, port key, kind)]`` that supply a read of ``access``."""
        root, path = access.root, access.path
        found = []
        covering = state.covering(root, path)
        if covering is not None:
            entry, writers = covering
            for writer in writers:
                found.append(self._writer_port(writer, root, entry, path))
        for entry, writers in state.inside(root, path):
            for writer in writers:
                found.append(self._writer_port(writer, root, entry, entry))
        if covering is None and root in self.project:
            found.append(self._source_port(root, path))
        return [item for item in found if item is not None]

    def _writer_port(self, writer, root, entry, read_path):
        node = self.graph.nodes.get(writer.node)
        if node is None:
            return None
        port = node.port(OUT, root, entry)
        if port is None:
            return None
        if len(read_path) > len(entry):
            port = self._subport(port, read_path)
        return node, port.key, port.kind

    def _subport(self, parent, path):
        for child in parent.children:
            if child.path == path:
                return child
        child = Port(OUT, parent.root, path, parent.kind, parent=parent)
        # A part of a value is its own kind of thing; only the whole keeps
        # the dictionary or list glyph.
        child.kind = ports_module.ANY
        parent.children.append(child)
        return child

    def _source_node(self):
        source = self.graph.source
        if source is None:
            source = Node(
                id="@variables", action={}, name="Project_Variables",
                title="Project variables", kind="source")
            self.graph.source = source
            self.graph.nodes[source.id] = source
        return source

    def _source_input(self, root, path, kind):
        """The pin on the project's variables where an action's change to
        one of them arrives."""
        source = self._source_node()
        for port in source.inputs:
            if port.key == (IN, root, tuple(path)):
                return port
        port = Port(IN, root, tuple(path), kind)
        source.inputs.append(port)
        return port

    def _source_port(self, root, path):
        source = self._source_node()
        parent = self.source_ports.get(root)
        if parent is None:
            value = self.project.get(root)
            kind = ports_module.kind_of_value(value)
            parent = Port(OUT, root, (), kind, ports_module.value_size(value))
            source.outputs.append(parent)
            self.source_ports[root] = parent
        port = self._subport(parent, path) if path else parent
        return source, port.key, port.kind

    def _connect(self, src_node, src_key, dst_node, dst_port, carried):
        if src_node.id == dst_node.id and not carried:
            return
        edge = DataEdge(src_node.id, src_key, dst_node.id, dst_port.key,
                        dst_port.root, carried)
        if carried and DataEdge(
                src_node.id, src_key, dst_node.id, dst_port.key,
                dst_port.root, False) in self.edges:
            # The same wire already exists for the first trip.
            return
        if edge not in self.edges:
            self.edges.add(edge)
            self.graph.data_edges.append(edge)

    def write(self, node, state, io):
        for write in io.writes:
            access = write.access
            if write.mode == "delete":
                state.delete(access.root, access.path)
                continue
            self.order += 1
            state.write(access.root, access.path,
                        _Writer(node.id, self.order))
            if access.root in self.project:
                self._changes_project(node, write)

    def _changes_project(self, node, write):
        """An action that sets a variable the project already has."""
        access = write.access
        out = node.port(OUT, access.root, access.path)
        if out is None:
            return
        pin = self._source_input(access.root, access.path, out.kind)
        edge = DataEdge(node.id, out.key, "@variables", pin.key,
                        access.root, False)
        if edge not in self.edges:
            self.edges.add(edge)
            self.graph.data_edges.append(edge)

    # -- the workflow -------------------------------------------------------- #
    def sequence(self, actions, state, depth, parent):
        """Walk one list of actions; returns the state afterwards."""
        nodes = []
        index = 0
        while index < len(actions):
            action = actions[index]
            if is_out_of_tree(action):
                # It keeps its card, ports and value wires so they can be
                # edited, but it joins no flow and its writes must not feed
                # the actions that stay in the order.
                node = self.make_node(action, depth, parent)
                io = self.ports_for(node)
                self.read(node, state, io)
                self.write(node, state.copy(), io)
                nodes.append(node)
                index += 1
                continue
            role = role_of(action)
            if role == "if":
                chain = [action]
                while index + len(chain) < len(actions) and role_of(
                        actions[index + len(chain)]) in ("else_if", "else"):
                    chain.append(actions[index + len(chain)])
                state, made = self._if_chain(chain, state, depth, parent)
                nodes.extend(made)
                index += len(chain)
            elif role == "try":
                chain = [action]
                scan = index + 1
                handlers = 0
                while scan < len(actions):
                    follower = actions[scan]
                    follower_role = role_of(follower)
                    if follower_role in ("catch", "finally"):
                        chain.append(follower)
                        handlers += 1
                    elif follower.get("name") in (
                            "Action_Group",) + ORGANIZATION:
                        chain.append(follower)
                    else:
                        break
                    scan += 1
                    if handlers >= 2:
                        break
                state, made = self._try_chain(chain, state, depth, parent)
                nodes.extend(made)
                index += len(chain)
            else:
                state, node = self._single(action, state, depth, parent)
                nodes.append(node)
                index += 1
        self._link_flow(nodes)
        return state, nodes

    def _link_flow(self, nodes):
        flowing = [node for node in nodes if node.has_flow]
        for first, second in zip(flowing, flowing[1:]):
            self.graph.flow_edges.append(FlowEdge(first.id, second.id))

    def _single(self, action, state, depth, parent):
        node = self.make_node(action, depth, parent)
        io = self.ports_for(node)
        if node.kind == "block":
            return self._block(node, io, state), node
        self.read(node, state, io)
        self.write(node, state, io)
        return state, node

    def _children(self, node, state):
        """Run a block's children from ``state``; returns the state after."""
        children = node.action.get("children")
        if not isinstance(children, list):
            children = []
        after, made = self.sequence(
            children, state, node.depth + 1, node)
        node.children = made
        self._body_flow(node, made)
        return after

    def _body_flow(self, node, made):
        flowing = [child for child in made if child.has_flow]
        if flowing:
            self.graph.flow_edges.append(
                FlowEdge(node.id, flowing[0].id, "body"))
            if node.role == "loop":
                self.graph.flow_edges.append(
                    FlowEdge(flowing[-1].id, node.id, "repeat"))

    def _block(self, node, io, state):
        if node.role == "loop":
            self.read(node, state, io)
            inner = state.copy()
            self.write(node, inner, io)
            first = self._children(node, inner)
            # A second trip around: what the body wrote is visible at the top.
            again = _merge(inner, first)
            self._rerun(node, again)
            return _merge(state, first)
        self.read(node, state, io)
        self.write(node, state, io)
        after = self._children(node, state.copy())
        if node.role == "group" or node.name == "Action_Group":
            return after
        return _merge(state, after)

    def _rerun(self, node, state):
        """Add the wires that only exist on a later trip of a loop."""
        io = ports_module.analyze(node.action)
        self.read(node, state, io, carried=True)
        self._reread(node.children, state)

    def _reread(self, children, state):
        for child in children:
            io = ports_module.analyze(child.action)
            self.read(child, state, io, carried=True)
            self.write(child, state, io)
            self._reread(child.children, state)

    def connect_late_transients(self, registry=()):
        """Wire a transient read to its writer even when it comes first.

        The sequence pass only knows what has already run, so a card placed
        before the action that produces its value is left unresolved.  A
        transient value has no project initial value and exactly one writer,
        so the writer is unambiguous wherever it sits.  Named variables keep
        the project's earlier value instead; their order is meaningful.
        """
        declared = {str(getattr(entry, "name", ""))
                    for entry in registry or ()
                    if not getattr(entry, "transient", False)}
        transient = {str(getattr(entry, "name", ""))
                     for entry in registry or ()
                     if getattr(entry, "transient", False)}
        transient.update(
            port.root for node in self.graph.nodes.values()
            for port in node.outputs
            if port.root.startswith("__value_")
            and port.root not in self.project
            and port.root not in declared)
        if not transient:
            return
        writers = {}
        for node in self.graph.nodes.values():
            if node.out_of_tree:
                continue
            for port in node.outputs:
                if port.root in transient:
                    writers.setdefault(port.root, []).append((node, port))
        for node in self.graph.nodes.values():
            for target in node.inputs:
                if not target.unresolved or target.root not in transient:
                    continue
                found = []
                for writer, port in writers.get(target.root, ()):
                    if _covers(port.path, target.path):
                        found.append((writer, port))
                if len(found) != 1:
                    continue
                writer, port = found[0]
                if writer.id == node.id:
                    continue
                if len(port.path) < len(target.path):
                    port = self._subport(port, target.path)
                self._connect(writer, port.key, node, target, False)
                target.unresolved = False

    def _if_chain(self, chain, state, depth, parent):
        made = []
        outs = []
        has_else = False
        for action in chain:
            node = self.make_node(action, depth, parent)
            io = self.ports_for(node)
            self.read(node, state, io)
            outs.append(self._children(node, state.copy()))
            has_else = has_else or node.role == "else"
            made.append(node)
        made[0].chain = list(made)
        for member in made[1:]:
            member.head = made[0]
        result = _merge(*(outs + ([] if has_else else [state])))
        return result, made

    def _try_chain(self, chain, state, depth, parent):
        made = []
        try_out = catch_out = None
        outs = []
        base = state
        for action in chain:
            role = role_of(action)
            node = self.make_node(action, depth, parent)
            io = self.ports_for(node)
            if role == "try":
                self.read(node, state, io)
                try_out = self._children(node, state.copy())
                caught = _merge(state, try_out)
                self.write(node, caught, io)
                outs.append(try_out)
                base = caught
            elif role == "catch":
                self.read(node, base, io)
                catch_out = self._children(node, base.copy())
                base = _merge(base, catch_out)
                outs.append(catch_out)
            elif role == "finally":
                joined = _merge(*(outs + [base]))
                self.read(node, joined, io)
                final = self._children(node, joined.copy())
                outs = [final]
            else:
                self.read(node, base, io)
                after = self._children(node, base.copy())
                base = after
                outs.append(after)
            made.append(node)
        return _merge(*outs), made


def _readable(name):
    """``Open_URL`` as ``Open URL``."""
    return " ".join(str(name or "").replace("_", " ").split())


def _subtitle(action, spec):
    """One line that says what the action is set to do."""
    from isoxya.actions.spec import ParamType

    if spec is None:
        return ""
    for param in spec.params:
        if param.type in (ParamType.VARIABLE, ParamType.SELECT,
                          ParamType.BOOLEAN, ParamType.CODE,
                          ParamType.MULTILINE, ParamType.JSON):
            continue
        value = str(action.get(param.key) or "").strip()
        if not value:
            continue
        value = " ".join(value.split())
        if param.type in (ParamType.INTEGER, ParamType.NUMBER):
            return f"{param.label}: {value}"
        return value
    return ""


def build_graph(actions, variables=None, registry=None):
    """The graph of a project's action list.

    This is read-only: the caller's action dictionaries are never changed.
    Ids are repaired at load/edit boundaries; this function only resolves
    them into local node ids for the graph it returns.
    """
    builder = _Builder(variables, actions)
    _state, top = builder.sequence(actions, _State(), 0, None)
    builder.connect_late_transients(registry or ())
    graph = builder.graph
    graph.project = dict(builder.project)
    graph.top = top
    graph.registry = list(registry or [])
    graph.unresolved = sum(
        1 for node in graph.nodes.values()
        for port in node.inputs if port.unresolved)
    return graph
