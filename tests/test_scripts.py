"""Stage scripts name their output after the issue, not after today (ticket 203)."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from src.files import write_atomic

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def project(tmp_path):
    """A throwaway copy, so the scripts' default paths stay out of the real folders."""
    for folder in ("scripts", "src"):
        shutil.copytree(ROOT / folder, tmp_path / folder, ignore=shutil.ignore_patterns("__pycache__"))
    (tmp_path / "data/drafts").mkdir(parents=True)
    python = tmp_path / ".venv/bin/python"
    python.parent.mkdir(parents=True)
    python.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    python.chmod(0o755)
    return tmp_path


def run(project, script, *args):
    return subprocess.run(["bash", str(project / "scripts" / script), *args],
                          cwd=project, capture_output=True, text=True)


def test_older_issue_keeps_its_own_month(project):
    curated = project / "data/drafts/curated_2026-04.json"
    curated.write_text(json.dumps([{"title": "T", "summary": "S.", "section": "policy",
                                    "url": "https://example.com", "source": "s", "relevance": 5}]))
    drafted = run(project, "curate-draft.sh", "data/drafts/curated_2026-04.json")
    assert drafted.returncode == 0, drafted.stderr
    draft = project / "data/drafts/2026-04-SPECTRA.md"
    assert draft.read_text().startswith("# SPECTRA - APRIL 2026\n")
    rendered = run(project, "render.sh", "data/drafts/2026-04-SPECTRA.md")
    assert rendered.returncode == 0, rendered.stderr
    assert [p.name for p in (project / "output").iterdir()] == ["2026-04-SPECTRA.pdf"]


def test_unknown_section_leaves_no_draft(project):
    curated = project / "data/drafts/curated_2026-04.json"
    curated.write_text(json.dumps([{"title": "T", "summary": "S.", "section": "news"}]))
    drafted = run(project, "curate-draft.sh", "data/drafts/curated_2026-04.json")
    assert drafted.returncode != 0
    assert "curated items need one of these sections" in drafted.stderr
    assert not (project / "data/drafts/2026-04-SPECTRA.md").exists()


ITEM = {"title": "T", "summary": "S.", "section": "policy", "url": "https://example.com",
        "source": "s", "relevance": 5}


def test_rebuilt_draft_carries_the_coverage_note_from_health(project):
    (project / "data/drafts/curated_2027-01.json").write_text(json.dumps([ITEM]))
    month = project / "data/sources/2027-01"
    month.mkdir(parents=True)
    (month / "_health.json").write_text(json.dumps({"content_window": {"start": "2026-12-01"}, "sources": [
        {"source": "google_ai_blog", "status": "partial", "window_start_reached": False}]}))
    for _ in range(2):
        drafted = run(project, "curate-draft.sh", "data/drafts/curated_2027-01.json")
        assert drafted.returncode == 0, drafted.stderr
        assert "did not reach back to December 1: Google AI blog." in (
            project / "data/drafts/2027-01-SPECTRA.md").read_text()


def test_missing_health_is_said_aloud(project):
    (project / "data/drafts/curated_2027-01.json").write_text(json.dumps([ITEM]))
    drafted = run(project, "curate-draft.sh", "data/drafts/curated_2027-01.json")
    assert drafted.returncode == 0 and "WARNING no source health" in drafted.stderr


def test_cut_off_draft_makes_no_pdf(project):
    (project / "data/drafts/2027-01-SPECTRA.md").write_text("# SPECTRA - JANUARY 2027\n\n**Security Pol")
    rendered = run(project, "render.sh", "data/drafts/2027-01-SPECTRA.md")
    assert rendered.returncode != 0 and "holds no stories" in rendered.stderr
    assert not list((project / "output").glob("*.pdf"))


def test_preparing_a_month_without_items_fails(project):
    prepared = run(project, "curate.sh", "data/sources/nonexistent")
    assert prepared.returncode != 0 and "no collected items" in prepared.stderr


def test_write_cut_short_keeps_the_last_good_file(tmp_path, monkeypatch):
    target = tmp_path / "draft.md"
    write_atomic(target, "good")
    monkeypatch.setattr("src.files.os.replace", lambda *args: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        write_atomic(target, "half")
    assert target.read_text() == "good" and [f.name for f in tmp_path.iterdir()] == ["draft.md"]
