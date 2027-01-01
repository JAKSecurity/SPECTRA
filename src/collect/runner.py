import argparse
import fcntl
import json
import os
import re
import tempfile
import time
from datetime import date, datetime, timezone

import yaml

from .archive import missing_entries
from .fetchers import get_fetcher
from .fetchers.base import BaseFetcher, FetchResult
from .history import capture_coverage, gap_warning, record_coverage, source_snapshots


def load_config(config_path: str) -> dict:
    with open(config_path) as f:
        return yaml.safe_load(f)


def _configured_secrets(config: dict) -> set[str]:
    """Collect nonempty credential values without changing source configuration."""
    secrets = set()
    for name, value in config.items():
        if isinstance(value, dict):
            secrets.update(_configured_secrets(value))
        elif isinstance(value, str) and value and name.lower() in {
            "api_key", "x-api-key", "token", "api_token", "access_token",
            "password", "secret", "client_secret", "authorization",
        }:
            secrets.add(value)
    return secrets


def report_window(report_month: str) -> tuple[str, str]:
    """Return the previous calendar month's inclusive/exclusive date window."""
    report_year, report_month_number = map(int, report_month.split("-"))
    report_start = date(report_year, report_month_number, 1)
    if report_month_number == 1:
        content_start = date(report_year - 1, 12, 1)
    else:
        content_start = date(report_year, report_month_number - 1, 1)
    return content_start.isoformat(), report_start.isoformat()


def _fetch(fetcher, core: bool):
    if core:
        # WHY: a transient CISA feed failure must not erase a monthly source (003).
        try:
            result = fetcher.fetch()
            if result.status == "unavailable" or result.items:
                return result
        except Exception:
            pass
        time.sleep(1)
    return fetcher.fetch()


def _captured_source(month_dir, name, source_config, current, problems, path, start, end, *, capture=False):
    """Judge a captured source on all its captures: (status, coverage, problems, notes).

    When the month is over and still short, the publisher's own list fills it in (ADR 0003).
    """
    notes = list(current.get("notes", []))

    def judge():
        coverage = capture_coverage(month_dir, name, dict(current, capture=capture), start, end, current_path=path) or {}
        if not coverage or current["status"] not in ("ok", "partial"):
            return coverage, current["status"]
        coverage["gaps"] = record_coverage(month_dir, name, {
            key: coverage[key] for key in ("window_start_reached", "gaps", "recovered") if key in coverage
        })
        whole = coverage["window_start_reached"] and not (coverage["gaps"] or problems or coverage.get("problems"))
        return coverage, "ok" if whole else "partial"

    coverage, status = judge()
    over = datetime.now(timezone.utc).date().isoformat() >= end
    if status == "partial" and not capture and over and source_config.get("archive"):
        try:
            snapshots, _ = source_snapshots(month_dir, name)
            have = {item["url"] for snapshot in snapshots for item in snapshot["items"] if start <= item["published"] < end}
            items, listed = missing_entries(source_config["archive"], start, end, have, source_config.get("category_hint", "news"))
            _Archive(name, source_config).save(FetchResult(
                name, datetime.now(timezone.utc).isoformat(), items,
                archive={"start": start, "end": end, "listed": listed, "added": len(items)},
            ), month_dir, capture=True)
            coverage, status = judge()
        except Exception as error:
            # The month stays partial, and the issue says so.
            notes.append(f"the publisher's own list could not fill the gap ({type(error).__name__})")
    return status, coverage, [*problems, *coverage.get("problems", [])], [*notes, *coverage.get("notes", [])]


class _Archive(BaseFetcher):
    """Only to publish a file the way a capture does."""

    def fetch(self):
        raise NotImplementedError


