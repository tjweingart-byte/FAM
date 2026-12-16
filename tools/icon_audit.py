"""The category icon audit (docs/icon-audit.md): every selectable subject, the
drawing it resolves to today, why, where it is drawn, what is wrong with it,
and the drawing proposed for it.

    python tools/icon_audit.py            # write docs/icon-audit.md and .csv
    python tools/icon_audit.py --sheet    # also render the contact sheets (needs Playwright)
    python tools/icon_audit.py --after --sheet   # the state after the fix, beside it

Read-only: it builds the trees in a temporary database and changes nothing
the app reads. Three sources, each audited as the app resolves it:

- **prod**: the reviewed tree production serves after stage 3 (§827,
  `category_migration.run`) and the 12-09 additions (§834,
  `category_additions.run`), shaped and dressed exactly as `/api/follow/tree`
  dresses it (followable teams, logos, `subject_icons`).
- **seed**: the tree a fresh deployment (staging, the preview) serves -
  only the nodes the prod tree does not also hold.
- **catalogue**: `topics.INTEREST_CATALOGUE`, the 73 named interests behind
  "Popular on FAM", the follow catalogue, DailyFAM mixes and profile pills.
  The door (onboarding) does not read their `icon`: it resolves the label
  with its own word list (`WORD_ICONS` / `DoorModel.wordIcons`), so both
  are recorded.

Proposals live in `PROPOSE` below, by hand; the rest is computed.
"""
from __future__ import annotations

import csv
import json
import os
import pathlib
import re
import sys
import tempfile
from collections import Counter, defaultdict

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DOCS = ROOT / "docs"
OUT_MD = DOCS / "icon-audit.md"
OUT_CSV = DOCS / "icon-audit.csv"
SHEETS = DOCS / "icon-audit"

# --------------------------------------------------------------------------
# The drawings the clients hold today (`CAT_ICONS`), read from the page.

INDEX = ROOT / "static" / "index.html"


def cat_icons() -> dict:
    """`{name: svg inner}` from static/index.html's CAT_ICONS."""
    text = INDEX.read_text()
    start = text.index("var CAT_ICONS = {")
    end = text.index("\n  };", start)
    body = text[start:end]
    out = {}
    for m in re.finditer(r"^\s{4}\"?([a-z0-9-]+)\"?:\s*'((?:[^'\\]|\\.)*)'", body, re.M):
        out[m.group(1)] = m.group(2)
    return out


# --------------------------------------------------------------------------
# The door's own word list (static/index.html `WORD_ICONS`, Door.swift
# `wordIcons`): what onboarding draws for a label the tree does not hold.

def door_word_icons() -> list:
    text = INDEX.read_text()
    start = text.index("var WORD_ICONS = [")
    end = text.index("]];", start) + 2
    src = text[start + len("var WORD_ICONS = "):end]
    rules = []
    for m in re.finditer(r"\[/((?:[^/\\]|\\.)*)/,\s*\"([a-z0-9]+)\"\]", src):
        pat = m.group(1)
        rules.append((re.compile(pat), m.group(2)))
    return rules


DOOR_WORLD_ICONS = {"sports": "trophy", "world": "globe", "tech": "chip", "money": "chart",
                    "culture": "palette", "business": "briefcase", "health": "pulse",
                    "science": "atom", "local": "pin"}


def door_icon(label: str, world: str, tree_icons: dict, rules: list) -> tuple:
    """(glyph, how) as the door's `iconFor` resolves a label."""
    named = tree_icons.get(label.lower())
    if named:
        return named, "tree"
    low = label.lower()
    for pat, glyph in rules:
        if pat.search(low):
            return glyph, "door word list"
    return DOOR_WORLD_ICONS.get(world, "news"), "fallback"


# --------------------------------------------------------------------------
# The trees.

def _dress(tree: dict) -> dict:
    import episode_logos
    import followable_teams
    import subject_icons
    import team_logos
    import topics
    return subject_icons.dress_follow_tree(team_logos.dress_follow_tree(
        episode_logos.dress_follow_tree(followable_teams.dress_follow_tree(tree))),
        catalogue=[i.label for i in topics.INTEREST_CATALOGUE])


def build_trees() -> dict:
    import categories
    import category_additions as CA
    import category_migration as CM
    import topics as T

    was = T._CATEGORIES
    out = {}
    try:
        with tempfile.TemporaryDirectory() as d:
            seed = categories.CategoryStore(str(pathlib.Path(d) / "seed.db"))
            categories.apply_seed(seed)
            T._CATEGORIES = seed
            T.reset_topic_tags()
            out["seed"] = json.loads(json.dumps(_dress(T.follow_tree())))

            prod = categories.CategoryStore(str(pathlib.Path(d) / "prod.db"))
            categories.apply_seed(prod)
            CM.run(prod)
            CA.run(prod, CA.load(os.path.join(CM.BUNDLE, "additions-2026-12-09.csv")))
            T._CATEGORIES = prod
            T.reset_topic_tags()
            out["prod"] = json.loads(json.dumps(_dress(T.follow_tree())))
            out["prod_ids"] = {lbl: T.follow_node(lbl) for lbl in _labels(out["prod"])}
            T._CATEGORIES = seed
            T.reset_topic_tags()
            out["seed_ids"] = {lbl: T.follow_node(lbl) for lbl in _labels(out["seed"])}
    finally:
        T._CATEGORIES = was
        T.reset_topic_tags()
    return out


def _labels(tree: dict):
    for w in tree["worlds"]:
        for s in w["subtopics"]:
            yield s["label"]
            for m in s.get("more") or ():
                yield m["label"]


# --------------------------------------------------------------------------
# Kinds, from the handoff's own `kind` column where it has one.

def handoff_kinds() -> dict:
    import subject_icons
    data = ROOT / "docs" / "fam-categories-handoff" / "data"
    kinds = {}
    with open(data / "categories-tree.csv", newline="") as f:
        for row in csv.DictReader(f):
            kinds[subject_icons.norm(row["display_name"])] = row["kind"]
            kinds.setdefault(subject_icons.norm(row["node"]), row["kind"])
    return kinds


#: Parents whose children (in the additions and the reviewed tree) are
#: companies, organisations or people rather than subjects.
ENTITY_PARENTS = {
    "big tech", "ai companies", "cybersecurity", "quantum computing", "semiconductors",
    "social media", "telecom internet", "banking fintech", "investing", "stock market",
    "advertising marketing", "agriculture food supply", "airlines aviation", "autos",
    "defense industry", "energy", "food restaurant industry", "insurance", "manufacturing",
    "media journalism", "mining critical minerals", "pharma biotech", "retail e commerce",
    "shipping supply chains", "space industry", "self driving cars", "oil gas",
    "electric vehicles", "nuclear energy", "renewable energy", "power grid utilities",
    "medical devices", "hospitals health systems", "health insurers", "pharmacies pbms",
    "digital health", "fitness exercise", "research labs", "space agencies", "tv streaming",
    "video games", "celebrities", "comedy", "music", "pop k pop", "hip hop", "country",
    "rock metal", "latin", "international organizations", "major missions",
}
PEOPLE_PARENTS = {"celebrities", "comedy", "pop k pop", "hip hop", "country", "rock metal", "latin"}
PLACE_PARENTS = {"americas", "asia", "europe", "africa", "middle east", "local news", "california"}
LEAGUE_HOMES = {"nfl", "nba", "mlb", "nhl", "wnba", "college basketball", "college football",
                "mls", "premier league", "la liga", "bundesliga", "serie a", "ligue 1",
                "champions league", "formula 1", "indycar", "nascar", "european leagues",
                "womens college basketball", "euroleague", "indian premier league", "ufc"}


def kind_of(label: str, world: str, parent: str, under: str, entry: dict, kinds: dict) -> str:
    import subject_icons
    n, p = subject_icons.norm(label), subject_icons.norm(under or parent)
    if entry.get("league"):
        return "league"
    if world == "sports":
        if p in LEAGUE_HOMES or entry.get("conference") or kinds.get(n) == "team":
            return "team"
        if n in LEAGUE_HOMES or n in {"pga tour", "mma ufc", "world cup international"}:
            return "league"
    if kinds.get(n) in ("company",):
        return "company"
    if p in PEOPLE_PARENTS:
        return "person"
    if p in ENTITY_PARENTS and world != "sports" and n not in NOT_ENTITIES:
        return "company"
    if n in NAMED_ENTITIES:
        return "named entity"
    if p in PLACE_PARENTS or kinds.get(n) == "place" or n in {"gaza", "israel", "lebanon", "jerusalem", "tel aviv"}:
        return "place"
    return "category" if not parent else "subcategory"


#: Named things that are not subjects - indices, missions, conferences,
#: tournaments: like a team, they share their parent's drawing until a mark
#: exists for them (listed under "needs your decision").
NAMED_ENTITIES = {
    "dow jones", "nasdaq", "russell 2000", "s p 500", "artemis", "international space station",
    "james webb space telescope", "mars exploration", "roman space telescope", "acc", "big 12",
    "big east", "big ten", "sec", "australian open", "french open", "rugby league", "rugby union",
}

#: Children of an entity parent that are subjects, not companies.
NOT_ENTITIES = {
    "ai companies", "ai data centers", "ai models chatbots", "computers", "smart home",
    "smartphones", "wearables vr", "cloud computing", "programming developer tools",
    "electric vehicles", "self driving cars", "oil gas", "nuclear energy", "renewable energy",
    "power grid utilities", "classical jazz", "country", "hip hop", "latin", "pop k pop",
    "rock metal", "astronomy", "missions launches", "space agencies", "major missions",
    "dow jones", "nasdaq", "russell 2000", "s p 500", "vix", "nato", "european union", "g7",
    "imf", "united nations", "artemis", "international space station",
    "james webb space telescope", "mars exploration", "roman space telescope",
}

# --------------------------------------------------------------------------
# Team / league / company logos. Approval is production data (a person
# approves each file in /admin -> Team logos); what the code can say is
# whether a pipeline exists for the entry at all.

TEAM_LOGO_LEAGUES = {"nfl", "nba", "mlb", "nhl", "wnba", "college basketball", "college football",
                     "womens college basketball", "premier league", "la liga", "bundesliga",
                     "champions league"}


def logo_pipeline(kind: str, label: str, under: str, parent: str) -> str:
    import subject_icons
    import team_logos
    if kind == "league":
        return "league mark (if approved)" if team_logos.league_of(label) else "none"
    if kind == "team":
        home = subject_icons.norm(under or parent)
        return "team badge (if approved)" if home in TEAM_LOGO_LEAGUES else "none"
    if kind in ("company", "person"):
        return "none"
    return ""


# --------------------------------------------------------------------------
# Proposals, by hand. Keyed by `subject_icons.norm(label)`; a key prefixed
# "cat:" is a catalogue interest (by id). Each value: (glyph, reason, flags).
# A glyph in UPPER-lucide form "+lucide-name" is a Lucide icon the app does
# not vendor yet (same library, same 24 grid and stroke; it has to be added
# to CAT_ICONS and regenerated into SubjectIcons.swift).
#
# Flags hand-judged here: MISMATCH, PARTIAL, ILLEGIBLE. Everything else is
# computed.

