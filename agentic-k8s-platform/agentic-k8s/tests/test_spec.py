import json
import re

import pytest
import yaml

from akp.compiler import compile_platform, read_catalog, tfvars
from akp.load import Change, SpecError, load, load_doc, merge, with_changes
from akp.policy import Policy

CLOUDS = ["aws", "azure", "gcp", "oci", "sandbox"]
change = lambda path, value=None, op="set": Change(op=op, path=path, value=value, why="t")


@pytest.mark.parametrize("cloud", CLOUDS)
@pytest.mark.parametrize("env", ["dev", "prod"])
def test_one_spec_fits_every_cloud(root, cloud, env):
    p, catalog = load(root, cloud, env), read_catalog(root, cloud)
    assert not [f for f in Policy.read(root).check_spec(p, catalog) if f.severity == "block"]
    declared = set(re.findall(r'variable "(\w+)"', (root / "stacks/contract.tf").read_text()))
    assert set(tfvars(p, catalog)) == declared


def test_only_the_cloud_section_differs(root):
    docs = [load_doc(root, c, "prod") for c in CLOUDS]
    for d in docs:
        d["spec"].pop("cloud")
    assert all(d == docs[0] for d in docs)


def test_stacks_return_the_same_outputs(root):
    outputs = [set(re.findall(r'output "(\w+)"', (root / f"stacks/{c}/outputs.tf").read_text())) for c in CLOUDS]
    assert all(o == outputs[0] for o in outputs)


def test_same_spec_same_output(root, tmp_path):
    a, b = (compile_platform(root, load(root, "aws", "prod"), tmp_path / x) for x in "ab")
    assert {f.name: f.read_bytes() for f in a.iterdir()} == {f.name: f.read_bytes() for f in b.iterdir()}


def test_layers_merge_by_name():
    assert merge({"l": [{"name": "a", "x": 1, "y": 1}]}, {"l": [{"name": "a", "x": 2}, {"name": "b"}]}) == {"l": [{"name": "a", "x": 2, "y": 1}, {"name": "b"}]}


@pytest.mark.parametrize("c, words", [
    (change("spec.nodePools[general].max", 1), "min is above max"), (change("spec.nodePools[system].spot", True), "system pool"),
    (change("spec.nodePools[ghost].max", 5), "does not exist"), (change("spec.tenancy.tenants[acme]", {"tier": "gold"}), "tier gold"),
    (change("spec.nodePools[general]", op="remove"), "general, which does not exist"), (change("spec.network.podCidr", "10.0.0.0/8"), "overlap"),
    (change("spec.tenancy.tenants[Bad; rm -rf]", {"tier": "standard"}), "cannot read path"), (change("spec.nodePools[general].colour", "red"), "Extra inputs"),
    (change("spec.registries[apps].name", "x"), "does not exist"), (change("spec..max", 1), "cannot read path")])
def test_bad_changes_are_refused_with_a_reason(root, c, words):
    with pytest.raises(SpecError, match=re.escape(words)):
        with_changes(load_doc(root, "aws", "prod"), [c])


def test_good_changes(root):
    doc = load_doc(root, "aws", "prod")
    after, p = with_changes(doc, [change("spec.tenancy.tenants[acme]", {"tier": "enterprise"}), change("spec.buckets[logs]"), change("spec.registries[apps]", op="remove")])
    assert [t.name for t in p.spec.tenancy.tenants] == ["demo", "acme"] and "logs" in p.spec.buckets and not p.spec.registries
    assert len(doc["spec"]["tenancy"]["tenants"]) == 1 and "logs" not in json.dumps(doc)


def test_gitops_isolates_tenants(root, tmp_path):
    compile_platform(root, load(root, "aws", "prod"), tmp_path / "o")
    docs = {d["kind"]: d for d in yaml.safe_load_all((tmp_path / "o/gitops/tenants/demo.yaml").read_text())}
    assert docs["Namespace"]["metadata"]["labels"]["pod-security.kubernetes.io/enforce"] == "restricted"
    policy = docs["NetworkPolicy"]["spec"]
    assert policy["podSelector"] == {} and set(policy["policyTypes"]) == {"Ingress", "Egress"}
    assert "169.254.169.254/32" in policy["egress"][-1]["to"][0]["ipBlock"]["except"]
    assert docs["ResourceQuota"]["spec"]["hard"]["services.loadbalancers"] == "0"
