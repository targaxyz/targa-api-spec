"""Tests for tools/breaking.py: one per breaking rule, one per allowed change."""

import copy
import json
import runpy
import sys
from pathlib import Path

import pytest

from tools import breaking
from tools.check import load

ROOT = Path(__file__).resolve().parent.parent


def base():
    """A small spec that uses every construct the comparison reads."""
    return {
        "openapi": "3.1.0",
        "security": [{"key": []}],
        "paths": {
            "/things": {
                "get": {
                    "parameters": [
                        {"$ref": "#/components/parameters/limit"},
                        {"name": "sort", "in": "query", "schema": {"enum": ["name", "age"]}},
                    ],
                    "responses": {
                        "200": {
                            "description": "A page.",
                            "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Page"}}},
                        },
                        "default": {"$ref": "#/components/responses/Problem"},
                    },
                },
                "post": {
                    "requestBody": {
                        "required": True,
                        "content": {"application/json": {"schema": {"$ref": "#/components/schemas/NewThing"}}},
                    },
                    "responses": {
                        "200": {
                            "description": "The thing.",
                            "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Thing"}}},
                        },
                        "204": {"description": "Nothing."},
                    },
                },
            },
            "/health": {"get": {"security": [], "responses": {"200": {"description": "Up."}}}},
            "/notes": {
                "put": {
                    "requestBody": {"content": {"application/json": {"schema": {"type": "object"}}}},
                    "responses": {"204": {"description": "Done."}},
                }
            },
        },
        "webhooks": {
            "thing.made": {
                "post": {
                    "security": [],
                    "parameters": [{"name": "webhook-id", "in": "header", "required": True, "schema": {"type": "string"}}],
                    "requestBody": {
                        "required": True,
                        "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Thing"}}},
                    },
                    "responses": {"2XX": {"description": "Received."}},
                }
            }
        },
        "components": {
            "securitySchemes": {"key": {"type": "http", "scheme": "bearer"}},
            "parameters": {
                "limit": {"name": "limit", "in": "query", "schema": {"type": "integer", "minimum": 1, "maximum": 500}}
            },
            "responses": {
                "Problem": {
                    "description": "An error.",
                    "content": {"application/problem+json": {"schema": {"$ref": "#/components/schemas/Problem"}}},
                }
            },
            "schemas": {
                "Kind": {"type": "string", "enum": ["small", "large"]},
                "State": {"type": "string", "x-extensible-enum": ["new", "old"]},
                "NewThing": {
                    "type": "object",
                    "required": ["name"],
                    "properties": {
                        "name": {"type": "string", "minLength": 1, "maxLength": 64},
                        "kind": {"$ref": "#/components/schemas/Kind"},
                        "size": {"type": "number"},
                        "label": {},
                        "tags": {"type": "array", "maxItems": 10, "items": {"type": "string"}},
                        "owner": {"anyOf": [{"type": "string"}, {"type": "integer"}]},
                        "extra": {"type": "object", "additionalProperties": {"type": "string"}},
                    },
                },
                "Named": {"type": "object", "required": ["name"], "properties": {"name": {"type": "string"}}},
                "Thing": {
                    "allOf": [
                        {"$ref": "#/components/schemas/Named"},
                        {
                            "type": "object",
                            "required": ["id"],
                            "properties": {
                                "id": {"type": "string"},
                                "state": {"$ref": "#/components/schemas/State"},
                                "count": {"type": "integer"},
                                "note": {"type": ["string", "null"]},
                                "parent": {"$ref": "#/components/schemas/Thing"},
                            },
                        },
                    ]
                },
                "Page": {
                    "type": "object",
                    "required": ["things"],
                    "properties": {"things": {"type": "array", "items": {"$ref": "#/components/schemas/Thing"}}},
                },
                "Problem": {
                    "type": "object",
                    "required": ["code"],
                    "properties": {"code": {"$ref": "#/components/schemas/ErrorCode"}},
                },
                "ErrorCode": {"type": "string", "x-extensible-enum": ["not_found", "internal"]},
            },
        },
    }


def schemas(doc):
    return doc["components"]["schemas"]


def thing(doc):
    return schemas(doc)["Thing"]["allOf"][1]


def changed(change):
    new = base()
    change(new)
    return breaking.breaking_changes(base(), new)


def test_the_same_spec_breaks_nothing():
    assert breaking.breaking_changes(base(), base()) == []
    spec = load(ROOT / "openapi.yaml")
    assert breaking.breaking_changes(spec, copy.deepcopy(spec)) == []


