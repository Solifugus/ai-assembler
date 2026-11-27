"""Judge calibration: how well the judge agrees with the operator's own labels.

Agreement alone flatters a judge that says "pass" to everything, so Cohen's kappa
discounts chance agreement and the bias shows which way the judge leans. Each
disagreement is listed, because the fix for a miscalibrated judge is reading the cases
it got wrong and tightening the rubric, not moving the threshold. See docs/design.md §5.1.
"""

from pydantic import BaseModel, Field

from assembler.evals.golden import Labels
from assembler.evals.judge import MAX_SCORE
from assembler.evals.suite import EvalRun

PASS_SCORE = 2  # a judge score of 2 or 3 is the positive verdict


class Disagreement(BaseModel):
    item: str
    dimension: str
    human: bool
    judge: bool
    judge_score: int
    judge_reason: str
    note: str = ""


class DimensionCalibration(BaseModel):
    dimension: str
    items: int
    agreement: float = Field(description="Share of items where judge and human agree")
    kappa: float = Field(description="Cohen's kappa; 1 is perfect, 0 is chance, negative is worse")
    bias: float = Field(description="Judge positive rate minus human positive rate")


class Calibration(BaseModel):
    run: str
    items: int
    dimensions: list[DimensionCalibration]
    disagreements: list[Disagreement]
    unlabelled: list[str] = Field(description="Run items with no label")


def kappa(pairs: list[tuple[bool, bool]]) -> float:
    """Cohen's kappa for two binary raters."""
    n = len(pairs)
    if n == 0:
        return 0.0
    agree = sum(1 for a, b in pairs if a == b) / n
    p_a = sum(1 for a, _ in pairs if a) / n
    p_b = sum(1 for _, b in pairs if b) / n
    chance = p_a * p_b + (1 - p_a) * (1 - p_b)
    if chance == 1.0:
        return 1.0 if agree == 1.0 else 0.0
    return (agree - chance) / (1 - chance)


def calibrate(run: EvalRun, labels: Labels) -> Calibration:
    by_item = {label.item: label for label in labels.labels}
    dimensions: list[DimensionCalibration] = []
    disagreements: list[Disagreement] = []
    unlabelled: list[str] = []
    pairs: dict[str, list[tuple[bool, bool]]] = {"faithfulness": [], "correctness": []}
    for result in run.items:
        label = by_item.get(result.id)
        if label is None or result.verdict is None:
            unlabelled.append(result.id)
            continue
        for dimension, human in (
            ("faithfulness", label.faithful),
            ("correctness", label.correct),
        ):
            score = getattr(result.verdict, dimension)
            judge = score >= PASS_SCORE
            pairs[dimension].append((human, judge))
            if human != judge:
                disagreements.append(
                    Disagreement(
                        item=result.id,
                        dimension=dimension,
                        human=human,
                        judge=judge,
                        judge_score=score,
                        judge_reason=result.verdict.reason,
                        note=label.note,
                    )
                )
    for dimension, p in pairs.items():
        n = len(p)
        dimensions.append(
            DimensionCalibration(
                dimension=dimension,
                items=n,
                agreement=sum(1 for h, j in p if h == j) / n if n else 0.0,
                kappa=kappa(p),
                bias=(sum(1 for _, j in p if j) - sum(1 for h, _ in p if h)) / n if n else 0.0,
            )
        )
    return Calibration(
        run=run.id,
        items=len(run.items) - len(unlabelled),
        dimensions=dimensions,
        disagreements=disagreements,
        unlabelled=unlabelled,
    )


__all__ = ["Calibration", "DimensionCalibration", "Disagreement", "MAX_SCORE", "calibrate", "kappa"]
