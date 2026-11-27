"""The service layer: one object that owns every component.

The HTTP routes, the MCP tools and the CLI are thin shells over `Assembler`, so there
is one truth per process and each operation (create a project, run a gate, run the
pipeline, ask the tutor) is written once. See docs/design.md §5.
"""

import asyncio
import time
from collections import deque
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from pydantic import BaseModel, Field

from assembler import __version__, log
from assembler.api.events import Event, EventBus
from assembler.cache import Cache, CacheStats, MemoryCache, RedisCache, cache_key
from assembler.db import Database
from assembler.evals.suite import EvalSuite, percentile
from assembler.models import Provider, Usage, build_providers
from assembler.models.ledger import UsageLedger
from assembler.models.resilience import ResilientProvider
from assembler.models.router import RouterProvider
from assembler.observability import Telemetry, Trace
from assembler.pipeline.gates import CheckResult, GateResult, run_gate
from assembler.pipeline.graph import PipelineRunner, RunStatus
from assembler.pipeline.projects import (
    MemoryProjectStore,
    PostgresProjectStore,
    Project,
    ProjectCreate,
    ProjectStore,
)
from assembler.pipeline.scaffold import ScaffoldReport, scaffold
from assembler.pipeline.stages import Curriculum, Stage, load_curriculum, read_lesson
from assembler.retrieval import (
    ChunkIndex,
    CorpusStatus,
    CrossEncoderReranker,
    Hit,
    HybridRetriever,
    Ingester,
    IngestReport,
    LLMReranker,
    MemoryIndex,
    NoReranker,
    PostgresIndex,
    Reranker,
)
from assembler.safeguards import BreakerState, CircuitBreaker
from assembler.settings import ROOT, Settings
from assembler.tutor import Tutor, TutorAnswer

logger = log.get(__name__)


class Health(BaseModel):
    status: str = "ok"
    version: str = __version__
    stages: int
    subscribers: int
    store: str
    corpus: CorpusStatus | None = None
    cache: CacheStats | None = None
    providers: dict[str, BreakerState] = {}
    tracing: str = "in-process"
    started: datetime | None


class RequestRecord(BaseModel):
    """One tutor request as the caller saw it: the whole operation, not one model call."""

    purpose: str
    ok: bool
    latency_ms: float
    cached: str | None = None
    time: datetime = Field(default_factory=lambda: datetime.now(UTC))


class LatencyStats(BaseModel):
    count: int
    p50_ms: float
    p95_ms: float
    mean_ms: float


class Budget(BaseModel):
    name: str
    value: float | None
    limit: float
    unit: str
    within: bool | None = Field(description="None until there is something to measure")


class OperationsReport(BaseModel):
    """Cost, latency and availability against the budgets, over this process's lifetime."""

    since: datetime | None
    questions: int = Field(description="Tutor asks and explains, cached or not")
    cached: int
    failed: int
    cost_usd: float = Field(description="What the questions cost: tutor and retrieval calls")
    cost_per_question_usd: float | None
    latency: dict[str, LatencyStats]
    availability: float | None
    budgets: list[Budget]


class Readiness(BaseModel):
    ready: bool
    store: str
    cache: str


class ModelInfo(BaseModel):
    name: str
    model: str
    default: bool


QUESTION_PURPOSES = frozenset(
    {"tutor.ask", "tutor.explain", "tutor.coach", "retrieval.query", "retrieval.rerank"}
)


