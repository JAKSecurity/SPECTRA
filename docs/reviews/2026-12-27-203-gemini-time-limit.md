# 203: outside review of the Congress.gov time limit

Reviewer: `gemini-4-neon-high`, 2026-12-27, on commit `f61ba54`. The reply is unchanged apart from shortened paths.

## Answer

| Finding | Verdict | What was done |
| --- | --- | --- |
| 1. Handler not restored if the alarm lands during cleanup | reproduced | A test that fires the alarm at that moment failed, then passed after the fix. |
| 2. Timer left running if the alarm lands between the request and the cleanup | accepted | Read, not reproduced here. No context manager any more; two nested cleanups. 120,000 requests ending within 20 microseconds of the alarm left nothing behind. |
| 3. Test measures time on a busy machine | accepted | It checks a flag; it still fails without the cutoff. |

## Reply

AGREE-WITH-FIXES

Test run: ran `/home/jak3676/src/JAKSecurity/SPECTRA/.venv/bin/python -m pytest -q -p no:cacheprovider tests/collect` (Python 3.14.4, `requests` 2.34.2, `urllib3` 2.7.0): 241 passed in 4.21s.

Findings:

1. Severity: High
   File and line: src/collect/fetchers/congress_gov.py:87-94
   Status: Ran and reproduced with a real `ITIMER_REAL` timer (no mocking of `signal`; 5 hits across boundary sweeps in `.venv/bin/python`).
   Exact order of events:
   a. `requests.get(...)` finishes right around `remaining` seconds (or unwinds from an exception right when the 1-second repeat interval fires).
   b. Python exits `with _hard_stop(remaining):`, calls `_GeneratorContextManager.__exit__` -> `next(self.gen)`, resumes `_hard_stop` past `yield` (line 91) and leaves the `try:` block's exception range into `finally:` at line 93 (`signal.setitimer(signal.ITIMER_REAL, 0)`).
   c. Between resuming into `finally:` and the kernel disarming the timer inside `signal.setitimer(signal.ITIMER_REAL, 0)`, the kernel delivers `SIGALRM` to CPython's C signal handler, marking `SIGALRM` pending.
   d. `signal.setitimer(signal.ITIMER_REAL, 0)` executes in C and disarms the timer, then on return at line 93 CPython checks pending signals and invokes `stop()`, raising `_TimeUp`.
   e. Because `finally:` has no protection against `_TimeUp`, line 94 (`signal.signal(signal.SIGALRM, previous)`) is skipped. The generator exits abnormally and is exhausted, so `previous` is never restored; `stop` remains permanently installed as the process's `SIGALRM` handler. (If `CongressGovFetcher.fetch()` runs again in the same process, `previous` then captures the leaked `stop` handler instead of the original one.)

