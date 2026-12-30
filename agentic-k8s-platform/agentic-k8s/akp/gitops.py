"""Kubernetes manifests from the spec: tenants and add-ons. Commit the output, and Argo CD applies it."""
from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

import yaml

from .spec import Platform, Tenant

CHARTS = {  # add-on: (repository, chart, version, namespace)
    "monitoring": ("https://prometheus-community.github.io/helm-charts", "kube-prometheus-stack", "96.11.1", "monitoring"),
    "policy": ("https://kyverno.github.io/kyverno", "kyverno", "3.9.2", "kyverno"),
    "externalSecrets": ("https://charts.external-secrets.io", "external-secrets", "3.0.0", "external-secrets"),
}
LEVELS = {"monitoring": "privileged", "kyverno": "restricted", "external-secrets": "restricted"}      # monitoring reads host metrics
KUBE_BENCH = "docker.io/aquasec/kube-bench:v0.17.0"      # mirror it to your registry and pin its digest
AUTOSCALER = ("https://kubernetes.github.io/autoscaler", "cluster-autoscaler", "9.61.0", "kube-system")


def tenant_manifests(p: Platform, t: Tenant) -> list[dict]:
    tier, ns = p.spec.tenancy.tiers[t.tier], f"tenant-{t.name}"
    pool = next(x for x in p.spec.nodePools if x.name == tier.nodePool)
    meta = lambda name: {"name": name, "namespace": ns}
    peer = lambda ns_name: {"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": ns_name}}}
    return [
        {"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": ns, "labels": {
            "akp.dev/tenant": t.name, "akp.dev/tier": t.tier, "akp.dev/pool": pool.name, "pod-security.kubernetes.io/enforce": "restricted"}}},
        {"apiVersion": "v1", "kind": "ServiceAccount", "metadata": meta("default"), "automountServiceAccountToken": False},
        {"apiVersion": "v1", "kind": "ResourceQuota", "metadata": meta("quota"), "spec": {"hard": {
            "requests.cpu": str(tier.cpu), "requests.memory": f"{tier.memoryGb}Gi", "limits.memory": f"{tier.memoryGb}Gi", "pods": str(tier.pods), "services.loadbalancers": "0"}}},
        {"apiVersion": "v1", "kind": "LimitRange", "metadata": meta("defaults"), "spec": {"limits": [
            {"type": "Container", "defaultRequest": {"cpu": "100m", "memory": "128Mi"}, "default": {"memory": "256Mi"}}]}},
        {"apiVersion": "networking.k8s.io/v1", "kind": "NetworkPolicy", "metadata": meta("isolate"), "spec": {
            "podSelector": {}, "policyTypes": ["Ingress", "Egress"],
            "ingress": [{"from": [{"podSelector": {}}, peer("gateway"), peer("monitoring")]}],
            "egress": [{"to": [{"podSelector": {}}]},
                       {"to": [peer("kube-system")], "ports": [{"protocol": x, "port": 53} for x in ("UDP", "TCP")]},
                       {"to": [{"ipBlock": {"cidr": "0.0.0.0/0", "except": [p.spec.network.cidr, p.spec.network.podCidr, p.spec.network.serviceCidr, "169.254.169.254/32"]}}]}]}},
    ]


TENANTS = {"namespaceSelector": {"matchExpressions": [{"key": "akp.dev/tenant", "operator": "Exists"}]}}
PEOPLE = [{"name": "not-the-control-plane", "expression": "!request.userInfo.username.startsWith('system:')"}]


def registry(p: Platform) -> str:
    """Where this platform's images live. It must match the registries output of the stack."""
    c, suffix = p.spec.cloud, hashlib.md5(f"{p.spec.cloud.account}/{p.id}".encode()).hexdigest()[:6]
    return {"aws": f"{c.account}.dkr.ecr.{c.region}.amazonaws.com/{p.id}/", "azure": f"{p.id.replace('-', '')}{suffix}.azurecr.io/",
            "gcp": f"{c.region}-docker.pkg.dev/{c.account}/{p.id}-", "sandbox": f"registry.sandbox/{p.id}/",
            "oci": f"ocir.{c.region}.oci.oraclecloud.com/{c.state.namespace if c.state else 'unset'}/{p.id}/"}[c.provider]


