// Minimal DOM for driving the card's real event handlers in Node.
import assert from "node:assert/strict";

const defined = new Map();
const documentListeners = new Map();
globalThis.window = { customCards: [] };
globalThis.customElements = {
  define: (name, cls) => defined.set(name, cls),
  get: (name) => defined.get(name),
};
globalThis.document = {
  addEventListener: (type, cb) => documentListeners.set(type, cb),
  removeEventListener: (type) => documentListeners.delete(type),
};

const BOX = /(<div id="suggest-box">)([\s\S]*?)(<\/div>\n        <\/div>)/;
const camel = (name) => name.replace(/-(\w)/g, (_, c) => c.toUpperCase());

class FakeElement {
  constructor(attributes = {}) {
    this.attributes = attributes;
    this.id = attributes.id;
    this.dataset = {};
    for (const [key, value] of Object.entries(attributes)) {
      if (key.startsWith("data-")) this.dataset[camel(key.slice(5))] = value;
    }
    this.value = attributes.value ?? "";
    this.checked = "checked" in attributes;
    this.open = "open" in attributes;
    this.listeners = {};
    this._html = "";
    this._parsed = null;
  }
  get innerHTML() { return this._html; }
  set innerHTML(html) { this._html = html; this._parsed = null; }
  addEventListener(type, cb) { this.listeners[type] = cb; }
  fire(type, extra = {}) {
    const event = { target: this, prevented: false, preventDefault() { this.prevented = true; }, ...extra };
    this.listeners[type]?.(event);
    return event;
  }
  focus() { this.focused = true; }
  setSelectionRange(start, end) { this.selectionStart = start; this.selectionEnd = end; }
  // #suggest-box is repainted on its own, so it owns its content: split it out of the parent.
  elements() {
    if (!this._parsed) {
      let markup = this._html.replace(/<style>[\s\S]*?<\/style>/g, "");
      let boxContent = "";
      markup = markup.replace(BOX, (_, open, content, close) => {
        boxContent = content;
        return open + close;
      });
      this._parsed = Array.from(markup.matchAll(/<([a-z][\w-]*)((?:\s+[\w-]+(?:="[^"]*")?)*)\s*\/?>/g), ([, , raw]) => {
        const attributes = {};
        for (const [, key, value] of raw.matchAll(/([\w-]+)(?:="([^"]*)")?/g)) attributes[key] = value ?? "";
        return new FakeElement(attributes);
      });
      const box = this._parsed.find((el) => el.id === "suggest-box");
      if (box) box.innerHTML = boxContent;
    }
    return this._parsed;
  }
  querySelectorAll(selector) {
    const id = /^#([\w-]+)$/.exec(selector)?.[1];
    const attribute = /^\[([\w-]+)\]$/.exec(selector)?.[1];
    const own = this.elements().filter((el) => (id ? el.id === id : attribute in el.attributes));
    const box = this.elements().find((el) => el.id === "suggest-box");
    return box ? [...own, ...box.querySelectorAll(selector)] : own;
  }
  querySelector(selector) { return this.querySelectorAll(selector)[0] ?? null; }
}

globalThis.HTMLElement = class {
  styleProps = {};
  style = { setProperty: (key, value) => { this.styleProps[key] = value; } };
  attachShadow() { this.shadowRoot = new FakeElement(); return this.shadowRoot; }
};

export const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

export const basePayload = () => ({
  entry_id: "e1",
  list_name: "AU Grocery List",
  postcode: "2000",
  enabled_stores: ["woolworths", "coles", "aldi"],
  ranking_mode: "unit_price",
  store_discounts: Object.fromEntries(["woolworths", "coles", "aldi", "amazon"].map((id) => [id, {
    always_on_discount_pct: 0, monthly_discount_pct: 0, cap_aud: 50,
    min_basket_aud: 150, min_savings_aud: 10, reset_day: 1,
  }])),
  overall_provider_status: "ok",
  provider_health: {},
  items: [],
  summary: { total_active_items: 0 },
});

export async function mountCard(cardPath, { isAdmin = true, send } = {}) {
  const mod = await import(`file://${cardPath}`);
  const card = new (defined.get("au-grocery-compare-card"))();
  card.setConfig({});
  const sent = [];
  let push;
  card.hass = {
    user: { is_admin: isAdmin },
    connection: {
      subscribeMessage: async (cb) => { push = cb; cb(basePayload()); return () => {}; },
      sendMessagePromise: async (msg) => { sent.push(msg); return send ? send(msg) : {}; },
    },
  };
  card.connectedCallback();
  await sleep(5);
  const $ = (selector) => card.shadowRoot.querySelector(selector);
  const $$ = (selector) => card.shadowRoot.querySelectorAll(selector);
  // The markup as a browser would show it now, with the repainted dropdown in place.
  const html = () => {
    const box = $("#suggest-box");
    return card.shadowRoot.innerHTML.replace(BOX, (_, open, __, close) => open + (box?.innerHTML ?? "") + close);
  };
  const type = (value) => {
    const input = $("#quick-add-input");
    input.value = value;
    input.fire("input");
  };
  return { mod, card, sent, push: (payload) => push(payload), $, $$, html, type, documentListeners };
}

export { assert };
