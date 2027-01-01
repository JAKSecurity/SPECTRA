# 205: CISA's alerts and the Google AI blog came up short in January

**Status**: Delivered  **Priority**: P1  **Type**: Bug
**Created**: 2027-01-01
**Capability**: C3
**Source**: Jeff, reviewing the January issue: fix the two incomplete sources first, then run it again

## What was wrong

- CISA's feed keeps 30 entries and published 33 between our captures of December 15 and 18. Three were lost.
- Google's AI blog feed keeps 20. Its capture began on December 29, so posts before December 7 were out of reach.

Both were disclosed in the issue, as designed, but nothing tried to get the entries back.

## Fix (`docs/adr/0003-fill-feed-gaps-from-the-publisher.md`)

- After the month is over, a captured source that is still short is filled from the publisher's own list: CISA's advisory
  index and public list, Google's sitemap. The list has to agree with what was captured, or the gap stays disclosed.
- Captures run daily instead of twice a week.
- `python -m src.collect.repair --report-month YYYY-MM` repairs a month already collected.

## Done when

- [x] Tests for each reader, for a list that no longer fits, and for the health and the issue's note.
- [x] January's two sources read complete, and the issue is made again without the coverage line (2027-01-01).
- [x] The daily timer is installed on the workstation (2027-01-01).
- [x] Merged and pushed, with Jeff's yes (2027-01-01). The February issue is the first whose monthly run can use it.

## January, 2027-01-01

The repair added three CISA advisories (ICSA-26-349-01 Malcolm, -07 Siemens COMOS, -11 Siemens SENTRON) and three Google
posts of December 3, and every one of the 16 sources now reads complete. None of the six belongs in the issue, so its 43
entries did not change; the coverage line is gone. Dark Reading's undated entry, also named in that line, is an
advertisement for an event in February.

Fixed on the way: the automatic summary cut a sentence at "H.R." and "S.", which now stay with their bill numbers.
