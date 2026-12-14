"""Which drawing a followable subject wears in the picker (PROBLEMS.md §895).

The owner, over the News tab of "Pick what you care about": "This still
doesn't feel like a finished product. It looks like a place holder." Every
row drew the same newspaper, because the clients chose a drawing by a word
pattern and nothing on that tab matched one. The plan is
`docs/picker-icons.md`; in short:

- The server chooses, once, for every node it serves (`/api/follow/tree`
  carries `icon` on each entry). The clients draw the name; their own word
  list stays only for a typed topic the tree does not hold.
- A node's drawing is, first that answers: its own name in `NAMED` (every
  heading of both vocabularies, chosen by hand); a word pattern over its
  name, whole words only (`RULES`; on the Sports tab `SPORT_RULES` alone,
  since a team's name is not its subject - "Carolina Hurricanes" is no
  storm); its parent's drawing, walking up (a company draws its industry,
  a country its continent, a team its league); the tab's (`WORLDS`).

So a subject the tree grows tomorrow is drawn the day it appears.
`GLYPHS` is every name the clients can draw (`CAT_ICONS` in
static/index.html, generated into the iPhone's SubjectIcons.swift);
a test holds the two equal. No model, no network.
"""
from __future__ import annotations

import re
from typing import Iterable

#: Every drawing the clients hold. FAM's own (sports, a few subjects) and,
#: since §895, Lucide's (ISC licence, its notice beside `CAT_ICONS`) and
#: six continents drawn for FAM in the same line.
GLYPHS = frozenset("""
anime atom bag ball ballot baseball basketball beauty bike boxing briefcase
camera cap car chart chef chip coin cricket design disco doc film football
gamepad glove golf hearts hockey home horse laptop meme mic news note paddle
palette paw people plane pulse rings rocket rugby shield shirt shoe snow
sparkle star swim tennis thumb tree trophy volleyball
africa americas asia europe oceania mideast
globe handshake scales gavel landmark flag megaphone passport target hand
care bridge siren fingerprint book pencil storm flame mountain pin swords
medal sprout thermo bolt wheat ship building shop alert factory drop sun
umbrella gem pickaxe pill truck tv card wallet receipt pie trend bitcoin
dice fuel apps lock eye phone goggles code cloud chat robot signal dna
search orbit telescope brain leaf wave flask sigma bone shovel scroll
heart ribbon syringe apple dumbbell moon hourglass venus mars baby hospital
access repeat whistle timer swap guitar crown smile headphones hash family
puzzle flower calendar wand tent mask bulb ghost coffee tag gift feather
vote users school church tornado stethoscope microscope
pray castle
sparkles utensils luggage percent plug radiation satellite
""".split())

#: The tab's own drawing: what a node with nothing nearer wears.
WORLDS = {"sports": "trophy", "world": "globe", "tech": "chip", "money": "chart",
          "culture": "palette", "business": "briefcase", "health": "pulse",
          "science": "atom", "local": "pin"}


def norm(label: str) -> str:
    """A name as `NAMED` keys it: lower case, "&" and punctuation gone."""
    text = str(label or "").lower().replace("&", " ").replace("'", "")
    return " ".join(re.findall(r"[a-z0-9]+", text))


