"""Titles, descriptions and tags, following docs/style_guide.md sections 9 and 10.

Title pattern measured on 100 streamer clip Shorts with 1M+ views:
    Streamer's real name + present tense verb + the concrete situation + 1 or 2 emojis
    "Kai Cenat Gets Forced To Take Care Of A Baby On Stream 😂"

With ANTHROPIC_API_KEY set, Claude writes 5 candidates and we pick the best valid one.
Without it the free Pollinations model does the same, and if that fails or every candidate
breaks a rule, a rule based title is built from the Twitch clip name or a quote from the
clip. Every title passes the same checks: name first, 25 to 62 characters, no hashtags,
no dashes, not all caps, no vague bait.
"""
import json
import re

from . import safety

NAMES = {
    "ishowspeed": "IShowSpeed", "kaicenat": "Kai Cenat", "jynxzi": "Jynxzi", "caseoh_": "CaseOh",
    "zackrawrr": "Asmongold", "asmongold": "Asmongold", "xqc": "xQc", "hasanabi": "Hasan",
    "stableronaldo": "Stable Ronaldo", "lacy": "Lacy", "sketch": "Sketch",
    "adinross": "Adin Ross", "iceposeidon": "Ice Poseidon", "n3on": "N3on", "destiny": "Destiny",
}
# other ways people (and Whisper) write the same names; used to check the title starts right
ALIASES = {
    "IShowSpeed": ["speed", "ishowspeed"], "Kai Cenat": ["kai"], "Asmongold": ["asmon", "asmongold"],
    "Hasan": ["hasan", "hasanabi"], "Stable Ronaldo": ["ron", "stable"], "CaseOh": ["caseoh"],
}
HASHTAG = {
    "IShowSpeed": "#IShowSpeed", "Kai Cenat": "#KaiCenat", "Jynxzi": "#Jynxzi", "CaseOh": "#CaseOh",
    "Asmongold": "#Asmongold", "xQc": "#xQc", "Hasan": "#HasanAbi", "Stable Ronaldo": "#StableRonaldo",
    "Lacy": "#Lacy", "Sketch": "#Sketch", "Adin Ross": "#AdinRoss", "Ice Poseidon": "#IcePoseidon",
    "N3on": "#N3on", "Destiny": "#Destiny",
}
SPECIAL_TAGS = {"grand theft auto vi": ["#GTA6"], "grand theft auto v": ["#GTA5"], "just chatting": []}
EMOJIS = ["😭", "😂", "💀", "😳", "👀", "🔥", "🤣", "😱", "🗿"]
BAIT = ["you won't believe", "you wont believe", "can't believe this happened", "insane moment",
        "must watch", "gone wrong", "watch till the end", "crazy moment"]

TOP_EXAMPLES = [
    "Kai Cenat Gets Forced To Take Care Of A Baby On Stream 😂",
    "Kai Cenat Put On Nike Tech For Ice Spice 😂",
    "Jynxzi didn't realize he got sent his own clip 😭",
    "Lacy Thinks Tyla Has a Crush on Him 😂💀",
    "Speed pulled a 500 IQ move after getting caught 💀",
    "Sketch Breaks Character On Date",
    "Stable Ronaldo Knows Every Streamer Reference! 😭",
    "CaseOh's Dumbest Hiding Spot Ever 😭",
    "xQc Reacts To His Lookalike Getting Arrested 👀",
]


def pretty_name(clip: dict) -> str:
    login = (clip.get("streamer_login") or "").lower()
    return NAMES.get(login) or NAMES.get(clip.get("streamer", "").lower()) or clip.get("streamer", "").strip("_")


GAME_SHORT = {"grand theft auto vi": "GTA 6", "grand theft auto v": "GTA 5", "counter-strike": "CS2",
              "tom clancy's rainbow six siege": "Rainbow Six", "league of legends": "League"}


def short_game(game: str) -> str:
    return GAME_SHORT.get((game or "").lower(), game or "")


