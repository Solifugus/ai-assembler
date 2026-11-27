"""Golden datasets: the labelled inputs the evaluation suite runs against.

Two files under `evals/golden/`: `tutor.yaml` (questions with reference answers and
what the answer must and must not contain) and `retrieval.yaml` (queries with the
source that must be found). `labels.yaml` holds the operator's own verdicts on a run's
answers, for judge calibration. A golden item covers a failure mode seen in practice,
not only the happy path. See docs/design.md §5.1.
"""

from pathlib import Path

import yaml
from pydantic import BaseModel, Field, model_validator


class GoldenItem(BaseModel):
    """One tutor question with what a good answer looks like."""

    id: str
    stage: str
    question: str
    reference: str = Field(description="A reference answer, for the semantic layer and the judge")
    must_mention: list[str] = Field(
        default_factory=list,
        description="Phrases the answer must contain (case-insensitive); 'a | b' means either",
    )
    must_not_mention: list[str] = Field(default_factory=list)
    sources: list[str] = Field(
        default_factory=list,
        description="A citation must point at a source ending in one of these",
    )
    next_task: str | None = Field(default=None, description="The task the tutor should point at")


class RetrievalItem(BaseModel):
    """One query and the passage that must come back."""

    id: str
    query: str
    source: str = Field(description="Suffix of the source path that must appear in the hits")
    heading: str | None = Field(default=None, description="Substring the hit heading must contain")


class Label(BaseModel):
    """The operator's verdict on one answer of one run."""

    item: str
    faithful: bool
    correct: bool
    note: str = ""


class Labels(BaseModel):
    run: str | None = Field(default=None, description="The run these labels were made on")
    labels: list[Label] = Field(default_factory=list)


class GoldenSet(BaseModel):
    tutor: list[GoldenItem] = Field(default_factory=list)
    retrieval: list[RetrievalItem] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique_ids(self) -> "GoldenSet":
        for name, items in (("tutor", self.tutor), ("retrieval", self.retrieval)):
            ids = [i.id for i in items]
            if len(set(ids)) != len(ids):
                raise ValueError(f"{name} item ids must be unique")
        return self


def _items(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    data = yaml.safe_load(path.read_text()) or {}
    return list(data.get("items", []))


def load_golden(directory: Path) -> GoldenSet:
    return GoldenSet(
        tutor=[GoldenItem.model_validate(i) for i in _items(directory / "tutor.yaml")],
        retrieval=[RetrievalItem.model_validate(i) for i in _items(directory / "retrieval.yaml")],
    )


def load_labels(directory: Path) -> Labels:
    path = directory / "labels.yaml"
    if not path.is_file():
        return Labels()
    return Labels.model_validate(yaml.safe_load(path.read_text()) or {})
