#!/usr/bin/env python3
"""Scrape flashcard data from quantum.country essays.

Each essay page server-renders an inline <script> defining three globals:

    window["__CARD_DATA__"]         = [[card, ...], ...]   # this essay, grouped by review set
    window["__TABLE_OF_CONTENTS__"] = [...]                # section outline
    window["__ALL_CARD_DATA__"]     = {                    # every card site-wide
        "cardIDsByEssay": {slug: [cardID, ...]},           # canonical ordering
        "essayVersions":  {slug: int},
        "cardDataByCardID": {cardID: {...}},
    }

This script fetches the three requested essays, cross-checks that the shared
__ALL_CARD_DATA__ blob agrees across pages, and writes a merged JSON file to
data/cards_raw.json.
"""

import json
import re
import sys
from pathlib import Path

import requests

BASE_URL = "https://quantum.country"
ESSAY_SLUGS = ["search", "teleportation", "qm"]

# Fallback titles in case extraction from HTML ever fails.
FALLBACK_TITLES = {
    "search": "How the quantum search algorithm works",
    "teleportation": "How quantum teleportation works",
    "qm": "Quantum mechanics distilled",
}

SCRIPT_RE = re.compile(r"<script[^>]*>(.*?)</script>", re.DOTALL)
TITLE_RES = [
    re.compile(r'<meta[^>]+property="og:title"[^>]+content="([^"]*)"'),
    re.compile(r"<h1[^>]*>(.*?)</h1>", re.DOTALL),
]
TAG_RE = re.compile(r"<[^>]+>")


def extract_global(html: str, name: str):
    """Extract and JSON-decode window["NAME"]=<json> from inline scripts."""
    marker = f'window["{name}"]='
    for script in SCRIPT_RE.findall(html):
        idx = script.find(marker)
        if idx == -1:
            continue
        value, _ = json.JSONDecoder().raw_decode(script[idx + len(marker):])
        return value
    raise ValueError(f"global {name} not found in page")


def extract_title(html: str) -> str:
    for pattern in TITLE_RES:
        m = pattern.search(html)
        if m:
            title = TAG_RE.sub("", m.group(1)).strip()
            if title:
                return title
    return ""


def scrape_essay(session: requests.Session, slug: str) -> dict:
    resp = session.get(f"{BASE_URL}/{slug}", timeout=60)
    resp.raise_for_status()
    html = resp.text

    card_data = extract_global(html, "__CARD_DATA__")
    toc = extract_global(html, "__TABLE_OF_CONTENTS__")
    all_data = extract_global(html, "__ALL_CARD_DATA__")

    title = extract_title(html) or FALLBACK_TITLES.get(slug, slug)

    ordered_ids = all_data["cardIDsByEssay"][slug]
    flattened = [c for group in card_data for c in group]
    flattened_ids = [c["cardID"] for c in flattened]
    if flattened_ids != ordered_ids:
        print(
            f"  note: {slug}: __CARD_DATA__ order differs from "
            f"cardIDsByEssay (using cardIDsByEssay)",
            file=sys.stderr,
        )

    n_basic = sum(1 for cid in ordered_ids
                  if all_data["cardDataByCardID"][cid]["cardType"] == "basic")
    n_app = len(ordered_ids) - n_basic
    print(f"  {slug}: {title!r} — {len(ordered_ids)} cards "
          f"({n_basic} basic, {n_app} applicationPrompt)")

    return {
        "slug": slug,
        "url": f"{BASE_URL}/{slug}",
        "title": title,
        "ordered_card_ids": ordered_ids,
        "toc": toc,
        "all_card_data": all_data,
    }


def merge(essays: list[dict]) -> dict:
    """Merge per-page __ALL_CARD_DATA__ blobs; verify overlapping cards agree."""
    merged_cards: dict = {}
    for essay in essays:
        blob = essay.pop("all_card_data")
        for cid, card in blob["cardDataByCardID"].items():
            if cid in merged_cards and merged_cards[cid] != card:
                raise ValueError(f"conflicting card data for {cid} across pages")
            merged_cards[cid] = card
    return {
        "essays": essays,
        "cards": merged_cards,
        "scraped_at_version": {e["slug"]: None for e in essays},
    }


def main() -> None:
    out_path = Path(__file__).parent / "data" / "cards_raw.json"
    out_path.parent.mkdir(exist_ok=True)

    session = requests.Session()
    session.headers["User-Agent"] = (
        "Mozilla/5.0 (X11; Linux x86_64) quantum-country-anki-scraper/1.0"
    )

    essays = []
    for slug in ESSAY_SLUGS:
        print(f"fetching {BASE_URL}/{slug} ...")
        essays.append(scrape_essay(session, slug))

    payload = merge(essays)
    out_path.write_text(json.dumps(payload, indent=1, ensure_ascii=False))
    total_notes = 0
    for essay in payload["essays"]:
        for cid in essay["ordered_card_ids"]:
            card = payload["cards"][cid]
            total_notes += (
                1 if card["cardType"] == "basic" else len(card["prompts"])
            )
    print(f"wrote {out_path} ({len(payload['cards'])} unique cards, "
          f"{total_notes} notes after expanding application prompts)")


if __name__ == "__main__":
    main()
