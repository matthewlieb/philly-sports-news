"""Make (and optionally publish) a team's short.

  python -m shorts.run --team eagles                       # render today's morning video only
  python -m shorts.run --team eagles --publish             # render and post
  python -m shorts.run --team eagles --auto --publish      # what the hourly schedule runs (see below)
  python -m shorts.run --team eagles --script s.json       # re-render an existing script (e.g. another voice)

--auto decides what is due each run (every 30 minutes):
  morning   once today's brief exists (written ~7am ET) and today's morning video hasn't gone out
  postgame  4.5 to 20 hours after kickoff of a finished game that hasn't had one: refreshes today's
            brief with the recaps, then makes a result-first video
  breaking  when neither is due: a major new development nobody has covered (see shorts/breaking.py)
  weekly    off unless SHORTS_WEEKLY is set: =picks for "call the score" (shorts/picks_video.py), =quiz for three
            verified trivia questions (shorts/quiz.py), Thursdays from noon ET
A morning video is skipped when the material has nothing the recent videos didn't cover.
  numbers   once per game, the morning after its play-by-play lands: an animated data story (shorts/numbers.py)
Instagram carousels only post with SHORTS_CAROUSELS set.
"""
import argparse
import json
import os
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

from lib import briefs, picks, store  # noqa: E402
from lib.espn import hours_since, team_snapshot  # noqa: E402
from lib.teams import TEAMS  # noqa: E402
from shorts.photos import beat_photos  # noqa: E402
from shorts.render import render  # noqa: E402
from shorts.script import NothingNew, write_script  # noqa: E402
from shorts.host import HOSTS  # noqa: E402
from shorts.voice import narrate  # noqa: E402

POSTGAME_WINDOW_HOURS = (4.5, 20)
MORNING_HOUR = 7  # a postgame brief refresh after a night game must not trigger the morning video at 1am


def _recent_hooks(team: str, limit: int = 6) -> list[str]:
    r = store.client()
    hooks = []
    for day in briefs.brief_dates(team, limit=4):
        for kind in ("postgame", "morning", "breaking"):
            if raw := r.get(store.key("shortscript", team, day, kind)):
                hooks.append(f"{day} {kind}: {json.loads(raw).get('hook_text', '')}")
    return hooks[:limit]


def _scheduled_host(day: str) -> str | None:
    """SHORTS_HOST names the on-screen host, or several ("pigeon,superfan") that take turns by day. With
    SHORTS_HOST_ALTERNATE set, a no-host day joins the rotation, so retention with and without each host can be
    compared on similar news."""
    names = [n.strip() for n in (os.environ.get("SHORTS_HOST") or "").split(",") if n.strip()]
    if not names:
        return None
    cycle = ([None] if os.environ.get("SHORTS_HOST_ALTERNATE") else []) + names
    return cycle[datetime.fromisoformat(day).toordinal() % len(cycle)]


SPOKEN_ASK = "Tell me in the comments, and get the free daily email at the link on screen."


def _spoken_ask(day: str, kind: str) -> bool:
    """Off by default: spoken-ask videos drew fewer views than silent ones (Nov 2-16) and no signups.
    SHORTS_SPOKEN_ASK=ab alternates by day again, =1 says it on every video."""
    setting = os.environ.get("SHORTS_SPOKEN_ASK", "0")
    if setting in ("0", "1"):
        return setting == "1"
    return (datetime.fromisoformat(day).toordinal() + (kind != "morning")) % 2 == 0


