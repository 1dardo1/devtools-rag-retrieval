"""Tell, line by line, which lines of a Markdown document are fenced code.

A fence's meaning depends on what holds it: a list item or a quote ends it, and an
HTML block hides it. So the containers are tracked as CommonMark describes them.
Retrieval ADR 0009 lists where this differs from CommonMark.
"""

import re
from dataclasses import dataclass
from enum import Enum, auto

_QUOTE = re.compile(r" {0,3}> ?")
_ITEM = re.compile(r"(?P<indent> {0,3})(?P<marker>[-+*]|\d{1,9}[.)])(?P<gap> +|$)")
_THEMATIC = re.compile(r" {0,3}([-*_]) *(?:\1 *){2,}$")
_UNDERLINE = re.compile(r" {0,3}(?:=+|-+) *$")
_ATX = re.compile(r" {0,3}#{1,6}(?: |$)")

# A fence where CommonMark puts one, once the containers are taken off the line.
_OPENING = re.compile(r" {0,3}(?P<fence>`{3,}(?=[^`]*$)|~{3,})")
_CLOSING = re.compile(r" {0,3}(?P<fence>`{3,}|~{3,}) *$")

# A fence indented four or more, as under an MkDocs admonition. CommonMark reads
# indented code there, so any quote and list markers are accepted before it.
_INDENTED_OPENING = re.compile(
    r" {4,}(?P<markers>(?:(?:>|(?:[-*+]|\d{1,9}[.)]) ) *)*)"
    r"(?P<fence>`{3,}(?=[^`]*$)|~{3,})"
)
_INDENTED_CLOSING = re.compile(r" {4,}(?P<markers>(?:> *)*)(?P<fence>`{3,}|~{3,}) *$")

# Deeper nesting is read as text, so one crafted line cannot stall the reader.
_MAX_DEPTH = 32

# The HTML blocks that run up to an explicit end: how each starts and ends.
_HTML_BLOCKS = tuple(
    (re.compile(rf" {{0,3}}{start}", re.IGNORECASE), re.compile(end, re.IGNORECASE))
    for start, end in (
        (r"<!--", r"-->"),
        (
            r"<(?:pre|script|style|textarea)(?: |>|$)",
            r"</(?:pre|script|style|textarea)>",
        ),
        (r"<\?", r"\?>"),
        (r"<!\[CDATA\[", r"\]\]>"),
        (r"<![a-z]", r">"),
    )
)


class Line(Enum):
    """What a line is, as far as cutting the document goes."""

    OPENS_CODE = auto()
    CODE = auto()
    CLOSES_CODE = auto()
    HTML = auto()
    TEXT = auto()


@dataclass(slots=True)
class _Container:
    """A quote, or a list item whose content starts `width` columns in."""

    width: int = 0  # 0 means a quote
    is_empty: bool = False  # an item with no content yet ends at a blank line


@dataclass(frozen=True, slots=True)
class _Fence:
    """The fence that is open."""

    marker: str
    depth: int  # how many containers hold it
    column: int | None = None  # set only for a fence indented four or more
    quotes: int = 0


