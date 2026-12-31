"""The macro and cross-market commands refuse bad input before any database call (no database needed)."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

import cli.main as m

pytestmark = pytest.mark.unit

BAD_SERIES_CSV = "series,period,value,released_on\nbogus,2026-10-31,5.5,2026-11-12\n"


def _invoke(*args: str):
    return CliRunner().invoke(m.app, list(args))


def _flat(text: str) -> str:
    return " ".join(text.split())


def _write(tmp_path: Path, text: str) -> str:
    path = tmp_path / "macro.csv"
    path.write_text(text, encoding="utf-8")
    return str(path)


def test_the_macro_load_command_refuses_an_unknown_series(tmp_path):
    path = _write(tmp_path, BAD_SERIES_CSV)
    result = _invoke("macro-load", "--file", path, "--source", "official", "--reference", "Nov 2026")
    assert result.exit_code == 1
    assert "is not a known series" in _flat(result.output)


def test_the_macro_load_command_refuses_a_blank_source(tmp_path):
    path = _write(tmp_path, BAD_SERIES_CSV)
    result = _invoke("macro-load", "--file", path, "--source", "  ", "--reference", "Nov 2026")
    assert result.exit_code == 1
    assert "needs a source" in _flat(result.output)


def test_the_macro_show_command_refuses_an_as_of_without_a_utc_offset():
    result = _invoke("macro-show", "--as-of", "2026-11-20T09:00")
    assert result.exit_code == 1
    assert "must include a UTC offset" in _flat(result.output)


def test_the_cross_market_show_command_refuses_an_as_of_without_a_utc_offset():
    result = _invoke("cross-market-show", "--as-of", "2026-11-20T09:00")
    assert result.exit_code == 1
    assert "must include a UTC offset" in _flat(result.output)
