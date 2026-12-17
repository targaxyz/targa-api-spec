# Changelog

Changes to the specification of the Targa API. Within `/v1` every change is
additive; see the versioning promise in `README.md`.

## 1.1.0

Additive. Nothing is removed or renamed.

* Two error codes: `body_too_large` (413), for a body over its limit
  (256 KiB on `POST /v1/events`, 1 MiB on the other calls, batches as
  before), and `idempotency_in_progress` (409, with `Retry-After: 1`), for a
  call whose idempotency key is still in use by a call that is running.
* Every error is `application/problem+json`, also a wrong method, a query or
  path that cannot be read and a body that is not JSON: `invalid_request`
  (`method not allowed` for a wrong method).
* `POST /v1/events`: an event Targa holds with no verdict of its own
  (backfilled, or whose first call was cancelled or failed) is judged as a
  first call; 503 is answered only while the first call is running.
* `POST /v1/events/batch` may answer 503 `unavailable`; it says how long a
  batch of 1000 events may take, and states its body limit (20,480,000
  bytes; over it, `batch_too_large`).
* `413` is listed on every call that takes a body; `409` carries
  `Retry-After`.
* `POST /v1/webhook/rotate` and `POST /v1/webhook/replay` say they are not
  idempotent and when they may be tried again.

## 1.0.0

The first version.

* `openapi.yaml`: every call of version 1 (events, later verdicts, feedback,
  spaces, policies, lists, usage, the webhook, health), the bodies, the
  headers, the errors with their 15 codes, and the webhook delivery.
* `examples/`: events, a direct verdict, a conversation verdict, a problem,
  a webhook delivery and usage.
* `tools/check.py` and `tools/breaking.py`, with tests.
