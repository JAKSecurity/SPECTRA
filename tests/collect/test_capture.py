"""Offline capture, retention, preparation and cumulative-health regressions."""
import hashlib
import importlib.util
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path
from threading import Event
from unittest.mock import patch

import pytest
import requests
import yaml

from src.collect.capture import run_capture
from src.collect.runner import run_collect
from src.curate.curate import prep_items


def feed_response(*days, changed=False, updated=False):
    entries = ''.join(
        f'<item><guid>story-{day}</guid><title>{"Updated" if changed or updated else "Original"}</title>'
        f'<link>https://example.test/{"new/" if changed else ""}{day}</link>'
        f'<pubDate>{datetime.fromisoformat(day).strftime("%a, %d %b %Y")} 12:00:00 GMT</pubDate>'
        '<description>Summary</description></item>' for day in days
    )
    response = requests.Response()
    response.status_code = 200
    response._content = f'<rss version="2.0"><channel><title>Test</title>{entries}</channel></rss>'.encode()
    return response


@pytest.fixture
def config(tmp_path):
    path = tmp_path / 'config.yaml'
    path.write_text(yaml.safe_dump({'sources': {
        'short': {'type': 'rss', 'url': 'https://example.test/feed', 'capture': True},
        'monthly': {'type': 'rss', 'url': 'https://example.test/monthly'},
        'disabled': {'type': 'rss', 'capture': True, 'enabled': False},
    }}))
    return str(path)


def capture(config, tmp_path, *days, changed=False, updated=False, fetched_at=None):
    with patch('src.collect.fetchers.rss.requests.get', return_value=feed_response(*days, changed=changed, updated=updated)):
        if fetched_at:
            with patch('src.collect.fetchers.rss.datetime') as clock:
                clock.side_effect = datetime
                clock.now.return_value = datetime.fromisoformat(fetched_at)
                return run_capture(config, str(tmp_path / 'sources'), today=date(2026, 11, 10))
        return run_capture(config, str(tmp_path / 'sources'), today=date(2026, 11, 10))


def test_same_day_captures_never_overwrite_even_at_identical_clock(config, tmp_path):
    with patch('src.collect.fetchers.base.datetime') as clock:
        clock.now.return_value = datetime(2026, 11, 10, 6, tzinfo=timezone.utc)
        first = capture(config, tmp_path, '2026-11-01')[0]
        before = Path(first['file']).read_bytes()
        second = capture(config, tmp_path, '2026-11-02')[0]
    assert first['file'] != second['file']
    assert Path(first['file']).read_bytes() == before
    assert len(list((tmp_path / 'sources/2026-12').glob('short_capture_*.json'))) == 2


@pytest.mark.parametrize('today,issue,start,end', [
    (date(2026, 11, 10), '2026-12', '2026-11-01', '2026-12-01'),
    (date(2026, 12, 31), '2027-01', '2026-12-01', '2027-01-01'),
])
def test_capture_routes_to_next_issue_and_only_selected_sources(config, tmp_path, today, issue, start, end):
    with patch('src.collect.fetchers.rss.requests.get', return_value=feed_response(start)) as get:
        results = run_capture(config, str(tmp_path / 'sources'), today=today)
    assert [r['source'] for r in results] == ['short']
    assert get.call_count == 1
    health = json.loads((tmp_path / 'sources' / issue / '_health.json').read_text())
    assert health['content_window'] == {'start': start, 'end_exclusive': end}
    assert Path(results[0]['file']).parent.name == issue
    assert json.loads(Path(results[0]['file']).read_text())['items'][0]['published'] == start