# ----- Breaking: one test per rule -----

def test_a_removed_path_is_breaking():
    assert changed(lambda d: d["paths"].pop("/health")) == ["/health: the path was removed"]


def test_a_removed_method_is_breaking():
    assert changed(lambda d: d["paths"]["/things"].pop("post")) == ["POST /things: the method was removed"]


def test_a_removed_webhook_is_breaking():
    assert changed(lambda d: d["webhooks"].pop("thing.made")) == ["thing.made: the webhook was removed"]


def test_a_removed_response_field_is_breaking():
    found = changed(lambda d: thing(d)["properties"].pop("count"))
    assert "POST /things -> 200.count: the response field was removed" in found
    assert "GET /things -> 200.things.items.count: the response field was removed" in found
    assert "POST thing.made request.count: the response field was removed" in found


def test_a_response_field_that_may_now_be_absent_is_breaking():
    found = changed(lambda d: thing(d)["required"].remove("id"))
    assert "POST /things -> 200.id: the response field is no longer always present" in found


def test_a_removed_response_body_is_breaking():
    def change(d):
        d["paths"]["/things"]["post"]["responses"].pop("200")
    assert changed(change) == ["POST /things -> 200: the application/json response body was removed"]


def test_a_removed_webhook_body_is_breaking():
    def change(d):
        d["webhooks"]["thing.made"]["post"].pop("requestBody")
    assert changed(change) == ["POST thing.made: the application/json body was removed"]


def test_a_field_that_became_required_in_a_request_is_breaking():
    assert changed(lambda d: schemas(d)["NewThing"]["required"].append("kind")) == [
        "POST /things request.kind: became required in a request"
    ]


def test_a_new_required_request_field_is_breaking():
    def change(d):
        schemas(d)["NewThing"]["properties"]["colour"] = {"type": "string"}
        schemas(d)["NewThing"]["required"].append("colour")
    assert changed(change) == ["POST /things request.colour: became required in a request"]


def test_a_parameter_that_became_required_is_breaking():
    def change(d):
        d["components"]["parameters"]["limit"]["required"] = True
    assert changed(change) == ["GET /things: query parameter limit became required"]


def test_a_new_required_parameter_is_breaking():
    def change(d):
        d["paths"]["/things"]["get"]["parameters"].append({"name": "space", "in": "query", "required": True})
    assert changed(change) == ["GET /things: query parameter space became required"]


def test_a_request_body_that_became_required_is_breaking():
    def change(d):
        d["paths"]["/notes"]["put"]["requestBody"]["required"] = True
    assert changed(change) == ["PUT /notes: the request body became required"]


def test_a_new_required_request_body_is_breaking():
    def change(d):
        d["paths"]["/health"]["get"]["requestBody"] = {"required": True, "content": {}}
    assert changed(change) == ["GET /health: the request body became required"]


def test_a_narrowed_request_type_is_breaking():
    def change(d):
        schemas(d)["NewThing"]["properties"]["size"]["type"] = "integer"
    assert changed(change) == ["POST /things request.size: the type was narrowed from integer|number to integer"]


def test_a_type_added_to_an_untyped_request_field_is_breaking():
    def change(d):
        schemas(d)["NewThing"]["properties"]["label"] = {"type": "string"}
    assert changed(change) == ["POST /things request.label: the type was narrowed from any to string"]


def test_a_narrowed_parameter_type_is_breaking():
    def change(d):
        d["components"]["parameters"]["limit"]["schema"]["maximum"] = 100
    assert changed(change) == ["GET /things query parameter limit: maximum was narrowed to 100"]


def test_a_narrowed_request_limit_is_breaking():
    def change(d):
        props = schemas(d)["NewThing"]["properties"]
        props["name"]["minLength"] = 2
        props["name"]["maxLength"] = 32
        props["tags"]["maxItems"] = 5
        props["tags"]["minItems"] = 1
    assert changed(change) == [
        "POST /things request.name: maxLength was narrowed to 32",
        "POST /things request.name: minLength was narrowed to 2",
        "POST /things request.tags: maxItems was narrowed to 5",
        "POST /things request.tags: minItems was narrowed to 1",
    ]


def test_a_narrowed_type_inside_a_request_array_or_map_is_breaking():
    def change(d):
        props = schemas(d)["NewThing"]["properties"]
        props["tags"]["items"] = {"type": "string", "enum": ["a"]}
        props["extra"]["additionalProperties"] = {"type": "string", "maxLength": 3}
    assert changed(change) == [
        "POST /things request.tags.items: an enum was added to a request",
        "POST /things request.extra.additionalProperties: maxLength was narrowed to 3",
    ]


