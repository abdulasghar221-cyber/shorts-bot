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
    # (env key, url, default model, model env override)
    ("GROQ_API_KEY", "https://api.groq.com/openai/v1/chat/completions", "llama-3.3-70b-versatile", "GROQ_MODEL"),
    ("GEMINI_API_KEY", "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
     "gemini-flash-latest", "GEMINI_MODEL"),
]


def _messages(prompt: str, system: str) -> list:
    m = [{"role": "system", "content": system}] if system else []
    return m + [{"role": "user", "content": prompt}]


def _openai_compat(url: str, key: str, model: str, prompt: str, system: str, max_tokens: int) -> str:
    r = requests.post(url, headers={"Authorization": f"Bearer {key}"}, timeout=120,
                      json={"model": model, "messages": _messages(prompt, system), "max_tokens": max_tokens})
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
    for env, url, model, model_env in OPENAI_COMPAT:
        key = os.environ.get(env)
        if key:
            try:
                return _openai_compat(url, key, os.environ.get(model_env, model), prompt, system, max_tokens)
            except Exception as e:
                print(f"{env.split('_')[0].title()} failed, falling back: {e}")
    if os.environ.get("ANTHROPIC_API_KEY"):
        try:
            return _anthropic(prompt, system, max_tokens)
        except Exception as e:
            print(f"Anthropic failed, falling back: {e}")
    return _pollinations(prompt, system, max_tokens)
