# SPECTRA -- Security Policy, Emerging Cyber Threats, Research & AI

AI-generated monthly cybersecurity policy digest for DoD/federal practitioners.

## Constraints

- **Public/unclassified sources only** -- no classified or CUI
- **Monthly cadence** -- the report is monthly; policy doesn't move fast enough to justify more.
  Four short-history feeds are captured every morning between runs when the shipped user timer is installed
  (`docs/adr/0002-frequent-capture-for-short-feeds.md`). If CISA or the Google AI blog is still short after the month,
  the monthly run fills it from the publisher's own list (`docs/adr/0003-fill-feed-gaps-from-the-publisher.md`, Jeff 2027-01-01).

## Pipeline

```
1. SPECTRA Monthly Report      -> collect, prep, curate, draft, render (Codex automation)
2. [Human reviews draft + PDF in-session]
```

### Stage details

1. **Collect**: RSS fetchers pull from configured sources into JSON files
2. **Prep**: Load + deduplicate collected items into a single prepped JSON
3. **Curate** (scheduled task): Codex categorizes items into SPECTRA sections, writes summaries, and produces curated JSON and a markdown draft.
4. **Review**: Human reviews markdown draft before rendering
5. **Render** (on demand): Approved markdown -> PDF via reportlab
6. **Deliver**: Email (PDF attached) + Discord (#spectra-reports)

## Schedule

- **5 AM UTC (midnight Eastern) on 1st of each month**: the Codex `SPECTRA Monthly Report` automation produces review artifacts.
  It starts in this folder and runs unattended in Codex's workspace sandbox with approvals off. Network and its
  notes folder (`~/.codex/automations/spectra-monthly-report/`) come from the untracked `.codex/config.toml`
  here (`[sandbox_workspace_write]` with `network_access = true` and that folder in `writable_roots`; recreate it
  after a fresh clone); without that file, collection fails at its first write or fetch. `.git` stays read-only in the sandbox,
  so `git fetch` failing there is expected, not a reason to stop (AI Assistant security assessment, W9, 2026-11-17).
- **Last day of month**: Morning briefing note -- "SPECTRA report coming tomorrow"
- **1st of month**: Morning briefing note -- completion status or error flag

## Output Sections

1. Cover / Executive Summary
2. Policy & Compliance Updates
3. Publications & Standards
4. Threats & Incidents
5. AI & Agentic Developments
6. Legislative Highlights (significant movement only -- no full tracker)
7. Upcoming Conferences

### Source coverage note (Jeff, 2026-10-30)

When `_health.json` marks a source `partial`, the issue says so plainly: one
short "Source coverage" sentence in the Executive Summary naming those sources
and saying their feeds did not reach back to the start of the month, or, when the
health warning gives another reason (entries missed between captures, a cut-off
or incomplete answer), that reason in plain words. Web
research may still fill content gaps, but the note stays. Options considered:
`docs/plans/2026-10-29-short-feed-options.md`.

`scripts/curate-draft.sh` writes this note itself from the issue's `_health.json`
(ticket 204). Read it, make the wording plainer if needed, and check that it is in
the PDF. A rebuild writes it again and drops any other hand edit to the draft. It
does not mention a source that answered with zero items: add that by hand.
Leave the health file's `notes` out of the issue: a gap made good from the publisher's own list is no longer a
gap, and Dark Reading's undated entry is an advertisement for its own event (205, 2027-01-01).

## Tech Stack

- Python 3, feedparser, requests, reportlab
- Configuration: `src/collect/config.yaml`
- Scheduling: Codex recurring automation (`SPECTRA Monthly Report`)
- Delivery: Gmail SMTP + Discord webhook

## Project Structure

- `src/collect/` -- Source fetcher modules and config
- `src/curate/` -- Item loading, dedup, and draft assembly
- `src/render/` -- PDF template and rendering
- `data/sources/` -- Raw fetched content by month (gitignored)
- `data/drafts/` -- Prepped items, curated items, and markdown drafts (gitignored)
- `output/` -- Final rendered PDFs (gitignored)

## Design Spec

Full design document: `docs/superpowers/specs/2026-04-10-spectra-design.md`
