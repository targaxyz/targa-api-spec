#!/usr/bin/env python3
"""Lists the breaking changes between two versions of the spec.

Usage: python tools/breaking.py OLD NEW

Exits 0 when NEW breaks nothing that OLD promised, 1 with one line per
breaking change otherwise, 2 when called wrongly.

Breaking:
  * a removed path or method (or webhook);
  * a removed response field, a response field that is no longer always
    present, or a removed response body;
  * a field or parameter that became required in a request;
  * a narrowed type or limit in a request, or a changed type in a response;
  * a removed enum value in a request, or an enum added where none was;
  * a removed error code;
  * a changed auth requirement.

Not breaking: new paths and methods, new optional request fields and
parameters, new response fields, new enum values in responses, new error
codes.

Needs Python 3.9 or later and PyYAML.
"""

import sys
from pathlib import Path

if __package__:
    from .check import METHODS, deref, load
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from check import METHODS, deref, load

UPPER = ("maximum", "maxLength", "maxItems")
LOWER = ("minimum", "minLength", "minItems")


def flat(doc, schema):
    """A schema with its $ref followed and its allOf parts merged in."""
    schema = deref(doc, schema) if isinstance(schema, dict) else {}
    out = {k: v for k, v in schema.items() if k != "allOf"}
    out["properties"] = dict(schema.get("properties", {}))
    out["required"] = list(schema.get("required", []))
    for part in schema.get("allOf", []):
        part = flat(doc, part)
        out["properties"].update(part.pop("properties"))
        out["required"] += part.pop("required")
        for key, value in part.items():
            out.setdefault(key, value)
    return out


def types_of(schema):
    """The set of JSON types a schema allows, or None when it allows any."""
    t = schema.get("type")
    if t is None:
        return None
    names = set(t if isinstance(t, list) else [t])
    if "number" in names:
        names.add("integer")
    return names


def _ref(schema):
    return schema.get("$ref") if isinstance(schema, dict) else None


def compare_schema(old_doc, old, new_doc, new, request, where, out, seen=None):
    """Adds the breaking differences between two schemas to `out`.

    `request` says which way the data flows: in a request the caller writes
    it and the API reads it; in a response it is the other way round.
    """
    seen = set() if seen is None else seen
    pair = (_ref(old), _ref(new))
    if None not in pair:
        if pair in seen:
            return
        seen.add(pair)
    old, new = flat(old_doc, old), flat(new_doc, new)

    old_t, new_t = types_of(old), types_of(new)
    if request:
        if new_t is not None and (old_t is None or not old_t <= new_t):
            out.append("%s: the type was narrowed from %s to %s" % (where, _names(old_t), _names(new_t)))
    elif old_t is not None and (new_t is None or not new_t <= old_t):
        out.append("%s: the type changed from %s to %s" % (where, _names(old_t), _names(new_t)))

    if request:
        old_e, new_e = old.get("enum"), new.get("enum")
        if new_e is not None and old_e is None:
            out.append("%s: an enum was added to a request" % where)
        elif new_e is not None:
            for value in old_e:
                if value not in new_e:
                    out.append("%s: enum value %r was removed from a request" % (where, value))
        for key in UPPER:
            if key in new and (key not in old or new[key] < old[key]):
                out.append("%s: %s was narrowed to %s" % (where, key, new[key]))
        for key in LOWER:
            if key in new and (key not in old or new[key] > old[key]):
                out.append("%s: %s was narrowed to %s" % (where, key, new[key]))

    old_p, new_p = old["properties"], new["properties"]
    if request:
        for name in new["required"]:
            if name not in old["required"]:
                out.append("%s.%s: became required in a request" % (where, name))
    else:
        for name in old_p:
            if name not in new_p:
                out.append("%s.%s: the response field was removed" % (where, name))
            elif name in old["required"] and name not in new["required"]:
                out.append("%s.%s: the response field is no longer always present" % (where, name))
    for name in old_p:
        if name in new_p:
            compare_schema(old_doc, old_p[name], new_doc, new_p[name], request, "%s.%s" % (where, name), out, seen)

    for key in ("items", "additionalProperties"):
        if isinstance(old.get(key), dict) and isinstance(new.get(key), dict):
            compare_schema(old_doc, old[key], new_doc, new[key], request, "%s.%s" % (where, key), out, seen)
    for key in ("anyOf", "oneOf"):
        old_a, new_a = old.get(key, []), new.get(key, [])
        if request and len(new_a) < len(old_a):
            out.append("%s: an alternative of %s was removed from a request" % (where, key))
        for i, (a, b) in enumerate(zip(old_a, new_a)):
            compare_schema(old_doc, a, new_doc, b, request, "%s.%s[%d]" % (where, key, i), out, seen)


