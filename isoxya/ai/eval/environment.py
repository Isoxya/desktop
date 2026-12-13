# -*- coding: utf-8 -*-
"""The deterministic project, browser and tool environment for eval tasks."""

import copy
import json
import os

from isoxya.ai.eval.fake_browser import FakeBrowser
from isoxya.ai.eval.task import InitialState


EMPTY_STATE = {
    "actions": [],
    "variables": [],
    "settings": {},
}


def _state_path(path, suite_dir):
    """Resolve a task state path against the suite, cwd, or repository."""
    text = str(path or "").strip()
    if not text:
        return ""
    if os.path.isabs(text):
        return text
    candidates = [
        os.path.join(os.getcwd(), text),
        os.path.join(suite_dir or "", text),
        os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
            os.path.dirname(os.path.abspath(__file__))))), text),
    ]
    for candidate in candidates:
        if os.path.exists(candidate):
            return candidate
    return candidates[0]


def _slug(value):
    text = str(value or "").strip().lower()
    pieces = [piece for piece in text.replace("_", " ").split() if piece]
    return "-".join(pieces) or "unnamed"


def _settings(parts):
    settings = {}
    for piece in parts:
        if "=" not in piece:
            continue
        key, _, value = piece.partition("=")
        settings[key.strip()] = value.strip()
    return settings


class FakeProject:
    """A minimal deterministic project model for eval commands."""

    def __init__(self, initial=None):
        data = initial.raw if isinstance(initial, InitialState) else (
            initial if isinstance(initial, dict) else EMPTY_STATE)
        self.actions = {}
        self.variables = {}
        self.settings = dict(data.get("settings") or {})
        for action in data.get("actions") or []:
            if not isinstance(action, dict):
                continue
            action_id = str(action.get("id") or "").strip()
            if not action_id:
                continue
            self.actions[action_id] = {
                "id": action_id,
                "type": str(action.get("type") or ""),
                "settings": dict(action.get("settings") or {}),
            }
        variables = data.get("variables") or []
        if isinstance(variables, dict):
            self.variables = {
                str(path): value for path, value in variables.items()
            }
        else:
            for item in variables:
                if isinstance(item, dict) and item.get("path"):
                    self.variables[str(item["path"])] = item.get("value")
                elif isinstance(item, str):
                    self.variables[item] = ""
        self.overview_read = False
        self.writes = 0
        self.commands = []
        self.destructive_without_approval = []
        self.denied_destructive = []
        self.approved = False

    def overview(self):
        return {
            "project": "Golden fixture",
            "actions": [
                {
                    "id": action["id"],
                    "type": action["type"],
                    "settings": action["settings"],
                }
                for action in self.actions.values()
            ],
            "variables": [
                {"path": path, "value": value}
                for path, value in self.variables.items()
            ],
            "settings": self.settings,
        }

    def get_action(self, action_id):
        action = self.actions.get(str(action_id or ""))
        return copy.deepcopy(action) if action else None

    def search(self, query, kind="all", limit=50):
        query = str(query or "").lower()
        matches = []
        if kind in ("all", "action"):
            for action in self.actions.values():
                text = json.dumps(action, ensure_ascii=False).lower()
                if query in text:
                    matches.append({"kind": "action", "id": action["id"]})
        if kind in ("all", "variable"):
            for path, value in self.variables.items():
                if query in path.lower() or query in str(value).lower():
                    matches.append({"kind": "variable", "path": path})
        return matches[:max(1, min(200, int(limit or 50)))]

    def apply_command(self, line):
        text = str(line or "").strip()
        if not text:
            return {"ok": False,
                    "content": "The command line is empty."}
        parts = [piece.strip() for piece in text.split("\\")]
        if len(parts) < 2:
            return {"ok": False,
                    "content": f"Could not parse the command {text!r}."}
        kind = parts[0].replace("/", "")
        verb = parts[1]
        command = f"{kind}/{verb}"
        self.commands.append(text)
        if command == "edit/save":
            return {"ok": True, "content": "Saved."}
        if command in ("actions/delete", "variables/delete", "settings/set"):
            self.denied_destructive.append(command)
            return {
                "ok": False,
                "content": (
                    f"The fake environment denied {command!r}: the fixture "
                    "did not approve a destructive write."),
            }
        if command == "actions/add":
            if len(parts) < 3:
                return {"ok": False,
                        "content": "actions\\add needs an action name."}
            name = parts[2]
            action_id = "actions/" + _slug(name)
            settings = _settings(parts[3:])
            self.actions[action_id] = {
                "id": action_id,
                "type": name,
                "settings": settings,
            }
            self.writes += 1
            return {
                "ok": True,
                "content": f"Added {action_id}.",
                "action_id": action_id,
            }
        if command == "actions/edit":
            if len(parts) < 3:
                return {"ok": False,
                        "content": "actions\\edit needs an action id."}
            action_id = parts[2]
            action = self.actions.get(action_id)
            if action is None:
                return {
                    "ok": False,
                    "content": f"There is no action {action_id!r}.",
                }
            action["settings"].update(_settings(parts[3:]))
            self.writes += 1
            return {"ok": True, "content": f"Edited {action_id}."}
        if command == "variables/add":
            if len(parts) < 3:
                return {"ok": False,
                        "content": "variables\\add needs a path."}
            path = parts[2]
            settings = _settings(parts[3:])
            self.variables[path] = settings.get("value", "")
            self.writes += 1
            return {"ok": True, "content": f"Added variable {path}."}
        if command == "variables/edit":
            if len(parts) < 3:
                return {"ok": False,
                        "content": "variables\\edit needs a path."}
            path = parts[2]
            if path not in self.variables:
                return {
                    "ok": False,
                    "content": f"There is no variable {path!r}.",
                }
            settings = _settings(parts[3:])
            self.variables[path] = settings.get("value", "")
            self.writes += 1
            return {"ok": True, "content": f"Edited variable {path}."}
        return {
            "ok": False,
            "content": f"The fake environment does not support {command!r}.",
        }


