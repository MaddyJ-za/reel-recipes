"""Price comparison: search each store's own website API, then let Claude pick matching products."""
import json, logging, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

log = logging.getLogger("recipe_reels.prices")
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux aarch64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36",
      "Accept": "application/json", "Content-Type": "application/json"}
CACHE = Path("/share/recipes/price_cache.json")
CACHE_HOURS = 24
STORE_NAMES = {"checkers": "Checkers", "pnp": "Pick n Pay", "woolworths": "Woolworths"}


def search_checkers(term: str, **_) -> list[dict]:
    body = {"storeContexts": [], "filterData": {"filter": {
        "showAllDisplayVariants": False, "showNotRangedProducts": False,
        "productListSource": {"search": term}, "paginationOptions": {"page": 0, "pageSize": 8},
        "filterOptions": {"dealsOnly": False, "serviceOptions": [], "facetOptions": []}, "sortOptions": None},
        "displayOptions": {}}, "forYouBonusBuyIds": []}
    r = requests.post("https://www.checkers.co.za/api/catalogue/get-products-filter", json=body, headers=UA, timeout=20)
    r.raise_for_status()
    return [{"name": p.get("displayName") or p.get("name"), "price": p.get("discountedPrice") or p.get("price"),
             "on_special": bool(p.get("isOnPromotion")), "in_stock": not p.get("outOfStock"), "url": checkers_url(p)}
            for p in r.json().get("products", [])]


def checkers_url(p: dict) -> str:
    """Product page link, same pattern as the website (opens in the Sixty60 app on a phone that has it)."""
    import re
    name = p.get("displayName") or p.get("name") or ""
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    art = p.get("articleNumber")
    if art:
        return f"https://www.checkers.co.za/product/{slug}-{art}{p.get('unitOfMeasure') or 'EA'}"
    return "https://www.checkers.co.za/search?Search=" + requests.utils.quote(name)


def search_pnp(term: str, pnp_store_code: str = "WC21", **_) -> list[dict]:
    r = requests.post("https://www.pnp.co.za/pnphybris/v2/pnp-spa/products/search",
                      params={"query": term, "pageSize": 8, "currentPage": 0, "lang": "en", "curr": "ZAR",
                              "storeCode": pnp_store_code, "fields": "FULL"},
                      data="{}", headers=UA, timeout=20)
    r.raise_for_status()
    out = []
    for p in r.json().get("products", []):
        price = (p.get("price") or {}).get("value")
        out.append({"name": p.get("name"), "price": price,
                    "on_special": bool(p.get("potentialPromotions")),
                    "in_stock": (p.get("stock") or {}).get("stockLevelStatus", "inStock") != "outOfStock"})
    return out


SEARCHERS = {"checkers": search_checkers, "pnp": search_pnp}  # Woolworths: not yet, needs a delivery address


def _load_cache() -> dict:
    try:
        return json.loads(CACHE.read_text())
    except Exception:
        return {}


def search_all(terms: list[str], stores: list[str], **opts) -> dict:
    """{store: {term: [products]}}, cached for a day per store+term."""
    cache, now = _load_cache(), time.time()
    jobs = {}
    for s in stores:
        if s not in SEARCHERS:
            continue
        for t in terms:
            key = f"{s}|{opts.get('pnp_store_code', '') if s == 'pnp' else ''}|{t.lower()}"
            hit = cache.get(key)
            if hit and now - hit["at"] < CACHE_HOURS * 3600:
                continue
            jobs[key] = (s, t)

    def run(item):
        key, (s, t) = item
        try:
            return key, SEARCHERS[s](t, **opts)
        except Exception as e:
            log.warning("%s search for %r failed: %s", s, t, e)
            return key, None

    with ThreadPoolExecutor(max_workers=6) as pool:
        for key, products in pool.map(run, jobs.items()):
            if products is not None:
                cache[key] = {"at": now, "products": products}
    CACHE.write_text(json.dumps(cache))
    out = {}
    for s in stores:
        if s in SEARCHERS:
            key_prefix = f"{s}|{opts.get('pnp_store_code', '') if s == 'pnp' else ''}|"
            out[s] = {t: (cache.get(key_prefix + t.lower()) or {}).get("products", []) for t in terms}
    return out


MATCH_TOOL = {
    "name": "price_basket",
    "description": "For each ingredient and store, pick the best matching product and how many to buy.",
    "input_schema": {"type": "object", "properties": {"lines": {"type": "array", "items": {
        "type": "object", "properties": {
            "ingredient": {"type": "string"},
            "picks": {"type": "array", "items": {"type": "object", "properties": {
                "store": {"type": "string"},
                "product": {"type": ["string", "null"], "description": "Exact product name from the candidates, or null if none fits"},
                "unit_price": {"type": ["number", "null"]},
                "qty": {"type": "integer", "description": "Packs needed for the recipe amount (usually 1)"},
            }, "required": ["store", "product"]}},
        }, "required": ["ingredient", "picks"]}}}, "required": ["lines"]},
}

MATCH_PROMPT = """You're pricing a South African grocery basket for a recipe.
For every ingredient and every store, choose the candidate product that a shopper would actually buy for this recipe:
the right item, a sensible pack size for the amount needed (smallest pack that covers it), prefer in-stock, and the cheapest when products are equivalent.
Use null if no candidate is a reasonable match. Copy the product name and unit price exactly from the candidates.
Skip nothing: return a line for every ingredient.

Recipe ingredients:
{ingredients}

Candidates per store and search term (JSON):
{candidates}"""


def compare(recipe: dict, stores: list[str], claude, model: str, **opts) -> dict:
    ingredients = recipe.get("ingredients", [])
    terms = [i["item"] for i in ingredients]
    found = search_all(terms, stores, **opts)
    active = [s for s in stores if s in found]
    msg = claude.messages.create(
        model=model, max_tokens=8000, tools=[MATCH_TOOL], tool_choice={"type": "tool", "name": "price_basket"},
        messages=[{"role": "user", "content": MATCH_PROMPT.format(
            ingredients="\n".join(f"- {' '.join(x for x in [i.get('quantity'), i['item']] if x)}" for i in ingredients),
            candidates=json.dumps(found, ensure_ascii=False))}])
    lines = next(b.input for b in msg.content if b.type == "tool_use")["lines"]
    totals = {s: {"total": 0.0, "missing": 0} for s in active}
    urls = {(s, prod["name"]): prod.get("url") for s in found for prods in found[s].values() for prod in prods}
    for line in lines:
        for pk in line.get("picks", []):
            if pk.get("product"):
                pk["url"] = urls.get((pk.get("store"), pk["product"]))
        prices = {}
        for p in line.get("picks", []):
            s = p.get("store")
            if s not in totals:
                continue
            if p.get("product") and p.get("unit_price") is not None:
                cost = round(p["unit_price"] * max(1, p.get("qty") or 1), 2)
                p["cost"] = cost
                totals[s]["total"] += cost
                prices[s] = cost
            else:
                totals[s]["missing"] += 1
        line["cheapest"] = min(prices, key=prices.get) if prices else None
    for s in totals:
        totals[s]["total"] = round(totals[s]["total"], 2)
    complete = [s for s in active if totals[s]["missing"] == 0] or active
    best = min(complete, key=lambda s: totals[s]["total"]) if complete else None
    return {"at": time.time(), "stores": active, "lines": lines, "totals": totals, "cheapest_store": best,
            "skipped": [s for s in stores if s not in SEARCHERS]}
