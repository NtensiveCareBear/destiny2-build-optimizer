"""Minimal local REST API for the Destiny 2 Build Optimizer.

Run:  uvicorn api.main:app --reload   (from the project root)
Docs: http://127.0.0.1:8000/docs

Exposes: reference data, filtered/colour-coded item lookup, hierarchy-aware
valid-option endpoints (enforces element/class gating for the UI), and build
scoring.
"""
import os
import sys
from typing import Optional, List

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import db as DB
import config
from scoring.engine import score_build, item_viability, band_meta

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel

app = FastAPI(title="Destiny 2 Build Optimizer", version="0.1.0")

WEB_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web")


@app.get("/", include_in_schema=False)
def home():
    return FileResponse(os.path.join(WEB_DIR, "index.html"))


def db():
    return DB.connect()


def rows(cur):
    return [dict(r) for r in cur.fetchall()]


# ---- reference data ----------------------------------------------------
@app.get("/health")
def health():
    c = db()
    n = c.execute("SELECT COUNT(*) n FROM items").fetchone()["n"]
    ver = c.execute("SELECT version FROM sources WHERE kind='bungie_api' ORDER BY source_id DESC LIMIT 1").fetchone()
    return {"status": "ok", "items": n, "season": config.CURRENT_SEASON,
            "manifest_version": ver["version"] if ver else None}


@app.get("/classes")
def classes():
    return rows(db().execute("SELECT * FROM classes"))


@app.get("/elements")
def elements():
    return rows(db().execute("SELECT * FROM elements"))


@app.get("/roles")
def roles():
    return rows(db().execute("SELECT * FROM roles"))


@app.get("/activities")
def activities():
    return rows(db().execute("SELECT * FROM activities"))


@app.get("/subclasses")
def subclasses(class_id: Optional[int] = None):
    q = ("SELECT s.*, c.name class_name, e.name element_name FROM subclasses s "
         "JOIN classes c ON c.class_id=s.class_id JOIN elements e ON e.element_id=s.element_id")
    args = ()
    if class_id:
        q += " WHERE s.class_id=?"; args = (class_id,)
    return rows(db().execute(q, args))


# ---- items with filtering + colour ------------------------------------
@app.get("/items")
def items(type: Optional[str] = None, class_id: Optional[int] = None,
          element_id: Optional[int] = None, exotic: Optional[bool] = None,
          subtype: Optional[str] = None, q: Optional[str] = None,
          role_id: Optional[int] = None, activity_id: Optional[int] = None,
          limit: int = 100):
    c = db()
    sql = ["SELECT i.item_id,i.name,it.name type,i.subtype,i.class_id,i.element_id,"
           "i.is_exotic,i.icon_url,i.is_current FROM items i JOIN item_types it ON it.type_id=i.type_id WHERE 1=1"]
    args = []
    if type:
        sql.append("AND it.name=?"); args.append(type)
    if class_id is not None:
        sql.append("AND (i.class_id=? OR i.class_id IS NULL)"); args.append(class_id)
    if element_id is not None:
        sql.append("AND i.element_id=?"); args.append(element_id)
    if exotic is not None:
        sql.append("AND i.is_exotic=?"); args.append(1 if exotic else 0)
    if subtype:
        sql.append("AND i.subtype LIKE ?"); args.append(f"%{subtype}%")
    if q:
        sql.append("AND i.name LIKE ?"); args.append(f"%{q}%")
    sql.append("ORDER BY i.is_exotic DESC, i.name LIMIT ?"); args.append(limit)
    out = []
    for r in c.execute(" ".join(sql), args):
        v = item_viability(c, r["item_id"], activity_id, role_id)
        d = dict(r)
        d["viability"] = v["score"]
        d.update(band_meta(v["score"]))
        out.append(d)
    return out


