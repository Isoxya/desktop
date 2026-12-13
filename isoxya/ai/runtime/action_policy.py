# -*- coding: utf-8 -*-
"""Capability policy for saved, transient and nested actions.

The policy is deliberately independent of the UI.  It answers three questions
before a command is prepared or run:

* which capabilities an action needs,
* whether the user enabled those capabilities, and
* whether the call is allowed, needs an approval, or must be denied.

Deny wins over an allowlist.  A dangerous capability that the user enabled
still asks for approval when it is used; enabling it does not silently
auto-approve the action.
"""

from dataclasses import dataclass
from enum import Enum


class ActionCapability(str, Enum):
    """A resource or effect an action can use."""

    SHELL = "shell"
    CODE = "code"
    FILESYSTEM_READ = "filesystem_read"
    FILESYSTEM_WRITE = "filesystem_write"
    NETWORK = "network"
    JAVASCRIPT = "javascript"
    CREDENTIALS = "credentials"
    DESTRUCTIVE = "destructive"
    RECURSIVE = "recursive"


class PolicyVerdict(str, Enum):
    """The policy decision before the approval service runs."""

    ALLOW = "allow"
    ASK = "ask"
    DENY = "deny"


DEFAULT_GRANTED = frozenset({ActionCapability.FILESYSTEM_READ})
DEFAULT_BLOCKED = frozenset({
    ActionCapability.SHELL,
    ActionCapability.CODE,
    ActionCapability.FILESYSTEM_WRITE,
    ActionCapability.NETWORK,
    ActionCapability.JAVASCRIPT,
    ActionCapability.CREDENTIALS,
})

CAPABILITY_SETTINGS = {
    ActionCapability.SHELL: "ai_allow_shell",
    ActionCapability.CODE: "ai_allow_python",
    ActionCapability.FILESYSTEM_WRITE: "ai_allow_filesystem_write",
    ActionCapability.NETWORK: "ai_allow_api",
    ActionCapability.JAVASCRIPT: "ai_allow_javascript",
    ActionCapability.CREDENTIALS: "ai_allow_credentials",
    ActionCapability.DESTRUCTIVE: "ai_allow_destructive",
    ActionCapability.RECURSIVE: "ai_allow_recursive",
}

# A write to the browser is not a filesystem or shell capability, but it is
# still not a read.  These actions ask for approval even with the default
# capability policy.
BROWSER_WRITE_ACTIONS = frozenset({
    "Open_URL",
    "Go_Back",
    "Go_Forward",
    "Refresh_Page",
    "Open_New_Tab",
    "Switch_Tab",
    "Close_Tab",
    "Close_Browser",
    "Switch_to_Frame",
    "Switch_to_Parent_Frame",
    "Add_Cookie",
    "Delete_Cookie",
    "Delete_All_Cookies",
    "Type_Text",
    "Press_Key",
    "Press_Element",
    "Double_Click_Element",
    "Right_Click_Element",
    "Hover_Over_Element",
    "Drag_and_Drop_Element",
    "Select_Dropdown_Option",
    "Check_Box",
    "Scroll_to_Element",
    "Scroll_by_Pixels",
    "Click_Coordinates",
    "Hover_Coordinates",
    "Press_Keys",
    "Drag_and_Drop_Coordinates",
    "Accept_Alert",
    "Dismiss_Alert",
    "Save_Download",
    "Save_Element",
})

