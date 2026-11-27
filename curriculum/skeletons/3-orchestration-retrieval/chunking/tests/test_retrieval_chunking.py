"""Stage 3: chunks follow the layout and keep code whole."""

from <project>.retrieval.chunking import Document, chunk, digest, document_id

TEXT = """# Title

Intro paragraph.

## Section one

First paragraph of one. Second sentence.

```python
def code():
    return "stays whole"
```

## Section two

Only paragraph of two.
"""


def make_document() -> Document:
    return Document(id=document_id("doc.md"), path="doc.md", title="Title", digest=digest(TEXT))


def test_headings_make_parents_and_paragraphs_make_children():
    chunks = chunk(make_document(), TEXT)
    parents = [c for c in chunks if c.parent_id is None]
    children = [c for c in chunks if c.parent_id is not None]
    assert len(parents) >= 3, "the title section and two subsections"
    assert any("Section one" in p.heading for p in parents)
    assert children, "children are what search matches"
    parent_ids = {p.id for p in parents}
    assert all(c.parent_id in parent_ids for c in children), "every child names its parent"


def test_fenced_code_is_never_split():
    chunks = chunk(make_document(), TEXT)
    holders = [c for c in chunks if "def code" in c.text]
    assert holders and all('return "stays whole"' in c.text for c in holders)


def test_ids_are_stable_for_the_same_text():
    first = [c.id for c in chunk(make_document(), TEXT)]
    second = [c.id for c in chunk(make_document(), TEXT)]
    assert first == second
