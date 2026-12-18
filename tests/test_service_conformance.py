"""The spec against the service's source.

Reads the service's route table and its error codes and asserts that the
spec lists exactly the same calls and codes. The service's repository is
found through the environment variable TARGA_API_REPO (default:
../targa-api, beside this repository). Without it the tests are skipped.
"""

import os
import re
from pathlib import Path

import pytest

from tools.check import METHODS, load

ROOT = Path(__file__).resolve().parent.parent
REPO = Path(os.environ.get("TARGA_API_REPO") or ROOT.parent / "targa-api")
ROUTES = REPO / "crates" / "targa-service" / "src" / "routes.rs"
ERRORS = REPO / "crates" / "targa-api-types" / "src" / "error.rs"


def source(path):
    if not path.is_file():
        pytest.skip("the service's source is not here: %s (set TARGA_API_REPO)" % path)
    return path.read_text(encoding="utf-8")


def service_routes(text):
    """The (METHOD, path) pairs of an axum route table."""
    found = set()
    for start in re.finditer(r'\.route\(\s*"([^"]+)"\s*,', text):
        # The handlers run to the bracket that closes this .route( call,
        # which may be some lines further down.
        depth, end = 1, start.end()
        while depth and end < len(text):
            depth += {"(": 1, ")": -1}.get(text[end], 0)
            end += 1
        for method in re.findall(r"(?<![\w:])(%s)\(" % "|".join(METHODS), text[start.end():end]):
            found.add((method.upper(), start.group(1)))
    return found


def service_codes(text):
    """The codes of the ErrorCode enum, as they appear in JSON."""
    body = text.split("fn as_str", 1)[1].split("\n    }\n", 1)[0]
    return set(re.findall(r'Self::\w+\s*=>\s*"([a-z_]+)"', body))


def spec_routes(spec):
    return {(method.upper(), path) for path, item in spec["paths"].items() for method in METHODS if method in item}


def test_the_parsers_read_axum_and_the_enum():
    routes = service_routes(
        """
        .route("/v1/a", get(a))
        .route("/v1/a/{id}", put(b).patch(e).delete(c))
        .route("/v1/big", post(d).layer(DefaultBodyLimit::max(48 << 20)))
        .route(
            "/v1/a/{id}/long",
            get(f).layer(DefaultBodyLimit::max(1 << 20)),
        )
        """
    )
    assert routes == {
        ("GET", "/v1/a"),
        ("PUT", "/v1/a/{id}"),
        ("PATCH", "/v1/a/{id}"),
        ("DELETE", "/v1/a/{id}"),
        ("POST", "/v1/big"),
        ("GET", "/v1/a/{id}/long"),
    }
    codes = service_codes(
        """
        pub const fn title(self) -> &'static str { match self { Self::NotFound => "Not found" } }
        pub fn as_str(self) -> &'static str {
            match self {
                Self::NotFound => "not_found",
                Self::Internal => "internal",
            }
        }
        pub const ALL: [Self; 2] = [Self::NotFound, Self::Internal];
        """
    )
    assert codes == {"not_found", "internal"}


def shapes(routes):
    """Routes with the names of their path parameters left out.

    The service's router wants one name for a place in a path
    (/v1/spaces/{id} and /v1/spaces/{id}/events/{event}); the spec names
    each parameter for its reader ({space}, then {id}). The calls are the
    same when their paths agree but for those names.
    """
    return {(method, re.sub(r"\{[^}]+\}", "{}", path)) for method, path in routes}


def test_parameter_names_do_not_tell_calls_apart():
    assert shapes({("GET", "/v1/spaces/{id}/events/{event}/verdict")}) == shapes(
        {("GET", "/v1/spaces/{space}/events/{id}/verdict")}
    )
    assert shapes({("GET", "/v1/spaces/{id}")}) != shapes({("GET", "/v1/spaces/{id}/export")})


def test_the_spec_lists_exactly_the_calls_the_service_routes():
    in_service = shapes(service_routes(source(ROUTES)))
    in_spec = shapes(spec_routes(load(ROOT / "openapi.yaml")))
    assert in_service, "no routes were read from %s" % ROUTES
    assert in_spec - in_service == set(), "in the spec, not in the service"
    assert in_service - in_spec == set(), "in the service, not in the spec"


def test_the_spec_lists_exactly_the_error_codes_of_the_service():
    in_service = service_codes(source(ERRORS))
    spec = load(ROOT / "openapi.yaml")
    in_spec = spec["components"]["schemas"]["ErrorCode"]["x-extensible-enum"]
    assert in_service, "no codes were read from %s" % ERRORS
    assert len(in_spec) == len(set(in_spec))
    assert set(in_spec) == in_service
    assert spec["components"]["schemas"]["Problem"]["properties"]["code"] == {"$ref": "#/components/schemas/ErrorCode"}


def test_without_the_source_the_tests_are_skipped(tmp_path):
    with pytest.raises(pytest.skip.Exception):
        source(tmp_path / "missing.rs")
