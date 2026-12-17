"""Tests for tools/check.py."""

import copy
import json
import runpy
import sys
from pathlib import Path

import pytest

from tools import check

ROOT = Path(__file__).resolve().parent.parent


def minimal():
    """A small spec with nothing wrong in it."""
    return {
        "openapi": "3.1.0",
        "info": {"title": "T", "version": "1.0.0"},
        "servers": [{"url": "https://example.com"}],
        "security": [{"key": []}],
        "paths": {
            "/things/{id}": {
                "get": {
                    "operationId": "getThing",
                    "parameters": [{"name": "id", "in": "path", "required": True, "schema": {"type": "string"}}],
                    "responses": {
                        "200": {
                            "description": "A thing.",
                            "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Thing"}}},
                        },
                        "404": {"$ref": "#/components/responses/Problem"},
                    },
                }
            }
        },
        "webhooks": {
            "thing.made": {
                "post": {
                    "operationId": "receiveThing",
                    "security": [],
                    "responses": {"2XX": {"description": "Received."}},
                }
            }
        },
        "components": {
            "securitySchemes": {"key": {"type": "http", "scheme": "bearer"}},
            "responses": {
                "Problem": {
                    "description": "An error.",
                    "content": {"application/problem+json": {"schema": {"$ref": "#/components/schemas/Problem"}}},
                }
            },
            "schemas": {
                "Thing": {
                    "type": "object",
                    "required": ["id"],
                    "properties": {
                        "id": {"type": "string"},
                        "parts": {"type": "array", "items": {"$ref": "#/components/schemas/Thing"}},
                    },
                },
                "Problem": {"type": "object", "required": ["code"], "properties": {"code": {"type": "string"}}},
            },
        },
    }


def op(doc):
    return doc["paths"]["/things/{id}"]["get"]


# ----- The real files -----

def test_the_spec_and_its_examples_pass(capsys):
    assert check.main([]) == 0
    assert capsys.readouterr().out.startswith("OK: ")


def test_the_file_runs_as_a_script(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["check.py"])
    with pytest.raises(SystemExit) as e:
        runpy.run_path(str(ROOT / "tools" / "check.py"), run_name="__main__")
    assert e.value.code == 0
    assert capsys.readouterr().out.startswith("OK: ")


def test_main_reports_findings_and_fails(tmp_path, capsys):
    doc = minimal()
    del op(doc)["operationId"]
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps(doc), encoding="utf-8")
    assert check.main([str(spec), str(tmp_path)]) == 1
    out = capsys.readouterr().out
    assert "GET /things/{id}: no operationId" in out and "1 finding(s)" in out


def test_main_reads_examples_from_the_directory_given(tmp_path, capsys):
    spec = tmp_path / "spec.yaml"
    spec.write_text(json.dumps(minimal()), encoding="utf-8")  # JSON is YAML
    examples = tmp_path / "examples"
    examples.mkdir()
    (examples / "index.json").write_text('{"thing.json": "Thing"}', encoding="utf-8")
    (examples / "thing.json").write_text('{"id": "a", "parts": [{"id": "b"}]}', encoding="utf-8")
    assert check.main([str(spec), str(examples)]) == 0
    assert capsys.readouterr().out == "OK: 2 operations, 2 schemas, 1 examples\n"


# ----- References -----

def test_references_resolve_or_say_why():
    doc = {"a": {"b/c": {"~": 1}}, "loop": {"$ref": "#/loop"}}
    assert check.resolve(doc, "#/a/b~1c/~0") == 1
    for bad in ("other.yaml#/a", "#/a/missing", "#/a/b~1c/~0/deeper", None):
        with pytest.raises(check.RefError):
            check.resolve(doc, bad)
    with pytest.raises(check.RefError, match="loop"):
        check.deref(doc, doc["loop"])
    assert check.deref(doc, {"$ref": "#/a"}) == doc["a"]
    assert list(check.iter_refs({"x": [{"$ref": "#/a"}]})) == [("#/x/0", "#/a")]


# ----- The validator -----

DOC = {"components": {"schemas": {"Name": {"type": "string", "minLength": 2}}}}

