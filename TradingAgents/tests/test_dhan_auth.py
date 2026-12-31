"""Dhan token renewal and TOTP generation, and which token is used. No network, no real secrets."""

from __future__ import annotations

import base64
import json
import os
from datetime import UTC, datetime, timedelta

import pytest
import requests
from typer.testing import CliRunner

import cli.main as m
from tradingagents.dataflows.errors import VendorUnavailableError
from tradingagents.dataflows.vendors import dhan, dhan_auth, dhan_token
from tradingagents.dataflows.vendors.dhan import DhanNotConfiguredError
from tradingagents.dataflows.vendors.dhan_token import StoredToken

pytestmark = pytest.mark.unit

NOW = datetime(2026, 11, 9, 5, 0, tzinfo=UTC)
PIN, SECRET = "123456", "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"  # the RFC 6238 test secret, not an account's


def make_jwt(expires: datetime) -> str:
    def part(data):
        return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()

    return f"{part({'alg': 'HS512'})}.{part({'exp': int(expires.timestamp()), 'dhanClientId': '1000000001'})}.sig"


def hours(n):
    return NOW + timedelta(hours=n)


@pytest.fixture(autouse=True)
def client(monkeypatch):
    monkeypatch.setenv("DHAN_CLIENT_ID", "1000000001")
    monkeypatch.delenv("DHAN_ACCESS_TOKEN", raising=False)


def store(expires, token="stored-token", method="renew"):
    dhan_token.write_stored(StoredToken("1000000001", token, expires, method))


# --- TOTP -----------------------------------------------------------------

@pytest.mark.parametrize("at, eight", [
    (59, "94287082"), (1111111109, "07081804"), (1111111111, "14050471"),
    (1234567890, "89005924"), (2000000000, "69279037"), (20000000000, "65353130"),
])
def test_totp_matches_the_rfc_6238_vectors(at, eight):
    assert dhan_auth.totp_code(SECRET, at, digits=8) == eight
    assert dhan_auth.totp_code(SECRET, at) == eight[-6:]


def test_a_secret_may_be_written_with_spaces_dashes_and_lowercase():
    assert dhan_auth.totp_code("gezd gnbv-gy3t qojq gezd gnbv gy3t qojq", 59) == "287082"


def test_a_bad_secret_is_refused_without_repeating_it():
    with pytest.raises(DhanNotConfiguredError, match="not a valid base32") as caught:
        dhan_auth.totp_code("not*base32!", 59)
    assert "not*base32" not in str(caught.value)


# --- which token ----------------------------------------------------------

def test_a_jwt_expiry_is_read_and_anything_else_is_unknown():
    assert dhan_token.jwt_expiry(make_jwt(hours(3))) == hours(3)
    assert dhan_token.jwt_expiry("not-a-jwt") is None
    assert dhan_token.jwt_expiry("a." + base64.urlsafe_b64encode(b'{"x": 1}').decode() + ".c") is None


def test_the_stored_token_round_trips_and_is_kept_private():
    store(hours(5))

    assert dhan_token.read_stored() == StoredToken("1000000001", "stored-token", hours(5), "renew")
    assert [p for p in dhan_token.token_path().parent.iterdir() if p.name.endswith(".tmp")] == []
    if os.name != "nt":
        assert dhan_token.token_path().stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("content", ["not json", "[]", '{"client_id": "1"}',
                                     '{"client_id": "1", "access_token": "t", "expires_at": "2026-11-09T10:00:00"}'])
def test_a_damaged_or_zone_less_token_file_is_ignored(content):
    dhan_token.token_path().write_text(content, encoding="utf-8")

    assert dhan_token.read_stored() is None


def test_no_token_anywhere_is_none():
    assert dhan_token.current(NOW) is None


