"""Syntax and behavioral verification for the bundled Lovelace card JS."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

CARD_PATH = (
    Path(__file__).parent.parent
    / "custom_components"
    / "au_grocery_compare"
    / "frontend"
    / "au-grocery-compare-card.js"
)


def test_frontend_card_exists_and_valid_js_syntax() -> None:
    """Bundled ES module exists and passes Node.js syntax check."""
    assert CARD_PATH.exists(), f"Missing frontend card at {CARD_PATH}"
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js not installed in test environment")

    result = subprocess.run(
        [node, "--check", str(CARD_PATH)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, f"JS syntax error: {result.stderr}"


def test_frontend_card_exports_and_renders_all_views_in_node() -> None:
    """Verify card helper math, WebSocket subscription, and Shop/By Store/Compare rendering."""
    assert CARD_PATH.exists(), f"Missing frontend card at {CARD_PATH}"
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js not installed in test environment")

    harness = f"""
import assert from "node:assert/strict";

// Minimal DOM/CustomElement shim for headless Node behavioral verification
const defined = new Map();
globalThis.window = {{ customCards: [] }};
globalThis.customElements = {{
  define: (name, cls) => defined.set(name, cls),
  get: (name) => defined.get(name),
}};

class FakeShadowRoot {{
  constructor() {{ this.innerHTML = ""; }}
  querySelector() {{ return null; }}
  querySelectorAll(selector) {{
    if (selector !== "[data-voucher-action]") return [];
    this.voucherButtons = Array.from(this.innerHTML.matchAll(
      /data-voucher-action="([^"]+)"\\s+data-retailer="([^"]+)" data-next-value="([^"]+)"/g
    ), ([, voucherAction, retailer, nextValue]) => ({{
      dataset: {{ voucherAction, retailer, nextValue }},
      addEventListener(event, cb) {{ this[event] = cb; }},
    }}));
    return this.voucherButtons;
  }}
}}

class FakeHTMLElement {{
  constructor() {{ this._shadow = null; this.style = {{ setProperty() {{}} }}; }}
  attachShadow() {{ this._shadow = new FakeShadowRoot(); return this._shadow; }}
  get shadowRoot() {{ return this._shadow; }}
}}
globalThis.HTMLElement = FakeHTMLElement;

const mod = await import("file://{CARD_PATH.resolve().as_posix()}");

// 1. Custom element & card picker metadata registered
assert.ok(defined.has("au-grocery-compare-card"), "custom element must be registered");
assert.ok(
  globalThis.window.customCards.some((c) => c.type === "au-grocery-compare-card"),
  "window.customCards entry required"
);

// 2. Pure helper math checks
const sampleItems = [
  {{
    uid: "i1",
    name: "Full Cream Milk 2L",
    normalized_query: "full cream milk 2l",
    quantity: 2,
    bought: false,
    bought_store: null,
    selected_store: "aldi",
    manual_store_override: false,
    pinned: {{}},
    matches: {{
      woolworths: {{ retailer: "woolworths", product_id: "w1", name: "Woolworths Milk 2L", pack_size_text: "2L", price_aud: 3.10, was_price_aud: null, on_special: false, unit_price_aud: 1.55, unit_measure: "L", unit_price_display: "$1.55 / L", in_stock: true, source: "direct" }},
      coles: {{ retailer: "coles", product_id: "c1", name: "Coles Milk 2L", pack_size_text: "2L", price_aud: 3.50, was_price_aud: 7.00, on_special: true, unit_price_aud: 1.75, unit_measure: "L", unit_price_display: "$1.75 / L", in_stock: true, source: "direct" }},
      aldi: {{ retailer: "aldi", product_id: "a1", name: "Farmdale Milk 2L", pack_size_text: "2L", price_aud: 3.09, was_price_aud: null, on_special: false, unit_price_aud: 1.55, unit_measure: "L", unit_price_display: "$1.55 / L", in_stock: true, source: "direct" }},
    }},
    candidates: {{
      woolworths: [{{ retailer: "woolworths", product_id: "w1", name: "Woolworths Milk 2L", pack_size_text: "2L", price_aud: 3.10, unit_price_display: "$1.55 / L", in_stock: true }}],
      coles: [{{ retailer: "coles", product_id: "c1", name: "Coles Milk 2L", pack_size_text: "2L", price_aud: 3.50, was_price_aud: 7.00, on_special: true, unit_price_display: "$1.75 / L", in_stock: true }}],
      aldi: [{{ retailer: "aldi", product_id: "a1", name: "Farmdale Milk 2L", pack_size_text: "2L", price_aud: 3.09, unit_price_display: "$1.55 / L", in_stock: true }}],
    }},
  }},
  {{
    uid: "i2",
    name: "Eggs 12pk",
    normalized_query: "eggs 12pk",
    quantity: 1,
    bought: true,
    bought_store: "woolworths",
    selected_store: "woolworths",
    manual_store_override: false,
    pinned: {{ woolworths: "w2" }},
    matches: {{
      woolworths: {{ retailer: "woolworths", product_id: "w2", name: "Free Range Eggs 12pk", pack_size_text: "12pk", price_aud: 6.00, on_special: false, unit_price_aud: 0.50, unit_measure: "ea", unit_price_display: "$0.50 / ea", in_stock: true, source: "direct" }},
    }},
    candidates: {{}},
  }},
];

const progressAll = mod.computeShopProgress(sampleItems, "all");
assert.equal(progressAll.boughtCount, 1);
assert.equal(progressAll.totalCount, 2);
assert.equal(progressAll.inTrolleyAud, 6.00);
assert.equal(progressAll.leftAud, 6.18);

