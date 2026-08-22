#!/usr/bin/env python3
"""Build Anki decks (.apkg) from scraped quantum.country card data.

Outputs:
  output/search.apkg, output/teleportation.apkg, output/qm.apkg
  output/quantum-country-combined.apkg   (all three as subdecks)
  output/preview.md                      (human-readable review copy)
"""

import json
import re
from pathlib import Path

import genanki

from qctransform import (MEDIA_DIR, OUTPUT_DIR, MediaDownloader,
                         count_blanks, split_fragments, transform_cloze_text,
                         transform_field, transform_inline)

ROOT = Path(__file__).parent
DATA_PATH = ROOT / "data" / "cards_raw.json"

MODEL_ID = 1724819201001
DECK_IDS = {"search": 1724819201002,
            "teleportation": 1724819201003,
            "qm": 1724819201004}
COMBINED_PATH = "quantum-country-combined.apkg"

EXPECTED_BASE = {"search": 36, "teleportation": 23, "qm": 49}

CC_NOTICE = (
    "<p>Content \u00a9 Andy Matuschak &amp; Michael Nielsen, "
    '<a href="https://quantum.country">quantum.country</a> '
    "(CC Attribution-NonCommercial 3.0). Deck assembled from the essay's "
    "memory prompts; not affiliated with the authors.</p>"
)

MODEL = genanki.Model(
    MODEL_ID,
    "Quantum Country memory prompt",
    fields=[
        {"name": "Front"},
        {"name": "Back"},
        {"name": "Explanation"},
        {"name": "Source"},
    ],
    templates=[{
        "name": "Prompt",
        "qfmt": '<div class="prompt-front">{{Front}}</div>',
        "afmt": '{{Front}}<hr id="answer">{{Back}}'
                '{{#Explanation}}<div class="explanation">{{Explanation}}</div>{{/Explanation}}',
    }],
    css="""
.card {
  font-family: Georgia, 'Times New Roman', serif;
  font-size: 21px;
  text-align: center;
  color: #222;
  background-color: #fdfcf9;
  max-width: 42em;
  margin: 0 auto;
  padding: 1em;
}
hr#answer { border: none; border-top: 2px solid #d8d4c8; margin: 1.2em 0; }
img { max-width: 340px; height: auto; display: block; margin: 0.6em auto; }
code { font-family: 'SF Mono', Menlo, Consolas, monospace;
       font-size: 0.8em; background: #efece4; padding: 0.15em 0.35em;
       border-radius: 4px; }
.explanation { margin-top: 1em; font-size: 0.85em; color: #777; }
""",
)


CLOZE_MODEL = genanki.Model(
    1724819201005,
    "Quantum Country cloze prompt",
    fields=[
        {"name": "Text"},
        {"name": "Explanation"},
        {"name": "Source"},
    ],
    model_type=genanki.Model.CLOZE,
    templates=[{
        "name": "Cloze",
        "qfmt": '<div class="prompt-front">{{cloze:Text}}</div>',
        "afmt": "{{cloze:Text}}"
                '{{#Explanation}}<div class="explanation">{{Explanation}}</div>{{/Explanation}}',
    }],
    css=MODEL.css,
)


def build_notes(payload, media):
    """Expand all essays into genanki.Note objects, in essay reading order."""
    notes_by_essay = {}
    media_by_essay = {}
    for essay in payload["essays"]:
        slug, url = essay["slug"], essay["url"]
        notes = []
        used_media = set()
        for cid in essay["ordered_card_ids"]:
            card = payload["cards"][cid]
            if card["cardType"] == "basic":
                subs = [{"question": card["question"], "answer": card["answer"]}]
            elif card["cardType"] == "applicationPrompt":
                subs = card["prompts"]
            else:
                raise ValueError(f"unknown cardType {card['cardType']!r} on {cid}")

            # applicationPrompt parents may carry shared setup text; basic
            # cards' questions are the front itself and must not be duplicated
            context_html = ""
            if card["cardType"] == "applicationPrompt" and card.get("question"):
                context_html = transform_field(card["question"], media)

            for i, sub in enumerate(subs):
                guid_vals = ["quantum-country", slug, cid]
                if card["cardType"] != "basic":
                    guid_vals.append(str(i))
                source_html = (
                    f'<a href="{url}">{essay["title"]}</a> \u2014 Quantum Country'
                )
                context_prefix = ""
                if context_html:
                    context_prefix = (
                        f'<div class="context">{context_html}</div>'
                        f'<hr class="context-rule">'
                    )

                n_blanks = count_blanks(sub["question"])
                fragments = split_fragments(sub["answer"], n_blanks) \
                    if n_blanks else None
                if n_blanks and fragments is None:
                    print(f"  warning: {cid}:{i} has {n_blanks} blanks but the "
                          f"answer doesn't split into {n_blanks} fragments; "
                          f"keeping as basic card")
                elif n_blanks:
                    fragment_htmls = [
                        transform_inline(frag, media) for frag in fragments
                    ]
                    text_field = transform_cloze_text(
                        sub["question"], fragment_htmls, media)
                    notes.append(genanki.Note(
                        model=CLOZE_MODEL,
                        fields=[
                            context_prefix + text_field,
                            transform_field(sub.get("explanation") or "", media),
                            source_html,
                        ],
                        guid=genanki.guid_for(*guid_vals),
                        tags=["quantum-country", slug],
                    ))
                else:
                    front = transform_field(sub["question"], media)
                    notes.append(genanki.Note(
                        model=MODEL,
                        fields=[
                            context_prefix + front,
                            transform_field(sub["answer"], media),
                            transform_field(sub.get("explanation") or "", media),
                            source_html,
                        ],
                        guid=genanki.guid_for(*guid_vals),
                        tags=["quantum-country", slug],
                    ))
                for field in notes[-1].fields:
                    used_media.update(re.findall(r'<img src="([^"]+)"', field))
        notes_by_essay[slug] = notes
        media_by_essay[slug] = sorted(str(MEDIA_DIR / f) for f in used_media)
    return notes_by_essay, media_by_essay


