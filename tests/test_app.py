"""Runs the whole app against stand-ins for Instagram, Claude, the stores and Home Assistant.
    pip install -r recipe_reels/requirements.txt pytest && pytest"""
import asyncio, json, os, sys, tempfile
from datetime import date, datetime
from pathlib import Path

os.environ.update(RECIPES_DIR=tempfile.mkdtemp(), DATA_DIR=tempfile.mkdtemp(), SHARE_TOKEN="secret", ANTHROPIC_API_KEY="test", CLAUDE_MODEL="claude-opus-5-6")
sys.path.insert(0, str(Path(__file__).parent.parent / "recipe_reels"))

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

import app, llm, phone, planner, prices

REEL = "https://www.instagram.com/reel/ABC123/?igsh=xyz"
RECIPE = {"found": True, "title": "Butter <chicken>", "servings": "4", "method": ["Fry", "Simmer"], "ingredients": [
    {"item": "chicken thighs", "quantity": "500 g", "note": None}, {"item": "cream", "quantity": "250 ml", "note": "cold"}]}
SHELF = {("checkers", "chicken thighs"): 60, ("checkers", "cream"): 30, ("pnp", "chicken thighs"): 55, ("pnp", "cream"): 32,
         ("checkers", "yoghurt"): 20, ("pnp", "yoghurt"): 25}


@pytest.fixture
def world(monkeypatch):
    for f in app.RECIPES.iterdir():
        f.unlink()
    app.JOBS.clear()
    w = type("World", (), {"todo": [], "notes": [], "searches": 0, "recipe": RECIPE, "shelf": dict(SHELF), "down": set(), "same": [], "sensor": None, "asked": 0})()

    def ask(prompt, schema):
        if schema is app.RECIPE_SCHEMA:
            return json.loads(json.dumps(w.recipe))
        if schema is app.SUBS_SCHEMA:
            return {"skip": None, "options": [{"item": "yoghurt", "quantity": "250 ml", "tip": "Stir in off the heat"}]}
        if schema is planner.GROUP_SCHEMA:
            return {"groups": [{"numbers": n} for n in w.same]}
        w.asked += 1
        candidates = json.loads(prompt.split("then products):\n")[1])
        lines = {}
        for store, by_n in candidates.items():
            for n, found in by_n.items():
                lines.setdefault(int(n), []).append({"store": store, "product": found[0]["id"], "qty": 1})
        return {"lines": [{"ingredient": n, "picks": p} for n, p in lines.items()]}

    def search(store):
        def go(term, **_):
            w.searches += 1
            if store in w.down:
                raise OSError("down")
            p = w.shelf.get((store, term))
            return [{"name": f"{store} {term}", "price": p, "in_stock": True, "url": "https://x.test/p"}] if p else []
        return go

    def ha(domain, service, data, respond=False):
        if service == "create":
            w.notes.append(data["title"])
        elif service == "get_items":
            return {app.SHOPPING_LIST: {"items": [{"summary": t} for t in w.todo]}}
        elif service == "add_item":
            w.todo.append(data["item"])
        elif service == "remove_item":
            w.todo.remove(data["item"])
        elif domain == "notify":
            w.notes.append((service, data["message"]))
        elif service == "update_item":
            w.todo[w.todo.index(data["item"])] = data["rename"]
        return {}

    monkeypatch.setattr(llm, "ask", ask)
    monkeypatch.setattr(prices, "SEARCHERS", {"checkers": search("checkers"), "pnp": search("pnp")})
    monkeypatch.setattr(app, "ha_service", ha)
    monkeypatch.setattr(app, "ha_state", lambda entity, state, attributes: setattr(w, "sensor", (state, attributes)))
    monkeypatch.setattr(app, "fetch_caption", lambda url: {"caption": "x", "thumbnail": None, "uploader": "cook"})
    monkeypatch.setattr(app, "fetch_comments", lambda url, who: "")
    monkeypatch.setattr(app, "INGRESS_IP", "127.0.0.1")
    return w


