AGREE-WITH-FIXES

### Findings

1. **Severity: high** — Relative output directory breaks `exclude` in `source_snapshots`, duplicating the current capture and writing false rollover gaps
   - **File and line:** history.py, history.py, interacting with base.py and runner.py.
   - **Input / steps:** Run capture with the production default relative `output_base="data/sources"` (as `python -m src.collect.capture` and `deploy/systemd/spectra-capture.service` do) when either (a) a capture fails or is malformed/cut off, or (b) a single capture has no in-window entries and `window_start_reached=False` (for example, a feed holding only next-month entries).
   - **What happens:** `BaseFetcher.save(..., capture=True)` uses `tempfile.NamedTemporaryFile(dir=output_dir, ...)`, whose `_mkstemp_inner` calls `os.path.abspath(dir)` and returns an absolute `filepath`. `source_snapshots` globs `Path(month_dir).glob("*.json")`, which yields relative `Path` objects when `month_dir` is relative. `path == exclude` is therefore `False` on every production capture run, so the just-saved snapshot is loaded from disk and appended again as `current`. In case (a), the disk copy fails `snapshot is current` and duplicates the current run's failure into `coverage["problems"]` (`capture YYYY-MM-DD: ...`) alongside `error` or `result.problems`. In case (b), the two identical copies fail overlap (`set() & set()` is empty), reporting a false rollover gap (`after YYYY-MM-DD before <end>`) and persisting it permanently into `_captures.json`. Existing tests missed this because `pytest`'s `tmp_path` is always absolute.
   - **What should happen:** The just-saved snapshot must be excluded regardless of whether `month_dir` is relative or absolute.
   - **Suggested fix:** Resolve both sides in `source_snapshots`: compute `excluded = exclude.resolve() if exclude else None` once, and skip when `excluded is not None and path.resolve() == excluded`.
   - **Verification:** Ran it (reproduced both cases in Python with a relative `data/sources/...` directory).

2. **Severity: high** — Empty or undated final fetch on a captured source is marked `ok` when the end of the month was lost
   - **File and line:** history.py, runner.py, check-source-window.py.
   - **Input / steps:** For issue `2027-01` (content window `2026-12-01` to `2027-01-01`), retain a clean December 4 capture (`window_start_reached=True`, `items=[a='2026-12-03']`) and a December 29 capture (`window_start_reached=False`, `items=[a='2026-12-03', b='2026-12-28']`). On `2027-01-01`, the monthly Really Simple Syndication (RSS) fetch returns an empty feed (`<rss version="2.0"><channel></channel></rss>`) or entries with missing/unparseable dates, yielding `status="ok"`, `items=[]`, `window_start_reached=None`, `problems=[]`.
   - **What happens:** Line 74 (`if not entries and snapshot.get("window_start_reached") is None: continue`) skips the January 1 snapshot. `capture_coverage` returns `{"window_start_reached": True, "gaps": []}`, so `runner.py` sets `status="ok"` (`summary["partial"] == 0`) and `check-source-window.py` prints `ok` (`ok=1; zero=0; partial=0`). Everything published between December 28 and December 31 is lost without marking the source `partial` (so the Executive Summary source coverage note for `partial` sources is suppressed). (`test_quiet_feed_that_still_reaches_the_window_start_is_not_a_gap` only covers a `None` snapshot followed by a later complete snapshot.)
   - **What should happen:** An empty/undated snapshot with `window_start_reached is None` that is not followed by a later clean complete or overlapping snapshot must not yield `status="ok"`; it must leave the source `partial` with a warning naming the uncovered tail or empty/undated fetch.
   - **Suggested fix:** Track whether a `window_start_reached is None` usable snapshot was followed by a later clean `complete` snapshot (or an overlapping clean snapshot); if not, add a dated problem (for example `capture/fetch <day>: no dated entries; coverage after <previous['newest']> unverified`) so `status` stays `partial`.
   - **Verification:** Ran it (`capture_coverage` returned `{'window_start_reached': True, 'gaps': []}`).

