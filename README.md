# SPECTRA

**Security Policy, Emerging Cyber Threats, Research & AI**

SPECTRA is an AI-automated monthly cybersecurity policy digest. It collects from 16 public government and industry sources, uses Codex to categorize and summarize items, and renders a branded PDF report in a single scheduled run.

Built for DoD/federal cybersecurity practitioners who need to stay current on policy, threats, and AI developments without manually scanning dozens of feeds.

## What It Produces

A monthly PDF digest with seven sections:

| Section | What's Covered |
|---------|---------------|
| **Executive Summary** | Top 5 items by relevance |
| **Policy & Compliance** | Agency actions, EOs, CISA directives, FedRAMP, CMMC |
| **Publications & Standards** | NIST SPs, CISA guides, strategy docs |
| **Threats & Incidents** | Breaches, APT campaigns, KEVs, ICS advisories |
| **AI & Agentic Developments** | Frontier models, AI policy, agentic capabilities |
| **Legislative Highlights** | Bills with significant movement only |
| **Upcoming Conferences** | 5-10 events for the next 2-3 months |

Each section is limited to the top 20 items by relevance score. Items are scored 1-10 based on direct impact to federal cyber practitioners.

## Sources (16)

**Government (8):** NIST CSRC, CISA Alerts, CISA KEV Catalog, Federal Register API, Congress.gov API, Executive Orders, FedRAMP Notices, FedRAMP Changelog

**Industry News (4):** CyberScoop, Nextgov/FCW, Dark Reading, Krebs on Security

**AI (4):** OpenAI Blog, Google AI Blog, DeepMind Blog, MIT Technology Review AI

All sources are public and unclassified. See `src/collect/config.yaml` for the full configuration.

## Pipeline

![SPECTRA architecture](docs/diagrams/architecture.svg)

The pipeline runs through the Codex `SPECTRA Monthly Report` automation. Codex reads the raw items, categorizes each into the appropriate section, writes a 2-3 sentence summary, scores relevance, consolidates duplicate stories, and assembles the markdown draft and PDF for review. External delivery remains a separate, approval-gated step.

## Setup

### Prerequisites

- Python 3.10+
- Codex desktop (for scheduled curation and report review)

### Install

```bash
git clone https://github.com/JAKSecurity/SPECTRA.git
cd SPECTRA
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

### Run Manually

```bash
# 1. Collect from all sources
PYTHONPATH="." python -m src.collect.runner src/collect/config.yaml data/sources

# 2. Prep (load + dedup)
PYTHONPATH="." python -m src.curate.curate data/sources/2026-04 data/drafts/prepped_2026-04.json

# 3. Curate -- the Codex monthly automation handles model-backed curation

