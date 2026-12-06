# Reel Recipes

Share an Instagram reel link from your iPhone; the add-on reads the caption, has Claude pull out the recipe,
adds the ingredients to your Home Assistant shopping list, and saves the recipe to /share/recipes.
You get a Home Assistant notification with the full recipe, or a reason if no recipe was found.

## Recipes page
The add-on adds a "Reel Recipes" page (chef hat icon) to the Home Assistant sidebar: all saved recipes with thumbnails, a box to paste a reel link, and each full recipe.

## Price comparison
After each recipe is added, Reel Recipes searches Checkers and Pick n Pay for every ingredient, has Claude pick the
product a shopper would buy (right item, sensible pack size), and shows a price table with the cheapest store per item
and per basket on the recipe page. A notification tells you the cheapest store. Prices are cached for a day.
Use "Check prices now" on a recipe to refresh. Woolworths isn't supported yet (its site needs a delivery address first).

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

## Options
- anthropic_api_key: your key from console.anthropic.com
- share_token: any long random password; the iPhone shortcut sends it so nobody else on your Wi-Fi can post links
- shopping_list: the to-do list to add to (default todo.shopping_list)
- model: Claude model (default claude-haiku-5-5, cheapest)
- delivery_area: your suburb and city, e.g. "Moreleta Park, Pretoria". Stores only show prices once a delivery area is set, and prices are regional.
- stores: which stores to compare prices at (checkers, pnp; woolworths coming later)
- pnp_store_code: advanced; the Pick n Pay store used for prices (default WC21)

## iPhone shortcut
1. Shortcuts app → + → name it "Add to Recipes".
2. Tap the (i) / settings → turn on "Show in Share Sheet", accept URLs and Text.
3. Add action "Get Contents of URL":
   - URL: http://<your Home Assistant IP>:8099/reel
   - Method: POST
   - Headers: X-Token = your share_token
   - Request Body: JSON, key `url` = Shortcut Input
4. Add action "Show Notification" with "Recipe on its way".
In Instagram: Share → More → Add to Recipes. Works on home Wi-Fi.

## If Instagram blocks it
Export Instagram cookies from your browser (a "Get cookies.txt" extension) and save them as
/share/recipes/instagram_cookies.txt.

