import hashlib
import logging
import os
import signal
import time
import unicodedata
from datetime import datetime, timezone, timedelta
from urllib.parse import urlencode

import requests

from .base import BaseFetcher, FetchedItem, FetchResult
from .rss import _strip_html


logger = logging.getLogger(__name__)

# WHY: a page nobody asked for recently takes 17 to 58 seconds, and a month is about 20 pages.
# Three minutes lost the whole source for the January 2027 issue (203).
_RUN_TIMEOUT = 900
_REQUEST_TIMEOUT = 60
_RETRY_DELAYS = (1, 2)

_MEASURE_PATHS = {
    "HR": "house-bill",
    "S": "senate-bill",
    "HRES": "house-resolution",
    "SRES": "senate-resolution",
    "HCONRES": "house-concurrent-resolution",
    "SCONRES": "senate-concurrent-resolution",
    "HJRES": "house-joint-resolution",
    "SJRES": "senate-joint-resolution",
}


def _ordinal(number: int) -> str:
    """Format a congress number with its English ordinal suffix."""
    suffix = (
        "th" if 11 <= number % 100 <= 13
        else {1: "st", 2: "nd", 3: "rd"}.get(number % 10, "th")
    )
    return f"{number}{suffix}"


def _bill_url(congress: int, bill_type: str, number: str) -> str:
    """Construct a congress.gov measure URL, or search for unknown types."""
    path = _MEASURE_PATHS.get(bill_type.upper())
    if path is None:
        # WHY: Guessing a chamber's bill path can link to a different measure (201).
        logger.warning("Unknown Congress.gov measure type %r; falling back to search", bill_type)
        return f"https://www.congress.gov/search?{urlencode({'q': number})}"
    return f"https://www.congress.gov/bill/{_ordinal(congress)}-congress/{path}/{number}"


def _keyring_api_key() -> str:
    """Read the Congress.gov API key from the OS keyring.

    Uses the shared 'ai-assistant' keyring service (the same namespace
    scripts/secret_store.py provisions, so the standard vault tooling manages
    this key). Safe fallback: any failure (keyring missing, no entry, backend
    error) returns "" so collection reports unavailable instead of a verified
    empty month. See docs/plans/2026-10-28-november-collect-rehearsal.md."""
    try:
        import keyring

        return keyring.get_password("ai-assistant", "CONGRESS_GOV_API_KEY") or ""
    except Exception:
        return ""


class _TimeUp(BaseException):
    """Not an Exception, so no handler inside the HTTP library can swallow it."""


def _with_hard_stop(seconds: float, request):
    """Run request(), interrupting it after this many seconds, whatever it is doing.

    WHY: a requests timeout limits each wait for data, not the whole answer, so a
    server that keeps trickling bytes outlasts it (ticket 203). An alarm signal
    interrupts the wait itself. It works only in the main thread, where collection
    runs; elsewhere it raises, and the source reports an error. A name lookup is
    not interrupted, but the system resolver limits that itself.
    """
    armed = True

    def stop(signum, frame):
        if armed:
            raise _TimeUp

    previous = signal.signal(signal.SIGALRM, stop)
    # WHY: two layers. An alarm that lands as the request ends can break into the
    # inner cleanup; the outer one still disarms the timer and restores the handler.
    # A context manager would have moments when neither has run.
    try:
        try:
            # Repeat each second, in case one lands where Python discards exceptions.
            signal.setitimer(signal.ITIMER_REAL, seconds, 1)
            return request()
        finally:
            armed = False
    finally:
        armed = False
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def _request_page(params: dict, api_key: str, deadline: float) -> requests.Response:
    for delay in (*_RETRY_DELAYS, None):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise RuntimeError("congress_gov collection time limit reached")
        try:
            response = _with_hard_stop(remaining, lambda: requests.get(
                "https://api.congress.gov/v3/bill", params=params,
                headers={"X-Api-Key": api_key}, timeout=min(_REQUEST_TIMEOUT, remaining),
            ))
        except _TimeUp:
            raise RuntimeError("congress_gov collection time limit reached") from None
        except (requests.ConnectionError, requests.Timeout, requests.exceptions.ChunkedEncodingError):
            error = "congress_gov request failed"
        except requests.RequestException:
            # WHY: the runner persists exception text; request details are private.
            raise RuntimeError("congress_gov request failed") from None
        else:
            if time.monotonic() >= deadline:
                raise RuntimeError("congress_gov collection time limit reached")
            status = response.status_code
            if status == 200:
                return response
            error = f"congress_gov API error: HTTP {status}"
            if status not in (408, 429) and not 500 <= status < 600:
                raise RuntimeError(error)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise RuntimeError("congress_gov collection time limit reached")
        if delay is None:
            raise RuntimeError(error)
        if remaining <= delay:
            raise RuntimeError("congress_gov collection time limit reached")
        time.sleep(delay)