class Assembler:
    def __init__(self, settings: Settings, providers: dict[str, Provider] | None = None) -> None:
        self.settings = settings
        self.curriculum: Curriculum = load_curriculum(settings.curriculum)
        self.bus = EventBus()
        self.ledger = UsageLedger(self._on_usage)
        self.telemetry = Telemetry(
            store_size=settings.trace_store_size,
            otlp_endpoint=settings.otlp_endpoint,
            otlp_headers=settings.otlp_headers,
        )
        self._requests: deque[RequestRecord] = deque(maxlen=10000)
        raw = providers if providers is not None else build_providers(settings)
        # Every provider sits behind a timeout and its own circuit breaker.
        self.breakers = {
            name: CircuitBreaker(
                name,
                failure_threshold=settings.breaker_failures,
                reset_seconds=settings.breaker_reset_seconds,
            )
            for name in raw
        }
        self.providers: dict[str, Provider] = {
            name: ResilientProvider(
                p, self.breakers[name], settings.provider_timeout_seconds, self.telemetry
            )
            for name, p in raw.items()
        }
        # The router is a third provider over two of the real ones, when both exist.
        small, large = settings.router_small, settings.router_large
        if small in self.providers and large in self.providers and small != large:
            self.providers["auto"] = RouterProvider(
                self.providers[small],
                self.providers[large],
                confidence=settings.router_confidence,
                long_prompt_tokens=settings.router_long_prompt_tokens,
                publish=self.publish,
            )
        self.default_provider = (
            settings.default_provider
            if settings.default_provider in self.providers
            else next(iter(self.providers))
        )
        self.tutor = Tutor(
            self.providers,
            self.default_provider,
            self.curriculum,
            settings.lessons_root,
            self.ledger,
            max_attempts=settings.structured_max_attempts,
            passages=settings.retrieval_k,
        )
        self.db: Database | None = None
        self.store: ProjectStore = MemoryProjectStore(self.curriculum)
        self.store_kind = "memory"
        self.runner: PipelineRunner | None = None
        self.index: ChunkIndex = MemoryIndex()
        self.cache: Cache | None = None if settings.cache == "off" else MemoryCache()
        self.cache_kind = settings.cache if settings.cache == "off" else "memory"
        self.retriever: HybridRetriever | None = None
        self.ingester: Ingester | None = None
        self._ingest_task: asyncio.Task | None = None
        self._corpus: CorpusStatus | None = None
        self._cache_stats: CacheStats | None = None
        self.evals = EvalSuite(self, settings.evals_dir)
        self.started: datetime | None = None

    # ---- retrieval wiring ----------------------------------------------------------

    def embedder(self) -> Provider | None:
        """The provider that embeds; None when it is not configured, which leaves lexical search."""
        provider = self.providers.get(self.settings.embed_provider)
        if provider is None:
            logger.warning(
                "embed provider %s is not available; retrieval is lexical only",
                self.settings.embed_provider,
            )
        return provider

    def reranker(self) -> Reranker:
        match self.settings.reranker:
            case "none":
                return NoReranker()
            case "cross-encoder":
                return CrossEncoderReranker(self.settings.cross_encoder_model)
            case _:
                name = self.settings.rerank_provider or self.default_provider
                return LLMReranker(
                    self.providers.get(name, self.providers[self.default_provider]), self.ledger
                )

    def corpus_roots(self) -> list[Path]:
        root = self.settings.lessons_root
        always = [root / "docs" / "lessons", ROOT / "docs" / "design.md", ROOT / "README.md"]
        return always + list(self.settings.corpus_dirs)

    # ---- lifecycle -----------------------------------------------------------------

    async def start(self) -> None:
        if self.started is not None:
            return
        checkpointer: BaseCheckpointSaver = InMemorySaver()
        if self.settings.store == "postgres":
            db = Database(
                self.settings.database_url,
                self.settings.migrations_dir,
                schema=self.settings.database_schema,
            )
            try:
                await db.open()
                await db.migrate()
                saver = AsyncPostgresSaver(db.pool)
                await saver.setup()
            except Exception as e:  # noqa: BLE001 — any store failure means: run without it
                logger.error("postgres unavailable, running on the memory store: %s", e)
                await db.close()
            else:
                self.db = db
                self.store = PostgresProjectStore(db, self.curriculum)
                self.store_kind = "postgres"
                checkpointer = saver
        self.runner = PipelineRunner(
            self.curriculum, self.store, self.tutor, checkpointer, self.publish
        )
        if self.db is not None:
            self.index = PostgresIndex(self.db)
        if self.settings.cache == "redis":
            redis_cache = RedisCache(self.settings.redis_url)
            try:
                usable = await redis_cache.ping() and await redis_cache.supports_vectors()
            except Exception as e:  # noqa: BLE001 — any Redis failure means: cache in memory
                logger.error("redis unavailable, caching in memory: %s", e)
                usable = False
            if usable:
                self.cache, self.cache_kind = redis_cache, "redis"
            else:
                logger.error("redis unusable (down, or older than 8), caching in memory")
                await redis_cache.close()
        embedder = self.embedder()
        self.retriever = HybridRetriever(
            self.index,
            embedder,
            self.reranker(),
            self.ledger,
            candidates=self.settings.retrieval_candidates,
            rerank_candidates=self.settings.rerank_candidates,
            publish=self.publish,
            telemetry=self.telemetry,
        )
        self.tutor.retriever = self.retriever
        self.ingester = Ingester(
            self.index,
            embedder,
            self.ledger,
            roots=self.corpus_roots(),
            dimensions=self.settings.embedding_dimensions,
            publish=self.publish,
        )
        if self.settings.ingest_on_start:
            self._ingest_task = asyncio.create_task(self._ingest_quietly())
        self.started = datetime.now(UTC)
        logger.info(
            "assembler %s started: %d stages, %s store",
            __version__,
            len(self.curriculum.stages),
            self.store_kind,
        )

    async def stop(self) -> None:
        if self._ingest_task is not None and not self._ingest_task.done():
            self._ingest_task.cancel()
        if isinstance(self.cache, RedisCache):
            await self.cache.close()
            self.cache, self.cache_kind = MemoryCache(), "memory"
        if self.db is not None:
            await self.db.close()
            self.db = None
        self.telemetry.close()
        self.started = None
        logger.info("assembler stopped")

    # ---- events --------------------------------------------------------------------

    async def publish(
        self,
        type: str,
        *,
        project: str | None = None,
        stage: str | None = None,
        payload: dict[str, Any] | None = None,
    ) -> None:
        await self.bus.publish(
            Event(type=type, project=project, stage=stage, payload=payload or {})
        )

    async def _on_usage(self, usage: Usage) -> None:
        await self.publish("model.usage", payload=usage.model_dump(mode="json"))

    # ---- queries -------------------------------------------------------------------

    def health(self) -> Health:
        return Health(
            stages=len(self.curriculum.stages),
            subscribers=self.bus.subscriber_count,
            store=self.store_kind,
            corpus=self._corpus,
            cache=self._cache_stats,
            providers={name: b.status() for name, b in self.breakers.items()},
            tracing=self.telemetry.exporting_to or "in-process",
            started=self.started,
        )

    def traces(self, limit: int = 20) -> list[Trace]:
        return self.telemetry.traces(limit)

    def operations(self) -> OperationsReport:
        """Cost per question, latency percentiles and availability against the budgets."""
        requests = list(self._requests)
        questions = [r for r in requests if r.purpose in ("tutor.ask", "tutor.explain")]
        cost = sum(u.cost_usd for u in self.ledger.records() if u.purpose in QUESTION_PURPOSES)
        latency: dict[str, LatencyStats] = {}
        for purpose in sorted({r.purpose for r in requests}):
            values = [r.latency_ms for r in requests if r.purpose == purpose and r.ok]
            if values:
                latency[purpose] = LatencyStats(
                    count=len(values),
                    p50_ms=round(percentile(values, 0.5), 1),
                    p95_ms=round(percentile(values, 0.95), 1),
                    mean_ms=round(sum(values) / len(values), 1),
                )
        ok = sum(1 for r in questions if r.ok)
        availability = ok / len(questions) if questions else None
        per_question = cost / len(questions) if questions else None
        p95 = latency["tutor.ask"].p95_ms if "tutor.ask" in latency else None
        s = self.settings

        def budget(name, value, limit, unit, higher_is_better=False) -> Budget:
            within = None
            if value is not None:
                within = value >= limit if higher_is_better else value <= limit
            return Budget(name=name, value=value, limit=limit, unit=unit, within=within)

        return OperationsReport(
            since=self.started,
            questions=len(questions),
            cached=sum(1 for r in questions if r.cached),
            failed=len(questions) - ok,
            cost_usd=round(cost, 6),
            cost_per_question_usd=round(per_question, 6) if per_question is not None else None,
            latency=latency,
            availability=round(availability, 4) if availability is not None else None,
            budgets=[
                budget("cost_per_question", per_question, s.budget_cost_per_question_usd, "usd"),
                budget("latency_p95", p95, s.budget_latency_p95_ms, "ms"),
                budget("availability", availability, s.budget_availability, "ratio", True),
            ],
        )

    async def refresh_cache_stats(self) -> CacheStats | None:
        self._cache_stats = await self.cache.stats() if self.cache is not None else None
        return self._cache_stats

    def readiness(self) -> Readiness:
        return Readiness(
            ready=self.started is not None, store=self.store_kind, cache=self.cache_kind
        )

    async def corpus(self) -> CorpusStatus:
        self._corpus = await self.index.stats()
        return self._corpus

    def models(self) -> list[ModelInfo]:
        return [
            ModelInfo(name=name, model=p.model, default=(name == self.default_provider))
            for name, p in self.providers.items()
        ]

    def stage(self, stage_id: str) -> Stage:
        stage = self.curriculum.get(stage_id)
        if stage is None:
            raise LookupError(f"no stage {stage_id}")
        return stage

    def lesson(self, stage: Stage) -> str:
        return read_lesson(stage, self.settings.lessons_root)

    async def project(self, project_id: str) -> Project:
        project = await self.store.get(project_id)
        if project is None:
            raise LookupError(f"no project {project_id}")
        return project

    # ---- operations ----------------------------------------------------------------

    async def create_project(self, data: ProjectCreate) -> Project:
        """Idempotent: a root that already has a project returns that project."""
        if not await asyncio.to_thread(Path(data.root).is_dir):
            raise ValueError(f"{data.root} is not a directory")
        existing = await self.store.by_root(data.root)
        if existing is not None:
            return existing
        project = await self.store.create(data)
        await self.publish("project.created", project=project.id, payload={"name": project.name})
        return project

    async def run_pipeline(self, project: Project) -> RunStatus:
        """Start or resume the project's graph run, inside one root span for gate and coach."""
        assert self.runner is not None, "start() first"
        with self.telemetry.span("pipeline.run", project=project.id, stage=project.current_stage):
            return await self.runner.run(project)

    async def scaffold(self, project: Project, stage: Stage) -> ScaffoldReport:
        """Copy the stage's task skeletons into the project; existing files are kept."""

        async def on_created(path: str) -> None:
            await self.publish(
                "scaffold.created", project=project.id, stage=stage.id, payload={"path": path}
            )

        with self.telemetry.span("project.scaffold", project=project.id, stage=stage.id) as span:
            report = await scaffold(
                stage, project.root, project.package, self.settings.skeletons_dir, on_created
            )
            span.set_attributes({"created": len(report.created), "kept": len(report.kept)})
        await self.publish(
            "scaffold.finished",
            project=project.id,
            stage=stage.id,
            payload={"created": len(report.created), "kept": len(report.kept)},
        )
        return report

    async def run_gate(self, project: Project, stage: Stage) -> GateResult:
        async def on_check(check: CheckResult) -> None:
            await self.publish(
                "gate.check", project=project.id, stage=stage.id, payload=check.model_dump()
            )

        await self.publish("gate.started", project=project.id, stage=stage.id)
        result = await run_gate(stage, project.root, on_check, package=project.package)
        await self.store.record_gate(project, result)
        await self.publish(
            "gate.finished",
            project=project.id,
            stage=stage.id,
            payload={"passed": result.passed, "current_stage": project.current_stage},
        )
        return result

    async def _ingest_quietly(self) -> None:
        try:
            await self.ingest()
        except Exception as e:  # noqa: BLE001 — a failed start-up ingest is logged, not fatal
            logger.error("start-up ingest failed: %s", e)

    async def ingest(self) -> IngestReport:
        assert self.ingester is not None, "start() first"
        with self.telemetry.span("corpus.ingest") as span:
            report = await self.ingester.run()
            span.set_attributes({"documents": report.documents, "embedded": report.embedded})
        await self.corpus()
        return report

    async def search(self, query: str, k: int = 6) -> list[Hit]:
        assert self.retriever is not None, "start() first"
        return await self.retriever.search(query, k=k)

    # ---- the tutor, cached -----------------------------------------------------------

    def _scope(self, kind: str, stage: Stage, provider: Provider) -> str:
        return cache_key(kind, provider.name, provider.model, stage.id)

    async def _cache_hit(self, kind: str, stage: Stage, payload: dict[str, Any]) -> None:
        await self.publish("cache.hit", stage=stage.id, payload={"kind": kind, **payload})
        await self.refresh_cache_stats()

    def _record_request(
        self, purpose: str, clock: float, ok: bool, cached: str | None = None
    ) -> None:
        self._requests.append(
            RequestRecord(
                purpose=purpose,
                ok=ok,
                latency_ms=round((time.perf_counter() - clock) * 1000, 1),
                cached=cached,
            )
        )

    async def ask(
        self, stage: Stage, question: str, provider: str | None, *, use_cache: bool = True
    ) -> TutorAnswer:
        """`use_cache=False` (the evaluation suite) makes every question reach the model."""
        chosen = self.tutor.provider(provider)  # KeyError for an unknown provider, first
        clock = time.perf_counter()
        with self.telemetry.span("tutor.ask", stage=stage.id, provider=chosen.name) as span:
            try:
                answer = await self._ask(stage, question, provider, chosen, use_cache)
            except Exception:
                self._record_request("tutor.ask", clock, ok=False)
                raise
            span.set_attribute("cached", answer.cached or "no")
            self._record_request("tutor.ask", clock, ok=True, cached=answer.cached)
            return answer

    async def _ask(self, stage, question, provider, chosen, use_cache) -> TutorAnswer:
        await self.publish("tutor.asked", stage=stage.id, payload={"question": question})
        cache = self.cache if use_cache else None
        scope = self._scope("ask", stage, chosen)
        exact = cache_key(scope, question.strip().lower())
        vector: list[float] | None = None
        if cache is not None:
            with self.telemetry.span("cache.exact"):
                hit = await cache.get(exact)
            if hit is not None:
                await self._cache_hit("exact", stage, {"purpose": "tutor.ask"})
                return TutorAnswer(**{**hit, "cached": "exact"})
            if self.retriever is not None:
                vector = await self.retriever.embed_query(question)
            if vector is not None:
                with self.telemetry.span("cache.semantic"):
                    hit = await cache.semantic_get(scope, vector, self.settings.semantic_threshold)
                if hit is not None:
                    await self._cache_hit("semantic", stage, {"purpose": "tutor.ask"})
                    return TutorAnswer(**{**hit, "cached": "semantic"})
        answer = await self.tutor.ask(stage, question, provider, vector=vector)
        if cache is not None:
            value = answer.model_dump(mode="json")
            await cache.put(exact, value, self.settings.cache_ttl_seconds)
            if vector is not None:
                await cache.semantic_put(scope, vector, value, self.settings.cache_ttl_seconds)
            await self.refresh_cache_stats()
        await self.publish(
            "tutor.answered", stage=stage.id, payload={"confidence": answer.confidence}
        )
        return answer

    async def explain(self, stage: Stage, concept: str, provider: str | None):
        """Streams an explanation; an exact cache hit replays the stored text."""
        chosen = self.tutor.provider(provider)
        clock = time.perf_counter()
        key = cache_key(self._scope("explain", stage, chosen), concept.strip().lower())
        with self.telemetry.span("tutor.explain", stage=stage.id, provider=chosen.name) as span:
            if self.cache is not None and (hit := await self.cache.get(key)) is not None:
                await self._cache_hit("exact", stage, {"purpose": "tutor.explain"})
                span.set_attribute("cached", "exact")
                for word in hit.split(" "):
                    yield word + " "
                self._record_request("tutor.explain", clock, ok=True, cached="exact")
                return
            parts: list[str] = []
            try:
                async for text in self.tutor.explain(stage, concept, provider):
                    parts.append(text)
                    yield text
            except Exception:
                self._record_request("tutor.explain", clock, ok=False)
                raise
            if self.cache is not None:
                await self.cache.put(key, "".join(parts).strip(), self.settings.cache_ttl_seconds)
                await self.refresh_cache_stats()
            self._record_request("tutor.explain", clock, ok=True)
