"""Price comparison: search each store's own website API, then let Claude pick matching products."""
import json, logging, os, re, threading, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

import llm

log = logging.getLogger("recipe_reels.prices")
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux aarch64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36",
      "Accept": "application/json", "Content-Type": "application/json"}
CACHE = Path(os.environ.get("RECIPES_DIR", "/share/recipes")) / "price_cache.json"
_cache_lock = threading.Lock()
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
    return [{"name": p.get("displayName") or p.get("name"), **checkers_pack(p),
             "on_special": bool(p.get("isOnPromotion")), "in_stock": not p.get("outOfStock"), "url": checkers_url(p)}
            for p in r.json().get("products", [])]


def checkers_pack(p: dict) -> dict:
    """Meat is priced per kg but sold in packs, so work out what an average pack costs."""
    price, sizes = p.get("discountedPrice") or p.get("price"), p.get("variableWeightOptions")
    if not price or p.get("unitOfMeasure") != "KG" or not sizes:
        return {"price": price}
    kg = min((s["minimumValue"] + s["maximumValue"]) / 2000 for s in sizes)
    return {"price": round(price * kg, 2), "pack": f"about {kg:.2g} kg"}


def checkers_url(p: dict) -> str:
    """Product page link, same pattern as the website (opens in the Sixty60 app on a phone that has it)."""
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
        price = price and round(price, 2)
        out.append({"name": p.get("name"), "price": price,
                    "on_special": bool(p.get("potentialPromotions")),
                    "in_stock": (p.get("stock") or {}).get("stockLevelStatus", "inStock") != "outOfStock"})
    return out


def search_woolworths(term: str, **_) -> list[dict]:
    """The search service behind woolworths.co.za, with the public key its pages use. Woolworths has three regional price
    lists that differ by a few rand on some items; p30 is the one its site uses before a delivery address is set."""
    r = requests.get("https://wpkmgeuco-zone.cnstrc.com/v1/search/" + requests.utils.quote(term, safe=""),
                     params={"key": "key_tw9hKe0fkfgEf36D", "num_results_per_page": 8}, headers=UA, timeout=20)
    r.raise_for_status()
    found = [(p.get("value"), p.get("data", {})) for p in r.json()["response"]["results"]]
    return [{"name": name, "price": d.get("p30"), "on_special": bool(d.get("p30_wp")), "in_stock": True,
             "url": "https://www.woolworths.co.za/" + d["url"] if d.get("url") else None}
            for name, d in found if d.get("prodtype") == "Food"]


SEARCHERS = {"checkers": search_checkers, "pnp": search_pnp, "woolworths": search_woolworths}


def _load_cache() -> dict:
    try:
        return json.loads(CACHE.read_text())
    except Exception:
        return {}


def search_all(terms: list[str], stores: list[str], fresh: bool = False, **opts) -> tuple[dict, list[str]]:
    """({store: {term: [products]}}, stores that couldn't be reached). Cached for a day per store and term;
    fresh=True searches again."""
    now = time.time()
    keep = lambda hit: now - hit["at"] < CACHE_HOURS * 3600
    cache = {k: v for k, v in _load_cache().items() if keep(v)}
    active = [s for s in stores if s in SEARCHERS]
    key = lambda s, t: f"{s}|{opts.get('pnp_store_code', '') if s == 'pnp' else ''}|{t.lower()}"
    jobs = {key(s, t): (s, t) for s in active for t in terms if fresh or key(s, t) not in cache}

    def run(item):
        k, (s, t) = item
        try:
            return k, SEARCHERS[s](t, **opts)
        except Exception as e:
            log.warning("%s search for %r failed: %s", s, t, e)
            return k, None

    new, failed = {}, set()
    with ThreadPoolExecutor(max_workers=6) as pool:
        for k, products in pool.map(run, jobs.items()):
            if products is None:
                failed.add(k)
            else:
                new[k] = {"at": now, "products": products}
    with _cache_lock:  # merge, so two recipes priced at once don't drop each other's results
        merged = {k: v for k, v in _load_cache().items() if keep(v)} | new
        tmp = CACHE.with_suffix(".tmp")
        tmp.write_text(json.dumps(merged))
        tmp.replace(CACHE)
    cache |= new
    found, down = {}, []
    for s in active:
        if terms and all(key(s, t) in failed and key(s, t) not in cache for t in terms):
            down.append(s)
        else:
            found[s] = {t: (cache.get(key(s, t)) or {}).get("products", []) for t in terms}
    return found, down


