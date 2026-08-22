# AGENTS.md

Guidance for AI coding agents working in this repository.

## Project overview

Builds Anki decks (`.apkg`) for the [Quantum Country](https://quantum.country)
essays by scraping the server-rendered card data embedded in each essay page
(no login or headless browser needed). Three essays are covered:
`search`, `teleportation`, `qm`.

Pipeline (each stage depends on the previous):

1. `scrape.py` — fetches essay pages, extracts `window["__ALL_CARD_DATA__"]`
   etc. from inline scripts, cross-checks blobs agree across pages, writes
   `data/cards_raw.json`.
2. `build_decks.py` — transforms cards into genanki notes, writes
   `output/*.apkg` (one per essay + combined) and `output/preview.md`.
3. `validate.py` — independent audit: unzips each `.apkg`, checks note counts,
   cloze structure, GUIDs, media manifest, and that no field/template can
   trigger a network fetch (no `<script>`, `@import`, `url(`, iframes,
   `javascript:`; remote URLs only allowed inside `<a href>`).

Shared transformation logic lives in `qctransform.py` (math tokenizing,
markdown → HTML, image download, MathJax delimiters, cloze blanks).

## Commands

```bash
# setup (venv is gitignored; either tool works)
uv venv .venv && uv pip install --python .venv/bin/python -r requirements.txt

# full pipeline, run in this order
.venv/bin/python scrape.py      # network required -> data/cards_raw.json
.venv/bin/python build_decks.py # requires data/cards_raw.json -> output/
.venv/bin/python validate.py    # audits output/*.apkg; exits non-zero on failure
```

There is no test suite or linter config; `validate.py` is the verification
step and must pass after any change to deck-building code.

## Architecture notes

- **Data flow**: site HTML → raw JSON (`data/cards_raw.json`, schema:
  `{essays: [...], cards: {cardID: card}}`) → transformed HTML fields →
  `.apkg` (SQLite + zip). `data/` and `output/` are gitignored build
  artifacts.
- **Card types**: `basic` (question/answer) and `applicationPrompt` (a parent
  question plus `prompts[]`; expanded into one note per sub-prompt, with the
  parent text prefixed as shared context).
- **Cloze cards**: questions containing `___` blanks become real Anki cloze
  notes (`{{c1::…}}`). The answer must split into exactly N fragments
  (`split_fragments`); otherwise the note falls back to basic with a warning.
  Multi-blank answers are comma-separated outside `$math$`.
- **Stable GUIDs**: derived via `genanki.guid_for("quantum-country", slug,
  cardID[, prompt_index])`. Never change this derivation — re-imports rely on
  it to update rather than duplicate notes.
- **Math**: source uses `$…$` / `$$…$$`; converted to MathJax `\(…\)` /
  `\[…\]`. `check_no_stray_dollars` fails the build on leftovers.
- **Fixed IDs**: model/deck IDs in `build_decks.py` (`MODEL_ID`,
  `DECK_IDS`, cloze model id) are stable identifiers — do not regenerate.
- **Expected counts**: `EXPECTED_BASE` in `build_decks.py` and
  `EXPECTED_NOTES` in `validate.py` pin per-essay note totals (qm's total of
  74 includes expanded application prompts). Update both together when card
  counts legitimately change upstream.
- **Offline guarantee**: decks must be fully self-contained. Images are
  downloaded to `output/media/` and packaged inside the `.apkg`;
  `validate.py` enforces no remote fetches at render time.

## Conventions

- Python 3, stdlib + `requests`, `genanki`, `markdown` only (see
  `requirements.txt`). No other dependencies without good reason.
- Scripts use `Path(__file__).parent` as root; run them from anywhere.
- Print progress to stdout; warnings for recoverable data oddities (e.g.
  blank/fragment mismatch), hard failures (`SystemExit`/assert) for anything
  that would corrupt a deck.

## Adding an essay

Append its slug to `ESSAY_SLUGS` in `scrape.py` (and `FALLBACK_TITLES`),
then add entries to `DECK_IDS` (pick a new unique numeric ID),
`EXPECTED_BASE`, and `EXPECTED_NOTES`. Rebuild and re-validate.

## Attribution constraint

Card content is CC BY-NC 3.0 (Andy Matuschak & Michael Nielsen). Keep the
attribution notice (`CC_NOTICE` in `build_decks.py`, deck descriptions) intact.
