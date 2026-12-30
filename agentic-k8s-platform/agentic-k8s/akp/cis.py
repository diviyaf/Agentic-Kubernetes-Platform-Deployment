"""Checks a Terraform plan and its manifests against the CIS benchmark of that cloud. Code decides, never a model."""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import yaml
from pydantic import BaseModel

from .policy import Finding, Policy

CHECKS: dict = {}
check = lambda f: CHECKS.setdefault(f.__name__, f)
UNKNOWN = "(known after apply)"


class Result(BaseModel):
    ids: list[str]
    title: str
    status: str            # pass, fail, exception, provider, you
    note: str = ""


class Facts:
    """What will exist: every resource in the plan, changed or not, and every manifest."""
    def __init__(self, cloud: str, plan: dict, gitops: Path):
        self.cloud, self.resources = cloud, {}
        self.admins = ((plan.get("variables") or {}).get("admins") or {}).get("value")
        code = {(r["type"], r["name"]): r.get("expressions", {}) for r in ((plan.get("configuration") or {}).get("root_module") or {}).get("resources", []) if r["mode"] != "data"}
        for r in plan.get("resource_changes", []):
            c = r["change"]
            if r.get("mode") != "data" and c.get("after") is not None:
                self.resources.setdefault(r["type"], []).append({**_known(c["after"], c.get("after_unknown") or {}), "_code": code.get((r["type"], r["name"]), {})})
        self.docs = [d for f in sorted(gitops.rglob("*.yaml")) if "vendor" not in f.parts for d in yaml.safe_load_all(f.read_text()) if d]
        self.vendored = {f.name for f in (gitops / "vendor").glob("*.yaml")}

    def all(self, kind: str) -> list[dict]:
        return self.resources.get(kind, [])

    def every(self, kind: str, test) -> bool:
        """True only if there is at least one. A missing resource never passes."""
        return bool(self.all(kind)) and all(test(x) for x in self.all(kind))

    def k8s(self, kind: str) -> list[dict]:
        return [d for d in self.docs if d["kind"] == kind]

    def denies(self, name: str, action: str = "Deny") -> bool:
        return any(d["metadata"]["name"] == name and d["spec"].get("failurePolicy") == "Fail" for d in self.k8s("ValidatingAdmissionPolicy")) and \
            any(d["spec"]["policyName"] == name and action in d["spec"]["validationActions"] for d in self.k8s("ValidatingAdmissionPolicyBinding"))


def _known(after, unknown):
    """Marks values that the cloud will fill in."""
    if unknown is True:
        return UNKNOWN
    if isinstance(after, dict):
        u = unknown if isinstance(unknown, dict) else {}
        return {k: _known(after.get(k), u.get(k)) for k in {*after, *(k for k, v in u.items() if v)}}
    if isinstance(after, list):
        u = unknown if isinstance(unknown, list) else []
        return [_known(x, u[i] if i < len(u) else None) for i, x in enumerate(after)]
    return after


def dig(x, path: str):
    """dig(cluster, 'vpc_config.0.endpoint_public_access'), or None when any part is missing."""
    for key in path.split("."):
        x = x[int(key)] if isinstance(x, list) and key.isdigit() and int(key) < len(x) else x.get(key) if isinstance(x, dict) else None
        if x is None:
            return None
    return x


def is_set(resource: dict, path: str) -> bool:
    """True if there is a value and our own Terraform sets it. Providers also report values that nobody set,
    and counting those would pass a control that is not met."""
    code = resource["_code"]
    for key in path.split("."):
        code = code[0] if isinstance(code, list) and code else code
        if not key.isdigit():
            code = code.get(key) if isinstance(code, dict) else None
        if code is None:
            return False
    return bool(dig(resource, path))


CLUSTER = {"aws": "aws_eks_cluster", "azure": "azurerm_kubernetes_cluster", "gcp": "google_container_cluster", "oci": "oci_containerengine_cluster"}


def cluster(f: Facts, path: str, *want) -> bool:
    return f.every(CLUSTER[f.cloud], lambda c: dig(c, path) in want if want else is_set(c, path))


