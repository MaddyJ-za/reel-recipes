#!/usr/bin/with-contenv sh
set -e
option() { jq -r ".$1 // \"\"" /data/options.json; }
export ANTHROPIC_API_KEY="$(option anthropic_api_key)"
export SHARE_TOKEN="$(option share_token)"
export PHONE_PASSWORD="$(option phone_password)"
export SHOPPING_LIST="$(option shopping_list)"
export CLAUDE_MODEL="$(option model)"
export STORES="$(jq -c '.stores // ["checkers","pnp","woolworths"]' /data/options.json)"
export PNP_STORE_CODE="$(option pnp_store_code)"
export MORNING_MESSAGE="$(option morning_message)"
export NOTIFY_SERVICE="$(option notify_service)"
# Instagram changes often and yt-dlp follows within days, so fetch its latest version at each start (skipped when offline).
timeout 90 /opt/venv/bin/pip install --quiet --no-cache-dir --upgrade yt-dlp || echo "Couldn't update yt-dlp, using the installed version"
exec /opt/venv/bin/python /app.py
