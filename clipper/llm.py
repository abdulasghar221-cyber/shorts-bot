"""One function to get text from an LLM. Free first.

Order (first key that is set wins, each falls through to the next on error):
  GROQ_API_KEY      Groq free tier (console.groq.com, no card)        OpenAI compatible
  GEMINI_API_KEY    Google AI Studio free tier (aistudio.google.com)  OpenAI compatible
  ANTHROPIC_API_KEY Claude (paid, optional)
  Pollinations      keyless, often down (last resort)
"""
import base64
import os
import re
import subprocess
import time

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
# models that can look at pictures, best first
SEES = {"GROQ_API_KEY": ["qwen3.8", "llama-4", "-vl", "vision"],
        "GEMINI_API_KEY": ["gemini-flash-latest", "gemini-2.5-flash", "flash"]}
SEE_TOKENS = 800  # room for an answer about a picture, must stay under 1,000 (Groq). Groq counts the room we ask
# for against its daily limit, not only what is used, so short answers ask for less
CF_SEES = ["@cf/meta/llama-4-scout-17b-16e-instruct", "@cf/mistralai/mistral-small-3.1-24b-instruct"]
# the only models that may write a title: smaller ones called "Unleashes Chaos in Raid" a 9 out of 10
STRONG = {"GROQ_API_KEY": ["gpt-oss-120b", "llama-4-maverick", "llama-3.3-70b"],
          "GEMINI_API_KEY": ["gemini-flash-latest", "gemini-2.5-flash"]}
CF_STRONG = ["@cf/openai/gpt-oss-120b", "@cf/meta/llama-3.3-70b-instruct-fp8-fast"]
_listed: dict = {}
_spent: set = set()  # models whose free limit for today is used up (each model has its own)


_used: set = set()
tally: dict = {}  # model: [calls, tokens in, of those repeated (free of the limit), tokens out]


def _count(model: str, usage: dict) -> None:
    t = tally.setdefault(model, [0, 0, 0, 0])
    again = (usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
    for i, n in enumerate((1, usage.get("prompt_tokens") or 0, again, usage.get("completion_tokens") or 0)):
        t[i] += n


def usage_lines() -> list[str]:
    return [f"AI use {m}: {c} calls, {i} tokens in ({a} repeated), {o} out" for m, (c, i, a, o) in tally.items()]


class Spent(RuntimeError):
    """This model's free limit is used up for now."""


def _models(base: str, key: str, prefs: list, sees: bool = False, strict: bool = False) -> list[str]:
    """Providers retire model names often, so ask which ones exist. Best match first, then the next
    best ones: every model has its own free limit, so one being used up does not stop us."""
    if base not in _listed:
        r = requests.get(f"{base}/models", headers={"Authorization": f"Bearer {key}"}, timeout=30)
        r.raise_for_status()
        _listed[base] = [m["id"].removeprefix("models/") for m in r.json().get("data", [])]
    skip = [x for x in SKIP if not (sees and x == "vision")]
    usable = [i for i in _listed[base] if not any(x in i.lower() for x in skip)]
    found = []
    for pref in prefs:
        found += [i for i in usable if pref in i.lower() and i not in found][:1]
    if not found and not sees and not strict:
        found = usable[:1]
    if not found:
        raise RuntimeError("no usable model listed")
    return [m for m in found if (base, m) not in _spent][:4]


def _messages(prompt: str, system: str) -> list:
    m = [{"role": "system", "content": system}] if system else []
    return m + [{"role": "user", "content": prompt}]


def _used_up(answer: str) -> bool:
    """A 429 about the whole day. Groq also sends 429 for a busy minute and for one request that asks
    for too much: those say nothing about the next request."""
    return bool(re.search(r"per day|\b(RPD|TPD)\b|daily", answer, re.I))


def _openai_compat(base: str, key: str, model: str, prompt: str, system: str, max_tokens: int, effort: str = "") -> str:
    # writers spend tokens thinking, so they get room. An answer about a picture is short, and Groq turns
    # the request down when it could be longer than 1,000 tokens.
    room = max(max_tokens, 4000) if isinstance(prompt, str) else max_tokens
    body = {"model": model, "messages": _messages(prompt, system), "max_tokens": room}
    # Cloudflare charges for every token, so there the writer thinks less. Groq counts questions, so
    # thinking less would save nothing. The other models do not know this setting.
    if effort and "gpt-oss" in model and model.startswith("@cf/"):
        body["reasoning_effort"] = effort
    for wait in (True, True, True, False):
        r = requests.post(f"{base}/chat/completions", headers={"Authorization": f"Bearer {key}"}, timeout=120,
                          json=body)
        if r.status_code == 400 and body.pop("reasoning_effort", None):
            continue  # it does not know the setting after all: ask without it
        if r.status_code != 429 or not wait or _used_up(r.text):
            break
        # free tiers count tokens per minute: wait for the next minute
        try:
            pause = float(r.headers.get("retry-after") or 20)
        except ValueError:
            pause = 20.0
        if pause > 65:
            break
        time.sleep(pause + 1)
    if r.status_code >= 400:
        said = re.sub(r"org_\w+", "org", r.text)  # the logs are public
        print(f"{model} said no: HTTP {r.status_code} {' '.join(said.split())[:330]}")
        if r.status_code == 429 and _used_up(said):
            raise Spent(f"HTTP 429 {said[:160]}")
        raise RuntimeError(f"HTTP {r.status_code} {said[:200]}")
    d = r.json()
    _count(model, d.get("usage") or {})
    return d["choices"][0]["message"]["content"]


def _anthropic(prompt: str, system: str, max_tokens: int) -> str:
    import anthropic

    client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])
    model = os.environ.get("ANTHROPIC_MODEL", "claude-haiku-5-5")
    msg = client.messages.create(model=model, max_tokens=max_tokens, system=system or "You are a helpful writer.",
                                 messages=[{"role": "user", "content": prompt}])
    return msg.content[0].text