def test_late_local_capture_keeps_monthly_health(config, tmp_path):
    base = str(tmp_path / 'sources')
    folder = tmp_path / 'sources/2027-01'
    health = folder / '_health.json'
    with patch('src.collect.fetchers.rss.requests.get',
               return_value=feed_response('2026-11-30', '2026-12-03')), \
         patch('src.collect.fetchers.rss.datetime') as fetch_clock, \
         patch('src.collect.capture.date') as local_clock:
        local_clock.today.return_value = date(2026, 12, 31)
        fetch_clock.side_effect = datetime
        fetch_clock.now.return_value = datetime(2026, 12, 31, 10, tzinfo=timezone.utc)
        run_capture(config, base)
        assert json.loads(health.read_text())['summary']['total_sources'] == 1

        fetch_clock.now.return_value = datetime(2027, 1, 1, 1, tzinfo=timezone.utc)
        with patch('src.collect.runner.datetime') as monthly_clock:
            monthly_clock.now.return_value = datetime(2027, 1, 1, 1, tzinfo=timezone.utc)
            run_collect(config, base)
        monthly_health = health.read_bytes()
        assert json.loads(monthly_health)['summary']['total_sources'] == 2

        fetch_clock.now.return_value = datetime(2027, 1, 1, 2, tzinfo=timezone.utc)
        capture_result = run_capture(config, base)
    assert Path(capture_result[0]['file']).parent == folder
    assert health.read_bytes() == monthly_health
    assert json.loads((folder / '_capture_health.json').read_text())['summary']['total_sources'] == 1


@pytest.mark.parametrize('changed', [False, True])
def test_captures_merge_latest_identity_despite_url_changes(config, tmp_path, changed):
    capture(config, tmp_path, '2026-11-02', '2026-11-01',
            fetched_at='2026-11-03T06:00:00+00:00')
    capture(config, tmp_path, '2026-11-02', '2026-11-04', changed=changed, updated=True,
            fetched_at='2026-11-05T06:00:00+00:00')
    # Reverse filename ordering: fetched_at, rather than filenames, owns recency.
    folder = tmp_path / 'sources/2026-12'
    files = sorted(folder.glob('short_capture_*.json'))
    files[0].rename(folder / 'zzz.json')
    prepped = prep_items(str(folder), str(tmp_path / 'prepped.json'))
    assert len(prepped) == 3
    repeated = next(i for i in prepped if i['published'] == '2026-11-02')
    assert repeated['title'] == 'Updated'
    assert repeated['url'] == f'https://example.test/{"new/" if changed else ""}2026-11-02'
    assert all(not any(k.startswith('_') for k in i) for i in prepped)


@pytest.mark.parametrize('gap', [False, True])
def test_aggregate_health_and_gap_warnings(config, tmp_path, capsys, gap):
    capture(config, tmp_path, '2026-10-31', '2026-11-01', '2026-11-03',
            fetched_at='2026-11-04T06:00:00+00:00')
    results = capture(config, tmp_path, '2026-11-07',
                      '2026-11-05' if gap else '2026-11-03',
                      fetched_at='2026-11-08T06:00:00+00:00')
    entry = results[0]
    assert entry['status'] == ('partial' if gap else 'ok')
    assert entry['window_start_reached'] is True
    folder = tmp_path / 'sources/2026-12'
    ledger = json.loads((folder / '_captures.json').read_text())
    assert ledger['short']['gaps'] == ([{'after': '2026-11-03', 'before': '2026-11-05'}] if gap else [])
    # Raw evidence must not inherit the aggregate boundary.
    assert json.loads(Path(entry['file']).read_text())['window_start_reached'] is False
    with patch('src.collect.fetchers.rss.requests.get', return_value=feed_response('2026-11-07', '2026-11-30')), patch('src.collect.fetchers.rss.datetime') as clock:
        clock.side_effect = datetime
        clock.now.return_value = datetime(2026, 12, 1, tzinfo=timezone.utc)
        monthly = next(r for r in run_collect(config, str(tmp_path / 'sources'), '2026-12') if r['source'] == 'short')
    assert monthly['status'] == entry['status']
    assert monthly['window_start_reached'] is True
    assert '_capture_' not in monthly['file']
    health = json.loads((folder / '_health.json').read_text())
    output = capsys.readouterr().out
    if gap:
        assert any('rollover gap after 2026-11-03 before 2026-11-05' in w for w in health['warnings'])
        assert 'WARNING short: rollover gap after 2026-11-03 before 2026-11-05' in output
    else:
        assert not output