# 4. Render to PDF
PYTHONPATH="." python -m src.render.render data/drafts/2026-04-SPECTRA.md output/2026-04-SPECTRA.pdf
```

### Read-only Source Check

```bash
.venv/bin/python scripts/check-source-window.py --all --report-month 2026-11
```

The issue month `2026-11` checks October content. `--all` checks every enabled
source in configuration order; omit it to check only `cisa_alerts` and
`congress_gov`. Each line shows the item count, earliest/latest published dates,
and `ok`, `zero`, `partial`, `failed`, or `unavailable`, followed by summary totals.
Coverage is `partial` when the page cap is reached or the window start is not
reached, using the same criteria as collection health (including zero-item
partial results). Unknown coverage alone does not imply `partial`. Failed
and unavailable checks show an unknown count. Exit status is 1 for either of
those statuses, otherwise 0 (including partial coverage and verified zero results). The command makes
one fetch attempt per source and writes no collection or report files.

### Collection Health

Collection writes `_health.json` in the issue month's source directory with per-source `pages_fetched`, `page_cap_reached`, and `window_start_reached` (true after seeing a dated entry strictly before the window start, a server-bounded publication-date query, or a complete catalog download; null means unknown). Federal Register counts parsed result pages and reports its ten-page cap when a next page remains. CISA Known Exploited Vulnerabilities (KEV) is one complete catalog download (one page, no cap). Congress.gov counts parsed bill pages; its server bounds apply to updates, so the action-date boundary stays unknown unless an older action is observed. Congress.gov retains its existing error on a page cap with more results, rather than returning partial items.
Source status is `ok` when no coverage shortfall is reported, `partial` when the page cap was reached or the window start was not reached, `unavailable` when Congress.gov has no readable key (item count null, not zero), or `error` when collection raises; `ok` with unknown coverage does not certify a complete month.
A source is also `partial` when its answer was incomplete: a page that is malformed, cut off or not a feed, or fewer distinct records than the publisher's own count. `problems` lists the reasons and the warnings repeat them. If the first page is unusable the source is an `error`; if a later page is, the good pages are kept. `notes` holds remarks that are not coverage gaps, such as entries without a publication date that were left out.
Existing summary totals retain successful collections, including partial sources and their items, while separate `partial` and `unavailable` counts and warnings expose coverage gaps; unavailable sources are excluded from empty-source and item totals.

### Daily Short-feed Capture

Capture Cybersecurity and Infrastructure Security Agency (CISA) advisories,
Nextgov, Dark Reading and the Google artificial intelligence (AI) blog every
day at 06:00 local time. The Google feed retains only 20 entries. The
schedule is documented in `docs/adr/0003-fill-feed-gaps-from-the-publisher.md`.
Curation, review and delivery run monthly.

Manual capture: `.venv/bin/python -m src.collect.capture`. The local calendar
date selects the issue. A November 10 capture writes to `data/sources/2026-12/`
with the November content window. December captures feed January's issue.
Each capture has a timestamp and unique suffix,
including repeated runs on the same day. Complete capture files are published
atomically; interrupted writes remain ignored `.tmp` files. Monthly collection keeps its per-day
filename. Preparation merges captured sources by source and publisher identity,
keeping the version with the latest fetch timestamp even if its reader URL
changed, then applies the existing URL deduplication.

Capture writes `_captures.json` with each source's aggregate boundary and dated
rollover gaps (retained once observed), and `_health.json` for the capture command's selected sources.
Monthly collection writes the full source list to `_health.json`. If a capture
runs after monthly health has been written for the issue, it saves its own
health to `_capture_health.json` and preserves the monthly report. Raw snapshots
retain their own boundary evidence. For sources with capture snapshots, health
is `ok` only if an undamaged snapshot reached before the window start and there
are no rollover gaps or unresolved capture problems. The monthly health file
keeps dated warnings for malformed or failed captures. A later undamaged fetch
that reaches before the window start establishes recovery for those capture
problems, and their dated diagnostics appear as notes. A failed monthly fetch
still reports an error.
A gap is reported when a snapshot no longer reaches the window start and shares
no entry (same identity and date) with the one before it, so both can hold the
same busy day and still have lost entries between them. Snapshots taken after
the month was covered to its end cannot add a gap.

For CISA and the Google AI blog (`archive:` in the configuration), the monthly run
fills such a gap itself once the month is over. It reads the publisher's own list,
saves the missing entries as one more capture file, and the source is then `ok`,
with a note saying what was made good. If the list cannot be read, or does not match
what was captured, the source stays `partial` and the issue says so. A CISA repair
takes two to four minutes, because its robots file asks for a minute between pages.
To repair a month that is already collected, without fetching its feeds again:

```bash
.venv/bin/python -m src.collect.repair --report-month 2027-01
```

Counts in health and the checker describe the current fetch, while preparation
merges retained items. Empty or undated snapshots cannot establish overlap. If
one follows the last verifiable snapshot, health warns that the remaining
coverage is unverified. The check detects observed rollovers.
Folders without captures retain the previous health and preparation behavior.
The read-only checker uses retained snapshots too; `--source-dir PATH` overrides
its default issue folder without writing files.

Congress.gov retries a page after transient connection failures, timeouts,
interrupted response bodies and retryable server responses. It waits one second
before the second attempt and two seconds before the third. All pages
and attempts share a 15-minute budget, and a request still running when it
ends is cut off, even if data is still arriving. An exhausted request or budget
is reported as an error.

Install **after review** (these files are shipped only; no service is installed
or started by the implementation). The service fixes `WorkingDirectory` to
`/home/jak3676/src/JAKSecurity/SPECTRA` and the interpreter in `ExecStart` to
`/home/jak3676/src/JAKSecurity/SPECTRA/.venv/bin/python`. Copying the units from
another checkout does not change those paths. Before copying or enabling them,
check that the working directory exists and the interpreter exists and is executable:

```bash
test -d /home/jak3676/src/JAKSecurity/SPECTRA
test -x /home/jak3676/src/JAKSecurity/SPECTRA/.venv/bin/python
```

If this is a fresh checkout without an environment, create it from that
checkout's root before continuing:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

Verify an existing environment rather than recreating it: check the interpreter
above and its installed dependencies against `requirements.txt`;
`.venv/bin/python -m pip check` checks for dependency conflicts. If installing
elsewhere, edit both `WorkingDirectory` and the interpreter path in `ExecStart`
in `deploy/systemd/spectra-capture.service`, then check those adjusted paths.

A user timer runs only while the user's systemd manager is running. Without
lingering, login may be the next time that manager starts; enabling the timer
alone does not keep it running while logged out. `Persistent=true` catches up
one missed capture at the next manager start and timer activation. It does not
wake a powered-off machine or provide execution while logged out. If Jeff wants
runs while logged out, `loginctl enable-linger` is the optional host setting
that keeps the user manager available at boot and after logout; choose that
separately. Catch-up cannot recover articles that have already rolled out while
the workstation was off.

From the prepared repository root, copy and enable the units:

```bash
mkdir -p ~/.config/systemd/user
cp deploy/systemd/spectra-capture.service deploy/systemd/spectra-capture.timer ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now spectra-capture.timer
```

After enabling, verify that `spectra-capture.timer` is listed with its next run
and activates `spectra-capture.service`:

```bash
systemctl --user list-timers spectra-capture.timer
```

After a capture runs, check `data/sources/YYYY-MM/` under the service's working
directory, where `YYYY-MM` is the next issue month (for example, a November run
writes to `data/sources/2026-12/`). It contains timestamped capture snapshots,
`_captures.json` and `_health.json`. A failed command exits nonzero for inspection with
`journalctl --user -u spectra-capture.service`. Dated gap warnings also appear
there. No email or Discord delivery is performed by capture.

### Automated Monthly Run

The Codex `SPECTRA Monthly Report` automation runs at 5 AM on the first of each month. It collects the previous calendar month's sources, curates the report, renders the PDF, and presents the artifacts for review. Email and Discord delivery occur only after approval.

### Tests

```bash
python -m pytest tests/ -q
```

Tests cover fetchers, prep/dedup, draft assembly, and PDF rendering.

## Project Structure

```
src/
  collect/          Source fetcher modules and config
    config.yaml     Source URLs, types, category hints
    runner.py       Orchestrates fetchers, writes health report
    fetchers/       One module per source type (RSS, Federal Register API, etc.)
  curate/           Item loading, dedup, and draft assembly
  render/           PDF template and rendering (reportlab)
scripts/            Shell entry points for each stage
tests/              Offline tests (pytest)
docs/               Design spec and backlog
```

## License

[MIT](LICENSE)
