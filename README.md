# quantum-country-anki

Anki decks for the [Quantum Country](https://quantum.country) essays.
[*Quantum computing for the very curious*](https://ankiweb.net/shared/info/1799825685)
already has a community-made Anki deck, so this project covers the other
three. Built by scraping each essay's server-rendered card data — the full
Q/A content ships as JSON inside every essay page, so no login or headless
browser is needed.

## Decks

| File | Deck | Notes |
|---|---|---|
| `output/search.apkg` | Quantum Country::How the quantum search algorithm works | 36 |
| `output/teleportation.apkg` | Quantum Country::How quantum teleportation works | 23 |
| `output/qm.apkg` | Quantum Country::Quantum mechanics distilled | 74 (42 cards + 32 expanded application prompts) |
| `output/quantum-country-combined.apkg` | all three as subdecks | 133 |

Import any of these into Anki (File → Import). Math renders via Anki's
built-in MathJax (`\(...\)` inline / `\[...\]` display delimiters) — no LaTeX
installation required. Circuit images are embedded in the packages. Notes
carry stable
GUIDs derived from the site's card IDs, so re-importing an updated build
updates existing notes instead of duplicating them.

The 17 fill-in-the-blank prompts (questions containing `___`) are built as
real Anki cloze deletions (`{{c1::…}}`), with the answer fragment(s) hidden in
place; multi-blank answers produce one card per deletion. The remaining 116
prompts are standard question/answer notes.

Decks are fully self-contained and offline: no JavaScript, no CSS imports,
all images packaged locally, math via Anki's bundled MathJax. `validate.py`
fails the build if any field or template ever introduces script tags,
CSS imports, or non-anchor remote URLs.

`output/preview.md` is a human-readable rendering of every card for review
without importing.

## Rebuilding

```bash
uv venv .venv && uv pip install --python .venv/bin/python -r requirements.txt
# or: python3 -m venv .venv && .venv/bin/pip install -r requirements.txt

.venv/bin/python scrape.py      # fetches essays -> data/cards_raw.json
.venv/bin/python build_decks.py # builds decks -> output/*.apkg + preview.md
.venv/bin/python validate.py    # audits .apkg files against source data
```

To add another essay, append its slug to `ESSAY_SLUGS` in `scrape.py`
(e.g. `"qcvc"`).

## How scraping works

Each essay page embeds an inline script with three globals:
`window["__CARD_DATA__"]`, `window["__TABLE_OF_CONTENTS__"]`, and
`window["__ALL_CARD_DATA__"]`. The last contains every card on the site keyed
by ID plus canonical ordering per essay (`cardIDsByEssay`). Cards are either
`basic` (question/answer) or `applicationPrompt` (a group of sub-prompts;
all 7 such groups live in the QM essay and are expanded into individual
notes here). Field text is markdown with `$...$` / `$$...$$` math; images
reference paths like `/assets4/*.png`, which are downloaded and packaged.

## Attribution

Content © Andy Matuschak & Michael Nielsen,
[quantum.country](https://quantum.country), licensed under a
[Creative Commons Attribution-NonCommercial 3.0 Unported](https://creativecommons.org/licenses/by-nc/3.0/)
license (see each essay's License section). These decks copy the essays'
memory prompts for personal study; they are not affiliated with or endorsed
by the authors.
