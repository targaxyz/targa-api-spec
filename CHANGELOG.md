# Changelog

Changes to the specification of the Targa API. Within `/v1` every change is
additive from 2.0.0 on; see the versioning promise in `README.md`. The
version here is that of the document. The path of the API stays `/v1`.

## 2.3.0

Added:

- The settings `platform` and `may_share_contacts`, `may_move_app`,
  `may_ask_money`, `may_pay_outside`, `may_ask_documents`, `may_post_links`
  and `may_advertise`: what your users may do with things that are not
  harmful by themselves. With none of them set, nothing changes. Each rule a
  message goes against is in `signals` under the name of its setting.

## 2.2.0

Added:

- `images` on a `message` event, for accounts whose `max_tier` is
  `context_plus`: their text and QR codes are read and judged with the
  message. The signals `image_read` and `image_unread`.

## 2.1.0

Added:

- Event text may be 131,072 bytes long (was 16,384). A text over 16,384
  bytes is read at its start, its end and for what matters in between; the
  verdict then has the signal `text_shortened`.
- `actor.email` and `actor.reply_address`, for a space that is a mailbox.
- The signal `unsure_reading`: a deeper reading had a doubt it was not sure
  of; the event stays green unless `strictness` is `strict`.

## 2.0.0

Breaking, on purpose, once. This version removes and renames parts of
1.1.0 in place, in `/v1`. No key had been issued when it was made, so no
caller is broken. From this version on the promise holds: within `/v1`
nothing is removed or renamed, and every change is additive.

Removed:

* `GET /v1/spaces/{id}/settings`. Read `GET /v1/spaces/{id}` and take
  `resolved`.
* `DELETE /v1/events/{id}?space=`. The call is now
  `DELETE /v1/spaces/{space}/events/{id}`.
* The error code `spend_limit_reached`. The service never sent it: at the
  spending limit an event is judged by rules, with `degraded`.
* The schemas `PolicyList` and `StoredEvent` (now `ExportedEvent`).

Renamed:

* The error code `level_required` is `tier_required`. The text says
  "tier" for `rules`, `context` and `context_plus`, and "level" only for
  red, amber and green.
* `Verdict`: `case` is `case_id`, `created` is `created_at`.
* `Feedback`: `case` is `case_id`. With neither id the error text is
  "name a verdict_id or a case_id"; a case that is not there is
  `not_found` with the pointer `/case_id`.
* `ExportedEvent` (a line of an export): `actor` is `actor_id`, `case` is
  `case_id`.
* `WebhookEnvelope`: `created` is `timestamp`.
* The operation `listVerdicts` is `listLaterVerdicts`.

One page envelope:

* Every call that lists answers `{"data", "next_cursor", "has_more"}`
  (`Page`). `limit` is 1 to 500, default 100. `next_cursor` is `null` on
  the last page.
* `GET /v1/verdicts` answered `{verdicts, …}`; it now answers `data`. It
  is the one list that can be tailed: its `next_cursor` is never `null`.
  Its summary says what it holds: later verdicts only. New filters `space`
  and `event_id` (`event_id` needs `space`). Cursors look like `vc_1042`.
* `GET /v1/policies` answered `{policies}`; it is now a page of `Policy`
  and takes `cursor` and `limit`.
* `GET /v1/lists/{kind}` answered `{entries, next_cursor}`; it is now a
  page of `ListEntry`.

Changed calls:

* `PUT /v1/spaces/{id}` answers a `Space` (`{id, config, resolved,
  created_at}`); it answered the `SettingsView`, which is now `resolved`.
* `POST /v1/webhook/replay` needs a body with exactly one of `cursor` and
  `since`. The body could be left out before; neither or both is now
  `invalid_request`.
* `GET /v1/spaces/{id}/export` is ordered by event time, then id.

New calls:

* `GET /v1/key` (`getKey`): what the key in use is (`KeyView`).
* `GET /v1/verdicts/{id}` (`getVerdict`): one verdict, direct or later.
* `GET /v1/spaces/{space}/events/{id}/verdict` (`getEventVerdict`): an
  event's latest verdict, the final one if one exists.
* `DELETE /v1/spaces/{space}/events/{id}` (`deleteEvent`).
* `GET /v1/spaces` (`listSpaces`): a page of `SpaceSummary`.
* `GET /v1/spaces/{id}` (`getSpace`): a `Space`.
* `PATCH /v1/spaces/{id}` (`patchSpace`): a JSON Merge Patch of the
  configuration (`SpacePatch`), sent as `application/json`.