def game_hashtags(game: str) -> list[str]:
    if not game:
        return []
    special = SPECIAL_TAGS.get(game.lower())
    if special is not None:
        return special
    slug = re.sub(r"[^A-Za-z0-9]", "", game)
    return [f"#{slug}"] if slug and len(slug) <= 24 else []


# ---- cleaning and checks ----------------------------------------------------
def _clean(title: str) -> str:
    title = title.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    title = re.sub(r"[\u2010-\u2015\u2212]", " ", title)  # no long dashes, "12‑person" stays two words
    title = re.sub(r"\s[-_~]+\s|\s-|-\s", " ", title)       # no dashes used as separators
    title = re.sub(r"#\w+", "", title)                       # never hashtags in the title
    # keep ASCII plus our emoji set only
    title = "".join(ch for ch in title if ch.isascii() or ch in "".join(EMOJIS))
    title = re.sub(r"\s+", " ", title).strip().strip("'")
    if title.startswith('"') and title.endswith('"') and title.count('"') == 2:
        title = title[1:-1]
    return title.strip()


def _squash(x: str) -> str:
    return re.sub(r"[^a-z0-9]", "", x.lower())


def _starts_with_name(title: str, name: str) -> bool:
    first = _squash(title[: len(name) + 4])
    keys = [_squash(name)] + ALIASES.get(name, [])
    return any(first.startswith(k) for k in keys)


def _split_emojis(title: str) -> tuple[str, str]:
    text = title
    tail = ""
    while text and text[-1] in "".join(EMOJIS) or text.endswith(" "):
        tail = text[-1] + tail
        text = text[:-1]
    return text.strip(), tail.replace(" ", "")


def problems(title: str, name: str) -> list[str]:
    text, _ = _split_emojis(title)
    out = []
    if not _starts_with_name(text, name):
        out.append("does not start with the name")
    if not 16 <= len(text) <= 62:
        out.append(f"length {len(text)}")
    letters = [c for c in text if c.isalpha()]
    if letters and sum(c.isupper() for c in letters) > 0.7 * len(letters):
        out.append("all caps")
    if any(b in text.lower() for b in BAIT):
        out.append("vague bait")
    if "#" in text or " - " in text:
        out.append("hashtag or dash")
    if any(ch in "".join(EMOJIS) for ch in text):
        out.append("emoji in the middle")
    if safety.has_swear(text):
        out.append("swear word")
    return out


GENERIC = set("""
reacts react reaction gets got get finds found sees saw see tries tried try thinks think realizes realized
notices noticed notice cant can't couldnt couldn't believe believes stop stops laughing laugh laughs scared
scares shocked shock loses lost lose mind almost every first never finally when after before this that what
chat stream streamer streaming moment best worst funniest craziest crazy wild actually really just still
makes made make goes going says said tells told asks asked catches caught crashes crashed crash freaks freaking
out his her their him them they with from about into over under giant huge big little rage rages raging
screams screamed yells yelled panics panicked cries cried hilarious everyone everybody someone nobody
the and for are was were has had have can will would could should not too very most more again
while live himself herself instantly immediately completely totally literally hard fast
shouts shouted calls called roasts roasted hits starts keeps refuses begs warns blames sings dances jumps
runs drives steals kills dies fights meets plays wins beats breaks quits leaves reveals admits spots hears
npc npcs game clip line time first random fan fans friend friends
""".split())


def _stem(w: str) -> str:
    return re.sub(r"[^a-z0-9]", "", w.lower())[:5]


def ungrounded(title: str, name: str, sources: str) -> list[str]:
    """Content words in the title that appear nowhere in the clip name, transcript or game.
    A title may rephrase, but it must not invent what happens."""
    src = {_stem(w) for w in re.findall(r"[A-Za-z0-9']+", sources)}
    name_bits = {_stem(w) for w in re.findall(r"[A-Za-z0-9']+", name + " " + " ".join(ALIASES.get(name, [])))}
    text, _ = _split_emojis(title)
    out = []
    for w in re.findall(r"[A-Za-z0-9']+", text):
        lw = w.lower().strip("'")
        if len(lw) < 3 or lw in GENERIC or lw.rstrip("s") in GENERIC or _stem(lw) in name_bits:
            continue
        if _stem(lw) not in src:
            out.append(w)
    return out


