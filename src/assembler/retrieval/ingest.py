"""Ingestion: the corpus on disk into the chunk index, incrementally.

The lessons and the design document are always in the corpus; configured notes
directories are added. A document is re-chunked only when its content digest changed,
and documents that disappeared are removed. Child chunks are embedded through a
provider in batches; when embedding fails the document is still indexed and searched
lexically, and the failure is counted in the report. See docs/design.md §5.1 and §7.
"""

import asyncio
import time
from collections.abc import Awaitable, Callable
from pathlib import Path

from pydantic import BaseModel, Field

from assembler import log
from assembler.models.ledger import UsageLedger
from assembler.models.provider import NotSupportedError, Provider, ProviderError
from assembler.retrieval.chunking import (
    Chunk,
    Document,
    chunk_document,
    digest,
    document_id,
    document_title,
)
from assembler.retrieval.index import ChunkIndex

logger = log.get(__name__)

SUFFIXES = {".md", ".txt"}
EMBED_BATCH = 32


class IngestReport(BaseModel):
    documents: int = 0  # new or changed documents indexed
    unchanged: int = 0
    removed: int = 0
    chunks: int = 0  # child chunks written
    embedded: int = 0
    errors: list[str] = Field(default_factory=list)
    seconds: float = 0.0


Publish = Callable[..., Awaitable[None]]


class Ingester:
    def __init__(
        self,
        index: ChunkIndex,
        embedder: Provider | None,
        ledger: UsageLedger,
        *,
        roots: list[Path],
        dimensions: int,
        publish: Publish | None = None,
    ) -> None:
        self.index = index
        self.embedder = embedder
        self._ledger = ledger
        self._roots = roots
        self._dimensions = dimensions
        self._publish = publish
        self._lock = asyncio.Lock()

    def sources(self) -> list[Path]:
        """Every markdown and text file under the roots, each root a file or a directory."""
        found: set[Path] = set()
        for root in self._roots:
            if root.is_file():
                found.add(root.resolve())
            elif root.is_dir():
                found.update(
                    p.resolve() for p in root.rglob("*") if p.is_file() and p.suffix in SUFFIXES
                )
        return sorted(found)

    async def _embed(self, chunks: list[Chunk]) -> tuple[dict[str, list[float]], str | None]:
        children = [c for c in chunks if c.parent_id is not None]
        if self.embedder is None or not children:
            return {}, None
        vectors: dict[str, list[float]] = {}
        for start in range(0, len(children), EMBED_BATCH):
            batch = children[start : start + EMBED_BATCH]
            try:
                embedded, usage = await self.embedder.embed(
                    [f"{c.heading}\n{c.text}" for c in batch], purpose="retrieval.embed"
                )
            except (NotSupportedError, ProviderError, OSError) as e:
                return vectors, f"embedding failed: {e}"
            await self._ledger.record(usage)
            for c, v in zip(batch, embedded, strict=True):
                if len(v) != self._dimensions:
                    return vectors, (
                        f"embedding has {len(v)} dimensions, the index has {self._dimensions}"
                    )
                vectors[c.id] = v
        return vectors, None

    async def run(self) -> IngestReport:
        async with self._lock:
            return await self._run()

    async def _run(self) -> IngestReport:
        started = time.perf_counter()
        report = IngestReport()
        existing = {d.path: d for d in await self.index.documents()}
        paths = await asyncio.to_thread(self.sources)
        seen: set[str] = set()
        for path in paths:
            key = str(path)
            seen.add(key)
            try:
                text = await asyncio.to_thread(path.read_text, encoding="utf-8")
            except (OSError, UnicodeDecodeError) as e:
                report.errors.append(f"{key}: {e}")
                continue
            doc = Document(
                id=document_id(key),
                path=key,
                title=document_title(text, path.stem),
                digest=digest(text),
            )
            old = existing.get(key)
            # Unchanged text is skipped, unless its embedding failed last time and an
            # embedder is available now: then it is worth another try.
            if old and old.digest == doc.digest and (old.embedded or self.embedder is None):
                report.unchanged += 1
                continue
            chunks = chunk_document(doc, text)
            vectors, error = await self._embed(chunks)
            if error:
                report.errors.append(f"{key}: {error}")
                logger.error("ingest %s: %s (indexed for lexical search only)", path.name, error)
            await self.index.replace_document(doc, chunks, vectors)
            children = sum(1 for c in chunks if c.parent_id is not None)
            report.documents += 1
            report.chunks += children
            report.embedded += len(vectors)
            if self._publish:
                await self._publish(
                    "corpus.document",
                    payload={"path": key, "chunks": children, "embedded": len(vectors)},
                )
        for key, doc in existing.items():
            if key not in seen:
                await self.index.delete_document(doc.id)
                report.removed += 1
        report.seconds = round(time.perf_counter() - started, 3)
        logger.info(
            "corpus ingested: %d changed, %d unchanged, %d removed, %d chunks, %d embedded, "
            "%d errors in %.1fs",
            report.documents,
            report.unchanged,
            report.removed,
            report.chunks,
            report.embedded,
            len(report.errors),
            report.seconds,
        )
        if self._publish:
            await self._publish("corpus.ingested", payload=report.model_dump())
        return report
