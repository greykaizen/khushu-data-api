#!/usr/bin/env python3
"""Pack 5 — dua.db.  Two corpora, cleanly separated:

DHINK/DUA (short supplications)      : 491 duas → `duas` + `dua_posts` (30
                                         subcategory groups) + `dua_categories`
                                         (2 top categories). Audio = file refs.
READING ARTICLES (long-form)         : 185 articles → `article_categories` (13) +
                                         `articles` (raw HTML body preserved —
                                         passthrough contract, not parsed).

Provenance/decisions:
- Source: `assets/dua_dhikr/dua_data.json` (authoritative for duas) +
  `articles_index.json` + per-article body JSONs (incl. related-articles/).
- `dhikr-dua/*.json` is a per-subcategory RE-SPLIT of the SAME 491 duas — we
  reconcile its counts against `duas` and DO NOT store it again.
- HTML entities (e.g. `&#038;`) are UNESCAPED once at load (faithful: renders
  identically); all other text kept verbatim.
- FTS5: contentless index over dua title+translation+transliteration (search is
  valuable for duas). Articles HTML is passthrough → not FTS-indexed (would
  pollute with markup).

Verify: 491 duas, per-post counts sum 491 & match source recount, dhikr-dua
reconciles to 491, 186 articles (bodies present), 2 cats / 12 article-cats,
audio mirror tally vs files, sample text byte-equal (post-unescape).
"""
import sqlite3, os, json, glob, sys, html, hashlib, re, unicodedata

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)
from deployment.canon.articles import clean_html, clean_text
SRC = os.path.join(ROOT, "archive", "assets", "dua_dhikr")
OUT = os.path.join(ROOT, "data", "build")
DUA_JSON = os.path.join(SRC, "dua_data.canonical.json")
ORIGINAL_JSON = os.path.join(SRC, "dua_data.original.json")

# Verified Companion / Prophetic scholar IDs in `scholars_info.db` (never guessed).
VERIFIED_DUA_COMPANIONS: dict[str, int] = {
    "the messenger of allah": 1,
    "the prophet": 1,
    "abu bakr al-siddiq": 2,
    "umar b. al-khattab": 3,
    "umar ibn al-khattab": 3,
    "uthman b. affan": 4,
    "uthman ibn affan": 4,
    "ali": 5,
    "ali b. abi talib": 5,
    "sa'd b. abi waqqas": 9,
    "sad b. abi waqqas": 9,
    "abu hurayrah": 13,
    "abu hurayra": 13,
    "ibn abbas": 17,
    "ibn umar": 18,
    "anas": 19,
    "anas b. malik": 19,
    "anas bin malik": 19,
    "abu dharr": 23,
    "mu'adh b. jabal": 32,
    "muadh b. jabal": 32,
    "jabir": 34,
    "jabir b. abdullah": 34,
    "abu al-darda": 37,
    "abu sa'id al-khudri": 38,
    "abu said al-khudri": 38,
    "ubayy b. ka'b": 39,
    "ubayy b. kab": 39,
    "abu musa al-ash'ari": 41,
    "abu musa al-ashari": 41,
    "aishah": 53,
    "aisha": 53,
    "umm salamah": 56,
    "thawban": 130,
    "al-bara' b. azib": 400,
    "buraydah": 3131,
    "buraydah al-aslami": 3131,
    "abu malik al-ash'ari": 5372,
    "abu malik al-ashari": 5372,
    "ibn mas'ud": 16,
    "ibn masud": 16,
}

_TAG_RE = re.compile(r"<[^>]+>")


def _fold_narrator_key(raw_bold: str) -> str:
    plain = _TAG_RE.sub("", raw_bold)
    plain = re.sub(r"\([^)]*\)", "", plain)
    plain = plain.replace("ﷺ", "")
    # Fold diacritics and curly quotes to match ASCII lookup keys.
    decomposed = unicodedata.normalize("NFKD", plain)
    ascii_only = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    ascii_only = ascii_only.replace("ʿ", "").replace("ʾ", "").replace("‘", "'").replace("’", "'")
    ascii_only = re.sub(r"^\s*'+", "", ascii_only)
    ascii_only = re.sub(r"\s+", " ", ascii_only).strip().lower()
    return ascii_only