PROPOSE: dict = {
    # ---- the catalogue (Popular on FAM, catalogue, mixes, profile pills)
    "cat:technology": ("chip", "The door drew the `news` card for it (no tree node, no word-list match): use the catalogue's own `chip`.", "MISMATCH"),
    "cat:business": ("briefcase", "The door drew Stocks' chart (word list: \\bfinance\\b). The catalogue already says briefcase; leaves the chart to Stocks & Economy.", "MISMATCH"),
    "cat:health": ("pulse", "The door drew a stethoscope (word list: health). The catalogue's `pulse` is a heart with a pulse line: covers health and fitness.", "PARTIAL"),
    "cat:stocks": ("chart", "Keep: framed rising line reads as markets.", ""),
    "cat:ai": ("sparkles", "Keep the look Brady approved: the door draws Lucide `sparkles`; the catalogue still names FAM's older `sparkle`. One name.", ""),
    "cat:food-drink": ("chef", "Keep.", ""),
    "cat:golf": ("golf", "Keep.", ""),
    "cat:nfl": ("football", "League: logo first (approved mark); the sport's ball under it, not the catalogue's generic `shield`.", ""),
    "cat:sports": ("trophy", "Was a tennis ball: one sport standing for all of them. Trophy is the Sports tab's own drawing.", "MISMATCH"),
    "cat:olympics": ("rings", "Was a tennis ball. FAM already has the rings.", "MISMATCH"),
    "cat:iran": ("mideast", "Was the `news` card. The Middle East lens the News tab uses for Iran.", "MISMATCH"),
    "cat:crime": ("siren", "Was the `news` card. The tree's Crime & Justice glyph.", "MISMATCH"),
    "cat:news": ("news", "Keep: a newspaper is the literal object for News (it is no longer anybody's fallback once the chain is fixed).", ""),
    "cat:personal-fin": ("wallet", "Was `doc` (a sheet of paper). The tree's Personal Finance glyph.", "MISMATCH"),
    "cat:real-estate": ("home", "Was `thumb` (a thumbs-up). A house.", "MISMATCH"),
    "cat:robotics": ("robot", "Shared Technology's chip. The tree's Robotics glyph.", ""),
    "cat:politics": ("landmark", "Shared the ballot box with Elections. A capitol building for politics, the ballot box for elections.", ""),
    "cat:elections": ("vote", "Lucide's ballot box with a tick (the tree's Elections glyph), not FAM's older `ballot`.", ""),
    "cat:crypto": ("bitcoin", "Was a generic coin, which reads as money. Bitcoin's B is the literal mark of crypto (the tree's glyph).", ""),
    "cat:travel": ("luggage", "Was a plane, which the tree gives Airlines. The tree's Travel glyph.", ""),
    "cat:education": ("school", "Shared the cap with Career. The tree's Education glyph.", ""),
    "cat:career": ("+briefcase-business", "Shared the cap with Education. A briefcase with a strap, the library's career/job icon; distinct from Business's plain briefcase. LOW CONFIDENCE: the two briefcases sit close at 18 px.", ""),
    "cat:startups": ("rocket", "Shared the briefcase with Business. The tree's Startups glyph.", ""),
    "cat:boxing": ("boxing", "Shared `glove` with MMA. FAM's boxing glove (the tree's Combat Sports glyph).", ""),
    "cat:mma": ("+hand-fist", "Shared `glove` with Boxing. A clenched fist. LOW CONFIDENCE.", ""),
    "cat:motorsport": ("+flag-triangle-right", "Shared the car with Cars and Formula 1. A pennant flag. LOW CONFIDENCE: Lucide has no chequered flag.", ""),
    "cat:formula1": ("car", "League: its F1 mark first (approved); the car under it.", ""),
    "cat:cars": ("+car-front", "Keeps a car, but the front-on one, so it differs from the motorsport/F1 car.", ""),
    "cat:motorcycles": ("+motorbike", "Shared the bicycle with Cycling. Lucide has a motorbike.", ""),
    "cat:cycling": ("bike", "Keep.", ""),
    "cat:esports": ("+joystick", "Shared the gamepad with Gaming. A joystick.", ""),
    "cat:gaming": ("gamepad", "Keep.", ""),
    "cat:music": ("note", "Keep.", ""),
    "cat:country-music": ("guitar", "Was the shared note. Acoustic guitar (the tree's Country glyph).", ""),
    "cat:rock": ("+guitar-electric", "Was the shared note. Electric guitar.", ""),
    "cat:hiphop": ("mic", "Was the shared note. The tree's Hip Hop glyph.", ""),
    "cat:pop": ("+mic-vocal", "Was the shared note. A singer's mic. LOW CONFIDENCE: close to Hip Hop's mic.", ""),
    "cat:kpop": ("+music-2", "Was the shared note. LOW CONFIDENCE: no glyph says K-pop; needs your call.", ""),
    "cat:jpop": ("+music-4", "Was the shared note. LOW CONFIDENCE: no glyph says J-pop; needs your call.", ""),
    "cat:jazz": ("+piano", "Was the shared note. A piano.", ""),
    "cat:electronic": ("+disc-3", "Was the shared note. A record (DJ).", ""),
    "cat:concerts": ("+ticket", "Was the shared note. A ticket.", ""),
    "cat:dance": ("disco", "Keep.", ""),
    "cat:podcasts": ("+podcast", "Was `mic`, now Hip Hop's. Lucide's podcast mark.", ""),
    "cat:art": ("palette", "Keep.", ""),
    "cat:digital-art": ("+brush", "Shared the palette with Art. A brush. LOW CONFIDENCE.", ""),
    "cat:design": ("design", "Keep.", ""),
    "cat:biotech": ("dna", "Shared the atom with Science. The tree's Biotechnology glyph.", ""),
    "cat:mental-health": ("brain", "Shared `pulse` with Health & Fitness. The tree's Mental Health glyph.", ""),
    "cat:family": ("family", "Was FAM's `people`; the tree's Family glyph.", ""),
    "cat:home-garden": ("flower", "Was a house, which Real Estate now uses. The tree's Home & Garden glyph.", ""),
    "cat:nature": ("tree", "Keep.", ""),
    "cat:software": ("code", "Was a laptop. Code brackets: the tree's Software glyph, and Technology keeps the chip.", ""),
    "cat:movies-tv": ("film", "Keep.", ""),
    "cat:space": ("orbit", "Was the rocket, which Startups also wears. The tree's Space glyph.", ""),
    "cat:shopping": ("bag", "Keep.", ""),
    "cat:photography": ("camera", "Keep.", ""),
    "cat:memes": ("meme", "Keep.", ""),
    "cat:snow-sports": ("snow", "Keep.", ""),
    "cat:hockey": ("hockey", "Keep.", ""),
    "cat:tennis": ("tennis", "Keep.", ""),
    "cat:soccer": ("ball", "Keep.", ""),
    "cat:baseball": ("baseball", "Keep.", ""),
    "cat:basketball": ("basketball", "Keep.", ""),
    "cat:rugby": ("rugby", "Keep.", ""),
    "cat:cricket": ("cricket", "Keep.", ""),
    "cat:science": ("atom", "Keep.", ""),
    "cat:anime": ("anime", "Keep.", ""),
    "cat:beauty": ("beauty", "Keep.", ""),
    "cat:pets": ("paw", "Keep.", ""),
    "cat:celebs": ("star", "Keep.", ""),
    "cat:dating": ("hearts", "Keep.", ""),
    "cat:fashion": ("shirt", "Keep.", ""),

    # ---- the trees: tech
    "big tech": ("+monitor-smartphone", "`apps` (four squares) reads as a placeholder - it is the 'grid' in the screenshot. A screen and a phone: the devices Big Tech makes.", "MISMATCH"),
    "ai data centers": ("+server", "`apps` again. A server rack is the literal object.", "MISMATCH"),
    "data centers": ("+server", "`apps` again. A server rack is the literal object.", "MISMATCH"),
    "ai companies": ("+building-2", "Shared sparkles with its parent and with Language Models / Machine Learning. An office block: companies.", ""),
    "language models": ("+bot-message-square", "Shared sparkles with AI, Machine Learning, Image Generation.", ""),
    "machine learning": ("+brain-circuit", "Shared sparkles with three siblings.", ""),
    "image generation": ("+image", "Shared sparkles with three siblings. A picture.", ""),
    "tech earnings": ("chart", "Keep.", ""),
    "wearables vr": ("goggles", "Keep; covers the more distinctive half. PARTIAL but acceptable.", "PARTIAL"),
    "wearables": ("+watch", "Shared goggles with Virtual Reality. A watch.", ""),
    "chip export controls": ("+ship-cargo", "Shared the chip with Semiconductors and two siblings. A cargo ship: export.", ""),
    "chip manufacturing": ("factory", "Shared the chip with three siblings. A factory.", ""),
    "semiconductor manufacturing": ("factory", "Same subject as Chip Manufacturing (seed tree holds both - noticed).", ""),
    "content moderation": ("+shield-check", "Shared the chat bubble with Social Platforms and Creator Economy.", ""),
    "creator economy": ("+video", "Shared the chat bubble with two siblings. A video camera.", ""),
    "open source": ("+git-branch", "Shared code brackets with Programming.", ""),
    "data breaches": ("+shield-alert", "Inherited Cybersecurity's lock; siblings Hacking and Ransomware too.", ""),
    "hacking": ("+bug", "Inherited the lock.", ""),
    "ransomware": ("+file-lock", "Inherited the lock.", ""),
    "broadband": ("+wifi", "Shared the signal bars with Telecom and Mobile Networks.", ""),
    "drones": ("+drone", "Shared the robot with Robotics. Lucide has a drone.", ""),
    "surveillance technology": ("+cctv", "Shared the eye with Data Privacy. A CCTV camera.", ""),
    "gene editing": ("+scissors", "Shared DNA with Biotechnology. Scissors: CRISPR's cut. LOW CONFIDENCE.", ""),
    "reusable rockets": ("rocket", "Keep; its parent Space Technology is proposed a satellite instead.", ""),
    "space technology": ("satellite", "Shared the rocket with Reusable Rockets.", ""),
    "digital currency": ("+coins", "Shared Bitcoin's B with Crypto.", ""),

    # ---- money
    "bank failures": ("alert", "Shared the card with Banking and two siblings.", ""),
    "credit cards": ("card", "Keep: the literal card.", ""),
    "digital banking": ("phone", "Shared the card with Banking.", ""),
    "earnings season": ("+calendar", "Shared the chart with Markets, IPOs, Volatility.", ""),
    "ipos": ("+bell", "Shared the chart. The opening bell.", ""),
    "market volatility": ("+activity", "Shared the chart. A jagged line.", ""),
    "stock market": ("+candlestick-chart", "Shared the chart with Markets. Candlesticks: what Brady suggested for Stocks.", ""),
    "economic growth": ("trend", "Keep.", ""),
    "recession": ("+trending-down", "Shared the rising line with Economy and Economic Growth: a recession draws a rising line. Falling line.", "MISMATCH"),
    "jobs report": ("+clipboard-list", "Shared the briefcase with Unemployment.", ""),
    "unemployment": ("briefcase", "Keep.", ""),
    "house prices": ("+house-plus", "Shared the house with Housing Market and two siblings. LOW CONFIDENCE.", ""),
    "mortgage rates": ("percent", "Shared the house. A rate is a percent.", ""),
    "rental market": ("+key", "Shared the house. A key.", ""),
    "budgeting": ("+calculator", "Shared the wallet with Personal Finance and Retirement.", ""),
    "retirement saving": ("+piggy-bank", "Shared the wallet.", ""),
    "retirement social security": ("+piggy-bank", "Shared the wallet with its parent Personal Finance.", ""),
    "credit scores": ("+gauge", "Shared the card with Household Debt.", ""),
    "household debt": ("receipt", "Shared the card with Credit Scores.", ""),
    "gold price": ("gem", "Keep.", ""),
    "commodity prices": ("+package", "Shared the gem with Gold Price.", ""),
    "commodities": ("+package", "Shared the gem with Gold (seed). A crate of goods.", ""),
    "federal reserve": ("landmark", "Keep.", ""),
    "billionaires": ("crown", "Shared the gem with Gold Price / Commodities in the seed tree. A crown: the richest. LOW CONFIDENCE.", ""),
    "dow jones": ("chart", "An index: kept the chart under Stock Market (labelled list).", ""),
    "nasdaq": ("chart", "As Dow Jones.", ""),
    "russell 2000": ("chart", "As Dow Jones.", ""),
    "s p 500": ("chart", "As Dow Jones.", ""),
    "vix": ("+activity", "The volatility index: the jagged line.", ""),
    "bonds credit": ("receipt", "Keep.", ""),
    "bond market": ("receipt", "Keep.", ""),

    # ---- business
    "corporate news": ("building", "Keep.", ""),
    "layoffs restructuring": ("+user-minus", "Shared the briefcase with Work & Labor (both on the Business tab).", ""),
    "corporate layoffs": ("+user-minus", "Shared the briefcase with Labour Market.", ""),
    "work labor": ("briefcase", "Keep.", ""),
    "media journalism": ("+newspaper", "Was `news`, the client's fallback glyph - it is the 'card' in the screenshot. Lucide's newspaper.", "MISMATCH"),
    "news media": ("+newspaper", "Was `news`, the fallback card.", "MISMATCH"),
    "journalism": ("+pen-line", "Was the fallback card; shared with News Media.", "MISMATCH"),
    "local newspapers": ("+newspaper", "Was the fallback card.", "MISMATCH"),
    "industries": ("factory", "Keep.", ""),
    "manufacturing": ("+cog", "Shared the factory with its parent Industries, on one screen. A gear.", ""),
    "factory jobs": ("factory", "Keep.", ""),
    "marketing": ("+presentation", "Shared the megaphone with Advertising.", ""),
    "farming": ("+tractor", "Shared the wheat with Agriculture and Farm Subsidies.", ""),
    "farm subsidies": ("+coins", "Shared the wheat.", ""),
    "aviation safety": ("+shield-check", "Shared the plane with Airlines and Flights.", ""),
    "office space": ("+building-2", "Shared the building with Commercial Real Estate.", ""),
    "shareholder activism": ("megaphone", "Shared the people with Corporate Governance.", ""),
    "defense contractors": ("+crosshair", "Shared the shield with Defense Industry.", ""),
    "fast food": ("+hamburger", "Shared the knife and fork with Food Industry and Restaurant Chains.", ""),
    "restaurant chains": ("+store", "Shared the knife and fork.", ""),
    "drug pricing": ("tag", "Shared the pill with Pharma.", ""),
    "ecommerce": ("+shopping-cart", "Shared the bag with Retail.", ""),
    "founder stories": ("+lightbulb", "Shared the rocket with Startups and Venture Capital.", ""),
    "venture capital": ("+hand-coins", "Shared the rocket.", ""),
    "startups venture capital": ("rocket", "Keep.", ""),
    "philanthropy": ("+hand-heart", "Shared `care` with Nonprofits and Charity.", ""),
    "charity fundraising": ("gift", "Shared `care`.", ""),
    "hotels": ("+bed", "Shared the suitcase with Tourism.", ""),
    "hotels cruises": ("+bed", "Shared the suitcase with Travel and Theme Parks.", ""),
    "theme parks": ("+ferris-wheel", "Shared the suitcase.", ""),
    "budget travel": ("tag", "Shared the suitcase.", ""),
    "travel destinations": ("+map", "Shared the suitcase.", ""),
    "mining critical minerals": ("pickaxe", "Keep.", ""),

    # ---- news & world
    "top stories": ("+newspaper", "Was `news`, the fallback card.", "MISMATCH"),
    "news politics": ("landmark", "Keep.", ""),
    "us politics": ("flag", "Keep.", ""),
    "trump the white house": ("+house", "Shared the flag with US Politics, its parent. LOW CONFIDENCE.", ""),
    "white house": ("+house", "Shared the flag.", ""),
    "congress": ("landmark", "Keep.", ""),
    "state politics": ("+map", "Shared the capitol with Congress and Parliament.", ""),
    "parliament": ("users", "Shared the capitol with Congress.", ""),
    "government shutdown": ("+lock-keyhole", "Shared the capitol. A padlock: shut. LOW CONFIDENCE.", ""),
    "polling": ("+chart-bar", "Shared the ballot box with Elections. A bar chart.", ""),
    "presidential election": ("vote", "Keep.", ""),
    "national elections": ("vote", "Shares the ballot box with Presidential Election (seed tree). Allowlist candidate.", ""),
    "asylum seekers": ("hand", "Shared the passport with Immigration and two siblings.", ""),
    "border security": ("+fence", "Shared the passport.", ""),
    "deportations": ("plane", "Shared the passport.", ""),
    "refugees": ("+tent", "Shared the passport. LOW CONFIDENCE.", ""),
    "sanctions": ("+ban", "Shared the ship with Trade Policy and Tariffs.", ""),
    "tariffs": ("percent", "Shared the ship.", ""),
    "trade tariffs": ("ship", "Keep.", ""),
    "climate agreements": ("handshake", "Shared the thermometer with Climate Policy.", ""),
    "foreign policy": ("globe", "Shared the handshake with Diplomacy.", ""),
    "foreign aid": ("+hand-coins", "Shared `care` with Global Poverty and Humanitarian Aid.", ""),
    "global poverty": ("+hand-helping", "Shared `care` with Foreign Aid and Humanitarian Aid.", ""),
    "humanitarian aid": ("care", "Keep.", ""),
    "civil rights": ("scales", "Shared the hand with Human Rights and two siblings.", ""),
    "lgbtq rights": ("+rainbow", "Shared the hand.", ""),
    "womens rights": ("venus", "Shared the hand.", ""),
    "defense spending": ("+coins", "Shared the medal with Military.", ""),
    "policing": ("+badge", "Shared the siren with Crime and Justice and Prisons.", ""),
    
    "organized crime": ("+skull", "Shared the fingerprint with Fraud. LOW CONFIDENCE.", ""),
    "fraud organized crime": ("fingerprint", "Keep.", ""),
    "true crime": ("+search", "Shared the fingerprint with Fraud under Crime & Justice. LOW CONFIDENCE.", ""),
    "local schools": ("school", "Shared the pencil with School Board under Local News.", ""),
    "school board": ("users", "Shared the pencil with three siblings.", ""),
    "school safety": ("+shield-check", "Shared the pencil.", ""),
    "standardized testing": ("+clipboard-check", "Shared the pencil.", ""),
    "teachers": ("pencil", "Keep.", ""),
    "k 12 schools": ("pencil", "Keep.", ""),
    "education policy": ("gavel", "Shared the school with Education.", ""),
    "ukraine war": ("swords", "Keep: a war.", ""),
    "ukraine": ("swords", "Keep.", ""),
    "middle east": ("mideast", "Keep.", ""),
    "israel gaza": ("mideast", "Region lens: inherited; labelled list. Allowlist (places).", ""),
    "united nations": ("globe", "Keep.", ""),
    "european union": ("europe", "Shared the globe with UN, G7, IMF.", ""),
    "g7": ("users", "Shared the globe.", ""),
    "imf": ("landmark", "Shared the globe.", ""),
    "nato": ("shield", "Keep.", ""),

    # ---- culture
    "art design": ("+pen-tool", "Shared the palette with Arts & Culture (its parent) and Museums.", ""),
    "museums exhibitions": ("+image", "Shared the palette with Arts & Culture and Art & Design.", ""),
    "museums": ("+image", "Shared the palette.", ""),
    "architecture": ("building", "Shared the palette.", ""),
    "graphic design": ("design", "Shared the palette.", ""),
    "street art": ("+spray-can", "Shared the palette.", ""),
    "comics": ("anime", "Shared the book with Books and four siblings.", ""),
    "novels": ("book", "Keep.", ""),
    "poetry": ("feather", "Shared the book.", ""),
    "publishing": ("+printer", "Shared the book.", ""),
    "childrens books": ("baby", "Shared the book.", ""),
    "celebrity comeback": ("+trending-up", "Shared the star with two siblings.", ""),
    "celebrity scandals": ("alert", "Shared the star.", ""),
    "childcare": ("baby", "Shared the family with Parenting and Screen Time.", ""),
    "screen time": ("phone", "Shared the family.", ""),
    "animation": ("+clapperboard", "Shared the film with nine siblings.", ""),
    "box office": ("+ticket", "Shared the film.", ""),
    "documentaries": ("camera", "Shared the film.", ""),
    "film festivals": ("+award", "Shared the film.", ""),
    "film franchises": ("+layers", "Shared the film. LOW CONFIDENCE.", ""),
    "hollywood": ("star", "Shared the film.", ""),
    "horror films": ("ghost", "Shared the film.", ""),
    "independent film": ("+video", "Shared the film.", ""),
    "superhero films": ("shield", "Shared the film. LOW CONFIDENCE.", ""),
    "craft beer": ("+beer", "Shared the cup with Coffee and Wine.", ""),
    "wine": ("+wine", "Shared the cup.", ""),
    "food scene": ("flame", "Shared the chef with Cooking. LOW CONFIDENCE.", ""),
    "local restaurants": ("pin", "Shared the knife and fork with Restaurants.", ""),
    "baking": ("+croissant", "Shared the chef with Cooking and Recipes.", ""),
    "recipes": ("+book-open", "Shared the chef.", ""),
    "cooking recipes": ("+book-open", "Shared the chef with Food & Drink, its parent, on one list.", ""),
    "gardening": ("sprout", "Shared the flower with Home & Garden.", ""),
    "dating weddings": ("+gem", "Shared the hearts with Relationships (a ring).", ""),
    "self driving cars": ("+navigation", "Shared the car with Autos. LOW CONFIDENCE.", ""),
    "autonomous vehicles": ("+navigation", "Shared the car with Autos. LOW CONFIDENCE.", ""),
    "electric vehicles": ("+battery-charging", "Shared the plug with Power Grid.", ""),
    "healthcare policy": ("landmark", "Shared the hospital with Health Industry, on the Health tab.", ""),
    "policing prisons": ("+badge", "Shared the siren with Crime & Justice.", ""),
    "trials sentencing": ("scales", "Shared the gavel with Supreme Court.", ""),
    "weather storms": ("+cloud-lightning", "Shared the storm with Weather & Disasters.", ""),
    "homelessness": ("care", "Shared the house with Urban Housing.", ""),
    "inflation": ("tag", "Shared the percent with Interest Rates. Prices.", ""),
    "fantasy novels": ("wand", "Inherited the book.", ""),
    "literary fiction": ("+book-open-text", "Inherited the book.", ""),
    "science fiction": ("rocket", "Inherited the book.", ""),
    "skincare": ("drop", "Inherited the beauty glyph.", ""),
    "restaurants": ("+store", "Shared the knife and fork with Fine Dining.", ""),
    "fine dining": ("+concierge-bell", "Shared the knife and fork with Restaurants.", ""),
    "food culture": ("utensils", "Keep.", ""),
    "food drink": ("chef", "One name, one drawing: the catalogue's Food & Drink is the chef Brady kept, so the tree's matches.", ""),
    "restaurants dining": ("utensils", "Keep.", ""),
    "american history": ("flag", "Shared the scroll with History.", ""),
    "african history": ("africa", "Shared the scroll with eleven siblings.", ""),
    "asian history": ("asia", "Shared the scroll.", ""),
    "european history": ("europe", "Shared the scroll.", ""),
    "latin american history": ("americas", "Shared the scroll.", ""),
    "medieval history": ("castle", "Shared the scroll.", ""),
    "renaissance early modern": ("palette", "Shared the scroll. LOW CONFIDENCE.", ""),
    "exploration explorers": ("+compass", "Shared the scroll.", ""),
    "history of science technology": ("atom", "Shared the scroll.", ""),
    "civil rights movement": ("hand", "Shared the scroll.", ""),
    "founding revolution": ("+scroll-text", "Shared the plain scroll with History. LOW CONFIDENCE.", ""),
    "presidents": ("landmark", "Shared the scroll.", ""),
    "civil war": ("swords", "Keep.", ""),
    "cold war": ("radiation", "Shared the swords with three siblings.", ""),
    "vietnam war": ("+helicopter", "Shared the swords. LOW CONFIDENCE.", ""),
    "world war i": ("+bomb", "Shared the swords. LOW CONFIDENCE.", ""),
    "world war ii": ("plane", "Shared the swords. LOW CONFIDENCE.", ""),
    "world war": ("swords", "Keep.", ""),
    "board games": ("dice", "Shared the gamepad with Video Games.", ""),
    "chess": ("+crown", "Shared the puzzle with three siblings. LOW CONFIDENCE (Lucide has no chess piece).", ""),
    "collecting": ("gem", "Shared the puzzle.", ""),
    "crossword puzzles": ("puzzle", "Keep.", ""),
    "interior design": ("+sofa", "Shared the palette with Art.", ""),
    "conspiracy theories": ("eye", "Shared the hash with three siblings.", ""),
    "influencers": ("+user-star", "Shared the hash.", ""),
    "memes": ("meme", "Shared the hash.", ""),
    "short video": ("+video", "Shared the hash.", ""),
    "linguistics": ("chat", "Keep the chat bubble; Languages takes the languages glyph.", ""),
    "languages": ("+languages", "Was the chat bubble. Lucide's languages glyph (A and 文) is the literal sign.", ""),
    "folklore": ("book", "Shared the castle with Mythology.", ""),
    "classical music": ("+piano", "Shared the note with Music Industry and five siblings.", ""),
    "jazz music": ("+music-3", "Shared the note. LOW CONFIDENCE (no saxophone).", ""),
    "classical jazz": ("+piano", "Shared the note with Music.", ""),
    
    "k pop": ("+music-2", "Shared the note. LOW CONFIDENCE (no K-pop glyph).", ""),
    "live touring": ("+ticket", "Shared the note.", ""),
    "music streaming": ("headphones", "Shared the note.", ""),
    "pop music": ("+mic-vocal", "Shared the note.", ""),
    "rock music": ("+guitar-electric", "Shared the note.", ""),
    "rock metal": ("+guitar-electric", "Shared the guitar with Country.", ""),
    "pop k pop": ("+mic-vocal", "Shared the mic with Hip Hop.", ""),
    "latin": ("+drum", "Shared the note with Music. LOW CONFIDENCE.", ""),
    "music": ("note", "Keep.", ""),
    "camping": ("tent", "Keep.", ""),
    "fishing": ("+fishing-rod", "Shared the tent with three siblings.", ""),
    "hiking": ("mountain", "Shared the tent.", ""),
    "rock climbing": ("+mountain-snow", "Shared the tent. LOW CONFIDENCE.", ""),
    "circus": ("+tent-tree", "Shared the masks with four siblings. LOW CONFIDENCE.", ""),
    "dance": ("disco", "Shared the masks.", ""),
    "opera": ("+mic-vocal", "Shared the masks.", ""),
    "ballet": ("+footprints", "Inherited Dance. LOW CONFIDENCE.", ""),
    "theatre": ("mask", "Keep.", ""),
    "broadway": ("+theater", "Inherited Theatre's masks.", ""),
    "theater dance": ("mask", "Keep (PARTIAL; masks read as both stage arts).", ""),
    "pet care": ("+bone", "Shared the paw with Pets.", ""),
    "ethics": ("scales", "Shared the bulb with Philosophy.", ""),
    "dating apps": ("phone", "Shared the hearts with three siblings.", ""),
    "friendship": ("users", "Shared the hearts.", ""),
    "marriage": ("+gem", "Shared the hearts (a ring).", ""),
    "weddings": ("+cake", "Shared the hearts.", ""),
    "buddhism": ("+flower-2", "Shared the praying hands with Religion and three siblings. LOW CONFIDENCE.", ""),
    "hinduism": ("+flame", "Shared the praying hands. LOW CONFIDENCE.", ""),
    "islam": ("moon", "Shared the praying hands (crescent).", ""),
    "judaism": ("star", "Shared the praying hands. LOW CONFIDENCE: Lucide's star is five-pointed.", ""),
    "catholic church": ("church", "Keep; Christianity takes the cross.", ""),
    "christianity": ("+cross", "Shared the church with Catholic Church.", ""),
    "catholic church the pope": ("church", "Keep; Christianity takes the cross.", ""),
    "anime": ("anime", "Was the tv (inherited from Television).", ""),
    "late night television": ("moon", "Shared the tv with four siblings.", ""),
    "reality television": ("+camera", "Shared the tv.", ""),
    "sitcoms": ("smile", "Shared the tv.", ""),
    "streaming shows": ("+tv-minimal-play", "Shared the tv.", ""),
    "netflix": ("tv", "Company under TV & Streaming: no logo pipeline; inherited.", ""),
    "paranormal": ("ghost", "Keep.", ""),
    "ufos": ("+orbit", "Shared the ghost.", ""),
    "esports": ("+joystick", "Shared the gamepad with Video Games.", ""),
    "game consoles": ("+monitor", "Shared the gamepad.", ""),
    "indie games": ("puzzle", "Shared the gamepad.", ""),

    # ---- health
    "alcohol": ("+wine", "Shared the sprout with Addiction and three siblings.", ""),
    "gambling addiction": ("dice", "Shared the sprout.", ""),
    "opioids": ("pill", "Shared the sprout.", ""),
    "vaping": ("+cloud", "Shared the sprout.", ""),
    "longevity research": ("microscope", "Shared the hourglass with Ageing.", ""),
    "pediatrics": ("stethoscope", "Shared the baby with Child Health.", ""),
    "accessibility": ("+accessibility", "Shared FAM's `access` with Disability.", ""),
    "endurance training": ("+timer", "Shared the dumbbell with three siblings.", ""),
    "strength training": ("dumbbell", "Keep.", ""),
    "yoga": ("+person-standing", "Shared the dumbbell.", ""),
    "health policy": ("gavel", "Was the stethoscope (word list).", ""),
    "nursing": ("+syringe", "Shared the hospital with Medicare and Medicaid.", ""),
    "medicare": ("+id-card", "Shared the hospital with Medicaid.", ""),
    "medicaid": ("+id-card", "Shared the hospital with Medicare (both proposed a card: allowlist pair).", ""),
    "labor unions": ("users", "Shared the megaphone with Labor Strikes.", ""),
    "heart disease": ("heart", "Shared the stethoscope.", ""),
    "obesity": ("+scale", "Shared the stethoscope.", ""),
    "flu season": ("thermo", "Shared the syringe (a fever).", ""),
    "measles": ("+shield-plus", "Shared the syringe. LOW CONFIDENCE.", ""),
    "pandemics": ("globe", "Shared the syringe.", ""),
    "deforestation": ("+axe", "Shared the leaf with Carbon Removal.", ""),
    "winter olympics": ("snow", "Shared the rings.", ""),
    "summer olympics": ("sun", "Shared the rings.", ""),
    "paralympics": ("access", "Shared the rings.", ""),
    "six nations": ("+flag", "Shared the rugby ball. LOW CONFIDENCE.", ""),
    "draft prospects": ("+user-search", "Shared the basketball.", ""),
    "playoff basketball": ("trophy", "Shared the basketball.", ""),
    "mixed martial arts": ("+hand-fist", "Shared the glove.", ""),
    "professional wrestling": ("+user-round", "Shared the glove. LOW CONFIDENCE.", ""),
    "football managers": ("+clipboard", "Shared the ball.", ""),
    "international football": ("globe", "Shared the ball.", ""),
    "spanish football": ("europe", "Shared the ball. LOW CONFIDENCE.", ""),
    "transfer window": ("swap", "Shared the ball.", ""),
    "world cup": ("trophy", "Shared the ball.", ""),
    "world cup qualifiers": ("+ticket", "Shared the ball. LOW CONFIDENCE.", ""),
    "player contracts": ("+file-signature", "Shared the briefcase.", ""),
    "sports franchise": ("briefcase", "Keep.", ""),
    "sports stadiums": ("building", "Shared the briefcase.", ""),
    "stadium funding": ("+coins", "Shared the briefcase.", ""),
    "skiing": ("+mountain-snow", "Shared the snowflake.", ""),
    "snowboarding": ("snow", "Keep.", ""),
    "prisons": ("+door-closed", "Shared the siren / the lock. LOW CONFIDENCE.", ""),
    "covid": ("+biohazard", "Inherited the syringe. LOW CONFIDENCE.", ""),
    "fertility": ("+egg", "Shared Venus with Women's Health and two siblings.", ""),
    "protein intake": ("+beef", "Shared the apple with Nutrition and Weight Loss.", ""),
    "weight loss": ("+salad", "Shared the apple.", ""),
    "clinical trials": ("+flask-conical", "Shared the microscope with Medical Research.", ""),
    "chronic disease": ("stethoscope", "Keep.", ""),
    "dental health": ("+smile", "Shared the stethoscope.", ""),
    "dementia": ("brain", "Inherited the stethoscope.", ""),
    "diabetes": ("drop", "Inherited the stethoscope.", ""),
    "bird flu": ("+bird", "Inherited the syringe.", ""),
    
    "vaccines": ("syringe", "Keep.", ""),
    "infectious disease": ("+bug", "Shared the syringe with Vaccines.", ""),
    "emergency rooms": ("siren", "Inherited the hospital.", ""),
    "testosterone": ("mars", "Inherited: labelled list. Allowlist.", ""),
    "adhd": ("+zap", "Shared the brain with eight siblings.", ""),
    "adhd focus": ("+zap", "Shared the brain with Mental Health and Anxiety.", ""),
    "anxiety": ("+frown", "Shared the brain.", ""),
    "anxiety depression stress": ("+cloud-rain", "Shared the brain with its parent.", ""),
    "burnout": ("+battery-low", "Shared the brain.", ""),
    "depression": ("+cloud-rain", "Shared the brain.", ""),
    "eating disorders": ("apple", "Shared the brain.", ""),
    "focus and attention": ("target", "Shared the brain.", ""),
    "loneliness": ("+user", "Shared the brain.", ""),
    "psychedelic therapy": ("pill", "Shared the brain.", ""),
    "therapy": ("chat", "Shared the brain.", ""),
    
    
    "antibiotics": ("+pill-bottle", "Shared the pill with three siblings.", ""),
    "drug approvals": ("+badge-check", "Shared the pill.", ""),
    "weight loss drugs": ("syringe", "Shared the pill (GLP-1s are injected).", ""),
    "sleep research": ("+bed", "Shared the moon with Sleep Quality.", ""),
    
    "menopause": ("thermo", "Shared Venus. LOW CONFIDENCE.", ""),
    "pregnancy": ("+baby", "Shared Venus.", ""),
    "wellness": ("heart", "Keep.", ""),
    "conditions diseases": ("stethoscope", "Keep.", ""),
    "medical devices": ("+activity", "Shared the stethoscope with Conditions & Diseases (another Health heading).", ""),
    "health insurance": ("umbrella", "Keep.", ""),
    "public health": ("users", "Keep.", ""),

    # ---- science
    "ancient egypt": ("+pyramid", "Shared the shovel with Archaeology.", ""),
    "evolutionary biology": ("+bird", "Shared DNA with four siblings. LOW CONFIDENCE.", ""),
    "genetics": ("dna", "Keep.", ""),
    "genetics evolution": ("dna", "Keep.", ""),
    "human origins": ("bone", "Shared DNA.", ""),
    "microbiome": ("+microscope", "Shared DNA.", ""),
    "virology": ("+bug", "Shared DNA.", ""),
    "carbon removal": ("leaf", "Shared the thermometer.", ""),
    "climate change": ("thermo", "Keep.", ""),
    "heat waves": ("sun", "Inherited the tornado.", ""),
    "tropical storms": ("storm", "Keep.", ""),
    "winter storms": ("snow", "Shared the storm with Tropical Storms.", ""),
    "earthquakes": ("+activity", "Shared the mountain with Geology and Volcanoes. A seismograph line.", ""),
    "volcanoes": ("flame", "Shared the mountain.", ""),
    "geology": ("pickaxe", "Shared the mountain.", ""),
    "pollution": ("factory", "Shared the leaf with Conservation and Recycling.", ""),
    "recycling": ("repeat", "Shared the leaf.", ""),
    "plastic pollution": ("+milk", "Inherited the leaf.", ""),
    "conservation": ("leaf", "Keep.", ""),
    "dinosaurs": ("bone", "Keep.", ""),
    "fusion power": ("bolt", "Keep.", ""),
    "quantum physics": ("+waves", "Shared the atom with Physics and Particle Physics. LOW CONFIDENCE.", ""),
    "cognitive biases": ("+lightbulb", "Shared the brain with Psychology.", ""),
    "human behavior": ("users", "Shared the brain.", ""),
    "memory research": ("+history", "Shared the brain. LOW CONFIDENCE.", ""),
    "asteroids": ("+circle-dot", "Shared the orbit with four siblings. LOW CONFIDENCE.", ""),
    "black holes": ("+circle-dashed", "Shared the orbit. LOW CONFIDENCE.", ""),
    "exoplanets": ("globe", "Shared the orbit.", ""),
    "mars missions": ("rocket", "Shared the orbit.", ""),
    "moon missions": ("moon", "Shared the orbit.", ""),
    "animal behavior": ("paw", "Keep.", ""),
    "bird migration": ("+bird", "Shared the paw.", ""),
    "endangered species": ("+rabbit", "Shared the paw. LOW CONFIDENCE.", ""),
    "insects": ("+bug", "Shared the paw.", ""),
    "neuroscience": ("brain", "Keep.", ""),
    "astronomy": ("telescope", "Keep.", ""),
    "missions launches": ("rocket", "Keep.", ""),
    "space agencies": ("+satellite-dish", "Shared the rocket with Missions & Launches.", ""),
    "major missions": ("+flag", "Shared the rocket.", ""),
    "space": ("orbit", "Keep.", ""),

    # ---- sports subjects (not teams)
    "salary cap": ("+coins", "FAM's `coin` reads as a copyright sign at 18 px; Lucide's stack of coins.", ""),
    "global markets currencies": ("+banknote", "`coin` reads as a copyright sign at 18 px. A banknote.", ""),
    "currency markets": ("+banknote", "`coin` reads as a copyright sign at 18 px. A banknote.", ""),
    "minimum wage": ("+coins", "`coin` reads as a copyright sign.", ""),
    "executive pay": ("+coins", "`coin` reads as a copyright sign.", ""),
    "trade deadline": ("swap", "Keep.", ""),
    "quarterback play": ("+target", "Inherited the football with NFL and Super Bowl. LOW CONFIDENCE.", ""),
    "super bowl": ("trophy", "Inherited the football.", ""),
    "conferences": ("+network", "Inherited the cap (College Sports).", ""),
    "womens soccer": ("ball", "Sport glyph; labelled list.", ""),
    "european leagues": ("europe", "Inherited the ball.", ""),
    "world cup international": ("globe", "Inherited the ball.", ""),
    "boxing": ("boxing", "Keep.", ""),
    "mma ufc": ("+hand-fist", "Shared the glove with Boxing and Pro Wrestling.", ""),
    "pro wrestling": ("+user-round", "Shared the glove. LOW CONFIDENCE.", ""),
    "figure skating": ("+snowflake", "Shared FAM's snow glyph with Skiing & Snowboarding; Lucide's snowflake is close kin. LOW CONFIDENCE.", ""),
    "skiing snowboarding": ("+mountain-snow", "Shared the snow with Figure Skating.", ""),
}

