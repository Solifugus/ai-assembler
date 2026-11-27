"""The tutor: typed answers grounded in the lessons. Arrives with iteration 1 (answers)
and 3 (grounding). The response shape is fixed now."""

from pydantic import BaseModel, Field


class LessonPassage(BaseModel):
    stage: str
    heading: str
    text: str


class TutorAnswer(BaseModel):
    answer: str
    citations: list[LessonPassage] = Field(default_factory=list)
    next_task: str | None = None
    confidence: float = Field(ge=0, le=1)
