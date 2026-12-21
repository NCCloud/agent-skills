#!/usr/bin/env python3
"""Spaceship domain search, pricing, registration and DNS. Python 3.10+, stdlib only."""
from __future__ import annotations

import argparse
import hashlib
import ipaddress
import json
import os
import re
import sys
import time
from decimal import Decimal
import urllib.error
import urllib.parse
import urllib.request
from http.client import HTTPException
from pathlib import Path
from typing import Any

DEFAULT_BASE_URL = "https://spaceship.dev/api/v1"
ENV_KEY = "SPACESHIP_API_KEY"
ENV_SECRET = "SPACESHIP_API_SECRET"
ENV_BASE_URL = "SPACESHIP_API_BASE_URL"
EXIT_OK, EXIT_ERROR, EXIT_USAGE, EXIT_CONFIRM = 0, 1, 2, 3
LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
CONTACT_ID = re.compile(r"[A-Za-z0-9]{27,32}")
OPERATION_ID = re.compile(r"[A-Za-z0-9]{1,36}")


class ApiError(Exception):
    """Only print locally generated messages, never raw HTTP payloads or URLs."""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def load_dotenv_credentials() -> dict[str, str]:
    """Take only the credential pair from the nearest .env. Never execute it."""
    cwd = Path.cwd()
    for directory in (cwd, *cwd.parents):
        path = directory / ".env"
        if not path.is_file():
            continue
        result = {}
        for line in path.read_text(encoding="utf-8").splitlines():
            name, sep, value = line.strip().removeprefix("export ").partition("=")
            if sep and name.strip() in (ENV_KEY, ENV_SECRET):
                result.setdefault(name.strip(), value.strip().strip("'\""))
        return result
    return {}


class Client:
    def __init__(self) -> None:
        env = {} if ENV_KEY in os.environ and ENV_SECRET in os.environ else load_dotenv_credentials()
        key = os.environ.get(ENV_KEY, env.get(ENV_KEY))
        secret = os.environ.get(ENV_SECRET, env.get(ENV_SECRET))
        if not key or not secret:
            raise ApiError(f"Set both {ENV_KEY} and {ENV_SECRET} in the shell or a private "
                           "project .env using Spaceship API Manager. Keep them out of chat.")
        if any(not value.isascii() or not value.isprintable() for value in (key, secret)):
            raise ApiError("Check credentials for invalid characters or line breaks.")
        self.base = (os.environ.get(ENV_BASE_URL) or DEFAULT_BASE_URL).rstrip("/")
        parts = urllib.parse.urlsplit(self.base)
        local = parts.hostname in ("localhost", "127.0.0.1", "::1")
        if (not parts.hostname or parts.username is not None or parts.query or parts.fragment
                or not (parts.scheme == "https" or (local and parts.scheme == "http"))):
            raise ApiError("Invalid API base URL. Use HTTPS or a local test endpoint.")
        if self.base != DEFAULT_BASE_URL:
            print("Using a custom API endpoint from the shell.", file=sys.stderr)
        self.headers = {"X-API-Key": key, "X-API-Secret": secret,
                        "User-Agent": "nccloud-agent-skills-spaceship/1.0", "Accept": "application/json"}
        self.opener = urllib.request.build_opener(NoRedirect())

    def request(self, method: str, path: str, scope: str, body=None, *, expected=200) -> dict:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=self.headers)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with self.opener.open(req, timeout=30) as resp:
                if resp.status != expected:
                    raise ApiError(f"Unexpected HTTP {resp.status}. Check the outcome before retrying.")
                if expected == 202:
                    operation = resp.headers.get("spaceship-async-operationid", "")
                    if not OPERATION_ID.fullmatch(operation):
                        raise ApiError("Registration accepted without a usable operation ID. "
                                       "Check the account. Do not resubmit.")
                    return {"status": "pending", "operationId": operation}
                if expected == 204:
                    return {"status": "saved"}
                payload = json.load(resp)
                if not isinstance(payload, dict):
                    raise ApiError("Expected a JSON object from Spaceship.")
                return payload
        except urllib.error.HTTPError as exc:
            after = exc.headers.get("Retry-After", "") if exc.headers else ""
            message = {
                401: "Check the API key and secret pair.",
                403: f"Check the {scope} permission and account access.",
                404: "Check the domain, supported extension or operation ID.",
                429: f"Retry after {after}s." if after.isdecimal() else "Rate limited. Wait before retrying.",
            }.get(exc.code, "Check the request and verify its outcome before retrying.")
            raise ApiError(f"Spaceship API HTTP {exc.code}. {message}") from None
        except (OSError, HTTPException, ValueError):
            raise ApiError("Network error or invalid response. Check the outcome before retrying.") from None


