import datetime as dt
import io
import json
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scraper"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import fetch  # noqa: E402
from helpers import person  # noqa: E402


def response_for(*people):
    me, *friends = people
    user = dict(me)
    user["friends"] = {"edges": [{"node": f} for f in friends]}
    return {"data": {"user": user}}


class FakeResp(io.BytesIO):
    headers = {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FetchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = mock.patch.object(fetch, "RAW_DIR", Path(self.tmp.name))
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def test_request_shape(self):
        seen = {}

        def fake_urlopen(req, timeout):
            seen["url"] = req.full_url
            seen["headers"] = dict(req.header_items())
            return FakeResp(json.dumps(response_for(person("1", mini=30))).encode())

        with mock.patch("urllib.request.urlopen", fake_urlopen):
            fetch.fetch_day(dt.date(2026, 12, 13), "abc")
        self.assertIn("printDate%22%3A%222026-12-13", seen["url"])
        self.assertIn("operationName=UserDetails", seen["url"])
        self.assertEqual(seen["headers"]["Cookie"], "NYT-S=abc")
        self.assertEqual(seen["headers"]["Nyt-app-type"], "games-phoenix")

    def test_forbidden_means_cookie_problem(self):
        def fake_urlopen(req, timeout):
            raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", {}, None)

        with mock.patch("urllib.request.urlopen", fake_urlopen):
            with self.assertRaisesRegex(fetch.FetchError, "cookie"):
                fetch.fetch_day(dt.date(2026, 12, 13), "abc")

    def test_unknown_hash_is_reported(self):
        body = {"errors": [{"message": "PersistedQueryNotFound"}]}
        with mock.patch("urllib.request.urlopen", lambda req, timeout: FakeResp(json.dumps(body).encode())):
            with self.assertRaisesRegex(fetch.FetchError, "hash"):
                fetch.fetch_day(dt.date(2026, 12, 13), "abc")

    def test_save_only_rewrites_on_change(self):
        day = dt.date(2026, 12, 13)
        r1 = response_for(person("1", mini=30))
        self.assertEqual(fetch.save(day, r1), "new")
        self.assertEqual(fetch.save(day, json.loads(json.dumps(r1))), "same")
        r2 = response_for(person("1", mini=30), person("2", mini=45))
        self.assertEqual(fetch.save(day, r2), "updated")

    def test_has_scores(self):
        self.assertFalse(fetch.has_scores(response_for(person("1"), person("2"))))
        self.assertTrue(fetch.has_scores(response_for(person("1"), person("2", wordle=4))))

    def test_cookie_accepts_prefixed_value(self):
        with mock.patch.dict("os.environ", {"NYT_S": "NYT-S=xyz "}):
            self.assertEqual(fetch.cookie(), "xyz")


if __name__ == "__main__":
    unittest.main()
