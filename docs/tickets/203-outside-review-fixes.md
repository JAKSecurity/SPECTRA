# 203: Outside review: lost, misread or undisclosed source data

**Status**: In Progress  **Priority**: P1  **Type**: Bug
**Created**: 2026-12-26
**Capability**: C3
**Waiting on**: Jeff's go-ahead to merge branch `claude/203-ready`; check 2026-12-29

## For Jeff: what a yes changes (2026-12-27)

**What you would approve.** One branch, `claude/203-ready`, holding every fix below plus the later ones. The capture timer
(Tuesday and Friday 06:00) and the monthly run use this folder directly, so the merge is live at once. It sends nothing and
changes no published issue. After it, SPECTRA says when a source answered only in part, retries Congress.gov three times
within a hard three-minute limit, captures the Google AI blog twice a week, and stops the draft instead of silently dropping an item.

**If it is not merged before December 31.** The January issue is collected about midnight Eastern that night by the old code.
It would still be produced, and it would still report the known CISA gap of December 14 to 15. But one Congress.gov site
error, as seen on December 26, loses the month's legislation. A cut-off feed can pass as complete, and an item with an
unknown section vanishes from the draft. Merging before Tuesday, December 29, 06:00 also gets one Google AI blog capture
before month end. The blog will be marked partial either way, because its feed no longer reaches back to December 1.

**Risk of merging.** New code runs unattended a few days later. All 292 tests pass, and a dry January run on made-up data
gave the right window, sources and warnings. Real December captures, replayed from a copy, gave the same result as today's code.

**Merge step**, from `/home/jak3676/src/JAKSecurity/SPECTRA` on a clean `main`:

```bash
git fetch && git merge --ff-only origin/main && git merge --no-ff origin/claude/203-ready -m "203: merge the outside review fixes" && git push
```

**Way back**, if that merge is still the latest commit (otherwise put its commit ID in place of `HEAD`):

```bash
git revert --no-edit -m 1 HEAD && git push
```

Merge and way back were both rehearsed in a throwaway copy; the way back restored `main` exactly, and the old code could
still collect into a folder the new code had written.

**One harmless oddity.** The first capture after the merge writes its health report to `_capture_health.json`, because the
December 25 report lacks the new mark. The monthly run writes the normal `_health.json` again.

## Summary

Codex (`gpt-6.2-sol`, read-only) reviewed the capture and health code, the
fetchers, and the draft and PDF steps, then took a second look at the fixes.
Every finding that was fixed was first reproduced. The fixes are on branch
`reset/CXS`, four commits, now part of `claude/203-ready`. They are not merged: the capture
timer (Tuesday and Friday 06:00) and the monthly automation run straight from
this checkout, so a merge to `main` is live at once.

Replies, unchanged: `docs/reviews/2026-12-26-203-codex-part1-capture.md`,
`-part2-fetchers.md`, `-part3-draft-and-pdf.md`, `-part4-second-look.md`.

## Fixed on the branch

- **Capture gaps.** Two captures that meet on one busy day but share no entry
  now count as a gap; dates alone hid it. Also an empty first capture, a final
  fetch holding only next month, and a cut-off capture that seemed to reach the
  start of the month. Quiet feeds and late reruns no longer raise false gaps.
- **Incomplete answers.** Error pages, cut-off feeds, missing lists and counts
  that do not add up now make a source `partial` or `error` instead of `ok`.
- **Federal Register window.** The API ignores the "before" filter SPECTRA
  sent, so documents from after the month came in: 50 in the August source
  folder, 13 in September, 6 in November. The filter is now one it obeys, with
  a local check behind it.
- **Feeds.** Atom entries with only an updated date, RSS 1.0 dates, relative
  links, and distinct entries without a feed ID.
- **Torn files.** The monthly save is atomic, like the captures.
- **Draft.** An item with an unknown section stops the draft and is named; it
  used to vanish.
- **PDF.** Plain sentences, lists, separate paragraphs, cover notes, links with
  parentheses, several links on a line and links in text all survive. Missing
  characters are replaced safely or reported.
- **Older issues.** `scripts/render.sh` and `scripts/curate-draft.sh` take the
  month from the draft, so an older issue cannot overwrite this month's PDF or
  carry its date.

## Checked

- New tests cover the fixes and fail on the code before them (one is only a guard).
- The five kept issues, rendered again, hold the same words as the published
  PDFs (the first three also gain the repository line added since).
- The live read-only check for the January issue ran on 2026-12-26. Congress.gov
  failed on some tries with site errors and then worked: 4 items, 20 pages.

## Declined, with reasons

- *A timer run that catches up after month end files under the next issue*: the
  monthly run on the 1st fetches the same feeds, and any loss is reported.
- *Overlapping runs can drop a recorded gap*: the next assessment finds it again.
- *`_captures.json` omits a failed attempt*: `_health.json` records it.
- *A pinned entry can hide a gap*: no pin or out-of-order entry in 38
  consecutive capture pairs; the stricter rule would report a false gap whenever
  a publisher withdraws its newest story.
- *An entry re-dated by its publisher can look like a gap*: a new date moves it
  to the top of the feed, so it proves nothing about what lay between.
- *Second date filter in preparation*: fixed at the fetch; only Federal Register
  ever saved records outside the window.
- *Only the best 20 items of a section are printed*: deliberate; the PDF now
  shows the note that says so.
- *Entries without a readable date in a feed*: left out with a note, because
  Dark Reading always carries one undated event advert.
- *Same headline, link and day but no feed ID; feeds that declare their own
  entities; drafts with non-standard file names*: none occur in SPECTRA.

## Open

- [ ] Merge `claude/203-ready` (steps at the top), best before Tuesday 2026-12-29 06:00 and in any case
      before the January issue is collected on 2027-01-01 (about 05:00 UTC).
- [ ] January's issue must disclose a real CISA gap: entries between 2026-12-14
      and 2026-12-15 rolled off its 30-entry feed between two captures.
- A stuck name lookup is the one wait the three-minute limit cannot cut; the
  system's own resolver ended it after 10 seconds in a test.
- One unreadable file in the issue's folder still stops preparation, loudly.
  Files are published whole, so this needs outside damage.
- Text in scripts the PDF fonts lack (Japanese, for one) prints as squares, now
  with a warning.

## Added on 2026-12-27

- Codex built two more commits (`a5bb968`, `04afd9c`): Google AI blog capture,
  Congress.gov retries, earlier capture problems kept in the final health file,
  and nine of ten findings from a Gemini review (`docs/reviews/2026-12-27-203-gemini-review.md`,
  on the branch). Claude reviewed both closely and found nothing that blocks a merge.
- Claude fixed the tenth: an answer that trickled in ran 8 seconds against a
  1-second limit; it now stops at 1.0, encrypted or not. Gemini found two faults
  in the first version, both fixed (`docs/reviews/2026-12-27-203-gemini-time-limit.md`).
