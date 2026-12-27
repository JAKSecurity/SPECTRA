"""Shared, read-only coverage assessment for retained source snapshots."""
import json
from datetime import datetime, timezone
from pathlib import Path


def snapshot_time(snapshot):
    return datetime.fromisoformat(snapshot["fetched_at"].replace("Z", "+00:00")).timestamp()


def source_snapshots(month_dir, source, *, exclude=None):
    snapshots = []
    for path in sorted(Path(month_dir).glob("*.json")):
        if path.name.startswith("_") or path == exclude:
            continue
        snapshot = json.loads(path.read_text())
        if snapshot.get("source") == source:
            snapshots.append(snapshot)
    return snapshots


def capture_coverage(month_dir, source, current, start, end, *, current_path=None):
    """Return None for legacy folders, otherwise aggregate boundary and gaps.

    Raw snapshot coverage must stay raw: an aggregate boundary copied into a
    later snapshot would falsely bridge a real rollover gap.
    """
    # WHY: legacy monthly runs never read retained snapshots (ADR 0002).
    if not any(Path(month_dir).glob(f"{source}_capture_*.json")):
        return None
    snapshots = source_snapshots(
        month_dir, source, exclude=Path(current_path) if current_path else None,
    )
    current = dict(current)
    snapshots.append(current)
    if not any(s.get("capture") for s in snapshots):
        return None
    snapshots.sort(key=snapshot_time)
    # WHY: a cut-off page may show the oldest entries and still miss some in between.
    def complete(snapshot):
        return (snapshot.get("window_start_reached") is True and not snapshot.get("problems")
                and not snapshot.get("page_cap_reached"))

    usable = [s for s in snapshots if s.get("status", "ok") in ("ok", "partial")]
    latest_complete = max((snapshot_time(s) for s in usable if complete(s)), default=None)
    problems = []
    notes = []
    for snapshot in snapshots:
        if snapshot is current or not snapshot.get("capture"):
            continue
        reasons = snapshot.get("problems", [])
        if snapshot.get("status") == "unavailable":
            reasons = ["source unavailable"]
        stamp = snapshot_time(snapshot)
        day = datetime.fromtimestamp(stamp, timezone.utc).date().isoformat()
        for reason in reasons:
            # A clean snapshot that reaches the start after this attempt covers
            # the damaged interval. Overlap alone cannot prove what was omitted.
            if latest_complete is not None and latest_complete > stamp:
                notes.append(f"capture {day} (coverage recovered): {reason}")
            else:
                problems.append(f"capture {day}: {reason}")

    ledger_path = Path(month_dir) / "_captures.json"
    ledger = json.loads(ledger_path.read_text()) if ledger_path.exists() else {}
    # A later edit/backfill cannot erase an already observed rollover.
    gaps = list(ledger.get(source, {}).get("gaps", []))
    previous = None
    for snapshot in usable:
        if snapshot.get("problems"):
            continue  # A damaged response cannot establish a rollover.
        entries = {(item.get("id"), item["published"]) for item in snapshot["items"]
                   if start <= item.get("published", "") < end}
        if not entries and snapshot.get("window_start_reached") is None:
            continue  # No dated entry at all: this fetch proves nothing.
        # WHY: compare entries, not dates. Two snapshots can meet on one busy day
        # and share nothing (CISA, 2026-12-15). A snapshot that reaches back past
        # the window start still holds the whole month, so it cannot hide a loss.
        if (previous is not None and not complete(snapshot)
                and not entries & previous["entries"]):
            gap = {"after": previous["newest"],
                   "before": min((day for _, day in entries), default=end)}
            if gap not in gaps:
                gaps.append(gap)
        fetched = datetime.fromtimestamp(snapshot_time(snapshot), timezone.utc).date().isoformat()
        if entries and fetched >= end:
            break  # The month was over: a rerun later on cannot lose any of its entries.
        if entries or previous is None:
            previous = {"entries": entries,
                        "newest": max((day for _, day in entries), default=max(start, fetched))}
    return {
        "window_start_reached": latest_complete is not None,
        "gaps": gaps,
        **({"problems": list(dict.fromkeys(problems))} if problems else {}),
        **({"notes": list(dict.fromkeys(notes))} if notes else {}),
    }


def gap_warning(gaps):
    return "; ".join(f"rollover gap after {g['after']} before {g['before']}" for g in gaps)


def record_coverage(month_dir, source, coverage):
    path = Path(month_dir) / "_captures.json"
    ledger = json.loads(path.read_text()) if path.exists() else {}
    ledger[source] = coverage
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(ledger, indent=2))
    temporary.replace(path)
