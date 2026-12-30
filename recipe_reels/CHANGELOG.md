# Changelog

## 0.7.0
- New: meal planner. Put saved recipes on breakfast, lunch or dinner for any day, and set how many people each meal feeds.
- New: one shopping list for the week, with amounts scaled, the same ingredients added together, prices compared and the Sixty60 button.
- New: a morning message with the day's meals and what to take out of the freezer (morning_message, notify_service).
- New: sensor.reel_recipes_today, for showing today's meals on a dashboard.

## 0.6.0
- New: install Reel Recipes on your phone's Home Screen, with its own login and offline copies of your recipes. Off until you
  set phone_password; see "Phone app" on the Documentation tab.

## 0.5.0
- New: Swap button that suggests substitutes for an ingredient, with undo.
- New: Woolworths prices, with no delivery address needed.
- New: "Add to shopping list" on each recipe, and a way to delete a recipe.
- New: pages show progress and errors, and refresh themselves.
- New: refreshed look, with dark mode.
- Fixed: Sonnet and Opus models (5.5 and later) no longer fail.
- Fixed: a store that found few or no products could be named cheapest.
- Fixed: Checkers meat priced per kg now counts as the price of an average pack.
- Fixed: "Check prices now" reused day-old prices.
- Fixed: product names, prices and links now always come from the store's own results.
- Fixed: two recipes with the same name overwrote each other, and sharing a reel twice duplicated the list.
- Fixed: thumbnails disappeared once Instagram's links expired (for newly added recipes).
- Fixed: one failing step no longer stops the others.
- Security: pages only open through Home Assistant. The network port accepts nothing but the phone shortcut.
- Removed the delivery_area option, which had no effect.
- The browser script (1.2.0) no longer adds a merely similar product when it can't find the right one.
