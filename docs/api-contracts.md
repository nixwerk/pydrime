# API contract inventory and request replay safety

PyDrime keeps a checked-in, provider-derived inventory of the Drime HTTP routes used by
its SDK. The inventory is the source for request replay classification and an audit
trail for provider contract coverage. It is not generated from the current OpenAPI
document at install or runtime.

## Contract records and provenance

The source inventory is
[`spec/drime-api-contract.json`](https://github.com/nixwerk/pydrime/blob/main/spec/drime-api-contract.json).
The packaged copy is
[`pydrime/data/drime-api-contract.json`](https://github.com/nixwerk/pydrime/blob/main/pydrime/data/drime-api-contract.json).
The source-checkout loader reads the former; installed distributions use the packaged
resource. Tests require the two checked-in records to remain byte-for-byte identical.

Each operation record identifies a stable operation ID, HTTP method and normalized path,
SDK methods, CLI paths, Drime OAuth scopes, local policy actions, replay classification,
official source URL, verification date, and verification status. `source_url` points to
Drime documentation or its published OpenAPI specification. `verified_at` records when
the source was audited. It is provenance, not a promise that the provider has not
changed since that date. `verification_status` is one of `verified`, `unverified`, or
`drift`.

The separate `coverage_candidates` list records audited provider features that may not
be implemented by the SDK. It classifies candidates as `supported`, `unsupported`,
`private`, or `unresolved`, and records relevant documentation, related SDK/CLI paths,
and an explanation. This makes gaps and uncertain access visible rather than implying
that every documented route is supported.

The inventory is loaded and validated by
[`pydrime/api_contract.py`](https://github.com/nixwerk/pydrime/blob/main/pydrime/api_contract.py).
Malformed, duplicate, non-canonical, or secret-bearing records fail validation. Contract
tests are offline:

```bash
pytest -q tests/test_api_contract_inventory.py
```

## Replay classifications

The `replay_safety` value is selected from the provider contract for a specific method
and path. PyDrime does not infer retry safety from the HTTP verb alone.

| Value         | Meaning                                                                                                                               |
| ------------- | ------------------------------------------------------------------------------------------------------------------------------------- |
| `safe`        | Repeating the operation is safe, so bounded automatic retries are permitted.                                                          |
| `idempotent`  | Repetition has the same documented effect, so bounded automatic retries are permitted.                                                |
| `conditional` | Reconciliation must establish whether the operation completed or whether replay is safe. Uncertain outcomes are not replayed blindly. |
| `unsafe`      | Automatic replay is not permitted after an ambiguous failure.                                                                         |

`ReplaySafetyRegistry` matches a request against the checked-in method/path records. A
route that is absent from the inventory defaults to `unsafe`. For conditional mutations,
a reconciliation callback must prove completion or safe absence before the request can
be retried. Missing, failed, or inconclusive reconciliation raises a sanitized
`DrimeAmbiguousMutationError`. Ambiguous unsafe mutations also surface as that error
instead of being silently repeated. See
[`pydrime/transport.py`](https://github.com/nixwerk/pydrime/blob/main/pydrime/transport.py)
and the request implementation in
[`pydrime/api.py`](https://github.com/nixwerk/pydrime/blob/main/pydrime/api.py).

Automatic retries are bounded by the client's configured retry limit. `Retry-After`
accepts delta-seconds and HTTP-date values and is capped at 300 seconds. A retry limit
or delay does not make an unsafe mutation safe to replay.

## Optional upstream drift report

The checker compares the checked-in method/path records with the current official
OpenAPI document. It is deliberately opt-in, requires network access, and does not write
or rewrite either inventory file. Run it from the project root:

```bash
python scripts/update_drime_contract.py --check-upstream
```

The script is
[`scripts/update_drime_contract.py`](https://github.com/nixwerk/pydrime/blob/main/scripts/update_drime_contract.py).
It fetches `https://docs.drime.cloud/openapi.yaml`, normalizes path parameter names, and
prints records absent from that document. A missing `verified` record is reported as
`DRIFT` and produces exit status 1. A missing unverified or drift record is reported as
`UNVERIFIED`; that report alone does not produce a failing exit status. A fetch or
decoding failure exits with status 2. A successful comparison exits with status 0.

The comparison is only a method/path drift signal. It does not validate request and
response schemas, OAuth behavior, replay semantics, or undocumented provider behavior.
Review official documentation and the SDK call sites before changing a record. When the
contract changes, update both checked-in inventory copies and run the offline contract
tests. Never use the report as permission to automatically rewrite records or replay a
request.
