"""Shared text-cleaning and normalization helpers for the ingestion pipeline."""
import re

# Elements that can appear as sheet/section labels -> canonical element name
ELEMENT_ALIASES = {
    "arc": "Arc", "solar": "Solar", "void": "Void",
    "stasis": "Stasis", "strand": "Strand", "prismatic": "Prismatic",
    "kinetic": "Kinetic",
}
CLASS_ALIASES = {
    "hunter": "Hunter", "hunters": "Hunter",
    "titan": "Titan", "titans": "Titan",
    "warlock": "Warlock", "warlocks": "Warlock",
}

# Rows that are structural noise, not data.
NOISE_TOKENS = {
    "", "-", "—", "icon", "notes", "description", "effect", "source", "duration",
    "go back to the top!", "table of contents", "support the data compendium",
    "armor", "perk", "buff", "shot", "shield", "melee",
}


def clean(text):
    """Collapse the newline-heavy cell formatting into readable prose."""
    if text is None:
        return None
    s = str(text)
    # The source crams tokens onto their own lines: "On\nPowered Melee Kill\n:\nGrants"
    s = s.replace("\r", "\n")
    s = re.sub(r"\n+", " ", s)
    s = re.sub(r"\s+([:,.;)!?])", r"\1", s)   # no space before punctuation
    s = re.sub(r"\s{2,}", " ", s)
    return s.strip()


def is_noise(text):
    if text is None:
        return True
    t = clean(text).lower()
    return t in NOISE_TOKENS or len(t) == 0


def looks_like_name(text, max_words=9):
    """Heuristic: a short-ish, non-sentence string is likely an item/perk name."""
    if is_noise(text):
        return False
    t = clean(text)
    if len(t) > 70:
        return False
    if t.count(".") >= 2:        # sentences
        return False
    return len(t.split()) <= max_words


def norm_num(v):
    """Parse a numeric-ish cell to float, else None."""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    m = re.search(r"-?\d+(?:\.\d+)?", str(v))
    return float(m.group()) if m else None


def split_perk_list(text):
    """'Air Trigger, Grave Robber\n,\nClose to Melee' -> ['Air Trigger','Grave Robber','Close to Melee']"""
    if not text:
        return []
    s = clean(text)
    parts = re.split(r"[,/]| and ", s)
    out = []
    for p in parts:
        p = p.strip(" .")
        # strip rank markers like "(Best)" "(Good)" and trailing qualifiers
        p = re.sub(r"\(.*?\)", "", p).strip()
        if p and not is_noise(p) and len(p) < 40:
            out.append(p)
    return out


def detect_element(text):
    if not text:
        return None
    t = str(text).lower()
    for k, v in ELEMENT_ALIASES.items():
        if k in t:
            return v
    return None


def detect_class(text):
    if not text:
        return None
    t = str(text).lower().strip()
    return CLASS_ALIASES.get(t)