const delta = mod.computeRunnerUpDelta(sampleItems[0], "aldi", ["woolworths", "coles", "aldi"]);
assert.ok(delta !== null && Math.abs(delta.diffAud - 0.02) < 0.001 && delta.runnerUp === "woolworths");

assert.equal(mod.getSpecialLabel(sampleItems[0].matches.coles), "HALF PRICE");

// 3. Instantiate card, render all 3 views + Swap & Pin sheet
const CardClass = defined.get("au-grocery-compare-card");
const card = new CardClass();
card.setConfig({{ title: "AU Grocery Compare" }});
const sentCommands = [];
const mockHass = {{
  connection: {{
    subscribeMessage: async (cb, msg) => {{
      sentCommands.push(msg);
      cb({{
        entry_id: "e1",
        list_name: "AU Grocery List",
        postcode: "2000",
        enabled_stores: ["woolworths", "coles", "aldi"],
        ranking_mode: "unit_price",
        byo_enabled: false,
        overall_provider_status: "ok",
        provider_health: {{
          woolworths: {{ retailer: "woolworths", status: "ok", source: "direct" }},
          coles: {{ retailer: "coles", status: "ok", source: "direct" }},
          aldi: {{ retailer: "aldi", status: "ok", source: "direct" }},
        }},
        items: sampleItems,
        summary: {{
          split_total_aud: 6.18,
          store_totals_aud: {{ woolworths: 6.20, coles: 7.00, aldi: 6.18 }},
          store_matched_counts: {{ woolworths: 1, coles: 1, aldi: 1 }},
          total_active_items: 1,
          unmatched_count: 0,
          best_single_store: "aldi",
          best_single_store_complete: true,
          potential_savings_aud: 0.82,
          by_store_buckets: {{}},
        }},
      }});
      return () => {{}};
    }},
    sendMessagePromise: async (msg) => {{
      sentCommands.push(msg);
      return {{}};
    }},
  }},
}};

card.hass = mockHass;
await new Promise((r) => setTimeout(r, 10));

// Shop view renders progress counter & Clear bought button
assert.ok(card.shadowRoot.innerHTML.includes("1 / 2 in basket"));
assert.ok(card.shadowRoot.innerHTML.includes("$6.00 in trolley"));
assert.ok(card.shadowRoot.innerHTML.includes("$6.18 left"));
assert.ok(card.shadowRoot.innerHTML.includes("Clear bought"));

// By Store view
card._activeTab = "by_store";
card._render();
assert.ok(card.shadowRoot.innerHTML.includes("ALDI"));
assert.ok(card.shadowRoot.innerHTML.includes("vs Woolworths"));

// Compare view + Swap & Pin sheet
card._activeTab = "compare";
card._swapSheet = {{ uid: "i1", retailer: "coles" }};
card._render();
assert.ok(card.shadowRoot.innerHTML.includes("HALF PRICE"));
assert.ok(card.shadowRoot.innerHTML.includes("Use this trip"));
assert.ok(card.shadowRoot.innerHTML.includes("Pin for future lists"));

// 4. Zero-match UI polish: show em-dash instead of $0.00 and suppress "Best price matched" & winner badges
card._swapSheet = null;
card._healthOpen = true;
card._state = {{
  entry_id: "e1",
  list_name: "AU Grocery List",
  postcode: "2000",
  enabled_stores: ["woolworths", "coles", "aldi"],
  ranking_mode: "unit_price",
  byo_enabled: false,
  overall_provider_status: "degraded",
  provider_health: {{
    woolworths: {{ retailer: "woolworths", status: "blocked", source: "direct", pricing_scope: "postcode", last_error: "HTTP 403 Forbidden" }},
    coles: {{ retailer: "coles", status: "blocked", source: "direct", pricing_scope: "national", last_error: "HTTP 403 Forbidden" }},
    aldi: {{ retailer: "aldi", status: "ok", source: "direct", pricing_scope: "national" }},
  }},
  items: [
    {{
      uid: "u1",
      name: "Unmatched Item",
      normalized_query: "unmatched item",
      quantity: 1,
      bought: false,
      bought_store: null,
      selected_store: null,
      manual_store_override: false,
      pinned: {{}},
      matches: {{}},
      candidates: {{}},
    }},
  ],
  summary: {{
    split_total_aud: null,
    store_totals_aud: {{ woolworths: null, coles: null, aldi: null }},
    store_matched_counts: {{ woolworths: 0, coles: 0, aldi: 0 }},
    total_active_items: 1,
    unmatched_count: 1,
    best_single_store: null,
    best_single_store_complete: false,
    potential_savings_aud: null,
    by_store_buckets: {{}},
  }},
}};
card._activeTab = "compare";
card._render();
const zeroHtml = card.shadowRoot.innerHTML;
assert.ok(zeroHtml.includes("No prices matched"), "must show No prices matched on zero matches");
assert.ok(!zeroHtml.includes("Best price matched"), "must suppress Best price matched on zero matches");
assert.ok(!zeroHtml.includes('class="win-badge"'), "must suppress winner badge on zero matches");
assert.ok(zeroHtml.includes('<div class="hero-price">—</div>'), "split hero must display em-dash");
assert.ok(zeroHtml.includes('<div class="tile-price">—</div>'), "store tile must display em-dash");
assert.ok(!zeroHtml.includes('<div class="hero-price">$0.00</div>'), "split hero must not display $0.00");
assert.ok(!zeroHtml.includes('<div class="tile-price">$0.00</div>'), "store tile must not display $0.00");
assert.ok(zeroHtml.includes("national"), "provider health must surface national pricing scope");

