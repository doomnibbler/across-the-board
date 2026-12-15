#!/usr/bin/env python3
"""Fetch NYT Games friends-leaderboard data, one file per puzzle date.

Uses only the Python standard library. Needs the NYT-S cookie value in the
NYT_S environment variable.

  python scraper/fetch.py quick                 # today and tomorrow (ET), the frequent scheduled run
  python scraper/fetch.py daily                 # the last few days too, a couple of times a day
  python scraper/fetch.py backfill              # walk backward until history runs out
  python scraper/fetch.py range 2026-01-01 2026-01-31 [--refresh]

Files land in data/raw/YYYY-MM-DD.json. A file is only rewritten when NYT's
response actually changed, so re-running is cheap and keeps git diffs clean.
"""

from __future__ import annotations

import argparse
import datetime as dt
import gzip
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "raw"
CONFIG = json.loads((Path(__file__).parent / "config.json").read_text())

GAMES = ("crosswordMini", "crosswordMidi", "wordle")


class FetchError(RuntimeError):
    pass


def cookie() -> str:
    value = os.environ.get("NYT_S", "").strip()
    if not value:
        raise FetchError("NYT_S is not set. Add your NYT-S cookie as a repository secret named NYT_S.")
    if value.startswith("NYT-S="):
        value = value[len("NYT-S="):]
    return value


def fetch_day(day: dt.date, nyt_s: str) -> dict:
    params = {
        "operationName": CONFIG["operationName"],
        "variables": json.dumps({"printDate": day.isoformat()}, separators=(",", ":")),
        "extensions": json.dumps(
            {"persistedQuery": {"sha256Hash": CONFIG["persistedQueryHash"], "version": 1}},
            separators=(",", ":"),
        ),
    }
    url = CONFIG["endpoint"] + "?" + urllib.parse.urlencode(params)
    headers = dict(CONFIG["headers"])
    headers["Cookie"] = f"NYT-S={nyt_s}"
    headers["Accept-Encoding"] = "gzip"
    req = urllib.request.Request(url, headers=headers)

    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                body = resp.read()
                if resp.headers.get("Content-Encoding") == "gzip":
                    body = gzip.decompress(body)
            break
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                raise FetchError(
                    f"NYT answered HTTP {e.code} for {day}. The NYT-S cookie has most likely "
                    "expired or been signed out. Grab a fresh one and update the NYT_S secret "
                    "(see README, 'Refreshing the cookie')."
                ) from None
            if e.code in (429, 500, 502, 503, 504) and attempt < 3:
                time.sleep(5 * (attempt + 1))
                continue
            raise FetchError(f"NYT answered HTTP {e.code} for {day}.") from None
        except urllib.error.URLError as e:
            if attempt < 3:
                time.sleep(5 * (attempt + 1))
                continue
            raise FetchError(f"Network error fetching {day}: {e.reason}") from None

    data = json.loads(body)
    messages = " ".join(str(err.get("message", "")) for err in data.get("errors") or [])
    if "PersistedQueryNotFound" in messages or "PERSISTED_QUERY_NOT_FOUND" in messages:
        raise FetchError(
            "NYT no longer recognises the saved query hash. Capture a fresh one from the app "
            "(see README, 'Updating the query hash')."
        )
    user = (data.get("data") or {}).get("user")
    if not user:
        raise FetchError(f"Response for {day} has no user data. Errors: {messages[:300] or 'none'}")
    return data


def everyone(response: dict) -> list[dict]:
    user = response["data"]["user"]
    return [user] + [edge["node"] for edge in (user.get("friends") or {}).get("edges") or []]


def has_scores(response: dict) -> bool:
    for person in everyone(response):
        scores = person.get("gameScores") or {}
        if any(scores.get(g) for g in GAMES):
            return True
    return False


def path_for(day: dt.date) -> Path:
    return RAW_DIR / f"{day.isoformat()}.json"


