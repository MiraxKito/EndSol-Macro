"""
Sol's Book — live wiki datasets for items, gauntlets and achievements (v1.1.1).

Builds the verified offline snapshots ``biome_tracker/gauntlets_fandom.json``
(53 records: gauntlets / lanterns / talismans) and
``biome_tracker/items_fandom.json`` (165 records as of the 2026-09-27
rebuild: potions / runes / tools / materials / chests / special items).
The offline snapshots stay the source of truth whenever the wiki cannot be
reached — a failed update NEVER wipes or replaces them.

Chest-style items (v1.0.8.1 data pass): aggregated chest pages
(Potion Chests, Fisherman Chests, Potion Gift Boxes, Potion Ice Boxes,
Summer Random Boxes) and other tab item groups (Candies, Tickets) are
treated like the aggregated potion pages — every tab is one item. Chest
tabs/pages additionally get a ``drops`` field parsed from their Drops /
Item Chances tables ("Lucky Potion — 50%; Speed Potion — 20% x50; ..."),
rendered by the "Drops / Contents" card in SolsBookPage.tsx. Missing items
are discovered from the wiki's own Category:Items listing (no curated name
lists); records without real content ("???" stubs) are dropped. Single-item
pages whose only tabber tabs are auxiliary views ("Native Chances",
"New"/"Old" skins) still parse as whole pages — a missing tab match must
not discard them (Godlike Potion, Oblivion Potion, Potion of the Dune).
Template spans are DEPTH-AWARE and argument splitting is top-level aware:
{{Aura Notice|...{{Items|X}}...}} style nesting must never leak argument
fragments into prose.

Pipeline rules (game data comes from the Fandom wiki only — see AGENTS.md):
  * Source is the MediaWiki API:
        https://sol-rng.fandom.com/api.php?action=parse&page=<title>
            &prop=wikitext&format=json&redirects=1
    with a browser User-Agent. ALL requests go through
    ``base_support.fandom_get`` (process-wide 1.0 s pacing + 429 cooldown).
  * API responses that carry an ``error`` key are NEVER cached or persisted.
    (A previous build once cached 90 error responses and broke half of the
    loaders.)
  * No fallbacks: a record without confirmed wiki data is dropped, never
    invented ("Heavenly Potion II" has no wiki page — it is deleted, not
    fabricated).
  * Gauntlets: ``Category:Left Gear`` -> slot "Left Hand",
    ``Category:Right Gear`` -> "Right Hand". Lanterns and talismans have no
    pages of their own — they are <tabber> tabs on the "Lanterns" and
    "Talismans" pages, slot "Pocket". Fields come from ``{{Gears Infobox}}``
    (title, obtainment, boost, effect, recipe, image gallery) plus the
    description from ``{{Item Quote}}``.
  * Items: direct page first; if missing — candidates: the name without
    bracket/roman-numeral suffix, then plural forms; hierarchical potions
    live on aggregated pages (Fortune Potions, Heavenly Potions, Godly
    Potions, Forbidden Potions, Haste Potions, Red Moon Potions, Strange
    Potions, Lucky Potion, Speed Potion) matched by tab/section name
    (normalization: lowercase + strip everything except [a-z0-9]; the Runes
    tabs have a leading space). Easter/dev items (Adele Doll, MandooMon
    Doll, XC' Signature, dwjk pillow, ...) exist only as table rows on the
    "Items" page — their name/description/effect/file come from there.
  * Template parsing: ``{{Item Quote}}`` may be positional
    (``|Gives you ...|Description``) — never include the template name in
    the text. Wiki cleanup: drop '''/''', tags, templates ({{Aura|X}} -> X —
    the last argument), links [[A|B]] -> B. NEVER drop lines that start with
    "-" (boosts like "-50% Luck, +75% Roll Speed" would vanish). Obtainment
    sections may be named Obtainment / Recipe / Brewing / Requirements — a
    section that is just one table cleans to an empty string, so keep
    looking instead of stopping at the first non-empty RAW text.
  * Thumbnails: file names are resolved via ``prop=imageinfo``; an old
    thumbnail is kept only when the file really exists on the wiki.
"""

from __future__ import annotations

import html as _html
import re
import threading
import time
import urllib.parse

WIKI_API = "https://sol-rng.fandom.com/api.php"
WIKI_BASE = "https://sol-rng.fandom.com/wiki/"

# Browser-like UA (matches main.py's media-cache client that is already
# verified against Fandom's Cloudflare).
BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
_HEADERS = {"User-Agent": BROWSER_UA, "Referer": "https://sol-rng.fandom.com/"}

# Aggregated potion pages: hierarchical potions live here as tabs, not as
# standalone pages (verified against the live wiki).
AGGREGATED_POTION_PAGES = (
    "Fortune Potions",
    "Heavenly Potions",
    "Godly Potions",
    "Forbidden Potions",
    "Haste Potions",
    "Red Moon Potions",
    "Strange Potions",
    "Lucky Potion",
    "Speed Potion",
)
# Chest-style items live as <tabber> tabs on shared pages, exactly like the
# hierarchical potions. Every tab is one purchasable/openable container
# (Potion Chest, Rare Potion Chest, Fisherman Chest I, ...) and each tab
# carries its own Description + Drops / Item Chances table.
AGGREGATED_CHEST_PAGES = (
    "Potion Chests",
    "Fisherman Chests",
    "Potion Gift Boxes",
    "Potion Ice Boxes",
    "Summer Random Boxes",
)
# Other tab-aggregated item groups (not chests, category is derived later).
AGGREGATED_ITEM_PAGES = (
    "Candies",
    "Tickets",
    "Boost Modules",
    "Sea Pearls",
    "Drives",
)
# Standalone chest-like pages: single pages, not tabber aggregates. Their
# category is forced to "Chests" (the wiki does not maintain a real
# Category:Chests for them).
CHEST_SINGLE_PAGES = ("Random Potion Sack", "Random Rune Chest")
POTION_INDEX_ITEMS = {"Lucky Potion", "Speed Potion"}
_DROPS_SECTION_NAMES = ("Drops", "Item Chances", "Contents", "Usage")
RUNES_PAGE = "Runes"
ITEMS_PAGE = "Items"

# Dataset format version for the items/gauntlets wiki pipeline. Bump it
# whenever the parser gains new fields (e.g. chest drop tables) or fixes a
# systematic data error: main.py then rejects ANY appdata cache written by
# an older version and falls back to the bundled snapshot until the next
# successful refresh. The marker lives next to the cache file
# (cache/<kind>_fandom.json.ver) because the datasets themselves are flat
# name->record dicts that must not carry meta keys.
SOL_BOOK_DATA_VERSION = 7

# Discovery: the wiki's own item category lists every item page. Members are
# resolved through the normal pipeline (no invented data); placeholder and
# aggregate pages are skipped.
ITEMS_DISCOVERY_CATEGORY = "Category:Items"
# Aggregate/container pages that must never become item records themselves.
_NON_ITEM_PAGES = set(AGGREGATED_POTION_PAGES) | set(AGGREGATED_CHEST_PAGES) | set(AGGREGATED_ITEM_PAGES) | {
    RUNES_PAGE, ITEMS_PAGE, "Lanterns", "Talismans", "Biomes", "Natural",
    # NPC articles and mechanics pages are listed in Category:Items by the
    # wiki but are not items; they live in the NPC dataset instead.
    "Lime", "Jake", "Stella", "Mari", "Jester", "Rin", "Jack The Pumpkin",
    "Captain Flarg", "Rig", "Bob", "Eden", "Eden (NPC)", "Dave",
    "Voice from Nowhere", "54_xyz", "54 xyz (NPC)", "53_Axis",
    "Fischl", "Unnamed Entity", "Native Chances", "Quest Board",
}

# Fallback HTTP when base_support cannot be imported (non-Windows dev box).
# Production always uses base_support.fandom_get (same pacing rules).
_fb_lock = threading.Lock()
_fb_last = [0.0]


def _fandom_get(url, timeout=20):
    try:
        from biome_tracker.base_support import fandom_get as _fg
    except Exception:
        try:
            from base_support import fandom_get as _fg  # type: ignore
        except Exception:
            _fg = None
    if _fg is not None:
        return _fg(url, timeout=timeout, headers=_HEADERS, allow_redirects=False)
    # Minimal process-wide 1.0 s pacing, mirroring base_support's gate.
    import requests

    while True:
        with _fb_lock:
            wait = _fb_last[0] + 1.0 - time.time()
            if wait <= 0:
                _fb_last[0] = time.time()
                break
        time.sleep(min(max(wait, 0.05), 2.0))
    try:
        import requests as _requests

        return _requests.get(url, timeout=timeout, headers=_HEADERS, allow_redirects=False)
    except Exception:
        return None


def _api_json(params, timeout=20):
    """GET an api.php endpoint. Returns a dict or None.

    Responses carrying an "error" key are NEVER returned as data — callers
    treat None as "unavailable" (keep offline data) and detect
    confirmed-absent pages via fetch_page_status instead.
    """
    url = WIKI_API + "?" + urllib.parse.urlencode(params)
    resp = _fandom_get(url, timeout=timeout)
    if resp is None:
        return None
    if not getattr(resp, "ok", False):
        return None
    try:
        raw = resp.json()
    except Exception:
        return None
    if not isinstance(raw, dict) or "error" in raw:
        return None
    return raw


def fetch_page_status(title, timeout=20):
    """Fetch a page's wikitext. Returns (status, wikitext):

      "ok"          -> wikitext
      "missing"     -> the wiki CONFIRMED the page does not exist
                       (missingtitle; safe to treat the record as absent)
      "unavailable" -> network / API error — NOT a confirmation; callers
                       must keep the offline record untouched
    """
    url = (
        WIKI_API
        + "?"
        + urllib.parse.urlencode(
            {
                "action": "parse",
                "page": title,
                "prop": "wikitext",
                "format": "json",
                "redirects": "1",
            }
        )
    )
    resp = _fandom_get(url, timeout=timeout)
    if resp is None or not getattr(resp, "ok", False):
        return ("unavailable", "")
    try:
        raw = resp.json()
    except Exception:
        return ("unavailable", "")
    if not isinstance(raw, dict):
        return ("unavailable", "")
    if "error" in raw:
        code = str((raw.get("error") or {}).get("code", ""))
        if code == "missingtitle":
            return ("missing", "")
        return ("unavailable", "")
    parse = raw.get("parse") or {}
    wikitext = (parse.get("wikitext") or {}) if isinstance(parse, dict) else {}
    text = wikitext.get("*", "") if isinstance(wikitext, dict) else wikitext
    if not isinstance(text, str) or not text.strip():
        return ("unavailable", "")
    return ("ok", text)


def category_members(category, timeout=20):
    """All content pages in a category (ns=0), e.g. 'Category:Left Gear'.
    Returns None when the API is unavailable (not an empty category)."""
    titles = []
    continue_token = ""
    while True:
        params = {
            "action": "query",
            "list": "categorymembers",
            "cmtitle": category,
            "cmnamespace": "0",
            "cmlimit": "500",
            "format": "json",
            "formatversion": "2",
        }
        if continue_token:
            params["cmcontinue"] = continue_token
        raw = _api_json(params, timeout=timeout)
        if raw is None:
            return None
        members = (raw.get("query") or {}).get("categorymembers") or []
        titles.extend(m.get("title", "") for m in members if isinstance(m, dict))
        cont = (raw.get("continue") or {}).get("cmcontinue") or ""
        if not cont:
            break
        continue_token = cont
    return [t for t in titles if t]


def page_categories(titles, timeout=20):
    """Batch page categories (50 titles per query, handle 'continue')."""
    out = {}
    titles = [t for t in titles if t]
    for i in range(0, len(titles), 50):
        chunk = titles[i : i + 50]
        continue_token = ""
        while True:
            params = {
                "action": "query",
                "prop": "categories",
                "titles": "|".join(chunk),
                "cllimit": "500",
                "format": "json",
                "formatversion": "2",
            }
            if continue_token:
                params["clcontinue"] = continue_token
            raw = _api_json(params, timeout=timeout)
            if raw is None:
                return None
            for p in (raw.get("query") or {}).get("pages") or []:
                if not isinstance(p, dict):
                    continue
                cats = [
                    c.get("title", "")
                    for c in (p.get("categories") or [])
                    if isinstance(c, dict)
                ]
                out[p.get("title", "")] = cats
            cont = (raw.get("continue") or {}).get("clcontinue") or ""
            if not cont:
                break
            continue_token = cont
    return out


def imageinfo_urls(file_names, timeout=20):
    """Resolve wiki file names to CDN URLs. Files that do not exist on the
    wiki are simply absent from the result (never guessed)."""
    out = {}
    names = []
    seen = set()
    for n in file_names:
        if n and n not in seen:
            seen.add(n)
            names.append(n)
    for i in range(0, len(names), 50):
        chunk = names[i : i + 50]
        raw = _api_json(
            {
                "action": "query",
                "titles": "|".join("File:" + n for n in chunk),
                "prop": "imageinfo",
                "iiprop": "url",
                "format": "json",
                "formatversion": "2",
            },
            timeout=timeout,
        )
        if raw is None:
            return None
        normalized = {n.lower(): n for n in chunk}
        for p in (raw.get("query") or {}).get("pages") or []:
            if not isinstance(p, dict):
                continue
            title = str(p.get("title", ""))
            if p.get("missing"):
                continue
            ii = (p.get("imageinfo") or [{}])[0]
            url = ii.get("url") if isinstance(ii, dict) else None
            if not url:
                continue
            name = title.replace("File:", "", 1)
            out[name] = url
            lower = name.lower()
            if lower in normalized and normalized[lower] != name:
                out[normalized[lower]] = url
            # MediaWiki normalizes underscores to spaces (and percent-escapes
            # like %2B to their characters) in page titles, so a requested
            # "Badge_1.png" comes back as "Badge 1.png". Index the URL under
            # the originally requested name as well.
            for req in chunk:
                if req in out:
                    continue
                req_lower = req.lower().replace("_", " ")
                req_unquoted = urllib.parse.unquote(req_lower)
                if req_lower == lower or req_unquoted == lower:
                    out[req] = url
    return out