@pytest.mark.parametrize('days', [(), ('2026-11-03',), ('2026-10-31', '2026-11-03')])
def test_monthly_without_captures_preserves_health_and_files(config, tmp_path, days):
    with patch('src.collect.fetchers.rss.requests.get', return_value=feed_response(*days)):
        marked = run_collect(config, str(tmp_path / 'marked'), '2026-12')
        settings = yaml.safe_load(Path(config).read_text())
        settings['sources']['short'].pop('capture')
        Path(config).write_text(yaml.safe_dump(settings))
        legacy = run_collect(config, str(tmp_path / 'legacy'), '2026-12')
    for actual, expected in zip(marked, legacy):
        assert {k: v for k, v in actual.items() if k != 'file'} == {k: v for k, v in expected.items() if k != 'file'}
        assert Path(actual['file']).name == Path(expected['file']).name
    for base in ('marked', 'legacy'):
        assert not (tmp_path / base / '2026-12/_captures.json').exists()
    first = json.loads((tmp_path / 'marked/2026-12/_health.json').read_text())
    second = json.loads((tmp_path / 'legacy/2026-12/_health.json').read_text())
    first.pop('timestamp'); second.pop('timestamp')
    for health in (first, second):
        for source in health['sources']:
            source.pop('file')
    assert first == second


def test_config_source_decision():
    sources = yaml.safe_load(Path('src/collect/config.yaml').read_text())['sources']
    assert 'the_record' not in sources
    assert 'the_verge_ai' not in sources
    assert sources['krebs_on_security'] == {
        'type': 'rss', 'url': 'https://krebsonsecurity.com/feed/',
        'category_hint': 'news', 'enabled': True,
    }
    assert len(sources) == 16
    assert {name for name, cfg in sources.items() if cfg.get('capture')} == {
        'cisa_alerts', 'nextgov', 'dark_reading', 'google_ai_blog',
    }


@pytest.mark.parametrize('case', ['overlap', 'rollover', 'cut-off', 'empty final'])
def test_read_only_checker_uses_capture_history(config, tmp_path, capsys, monkeypatch, case):
    capture(config, tmp_path, '2026-10-31', '2026-11-03',
            fetched_at='2026-11-04T06:00:00+00:00')
    folder = tmp_path / 'sources/2026-12'
    if case == 'cut-off':
        earlier = snapshot('2026-11-05T06:00:00+00:00', False, a='2026-11-04')
        earlier['problems'] = ['page 1 is malformed or cut off']
        (folder / 'short_capture_cut_off.json').write_text(json.dumps(earlier))
    before = {p.name: p.read_bytes() for p in folder.iterdir()}
    spec = importlib.util.spec_from_file_location('capture_checker', 'scripts/check-source-window.py')
    checker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(checker)
    monkeypatch.setattr(checker, 'load_config', lambda _: {'sources': {'short': {'capture': True, 'type': 'rss', 'url': 'https://example.test/feed'}}})
    monkeypatch.setattr(sys, 'argv', ['check', '--all', '--report-month', '2026-12', '--source-dir', str(folder)])
    oldest = '2026-11-05' if case == 'rollover' else '2026-11-03'
    response = feed_response() if case == 'empty final' else feed_response(oldest, '2026-11-06')
    with patch('src.collect.fetchers.rss.requests.get', return_value=response), \
         patch('src.collect.fetchers.rss.datetime') as clock:
        clock.side_effect = datetime
        clock.now.return_value = (datetime(2026, 12, 1, tzinfo=timezone.utc) if case == 'empty final'
                                  else datetime(2026, 11, 8, tzinfo=timezone.utc))
        assert checker.main() == 0
    output = capsys.readouterr().out
    assert ('ok=1' if case == 'overlap' else 'partial=1') in output
    if case == 'rollover':
        assert 'rollover gap after 2026-11-03 before 2026-11-05' in output
    elif case == 'cut-off':
        assert 'capture 2026-11-05: page 1 is malformed or cut off' in output
    elif case == 'empty final':
        assert 'fetch 2026-12-01: no dated entries; coverage after 2026-11-03 is unverified' in output
    assert before == {p.name: p.read_bytes() for p in folder.iterdir()}


