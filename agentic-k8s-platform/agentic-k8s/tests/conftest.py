import os
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TF = os.getenv("AKP_TF_BIN") or shutil.which("terraform") or shutil.which("tofu")


@pytest.fixture
def root(tmp_path):
    """A private copy of the project, so that tests can break it."""
    for d in ("spec", "catalog", "stacks", "cis", "vendor"):
        shutil.copytree(ROOT / d, tmp_path / d)
    shutil.copy(ROOT / "policy.yaml", tmp_path)
    return tmp_path


@pytest.fixture
def tf():
    if not TF:
        pytest.skip("Terraform is not installed")
    return TF