# ------------------------------------------------------------------
# Wikitext cleanup
# ------------------------------------------------------------------

_TAG_RE = re.compile(r"</?[A-Za-z][^>]*>")
_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
_GALLERY_RE = re.compile(r"<gallery[^>]*>.*?</gallery[^>]*>", re.S | re.I)
_TABLE_START_RE = re.compile(r"(?m)^\s*\{\|.*$", re.I)
_TABLE_END_RE = re.compile(r"(?m)^\s*\|\}\s*$")
_TABLE_ROW_RE = re.compile(r"(?m)^\s*\|-.*$",)
_TABLE_HEAD_RE = re.compile(r"(?m)^\s*!.*$")


def _innermost_template_spans(text):
    """Spans of balanced top-level {{...}} templates (depth-aware). The old
    implementation jumped over nested "{{" without counting depth, so a
    template containing another template ("{{Aura Notice|...{{Items|X}}...}}")
    was cut in half at the INNER template's closing braces and left stray
    text + "}}" behind."""
    spans = []
    i = 0
    n = len(text)
    while i < n - 1:
        if text[i : i + 2] == "{{":
            j = i + 2
            depth = 1
            while j < n - 1 and depth:
                if text[j : j + 2] == "{{":
                    depth += 1
                    j += 2
                elif text[j : j + 2] == "}}":
                    depth -= 1
                    j += 2
                else:
                    j += 1
            if depth == 0:
                spans.append((i, j))
                i = j
                continue
            break
        i += 1
    return spans


def _resolve_template(inner):
    """{{Aura|X}} -> X, {{Items|A|B}} -> B — a template collapses to its
    last non-empty argument. Color helper templates collapse to "".
    Arguments are split TOP-LEVEL aware ({{ }} and [[ ]] protected), so a
    link like [[Items|potion]] inside an argument never gets split into a
    fake argument ("potion]] ..." leftovers)."""
    inner = inner.strip()
    parts = _split_top_level(inner)
    if len(parts) == 1:
        return ""
    name = parts[0].strip()
    if "color" in name.lower() or "font" in name.lower() and name.lower() != "font":
        pass
    if "color" in name.lower():
        return ""
    args = parts[1:]
    named = []
    positional = []
    for a in args:
        a = a.strip()
        m = re.match(r"^([0-9]+)\s*=", a)
        if m:
            named.append((int(m.group(1)), a[m.end() :].strip()))
        elif re.match(r"^[A-Za-z_][A-Za-z0-9_ ()\-]*\s*=", a):
            continue
        else:
            positional.append(a)
    if named:
        named.sort(key=lambda t: t[0])
        for _k, val in reversed(named):
            if val:
                return val
    for a in reversed(positional):
        if a:
            return a
    return ""


def _clean_segment(text):
    """Clean one chunk of wikitext (no table handling)."""
    text = _COMMENT_RE.sub("", text)
    text = _GALLERY_RE.sub("", text)
    text = re.sub(r"\\frac\s*\{([\d.,]+)\}\s*\{([\d.,]+)\}", r"\1/\2", text)
    # <br> disappears, but keeps prose readable when it separated words
    # ("device.<br><br>Changes" -> "device. Changes"; "nerves.<br>+850%" gets
    # no space before the "+" boost - matches the verified dataset)
    text = re.sub(r"<br\s*/?>", "\x00", text, flags=re.I)
    text = _TAG_RE.sub("", text)
    # a space after <br> keeps prose readable ("[Quick Roll] [Quick Roll]",
    # "device. Changes") — but boost signs glue on directly
    # ("nerves.+850% Base Luck", matches the verified dataset)
    text = re.sub(r"\x00(?![+])", lambda m, _t=text: " " if (
        m.end() < len(_t)
        and (_t[m.end()].isalpha() or _t[m.end()] in "[*'”\"")
    ) else "", text)
    text = text.replace("\x00", "")
    text = text.replace("{{!}}", "!")
    for _ in range(60):
        spans = _innermost_template_spans(text)
        if not spans:
            break
        for start, end in reversed(spans):
            text = (
                text[:start]
                + _resolve_template(text[start + 2 : end - 2])
                + text[end:]
            )
    def _link_sub(m):
        inner = m.group(1)
        if re.match(r"^\s*File\s*:", inner, re.I):
            # image links carry no prose (sizes/captions like "|500px" are
            # layout junk) — drop them entirely
            return ""
        if re.match(r"^\s*Category\s*:", inner, re.I):
            return ""
        if "|" in inner:
            return inner.split("|", 1)[1]
        return inner

    # nested display brackets: [[Target|[Display]]] -> "[Display]"
    text = re.sub(r"\[\[([^\[\]|]+)\|((\[[^\[\]]*\])+)\]\]", r"\2", text)
    text = re.sub(r"\[\[([^\[\]]+)\]\]", _link_sub, text)
    text = re.sub(r"\[https?://[^\s\]]+(?:\s+([^\]]+))?\]", r"\1", text, flags=re.I)
    text = text.replace("'''", "").replace("''", "")
    text = re.sub(r"\s+data-[a-z-]+=\"[^\"]*\"", "", text)
    text = _html.unescape(text)
    # "Lunar : Full Moon" -> "Lunar: Full Moon"; ":Flushed:" keeps its
    # leading colon ("2,000x :Flushed:" -> "2,000x:Flushed:")
    text = re.sub(r"[ \t]+:", ":", text)
    # "</b> )" -> ")" (reference: "((1 + Basic Buff) x Bonus Roll ...)")
    text = re.sub(r"[ \t]+\)", ")", text)
    return text


def clean_wikitext(text, join_lines=True, joiner=" "):
    """Wiki markup -> plain text. Keeps lines starting with "-" (boosts like
    "-50% Luck" must survive). Table structure is dropped but table cell
    text is preserved. Lines are joined with `joiner` (quotes/prose use " ",
    obtainment sections and table cells use "; " unless join_lines=False)."""
    if not text:
        return ""
    text = _clean_segment(text)
    lines = []
    for raw_line in text.split("\n"):
        line = raw_line.strip()
        if not line:
            continue
        if re.match(r"^\{\|", line) or re.match(r"^\|\}", line) or line == "|-":
            continue
        # table rows: split cells on | / || but keep cell text
        if line.startswith("|"):
            body = line[1:]
            body = re.sub(r"\|\|", " | ", body)
            segs = [s.strip() for s in body.split("|")]
            segs = [s for s in segs if s]
            if segs:
                lines.append(" ".join(segs))
            continue
        if line.startswith("!"):
            continue
        if re.match(r"^={2,4}.*={2,4}$", line):
            continue  # heading lines never belong to the prose
        line = re.sub(r"^\*+", "", line).strip()
        line = re.sub(r"[ \t]+", " ", line).strip()
        if line:
            lines.append(line)
    if not lines:
        return ""
    if not join_lines:
        return "\n".join(lines).strip()
    return joiner.join(lines).strip()


def _canon(name):
    return re.sub(r"[^a-z0-9]", "", str(name or "").lower())


_TRIVIAL_TEXTS = {"...", "???", "tba", "tbd", "[link here]", "n/a", "na", "none", "-", "unobtainable", "[description empty]"}


def _is_trivial_text(value, name=""):
    """True for descriptions that carry no information: empty, "???",
    "..." or just the item's own name ("Random Potion Sack." for the
    Random Potion Sack page)."""
    canon = _canon(value)
    if not canon or canon in {_canon(t) for t in _TRIVIAL_TEXTS}:
        return True
    if name and canon == _canon(name):
        return True
    return False


def _record_has_content(rec, name=""):
    """A record is worth keeping when it explains something: a usage, an
    effect, a drop list, or a description that is not a trivial stub."""
    return bool(
        rec.get("usage")
        or rec.get("effects")
        or rec.get("drops")
        or not _is_trivial_text(rec.get("description", ""), name)
    )


_DUPLICATED_EFFECT_TOKEN_RE = re.compile(
    r"\[([^\[\]]+)\] \[\1\]([:.]?)", re.S
)


def _dedupe_effect_tokens(text):
    """Wiki potion quotes repeat the effect name before its stat block
    ("Gives you 5 minutes of [Fortune I] [Fortune I]: +50% Luck") — the
    second token is the effect header of the stat line. Collapse the
    duplicate so the description reads naturally."""
    if not text:
        return text
    text = _DUPLICATED_EFFECT_TOKEN_RE.sub(r"[\1]\2", text)
    text = re.sub(r"\{([^{}]+)\} \{\1\}([:.]?)", r"{\1}\2", text)
    # infobox metadata fragments leak into quotes ("[Potion Group]: Misc
    # [Potion Tier]: Mythic As you drink...") — drop them
    text = re.sub(r"\[Potion (?:Group|Tier)\]\s*:\s*\S+\s*", "", text)
    return text


def _drop_leading_colon_fragment(text):
    """Drop a trailing "; The types of potions ... are:" lead-in — it only
    introduces the drop table that follows and reads badly on its own."""
    if not text:
        return text
    parts = text.split("; ")
    while len(parts) > 1 and parts[-1].rstrip().endswith(":"):
        parts.pop()
    return "; ".join(parts).strip()


def _lead_prose(text):
    """Cleaned prose BEFORE the first heading of a page (tables stripped).
    Pages like Random Rune Chest open with the real intro paragraph above
    any ==Heading==. Infobox/quote templates ({{Item Quote}}, {{Potion}},
    {{Gears Infobox}}...) are NOT prose — they are removed entirely instead
    of collapsing into stray argument text ("Description", "potion]] ...")."""
    if not text:
        return ""
    m = _HEADING_RE.search(text)
    lead = text[: m.start()] if m else text
    for _ in range(60):
        spans = _innermost_template_spans(lead)
        if not spans:
            break
        for start, end in reversed(spans):
            lead = lead[:start] + lead[end:]
    cleaned = clean_wikitext(_strip_tables(lead), joiner="; ")
    # disambiguation/notices hatnotes are never item prose
    cleaned = re.sub(r"This article is about[^.;]*[.;]?\s*", "", cleaned)
    cleaned = re.sub(r"For more uses of[^.;]*[.;]?\s*", "", cleaned)
    return cleaned.strip()


_TABLE_CELL_ATTRIBUTES = re.compile(
    r"""^\s*(?:[\w:-]+\s*=\s*(?:"[^"]*"|'[^']*'|[^\s|]+)\s*)+\|\s*"""
)
_TABLE_ROWSPAN = re.compile(r"""\browspan\s*=\s*["']?(\d+)""", re.I)


def _wiki_table_rows(table):
    rows = []
    row = []
    for raw in table.splitlines():
        line = raw.strip()
        if line.startswith(("|-", "|}")):
            if row:
                rows.append(row)
            row = []
        elif line.startswith(("!", "|")) and not line.startswith("|+"):
            header = line[0] == "!"
            separator = "!!" if header else "||"
            for cell in _split_top_level(line[1:], separator):
                attributes = _TABLE_CELL_ATTRIBUTES.match(cell)
                span = _TABLE_ROWSPAN.search(attributes[0]) if attributes else None
                rowspan = min(int(span[1]), 100) if span else 1
                row.append((header, cell[attributes.end():] if attributes else cell, rowspan))
        elif line and row and not line.startswith(("{|", "|+")):
            header, cell, rowspan = row[-1]
            row[-1] = (header, f"{cell}\n{line}", rowspan)
    if row:
        rows.append(row)
    result = []
    carried = {}
    for row in rows:
        cells = []
        index = 0
        while index < len(row) or carried and len(cells) <= max(carried):
            column = len(cells)
            if column in carried:
                header, cell, remaining = carried[column]
                if remaining > 1:
                    carried[column] = (header, cell, remaining - 1)
                else:
                    del carried[column]
            elif index < len(row):
                header, cell, rowspan = row[index]
                if rowspan > 1:
                    carried[column] = (header, cell, rowspan - 1)
                index += 1
            else:
                header, cell = False, ""
            cells.append((header, cell))
        result.append(cells)
    return result


def _clean_table_cells(table):
    rows = ([clean_wikitext(cell, joiner="; ") for header, cell in row if not header]
            for row in _wiki_table_rows(table))
    return [[cell for cell in row if cell] for row in rows if any(row)]


