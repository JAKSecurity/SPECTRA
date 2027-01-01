"""A feed's rollover gaps are filled from the publisher's own list, and only when that list can be trusted (205)."""
import json
from datetime import datetime, timezone
from unittest.mock import patch

import pytest
import requests

from src.collect import archive
from src.collect.fetchers.base import FetchedItem
from src.collect.runner import repair_month, run_collect
from src.curate.curate import prep_items
from src.curate.draft import coverage_note
from tests.collect.test_capture import capture, config, feed_response  # noqa: F401 (config is a fixture)

START, END = "2026-12-01", "2027-01-01"
ICS = "https://www.cisa.gov/news-events/ics-advisories/"


class Site:
    """Answers from a table of addresses; anything else is a 404."""

    def __init__(self, pages):
        self.pages, self.asked = pages, []

    def __enter__(self): return self
    def __exit__(self, *_): return False

    def get(self, url, headers, timeout):
        assert "SPECTRA" in headers["User-Agent"]
        self.asked.append(url)
        reply = requests.Response()
        body = self.pages.get(url)
        reply.status_code = 404 if body is None else 200
        reply._content = (body if isinstance(body, str) else json.dumps(body)).encode()
        reply.encoding = "utf-8"
        return reply


def card(day, path, title):
    return (f'<article class="c-teaser"><time datetime="{day}T12:00:00Z">x</time><h3 class="t"> <a href="{path}" target="_self">'
            f' <span>{title}</span> </a></h3></article>')


def cisa_site(**changes):
    index = {"feed": {"entry": [dict(id=number, title=title) for number, title in (
        ("ICSA-26-349-01", "Malcolm"), ("ICSA-26-349-02", "Works3"), ("ICSMA-26-351-01", "DCMTK"),
        ("ICSA-26-334-01", "November"), ("ICSA-27-001-01", "January"), ("VA-26-349-01", "Not in the feed"))]}}
    pages = {
        archive.CSAF + "cisa-csaf-ot-feed-tlp-white.json": index,
        archive.CSAF + "2026/icsa-26-349-01.json": {"document": {"notes": [
            {"category": "other", "text": "Worldwide"}, {"category": "summary", "text": "A tool &amp; its flaw."}]}},
        archive.CISA_LIST: card("2026-12-30", "/news-events/alerts/2026/12/30/kev", "Adds &amp; lists"),
        archive.CISA_LIST + "?page=1": card("2026-12-02", "/resources-tools/resources/guide", "Guide") + card("2026-11-30", "/old", "Old"),
    }
    return Site({**pages, **changes})


def missing(site, reader, have):
    with patch("src.collect.archive.requests.Session", return_value=site), patch("src.collect.archive.time.sleep") as sleep:
        return (*archive.missing_entries(reader, START, END, have), sleep)


def test_cisa_lists_what_the_feed_dropped_and_waits_as_its_robots_file_asks():
    have = [ICS + "icsa-26-349-02", "https://www.cisa.gov/news-events/ics-medical-advisories/icsma-26-351-01",
            "https://www.cisa.gov/resources-tools/resources/guide"]
    site = cisa_site()
    items, listed, sleep = missing(site, "cisa", have)
    assert [(i.published, i.title, i.summary, i.url) for i in items] == [
        ("2026-12-15", "Malcolm", "A tool & its flaw.", ICS + "icsa-26-349-01"),
        ("2026-12-30", "Adds & lists", "", "https://www.cisa.gov/news-events/alerts/2026/12/30/kev")]
    assert listed == 5
    sleep.assert_called_once_with(60)
    assert not any("349-02.json" in url for url in site.asked)  # nothing is asked about an entry we hold


@pytest.mark.parametrize("site,have,reason", [
    (cisa_site(**{archive.CISA_LIST: "<html>new layout</html>"}), [], "no dated entries"),
    (cisa_site(), [ICS + "icsa-26-349-02", "https://www.cisa.gov/news-events/ics-medical-advisories/icsma-26-351-01",
                   *(f"https://www.cisa.gov/news-events/alerts/{n}" for n in range(4))], "lacks 4 of 6"),
    (cisa_site(**{archive.CSAF + "cisa-csaf-ot-feed-tlp-white.json": {"feed": {"entry": []}}}), [], "no advisory"),
])
def test_a_list_that_no_longer_fits_the_feed_is_refused(site, have, reason):
    with pytest.raises(ValueError, match=reason):
        missing(site, "cisa", have)


def test_google_posts_count_when_tagged_ai_and_published_in_the_month():
    blog = "https://blog.google/"
    def post(tags, day): return (f'<meta name="tags" content="{tags}" /><meta property="article:published_time" content="{day}" />'
                                 '<meta property="og:title" content="Gemini &amp; you" /><meta property="og:description" content="New." />')
    rows = {"a/held/": "2026-12-09", "a/lost/": "2026-12-20", "a/edited-old/": "2026-12-05", "a/search/": "2026-12-03",
            "a/too-old/": "2026-11-20", "a/taken-down/": "2026-12-04", "authors/someone/": "2026-12-09"}
    site = Site({archive.GOOGLE_SITEMAP: "".join(f"<url><loc>{blog}{u}</loc><lastmod>{d}</lastmod></url>" for u, d in rows.items()),
                 blog + "a/held/": post("AI,Search", "2026-12-08"), blog + "a/lost/": post("Gemini App,AI", "2026-12-03"),
                 blog + "a/edited-old/": post("AI", "2026-10-02"), blog + "a/search/": post("Search,AI Mode", "2026-12-03")})
    items, listed, _ = missing(site, "google_ai", [blog + "a/held/?utm_source=x"])
    assert [(i.published, i.title, i.summary, i.url) for i in items] == [("2026-12-03", "Gemini & you", "New.", blog + "a/lost/")]
    assert listed == 2
    assert blog + "a/too-old/" not in site.asked and blog + "authors/someone/" not in site.asked


