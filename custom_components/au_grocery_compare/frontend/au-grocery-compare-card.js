/**
 * AU Grocery Compare — Custom Lovelace Dashboard Card
 * Zero-build ES module Web Component styled with Home Assistant CSS theme tokens.
 */

const CARD_VERSION = "0.5.2";

const SUGGEST_MIN_CHARS = 3;
const SUGGEST_DEBOUNCE_MS = 450;
const SUGGEST_LIMIT = 8;
const IMAGE_SIZE_DEFAULT = 64;
const IMAGE_SIZE_MIN = 32;
const IMAGE_SIZE_MAX = 120;

// [key, label, min, max, step] — limits mirror the server's validation.
const DISCOUNT_FIELDS = [
  ["always_on_discount_pct", "Always-on discount %", 0, 50, 0.5],
  ["monthly_discount_pct", "Monthly voucher %", 0, 50, 0.5],
  ["cap_aud", "Voucher cap $ (0 = none)", 0, null, 0.01],
  ["min_basket_aud", "Big-list minimum basket $", 0, null, 0.01],
  ["min_savings_aud", "Minimum savings $", 0, null, 0.01],
  ["reset_day", "Reset day (1–28)", 1, 28, 1],
];

const STORE_META = {
  woolworths: {
    id: "woolworths",
    label: "Woolworths",
    short: "Woolies",
    accent: "#178841",
    soft: "rgba(23, 136, 65, 0.14)",
  },
  coles: {
    id: "coles",
    label: "Coles",
    short: "Coles",
    accent: "#e01a22",
    soft: "rgba(224, 26, 34, 0.14)",
  },
  aldi: {
    id: "aldi",
    label: "ALDI",
    short: "ALDI",
    accent: "#0046ad",
    soft: "rgba(0, 70, 173, 0.14)",
  },
  amazon: {
    id: "amazon",
    label: "Amazon AU",
    short: "Amazon",
    accent: "#ff9900",
    soft: "rgba(255, 153, 0, 0.16)",
  },
};

const ALL_STORE_IDS = ["woolworths", "coles", "aldi", "amazon"];

export function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

export function formatAud(amount) {
  const num = Number(amount);
  if (!Number.isFinite(num)) return "$0.00";
  return `$${num.toFixed(2)}`;
}

export function getSpecialLabel(candidate) {
  if (!candidate || !candidate.on_special) return "";
  const price = Number(candidate.price_aud);
  const was = Number(candidate.was_price_aud);
  if (Number.isFinite(was) && was > 0 && Number.isFinite(price) && price <= was * 0.52) {
    return "HALF PRICE";
  }
  return "SPECIAL";
}

export function itemEffectiveStore(item) {
  if (item.bought) {
    return item.bought_store || item.selected_store || null;
  }
  return item.selected_store || null;
}

function effectivePackPrice(candidate, voucherRate = 0) {
  return Number(candidate.effective_price_aud ?? candidate.price_aud) * (1 - voucherRate);
}

function unitPriceText(candidate, voucherRate = 0) {
  if ((candidate.applied_discount_pct > 0 || voucherRate > 0) &&
      candidate.effective_unit_price_aud != null && candidate.unit_measure) {
    return `${formatAud(candidate.effective_unit_price_aud * (1 - voucherRate))} / ${candidate.unit_measure}`;
  }
  return candidate.unit_price_display || "";
}

function priceMarkup(candidate, quantity = 1, voucherRate = 0, showWas = false) {
  if (!candidate) return "—";
  const pack = effectivePackPrice(candidate, voucherRate);
  const alwaysOn = Number(candidate.applied_discount_pct || 0);
  const hasDiscount = alwaysOn > 0 || voucherRate > 0;
  const pct = Math.round((alwaysOn + (100 - alwaysOn) * voucherRate) * 10) / 10;
  const reference = hasDiscount ? candidate.price_aud : showWas ? candidate.was_price_aud : null;
  return `${formatAud(pack * quantity)}${hasDiscount
    ? ` <span class="discount-pill" title="Estimated effective discount">−${pct || "&lt;0.1"}%</span>` : ""}${reference != null
    ? ` <span class="was-price" title="${hasDiscount ? "Shelf price" : "Previous price"}">${formatAud(reference * quantity)}</span>` : ""}`;
}

export function computeShopProgress(items, storeFilter = "all", tripRates = {}) {
  let boughtCount = 0;
  let totalCount = 0;
  let boughtMatchedCount = 0;
  let leftCount = 0;
  let leftMatchedCount = 0;
  let inTrolleyAud = 0;
  let leftAud = 0;

  for (const item of items || []) {
    const store = itemEffectiveStore(item);
    if (storeFilter !== "all" && store !== storeFilter) {
      continue;
    }
    totalCount += 1;
    const qty = Math.max(1, Number(item.quantity || 1));
    const cand = store && item.matches ? item.matches[store] : null;
    const lineTotal = cand ? effectivePackPrice(cand, tripRates[store]) * qty : 0;

    if (item.bought) {
      boughtCount += 1;
      if (cand) {
        boughtMatchedCount += 1;
        inTrolleyAud += lineTotal;
      }
    } else {
      leftCount += 1;
      if (cand) {
        leftMatchedCount += 1;
        leftAud += lineTotal;
      }
    }
  }

  return {
    boughtCount,
    totalCount,
    boughtMatchedCount,
    leftCount,
    leftMatchedCount,
    inTrolleyAud: Math.round(inTrolleyAud * 100) / 100,
    leftAud: Math.round(leftAud * 100) / 100,
  };
}

export function computeRunnerUpDelta(item, winningStore, enabledStores, rates = {}) {
  if (!item || !winningStore || !item.matches || !item.matches[winningStore]) {
    return null;
  }
  const qty = Math.max(1, Number(item.quantity || 1));
  const winTotal = effectivePackPrice(item.matches[winningStore], rates[winningStore]) * qty;

  let runnerUp = null;
  let runnerTotal = Infinity;
  for (const store of enabledStores || ALL_STORE_IDS) {
    if (store === winningStore) continue;
    const cand = item.matches[store];
    if (!cand) continue;
    const total = effectivePackPrice(cand, rates[store]) * qty;
    if (total < runnerTotal) {
      runnerTotal = total;
      runnerUp = store;
    }
  }

  if (!runnerUp || !Number.isFinite(runnerTotal)) return null;
  const diffAud = Math.round((runnerTotal - winTotal) * 100) / 100;
  return { runnerUp, diffAud };
}

export function shortDate(value) {
  if (!value) return "";
  const text = String(value);
  const date = new Date(/^\d{4}-\d{2}-\d{2}$/.test(text) ? `${text}T00:00:00` : text);
  if (Number.isNaN(date.getTime())) return text;
  return date.toLocaleDateString("en-AU", { day: "numeric", month: "short" });
}