def test_capture_without_boundary_is_partial(config, tmp_path):
    entry = capture(config, tmp_path, '2026-11-05', '2026-11-07')[0]
    assert entry['status'] == 'partial'
    assert entry['window_start_reached'] is False
    assert entry['gaps'] == []


@pytest.mark.parametrize('relative', [True, False])
@pytest.mark.parametrize('failed', [False, True])
def test_current_capture_is_assessed_once(config, tmp_path, monkeypatch, relative, failed):
    monkeypatch.chdir(tmp_path)
    base = 'sources' if relative else str(tmp_path / 'sources')
    with patch('src.collect.fetchers.rss.requests.get',
               return_value=feed_response('2026-12-01'),
               side_effect=requests.Timeout('synthetic timeout') if failed else None), \
         patch('src.collect.fetchers.rss.datetime') as clock:
        clock.side_effect = datetime
        clock.now.return_value = datetime(2026, 11, 30, 18, tzinfo=timezone.utc)
        entry = run_capture(config, base, today=date(2026, 11, 30))[0]
    assert entry['status'] == ('error' if failed else 'partial')
    assert not entry.get('problems')
    if not failed:
        ledger = json.loads((tmp_path / 'sources/2026-12/_captures.json').read_text())
        assert entry['gaps'] == ledger['short']['gaps'] == []


@pytest.mark.parametrize('undated', [False, True])
def test_empty_final_fetch_reports_unverified_tail(config, tmp_path, undated):
    folder = tmp_path / 'sources/2027-01'
    folder.mkdir(parents=True)
    for day, retained in [
        ('04', snapshot('2026-12-04T06:00:00Z', True, a='2026-12-03')),
        ('29', snapshot('2026-12-29T06:00:00Z', False, a='2026-12-03', b='2026-12-28')),
    ]:
        (folder / f'short_capture_{day}.json').write_text(json.dumps(retained))
    response = feed_response()
    if undated:
        response._content = response.content.replace(
            b'</channel>', b'<item><title>Undated entry</title></item></channel>')
    with patch('src.collect.fetchers.rss.requests.get', return_value=response), \
         patch('src.collect.fetchers.rss.datetime') as clock:
        clock.now.return_value = datetime(2027, 1, 1, 5, tzinfo=timezone.utc)
        results = run_collect(config, str(tmp_path / 'sources'), '2027-01')
    entry = next(result for result in results if result['source'] == 'short')
    assert entry['status'] == 'partial'
    assert entry['window_start_reached'] is True
    assert entry['gaps'] == []
    warning = 'fetch 2027-01-01: no dated entries; coverage after 2026-12-28 is unverified'
    assert entry['problems'] == [warning]
    health = json.loads((folder / '_health.json').read_text())
    assert health['summary']['partial'] == 1
    assert any(warning in message for message in health['warnings'])


def test_monthly_snapshot_is_latest_version_in_preparation(config, tmp_path):
    capture(config, tmp_path, '2026-10-31', '2026-11-03',
            fetched_at='2026-11-04T06:00:00+00:00')
    with patch('src.collect.fetchers.rss.requests.get', return_value=feed_response('2026-11-03', changed=True)), patch('src.collect.fetchers.rss.datetime') as clock:
        clock.side_effect = datetime
        clock.now.return_value = datetime(2026, 12, 1, tzinfo=timezone.utc)
        run_collect(config, str(tmp_path / 'sources'), '2026-12')
    prepped = prep_items(str(tmp_path / 'sources/2026-12'), str(tmp_path / 'prepped.json'))
    assert len(prepped) == 1  # Existing cross-source URL dedup still applies.
    assert prepped[0]['title'] == 'Updated'
    assert prepped[0]['url'] == 'https://example.test/new/2026-11-03'


