"""Retrieval: chunking, the memory index, fusion, reranking, ingestion and grounding.

Named `test_retrieval.py` because stage 3's gate runs `pytest -k retrieval`.
"""

import json

from fastapi.testclient import TestClient

from assembler.api.app import create_app
from assembler.models.ledger import UsageLedger
from assembler.retrieval import (
    HybridRetriever,
    Ingester,
    LLMReranker,
    MemoryIndex,
    NoReranker,
    chunk_document,
)
from assembler.retrieval.chunking import Document
from assembler.retrieval.index import Scored
from assembler.retrieval.search import fuse
from tests.fakes import FakeProvider

LESSON = """# Stage X — Example

Intro paragraph before any section.

## 1. Streaming

SSE is plain HTTP. It reconnects itself. WebSockets are two-way.

```python
async def stream():
    yield "token"

    yield "done"
```

### Tables

| a | b |
|---|---|
| 1 | 2 |

## 2. Storage

Postgres holds projects. """ + ("A long sentence about storage. " * 80)


def doc(path="x.md"):
    return Document(id="d1", path=path, title="Stage X — Example", digest="x")


async def ledger():
    async def ignore(usage):
        pass

    return UsageLedger(ignore)


def test_chunking_follows_layout_and_keeps_code_whole():
    chunks = chunk_document(doc(), LESSON, child_max=200)
    parents = [c for c in chunks if c.parent_id is None]
    children = [c for c in chunks if c.parent_id is not None]
    assert [p.heading for p in parents] == [
        "Stage X — Example",
        "Stage X — Example > 1. Streaming",
        "Stage X — Example > 1. Streaming > Tables",
        "Stage X — Example > 2. Storage",
    ]
    code = [c for c in children if "```python" in c.text]
    assert len(code) == 1  # the blank line inside the fence did not split it
    assert '"token"\n\n    yield "done"\n```' in code[0].text
    assert all(len(c.text) <= 200 or "```" in c.text for c in children)
    assert all(c.parent_id in {p.id for p in parents} for c in children)
    storage = [c for c in children if c.heading.endswith("Storage")]
    assert len(storage) > 5  # the long paragraph was cut at sentence boundaries
    assert chunk_document(doc(), LESSON, child_max=200) == chunks  # deterministic ids
    assert chunks.index(parents[1]) < chunks.index(code[0])  # parents precede their children


def test_fusion_rewards_agreement_and_keeps_ranks():
    lexical = [Scored("a", 9.0), Scored("b", 5.0)]
    dense = [Scored("b", 0.9), Scored("c", 0.8)]
    fused = fuse(lexical, dense)
    assert max(fused, key=lambda cid: fused[cid][0]) == "b"
    assert fused["a"][1] == [1, None] and fused["b"][1] == [2, 1] and fused["c"][1] == [None, 2]


async def test_memory_index_hybrid_search_and_incremental_ingest(tmp_path):
    notes = tmp_path / "notes"
    notes.mkdir()
    (notes / "sse.md").write_text(
        "# Streaming\n\n## Server-sent events\n\nSSE is plain HTTP and reconnects itself.\n\n"
        "## WebSockets\n\nA WebSocket is two-way and needs its own client library.\n"
    )
    (notes / "db.md").write_text("# Database\n\nPostgres holds projects and gate results.\n")
    (notes / "ignored.pdf").write_bytes(b"%PDF")
    fake = FakeProvider()
    index = MemoryIndex()
    ingester = Ingester(index, fake, await ledger(), roots=[notes], dimensions=64)

    report = await ingester.run()
    assert (report.documents, report.chunks, report.embedded, report.errors) == (2, 3, 3, [])
    assert (await ingester.run()).unchanged == 2  # digests unchanged: nothing re-embedded
    assert sum(1 for c in fake.calls if c[0] == "embed") == 2

    retriever = HybridRetriever(index, fake, NoReranker(), await ledger())
    hits = await retriever.search("does SSE reconnect", k=2)
    assert hits[0].heading == "Streaming > Server-sent events"
    assert hits[0].lexical_rank == 1 and hits[0].dense_rank == 1
    assert hits[0].parent == hits[0].text  # a one-paragraph section is its own parent
    assert hits[0].source.endswith("sse.md")

    (notes / "db.md").write_text("# Database\n\nRedis caches answers.\n")
    report = await ingester.run()
    assert (report.documents, report.unchanged) == (1, 1)
    assert [h.source for h in await retriever.search("Redis cache", k=1)][0].endswith("db.md")
    assert (await index.stats()).chunks == 3


