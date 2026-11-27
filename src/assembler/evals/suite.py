"""The evaluation suite: run the golden set through the tutor and score it three ways.

A run asks the tutor every golden question with the cache off, scores each answer with
the deterministic, semantic and judge layers, searches every retrieval item, and is
written to `evals/runs/<id>.json` with its metrics. Runs are not committed; the one
promoted to `evals/baseline.json` is, and the gate compares new runs with it. See
docs/design.md §5.1 and §5.3.
"""

import asyncio
import math
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import BaseModel, Field

from assembler import log
from assembler.evals.golden import GoldenSet, load_golden
from assembler.evals.judge import MAX_SCORE, Judge, Verdict
from assembler.evals.layers import LayerScore, deterministic, retrieval, semantic, similarity

if TYPE_CHECKING:
    from assembler.service import Assembler

logger = log.get(__name__)

LAYERS = ("deterministic", "semantic", "judge", "retrieval")
QUESTION_PURPOSES = frozenset(
    {"tutor.ask", "tutor.explain", "tutor.coach", "retrieval.query", "retrieval.rerank"}
)
PASSAGE_CHARS = 1500


class ItemResult(BaseModel):
    id: str
    stage: str
    question: str
    answer: str | None = None
    citations: list[str] = Field(default_factory=list)
    next_task: str | None = None
    confidence: float | None = None
    passages: list[str] = Field(default_factory=list, description="What the tutor read, truncated")
    latency_ms: float | None = None
    scores: list[LayerScore] = Field(default_factory=list)
    verdict: Verdict | None = None
    error: str | None = None


class RetrievalResult(BaseModel):
    id: str
    query: str
    score: LayerScore


class EvalRun(BaseModel):
    id: str
    started: datetime
    provider: str
    model: str
    judge: str | None = None
    layers: list[str]
    items: list[ItemResult] = Field(default_factory=list)
    retrieval: list[RetrievalResult] = Field(default_factory=list)
    metrics: dict[str, float] = Field(default_factory=dict)
    cost_usd: float = 0.0
    seconds: float = 0.0


class RunSummary(BaseModel):
    id: str
    started: datetime
    provider: str
    model: str
    layers: list[str]
    metrics: dict[str, float]


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, math.ceil(p * len(ordered)) - 1))]


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


