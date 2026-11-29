"""Build docs/new-project-guide.pdf: how to take a new project through ai-assembler.
The stage table is read from curriculum/stages.yaml so it cannot drift from the curriculum."""

import sys
from html import escape
from pathlib import Path

import yaml
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (
    KeepTogether,
    PageBreak,
    Paragraph,
    Preformatted,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

ROOT = Path(sys.argv[1])
OUT = ROOT / "docs" / "new-project-guide.pdf"
STAGES = yaml.safe_load((ROOT / "curriculum" / "stages.yaml").read_text())["stages"]

BLUE = colors.HexColor("#1f4e9c")
LIGHT = colors.HexColor("#e8eef8")
GREY = colors.HexColor("#555555")

ss = getSampleStyleSheet()
H1 = ParagraphStyle(
    "H1", parent=ss["Heading1"], textColor=BLUE, fontSize=18, spaceBefore=14, spaceAfter=8
)
H2 = ParagraphStyle(
    "H2", parent=ss["Heading2"], textColor=BLUE, fontSize=13, spaceBefore=12, spaceAfter=4
)
BODY = ParagraphStyle(
    "Body", parent=ss["Normal"], fontSize=10, leading=14, spaceAfter=6, alignment=TA_LEFT
)
SMALL = ParagraphStyle("Small", parent=BODY, fontSize=8.5, leading=11, textColor=GREY)
CELL = ParagraphStyle("Cell", parent=BODY, fontSize=8.5, leading=11, spaceAfter=0)
CELLB = ParagraphStyle("CellB", parent=CELL, fontName="Helvetica-Bold")
CODE = ParagraphStyle(
    "Code",
    parent=ss["Code"],
    fontSize=8.5,
    leading=11,
    backColor=LIGHT,
    borderPadding=6,
    leftIndent=6,
    spaceBefore=4,
    spaceAfter=8,
)
BUL = ParagraphStyle("Bul", parent=BODY, leftIndent=14, bulletIndent=2, spaceAfter=3)
TITLE = ParagraphStyle(
    "Title", parent=ss["Title"], textColor=BLUE, fontSize=26, leading=32, spaceAfter=6
)
SUB = ParagraphStyle("Sub", parent=BODY, fontSize=12, leading=16, textColor=GREY)


def p(text, style=BODY):
    return Paragraph(text, style)


def bullets(items):
    return [Paragraph(t, BUL, bulletText="•") for t in items]


def code(text):
    return Preformatted(text.strip("\n"), CODE)


def table(rows, widths, header=True):
    data = [
        [Paragraph(c, CELLB if header and i == 0 else CELL) for c in row]
        for i, row in enumerate(rows)
    ]
    t = Table(data, colWidths=widths, repeatRows=1 if header else 0)
    style = [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.HexColor("#bbbbbb")),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]
    if header:
        style += [
            ("BACKGROUND", (0, 0), (-1, 0), LIGHT),
            ("LINEBELOW", (0, 0), (-1, 0), 0.75, BLUE),
        ]
    t.setStyle(TableStyle(style))
    return t