def drive(steps):
    async def go():
        async with TestClient(TestServer(app.make_app())) as c:
            async def settle():
                for _ in range(200):
                    if all(j["state"] != "running" for j in app.JOBS.values()):
                        return
                    await asyncio.sleep(0.01)
                raise AssertionError(app.JOBS)
            await steps(c, settle)
    asyncio.run(go())


async def share(c, settle, url=REEL):
    r = await c.post("/reel", json={"url": f"Look: {url}"}, headers={"X-Token": "secret"})
    assert r.status == 200
    await settle()


def test_reel_to_recipe_list_and_prices(world):
    async def steps(c, settle):
        await share(c, settle)
        assert world.todo == ["500 g chicken thighs", "250 ml cream"]
        html = await (await c.get("/recipe/butter-chicken")).text()
        assert "Butter &lt;chicken&gt;" in html and "<chicken>" not in html
        assert "R90.00" in html and "R87.00" in html and "#reelrecipes=" in html
        assert "Cheapest for Butter <chicken>: Pick n Pay" in world.notes
        # the same reel again, with other tracking bits: no second copy, nothing duplicated on the list
        await share(c, settle, "https://instagram.com/cook/reel/ABC123/?utm=1")
        assert len(app.load_recipes()) == 1 and len(world.todo) == 2
        # another reel with the same title is kept separately
        await share(c, settle, "https://www.instagram.com/p/OTHER/")
        assert {r["slug"] for r in app.load_recipes()} == {"butter-chicken", "butter-chicken-2"}
    drive(steps)


def test_swap_undo_and_delete(world):
    async def steps(c, settle):
        await share(c, settle)
        await c.post("/substitute/butter-chicken/1"); await settle()
        assert "Stir in off the heat" in await (await c.get("/recipe/butter-chicken")).text()
        r = await c.post("/swap/butter-chicken/1/0"); await settle()
        assert r.status == 200 and r.url.path == "/recipe/butter-chicken"
        assert world.todo[1] == "250 ml yoghurt"
        assert app.read_prices("butter-chicken")["totals"]["checkers"]["total"] == 80
        assert (await c.post("/swap/butter-chicken/1/9")).status == 404
        await c.post("/unswap/butter-chicken/1"); await settle()
        assert app.read_recipe("butter-chicken")["ingredients"][1] == RECIPE["ingredients"][1]
        assert (await c.post("/delete/butter-chicken")).url.path == "/"
        assert app.load_recipes() == [] and not list(app.RECIPES.glob("butter*"))
    drive(steps)


def test_failures_are_shown_and_do_not_lose_the_recipe(world, monkeypatch):
    async def steps(c, settle):
        world.down = {"checkers", "pnp"}
        await share(c, settle)
        assert "is saved, but" in await (await c.get("/")).text()
        world.recipe = {"found": False, "title": "", "servings": None, "ingredients": [], "method": []}
        await share(c, settle, "https://www.instagram.com/reel/NONE/")
        assert "No recipe in the caption" in await (await c.get("/")).text()
        assert len(app.load_recipes()) == 1
    drive(steps)


def test_only_the_shortcut_is_open_to_the_network(world, monkeypatch):
    monkeypatch.setattr(app, "INGRESS_IP", "172.30.32.2")

    async def steps(c, settle):
        assert (await c.get("/")).status == 403
        assert (await c.post("/add", data={"url": REEL})).status == 403
        assert (await c.post("/reel", json={"url": REEL})).status == 401
        for bad in ({"data": b"nope"}, {"json": []}, {"json": {"url": 5}}, {"json": {"url": "https://evil.test"}}):
            assert (await c.post("/reel", headers={"X-Token": "secret"}, **bad)).status == 400
    drive(steps)


