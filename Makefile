.PHONY: dev test lint fmt up down migrate mcp ingest search image app kind-up kind-load deploy undeploy kind-down secrets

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

image:          ## build the service image with podman
	podman build --format docker -t localhost/ai-assembler:dev .   # docker format keeps HEALTHCHECK
	podman run --rm localhost/ai-assembler:dev assembler stages >/dev/null && echo "image runs"

app:            ## run the image beside the stores (compose profile app)
	podman compose --profile app up -d --build

kind-up:        ## create the kind cluster (needs kind and kubectl installed)
	kind create cluster --config deploy/kind.yaml

kind-load:      ## load the local image into the kind cluster
	podman save localhost/ai-assembler:dev -o /tmp/ai-assembler.tar && kind load image-archive /tmp/ai-assembler.tar --name assembler && rm /tmp/ai-assembler.tar

deploy:         ## apply the Kubernetes manifests
	kubectl apply -k deploy/k8s
	kubectl -n assembler rollout status deployment/assembler

undeploy:       ## remove them
	kubectl delete -k deploy/k8s --ignore-not-found

kind-down:      ## delete the kind cluster
	kind delete cluster --name assembler

secrets:        ## grep for anything that looks like a credential before pushing
	@! git grep -nE "(sk-ant-|sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY)" -- . ':!Makefile' || (echo "possible secret found" && exit 1)
	@echo "no secrets found"