def domain_name(raw: str) -> str:
    """Require ASCII A-labels. Never silently map a purchase to a different IDN."""
    name = raw.lower().removesuffix(".")
    labels = name.split(".")
    if (not raw.isascii() or not 4 <= len(name) <= 253 or len(labels) < 2
            or labels[-1].isdigit() or not all(LABEL.fullmatch(s) for s in labels)):
        raise ValueError("Provide a full ASCII domain name (use punycode for IDNs), without a URL or path.")
    return name


def lookup(client: Client, names: list[str], kind: str) -> dict[str, dict]:
    """The bulk POSTs are queries. Match by domain even when the response is reordered."""
    if len(names) == 1:
        rows = [client.request("GET", f"/domains/{names[0]}/{kind}", "domains:read")]
    else:
        path = "/domains/available" if kind == "available" else "/domains/pricing/query"
        rows = client.request("POST", path, "domains:read", {"domains": names}).get("domains")
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise ApiError(f"Invalid {kind} response.")
    indexed = {}
    for row in rows:
        name = row.get("domain")
        if not isinstance(name, str) or name.lower() not in names or name.lower() in indexed:
            raise ApiError(f"Unexpected or duplicate domain in {kind} response.")
        indexed[name.lower()] = row
    if len(indexed) != len(names):
        raise ApiError(f"Incomplete {kind} response.")
    return indexed


def money(value: Any) -> str:
    if isinstance(value, dict):
        amount, currency = value.get("amount"), value.get("currency")
        if (isinstance(amount, str) and re.fullmatch(r"[0-9]+(?:\.[0-9]{1,4})?", amount)
                and isinstance(currency, str) and re.fullmatch(r"[A-Z]{3}", currency)):
            return f"{currency} {amount}"
    raise ApiError("Malformed price. No reliable quote is available.")


def pricing(row: dict) -> dict:
    if row.get("errorCode"):
        return {"pricingError": row["errorCode"]}
    if not isinstance(row.get("priceClass"), str):
        raise ApiError("Malformed domain pricing response.")
    return {"priceClass": row["priceClass"], "prices": operation_prices(row)}


def operation_prices(row: dict) -> dict:
    if not isinstance(row.get("prices"), dict):
        raise ApiError("Missing price list.")
    output = {}
    for operation in ("register", "renew", "transfer"):
        entries = row["prices"].get(operation, [])
        if not isinstance(entries, list):
            raise ApiError("Malformed price list.")
        periods = []
        for entry in entries:
            if not isinstance(entry, dict):
                raise ApiError("Malformed price entry.")
            period = entry.get("period")
            if not isinstance(period, dict) or period.get("unit") not in ("m", "y"):
                continue
            value = period.get("value")
            pair = entry.get("priceInDefaultCurrency")
            if type(value) is not int or value < 1 or not isinstance(pair, dict):
                raise ApiError("Malformed pricing period or currency.")
            price, regular = money(pair.get("finalPrice")), money(pair.get("regularPrice"))
            if price[:3] != regular[:3]:
                raise ApiError("Inconsistent currencies in pricing response.")
            periods.append({"period": f"{value}{period['unit']}", "price": price, "regularPrice": regular})
        if periods:
            output[operation] = periods
    return output


