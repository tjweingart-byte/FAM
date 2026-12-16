"""Which drawing a followable subject wears in the picker (PROBLEMS.md §896).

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
#: since §896, Lucide's (ISC licence, its notice beside `CAT_ICONS`) and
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
activity award axe badge badge-check ban banknote battery-charging
battery-low bed beef beer bell biohazard bird bomb
book-open-text bot-message-square brain-circuit briefcase-business brush bug cake calculator
candlestick-chart car-front cctv chart-bar circle-dashed circle-dot clapperboard clipboard
clipboard-check clipboard-list cloud-rain cog coins compass concierge-bell croissant
cross crosshair disc-3 door-closed drone drum egg fence
ferris-wheel file-lock file-signature fishing-rod flag-triangle-right footprints frown gauge
git-branch guitar-electric hamburger hand-coins hand-fist hand-helping helicopter history
house house-plus image joystick key languages layers lock-keyhole
map mic-vocal milk monitor monitor-smartphone motorbike mountain-snow music-2
music-3 music-4 navigation network newspaper package pen-line pen-tool
person-standing piano piggy-bank pill-bottle podcast presentation printer pyramid
rabbit rainbow salad satellite-dish scissors server shield-alert shield-check
shield-plus ship-cargo shopping-cart skull snowflake sofa spray-can tent-tree
theater ticket tractor trending-down tv-minimal-play user user-minus user-round
user-search user-star video watch wifi wine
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
#:
#: This is the one place a category's drawing is chosen (the onboarding
#: catalogue's `topics.INTEREST_CATALOGUE` icons, the door's tree icons and
#: both clients read it). Every category and subtopic of the fixed tree is
#: named here; `tests/test_icon_assignments.py` fails otherwise. How a
#: drawing is chosen (docs/icon-audit.md, the audit plan's section 6):
#:   1. Recognition: someone guesses the category from the glyph alone, at
#:      chip size, with no label.
#:   2. The literal object over a metaphor (a chip for Technology).
#:   3. "X & Y": a glyph that covers both, or the more recognisable half,
#:      never one that suggests only the lesser half.
#:   4. Siblings differ: two headings on one tab, or two subtopics under one
#:      heading, never share a glyph (the test's commented allowlist aside).
#:   5. Sports: each sport its own equipment; leagues and teams wear their
#:      logo, and under a missing logo the sport's glyph, never the grid.
#:   6. Fallback: this name -> the entity's logo -> its parent's drawing.
#:      `news` (the card) and `apps` (the grid) are never a fixed node's.
#: Style is frozen: only which glyph a name points to changes, never how a
#: glyph is drawn; new glyphs come from Lucide, beside `CAT_ICONS`.
NAMED = {
    # ---- News & politics, World
    "top stories": "newspaper", "news": "news",
    "us politics": "flag", "trump the white house": "house", "white house": "house",
    "congress": "landmark", "parliament": "building", "government shutdown": "lock-keyhole",
    "supreme court the courts": "gavel", "supreme court": "gavel",
    "elections": "vote", "elections and politics": "vote", "national elections": "vote",
    "presidential election": "vote", "local elections": "vote", "polling": "chart-bar",
    "political parties": "users", "state politics": "map",
    "issues": "megaphone", "protests": "megaphone",
    "immigration": "passport", "asylum seekers": "hand", "border security": "fence",
    "deportations": "plane", "refugees": "tent",
    "abortion": "pulse", "abortion policy": "pulse",
    "guns": "target", "gun control": "target", "gun violence": "target",
    "civil rights liberties": "hand", "civil rights": "scales", "human rights": "hand",
    "free speech": "megaphone", "lgbtq rights": "rainbow", "womens rights": "venus",
    "housing homelessness": "home", "homelessness": "care", "urban housing": "home",
    "welfare benefits": "care", "welfare programs": "care",
    "infrastructure transit": "bridge", "infrastructure": "bridge",
    "roads and bridges": "bridge", "water systems": "drop", "public transport": "bridge",
    "crime justice": "siren", "crime and justice": "siren", "trials sentencing": "scales",
    "criminal trials": "gavel", "policing prisons": "badge", "policing": "badge",
    "prisons": "door-closed", "fraud organized crime": "fingerprint", "fraud": "fingerprint",
    "organized crime": "skull", "cybercrime": "lock", "sexual abuse": "hand",
    "true crime": "search",
    "education": "school", "education policy": "gavel", "k 12 schools": "pencil",
    "local schools": "school", "school board": "users", "school safety": "shield-check",
    "standardized testing": "clipboard-check", "teachers": "pencil", "higher education": "cap",
    "weather disasters": "storm", "natural disasters": "storm", "weather storms": "cloud-rain",
    "disaster relief": "care", "floods": "drop", "wildfires": "flame",
    "earthquakes volcanoes": "mountain", "extreme weather": "tornado",
    "local news": "pin", "local events": "calendar", "power outage": "plug",
    "town council": "landmark", "zoning": "building",
    "world": "globe", "wars conflicts": "swords", "geopolitical conflict": "swords",
    "diplomacy foreign policy": "handshake", "diplomacy": "handshake",
    "foreign policy": "compass", "united nations": "globe",
    "international organizations": "globe", "international law": "gavel",
    "war crimes": "scales", "military defense": "medal", "military": "medal",
    "defense spending": "coins", "nato": "shield", "nuclear weapons": "radiation",
    "security terrorism": "shield", "terrorism": "shield",
    "global development human rights": "care", "global development": "sprout",
    "foreign aid": "hand-coins", "global poverty": "hand-helping", "humanitarian aid": "care",
    "europe": "europe", "middle east": "mideast", "asia": "asia", "americas": "americas",
    "latin america": "americas", "africa": "africa", "australia pacific": "oceania",
    "ukraine war": "swords", "ukraine": "swords", "israel gaza": "mideast",
    "china taiwan": "asia", "taiwan": "asia",
    "climate policy": "thermo", "climate agreements": "handshake", "carbon emissions": "thermo",
    "energy security": "bolt", "oil supply": "fuel", "power grid": "plug",
    "food supply": "wheat", "social policy": "users", "drug policy": "pill",
    "trade policy": "ship", "sanctions": "ban", "tariffs": "percent",
    "urban policy": "building",
    # ---- Business
    "corporate news": "building", "earnings reports": "chart",
    "leadership governance": "users", "mergers acquisitions": "handshake",
    "layoffs restructuring": "user-minus", "startups venture capital": "rocket",
    "startups": "rocket", "venture capital": "hand-coins", "founder stories": "bulb",
    "small business": "shop", "local business": "pin", "work labor": "briefcase",
    "labour market": "briefcase", "unions strikes": "megaphone", "labor strikes": "megaphone",
    "labor unions": "users", "minimum wage": "coins", "remote work": "laptop",
    "workplace trends": "laptop", "consumer protection recalls": "alert",
    "car recalls": "alert", "nonprofits philanthropy": "care", "nonprofit sector": "care",
    "charity fundraising": "gift", "philanthropy": "care", "industries": "factory",
    "advertising marketing": "megaphone", "advertising": "megaphone", "marketing": "presentation",
    "agriculture food supply": "wheat", "agriculture": "wheat", "farming": "tractor",
    "farm subsidies": "coins", "airlines aviation": "plane", "airlines": "plane",
    "autos": "car", "automotive industry": "car", "electric vehicles": "battery-charging",
    "self driving cars": "navigation", "defense industry": "shield", "defense contractors": "crosshair",
    "energy": "bolt", "energy business": "bolt", "oil gas": "fuel", "oil companies": "fuel",
    "renewable energy": "sun", "nuclear energy": "radiation",
    "power grid utilities": "plug", "electricity grids": "plug",
    "food restaurant industry": "utensils", "food industry": "utensils",
    "fast food": "hamburger", "restaurant chains": "shop",
    "insurance": "umbrella", "insurance industry": "umbrella", "manufacturing": "cog",
    "factory jobs": "factory", "media journalism": "newspaper", "news media": "newspaper",
    "journalism": "pen-line", "local newspapers": "newspaper", "press freedom": "megaphone",
    "mining critical minerals": "pickaxe", "pharma biotech": "pill",
    "pharmaceutical industry": "pill", "drug pricing": "tag",
    "retail e commerce": "bag", "retail business": "bag", "ecommerce": "shopping-cart",
    "luxury goods": "gem", "shipping supply chains": "ship", "logistics": "truck",
    "shipping industry": "ship", "trucking": "truck", "commercial real estate": "building",
    "office space": "building", "corporate governance": "users", "corporate scandals": "alert",
    "executive pay": "coins", "shareholder activism": "megaphone", "corporate strategy": "target",
    "corporate layoffs": "user-minus", "pricing strategy": "tag",
    "streaming business": "tv", "tourism industry": "luggage", "cruise industry": "ship",
    "hotels": "bed", "space industry": "rocket", "health industry": "hospital",
    # ---- Money
    "markets": "chart", "stock market": "candlestick-chart", "global markets currencies": "banknote",
    "currency markets": "banknote", "bonds credit": "receipt", "bond market": "receipt",
    "commodities": "package", "commodity prices": "package", "gold price": "gem", "oil price": "fuel",
    "food prices": "wheat", "crypto": "bitcoin", "digital currency": "coins",
    "prediction markets": "dice", "investing": "pie", "index funds": "pie",
    "ipos": "bell", "earnings season": "calendar", "market volatility": "activity",
    "economy": "trend", "economic growth": "trend", "recession": "trending-down",
    "inflation prices": "percent", "inflation": "tag", "jobs wages": "briefcase",
    "jobs report": "clipboard-list", "unemployment": "briefcase",
    "the fed interest rates": "landmark", "federal reserve": "landmark",
    "central banks": "landmark", "interest rates": "percent",
    "federal budget debt": "receipt", "national debt": "receipt",
    "trade tariffs": "ship", "banking fintech": "card", "banking": "card",
    "bank failures": "alert", "credit cards": "card", "digital banking": "phone",
    "personal finance": "wallet", "budgeting": "calculator", "retirement social security": "piggy-bank",
    "retirement saving": "piggy-bank", "credit debt": "card", "credit scores": "gauge",
    "household debt": "receipt", "student loans": "cap",
    "real estate housing": "home", "housing market": "home", "house prices": "house-plus",
    "mortgage rates": "percent", "rental market": "key",
    "taxes": "receipt", "taxation": "receipt", "wealth inequality": "scales",
    "billionaires": "crown", "consumer spending": "bag",
    # ---- Tech
    "tech": "chip", "artificial intelligence": "sparkles", "ai models chatbots": "chat",
    "chatbots": "chat", "language models": "bot-message-square", "ai data centers": "server",
    "data centers": "server", "ai companies": "building", "machine learning": "brain-circuit",
    "deepfakes": "eye", "image generation": "image", "tech regulation": "gavel",
    "autonomous vehicles": "navigation",
    "big tech": "monitor-smartphone", "tech antitrust": "gavel", "tech earnings": "chart",
    "semiconductors": "chip", "chip export controls": "ship-cargo", "chip manufacturing": "factory",
    "semiconductor manufacturing": "factory", "cybersecurity": "lock",
    "privacy surveillance": "eye", "data privacy": "eye", "surveillance technology": "cctv",
    "gadgets": "phone", "consumer hardware": "phone", "smartphones": "phone",
    "computers": "laptop", "laptops": "laptop", "smart home": "home",
    "wearables vr": "goggles", "wearables": "watch", "virtual reality": "goggles",
    "software": "code", "software business": "code", "cloud computing": "cloud",
    "programming developer tools": "code", "programming": "code", "open source": "git-branch",
    "social media": "chat", "social platforms": "chat", "content moderation": "shield-check",
    "creator economy": "video", "tech policy regulation": "gavel",
    "robotics automation": "robot", "robotics": "robot", "drones": "drone",
    "quantum computing": "atom", "telecom internet": "signal", "telecommunications": "signal",
    "broadband": "wifi", "mobile networks": "signal", "satellite internet": "satellite",
    "search engines": "search", "biotechnology": "dna", "gene editing": "scissors",
    "space technology": "satellite", "reusable rockets": "rocket",
    # ---- Science
    "science": "atom", "space": "orbit", "space science": "orbit",
    "missions launches": "rocket", "major missions": "flag", "space agencies": "satellite-dish",
    "astronomy": "telescope", "telescopes": "telescope", "biology": "dna",
    "genetics evolution": "dna", "genetics": "dna", "evolutionary biology": "bird",
    "neuroscience": "brain", "animals wildlife": "paw", "wildlife": "paw",
    "climate environment": "leaf", "climate change": "thermo", "climate science": "thermo",
    "environment conservation": "leaf", "environmental protection": "leaf",
    "conservation": "leaf", "earth oceans": "wave", "earth science": "mountain",
    "ocean science": "wave", "marine life": "wave", "physics": "atom",
    "chemistry materials": "flask", "materials science": "flask", "mathematics": "sigma",
    "dinosaurs fossils": "bone", "paleontology": "bone", "dinosaurs": "bone",
    "psychology": "brain", "archaeology": "shovel", "ancient egypt": "pyramid",
    "nobel prizes": "medal", "research funding": "microscope", "research labs": "microscope",
    "medical research": "microscope",
    # ---- Health
    "health": "pulse", "conditions diseases": "stethoscope", "medicine": "stethoscope",
    "heart health": "heart", "cancer": "ribbon", "cancer research": "ribbon",
    "dementia brain health": "brain", "diabetes obesity": "drop",
    "infectious diseases vaccines": "syringe", "infectious disease": "bug",
    "vaccines": "syringe", "autoimmune conditions": "shield",
    "mental health": "brain", "anxiety depression stress": "cloud-rain",
    "adhd focus": "bolt", "addiction recovery": "sprout", "addiction": "sprout",
    "wellness": "heart", "nutrition diet": "apple", "nutrition": "apple",
    "fitness exercise": "dumbbell", "exercise science": "dumbbell", "sleep": "moon",
    "sleep quality": "moon", "aging longevity": "hourglass", "ageing": "hourglass",
    "longevity research": "microscope", "womens health": "venus", "mens health": "mars",
    "childrens health": "baby", "child health": "baby", "pediatrics": "stethoscope",
    "healthcare policy": "landmark", "healthcare system": "hospital",
    "medicare medicaid": "hospital", "medicare": "passport", "medicaid": "passport",
    "health insurance costs": "umbrella", "health insurance": "umbrella",
    "health insurers": "umbrella", "public health": "users",
    "medical research treatments": "microscope", "clinical trials": "flask",
    "prescription drugs": "pill", "drug approvals": "badge-check", "weight loss drugs": "syringe",
    "disability": "access", "accessibility": "access", "habit formation": "repeat",
    "hospitals health systems": "hospital", "hospitals": "hospital",
    "pharmacies pbms": "pill", "medical devices": "activity", "digital health": "phone",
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
    "ice hockey": "hockey", "salary cap": "coins", "sports media": "mic",
    "swimming": "swim", "team ownership": "briefcase", "trade deadline": "swap",
    "volleyball": "volleyball", "world record": "timer", "conferences": "network",
    # ---- Entertainment, Lifestyle, Arts & culture
    "entertainment": "film", "movies": "film", "film": "film", "tv streaming": "tv",
    "television": "tv", "streaming shows": "tv-minimal-play", "music": "note", "music industry": "note",
    "pop k pop": "mic-vocal", "rock metal": "guitar-electric", "country": "guitar", "country music": "guitar",
    "hip hop": "mic", "classical jazz": "piano", "celebrities": "star", "celebrity": "star",
    "royals": "crown", "royal family": "crown", "video games": "gamepad",
    "anime comics": "anime", "comedy": "smile", "podcasts": "podcast",
    "pop culture trends": "hash", "internet trends": "hash", "awards shows": "trophy",
    "awards season": "trophy",
    "lifestyle": "heart", "food drink": "chef", "food culture": "utensils",
    "cooking recipes": "book", "cooking": "chef", "restaurants dining": "utensils",
    "wine beer coffee": "coffee", "travel": "luggage", "national parks": "mountain",
    "hotels cruises": "bed", "home garden": "flower", "home and garden": "flower",
    "gardening": "sprout", "home improvement design": "home", "family parenting": "family",
    "family life": "family", "parenting": "family", "relationships": "hearts",
    "fashion beauty": "shirt", "fashion": "shirt", "pets": "paw",
    "hobbies games": "puzzle", "hobbies": "puzzle", "outdoors": "tent",
    "outdoor recreation": "tent", "cars driving": "car", "shopping deals": "tag",
    "holidays traditions": "gift",
    "arts culture": "palette", "art design": "pen-tool", "art world": "palette",
    "books": "book", "theater dance": "mask", "performing arts": "mask",
    "history": "scroll", "american history": "flag",
    "world wars military history": "medal", "military history": "medal",
    "ancient history archaeology": "shovel", "ancient history": "shovel",
    "religion": "pray", "philosophy": "bulb", "myths mysteries": "wand",
    "mythology": "castle", "magic": "wand", "indigenous cultures": "feather",
    "unexplained mysteries": "ghost", "paranormal": "ghost", "languages": "languages",
    # Every other heading and subtopic of both trees and the onboarding
    # catalogue, given its own drawing by the category audit (docs/icon-audit.md).
    "adhd": "bolt", "african history": "africa", "air travel": "luggage",
    "alcohol": "wine", "animal behavior": "paw", "animation": "clapperboard",
    "anime": "anime", "antibiotics": "pill-bottle", "anxiety": "frown",
    "architecture": "building", "art": "palette", "asian history": "asia",
    "asteroids": "circle-dot", "aviation safety": "shield-check", "baking": "croissant",
    "ballet": "footprints", "beauty": "beauty", "beauty industry": "beauty",
    "biotech": "dna", "bird flu": "bird", "bird migration": "bird",
    "black holes": "circle-dashed", "board games": "dice", "box office": "ticket",
    "boxing": "boxing", "broadway": "theater", "buddhism": "flower",
    "budget travel": "tag", "bundesliga": "ball", "burnout": "battery-low",
    "business finance": "briefcase", "camping": "tent", "carbon removal": "leaf",
    "career": "briefcase-business", "cars": "car-front", "catholic church": "church",
    "catholic church the pope": "church", "celebrity comeback": "trend",
    "celebrity scandals": "alert", "celebs": "star", "champions league": "ball",
    "chess": "crown", "childcare": "baby", "childrens books": "baby",
    "christianity": "cross", "chronic disease": "stethoscope", "circus": "tent-tree",
    "civil rights movement": "hand", "civil war": "swords", "classical music": "piano",
    "coffee": "coffee", "cognitive biases": "bulb", "cold war": "radiation",
    "collecting": "gem", "college basketball": "basketball",
    "college football": "football", "comics": "anime", "concerts": "ticket",
    "conspiracy theories": "eye", "covid": "biohazard", "craft beer": "beer",
    "crime": "siren", "crossword puzzles": "puzzle", "cryptocurrency": "bitcoin",
    "dance": "disco", "dating apps": "phone", "dating relationships": "hearts",
    "dating weddings": "gem", "deforestation": "axe", "dementia": "brain",
    "dental health": "smile", "depression": "cloud-rain", "design": "design",
    "diabetes": "drop", "digital art": "brush", "documentaries": "camera",
    "draft prospects": "user-search", "earthquakes": "activity",
    "eating disorders": "apple", "electronic music": "disc-3",
    "emergency rooms": "siren", "endangered species": "rabbit",
    "endurance training": "timer", "esports": "joystick", "ethics": "scales",
    "euroleague": "basketball", "european history": "europe",
    "european leagues": "europe", "european union": "europe", "exoplanets": "globe",
    "exploration explorers": "compass", "fantasy novels": "wand", "fertility": "egg",
    "figure skating": "snowflake", "film festivals": "award",
    "film franchises": "layers", "fine dining": "concierge-bell",
    "fishing": "fishing-rod", "flights": "plane", "flu season": "thermo",
    "focus and attention": "target", "folklore": "book", "food safety": "chef",
    "food scene": "flame", "football managers": "clipboard", "formula 1": "car",
    "formula one": "car", "founding revolution": "file-signature", "friendship": "users",
    "fusion power": "bolt", "g7": "users", "gambling addiction": "dice",
    "gaming": "gamepad", "geology": "pickaxe", "graphic design": "design",
    "health fitness": "pulse", "health policy": "gavel", "heart disease": "heart",
    "heat waves": "sun", "hiking": "mountain", "hinduism": "flame",
    "history of science technology": "atom", "hollywood": "star",
    "home improvement": "home", "horror films": "ghost", "human behavior": "users",
    "human origins": "bone", "imf": "landmark", "independent film": "video",
    "indian premier league": "cricket", "indycar": "car", "influencers": "user-star",
    "injury recovery": "pulse", "insects": "bug", "interior design": "sofa",
    "international football": "globe", "iran conflict": "mideast", "islam": "moon",
    "j pop": "music-4", "jazz": "piano", "jazz music": "music-3", "judaism": "star",
    "k pop": "music-2", "kentucky derby": "horse", "la liga": "ball",
    "late night television": "moon", "latin": "drum",
    "latin american history": "americas", "linguistics": "chat",
    "literary fiction": "book-open-text", "live touring": "ticket",
    "local restaurants": "pin", "loneliness": "user", "major championship": "golf",
    "major league soccer": "ball", "marathons": "shoe", "march madness": "basketball",
    "marriage": "gem", "marriage family": "family", "mars missions": "rocket",
    "measles": "shield-plus", "medieval history": "castle", "memes": "meme",
    "memory research": "history", "menopause": "thermo", "microbiome": "microscope",
    "mixed martial arts": "hand-fist", "mls": "ball", "mma ufc": "hand-fist",
    "mma wrestling": "hand-fist", "moon missions": "moon", "motorcycles": "motorbike",
    "movies tv": "film", "museums": "image", "museums exhibitions": "image",
    "music streaming": "headphones", "nascar": "car", "nature outdoors": "tree",
    "ncaa": "cap", "news politics": "landmark", "novels": "book", "nursing": "syringe",
    "obesity": "scales", "opera": "mic-vocal", "opioids": "pill", "pandemics": "globe",
    "paralympics": "access", "particle physics": "atom", "pet care": "bone",
    "pga tour": "golf", "photography": "camera", "plastic pollution": "milk",
    "player contracts": "file-signature", "playoff basketball": "trophy",
    "poetry": "feather", "politics": "landmark", "pollution": "factory",
    "pop": "mic-vocal", "pop music": "mic-vocal", "pregnancy": "baby",
    "premier league": "ball", "presidents": "landmark", "pro wrestling": "user-round",
    "professional wrestling": "user-round", "protein intake": "beef",
    "psychedelic therapy": "pill", "publishing": "printer", "quantum physics": "wave",
    "quarterback play": "target", "racing motorsports": "flag-triangle-right",
    "real estate": "home", "reality television": "camera", "recipes": "book",
    "recycling": "repeat", "renaissance early modern": "palette", "restaurants": "shop",
    "rock": "guitar-electric", "rock climbing": "mountain-snow",
    "rock music": "guitar-electric", "science fiction": "rocket",
    "screen time": "phone", "shopping": "bag", "short video": "video",
    "sitcoms": "smile", "six nations": "flag", "skiing": "mountain-snow",
    "skiing snowboarding": "mountain-snow", "skincare": "drop", "sleep research": "bed",
    "snow sports": "snow", "snowboarding": "snow", "software development": "code",
    "solar system": "sun", "spanish football": "europe", "sports broadcasting": "mic",
    "sports franchise": "briefcase", "sports stadiums": "building",
    "stadium funding": "coins", "stanley cup": "hockey", "stocks economy": "chart",
    "street art": "spray-can", "streetwear": "shirt", "strength training": "dumbbell",
    "summer olympics": "sun", "super bowl": "trophy", "superhero films": "shield",
    "technology": "chip", "test cricket": "cricket", "testosterone": "mars",
    "theatre": "mask", "theme parks": "ferris-wheel", "therapy": "chat",
    "tour de france": "bike", "transfer window": "swap", "travel destinations": "map",
    "tropical storms": "storm", "ufc": "boxing", "ufos": "orbit",
    "ultra processed food": "chef", "vaping": "cloud", "vietnam war": "helicopter",
    "virology": "bug", "vix": "activity", "volcanoes": "flame", "weddings": "cake",
    "weight loss": "salad", "wine": "wine", "winter olympics": "snow",
    "winter storms": "snow", "womens football": "ball", "womens soccer": "ball",
    "world cup": "trophy", "world cup international": "globe",
    "world cup qualifiers": "ticket", "world series": "baseball", "world war": "swords",
    "world war i": "bomb", "world war ii": "plane", "yoga": "person-standing",
    # Named because a pattern or the heading above drew them wrongly.
    "dow jones": "chart", "nasdaq": "chart", "russell 2000": "chart",
    "s p 500": "chart", "data breaches": "shield-alert", "hacking": "bug",
    "ransomware": "file-lock", "game consoles": "monitor", "indie games": "puzzle",
}

#: Headings whose children are named things - teams, companies, places,
#: tournaments, the codes of one sport - rather than subjects. Those
#: children wear their logo where one is approved and their heading's
#: drawing under a missing one (rule 6 above), so they need no name here and
#: may share a glyph; every other child of every heading is in `NAMED`.
#: A team inside a league (`under`, `league`) is such a child wherever it is
#: listed. Kept by tests/test_icon_assignments.py.
HOLDS_NAMED_THINGS = frozenset({
    # Sports: a league's sides, a sport's tournaments and codes.
    "college sports", "mlb", "nba", "nfl", "nhl", "wnba", "rugby", "tennis",
    # World: the countries under a region's map.
    "americas", "asia", "europe", "middle east",
    # Tech, Markets, Science: the companies and labs of an industry.
    "big tech", "cybersecurity", "quantum computing", "semiconductors", "social media",
    "telecom internet", "banking fintech", "investing", "research labs",
})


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


def dress_follow_tree(tree: dict, catalogue: Iterable[str] = ()) -> dict:
    """`/api/follow/tree` with `icon` on every subtopic and every entry under
    one. An entry under a league (`under`) reads its league first, then its
    subtopic. `catalogue` names the onboarding interests the door lists
    beside the tree ("Popular on FAM"): their drawings go in `icons`, keyed
    by the lower-cased label, so neither client guesses one from the words.
    A new dict: the tree is memoised and shared."""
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
    icons = {str(label).lower(): icon_for(label) for label in catalogue}
    return {**tree, "worlds": worlds, "icons": icons}
