import pytest
from pydantic import ValidationError

from assembler.pipeline.stages import Curriculum, GateCheck


def test_curriculum_has_five_ordered_stages(curriculum):
    assert [s.number for s in curriculum.stages] == [1, 2, 3, 4, 5]
    assert curriculum.stages[0].id == "1-foundation"


def test_every_stage_has_tasks_lesson_and_gate(curriculum, settings):
    for stage in curriculum.stages:
        assert stage.tasks, stage.id
        assert stage.gate, stage.id
        assert (settings.lessons_root / stage.lesson).is_file(), stage.lesson


def test_after_returns_next_stage_then_none(curriculum):
    assert curriculum.after("1-foundation").id == "2-model-consumption"
    assert curriculum.after("5-operations") is None


def test_gate_check_requires_fields_for_its_kind():
    with pytest.raises(ValidationError):
        GateCheck(kind="command")
    assert GateCheck(kind="path_exists", path="x").describe() == "x exists"


def test_stage_numbers_must_be_sequential():
    stage = {"id": "2-x", "title": "x", "summary": "", "lesson": "l.md"}
    with pytest.raises(ValidationError):
        Curriculum(stages=[stage])
