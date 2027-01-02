"""The supervisor. Code decides the order of work and holds every gate; agents only fill in the judgement.

    architect -> reviewers in parallel -> judge --(blocked)--> architect again, a few times
                                            |
                                            v
              compile -> plan -> plan and CIS checks -> explainer -> PERSON -> apply that exact plan -> verify
"""
from __future__ import annotations

import asyncio
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

from . import cis
from .agents import Brain, Briefing, Proposal, Review
from .compiler import compile_platform, digest, read_catalog
from .load import SpecError, approved_file, load_doc, with_changes
from .policy import Finding, Policy, has_secret, max_vcpu
from .store import Phase, Run, Store, now
from .terraform import Terraform, TerraformError, check_plan, summarize

REVIEWERS = ("security", "reliability", "cost")


class Refused(RuntimeError):
    """A gate said no."""


class Orchestrator:
    def __init__(self, root: Path, brain: Brain, tf_binary: str | None = None, local_state: bool = False, say=lambda s: None):
        self.root, self.brain, self.tf_binary, self.local_state, self.say = root, brain, tf_binary, local_state, say
        self.store = Store(root)

    def target(self, cloud: str, env: str) -> Path:
        return self.root / "build" / f"{cloud}-{env}"

    # ---- agents design, code judges ----
    async def design(self, cloud: str, env: str, request: str, by: str, as_written: bool = False) -> Run:
        """as_written skips the architect and takes the spec in Git as it is: a first deployment, or an edit by a person."""
        if has_secret(request):
            raise Refused("The request seems to contain a secret. Remove it: requests are logged and sent to a model")
        policy, doc = Policy.read(self.root), load_doc(self.root, cloud, env)
        catalog = read_catalog(self.root, cloud)
        run = self.store.new(cloud=cloud, env=env, request=request, requested_by=by)
        run.changes, feedback = [], []
        try:
            for run.rounds in range(1, 2 if as_written else policy.agents["maxRounds"] + 1):
                if as_written:
                    run.findings = await self._review(policy, catalog, doc, run, always=True)
                    blocks = [f for f in run.findings if f.severity == "block"]
                    break
                self.say(f"Round {run.rounds}: architect is designing")
                p = await self.brain.ask("architect", request, {"spec": redact(doc), "mayChange": policy.agents["mayChange"], "limits": policy.limits, "feedback": feedback, "round": run.rounds}, Proposal)
                run.changes, run.assumptions, run.questions = p.changes, p.assumptions, p.questions
                self.store.log(run, "proposed", by=f"architect/{self.brain.name}", round=run.rounds, changes=[c.model_dump() for c in p.changes])
                run.findings = await self._review(policy, catalog, doc, run)
                blocks = [f for f in run.findings if f.severity == "block"]
                if not blocks:
                    break
                feedback = [f.model_dump() for f in blocks]
                for f in blocks:
                    self.say(f"  blocked by {f.source}: {f.message}")
            if blocks or run.questions or not (run.changes or as_written):
                run.phase = Phase.NEEDS_PERSON
                self.store.log(run, "needs_person", questions=run.questions, blocks=[f.message for f in blocks])
            else:
                await self._plan(policy, doc, run)
        except (TerraformError, SpecError, RuntimeError) as e:
            run.phase, run.error = Phase.FAILED, str(e)
            self.store.log(run, "failed", error=str(e)[:500])
        self.store.save(run)
        return run

    async def _review(self, policy: Policy, catalog: dict, doc: dict, run: Run, always: bool = False) -> list[Finding]:
        findings = policy.check_changes(run.changes)
        if findings:                                   # out of scope: do not even evaluate it
            return findings
        try:
            after, platform = with_changes(doc, run.changes)
        except SpecError as e:
            return [Finding(source="schema", severity="block", message=str(e), fix="Make the change fit the schema")]
        if not run.changes and not always:
            return []
        findings = policy.check_spec(platform, catalog)
        data = {"specAfter": redact(after), "changes": [c.model_dump() for c in run.changes], "policyFindings": [f.model_dump() for f in findings], "maxVcpu": max_vcpu(platform, catalog)}
        self.say("  security, reliability and cost are reviewing")
        reviews = await asyncio.gather(*(self.brain.ask(r, run.request, data, Review) for r in REVIEWERS))
        for role, review in zip(REVIEWERS, reviews):
            self.store.log(run, "reviewed", by=f"{role}/{self.brain.name}", round=run.rounds, concerns=[c.model_dump() for c in review.concerns])
            findings += [Finding(source=role, **c.model_dump()) for c in review.concerns]
        return findings

    async def _plan(self, policy: Policy, doc: dict, run: Run) -> None:
        after, platform = with_changes(doc, run.changes)
        out = self.target(run.cloud, run.env)
        self.say("Compiling the spec and planning")
        infra = await asyncio.to_thread(compile_platform, self.root, platform, out, self.local_state)
        plan = await asyncio.to_thread(Terraform(infra, self.tf_binary).plan)
        summary = summarize(plan)
        run.plan = {**summary.model_dump(), "counts": summary.counts()}
        results = cis.evaluate(self.root, run.cloud, plan, out / "gitops", policy)
        run.cis = cis.count(results) if results else {}
        run.findings += (gaps := cis.findings(results, policy, run.env))
        self.store.log(run, "planned", counts=summary.counts(), cis=run.cis)
        (self.store.folder(run.id) / "cis.md").write_text(cis.report(self.root, run.cloud, results))
        if blocks := [g for g in gaps if g.severity == "block"]:
            run.phase = Phase.NEEDS_PERSON
            self.store.log(run, "needs_person", blocks=[f.message for f in blocks])
            return
        if summary.empty and after == doc:                                   # a new customer changes only the manifests, so an empty plan is not enough
            run.phase = Phase.DONE
            run.briefing = "The cloud already matches the spec."
            return
        if blocks := check_plan(summary, policy):
            run.findings += blocks
            run.phase = Phase.NEEDS_PERSON
            self.store.log(run, "needs_person", blocks=[f.message for f in blocks])
            return
        b = await self.brain.ask("explainer", run.request, {"plan": run.plan, "changes": [c.model_dump() for c in run.changes], "warnings": [f.model_dump() for f in run.findings], "cis": run.cis}, Briefing)
        run.briefing = b.summary
        self._seal(run, infra, out)
        run.phase = Phase.AWAITING_APPROVAL

    def _seal(self, run: Run, infra: Path, out: Path) -> None:
        """Keep the exact plan and manifests with the run, and take their fingerprint."""
        box = self.store.folder(run.id) / "sealed"
        shutil.rmtree(box, ignore_errors=True)
        box.mkdir()
        for f in infra.iterdir():
            if f.is_file() and not f.name.startswith("terraform.tfstate"):
                shutil.copy(f, box)
        shutil.copytree(out / "gitops", box / "gitops")
        shutil.copy(self.store.folder(run.id) / "cis.md", box)                # the evidence is part of what is approved
        run.digest = digest(box)
        self.store.log(run, "sealed", digest=run.digest)

    # ---- people decide ----
    def approve(self, run_id: str, by: str, digest_seen: str) -> Run:
        run, policy = self.store.get(run_id), Policy.read(self.root)
        if run.phase != Phase.AWAITING_APPROVAL:
            raise Refused(f"run {run.id} is {run.phase}, so it cannot be approved")
        if len(digest_seen) < 12 or not run.digest.startswith(digest_seen):
            raise Refused("that is not the fingerprint of this plan. Read it with: akp show " + run.id)
        if run.env in policy.approval["separateApprover"] and by == run.requested_by:
            raise Refused(f"in {run.env}, someone other than {by} must approve")
        run.approval = {"by": by, "at": now(), "digest": run.digest}
        self.store.log(run, "approved", by=by, digest=run.digest)
        self.store.save(run)
        return run

    def reject(self, run_id: str, by: str, why: str) -> Run:
        run = self.store.get(run_id)
        if run.phase not in (Phase.AWAITING_APPROVAL, Phase.NEEDS_PERSON):
            raise Refused(f"run {run.id} is {run.phase}")
        run.phase = Phase.REJECTED
        self.store.log(run, "rejected", by=by, why=why)
        self.store.save(run)
        return run

    # ---- code deploys ----
    def apply(self, run_id: str) -> Run:
        run, policy = self.store.get(run_id), Policy.read(self.root)
        if run.phase != Phase.AWAITING_APPROVAL or not run.approval:
            raise Refused(f"run {run.id} has no approval")
        self.store.audit(run.id)                                             # raises if the log was altered
        box, infra = self.store.folder(run.id) / "sealed", self.target(run.cloud, run.env) / "infra"
        if digest(box) != run.approval["digest"]:
            raise Refused("the plan changed after it was approved")
        if datetime.now(timezone.utc) - datetime.fromisoformat(run.approval["at"]) > timedelta(hours=policy.approval["maxAgeHours"]):
            raise Refused("the approval is too old. Design again to get a fresh plan")
        tf = Terraform(infra, self.tf_binary)
        infra.mkdir(parents=True, exist_ok=True)                             # a CI runner starts empty
        for f in box.iterdir():                                              # restore exactly what was approved
            if f.is_file():
                shutil.copy(f, infra)
        run.phase = Phase.APPLYING
        self.store.log(run, "applying")
        self.store.save(run)
        try:
            tf.init()
            tf.apply()
            left = summarize(tf.plan("verify.tfplan"))
            run.outputs = tf.outputs()
            self._record(run)
            run.phase = Phase.DONE if left.empty else Phase.FAILED
            run.error = None if left.empty else f"applied, but Terraform still wants changes: {left.counts()}"
        except TerraformError as e:
            run.phase, run.error = Phase.FAILED, str(e)
        self.store.log(run, str(run.phase), error=run.error)
        self.store.save(run)
        return run

    def _record(self, run: Run) -> None:
        """What was approved joins the spec, so Git stays the source of truth."""
        path = approved_file(self.root, run.cloud, run.env)
        old = (yaml.safe_load(path.read_text()) or {}).get("changes", []) if path.exists() else []
        if not run.changes:
            return
        new = [{**c.model_dump(), "run": run.id, "approvedBy": run.approval["by"]} for c in run.changes]
        path.parent.mkdir(exist_ok=True)
        path.write_text("# Written by akp apply. Commit this file.\n" + yaml.safe_dump({"changes": old + new}, sort_keys=False))

    def drift(self, cloud: str, env: str) -> dict:
        """Compares the cloud with the approved spec. It reports, and never repairs by itself."""
        _, platform = with_changes(load_doc(self.root, cloud, env), [])
        infra = compile_platform(self.root, platform, self.target(cloud, env), self.local_state)
        plan = Terraform(infra, self.tf_binary).plan("drift.tfplan")
        return {"outside_changes": summarize(plan, "resource_drift").model_dump(), "to_match_spec": summarize(plan).model_dump()}


def redact(doc: dict) -> dict:
    """Models have no need for account numbers or state locations."""
    cloud = {k: v for k, v in doc["spec"]["cloud"].items() if k in ("provider", "region")}
    return {**doc, "spec": {**doc["spec"], "cloud": cloud}}
