"""Offline tests for the Spaceship skill. No real credentials or network calls."""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from contextlib import redirect_stderr, redirect_stdout
from email.message import Message
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import spaceship as sp  # noqa: E402

ENV = {sp.ENV_KEY: "unit-test-key", sp.ENV_SECRET: "unit-test-secret"}
NAME = "school.example"
OTHER = "art.example"
CONTACT = "A" * 29
OP = "abc123"
REGISTER = ["register", NAME, "--registrant", CONTACT]


class Response(io.BytesIO):
    def __init__(self, value=None, status=200, **headers):
        super().__init__(json.dumps(value).encode())
        self.status = status
        self.headers = Message()
        for key, val in headers.items():
            self.headers[key] = val


def available(domain=NAME, result="available"):
    return {"domain": domain, "result": result}


def offer(price="0.81", regular="15.73", years=1):
    return {"period": {"value": years, "unit": "y"},
            "priceInDefaultCurrency": {
                "finalPrice": {"amount": price, "currency": "USD"},
                "regularPrice": {"amount": regular, "currency": "USD"}}}


def prices(domain=NAME, price="0.81", kind="standard"):
    return {"domain": domain, "priceClass": kind, "prices": {
        "register": [offer(price)], "renew": [offer("15.73")]}}


def failure(code):
    headers = Message()
    headers["Retry-After"] = "27"
    return urllib.error.HTTPError("https://example.test", code, "test", headers,
                                  io.BytesIO(ENV[sp.ENV_SECRET].encode()))