3. **Severity: medium** — Quiet month cleanly covered on January 1 reports a false rollover gap on any later check or rerun
   - **File and line:** history.py.
   - **Input / steps:** For issue `2027-01` (`2026-12-01` to `2027-01-01`), retain a December 29 capture (`window_start_reached=True`, `items=[]`) and a January 1 monthly snapshot (`fetched_at="2027-01-01T05:00:00+00:00"`, `window_start_reached=True`, `items=[]`) for a quiet feed with zero December entries. On January 8, after January entries roll off November's entries, run `check-source-window.py --all --report-month 2027-01` or rerun `run_collect` (`window_start_reached=False`, `items=[]`).
   - **What happens:** Line 86 checks `if entries and fetched >= end: break`. Because `entries` is empty, the loop does not break on the January 1 snapshot. The January 8 snapshot is compared against `previous` (`2026-12-29`), finds no overlap, and reports a false rollover gap `{"after": "2026-12-29", "before": "2027-01-01"}` (which a `run_collect` rerun permanently records in `_captures.json`).
   - **What should happen:** A clean `complete` snapshot taken on or after `end` already proves the entire `[start, end)` window was empty and complete, so later reruns must not report a gap.
   - **Suggested fix:** Change line 86 to `if (entries or complete(snapshot)) and fetched >= end: break`.
   - **Verification:** Ran it (`capture_coverage` returned `gaps: [{'after': '2026-12-29', 'before': '2027-01-01'}]`).

4. **Severity: medium** — One corrupt unrelated JavaScript Object Notation (JSON) file crashes every captured source
   - **File and line:** history.py.
   - **Input / steps:** In a month directory that contains at least one `{source}_capture_*.json` file for a captured source, place a truncated JSON file for an unrelated source (for example `other_20270101.json` containing `{`). Run `run_collect`, `run_capture`, or `check-source-window.py`.
   - **What happens:** `source_snapshots` reads and calls `json.loads()` on every non-underscore `*.json` file in `month_dir`, raising `JSONDecodeError`. That fails every captured source (`cisa_alerts`, `nextgov`, `dark_reading`, `google_ai_blog`) with `status: "error"`. (`test_monthly_without_captures_ignores_unrelated_broken_snapshot` only tests folders without any `{source}_capture_*.json`.)
   - **What should happen:** Unrelated files must not break captured sources, and an unreadable capture file belonging to `source` should surface as a capture problem for `source` rather than aborting coverage assessment.
   - **Suggested fix:** Filter `source_snapshots` to `f"{source}_*.json"`, and catch `json.JSONDecodeError` on matching capture files so unreadable snapshots become dated problems instead of uncaught errors.
   - **Verification:** Ran it (raised `JSONDecodeError` on `capture_coverage` for `short` due to `other_20270101.json`).

5. **Severity: medium** — Fixed temporary filenames in monthly saves and `_captures.json` allow concurrent runs to publish torn files
   - **File and line:** history.py and base.py.
   - **Input / steps:** Run two overlapping collection or capture processes targeting the same month directory (for example, a manual run overlapping the scheduled timer or monthly automation).
   - **What happens:** Unlike `BaseFetcher.save(capture=True)` and `_write_health_report`, `record_coverage` writes to fixed `_captures.tmp` and monthly `BaseFetcher.save` writes to fixed `{filepath}.tmp`. Two concurrent writers truncate and overwrite the same `.tmp` file before `os.replace`, which can publish half-written JSON into `_captures.json` or `{source}_{date}.json` (crashing subsequent runs with `JSONDecodeError`). In `record_coverage`, overlapping read-modify-writes can also drop another source's entry in `_captures.json`.
   - **What should happen:** Every atomic replacement must use a unique temporary file in the same directory, and updates to the shared `_captures.json` ledger should not lose concurrent source entries.
   - **Suggested fix:** Use `tempfile.NamedTemporaryFile(mode="w", dir=..., prefix=..., suffix=".tmp", delete=False)` + `os.replace` in both `record_coverage` and monthly `BaseFetcher.save`, and serialize `record_coverage` with an advisory lock (`fcntl.flock`) on a lock file in `month_dir`.
   - **Verification:** Only read it.