def test_a_pasted_token_is_used_and_an_expired_one_is_not(monkeypatch):
    monkeypatch.setenv("DHAN_ACCESS_TOKEN", make_jwt(hours(5)))
    found = dhan_token.current(NOW)
    assert (found.source, found.expires_at) == ("env", hours(5))

    monkeypatch.setenv("DHAN_ACCESS_TOKEN", make_jwt(hours(-1)))
    assert dhan_token.current(NOW) is None


def test_the_stored_token_is_used_while_it_lasts():
    store(hours(5))
    assert dhan_token.current(NOW).source == "file"

    store(hours(-1))
    assert dhan_token.current(NOW) is None


def test_the_token_that_expires_later_wins(monkeypatch):
    monkeypatch.setenv("DHAN_ACCESS_TOKEN", make_jwt(hours(5)))
    store(hours(20))
    assert dhan_token.current(NOW).source == "file"

    store(hours(2))
    assert dhan_token.current(NOW).source == "env"


def test_a_pasted_token_with_no_readable_expiry_is_trusted_over_the_file(monkeypatch):
    monkeypatch.setenv("DHAN_ACCESS_TOKEN", "pasted-opaque-token")
    store(hours(20))

    found = dhan_token.current(NOW)

    assert (found.source, found.access_token, found.expires_at) == ("env", "pasted-opaque-token", None)


def test_the_vendor_reads_the_freshest_token(monkeypatch):
    monkeypatch.setenv("DHAN_ACCESS_TOKEN", make_jwt(datetime.now(UTC) + timedelta(hours=2)))
    dhan_token.write_stored(StoredToken("1000000001", "fresh-token", datetime.now(UTC) + timedelta(hours=20), "renew"))

    assert dhan.get_access_token() == "fresh-token"


def test_without_any_token_the_vendor_says_how_to_get_one():
    with pytest.raises(DhanNotConfiguredError, match="DHAN_ACCESS_TOKEN") as caught:
        dhan.get_access_token()
    assert "dhan-token" in str(caught.value)


# --- generating and renewing ----------------------------------------------

class Reply:
    def __init__(self, status=200, body=None):
        self.status_code, self.body = status, body

    @property
    def ok(self):
        return self.status_code < 400

    def json(self):
        if self.body is None:
            raise ValueError("no json")
        return self.body


def token_reply(token, **extra):
    return Reply(200, {"dhanClientId": "1000000001", "accessToken": token, "expiryTime": "2026-11-10T10:30:00.000", **extra})


def test_generate_sends_the_pin_and_the_current_code_and_reads_the_expiry_from_the_token():
    sent = {}

    def post(url, params, timeout):
        sent.update(url=url, params=params)
        return token_reply(make_jwt(hours(24)))

    stored = dhan_auth.generate_token("1000000001", PIN, SECRET, now=datetime.fromtimestamp(59, UTC), post=post)

    assert sent == {"url": dhan_auth.GENERATE_URL,
                    "params": {"dhanClientId": "1000000001", "pin": PIN, "totp": "287082"}}
    assert (stored.client_id, stored.expires_at, stored.method) == ("1000000001", hours(24), "totp")


def test_the_expiry_time_is_read_as_india_time_when_the_token_has_no_exp_claim():
    stored = dhan_auth.generate_token("1000000001", PIN, SECRET, now=NOW, post=lambda *a, **k: token_reply("opaque"))

    assert stored.expires_at == datetime(2026, 11, 10, 5, 0, tzinfo=UTC)  # 10:30 IST


def test_with_no_expiry_at_all_the_token_is_assumed_to_last_23_hours():
    reply = Reply(200, {"accessToken": "opaque"})

    stored = dhan_auth.renew_token("1000000001", "old", now=NOW, get=lambda *a, **k: reply)

    assert stored.expires_at == NOW + timedelta(hours=23)


def test_renew_presents_the_active_token_in_the_headers():
    seen = {}

    def get(url, headers, timeout):
        seen.update(url=url, headers=headers)
        return token_reply(make_jwt(hours(24)))

    stored = dhan_auth.renew_token("1000000001", "old-token", now=NOW, get=get)

    assert seen == {"url": dhan_auth.RENEW_URL, "headers": {"access-token": "old-token", "dhanClientId": "1000000001"}}
    assert stored.method == "renew" and stored.expires_at == hours(24)


