.PHONY: dev test lint fmt guide up down scaffold migrate mcp ingest search evals evals-gate evals-baseline calibrate tracing image app kind-up kind-load deploy undeploy kind-down secrets

dev:            ## run the service with reload
	uv run assembler serve --reload

test:           ## tests
	uv run pytest -q

lint:           ## ruff check
	uv run ruff check

fmt:            ## ruff format
	uv run ruff format

guide:          ## rebuild docs/new-project-guide.pdf from the curriculum (reportlab, not a dependency)
	uv run --with reportlab python scripts/build_guide.py "$(CURDIR)"

up:             ## postgres + redis
	podman compose up -d

down:
	podman compose down

scaffold:       ## write a stage's skeletons: make scaffold PROJECT=../lendcheck STAGE=1-foundation PACKAGE=lendcheck
	uv run assembler scaffold $(PROJECT) --stage $(STAGE) --package $(PACKAGE)

migrate:        ## apply pending SQL migrations
	uv run assembler migrate

mcp:            ## the MCP server on stdio (for `claude mcp add`)
	uv run assembler mcp

ingest:         ## read the lessons, design document and notes into the corpus index
	uv run assembler ingest

search:         ## hybrid search over the corpus: make search Q="rank fusion"
	uv run assembler search "$(Q)"

evals:          ## run the evaluation suite (cache off): make evals PROVIDER=ollama
	uv run assembler evals run $(if $(PROVIDER),--provider $(PROVIDER),) $(if $(LAYERS),--layers $(LAYERS),)

evals-gate:     ## the gate on the latest run (or the baseline): thresholds and regression
	uv run assembler evals gate

evals-baseline: ## promote the latest run to evals/baseline.json
	uv run assembler evals baseline

calibrate:      ## judge agreement with your labels in evals/golden/labels.yaml
	uv run assembler evals calibrate

tracing:        ## Jaeger on :16686, receiving traces when ASSEMBLER_OTLP_ENDPOINT=http://localhost:4318
	podman compose --profile tracing up -d jaeger

image:          ## build the service image with podman
	podman build --format docker -t localhost/ai-assembler:dev .   # docker format keeps HEALTHCHECK
	podman run --rm localhost/ai-assembler:dev assembler stages >/dev/null && echo "image runs"

app:            ## run the image beside the stores (compose profile app)
	podman compose --profile app up -d --build

kind-up:        ## create the kind cluster (needs kind and kubectl installed)
	kind create cluster --config deploy/kind.yaml

kind-load:      ## load the local image into the kind cluster
	podman save localhost/ai-assembler:dev -o /tmp/ai-assembler.tar && kind load image-archive /tmp/ai-assembler.tar --name assembler && rm /tmp/ai-assembler.tar

# The address pods use to reach the host's Ollama: what the kind node itself resolves
# host.containers.internal (podman) or host.docker.internal (docker) to. With rootless
# podman that is a link-local address, not the network gateway, which only the runtime's
# own namespace can reach. Override: make deploy OLLAMA_GATEWAY=10.0.0.5
OLLAMA_GATEWAY ?= $(shell (podman exec assembler-control-plane getent hosts host.containers.internal 2>/dev/null || docker exec assembler-control-plane getent hosts host.docker.internal 2>/dev/null) | awk '{print $$1}' | head -1)

deploy:         ## apply the Kubernetes manifests, pointing ollama-host at the kind network gateway
	kubectl apply -k deploy/k8s
	@if [ -n "$(OLLAMA_GATEWAY)" ]; then \
		echo "ollama-host -> $(OLLAMA_GATEWAY)"; \
		kubectl -n assembler patch deployment assembler --type json \
			-p '[{"op":"replace","path":"/spec/template/spec/hostAliases/0/ip","value":"$(OLLAMA_GATEWAY)"}]' >/dev/null; \
	fi
	kubectl -n assembler rollout status deployment/assembler

undeploy:       ## remove them
	kubectl delete -k deploy/k8s --ignore-not-found

kind-down:      ## delete the kind cluster
	kind delete cluster --name assembler

secrets:        ## grep for anything that looks like a credential before pushing
	@! git grep -nE "(sk-ant-|sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY)" -- . ':!Makefile' || (echo "possible secret found" && exit 1)
	@echo "no secrets found"