2. Severity: High
   File and line: src/collect/fetchers/congress_gov.py:74-94 and 103-109
   Status: Ran and reproduced with a real `ITIMER_REAL` timer (no mocking of `signal`; 2 hits at `contextlib.py:145` in `__exit__` with both `ITIMER_REAL` still armed and `stop` still installed).
   Exact order of events:
   a. `requests.get(...)` finishes (or raises) right as `remaining` elapses, and Python enters `contextlib._GeneratorContextManager.__exit__` (or `remaining` is tiny and `SIGALRM` lands inside `__enter__` after `next(self.gen)` yields `None` and before `__enter__` returns to register `__exit__`).
   b. `SIGALRM` is delivered at `__exit__` before `next(self.gen)` or `self.gen.throw(...)` runs.
   c. `stop()` raises `_TimeUp` out of `__exit__` before `_hard_stop`'s `finally:` runs. Both the repeating 1-second `ITIMER_REAL` timer and the `stop` handler stay active.
   d. `_request_page` catches `_TimeUp` at line 108 and executes `raise RuntimeError("congress_gov collection time limit reached") from None`. `from None` only sets `__suppress_context__ = True`; `RuntimeError.__context__` still references `_TimeUp`, whose traceback holds `__exit__`'s frame -> `self` -> `self.gen` (suspended at `yield`).
   e. While that `RuntimeError` stays alive (e.g., in a caller/test that retains, logs, or inspects the exception, or inside `runner.py` / `scripts/check-source-window.py`'s `except Exception` block before the variable is unbound), `ITIMER_REAL` remains armed and repeats every 1 second. If a repeat fires before the exception is destroyed, `stop()` raises an uncaught `_TimeUp` (`BaseException`) outside `_request_page`, bypassing `except Exception:` and crashing the process. If the exception is dropped in time, cleanup relies on `self.gen.__del__` calling `self.gen.close()`, where a repeat landing at line 93 is discarded as unraisable and again skips restoring `previous`.
   Fix direction for findings 1 and 2: disarm `SIGALRM` without a generator wrapper and without letting `stop` raise during teardown — e.g., replace the handler with `signal.SIG_IGN` (or clear an `active` flag checked by `stop`, plus retry teardown in a `while`/`try`/`except _TimeUp` loop) before calling `signal.setitimer(signal.ITIMER_REAL, 0)` and then restoring `signal.signal(signal.SIGALRM, previous)`.

3. Severity: Medium
   File and line: tests/collect/test_api_coverage.py:183-204
   Status: Read only (also ran the test as part of `pytest tests/collect`, where it passed).
   Exact order of events:
   a. Without the `_hard_stop` change, `trickle` runs all 100 sleeps (`>= 2.0` seconds) and returns HTTP 200; line 116-117 of `congress_gov.py` (`if time.monotonic() >= deadline`) still raises `"congress_gov collection time limit reached"`, so `get.call_count == 1`, `results[0]["error"]`, `health["warnings"]`, `getitimer`, and `getsignal` all still pass without the fix. Only `assert elapsed < 1` (line 198) fails without the fix.
   b. `elapsed` measures the entire `collect()` call (`tests/collect/test_coverage_health.py:27-33`: YAML dump and write, `run_collect` YAML load, the 0.2-second wait, atomic `_health.json` temp-file write/flock/replace, and JSON readback) against a 1.0-second ceiling (~0.8 seconds headroom). On a busy or disk-loaded machine, a >= 0.8-second scheduling or Input/Output (I/O) stall fails the test even when `_hard_stop` cut `trickle` off on schedule.
   c. Recording whether `trickle` finished its loop (e.g., an iteration counter `< 100` or a `completed` flag that stays `False`) fails deterministically without the fix and does not flake on a busy machine.

Checks that came back clean:
- Sub-microsecond remaining budget: ran `signal.setitimer(signal.ITIMER_REAL, 1e-9, 1)` and `1e-320` in `.venv/bin/python` (Python 3.14.4); both round up to `1e-06` seconds rather than `0`, so a tiny positive `remaining` cannot silently disarm the timer.
- Cut-off vs. good responses: inspected all four `except BaseException:` blocks in installed `requests` 2.34.2 (`requests/utils.py:336`) and `urllib3` 2.7.0 (`urllib3/connection.py:818, 1021`, `urllib3/http2/probe.py:44`); all four re-raise, and `requests.get` runs with default `stream=False`, so a cut-off body cannot be returned as good.
- Application Programming Interface (API) key and request detail redaction: read `congress_gov.py`, `src/collect/runner.py`, and `scripts/check-source-window.py`; `_TimeUp` converts to the fixed string `"congress_gov collection time limit reached"`, non-main-thread `ValueError` contains only Python's standard message, and `X-Api-Key` stays in request headers out of errors, `_health.json`, and console output.
- README and comments: read `README.md:138-144` and code comments in `congress_gov.py:70-94`; they accurately describe the implemented behavior, including the non-main-thread behavior and the Domain Name System (DNS) resolver caveat documented in `_hard_stop`'s docstring.

