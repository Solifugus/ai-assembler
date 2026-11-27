# Kubernetes manifests

Stage 4, task "Deploy to a local Kubernetes cluster" (lesson 4, §2). Plain YAML with a
kustomization, applied to a kind cluster. The manifests are the lesson, so no Helm: a
Deployment with a readiness probe (`/ready`: route traffic or not) and a liveness probe
(`/health`: restart or not), a Service, a ConfigMap for settings and a Secret for
credentials, and the stores. Readiness and liveness are different questions; one probe
for both restarts a healthy process every time the database blinks.

Write each file the kustomization lists; `tests/test_k8s.py` checks the list is
complete and every Deployment has both probes. Then `kind create cluster`, load the
image, `kubectl apply -k deploy/k8s`, and watch the pods become Ready.