// Shop view on zero matches must show em-dash left rather than $0.00 left
card._activeTab = "shop";
card._render();
assert.ok(card.shadowRoot.innerHTML.includes("— left"), "shop progress must display em-dash left when remaining items are unmatched");

// 5. Apify provider health badge & version check
assert.equal(mod.CARD_VERSION, "0.5.2", "CARD_VERSION must be bumped to 0.5.2");
card._state.provider_health.woolworths = {{
  retailer: "woolworths",
  status: "ok",
  source: "apify",
  pricing_scope: "postcode",
}};
card._healthOpen = true;
card._render();
const apifyHtml = card.shadowRoot.innerHTML;
assert.ok(apifyHtml.includes(">apify<"), "provider health popover must display apify source chip");
assert.ok(apifyHtml.includes("status-ok"), "apify ok status pill rendered");

// 6. Voucher state drives Shop prices, Compare prices, and one-tap controls.
const offer = {{
  discount_pct: 10, estimated_savings_aud: 18.40, min_basket_aud: 150,
  beats_split_by_aud: 4.20, matched_items: 1, recommended: true,
  applied_for_trip: false, used_this_period: false, resets_on: "2027-02-01",
}};
const coles = sampleItems[0].matches.coles;
Object.assign(coles, {{
  price_aud: 100, effective_price_aud: 95, effective_unit_price_aud: 47.5,
  applied_discount_pct: 5,
}});
sampleItems[0].selected_store = "coles";
card._state.items = sampleItems;
card._state.summary = {{
  split_total_aud: 190, total_active_items: 1, unmatched_count: 0,
  store_totals_aud: {{ coles: 190 }}, store_matched_counts: {{ coles: 1 }},
  recommended_retailer: "coles", monthly_opportunities: {{ coles: offer }},
}};
card._healthOpen = false;
card._render();
let html = card.shadowRoot.innerHTML;
assert.ok(html.indexOf('class="summary-strip"') < html.indexOf('class="voucher-banner"'));
assert.ok(html.includes("Big-list opportunity"));
assert.ok(html.includes("save $18.40"));
assert.ok(html.includes("$4.20 cheaper than splitting"));
assert.ok(html.includes("$190.00 left"));
assert.ok(html.includes("\N{MINUS SIGN}5%"));
assert.ok(html.includes('title="Shelf price">$200.00'));
const press = (action) => card.shadowRoot.voucherButtons.find((b) => b.dataset.voucherAction === action).click();
await press("apply");
assert.deepEqual(sentCommands.at(-1), {{
  type: "au_grocery_compare/set_monthly_discount_trip", retailer: "coles", apply: true,
}});

offer.applied_for_trip = true;
card._state.summary.trip_discount_rates = {{ coles: 0.10 }};
card._state.summary.single_store_discount_rates = {{ coles: 0.10 }};
card._state.summary.split_total_aud = 175.2;
card._state.summary.store_totals_aud.coles = 171;
card._state.summary.best_single_store = "coles";
card._state.summary.best_single_store_complete = true;
card._render();
html = card.shadowRoot.innerHTML;
assert.ok(html.includes("$171.00 left"));
assert.ok(html.includes("\N{MINUS SIGN}14.5%"));
assert.ok(html.includes('aria-pressed="true"'));
assert.ok(html.includes("Save $4.20 all at Coles"));
await press("apply");
assert.deepEqual(sentCommands.at(-1), {{
  type: "au_grocery_compare/set_monthly_discount_trip", retailer: "coles", apply: false,
}});
card._activeTab = "compare";
card._render();
html = card.shadowRoot.innerHTML;
assert.ok(html.includes("$85.50"));
assert.ok(html.includes("$42.75 / L"));
assert.ok(html.includes('title="Shelf price">$100.00'));
assert.ok(html.includes('<div class="tile-price">$171.00</div>'));
await press("used");
assert.deepEqual(sentCommands.at(-1), {{
  type: "au_grocery_compare/mark_monthly_discount_used", retailer: "coles", used: true,
}});

offer.applied_for_trip = false;
offer.used_this_period = true;
offer.recommended = false;
card._state.summary.recommended_retailer = null;
card._healthOpen = true;
card._render();
assert.ok(!card.shadowRoot.innerHTML.includes('class="voucher-banner"'));
assert.ok(card.shadowRoot.innerHTML.includes("Undo used"));
assert.ok(card.shadowRoot.innerHTML.includes("Resets 2027-02-01"));
await press("used");
assert.deepEqual(sentCommands.at(-1), {{
  type: "au_grocery_compare/mark_monthly_discount_used", retailer: "coles", used: false,
}});
offer.used_this_period = false;
offer.below_threshold = true;
card._healthOpen = false;
card._render();
html = card.shadowRoot.innerHTML;
assert.ok(html.includes('class="voucher-hint"'));
assert.ok(html.includes("Save Coles 10% monthly voucher"));
assert.ok(html.includes("for a $150+ shop"));
assert.ok(!html.includes("Mark used"));

console.log("FRONTEND_TESTS_OK");
"""

    result = subprocess.run(
        [node, "--input-type=module", "-e", harness],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, (
        f"Frontend harness failed:\nSTDOUT: {result.stdout}\nSTDERR: {result.stderr}"
    )
    assert "FRONTEND_TESTS_OK" in result.stdout


HARNESS = Path(__file__).parent / "card_harness.mjs"


def _run_card_scenario(scenario: str) -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js not installed in test environment")
    script = (
        f'import {{ assert, basePayload, mountCard, sleep }} from "{HARNESS.resolve().as_uri()}";\n'
        f'const CARD = "{CARD_PATH.resolve().as_posix()}";\n{scenario}\nprocess.exit(0);\n'
    )
    result = subprocess.run(
        [node, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert result.returncode == 0, f"STDOUT: {result.stdout}\nSTDERR: {result.stderr}"


def test_store_options_sheet_edits_and_saves_every_setting() -> None:
    """The gear opens a sheet whose values are sent through update_store_options."""
    _run_card_scenario("""