def save(day: dt.date, response: dict) -> str:
    """Write the day's file if the response changed. Returns 'new', 'updated' or 'same'."""
    path = path_for(day)
    if path.exists():
        old = json.loads(path.read_text())
        if old.get("response") == response:
            return "same"
        status = "updated"
    else:
        status = "new"
    record = {
        "printDate": day.isoformat(),
        "fetchedAt": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
        "response": response,
    }
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, indent=1, sort_keys=True, ensure_ascii=False) + "\n")
    return status


def today_et() -> dt.date:
    return dt.datetime.now(ZoneInfo(CONFIG["timezone"])).date()


def run_dates(dates, nyt_s: str, *, skip_existing: bool, keep_empty: bool) -> dict:
    counts = {"new": 0, "updated": 0, "same": 0, "empty": 0, "skipped": 0}
    for i, day in enumerate(dates):
        if skip_existing and path_for(day).exists():
            counts["skipped"] += 1
            continue
        if i:
            time.sleep(CONFIG["delaySeconds"])
        response = fetch_day(day, nyt_s)
        if not has_scores(response) and not keep_empty:
            counts["empty"] += 1
            print(f"{day}: no scores")
            continue
        status = save(day, response)
        counts[status] += 1
        print(f"{day}: {status}")
    return counts


def cmd_daily(nyt_s: str) -> dict:
    # The Mini and Midi for "tomorrow" come out the evening before (ET), and
    # friends can finish a puzzle late, so look a few days back and one ahead.
    today = today_et()
    dates = [today + dt.timedelta(days=d) for d in (1, 0, -1, -2, -3)]
    return run_dates(dates, nyt_s, skip_existing=False, keep_empty=False)


def cmd_quick(nyt_s: str) -> dict:
    today = today_et()
    return run_dates([today + dt.timedelta(days=1), today], nyt_s, skip_existing=False, keep_empty=False)


def cmd_backfill(nyt_s: str, refresh: bool) -> dict:
    stop_after = CONFIG["backfillStopAfterEmptyDays"]
    earliest = dt.date.fromisoformat(CONFIG["earliestDate"])
    day = today_et()
    empty_run = 0
    counts = {"new": 0, "updated": 0, "same": 0, "empty": 0, "skipped": 0}
    first = True
    while day >= earliest and empty_run < stop_after:
        if not refresh and path_for(day).exists():
            counts["skipped"] += 1
            empty_run = 0
            day -= dt.timedelta(days=1)
            continue
        if not first:
            time.sleep(CONFIG["delaySeconds"])
        first = False
        response = fetch_day(day, nyt_s)
        if has_scores(response):
            empty_run = 0
            status = save(day, response)
            counts[status] += 1
            print(f"{day}: {status}")
        else:
            empty_run += 1
            counts["empty"] += 1
        day -= dt.timedelta(days=1)
    print(f"Stopped at {day + dt.timedelta(days=1)} after {empty_run} empty days in a row.")
    return counts


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="mode", required=True)
    sub.add_parser("quick")
    sub.add_parser("daily")
    b = sub.add_parser("backfill")
    b.add_argument("--refresh", action="store_true", help="re-fetch days that already have files")
    r = sub.add_parser("range")
    r.add_argument("start")
    r.add_argument("end")
    r.add_argument("--refresh", action="store_true", help="re-fetch days that already have files")
    args = parser.parse_args(argv)

    try:
        nyt_s = cookie()
        if args.mode == "quick":
            counts = cmd_quick(nyt_s)
        elif args.mode == "daily":
            counts = cmd_daily(nyt_s)
        elif args.mode == "backfill":
            counts = cmd_backfill(nyt_s, args.refresh)
        else:
            start, end = dt.date.fromisoformat(args.start), dt.date.fromisoformat(args.end)
            if start > end:
                start, end = end, start
            dates = [start + dt.timedelta(days=i) for i in range((end - start).days + 1)]
            counts = run_dates(dates, nyt_s, skip_existing=not args.refresh, keep_empty=False)
    except FetchError as e:
        print(f"::error::{e}", file=sys.stderr)
        return 1

    print("Summary:", ", ".join(f"{k} {v}" for k, v in counts.items() if v))
    return 0


if __name__ == "__main__":
    sys.exit(main())
