"""Turn today's brief (plus ESPN facts) into a ~30 second vertical-video script."""
import json
import os

from openai import OpenAI

import re

from lib.espn import facts_text, roster_names
from lib.factcheck import check
from lib.teams import TEAMS

_SYSTEM = """You write the daily {team} short-form video (YouTube Shorts / Instagram Reels) for a {name} fan account.

Retention rules (these decide whether the video gets shown to anyone):
- Beat 1 is the hook. It must land in under 2 seconds: start mid-thought with the single most surprising or high-stakes fact. No greetings, no "today", no channel name.
- Beat 2 is where viewers decide to stay (our data: half of them leave during it when it's a recap). It must pay off
  the hook with the most interesting NEW detail: the consequence, a quote, a surprising number, who replaces whom.
  Never spend beat 2 on the record, last week's result or the schedule; fans know those. Put them on a card in a
  later beat, or leave them out.
- Open a loop early that the video closes near the end ("and the bigger problem is next week") so they stay.
- 4 to 5 beats total, 70 to 85 spoken words overall (about 30 seconds). Every sentence earns its place; cut filler.
- Never repeat a sentence. The comment question appears only once, as the entire last beat.
- Each beat is one idea. Short punchy sentences a fan would say out loud.
- The last beat asks fans one specific question to answer in the comments, phrased so it flows back into the hook if the video loops.

Accuracy rules:
- Use ONLY facts from the brief and the ESPN facts below. Never add stats, quotes, opponents, dates or player details from memory.
- Rumors must be called rumors. Attribute big claims to the outlet ("per PhillyVoice").
- Freshness: lead with the newest development. Anything the brief calls earlier this week is context, not the hook.

On-screen cards: each beat may show one card that shows the same fact the beat is saying at that moment (never a fact from a different beat).
- "stat": a number or short value (label like "RECORD", value like "2-2", detail like "2nd in NFC East")
- "matchup": next or last game (label "NEXT UP" or "FINAL", value like "@ JAX", detail like "Sun 9:30 AM ET, London"); only on a beat that talks about that game
- "text": a 2 to 6 word headline (label like "TRADE", value like "JURGENS TO BALTIMORE")
- "none": no card (use for the hook and the closing question)
Card values must be short (max 20 characters) and must be facts stated in the material.

Each beat also names "person": the full name of the one player or coach that beat is about, exactly as written in the
material (their photo fills the screen), or "" when the beat isn't about one person. The hook should be about a person
whenever the story is.

On-screen hook (hook_text): 1 to 4 words, max 18 characters, shown huge over the photo for the first 2 seconds.
It states the stakes, not a summary: "HURTS TO IR", "MCKEE STARTS", "TRADE SAQUON?", "2-3 AND SLIPPING", "NEW REPORT".
A question mark only for a real open question or a rumor.

Concrete beats vague (our own numbers: "Joe Milton gets his first start" drew 978 views, "The Eagles keep shuffling the
roster" drew 73). The hook, hook_text and title must name a specific player or coach and a concrete event: signed,
released, traded, starts, ruled out, returns, a score, a number. Never lead with mood words like "keeps shuffling",
"reset", "pressure is rising", "under the microscope", "changes everything", "trade whispers", "slide keeps going".

Also write:
- title: under 70 characters. Lead with tension or stakes the way the best sports Shorts do ("Hurts to IR changes
  everything for the Eagles", "Is this Sirianni's last chance?", "Why the Eagles keep losing late"), never a flat
  status line like "Eagles at 2-3 with injury news". Start with "🚨" only for breaking news. Ends with the team
  hashtag. No claims the material doesn't support.
- caption: 1 to 2 sentences for the post description (no hashtags, no links).
- hashtags: 3 to 5 relevant hashtags.

Return JSON: {{"beats": [{{"say": "...", "person": "", "card": {{"kind": "stat|matchup|text|none", "label": "", "value": "", "detail": ""}}}}], "hook_text": "1-4 words", "title": "...", "caption": "...", "hashtags": ["#..."]}}"""


def _brief_block(brief: dict) -> str:
    body = "\n\n".join(f"{s['heading']}\n" + "\n".join(s["paragraphs"]) for s in brief["sections"])
    return f"Brief headline: {brief['headline']}\nSummary: {brief['summary']}\n\n{body}"


MAX_WORDS = 90


def _spoken_words(script: dict) -> int:
    return sum(len((b.get("say") or "").split()) for b in script.get("beats") or [])


def _clean(text: str) -> str:
    return " ".join(text.replace("—", ", ").replace("–", "-").replace(" ,", ",").split())


_POSTGAME = """

This is the POSTGAME video for the game that just ended. The hook is the result and why it went that way. Use ESPN's
final score and stat leaders exactly (a "FINAL" matchup card and stat cards for the standout performances), then one
beat on what it means going forward, then the comment question."""


_BREAKING = """

This is a BREAKING NEWS video, posted within the hour of the news. The material is the fresh reporting on one story.
The hook is the news itself, then why it matters for this week and the season, then the comment question. Attribute
the news to the outlet or reporter that broke it ("per ESPN's Adam Schefter") when the material says who. The title
starts with "🚨"."""


class NothingNew(Exception):
    """The morning material has nothing the recent videos didn't already cover."""


