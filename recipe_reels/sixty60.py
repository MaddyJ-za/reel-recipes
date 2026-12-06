"""Checkers Sixty60 cart filling.

Runs a headless Chromium on the Pi with a persistent profile, so the Sixty60 login (HttpOnly cookies and the
AWS WAF token) behaves exactly like a normal browser. All API calls are made from inside the page with fetch(),
the same requests the website itself sends. Payment and checkout are never touched.
"""
import json, logging, threading, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

log = logging.getLogger("recipe_reels.sixty60")
SITE = "https://www.checkers.co.za/"
PROFILE = Path("/data/sixty60-profile")
SVC = "sixty-min-delivery"

# Playwright's sync API must stay on one thread, so every browser job runs on this single worker.
_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="sixty60")
_state = {"ctx": None, "page": None, "pw": None, "otp_ref": None, "last_used": 0.0}
_otp = {"code": None, "event": threading.Event()}


def _page():
    if _state["page"] is None:
        from playwright.sync_api import sync_playwright
        _state["pw"] = sync_playwright().start()
        PROFILE.mkdir(parents=True, exist_ok=True)
        _state["ctx"] = _state["pw"].chromium.launch_persistent_context(
            str(PROFILE), headless=True, locale="en-ZA", timezone_id="Africa/Johannesburg",
            viewport={"width": 1280, "height": 900},
            args=["--disable-blink-features=AutomationControlled", "--no-sandbox"])
        _state["page"] = _state["ctx"].pages[0] if _state["ctx"].pages else _state["ctx"].new_page()
        _state["page"].goto(SITE, wait_until="domcontentloaded", timeout=60000)
        _state["page"].wait_for_timeout(4000)  # let the WAF token and app state load
    _state["last_used"] = time.time()
    return _state["page"]


def _close():
    try:
        if _state["ctx"]:
            _state["ctx"].close()
        if _state["pw"]:
            _state["pw"].stop()
    finally:
        _state.update(ctx=None, page=None, pw=None)


def _api(path: str, body: dict) -> dict:
    """POST to the site's own API from inside the page (same cookies, same WAF token)."""
    res = _page().evaluate("""async ([path, body]) => {
        const r = await fetch(path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
        const t = await r.text();
        return {status: r.status, text: t};
    }""", [path, body])
    try:
        data = json.loads(res["text"]) if res["text"] else {}
    except ValueError:
        data = {"raw": res["text"][:500]}
    if res["status"] >= 400:
        raise RuntimeError(f"Sixty60 {path} returned {res['status']}: {str(data)[:300]}")
    return data


def _app_state() -> dict:
    """The website keeps login and cart state in localStorage; read the parts we need."""
    raw = _page().evaluate("""() => ({
        auth: localStorage.getItem('[EasyPeasyStore][0][auth]'),
        cart: localStorage.getItem('[EasyPeasyStore][0][cartStoreState]')})""")
    auth = json.loads(raw["auth"] or "{}").get("data", {})
    cart = json.loads(raw["cart"] or "{}").get("data", {}).get("data", {})
    return {"auth": auth, "cart": cart}


def _logged_in() -> bool:
    return bool(_app_state()["auth"].get("isAuthenticated"))


# ---- login ---------------------------------------------------------------------------------------------

def _request_otp(mobile: str) -> str:
    _page().reload(wait_until="domcontentloaded")
    _page().wait_for_timeout(3000)
    if _logged_in():
        return "already logged in"
    data = _api("/api/login/request-mobile-otp", {"mobileNumber": mobile})
    ref = _find_key(data, "otpreference") or _find_key(data, "reference")
    if not ref:
        raise RuntimeError(f"Sixty60 didn't return an OTP reference: {str(data)[:300]}")
    _state["otp_ref"] = ref
    return "pin sent"