def search(client: Client, domains: list[str], *, prices_only=False) -> list[dict]:
    names = list(dict.fromkeys(domain_name(d) for d in domains))
    if not 1 <= len(names) <= 20:
        raise ValueError("Specify 1 to 20 distinct domains per lookup.")
    available = {} if prices_only else lookup(client, names, "available")
    prices = lookup(client, names, "pricing")
    results = []
    for name in names:
        item = {"domain": name}
        if not prices_only:
            result = available[name].get("result")
            if not isinstance(result, str) or not result:
                raise ApiError("Missing domain availability result.")
            item["result"] = result
        results.append({**item, **pricing(prices[name])})
    return results


def cheapest(client: Client, limit: int) -> dict:
    """Compare standard yearly rates, before checking specific names for premium pricing."""
    if not 1 <= limit <= 100:
        raise ValueError("Use --limit 1..100.")
    rows = []
    seen = set()
    currency = None
    while True:
        page = client.request("GET", f"/tlds/pricing?take=25&skip={len(seen)}", "domains:read")
        items, total = page.get("items"), page.get("total")
        if (not isinstance(items, list) or type(total) is not int or total < len(seen) + len(items)
                or (not items and len(seen) < total)):
            raise ApiError("Incomplete TLD pricing list.")
        for item in items:
            tld = item.get("tld") if isinstance(item, dict) else None
            if not isinstance(tld, str) or not tld or tld in seen:
                raise ApiError("Invalid or repeated extension in price list.")
            seen.add(tld)
            rates = operation_prices(item)
            yearly = {op: p for op, offers in rates.items() for p in offers if p["period"] == "1y"}
            if "register" in yearly:
                price = yearly["register"]["price"]
                currency = currency or price[:3]
                if price[:3] != currency:
                    raise ApiError("Cannot compare prices in different currencies.")
                rows.append({"tld": tld, "register": price, "regularPrice": yearly["register"]["regularPrice"],
                             "renew": yearly.get("renew", {}).get("price")})
        if len(seen) == total:
            break
        time.sleep(0.25)  # Pricing operations share a limit of 25 requests per 5 seconds.
    rows.sort(key=lambda r: (Decimal(r["register"][4:]), r["tld"]))
    return {"extensionsChecked": len(seen), "period": "1y", "standardPrices": rows[:limit]}


def domain_summary(info: dict) -> dict:
    """Show account state without dumping personal contact IDs or nameservers."""
    if not isinstance(info, dict) or not isinstance(info.get("name"), str):
        raise ApiError("Malformed domain info.")
    result = {k: info.get(k) for k in ("name", "lifecycleStatus", "verificationStatus",
                                       "expirationDate", "autoRenew")}
    privacy, suspensions = info.get("privacyProtection"), info.get("suspensions")
    result["privacy"] = privacy.get("level") if isinstance(privacy, dict) else None
    result["suspended"] = bool(suspensions) if isinstance(suspensions, list) else None
    return result




def registration_contacts(client: Client, args: argparse.Namespace) -> dict:
    if args.contacts_from:
        source = domain_name(args.contacts_from)
        info = client.request("GET", f"/domains/{source}", "domains:read")
        if info.get("name") != source or not isinstance(info.get("contacts"), dict):
            raise ApiError("Could not verify the contact source domain.")
        contacts = {k: v for k, v in info["contacts"].items()
                    if k in ("registrant", "admin", "tech", "billing") and v is not None}
    else:
        contacts = {"registrant": args.registrant}
    if "registrant" not in contacts or not all(
        isinstance(v, str) and CONTACT_ID.fullmatch(v) for v in contacts.values()
    ):
        raise ValueError("Provide valid saved contact IDs or choose an existing domain with contacts.")
    return contacts


