"""API coverage reaches saved health without changing collected item records."""
import hashlib
import json
import signal
import time
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
import requests

from tests.collect.test_coverage_health import collect


def reply(data):
    return Mock(status_code=200, json=Mock(return_value=data))


def item(identity, title, url, published, summary, category):
    return dict(id=hashlib.sha256(identity.encode()).hexdigest()[:16],
                title=title, url=url, published=published, summary=summary,
                category_hint=category)


def assert_saved(tmp_path, source, expected, pages, cap, boundary, status):
    results, health = collect(tmp_path, {source: {"type": source,
        **({"api_key": "synthetic-test-placeholder"} if source == "congress_gov" else {})}})
    entry = results[0]
    assert entry["status"] == status
    assert entry["pages_fetched"] == pages
    assert entry["page_cap_reached"] is cap
    assert entry["window_start_reached"] is boundary
    saved = json.loads(Path(entry["file"]).read_text())
    assert saved["items"] == expected
    assert entry["items"] == len(expected)
    for field in ("status", "pages_fetched", "page_cap_reached", "window_start_reached"):
        assert saved[field] == entry[field]
    assert health["summary"]["partial"] == (status == "partial")
    return entry


@pytest.mark.parametrize("pages, more", [(1, False), (2, False), (10, False), (10, True)])
def test_federal_register_coverage_and_unchanged_items(tmp_path, pages, more):
    doc = dict(document_number="doc-1", title="<b>Cyber policy</b>",
               html_url="https://example.test/doc", publication_date="2026-10-12",
               abstract="<p>Policy summary.</p>")
    responses = [reply(dict(results=[doc], count=1 + int(more),
        next_page_url="https://example.test/next" if i < pages - 1 or more else None))
        for i in range(pages)]
    with patch("src.collect.fetchers.federal_register.requests.get", side_effect=responses) as get:
        assert_saved(tmp_path, "federal_register", [item("doc-1", "Cyber policy",
            doc["html_url"], "2026-10-12", "Policy summary.", "policy")],
            pages, more, True, "partial" if more else "ok")
    assert get.call_count == pages
    params = get.call_args_list[0].kwargs["params"]
    assert params["conditions[publication_date][gte]"] == "2026-10-01"
    assert params["conditions[publication_date][lte]"] == "2026-10-31"


@pytest.mark.parametrize("empty", [False, True])
def test_kev_full_catalog_has_no_cap_and_unchanged_items(tmp_path, empty):
    catalog = [] if empty else [
        dict(cveID="CVE-2026-1234", dateAdded=date, vulnerabilityName="Example",
             shortDescription="Description.", dueDate="2026-10-31")
        for date in ("2026-09-30", "2026-10-12", "2026-11-01")]
    expected = [] if empty else [item("CVE-2026-1234", "CVE-2026-1234: Example",
        "https://nvd.nist.gov/vuln/detail/CVE-2026-1234", "2026-10-12",
        "Description. Remediation due by 2026-10-31.", "threats")]
    with patch("src.collect.fetchers.cisa_kev.requests.get",
               return_value=reply({"vulnerabilities": catalog})) as get:
        assert_saved(tmp_path, "cisa_kev", expected, 1, False, True, "ok")
    get.assert_called_once()


@pytest.mark.parametrize("older_date, boundary", [("2026-09-30", True),
    ("2026-10-01", None), ("", None), ("invalid", None)])
def test_congress_action_boundary_and_unchanged_items(tmp_path, older_date, boundary):
    bill = dict(congress=119, type="HR", number="3", title="Cybersecurity Act",
                latestAction=dict(actionDate="2026-10-12", text="Referred."))
    # An older action on an irrelevant bill still proves an observed boundary.
    other = dict(congress=119, type="HR", number="2", title="Unrelated",
                 latestAction=dict(actionDate=older_date))
    pages = [reply(dict(bills=[bill, other], pagination={"next": "unused"})),
             reply(dict(bills=[bill], pagination={}))]
    expected = [item("HR3-119", "HR 3 - Cybersecurity Act",
        "https://www.congress.gov/bill/119th-congress/house-bill/3", "2026-10-12",
        "HR 3: Cybersecurity Act Latest action (2026-10-12): Referred.", "legislative")]
    with patch("src.collect.fetchers.congress_gov.requests.get", side_effect=pages) as get:
        assert_saved(tmp_path, "congress_gov", expected, 2, False, boundary, "ok")
    assert get.call_count == 2
    assert get.call_args.kwargs["params"]["offset"] == 250
    assert "api_key" not in get.call_args.kwargs["params"]