* `GET /v1/policies/{name}` (`getPolicy`).
* `POST /v1/lists/{kind}/entries` (`addListEntries`): add or change 1 to
  1000 entries, all or none.
* `POST /v1/lists/{kind}/entries/delete` (`removeListEntries`): remove 1
  to 1000 values; answers `{deleted}`.
* `GET /v1/webhook` (`getWebhook`): the webhook's state (`WebhookView`),
  never the secret.
* `POST /v1/webhook/test` (`testWebhook`): sends one `webhook.test`
  delivery now and answers with what came back (`WebhookTestResult`).

An `events` key may call `GET /v1/key`, `GET /v1/verdicts`,
`GET /v1/verdicts/{id}` and `GET /v1/spaces/{space}/events/{id}/verdict`
beside the three calls that send. The other calls need `manage`.

Bodies:

* `Verdict.supersedes`: on a later verdict of an event, the id of the
  `final: false` verdict its call answered with.
* `Degraded` lists the three values the API sends (`spend_limit`,
  `no_credit`, `reader_unavailable`) and names the three the SDKs set on a
  local verdict and the API never sends (`unreachable`,
  `allowance_exhausted`, `payment_required`).
* The webhook delivers two types. `verdict.created`
  (`VerdictCreatedEnvelope`): `data` is the verdict and `cursor` is its
  place in the feed. `webhook.test` (`WebhookTestEnvelope`): `data` is
  `{"url"}`, no `cursor`. Ignore a type you do not know.
* `Problem.resets_at`: on `allowance_exhausted`, when the allowance is
  whole again.
* New schemas: `Page`, `SpacePage`, `PolicyPage`, `KeyView`, `KeyLimits`,
  `KeyScope`, `Space`, `SpaceSummary`, `SpacePatch`, `ListEntries`,
  `ListValues`, `ListDeleted`, `WebhookView`, `WebhookFailure`,
  `WebhookTestResult`, `WebhookType`, `VerdictCreatedEnvelope`,
  `WebhookTestEnvelope`, `WebhookTestData`, `ExportedEvent`.

Errors (20 codes now):

* New: `event_in_progress` (409, `Retry-After: 1`): a repeat of an event
  whose first call is still running. It was 503 `unavailable`.
* New: `event_id_conflict` (409, pointer `/id`): the event id was used
  before in the space with a different body.
* New: `space_deleting` (409, `Retry-After` 1, or 5 when a delete could
  not finish): the space is being deleted. It was 503 `unavailable`.
* New: `space_deleted` (409): an event for a space deleted in the last 24
  hours. `PUT` or `PATCH` the space to open it again.
* A second batch while one of the account runs is 429 `rate_limited`
  with `Retry-After: 1`. It was 503.
* 503 `unavailable` is only about Targa's own state. `GET /v1/health`
  lists it.
* `Retry-After` comes on 429, on 503 and on the 409s
  `idempotency_in_progress`, `event_in_progress` and `space_deleting`.
  The 409 answers of the calls that name a space, of `POST /v1/events`
  and of batch items say so.

Behaviour the text now states:

* A repeat of an event returns the event's latest verdict, the final one
  once it exists. It returned the first verdict before.
* `Idempotency-Key` is honoured on `PUT`, `PATCH`, `DELETE` and
  `POST /v1/feedback`.
* `Targa-Ruleset` in a request is accepted only with the current value;
  any other is `invalid_request`. A previous ruleset cannot be pinned, and
  test keys run the same ruleset as live keys.
* After `DELETE /v1/spaces/{id}` events for the id get `space_deleted` for
  24 hours. The delete may hold its call for up to a minute.
* The webhook belongs to a project. Its address is `https://` on port 443
  or 8443, at a public address. The answer of `PUT /v1/webhook` is never
  saved for an `Idempotency-Key`, because it can carry the secret.
* A verdict's `id` is the project's own: the same space and event ids in
  another project give other verdict ids.

Examples: the renamed fields throughout, and new examples for a
`webhook.test` delivery, the webhook's state, a key, a space, a page of
spaces, a page of later verdicts and an `allowance_exhausted` problem with
`resets_at`.

Tools: `tools/breaking.py` is unchanged. Against 1.1.0 it lists 24
breaking changes, each of them named above: 2 removed paths, 2 removed
error codes, 18 removed response fields (the renames and the new
envelopes), the replay body that became required, and `case_id` in
`Feedback`. Against 2.0.0 itself it lists none. The service check reads
routes that span more than one line.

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
