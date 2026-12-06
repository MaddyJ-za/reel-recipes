#!/usr/bin/with-contenv sh
set -e
export ANTHROPIC_API_KEY="$(jq -r .anthropic_api_key /data/options.json)"
export SHARE_TOKEN="$(jq -r .share_token /data/options.json)"
export SHOPPING_LIST="$(jq -r .shopping_list /data/options.json)"
export CLAUDE_MODEL="$(jq -r .model /data/options.json)"
export STORES="$(jq -c .stores /data/options.json)"
export PNP_STORE_CODE="$(jq -r '.pnp_store_code // "WC21"' /data/options.json)"
export SIXTY60_MOBILE="$(jq -r '.sixty60_mobile // ""' /data/options.json)"
exec /opt/venv/bin/python /app.py