def make_short(team: str, day: str, out_dir: Path, kind: str = "morning", snapshot: dict | None = None,
               script_path: str | None = None, breaking: str | None = None, script: dict | None = None,
               host: str | None = None) -> tuple[Path, dict]:
    host = host or _scheduled_host(day)
    if script:
        pass
    elif script_path:
        script = json.loads(Path(script_path).read_text())
    elif breaking:
        script = write_script(team, None, snapshot if snapshot is not None else team_snapshot(team),
                              recent_hooks=_recent_hooks(team), breaking=breaking)
    else:
        brief = briefs.get_brief(team, day)
        if not brief:
            raise SystemExit(f"No {team} brief for {day}")
        script = write_script(team, brief, snapshot if snapshot is not None else team_snapshot(team),
                              postgame=kind == "postgame", recent_hooks=_recent_hooks(team))
    script["host"] = host or ""
    from lib import newsletter
    if kind != "quiz" and newsletter.enabled() and script.get("beats") and "cta" not in script:
        script["cta"] = "spoken" if _spoken_ask(day, kind) else "silent"
        if script["cta"] == "spoken":
            script["beats"][-1]["say"] = f"{script['beats'][-1]['say'].rstrip()} {SPOKEN_ASK}"
    print(json.dumps(script, indent=1))
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{team}-{day}-{kind}.json").write_text(json.dumps(script, indent=1))

    workdir = Path(tempfile.mkdtemp(prefix=f"short-{team}-"))
    try:
        voice, timeline = narrate(script["beats"], workdir, HOSTS.get(host))
        total = timeline[-1]["end"] + 0.6
        try:
            pictures, script["photo_credits"] = beat_photos(script, team, workdir)
        except Exception as e:
            print(f"Photos unavailable, using footage only: {e}")
            pictures, script["photo_credits"] = [], []
        label = {"postgame": "POSTGAME", "breaking": "BREAKING", "quiz": "TRIVIA", "picks": "PICK THE SCORE"}.get(kind, "DAILY")
        tag = f"{TEAMS[team]['name']} {label} · {datetime.fromisoformat(day):%b %-d}".upper()
        out = out_dir / f"{team}-{day}-{kind}{'-' + host if host else ''}.mp4"
        from shorts import scenes
        drawn = scenes.beat_scenes(script, team, pictures, workdir) if kind != "quiz" else {}
        if drawn:
            script["photo_credits"].append("Cartoon scenes: AI illustration by Philly Sport Daily")
        render(script, timeline, voice, total, team, tag, workdir, out, pictures, host=host, scenes=drawn)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)  # frames and audio run to hundreds of MB per video
    print(f"Rendered {out} ({total:.1f}s)")
    return out, script


def _due(team: str, day: str) -> tuple[str | None, dict]:
    """Which video, if any, the hourly run should make now."""
    r = store.client()
    snapshot = team_snapshot(team)
    game = snapshot.get("last_game")
    if game and game["completed"] and POSTGAME_WINDOW_HOURS[0] <= hours_since(game["kickoff_utc"]) <= POSTGAME_WINDOW_HOURS[1]:
        if not r.get(store.key("shorts", team, "postgame", game["id"])):
            return "postgame", snapshot
    if (datetime.now(briefs.EASTERN).hour >= MORNING_HOUR and briefs.get_brief(team, day)
            and not r.get(store.key("shorts", team, day))):
        return "morning", snapshot
    return None, snapshot


