"""Writes docs/CIS.md from mocked plans of all four clouds. Use: AKP_TF_BIN=terraform python scripts/cis_report.py"""
import os
import shutil
import sys
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root), str(root / "tests")]
from akp import cis  # noqa: E402
from akp.policy import Policy  # noqa: E402
from test_stacks import CLOUDS, mocked_plan  # noqa: E402

out = ["# CIS benchmark coverage", "", "Made by `scripts/cis_report.py` from the production spec, planned against mocked clouds. `akp cis RUN` prints the same report for a real plan.", "",
       "**This is not a CIS certification.** \"Checked by code\" means the planned configuration meets the control. It does not prove how a running cluster behaves.", ""]
for cloud in CLOUDS:
    with tempfile.TemporaryDirectory() as d:
        plan = mocked_plan(root, os.environ.get("AKP_TF_BIN") or shutil.which("terraform"), Path(d), cloud)
        out.append(cis.report(root, cloud, cis.evaluate(root, cloud, plan, Path(d) / "gitops", Policy.read(root))))
(root / "docs" / "CIS.md").write_text("\n".join(out))
