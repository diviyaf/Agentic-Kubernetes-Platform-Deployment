# CIS benchmark coverage

Made by `scripts/cis_report.py` from the production spec, planned against mocked clouds. `akp cis RUN` prints the same report for a real plan.

**This is not a CIS certification.** "Checked by code" means the planned configuration meets the control. It does not prove how a running cluster behaves.

## CIS Amazon EKS Benchmark

Numbered as in version 1.8.0. CIS now lists 2.1.0, so compare the two before an audit.

33 controls checked by code and met, 0 not met, 0 excepted, 0 done by the cloud, 5 yours to do.

| Controls | What it asks | Status | Note |
|---|---|---|---|
| 2.1.1 | Control plane audit logs are on | Checked by code |  |
| 2.1.2 | Audit logs are kept for a year | Checked by code |  |
| 3.x | Worker node files and kubelet settings | **Yours to do** | Read the weekly kube-bench result: kubectl logs -n cis-scan -l app=kube-bench |
| 4.1.1 | Cluster admins are one named group | Checked by code |  |
| 4.1.2, 4.1.4 | Few people and workloads can read secrets or create pods | **Yours to do** | Review your Kubernetes roles every quarter |
| 4.1.3, 4.1.8, 4.1.12 | No wildcards or privilege escalation in tenant roles | Checked by code |  |
| 4.1.9, 4.1.10, 4.1.11 | Tenants hold no cluster-wide rights | Checked by code |  |
| 4.1.5, 4.1.6 | Default service accounts are unused and mount no token | Checked by code |  |
| 4.1.7, 5.5.1 | Cluster access uses the cloud's own identities | Checked by code |  |
| 5.2.1 | Workloads have their own cloud identity | Checked by code |  |
| 4.2.1, 4.2.2, 4.2.3, 4.2.4, 4.2.5 | Restricted pod security | Checked by code |  |
| 4.3.1, 5.4.4 | Something enforces network policies | Checked by code |  |
| 4.3.2 | Every namespace we create has a network policy | Checked by code |  |
| 4.4.1 | Secrets as files rather than environment variables | Checked by code |  |
| 4.4.2 | Secrets come from an external store | Checked by code |  |
| 4.5.1 | Each tenant has its own namespace and quota | Checked by code |  |
| 4.5.2 | The default namespace stays empty | Checked by code |  |
| 5.1.4 | Images come only from this platform's registry and by digest | Checked by code |  |
| 5.1.1 | Images are scanned for vulnerabilities | Checked by code |  |
| 5.1.2 | Few people can push images | **Yours to do** | Give push rights to CI only |
| 5.1.3 | Nodes can pull images and not push | Checked by code |  |
| 5.3.1 | Kubernetes secrets are encrypted with your own key | Checked by code |  |
| 5.4.1, 5.4.2 | The Kubernetes API is private | Checked by code |  |
| 5.4.3 | Nodes have no public address | Checked by code |  |
| 5.4.5 | Load balancers use TLS certificates | **Yours to do** | Set this on your ingress gateway |

## CIS Azure Kubernetes Service Benchmark

Numbered as in version 1.8.0. CIS now lists 2.1.0, so compare the two before an audit.

33 controls checked by code and met, 0 not met, 0 excepted, 0 done by the cloud, 6 yours to do.

