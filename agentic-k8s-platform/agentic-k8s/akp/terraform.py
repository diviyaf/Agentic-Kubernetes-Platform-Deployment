"""Runs Terraform (or OpenTofu) and reads its plans. Only this module starts a process, and no agent can call it."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

from pydantic import BaseModel

from .policy import Finding, Policy

NOT_FOR_TERRAFORM = ("ANTHROPIC_",)      # cloud code never sees the model's key


class TerraformError(RuntimeError):
    pass


class PlanSummary(BaseModel):
    create: list[str] = []
    update: list[str] = []
    replace: list[str] = []
    delete: list[str] = []

    @property
    def empty(self) -> bool:
        return not (self.create or self.update or self.replace or self.delete)

    def counts(self) -> str:
        return f"{len(self.create)} to create, {len(self.update)} to update, {len(self.replace)} to replace, {len(self.delete)} to delete"


def summarize(plan: dict, key: str = "resource_changes") -> PlanSummary:
    s = PlanSummary()
    for r in plan.get(key, []):
        a = r["change"]["actions"]
        kind = "replace" if "delete" in a and "create" in a else a[0]
        if kind in PlanSummary.model_fields:
            getattr(s, kind).append(r["address"])
    return s


def check_plan(s: PlanSummary, policy: Policy) -> list[Finding]:
    out, gone = [], s.replace + s.delete
    if hit := [a for a in gone if any(a.startswith(t + ".") for t in policy.protectedResources)]:
        out.append(Finding(source="plan", severity="block", message=f"The plan would destroy protected resources: {', '.join(hit)}", fix="Change the spec so that these stay. Approval cannot override this"))
    if len(gone) > policy.limits["maxDestroy"]:
        out.append(Finding(source="plan", severity="block", message=f"The plan destroys {len(gone)} resources, above the limit of {policy.limits['maxDestroy']}: {', '.join(gone[:10])}", fix="If this is intended, a person raises limits.maxDestroy in policy.yaml"))
    return out


class Terraform:
    def __init__(self, folder: Path, binary: str | None = None):
        self.folder = folder
        self.binary = binary or os.getenv("AKP_TF_BIN") or shutil.which("terraform") or shutil.which("tofu")
        if not self.binary:
            raise TerraformError("Terraform is not installed. Install it, or set AKP_TF_BIN")

    def _run(self, *args: str, ok: tuple[int, ...] = (0,)) -> subprocess.CompletedProcess:
        env = {k: v for k, v in os.environ.items() if not k.startswith(NOT_FOR_TERRAFORM)}
        r = subprocess.run([self.binary, *args], cwd=self.folder, env={**env, "TF_IN_AUTOMATION": "1", "TF_INPUT": "0"}, capture_output=True, text=True)
        if r.returncode not in ok:
            raise TerraformError(f"terraform {args[0]} failed:\n{(r.stderr or r.stdout).strip()[-3000:]}")
        return r

    def init(self) -> None:
        self._run("init", "-no-color")

    def plan(self, out: str = "run.tfplan", refresh_only: bool = False) -> dict:
        self.init()
        self._run("plan", "-no-color", f"-out={out}", *(["-refresh-only"] if refresh_only else []))
        return json.loads(self._run("show", "-json", out).stdout)

    def apply(self, plan_file: str = "run.tfplan") -> None:
        """Applies one saved plan and nothing else."""
        self._run("apply", "-no-color", plan_file)

    def outputs(self) -> dict:
        return {k: v["value"] for k, v in json.loads(self._run("output", "-json").stdout).items()}
