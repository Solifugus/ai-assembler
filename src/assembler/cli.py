"""Command line: `assembler serve | stages | check | scaffold | migrate | mcp | ingest |
search | evals`."""

import asyncio
from pathlib import Path

import typer
import uvicorn

from assembler import log
from assembler.db import Database
from assembler.pipeline.gates import run_gate
from assembler.pipeline.stages import load_curriculum
from assembler.settings import get_settings

app = typer.Typer(
    help="Guides an AI-engineering project through the pipeline.", no_args_is_help=True
)
evals_app = typer.Typer(
    help="Evaluate the tutor on the golden set: run, gate, baseline, calibrate, runs.",
    no_args_is_help=True,
)
app.add_typer(evals_app, name="evals")


@app.command()
def serve(
    host: str | None = typer.Option(None, help="Bind address (default from settings)."),
    port: int | None = typer.Option(None, help="Port (default from settings)."),
    reload: bool = typer.Option(False, help="Restart on code changes."),
) -> None:
    """Run the API and the web app."""
    log.configure()
    settings = get_settings()
    uvicorn.run(
        "assembler.api.app:create_app",
        factory=True,
        host=host or settings.host,
        port=port or settings.port,
        reload=reload,
        log_config=None,
    )


@app.command()
def stages() -> None:
    """List the stages, their tasks and gate checks."""
    curriculum = load_curriculum(get_settings().curriculum)
    for stage in curriculum.stages:
        typer.echo(f"{stage.number}. {stage.title}  [{stage.id}]")
        for task in stage.tasks:
            typer.echo(f"     task  {task.title}  → {task.deliverable}")
        for check in stage.gate:
            typer.echo(f"     gate  {check.describe()}")


@app.command()
def check(
    project: Path = typer.Argument(..., help="Root of the target project."),
    stage: str = typer.Option("1-foundation", help="Stage id whose gate to run."),
    package: str = typer.Option("project", help="Python package name that `<project>` stands for."),
) -> None:
    """Run a stage's gate against a project and report each check."""
    log.configure()
    curriculum = load_curriculum(get_settings().curriculum)
    found = curriculum.get(stage)
    if found is None:
        raise typer.BadParameter(f"no stage {stage}")
    result = asyncio.run(run_gate(found, project.resolve(), package=package))
    for c in result.checks:
        typer.echo(f"{'PASS' if c.passed else 'FAIL'}  {c.description}")
    typer.echo(f"gate {'passed' if result.passed else 'failed'}: {found.title}")
    raise typer.Exit(0 if result.passed else 1)


@app.command()
def scaffold(
    project: Path = typer.Argument(..., help="Root of the target project."),
    stage: str = typer.Option("1-foundation", help="Stage id whose task skeletons to write."),
    package: str = typer.Option("project", help="Python package name that `<project>` stands for."),
) -> None:
    """Write a stage's task skeletons into a project. Files already there are kept."""
    from assembler.pipeline.scaffold import scaffold as scaffold_stage

    log.configure()
    settings = get_settings()
    curriculum = load_curriculum(settings.curriculum)
    found = curriculum.get(stage)
    if found is None:
        raise typer.BadParameter(f"no stage {stage}")
    report = asyncio.run(scaffold_stage(found, project.resolve(), package, settings.skeletons_dir))
    for path in report.created:
        typer.echo(f"created  {path}")
    for path in report.kept:
        typer.echo(f"kept     {path}")
    typer.echo(f"{len(report.created)} created, {len(report.kept)} kept for {found.title}")


@app.command()
def migrate() -> None:
    """Apply pending SQL migrations to the configured Postgres."""
    log.configure()
    settings = get_settings()

    async def go() -> list[str]:
        db = Database(settings.database_url, settings.migrations_dir)
        await db.open()
        try:
            return await db.migrate()
        finally:
            await db.close()

    applied = asyncio.run(go())
    names = ": " + ", ".join(applied) if applied else ""
    typer.echo(f"applied {len(applied)} migration(s){names}")