#: Drawings that do not read at chip size (judged on 5-every-glyph.png): the
#: region lenses blur into one globe at 18 px; `disco` reads as a basketball;
#: `coin` as a copyright sign; Lucide's `frame` as a hash.
ILLEGIBLE = {"africa", "americas", "asia", "europe", "oceania", "mideast", "disco", "coin", "+frame"}

#: Pairs left sharing on purpose (Brady approves the list). Each: the glyph,
#: the subjects, the reason.
ALLOWLIST = [
    ("basketball", "NBA, WNBA, Basketball, College Basketball", "Leagues and teams draw their logo first; the sport's ball is what stands under a missing logo (rule 5)."),
    ("football", "NFL, College Football, American Football and every team", "As above."),
    ("baseball / hockey / ball / car / cap", "every team of a league", "As above: a team is its logo; its sport is the fallback."),
    ("vote", "Presidential Election, National Elections (seed)", "Same subject, two nodes in the seed tree."),
    ("id-card", "Medicare, Medicaid (seed)", "Two programmes, one card: they are siblings in the seed tree only."),
]


# --------------------------------------------------------------------------

def _lucide_names() -> set:
    p = pathlib.Path(os.environ.get("LUCIDE_DIR", "")) / "icons"
    return {f.stem for f in p.glob("*.svg")} if p.is_dir() else set()