let reply = () => ({ ...basePayload(), postcode: "3000" });
const ui = await mountCard(CARD, { send: (msg) => reply(msg) });
assert.ok(ui.$("#btn-store-options"), "gear button in header");
assert.ok(!ui.html().includes("options-backdrop"), "main card stays uncluttered");

ui.$("#btn-store-options").fire("click");
assert.ok(ui.$("#options-backdrop"));
assert.equal(ui.$("#opt-postcode").value, "2000");
assert.equal(ui.$$("[data-opt-enabled]").length, 4);
assert.equal(ui.$$("[data-opt-field]").length, 24);
assert.ok(!/token|apify|byo_/i.test(ui.card.shadowRoot.innerHTML.split('id="options-backdrop"')[1]
  .replace(/<p class="opt-note">.*?<\\/p>/s, "")), "no provider or secret inputs");

const edit = (element, value, event = "input") => { element.value = value; element.fire(event); };
const field = (store, name) => ui.$$("[data-opt-field]").find(
  (el) => el.dataset.optStore === store && el.dataset.optField === name);
edit(ui.$("#opt-postcode"), "3000");
edit(ui.$("#opt-ranking"), "pack_price", "change");
const woolies = ui.$$("[data-opt-enabled]").find((el) => el.dataset.optEnabled === "woolworths");
woolies.checked = false;
woolies.fire("change");
edit(field("coles", "always_on_discount_pct"), "4.5");
edit(field("aldi", "reset_day"), "15");

// A background price push must not wipe what is being typed.
const before = ui.card.shadowRoot.innerHTML;
ui.push({ ...basePayload(), postcode: "9999" });
assert.equal(ui.card.shadowRoot.innerHTML, before);

await ui.card._saveStoreOptions();
const msg = ui.sent.at(-1);
assert.equal(msg.type, "au_grocery_compare/update_store_options");
assert.equal(msg.postcode, "3000");
assert.equal(msg.ranking_mode, "pack_price");
assert.deepEqual(msg.enabled_stores, ["coles", "aldi"]);
assert.equal(msg.store_discounts.coles.always_on_discount_pct, 4.5);
assert.equal(msg.store_discounts.aldi.reset_day, 15);
assert.equal(msg.store_discounts.woolworths.cap_aud, 50);
assert.ok(!ui.html().includes("options-backdrop"), "sheet closes after saving");
assert.equal(ui.card._state.postcode, "3000", "saved state is shown at once");
""")


def test_store_options_sheet_reports_bad_input_and_server_errors() -> None:
    """Invalid values never close the sheet or silently become zero."""
    _run_card_scenario("""
const ui = await mountCard(CARD, { send: () => { throw new Error("value must be at most 50"); } });
ui.$("#btn-store-options").fire("click");
const set = (element, value) => { element.value = value; element.fire("input"); };

set(ui.$("#opt-postcode"), "20");
await ui.card._saveStoreOptions();
assert.equal(ui.sent.length, 0);
assert.ok(ui.html().includes("4-digit"));

set(ui.$("#opt-postcode"), "2000");
set(ui.$$("[data-opt-field]")[0], "");
await ui.card._saveStoreOptions();
assert.equal(ui.sent.length, 0, "a blank field is not sent as 0");

set(ui.$$("[data-opt-field]")[0], "60");
await ui.card._saveStoreOptions();
assert.equal(ui.sent.length, 1);
assert.ok(ui.html().includes("at most 50"));
assert.ok(ui.$("#options-backdrop"));
assert.equal(ui.$$("[data-opt-field]")[0].value, "60", "the draft is kept");

ui.$("#btn-close-options").fire("click");
assert.ok(!ui.html().includes("options-backdrop"));

for (const el of (ui.$("#btn-store-options").fire("click"), ui.$$("[data-opt-enabled]"))) {
  el.checked = false;
  el.fire("change");
}
await ui.card._saveStoreOptions();
assert.equal(ui.sent.length, 1);
assert.ok(ui.html().includes("at least one"));

const guest = await mountCard(CARD, { isAdmin: false });
assert.equal(guest.$("#btn-store-options"), null, "only admins can edit");
""")


def test_typeahead_debounces_and_ignores_stale_responses() -> None:
    """One lookup per pause, three characters minimum, and late answers are dropped."""
    _run_card_scenario("""
const pending = [];
const ui = await mountCard(CARD, {
  send: (msg) => new Promise((resolve) => pending.push({ msg, resolve })),
});
const row = (name) => ({ suggestions: [{ retailer: "aldi", product_id: name, name,
  pack_size_text: "2L", price_aud: 4, effective_price_aud: 3.6, unit_price_display: "$1.80 / L",
  on_special: true, image_url: null }], unavailable: ["coles"] });

ui.type("mi");
await sleep(600);
assert.equal(pending.length, 0);

ui.type("mil");
await sleep(100);
ui.type("milk");
await sleep(600);
assert.equal(pending.length, 1, "debounced");
assert.deepEqual(pending[0].msg,
  { type: "au_grocery_compare/search_suggestions", query: "milk", limit: 8 });
assert.ok(ui.html().includes("Searching"));

