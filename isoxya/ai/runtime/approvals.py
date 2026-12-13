# -*- coding: utf-8 -*-
"""Headless approval policy and session rules.

Approvals are keyed by command, action and selector, and bound to the
arguments hash of the prepared call.  A changed call must ask again.  The
service stores session rules in memory only; it never writes an approval
database.
"""

from dataclasses import dataclass, field
from enum import Enum

from isoxya.ai.runtime.hashing import hash_arguments


class ApprovalDecision(str, Enum):
    """A decision, including the explicit "ask the user" result."""

    ASK = "ask"
    ALLOW_ONCE = "allow_once"
    ALLOW_RUN = "allow_run"
    ALLOW_COMMAND = "allow_command"
    DENY = "deny"
    CANCEL = "cancel"
    EDIT_ARGUMENTS = "edit_arguments"
    RESPOND = "respond"


class ApprovalRisk(str, Enum):
    """The coarse risk class a command declares."""

    READ = "read"
    WRITE = "write"
    EXECUTE = "execute"
    BROWSER = "browser"
    DESTRUCTIVE = "destructive"


def _decision(value):
    if isinstance(value, ApprovalDecision):
        return value
    try:
        return ApprovalDecision(str(value or "").strip().lower())
    except ValueError:
        return ApprovalDecision.ASK


def _risk(value):
    if isinstance(value, ApprovalRisk):
        return value
    try:
        return ApprovalRisk(str(value or "").strip().lower())
    except ValueError:
        return ApprovalRisk.READ


def _capabilities(values):
    result = set()
    for value in values or ():
        text = str(getattr(value, "value", value) or "").strip().lower()
        if text:
            result.add(text)
    return frozenset(result)


# Browser operations whose effect the capability policy treats as code.
_BROWSER_JAVASCRIPT_OPS = frozenset({
    "evaluate",
    "execute",
    "execute_javascript",
})


def _request_risk(prepared, kind, declared=None):
    """The risk class for a prepared tool call."""
    if declared:
        return str(getattr(declared, "value", declared) or "").strip().lower()
    if kind in ("run", "do"):
        return "execute"
    if kind == "write":
        return "write"
    if kind.startswith("browser") and kind != "browser_read":
        return "browser"
    return "read"


def _request_action_id(prepared, arguments, kind, tool):
    """A stable action identity for a command-scoped approval rule."""
    for key in ("command_id", "test_scope"):
        value = str(prepared.get(key) or "").strip()
        if value:
            return value
    for key in ("id", "op", "action"):
        value = str(arguments.get(key) or "").strip()
        if value:
            return value
    if kind == "write" and prepared.get("commands"):
        return "batch"
    return tool or kind or "tool"


def request_for_prepared(prepared, arguments=None, run_id="", risk=None,
                         capabilities=()):
    """Build an approval request from a prepared tool call.

    The UI and any headless caller share this mapping.  Prepared calls carry
    the explicit ``risk``/``capabilities`` that the action policy derived;
    browser calls derive the JavaScript capability from their operation so a
    disabled capability still blocks them.
    """
    prepared = prepared if isinstance(prepared, dict) else {}
    if arguments is None:
        arguments = prepared.get("arguments")
    arguments = arguments if isinstance(arguments, dict) else {}
    kind = str(prepared.get("kind") or "").strip().lower()
    tool = str(prepared.get("tool") or "").strip()
    declared = risk if risk is not None else prepared.get("risk")
    resolved_risk = _request_risk(prepared, kind, declared)

    found = set(_capabilities(prepared.get("capabilities")))
    found.update(_capabilities(capabilities))
    items = prepared.get("commands")
    if isinstance(items, list):
        for item in items:
            if isinstance(item, dict):
                found.update(_capabilities(item.get("capabilities")))
    op = str(
        arguments.get("op")
        or prepared.get("dialog_op")
        or prepared.get("frame_op")
        or ""
    ).strip().lower()
    if (kind.startswith("browser") or tool.startswith("browser")) and (
            op in _BROWSER_JAVASCRIPT_OPS):
        found.add("javascript")
    if prepared.get("destructive") or "destructive" in found:
        found.add("destructive")
        resolved_risk = "destructive"

    selector = str(
        arguments.get("selector") or prepared.get("selector") or "").strip()
    if not selector and isinstance(items, list):
        selector = next((
            str(item.get("selector") or "").strip()
            for item in items
            if isinstance(item, dict) and item.get("selector")
        ), "")
    return ApprovalRequest.build(
        command=tool or kind or "tool",
        action_id=_request_action_id(prepared, arguments, kind, tool),
        selector=selector,
        risk=resolved_risk,
        capabilities=found,
        arguments=arguments,
        run_id=run_id,
    )


