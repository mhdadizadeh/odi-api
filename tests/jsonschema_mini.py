"""Minimal JSON Schema validator for the subset used by the OpenLineage spec files (development tests only)."""
import json
from pathlib import Path

STANDARDS = Path(__file__).resolve().parents[1] / "docs" / "standards"


class Registry:
    def __init__(self, *files: Path) -> None:
        self.docs = {}
        for f in files:
            d = json.loads(Path(f).read_text())
            self.docs[d["$id"].split("#")[0]] = d

    def resolve(self, ref: str, base: str):
        url, _, pointer = ref.partition("#")
        doc = self.docs[url or base]
        node = doc
        for part in [p for p in pointer.split("/") if p]:
            node = node[part]
        return node, url or base


def validate(instance, schema, registry: Registry, base: str, path: str = "$") -> list[str]:
    errors: list[str] = []
    if "$ref" in schema:
        target, new_base = registry.resolve(schema["$ref"], base)
        return validate(instance, target, registry, new_base, path)
    for sub in schema.get("allOf", []):
        errors += validate(instance, sub, registry, base, path)
    if "anyOf" in schema and not any(not validate(instance, s, registry, base, path) for s in schema["anyOf"]):
        errors.append(f"{path}: no anyOf branch matches")
    if "not" in schema and not validate(instance, schema["not"], registry, base, path) and isinstance(instance, dict):
        errors.append(f"{path}: matches a forbidden schema")
    t = schema.get("type")
    py = {"object": dict, "array": list, "string": str, "boolean": bool, "number": (int, float), "integer": int}
    if t in py and not isinstance(instance, py[t]):
        return errors + [f"{path}: expected {t}"]
    if isinstance(instance, dict):
        for key in schema.get("required", []):
            if key not in instance:
                errors.append(f"{path}: missing {key}")
        props = schema.get("properties", {})
        extra = schema.get("additionalProperties", True)
        for key, value in instance.items():
            if key in props:
                errors += validate(value, props[key], registry, base, f"{path}.{key}")
            elif isinstance(extra, dict):
                errors += validate(value, extra, registry, base, f"{path}.{key}")
            elif extra is False:
                errors.append(f"{path}: unexpected {key}")
    if isinstance(instance, list) and "items" in schema:
        for i, v in enumerate(instance):
            errors += validate(v, schema["items"], registry, base, f"{path}[{i}]")
    if "enum" in schema and instance not in schema["enum"]:
        errors.append(f"{path}: not in enum")
    return errors
