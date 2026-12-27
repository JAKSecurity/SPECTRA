I found eight reproducible defects in the checked-out revision `fc6117d`. The highest-impact one can overwrite a finished issue during a backfill. I reviewed the local artifacts, ran targeted checks in memory, and traced the shell defaults. No files changed and no network calls were made.

1. **Rendering an older draft can overwrite the current issue.** **Severity: silent loss.** [scripts/render.sh:18](/home/jak3676/.local/state/aia-orchestrator/worktrees/spectra-cxs/scripts/render.sh:18)  
   On December 26, `scripts/render.sh data/drafts/2026-11-SPECTRA.md` resolves the output to `output/2026-12-SPECTRA.pdf`, which already exists in the production checkout. The design specifies one PDF per issue month. I traced the command through to the renderer and verified both files exist. Derive the default output month from the input draft’s filename. **Confidence: high.**

2. **The required source-coverage disclosure disappears when written as a paragraph.** **Severity: silent loss.** [src/render/render.py:200](/home/jak3676/.local/state/aia-orchestrator/worktrees/spectra-cxs/src/render/render.py:200)  
   Remove only the leading `- ` from the November draft’s `**Source coverage**` line. I rendered both versions in memory. The bullet survived, and the paragraph disappeared without a warning. The source-coverage rule in `AGENTS.md` requires that disclosure in the Executive Summary. Accept and render prose blocks there. **Confidence: high.** :codex-file-citation{path="/home/jak3676/src/JAKSecurity/SPECTRA/data/drafts/2026-11-SPECTRA.md" purpose="source"}

3. **An unrecognized section silently drops a curated story.** **Severity: silent loss.** [src/curate/draft.py:68](/home/jak3676/.local/state/aia-orchestrator/worktrees/spectra-cxs/src/curate/draft.py:68), [src/curate/draft.py:98](/home/jak3676/.local/state/aia-orchestrator/worktrees/spectra-cxs/src/curate/draft.py:98)  
   In the December curated input, change the WEST conference’s section from `conferences` to `conference` and set its relevance to `0` to keep it out of the Executive Summary. I ran the assembler and got 39 story headings from 40 entries. The wrapper would still report 40. The draft-stage rule requires each item to reach its assigned section or get a diagnostic. Validate section keys before grouping and name the offending item. **Confidence: high.**

4. **The renderer drops story lists and flattens separate paragraphs.** **Severity: silent loss.** [src/render/render.py:192](/home/jak3676/.local/state/aia-orchestrator/worktrees/spectra-cxs/src/render/render.py:192)  
   Replace the first December story’s body with `First paragraph.\n\nSecond paragraph.\n\n- First action.\n- Second action.` In the in-memory PDF, both actions vanished and the two paragraphs became one. The approved-Markdown rule requires the text and its list and paragraph structure to survive. Keep separate blocks and render each block according to its type. **Confidence: high.**

5. **Preparation passes out-of-window records to curation.** **Severity: misread.** [src/curate/curate.py:18](/home/jak3676/.local/state/aia-orchestrator/worktrees/spectra-cxs/src/curate/curate.py:18)  
   Run preparation on the archived `data/sources/2026-11` folder. Its health report defines October 1 through November 1, exclusive, and marks the Federal Register source `ok`. I replayed preparation and confirmed that all six November 2 records, including document `2026-22385`, survived into the curation input. Enforce the issue’s content window during preparation and report the exclusions. **Confidence: high.**

6. **Japanese feed text renders as black squares.** **Severity: misread.** [src/render/render.py:224](/home/jak3676/.local/state/aia-orchestrator/worktrees/spectra-cxs/src/render/render.py:224)  
   Use the original title and summary of December’s Dark Reading item `5cf3500ab88746cc` in a curated entry and render it. I did this in memory and extracted `AI■■■…` in place of the Japanese text. The approved-Markdown rule requires those characters to survive. Embed and use a font that covers the input script, including headings. **Confidence: high.**

7. **A balanced parenthesis truncates the clickable source URL.** **Severity: misread.** [src/render/render.py:186](/home/jak3676/.local/state/aia-orchestrator/worktrees/spectra-cxs/src/render/render.py:186)  
   Set the first December story’s source URL to `https://www.fedramp.gov/notices/0017/#section(foo)`. I inspected the generated PDF annotation. Its destination ended at `#section(foo`, violating the design’s clickable-source rule. Parse balanced Markdown link destinations before escaping them for the PDF. **Confidence: high.**

8. **Backfilling an older draft gives it the current month’s cover date.** **Severity: misread.** [scripts/curate-draft.sh:18](/home/jak3676/.local/state/aia-orchestrator/worktrees/spectra-cxs/scripts/curate-draft.sh:18)  
   On December 26, `scripts/curate-draft.sh data/drafts/curated_2026-11.json` selects a November filename and supplies `DECEMBER 2026` as the title. I traced the defaults and confirmed that the assembler uses the supplied label verbatim. The design requires the cover month and year to match the issue. Derive the default label from the same issue month as the output filename. **Confidence: high.**

**Checked and found sound**

- December preparation reproduced all 493 archived entries. All five distinct updates sharing the FedRAMP changelog link survived. In-progress January captures retained the latest version of a real advisory whose title and URL changed.
- All 40 December curated entries appeared under their expected headings in the saved draft. The saved November and December PDFs retained their bullet-form coverage disclosures. The archived 285-character September headline survived wrapping, and an in-memory link with an ampersand retained its full destination.

