// ==UserScript==
// @name         Reel Recipes → Sixty60 cart
// @namespace    https://github.com/MaddyJ-za/reel-recipes
// @version      1.2.0
// @description  One-click: adds a Reel Recipes ingredient list to your Checkers Sixty60 cart, in your own logged-in browser.
// @match        https://www.checkers.co.za/*
// @run-at       document-idle
// @grant        none
// @downloadURL  https://raw.githubusercontent.com/MaddyJ-za/reel-recipes/main/sixty60-cart.user.js
// @updateURL    https://raw.githubusercontent.com/MaddyJ-za/reel-recipes/main/sixty60-cart.user.js
// ==/UserScript==
//
// How it works: the "Add to Sixty60 cart" button in Reel Recipes opens
//   https://www.checkers.co.za/#reelrecipes=<list>
// The list stays in the # part of the address, so it is never sent to any server. This script then does what you'd
// do by hand: searches Sixty60 for each item at the stores that deliver to you, and adds it to your 60-minute cart.
// It never checks out or pays.

(function () {
  "use strict";
  const KEY = "#reelrecipes=";
  if (!location.hash.startsWith(KEY)) return;

  const SVC = "sixty-min-delivery";
  const banner = document.createElement("div");
  banner.style.cssText = "position:fixed;z-index:2147483647;top:12px;left:50%;transform:translateX(-50%);" +
    "background:#fff;color:#222;border-radius:12px;box-shadow:0 4px 20px #0004;padding:14px 18px;max-width:520px;" +
    "font:15px/1.4 system-ui,sans-serif;max-height:80vh;overflow:auto";
  const say = (html) => { banner.innerHTML = "<b>Reel Recipes</b><br>" + html; };
  document.body.appendChild(banner);

  let items;
  try {
    const b64 = location.hash.slice(KEY.length).replace(/-/g, "+").replace(/_/g, "/");
    items = JSON.parse(decodeURIComponent(escape(atob(b64))));  // [{n: name, q: qty}]
  } catch (e) {
    say("Couldn't read the ingredient list from the link.");
    return;
  }
  history.replaceState(null, "", location.pathname + location.search);  // so a refresh doesn't add it twice

  const ls = (k) => { try { return JSON.parse(localStorage.getItem(k) || "{}"); } catch (e) { return {}; } };
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const post = async (path, body) => {
    const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    if (!r.ok) throw new Error(path + " returned " + r.status);
    return r.json();
  };
  const norm = (s) => String(s || "").toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();

  // The same product under a slightly different name still counts; a merely related one does not.
  const similar = (a, b) => {
    const x = new Set(norm(a).split(" ")), y = new Set(norm(b).split(" "));
    const sizes = (s) => [...s].filter((w) => /\d/.test(w)).sort().join(" ");
    if (sizes(x) !== sizes(y)) return false;  // 1L is not 2L
    const shared = [...x].filter((w) => y.has(w)).length;
    return shared / Math.max(x.size, y.size) >= 0.75;
  };

  const askFirst = () => new Promise((resolve) => {
    say(`Add these ${items.length} item${items.length > 1 ? "s" : ""} to your Sixty60 cart?<br>• ` +
        items.map((it) => esc((it.q > 1 ? it.q + " × " : "") + it.n)).join("<br>• ") +
        `<br><br><button id=rr-yes style="padding:8px 14px;background:#e53935;color:#fff;border:0;border-radius:8px;font-weight:600">Add to cart</button> ` +
        `<button id=rr-no style="padding:8px 14px;border:1px solid #ccc;background:#fff;border-radius:8px">Cancel</button>`);
    banner.querySelector("#rr-yes").onclick = () => resolve(true);
    banner.querySelector("#rr-no").onclick = () => resolve(false);
  });

  (async () => {
    if (!(await askFirst())) { banner.remove(); return; }
    say("Getting ready…");
    // Wait for the website to load your login, stores and cart.
    let auth, contexts, cart;
    for (let i = 0; i < 30; i++) {
      auth = ls("[EasyPeasyStore][0][auth]").data || {};
      contexts = ((ls("[EasyPeasyStore][0][catalogueStore]").data || {}).data || {}).storeContexts;
      cart = ((ls("[EasyPeasyStore][0][cartStoreState]").data || {}).data || {}).sixtyMinCart;
      if (auth.isAuthenticated && contexts && contexts.length && cart && cart.id) break;
      await sleep(1000);
    }
    if (!auth.isAuthenticated) { say("Please log in to Sixty60 on this page, then press the button in Reel Recipes again."); return; }
    if (!contexts || !contexts.length || !cart || !cart.id) { say("Couldn't load your Sixty60 stores or cart. Is a delivery address set?"); return; }
    const oneDay = ((ls("[EasyPeasyStore][0][cartStoreState]").data || {}).data || {}).oneDayCart || {};

    const added = [], missing = [], picks = [];
    for (const [idx, it] of items.entries()) {
      say(`Finding ${idx + 1} of ${items.length}: ${esc(it.n)}…`);
      try {
        const res = await post("/api/catalogue/get-products-filter", {
          storeContexts: contexts, forYouBonusBuyIds: [], filterData: { displayOptions: {}, filter: {
            showAllDisplayVariants: false, showNotRangedProducts: false, productListSource: { search: it.n },
            paginationOptions: { page: 0, pageSize: 10 }, sortOptions: null,
            filterOptions: { dealsOnly: false, serviceOptions: [], facetOptions: [] } } } });
        const products = (res.products || []).filter((p) => !p.outOfStock);
        const want = norm(it.n);
        const p = products.find((p) => norm(p.displayName || p.name) === want) ||
          products.find((p) => similar(p.displayName || p.name, it.n));
        if (!p) { missing.push(it.n); continue; }
        const qty = Math.max(1, parseInt(it.q || 1, 10));
        picks.push({ productId: p.id, quantity: qty, line: { id: "", status: "available", price: p.priceWithoutDecimal || Math.round((p.price || 0) * 100),
          priceFactor: p.priceFactor || 100, previousPrice: 0, productId: p.id, product: null, instruction: "", quantity: qty,
          specialInstruction: "", storeId: (p.store && p.store.storeId) || p.storeId || "", replacement: null,
          replacementPreferenceId: "", missionName: "", missionType: "", addToBasketType: "quick_add", serviceOptionId: SVC,
          isStockAvailable: true, requiresOver18: !!p.requiresOver18, isSponsoredProduct: false, deliveryDelayed: false,
          warning: "", availableForDelivery: true } });
        added.push(`${qty > 1 ? qty + " × " : ""}${p.displayName || p.name}`);
      } catch (e) {
        missing.push(it.n);
      }
      await sleep(250);  // gentle on Sixty60
    }

    if (!added.length) { say("None of the items were found on Sixty60."); return; }
    say("Adding to your cart…");
    // Re-read the cart right before saving, so anything changed on the site meanwhile is kept.
    const state = (ls("[EasyPeasyStore][0][cartStoreState]").data || {}).data || {};
    const fresh = state.sixtyMinCart && state.sixtyMinCart.id ? state.sixtyMinCart : cart;
    const oneDayNow = state.oneDayCart || oneDay;
    const lines = (fresh.lineItems || []).map((l) => Object.assign({}, l));
    for (const pk of picks) {
      const existing = lines.find((l) => l.productId === pk.productId);
      if (existing) existing.quantity = (existing.quantity || 0) + pk.quantity;
      else lines.push(pk.line);
    }
    try {
      await post("/api/cart/update-cart", { isNaiveUpdate: false, useV4: false, payload: {
        carts: [{ id: fresh.id, serviceOptionId: SVC, lineItems: lines },
                { id: oneDayNow.id || "", serviceOptionId: "one-day-delivery", lineItems: oneDayNow.lineItems || [] }],
        deliveryAddressId: fresh.deliveryAddressId || cart.deliveryAddressId || "", storeContexts: contexts } });
    } catch (e) {
      say("Sixty60 didn't accept the cart update (" + esc(e.message) + "). Nothing was changed.");
      return;
    }
    say(`Added ${added.length} item${added.length > 1 ? "s" : ""} to your Sixty60 cart:<br>• ${added.map(esc).join("<br>• ")}` +
        (missing.length ? `<br><br>Not found: ${missing.map(esc).join(", ")}` : "") +
        "<br><br>Reloading so your cart shows them. Check it and pay as usual.");
    await sleep(3500);
    location.reload();
  })();
})();