#: Lucide names the audit proposed that turned out to be a drawing FAM
#: already held under its own name (vendored as that name, not twice).
SAME_AS = {"access": ("accessibility",), "book": ("book-open",), "building": ("building-2",),
           "storm": ("cloud-lightning",), "flask": ("flask-conical",), "flower": ("flower-2",),
           "care": ("hand-heart",), "passport": ("id-card",), "bulb": ("lightbulb",),
           "scales": ("scale",), "scroll": ("scroll-text",), "shop": ("store",),
           "trend": ("trending-up",), "wave": ("waves",), "bolt": ("zap",)}


def proposed_for(key: str, current: str) -> tuple:
    hit = PROPOSE.get(key)
    if hit and hit[0]:
        return hit
    return (current, "", "")


def audit() -> tuple:
    import subject_icons as si
    import topics

    trees = build_trees()
    kinds = handoff_kinds()
    have = cat_icons()
    rules = door_word_icons()
    rows = []

    def tree_rows(name: str, tree: dict, ids: dict, skip: set):
        tree_icons = {}
        for w in tree["worlds"]:
            for s in w["subtopics"]:
                tree_icons.setdefault(s["label"].lower(), s["icon"])
                for m in s.get("more") or ():
                    tree_icons.setdefault(m["label"].lower(), m["icon"])
        seen = set()
        for w in tree["worlds"]:
            wid = w["id"]
            for s in w["subtopics"]:
                entries = [(s, "", "")] + [(m, s["label"], m.get("under", "")) for m in s.get("more") or ()]
                for e, parent, under in entries:
                    label = e["label"]
                    key = (wid, si.norm(label), si.norm(under or parent))
                    if key in seen:
                        continue  # the tree lists some teams twice (noticed)
                    seen.add(key)
                    if si.norm(label) in skip:
                        continue
                    own = si._own(label, wid)
                    nm = si.norm(label)
                    if nm in si.NAMED:
                        source = "explicit"
                    elif own:
                        source = "pattern"
                    elif parent:
                        source = "inherited from " + (under or parent)
                    else:
                        source = "fallback (tab)"
                    kind = kind_of(label, wid, parent, under, e, kinds)
                    logo = logo_pipeline(kind, label, under, parent)
                    rows.append({
                        "source": name, "id": ids.get(label, "") or nm.replace(" ", "-"),
                        "label": label, "parent": under or parent, "tabs": TAB_NAMES[wid],
                        "world": wid, "type": kind, "current_icon": e["icon"],
                        "icon_source": ("logo, else " if e.get("logo") else "") + source,
                        "logo": logo, "group": f"{wid}>{s['label'] if parent else ''}>{under or ''}",
                        "level": "top" if not parent else "child",
                    })

    tree_rows("prod", trees["prod"], trees["prod_ids"], set())
    prod_names = {si.norm(r["label"]) for r in rows}
    tree_rows("seed", trees["seed"], trees["seed_ids"], prod_names)

    # The catalogue, as the door draws it and as everything else draws it.
    prod_icons = {}
    for w in trees["prod"]["worlds"]:
        for s in w["subtopics"]:
            prod_icons.setdefault(s["label"].lower(), s["icon"])
            for m in s.get("more") or ():
                prod_icons.setdefault(m["label"].lower(), m["icon"])
    # Since the category audit's fix the tree carries the catalogue's own
    # drawings (`icons`); the door reads them after the tree's.
    for k, v in (trees["prod"].get("icons") or {}).items():
        prod_icons.setdefault(k, v)
    for it in topics.INTEREST_CATALOGUE:
        door, how = door_icon(it.label, "", prod_icons, rules)
        world = topics.TAG_PARENT.get(it.tags[0], it.tags[0]) if it.tags else ""
        rows.append({
            "source": "catalogue", "id": "cat:" + it.id, "label": it.label, "parent": "",
            "tabs": "For You (Popular on FAM)", "world": world,
            "type": "league" if it.id in ("nfl", "formula1") else "category",
            "current_icon": door, "catalogue_icon": it.icon,
            "icon_source": f"door: {how}; elsewhere: catalogue `{it.icon}`",
            "logo": "league mark (if approved)" if it.id in ("nfl", "formula1") else "",
            "group": "catalogue", "level": "catalogue",
        })

    # Flags and proposals.
    by_group = defaultdict(list)
    for r in rows:
        by_group[(r["source"], r["group"])].append(r)
    tops = defaultdict(list)
    for r in rows:
        if r["level"] == "top":
            tops[(r["source"], r["world"])].append(r)

    for r in rows:
        flags = []
        cur = r["current_icon"]
        if r["source"] == "catalogue":
            if "fallback" in r["icon_source"] or cur not in have:
                flags.append("FALLBACK")
            if cur != r["catalogue_icon"]:
                flags.append("SPLIT_MAPPING")
            sibs = [x for x in rows if x["source"] == "catalogue" and x is not r]
            if any(x["current_icon"] == cur for x in sibs):
                flags.append("DUPLICATE")
            if (r.get("catalogue_icon") == "news" or cur == "news") and r["id"] != "cat:news":
                flags.append("FALLBACK") if "FALLBACK" not in flags else None
        else:
            if r["icon_source"].endswith("fallback (tab)") or cur not in have or (cur == "news" and "inherited" in r["icon_source"]):
                flags.append("FALLBACK")
            if cur == "apps":
                flags.append("FALLBACK-LOOKALIKE")
            if "inherited" in r["icon_source"]:
                flags.append("INHERITED")
            group = tops[(r["source"], r["world"])] if r["level"] == "top" else by_group[(r["source"], r["group"])]
            if r["level"] == "child":
                # A child's list on the web shows the subject's whole `more`
                # flat, so its siblings are every child of the subject.
                sub = r["group"].split(">")[1]
                group = [x for x in rows if x["source"] == r["source"] and x["world"] == r["world"]
                         and x["level"] == "child" and x["group"].split(">")[1] == sub]
            subjects = [x for x in group if x["type"] not in ENTITY_TYPES]
            pool = group if r["type"] in ENTITY_TYPES else subjects
            if any(x is not r and x["current_icon"] == cur for x in pool):
                if r["type"] in ("team", "league"):
                    flags.append("DUPLICATE_ALLOWED(logo first)")
                elif r["type"] in ("company", "person", "place", "named entity"):
                    flags.append("DUPLICATE_ALLOWED(entity, labelled list)")
                else:
                    flags.append("DUPLICATE")
            if r["logo"] == "none":
                flags.append("MISSING_LOGO")
        key = r["id"] if r["source"] == "catalogue" else si.norm(r["label"])
        prop, reason, extra = proposed_for(key, r["current_icon"] if r["source"] != "catalogue" else r["current_icon"])
        # A hand flag (MISMATCH, PARTIAL) describes the drawing it was
        # written against: once the row wears its proposal it no longer holds.
        held = prop.lstrip("+") != r["current_icon"] and prop.lstrip("+") not in SAME_AS.get(r["current_icon"], ())
        for f in (extra or "").split(","):
            if f and f not in flags and held:
                flags.append(f)
        if r["type"] == "place" and not reason:
            reason = "A place wears its region's lens (no flags in the library). Needs your decision for the tray."
        if r["type"] == "named entity" and not reason:
            reason = "A named thing, not a subject: shares its parent's drawing until a mark exists. Needs your decision for the tray."
        if r["type"] in ("team", "company", "person") and not reason:
            reason = ("Logo first; the sport's glyph stands under a missing logo (rule 5)." if r["type"] == "team"
                      else "No logo pipeline for companies or people: inherits its industry's glyph. Needs your decision.")
        if r["current_icon"] in ILLEGIBLE:
            flags.append("ILLEGIBLE")
        r["flags"] = ";".join(flags)
        r["proposed_icon"] = prop
        r["reason"] = reason
    return rows, trees


