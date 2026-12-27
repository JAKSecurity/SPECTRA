import hashlib
import logging
import re
from datetime import datetime, timezone
from html import unescape
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit
from xml.sax import SAXException

import requests
import feedparser as _feedparser

from .base import BaseFetcher, FetchedItem, FetchResult

USER_AGENT = "SPECTRA-monthly-report/1.0 (+https://github.com/JAKSecurity/SPECTRA)"
logger = logging.getLogger(__name__)


def _page_url(url: str, page: int) -> str:
    parts = urlsplit(url)
    query = [(key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True)
             if key != "paged"]
    query.append(("paged", str(page)))
    return urlunsplit(parts._replace(query=urlencode(query)))


def _strip_html(text: str) -> str:
    """Remove HTML tags and decode entities from RSS summary text."""
    text = re.sub(r"<[^>]+>", " ", text)
    text = unescape(text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


class _FeedparserProxy:
    """Thin proxy around feedparser so tests can patch rss.feedparser.parse
    independently of the global feedparser module."""

    def parse(self, url_or_string: str):
        # requests follows redirects and bounds network waits; parse the response body.
        response = requests.get(url_or_string, headers={"User-Agent": USER_AGENT}, timeout=30)
        response.raise_for_status()
        # Relative links resolve against the address after any redirect.
        return _feedparser.parse(response.content, response_headers={"content-location": response.url})


feedparser = _FeedparserProxy()


class RSSFetcher(BaseFetcher):
    def fetch(self) -> FetchResult:
        url = self.config["url"]
        category_hint = self.config.get("category_hint", "news")

        paged = self.config.get("paged", False)
        max_pages = max(1, min(10, int(self.config.get("max_pages", 1)))) if paged else 1
        start_date = self.config.get("start_date")
        end_date = self.config.get("end_date")
        items = []
        seen = set()
        pages_fetched = 0
        page_cap_reached = False
        window_start_reached = None
        problems = []
        undated = 0
        for page in range(1, max_pages + 1):
            try:
                feed = feedparser.parse(url if page == 1 else _page_url(url, page))
            except requests.HTTPError as exc:
                if paged and page > 1 and exc.response is not None and exc.response.status_code == 404:
                    break
                raise
            # WHY: an error page or cut-off feed served with HTTP 200 parses into few or
            # no entries without an exception, and looked like a quiet month.
            if getattr(feed, "version", None) == "":
                if page == 1:
                    raise ValueError("response is not an RSS or Atom feed")
                problems.append(f"page {page} is not a feed")
                break
            if isinstance(getattr(feed, "bozo_exception", None), SAXException):
                problems.append(f"page {page} is malformed or cut off")
            # Count parsed pages, including an empty terminal page, but not a 404.
            pages_fetched += 1
            if not feed.entries:
                break
            dates = []
            for entry in feed.entries:
                published = ""
                if hasattr(entry, "published_parsed") and entry.published_parsed:
                    published = datetime(*entry.published_parsed[:6]).strftime("%Y-%m-%d")
                elif str(getattr(feed, "version", "")).startswith(("atom", "rss10")) and entry.get("updated_parsed"):
                    # WHY: Atom, and RSS 1.0 (dc:date), only. Dark Reading's RSS 2.0 puts an event's date in "updated".
                    published = datetime(*entry.updated_parsed[:6]).strftime("%Y-%m-%d")
                dates.append(published)
                if start_date and published:
                    window_start_reached = bool(window_start_reached or published < start_date)
                if (start_date or end_date) and not published:
                    undated += 1
                if start_date and (not published or published < start_date):
                    continue
                if end_date and (not published or published >= end_date):
                    continue
                item = self._item(entry, published, category_hint, url)
                if paged and item.id in seen:
                    continue
                seen.add(item.id)
                items.append(item)
            # WHY: undated entries cannot prove that a whole page predates the window.
            if start_date and all(date and date < start_date for date in dates):
                break
            if paged and page == max_pages:
                page_cap_reached = True
                logger.warning("Feed %s reached page cap (%d); coverage may be incomplete",
                               self.name, max_pages)

        return FetchResult(
            source=self.name,
            fetched_at=datetime.now(timezone.utc).isoformat(),
            items=items,
            pages_fetched=pages_fetched,
            page_cap_reached=page_cap_reached,
            window_start_reached=window_start_reached,
            problems=problems,
            notes=([f"{undated} entries without a publication date left out"] if undated else []),
        )

    @staticmethod
    def _item(entry, published: str, category_hint: str, base_url: str) -> FetchedItem:
        link = entry.get("link", "")
        if link:
            link = urljoin(base_url, link)
        # WHY: landing pages can host distinct entries; feed IDs are not reader URLs.
        identity = (entry.get("id") or "").strip() or (entry.get("guid") or "").strip()
        if not identity:
            # Without a feed ID, a shared link alone would merge distinct entries.
            identity = "\n".join((link, _strip_html(entry.get("title", "")), published))
        item_id = hashlib.sha256(identity.encode()).hexdigest()[:16]

        return FetchedItem(
            id=item_id,
            title=_strip_html(entry.get("title", "")),
            url=link,
            published=published,
            summary=_strip_html(entry.get("summary", "")),
            category_hint=category_hint,
        )