def _drops_text(body, include_description=False):
    """Readable drop table of a chest item ("Lucky Potion — 50%; ...").

    Looks for the item's Drops / Item Chances / Contents / Usage section and
    parses its FIRST table (Item | Rarity | [Quantity]). Sections that hold
    prose only yield "" (no drops -> no field, never invented).

    Wiki quirk: several chest pages never close their tables (no "|}" line
    before the next tab/heading), so the table body runs to the section end —
    accept an unclosed table too.
    """
    if not body:
        return ""
    table_body = ""
    seen = set()
    for n in _DROPS_SECTION_NAMES:
        want = _canon(n)
        if want in seen:
            continue
        seen.add(want)
        for heading, _level, section in _sections(body):
            head_key = _canon(heading.split("|")[-1])
            if head_key != want and _canon(heading) != want:
                continue
            m0 = re.search(r"(?m)^\s*\{\|.*$", section)
            if m0:
                m1 = re.search(r"(?m)^\s*\|\}\s*$", section[m0.start():])
                table_body = section[m0.start():] if not m1 else section[m0.start(): m0.start() + m1.end()]
                break
        if table_body:
            break
    if not table_body and include_description:
        # some chest tabs keep their drop table inside the Description
        # section (Video Event Potion Chest) — only chest items may fall
        # back to it, potions must never pick up chance tables this way
        for heading, _level, section in _sections(body):
            if _canon(heading.split("|")[-1]) != _canon("Description") and _canon(heading) != _canon("Description"):
                continue
            m0 = re.search(r"(?m)^\s*\{\|.*$", section)
            if m0:
                m1 = re.search(r"(?m)^\s*\|\}\s*$", section[m0.start():])
                table_body = section[m0.start():] if not m1 else section[m0.start(): m0.start() + m1.end()]
                break
    if not table_body:
        return ""
    entries = []
    for cells in _clean_table_cells(table_body):
        if len(cells) < 2:
            continue
        item, chance, qty = cells[0], "", ""
        for cell in cells[1:]:
            if not chance and "%" in cell:
                chance = cell
            elif not qty and re.fullmatch(r"[0-9][0-9,]*", cell):
                qty = cell.replace(",", "")
        if not chance:
            continue  # header row / not a drop entry
        if item.lower() in ("item", "rune", "potion"):
            continue
        entry = f"{item} — {chance}"
        if qty and qty != "1":
            entry += f" x{qty}"
        entries.append(entry)
    return "; ".join(entries)


def _is_chest_name(name):
    """Chest-style container items (the wiki has no Category:Chests, so the
    name is the only reliable signal)."""
    low = str(name or "").lower()
    return (
        "chest" in low
        or "sack" in low
        or "gift box" in low
        or "ice box" in low
        or "random box" in low
        or name in CHEST_SINGLE_PAGES
    )


# ------------------------------------------------------------------
# Template / structure extraction
# ------------------------------------------------------------------


def _find_template(text, name, start=0):
    """Locate a balanced {{Name ...}} template. Returns (inner, end) or None."""
    empty = re.compile(r"\{\{\s*" + re.escape(name) + r"\s*\}\}", re.I)
    m = empty.search(text, start)
    if m:
        return ("", m.end())
    pattern = re.compile(r"\{\{\s*" + re.escape(name) + r"\s*[|:]", re.I)
    m = pattern.search(text, start)
    if not m:
        return None
    open_start = m.start()
    depth = 1
    j = m.end()
    n = len(text)
    while j < n - 1:
        if text[j : j + 2] == "{{":
            depth += 1
            j += 2
        elif text[j : j + 2] == "}}":
            depth -= 1
            if depth == 0:
                return (text[open_start + 2 : j], j + 2)
            j += 2
        else:
            j += 1
    return None


def _split_top_level(inner, separator="|"):
    """Split template inner content on top-level '|' (respect {{ }}, [[ ]],
    and <gallery> blocks)."""
    parts = []
    buf = []
    depth = 0
    link_depth = 0
    i = 0
    n = len(inner)
    low = inner.lower()
    while i < n:
        if low.startswith("<gallery", i):
            close = inner.find(">", i)
            if close != -1:
                buf.append(inner[i : close + 1])
                i = close + 1
                # skip to </gallery>
                endm = re.compile(r"</gallery\s*>", re.I).search(inner, i)
                if endm:
                    buf.append(inner[i : endm.end()])
                    i = endm.end()
                continue
        two = inner[i : i + 2]
        if two == "[[":
            link_depth += 1
            buf.append(two)
            i += 2
            continue
        if two == "]]" and link_depth:
            link_depth -= 1
            buf.append(two)
            i += 2
            continue
        if link_depth == 0:
            if two == "{{":
                depth += 1
                buf.append(two)
                i += 2
                continue
            if two == "}}":
                depth = max(0, depth - 1)
                buf.append(two)
                i += 2
                continue
            if depth == 0 and inner.startswith(separator, i):
                parts.append("".join(buf))
                buf = []
                i += len(separator)
                continue
        buf.append(inner[i])
        i += 1
    parts.append("".join(buf))
    return parts


def _parse_template_args(inner):
    """Parse template arguments into (named, positional). Keys lowercased."""
    named = {}
    positional = []
    for idx, part in enumerate(_split_top_level(inner)):
        if idx == 0:
            continue
        m = re.match(r"^\s*([^=|]*?)\s*=\s*(.*)$", part, re.S)
        if m and m.group(1).strip() and re.fullmatch(
            r"[0-9A-Za-z_ ()\-]*", m.group(1).strip()
        ):
            named[m.group(1).strip().lower()] = m.group(2)
        else:
            positional.append(part)
    return named, positional


def extract_template(text, name):
    """Parsed (named, positional) args of the FIRST {{Name ...}}, or None."""
    found = _find_template(text, name)
    if not found:
        return None
    inner, _end = found
    return _parse_template_args(inner)


def extract_item_quote_arg1(text):
    """{{Item Quote}} first argument — positional or named "1". The template
    name is never part of the result."""
    parsed = extract_template(text, "Item Quote")
    if parsed is None:
        return ""
    named, positional = parsed
    val = named.get("1")
    if val is None and positional:
        val = positional[0]
    return val or ""


def _gallery_files(value):
    """File names from an image field: a File: link or a <gallery> block
    (first entry wins — it is the Inventory preview)."""
    if not value:
        return []
    files = []
    gal = re.search(r"<gallery[^>]*>(.*?)</gallery[^>]*>", value, re.S | re.I)
    if gal:
        for line in gal.group(1).split("\n"):
            line = line.strip()
            if not line:
                continue
            name = line.split("|")[0].strip()
            name = re.sub(r"^\s*File\s*:", "", name, flags=re.I)
            if name:
                files.append(name)
        return files
    for m in re.finditer(r"\[\[\s*File\s*:\s*([^\]|]+)", value, re.I):
        files.append(m.group(1).strip())
    if not files:
        v = value.strip()
        v = re.sub(r"^\s*File\s*:", "", v, flags=re.I)
        v = v.split("|")[0].strip()
        # a bare file name (spaces are legal on the wiki: "Potion Chest
        # (Regular).gif") — only accept values that look like media files
        if v and re.search(r"\.(png|gif|jpe?g|webp|svg|webm|mp3|ogg|wav)$", v, re.I):
            files.append(v)
    return files


def _split_tabber(text):
    """Split outer item tabs only. Subtables such as Native Chances aren't items."""
    tabs = []
    depth = 0
    start = 0
    parts = []
    for token in re.finditer(r"<(/?)tabber\b[^>]*>", text, re.I):
        if not token[1]:
            if depth == 0:
                parts = []
                start = token.end()
            elif depth == 1:
                parts.append(text[start:token.start()])
            depth += 1
        elif depth:
            depth -= 1
            if depth == 1:
                start = token.end()
            elif depth == 0:
                parts.append(text[start:token.start()])
                _collect_tabs("\n".join(parts), tabs)
    return tabs


def _collect_tabs(body, tabs):
    for part in re.split(r"(?m)^[ \t]*\|-(?=\|)", body):
        label, sep, content = part.partition("=")
        label = label.strip().lstrip("|").strip()
        if sep and label and "\n" not in label and not label.startswith("<"):
            tabs.append((label, content))


_HEADING_RE = re.compile(r"(?m)^(={2,4})\s*(.+?)\s*\1(?:[^\n]*)$")


def _sections(text):
    """Yield (heading, level, body). A section body extends until the next
    heading of the same or higher level, so "===Current===" bullet lists
    under "==Obtainment==" stay inside the obtainment section."""
    matches = list(_HEADING_RE.finditer(text))
    out = []
    for i, m in enumerate(matches):
        level = len(m.group(1))
        start = m.end()
        end = len(text)
        for m2 in matches[i + 1:]:
            if len(m2.group(1)) <= level:
                end = m2.start()
                break
        out.append((m.group(2).strip(), level, text[start:end]))
    return out


def _strip_tables(body):
    """Remove wiki table blocks entirely (prose only)."""
    out_lines = []
    in_table = False
    depth = 0
    for line in body.split("\n"):
        stripped = line.strip()
        if re.match(r"^\{\|", stripped):
            in_table = True
            depth = 1
            continue
        if in_table:
            if re.match(r"^\|\}", stripped):
                in_table = False
                continue
            continue
        out_lines.append(line)
    return "\n".join(out_lines)


def _section_text(text, names):
    """Cleaned text of the first matching section whose PROSE (outside
    tables) is non-empty. Candidate headings are tried in the given
    priority order; a section that is only one table has empty prose —
    keep looking instead of stopping at raw non-empty text. Priority order
    is preserved exactly (no set iteration — "Obtainment" must win over
    "Brewing" when both exist)."""
    seen = set()
    for n in names:
        want = _canon(n)
        if want in seen:
            continue
        seen.add(want)
        for heading, _level, body in _sections(text):
            head_key = _canon(heading.split("|")[-1])
            if head_key != want and _canon(heading) != want:
                continue
            prose = clean_wikitext(_strip_tables(body), joiner="; ")
            if not prose:
                continue
            return prose
    return ""


# ------------------------------------------------------------------
# Record builders
# ------------------------------------------------------------------


def _join_boost(value):
    """Boost/effect fields. Bullet lines ("*...") are list items and join
    with "; " (reference: "+800% Luck; -50% Roll Speed"); plain wrapped
    lines join with " " (reference: "+10% Roll Speed. Or +100% During
    Rainy"). Lines starting with "-" are NEVER dropped."""
    if not value:
        return ""
    parts = []
    for line in value.split("\n"):
        raw = line.strip()
        if not raw:
            continue
        is_bullet = raw.startswith("*")
        if is_bullet:
            raw = raw[1:].strip()
        cleaned = clean_wikitext(raw, join_lines=False)
        cleaned = re.sub(r"[ \t]+", " ", cleaned).strip()
        if not cleaned:
            continue
        if parts:
            parts.append(("; " if is_bullet else " ") + cleaned)
        else:
            parts.append(cleaned)
    return "".join(parts).strip()


def _recipe_lines(value):
    """Bullet list of the Gears Infobox "recipe" param -> clean ingredient
    lines ("1x Gargantua", "70x Kyawthuite", …).

    Only bullet entries count as recipe lines (the verified dataset treats
    plain-line "recipes" — Darkshader, Hologrammer, Luck Glove, Ragnaröker —
    as no recipe at all: flags stay empty, how_to_get has no Recipe part).
    A literal "N/A" recipe (Snow Rider, X-mas Champion) is no recipe."""
    if not value:
        return []
    lines = []
    for line in value.split("\n"):
        line = line.strip()
        if not line.startswith("*"):
            continue
        line = line[1:].strip()
        if not line:
            continue
        cleaned = clean_wikitext(line, join_lines=False)
        cleaned = re.sub(r"[ \t]+", " ", cleaned).strip()
        if cleaned:
            lines.append(cleaned)
    if len(lines) == 1 and lines[0].lower() in ("n/a", "na", "none", "-"):
        return []
    return lines


def _recipe_text(value):
    """Recipe list -> "1x Hologrammer, 2x Chromatic, ..."."""
    return ", ".join(_recipe_lines(value)).strip()


def _table_row_cells(row):
    """Split one wikitable row into its cell texts (inline || and multi-line
    continuation lines both join into the current cell)."""
    cells: list = []
    current = None
    for line in row.splitlines():
        s = line.strip()
        if s.startswith("|"):
            inline = s[1:].split("||")
            current = inline[0]
            cells.append(current)
            for extra in inline[1:]:
                cells.append(extra)
        elif s and current is not None and not s.startswith("!"):
            cells[-1] = cells[-1] + " " + s
    return cells


def _recipe_table_lines(wikitext):
    """Crafting table under "==Recipe==" -> ["1x Gargantua", ...].

    Rows are (Item | Quantity | Rarity). This is the page's structured recipe
    when the Gears Infobox carries none — without it items like Singularity
    Catalyst or Condensed Memory showed only "Jake's Workshop" as their
    obtainment and the ingredients were lost."""
    m = re.search(r"(?ms)^=+\s*Recipe\s*=+\s*$(.*?)(?=^=+|\Z)", wikitext or "")
    if not m:
        return []
    out = []
    for row in re.split(r"(?m)^\s*\|-.*$", m.group(1))[1:]:
        cells = _table_row_cells(row)
        if len(cells) < 2:
            continue
        item = clean_wikitext(cells[0], join_lines=False).strip()
        qty = clean_wikitext(cells[1], join_lines=False).strip()
        if not item or not qty or item.lower() in ("item", "n/a", "-"):
            continue
        out.append(qty if qty.lower().endswith("x") else f"{qty}x")
        out[-1] = f"{out[-1]} {item}"
    return out


