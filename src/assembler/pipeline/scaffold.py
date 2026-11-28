"""Scaffolding: a stage's task skeletons copied into the target project.

A skeleton is the directory `curriculum/skeletons/<stage>/<task>/`, laid out as the
files will sit in the project, with `<project>` standing for the package in paths and
contents. Scaffolding writes every file that does not exist yet and keeps every file
that does, so it is idempotent and the user's work is never overwritten. A task with
no skeleton gets a stub deliverable carrying the task's description, so no deliverable
starts from an empty file. The skeletons give docstrings, signatures and failing
tests; the user writes the bodies. See docs/design.md §4 and §5.3.
"""

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path

from pydantic import BaseModel, Field

from assembler import log
from assembler.pipeline.stages import Stage, Task

logger = log.get(__name__)

PLACEHOLDER = "<project>"

Publish = Callable[[str], Awaitable[None]]


class ScaffoldReport(BaseModel):
    project: str
    stage: str
    created: list[str] = Field(default_factory=list, description="Paths written, project-relative")
    kept: list[str] = Field(default_factory=list, description="Paths that existed and were left")


def skeleton_dir(skeletons: Path, stage: Stage, task: Task) -> Path:
    return skeletons / stage.id / task.id


IGNORED_DIRS = {"__pycache__", ".ruff_cache", ".pytest_cache", ".venv"}


def skeleton_files(directory: Path) -> list[Path]:
    """Every file under a skeleton directory, as paths relative to it, in a stable order.
    Tool caches are skipped: a skeleton with its own pyproject.toml attracts them."""
    if not directory.is_dir():
        return []
    return sorted(
        p.relative_to(directory)
        for p in directory.rglob("*")
        if p.is_file() and not (set(p.relative_to(directory).parts[:-1]) & IGNORED_DIRS)
    )


def stub(task: Task) -> tuple[Path, str]:
    """The file a task without a skeleton starts from: its deliverable, with the brief inside."""
    deliverable = task.deliverable
    brief = f"{task.title}\n\n{task.description.strip()}".strip()
    if deliverable.endswith("/"):
        return Path(deliverable) / "README.md", f"# {brief}\n"
    path = Path(deliverable)
    match path.suffix:
        case ".py":
            return path, f'"""{brief}\n"""\n'
        case ".md":
            return path, f"# {brief}\n"
        case _:
            commented = "\n".join(f"# {line}".rstrip() for line in brief.splitlines())
            return path, commented + "\n"


def _substitute(text: str, package: str) -> str:
    return text.replace(PLACEHOLDER, package)


def _write(root: Path, relative: Path, text: str, package: str) -> tuple[Path, bool]:
    """Write `text` at `relative` under `root` unless it exists; returns (path, created)."""
    target = root / Path(_substitute(str(relative), package))
    if target.exists():
        return target, False
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text)
    return target, True


def scaffold_sync(
    stage: Stage, project_root: Path, package: str, skeletons: Path
) -> ScaffoldReport:
    report = ScaffoldReport(project=str(project_root), stage=stage.id)
    for task in stage.tasks:
        directory = skeleton_dir(skeletons, stage, task)
        files = skeleton_files(directory)
        if files:
            sources = [(rel, (directory / rel).read_text()) for rel in files]
        else:
            sources = [stub(task)]
        for relative, text in sources:
            target, created = _write(project_root, relative, _substitute(text, package), package)
            (report.created if created else report.kept).append(
                str(target.relative_to(project_root))
            )
    logger.info(
        "scaffolded %s into %s: %d created, %d kept",
        stage.id,
        project_root,
        len(report.created),
        len(report.kept),
    )
    return report


async def scaffold(
    stage: Stage,
    project_root: Path,
    package: str,
    skeletons: Path,
    publish: Publish | None = None,
) -> ScaffoldReport:
    """Copy the stage's skeletons into the project, never overwriting; publish each created path."""
    report = await asyncio.to_thread(scaffold_sync, stage, project_root, package, skeletons)
    if publish is not None:
        for path in report.created:
            await publish(path)
    return report
