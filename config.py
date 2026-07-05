"""Central configuration. Reads from environment / .env (never hard-code secrets)."""
import os

HERE = os.path.dirname(os.path.abspath(__file__))


def _load_dotenv():
    path = os.path.join(HERE, ".env")
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


_load_dotenv()

BUNGIE_API_KEY = os.environ.get("BUNGIE_API_KEY", "")
BUNGIE_ROOT = "https://www.bungie.net"
BUNGIE_PLATFORM = f"{BUNGIE_ROOT}/Platform"
CURRENT_SEASON = int(os.environ.get("D2_CURRENT_SEASON", "27"))  # update each season
DB_PATH = os.path.join(HERE, "data", "destiny2.db")

# Source documents. Portable default: a `sources/` folder inside the repo.
# Override any of these via .env (see .env.example) if your files live elsewhere.
SOURCES_DIR = os.environ.get("D2_SOURCES_DIR", os.path.join(HERE, "sources"))


def _src(env_key, filename):
    """Env override -> sources/ dir -> (legacy) the author's Downloads folder."""
    if os.environ.get(env_key):
        return os.environ[env_key]
    in_repo = os.path.join(SOURCES_DIR, filename)
    if os.path.exists(in_repo):
        return in_repo
    return os.path.join(os.path.expanduser("~"), "Downloads", filename)


COMPENDIUM_PATH = _src("D2_COMPENDIUM_PATH", "Destiny_Data_Compendium.xlsx")
GLAIVE_PATH = _src("D2_GLAIVE_PATH", "Destiny2_Glaive_Compendium.xlsx")
PDF_PATH = _src("D2_PDF_PATH", "Destiny 2_ Endgame Analysis(1).pdf")