def _names(types):
    return "any" if types is None else "|".join(sorted(types))


def _params(doc, op):
    return {(p.get("in"), p.get("name")): p for p in (deref(doc, raw) for raw in op.get("parameters", []))}


def _content(doc, holder):
    """The schemas of a request body or a response, by media type."""
    holder = deref(doc, holder) if isinstance(holder, dict) else {}
    return {media: body.get("schema", {}) for media, body in (holder.get("content") or {}).items()}


def security_of(doc, op):
    """The auth an operation asks for, with what each scheme means."""
    schemes = (doc.get("components") or {}).get("securitySchemes") or {}
    wanted = []
    for requirement in op.get("security", doc.get("security", [])):
        wanted.append(sorted((name, sorted(scopes), repr(sorted(schemes.get(name, {}).items()))) for name, scopes in requirement.items()))
    return sorted(wanted)


def compare_operation(old_doc, old, new_doc, new, name, webhook, out):
    """Adds the breaking differences between two operations to `out`."""
    if security_of(old_doc, old) != security_of(new_doc, new):
        out.append("%s: the auth requirement changed" % name)

    old_params, new_params = _params(old_doc, old), _params(new_doc, new)
    for key, p in new_params.items():
        before = old_params.get(key)
        if not webhook and p.get("required") and not (before and before.get("required")):
            out.append("%s: %s parameter %s became required" % (name, key[0], key[1]))
        if before:
            compare_schema(
                old_doc, before.get("schema", {}), new_doc, p.get("schema", {}), not webhook,
                "%s %s parameter %s" % (name, key[0], key[1]), out,
            )

    old_body, new_body = old.get("requestBody"), new.get("requestBody")
    was_required = bool(old_body) and bool(deref(old_doc, old_body).get("required"))
    if not webhook and new_body and deref(new_doc, new_body).get("required") and not was_required:
        out.append("%s: the request body became required" % name)
    old_in, new_in = _content(old_doc, old_body), _content(new_doc, new_body)
    for media, schema in old_in.items():
        if media in new_in:
            # A webhook's body is sent by the API: the caller reads it.
            compare_schema(old_doc, schema, new_doc, new_in[media], not webhook, "%s request" % name, out)
        elif webhook:
            out.append("%s: the %s body was removed" % (name, media))

    if webhook:
        return
    new_responses = new.get("responses") or {}
    for status, response in (old.get("responses") or {}).items():
        old_out = _content(old_doc, response)
        new_out = _content(new_doc, new_responses.get(status))
        for media, schema in old_out.items():
            where = "%s -> %s" % (name, status)
            if media in new_out:
                compare_schema(old_doc, schema, new_doc, new_out[media], False, where, out)
            else:
                out.append("%s: the %s response body was removed" % (where, media))


def error_codes(doc):
    """The error codes of a spec: the values of Problem.code."""
    schemas = (doc.get("components") or {}).get("schemas") or {}
    code = flat(doc, flat(doc, schemas.get("Problem"))["properties"].get("code"))
    return list(code.get("enum") or code.get("x-extensible-enum") or [])


def breaking_changes(old, new):
    """Returns the breaking changes from the spec `old` to the spec `new`."""
    out = []
    for section in ("paths", "webhooks"):
        webhook = section == "webhooks"
        old_items, new_items = old.get(section) or {}, new.get(section) or {}
        for path, item in old_items.items():
            if path not in new_items:
                out.append("%s: the %s was removed" % (path, "webhook" if webhook else "path"))
                continue
            for method in METHODS:
                if method not in item:
                    continue
                name = "%s %s" % (method.upper(), path)
                if method not in new_items[path]:
                    out.append("%s: the method was removed" % name)
                    continue
                compare_operation(old, item[method], new, new_items[path][method], name, webhook, out)
    still = error_codes(new)
    for code in error_codes(old):
        if code not in still:
            out.append("error code %s was removed" % code)
    return out


def main(argv=None):
    """Compares two spec files. Returns the exit status."""
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 2:
        print("usage: breaking.py OLD NEW", file=sys.stderr)
        return 2
    changes = breaking_changes(load(args[0]), load(args[1]))
    for change in changes:
        print(change)
    if changes:
        print("%d breaking change(s)" % len(changes))
        return 1
    print("OK: no breaking changes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