class SkillTests(unittest.TestCase):
    def setUp(self):
        env = mock.patch.dict(os.environ, ENV, clear=True)
        env.start()
        self.addCleanup(env.stop)
        transport = mock.patch("urllib.request.OpenerDirector.open")
        self.open = transport.start()
        self.addCleanup(transport.stop)

    def cli(self, args, *responses, code=0):
        self.open.reset_mock()
        self.open.side_effect = [Response(r) if isinstance(r, dict) else r for r in responses]
        output, error = io.StringIO(), io.StringIO()
        with redirect_stdout(output), redirect_stderr(error):
            actual = sp.main(args)
        self.err = error.getvalue()
        self.assertEqual(actual, code, self.err)
        for secret in (*ENV.values(), CONTACT):
            self.assertNotIn(secret, output.getvalue() + self.err)
        self.requests = [c.args[0] for c in self.open.call_args_list]
        self.assertEqual(len(self.requests), len(responses))
        return json.loads(output.getvalue()) if output.getvalue() else None

    def test_single_lookup_gets_availability_and_both_prices(self):
        result = self.cli(["search", "School.EXAMPLE.", NAME], available(), prices())[0]
        self.assertEqual(result["result"], "available")
        self.assertEqual(result["prices"]["register"][0],
                         {"price": "USD 0.81", "regularPrice": "USD 15.73", "period": "1y"})
        self.assertEqual(result["prices"]["renew"][0]["price"], "USD 15.73")
        for req, suffix in zip(self.requests, ("available", "pricing")):
            self.assertEqual(req.full_url, f"{sp.DEFAULT_BASE_URL}/domains/{NAME}/{suffix}")
            self.assertEqual(req.method, "GET")
            self.assertIsNone(req.data)
            self.assertEqual(req.get_header("X-api-key"), ENV[sp.ENV_KEY])
            self.assertEqual(req.get_header("X-api-secret"), ENV[sp.ENV_SECRET])

    def test_bulk_matches_reordered_domains_and_preserves_taken_result(self):
        result = self.cli(["search", NAME, OTHER], {"domains": [available(OTHER, "taken"), available()]},
                          {"domains": [prices(), prices(OTHER, "87.00", "premium")]})
        self.assertEqual([r["result"] for r in result], ["available", "taken"])
        self.assertEqual(result[1]["priceClass"], "premium")
        self.assertEqual(result[1]["prices"]["register"][0]["price"], "USD 87.00")
        for req, suffix in zip(self.requests, ("available", "pricing/query")):
            self.assertEqual(req.method, "POST")
            self.assertEqual(req.full_url, f"{sp.DEFAULT_BASE_URL}/domains/{suffix}")
            self.assertEqual(json.loads(req.data), {"domains": [NAME, OTHER]})

    def test_prices_do_not_imply_availability(self):
        result = self.cli(["pricing", NAME], prices(price="0.00"))[0]
        self.assertNotIn("result", result)
        self.assertEqual(result["prices"]["register"][0]["price"], "USD 0.00")

    def test_unsupported_and_unknown_terms(self):
        row = prices()
        row["prices"]["register"][0]["period"]["unit"] = "future"
        result = self.cli(["pricing", NAME, OTHER], {"domains": [
            row, {"domain": OTHER, "errorCode": "tldNotSupported"}]})
        self.assertNotIn("register", result[0]["prices"])
        self.assertEqual(result[1]["pricingError"], "tldNotSupported")

    def test_invalid_or_mismatched_results(self):
        for rows in ([], [prices(), prices()], [prices(OTHER)], [None]):
            self.cli(["pricing", NAME, OTHER], {"domains": rows}, code=1)
        self.cli(["pricing", NAME], prices(price="NaN"), code=1)
        self.cli(["pricing", NAME], prices(price=9.68), code=1)

    def test_invalid_input_never_reaches_network(self):
        for arg in ("https://bad.com", "a../example", "-bad.test.", "a_b.io", "tést.org",
                    "example.com/path", "example.com?x", "127.0.0.1", "abc", "a" * 64 + ".com"):
            self.cli(["search", "--", arg], code=2)
        self.cli(["pricing"] + [f"d{i}.example" for i in range(21)], code=2)

    @mock.patch("spaceship.time.sleep")
    def test_catalog_pagination_uses_numeric_sort_and_skips_missing_registration(self, sleep):
        def tld(key, value):
            return {"tld": key, "prices": prices(price=value)["prices"]}

        result = self.cli(["cheapest", "--limit", "2"],
                          {"items": [tld("aa", "12.00"), tld("bb", "2.00")], "total": 4},
                          {"items": [tld("cc", "0.91"), {"tld": "dd", "prices": {}}], "total": 4})
        self.assertEqual([item["tld"] for item in result["standardPrices"]], ["cc", "bb"])
        self.assertEqual(result["extensionsChecked"], 4)
        self.assertTrue(self.requests[1].full_url.endswith("/tlds/pricing?take=25&skip=2"))
        sleep.assert_called_once()

    def test_catalog_never_calls_an_incomplete_page_cheapest(self):
        self.cli(["cheapest"], {"items": [], "total": 2}, code=1)

    def test_read_only_account_summary(self):
        item = {"name": NAME, "contacts": {"registrant": CONTACT}, "lifecycleStatus": "registered",
                "privacyProtection": {"level": "high"}, "autoRenew": False}
        result = self.cli(["info", NAME], item)
        self.assertEqual(result["privacy"], "high")
        self.assertFalse(result["autoRenew"])
        self.assertNotIn("contacts", result)
        self.assertEqual(self.cli(["list"], {"items": [item], "total": 1})["items"], [result])
        self.cli(["info", OTHER], item, code=1)

    def test_safe_errors(self):
        for code, hint in ((401, "key"), (403, "domains:read"), (429, "27s")):
            self.cli(["search", NAME], failure(code), code=1)
            self.assertIn(hint, self.err)
        self.cli(["search", NAME], TimeoutError(ENV[sp.ENV_SECRET]), code=1)
        self.assertIsNone(sp.NoRedirect().redirect_request(None))

    def test_environment_precedence(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {}, clear=True):
            project = Path(tmp)
            (project / ".env").write_text("SPACESHIP_API_KEY=file-key\nexport SPACESHIP_API_SECRET='file-secret'\n"
                                          "SPACESHIP_API_BASE_URL=https://untrusted.example\n")
            with mock.patch.object(Path, "cwd", return_value=project / "sub"):
                os.environ[sp.ENV_KEY] = "shell-key"
                self.cli(["pricing", NAME], prices())
                req = self.requests[0]
                self.assertEqual(req.get_header("X-api-key"), "shell-key")
                self.assertEqual(req.get_header("X-api-secret"), "file-secret")
                self.assertTrue(req.full_url.startswith(sp.DEFAULT_BASE_URL))
                (project / ".env").write_text("")
                self.cli(["search", NAME], code=1)

    def test_credentials_with_newlines_rejected(self):
        os.environ[sp.ENV_SECRET] += "\nextra"
        self.cli(["search", NAME], code=1)

    def test_bad_endpoint_rejected(self):
        for endpoint in ("http://example.test", "https://u:pass@example.com", "https://example.com?query"):
            os.environ[sp.ENV_BASE_URL] = endpoint
            self.cli(["pricing", NAME], code=1)

    def preview(self, args=REGISTER, *extra):
        result = self.cli(args, available(), prices(), *extra, code=3)
        self.assertEqual(result["status"], "confirmation_required")
        self.assertTrue(all(r.method == "GET" for r in self.requests))
        self.assertFalse(result["plan"]["autoRenew"])
        self.assertEqual(result["plan"]["privacy"], "high")
        return result["quote"]

    def test_registration_needs_matching_quote_and_yes(self):
        quote = self.preview()
        for flags in (["--yes"], ["--quote", quote], ["--yes", "--quote", "different"]):
            self.preview(REGISTER + flags)

    def test_changes_invalidate_approval(self):
        flags = ["--yes", "--quote", self.preview()]
        for args, row in ((REGISTER, prices(price="1.00")), (REGISTER, prices(kind="premium")),
                          (REGISTER + ["--auto-renew"], prices()),
                          (REGISTER[:-1] + ["B" * 29], prices())):
            self.cli(args + flags, available(), row, code=3)
        self.cli(["register", OTHER, "--registrant", CONTACT] + flags, available(OTHER), prices(OTHER), code=3)
        os.environ[sp.ENV_KEY] = "changed-key"
        self.cli(REGISTER + flags, available(), prices(), code=3)

    def test_unavailable_or_unpriced_cannot_be_submitted(self):
        for state in ("taken", "unexpectedError", "tldNotSupported", "unknown"):
            self.cli(REGISTER + ["--yes"], available(result=state), prices(), code=1)
        self.cli(REGISTER + ["--years", "2"], available(), prices(), code=1)
        self.cli(REGISTER, available(), {"domain": NAME, "errorCode": "tldNotSupported"}, code=1)
        self.cli(REGISTER, available(), prices(kind="unknown"), code=1)
        self.cli(REGISTER[:-1] + ["invalid"], available(), prices(), code=2)

    def test_approved_registration_sends_one_order_using_saved_contacts(self):
        args = ["register", NAME, "--contacts-from", OTHER]
        source = {"name": OTHER, "contacts": {"registrant": CONTACT, "admin": "B" * 29, "attributes": ["x"]}}
        quote = self.preview(args, source)
        accepted = Response(status=202, **{"Spaceship-Async-OperationId": OP})
        result = self.cli(args + ["--yes", "--quote", quote], available(), prices(), source, accepted)
        self.assertEqual(result, {"status": "pending", "operationId": OP, "domain": NAME})
        self.assertEqual([r.method for r in self.requests], ["GET", "GET", "GET", "POST"])
        self.assertTrue(self.requests[2].full_url.endswith("/domains/" + OTHER))
        req = self.requests[3]
        self.assertEqual(req.full_url, sp.DEFAULT_BASE_URL + "/domains/" + NAME)
        self.assertEqual(json.loads(req.data), {
            "contacts": {"admin": "B" * 29, "registrant": CONTACT},
            "years": 1, "privacyProtection": {"level": "high", "userConsent": False}, "autoRenew": False})

    def test_invalid_or_changed_saved_contacts(self):
        args = ["register", NAME, "--contacts-from", OTHER]
        source = {"name": OTHER, "contacts": {"registrant": CONTACT}}
        quote = self.preview(args, source)
        source["contacts"]["registrant"] = "D" * 29
        self.cli(args + ["--yes", "--quote", quote], available(), prices(), source, code=3)
        self.cli(args, available(), prices(), {"name": NAME, "contacts": {}}, code=1)

    def test_uncertain_registration_never_retries(self):
        flags = ["--yes", "--quote", self.preview()]
        for last in (Response(status=202), failure(403), TimeoutError()):
            self.cli(REGISTER + flags, available(), prices(), last, code=1)
            self.assertIn("Never retry", self.err)

    def test_operation_outcomes(self):
        for state, exit_code in (("pending", 0), ("success", 0), ("failed", 1), ("unknown", 1)):
            self.cli(["status", OP], {"status": state}, code=exit_code)
            self.assertTrue(self.requests[0].full_url.endswith("/async-operations/" + OP))
        self.cli(["status", "../invalid"], code=2)

    def test_dns_preview_and_explicit_save(self):
        args = ["dns-save", NAME, "www", "CNAME", "site.example."]
        result = self.cli(args, code=3)
        self.assertEqual(result["record"]["cname"], "site.example")
        saved = self.cli(args + ["--yes"], Response(status=204))
        self.assertEqual(saved["status"], "saved")
        self.assertEqual(self.requests[0].method, "PUT")
        self.assertEqual(json.loads(self.requests[0].data), {"force": False, "items": [result["record"]]})
        self.cli(["dns-list", NAME], {"items": [], "total": 0})
        self.assertTrue(self.requests[0].full_url.endswith(f"/dns/records/{NAME}?take=100&skip=0"))

    def test_address_previews(self):
        for kind, address in (("A", "192.0.2.1"), ("AAAA", "2001:db8::1")):
            plan = self.cli(["dns-save", NAME, "@", kind, address], code=3)
            self.assertEqual(plan["record"]["address"], address)

    def test_invalid_dns(self):
        for host, kind, value in (("@", "CNAME", NAME), ("www", "A", "::1"),
                                  ("www", "AAAA", "192.0.2.1"), ("www." + NAME, "CNAME", OTHER)):
            self.cli(["dns-save", NAME, host, kind, value, "--yes"], code=2)
        self.cli(["dns-save", NAME, "@", "A", "192.0.2.1", "--ttl", "20", "--yes"], code=2)


if __name__ == "__main__":
    unittest.main()
