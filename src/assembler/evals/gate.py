"""The evaluation gate: a run against the thresholds and against the baseline.

A threshold catches a bad release; a baseline catches a slow slide that never crosses
the threshold. A metric the run does not carry (a layer that could not run) is
reported as skipped, never as passed, so a gate that ran without a model says so. See
docs/design.md §5.1 and §7.
"""

from pathlib import Path

import yaml
from pydantic import BaseModel, Field

from assembler.evals.suite import EvalRun


class Thresholds(BaseModel):
    minimums: dict[str, float] = Field(default_factory=dict, description="metric >= value")
    maximums: dict[str, float] = Field(default_factory=dict, description="metric <= value")
    regression: float = Field(
        default=0.05, description="How far a 'minimum' metric may fall below the baseline"
    )


class GateCheck(BaseModel):
    metric: str
    value: float | None
    minimum: float | None = None
    maximum: float | None = None
    baseline: float | None = None
    passed: bool | None = Field(description="None when the run has no such metric (skipped)")
    detail: str


class GateReport(BaseModel):
    run: str
    baseline: str | None
    checks: list[GateCheck]
    passed: bool = Field(description="Every present metric within bounds")
    skipped: list[str] = Field(description="Metrics the run did not carry")


DEFAULT_THRESHOLDS = Thresholds(
    minimums={
        "deterministic.pass_rate": 0.7,
        "semantic.similarity": 0.5,
        "retrieval.hit_rate": 0.8,
        "judge.faithfulness": 0.6,
        "judge.correctness": 0.6,
    },
    maximums={"latency.p95_ms": 60000, "cost.per_question_usd": 0.05},
)


def load_thresholds(path: Path) -> Thresholds:
    if not path.is_file():
        return DEFAULT_THRESHOLDS
    return Thresholds.model_validate(yaml.safe_load(path.read_text()) or {})


def gate(run: EvalRun, thresholds: Thresholds, baseline: EvalRun | None = None) -> GateReport:
    checks: list[GateCheck] = []
    skipped: list[str] = []
    for metric, minimum in thresholds.minimums.items():
        value = run.metrics.get(metric)
        base = baseline.metrics.get(metric) if baseline else None
        if value is None:
            skipped.append(metric)
            checks.append(
                GateCheck(
                    metric=metric,
                    value=None,
                    minimum=minimum,
                    baseline=base,
                    passed=None,
                    detail="not in this run",
                )
            )
            continue
        ok = value >= minimum
        detail = f"{value:.3f} >= {minimum:.3f}" if ok else f"{value:.3f} below {minimum:.3f}"
        if ok and base is not None and value < base - thresholds.regression:
            ok = False
            detail = (
                f"{value:.3f} regressed from baseline {base:.3f} "
                f"by more than {thresholds.regression:.2f}"
            )
        checks.append(
            GateCheck(
                metric=metric, value=value, minimum=minimum, baseline=base, passed=ok, detail=detail
            )
        )
    for metric, maximum in thresholds.maximums.items():
        value = run.metrics.get(metric)
        base = baseline.metrics.get(metric) if baseline else None
        if value is None:
            skipped.append(metric)
            checks.append(
                GateCheck(
                    metric=metric,
                    value=None,
                    maximum=maximum,
                    baseline=base,
                    passed=None,
                    detail="not in this run",
                )
            )
            continue
        ok = value <= maximum
        detail = f"{value:.4g} <= {maximum:.4g}" if ok else f"{value:.4g} over {maximum:.4g}"
        checks.append(
            GateCheck(
                metric=metric, value=value, maximum=maximum, baseline=base, passed=ok, detail=detail
            )
        )
    return GateReport(
        run=run.id,
        baseline=baseline.id if baseline else None,
        checks=checks,
        passed=all(c.passed is not False for c in checks),
        skipped=skipped,
    )