MATCH_SCHEMA = llm.obj(lines={"type": "array", "items": llm.obj(
    ingredient={"type": "integer", "description": "The ingredient's number"},
    picks={"type": "array", "items": llm.obj(
        store={"type": "string"},
        product={"type": ["string", "null"], "description": "The candidate's id, or null if none fits"},
        qty={"type": "integer", "description": "Packs needed for the recipe amount, usually 1"})})})

MATCH_PROMPT = """You're pricing a South African grocery basket for a recipe.
For every ingredient and every store, choose the candidate product that a shopper would actually buy for this recipe:
the right item, a sensible pack size for the amount needed (smallest pack that covers it), prefer in-stock, and the cheapest when products are equivalent.
Use null if no candidate is a reasonable match. Return a line for every ingredient, with one pick per store.

Recipe ingredients:
{ingredients}

Candidates (JSON: store, then ingredient number, then products):
{candidates}"""


def amount(i: dict) -> str:
    return " ".join(x for x in [i.get("quantity"), i["item"]] if x)


def compare(recipe: dict, stores: list[str], fresh: bool = False, **opts) -> dict:
    ingredients = recipe.get("ingredients", [])
    found, down = search_all([i["item"] for i in ingredients], stores, fresh, **opts)
    # Claude picks by id, so product names, prices and links always come from the store and never from the model.
    by_id, candidates = {}, {}
    for s, terms in found.items():
        for n, i in enumerate(ingredients, 1):
            for p in terms[i["item"]]:
                if p.get("name") and p.get("price") is not None:
                    pid = f"{s[0]}{len(by_id) + 1}"
                    by_id[pid] = (s, n, p)
                    candidates.setdefault(s, {}).setdefault(n, []).append(
                        {"id": pid, "name": p["name"], "price": p["price"], "in_stock": p["in_stock"],
                         **({"pack": p["pack"]} if p.get("pack") else {})})
    chosen = {}
    for first in range(1, len(ingredients) + 1, 25):  # a week's list is too long for one answer
        some = {s: {n: c for n, c in by_n.items() if first <= n < first + 25} for s, by_n in candidates.items()}
        if not any(some.values()):
            continue
        answer = llm.ask(MATCH_PROMPT.format(
            ingredients="\n".join(f"{n}. {amount(i)}" for n, i in list(enumerate(ingredients, 1))[first - 1:first + 24]),
            candidates=json.dumps(some, ensure_ascii=False)), MATCH_SCHEMA)
        for line in answer["lines"]:
            for pk in line["picks"]:
                s, n, p = by_id.get(pk["product"], (None, None, None))
                if p and n == line["ingredient"]:
                    chosen[n, s] = (p, max(1, pk["qty"]))
    lines, totals = [], {s: {"total": 0.0, "missing": 0} for s in found}
    for n, i in enumerate(ingredients, 1):
        picks, costs = [], {}
        for s in found:
            p, qty = chosen.get((n, s), (None, 1))
            if not p:
                totals[s]["missing"] += 1
                picks.append({"store": s, "product": None})
                continue
            costs[s] = round(p["price"] * qty, 2)
            totals[s]["total"] = round(totals[s]["total"] + costs[s], 2)
            picks.append({"store": s, "product": p["name"], "unit_price": p["price"], "qty": qty, "cost": costs[s],
                          "url": p.get("url"), "pack": p.get("pack"), "on_special": p.get("on_special", False)})
        lines.append({"ingredient": amount(i), "picks": picks, "cheapest": min(costs, key=costs.get) if costs else None})
    # A basket with things missing looks cheap, so only compare the stores that found the most.
    fewest = min((t["missing"] for t in totals.values()), default=0)
    full = [s for s in totals if totals[s]["missing"] == fewest < len(ingredients)]
    best = min(full, key=lambda s: totals[s]["total"]) if full else None
    return {"at": time.time(), "stores": list(found), "lines": lines, "totals": totals, "cheapest_store": best,
            "unavailable": down, "skipped": [s for s in stores if s not in SEARCHERS]}
