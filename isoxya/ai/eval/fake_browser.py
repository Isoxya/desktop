# -*- coding: utf-8 -*-
"""A deterministic in-memory fake browser.

This is a fixture, not an emulator.  It models URL, title, a small DOM tree,
frames, tabs, cookies, dialogs, and downloads.  There is no rendering, layout,
CSS, filesystem, network, or real screenshot.  Every action mutates the model
in a defined way and the next read observes that mutation.
"""

import copy
import json
import os
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlparse


class SelectorError(ValueError):
    """A selector cannot be parsed."""


class FakeBrowserError(RuntimeError):
    """A fake-browser action cannot be applied."""


DEFAULT_PAGE = {
    "url": "https://example.test/form",
    "title": "Example form",
    "dom": {
        "tag": "html",
        "attrs": {},
        "children": [
            {
                "tag": "body",
                "attrs": {},
                "children": [
                    {
                        "tag": "h1",
                        "attrs": {"id": "heading"},
                        "text": "Example form",
                        "children": [],
                    },
                    {
                        "tag": "input",
                        "attrs": {"id": "email", "name": "email",
                                  "type": "email"},
                        "value": "",
                        "children": [],
                    },
                    {
                        "tag": "button",
                        "attrs": {"id": "submit", "name": "submit"},
                        "text": "Submit",
                        "children": [],
                    },
                ],
            }
        ],
    },
    "frames": [{"path": "main", "url": "https://example.test/form"}],
    "tabs": [{
        "id": "tab-1",
        "url": "https://example.test/form",
        "title": "Example form",
    }],
    "cookies": [{"name": "session", "value": "fixture"}],
    "dialogs": [],
    "downloads": [],
}

FIXED_SCREENSHOT = b"\x89PNG\r\n\x1a\nfixture-screenshot"


