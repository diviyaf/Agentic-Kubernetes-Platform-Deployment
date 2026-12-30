"""Applies the generated manifests to a real Kubernetes API server and tries to break the rules.
Needs KUBEBUILDER_ASSETS: a folder with etcd, kube-apiserver and kubectl (see .github/workflows/test.yml)."""
import copy
import json
import os
import socket
import subprocess
import time
from pathlib import Path

import pytest
import yaml

from akp.compiler import compile_platform
from akp.gitops import registry
from akp.load import load

BIN = os.getenv("KUBEBUILDER_ASSETS")
CLOUDS = ["aws", "azure", "gcp", "oci"]


def port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def kube(tmp_path_factory):
    if not BIN:
        pytest.skip("KUBEBUILDER_ASSETS is not set")
    d, etcd, peer, api = tmp_path_factory.mktemp("kube"), port(), port(), port()
    (d / "tokens.csv").write_text('root,root,1,"system:masters"\n')
    subprocess.run(["openssl", "genrsa", "-out", d / "sa.key", "2048"], check=True, capture_output=True)
    log = open(d / "log", "w")
    procs = [subprocess.Popen([f"{BIN}/etcd", f"--data-dir={d}/etcd", f"--listen-client-urls=http://127.0.0.1:{etcd}", f"--advertise-client-urls=http://127.0.0.1:{etcd}", f"--listen-peer-urls=http://127.0.0.1:{peer}"], stdout=log, stderr=log),
             subprocess.Popen([f"{BIN}/kube-apiserver", f"--etcd-servers=http://127.0.0.1:{etcd}", f"--cert-dir={d}/certs", f"--secure-port={api}", "--bind-address=127.0.0.1", "--service-cluster-ip-range=10.9.0.0/24", f"--token-auth-file={d}/tokens.csv",
                               "--authorization-mode=RBAC", "--allow-privileged=true", "--service-account-issuer=https://test", f"--service-account-key-file={d}/sa.key", f"--service-account-signing-key-file={d}/sa.key"], stdout=log, stderr=log)]

    def kubectl(*args, doc=None):
        docs = doc if isinstance(doc, list) else [doc]
        return subprocess.run([f"{BIN}/kubectl", f"--server=https://127.0.0.1:{api}", "--insecure-skip-tls-verify", "--token=root", *args], input="---\n".join(json.dumps(x) + "\n" for x in docs) if doc else None, capture_output=True, text=True)
    try:
        for _ in range(60):
            if kubectl("get", "--raw", "/readyz").returncode == 0:
                break
            time.sleep(1)
        yield kubectl
    finally:
        for p in reversed(procs):            # the API server first: it will not stop once its database is gone
            p.terminate()
            try:
                p.wait(20)
            except subprocess.TimeoutExpired:
                p.kill()


@pytest.fixture(scope="module", params=CLOUDS)
def cluster(request, kube, tmp_path_factory):
    """Everything we generate for one cloud, applied. Later clouds replace the rules of earlier ones."""
    root, out = Path(__file__).parents[1], tmp_path_factory.mktemp("out")
    p = load(root, request.param, "prod")
    compile_platform(root, p, out, local_state=True)
    docs = [d for f in sorted((out / "gitops").rglob("*.yaml")) for d in yaml.safe_load_all(f.read_text()) if d and d["kind"] != "Application"]
    order = {"Namespace": 0, "CustomResourceDefinition": 1, "ServiceAccount": 2}
    r = kube("apply", "--server-side", "--force-conflicts", "-f", "-", doc=sorted(docs, key=lambda d: order.get(d["kind"], 3)))
    assert r.returncode == 0, r.stderr
    good = pod(registry(p))
    for _ in range(30):                      # the API server needs a moment to load new rules
        if try_it(kube, good).startswith("OK") and "digest" in try_it(kube, change(good, lambda s: s["containers"][0].update(image=registry(p) + "apps:1"))) and "Mount secrets" in try_it(kube, change(good, env_secret)) and "default namespace" in try_it(kube, good, "default"):
            break
        time.sleep(1)
    return kube, registry(p)