ui.type("milko");
await sleep(600);
pending[1].resolve(row("Newer product"));
await sleep(5);
pending[0].resolve(row("Older product"));
await sleep(5);
let html = ui.html();
assert.ok(html.includes("Newer product"));
assert.ok(!html.includes("Older product"), "stale response ignored");
for (const text of ["2L", "$3.60", "$4.00", "$1.80 / L", "SPECIAL", "ALDI", "Coles unavailable"]) {
  assert.ok(html.includes(text), text);
}

// A price push keeps the dropdown, the typed text, and the cursor.
const input = ui.$("#quick-add-input");
Object.assign(input, { selectionStart: 5, selectionEnd: 5 });
ui.card.shadowRoot.activeElement = input;
ui.push(basePayload());
assert.ok(ui.html().includes("Newer product"));
assert.equal(ui.$("#quick-add-input").value, "milko");
assert.ok(ui.$("#quick-add-input").focused);
assert.equal(ui.$("#quick-add-input").selectionStart, 5);

// Deleting back under three characters closes it and invalidates anything in flight.
ui.type("bread");
await sleep(600);
ui.type("br");
pending.at(-1).resolve(row("Late bread"));
await sleep(5);
assert.ok(!ui.html().includes("Late bread"));
assert.ok(!ui.html().includes('class="suggest-list"'));
""")


def test_result_image_size_is_configurable_and_clamped() -> None:
    """The image_size card option drives the thumbnail CSS variable, with a larger default."""
    _run_card_scenario("""
const ui = await mountCard(CARD);
const size = () => ui.card.styleProps["--agc-result-image-size"];
assert.equal(size(), "64px", "default is larger than the old 36px");
ui.card.setConfig({ image_size: 90 });
assert.equal(size(), "90px");
ui.card.setConfig({ image_size: 5 });
assert.equal(size(), "32px", "clamped to minimum");
ui.card.setConfig({ image_size: 999 });
assert.equal(size(), "120px", "clamped to maximum");
ui.card.setConfig({ image_size: "bad" });
assert.equal(size(), "64px");
""")


def test_amazon_candidate_shows_delivery_flag_or_prime_note() -> None:
    """Candidates flagged shipping_note show '+ delivery'; prime_note shows 'Prime' instead."""
    _run_card_scenario("""
const ui = await mountCard(CARD);
const amz = (extra) => ({ retailer: "amazon", product_id: "A1", name: "Milk 1L", pack_size_text: "1L", price_aud: 2, effective_price_aud: 2, unit_price_display: "$2.00 / L", in_stock: true, source: "apify", ...extra });
const render = (extra) => {
  ui.push({
    ...basePayload(),
    enabled_stores: ["amazon", "aldi"],
    items: [{
      uid: "a", name: "milk", search_query: "milk", normalized_query: "milk", quantity: 1, bought: false,
      selected_store: "amazon", matches: { amazon: amz(extra) }, candidates: { amazon: [amz(extra)] },
      pinned: {}, searching_stores: [], pending_lookup: false,
    }],
    summary: { total_active_items: 1, unmatched_count: 0, store_totals_aud: { amazon: 2 }, store_matched_counts: { amazon: 1 } },
  });
  ui.card._activeTab = "compare";
  ui.card._render();
  return ui.html();
};
let html = render({ shipping_note: "Delivery or Prime may apply" });
assert.ok(html.includes("+ delivery") && !html.includes(">Prime<"), "flag shown, no Prime note");
html = render({ prime_note: "Delivery treated as free (Prime)" });
assert.ok(html.includes(">Prime<") && !html.includes("+ delivery"), "Prime note replaces delivery flag");
""")


def test_typeahead_selection_dismissal_and_free_text() -> None:
    """Picking adds the product; Escape and outside taps dismiss; Add still sends free text."""
    _run_card_scenario("""
const ui = await mountCard(CARD, { send: (msg) => msg.type.endsWith("search_suggestions")
  ? { suggestions: [{ retailer: "coles", product_id: "c1", name: "Coles <Milk> 2L",
      price_aud: 3, effective_price_aud: 3, image_url: "https://example.test/m.jpg" }], unavailable: [] }
  : {} });
const open = async (text) => { ui.type(text); await sleep(550); assert.ok(ui.$("[data-suggest-index]")); };

await open("milk");
assert.ok(ui.html().includes("Coles &lt;Milk&gt; 2L"), "names are escaped");
const row = ui.$("[data-suggest-index]");
assert.ok(row.fire("pointerdown").prevented, "tap keeps the input focused");
row.fire("click");
await sleep(5);
assert.deepEqual(ui.sent.at(-1), { type: "au_grocery_compare/add_item", name: "Coles <Milk> 2L",
  quantity: 1, suggestion: { retailer: "coles", product_id: "c1" }, search_query: "milk" });
assert.equal(ui.$("#quick-add-input").value, "");
assert.equal(ui.$("[data-suggest-index]"), null);

await open("milk");
ui.$("#quick-add-input").fire("keydown", { key: "Escape" });
assert.equal(ui.$("[data-suggest-index]"), null);
assert.equal(ui.$("#quick-add-input").value, "milk", "Escape keeps the text");

await open("milky");
const outside = ui.documentListeners.get("pointerdown");
outside({ composedPath: () => [ui.$("#quick-add-wrap")] });
assert.ok(ui.$("[data-suggest-index]"), "tapping inside keeps it open");
outside({ composedPath: () => [] });
assert.equal(ui.$("[data-suggest-index]"), null);

await open("oat milk");
ui.$("#quick-add-form").fire("submit");
await sleep(5);
assert.deepEqual(ui.sent.at(-1),
  { type: "au_grocery_compare/add_item", name: "oat milk", quantity: 1 });
