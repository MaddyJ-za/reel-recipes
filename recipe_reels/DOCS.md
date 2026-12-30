# Reel Recipes

Share an Instagram reel link from your iPhone; the add-on reads the caption, has Claude pull out the recipe,
adds the ingredients to your Home Assistant shopping list, and saves the recipe to /share/recipes.
You get a Home Assistant notification with the full recipe, or a reason if no recipe was found.

## Recipes page
The add-on adds a "Reel Recipes" page (chef hat icon) to the Home Assistant sidebar: all saved recipes with thumbnails, a box to paste a reel link, and each full recipe. While a reel is being read or prices
are being checked, the page shows progress and refreshes itself; if something fails, it says why.
Sharing a reel you already saved adds its ingredients to your list again instead of saving a copy. "Add to shopping list"
on a recipe does the same, and skips anything still open on the list.

## Swap an ingredient
Press **Swap** next to an ingredient and Claude suggests up to three replacements using the whole recipe, and says if you
can leave it out. **Use** changes the recipe, renames the item on your shopping list and checks prices again. **Undo** puts
the original back.

## Price comparison
After each recipe is added, Reel Recipes searches Checkers, Pick n Pay and Woolworths for every ingredient, has Claude pick the
product a shopper would buy (right item, sensible pack size), and shows a price table with the cheapest store per item
and per basket on the recipe page. A notification tells you the cheapest store. Prices are cached for a day.
Use "Check prices now" on a recipe to search again. The cheapest store is chosen among the stores that found the most
ingredients, so a half-empty basket never wins. Prices are what each site shows without a delivery address; your store may
differ. Woolworths has three regional price lists that differ by a few rand on some items, and the app uses the one its site
shows by default. It doesn't check Woolworths stock.

## Meal planner
Open **Meal planner** at the top of the recipes page. Press **+** on a meal to choose a recipe, or drag one there on a
computer. "Plan this meal" on a recipe page does the same. Press the servings under a planned meal to change how many it
feeds, move it to another day, or remove it. If the reel didn't say how many it serves, you choose how many times to make it.

**Make the shopping list** combines every meal from today to Sunday into one list: amounts are scaled, the same ingredient
in different recipes is added together (Claude decides which names mean the same product, the app does the sums), and
prices are compared for the whole list. Each item shows which recipes it's for. If the plan changes, the page says so and
offers to update the list.

**Add to shopping list** sends the combined list to Home Assistant. It takes the place of the separate lines the same
recipes put there when you saved them, and doesn't add again what you've already ticked off from this week's list.
If a tick was for a smaller amount than you now need, the full new amount is added.

**Morning message:** at the time in morning_message, you get the day's meals and any meat or fish to take out of the
freezer, including for tomorrow's breakfast and lunch. To get it on your phone too, fill in notify_service.

**Dashboard card:** add a Markdown card with:

```
**Dinner:** {{ states('sensor.reel_recipes_today') }}
{% if state_attr('sensor.reel_recipes_today', 'lunch') %}**Lunch:** {{ state_attr('sensor.reel_recipes_today', 'lunch') }}{% endif %}
```

## Sixty60 list and one-click cart
Each recipe page shows a Sixty60 list: the Checkers products Claude picked, with prices and links.
**Add all to my Sixty60 cart** opens Sixty60 in your own browser, where you're logged in, and the Reel Recipes browser
script adds every item to your 60-minute cart. It never checks out or pays. Sixty60 blocks automated logins from
servers, so this runs in your browser as you.

One-time setup of the browser script:
- **Desktop (Chrome, Edge, Firefox):** install the free Tampermonkey extension, then open
  https://raw.githubusercontent.com/MaddyJ-za/reel-recipes/main/sixty60-cart.user.js and click Install.
- **iPhone/iPad (Safari):** install the free **Userscripts** app from the App Store, enable it under
  Settings → Apps → Safari → Extensions (allow it on checkers.co.za), then open the link above in Safari and tap the
  Userscripts icon → Install.
