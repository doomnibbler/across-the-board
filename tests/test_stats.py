import datetime as dt
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "stats"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_stats  # noqa: E402
from helpers import person, write_day  # noqa: E402

REF = dt.date(2026, 12, 14)  # a Monday


class StatsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.raw = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def build(self):
        return build_stats.build(self.raw, REF)

    def test_strict_and_both_played_records(self):
        write_day(self.raw, "2026-12-08", person("1", mini=30), [person("2", mini=40)])
        write_day(self.raw, "2026-12-09", person("1", mini=30), [person("2")])
        write_day(self.raw, "2026-12-10", person("1"), [person("2", mini=50)])
        write_day(self.raw, "2026-12-11", person("1", mini=44), [person("2", mini=44)])
        s = self.build()
        rec = s["h2h"]["1|2"]["mini"]
        self.assertEqual(rec["strict"], {"w": 2, "l": 1, "t": 1})
        self.assertEqual(rec["both"], {"w": 1, "l": 0, "t": 1})
        self.assertEqual(rec["avgMargin"], 5.0)
        self.assertIsNone(rec["streak"])  # latest day was a tie

    def test_strict_ignores_days_before_a_player_appears(self):
        write_day(self.raw, "2026-12-08", person("1", mini=30), [person("3")])
        write_day(self.raw, "2026-12-09", person("1", mini=30), [person("3")])
        write_day(self.raw, "2026-12-10", person("1", mini=30), [person("3", mini=20)])
        rec = self.build()["h2h"]["1|3"]["mini"]
        self.assertEqual(rec["strict"], {"w": 0, "l": 1, "t": 0})
        self.assertEqual(rec["streak"], {"who": "3", "n": 1})

    def test_saturday_mini_is_its_own_category(self):
        write_day(self.raw, "2026-12-11", person("1", mini=40), [person("2", mini=50)])
        write_day(self.raw, "2026-12-12", person("1", mini=95), [person("2", mini=99)])  # Saturday
        s = self.build()
        self.assertEqual(s["pbs"]["mini"]["1"]["all"]["v"], 40)
        self.assertEqual(s["pbs"]["satmini"]["1"]["all"]["v"], 95)
        self.assertEqual(s["averages"]["mini"]["1"]["count"], 1)
        # Daily wins still include Saturday.
        self.assertEqual(s["leaderboard"]["mini"]["1"]["wins"]["all"], 2)
        self.assertEqual(s["leaderboard"]["satmini"]["1"]["wins"]["all"], 1)
        self.assertEqual(s["streaks"]["satmini"]["1"]["solve"]["cur"], 1)

    def test_combined_needs_both_puzzles(self):
        write_day(self.raw, "2026-12-08", person("1", mini=30, midi=100), [person("2", mini=20)])
        s = self.build()
        day = s["days"][0]
        self.assertEqual(day["combined"], {"1": {"t": 130, "gold": True}})
        self.assertEqual(day["winners"]["mini"], ["2"])
        self.assertEqual(s["h2h"]["1|2"]["combined"]["strict"], {"w": 1, "l": 0, "t": 0})

    def test_wordle_fail_scores_seven_and_cannot_win(self):
        write_day(self.raw, "2026-12-08", person("1", wordle="X"), [person("2", wordle="X")])
        write_day(self.raw, "2026-12-09", person("1", wordle=6), [person("2", wordle="X")])
        s = self.build()
        by_date = {d["date"]: d for d in s["days"]}
        self.assertEqual(by_date["2026-12-08"]["winners"]["wordle"], [])
        self.assertEqual(by_date["2026-12-09"]["winners"]["wordle"], ["1"])
        self.assertEqual(s["wordleDist"]["2"]["X"], 2)
        self.assertEqual(s["averages"]["wordle"]["1"]["winRate"], 0.5)
        self.assertEqual(s["h2h"]["1|2"]["wordle"]["both"], {"w": 1, "l": 0, "t": 1})

    def test_streaks_allow_an_unfinished_latest_day(self):
        for d in range(8, 14):
            write_day(self.raw, f"2026-12-{d:02d}", person("1", mini=30 + d, gold=d != 10), [person("2", mini=60)])
        write_day(self.raw, "2026-12-14", person("1"), [person("2", mini=60)])
        st = self.build()["streaks"]["mini"]["1"]
        self.assertEqual(st["solve"], {"cur": 6, "best": 6})
        self.assertEqual(st["gold"]["cur"], 3)
        self.assertEqual(st["win"]["cur"], 6)

    def test_losing_the_latest_day_ends_a_win_streak(self):
        write_day(self.raw, "2026-12-12", person("1", mini=30), [person("2", mini=60)])
        write_day(self.raw, "2026-12-13", person("1", mini=30), [person("2", mini=60)])
        write_day(self.raw, "2026-12-14", person("1", mini=70), [person("2", mini=60)])
        st = self.build()["streaks"]["mini"]["1"]
        self.assertEqual(st["win"], {"cur": 0, "best": 2})
        self.assertEqual(st["solve"]["cur"], 3)

    def test_missing_day_breaks_streak(self):
        write_day(self.raw, "2026-12-08", person("1", mini=30), [])
        write_day(self.raw, "2026-12-10", person("1", mini=30), [])
        write_day(self.raw, "2026-12-11", person("1", mini=30), [])
        st = self.build()["streaks"]["mini"]["1"]["solve"]
        self.assertEqual(st, {"cur": 2, "best": 2})

    def test_solo_days_are_not_wins(self):
        write_day(self.raw, "2026-12-08", person("1", mini=30), [person("2", mini=40)])
        write_day(self.raw, "2026-12-09", person("1", mini=30), [person("2")])
        write_day(self.raw, "2026-12-10", person("1", mini=30), [person("2", mini=40)])
        s = self.build()
        by_date = {d["date"]: d for d in s["days"]}
        self.assertEqual(by_date["2026-12-09"]["winners"]["mini"], [])
        lb = s["leaderboard"]["mini"]["1"]
        self.assertEqual((lb["wins"]["all"], lb["played"], lb["winPct"]), (2, 2, 1.0))
        # The solo day neither extends nor breaks the win streak.
        self.assertEqual(s["streaks"]["mini"]["1"]["win"], {"cur": 2, "best": 2})
        # Strict head-to-head still counts showing up.
        self.assertEqual(s["h2h"]["1|2"]["mini"]["strict"], {"w": 3, "l": 0, "t": 0})

    def test_records_are_kept_per_pair(self):
        write_day(self.raw, "2026-12-08", person("1", mini=30), [person("2", mini=40), person("3", mini=200)])
        write_day(self.raw, "2026-12-09", person("1", mini=30), [person("2", mini=30)])
        pairs = self.build()["records"]["pairs"]
        self.assertEqual(pairs["1|2"]["mini"]["blowouts"][0]["margin"], 10)
        self.assertEqual(pairs["1|2"]["mini"]["closest"][0]["date"], "2026-12-09")
        self.assertEqual(pairs["1|3"]["mini"]["blowouts"][0]["margin"], 170)

    def test_ties_share_the_win(self):
        write_day(self.raw, "2026-12-08", person("1", mini=30), [person("2", mini=30), person("3", mini=31)])
        s = self.build()
        self.assertEqual(s["days"][0]["winners"]["mini"], ["1", "2"])
        self.assertEqual(s["leaderboard"]["mini"]["1"]["outright"], 0)

    def test_week_and_month_windows(self):
        write_day(self.raw, "2026-12-13", person("1", mini=20), [])  # Sunday, last week
        write_day(self.raw, "2026-12-14", person("1", mini=35), [])  # Monday, this week
        pb = self.build()["pbs"]["mini"]["1"]
        self.assertEqual(pb["week"]["v"], 35)
        self.assertEqual(pb["month"]["v"], 20)
        self.assertEqual(pb["all"]["v"], 20)
        self.assertEqual(pb["history"], [["2026-12-13", 20]])

    def test_elo_rewards_the_winner(self):
        write_day(self.raw, "2026-12-08", person("1", mini=30), [person("2", mini=40)])
        cur = self.build()["elo"]["mini"]["current"]
        self.assertGreater(cur["1"], 1500)
        self.assertLess(cur["2"], 1500)

    def test_names_follow_latest_file(self):
        write_day(self.raw, "2026-12-08", person("1", mini=30), [])
        later = person("1", mini=30)
        later["profile"]["gamesUsername"] = "Bea C"
        write_day(self.raw, "2026-12-09", later, [])
        self.assertEqual(self.build()["players"][0]["name"], "Bea C")

    def test_empty_data(self):
        self.assertTrue(self.build()["empty"])


if __name__ == "__main__":
    unittest.main()