@dataclass(frozen=True)
class ApprovalKey:
    """The stable identity of a command/action/selector approval."""

    command: str = ""
    action_id: str = ""
    selector: str = ""

    def as_dict(self):
        return {
            "command": self.command,
            "action_id": self.action_id,
            "selector": self.selector,
        }


@dataclass(frozen=True)
class ApprovalRequest:
    """One prepared call waiting for an approval decision."""

    key: ApprovalKey = field(default_factory=ApprovalKey)
    risk: ApprovalRisk = ApprovalRisk.READ
    capabilities: frozenset = frozenset()
    arguments: dict = field(default_factory=dict)
    arguments_hash: str = ""
    run_id: str = ""

    @classmethod
    def build(cls, command="", action_id="", selector="", risk="read",
              capabilities=(), arguments=None, run_id="", args_hash=""):
        arguments = arguments if isinstance(arguments, dict) else {}
        return cls(
            key=ApprovalKey(
                command=str(command or ""),
                action_id=str(action_id or ""),
                selector=str(selector or ""),
            ),
            risk=_risk(risk),
            capabilities=_capabilities(capabilities),
            arguments=dict(arguments),
            arguments_hash=str(args_hash or hash_arguments(arguments)),
            run_id=str(run_id or ""),
        )

    @property
    def destructive(self):
        return self.risk is ApprovalRisk.DESTRUCTIVE

    def as_dict(self):
        return {
            **self.key.as_dict(),
            "risk": self.risk.value,
            "capabilities": sorted(self.capabilities),
            "arguments_hash": self.arguments_hash,
            "run_id": self.run_id,
        }


@dataclass(frozen=True)
class ApprovalRule:
    """A session rule.  Empty fields are wildcards."""

    decision: ApprovalDecision
    command: str = ""
    action_id: str = ""
    selector: str = ""
    risk: str = ""
    capability: str = ""
    arguments_hash: str = ""
    run_id: str = ""

    def matches(self, request):
        if self.command and self.command != request.key.command:
            return False
        if self.action_id and self.action_id != request.key.action_id:
            return False
        if self.selector and self.selector != request.key.selector:
            return False
        if self.risk and self.risk != request.risk.value:
            return False
        if self.capability and self.capability not in request.capabilities:
            return False
        if self.arguments_hash and self.arguments_hash != request.arguments_hash:
            return False
        if self.run_id and self.run_id != request.run_id:
            return False
        return True

    def as_dict(self):
        return {
            "decision": self.decision.value,
            "command": self.command,
            "action_id": self.action_id,
            "selector": self.selector,
            "risk": self.risk,
            "capability": self.capability,
            "arguments_hash": self.arguments_hash,
            "run_id": self.run_id,
        }


@dataclass(frozen=True)
class ApprovalPolicy:
    """Defaults and capabilities that can never auto-approve."""

    default_read: ApprovalDecision = ApprovalDecision.ALLOW_ONCE
    default_write: ApprovalDecision = ApprovalDecision.ASK
    default_execute: ApprovalDecision = ApprovalDecision.ASK
    default_browser: ApprovalDecision = ApprovalDecision.ASK
    default_destructive: ApprovalDecision = ApprovalDecision.ASK
    denied_capabilities: frozenset = frozenset()

    def default_for(self, risk):
        return {
            ApprovalRisk.READ: self.default_read,
            ApprovalRisk.WRITE: self.default_write,
            ApprovalRisk.EXECUTE: self.default_execute,
            ApprovalRisk.BROWSER: self.default_browser,
            ApprovalRisk.DESTRUCTIVE: self.default_destructive,
        }.get(_risk(risk), ApprovalDecision.ASK)

    def as_dict(self):
        return {
            "default_read": self.default_read.value,
            "default_write": self.default_write.value,
            "default_execute": self.default_execute.value,
            "default_browser": self.default_browser.value,
            "default_destructive": self.default_destructive.value,
            "denied_capabilities": sorted(self.denied_capabilities),
        }


