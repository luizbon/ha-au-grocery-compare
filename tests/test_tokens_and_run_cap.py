"""Separate Apify / Custom REST tokens, entry migration, diagnostics and the shared run cap."""

from __future__ import annotations

import re
from typing import Any

from aioresponses import aioresponses
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.au_grocery_compare.const import (
    CONF_APIFY_ACTOR_ID,
    CONF_APIFY_TOKEN,
    CONF_BYO_ENABLED,
    CONF_BYO_TOKEN,
    CONF_BYO_URL,
    CONF_CLEAR_APIFY_TOKEN,
    CONF_CLEAR_BYO_TOKEN,
    CONF_DEALS_MONTHLY_RUN_CAP,
    CONF_ENABLED_STORES,
    CONF_EXTERNAL_PROVIDER_MODE,
    CONF_EXTERNAL_ROUTING,
    CONF_LIST_NAME,
    CONF_POSTCODE,
    CONF_THROTTLE_SECONDS,
    DOMAIN,
    EXTERNAL_MODE_APIFY,
    EXTERNAL_MODE_CUSTOM_REST,
    ROUTING_ALL_ENABLED,
)
from custom_components.au_grocery_compare.coordinator import GroceryCompareCoordinator
from custom_components.au_grocery_compare.diagnostics import async_get_config_entry_diagnostics
from custom_components.au_grocery_compare.models import RetailerId

APIFY_TOKEN = "apify-secret-aaa"
REST_TOKEN = "rest-secret-bbb"
REST_URL = "https://example.test/prices?key=url-secret-ccc"
APIFY_URL = re.compile(r"https://api\.apify\.com/v2/acts/.*/run-sync-get-dataset-items.*")
ROW = [{"retailer": "woolworths", "stockcode": "1", "name": "Milk 2L", "price": 3.0}]


async def _setup(hass: HomeAssistant, *, version: int = 2, **options: Any) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=version,
        title="AU Grocery List",
        data={
            CONF_LIST_NAME: "AU Grocery List",
            CONF_POSTCODE: "2000",
            CONF_ENABLED_STORES: options.pop("stores", ["woolworths"]),
        },
        options={CONF_THROTTLE_SECONDS: 0.0, **options},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _coordinator(hass: HomeAssistant, entry: MockConfigEntry) -> GroceryCompareCoordinator:
    return hass.data[DOMAIN][entry.entry_id]


def _apify_options(**extra: Any) -> dict[str, Any]:
    return {
        CONF_EXTERNAL_PROVIDER_MODE: EXTERNAL_MODE_APIFY,
        CONF_EXTERNAL_ROUTING: ROUTING_ALL_ENABLED,
        CONF_APIFY_ACTOR_ID: "serenido~au-supermarket-prices",
        CONF_APIFY_TOKEN: APIFY_TOKEN,
        CONF_BYO_TOKEN: REST_TOKEN,
        CONF_BYO_URL: REST_URL,
        **extra,
    }