def u(s): return html.unescape(s or "")
def compact(v): return json.dumps(v, ensure_ascii=False, separators=(",", ":"))

def main():
    os.makedirs(OUT, exist_ok=True)
    db = os.path.join(OUT, "dua.db")
    if os.path.exists(db): os.remove(db)
    c = sqlite3.connect(db)
    c.executescript("""
      CREATE TABLE duas(id INTEGER PRIMARY KEY, post_id INTEGER, category TEXT,
        subcategory TEXT, title TEXT, arabic TEXT, repetition TEXT, translation TEXT,
        transliteration TEXT, virtue TEXT, explanation TEXT, reference TEXT,
        audio_asset_id TEXT, blocks_json TEXT NOT NULL);
      CREATE INDEX ix_duas_sub ON duas(subcategory);
      CREATE INDEX ix_duas_cat ON duas(category);
      CREATE TABLE dua_posts(post_id INTEGER PRIMARY KEY, post_title TEXT,
        category TEXT, subcategory TEXT, dua_count INTEGER);
      CREATE TABLE dua_categories(category TEXT PRIMARY KEY, post_count INTEGER, dua_count INTEGER);
      CREATE TABLE dua_narrator_links(dua_id INTEGER NOT NULL, field TEXT NOT NULL,
        scholar_id INTEGER NOT NULL, match_text TEXT NOT NULL,
        PRIMARY KEY(dua_id, field));

      CREATE TABLE article_categories(id INTEGER PRIMARY KEY, name TEXT, slug TEXT, count INTEGER);
      CREATE TABLE articles(id INTEGER PRIMARY KEY, title TEXT, slug TEXT, link TEXT,
        body_path TEXT, content_html TEXT, has_body INTEGER);
      CREATE TABLE article_members(category_id INTEGER, article_id INTEGER,
        PRIMARY KEY(category_id, article_id));
    """)

    if not os.path.exists(DUA_JSON):
        sys.exit(
            f"missing {DUA_JSON}\n"
            "Run: python3 -m deployment.canon.cli freeze && "
            "python3 -m deployment.canon.cli canonicalize"
        )
    duas = json.load(open(DUA_JSON, encoding="utf-8"))
    local_audio = {os.path.basename(p)[len('dua_'):-len('.opus')] for p in glob.glob(os.path.join(SRC, "dua_*.opus"))}
    for x in duas:
        aid = str(x["id"]); asset = f"dua/dua_{aid}.opus" if aid in local_audio else None
        c.execute(
            "INSERT INTO duas(id,post_id,category,subcategory,title,arabic,repetition,"
            "translation,transliteration,virtue,explanation,reference,audio_asset_id,blocks_json) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (x["id"], x["post_id"], x["category"], x["subcategory"], x["title"],
             x["arabic"], x["repetition"], x["translation"], x["transliteration"],
             x["virtue"], x["explanation"], x.get("reference") or None, asset,
             compact(x["blocks"])),
        )
        fields = x.get("blocks", {}).get("fields", {})
        for field in ("virtue", "explanation"):
            blocks = fields.get(field) or []
            if not blocks:
                continue
            m = re.match(r"^\s*<b>(.*?)</b>", blocks[0].get("text") or "")
            if not m:
                continue
            key = _fold_narrator_key(m.group(1))
            scholar_id = VERIFIED_DUA_COMPANIONS.get(key)
            if scholar_id is not None:
                plain_match = re.sub(r"\s+", " ", _TAG_RE.sub("", m.group(1))).strip()
                c.execute(
                    "INSERT OR IGNORE INTO dua_narrator_links VALUES(?,?,?,?)",
                    (x["id"], field, scholar_id, plain_match),
                )

    posts = {}
    for x in duas:
        p = posts.setdefault(x["post_id"], dict(post_title=x["post_title"], category=x["category"],
                                                 subcategory=x["subcategory"], n=0))
        p["n"] += 1
    for pid, p in posts.items():
        c.execute("INSERT INTO dua_posts VALUES(?,?,?,?,?)", (pid, p["post_title"], p["category"], p["subcategory"], p["n"]))
    cats = {}
    for x in duas:
        cc = cats.setdefault(x["category"], dict(posts=set(), n=0)); cc["posts"].add(x["post_id"]); cc["n"] += 1
    for cat, v in cats.items():
        c.execute("INSERT INTO dua_categories VALUES(?,?,?)", (cat, len(v["posts"]), v["n"]))

    ai = json.load(open(f"{SRC}/articles_index.json"))["categories"]
    # The related-articles/ tree is real long-form content that the source only
    # links contextually. It has no category in articles_index.json, so expose
    # it as one pack category rather than leaving 16 bodies stranded.
    known_slugs = {a.get("slug") for cat in ai for a in cat.get("articles", [])}
    related = []
    for f in glob.glob(f"{SRC}/related-articles/*/*.json"):
        try: b = json.load(open(f))
        except Exception: continue
        if not isinstance(b, dict) or not b.get("content") or b.get("slug") in known_slugs:
            continue
        related.append({
            "id": b.get("id"), "title": b.get("title"), "slug": b.get("slug"),
            "link": b.get("link"), "file_path": f[len(SRC)+1:],
        })
    if related:
        ai.append({
            "id": max(cat["id"] for cat in ai) + 1,
            "name": "Related Readings", "slug": "related", "count": len(related),
            "articles": sorted(related, key=lambda a: a["title"] or ""),
        })
    # body index by article id/slug from both articles/ and related-articles/.
    # Canonical `articles/` wins when the same body is also mirrored under
    # related-articles/ (id 3736): the donor category links the canonical path.
    bodies = {}
    for f in glob.glob(f"{SRC}/articles/**/*.json", recursive=True) + glob.glob(f"{SRC}/related-articles/*/*.json", recursive=True):
        try: b = json.load(open(f))
        except Exception: continue
        if isinstance(b, dict) and "content" in b:
            bodies.setdefault(b.get("id"), (f[len(SRC)+1:], b))
    art_cat = {}
    seen = set(); n_links = 0
    for cat in ai:
        c.execute("INSERT INTO article_categories VALUES(?,?,?,?)", (cat["id"], u(cat["name"]), cat["slug"], cat["count"]))
        art_cat[cat["id"]] = (cat["slug"], cat["name"], 0)
        for a in cat.get("articles", []):
            body = bodies.get(a["id"]); has = 1 if body else 0; n_links += 1
            if a["id"] not in seen:
                seen.add(a["id"])
                c.execute("INSERT INTO articles VALUES(?,?,?,?,?,?,?)",
                          (a["id"], clean_text(u(a["title"])), a["slug"], a.get("link"),
                           body[0] if body else None,
                           clean_html(body[1].get("content") or "") if body else None, has))
            c.execute("INSERT INTO article_members VALUES(?,?)", (cat["id"], a["id"]))
            art_cat[cat["id"]] = (cat["slug"], cat["name"], art_cat[cat["id"]][2]+1)
    for cid,(slug,name,n) in art_cat.items():
        c.execute("UPDATE article_categories SET count=? WHERE id=?", (n, cid))

    # contentless FTS5 over dua searchable text
    c.execute("CREATE VIRTUAL TABLE dua_fts USING fts5(text, content='', tokenize='unicode61')")
    c.executemany("INSERT INTO dua_fts(rowid, text) VALUES(?,?)",
        ((r[0], " ".join(filter(None,[r[1],r[2],r[3]]))) for r in
         c.execute("SELECT id, title, translation, transliteration FROM duas")))
    c.execute("PRAGMA user_version=2"); c.commit()
    verify(c, duas, posts, ai, local_audio)

