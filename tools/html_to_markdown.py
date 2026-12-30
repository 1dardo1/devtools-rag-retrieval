"""Turn the content of a documentation page into Markdown, code blocks whole.

The standard library only. It reads the generators the corpus's sites use; it is
not a general converter.
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from html.parser import HTMLParser


def _words(names: str) -> frozenset[str]:
    return frozenset(names.split())


_VOID = _words("area base br col embed hr img input link meta source track wbr")
# What is not the page's text.
_SKIPPED_TAGS = _words("button footer nav noscript script select style svg template")
_SKIPPED_CLASSES = _words(
    # Permalinks, line numbers, edit links and every client's signatures.
    "headerlink sl-anchor-link sr-only linenos ln lnt md-source-file "
    "api-signatures-foldout api-signatures-details api-methods-tab-content"
)
_HEADINGS = {f"h{level}": "#" * level for level in range(1, 7)}
_BLOCKS = frozenset(_HEADINGS) | _words(
    "article aside blockquote dd details div dl dt figure figcaption li main ol p "
    "pre section summary table tbody td th thead tr ul starlight-tabs"
)
# A start tag that ends an open one of these, up to the elements that hold them:
# minified pages leave the end tags out.
_ENDS = {
    "li": (frozenset({"li"}), frozenset({"ul", "ol"})),
    "tr": (frozenset({"tr"}), frozenset({"table"})),
    "td": (frozenset({"td", "th"}), frozenset({"tr", "table"})),
    "th": (frozenset({"td", "th"}), frozenset({"tr", "table"})),
}
_LANGUAGE = re.compile(r"(?:^|\s)(?:language|highlight)-([\w#+.-]+)")
# Stands for a `<br>` while the other white space is collapsed.
_BREAK = "\x00"


class ContentNotFoundError(ValueError):
    """The page has no element of the name asked for."""


@dataclass
class _Node:
    tag: str
    attributes: dict[str, str] = field(default_factory=dict)
    children: list[_Node | str] = field(default_factory=list)

    def descendants(self) -> Iterator[_Node]:
        for child in self.children:
            if isinstance(child, _Node):
                yield child
                yield from child.descendants()

    def is_skipped(self) -> bool:
        classes = self.attributes.get("class", "").split()
        return self.tag in _SKIPPED_TAGS or not _SKIPPED_CLASSES.isdisjoint(classes)


class _Tree(HTMLParser):
    """Build the tree of a page."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = _Node("")
        self._open = [self.root]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _ENDS:
            self._close(*_ENDS[tag])
        if tag in _BLOCKS and self._open[-1].tag == "p":
            self._open.pop()
        node = _Node(tag, {name: value or "" for name, value in attrs})
        self._open[-1].children.append(node)
        if tag not in _VOID:
            self._open.append(node)

    def handle_endtag(self, tag: str) -> None:
        for index in range(len(self._open) - 1, 0, -1):
            if self._open[index].tag == tag:
                del self._open[index:]
                return

    def handle_data(self, data: str) -> None:
        self._open[-1].children.append(data)

    def _close(self, tags: frozenset[str], holders: frozenset[str]) -> None:
        for index in range(len(self._open) - 1, 0, -1):
            if self._open[index].tag in holders:
                return
            if self._open[index].tag in tags:
                del self._open[index:]
                return


def to_markdown(
    html: str,
    root: tuple[str, str],
    dropped_languages: frozenset[str] = frozenset(),
) -> str:
    """Convert the first element with this tag and this class or id.

    Code blocks in one of `dropped_languages` are left out: some sites repeat
    every example once per client library.
    """
    tree = _Tree()
    tree.feed(html)
    tree.close()
    tag, name = root
    for node in tree.root.descendants():
        names = [
            node.attributes.get("id"),
            *node.attributes.get("class", "").split(),
        ]
        if node.tag == tag and name in names:
            blocks = _Renderer(dropped_languages).blocks(node, "")
            return "\n\n".join(blocks) + "\n"
    msg = f"the page has no <{tag}> named {name!r}"
    raise ContentNotFoundError(msg)


