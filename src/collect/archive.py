"""Find what a short feed dropped, in the publisher's own lists (docs/adr/0003-fill-feed-gaps-from-the-publisher.md).

A feed keeps its newest 20 or 30 entries, so a burst between two captures is gone from it for good. The entries are still on the
publisher's site. Each reader below returns every entry of the month that belongs in the feed; `missing_entries` compares that
with what the captures hold. WHY the comparison both ways: a list that no longer matches the feed (a new page layout, another
numbering) must fail loudly, not certify a month it did not see.
"""
import hashlib
import re
import time
from datetime import date, timedelta
from html import unescape

import requests

from .fetchers.base import FetchedItem
from .fetchers.rss import USER_AGENT, _strip_html

CISA_LIST = "https://www.cisa.gov/news-events/cybersecurity-advisories"
CISA_CRAWL_DELAY = 60  # seconds, from https://www.cisa.gov/robots.txt
CISA_MAX_PAGES = 12
CSAF = "https://raw.githubusercontent.com/cisagov/CSAF/develop/csaf_files/OT/white/"
GOOGLE_SITEMAP = "https://blog.google/en-us/sitemap.xml"


def _get(session, url):
    # WHY once more: about 150 pages are read for Google, and one dropped connection would leave the whole month short.
    for last in (False, True):
        try:
            response = session.get(url, headers={"User-Agent": USER_AGENT}, timeout=60)
            if response.status_code < 500 or last:
                response.raise_for_status()
                return response
        except (requests.ConnectionError, requests.Timeout):
            if last:
                raise
        time.sleep(2)


def _clean(url):
    return url.split("?", 1)[0].split("#", 1)[0].rstrip("/")


def _item(url, title, published, summary, category_hint):
    # The address, as Google's own feed does; CISA's feed numbers its entries, and preparation then compares addresses.
    return FetchedItem(id=hashlib.sha256(url.encode()).hexdigest()[:16], title=title, url=url, published=published,
                       summary=summary, category_hint=category_hint)


def _cisa_ics(session, start, end, have, category_hint):
    """Industrial and medical advisories, from CISA's machine-readable index. The number holds the release day: ICSA-26-349-07 is day 349 of 2026."""
    found = {}
    for entry in _get(session, CSAF + "cisa-csaf-ot-feed-tlp-white.json").json()["feed"]["entry"]:
        number = re.fullmatch(r"(ICSM?A)-(\d\d)-(\d{3})-\d+", entry["id"], re.I)
        if not number:
            continue
        year = 2000 + int(number[2])
        published = (date(year, 1, 1) + timedelta(days=int(number[3]) - 1)).isoformat()
        if not start <= published < end:
            continue
        name = entry["id"].lower()
        kind = "ics-medical-advisories" if name.startswith("icsma") else "ics-advisories"
        url = f"https://www.cisa.gov/news-events/{kind}/{name}"
        summary = ""
        if _clean(url) not in have:
            document = _get(session, f"{CSAF}{year}/{name}.json").json()["document"]
            summary = next((_strip_html(note["text"]) for note in document.get("notes", []) if note.get("category") == "summary"), "")
        found[_clean(url)] = _item(url, _strip_html(entry["title"]), published, summary, category_hint)
    if not found:
        raise ValueError("no advisory of this month in CISA's index")
    return found


def _cisa_listing(session, start, end, category_hint):
    """Alerts, advisories and resources, from the public list, newest first."""
    found = {}
    for page in range(CISA_MAX_PAGES):
        if page:
            time.sleep(CISA_CRAWL_DELAY)
        text = _get(session, CISA_LIST + (f"?page={page}" if page else "")).text
        dates = []
        for card in re.findall(r"<article\b.*?</article>", text, re.S):
            day = re.search(r'<time[^>]*datetime="(\d{4}-\d\d-\d\d)', card)
            link = re.search(r'<h3[^>]*>.*?<a[^>]*href="([^"]+)"[^>]*>(.*?)</a>', card, re.S)
            if not day or not link:
                continue
            dates.append(day[1])
            url = unescape(link[1])
            url = "https://www.cisa.gov" + url if url.startswith("/") else url
            if start <= day[1] < end:
                found[_clean(url)] = _item(url, _strip_html(link[2]), day[1], "", category_hint)
        if not dates:
            raise ValueError("no dated entries on CISA's advisory list")
        if min(dates) < start:
            return found
    raise ValueError("CISA's advisory list did not reach the start of the month")


def read_cisa(session, start, end, have, category_hint):
    return {**_cisa_listing(session, start, end, category_hint), **_cisa_ics(session, start, end, have, category_hint)}


def read_google_ai(session, start, end, have, category_hint):
    """Posts tagged AI, which is what blog.google/technology/ai/rss/ holds. A page changed since the start of the month may be one."""
    pages = re.findall(r"<url>\s*<loc>([^<]+)</loc>(?:(?!</url>).)*?<lastmod>([^<]+)</lastmod>", _get(session, GOOGLE_SITEMAP).text, re.S)
    if not pages:
        raise ValueError("Google's sitemap has no dated pages")
    found = {}
    for url, changed in pages:
        if changed[:10] < start or "/authors/" in url:
            continue
        try:
            text = _get(session, unescape(url)).text
        except requests.HTTPError as error:
            if error.response is not None and error.response.status_code == 404:
                continue  # Taken down since the sitemap was written.
            raise
        meta = {name: unescape(value) for name, value in
                re.findall(r'<meta\s+(?:name|property)="([^"]+)"\s+content="([^"]*)"', text)}
        published = meta.get("article:published_time", "")[:10]
        if start <= published < end and "AI" in meta.get("tags", "").split(","):
            found[_clean(url)] = _item(unescape(url), _strip_html(meta.get("og:title", "")), published,
                                       _strip_html(meta.get("og:description", "")), category_hint)
    return found


READERS = {"cisa": read_cisa, "google_ai": read_google_ai}


def missing_entries(reader, start, end, have, category_hint="news"):
    """(entries the captures lack, number the publisher lists). `have` is every address captured for the month.

    Raises when the publisher's list and the captures disagree by more than a stray renamed page.
    """
    have = {_clean(url) for url in have}
    with requests.Session() as session:
        listed = READERS[reader](session, start, end, have, category_hint)
    strange = have - listed.keys()
    if len(strange) > max(1, len(have) // 20):
        raise ValueError(f"the publisher's list lacks {len(strange)} of {len(have)} captured entries")
    return [listed[url] for url in sorted(listed.keys() - have, key=lambda u: (listed[u].published, u))], len(listed)
