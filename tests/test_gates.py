from assembler.pipeline.gates import run_gate
from assembler.pipeline.stages import GateCheck, Stage


def make_stage(*checks: GateCheck) -> Stage:
    return Stage(id="1-t", title="t", summary="", lesson="l.md", gate=list(checks))


async def test_path_exists_and_command(tmp_path):
    (tmp_path / "present.txt").write_text("x")
    stage = make_stage(
        GateCheck(kind="path_exists", path="present.txt"),
        GateCheck(kind="path_exists", path="absent.txt"),
        GateCheck(kind="command", run="true"),
        GateCheck(kind="command", run="false"),
        GateCheck(kind="command", run="no-such-binary-xyz"),
    )
    result = await run_gate(stage, tmp_path)
    assert [c.passed for c in result.checks] == [True, False, True, False, False]
    assert result.passed is False
    assert result.model_dump()["passed"] is False


async def test_checks_are_published_in_order(tmp_path):
    seen = []

    async def publish(check):
        seen.append(check.description)

    stage = make_stage(
        GateCheck(kind="command", run="true"), GateCheck(kind="path_exists", path="a")
    )
    await run_gate(stage, tmp_path, publish)
    assert seen == ["`true` succeeds", "a exists"]