ENTITY_TYPES = ("team", "league", "company", "person", "place", "named entity")

TAB_NAMES = {"sports": "Sports", "world": "News", "tech": "Tech", "money": "Markets",
             "culture": "Culture", "business": "Business", "health": "Health", "science": "Science"}

COLUMNS = ["source", "id", "label", "parent", "tabs", "type", "current_icon", "icon_source",
           "logo", "surfaces", "flags", "proposed_icon", "reason"]


def surfaces(r: dict) -> str:
    if r["source"] == "catalogue":
        return ("Door: Popular on FAM row, invite 'From ...' row, picked tray (icon only) - via the door's word list; "
                "follow catalogue, DailyFAM mix topic rows, Add topics, mix recommendations - via the catalogue icon")
    door = "Door: search row, picked tray (icon only), invite row"
    if r["type"] == "team":
        return door + ", league grid (58 px, logo first)"
    if r["world"] == "sports" and r["level"] == "top":
        return door + ", Sports tab circle (84 px)" + ("" if r["source"] == "seed" else "")
    if r["level"] == "top":
        return door + ", tab list row, For You 'Start with' if first in its tab"
    return door + ", tab list row when its subject is expanded"


def normalise(rows: list, have: dict, lucide: set) -> list:
    """Strip '+' from a vendored name; list names that exist nowhere."""
    bad = []
    for r in rows:
        g = r["proposed_icon"]
        if g.startswith("+") and g[1:] in have:
            g = g[1:]
        r["proposed_icon"] = g
        name = g[1:] if g.startswith("+") else g
        if g.startswith("+"):
            if lucide and name not in lucide:
                bad.append((r["label"], g))
        elif g not in have:
            bad.append((r["label"], g))
    return bad