# ---- the cloud ----
@check
def audit_logs(f):
    if f.cloud == "aws":
        return cluster(f, "enabled_cluster_log_types") and all({"api", "audit", "authenticator", "controllerManager", "scheduler"} <= set(c["enabled_cluster_log_types"]) for c in f.all(CLUSTER["aws"]))
    if f.cloud == "azure":
        return f.every("azurerm_monitor_diagnostic_setting", lambda d: {"kube-apiserver", "kube-audit", "kube-audit-admin", "guard"} <= {x.get("category") for x in d["enabled_log"]}) and \
            f.every("azurerm_log_analytics_workspace", lambda w: w["retention_in_days"] >= 90)
    return f.every(CLUSTER["gcp"], lambda c: {"SYSTEM_COMPONENTS", "APISERVER"} <= set(dig(c, "logging_config.0.enable_components") or [])) and cluster(f, "monitoring_config.0.enable_components")


@check
def audit_retention(f): return f.every("aws_cloudwatch_log_group", lambda g: (g["retention_in_days"] or 0) >= 365 and is_set(g, "kms_key_id"))


@check
def no_client_certificates(f): return cluster(f, "master_auth.0.client_certificate_config.0.issue_client_certificate", False)


@check
def named_admins(f):
    if f.cloud == "aws":
        return bool(f.all("aws_eks_access_policy_association")) and cluster(f, "access_config.0.bootstrap_cluster_creator_admin_permissions", False)
    if f.cloud == "azure":
        return any("RBAC Cluster Admin" in (r.get("role_definition_name") or "") and r.get("principal_type") == "Group" for r in f.all("azurerm_role_assignment"))
    if f.cloud == "gcp":
        return bool(f.admins) and cluster(f, "authenticator_groups_config.0.security_group", f.admins)
    return any(p["name"].endswith("-admins") for p in f.all("oci_identity_policy"))


@check
def cloud_sign_in(f):
    if f.cloud == "aws":
        return cluster(f, "access_config.0.authentication_mode", "API")
    if f.cloud == "azure":
        return cluster(f, "local_account_disabled", True) and cluster(f, "azure_active_directory_role_based_access_control.0.azure_rbac_enabled", True)
    return bool(f.all(CLUSTER["gcp"])) and not any(c.get("enable_legacy_abac") is True for c in f.all(CLUSTER["gcp"]))


@check
def workload_identity(f):
    if f.cloud == "aws":
        return any(a["addon_name"] == "eks-pod-identity-agent" for a in f.all("aws_eks_addon")) and f.every("aws_launch_template", lambda t: dig(t, "metadata_options.0.http_put_response_hop_limit") == 1 and dig(t, "metadata_options.0.http_tokens") == "required")
    if f.cloud == "azure":
        return cluster(f, "workload_identity_enabled", True)
    if f.cloud == "gcp":
        return cluster(f, "workload_identity_config.0.workload_pool") and f.every("google_container_node_pool", lambda p: dig(p, "node_config.0.workload_metadata_config.0.mode") == "GKE_METADATA")
    return cluster(f, "type", "ENHANCED_CLUSTER")


@check
def node_identity(f): return f.every("google_container_node_pool", lambda p: is_set(p, "node_config.0.service_account"))


@check
def network_policy_engine(f):
    if f.cloud == "aws":
        return any(a["addon_name"] == "vpc-cni" and '"enableNetworkPolicy":"true"' in (a["configuration_values"] or "").replace(" ", "") for a in f.all("aws_eks_addon"))
    if f.cloud == "azure":
        return cluster(f, "network_profile.0.network_policy", "cilium", "calico", "azure")
    if f.cloud == "gcp":
        return cluster(f, "datapath_provider", "ADVANCED_DATAPATH")
    return "calico.yaml" in f.vendored      # Oracle's own pod network does not enforce them


@check
def image_scanning(f):
    if f.cloud == "aws":
        return f.every("aws_ecr_repository", lambda r: dig(r, "image_scanning_configuration.0.scan_on_push") is True)
    return any(s["service"] == "containerscanning.googleapis.com" for s in f.all("google_project_service")) and f.every("google_artifact_registry_repository", lambda r: dig(r, "vulnerability_scanning_config.0.enablement_config") == "INHERITED")


