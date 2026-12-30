"""Plans every cloud stack against mocked providers: real provider schemas, no account, nothing created.
The CIS checks then read those plans, exactly as they read a real one."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from akp import cis
from akp.compiler import compile_platform
from akp.load import load
from akp.policy import Policy

CLOUDS = ["aws", "azure", "gcp", "oci"]


def mocked_plan(root, tf, out, cloud, check=True) -> dict:
    """check=False also returns the plan of a stack that fails its own assertions."""
    infra = compile_platform(root, load(root, cloud, "prod"), out, local_state=True)
    shutil.copy(Path(__file__).parent / "stacks" / f"{cloud}.tftest.hcl", infra)
    init = subprocess.run([tf, "init", "-backend=false", "-no-color"], cwd=infra, capture_output=True, text=True)
    if init.returncode:
        pytest.skip("provider download failed: " + init.stderr[-200:])
    r = subprocess.run([tf, "test", "-json", "-verbose"], cwd=infra, capture_output=True, text=True)
    lines = [json.loads(x) for x in r.stdout.splitlines()]
    assert not check or r.returncode == 0, "\n".join(x["@message"] + " " + (x.get("diagnostic") or {}).get("detail", "") for x in lines if x["@level"] == "error") + r.stderr
    return next(x["test_plan"] for x in lines if x["type"] == "test_plan")


@pytest.mark.parametrize("cloud", CLOUDS)
def test_stack_is_secure_and_meets_cis(root, tf, tmp_path, cloud):
    plan = mocked_plan(root, tf, tmp_path / "out", cloud)
    results = cis.evaluate(root, cloud, plan, tmp_path / "out/gitops", Policy.read(root))
    assert not [f"{r.ids} {r.title}" for r in results if r.status == "fail"]
    assert cis.count(results)["pass"] > 20
