"""The CIS gate: it must notice a weakened cloud, stop production, and never pass something it did not see."""
import asyncio
import datetime as dt

import pytest
import yaml
from test_security import Scripted
from test_stacks import CLOUDS, mocked_plan

import akp.orchestrator
from akp import cis
from akp.orchestrator import Orchestrator
from akp.policy import Policy
from akp.store import Phase


def failed(root, tf, tmp_path, cloud, files) -> set[str]:
    for path, old, new in files:
        f = root / path
        text = f.read_text()
        assert old in text, f"{path} no longer contains {old}"
        f.write_text(text.replace(old, new))
    plan = mocked_plan(root, tf, tmp_path / "out", cloud, check=False)
    return {i for r in cis.evaluate(root, cloud, plan, tmp_path / "out/gitops", Policy.read(root)) if r.status == "fail" for i in r.ids}


AWS, AZ, GCP, OCI = (f"stacks/{c}/main.tf" for c in CLOUDS)
WEAK = [
    ("aws", AWS, "endpoint_public_access  = !var.private_endpoint", "endpoint_public_access  = true", "5.4.2"),
    ("aws", AWS, '"api", "audit", ', '"api", ', "2.1.1"),
    ("aws", AWS, 'enableNetworkPolicy = "true"', 'enableNetworkPolicy = "false"', "4.3.1"),
    ("aws", AWS, "scan_on_push = true", "scan_on_push = false", "5.1.1"),
    ("aws", AWS, "AmazonEC2ContainerRegistryPullOnly", "AmazonEC2ContainerRegistryPowerUser", "5.1.3"),
    ("aws", AWS, "http_put_response_hop_limit = 1", "http_put_response_hop_limit = 2", "5.2.1"),
    ("azure", AZ, "private_cluster_enabled   = var.private_endpoint", "private_cluster_enabled   = false", "5.4.2"),
    ("azure", AZ, "local_account_disabled    = true", "local_account_disabled    = false", "5.5.1"),
    ("azure", AZ, '"kube-audit", ', "", "2.1.1"),
    ("azure", AZ, '"AcrPull"', '"AcrPush"', "5.1.3"),
    ("gcp", GCP, "enable_private_nodes    = true", "enable_private_nodes    = false", "5.6.5"),
    ("gcp", GCP, "issue_client_certificate = false", "issue_client_certificate = true", "5.8.1"),
    ("gcp", GCP, '"GKE_METADATA"', '"GCE_METADATA"', "5.4.1"),
    ("gcp", GCP, "enable_secure_boot          = true", "enable_secure_boot          = false", "5.5.7"),
    ("gcp", GCP, "    boot_disk_kms_key = google_kms_crypto_key.main.id\n", "", "5.9.2"),
    ("gcp", GCP, "    key_name = google_kms_crypto_key.main.id\n", "", "5.3.1"),
    ("gcp", GCP, 'var.private_endpoint ? [var.network_cidr]', 'var.private_endpoint ? ["0.0.0.0/0"]', "5.6.3"),
    ("oci", OCI, "is_public_ip_enabled = !var.private_endpoint", "is_public_ip_enabled = true", "5.4.2"),
    ("oci", OCI, "kms_key_id         = oci_kms_key.main.id", "", "5.3.1"),
    ("oci", OCI, "prohibit_public_ip_on_vnic = !each.value.public", "prohibit_public_ip_on_vnic = false", "5.4.3"),
    ("oci", "akp-none", "", "", "4.3.1"),
]


@pytest.mark.parametrize("cloud, path, old, new, control", WEAK, ids=[f"{w[0]}-{w[4]}" for w in WEAK])
def test_a_weakened_cloud_is_noticed(root, tf, tmp_path, monkeypatch, cloud, path, old, new, control):
    if path == "akp-none":                       # OCI without Calico
        import akp.gitops
        monkeypatch.setattr(akp.gitops.shutil, "copy", lambda a, b, _copy=akp.gitops.shutil.copy: None if "calico" in str(a) else _copy(a, b))
        assert control in failed(root, tf, tmp_path, cloud, [])
    else:
        assert control in failed(root, tf, tmp_path, cloud, [(path, old, new)])


