# -*- coding: utf-8 -*-
"""Small Markdown renderer for the text of AI chat messages.

The chat renders each block as Pango markup instead of pulling in a browser or
a full Markdown widget.  This is not a complete CommonMark implementation: it
covers the block and inline forms models use in practice, keeps code blocks
monospace, and always escapes the original text before adding any markup.
"""

import re

from isoxya.app.logging import get_logger

LOG = get_logger("ui.ai.markdown")


_ESCAPABLE = set("\\`*_{}[]()#+-.!~>|")

_FENCE_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})\s*([\w+.-]*)\s*$")
_HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*$")
_UL_RE = re.compile(r"^(\s*)[-+*]\s+(.*)$")
_OL_RE = re.compile(r"^(\s*)(\d{1,9})[.)]\s+(.*)$")
_BLOCKQUOTE_RE = re.compile(r"^\s{0,3}>\s?(.*)$")
_RULE_RE = re.compile(
    r"^\s{0,3}(?:(?:\*\s*){3,}|(?:-\s*){3,}|(?:_\s*){3,})$")
_SETEXT_RE = re.compile(r"^\s{0,3}(=+|-+)\s*$")
_TABLE_SEPARATOR_RE = re.compile(
    r"^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$")
_LINK_RE = re.compile(
    r"\[([^\]]*)\]\(\s*([^)\s]+)(?:\s+\"[^\"]*\")?\s*\)")
_IMAGE_RE = re.compile(
    r"!\[([^\]]*)\]\(\s*([^)\s]+)(?:\s+\"[^\"]*\")?\s*\)")
_ANGLE_LINK_RE = re.compile(r"<((?:https?://|mailto:)[^>\s]+)>", re.I)
_BARE_URL_RE = re.compile(r"(?:https?://|www\.)[^\s<>]+", re.I)
_SAFE_URL_RE = re.compile(r"^(?:https?://|mailto:)", re.I)
_TASK_RE = re.compile(r"^\[([ xX])\]\s+(.*)$")
_TRAILING_URL_PUNCTUATION = ".,;:!?"
# Every character or prefix that ``_inline`` treats specially.  Text between
# two of these needs no work, so the scanner jumps straight to the next one.
_SPECIAL_RE = re.compile(r"[\\`!\[<>&*_~]|https?://|www\.", re.I)