def admission(name: str, resources: list[tuple[str, list[str]]], rules: list[tuple[str, str]], variables: dict | None = None, where: dict | None = None,
              actions: tuple = ("Deny",), conditions: list | None = None) -> list[dict]:
    """One rule that the API server itself enforces, so it works before any add-on is installed."""
    api = "admissionregistration.k8s.io/v1"
    return [
        {"apiVersion": api, "kind": "ValidatingAdmissionPolicy", "metadata": {"name": name}, "spec": {
            "failurePolicy": "Fail", **({"matchConditions": conditions} if conditions else {}),
            "matchConstraints": {"resourceRules": [{"apiGroups": [g], "apiVersions": ["v1"], "operations": ["CREATE", "UPDATE"], "resources": r} for g, r in resources]},
            "variables": [{"name": k, "expression": v} for k, v in (variables or {}).items()],
            "validations": [{"expression": e, "message": m} for e, m in rules]}},
        {"apiVersion": api, "kind": "ValidatingAdmissionPolicyBinding", "metadata": {"name": name}, "spec": {
            "policyName": name, "validationActions": list(actions), **({"matchResources": where} if where else {})}},
    ]


def baseline(p: Platform) -> dict[str, list[dict]]:
    pods, rbac = [("", ["pods", "pods/ephemeralcontainers"])], "rbac.authorization.k8s.io"
    every = {"all": "object.spec.containers + object.spec.?initContainers.orValue([]) + object.spec.?ephemeralContainers.orValue([])"}
    subjects = {"who": "object.?subjects.orValue([])"}
    return {
        "images": admission("akp-images", pods, [
            ("variables.all.all(c, c.image.contains('@sha256:'))", "Images must be pinned by digest (image@sha256:...)"),
            (f"variables.all.all(c, c.image.startsWith('{registry(p)}'))", f"Images must come from {registry(p)}")], every, TENANTS),
        "own-service-account": admission("akp-own-service-account", pods, [
            ("object.spec.?serviceAccountName.orValue('default') != 'default' || !object.spec.?automountServiceAccountToken.orValue(false)", "The default service account must not mount a token. Give the workload its own service account")], None, TENANTS),
        "secrets-as-files": admission("akp-secrets-as-files", pods, [
            ("variables.all.all(c, c.?env.orValue([]).all(e, !has(e.valueFrom) || !has(e.valueFrom.secretKeyRef)) && c.?envFrom.orValue([]).all(e, !has(e.secretRef)))", "Mount secrets as files. Environment variables leak into logs and child processes")],
            every, TENANTS, ("Warn", "Audit")),
        "default-namespace": admission("akp-default-namespace", pods, [("false", "Do not run anything in the default namespace")], None,
                                       {"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "default"}}}),
        "tenant-roles": admission("akp-tenant-roles", [(rbac, ["roles", "rolebindings"])], [
            ("object.kind != 'Role' || object.?rules.orValue([]).all(r, !r.verbs.exists(v, v in ['*', 'bind', 'escalate', 'impersonate']) && !r.?resources.orValue([]).exists(x, x in ['*', 'serviceaccounts/token']) && !r.?apiGroups.orValue([]).exists(g, g == '*'))",
             "Tenant roles may not use wildcards, bind, escalate, impersonate or create service account tokens"),
            ("object.kind != 'RoleBinding' || object.roleRef.kind == 'Role' || object.roleRef.name in ['view', 'edit']", "In a tenant namespace, bind a Role, or the view or edit ClusterRole")], None, TENANTS),
        "cluster-rights": admission("akp-cluster-rights", [(rbac, ["clusterrolebindings", "rolebindings"])], [
            ("variables.who.all(s, !(s.kind in ['Group', 'User'] && s.name in ['system:anonymous', 'system:unauthenticated', 'system:authenticated', 'system:masters', 'system:serviceaccounts']))", "Name the people or workloads. Do not grant rights to everyone"),
            ("object.kind != 'ClusterRoleBinding' || variables.who.all(s, !s.?namespace.orValue('').startsWith('tenant-') && !(s.kind == 'Group' && s.name.startsWith('system:serviceaccounts:tenant-')) && !(s.kind == 'User' && s.name.startsWith('system:serviceaccount:tenant-')))", "Tenants may not hold cluster-wide rights")],
            subjects, None, conditions=PEOPLE),
    }


def dedicated_pools(p: Platform) -> list[dict]:
    """A taint only keeps out pods that do not tolerate it. This rule stops tenants from tolerating another tenant's."""
    names = sorted({t.nodePool for t in p.spec.tenancy.tiers.values() if t.isolation == "dedicated"})
    if not names:
        return []
    keys = sorted({t.key for x in p.spec.nodePools if x.name in names for t in x.taints})
    pool = "namespaceObject.metadata.labels['akp.dev/pool']"
    return admission("akp-dedicated-pools", [("", ["pods"])], [
        (f"!({pool} in {names}) || object.spec.?nodeSelector[?'akp.dev/pool'].orValue('') == {pool}", "This tenant has its own machines. Set nodeSelector akp.dev/pool to its pool"),
        (f"{pool} in {names} || object.spec.?tolerations.orValue([]).all(t, t.?key.orValue('') != '' && !(t.key in {keys}))", "These machines belong to another tenant"),
        ("request.operation != 'CREATE' || object.spec.?nodeName.orValue('') == ''", "Let the scheduler choose the node"),
    ], None, TENANTS)


def addon_namespace(name: str, level: str) -> list[dict]:
    """Other namespaces cannot reach an add-on, apart from its metrics and the webhook ports that the API server calls."""
    return [
        {"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": name, "labels": {"pod-security.kubernetes.io/enforce": level}}},
        {"apiVersion": "networking.k8s.io/v1", "kind": "NetworkPolicy", "metadata": {"name": "isolate", "namespace": name}, "spec": {
            "podSelector": {}, "policyTypes": ["Ingress"], "ingress": [
                {"from": [{"podSelector": {}}, {"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "monitoring"}}}]},
                {"ports": [{"protocol": "TCP", "port": x} for x in (9443, 10250)]}]}},
    ]


def cis_scan(benchmark: str) -> list[dict]:
    """kube-bench reads one node and the cluster's roles every week. It changes nothing."""
    ns, paths = "cis-scan", ["/var/lib/kubelet", "/etc/systemd", "/etc/kubernetes"] + (["/etc/default"] if benchmark.startswith("aks") else []) + (["/home/kubernetes"] if benchmark.startswith("gke") else [])
    vols = [(x.strip("/").replace("/", "-"), x) for x in paths]
    meta, labels = {"name": "kube-bench", "namespace": ns}, {"app": "kube-bench"}
    closed = {"apiVersion": "networking.k8s.io/v1", "kind": "NetworkPolicy", "metadata": {"name": "isolate", "namespace": ns}, "spec": {"podSelector": {}, "policyTypes": ["Ingress"]}}
    return [
        {"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": ns, "labels": {"pod-security.kubernetes.io/enforce": "privileged"}}}, closed,  # it reads host files
        {"apiVersion": "v1", "kind": "ServiceAccount", "metadata": meta},
        {"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "ClusterRole", "metadata": {"name": "kube-bench"}, "rules": [
            {"apiGroups": [""], "resources": ["namespaces", "pods", "serviceaccounts", "services", "nodes"], "verbs": ["get", "list"]},
            {"apiGroups": ["rbac.authorization.k8s.io"], "resources": ["roles", "rolebindings", "clusterroles", "clusterrolebindings"], "verbs": ["get", "list"]},
            {"apiGroups": ["networking.k8s.io"], "resources": ["networkpolicies"], "verbs": ["get", "list"]}]},
        {"apiVersion": "rbac.authorization.k8s.io/v1", "kind": "ClusterRoleBinding", "metadata": {"name": "kube-bench"}, "roleRef": {"apiGroup": "rbac.authorization.k8s.io", "kind": "ClusterRole", "name": "kube-bench"},
         "subjects": [{"kind": "ServiceAccount", "name": "kube-bench", "namespace": ns}]},
        {"apiVersion": "batch/v1", "kind": "CronJob", "metadata": meta, "spec": {"schedule": "17 3 * * 1", "concurrencyPolicy": "Forbid", "successfulJobsHistoryLimit": 4, "jobTemplate": {"spec": {"template": {
            "metadata": {"labels": labels}, "spec": {
                "serviceAccountName": "kube-bench", "hostPID": True, "restartPolicy": "Never", "containers": [{
                    "name": "kube-bench", "image": KUBE_BENCH, "command": ["kube-bench", "run", "--targets", "node,policies", "--benchmark", benchmark],
                    "resources": {"requests": {"cpu": "50m", "memory": "64Mi"}, "limits": {"memory": "256Mi"}},
                    "volumeMounts": [{"name": n, "mountPath": x, "readOnly": True} for n, x in vols]}],
                "volumes": [{"name": n, "hostPath": {"path": x}} for n, x in vols]}}}}}},
    ]


def application(name: str, chart: tuple, values: dict | None = None) -> dict:
    repo, chart_name, version, ns = chart
    return {"apiVersion": "argoproj.io/v1alpha1", "kind": "Application", "metadata": {"name": name, "namespace": "argocd"}, "spec": {
        "project": "default", "destination": {"server": "https://kubernetes.default.svc", "namespace": ns},
        "source": {"repoURL": repo, "chart": chart_name, "targetRevision": version, "helm": {"valuesObject": values or {}}},
        "syncPolicy": {"automated": {"prune": True, "selfHeal": True}, "syncOptions": ["CreateNamespace=true", "ServerSideApply=true"]}}}


def render(root: Path, p: Platform, out: Path) -> None:
    def write(path: Path, docs: list[dict]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("---\n".join(yaml.safe_dump(d, sort_keys=False) for d in docs))
    for name, docs in baseline(p).items():
        write(out / "baseline" / f"{name}.yaml", docs)
    if docs := dedicated_pools(p):
        write(out / "baseline" / "dedicated-pools.yaml", docs)
    for t in p.spec.tenancy.tenants:
        write(out / "tenants" / f"{t.name}.yaml", tenant_manifests(p, t))
    for key, chart in CHARTS.items():
        if getattr(p.spec.addons, key):
            write(out / "addons" / f"{chart[1]}.yaml", [*addon_namespace(chart[3], LEVELS[chart[3]]), application(chart[1], chart)])
    if p.spec.cloud.provider == "aws":      # the other clouds run the autoscaler for you
        write(out / "addons" / "cluster-autoscaler.yaml", [application("cluster-autoscaler", AUTOSCALER, {
            "awsRegion": p.spec.cloud.region, "autoDiscovery": {"clusterName": p.id}, "rbac": {"serviceAccount": {"name": "cluster-autoscaler"}}})])
    cloud = p.spec.cloud.provider
    if cloud == "oci":                      # Oracle's pod network ignores network policies, so Calico enforces them
        (out / "vendor").mkdir(parents=True, exist_ok=True)
        shutil.copy(root / "vendor" / "calico" / f"oke-{p.spec.kubernetes.version}.yaml", out / "vendor" / "calico.yaml")
    elif cloud == "gcp":                    # volumes with your own key; the other default classes use the provider's
        write(out / "baseline" / "encrypted-volumes.yaml", [{
            "apiVersion": "storage.k8s.io/v1", "kind": "StorageClass", "metadata": {"name": "encrypted"}, "provisioner": "pd.csi.storage.gke.io", "volumeBindingMode": "WaitForFirstConsumer", "allowVolumeExpansion": True,
            "parameters": {"type": "pd-balanced", "disk-encryption-kms-key": f"projects/{p.spec.cloud.account}/locations/{p.spec.cloud.region}/keyRings/{p.id}/cryptoKeys/cluster"}}])
    benchmark = yaml.safe_load((root / "cis" / "controls.yaml").read_text())["benchmarks"].get(cloud, {}).get("scan")
    if benchmark:
        write(out / "baseline" / "cis-scan.yaml", cis_scan(benchmark))