VALID = [
    (1, True),
    ({"anything": 1}, {}),
    ("ab", {"$ref": "#/components/schemas/Name"}),
    (None, {"type": "null"}),
    (None, {"type": ["string", "null"]}),
    (True, {"type": "boolean"}),
    (3, {"type": "integer"}),
    (3.0, {"type": "integer"}),
    (3.5, {"type": "number"}),
    (3, {"type": "number", "minimum": 3, "maximum": 3}),
    ([], {"type": "array"}),
    ({}, {"type": "object"}),
    ("a", {"enum": ["a", "b"]}),
    ("a", {"const": "a"}),
    ("anything", {"type": "string", "x-extensible-enum": ["a"]}),
    ("abc", {"minLength": 3, "maxLength": 3}),
    ([1, 2], {"minItems": 2, "maxItems": 2, "items": {"type": "integer"}}),
    ("text", {"minimum": 5, "maxItems": 1}),
    ({"a": 1, "new": "x"}, {"type": "object", "required": ["a"], "properties": {"a": {"type": "integer"}}}),
    ({"k": 1}, {"additionalProperties": {"type": "integer"}}),
    ({"a": 1}, {"allOf": [{"required": ["a"]}, {"type": "object"}]}),
    ({"b": 1}, {"anyOf": [{"required": ["a"]}, {"required": ["b"]}]}),
    (1, {"oneOf": [{"type": "integer"}, {"type": "string"}]}),
]

INVALID = [
    (1, False, "nothing is allowed"),
    ("a", {"$ref": "#/components/schemas/Name"}, "minLength"),
    ("a", {"type": "null"}, "expected null"),
    (1, {"type": "boolean"}, "expected boolean"),
    (1, {"type": "string"}, "expected string"),
    (1, {"type": ["string", "null"]}, "expected string or null"),
    ({}, {"type": "array"}, "expected array"),
    ([], {"type": "object"}, "expected object"),
    (True, {"type": "integer"}, "expected integer"),
    ("1", {"type": "number"}, "expected number"),
    (3.5, {"type": "integer"}, "expected integer"),
    (3, {"type": "decimal"}, "expected decimal"),
    ("c", {"enum": ["a", "b"]}, "is not one of"),
    ("b", {"const": "a"}, "is not"),
    (2, {"minimum": 3}, "minimum"),
    (4, {"maximum": 3}, "maximum"),
    ("abcd", {"maxLength": 3}, "maxLength"),
    ([1], {"minItems": 2}, "minItems"),
    ([1, 2, 3], {"maxItems": 2}, "maxItems"),
    ([1, "x"], {"items": {"type": "integer"}}, "$[1]: expected integer"),
    ({}, {"required": ["a"]}, "a is required"),
    ({"a": "x"}, {"properties": {"a": {"type": "integer"}}}, "$.a: expected integer"),
    ({"k": "x"}, {"additionalProperties": {"type": "integer"}}, "$.k: expected integer"),
    ({"k": 1}, {"additionalProperties": False}, "$.k: nothing is allowed"),
    ({}, {"allOf": [{"required": ["a"]}]}, "a is required"),
    ({}, {"anyOf": [{"required": ["a"]}, {"required": ["b"]}]}, "none of anyOf"),
    (1, {"oneOf": [{"type": "integer"}, {"type": "number"}]}, "matches 2 of oneOf"),
    ("x", {"oneOf": [{"type": "integer"}, {"type": "number"}]}, "matches 0 of oneOf"),
]


@pytest.mark.parametrize("value,schema", VALID)
def test_valid_values_pass(value, schema):
    assert check.validate(value, schema, DOC) == []


@pytest.mark.parametrize("value,schema,finding", INVALID)
def test_invalid_values_are_found(value, schema, finding):
    found = check.validate(value, schema, DOC)
    assert found and any(finding in f for f in found), found


# ----- The structure -----

def test_the_minimal_spec_passes():
    assert check.check_spec(minimal()) == []


def test_a_spec_that_is_not_a_mapping_fails():
    assert check.check_spec([]) == ["the spec is not a mapping"]


def without(*keys):
    def change(doc):
        node = doc
        for key in keys[:-1]:
            node = node[key]
        del node[keys[-1]]
    return change


def setting(value, *keys):
    def change(doc):
        node = doc
        for key in keys[:-1]:
            node = node[key]
        node[keys[-1]] = value
    return change