def test_phone_app_login_and_saved_copies(world, monkeypatch):
    monkeypatch.setattr(app, "INGRESS_IP", "172.30.32.2")
    monkeypatch.setattr(phone, "PASSWORD", "open sesame")
    phone._failed.clear()

    async def steps(c, settle):
        await share(c, settle)
        # signed out: only the login page and the app's own files
        assert (await c.get("/recipe/butter-chicken")).url.path == "/login"
        assert (await c.post("/delete/butter-chicken")).url.path == "/login" and app.load_recipes()
        assert (await c.get("/offline.json")).status == 401
        for path, kind in phone.FILES.items():
            r = await c.get(path)
            assert r.status == 200 and r.content_type == kind
        for forged in ("9999999999.", "9999999999.abc", "x", "\u00b2.a"):
            assert (await c.get("/", headers={"Cookie": f"session={forged}"})).url.path == "/login"
        assert (await c.post("/login", data={"password": "nope"})).status == 401
        # signed in
        r = await c.post("/login", data={"password": "open sesame"}, headers={"X-Forwarded-Proto": "https"}, allow_redirects=False)
        cookie = r.headers["Set-Cookie"]
        assert r.status == 303 and all(x in cookie for x in ("HttpOnly", "Secure", "SameSite=Lax"))
        me = {"Cookie": cookie.split(";")[0]}
        html = await (await c.get("/recipe/butter-chicken", headers=me)).text()
        assert "manifest.webmanifest" in html and "viewport-fit=cover" in html
        # saved copies: no progress messages, and a new version when the recipe changes
        app.JOBS["prices butter-chicken"] = {"state": "running", "text": "Checking", "slug": None, "at": 0}
        assert "Checking" in await (await c.get("/recipe/butter-chicken", headers=me)).text()
        copy = await (await c.get("/recipe/butter-chicken", headers={**me, "X-Offline-Copy": "1"})).text()
        assert "Checking" not in copy and "refresh()</script>" not in copy
        app.JOBS.clear()
        before = await (await c.get("/offline.json", headers=me)).json()
        week = f"/week/{planner.monday(date.today())}"
        assert {"/", "/recipe/butter-chicken", week} < set(before) and len(before) == 4  # with next week
        assert f'href="{week[1:]}"' in await (await c.get("/", headers=me)).text()  # a redirect couldn't be saved
        await c.post("/plan", headers=me, data={"do": "add", "slug": "butter-chicken", "date": date.today().isoformat(), "meal": "dinner"})
        planned = await (await c.get("/offline.json", headers=me)).json()
        assert planned[week] != before[week] and planned["/recipe/butter-chicken"] == before["/recipe/butter-chicken"]
        app.write_recipe("butter-chicken", app.read_recipe("butter-chicken"))
        after = await (await c.get("/offline.json", headers=me)).json()
        assert all(before[p] != after[p] for p in before)
        # a new password signs everyone out, and guessing is stopped
        monkeypatch.setattr(phone, "PASSWORD", "changed")
        assert (await c.get("/", headers=me)).url.path == "/login"
        for _ in range(phone.MAX_TRIES):
            await c.post("/login", data={"password": "nope"})
        assert (await c.post("/login", data={"password": "changed"})).status == 429
    drive(steps)


def test_a_half_empty_basket_is_never_cheapest(world):
    del world.shelf["pnp", "cream"]
    r = prices.compare(RECIPE, ["checkers", "pnp"])
    assert r["totals"]["pnp"] == {"total": 55, "missing": 1} and r["cheapest_store"] == "checkers"
    prices.CACHE.unlink()
    world.down = {"pnp"}
    r = prices.compare(RECIPE, ["checkers", "pnp", "woolworths"])
    assert (r["stores"], r["unavailable"], r["skipped"]) == (["checkers"], ["pnp"], ["woolworths"])


def test_cache_is_used_unless_fresh(world):
    prices.compare(RECIPE, ["pnp"])
    prices.compare(RECIPE, ["pnp"])
    assert world.searches == 2
    prices.compare(RECIPE, ["pnp"], fresh=True)
    assert world.searches == 4


