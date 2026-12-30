# Agentic Kubernetes platform (akp)

One specification describes a SaaS Kubernetes platform. Agents propose changes to it, code turns it into Terraform for AWS, Azure, GCP or OCI, and a person approves the exact plan.

![Architecture](docs/architecture.png)

## The orchestration pattern

**A supervisor with an evaluator loop and a human gate.** The supervisor is ordinary code, not a model, because the order of steps in a deployment must be predictable.

1. The **architect** agent turns a request into typed changes to the spec.
2. **Security, reliability and cost** agents review in parallel, after code has checked the schema and policy.
3. If anything blocks, the architect gets the reasons and tries again, up to three rounds. Then a person is asked.
4. **Code** compiles the spec, runs `terraform plan`, checks it against the CIS benchmark of that cloud, and checks what it would destroy.
5. The **explainer** agent briefs the person who approves.
6. **Code** applies that exact plan, and then plans again to prove nothing is left to change.

Agents never write Terraform. They edit the spec, so every cloud gets the same reviewed code.

## Try it without a cloud account

You need Python 3.11+ and Terraform 1.12+. OpenTofu also works, but its OCI state backend has not been checked.

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
export AKP_LOCAL_STATE=1                      # keep state on disk, for trials only
export AKP_USER=asha

akp deploy --cloud sandbox --env prod         # the spec as written, up to a waiting plan
AKP_USER=ravi akp approve RUN --digest DIGEST # prod needs a second person
akp apply RUN

akp design --cloud sandbox --env prod "add enterprise tenant acme and scale general to 400"
```

That last request is too large on purpose: watch the policy block it and the architect correct it. Without `ANTHROPIC_API_KEY`, a small rule-based stand-in plays the agents and knows only phrases like these. With the key and `pip install -e ".[claude]"`, Claude plays them, and usage is billed to that key.

## CIS benchmarks

Every plan is checked against the CIS benchmark for EKS, AKS, GKE or OKE. In production a gap stops the run, and in dev it warns.

- `cis/controls.yaml` maps each control to a check, to the cloud provider, or to you. Controls that need a person are never reported as passed.
- `akp cis RUN` prints the report. It is sealed with the plan, so the approver signs off on both.
- An exception goes in `policy.yaml` with a reason, an approver and an end date. Agents cannot add one.
- Inside the cluster, Kubernetes itself refuses images from other registries, images without a digest, wildcard roles and pods in `default`.
- kube-bench scans one node every week on AWS, Azure and GCP: `kubectl logs -n cis-scan -l app=kube-bench`. It has no OKE profile.

[docs/CIS.md](docs/CIS.md) lists every control by cloud. The numbering follows EKS 1.8.0, AKS 1.8.0, GKE 1.9.0 and OKE 1.5.0. CIS has since published 2.1.0 for all four, so compare them before an audit. These benchmarks cover the cluster, not the whole account: CIS has separate Foundations benchmarks for that.

## Deploy to a real cloud

1. In `spec/clouds/<cloud>.yaml`, set the region, account, administrators and state bucket. **This is the only file that changes between clouds.**
2. Create that state bucket once, by hand, private and versioned.
3. Sign in with the cloud's own command line tool.
4. Unset `AKP_LOCAL_STATE`, then run `akp deploy --cloud aws --env dev`, `akp approve` and `akp apply`. This creates billable resources.
5. Connect with the command that `akp apply` prints. The API is private, so you need a VPN or a host inside the network.
6. Install Argo CD and point it at `build/<cloud>-<env>/gitops`, committed to a repository of yours. Apply the `baseline` folder first, and on OCI the `vendor` folder too: without Calico, OCI does not enforce network policies.
   Tenant images must come from the registry this platform creates, so copy public images there.
   On GCP, bind your groups inside `gke-security-groups` to Kubernetes roles.
7. Commit `spec/approved/`.

## Start from a customer example

`examples/retailer` (AWS, and the same platform on OCI), `examples/bank` (Azure, with dedicated machines) and `examples/startup` (GCP) each hold a complete `spec` folder. The account values are made up. To use one, replace `spec` with it, then run `akp validate`:

```bash
mv spec spec.original && cp -r examples/bank/spec spec
akp validate --cloud azure --env prod
```

## Commands

| Command | Does |
|---|---|
| `akp schema` | Prints the JSON Schema, for editors and other tools |
| `akp validate`, `akp compile` | Checks the spec, or writes Terraform and manifests. No agents |
| `akp deploy` | Reviews and plans the spec as written |
| `akp design "..."` | Asks the agents for a change, then reviews and plans it |
| `akp show`, `akp runs`, `akp audit` | Reads runs and their audit logs |
| `akp cis` | Prints the CIS report of a run |
| `akp approve`, `akp reject`, `akp apply` | For people and CI |
| `akp drift` | Compares the cloud with the approved spec. Exit code 2 means they differ |

## Layout

    spec/platform.yaml     the platform, with no cloud product names
    spec/clouds/           one small file per cloud
    spec/envs/             dev and prod differences
    spec/approved/         changes that people approved, written by akp apply
    policy.yaml            guardrails, owned by people
    cis/controls.yaml      each CIS control, and who or what meets it
    catalog/               maps "general, large" to an instance type per cloud
    stacks/contract.tf     the inputs every cloud accepts
    stacks/<cloud>/        Terraform for each cloud
    akp/                   spec, compiler, policy, agents, orchestrator
    examples/              three customers on four clouds, each with its own spec folder
    tests/                 spec, security, and mocked plans for all four clouds

To add a cloud, add a catalog file and a stack that accepts `contract.tf` and returns the same outputs. The tests check both.

## What has been tested

- All tests pass with OpenTofu 1.13.14 and the AWS 6.75, AzureRM 5.16, AzAPI 2.14, Google 8.12 and OCI 10.1 providers. The four cloud stacks are **planned against mocked clouds**: argument names, types and security settings are checked, but nothing has been created in a real account.
- The admission rules were tested on a real Kubernetes 1.36.2 API server. No pods ran, so Calico, network policies and kube-bench themselves have not been exercised.
- The whole flow, including apply and drift, was run on the sandbox.
- The Claude agents were tested with a stand-in for the API, and the CI workflow has not been run.

Before production, deploy `dev` on each cloud you will use, check quotas and instance types in your region, and read [SECURITY.md](SECURITY.md).

## Not included

Managed databases, DNS, certificates, an ingress gateway, multi-region failover, cost estimates in money, and automatic tenant sign-up. Each fits as new spec fields, a stack addition and a test.