def load_state(path, base_dir=None):
    """Load one page-state JSON file."""
    full = str(path or "").strip()
    if base_dir and full and not os.path.isabs(full):
        full = os.path.join(base_dir, full)
    with open(full, "r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise FakeBrowserError("The browser state must be a JSON object.")
    return data


def _nodes(root):
    """Yield every DOM node depth-first, including the root."""
    if not isinstance(root, dict):
        return
    yield root
    for child in root.get("children") or []:
        yield from _nodes(child)


def _node_text(node):
    pieces = []
    text = node.get("text")
    if text:
        pieces.append(str(text))
    for child in node.get("children") or []:
        value = _node_text(child)
        if value:
            pieces.append(value)
    return " ".join(piece for piece in pieces if piece).strip()


def _attr(node, name):
    return str((node.get("attrs") or {}).get(name) or "")


def _attr_selector_match(node, expression):
    text = expression.strip()
    if not text.startswith("[") or not text.endswith("]"):
        return False
    text = text[1:-1].strip()
    if "=" not in text:
        return bool(_attr(node, text))
    name, _, value = text.partition("=")
    value = value.strip().strip("'\"")
    return _attr(node, name.strip()) == value


def _simple_selector_match(node, selector):
    """Match one compound CSS selector: tag#id.class[attr=value]."""
    text = selector.strip()
    if not text:
        return False
    index = 0
    tag = ""
    while index < len(text) and (text[index].isalnum()
                                 or text[index] in "-_:"):
        tag += text[index]
        index += 1
    if tag and tag != "*" and str(node.get("tag") or "") != tag:
        return False
    while index < len(text):
        marker = text[index]
        if marker == "#":
            index += 1
            start = index
            while index < len(text) and text[index] not in ".#[":
                index += 1
            if _attr(node, "id") != text[start:index]:
                return False
        elif marker == ".":
            index += 1
            start = index
            while index < len(text) and text[index] not in ".#[":
                index += 1
            classes = _attr(node, "class").split()
            if text[start:index] not in classes:
                return False
        elif marker == "[":
            end = text.find("]", index)
            if end < 0:
                raise SelectorError(f"Unclosed attribute selector: {text}")
            if not _attr_selector_match(node, text[index:end + 1]):
                return False
            index = end + 1
        else:
            raise SelectorError(f"Unsupported CSS selector: {text}")
    return True


def _css_match(root, selector):
    parts = [part for part in selector.replace(">", " ").split() if part]
    if not parts:
        return None
    scope = root
    for part in parts:
        found = None
        for node in _nodes(scope):
            if _simple_selector_match(node, part):
                found = node
                break
        if found is None:
            return None
        scope = found
    return scope


def _xpath_match(root, selector):
    text = selector.strip()
    if not text.startswith("//"):
        raise SelectorError(f"Unsupported XPath selector: {selector}")
    body = text[2:]
    predicate = ""
    if "[" in body and body.endswith("]"):
        body, _, predicate = body.partition("[")
        predicate = predicate[:-1].strip()
    tag = body or "*"
    for node in _nodes(root):
        if tag not in ("", "*") and str(node.get("tag") or "") != tag:
            continue
        if predicate.startswith("@"):
            name, _, value = predicate[1:].partition("=")
            if _attr(node, name.strip()) != value.strip().strip("'\""):
                continue
        elif predicate.startswith("text()"):
            _, _, value = predicate.partition("=")
            if _node_text(node) != value.strip().strip("'\""):
                continue
        elif predicate:
            if not _attr_selector_match(node, f"[{predicate}]"):
                continue
        return node
    return None


@dataclass
class FakeBrowser:
    """A small, deterministic browser fixture."""

    page: dict = field(default_factory=lambda: copy.deepcopy(DEFAULT_PAGE))
    clock: float = 0.0
    frame: str = "main"
    selected_tab: int = 0
    clicked: list = field(default_factory=list)
    history: list = field(default_factory=list)
    screenshots: int = 0

    @classmethod
    def from_state(cls, state):
        page = copy.deepcopy(DEFAULT_PAGE)
        if isinstance(state, dict):
            page.update(copy.deepcopy(state))
        return cls(page=page)

    @classmethod
    def from_file(cls, path, base_dir=None):
        return cls.from_state(load_state(path, base_dir))

    @property
    def url(self):
        tabs = self.page.get("tabs") or []
        if 0 <= self.selected_tab < len(tabs):
            return str(tabs[self.selected_tab].get("url") or "")
        return str(self.page.get("url") or "")

    @property
    def title(self):
        tabs = self.page.get("tabs") or []
        if 0 <= self.selected_tab < len(tabs):
            return str(tabs[self.selected_tab].get("title") or "")
        return str(self.page.get("title") or "")

    def _set_current(self, url=None, title=None):
        tabs = self.page.setdefault("tabs", [])
        if 0 <= self.selected_tab < len(tabs):
            if url is not None:
                tabs[self.selected_tab]["url"] = str(url)
            if title is not None:
                tabs[self.selected_tab]["title"] = str(title)
        if url is not None:
            self.page["url"] = str(url)
        if title is not None:
            self.page["title"] = str(title)

    def _dom(self):
        frames = self.page.get("frames") or []
        for frame in frames:
            if str(frame.get("path") or "main") == self.frame:
                if isinstance(frame.get("dom"), dict):
                    return frame["dom"]
        return self.page.get("dom") or {}

    def resolve(self, selector, selector_type="css"):
        """Return the first matching node, or ``None``."""
        selector = str(selector or "").strip()
        kind = str(selector_type or "css").strip().lower()
        root = self._dom()
        if not selector:
            return None
        if kind in ("css", "shadow_css", ""):
            return _css_match(root, selector)
        if kind in ("xpath",):
            return _xpath_match(root, selector)
        if kind in ("shadow_text", "text"):
            for node in _nodes(root):
                if _node_text(node) == selector:
                    return node
            return None
        if kind == "id":
            return _css_match(root, f"#{selector}")
        if kind == "name":
            for node in _nodes(root):
                if _attr(node, "name") == selector:
                    return node
            return None
        if kind == "class_name":
            for node in _nodes(root):
                if selector in _attr(node, "class").split():
                    return node
            return None
        if kind == "tag_name":
            for node in _nodes(root):
                if str(node.get("tag") or "") == selector:
                    return node
            return None
        if kind == "link_text":
            for node in _nodes(root):
                if (str(node.get("tag") or "") == "a"
                        and _node_text(node) == selector):
                    return node
            return None
        if kind == "partial_link_text":
            for node in _nodes(root):
                if (str(node.get("tag") or "") == "a"
                        and selector in _node_text(node)):
                    return node
            return None
        raise SelectorError(f"Unsupported selector type: {selector_type}")

    def open_url(self, url, title=None):
        url = str(url or "").strip()
        if not url:
            raise FakeBrowserError("Open_URL needs a URL.")
        parsed = urlparse(url)
        title = title or (
            (parsed.netloc + parsed.path).strip("/") or url)
        self._set_current(url, title)
        self.frame = "main"
        self.history.append({"action": "Open_URL", "url": url})
        return {"ok": True, "action": "Open_URL", "url": url,
                "title": title}

    def press_element(self, selector, selector_type="css"):
        node = self.resolve(selector, selector_type)
        if node is None:
            return {"ok": False, "action": "Press_Element",
                    "error": f"No element matches {selector!r}."}
        self.clicked.append({"selector": selector, "tag": node.get("tag")})
        self.history.append({
            "action": "Press_Element", "selector": selector})
        target = node.get("navigate") or _attr(node, "href")
        if target:
            url = urljoin(self.url, target)
            self.open_url(url)
        return {"ok": True, "action": "Press_Element",
                "selector": selector, "url": self.url}

    def type_text(self, selector, value, selector_type="css"):
        node = self.resolve(selector, selector_type)
        if node is None:
            return {"ok": False, "action": "Type_Text",
                    "error": f"No element matches {selector!r}."}
        node["value"] = str(value)
        self.history.append({
            "action": "Type_Text", "selector": selector, "value": str(value)})
        return {"ok": True, "action": "Type_Text",
                "selector": selector, "value": str(value)}

    def switch_tab(self, tab):
        tabs = self.page.get("tabs") or []
        index = None
        for number, item in enumerate(tabs):
            if str(item.get("id") or "") == str(tab):
                index = number
                break
        if index is None:
            try:
                index = int(tab)
            except (TypeError, ValueError):
                index = None
        if index is None or not (0 <= index < len(tabs)):
            return {"ok": False, "action": "Switch_Tab",
                    "error": f"There is no tab {tab!r}."}
        self.selected_tab = index
        self.frame = "main"
        self.history.append({"action": "Switch_Tab", "tab": str(tab)})
        return {"ok": True, "action": "Switch_Tab",
                "tab": tabs[index].get("id"), "url": self.url}

    def switch_to_frame(self, path):
        paths = [
            str(frame.get("path") or "main")
            for frame in self.page.get("frames") or []
        ]
        path = str(path or "main")
        if path not in paths:
            return {"ok": False, "action": "Switch_to_Frame",
                    "error": f"There is no frame {path!r}."}
        self.frame = path
        self.history.append({"action": "Switch_to_Frame", "path": path})
        return {"ok": True, "action": "Switch_to_Frame", "path": path}

    def accept_alert(self):
        dialogs = self.page.setdefault("dialogs", [])
        if not dialogs:
            return {"ok": False, "action": "Accept_Alert",
                    "error": "There is no open dialog."}
        dialog = dialogs.pop(0)
        self.history.append({"action": "Accept_Alert",
                             "message": dialog.get("message")})
        return {"ok": True, "action": "Accept_Alert", "dialog": dialog}

    def dismiss_alert(self):
        dialogs = self.page.setdefault("dialogs", [])
        if not dialogs:
            return {"ok": False, "action": "Dismiss_Alert",
                    "error": "There is no open dialog."}
        dialog = dialogs.pop(0)
        self.history.append({"action": "Dismiss_Alert",
                             "message": dialog.get("message")})
        return {"ok": True, "action": "Dismiss_Alert", "dialog": dialog}

    def wait(self, seconds):
        try:
            amount = max(0.0, float(seconds or 0))
        except (TypeError, ValueError):
            amount = 0.0
        self.clock = round(self.clock + amount, 3)
        return {"ok": True, "action": "Wait", "clock": self.clock}

    def download(self, selector=None, filename=None):
        item = {
            "id": f"download-{len(self.page.get('downloads') or []) + 1}",
            "filename": str(filename or "fixture.bin"),
            "bytes": b"fixture-download",
            "selector": str(selector or ""),
        }
        self.page.setdefault("downloads", []).append(item)
        self.history.append({"action": "Download",
                             "filename": item["filename"]})
        return {"ok": True, "action": "Download",
                "bytes": item["bytes"],
                "size": len(item["bytes"]),
                "download": {
                    key: value for key, value in item.items()
                    if key != "bytes"
                }}

    def screenshot(self):
        self.screenshots += 1
        return {"ok": True, "action": "Screenshot",
                "bytes": FIXED_SCREENSHOT, "content_type": "image/png"}

    def perform(self, action, arguments=None):
        """Apply one canonical fake-browser action."""
        arguments = dict(arguments or {})
        name = str(action or "").strip().lower().replace("_", "").replace(
            " ", "")
        selector = arguments.get("selector") or arguments.get("element") or ""
        selector_type = arguments.get("selector_type") or "css"
        if name == "openurl":
            return self.open_url(
                arguments.get("url") or arguments.get("value"),
                arguments.get("title"))
        if name in ("presselement", "click"):
            return self.press_element(selector, selector_type)
        if name in ("typetext", "type", "fill"):
            return self.type_text(
                selector, arguments.get("value", arguments.get("text", "")),
                selector_type)
        if name == "switchtab":
            return self.switch_tab(
                arguments.get("tab") or arguments.get("id")
                or arguments.get("index"))
        if name == "switchtoframe":
            return self.switch_to_frame(
                arguments.get("path") or arguments.get("frame")
                or arguments.get("selector"))
        if name == "acceptalert":
            return self.accept_alert()
        if name == "dismissalert":
            return self.dismiss_alert()
        if name == "wait":
            return self.wait(arguments.get("seconds", 0))
        if name == "download":
            return self.download(selector, arguments.get("filename"))
        if name == "screenshot":
            return self.screenshot()
        raise FakeBrowserError(f"Unsupported fake-browser action: {action}")

    def visible_text(self):
        return _node_text(self._dom())

    def node_attributes(self, selector, selector_type="css"):
        node = self.resolve(selector, selector_type)
        if node is None:
            return None
        return {
            "tag": node.get("tag"),
            "attrs": dict(node.get("attrs") or {}),
            "text": _node_text(node),
            "value": node.get("value"),
        }

    def read(self):
        """Return deterministic browser state for ``browser_read``."""
        return {
            "url": self.url,
            "title": self.title,
            "frame": self.frame,
            "text": self.visible_text(),
            "frames": [dict(frame) for frame in self.page.get("frames") or []],
            "tabs": [dict(tab) for tab in self.page.get("tabs") or []],
            "selected_tab": self.selected_tab,
            "cookies": [
                dict(cookie) for cookie in self.page.get("cookies") or []
            ],
            "dialogs": [
                dict(dialog) for dialog in self.page.get("dialogs") or []
            ],
            "downloads": [
                {
                    **{key: value for key, value in item.items()
                       if key != "bytes"},
                    "size": len(item.get("bytes") or b""),
                }
                for item in self.page.get("downloads") or []
            ],
            "clock": self.clock,
            "history": [dict(item) for item in self.history],
        }

    def as_dict(self):
        return {
            "page": copy.deepcopy(self.page),
            "clock": self.clock,
            "frame": self.frame,
            "selected_tab": self.selected_tab,
            "clicked": copy.deepcopy(self.clicked),
            "history": copy.deepcopy(self.history),
        }