def _carousels(team: str, day: str, snapshot: dict, out_dir: Path) -> None:
    """Instagram carousels that are due: postgame recap (after the postgame video refreshed the brief)
    and the weekly "5 things" on Tuesdays from noon ET."""
    from shorts import carousel
    from shorts.publish import upload_instagram_carousel

    r = store.client()
    due = []
    game = snapshot.get("last_game")
    if (game and r.get(store.key("shorts", team, "postgame", game["id"]))
            and not r.get(store.key("carousel", team, "postgame", game["id"]))
            and (brief := briefs.get_brief(team, day))):
        due.append((store.key("carousel", team, "postgame", game["id"]), "postgame",
                    lambda: (carousel.postgame_slides(team, snapshot, brief), carousel.postgame_caption(team, snapshot, brief))))
    now = datetime.now(briefs.EASTERN)
    week = now.strftime("%G-W%V")
    if now.weekday() == 1 and now.hour >= 12 and not r.get(store.key("carousel", team, "weekly", week)):
        due.append((store.key("carousel", team, "weekly", week), "weekly", lambda: carousel.weekly_slides(team, day)))
    for key, kind, build in due:
        made = build()
        if not made:
            print(f"Not enough material for the {kind} carousel.")
            continue
        slides, caption = made
        paths = carousel.save(slides, out_dir, f"{team}-{day}-{kind}")
        try:
            result = upload_instagram_carousel(paths, caption)
        except Exception as e:
            print(f"{kind} carousel failed: {e}")
            continue
        print(f"Posted {kind} carousel: {result.get('url')}")
        r.set(key, json.dumps(result))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--team", default="eagles", choices=list(TEAMS))
    p.add_argument("--date", default=None, help="brief date (default: today in Philadelphia)")
    p.add_argument("--kind", default="morning", choices=["morning", "postgame"])
    p.add_argument("--auto", action="store_true", help="decide what is due (used by the hourly schedule)")
    p.add_argument("--publish", action="store_true")
    p.add_argument("--out", default=".")
    p.add_argument("--script", default=None, help="reuse a script JSON instead of writing a new one")
    p.add_argument("--host", default=None, choices=list(HOSTS), help="put an animated host under the photo "
                   "(default: SHORTS_HOST)")
    args = p.parse_args()
    if args.host:
        os.environ["SHORTS_HOST"] = args.host
    day = args.date or briefs.local_today()
    team, kind, snapshot = args.team, args.kind, None

    if args.publish and not (os.environ.get("YOUTUBE_REFRESH_TOKEN") or os.environ.get("IG_USER_ID")):
        print("No YouTube or Instagram account connected yet. Skipping.")
        return
    if args.auto:
        kind, snapshot = _due(team, day)
        social_ready = args.publish and os.environ.get("IG_USER_ID") and os.environ.get("SHORTS_PRIVACY") == "public"
        if kind:
            _video(args, team, day, kind, snapshot)
        else:
            print("No scheduled video due now.")
        if social_ready:
            if os.environ.get("SHORTS_CAROUSELS"):  # off: feed posts reach only followers (0-4 views each so far)
                _carousels(team, day, snapshot, Path(args.out))
            if not kind:
                _breaking(args, team, day, snapshot)
            if not kind:
                _weekly(args, team, day)
            if not kind:
                _numbers(args, team, snapshot)
        return
    if kind == "postgame":
        snapshot = team_snapshot(team)
    _video(args, team, day, kind, snapshot)


QUIZ_WEEKDAY, QUIZ_HOUR = 3, 12  # Thursdays from noon ET
PICKS_MIN_LEAD_HOURS = 24  # leave fans a day to enter before kickoff


def _numbers(args, team: str, snapshot: dict) -> None:
    """The weekly "By the Numbers" chart video (shorts/numbers.py), once per game, from the morning after the game's
    play-by-play lands in nflverse (it updates nightly) until four days after kickoff. SHORTS_NUMBERS=0 turns it off."""
    from lib import nfldata
    from shorts import numbers

    game = (snapshot or {}).get("last_game")
    if (os.environ.get("SHORTS_NUMBERS", "1") == "0" or team not in nfldata.TEAM_ABBR or not game or not game["completed"]
            or not 10 <= hours_since(game["kickoff_utc"]) <= 96):
        return
    now = datetime.now(briefs.EASTERN)
    if now.date() <= datetime.fromisoformat(game["kickoff_utc"]).astimezone(briefs.EASTERN).date() or not 9 <= now.hour < 21:
        return  # the morning after at the earliest, never late at night (a game-night 11pm post drew 37 views)
    posted_key = store.key("shorts", team, "numbers", game["id"])
    if store.client().get(posted_key):
        return
    kickoff = datetime.fromisoformat(game["kickoff_utc"]).astimezone(briefs.EASTERN)
    season = kickoff.year if kickoff.month >= 3 else kickoff.year - 1
    try:
        if nfldata.latest_game_date(season, team) != kickoff.strftime("%Y-%m-%d"):
            print("Numbers video: last game's play-by-play isn't in nflverse yet.")
            return
        script, spec = numbers.write(team, season)
        video = numbers.render(spec, script, Path(args.out) / f"{team}-numbers-{game['id']}.mp4")
    except Exception as e:
        print(f"Numbers video failed: {e}")
        return
    print(json.dumps({k: script[k] for k in ("angle_id", "lines", "title")}, indent=1))
    if not args.publish:
        return
    from shorts.publish import publish_all
    results = publish_all(video, script, team, kickoff.strftime("%Y-%m-%d"))
    print(json.dumps(results, indent=1))
    if any(r.get("id") for r in results.values()):
        store.client().set(posted_key, json.dumps(results), ex=30 * 86400)
        numbers.record(team, script)


