"""Guardrails that code enforces. A model can add concerns to these, but never remove one."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel

from .load import Change, parse_path
from .spec import Platform


class Finding(BaseModel):
    source: str
    severity: Literal["block", "warn"]
    message: str
    fix: str = ""


class Policy(BaseModel):
    limits: dict
    supportedVersions: list[str]
    protectedResources: list[str]
    approval: dict
    cis: dict
    agents: dict

    @classmethod
    def read(cls, root: Path) -> "Policy":
        return cls.model_validate(yaml.safe_load((root / "policy.yaml").read_text()))

    def check_changes(self, changes: list[Change]) -> list[Finding]:
        """Agents may touch only the listed parts of the spec."""
        allowed = [parse_path(p) for p in self.agents["mayChange"]]
        return [Finding(source="scope", severity="block", message=f"{c.path} is outside what agents may change", fix=f"Stay within: {', '.join(self.agents['mayChange'])}")
                for c in changes if not any(parse_path(c.path)[:len(a)] == a for a in allowed)]

    def check_spec(self, p: Platform, catalog: dict) -> list[Finding]:
        s, out, prod = p.spec, [], p.metadata.environment == "prod"
        block = lambda m, fix: out.append(Finding(source="policy", severity="block", message=m, fix=fix))
        warn = lambda m, fix: out.append(Finding(source="policy", severity="warn", message=m, fix=fix))
        if s.kubernetes.version not in self.supportedVersions or s.kubernetes.version not in catalog["kubernetes"]:
            block(f"Kubernetes {s.kubernetes.version} is not on the supported list", f"Use one of {', '.join(self.supportedVersions)}")
        if s.kubernetes.endpoint == "public" and (not s.kubernetes.allowedCidrs or "0.0.0.0/0" in s.kubernetes.allowedCidrs):
            block("The Kubernetes API would be open to the internet", "Make the endpoint private or list allowedCidrs")
        if prod and s.cloud.provider != "sandbox":
            if s.kubernetes.endpoint == "public":
                block("CIS asks for a private Kubernetes API in production", "Set spec.kubernetes.endpoint to private")
            if not s.cloud.admins:
                block("Nobody is named as cluster administrator", "Set spec.cloud.admins in spec/clouds")
        limit, vcpu = self.limits["maxVcpu"][p.metadata.environment], max_vcpu(p, catalog)
        if vcpu > limit:
            block(f"Node pools could grow to {vcpu} vCPU, above the limit of {limit}", "Lower max on a pool, or ask a person to raise the limit")
        system = next(x for x in s.nodePools if x.system)
        if prod:
            if s.network.zones < 3:
                block("Production must span 3 zones", "Set spec.network.zones to 3")
            if system.min < 3:
                block("The production system pool needs a node in every zone", "Set its min to 3 or more")
            if not s.protection.deletion:
                block("Production must have deletion protection", "Set spec.protection.deletion to true")
        for pool in s.nodePools:
            if pool.max < s.network.zones:
                warn(f"Pool {pool.name} cannot place a node in every zone", f"Set max to {s.network.zones} or more")
        for name, t in s.tenancy.tiers.items():
            pool, users = next(x for x in s.nodePools if x.name == t.nodePool), [x for x in s.tenancy.tenants if x.tier == name]
            size = catalog["machines"][pool.profile][pool.size]
            if pool.spot and users:
                block(f"Tenants on tier {name} would run on spot nodes, which can disappear", "Use an on-demand pool")
            if t.cpu * len(users) > 2 * pool.max * size["vcpu"]:
                warn(f"Tier {name} promises {t.cpu * len(users)} vCPU, over twice what pool {pool.name} can reach ({pool.max * size['vcpu']})", f"Raise max on {pool.name}")
        return out


def max_vcpu(p: Platform, catalog: dict) -> int:
    return sum(x.max * catalog["machines"][x.profile][x.size]["vcpu"] for x in p.spec.nodePools)


SECRET = re.compile(r"AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY|sk-ant-|gh[pousr]_[A-Za-z0-9]{30}|AIza[0-9A-Za-z_-]{35}|(?i:password|secret|token)\s*[=:]\s*\S{8}")


def has_secret(text: str) -> bool:
    return bool(SECRET.search(text))