def _emoji_for(text: str) -> str:
    t = text.lower()
    if re.search(r"laugh|funny|joke|lol|lmao|crack|roast", t):
        return "😂"
    if re.search(r"scar|scream|jump|spider|horror|ghost|monster|terrif|chase", t):
        return "😳"
    if re.search(r"fail|die|died|dead|rage|crash|lost|lose|fell|broke|ban|caught", t):
        return "💀"
    if re.search(r"notice|secret|found|reveal|exposed|real", t):
        return "👀"
    return "😭"


def finish(title: str) -> str:
    """Ensure 1 or 2 emojis at the end."""
    text, tail = _split_emojis(_clean(title))
    tail = tail[:2] or _emoji_for(text)
    return f"{text} {tail}"


# ---- LLM titles --------------------------------------------------------------
def _prompt(clip: dict, transcript: str, peak_line: str) -> str:
    game = short_game(clip.get("game_name") or "") or "unknown"
    return (
        "You title YouTube Shorts for a streamer clip channel.\n\n"
        f"Streamer (always use exactly this name first): {clip['streamer']}\n"
        f"Game or category: {game}\n"
        f"Name a viewer gave this clip on Twitch: {clip['title']!r}\n"
        f"Everything said in the clip (auto transcript, may have errors): {transcript[:700]!r}\n"
        f"Line said at the loudest moment: {peak_line!r}\n\n"
        "Titles that got millions of views:\n- " + "\n- ".join(TOP_EXAMPLES) + "\n\n"
        "Write 5 different titles for THIS clip in that style:\n"
        f"- start with {clip['streamer']}, then a present tense verb, then the concrete situation\n"
        "- only claim what the Twitch name and transcript show; never invent people, events or numbers\n"
        "- if it is unclear what happens, build the title around the reaction or the line they said\n"
        "- 30 to 60 characters, Title Case or sentence case, end with 1 or 2 of these emojis: "
        + " ".join(EMOJIS) + "\n"
        "- no hashtags, no dashes or hyphens, no quotes around the whole title, not all caps\n"
        "- no vague bait like 'you won't believe' or 'insane moment'\n"
        "- no swear words, even if the streamer swears (YouTube limits ads on titles with swearing)\n\n"
        'Reply with JSON only: {"titles": ["...", "...", "...", "...", "..."]}'
    )


def _ai_titles(clip: dict, transcript: str, peak_line: str) -> list[str]:
    try:
        from . import llm

        raw = llm.complete(_prompt(clip, transcript, peak_line), max_tokens=400)
        m = re.search(r"\{.*\}", raw or "", re.S)
        titles = json.loads(m.group(0))["titles"] if m else [l for l in (raw or "").splitlines() if l.strip()]
        return [str(t) for t in titles][:8]
    except Exception as e:  # never let a title kill the upload
        print(f"AI titles failed, using rules: {e}")
        return []


def _title_case(t: str) -> str:
    small = {"a", "an", "the", "and", "or", "of", "in", "on", "to", "at", "for", "by", "with"}
    words = t.lower().split()
    out = []
    for i, w in enumerate(words):
        if w in ACRONYMS:
            out.append(ACRONYMS[w])
        else:
            out.append(w if (i and w in small) else w[:1].upper() + w[1:])
    return " ".join(out)


JUNK = re.compile(r"^(w|l|lol|lmao|lmfao|omg|bruh|wtf|nah+|yo+|clip|clipped|\W+)$", re.I)
ACRONYMS = {"gta": "GTA", "npc": "NPC", "irl": "IRL", "fps": "FPS", "ai": "AI", "nba": "NBA", "nfl": "NFL", "ufc": "UFC", "rp": "RP"}


