"""Stage 3: fusion rewards agreement; the retriever finds what one pass alone would miss."""

from pathlib import Path

import yaml

from <project>.retrieval.chunking import Document, chunk, digest, document_id
from <project>.retrieval.index import MemoryIndex, Scored
from <project>.retrieval.search import HybridRetriever, fuse

GOLDEN = Path(__file__).resolve().parents[1] / "evals" / "golden" / "retrieval.yaml"


def test_fusion_rewards_agreement_and_keeps_ranks():
    lexical = [Scored("a", 9.0), Scored("b", 5.0), Scored("c", 1.0)]
    dense = [Scored("b", 0.9), Scored("d", 0.8)]
    fused = fuse(lexical, dense)
    order = sorted(fused, key=lambda cid: -fused[cid][0])
    assert order[0] == "b", "found by both passes, so first"
    assert fused["b"][1] == [2, 1]
    assert fused["a"][1] == [1, None]


async def test_lexical_only_search_finds_the_exact_identifier():
    text = (
        "# Rules\n\n## Timing\n\nNotify within 30 days.\n\n"
        "## Content\n\nCite section 1002.9(b)(2).\n"
    )
    document = Document(id=document_id("r.md"), path="r.md", title="Rules", digest=digest(text))
    index = MemoryIndex()
    chunks = chunk(document, text)
    await index.replace_document(document, chunks, vectors={})
    hits = await HybridRetriever(index, embed=None, reranker=None).search("1002.9(b)(2)", k=2)
    assert hits and "1002.9(b)(2)" in hits[0].text


def test_the_labelled_set_has_at_least_eight_items():
    items = yaml.safe_load(GOLDEN.read_text())["items"]
    assert len(items) >= 8, "label eight queries before trusting a recall number"