def _escape(text):
    """Escape text for Pango markup without changing whitespace."""
    return (str(text)
            .replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;"))


def _link_markup(label, url, depth):
    """Render a link, leaving unsafe schemes as readable text."""
    url = str(url or "").strip()
    label = label or url
    # A link whose label is its URL must not be parsed as another bare link.
    if label == url:
        rendered = _escape(label)
    else:
        rendered = _inline(label, depth + 1)
    href = url
    if url.lower().startswith("www."):
        href = "https://" + url
    if _SAFE_URL_RE.match(href):
        return '<a href="%s">%s</a>' % (
            _escape(href).replace('"', "&quot;"), rendered)
    if url and url != label:
        return rendered + _escape(" (%s)" % url)
    return rendered


def _trim_url(url):
    """Drop sentence punctuation that was not part of a bare URL."""
    while url and url[-1] in _TRAILING_URL_PUNCTUATION:
        url = url[:-1]
    while url.endswith(")") and url.count("(") < url.count(")"):
        url = url[:-1]
    return url


def _inline(text, depth=0):
    """Render inline Markdown while escaping everything else."""
    if not text:
        return ""
    if depth > 8:
        return _escape(text)

    out = []
    index = 0
    length = len(text)
    while index < length:
        special = _SPECIAL_RE.search(text, index)
        if special is None:
            out.append(text[index:])
            break
        if special.start() > index:
            out.append(text[index:special.start()])
            index = special.start()
        char = text[index]

        # A backslash makes the next Markdown punctuation character literal.
        if (char == "\\" and index + 1 < length
                and text[index + 1] in _ESCAPABLE):
            out.append(_escape(text[index + 1]))
            index += 2
            continue

        # Code spans.  The number of backticks has to match exactly.
        if char == "`":
            end_of_run = index
            while end_of_run < length and text[end_of_run] == "`":
                end_of_run += 1
            marker = text[index:end_of_run]
            closing = text.find(marker, end_of_run)
            if closing >= 0:
                code = text[end_of_run:closing]
                if (len(code) > 2 and code.startswith(" ")
                        and code.endswith(" ")):
                    code = code[1:-1]
                out.append('<span font_family="monospace">%s</span>'
                           % _escape(code))
                index = closing + len(marker)
                continue
            out.append(_escape(marker))
            index = end_of_run
            continue

        # Images are shown as links: the chat has no image renderer.
        if (char == "!" and index + 1 < length
                and text[index + 1] == "["):
            match = _IMAGE_RE.match(text, index)
            if match:
                out.append(_link_markup(
                    match.group(1) or match.group(2), match.group(2), depth))
                index = match.end()
                continue

        if char == "[":
            match = _LINK_RE.match(text, index)
            if match:
                out.append(_link_markup(
                    match.group(1), match.group(2), depth))
                index = match.end()
                continue

        if char == "<":
            match = _ANGLE_LINK_RE.match(text, index)
            if match:
                out.append(_link_markup(
                    match.group(1), match.group(1), depth))
                index = match.end()
                continue

        # Bold and italic together.
        if text.startswith("***", index) or text.startswith("___", index):
            marker = text[index:index + 3]
            if (marker == "___" and index > 0
                    and text[index - 1].isalnum()):
                out.append(_escape(marker))
                index += 3
                continue
            closing = text.find(marker, index + 3)
            if closing >= index + 4:
                out.append("<b><i>%s</i></b>" % _inline(
                    text[index + 3:closing], depth + 1))
                index = closing + 3
                continue

        # Bold.  Underscore emphasis inside a word stays literal.
        if text.startswith("**", index) or text.startswith("__", index):
            marker = text[index:index + 2]
            if (marker == "__" and index > 0
                    and text[index - 1].isalnum()):
                out.append(_escape(marker))
                index += 2
                continue
            closing = text.find(marker, index + 2)
            if closing >= index + 3:
                out.append("<b>%s</b>" % _inline(
                    text[index + 2:closing], depth + 1))
                index = closing + 2
                continue

        # Strikethrough.
        if text.startswith("~~", index):
            closing = text.find("~~", index + 2)
            if closing >= index + 3:
                out.append("<s>%s</s>" % _inline(
                    text[index + 2:closing], depth + 1))
                index = closing + 2
                continue

        # Italic.  Keep underscores inside identifiers literal.
        if char in "*_":
            if (char == "_"
                    and ((index > 0 and text[index - 1].isalnum())
                         or (index + 1 < length
                             and text[index + 1].isalnum()))):
                out.append(_escape(char))
                index += 1
                continue
            closing = text.find(char, index + 1)
            if (closing >= index + 2
                    and not text[index + 1].isspace()
                    and not text[closing - 1].isspace()):
                out.append("<i>%s</i>" % _inline(
                    text[index + 1:closing], depth + 1))
                index = closing + 1
                continue

        # Bare links, including the common www. form.
        if (text[index:index + 4].lower() == "http"
                or text[index:index + 4].lower() == "www."):
            match = _BARE_URL_RE.match(text, index)
            if match:
                url = _trim_url(match.group(0))
                if url:
                    out.append(_link_markup(url, url, depth))
                    index += len(url)
                    continue

        out.append(_escape(char))
        index += 1
    return "".join(out)


def _code_block(lines):
    if not lines:
        return '<span font_family="monospace">\u00a0</span>'
    rendered = [_escape(line) if line else "\u00a0" for line in lines]
    return ('<span font_family="monospace">%s</span>'
            % "\n".join(rendered))


def _heading_markup(level, content):
    content = re.sub(r"\s+#+\s*$", "", content.strip())
    inner = _inline(content)
    attributes = []
    if level == 1:
        attributes.append('size="x-large"')
    elif level == 2:
        attributes.append('size="large"')
    if level <= 6:
        attributes.append('weight="bold"')
    if not attributes:
        return inner
    return '<span %s>%s</span>' % (" ".join(attributes), inner)


def _looks_like_table(lines, index):
    return (index + 1 < len(lines)
            and "|" in lines[index]
            and bool(_TABLE_SEPARATOR_RE.match(lines[index + 1])))


def _table_cells(line):
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|") and not line.endswith("\\|"):
        line = line[:-1]

    # Pipes inside code spans are part of the cell, not separators.
    cells = []
    current = []
    index = 0
    in_code = False
    code_marker = ""
    while index < len(line):
        char = line[index]
        if (char == "\\" and not in_code and index + 1 < len(line)
                and line[index + 1] == "|"):
            current.append("|")
            index += 2
            continue
        if char == "`":
            end = index
            while end < len(line) and line[end] == "`":
                end += 1
            marker = line[index:end]
            if not in_code:
                in_code = True
                code_marker = marker
            elif marker == code_marker:
                in_code = False
            current.append(marker)
            index = end
            continue
        if char == "|" and not in_code:
            cells.append("".join(current).strip())
            current = []
            index += 1
            continue
        current.append(char)
        index += 1
    cells.append("".join(current).strip())
    return cells


def _plain_width(text):
    """Approximate the rendered width of a table cell for padding."""
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"`+([^`]*)`+", r"\1", text)
    text = re.sub(r"[*_~]", "", text)
    return len(text)


