# Changelog

Changes to the specification of the Targa API. Within `/v1` every change is
additive; see the versioning promise in `README.md`.

## 1.0.0

The first version.

* `openapi.yaml`: every call of version 1 (events, later verdicts, feedback,
  spaces, policies, lists, usage, the webhook, health), the bodies, the
  headers, the errors with their 15 codes, and the webhook delivery.
* `examples/`: events, a direct verdict, a conversation verdict, a problem,
  a webhook delivery and usage.
* `tools/check.py` and `tools/breaking.py`, with tests.