class EvalSuite:
    def __init__(self, assembler: "Assembler", directory: Path) -> None:
        self.assembler = assembler
        self.directory = directory
        self.golden_dir = directory / "golden"
        self.runs_dir = directory / "runs"
        self.baseline_path = directory / "baseline.json"
        self.thresholds_path = directory / "thresholds.yaml"
        self._lock = asyncio.Lock()

    def golden(self) -> GoldenSet:
        return load_golden(self.golden_dir)

    # ---- running ---------------------------------------------------------------------

    async def run(
        self,
        provider: str | None = None,
        layers: tuple[str, ...] | list[str] = LAYERS,
        judge_provider: str | None = None,
        save: bool = True,
    ) -> EvalRun:
        unknown = set(layers) - set(LAYERS)
        if unknown:
            raise ValueError(f"unknown layers: {', '.join(sorted(unknown))}")
        async with self._lock:
            return await self._run(provider, tuple(layers), judge_provider, save)

    async def _run(
        self, provider: str | None, layers: tuple[str, ...], judge_name: str | None, save: bool
    ) -> EvalRun:
        a = self.assembler
        chosen = a.tutor.provider(provider)
        golden = self.golden()
        started = datetime.now(UTC)
        run = EvalRun(
            id=started.strftime("%Y%m%dT%H%M%SZ"),
            started=started,
            provider=chosen.name,
            model=chosen.model,
            layers=list(layers),
        )
        ledger_start = a.ledger.count
        judge: Judge | None = None
        if "judge" in layers:
            judge_of = a.tutor.provider(judge_name or a.settings.judge_provider or provider)
            judge = Judge(judge_of, a.ledger)
            run.judge = judge_of.name
        embedder = a.embedder() if "semantic" in layers else None
        clock = time.perf_counter()
        with a.telemetry.span("evals.run", provider=chosen.name, layers=",".join(layers)):
            if {"deterministic", "semantic", "judge"} & set(layers):
                for item in golden.tutor:
                    run.items.append(await self._item(item, provider, layers, embedder, judge))
                    await a.publish(
                        "evals.item",
                        stage=item.stage,
                        payload={"item": item.id, "run": run.id, "ok": run.items[-1].error is None},
                    )
            if "retrieval" in layers:
                for r in golden.retrieval:
                    hits = await a.search(r.query, k=6)
                    run.retrieval.append(
                        RetrievalResult(id=r.id, query=r.query, score=retrieval(r, hits))
                    )
        run.seconds = round(time.perf_counter() - clock, 2)
        usages = a.ledger.records(ledger_start)
        run.cost_usd = round(sum(u.cost_usd for u in usages), 6)
        run.metrics = self._metrics(run, usages)
        if save:
            self.runs_dir.mkdir(parents=True, exist_ok=True)
            (self.runs_dir / f"{run.id}.json").write_text(run.model_dump_json(indent=2))
        await a.publish("evals.finished", payload={"run": run.id, "metrics": run.metrics})
        logger.info("eval run %s: %s", run.id, self.describe(run))
        return run

    async def _item(self, item, provider, layers, embedder, judge) -> ItemResult:
        a = self.assembler
        result = ItemResult(id=item.id, stage=item.stage, question=item.question)
        try:
            stage = a.stage(item.stage)
            clock = time.perf_counter()
            answer = await a.ask(stage, item.question, provider, use_cache=False)
            result.latency_ms = round((time.perf_counter() - clock) * 1000, 1)
        except Exception as e:  # noqa: BLE001 — one failing item must not end the run
            result.error = f"{type(e).__name__}: {e}"
            logger.error("eval item %s failed: %s", item.id, result.error)
            return result
        result.answer = answer.answer
        result.citations = [c.source for c in answer.citations]
        result.next_task = answer.next_task
        result.confidence = answer.confidence
        result.passages = [p.text[:PASSAGE_CHARS] for p in answer.grounding]
        if "deterministic" in layers:
            result.scores.extend(deterministic(item, answer))
        if "semantic" in layers and embedder is not None:
            try:
                vectors, usage = await embedder.embed(
                    [answer.answer, item.reference], purpose="eval.semantic"
                )
                await a.ledger.record(usage)
                result.scores.append(semantic(similarity(vectors[0], vectors[1])))
            except Exception as e:  # noqa: BLE001 — a failed embedding skips the layer
                logger.error("semantic layer failed for %s: %s", item.id, e)
        if judge is not None:
            try:
                result.verdict = await judge.judge(
                    item.question, answer.answer, result.passages, item.reference
                )
            except Exception as e:  # noqa: BLE001 — a failed judge call skips the layer
                logger.error("judge failed for %s: %s", item.id, e)
        return result

    @staticmethod
    def _metrics(run: EvalRun, usages) -> dict[str, float]:
        metrics: dict[str, float] = {}
        answered = [i for i in run.items if i.error is None]
        if run.items:
            metrics["items.answered"] = len(answered) / len(run.items)
        det = [s for i in answered for s in i.scores if s.layer == "deterministic"]
        if det:
            metrics["deterministic.pass_rate"] = sum(1 for s in det if s.passed) / len(det)
        sem = [s.score for i in answered for s in i.scores if s.layer == "semantic"]
        if (m := _mean(sem)) is not None:
            metrics["semantic.similarity"] = m
        verdicts = [i.verdict for i in answered if i.verdict is not None]
        if verdicts:
            metrics["judge.faithfulness"] = sum(v.faithfulness for v in verdicts) / (
                MAX_SCORE * len(verdicts)
            )
            metrics["judge.correctness"] = sum(v.correctness for v in verdicts) / (
                MAX_SCORE * len(verdicts)
            )
        if run.retrieval:
            metrics["retrieval.hit_rate"] = sum(1 for r in run.retrieval if r.score.passed) / len(
                run.retrieval
            )
            metrics["retrieval.mrr"] = sum(r.score.score for r in run.retrieval) / len(
                run.retrieval
            )
        latencies = [i.latency_ms for i in answered if i.latency_ms is not None]
        if latencies:
            metrics["latency.p95_ms"] = percentile(latencies, 0.95)
            metrics["latency.mean_ms"] = sum(latencies) / len(latencies)
        if run.items:
            question_cost = sum(u.cost_usd for u in usages if u.purpose in QUESTION_PURPOSES)
            metrics["cost.per_question_usd"] = question_cost / len(run.items)
            metrics["cost.judge_usd"] = sum(u.cost_usd for u in usages if u.purpose == "eval.judge")
        return {k: round(v, 4) for k, v in metrics.items()}

    @staticmethod
    def describe(run: EvalRun) -> str:
        return ", ".join(f"{k} {v:.3g}" for k, v in sorted(run.metrics.items()))

    # ---- runs on disk ----------------------------------------------------------------

    def runs(self) -> list[RunSummary]:
        """Saved runs, newest first."""
        if not self.runs_dir.is_dir():
            return []
        out = []
        for path in sorted(self.runs_dir.glob("*.json"), reverse=True):
            run = EvalRun.model_validate_json(path.read_text())
            out.append(RunSummary(**run.model_dump(include=set(RunSummary.model_fields))))
        return out

    def load(self, run_id: str) -> EvalRun:
        path = self.runs_dir / f"{run_id}.json"
        if not path.is_file():
            raise LookupError(f"no run {run_id}")
        return EvalRun.model_validate_json(path.read_text())

    def latest(self) -> EvalRun | None:
        runs = self.runs()
        return self.load(runs[0].id) if runs else None

    def baseline(self) -> EvalRun | None:
        if not self.baseline_path.is_file():
            return None
        return EvalRun.model_validate_json(self.baseline_path.read_text())

    def promote(self, run_id: str | None = None) -> EvalRun:
        """Make a run (default: the latest) the baseline the gate compares with."""
        run = self.load(run_id) if run_id else self.latest()
        if run is None:
            raise LookupError("no run to promote; run the suite first")
        self.baseline_path.write_text(run.model_dump_json(indent=2))
        return run

    def gate(self, run_id: str | None = None):
        """The gate on a run (default: the latest, else the baseline itself)."""
        from assembler.evals.gate import gate, load_thresholds

        run = self.load(run_id) if run_id else (self.latest() or self.baseline())
        if run is None:
            raise LookupError("no run and no baseline; run the suite first")
        baseline = self.baseline()
        if baseline is not None and baseline.id == run.id:
            baseline = None  # a run is not a regression against itself
        return gate(run, load_thresholds(self.thresholds_path), baseline)

    def calibrate(self, run_id: str | None = None):
        from assembler.evals.calibration import calibrate
        from assembler.evals.golden import load_labels

        labels = load_labels(self.golden_dir)
        run = self.load(run_id or labels.run) if (run_id or labels.run) else self.latest()
        if run is None:
            raise LookupError("no run to calibrate against; run the suite first")
        return calibrate(run, labels)
