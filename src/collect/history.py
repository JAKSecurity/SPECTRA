"""Shared, read-only coverage assessment for retained source snapshots."""
import fcntl
import json
import tempfile
from datetime import datetime, timezone
from pathlib import Path


def snapshot_time(snapshot):
    return datetime.fromisoformat(snapshot["fetched_at"].replace("Z", "+00:00")).timestamp()


def source_snapshots(month_dir, source, *, exclude=None):
    excluded = exclude.resolve() if exclude is not None else None
    capture_prefix = f"{source}_capture_"
    snapshots = []
    unreadable = []
    for path in sorted(Path(month_dir).glob("*.json")):
        if path.name.startswith("_") or (excluded is not None and path.resolve() == excluded):
            continue
        try:
            snapshot = json.loads(path.read_text())
        except (OSError, UnicodeError, json.JSONDecodeError):
            if path.name.startswith(capture_prefix):
                stamp = path.stem.removeprefix(capture_prefix).split("_", 1)[0]
                try:
                    captured = datetime.strptime(stamp, "%Y%m%dT%H%M%S%fZ").replace(tzinfo=timezone.utc)
                except ValueError:
                    captured = None
                unreadable.append(captured)
            continue
        if isinstance(snapshot, dict) and snapshot.get("source") == source:
            snapshots.append(snapshot)
    return snapshots, unreadable


def capture_coverage(month_dir, source, current, start, end, *, current_path=None):
    """Return None for legacy folders, otherwise aggregate boundary and gaps.

    Raw snapshot coverage must stay raw: an aggregate boundary copied into a
    later snapshot would falsely bridge a real rollover gap.
    """
    # WHY: legacy monthly runs never read retained snapshots (ADR 0002).
    if not any(Path(month_dir).glob(f"{source}_capture_*.json")):
        return None
    snapshots, unreadable = source_snapshots(
        month_dir, source, exclude=Path(current_path) if current_path else None,
    )
    current = dict(current)
    snapshots.append(current)
    if not unreadable and not any(s.get("capture") for s in snapshots):
        return None
    # What the publisher's own list added holds only the missing entries, so it says nothing about rollovers; that the
    # whole month was checked against that list, once the month was over, closes every gap below (ADR 0003).
    checked = [s["archive"] for s in snapshots if s.get("archive") and s["archive"]["start"] <= start and s["archive"]["end"] >= end
               and datetime.fromtimestamp(snapshot_time(s), timezone.utc).date().isoformat() >= end]
    snapshots = [s for s in snapshots if not s.get("archive")]
    snapshots.sort(key=snapshot_time)
    # WHY: a cut-off page may show the oldest entries and still miss some in between.
    def complete(snapshot):
        return (snapshot.get("window_start_reached") is True and not snapshot.get("problems")
                and not snapshot.get("page_cap_reached"))

    usable = [s for s in snapshots if s.get("status", "ok") in ("ok", "partial")]
    latest_complete = max((snapshot_time(s) for s in usable if complete(s)), default=None)
    problems = []
    notes = []
    for captured in unreadable:
        if captured is None:
            problems.append("capture date unknown: saved snapshot is unreadable")
        elif latest_complete is not None and latest_complete > captured.timestamp():
            notes.append(f"capture {captured.date()} (coverage recovered): saved snapshot is unreadable")
        else:
            problems.append(f"capture {captured.date()}: saved snapshot is unreadable")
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
    undated = None
    for snapshot in usable:
        if snapshot.get("problems"):
            continue  # A damaged response cannot establish a rollover.
        entries = {(item.get("id"), item["published"]) for item in snapshot["items"]
                   if start <= item.get("published", "") < end}
        fetched = datetime.fromtimestamp(snapshot_time(snapshot), timezone.utc).date().isoformat()
        if not entries and snapshot.get("window_start_reached") is None:
            kind = "capture" if snapshot.get("capture") else "fetch"
            tail = previous["newest"] if previous is not None else start
            undated = f"{kind} {fetched}: no dated entries; coverage after {tail} is unverified"
            continue  # No dated entry at all: this fetch proves nothing.
        is_complete = complete(snapshot)
        overlaps = previous is not None and bool(entries & previous["entries"])
        if not snapshot.get("page_cap_reached") and (is_complete or overlaps):
            undated = None
        # WHY: compare entries, not dates. Two snapshots can meet on one busy day
        # and share nothing (CISA, 2026-12-15). A snapshot that reaches back past
        # the window start still holds the whole month, so it cannot hide a loss.
        if previous is not None and not is_complete and not overlaps:
            gap = {"after": previous["newest"],
                   "before": min((day for _, day in entries), default=end)}
            if gap not in gaps:
                gaps.append(gap)
        if (entries or is_complete) and fetched >= end:
            break  # The month was over: a rerun later on cannot lose any of its entries.
        if entries or previous is None or (is_complete and not previous["entries"]):
            previous = {"entries": entries,
                        "newest": max((day for _, day in entries), default=max(start, fetched))}
    if undated is not None:
        problems.append(undated)
    if checked:
        short = [*([gap_warning(gaps)] if gaps else []), *(["feed did not reach the start of the month"] if latest_complete is None else []), *problems]
        if short:
            added = sum(c["added"] for c in checked)
            notes.append(f"{'; '.join(short)}: made good from the publisher's own list ({added} entries added, {checked[-1]['listed']} listed)")
        return {"window_start_reached": True, "gaps": [], "recovered": gaps, **({"notes": list(dict.fromkeys(notes))} if notes else {})}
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
    # Lock the separate file so replacing the ledger never changes the lock's inode.
    with path.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        ledger = json.loads(path.read_text()) if path.exists() else {}
        gaps = list(ledger.get(source, {}).get("gaps", []))
        gaps.extend(gap for gap in [*coverage["gaps"], *coverage.get("recovered", [])] if gap not in gaps)
        ledger[source] = {"window_start_reached": coverage["window_start_reached"], "gaps": gaps}
        with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, prefix="_captures_",
                                         suffix=".tmp", delete=False) as temporary:
            json.dump(ledger, temporary, indent=2)
        Path(temporary.name).replace(path)
    # The ledger keeps every rollover it saw; one made good since is no longer a gap in the month.
    return [] if "recovered" in coverage else gaps