@dataclass(frozen=True)
class _Renderer:
    dropped: frozenset[str]

    def blocks(self, node: _Node, language: str) -> list[str]:
        """Return the Markdown blocks of a node's content."""
        language = _language(node) or language
        found: list[str] = []
        text: list[str] = []

        def flush() -> None:
            if line := _collapse("".join(text)):
                found.append(line)
            text.clear()

        for child in node.children:
            if isinstance(child, str):
                text.append(child)
            elif child.is_skipped():
                continue
            elif _is_block(child):
                flush()
                found.extend(self._block(child, language))
            else:
                text.append(_inline(child))
        flush()
        return found

    def _block(self, node: _Node, language: str) -> list[str]:
        if node.tag == "pre":
            return self._code(node, language)
        if node.tag in _HEADINGS:
            title = _collapse(_inline(node))
            return [f"{_HEADINGS[node.tag]} {title}"] if title else []
        if node.tag in ("ul", "ol"):
            return self._list(node, language)
        # A table that holds code only numbers its lines.
        if node.tag == "table" and all(n.tag != "pre" for n in node.descendants()):
            return _table(node)
        return self.blocks(node, language)

    def _code(self, node: _Node, language: str) -> list[str]:
        inner = (found for n in node.descendants() if (found := _language(n)))
        language = _language(node) or next(inner, language)
        code = _raw(node).strip("\n").rstrip()
        if not code or language in self.dropped:
            return []
        runs = [len(run) for run in re.findall(r"`{3,}", code)]
        fence = "`" * max([2, *runs]) + "`" if runs else "```"
        return [f"{fence}{language}\n{code}\n{fence}"]

    def _list(self, node: _Node, language: str) -> list[str]:
        """Write the items. Their code blocks are not indented, to stay whole."""
        found: list[str] = []
        lines: list[str] = []
        items = [c for c in node.children if isinstance(c, _Node) and c.tag == "li"]
        for number, item in enumerate(items, start=1):
            mark = f"{number}." if node.tag == "ol" else "-"
            for index, block in enumerate(self.blocks(item, language)):
                if block.startswith("```"):
                    if lines:
                        found.append("\n".join(lines))
                        lines = []
                    found.append(block)
                else:
                    lines.append(f"{mark} {block}" if index == 0 else block)
        if lines:
            found.append("\n".join(lines))
        return found


def _is_block(node: _Node) -> bool:
    return node.tag in _BLOCKS or any(n.tag == "pre" for n in node.descendants())


def _language(node: _Node) -> str:
    found = _LANGUAGE.search(node.attributes.get("class", ""))
    return found[1].lower() if found else ""


def _collapse(text: str) -> str:
    lines = (" ".join(line.split()) for line in text.split(_BREAK))
    return "\n".join(line for line in lines if line)


def _raw(node: _Node) -> str:
    """Return the text as written, for code."""
    return "".join(
        child
        if isinstance(child, str)
        else "\n"
        if child.tag == "br"
        else ""
        if child.is_skipped()
        else _raw(child)
        for child in node.children
    )


def _inline(node: _Node) -> str:
    if node.tag == "br":
        return _BREAK
    text = "".join(
        child
        if isinstance(child, str)
        else ""
        if child.is_skipped()
        else _inline(child)
        for child in node.children
    )
    if node.tag == "code" and text.strip():
        return f"`{text.strip()}`"
    return text


def _table(node: _Node) -> list[str]:
    rows: list[str] = []
    for row in (n for n in node.descendants() if n.tag == "tr"):
        cells = [
            _collapse(_inline(cell)).replace("\n", " ").replace("|", "\\|")
            for cell in row.children
            if isinstance(cell, _Node) and cell.tag in ("td", "th")
        ]
        rows.append(f"| {' | '.join(cells)} |")
        if len(rows) == 1:
            rows.append(f"|{' --- |' * len(cells)}")
    return ["\n".join(rows)] if rows else []
