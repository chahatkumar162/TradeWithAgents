"""Dhan connection check: token handling, entitlement reporting and the CLI command.

All HTTP is mocked, so these run without a network connection or a token.
"""

from __future__ import annotations

import pytest
import requests
from typer.testing import CliRunner

import cli.main as m
from tradingagents.dataflows.errors import VendorError, VendorNotConfiguredError, VendorUnavailableError
from tradingagents.dataflows.vendors import dhan

TOKEN = "eyJ-secret-token"

PROFILE = {
    "dhanClientId": "1100003626",
    "tokenValidity": "30/03/2027 15:37",
    "activeSegment": "Equity, Derivative, Currency, Commodity",
    "ddpi": "Active",
    "mtf": "Active",
    "dataPlan": "Active",
    "dataValidity": "2027-01-05 09:37:52.0",
}


class _Response:
    def __init__(self, status_code=200, body=PROFILE):
        self.status_code = status_code
        self._body = body

    @property
    def ok(self):
        return self.status_code < 400

    def json(self):
        if self._body is None:
            raise ValueError("not json")
        return self._body


@pytest.fixture
def token(monkeypatch):
    monkeypatch.setenv("DHAN_ACCESS_TOKEN", TOKEN)
    monkeypatch.delenv("DHAN_CLIENT_ID", raising=False)


@pytest.fixture
def respond(monkeypatch):
    sent = []

    def install(response=None, error=None):
        def fake_get(url, **kwargs):
            sent.append((url, kwargs))
            if error:
                raise error
            return response or _Response()

        monkeypatch.setattr(dhan.requests, "get", fake_get)
        return sent

    return install


@pytest.mark.unit
def test_missing_token_is_a_configuration_error(monkeypatch):
    monkeypatch.delenv("DHAN_ACCESS_TOKEN", raising=False)
    with pytest.raises(VendorNotConfiguredError, match="DHAN_ACCESS_TOKEN"):
        dhan.check_connection()


@pytest.mark.unit
def test_blank_token_counts_as_missing(monkeypatch):
    monkeypatch.setenv("DHAN_ACCESS_TOKEN", "   ")
    with pytest.raises(dhan.DhanNotConfiguredError):
        dhan.check_connection()


@pytest.mark.unit
def test_profile_is_read_with_the_token_in_a_header_only(token, respond):
    sent = respond()
    dhan.check_connection()
    (url, kwargs), = sent
    assert url == "https://api.dhan.co/v2/profile"
    assert kwargs["headers"]["access-token"] == TOKEN
    assert TOKEN not in url
    assert kwargs["timeout"] == dhan.REQUEST_TIMEOUT


@pytest.mark.unit
def test_active_account_is_reported(token, respond):
    respond()
    status = dhan.check_connection()
    assert status.client_id == "1100003626"
    assert status.active_segments == ("Equity", "Derivative", "Currency", "Commodity")
    assert status.data_api_active is True
    assert status.data_valid_until == "2027-01-05 09:37:52.0"
    assert status.token_valid_until == "30/03/2027 15:37"
    assert status.warnings == ()
    assert TOKEN not in repr(status)


@pytest.mark.unit
def test_inactive_data_plan_is_reported_not_raised(token, respond):
    respond(_Response(body={**PROFILE, "dataPlan": "Deactive"}))
    assert dhan.check_connection().data_api_active is False


@pytest.mark.unit
def test_missing_derivative_segment_warns(token, respond):
    respond(_Response(body={**PROFILE, "activeSegment": "Equity"}))
    assert any("Derivative" in w for w in dhan.check_connection().warnings)


@pytest.mark.unit
def test_letter_segment_codes_are_expanded_and_do_not_warn(token, respond):
    respond(_Response(body={**PROFILE, "activeSegment": "E,D,C,M"}))
    status = dhan.check_connection()
    assert status.active_segments == ("Equity", "Derivative", "Currency", "Commodity")
    assert status.warnings == ()


@pytest.mark.unit
def test_letter_codes_without_derivative_still_warn(token, respond):
    respond(_Response(body={**PROFILE, "activeSegment": "E,C"}))
    assert any("Derivative" in w for w in dhan.check_connection().warnings)


