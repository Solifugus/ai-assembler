"""Layout-aware chunking into parent and child chunks.

Stage 3, task "Chunk the corpus by layout, then by meaning" (lesson 3, §4). Headings
are the author's own statement of where a topic starts and ends, so split there first:
each section is a **parent** chunk carrying its heading path. Within a section, group
paragraphs into **child** chunks of a few hundred words, cut at sentence boundaries when
a paragraph is too long; never split a fenced code block or a table. Children are what
search matches (small, specific); parents are what the model reads (whole, in context).
Fixed-size windows split code in half and cross topics; embedding-similarity "semantic"
splitting is the refinement to measure against this baseline, once retrieval is
measured (next task).

To write: `chunk(document, text)` returns parents followed by their children, ids
stable for the same text (hash the document id, the heading path and the position), so
re-ingesting an unchanged document produces the same chunks.
"""

import hashlib

from pydantic import BaseModel

PARENT_MAX_CHARS = 6000
CHILD_MAX_CHARS = 1000


class Document(BaseModel):
    id: str
    path: str
    title: str
    digest: str


class Chunk(BaseModel):
    id: str
    document_id: str
    parent_id: str | None  # None marks a parent
    heading: str  # the heading path: "Part 1002 > § 1002.9 > (a)(2)"
    position: int
    text: str


def document_id(path: str) -> str:
    return hashlib.sha1(path.encode()).hexdigest()[:16]


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def chunk(document: Document, text: str) -> list[Chunk]:
    """Parents by heading, children by paragraph group; code and tables stay whole."""
    raise NotImplementedError("stage 3: split at headings, then group paragraphs")