def _first_answer(base: str, key: str, models: list, prompt, system: str, max_tokens: int,
                  effort: str = "") -> str:
    errors = []
    for model in models:
        try:
            out = _openai_compat(base, key, model, prompt, system, max_tokens, effort)
            out = re.sub(r"(?s)<think>.*?</think>", "", out or "").strip()
            if out:
                if model not in _used:
                    _used.add(model)
                    print(f"LLM model: {model}")
                return out
            errors.append(f"{model}: empty answer")
        except Spent as e:
            _spent.add((base, model))
            errors.append(f"{model}: {e}")
        except Exception as e:
            errors.append(f"{model}: {str(e)[:160]}")
    raise RuntimeError("; ".join(errors) or "every model is used up for today")


def _cloudflare() -> tuple[str, str] | None:
    acct, key = os.environ.get("CF_ACCOUNT_ID"), os.environ.get("CF_API_TOKEN")
    return (f"https://api.cloudflare.com/client/v4/accounts/{acct}/ai/v1", key) if acct and key else None


def see(prompt: str, jpeg: bytes, system: str = "", room: int = SEE_TOKENS) -> str:
    """Answer about a picture, from the first free model that can look at one. Raises if none can."""
    data = base64.b64encode(jpeg).decode()
    parts = [{"type": "text", "text": prompt},
             {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{data}"}}]
    errors = []
    for env, base, _, _ in OPENAI_COMPAT:
        key = os.environ.get(env)
        if key:
            try:
                return _first_answer(base, key, _models(base, key, SEES[env], sees=True), parts, system, room)
            except Exception as e:
                errors.append(f"{env.split('_')[0].title()}: {str(e)[:300]}")
    cf = _cloudflare()
    if cf:
        try:
            return _first_answer(*cf, [m for m in CF_SEES if (cf[0], m) not in _spent], parts, system, room)
        except Exception as e:
            errors.append(f"Cloudflare: {str(e)[:300]}")
    raise RuntimeError("; ".join(errors) or "no key for a model that can see")


def hear(src, log=print) -> str:
    """Everything said, from the big Whisper model on Groq's free tier. Only used to understand the
    clip (captions keep their own timing). "" when it is not available."""
    key = os.environ.get("GROQ_API_KEY")
    if not key:
        return ""
    try:
        audio = subprocess.run(["ffmpeg", "-v", "error", "-i", str(src), "-vn", "-ac", "1", "-ar", "16000",
                                "-b:a", "48k", "-f", "mp3", "-"], capture_output=True, check=True).stdout
        r = requests.post("https://api.groq.com/openai/v1/audio/transcriptions", timeout=60,
                          headers={"Authorization": f"Bearer {key}"},
                          files={"file": ("clip.mp3", audio, "audio/mpeg")},
                          data={"model": "whisper-large-v3-turbo", "language": "en", "temperature": "0"})
        r.raise_for_status()
        return re.sub(r"\s+", " ", r.json().get("text", "")).strip()[:1500]
    except Exception as e:
        log(f"Second speech check not available: {str(e)[:120]}")
        return ""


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


def strong(prompt: str, system: str = "", max_tokens: int = 900, effort: str = "") -> str:
    """Like complete(), but only from the best models. Raises when all of them are used up: no
    weaker model takes over."""
    errors = []
    for env, base, _, _ in OPENAI_COMPAT:
        key = os.environ.get(env)
        if key:
            try:
                return _first_answer(base, key, _models(base, key, STRONG[env], strict=True), prompt, system, max_tokens, effort)
            except Exception as e:
                errors.append(f"{env.split('_')[0].title()}: {str(e)[:300]}")
    cf = _cloudflare()
    if cf:
        try:
            return _first_answer(*cf, [m for m in CF_STRONG if (cf[0], m) not in _spent], prompt, system, max_tokens, effort)
        except Exception as e:
            errors.append(f"Cloudflare: {str(e)[:300]}")
    raise RuntimeError("; ".join(errors) or "no key for a strong model")


def complete(prompt: str, system: str = "", max_tokens: int = 1800) -> str:
    for env, base, prefs, model_env in OPENAI_COMPAT:
        key = os.environ.get(env)
        if key:
            try:
                models = [os.environ[model_env]] if os.environ.get(model_env) else _models(base, key, prefs)
                return _first_answer(base, key, models, prompt, system, max_tokens)
            except Exception as e:
                print(f"{env.split('_')[0].title()} failed, falling back: {e}")
    if os.environ.get("ANTHROPIC_API_KEY"):
        try:
            return _anthropic(prompt, system, max_tokens)
        except Exception as e:
            print(f"Anthropic failed, falling back: {e}")
    cf = _cloudflare()
    if cf:
        try:
            return _first_answer(*cf, [m for m in CF_SEES if (cf[0], m) not in _spent], prompt, system, max_tokens)
        except Exception as e:
            print(f"Cloudflare failed, falling back: {e}")
    return _pollinations(prompt, system, max_tokens)