def rule_title(clip: dict, transcript: str = "", peak_line: str = "") -> str:
    """Good title without any LLM: tidy the viewer's Twitch clip name, or quote the clip."""
    name = clip["streamer"]
    t = _clean(clip.get("title", "")).replace("&", " and ")
    who = [clip.get("streamer_login", "") or "@@", name] + ALIASES.get(name, [])
    names_re = r"\b(" + "|".join(re.escape(x) for x in who) + r")"
    owner = f"{name}'s" if re.search(names_re + r"'s\b", t, re.I) else name
    first = re.match(r"\W*" + names_re, t, re.I)
    mid = re.search(names_re, t, re.I)
    if mid and not first:
        # "Spiders Attacking & Chasing Caseoh Again!" -> "CaseOh: Spiders Attacking and Chasing Him Again!"
        t = re.sub(names_re + r"('s)?\b", lambda m: "his" if m.group(2) else "him", t, flags=re.I)
        owner = f"{name}:"
    t = re.sub(names_re + r"('s)?\b", "", t, flags=re.I).strip(" :,.")
    words = [w for w in t.split() if not JUNK.match(w)]
    descriptive = len(words) >= 2 and len(set(w.lower() for w in words)) >= 2
    if descriptive:
        body = " ".join(words)
        letters = [c for c in body if c.isalpha()]
        uppers = sum(c.isupper() for c in letters)
        if letters and (uppers > 0.6 * len(letters) or uppers == 0):
            body = _title_case(body)
        cand = f"{owner} {body}"
        if not problems(finish(cand), name):
            return finish(cand)
    quote = _clean(peak_line or transcript)
    sentences = [x.strip() for x in re.split(r"(?<=[.!?])\s+", quote) if len(x.split()) >= 3]
    quote = sentences[0] if sentences else quote
    quote = re.sub(r"[^\w' !?]", "", quote).strip()
    qwords = quote.split()
    if 3 <= len(qwords):
        q = " ".join(qwords[:8]).rstrip(" ,")
        cand = f'{name}: "{_title_case(q)}"'
        if not problems(finish(cand), name):
            return finish(cand)
    game = short_game(clip.get("game_name") or "")
    if game and game.lower() != "just chatting" and len(game) < 20:
        return finish(f"{name} Could Not Believe This Happened In {game}")
    return finish(f"{name} Could Not Stop Laughing At This")


def best_title(clip: dict, transcript: str = "", peak_line: str = "") -> tuple[str, str]:
    """Returns (title, source) where source is 'ai' or 'rules'."""
    name = clip["streamer"]
    sources = " ".join([clip.get("title", ""), transcript, peak_line, clip.get("game_name", ""),
                        short_game(clip.get("game_name", ""))])
    for cand in _ai_titles(clip, transcript, peak_line):
        title = finish(cand)
        bad = problems(title, name)
        made_up = ungrounded(title, name, sources)
        if made_up:  # accuracy first: every content word must come from the clip
            bad.append(f"not in the clip: {' '.join(made_up)}")
        if not bad:
            return title, "ai"
        print(f"title rejected ({', '.join(bad)}): {title!r}")
    return rule_title(clip, transcript, peak_line), "rules"


# Broad, high volume hashtags added after the 3 specific ones (which show above the title).
# YouTube ignores every hashtag if there are more than 15, so we stay at 8 or fewer.
POPULAR = {
    "clips": ["#Shorts", "#Streamer", "#FunnyMoments", "#Gaming", "#Viral"],
    "podcast": ["#Shorts", "#PodcastClips", "#Motivation", "#Viral"],
    "ranking": ["#Shorts", "#Streamer", "#FunnyMoments", "#Gaming", "#Viral"],
    "real_facts": ["#Shorts", "#Facts", "#DidYouKnow", "#Science", "#Viral"],
    "weird_history": ["#Shorts", "#History", "#DidYouKnow", "#Facts", "#Viral"],
    "what_if_real": ["#Shorts", "#WhatIf", "#Science", "#DidYouKnow", "#Viral"],
    "what_if": ["#Shorts", "#WhatIf", "#Story", "#Viral"],
    "horror": ["#Shorts", "#Horror", "#ScaryStories", "#Creepy", "#Viral"],
    "cartoon_comedy": ["#Shorts", "#Cartoon", "#Animation", "#Funny", "#Viral"],
    "cartoon_moral": ["#Shorts", "#Cartoon", "#Animation", "#Story", "#Viral"],
}


