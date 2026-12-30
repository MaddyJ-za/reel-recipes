"""The installable phone app: its login, its icon and the copies it keeps for when there's no signal.

Home Assistant's sidebar has its own login. Anything that opens the port directly signs in here with phone_password,
and with no password set, stays locked out."""
import contextvars, hashlib, hmac, logging, os, secrets, time
from datetime import date, timedelta
from pathlib import Path

from aiohttp import web

import planner

log = logging.getLogger("recipe_reels")
HERE = Path(__file__).parent
STATIC = HERE / "static"
PASSWORD = os.environ.get("PHONE_PASSWORD", "")
SECRET_FILE = Path(os.environ.get("DATA_DIR", "/data")) / "session_secret"
YEAR = 365 * 24 * 3600
MAX_TRIES, TRIES_WINDOW = 10, 600

FILES = {"/sw.js": "text/javascript", "/phone.js": "text/javascript", "/manifest.webmanifest": "application/manifest+json",
         "/icon-180.png": "image/png", "/icon-192.png": "image/png", "/icon-512.png": "image/png"}
HEAD = """<link rel=manifest href="/manifest.webmanifest"><link rel=apple-touch-icon href="/icon-180.png"><link rel=icon href="/icon-192.png">
<meta name=theme-color content="#ff7a1a"><meta name=apple-mobile-web-app-title content="Reel Recipes"><script src="/phone.js" defer></script></head>"""

# True while the phone fetches a page to keep: progress messages would be out of date by the time it's read.
saving_copy = contextvars.ContextVar("saving_copy", default=False)
_failed: list[float] = []


def _sign(expires: str) -> str:
    if not SECRET_FILE.exists():
        SECRET_FILE.touch(mode=0o600)
        SECRET_FILE.write_text(secrets.token_hex(32))
    key = f"{SECRET_FILE.read_text()}{PASSWORD}".encode()  # so changing the password signs every phone out
    return hmac.new(key, expires.encode(), hashlib.sha256).hexdigest()


def signed_in(request: web.Request) -> bool:
    expires, _, signature = request.cookies.get("session", "").partition(".")
    return (expires.isascii() and expires.isdigit() and int(expires) > time.time()
            and hmac.compare_digest(signature.encode(), _sign(expires).encode()))


async def outside(request: web.Request, handler) -> web.StreamResponse:
    """Handles every request that didn't come through Home Assistant."""
    if not PASSWORD:
        return web.Response(status=403, text="Open Reel Recipes from the Home Assistant sidebar, or set phone_password to use it as a phone app.")
    if request.path not in FILES and request.path != "/login" and not signed_in(request):
        if request.path == "/offline.json":  # tells the phone to drop its saved copies
            return web.json_response({"error": "signed out"}, status=401)
        raise web.HTTPSeeOther("/login")
    saving_copy.set("X-Offline-Copy" in request.headers)
    response = await handler(request)
    if response.content_type == "text/html" and isinstance(response, web.Response):
        response.text = response.text.replace("</head>", HEAD, 1).replace("initial-scale=1", "initial-scale=1,viewport-fit=cover", 1)
        response.headers.update({"Cache-Control": "no-store", "X-Frame-Options": "DENY"})
    return response


def routes(page, recipes_dir: Path, slugs) -> list:
    """page: builds an HTML response. slugs: lists the saved recipes' slugs."""
    code = hashlib.sha256(b"".join(f.read_bytes() for f in sorted([*HERE.glob("*.py"), *HERE.glob("*.css")]))).hexdigest()[:12]

    async def static(request):
        return web.FileResponse(STATIC / request.path[1:], headers={"Content-Type": FILES[request.path], "Cache-Control": "no-cache"})

    async def login_page(request, problem="", status=200):
        note = f'<p class="msg bad" role=alert>{problem}</p>' if problem else ""
        r = page("Reel Recipes", "<h1>Reel Recipes</h1>", f"""{note}<form class=login method=post action="/login">
<input type=text name=username value="Reel Recipes" autocomplete=username hidden>
<label for=password>Password</label><input id=password name=password type=password autocomplete=current-password required>
<button>Log in</button></form><p class=muted>It's the phone_password on the app's Configuration tab in Home Assistant.</p>""")
        r.set_status(status)
        return r

    async def login(request):
        now = time.time()
        _failed[:] = [t for t in _failed if now - t < TRIES_WINDOW]
        if len(_failed) >= MAX_TRIES:
            return await login_page(request, "Too many wrong passwords. Try again in 10 minutes.", 429)
        given = str((await request.post()).get("password", ""))
        if not PASSWORD or not hmac.compare_digest(given.encode(), PASSWORD.encode()):
            _failed.append(now)
            log.warning("Wrong phone password")
            return await login_page(request, "That password isn't right.", 401)
        expires = str(int(now + YEAR))
        r = web.Response(status=303, headers={"Location": "/"})
        https = request.secure or request.headers.get("X-Forwarded-Proto") == "https"
        r.set_cookie("session", f"{expires}.{_sign(expires)}", max_age=YEAR, httponly=True, samesite="Lax", secure=https)
        return r

    async def offline(request):
        """Every page worth keeping on the phone, with a version that changes when the page does."""
        def version(*names):
            files = [recipes_dir / n for n in names]
            stamps = [str(f.stat().st_mtime_ns) if f.exists() else "" for f in files]
            return hashlib.sha256("|".join([code, *stamps]).encode()).hexdigest()[:16]
        pages = {}
        for s in slugs():
            pages[f"/recipe/{s}"] = version(f"{s}.json", f"{s}.prices.json", f"{s}.jpg")
            if (recipes_dir / f"{s}.jpg").exists():
                pages[f"/thumb/{s}"] = version(f"{s}.jpg")
        today, recipes = date.today(), "".join(pages.values())  # the planner shows recipe names, and which day is today
        for week in (planner.monday(today), planner.monday(today) + timedelta(days=7)):
            pages[f"/week/{week}"] = hashlib.sha256((version("meal_plan.json", f"week_{week}.json") + f"{today}{recipes}").encode()).hexdigest()[:16]
        pages["/"] = hashlib.sha256("".join([code, *(k + v for k, v in pages.items())]).encode()).hexdigest()[:16]
        return web.json_response(pages, headers={"Cache-Control": "no-store"})

    return [web.get(p, static) for p in FILES] + [web.get("/login", login_page), web.post("/login", login), web.get("/offline.json", offline)]
