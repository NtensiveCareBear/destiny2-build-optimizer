"""Miner for 'Destiny 2: Endgame Analysis.pdf'.

The PDF is prose meta-analysis, not tables. We use it two ways:
  1. Meta-relevance signal: how often (and near what role keywords) each catalog
     item is discussed -> feeds baseline viability scoring.
  2. Citations: store the supporting page text as provenance.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config

PDF_PATH_DEFAULT = config.PDF_PATH

ROLE_KEYWORDS = {
    "Boss-DPS": ["boss dps", "boss damage", "damage phase", "burst dps", "dps rotation"],
    "DPS": ["dps", "sustained damage", "total damage"],
    "Add-clear": ["add clear", "add-clear", "ad clear", "clear adds", "majors"],
    "Survivability": ["survivab", "tanky", "damage resist", "stay alive", "self-heal", "healing"],
    "Support": ["support", "buff", "debuff", "team", "ally", "allies"],
    "Ability-spam": ["ability spam", "ability uptime", "ability regen", "grenade spam"],
    "PvP": ["pvp", "crucible", "trials"],
}
META_WORDS = ["meta", "best-in-slot", "best in slot", "s-tier", "top tier", "must-have",
              "go-to", "premier", "strongest"]


def extract_pages(path=PDF_PATH_DEFAULT, max_pages=None):
    import pdfplumber
    pages = []
    with pdfplumber.open(path) as pdf:
        for i, page in enumerate(pdf.pages):
            if max_pages and i >= max_pages:
                break
            pages.append((i + 1, page.extract_text() or ""))
    return pages


def analyze(conn, path=PDF_PATH_DEFAULT, max_pages=None):
    """For each catalog item, compute mention count, meta-word co-occurrence, and
    per-role affinity, based on the pages where its name appears."""
    items = conn.execute("SELECT item_id, name FROM items").fetchall()
    # Build a lowercase name -> item_id map (skip very short names to avoid false hits)
    name_map = {r["name"].lower(): r["item_id"] for r in items if len(r["name"]) >= 5}

    stats = {iid: {"mentions": 0, "meta": 0, "roles": {}} for iid in name_map.values()}
    pages = extract_pages(path, max_pages)
    for pageno, text in pages:
        low = text.lower()
        for name, iid in name_map.items():
            if name in low:
                cnt = low.count(name)
                s = stats[iid]
                s["mentions"] += cnt
                if any(w in low for w in META_WORDS):
                    s["meta"] += 1
                for role, kws in ROLE_KEYWORDS.items():
                    if any(k in low for k in kws):
                        s["roles"][role] = s["roles"].get(role, 0) + 1
    return stats, len(pages)


if __name__ == "__main__":
    import db as DB
    conn = DB.connect()
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 30  # default: quick 30-page sample
    stats, npages = analyze(conn, max_pages=n)
    ranked = sorted(stats.items(), key=lambda kv: kv[1]["mentions"], reverse=True)[:15]
    print(f"Scanned {npages} pages. Top mentioned items:")
    for iid, s in ranked:
        name = conn.execute("SELECT name FROM items WHERE item_id=?", (iid,)).fetchone()["name"]
        print(f"  {name:34} mentions={s['mentions']:3} meta={s['meta']} roles={s['roles']}")