- Log in to checkers.co.za once in that browser. After that it's one tap from any recipe page.

Open Reel Recipes in the same browser (on your phone: the Home Assistant app opens links in Safari).

## Phone app
Reel Recipes can sit on your iPhone's Home Screen with its own icon, full screen, and keep a copy of every recipe for when
there's no signal. Offline you can read recipes, prices and tick off the Sixty60 list; changes need a connection.

1. On the app's Configuration tab set **phone_password** to a long password you don't use elsewhere, then restart the app.
   Without it, the phone app stays off.
2. Give it a secure address. iPhones only allow offline copies and the Paste button over https. **Tailscale** does this for
   free and privately: only devices signed in to your own Tailscale account can reach it, at home or away.
   1. Install the Tailscale app in Home Assistant and sign in from its web UI. Install Tailscale on the iPhone with the same account.
   2. In the Tailscale admin console, on **DNS**, turn on MagicDNS and HTTPS certificates. On **Access controls**, create the
      tag `tag:homeassistant` with yourself as owner. On **Services**, define a service called `reel-recipes` on port `tcp:443`.
   3. In the Tailscale app's configuration in Home Assistant, set the following and restart it. Use your own Home Assistant IP address.
      ```yaml
      advertise_tags:
        - tag:homeassistant
      services:
        - name: svc:reel-recipes
          target: http://<your Home Assistant IP>:8099
          protocol: https
          port: 443
      ```
   4. Back on the Services page, approve Home Assistant as a host for the service.
3. On the iPhone, open `https://reel-recipes.<your tailnet name>.ts.net` in Safari, tap Share, then **Add to Home Screen**. Open it
   from the Home Screen and log in once. It stays logged in for a year, or until you change the password.

On home Wi-Fi, `http://<your Home Assistant IP>:8099` works without Tailscale, but keeps no offline copies and sends the
password unencrypted over your network.
Don't forward port 8099 on your router.

Apple doesn't let Home Screen web apps appear in the Share menu, so sharing a reel still uses the shortcut below. Or copy the
reel's link and tap **Paste** in the app.

## Options
- anthropic_api_key: your key from console.anthropic.com
- share_token: any long random password; the iPhone shortcut sends it so nobody else on your Wi-Fi can post links and use your Claude credit
- phone_password: turns on the phone app and is the password it asks for; leave empty to keep it off
- shopping_list: the to-do list to add to (default todo.shopping_list)
- model: Claude model (default claude-haiku-5-5, cheapest; Sonnet and Opus models work too)
- stores: which stores to compare prices at (checkers, pnp, woolworths)
- pnp_store_code: advanced; the Pick n Pay store used for prices (default WC21)
- morning_message: when to send the day's meals, such as 07:00; leave empty for none
- notify_service: the phone to send it to, such as notify.mobile_app_my_iphone (listed under Developer tools → Actions)

## iPhone shortcut
1. Shortcuts app → + → name it "Add to Recipes".
2. Tap the (i) / settings → turn on "Show in Share Sheet", accept URLs and Text.
3. Add action "Get Contents of URL":
   - URL: http://<your Home Assistant IP>:8099/reel
   - Method: POST
   - Headers: X-Token = your share_token
   - Request Body: JSON, key `url` = Shortcut Input
4. Add action "Show Notification" with "Recipe on its way".
In Instagram: Share → More → Add to Recipes. Works on home Wi-Fi. To use it anywhere, set up Tailscale as in
"Phone app" and change the URL to https://reel-recipes.<your tailnet name>.ts.net/reel.

## If Instagram blocks it
Export Instagram cookies from your browser (a "Get cookies.txt" extension) and save them as
/share/recipes/instagram_cookies.txt. Restarting the app also fetches the newest version of yt-dlp, the tool that reads
Instagram, which often fixes it.