@pytest.mark.parametrize("reply, error, said", [
    (Reply(401, {"status": "error", "message": f"Invalid TOTP for pin {PIN}"}), DhanNotConfiguredError, "Invalid TOTP"),
    (Reply(400, None), DhanNotConfiguredError, "HTTP 400"),
    (Reply(200, {"status": "success"}), DhanNotConfiguredError, "did not return a token"),
    (Reply(429, None), VendorUnavailableError, "HTTP 429"),
    (Reply(503, None), VendorUnavailableError, "HTTP 503"),
])
def test_a_refusal_is_reported_without_the_pin(reply, error, said):
    with pytest.raises(error, match=said) as caught:
        dhan_auth.generate_token("1000000001", PIN, SECRET, now=NOW, post=lambda *a, **k: reply)

    assert PIN not in str(caught.value) and SECRET not in str(caught.value)


def test_a_connection_error_never_repeats_the_request_it_carries():
    def post(url, params, timeout):
        raise requests.ConnectionError(f"Max retries exceeded with url: /app/generateAccessToken?pin={PIN}&totp=287082")

    with pytest.raises(VendorUnavailableError, match="ConnectionError") as caught:
        dhan_auth.generate_token("1000000001", PIN, SECRET, now=datetime.fromtimestamp(59, UTC), post=post)

    assert PIN not in str(caught.value) and "287082" not in str(caught.value)


# --- keeping a token valid ------------------------------------------------

class Calls:
    def __init__(self, renewed=None, generated=None, renew_error=None):
        self.renewed, self.generated, self.renew_error, self.log = renewed, generated, renew_error, []

    def renew(self, client_id, token, **kw):
        self.log.append(("renew", token))
        if self.renew_error:
            raise self.renew_error
        return self.renewed

    def generate(self, client_id, pin, secret, **kw):
        self.log.append(("generate", pin, secret))
        return self.generated


def new_token(method):
    return StoredToken("1000000001", f"{method}-token", hours(30), method)


def test_a_token_with_enough_left_is_left_alone(monkeypatch):
    monkeypatch.setenv("DHAN_ACCESS_TOKEN", make_jwt(hours(20)))
    calls = Calls()

    status = dhan_auth.ensure_token(timedelta(hours=12), now=NOW, renew=calls.renew, generate=calls.generate)

    assert (status.action, status.source) == ("kept", "env") and calls.log == []


def test_a_token_whose_expiry_cannot_be_read_is_left_alone(monkeypatch):
    monkeypatch.setenv("DHAN_ACCESS_TOKEN", "opaque")
    calls = Calls()

    status = dhan_auth.ensure_token(timedelta(hours=12), now=NOW, renew=calls.renew, generate=calls.generate)

    assert (status.action, status.expires_at) == ("kept", None) and calls.log == []


def test_a_token_running_short_is_renewed_and_the_new_one_is_saved(monkeypatch):
    monkeypatch.setenv("DHAN_ACCESS_TOKEN", make_jwt(hours(3)))
    calls = Calls(renewed=new_token("renew"))

    status = dhan_auth.ensure_token(timedelta(hours=12), now=NOW, renew=calls.renew, generate=calls.generate)

    assert (status.action, status.source, status.expires_at) == ("renewed", "file", hours(30))
    assert calls.log == [("renew", make_jwt(hours(3)))]
    assert dhan_token.current(NOW).access_token == "renew-token"  # the file beats the older pasted token


