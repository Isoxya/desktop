# -*- coding: utf-8 -*-
"""Page-side recorder and eyedropper code for every frame.

The embedded browser injects this script through a WebKit user script with
``ALL_FRAMES`` so elements inside iframes are reachable too.  A small message
bridge lets the top frame hand the current recorder/eyedropper state down to
frames that load later.
"""

import json

DEFAULT_SELECTOR = "XPath"
HIGHLIGHT_CLASS = "isoxya-highlight"

FRAME_SCRIPT = r"""
(function() {
    if (window.__isoxyaFrameBridge) return;
    window.__isoxyaFrameBridge = true;

    var DEFAULT_METHOD = 'XPath';
    // One token drives the CSS rule and every class mutation below.
    var highlightClass = '__ISOXYA_HIGHLIGHT_CLASS__';
    var currentMode = {recorder: false, eyedropper: false, method: DEFAULT_METHOD,
                       eyedropper_method: DEFAULT_METHOD};
    window.__isoxyaMode = currentMode;
    window.__recorderActive = false;
    window.__recorderBy = DEFAULT_METHOD;
    window.__eyedropperBy = DEFAULT_METHOD;
    window.__eyedropperEnabled = false;

    // Remember the pointer so re-applying the eyedropper mode (after a tab
    // switch, reload, or iframe ready message) can restore its highlight
    // without waiting for the next mouseover.
    var pointerX = null;
    var pointerY = null;
    document.addEventListener('mousemove', function(e) {
        pointerX = e.clientX;
        pointerY = e.clientY;
    }, true);

    function getFramePath() {
        var path = [];
        var win = window;
        var depth = 0;
        while (win && win !== win.parent && depth < 20) {
            var parent = win.parent;
            var index = -1;
            var name = '';
            // Prefer the document's iframe/frame order, which is what the
            // automation drivers use.  Cross-origin parents fall back to the
            // window.frames collection.
            try {
                var frameNodes = parent.document.querySelectorAll('iframe, frame');
                for (var j = 0; j < frameNodes.length; j++) {
                    var frameNode = frameNodes[j];
                    var matches = false;
                    try { matches = frameNode.contentWindow === win; }
                    catch (e) { matches = false; }
                    if (matches) {
                        index = j;
                        name = frameNode.name || frameNode.id || '';
                        break;
                    }
                }
            } catch (e) {}
            if (index < 0) {
                try {
                    for (var k = 0; k < parent.frames.length; k++) {
                        if (parent.frames[k] === win) { index = k; break; }
                    }
                } catch (e) { index = -1; }
            }
            if (index < 0) break;
            if (!name) {
                try {
                    var frameElement = win.frameElement;
                    if (frameElement) name = frameElement.name || frameElement.id || '';
                } catch (e) { name = ''; }
            }
            path.unshift({index: index, name: String(name || '')});
            win = parent;
            depth++;
        }
        return path;
    }

    function postNative(handler, payload) {
        var text = typeof payload === 'string' ? payload : JSON.stringify(payload);
        try {
            if (window.webkit && window.webkit.messageHandlers &&
                window.webkit.messageHandlers[handler]) {
                window.webkit.messageHandlers[handler].postMessage(text);
                return true;
            }
        } catch (e) {}
        if (window.top && window.top !== window) {
            try {
                window.top.postMessage(
                    {__isoxyaNative: {handler: handler, payload: text}}, '*');
            } catch (e) {}
        }
        return false;
    }

    function broadcast(mode) {
        try {
            for (var i = 0; i < window.frames.length; i++) {
                try { window.frames[i].postMessage({__isoxyaMode: mode}, '*'); }
                catch (e) {}
            }
        } catch (e) {}
    }

    function clearHighlight() {
        if (window.__isoxyaLastHovered) {
            try {
                window.__isoxyaLastHovered.classList.remove(highlightClass);
            } catch (e) {}
            window.__isoxyaLastHovered = null;
        }
        try {
            var marked = document.querySelectorAll('.' + highlightClass);
            for (var i = 0; i < marked.length; i++) {
                try { marked[i].classList.remove(highlightClass); } catch (e) {}
            }
        } catch (e) {}
    }

    function highlightAtPointer() {
        if (pointerX === null || pointerY === null) return;
        try {
            var hovered = document.elementFromPoint(pointerX, pointerY);
            if (!hovered || hovered === document.documentElement ||
                hovered === document.body) {
                return;
            }
            clearHighlight();
            window.__isoxyaLastHovered = hovered;
            hovered.classList.add(highlightClass);
        } catch (e) {}
    }

    function applyMode(mode) {
        mode = mode || {};
        var wasRecorder = !!window.__recorderActive;
        var wasEyedropper = !!window.__eyedropperEnabled;
        var flushBeforeSwitch = wasRecorder &&
            (!mode.recorder || (mode.eyedropper && !wasEyedropper));
        if (flushBeforeSwitch) {
            if (mode.flush === false) {
                if (window.__isoxyaRecorderDiscardPending) {
                    try { window.__isoxyaRecorderDiscardPending(); } catch (e) {}
                }
            } else if (window.__recorderFlush) {
                try { window.__recorderFlush(); } catch (e) {}
            }
        }
        currentMode = {
            recorder: !!mode.recorder,
            eyedropper: !!mode.eyedropper,
            method: mode.method || currentMode.method || DEFAULT_METHOD,
            eyedropper_method: mode.eyedropper_method ||
                mode.method || currentMode.eyedropper_method || DEFAULT_METHOD
        };
        window.__isoxyaMode = currentMode;
        window.__recorderActive = currentMode.recorder;
        window.__recorderBy = currentMode.method;
        window.__eyedropperBy = currentMode.eyedropper_method;
        window.__eyedropperEnabled = currentMode.eyedropper;
        if (!currentMode.eyedropper) {
            clearHighlight();
        } else if (window.__isoxyaEnsureEyedropperStyle) {
            try { window.__isoxyaEnsureEyedropperStyle(); } catch (e) {}
            highlightAtPointer();
        }
        if (currentMode.recorder && !wasRecorder &&
            window.__isoxyaRecorderResetScroll) {
            try { window.__isoxyaRecorderResetScroll(); } catch (e) {}
        }
        broadcast(currentMode);
    }
    window.__isoxyaApplyMode = applyMode;

    function getLocator(node, method) {
        if (!node || node.nodeType !== 1) return '';
        var classText = '';
        try {
            classText = node.getAttribute ? (node.getAttribute('class') || '')
                                          : String(node.className || '');
        } catch (e) { classText = ''; }
        if (method === 'ID' && node.id) return node.id;
        if (method === 'Class Name' && classText) return classText.split(' ')[0];
        if (method === 'Name' && node.name) return node.name;
        if (method === 'Tag Name') return node.tagName.toLowerCase();
        if (method === 'CSS Selector') {
            if (node.id) return '#' + node.id;
            var cssPath = node.tagName.toLowerCase();
            if (classText) {
                var cls = classText.trim().replace(/\s+/g, '.');
                if (cls) cssPath += '.' + cls;
            }
            return cssPath;
        }
        if (node.id !== '') return '//*[@id="' + node.id + '"]';
        if (node === document.body) return '/html/body';
        var siblings = node.parentNode ? node.parentNode.childNodes : [];
        var sameTagCount = 0, sameTagIndex = 1;
        var tagName = node.tagName.toLowerCase();
        for (var j = 0; j < siblings.length; j++) {
            var sibling = siblings[j];
            if (sibling.nodeType === 1 && sibling.tagName.toLowerCase() === tagName) {
                sameTagCount++;
                if (sibling === node) sameTagIndex = sameTagCount;
            }
        }
        var path = getLocator(node.parentNode, 'XPath') + '/' + tagName;
        return sameTagCount > 1 ? path + '[' + sameTagIndex + ']' : path;
    }
    window.__isoxyaGetLocator = getLocator;

    if (!window.__isoxyaRecorderInjected) {
        window.__isoxyaRecorderInjected = true;

        var pending = null;
        var lastX = window.scrollX, lastY = window.scrollY, scrollTimer = null;

        function recorderActive() {
            return !!window.__recorderActive && !window.__eyedropperEnabled;
        }

        function flushPending() {
            if (!pending) return;
            var target = pending;
            pending = null;
            if (!recorderActive()) return;
            var locator = getLocator(target, window.__recorderBy);
            if (locator) {
                postNative('recorderHandler', {
                    type: 'type', by: window.__recorderBy, selector: locator,
                    value: target.value || '', flush: true,
                    frame_path: getFramePath()
                });
            }
        }
        window.__recorderFlush = flushPending;
        window.__isoxyaRecorderDiscardPending = function() {
            pending = null;
        };
        window.__isoxyaRecorderResetScroll = function() {
            lastX = window.scrollX;
            lastY = window.scrollY;
        };

        function isToggle(target) {
            return target.type === 'checkbox' || target.type === 'radio';
        }

        document.addEventListener('input', function(e) {
            if (!recorderActive()) return;
            var target = e.target;
            if (!target || !target.tagName) return;
            if (target.tagName.toLowerCase() === 'select' || isToggle(target)) return;
            // File inputs are recorded via mousedown → fileinput, not type.
            if (target.tagName.toLowerCase() === 'input'
                && target.type === 'file') return;
            if (pending && pending !== target) flushPending();
            pending = target;
        }, true);

        document.addEventListener('change', function(e) {
            if (!recorderActive()) return;
            var target = e.target;
            if (!target || !target.tagName) return;
            var locator = getLocator(target, window.__recorderBy);
            if (!locator) return;
            // File inputs are recorded via mousedown → fileinput, not type.
            if (target.tagName.toLowerCase() === 'input'
                && target.type === 'file') return;
            if (target.tagName.toLowerCase() === 'select') {
                flushPending();
                postNative('recorderHandler', {
                    type: 'select', by: window.__recorderBy, selector: locator,
                    value: target.value || '', frame_path: getFramePath()
                });
            } else if (isToggle(target)) {
                if (target.checked) {
                    postNative('recorderHandler', {
                        type: 'check', by: window.__recorderBy,
                        selector: locator, frame_path: getFramePath()
                    });
                }
            } else if (pending === target) {
                flushPending();
            }
        }, true);

        document.addEventListener('mousedown', function(e) {
            if (!recorderActive()) return;
            flushPending();
            var target = e.target;
            if (target && target.tagName === 'INPUT' && target.type === 'file') {
                var locator = getLocator(target, window.__recorderBy);
                if (!locator) return;
                postNative('recorderHandler', {
                    type: 'fileinput', by: window.__recorderBy, selector: locator,
                    frame_path: getFramePath()
                });
                return;
            }
            var locator = getLocator(target, window.__recorderBy);
            if (!locator) return;
            postNative('recorderHandler', {
                type: 'click', by: window.__recorderBy, selector: locator,
                frame_path: getFramePath()
            });
        }, true);

        document.addEventListener('dblclick', function(e) {
            if (!recorderActive()) return;
            flushPending();
            var locator = getLocator(e.target, window.__recorderBy);
            if (!locator) return;
            postNative('recorderHandler', {
                type: 'dblclick', by: window.__recorderBy, selector: locator,
                frame_path: getFramePath()
            });
        }, true);

        document.addEventListener('contextmenu', function(e) {
            if (!recorderActive()) return;
            e.preventDefault();
            flushPending();
            var locator = getLocator(e.target, window.__recorderBy);
            if (!locator) return;
            postNative('recorderHandler', {
                type: 'contextmenu', by: window.__recorderBy, selector: locator,
                frame_path: getFramePath()
            });
        }, true);

        document.addEventListener('mouseover', function(e) {
            if (!recorderActive()) return;
            var target = e.target;
            if (!target || !target.tagName) return;
            var locator = getLocator(target, window.__recorderBy);
            if (!locator) return;
            postNative('recorderHandler', {
                type: 'hover', by: window.__recorderBy, selector: locator,
                frame_path: getFramePath()
            });
        }, true);

        var dragSource = null;
        document.addEventListener('dragstart', function(e) {
            if (!recorderActive()) return;
            var target = e.target;
            if (!target || !target.tagName) return;
            var locator = getLocator(target, window.__recorderBy);
            if (!locator) return;
            dragSource = {
                locator: locator,
                by: window.__recorderBy,
                frame_path: getFramePath()
            };
            postNative('recorderHandler', {
                type: 'dragstart', by: window.__recorderBy, selector: locator,
                frame_path: getFramePath()
            });
        }, true);

        document.addEventListener('drop', function(e) {
            if (!recorderActive()) return;
            e.preventDefault();
            var target = e.target;
            if (!target || !target.tagName) return;
            var locator = getLocator(target, window.__recorderBy);
            if (!locator) return;
            var dragPayload = {
                type: 'drop', by: window.__recorderBy, selector: locator,
                frame_path: getFramePath()
            };
            if (dragSource) {
                dragPayload.drag_source = {
                    selector: dragSource.locator,
                    by: dragSource.by,
                    frame_path: dragSource.frame_path
                };
            }
            postNative('recorderHandler', dragPayload);
            dragSource = null;
        }, true);

        document.addEventListener('keydown', function(e) {
            if (!recorderActive()) return;
            if (['Enter', 'Tab', 'Escape'].indexOf(e.key) === -1) return;
            flushPending();
            var locator = getLocator(e.target, window.__recorderBy);
            if (!locator) return;
            postNative('recorderHandler', {
                type: 'keypress', by: window.__recorderBy, selector: locator,
                key: e.key.toUpperCase(), frame_path: getFramePath()
            });
        }, true);

        window.addEventListener('scroll', function() {
            if (!recorderActive()) return;
            clearTimeout(scrollTimer);
            scrollTimer = setTimeout(function() {
                if (!recorderActive()) return;
                flushPending();
                var dx = Math.round(window.scrollX - lastX);
                var dy = Math.round(window.scrollY - lastY);
                lastX = window.scrollX;
                lastY = window.scrollY;
                if (dx || dy) {
                    postNative('recorderHandler', {
                        type: 'scroll', dx: dx, dy: dy, frame_path: getFramePath()
                    });
                }
            }, 250);
        }, true);
    }

    if (!window.__isoxyaEyedropperInjected) {
        window.__isoxyaEyedropperInjected = true;

        function ensureStyle() {
            if (document.getElementById('__isoxya_style')) return;
            var parent = document.head || document.documentElement;
            if (!parent) {
                // Capture can be armed at COMMITTED, before the parser has
                // created <head>.  Retry once the document is ready.
                document.addEventListener(
                    'DOMContentLoaded', ensureStyle, { once: true });
                return;
            }
            var style = document.createElement('style');
            style.id = '__isoxya_style';
            style.textContent = '.' + highlightClass + ' {' +
                'outline: 3px solid #3584e4 !important;' +
                'background-color: rgba(53, 132, 228, 0.2) !important;' +
                'cursor: crosshair !important;' +
                '}';
            parent.appendChild(style);
        }
        window.__isoxyaEnsureEyedropperStyle = ensureStyle;
        try { ensureStyle(); } catch (e) {}

        document.addEventListener('mouseover', function(e) {
            if (!window.__eyedropperEnabled) return;
            e.stopPropagation();
            clearHighlight();
            window.__isoxyaLastHovered = e.target;
            try { e.target.classList.add(highlightClass); } catch (err) {}
        }, true);

        document.addEventListener('mouseout', function(e) {
            if (!window.__eyedropperEnabled) return;
            e.stopPropagation();
            if (e.target) {
                try { e.target.classList.remove(highlightClass); } catch (err) {}
            }
        }, true);

        document.addEventListener('click', function(e) {
            if (!window.__eyedropperEnabled) return;
            e.preventDefault();
            e.stopPropagation();
            var element = e.target;
            try { element.classList.remove(highlightClass); } catch (err) {}
            var method = window.__eyedropperBy || DEFAULT_METHOD;
            var locator = getLocator(element, method);
            window.__eyedropperEnabled = false;
            if (locator) {
                postNative('xpathHandler', {
                    locator: locator, by: method, frame_path: getFramePath()
                });
            }
        }, true);
    }

    window.addEventListener('message', function(event) {
        var data = event.data;
        if (!data || typeof data !== 'object') return;
        if (data.__isoxyaMode) {
            if (event.source !== window.parent && event.source !== window.top) return;
            applyMode(data.__isoxyaMode);
            return;
        }
        if (data.__isoxyaReady) {
            applyMode(currentMode);
            return;
        }
        if (data.__isoxyaNative) {
            var native = data.__isoxyaNative;
            if (native && native.handler) postNative(native.handler, native.payload);
        }
    }, false);

    if (window.parent && window.parent !== window) {
        try { window.parent.postMessage({__isoxyaReady: true}, '*'); } catch (e) {}
    }
})();
""".replace("__ISOXYA_HIGHLIGHT_CLASS__", HIGHLIGHT_CLASS)