@app.command()
def mcp() -> None:
    """Serve the assembler's tools over MCP on stdio (for an editor or agent on this machine)."""
    from assembler.mcp import build_mcp_server
    from assembler.service import Assembler

    log.configure()  # stderr; stdout belongs to the protocol
    server = build_mcp_server(Assembler(get_settings()), own_lifecycle=True)
    server.run("stdio")


@app.command()
def ingest() -> None:
    """Read the lessons, design document and notes into the corpus index."""
    from assembler.service import Assembler

    log.configure()
    settings = get_settings()
    settings.ingest_on_start = False

    async def go():
        assembler = Assembler(settings)
        await assembler.start()
        try:
            report = await assembler.ingest()
            status = await assembler.corpus()
        finally:
            await assembler.stop()
        return report, status

    report, status = asyncio.run(go())
    typer.echo(
        f"{report.documents} changed, {report.unchanged} unchanged, {report.removed} removed; "
        f"{report.chunks} chunks, {report.embedded} embedded, {len(report.errors)} errors "
        f"in {report.seconds}s"
    )
    for error in report.errors:
        typer.echo(f"  error: {error}")
    typer.echo(f"index {status.index}: {status.documents} documents, {status.chunks} chunks")


@app.command()
def search(
    query: str = typer.Argument(..., help="What to look for."),
    k: int = typer.Option(6, help="How many passages."),
) -> None:
    """Two-pass hybrid search over the corpus; shows each pass's rank for every hit."""
    from assembler.service import Assembler

    log.configure()
    settings = get_settings()
    settings.ingest_on_start = False

    async def go():
        assembler = Assembler(settings)
        await assembler.start()
        try:
            return await assembler.search(query, k=k)
        finally:
            await assembler.stop()

    for i, hit in enumerate(asyncio.run(go()), start=1):
        ranks = f"lexical {hit.lexical_rank or '-'} · dense {hit.dense_rank or '-'}"
        typer.echo(
            f"[{i}] {Path(hit.source).name} § {hit.heading}  ({ranks}, score {hit.score:.2f})"
        )
        typer.echo(
            "    " + hit.text[:200].replace("\n", " ") + ("…" if len(hit.text) > 200 else "")
        )


# ---- evals -------------------------------------------------------------------------


def _with_assembler(work, *, cache_off: bool = False, provider: str | None = None):
    """Start a service for one operation and stop it after. `provider` becomes the
    process default, so the reranker and the coach use the provider under evaluation too."""
    from assembler.service import Assembler

    log.configure()
    settings = get_settings()
    settings.ingest_on_start = False
    if cache_off:
        settings.cache = "off"
    if provider:
        settings.default_provider = provider

    async def go():
        assembler = Assembler(settings)
        await assembler.start()
        try:
            return await work(assembler)
        finally:
            await assembler.stop()

    return asyncio.run(go())


def _echo_gate(report) -> None:
    for c in report.checks:
        mark = "SKIP" if c.passed is None else ("PASS" if c.passed else "FAIL")
        typer.echo(f"{mark}  {c.metric}: {c.detail}")
    against = f" against baseline {report.baseline}" if report.baseline else ""
    typer.echo(f"gate {'passed' if report.passed else 'failed'} for run {report.run}{against}")
    if report.skipped:
        typer.echo(f"skipped (not in this run): {', '.join(report.skipped)}")


