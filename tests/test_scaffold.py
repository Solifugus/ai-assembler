"""Scaffolding: skeletons copied with `<project>` substituted, never overwriting."""

import ast
import subprocess
import sys
from pathlib import Path

import yaml

from assembler.pipeline.scaffold import scaffold, scaffold_sync, skeleton_dir, stub
from assembler.pipeline.stages import Stage, Task, load_curriculum
from assembler.settings import get_settings

SKELETONS = get_settings().skeletons_dir


def stage_with(*tasks: Task) -> Stage:
    return Stage(id="1-t", title="t", summary="", lesson="l.md", tasks=list(tasks))


def make_skeletons(root: Path) -> Path:
    skeletons = root / "skeletons"
    task_dir = skeletons / "1-t" / "with-skeleton"
    (task_dir / "src" / "<project>").mkdir(parents=True)
    (task_dir / "src" / "<project>" / "mod.py").write_text('"""<project> module."""\n')
    (task_dir / "tests").mkdir()
    (task_dir / "tests" / "test_mod.py").write_text("from <project>.mod import x\n")
    return skeletons


async def test_skeletons_are_copied_with_the_package_substituted(tmp_path):
    skeletons = make_skeletons(tmp_path)
    project = tmp_path / "project"
    project.mkdir()
    stage = stage_with(
        Task(id="with-skeleton", title="A", deliverable="src/<project>/mod.py"),
        Task(id="without", title="B", deliverable="src/<project>/other.py", description="Do B."),
        Task(id="doc", title="C", deliverable="docs/c.md", description="Write C."),
        Task(id="dir", title="D", deliverable="deploy/", description="Manifests."),
        Task(id="yaml", title="E", deliverable="evals/x.yaml", description="E it."),
    )
    created = []

    async def publish(path: str) -> None:
        created.append(path)

    report = await scaffold(stage, project, "demo_app", skeletons, publish)
    assert report.created == created
    assert "src/demo_app/mod.py" in report.created
    assert (project / "src/demo_app/mod.py").read_text() == '"""demo_app module."""\n'
    assert (project / "tests/test_mod.py").read_text() == "from demo_app.mod import x\n"
    assert (project / "src/demo_app/other.py").read_text() == '"""B\n\nDo B.\n"""\n'
    assert (project / "docs/c.md").read_text() == "# C\n\nWrite C.\n"
    assert (project / "deploy/README.md").read_text() == "# D\n\nManifests.\n"
    assert (project / "evals/x.yaml").read_text() == "# E\n#\n# E it.\n"
    assert report.kept == []


def test_tool_caches_inside_a_skeleton_are_not_copied(tmp_path):
    skeletons = make_skeletons(tmp_path)
    cache = skeletons / "1-t" / "with-skeleton" / ".ruff_cache" / "0.1"
    cache.mkdir(parents=True)
    (cache / "blob").write_bytes(b"\x8a\x00binary")
    (skeletons / "1-t" / "with-skeleton" / "__pycache__").mkdir()
    (skeletons / "1-t" / "with-skeleton" / "__pycache__" / "x.pyc").write_bytes(b"\x00")
    project = tmp_path / "project"
    project.mkdir()
    stage = stage_with(Task(id="with-skeleton", title="A", deliverable="src/<project>/mod.py"))
    report = scaffold_sync(stage, project, "demo_app", skeletons)
    assert sorted(report.created) == ["src/demo_app/mod.py", "tests/test_mod.py"]


async def test_existing_files_are_kept(tmp_path):
    skeletons = make_skeletons(tmp_path)
    project = tmp_path / "project"
    (project / "src" / "demo_app").mkdir(parents=True)
    (project / "src" / "demo_app" / "mod.py").write_text("the user's code\n")
    stage = stage_with(Task(id="with-skeleton", title="A", deliverable="src/<project>/mod.py"))
    report = scaffold_sync(stage, project, "demo_app", skeletons)
    assert report.kept == ["src/demo_app/mod.py"]
    assert report.created == ["tests/test_mod.py"]
    assert (project / "src/demo_app/mod.py").read_text() == "the user's code\n"
    again = scaffold_sync(stage, project, "demo_app", skeletons)
    assert again.created == [] and len(again.kept) == 2


def test_stub_shapes():
    task = Task(id="a", title="T", deliverable="x.py", description="D")
    assert stub(task) == (Path("x.py"), '"""T\n\nD\n"""\n')
    assert stub(Task(id="a", title="T", deliverable="k8s/")) == (Path("k8s/README.md"), "# T\n")


def test_every_skeleton_directory_names_a_real_task():
    curriculum = load_curriculum(get_settings().curriculum)
    for stage_dir in SKELETONS.iterdir():
        if not stage_dir.is_dir():
            continue
        stage = curriculum.get(stage_dir.name)
        assert stage is not None, f"{stage_dir.name} is not a stage"
        task_ids = {t.id for t in stage.tasks}
        for task_dir in stage_dir.iterdir():
            assert task_dir.name in task_ids, f"{stage_dir.name}/{task_dir.name} is not a task"


def test_every_task_has_a_skeleton():
    curriculum = load_curriculum(get_settings().curriculum)
    missing = [
        f"{stage.id}/{task.id}"
        for stage in curriculum.stages
        for task in stage.tasks
        if not skeleton_dir(SKELETONS, stage, task).is_dir()
    ]
    assert missing == []


def test_scaffolded_project_parses_and_lints(tmp_path):
    """Every stage scaffolded into one project: the Python parses and ruff is clean."""
    curriculum = load_curriculum(get_settings().curriculum)
    project = tmp_path / "demo"
    project.mkdir()
    for stage in curriculum.stages:
        scaffold_sync(stage, project, "demo_app", SKELETONS)
    for path in project.rglob("*.py"):
        ast.parse(path.read_text(), filename=str(path))
    for path in list(project.rglob("*.yaml")) + list(project.rglob("*.yml")):
        yaml.safe_load(path.read_text())
    result = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--no-cache", "."],
        cwd=project,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    fmt = subprocess.run(
        [sys.executable, "-m", "ruff", "format", "--check", "--no-cache", "."],
        cwd=project,
        capture_output=True,
        text=True,
    )
    assert fmt.returncode == 0, fmt.stdout + fmt.stderr


def test_scaffold_route_and_tool(client, tmp_path):
    project = client.post("/api/projects", json={"name": "Demo App", "root": str(tmp_path)}).json()
    report = client.post(f"/api/projects/{project['id']}/scaffold").json()
    assert report["stage"] == "1-foundation"
    assert "src/demo_app/api/app.py" in report["created"]
    assert "pyproject.toml" in report["created"]
    again = client.post(f"/api/projects/{project['id']}/scaffold?stage_id=1-foundation").json()
    assert again["created"] == [] and sorted(again["kept"]) == sorted(report["created"])
    assert client.post(f"/api/projects/{project['id']}/scaffold?stage_id=9-nope").status_code == 404
