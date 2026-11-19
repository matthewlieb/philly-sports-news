"""NFL play-by-play numbers for the weekly "By the Numbers" Short, from nflverse (updated nightly in season).

angles() turns one team's season into candidate stories. Each angle names the chart template that shows it, carries
every number the chart draws (computed here, never written by a model), and lists the same numbers as plain-text facts
for the narration and its fact check. EPA (expected points added) comes from the nflfastR model in the data.
"""
from statistics import mean, pstdev

import polars as pl

TEAM_ABBR = {"eagles": "PHI"}
NICKNAMES = {"ARI": "Cardinals", "ATL": "Falcons", "BAL": "Ravens", "BUF": "Bills", "CAR": "Panthers", "CHI": "Bears",
             "CIN": "Bengals", "CLE": "Browns", "DAL": "Cowboys", "DEN": "Broncos", "DET": "Lions", "GB": "Packers",
             "HOU": "Texans", "IND": "Colts", "JAX": "Jaguars", "KC": "Chiefs", "LA": "Rams", "LAC": "Chargers",
             "LV": "Raiders", "MIA": "Dolphins", "MIN": "Vikings", "NE": "Patriots", "NO": "Saints", "NYG": "Giants",
             "NYJ": "Jets", "PHI": "Eagles", "PIT": "Steelers", "SEA": "Seahawks", "SF": "49ers", "TB": "Buccaneers",
             "TEN": "Titans", "WAS": "Commanders"}
_cache: dict[int, pl.DataFrame] = {}


def pbp(season: int) -> pl.DataFrame:
    if season not in _cache:
        import nflreadpy as nfl
        _cache[season] = nfl.load_pbp(season)
    return _cache[season]


