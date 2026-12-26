"""Responses that look fine but are cut off, foreign or undated (ticket 203)."""
import json
from pathlib import Path
from unittest.mock import patch

import pytest
import requests

from src.collect.fetchers.rss import RSSFetcher
from src.curate.curate import prep_items
from tests.collect.test_api_coverage import reply
from tests.collect.test_coverage_health import FIXTURES, collect

RSS_GET = "src.collect.fetchers.rss.requests.get"
FEED = {"type": "rss", "url": "https://example.test/feed"}


def page(body, url="https://example.test/feed"):
    response = requests.Response()
    response.status_code = 200
    response.url = url
    response._content = body if isinstance(body, bytes) else body.encode()
    return response


def rss(*entries):
    return ('<rss version="2.0"><channel><title>T</title>' + "".join(
        f"<item><title>{title}</title><link>https://example.test/news</link>"
        + (f"<pubDate>{day} Oct 2026 12:00:00 GMT</pubDate>" if day else "") + "</item>"
        for title, day in entries) + "</channel></rss>")


def cyberscoop(number):
    return (FIXTURES / f"cyberscoop-history-page-{number}.xml").read_bytes()


def test_cut_off_page_is_partial_with_a_reason(tmp_path):
    first = cyberscoop(1)
    cut = first[:first.index(b"<item>", first.index(b"<item>") + 1)]
    pages = [page(cut)] + [page(cyberscoop(n)) for n in range(2, 9)]
    with patch(RSS_GET, side_effect=pages):
        results, health = collect(tmp_path, {"feed": {**FEED, "paged": True, "max_pages": 10}})
    assert results[0]["status"] == "partial"
    assert any("page 1 is malformed or cut off" in w for w in health["warnings"])


def test_error_page_served_as_success_is_not_a_quiet_month(tmp_path):
    error_page = (FIXTURES / "unavailable.html").read_bytes()
    with patch(RSS_GET, return_value=page(error_page)):
        results, _ = collect(tmp_path, {"feed": FEED})
    assert results[0]["status"] == "error"
    pages = [page(cyberscoop(n)) for n in range(1, 8)] + [page(error_page)]
    with patch(RSS_GET, side_effect=pages):
        results, health = collect(tmp_path, {"feed": {**FEED, "paged": True, "max_pages": 10}})
    assert results[0]["status"] == "partial" and results[0]["items"]
    assert any("page 8 is not a feed" in w for w in health["warnings"])


def test_cut_off_capture_stays_partial_when_earlier_captures_cover_the_month(tmp_path):
    source = {"feed": {**FEED, "capture": True}}
    whole = ('<rss version="2.0"><channel>'
             "<item><guid>new</guid><pubDate>20 Oct 2026 12:00:00 GMT</pubDate></item>"
             "<item><guid>old</guid><pubDate>20 Sep 2026 12:00:00 GMT</pubDate></item></channel></rss>")
    folder = tmp_path / "sources/2026-11"
    folder.mkdir(parents=True)
    with patch(RSS_GET, return_value=page(whole)):
        fetcher = RSSFetcher("feed", {**FEED, "start_date": "2026-10-01", "end_date": "2026-11-01"})
        fetcher.save(fetcher.fetch(), str(folder), capture=True)
    with patch(RSS_GET, return_value=page(whole[:whole.index("<item><guid>old")])):
        results, health = collect(tmp_path, source)
    assert results[0]["gaps"] == []
    assert results[0]["status"] == "partial"
    assert any("cut off" in w for w in health["warnings"])


def test_undated_entry_is_reported_without_lowering_coverage(tmp_path):
    body = rss(("Dated", "20"), ("Advert", ""), ("Old", "20")).replace("20 Oct", "20 Sep", 2).replace("20 Sep", "20 Oct", 1)
    with patch(RSS_GET, return_value=page(body)):
        results, health = collect(tmp_path, {"feed": FEED})
    assert results[0]["status"] == "ok"
    assert "feed: 1 entries without a publication date left out" in health["warnings"]


@pytest.mark.parametrize("kind,kept", [("atom", 1), ("rss", 0)])
def test_updated_date_counts_only_in_atom(kind, kept):
    bodies = {
        "atom": '<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>a</id><title>A</title>'
                '<link href="/articles/3"/><updated>2026-10-01T19:15:00-04:00</updated></entry></feed>',
        "rss": '<rss version="2.0" xmlns:dcterms="http://purl.org/dc/terms/"><channel><item>'
               "<guid>event</guid><dcterms:modified>2026-10-09T16:00:00Z</dcterms:modified>"
               "</item></channel></rss>",
    }
    fetcher = RSSFetcher("feed", {**FEED, "start_date": "2026-10-01", "end_date": "2026-11-01"})
    with patch(RSS_GET, return_value=page(bodies[kind])):
        result = fetcher.fetch()
    assert len(result.items) == kept
    if kept:
        assert result.items[0].published == "2026-10-01"
        assert result.items[0].url == "https://example.test/articles/3"


def test_entries_without_ids_that_share_a_link_both_reach_preparation(tmp_path):
    with patch(RSS_GET, return_value=page(rss(("First notice", "21"), ("Second notice", "15")))):
        collect(tmp_path, {"feed": FEED})
    prepped = prep_items(str(tmp_path / "sources/2026-11"), str(tmp_path / "drafts/prepped.json"))
    assert [item["title"] for item in prepped] == ["First notice", "Second notice"]


