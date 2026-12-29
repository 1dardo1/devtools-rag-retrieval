"""The `Chunker` port over Markdown: split by structure, code blocks whole.

Retrieval ADR 0009.
"""

import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass

from rag_retrieval.infrastructure.markdown_structure import Line, MarkdownStructure

_HEADING = re.compile(r" {0,3}(?P<marks>#{1,6})(?:[ \t]+(?P<title>.*))?$")
# The path is repeated in every chunk of its section, so each title is bounded.
_MAX_TITLE_CHARACTERS = 100


@dataclass(frozen=True, slots=True)
class _Block:
    """A run of lines that belongs together."""

    text: str
    is_code: bool = False


@dataclass(frozen=True, slots=True)
class _Section:
    """What stands under one heading, with the titles that lead to it."""

    path: str
    blocks: Sequence[_Block]


class MarkdownChunker:
    """Cuts Markdown into chunks that never split a fenced code block."""

    def __init__(self, max_characters: int = 1500) -> None:
        """Set the size a chunk aims to stay within, heading path included."""
        if max_characters <= 0:
            message = "max_characters must be positive"
            raise ValueError(message)
        self._max_characters = max_characters

    def split(self, text: str) -> Sequence[str]:
        """Return the chunks in order, none for blank text."""
        lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        return [chunk for section in _sections(lines) for chunk in self._pack(section)]

    def _pack(self, section: _Section) -> Iterator[str]:
        """Join a section's neighbouring blocks into chunks up to the limit."""
        prefix = f"{section.path}\n\n" if section.path else ""
        room = self._max_characters - len(prefix)
        blocks = [piece for block in section.blocks for piece in _cut(block, room)]
        if not blocks:
            if section.path:
                yield section.path
            return
        body = ""
        for index, block in enumerate(blocks):
            needed = block.text
            following = blocks[index + 1] if index + 1 < len(blocks) else None
            if following is not None and following.is_code and not block.is_code:
                # Keep the sentence introducing an example with it, if they fit.
                pair = f"{block.text}\n\n{following.text}"
                if len(pair) <= room:
                    needed = pair
            if body and len(body) + 2 + len(needed) > room:
                yield prefix + body
                body = ""
            body = f"{body}\n\n{block.text}" if body else block.text
        yield prefix + body


def _cut(block: _Block, room: int) -> Iterator[_Block]:
    """Cut a long block of prose at line ends. Code is never cut."""
    if block.is_code or len(block.text) <= room:
        yield block
        return
    piece: list[str] = []
    for line in block.text.split("\n"):
        if piece and len("\n".join([*piece, line])) > room:
            yield _Block("\n".join(piece))
            piece = []
        piece.append(line)
    yield _Block("\n".join(piece))


def _title(text: str) -> str:
    """Return a heading's text without its closing `#`s, cut if very long."""
    title = text.strip()
    # Not a regular expression: a search for the closing run is quadratic.
    before = title.rstrip("#")
    if not before or before.endswith((" ", "\t")):
        title = before.rstrip(" \t")
    return title[:_MAX_TITLE_CHARACTERS].rstrip()


def _sections(lines: Sequence[str]) -> Iterator[_Section]:
    """Read the lines into blocks, grouped under their headings."""
    headings: list[tuple[int, str]] = []
    blocks: list[_Block] = []
    pending: list[str] = []
    structure = MarkdownStructure()

    def path() -> str:
        return " > ".join(title for _, title in headings if title)

    def end_block(*, is_code: bool = False) -> None:
        if pending:
            blocks.append(_Block("\n".join(pending).rstrip(), is_code))
            pending.clear()

    for line in lines:
        ended, kind = structure.read(line)
        if ended:
            end_block(is_code=True)
        if kind is Line.OPENS_CODE:
            end_block()
            pending.append(line)
        elif kind is Line.CODE:
            pending.append(line)
        elif kind is Line.CLOSES_CODE:
            pending.append(line)
            end_block(is_code=True)
        elif kind is Line.TEXT and (heading := _HEADING.match(line)):
            end_block()
            level = len(heading["marks"])
            # A heading with nothing under it, and no subheading, keeps its title.
            if blocks or (headings and headings[-1][0] >= level):
                yield _Section(path(), tuple(blocks))
                blocks.clear()
            while headings and headings[-1][0] >= level:
                headings.pop()
            headings.append((level, _title(heading["title"] or "")))
        elif line.strip():
            pending.append(line)
        else:
            end_block()
    end_block(is_code=structure.is_in_code)
    if blocks or headings:
        yield _Section(path(), tuple(blocks))
