# SPECTRA Backlog

> **Status: Complete.** All four capabilities are delivered. External email and Discord delivery remains a separate approval-gated action. Per-phase checklist is preserved below as historical record.

## Capabilities

| ID | Name | Status | Phase | Priority | Depends On | Description |
|----|------|--------|-------|----------|------------|-------------|
| C1 | Foundation | Delivered | Phase 1 | P1 |  | Python project + collect/curate/render pipeline + first test issue (sources, dedup, markdown→PDF, scheduled task wiring) |
| C2 | Full source coverage | Delivered | Phase 2 | P1 | C1 | Federal Register, Congress.gov, CISA KEV, AI vendor/news feeds, Executive Orders, FedRAMP, The Record, RSS hygiene, monthly cadence |
| C3 | Automation & polish | In Progress | Phase 3 | P2 | C2 | Branded PDF template, relevance scoring + keyword tuning, source health monitoring with empty-source warnings |
| C4 | Integration | Delivered | Phase 4 | P1 | C3 | projects.yaml + briefing integration, scheduled monthly run, email + Discord delivery, Brain entry, TELOS Live Pulse |

## Active

| ID | Title | Status | Priority | Capability | Ticket |
|----|-------|--------|----------|------------|--------|
| 001 | congress_gov source returns 0 items (chronic since first run, 2026-04) | Delivered | P2 | C3 | Y |
| 002 | openai_blog source regressed to 0 items in 2026-06 (was ~929) | Delivered | P2 | C3 | Y |
| 003 | cisa_alerts source returned 0 items in 2026-07 (regression; 30/mo Apr-Jun) | Delivered | P2 | C3 | Y |
| 004 | congress_gov returns bills but keyword/date filters not applied (relevance) | Delivered | P2 | C3 | Y |
| 201 | Congress.gov resolutions link to the bill URL path instead of the resolution path | Delivered | P3 | C3 | Y |
| 200 | Restore SPECTRA after post-Claude automation cutover omission | Delivered | P1 | C4 | Y |
| 202 | Close out frequent capture for short feeds (ADR 0002): timer verified, held branch removed, diagram regenerated | Delivered | P2 | C3 | Y |
| 203 | Outside review: lost, misread or undisclosed source data (live since 2026-12-27; longer Congress.gov limit live since 2027-01-01) | Delivered | P1 | C3 | Y |
| 204 | January rehearsal: coverage note written from health, no half-written drafts, section bars kept with their stories (live since 2026-12-29; checked on the January issue) | Delivered | P1 | C3 | Y |
| 205 | CISA alerts and the Google AI blog came up short: gaps are filled from the publishers' own lists, and captures run daily | In Progress | P1 | C3 | Y |

_The Codex-native monthly automation is active and produces review artifacts; external delivery remains approval-gated. Source-health detection works (warnings fire). Feed-repair tickets 001-004 delivered (003 and 004 on 2026-10-26, live-verified). Frequent capture (ADR 0002) runs Tuesday and Friday from a workstation user timer since 2026-11-09. Ticket 201 (resolution links) delivered 2026-12-22, checked against the addresses Congress.gov's API publishes. Tickets 203 (outside review fixes) and 204 (January rehearsal fixes) were checked on the January issue and delivered 2027-01-01._

## Historical detail (pre-canonicalization)

The original phase-by-phase checklist below preserves what was delivered in each phase. Going forward, work units are tracked as `## Active` rows and capability rows above; this section is read-only.

## Phase 1: Foundation (COMPLETE)

- [x] Set up Python project (requirements.txt)
- [x] Build NIST CSRC fetcher (RSS)
- [x] Build CISA alerts/advisories fetcher (RSS)
- [x] Build RSS news fetchers (CyberScoop, Nextgov/FCW, Dark Reading)
- [x] Build source config system (config.yaml)
- [x] Build collect runner (orchestrates fetchers, handles failures)
- [x] Build curate prep pipeline (load, dedup, write prepped JSON)
- [x] Build curate scheduled task (spectra-curate, Claude Code subscription)
- [x] Build curate draft assembly (markdown from curated JSON)
- [x] Build PDF template (reportlab, SPECTRA branding)
- [x] Build render pipeline (markdown -> PDF)
- [x] Produce first test SPECTRA issue from real sources

## Phase 2: Full Source Coverage (COMPLETE)

### Added Sources
- [x] Fix NIST CSRC fetcher (switched to working publications feed)
- [x] Federal Register API fetcher (keyword-filtered)
- [x] Congress.gov API fetcher (cybersecurity bills)
- [x] CISA KEV catalog JSON fetcher
- [x] AI vendor blogs (OpenAI, DeepMind, Google AI) RSS fetchers
- [x] AI news feeds (The Verge AI, MIT Tech Review AI) RSS fetchers
- [x] The Record RSS fetcher
- [x] Executive Orders RSS fetcher (whitehouse.gov)
- [x] FedRAMP Notices + Changelog RSS fetchers

### Skipped (covered by existing sources)
- NSA cybersecurity advisories — co-published with CISA (already fetched)
- DoD CIO / CDAO — covered by Nextgov, CyberScoop, The Record
- NIST AI RMF / AISI — too infrequent, covered by news when it happens
- AI.gov — low signal, covered by AI news feeds
- NIST NVD API — CISA KEV already covers actively exploited CVEs
- Conference scrapers — Claude knowledge supplements in scheduled task
- OMB memoranda — most appear in Federal Register (already fetched)
- DISA STIG updates — quarterly, blocks automated access

### Quality Improvements
- [x] Strip HTML from RSS summaries at fetch time
- [x] Simplified to monthly cadence (no weekly collect / cross-week dedup)

## Phase 3: Automation & Polish (COMPLETE)

- [x] Refine PDF template (colored section bars, page numbers, branded footer)
- [x] Source relevance scoring and keyword tuning (scoring criteria in scheduled task prompt, consolidation guidance)
- [x] Error reporting and fetch health monitoring (_health.json report, empty source warnings)

## Phase 4: Integration (COMPLETE)

- [x] Update projects.yaml (status active, path/tracking_file set)
- [x] Morning briefing integration (last day: "report coming tomorrow", 1st: status check)
- [x] Schedule spectra-curate for 5AM on 1st of each month
- [x] Email delivery with PDF attachment (added --attach to send_email.py)
- [x] Discord delivery to dedicated SPECTRA channel (--webhook-name flag added to send_discord.py)
- [x] Quality checks in curate task (empty sections, HTML, relevance scores, source health, dupes)
- [x] Register in Brain as cross-project knowledge entry
- [x] SPECTRA nudges in reconcile-tiers (overdue digest, source health warnings)
- [x] TELOS Live Pulse integration (automatic via projects.yaml tag update)

### Setup required
- [x] Create Discord channel for SPECTRA and store webhook as DISCORD_SPECTRA_WEBHOOK in keyring

## Links

[001]: docs/tickets/001-congress-gov-zero-items.md
[002]: docs/tickets/002-openai-blog-zero-items.md
[003]: docs/tickets/003-cisa-alerts-zero-items.md
[004]: docs/tickets/004-congress-gov-keyword-filter.md
[201]: docs/tickets/201-congress-resolution-links.md
[203]: docs/tickets/203-outside-review-fixes.md
[200]: docs/tickets/200-post-claude-automation-cutover.md