def pod(reg: str) -> dict:
    return {"apiVersion": "v1", "kind": "Pod", "metadata": {"name": "app"}, "spec": {
        "securityContext": {"runAsNonRoot": True, "seccompProfile": {"type": "RuntimeDefault"}},
        "containers": [{"name": "app", "image": f"{reg}apps@sha256:{'a' * 64}", "securityContext": {"allowPrivilegeEscalation": False, "capabilities": {"drop": ["ALL"]}}}]}}


def change(doc, edit):
    doc = copy.deepcopy(doc)
    edit(doc["spec"])
    return doc


def try_it(kube, doc, ns="tenant-demo") -> str:
    r = kube("create", "--dry-run=server", "-n", ns, "-f", "-", doc=doc)
    return ("" if r.returncode else "OK ") + r.stdout + r.stderr


def env_secret(s): s["containers"][0]["env"] = [{"name": "P", "valueFrom": {"secretKeyRef": {"name": "db", "key": "p"}}}]


def test_a_good_pod_is_allowed(cluster):
    kube, reg = cluster
    r = try_it(kube, pod(reg))
    assert r.startswith("OK") and "Warning" not in r, r


BAD = {
    "tag": (lambda s: s["containers"][0].update(image=s["containers"][0]["image"].split("@")[0] + ":1"), "pinned by digest"),
    "other registry": (lambda s: s["containers"][0].update(image="evil.example/apps@sha256:" + "a" * 64), "must come from"),
    "init container": (lambda s: s.update(initContainers=[{**s["containers"][0], "name": "i", "image": "evil.example/x@sha256:" + "a" * 64}]), "must come from"),
    "privileged": (lambda s: s["containers"][0].update(securityContext={"privileged": True}), "violates PodSecurity"),
    "root": (lambda s: s.pop("securityContext"), "violates PodSecurity"),
    "host network": (lambda s: s.update(hostNetwork=True), "violates PodSecurity"),
    "host process": (lambda s: s.update(hostPID=True), "violates PodSecurity"),
    "host files": (lambda s: s.update(volumes=[{"name": "h", "hostPath": {"path": "/"}}]), "violates PodSecurity"),
    "default account token": (lambda s: s.update(automountServiceAccountToken=True), "must not mount a token"),
}


@pytest.mark.parametrize("what", BAD)
def test_a_bad_pod_is_refused(cluster, what):
    kube, reg = cluster
    edit, words = BAD[what]
    r = try_it(kube, change(pod(reg), edit))
    assert not r.startswith("OK") and words in r, r


def test_secret_in_environment_warns(cluster):
    kube, reg = cluster
    r = try_it(kube, change(pod(reg), env_secret))
    assert r.startswith("OK") and "Mount secrets as files" in r, r


def test_default_namespace_is_closed(cluster):
    kube, reg = cluster
    kube("create", "serviceaccount", "default", "-n", "default")
    assert "default namespace" in try_it(kube, pod(reg), "default")


rbac = lambda kind, **k: {"apiVersion": "rbac.authorization.k8s.io/v1", "kind": kind, "metadata": {"name": "t"}, **k}
ref = lambda kind, name: {"apiGroup": "rbac.authorization.k8s.io", "kind": kind, "name": name}
rule = lambda res, verbs: [{"apiGroups": [""], "resources": res, "verbs": verbs}]
SA = [{"kind": "ServiceAccount", "name": "x", "namespace": "tenant-demo"}]
group = lambda n: [{"kind": "Group", "name": n, "apiGroup": "rbac.authorization.k8s.io"}]


