"""Keep the channel safe: never post sexual clips or slurs, never put swearing in titles.

YouTube limits or removes Shorts with sexual content or hate speech, and swear words in a
title cost ads and reach. The transcript is checked before anything is rendered or posted.
"""
import re

# hate speech: one hit and the clip is out
SLURS = re.compile(r"\b(n[i1]gg\w*|f[a4]gg?\w*|retard\w*|trann\w*|k[i1]ke\w*|ch[i1]nk\w*)\b", re.I)
# sexual talk: two hits and the clip is out (one stray word happens in normal banter)
SEXUAL = re.compile(
    r"\b(dick\w*|cock\w*|puss(y|ies)|jerk(ing)? (off|my)|cum(ming)?|porn\w*|nude\w*|naked|tits|titties|boobs?|"
    r"horny|masturbat\w*|onlyfans|blowjob\w*|sex(ual|y)?|penis\w*|vagina\w*|naughty bits|dildo\w*|"
    r"vibrator\w*|butt ?plug\w*|anal|orgasm\w*|erection\w*|boner\w*|strip ?club\w*|stripper\w*|"
    r"gooning|gooned|gooners?|goon(ing)? (job|cave|sesh)\w*|double goon|edging|jork\w*|jack(ing|ed)? off|"
    r"slam(med|ming)? her|her waist|her body|booty|thicc|gyat\w*|rizz(ed|ing)? her up)\b", re.I)
# fine inside the clip, never in a title
SWEARS = re.compile(r"(\*{2,}|\b(fuck\w*|f\w*\*+|shit\w*|bitch\w*|ass(hole)?s?|dumbass\w*|dick\w*|piss\w*|"
                    r"cunt\w*|bastard\w*|moron\w*|slut\w*|whore\w*)\b)", re.I)


# a clip titled like this is about the body, not a funny moment: one hit in the Twitch title and it is out
THIRST = re.compile(r"(\b|!)(goon(er|ers|ing)?|gyat\w*|thirst ?trap\w*|cleavage|bikini|lingerie|twerk\w*|"
                    r"feet ?pics?|onlyfans|boobs?|tits|titties|booty|thicc|sexy)\b", re.I)


def thirsty_title(title: str) -> str | None:
    """Reason to skip a clip whose title says it is sexual, even with clothes on, or None."""
    hit = THIRST.search(title or "")
    return f"sexual clip title ({hit.group(0).strip('!')})" if hit else None


def clip_problem(*texts: str) -> str | None:
    """Reason to never post this clip, or None."""
    text = " ".join(t for t in texts if t)
    slur = SLURS.search(text)
    if slur:
        return "slur in the clip"
    sexual = SEXUAL.findall(text)
    if len(sexual) >= 2:
        return f"sexual content ({len(sexual)} explicit words)"
    return None


MEDIA = re.compile(r"\b(trailer|music video|reacts? to (the |a )?(video|song|movie|trailer|tiktok)|watch(es|ing)? "
                   r"(the |a )?(video|movie|trailer|episode|show)|youtube video|tiktoks?|song|movie|episode)\b", re.I)


def watching_media(title: str) -> str | None:
    """Clips of a streamer watching a trailer, video, song or show are someone else's content."""
    if title and MEDIA.search(title):
        return "streamer is watching someone else's video (Content ID risk)"
    return None


def has_swear(text: str) -> bool:
    return bool(SWEARS.search(text or "") or SEXUAL.search(text or ""))
