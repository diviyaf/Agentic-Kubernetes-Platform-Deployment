# Security by design

The main decision: **a language model never holds power.** An agent returns typed data. It has no tool, shell, cloud credential or way to approve. Code checks its answer, and a person approves the exact plan.

## Trust boundaries

| Part | Trusted with | Never has |
|---|---|---|
| Agents (model) | The spec without account numbers, the request, plan addresses | Credentials, Terraform, files, approval |
| Orchestrator (code) | Running checks, keeping run records | A way to skip a gate |
| Plan role | Reading the cloud and the state | Changing the cloud |
| Person | Approving one fingerprint | Overriding protected resources without a policy change in Git |
| Apply role | Deploying one sealed plan | Use before approval |

The separate plan and apply roles exist once you set up CI (`.github/workflows/change.yml`). On a laptop, both use your own login.

## Threats and controls

Tests marked with a file name fail if the control is removed.

| Threat | Control | Checked by |
|---|---|---|
| A request or tenant name carries hidden instructions | Input is quoted as data, answers must fit a schema, and even a fully manipulated agent can only propose changes inside `agents.mayChange` | `test_security.py` |
| An agent weakens security settings or policy | Protection, endpoint, cloud account and `policy.yaml` are out of its scope | `test_security.py` |
| Runaway growth | vCPU limit per environment, and three design rounds at most | `test_security.py` |
| A plan destroys data or the cluster | Protected resource types and a destroy limit, which approval cannot override | `test_security.py` |
| The plan is swapped after approval | The approval is tied to a SHA-256 of the plan, Terraform files and manifests | `test_security.py` |
| Someone approves their own change | Refused in prod | `test_security.py` |
| Old or repeated approval | Expires after 24 hours and works once | `test_security.py` |
| Secrets reach a model or a log | Requests that look like they hold secrets are refused, accounts are removed, and Terraform never sees the model key | `test_security.py` |
| A stack drifts away from the CIS benchmark | Every plan is checked, and a gap stops production | `test_cis.py` |
| A tenant takes cluster-wide or wildcard rights | Refused by the API server | `test_admission.py` |
| Public API, nodes, or buckets | Private by default on every cloud | `test_stacks.py` |
| A pod steals the node's identity | Workload identity, plus IMDSv2 with a hop limit of 1 (AWS) or the GKE metadata server | `test_stacks.py` (AWS, GCP) |
| One tenant reaches another | Namespace, quota, default-deny network policy, restricted pod security, no metadata access | `test_spec.py` |
| Tampered or foreign images | Immutable tags where the registry has them. Tenant pods must use digests from this platform's registry | `test_admission.py` |
| Wrong AWS account | `allowed_account_ids` | Terraform |
| Supply chain | CI actions pinned by commit, chart versions exact, provider versions bounded | Review |

## Differences between clouds

| Control | AWS | Azure | GCP | OCI |
|---|---|---|---|---|
| Private API, private nodes, encrypted disks | Yes | Yes | Yes | Yes |
| Customer-managed key for Kubernetes secrets | Yes | Yes | Yes | Yes |
| Your own key for node disks | Provider key | Provider key | Yes | Provider key |
| Network policies | VPC CNI | Cilium | Dataplane V2 | Calico, which you apply from `vendor` |
| Flow logs | Yes | Not set | Yes | Yes |
| Control plane audit logs kept | 365 days | 365 days | Set retention in Cloud Logging | By OCI Audit |
| Immutable image tags | Yes | Not set | Yes | Yes |
| Cluster deletion protection in the cloud itself | Yes | Lock | Yes | Not available, so only `policy.yaml` protects it |

## What you still need to do

- **Prove who approves.** On a laptop, `AKP_USER` is only a claim. For production, use the CI workflow with required reviewers, and give people no direct apply rights.
- **Guard the state bucket.** Terraform state and plan files can hold sensitive values. Allow only the two roles, and turn on versioning.
- **Send the audit log elsewhere.** Its hash chain reveals an edit, but someone who controls the disk could rewrite the whole file. Copy it to write-once storage.
- **Protect `policy.yaml`, `stacks/` and `akp/`** with required code review (CODEOWNERS).
- **Decide on what the scanner skips.** `.checkov.yaml` lists every skipped rule with a reason. On Azure, the registry and key vault accept connections from the internet from anyone with the right identity.
- **Do the CIS items marked as yours** in `docs/CIS.md`.
- **Add for production:** cloud audit logs and flow logs to your SIEM, image signature checks in Kyverno, a web application firewall, backups with restore tests, and an independent penetration test.
- **Commit `.terraform.lock.hcl`** after the first `terraform init`, so provider checksums are fixed.
- **Choose the tenant isolation level.** Namespaces share a kernel. For tenants that need more, use a dedicated tier with its own tainted pool, or a separate cluster.
