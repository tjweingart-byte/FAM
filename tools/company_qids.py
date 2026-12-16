"""Draft `data/company_qids.csv`: which Wikidata item each company in the
picker is (COMPANY_LOGOS.md step 2).

Company names are everyday words ("Apple", "Target", "Shell"), so which
item a company is gets decided once, by a person, and committed. This tool
only drafts that table. Production reads the committed id and never
searches.

For each company in both fixed trees it asks Wikidata for the item of its
English Wikipedia article (`Special:ItemByTitle`, the title written below
when the name alone is not the article), then reads that item: its label,
description, whether it is an organisation, and its logo file (P154). An
article that is missing or points somewhere unlikely leaves the row
`check`, with the id blank. A person reads every row before it is trusted.

Requests are paced (one a second by default), carry a User-Agent with a
contact, and stop for a minute on a 429.

    python tools/company_qids.py            # writes data/company_qids.csv
    python tools/company_qids.py --only Apple,Target
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

OUT = ROOT / "data" / "company_qids.csv"
UA = "FAM-logo-tool/1.0 (https://familiarize.net)"
COLUMNS = ("key", "label", "heading", "name", "qid", "wikidata_label",
           "description", "logo_file", "status", "note")

#: The picker's label (as `subject_icons.norm` keys it) -> the company's
#: real name, where the tree's casing mangled it.
NAMES = {
    "at t": "AT&T", "ibm": "IBM", "openai": "OpenAI", "x twitter": "X (Twitter)",
    "t mobile": "T-Mobile", "3m": "3M", "adm": "ADM", "d wave": "D-Wave",
    "hbo max": "HBO Max", "amd": "AMD", "tsmc": "TSMC", "bhp": "BHP",
    "dhl": "DHL", "jpmorgan chase": "JPMorgan Chase", "asml": "ASML",
    "deepseek": "DeepSeek", "google deepmind": "Google DeepMind",
    "crowdstrike": "CrowdStrike", "ionq": "IonQ", "tiktok": "TikTok",
    "youtube": "YouTube", "playstation": "PlayStation", "blackrock": "BlackRock",
    "bae systems": "BAE Systems", "mcdonalds": "McDonald's",
    "freeport mcmoran": "Freeport-McMoRan", "ge aerospace": "GE Aerospace",
    "johnson johnson": "Johnson & Johnson", "mp materials": "MP Materials",
    "msc": "MSC", "rtx": "RTX", "spacex": "SpaceX", "fedex": "FedEx",
    "ups": "UPS", "wpp": "WPP", "yum brands": "Yum! Brands", "bp": "BP",
    "byd": "BYD", "exxonmobil": "ExxonMobil", "nuscale": "NuScale",
    "orsted": "Ørsted", "pg e": "PG&E", "pony ai": "Pony.ai", "weride": "WeRide",
    "commonspirit health": "CommonSpirit Health", "cvs pharmacy": "CVS Pharmacy",
    "goodrx": "GoodRx", "hca healthcare": "HCA Healthcare",
    "hims hers": "Hims & Hers", "unitedhealthcare": "UnitedHealthcare",
    "cern": "CERN", "cnsa": "CNSA", "esa": "ESA", "isro": "ISRO", "jaxa": "JAXA",
    "nasa": "NASA", "the new york times": "The New York Times",
    "warner bros discovery": "Warner Bros. Discovery", "disney plus": "Disney+",
}

#: The English Wikipedia article, where it is not the name itself.
ARTICLES = {
    "anthropic": "Anthropic", "mistral ai": "Mistral AI", "amazon": "Amazon (company)",
    "apple": "Apple Inc.", "google": "Google", "meta": "Meta Platforms",
    "microsoft": "Microsoft", "nvidia": "Nvidia", "tesla": "Tesla, Inc.",
    "cloudflare": "Cloudflare", "fortinet": "Fortinet", "zscaler": "Zscaler",
    "d wave": "D-Wave Systems", "quantinuum": "Quantinuum", "rigetti": "Rigetti Computing",
    "amd": "AMD", "broadcom": "Broadcom", "intel": "Intel", "tsmc": "TSMC",
    "discord": "Discord", "reddit": "Reddit", "snapchat": "Snapchat",
    "x twitter": "Twitter", "at t": "AT&T", "charter spectrum": "Charter Communications",
    "starlink": "Starlink", "t mobile": "T-Mobile US", "verizon": "Verizon",
    "bank of america": "Bank of America", "citigroup": "Citigroup",
    "goldman sachs": "Goldman Sachs", "wells fargo": "Wells Fargo",
    "charles schwab": "Charles Schwab Corporation",
    "fidelity investments": "Fidelity Investments", "state street": "State Street Corporation",
    "vanguard": "The Vanguard Group", "disney plus": "Disney+", "epic games": "Epic Games",
    "hbo max": "HBO Max", "netflix": "Netflix", "nintendo": "Nintendo",
    "prime video": "Amazon Prime Video", "roblox": "Roblox", "xbox": "Xbox",
    "3m": "3M", "adm": "Archer Daniels Midland", "airbus": "Airbus",
    "allstate": "Allstate", "american airlines": "American Airlines",
    "anduril": "Anduril Industries", "axiom space": "Axiom Space",
    "bhp": "BHP", "blue origin": "Blue Origin", "boeing": "Boeing", "bunge": "Bunge Global",
    "cargill": "Cargill", "caterpillar": "Caterpillar Inc.", "chipotle": "Chipotle Mexican Grill",
    "comcast": "Comcast", "costco": "Costco", "delta air lines": "Delta Air Lines",
    "dentsu": "Dentsu", "dhl": "DHL", "disney": "The Walt Disney Company",
    "eli lilly": "Eli Lilly and Company", "firefly aerospace": "Firefly Aerospace",
    "ford": "Ford Motor Company", "geico": "GEICO", "general dynamics": "General Dynamics",
    "general motors": "General Motors", "glencore": "Glencore", "havas": "Havas",
    "home depot": "The Home Depot", "honeywell": "Honeywell",
    "hyundai": "Hyundai Motor Company", "john deere": "John Deere",
    "liberty mutual": "Liberty Mutual", "lockheed martin": "Lockheed Martin",
    "maersk": "Maersk", "merck": "Merck & Co.", "msc": "Mediterranean Shipping Company",
    "northrop grumman": "Northrop Grumman", "novo nordisk": "Novo Nordisk",
    "omnicom": "Omnicom Group", "paramount skydance": "Paramount Skydance",
    "pfizer": "Pfizer", "progressive insurance": "Progressive Corporation",
    "publicis": "Publicis", "restaurant brands international": "Restaurant Brands International",
    "rio tinto": "Rio Tinto (corporation)", "rocket lab": "Rocket Lab", "rtx": "RTX Corporation",
    "shein": "Shein", "siemens": "Siemens", "starbucks": "Starbucks",
    "state farm": "State Farm", "target": "Target Corporation",
    "toyota": "Toyota", "tyson foods": "Tyson Foods", "united airlines": "United Airlines",
    "ups": "United Parcel Service", "volkswagen": "Volkswagen", "walmart": "Walmart",
    "wpp": "WPP plc", "yum brands": "Yum! Brands", "baidu apollo go": "Apollo Go",
    "bp": "BP", "byd": "BYD Auto", "cameco": "Cameco", "chevron": "Chevron Corporation",
    "constellation energy": "Constellation Energy", "dominion energy": "Dominion Energy",
    "duke energy": "Duke Energy", "enphase": "Enphase Energy", "first solar": "First Solar",
    "geely": "Geely", "lucid": "Lucid Group", "nextera energy": "NextEra Energy",
    "nuscale": "NuScale Power", "oklo": "Oklo Inc.", "pg e": "Pacific Gas and Electric Company",
    "pony ai": "Pony.ai", "rivian": "Rivian", "saudi aramco": "Saudi Aramco",
    "shell": "Shell plc", "southern company": "Southern Company", "sunrun": "Sunrun",
    "vestas": "Vestas", "waymo": "Waymo", "weride": "WeRide",
    "westinghouse": "Westinghouse Electric Company", "xiaomi": "Xiaomi", "zoox": "Zoox (company)",
    "abbott": "Abbott Laboratories", "advocate health": "Advocate Health",
    "aetna": "Aetna", "ascension": "Ascension (healthcare system)",
    "boston scientific": "Boston Scientific", "centene": "Centene Corporation",
    "cigna": "Cigna", "cvs pharmacy": "CVS Pharmacy", "elevance health": "Elevance Health",
    "express scripts": "Express Scripts", "headspace": "Headspace (company)",
    "hims hers": "Hims & Hers Health", "intuitive surgical": "Intuitive Surgical",
    "kaiser permanente": "Kaiser Permanente", "medtronic": "Medtronic",
    "optum rx": "Optum", "oura": "Oura Health", "stryker": "Stryker Corporation",
    "teladoc": "Teladoc Health", "walgreens": "Walgreens", "whoop": "Whoop (company)",
    "equinox": "Equinox Group", "garmin": "Garmin", "peloton": "Peloton Interactive",
    "planet fitness": "Planet Fitness", "strava": "Strava",
    "broad institute": "Broad Institute", "fermilab": "Fermilab",
    "lawrence livermore national laboratory": "Lawrence Livermore National Laboratory",
    "max planck society": "Max Planck Society",
    "cnsa": "China National Space Administration", "esa": "European Space Agency",
    "isro": "Indian Space Research Organisation", "jaxa": "JAXA", "nasa": "NASA",
    "ionq": "IonQ", "mcdonalds": "McDonald's", "freeport mcmoran": "Freeport-McMoRan",
    "ge aerospace": "GE Aerospace", "johnson johnson": "Johnson & Johnson",
    "mp materials": "MP Materials", "spacex": "SpaceX", "fedex": "FedEx",
    "exxonmobil": "ExxonMobil", "orsted": "Ørsted (company)",
    "commonspirit health": "CommonSpirit Health", "goodrx": "GoodRx",
    "hca healthcare": "HCA Healthcare", "unitedhealthcare": "UnitedHealthcare",
    "cern": "CERN", "the new york times": "The New York Times Company",
    "warner bros discovery": "Warner Bros. Discovery", "jpmorgan chase": "JPMorgan Chase",
    "bae systems": "BAE Systems", "crowdstrike": "CrowdStrike",
    "palo alto networks": "Palo Alto Networks", "deepseek": "DeepSeek",
    "google deepmind": "Google DeepMind", "openai": "OpenAI", "ibm": "IBM",
    "asml": "ASML Holding", "tiktok": "TikTok", "youtube": "YouTube",
    "playstation": "PlayStation", "blackrock": "BlackRock",
}

#: Entries under a company heading that are topics, not companies: no logo.
NOT_COMPANIES = {
    "tech antitrust", "tech earnings", "chip export controls", "chip manufacturing",
    "semiconductor manufacturing", "data breaches", "hacking", "ransomware",
    "esports", "game consoles", "indie games", "defense contractors", "factory jobs",
}


def companies() -> list:
    """(key, label, heading) for every company entry the icon audit lists."""
    import subject_icons

    out, seen = [], set()
    with open(ROOT / "docs" / "icon-audit-after.csv", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if row["type"] != "company":
                continue
            key = subject_icons.norm(row["label"])
            if key in seen:
                continue
            seen.add(key)
            out.append((key, row["label"], row["parent"]))
    return out


def _get(url: str, pause: float, follow: bool = True):
    """(status, body or redirect target). Waits a minute on a 429, once."""
    for attempt in range(2):
        time.sleep(pause)
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        opener = urllib.request.build_opener() if follow else urllib.request.build_opener(_NoRedirect)
        try:
            with opener.open(req, timeout=20) as reply:
                return reply.status, reply.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            if exc.code in (301, 302, 303) and not follow:
                return exc.code, exc.headers.get("Location", "")
            if exc.code == 429 and attempt == 0:
                print("  429: waiting a minute", file=sys.stderr)
                time.sleep(60)
                continue
            return exc.code, ""
    return 429, ""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # noqa: D401 - stop at the 302
        return None


def item_for(article: str, pause: float) -> str:
    url = ("https://www.wikidata.org/wiki/Special:ItemByTitle/enwiki/"
           + urllib.parse.quote(article.replace(" ", "_")))
    status, where = _get(url, pause, follow=False)
    if status in (301, 302, 303) and "/wiki/Q" in where:
        return where.rsplit("/", 1)[-1]
    return ""


def read_item(qid: str, pause: float) -> dict:
    status, body = _get(f"https://www.wikidata.org/wiki/Special:EntityData/{qid}.json", pause)
    if status != 200:
        return {}
    entity = (json.loads(body).get("entities") or {}).get(qid) or {}
    # A redirected id answers under its new id.
    if not entity:
        entity = next(iter((json.loads(body).get("entities") or {}).values()), {})
    return entity


def logo_file(entity: dict) -> str:
    """P154's file, read exactly as production reads it."""
    import company_logos

    return company_logos.logo_file(entity)