def hashtag_line(specific: list[str], kind: str, limit: int = 8) -> str:
    """Specific tags first (streamer, game, topic), then popular ones, no duplicates, at most `limit`."""
    seen, out = set(), []
    for t in specific + POPULAR.get(kind, ["#Shorts", "#Viral"]):
        t = "#" + re.sub(r"[^A-Za-z0-9]", "", t.lstrip("#"))
        if len(t) > 1 and t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
    return " ".join(out[:limit])


def make_metadata(clip: dict, base_tags: list[str], transcript: str = "", peak_line: str = "") -> dict:
    if clip.get("platform") in ("youtube", "drive"):
        return make_podcast_metadata(clip, base_tags, transcript, peak_line)
    clip = {**clip, "streamer": pretty_name(clip)}
    title, source = best_title(clip, transcript, peak_line)
    name = clip["streamer"]
    kick = clip.get("platform") == "kick"
    tags_line = [HASHTAG.get(name, "#" + re.sub(r"[^A-Za-z0-9]", "", name))]
    tags_line += game_hashtags(clip.get("game_name", ""))[:1]
    tags_line += ["#Kick" if kick else "#Twitch"]
    plain, _ = _split_emojis(title)
    live = f"https://kick.com/{clip['streamer_login']}" if kick else f"https://twitch.tv/{clip['streamer_login']}"
    lines = [
        plain,
        "",
        f"Clip from {name}'s {'Kick' if kick else 'Twitch'} stream. Watch live: {live}",
        f"Original clip: {clip['url']}",
        "",
        hashtag_line(tags_line[:3], "clips"),
    ]
    extra = [name, f"{name} clips"] + ([clip["game_name"]] if clip.get("game_name") else []) + [
        "streamer", "funny moments", "gaming", "kick clips" if kick else "twitch clips"]
    tags = list(dict.fromkeys(base_tags + extra))
    return {"title": title[:100], "short_title": title, "description": "\n".join(lines), "tags": tags,
            "title_source": source}


def make_story_metadata(story: dict, base_tags: list[str], lane: str) -> dict:
    title = story["title"]
    full_title = f"{title} #Shorts"[:100]
    tag_line = hashtag_line([t for t in story["hashtags"] if t.lower() != "#shorts"][:3], story.get("format", ""))
    lines = [
        title,
        "",
        (f"Story and voice made with AI. Footage from {story.get('footage') or 'Pixabay'}." if story.get("source") == "stock"
         else "Story, voice and visuals made with AI."),
        "",
        tag_line,
    ]
    tags = list(dict.fromkeys(base_tags + [t.lstrip("#") for t in tag_line.split()] + [lane, "ai story"]))
    return {"title": full_title, "short_title": title, "description": "\n".join(lines), "tags": tags}


