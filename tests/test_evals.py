"""The evaluation suite on the fake provider: layers, run file, gate, baseline, calibration."""

import json
from pathlib import Path

import pytest
import yaml

from assembler.evals import (
    EvalRun,
    Labels,
    Thresholds,
    calibrate,
    gate,
    kappa,
    load_golden,
)
from assembler.evals.golden import Label
from assembler.evals.suite import ItemResult
from assembler.pipeline.gates import run_check
from assembler.pipeline.stages import GateCheck, load_curriculum
from assembler.service import Assembler
from tests.fakes import FakeProvider

ROOT = Path(__file__).resolve().parents[1]

ANSWER = json.dumps(
    {
        "answer": "Use SSE: it is plain HTTP, passes proxies and the browser reconnects itself.",
        "citations": [1],
        "next_task": "streaming-endpoint",
        "confidence": 0.9,
    }
)
VERDICT = json.dumps({"faithfulness": 3, "correctness": 2, "reason": "Matches the lesson."})
WEAK_VERDICT = json.dumps({"faithfulness": 1, "correctness": 1, "reason": "Unsupported claims."})

GOLDEN = {
    "items": [
        {
            "id": "sse",
            "stage": "1-foundation",
            "question": "When should I use server-sent events?",
            "reference": "SSE for server-to-client streaming over plain HTTP.",
            "must_mention": ["proxies | proxy", "reconnect"],
            "must_not_mention": ["websocket only"],
            "sources": ["1-foundation/lesson.md"],
            "next_task": "streaming-endpoint",
        },
        {
            "id": "strict",
            "stage": "1-foundation",
            "question": "Tell me about streaming.",
            "reference": "Something quite different about databases and migrations.",
            "must_mention": ["a phrase the fake never says"],
        },
    ]
}
RETRIEVAL = {
    "items": [
        {
            "id": "eventsource",
            "query": "EventSource reconnects text/event-stream",
            "source": "1-foundation/lesson.md",
            "heading": "Streaming",
        },
        {"id": "nowhere", "query": "zebra umbrella", "source": "no-such-file.md"},
    ]
}


def test_committed_golden_set_is_valid(settings):
    golden = load_golden(ROOT / "evals" / "golden")
    curriculum = load_curriculum(settings.curriculum)
    assert len(golden.tutor) >= 8 and len(golden.retrieval) >= 6
    for item in golden.tutor:
        assert curriculum.get(item.stage) is not None, item.id
        if item.next_task:
            assert item.next_task in {t.id for t in curriculum.get(item.stage).tasks}
    for item in golden.retrieval:
        assert any((ROOT / "docs").rglob(item.source.rsplit("/", 1)[-1])), item.source
    yaml.safe_load((ROOT / "evals" / "thresholds.yaml").read_text())  # parses


@pytest.fixture
def evals_dir(tmp_path) -> Path:
    d = tmp_path / "evals"
    (d / "golden").mkdir(parents=True)
    (d / "golden" / "tutor.yaml").write_text(yaml.safe_dump(GOLDEN))
    (d / "golden" / "retrieval.yaml").write_text(yaml.safe_dump(RETRIEVAL))
    (d / "thresholds.yaml").write_text(
        yaml.safe_dump(
            {
                "minimums": {
                    "deterministic.pass_rate": 0.5,
                    "retrieval.hit_rate": 0.5,
                    "judge.faithfulness": 0.5,
                    "semantic.similarity": 0.0,
                },
                "maximums": {"latency.p95_ms": 60000, "cost.per_question_usd": 0.01},
                "regression": 0.1,
            }
        )
    )
    return d


async def started(settings, fake: FakeProvider) -> Assembler:
    settings.default_provider = "fake"
    assembler = Assembler(settings, providers={"fake": fake})
    await assembler.start()
    await assembler.ingest()
    return assembler


async def test_suite_runs_scores_and_gates(settings, evals_dir):
    settings.evals_dir = evals_dir
    # Per item: one structured call for the answer, one for the verdict.
    fake = FakeProvider(structured_texts=[ANSWER, VERDICT, ANSWER, VERDICT])
    assembler = await started(settings, fake)
    try:
        run = await assembler.evals.run("fake")
    finally:
        await assembler.stop()

    assert run.provider == "fake" and run.judge == "fake"
    assert [i.id for i in run.items] == ["sse", "strict"]
    sse, strict = run.items
    assert {s.name for s in sse.scores} == {
        "mentions",
        "avoids",
        "cites_source",
        "next_task",
        "similarity",
    }
    assert all(s.passed for s in sse.scores if s.layer == "deterministic")
    assert sse.passages and sse.verdict.faithfulness == 3
    mentions = next(s for s in strict.scores if s.name == "mentions")
    assert not mentions.passed and "a phrase the fake never says" in mentions.detail
    # Deterministic: 4 checks pass on sse, 1 fails on strict → 4/5.
    assert run.metrics["deterministic.pass_rate"] == 0.8
    assert run.metrics["judge.faithfulness"] == 1.0
    assert run.metrics["judge.correctness"] == pytest.approx(2 / 3, abs=1e-3)
    assert run.metrics["retrieval.hit_rate"] == 0.5
    found, missed = run.retrieval
    assert found.score.passed and "at rank" in found.score.detail
    assert not missed.score.passed
    assert "latency.p95_ms" in run.metrics and "cost.per_question_usd" in run.metrics
    assert run.metrics["cost.judge_usd"] > 0  # judge calls are costed separately

    # The run is on disk and the gate reads it.
    saved = list((evals_dir / "runs").glob("*.json"))
    assert len(saved) == 1 and EvalRun.model_validate_json(saved[0].read_text()).id == run.id
    report = assembler.evals.gate()
    assert report.run == run.id and report.baseline is None
    assert report.passed, [c.detail for c in report.checks if c.passed is False]
    assert report.skipped == []  # every threshold metric is in this run

    # Promote it; a weaker run then regresses against it.
    assembler.evals.promote()
    assert assembler.evals.baseline().id == run.id
    weaker = run.model_copy(
        update={"id": "later", "metrics": {**run.metrics, "judge.faithfulness": 0.75}}
    )
    report = gate(weaker, Thresholds(minimums={"judge.faithfulness": 0.5}, regression=0.1), run)
    assert not report.passed and "regressed" in report.checks[0].detail