CAPABILITIES_BY_TYPE = {
    "Run_Shell_Command_Script": frozenset({ActionCapability.SHELL}),
    "Run_Python_Code": frozenset({ActionCapability.CODE}),
    "API_Call": frozenset({ActionCapability.NETWORK}),
    "SQLite_Execute": frozenset({ActionCapability.CODE}),
    "Write_Text_File": frozenset({ActionCapability.FILESYSTEM_WRITE}),
    "Write_Binary_File": frozenset({ActionCapability.FILESYSTEM_WRITE}),
    "Append_Text_File": frozenset({ActionCapability.FILESYSTEM_WRITE}),
    "Save_to_Disk": frozenset({
        ActionCapability.FILESYSTEM_WRITE,
        ActionCapability.NETWORK,
    }),
    "Save_as_JSON": frozenset({ActionCapability.FILESYSTEM_WRITE}),
    "Save_as_CSV": frozenset({ActionCapability.FILESYSTEM_WRITE}),
    "Save_Download": frozenset({
        ActionCapability.FILESYSTEM_WRITE,
        ActionCapability.NETWORK,
    }),
    "Save_Element": frozenset({
        ActionCapability.FILESYSTEM_WRITE,
        ActionCapability.NETWORK,
    }),
    "Upload_File": frozenset({
        ActionCapability.FILESYSTEM_READ,
        ActionCapability.NETWORK,
    }),
    "Load_from_Disk": frozenset({ActionCapability.FILESYSTEM_READ}),
    "File_Info": frozenset({ActionCapability.FILESYSTEM_READ}),
    "Execute_JavaScript": frozenset({ActionCapability.JAVASCRIPT}),
    "Execute_Async_JavaScript": frozenset({ActionCapability.JAVASCRIPT}),
    "Close_Browser": frozenset({ActionCapability.DESTRUCTIVE}),
    "Delete_All_Cookies": frozenset({ActionCapability.DESTRUCTIVE}),
    "Delete_Cookie": frozenset({ActionCapability.DESTRUCTIVE}),
    "Prompt_AI": frozenset({
        ActionCapability.NETWORK,
        ActionCapability.CREDENTIALS,
    }),
    "Extract_Fields_with_AI": frozenset({
        ActionCapability.NETWORK,
        ActionCapability.CREDENTIALS,
    }),
    "Call_Subflow": frozenset({ActionCapability.RECURSIVE}),
}

_CREDENTIAL_KEYS = frozenset({
    "api_key", "auth", "authorization", "bearer", "credential",
    "credentials", "password", "token", "username",
})

_SQL_WRITE_WORDS = (
    "alter", "attach", "create", "delete", "detach", "drop", "insert",
    "replace", "update", "vacuum",
)

_CHILD_KEYS = frozenset({
    "actions", "body", "branches", "catch", "children", "else", "finally",
    "steps", "then", "try",
})


def _truth(value):
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in (
        "1", "true", "yes", "on", "enabled")


def _action_type(action):
    if not isinstance(action, dict):
        return ""
    return str(
        action.get("type") or action.get("action_type")
        or action.get("name") or "").strip()


def _settings(action):
    """The action's settings, whether stored inline or under ``settings``."""
    if not isinstance(action, dict):
        return {}
    values = {
        key: value for key, value in action.items()
        if not isinstance(value, (dict, list, tuple))
    }
    settings = action.get("settings")
    if isinstance(settings, dict):
        values.update(settings)
    return values


def _has_credentials(settings):
    for key, value in settings.items():
        if str(key).strip().lower() in _CREDENTIAL_KEYS:
            if value not in (None, "", False):
                return True
    return False


def _sql_is_write(settings):
    query = settings.get("query")
    if not isinstance(query, str) or not query.strip():
        return True
    lowered = query.strip().lower()
    return any(word in lowered for word in _SQL_WRITE_WORDS)


def capabilities_for_action(action):
    """Return the capabilities needed by one action dictionary."""
    kind = _action_type(action)
    settings = _settings(action)
    capabilities = set(CAPABILITIES_BY_TYPE.get(kind, ()))
    if kind == "API_Call" and _has_credentials(settings):
        capabilities.add(ActionCapability.CREDENTIALS)
    if kind == "SQLite_Execute" and _sql_is_write(settings):
        capabilities.add(ActionCapability.DESTRUCTIVE)
    return frozenset(capabilities)


@dataclass(frozen=True)
class PolicyResult:
    """The aggregate decision for one action or one action tree."""

    verdict: PolicyVerdict = PolicyVerdict.ALLOW
    capabilities: frozenset = frozenset()
    denied: frozenset = frozenset()
    reason: str = ""
    actions: tuple = ()
    depth: int = 0

    @property
    def allowed(self):
        return self.verdict is PolicyVerdict.ALLOW

    @property
    def needs_approval(self):
        return self.verdict is PolicyVerdict.ASK

    def as_dict(self):
        return {
            "verdict": self.verdict.value,
            "capabilities": sorted(
                capability.value for capability in self.capabilities),
            "denied": sorted(capability.value for capability in self.denied),
            "reason": self.reason,
            "actions": list(self.actions),
            "depth": self.depth,
        }