def make_choice_metadata(story: dict, base_tags: list[str], lane: str, series: dict | None) -> dict:
    """'You Decide' parts: the title says which part, the description carries the vote and links back."""
    part, last = story["part"], story["last"]
    title = f"{story['title']} (Part {part})"
    lines = [title, ""]
    if story.get("options"):
        lines += [f"Comment A or B. The most voted answer decides Part {part + 1}.",
                  f"A: {story['options']['A']}", f"B: {story['options']['B']}", ""]
    if series:
        for p in series["parts"]:
            lines.append(f"Part {p['part']}: https://youtube.com/shorts/{p['video']}")
        lines.append("")
    if part >= last:
        lines += ["The end. Would you have done it differently?", ""]
    lines += [f"Story and voice made with AI. Footage from {story.get('footage') or 'Pixabay'}.", ""]
    tags_line = " ".join(dict.fromkeys(["#Shorts", "#WhatWouldYouDo", "#YouDecide"]
                                       + [t for t in story["hashtags"] if t.lower() != "#shorts"][:2]))
    lines.append(tags_line)
    tags = list(dict.fromkeys(base_tags + [t.lstrip("#") for t in tags_line.split()]
                              + [lane, "what would you do", "choose your path", "interactive story"]))
    return {"title": f"{title} #Shorts"[:100], "short_title": title, "description": "\n".join(lines), "tags": tags}


# ---- podcast clips (YouTube, Creative Commons or a clipping program) -----------------------------
PODCAST_EXAMPLES = [
    "Self Esteem Expert Explains Why You Feel Stuck 😳",
    "Neal Brennan Gets Brutally Honest About Fame 💀",
    "He Lost Everything Then Did This 👀",
    "Doctor Reveals The Morning Habit Ruining Your Sleep 😳",
    "Comedian Roasts His Own Family On The Podcast 😂",
]


PODCAST_WORDS = set("""why how truth secret secrets real reason reasons difference explains explain explained
breaks down honest brutally advice lesson lessons mistake mistakes habit habits most people everyone nobody
great good bad best worst keep keeps never always truly finally hard simple""".split())


def _podcast_prompt(clip: dict, transcript: str, peak_line: str) -> str:
    return (
        "You title YouTube Shorts for a podcast clip channel.\n\n"
        f"Podcast: {clip['streamer']}\n"
        f"Full episode title: {clip['title']!r}\n"
        + (f"Guest: {clip['guest']}\n" if clip.get("guest") else "")
        + f"Everything said in the clip (auto transcript, may have errors): {transcript[:900]!r}\n"
        f"Line said at the loudest moment: {peak_line!r}\n\n"
        "Titles in the style that gets views:\n- " + "\n- ".join(PODCAST_EXAMPLES) + "\n\n"
        "Write 5 different titles for THIS clip:\n"
        "- a curiosity hook about the one idea or story in the clip; name the guest or show only if the "
        "episode title names them\n"
        "- only claim what the transcript and episode title show; never invent people, events or numbers\n"
        "- never say someone won, beat or destroyed anybody unless the speaker says exactly that\n"
        "- keep the speaker's limits: 'I prefer X in communication style' must not become 'prefers X'\n"
        "- 30 to 60 characters, Title Case, end with 1 or 2 of these emojis: " + " ".join(EMOJIS) + "\n"
        "- no hashtags, no dashes or hyphens, no quotes around the whole title, not all caps, no swear words\n"
        "- no vague bait like 'you won't believe' or 'insane moment'\n\n"
        'Reply with JSON only: {"titles": ["...", "...", "...", "...", "..."]}'
    )


