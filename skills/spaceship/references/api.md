# Spaceship public API

[Official API reference](https://docs.spaceship.dev/). The helper sends
`X-API-Key` and `X-API-Secret` over HTTPS to `https://spaceship.dev/api/v1`.
For local tests only, set `SPACESHIP_API_BASE_URL` in the shell with dummy
credentials. Plain HTTP is restricted to loopback.

| Skill command | Path relative to the API base | Permission |
|---|---|---|
| `search`, one name | GET `/domains/{domain}/available` plus pricing | `domains:read` |
| `search`, multiple | POST `/domains/available` plus pricing | `domains:read` |
| `pricing`, one name | GET `/domains/{domain}/pricing` | `domains:read` |
| `pricing`, multiple | POST `/domains/pricing/query` | `domains:read` |
| `cheapest` | GET `/tlds/pricing?take=25&skip=N` | `domains:read` |
| `list` | GET `/domains?take=N&skip=N` | `domains:read` |
| `info`, `--contacts-from` | GET `/domains/{domain}` | `domains:read` |
| Approved `register` | POST `/domains/{domain}` | `domains:billing` after `domains:read` checks |
| `status` | GET `/async-operations/{operationId}` | `asyncoperations:read` |
| `dns-list` | GET `/dns/records/{domain}?take=N&skip=N` | `dnsrecords:read` |
| Approved `dns-save` | PUT `/dns/records/{domain}` | `dnsrecords:write` |

## Availability and prices

Bulk lookups send `{"domains":["example.com","example.org"]}` as read-only
queries. The CLI normalizes case and trailing dots, removes duplicates and
matches responses by name. Use ASCII domain names, including explicit
punycode A-labels for internationalized names.

Read `result` independently from `priceClass` and `prices`. Unsupported
names can carry `pricingError`. The CLI preserves decimal strings and the
API's default currency. `price` maps to `priceInDefaultCurrency.finalPrice`
and `regularPrice` excludes promotions. The API includes applicable fees in
these figures. Promotion limits can affect the eventual charge. A missing
operation or price is unknown, never zero. Compare like periods only.

## Registration

The preview checks the exact term, currently available name and known
price class. The local fingerprint covers the API endpoint and key,
contacts, settings and estimate. On submit, the CLI repeats these reads
and checks the fingerprint before sending one request. It cannot reserve a
name or lock a price. No contact is created. `--contacts-from` copies only
registrant, admin, tech and billing roles present on the selected domain.

HTTP 202 with a `spaceship-async-operationid` header indicates acceptance.
Check the returned operation ID for `pending`, `success` or `failed`.

## DNS

The save payload includes `force: false` and one record in `items`. A and
AAAA use `address`. CNAME uses `cname`. The CLI supports TTLs from 60 to 3600
seconds and defaults to 300. HTTP 204 indicates the save was accepted.
It does not delete records, switch nameservers or attach a domain to an app.