def _obtainment_recipe_lines(wikitext):
    """Obtainment tables (Obtainment Method | Quantity | Recipe | Note) ->
    the ingredient list of the Brewing row.

    Potions like Haste / Fortune put their recipe into that column instead of
    a ==Recipe== section, so their crafting lists used to be invisible."""
    m = re.search(r"(?ms)^=+\s*(?:Obtainment|Brewing|How to Obtain)\s*=+\s*$(.*?)(?=^=+|\Z)", wikitext or "")
    if not m:
        return []
    for row in re.split(r"(?m)^\s*\|-.*$", m.group(1))[1:]:
        cells = _table_row_cells(row)
        if len(cells) < 3:
            continue
        method = clean_wikitext(cells[0], join_lines=False).lower()
        if not re.search(r"brew|craft", method):
            continue
        recipe_cell = clean_wikitext(cells[2], join_lines=False)
        out = []
        for part in re.split(r"[\n;]+", recipe_cell):
            part = re.sub(r"\s+", " ", part).strip(" ,")
            if part and part.lower() not in ("n/a", "na", "none", "-"):
                out.append(part)
        return out
    return []


def _gauntlet_record(name, slot, infobox_named, quote, categories):
    """Build one gauntlet/lantern/talisman record from parsed fields."""
    obtainment = clean_wikitext(infobox_named.get("obtainment", ""))
    boost = _join_boost(infobox_named.get("boost", ""))
    effect = _join_boost(infobox_named.get("effect", ""))
    recipe = _recipe_text(infobox_named.get("recipe", ""))
    usage = boost or effect
    description = clean_wikitext(quote or "")
    # No-fallback policy: a record needs at least one confirmed wiki text.
    if not usage and not description:
        return None
    how_to_get = obtainment
    if recipe:
        how_to_get = (
            (obtainment + " | Recipe: " + recipe)
            if obtainment
            else ("Recipe: " + recipe)
        )
    flags = []
    if recipe:
        flags.append("craftable")
    cat_names = [c.replace("Category:", "") for c in (categories or [])]
    if "Event" in cat_names or "Event Items" in cat_names or "Event Gears" in cat_names:
        flags.append("limited")
    record = {
        "name": name,
        "slot": slot,
        "category": slot,
        "limited": "limited" in flags,
        "thumbnail_url": "",
        "usage": usage,
        "how_to_get": how_to_get,
        "description": description,
        "flags": flags,
    }
    raw_info = {}
    if obtainment:
        raw_info["source"] = obtainment
    if boost:
        raw_info["boost(s)"] = boost
    if effect:
        raw_info["effect(s)"] = effect
    if recipe:
        raw_info["recipe"] = recipe
    if raw_info:
        record["raw_info"] = raw_info
    return record


def _page_image_files(wikitext):
    """Image files of a page/tab: the {{Gears Infobox}} image/gallery."""
    parsed = extract_template(wikitext, "Gears Infobox")
    if parsed is None:
        return []
    named, _pos = parsed
    return _gallery_files(named.get("image", ""))


def _match_url_for_file(resolved, f):
    return (
        resolved.get(f)
        or resolved.get(f.replace("_", " "))
        or resolved.get(f.replace(" ", "_"))
    )


def _thumbnail_file_from_url(url):
    """Best-effort wiki file name from a static.wikia thumbnail URL."""
    try:
        path = str(url).split("?")[0].split("#")[0]
        path = re.sub(r"/revision.*$", "", path)
        name = path.rstrip("/").split("/")[-1]
        return urllib.parse.unquote(name) if name else ""
    except Exception:
        return ""


def _resolve_thumbnails(thumb_requests, old_urls=(), timeout=20):
    """Resolve every requested file via imageinfo; keep an old thumbnail
    ONLY when its file still exists on the wiki."""
    all_files = []
    for _rec, files in thumb_requests:
        all_files.extend(files)
    old_files = []
    for url in old_urls:
        f = _thumbnail_file_from_url(url)
        if f:
            old_files.append(f)
    resolved = imageinfo_urls(all_files + old_files, timeout=timeout)
    if resolved is None:
        return  # cannot verify any file this run — leave thumbnails as-is
    old_ok = {}
    for url in old_urls:
        f = _thumbnail_file_from_url(url)
        if f and _match_url_for_file(resolved, f):
            old_ok[url] = True
    for rec, files in thumb_requests:
        url = ""
        for f in files:
            hit = _match_url_for_file(resolved, f)
            if hit:
                url = hit
                break
        if not url and rec.get("thumbnail_url") and rec["thumbnail_url"] in old_ok:
            url = rec["thumbnail_url"]
        rec["thumbnail_url"] = url


def build_gauntlets(progress=None, timeout=20):
    """Rebuild the gauntlets dataset from the live wiki. Returns the data
    dict, or None when the wiki is unavailable (caller keeps offline data)."""
    log = progress or (lambda msg: None)
    slots = {}
    for category, slot in (
        ("Category:Left Gear", "Left Hand"),
        ("Category:Right Gear", "Right Hand"),
    ):
        members = category_members(category, timeout=timeout)
        if members is None:
            log(f"[SolBookData] category unavailable: {category}")
            return None
        for t in members:
            slots[t] = slot
    log(f"[SolBookData] gauntlet pages: {len(slots)}")
    cats = page_categories(list(slots), timeout=timeout)
    if cats is None:
        log("[SolBookData] gauntlet categories unavailable")
        return None
    data = {}
    thumb_requests = []
    for title, slot in slots.items():
        status, text = fetch_page_status(title, timeout=timeout)
        if status == "unavailable":
            log(f"[SolBookData] page unavailable, kept out this run: {title}")
            continue
        if status == "missing":
            continue
        parsed = extract_template(text, "Gears Infobox")
        if parsed is None:
            continue
        named, _pos = parsed
        name = clean_wikitext(named.get("title", "")) or title
        rec = _gauntlet_record(
            name, slot, named, extract_item_quote_arg1(text), cats.get(title) or []
        )
        if not rec:
            log(f"[SolBookData] no confirmed data, dropped: {title}")
            continue
        thumb_requests.append((rec, _page_image_files(text)))
        data[rec["name"]] = rec
    # Lanterns and talismans: tabber tabs on shared pages, slot "Pocket".
    for page in ("Lanterns", "Talismans"):
        status, text = fetch_page_status(page, timeout=timeout)
        if status != "ok":
            log(f"[SolBookData] page unavailable: {page}")
            continue
        for label, body in _split_tabber(text):
            parsed = extract_template(body, "Gears Infobox")
            if parsed is None:
                continue
            named, _pos = parsed
            name = clean_wikitext(named.get("title", "")) or label
            rec = _gauntlet_record(name, "Pocket", named, extract_item_quote_arg1(body), [])
            if not rec:
                log(f"[SolBookData] no confirmed data, dropped tab: {label}")
                continue
            thumb_requests.append((rec, _page_image_files(body)))
            data[rec["name"]] = rec
    _resolve_thumbnails(
        thumb_requests,
        old_urls=[r.get("thumbnail_url", "") for r in data.values()],
        timeout=timeout,
    )
    log(f"[SolBookData] gauntlets built: {len(data)}")
    return data


# ------------------------------------------------------------------
# Items
# ------------------------------------------------------------------

_ROMAN_SUFFIX_RE = re.compile(r"\s+(?:I|II|III|IV|V|VI|VII|VIII|IX|X)$")
_BRACKET_RE = re.compile(r"\s*\([^)]*\)\s*$")


def _plural_forms(src):
    low = src.lower()
    if not src or low.endswith("s"):
        return []
    if low.endswith("y") and len(src) > 2 and src[-2] not in "aeiou":
        return [src[:-1] + "ies"]
    if re.search(r"(s|x|z|ch|sh)$", low):
        return [src + "es"]
    return [src + "s"]


def _page_candidates(name):
    """Resolution candidates for an item name, in order (verified rules):
    the direct page first, then plural forms of the name without
    bracket/roman-numeral suffix ("Godly Potion" -> "Godly Potions"). The
    stripped SINGULAR form itself is never fetched directly — a name like
    "Red Moon Potion II" must not resolve to the separate "Red Moon Potion"
    page; its data lives on the "Red Moon Potions" aggregate tab."""
    base = str(name or "").strip()
    cands = [base]
    cands.extend(_plural_forms(base))
    stripped = _BRACKET_RE.sub("", base).strip()
    bare = _ROMAN_SUFFIX_RE.sub("", stripped).strip()
    for src in (stripped, bare):
        if src and src != base:
            cands.extend(_plural_forms(src))
    seen = set()
    out = []
    for c in cands:
        key = _canon(c)
        if key and key not in seen:
            seen.add(key)
            out.append(c)
    return out


def _match_tab_in_text(name, text):
    """If `text` is an aggregate page (contains <tabber>), return the record
    built from the tab whose label matches `name` — never the first tab
    (e.g. "Abyssal Lantern" redirects to the Lanterns page; taking the first
    infobox would return Wind Fairy Lantern data). Returns None otherwise."""
    if not text or "<tabber" not in text.lower():
        return None
    target = _canon(name)
    for label, body in _split_tabber(text):
        if _canon(label) != target:
            continue
        built = _potion_record_from_text(name, body)
        if built:
            rec, files = built
            return (rec, files)
        return None
    return None


_AUX_TAB_LABELS = {
    "native", "nonnative", "nativechances", "nativechance", "new", "old", "current",
    "olddesign", "newdesign", "video", "gallery", "trivia", "changelog",
    "skins", "skin", "design", "statistics", "stats",
}


def _tabber_is_auxiliary(text):
    """True when every <tabber> tab of a page is an auxiliary view
    ("Native Chances", "New"/"Old" skins, videos...) rather than a distinct
    item variant. Such pages describe ONE item, so a missing tab match must
    NOT discard the page — the whole page still parses fine."""
    tabs = _split_tabber(text)
    if not tabs:
        return False
    return all(_canon(label) in _AUX_TAB_LABELS for label, _body in tabs)


def _is_item_tab(label):
    return bool(_canon(label)) and _canon(label) not in _AUX_TAB_LABELS and not _excluded_item_page(label)


def _potion_record_from_text(name, wikitext):
    """Build an item record from a page/tab that uses {{Potion}},
    {{Gears Infobox}} or {{Item}}. Returns (record, thumbnail_files) or None."""
    quote = extract_item_quote_arg1(wikitext)
    description = clean_wikitext(quote or "")
    description = _dedupe_effect_tokens(description)
    usage = ""
    effects = ""
    how_to_get = ""
    gears_obtainment = ""
    recipe_lines: list = []
    drops = _drops_text(wikitext, include_description=_is_chest_name(name))
    thumbnail_files = []
    potion = extract_template(wikitext, "Potion")
    gears = extract_template(wikitext, "Gears Infobox")
    item = extract_template(wikitext, "Item")
    category = ""
    if potion is not None:
        named, _pos = potion
        boost = _join_boost(named.get("boost", ""))
        duration = clean_wikitext(named.get("duration", ""))
        if boost.lower() in ("none", "n/a", "na", "-"):
            boost = ""
        if duration.lower() in ("none", "n/a", "na", "-"):
            duration = ""
        effects = clean_wikitext(named.get("effect", ""))
        if effects and effects.lower() in ("none", "n/a", "na", "-"):
            effects = ""
        effects = _dedupe_effect_tokens(effects)
        usage = boost
        if boost and duration:
            usage = f"{boost} — lasts {duration}"
        thumbnail_files = _gallery_files(named.get("image1", "") or named.get("image", ""))
        category = "Potions"
    if gears is not None:
        named, _pos = gears
        boost = _join_boost(named.get("boost", ""))
        effect = _join_boost(named.get("effect", ""))
        if not usage:
            usage = boost or effect
        if not thumbnail_files:
            thumbnail_files = _gallery_files(named.get("image", ""))
        obtainment = clean_wikitext(named.get("obtainment", ""))
        if obtainment and not _is_trivial_text(obtainment):
            gears_obtainment = obtainment
        recipe_lines = _recipe_lines(named.get("recipe", ""))
    if item is not None:
        named, _pos = item
        effects = effects or clean_wikitext(named.get("effects", ""))
        if effects and effects.lower() in ("none", "n/a", "na", "-"):
            effects = ""
        effects = _dedupe_effect_tokens(effects)
        if not thumbnail_files:
            thumbnail_files = _gallery_files(named.get("image", ""))
    # A trivial quote ("Random Potion Sack.", "Coin.") is not a description:
    # fall back to the page/tab's Description / Overview / About prose.
    if _is_trivial_text(description, name):
        # the page's intro paragraph (above the first heading) first, then
        # the Description / Overview / About / Usage section prose
        description = _dedupe_effect_tokens(_lead_prose(wikitext))
        if _is_trivial_text(description, name):
            description = _section_text(
                wikitext, ("Description", "Overview", "About", "Profile", "Usage", "Function")
            )
            description = _dedupe_effect_tokens(description)
    description = _drop_leading_colon_fragment(description)
    if not usage and not description and not effects and not drops:
        return None
    # Chest-style items keep their Chests category even when the wiki page
    # uses the {{Potion}} template (Random Potion Sack, Random Rune Chest):
    # the wiki has no real Category:Chests to derive it from.
    if _is_chest_name(name):
        category = "Chests"
    if _is_trivial_text(description, name):
        description = ""
    # Obtainment section: candidate headings are tried in priority order
    # (verified: "How to Obtain" wins over "Recipe" when both exist); a
    # table-only section has empty prose — keep looking instead of stopping
    # at raw non-empty text.
    how_to_get = _section_text(
        wikitext,
        (
            "Obtainment",
            "How to Obtain",
            "How to obtain",
            "Brewing",
            "Recipe",
            "Requirements",
        ),
    )
    if not how_to_get:
        how_to_get = _drop_leading_colon_fragment(gears_obtainment)
    if not recipe_lines:
        # Some pages carry the ingredients only in the "==Recipe==" table
        # (Singularity Catalyst, Condensed Memory); potions like Haste and
        # Fortune keep them in the Recipe column of their Obtainment table.
        recipe_lines = _recipe_table_lines(wikitext) or _obtainment_recipe_lines(wikitext)
    record = {
        "name": name,
        "category": category,
        "thumbnail_url": "",
        "how_to_get": how_to_get,
        "usage": usage,
        "description": description,
        "flags": ["fandom"],
    }
    if recipe_lines:
        recipe = ", ".join(recipe_lines)
        record["recipe"] = recipe
        record["recipe_lines"] = recipe_lines
        record["flags"].append("craftable")
        if how_to_get and "recipe" not in how_to_get.lower():
            record["how_to_get"] = how_to_get + " | Recipe: " + recipe
    if effects:
        record["effects"] = effects
    if drops:
        record["drops"] = drops
    return record, thumbnail_files