def test_a_removed_request_alternative_is_breaking():
    def change(d):
        schemas(d)["NewThing"]["properties"]["owner"]["anyOf"].pop()
    assert changed(change) == ["POST /things request.owner: an alternative of anyOf was removed from a request"]


def test_a_narrowed_request_alternative_is_breaking():
    def change(d):
        schemas(d)["NewThing"]["properties"]["owner"]["anyOf"][1] = {"type": "boolean"}
    assert changed(change) == ["POST /things request.owner.anyOf[1]: the type was narrowed from integer to boolean"]


def test_a_changed_response_type_is_breaking():
    def change(d):
        thing(d)["properties"]["count"]["type"] = "number"
    assert "POST /things -> 200.count: the type changed from integer to integer|number" in changed(change)


def test_a_response_field_that_loses_its_type_is_breaking():
    def change(d):
        thing(d)["properties"]["count"] = {}
    assert "POST /things -> 200.count: the type changed from integer to any" in changed(change)


def test_a_removed_enum_value_in_a_request_is_breaking():
    assert changed(lambda d: schemas(d)["Kind"]["enum"].remove("large")) == [
        "POST /things request.kind: enum value 'large' was removed from a request"
    ]


def test_a_removed_enum_value_in_a_parameter_is_breaking():
    def change(d):
        d["paths"]["/things"]["get"]["parameters"][1]["schema"]["enum"].remove("age")
    assert changed(change) == ["GET /things query parameter sort: enum value 'age' was removed from a request"]


def test_a_removed_error_code_is_breaking():
    assert changed(lambda d: schemas(d)["ErrorCode"]["x-extensible-enum"].remove("internal")) == [
        "error code internal was removed"
    ]


def test_a_removed_error_code_is_breaking_in_a_closed_enum_too():
    old, new = base(), base()
    schemas(old)["ErrorCode"] = {"type": "string", "enum": ["not_found", "internal"]}
    schemas(new)["ErrorCode"] = {"type": "string", "enum": ["not_found"]}
    assert breaking.breaking_changes(old, new) == ["error code internal was removed"]


def test_auth_added_to_an_open_call_is_breaking():
    assert changed(lambda d: d["paths"]["/health"]["get"].pop("security")) == [
        "GET /health: the auth requirement changed"
    ]


def test_auth_removed_from_a_call_is_breaking():
    def change(d):
        d["paths"]["/notes"]["put"]["security"] = []
    assert changed(change) == ["PUT /notes: the auth requirement changed"]


def test_a_changed_security_scheme_is_breaking():
    def change(d):
        d["components"]["securitySchemes"]["key"] = {"type": "apiKey", "in": "header", "name": "X-Key"}
    found = changed(change)
    assert "GET /things: the auth requirement changed" in found
    assert "GET /health: the auth requirement changed" not in found


# ----- Not breaking: one test per allowed change -----

def test_a_new_path_is_allowed():
    def change(d):
        d["paths"]["/more"] = {"get": {"responses": {"200": {"description": "More."}}}}
    assert changed(change) == []


def test_a_new_method_is_allowed():
    def change(d):
        d["paths"]["/health"]["head"] = {"security": [], "responses": {"200": {"description": "Up."}}}
    assert changed(change) == []


def test_a_new_webhook_is_allowed():
    def change(d):
        d["webhooks"]["thing.gone"] = copy.deepcopy(d["webhooks"]["thing.made"])
    assert changed(change) == []


def test_a_new_optional_request_field_is_allowed():
    def change(d):
        schemas(d)["NewThing"]["properties"]["colour"] = {"type": "string", "enum": ["red"]}
    assert changed(change) == []


def test_a_new_optional_parameter_is_allowed():
    def change(d):
        d["paths"]["/things"]["get"]["parameters"].append({"name": "cursor", "in": "query", "schema": {"type": "string"}})
    assert changed(change) == []


def test_a_new_optional_request_body_is_allowed():
    def change(d):
        d["paths"]["/health"]["get"]["requestBody"] = {"content": {"application/json": {"schema": {"type": "object"}}}}
    assert changed(change) == []


def test_a_new_response_field_is_allowed():
    def change(d):
        thing(d)["properties"]["colour"] = {"type": "string"}
        thing(d)["required"].append("colour")
    assert changed(change) == []