def checklist(items):
    data = [["", Paragraph(t, CELL)] for t in items]
    t = Table(data, colWidths=[0.3 * inch, 6.5 * inch])
    t.setStyle(
        TableStyle(
            [
                ("BOX", (0, 0), (0, -1), 0, colors.white),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
            + [("BOX", (0, i), (0, i), 0.75, BLUE) for i in range(len(items))]
        )
    )
    # shrink the box cells into squares
    for i in range(len(items)):
        t.setStyle(
            TableStyle([("LEFTPADDING", (0, i), (0, i), 0), ("RIGHTPADDING", (0, i), (0, i), 0)])
        )
    return t


def footer(canvas, doc):
    canvas.saveState()
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(GREY)
    canvas.drawString(0.9 * inch, 0.55 * inch, "ai-assembler — starting a new project")
    canvas.drawRightString(letter[0] - 0.9 * inch, 0.55 * inch, f"page {doc.page}")
    canvas.restoreState()


story = []

# ---- title ----------------------------------------------------------------------------
story += [
    Spacer(1, 1.6 * inch),
    p("Starting a new project with ai-assembler", TITLE),
    p(
        "A printable guide: from an empty repository to five green gates, with the assembler "
        "scaffolding and checking while you write the code.",
        SUB,
    ),
    Spacer(1, 0.4 * inch),
    p(
        "ai-assembler guides an AI-engineering project through the pipeline professionals use "
        "and teaches the tools of that pipeline as the project moves through it. A project is a "
        "repository plus its state in the assembler. It moves through five stages in order; for "
        "each stage there is a lesson to read, a tutor to ask, tasks to build in your repository, "
        "and a gate the assembler runs against it before the next stage opens."
    ),
    p(
        "The division of labour is fixed and is the point of the tool. <b>The assembler scaffolds "
        "and checks. You write the key code of every task.</b> It writes module docstrings, "
        "signatures and tests that fail until your code exists; it never writes the bodies, and "
        "the tutor declines to. Retention comes from writing it yourself."
    ),
    Spacer(1, 0.3 * inch),
    p(
        "Repository: github.com/Solifugus/ai-assembler. Design: docs/design.md. "
        "Generated from the curriculum on the date of the build; stage details come from "
        "curriculum/stages.yaml.",
        SMALL,
    ),
    PageBreak(),
]

# ---- 1 before you start -----------------------------------------------------------------
story += [
    p("1. Before you start", H1),
    p(
        "You need the assembler running and a model it can reach. Everything below assumes the "
        "assembler's repository at <font face='Courier'>~/development/ai-assembler</font>."
    ),
    p("Prerequisites", H2),
    *bullets(
        [
            "<b>uv</b> for Python 3.12; <b>podman</b> with podman-compose for the stores; <b>git</b>.",
            "<b>Ollama</b> reachable from this machine with a generation model and "
            "<font face='Courier'>nomic-embed-text</font> pulled. The assembler reads its address "
            "and model from the gitignored <font face='Courier'>.env</font> "
            "(<font face='Courier'>ASSEMBLER_OLLAMA_URL</font>, "
            "<font face='Courier'>ASSEMBLER_OLLAMA_MODEL</font>). An 8B model on an 8 GB GPU is the "
            "working minimum for a useful tutor; a 3B model answers but rarely cites.",
            "Set <font face='Courier'>ASSEMBLER_DEFAULT_PROVIDER=ollama</font> (or "
            "<font face='Courier'>auto</font>) unless the Anthropic API is funded, or the coach's "
            "hint on a failed gate comes back empty.",
        ]
    ),
    p("Start it", H2),
    code("""
cd ~/development/ai-assembler
podman compose up -d          # Postgres with pgvector on 5433, Redis 8 on 6379
uv sync
uv run assembler serve --port 8001
"""),
    p(
        "Open <font face='Courier'>http://localhost:8001</font>. The header shows the store "
        "(<i>postgres</i>), the corpus size, the three budgets and the model list. The service "
        "migrates the database and ingests the lessons on start; the first tutor answer after an "
        "idle period includes the model's load time, about twenty seconds."
    ),
    p("The same operations are available to an agent. From any directory:", BODY),
    code("claude mcp add assembler -- uv run --directory ~/development/ai-assembler assembler mcp"),
    p(
        "Claude Code then lists stages, registers projects, runs gates and asks the tutor through "
        "MCP, which is the cheaper way to put a frontier model on the assembler: a Claude Code "
        "subscription covers it, where the <font face='Courier'>claude</font> provider bills API "
        "credits per token."
    ),
]

# ---- 2 the loop --------------------------------------------------------------------------
story += [
    p("2. The loop, once per stage", H1),
    p(
        "Every stage is the same five moves. The first time through them takes an hour; after "
        "that they are habit."
    ),
    p("Step 1. Create the repository", H2),
    p(
        "An empty directory under git is enough. Name the Python package now; the assembler "
        'derives it from the project name ("My App" becomes '
        "<font face='Courier'>my_app</font>) unless you pass one."
    ),
    code("""
mkdir ~/development/myproject && cd ~/development/myproject
git init -b master
"""),
    p("Step 2. Register it as a project", H2),
    p("In the app, the <i>Projects</i> panel has a form: name and absolute path. Or:"),
    code("""
curl -s -X POST localhost:8001/api/projects -H 'content-type: application/json' \\
  -d '{"name": "myproject", "root": "/home/you/development/myproject", "package": "myproject"}'
"""),
    p(
        "Registering is idempotent: a root that already has a project returns that project. The "
        "project starts at stage 1 and its id appears in the response and in the list."
    ),
    p("Step 3. Scaffold the open stage", H2),
    code(
        "uv run assembler scaffold ~/development/myproject --stage 1-foundation --package myproject"
    ),
    p(
        "Or press <i>Scaffold stage 1 into myproject</i> under the stage's gate in the app, or "
        "call the <font face='Courier'>scaffold_stage</font> tool. For every task of the stage "
        "the skeleton is copied in: a <font face='Courier'>pyproject.toml</font> and CI workflow "
        "given whole, modules whose docstrings say what to build and which lesson section to "
        "read, and tests that are red until the code exists. Files already in your repository "
        "are never touched, so run it again whenever you like."
    ),
    code("""
cd ~/development/myproject
uv sync                 # the stage's dependencies
uv run ruff check       # clean from the start
uv run pytest -q        # red: this is the brief
"""),
    p("Step 4. Read, ask, build", H2),
    *bullets(
        [
            "<b>Read the lesson</b> in the app (one sitting). It explains each tool as a comparison "
            "against the alternatives a team could choose.",
            "<b>Ask the tutor</b> about anything unclear. Answers are grounded on passages from the "
            "lessons, the design document and your own notes, and cite them. Add your notes with "
            "<font face='Courier'>ASSEMBLER_CORPUS_DIRS=/path/to/notes</font> so the tutor knows "
            "your project's design too. The tutor explains, reviews and hints; asked for a task's "
            "code it explains the approach instead.",
            "<b>Make the tests green</b>, one task at a time. Each skeleton's docstring names the "
            "pitfalls the test is checking for.",
        ]
    ),
    p("Step 5. Run the gate", H2),
    p(
        "Select the project, then <i>Run pipeline</i>. The current stage's gate runs against "
        "your repository, one check at a time on the event stream. On a failure the coach returns "
        "a hint built from the failing checks and the lesson, and the run ends as "
        "<i>failed</i>; fix, and run again. On a pass the next stage opens and the run pauses at "
        "a checkpoint in Postgres; the pause survives restarts. Scaffold the newly opened stage "
        "and begin again at step 3."
    ),
    code("""
curl -s -X POST localhost:8001/api/projects/<id>/run     # or the run_pipeline MCP tool
uv run assembler check ~/development/myproject --stage 2-model-consumption --package myproject
"""),
    p(
        "The second command runs one gate from the terminal without the pipeline, which is "
        "handy while iterating.",
        SMALL,
    ),
]

# ---- 3 stages table -------------------------------------------------------------------
story += [
    PageBreak(),
    p("3. The five stages at a glance", H1),
    p(
        "Generated from <font face='Courier'>curriculum/stages.yaml</font>. Deliverable "
        "paths use <font face='Courier'>&lt;project&gt;</font> for your package. Each "
        "stage's dependencies are an optional group in the scaffolded "
        "<font face='Courier'>pyproject.toml</font>, installed with "
        "<font face='Courier'>uv sync --extra &lt;group&gt;</font> when the stage opens."
    ),
]

GROUPS = {
    "1-foundation": "(base)",
    "2-model-consumption": "model-consumption",
    "3-orchestration-retrieval": "orchestration-retrieval",
    "4-production-scale": "production-scale",
    "5-operations": "operations",
}


def describe(check):
    match check["kind"]:
        case "path_exists":
            return f"<font face='Courier'>{escape(check['path'])}</font> exists"
        case "command":
            return f"<font face='Courier'>{escape(check['run'])}</font> succeeds"
        case _:
            return f"{check['metric']} ≥ {check['min']} in <font face='Courier'>{escape(check['suite'])}</font>"


for stage in STAGES:
    rows = [["Task", "Deliverable", "Teaches"]]
    for task in stage["tasks"]:
        rows.append(
            [
                task["title"],
                f"<font face='Courier'>{escape(task['deliverable'])}</font>",
                ", ".join(task.get("teaches", [])),
            ]
        )
    gate = "<br/>".join(describe(c) for c in stage["gate"])
    block = [
        p(f"Stage {stage['id'].split('-')[0]}: {stage['title']}", H2),
        p(stage["summary"].strip()),
        p(
            f"Dependency group: <font face='Courier'>{GROUPS[stage['id']]}</font>. "
            f"Lesson: <font face='Courier'>{stage['lesson']}</font>.",
            SMALL,
        ),
        table(rows, [2.0 * inch, 2.6 * inch, 2.2 * inch]),
        Spacer(1, 4),
        p(f"<b>Gate:</b><br/>{gate}", CELL),
        Spacer(1, 8),
    ]
    story.append(KeepTogether(block))

# ---- 4 finishing -----------------------------------------------------------------------
story += [
    PageBreak(),
    p("4. Stage 5 and the write-up", H1),
    p(
        "Stage 5 turns the project into something you can defend with numbers. Its tasks "
        "build your own evaluation suite over your own golden dataset, calibrate your judge "
        "against labels you wrote, put the gate in CI, trace every request and measure the "
        "budgets. The assembler's own stage 5 is the worked example: "
        "<font face='Courier'>evals/</font>, <font face='Courier'>docs/operations.md</font> and "
        "<font face='Courier'>evals/calibration.md</font> in its repository show the shape."
    ),
    p(
        "When the fifth gate passes, the run ends as <i>complete</i>. Finish "
        "<font face='Courier'>docs/writeup.md</font> from your ledger, traces and runs: latency "
        "per request, cost per thousand, accuracy on the golden set, the failure modes you found "
        "and the trade-offs you made. Every number names its method."
    ),
    p("5. Working with the tutor and the coach", H1),
    *bullets(
        [
            "Ask about the stage you are in; the tutor's prompt carries that stage's tasks and the "
            "passages that match your question, and suggests the next task.",
            "Repeated questions are served from the cache (exact, then semantic) and say so; set "
            "<font face='Courier'>ASSEMBLER_CACHE=off</font> when you want every question to reach "
            "the model.",
            "The trace under each answer shows where the time went: cache lookups, the two "
            "retrieval passes, the reranker, the generation with its tokens. On a local model the "
            "reranker is the usual large span.",
            "The coach's hint is direction, not the deliverable. It names the failing checks and "
            "points at the task and the lesson section.",
            "Provider <font face='Courier'>auto</font> sends a question to the small model first and "
            "escalates on low confidence; with the API unfunded it behaves as the small model with a "
            "logged reason.",
        ]
    ),
    p("6. When something is off", H1),
    table(
        [
            ["Symptom", "Cause and remedy"],
            [
                "The gate fails on <font face='Courier'>pytest</font> right after scaffolding",
                "Expected. The skeleton's tests are the brief; the gate is green when the tasks are done.",
            ],
            [
                "The coach's hint is empty",
                "The default provider is <font face='Courier'>claude</font> and the API is unfunded; the hint failure is logged and tolerated. Set <font face='Courier'>ASSEMBLER_DEFAULT_PROVIDER=ollama</font> and restart.",
            ],
            [
                "The first tutor answer takes twenty seconds or more",
                "Ollama loads the model after idling. Later answers take a few seconds.",
            ],
            [
                "Port 8000 is taken",
                "The kind cluster's NodePort holds it while the cluster is up; use <font face='Courier'>--port 8001</font> or <font face='Courier'>make kind-down</font>.",
            ],
            [
                "<font face='Courier'>/health</font> says <i>store: memory</i>",
                "Postgres was unreachable at start; the service runs without persistence and says so. <font face='Courier'>podman compose up -d</font>, then restart.",
            ],
            [
                "A breaker shows <i>open</i> in <font face='Courier'>/health</font>",
                "A run of transport or timeout failures on that provider. It half-opens after the cooling period and one successful call closes it; the last error is shown beside it.",
            ],
            [
                "The tutor does not know my project's design",
                "Add its docs directory to <font face='Courier'>ASSEMBLER_CORPUS_DIRS</font>; ingestion is incremental and runs at start or on <i>Re-ingest</i>.",
            ],
            [
                "Scaffolding reports everything <i>kept</i>",
                "The files already exist; nothing was overwritten. Delete a file you want regenerated and scaffold again.",
            ],
        ],
        [2.3 * inch, 4.5 * inch],
    ),
]

# ---- 7 checklist -----------------------------------------------------------------------
story += [
    PageBreak(),
    p("7. Checklist", H1),
    p("Once per project:", H2),
    checklist(
        [
            "Assembler running (<font face='Courier'>uv run assembler serve --port 8001</font>), stores up, "
            "<font face='Courier'>/health</font> shows <i>postgres</i> and a reachable Ollama.",
            "Repository created and under git on <font face='Courier'>master</font>.",
            "Project registered; its id noted.",
            "<font face='Courier'>ASSEMBLER_CORPUS_DIRS</font> includes the project's docs, if any.",
            "<font face='Courier'>docs/design.md</font> written in the project: what it is and why, "
            "as a comparison against the alternatives, before the first task.",
        ]
    ),
    p("Once per stage:", H2),
    checklist(
        [
            "Lesson read.",
            "Stage scaffolded; <font face='Courier'>uv sync --extra &lt;group&gt;</font> run; "
            "<font face='Courier'>ruff check</font> clean; tests red.",
            "Each task's tests green, one task at a time; the design document updated where the "
            "task changed a decision.",
            "Secrets grep clean (<font face='Courier'>make secrets</font>); committed; pushed; CI green.",
            "Pipeline run: gate passed, next stage open.",
        ]
    ),
    p("At the end:", H2),
    checklist(
        [
            "Golden dataset covers every failure mode seen, not only the happy path.",
            "Judge calibrated against your own labels; agreement, kappa and bias recorded.",
            "Evaluation gate in CI, model-free layers always on, model layers skipped-not-passed "
            "without a provider.",
            "Write-up complete: latency, cost per thousand, accuracy, failure modes, trade-offs, "
            "each with its method.",
        ]
    ),
]

doc = SimpleDocTemplate(
    str(OUT),
    pagesize=letter,
    leftMargin=0.9 * inch,
    rightMargin=0.9 * inch,
    topMargin=0.8 * inch,
    bottomMargin=0.9 * inch,
    title="Starting a new project with ai-assembler",
    author="ai-assembler",
)
doc.build(story, onFirstPage=footer, onLaterPages=footer)
print(OUT)
