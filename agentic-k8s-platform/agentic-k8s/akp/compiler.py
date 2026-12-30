"""Turns a spec into a self-contained Terraform folder. No model is involved: same spec, same output."""
from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import yaml

from .gitops import render
from .spec import Platform


def read_catalog(root: Path, provider: str) -> dict:
    return yaml.safe_load((root / "catalog" / f"{provider}.yaml").read_text())


def tfvars(p: Platform, catalog: dict) -> dict:
    """The contract every stack accepts. See stacks/contract.tf."""
    s = p.spec
    pools = {}
    for x in s.nodePools:
        m = catalog["machines"][x.profile][x.size]
        pools[x.name] = {"system": x.system, "machine_type": m["type"], "vcpu": m["vcpu"], "memory_gb": m["memoryGb"], "min": x.min, "max": x.max, "spot": x.spot,
                         "disk_gb": x.diskGb, "labels": {"akp.dev/pool": x.name, **x.labels}, "taints": [t.model_dump() for t in x.taints] + ([{"key": "akp.dev/spot", "value": "true", "effect": "NoSchedule"}] if x.spot else [])}
    return {"name": p.id, "region": s.cloud.region, "account": s.cloud.account, "admins": s.cloud.admins, "kubernetes_version": catalog["kubernetes"][s.kubernetes.version],
            "private_endpoint": s.kubernetes.endpoint == "private", "allowed_cidrs": s.kubernetes.allowedCidrs, "network_cidr": s.network.cidr,
            "pod_cidr": s.network.podCidr, "service_cidr": s.network.serviceCidr, "zones": s.network.zones, "node_pools": pools, "registries": s.registries,
            "buckets": s.buckets, "deletion_protection": s.protection.deletion,
            "tags": {"platform": p.metadata.name, "environment": p.metadata.environment, "owner": p.metadata.owner, "managed-by": "akp"}}


def backend(p: Platform) -> dict | None:
    c, key = p.spec.cloud, f"{p.id}/terraform.tfstate"
    if not c.state:
        return None
    b = {"aws": lambda s: {"s3": {"bucket": s.bucket, "key": key, "region": c.region, "encrypt": True, "use_lockfile": True}},
         "azure": lambda s: {"azurerm": {"resource_group_name": s.resourceGroup, "storage_account_name": s.storageAccount, "container_name": s.bucket, "key": key, "use_azuread_auth": True}},
         "gcp": lambda s: {"gcs": {"bucket": s.bucket, "prefix": p.id}},
         "oci": lambda s: {"oci": {"bucket": s.bucket, "namespace": s.namespace, "key": key, "region": c.region}}}[c.provider](c.state)
    return {"terraform": {"backend": b}}


def compile_platform(root: Path, p: Platform, out: Path, local_state: bool = False) -> Path:
    catalog, infra = read_catalog(root, p.spec.cloud.provider), out / "infra"
    keep = {".terraform", ".terraform.lock.hcl", "terraform.tfstate", "terraform.tfstate.backup"}
    infra.mkdir(parents=True, exist_ok=True)
    for f in infra.iterdir():
        if f.name not in keep:
            shutil.rmtree(f) if f.is_dir() else f.unlink()
    shutil.copy(root / "stacks" / "contract.tf", infra)
    for f in (root / "stacks" / p.spec.cloud.provider).glob("*.tf"):
        shutil.copy(f, infra)
    dump = lambda name, data: (infra / name).write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    dump("platform.auto.tfvars.json", tfvars(p, catalog))
    if not local_state and (b := backend(p)):
        dump("backend.tf.json", b)
    shutil.rmtree(out / "gitops", ignore_errors=True)
    render(root, p, out / "gitops")
    return infra


def digest(*paths: Path) -> str:
    """Fingerprint of exactly what a person approves."""
    h = hashlib.sha256()
    for base in paths:
        files = sorted(f for f in base.rglob("*") if f.is_file()) if base.is_dir() else [base]
        for f in files:
            h.update(str(f.relative_to(base.parent)).encode() + b"\0" + f.read_bytes() + b"\0")
    return h.hexdigest()
