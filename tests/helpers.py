"""Build fake raw files shaped like NYT's UserDetails response."""

import json
from pathlib import Path

NAMES = {"1": "Bea", "2": "Erica", "3": "MelC"}


def person(pid, mini=None, midi=None, wordle=None, gold=True):
    """mini/midi: seconds or None. wordle: guesses (int), 'X' for a loss, or None."""
    scores = {
        "crosswordMini": {"solveTimeSeconds": mini, "isGoldStar": gold} if mini else None,
        "crosswordMidi": {"solveTimeSeconds": midi, "isGoldStar": gold} if midi else None,
        "spellingBee": None,
        "wordle": None,
        "connections": None,
    }
    if wordle == "X":
        scores["wordle"] = {"numGuesses": 6, "win": False}
    elif wordle:
        scores["wordle"] = {"numGuesses": wordle, "win": True}
    return {
        "regiId": pid,
        "profile": {"username": None, "gamesUsername": NAMES.get(pid, f"P{pid}")},
        "setting": {"games": {"avatar": {"value": "/Games-1.png"}}},
        "gameScores": scores,
    }


def write_day(raw_dir: Path, date: str, me: dict, friends: list[dict]):
    user = dict(me)
    user["friends"] = {"edges": [{"relationshipStatus": "FRIEND", "node": f} for f in friends]}
    record = {"printDate": date, "fetchedAt": "2026-12-14T00:00:00+00:00",
              "response": {"data": {"user": user}}}
    raw_dir.mkdir(parents=True, exist_ok=True)
    (raw_dir / f"{date}.json").write_text(json.dumps(record))