# ---- tokens go only to their own service ---------------------------------------------------
async def test_each_provider_gets_only_its_own_token(hass: HomeAssistant) -> None:
    entry = await _setup(hass, stores=["woolworths", "amazon"], **_apify_options())
    c = _coordinator(hass, entry)
    assert c._build_external_provider(RetailerId.WOOLWORTHS)._token == APIFY_TOKEN
    assert c._build_amazon_provider()._token == APIFY_TOKEN

    assert await hass.config_entries.async_unload(entry.entry_id)
    hass.config_entries.async_update_entry(
        entry,
        options={**entry.options, CONF_EXTERNAL_PROVIDER_MODE: EXTERNAL_MODE_CUSTOM_REST},
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    c = _coordinator(hass, entry)
    rest = c._build_external_provider(RetailerId.WOOLWORTHS)
    assert rest._token == REST_TOKEN
    assert rest._endpoint_url == REST_URL
    # Amazon AU still goes to Apify, with the Apify token, never the Custom REST one.
    assert c._build_amazon_provider()._token == APIFY_TOKEN


async def test_custom_rest_without_its_own_token_sends_no_apify_token(
    hass: HomeAssistant,
) -> None:
    entry = await _setup(
        hass,
        **_apify_options(
            **{CONF_EXTERNAL_PROVIDER_MODE: EXTERNAL_MODE_CUSTOM_REST, CONF_BYO_TOKEN: ""}
        ),
    )
    provider = _coordinator(hass, entry)._build_external_provider(RetailerId.WOOLWORTHS)
    assert provider._token is None


async def test_amazon_without_apify_token_does_not_fall_back_to_the_rest_token(
    hass: HomeAssistant,
) -> None:
    entry = await _setup(
        hass,
        stores=["amazon"],
        **{
            CONF_EXTERNAL_PROVIDER_MODE: EXTERNAL_MODE_CUSTOM_REST,
            CONF_BYO_URL: REST_URL,
            CONF_BYO_TOKEN: REST_TOKEN,
        },
    )
    c = _coordinator(hass, entry)
    assert c._build_amazon_provider()._token == ""
    assert c.provider_health[RetailerId.AMAZON].status == "auth_error"


# ---- options flow ----------------------------------------------------------------------------
def _flow_input(**extra: Any) -> dict[str, Any]:
    return {
        "cache_ttl_hours": 12,
        "max_candidates": 5,
        "throttle_seconds": 1.5,
        "external_routing": ROUTING_ALL_ENABLED,
        "external_timeout_seconds": 35,
        CONF_APIFY_ACTOR_ID: "serenido~au-supermarket-prices",
        **extra,
    }


async def _submit(hass: HomeAssistant, entry: MockConfigEntry, **user_input: Any) -> dict:
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    return await hass.config_entries.options.async_configure(
        flow["flow_id"], user_input=_flow_input(**user_input)
    )


async def test_switching_services_never_copies_a_token_across(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=2,
        data={},
        options={
            CONF_EXTERNAL_PROVIDER_MODE: EXTERNAL_MODE_APIFY,
            CONF_APIFY_TOKEN: APIFY_TOKEN,
        },
    )
    entry.add_to_hass(hass)
    result = await _submit(
        hass,
        entry,
        external_provider_mode=EXTERNAL_MODE_CUSTOM_REST,
        byo_url="https://example.test/prices",
        byo_token="",
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_BYO_TOKEN] == ""  # the Apify token did not leak into it
    assert result["data"][CONF_APIFY_TOKEN] == APIFY_TOKEN  # and is kept for Apify / Amazon


async def test_blank_keeps_and_clear_flags_remove_each_saved_token(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=2,
        data={},
        options={
            CONF_EXTERNAL_PROVIDER_MODE: EXTERNAL_MODE_CUSTOM_REST,
            CONF_BYO_URL: "https://example.test/prices",
            CONF_APIFY_TOKEN: APIFY_TOKEN,
            CONF_BYO_TOKEN: REST_TOKEN,
        },
    )
    entry.add_to_hass(hass)
    kept = await _submit(
        hass,
        entry,
        external_provider_mode=EXTERNAL_MODE_CUSTOM_REST,
        byo_url="https://example.test/prices",
    )
    assert kept["data"][CONF_APIFY_TOKEN] == APIFY_TOKEN
    assert kept["data"][CONF_BYO_TOKEN] == REST_TOKEN

    cleared = await _submit(
        hass,
        entry,
        external_provider_mode=EXTERNAL_MODE_CUSTOM_REST,
        byo_url="https://example.test/prices",
        **{CONF_CLEAR_BYO_TOKEN: True},
    )
    assert cleared["data"][CONF_BYO_TOKEN] == ""
    assert cleared["data"][CONF_APIFY_TOKEN] == APIFY_TOKEN

    hass.config_entries.async_update_entry(
        entry, options={**entry.options, CONF_BYO_TOKEN: REST_TOKEN}
    )
    both = await _submit(
        hass,
        entry,
        external_provider_mode=EXTERNAL_MODE_CUSTOM_REST,
        byo_url="https://example.test/prices",
        **{CONF_CLEAR_APIFY_TOKEN: True},
    )
    assert both["data"][CONF_APIFY_TOKEN] == ""
    assert both["data"][CONF_BYO_TOKEN] == REST_TOKEN


async def test_apify_mode_cannot_be_saved_after_clearing_its_token(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=2,
        data={},
        options={CONF_EXTERNAL_PROVIDER_MODE: EXTERNAL_MODE_APIFY, CONF_APIFY_TOKEN: APIFY_TOKEN},
    )
    entry.add_to_hass(hass)
    result = await _submit(
        hass,
        entry,
        external_provider_mode=EXTERNAL_MODE_APIFY,
        **{CONF_CLEAR_APIFY_TOKEN: True},
    )
    assert result["errors"] == {CONF_APIFY_TOKEN: "missing_api_token"}


# ---- migration ---------------------------------------------------------------------------------
async def test_migration_moves_the_shared_token_to_the_selected_service(
    hass: HomeAssistant,
) -> None:
    apify = await _setup(
        hass,
        version=1,
        **{CONF_EXTERNAL_PROVIDER_MODE: EXTERNAL_MODE_APIFY, CONF_BYO_TOKEN: APIFY_TOKEN},
    )
    assert apify.version == 2
    assert apify.options[CONF_APIFY_TOKEN] == APIFY_TOKEN
    assert CONF_BYO_TOKEN not in apify.options

    rest = await _setup(
        hass,
        version=1,
        **{
            CONF_EXTERNAL_PROVIDER_MODE: EXTERNAL_MODE_CUSTOM_REST,
            CONF_BYO_URL: REST_URL,
            CONF_BYO_TOKEN: REST_TOKEN,
        },
    )
    assert rest.options[CONF_BYO_TOKEN] == REST_TOKEN
    assert CONF_APIFY_TOKEN not in rest.options

    legacy = await _setup(
        hass,
        version=1,
        **{CONF_BYO_ENABLED: True, CONF_BYO_URL: REST_URL, CONF_BYO_TOKEN: REST_TOKEN},
    )
    assert legacy.options[CONF_BYO_TOKEN] == REST_TOKEN
    assert CONF_APIFY_TOKEN not in legacy.options

    amazon_only = await _setup(hass, version=1, stores=["amazon"], **{CONF_BYO_TOKEN: APIFY_TOKEN})
    assert amazon_only.options[CONF_APIFY_TOKEN] == APIFY_TOKEN
    assert CONF_BYO_TOKEN not in amazon_only.options

    unused = await _setup(hass, version=1, **{CONF_BYO_TOKEN: "orphan"})
    assert CONF_BYO_TOKEN not in unused.options
    assert CONF_APIFY_TOKEN not in unused.options


# ---- diagnostics -----------------------------------------------------------------------------
async def test_diagnostics_redacts_both_tokens_and_the_endpoint_url(hass: HomeAssistant) -> None:
    entry = await _setup(hass, **_apify_options())
    diag = await async_get_config_entry_diagnostics(hass, entry)
    for key in (CONF_APIFY_TOKEN, CONF_BYO_TOKEN, CONF_BYO_URL):
        assert diag["entry_options"][key] == "**REDACTED**"
    text = str(diag)
    for secret in (APIFY_TOKEN, REST_TOKEN, "url-secret-ccc", "example.test"):
        assert secret not in text
    assert diag["entry_options"][CONF_EXTERNAL_PROVIDER_MODE] == EXTERNAL_MODE_APIFY


# ---- the monthly cap covers every billed run ----------------------------------------------
async def _with_item(hass: HomeAssistant, **options: Any) -> GroceryCompareCoordinator:
    entry = await _setup(hass, **_apify_options(**options))
    c = _coordinator(hass, entry)
    with aioresponses() as mocked:
        mocked.post(APIFY_URL, payload=ROW, repeat=True)
        await c.async_add_item("Milk 2L", trigger_lookup=False)
        await c.async_refresh_prices(force=True)
        await hass.async_block_till_done()
    return c


def _runs(mocked: aioresponses) -> int:
    return sum(len(calls) for calls in mocked.requests.values())


async def test_automatic_refresh_never_starts_an_apify_run(hass: HomeAssistant) -> None:
    c = await _with_item(hass)
    used = c.external_runs_used
    assert used >= 1  # the lookup when the item was added was counted
    with aioresponses() as mocked:
        mocked.post(APIFY_URL, payload=ROW, repeat=True)
        await c.async_refresh_prices(force=True, automatic=True)
        await c._async_update_data()
        assert _runs(mocked) == 0
    assert c.external_runs_used == used


async def test_manual_lookups_are_counted_and_stop_at_the_cap(hass: HomeAssistant) -> None:
    c = await _with_item(hass, **{CONF_DEALS_MONTHLY_RUN_CAP: 2})
    with aioresponses() as mocked:
        mocked.post(APIFY_URL, payload=ROW, repeat=True)
        for _ in range(4):
            await c.async_refresh_prices(force=True)
        assert _runs(mocked) == 1  # one run was already used by the first lookup
    assert c.external_runs_used == 2
    assert c.monitor.runs_used == 2  # one shared monthly counter
    assert c.provider_health[RetailerId.WOOLWORTHS].status == "quota_exceeded"
    # the last known prices are still served
    assert c.store.items[0].matches.get(RetailerId.WOOLWORTHS) is not None


async def test_cap_of_zero_pauses_live_apify_lookups(hass: HomeAssistant) -> None:
    entry = await _setup(hass, **_apify_options(**{CONF_DEALS_MONTHLY_RUN_CAP: 0}))
    c = _coordinator(hass, entry)
    with aioresponses() as mocked:
        mocked.post(APIFY_URL, payload=ROW, repeat=True)
        await c.async_add_item("Milk 2L", trigger_lookup=False)
        await c.async_refresh_prices(force=True)
        assert _runs(mocked) == 0