@check
def pull_only(f):
    if f.cloud == "aws":
        got = {p["policy_arn"].split("/")[-1] for p in f.all("aws_iam_role_policy_attachment") if "ContainerRegistry" in p["policy_arn"]}
        return got == {"AmazonEC2ContainerRegistryPullOnly"}
    if f.cloud == "azure":
        return {r["role_definition_name"] for r in f.all("azurerm_role_assignment") if (r["role_definition_name"] or "").startswith("Acr")} == {"AcrPull"}
    return f.every("google_artifact_registry_repository_iam_member", lambda m: m["role"] == "roles/artifactregistry.reader")


@check
def secrets_key(f):
    return cluster(f, {"aws": "encryption_config.0.provider.0.key_arn", "azure": "key_management_service.0.key_vault_key_id", "gcp": "database_encryption.0.key_name", "oci": "kms_key_id"}[f.cloud])


@check
def private_api(f):
    if f.cloud == "aws":
        return cluster(f, "vpc_config.0.endpoint_public_access", False) and cluster(f, "vpc_config.0.endpoint_private_access", True)
    if f.cloud == "azure":
        return cluster(f, "private_cluster_enabled", True)
    if f.cloud == "gcp":
        return cluster(f, "private_cluster_config.0.enable_private_endpoint", True) and \
            f.every(CLUSTER["gcp"], lambda c: "0.0.0.0/0" not in {b["cidr_block"] for b in dig(c, "master_authorized_networks_config.0.cidr_blocks") or [{"cidr_block": "0.0.0.0/0"}]})
    return cluster(f, "endpoint_config.0.is_public_ip_enabled", False)


@check
def private_nodes(f):
    if f.cloud == "aws":
        return bool(f.all("aws_subnet")) and not any(s.get("map_public_ip_on_launch") is True for s in f.all("aws_subnet")) and not any(dig(t, "network_interfaces.0") for t in f.all("aws_launch_template"))
    if f.cloud == "azure":
        return bool(f.all(CLUSTER["azure"])) and not any(dig(c, "default_node_pool.0.node_public_ip_enabled") is True for c in f.all(CLUSTER["azure"])) and not any(p.get("node_public_ip_enabled") is True for p in f.all("azurerm_kubernetes_cluster_node_pool"))
    if f.cloud == "gcp":
        return cluster(f, "private_cluster_config.0.enable_private_nodes", True)
    inside = [s for s in f.all("oci_core_subnet") if s["dns_label"] in ("nodes", "pods")]
    return len(inside) == 2 and all(s["prohibit_public_ip_on_vnic"] is True for s in inside)


pools = lambda f, test: f.every("google_container_node_pool", lambda p: test(p))


@check
def node_upkeep(f): return cluster(f, "release_channel.0.channel", "REGULAR", "STABLE", "EXTENDED") and pools(f, lambda p: dig(p, "node_config.0.image_type") == "COS_CONTAINERD" and dig(p, "management.0.auto_repair") is True and dig(p, "management.0.auto_upgrade") is True)


@check
def shielded_nodes(f): return cluster(f, "enable_shielded_nodes", True) and pools(f, lambda p: dig(p, "node_config.0.shielded_instance_config.0.enable_secure_boot") is True and dig(p, "node_config.0.shielded_instance_config.0.enable_integrity_monitoring") is True)


@check
def flow_logs(f): return cluster(f, "enable_intranode_visibility", True) and f.every("google_compute_subnetwork", lambda s: bool(dig(s, "log_config.0")))


@check
def vpc_native(f): return cluster(f, "ip_allocation_policy.0.cluster_secondary_range_name")


@check
def boot_disk_key(f): return pools(f, lambda p: is_set(p, "node_config.0.boot_disk_kms_key"))


@check
def no_alpha(f): return bool(f.all(CLUSTER["gcp"])) and not any(c.get("enable_kubernetes_alpha") is True for c in f.all(CLUSTER["gcp"]))


@check
def security_posture(f): return cluster(f, "security_posture_config.0.mode", "BASIC", "ENTERPRISE")


# ---- inside the cluster ----
tenants = lambda f: [n for n in f.k8s("Namespace") if "akp.dev/tenant" in n["metadata"].get("labels", {})]
name = lambda d: d["metadata"]["name"]


@check
def pod_security(f): return all(n["metadata"]["labels"].get("pod-security.kubernetes.io/enforce") == "restricted" for n in tenants(f))