def test_congress_cap_preserves_health_error_and_no_item_file(tmp_path):
    with patch("src.collect.fetchers.congress_gov.requests.get",
               return_value=reply(dict(bills=[], pagination={"next": "unused"}))) as get:
        results, health = collect(tmp_path, {"congress_gov": {
            "type": "congress_gov", "api_key": "synthetic-test-placeholder", "max_pages": 1}})
    get.assert_called_once()
    assert results[0]["status"] == "error"
    assert results[0]["error"] == "congress_gov page limit reached; report window incomplete"
    assert results[0]["pages_fetched"] is None
    assert health["summary"]["failed"] == 1
    assert health["summary"]["partial"] == 0
    assert list((tmp_path / "sources/2026-11").glob("*.json")) == [
        tmp_path / "sources/2026-11/_health.json"]


def test_congress_retries_the_failed_page_after_spaced_delays(tmp_path):
    bill = dict(congress=119, type="HR", number="3", title="Cybersecurity Act",
                latestAction=dict(actionDate="2026-10-12"))
    first = reply(dict(bills=[bill], pagination={"next": "unused"}))
    last = reply(dict(bills=[], pagination={"count": 1}))
    busy = reply({})
    busy.status_code = 503
    responses = [first, requests.Timeout(), busy, last]
    with patch("src.collect.fetchers.congress_gov.requests.get", side_effect=responses) as get, \
         patch("time.sleep") as sleep:
        results, health = collect(tmp_path, {"congress_gov": {
            "type": "congress_gov", "api_key": "synthetic-test-placeholder"}})
    assert [call.kwargs["params"]["offset"] for call in get.call_args_list] == [0, 250, 250, 250]
    assert [call.args[0] for call in sleep.call_args_list] == [1, 2]
    assert (results[0]["status"], results[0]["pages_fetched"], results[0]["items"]) == ("ok", 2, 1)
    assert health["summary"]["failed"] == 0


@pytest.mark.parametrize("status, attempts", [(503, 3), (403, 1)])
def test_congress_reports_request_failure_in_health(tmp_path, status, attempts):
    error = reply({})
    error.status_code = status
    with patch("src.collect.fetchers.congress_gov.requests.get", return_value=error) as get, \
         patch("time.sleep") as sleep:
        results, health = collect(tmp_path, {"congress_gov": {
            "type": "congress_gov", "api_key": "synthetic-test-placeholder"}})
    assert get.call_count == attempts
    assert sleep.call_count == attempts - 1
    assert results[0]["status"] == "error"
    assert health["summary"]["failed"] == 1
    assert health["warnings"] == [f"congress_gov: congress_gov API error: HTTP {status}"]
    assert not list((tmp_path / "sources/2026-11").glob("congress_gov_*.json"))


def test_congress_reads_a_slow_month_to_the_end(tmp_path):
    """January 2027: 20 pages, the slow ones up to a minute each, were cut off at three minutes."""
    now = 0

    def get(*args, **kwargs):
        nonlocal now
        now += 35
        page = kwargs["params"]["offset"] // 250
        return reply(dict(bills=[], pagination={"next": "unused"} if page < 19 else {}))

    with patch("src.collect.fetchers.congress_gov.time") as clock, \
         patch("src.collect.fetchers.congress_gov.requests.get", side_effect=get):
        clock.monotonic.side_effect = lambda: now
        results, health = collect(tmp_path, {"congress_gov": {
            "type": "congress_gov", "api_key": "synthetic-test-placeholder"}})
    assert (results[0]["status"], results[0]["pages_fetched"]) == ("ok", 20)
    assert health["summary"]["failed"] == 0


@patch("src.collect.fetchers.congress_gov._RUN_TIMEOUT", 180)
def test_congress_time_budget_spans_pages_and_limits_the_request_timeout(tmp_path):
    first = reply(dict(bills=[], pagination={"next": "unused"}))
    with patch("src.collect.fetchers.congress_gov.time", create=True) as clock, \
         patch("src.collect.fetchers.congress_gov.requests.get",
               side_effect=[first, requests.Timeout()]) as get:
        # First page uses almost the whole budget. The second times out with
        # less than one second remaining, so the first retry cannot start.
        clock.monotonic.side_effect = [0, 0, 178, 178, 179.5]
        results, health = collect(tmp_path, {"congress_gov": {
            "type": "congress_gov", "api_key": "synthetic-test-placeholder"}})
    assert [call.kwargs["timeout"] for call in get.call_args_list] == [60, 2]
    clock.sleep.assert_not_called()
    assert results[0]["status"] == "error"
    assert health["warnings"] == ["congress_gov: congress_gov collection time limit reached"]