def test_one_dropped_connection_is_tried_again():
    site = cisa_site()
    answer, failed = site.get, []
    def get(url, **kwargs):
        if not failed:
            failed.append(url)
            raise requests.ConnectionError
        return answer(url, **kwargs)
    site.get = get
    have = [ICS + "icsa-26-349-02", "https://www.cisa.gov/news-events/ics-medical-advisories/icsma-26-351-01"]
    assert missing(site, "cisa", have)[1] == 5


LOST = FetchedItem("lost", "Dropped", "https://example.test/lost", "2026-11-14", "", "news")


@pytest.fixture
def short_month(config, tmp_path):  # noqa: F811
    """November, with a rollover between the captures of the 11th and the 20th."""
    import yaml
    from pathlib import Path
    settings = yaml.safe_load(Path(config).read_text())
    settings["sources"] = {"short": dict(settings["sources"]["short"], archive="cisa")}
    Path(config).write_text(yaml.safe_dump(settings))
    capture(config, tmp_path, "2026-10-31", "2026-11-10", fetched_at="2026-11-11T11:00:00+00:00")
    capture(config, tmp_path, "2026-11-18", "2026-11-19", fetched_at="2026-11-20T11:00:00+00:00")

    def monthly(now="2026-12-01T05:00:00+00:00"):
        with patch("src.collect.fetchers.rss.requests.get", return_value=feed_response("2026-11-19", "2026-11-28")), \
             patch("src.collect.runner.datetime") as clock, patch("src.collect.fetchers.rss.datetime") as fetched:
            clock.now.return_value = datetime.fromisoformat(now)
            clock.side_effect = fetched.side_effect = datetime
            fetched.now.return_value = datetime.fromisoformat(now)
            return run_collect(config, str(tmp_path / "sources"), "2026-12")[0]
    return monthly


def health(tmp_path): return json.loads((tmp_path / "sources/2026-12/_health.json").read_text())


def test_the_monthly_run_fills_a_gap_and_the_issue_no_longer_reports_it(short_month, tmp_path):
    with patch("src.collect.runner.missing_entries", return_value=([LOST], 6)) as lookup:
        result = short_month()
        again = short_month("2026-12-01T09:00:00+00:00")
    assert result["status"] == again["status"] == "ok" and result["gaps"] == []
    assert lookup.call_count == 1  # a month filled once is not looked up again
    assert lookup.call_args.args[3] == {f"https://example.test/2026-11-{day}" for day in (10, 18, 19, 28)}
    assert result["notes"] == ["rollover gap after 2026-11-10 before 2026-11-18: made good from the publisher's own list (1 entries added, 6 listed)"]
    assert coverage_note(health(tmp_path)) == ""
    prepared = prep_items(str(tmp_path / "sources/2026-12"), str(tmp_path / "prepped.json"))
    assert sorted(i["published"] for i in prepared) == ["2026-11-10", "2026-11-14", "2026-11-18", "2026-11-19", "2026-11-28"]
    ledger = json.loads((tmp_path / "sources/2026-12/_captures.json").read_text())
    assert ledger["short"]["gaps"] == [{"after": "2026-11-10", "before": "2026-11-18"}]  # what was seen stays on record


def test_a_failed_lookup_leaves_the_gap_disclosed(short_month, tmp_path):
    with patch("src.collect.runner.missing_entries", side_effect=ValueError("secret detail")):
        result = short_month()
    assert result["status"] == "partial" and result["gaps"] == [{"after": "2026-11-10", "before": "2026-11-18"}]
    assert result["notes"] == ["the publisher's own list could not fill the gap (ValueError)"]
    assert "November 10" in coverage_note(health(tmp_path)) or "2026-11-10" in coverage_note(health(tmp_path))


def test_nothing_is_looked_up_before_the_month_is_over(short_month):
    with patch("src.collect.runner.missing_entries") as lookup:
        assert short_month("2026-11-30T23:00:00+00:00")["status"] == "partial"
    lookup.assert_not_called()


def test_a_finished_month_is_repaired_without_fetching_its_feeds(short_month, config, tmp_path):  # noqa: F811
    with patch("src.collect.runner.missing_entries", side_effect=requests.ConnectionError):
        short_month()
    before = {p.name: p.read_bytes() for p in (tmp_path / "sources/2026-12").glob("short_*.json")}
    with patch("src.collect.runner.missing_entries", return_value=([LOST], 6)), \
         patch("src.collect.fetchers.rss.requests.get", side_effect=AssertionError("feed fetched")):
        result = repair_month(config, str(tmp_path / "sources"), "2026-12")[0]
    assert result["status"] == "ok" and result["gaps"] == [] and "problems" not in result
    assert health(tmp_path)["summary"]["partial"] == 0
    after = {p.name: p.read_bytes() for p in (tmp_path / "sources/2026-12").glob("short_*.json")}
    assert len(after) == len(before) + 1 and before.items() <= after.items()