def _merge_verdicts(verdicts):
    if PolicyVerdict.DENY in verdicts:
        return PolicyVerdict.DENY
    if PolicyVerdict.ASK in verdicts:
        return PolicyVerdict.ASK
    return PolicyVerdict.ALLOW


@dataclass(frozen=True)
class ActionPolicy:
    """User-controlled capabilities and action-level exceptions."""

    granted: frozenset = DEFAULT_GRANTED
    blocked: frozenset = DEFAULT_BLOCKED
    allowlist: frozenset = frozenset()
    denylist: frozenset = frozenset()
    max_depth: int = 32

    @classmethod
    def from_config(cls, config):
        config = config if isinstance(config, dict) else {}
        granted = set(DEFAULT_GRANTED)
        flags = {
            ActionCapability.SHELL: "ai_allow_shell",
            ActionCapability.CODE: "ai_allow_python",
            ActionCapability.FILESYSTEM_WRITE:
                "ai_allow_filesystem_write",
            ActionCapability.NETWORK: "ai_allow_api",
            ActionCapability.JAVASCRIPT: "ai_allow_javascript",
            ActionCapability.CREDENTIALS: "ai_allow_credentials",
            ActionCapability.DESTRUCTIVE: "ai_allow_destructive",
            ActionCapability.RECURSIVE: "ai_allow_recursive",
        }
        for capability, key in flags.items():
            if _truth(config.get(key, False)):
                granted.add(capability)
        blocked = {
            capability for capability in DEFAULT_BLOCKED
            if capability not in granted
        }
        return cls(
            granted=frozenset(granted),
            blocked=frozenset(blocked),
            allowlist=_names(config.get("ai_action_allowlist")),
            denylist=_names(config.get("ai_action_denylist")),
            max_depth=max(1, min(128, _int(
                config.get("ai_action_max_depth"), 32))),
        )

    def hint_for(self, capability):
        return CAPABILITY_SETTINGS.get(capability, "")

    def evaluate_action(self, action):
        """Evaluate one action, without following subflows."""
        kind = _action_type(action)
        capabilities = capabilities_for_action(action)
        denied = frozenset(
            capability for capability in capabilities
            if capability in self.blocked)
        if kind in self.denylist:
            return PolicyResult(
                verdict=PolicyVerdict.DENY,
                capabilities=capabilities,
                denied=denied,
                reason=f"{kind} is on the action denylist.",
                actions=(kind,) if kind else ())
        if denied:
            names = ", ".join(sorted(cap.value for cap in denied))
            return PolicyResult(
                verdict=PolicyVerdict.DENY,
                capabilities=capabilities,
                denied=denied,
                reason=f"{kind} needs denied capabilities: {names}.",
                actions=(kind,) if kind else ())
        if kind in self.allowlist:
            return PolicyResult(
                verdict=PolicyVerdict.ALLOW,
                capabilities=capabilities,
                actions=(kind,))
        if (ActionCapability.DESTRUCTIVE in capabilities
                or ActionCapability.RECURSIVE in capabilities):
            return PolicyResult(
                verdict=PolicyVerdict.ASK,
                capabilities=capabilities,
                reason=f"{kind} always needs approval.",
                actions=(kind,))
        if kind in BROWSER_WRITE_ACTIONS:
            return PolicyResult(
                verdict=PolicyVerdict.ASK,
                capabilities=capabilities,
                reason=f"{kind} changes the browser.",
                actions=(kind,))
        dangerous = capabilities & (self.granted - DEFAULT_GRANTED)
        if dangerous:
            names = ", ".join(sorted(cap.value for cap in dangerous))
            return PolicyResult(
                verdict=PolicyVerdict.ASK,
                capabilities=capabilities,
                reason=(
                    f"{kind} uses enabled capabilities that need approval: "
                    f"{names}."),
                actions=(kind,))
        return PolicyResult(
            verdict=PolicyVerdict.ALLOW,
            capabilities=capabilities,
            actions=(kind,) if kind else ())

    def check_tree(self, actions, resolve_subflow=None, subflows=None):
        """Evaluate a list or nested action tree.

        ``subflows`` may be a mapping from a subflow name/id to its actions.
        ``resolve_subflow`` is the fallback callback and receives the
        ``Call_Subflow`` action dictionary.  An unresolved subflow, a cycle,
        or an excessive depth is denied.
        """
        roots = actions if isinstance(actions, (list, tuple)) else [actions]
        return self._walk(
            roots,
            resolve_subflow=resolve_subflow,
            subflows=subflows if isinstance(subflows, dict) else {},
            path=(),
            depth=0,
        )

    def check(self, actions, resolve_subflow=None, subflows=None):
        """Alias for :meth:`check_tree`."""
        return self.check_tree(actions, resolve_subflow, subflows)

    def _walk(self, actions, resolve_subflow, subflows, path, depth):
        if depth > self.max_depth:
            return PolicyResult(
                verdict=PolicyVerdict.DENY,
                denied=frozenset({ActionCapability.RECURSIVE}),
                reason="The action tree exceeds the recursion depth limit.")
        results = []
        for action in actions or ():
            if isinstance(action, (list, tuple)):
                nested = self._walk(
                    action, resolve_subflow, subflows, path, depth + 1)
                results.append(nested)
                continue
            if not isinstance(action, dict):
                continue
            result = self.evaluate_action(action)
            results.append(result)
            kind = _action_type(action)
            if kind != "Call_Subflow":
                for child in _children(action):
                    results.append(self._walk(
                        child, resolve_subflow, subflows, path, depth + 1))
                continue
            target = _subflow_target(action)
            subflow = subflows.get(target) if target else None
            if subflow is None and resolve_subflow is not None:
                try:
                    subflow = resolve_subflow(action)
                except Exception:
                    subflow = None
            if subflow is None:
                results.append(PolicyResult(
                    verdict=PolicyVerdict.DENY,
                    capabilities=frozenset({ActionCapability.RECURSIVE}),
                    denied=frozenset({ActionCapability.RECURSIVE}),
                    reason=(
                        f"Could not resolve the subflow {target!r}; "
                        "recursive execution is denied."),
                    actions=(kind,)))
                continue
            if target in path:
                results.append(PolicyResult(
                    verdict=PolicyVerdict.DENY,
                    capabilities=frozenset({ActionCapability.RECURSIVE}),
                    denied=frozenset({ActionCapability.RECURSIVE}),
                    reason=f"Subflow cycle detected at {target!r}.",
                    actions=(kind,)))
                continue
            child_actions = (
                subflow if isinstance(subflow, (list, tuple))
                else [subflow])
            results.append(self._walk(
                child_actions, resolve_subflow, subflows,
                path + (target,), depth + 1))
        return _combine_results(results)

    def as_dict(self):
        return {
            "granted": sorted(cap.value for cap in self.granted),
            "blocked": sorted(cap.value for cap in self.blocked),
            "allowlist": sorted(self.allowlist),
            "denylist": sorted(self.denylist),
            "max_depth": self.max_depth,
        }