def test_congress_error_body_fails_first_and_is_partial_later(tmp_path):
    first = json.loads((FIXTURES / "congress-page-1.json").read_text())
    source = {"congress_gov": {"type": "congress_gov", "api_key": "synthetic-test-placeholder"}}
    error = reply({"error": "Service unavailable"})
    with patch("src.collect.fetchers.congress_gov.requests.get", side_effect=[error]):
        results, _ = collect(tmp_path, source)
    assert results[0]["error"] == "congress_gov response has no bill list"
    with patch("src.collect.fetchers.congress_gov.requests.get", side_effect=[reply(first), error]):
        results, health = collect(tmp_path, source)
    assert results[0]["status"] == "partial"
    assert "congress_gov: partial coverage; page 2 has no bill list" in health["warnings"]


def test_congress_short_of_its_own_count_is_partial(tmp_path):
    bill = dict(congress=119, type="HR", number="1", title="Cybersecurity Act",
                latestAction=dict(actionDate="2026-10-08", text="Introduced"))
    with patch("src.collect.fetchers.congress_gov.requests.get",
               return_value=reply(dict(bills=[bill], pagination=dict(count=2)))):
        results, health = collect(tmp_path, {"congress_gov": {
            "type": "congress_gov", "api_key": "synthetic-test-placeholder"}})
    assert (results[0]["status"], results[0]["items"]) == ("partial", 1)
    assert "congress_gov: partial coverage; received 1 of 2 bills" in health["warnings"]


def federal_register(tmp_path, *pages):
    with patch("src.collect.fetchers.federal_register.requests.get",
               side_effect=[reply(p) for p in pages]):
        return collect(tmp_path, {"fr": {"type": "federal_register"}})


def test_federal_register_keeps_only_the_window(tmp_path):
    docs = [dict(document_number=day, title=day, publication_date=day, html_url=f"https://example.test/{day}")
            for day in ("2026-11-02", "2026-11-01", "2026-10-31", "2026-10-01", "2026-09-30")]
    results, _ = federal_register(tmp_path, dict(count=5, results=docs, next_page_url=None))
    saved = json.loads(Path(results[0]["file"]).read_text())
    assert [item["published"] for item in saved["items"]] == ["2026-10-31", "2026-10-01"]
    assert results[0]["status"] == "ok"


def test_federal_register_short_of_its_own_count_is_partial(tmp_path):
    doc = dict(document_number="1", title="T", publication_date="2026-10-05", html_url="https://example.test/1")
    results, health = federal_register(
        tmp_path, dict(count=2, results=[doc], next_page_url="https://example.test/2"),
        dict(count=2, results=[], next_page_url=None))
    assert results[0]["status"] == "partial"
    assert "fr: partial coverage; received 1 of 2 documents" in health["warnings"]


def test_shortened_kev_catalog_is_partial_and_a_missing_one_fails(tmp_path):
    entry = dict(cveID="CVE-2026-1", dateAdded="2026-10-05")
    for body, status in ((dict(count=2, vulnerabilities=[entry]), "partial"), ({"error": "busy"}, "error")):
        with patch("src.collect.fetchers.cisa_kev.requests.get", return_value=reply(body)):
            results, _ = collect(tmp_path, {"kev": {"type": "cisa_kev"}})
        assert results[0]["status"] == status


def test_kev_repeated_and_undated_rows(tmp_path):
    entry = dict(cveID="CVE-2026-1", dateAdded="2026-10-05")
    for extra, reason in ((entry, "catalog holds 1 of 2 entries"),
                          (dict(cveID="CVE-2026-2"), "1 catalog entries have no date and were left out")):
        with patch("src.collect.fetchers.cisa_kev.requests.get",
                   return_value=reply(dict(count=2, vulnerabilities=[entry, extra]))):
            results, _ = collect(tmp_path, {"kev": {"type": "cisa_kev"}})
        assert results[0]["items"] == 1
        assert results[0]["problems"] == [reason]


def test_federal_register_later_page_keeps_the_first(tmp_path):
    doc = dict(document_number="1", title="T", publication_date="2026-10-05", html_url="https://example.test/1")
    first = dict(count=2, results=[doc], next_page_url="https://example.test/2")
    for second, reason in (({"error": "busy"}, "page 2 has no result list"),
                           (dict(count=2, results=[doc]), "received 1 of 2 documents")):
        results, _ = federal_register(tmp_path, first, second)
        assert (results[0]["status"], results[0]["items"]) == ("partial", 1)
        assert results[0]["problems"] == [reason]


def test_rss_1_date_and_link_after_a_redirect(tmp_path):
    body = """<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
        xmlns="http://purl.org/rss/1.0/" xmlns:dc="http://purl.org/dc/elements/1.1/">
        <item rdf:about="a"><title>A</title><link>../article/42</link>
        <dc:date>2026-10-15T12:00:00Z</dc:date></item></rdf:RDF>"""
    with patch(RSS_GET, return_value=page(body, "https://new.test/news/feed.xml")):
        results, _ = collect(tmp_path, {"feed": FEED})
    saved = json.loads(Path(results[0]["file"]).read_text())["items"]
    assert [(i["published"], i["url"]) for i in saved] == [("2026-10-15", "https://new.test/article/42")]