def test_when_renewing_fails_a_new_token_is_generated_if_totp_is_set_up(monkeypatch):
    monkeypatch.setenv("DHAN_ACCESS_TOKEN", make_jwt(hours(3)))
    monkeypatch.setenv("DHAN_PIN", PIN)
    monkeypatch.setenv("DHAN_TOTP_SECRET", SECRET)
    calls = Calls(generated=new_token("totp"), renew_error=DhanNotConfiguredError("Dhan refused to renew the token"))

    status = dhan_auth.ensure_token(timedelta(hours=12), now=NOW, renew=calls.renew, generate=calls.generate)

    assert status.action == "generated" and [c[0] for c in calls.log] == ["renew", "generate"]
    assert calls.log[1][1:] == (PIN, SECRET)


def test_with_no_token_at_all_one_is_generated_without_trying_to_renew(monkeypatch):
    monkeypatch.setenv("DHAN_PIN", PIN)
    monkeypatch.setenv("DHAN_TOTP_SECRET", SECRET)
    calls = Calls(generated=new_token("totp"))

    status = dhan_auth.ensure_token(timedelta(hours=12), now=NOW, renew=calls.renew, generate=calls.generate)

    assert status.action == "generated" and [c[0] for c in calls.log] == ["generate"]


def test_without_totp_a_failed_renewal_is_reported_with_what_to_do(monkeypatch):
    monkeypatch.setenv("DHAN_ACCESS_TOKEN", make_jwt(hours(3)))
    calls = Calls(renew_error=VendorUnavailableError("Dhan could not renew the token right now: HTTP 503."))

    with pytest.raises(DhanNotConfiguredError) as caught:
        dhan_auth.ensure_token(timedelta(hours=12), now=NOW, renew=calls.renew, generate=calls.generate)

    text = str(caught.value)
    assert "HTTP 503" in text and "3.0 h left" in text and "DHAN_PIN" in text and "web.dhan.co" in text


def test_with_no_token_and_no_totp_there_is_nothing_to_do():
    calls = Calls()

    with pytest.raises(DhanNotConfiguredError, match="no valid token"):
        dhan_auth.ensure_token(timedelta(hours=12), now=NOW, renew=calls.renew, generate=calls.generate)

    assert calls.log == []


def test_a_refresh_needs_the_client_id(monkeypatch):
    monkeypatch.delenv("DHAN_CLIENT_ID")

    with pytest.raises(DhanNotConfiguredError, match="DHAN_CLIENT_ID"):
        dhan_auth.ensure_token(timedelta(hours=12), now=NOW)


# --- the commands ---------------------------------------------------------

def test_the_status_command_says_where_the_token_is_and_never_shows_it(monkeypatch):
    token = make_jwt(datetime.now(UTC) + timedelta(hours=5))
    monkeypatch.setenv("DHAN_ACCESS_TOKEN", token)

    result = CliRunner().invoke(m.app, ["dhan-token"])

    out = " ".join(result.output.split())
    assert result.exit_code == 0, result.output
    assert "DHAN_ACCESS_TOKEN" in out and "h left" in out
    assert token not in out and "renewing still works" in out


def test_the_status_command_without_a_token_exits_with_the_reason():
    result = CliRunner().invoke(m.app, ["dhan-token"])

    assert result.exit_code == 1 and "No usable Dhan token" in " ".join(result.output.split())


def test_the_refresh_command_reports_what_was_done(monkeypatch):
    monkeypatch.setattr(dhan_auth, "ensure_token", lambda min_remaining: dhan_auth.TokenStatus("renewed", "file", hours(24)))

    result = CliRunner().invoke(m.app, ["dhan-token-refresh", "--min-hours", "8"])

    assert result.exit_code == 0, result.output
    assert "Token renewed; in use from file, valid until 2026-11-10 10:30 IST" in result.output.replace("\n", " ")


def test_the_refresh_command_reports_a_failure(monkeypatch):
    def refuse(min_remaining):
        raise DhanNotConfiguredError("no valid token")

    monkeypatch.setattr(dhan_auth, "ensure_token", refuse)

    result = CliRunner().invoke(m.app, ["dhan-token-refresh"])

    assert result.exit_code == 1 and "no valid token" in result.output