def _find_key(obj, name: str):
    """Find a value by key name anywhere in the response (the exact nesting isn't documented)."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k.lower() == name and isinstance(v, (str, int)):
                return str(v)
        for v in obj.values():
            hit = _find_key(v, name)
            if hit:
                return hit
    elif isinstance(obj, list):
        for v in obj:
            hit = _find_key(v, name)
            if hit:
                return hit
    return None


def _verify_otp(mobile: str, code: str):
    if not _state["otp_ref"]:
        raise RuntimeError("No PIN was requested")
    _api("/api/login/verify-otp", {"OTP": code, "OTPReference": _state["otp_ref"], "mobileNumber": mobile, "isEmail": False})
    _state["otp_ref"] = None
    _page().reload(wait_until="domcontentloaded")  # let the site load the profile and cart into localStorage
    _page().wait_for_timeout(5000)
    if not _logged_in():
        raise RuntimeError("Sixty60 accepted the PIN but the site doesn't show you as logged in")


def submit_otp(code: str):
    """Called when the PIN arrives (iPhone Shortcut or typed on the Reel Recipes page)."""
    _otp["code"] = code.strip()
    _otp["event"].set()


def normalise_mobile(raw: str) -> str:
    """Sixty60 is South African: accept 083 123 4567, 0831234567, 27831234567 or +27831234567, send +27831234567
    (the same conversion the website does)."""
    digits = "".join(ch for ch in (raw or "") if ch.isdigit())
    if digits.startswith("27") and len(digits) == 11:
        return "+" + digits
    if digits.startswith("0") and len(digits) == 10:
        return "+27" + digits[1:]
    if len(digits) == 9:
        return "+27" + digits
    if not digits:
        return ""
    raise RuntimeError(f"sixty60_mobile doesn't look like a South African mobile number: {raw!r}")


def ensure_login(mobile: str, notify, wait_seconds: int = 300):
    """Log in if needed: request a PIN, then wait for it to be forwarded."""
    mobile = normalise_mobile(mobile)
    if _worker.submit(_logged_in_safe).result():
        return
    if not mobile:
        raise RuntimeError("Set sixty60_mobile in the add-on settings first")
    _otp["event"].clear()
    _otp["code"] = None
    status = _worker.submit(_request_otp, mobile).result()
    if status == "already logged in":
        return
    notify("Reel Recipes: Sixty60 PIN needed",
           "Sixty60 sent a PIN to your phone. If your iPhone shortcut forwards it, nothing to do. "
           "Otherwise open Reel Recipes and type it in under Sixty60.")
    if not _otp["event"].wait(wait_seconds):
        raise RuntimeError("No Sixty60 PIN arrived within 5 minutes")
    _worker.submit(_verify_otp, mobile, _otp["code"]).result()


def _logged_in_safe() -> bool:
    try:
        return _logged_in()
    except Exception:
        log.exception("Browser check failed; restarting the browser")
        _close()
        return _logged_in()


def waiting_for_pin() -> bool:
    return _state["otp_ref"] is not None


# ---- products and cart -----------------------------------------------------------------------------------

def _search(term: str, contexts: list) -> list:
    body = {"storeContexts": contexts, "filterData": {"filter": {
        "showAllDisplayVariants": False, "showNotRangedProducts": False,
        "productListSource": {"search": term}, "paginationOptions": {"page": 0, "pageSize": 8},
        "filterOptions": {"dealsOnly": False, "serviceOptions": [], "facetOptions": []}, "sortOptions": None},
        "displayOptions": {}}, "forYouBonusBuyIds": []}
    out = []
    for p in _api("/api/catalogue/get-products-filter", body).get("products", []):
        if p.get("outOfStock"):
            continue
        out.append({"id": p["id"], "name": p.get("displayName") or p.get("name"),
                    "price": p.get("discountedPrice") or p.get("price"), "priceCents": p.get("priceWithoutDecimal"),
                    "priceFactor": p.get("priceFactor", 100), "storeId": (p.get("store") or {}).get("storeId") or p.get("storeId"),
                    "requiresOver18": bool(p.get("requiresOver18"))})
    return out


def _line_item(prod: dict, qty: int) -> dict:
    # Same shape the website sends when you tap "Add".
    return {"id": "", "status": "available", "price": prod.get("priceCents") or int(round((prod.get("price") or 0) * 100)),
            "priceFactor": prod.get("priceFactor", 100), "previousPrice": 0, "productId": prod["id"], "product": None,
            "instruction": "", "quantity": qty, "specialInstruction": "", "storeId": prod.get("storeId") or "",
            "replacement": None, "replacementPreferenceId": "", "missionName": "", "missionType": "",
            "addToBasketType": "quick_add", "serviceOptionId": SVC, "isStockAvailable": True,
            "requiresOver18": prod.get("requiresOver18", False), "isSponsoredProduct": False, "deliveryDelayed": False,
            "warning": "", "availableForDelivery": True}


def _add_to_cart(picks: list[tuple[dict, int]]) -> int:
    """Merge the picked products into the current Sixty60 cart (adds to quantities already there)."""
    _page().reload(wait_until="domcontentloaded")
    _page().wait_for_timeout(4000)
    state = _app_state()
    cart = state["cart"]
    sixty, oneday = cart.get("sixtyMinCart") or {}, cart.get("oneDayCart") or {}
    if not sixty.get("id"):
        raise RuntimeError("Couldn't read your Sixty60 cart. Is a delivery address set in the Sixty60 app?")
    existing = [dict(li) for li in (sixty.get("lineItems") or [])]
    by_id = {li["productId"]: li for li in existing}
    for prod, qty in picks:
        if prod["id"] in by_id:
            by_id[prod["id"]]["quantity"] = int(by_id[prod["id"]].get("quantity", 0)) + qty
        else:
            li = _line_item(prod, qty)
            existing.append(li)
            by_id[prod["id"]] = li
    payload = {"carts": [
        {"id": sixty["id"], "serviceOptionId": SVC, "lineItems": existing},
        {"id": oneday.get("id", ""), "serviceOptionId": "one-day-delivery", "lineItems": oneday.get("lineItems") or []}],
        "deliveryAddressId": sixty.get("deliveryAddressId") or "",
        "storeContexts": _store_contexts_from_page()}
    _api("/api/cart/update-cart", {"payload": payload, "isNaiveUpdate": False, "useV4": False})
    return len(picks)


def _store_contexts_from_page() -> list:
    """The stores serving the user's delivery address, as the website keeps them (same list it sends with cart updates)."""
    raw = _page().evaluate("() => localStorage.getItem('[EasyPeasyStore][0][catalogueStore]')")
    try:
        ctx = json.loads(raw or "{}").get("data", {}).get("data", {}).get("storeContexts")
    except ValueError:
        ctx = None
    if not ctx:
        raise RuntimeError("Couldn't read your Sixty60 stores. Is a delivery address set in the Sixty60 app?")
    return ctx