def _item_availability(name, text="", row=None, aggregate=""):
    # A single page can carry both current and retired recipes. A notice in
    # the tab next door must not retire the whole family (Heavenly Potions).
    target = _canon(name)
    for label, body in _split_tabber(text):
        if _canon(label) == target:
            aggregate, text = text, body
            break
    if re.search(r"\{\{\s*Aura[ _]Notice\b[^{}]*?\btype\s*=\s*(?:Unobtainable|Removed)\b", text, re.I):
        return "unavailable"
    categories = {
        cat.strip().replace("_", " ").casefold()
        for cat in re.findall(r"\[\[\s*Category\s*:\s*([^|\]]+)", text, re.I)
    }
    if categories & {"unobtainable", "removed", "unreleased"}:
        return "unavailable"
    if categories & {"admin", "dev exclusive", "admin items"}:
        return "admin"
    if target in {"concertticketado", "vipconcertticketado", "miraclerose"}:
        return "available"
    if (row or {}).get("availability") == "unavailable":
        return "unavailable"
    if aggregate and not re.search(r"\{\{\s*Aura[ _]Notice\b[^{}]*?\bheader\s*=", aggregate, re.I):
        categories.update(cat.strip().casefold() for cat in
                          re.findall(r"\[\[\s*Category\s*:\s*([^|\]]+)", aggregate, re.I))
    if categories & {"unobtainable", "event items", "event", "removed"}:
        return "unavailable"
    if any(re.search(r"\b20\d\d(?: items)?$", cat) for cat in categories):
        return "unavailable"
    return (row or {}).get("availability")


def _items_table_rows(wikitext):
    rows = {}
    if not wikitext:
        return rows
    headings = list(_HEADING_RE.finditer(wikitext))
    heading = ""
    pos = 0
    for match in _TABLE_BLOCK_RE.finditer(wikitext):
        while pos < len(headings) and headings[pos].start() < match.start():
            heading = clean_wikitext(headings[pos].group(2))
            pos += 1
        retired = re.search(r"\b(?:Unobtainable|Event|Removed|Unreleased)\b", heading, re.I)
        table = _wiki_table_rows(match.group())
        if not table:
            continue
        headers = [clean_wikitext(cell).casefold() for _, cell in table[0]]
        if len(headers) < 3 or headers[0] not in {"image", "picture"} or headers[1] not in {"item", "potion"}:
            continue
        columns = {
            index: "how_to_get" if head.startswith("obtainment")
            else "description" if head == "description" else "usage"
            for index, head in enumerate(headers) if index >= 2
        }
        for row in table[1:]:
            cells = [cell for _, cell in row]
            if len(cells) < 2:
                continue
            files = _gallery_files(cells[0])
            name_raw = cells[1]
            if re.search(r"\{\{\s*Equipments\s*\||\[\[\s*(?:Lanterns|Talismans)\b", name_raw, re.I):
                continue
            name = clean_wikitext(name_raw)
            key = _canon(name)
            if not key or _excluded_item_page(name):
                continue
            fields = {}
            for index, column in columns.items():
                if index >= len(cells):
                    break
                value = clean_wikitext(cells[index], joiner="; ")
                if value and not _is_trivial_text(value, name):
                    fields[column] = value
            previous = rows.get(key, {})
            category = "Potions" if headers[1] == "potion" else previous.get("category", "")
            rows[key] = {
                **previous, **fields, "name": name, "category": category,
                **({"availability": "unavailable" if retired else "available"} if heading else {}),
                "files": files or previous.get("files", []),
            }
    return rows


def _item_record_from_row(name, row):
    return {
        "name": name,
        "category": row.get("category") or "",
        "thumbnail_url": "",
        "how_to_get": row.get("how_to_get", ""),
        "usage": row.get("usage", ""),
        "description": row.get("description", ""),
        "flags": ["fandom"],
    }, row["files"]


def _item_page_statuses(titles, timeout):
    states = {}
    titles = list(dict.fromkeys(titles))
    for i in range(0, len(titles), 30):
        batch = titles[i:i + 30]
        result = _api_json({
            "action": "query", "prop": "revisions", "rvprop": "content",
            "rvslots": "main", "redirects": "1", "titles": "|".join(batch),
            "format": "json", "formatversion": "2",
        }, timeout=timeout)
        query = (result or {}).get("query") or {}
        if not isinstance(query, dict):
            query = {}
        def redirects(field):
            return {entry["from"]: entry["to"] for entry in query.get(field) or []
                    if isinstance(entry, dict) and isinstance(entry.get("from"), str)
                    and isinstance(entry.get("to"), str)}
        normalized = redirects("normalized")
        redirected = redirects("redirects")
        pages = query.get("pages") or []
        if isinstance(pages, dict):
            pages = pages.values()
        pages = {page["title"]: page for page in pages
                 if isinstance(page, dict) and isinstance(page.get("title"), str)}
        for title in batch:
            canonical = normalized.get(title, title)
            page = pages.get(redirected.get(canonical, canonical), {})
            revisions = page.get("revisions") or []
            rev = revisions[0] if isinstance(revisions, list) and revisions and isinstance(revisions[0], dict) else {}
            slots = rev.get("slots") or {}
            slot = (slots.get("main") or rev) if isinstance(slots, dict) else {}
            text = (slot.get("content") or slot.get("*")) if isinstance(slot, dict) else None
            if isinstance(text, str) and text.strip() and not text.lstrip().lower().startswith("#redirect"):
                states[title] = ("ok", text)
            else:
                states[title] = ("missing" if page.get("missing") else "unavailable", "")
    return states


def build_items(seed_names, progress=None, timeout=20):
    """Rebuild the items dataset from the live wiki.

    seed_names: curated names to refresh (the verified dataset's keys). The
    pipeline refreshes every seed name, adds genuinely new aggregated
    potion/rune/chest tabs, discovers item pages that are still missing
    from the dataset (via the wiki's own Category:Items listing), and drops
    records whose data is confirmed gone.
    Returns (data, uncertain_names, dropped_names); data is None when the
    wiki is unavailable (caller keeps the offline dataset).
    """
    log = progress or (lambda msg: None)
    seed_names = [n for n in (seed_names or []) if n]
    data = {}
    dropped = []
    uncertain = []
    thumb_requests = []

    aggregate_pages = AGGREGATED_POTION_PAGES + AGGREGATED_CHEST_PAGES + AGGREGATED_ITEM_PAGES + (RUNES_PAGE,)
    indexes = _item_page_statuses((*aggregate_pages, ITEMS_PAGE), timeout)
    aggregate_tabs = {}
    for page in aggregate_pages:
        status, text = indexes[page]
        if status == "ok":
            aggregate_tabs[page] = _split_tabber(text)
        else:
            log(f"[SolBookData] aggregate page unavailable: {page}")
            aggregate_tabs[page] = []
    items_rows = {}
    status, text = indexes[ITEMS_PAGE]
    if status == "ok":
        items_rows = _items_table_rows(text)
    else:
        log("[SolBookData] Items page unavailable")

    def match_tab(target):
        for page, tabs in aggregate_tabs.items():
            for label, body in tabs:
                if _canon(label) == target:
                    if page == RUNES_PAGE:
                        cat = "Runes"
                    elif page in AGGREGATED_CHEST_PAGES:
                        cat = "Chests"
                    elif page in AGGREGATED_POTION_PAGES:
                        cat = "Potions"
                    elif page == "Drives":
                        cat = "Materials"
                    else:
                        cat = ""
                    return page, label, body, cat
        return None

    def resolve(name):
        # 1) aggregated potion/rune tab whose label matches the name exactly
        #    (hierarchical potions live there; a name like "Heavenly Potion I"
        #    must match ITS tab, never the page's first tab)
        target = _canon(name)
        tab = match_tab(target)
        row = items_rows.get(target)
        # 2) direct page — but never the aggregate pages themselves
        weak_page_record = None
        for cand in _page_candidates(name):
            if cand in _NON_ITEM_PAGES:
                continue
            status, text = sources[cand]
            if status == "unavailable":
                return ("unavailable", None, None)
            if status == "ok":
                guarded = _match_tab_in_text(name, text)
                if guarded is not None:
                    rec, files = guarded
                    rec["name"] = name
                    return ("ok", rec, files)
                if "<tabber" in text.lower() and not _tabber_is_auxiliary(text):
                    continue  # multi-item aggregate page without a matching tab
                built = _potion_record_from_text(name, text)
                if built:
                    rec, files = built
                    rec["name"] = name
                    if _record_has_content(rec, name) or not row:
                        return ("ok", rec, files)
                    # the page carries no real content (trivial quote, no
                    # boosts) — the Items-page row is the better source
                    weak_page_record = (rec, files)
        if tab:
            page, _label, body, cat = tab
            built = _potion_record_from_text(name, body)
            if built:
                rec, files = built
                rec["name"] = name
                rec["category"] = cat or rec.get("category")
                return ("ok", rec, files)
        # 3) Items page table rows (materials / easter / dev items)
        if row:
            return ("ok", *_item_record_from_row(name, row))
        if weak_page_record:
            return ("ok", weak_page_record[0], weak_page_record[1])
        if any(state == "unavailable" for state, _ in indexes.values()):
            return ("unavailable", None, None)
        return ("missing", None, None)

    names = list(seed_names)
    # discovery: aggregated potion/rune tabs that are not curated seeds yet
    existing_canon = {_canon(n) for n in names}
    for _page, tabs in aggregate_tabs.items():
        for label, _body in tabs:
            if _is_item_tab(label) and _canon(label) not in existing_canon:
                names.append(label)
                existing_canon.add(_canon(label))
                log(f"[SolBookData] new item from aggregate tabs: {label}")
    for key, row in items_rows.items():
        if key not in existing_canon:
            names.append(row["name"])
            existing_canon.add(key)
    # discovery pass: the wiki's Category:Items lists every item page.
    # Members the dataset does not know yet are resolved through the normal
    # pipeline; placeholder titles and aggregate pages are skipped and a
    # discovered record must carry real content (no "???"-only stubs).
    discovery_members = []
    for category in (ITEMS_DISCOVERY_CATEGORY, "Category:Potions", "Category:Material", "Category:Event Items"):
        members = category_members(category, timeout=timeout)
        if members is None:
            log(f"[SolBookData] discovery unavailable: {category}")
        else:
            discovery_members.extend(members)
    seed_canon = {_canon(n) for n in seed_names}
    for title in discovery_members:
        key = _canon(title)
        if not key or key in existing_canon or key in seed_canon:
            continue
        if _excluded_item_page(title):
            continue
        existing_canon.add(key)
        names.append(title)
        log(f"[SolBookData] new item from category: {title}")
    names = [name for name in names if not _excluded_item_page(name)]
    sources = _item_page_statuses(
        (candidate for name in names for candidate in _page_candidates(name) if candidate not in _NON_ITEM_PAGES),
        timeout,
    )
    for name in names:
        status, rec, files = resolve(name)
        if status == "unavailable":
            uncertain.append(name)
            continue
        if status == "missing":
            if name in seed_names:
                dropped.append(name)
                log(f"[SolBookData] no confirmed wiki data, dropped: {name}")
            continue
        if rec:
            target = _canon(name)
            row = items_rows.get(target) or {}
            source = next((sources[cand][1] for cand in _page_candidates(name)
                           if cand in sources and sources[cand][0] == "ok"), "")
            tab = match_tab(target)
            if tab:
                state = _item_availability(name, tab[2], row, indexes[tab[0]][1])
            else:
                state = _item_availability(name, source, row)
            if state:
                rec["availability"] = state
            if not rec.get("how_to_get") and not rec.get("recipe") and row.get("how_to_get"):
                rec["how_to_get"] = row["how_to_get"]
            if not _record_has_content(rec, name):
                for field in ("usage", "description"):
                    if row.get(field):
                        rec[field] = row[field]
            if (
                name not in seed_names
                and not rec.get("usage")
                and not rec.get("effects")
                and not rec.get("drops")
                and not rec.get("how_to_get")
                and _is_trivial_text(rec.get("description", ""), name)
            ):
                log(f"[SolBookData] discovered record has no real content, skipped: {name}")
                continue
            thumb_requests.append((rec, files or []))
            data[name] = rec
    # derive a category for brand-new records that have none (seed records
    # keep their curated category in refresh_items)
    uncategorized = [rec for rec in data.values() if not rec.get("category")]
    if uncategorized:
        cat_map = page_categories([r["name"] for r in uncategorized], timeout=timeout) or {}
        for rec in uncategorized:
            cats = [c.replace("Category:", "").lower() for c in cat_map.get(rec["name"], [])]
            if "chest" in rec["name"].lower() or any("chest" in c for c in cats):
                rec["category"] = "Chests"
            elif any("potion" in c for c in cats):
                rec["category"] = "Potions"
            elif any("tool" in c for c in cats) and "chest" not in rec["name"].lower():
                rec["category"] = "Tools"
            elif any("rune" in c for c in cats):
                rec["category"] = "Runes"
            else:
                rec["category"] = "Materials"
    _resolve_thumbnails(thumb_requests, timeout=timeout)
    log(
        f"[SolBookData] items built: {len(data)} (dropped {len(dropped)}, "
        f"uncertain {len(uncertain)})"
    )
    return data, uncertain, dropped


