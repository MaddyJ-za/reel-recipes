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

## Sixty60 cart
On any recipe page, "Add ingredients to my Sixty60 cart" searches Sixty60 for each ingredient at the stores that
deliver to your address, has Claude pick the right product and pack size, and adds them to your Sixty60 cart.
Nothing is ever checked out or paid: you review the cart and pay in the Sixty60 app.

The add-on runs its own small browser on your Home Assistant machine and logs in with your mobile number.
When Sixty60 needs a new login, it texts you a PIN. Either type it on the recipe page, or let your iPhone forward it:

1. Shortcuts app → Automation → + → **Message**.
2. Message contains: `Sixty60` (or the word that appears in the PIN text). Choose **Run Immediately**.
3. Action **Get Contents of URL**: URL `http://<your Home Assistant IP>:8099/sixty60-pin`, Method POST,
   Header `X-Token` = your share_token, Request Body JSON with key `message` = Shortcut Input (Message content).

Only messages containing that word are forwarded, and they stay on your home network.

## Options
- anthropic_api_key: your key from console.anthropic.com
- share_token: any long random password; the iPhone shortcut sends it so nobody else on your Wi-Fi can post links
- shopping_list: the to-do list to add to (default todo.shopping_list)
- model: Claude model (default claude-haiku-5-5, cheapest)
- delivery_area: your suburb and city, e.g. "Moreleta Park, Pretoria". Stores only show prices once a delivery area is set, and prices are regional.
- stores: which stores to compare prices at (checkers, pnp; woolworths coming later)
- sixty60_mobile: your mobile number for Sixty60, in local or +27 format (e.g. 082 123 4567 or +27821234567). Leave empty to hide the Sixty60 button.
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