#: Every heading of both vocabularies - the seed tree (`category_seed`) and
#: the owner's handoff tree (`docs/fam-categories-handoff/`) - and the
#: subtopics a pattern would draw wrongly or not at all. Keyed by `norm`.
NAMED = {
    # ---- News & politics, World
    "top stories": "news", "news": "news",
    "us politics": "flag", "trump the white house": "flag", "white house": "flag",
    "congress": "landmark", "parliament": "landmark", "government shutdown": "landmark",
    "supreme court the courts": "gavel", "supreme court": "gavel",
    "elections": "vote", "elections and politics": "vote", "national elections": "vote",
    "presidential election": "vote", "local elections": "vote", "polling": "vote",
    "political parties": "users", "state politics": "landmark",
    "issues": "megaphone", "protests": "megaphone",
    "immigration": "passport", "asylum seekers": "passport", "border security": "passport",
    "deportations": "passport", "refugees": "passport",
    "abortion": "pulse", "abortion policy": "pulse",
    "guns": "target", "gun control": "target", "gun violence": "target",
    "civil rights liberties": "hand", "civil rights": "hand", "human rights": "hand",
    "free speech": "megaphone", "lgbtq rights": "hand", "womens rights": "hand",
    "housing homelessness": "home", "homelessness": "home", "urban housing": "home",
    "welfare benefits": "care", "welfare programs": "care",
    "infrastructure transit": "bridge", "infrastructure": "bridge",
    "roads and bridges": "bridge", "water systems": "drop", "public transport": "bridge",
    "crime justice": "siren", "crime and justice": "siren", "trials sentencing": "gavel",
    "criminal trials": "gavel", "policing prisons": "siren", "policing": "siren",
    "prisons": "siren", "fraud organized crime": "fingerprint", "fraud": "fingerprint",
    "organized crime": "fingerprint", "cybercrime": "lock", "sexual abuse": "hand",
    "true crime": "fingerprint",
    "education": "school", "education policy": "school", "k 12 schools": "pencil",
    "local schools": "pencil", "school board": "pencil", "school safety": "pencil",
    "standardized testing": "pencil", "teachers": "pencil", "higher education": "cap",
    "weather disasters": "storm", "natural disasters": "storm", "weather storms": "storm",
    "disaster relief": "care", "floods": "drop", "wildfires": "flame",
    "earthquakes volcanoes": "mountain", "extreme weather": "tornado",
    "local news": "pin", "local events": "calendar", "power outage": "plug",
    "town council": "landmark", "zoning": "building",
    "world": "globe", "wars conflicts": "swords", "geopolitical conflict": "swords",
    "diplomacy foreign policy": "handshake", "diplomacy": "handshake",
    "foreign policy": "handshake", "united nations": "globe",
    "international organizations": "globe", "international law": "gavel",
    "war crimes": "scales", "military defense": "medal", "military": "medal",
    "defense spending": "medal", "nato": "shield", "nuclear weapons": "radiation",
    "security terrorism": "shield", "terrorism": "shield",
    "global development human rights": "care", "global development": "sprout",
    "foreign aid": "care", "global poverty": "care", "humanitarian aid": "care",
    "europe": "europe", "middle east": "mideast", "asia": "asia", "americas": "americas",
    "latin america": "americas", "africa": "africa", "australia pacific": "oceania",
    "ukraine war": "swords", "ukraine": "swords", "israel gaza": "mideast",
    "china taiwan": "asia", "taiwan": "asia",
    "climate policy": "thermo", "climate agreements": "thermo", "carbon emissions": "thermo",
    "energy security": "bolt", "oil supply": "fuel", "power grid": "plug",
    "food supply": "wheat", "social policy": "users", "drug policy": "pill",
    "trade policy": "ship", "sanctions": "ship", "tariffs": "ship",
    "urban policy": "building",
    # ---- Business
    "corporate news": "building", "earnings reports": "chart",
    "leadership governance": "users", "mergers acquisitions": "handshake",
    "layoffs restructuring": "briefcase", "startups venture capital": "rocket",
    "startups": "rocket", "venture capital": "rocket", "founder stories": "rocket",
    "small business": "shop", "local business": "pin", "work labor": "briefcase",
    "labour market": "briefcase", "unions strikes": "megaphone", "labor strikes": "megaphone",
    "labor unions": "megaphone", "minimum wage": "coin", "remote work": "laptop",
    "workplace trends": "laptop", "consumer protection recalls": "alert",
    "car recalls": "alert", "nonprofits philanthropy": "care", "nonprofit sector": "care",
    "charity fundraising": "care", "philanthropy": "care", "industries": "factory",
    "advertising marketing": "megaphone", "advertising": "megaphone", "marketing": "megaphone",
    "agriculture food supply": "wheat", "agriculture": "wheat", "farming": "wheat",
    "farm subsidies": "wheat", "airlines aviation": "plane", "airlines": "plane",
    "autos": "car", "automotive industry": "car", "electric vehicles": "plug",
    "self driving cars": "car", "defense industry": "shield", "defense contractors": "shield",
    "energy": "bolt", "energy business": "bolt", "oil gas": "fuel", "oil companies": "fuel",
    "renewable energy": "sun", "nuclear energy": "radiation",
    "power grid utilities": "plug", "electricity grids": "plug",
    "food restaurant industry": "utensils", "food industry": "utensils",
    "fast food": "utensils", "restaurant chains": "utensils",
    "insurance": "umbrella", "insurance industry": "umbrella", "manufacturing": "factory",
    "factory jobs": "factory", "media journalism": "news", "news media": "news",
    "journalism": "news", "local newspapers": "news", "press freedom": "megaphone",
    "mining critical minerals": "pickaxe", "pharma biotech": "pill",
    "pharmaceutical industry": "pill", "drug pricing": "pill",
    "retail e commerce": "bag", "retail business": "bag", "ecommerce": "bag",
    "luxury goods": "gem", "shipping supply chains": "ship", "logistics": "truck",
    "shipping industry": "ship", "trucking": "truck", "commercial real estate": "building",
    "office space": "building", "corporate governance": "users", "corporate scandals": "alert",
    "executive pay": "coin", "shareholder activism": "users", "corporate strategy": "target",
    "corporate layoffs": "briefcase", "pricing strategy": "tag",
    "streaming business": "tv", "tourism industry": "luggage", "cruise industry": "ship",
    "hotels": "luggage", "space industry": "rocket", "health industry": "hospital",
    # ---- Money
    "markets": "chart", "stock market": "chart", "global markets currencies": "coin",
    "currency markets": "coin", "bonds credit": "receipt", "bond market": "receipt",
    "commodities": "gem", "commodity prices": "gem", "gold price": "gem", "oil price": "fuel",
    "food prices": "wheat", "crypto": "bitcoin", "digital currency": "bitcoin",
    "prediction markets": "dice", "investing": "pie", "index funds": "pie",
    "ipos": "chart", "earnings season": "chart", "market volatility": "chart",
    "economy": "trend", "economic growth": "trend", "recession": "trend",
    "inflation prices": "percent", "inflation": "percent", "jobs wages": "briefcase",
    "jobs report": "briefcase", "unemployment": "briefcase",
    "the fed interest rates": "landmark", "federal reserve": "landmark",
    "central banks": "landmark", "interest rates": "percent",
    "federal budget debt": "receipt", "national debt": "receipt",
    "trade tariffs": "ship", "banking fintech": "card", "banking": "card",
    "bank failures": "card", "credit cards": "card", "digital banking": "card",
    "personal finance": "wallet", "budgeting": "wallet", "retirement social security": "wallet",
    "retirement saving": "wallet", "credit debt": "card", "credit scores": "card",
    "household debt": "card", "student loans": "cap",
    "real estate housing": "home", "housing market": "home", "house prices": "home",
    "mortgage rates": "home", "rental market": "home",
    "taxes": "receipt", "taxation": "receipt", "wealth inequality": "scales",
    "billionaires": "gem", "consumer spending": "bag",
    # ---- Tech
    "tech": "chip", "artificial intelligence": "sparkles", "ai models chatbots": "chat",
    "chatbots": "chat", "language models": "sparkles", "ai data centers": "apps",
    "data centers": "apps", "ai companies": "sparkles", "machine learning": "sparkles",
    "deepfakes": "eye", "image generation": "sparkles", "tech regulation": "gavel",
    "autonomous vehicles": "car",
    "big tech": "apps", "tech antitrust": "gavel", "tech earnings": "chart",
    "semiconductors": "chip", "chip export controls": "chip", "chip manufacturing": "chip",
    "semiconductor manufacturing": "chip", "cybersecurity": "lock",
    "privacy surveillance": "eye", "data privacy": "eye", "surveillance technology": "eye",
    "gadgets": "phone", "consumer hardware": "phone", "smartphones": "phone",
    "computers": "laptop", "laptops": "laptop", "smart home": "home",
    "wearables vr": "goggles", "wearables": "goggles", "virtual reality": "goggles",
    "software": "code", "software business": "code", "cloud computing": "cloud",
    "programming developer tools": "code", "programming": "code", "open source": "code",
    "social media": "chat", "social platforms": "chat", "content moderation": "chat",
    "creator economy": "chat", "tech policy regulation": "gavel",
    "robotics automation": "robot", "robotics": "robot", "drones": "robot",
    "quantum computing": "atom", "telecom internet": "signal", "telecommunications": "signal",
    "broadband": "signal", "mobile networks": "signal", "satellite internet": "satellite",
    "search engines": "search", "biotechnology": "dna", "gene editing": "dna",
    "space technology": "rocket", "reusable rockets": "rocket",
    # ---- Science
    "science": "atom", "space": "orbit", "space science": "orbit",
    "missions launches": "rocket", "major missions": "rocket", "space agencies": "rocket",
    "astronomy": "telescope", "telescopes": "telescope", "biology": "dna",
    "genetics evolution": "dna", "genetics": "dna", "evolutionary biology": "dna",
    "neuroscience": "brain", "animals wildlife": "paw", "wildlife": "paw",
    "climate environment": "leaf", "climate change": "thermo", "climate science": "thermo",
    "environment conservation": "leaf", "environmental protection": "leaf",
    "conservation": "leaf", "earth oceans": "wave", "earth science": "mountain",
    "ocean science": "wave", "marine life": "wave", "physics": "atom",
    "chemistry materials": "flask", "materials science": "flask", "mathematics": "sigma",
    "dinosaurs fossils": "bone", "paleontology": "bone", "dinosaurs": "bone",
    "psychology": "brain", "archaeology": "shovel", "ancient egypt": "shovel",
    "nobel prizes": "medal", "research funding": "microscope", "research labs": "microscope",
    "medical research": "microscope",
    # ---- Health
    "health": "pulse", "conditions diseases": "stethoscope", "medicine": "stethoscope",
    "heart health": "heart", "cancer": "ribbon", "cancer research": "ribbon",
    "dementia brain health": "brain", "diabetes obesity": "drop",
    "infectious diseases vaccines": "syringe", "infectious disease": "syringe",
    "vaccines": "syringe", "autoimmune conditions": "shield",
    "mental health": "brain", "anxiety depression stress": "brain",
    "adhd focus": "brain", "addiction recovery": "sprout", "addiction": "sprout",
    "wellness": "heart", "nutrition diet": "apple", "nutrition": "apple",
    "fitness exercise": "dumbbell", "exercise science": "dumbbell", "sleep": "moon",
    "sleep quality": "moon", "aging longevity": "hourglass", "ageing": "hourglass",
    "longevity research": "hourglass", "womens health": "venus", "mens health": "mars",
    "childrens health": "baby", "child health": "baby", "pediatrics": "baby",
    "healthcare policy": "hospital", "healthcare system": "hospital",
    "medicare medicaid": "hospital", "medicare": "hospital", "medicaid": "hospital",
    "health insurance costs": "umbrella", "health insurance": "umbrella",
    "health insurers": "umbrella", "public health": "users",
    "medical research treatments": "microscope", "clinical trials": "microscope",
    "prescription drugs": "pill", "drug approvals": "pill", "weight loss drugs": "pill",
    "disability": "access", "accessibility": "access", "habit formation": "repeat",
    "hospitals health systems": "hospital", "hospitals": "hospital",
    "pharmacies pbms": "pill", "medical devices": "stethoscope", "digital health": "phone",
    # ---- Sports
    "sports": "trophy", "nfl": "football", "nba": "basketball", "wnba": "basketball",
    "mlb": "baseball", "nhl": "hockey", "college sports": "cap", "soccer": "ball",
    "golf": "golf", "tennis": "tennis", "motorsport": "car", "combat sports": "boxing",
    "olympics": "rings", "olympic sport": "rings", "winter sports": "snow",
    "track field": "shoe", "track and field": "shoe", "cricket": "cricket", "rugby": "rugby",
    "cycling": "bike", "horse racing": "horse", "pickleball": "paddle",
    "sports betting": "dice", "fantasy sports": "trophy", "sports business": "briefcase",
    "american football": "football", "athletic training": "dumbbell",
    "baseball": "baseball", "basketball": "basketball", "high school sports": "whistle",
    "ice hockey": "hockey", "salary cap": "coin", "sports media": "mic",
    "swimming": "swim", "team ownership": "briefcase", "trade deadline": "swap",
    "volleyball": "volleyball", "world record": "timer", "conferences": "cap",
    # ---- Entertainment, Lifestyle, Arts & culture
    "entertainment": "film", "movies": "film", "film": "film", "tv streaming": "tv",
    "television": "tv", "streaming shows": "tv", "music": "note", "music industry": "note",
    "pop k pop": "mic", "rock metal": "guitar", "country": "guitar", "country music": "guitar",
    "hip hop": "mic", "classical jazz": "note", "celebrities": "star", "celebrity": "star",
    "royals": "crown", "royal family": "crown", "video games": "gamepad",
    "anime comics": "anime", "comedy": "smile", "podcasts": "headphones",
    "pop culture trends": "hash", "internet trends": "hash", "awards shows": "trophy",
    "awards season": "trophy",
    "lifestyle": "heart", "food drink": "utensils", "food culture": "utensils",
    "cooking recipes": "chef", "cooking": "chef", "restaurants dining": "utensils",
    "wine beer coffee": "coffee", "travel": "luggage", "national parks": "mountain",
    "hotels cruises": "luggage", "home garden": "flower", "home and garden": "flower",
    "gardening": "flower", "home improvement design": "home", "family parenting": "family",
    "family life": "family", "parenting": "family", "relationships": "hearts",
    "fashion beauty": "shirt", "fashion": "shirt", "pets": "paw",
    "hobbies games": "puzzle", "hobbies": "puzzle", "outdoors": "tent",
    "outdoor recreation": "tent", "cars driving": "car", "shopping deals": "tag",
    "holidays traditions": "gift",
    "arts culture": "palette", "art design": "palette", "art world": "palette",
    "books": "book", "theater dance": "mask", "performing arts": "mask",
    "history": "scroll", "american history": "scroll",
    "world wars military history": "medal", "military history": "medal",
    "ancient history archaeology": "shovel", "ancient history": "shovel",
    "religion": "pray", "philosophy": "bulb", "myths mysteries": "wand",
    "mythology": "castle", "magic": "wand", "indigenous cultures": "feather",
    "unexplained mysteries": "ghost", "paranormal": "ghost", "languages": "chat",
}