class CongressGovFetcher(BaseFetcher):
    def fetch(self) -> FetchResult:
        api_key = (
            self.config.get("api_key")
            or os.environ.get("CONGRESS_GOV_API_KEY", "")
            or _keyring_api_key()
        )
        terms = self.config.get("search_terms", self.config.get("search_term", "cybersecurity"))
        if isinstance(terms, str):  # Backward-compatible with existing source configs.
            terms = [terms]
        terms = [term.strip().casefold() for term in terms if term.strip()]
        if not terms:
            raise ValueError("congress_gov requires at least one search term")
        max_pages = int(self.config.get("max_pages", 40))
        if not 1 <= max_pages <= 40:
            raise ValueError("congress_gov max_pages must be between 1 and 40")
        days_back = self.config.get("days_back", 30)
        category_hint = self.config.get("category_hint", "legislative")

        if not api_key:
            return FetchResult(
                source=self.name,
                fetched_at=datetime.now(timezone.utc).isoformat(),
                items=[],
                status="unavailable",
            )

        # WHY: the 2026-10-28 workshop audit found InvalidHeader can expose keys.
        if api_key != api_key.strip() or any(
            unicodedata.category(char) == "Cc" for char in api_key
        ):
            raise ValueError("Congress.gov API key is malformed")

        now = datetime.now(timezone.utc)
        start_date = self.config.get("start_date") or (now - timedelta(days=days_back)).date().isoformat()
        end_date = self.config.get("end_date") or (now + timedelta(days=1)).date().isoformat()

        # WHY: /bill has no keyword query parameter, and its date parameters filter
        # updates, not legislative action dates. Filter relevance/actions locally (004).
        # https://api.congress.gov/ and LibraryOfCongress/api.congress.gov Documentation/BillEndpoint.md
        bills = []
        seen = set()
        pages_fetched = 0
        problems = []
        window_start_reached = None
        deadline = time.monotonic() + _RUN_TIMEOUT
        for page in range(max_pages):
            resp = _request_page({
                "format": "json",
                "limit": 250,
                "offset": page * 250,
                "fromDateTime": f"{start_date}T00:00:00Z",
                "toDateTime": f"{end_date}T00:00:00Z",
            }, api_key, deadline)
            try:
                data = resp.json()
            except ValueError:
                raise RuntimeError("congress_gov returned invalid JSON") from None
            # WHY: an error body served with HTTP 200 looked like an empty last page.
            if not isinstance(data, dict) or not isinstance(data.get("bills"), list):
                if pages_fetched:  # Keep the good pages; say the rest is missing.
                    problems.append(f"page {page + 1} has no bill list")
                    break
                raise RuntimeError("congress_gov response has no bill list")
            pages_fetched += 1
            for bill in data["bills"]:
                # Update bounds do not bound action dates; only an observed older
                # action proves this boundary (even on a nonmatching bill).
                action_date = bill.get("latestAction", {}).get("actionDate", "")
                try:
                    datetime.strptime(action_date, "%Y-%m-%d")
                except (ValueError, TypeError):
                    pass
                else:
                    if action_date < start_date:
                        window_start_reached = True
                identity = (bill.get("congress"), bill.get("type"), bill.get("number"))
                if identity not in seen:
                    seen.add(identity)
                    bills.append(bill)
            # Do not follow the supplied URL: it can contain an API key. Build our
            # own offsets with header authentication and exhaust the update window.
            pagination = data.get("pagination", {})
            if not pagination.get("next"):
                if isinstance(pagination.get("count"), int) and len(seen) < pagination["count"]:
                    problems.append(f"received {len(seen)} of {pagination['count']} bills")
                break
        else:
            raise RuntimeError("congress_gov page limit reached; report window incomplete")

        items = []
        for bill in bills:
            bill_type = bill.get("type", "HR")
            number = str(bill.get("number", ""))
            congress = bill.get("congress", 119)
            title = _strip_html(bill.get("title", ""))
            bill_id = f"{bill_type}{number}-{congress}"
            item_id = hashlib.sha256(bill_id.encode()).hexdigest()[:16]

            latest_action = bill.get("latestAction", {})
            action_text = latest_action.get("text", "")
            action_date = latest_action.get("actionDate", "")
            if not any(term in f"{title} {action_text}".casefold() for term in terms):
                continue
            try:
                datetime.strptime(action_date, "%Y-%m-%d")
            except (ValueError, TypeError):
                continue
            if action_date < start_date:
                continue
            if action_date >= end_date:
                continue
            summary = f"{bill_type} {number}: {title}"
            if action_text:
                summary += f" Latest action ({action_date}): {action_text}"

            url = _bill_url(congress, bill_type, number)

            items.append(
                FetchedItem(
                    id=item_id,
                    title=f"{bill_type} {number} - {title}",
                    url=url,
                    published=action_date,
                    summary=summary,
                    category_hint=category_hint,
                )
            )

        return FetchResult(
            source=self.name,
            fetched_at=datetime.now(timezone.utc).isoformat(),
            items=items,
            pages_fetched=pages_fetched,
            # A remaining next page at the cap still raises above; no result returns.
            page_cap_reached=False,
            window_start_reached=window_start_reached,
            problems=problems,
        )
