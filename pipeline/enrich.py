"""Post-ingestion enrichment: derive synergy tags, seed viability, install rules.

Run after build_db:  python -m pipeline.enrich
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import db as DB
import config
from db import now_iso


# ---- 1. derive item -> synergy_tag links by scanning descriptions -----
def derive_item_tags(conn):
    tags = conn.execute("SELECT tag_id, name FROM synergy_tags").fetchall()
    items = conn.execute("SELECT item_id, description FROM items WHERE description IS NOT NULL").fetchall()
    n = 0
    for it in items:
        desc = it["description"].lower()
        for t in tags:
            tname = t["name"].lower()
            # word-ish boundary match to avoid partials
            if re.search(r"\b" + re.escape(tname) + r"\b", desc):
                cur = conn.execute(
                    "INSERT OR IGNORE INTO item_tags(item_id,tag_id,relation) VALUES(?,?,?)",
                    (it["item_id"], t["tag_id"], "produces"))
                n += cur.rowcount
    conn.commit()
    return n


# ---- 2. seed baseline viability from the endgame-analysis PDF ----------
def seed_viability(conn, pdf_pages=None):
    """Baseline 0-100 score per item from: exotic status + PDF meta-mentions.
    Stored as a general score (activity/role NULL) plus per-role scores."""
    from pipeline.parse_pdf import analyze
    maps = DB.lookup_maps(conn)
    season = config.CURRENT_SEASON
    stats, npages = analyze(conn, max_pages=pdf_pages)

    # normalize mention counts to 0..1 across items
    max_mentions = max((s["mentions"] for s in stats.values()), default=1) or 1

    exotic_ids = {r["item_id"] for r in conn.execute("SELECT item_id FROM items WHERE is_exotic=1")}
    seeded = 0
    for iid, s in stats.items():
        base = 45.0
        if iid in exotic_ids:
            base += 8
        base += 30.0 * (s["mentions"] / max_mentions)     # discussion volume
        base += min(s["meta"], 4) * 3                       # meta-word co-occurrence
        score = int(max(0, min(100, round(base))))
        rationale = f"exotic={iid in exotic_ids}; pdf_mentions={s['mentions']}; meta_hits={s['meta']}"
        _upsert_score(conn, iid, None, None, season, score, rationale)
        seeded += 1
        # per-role scores (coarse, page-level co-occurrence)
        for role, hits in s["roles"].items():
            rid = maps["role"].get(role.lower())
            if not rid:
                continue
            rscore = int(max(0, min(100, round(score + min(hits, 5) * 2))))
            _upsert_score(conn, iid, None, rid, season, rscore, f"role={role} pdf_hits={hits}")
    conn.commit()
    return seeded, npages


def _upsert_score(conn, item_id, activity_id, role_id, season, score, rationale):
    from scoring.engine import color_band
    tier = color_band(score)
    conn.execute(
        "INSERT INTO viability_scores(item_id,activity_id,role_id,season,score,tier,rationale,updated_at)"
        " VALUES(?,?,?,?,?,?,?,?)"
        " ON CONFLICT(item_id,IFNULL(activity_id,0),IFNULL(role_id,0),IFNULL(season,0))"
        " DO UPDATE SET score=excluded.score,tier=excluded.tier,rationale=excluded.rationale,"
        " updated_at=excluded.updated_at",
        (item_id, activity_id, role_id, season, score, tier, rationale, now_iso()))


# ---- 3. install hard build rules (element / class gating) --------------
def seed_build_rules(conn):
    rules = [
        ("element_lock",
         '{"entity":"fragment","must_match":"subclass.element"}',
         "Fragment element must match the selected subclass element."),
        ("element_lock",
         '{"entity":"aspect","must_match":"subclass.element_and_class"}',
         "Aspect must match the subclass element and class."),
        ("class_lock",
         '{"entity":"exotic_armor","must_match":"build.class"}',
         "Exotic armor must match the Guardian class."),
        ("slot_limit",
         '{"entity":"aspect","max":2}',
         "A subclass may equip at most 2 Aspects."),
        ("slot_limit",
         '{"entity":"exotic_armor","max":1}',
         "Only one Exotic armor piece may be equipped."),
        ("slot_limit",
         '{"entity":"exotic_weapon","max":1}',
         "Only one Exotic weapon may be equipped."),
    ]
    for rt, scope, msg in rules:
        conn.execute(
            "INSERT INTO build_rules(rule_type,scope_json,message,severity) VALUES(?,?,?,?)",
            (rt, scope, msg, "error"))
    conn.commit()
    return len(rules)


def run(pdf_pages=None):
    conn = DB.connect()
    conn.execute("DELETE FROM build_rules")   # idempotent reseed
    tags = derive_item_tags(conn)
    rules = seed_build_rules(conn)
    seeded, npages = seed_viability(conn, pdf_pages)
    print(f"item_tags derived : {tags}")
    print(f"build_rules       : {rules}")
    print(f"viability seeded  : {seeded} items from {npages} PDF pages")
    conn.close()


if __name__ == "__main__":
    pages = int(sys.argv[1]) if len(sys.argv) > 1 else None  # None = all 185 pages
    run(pdf_pages=pages)