def test_claude_request(monkeypatch):
    """The real SDK against a local stand-in: no forced tool call, thinking blocks skipped, one retry on a schema failure."""
    seen = []

    async def messages(request):
        seen.append(await request.json())
        ok = len(seen) > 1
        return web.json_response({"id": "m", "type": "message", "role": "assistant", "model": "claude-opus-5-6",
            "stop_reason": "end_turn" if ok else "schema_enforcement_failed", "stop_sequence": None,
            "usage": {"input_tokens": 1, "output_tokens": 1},
            "content": [{"type": "thinking", "thinking": "", "signature": "s"}, {"type": "text", "text": '{"a": 1}'}] if ok else []})

    async def go():
        a = web.Application()
        a.router.add_post("/v1/messages", messages)
        async with TestServer(a) as s:
            monkeypatch.setenv("ANTHROPIC_BASE_URL", str(s.make_url("")).rstrip("/"))
            monkeypatch.setenv("NO_PROXY", "127.0.0.1")
            monkeypatch.setattr(llm, "_client", None)
            return await asyncio.to_thread(llm.ask, "hi", llm.obj(a={"type": "integer"}))

    assert asyncio.run(go()) == {"a": 1}
    assert len(seen) == 2 and "tool_choice" not in seen[0] and seen[0]["output_config"]["format"]["type"] == "json_schema"


def test_woolworths_results(monkeypatch):
    def item(name, **data):
        return {"value": name, "data": {"p10": 1, "p30": 33.99, "p30_wp": 0, "url": "prod/x", "prodtype": "Food", **data}}
    reply = type("R", (), {"raise_for_status": lambda s: None, "json": lambda s: {"response": {"results": [
        item("Whipping Cream 250 ml"), item("Cream Jersey", prodtype="Clothing")]}}})()
    monkeypatch.setattr(prices.requests, "get", lambda *a, **k: reply)
    assert prices.search_woolworths("cream") == [{"name": "Whipping Cream 250 ml", "price": 33.99, "on_special": False,
                                                  "in_stock": True, "url": "https://www.woolworths.co.za/prod/x"}]


def test_checkers_price_per_kg_becomes_a_pack_price():
    meat = {"discountedPrice": 100, "unitOfMeasure": "KG", "variableWeightOptions": [{"minimumValue": 1000, "maximumValue": 1200}]}
    assert prices.checkers_pack(meat) == {"price": 110, "pack": "about 1.1 kg"}
    assert prices.checkers_pack({"price": 20, "unitOfMeasure": "EA"}) == {"price": 20}


@pytest.mark.parametrize("parts, total", [
    ([("500 g", 1), ("1 kg", 0.5)], "1 kg"), ([("2-3 cloves", 2)], "4-6 cloves"), ([("1½ cups", 1), ("2 tbsp", 1)], "405 ml"),
    ([("400 g tin", 2)], "2 x 400 g tins"), ([("1 clove", 3)], "3 cloves"), ([("1/3", 1), ("1", 1)], "1⅓"), ([("1 000 g", 1)], "1 kg"),
    ([("to taste", 2), ("1 tsp", 2)], "2 tsp"), ([("juice of 1", 2)], "juice of 1 (×2)"), ([("500 g", 1), ("2", 1)], "500 g + 2"),
    ([(None, 2)], None), ([("to taste", 1)], None), ([("1/0", 1)], "1/0")])
def test_amounts_add_up(parts, total):
    assert planner.add_up(parts) == total