def remaining_duplicates(rows: list) -> list:
    """Siblings that would still share a drawing after the proposals."""
    out = []
    groups = defaultdict(list)
    for r in rows:
        if r["type"] in ("team", "league", "company", "person", "place", "named entity"):
            continue
        if r["source"] == "catalogue":
            groups[("catalogue",)].append(r)
        elif r["level"] == "top":
            groups[(r["source"], r["world"], "top")].append(r)
        else:
            groups[(r["source"], r["world"], r["group"].split(">")[1])].append(r)
    for key, members in groups.items():
        by = defaultdict(list)
        for r in members:
            by[r["proposed_icon"]].append(r["label"])
        for g, labels in by.items():
            if len(labels) > 1:
                out.append((key, g, labels))
    return out


def flag_counts(rows: list) -> Counter:
    c = Counter()
    for r in rows:
        for f in filter(None, r["flags"].split(";")):
            c[f.split("(")[0]] += 1
    return c


def write(rows: list) -> None:
    with open(OUT_CSV, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS + ["catalogue_icon"], extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)


def propagate(rows: list) -> None:
    """A child with no proposal of its own wears its parent's proposed
    drawing, as the resolver will once the parent's changes (walked up)."""
    import subject_icons as si
    by = {}
    for r in rows:
        if r["source"] != "catalogue":
            by.setdefault((r["source"], r["world"], si.norm(r["label"])), r)
    for _ in range(4):
        for r in rows:
            src = r["icon_source"]
            if "inherited from " not in src or si.norm(r["label"]) in PROPOSE:
                continue
            parent = by.get((r["source"], r["world"], si.norm(src.split("inherited from ", 1)[1])))
            if parent is not None and r["proposed_icon"] == r["current_icon"]:
                r["proposed_icon"] = parent["proposed_icon"]
            elif parent is not None and parent["proposed_icon"] != r["proposed_icon"] \
                    and r["current_icon"] == parent["current_icon"]:
                r["proposed_icon"] = parent["proposed_icon"]


def after_flags(rows: list) -> Counter:
    """The flags that would remain if every proposal were taken."""
    c = Counter()
    groups = defaultdict(list)
    for r in rows:
        if r["source"] == "catalogue":
            groups[("catalogue",)].append(r)
        elif r["level"] == "top":
            groups[(r["source"], r["world"], "top")].append(r)
        else:
            groups[(r["source"], r["world"], r["group"].split(">")[1])].append(r)
    allowed_pairs = {"vote", "+id-card"}
    for members in groups.values():
        subj = [m for m in members if m["type"] not in ENTITY_TYPES]
        seen_all = Counter(m["proposed_icon"] for m in members)
        seen_subj = Counter(m["proposed_icon"] for m in subj)
        for m in members:
            if m["type"] in ENTITY_TYPES:
                if seen_all[m["proposed_icon"]] > 1:
                    c["DUPLICATE_ALLOWED"] += 1
            elif seen_subj[m["proposed_icon"]] > 1:
                c["DUPLICATE_ALLOWED" if m["proposed_icon"] in allowed_pairs else "DUPLICATE"] += 1
    for r in rows:
        g = r["proposed_icon"]
        if g == "apps" or (g == "news" and r["id"] != "cat:news"):
            c["FALLBACK"] += 1
        if r["logo"] == "none":
            c["MISSING_LOGO"] += 1
        if "inherited" in r["icon_source"] and r["proposed_icon"] != "" and r["type"] not in ("team",):
            c["INHERITED"] += 1
    c["ILLEGIBLE"] = sum(1 for r in rows if r["proposed_icon"] in ILLEGIBLE)
    c["MISMATCH"] = 0
    c["SPLIT_MAPPING"] = 0
    c["PARTIAL"] = sum(1 for r in rows if r["id"] == "wearables-vr" or "wearables vr" == r["label"].lower())
    return c



# --------------------------------------------------------------------------
# The contact sheets: every subject's drawing before and after, in the two
# treatments the door uses - the list row (20 px, grey #CFC8DE, no box;
# picked: the gradient) and the tray chip (34 px box, 18 px, the gradient).
# Drawn with `catIcon`'s own wrapper (24 grid, 1.6 stroke, round caps), so a
# Lucide glyph not vendored yet is drawn exactly as it would be once it is.

def _lucide_inner(name: str) -> str:
    d = pathlib.Path(os.environ.get("LUCIDE_DIR", "")) / "icons" / f"{name}.svg"
    if not d.is_file():
        return ""
    text = d.read_text()
    body = text[text.index(">", text.index("<svg")) + 1:text.rindex("</svg>")]
    return " ".join(body.split())