#: Word patterns over a name, first match wins, whole words only. A sport's
#: patterns are also all a Sports-tab name is read by.
SPORT_RULES = (
    (r"baseball|mlb|world series", "baseball"),
    (r"basketball|nba|wnba|euroleague|march madness|draft prospects?", "basketball"),
    (r"hockey|nhl|stanley cup", "hockey"),
    (r"golf|pga|masters|major championship", "golf"),
    (r"tennis|australian open|french open|roland garros|wimbledon|us open|atp|wta", "tennis"),
    (r"cricket|indian premier league|ipl", "cricket"),
    (r"rugby|six nations", "rugby"),
    (r"fantasy sports|fantasy football|fantasy baseball|fantasy basketball", "trophy"),
    (r"american football|nfl|super bowl|quarterbacks?|college football", "football"),
    (r"soccer|football|premier league|la liga|bundesliga|serie a|ligue 1|"
     r"champions league|mls|major league soccer|world cup|uefa|transfer window", "ball"),
    (r"boxing|combat|martial arts|ufc|mma|wrestling", "boxing"),
    (r"cycling|tour de france", "bike"),
    (r"horse racing|kentucky derby|equestrian", "horse"),
    (r"olympics?|paralympics", "rings"),
    (r"swimming|diving", "swim"),
    (r"track and field|marathons?|running", "shoe"),
    (r"volleyball", "volleyball"),
    (r"pickleball|paddle", "paddle"),
    (r"skiing|snowboarding|winter sports?|figure skating|skating", "snow"),
    (r"motorsports?|formula one|formula 1|f1|nascar|indycar", "car"),
    (r"college|ncaa", "cap"),
    (r"betting|odds", "dice"),
    (r"injur\w*|athletic training", "pulse"),
    (r"sports media|broadcasting", "mic"),
    (r"ownership|franchise|stadiums?|contracts?|salary", "briefcase"),
)

