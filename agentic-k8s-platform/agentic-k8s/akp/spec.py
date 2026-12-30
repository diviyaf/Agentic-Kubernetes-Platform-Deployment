"""The platform specification. This schema is the contract between people, agents and Terraform."""
from __future__ import annotations

import ipaddress
import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Provider = Literal["aws", "azure", "gcp", "oci", "sandbox"]
Name = Annotated[str, Field(pattern=r"^[a-z]([a-z0-9-]{0,28}[a-z0-9])?$")]
PoolName = Annotated[str, Field(pattern=r"^[a-z][a-z0-9]{0,11}$", description="Up to 12 letters and digits: the strictest cloud limit")]
ACCOUNT = {"aws": r"\d{12}", "azure": r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", "gcp": r"[a-z][a-z0-9-]{4,28}[a-z0-9]",
           "oci": r"ocid1\.(compartment|tenancy)\.oc\d+\.\..+", "sandbox": r".*"}


ADMINS = {"aws": r"arn:aws[a-z-]*:iam::\d{12}:role/.+", "azure": ACCOUNT["azure"], "gcp": r"gke-security-groups@[a-z0-9.-]+",
          "oci": r"ocid1\.group\.oc\d+\.\..+", "sandbox": r".*"}


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class State(Model):
    bucket: str
    resourceGroup: str | None = None
    storageAccount: str | None = None
    namespace: str | None = None


class Cloud(Model):
    provider: Provider
    region: str
    account: str = Field(description="AWS account id, Azure subscription id, GCP project id or OCI compartment OCID")
    admins: str = Field("", description="Who administers the cluster: IAM role ARN, Entra group object id, gke-security-groups@your-domain, or OCI group OCID")
    state: State | None = Field(None, description="Where Terraform keeps its state")

    @model_validator(mode="after")
    def _account(self):
        if not re.fullmatch(ACCOUNT[self.provider], self.account):
            raise ValueError(f"account does not look like a valid {self.provider} account")
        if self.admins and not re.fullmatch(ADMINS[self.provider], self.admins):
            raise ValueError(f"admins does not look like a valid {self.provider} group or role")
        need = {"azure": ["resourceGroup", "storageAccount"], "oci": ["namespace"]}.get(self.provider, [])
        if self.state and (missing := [k for k in need if not getattr(self.state, k)]):
            raise ValueError(f"state on {self.provider} also needs {', '.join(missing)}")
        return self


class Kubernetes(Model):
    version: Annotated[str, Field(pattern=r"^1\.\d{2}$")]
    endpoint: Literal["private", "public"] = "private"
    allowedCidrs: list[str] = Field([], description="Who may reach a public endpoint")


class Network(Model):
    cidr: str
    podCidr: str
    serviceCidr: str
    zones: int = Field(ge=1, le=3)

    @model_validator(mode="after")
    def _ranges(self):
        nets = {k: ipaddress.ip_network(getattr(self, k)) for k in ("cidr", "podCidr", "serviceCidr")}
        if nets["cidr"].prefixlen != 16:
            raise ValueError("cidr must be a /16, because every stack cuts its subnets from one")
        names = list(nets)
        for i, a in enumerate(names):
            for b in names[i + 1:]:
                if nets[a].overlaps(nets[b]):
                    raise ValueError(f"{a} and {b} overlap")
        return self


class Taint(Model):
    key: str
    value: str
    effect: Literal["NoSchedule", "PreferNoSchedule", "NoExecute"] = "NoSchedule"


class NodePool(Model):
    name: PoolName
    system: bool = Field(False, description="Runs cluster services. Exactly one pool is the system pool")
    profile: Literal["general", "compute", "memory"] = "general"
    size: Literal["small", "medium", "large", "xlarge"] = "medium"
    min: int = Field(ge=0, le=1000)
    max: int = Field(ge=1, le=1000)
    spot: bool = False
    diskGb: int = Field(100, ge=50, le=2000)
    labels: dict[str, str] = {}
    taints: list[Taint] = []

    @model_validator(mode="after")
    def _limits(self):
        if self.min > self.max:
            raise ValueError(f"pool {self.name}: min is above max")
        if self.system and (self.spot or self.min < 1 or self.size == "small" or self.taints):
            raise ValueError(f"pool {self.name}: the system pool must be on demand, untainted, at least medium, with min 1 or more")
        return self


class Addons(Model):
    monitoring: bool = True
    policy: bool = True
    externalSecrets: bool = True


class Tier(Model):
    isolation: Literal["shared", "dedicated"] = "shared"
    nodePool: PoolName
    cpu: int = Field(ge=1, le=10_000)
    memoryGb: int = Field(ge=1, le=100_000)
    pods: int = Field(ge=1, le=10_000)


class Tenant(Model):
    name: Name
    tier: str


class Tenancy(Model):
    tiers: dict[str, Tier]
    tenants: list[Tenant] = []


class Protection(Model):
    deletion: bool = True


class Spec(Model):
    cloud: Cloud
    kubernetes: Kubernetes
    network: Network
    nodePools: list[NodePool] = Field(min_length=1, max_length=20)
    registries: list[Name] = []
    buckets: list[Name] = []
    addons: Addons = Addons()
    tenancy: Tenancy
    protection: Protection = Protection()


class Metadata(Model):
    name: Annotated[str, Field(pattern=r"^[a-z][a-z0-9-]{1,18}[a-z0-9]$")]
    environment: Literal["dev", "prod"]
    owner: str


class Platform(Model):
    apiVersion: Literal["akp/v1"]
    kind: Literal["Platform"]
    metadata: Metadata
    spec: Spec

    @model_validator(mode="after")
    def _links(self):
        s, pools = self.spec, {p.name: p for p in self.spec.nodePools}
        for what, names in {"node pool": [p.name for p in s.nodePools], "tenant": [t.name for t in s.tenancy.tenants], "registry": s.registries, "bucket": s.buckets}.items():
            if dup := {n for n in names if names.count(n) > 1}:
                raise ValueError(f"duplicate {what}: {', '.join(sorted(dup))}")
        if sum(p.system for p in s.nodePools) != 1:
            raise ValueError("exactly one node pool must have system: true")
        for n, t in s.tenancy.tiers.items():
            if t.nodePool not in pools:
                raise ValueError(f"tier {n} uses node pool {t.nodePool}, which does not exist")
            if t.isolation == "dedicated" and not pools[t.nodePool].taints:
                raise ValueError(f"tier {n} is dedicated, so pool {t.nodePool} needs a taint to keep others out")
        for t in s.tenancy.tenants:
            if t.tier not in s.tenancy.tiers:
                raise ValueError(f"tenant {t.name} uses tier {t.tier}, which does not exist")
        return self

    @property
    def id(self) -> str:
        return f"{self.metadata.name}-{self.metadata.environment}"