@check
def network_policies(f): return {name(n) for n in f.k8s("Namespace")} <= {p["metadata"]["namespace"] for p in f.k8s("NetworkPolicy") if p["spec"]["podSelector"] == {}}


@check
def tenant_namespaces(f): return {name(n) for n in tenants(f)} <= {q["metadata"]["namespace"] for q in f.k8s("ResourceQuota")}


@check
def default_service_account(f): return {name(n) for n in tenants(f)} <= {s["metadata"]["namespace"] for s in f.k8s("ServiceAccount") if name(s) == "default" and s.get("automountServiceAccountToken") is False} and f.denies("akp-own-service-account")


@check
def external_secrets(f): return any(name(a) == "external-secrets" for a in f.k8s("Application"))


@check
def tenant_roles(f): return f.denies("akp-tenant-roles")


@check
def tenant_cluster_rights(f): return f.denies("akp-cluster-rights")


@check
def no_anonymous_rights(f): return f.denies("akp-cluster-rights")


@check
def secrets_as_files(f): return f.denies("akp-secrets-as-files", "Warn")     # CIS says "prefer", so this warns


@check
def default_namespace(f): return f.denies("akp-default-namespace")


@check
def approved_images(f): return f.denies("akp-images")


# ---- the report ----
def read(root: Path) -> dict:
    return yaml.safe_load((root / "cis" / "controls.yaml").read_text())


def evaluate(root: Path, cloud: str, plan: dict, gitops: Path, policy: Policy) -> list[Result]:
    if cloud == "sandbox":                      # a pretend cloud has no benchmark
        return []
    facts, out, today = Facts(cloud, plan, gitops), [], dt.date.today()
    allowed = {}
    for e in policy.cis["exceptions"]:
        if missing := {"control", "reason", "approvedBy", "until"} - set(e):
            raise ValueError(f"CIS exception in policy.yaml needs {', '.join(sorted(missing))}")
        if e["until"] >= today:
            allowed[e["control"]] = e
    for c in read(root)["controls"]:
        ids = [str(i) for i in c["ids"].get(cloud, [])]
        if not ids:
            continue
        if "check" not in c:
            status = "provider" if "provider" in c else "you"
            out.append(Result(ids=ids, title=c["title"], status=status, note=c[status]))
        elif CHECKS[c["check"]](facts):
            out.append(Result(ids=ids, title=c["title"], status="pass"))
        else:
            excused = [i for i in ids if f"{cloud} {i}" in allowed]
            if excused:
                e = allowed[f"{cloud} {excused[0]}"]
                out.append(Result(ids=excused, title=c["title"], status="exception", note=f"{e['reason']} Approved by {e['approvedBy']} until {e['until']}"))
            if rest := [i for i in ids if i not in excused]:
                out.append(Result(ids=rest, title=c["title"], status="fail"))
    return out


def findings(results: list[Result], policy: Policy, env: str) -> list[Finding]:
    severity = "block" if env in policy.cis["enforce"] else "warn"
    return [Finding(source="cis", severity=severity, message=f"CIS {', '.join(r.ids)} not met: {r.title}", fix="Correct the spec or stack, or record a dated exception in policy.yaml") for r in results if r.status == "fail"]


def count(results: list[Result]) -> dict[str, int]:
    return {s: sum(len(r.ids) for r in results if r.status == s) for s in ("pass", "fail", "exception", "provider", "you")}


def report(root: Path, cloud: str, results: list[Result]) -> str:
    if not results:
        return "The sandbox has no CIS benchmark.\n"
    b, n = read(root)["benchmarks"][cloud], count(results)
    label = {"pass": "Checked by code", "fail": "**NOT MET**", "exception": "Exception", "provider": "Done by the cloud", "you": "**Yours to do**"}
    lines = [f"## {b['name']}", "", f"Numbered as in version {b['version']}. CIS now lists {b['published']}, so compare the two before an audit.", "",
             f"{n['pass']} controls checked by code and met, {n['fail']} not met, {n['exception']} excepted, {n['provider']} done by the cloud, {n['you']} yours to do.", "",
             "| Controls | What it asks | Status | Note |", "|---|---|---|---|"]
    return "\n".join(lines + [f"| {', '.join(r.ids)} | {r.title} | {label[r.status]} | {r.note} |" for r in results]) + "\n"