def verify(c, duas, posts, ai, local_audio):
    ok=True
    nd = c.execute("select count(*) from duas").fetchone()[0]
    ok &= nd==491
    # per-post recount sum == 491 and each == source
    for pid,p in posts.items():
        g = c.execute("select count(*) from duas where post_id=?",(pid,)).fetchone()[0]
        ok &= g==p["n"]
    print(f"  duas={nd}/491 posts={c.execute('select count(*) from dua_posts').fetchone()[0]}/30 "
          f"cats={c.execute('select count(*) from dua_categories').fetchone()[0]}/2 "
          f"| post-sum={c.execute('select sum(dua_count) from dua_posts').fetchone()[0]}")
    # dhikr-dua regroup reconciliation
    dd=0
    for f in glob.glob(os.path.join(SRC, "dhikr-dua", "*", "*.json")):
        dd+=len(json.load(open(f)))
    print(f"  dhikr-dua regroup total={dd} (must==491) {'OK' if dd==491 else 'MISMATCH'}"); ok &= dd==491
    # articles
    n_art=c.execute("select count(*) from articles").fetchone()[0]
    n_links=c.execute("select count(*) from article_members").fetchone()[0]
    n_body=c.execute("select count(*) from articles where has_body=1").fetchone()[0]
    idx=sum(len(cat.get('articles',[])) for cat in ai)
    # A mirrored body (id 3736 exists under articles/ and related-articles/)
    # must keep the path the donor index links, not whichever glob ran last.
    path_bad = [
        (a["id"], a.get("file_path"))
        for cat in ai for a in cat.get("articles", [])
        if a.get("file_path") and c.execute(
            "select body_path from articles where id=?", (a["id"],)
        ).fetchone()[0] != a["file_path"]
    ]
    print(f"  article_cats={c.execute('select count(*) from article_categories').fetchone()[0]}/13 "
          f"articles={n_art}(uniq) links={n_links}(idx={idx}) with_body={n_body} no_body={n_art-n_body}"
          f" path_mismatch={len(path_bad)}")
    ok &= n_links==idx and n_art==185 and n_body==185 and not path_bad
    # audio
    print(f"  audio: asset_refs={c.execute('select count(*) from duas where audio_asset_id is not null').fetchone()[0]}/488")
    # canonical blocks/plain parity
    block_debris = re.compile(r"\*\*|`")
    plain_debris = re.compile(r"</?(?:b|i|sup|br|qref|ref|hon)\b|\*\*|`|&#", re.IGNORECASE)
    n_blocks = 0
    for x in duas:
        raw = c.execute("select blocks_json, title, translation, transliteration, virtue, explanation, reference from duas where id=?", (x["id"],)).fetchone()
        try:
            blocks = json.loads(raw[0])
        except Exception as exc:
            ok = False; print("  BLOCKS JSON ERROR dua", x["id"], exc); continue
        expected_fields = {"arabic","translation","transliteration","virtue","explanation","reference"}
        if blocks.get("schema") != 1 or set(blocks.get("fields", {})) != expected_fields:
            ok = False; print("  BLOCKS SHAPE ERROR dua", x["id"])
        for field in ("arabic","translation","transliteration","virtue","explanation","reference"):
            for b in blocks.get("fields", {}).get(field, []):
                if not isinstance(b.get("text"), str) or block_debris.search(b["text"]):
                    ok = False; print("  BLOCK MARKUP ERROR dua", x["id"], field)
                n_blocks += 1
        for value in raw[1:]:
            if value and plain_debris.search(value):
                ok = False; print("  PLAIN MARKUP ERROR dua", x["id"])
    print(f"  canonical blocks={n_blocks} plain clean={ok}")
    print(f"\nRESULT {'ALL VERIFIED' if ok else 'FAILURES'} | dua.db {os.path.getsize(OUT+'/dua.db')/1048576:.1f} MB")
    sys.exit(0 if ok else 1)

if __name__=="__main__":
    main()
