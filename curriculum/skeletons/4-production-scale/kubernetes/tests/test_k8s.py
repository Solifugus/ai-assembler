"""Stage 4: the kustomization is complete and every Deployment has both probes."""

from pathlib import Path

import pytest
import yaml

K8S = Path(__file__).resolve().parents[1] / "deploy" / "k8s"


def resources() -> list[Path]:
    kustomization = yaml.safe_load((K8S / "kustomization.yaml").read_text())
    return [K8S / name for name in kustomization["resources"]]


def test_every_listed_resource_exists():
    missing = [p.name for p in resources() if not p.exists()]
    assert not missing, f"write {missing}"


def documents():
    for path in resources():
        if path.exists():
            yield from (d for d in yaml.safe_load_all(path.read_text()) if d)


@pytest.mark.parametrize("probe", ["readinessProbe", "livenessProbe"])
def test_every_deployment_has_the_probe(probe):
    deployments = [d for d in documents() if d.get("kind") == "Deployment"]
    assert deployments, "write the Deployment"
    for d in deployments:
        containers = d["spec"]["template"]["spec"]["containers"]
        assert all(probe in c for c in containers), f"{d['metadata']['name']} lacks {probe}"
