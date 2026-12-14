#!/usr/bin/env python3
"""Turn data/raw/*.json into site/stats.json for the dashboard.

Standard library only. Everything is recomputed from the raw files every run.

House rules
-----------
* Lower is better everywhere: seconds for crosswords, guesses for Wordle
  (a failed Wordle scores 7, shown as "X").
* A daily win needs at least two people to have played. Solo days don't
  count toward wins, win % or win streaks.
* "combined" = Mini + Midi seconds, only for someone who solved both that day.
* Saturday Minis are a bigger grid, so they are also their own category
  ("satmini"). Personal bests, averages, trends and records for "mini" mean
  Sunday-Friday. Daily wins, head-to-heads, Elo and streaks for "mini" use
  every Mini (everyone plays the same puzzle); "satmini" has its own
  Saturday-only versions of those too.
* Head-to-head has two records:
    strict - solving beats not solving; days neither played are skipped.
    both   - only days both of you solved.
  Strict only counts days after both players first appear in the data.
* Weeks start on Monday (Eastern time).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import statistics
from collections import defaultdict
from itertools import combinations
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
TZ = ZoneInfo("America/New_York")

GAMES = ("mini", "midi", "combined", "wordle")
CATEGORIES = ("mini", "satmini", "midi", "combined", "wordle")
WORDLE_FAIL = 7
ELO_START = 1500.0
ELO_K = 24.0
ROLLING_N = 7
TOP_N = 10


# --------------------------------------------------------------------------- loading

def load_days(raw_dir: Path) -> tuple[dict, dict, str | None]:
    """Returns (days, players, me_id).

    days[date_str][game][pid] = score dict
    players[pid] = {"name", "avatar"}
    """
    days: dict[str, dict] = {}
    players: dict[str, dict] = {}
    me_id = None
    for path in sorted(raw_dir.glob("*.json")):
        record = json.loads(path.read_text())
        date = record["printDate"]
        user = record["response"]["data"]["user"]
        me_id = user["regiId"]
        people = [user] + [e["node"] for e in (user.get("friends") or {}).get("edges") or []]
        day = {g: {} for g in GAMES}
        for person in people:
            pid = person["regiId"]
            profile = person.get("profile") or {}
            avatar = (((person.get("setting") or {}).get("games") or {}).get("avatar") or {}).get("value")
            name = profile.get("gamesUsername") or profile.get("username") or f"Player {pid[-4:]}"
            players[pid] = {"name": name, "avatar": avatar}
            scores = person.get("gameScores") or {}
            mini = scores.get("crosswordMini") or {}
            midi = scores.get("crosswordMidi") or {}
            wordle = scores.get("wordle") or {}
            if mini.get("solveTimeSeconds"):
                day["mini"][pid] = {"t": mini["solveTimeSeconds"], "gold": bool(mini.get("isGoldStar"))}
            if midi.get("solveTimeSeconds"):
                day["midi"][pid] = {"t": midi["solveTimeSeconds"], "gold": bool(midi.get("isGoldStar"))}
            if pid in day["mini"] and pid in day["midi"]:
                day["combined"][pid] = {
                    "t": day["mini"][pid]["t"] + day["midi"][pid]["t"],
                    "gold": day["mini"][pid]["gold"] and day["midi"][pid]["gold"],
                }
            if wordle.get("numGuesses"):
                day["wordle"][pid] = {"g": wordle["numGuesses"], "win": bool(wordle.get("win"))}
        # Saturday Minis also get their own scope, so wins and head-to-heads can
        # be shown for Saturdays alone.
        day["satmini"] = dict(day["mini"]) if is_saturday(date) else {}
        days[date] = day
    return days, players, me_id


def value(game: str, score: dict) -> int:
    if game == "wordle":
        return score["g"] if score["win"] else WORDLE_FAIL
    return score["t"]


def is_saturday(date: str) -> bool:
    return dt.date.fromisoformat(date).weekday() == 5


def category_of(game: str, date: str) -> str:
    if game == "mini" and is_saturday(date):
        return "satmini"
    return game


def game_for(category: str) -> str:
    return "mini" if category == "satmini" else category


def in_category(category: str, date: str) -> bool:
    if category == "mini":
        return not is_saturday(date)
    if category == "satmini":
        return is_saturday(date)
    return True


def counts_as_solved(game: str, score: dict | None) -> bool:
    if score is None:
        return False
    return score["win"] if game == "wordle" else True


def all_dates(first: str, last: str) -> list[str]:
    start, end = dt.date.fromisoformat(first), dt.date.fromisoformat(last)
    return [(start + dt.timedelta(days=i)).isoformat() for i in range((end - start).days + 1)]


# --------------------------------------------------------------------------- stats

def winners(game: str, scores: dict) -> list[str]:
    """Best score of the day. A win needs an opponent: if only one person
    played, nobody wins that day."""
    if len(scores) < 2:
        return []
    eligible = {pid: s for pid, s in scores.items() if counts_as_solved(game, s)}
    if not eligible:
        return []
    best = min(value(game, s) for s in eligible.values())
    return sorted(pid for pid, s in eligible.items() if value(game, s) == best)


def game_start_dates(days: dict) -> dict:
    """First date each game shows up for anyone (e.g. when the Midi launched)."""
    starts = {}
    for game in CATEGORIES:
        dated = [d for d in sorted(days) if days[d][game]]
        starts[game] = dated[0] if dated else None
    return starts


def player_first_dates(days: dict) -> dict:
    first = {}
    for date in sorted(days):
        for game in GAMES:
            for pid in days[date][game]:
                first.setdefault(pid, date)
    return first


def head_to_head(days, pids, first_seen):
    out = {}
    dates = sorted(days)
    for a, b in combinations(sorted(pids), 2):
        since = max(first_seen.get(a, "9999"), first_seen.get(b, "9999"))
        pair = {}
        for game in CATEGORIES:
            strict = {"w": 0, "l": 0, "t": 0}
            both = {"w": 0, "l": 0, "t": 0}
            margins = []
            log = []  # from a's perspective
            for date in dates:
                if date < since:
                    continue
                scores = days[date][game]
                sa, sb = scores.get(a), scores.get(b)
                if sa is None and sb is None:
                    continue
                if sa is not None and sb is not None:
                    va, vb = value(game, sa), value(game, sb)
                    outcome = "W" if va < vb else "L" if va > vb else "T"
                    both[outcome.lower()] += 1
                    margins.append(vb - va)
                else:
                    outcome = "W" if sa is not None else "L"
                strict[outcome.lower()] += 1
                log.append({"date": date, "o": outcome, "both": sa is not None and sb is not None})
            streak_who, streak_n = None, 0
            for entry in reversed(log):
                if entry["o"] == "T":
                    break
                who = a if entry["o"] == "W" else b
                if streak_who is None:
                    streak_who = who
                if who != streak_who:
                    break
                streak_n += 1
            pair[game] = {
                "strict": strict,
                "both": both,
                "avgMargin": round(statistics.mean(margins), 1) if margins else None,
                "recent": [[e["date"], e["o"], e["both"]] for e in log[-10:]],
                "streak": {"who": streak_who, "n": streak_n} if streak_n else None,
            }
        out[f"{a}|{b}"] = pair
    return out


def window_bounds(ref: dt.date):
    week_start = ref - dt.timedelta(days=ref.weekday())
    week_end = week_start + dt.timedelta(days=6)
    month_start = ref.replace(day=1)
    next_month = (month_start + dt.timedelta(days=32)).replace(day=1)
    month_end = next_month - dt.timedelta(days=1)
    return {
        "week": (week_start.isoformat(), week_end.isoformat()),
        "month": (month_start.isoformat(), month_end.isoformat()),
    }


def personal_bests(days, pids, windows):
    out = {}
    for category in CATEGORIES:
        game = game_for(category)
        per_player = {}
        for pid in pids:
            best_all = None
            history = []
            best_week = best_month = None
            for date in sorted(days):
                if not in_category(category, date):
                    continue
                score = days[date][game].get(pid)
                if not counts_as_solved(game, score):
                    continue
                v = value(game, score)
                entry = {"v": v, "date": date}
                if best_all is None or v < best_all["v"]:
                    best_all = entry
                    history.append([date, v])
                lo, hi = windows["week"]
                if lo <= date <= hi and (best_week is None or v < best_week["v"]):
                    best_week = entry
                lo, hi = windows["month"]
                if lo <= date <= hi and (best_month is None or v < best_month["v"]):
                    best_month = entry
            per_player[pid] = {"all": best_all, "week": best_week, "month": best_month, "history": history}
        out[category] = per_player
    return out


def averages(days, pids, ref: dt.date):
    out = {}
    cutoff30 = (ref - dt.timedelta(days=29)).isoformat()
    for category in CATEGORIES:
        game = game_for(category)
        per_player = {}
        for pid in pids:
            vals, recent, golds = [], [], 0
            played = 0
            for date in sorted(days):
                if not in_category(category, date):
                    continue
                score = days[date][game].get(pid)
                if score is None:
                    continue
                played += 1
                if not counts_as_solved(game, score):
                    continue
                v = value(game, score)
                vals.append(v)
                if date >= cutoff30:
                    recent.append(v)
                if score.get("gold"):
                    golds += 1
            per_player[pid] = {
                "count": len(vals),
                "played": played,
                "mean": round(statistics.mean(vals), 1) if vals else None,
                "median": statistics.median(vals) if vals else None,
                "last30": round(statistics.mean(recent), 1) if recent else None,
                "goldRate": round(golds / len(vals), 3) if vals and game != "wordle" else None,
                "winRate": round(len(vals) / played, 3) if played and game == "wordle" else None,
            }
        out[category] = per_player
    return out


def weekday_means(days, pids):
    out = {}
    for game in ("mini", "midi", "combined", "wordle"):
        per_player = {}
        for pid in pids:
            buckets = defaultdict(list)
            for date, day in days.items():
                score = day[game].get(pid)
                if counts_as_solved(game, score):
                    buckets[dt.date.fromisoformat(date).weekday()].append(value(game, score))
            per_player[pid] = [round(statistics.mean(buckets[i]), 1) if buckets[i] else None for i in range(7)]
        out[game] = per_player
    return out


def wordle_distribution(days, pids):
    out = {}
    for pid in pids:
        dist = {str(i): 0 for i in range(1, 7)}
        dist["X"] = 0
        for day in days.values():
            score = day["wordle"].get(pid)
            if score is None:
                continue
            dist[str(score["g"]) if score["win"] else "X"] += 1
        out[pid] = dist
    return out


def streaks(days, pids, starts, last_date):
    """Solve, gold-star and win streaks, walking every calendar day."""
    out = {}
    for game in CATEGORIES:
        if not starts[game]:
            continue
        dates = [d for d in all_dates(starts[game], last_date) if game != "satmini" or is_saturday(d)]
        per_player = {}
        for pid in pids:
            runs = {"solve": [], "gold": [], "win": []}
            cur = {"solve": 0, "gold": 0, "win": 0}
            best = {"solve": 0, "gold": 0, "win": 0}
            for date in dates:
                day = days.get(date)
                scores = day[game] if day else {}
                score = scores.get(pid)
                solved = counts_as_solved(game, score)
                flags = {
                    "solve": solved,
                    "gold": solved and bool(score.get("gold")) if game != "wordle" else None,
                    # Nobody played, or this player played alone: no contest,
                    # so the day doesn't count either way.
                    "win": None if not scores or (len(scores) < 2 and score is not None)
                    else pid in winners(game, scores),
                }
                for kind, ok in flags.items():
                    if ok is None:
                        # No one played this game that day (or Wordle has no gold
                        # stars): the day doesn't count either way.
                        continue
                    runs[kind].append((ok, score is None))
                    cur[kind] = cur[kind] + 1 if ok else 0
                    best[kind] = max(best[kind], cur[kind])
            result = {}
            for kind in runs:
                if game == "wordle" and kind == "gold":
                    continue
                seq = runs[kind]
                # The newest day may not be finished yet (tomorrow's puzzle drops
                # the evening before), so not having played it yet doesn't reset
                # a streak. Playing it and losing does.
                if seq and seq[-1][1]:
                    seq = seq[:-1]
                n = 0
                for ok, _ in reversed(seq):
                    if not ok:
                        break
                    n += 1
                result[kind] = {"cur": n, "best": best[kind]}
            per_player[pid] = result
        out[game] = per_player
    return out


def leaderboard(days, pids, windows):
    out = {}
    for game in CATEGORIES:
        per_player = {pid: {"wins": {"all": 0, "week": 0, "month": 0}, "played": 0, "outright": 0} for pid in pids}
        for date, day in days.items():
            scores = day[game]
            if len(scores) < 2:
                continue  # no opponent, no contest
            for pid in scores:
                if pid in per_player:
                    per_player[pid]["played"] += 1
            w = winners(game, scores)
            for pid in w:
                if pid not in per_player:
                    continue
                per_player[pid]["wins"]["all"] += 1
                if len(w) == 1:
                    per_player[pid]["outright"] += 1
                for span in ("week", "month"):
                    lo, hi = windows[span]
                    if lo <= date <= hi:
                        per_player[pid]["wins"][span] += 1
        for stats in per_player.values():
            stats["winPct"] = round(stats["wins"]["all"] / stats["played"], 3) if stats["played"] else None
        out[game] = per_player
    return out


def elo(days, pids):
    out = {}
    for game in CATEGORIES:
        rating = {pid: ELO_START for pid in pids}
        history = {pid: [] for pid in pids}
        for date in sorted(days):
            scores = {pid: s for pid, s in days[date][game].items() if pid in rating}
            if len(scores) < 2:
                continue
            delta = defaultdict(float)
            k = ELO_K / (len(scores) - 1)
            for a, b in combinations(scores, 2):
                va, vb = value(game, scores[a]), value(game, scores[b])
                actual = 1.0 if va < vb else 0.0 if va > vb else 0.5
                expected = 1 / (1 + 10 ** ((rating[b] - rating[a]) / 400))
                delta[a] += k * (actual - expected)
                delta[b] -= k * (actual - expected)
            for pid, d in delta.items():
                rating[pid] += d
                history[pid].append([date, round(rating[pid])])
        out[game] = {
            "current": {pid: round(r) for pid, r in rating.items() if history[pid]},
            "history": {pid: h for pid, h in history.items() if h},
        }
    return out


def rolling(days, pids):
    out = {}
    for category in CATEGORIES:
        game = game_for(category)
        per_player = {}
        for pid in pids:
            window, series = [], []
            for date in sorted(days):
                if not in_category(category, date):
                    continue
                score = days[date][game].get(pid)
                if not counts_as_solved(game, score):
                    continue
                window.append(value(game, score))
                window = window[-ROLLING_N:]
                series.append([date, round(statistics.mean(window), 1)])
            per_player[pid] = series
        out[category] = per_player
    return out


def records(days, pids):
    fastest = {}
    for category in CATEGORIES:
        game = game_for(category)
        rows = []
        for date, day in days.items():
            if not in_category(category, date):
                continue
            for pid, score in day[game].items():
                if pid in pids and counts_as_solved(game, score):
                    rows.append({"pid": pid, "v": value(game, score), "date": date})
        rows.sort(key=lambda r: (r["v"], r["date"]))
        fastest[category] = rows[:TOP_N]

    # Biggest wins and closest finishes, per pair of players so the dashboard
    # can follow the head-to-head picks.
    pairs = {}
    for game in CATEGORIES:
        by_pair = defaultdict(list)
        for date, day in days.items():
            if not in_category(game, date):
                continue
            solved = {p: s for p, s in day[game].items() if p in pids and counts_as_solved(game, s)}
            for a, b in combinations(sorted(solved), 2):
                va, vb = value(game, solved[a]), value(game, solved[b])
                if va == vb:
                    row = {"date": date, "winner": None, "loser": None, "players": [a, b], "margin": 0, "v": va}
                else:
                    w, l = (a, b) if va < vb else (b, a)
                    row = {"date": date, "winner": w, "loser": l, "margin": abs(va - vb),
                           "wv": min(va, vb), "lv": max(va, vb)}
                by_pair[f"{a}|{b}"].append(row)
        for key, rows in by_pair.items():
            pairs.setdefault(key, {})[game] = {
                "blowouts": sorted([r for r in rows if r["margin"] > 0], key=lambda r: (-r["margin"], r["date"]))[:5],
                "closest": sorted(rows, key=lambda r: (r["margin"], -int(r["date"].replace("-", ""))))[:5],
            }
    return {"fastest": fastest, "pairs": pairs}


def day_rows(days):
    rows = []
    for date in sorted(days, reverse=True):
        day = days[date]
        rows.append({
            "date": date,
            **{game: day[game] for game in GAMES},
            "winners": {game: winners(game, day[game]) for game in GAMES},
        })
    return rows


def build(raw_dir: Path, ref: dt.date | None = None) -> dict:
    days, players, me_id = load_days(raw_dir)
    if not days:
        return {"generatedAt": now_iso(), "empty": True, "players": [], "days": []}
    first_date, last_date = min(days), max(days)
    ref = ref or dt.datetime.now(TZ).date()
    windows = window_bounds(ref)
    first_seen = player_first_dates(days)
    last_seen = {}
    for date in sorted(days):
        for game in GAMES:
            for pid in days[date][game]:
                last_seen[pid] = date
    pids = sorted(first_seen, key=lambda p: (p != me_id, players[p]["name"].lower()))
    starts = game_start_dates(days)

    return {
        "generatedAt": now_iso(),
        "referenceDate": ref.isoformat(),
        "windows": windows,
        "firstDate": first_date,
        "latestDate": last_date,
        "meId": me_id,
        "players": [
            {"id": pid, "name": players[pid]["name"], "avatar": players[pid]["avatar"],
             "firstDate": first_seen[pid], "lastDate": last_seen[pid]}
            for pid in pids
        ],
        "gameStarts": starts,
        "days": day_rows(days),
        "h2h": head_to_head(days, pids, first_seen),
        "leaderboard": leaderboard(days, pids, windows),
        "pbs": personal_bests(days, pids, windows),
        "averages": averages(days, pids, ref),
        "weekday": weekday_means(days, pids),
        "wordleDist": wordle_distribution(days, pids),
        "streaks": streaks(days, pids, starts, last_date),
        "elo": elo(days, pids),
        "rolling": rolling(days, pids),
        "records": records(days, set(pids)),
    }


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Build site/stats.json from data/raw.")
    parser.add_argument("--raw", default=str(ROOT / "data" / "raw"))
    parser.add_argument("--out", default=str(ROOT / "site" / "stats.json"))
    parser.add_argument("--ref", help="reference date (YYYY-MM-DD) for this week/month; defaults to today ET")
    args = parser.parse_args(argv)
    ref = dt.date.fromisoformat(args.ref) if args.ref else None
    stats = build(Path(args.raw), ref)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(stats, separators=(",", ":"), ensure_ascii=False))
    print(f"Wrote {out} ({out.stat().st_size // 1024} KB, {len(stats.get('days', []))} days, "
          f"{len(stats.get('players', []))} players)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