def _weekly(args, team: str, day: str) -> None:
    """The Thursday video, off by default (pick-the-score drew 2 and 27 views, trivia 86 to 129).
    SHORTS_WEEKLY=quiz or =picks turns one back on."""
    weekly = os.environ.get("SHORTS_WEEKLY", "")
    if weekly == "quiz":
        _quiz(args, team, day)
    elif weekly == "picks" and team == picks.TEAM:
        _picks(args, team, day)


def _picks(args, team: str, day: str, force: bool = False) -> None:
    from shorts import picks_video

    now = datetime.now(briefs.EASTERN)
    if not force and (now.weekday() != QUIZ_WEEKDAY or now.hour < QUIZ_HOUR):
        return
    game = picks.next_game()
    if not game or -hours_since(game["kickoff_utc"]) < PICKS_MIN_LEAD_HOURS:
        return
    posted_key = store.key("shorts", team, "picks", game["id"])
    if not force and store.client().get(posted_key):
        return
    video, script = make_short(team, day, Path(args.out), "picks", script=picks_video.build_script(team, game))
    if not args.publish:
        return
    from shorts.publish import publish_all
    results = publish_all(video, script, team, day)
    print(json.dumps(results, indent=1))
    if any(r.get("id") for r in results.values()):
        store.client().set(posted_key, json.dumps(results), ex=30 * 86400)


def _quiz(args, team: str, day: str, force: bool = False) -> None:
    from shorts import quiz

    now = datetime.now(briefs.EASTERN)
    week = now.strftime("%G-W%V")
    posted_key = store.key("shorts", team, "quiz", week)
    if not force and (now.weekday() != QUIZ_WEEKDAY or now.hour < QUIZ_HOUR or store.client().get(posted_key)):
        return
    questions = quiz.pick_questions(team, week)
    if len(questions) < 3:
        print(f"Only {len(questions)} verified trivia questions; skipping this week's quiz.")
        return
    video, script = make_short(team, day, Path(args.out), "quiz", script=quiz.build_script(team, questions))
    if not args.publish:
        return
    from shorts.publish import publish_all
    results = publish_all(video, script, team, day)
    print(json.dumps(results, indent=1))
    if any(r.get("id") for r in results.values()):
        store.client().set(posted_key, json.dumps(results))
        quiz.record(team, script)


def _breaking(args, team: str, day: str, snapshot: dict) -> None:
    from shorts import breaking

    try:
        story = breaking.find_story(team, day)
    except Exception as e:
        print(f"Breaking check failed: {e}")
        return
    if not story:
        return
    posted_key = store.key("shorts", team, "breaking", story["slug"])
    video, script = make_short(team, day, Path(args.out), "breaking", snapshot, breaking=story["material"])
    store.client().set(store.key("shortscript", team, day, "breaking"), json.dumps(script), ex=30 * 86400)
    from shorts.publish import publish_all
    results = publish_all(video, script, team, day)
    print(json.dumps(results, indent=1))
    if any(r.get("id") for r in results.values()):
        store.client().set(posted_key, json.dumps(results))
        breaking.record(team, day, story)


def _video(args, team: str, day: str, kind: str, snapshot: dict | None) -> None:
    print(f"Making the {kind} video for {team}, {day}")
    if kind == "postgame" and not args.script:
        brief = briefs.generate_brief(team, day, postgame=True)
        if brief:
            briefs.save_brief(brief)

    posted_key = (store.key("shorts", team, "postgame", snapshot["last_game"]["id"]) if kind == "postgame" and snapshot
                  else store.key("shorts", team, day))
    if args.publish and store.client().get(posted_key):
        print(f"Already published the {kind} video for {team} {day}.")
        return

    try:
        video, script = make_short(team, day, Path(args.out), kind, snapshot, args.script)
    except NothingNew as e:
        print(f"Skipping the {kind} video: {e}")
        if args.publish:  # so the half-hourly runs don't ask again all day
            store.client().set(posted_key, json.dumps({"skipped": str(e)}))
        return
    store.client().set(store.key("shortscript", team, day, kind), json.dumps(script), ex=30 * 86400)
    if not args.publish:
        return

    from shorts.publish import publish_all
    results = publish_all(video, script, team, day)
    print(json.dumps(results, indent=1))
    if not any(r.get("id") for r in results.values()):
        sys.exit(1)
    store.client().set(posted_key, json.dumps(results))


if __name__ == "__main__":
    main()