@patch("src.collect.fetchers.congress_gov._RUN_TIMEOUT", 180)
def test_congress_last_retry_reports_expired_budget(tmp_path):
    busy = reply({})
    busy.status_code = 503
    elapsed = iter([170.5, 173.5, 180.5])
    now = 0

    def get(*args, **kwargs):
        nonlocal now
        now = next(elapsed)
        if now >= 180:
            raise requests.Timeout()
        return busy

    with patch("src.collect.fetchers.congress_gov.time") as clock, \
         patch("src.collect.fetchers.congress_gov.requests.get", side_effect=get) as request:
        clock.monotonic.side_effect = lambda: now
        results, health = collect(tmp_path, {"congress_gov": {
            "type": "congress_gov", "api_key": "synthetic-test-placeholder"}})
    assert request.call_count == 3
    assert results[0]["error"] == "congress_gov collection time limit reached"
    assert health["warnings"] == ["congress_gov: congress_gov collection time limit reached"]


def test_congress_cuts_off_an_answer_that_keeps_trickling_in(tmp_path):
    before = signal.getsignal(signal.SIGALRM)

    finished = []

    def trickle(*args, **kwargs):
        # Each wait is far below the read timeout, so requests never gives up.
        for _ in range(100):
            time.sleep(0.02)
        finished.append(True)
        return reply(dict(bills=[], pagination={}))

    with patch("src.collect.fetchers.congress_gov._RUN_TIMEOUT", 0.2), \
         patch("src.collect.fetchers.congress_gov.requests.get", side_effect=trickle) as get:
        results, health = collect(tmp_path, {"congress_gov": {
            "type": "congress_gov", "api_key": "synthetic-test-placeholder"}})
    assert not finished  # A flag, not a stopwatch: a busy machine must not fail this.
    assert get.call_count == 1
    assert results[0]["error"] == "congress_gov collection time limit reached"
    assert health["warnings"] == ["congress_gov: congress_gov collection time limit reached"]
    # No alarm may outlive the request: it would kill a later source.
    assert signal.getitimer(signal.ITIMER_REAL) == (0, 0)
    assert signal.getsignal(signal.SIGALRM) == before


def test_congress_alarm_during_cleanup_neither_escapes_nor_lingers(tmp_path):
    before = signal.getsignal(signal.SIGALRM)
    arm = signal.setitimer

    def late_alarm(which, seconds, interval=0):
        if not seconds:  # The alarm lands just as the finished request is disarming it.
            signal.raise_signal(signal.SIGALRM)
        return arm(which, seconds, interval)

    with patch("src.collect.fetchers.congress_gov.signal.setitimer", side_effect=late_alarm), \
         patch("src.collect.fetchers.congress_gov.requests.get",
               return_value=reply(dict(bills=[], pagination={}))):
        assert_saved(tmp_path, "congress_gov", [], 1, False, None, "ok")
    assert signal.getitimer(signal.ITIMER_REAL) == (0, 0)
    assert signal.getsignal(signal.SIGALRM) == before


def test_congress_retries_mid_body_disconnect(tmp_path):
    response = reply(dict(bills=[], pagination={}))
    with patch("src.collect.fetchers.congress_gov.requests.get", side_effect=[
        requests.exceptions.ChunkedEncodingError(), response,
    ]) as get, patch("src.collect.fetchers.congress_gov.time.sleep"):
        assert_saved(tmp_path, "congress_gov", [], 1, False, None, "ok")
    assert [call.kwargs["params"]["offset"] for call in get.call_args_list] == [0, 0]


def test_congress_empty_complete_update_window_keeps_action_boundary_unknown(tmp_path):
    with patch("src.collect.fetchers.congress_gov.requests.get",
               return_value=reply(dict(bills=[], pagination={}))):
        assert_saved(tmp_path, "congress_gov", [], 1, False, None, "ok")


def test_federal_register_empty_page_is_complete(tmp_path):
    with patch("src.collect.fetchers.federal_register.requests.get",
               return_value=reply(dict(results=[], count=0, next_page_url=None))):
        assert_saved(tmp_path, "federal_register", [], 1, False, True, "ok")


def test_congress_missing_key_keeps_coverage_unknown(tmp_path, monkeypatch):
    monkeypatch.delenv("CONGRESS_GOV_API_KEY", raising=False)
    with patch("src.collect.fetchers.congress_gov._keyring_api_key", return_value=""), \
         patch("src.collect.fetchers.congress_gov.requests.get") as get:
        results, _ = collect(tmp_path, {"congress_gov": {"type": "congress_gov"}})
    get.assert_not_called()
    assert results[0]["status"] == "unavailable"
    assert results[0]["items"] is None
    assert all(results[0][field] is None for field in
               ("pages_fetched", "page_cap_reached", "window_start_reached"))