async def test_gate_reports_missing_metrics_as_skipped_not_passed(settings, evals_dir):
    settings.evals_dir = evals_dir
    assembler = await started(settings, FakeProvider())
    try:
        run = await assembler.evals.run("fake", layers=["retrieval"])  # no model layers
    finally:
        await assembler.stop()
    assert run.items == [] and "judge.faithfulness" not in run.metrics
    report = assembler.evals.gate()
    assert report.passed and set(report.skipped) >= {
        "judge.faithfulness",
        "deterministic.pass_rate",
    }
    assert all(c.passed is None for c in report.checks if c.metric in report.skipped)


async def test_item_failure_is_recorded_not_fatal(settings, evals_dir):
    settings.evals_dir = evals_dir
    settings.structured_max_attempts = 1
    fake = FakeProvider(structured_texts=["{}", ANSWER, VERDICT])  # first answer invalid
    assembler = await started(settings, fake)
    try:
        run = await assembler.evals.run("fake", layers=["deterministic", "judge"])
    finally:
        await assembler.stop()
    assert run.items[0].error and "StructuredFailure" in run.items[0].error
    assert run.items[1].error is None
    assert run.metrics["items.answered"] == 0.5


def test_calibration_agreement_kappa_and_disagreements():
    def item(id, f, c):
        return ItemResult(
            id=id,
            stage="s",
            question="q",
            verdict={"faithfulness": f, "correctness": c, "reason": "r"},
        )

    run = EvalRun(
        id="r",
        started="2026-11-27T00:00:00Z",
        provider="fake",
        model="m",
        layers=["judge"],
        items=[item("a", 3, 3), item("b", 1, 3), item("c", 3, 0), item("d", 2, 2)],
    )
    labels = Labels(
        run="r",
        labels=[
            Label(item="a", faithful=True, correct=True),
            Label(item="b", faithful=True, correct=True, note="judge too harsh"),
            Label(item="c", faithful=True, correct=False),
            # d unlabelled
        ],
    )
    c = calibrate(run, labels)
    assert c.items == 3 and c.unlabelled == ["d"]
    faith = next(d for d in c.dimensions if d.dimension == "faithfulness")
    assert faith.agreement == pytest.approx(2 / 3) and faith.bias == pytest.approx(-1 / 3)
    correct = next(d for d in c.dimensions if d.dimension == "correctness")
    assert correct.agreement == 1.0 and correct.kappa == 1.0
    assert [(d.item, d.dimension) for d in c.disagreements] == [("b", "faithfulness")]
    assert c.disagreements[0].note == "judge too harsh"
    assert kappa([(True, True), (False, False)]) == 1.0
    assert kappa([(True, True), (True, True)]) == 1.0  # no variance, full agreement
    assert kappa([(True, False), (False, True)]) == -1.0


async def test_eval_threshold_gate_check_reads_a_run_file(tmp_path):
    project = tmp_path
    check = GateCheck(
        kind="eval_threshold", suite="evals/baseline.json", metric="judge.faithfulness", min=0.6
    )
    missing = await run_check(check, project)
    assert not missing.passed and "not found" in missing.detail
    (project / "evals").mkdir()
    (project / "evals" / "baseline.json").write_text(
        json.dumps({"id": "r1", "metrics": {"judge.faithfulness": 0.75}})
    )
    ok = await run_check(check, project)
    assert ok.passed and "0.75" in ok.detail and "r1" in ok.detail
    (project / "evals" / "baseline.json").write_text(json.dumps({"metrics": {"other": 1}}))
    absent = await run_check(check, project)
    assert not absent.passed and "not in" in absent.detail


def test_evals_api_without_runs(client):
    assert client.get("/api/evals/runs").json() == []
    assert client.get("/api/evals/gate").status_code == 404
    bad = client.post("/api/evals/run?layers=nonsense")
    assert bad.status_code == 400


def test_deepeval_adapter_speaks_for_a_provider():
    pytest.importorskip("deepeval")
    import asyncio

    from pydantic import BaseModel

    from assembler.evals.deepeval_adapter import ProviderModel

    class Claim(BaseModel):
        text: str

    model = ProviderModel(FakeProvider(structured_texts=['{"text": "a claim"}'], text="plain"))
    assert model.get_model_name() == "fake/fake-1"
    assert asyncio.run(model.a_generate("p")) == "plain"
    assert asyncio.run(model.a_generate("p", Claim)) == Claim(text="a claim")