# ------------------------------------------------------------------
# Public refresh API
# ------------------------------------------------------------------

_ITEM_REQUIRED_FIELDS = (
    "name",
    "category",
    "thumbnail_url",
    "how_to_get",
    "usage",
    "description",
    "flags",
)
_GAUNTLET_REQUIRED_FIELDS = (
    "name",
    "slot",
    "category",
    "limited",
    "thumbnail_url",
    "usage",
    "how_to_get",
    "description",
    "flags",
)
_ACHIEVEMENT_REQUIRED_FIELDS = (
    "name",
    "category",
    "description",
    "obtainment",
    "reward",
)
_PLACEHOLDER_CANON = {_canon(n) for n in ("???", "test item", "Gear A", "Gear B", "Potion")}


def _excluded_item_page(title):
    return ((title in _NON_ITEM_PAGES and title not in POTION_INDEX_ITEMS)
            or title.startswith("Updates/") or _canon(title) in _PLACEHOLDER_CANON)


def validate_records(data, kind, seed_count=None):
    """Sanity gate for a freshly built dataset. Returns (ok, reason)."""
    if not isinstance(data, dict) or not data:
        return (False, "empty dataset")
    if kind == "gauntlets":
        required = _GAUNTLET_REQUIRED_FIELDS
    elif kind == "achievements":
        required = _ACHIEVEMENT_REQUIRED_FIELDS
    elif kind == "npcs":
        required = ("name", "summary", "sections")
    else:
        required = _ITEM_REQUIRED_FIELDS
    for key, rec in data.items():
        if not isinstance(key, str) or not key.strip() or not isinstance(rec, dict):
            return (False, f"invalid record: {key}")
        if not isinstance(rec.get("name"), str) or not rec["name"].strip():
            return (False, f"{key}: no readable name")
        if "availability" in rec and rec["availability"] not in ("available", "unavailable", "admin"):
            return (False, f"{key}: invalid availability")
        for field in ("description", "usage", "how_to_get", "summary", "obtainment", "thumbnail_url"):
            if field in rec and not isinstance(rec[field], str):
                return (False, f"{key}: invalid {field}")
        for field in ("sections", "flags", "recipe_lines"):
            if field in rec and not isinstance(rec[field], list):
                return (False, f"{key}: invalid {field}")
        for field in required:
            if field not in rec:
                return (False, f"{key}: missing field {field}")
        if _canon(key) in _PLACEHOLDER_CANON or _canon(rec.get("name", "")) in _PLACEHOLDER_CANON:
            return (False, f"placeholder record: {key}")
        if kind == "gauntlets":
            if not rec.get("usage") and not rec.get("description"):
                return (False, f"{key}: no confirmed usage/description")
        if kind == "achievements":
            if not rec.get("obtainment") and not rec.get("description"):
                return (False, f"{key}: no confirmed obtainment/description")
        if kind == "npcs":
            if not rec.get("summary") and not rec.get("sections"):
                return (False, f"{key}: no readable text")
    if seed_count:
        n = len(data)
        if n < seed_count * 0.95:
            return (False, f"record count {n} far below the verified {seed_count}")
        if n > seed_count * 1.8:
            return (False, f"record count {n} far above the verified {seed_count}")
    return (True, "")


def refresh_gauntlets(current=None, progress=None, timeout=20):
    """Build fresh gauntlet data. `current` is the offline dataset used for
    seed counts and thumbnail fallbacks. Returns the new dict, or None when
    the wiki is unavailable or the result fails validation (never a partial
    wipe)."""
    data = build_gauntlets(progress=progress, timeout=timeout)
    if data is None:
        return None
    # preserve curated record identity fields for known records
    for name, rec in data.items():
        old = (current or {}).get(name)
        if isinstance(old, dict) and old.get("category"):
            rec["category"] = old["category"]
    ok, reason = validate_records(
        data, "gauntlets", seed_count=len(current or {}) or None
    )
    if not ok:
        if progress:
            progress(f"[SolBookData] gauntlet refresh rejected: {reason}")
        return None
    _resolve_thumbnails(
        [(rec, []) for rec in data.values()],
        old_urls=[r.get("thumbnail_url", "") for r in (current or {}).values()]
        + [r.get("thumbnail_url", "") for r in data.values()],
        timeout=timeout,
    )
    if current:
        for name, rec in data.items():
            if not rec.get("thumbnail_url"):
                old = (current.get(name) or {}).get("thumbnail_url") or ""
                if old:
                    rec["thumbnail_url"] = old
    return data


def refresh_items(current=None, progress=None, timeout=20):
    """Build fresh item data. Returns (data, dropped); data is None when the
    wiki is unavailable or validation fails (caller keeps offline data).
    Records that could not be re-confirmed due to network trouble stay as
    they are — offline data is never wiped with emptiness."""
    current = current or {}
    seed_names = list(current.keys())
    data, uncertain, dropped = build_items(seed_names, progress=progress, timeout=timeout)
    if not data:
        return (None, [])
    for name in uncertain:
        if name in current and name not in data:
            data[name] = dict(current[name])
    # keep curated categories for known records
    for name, rec in data.items():
        old = current.get(name)
        if isinstance(old, dict):
            if old.get("category"):
                rec["category"] = old["category"]
            for field in ("availability", "description", "usage", "how_to_get", "effects", "drops",
                          "recipe_lines", "recipe", "thumbnail_url"):
                if old.get(field) and not rec.get(field):
                    rec[field] = old[field]
    ok, reason = validate_records(data, "items", seed_count=len(seed_names) or None)
    if not ok:
        if progress:
            progress(f"[SolBookData] item refresh rejected: {reason}")
        return (None, [])
    _resolve_thumbnails(
        [(rec, []) for rec in data.values()],
        old_urls=[r.get("thumbnail_url", "") for r in current.values()]
        + [r.get("thumbnail_url", "") for r in data.values()],
        timeout=timeout,
    )
    for name, rec in data.items():
        if not rec.get("thumbnail_url"):
            old = (current.get(name) or {}).get("thumbnail_url") or ""
            if old:
                rec["thumbnail_url"] = old
    return (data, dropped)


# ------------------------------------------------------------------
# Live detail views (analog of load_fandom_aura_detail)
# ------------------------------------------------------------------


class _DetailCache:
    """In-memory cache for live detail lookups. Error results are NEVER
    cached (a failed lookup must stay retryable)."""

    def __init__(self):
        self._items = {}
        self._gauntlets = {}


_DETAIL_CACHE = _DetailCache()


def _merge_detail(base, rec):
    result = dict(base or {})
    for key, val in rec.items():
        if val in (None, ""):
            continue
        result[key] = val
    return result


def load_item_detail(name, current=None, timeout=20):
    """Live wiki detail for one item; merges over the offline record."""
    name = str(name or "").strip()
    if not name:
        return {"error": "Empty item name"}
    cached = _DETAIL_CACHE._items.get(name)
    if isinstance(cached, dict) and cached and not cached.get("error"):
        return cached
    built = _resolve_single_item(name, timeout=timeout)
    if built is None:
        return {"error": "Fandom item page unavailable"}
    rec, files = built
    if files:
        resolved = imageinfo_urls(files, timeout=timeout) or {}
        for f in files:
            hit = _match_url_for_file(resolved, f)
            if hit:
                rec["thumbnail_url"] = hit
                break
    result = _merge_detail(current, rec)
    result["fandom_page"] = WIKI_BASE + name.replace(" ", "_")
    result["_metadata_source"] = "fandom"
    _DETAIL_CACHE._items[name] = result
    return result


def _resolve_single_item(name, timeout=20):
    """Resolution for ONE item (detail view): aggregate tab match -> direct
    page -> candidates -> Items table row. Returns (record, files) or None."""
    aggregate_pages = AGGREGATED_POTION_PAGES + AGGREGATED_CHEST_PAGES + AGGREGATED_ITEM_PAGES + (RUNES_PAGE,)
    candidates = [candidate for candidate in _page_candidates(name) if candidate not in _NON_ITEM_PAGES]
    sources = _item_page_statuses((*aggregate_pages, ITEMS_PAGE, *candidates), timeout)
    aggregate_tabs = {}
    for page in aggregate_pages:
        status, text = sources[page]
        if status == "ok":
            aggregate_tabs[page] = _split_tabber(text)
    target = _canon(name)

    def _page_cat(page):
        if page == RUNES_PAGE:
            return "Runes"
        if page in AGGREGATED_CHEST_PAGES:
            return "Chests"
        if page in AGGREGATED_POTION_PAGES:
            return "Potions"
        if page == "Drives":
            return "Materials"
        return ""

    for page, tabs in aggregate_tabs.items():
        for label, body in tabs:
            if _canon(label) != target:
                continue
            built = _potion_record_from_text(name, body)
            if built:
                rec, files = built
                rec["category"] = _page_cat(page) or rec.get("category")
                return (rec, files)
    row = None
    status, text = sources[ITEMS_PAGE]
    if status == "ok":
        row = _items_table_rows(text).get(target)
    weak_page_record = None
    for cand in candidates:
        status, text = sources[cand]
        if status == "unavailable":
            return None
        if status == "ok":
            guarded = _match_tab_in_text(name, text)
            if guarded is not None:
                return guarded
            if "<tabber" in text.lower() and not _tabber_is_auxiliary(text):
                continue  # multi-item aggregate page without a matching tab
            built = _potion_record_from_text(name, text)
            if built:
                if _record_has_content(built[0], name) or row is None:
                    return built
                weak_page_record = built
    if row:
        return _item_record_from_row(name, row)
    if weak_page_record:
        return weak_page_record
    return None


def load_gauntlet_detail(name, current=None, timeout=20):
    """Live wiki detail for one gauntlet/lantern/talisman."""
    name = str(name or "").strip()
    if not name:
        return {"error": "Empty gauntlet name"}
    cached = _DETAIL_CACHE._gauntlets.get(name)
    if isinstance(cached, dict) and cached and not cached.get("error"):
        return cached
    # 1) direct page (real gauntlets/devices). A redirect to the Lanterns /
    #    Talismans aggregate lands in the tab path below — the first tab's
    #    infobox must never be used for a different name.
    status, text = fetch_page_status(name, timeout=timeout)
    if status == "unavailable":
        return {"error": "Fandom gauntlet page unavailable"}
    tabber_text = text if (status == "ok" and "<tabber" in text.lower()) else ""
    if status == "ok" and not tabber_text:
        parsed = extract_template(text, "Gears Infobox")
        if parsed is not None:
            named, _pos = parsed
            cats = []
            cats_raw = _api_json(
                {
                    "action": "query",
                    "prop": "categories",
                    "titles": name,
                    "cllimit": "500",
                    "format": "json",
                    "formatversion": "2",
                },
                timeout=timeout,
            )
            if cats_raw:
                for p in (cats_raw.get("query") or {}).get("pages") or []:
                    if isinstance(p, dict):
                        cats = [c.get("title", "") for c in p.get("categories") or []]
            slot = ""
            if "Category:Left Gear" in cats:
                slot = "Left Hand"
            elif "Category:Right Gear" in cats:
                slot = "Right Hand"
            rec = _gauntlet_record(
                name,
                slot or str((current or {}).get("slot") or ""),
                named,
                extract_item_quote_arg1(text),
                cats,
            )
            if rec:
                files = _page_image_files(text)
                if files:
                    resolved = imageinfo_urls(files, timeout=timeout) or {}
                    for f in files:
                        hit = _match_url_for_file(resolved, f)
                        if hit:
                            rec["thumbnail_url"] = hit
                            break
                result = _merge_detail(current, rec)
                result["fandom_page"] = WIKI_BASE + name.replace(" ", "_")
                result["_metadata_source"] = "fandom"
                _DETAIL_CACHE._gauntlets[name] = result
                return result
    # 2) lantern / talisman tab — including the page the name redirects to
    tab_sources = []
    if tabber_text:
        tab_sources.append(("_redirect", tabber_text))
    for page in ("Lanterns", "Talismans"):
        status, text = fetch_page_status(page, timeout=timeout)
        if status == "ok":
            tab_sources.append((page, text))
    for page, text in tab_sources:
        found = False
        for label, body in _split_tabber(text):
            if _canon(label) != _canon(name):
                continue
            found = True
            parsed = extract_template(body, "Gears Infobox")
            if parsed is None:
                continue
            named, _pos = parsed
            rec = _gauntlet_record(
                name, "Pocket", named, extract_item_quote_arg1(body), []
            )
            if rec:
                files = _page_image_files(body)
                if files:
                    resolved = imageinfo_urls(files, timeout=timeout) or {}
                    for f in files:
                        hit = _match_url_for_file(resolved, f)
                        if hit:
                            rec["thumbnail_url"] = hit
                            break
                result = _merge_detail(current, rec)
                result["fandom_page"] = WIKI_BASE + (
                    name.replace(" ", "_") if page == "_redirect" else page.replace(" ", "_")
                )
                result["_metadata_source"] = "fandom"
                _DETAIL_CACHE._gauntlets[name] = result
                return result
        if found:
            break
    return {"error": "Fandom gauntlet page has no parseable infobox"}