def make_deck(slug, title, url, notes):
    deck = genanki.Deck(
        DECK_IDS[slug],
        f"Quantum Country::{title}",
        description=f'Memory prompts from <a href="{url}">{title}</a>.{CC_NOTICE}',
    )
    for note in notes:
        deck.add_note(note)
    return deck


def check_no_stray_dollars(notes_by_essay):
    """Every $ should have been converted to \\( / \\[ MathJax delimiters."""
    offenders = []
    for slug, notes in notes_by_essay.items():
        for note in notes:
            for field in note.fields[:2]:
                if "$" in field:
                    offenders.append((slug, note.guid, field[:120]))
    if offenders:
        for slug, guid, snippet in offenders:
            print(f"STRAY $ in {slug}/{guid}: {snippet!r}")
        raise SystemExit(f"{len(offenders)} fields still contain '$'")


CLOZE_TAG_RE = re.compile(r"\{\{c(\d+)::(.*?)\}\}", re.DOTALL)


def render_cloze_preview(text, revealed):
    def repl(m):
        return m.group(2) if revealed else "[...]"
    return CLOZE_TAG_RE.sub(repl, text)


def write_preview(notes_by_essay, payload):
    lines = ["# Quantum Country — deck preview\n"]
    titles = {e["slug"]: e["title"] for e in payload["essays"]}
    urls = {e["slug"]: e["url"] for e in payload["essays"]}
    for slug, notes in notes_by_essay.items():
        n_cloze = sum(1 for n in notes if "{{c" in n.fields[0])
        lines += [
            f"## {titles[slug]} ({len(notes)} cards, {n_cloze} cloze)\n",
            f"<{urls[slug]}>\n",
        ]
        for i, note in enumerate(notes, 1):
            if note.model == CLOZE_MODEL:
                text = note.fields[0]
                q = render_cloze_preview(text, revealed=False)
                a = render_cloze_preview(text, revealed=True)
            else:
                q, a = note.fields[0], note.fields[1]
            lines += [
                f"### Card {i}",
                f"**Q:** {q}",
                "",
                f"**A:** {a}",
                "",
            ]
    (OUTPUT_DIR / "preview.md").write_text("\n".join(lines))


def main():
    payload = json.loads(DATA_PATH.read_text())
    OUTPUT_DIR.mkdir(exist_ok=True)
    media = MediaDownloader()

    print("transforming cards ...")
    notes_by_essay, media_by_essay = build_notes(payload, media)

    for slug, expected in EXPECTED_BASE.items():
        essay = next(e for e in payload["essays"] if e["slug"] == slug)
        n_total = len(essay["ordered_card_ids"])
        assert n_total == expected, f"{slug}: {n_total} cards != {expected}"

    check_no_stray_dollars(notes_by_essay)

    n_cloze = sum(1 for notes in notes_by_essay.values()
                  for n in notes if n.model == CLOZE_MODEL)
    n_basic = sum(len(notes) for notes in notes_by_essay.values()) - n_cloze
    print(f"notes: {n_basic} basic + {n_cloze} cloze")

    decks = []
    all_media = []
    for essay in payload["essays"]:
        slug = essay["slug"]
        deck = make_deck(slug, essay["title"], essay["url"], notes_by_essay[slug])
        decks.append(deck)
        all_media += media_by_essay[slug]

        single = genanki.Package(deck)
        single.media_files = media_by_essay[slug]
        out = OUTPUT_DIR / f"{slug}.apkg"
        single.write_to_file(out)
        print(f"wrote {out} ({len(notes_by_essay[slug])} notes, "
              f"{len(media_by_essay[slug])} images)")

    combined = genanki.Package(decks)
    combined.media_files = sorted(set(all_media))
    out = OUTPUT_DIR / COMBINED_PATH
    combined.write_to_file(out)
    total = sum(len(n) for n in notes_by_essay.values())
    print(f"wrote {out} ({total} notes across {len(decks)} subdecks)")

    write_preview(notes_by_essay, payload)
    print(f"wrote {OUTPUT_DIR / 'preview.md'}")


if __name__ == "__main__":
    main()