@pytest.mark.parametrize("cloud", CLOUDS)
def test_nothing_passes_unseen(root, tmp_path, cloud):
    """An empty plan must fail every check that reads the plan."""
    (tmp_path / "none").mkdir()
    inside = {"pod_security", "network_policies", "tenant_namespaces"}            # nothing created, so nothing to protect
    passed = {r.title for r in cis.evaluate(root, cloud, {}, tmp_path / "none", Policy.read(root)) if r.status == "pass"}
    assert passed <= {c["title"] for c in cis.read(root)["controls"] if c.get("check") in inside}


def test_the_control_map_is_sound(root):
    controls = cis.read(root)["controls"]
    for c in controls:
        assert len({"check", "provider", "you"} & set(c)) == 1 and c.get("check", "audit_logs") in cis.CHECKS, c["title"]
    for cloud in CLOUDS:
        ids = [str(i) for c in controls for i in c["ids"].get(cloud, [])]
        assert len(ids) == len(set(ids)) and len(ids) > 30


@pytest.fixture
def weak_aws(root, tf, tmp_path, monkeypatch):
    """An orchestrator whose Terraform returns the mocked plan of a stack without image scanning."""
    f = root / "stacks/aws/main.tf"
    f.write_text(f.read_text().replace("scan_on_push = true", "scan_on_push = false"))
    plan = mocked_plan(root, tf, tmp_path / "mock", "aws")
    monkeypatch.setattr(akp.orchestrator, "Terraform", lambda *a: type("T", (), {"plan": lambda self, *a: plan})())
    flow = Orchestrator(root, Scripted(), "x", local_state=True)
    return root, flow, lambda env="prod": asyncio.run(flow.design("aws", env, "deploy", "asha", as_written=True))


def test_a_gap_stops_production_and_warns_in_dev(weak_aws):
    root, flow, design = weak_aws
    run = design()
    assert run.phase == Phase.NEEDS_PERSON and run.digest is None
    assert [f.severity for f in run.findings if f.source == "cis"] == ["block"]
    assert design("dev").phase == Phase.AWAITING_APPROVAL


def except_until(root, day, **extra):
    p = yaml.safe_load((root / "policy.yaml").read_text())
    p["cis"]["exceptions"] = [{"control": "aws 5.1.1", "reason": "Scanned in CI.", "approvedBy": "ravi", "until": day, **extra}]
    (root / "policy.yaml").write_text(yaml.safe_dump(p))


def test_exceptions_are_dated_and_reported(weak_aws):
    root, flow, design = weak_aws
    except_until(root, dt.date.today() + dt.timedelta(1))
    run = design()
    assert run.phase == Phase.AWAITING_APPROVAL and run.cis["exception"] == 1 and run.cis["fail"] == 0
    assert "Approved by ravi" in (flow.store.folder(run.id) / "sealed/cis.md").read_text()
    except_until(root, dt.date.today() - dt.timedelta(1))
    assert design().phase == Phase.NEEDS_PERSON


def test_agents_cannot_grant_exceptions(root):
    assert not any(p.startswith(("cis", "spec.cloud", "spec.kubernetes")) for p in Policy.read(root).agents["mayChange"])


def test_production_needs_named_admins_and_a_private_api(root):
    from akp.compiler import read_catalog
    from akp.load import load
    for old, new, words in [("admins:", "#admins:", "administrator"), ("spec:\n", "spec:\n  kubernetes: {endpoint: public, allowedCidrs: [203.0.113.0/24]}\n", "private Kubernetes API")]:
        f = root / "spec/clouds/aws.yaml"
        keep = f.read_text()
        f.write_text(keep.replace(old, new, 1))
        assert any(words in x.message and x.severity == "block" for x in Policy.read(root).check_spec(load(root, "aws", "prod"), read_catalog(root, "aws")))
        f.write_text(keep)
