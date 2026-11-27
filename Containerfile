# Iteration 0: a small image that runs the service. Hardened in iteration 4.
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim AS build
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN uv sync --frozen --no-dev --no-editable

FROM python:3.12-slim-bookworm
WORKDIR /app
RUN useradd --create-home --uid 1000 assembler
COPY --from=build /app/.venv /app/.venv
COPY curriculum ./curriculum
COPY docs/lessons ./docs/lessons
COPY web ./web
ENV PATH="/app/.venv/bin:$PATH" ASSEMBLER_HOST=0.0.0.0
USER assembler
EXPOSE 8000
HEALTHCHECK CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')"
CMD ["assembler", "serve"]