| Controls | What it asks | Status | Note |
|---|---|---|---|
| 2.1.1 | Control plane audit logs are on | Checked by code |  |
| 3.x | Worker node files and kubelet settings | **Yours to do** | Read the weekly kube-bench result: kubectl logs -n cis-scan -l app=kube-bench |
| 4.1.1 | Cluster admins are one named group | Checked by code |  |
| 4.1.2, 4.1.4 | Few people and workloads can read secrets or create pods | **Yours to do** | Review your Kubernetes roles every quarter |
| 4.1.3, 4.1.7, 4.1.12 | No wildcards or privilege escalation in tenant roles | Checked by code |  |
| 4.1.8, 4.1.9, 4.1.10, 4.1.11 | Tenants hold no cluster-wide rights | Checked by code |  |
| 4.1.5, 4.1.6 | Default service accounts are unused and mount no token | Checked by code |  |
| 5.5.1, 5.5.2 | Cluster access uses the cloud's own identities | Checked by code |  |
| 5.2.1 | Workloads have their own cloud identity | Checked by code |  |
| 4.2.1, 4.2.2, 4.2.3, 4.2.4, 4.2.5, 4.6.2 | Restricted pod security | Checked by code |  |
| 4.4.1, 5.4.4 | Something enforces network policies | Checked by code |  |
| 4.4.2 | Every namespace we create has a network policy | Checked by code |  |
| 4.5.1 | Secrets as files rather than environment variables | Checked by code |  |
| 4.5.2 | Secrets come from an external store | Checked by code |  |
| 4.6.1 | Each tenant has its own namespace and quota | Checked by code |  |
| 4.6.3 | The default namespace stays empty | Checked by code |  |
| 5.1.4 | Images come only from this platform's registry and by digest | Checked by code |  |
| 5.1.1 | Images are scanned for vulnerabilities | **Yours to do** | Turn on Defender for Containers. It applies to the whole subscription and is billed |
| 5.1.2 | Few people can push images | **Yours to do** | Give push rights to CI only |
| 5.1.3 | Nodes can pull images and not push | Checked by code |  |
| 5.3.1 | Kubernetes secrets are encrypted with your own key | Checked by code |  |
| 5.4.1, 5.4.2 | The Kubernetes API is private | Checked by code |  |
| 5.4.3 | Nodes have no public address | Checked by code |  |
| 5.4.5 | Load balancers use TLS certificates | **Yours to do** | Set this on your ingress gateway |

## CIS Google Kubernetes Engine Benchmark

Numbered as in version 1.9.0. CIS now lists 2.1.0, so compare the two before an audit.

45 controls checked by code and met, 0 not met, 0 excepted, 2 done by the cloud, 7 yours to do.

| Controls | What it asks | Status | Note |
|---|---|---|---|
| 5.7.1 | Control plane audit logs are on | Checked by code |  |
| 5.8.1 | No client certificates for people | Checked by code |  |
| 3.x | Worker node files and kubelet settings | **Yours to do** | Read the weekly kube-bench result: kubectl logs -n cis-scan -l app=kube-bench |
| 4.1.1, 5.8.2 | Cluster admins are one named group | Checked by code |  |
| 4.1.2 | Few people and workloads can read secrets or create pods | **Yours to do** | Review your Kubernetes roles every quarter |
| 4.1.3, 4.1.7 | No wildcards or privilege escalation in tenant roles | Checked by code |  |
| 4.1.6, 4.1.8, 4.1.9, 4.1.10 | No rights for anonymous or for every signed-in user | Checked by code |  |
| 4.1.4, 4.1.5 | Default service accounts are unused and mount no token | Checked by code |  |
| 5.8.3 | Cluster access uses the cloud's own identities | Checked by code |  |
| 5.2.2, 5.4.1 | Workloads have their own cloud identity | Checked by code |  |
| 5.2.1 | Nodes do not use the default service account | Checked by code |  |
| 4.2.1, 4.6.2, 4.6.3 | Restricted pod security | Checked by code |  |
| 4.3.1 | Something enforces network policies | Checked by code |  |
| 4.3.2 | Every namespace we create has a network policy | Checked by code |  |
| 4.4.1 | Secrets as files rather than environment variables | Checked by code |  |
| 4.4.2 | Secrets come from an external store | Checked by code |  |
| 4.6.1 | Each tenant has its own namespace and quota | Checked by code |  |
| 4.6.4 | The default namespace stays empty | Checked by code |  |
| 4.5.1, 5.1.4 | Images come only from this platform's registry and by digest | Checked by code |  |
| 5.1.1 | Images are scanned for vulnerabilities | Checked by code |  |
| 5.1.2 | Few people can push images | **Yours to do** | Give push rights to CI only |
| 5.1.3 | Nodes can pull images and not push | Checked by code |  |
| 5.3.1 | Kubernetes secrets are encrypted with your own key | Checked by code |  |
| 5.6.3, 5.6.4 | The Kubernetes API is private | Checked by code |  |
| 5.6.5 | Nodes have no public address | Checked by code |  |
| 5.6.7 | Load balancers use TLS certificates | **Yours to do** | Set this on your ingress gateway |
| 5.5.1, 5.5.2, 5.5.3, 5.5.4 | Container-Optimized OS, repaired and upgraded automatically | Checked by code |  |
| 5.5.5, 5.5.6, 5.5.7 | Shielded nodes, integrity monitoring and secure boot | Checked by code |  |
| 5.6.1 | Flow logs and traffic inside a node are visible | Checked by code |  |
| 5.6.2 | VPC-native networking | Checked by code |  |
| 5.6.6 | Firewall for worker nodes | Done by the cloud | The network has no default rules, so inbound traffic is refused unless GKE opens it for a load balancer |
| 5.7.2 | Linux auditd logs | **Yours to do** | Deploy Google's auditd logging DaemonSet if your auditors ask for node logs |
| 5.9.1 | Your own key for volumes | **Yours to do** | Use the storage class named encrypted. Other classes use Google's keys |
| 5.9.2 | Your own key for boot disks | Checked by code |  |
| 5.10.1 | No Kubernetes web dashboard | Done by the cloud | GKE no longer offers it |
| 5.10.2 | No alpha cluster | Checked by code |  |
| 5.10.3 | Sandbox for untrusted code | **Yours to do** | Needed only if tenants run code you do not trust. Add a GKE Sandbox pool then |
| 5.10.4 | Security posture dashboard | Checked by code |  |

