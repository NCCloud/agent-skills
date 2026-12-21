# Domain workflows

Resolve `scripts/spaceship.py` from the installed skill, keeping the
working directory in the project with the private credentials.

## Shortlist names for a new business

1. Turn the brief into a few memorable names with relevant extensions.
2. Run the exact names through the API. For a cost-sensitive request,
   compare extension prices before choosing the shortlist.

```bash
python3 scripts/spaceship.py cheapest --limit 5
python3 scripts/spaceship.py search example.com example.net example.org
python3 scripts/spaceship.py pricing example.com
```

3. Show available candidates with their first term and renewal prices.
   The catalog ranks standard registrations. An exact name may have
   different premium prices. Separate taken and inconclusive results.
   Stop here unless the user requests a purchase.

## Preview a single registration

Choose a saved contact source with the user. When authorized, inspect
`list` for existing domains and confirm that the selected source is
registered and active. Use the actual candidate and owned domain in place
of these placeholders.

```bash
python3 scripts/spaceship.py list --take 10
python3 scripts/spaceship.py register "$candidate" --contacts-from "$owned_domain" --years 1
```

Show the plan. Explain the estimated and regular cost, privacy and whether
renewal will be automatic. Add `--auto-renew` only if requested, including
in the preview. If the user approves that specific order, rerun with the
same settings plus `--yes --quote <reviewed-fingerprint>`. Exit 3 means no
order was sent. Review any changes with the user.

## Verify the outcome

```bash
python3 scripts/spaceship.py status "$operation_id"
python3 scripts/spaceship.py info "$candidate"
```

Allow time between status checks. Stop on success or failure. A domain
showing as taken in public search is insufficient proof of ownership.
Confirm the domain in the account and report the expiration date, privacy
and auto-renew settings. Check for any pending verification.

## Add a web record

Use a verified hosting target supplied by the user or hosting service.
Read all relevant pages of the zone. Confirm the authoritative DNS provider
before editing. Preview the intended host and value.

```bash
python3 scripts/spaceship.py dns-list example.org
python3 scripts/spaceship.py dns-save example.org www CNAME site.example.net
```

Only add `--yes` after approval. Re-read the record afterward. Changing
DNS and configuring the custom domain on the hosting platform are separate
steps. Use the Hyperlift skill for supported app operations.
