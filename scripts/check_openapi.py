"""Structural check of contracts/openapi.yaml (CI step; needs PyYAML only).

Fails when: the file does not parse, a local $ref points nowhere, an operation has no
responses, an operationId repeats, or a path parameter in the URL is not declared.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

METHODS = {"get", "put", "post", "delete", "patch", "options", "head", "trace"}


def resolve(doc: dict, ref: str) -> bool:
    if not ref.startswith("#/"):
        return True  # external refs are out of scope
    node: object = doc
    for part in ref[2:].split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        if not isinstance(node, dict) or part not in node:
            return False
        node = node[part]
    return True


def walk_refs(node: object, where: str, out: list[tuple[str, str]]) -> None:
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "$ref" and isinstance(value, str):
                out.append((where, value))
            else:
                walk_refs(value, f"{where}/{key}", out)
    elif isinstance(node, list):
        for index, value in enumerate(node):
            walk_refs(value, f"{where}/{index}", out)


def declared_params(doc: dict, items: list) -> set[str]:
    names = set()
    for item in items or []:
        if isinstance(item, dict) and "$ref" in item:
            target: object = doc
            for part in item["$ref"][2:].split("/"):
                target = target.get(part, {}) if isinstance(target, dict) else {}
            item = target
        if isinstance(item, dict) and item.get("in") == "path":
            names.add(item.get("name"))
    return names


def check(path: Path) -> list[str]:
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    errors: list[str] = []
    if not str(doc.get("openapi", "")).startswith("3."):
        errors.append("openapi version must be 3.x")
    refs: list[tuple[str, str]] = []
    walk_refs(doc, "#", refs)
    errors += [f"{where}: unresolved $ref {ref}" for where, ref in refs if not resolve(doc, ref)]
    seen: dict[str, str] = {}
    for url, item in (doc.get("paths") or {}).items():
        url_params = set(re.findall(r"{([^}]+)}", url))
        shared = declared_params(doc, item.get("parameters", []))
        for method, op in item.items():
            if method not in METHODS:
                continue
            label = f"{method.upper()} {url}"
            if not op.get("responses"):
                errors.append(f"{label}: no responses")
            op_id = op.get("operationId")
            if op_id:
                if op_id in seen:
                    errors.append(f"{label}: operationId {op_id} repeats {seen[op_id]}")
                seen[op_id] = label
            missing = url_params - shared - declared_params(doc, op.get("parameters", []))
            if missing:
                errors.append(f"{label}: path parameter(s) not declared: {', '.join(sorted(missing))}")
    return errors


def main() -> int:
    path = Path(sys.argv[1] if len(sys.argv) > 1 else "contracts/openapi.yaml")
    errors = check(path)
    for error in errors:
        print(error)
    print(f"{path}: {'OK' if not errors else f'{len(errors)} problem(s)'}")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
