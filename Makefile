.PHONY: dev test lint fmt up down migrate mcp ingest search secrets

dev:            ## run the service with reload
	uv run assembler serve --reload

test:           ## tests
	uv run pytest -q

lint:           ## ruff check
	uv run ruff check

fmt:            ## ruff format
	uv run ruff format

up:             ## postgres + redis
	podman compose up -d

down:
	podman compose down

migrate:        ## apply pending SQL migrations
	uv run assembler migrate

mcp:            ## the MCP server on stdio (for `claude mcp add`)
	uv run assembler mcp

ingest:         ## read the lessons, design document and notes into the corpus index
	uv run assembler ingest

search:         ## hybrid search over the corpus: make search Q="rank fusion"
	uv run assembler search "$(Q)"

secrets:        ## grep for anything that looks like a credential before pushing
	@! git grep -nE "(sk-ant-|sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY)" -- . ':!Makefile' || (echo "possible secret found" && exit 1)
	@echo "no secrets found"
