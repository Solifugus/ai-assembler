# Two stages: uv resolves and installs into a virtualenv, then a slim runtime image
# copies only that virtualenv and the files the service reads at run time. Non-root,
# health check on /health, and the migrations and corpus inside the image so a fresh
# container migrates and ingests on its own. See docs/design.md §6 and §7.
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim AS build
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN uv sync --frozen --no-dev --no-editable

FROM python:3.12-slim-bookworm
LABEL org.opencontainers.image.title="ai-assembler" \
      org.opencontainers.image.source="https://github.com/Solifugus/ai-assembler" \
      org.opencontainers.image.licenses="Apache-2.0"
WORKDIR /app
RUN useradd --create-home --uid 1000 assembler
COPY --from=build /app/.venv /app/.venv
COPY curriculum ./curriculum
COPY migrations ./migrations
COPY docs/design.md ./docs/design.md
COPY docs/lessons ./docs/lessons
COPY web ./web
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    ASSEMBLER_HOST=0.0.0.0 \
    ASSEMBLER_PORT=8000
USER assembler
EXPOSE 8000
# podman keeps HEALTHCHECK only with `--format docker`; Kubernetes uses the probes instead.
HEALTHCHECK --interval=30s --timeout=3s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health', timeout=2)"
CMD ["assembler", "serve"]
