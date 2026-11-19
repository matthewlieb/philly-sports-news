"""Weekly "By the Numbers" Short: one data story from the latest play-by-play, drawn as an animated Manim chart.

lib/nfldata.py computes the candidate angles and every number a chart shows. The model only picks the angle and writes
one narration line per template step (plus the hook and on-screen question); the lines are fact-checked against the
computed numbers before narration. shorts/manim_story.py draws the chart in time with the narration.
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from openai import OpenAI

from lib import nfldata, store
from lib.factcheck import check
from lib.teams import TEAMS
from shorts.voice import narrate

_PROMPT = """You write the narration for a ~30 second YouTube Short, "{name} By the Numbers": one data story, shown as an
animated chart, for {name} fans. Pick the most striking angle below: the one a fan would most want to argue about after
Week {week}. Prefer angles about the latest game. Recently used (avoid unless nothing else is interesting): {recent}.

Angles:
{angles}

Write exactly one narration line per step of the chosen angle, in order. Each line is what the narrator says while that
step's chart animation plays, 8 to 18 words, 65 to 85 words in total. Tell the story; don't read the chart. The chart
already shows every value, so say at most ONE number per line, rounded ("minus point two", not "minus point two one
eight"), and never list week-by-week values. These are team numbers: name a quarterback only for the weeks the facts say he
started ("with Hurts at quarterback in Weeks 3 to 5"), never "Hurts posted", and never pin a span on one quarterback
when the facts show several started in it. Plain spoken English a sharp fan would say; explain
EPA in a few words the first time ("expected points added, how much a play helps you score"). Write numbers as a
narrator says them ("minus point one nine", "fifteen point two percent", "thirty-first"). Use ONLY the facts listed for
that angle; never add opponents, players, records or stats from memory. The last step is one specific question for the
comments, ending with "Tell me in the comments."

Also write:
- hook: 1 or 2 short lines for the opening title card (max 14 characters each, ALL CAPS), e.g. ["IT'S NOT JUST", "THE QB"]
- question: the comment question as a 2 to 4 word on-screen line, ALL CAPS, ending in "?", e.g. "LINE OR QB?"
- title: under 70 characters, a concrete claim with a number, ends with #{name}
- caption: 1 to 2 sentences, no hashtags or links
- hashtags: 3 to 5

Return JSON: {{"angle": "id", "lines": ["..."], "hook": ["..."], "question": "...", "title": "...", "caption": "...", "hashtags": ["#..."]}}"""


def _recent_key(team: str) -> str:
    return store.key("numbers", team, "angles")


def write(team: str, season: int) -> tuple[dict, dict]:
    """(script, spec) for this week's story."""
    angles = nfldata.angles(season, team)
    if forced := os.environ.get("NUMBERS_ANGLE"):  # e.g. NUMBERS_ANGLE=sack_rate to preview one template
        angles = [a for a in angles if a["id"].startswith(forced)] or angles
    if not angles:
        raise ValueError("Not enough games for a numbers video yet")
    week = nfldata.team_weeks(season, team)[-1]
    recent = [a.split("_w")[0] for a in store.client().lrange(_recent_key(team), 0, 2)]
    listing = "\n\n".join(f"id: {a['id']} (chart: {a['template']})\nfacts:\n" + "\n".join(f"- {f}" for f in a["facts"])
                          + "\nsteps:\n" + "\n".join(f"{k + 1}. {s}" for k, s in enumerate(a["steps"])) for a in angles)
    name = TEAMS[team]["name"]
    messages = [{"role": "user", "content": _PROMPT.format(name=name, week=week, recent=", ".join(recent) or "none",
                                                           angles=listing)}]
    for _ in range(2):
        raw = OpenAI().chat.completions.create(model=os.environ.get("NUMBERS_MODEL", "gpt-5.4"),
                                               response_format={"type": "json_object"}, messages=messages)
        script = json.loads(raw.choices[0].message.content or "{}")
        angle = next((a for a in angles if a["id"] == script.get("angle")), None)
        if angle and len(script.get("lines") or []) == len(angle["steps"]):
            break
        messages += [{"role": "assistant", "content": raw.choices[0].message.content},
                     {"role": "user", "content": "Use one of the listed angle ids and exactly one line per step. Same JSON."}]
    else:
        raise ValueError(f"Numbers script didn't match an angle: {script}")
    evidence = "\n".join(angle["facts"])
    items = script["lines"] + [f"Video title: {script['title']}", "On-screen title: " + " ".join(script["hook"])]
    fixes = check(items, evidence)
    for i in range(len(script["lines"])):
        if fixes.get(i):
            script["lines"][i] = fixes[i]
    if fixes.get(len(script["lines"])):
        script["title"] = fixes[len(script["lines"])].removeprefix("Video title:").strip()
    if len(script["lines"]) + 1 in fixes:
        script["hook"] = [f"WEEK {week}", "BY THE NUMBERS"]
    script.update({"kind": "numbers", "angle_id": angle["id"], "week": week,
                   "beats": [{"say": s, "person": "", "card": None} for s in script["lines"]],
                   "hook_text": " ".join(script["hook"])})
    spec = {"template": angle["template"], "data": angle["data"], "hook": [h[:16] for h in script["hook"]][:2],
            "question": script["question"][:28], "tag": f"{name} BY THE NUMBERS · WEEK {week}".upper()}
    return script, spec


def render(spec: dict, script: dict, out: Path) -> Path:
    work = Path(tempfile.mkdtemp(prefix="numbers-"))
    voice, timeline = narrate(script["beats"], work)
    (work / "timeline.json").write_text(json.dumps(timeline))
    (work / "spec.json").write_text(json.dumps(spec))
    env = {**os.environ, "STORY_SPEC": str(work / "spec.json"), "STORY_TIMELINE": str(work / "timeline.json")}
    subprocess.run([sys.executable, "-m", "manim", "render", "-q", "h", "--fps", "30", "-r", "1080,1920", "--disable_caching",
                    "--media_dir", str(work / "media"), "--progress_bar", "none", str(Path(__file__).parent / "manim_story.py"),
                    "Story"], env=env, check=True)
    silent = next((work / "media").rglob("Story.mp4"))
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(silent), "-i", str(voice), "-map", "0:v", "-map", "1:a",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", str(out)], check=True)
    return out


def record(team: str, script: dict) -> None:
    r = store.client()
    r.lpush(_recent_key(team), script["angle_id"])
    r.ltrim(_recent_key(team), 0, 9)


if __name__ == "__main__":  # python -m shorts.numbers eagles 2026 out.mp4  (render only, no posting)
    from dotenv import load_dotenv
    load_dotenv()
    s, sp = write(sys.argv[1], int(sys.argv[2]))
    print(json.dumps({"script": s, "spec": sp}, indent=1))
    print("Rendered", render(sp, s, Path(sys.argv[3])))
