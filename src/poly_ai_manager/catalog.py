"""Turns an app's OpenAPI document plus the curated examples into what the API explorer shows."""

from __future__ import annotations

from typing import Any, Optional

from .apps import App
from .examples import GROUPS, SUGGESTIONS, WEBUI, Example, Op

METHODS = ("get", "post", "put", "patch", "delete")
CONSTRAINTS = {"minimum": "min", "maximum": "max", "maxLength": "max_length"}
MORE = "More"


def _resolve(schema: dict, doc: dict) -> dict:
    """Follows $ref and unwraps `X | None`, keeping the outer description and default."""
    outer = {k: v for k, v in schema.items() if k not in ("$ref", "anyOf", "allOf")}
    if "$ref" in schema:
        target: Any = doc
        for part in schema["$ref"].lstrip("#/").split("/"):
            target = target[part]
        return _resolve(target, doc) | outer
    options = [s for s in schema.get("anyOf") or schema.get("allOf") or [] if s.get("type") != "null"]
    return _resolve(options[0], doc) | outer if options else schema


def _is_file(schema: dict) -> bool:
    return schema.get("format") == "binary" or schema.get("contentMediaType") == "application/octet-stream"


def _kind(schema: dict, doc: dict) -> str:
    kind = schema.get("type")
    if isinstance(kind, list):
        kind = next((k for k in kind if k != "null"), "string")
    if _is_file(schema):
        return "file"
    if kind == "array":
        return "files" if _is_file(_resolve(schema.get("items") or {}, doc)) else "json"
    if kind == "object" or "properties" in schema:
        return "json"
    return kind or "string"


def _field(name: str, schema: dict, doc: dict, required: bool, where: str, description: Optional[str] = None) -> dict[str, Any]:
    s = _resolve(schema, doc)
    row = {"name": name, "in": where, "kind": _kind(s, doc), "required": required,
           "description": description or s.get("description") or ""}
    if s.get("default") is not None:
        row["default"] = s["default"]
    if s.get("enum"):
        row["enum"] = s["enum"]
    for key, short in CONSTRAINTS.items():
        if key in s:
            row[short] = s[key]
    if where == "body" and s.get("properties"):
        row["fields"] = [_field(n, p, doc, n in s.get("required", []), "body") for n, p in s["properties"].items()]
    return row


def _operation(app: App, doc: dict, path: str, method: str, spec: dict, op: Optional[Op]) -> dict[str, Any]:
    full = app.api_prefix + path
    fields = [_field(p["name"], p.get("schema") or {}, doc, p.get("required", False), p["in"], p.get("description"))
              for p in spec.get("parameters", []) if p["in"] in ("path", "query")]
    body = "none"
    for media, content in ((spec.get("requestBody") or {}).get("content") or {}).items():
        body = {"multipart/form-data": "multipart", "application/x-www-form-urlencoded": "form"}.get(media, "json")
        schema = _resolve(content.get("schema") or {}, doc)
        fields += [_field(n, p, doc, n in schema.get("required", []), "body") for n, p in (schema.get("properties") or {}).items()]
        break
    suggestions = SUGGESTIONS.get(app.id, {})
    for row in fields:
        if row["name"] in suggestions and not row["kind"].startswith("file"):
            row["suggest"] = suggestions[row["name"]]
    # FastAPI's default summary is the function name; a curated title says it better.
    summary = spec.get("summary") or ""
    description = op.description if op and op.description else spec.get("description") or summary
    examples = [{"name": e.name, "values": e.values} for e in (op.examples if op and op.examples else [Example("Defaults", {})])]
    return {"method": method.upper(), "path": full, "title": op.title if op else summary or full, "description": description,
            "body": body, "fields": fields, "examples": examples, "gpu": app.needs_gpu(method.upper(), full)}


def _webui_catalog(app: App) -> list[dict[str, Any]]:
    operations = [op | {"body": "raw", "fields": [], "gpu": app.needs_gpu(op["method"], op["path"])} for op in WEBUI]
    return [{"name": "Examples", "operations": operations}]


def build_catalog(app: App, doc: Optional[dict]) -> list[dict[str, Any]]:
    """Groups of operations: the curated ones first, then whatever else the app offers under "More"."""
    if doc is None:
        return _webui_catalog(app)
    available = {f"{method.upper()} {app.api_prefix}{path}": (path, method, spec)
                 for path, methods in doc.get("paths", {}).items() for method, spec in methods.items() if method in METHODS}
    groups = []
    for name, ops in GROUPS.get(app.id, {}).items():
        rows = [_operation(app, doc, *available.pop(key), op) for key, op in ops.items() if key in available]
        if rows:
            groups.append({"name": name, "operations": rows})
    if available:
        groups.append({"name": MORE, "operations": [_operation(app, doc, *entry, None) for entry in available.values()]})
    return groups
