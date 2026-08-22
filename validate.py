#!/usr/bin/env python3
"""Independent audit of built .apkg files against scraped source data."""

import json
import re
import sqlite3
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT))
from qctransform import count_blanks, split_fragments  # noqa: E402

DATA_PATH = ROOT / "data" / "cards_raw.json"
OUTPUT_DIR = ROOT / "output"

EXPECTED_NOTES = {"search": 36, "teleportation": 23, "qm": 74,
                  "quantum-country-combined": 133}
CLOZE_TAG_RE = re.compile(r"\{\{c(\d+)::(.*?)\}\}", re.DOTALL)
ANCHOR_RE = re.compile(r"<a\s[^>]*>.*?</a>", re.DOTALL | re.IGNORECASE)
# anything that could trigger a network fetch when a card renders
REMOTE_CONTENT_PATTERNS = [
    ("<script", re.compile(r"<script", re.I)),
    ("@import", re.compile(r"@import", re.I)),
    ("url(", re.compile(r"url\(", re.I)),
    ("iframe/embed/object", re.compile(r"<(iframe|embed|object)\b", re.I)),
    ("javascript:", re.compile(r"javascript:", re.I)),
]
CODE_BLOCK_RE = re.compile(
    r"<pre><code>if x == 00\.\.\.0:\n  do nothing\nelse:\n  apply -1"
    r"</code></pre>")


def check_no_remote_content(text: str, where: str, errors: list) -> None:
    # anchor hrefs are the one allowed remote reference (click-only links)
    stripped = ANCHOR_RE.sub("", text)
    for name, pattern in REMOTE_CONTENT_PATTERNS:
        if pattern.search(stripped):
            errors.append(f"{where}: forbidden {name} markup")
    for m in re.finditer(r"https?://", ANCHOR_RE.sub("", text)):
        errors.append(f"{where}: raw external URL")


def expected_note_kinds(payload):
    """Recompute from source data which notes should be cloze and with how
    many deletions. Returns ({guid: n_blanks}, total_notes)."""
    cloze_by_guid, total = {}, 0
    for essay in payload["essays"]:
        slug = essay["slug"]
        for cid in essay["ordered_card_ids"]:
            card = payload["cards"][cid]
            subs = [card] if card["cardType"] == "basic" else card["prompts"]
            for j, sub in enumerate(subs):
                total += 1
                guid_vals = ["quantum-country", slug, cid]
                if card["cardType"] != "basic":
                    guid_vals.append(str(j))
                guid = __import__("genanki").guid_for(*guid_vals)
                n_blanks = count_blanks(sub["question"])
                if n_blanks and split_fragments(sub["answer"], n_blanks):
                    cloze_by_guid[guid] = n_blanks
    return cloze_by_guid, total


def audit(apkg_path: Path, expected_notes: int, cloze_by_guid: dict) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        with zipfile.ZipFile(apkg_path) as z:
            names = z.namelist()
            z.extractall(tmp)
            media_manifest = json.loads(z.read("media")) if "media" in names else {}
        # apkg stores media under index-numbered entry names; the manifest
        # maps each index to its real filename
        stored = {n for n in names if n.isdigit()}
        missing_media = [k for k in media_manifest if k not in stored]
        extra_stored = stored - set(media_manifest)
        if missing_media or extra_stored:
            raise SystemExit(
                f"{apkg_path.name}: manifest/zip mismatch "
                f"(missing={missing_media}, extra={extra_stored})"
            )

        db = sqlite3.connect(Path(tmp) / "collection.anki2")
        n_notes = db.execute("SELECT count(*) FROM notes").fetchone()[0]
        # anki schema 11 keeps decks/models as JSON columns of `col`
        col_row = db.execute("SELECT decks, models FROM col").fetchone()
        decks = {int(d["id"]): d["name"]
                 for d in json.loads(col_row[0]).values()}
        models = {int(m["id"]): m["name"]
                  for m in json.loads(col_row[1]).values()}
        notes_per_deck = {
            decks[did]: count for did, count in db.execute(
                "SELECT did, count(*) FROM cards GROUP BY did")
        }
        # cloze audit: every note whose source question had blanks must be a
        # cloze note with exactly that many non-empty cN tags, and vice versa
        cloze_errors = []
        n_cloze = 0
        remote_errors = []
        code_blocks = 0
        code_field = ""
        for guid, mid, flds in db.execute("SELECT guid, mid, flds FROM notes"):
            tags = CLOZE_TAG_RE.findall(flds)
            want_blanks = cloze_by_guid.get(guid, 0)
            if want_blanks:
                n_cloze += 1
                if len(tags) != want_blanks or "cloze" not in models[mid]:
                    cloze_errors.append(
                        f"{guid}: {len(tags)} c-tags (want {want_blanks}, "
                        f"model={models[mid]!r})")
                if any(not body.strip() for _, body in tags):
                    cloze_errors.append(f"{guid}: empty cloze fragment")
            elif "{{c" in flds:
                cloze_errors.append(f"{guid}: unexpected cloze tag")
            check_no_remote_content(flds, f"note {guid}", remote_errors)
            if "<pre><code>" in flds:
                code_blocks += 1
                code_field = flds
        # model templates/styling must not fetch anything either
        for m in json.loads(col_row[1]).values():
            check_no_remote_content(m.get("css", ""), f"model {m['name']}",
                                    remote_errors)
            for t in m.get("tmpls", []):
                for side in ("qfmt", "afmt"):
                    check_no_remote_content(
                        t.get(side, ""), f"model {m['name']} template",
                        remote_errors)
        db.close()

    if n_notes != expected_notes:
        raise SystemExit(f"{apkg_path.name}: {n_notes} notes != {expected_notes}")
    if cloze_errors:
        raise SystemExit(f"{apkg_path.name}: " + "; ".join(cloze_errors[:5]))
    if remote_errors:
        raise SystemExit(f"{apkg_path.name}: " + "; ".join(remote_errors[:5]))
    if apkg_path.stem == "search":
        if code_blocks != 1:
            raise SystemExit(
                f"{apkg_path.name}: expected exactly 1 <pre><code> block, "
                f"found {code_blocks}")
        if not CODE_BLOCK_RE.search(code_field):
            raise SystemExit(
                f"{apkg_path.name}: code block lost its line structure")
    print(f"{apkg_path.name}: OK")
    print(f"  notes: {n_notes} ({n_cloze} cloze) | media files: "
          f"{len(media_manifest)}")
    for name, count in notes_per_deck.items():
        print(f"  deck {name!r}: {count} cards")


def main() -> None:
    payload = json.loads(DATA_PATH.read_text())
    cloze_by_guid, total_expected = expected_note_kinds(payload)
    assert EXPECTED_NOTES["quantum-country-combined"] == total_expected
    print(f"source data: {total_expected} notes, "
          f"{len(cloze_by_guid)} expected as cloze")

    failed = False
    for slug in ["search", "teleportation", "qm", "quantum-country-combined"]:
        try:
            audit(OUTPUT_DIR / f"{slug}.apkg", EXPECTED_NOTES[slug],
                  cloze_by_guid)
        except SystemExit as exc:
            print(exc)
            failed = True
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