RULES = SPORT_RULES + (
    (r"weather|forecast", "storm"),
    (r"hurricanes?|storms?|tornado\w*", "storm"),
    (r"wildfires?|fires?", "flame"),
    (r"earthquakes?|volcano\w*", "mountain"),
    (r"films?|movies?|cinema|box office|hollywood|documentar\w+", "film"),
    (r"music|songs?|albums?|concerts?|touring", "note"),
    (r"books?|novels?|poetry|publishing|comics", "book"),
    (r"food|cook\w*|chefs?|recipes?", "chef"),
    (r"restaurants?|dining", "utensils"),
    (r"wine|beer|coffee|tea", "coffee"),
    (r"nasa|space|rockets?|launch\w*", "rocket"),
    (r"artificial intelligence|ai|chatbots?", "sparkles"),
    (r"chips?|semiconductors?", "chip"),
    (r"software|cloud", "code"),
    (r"games?|gaming|esports|consoles?", "gamepad"),
    (r"stocks?|markets?|shares|earnings", "chart"),
    (r"econom\w+|gdp", "trend"),
    (r"banks?|banking", "card"),
    (r"crypto\w*|bitcoin", "bitcoin"),
    (r"elections?|votes?|voting|ballots?", "vote"),
    (r"politics|political|government", "landmark"),
    (r"courts?|trials?|lawsuits?|judges?", "gavel"),
    (r"crime|police|policing", "siren"),
    (r"war|wars|conflict|invasion", "swords"),
    (r"military|army|navy", "medal"),
    (r"health|medic\w*|hospitals?|clinics?", "stethoscope"),
    (r"mental|anxiety|depression|therapy", "brain"),
    (r"vaccines?|virus\w*|flu|pandemics?|covid|measles", "syringe"),
    (r"drugs?|pharma\w*", "pill"),
    (r"travel|tourism|airports?", "luggage"),
    (r"airlines?|flights?|aviation", "plane"),
    (r"real estate|housing|homes?|mortgages?", "home"),
    (r"cars?|vehicles?|autos?|motors?", "car"),
    (r"pets?|dogs?|cats?|animals?|wildlife|birds?|insects?", "paw"),
    (r"climate|carbon|emissions", "thermo"),
    (r"environment\w*|pollution|recycling|forests?|deforestation", "leaf"),
    (r"oceans?|seas?|marine", "wave"),
    (r"energy|electricity|power", "bolt"),
    (r"oil|gas|petroleum", "fuel"),
    (r"solar|renewables?|wind", "sun"),
    (r"nuclear", "radiation"),
    (r"insurance|insurers?", "umbrella"),
    (r"schools?|education|teachers?|students?", "school"),
    (r"universit\w+|college", "cap"),
    (r"christianity|christians?|church|catholic\w*|pope", "church"),
    (r"religion|religious|faith", "pray"),
    (r"fashion|clothing|streetwear", "shirt"),
    (r"beauty|cosmetics|makeup", "beauty"),
    (r"photography|cameras?", "camera"),
    (r"art|arts|museums?|design|architecture", "palette"),
    (r"theatre|theater|dance|opera|circus", "mask"),
    (r"comedy|comedians?", "smile"),
    (r"podcasts?|radio", "headphones"),
    (r"television|tv|streaming|sitcoms?", "tv"),
    (r"history|historical", "scroll"),
    (r"local", "pin"),
)

