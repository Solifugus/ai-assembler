"""Command line: `assembler serve | stages | check | migrate | mcp`."""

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


if __name__ == "__main__":
    app()
