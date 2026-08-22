"""Field-level transformation: whitespace cleanup, math tokenizing,
markdown -> HTML, image downloading, MathJax delimiter conversion,
and cloze-blank handling."""

import html as html_mod
import re
from pathlib import Path
from urllib.parse import urlparse

import markdown
import requests

OUTPUT_DIR = Path(__file__).parent / "output"
MEDIA_DIR = OUTPUT_DIR / "media"
BASE_URL = "https://quantum.country"

MATH_TOKEN = "ZQCARDMATHZQ{}ZQ"
BLANK_TOKEN = "ZQCARDBLANKZQ{}ZQ"
CODE_TOKEN = "ZQCARDCODEZQ{}ZQ"

DISPLAY_MATH_RE = re.compile(r"\$\$(.+?)\$\$", re.DOTALL)
INLINE_MATH_RE = re.compile(r"(?<!\$)\$(.+?)\$(?!\$)", re.DOTALL)
IMAGE_RE = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)[^)]*\)")
BLANK_RE = re.compile(r"_{2,}")
CODE_FENCE_RE = re.compile(r"```\w*\n?(.*?)\n?```", re.DOTALL)
WS_RUN_RE = re.compile(r"[ \t\r\n]+")

_session = None


def _session_get():
    global _session
    if _session is None:
        _session = requests.Session()
        _session.headers["User-Agent"] = (
            "Mozilla/5.0 (X11; Linux x86_64) quantum-country-anki-scraper/1.0"
        )
    return _session


class MediaDownloader:
    """Downloads card images once per URL; returns packaged filenames."""

    def __init__(self):
        self.by_url = {}

    def filename_for(self, url):
        MEDIA_DIR.mkdir(parents=True, exist_ok=True)
        if url in self.by_url:
            return self.by_url[url]
        fname = Path(urlparse(url).path).name
        if fname in self.by_url.values():
            raise RuntimeError(f"media filename collision for {fname} ({url})")
        dest = MEDIA_DIR / fname
        if not dest.exists():
            resp = _session_get().get(url, timeout=60)
            resp.raise_for_status()
            dest.write_bytes(resp.content)
            print(f"  downloaded {fname}")
        self.by_url[url] = fname
        return fname

    @property
    def files(self):
        if not MEDIA_DIR.exists():
            return []
        return sorted(str(p) for p in MEDIA_DIR.iterdir() if p.is_file())


def clean_math(body):
    return WS_RUN_RE.sub(" ", body).strip()


def normalize_ws(text):
    """Source noise: soft-wrapped newlines mid-sentence, \\r runs. Blank-line
    runs become paragraph breaks; everything else collapses to single spaces."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    paragraphs = [WS_RUN_RE.sub(" ", p).strip() for p in re.split(r"\n{2,}", text)]
    return "\n\n".join(p for p in paragraphs if p)


def _stash_math(text):
    """Replace $...$/$$...$$ spans with inert tokens; returns (text, bodies)."""
    bodies = []

    def stash(pattern, display):
        def repl(m):
            bodies.append(clean_math(m.group(1)))
            kind = "D" if display else "I"
            return MATH_TOKEN.format(f"{kind}{len(bodies) - 1}")
        return pattern.sub(repl, text)

    text = stash(DISPLAY_MATH_RE, display=True)
    text = stash(INLINE_MATH_RE, display=False)
    return text, bodies


def _restore_math(html, bodies):
    def restore(m):
        kind, idx = m.group(1)[0], m.group(1)[1:]
        body = bodies[int(idx)]
        return f"\\[{body}\\]" if kind == "D" else f"\\({body}\\)"

    return re.sub(MATH_TOKEN.format(r"([DI]\d+)"), restore, html)


def _stash_code_fences(text):
    """Pull ``` fenced blocks out before whitespace normalization can
    collapse their internal line breaks. Returns (text, blocks)."""
    blocks = []

    def repl(m):
        blocks.append(m.group(1))
        return f"\n\n{CODE_TOKEN.format(len(blocks) - 1)}\n\n"

    return CODE_FENCE_RE.sub(repl, text), blocks


def _restore_code_fences(html, blocks):
    def repl(m):
        body = html_mod.escape(blocks[int(m.group(1))])
        return f"<pre><code>{body}</code></pre>"

    token_re = CODE_TOKEN.format(r"(\d+)")
    # prefer replacing the whole wrapping paragraph the token ended up in
    html = re.sub(r"<p>\s*" + token_re + r"\s*</p>", repl, html)
    return re.sub(token_re, repl, html)


def _to_html(text, media):
    """Shared tail of the pipeline: whitespace -> images -> markdown."""
    text = normalize_ws(text)

    def img_repl(m):
        alt, raw_url = m.group(1), m.group(2)
        url = raw_url if raw_url.startswith("http") else BASE_URL + raw_url
        fname = media.filename_for(url.split("#")[0])
        return f'<img src="{fname}" alt="{alt}">'

    text = IMAGE_RE.sub(img_repl, text)
    return markdown.markdown(text, output_format="html")


def transform_field(text, media):
    """Raw card field -> HTML string ready for an Anki note."""
    if not text:
        return ""
    text, code_blocks = _stash_code_fences(text)
    text, bodies = _stash_math(text)
    html = _to_html(text, media)
    html = _restore_math(html, bodies)
    return _restore_code_fences(html, code_blocks)


def transform_inline(text, media):
    """Like transform_field but without a wrapping <p>, for use inside
    another element (e.g. cloze deletions)."""
    html = transform_field(text, media)
    m = re.fullmatch(r"<p>(.*)</p>", html, re.DOTALL)
    return m.group(1) if m else html


def count_blanks(text):
    """Number of ___ blanks outside of $math$ spans."""
    if not text:
        return 0
    stashed, _ = _stash_math(text)
    return len(BLANK_RE.findall(stashed))


def split_fragments(raw_answer, n_blanks):
    """Split an answer into one raw fragment per blank. Single blanks take
    the whole answer; multi-blank answers must be comma-separated lists whose
    commas sit outside $math$ and whose count matches the blanks exactly.
    Returns a list of raw strings, or None when the answer doesn't map."""
    if n_blanks == 1:
        return [raw_answer]
    stashed, bodies = _stash_math(raw_answer)
    parts = [p.strip() for p in stashed.split(",")]
    if len(parts) != n_blanks or any(not p for p in parts):
        return None

    def unstash(m):
        kind, idx = m.group(1)[0], m.group(1)[1:]
        body = bodies[int(idx)]
        return f"$${body}$$" if kind == "D" else f"${body}$"

    return [re.sub(MATH_TOKEN.format(r"([DI]\d+)"), unstash, p) for p in parts]


def transform_cloze_text(raw_question, fragment_htmls, media):
    """Render a question containing ___ blanks as HTML with {{cN::...}}
    Anki cloze markers filled with the given rendered fragments."""
    text, code_blocks = _stash_code_fences(raw_question)
    text, bodies = _stash_math(text)

    indices = []

    def blank_repl(m):
        indices.append(len(indices))
        return BLANK_TOKEN.format(len(indices) - 1)

    text = BLANK_RE.sub(blank_repl, text)
    assert len(indices) == len(fragment_htmls), (
        f"{len(indices)} blanks but {len(fragment_htmls)} fragments")

    html = _to_html(text, media)
    html = _restore_math(html, bodies)
    html = _restore_code_fences(html, code_blocks)

    def frag_repl(m):
        i = int(m.group(1))
        return "{{c%d::%s}}" % (i + 1, fragment_htmls[i])

    return re.sub(BLANK_TOKEN.format(r"(\d+)"), frag_repl, html)
