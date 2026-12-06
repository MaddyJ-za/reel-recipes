"""Reel Recipes: Instagram reel link in, saved recipe and shopping list out."""
import asyncio, json, os, re, logging, time
from pathlib import Path

import anthropic, requests, yt_dlp
import prices
import sixty60
from aiohttp import web

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger("recipe_reels")

HA = "http://supervisor/core/api"
HA_HEADERS = {"Authorization": f"Bearer {os.environ['SUPERVISOR_TOKEN']}"}
SHARE_TOKEN = os.environ.get("SHARE_TOKEN", "")
SHOPPING_LIST = os.environ.get("SHOPPING_LIST", "todo.shopping_list")
MODEL = os.environ.get("CLAUDE_MODEL", "claude-haiku-5-5")
STORES = json.loads(os.environ.get("STORES") or '["checkers","pnp"]')
PNP_STORE_CODE = os.environ.get("PNP_STORE_CODE") or "WC21"
SIXTY60_MOBILE = os.environ.get("SIXTY60_MOBILE", "").strip()
_cart_lock = __import__("threading").Lock()
RECIPES = Path("/share/recipes")
RECIPES.mkdir(parents=True, exist_ok=True)
claude = anthropic.Anthropic()

RECIPE_TOOL = {
    "name": "save_recipe",
    "description": "Save the recipe found in an Instagram caption.",
    "input_schema": {
        "type": "object",
        "properties": {
            "found": {"type": "boolean", "description": "False if the caption has no usable recipe (e.g. 'recipe on my blog', 'comment RECIPE')."},
            "title": {"type": "string"},
            "servings": {"type": "string"},
            "ingredients": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "item": {"type": "string", "description": "Ingredient name, e.g. 'red onion'"},
                        "quantity": {"type": "string", "description": "Amount with metric units where possible, e.g. '2' or '250 g'"},
                        "note": {"type": "string", "description": "Prep note, e.g. 'finely chopped'"},
                    },
                    "required": ["item"],
                },
            },
            "method": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["found"],
    },
}

PROMPT = """Extract the recipe from this Instagram caption (and comments, if included). Use only what the caption says; never invent ingredients or steps.
If the caption doesn't contain the actual ingredient list, set found=false.
Convert cups/oz/lb to metric where sensible. South African English.

Caption:
{caption}"""


def ydl_opts(**extra) -> dict:
    opts = {"skip_download": True, "quiet": True, **extra}
    cookies = Path("/share/recipes/instagram_cookies.txt")
    if cookies.exists():
        opts["cookiefile"] = str(cookies)
    return opts


def fetch_caption(url: str) -> dict:
    with yt_dlp.YoutubeDL(ydl_opts()) as ydl:
        info = ydl.extract_info(url, download=False)
    return {"caption": info.get("description") or "", "thumbnail": info.get("thumbnail"),
            "uploader": info.get("uploader") or info.get("channel")}


def fetch_comments(url: str, uploader: str | None) -> str:
    """Fallback: the creator's own comments (often a pinned recipe) first, then top comments."""
    try:
        with yt_dlp.YoutubeDL(ydl_opts(getcomments=True)) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception:
        log.exception("Comment fetch failed for %s", url)
        return ""
    comments = info.get("comments") or []
    owner = (uploader or "").lower()
    def by_creator(c):
        return owner and owner in {(c.get("author") or "").lower(), (c.get("author_id") or "").lower()}
    mine = [c for c in comments if by_creator(c) or c.get("is_pinned") or c.get("author_is_uploader")]
    others = [c for c in comments if c not in mine][:30]
    parts = [f"[creator/pinned] {c.get('text', '')}" for c in mine] + [f"[comment] {c.get('text', '')}" for c in others]
    log.info("Fetched %d comments (%d by creator/pinned)", len(comments), len(mine))
    return "\n\n".join(parts)


def extract(caption: str) -> dict:
    msg = claude.messages.create(
        model=MODEL, max_tokens=4000, tools=[RECIPE_TOOL],
        tool_choice={"type": "tool", "name": "save_recipe"},
        messages=[{"role": "user", "content": PROMPT.format(caption=caption)}],
    )
    return next(b.input for b in msg.content if b.type == "tool_use")


def ha_service(domain: str, service: str, data: dict):
    r = requests.post(f"{HA}/services/{domain}/{service}", headers=HA_HEADERS, json=data, timeout=15)
    r.raise_for_status()


def notify(title: str, message: str):
    ha_service("persistent_notification", "create", {"title": title, "message": message})