def glyph_svg(name: str, have: dict) -> str:
    inner = have.get(name) if not name.startswith("+") else _lucide_inner(name[1:])
    if inner is None:
        inner = have["news"]  # what catIcon draws for an unknown name
    inner = inner.replace("\\'", "'")
    return ('<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" '
            'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + inner + '</svg>')


SHEET_CSS = """
body{margin:0;background:#2A2733;color:#F4EFE4;font:13px 'Geist',system-ui,sans-serif;}
.page{padding:22px 26px 30px;width:1240px;}
h1{font:700 22px 'Bricolage Grotesque',system-ui,sans-serif;margin:0 0 4px;}
h2{font:600 12px 'Geist Mono',monospace;letter-spacing:.14em;text-transform:uppercase;color:#8A83A0;margin:20px 0 8px;}
p.note{color:#ABA3C4;margin:0 0 10px;max-width:1100px;line-height:1.4;}
.grid{display:grid;grid-template-columns:repeat(4,1fr);gap:6px 14px;}
.cell{display:flex;align-items:center;gap:8px;padding:6px 8px;border-radius:10px;background:rgba(244,239,228,0.035);min-height:44px;}
.cell.changed{background:rgba(224,181,99,0.10);}
.cell .lbl{flex:1;min-width:0;line-height:1.2;}
.cell .lbl b{display:block;font-weight:600;font-size:12.5px;overflow-wrap:anywhere;}
.cell .lbl small{display:block;font:9px 'Geist Mono',monospace;color:#8A83A0;letter-spacing:.05em;}
.pair{display:flex;align-items:center;gap:5px;}
.row{width:24px;height:24px;display:flex;align-items:center;justify-content:center;color:#CFC8DE;}
.row svg{width:20px;height:20px;}
.chip{width:34px;height:34px;border-radius:10px;background:#38334A;border:1px solid rgba(244,239,228,0.10);
  display:flex;align-items:center;justify-content:center;color:#E88FA8;}
.chip svg{width:18px;height:18px;stroke:url(#obIcoGrad);}
.arrow{color:#8A83A0;font-size:12px;}
.tray{display:flex;gap:8px;padding:6px 0;}
.list .lrow{display:flex;align-items:center;gap:12px;padding:9px 0;border-bottom:1px solid rgba(244,239,228,0.10);width:420px;}
.list .lrow .row svg{width:20px;height:20px;}
.list .lrow small{display:block;font:8.5px 'Geist Mono',monospace;letter-spacing:.14em;text-transform:uppercase;color:#8A83A0;}
.list .lrow b{font-weight:500;font-size:14px;color:#ABA3C4;}
.cols{display:flex;gap:60px;}
.big .chip{width:68px;height:68px;border-radius:20px}.big .chip svg{width:36px;height:36px}
.big .row svg{width:40px;height:40px}.big .row{width:48px;height:48px}
"""
GRAD = ('<svg width="0" height="0" style="position:absolute"><linearGradient id="obIcoGrad" '
        'gradientUnits="userSpaceOnUse" x1="2" y1="2" x2="22" y2="22"><stop offset="0" stop-color="#F2C46B"/>'
        '<stop offset=".55" stop-color="#E88FA8"/><stop offset="1" stop-color="#9F8CF0"/></linearGradient></svg>')


def _esc(t: str) -> str:
    return str(t).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _cell(label: str, sub: str, before: str, after: str, have: dict) -> str:
    changed = before != after
    pair = lambda g: ('<span class="pair"><span class="row">' + glyph_svg(g, have) + '</span>'
                      '<span class="chip">' + glyph_svg(g, have) + '</span></span>')
    return ('<div class="cell' + (" changed" if changed else "") + '"><span class="lbl"><b>' + _esc(label)
            + '</b><small>' + _esc(sub) + '</small></span>' + pair(before)
            + ('<span class="arrow">&rarr;</span>' + pair(after) if changed else "") + '</div>')


def _page(title: str, note: str, body: str) -> str:
    return ('<!doctype html><html><head><meta charset="utf-8"><style>' + SHEET_CSS + '</style></head><body>'
            + GRAD + '<div class="page"><h1>' + _esc(title) + '</h1><p class="note">' + note + '</p>'
            + body + '</div></body></html>')


def sheets(rows: list) -> list:
    """`[(file name, html)]`."""
    have = cat_icons()
    out = []
    key = ("Each cell: the label, then its drawing as a <b>list row</b> (grey, no box) and as a "
           "<b>tray chip</b> (the gradient); a highlighted cell shows <b>before &rarr; after</b>. "
           "Team rows show one per league (a team draws its logo first).")

    # 1. The screen in the screenshot: For You, Popular on FAM, and the tray.
    cat = {r["label"]: r for r in rows if r["source"] == "catalogue"}
    popular = ["Artificial Intelligence", "Business & Finance", "Food & Drink", "Stocks & Economy",
               "Health & Fitness", "NFL", "Technology", "Golf"]
    tray = ["Soccer", "Technology", "Los Angeles Dodgers", "Philadelphia Eagles", "Basketball",
            "Apple", "Disney", "Google", "Microsoft", "Nvidia"]
    prod = {r["label"]: r for r in rows if r["source"] == "prod"}

    def lst(field):
        h = ""
        for lbl in popular:
            r = cat[lbl]
            kick = {"NFL": "Sports", "Golf": "Sports"}.get(lbl, "Topic")
            h += ('<div class="lrow"><span class="row">' + glyph_svg(r[field], have) + '</span><span><small>'
                  + kick + '</small><b>' + _esc(lbl) + '</b></span></div>')
        return '<div class="list">' + h + '</div>'

    def trayh(field):
        h = ""
        for lbl in tray:
            r = cat.get(lbl) or prod.get(lbl)
            h += '<span class="chip" title="' + _esc(lbl) + '">' + glyph_svg(r[field], have) + '</span>'
        return '<div class="tray">' + h + '</div>'

    body = ('<div class="cols"><div><h2>Before (as the door resolves it today)</h2>' + lst("current_icon")
            + '<h2>Picked tray</h2>' + trayh("current_icon") + '</div><div><h2>After (proposed)</h2>'
            + lst("proposed_icon") + '<h2>Picked tray</h2>' + trayh("proposed_icon") + '</div></div>'
            + '<p class="note" style="margin-top:14px">Tray, left to right: Soccer, Technology, Dodgers, Eagles, '
            'Basketball, Apple, Disney, Google, Microsoft, Nvidia - a reconstruction of the screenshot\'s row '
            '(team logos are not drawn here: their glyph is what shows if a logo is missing). Apple, Google, '
            'Microsoft, Nvidia stay alike after the change: no company has a logo (needs your decision).</p>')
    out.append(("0-for-you.png", _page("For You: Popular on FAM and the picked tray", "", body)))

    # 2. Brady's asked-for alternatives.
    alts = [("Technology", ["chip", "+cpu", "laptop", "+laptop-minimal"]),
            ("Health & Fitness", ["pulse", "+heart-pulse", "dumbbell", "+activity"]),
            ("Business & Finance", ["briefcase", "+briefcase-business", "building"]),
            ("Stocks & Economy", ["chart", "+candlestick-chart", "trend", "+chart-line"]),
            ("Big Tech", ["+monitor-smartphone", "+building-2", "laptop", "apps"]),
            ("Career", ["+briefcase-business", "cap", "+id-card", "target"]),
            ("Racing & Motorsports", ["+flag-triangle-right", "car", "timer", "+gauge"]),
            ("K-pop / J-pop", ["+music-2", "+music-4", "+mic-vocal", "note"])]
    body = '<div class="big">'
    for lbl, opts in alts:
        body += '<h2>' + _esc(lbl) + '</h2><div style="display:flex;gap:26px">'
        for g in opts:
            body += ('<div style="text-align:center"><div class="pair" style="gap:10px"><span class="row">'
                     + glyph_svg(g, have) + '</span><span class="chip">' + glyph_svg(g, have)
                     + '</span></div><small style="color:#8A83A0;font:10px Geist Mono,monospace">'
                     + _esc(g.lstrip("+") + (" (Lucide, to vendor)" if g.startswith("+") else "")) + '</small></div>')
        body += '</div>'
    body += '</div>'
    out.append(("1-alternatives.png", _page("Alternatives, drawn at twice size",
                                            "First option is the proposal. '(Lucide, to vendor)' is in the library the app already uses but not yet copied into CAT_ICONS.", body)))

    # 3. The catalogue.
    cells = "".join(_cell(r["label"], "catalogue `" + r["catalogue_icon"] + "`", r["current_icon"], r["proposed_icon"], have)
                    for r in rows if r["source"] == "catalogue")
    out.append(("2-catalogue.png", _page("The interest catalogue (73)", key
                + " <b>Before</b> is what onboarding draws (its own word list); the small text is the icon every other surface draws.",
                '<div class="grid">' + cells + '</div>')))

    # 4. Each tab of the production tree, then the seed-only nodes.
    for source, prefix in (("prod", "3"), ("seed", "4")):
        for wid, tab in TAB_NAMES.items():
            mine = [r for r in rows if r["source"] == source and r["world"] == wid]
            if not mine:
                continue
            seen_league, cells = set(), ""
            for r in mine:
                if r["type"] == "team":
                    if r["parent"] in seen_league:
                        continue
                    seen_league.add(r["parent"])
                    label, sub = r["label"], "team, e.g. (" + r["parent"] + ")"
                else:
                    label, sub = r["label"], (r["parent"] or "top level") + " · " + r["type"]
                cells += _cell(label, sub, r["current_icon"], r["proposed_icon"], have)
            title = ("Production tree" if source == "prod" else "Seed tree (only nodes production lacks)") + " · " + tab
            out.append((f"{prefix}-{source}-{wid}.png", _page(title, key, '<div class="grid">' + cells + '</div>')))

    # 5. Every glyph at real size, to judge legibility.
    used = sorted({r["proposed_icon"] for r in rows} | {r["current_icon"] for r in rows} | set(have))
    cells = "".join('<div class="cell"><span class="lbl"><b>' + _esc(g.lstrip("+")) + '</b><small>'
                    + ("Lucide, to vendor" if g.startswith("+") else "vendored") + '</small></span>'
                    + '<span class="pair"><span class="row">' + glyph_svg(g, have) + '</span><span class="chip">'
                    + glyph_svg(g, have) + '</span></span></div>' for g in used)
    out.append(("5-every-glyph.png", _page("Every drawing, at real size", "Legibility check: list row 20 px, chip 18 px.",
                                          '<div class="grid">' + cells + '</div>')))
    return out


def render(pages: list, folder: pathlib.Path) -> None:
    from playwright.sync_api import sync_playwright
    folder.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as pw:
        exe = os.environ.get("CHROMIUM", "/opt/pw-browsers/chromium")
        b = pw.chromium.launch(**({"executable_path": exe} if os.path.exists(exe) else {}))
        pg = b.new_page(viewport={"width": 1292, "height": 800}, device_scale_factor=2)
        for name, html in pages:
            pg.set_content(html)
            pg.screenshot(path=str(folder / name), full_page=True)
            try:  # 128 colours: a third of the bytes, nothing visible lost
                from PIL import Image
                im = Image.open(folder / name).convert("RGB")
                im.quantize(colors=128, method=Image.Quantize.MEDIANCUT).save(folder / name, optimize=True)
            except ImportError:
                pass
            (folder / name.replace(".png", ".html")).write_text(html)
        b.close()



DISCOVERY = """
## 1. Discovery (Phase 1, read-only)

**The reference image was not attached** to this session (only the plan was),
so every reading of it below comes from the plan's own description. The
reconstruction in `icon-audit/before/0-for-you.png` reproduces that description
glyph for glyph, which is the strongest check available here.

**1. Icon library.** One set, `CAT_ICONS` in `static/index.html` (about line
35408): FAM's own line glyphs plus a vendored subset of **Lucide** (ISC, notice
beside the table), all on a 24 grid, drawn by `catIcon()` at stroke 1.6 with
round caps. The iPhone draws the same table, generated into
`ios/FAM/FAM/SubjectIcons.swift` by `tools/ios_icons.py`. No other icon
library is imported. A Lucide glyph proposed below as `+name` is from that
same library (checked by name against lucide-static 1.92.0) but not yet copied
into `CAT_ICONS`.

**2. Where the mapping lives - seven places, not one:**

| # | Mapping | Used for |
|---|---|---|
| 1 | `subject_icons.py` (`NAMED` by hand, then `RULES` word patterns, then the parent's, then the tab's) - the server puts `icon` on every node of `/api/follow/tree` | every tree node, both clients |
| 2 | `topics.INTEREST_CATALOGUE[].icon` | the 73 named interests: follow catalogue, DailyFAM mixes, profile pills (`topics_chosen`) |
| 3 | The door's own `WORD_ICONS` + `WORLD_ICONS` (`static/index.html` ~36013; copied in `Door.swift` `wordIcons`) | onboarding, for any label the tree does not hold - **including all 73 catalogue labels**, so "Popular on FAM" ignores mapping 2 |
| 4 | `mixes._ICON_FOR_TAG` | a typed topic added to a mix - names `sports`, `business`, `tech`, `music`, none of which is a glyph |
| 5 | `topics.TOPIC_BANK[].icon` / `_icon_for_tags` | tile icons, follow preview - names `business`, `food`, `music`, `sports`, `tech`, `world`: not glyphs |
| 6 | `CAT_FACET_ICONS` (`static/index.html` ~18691) | Explore's facet chips |
| 7 | `catIcon()` / `SubjectIcons.shape()` | any unknown name draws `news` |

**3. Fallbacks.** `catIcon` draws **`news`** (a rounded card with a picture
square and three lines) for any name it does not hold - **that is the "card
glyph"**. The door's `iconFor` falls to `WORLD_ICONS[world]`, and for a label
with no world (every catalogue label) to `news`. The server's chain ends at the
tab's own glyph (`WORLDS`). **The "four-squares grid" is not a fallback:** it is
`apps` (Lucide layout-grid), named by hand for *Big Tech* and *AI data centers*,
and inherited by every company under Big Tech (Apple, Google, Microsoft, Meta,
Amazon, Nvidia, Tesla). Media companies (Disney, Comcast, NYT, Paramount,
WBD) inherit *Media & journalism*'s `news` - the card again.

So in the screenshot: **Technology** is the card because the door's word list
has no rule for "technology" (only `\\btech\\b`) and the label is not in the
tree; **Business & Finance** is the chart because `\\bfinance\\b` matches the
markets rule; **Health & Fitness** is the stethoscope because `health` matches
the medicine rule. The catalogue already says chip / briefcase / pulse for
those three - the door never reads it.

**4. Source of truth.** The category tree lives in the database
(`categories.CategoryStore`), seeded from `category_seed.py` and, in
production, moved to the reviewed handoff tree by stage 3
(`category_migration.run`, §827) plus the 12-09 additions (§834), both run by
the owner from /admin. I cannot reach production, so I rebuilt it the same way
in a temporary database: **"prod" below = seed -> stage 3 -> 12-09 additions,
dressed as `/api/follow/tree` dresses it (1,490 entries)**. "seed" = what a
fresh deployment (staging, the preview) serves, listed only where prod lacks
the node. If production has had owner edits since, they are not in this audit.

**5. Logos.** Teams: `episode_logos.for_team` - a badge from TheSportsDB that a
person approves in /admin -> Team logos; covered leagues NFL, NBA, MLB, NHL,
WNBA, NCAAF, NCAAB, NCAAW, Premier League, La Liga, Bundesliga, Champions
League. Leagues: `team_logos.LEAGUE_MARKS` (23 marks, same approval). Missing
or failed logo: the `<img>` removes itself and the glyph underneath shows
(`onerror`), i.e. the sport's glyph. **Companies and people have no logo
pipeline at all.** MLS clubs, F1/IndyCar/NASCAR teams, Serie A / Ligue 1 clubs
have none either. Which logos are *approved* is production data I cannot see;
the table says whether a pipeline exists.

**6. Search.** The door's search lists tree labels (each with its server icon)
and offers "Follow <typed words>"; a typed topic is drawn by the door's word
list, then its tab, then `news` - so most typed topics are the card. Added to a
mix, a typed topic gets `_ICON_FOR_TAG`, which names non-glyphs: the card
again. Saved back, a tree label comes home in `topics_chosen` with icon
`news` (only catalogue ids resolve).

**7. Surfaces that draw a subject's icon.**

| Surface | Web | iPhone | Treatment | Mapping |
|---|---|---|---|---|
| Door, fresh and invite flows: For You (invite "From ...", "Near ...", Popular on FAM, Start with) | `listHTML` | `forYou` | list row, 20 px, grey -> gradient | 1, else 3 |
| Door tabs (News, Tech, Markets, Culture, Business, Health, Science) | `worldHTML` | `row()` | list row | 1 |
| Door Sports tab | `sportsHTML` (84 px circles), league grid 58 px | same | circle / logo | 1 + logos |
| Door search | `searchHTML` | same | list row | 1, else 3 |
| **Picked tray** - the icon-only row in the screenshot | `trayHTML` | `DoorTray` | 34 px chip, 18 px gradient | whatever the row resolved |
| Follow catalogue / Add topics / mix recommendations | `followRowHTML`, `addTopicsRow` | `FollowParts` | `fol-ic` tile | 2 (typed: `leaf`) |
| DailyFAM mix topic rows (no picture yet) | `mixTopicPicHTML` | `MixView`, `Playlists` | tile | 2 / 4 |
| Follow preview tiles | ~35298 | - | tile | 5 |
| Explore facet chips | `CAT_FACET_ICONS` | - | chip | 6 |
| Profile interests | labels only, no icon | labels only | - | - |
| myFAM feed tiles | pictures, not subject icons | - | - | 5 |

"Start with" is a list of rows (the first subject of each tab), not a chip
row, in both clients; the icon-only chips with the gradient stroke are the
**picked tray** that sits right under it. The reconstruction (Soccer,
Technology, Dodgers, Eagles, Basketball, Apple, Disney, Google, Microsoft,
Nvidia) gives exactly *ball, card, logo, logo, basketball, grid, card, grid,
grid, grid*. I can't know the real picks; that reconstruction is my best
reading.
"""

DECISIONS = """
## 4. Needs Brady's decision

1. **Vendoring Lucide glyphs.** {n_new} proposals are Lucide icons not yet in
   `CAT_ICONS` (marked `+`). Same library, grid and stroke; they need copying
   in (and `tools/ios_icons.py` re-run). If you would rather keep the set
   closed, say so and I'll redo those rows from the vendored set only, with
   more sharing.
2. **Companies have no logos.** Under Big Tech, Media, Industries, Health
   Industry and so on, {n_company} companies (and {n_person} people under
   Music/Comedy/Celebrities) inherit their industry's glyph. In a labelled list
   that's fine; in the tray, Apple, Google, Microsoft, Nvidia are four
   identical chips (after the change: four monitor-and-phone chips instead of
   four grids). Options: (a) accept, (b) a company-logo pipeline like teams',
   (c) a monogram chip. Not solvable inside the icon library.
3. **Teams without a logo pipeline**: MLS (30), F1 / IndyCar / NASCAR teams
   (39), plus any team whose badge is not approved yet. They show the sport's
   glyph (rule 5), so in the tray two MLS clubs look the same.
4. **Places**: countries, states and cities wear their region's lens or the
   local pin. The library has no flags or maps per place.
5. **Region lenses are illegible at chip size** (Africa, Americas, Asia,
   Europe, Australia & Pacific, Middle East): at 18 px they read as one
   shaded globe. Lucide has nothing per region. Options: keep, or use `globe`
   with the label doing the work. Dance's `disco` (a mirror ball) reads as a
   basketball at the same size; Lucide has no dancer.
6. **Named things that aren't subjects**: Dow Jones / Nasdaq / Russell /
   S&P 500, the conferences (ACC, Big 12...), the named space missions,
   Australian/French Open, Rugby League vs Union.
7. **Allowlist** (pairs left sharing on purpose): {allow}
8. **Least sure** (marked LOW CONFIDENCE in the table): {low}
9. **Health & Fitness**: proposal is FAM's own `pulse` (heart with pulse
   line - what the catalogue already names). Dumbbell is drawn beside it in
   `icon-audit/before/1-alternatives.png`.
"""

NOTICED = """
## 5. Noticed but not changed

- **Row text alignment (asked).** The row centres a text column against the
  34 px icon box. With a kicker (TECHNOLOGY, SPORTS) the column is two lines,
  so the label sits about half a kicker-line (~6 px) *below* the icon's
  centre; without one the label is centred on it. Which rows lack one: on
  the **iPhone**, `forYou` passes `door.placeOf(t).kicker`, which is empty
  for every catalogue label the tree doesn't hold (Technology, Business &
  Finance, Health & Fitness...), while tree labels (Artificial Intelligence,
  NFL, Golf) get their tab's name. On the **web** the same rows fall back to
  "TOPIC", so every For You row has a kicker. That mix is what the
  screenshot shows, so the screenshot is most likely the iPhone build. A
  side effect of the same gap as the icons (catalogue labels not resolved
  against the catalogue). Not fixed.
- **Picker labels drop the reviewed display names.** `topics.follow_label`
  builds the label from the node id, so the migrated tree shows "Food Drink",
  "S P 500", "At T", "Mls", "Openai", "Wearables Vr", "Ibm" instead of
  "Food & Drink", "S&P 500"...
- **Teams listed twice** in the prod-shaped tree (Buffalo Bills, Chicago
  Bears, Kansas City Chiefs, Colorado Rockies, Miami Heat... - once from the
  tree, once from `followable_teams`).
- **"Mma UFC" and "World Cup International"** never get their league mark:
  `LEAGUE_MARKS` only knows "ufc" and "fifa world cup".
- Typed mix topics and follow-preview tiles name icons the clients don't have
  (`sports`, `business`, `tech`, `music`, `food`, `world`) and draw the card.
- The seed tree holds "Chip Manufacturing" and "Semiconductor Manufacturing"
  side by side.
- The door's word list and `Door.swift`'s copy differ in one rule (IPL).
"""


def write_md(rows: list, before: Counter, after: Counter) -> None:
    n_new = len({r["proposed_icon"] for r in rows if r["proposed_icon"].startswith("+")})
    low = sorted({r["label"] for r in rows if "LOW CONFIDENCE" in r["reason"]})
    allow = "; ".join(f"`{g}` - {who} ({why})" for g, who, why in ALLOWLIST)
    by_type = Counter((r["source"], r["type"]) for r in rows)
    n_cat_card = sum(1 for r in rows if r["source"] == "catalogue" and r["current_icon"] == "news"
                     and r["id"] != "cat:news")
    lines = ["# Category icon audit (Phases 1-3)", "",
             "Generated by `python tools/icon_audit.py --sheet` (read-only; set `LUCIDE_DIR` to an unpacked "
             "`lucide-static` to check `+` names and draw them). Every row is in `icon-audit.csv`; contact "
             "sheets are in `icon-audit/` (PNG, with the HTML they were drawn from).", "",
             "Nothing in the app has been changed.", ""]
    lines.append(DISCOVERY)
    lines += ["## 2. Counts", "",
              f"{len(rows)} rows: {sum(v for (s, _), v in by_type.items() if s == 'prod')} prod entries, "
              f"{sum(v for (s, _), v in by_type.items() if s == 'seed')} seed-only, "
              f"{sum(v for (s, _), v in by_type.items() if s == 'catalogue')} catalogue interests.", "",
              "| type | prod | seed-only | catalogue |", "|---|---|---|---|"]
    for t in ("category", "subcategory", "league", "team", "company", "person", "place", "named entity"):
        lines.append(f"| {t} | {by_type.get(('prod', t), 0)} | {by_type.get(('seed', t), 0)} | {by_type.get(('catalogue', t), 0)} |")
    lines += ["", "| flag | before | after the proposals |", "|---|---|---|"]
    for f in ("FALLBACK", "FALLBACK-LOOKALIKE", "SPLIT_MAPPING", "MISMATCH", "PARTIAL", "DUPLICATE",
              "DUPLICATE_ALLOWED", "INHERITED", "MISSING_LOGO", "ILLEGIBLE"):
        lines.append(f"| `{f}` | {before.get(f, 0)} | {after.get(f, 0)} |")
    lines += ["",
              f"- `FALLBACK`: draws the `news` card without meaning to ({n_cat_card} of the 73 catalogue labels in "
              "onboarding, the 5 media companies) or the tab default.",
              "- `FALLBACK-LOOKALIKE` (mine): the `apps` grid, which reads as a placeholder - Big Tech, AI data "
              "centres and the 7 companies under Big Tech.",
              "- `SPLIT_MAPPING` (mine): a catalogue interest the door draws differently from every other surface.",
              "- `DUPLICATE_ALLOWED`: a team, league, company, person, place or named entity sharing with a "
              "sibling (logo first, rule 5), or an allowlisted pair. `DUPLICATE` is everything else.",
              "- `INHERITED` after: entities and places that still wear their parent's drawing, by design.",
              "- `ILLEGIBLE` after: the region lenses, the places under them, the four regional-history rows, "
              "European Union / European Leagues / Spanish Football / Iran Conflict (proposed a lens), and Dance's "
              "`disco` (reads as a basketball) - all wait on decision 5.", ""]

    lines += ["## 3. Changes proposed", "",
              "Category, old, new. Teams, companies and people are left on their parent's drawing (they "
              "follow it when it changes). `+name` = Lucide, to vendor.", ""]
    for source, title in (("catalogue", "Catalogue (73 interests)"), ("prod", "Production tree"),
                          ("seed", "Seed tree (nodes production lacks)")):
        ch = [r for r in rows if r["source"] == source and r["proposed_icon"] != r["current_icon"]
              and r["type"] not in ("team", "company", "person", "place", "named entity")]
        lines += [f"### {title}: {len(ch)} changes", "", "| tab | category | old | new | why |", "|---|---|---|---|---|"]
        for r in ch:
            lines.append(f"| {r['tabs']} | {r['label']} | `{r['current_icon']}` | `{r['proposed_icon']}` | "
                         f"{r['reason'].replace('|', '/')} |")
        lines.append("")
    lines.append(DECISIONS.format(n_new=n_new, n_company=by_type.get(("prod", "company"), 0),
                                  n_person=by_type.get(("prod", "person"), 0), allow=allow,
                                  low=", ".join(low)))
    lines.append(NOTICED)

    lines += ["## 6. The full inventory", "",
              "Every subject except teams (teams: one line per league below; every team is in the CSV).", "",
              "| source | id | label | parent | tab | type | current | source of icon | flags | proposed | reason |",
              "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        if r["type"] == "team":
            continue
        cells = [r["source"], r["id"], r["label"], r["parent"], r["tabs"], r["type"], f"`{r['current_icon']}`",
                 r["icon_source"], r["flags"].replace(";", " "), f"`{r['proposed_icon']}`", r["reason"]]
        lines.append("| " + " | ".join(str(c).replace("|", "/") for c in cells) + " |")
    lines += ["", "### Teams, by league", "", "| source | league | teams | glyph under the logo | logo pipeline |",
              "|---|---|---|---|---|"]
    leagues = defaultdict(list)
    for r in rows:
        if r["type"] == "team":
            leagues[(r["source"], r["parent"])].append(r)
    for (src, lg), members in sorted(leagues.items()):
        glyphs = ", ".join(sorted({m["current_icon"] for m in members}))
        lines.append(f"| {src} | {lg} | {len(members)} | `{glyphs}` | {members[0]['logo']} |")
    lines += ["", "Surfaces (all rows of a kind): see section 1.7; the CSV has a `surfaces` column per row.", ""]
    OUT_MD.write_text("\n".join(lines))

if __name__ == "__main__":
    rows, _ = audit()
    have = cat_icons()
    bad = normalise(rows, have, _lucide_names())
    propagate(rows)
    for r in rows:
        r["surfaces"] = surfaces(r)
    if bad:
        print("UNKNOWN GLYPHS:", bad)
    dups = remaining_duplicates(rows)
    for d in dups:
        print("STILL SHARED", d)
    before, after = flag_counts(rows), after_flags(rows)
    print("before", before)
    print("after ", after)
    if "--after" in sys.argv:
        # After the fix (phase 4): the state the app now draws, beside the
        # audit's own record, which stays as it was taken.
        OUT_CSV = DOCS / "icon-audit-after.csv"
        write(rows)
        print(len(rows), "rows ->", OUT_CSV)
        if "--sheet" in sys.argv:
            render(sheets(rows), SHEETS / "after")
            print("sheets ->", SHEETS / "after")
        raise SystemExit(0)
    write(rows)
    write_md(rows, before, after)
    print(len(rows), "rows ->", OUT_CSV)
    if "--sheet" in sys.argv:
        render(sheets(rows), SHEETS / "before")
        print("sheets ->", SHEETS / "before")
