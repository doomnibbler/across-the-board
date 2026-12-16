# Across the Board

Daily NYT Mini, Midi and Wordle results for me and my NYT Games friends, with
head-to-heads, streaks, personal bests and trends.

**Dashboard:** https://doomnibbler.github.io/across-the-board/

A GitHub Action checks the friends leaderboard (the same data as the Friends
tab in the NYT Games app) every 15 minutes for today's and tomorrow's puzzles,
and redeploys the page whenever something changed. Twice a day it also
re-checks the last few days to catch late solves. New times usually show up
within about 15 minutes.
Nothing runs on a phone or a computer.

## One-time setup

1. **Copy your NYT-S cookie.** Sign in at nytimes.com in Chrome, open DevTools
   (View → Developer → Developer Tools), go to **Application → Cookies →
   https://www.nytimes.com**, and copy the value of `NYT-S`. It's long and
   starts with `0^`.
2. **Save it as a secret.** In this repo, go to **Settings → Secrets and
   variables → Actions → New repository secret**. Name it `NYT_S` and paste
   the value. Secrets are encrypted and never appear in the repo or the logs.
3. **Turn on Pages.** Go to **Settings → Pages**. Under *Build and deployment*,
   set **Source** to **GitHub Actions**.
4. **Backfill history.** Go to **Actions → Update stats → Run workflow**, pick
   mode **backfill**, and run it. It walks backward one day at a time until 60
   days in a row have no results, about a second per day, so a couple of years
   takes several minutes.
5. Open the dashboard link above. After this, the schedule keeps it current.

## The external timer

GitHub's own scheduler is unreliable for small new repos and skips most
runs. So a free [cron-job.org](https://cron-job.org) job starts the workflow
every 15 minutes instead, with a `POST` to

```
https://api.github.com/repos/doomnibbler/across-the-board/actions/workflows/update.yml/dispatches
```

and the body `{"ref":"main","inputs":{"mode":"quick"}}`, using a fine-grained
GitHub token limited to this repo with **Actions: Read and write**. The token
lives only in cron-job.org.

A second cron-job.org job runs the full check (mode `daily`) twice a day, with
the body `{"ref":"main","inputs":{"mode":"daily"}}`. The workflow has no GitHub
schedule of its own, so if cron-job.org stops, updates stop. Its failure emails
are the warning.

- **When the token expires,** cron-job.org's failure email is the warning:
  make a new token the same way and paste it into the job's `Authorization`
  header.
- **The `X-GitHub-Api-Version: 2022-11-28` header** works until GitHub retires
  that version (announced for March 2028). After that, switch it to the
  current version listed in GitHub's REST API docs.

## When something breaks

A failed run sends GitHub's usual email. The error message in the run log says
which of these it is.

### Refreshing the cookie

The run fails with **HTTP 401/403**: the cookie expired or was signed out.
Copy a fresh `NYT-S` (step 1) and update the `NYT_S` secret. Then re-run the
workflow. Use **daily** mode, or **backfill** if it's been broken for more than
a few days. Backfill skips days already saved.

### Updating the query hash

The run fails with **"no longer recognises the saved query hash"**: NYT changed
its saved query. Capture a fresh one:

1. In Proxyman on the iPhone, enable SSL proxying for
   `samizdat-graphql.nytimes.com` and start recording.
2. Open NYT Games → Friends.
3. Find the `graphql/v2?operationName=UserDetails` request. In its URL, the
   `extensions` parameter contains `"sha256Hash":"…"`.
4. Paste that hash into `persistedQueryHash` in `scraper/config.json` and commit.

Only the hash is needed. Don't copy anything from the request headers.

## Adding a friend

New friends show up automatically from the next run. To pull their past
results too, run the workflow in **backfill** mode with **refresh** ticked. To
redo only a stretch of dates, use **range** mode with **refresh** instead.

## How it works

| Path | What it does |
| --- | --- |
| `scraper/fetch.py` | Calls NYT's GraphQL `UserDetails` query for a puzzle date, the way the NYT Games website does, using your cookie. It saves one file per day in `data/raw/`, and only rewrites a file when the results changed. Standard library only. |
| `scraper/config.json` | Endpoint, query hash, headers and backfill settings. |
| `data/raw/YYYY-MM-DD.json` | NYT's response for that day, unedited. This is the whole database. |
| `stats/build_stats.py` | Recomputes every stat from the raw files into `site/stats.json`. The rules are in the docstring at the top. |
| `site/index.html` | The dashboard: one static page that reads `stats.json`. |
| `.github/workflows/update.yml` | Schedule: fetch, commit new data, test, build, deploy to Pages. |

Because the raw responses are kept, a new stat added later works on all past
days automatically.

### Stat rules in short

- Lower is better: seconds for crosswords, guesses for Wordle (a missed Wordle counts as 7, shown as X). Ties share the win.
- **Daily wins** need at least one opponent. Solo days don't count toward wins, win % or win streaks.
- **Mini + Midi**: combined time, only for someone who solved both that day.
- **Sat Mini**: its own category, because the grid is bigger. Mini bests, averages and trends cover Sunday to Friday.
- **Head-to-head**: *strict* (solving beats not solving) and *both played* (only days both solved). Both start once both players appear in the data.
- **Streaks**: an unplayed latest day doesn't break a streak yet, since tomorrow's puzzle comes out the evening before.
- **Weeks** start Monday, Eastern time.

## Working on it locally

```bash
python tests/make_sample.py /tmp/sample-raw          # fake data, no NYT access needed
python stats/build_stats.py --raw /tmp/sample-raw
python -m http.server -d site 8000                   # then open http://localhost:8000
python -m unittest discover -s tests
```

To fetch real data locally: `NYT_S='…' python scraper/fetch.py daily`

## Notes

- This uses an unofficial, undocumented NYT API, so it could stop working if
  NYT changes things. A quick check makes two requests, so that's under
  200 a day, plus one per day during a backfill.
- Fetching the way the NYT Games website does (no app request signing) is
  based on the notes in
  [theodoretliu/crossword-leaderboard](https://github.com/theodoretliu/crossword-leaderboard).
- The page is public to anyone with the link, and so is this repo, so friends'
  display names and times are visible there.