def podcast_title(clip: dict, transcript: str = "", peak_line: str = "") -> tuple[str, str]:
    sources = " ".join([clip.get("title", ""), clip.get("streamer", ""), clip.get("guest", ""), transcript, peak_line])
    try:
        from . import llm

        raw = llm.complete(_podcast_prompt(clip, transcript, peak_line), max_tokens=400)
        m = re.search(r"\{.*\}", raw or "", re.S)
        cands = [str(t) for t in json.loads(m.group(0))["titles"]][:8] if m else []
    except Exception as e:
        print(f"AI titles failed, using rules: {e}")
        cands = []
    for cand in cands:
        title = finish(cand)
        bad = problems(title, "")
        # podcast titles name the idea ("Why Comedians Keep Failing"), so a couple of theme words
        # are fine; more than that means the title is about something else
        made_up = [w for w in ungrounded(title, "", sources) if w.lower() not in PODCAST_WORDS]
        if len(made_up) > 2:
            bad.append(f"not in the clip: {' '.join(made_up)}")
        if not bad:
            return title, "ai"
        print(f"title rejected ({', '.join(bad)}): {title!r}")
    # rules: a quote from the clip, else the episode title
    quote = re.sub(r"[^\w' !?]", "", _clean(peak_line or transcript)).split()[:8]
    if len(quote) >= 4 and len({w.lower() for w in quote}) >= 0.75 * len(quote):  # not "really really really"
        cand = finish(f'"{_title_case(" ".join(quote[:8]))}"')
        if not problems(cand, ""):
            return cand, "rules"
    ep = re.sub(r"[|:].*$", "", _clean(clip.get("title", ""))).strip()
    if sum(ch.isupper() for ch in ep) > 0.6 * max(1, sum(ch.isalpha() for ch in ep)):
        ep = _title_case(ep)  # "GTA VI IS BIGGER THAN THE WORLD CUP" -> "GTA Vi Is Bigger Than the World Cup"
    if 16 <= len(ep) <= 60 and not problems(finish(ep), ""):
        return finish(ep), "rules"
    return finish(f"{clip['streamer'][:40]} Said This On The Podcast"), "rules"


def make_ready_metadata(clip: dict, base_tags: list[str]) -> dict:
    """Paid campaign clip: title and caption were written by hand to the campaign's rules."""
    c, prog = clip["ready"], clip["program"]
    must = prog.get("must_say", "")
    if must.lower() not in c["caption"].lower():
        raise ValueError(f"caption of {clip['id']} does not say {must!r}, the campaign would reject it")
    lines = [c["caption"], "", prog["credit"], "", hashtag_line(prog.get("hashtags") or [], "podcast")]
    return {"title": c["title"][:100], "short_title": c["title"], "description": "\n".join(lines),
            "tags": list(dict.fromkeys((prog.get("tags") or []) + ["podcast clips"])), "title_source": "hand",
            "category": "28", "paid": True}


def make_podcast_metadata(clip: dict, base_tags: list[str], transcript: str = "", peak_line: str = "") -> dict:
    show = clip["streamer"]
    if clip.get("ready"):
        return make_ready_metadata(clip, base_tags)
    title, source = podcast_title(clip, transcript, peak_line)
    plain, _ = _split_emojis(title)
    prog = clip.get("program") or {}
    if prog:
        credit = [prog.get("credit") or f"Official clip from the {show} clipping program."]
    else:
        credit = [f"Used under the Creative Commons Attribution license (CC BY). Credit: {show}"
                  + (f" ({clip['channel_url']})" if clip.get("channel_url") else "")]
    if prog.get("ending"):  # the campaign wants a short caption that ends by pointing to the full episode
        lines = [f"{plain}. {prog['ending']}" if plain[-1:] not in "?!." else f"{plain} {prog['ending']}", "",
                 *credit, "", " ".join(prog["hashtags"])]
        tags = list(dict.fromkeys(base_tags + [show, clip.get("guest") or show, "podcast clips"]))
        return {"title": title[:100], "short_title": title, "description": "\n".join(lines), "tags": tags,
                "title_source": source, "category": "22", "paid": bool(prog.get("paid"))}
    show_tag = "#" + re.sub(r"[^A-Za-z0-9]", "", show)[:30]
    specific = [t for t in (prog.get("hashtags") or [])][:2] or [show_tag]
    lines = [plain, "", f"Clip from {show}: {_clean(clip['title'])}"]
    if clip.get("url"):
        lines.append(f"Full episode: {clip['url']}")
    if prog.get("caption"):  # text a clipping campaign requires in every post
        lines.append(str(prog["caption"]))
    lines += [*credit, "", hashtag_line((specific + ["#Podcast"])[:3], "podcast")]
    tags = list(dict.fromkeys(base_tags + [show, f"{show} clips", "podcast", "podcast clips", "interview"]))
    return {"title": title[:100], "short_title": title, "description": "\n".join(lines), "tags": tags,
            "title_source": source, "category": "22"}
