from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app import create_app

METHODS = {"get", "post", "put", "patch", "delete", "head", "options", "trace"}


def resolve_pointer(document: dict, reference: str) -> None:
    if not reference.startswith("#/"):
        raise ValueError(f"Only local OpenAPI references are expected: {reference}")
    current = document
    for part in reference[2:].split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        if not isinstance(current, dict) or part not in current:
            raise ValueError(f"Broken OpenAPI reference: {reference}")
        current = current[part]


def check_references(node, document: dict) -> int:
    if isinstance(node, dict):
        references = 0
        for key, value in node.items():
            if key == "$ref":
                resolve_pointer(document, value)
                references += 1
            else:
                references += check_references(value, document)
        return references
    if isinstance(node, list):
        return sum(check_references(item, document) for item in node)
    return 0


def canonical_path(path: str) -> str:
    return re.sub(
        r"{([^}]+)}",
        lambda match: "{" + match.group(1).replace("_", "").lower() + "}",
        path,
    )


def flask_path(rule: str) -> str:
    path = re.sub(r"<(?:[^:<>]+:)?([^<>]+)>", r"{\1}", rule)
    return canonical_path(path.removeprefix("/api/v1"))


def main() -> None:
    source = ROOT / "docs" / "openapi.yaml"
    document = yaml.safe_load(source.read_text(encoding="utf-8"))
    if document.get("openapi") != "3.0.3":
        raise AssertionError("Expected OpenAPI 3.0.3")
    documented = {
        (canonical_path(path), method)
        for path, path_item in document["paths"].items()
        for method, operation in path_item.items()
        if method in METHODS
    }
    for path, path_item in document["paths"].items():
        for method, operation in path_item.items():
            if method not in METHODS:
                continue
            if not operation.get("summary") or not operation.get("responses"):
                raise AssertionError(f"Missing summary/responses: {method.upper()} {path}")
            for parameter in operation.get("parameters", []):
                if "$ref" in parameter:
                    continue
                if parameter.get("in") == "path" and parameter.get("required") is not True:
                    raise AssertionError(f"Path parameter must be required: {parameter}")
    app = create_app()
    implemented = {
        (flask_path(rule.rule), method.lower())
        for rule in app.url_map.iter_rules()
        if rule.rule.startswith("/api/v1")
        for method in rule.methods
        if method in {"GET", "POST", "PUT", "PATCH", "DELETE"}
    }
    if documented != implemented:
        raise AssertionError(
            f"OpenAPI/routes differ; missing from docs={sorted(implemented-documented)}; "
            f"missing from Flask={sorted(documented-implemented)}"
        )
    if len(documented) < 8:
        raise AssertionError("The API must document at least eight operations")
    reference_count = check_references(document, document)
    evidence = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "openapi_version": document["openapi"],
        "operation_count": len(documented),
        "local_reference_count": reference_count,
        "all_local_references_resolve": True,
        "all_operations_have_summaries_and_responses": True,
        "matches_flask_methods_and_paths": True,
        "path_comparison": "OpenAPI and Flask URI templates are identical after normalizing placeholder spelling such as projectId/project_id",
        "operations": [
            {"method": method.upper(), "path": path}
            for path, method in sorted(documented)
        ],
        "scope_note": "Structural checks and exact Flask method/path comparison; this is not a live HTTP contract test for every response schema.",
    }
    destination = ROOT / "docs" / "evidence" / "openapi_validation.json"
    destination.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"OpenAPI validated: {len(documented)} operations, {reference_count} local references, exact Flask path/method match")
    print(f"Evidence: {destination.relative_to(ROOT).as_posix()}")


if __name__ == "__main__":
    main()
