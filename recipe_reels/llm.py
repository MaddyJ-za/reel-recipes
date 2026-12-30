"""One way to ask Claude for structured data, used by extraction, price matching and substitutes."""
import json, logging, os

import anthropic

log = logging.getLogger("recipe_reels.llm")
MODEL = os.environ.get("CLAUDE_MODEL") or "claude-haiku-5-5"
_client = None


def client() -> anthropic.Anthropic:
    global _client
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise RuntimeError("No Claude API key yet. Add anthropic_api_key on the app's Configuration tab, then restart it.")
    if _client is None:
        _client = anthropic.Anthropic(timeout=180)
    return _client


def obj(**props) -> dict:
    """A JSON schema object where every field must be present (use a null type for optional ones)."""
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


def ask(prompt: str, schema: dict) -> dict:
    """JSON that matches the schema. Structured outputs work on every current Claude model, whereas a forced
    tool call is rejected by the Opus and Sonnet models from 5.5 on."""
    reason = ""
    for _ in range(2):
        msg = client().messages.create(
            model=MODEL, max_tokens=16000,
            output_config={"format": {"type": "json_schema", "schema": schema}},
            messages=[{"role": "user", "content": prompt}])
        reason = msg.stop_reason
        if reason == "end_turn":
            return json.loads(next(b.text for b in reversed(msg.content) if b.type == "text"))
        log.warning("Claude stopped early: %s", reason)
        if reason != "schema_enforcement_failed":  # only this one is worth a second try
            break
    raise RuntimeError(f"Claude couldn't answer this one ({reason}).")