assert.equal(ui.$("[data-suggest-index]"), null);

// Pressing Add before the pause elapses cancels the lookup.
const count = ui.sent.length;
ui.type("rice");
ui.$("#quick-add-form").fire("submit");
await sleep(550);
assert.equal(ui.sent.length, count + 1);

ui.card.disconnectedCallback();
assert.ok(!ui.documentListeners.has("pointerdown"));
""")


def test_typeahead_keyboard_nav_raw_add_option_stale_clear_and_woolies_hint() -> None:
    """ArrowDown/ArrowUp/Enter navigate suggestions + raw Add row; stale rows clear while searching."""
    _run_card_scenario("""
const pending = [];
const ui = await mountCard(CARD, {
  send: (msg) => msg.type.endsWith("search_suggestions")
    ? new Promise((resolve) => pending.push({ msg, resolve }))
    : {},
});

ui.type("milk");
await sleep(500);
assert.equal(pending.length, 1);
assert.ok(ui.html().includes("Searching ALDI &amp; Coles"), "loading status names native stores");
assert.ok(ui.html().includes('Add "milk" (compare all stores)'), "raw add row shown while searching");

pending[0].resolve({
  suggestions: [
    { retailer: "aldi", product_id: "a1", name: "Farmdale Full Cream Milk 2L", price_aud: 3.39, effective_price_aud: 3.39 },
    { retailer: "coles", product_id: "c1", name: "Coles Full Cream Milk 2L", price_aud: 3.40, effective_price_aud: 3.40 },
  ],
  unavailable: [],
});
await sleep(5);
const openHtml = ui.html();
assert.ok(openHtml.includes("Woolworths compares after adding"), "subtle Woolworths footer note");

// Typing a new query clears stale milk rows while searching for eggs.
ui.type("eggs");
await sleep(500);
assert.ok(!ui.html().includes("Farmdale Full Cream Milk 2L"), "stale rows cleared during new search");
pending[1].resolve({
  suggestions: [
    { retailer: "aldi", product_id: "a-egg", name: "Lodge Farms Free Range Eggs 700g", price_aud: 6.19, effective_price_aud: 6.19 },
    { retailer: "coles", product_id: "c-egg", name: "Coles Free Range Eggs 12 Pack 700g", price_aud: 6.70, effective_price_aud: 6.70 },
  ],
  unavailable: [],
});
await sleep(5);

// ArrowDown -> index 0 (ALDI), ArrowDown -> index 1 (Coles), ArrowUp -> index 0 (ALDI), Enter picks ALDI.
const input = ui.$("#quick-add-input");
assert.ok(input.fire("keydown", { key: "ArrowDown" }).prevented);
assert.ok(ui.html().includes('data-suggest-index="0" aria-selected="true"'));
assert.ok(input.fire("keydown", { key: "ArrowDown" }).prevented);
assert.ok(ui.html().includes('data-suggest-index="1" aria-selected="true"'));
assert.ok(input.fire("keydown", { key: "ArrowUp" }).prevented);
assert.ok(ui.html().includes('data-suggest-index="0" aria-selected="true"'));
assert.ok(input.fire("keydown", { key: "Enter" }).prevented);
await sleep(5);
assert.deepEqual(ui.sent.at(-1), {
  type: "au_grocery_compare/add_item",
  name: "Lodge Farms Free Range Eggs 700g",
  quantity: 1,
  suggestion: { retailer: "aldi", product_id: "a-egg" },
  search_query: "eggs",
});

// ArrowUp from -1 wraps to the explicit "+ Add <text> (compare all stores)" row, and Enter adds free text.
ui.type("bread");
await sleep(500);
pending[2].resolve({
  suggestions: [
    { retailer: "aldi", product_id: "a-br", name: "Bakers Life White Bread 650g", price_aud: 2.39, effective_price_aud: 2.39 },
  ],
  unavailable: [],
});
await sleep(5);
const input2 = ui.$("#quick-add-input");
assert.ok(input2.fire("keydown", { key: "ArrowUp" }).prevented);
assert.ok(ui.html().includes('data-suggest-add-raw="true" aria-selected="true"'));
assert.ok(input2.fire("keydown", { key: "Enter" }).prevented);
await sleep(5);
assert.deepEqual(ui.sent.at(-1), {
  type: "au_grocery_compare/add_item",
  name: "bread",
  quantity: 1,
});
""")


def test_shop_compare_hints_live_checking_honest_states_and_multistore_swap_tabs() -> None:
    """Shop shows comparison hints & Checking state; Compare shows honest causes; Swap sheet switches stores."""
    _run_card_scenario("""
const ui = await mountCard(CARD);

// 1. Honest startup 'Ready' pill when unchecked (not green Live).
ui.push({
  ...basePayload(),
  overall_provider_status: "unchecked",
  provider_health: {
    woolworths: { retailer: "woolworths", status: "unchecked", source: "apify" },
    coles: { retailer: "coles", status: "unchecked", source: "direct" },
    aldi: { retailer: "aldi", status: "unchecked", source: "direct" },
  },
  items: [
    {
      uid: "checking1",
      name: "oat milk",
      search_query: "oat milk",
      normalized_query: "oat milk",
      quantity: 1,
      bought: false,
      selected_store: null,
      matches: {},
      candidates: {},
      pinned: {},
      searching_stores: ["aldi", "coles", "woolworths"],
      pending_lookup: true,
    },
  ],
  summary: { total_active_items: 1, unmatched_count: 1, store_totals_aud: {}, store_matched_counts: {} },
});
let html = ui.html();
assert.ok(html.includes("pill-unchecked"), "unchecked status uses neutral pill");
assert.ok(html.includes(">Ready<"), "unchecked status renders Ready instead of Live");
assert.ok(html.includes("Checking ALDI, Coles, Woolworths"), "in-flight item shows checking stores");
assert.ok(!html.includes("No live match yet"), "no premature No live match yet while searching");