def test_observed_gap_is_not_erased_by_later_backfill(config, tmp_path):
    capture(config, tmp_path, '2026-10-31', '2026-11-03',
            fetched_at='2026-11-04T06:00:00+00:00')
    capture(config, tmp_path, '2026-11-05', '2026-11-07',
            fetched_at='2026-11-08T06:00:00+00:00')
    # Simulate a corrected old snapshot: the recorded gap is still evidence.
    folder = tmp_path / 'sources/2026-12'
    for path in folder.glob('short_capture_*.json'):
        snapshot = json.loads(path.read_text())
        if snapshot['fetched_at'].startswith('2026-11-08'):
            snapshot['items'][0].update(
                id=hashlib.sha256(b'story-2026-11-03').hexdigest()[:16], published='2026-11-03')
            path.write_text(json.dumps(snapshot))
    entry = capture(config, tmp_path, '2026-11-07', '2026-11-09',
                    fetched_at='2026-11-10T06:00:00+00:00')[0]
    assert entry['status'] == 'partial'
    assert entry['gaps'] == [{'after': '2026-11-03', 'before': '2026-11-05'}]


def test_interrupted_capture_does_not_publish_invalid_json(tmp_path):
    from src.collect.fetchers.base import FetchResult
    from src.collect.fetchers.rss import RSSFetcher

    fetcher = RSSFetcher('short', {})
    with patch('src.collect.fetchers.base.json.dump', side_effect=OSError('synthetic write interruption')):
        with pytest.raises(OSError, match='synthetic write interruption'):
            fetcher.save(FetchResult('short', '2026-11-10T06:00:00Z', []), str(tmp_path), capture=True)
    assert not list(tmp_path.glob('*.json'))
    assert list(tmp_path.glob('*.tmp'))


def test_monthly_without_captures_ignores_unrelated_broken_snapshot(config, tmp_path):
    folder = tmp_path / 'sources/2026-12'
    folder.mkdir(parents=True)
    broken = folder / 'other_20261130.json'
    broken.write_text('{')
    with patch('src.collect.fetchers.rss.requests.get',
               return_value=feed_response('2026-10-31', '2026-11-03')):
        results = run_collect(config, str(tmp_path / 'sources'), '2026-12')
    short = next(result for result in results if result['source'] == 'short')
    assert short['status'] == 'ok'
    assert short['window_start_reached'] is True
    assert not (folder / '_captures.json').exists()
    assert broken.read_text() == '{'


def snapshot(fetched_at, reached, **entries):
    return {'source': 'short', 'fetched_at': fetched_at, 'capture': True, 'status': 'ok',
            'window_start_reached': reached,
            'items': [{'id': key, 'published': day} for key, day in entries.items()]}


def gaps_between(tmp_path, *snapshots):
    from src.collect.history import capture_coverage

    for number, earlier in enumerate(snapshots[:-1]):
        (tmp_path / f'short_capture_{number}.json').write_text(json.dumps(earlier))
    return capture_coverage(tmp_path, 'short', snapshots[-1], '2026-12-01', '2027-01-01')['gaps']


def test_rollover_within_one_busy_day_is_a_gap(tmp_path):
    assert gaps_between(
        tmp_path,
        snapshot('2026-12-15T23:00:00+00:00', True, a='2026-12-14', b='2026-12-15'),
        snapshot('2026-12-18T11:00:00+00:00', False, c='2026-12-15', d='2026-12-17'),
    ) == [{'after': '2026-12-15', 'before': '2026-12-15'}]


