"""Stage scripts name their output after the issue, not after today (ticket 203)."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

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