// 2. Partial + matched item on Shop shows compact comparison hint, and Compare shows honest missing states.
ui.push({
  ...basePayload(),
  overall_provider_status: "degraded",
  provider_health: {
    woolworths: { retailer: "woolworths", status: "blocked", source: "direct", last_error: "HTTP 403 Forbidden" },
    coles: { retailer: "coles", status: "rate_limited", source: "direct", last_error: "HTTP 429" },
    aldi: { retailer: "aldi", status: "ok", source: "direct" },
  },
  items: [
    {
      uid: "m1",
      name: "Farmdale Full Cream Milk 2L",
      search_query: "Full Cream Milk 2L",
      normalized_query: "full cream milk 2l",
      quantity: 1,
      bought: false,
      selected_store: "aldi",
      matches: {
        aldi: { retailer: "aldi", product_id: "a1", name: "Farmdale Full Cream Milk 2L", pack_size_text: "2L", price_aud: 3.39, effective_price_aud: 3.39, unit_price_display: "$1.70 / L", in_stock: true, source: "direct" },
        coles: { retailer: "coles", product_id: "c1", name: "Coles Full Cream Milk 2L", pack_size_text: "2L", price_aud: 3.40, effective_price_aud: 3.40, unit_price_display: "$1.70 / L", in_stock: true, source: "direct" },
      },
      candidates: {
        aldi: [{ retailer: "aldi", product_id: "a1", name: "Farmdale Full Cream Milk 2L", pack_size_text: "2L", price_aud: 3.39, effective_price_aud: 3.39, unit_price_display: "$1.70 / L", in_stock: true }],
        coles: [{ retailer: "coles", product_id: "c1", name: "Coles Full Cream Milk 2L", pack_size_text: "2L", price_aud: 3.40, effective_price_aud: 3.40, unit_price_display: "$1.70 / L", in_stock: true }],
      },
      pinned: {},
      searching_stores: [],
      pending_lookup: false,
    },
    {
      uid: "m2",
      name: "specialty tofu",
      search_query: "specialty tofu",
      normalized_query: "specialty tofu",
      quantity: 1,
      bought: false,
      selected_store: null,
      matches: {},
      candidates: {},
      pinned: {},
      searching_stores: [],
      pending_lookup: false,
    },
  ],
  summary: { total_active_items: 2, unmatched_count: 1, split_total_aud: 3.39, store_totals_aud: { aldi: 3.39, coles: 3.40 }, store_matched_counts: { aldi: 1, coles: 1, woolworths: 0 } },
});

// Shop tab shows compact comparison hint right on the item row!
html = ui.html();
assert.ok(html.includes("2/3 stores · Coles $3.40 (+$0.01)"), "Shop row shows runner-up comparison hint");

// Switch to Compare tab and verify distinct honest missing labels (no generic 'Not listed online').
ui.card._activeTab = "compare";
ui.card._render();
const compareHtml = ui.html();
assert.ok(!compareHtml.includes("Not listed online"), "never uses generic Not listed online");
assert.ok(compareHtml.includes("Blocked (configure Apify/REST)"), "blocked store shows honest blocked message");
assert.ok(compareHtml.includes("Temporarily rate-limited"), "rate-limited store shows honest rate-limited message");
assert.ok(compareHtml.includes("No match found"), "checked store with 0 matches shows No match found");

// Open Swap & Pin sheet on m1 (ALDI), verify multi-store tabs + clean search_query note, and switch to Coles & Woolies!
ui.card._swapSheet = { uid: "m1", retailer: "aldi" };
ui.card._render();
assert.ok(ui.html().includes("Comparing stores for: <strong>Full Cream Milk 2L</strong>"));
const tabs = ui.$$("[data-swap-store]");
assert.equal(tabs.length, 3, "Swap sheet renders tabs for all 3 enabled stores");
const colesTab = tabs.find((t) => t.dataset.swapStore === "coles");
colesTab.fire("click");
assert.ok(ui.html().includes("Coles Full Cream Milk 2L"), "switching tab loads Coles candidates");
const wowTab = ui.$$("[data-swap-store]").find((t) => t.dataset.swapStore === "woolworths");
wowTab.fire("click");
assert.ok(ui.html().includes("HTTP 403 Forbidden"), "switching to blocked Woolworths tab surfaces real error");
""")


_DEAL_PRODUCT = """{
  retailer: "coles", product_id: "c9", name: "Dairy Milk <180g>", price_aud: 3, was_price_aud: 6,
  applied_discount_pct: 5, image_url: null,
}"""


def test_deals_now_lists_live_deals_and_adds_with_one_tap() -> None:
    """A watched deal shows now/was/percent/end date and Add sends the existing add_item command."""
    _run_card_scenario(f"""
const watch = (id, onDeal) => ({{
  watch_id: id, name: "Dairy Milk", retailer: "coles", product_id: "c9", query: "dairy milk",
  on_deal: onDeal, product: {_DEAL_PRODUCT},
  deal: onDeal ? {{ kind: "half_price", price_aud: 3, was_price_aud: 6, percent_off: 50,
    saving_aud: 3, ends_at: "2026-12-24", multibuy_qty: null, multibuy_total_aud: null }} : null,
}});
const ui = await mountCard(CARD);
assert.ok(!ui.html().includes("Deals now"), "nothing watched: no section");