6. **Severity: medium** — Congress.gov scalar `timeout` does not bound total request wall-clock time and can exceed the 180-second budget
   - **File and line:** congress_gov.py.
   - **Input / steps:** Near the end of the 180-second `_RUN_TIMEOUT` (for example `remaining = 10` seconds), Congress.gov takes 9 seconds to accept the Transmission Control Protocol (TCP) connection and 9 seconds to send headers, or trickles response body chunks spaced below `remaining`.
   - **What happens:** `requests.get(..., timeout=min(_REQUEST_TIMEOUT, remaining))` passes a single scalar timeout, which `requests`/`urllib3` applies separately to connection setup and to each socket read, not to total request elapsed time. A single page request can exceed `remaining` by 2x on connect plus headers or hang past the 3-minute budget on a slow-trickling body before `time.monotonic() >= deadline` executes.
   - **What should happen:** Page requests and body reads must stop once the 180-second deadline is reached.
   - **Suggested fix:** Use `stream=True` with a bounded `(connect, read)` timeout tuple capped by `remaining`, read the body in chunks while checking `time.monotonic() >= deadline` on each chunk, and close the response immediately on overrun.
   - **Verification:** Only read it.

7. **Severity: medium** — Congress.gov misreports collection time-limit expiry as a generic request failure on the third attempt
   - **File and line:** congress_gov.py.
   - **Input / steps:** With `deadline = 180.0`, attempts 1 and 2 return Hypertext Transfer Protocol (HTTP) 503 at `t = 170.5` and `t = 173.5`; attempt 3 (`delay is None`) starts at `t = 178.0` with `timeout=2.0` and raises `requests.Timeout` at `t = 180.5`.
   - **What happens:** The `except (requests.ConnectionError, requests.Timeout):` branch sets `error = "congress_gov request failed"`, and line 92 raises `RuntimeError("congress_gov request failed")` without checking `if time.monotonic() >= deadline:` (unlike the `else:` branch on line 84). Health warnings report a request failure instead of the time limit being reached.
   - **What should happen:** Exhausting the 180-second budget on the final attempt should raise `RuntimeError("congress_gov collection time limit reached")`.
   - **Suggested fix:** Move the `if time.monotonic() >= deadline: raise RuntimeError("congress_gov collection time limit reached")` check so it runs after the `try/except/else` block before `if delay is None:`.
   - **Verification:** Ran it (raised `RuntimeError("congress_gov request failed")` after `timeout=2.0` expired past `deadline=180.0`).

8. **Severity: medium** — `capture.py` uses local `date.today()` instead of Coordinated Universal Time (UTC), clashing with `runner.py` on December 31 evening
   - **File and line:** capture.py.
   - **Input / steps:** On December 31, 2026 at 20:00 Eastern Standard Time (EST) (`2027-01-01T01:00:00Z` UTC), run `scripts/collect.sh` (or `python -m src.collect.runner`, which uses UTC month `2027-01`), then run manual `python -m src.collect.capture`.
   - **What happens:** Every other timestamp and default issue calculation in `src/collect/` (`runner.py:80,250`, `base.py:72,82`, `history.py:55,85`, and `scripts/*.sh`) uses UTC, but `capture.py:9` calls local `date.today()`. At 20:00 EST on December 31, `capture.py` still computes `2027-01` and overwrites `data/sources/2027-01/_health.json` (16 sources) with a 4-source capture health report instead of advancing to `2027-02`. In time zones ahead of UTC on the 1st before 00:00 UTC, `capture.py` targets the next issue a month early.
   - **What should happen:** Default capture date routing should use UTC, matching `runner.py`, `history.py`, and feedparser's UTC `published_parsed` dates.
   - **Suggested fix:** Replace `today = today or date.today()` with `today = today or datetime.now(timezone.utc).date()`. (The 06:00 local / 11:00 UTC timer schedule is unaffected.)
   - **Verification:** Only read it.

9. **Severity: low** — Congress.gov does not retry mid-body chunked transfer disconnects (`ChunkedEncodingError`)
   - **File and line:** congress_gov.py.
   - **Input / steps:** `requests.get` raises `requests.exceptions.ChunkedEncodingError` on attempt 1 (dropped connection while reading a chunked response), followed by HTTP 200 on attempt 2.
   - **What happens:** `ChunkedEncodingError` inherits directly from `requests.RequestException`, not `ConnectionError` or `Timeout`, so line 80 catches it and fails after 1 attempt without retrying.
   - **What should happen:** Transient mid-body disconnects should be retried alongside connection errors and timeouts.
   - **Suggested fix:** Catch `(requests.ConnectionError, requests.Timeout, requests.exceptions.ChunkedEncodingError)` on line 78.
   - **Verification:** Ran it (`calls: 1`, raised `RuntimeError("congress_gov request failed")`).