@pytest.mark.parametrize("doc, words", [
    (rbac("Role", rules=rule(["configmaps"], ["get"])), None),
    (rbac("Role", rules=rule(["*"], ["get"])), "may not use wildcards"),
    (rbac("Role", rules=rule(["configmaps"], ["*"])), "may not use wildcards"),
    (rbac("Role", rules=rule(["serviceaccounts/token"], ["create"])), "may not use wildcards"),
    (rbac("Role", rules=rule(["serviceaccounts"], ["impersonate"])), "may not use wildcards"),
    (rbac("RoleBinding", roleRef=ref("ClusterRole", "edit"), subjects=SA), None),
    (rbac("RoleBinding", roleRef=ref("ClusterRole", "cluster-admin"), subjects=SA), "bind a Role"),
    (rbac("ClusterRoleBinding", roleRef=ref("ClusterRole", "view"), subjects=SA), "cluster-wide rights"),
    (rbac("ClusterRoleBinding", roleRef=ref("ClusterRole", "view"), subjects=group("system:serviceaccounts:tenant-demo")), "cluster-wide rights"),
    (rbac("ClusterRoleBinding", roleRef=ref("ClusterRole", "view"), subjects=group("system:authenticated")), "rights to everyone"),
    (rbac("ClusterRoleBinding", roleRef=ref("ClusterRole", "view"), subjects=group("platform-team")), None),
])
def test_roles(cluster, doc, words):
    r = try_it(cluster[0], doc)
    assert (r.startswith("OK") if words is None else not r.startswith("OK") and words in r), r


@pytest.fixture(scope="module")
def bank(kube, tmp_path_factory):
    """The bank example: one tenant with its own machines, and one that shares."""
    root, d = Path(__file__).parents[1], tmp_path_factory.mktemp("bank")
    for x in ("catalog", "stacks", "cis", "vendor"):
        (d / x).symlink_to(root / x)
    (d / "spec").symlink_to(root / "examples/bank/spec")
    compile_platform(d, load(d, "azure", "prod"), d / "out", local_state=True)
    docs = [x for f in sorted((d / "out/gitops").rglob("*.yaml")) for x in yaml.safe_load_all(f.read_text()) if x and x["kind"] != "Application"]
    r = kube("apply", "--server-side", "--force-conflicts", "-f", "-", doc=sorted(docs, key=lambda x: {"Namespace": 0, "ServiceAccount": 2}.get(x["kind"], 3)))
    assert r.returncode == 0, r.stderr
    parts = list(yaml.safe_load_all((root / "examples/bank/workload.yaml").read_text()))
    r = kube("apply", "-f", "-", doc=parts)
    assert r.returncode == 0 and "Warning" not in r.stderr, r.stderr
    spec = next(x for x in parts if x["kind"] == "Deployment")["spec"]["template"]["spec"]
    good = {"apiVersion": "v1", "kind": "Pod", "metadata": {"name": "p"}, "spec": spec}
    for _ in range(30):
        if try_it(kube, good, "tenant-payments").startswith("OK") and "own machines" in try_it(kube, change(good, lambda s: s.pop("nodeSelector")), "tenant-payments"):
            break
        time.sleep(1)
    return kube, good


def test_the_example_workload_is_allowed(bank):
    r = try_it(*bank, "tenant-payments")
    assert r.startswith("OK") and "Warning" not in r, r


def shared(s):
    s["serviceAccountName"] = "default"
    s.pop("nodeSelector")
    s.pop("tolerations")


@pytest.mark.parametrize("ns, edit, words", [
    ("tenant-payments", lambda s: s.pop("nodeSelector"), "own machines"),
    ("tenant-payments", lambda s: s.update(nodeSelector={"akp.dev/pool": "general"}), "own machines"),
    ("tenant-retail-banking", shared, None),
    ("tenant-retail-banking", lambda s: s.update(serviceAccountName="default"), "another tenant"),
    ("tenant-retail-banking", lambda s: (shared(s), s.update(tolerations=[{"operator": "Exists"}])), "another tenant"),
    ("tenant-retail-banking", lambda s: (shared(s), s.update(nodeName="payments-1")), "scheduler"),
])
def test_dedicated_machines_stay_dedicated(bank, ns, edit, words):
    kube, good = bank
    r = try_it(kube, change(good, edit), ns)
    assert (r.startswith("OK") if words is None else not r.startswith("OK") and words in r), r
