# 203: Outside review: lost, misread or undisclosed source data

**Status**: In Progress  **Priority**: P1  **Type**: Bug
**Created**: 2026-12-26
**Capability**: C3
**Waiting on**: Jeff's yes to merge `claude/203-congress-limit` before the February issue; check 2027-01-15

## Live since 2026-12-27

Jeff approved the merge that afternoon (`e03683f`). The capture timer and the monthly run use this folder, so it was live at once.

- All 292 tests pass on `main`. A read-only check of the real sources for the January issue read 16 of them, 413 items, none failed
  and two partial, both expected: the known CISA gap of December 14 to 15, and the Google AI blog, whose feed starts at December 3.
- The timer's own capture ran without error in a throwaway copy. Its first live run is Tuesday 2026-12-29 at 06:00.
- **Way back:** `git revert --no-edit -m 1 e03683f && git push`. It was rehearsed before the merge and restored the old `main` exactly.
- **One harmless oddity:** the first capture writes its health report to `_capture_health.json`, because the December 25 report
  lacks the new mark. The monthly run writes the normal `_health.json` again.

## Summary

Codex (`gpt-6.2-sol`, read-only) reviewed the capture and health code, the
fetchers, and the draft and PDF steps, then took a second look at the fixes.
Every finding that was fixed was first reproduced. The fixes are on branch
`reset/CXS`, four commits, now part of `claude/203-ready`. Merged on 2026-12-27.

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

- [x] Merge `claude/203-ready` (2026-12-27, `e03683f`).
- [x] First live capture: Tuesday 2026-12-29 at 06:00, Google AI blog included.
- [x] January's issue discloses the CISA gap of 2026-12-14 to 2026-12-15 (checked in the PDF, 2027-01-01).
- [ ] Merge the longer Congress.gov limit (below).
- A stuck name lookup is the one wait the collection limit cannot cut; the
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

## Added on 2027-01-01: the three-minute limit was too short

The January issue lost Congress.gov: "collection time limit reached". Congress.gov answers a page that was asked
for recently in under half a second, but a page nobody has asked for takes much longer. Timed 15 minutes later, the
first 15 of 20 pages took 0.4 seconds each, and the last five took 17 to 58 seconds. Most likely those 15 are the ones the
failed run had already fetched, so a first read of the month needs five minutes or more. The December 26 check
had been tried several times, which hid this.

- The limit is now 15 minutes, and one page may take 60 seconds instead of 30.
- New test: 20 slow pages are read to the end. It fails on the old limit.
- Tried on the real November records, read-only: 13 pages in 348 seconds, nothing missing. Two pages gave no answer
  in 60 seconds and came on the second try. At that pace a 20-page month needs about nine minutes.
- What January lost: three bills introduced and sent to committee (S 5981, HR 11575, S 6075). None is the significant
  movement the issue covers, and its coverage note says Congress.gov timed out.
