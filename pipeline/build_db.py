"""Orchestrator: build the normalized DB from the source documents.

Usage:  python -m pipeline.build_db [--reset]
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db as DB
from pipeline import parse_compendium, parse_glaive

COMPENDIUM = parse_compendium.COMPENDIUM_PATH_DEFAULT
GLAIVE = parse_glaive.GLAIVE_PATH_DEFAULT


def run(reset=True):
    conn = DB.init_db(reset=reset)
    maps = DB.lookup_maps(conn)

    print("Parsing Destiny_Data_Compendium.xlsx ...")
    sid = DB.register_source(conn, "Destiny_Data_Compendium.xlsx", "xlsx")
    cc = parse_compendium.parse(conn, maps, sid, COMPENDIUM)
    conn.commit()
    for k, v in cc.items():
        print(f"   {k:22} {v}")

    print("Parsing Destiny2_Glaive_Compendium.xlsx ...")
    sid2 = DB.register_source(conn, "Destiny2_Glaive_Compendium.xlsx", "xlsx")
    gc = parse_glaive.parse(conn, maps, sid2, GLAIVE)
    conn.commit()
    for k, v in gc.items():
        print(f"   {k:22} {v}")

    print("\n=== TABLE COUNTS ===")
    for t in ["items", "weapons", "armor", "perks", "perk_assignments",
              "fragments", "aspects", "source_refs"]:
        n = conn.execute(f"SELECT COUNT(*) c FROM {t}").fetchone()["c"]
        print(f"   {t:20} {n}")
    conn.close()


if __name__ == "__main__":
    run(reset="--no-reset" not in sys.argv)
