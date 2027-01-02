"""Run records on disk: state that survives a restart, and an audit log that shows tampering."""
from __future__ import annotations

import hashlib
import json
import os
import secrets
from datetime import datetime, timezone
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel

from .load import Change
from .policy import Finding


class Phase(StrEnum):
    DESIGN = "design"
    NEEDS_PERSON = "needs_person"        # the agents could not settle it
    AWAITING_APPROVAL = "awaiting_approval"
    REJECTED = "rejected"
    APPLYING = "applying"
    FAILED = "failed"
    DONE = "done"


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Run(BaseModel):
    id: str
    cloud: str
    env: str
    request: str
    requested_by: str
    created: str
    phase: Phase = Phase.DESIGN
    rounds: int = 0
    changes: list[Change] = []
    findings: list[Finding] = []
    questions: list[str] = []
    assumptions: list[str] = []
    plan: dict | None = None
    cis: dict[str, int] = {}
    briefing: str = ""
    digest: str | None = None
    approval: dict | None = None
    outputs: dict = {}
    error: str | None = None


class Store:
    def __init__(self, root: Path):
        self.base = root / ".akp"

    def folder(self, run_id: str) -> Path:
        if not run_id.replace("-", "").isalnum():
            raise ValueError("bad run id")
        return self.base / "runs" / run_id

    def new(self, **kw) -> Run:
        run = Run(id=f"{datetime.now(timezone.utc):%Y%m%d}-{secrets.token_hex(3)}", created=now(), **kw)
        self.folder(run.id).mkdir(parents=True, mode=0o700)
        self.log(run, "started", by=run.requested_by, request=run.request)
        self.save(run)
        return run

    def save(self, run: Run) -> None:
        path = self.folder(run.id) / "run.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(run.model_dump_json(indent=2))
        os.replace(tmp, path)

    def get(self, run_id: str) -> Run:
        path = self.folder(run_id) / "run.json"
        if not path.exists():
            raise ValueError(f"there is no run {run_id}")
        return Run.model_validate_json(path.read_text())

    def all(self) -> list[Run]:
        return sorted((self.get(p.parent.name) for p in self.base.glob("runs/*/run.json")), key=lambda r: (r.created, r.id))      # an ID is random within a day

    # Each entry carries the hash of the one before it, so an edit or a deletion in the middle breaks the chain.
    def log(self, run: Run, event: str, **data) -> None:
        path, prev = self.folder(run.id) / "audit.jsonl", "0" * 64
        if path.exists():
            prev = json.loads(path.read_text().splitlines()[-1])["hash"]
        entry = {"at": now(), "event": event, **data, "prev": prev}
        entry["hash"] = hashlib.sha256(json.dumps(entry, sort_keys=True).encode()).hexdigest()
        with path.open("a") as f:
            f.write(json.dumps(entry) + "\n")

    def audit(self, run_id: str) -> list[dict]:
        entries, prev = [json.loads(x) for x in (self.folder(run_id) / "audit.jsonl").read_text().splitlines()], "0" * 64
        for i, e in enumerate(entries):
            body = {k: v for k, v in e.items() if k != "hash"}
            if e["prev"] != prev or hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest() != e["hash"]:
                raise ValueError(f"the audit log was altered at entry {i + 1}")
            prev = e["hash"]
        return entries