@pytest.mark.unit
def test_the_raw_data_plan_value_is_kept(token, respond):
    respond(_Response(body={**PROFILE, "dataPlan": "Expired"}))
    status = dhan.check_connection()
    assert status.data_plan == "Expired"
    assert status.data_api_active is False


@pytest.mark.unit
def test_client_id_mismatch_warns(token, respond, monkeypatch):
    monkeypatch.setenv("DHAN_CLIENT_ID", "9999999999")
    respond()
    assert any("DHAN_CLIENT_ID" in w for w in dhan.check_connection().warnings)


@pytest.mark.unit
@pytest.mark.parametrize("response", [
    _Response(401, {"errorType": "Invalid_Authentication", "errorCode": "DH-901",
                    "errorMessage": f"bad token {TOKEN}"}),
    _Response(403, None),
    _Response(400, {"errorCode": "DH-901", "errorMessage": "Client ID or user generated access token is invalid"}),
])
def test_rejected_token_is_a_configuration_error_without_the_token(token, respond, response):
    respond(response)
    with pytest.raises(dhan.DhanNotConfiguredError) as excinfo:
        dhan.check_connection()
    assert TOKEN not in str(excinfo.value)
    assert "expired" in str(excinfo.value)


@pytest.mark.unit
@pytest.mark.parametrize("response", [
    _Response(429, None),
    _Response(400, {"errorCode": "DH-904", "errorMessage": "Too many requests"}),
])
def test_throttling_is_unavailable(token, respond, response):
    respond(response)
    with pytest.raises(VendorUnavailableError, match="rate limiting"):
        dhan.check_connection()


@pytest.mark.unit
def test_server_error_is_unavailable(token, respond):
    respond(_Response(500, {"errorCode": "DH-908", "errorMessage": "Internal error"}))
    with pytest.raises(VendorUnavailableError, match="HTTP 500"):
        dhan.check_connection()


@pytest.mark.unit
def test_network_failure_is_unavailable_and_unchained(token, respond):
    respond(error=requests.ConnectionError(f"failed for {TOKEN}"))
    with pytest.raises(VendorUnavailableError) as excinfo:
        dhan.check_connection()
    assert TOKEN not in str(excinfo.value)
    assert excinfo.value.__cause__ is None
    assert excinfo.value.__suppress_context__


@pytest.mark.unit
@pytest.mark.parametrize("body", [None, [], {}, {"dhanClientId": ""}])
def test_unexpected_profile_is_unavailable(token, respond, body):
    respond(_Response(200, body))
    with pytest.raises(VendorUnavailableError, match="unexpected"):
        dhan.check_connection()


@pytest.fixture
def runner():
    return CliRunner()


@pytest.mark.unit
def test_cli_reports_an_active_account(runner, token, respond):
    respond()
    result = runner.invoke(m.app, ["dhan-check"])
    assert result.exit_code == 0, result.output
    assert "1100003626" in result.output
    assert "Derivative" in result.output
    assert "Data API active" in result.output
    assert TOKEN not in result.output


@pytest.mark.unit
def test_cli_exits_nonzero_when_the_data_plan_is_inactive(runner, token, respond):
    respond(_Response(body={**PROFILE, "dataPlan": "Deactive"}))
    result = runner.invoke(m.app, ["dhan-check"])
    assert result.exit_code == 1
    assert "not active" in result.output
    assert "Deactive" in result.output


@pytest.mark.unit
def test_cli_shows_a_vendor_error_without_a_traceback(runner, token, respond):
    respond(_Response(401, {"errorCode": "DH-901", "errorMessage": "invalid"}))
    result = runner.invoke(m.app, ["dhan-check"])
    assert result.exit_code == 1
    assert "invalid or expired" in result.output
    assert "Traceback" not in result.output
    assert TOKEN not in result.output


@pytest.mark.unit
def test_cli_does_not_run_an_analysis(runner, token, respond, monkeypatch):
    called = []
    monkeypatch.setattr(m, "run_analysis", lambda **kw: called.append(kw))
    respond()
    runner.invoke(m.app, ["dhan-check"])
    assert called == []


@pytest.mark.unit
def test_vendor_errors_share_the_base_type():
    assert issubclass(dhan.DhanNotConfiguredError, VendorError)