class ApprovalService:
    """Evaluate approval requests against session rules."""

    def __init__(self, policy=None):
        self.policy = policy if isinstance(policy, ApprovalPolicy) else (
            ApprovalPolicy())
        self._rules = []

    @property
    def rules(self):
        return tuple(self._rules)

    def decide(self, request):
        """Return the decision for a prepared request.

        A denied capability never auto-approves.  A destructive request asks
        unless an explicit deny/cancel rule exists.  Otherwise the last
        matching rule wins, then the risk default applies.
        """
        if not isinstance(request, ApprovalRequest):
            raise TypeError("request must be an ApprovalRequest.")
        denied = _capabilities(self.policy.denied_capabilities)
        denied_caps = denied & request.capabilities
        if denied_caps:
            return ApprovalDecision.DENY
        matched = [
            rule for rule in self._rules if rule.matches(request)
        ]
        if matched:
            decision = matched[-1].decision
            if (request.destructive or denied_caps) and decision in (
                    ApprovalDecision.ALLOW_ONCE,
                    ApprovalDecision.ALLOW_RUN,
                    ApprovalDecision.ALLOW_COMMAND):
                return ApprovalDecision.ASK
            return decision
        if request.destructive:
            return ApprovalDecision.ASK
        return self.policy.default_for(request.risk)

    def remember(self, request, decision):
        """Store a session rule for a decision, or return ``False``.

        ``allow_once`` is never stored.  Destructive requests and requests
        with a denied capability cannot be turned into reusable rules.
        """
        decision = _decision(decision)
        if decision is ApprovalDecision.ALLOW_ONCE:
            return False
        if decision not in (
                ApprovalDecision.ALLOW_RUN,
                ApprovalDecision.ALLOW_COMMAND,
                ApprovalDecision.DENY,
                ApprovalDecision.CANCEL,
        ):
            return False
        denied = _capabilities(self.policy.denied_capabilities)
        if denied & request.capabilities and decision in (
                ApprovalDecision.ALLOW_RUN,
                ApprovalDecision.ALLOW_COMMAND):
            return False
        if request.destructive and decision in (
                ApprovalDecision.ALLOW_RUN,
                ApprovalDecision.ALLOW_COMMAND):
            return False
        arguments_hash = ""
        run_id = ""
        if decision is ApprovalDecision.ALLOW_RUN:
            arguments_hash = request.arguments_hash
            run_id = request.run_id
        self._rules.append(ApprovalRule(
            decision=decision,
            command=request.key.command,
            action_id=request.key.action_id,
            selector=request.key.selector,
            risk=request.risk.value,
            arguments_hash=arguments_hash,
            run_id=run_id,
        ))
        return True

    def revoke(self, command=None, action_id=None, selector=None):
        """Remove matching session rules and return the removed count."""
        before = len(self._rules)
        self._rules = [
            rule for rule in self._rules
            if not (
                (command is None or rule.command == command)
                and (action_id is None or rule.action_id == action_id)
                and (selector is None or rule.selector == selector)
            )
        ]
        return before - len(self._rules)

    def clear(self):
        count = len(self._rules)
        self._rules = []
        return count

    def arguments_changed(self, request, arguments):
        """Whether a re-prepared call no longer matches the approved hash."""
        if not isinstance(request, ApprovalRequest):
            raise TypeError("request must be an ApprovalRequest.")
        return hash_arguments(
            arguments if isinstance(arguments, dict) else {}
        ) != request.arguments_hash

    def revalidate(self, request, arguments=None):
        """Return the original request when the arguments still match.

        Raises ``ValueError`` when the call changed; the UI must ask again and
        show the included ``arguments_hash`` difference.
        """
        if not isinstance(request, ApprovalRequest):
            raise TypeError("request must be an ApprovalRequest.")
        candidate = request.arguments if arguments is None else arguments
        if self.arguments_changed(request, candidate):
            raise ValueError(
                "The prepared arguments changed after approval.")
        return request