class MarkdownStructure:
    """Reads a document one line at a time. One instance per document."""

    def __init__(self) -> None:
        """Start outside any block."""
        self._containers: list[_Container] = []
        self._fence: _Fence | None = None
        self._html_end: re.Pattern[str] | None = None
        self._html_depth = 0
        self._is_paragraph = False

    @property
    def is_in_code(self) -> bool:
        """Whether a fence is still open."""
        return self._fence is not None

    def read(self, line: str) -> tuple[bool, Line]:
        """Say what the line is, and whether an open fence ended just before it."""
        expanded = line.expandtabs(4)
        matched, position = self._continued(expanded)
        rest = expanded[position:]
        ended = False

        if self._fence:
            if matched >= self._fence.depth and not _has_left(self._fence, rest):
                if not _closes(self._fence, rest):
                    self._is_paragraph = self._is_paragraph and bool(rest.strip())
                    return False, Line.CODE
                self._fence = None
                return False, Line.CLOSES_CODE
            self._fence = None
            ended = True

        if self._html_end:
            if matched >= self._html_depth:
                if self._html_end.search(rest):
                    self._html_end = None
                return ended, Line.HTML
            self._html_end = None

        return ended, self._start(expanded, matched, position)

    def _continued(self, line: str) -> tuple[int, int]:
        """Count the open containers the line stays in, and where that leaves it."""
        position = 0
        for count, container in enumerate(self._containers):
            rest = line[position:]
            if not container.width:
                quote = _QUOTE.match(rest)
                if not quote:
                    return count, position
                position += quote.end()
            elif not rest.strip():
                if container.is_empty:
                    return count, position
                position = len(line)
            elif _indent(rest) >= container.width:
                container.is_empty = False
                position += container.width
            else:
                return count, position
        return len(self._containers), position

    def _start(self, line: str, matched: int, position: int) -> Line:
        """Read a line that is not inside a fence or an HTML block."""
        opened: list[_Container] = []
        while True:
            rest = line[position:]
            if matched + len(opened) >= _MAX_DEPTH:
                break
            if quote := _QUOTE.match(rest):
                opened.append(_Container())
                position += quote.end()
                continue
            item = None if _THEMATIC.match(rest) else _ITEM.match(rest)
            if not item:
                break
            content = rest[item.end() :]
            # Only some list items may interrupt a paragraph.
            interrupts = self._is_paragraph and not opened
            if interrupts and matched == len(self._containers):
                number = item["marker"][:-1]
                if not content or (number and int(number) != 1):
                    break
            gap = len(item["gap"])
            width = len(item["indent"]) + len(item["marker"])
            width += gap if content and gap <= 4 else 1
            opened.append(_Container(width, is_empty=not content))
            position += width

        is_lazy = (
            not opened
            and matched < len(self._containers)
            and self._is_paragraph
            and bool(rest.strip())
            and not _interrupts_a_paragraph(rest)
        )
        if not is_lazy and (opened or matched < len(self._containers)):
            self._containers[matched:] = opened
            self._is_paragraph = False
        return self._classify(rest, is_lazy=is_lazy)

    def _classify(self, rest: str, *, is_lazy: bool) -> Line:
        """Read what is left of a line once its containers are taken off."""
        depth = len(self._containers)
        if opening := _OPENING.match(rest):
            self._fence = _Fence(opening["fence"], depth)
        elif opening := _INDENTED_OPENING.match(rest):
            self._fence = _Fence(
                opening["fence"],
                depth,
                column=opening.start("fence"),
                quotes=opening["markers"].count(">"),
            )
        if self._fence:
            # Indented under a paragraph, CommonMark reads the line as more of it.
            self._is_paragraph = self._is_paragraph and self._fence.column is not None
            return Line.OPENS_CODE

        for start, end in _HTML_BLOCKS:
            if start.match(rest):
                self._is_paragraph = False
                if not end.search(rest):
                    self._html_end = end
                    self._html_depth = depth
                return Line.HTML

        is_indented_code = _indent(rest) >= 4 and not self._is_paragraph
        self._is_paragraph = not (
            not rest.strip()
            or is_indented_code
            or _ATX.match(rest)
            or _THEMATIC.match(rest)
            or (self._is_paragraph and not is_lazy and _UNDERLINE.match(rest))
        )
        return Line.TEXT


def _indent(text: str) -> int:
    return len(text) - len(text.lstrip(" "))


def _has_left(fence: _Fence, rest: str) -> bool:
    """Whether an indented fence's indented region is over."""
    return fence.column is not None and bool(rest.strip()) and _indent(rest) < 4


def _closes(fence: _Fence, rest: str) -> bool:
    if fence.column is None:
        closing = _CLOSING.match(rest)
    else:
        closing = _INDENTED_CLOSING.match(rest)
        if closing and (
            closing["markers"].count(">") != fence.quotes
            or closing.start("fence") > fence.column + 3
        ):
            return False
    return closing is not None and closing["fence"].startswith(fence.marker)


def _interrupts_a_paragraph(rest: str) -> bool:
    return any(
        pattern.match(rest)
        for pattern in (_OPENING, _ATX, _THEMATIC, *(s for s, _ in _HTML_BLOCKS))
    )
