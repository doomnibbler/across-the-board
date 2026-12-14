#!/usr/bin/env python3
"""Write made-up raw files for previewing the dashboard without NYT access.

  python tests/make_sample.py /tmp/sample-raw
  python stats/build_stats.py --raw /tmp/sample-raw --out site/stats.json
"""

import datetime as dt
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from helpers import person, write_day  # noqa: E402


def main(out: str, end: str = "2026-12-14", days: int = 420, seed: int = 7):
    rng = random.Random(seed)
    end_d = dt.date.fromisoformat(end)
    start = end_d - dt.timedelta(days=days - 1)
    midi_launch = dt.date(2026, 3, 2)
    skill = {"1": (48, 150, 3.9), "2": (52, 135, 3.7), "3": (70, 190, 4.2)}
    joined = {"1": start, "2": start, "3": dt.date(2026, 4, 15)}
    play_rate = {"1": 0.95, "2": 0.9, "3": 0.8}

    for i in range(days):
        d = start + dt.timedelta(days=i)
        sat = d.weekday() == 5
        people = []
        for pid in ("1", "2", "3"):
            if d < joined[pid] or rng.random() > play_rate[pid]:
                people.append(person(pid))
                continue
            mini_base, midi_base, wordle_base = skill[pid]
            mini = max(9, int(rng.lognormvariate(0, 0.35) * mini_base * (2.2 if sat else 1)))
            midi = None
            if d >= midi_launch and rng.random() < 0.85:
                midi = max(40, int(rng.lognormvariate(0, 0.3) * midi_base))
            w = max(2, min(7, round(rng.gauss(wordle_base, 0.9))))
            wordle = "X" if w == 7 else w
            people.append(person(pid, mini=mini, midi=midi, wordle=wordle, gold=rng.random() > 0.12))
        write_day(Path(out), d.isoformat(), people[0], people[1:])


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "/tmp/sample-raw")