export function sparklinePoints(series, width = 64, height = 18, pad = 2) {
  const values = (series || []).map(Number).filter(Number.isFinite);
  if (values.length < 2) return "";
  const low = Math.min(...values);
  const span = Math.max(...values) - low || 1;
  return values
    .map((v, i) => {
      const x = pad + (i * (width - 2 * pad)) / (values.length - 1);
      const y = height - pad - ((v - low) * (height - 2 * pad)) / span;
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
}

export function historyMarkup(history) {
  if (!history) return "";
  const points = sparklinePoints(history.series);
  if (!points) return "";
  const last = points.split(" ").at(-1).split(",");
  const parts = [
    `Low ${formatAud(history.lowest)}`,
    `Typical ${formatAud(history.typical)}`,
    `Now ${formatAud(history.current)}`,
    history.last_deal ? `Deal ${shortDate(history.last_deal)}` : "",
  ].filter(Boolean);
  return `<div class="row-history"><svg class="spark" viewBox="0 0 64 18" aria-hidden="true"><polyline points="${points}" /><circle cx="${last[0]}" cy="${last[1]}" r="2" /></svg>${parts
    .map((text) => `<span>${escapeHtml(text)}</span>`)
    .join("")}</div>`;
}

export function dealLabel(deal) {
  if (!deal) return "";
  if (deal.kind === "half_price") return "HALF PRICE";
  if (deal.kind === "multibuy") return `${deal.multibuy_qty} FOR ${formatAud(deal.multibuy_total_aud)}`;
  return `${Math.round(deal.percent_off)}% OFF`;
}

function statusPillMeta(status) {
  if (status === "degraded") {
    return { label: "Degraded", cls: "pill-degraded" };
  }
  if (status === "cached") {
    return { label: "Cached", cls: "pill-cached" };
  }
  if (status === "unchecked") {
    return { label: "Ready", cls: "pill-unchecked" };
  }
  return { label: "Live", cls: "pill-ok" };
}

class AuGroceryCompareCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = {};
    this._hass = null;
    this._state = null;
    this._unsub = null;
    this._subscribed = false;
    this._activeTab = "shop"; // shop | by_store | compare
    this._storeFilter = "all"; // all | woolworths | coles | aldi | amazon
    this._boughtExpanded = false;
    this._healthOpen = false;
    this._swapSheet = null; // { uid, retailer } | null
    this._refreshing = false;
    this._errorMessage = "";
    this._draftName = "";
    this._options = null; // draft of the Store Options sheet while it is open
    this._suggest = null; // { loading, query, items, unavailable } while the dropdown is open
    this._suggestTimer = null;
    this._suggestSeq = 0;
    this._suggestActiveIndex = -1;
    this._onOutsidePointer = (event) => {
      if (!this._suggest) return;
      const wrap = this.shadowRoot.querySelector("#quick-add-wrap");
      if (!event.composedPath().includes(wrap)) this._dismissSuggestions();
    };
  }

  static getStubConfig() {
    return {
      title: "AU Grocery Compare",
    };
  }

  setConfig(config) {
    this._config = config || {};
    this._applyImageSize();
    this._render();
  }

  // Card option `image_size` (px) controls search-result thumbnails; clamped to a sane range.
  _applyImageSize() {
    const raw = Number(this._config?.image_size);
    const size = Number.isFinite(raw) && raw > 0
      ? Math.min(IMAGE_SIZE_MAX, Math.max(IMAGE_SIZE_MIN, Math.round(raw)))
      : IMAGE_SIZE_DEFAULT;
    this.style.setProperty("--agc-result-image-size", `${size}px`);
  }

  getCardSize() {
    const count = this._state?.items?.length || 4;
    return Math.min(12, Math.max(5, Math.ceil(count * 0.8) + 4));
  }

  set hass(hass) {
    const firstAttach = !this._hass && Boolean(hass);
    this._hass = hass;
    if (firstAttach || (!this._subscribed && hass?.connection)) {
      this._subscribe();
    }
  }

  connectedCallback() {
    document.addEventListener("pointerdown", this._onOutsidePointer);
    if (this._hass?.connection && !this._subscribed) {
      this._subscribe();
    }
  }

  disconnectedCallback() {
    document.removeEventListener("pointerdown", this._onOutsidePointer);
    this._dismissSuggestions();
    if (typeof this._unsub === "function") {
      this._unsub();
    }
    this._unsub = null;
    this._subscribed = false;
  }

  async _subscribe() {
    if (!this._hass?.connection || this._subscribed) return;
    this._subscribed = true;
    try {
      const msg = { type: "au_grocery_compare/subscribe" };
      if (this._config.entry_id) {
        msg.entry_id = this._config.entry_id;
      }
      this._unsub = await this._hass.connection.subscribeMessage((payload) => {
        this._state = payload;
        this._errorMessage = "";
        // Re-rendering would reset the open sheet's focus and scroll; it renders on close.
        if (!this._options) this._render();
      }, msg);
    } catch (err) {
      this._subscribed = false;
      this._errorMessage = err?.message || "Unable to connect to AU Grocery Compare.";
      this._render();
    }
  }

  _sendWs(type, extra = {}) {
    const msg = { type, ...extra };
    if (this._config.entry_id) {
      msg.entry_id = this._config.entry_id;
    }
    return this._hass.connection.sendMessagePromise(msg);
  }

  async _callWs(type, extra = {}) {
    if (!this._hass?.connection) return null;
    try {
      this._errorMessage = "";
      return await this._sendWs(type, extra);
    } catch (err) {
      this._errorMessage = err?.message || "Action failed.";
      this._render();
      return null;
    }
  }

  async _handleAddItem() {
    const input = this.shadowRoot.querySelector("#quick-add-input");
    const name = (input ? input.value : this._draftName).trim();
    if (!name) return;
    await this._addItem({ name });
  }

  async _addItem({ name, suggestion, search_query }) {
    const input = this.shadowRoot.querySelector("#quick-add-input");
    this._draftName = "";
    if (input) input.value = "";
    this._dismissSuggestions();
    await this._callWs("au_grocery_compare/add_item", {
      name,
      quantity: 1,
      ...(suggestion ? { suggestion } : {}),
      ...(search_query ? { search_query } : {}),
    });
  }

  _onQuickAddInput(value) {
    this._draftName = value;
    this._suggestActiveIndex = -1;
    clearTimeout(this._suggestTimer);
    this._suggestSeq += 1; // anything still in flight is now stale
    const query = value.trim();
    if (query.length < SUGGEST_MIN_CHARS) {
      this._dismissSuggestions();
      return;
    }
    this._suggestTimer = setTimeout(() => this._fetchSuggestions(query), SUGGEST_DEBOUNCE_MS);
  }

  async _fetchSuggestions(query) {
    if (!this._hass?.connection) return;
    const seq = this._suggestSeq;
    this._suggestActiveIndex = -1;
    this._suggest = { loading: true, query, items: [], unavailable: [] };
    this._paintSuggestions();
    let result = null;
    try {
      result = await this._sendWs("au_grocery_compare/search_suggestions", {
        query,
        limit: SUGGEST_LIMIT,
      });
    } catch (err) {
      // Typeahead is optional; the typed text can still be added.
    }
    if (seq !== this._suggestSeq) return;
    this._suggestActiveIndex = -1;
    this._suggest = {
      loading: false,
      query,
      items: result?.suggestions || [],
      unavailable: result?.unavailable || [],
      failed: !result,
    };
    this._paintSuggestions();
  }

  _dismissSuggestions() {
    clearTimeout(this._suggestTimer);
    this._suggestSeq += 1;
    this._suggestActiveIndex = -1;
    if (!this._suggest) return;
    this._suggest = null;
    this._paintSuggestions();
  }

  _suggestOptionCount() {
    if (!this._suggest) return 0;
    const rawText = (this._draftName || this._suggest.query || "").trim();
    return this._suggest.items.length + (rawText ? 1 : 0);
  }

  _pickSuggestion(index) {
    const picked = this._suggest?.items[index];
    if (!picked) return;
    const typedQuery = (this._draftName || this._suggest?.query || "").trim();
    this._addItem({
      name: picked.name,
      suggestion: { retailer: picked.retailer, product_id: picked.product_id },
      ...(typedQuery ? { search_query: typedQuery } : {}),
    });
  }

  _renderSuggestions() {
    const suggest = this._suggest;
    if (!suggest) return "";
    const enabled = this._state?.enabled_stores || ALL_STORE_IDS;
    const nativeStores = ["aldi", "coles"].filter((id) => enabled.includes(id));
    const hasWoolworths = enabled.includes("woolworths");

    const rows = suggest.items.map((item, index) => {
      const meta = STORE_META[item.retailer] || { short: item.retailer, accent: "#666" };
      const price = item.effective_price_aud ?? item.price_aud;
      const shelf = Number(item.price_aud) - Number(price) > 0.004
        ? ` <span class="was-price" title="Shelf price">${formatAud(item.price_aud)}</span>` : "";
      const thumb = item.image_url
        ? `<img class="suggest-img" src="${escapeHtml(item.image_url)}" alt="" loading="lazy" />`
        : `<span class="suggest-img"></span>`;
      const detail = [meta.short, item.pack_size_text, item.unit_price_display]
        .filter(Boolean).map(escapeHtml).join(" · ");
      const isActive = index === this._suggestActiveIndex;
      return `
        <button type="button" class="suggest-row ${isActive ? "suggest-active" : ""}" data-suggest-index="${index}" aria-selected="${isActive}">
          <span class="suggest-thumb">${thumb}<span class="store-dot" style="background:${meta.accent}"></span></span>
          <span class="suggest-info">
            <span class="suggest-name">${escapeHtml(item.name)}</span>
            <span class="suggest-detail">${detail}</span>
          </span>
          <span class="suggest-price">
            <span>${formatAud(price)}${shelf}</span>
            ${item.on_special ? `<span class="special-badge">SPECIAL</span>` : ""}
            ${this._watchToggleMarkup(item.retailer, item.product_id, item.name, suggest.query, "span", `data-watch-suggest="${index}"`)}
          </span>
        </button>`;
    }).join("");

    const rawText = (this._draftName || suggest.query || "").trim();
    const rawActive = this._suggestActiveIndex === suggest.items.length;
    const rawRow = rawText
      ? `
        <button type="button" class="suggest-row suggest-raw ${rawActive ? "suggest-active" : ""}" data-suggest-add-raw="true" aria-selected="${rawActive}">
          <span class="suggest-raw-plus">+</span>
          <span class="suggest-info">
            <span class="suggest-name">Add "${escapeHtml(rawText)}" (compare all stores)</span>
            <span class="suggest-detail">Searches all enabled supermarkets using your text</span>
          </span>
        </button>`
      : "";

    let status = "";
    if (suggest.loading) {
      const nativeLabel = nativeStores.length
        ? nativeStores.map((id) => STORE_META[id]?.label || id).join(" & ")
        : "stores";
      status = `Searching ${nativeLabel}…`;
    } else if (suggest.failed) {
      status = "Suggestions unavailable. Press Add to use your text.";
    } else {
      const down = suggest.unavailable.map((id) => STORE_META[id]?.label || id).join(" and ");
      const scopeHint = nativeStores.length && hasWoolworths
        ? `Instant suggestions from ${nativeStores.map((id) => STORE_META[id]?.label || id).join(" & ")} · Woolworths compares after adding.`
        : "";
      status = [
        suggest.items.length ? "" : "No instant suggestions — add above to compare all stores.",
        down ? `${down} unavailable right now.` : "",
        scopeHint,
      ].filter(Boolean).join(" ");
    }
    return `<div class="suggest-list" role="listbox">${rows}${rawRow}${
      status ? `<div class="suggest-status" role="status">${escapeHtml(status)}</div>` : ""
    }</div>`;
  }

  _paintSuggestions() {
    const box = this.shadowRoot.querySelector("#suggest-box");
    if (!box) return;
    box.innerHTML = this._renderSuggestions();
    this._bindSuggestions(box);
  }

  _bindSuggestions(box) {
    for (const row of box.querySelectorAll("[data-suggest-index]")) {
      // Keep focus (and the mobile keyboard) on the input while tapping a row.
      row.addEventListener("pointerdown", (e) => e.preventDefault());
      row.addEventListener("click", () => this._pickSuggestion(Number(row.dataset.suggestIndex)));
    }
    for (const star of box.querySelectorAll("[data-watch-suggest]")) {
      star.addEventListener("pointerdown", (e) => e.preventDefault());
      star.addEventListener("click", (e) => {
        e.stopPropagation?.();
        this._toggleWatch(star.dataset);
      });
    }
    const rawBtn = box.querySelector("[data-suggest-add-raw]");
    if (rawBtn) {
      rawBtn.addEventListener("pointerdown", (e) => e.preventDefault());
      rawBtn.addEventListener("click", () => this._handleAddItem());
    }
  }

  _canEditStoreOptions() {
    return Boolean(this._state) && this._hass?.user?.is_admin !== false;
  }

  _openStoreOptions() {
    const state = this._state;
    const discounts = {};
    for (const store of ALL_STORE_IDS) {
      discounts[store] = {};
      for (const [key] of DISCOUNT_FIELDS) {
        discounts[store][key] = String(state.store_discounts?.[store]?.[key] ?? "");
      }
    }
    this._dismissSuggestions();
    this._options = {
      stores: new Set(state.enabled_stores || ALL_STORE_IDS),
      postcode: String(state.postcode || ""),
      ranking: state.ranking_mode || "unit_price",
      discounts,
      expanded: new Set(),
      saving: false,
      error: "",
    };
    this._render();
  }

  _closeStoreOptions() {
    this._options = null;
    this._render();
  }

  _storeOptionsError(draft) {
    if (!draft.stores.size) return "Select at least one supermarket.";
    if (!/^[0-9]{4}$/.test(draft.postcode.trim())) return "Enter a 4-digit Australian postcode.";
    const blank = Object.values(draft.discounts)
      .some((values) => Object.values(values).some((value) => value.trim() === ""));
    return blank ? "Fill in every discount field (use 0 to turn a discount off)." : "";
  }

  async _saveStoreOptions() {
    const draft = this._options;
    if (!draft || draft.saving) return;
    draft.error = this._storeOptionsError(draft);
    if (draft.error) {
      this._render();
      return;
    }
    draft.saving = true;
    this._render();
    const store_discounts = {};
    for (const [store, values] of Object.entries(draft.discounts)) {
      store_discounts[store] = Object.fromEntries(
        Object.entries(values).map(([key, value]) => [key, Number(value)])
      );
    }
    try {
      const saved = await this._sendWs("au_grocery_compare/update_store_options", {
        enabled_stores: ALL_STORE_IDS.filter((id) => draft.stores.has(id)),
        postcode: draft.postcode.trim(),
        ranking_mode: draft.ranking,
        store_discounts,
      });
      if (saved?.items) this._state = saved;
      if (this._storeFilter !== "all" && !draft.stores.has(this._storeFilter)) {
        this._storeFilter = "all";
      }
      this._options = null;
    } catch (err) {
      draft.saving = false;
      draft.error = err?.message || "Unable to save store options.";
    }
    this._render();
  }

  _renderStoreOptions() {
    const draft = this._options;
    if (!draft) return "";
    const stores = ALL_STORE_IDS.map((id) => {
      const meta = STORE_META[id];
      return `
        <label class="opt-store" style="--pill-accent:${meta.accent}">
          <input type="checkbox" data-opt-enabled="${id}" ${draft.stores.has(id) ? "checked" : ""} />
          <span class="store-dot" style="background:${meta.accent}"></span>
          <span>${meta.label}</span>
        </label>`;
    }).join("");

    const discounts = ALL_STORE_IDS.map((id) => {
      const values = draft.discounts[id];
      const summary = `${Number(values.always_on_discount_pct || 0)}% always-on · ${
        Number(values.monthly_discount_pct || 0)}% voucher`;
      const fields = DISCOUNT_FIELDS.map(([key, label, min, max, step]) => `
        <label class="opt-field">
          <span>${label}</span>
          <input type="number" inputmode="decimal" min="${min}" ${max === null ? "" : `max="${max}"`} step="${step}"
            data-opt-store="${id}" data-opt-field="${key}" value="${escapeHtml(values[key])}" />
        </label>`).join("");
      return `
        <details class="opt-discount" data-opt-details="${id}" ${draft.expanded.has(id) ? "open" : ""}>
          <summary>
            <span class="store-dot" style="background:${STORE_META[id].accent}"></span>
            <strong>${STORE_META[id].label}</strong>
            <span class="opt-summary">${summary}</span>
          </summary>
          <div class="opt-grid">${fields}</div>
        </details>`;
    }).join("");

    const ranking = [["unit_price", "Unit price"], ["pack_price", "Pack price"]]
      .map(([value, label]) =>
        `<option value="${value}" ${draft.ranking === value ? "selected" : ""}>${label}</option>`)
      .join("");

    return `
      <div class="sheet-backdrop" id="options-backdrop">
        <div class="sheet-dialog" role="dialog" aria-modal="true" aria-label="Store options">
          <div class="sheet-header">
            <div class="sheet-title">Store Options</div>
            <button type="button" id="btn-close-options" class="icon-btn" aria-label="Close">✕</button>
          </div>
          <div class="sheet-body">
            <div class="opt-label">Supermarkets</div>
            <div class="opt-stores">${stores}</div>
            <div class="opt-grid">
              <label class="opt-field">
                <span>Postcode</span>
                <input id="opt-postcode" type="text" inputmode="numeric" maxlength="4" value="${escapeHtml(draft.postcode)}" />
              </label>
              <label class="opt-field">
                <span>Compare by</span>
                <select id="opt-ranking" value="${escapeHtml(draft.ranking)}">${ranking}</select>
              </label>
            </div>
            <div class="opt-label">Discounts &amp; monthly vouchers</div>
            ${discounts}
            <p class="opt-note">Price providers and API tokens stay in Settings → Devices &amp; services.</p>
          </div>
          ${draft.error ? `<div class="error-banner" role="alert">${escapeHtml(draft.error)}</div>` : ""}
          <button type="button" id="btn-save-options" class="add-btn opt-save" ${draft.saving ? "disabled" : ""}>${
            draft.saving ? "Saving…" : "Save"}</button>
        </div>
      </div>`;
  }

  _bindStoreOptions(root) {
    root.querySelector("#btn-store-options")
      ?.addEventListener("click", () => this._openStoreOptions());
    const draft = this._options;
    if (!draft) return;
    root.querySelector("#btn-close-options")
      ?.addEventListener("click", () => this._closeStoreOptions());
    const backdrop = root.querySelector("#options-backdrop");
    backdrop?.addEventListener("click", (e) => {
      if (e.target === backdrop) this._closeStoreOptions();
    });
    root.querySelector("#btn-save-options")
      ?.addEventListener("click", () => this._saveStoreOptions());
    const postcode = root.querySelector("#opt-postcode");
    postcode?.addEventListener("input", () => { draft.postcode = postcode.value; });
    const ranking = root.querySelector("#opt-ranking");
    ranking?.addEventListener("change", () => { draft.ranking = ranking.value; });
    for (const box of root.querySelectorAll("[data-opt-enabled]")) {
      box.addEventListener("change", () => {
        if (box.checked) draft.stores.add(box.dataset.optEnabled);
        else draft.stores.delete(box.dataset.optEnabled);
      });
    }
    for (const input of root.querySelectorAll("[data-opt-field]")) {
      input.addEventListener("input", () => {
        draft.discounts[input.dataset.optStore][input.dataset.optField] = input.value;
      });
    }
    for (const details of root.querySelectorAll("[data-opt-details]")) {
      details.addEventListener("toggle", () => {
        if (details.open) draft.expanded.add(details.dataset.optDetails);
        else draft.expanded.delete(details.dataset.optDetails);
      });
    }
  }

  _findWatch(retailer, productId) {
    return (this._state?.watches || []).find(
      (w) => w.retailer === retailer && w.product_id === productId
    );
  }

  _watchToggleMarkup(retailer, productId, name, query, tag = "button", extra = "") {
    if (!productId) return "";
    const watch = this._findWatch(retailer, productId);
    const attrs = [
      extra,
      `data-watch-retailer="${escapeHtml(retailer)}"`,
      `data-watch-product="${escapeHtml(productId)}"`,
      `data-watch-name="${escapeHtml(name)}"`,
      `data-watch-query="${escapeHtml(query || name)}"`,
      watch ? `data-watch-id="${escapeHtml(watch.watch_id)}"` : "",
    ].filter(Boolean).join(" ");
    const type = tag === "button" ? ' type="button"' : ' role="button"';
    return `<${tag}${type} class="watch-btn ${watch ? "watching" : ""}" title="${watch ? "Stop watching" : "Watch for deals"}" ${attrs}>${watch ? "★" : "☆"}</${tag}>`;
  }

  async _toggleWatch(data) {
    if (data.watchId) {
      await this._callWs("au_grocery_compare/remove_watch", { watch_id: data.watchId });
      return;
    }
    await this._callWs("au_grocery_compare/add_watch", {
      retailer: data.watchRetailer,
      name: data.watchName,
      product_id: data.watchProduct,
      query: data.watchQuery,
    });
  }

  async _handleCheckDeals() {
    this._checkingDeals = true;
    this._render();
    await this._callWs("au_grocery_compare/check_deals");
    this._checkingDeals = false;
    this._render();
  }

  _dealOnList(watch) {
    const productId = watch.product?.product_id;
    return (this._state?.items || []).some(
      (item) => !item.bought && item.matches?.[watch.retailer]?.product_id === productId
    );
  }

  _renderDeals(state) {
    const watches = state.watches || [];
    if (!watches.length) return "";
    const live = watches.filter((w) => w.on_deal && w.product && w.deal);
    const rows = live.map((watch) => {
      const meta = STORE_META[watch.retailer] || { short: watch.retailer, accent: "#666" };
      const { product, deal } = watch;
      const pct = Number(product.applied_discount_pct || 0);
      const now = deal.price_aud * (1 - pct / 100);
      const thumb = product.image_url
        ? `<img class="suggest-img" src="${escapeHtml(product.image_url)}" alt="" loading="lazy" />`
        : `<span class="suggest-img"></span>`;
      const ends = deal.ends_at ? `Until ${escapeHtml(shortDate(deal.ends_at))}` : "";
      const sub = [escapeHtml(meta.short), ends].filter(Boolean).join(" · ");
      const onList = this._dealOnList(watch);
      return `
        <div class="deal-row" style="--row-accent:${meta.accent}">
          <span class="suggest-thumb">${thumb}<span class="store-dot" style="background:${meta.accent}"></span></span>
          <div class="row-main">
            <div class="row-title-line">
              <span class="item-name">${escapeHtml(product.name)}</span>
              <span class="special-badge">${escapeHtml(dealLabel(deal))}</span>
            </div>
            <div class="row-sub">${sub}</div>
          </div>
          <div class="deal-price">${formatAud(now)} <span class="was-price">${formatAud(deal.was_price_aud)}</span> <span class="discount-pill">−${Math.round(deal.percent_off)}%</span></div>
          ${
            onList
              ? `<span class="deal-on-list">✓</span>`
              : `<button type="button" class="deal-add" data-deal-add="${escapeHtml(watch.watch_id)}">Add</button>`
          }
        </div>`;
    }).join("");
    const chips = watches.map((watch) => {
      const meta = STORE_META[watch.retailer] || { short: watch.retailer, accent: "#666" };
      return `<span class="watch-chip"><span class="store-dot" style="background:${meta.accent}"></span>${escapeHtml(watch.name)}<button type="button" class="chip-x" title="Stop watching" data-unwatch="${escapeHtml(watch.watch_id)}">✕</button></span>`;
    }).join("");
    return `
      <div class="deals">
        <div class="deals-head">
          <span class="deals-title">Deals now</span>
          <span class="pill-count">${live.length}</span>
          ${!this._canEditStoreOptions() ? "" : `<button type="button" id="btn-check-deals" class="icon-btn ${this._checkingDeals ? "spin" : ""}" title="Check deals">↻</button>`}
        </div>
        ${rows}
        <details class="watching"><summary>Watching (${watches.length})</summary><div class="watch-chips">${chips}</div></details>
      </div>`;
  }

  async _handleRefresh() {
    this._refreshing = true;
    this._render();
    await this._callWs("au_grocery_compare/refresh", { force: true });
    this._refreshing = false;
    this._render();
  }

  async _handleToggleBought(uid, bought, boughtStore = null) {
    await this._callWs("au_grocery_compare/toggle_bought", {
      uid,
      bought,
      bought_store: boughtStore,
    });
  }

  async _handleQuantityDelta(uid, currentQty, delta) {
    const nextQty = Math.max(1, Math.min(99, Number(currentQty || 1) + delta));
    if (nextQty === currentQty) return;
    await this._callWs("au_grocery_compare/update_item", { uid, quantity: nextQty });
  }

  async _handleStoreOverride(uid, store) {
    await this._callWs("au_grocery_compare/update_item", {
      uid,
      selected_store: store,
    });
  }

  async _handleRemoveItem(uid) {
    await this._callWs("au_grocery_compare/remove_item", { uid });
  }

  async _handleClearBought() {
    const store = this._storeFilter === "all" ? null : this._storeFilter;
    await this._callWs("au_grocery_compare/clear_bought", { store });
  }

  async _handleSelectCandidate(uid, retailer, productId, pin) {
    await this._callWs("au_grocery_compare/select_candidate", {
      uid,
      retailer,
      product_id: productId,
      pin,
    });
    this._swapSheet = null;
    this._render();
  }

  async _handleUnpin(normalizedQuery, retailer) {
    await this._callWs("au_grocery_compare/unpin_match", {
      normalized_query: normalizedQuery,
      retailer,
    });
    this._render();
  }

  _bindEvents() {
    const root = this.shadowRoot;
    if (!root) return;

    const form = root.querySelector("#quick-add-form");
    if (form) {
      form.addEventListener("submit", (e) => {
        e.preventDefault();
        this._handleAddItem();
      });
    }

    const input = root.querySelector("#quick-add-input");
    if (input) {
      input.addEventListener("input", (e) => this._onQuickAddInput(e.target.value));
      input.addEventListener("keydown", (e) => {
        if (e.key === "Escape") {
          this._dismissSuggestions();
        } else if (e.key === "ArrowDown" && this._suggest) {
          const total = this._suggestOptionCount();
          if (total > 0) {
            e.preventDefault();
            this._suggestActiveIndex = (this._suggestActiveIndex + 1) % total;
            this._paintSuggestions();
          }
        } else if (e.key === "ArrowUp" && this._suggest) {
          const total = this._suggestOptionCount();
          if (total > 0) {
            e.preventDefault();
            this._suggestActiveIndex =
              this._suggestActiveIndex <= 0 ? total - 1 : this._suggestActiveIndex - 1;
            this._paintSuggestions();
          }
        } else if (e.key === "Enter" && this._suggest && this._suggestActiveIndex >= 0) {
          e.preventDefault();
          if (this._suggestActiveIndex < this._suggest.items.length) {
            this._pickSuggestion(this._suggestActiveIndex);
          } else {
            this._handleAddItem();
          }
        }
      });
    }

    const suggestBox = root.querySelector("#suggest-box");
    if (suggestBox) this._bindSuggestions(suggestBox);
    this._bindStoreOptions(root);

    for (const btn of root.querySelectorAll("[data-watch-product]")) {
      if ("watchSuggest" in btn.dataset) continue;
      btn.addEventListener("click", () => this._toggleWatch(btn.dataset));
    }
    for (const btn of root.querySelectorAll("[data-unwatch]")) {
      btn.addEventListener("click", () =>
        this._callWs("au_grocery_compare/remove_watch", { watch_id: btn.dataset.unwatch })
      );
    }
    for (const btn of root.querySelectorAll("[data-deal-add]")) {
      btn.addEventListener("click", () => {
        const watch = (this._state?.watches || []).find((w) => w.watch_id === btn.dataset.dealAdd);
        if (!watch?.product) return;
        this._addItem({
          name: watch.product.name,
          suggestion: { retailer: watch.retailer, product_id: watch.product.product_id },
        });
      });
    }
    const checkDeals = root.querySelector("#btn-check-deals");
    if (checkDeals) checkDeals.addEventListener("click", () => this._handleCheckDeals());

    const refreshBtn = root.querySelector("#btn-refresh");
    if (refreshBtn) {
      refreshBtn.addEventListener("click", () => this._handleRefresh());
    }

    const healthBtn = root.querySelector("#btn-health");
    if (healthBtn) {
      healthBtn.addEventListener("click", () => {
        this._healthOpen = !this._healthOpen;
        this._render();
      });
    }

    for (const button of root.querySelectorAll("[data-voucher-action]")) {
      button.addEventListener("click", () => {
        const { voucherAction, retailer, nextValue } = button.dataset;
        const value = nextValue === "true";
        if (voucherAction === "apply") {
          this._callWs("au_grocery_compare/set_monthly_discount_trip", { retailer, apply: value });
        } else {
          this._callWs("au_grocery_compare/mark_monthly_discount_used", { retailer, used: value });
        }
      });
    }

    for (const tabBtn of root.querySelectorAll("[data-tab]")) {
      tabBtn.addEventListener("click", () => {
        this._activeTab = tabBtn.dataset.tab;
        this._render();
      });
    }

    for (const pill of root.querySelectorAll("[data-store-filter]")) {
      pill.addEventListener("click", () => {
        this._storeFilter = pill.dataset.storeFilter;
        this._render();
      });
    }

    for (const btn of root.querySelectorAll("[data-toggle-bought]")) {
      btn.addEventListener("click", () => {
        const uid = btn.dataset.toggleBought;
        const nextBought = btn.dataset.nextBought === "true";
        const store = btn.dataset.boughtStore || null;
        this._handleToggleBought(uid, nextBought, store);
      });
    }

    for (const btn of root.querySelectorAll("[data-qty-uid]")) {
      btn.addEventListener("click", () => {
        this._handleQuantityDelta(
          btn.dataset.qtyUid,
          Number(btn.dataset.qtyCurrent),
          Number(btn.dataset.qtyDelta)
        );
      });
    }

    for (const btn of root.querySelectorAll("[data-remove-uid]")) {
      btn.addEventListener("click", () => {
        this._handleRemoveItem(btn.dataset.removeUid);
      });
    }

    const toggleBoughtSection = root.querySelector("#btn-toggle-in-basket");
    if (toggleBoughtSection) {
      toggleBoughtSection.addEventListener("click", () => {
        this._boughtExpanded = !this._boughtExpanded;
        this._render();
      });
    }

    const clearBoughtBtn = root.querySelector("#btn-clear-bought");
    if (clearBoughtBtn) {
      clearBoughtBtn.addEventListener("click", () => this._handleClearBought());
    }

    for (const btn of root.querySelectorAll("[data-override-uid]")) {
      btn.addEventListener("click", () => {
        const uid = btn.dataset.overrideUid;
        const store = btn.dataset.overrideStore;
        this._handleStoreOverride(uid, store === "auto" ? "" : store);
      });
    }

    for (const btn of root.querySelectorAll("[data-open-swap-uid]")) {
      btn.addEventListener("click", () => {
        this._swapSheet = {
          uid: btn.dataset.openSwapUid,
          retailer: btn.dataset.openSwapRetailer,
        };
        this._render();
      });
    }

    for (const btn of root.querySelectorAll("[data-swap-store]")) {
      btn.addEventListener("click", () => {
        if (!this._swapSheet) return;
        this._swapSheet = {
          uid: this._swapSheet.uid,
          retailer: btn.dataset.swapStore,
        };
        this._render();
      });
    }

    const backdrop = root.querySelector("#sheet-backdrop");
    if (backdrop) {
      backdrop.addEventListener("click", (e) => {
        if (e.target === backdrop) {
          this._swapSheet = null;
          this._render();
        }
      });
    }

    const closeSheetBtn = root.querySelector("#btn-close-sheet");
    if (closeSheetBtn) {
      closeSheetBtn.addEventListener("click", () => {
        this._swapSheet = null;
        this._render();
      });
    }

    for (const btn of root.querySelectorAll("[data-pick-candidate]")) {
      btn.addEventListener("click", () => {
        this._handleSelectCandidate(
          btn.dataset.pickUid,
          btn.dataset.pickRetailer,
          btn.dataset.pickCandidate,
          btn.dataset.pickPin === "true"
        );
      });
    }

    const unpinBtn = root.querySelector("[data-unpin-query]");
    if (unpinBtn) {
      unpinBtn.addEventListener("click", () => {
        this._handleUnpin(unpinBtn.dataset.unpinQuery, unpinBtn.dataset.unpinRetailer);
      });
    }
  }

  _renderProviderPopover(state) {
    if (!this._healthOpen) return "";
    const health = state.provider_health || {};
    const rows = ALL_STORE_IDS.map((id) => {
      const meta = STORE_META[id];
      const h = health[id] || { status: "ok", source: "direct", pricing_scope: "postcode" };
      const scopeChip = h.pricing_scope
        ? `<span class="meta-chip">${escapeHtml(h.pricing_scope)}</span>`
        : "";
      const errHtml = h.last_error
        ? `<div class="health-err">${escapeHtml(h.last_error)}</div>`
        : "";
      const src = h.source || "direct";
      const srcCls = src === "apify" ? "meta-chip meta-chip-apify" : "meta-chip";
      return `
        <div class="health-row">
          <div class="health-left">
            <span class="store-dot" style="background:${meta.accent}"></span>
            <strong>${meta.label}</strong>
            <span class="${srcCls}">${escapeHtml(src)}</span>
            ${scopeChip}
          </div>
          <span class="status-tag status-${escapeHtml(h.status || "ok")}">${escapeHtml(
        h.status || "ok"
      )}</span>
          ${errHtml}
        </div>
      `;
    }).join("");

    const vouchers = Object.entries(state.summary?.monthly_opportunities || {}).map(([id, voucher]) => `
      <div class="health-row">
        <div class="health-left">
          <strong>${STORE_META[id].label} ${Number(voucher.discount_pct)}% voucher</strong>
          <span class="voucher-detail">
            ${voucher.used_this_period ? "Used" : voucher.applied_for_trip ? "Applied for this trip" : "Available"}
            · Resets ${escapeHtml(voucher.resets_on)}
          </span>
        </div>
        <div class="voucher-actions">${this._renderVoucherButtons(id, voucher)}</div>
      </div>
    `).join("");

    return `
      <div class="health-popover">
        <div class="health-title">Provider Health · Postcode ${escapeHtml(state.postcode)}</div>
        ${rows}
        ${vouchers}
      </div>
    `;
  }

  _renderVoucherButtons(retailer, voucher) {
    const applied = Boolean(voucher.applied_for_trip);
    return `${voucher.used_this_period ? "" : `
      <button type="button" class="voucher-btn" data-voucher-action="apply"
        data-retailer="${escapeHtml(retailer)}" data-next-value="${!applied}"
        aria-pressed="${applied}" aria-label="Apply for this trip">${applied ? "Remove from trip" : "Apply for this trip"}</button>`}
      <button type="button" class="voucher-btn" data-voucher-action="used"
        data-retailer="${escapeHtml(retailer)}" data-next-value="${!voucher.used_this_period}">
        ${voucher.used_this_period ? "Undo used" : "Mark used"}
      </button>`;
  }

  _renderMonthlyOpportunity(state) {
    const summary = state.summary || {};
    const opportunities = summary.monthly_opportunities || {};
    const retailer = summary.recommended_retailer;
    const voucher = opportunities[retailer];
    if (voucher?.recommended) {
      const store = STORE_META[retailer];
      const beatsSplit = Number(voucher.beats_split_by_aud);
      const matchedAll = voucher.matched_items === summary.total_active_items;
      const comparison = beatsSplit === 0 ? "same price as splitting"
        : `${formatAud(Math.abs(beatsSplit))} ${beatsSplit > 0 ? "cheaper" : "more"} than splitting`;
      return `<div class="voucher-banner">
        <div><strong>Big-list opportunity</strong> · Use ${store.label} ${Number(voucher.discount_pct)}% monthly voucher
          and save ${formatAud(voucher.estimated_savings_aud)}.
          <span class="voucher-detail">${matchedAll ? `All at ${store.label}` : "For matched items"} · ${comparison}</span>
        </div>
        <div class="voucher-actions">${this._renderVoucherButtons(retailer, voucher)}</div>
      </div>`;
    }

    const hold = Object.entries(opportunities).find(([, offer]) =>
      offer.below_threshold && !offer.applied_for_trip && !offer.used_this_period
    );
    if (!hold || !summary.total_active_items) return "";
    const [id, offer] = hold;
    return `<div class="voucher-hint">Save ${STORE_META[id].label} ${Number(offer.discount_pct)}% monthly voucher
      for a ${formatAud(offer.min_basket_aud).replace(/\.00$/, "")}+ shop</div>`;
  }

  _renderSummaryStrip(state) {
    const summary = state.summary || {};
    const enabled = state.enabled_stores || ALL_STORE_IDS;
    const activeCount = Number(summary.total_active_items || 0);
    const unmatchedCount = Number(summary.unmatched_count || 0);
    const hasAnyMatch =
      activeCount > 0 &&
      unmatchedCount < activeCount &&
      summary.split_total_aud !== null &&
      summary.split_total_aud !== undefined;
    const splitDisplay =
      activeCount === 0
        ? formatAud(0)
        : hasAnyMatch
        ? formatAud(summary.split_total_aud)
        : "—";
    const savings =
      summary.potential_savings_aud !== null && summary.potential_savings_aud !== undefined
        ? Number(summary.potential_savings_aud)
        : null;
    const bestSingle = summary.best_single_store
      ? STORE_META[summary.best_single_store]?.short || summary.best_single_store
      : null;
    const bestSingleTotal = summary.store_totals_aud?.[summary.best_single_store];
    const singleStoreSavings = summary.best_single_store_complete && bestSingleTotal != null
      ? Number(summary.split_total_aud) - Number(bestSingleTotal)
      : 0;

    let savingsBadge;
    if (activeCount === 0) {
      savingsBadge = `<span class="save-pill save-neutral">List empty</span>`;
    } else if (!hasAnyMatch) {
      savingsBadge = `<span class="save-pill save-neutral">No prices matched</span>`;
    } else if (singleStoreSavings > 0.009) {
      savingsBadge = `<span class="save-pill">Save ${formatAud(singleStoreSavings)} all at ${escapeHtml(bestSingle)}</span>`;
    } else if (savings !== null && savings > 0.009) {
      savingsBadge = `<span class="save-pill">Save ${formatAud(savings)}${
        bestSingle ? ` vs ${escapeHtml(bestSingle)}` : ""
      }</span>`;
    } else {
      savingsBadge = `<span class="save-pill save-neutral">Best price matched</span>`;
    }

    const storeTiles = enabled
      .map((id) => {
        const meta = STORE_META[id] || { label: id, short: id, accent: "#666" };
        const rawTotal = summary.store_totals_aud?.[id];
        const matched = Number(summary.store_matched_counts?.[id] ?? 0);
        const hasStorePrice =
          activeCount === 0
            ? rawTotal !== null && rawTotal !== undefined
            : matched > 0 && rawTotal !== null && rawTotal !== undefined;
        const priceDisplay = hasStorePrice ? formatAud(rawTotal) : "—";
        const isBest = matched > 0 && summary.best_single_store === id;
        return `
          <div class="store-summary-tile ${isBest ? "tile-best" : ""}" style="--store-accent:${meta.accent}">
            <div class="tile-head">
              <span class="store-dot" style="background:${meta.accent}"></span>
              <span>${meta.short}</span>
            </div>
            <div class="tile-price">${priceDisplay}</div>
            <div class="tile-sub">${matched}/${activeCount} matched</div>
          </div>
        `;
      })
      .join("");

    return `
      <div class="summary-strip">
        <div class="split-hero">
          <div class="hero-label">Split Basket</div>
          <div class="hero-price">${splitDisplay}</div>
          ${savingsBadge}
        </div>
        <div class="store-tiles">${storeTiles}</div>
      </div>
    `;
  }

  _renderShopView(state) {
    const items = state.items || [];
    const enabled = state.enabled_stores || ALL_STORE_IDS;

    const filterPills = [
      { id: "all", label: "All", accent: "var(--primary-color, #03a9f4)" },
      ...enabled.map((id) => STORE_META[id] || { id, label: id, accent: "#666" }),
    ]
      .map((f) => {
        const count = items.filter((it) => {
          if (it.bought) return false;
          const st = itemEffectiveStore(it);
          return f.id === "all" || st === f.id;
        }).length;
        const active = this._storeFilter === f.id ? "active" : "";
        return `
          <button type="button" class="filter-pill ${active}" data-store-filter="${f.id}" style="--pill-accent:${f.accent}">
            ${f.id !== "all" ? `<span class="store-dot" style="background:${f.accent}"></span>` : ""}
            <span>${escapeHtml(f.label)}</span>
            <span class="pill-count">${count}</span>
          </button>
        `;
      })
      .join("");

    const tripRates = state.summary?.trip_discount_rates || {};
    const progress = computeShopProgress(items, this._storeFilter, tripRates);
    const pct = progress.totalCount > 0 ? Math.round((progress.boughtCount / progress.totalCount) * 100) : 0;
    const trolleyText =
      progress.boughtCount > 0 && progress.boughtMatchedCount === 0
        ? "—"
        : formatAud(progress.inTrolleyAud);
    const leftText =
      progress.leftCount > 0 && progress.leftMatchedCount === 0
        ? "—"
        : formatAud(progress.leftAud);

    const filtered = items.filter((item) => {
      if (this._storeFilter === "all") return true;
      return itemEffectiveStore(item) === this._storeFilter;
    });
    const remaining = filtered.filter((i) => !i.bought);
    const bought = filtered.filter((i) => i.bought);

    const remainingHtml = remaining.length
      ? remaining.map((item) => this._renderShopRow(item, false, enabled, tripRates, state)).join("")
      : `<div class="empty-state">${
          items.length === 0
            ? "Add your first grocery item above to compare Woolworths, Coles, and ALDI prices."
            : "All items for this store are in your basket."
        }</div>`;

    const boughtSection = bought.length
      ? `
        <div class="in-basket-section">
          <div class="in-basket-header">
            <button type="button" id="btn-toggle-in-basket" class="collapse-btn">
              <span>${this._boughtExpanded ? "▾" : "▸"} In Basket (${bought.length})</span>
            </button>
            <button type="button" id="btn-clear-bought" class="clear-bought-btn">
              Clear bought${this._storeFilter !== "all" ? ` (${STORE_META[this._storeFilter]?.short || this._storeFilter})` : ""}
            </button>
          </div>
          ${
            this._boughtExpanded
              ? `<div class="in-basket-list">${bought
                  .map((item) => this._renderShopRow(item, true, enabled, tripRates, state))
                  .join("")}</div>`
              : ""
          }
        </div>
      `
      : "";

    return `
      <div class="shop-view">
        ${this._renderDeals(state)}
        <div class="filter-bar">${filterPills}</div>
        <div class="progress-card">
          <div class="progress-text">
            <strong>${progress.boughtCount} / ${progress.totalCount} in basket</strong>
            <span>· ${trolleyText} in trolley · ${leftText} left</span>
          </div>
          <div class="progress-track"><div class="progress-fill" style="width:${pct}%"></div></div>
        </div>
        <div class="shop-list">${remainingHtml}</div>
        ${boughtSection}
      </div>
    `;
  }

  _formatStoreNames(storeIds) {
    return storeIds.map((id) => STORE_META[id]?.label || id).join(", ");
  }

  _missingStoreStatus(item, storeId, state) {
    const meta = STORE_META[storeId] || { label: storeId, short: storeId };
    if ((item.searching_stores || []).includes(storeId)) {
      return {
        label: "Checking…",
        cls: "missing-checking",
        detail: `Checking ${meta.label} now…`,
      };
    }
    const health = state?.provider_health?.[storeId];
    if (health?.status === "blocked") {
      return {
        label: "Blocked (configure Apify/REST)",
        cls: "missing-blocked",
        detail:
          health.last_error ||
          `${meta.label} blocked direct lookup — configure Apify or Custom REST in Options Flow.`,
      };
    }
    if (health?.status === "rate_limited") {
      return {
        label: "Temporarily rate-limited",
        cls: "missing-warn",
        detail:
          health.last_error ||
          `${meta.label} is temporarily rate-limited — try refreshing shortly.`,
      };
    }
    if (health?.status === "auth_error") {
      return {
        label: "Provider auth error",
        cls: "missing-blocked",
        detail: health.last_error || "Check your Apify or Custom REST token in Options Flow.",
      };
    }
    if (health?.status === "quota_exceeded") {
      return {
        label: "Provider quota reached",
        cls: "missing-blocked",
        detail: health.last_error || "Provider credit limit reached.",
      };
    }
    if (health?.status === "error") {
      return {
        label: "Lookup error",
        cls: "missing-warn",
        detail: health.last_error || "Temporary lookup error — try refreshing.",
      };
    }
    if (health?.status === "unchecked") {
      return {
        label: "Not checked yet",
        cls: "missing-muted",
        detail: `Tap refresh to check ${meta.label}.`,
      };
    }
    return {
      label: "No match found",
      cls: "missing-muted",
      detail: `No matching products found at ${meta.label} for "${item.search_query || item.name}".`,
    };
  }

  _renderShopRow(item, isBought, enabled, tripRates, state) {
    const store = itemEffectiveStore(item);
    const meta = store ? STORE_META[store] : null;
    const cand = store && item.matches ? item.matches[store] : null;
    const qty = Math.max(1, Number(item.quantity || 1));
    const voucherRate = tripRates[store] || 0;
    const linePrice = priceMarkup(cand, qty, voucherRate);
    const unitText = cand ? unitPriceText(cand, voucherRate) : "";
    const special = getSpecialLabel(cand);
    const isPinned = store && item.pinned && item.pinned[store];
    const swapStore = store || enabled[0] || "woolworths";
    const searching = !isBought
      ? (item.searching_stores || []).filter((s) => enabled.includes(s))
      : [];
    const isChecking = searching.length > 0;

    let subText = "";
    if (cand) {
      const sameTitle =
        cand.name.trim().toLowerCase() === String(item.name || "").trim().toLowerCase();
      const parts = sameTitle
        ? [
            cand.pack_size_text &&
            !String(item.name || "")
              .toLowerCase()
              .includes(cand.pack_size_text.toLowerCase())
              ? cand.pack_size_text
              : "",
            unitText,
            cand.shipping_note ? "+ delivery" : "",
            cand.prime_note ? "Prime" : "",
            cand.source === "cache" ? "Cached" : "",
          ]
        : [cand.name, unitText, cand.shipping_note ? "+ delivery" : "", cand.prime_note ? "Prime" : "", cand.source === "cache" ? "Cached" : ""];
      subText = parts.filter(Boolean).map(escapeHtml).join(" · ");
    } else if (isChecking) {
      subText = `Checking ${escapeHtml(this._formatStoreNames(searching))}…`;
    } else {
      const allBlocked =
        enabled.length > 0 &&
        enabled.every((sid) => state?.provider_health?.[sid]?.status === "blocked");
      subText = allBlocked
        ? "Enabled stores blocked — tap status or refresh"
        : "No match found — tap swap or refresh";
    }

    let compareHintHtml = "";
    if (!isBought && cand && (enabled.length > 1 || isChecking)) {
      const matchedCount = enabled.filter((sid) => Boolean(item.matches?.[sid])).length;
      let hintText = "";
      if (isChecking) {
        hintText = `${matchedCount}/${enabled.length} stores · Checking ${this._formatStoreNames(searching)}…`;
      } else {
        const runner = computeRunnerUpDelta(item, store, enabled, tripRates);
        if (runner) {
          const rMeta = STORE_META[runner.runnerUp] || { short: runner.runnerUp };
          const rPrice = formatAud(
            effectivePackPrice(item.matches[runner.runnerUp], tripRates[runner.runnerUp]) * qty
          );
          const diffText =
            runner.diffAud > 0
              ? `+${formatAud(runner.diffAud)}`
              : runner.diffAud < 0
              ? `−${formatAud(Math.abs(runner.diffAud))}`
              : "same";
          hintText = `${matchedCount}/${enabled.length} stores · ${rMeta.short} ${rPrice} (${diffText})`;
        } else {
          const blockedOthers = enabled.filter(
            (sid) => sid !== store && state?.provider_health?.[sid]?.status === "blocked"
          );
          const blockedText = blockedOthers.length
            ? `${blockedOthers.map((sid) => STORE_META[sid]?.short || sid).join(", ")} blocked`
            : "no other match";
          hintText = `${matchedCount}/${enabled.length} stores · ${blockedText}`;
        }
      }
      compareHintHtml = `
        <button
          type="button"
          class="row-compare-hint ${isChecking ? "hint-checking" : ""}"
          data-open-swap-uid="${escapeHtml(item.uid)}"
          data-open-swap-retailer="${escapeHtml(swapStore)}"
        >${escapeHtml(hintText)}</button>
      `;
    }

    return `
      <div class="shop-row ${isBought ? "row-bought" : ""}" style="--row-accent:${meta ? meta.accent : "var(--divider-color)"}">
        <button
          type="button"
          class="touch-check ${isBought ? "checked" : ""}"
          aria-label="${isBought ? "Undo bought" : "Mark bought"}"
          data-toggle-bought="${escapeHtml(item.uid)}"
          data-next-bought="${isBought ? "false" : "true"}"
          data-bought-store="${escapeHtml(store || "")}"
        >
          <span class="check-circle">${isBought ? "✓" : ""}</span>
        </button>

        <div class="row-main">
          <div class="row-title-line">
            <span class="item-name">${escapeHtml(item.name)}</span>
            ${
              meta
                ? `<span class="store-badge" style="background:${meta.soft};color:${meta.accent}">${meta.short}</span>`
                : isChecking
                ? `<span class="store-badge badge-checking">Checking…</span>`
                : `<span class="store-badge badge-unmatched">Unmatched</span>`
            }
            ${special ? `<span class="special-badge">${special}</span>` : ""}
            ${isPinned ? `<span class="pin-badge" title="Pinned SKU">PIN</span>` : ""}
          </div>
          ${subText ? `<div class="row-sub">${subText}</div>` : ""}
          ${!isBought ? historyMarkup(item.history?.[store]) : ""}
          ${compareHintHtml}
        </div>

        <div class="row-right">
          <div class="row-price">${linePrice}</div>
          ${
            !isBought
              ? `
            <div class="row-actions">
              <div class="qty-stepper">
                <button type="button" class="mini-btn" data-qty-uid="${escapeHtml(item.uid)}" data-qty-current="${qty}" data-qty-delta="-1">−</button>
                <span class="qty-val">${qty}</span>
                <button type="button" class="mini-btn" data-qty-uid="${escapeHtml(item.uid)}" data-qty-current="${qty}" data-qty-delta="1">+</button>
              </div>
              ${cand ? this._watchToggleMarkup(store, cand.product_id, cand.name, item.search_query || item.name) : ""}
              <button
                type="button"
                class="icon-btn"
                title="Swap or pin product"
                data-open-swap-uid="${escapeHtml(item.uid)}"
                data-open-swap-retailer="${escapeHtml(swapStore)}"
              >⇄</button>
              <button type="button" class="icon-btn icon-danger" title="Remove item" data-remove-uid="${escapeHtml(item.uid)}">✕</button>
            </div>
          `
              : `<span class="undo-hint">Tap ✓ to undo</span>`
          }
        </div>
      </div>
    `;
  }

  _renderByStoreView(state) {
    const activeItems = (state.items || []).filter((i) => !i.bought);
    const enabled = state.enabled_stores || ALL_STORE_IDS;
    const tripRates = state.summary?.trip_discount_rates || {};

    if (!activeItems.length) {
      return `<div class="empty-state">No active items to plan. Add groceries above to group them by cheapest store.</div>`;
    }

    const buckets = new Map();
    for (const id of enabled) buckets.set(id, []);
    buckets.set("unmatched", []);

    for (const item of activeItems) {
      const store = itemEffectiveStore(item);
      if (store && buckets.has(store)) {
        buckets.get(store).push(item);
      } else {
        buckets.get("unmatched").push(item);
      }
    }

    const sections = [];
    for (const [bucketId, list] of buckets.entries()) {
      if (!list.length) continue;
      const isUnmatched = bucketId === "unmatched";
      const meta = isUnmatched
        ? { label: "Unmatched", accent: "#757575", soft: "rgba(128,128,128,0.14)" }
        : STORE_META[bucketId] || { label: bucketId, accent: "#666", soft: "rgba(100,100,100,0.14)" };

      const subtotal = list.reduce((acc, item) => {
        const cand = !isUnmatched && item.matches ? item.matches[bucketId] : null;
        return acc + (cand ? effectivePackPrice(cand, tripRates[bucketId]) * Math.max(1, Number(item.quantity || 1)) : 0);
      }, 0);

      const rowsHtml = list
        .map((item) => {
          const cand = !isUnmatched && item.matches ? item.matches[bucketId] : null;
          const qty = Math.max(1, Number(item.quantity || 1));
          const delta = !isUnmatched ? computeRunnerUpDelta(item, bucketId, enabled, tripRates) : null;
          const unitText = cand ? unitPriceText(cand, tripRates[bucketId]) : "";
          const deltaHtml =
            delta && delta.diffAud > 0
              ? `<span class="delta-chip">−${formatAud(delta.diffAud)} vs ${escapeHtml(
                  STORE_META[delta.runnerUp]?.label || delta.runnerUp
                )}</span>`
              : delta && delta.diffAud < 0
              ? `<span class="delta-chip delta-over">+${formatAud(Math.abs(delta.diffAud))} vs ${escapeHtml(
                  STORE_META[delta.runnerUp]?.label || delta.runnerUp
                )}</span>`
              : "";

          const overridePills = enabled
            .map((sid) => {
              const sMeta = STORE_META[sid];
              const hasMatch = Boolean(item.matches?.[sid]);
              const isCurrent = bucketId === sid;
              return `
                <button
                  type="button"
                  class="override-pill ${isCurrent ? "current" : ""}"
                  style="--pill-accent:${sMeta.accent}"
                  data-override-uid="${escapeHtml(item.uid)}"
                  data-override-store="${sid}"
                  ${!hasMatch && !isCurrent ? 'title="No online match yet"' : ""}
                >${sMeta.short}${hasMatch ? ` ${formatAud(effectivePackPrice(item.matches[sid], tripRates[sid]) * qty)}` : ""}</button>
              `;
            })
            .join("");

          const autoReset = item.manual_store_override
            ? `<button type="button" class="override-pill" data-override-uid="${escapeHtml(
                item.uid
              )}" data-override-store="auto">Auto</button>`
            : "";

          return `
            <div class="plan-row">
              <div class="plan-top">
                <div>
                  <div class="item-name">${escapeHtml(item.name)}${qty > 1 ? ` ×${qty}` : ""}</div>
                  <div class="row-sub">${
                    cand
                      ? `${escapeHtml(cand.name)}${
                          unitText ? ` · ${escapeHtml(unitText)}` : ""
                        }`
                      : item.searching_stores?.length
                      ? `Checking ${escapeHtml(this._formatStoreNames(item.searching_stores))}…`
                      : "No match found"
                  }</div>
                </div>
                <div class="plan-price-col">
                  <div class="row-price">${priceMarkup(cand, qty, tripRates[bucketId])}</div>
                  ${deltaHtml}
                </div>
              </div>
              <div class="override-bar">
                <span class="override-label">Buy at:</span>
                ${overridePills}
                ${autoReset}
              </div>
            </div>
          `;
        })
        .join("");

      sections.push(`
        <div class="bucket-card" style="--bucket-accent:${meta.accent}">
          <div class="bucket-header">
            <div class="bucket-title">
              <span class="store-dot" style="background:${meta.accent}"></span>
              <strong>${escapeHtml(meta.label)}</strong>
              <span class="pill-count">${list.length}</span>
            </div>
            <div class="bucket-subtotal">${isUnmatched ? "—" : formatAud(subtotal)}</div>
          </div>
          <div class="bucket-rows">${rowsHtml}</div>
        </div>
      `);
    }

    return `<div class="by-store-view">${sections.join("")}</div>`;
  }

  _renderCompareView(state) {
    const activeItems = (state.items || []).filter((i) => !i.bought);
    const enabled = state.enabled_stores || ALL_STORE_IDS;
    const rates = state.summary?.single_store_discount_rates || {};
    const winnerLabel = Object.keys(rates).length ? "Planned" : "Best";

    if (!activeItems.length) {
      return `<div class="empty-state">Add items to compare side-by-side prices across Woolworths, Coles, and ALDI.</div>`;
    }

    const cards = activeItems
      .map((item) => {
        const qty = Math.max(1, Number(item.quantity || 1));
        const winner = itemEffectiveStore(item);
        const cells = enabled
          .map((storeId) => {
            const meta = STORE_META[storeId];
            const cand = item.matches?.[storeId] || null;
            const isWin = winner === storeId && Boolean(cand);
            const isPinned = Boolean(item.pinned?.[storeId]);
            const special = getSpecialLabel(cand);

            if (!cand) {
              const missing = this._missingStoreStatus(item, storeId, state);
              return `
                <button
                  type="button"
                  class="compare-cell cell-empty"
                  data-open-swap-uid="${escapeHtml(item.uid)}"
                  data-open-swap-retailer="${storeId}"
                >
                  <div class="cell-store"><span class="store-dot" style="background:${meta.accent}"></span>${meta.short}</div>
                  <div class="cell-missing ${missing.cls}">${escapeHtml(missing.label)}</div>
                </button>
              `;
            }

            return `
              <button
                type="button"
                class="compare-cell ${isWin ? "cell-winner" : ""}"
                style="--cell-accent:${meta.accent};--cell-soft:${meta.soft}"
                data-open-swap-uid="${escapeHtml(item.uid)}"
                data-open-swap-retailer="${storeId}"
              >
                <div class="cell-store">
                  <span><span class="store-dot" style="background:${meta.accent}"></span>${meta.short}</span>
                  ${isPinned ? `<span class="pin-badge">PIN</span>` : ""}
                </div>
                <div class="cell-price">
                  ${priceMarkup(cand, 1, rates[storeId], true)}
                </div>
                <div class="cell-unit">${escapeHtml(unitPriceText(cand, rates[storeId]) || cand.pack_size_text || "")}</div>
                <div class="cell-name">${escapeHtml(cand.name)}</div>
                <div class="cell-badges">
                  ${special ? `<span class="special-badge">${special}</span>` : ""}
                  ${cand.source === "cache" ? `<span class="cache-badge">Cached</span>` : ""}
                  ${cand.shipping_note ? `<span class="cache-badge" title="${escapeHtml(cand.shipping_note)}">+ delivery</span>` : ""}
                  ${cand.prime_note ? `<span class="cache-badge" title="${escapeHtml(cand.prime_note)}">Prime</span>` : ""}
                  ${isWin ? `<span class="win-badge">${winnerLabel}</span>` : ""}
                </div>
              </button>
            `;
          })
          .join("");

        return `
          <div class="compare-item-card">
            <div class="compare-item-head">
              <strong>${escapeHtml(item.name)}</strong>
              <span class="compare-hint">${qty > 1 ? `Qty ${qty} · ` : ""}Tap any store to swap or pin</span>
            </div>
            <div class="compare-grid" style="grid-template-columns:repeat(${enabled.length}, minmax(0, 1fr))">
              ${cells}
            </div>
          </div>
        `;
      })
      .join("");

    return `<div class="compare-view">${cards}</div>`;
  }

  _renderSwapSheet(state) {
    if (!this._swapSheet) return "";
    const { uid } = this._swapSheet;
    const item = (state.items || []).find((i) => i.uid === uid);
    if (!item) return "";

    const enabled = state.enabled_stores || ALL_STORE_IDS;
    const retailer = enabled.includes(this._swapSheet.retailer)
      ? this._swapSheet.retailer
      : enabled[0] || this._swapSheet.retailer;
    const meta = STORE_META[retailer] || { label: retailer, short: retailer, accent: "#666" };
    const candidates = item.candidates?.[retailer] || [];
    const currentId = item.matches?.[retailer]?.product_id || null;
    const pinnedId = item.pinned?.[retailer] || null;
    const missing = this._missingStoreStatus(item, retailer, state);

    const storeTabs = enabled
      .map((sid) => {
        const sMeta = STORE_META[sid] || { label: sid, short: sid, accent: "#666" };
        const isActive = sid === retailer;
        const isSearching = (item.searching_stores || []).includes(sid);
        const match = item.matches?.[sid];
        const health = state.provider_health?.[sid];
        const tabMeta = isSearching
          ? "Checking…"
          : match
          ? formatAud(effectivePackPrice(match))
          : health?.status === "blocked"
          ? "Blocked"
          : "—";
        return `
          <button
            type="button"
            class="sheet-store-tab ${isActive ? "active" : ""}"
            role="tab"
            aria-selected="${isActive}"
            style="--pill-accent:${sMeta.accent}"
            data-swap-store="${escapeHtml(sid)}"
          >
            <span class="store-dot" style="background:${sMeta.accent}"></span>
            <span>${escapeHtml(sMeta.short)}</span>
            <span class="sheet-tab-meta">${escapeHtml(tabMeta)}</span>
          </button>
        `;
      })
      .join("");

    const queryNote =
      item.search_query &&
      item.search_query.trim().toLowerCase() !== String(item.name || "").trim().toLowerCase()
        ? `<div class="sheet-query">Comparing stores for: <strong>${escapeHtml(item.search_query)}</strong></div>`
        : "";

    const listHtml = candidates.length
      ? candidates
          .map((cand) => {
            const isCurrent = cand.product_id === currentId;
            const isPinned = cand.product_id === pinnedId;
            const special = getSpecialLabel(cand);
            const imgHtml = cand.image_url
              ? `<img class="cand-img" src="${escapeHtml(cand.image_url)}" alt="" loading="lazy" />`
              : `<div class="cand-img cand-img-placeholder">${meta.short[0]}</div>`;

            return `
              <div class="cand-row ${isCurrent ? "cand-current" : ""}">
                ${imgHtml}
                <div class="cand-info">
                  <div class="cand-name">${escapeHtml(cand.name)}</div>
                  <div class="cand-meta">
                    <strong>${priceMarkup(cand, 1, 0, true)}</strong>
                    ${unitPriceText(cand) ? `· ${escapeHtml(unitPriceText(cand))}` : ""}
                    ${cand.pack_size_text ? `· ${escapeHtml(cand.pack_size_text)}` : ""}
                  </div>
                  <div class="cand-tags">
                    ${special ? `<span class="special-badge">${special}</span>` : ""}
                    ${!cand.in_stock ? `<span class="oos-badge">Out of stock</span>` : ""}
                    ${isPinned ? `<span class="pin-badge">Pinned</span>` : ""}
                  </div>
                </div>
                <div class="cand-actions">
                  <button
                    type="button"
                    class="sheet-btn"
                    data-pick-uid="${escapeHtml(item.uid)}"
                    data-pick-retailer="${escapeHtml(retailer)}"
                    data-pick-candidate="${escapeHtml(cand.product_id)}"
                    data-pick-pin="false"
                  >Use this trip</button>
                  <button
                    type="button"
                    class="sheet-btn sheet-btn-primary"
                    data-pick-uid="${escapeHtml(item.uid)}"
                    data-pick-retailer="${escapeHtml(retailer)}"
                    data-pick-candidate="${escapeHtml(cand.product_id)}"
                    data-pick-pin="true"
                  >Pin for future lists</button>
                </div>
              </div>
            `;
          })
          .join("")
      : `<div class="empty-state">${escapeHtml(missing.detail)}</div>`;

    const unpinHtml = pinnedId
      ? `<button type="button" class="unpin-btn" data-unpin-query="${escapeHtml(
          item.normalized_query
        )}" data-unpin-retailer="${escapeHtml(retailer)}">Remove permanent pin</button>`
      : "";

    return `
      <div class="sheet-backdrop" id="sheet-backdrop">
        <div class="sheet-dialog" role="dialog" aria-modal="true">
          <div class="sheet-header">
            <div>
              <div class="sheet-eyebrow" style="color:${meta.accent}">${escapeHtml(meta.label)} · Swap &amp; Pin</div>
              <div class="sheet-title">${escapeHtml(item.name)}</div>
              ${queryNote}
            </div>
            <button type="button" id="btn-close-sheet" class="icon-btn" aria-label="Close">✕</button>
          </div>
          <div class="sheet-store-tabs" role="tablist" aria-label="Supermarkets">${storeTabs}</div>
          ${unpinHtml}
          <div class="sheet-body">${listHtml}</div>
        </div>
      </div>
    `;
  }

  _render() {
    if (!this.shadowRoot) return;
    const state = this._state;
    const title = this._config.title || state?.list_name || "AU Grocery Compare";
    const healthMeta = statusPillMeta(state?.overall_provider_status || "ok");

    let bodyHtml = `<div class="empty-state">Connecting to AU Grocery Compare…</div>`;
    if (state) {
      if (this._activeTab === "shop") {
        bodyHtml = this._renderShopView(state);
      } else if (this._activeTab === "by_store") {
        bodyHtml = this._renderByStoreView(state);
      } else {
        bodyHtml = this._renderCompareView(state);
      }
    }

    // A price push can re-render mid-typing: keep the cursor in the quick-add box.
    const focused = this.shadowRoot.activeElement;
    const typingAt = focused?.id === "quick-add-input"
      ? [focused.selectionStart, focused.selectionEnd] : null;

    this.shadowRoot.innerHTML = `
      <style>
        :host {
          display: block;
          font-family: var(--paper-font-body1_-_font-family, Roboto, system-ui, sans-serif);
          color: var(--primary-text-color);
        }
        ha-card {
          background: var(--card-background-color, #fff);
          border-radius: var(--ha-card-border-radius, 16px);
          border: 1px solid var(--ha-card-border-color, var(--divider-color, rgba(128,128,128,0.2)));
          padding: 16px;
          position: relative;
          overflow: visible;
          box-sizing: border-box;
        }
        .header {
          display: flex;
          align-items: center;
          justify-content: space-between;
          gap: 10px;
          margin-bottom: 12px;
        }
        .title-block {
          display: flex;
          align-items: center;
          gap: 8px;
          min-width: 0;
        }
        .card-title {
          font-size: 1.15rem;
          font-weight: 700;
          letter-spacing: -0.01em;
          white-space: nowrap;
          overflow: hidden;
          text-overflow: ellipsis;
        }
        .header-controls {
          display: flex;
          align-items: center;
          gap: 8px;
          flex-shrink: 0;
        }
        .status-pill {
          display: inline-flex;
          align-items: center;
          gap: 6px;
          border: 1px solid var(--divider-color, rgba(128,128,128,0.25));
          background: var(--secondary-background-color, rgba(128,128,128,0.08));
          color: var(--primary-text-color);
          border-radius: 999px;
          padding: 5px 10px;
          font-size: 0.78rem;
          font-weight: 600;
          cursor: pointer;
        }
        .status-dot {
          width: 8px;
          height: 8px;
          border-radius: 50%;
          display: inline-block;
        }
        .pill-ok .status-dot { background: #178841; }
        .pill-cached .status-dot { background: #f59e0b; }
        .pill-degraded .status-dot { background: #e01a22; }
        .pill-unchecked .status-dot { background: var(--secondary-text-color, #9ca3af); }
        .refresh-btn {
          border: 1px solid var(--divider-color, rgba(128,128,128,0.25));
          background: var(--secondary-background-color, rgba(128,128,128,0.08));
          color: var(--primary-text-color);
          border-radius: 10px;
          width: 34px;
          height: 34px;
          display: inline-flex;
          align-items: center;
          justify-content: center;
          cursor: pointer;
          font-size: 1rem;
        }
        .refresh-btn.spinning { opacity: 0.6; }
        @media (max-width: 440px) {
          .card-title { font-size: 1rem; }
          .header-controls { gap: 6px; }
        }
        .quick-add {
          display: flex;
          gap: 8px;
        }
        .quick-add input {
          flex: 1;
          min-width: 0;
          padding: 11px 14px;
          border-radius: 12px;
          border: 1px solid var(--divider-color, rgba(128,128,128,0.3));
          background: var(--primary-background-color, rgba(128,128,128,0.06));
          color: var(--primary-text-color);
          font-size: 0.95rem;
          outline: none;
        }
        .quick-add input:focus {
          border-color: var(--primary-color, #03a9f4);
        }
        .add-btn {
          background: var(--primary-color, #03a9f4);
          color: var(--text-primary-color, #fff);
          border: none;
          border-radius: 12px;
          padding: 0 16px;
          font-weight: 700;
          font-size: 0.92rem;
          cursor: pointer;
          white-space: nowrap;
        }
        .quick-add-wrap { position: relative; margin-bottom: 12px; }
        .suggest-list {
          position: absolute;
          top: calc(100% + 4px);
          left: 0;
          right: 0;
          z-index: 20;
          max-height: min(360px, 55vh);
          overflow-y: auto;
          background: var(--card-background-color, #fff);
          color: var(--primary-text-color);
          border: 1px solid var(--divider-color, rgba(128,128,128,0.3));
          border-radius: 12px;
          box-shadow: 0 12px 28px rgba(0, 0, 0, 0.25);
        }
        .suggest-row {
          display: flex;
          align-items: center;
          gap: 10px;
          width: 100%;
          min-height: 52px;
          padding: 8px 10px;
          border: none;
          border-bottom: 1px solid var(--divider-color, rgba(128,128,128,0.16));
          background: transparent;
          color: inherit;
          font-family: inherit;
          text-align: left;
          cursor: pointer;
        }
        .suggest-row:hover, .suggest-row:focus-visible, .suggest-row.suggest-active {
          background: var(--secondary-background-color, rgba(128,128,128,0.14));
        }
        .suggest-row.suggest-active {
          outline: 2px solid var(--primary-color, #03a9f4);
          outline-offset: -2px;
        }
        .suggest-raw {
          background: var(--secondary-background-color, rgba(128,128,128,0.05));
        }
        .suggest-raw-plus {
          display: inline-flex;
          align-items: center;
          justify-content: center;
          width: 36px;
          height: 36px;
          border-radius: 8px;
          background: rgba(3, 169, 244, 0.14);
          color: var(--primary-color, #03a9f4);
          font-size: 1.25rem;
          font-weight: 800;
          flex-shrink: 0;
        }
        .suggest-thumb { position: relative; flex-shrink: 0; }
        .suggest-thumb .store-dot { position: absolute; right: -2px; bottom: -2px; }
        .suggest-img {
          display: block;
          width: var(--agc-result-image-size, 64px);
          height: var(--agc-result-image-size, 64px);
          max-width: 30vw;
          max-height: 30vw;
          border-radius: 8px;
          object-fit: contain;
          background: var(--secondary-background-color, rgba(128,128,128,0.1));
        }
        .suggest-info { flex: 1; min-width: 0; display: flex; flex-direction: column; }
        .suggest-name {
          font-size: 0.86rem;
          font-weight: 600;
          overflow: hidden;
          display: -webkit-box;
          -webkit-line-clamp: 2;
          -webkit-box-orient: vertical;
        }
        .suggest-detail, .suggest-status {
          font-size: 0.75rem;
          color: var(--secondary-text-color);
        }
        .suggest-status { padding: 9px 12px; }
        .suggest-price {
          display: flex;
          flex-direction: column;
          align-items: flex-end;
          gap: 2px;
          flex-shrink: 0;
          font-weight: 800;
          font-size: 0.9rem;
        }
        .opt-label {
          font-size: 0.74rem;
          font-weight: 700;
          text-transform: uppercase;
          letter-spacing: 0.04em;
          color: var(--secondary-text-color);
        }
        .opt-stores { display: flex; flex-wrap: wrap; gap: 8px; }
        .opt-store {
          display: inline-flex;
          align-items: center;
          gap: 7px;
          min-height: 44px;
          padding: 0 12px;
          border: 1px solid var(--divider-color, rgba(128,128,128,0.25));
          border-radius: 999px;
          font-size: 0.86rem;
          font-weight: 600;
          cursor: pointer;
        }
        .opt-store input { accent-color: var(--pill-accent); width: 18px; height: 18px; }
        .opt-grid {
          display: grid;
          grid-template-columns: repeat(2, minmax(0, 1fr));
          gap: 10px;
          flex-shrink: 0;
        }
        .opt-field {
          display: flex;
          flex-direction: column;
          justify-content: flex-end;
          gap: 4px;
          font-size: 0.76rem;
          color: var(--secondary-text-color);
        }
        .opt-field input, .opt-field select {
          box-sizing: border-box;
          width: 100%;
          min-height: 44px;
          padding: 8px 10px;
          border-radius: 10px;
          border: 1px solid var(--divider-color, rgba(128,128,128,0.3));
          background: var(--card-background-color, #fff);
          color: var(--primary-text-color);
          font-size: 16px;
        }
        .opt-discount {
          flex-shrink: 0;
          border: 1px solid var(--divider-color, rgba(128,128,128,0.22));
          border-radius: 12px;
          padding: 0 12px;
        }
        .opt-discount summary {
          display: flex;
          align-items: center;
          gap: 8px;
          min-height: 46px;
          cursor: pointer;
          font-size: 0.88rem;
        }
        .opt-summary { margin-left: auto; font-size: 0.74rem; color: var(--secondary-text-color); }
        .opt-discount .opt-grid { padding-bottom: 12px; }
        .opt-note { margin: 0; font-size: 0.75rem; color: var(--secondary-text-color); }
        .opt-save { min-height: 46px; flex-shrink: 0; }
        .error-banner {
          background: rgba(224, 26, 34, 0.14);
          color: #e01a22;
          padding: 8px 12px;
          border-radius: 10px;
          font-size: 0.85rem;
          margin-bottom: 10px;
        }
        .health-popover {
          border: 1px solid var(--divider-color, rgba(128,128,128,0.25));
          background: var(--secondary-background-color, rgba(128,128,128,0.08));
          border-radius: 12px;
          padding: 10px 12px;
          margin-bottom: 12px;
          display: flex;
          flex-direction: column;
          gap: 8px;
        }
        .health-title {
          font-size: 0.78rem;
          font-weight: 700;
          color: var(--secondary-text-color);
          text-transform: uppercase;
          letter-spacing: 0.04em;
        }
        .health-row {
          display: flex;
          flex-wrap: wrap;
          align-items: center;
          justify-content: space-between;
          gap: 6px;
          font-size: 0.85rem;
        }
        .health-left {
          display: flex;
          align-items: center;
          gap: 6px;
        }
        .meta-chip {
          font-size: 0.72rem;
          padding: 2px 6px;
          border-radius: 999px;
          background: var(--card-background-color);
          color: var(--secondary-text-color);
        }
        .meta-chip-apify {
          background: rgba(99, 102, 241, 0.16);
          color: #6366f1;
          font-weight: 700;
        }
        .status-tag {
          font-size: 0.74rem;
          font-weight: 700;
          text-transform: uppercase;
          padding: 2px 8px;
          border-radius: 999px;
        }
        .status-ok { background: rgba(23, 136, 65, 0.18); color: #178841; }
        .status-cached { background: rgba(245, 158, 11, 0.2); color: #d97706; }
        .status-blocked, .status-rate_limited, .status-error, .status-auth_error, .status-quota_exceeded { background: rgba(224, 26, 34, 0.16); color: #e01a22; }
        .status-disabled, .status-unchecked { background: rgba(128,128,128,0.2); color: var(--secondary-text-color); }
        .health-err {
          width: 100%;
          font-size: 0.78rem;
          color: var(--secondary-text-color);
        }
        .summary-strip {
          display: grid;
          grid-template-columns: minmax(135px, 1.15fr) 2fr;
          gap: 10px;
          margin-bottom: 14px;
        }
        @media (max-width: 560px) {
          .summary-strip { grid-template-columns: 1fr; }
        }
        .voucher-banner, .voucher-hint {
          margin-bottom: 14px;
          font-size: 0.88rem;
        }
        .voucher-banner {
          display: flex;
          flex-wrap: wrap;
          align-items: center;
          justify-content: space-between;
          gap: 8px;
          border: 1px solid var(--divider-color);
          border-radius: 12px;
          background: var(--secondary-background-color);
          padding: 9px 12px;
        }
        .voucher-detail, .voucher-hint { color: var(--secondary-text-color); }
        .voucher-actions { display: flex; flex-wrap: wrap; gap: 6px; }
        .voucher-btn, .discount-pill {
          color: var(--primary-text-color);
          background: var(--card-background-color);
          border: 1px solid var(--divider-color);
          border-radius: 999px;
          font-family: inherit;
          font-weight: 600;
        }
        .voucher-btn { cursor: pointer; min-height: 34px; padding: 3px 10px; }
        .voucher-btn[aria-pressed="true"] { border-color: var(--primary-color); }
        .discount-pill { padding: 1px 5px; font-size: 0.72rem; white-space: nowrap; }
        .split-hero {
          background: linear-gradient(135deg, rgba(23, 136, 65, 0.14), rgba(0, 70, 173, 0.12));
          border: 1px solid var(--divider-color, rgba(128,128,128,0.2));
          border-radius: 14px;
          padding: 12px;
          display: flex;
          flex-direction: column;
          justify-content: center;
          gap: 4px;
        }
        .hero-label {
          font-size: 0.74rem;
          font-weight: 700;
          text-transform: uppercase;
          letter-spacing: 0.04em;
          color: var(--secondary-text-color);
        }
        .hero-price {
          font-size: 1.55rem;
          font-weight: 800;
          letter-spacing: -0.02em;
        }
        .save-pill {
          align-self: flex-start;
          background: #178841;
          color: #fff;
          font-size: 0.75rem;
          font-weight: 700;
          padding: 3px 9px;
          border-radius: 999px;
        }
        .save-neutral {
          background: var(--secondary-background-color, rgba(128,128,128,0.16));
          color: var(--secondary-text-color);
        }
        .store-tiles {
          display: grid;
          grid-template-columns: repeat(auto-fit, minmax(84px, 1fr));
          gap: 8px;
        }
        .store-summary-tile {
          border: 1px solid var(--divider-color, rgba(128,128,128,0.2));
          background: var(--secondary-background-color, rgba(128,128,128,0.06));
          border-radius: 12px;
          padding: 9px 10px;
          display: flex;
          flex-direction: column;
          gap: 2px;
        }
        .store-summary-tile.tile-best {
          border-color: var(--store-accent);
        }
        .tile-head {
          display: flex;
          align-items: center;
          gap: 5px;
          font-size: 0.76rem;
          font-weight: 700;
          color: var(--secondary-text-color);
        }
        .tile-price {
          font-size: 1.05rem;
          font-weight: 800;
        }
        .tile-sub {
          font-size: 0.72rem;
          color: var(--secondary-text-color);
        }
        .store-dot {
          width: 8px;
          height: 8px;
          border-radius: 50%;
          display: inline-block;
          flex-shrink: 0;
        }
        .tabs {
          display: grid;
          grid-template-columns: repeat(3, 1fr);
          background: var(--secondary-background-color, rgba(128,128,128,0.1));
          border-radius: 12px;
          padding: 4px;
          gap: 4px;
          margin-bottom: 14px;
        }
        .tab-btn {
          border: none;
          background: transparent;
          color: var(--secondary-text-color);
          padding: 9px 8px;
          border-radius: 9px;
          font-weight: 700;
          font-size: 0.88rem;
          cursor: pointer;
        }
        .tab-btn.active {
          background: var(--card-background-color, #fff);
          color: var(--primary-text-color);
          box-shadow: 0 1px 4px rgba(0, 0, 0, 0.12);
        }
        .filter-bar {
          display: flex;
          flex-wrap: wrap;
          gap: 6px;
          margin-bottom: 10px;
        }
        .filter-pill {
          display: inline-flex;
          align-items: center;
          gap: 6px;
          border: 1px solid var(--divider-color, rgba(128,128,128,0.25));
          background: transparent;
          color: var(--primary-text-color);
          border-radius: 999px;
          padding: 6px 12px;
          font-size: 0.82rem;
          font-weight: 600;
          cursor: pointer;
        }
        .filter-pill.active {
          border-color: var(--pill-accent);
          background: var(--secondary-background-color, rgba(128,128,128,0.14));
          font-weight: 700;
        }
        .pill-count {
          font-size: 0.72rem;
          padding: 1px 6px;
          border-radius: 999px;
          background: rgba(128,128,128,0.16);
        }
        .progress-card {
          background: var(--secondary-background-color, rgba(128,128,128,0.08));
          border-radius: 12px;
          padding: 10px 12px;
          margin-bottom: 12px;
        }
        .progress-text {
          font-size: 0.84rem;
          display: flex;
          flex-wrap: wrap;
          gap: 4px;
          margin-bottom: 7px;
        }
        .progress-track {
          height: 6px;
          border-radius: 999px;
          background: var(--divider-color, rgba(128,128,128,0.2));
          overflow: hidden;
        }
        .progress-fill {
          height: 100%;
          background: #178841;
          border-radius: 999px;
          transition: width 0.2s ease;
        }
        .shop-list, .in-basket-list {
          display: flex;
          flex-direction: column;
          gap: 8px;
        }
        .shop-row {
          display: flex;
          align-items: center;
          gap: 10px;
          min-height: 58px;
          padding: 8px 10px 8px 6px;
          border-radius: 13px;
          border: 1px solid var(--divider-color, rgba(128,128,128,0.2));
          border-left: 4px solid var(--row-accent);
          background: var(--card-background-color);
        }
        .shop-row.row-bought {
          opacity: 0.68;
          border-left-color: var(--divider-color);
        }
        .shop-row.row-bought .item-name {
          text-decoration: line-through;
        }
        .touch-check {
          width: 44px;
          height: 44px;
          flex-shrink: 0;
          display: inline-flex;
          align-items: center;
          justify-content: center;
          border: none;
          background: transparent;
          cursor: pointer;
          padding: 0;
        }
        .check-circle {
          width: 26px;
          height: 26px;
          border-radius: 50%;
          border: 2px solid var(--secondary-text-color);
          display: inline-flex;
          align-items: center;
          justify-content: center;
          font-size: 0.9rem;
          font-weight: 800;
          color: #fff;
        }
        .touch-check.checked .check-circle {
          background: #178841;
          border-color: #178841;
        }
        .row-main {
          flex: 1;
          min-width: 0;
        }
        .row-title-line {
          display: flex;
          flex-wrap: wrap;
          align-items: center;
          gap: 5px;
        }
        .item-name {
          font-weight: 700;
          font-size: 0.95rem;
        }
        .row-sub {
          font-size: 0.78rem;
          color: var(--secondary-text-color);
          margin-top: 2px;
          white-space: nowrap;
          overflow: hidden;
          text-overflow: ellipsis;
        }
        .store-badge {
          font-size: 0.7rem;
          font-weight: 700;
          padding: 2px 7px;
          border-radius: 999px;
        }
        .badge-unmatched {
          background: rgba(128,128,128,0.16);
          color: var(--secondary-text-color);
        }
        .badge-checking {
          background: rgba(3, 169, 244, 0.14);
          color: var(--primary-color, #0284c7);
        }
        .row-compare-hint {
          display: inline-flex;
          align-items: center;
          gap: 4px;
          margin-top: 3px;
          padding: 0;
          border: none;
          background: transparent;
          color: var(--secondary-text-color);
          font-family: inherit;
          font-size: 0.74rem;
          font-weight: 600;
          cursor: pointer;
          text-align: left;
        }
        .row-compare-hint:hover {
          color: var(--primary-color, #03a9f4);
          text-decoration: underline;
        }
        .row-compare-hint.hint-checking {
          color: var(--primary-color, #0284c7);
        }
        .special-badge {
          font-size: 0.66rem;
          font-weight: 800;
          background: #facc15;
          color: #111827;
          padding: 2px 6px;
          border-radius: 6px;
          letter-spacing: 0.02em;
        }
        .pin-badge {
          font-size: 0.66rem;
          font-weight: 800;
          background: rgba(3, 169, 244, 0.16);
          color: var(--primary-color, #0284c7);
          padding: 2px 6px;
          border-radius: 6px;
        }
        .cache-badge {
          font-size: 0.66rem;
          font-weight: 700;
          background: rgba(245, 158, 11, 0.2);
          color: #d97706;
          padding: 2px 6px;
          border-radius: 6px;
        }
        .win-badge {
          font-size: 0.66rem;
          font-weight: 800;
          background: #178841;
          color: #fff;
          padding: 2px 6px;
          border-radius: 6px;
        }
        .oos-badge {
          font-size: 0.66rem;
          font-weight: 700;
          background: rgba(224, 26, 34, 0.16);
          color: #e01a22;
          padding: 2px 6px;
          border-radius: 6px;
        }
        .row-right {
          display: flex;
          flex-direction: column;
          align-items: flex-end;
          gap: 4px;
          flex-shrink: 0;
        }
        .row-price {
          font-size: 1rem;
          font-weight: 800;
        }
        .row-actions {
          display: flex;
          align-items: center;
          gap: 4px;
        }
        .qty-stepper {
          display: inline-flex;
          align-items: center;
          border: 1px solid var(--divider-color, rgba(128,128,128,0.25));
          border-radius: 8px;
          overflow: hidden;
        }
        .mini-btn {
          border: none;
          background: transparent;
          color: var(--primary-text-color);
          width: 24px;
          height: 24px;
          cursor: pointer;
          font-weight: 700;
        }
        .qty-val {
          font-size: 0.78rem;
          font-weight: 700;
          padding: 0 5px;
        }
        .icon-btn {
          border: 1px solid var(--divider-color, rgba(128,128,128,0.25));
          background: transparent;
          color: var(--primary-text-color);
          border-radius: 8px;
          width: 28px;
          height: 28px;
          cursor: pointer;
          font-size: 0.85rem;
        }
        .icon-danger:hover { color: #e01a22; border-color: #e01a22; }
        .undo-hint {
          font-size: 0.72rem;
          color: var(--secondary-text-color);
        }
        .in-basket-section {
          margin-top: 14px;
          padding-top: 12px;
          border-top: 1px dashed var(--divider-color, rgba(128,128,128,0.3));
        }
        .in-basket-header {
          display: flex;
          align-items: center;
          justify-content: space-between;
          margin-bottom: 8px;
        }
        .collapse-btn {
          border: none;
          background: transparent;
          color: var(--secondary-text-color);
          font-weight: 700;
          font-size: 0.86rem;
          cursor: pointer;
          padding: 4px 0;
        }
        .clear-bought-btn {
          border: 1px solid rgba(224, 26, 34, 0.4);
          background: rgba(224, 26, 34, 0.1);
          color: #e01a22;
          border-radius: 999px;
          padding: 5px 12px;
          font-size: 0.78rem;
          font-weight: 700;
          cursor: pointer;
        }
        .by-store-view, .compare-view {
          display: flex;
          flex-direction: column;
          gap: 12px;
        }
        .bucket-card {
          border: 1px solid var(--divider-color, rgba(128,128,128,0.22));
          border-top: 3px solid var(--bucket-accent);
          border-radius: 13px;
          overflow: hidden;
        }
        .bucket-header {
          display: flex;
          align-items: center;
          justify-content: space-between;
          padding: 10px 12px;
          background: var(--secondary-background-color, rgba(128,128,128,0.08));
        }
        .bucket-title {
          display: flex;
          align-items: center;
          gap: 7px;
        }
        .bucket-subtotal {
          font-weight: 800;
          font-size: 1rem;
        }
        .bucket-rows {
          display: flex;
          flex-direction: column;
        }
        .plan-row {
          padding: 10px 12px;
          border-top: 1px solid var(--divider-color, rgba(128,128,128,0.16));
          display: flex;
          flex-direction: column;
          gap: 8px;
        }
        .plan-top {
          display: flex;
          justify-content: space-between;
          gap: 10px;
        }
        .plan-price-col {
          text-align: right;
          flex-shrink: 0;
        }
        .delta-chip {
          display: inline-block;
          font-size: 0.72rem;
          font-weight: 700;
          color: #178841;
        }
        .delta-over {
          color: #d97706;
        }
        .override-bar {
          display: flex;
          flex-wrap: wrap;
          align-items: center;
          gap: 6px;
        }
        .override-label {
          font-size: 0.74rem;
          color: var(--secondary-text-color);
        }
        .override-pill {
          border: 1px solid var(--divider-color, rgba(128,128,128,0.25));
          background: transparent;
          color: var(--primary-text-color);
          border-radius: 999px;
          padding: 3px 9px;
          font-size: 0.74rem;
          font-weight: 600;
          cursor: pointer;
        }
        .override-pill.current {
          border-color: var(--pill-accent);
          background: var(--secondary-background-color);
          font-weight: 700;
        }
        .compare-item-card {
          border: 1px solid var(--divider-color, rgba(128,128,128,0.22));
          border-radius: 13px;
          padding: 11px;
        }
        .compare-item-head {
          display: flex;
          justify-content: space-between;
          align-items: baseline;
          gap: 8px;
          margin-bottom: 8px;
        }
        .compare-hint {
          font-size: 0.72rem;
          color: var(--secondary-text-color);
        }
        .compare-grid {
          display: grid;
          gap: 8px;
        }
        .compare-cell {
          text-align: left;
          border: 1px solid var(--divider-color, rgba(128,128,128,0.22));
          background: var(--secondary-background-color, rgba(128,128,128,0.05));
          color: var(--primary-text-color);
          border-radius: 11px;
          padding: 9px;
          cursor: pointer;
          display: flex;
          flex-direction: column;
          gap: 3px;
        }
        .compare-cell.cell-winner {
          border-color: var(--cell-accent);
          background: var(--cell-soft);
        }
        .cell-store {
          display: flex;
          align-items: center;
          justify-content: space-between;
          font-size: 0.74rem;
          font-weight: 700;
          color: var(--secondary-text-color);
        }
        .cell-store span:first-child {
          display: inline-flex;
          align-items: center;
          gap: 5px;
        }
        .cell-price {
          font-size: 1.05rem;
          font-weight: 800;
        }
        .was-price {
          font-size: 0.76rem;
          text-decoration: line-through;
          color: var(--secondary-text-color);
          font-weight: 500;
          margin-left: 4px;
        }
        .cell-unit {
          font-size: 0.74rem;
          color: var(--secondary-text-color);
        }
        .cell-name {
          font-size: 0.75rem;
          line-height: 1.25;
          display: -webkit-box;
          -webkit-line-clamp: 2;
          -webkit-box-orient: vertical;
          overflow: hidden;
        }
        .cell-missing {
          font-size: 0.78rem;
          color: var(--secondary-text-color);
          margin-top: 6px;
        }
        .cell-missing.missing-checking {
          color: var(--primary-color, #0284c7);
          font-weight: 600;
        }
        .cell-missing.missing-blocked {
          color: #e01a22;
        }
        .cell-missing.missing-warn {
          color: #d97706;
        }
        .cell-badges {
          display: flex;
          flex-wrap: wrap;
          gap: 4px;
          margin-top: 2px;
        }
        .empty-state {
          text-align: center;
          padding: 24px 12px;
          color: var(--secondary-text-color);
          font-size: 0.9rem;
        }
        .sheet-backdrop {
          position: fixed;
          inset: 0;
          background: rgba(0, 0, 0, 0.52);
          display: flex;
          align-items: flex-end;
          justify-content: center;
          z-index: 999;
          padding: 12px;
        }
        @media (min-width: 640px) {
          .sheet-backdrop { align-items: center; }
        }
        .sheet-dialog {
          width: 100%;
          max-width: 520px;
          max-height: 82vh;
          background: var(--card-background-color, #fff);
          color: var(--primary-text-color);
          border-radius: 18px;
          padding: 16px;
          display: flex;
          flex-direction: column;
          gap: 10px;
          overflow: hidden;
          box-shadow: 0 18px 42px rgba(0, 0, 0, 0.35);
        }
        .sheet-header {
          display: flex;
          align-items: flex-start;
          justify-content: space-between;
          gap: 10px;
        }
        .sheet-eyebrow {
          font-size: 0.76rem;
          font-weight: 800;
          text-transform: uppercase;
          letter-spacing: 0.04em;
        }
        .sheet-title {
          font-size: 1.08rem;
          font-weight: 800;
        }
        .sheet-query {
          font-size: 0.76rem;
          color: var(--secondary-text-color);
          margin-top: 2px;
        }
        .sheet-store-tabs {
          display: flex;
          flex-wrap: wrap;
          gap: 6px;
        }
        .sheet-store-tab {
          flex: 1;
          min-width: 88px;
          display: inline-flex;
          align-items: center;
          justify-content: center;
          gap: 5px;
          padding: 7px 10px;
          border-radius: 10px;
          border: 1px solid var(--divider-color, rgba(128,128,128,0.25));
          background: transparent;
          color: var(--primary-text-color);
          font-family: inherit;
          font-size: 0.78rem;
          font-weight: 600;
          cursor: pointer;
        }
        .sheet-store-tab.active {
          border-color: var(--pill-accent);
          background: var(--secondary-background-color, rgba(128,128,128,0.14));
          font-weight: 700;
        }
        .sheet-tab-meta {
          font-size: 0.72rem;
          color: var(--secondary-text-color);
        }
        .sheet-body {
          overflow-y: auto;
          display: flex;
          flex-direction: column;
          gap: 10px;
        }
        .cand-row {
          display: flex;
          flex-wrap: wrap;
          align-items: center;
          gap: 10px;
          padding: 10px;
          border-radius: 12px;
          border: 1px solid var(--divider-color, rgba(128,128,128,0.22));
        }
        .cand-row.cand-current {
          border-color: var(--primary-color, #03a9f4);
          background: var(--secondary-background-color, rgba(128,128,128,0.08));
        }
        .cand-img {
          width: 48px;
          height: 48px;
          border-radius: 8px;
          object-fit: contain;
          background: #fff;
          flex-shrink: 0;
        }
        .cand-img-placeholder {
          display: flex;
          align-items: center;
          justify-content: center;
          font-weight: 800;
          color: var(--secondary-text-color);
          background: var(--secondary-background-color);
        }
        .cand-info {
          flex: 1;
          min-width: 170px;
        }
        .cand-name {
          font-weight: 700;
          font-size: 0.88rem;
        }
        .cand-meta {
          font-size: 0.8rem;
          color: var(--secondary-text-color);
          margin-top: 2px;
        }
        .cand-tags {
          display: flex;
          gap: 5px;
          margin-top: 4px;
        }
        .cand-actions {
          display: flex;
          gap: 6px;
          width: 100%;
          justify-content: flex-end;
        }
        .sheet-btn {
          border: 1px solid var(--divider-color, rgba(128,128,128,0.3));
          background: transparent;
          color: var(--primary-text-color);
          border-radius: 9px;
          padding: 7px 11px;
          font-size: 0.8rem;
          font-weight: 700;
          cursor: pointer;
        }
        .sheet-btn-primary {
          background: var(--primary-color, #03a9f4);
          color: var(--text-primary-color, #fff);
          border-color: transparent;
        }
        .unpin-btn {
          align-self: flex-start;
          border: 1px solid rgba(224, 26, 34, 0.35);
          background: transparent;
          color: #e01a22;
          border-radius: 8px;
          padding: 5px 10px;
          font-size: 0.78rem;
          font-weight: 700;
          cursor: pointer;
        }
        .deals {
          border: 1px solid var(--divider-color, rgba(128,128,128,0.25));
          border-radius: 12px;
          padding: 8px 10px;
          margin-bottom: 12px;
          background: var(--secondary-background-color, rgba(128,128,128,0.06));
        }
        .deals-head { display: flex; align-items: center; gap: 8px; margin-bottom: 4px; }
        .deals-title { font-weight: 700; flex: 1; }
        .deal-row {
          display: flex;
          align-items: center;
          gap: 10px;
          padding: 6px 0;
          border-top: 1px solid var(--divider-color, rgba(128,128,128,0.2));
        }
        .deal-price { font-weight: 800; font-size: 0.9rem; text-align: right; flex-shrink: 0; }
        .deal-add {
          border: 0;
          border-radius: 999px;
          padding: 7px 14px;
          font-weight: 700;
          cursor: pointer;
          background: var(--primary-color, #03a9f4);
          color: var(--text-primary-color, #fff);
          flex-shrink: 0;
        }
        .deal-on-list { color: #178841; font-weight: 800; width: 28px; text-align: center; }
        .watching summary { cursor: pointer; font-size: 0.78rem; color: var(--secondary-text-color); padding-top: 6px; }
        .watch-chips { display: flex; flex-wrap: wrap; gap: 6px; padding-top: 6px; }
        .watch-chip {
          display: inline-flex;
          align-items: center;
          gap: 5px;
          font-size: 0.78rem;
          border: 1px solid var(--divider-color, rgba(128,128,128,0.3));
          border-radius: 999px;
          padding: 3px 4px 3px 8px;
        }
        .chip-x { border: 0; background: transparent; color: inherit; cursor: pointer; padding: 0 4px; }
        .watch-btn {
          border: 0;
          background: transparent;
          color: var(--secondary-text-color);
          cursor: pointer;
          font-size: 1rem;
          line-height: 1;
          padding: 2px 4px;
        }
        .watch-btn.watching { color: #f59e0b; }
        .row-history {
          display: flex;
          flex-wrap: wrap;
          align-items: center;
          gap: 4px 10px;
          font-size: 0.72rem;
          color: var(--secondary-text-color);
          margin-top: 3px;
        }
        .spark { width: 64px; height: 18px; fill: none; stroke: var(--primary-color, #03a9f4); stroke-width: 1.5; }
        .spark circle { fill: var(--primary-color, #03a9f4); stroke: none; }
        .icon-btn.spin { opacity: 0.5; }
      </style>

      <ha-card>
        <div class="header">
          <div class="title-block">
            <span class="card-title">${escapeHtml(title)}</span>
          </div>
          <div class="header-controls">
            <button type="button" id="btn-health" class="status-pill ${healthMeta.cls}" title="Provider health & freshness">
              <span class="status-dot"></span>
              <span>${healthMeta.label}</span>
            </button>
            ${this._canEditStoreOptions()
              ? `<button type="button" id="btn-store-options" class="refresh-btn" title="Store options" aria-label="Store options">⚙</button>`
              : ""}
            <button type="button" id="btn-refresh" class="refresh-btn ${this._refreshing ? "spinning" : ""}" title="Refresh prices">
              ↻
            </button>
          </div>
        </div>

        <div id="quick-add-wrap" class="quick-add-wrap">
        <form id="quick-add-form" class="quick-add">
          <input
            id="quick-add-input"
            type="text"
            placeholder="+ Add item, e.g. full cream milk 2L"
            value="${escapeHtml(this._draftName)}"
            autocomplete="off"
          />
          <button type="submit" class="add-btn">Add</button>
        </form>
          <div id="suggest-box">${this._renderSuggestions()}</div>
        </div>

        ${this._errorMessage ? `<div class="error-banner">${escapeHtml(this._errorMessage)}</div>` : ""}
        ${state ? this._renderProviderPopover(state) : ""}
        ${state ? this._renderSummaryStrip(state) : ""}
        ${state ? this._renderMonthlyOpportunity(state) : ""}

        <div class="tabs" role="tablist">
          <button type="button" class="tab-btn ${this._activeTab === "shop" ? "active" : ""}" data-tab="shop">Shop</button>
          <button type="button" class="tab-btn ${this._activeTab === "by_store" ? "active" : ""}" data-tab="by_store">By Store</button>
          <button type="button" class="tab-btn ${this._activeTab === "compare" ? "active" : ""}" data-tab="compare">Compare</button>
        </div>

        ${bodyHtml}
        ${state ? this._renderSwapSheet(state) : ""}
        ${this._renderStoreOptions()}
      </ha-card>
    `;

    this._bindEvents();
    if (typingAt) {
      const input = this.shadowRoot.querySelector("#quick-add-input");
      input?.focus();
      input?.setSelectionRange(...typingAt);
    }
  }
}

if (!customElements.get("au-grocery-compare-card")) {
  customElements.define("au-grocery-compare-card", AuGroceryCompareCard);
}

window.customCards = window.customCards || [];
if (!window.customCards.some((c) => c.type === "au-grocery-compare-card")) {
  window.customCards.push({
    type: "au-grocery-compare-card",
    name: "AU Grocery Compare",
    description:
      "Compare Woolworths, Coles, and ALDI AU grocery prices and check off items in-store.",
    preview: true,
    documentationURL: "https://github.com/luizbon/ha-au-grocery-compare",
  });
}

export { AuGroceryCompareCard, CARD_VERSION };
