"""One function to get text from an LLM.

Order: Anthropic (if ANTHROPIC_API_KEY is set), then Pollinations (free, no key).
"""
import os

import requests


def _anthropic(prompt: str, system: str, max_tokens: int) -> str:
    import anthropic

    client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    model = os.environ.get("ANTHROPIC_MODEL", "claude-haiku-5-5")
    msg = client.messages.create(
        model=model,
        max_tokens=max_tokens,
        system=system or "You are a helpful writer.",
        messages=[{"role": "user", "content": prompt}],
    )
    return msg.content[0].text


def _pollinations(prompt: str, system: str, max_tokens: int) -> str:
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    errors = []
    for url in ("https://text.pollinations.ai/openai", "https://gen.pollinations.ai/v1/chat/completions"):
        try:
            r = requests.post(
                url, json={"model": "openai", "messages": messages, "max_tokens": max_tokens}, timeout=120
            )
            r.raise_for_status()
            return r.json()["choices"][0]["message"]["content"]
        except Exception as e:
            errors.append(f"{url}: {e}")
    raise RuntimeError("Pollinations text failed: " + "; ".join(errors))


def complete(prompt: str, system: str = "", max_tokens: int = 1800) -> str:
    if os.environ.get("ANTHROPIC_API_KEY"):
        try:
            return _anthropic(prompt, system, max_tokens)
        except Exception as e:
            print(f"Anthropic failed, falling back: {e}")
    return _pollinations(prompt, system, max_tokens)
