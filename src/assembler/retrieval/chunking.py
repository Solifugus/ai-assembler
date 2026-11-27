"""Layout-aware chunking of markdown into parent and child chunks.

A document is split at its headings into sections; each section is a parent chunk
carrying its heading path ("Stage 3 > 4. Retrieval > reranking"). Within a section,
paragraphs are grouped into child chunks of a few hundred words, cut at sentence
boundaries when a single paragraph is too long. Fenced code and tables are never split.
Children are what search matches; parents are what the model reads. See
docs/design.md §5.1 and the stage 3 lesson, which compares this with fixed windows and
with embedding-similarity chunking.
"""

import hashlib
import re
from dataclasses import dataclass

from pydantic import BaseModel

PARENT_MAX_CHARS = 6000
CHILD_MAX_CHARS = 1000

HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
FENCE = re.compile(r"^(```|~~~)")
SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


class Document(BaseModel):
    id: str
    path: str
    title: str
    digest: str
    embedded: bool = True  # False from the index when its children carry no embeddings


class Chunk(BaseModel):
    id: str
    document_id: str
    parent_id: str | None  # None marks a parent
    heading: str
    position: int
    text: str


def document_id(path: str) -> str:
    return hashlib.sha1(path.encode()).hexdigest()[:16]


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def document_title(text: str, fallback: str) -> str:
    for line in text.splitlines():
        if m := HEADING.match(line):
            return m.group(2)
    return fallback


@dataclass
class _Section:
    heading: str
    blocks: list[str]


def _sections(text: str, title: str) -> list[_Section]:
    """Splits at headings outside code fences; the heading path is the section's name."""
    sections: list[_Section] = [_Section(title, [])]
    path: list[str] = []
    in_fence = False
    block: list[str] = []
    table = False

    def flush() -> None:
        nonlocal block, table
        if block:
            sections[-1].blocks.append("\n".join(block).strip())
            block = []
        table = False

    for raw in text.splitlines():
        line = raw.rstrip()
        if FENCE.match(line):
            if in_fence:
                block.append(line)
                in_fence = False
                flush()
            else:
                flush()
                in_fence = True
                block.append(line)
            continue
        if in_fence:
            block.append(line)
            continue
        if m := HEADING.match(line):
            flush()
            level, name = len(m.group(1)), m.group(2)
            path = path[: level - 1] + [name]
            sections.append(_Section(" > ".join(path), []))
            continue
        if not line.strip():
            flush()
            continue
        is_table = line.lstrip().startswith("|")
        if block and is_table != table:
            flush()
        table = is_table
        block.append(line)
    flush()
    return [s for s in sections if s.blocks]


def _split_long(block: str, limit: int) -> list[str]:
    """A block over the limit: by sentence for prose, by line for code and tables."""
    if block.startswith(("```", "~~~")) or block.lstrip().startswith("|"):
        parts, current = [], ""
        for line in block.splitlines(keepends=True):
            if current and len(current) + len(line) > limit:
                parts.append(current.rstrip())
                current = ""
            current += line
        return parts + ([current.rstrip()] if current.strip() else [])
    parts, current = [], ""
    for sentence in SENTENCE_END.split(block):
        if current and len(current) + len(sentence) + 1 > limit:
            parts.append(current)
            current = ""
        current = f"{current} {sentence}".strip()
    return parts + ([current] if current else [])


def _group(blocks: list[str], limit: int) -> list[list[str]]:
    """Greedy grouping of consecutive blocks into groups of at most `limit` characters.

    Returns the groups as lists of blocks, so a group can be grouped again at a smaller
    limit without re-splitting its text (which would cut a fenced code block at the
    blank lines inside it).
    """
    groups: list[list[str]] = []
    current: list[str] = []
    size = 0
    for block in blocks:
        pieces = _split_long(block, limit) if len(block) > limit else [block]
        for piece in pieces:
            if current and size + len(piece) + 2 > limit:
                groups.append(current)
                current, size = [], 0
            current.append(piece)
            size += len(piece) + 2
    if current:
        groups.append(current)
    return groups


def chunk_document(
    doc: Document,
    text: str,
    *,
    parent_max: int = PARENT_MAX_CHARS,
    child_max: int = CHILD_MAX_CHARS,
) -> list[Chunk]:
    """Parents before their children, positions in document order, ids deterministic."""
    chunks: list[Chunk] = []

    def make(parent_id: str | None, heading: str, body: str) -> Chunk:
        position = len(chunks)
        chunk = Chunk(
            id=hashlib.sha1(f"{doc.id}:{position}".encode()).hexdigest()[:16],
            document_id=doc.id,
            parent_id=parent_id,
            heading=heading,
            position=position,
            text=body,
        )
        chunks.append(chunk)
        return chunk

    for section in _sections(text, doc.title):
        for parent_blocks in _group(section.blocks, parent_max):
            parent = make(None, section.heading, "\n\n".join(parent_blocks))
            for child_blocks in _group(parent_blocks, child_max):
                make(parent.id, section.heading, "\n\n".join(child_blocks))
    return chunks