ui.push({{ ...basePayload(), watches: [watch("w1", true), watch("w2", false)] }});
const html = ui.html();
assert.ok(html.includes("Deals now"));
assert.ok(html.includes("HALF PRICE") && html.includes("$2.85") && html.includes("$6.00"));
assert.ok(html.includes("\u221250%") && html.includes("Until 24 Dec"));
assert.ok(html.includes("Dairy Milk &lt;180g&gt;"), "names are escaped");
assert.equal(ui.$$("[data-deal-add]").length, 1, "only live deals get Add");
assert.equal(ui.$$("[data-unwatch]").length, 2);

ui.$("[data-deal-add]").fire("click");
await sleep(5);
assert.deepEqual(ui.sent.at(-1), {{ type: "au_grocery_compare/add_item", name: "Dairy Milk <180g>",
  quantity: 1, suggestion: {{ retailer: "coles", product_id: "c9" }} }});

ui.$$("[data-unwatch]")[1].fire("click");
await sleep(5);
assert.deepEqual(ui.sent.at(-1), {{ type: "au_grocery_compare/remove_watch", watch_id: "w2" }});

ui.$("#btn-check-deals").fire("click");
await sleep(5);
assert.equal(ui.sent.at(-1).type, "au_grocery_compare/check_deals");

const onList = {{ ...basePayload(), watches: [watch("w1", true)], items: [{{
  uid: "u1", name: "milk", quantity: 1, bought: false, matches: {{ coles: {_DEAL_PRODUCT} }},
  candidates: {{}}, pinned: {{}}, selected_store: "coles", searching_stores: [],
}}] }};
ui.push(onList);
assert.equal(ui.$$("[data-deal-add]").length, 0, "already on the list");
assert.ok(ui.html().includes("deal-on-list"));
""")


def test_watch_star_toggles_from_suggestions_and_list_rows() -> None:
    """One tap watches a product from search results or a list row; a second tap unwatches."""
    _run_card_scenario(f"""
const ui = await mountCard(CARD, {{ send: (msg) => msg.type.endsWith("search_suggestions")
  ? {{ suggestions: [{{ retailer: "coles", product_id: "c9", name: "Dairy Milk", price_aud: 3,
      effective_price_aud: 3, pack_size_text: "180g", unit_price_display: "", on_special: true }}],
      unavailable: [] }}
  : {{}} }});
ui.type("dairy milk");
await sleep(550);
const star = ui.$("[data-watch-suggest]");
assert.ok(star, "star on the suggestion row");
star.fire("click");
await sleep(5);
assert.deepEqual(ui.sent.at(-1), {{ type: "au_grocery_compare/add_watch", retailer: "coles",
  name: "Dairy Milk", product_id: "c9", query: "dairy milk" }});
assert.ok(!ui.sent.some((m) => m.type.endsWith("add_item")), "does not add to the list");

const item = {{ uid: "u1", name: "dairy milk", search_query: "dairy milk", quantity: 1, bought: false,
  matches: {{ coles: {_DEAL_PRODUCT} }}, candidates: {{}}, pinned: {{}}, selected_store: "coles",
  searching_stores: [] }};
ui.push({{ ...basePayload(), items: [item] }});
const rowStar = ui.$$("[data-watch-product]").at(-1);
rowStar.fire("click");
await sleep(5);
assert.equal(ui.sent.at(-1).type, "au_grocery_compare/add_watch");
assert.equal(ui.sent.at(-1).product_id, "c9");

ui.push({{ ...basePayload(), items: [item], watches: [{{ watch_id: "w7", name: "Dairy Milk",
  retailer: "coles", product_id: "c9", query: "dairy milk", on_deal: false, product: null, deal: null }}] }});
assert.ok(ui.html().includes("★"));
ui.$$("[data-watch-product]").at(-1).fire("click");
await sleep(5);
assert.deepEqual(ui.sent.at(-1), {{ type: "au_grocery_compare/remove_watch", watch_id: "w7" }});
""")


def test_price_history_shows_compact_low_typical_now_and_last_deal() -> None:
    """An item added back shows a sparkline with lowest, typical, current and last deal date."""
    _run_card_scenario(f"""
const history = {{ lowest: 3, typical: 5.75, current: 5.5, last_deal: "2026-12-11", since: "2026-12-01",
  series: [6, 6, 3, 5.5] }};
const item = {{ uid: "u1", name: "dairy milk", quantity: 1, bought: false,
  matches: {{ coles: {_DEAL_PRODUCT} }}, candidates: {{}}, pinned: {{}}, selected_store: "coles",
  searching_stores: [], history: {{ coles: history }} }};
const ui = await mountCard(CARD);
ui.push({{ ...basePayload(), items: [item] }});
const html = ui.html();
assert.ok(html.includes("Low $3.00") && html.includes("Typical $5.75") && html.includes("Now $5.50"));
assert.ok(html.includes("Deal 11 Dec"));
assert.ok(/<polyline points="[\\d. ,]+"/.test(html));

ui.push({{ ...basePayload(), items: [{{ ...item, history: {{}} }}] }});
assert.ok(!ui.html().includes("row-history\\""), "no history, nothing shown");
assert.equal(ui.mod.sparklinePoints([5]), "");
assert.equal(ui.mod.dealLabel({{ kind: "multibuy", multibuy_qty: 2, multibuy_total_aud: 6 }}), "2 FOR $6.00");
assert.equal(ui.mod.dealLabel({{ kind: "discount", percent_off: 29.6 }}), "30% OFF");
assert.equal(ui.mod.shortDate("not a date"), "not a date");
""")