def run_collect(
    config_path: str,
    output_base: str = "data/sources",
    report_month: str | None = None,
    *, capture: bool = False,
) -> list:
    """Run all enabled fetchers and write JSON output."""
    config = load_config(config_path)
    secrets = _configured_secrets(config)
    environment_key = os.environ.get("CONGRESS_GOV_API_KEY")
    if environment_key:
        secrets.add(environment_key)
    secret_pattern = (
        re.compile("|".join(re.escape(value) for value in sorted(secrets, key=len, reverse=True)))
        if secrets else None
    )

    def redact(error):
        message = str(error)
        return secret_pattern.sub("[REDACTED]", message) if secret_pattern is not None else message

    report_month = report_month or datetime.now(timezone.utc).strftime("%Y-%m")
    start_date, end_date = report_window(report_month)
    month_dir = os.path.join(output_base, report_month)
    os.makedirs(month_dir, exist_ok=True)

    results = []
    for name, source_config in config["sources"].items():
        if not source_config.get("enabled", True) or (capture and not source_config.get("capture")):
            continue
        try:
            windowed_config = dict(source_config)
            windowed_config["start_date"] = start_date
            windowed_config["end_date"] = end_date
            fetcher = get_fetcher(name, windowed_config)
            fetch_error = None
            try:
                result = _fetch(fetcher, source_config.get("core", False))
            except Exception as error:
                if not source_config.get("capture"):
                    raise
                # A failed capture has no entries, but its dated diagnostic must
                # survive later runs replacing the issue's health file.
                fetch_error = redact(error)
                result = FetchResult(name, datetime.now(timezone.utc).isoformat(), [],
                                     status="error", problems=[f"fetch failed ({type(error).__name__})"])
            status = result.status
            if status == "ok" and (
                result.page_cap_reached or result.window_start_reached is False or result.problems
            ):
                status = "partial"
            result.status = status
            filepath = None
            if capture:
                filepath = fetcher.save(result, month_dir, capture=True)
            elif status != "error":
                filepath = fetcher.save(result, month_dir)
            coverage = {}
            problems = [] if status == "error" else result.problems
            notes = result.notes
            if source_config.get("capture"):
                status, coverage, problems, notes = _captured_source(
                    month_dir, name, source_config, result.to_dict(), problems, filepath,
                    start_date, end_date, capture=capture,
                )
                if coverage.get("gaps") and status in ("ok", "partial"):
                    print(f"WARNING {name}: {gap_warning(coverage['gaps'])}")
            results.append(
                {
                    "source": name,
                    "status": status,
                    **({"error": fetch_error} if status == "error" else {
                        "items": None if status == "unavailable" else len(result.items),
                        "file": filepath,
                    }),
                    "pages_fetched": result.pages_fetched,
                    "page_cap_reached": result.page_cap_reached,
                    "window_start_reached": (coverage["window_start_reached"]
                                             if coverage and status in ("ok", "partial")
                                             else result.window_start_reached),
                    **({"gaps": coverage["gaps"]} if coverage and (
                        status in ("ok", "partial") or coverage["gaps"]
                    ) else {}),
                    **({"problems": problems} if problems else {}),
                    **({"notes": notes} if notes else {}),
                }
            )
        except Exception as e:
            # WHY: the 2026-10-28 workshop audit found exception text leaks keys
            # into results, health warnings and console output. Preserve diagnostics.
            results.append({
                "source": name, "status": "error", "error": redact(e),
                "pages_fetched": None, "page_cap_reached": None,
                "window_start_reached": None,
            })

    # Write health report
    _write_health_report(results, month_dir, report_month, start_date, end_date, capture=capture)

    return results


def repair_month(config_path: str, output_base: str, report_month: str) -> list:
    """Fill a finished month's short sources from the publishers' lists, without fetching the feeds again.

    WHY: a feed has moved on by then, and collecting again would lose what its last fetch still held.
    """
    sources = load_config(config_path)["sources"]
    start, end = report_window(report_month)
    month_dir = os.path.join(output_base, report_month)
    with open(os.path.join(month_dir, "_health.json")) as f:
        results = json.load(f)["sources"]
    for entry in results:
        config = sources.get(entry["source"], {})
        if entry["status"] != "partial" or not (config.get("capture") and config.get("archive")):
            continue
        path = os.path.join(month_dir, os.path.basename(entry["file"]))
        with open(path) as f:
            snapshot = json.load(f)
        status, coverage, problems, notes = _captured_source(
            month_dir, entry["source"], config, snapshot, snapshot.get("problems", []), path, start, end)
        entry.update(status=status, window_start_reached=coverage.get("window_start_reached", entry["window_start_reached"]),
                     gaps=coverage.get("gaps", []), problems=problems, notes=notes)
        for key in ("problems", "notes"):
            if not entry[key]:
                del entry[key]
    _write_health_report(results, month_dir, report_month, start, end)
    return results