## CIS OKE Benchmark

Numbered as in version 1.5.0. CIS now lists 2.1.0, so compare the two before an audit.

25 controls checked by code and met, 0 not met, 0 excepted, 2 done by the cloud, 6 yours to do.

| Controls | What it asks | Status | Note |
|---|---|---|---|
| 2.2.1 | Audit log access | Done by the cloud | OCI Audit records every API call and cannot be turned off |
| 2.1.1 | No client certificates for people | Done by the cloud | OKE signs people in with OCI IAM tokens |
| 3.x | Worker node files and kubelet settings | **Yours to do** | kube-bench has no OKE profile. Check the nodes by hand or with CIS-CAT |
| 4.1.1, 5.1.2, 5.5.1 | Cluster admins are one named group | Checked by code |  |
| 4.1.2, 4.1.4 | Few people and workloads can read secrets or create pods | **Yours to do** | Review your Kubernetes roles every quarter |
| 4.1.3 | No wildcards or privilege escalation in tenant roles | Checked by code |  |
| 4.1.5, 4.1.6 | Default service accounts are unused and mount no token | Checked by code |  |
| 5.2.1 | Workloads have their own cloud identity | Checked by code |  |
| 4.2.1, 4.2.2, 4.2.3, 4.2.4, 4.2.5, 4.5.2 | Restricted pod security | Checked by code |  |
| 4.3.1, 5.4.4 | Something enforces network policies | Checked by code |  |
| 4.3.2 | Every namespace we create has a network policy | Checked by code |  |
| 4.4.1 | Secrets as files rather than environment variables | Checked by code |  |
| 4.4.2 | Secrets come from an external store | Checked by code |  |
| 4.5.1 | Each tenant has its own namespace and quota | Checked by code |  |
| 4.5.3 | The default namespace stays empty | Checked by code |  |
| 5.1.4 | Images come only from this platform's registry and by digest | Checked by code |  |
| 5.1.1 | Penetration and vulnerability testing | **Yours to do** | Image scanning is on. Arrange penetration tests under Oracle's testing policy |
| 5.1.3 | The cluster can pull images and not push | **Yours to do** | OKE pulls private images with a pull secret. Create it from a user who can only read repositories |
| 5.3.1 | Kubernetes secrets are encrypted with your own key | Checked by code |  |
| 5.4.1, 5.4.2 | The Kubernetes API is private | Checked by code |  |
| 5.4.3 | Nodes have no public address | Checked by code |  |
| 5.4.5 | Load balancers use TLS certificates | **Yours to do** | Set this on your ingress gateway |