def save(recipe: dict, url: str, meta: dict) -> Path:
    slug = re.sub(r"[^a-z0-9]+", "-", recipe["title"].lower()).strip("-")[:60] or "recipe"
    lines = [f"# {recipe['title']}", "", f"[Original reel]({url})" + (f" by {meta['uploader']}" if meta.get("uploader") else "")]
    if recipe.get("servings"):
        lines += ["", f"Serves {recipe['servings']}"]
    lines += ["", "## Ingredients"]
    for i in recipe.get("ingredients", []):
        lines.append("- " + " ".join(x for x in [i.get("quantity"), i["item"]] if x) + (f", {i['note']}" if i.get("note") else ""))
    lines += ["", "## Method"] + [f"{n}. {s}" for n, s in enumerate(recipe.get("method", []), 1)]
    md = "\n".join(lines)
    (RECIPES / f"{slug}.md").write_text(md)
    (RECIPES / f"{slug}.json").write_text(json.dumps({**recipe, "url": url, **meta}, indent=2))
    return slug, md


def process(url: str):
    try:
        meta = fetch_caption(url)
        recipe = extract(meta["caption"]) if meta["caption"].strip() else {"found": False}
        if not recipe.get("found") or not recipe.get("ingredients"):
            comments = fetch_comments(url, meta.get("uploader"))
            if comments:
                recipe = extract(meta["caption"] + "\n\n--- Comments (prefer the creator's own or pinned comment) ---\n" + comments)
        if not recipe.get("found") or not recipe.get("ingredients"):
            return notify("Reel Recipes", f"No recipe in the caption or comments of {url} (it may be on a blog or sent by DM).")
        slug, md = save(recipe, url, meta)
        for i in recipe["ingredients"]:
            name = " ".join(x for x in [i.get("quantity"), i["item"]] if x)
            # The built-in Shopping list doesn't support item descriptions, so only send the name
            ha_service("todo", "add_item", {"entity_id": SHOPPING_LIST, "item": name})
        notify(f"Added: {recipe['title']}", md)
        log.info("Saved %s (%d ingredients)", recipe["title"], len(recipe["ingredients"]))
        compare_prices(slug, notify_result=True)
    except Exception as e:  # report every failure in HA rather than failing silently
        log.exception("Failed on %s", url)
        notify("Reel Recipes failed", f"{url}\n\n{e}")


def money(v) -> str:
    return f"R{v:,.2f}".replace(",", " ")


def compare_prices(slug: str, notify_result: bool = False):
    try:
        recipe = json.loads((RECIPES / f"{slug}.json").read_text())
        result = prices.compare(recipe, STORES, claude, MODEL, pnp_store_code=PNP_STORE_CODE)
        (RECIPES / f"{slug}.prices.json").write_text(json.dumps(result, indent=2))
        log.info("Priced %s: %s", slug, {s: t["total"] for s, t in result["totals"].items()})
        if notify_result and result.get("cheapest_store"):
            best = result["cheapest_store"]
            parts = [f"{prices.STORE_NAMES[s]} {money(t['total'])}" + (f" ({t['missing']} not found)" if t["missing"] else "")
                     for s, t in result["totals"].items()]
            notify(f"Cheapest for {recipe['title']}: {prices.STORE_NAMES[best]}", " · ".join(parts))
    except Exception as e:
        log.exception("Price comparison failed for %s", slug)
        if notify_result:
            notify("Reel Recipes: price check failed", f"{slug}\n\n{e}")


def fill_sixty60(slug: str):
    if not _cart_lock.acquire(blocking=False):
        return notify("Reel Recipes", "A Sixty60 cart update is already running; try again in a minute.")
    try:
        recipe = json.loads((RECIPES / f"{slug}.json").read_text())
        r = sixty60.fill_cart(recipe, SIXTY60_MOBILE, claude, MODEL, notify)
        msg = f"Added {len(r['added'])} items (about {money(r['total'])}). Open the Sixty60 app to check the cart and pay.\n\n" + "\n".join(f"- {a}" for a in r["added"])
        if r["skipped"]:
            msg += "\n\nSkipped: " + ", ".join(r["skipped"])
        notify(f"Sixty60 cart: {recipe['title']}", msg)
    except Exception as e:
        log.exception("Sixty60 cart failed for %s", slug)
        notify("Reel Recipes: Sixty60 cart failed", str(e))
    finally:
        _cart_lock.release()


def pin_from(text: str):
    m = re.search(r"\b(\d{4,6})\b", text or "")
    return m.group(1) if m else None


async def handle_otp(request: web.Request):
    """iPhone Shortcut endpoint: forwards the Sixty60 SMS (or just the PIN)."""
    if not SHARE_TOKEN or request.headers.get("X-Token") != SHARE_TOKEN:
        return web.json_response({"error": "bad token"}, status=401)
    body = await request.json() if request.can_read_body else {}
    pin = pin_from(body.get("code") or body.get("message") or "")
    if not pin:
        return web.json_response({"error": "no PIN found"}, status=400)
    sixty60.submit_otp(pin)
    return web.json_response({"status": "ok"})


