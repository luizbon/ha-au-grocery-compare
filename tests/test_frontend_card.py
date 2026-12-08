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
  constructor() {{ this._shadow = null; }}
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

// 5. Apify provider health badge & v0.2.0 version check
assert.equal(mod.CARD_VERSION, "0.2.0", "CARD_VERSION must be bumped to 0.2.0");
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
