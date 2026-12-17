# Targa API specification

The public description of the Targa API, version 1: every call, every body
and every error, as an OpenAPI 3.1 document.

| File | What it is |
|---|---|
| `openapi.yaml` | The specification. The API is served at `https://api.targa.dev`. |
| `examples/` | JSON examples: events, verdicts, a problem, a webhook delivery, usage. `index.json` names the schema of each. |
| `tools/check.py` | Checks the specification and validates every example against its schema. |
| `tools/breaking.py` | Compares two versions of the specification and lists breaking changes. |
| `tests/` | Tests for both tools, and a check of the specification against the service's source. |

Guides and reference pages are at <https://targa.dev/api/docs>.

## The versioning promise

Within `/v1`, changes are additive only:

* new calls, new optional request fields and parameters, new headers;
* new response fields;
* new values in the enums of a response (categories, signals, `degraded`,
  error codes and the rest).

Clients must ignore fields and values they do not know. In `openapi.yaml`
an enum that may grow is written as `x-extensible-enum`; an `enum` is closed
and belongs to a request.

Nothing is removed or renamed within `/v1`. A change of that kind is a new
version in the path. `tools/breaking.py` holds every change to this
repository to that rule.

## Running the checks

Python 3.9 or later. The tools need PyYAML; the tests also need pytest and
coverage.

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt

# The specification and the examples
.venv/bin/python tools/check.py

# Breaking changes between the last commit and the working copy
git show HEAD:openapi.yaml > old.yaml
.venv/bin/python tools/breaking.py old.yaml openapi.yaml
rm old.yaml

# The tests, with coverage of tools/ (fails below 100%)
.venv/bin/coverage run -m pytest && .venv/bin/coverage report
```

`tools/check.py` exits 0 when it finds nothing. `tools/breaking.py OLD NEW`
exits 0 when nothing breaks and 1 with one line per breaking change.

`tests/test_service_conformance.py` compares the calls and the error codes
in the specification with the service's source. It looks for that source in
the directory named by `TARGA_API_REPO` (default: `../targa-api`) and is
skipped when it is not there.

## What breaking.py calls breaking

* a removed path, method or webhook;
* a removed response field, a response field that is no longer always
  present, or a removed response body;
* a request field, parameter or body that became required;
* a narrowed type or limit in a request, or a changed type in a response;
* a removed enum value in a request;
* a removed error code;
* a changed auth requirement.

## License

MIT. See `LICENSE`.