def ordinal(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def _rank(df: pl.DataFrame, team: str, col: str, higher_is_better: bool = True) -> tuple[int, int]:
    """(rank, teams) of `team` by the per-team mean of `col`, 1 = best."""
    t = df.group_by("posteam").agg(pl.col(col).mean().alias("v")).sort("v", descending=higher_is_better)
    teams = t["posteam"].to_list()
    return teams.index(team) + 1, len(teams)


def _qb_by_week(df: pl.DataFrame, team: str) -> dict[int, str]:
    rows = (df.filter((pl.col("posteam") == team) & (pl.col("qb_dropback") == 1) & pl.col("passer_player_name").is_not_null())
            .group_by("week").agg(pl.col("passer_player_name").mode().first().alias("qb")).to_dicts())
    return {r["week"]: r["qb"].split(".")[-1] for r in rows}


def team_weeks(season: int, team_key: str) -> list[int]:
    team = TEAM_ABBR[team_key]
    df = pbp(season)
    return sorted(df.filter((pl.col("home_team") == team) | (pl.col("away_team") == team))["week"].unique().to_list())


def latest_game_date(season: int, team_key: str) -> str | None:
    """Date (YYYY-MM-DD) of the team's most recent game in the data, to confirm last night's game has landed."""
    team = TEAM_ABBR[team_key]
    games = pbp(season).filter((pl.col("home_team") == team) | (pl.col("away_team") == team))
    return games["game_date"].max() if games.height else None


def angles(season: int, team_key: str) -> list[dict]:
    team = TEAM_ABBR[team_key]
    df = pbp(season)
    plays = df.filter(pl.col("play_type").is_in(["pass", "run"]) & pl.col("epa").is_not_null())
    ours = plays.filter(pl.col("posteam") == team)
    weeks = sorted(ours["week"].unique().to_list())
    if len(weeks) < 4:
        return []
    last = weeks[-1]
    game = ours.filter(pl.col("week") == last)
    opponent = NICKNAMES.get(game["defteam"][0], game["defteam"][0])
    qbs = _qb_by_week(df, team)
    qb_fact = "Starting quarterback by week: " + ", ".join(f"Week {w} {qbs.get(w, '?')}" for w in weeks) + "."
    out = []

    # 1. Offense EPA per play by week, split where it changed most
    epa = {w: ours.filter(pl.col("week") == w)["epa"].mean() for w in weeks}
    split = max(range(1, len(weeks) - 1), key=lambda i: abs(mean(epa[w] for w in weeks[:i]) - mean(epa[w] for w in weeks[i:])))
    sw = weeks[split]
    before, after = plays.filter(pl.col("week") < sw), plays.filter(pl.col("week") >= sw)
    rb, n = _rank(before, team, "epa")
    ra, _ = _rank(after, team, "epa")
    if abs(rb - ra) >= 8:
        out.append({
            "id": f"epa_split_w{sw}", "template": "weekly_bars",
            "data": {"title": "EPA PER PLAY", "weeks": weeks, "values": [round(epa[w], 3) for w in weeks],
                     "groups": [qbs.get(w, "") for w in weeks], "split_index": split,
                     "callout": f"{ordinal(rb).upper()} IN THE NFL",
                     "rank": ordinal(ra).upper(), "rank_detail": f"OF {n} TEAMS SINCE WEEK {sw}".upper()},
            "facts": [f"Offense EPA (expected points added) per play by week: "
                      + ", ".join(f"Week {w} {epa[w]:+.3f} (QB {qbs.get(w, '?')})" for w in weeks),
                      f"Before Week {sw} the offense ranked {ordinal(rb)} of {n} in EPA per play; since Week {sw} it ranks {ordinal(ra)} of {n}.",
                      "Positive EPA helps a team score; negative hurts."],
            "steps": ["hook: the headline claim", f"weeks before {sw}: how good it was, and the {ordinal(rb)} rank",
                      f"weeks {sw} on: the turn (name who was playing)", "the rest of the season so far",
                      f"rank since Week {sw}: {ordinal(ra)} of {n}", "the comment question"],
            "turn_weeks": min(3, len(weeks) - split),
        })

    # 2. Per-week rates against the league average, latest game highlighted
    drop = df.filter(pl.col("qb_dropback") == 1)
    third = plays.filter(pl.col("down") == 3)
    rates = [  # key, chart title, plays, column, noun, rank card line (ranked highest first)
        ("sack_rate", "SACKS PER DROPBACK", "Sack rate per dropback", drop, "sack", "sacks", "MOST-SACKED OFFENSE IN THE NFL"),
        ("third_down", "3RD-DOWN CONVERSIONS", "Third-down conversion rate", third, "first_down", "third-down conversions",
         "IN 3RD-DOWN CONVERSION RATE"),
        ("success_rate", "SUCCESSFUL PLAYS", "Success rate (share of plays with positive EPA)", plays, "success",
         "successful plays", "IN SUCCESS RATE"),
    ]
    for key, title, label, src, col, noun, rank_line in rates:
        mine = src.filter(pl.col("posteam") == team)
        per = {w: mine.filter(pl.col("week") == w)[col].mean() * 100 for w in weeks}
        league = src[col].mean() * 100
        season = mine[col].mean() * 100
        g = mine.filter(pl.col("week") == last)
        count, attempts = int(g[col].sum()), g.height
        rank, n = _rank(src, team, col)
        spread = pstdev(per.values()) or 1
        out.append({
            "id": f"{key}_w{last}", "template": "weekly_line",
            "score": abs(per[last] - league) / spread,
            "data": {"title": title, "weeks": weeks, "values": [round(per[w], 1) for w in weeks], "league": round(league, 1),
                     "big": str(count), "big_detail": f"{noun} vs. {opponent}".upper(), "last_label": f"{per[last]:.1f}%",
                     "one_in": round(attempts / count) if key == "sack_rate" and count and attempts / count <= 12 else 0,
                     "rank": ordinal(rank).upper(), "rank_detail": rank_line if key == "sack_rate" else f"OF {n} {rank_line}",
                     "rank_sub": f"{season:.1f}% ON THE SEASON"},
            "facts": [f"{label} by week (%): " + ", ".join(f"Week {w} {per[w]:.1f}" for w in weeks),
                      f"League average this season: {league:.1f}%.",
                      f"Week {last} vs {opponent}: {count} {noun} on {attempts} plays ({per[last]:.1f}%)"
                      + (f", about 1 in {attempts / count:.1f}." if count else "."),
                      f"Season: {season:.1f}%, the {ordinal(rank)} highest of {n} teams.", qb_fact],
            "steps": [f"hook: the big number ({count} {noun} vs {opponent})", "what the chart shows, week by week",
                      f"the league average ({league:.1f}%)", f"Week {last}: {per[last]:.1f}%",
                      f"season: {ordinal(rank)} highest of {n}", "the comment question"],
        })

    # 3. Passing vs running, before and after the split
    def ep(frame, kind):
        return frame.filter((pl.col("posteam") == team) & (pl.col("play_type") == kind))["epa"].mean()
    pb, pa, rb_, ra_ = ep(before, "pass"), ep(after, "pass"), ep(before, "run"), ep(after, "run")
    prank, n = _rank(before.filter(pl.col("play_type") == "pass"), team, "epa")
    out.append({
        "id": f"pass_run_w{sw}", "template": "before_after",
        "data": {"title": "EPA PER PLAY", "labels": [f"WEEKS {weeks[0]}-{weeks[split - 1]}" if split > 1 else f"WEEK {weeks[0]}",
                                                     f"WEEKS {sw}-{last}"],
                 "a_name": "PASSING", "a": [round(pb, 3), round(pa, 3)], "b_name": "RUNNING", "b": [round(rb_, 3), round(ra_, 3)],
                 "swing": f"{abs(pa - pb):.2f}"},
        "facts": [f"Pass EPA per play: {pb:+.3f} before Week {sw} (ranked {ordinal(prank)} of {n} in passing EPA), {pa:+.3f} since.",
                  f"Run EPA per play: {rb_:+.3f} before Week {sw}, {ra_:+.3f} since.",
                  f"Change in pass EPA per play: {pa - pb:+.3f}.", qb_fact],
        "steps": ["hook: the headline claim", f"passing before Week {sw} ({pb:+.2f}, {ordinal(prank)})",
                  f"passing since Week {sw} ({pa:+.2f}) and the swing", "the run game in both periods", "the comment question"],
    })
    return out
