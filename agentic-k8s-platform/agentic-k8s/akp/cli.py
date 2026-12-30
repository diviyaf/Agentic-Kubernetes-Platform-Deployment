"""akp: the command line. People use it, and CI uses it."""
from __future__ import annotations

import argparse
import asyncio
import getpass
import json
import os
import sys
from pathlib import Path

import yaml

from .agents import pick_brain
from .compiler import compile_platform, read_catalog
from .load import SpecError, load
from .orchestrator import Orchestrator, Refused
from .policy import Policy
from .spec import Platform
from .store import Phase, Run
from .terraform import TerraformError


def show(run: Run) -> None:
    print(f"\nRun {run.id}: {run.phase}   {run.cloud}/{run.env}, asked by {run.requested_by}, {run.rounds} design round(s)")
    print(f"Request: {run.request}")
    for c in run.changes:
        print(f"  {c.op} {c.path}" + (f" = {json.dumps(c.value)}" if c.op == "set" else "") + f"   ({c.why})")
    for a in run.assumptions:
        print(f"  assumed: {a}")
    for f in run.findings:
        print(f"  [{f.severity}] {f.source}: {f.message}" + (f" Fix: {f.fix}" if f.fix else ""))
    for q in run.questions:
        print(f"  question: {q}")
    if run.plan:
        print(f"Plan: {run.plan['counts']}")
        for k in ("replace", "delete"):
            for a in run.plan[k]:
                print(f"  {k}: {a}")
    if run.cis:
        print(f"CIS: {run.cis['pass']} controls met, {run.cis['fail']} not met, {run.cis['exception']} excepted, {run.cis['you']} left for you. Details: akp cis {run.id}")
    if run.briefing:
        print(f"Briefing: {run.briefing}")
    if run.error:
        print(f"Error: {run.error}")
    if run.phase == Phase.AWAITING_APPROVAL:
        print(f"Fingerprint: {run.digest}")
        print(f"Next: akp apply {run.id}" if run.approval else f"Next: akp approve {run.id} --digest {run.digest[:12]}")
    if run.outputs:
        print(f"Connect: {run.outputs.get('connect')}")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="akp", description="Agentic Kubernetes platform")
    p.add_argument("--root", type=Path, default=Path.cwd())
    sub = p.add_subparsers(dest="cmd", required=True)

    def command(name: str, text: str, target: bool = False, run: bool = False):
        c = sub.add_parser(name, help=text)
        if target:
            c.add_argument("--cloud", required=True, choices=["aws", "azure", "gcp", "oci", "sandbox"])
            c.add_argument("--env", default="dev", choices=["dev", "prod"])
        if run:
            c.add_argument("run")
        return c
    command("schema", "print the JSON Schema of the platform spec")
    command("validate", "check a spec against the schema and the policy", target=True)
    command("compile", "write the Terraform folder and Kubernetes manifests, with no agents", target=True)
    y = command("deploy", "take the spec as written, up to a plan that waits for approval", target=True)
    y.add_argument("--brain", default="auto", choices=["auto", "claude", "rules"])
    d = command("design", "ask the agents for a change, up to a plan that waits for approval", target=True)
    d.add_argument("request")
    d.add_argument("--brain", default="auto", choices=["auto", "claude", "rules"])
    command("show", "show a run", run=True)
    command("runs", "list runs")
    a = command("approve", "approve one exact plan", run=True)
    a.add_argument("--digest", required=True, help="the fingerprint you reviewed")
    r = command("reject", "reject a run", run=True)
    r.add_argument("--why", required=True)
    command("apply", "deploy an approved plan", run=True)
    command("audit", "check and print the audit log of a run", run=True)
    command("cis", "print the CIS benchmark report of a run", run=True)
    command("drift", "compare the cloud with the approved spec", target=True)
    o = p.parse_args(argv)
    who = os.getenv("AKP_USER") or getpass.getuser()
    try:
        if o.cmd == "schema":
            print(json.dumps(Platform.model_json_schema(), indent=2))
            return 0
        if o.cmd in ("validate", "compile"):
            platform = load(o.root, o.cloud, o.env)
            findings = Policy.read(o.root).check_spec(platform, read_catalog(o.root, o.cloud))
            for f in findings:
                print(f"[{f.severity}] {f.message}. {f.fix}")
            if any(f.severity == "block" for f in findings):
                return 1
            if o.cmd == "compile":
                print(f"Wrote {compile_platform(o.root, platform, o.root / 'build' / f'{o.cloud}-{o.env}').parent}")
            else:
                print(f"{platform.id} on {o.cloud} is valid")
            return 0
        flow = Orchestrator(o.root, pick_brain(getattr(o, "brain", "rules")), local_state=os.getenv("AKP_LOCAL_STATE") == "1", say=print)
        if o.cmd == "deploy":
            run = asyncio.run(flow.design(o.cloud, o.env, "Deploy the spec as written", who, as_written=True))
        elif o.cmd == "design":
            run = asyncio.run(flow.design(o.cloud, o.env, o.request, who))
        elif o.cmd == "runs":
            for x in flow.store.all():
                print(f"{x.id}  {x.phase:18} {x.cloud}/{x.env:5} {x.request[:70]}")
            return 0
        elif o.cmd == "audit":
            for e in flow.store.audit(o.run):
                print(yaml.safe_dump({k: v for k, v in e.items() if k not in ("prev", "hash") and v not in (None, [])}, sort_keys=False, width=140).strip(), end="\n\n")
            print("The log is intact.")
            return 0
        elif o.cmd == "cis":
            flow.store.get(o.run)
            f = flow.store.folder(o.run) / "cis.md"
            print(f.read_text() if f.exists() else "This run stopped before it had a plan, so there is no report.")
            return 0
        elif o.cmd == "drift":
            found = flow.drift(o.cloud, o.env)
            print(json.dumps(found, indent=2))
            return 2 if any(v for part in found.values() for v in part.values()) else 0
        else:
            run = {"show": lambda: flow.store.get(o.run), "approve": lambda: flow.approve(o.run, who, o.digest), "reject": lambda: flow.reject(o.run, who, o.why), "apply": lambda: flow.apply(o.run)}[o.cmd]()
        show(run)
        return 1 if run.phase == Phase.FAILED else 0
    except (SpecError, Refused, TerraformError, ValueError) as e:
        print(f"Stopped: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
