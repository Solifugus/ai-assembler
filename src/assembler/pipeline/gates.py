"""Gate runner: deterministic checks against a target project.

Every check kind is reproducible, so a gate result is evidence rather than opinion.
Checks publish progress through an optional callback so the API can stream them.
"""

import asyncio
import json
import shlex
from collections.abc import Awaitable, Callable
from pathlib import Path

from pydantic import BaseModel, computed_field

from assembler import log
from assembler.pipeline.stages import GateCheck, Stage

logger = log.get(__name__)

COMMAND_TIMEOUT_SECONDS = 600

Publish = Callable[["CheckResult"], Awaitable[None]]


class CheckResult(BaseModel):
    kind: str
    description: str
    passed: bool
    detail: str = ""


class GateResult(BaseModel):
    stage: str
    checks: list[CheckResult]

    @computed_field  # type: ignore[prop-decorator]
    @property
    def passed(self) -> bool:
        return all(c.passed for c in self.checks)


def resolve(check: GateCheck, package: str) -> GateCheck:
    """Fill the `<project>` placeholder in paths and commands with the project's package."""
    return check.model_copy(
        update={
            name: value.replace("<project>", package)
            for name in ("path", "run", "suite")
            if (value := getattr(check, name)) is not None
        }
    )


async def run_check(
    check: GateCheck, project_root: Path, package: str = "<project>"
) -> CheckResult:
    check = resolve(check, package)
    description = check.describe()
    match check.kind:
        case "path_exists":
            target = project_root / check.path  # type: ignore[operator]
            return CheckResult(
                kind=check.kind,
                description=description,
                passed=target.exists(),
                detail=str(target),
            )
        case "command":
            return await _run_command(check, project_root, description)
        case _:
            return _eval_threshold(check, project_root, description)


def _eval_threshold(check: GateCheck, project_root: Path, description: str) -> CheckResult:
    """`metric` in the run file at `suite` (an `EvalRun`, or any JSON with a `metrics`
    object) is at least `min`. Reading a result is deterministic; producing it is the
    learner's step (`assembler evals run`)."""
    path = project_root / (check.suite or "")
    try:
        data = json.loads(path.read_text())
    except FileNotFoundError:
        return CheckResult(
            kind=check.kind, description=description, passed=False, detail=f"{path} not found"
        )
    except (OSError, ValueError) as e:
        return CheckResult(kind=check.kind, description=description, passed=False, detail=str(e))
    metrics = data.get("metrics", data) if isinstance(data, dict) else {}
    value = metrics.get(check.metric) if isinstance(metrics, dict) else None
    if not isinstance(value, int | float):
        return CheckResult(
            kind=check.kind,
            description=description,
            passed=False,
            detail=f"{check.metric} is not in {path.name}; metrics: {', '.join(sorted(metrics))}",
        )
    assert check.min is not None
    return CheckResult(
        kind=check.kind,
        description=description,
        passed=value >= check.min,
        detail=f"{check.metric} = {value:.4g} in {path.name} (run {data.get('id', '?')})",
    )


async def _run_command(check: GateCheck, project_root: Path, description: str) -> CheckResult:
    argv = shlex.split(check.run or "")
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv,
            cwd=project_root,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        async with asyncio.timeout(COMMAND_TIMEOUT_SECONDS):
            out, _ = await proc.communicate()
    except FileNotFoundError as e:
        return CheckResult(kind=check.kind, description=description, passed=False, detail=str(e))
    except TimeoutError:
        proc.kill()
        return CheckResult(
            kind=check.kind,
            description=description,
            passed=False,
            detail=f"timed out after {COMMAND_TIMEOUT_SECONDS}s",
        )
    tail = out.decode(errors="replace")[-2000:]
    return CheckResult(
        kind=check.kind,
        description=description,
        passed=proc.returncode == 0,
        detail=tail.strip(),
    )


async def run_gate(
    stage: Stage, project_root: Path, publish: Publish | None = None, package: str = "<project>"
) -> GateResult:
    results: list[CheckResult] = []
    for check in stage.gate:
        result = await run_check(check, project_root, package)
        logger.info(
            "gate check %s: %s — %s",
            "passed" if result.passed else "failed",
            stage.id,
            result.description,
        )
        results.append(result)
        if publish is not None:
            await publish(result)
    return GateResult(stage=stage.id, checks=results)