def write_script(team: str, brief: dict | None, snapshot: dict, postgame: bool = False, recent_hooks: list[str] = (),
                 breaking: str | None = None) -> dict:
    """Script from today's brief, or (breaking) from the reporting on one breaking story."""
    t = TEAMS[team]
    system = _SYSTEM.format(team=t["full_name"], name=t["name"]) + (_POSTGAME if postgame else "") + (_BREAKING if breaking else "")
    recent = ("\n\nRecent videos led with these. Don't reuse their angle, stat or player as the hook unless there is a"
              " new development about it:\n" + "\n".join(f"- {h}" for h in recent_hooks)) if recent_hooks else ""
    if not (postgame or breaking):
        recent += ("\n\nIf the material has no concrete development that the recent videos didn't already cover, return"
                   ' {"skip": true, "reason": "..."} instead of a script. A skipped day beats a vague video.')
    material = breaking or _brief_block(brief)
    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": f"{material}\n\n{facts_text(snapshot)}{recent}"},
    ]
    for _ in range(2):
        resp = OpenAI().chat.completions.create(
            model=os.environ.get("SHORTS_MODEL", "gpt-5.4-mini"),
            response_format={"type": "json_object"},
            messages=messages,
        )
        raw = resp.choices[0].message.content or "{}"
        script = json.loads(raw)
        if script.get("skip") and not (postgame or breaking):
            raise NothingNew(script.get("reason") or "no new development")
        words = _spoken_words(script)
        asks = (((script.get("beats") or [{}])[-1].get("say") or "").rstrip().endswith("?"))
        if words <= MAX_WORDS and asks:
            break
        fixes = ([f"That is {words} spoken words. Cut it to at most {MAX_WORDS - 10} by removing the weakest details."]
                 if words > MAX_WORDS else [])
        if not asks:  # the comment question drives comments and the loop; the model sometimes ends on a schedule line
            fixes.append("The last beat must be the one specific comment question for fans (ending in '?').")
        messages += [{"role": "assistant", "content": raw},
                     {"role": "user", "content": " ".join(fixes) + " Same JSON format."}]
    beats = []
    for b in script.get("beats") or []:
        say = _clean(b.get("say") or "")
        if say and not any(say in prev["say"] or prev["say"].endswith(say) for prev in beats):
            b["say"] = say
            beats.append(b)
    if len(beats) < 3:
        raise ValueError(f"Script has too few beats: {script}")
    for b in beats:
        card = b.get("card") or {}
        if card.get("kind") not in ("stat", "matchup", "text") or not card.get("value"):
            b["card"] = None
        else:
            b["card"] = {k: str(card.get(k) or "").strip()[:28] for k in ("kind", "label", "value", "detail")}
            b["card"]["detail"] = str(card.get("detail") or "").strip()[:48]
    evidence = f"{material}\n\n{facts_text(snapshot)}"
    roster = roster_names(team)
    for b in beats:
        # Only people the material actually names, so a photo can never be of someone the story isn't about.
        person = " ".join(str(b.get("person") or "").split())
        b["person"] = person if len(person.split()) >= 2 and person.lower() in evidence.lower() else ""
    script["beats"] = beats
    script["hook_text"] = _clean(script.get("hook_text") or beats[0]["say"]).rstrip(",")
    script = _fact_checked(script, evidence)
    # People the material names in full; a line may then refer to them by last name alone.
    roster = [n for n in roster if n.lower() in evidence.lower()]
    for b in script["beats"]:
        tagged = [b["person"]] if b["person"] and named_people(b["say"], [b["person"]]) else []
        b["person"] = (tagged or named_people(b["say"], roster) or [""])[0]
    script["hook_person"] = (named_people(script["hook_text"], roster) or [""])[0]
    return script


def named_people(text: str, roster: list[str]) -> list[str]:
    """Roster members a line mentions, by full name or by a last name only one of them has, in order of mention.
    Pass only the people the source material names in full, so "Brown" can't match the wrong Brown."""
    last_counts: dict[str, int] = {}
    for name in roster:
        last = name.split()[-1].lower()
        last_counts[last] = last_counts.get(last, 0) + 1
    hits = []
    for name in roster:
        last = name.split()[-1]
        full = re.search(re.escape(name), text, re.I)
        by_last = len(last) >= 4 and last_counts[last.lower()] == 1 and re.search(rf"\b{re.escape(last)}\b", text, re.I)
        if m := full or by_last:
            hits.append((m.start(), name))
    return [n for _, n in sorted(hits)]


def _fact_checked(script: dict, evidence: str) -> dict:
    """Fix spoken lines that aren't supported; drop unsupported cards; fall back on hook/title."""
    beats = script["beats"]
    cards = [(i, b["card"]) for i, b in enumerate(beats) if b.get("card")]
    items = ([b["say"] for b in beats]
             + [f"On-screen card: {c['label']} {c['value']} {c['detail']}".strip() for _, c in cards]
             + [f"On-screen title: {script['hook_text']}", f"Video title: {script.get('title', '')}"])
    fixes = check(items, evidence)
    for i, b in enumerate(beats):
        if i in fixes:
            b["say"] = _clean(fixes[i])
    for k, (i, _) in enumerate(cards, len(beats)):
        if k in fixes:
            beats[i]["card"] = None
    hook_k, title_k = len(beats) + len(cards), len(beats) + len(cards) + 1
    script["beats"] = [b for b in beats if b["say"]]
    if hook_k in fixes:
        script["hook_text"] = _clean(fixes[hook_k].removeprefix("On-screen title:")) or script["beats"][0]["say"]
    if title_k in fixes and fixes[title_k]:
        script["title"] = fixes[title_k].removeprefix("Video title:").strip()
    return script