def test_rollover_after_an_empty_first_capture_is_a_gap(tmp_path):
    assert gaps_between(
        tmp_path,
        snapshot('2026-12-01T11:00:00+00:00', True),
        snapshot('2026-12-04T11:00:00+00:00', False, a='2026-12-03'),
    ) == [{'after': '2026-12-01', 'before': '2026-12-03'}]


def test_final_fetch_that_only_holds_the_next_month_is_a_gap(tmp_path):
    assert gaps_between(
        tmp_path,
        snapshot('2026-12-29T11:00:00+00:00', True, a='2026-12-28'),
        snapshot('2027-01-09T11:00:00+00:00', False),
    ) == [{'after': '2026-12-28', 'before': '2027-01-01'}]


def test_quiet_feed_that_still_reaches_the_window_start_is_not_a_gap(tmp_path):
    assert gaps_between(
        tmp_path,
        snapshot('2026-12-04T11:00:00+00:00', True, a='2026-12-03'),
        snapshot('2026-12-06T11:00:00+00:00', None),
        snapshot('2026-12-08T11:00:00+00:00', True, b='2026-12-07'),
    ) == []


def test_later_overlap_resolves_an_undated_fetch(tmp_path):
    from src.collect.history import capture_coverage

    for index, retained in enumerate([
        snapshot('2026-12-04T06:00:00Z', True, a='2026-12-03'),
        snapshot('2026-12-06T06:00:00Z', None),
    ]):
        (tmp_path / f'short_capture_{index}.json').write_text(json.dumps(retained))
    later = snapshot('2027-01-01T05:00:00Z', False, a='2026-12-03', b='2026-12-28')
    assert capture_coverage(tmp_path, 'short', later, '2026-12-01', '2027-01-01') == {
        'window_start_reached': True, 'gaps': [],
    }


def test_quiet_month_already_covered_has_no_rerun_gap(tmp_path):
    assert gaps_between(
        tmp_path,
        snapshot('2026-12-29T06:00:00Z', True),
        snapshot('2027-01-01T05:00:00Z', True),
        snapshot('2027-01-08T11:00:00Z', False),
    ) == []


def test_gap_starts_after_latest_complete_quiet_capture(tmp_path):
    assert gaps_between(
        tmp_path,
        snapshot('2026-12-01T11:00:00Z', True),
        snapshot('2026-12-15T11:00:00Z', True),
        snapshot('2026-12-22T11:00:00Z', False, x='2026-12-20'),
    ) == [{'after': '2026-12-15', 'before': '2026-12-20'}]


@pytest.mark.parametrize('own_capture', [False, True])
def test_corrupt_snapshot_is_isolated_to_its_source(tmp_path, own_capture):
    from src.collect.history import capture_coverage

    earlier = snapshot('2026-12-04T06:00:00Z', True, a='2026-12-03')
    (tmp_path / 'short_capture_0.json').write_text(json.dumps(earlier))
    filename = ('short_capture_20261205T060000000000Z_abcd.json' if own_capture
                else 'short_other_20261205.json')
    (tmp_path / filename).write_text('{')
    current = snapshot('2027-01-01T05:00:00Z', False, a='2026-12-03')
    expected = {'window_start_reached': True, 'gaps': []}
    if own_capture:
        expected['problems'] = ['capture 2026-12-05: saved snapshot is unreadable']
    assert capture_coverage(tmp_path, 'short', current, '2026-12-01', '2027-01-01') == expected


def test_cut_off_capture_does_not_prove_the_start_of_the_month(tmp_path):
    from src.collect.history import capture_coverage

    cut_off = snapshot('2026-12-05T11:00:00+00:00', True, a='2026-12-03')
    cut_off['problems'] = ['page 1 is malformed or cut off']
    (tmp_path / 'short_capture_0.json').write_text(json.dumps(cut_off))
    later = snapshot('2026-12-08T11:00:00+00:00', False, a='2026-12-03', b='2026-12-07')
    assert capture_coverage(tmp_path, 'short', later, '2026-12-01', '2027-01-01') == {
        'window_start_reached': False, 'gaps': [],
        'problems': ['capture 2026-12-05: page 1 is malformed or cut off'],
    }