_SPORT = tuple((re.compile(r"\b(?:" + p + r")\b"), g) for p, g in SPORT_RULES)
_ALL = tuple((re.compile(r"\b(?:" + p + r")\b"), g) for p, g in RULES)


def _own(label: str, world: str) -> str:
    """The drawing a name earns by itself, or ""."""
    key = norm(label)
    if key in NAMED:
        return NAMED[key]
    text = f" {key} "
    for pattern, glyph in (_SPORT if world == "sports" else _ALL):
        if pattern.search(text):
            return glyph
    return ""


def icon_for(label: str, parents: Iterable[str] = (), world: str = "") -> str:
    """The drawing for `label`: its own, else the nearest parent's (`parents`
    nearest first), else the tab's. Always a name in `GLYPHS`."""
    for name in (label, *parents):
        glyph = _own(name, world)
        if glyph:
            return glyph
    return WORLDS.get(world, "news")


def dress_follow_tree(tree: dict) -> dict:
    """`/api/follow/tree` with `icon` on every subtopic and every entry under
    one. An entry under a league (`under`) reads its league first, then its
    subtopic. A new dict: the tree is memoised and shared."""
    if not tree:
        return tree
    worlds = []
    for world in tree.get("worlds") or ():
        wid = world.get("id", "")
        subs = []
        for sub in world.get("subtopics") or ():
            label = sub.get("label", "")
            own = icon_for(label, (), wid)
            # `more` lists a level before the one under it, so a parent named
            # by `under` already has its drawing when its children come.
            drawn = {norm(label): own}
            more = []
            for m in sub.get("more") or ():
                name = m.get("label", "")
                glyph = _own(name, wid)
                if not glyph and m.get("under"):
                    glyph = drawn.get(norm(m["under"])) or _own(m["under"], wid)
                glyph = glyph or own
                drawn.setdefault(norm(name), glyph)
                more.append({**m, "icon": glyph})
            subs.append({**sub, "icon": own, "more": more})
        worlds.append({**world, "subtopics": subs})
    return {**tree, "worlds": worlds}
