# 204: January rehearsal: what a dry run of the issue turned up

**Status**: In Progress  **Priority**: P1  **Type**: Bug
**Created**: 2026-12-29
**Capability**: C3
**Waiting on**: the January issue, collected about midnight Eastern on December 31; check 2027-01-01

## Live since 2026-12-29

Jeff approved the merge that morning (`c06f4e9`). The monthly run uses this folder, so it was live at once.
All 304 tests pass on `main`. To check in January: the coverage note names both sources below, without anyone writing it by hand.

**Way back for the code:** `git checkout 5551d17 -- src scripts tests && git rm -q src/files.py`, then commit and push.

## Summary

Codex (`gpt-6.3-astra`) rehearsed the January 2027 issue on copies of the real data and reported ten finds:
`docs/reviews/2026-12-29-january-rehearsal-codex.md`. The month, dates and item counts are right. The monthly run
already reviews its own pages and has written the coverage note by hand each time it was due, so these are weak
spots, not a broken issue.

## Fixed

| Find | Fix |
|---|---|
| Rebuilding a draft drops the source coverage note, and nothing says so | `coverage_note` in `src/curate/draft.py` writes it from `_health.json` each time. For January: the CISA gap of December 14 to 15, and the Google AI blog, whose feed starts at December 7 |
| A write cut short destroys the last good draft or PDF | `src/files.py`: the old file is replaced only by a whole new one |
| A cut-off draft renders as an issue with no stories; an empty month prepares "successfully" | Both now stop with a plain message |
| A section bar alone at the foot of a page (patched by hand in December) | The bar stays with its first entry |
| An accent sent as a separate character prints as a square | Characters are composed first |

Twelve tests added. The December issue and a mock January issue were built from real data in a scratch copy.

## Left, none expected in January

- Two collection runs for one issue at the same moment can leave health that does not match the files. Only one is scheduled.
- A story corrected between two collection days of a monthly-only source keeps the older wording. Needs a second run on a later day.
- A second page that cannot be decoded at all loses the good first page of that source. The source shows as failed, so the note says so.
- A markdown table in a summary prints as bars. No issue has had one.
- Letters such as Ł print as a square, with a warning at render time.
- Feed entries without identifiers could be counted twice after the 203 parser change. Checked on the real December 29
  captures: Nextgov, the case tried, stays at 21 items.