def _cell_alignment(cell):
    cell = cell.strip()
    if cell.startswith(":") and cell.endswith(":"):
        return "center"
    if cell.endswith(":"):
        return "right"
    return "left"


def _table_data(lines, index):
    header = _table_cells(lines[index])
    alignments = [
        _cell_alignment(cell) for cell in _table_cells(lines[index + 1])]
    rows = []
    next_index = index + 2
    while (next_index < len(lines) and lines[next_index].strip()
           and "|" in lines[next_index]):
        rows.append(_table_cells(lines[next_index]))
        next_index += 1

    columns = max([len(header), len(alignments)]
                  + [len(row) for row in rows])
    header += [""] * (columns - len(header))
    alignments += ["left"] * (columns - len(alignments))
    rows = [row + [""] * (columns - len(row)) for row in rows]
    return {
        "header": header,
        "alignments": alignments,
        "rows": rows,
    }, next_index


def table_column_widths(table, target_chars=48, minimum=6, maximum=32):
    """Choose character widths for a table's columns from its contents.

    A fixed width per cell makes every column the same size regardless of its
    content.  These widths keep short columns compact, give long columns more
    of the table, and keep the result near the width of a normal message.  A
    table with many columns can still be wider than the target; the chat
    scrolls it sideways.
    """
    header = table["header"]
    rows = table["rows"]
    weights = []
    for column in range(len(header)):
        widest = max(
            _plain_width(row[column]) for row in [header] + rows)
        weights.append(min(maximum, max(minimum, widest)))

    total = sum(weights)
    if not total:
        return [minimum] * len(weights)
    if total > target_chars:
        return weights

    scaled = [
        max(minimum, min(maximum, int(round(
            weight * target_chars / total))))
        for weight in weights
    ]
    difference = target_chars - sum(scaled)
    if difference:
        widest = max(range(len(scaled)), key=lambda column: weights[column])
        scaled[widest] = max(minimum, min(maximum, scaled[widest] + difference))
    return scaled


def _table_markup(data):
    header = data["header"]
    rows = data["rows"]
    alignments = data["alignments"]
    all_rows = [header] + rows
    widths = []
    for column in range(len(header)):
        widths.append(max(3, max(
            _plain_width(row[column]) for row in all_rows)))

    def render_cell(cell, column, bold=False):
        rendered = _inline(cell)
        if bold:
            rendered = "<b>%s</b>" % rendered
        padding = max(0, widths[column] - _plain_width(cell))
        alignment = alignments[column]
        if alignment == "right":
            return " " * padding + rendered
        if alignment == "center":
            left = padding // 2
            return " " * left + rendered + " " * (padding - left)
        return rendered + " " * padding

    def render_row(row, bold=False):
        return " | ".join(
            render_cell(cell, column, bold)
            for column, cell in enumerate(row))

    table_lines = [render_row(header, bold=True)]
    table_lines.append(" | ".join("-" * width for width in widths))
    table_lines.extend(render_row(row) for row in rows)
    return ('<span font_family="monospace">%s</span>'
            % "\n".join(table_lines))


