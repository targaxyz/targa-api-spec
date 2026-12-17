#!/usr/bin/env python3
"""Checks openapi.yaml and the examples.

Usage: python tools/check.py [SPEC] [EXAMPLES_DIR]

The spec is checked for structure: every $ref resolves, every operation has
a unique operationId, responses and a security requirement, path parameters
match the path, error answers are problems, and no answer is closed to new
fields. Every example listed in EXAMPLES_DIR/index.json is then validated
against its schema with the small JSON Schema validator below.

Needs Python 3.9 or later and PyYAML.
"""

import json
import re
import sys
from pathlib import Path

import yaml

METHODS = ("get", "put", "post", "delete", "patch", "head", "options", "trace")
ROOT = Path(__file__).resolve().parent.parent


class RefError(Exception):
    """A $ref that does not resolve."""


def load(path):
    """Reads a YAML or JSON file."""
    text = Path(path).read_text(encoding="utf-8")
    if str(path).endswith(".json"):
        return json.loads(text)
    return yaml.safe_load(text)


def resolve(doc, ref):
    """Returns the node a local reference ("#/a/b") points at."""
    if not isinstance(ref, str) or not ref.startswith("#/"):
        raise RefError("not a local reference: %r" % (ref,))
    node = doc
    for part in ref[2:].split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        if not isinstance(node, dict) or part not in node:
            raise RefError("does not resolve: %s" % ref)
        node = node[part]
    return node


def deref(doc, node):
    """Follows $ref until a node that is not a reference."""
    seen = set()
    while isinstance(node, dict) and "$ref" in node:
        ref = node["$ref"]
        if ref in seen:
            raise RefError("reference loop: %s" % ref)
        seen.add(ref)
        node = resolve(doc, ref)
    return node


def iter_refs(node, where="#"):
    """Yields (where, ref) for every $ref in a document."""
    if isinstance(node, dict):
        for key, value in node.items():
            here = "%s/%s" % (where, key)
            if key == "$ref":
                yield where, value
            else:
                yield from iter_refs(value, here)
    elif isinstance(node, list):
        for i, value in enumerate(node):
            yield from iter_refs(value, "%s/%d" % (where, i))


def operations(doc):
    """Yields (section, path, method, operation) for paths and webhooks."""
    for section in ("paths", "webhooks"):
        for path, item in (doc.get(section) or {}).items():
            for method in METHODS:
                if isinstance(item, dict) and method in item:
                    yield section, path, method, item[method]


# ----- The JSON Schema subset -----

def _is_type(value, name):
    if name == "null":
        return value is None
    if name == "boolean":
        return isinstance(value, bool)
    if name == "string":
        return isinstance(value, str)
    if name == "array":
        return isinstance(value, list)
    if name == "object":
        return isinstance(value, dict)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    if name == "integer":
        return isinstance(value, int) or value.is_integer()
    return name == "number"