# ------------------------------------------------------------------
# Achievements
# ------------------------------------------------------------------

ACHIEVEMENTS_PAGE = "Achievements"

_ACH_ICON_FILE_RE = re.compile(r"\[\[File:([^\]|]+)", re.I)
_ACH_FILE_LINK_RE = re.compile(r"\[\[File:[^\]]*\]\]", re.I)


def _achievement_table_rows(body):
    """Yield cell lists for every row of the achievements wikitable inside
    one tabber tab body. The wiki source never closes these tables with
    ``|}`` (the <table-progress-tracking> wrapper ends them), so the scan
    starts at ``{|`` and stops at the wrapper close tag."""
    m = re.search(r"(?m)^\s*\{\|.*$", body)
    if not m:
        return
    table = body[m.end():]
    stop = re.search(r"</table-progress-tracking>", table, re.I)
    if stop:
        table = table[:stop.start()]
    rows = re.split(r"(?m)^\s*\|-.*$", table)
    for row in rows[1:]:
        cells = []
        current = None
        for line in row.split("\n"):
            stripped = line.strip()
            if re.match(r"^[!|]", stripped) and not stripped.startswith("|}"):
                current = stripped[1:].strip()
                cells.append(current)
            elif current is not None:
                current += "\n" + line
                cells[-1] = current
        # a trailing empty cell (bare "|" line) is markup noise, not data
        while len(cells) > 4 and not clean_wikitext(cells[-1]):
            cells.pop()
        if cells:
            yield cells


def _achievement_record(category, cells):
    """Build one achievement record from parsed table cells, or None when
    the row carries no confirmed data."""
    icon_cell = cells[0] if cells else ""
    fm = _ACH_ICON_FILE_RE.search(icon_cell or "")
    icon_file = fm.group(1).strip() if fm else ""
    name = clean_wikitext(_ACH_FILE_LINK_RE.sub("", icon_cell or ""))
    name = str(name or "").strip().strip("|").strip()
    if not name:
        return None
    description = clean_wikitext(cells[1]) if len(cells) > 1 else ""
    obtainment = clean_wikitext(cells[2]) if len(cells) > 2 else ""
    reward = clean_wikitext(cells[3]) if len(cells) > 3 else ""
    if not description and not obtainment:
        return None
    return {
        "name": name,
        "category": category,
        "description": description,
        "obtainment": obtainment,
        "reward": reward,
        "icon_file": icon_file,
        "fandom_page": WIKI_BASE + ACHIEVEMENTS_PAGE.replace(" ", "_"),
        "_metadata_source": "fandom",
    }


def build_achievements(progress=None, timeout=20):
    """Rebuild the achievements dataset from the live wiki "Achievements"
    page (one tabber tab per category, one wikitable per tab: Badge /
    Description / Obtainment / Reward). Returns the data dict, or None when
    the wiki is unavailable (caller keeps offline data)."""
    log = progress or (lambda msg: None)
    status, text = fetch_page_status(ACHIEVEMENTS_PAGE, timeout=timeout)
    if status != "ok":
        log("[SolBookData] achievements page unavailable")
        return None
    data = {}
    icon_files = []
    for label, body in _split_tabber(text):
        category = clean_wikitext(label) or label
        for cells in _achievement_table_rows(body):
            rec = _achievement_record(category, cells)
            if not rec:
                log(f"[SolBookData] no confirmed data, dropped achievement row: {category}")
                continue
            key = rec["name"]
            if key in data:
                key = f"{rec['name']} ({category})"
            data[key] = rec
            if rec["icon_file"]:
                icon_files.append(rec["icon_file"])
    if not data:
        log("[SolBookData] achievements page parsed to nothing")
        return None
    urls = imageinfo_urls(icon_files, timeout=timeout)
    if urls:
        for rec in data.values():
            f = rec.get("icon_file", "")
            if f and f in urls:
                rec["thumbnail_url"] = urls[f]
    log(f"[SolBookData] achievements built: {len(data)}")
    return data


def refresh_achievements(current=None, progress=None, timeout=20):
    """Build fresh achievement data. Returns the new dict, or None when the
    wiki is unavailable or the result fails validation (never a partial
    wipe)."""
    log = progress or (lambda msg: None)
    data = build_achievements(progress=progress, timeout=timeout)
    if data is None:
        return None
    ok, reason = validate_records(
        data, "achievements", seed_count=len(current or {}) or None
    )
    if not ok:
        log(f"[SolBookData] achievements refresh rejected: {reason}")
        return None
    return data


# ------------------------------------------------------------------
# NPCs
# ------------------------------------------------------------------
# NPC pages are plain articles with tabber blocks, wikitables and gallery
# files. Serving the raw wikitext made Sol's Book look broken ("|-|New=",
# "File:Lime.png|...", "Category:NPC"), so the fetch pipeline converts every
# page into readable blocks once and the panel just renders them.
NPC_CATEGORY = "Category:NPC"

_MAGIC_WORD_RE = re.compile(r"(?i)__\w+__")
_NPC_EXT_LINK_RE = re.compile(r"\[(https?://\S+)\s+([^\]]+)\]")
_NPC_BARE_LINK_RE = re.compile(r"\[https?://[^\]]+\]")


def _npc_clean_links(text):
    """[https://… Label] → Label; a bare external link is dropped."""
    value = _NPC_EXT_LINK_RE.sub(r"\2", str(text or ""))
    value = _NPC_BARE_LINK_RE.sub("", value)
    return _clean_segment(value) if "{{" in value or "[[" in value else value
_GALLERY_LINE_RE = re.compile(r"(?i)^\s*(?:\[\[\s*)?(?:File|Image)\s*:")
_TABLE_BLOCK_RE = re.compile(r"(?ms)^[ \t]*\{\|.*?(?:^[ \t]*\|\}|\Z)")


def _dedupe_npc_headers(headers):
    """Side-by-side wiki tables repeat their header group in one row."""
    headers = [h for h in (headers or []) if h]
    for size in (2, 3, 4, 5):
        if headers and len(headers) % size == 0 and len(headers) >= size:
            chunk = headers[:size]
            if all(headers[i : i + size] == chunk for i in range(0, len(headers), size)):
                return list(chunk)
    return headers


def _npc_table_block(table):
    parsed = _wiki_table_rows(table)
    headers = []
    if parsed and all(header for header, _ in parsed[0]):
        headers = [clean_wikitext(cell) for _, cell in parsed.pop(0)]
    reduced = _dedupe_npc_headers(headers)
    rows = []
    for row in parsed:
        cells = [clean_wikitext(cell, joiner="; ") for _, cell in row]
        if cells == headers:
            continue
        if reduced and len(reduced) < len(headers):
            rows.extend(cells[i:i + len(reduced)] for i in range(0, len(cells), len(reduced)))
        else:
            rows.append(cells)
    headers = reduced
    rows = [row for row in rows if any(row)]
    if not rows and not headers:
        return None
    return {"type": "table", "headers": headers, "rows": rows}


_NPC_TAB_LABEL_RE = re.compile(r"(?:-\s*[\w ()'/-]+=\s*)+$")
_NPC_CAPTION_RE = re.compile(r"\.(?:png|gif|jpe?g|webp)\b", re.I)


def _npc_is_noise_text(text):
    """Leftover tab labels and image-caption runs are not article text."""
    value = str(text or "").strip()
    if not value:
        return True
    if _NPC_TAB_LABEL_RE.fullmatch(value):
        return True
    if re.fullmatch(r"\{\{Trivia2\s*\|\s*1\s*=|\}\}", value, re.I):
        return True
    if "|" in value and _NPC_CAPTION_RE.search(value):
        return True
    return False


def _npc_text_blocks(text):
    """Prose + bullet lists of one chunk, in reading order."""
    if not text:
        return []
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    text = _MAGIC_WORD_RE.sub("", text)
    kept = []
    for line in text.split("\n"):
        stripped = line.strip()
        if not stripped:
            kept.append("")
            continue
        if _GALLERY_LINE_RE.match(stripped):
            continue
        if re.match(r"(?i)^category\s*:", stripped):
            continue
        if re.fullmatch(r"-{4,}", stripped):
            continue
        # Residual tabber separators from snapshots captured without the
        # <tabber> wrapper ("|-|New=") must never reach the reader.
        if re.fullmatch(r"\|?-\|?\s*[A-Za-z][\w ()'/-]*\s*=\s*", stripped):
            continue
        if stripped.startswith("|-|"):
            continue
        kept.append(line)
    cleaned = _npc_clean_links(_clean_segment("\n".join(kept)))
    blocks = []
    bullets = []
    paragraph = []

    def _flush_paragraph():
        if paragraph:
            joined = " ".join(part.strip() for part in paragraph if part.strip()).strip()
            # A paragraph made only of leftover tab labels ("- New= - Old=")
            # carries no meaning; drop it instead of showing it.
            if joined and not _npc_is_noise_text(joined):
                blocks.append({"type": "p", "text": joined})
            paragraph.clear()

    def _flush_bullets():
        if bullets:
            blocks.append({"type": "list", "items": list(bullets)})
            bullets.clear()

    for raw in cleaned.split("\n"):
        line = raw.strip()
        if not line:
            continue
        heading = _HEADING_RE.fullmatch(line)
        if heading:
            _flush_paragraph()
            _flush_bullets()
            blocks.append({"type": "heading", "text": heading.group(2).strip()})
            continue
        if re.match(r"^[*#]\s*", line):
            _flush_paragraph()
            item = re.sub(r"^[*#]+\s*", "", line).strip()
            if item:
                bullets.append(item)
            continue
        # Definition-list dialogue (";Rig:" / ":quote") keeps one line per
        # speaker quote instead of being glued into one wall of text.
        if re.match(r"^[;:]\s*", line):
            _flush_paragraph()
            _flush_bullets()
            item = re.sub(r"^[;:]+\s*", "", line).strip()
            if item:
                blocks.append({"type": "p", "text": item})
            continue
        _flush_bullets()
        if line.startswith(("|", "!")):
            continue
        paragraph.append(line)
    _flush_paragraph()
    _flush_bullets()
    return blocks


def _npc_body_blocks(body):
    """One section body: tables in place, surrounding text as paragraphs."""
    blocks = []
    pos = 0
    for match in _TABLE_BLOCK_RE.finditer(body or ""):
        blocks.extend(_npc_text_blocks(body[pos:match.start()]))
        table = _npc_table_block(match.group(0))
        if table:
            blocks.append(table)
        pos = match.end()
    blocks.extend(_npc_text_blocks((body or "")[pos:]))
    return blocks


def _npc_split_tabs(body):
    """Tabber tabs, including snapshots that lost the <tabber> wrapper."""
    tabs = _split_tabber(body or "")
    if tabs:
        return tabs
    parts = re.split(r"(?m)^\|-(?=\|)", body or "")
    if len(parts) <= 1:
        return []
    tabs = []
    for part in parts[1:]:
        if "=" not in part:
            continue
        label, _, content = part.partition("=")
        label = label.strip().lstrip("|").strip()
        if label:
            tabs.append((label, content))
    return tabs


_ARCHIVED_NPC_QUESTS = {
    "lime": {
        "Summer 2026", "Easter 2026", "Valentine’s Day 2026", "Christmas 2025",
        "Halloween 2025", "Easter 2025", "Winter 2025", "Summer 2024",
        "Egg Hunt 2024", "Valentine's Day 2024", "2nd Anniversary Quest", "Horrific Disaster Quest",
        "Summer 2025",
    },
    "stella": {"2nd Anniversary Quest", "Halloween 2025"},
}
_EVENT_QUEST_NPCS = {"jackthepumpkin", "53axis", "54xyz"}


def _npc_key(name):
    return _canon(re.sub(r"\(\s*npc\s*\)", "", name, flags=re.I))


def _npc_section_blocks(body):
    blocks = []
    tabs = _npc_split_tabs(body or "")
    if tabs:
        for label, tab_body in tabs:
            tab_blocks = _npc_body_blocks(tab_body)
            if not tab_blocks:
                continue
            clean_label = clean_wikitext(label).strip()
            if clean_label:
                blocks.append({"type": "heading", "text": clean_label})
            blocks.extend(tab_blocks)
    else:
        blocks.extend(_npc_body_blocks(body))
    return blocks


def _current_npc_blocks(name, title, blocks):
    heading = _canon(title)
    npc = _npc_key(name)
    if heading in {"oldquests", "removedquests", "pastquests", "previousquests"}:
        return []
    if npc in _EVENT_QUEST_NPCS and "quest" in heading:
        return []
    if npc == "53axis" and heading == "overview":
        overview = next((block["text"] for block in blocks if block.get("type") == "p"), "")
        first_sentence = overview.split(". ", 1)[0].rstrip(".")
        return [{"type": "p", "text": first_sentence + "."}] if first_sentence else []
    if ((npc == "53axis" and heading == "dialogue") or
            (npc == "jackthepumpkin" and heading == "functionality")):
        return []
    archived = {_canon(label) for label in _ARCHIVED_NPC_QUESTS.get(npc, ())}
    if npc == "jackthepumpkin" and heading == "trivia":
        archived = {_canon("Halloween 2024")}
    elif heading not in {"quest", "quests", "dialogue", "shop"} or not archived:
        return blocks
    current = []
    include = True
    for block in blocks:
        if block.get("type") == "heading":
            include = _canon(block.get("text", "")) not in archived
        if include:
            current.append(block)
    return current


