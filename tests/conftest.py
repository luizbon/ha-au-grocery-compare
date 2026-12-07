"""Shared test fixtures for AU Grocery Compare."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

FIXTURES_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Enable loading custom_components in all Home Assistant tests."""
    return


def load_fixture_json(filename: str) -> Any:
    """Load a JSON fixture from tests/fixtures/."""
    return json.loads((FIXTURES_DIR / filename).read_text(encoding="utf-8"))


def load_fixture_text(filename: str) -> str:
    """Load a text/HTML fixture from tests/fixtures/."""
    return (FIXTURES_DIR / filename).read_text(encoding="utf-8")