def _size(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _length(value, kinds):
    return len(value) if isinstance(value, kinds) else None


BOUNDS = (
    ("minimum", _size, lambda n, limit: n >= limit),
    ("maximum", _size, lambda n, limit: n <= limit),
    ("minLength", lambda v: _length(v, str), lambda n, limit: n >= limit),
    ("maxLength", lambda v: _length(v, str), lambda n, limit: n <= limit),
    ("minItems", lambda v: _length(v, list), lambda n, limit: n >= limit),
    ("maxItems", lambda v: _length(v, list), lambda n, limit: n <= limit),
)


def validate(value, schema, doc, where="$"):
    """Validates a value against a schema. Returns a list of findings.

    Understood: $ref, type (a name or a list of names), enum, const,
    properties, required, additionalProperties, items, allOf, anyOf, oneOf,
    minimum, maximum, minLength, maxLength, minItems, maxItems. Anything
    else, x-extensible-enum included, does not restrict the value.
    """
    if schema is True or schema == {}:
        return []
    if schema is False:
        return ["%s: nothing is allowed here" % where]
    out = []
    if "$ref" in schema:
        out += validate(value, resolve(doc, schema["$ref"]), doc, where)
    if "type" in schema:
        names = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(_is_type(value, n) for n in names):
            return out + ["%s: expected %s, found %s" % (where, " or ".join(names), json.dumps(value))]
    if "enum" in schema and value not in schema["enum"]:
        out.append("%s: %s is not one of %s" % (where, json.dumps(value), json.dumps(schema["enum"])))
    if "const" in schema and value != schema["const"]:
        out.append("%s: %s is not %s" % (where, json.dumps(value), json.dumps(schema["const"])))
    for key, measure, ok in BOUNDS:
        if key in schema:
            n = measure(value)
            if n is not None and not ok(n, schema[key]):
                out.append("%s: breaks %s %s" % (where, key, schema[key]))
    if isinstance(value, dict):
        props = schema.get("properties", {})
        for name in schema.get("required", []):
            if name not in value:
                out.append("%s: %s is required" % (where, name))
        extra = schema.get("additionalProperties", True)
        for name, item in value.items():
            if name in props:
                out += validate(item, props[name], doc, "%s.%s" % (where, name))
            else:
                out += validate(item, extra, doc, "%s.%s" % (where, name))
    if isinstance(value, list) and "items" in schema:
        for i, item in enumerate(value):
            out += validate(item, schema["items"], doc, "%s[%d]" % (where, i))
    for part in schema.get("allOf", []):
        out += validate(value, part, doc, where)
    if "anyOf" in schema and all(validate(value, s, doc, where) for s in schema["anyOf"]):
        out.append("%s: matches none of anyOf" % where)
    if "oneOf" in schema:
        hits = sum(1 for s in schema["oneOf"] if not validate(value, s, doc, where))
        if hits != 1:
            out.append("%s: matches %d of oneOf, not exactly one" % (where, hits))
    return out


# ----- The structure of the spec -----

def closed_schemas(doc, schema, where, seen=None):
    """Yields where a schema reachable from here sets additionalProperties: false."""
    seen = set() if seen is None else seen
    if not isinstance(schema, dict):
        return
    if "$ref" in schema:
        ref = schema["$ref"]
        if ref in seen:
            return
        seen.add(ref)
        yield from closed_schemas(doc, resolve(doc, ref), ref, seen)
    if schema.get("additionalProperties") is False:
        yield where
    for key in ("items", "additionalProperties"):
        yield from closed_schemas(doc, schema.get(key), "%s/%s" % (where, key), seen)
    for name, prop in schema.get("properties", {}).items():
        yield from closed_schemas(doc, prop, "%s/properties/%s" % (where, name), seen)
    for key in ("allOf", "anyOf", "oneOf"):
        for i, part in enumerate(schema.get(key, [])):
            yield from closed_schemas(doc, part, "%s/%s/%d" % (where, key, i), seen)


def _check_operation(doc, section, path, method, op, out):
    name = "%s %s" % (method.upper(), path)
    if "security" not in op and "security" not in doc:
        out.append("%s: no security requirement" % name)
    schemes = (doc.get("components") or {}).get("securitySchemes") or {}
    for requirement in op.get("security", doc.get("security", [])):
        for scheme in requirement:
            if scheme not in schemes:
                out.append("%s: unknown security scheme %s" % (name, scheme))

    declared = set()
    for raw in op.get("parameters", []):
        p = deref(doc, raw)
        if p.get("in") == "path":
            declared.add(p.get("name"))
            if p.get("required") is not True:
                out.append("%s: path parameter %s must be required" % (name, p.get("name")))
    in_path = set(re.findall(r"\{([^}]+)\}", path)) if section == "paths" else set()
    for missing in sorted(in_path - declared):
        out.append("%s: path parameter %s is not declared" % (name, missing))
    for unused in sorted(declared - in_path):
        out.append("%s: parameter %s is not in the path" % (name, unused))

    responses = op.get("responses")
    if not isinstance(responses, dict) or not responses:
        out.append("%s: no responses" % name)
        return
    for status, raw in responses.items():
        r = deref(doc, raw)
        here = "%s -> %s" % (name, status)
        if not r.get("description"):
            out.append("%s: no description" % here)
        content = r.get("content") or {}
        is_error = section == "paths" and (status == "default" or str(status)[:1] in ("4", "5"))
        if is_error and "application/problem+json" not in content:
            out.append("%s: an error answer must be application/problem+json" % here)
        if section == "paths":
            for media in content.values():
                for at in closed_schemas(doc, media.get("schema"), here):
                    out.append("%s: an answer must stay open to new fields (additionalProperties: false at %s)" % (here, at))


def check_spec(doc):
    """Checks the structure of an OpenAPI 3.1 document. Returns findings."""
    out = []
    if not isinstance(doc, dict):
        return ["the spec is not a mapping"]
    if not str(doc.get("openapi", "")).startswith("3.1"):
        out.append("openapi must be 3.1.x")
    info = doc.get("info") or {}
    for key in ("title", "version"):
        if not info.get(key):
            out.append("info.%s is missing" % key)
    if not doc.get("servers"):
        out.append("servers is missing")
    if not doc.get("paths"):
        out.append("paths is missing")

    broken = False
    for where, ref in iter_refs(doc):
        try:
            deref(doc, {"$ref": ref})
        except RefError as e:
            broken = True
            out.append("%s: $ref %s" % (where, e))
    if broken:
        # What follows reads through references.
        return out

    ids = {}
    for section, path, method, op in operations(doc):
        name = "%s %s" % (method.upper(), path)
        op_id = op.get("operationId")
        if not op_id:
            out.append("%s: no operationId" % name)
        elif op_id in ids:
            out.append("%s: operationId %s is also used by %s" % (name, op_id, ids[op_id]))
        else:
            ids[op_id] = name
        _check_operation(doc, section, path, method, op, out)
    return out


# ----- The examples -----

def check_examples(doc, directory):
    """Validates every example against its schema. Returns (findings, count)."""
    directory = Path(directory)
    index_path = directory / "index.json"
    if not index_path.is_file():
        return ["%s is missing" % index_path], 0
    index = json.loads(index_path.read_text(encoding="utf-8"))
    out = []
    schemas = (doc.get("components") or {}).get("schemas") or {}
    for path in sorted(directory.glob("*.json")):
        if path.name != "index.json" and path.name not in index:
            out.append("%s: not listed in index.json" % path.name)
    for name, schema_name in sorted(index.items()):
        path = directory / name
        if not path.is_file():
            out.append("%s: listed in index.json but missing" % name)
            continue
        if schema_name not in schemas:
            out.append("%s: no schema named %s" % (name, schema_name))
            continue
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except ValueError as e:
            out.append("%s: not JSON: %s" % (name, e))
            continue
        for finding in validate(value, schemas[schema_name], doc):
            out.append("%s (%s): %s" % (name, schema_name, finding))
    return out, len(index)


def main(argv=None):
    """Runs both checks. Returns the exit status."""
    args = list(sys.argv[1:] if argv is None else argv)
    spec = Path(args[0]) if args else ROOT / "openapi.yaml"
    examples = Path(args[1]) if len(args) > 1 else ROOT / "examples"
    doc = load(spec)
    findings = check_spec(doc)
    count = 0
    if not findings:
        more, count = check_examples(doc, examples)
        findings += more
    for finding in findings:
        print(finding)
    if findings:
        print("%d finding(s)" % len(findings))
        return 1
    ops = sum(1 for _ in operations(doc))
    schemas = len((doc.get("components") or {}).get("schemas") or {})
    print("OK: %d operations, %d schemas, %d examples" % (ops, schemas, count))
    return 0


if __name__ == "__main__":
    sys.exit(main())