@pytest.mark.parametrize('recovered', [False, True])
def test_monthly_health_retains_dated_cut_off_capture(config, tmp_path, recovered):
    capture(config, tmp_path, '2026-10-31', '2026-11-03',
            fetched_at='2026-11-04T06:00:00+00:00')
    cut_off = feed_response('2026-11-03', '2026-11-06')
    cut_off._content = cut_off.content.removesuffix(b'</channel></rss>')
    base = tmp_path / 'sources'
    with patch('src.collect.fetchers.rss.requests.get', return_value=cut_off), \
         patch('src.collect.fetchers.rss.datetime') as clock:
        clock.side_effect = datetime
        clock.now.return_value = datetime(2026, 11, 7, tzinfo=timezone.utc)
        run_capture(config, str(base), today=date(2026, 11, 7))

    days = ['2026-11-03', '2026-11-06', '2026-11-30']
    if recovered:
        days.insert(0, '2026-10-31')
    with patch('src.collect.fetchers.rss.requests.get', return_value=feed_response(*days)), \
         patch('src.collect.fetchers.rss.datetime') as clock:
        clock.side_effect = datetime
        clock.now.return_value = datetime(2026, 12, 1, tzinfo=timezone.utc)
        monthly = run_collect(config, str(base), '2026-12')
    short = next(result for result in monthly if result['source'] == 'short')
    assert short['status'] == ('ok' if recovered else 'partial')
    assert short['window_start_reached'] is True
    assert short['gaps'] == []
    marker = ' (coverage recovered)' if recovered else ''
    diagnostic = f'capture 2026-11-07{marker}: page 1 is malformed or cut off'
    assert short['notes' if recovered else 'problems'] == [diagnostic]
    assert 'problems' not in json.loads(Path(short['file']).read_text())
    health = json.loads((base / '2026-12/_health.json').read_text())
    assert any(diagnostic in warning for warning in health['warnings'])


def test_failed_capture_survives_a_later_capture_and_monthly_error(config, tmp_path):
    capture(config, tmp_path, '2026-10-31', '2026-11-03',
            fetched_at='2026-11-04T06:00:00+00:00')
    base = tmp_path / 'sources'
    with patch('src.collect.fetchers.rss.requests.get', side_effect=requests.Timeout('timed out')), \
         patch('src.collect.runner.datetime') as clock:
        clock.now.return_value = datetime(2026, 11, 7, tzinfo=timezone.utc)
        failed = run_capture(config, str(base), today=date(2026, 11, 7))[0]
    assert failed['status'] == 'error'
    assert failed['error'] == 'timed out'

    later = capture(config, tmp_path, '2026-11-03', '2026-11-09',
                    fetched_at='2026-11-10T06:00:00+00:00')[0]
    diagnostic = 'capture 2026-11-07: fetch failed (Timeout)'
    assert later['status'] == 'partial'
    assert later['problems'] == [diagnostic]
    with patch('src.collect.fetchers.rss.requests.get', side_effect=requests.Timeout('month-end timeout')):
        monthly = run_collect(config, str(base), '2026-12')
    short = next(result for result in monthly if result['source'] == 'short')
    assert short['status'] == 'error'
    assert short['error'] == 'month-end timeout'
    health = json.loads((base / '2026-12/_health.json').read_text())
    assert f'short: {diagnostic}' in health['warnings']
    assert len(prep_items(str(base / '2026-12'), str(tmp_path / 'prepped.json'))) == 2


def test_rerun_after_the_month_was_covered_is_not_a_gap(tmp_path):
    assert gaps_between(
        tmp_path,
        snapshot('2027-01-02T11:00:00+00:00', True, a='2026-12-31'),
        snapshot('2027-01-08T11:00:00+00:00', False),
    ) == []