@evals_app.command("run")
def evals_run(
    provider: str | None = typer.Option(None, help="Provider the tutor answers with."),
    layers: str = typer.Option(
        "deterministic,semantic,judge,retrieval", help="Comma-separated layers to run."
    ),
    judge: str | None = typer.Option(None, help="Provider that judges (default: the same)."),
    gate: bool = typer.Option(False, "--gate", help="Also gate this run; exit 1 on a miss."),
) -> None:
    """Ask the tutor every golden question with the cache off and score the answers."""
    chosen = tuple(layer.strip() for layer in layers.split(",") if layer.strip())

    async def work(assembler):
        if "retrieval" in chosen or {"deterministic", "semantic", "judge"} & set(chosen):
            await assembler.ingest()  # the memory index is empty until something ingests
        run = await assembler.evals.run(provider, chosen, judge)
        return run, (assembler.evals.gate(run.id) if gate else None)

    run, report = _with_assembler(work, cache_off=True, provider=provider)
    for item in run.items:
        if item.error:
            typer.echo(f"ERROR {item.id}: {item.error}")
            continue
        v = item.verdict
        verdict = f" judge f{v.faithfulness} c{v.correctness}" if v else ""
        failed = [s.name for s in item.scores if not s.passed]
        typer.echo(
            f"{item.id}: {item.latency_ms:.0f} ms{verdict}"
            + (f" failed {', '.join(failed)}" if failed else " all checks passed")
        )
    for r in run.retrieval:
        typer.echo(f"{'FOUND' if r.score.passed else 'MISSED'} {r.id}: {r.score.detail}")
    typer.echo(f"run {run.id} ({run.provider}/{run.model}, {run.seconds}s, ${run.cost_usd:.4f})")
    for name, value in sorted(run.metrics.items()):
        typer.echo(f"  {name} = {value:.4g}")
    if report is not None:
        _echo_gate(report)
        raise typer.Exit(0 if report.passed else 1)


@evals_app.command("gate")
def evals_gate(run: str | None = typer.Argument(None, help="Run id (default: latest).")) -> None:
    """Compare a run with the thresholds and the baseline; exit 1 on a miss or a regression."""
    from assembler.evals import EvalSuite

    suite = EvalSuite(None, get_settings().evals_dir)  # type: ignore[arg-type] — files only
    try:
        report = suite.gate(run)
    except LookupError as e:
        typer.echo(str(e))
        raise typer.Exit(2) from None
    _echo_gate(report)
    raise typer.Exit(0 if report.passed else 1)


@evals_app.command("baseline")
def evals_baseline(
    run: str | None = typer.Argument(None, help="Run id (default: latest)."),
) -> None:
    """Promote a run to be the baseline the gate compares with (evals/baseline.json)."""
    from assembler.evals import EvalSuite

    suite = EvalSuite(None, get_settings().evals_dir)  # type: ignore[arg-type]
    promoted = suite.promote(run)
    typer.echo(f"baseline is now run {promoted.id}: {EvalSuite.describe(promoted)}")


@evals_app.command("calibrate")
def evals_calibrate(
    run: str | None = typer.Argument(None, help="Run id (default: the one labels.yaml names)."),
) -> None:
    """How well the judge agrees with your labels in evals/golden/labels.yaml."""
    from assembler.evals import EvalSuite

    suite = EvalSuite(None, get_settings().evals_dir)  # type: ignore[arg-type]
    try:
        c = suite.calibrate(run)
    except LookupError as e:
        typer.echo(str(e))
        raise typer.Exit(2) from None
    typer.echo(f"run {c.run}: {c.items} labelled items")
    for d in c.dimensions:
        typer.echo(
            f"  {d.dimension}: agreement {d.agreement:.2f}, kappa {d.kappa:.2f}, bias {d.bias:+.2f}"
        )
    for dis in c.disagreements:
        typer.echo(
            f"  disagree {dis.item} {dis.dimension}: you {dis.human}, judge {dis.judge} "
            f"(score {dis.judge_score}: {dis.judge_reason})"
        )
    if c.unlabelled:
        typer.echo(f"  unlabelled: {', '.join(c.unlabelled)}")


@evals_app.command("runs")
def evals_runs() -> None:
    """Saved runs, newest first."""
    from assembler.evals import EvalSuite

    suite = EvalSuite(None, get_settings().evals_dir)  # type: ignore[arg-type]
    for r in suite.runs():
        metrics = ", ".join(f"{k} {v:.3g}" for k, v in sorted(r.metrics.items()))
        typer.echo(f"{r.id}  {r.provider}/{r.model}  {metrics}")
    baseline = suite.baseline()
    typer.echo(f"baseline: {baseline.id if baseline else 'none'}")


if __name__ == "__main__":
    app()
