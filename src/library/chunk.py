"""Splits Markdown into passages and sections."""

import re
from collections.abc import Iterator
from dataclasses import dataclass

from .config import PASSAGE_CHARS

HEADING = re.compile(r"(#{1,6})\s+(\S.*)")
FENCE = re.compile(r"\s*(```|~~~)")


@dataclass(frozen=True)
class Passage:
    heading: str
    text: str


def _lines(markdown: str) -> Iterator[tuple[str, re.Match[str] | None, bool]]:
    """Yield each line with its heading match and whether it is inside code."""
    fence = None
    for line in markdown.splitlines():
        mark = FENCE.match(line)
        if mark and fence in (None, mark[1]):
            fence = None if fence else mark[1]
            yield line, None, True
        else:
            yield line, None if fence else HEADING.match(line), fence is not None


def _blocks(markdown: str) -> Iterator[tuple[str, str | None]]:
    """Yield paragraphs, whole code blocks and headings. For a heading the
    second value is its title."""
    block: list[str] = []
    for line, heading, in_code in _lines(markdown):
        if heading or (not line.strip() and not in_code):
            if block:
                yield "\n".join(block), None
                block = []
            if heading:
                yield line.strip(), heading[2].strip()
        else:
            block.append(line)
    if block:
        yield "\n".join(block), None


def _split(block: str, limit: int) -> Iterator[str]:
    """Cut a long block at line breaks, then spaces, then anywhere."""
    while len(block) > limit:
        cut = block.rfind("\n", 1, limit + 1)
        if cut < 1:
            cut = block.rfind(" ", 1, limit + 1)
        if cut < 1:
            yield block[:limit]
            block = block[limit:]
        else:
            yield block[:cut]
            block = block[cut + 1 :]
    if block:
        yield block


def passages(markdown: str, heading: str = "", limit: int = PASSAGE_CHARS) -> list[Passage]:
    """Split one page or section. `heading` is the one in force where it starts."""
    result: list[Passage] = []
    current = ""

    def flush() -> None:
        nonlocal current
        if current.strip():
            result.append(Passage(heading, current))
        current = ""

    for block, title in _blocks(markdown):
        if title is not None:
            flush()
            heading = title
        for part in _split(block, limit):
            if current and len(current) + 2 + len(part) > limit:
                flush()
            current = f"{current}\n\n{part}" if current else part
    flush()
    return result


def sections(markdown: str) -> list[tuple[str, str]]:
    """Split a book at level 1 and 2 headings into (title, Markdown) pairs."""
    result: list[tuple[str, list[str]]] = [("", [])]
    for line, heading, _ in _lines(markdown):
        if heading and len(heading[1]) <= 2:
            result.append((heading[2].strip(), []))
        result[-1][1].append(line)
    joined = ((title, "\n".join(lines).strip()) for title, lines in result)
    return [(title, text) for title, text in joined if text]
