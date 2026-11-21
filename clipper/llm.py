"""One function to get text from an LLM. Free first.

Order (first key that is set wins, each falls through to the next on error):
  GROQ_API_KEY      Groq free tier (console.groq.com, no card)        OpenAI compatible
  GEMINI_API_KEY    Google AI Studio free tier (aistudio.google.com)  OpenAI compatible
  ANTHROPIC_API_KEY Claude (paid, optional)
  Pollinations      keyless, often down (last resort)
"""
import os

import requests

OPENAI_COMPAT = [
    # (env key, base url, preferred models in order, model env override)
    ("GROQ_API_KEY", "https://api.groq.com/openai/v1",
     ["gpt-oss-120b", "llama-4-maverick", "llama-3.3-70b", "qwen", "llama-4-scout", "gpt-oss-20b", "llama"],
     "GROQ_MODEL"),
    ("GEMINI_API_KEY", "https://generativelanguage.googleapis.com/v1beta/openai",
     ["gemini-flash-latest", "gemini-2.5-flash", "flash"], "GEMINI_MODEL"),
]
SKIP = ("whisper", "guard", "tts", "embed", "vision", "image", "audio", "compound", "lite")
_picked: dict = {}


def _pick_model(base: str, key: str, prefs: list) -> str:
    """Providers retire model names often, so ask which ones exist and take the best match."""
    if base in _picked:
        return _picked[base]
    r = requests.get(f"{base}/models", headers={"Authorization": f"Bearer {key}"}, timeout=30)
    r.raise_for_status()
    ids = [m["id"].removeprefix("models/") for m in r.json().get("data", [])]
    usable = [i for i in ids if not any(x in i.lower() for x in SKIP)]
    for pref in prefs:
        hit = next((i for i in usable if pref in i.lower()), None)
        if hit:
            break
    else:
        hit = usable[0] if usable else None
    if not hit:
        raise RuntimeError("no usable chat model listed")
    print(f"LLM model: {hit}")
    _picked[base] = hit
    return hit


def _messages(prompt: str, system: str) -> list:
    m = [{"role": "system", "content": system}] if system else []
    return m + [{"role": "user", "content": prompt}]


def _openai_compat(base: str, key: str, model: str, prompt: str, system: str, max_tokens: int) -> str:
    r = requests.post(f"{base}/chat/completions", headers={"Authorization": f"Bearer {key}"}, timeout=120,
                      json={"model": model, "messages": _messages(prompt, system),
                            "max_tokens": max(max_tokens, 4000)})  # reasoning models spend tokens thinking
    if r.status_code >= 400:
        raise RuntimeError(f"HTTP {r.status_code} {r.text[:200]}")
    return r.json()["choices"][0]["message"]["content"]


def _anthropic(prompt: str, system: str, max_tokens: int) -> str:
    import anthropic

    client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    model = os.environ.get("ANTHROPIC_MODEL", "claude-haiku-5-5")
    msg = client.messages.create(model=model, max_tokens=max_tokens, system=system or "You are a helpful writer.",
                                 messages=[{"role": "user", "content": prompt}])
    return msg.content[0].text


def _pollinations(prompt: str, system: str, max_tokens: int) -> str:
    errors = []
    for url in ("https://text.pollinations.ai/openai", "https://gen.pollinations.ai/v1/chat/completions"):
        try:
            r = requests.post(url, json={"model": "openai", "messages": _messages(prompt, system),
                                         "max_tokens": max_tokens}, timeout=120)
            r.raise_for_status()
            return r.json()["choices"][0]["message"]["content"]
        except Exception as e:
            errors.append(f"{url}: {e}")
    raise RuntimeError("Pollinations text failed: " + "; ".join(errors))


def available() -> bool:
    """True if a reliable writer is set up (Pollinations alone is too flaky for stories)."""
    return any(os.environ.get(k) for k, *_ in OPENAI_COMPAT) or bool(os.environ.get("ANTHROPIC_API_KEY"))


def complete(prompt: str, system: str = "", max_tokens: int = 1800) -> str:
    for env, base, prefs, model_env in OPENAI_COMPAT:
        key = os.environ.get(env)
        if key:
            try:
                model = os.environ.get(model_env) or _pick_model(base, key, prefs)
                return _openai_compat(base, key, model, prompt, system, max_tokens)
            except Exception as e:
                print(f"{env.split('_')[0].title()} failed, falling back: {e}")
    if os.environ.get("ANTHROPIC_API_KEY"):
        try:
            return _anthropic(prompt, system, max_tokens)
        except Exception as e:
            print(f"Anthropic failed, falling back: {e}")
    return _pollinations(prompt, system, max_tokens)