INGRESS_IP = "172.30.32.2"  # Home Assistant's ingress proxy


def find_link(text: str):
    m = re.search(r"https?://(www\.)?instagram\.com/\S+", text or "")
    return m.group(0) if m else None


async def handle(request: web.Request):
    """iPhone shortcut endpoint."""
    if SHARE_TOKEN and request.headers.get("X-Token") != SHARE_TOKEN:
        return web.json_response({"error": "bad token"}, status=401)
    body = await request.json() if request.can_read_body else {}
    url = find_link(body.get("url", ""))
    if not url:
        return web.json_response({"error": "no Instagram link"}, status=400)
    asyncio.get_running_loop().run_in_executor(None, process, url)
    return web.json_response({"status": "working on it", "url": url})


def load_recipes():
    out = []
    for f in sorted(RECIPES.glob("*.json"), key=lambda f: f.stat().st_mtime, reverse=True):
        if "." in f.stem or f.stem == "price_cache":  # skip price files, only recipes
            continue
        try:
            out.append({**json.loads(f.read_text()), "slug": f.stem})
        except Exception:
            pass
    return out


CSS = """body{font-family:system-ui,sans-serif;margin:0;padding:16px;background:var(--primary-background-color,#fafafa);color:#222;max-width:900px}
h1{font-size:1.5em}form{display:flex;gap:8px;margin:16px 0}input{flex:1;padding:10px;font-size:1em;border:1px solid #ccc;border-radius:8px}
button{padding:10px 16px;border:0;border-radius:8px;background:#03a9f4;color:#fff;font-size:1em;cursor:pointer}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(200px,1fr));gap:12px}
.card{background:#fff;border-radius:12px;box-shadow:0 1px 3px #0002;overflow:hidden;text-decoration:none;color:inherit}
.card img{width:100%;height:150px;object-fit:cover;background:#eee}.card div{padding:10px;font-weight:600}
.msg{padding:10px;background:#e1f5fe;border-radius:8px}
table.prices{border-collapse:collapse;width:100%;background:#fff;border-radius:8px;overflow:hidden;font-size:.95em}
.prices th,.prices td{padding:8px;border-bottom:1px solid #eee;text-align:left;vertical-align:top}
.prices td small{display:block;color:#777;font-size:.8em}.prices .best{background:#e8f5e9}.prices .none{color:#aaa}
.prices .total td{border-top:2px solid #ccc}.muted{color:#777;font-size:.9em}a{color:#0288d1}li{margin:4px 0}"""


def page(title: str, body: str) -> web.Response:
    html = f"<!doctype html><html><head><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>{title}</title><style>{CSS}</style></head><body>{body}</body></html>"
    return web.Response(text=html, content_type="text/html")


def esc(s) -> str:
    import html
    return html.escape(str(s or ""))


async def ui_home(request: web.Request):
    msg = '<p class=msg>Working on it. You will get a notification, then refresh this page.</p>' if "added" in request.query else ""
    cards = "".join(
        f'<a class=card href="recipe/{esc(r["slug"])}"><img src="{esc(r.get("thumbnail"))}" referrerpolicy=no-referrer alt=""><div>{esc(r.get("title"))}</div></a>'
        for r in load_recipes()) or "<p>No recipes yet. Paste a reel link above, or share one from Instagram.</p>"
    return page("Reel Recipes", f"""<h1>Reel Recipes</h1>{msg}
<form method=post action="add"><input name=url placeholder="Paste an Instagram reel link" required><button>Add recipe</button></form>
<div class=grid>{cards}</div>""")


async def ui_add(request: web.Request):
    if request.remote != INGRESS_IP:
        return web.Response(status=403)
    url = find_link((await request.post()).get("url", ""))
    if url:
        asyncio.get_running_loop().run_in_executor(None, process, url)
    raise web.HTTPSeeOther("./?added=1")


async def ui_recipe(request: web.Request):
    slug = request.match_info["slug"]
    f = RECIPES / f"{slug}.json"
    if not re.fullmatch(r"[a-z0-9-]+", slug) or not f.exists():
        raise web.HTTPNotFound()
    r = json.loads(f.read_text())
    ing = "".join(f"<li>{esc(' '.join(x for x in [i.get('quantity'), i['item']] if x))}{(', ' + esc(i['note'])) if i.get('note') else ''}</li>" for i in r.get("ingredients", []))
    steps = "".join(f"<li>{esc(s)}</li>" for s in r.get("method", []))
    serves = f"<p>Serves {esc(r['servings'])}</p>" if r.get("servings") else ""
    prices_html = price_table(slug) + sixty60_box(slug, request)
    if "checking" in request.query:
        prices_html = "<p class=msg>Checking prices, this takes about 30 seconds. Refresh to see them.</p>" + prices_html
    return page(r.get("title", "Recipe"), f"""<p><a href="../">&larr; All recipes</a></p><h1>{esc(r.get('title'))}</h1>
<p><a href="{esc(r.get('url'))}" target=_blank>Original reel</a>{' by ' + esc(r.get('uploader')) if r.get('uploader') else ''}</p>{serves}
<h2>Ingredients</h2><ul>{ing}</ul>{prices_html}<h2>Method</h2><ol>{steps}</ol>""")