def test_interrupted_monthly_save_keeps_the_earlier_file(tmp_path):
    from src.collect.fetchers.base import FetchResult
    from src.collect.fetchers.rss import RSSFetcher

    fetcher = RSSFetcher('monthly', {})
    path = Path(fetcher.save(FetchResult('monthly', '2026-12-01T05:00:00Z', []), str(tmp_path)))
    before = path.read_bytes()

    def interrupted(_, f, **__):
        f.write('{')
        raise OSError('synthetic write interruption')

    with patch('src.collect.fetchers.base.json.dump', side_effect=interrupted):
        with pytest.raises(OSError):
            fetcher.save(FetchResult('monthly', '2026-12-01T06:00:00Z', []), str(tmp_path))
    assert path.read_bytes() == before


def test_overlapping_monthly_saves_publish_complete_files(tmp_path):
    from src.collect.fetchers.base import FetchResult
    from src.collect.fetchers.rss import RSSFetcher

    fetcher = RSSFetcher('monthly', {})
    older = FetchResult('monthly', '2026-12-01T05:00:00Z', [])
    newer = FetchResult('monthly', '2026-12-01T06:00:00Z', [])
    dump = json.dump

    def overlapping_dump(payload, file, **options):
        if payload['fetched_at'] == older.fetched_at:
            file.write('{')
            file.flush()
            path = fetcher.save(newer, str(tmp_path))
            file.write('}')
            file.flush()
            assert json.loads(Path(path).read_text()) == newer.to_dict()
            file.seek(0)
            file.truncate()
        dump(payload, file, **options)

    with patch('src.collect.fetchers.base.json.dump', side_effect=overlapping_dump):
        path = fetcher.save(older, str(tmp_path))
    assert json.loads(Path(path).read_text()) == older.to_dict()


def test_concurrent_ledger_updates_preserve_each_source(tmp_path):
    from src.collect.history import record_coverage

    ledger = tmp_path / '_captures.json'
    ledger.write_text('{}')
    first_read = Event()
    second_started = Event()
    second_finished = Event()
    read_text = Path.read_text
    coverage = {'window_start_reached': True, 'gaps': []}

    def paused_read(path, *args, **kwargs):
        contents = read_text(path, *args, **kwargs)
        if path == ledger and not first_read.is_set():
            first_read.set()
            assert second_started.wait(5)
            second_finished.wait(0.5)
        return contents

    def second_update():
        second_started.set()
        record_coverage(tmp_path, 'second', coverage)
        second_finished.set()

    with patch.object(Path, 'read_text', paused_read), ThreadPoolExecutor(2) as pool:
        first = pool.submit(record_coverage, tmp_path, 'first', coverage)
        assert first_read.wait(5)
        second = pool.submit(second_update)
        first.result(timeout=5)
        second.result(timeout=5)
    assert json.loads(ledger.read_text()) == {'first': coverage, 'second': coverage}


def test_stale_ledger_update_preserves_recorded_gaps(tmp_path):
    from src.collect.history import record_coverage

    observed = {'after': '2026-12-03', 'before': '2026-12-05'}
    record_coverage(tmp_path, 'short', {'window_start_reached': True, 'gaps': [observed]})
    record_coverage(tmp_path, 'short', {'window_start_reached': True, 'gaps': []})
    ledger = json.loads((tmp_path / '_captures.json').read_text())
    assert ledger['short']['gaps'] == [observed]


def test_interrupted_health_write_keeps_the_previous_report(tmp_path):
    from src.collect.runner import _write_health_report

    path = Path(_write_health_report([], str(tmp_path)))
    before = path.read_bytes()

    def interrupted(_, file, **__):
        file.write('{')
        raise OSError('synthetic write interruption')

    with patch('src.collect.runner.json.dump', side_effect=interrupted):
        with pytest.raises(OSError, match='synthetic write interruption'):
            _write_health_report([], str(tmp_path))
    assert path.read_bytes() == before
