"""Builds one platform from layers: base, cloud, environment, then changes that agents proposed and people approved."""
from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, ValidationError

from .spec import Platform


class SpecError(ValueError):
    """Problems in the spec, in words that a person or an agent can act on."""


class Change(BaseModel):
    """One edit to the spec. Agents can express nothing else."""
    model_config = ConfigDict(extra="forbid")
    op: Literal["set", "remove"]
    path: str      # such as spec.nodePools[general].max
    value: Any = None
    why: str


def merge(a: Any, b: Any) -> Any:
    """Later layers win. Lists of named items are merged by name, other lists are replaced."""
    if isinstance(a, dict) and isinstance(b, dict):
        return {**a, **{k: merge(a[k], v) if k in a else v for k, v in b.items()}}
    named = lambda x: isinstance(x, list) and x and all(isinstance(i, dict) and "name" in i for i in x)
    if named(a) and named(b):
        out = {i["name"]: i for i in a}
        for i in b:
            out[i["name"]] = merge(out.get(i["name"], {}), i)
        return list(out.values())
    return b


TOKEN = re.compile(r"([A-Za-z][\w-]*)(?:\[([a-z][a-z0-9-]*)\])?(?:\.|$)")


def parse_path(path: str) -> list[str | tuple[str]]:
    parts, at = [], 0
    while at < len(path):
        m = TOKEN.match(path, at)
        if not m:
            raise SpecError(f'cannot read path "{path}". Use a form like spec.nodePools[general].max')
        parts.append(m[1])
        if m[2]:
            parts.append((m[2],))
        at = m.end()
    if not parts or path.endswith("."):
        raise SpecError(f'cannot read path "{path}"')
    return parts


def apply_change(doc: dict, c: Change) -> None:
    parts, node = parse_path(c.path), doc
    for p in parts[:-1]:
        nxt = next((i for i in node if isinstance(i, dict) and i.get("name") == p[0]), None) if isinstance(p, tuple) else node.get(p) if isinstance(node, dict) else None
        if nxt is None:
            raise SpecError(f'"{c.path}" does not exist')
        node = nxt
    last = parts[-1]
    if isinstance(last, tuple):                          # one item of a list, by name
        if not isinstance(node, list):
            raise SpecError(f'"{c.path}" is not a list')
        at = next((k for k, i in enumerate(node) if (i.get("name") if isinstance(i, dict) else i) == last[0]), None)
        if c.op == "remove":
            if at is None:
                raise SpecError(f'"{c.path}" does not exist')
            node.pop(at)
        else:
            value = {"name": last[0], **c.value} if isinstance(c.value, dict) else last[0]
            node.append(value) if at is None else node.__setitem__(at, value)
    elif not isinstance(node, dict):
        raise SpecError(f'"{c.path}" cannot be changed')
    elif c.op == "remove":
        if node.pop(last, None) is None:
            raise SpecError(f'"{c.path}" does not exist')
    else:
        node[last] = c.value


def validate(doc: dict) -> Platform:
    try:
        return Platform.model_validate(doc)
    except ValidationError as e:
        raise SpecError("\n".join(f"{'.'.join(map(str, x['loc'])) or 'platform'}: {x['msg'].removeprefix('Value error, ')}" for x in e.errors())) from None


def approved_file(root: Path, cloud: str, env: str) -> Path:
    return root / "spec" / "approved" / f"{cloud}-{env}.yaml"


def load_doc(root: Path, cloud: str, env: str) -> dict:
    doc: dict = {}
    for f in ("platform.yaml", f"clouds/{cloud}.yaml", f"envs/{env}.yaml"):
        p = root / "spec" / f
        if not p.exists():
            raise SpecError(f"spec/{f} does not exist")
        doc = merge(doc, yaml.safe_load(p.read_text()) or {})
    done = approved_file(root, cloud, env)
    if done.exists():
        for c in (yaml.safe_load(done.read_text()) or {}).get("changes", []):
            apply_change(doc, Change.model_validate({k: c.get(k) for k in ("op", "path", "value", "why")}))
    return doc


def load(root: Path, cloud: str, env: str) -> Platform:
    return validate(load_doc(root, cloud, env))


def with_changes(doc: dict, changes: list[Change]) -> tuple[dict, Platform]:
    doc = copy.deepcopy(doc)
    for c in changes:
        apply_change(doc, c)
    return doc, validate(doc)