PICK_TOOL = {
    "name": "pick_products",
    "description": "Choose the Sixty60 product to buy for each ingredient.",
    "input_schema": {"type": "object", "properties": {"picks": {"type": "array", "items": {"type": "object", "properties": {
        "ingredient": {"type": "string"},
        "product_id": {"type": ["string", "null"], "description": "id of the chosen candidate, or null to skip"},
        "qty": {"type": "integer"},
        "reason": {"type": "string", "description": "Only if skipped: why (e.g. pantry staple, no match)"},
    }, "required": ["ingredient", "product_id", "qty"]}}}, "required": ["picks"]},
}

PICK_PROMPT = """You're filling a Checkers Sixty60 basket for this recipe. For each ingredient pick the candidate a shopper would buy:
right item, smallest pack that covers the recipe amount, cheapest when equivalent. qty = packs needed (usually 1).
Use null for no reasonable match. Skip salt, pepper, water and cooking oil unless the recipe needs an unusual amount.

Ingredients:
{ingredients}

Candidates per ingredient (JSON, use the id):
{candidates}"""


def fill_cart(recipe: dict, mobile: str, claude, model: str, notify) -> dict:
    ensure_login(mobile, notify)
    ingredients = recipe.get("ingredients", [])

    def search_all():
        contexts = _store_contexts_from_page()
        return {i["item"]: _search(i["item"], contexts) for i in ingredients}

    candidates = _worker.submit(search_all).result()
    msg = claude.messages.create(
        model=model, max_tokens=4000, tools=[PICK_TOOL], tool_choice={"type": "tool", "name": "pick_products"},
        messages=[{"role": "user", "content": PICK_PROMPT.format(
            ingredients="\n".join(f"- {' '.join(x for x in [i.get('quantity'), i['item']] if x)}" for i in ingredients),
            candidates=json.dumps({k: [{kk: p[kk] for kk in ('id', 'name', 'price')} for p in v] for k, v in candidates.items()},
                                  ensure_ascii=False))}])
    picks = next(b.input for b in msg.content if b.type == "tool_use")["picks"]
    by_id = {p["id"]: p for v in candidates.values() for p in v}
    chosen, skipped = [], []
    for p in picks:
        prod = by_id.get(p.get("product_id") or "")
        if prod:
            chosen.append((prod, max(1, int(p.get("qty") or 1))))
        else:
            skipped.append(f"{p.get('ingredient')}" + (f" ({p['reason']})" if p.get("reason") else ""))
    if chosen:
        _worker.submit(_add_to_cart, chosen).result()
    total = sum((prod.get("price") or 0) * q for prod, q in chosen)
    return {"added": [f"{q} × {prod['name']}" for prod, q in chosen], "skipped": skipped, "total": round(total, 2)}


def status() -> dict:
    try:
        return {"logged_in": _worker.submit(_logged_in_safe).result(timeout=90), "waiting_for_pin": waiting_for_pin()}
    except Exception as e:
        return {"logged_in": False, "error": str(e)}
