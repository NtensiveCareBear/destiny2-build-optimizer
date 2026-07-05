"""One entry point for the whole toolchain.

  python cli.py build            # parse the 3 documents -> normalized DB
  python cli.py enrich [pages]   # derive tags, seed viability from PDF, install rules
  python cli.py bungie [--all]   # sync Bungie manifest (needs BUNGIE_API_KEY); --all = insert missing
  python cli.py all              # build + enrich  (full local pipeline)
  python cli.py serve [port]     # run the REST API
  python cli.py stats            # print table counts
"""
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import db as DB


def cmd_build():
    from pipeline.build_db import run
    run(reset=True)


def cmd_enrich(pages=None):
    from pipeline.enrich import run
    run(pdf_pages=pages)


def cmd_bungie(insert_missing=False):
    from bungie.sync import run
    print(run(insert_missing=insert_missing))


def cmd_stats():
    conn = DB.connect()
    for t in ["items", "weapons", "armor", "perks", "perk_assignments", "fragments",
              "aspects", "subclasses", "synergy_tags", "item_tags", "item_synergies",
              "viability_scores", "build_rules", "source_refs"]:
        try:
            n = conn.execute(f"SELECT COUNT(*) c FROM {t}").fetchone()["c"]
            print(f"  {t:20} {n}")
        except Exception as e:
            print(f"  {t:20} ERR {e}")


def cmd_serve(port=8000):
    import uvicorn
    uvicorn.run("api.main:app", host="127.0.0.1", port=int(port), reload=False)


def main(argv):
    if not argv:
        print(__doc__); return
    cmd = argv[0]
    if cmd == "build":
        cmd_build()
    elif cmd == "enrich":
        cmd_enrich(int(argv[1]) if len(argv) > 1 else None)
    elif cmd == "bungie":
        cmd_bungie("--all" in argv)
    elif cmd == "all":
        cmd_build(); cmd_enrich()
    elif cmd == "serve":
        cmd_serve(argv[1] if len(argv) > 1 else 8000)
    elif cmd == "stats":
        cmd_stats()
    else:
        print(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