def _blocks_to_text(blocks):
    """Plain-text mirror of the blocks (older panel builds, search index)."""
    parts = []
    for block in blocks or []:
        kind = block.get("type")
        if kind in ("p", "heading"):
            parts.append(block.get("text", ""))
        elif kind == "list":
            parts.extend(f"• {item}" for item in block.get("items", []))
        elif kind == "table":
            headers = block.get("headers") or []
            if headers:
                parts.append(" | ".join(headers))
            for row in block.get("rows", []):
                parts.append(" | ".join(row))
    return "\n".join(p for p in parts if p).strip()


def _npc_image_files(wikitext):
    """Files of the NPC infobox (or the page's first image as a fallback)."""
    for name in ("NPC Infobox", "Infobox NPC", "NPC", "Infobox"):
        parsed = extract_template(wikitext, name)
        if not parsed:
            continue
        named, _pos = parsed
        files = [file for file in _gallery_files(str(named.get("image", ""))) if is_npc_portrait(file)]
        if files:
            return files
    found = re.findall(r"(?i)\[\[\s*(?:File|Image)\s*:\s*([^|\]]+)", wikitext or "")
    return [f.strip() for f in found if is_npc_portrait(f.strip())]


def is_npc_portrait(value):
    file = str(value or "").split("?", 1)[0]
    return bool(re.search(r"\.(?:png|webp|gif|jpe?g|svg|avif)(?:/revision/.*)?$", file, re.I)
                and not re.search(r"(?:^|/)CollectionIcon\.png(?:/|$)", file, re.I))


def _npc_page_portraits(titles, timeout):
    raw = _api_json({
        "action": "query", "titles": "|".join(titles), "prop": "pageimages",
        "piprop": "name", "pilicense": "any", "format": "json", "formatversion": "2",
    }, timeout=timeout) or {}
    return {p["title"]: p["pageimage"] for p in (raw.get("query") or {}).get("pages", [])
            if p.get("title") and is_npc_portrait(p.get("pageimage"))}


def _npc_group(categories):
    lowered = {str(c).lower() for c in categories or []}
    if any("boss" in c for c in lowered):
        return "Boss"
    if any("event" in c for c in lowered):
        return "Event"
    if any("merchant" in c for c in lowered):
        return "Merchant"
    return "Regular"


def _npc_record(title, wikitext, categories=None):
    """One NPC page → the record shape Sol's Book renders."""
    if not isinstance(wikitext, str) or not wikitext.strip():
        return None
    text = re.sub(r"(?is)<noinclude>.*?</noinclude>", "", wikitext)
    text = _MAGIC_WORD_RE.sub("", text)
    # {{PAGENAME}} is how many NPC pages name themselves; the template cleaner
    # drops unknown templates, which left sentences starting with "is a NPC".
    _title = str(title or "").strip()
    if _title:
        text = re.sub(
            r"\{\{\s*(?:PAGENAME|SUBPAGENAME|FULLPAGENAME)\s*\}\}",
            _title,
            text,
            flags=re.I,
        )
    first_heading = _HEADING_RE.search(text)
    lead = text[: first_heading.start()] if first_heading else text
    lead_blocks = _npc_text_blocks(lead)
    summary = " ".join(
        block.get("text", "") for block in lead_blocks if block.get("type") == "p"
    ).strip()
    # An infobox-only lead can leave just the page name as "summary".
    if (
        _canon(summary) == _canon(title)
        or len(summary) < 12
        or summary.lower().startswith("not to be confused")
    ):
        summary = ""
    sections = []
    sections_covered_to = 0
    for match in _HEADING_RE.finditer(text):
        if match.start() < sections_covered_to:
            continue
        heading = match.group(2).strip()
        boundary = _HEADING_RE.search(text, match.end())
        while boundary and len(boundary.group(1)) > len(match.group(1)):
            boundary = _HEADING_RE.search(text, boundary.end())
        sections_covered_to = boundary.start() if boundary else len(text)
        body = text[match.end():sections_covered_to]
        clean_title = clean_wikitext(heading).strip() or heading.strip()
        blocks = _current_npc_blocks(title, clean_title, _npc_section_blocks(body))
        if not blocks:
            continue
        sections.append({
            "title": clean_title,
            "text": _blocks_to_text(blocks),
            "blocks": blocks,
        })
    if not summary and not sections:
        return None
    if not summary:
        # Pages that open with an infobox have no lead prose; the first
        # readable paragraph of the first section is the right overview.
        for section in sections:
            for block in section.get("blocks", []):
                if block.get("type") == "p" and block.get("text"):
                    summary = block["text"]
                    break
            if summary:
                break
    files = _npc_image_files(text)
    return {
        "name": title,
        "group": "Event" if _npc_key(title) in _EVENT_QUEST_NPCS else _npc_group(categories),
        "summary": summary,
        "sections": sections,
        "image_file": files[0] if files else "",
        "image_url": "",
        "page": f"https://sol-rng.fandom.com/wiki/{title.replace(' ', '_')}",
        "categories": list(categories or []),
    }


def _clean_npc_block(block):
    """Strip external-link syntax from one already-built block."""
    if not isinstance(block, dict):
        return block
    kind = block.get("type")
    if kind in ("p", "heading"):
        block["text"] = _npc_clean_links(block.get("text", ""))
    elif kind == "list":
        block["items"] = [_npc_clean_links(item) for item in (block.get("items") or [])]
    elif kind == "table":
        block["headers"] = [_npc_clean_links(_TABLE_CELL_ATTRIBUTES.sub("", h, count=1))
                            for h in (block.get("headers") or [])]
        block["rows"] = [
            [_npc_clean_links(_TABLE_CELL_ATTRIBUTES.sub("", cell, count=1)) for cell in row]
            for row in (block.get("rows") or [])
        ]
    return block


def _dedupe_npc_records(data):
    """One record per NPC.

    The wiki renames pages ("53 Axis (NPC)" next to an older "53_Axis"), so a
    plain title merge produced two entries for the same character. Group by
    canonical name and keep the richer record (ties: the shorter title).
    """
    if not isinstance(data, dict):
        return data
    best = {}
    order = []
    for key, rec in data.items():
        if not isinstance(rec, dict):
            continue
        # "53 Axis (NPC)" and "53_Axis" are the same character; the suffix is
        # a wiki disambiguation, not part of the name.
        canon = _npc_key(str(rec.get("name") or key))
        if canon not in best:
            best[canon] = (key, rec)
            order.append(canon)
            continue
        prev_key, prev = best[canon]
        prev_score = (len(prev.get("sections") or []), -len(str(prev.get("name") or prev_key)))
        new_score = (len(rec.get("sections") or []), -len(str(rec.get("name") or key)))
        if new_score > prev_score:
            best[canon] = (key, rec)
    out = {}
    for canon in order:
        key, rec = best[canon]
        out[rec.get("name") or key] = rec
    return out


def clean_npc_dataset(data, progress=None):
    """Normalize an existing NPC snapshot (cleans raw wikitext sections)."""
    log = progress or (lambda msg: None)
    if not isinstance(data, dict):
        return {}
    cleaned = {}
    for name, rec in data.items():
        if not isinstance(rec, dict):
            continue
        blocks = []
        summary = str(rec.get("summary") or "").strip()
        if _npc_key(str(rec.get("name") or name)) == "53axis":
            summary = summary.split(". ", 1)[0]
            if summary:
                summary = summary.rstrip(".") + "."
        # An already-clean record only needs its summary vetted.
        for sec in rec.get("sections") or []:
            if not isinstance(sec, dict):
                continue
            sec_blocks = sec.get("blocks")
            if not isinstance(sec_blocks, list) or not sec_blocks:
                sec_blocks = _npc_section_blocks(str(sec.get("text") or ""))
            # Re-clean records that were normalized by an older pass: leftover
            # tab labels survive as plain paragraphs and must be dropped.
            sec_blocks = [
                b for b in sec_blocks
                if not (
                    isinstance(b, dict)
                    and b.get("type") == "p"
                    and _npc_is_noise_text(str(b.get("text") or ""))
                )
            ]
            title = str(sec.get("title") or "Section")
            sec_blocks = _current_npc_blocks(str(rec.get("name") or name), title, sec_blocks)
            if not sec_blocks:
                continue
            for block in sec_blocks:
                _clean_npc_block(block)
            blocks.append({
                "title": title,
                "text": _blocks_to_text(sec_blocks),
                "blocks": sec_blocks,
            })
        if summary and "\n" not in summary and "|" not in summary:
            # Short, already-prose summaries stay as-is.
            pass
        else:
            summary = _npc_clean_links(" ".join(
                b.get("text", "") for b in _npc_text_blocks(summary) if b.get("type") == "p"
            ).strip())
        if (
            _canon(summary) == _canon(rec.get("name") or name)
            or len(summary) < 12
            or summary.lower().startswith("not to be confused")
        ):
            # Name-only leftovers become the first real paragraph instead.
            summary = ""
            for section in blocks:
                for block in section.get("blocks", []):
                    if block.get("type") == "p" and block.get("text"):
                        summary = block["text"]
                        break
                if summary:
                    break
        cleaned[str(rec.get("name") or name)] = {
            "name": str(rec.get("name") or name),
            "group": rec.get("group") or "Regular",
            "summary": _npc_clean_links(summary),
            "sections": blocks,
            "image_url": rec.get("image_url") if is_npc_portrait(rec.get("image_url")) else "",
            "_portrait_verified": rec.get("_portrait_verified", False),
            "page": rec.get("page") or f"https://sol-rng.fandom.com/wiki/{str(name).replace(' ', '_')}",
        }
    cleaned = _dedupe_npc_records(cleaned)
    log(f"[SolBookData] npcs cleaned: {len(cleaned)}")
    return cleaned


def _pages_wikitext(titles, timeout=20):
    """Batched wikitext for up to 50 titles (one request, no per-page spam)."""
    out = {}
    titles = [t for t in titles if t]
    for i in range(0, len(titles), 50):
        params = {
            "action": "query",
            "prop": "revisions",
            "rvprop": "content",
            "rvslots": "main",
            "titles": "|".join(titles[i : i + 50]),
            "format": "json",
            "formatversion": "2",
        }
        raw = _api_json(params, timeout=timeout)
        if raw is None:
            return None
        for page in (raw.get("query") or {}).get("pages") or []:
            if not isinstance(page, dict) or page.get("missing"):
                continue
            revisions = page.get("revisions") or []
            content = ""
            if revisions:
                slots = (revisions[0] or {}).get("slots") or {}
                content = ((slots.get("main") or {}).get("content")) or ""
            if content:
                out[page.get("title", "")] = content
    return out


def build_npcs(progress=None, timeout=20):
    """Rebuild the NPC dataset from Category:NPC + page wikitext."""
    log = progress or (lambda msg: None)
    titles = category_members(NPC_CATEGORY, timeout=timeout)
    if titles is None:
        log("[SolBookData] NPC category unavailable")
        return None
    titles = [t for t in titles if t]
    if not titles:
        log("[SolBookData] NPC category is empty")
        return None
    pages = _pages_wikitext(titles, timeout=timeout)
    if not pages:
        log("[SolBookData] NPC pages unavailable")
        return None
    categories = page_categories(list(pages.keys()), timeout=timeout) or {}
    portraits = _npc_page_portraits(list(pages), timeout)
    data = {}
    icon_files = []
    for title, wikitext in pages.items():
        rec = _npc_record(title, wikitext, categories.get(title, []))
        if not rec:
            log(f"[SolBookData] NPC page without usable text: {title}")
            continue
        data[rec["name"]] = rec
        candidates = list(dict.fromkeys(filter(None, (portraits.get(title), rec.get("image_file")))))
        rec["portrait_files"] = candidates
        rec["_portrait_verified"] = bool(portraits.get(title))
        icon_files.extend(candidates)
    if not data:
        log("[SolBookData] NPC pages parsed to nothing")
        return None
    urls = imageinfo_urls(icon_files, timeout=timeout) or {}
    for rec in data.values():
        candidates = rec.pop("portrait_files")
        rec["image_url"] = next((urls[file] for file in candidates if file in urls), "")
        rec["_portrait_verified"] = bool(rec["_portrait_verified"] and candidates and urls.get(candidates[0]))
        rec.pop("image_file", None)
        rec.pop("categories", None)
    data = _dedupe_npc_records(data)
    log(f"[SolBookData] npcs built: {len(data)}")
    return data


def refresh_npcs(current=None, progress=None, timeout=20):
    """Fresh NPC data, or None when the wiki is unavailable.

    Live pages win, but records the live category no longer lists (hidden or
    archived NPCs that still exist in the game) are kept from `current`."""
    log = progress or (lambda msg: None)
    data = build_npcs(progress=progress, timeout=timeout)
    if data is None:
        return None
    if isinstance(current, dict) and current:
        merged = dict(current)
        for name, rec in data.items():
            old = current.get(name)
            if isinstance(old, dict) and not rec.get("image_url") and old.get("image_url"):
                rec["image_url"] = old["image_url"]
            merged[name] = rec
        data = _dedupe_npc_records(merged)
    data = clean_npc_dataset(data)
    ok, reason = validate_records(data, "npcs", seed_count=len(current or {}) or None)
    if not ok:
        log(f"[SolBookData] npcs refresh rejected: {reason}")
        return None
    return data