def _write(rows: list, out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLUMNS)
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, "") for c in COLUMNS})


def draft(only: set, pause: float, out: Path, fresh: bool = False) -> list:
    """Every row, written after each one so a stopped run resumes: a key
    already in `out` is kept as it is (`--fresh` asks again)."""
    done = {}
    if out.exists() and not fresh:
        with open(out, encoding="utf-8") as fh:
            # A `check` row is asked again: it may have been a 429.
            done = {r["key"]: r for r in csv.DictReader(fh) if r["status"] != "check"}
    rows = []
    for key, label, heading in companies():
        if (only and key not in only) or (key in done and not only):
            if key in done:
                rows.append(done[key])
            continue
        _row(rows, key, label, heading, pause)
        _write(rows + [r for k, r in done.items()
                       if k not in {x["key"] for x in rows}], out)
    return rows


def _row(rows: list, key: str, label: str, heading: str, pause: float) -> None:
    name = NAMES.get(key, label)
    base = {"key": key, "label": label, "heading": heading, "name": name}
    if key in NOT_COMPANIES:
        rows.append({**base, "status": "none", "note": "a topic, not a company"})
        return
    article = ARTICLES.get(key, name)
    qid = item_for(article, pause)
    if not qid:
        rows.append({**base, "status": "check",
                     "note": f"no Wikidata item for the article {article!r}"})
        print(f"{label}: no item for {article!r}")
        return
    entity = read_item(qid, pause)
    if not entity:
        rows.append({**base, "qid": "", "status": "check",
                     "note": f"the item {qid} could not be read; ask again"})
        return
    en_label = ((entity.get("labels") or {}).get("en") or {}).get("value", "")
    desc = ((entity.get("descriptions") or {}).get("en") or {}).get("value", "")
    found = logo_file(entity)
    rows.append({**base, "qid": entity.get("id") or qid, "wikidata_label": en_label,
                 "description": desc, "logo_file": found,
                 "status": "proposed" if found else "no-logo",
                 "note": f"from the article {article!r}"
                 + ("" if found else "; Wikidata names no logo (P154)")})
    print(f"{label}: {qid} {en_label!r} {found or '-'}", flush=True)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--only", default="", help="comma-separated labels")
    ap.add_argument("--pause", type=float, default=1.0)
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--fresh", action="store_true", help="ask again for every row")
    args = ap.parse_args(argv)
    import subject_icons

    only = {subject_icons.norm(x) for x in args.only.split(",") if x.strip()}
    out = Path(args.out)
    rows = draft(only, args.pause, out, fresh=args.fresh)
    print(f"wrote {len(rows)} rows to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