NETWORK_IDLE_SCRIPT = r"""
(function() {
    if (window.__wsNetworkIdle) return;
    var state = window.__wsNetworkIdle = {
        pending: 0,
        last: Date.now(),
        events: 0
    };
    function begin() {
        state.pending += 1;
        state.events += 1;
        state.last = Date.now();
    }
    function end() {
        state.pending = Math.max(0, state.pending - 1);
        state.events += 1;
        state.last = Date.now();
    }

    var originalFetch = window.fetch;
    if (typeof originalFetch === 'function') {
        window.fetch = function() {
            begin();
            var promise;
            try {
                promise = originalFetch.apply(this, arguments);
            } catch (error) {
                end();
                throw error;
            }
            if (promise && typeof promise.then === 'function') {
                promise.then(end, end);
            } else {
                end();
            }
            return promise;
        };
    }

    var XHR = window.XMLHttpRequest;
    if (XHR && XHR.prototype && !XHR.prototype.__wsNetworkPatched) {
        XHR.prototype.__wsNetworkPatched = true;
        var originalSend = XHR.prototype.send;
        XHR.prototype.send = function() {
            begin();
            var finished = false;
            var xhr = this;
            function finish() {
                if (finished) return;
                finished = true;
                end();
            }
            try {
                xhr.addEventListener('loadend', finish);
                xhr.addEventListener('error', finish);
                xhr.addEventListener('abort', finish);
                xhr.addEventListener('timeout', finish);
            } catch (error) {}
            try {
                return originalSend.apply(this, arguments);
            } catch (error) {
                finish();
                throw error;
            }
        };
    }
})();
"""


def apply_mode_js(recorder, eyedropper, method=DEFAULT_SELECTOR, flush=True,
                  eyedropper_method=None):
    """JavaScript that updates the mode in the top frame and its children."""
    picker_method = eyedropper_method or method or DEFAULT_SELECTOR
    return "".join([
        # The user script normally installs this bridge before the page loads.
        # If that hook was unavailable, at least keep the top frame working.
        "if (!window.__isoxyaApplyMode) {",
        FRAME_SCRIPT,
        "}\n",
        "if (window.__isoxyaApplyMode) {",
        " window.__isoxyaApplyMode({",
        f"recorder: {'true' if recorder else 'false'}, ",
        f"eyedropper: {'true' if eyedropper else 'false'}, ",
        f"method: {json.dumps(str(method or DEFAULT_SELECTOR))}, ",
        f"eyedropper_method: {json.dumps(str(picker_method))}, ",
        f"flush: {'true' if flush else 'false'}",
        "}); }",
    ])