GET = ("paths", "/things/{id}", "get")
STRUCTURE = [
    (setting("3.0.3", "openapi"), "openapi must be 3.1.x"),
    (without("info", "title"), "info.title is missing"),
    (without("info", "version"), "info.version is missing"),
    (without("servers"), "servers is missing"),
    (setting({}, "paths"), "paths is missing"),
    (setting({"$ref": "#/components/schemas/Gone"}, "components", "schemas", "Thing", "properties", "id"), "does not resolve"),
    (setting({"$ref": "https://example.com/x.yaml"}, "components", "schemas", "Thing", "properties", "id"), "not a local reference"),
    (without(*GET, "operationId"), "no operationId"),
    (setting("receiveThing", *GET, "operationId"), "operationId receiveThing is also used by"),
    (without("security"), "GET /things/{id}: no security requirement"),
    (setting([{"other": []}], *GET, "security"), "unknown security scheme other"),
    (setting([], *GET, "parameters"), "path parameter id is not declared"),
    (setting(False, *GET, "parameters", 0, "required"), "path parameter id must be required"),
    (setting("other", *GET, "parameters", 0, "name"), "parameter other is not in the path"),
    (without(*GET, "responses"), "no responses"),
    (setting({}, *GET, "responses"), "no responses"),
    (without(*GET, "responses", "200", "description"), "GET /things/{id} -> 200: no description"),
    (setting({"description": "No."}, *GET, "responses", "404"), "an error answer must be application/problem+json"),
    (setting({"description": "No."}, *GET, "responses", "default"), "an error answer must be application/problem+json"),
    (setting(False, "components", "schemas", "Thing", "additionalProperties"), "must stay open to new fields"),
    (setting({"allOf": [{"additionalProperties": False}]}, "components", "schemas", "Thing", "properties", "id"), "properties/id/allOf/0"),
]


@pytest.mark.parametrize("change,finding", STRUCTURE)
def test_structure_faults_are_found(change, finding):
    doc = minimal()
    change(doc)
    found = check.check_spec(doc)
    assert any(finding in f for f in found), found


def test_a_webhook_may_answer_without_a_problem_and_needs_no_path_parameters():
    doc = minimal()
    doc["webhooks"]["thing.made"]["post"]["responses"]["400"] = {"description": "Refused."}
    assert check.check_spec(doc) == []


def test_a_closed_request_body_is_allowed():
    doc = minimal()
    doc["components"]["schemas"]["Closed"] = {"type": "object", "additionalProperties": False}
    op(doc)["requestBody"] = {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/Closed"}}}}
    assert check.check_spec(doc) == []


# ----- The examples -----

def examples_dir(tmp_path, index, files):
    (tmp_path / "index.json").write_text(json.dumps(index), encoding="utf-8")
    for name, text in files.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    return tmp_path


def test_examples_need_an_index(tmp_path):
    found, count = check.check_examples(minimal(), tmp_path)
    assert count == 0 and found[0].endswith("index.json is missing")


def test_example_faults_are_found(tmp_path):
    directory = examples_dir(
        tmp_path,
        {"good.json": "Thing", "gone.json": "Thing", "odd.json": "Nothing", "broken.json": "Thing", "wrong.json": "Thing"},
        {
            "good.json": '{"id": "a"}',
            "odd.json": "{}",
            "broken.json": "{",
            "wrong.json": '{"parts": [{"id": 1}]}',
            "stray.json": "{}",
        },
    )
    found, count = check.check_examples(minimal(), directory)
    assert count == 5
    text = "\n".join(found)
    assert "stray.json: not listed in index.json" in text
    assert "gone.json: listed in index.json but missing" in text
    assert "odd.json: no schema named Nothing" in text
    assert "broken.json: not JSON" in text
    assert "wrong.json (Thing): $: id is required" in text
    assert "wrong.json (Thing): $.parts[0].id: expected string" in text
    assert "good.json" not in text


def test_every_example_in_the_repo_is_listed_and_valid():
    doc = check.load(ROOT / "openapi.yaml")
    found, count = check.check_examples(doc, ROOT / "examples")
    assert found == [] and count >= 6


def test_a_changed_example_fails_against_the_real_spec():
    doc = check.load(ROOT / "openapi.yaml")
    verdict = json.loads((ROOT / "examples" / "verdict-direct.json").read_text(encoding="utf-8"))
    schema = doc["components"]["schemas"]["Verdict"]
    assert check.validate(verdict, schema, doc) == []
    broken = copy.deepcopy(verdict)
    del broken["final"]
    broken["memory"] = {"events": "many"}
    found = check.validate(broken, schema, doc)
    assert "$: final is required" in found and any("$.memory.events" in f for f in found)
    # Answers stay open: a new field and a new enum value are fine.
    grown = dict(verdict, level="purple", new_field={"a": 1})
    assert check.validate(grown, schema, doc) == []