def register(client: Client, args: argparse.Namespace) -> int:
    name = domain_name(args.domain)
    item = search(client, [name])[0]
    if item["result"] != "available":
        raise ApiError("Domain availability was not confirmed. Registration blocked.")
    quotes = [p for p in item.get("prices", {}).get("register", [])
              if p["period"] == f"{args.years}y"]
    if len(quotes) != 1 or item.get("priceClass") not in ("standard", "premium"):
        raise ApiError("No unambiguous registration price for the exact term. Registration blocked.")
    contacts = registration_contacts(client, args)
    body = {"years": args.years, "autoRenew": args.auto_renew,
            "privacyProtection": {"level": "high", "userConsent": False}, "contacts": contacts}
    plan = {"domain": name, "years": args.years, "estimatedPrice": quotes[0]["price"],
            "regularPrice": quotes[0]["regularPrice"], "priceClass": item["priceClass"],
            "renewal": item["prices"].get("renew", []),
            "privacy": "high", "autoRenew": args.auto_renew,
            "contactsFrom": args.contacts_from, "contactRoles": sorted(contacts)}
    # Local preview fingerprint. Spaceship does not offer a binding price lock.
    inputs = [client.base, client.headers["X-API-Key"], plan, body]
    quote = hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()[:20]
    if not args.yes or args.quote != quote:
        emit({"status": "confirmation_required", "plan": plan, "quote": quote})
        print("No registration sent. Review this estimate and confirm the exact order. "
              "The charge can vary. Approval requires --yes and the current --quote.", file=sys.stderr)
        return EXIT_CONFIRM
    try:
        pending = client.request("POST", f"/domains/{name}", "domains:billing", body, expected=202)
    except ApiError as exc:
        raise ApiError(f"{exc} Verify the order before any further action. Never retry automatically.") from None
    emit({"domain": name, **pending})
    return EXIT_OK


def dns_save(client: Client, args: argparse.Namespace) -> int:
    zone = domain_name(args.domain)
    name = args.name.lower()
    if name != "@" and (not name.isascii() or not all(LABEL.fullmatch(s) for s in name.split("."))
                        or name == zone or name.endswith("." + zone) or len(name + "." + zone) > 253):
        raise ValueError("Use @ or a relative DNS host name.")
    if not 60 <= args.ttl <= 3600:
        raise ValueError("TTL must be between 60 and 3600 seconds.")
    record = {"name": name, "type": args.type, "ttl": args.ttl}
    if args.type == "CNAME":
        if name == "@":
            raise ValueError("Use a non-apex host for CNAME.")
        record["cname"] = domain_name(args.value)
    else:
        address = ipaddress.ip_address(args.value)
        if "%" in args.value or address.version != (4 if args.type == "A" else 6):
            raise ValueError("IP address does not match the record type.")
        record["address"] = str(address)
    if not args.yes:
        emit({"status": "confirmation_required", "zone": zone, "record": record})
        print("No DNS update sent. Confirm this record with --yes.", file=sys.stderr)
        return EXIT_CONFIRM
    result = client.request("PUT", f"/dns/records/{zone}", "dnsrecords:write",
                            {"force": False, "items": [record]}, expected=204)
    emit({"zone": zone, "record": record, **result})
    return EXIT_OK