def test_week_plan_to_one_list(world):
    today = date.today()
    week = f"/week/{planner.monday(today)}"

    async def steps(c, settle):
        await share(c, settle)
        world.recipe = {"found": True, "title": "Curry", "servings": None, "method": [], "ingredients": [
            {"item": "Chicken thigh", "quantity": "1 kg", "note": None}, {"item": "fresh cream", "quantity": "2 tbsp", "note": None},
            {"item": "chicken stock", "quantity": "1 cup", "note": None}]}
        world.shelf["pnp", "chicken thighs"] = 58
        await share(c, settle, "https://www.instagram.com/reel/CURRY/")
        world.todo.append("dog food")
        add = lambda **f: c.post("/plan", data={"do": "add", "date": today.isoformat(), "meal": "dinner", **f})
        r = await add(slug="butter-chicken")
        assert r.url.path == week and "Serves 4" in await r.text()
        assert "Recipe as is" in await (await add(slug="curry", meal="lunch")).text()
        for bad in ({"slug": "nope"}, {"slug": "../x"}, {"slug": "curry", "meal": "tea"}, {"slug": "curry", "date": "soon"}, {"slug": "curry", "serves": "999"}):
            assert (await add(**bad)).status == 400
        meal = planner.read_plan()["meals"][0]
        await c.post("/plan", data={"do": "save", "id": meal["id"], "date": meal["date"], "meal": "dinner", "serves": "8"})
        await asyncio.sleep(0.05)  # the sensor is updated after the page is sent
        assert world.sensor[0] == "Butter <chicken>" and world.sensor[1]["lunch"] == "Curry"

        world.same = [[4, 2], [2, 99], [1]]  # cream and fresh cream; the rest is nonsense that must do no harm
        html = await (await c.post(f"/weeklist/{today}/make")).text(); await settle()
        items = {i["item"]: i["quantity"] for i in planner.read_list(str(planner.monday(today)))["items"]}
        assert items == {"chicken thighs": "2 kg", "cream": "530 ml", "chicken stock": "250 ml"}
        html = await (await c.get(week)).text()
        assert "Curry (1 kg) + Butter &lt;chicken&gt; (1 kg)" in html and "#reelrecipes=" in html and "R90.00" in html  # 58 + 32
        assert "changed after this list" not in html

        await c.post(f"/weeklist/{today}/send"); await settle()
        assert world.todo == ["dog food", "2 kg chicken thighs", "250 ml chicken stock", "530 ml cream"]
        world.todo.remove("530 ml cream")  # bought
        await c.post("/plan", data={"do": "remove", "id": planner.read_plan()["meals"][1]["id"]})
        assert "changed after this list" in await (await c.get(week)).text()
        world.same = []
        await c.post(f"/weeklist/{today}/make"); await settle()
        await c.post(f"/weeklist/{today}/send"); await settle()
        assert world.todo == ["dog food", "1 kg chicken thighs", "500 ml cream"]
        await c.post("/delete/butter-chicken")
        assert planner.read_plan()["meals"] == [] and (await c.get(week)).status == 200
        assert (await c.get("/week/nope")).status == 404 and (await c.get("/week")).url.path == week
        assert {r["slug"] for r in app.load_recipes()} == {"curry"}
    drive(steps)


def test_morning_message_once_a_day(world, monkeypatch):
    monkeypatch.setattr(app, "MORNING", "07:00")
    monkeypatch.setattr(app, "PHONE", "mobile_app_x")
    app.write_recipe("stew", {**RECIPE, "title": "Stew", "url": "x", "ingredients": RECIPE["ingredients"] + [
        {"item": "beef stock", "quantity": "1 l"}]})
    today = date.today()
    planner.change_plan(lambda p: p["meals"].append(planner.new_meal("stew", today.isoformat(), "dinner", 2)))
    at = lambda h: app.morning_message(datetime(today.year, today.month, today.day, h, 5))
    at(6); assert world.notes == []
    at(7); at(8)
    assert world.notes == ["Dinner tonight: Stew", ("mobile_app_x", "Dinner: Stew\n\nTake out of the freezer if it's in there: 250 g chicken thighs")]


def test_a_long_list_is_priced_in_parts(world):
    items = [{"item": f"thing {n}", "quantity": "1"} for n in range(60)]
    world.shelf = {("pnp", i["item"]): 10 for i in items}
    r = prices.compare({"ingredients": items}, ["pnp"])
    assert world.asked == 3 and r["totals"]["pnp"] == {"total": 600, "missing": 0}