def test_a_new_enum_value_in_a_response_is_allowed():
    assert changed(lambda d: schemas(d)["State"]["x-extensible-enum"].append("gone")) == []


def test_a_new_value_in_a_closed_response_enum_is_allowed():
    old, new = base(), base()
    schemas(old)["State"] = {"type": "string", "enum": ["new", "old"]}
    schemas(new)["State"] = {"type": "string", "enum": ["new", "old", "gone"]}
    assert breaking.breaking_changes(old, new) == []


def test_a_new_enum_value_in_a_request_is_allowed():
    assert changed(lambda d: schemas(d)["Kind"]["enum"].append("huge")) == []


def test_a_new_error_code_is_allowed():
    assert changed(lambda d: schemas(d)["ErrorCode"]["x-extensible-enum"].append("gone")) == []


def test_a_new_response_and_a_new_header_are_allowed():
    def change(d):
        d["paths"]["/things"]["post"]["responses"]["202"] = {
            "description": "Later.",
            "headers": {"X-New": {"schema": {"type": "string"}}},
            "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Thing"}}},
        }
    assert changed(change) == []


def test_a_widened_request_is_allowed():
    def change(d):
        props = schemas(d)["NewThing"]["properties"]
        props["size"]["type"] = ["number", "string"]
        props["name"]["maxLength"] = 128
        props["name"].pop("minLength")
        props["owner"]["anyOf"].append({"type": "boolean"})
        schemas(d)["NewThing"]["required"].remove("name")
        d["components"]["parameters"]["limit"]["schema"]["maximum"] = 1000
        d["paths"]["/things"]["post"]["requestBody"]["required"] = False
    assert changed(change) == []


def test_a_narrowed_response_is_allowed():
    def change(d):
        thing(d)["properties"]["note"]["type"] = "string"
        thing(d)["properties"]["count"]["maximum"] = 10
        thing(d)["required"].append("state")
    assert changed(change) == []


def test_a_new_webhook_header_is_allowed():
    def change(d):
        d["webhooks"]["thing.made"]["post"]["parameters"].append(
            {"name": "webhook-timestamp", "in": "header", "required": True, "schema": {"type": "integer"}}
        )
    assert changed(change) == []


def test_changed_descriptions_are_allowed():
    def change(d):
        schemas(d)["Thing"]["description"] = "A thing."
        d["paths"]["/things"]["get"]["summary"] = "List things"
    assert changed(change) == []


# ----- The parts -----

def test_a_spec_without_a_problem_schema_has_no_error_codes():
    assert breaking.error_codes({}) == []
    assert breaking.error_codes(base()) == ["not_found", "internal"]


def test_allof_parts_are_merged():
    flat = breaking.flat(base(), {"$ref": "#/components/schemas/Thing"})
    assert sorted(flat["required"]) == ["id", "name"]
    assert set(flat["properties"]) == {"name", "id", "state", "count", "note", "parent"}
    assert flat["type"] == "object"
    assert breaking.flat(base(), None) == {"properties": {}, "required": []}


# ----- The command -----

def write(tmp_path, name, doc):
    path = tmp_path / name
    path.write_text(json.dumps(doc), encoding="utf-8")
    return str(path)


def test_the_command_exits_0_when_nothing_breaks(tmp_path, capsys):
    old = write(tmp_path, "old.json", base())
    assert breaking.main([old, old]) == 0
    assert capsys.readouterr().out == "OK: no breaking changes\n"


def test_the_command_exits_1_and_lists_what_breaks(tmp_path, capsys):
    new = base()
    new["paths"].pop("/health")
    code = breaking.main([write(tmp_path, "old.json", base()), write(tmp_path, "new.yaml", new)])
    assert code == 1
    assert capsys.readouterr().out == "/health: the path was removed\n1 breaking change(s)\n"


def test_the_command_exits_2_when_called_wrongly(capsys):
    assert breaking.main(["only-one"]) == 2
    assert "usage" in capsys.readouterr().err


def test_the_file_runs_as_a_script(monkeypatch, capsys):
    spec = str(ROOT / "openapi.yaml")
    monkeypatch.setattr(sys, "argv", ["breaking.py", spec, spec])
    monkeypatch.setattr(sys, "path", list(sys.path))
    with pytest.raises(SystemExit) as e:
        runpy.run_path(str(ROOT / "tools" / "breaking.py"), run_name="__main__")
    assert e.value.code == 0
    assert capsys.readouterr().out == "OK: no breaking changes\n"