def emit(data: Any) -> None:
    print(json.dumps(data, indent=2))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (("search", "Check availability and prices"),
                            ("pricing", "Get prices regardless of availability")):
        cmd = commands.add_parser(name, help=help_text)
        cmd.add_argument("domains", nargs="+", metavar="DOMAIN")
    low = commands.add_parser("cheapest", help="Compare one-year rates across supported extensions")
    low.add_argument("--limit", type=int, default=5)
    info = commands.add_parser("info", help="Check domain status, expiration, privacy and renewal")
    info.add_argument("domain")
    owned = commands.add_parser("list", help="List a page of domains on this account")
    owned.add_argument("--take", type=int, default=10)
    owned.add_argument("--skip", type=int, default=0)
    reg = commands.add_parser("register", help="Preview or approve one paid registration", allow_abbrev=False)
    reg.add_argument("domain")
    source = reg.add_mutually_exclusive_group(required=True)
    source.add_argument("--registrant", help="Existing Spaceship registrant contact ID")
    source.add_argument("--contacts-from", metavar="DOMAIN", help="Reuse contact roles from an owned domain")
    reg.add_argument("--years", type=int, default=1, choices=range(1, 11))
    reg.add_argument("--auto-renew", action="store_true", help="Opt into automatic renewal")
    reg.add_argument("--quote", help="Fingerprint from the reviewed local preview")
    reg.add_argument("--yes", action="store_true", help="Approve the quoted purchase")
    status = commands.add_parser("status", help="Read one asynchronous operation")
    status.add_argument("operation_id")
    listing = commands.add_parser("dns-list", help="Read a page of DNS records")
    listing.add_argument("domain")
    listing.add_argument("--take", type=int, default=100)
    listing.add_argument("--skip", type=int, default=0)
    save = commands.add_parser("dns-save", help="Preview or save one web record", allow_abbrev=False)
    save.add_argument("domain")
    save.add_argument("name", help="Relative host, or @ for the zone apex")
    save.add_argument("type", choices=["A", "AAAA", "CNAME"])
    save.add_argument("value")
    save.add_argument("--ttl", type=int, default=300)
    save.add_argument("--yes", action="store_true", help="Approve this DNS change")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        client = Client()
        if args.command in ("search", "pricing"):
            emit(search(client, args.domains, prices_only=args.command == "pricing"))
        elif args.command == "cheapest":
            emit(cheapest(client, args.limit))
        elif args.command == "info":
            name = domain_name(args.domain)
            info = client.request("GET", f"/domains/{name}", "domains:read")
            if info.get("name") != name:
                raise ApiError("Domain name mismatch in account response.")
            emit(domain_summary(info))
        elif args.command == "list":
            if not 1 <= args.take <= 100 or not 0 <= args.skip <= 2147483647:
                raise ValueError("Use --take 1..100 and a nonnegative --skip.")
            page = client.request("GET", f"/domains?take={args.take}&skip={args.skip}", "domains:read")
            if not isinstance(page.get("items"), list):
                raise ApiError("Malformed account domain list.")
            emit({"items": [domain_summary(item) for item in page["items"]], "total": page.get("total")})
        elif args.command == "register":
            return register(client, args)
        elif args.command == "status":
            if not OPERATION_ID.fullmatch(args.operation_id):
                raise ValueError("Invalid asynchronous operation ID.")
            result = client.request("GET", f"/async-operations/{args.operation_id}", "asyncoperations:read")
            state = result.get("status")
            if state not in ("pending", "success", "failed"):
                raise ApiError("Unrecognized operation status.")
            emit({"operationId": args.operation_id, "status": state, "type": result.get("type")})
            if state == "failed":
                return EXIT_ERROR
        elif args.command == "dns-list":
            if not 1 <= args.take <= 500 or not 0 <= args.skip <= 2147483647:
                raise ValueError("Use --take 1..500 and a nonnegative --skip.")
            path = f"/dns/records/{domain_name(args.domain)}?take={args.take}&skip={args.skip}"
            emit(client.request("GET", path, "dnsrecords:read"))
        elif args.command == "dns-save":
            return dns_save(client, args)
        return EXIT_OK
    except ApiError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except (OSError, UnicodeError):
        print("error: check the private .env file and local environment", file=sys.stderr)
        return EXIT_ERROR
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except KeyboardInterrupt:
        print("Interrupted. Verify pending changes before retrying.", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