@app.get("/items/{item_id}")
def item_detail(item_id: int):
    c = db()
    r = c.execute("SELECT i.*, it.name type FROM items i JOIN item_types it ON it.type_id=i.type_id"
                  " WHERE i.item_id=?", (item_id,)).fetchone()
    if not r:
        raise HTTPException(404, "item not found")
    d = dict(r)
    d["weapon"] = c.execute("SELECT * FROM weapons WHERE item_id=?", (item_id,)).fetchone()
    d["armor"] = c.execute("SELECT * FROM armor WHERE item_id=?", (item_id,)).fetchone()
    d["weapon"] = dict(d["weapon"]) if d["weapon"] else None
    d["armor"] = dict(d["armor"]) if d["armor"] else None
    d["tags"] = [x["name"] for x in c.execute(
        "SELECT st.name FROM item_tags t JOIN synergy_tags st ON st.tag_id=t.tag_id WHERE t.item_id=?",
        (item_id,))]
    d["sources"] = rows(c.execute(
        "SELECT s.name source, r.locator, r.quote, r.confidence FROM source_refs r "
        "JOIN sources s ON s.source_id=r.source_id WHERE r.target_table='items' AND r.target_id=?",
        (item_id,)))
    d["viability"] = rows(c.execute(
        "SELECT activity_id,role_id,season,score,tier,rationale FROM viability_scores WHERE item_id=?",
        (item_id,)))
    return d


# ---- hierarchy-aware valid options (enforces §4 gating) ----------------
@app.get("/subclasses/{subclass_id}/options")
def valid_options(subclass_id: int):
    """Only the fragments/aspects legal for this subclass — the UI calls this to
    filter selectors so e.g. Solar fragments never appear under a Void subclass."""
    c = db()
    sub = c.execute("SELECT class_id, element_id FROM subclasses WHERE subclass_id=?",
                    (subclass_id,)).fetchone()
    if not sub:
        raise HTTPException(404, "subclass not found")
    frags = rows(c.execute(
        "SELECT fragment_id,name,description FROM fragments WHERE element_id=? ORDER BY name",
        (sub["element_id"],)))
    aspects = rows(c.execute(
        "SELECT aspect_id,name,description FROM aspects WHERE element_id=? AND (class_id=? OR class_id IS NULL)"
        " ORDER BY name", (sub["element_id"], sub["class_id"])))
    exotic_armor = rows(c.execute(
        "SELECT item_id,name,description FROM items WHERE type_id=(SELECT type_id FROM item_types WHERE name='armor')"
        " AND is_exotic=1 AND class_id=? ORDER BY name", (sub["class_id"],)))
    return {"fragments": frags, "aspects": aspects, "exotic_armor": exotic_armor}


# ---- build scoring -----------------------------------------------------
class Component(BaseModel):
    kind: str          # item | fragment | aspect
    id: int
    slot: Optional[str] = None


class BuildSpec(BaseModel):
    subclass_id: int
    activity_id: Optional[int] = None
    role_id: Optional[int] = None
    season: Optional[int] = None
    components: List[Component] = []


@app.post("/score")
def score(spec: BuildSpec):
    c = db()
    payload = spec.model_dump()
    payload["components"] = [comp for comp in payload["components"]]
    return score_build(c, payload)


@app.get("/search")
def search(q: str = Query(..., min_length=2), limit: int = 25):
    c = db()
    try:
        r = c.execute(
            "SELECT i.item_id,i.name,it.name type,i.subtype FROM items_fts f "
            "JOIN items i ON i.item_id=f.rowid JOIN item_types it ON it.type_id=i.type_id "
            "WHERE items_fts MATCH ? LIMIT ?", (q, limit))
        return rows(r)
    except Exception:
        return rows(c.execute(
            "SELECT i.item_id,i.name,it.name type,i.subtype FROM items i "
            "JOIN item_types it ON it.type_id=i.type_id WHERE i.name LIKE ? LIMIT ?",
            (f"%{q}%", limit)))