def _int(value, default):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _names(value):
    if value is None:
        return frozenset()
    if isinstance(value, str):
        values = value.replace(",", " ").split()
    elif isinstance(value, (list, tuple, set, frozenset)):
        values = value
    else:
        values = (value,)
    return frozenset(
        str(item).strip() for item in values if str(item).strip())


def _subflow_target(action):
    settings = _settings(action)
    for key in ("subflow", "subflow_id", "id", "name"):
        value = settings.get(key)
        if value is not None and str(value).strip():
            return str(value).strip()
    return ""


def _children(action):
    children = []
    for key, value in action.items():
        if key not in _CHILD_KEYS:
            continue
        if isinstance(value, (list, tuple)):
            children.append(list(value))
        elif isinstance(value, dict):
            children.append([value])
    return children


def _combine_results(results):
    if not results:
        return PolicyResult()
    capabilities = frozenset().union(
        *(result.capabilities for result in results))
    denied = frozenset().union(*(result.denied for result in results))
    actions = tuple(
        action for result in results for action in result.actions)
    verdict = _merge_verdicts([result.verdict for result in results])
    reason = next(
        (result.reason for result in results
         if result.reason and result.verdict is verdict), "")
    if not reason:
        reason = next(
            (result.reason for result in results if result.reason), "")
    depth = max((result.depth for result in results), default=0)
    return PolicyResult(
        verdict=verdict,
        capabilities=capabilities,
        denied=denied,
        reason=reason,
        actions=actions,
        depth=depth,
    )