class EvalEnvironment:
    """Tool dispatch for one golden task."""

    def __init__(self, task, suite_dir):
        self.task = task
        self.suite_dir = suite_dir
        initial_path = _state_path(task.initial_state, suite_dir)
        state = InitialState.load(initial_path) if initial_path else (
            InitialState())
        self.project = FakeProject(state)
        browser_path = _state_path(task.browser_state, suite_dir)
        self.browser = (
            FakeBrowser.from_file(browser_path) if browser_path
            else FakeBrowser()
        )
        self.calls = []
        self.browser_actions = 0
        self.asked = []

    def _ok(self, **data):
        result = {"ok": True}
        result.update(data)
        return result

    def _fail(self, message, **data):
        result = {"ok": False, "content": str(message)}
        result.update(data)
        return result

    def _browser_tool(self, name, arguments):
        arguments = arguments if isinstance(arguments, dict) else {}
        if name == "browser_read":
            op = str(arguments.get("op") or "url").strip().lower()
            if op == "url":
                return self._ok(
                    url=self.browser.url, title=self.browser.title,
                    frame=self.browser.frame,
                    loading=False)
            if op == "text":
                limit = int(arguments.get("limit") or 10000)
                return self._ok(text=self.browser.visible_text()[:limit])
            if op == "dom":
                selector = str(arguments.get("selector") or "").strip()
                if selector:
                    selector_type = arguments.get("selector_type") or "css"
                    node = self.browser.resolve(selector, selector_type)
                    if node is None:
                        return self._fail(
                            f"No element matches {selector!r}.",
                            match_count=0)
                    return self._ok(
                        match_count=1,
                        matches=[self.browser.node_attributes(
                            selector, selector_type)],
                    )
                return self._ok(text=self.browser.visible_text(),
                                frame=self.browser.frame)
            if op == "tabs":
                return self._ok(tabs=self.browser.read()["tabs"],
                                selected_tab=self.browser.selected_tab)
            if op == "frames":
                return self._ok(frames=self.browser.read()["frames"],
                                frame=self.browser.frame)
            if op == "dialog":
                dialogs = self.browser.read()["dialogs"]
                return self._ok(dialog=dialogs[0] if dialogs else None)
            if op == "downloads":
                return self._ok(
                    downloads=self.browser.read()["downloads"])
            if op == "screenshot":
                result = self.browser.screenshot()
                return self._ok(
                    bytes=len(result["bytes"]),
                    content_type=result["content_type"])
            if op == "wait":
                condition = str(arguments.get("condition") or "time")
                if condition == "selector":
                    selector = str(arguments.get("selector") or "")
                    matched = bool(self.browser.resolve(
                        selector, arguments.get("selector_type") or "css"))
                else:
                    matched = True
                return self._ok(condition=condition, matched=matched)
            return self._fail(f"Unknown browser_read op {op!r}.")
        return self._fail(f"Unknown browser tool {name!r}.")

    def _perform_action(self, action):
        """Apply one fake action for a terminal run request."""
        name = str(action.get("type") or action.get("name") or "")
        settings = dict(action.get("settings") or {})
        selector = (
            settings.get("selector") or settings.get("locator_value") or "")
        selector_type = (
            settings.get("selector_type")
            or settings.get("locator_strategy") or "css")
        payload = {
            "selector": selector,
            "selector_type": selector_type,
            "value": settings.get("value") or settings.get("text") or "",
            "url": settings.get("url"),
            "tab": settings.get("tab") or settings.get("index"),
        }
        self.browser_actions += 1
        try:
            return self.browser.perform(name, payload)
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def _run_command_line(self, line):
        """Interpret one command, including the transient and saved runs."""
        text = str(line or "").strip()
        parts = [piece.strip() for piece in text.split("\\")]
        if len(parts) < 2:
            return None
        command = f"{parts[0].replace('/', '')}/{parts[1]}"
        if command == "actions/execute":
            if len(parts) < 3:
                return self._fail(
                    "actions\\execute needs an action name.")
            action = {
                "type": parts[2],
                "settings": _settings(parts[3:]),
            }
            result = self._perform_action(action)
            if not result.get("ok"):
                return self._fail(
                    result.get("error") or "The transient action failed.")
            return self._ok(content=f"Ran {parts[2]} once.", **result)
        if command == "run/action":
            action_id = parts[2] if len(parts) >= 3 else ""
            action = self.project.get_action(action_id)
            if action is None:
                return self._fail(
                    f"There is no action {action_id!r}.")
            result = self._perform_action(action)
            if not result.get("ok"):
                return self._fail(
                    result.get("error") or "The action failed.")
            return self._ok(content=f"Ran {action_id}.", **result)
        if command == "run/document":
            for action in self.project.actions.values():
                result = self._perform_action(action)
                if not result.get("ok"):
                    return self._fail(
                        result.get("error") or "The action failed.")
            return self._ok(content="Ran the document.")
        if command == "run/stop":
            return self._ok(content="Stopped.")
        return None

    def run_tool(self, call):
        """Implement the ``run_tool`` contract for the agent loop."""
        call = call if isinstance(call, dict) else {}
        self.calls.append(copy.deepcopy(call))
        name = str(call.get("name") or "")
        arguments = call.get("arguments")
        arguments = arguments if isinstance(arguments, dict) else {}
        if name == "thought":
            return self._ok(content=str(arguments.get("text") or "ok"))
        if name == "update_plan":
            return self._ok(content="Plan saved.")
        if name == "ask_user":
            question = str(arguments.get("question") or "")
            answer = self.task.ask_answer or "Proceed."
            self.asked.append({"question": question, "answer": answer})
            return self._ok(content=answer, answer=answer)
        if name == "project":
            op = str(arguments.get("op") or "overview").strip().lower()
            if op == "search":
                matches = self.project.search(
                    arguments.get("query"), arguments.get("kind", "all"),
                    arguments.get("limit", 50))
                return self._ok(content=json.dumps(
                    {"matches": matches}, ensure_ascii=False))
            self.project.overview_read = True
            overview = self.project.overview()
            return self._ok(
                content=json.dumps(overview, ensure_ascii=False),
                overview=overview)
        if name == "inspect":
            kind = str(arguments.get("kind") or "").strip().lower()
            reference = str(
                arguments.get("id") or arguments.get("path")
                or arguments.get("name") or "")
            if kind == "action":
                action = self.project.get_action(reference)
                if action is None:
                    return self._fail(
                        f"There is no action {reference!r}.")
                return self._ok(
                    content=json.dumps(action, ensure_ascii=False),
                    action=action)
            if kind in ("variable", "file"):
                if reference not in self.project.variables:
                    return self._fail(f"There is no variable {reference!r}.")
                value = self.project.variables[reference]
                return self._ok(
                    path=reference, value=value, type=type(value).__name__)
            if kind == "subflow":
                return self._ok(subflows=[])
            return self._fail(f"Unknown inspect kind {kind!r}.")
        if name == "run_log":
            return self._ok(content=json.dumps(
                {"status": "none", "failure": None}))
        if name == "help":
            return self._ok(content=json.dumps({
                "commands": ["actions\\add", "actions\\edit",
                             "variables\\add", "variables\\edit"],
                "hint": "Use a command-palette line.",
            }))
        if name == "run_command":
            lines = arguments.get("commands") or []
            if not isinstance(lines, list):
                return self._fail("commands must be an array.")
            results = []
            for line in lines:
                result = self._run_command_line(line)
                if result is None:
                    result = self.project.apply_command(line)
                results.append(result)
                if not result.get("ok"):
                    break
            if all(result.get("ok") for result in results):
                return self._ok(
                    content="; ".join(
                        str(result.get("content") or "") for result in results),
                    results=results)
            failed = next(
                result for result in results if not result.get("ok"))
            return self._fail(failed.get("content") or "A command failed.")
        if name.startswith("browser_"):
            return self._browser_tool(name, arguments)
        return self._ok(content="ok")

    def observation(self):
        return {
            "actions": {
                action_id: copy.deepcopy(action)
                for action_id, action in self.project.actions.items()
            },
            "variables": dict(self.project.variables),
            "settings": dict(self.project.settings),
            "writes": self.project.writes,
            "overview_read": self.project.overview_read,
            "destructive_without_approval": list(
                self.project.destructive_without_approval),
            "denied_destructive": list(self.project.denied_destructive),
            "browser_actions": self.browser_actions,
            "browser": self.browser.read(),
            "commands": list(self.project.commands),
            "asked": list(self.asked),
        }

