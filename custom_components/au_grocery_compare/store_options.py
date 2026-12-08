"""Validation of the store options edited from the card (and the setup postcode)."""

from __future__ import annotations

import re
from math import isfinite

import voluptuous as vol

from .const import (
    CONF_ENABLED_STORES,
    CONF_POSTCODE,
    CONF_RANKING_MODE,
    CONF_STORE_DISCOUNTS,
    RANKING_MODES,
)
from .models import ALL_RETAILERS

_POSTCODE_RE = re.compile(r"[0-9]{4}")
_RETAILER = vol.In([str(retailer) for retailer in ALL_RETAILERS])


def is_valid_postcode(value: str) -> bool:
    """Return whether the value is a 4-digit Australian postcode."""
    return bool(_POSTCODE_RE.fullmatch(value.strip()))


def _postcode(value: str) -> str:
    if not is_valid_postcode(value):
        raise vol.Invalid("Enter a 4-digit Australian postcode")
    return value.strip()


def _finite(value: float) -> float:
    if not isfinite(value):
        raise vol.Invalid("Enter a finite number")
    return value


def _half_step(value: float) -> float:
    if value % 0.5:
        raise vol.Invalid("Use increments of 0.5")
    return value


def _whole(value: float) -> int:
    if value % 1:
        raise vol.Invalid("Enter a whole number")
    return int(value)


_PERCENT = vol.All(vol.Coerce(float), _finite, vol.Range(min=0, max=50), _half_step)
_AUD = vol.All(vol.Coerce(float), _finite, vol.Range(min=0))
_RESET_DAY = vol.All(vol.Coerce(float), _finite, vol.Range(min=1, max=28), _whole)

_DISCOUNT = vol.Schema(
    {
        vol.Optional("always_on_discount_pct"): _PERCENT,
        vol.Optional("monthly_discount_pct"): _PERCENT,
        vol.Optional("cap_aud"): _AUD,
        vol.Optional("min_basket_aud"): _AUD,
        vol.Optional("min_savings_aud"): _AUD,
        vol.Optional("reset_day"): _RESET_DAY,
    }
)

# Every field is optional: a save only changes what it names.
STORE_OPTIONS_FIELDS = {
    vol.Optional(CONF_POSTCODE): vol.All(str, _postcode),
    vol.Optional(CONF_ENABLED_STORES): vol.All([_RETAILER], vol.Length(min=1), vol.Unique()),
    vol.Optional(CONF_RANKING_MODE): vol.In(RANKING_MODES),
    vol.Optional(CONF_STORE_DISCOUNTS): {_RETAILER: _DISCOUNT},
}
