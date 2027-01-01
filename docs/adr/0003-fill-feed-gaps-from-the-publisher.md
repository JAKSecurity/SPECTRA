# Fill a feed's gaps from the publisher's own list, and capture daily

Date: 2027-01-01. Ordered by Jeff on the January issue: fix the two incomplete sources first, then run it again.
Changes the cadence in ADR 0002 and takes up what it set aside ("archive or sitemap integrations").

## Context

January's issue had to say that two sources were incomplete.

- CISA's feed keeps 30 entries. It published 33 between our captures of December 15 and 18, and three fell out.
- Google's AI blog feed keeps 20, about three weeks. Its capture began on December 29, so early December was gone.

The entries are not gone from the publishers' sites. Checked on December: CISA's advisory index and its public list hold
all 66 entries we had captured except one address CISA has since renamed, plus exactly three more (ICSA-26-349-01, -07
and -11). Of 84 posts in Google's sitemap dated since our first captured one, the page tag "AI" marks the 22 the feed gave
us and no other; three posts of December 3 were missing.

## Decision

- The monthly run fills the gap itself. When a captured source is still short after the month is over, it reads the
  publisher's list, saves the missing entries as one more capture, and notes in the health file what it did. The issue then
  has no gap to disclose (`src/collect/archive.py`).
- The list must agree with the captures: if it lacks more than one in twenty of them, or cannot be read, nothing is
  certified and the issue says the source is incomplete, as before.
- Captures run every day at 06:00 instead of Tuesday and Friday. The feeds stay the main way in; the lists are the repair.
- `python -m src.collect.repair --report-month YYYY-MM` does the same for a month already collected, without fetching the
  feeds again, which by then have moved on.

## Limits

- CISA's advisories are matched by number, which holds the day of first release. The feed now and then shows an old
  advisory again when it is updated (three times since August); such a repeat is not looked for.
- Nextgov and Dark Reading have no reader. Daily capture covers them, and Dark Reading's archives answer 403.
- CISA's robots file asks for a minute between pages, so a repair of that source takes two to four minutes.

## Rejected

- Daily capture alone. It would have saved the CISA entries, but not a month when the workstation was off or a source was added
  late, and it could not repair December.
- Reading the lists every month and dropping the feeds. Page layouts change more often than feeds do.
