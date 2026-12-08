"""Your own AIs: any service that answers in the OpenAI chat format (ChatGPT, Claude, Mistral, Grok and many more), added with
your own key on the AI Models page. The key is stored encrypted like the others (keys.dat); the name, address and model are in
the settings. They take part like the built-in ones: Use, Automatic, and the backup order."""
from __future__ import annotations

import ipaddress
import os
import re
import urllib.parse

from . import audit, schedule

# a few well-known services (the address only; you type or pick the model)
PRESETS = [
    {"id": "openai", "label": "ChatGPT", "base_url": "https://api.openai.com/v1", "hint": "e.g. gpt-4o-mini", "keys": "platform.openai.com/api-keys"},
    {"id": "anthropic", "label": "Claude", "base_url": "https://api.anthropic.com/v1/", "hint": "e.g. claude-sonnet-5-5", "keys": "console.anthropic.com"},
    {"id": "mistral", "label": "Mistral", "base_url": "https://api.mistral.ai/v1", "hint": "e.g. mistral-small-latest", "keys": "console.mistral.ai"},
    {"id": "xai", "label": "Grok", "base_url": "https://api.x.ai/v1", "hint": "e.g. grok-3-mini", "keys": "console.x.ai"},
]
BUILT_IN = ("gemini", "groq", "openrouter", "deepseek", "claude", "local ai", "automatic", "auto", "ollama")
MAX = 8
_KEY = re.compile(r"[A-Za-z0-9_\-.:]{16,300}")
_MODEL = re.compile(r"[A-Za-z0-9._:/@+\-]{1,120}")


class CustomAIError(ValueError):
    pass


def items() -> list[dict]:
    """The AIs you added: [{id, label, base_url, model, vision}]."""
    raw = schedule.get_setting("custom_ais") or []
    return [a for a in raw if isinstance(a, dict) and a.get("id") and a.get("label") and a.get("base_url") and a.get("model")]


def key_env(ai_id: str) -> str:
    return f"CUSTOM_{ai_id.upper()}_API_KEY"


def name(ai_id: str) -> str:
    """Its name in the provider chain."""
    return f"custom_{ai_id}"


def table() -> dict:
    """Entries in the same shape as providers.OPENAI_COMPATIBLE: (label, base_url, key env, model env, models, can see)."""
    return {name(a["id"]): (a["label"], a["base_url"], key_env(a["id"]), "", a["model"], bool(a.get("vision"))) for a in items()}


def clean_url(url: str) -> str:
    """https only (http just for a server on this PC), no user name or password inside, no spaces."""
    url = str(url or "").strip()
    if not url or len(url) > 200 or any(c.isspace() for c in url):
        raise CustomAIError("Type the service's address, e.g. https://api.openai.com/v1")
    p = urllib.parse.urlsplit(url)
    host = (p.hostname or "").lower()
    local = host == "localhost"
    try:
        local = local or ipaddress.ip_address(host).is_loopback
    except ValueError:
        pass
    if p.scheme not in ("https", "http") or not host or p.username or p.password or (p.scheme == "http" and not local):
        raise CustomAIError("The address must start with https:// (http:// only for a server on this PC).")
    if p.query or p.fragment:
        raise CustomAIError("The address can't have ? or # in it: just the part up to /v1.")
    return url


def clean_label(label: str, skip_id: str = "") -> str:
    label = re.sub(r"\s+", " ", str(label or "")).strip()
    if not 1 <= len(label) <= 30 or not all(c.isprintable() for c in label) or any(c in label for c in "<>\"'`"):
        raise CustomAIError("Give it a short name (up to 30 letters), e.g. ChatGPT.")
    taken = {a["label"].casefold() for a in items() if a["id"] != skip_id}
    if label.casefold() in BUILT_IN or label.casefold() in taken:
        raise CustomAIError(f"There is already an AI called {label}. Choose another name.")
    return label


def clean_key(key: str) -> str:
    key = str(key or "").strip()
    if not _KEY.fullmatch(key):
        raise CustomAIError("That doesn't look like an API key (letters, numbers and - _ . : only, 16 or more).")
    return key


def clean_model(model: str) -> str:
    model = str(model or "").strip()
    if not _MODEL.fullmatch(model):
        raise CustomAIError("Type the model's name exactly as the service writes it, e.g. gpt-4o-mini.")
    return model


def _friendly(e: Exception) -> str:
    kind = type(e).__name__
    if kind in ("AuthenticationError", "PermissionDeniedError"):
        return "The service didn't accept that key."
    if kind in ("APIConnectionError", "APITimeoutError", "ConnectError"):
        return "Couldn't reach that address. Check it, and the internet."
    if kind == "NotFoundError":
        return "That address has no list of models. Type the model's name yourself."
    if kind == "RateLimitError":
        return "The service says: too many requests, or no credit left on this key."
    return f"The service answered with an error ({kind})."


def models(base_url: str, key: str) -> list[str]:
    """Ask the service which models this key can use (this also checks the key). Nothing is saved."""
    import openai
    base_url, key = clean_url(base_url), clean_key(key)
    try:
        got = openai.OpenAI(api_key=key, base_url=base_url, max_retries=0, timeout=20).models.list()
        ids = sorted({str(m.id) for m in got.data if _MODEL.fullmatch(str(getattr(m, "id", "")))})
    except CustomAIError:
        raise
    except Exception as e:
        raise CustomAIError(_friendly(e)) from None
    return ids[:300]


def _new_id(label: str) -> str:
    base = re.sub(r"[^A-Za-z0-9]+", "_", label).strip("_").upper()[:16] or "AI"
    have, n, ai_id = {a["id"] for a in items()}, 1, base
    while ai_id in have:
        n += 1
        ai_id = f"{base}_{n}"
    return ai_id


def add(label: str, base_url: str, key: str, model: str, vision: bool = False) -> dict:
    """Add one (the key goes to keys.dat, encrypted for your Windows account)."""
    from .config import save_env_keys
    if len(items()) >= MAX:
        raise CustomAIError(f"Up to {MAX} of your own AIs. Remove one first.")
    a = {"label": clean_label(label), "base_url": clean_url(base_url), "model": clean_model(model), "vision": bool(vision)}
    key = clean_key(key)
    a = {"id": _new_id(a["label"]), **a}
    save_env_keys({key_env(a["id"]): key})
    schedule.set_setting("custom_ais", [*items(), a])
    audit.record("custom_ai_added", label=a["label"], address=a["base_url"], model=a["model"])     # never the key
    return a


def remove(ai_id: str) -> bool:
    from . import keystore
    have = items()
    hit = next((a for a in have if a["id"] == ai_id), None)
    if not hit:
        return False
    try:
        keystore.save({key_env(ai_id): ""})
    except Exception:
        pass
    os.environ.pop(key_env(ai_id), None)
    schedule.set_setting("custom_ais", [a for a in have if a["id"] != ai_id])
    recent = schedule.get_setting("ai_recent") or []
    schedule.set_setting("ai_recent", [x for x in recent if x != hit["label"]])
    audit.record("custom_ai_removed", label=hit["label"])
    return True
