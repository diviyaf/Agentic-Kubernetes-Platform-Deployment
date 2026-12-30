"""The customer examples must stay valid: people copy them."""
import shutil
from pathlib import Path

import pytest
import yaml
from test_stacks import mocked_plan

from akp import cis
from akp.compiler import read_catalog
from akp.gitops import registry
from akp.load import load
from akp.policy import Policy

EXAMPLES = Path(__file__).parents[1] / "examples"
CASES = [("retailer", "aws"), ("retailer", "oci"), ("bank", "azure"), ("startup", "gcp")]


def use(root, customer):
    shutil.rmtree(root / "spec")
    shutil.copytree(EXAMPLES / customer / "spec", root / "spec")
    return root


@pytest.mark.parametrize("env", ["dev", "prod"])
@pytest.mark.parametrize("customer, cloud", CASES)
def test_example_passes_every_guardrail(root, customer, cloud, env):
    use(root, customer)
    assert not Policy.read(root).check_spec(load(root, cloud, env), read_catalog(root, cloud))


@pytest.mark.parametrize("customer, cloud", CASES)
def test_example_plans_and_meets_cis(root, tf, tmp_path, customer, cloud):
    use(root, customer)
    plan = mocked_plan(root, tf, tmp_path / "out", cloud, check=False)
    assert not [r.title for r in cis.evaluate(root, cloud, plan, tmp_path / "out/gitops", Policy.read(root)) if r.status == "fail"]


def test_example_workload_uses_its_own_registry(root):
    docs = list(yaml.safe_load_all((EXAMPLES / "bank/workload.yaml").read_text()))
    image = next(d for d in docs if d["kind"] == "Deployment")["spec"]["template"]["spec"]["containers"][0]["image"]
    assert image.startswith(registry(load(use(root, "bank"), "azure", "prod")))