def _write_health_report(
    results: list,
    month_dir: str,
    report_month: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    *,
    capture: bool = False,
):
    """Save a health report JSON summarizing source fetch results."""
    # WHY: partial coverage still collected usable items; preserve transport totals.
    ok = [r for r in results if r["status"] in ("ok", "partial")]
    partial = [r for r in results if r["status"] == "partial"]
    unavailable = [r for r in results if r["status"] == "unavailable"]
    errors = [r for r in results if r["status"] == "error"]
    empty = [r for r in ok if r["items"] == 0]

    report = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "report_month": report_month,
        **({"capture": True} if capture else {}),
        "content_window": {"start": start_date, "end_exclusive": end_date},
        "summary": {
            "total_sources": len(results),
            "succeeded": len(ok),
            "failed": len(errors),
            "empty": len(empty),
            "total_items": sum(r["items"] for r in ok),
            "partial": len(partial),
            "unavailable": len(unavailable),
        },
        "sources": results,
    }

    if errors:
        report["warnings"] = [
            f"{r['source']}: {r['error']}" for r in errors
        ]
    if empty:
        report["warnings"] = report.get("warnings", []) + [
            f"{r['source']}: returned 0 items (feed may be stale or broken)"
            for r in empty
        ]
    if partial:
        report["warnings"] = report.get("warnings", []) + [
            f"{r['source']}: partial coverage" + (
                "; " + "; ".join(details) if (details := [
                    *([gap_warning(r["gaps"])] if r.get("gaps") else []), *r.get("problems", [])
                ]) else " (page cap reached or window start not reached)")
            for r in partial
        ]
    diagnostics = [f"{r['source']}: {note}" for r in results for note in r.get("notes", [])]
    diagnostics += [f"{r['source']}: {problem}" for r in errors + unavailable
                    for problem in r.get("problems", [])]
    diagnostics += [f"{r['source']}: {gap_warning(r['gaps'])}" for r in errors + unavailable
                    if r.get("gaps")]
    if diagnostics:
        report.setdefault("warnings", []).extend(diagnostics)
    if unavailable:
        report["warnings"] = report.get("warnings", []) + [
            f"{r['source']}: unavailable; item count unknown (not a verified zero)"
            for r in unavailable
        ]

    with tempfile.NamedTemporaryFile(mode="w", dir=month_dir, prefix="_health_",
                                     suffix=".tmp", delete=False) as f:
        json.dump(report, f, indent=2)
    report_path = os.path.join(month_dir, "_health.json")
    lock = os.open(month_dir, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if capture and os.path.exists(report_path):
            with open(report_path) as existing:
                try:
                    capture_health = json.load(existing).get("capture") is True
                except (AttributeError, UnicodeError, json.JSONDecodeError):
                    capture_health = False
            # A late local capture can target the same issue as the UTC monthly run.
            if not capture_health:
                report_path = os.path.join(month_dir, "_capture_health.json")
        os.replace(f.name, report_path)
    finally:
        os.close(lock)

    return report_path


def main():
    parser = argparse.ArgumentParser(description="Collect SPECTRA source material")
    parser.add_argument("config_path", nargs="?", default="src/collect/config.yaml")
    parser.add_argument("output_base", nargs="?", default="data/sources")
    parser.add_argument(
        "--report-month",
        help="Issue month in YYYY-MM form; source window is the previous calendar month",
    )
    args = parser.parse_args()

    report_month = args.report_month or datetime.now(timezone.utc).strftime("%Y-%m")
    start_date, end_date = report_window(report_month)
    print(f"SPECTRA Collect - report {report_month}, content {start_date} through {end_date} (exclusive)")
    print(f"Fetching sources from {args.config_path}")
    results = run_collect(args.config_path, args.output_base, report_month=report_month)

    for r in results:
        if r["status"] in ("ok", "partial"):
            print(f"  {r['status'].upper()}  {r['source']}: {r['items']} items -> {r['file']}")
        elif r["status"] == "unavailable":
            print(f"  UNAVAILABLE {r['source']}: unknown items (not a verified zero)")
        else:
            print(f"  ERR {r['source']}: {r['error']}")

    ok_count = sum(1 for r in results if r["status"] in ("ok", "partial"))
    err_count = sum(1 for r in results if r["status"] == "error")
    partial_count = sum(1 for r in results if r["status"] == "partial")
    unavailable_count = sum(1 for r in results if r["status"] == "unavailable")
    total_items = sum(r["items"] for r in results if r["status"] in ("ok", "partial"))
    print(f"\nDone: {ok_count} succeeded ({partial_count} partial), {err_count} failed, "
          f"{unavailable_count} unavailable, {total_items} total items")

    # Report empty sources as warnings
    empty = [r for r in results if r["status"] in ("ok", "partial") and r["items"] == 0]
    if empty:
        print("\nWarnings:")
        for r in empty:
            print(f"  {r['source']}: returned 0 items (feed may be stale)")


if __name__ == "__main__":
    main()