def _list_markup(lines, index):
    items = []
    while index < len(lines):
        unordered = _UL_RE.match(lines[index])
        ordered = None if unordered else _OL_RE.match(lines[index])
        if unordered is None and ordered is None:
            break
        if unordered is not None:
            indent = unordered.group(1).replace("\t", "    ")
            content = unordered.group(2)
            bullet = "• "
            task = _TASK_RE.match(content)
            if task:
                bullet = "☑ " if task.group(1).lower() == "x" else "☐ "
                content = task.group(2)
        else:
            indent = ordered.group(1).replace("\t", "    ")
            content = ordered.group(3)
            bullet = "%s. " % ordered.group(2)
        items.append(indent + bullet + _inline(content))
        index += 1

        # A wrapped item continues on indented lines.  A nested list item is
        # left for the next pass so it keeps its own marker and indentation.
        while (index < len(lines) and lines[index].strip()
               and lines[index][0] in " \t"
               and not _UL_RE.match(lines[index])
               and not _OL_RE.match(lines[index])):
            items.append("  " + _inline(lines[index].strip()))
            index += 1
    return "\n".join(items), index


def inline_markup(text):
    """Render one line of inline Markdown as Pango markup."""
    return _inline(text)


def markdown_blocks(text):
    """Yield ``("markup", str)`` and ``("table", data)`` blocks."""
    text = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    index = 0

    while index < len(lines):
        line = lines[index]
        if not line.strip():
            index += 1
            continue

        fence = _FENCE_RE.match(line)
        if fence:
            marker = fence.group(1)
            code_lines = []
            index += 1
            while index < len(lines):
                closing = _FENCE_RE.match(lines[index])
                if (closing is not None
                        and closing.group(1)[0] == marker[0]
                        and len(closing.group(1)) >= len(marker)
                        and not closing.group(2)):
                    index += 1
                    break
                code_lines.append(lines[index])
                index += 1
            yield "markup", _code_block(code_lines)
            continue

        if _RULE_RE.match(line):
            yield "markup", (
                '<span foreground="#888888">────────────────</span>')
            index += 1
            continue

        heading = _HEADING_RE.match(line)
        if heading:
            yield "markup", _heading_markup(
                len(heading.group(1)), heading.group(2))
            index += 1
            continue

        if index + 1 < len(lines):
            underline = _SETEXT_RE.match(lines[index + 1])
            if underline is not None and line.strip():
                level = 1 if underline.group(1)[0] == "=" else 2
                yield "markup", _heading_markup(level, line)
                index += 2
                continue

        if _looks_like_table(lines, index):
            table, index = _table_data(lines, index)
            yield "table", table
            continue

        if _BLOCKQUOTE_RE.match(line):
            quoted = []
            while (index < len(lines)
                   and _BLOCKQUOTE_RE.match(lines[index])):
                quoted.append(
                    '<span foreground="#888888">│</span> '
                    + _inline(_BLOCKQUOTE_RE.match(lines[index]).group(1)))
                index += 1
            yield "markup", "\n".join(quoted)
            continue

        if _UL_RE.match(line) or _OL_RE.match(line):
            listing, index = _list_markup(lines, index)
            yield "markup", listing
            continue

        paragraph = [line]
        index += 1
        while (index < len(lines) and lines[index].strip()
               and not _FENCE_RE.match(lines[index])
               and not _HEADING_RE.match(lines[index])
               and not _RULE_RE.match(lines[index])
               and not _BLOCKQUOTE_RE.match(lines[index])
               and not _UL_RE.match(lines[index])
               and not _OL_RE.match(lines[index])
               and not _looks_like_table(lines, index)):
            paragraph.append(lines[index])
            index += 1
        yield "markup", _inline("\n".join(paragraph))


def to_pango_markup(text):
    """Return Pango markup for a Markdown message."""
    blocks = []
    for kind, block in markdown_blocks(text):
        blocks.append(_table_markup(block) if kind == "table" else block)
    return "\n\n".join(blocks)


def set_label_markup(label, text):
    """Put Markdown on a Gtk.Label, falling back to plain text on error."""
    try:
        label.set_markup(to_pango_markup(text))
    except Exception as exc:
        LOG.warning("Could not render AI message markup: %s", exc)
        label.set_text(str(text or ""))