10. **Severity: low** — Consecutive empty complete captures do not advance `previous["newest"]`, producing an overly wide gap range
    - **File and line:** history.py.
    - **Input / steps:** For issue `2027-01` (`2026-12-01` to `2027-01-01`), capture on `2026-12-01` (`window_start_reached=True`, `items=[]`), capture again on `2026-12-15` (`window_start_reached=True`, `items=[]`), then capture on `2026-12-22` (`window_start_reached=False`, `items=[x='2026-12-20']`).
    - **What happens:** Line 88 (`if entries or previous is None:`) does not update `previous` on the December 15 snapshot because `entries` is empty and `previous` is already set. The December 22 rollover reports `{"after": "2026-12-01", "before": "2026-12-20"}` instead of `after 2026-12-15`, even though December 15 cleanly proved nothing was published from December 1 through December 15.
    - **What should happen:** The gap's `after` bound should reflect the latest clean `complete` capture date (`2026-12-15`).
    - **Suggested fix:** Update `previous` on `if entries or previous is None or complete(snapshot):`.
    - **Verification:** Ran it (`gaps: [{'after': '2026-12-01', 'before': '2026-12-20'}]`).

### Clean Areas

- **`google_ai_blog` capture configuration:** config.yaml, AGENTS.md, README.md, and test_capture.py are consistent; no hardcoded 3-source list remains.
- **Problem recovery logic:** Aside from finding 1 (`path == exclude`), history.py only demotes a prior capture problem to a recovery note when a strictly later undamaged, uncapped snapshot reaches `window_start_reached is True`, and preserves errors/gaps in `_health.json` warnings even if the monthly fetch fails.
- **Congress.gov retry entry integrity:** congress_gov.py retries the same `offset` before appending bills, deduplicates by `(congress, type, number)`, checks `len(seen) < pagination["count"]`, and keeps the Application Programming Interface (API) key out of URLs and persisted exceptions.
- **Calendar year-boundary date windows and other fetchers:** `report_window("2027-01")` in runner.py, federal_register.py (`lte` on `2026-12-31`), cisa_kev.py (Cybersecurity and Infrastructure Security Agency (CISA) Known Exploited Vulnerabilities (KEV) catalog), and rss.py handle `2026-12-01` through `2027-01-01` cleanly.
- **Atomic `_health.json` and capture snapshot writes:** runner.py and base.py publish via unique temporary files and `os.replace`.

### Disposition

| Finding | Verdict | What was done |
| --- | --- | --- |
| 1. Relative capture path | reproduced | Compared both path forms with an empty in-window capture and a failed fetch. Resolved both paths before excluding the just-saved snapshot. |
| 2. Empty or undated final fetch | reproduced | Collection and the read-only checker now mark the unresolved tail partial and name its last observed date. A later clean complete or overlapping snapshot can resolve the warning. |
| 3. Quiet month on a later rerun | reproduced | A clean, complete empty snapshot at or after the issue cutoff closes gap assessment, just as a snapshot with entries does. |
| 4. Unreadable retained files | reproduced | A truncated unrelated file no longer aborts coverage assessment. An unreadable file identifiable as this source's capture leaves a dated warning when its filename supplies the date. A strictly later complete snapshot can establish recovery. |
| 5. Concurrent writes | reproduced | Interleaved saves tore a monthly snapshot and overlapping ledger updates lost an entry. Monthly snapshots and the ledger now publish through unique temporary files. A file lock serializes ledger updates and preserves rollover gaps discovered by another writer. |
| 6. Strict Congress.gov request deadline | declined | An offline response that supplied each byte within its read timeout took about 0.24 seconds against a 0.15-second budget. The suggested streaming check still allows a blocked header or body read to overrun. Documented the limitation and deferred a hard stop, which needs a transport with a total deadline or a cancellable worker. |
| 7. Final Congress.gov retry at the deadline | reproduced | A final retry that times out after the budget now produces the time-limit error in source health. |
| 8. Local capture routing and monthly health | reproduced | At the stated boundary both runs target the January issue and a late capture previously replaced monthly health. The recommendation to route on Coordinated Universal Time (UTC) conflicts with the local-calendar routing verified in `docs/plans/2026-10-31-spectracap-branch-review.md`. Kept local routing and save late capture health separately under a file lock. |
| 9. Interrupted Congress.gov response body | reproduced | A transient chunked-response disconnect retries the same page. |
| 10. Consecutive quiet captures | reproduced | The later complete quiet capture advances the gap bound when earlier evidence was also empty. |
