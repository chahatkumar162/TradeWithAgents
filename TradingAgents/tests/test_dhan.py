from unittest import mock

import pytest

from tradingagents.dataflows.vendors import dhan


@pytest.mark.unit
def test_check_connection_returns_warnings(monkeypatch):
    monkeypatch.setenv("DHAN_ACCESS_TOKEN", "test-token")
    response = mock.Mock(ok=True, status_code=200)
    response.json.return_value = {
        "dhanClientId": "123",
        "sctiveSegment": "EQUITY",
        "tokenValidity": "2026-12-31",
        "dataPlan": "active",
        "dataValidity": "2026-12-31",
    }
    monkeypatch.setattr(dhan.requests, "get", mock.Mock(return_value=response))

    status = dhan.check_connection()

    assert status.client_id == "123"
    assert status.warnings == (
        "The Derivative segment is not listed as active for this account.",
    )