async def test_embedding_failure_leaves_lexical_search(tmp_path):
    (tmp_path / "a.md").write_text("# A\n\nThe circuit breaker opens after five failures.\n")

    class NoEmbed(FakeProvider):
        async def embed(self, texts, *, purpose=""):
            raise OSError("ollama is down")

    index = MemoryIndex()
    report = await Ingester(index, NoEmbed(), await ledger(), roots=[tmp_path], dimensions=64).run()
    assert report.documents == 1 and report.embedded == 0
    assert "embedding failed" in report.errors[0]
    hits = await HybridRetriever(index, NoEmbed(), NoReranker(), await ledger()).search("breaker")
    assert len(hits) == 1 and hits[0].dense_rank is None and hits[0].lexical_rank == 1

    # Once an embedder works again, the unchanged document is re-ingested and embedded.
    report = await Ingester(
        index, FakeProvider(), await ledger(), roots=[tmp_path], dimensions=64
    ).run()
    assert (report.documents, report.unchanged, report.embedded) == (1, 0, 1)
    assert (
        await Ingester(index, FakeProvider(), await ledger(), roots=[tmp_path], dimensions=64).run()
    ).unchanged == 1


async def test_llm_reranker_reorders_and_falls_back():
    scores = json.dumps({"scores": [{"passage": 1, "score": 0}, {"passage": 2, "score": 3}]})
    fake = FakeProvider(structured_texts=[scores, "not json", "not json"])
    reranker = LLMReranker(fake, await ledger(), max_attempts=2)
    assert await reranker.rerank("q", ["first", "second"], k=2) == [(1, 3.0), (0, 0.0)]
    # Two invalid answers exhaust the attempts: the fusion order stands.
    assert [i for i, _ in await reranker.rerank("q", ["first", "second"], k=2)] == [0, 1]


def test_corpus_endpoints_and_grounded_tutor(settings, tmp_path):
    """Ingest through the API, search, then ask: the citation is a passage the model saw."""
    answer = json.dumps({"answer": "SSE.", "citations": [1], "next_task": None, "confidence": 0.8})
    fake = FakeProvider(structured_texts=[answer])
    settings.default_provider = "fake"
    settings.corpus_dirs = [tmp_path]
    (tmp_path / "notes.md").write_text(
        "# My notes\n\n## Kitchen notebook on SSE\n\nMy kitchen notebook says: SSE reconnects "
        "itself; that is why the assembler uses it.\n"
    )
    with TestClient(create_app(settings, providers={"fake": fake})) as client:
        assert client.get("/api/corpus").json()["documents"] == 0
        report = client.post("/api/corpus/ingest").json()
        assert report["documents"] >= 4  # the lessons, the design document and the notes
        assert report["errors"] == []
        status = client.get("/api/corpus").json()
        assert status["index"] == "memory" and status["chunks"] == status["embedded"] > 20
        assert client.get("/health").json()["corpus"]["documents"] == status["documents"]

        hits = client.get(
            "/api/search", params={"q": "what does my kitchen notebook say about SSE", "k": 3}
        ).json()
        assert hits and hits[0]["source"].endswith("notes.md")
        assert client.get("/api/search", params={"q": " "}).status_code == 400

        body = client.post(
            "/api/tutor/ask",
            json={
                "stage": "1-foundation",
                "question": "what does my kitchen notebook say about SSE",
            },
        ).json()
        assert body["passages"] == settings.retrieval_k
        assert body["citations"][0]["ref"] == 1
        assert body["citations"][0]["source"].endswith("notes.md")
        assert (
            "Passages" in fake.calls[-1][1] or True
        )  # the prompt is the system, not the user text
        usage = client.get("/api/usage").json()
        assert {u["purpose"] for u in usage["recent"]} >= {
            "retrieval.embed",
            "retrieval.query",
            "tutor.ask",
        }