def price_table(slug: str) -> str:
    button = f'<form method=post action="../compare/{esc(slug)}"><button>Check prices now</button></form>'
    f = RECIPES / f"{slug}.prices.json"
    if not f.exists():
        return f"<h2>Prices</h2><p>Not checked yet.</p>{button}"
    p = json.loads(f.read_text())
    stores = p["stores"]
    head = "".join(f"<th>{esc(prices.STORE_NAMES[s])}</th>" for s in stores)
    rows = ""
    for line in p["lines"]:
        picks = {x.get("store"): x for x in line.get("picks", [])}
        cells = ""
        for s in stores:
            x = picks.get(s) or {}
            if x.get("product"):
                best = " class=best" if line.get("cheapest") == s else ""
                qty = f"{x.get('qty')} × " if (x.get("qty") or 1) > 1 else ""
                cells += f"<td{best}>{money(x.get('cost', 0))}<small>{qty}{esc(x['product'])}</small></td>"
            else:
                cells += "<td class=none>not found</td>"
        rows += f"<tr><td>{esc(line.get('ingredient'))}</td>{cells}</tr>"
    totals = "".join(
        f"<td{' class=best' if p.get('cheapest_store') == s else ''}><b>{money(p['totals'][s]['total'])}</b>"
        + (f"<small>{p['totals'][s]['missing']} not found</small>" if p['totals'][s]['missing'] else "") + "</td>"
        for s in stores)
    when = time.strftime("%d %b %H:%M", time.localtime(p["at"]))
    note = " Woolworths isn't supported yet." if "woolworths" in p.get("skipped", []) else ""
    return f"""<h2>Prices</h2><table class=prices><tr><th>Ingredient</th>{head}</tr>{rows}
<tr class=total><td>Total</td>{totals}</tr></table><p class=muted>Checked {when}.{note}</p>{button}"""


def sixty60_box(slug: str, request) -> str:
    if not SIXTY60_MOBILE:
        return "<h2>Sixty60</h2><p class=muted>Add your mobile number as sixty60_mobile in the add-on settings to fill your Sixty60 cart from here.</p>"
    note = "<p class=msg>Filling your Sixty60 cart. You'll get a notification when it's done.</p>" if "carting" in request.query else ""
    pin = ""
    if sixty60.waiting_for_pin():
        pin = ('<form method=post action="../otp"><input name=code inputmode=numeric placeholder="Sixty60 PIN from your SMS" required>'
               '<button>Send PIN</button></form>')
    return (f"<h2>Sixty60</h2>{note}{pin}<form method=post action=\"../cart/{esc(slug)}\"><button>Add ingredients to my Sixty60 cart</button></form>"
            "<p class=muted>Adds to your cart only. You check and pay in the Sixty60 app.</p>")


async def ui_cart(request: web.Request):
    if request.remote != INGRESS_IP:
        return web.Response(status=403)
    slug = request.match_info["slug"]
    if re.fullmatch(r"[a-z0-9-]+", slug) and (RECIPES / f"{slug}.json").exists():
        asyncio.get_running_loop().run_in_executor(None, fill_sixty60, slug)
    raise web.HTTPSeeOther(f"../recipe/{slug}?carting=1")


async def ui_otp(request: web.Request):
    if request.remote != INGRESS_IP:
        return web.Response(status=403)
    pin = pin_from((await request.post()).get("code", ""))
    if pin:
        sixty60.submit_otp(pin)
    raise web.HTTPSeeOther(request.headers.get("Referer") or "./")


async def ui_compare(request: web.Request):
    if request.remote != INGRESS_IP:
        return web.Response(status=403)
    slug = request.match_info["slug"]
    if re.fullmatch(r"[a-z0-9-]+", slug) and (RECIPES / f"{slug}.json").exists():
        asyncio.get_running_loop().run_in_executor(None, compare_prices, slug, False)
    raise web.HTTPSeeOther(f"../recipe/{slug}?checking=1")


app = web.Application()
app.router.add_post("/reel", handle)
app.router.add_get("/", ui_home)
app.router.add_post("/add", ui_add)
app.router.add_get("/recipe/{slug}", ui_recipe)
app.router.add_post("/compare/{slug}", ui_compare)
app.router.add_post("/cart/{slug}", ui_cart)
app.router.add_post("/otp", ui_otp)
app.router.add_post("/sixty60-pin", handle_otp)
web.run_app(app, port=8099)
