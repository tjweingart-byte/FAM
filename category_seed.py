"""The starter vocabulary: a category tree a deployment has before anybody
has searched for anything.

## Why a seed exists at all

`categories.py` grows a vocabulary out of what listeners actually search for,
and everything about it is right except its first day. A phrase becomes a node
when `MIN_LISTENERS` different people have used it, so a deployment with no
traffic has **no vocabulary at all**, and one with a little traffic has a
handful of nodes shaped by whoever happened to arrive first. Until then the
ranker is back to the eight facets and twenty-nine hand-written subtags that
`categories.py` exists because of.

That costs two different things, and they are the two reasons this file is
here:

* **Resolution on day one.** A listener who searches "what the fed is likely
  to do about interest rates" should have `interest rates -> central banks ->
  money` in their taste profile from that first search, not `money` alone
  until two more strangers happen to ask about the same thing. Every rail on
  myFAM is a query over that profile, so a profile that cannot tell one
  corner of `money` from another is a page that cannot either - which is
  visible as a browse page that offers much the same tiles in much the same
  order to everybody.
* **Something for the algorithm to grow from.** A tree grown from nothing has
  no levels: containment can only deepen a phrase under another phrase
  somebody typed, so `cincinnati bengals` lands under `sports` and stays
  there until enough people type `nfl` on its own. Seeded, it lands under
  `american football` the first time the model places it - and even with no
  model at all, containment now has real intermediate nodes to deepen
  *against*. This is the half of the tree that `categories.py`'s own
  docstring says no amount of reading what people typed can invent.

## What it is not

**It is not a replacement for growth, and it never blocks it.** The sweep
runs exactly as it did; a seeded node is refreshed by a real sighting like
any other, and a phrase nobody seeded is minted on its own merits. The seed
is a floor under the vocabulary, not a ceiling on it - which is the same
shape as `startup.py` being a prior under the ranking rather than a second
ranking beside it.

**It is not an inventory.** A category is a word the ranker reasons in; it is
never a tile. Seeding a subject does not put an episode on a page, and a
deployment with a rich vocabulary and an empty bank still has an empty bank.
What it changes is how sharply the tiles that *are* there can be told apart -
see `topics._affinity`, which is the thing that reads this.

**Nothing here claims anything about the world.** Every node is the name of a
subject, never a fact about one - the same rule a browse tile written before
retrieval keeps (PROBLEMS.md §88, §102). "federal reserve" is a subject;
"the federal reserve cut rates" would be a claim, and there is a test that
bans the shape.

## How the subjects were chosen

Three rules, and they are worth stating because the obvious way to write this
file is the wrong one:

1. **Real subjects, not the bank's table of contents.** It would be easy to
   write twenty-eight nodes that each match one evergreen topic exactly, and
   that vocabulary would be worthless the moment somebody searched for
   something else. These are subjects people ask about; that they happen to
   cover most of the bank is a consequence and a check, not the design. The
   test that counts bank coverage asserts a **floor**, never a total.
2. **Broad at the top, specific at the bottom.** The levels are what the
   model has no way to invent and what containment has nothing to deepen
   against, so the middle of each branch is the valuable part.
3. **Nothing the hand-written vocabulary already owns.** `categories.mint`
   refuses a phrase that collides with a facet or a subtag slug, so a seed
   entry that collided would simply be dropped on the floor and the tree
   would be quietly smaller than this file says. A test asserts every entry
   here actually mints.

## Shape

`SEED` is nested dicts: a key is a phrase, its value is that phrase's
children. The eight top-level keys are `topics.TAG_LABELS` - the facets -
which are **roots and not rows**: they are not minted, they are only the
`parent_id` a depth-1 node carries, exactly as `categories.py` describes.
Insertion order is the mint order, so a parent always exists before its
children and `depth` is computed rather than declared.
"""
from __future__ import annotations

#: The starter tree. Facet -> subject -> narrower subject -> narrower still.
#:
#: Every phrase is at most `categories.MAX_PHRASE_WORDS` words, has no word
#: shorter than `categories.MIN_WORD`, contains no digits, and is already
#: normalised - all four are enforced by `categories.mint`, which returns
#: None rather than raising, so a violation here would be an entry that
#: silently never exists. `tests/test_category_seed.py` fails instead.
#: The four major North American leagues' teams, each under its league
#: (§202, at the owner's direction: "If I consistently listen to content about
#: the Cincinnati Bengals, that should be under [sports, american football,
#: bengals]"). A grown node needs `MIN_LISTENERS` different people, so without
#: these one fan's team stayed `sports` until two strangers asked about it.
#:
#: **A node matches any text holding all its words, in any order**, and
#: `stories.resolve_category` prefers the deepest node it finds - so a team
#: whose name is also an ordinary phrase would file that phrase under sport,
#: three levels deep, ahead of anything else. "Hurricanes hitting the
#: Carolina coast" is not hockey; "lightning in Tampa Bay tonight" is a
#: weather question FAM answers (§194). So:
#:
#: * a nickname alone only where it means nothing but the team ("bengals");
#: * otherwise the full name; and
#: * **no seed at all** for a team whose full name is also weather, nature,
#:   a place or the news (`LEFT_TO_GROW`). The tree still grows those from
#:   what listeners actually ask, where the words arrive as a sports question.
#:
#: A name with a word shorter than `categories.MIN_WORD` or a digit
#: ("St. Louis", "76ers") is left to grow as well.
#: `tests/test_taste_tree_202.py` checks that none of the phrases the rule
#: exists for matches a team.
def _teams(*names: str) -> dict:
    return {name: {} for name in names}


#: Teams deliberately not seeded, each because its name is also something
#: else a listener asks about. Kept as a list so the next person extending
#: the seed sees the rule rather than re-adding one.
LEFT_TO_GROW = (
    # weather and nature
    "carolina hurricanes", "tampa bay lightning", "colorado avalanche",
    "oklahoma city thunder", "miami heat", "minnesota wild",
    "calgary flames", "colorado rockies", "tampa bay rays", "dallas stars",
    "miami dolphins", "florida panthers",
    # places, institutions and the news
    "ottawa senators", "washington nationals", "washington commanders",
    "kansas city chiefs", "houston texans", "texas rangers",
    "new england patriots", "san francisco giants", "new york giants",
    "new york jets", "winnipeg jets", "los angeles chargers",
    "houston rockets", "detroit pistons", "milwaukee brewers",
    "chicago bulls", "chicago bears", "buffalo bills", "orlando magic",
)

#: Where a team seeded by its nickname alone plays, so "Cincinnati sports"
#: finds the Bengals (PROBLEMS.md §695).
HOME_OF = {
    "bengals": "cincinnati", "steelers": "pittsburgh", "broncos": "denver",
    "buccaneers": "tampa bay", "niners": "san francisco",
    "seahawks": "seattle",
}

#: A seeded nickname whose full name is not its city and the nickname: the
#: fixture says "San Francisco 49ers" (§697).
FULL_NAME = {"niners": "san francisco 49ers"}

#: The other names a city's teams play under: Boston's football team is New
#: England's. Only where the second name means that city's team and nobody
#: else's (§695).
METRO = {
    "boston": ("new england",),
    "san francisco": ("golden state",),
    "minneapolis": ("minnesota",),
    "denver": ("colorado",),
    "phoenix": ("arizona",),
    "indianapolis": ("indiana",),
    "salt lake city": ("utah",),
    "nashville": ("tennessee",),
    "charlotte": ("carolina",),
    "new york": ("brooklyn",),
    "los angeles": ("anaheim",),
}


#: The league each `LEFT_TO_GROW` team plays in, so the follow tree can
#: offer it beside the teams the tree holds (PROBLEMS.md §696). A test
#: holds this to exactly the `LEFT_TO_GROW` names.
LEFT_LEAGUE = {
    "nhl": ("carolina hurricanes", "tampa bay lightning", "colorado avalanche",
            "minnesota wild", "calgary flames", "dallas stars",
            "florida panthers", "ottawa senators", "winnipeg jets"),
    "nba": ("oklahoma city thunder", "miami heat", "houston rockets",
            "detroit pistons", "chicago bulls", "orlando magic"),
    "mlb": ("colorado rockies", "tampa bay rays", "washington nationals",
            "texas rangers", "san francisco giants", "milwaukee brewers"),
    "nfl": ("miami dolphins", "washington commanders", "kansas city chiefs",
            "houston texans", "new england patriots", "new york giants",
            "new york jets", "los angeles chargers", "chicago bears",
            "buffalo bills"),
}


_ALL_TEAMS: dict = {}


_SHARED_NICKNAMES: list = []


def shared_nicknames() -> frozenset:
    """Team nicknames that name more than one thing (§894): "tigers",
    "hornets", "wildcats", "bulldogs". A grown node that is only one of
    these is left out of the tree as read and never minted
    (`categories._silenced`): grown under the Charlotte Hornets, "hornets"
    filed the Alabama State Hornets' college games under the NBA.

    Derived, never listed by hand: the nickname of every team the repo
    knows - the four major leagues' (`all_teams`), the WNBA's
    (`followable_teams.SEEDED`), the power conferences' mascots - counted,
    and kept where two teams share it or it is also an everyday subject
    (`followable_teams.EVERYDAY`). A nickname only one known team has
    ("bengals", "crimson tide") is the team, and stays matchable. Built once."""
    if _SHARED_NICKNAMES:
        return _SHARED_NICKNAMES[0]
    import followable_teams
    import power_conferences

    count: dict = {}

    def nick(full: str) -> str:
        words = full.lower().replace(".", "").split()
        drop = 2 if " ".join(words).endswith(_TWO_WORD_NICKNAMES) else 1
        return " ".join(words[-drop:]) if len(words) > drop else ""

    names = list(all_teams()) + list(followable_teams.SEEDED.get("wnba", ()))
    for full in names:
        n = nick(full)
        if n:
            count[n] = count.get(n, 0) + 1
    for schools in power_conferences.CONFERENCES.values():
        for _aliases, mascot in schools:
            count[mascot] = count.get(mascot, 0) + 1
    out = frozenset(n for n, c in count.items()
                    if c >= 2 or n in followable_teams.EVERYDAY)
    # Kept as the one frozenset: `categories._silenced` asks for every node
    # of every reload.
    _SHARED_NICKNAMES.append(out)
    return out


def all_teams() -> dict:
    """Every major-league team by its full name -> the tree node that holds
    it, or "" for one `LEFT_TO_GROW` keeps out of the tree. Built once: it
    is read for every chosen interest on every page (§697). Read-only."""
    if _ALL_TEAMS:
        return _ALL_TEAMS
    out: dict = {}
    for roster in (NFL_TEAMS, NBA_TEAMS, MLB_TEAMS, NHL_TEAMS):
        for node in roster:
            home = HOME_OF.get(node)
            out[FULL_NAME.get(node) or (f"{home} {node}" if home else node)] = node
    for name in LEFT_TO_GROW:
        out.setdefault(name, "")
    _ALL_TEAMS.update(out)
    return _ALL_TEAMS


#: City initials a fan writes before a nickname ("LA Lakers", "NY Knicks"):
#: read only where the whole phrase then **is** one team's full name
#: (`team_named`), never to find a city's teams.
CITY_INITIALS = {"la": "los angeles", "ny": "new york", "sf": "san francisco",
                 "kc": "kansas city", "tb": "tampa bay", "gs": "golden state",
                 "nola": "new orleans", "philly": "philadelphia"}
_TEAM_SHORT: dict = {}


def team_short_names() -> dict:
    """`{short name: full name}` for every major-league team a short name
    means and nothing else (§739): `ALIASES`' team entries ("lakers" -> "los
    angeles lakers", the list that already holds that rule) and the
    nicknames the tree seeds alone ("bengals" -> "cincinnati bengals").
    Never "kings", "giants" or "heat" - they are not on either list. Built
    once."""
    if not _TEAM_SHORT:
        teams = all_teams()
        out = {}
        for full, node in teams.items():
            if node and node != full:
                out[node] = full
        for short, target in ALIASES.items():
            if target in teams and short != target:
                out[short] = target
        _TEAM_SHORT.update(out)
    return _TEAM_SHORT


def team_named(phrase: str) -> str:
    """The one major-league team a phrase is, by its full name, or "" (§739):
    its full name, a short name of `team_short_names`, or either after a
    city's initials ("la lakers"). A listener who follows "Lakers" follows
    the Los Angeles Lakers: their games, their scores, their stories."""
    words = " ".join(str(phrase or "").lower().split())
    if not words:
        return ""
    teams = all_teams()
    if words in teams:
        return words
    short = team_short_names()
    if words in short:
        return short[words]
    head, _, rest = words.partition(" ")
    if rest and head in CITY_INITIALS:
        full = f"{CITY_INITIALS[head]} {rest}"
        if full in teams:
            return full
        if rest in short and short[rest].startswith(CITY_INITIALS[head] + " "):
            return short[rest]
    return ""


#: Nicknames of two words, so a team's city can be read off its name.
_TWO_WORD_NICKNAMES = ("red sox", "white sox", "maple leafs", "blue jays",
                       "trail blazers", "blue jackets", "red wings",
                       "golden knights")
_CITIES: set = set()


def cities() -> set:
    """Every place a major-league team is named for - "boston", "new york",
    "golden state" - and the metro names in `METRO`. Built once."""
    if not _CITIES:
        found = set(METRO)
        for name in all_teams():
            words = name.split()
            drop = 2 if name.endswith(_TWO_WORD_NICKNAMES) else 1
            if len(words) > drop:
                found.add(" ".join(words[:-drop]))
        _CITIES.update(found)
    return _CITIES


def teams_of(place: str) -> dict:
    """The teams of one city, as `all_teams` rows: every team whose full
    name opens with the place or with another name its teams play under.
    **Only a place a team is named for** (§697): a prefix alone made "new
    teams" eleven teams and "san fans" five."""
    place = " ".join(str(place or "").lower().split())
    if not place or place not in cities():
        return {}
    homes = (place,) + tuple(METRO.get(place, ()))
    return {name: node for name, node in all_teams().items()
            if any(name.startswith(home + " ") for home in homes)}


#: Words that are a subject only inside a longer phrase (the owner 11.9,
#: "Rock Lead Theory", PROBLEMS.md §511). "lead" is the metal, and it is
#: also who is winning: grown alone and filed under science, every golf
#: leader wore a lump of grey metal. The same rule as `LEFT_TO_GROW`, for
#: words rather than teams.
#:
#: **Nor any grown phrase holding one** (§513): "lead poisoning", "world
#: record" and "power grid" are refused at mint, and a grown node already on
#: disk is left out of the tree as read (`categories.CategoryStore.reload`).
#: The seed's own phrases are exempt: a phrase worth keeping is seeded here
#: ("super bowl", "nfl draft", "power grid").
#:
#: The rest (§512): words a headline uses every day as a verb or a plain
#: noun, whose subject senses sit on different facets - so grown alone and
#: placed under one, they paint the other's episodes. Not on the list: a
#: word whose one sense is the subject ("golf", "inflation"), a company or
#: product ("apple", "amazon"), or anything the seed or `ALIASES` names.
#: `tools/categories_report.py --alone` lists the one-word nodes a deployment
#: has grown, to find the next one.
NEVER_ALONE = frozenset({
    "lead",      # the metal; who is winning
    "record",    # a music record; a world record; "record high"
    "draft",     # the NFL draft; a draft bill
    "strike",    # a labour strike; a military strike; a baseball strike
    "pitch",     # a football pitch; a baseball pitch; a sales pitch
    "court",     # a law court; a basketball or tennis court
    "match",     # a game; a match that lights
    "race",      # a horse or car race; an election race; race
    "trade",     # a player trade; trade policy
    "bond",      # a government bond; James Bond
    "stock",     # a share; soup stock; "in stock"
    "charge",    # a criminal charge; a battery charge; a fee
    "shot",      # a vaccine shot; a basketball shot; a gunshot
    "drive",     # a golf drive; a hard drive; driving
    "iron",      # the metal; a golf club; a clothes iron
    "fire",      # a wildfire; fired from a job
    "plant",     # a factory; a houseplant; a power plant
    "star",      # a celebrity; a star in the sky
    "club",      # a football club; a nightclub; a golf club
    "spring",    # the season; a water spring; spring training
    "fall",      # the season; a market fall
    "net",       # a tennis net; net income
    "bowl",      # the Super Bowl; a dish
    "cup",       # the World Cup; a cup of coffee
    "crane",     # the bird; the machine
    "seal",      # the animal; a seal of approval
    "bat",       # the animal; a baseball bat
    "suit",      # a lawsuit; clothing
    "cell",      # biology; a prison cell; a phone
    "power",     # electricity; political power
    "tank",      # the weapon; a fish tank; "shares tanked"
    "current",   # the present; an ocean or electric current
    "ring",      # a boxing ring; jewellery
    "round",     # a golf round; a funding round
    "cap",       # the salary cap; a hat
    "base",      # a military base; a baseball base
    "field",     # a playing field; a field of study
    "table",     # a league table; furniture
})


NFL_TEAMS = _teams(
    "bengals", "steelers", "baltimore ravens", "cleveland browns",
    "indianapolis colts", "jacksonville jaguars", "tennessee titans",
    "broncos", "las vegas raiders", "dallas cowboys", "philadelphia eagles",
    "detroit lions", "green bay packers", "minnesota vikings",
    "atlanta falcons", "carolina panthers", "new orleans saints",
    "buccaneers", "arizona cardinals", "los angeles rams", "niners",
    "seahawks")
NBA_TEAMS = _teams(
    "atlanta hawks", "boston celtics", "brooklyn nets", "charlotte hornets",
    "cleveland cavaliers", "dallas mavericks", "denver nuggets",
    "golden state warriors", "indiana pacers", "los angeles clippers",
    "los angeles lakers", "memphis grizzlies", "milwaukee bucks",
    "minnesota timberwolves", "new orleans pelicans", "new york knicks",
    "philadelphia sixers", "phoenix suns", "portland trail blazers",
    "sacramento kings", "san antonio spurs", "toronto raptors", "utah jazz",
    "washington wizards")
MLB_TEAMS = _teams(
    "arizona diamondbacks", "atlanta braves", "baltimore orioles",
    "boston red sox", "chicago cubs", "chicago white sox", "cincinnati reds",
    "cleveland guardians", "detroit tigers", "houston astros",
    "kansas city royals", "los angeles angels", "los angeles dodgers",
    "miami marlins", "minnesota twins", "new york mets", "new york yankees",
    "oakland athletics", "philadelphia phillies", "pittsburgh pirates",
    "san diego padres", "seattle mariners", "toronto blue jays")
NHL_TEAMS = _teams(
    "anaheim ducks", "boston bruins", "buffalo sabres", "chicago blackhawks",
    "columbus blue jackets", "detroit red wings", "edmonton oilers",
    "los angeles kings", "montreal canadiens", "nashville predators",
    "new jersey devils", "new york islanders", "new york rangers",
    "philadelphia flyers", "pittsburgh penguins", "san jose sharks",
    "seattle kraken", "toronto maple leafs", "vancouver canucks",
    "vegas golden knights", "washington capitals")


SEED: dict[str, dict] = {
    "sports": {
        # §514: every league's, so beside the sports rather than under one.
        # Seeded because each holds a `NEVER_ALONE` word and the tree would
        # otherwise never grow it (§513).
        "trade deadline": {}, "salary cap": {},
        # §516: every sport's.
        "world record": {},
        # §187: the leagues, so a question about one files it as a subject
        # (depth two) rather than as the whole of a sport. §202: and their
        # teams, a level below.
        "american football": {"college football": {}, "super bowl": {},
                              "quarterback play": {},
                              # §514: under the league, so the draft
                              # outranks "nfl" for its own episodes.
                              "nfl": {**NFL_TEAMS, "nfl draft": {},
                                      # §517: "trade" is never alone.
                                      "nfl trade rumors": {}}},
        "basketball": {"playoff basketball": {}, "draft prospects": {},
                       "nba": NBA_TEAMS, "wnba": {}, "euroleague": {}},
        "football": {"transfer window": {}, "champions league": {},
                     # §515: seeded, as "cup" is never alone (§513).
                     "world cup": {"world cup qualifiers": {}},
                     "premier league": {},
                     "bundesliga": {}, "major league soccer": {},
                     # 11.9: so an episode is filed below "football"
                     # rather than wearing its one picture.
                     "spanish football": {}, "international football": {},
                     "womens football": {}, "football managers": {}},
        "baseball": {"mlb": MLB_TEAMS, "world series": {}},
        "ice hockey": {"nhl": NHL_TEAMS, "stanley cup": {}},
        "golf": {"major championship": {}},
        "tennis": {"australian open": {}, "french open": {}},
        "motorsport": {"formula one": {}, "nascar": {}, "indycar": {}},
        "combat sports": {"boxing": {}, "mixed martial arts": {}, "ufc": {},
                          "professional wrestling": {}},
        "olympic sport": {"summer olympics": {}, "winter olympics": {},
                          "paralympics": {}},
        "athletic training": {"injury recovery": {}},
        "team ownership": {"stadium funding": {}, "sports stadiums": {},
                           "player contracts": {}, "sports franchise": {}},
        "high school sports": {},
        # 11.12, the owner: "start with more nodes on the tree". The sports
        # beyond the four leagues and football, each a subject a listener
        # follows on its own.
        "cricket": {"test cricket": {}, "indian premier league": {}},
        "rugby": {"rugby union": {}, "rugby league": {}, "six nations": {}},
        "cycling": {"tour france": {}},
        "track and field": {"marathons": {}},
        "winter sports": {"skiing": {}, "figure skating": {},
                          "snowboarding": {}},
        "swimming": {},
        "horse racing": {"kentucky derby": {}},
        "college sports": {"college basketball": {}, "march madness": {},
                           "ncaa": {}},
        "sports betting": {"fantasy sports": {}},
        "sports media": {"sports broadcasting": {}},
        "pickleball": {},
        "volleyball": {},
    },
    "tech": {
        "artificial intelligence": {"language models": {}, "machine learning": {},
                                    "autonomous vehicles": {},
                                    "tech regulation": {},
                                    "chatbots": {}, "deepfakes": {},
                                    "data centers": {}, "image generation": {}},
        "semiconductors": {"semiconductor manufacturing": {},
                           "chip manufacturing": {},
                           "chip export controls": {}},
        "consumer hardware": {"smartphones": {}, "wearables": {},
                              "laptops": {}, "virtual reality": {},
                              "smart home": {}},
        "software business": {"cloud computing": {},
                              "cybersecurity": {"ransomware": {},
                                                "data breaches": {},
                                                "hacking": {}},
                              "open source": {}, "programming": {}},
        "social platforms": {"content moderation": {}, "creator economy": {}},
        "crypto": {"digital currency": {}},
        "space technology": {"reusable rockets": {}, "satellite internet": {}},
        "quantum computing": {},
        "robotics": {"drones": {}},
        # 11.12: the rest of what "tech" is asked about.
        "big tech": {"tech antitrust": {}, "tech earnings": {}},
        "data privacy": {"surveillance technology": {}},
        "biotechnology": {"gene editing": {}},
        "telecommunications": {"mobile networks": {}, "broadband": {}},
        "search engines": {},
    },
    "money": {
        "central banks": {"federal reserve": {}, "interest rates": {},
                          "inflation": {}},
        "markets": {"stock market": {}, "bond market": {},
                    "market volatility": {}, "index funds": {},
                    "earnings season": {}, "ipos": {}},
        "housing market": {"house prices": {}, "mortgage rates": {},
                           "rental market": {}},
        "commodity prices": {"oil price": {}, "gold price": {},
                             "food prices": {}},
        "personal finance": {"retirement saving": {}, "household debt": {},
                             "budgeting": {}, "investing": {},
                             "student loans": {}, "credit scores": {}},
        "taxation": {},
        "currency markets": {},
        # 11.12: the economy as a subject of its own, beside the Fed.
        "economy": {"recession": {}, "jobs report": {}, "unemployment": {},
                    "consumer spending": {}, "national debt": {},
                    "economic growth": {}},
        "banking": {"bank failures": {}, "digital banking": {},
                    "credit cards": {}},
        "wealth inequality": {"billionaires": {}},
    },
    "business": {
        "startups": {"venture capital": {}, "founder stories": {}},
        "corporate strategy": {"mergers acquisitions": {},
                               "pricing strategy": {}, "corporate layoffs": {}},
        "retail business": {"ecommerce": {}, "luxury goods": {}},
        "energy business": {"oil companies": {}, "renewable energy": {},
                            "electricity grids": {}},
        "airlines": {"air travel": {}, "flights": {}, "aviation safety": {}},
        "automotive industry": {"electric vehicles": {}, "car recalls": {}},
        "advertising": {"marketing": {}},
        "labour market": {"remote work": {}, "labor unions": {},
                          "minimum wage": {}, "labor strikes": {}},
        "streaming business": {},
        "local business": {},
        # 11.12: industries a listener asks about by name.
        "corporate governance": {"executive pay": {}, "corporate scandals": {},
                                 "shareholder activism": {}},
        "pharmaceutical industry": {"drug pricing": {}},
        "manufacturing": {"factory jobs": {}},
        "logistics": {"shipping industry": {}, "trucking": {}},
        "agriculture": {"farming": {}, "farm subsidies": {}},
        "commercial real estate": {"office space": {}},
        "tourism industry": {"hotels": {}, "cruise industry": {}},
        "insurance industry": {},
        "defense industry": {"defense contractors": {}},
        "food industry": {"fast food": {}, "restaurant chains": {}},
        "small business": {},
        "nonprofit sector": {"philanthropy": {}, "charity fundraising": {}},
    },
    "culture": {
        "film": {"hollywood": {}, "box office": {}, "awards season": {},
                 "film franchises": {}, "documentaries": {}, "animation": {},
                 "horror films": {}, "superhero films": {},
                 "film festivals": {}, "independent film": {}},
        "television": {"streaming shows": {}, "reality television": {},
                       "sitcoms": {}, "late night television": {},
                       "anime": {}},
        "music industry": {"pop music": {}, "live touring": {}, "hip hop": {},
                           "country music": {}, "rock music": {},
                           "classical music": {}, "jazz music": {},
                           "kpop": {}, "music streaming": {}},
        "celebrity": {"celebrity comeback": {}, "celebrity scandals": {},
                      "royal family": {}},
        "books": {"publishing": {}, "novels": {"science fiction": {},
                                               "fantasy novels": {},
                                               "literary fiction": {}},
                  "poetry": {}, "comics": {}, "childrens books": {}},
        # §235: a town's own table, painted as its main street.
        "food culture": {"restaurants": {}, "fine dining": {},
                         "food scene": {}, "local restaurants": {},
                         "cooking": {"baking": {}, "recipes": {}},
                         "wine": {}, "coffee": {}, "craft beer": {}},
        "local events": {},
        "fashion": {"streetwear": {}, "beauty industry": {"skincare": {}}},
        "video games": {"esports": {}, "indie games": {}, "game consoles": {}},
        "internet trends": {"short video": {}, "memes": {}, "influencers": {},
                            "conspiracy theories": {}},
        "art world": {"museums": {}, "photography": {}, "architecture": {},
                      "street art": {}, "graphic design": {}},
        # 11.12, the owner: "a lot of these are clear categories to me
        # (magic ...)". The rest of what a culture listener asks about.
        # `magic` sits at depth one so `nba` (two, via "orlando magic")
        # is deeper and wins a basketball question that holds both.
        "magic": {},
        "performing arts": {"theatre": {"broadway": {}}, "comedy": {},
                            "dance": {"ballet": {}}, "opera": {},
                            "circus": {}},
        "history": {"ancient history": {}, "military history": {},
                    "world war": {}, "american history": {}},
        "religion": {"christianity": {"catholic church": {}}, "islam": {},
                     "judaism": {}, "buddhism": {}, "hinduism": {}},
        "philosophy": {"ethics": {}},
        "mythology": {"folklore": {}},
        "true crime": {},
        "podcasts": {},
        "news media": {"journalism": {}, "press freedom": {},
                       "local newspapers": {}},
        "relationships": {"dating apps": {}, "marriage": {}, "weddings": {},
                          "friendship": {}},
        "family life": {"parenting": {}, "childcare": {}, "screen time": {}},
        "home and garden": {"gardening": {}, "interior design": {},
                            "home improvement": {}},
        "pets": {"pet care": {}},
        "travel": {"travel destinations": {}, "budget travel": {},
                   "theme parks": {}},
        "hobbies": {"board games": {}, "chess": {}, "crossword puzzles": {},
                    "collecting": {}},
        "outdoor recreation": {"hiking": {}, "camping": {}, "fishing": {},
                               # §751: "rock climbing gyms" had nowhere.
                               "rock climbing": {}},
        "unexplained mysteries": {"ufos": {}, "paranormal": {}},
        "languages": {"linguistics": {}},
    },
    "health": {
        "nutrition": {"weight loss": {}, "protein intake": {},
                      "ultra processed food": {}},
        "mental health": {"anxiety": {}, "burnout": {},
                          "focus and attention": {}, "depression": {},
                          "adhd": {}, "therapy": {}, "loneliness": {},
                          "eating disorders": {}, "psychedelic therapy": {}},
        "sleep quality": {"sleep research": {}},
        "exercise science": {"strength training": {}, "endurance training": {},
                             "yoga": {}},
        "medicine": {"vaccines": {}, "cancer research": {}, "public health": {
                         "food safety": {}},
                     # 11.12: "hospital fundraising" had nowhere to go.
                     "hospitals": {"emergency rooms": {}},
                     "infectious disease": {"pandemics": {}, "flu season": {},
                                            "covid": {}, "measles": {},
                                            "bird flu": {}},
                     "chronic disease": {"diabetes": {}, "heart disease": {},
                                         "dementia": {}, "obesity": {}},
                     "dental health": {}},
        "ageing": {"longevity research": {}},
        "habit formation": {},
        "womens health": {"menopause": {}, "pregnancy": {}, "fertility": {}},
        "mens health": {"testosterone": {}},
        "child health": {"pediatrics": {}},
        "medical research": {"clinical trials": {}},
        "healthcare system": {"health insurance": {}, "health policy": {},
                              "medicare": {}, "medicaid": {}, "nursing": {}},
        "prescription drugs": {"weight loss drugs": {}, "antibiotics": {},
                               "drug approvals": {}},
        "addiction": {"opioids": {}, "alcohol": {}, "vaping": {},
                      "gambling addiction": {}},
        "disability": {"accessibility": {}},
    },
    "science": {
        "space science": {"mars missions": {}, "telescopes": {},
                          "black holes": {}, "moon missions": {},
                          "asteroids": {}, "exoplanets": {},
                          "solar system": {}},
        # §751: the storms a writer names, which had no node - under
        # `extreme weather`, where Nando files "hurricane" (§377). Not
        # "hurricanes": the Carolina Hurricanes are left to grow
        # (`LEFT_TO_GROW`) and a weather node by their name would take
        # their games.
        "climate science": {"extreme weather": {"tropical storms": {},
                                                "heat waves": {},
                                                "winter storms": {}},
                            "carbon removal": {},
                            "climate change": {}, "deforestation": {}},
        "biology": {"genetics": {}, "neuroscience": {}, "microbiome": {},
                    "virology": {}, "evolutionary biology": {},
                    "human origins": {}},
        "physics": {"particle physics": {}, "fusion power": {},
                    "quantum physics": {}},
        "earth science": {"earthquakes": {}, "ocean science": {},
                          "volcanoes": {}, "geology": {}},
        "materials science": {},
        "archaeology": {"ancient egypt": {}},
        # 11.12: the sciences a curious listener asks about by name.
        "psychology": {"human behavior": {}, "cognitive biases": {},
                       "memory research": {}},
        "wildlife": {"endangered species": {}, "animal behavior": {},
                     "marine life": {}, "insects": {}, "bird migration": {}},
        "paleontology": {"dinosaurs": {}},
        "environmental protection": {"conservation": {}, "pollution": {
                                         "plastic pollution": {}},
                                     "recycling": {}},
        "mathematics": {},
        "nobel prizes": {},
        "research funding": {},
    },
    "world": {
        # §187: the Middle East's own subjects, so a question about one of
        # them is a world subject - and so never a sports one.
        "geopolitical conflict": {
            "middle east": {"israel": {"tel aviv": {}, "jerusalem": {}},
                            "gaza": {}, "iran": {}, "lebanon": {}},
            "ukraine": {}, "taiwan": {}},
        "elections and politics": {"presidential election": {}, "polling": {},
                                   "political parties": {},
                                   # 11.9: the day's politics had one node.
                                   "congress": {}, "white house": {},
                                   "supreme court": {},
                                   "government shutdown": {},
                                   "state politics": {},
                                   "parliament": {},
                                   "national elections": {}},
        "trade policy": {"tariffs": {}, "sanctions": {}},
        "immigration": {"border security": {}, "asylum seekers": {},
                        "deportations": {}},
        "energy security": {"oil supply": {},
                            # §516: seeded, as "power" is never alone.
                            "power grid": {}},
        "urban policy": {"urban housing": {}, "public transport": {},
                         "homelessness": {}},
        "food supply": {},
        # §235: what one town is talking about - its council, its schools,
        # what is being built - under the heading it is, never the globe.
        "local news": {"town council": {}, "local schools": {},
                       "school board": {}, "local elections": {},
                       "zoning": {},
                       # §515: a town's question, and "power" is never
                       # alone (§513).
                       "power outage": {}},
        "international law": {"war crimes": {}},
        "global development": {"global poverty": {}, "foreign aid": {},
                               "humanitarian aid": {}},
        # 11.12, the owner: "start with more nodes on the tree". Public life
        # beyond elections and wars. No countries: a country's name is in
        # questions on every facet (India's cricket, China's carmakers), and
        # as a node it would outrank the subject.
        "crime and justice": {"policing": {}, "gun violence": {},
                              "prisons": {}, "organized crime": {},
                              "sexual abuse": {}, "fraud": {},
                              "cybercrime": {}, "criminal trials": {}},
        "education": {"education policy": {}, "higher education": {},
                      "teachers": {}, "school safety": {},
                      "standardized testing": {}},
        "human rights": {"refugees": {}, "civil rights": {},
                         "free speech": {}, "lgbtq rights": {},
                         "womens rights": {}},
        "military": {"nato": {}, "nuclear weapons": {},
                     "defense spending": {}},
        "terrorism": {},
        "diplomacy": {"foreign policy": {}, "united nations": {}},
        "social policy": {"abortion policy": {}, "gun control": {},
                          "welfare programs": {}, "drug policy": {}},
        "climate policy": {"climate agreements": {}, "carbon emissions": {}},
        "natural disasters": {"wildfires": {}, "floods": {},
                              "disaster relief": {}},
        "infrastructure": {"roads and bridges": {}, "water systems": {}},
        "protests": {},
    },
}


#: The local branch (§235): the nodes a town's question is filed under, one
#: under each facet a town's news can be about. The writer is offered these
#: first when the brief names a town (`stories.writer_vocabulary`), and the
#: scene writer paints them as an ordinary town (`thumbnails.WRITER_SYSTEM`).
#: Every one is also in `SEED`; a test holds the two together.
LOCAL_NODES = ("local news", "town council", "local schools",
               "school board", "local elections", "zoning", "food scene",
               "local restaurants", "local events", "local business",
               "high school sports", "power outage")


#: Other names for a node, matched as the node (11.9, `categories.match`):
#: a headline says "Celtics", "PGA Tour" or "EPL", and the tree's phrase is
#: "boston celtics", "golf" or "premier league". The same rule as the teams
#: above: **a short name only where it means nothing but the team** - no
#: "kings", "jazz", "eagles", "lions", "giants", "rangers" or "spurs" (two
#: sports), no city that is also a club ("liverpool", "barcelona"), no
#: "arsenal"; and no initials or words another field owns - "atp" (the
#: molecule), "ucl" (the university), "mls" (house listings), "midterms"
#: (exams), "house speaker", "wimbledon" (the place), "grand prix" (skating,
#: riding). An alias whose node the tree no longer holds is ignored, and
#: one that is itself a node is the node.
ALIASES: dict[str, str] = {


    # NBA
    # No "celtics": "Heat beat the Celtics" is a game between two teams, so
    # the league (Nando's corpus, §378), and the Heat are left to grow - an
    # alias would file it under the one team the tree knows.
    "lakers": "los angeles lakers",
    "knicks": "new york knicks", "cavs": "cleveland cavaliers",
    "mavs": "dallas mavericks", "timberwolves": "minnesota timberwolves",
    "trail blazers": "portland trail blazers",
    # MLB
    "yankees": "new york yankees", "dodgers": "los angeles dodgers",
    "red sox": "boston red sox", "white sox": "chicago white sox",
    "diamondbacks": "arizona diamondbacks", "astros": "houston astros",
    "phillies": "philadelphia phillies", "padres": "san diego padres",
    # NHL
    # No "bruins" (UCLA's too) and no "oilers" (an everyday word): a nickname
    # several teams share is never an alias (§894, `shared_nicknames`).
    "blackhawks": "chicago blackhawks",
    "canadiens": "montreal canadiens", "maple leafs": "toronto maple leafs",
    "canucks": "vancouver canucks",
    "red wings": "detroit red wings", "golden knights": "vegas golden knights",
    "blue jackets": "columbus blue jackets",
    # golf, tennis, motor racing, fighting
    "pga tour": "golf", "pga": "golf", "lpga": "golf", "ryder cup": "golf",
    "wta": "tennis", "roland garros": "tennis",
    "mma": "mixed martial arts",
    # football's leagues and its clubs that are only clubs
    "epl": "premier league", "laliga": "spanish football",
    "manchester united": "premier league", "man united": "premier league",
    "manchester city": "premier league", "man city": "premier league",
    "tottenham hotspur": "premier league", "real madrid": "spanish football",
    "atletico madrid": "spanish football", "bayern munich": "bundesliga",
    "borussia dortmund": "bundesliga", "inter miami": "major league soccer",
    # politics
    "senate": "congress",
    "lawmakers": "congress", "state legislature": "state politics",
    "governor race": "state politics", "prime minister": "parliament",
    "snap election": "national elections",
    "general election": "national elections",
    "confidence vote": "parliament",
    # 11.12, the nodes added that day. The tree does not stem, so a node
    # in one number is reached in the other here, and an apostrophe splits
    # a word ("women's" is "women s"), so the possessive is spelled out.
    "magician": "magic", "magicians": "magic", "illusionist": "magic",
    "illusionists": "magic",
    # The basketball team, never the craft: deeper than `magic`, so it wins.
    "orlando magic": "nba",
    "theater": "theatre", "comedian": "comedy", "comedians": "comedy",
    "hospital": "hospitals", "virus": "infectious disease",
    "viruses": "infectious disease", "pandemic": "pandemics",
    "alzheimer": "dementia", "women health": "womens health",
    "men health": "mens health", "women rights": "womens rights",
    "children books": "childrens books", "teacher": "teachers",
    # Plural only: "school" alone is in "high school football". No
    # "university": a science story names one in nearly every study.
    "schools": "education",
    "refugee": "refugees", "museum": "museums", "podcast": "podcasts",
    "documentary": "documentaries", "chatbot": "chatbots",
    "data center": "data centers", "billionaire": "billionaires",
    "meme": "memes", "influencer": "influencers", "dinosaur": "dinosaurs",
    "volcano": "volcanoes", "asteroid": "asteroids", "exoplanet": "exoplanets",
    "math": "mathematics", "maths": "mathematics", "nobel prize": "nobel prizes",
    "nasa": "space science", "soccer": "football", "wildfire": "wildfires",
    "protest": "protests", "protesters": "protests",
    # No "flood": "a flood of new apps". "computer virus" is software, and
    # ties `infectious disease` at depth two, winning by name.
    "computer virus": "cybersecurity",
    "animal behaviour": "animal behavior",
    "human behaviour": "human behavior", "labour unions": "labor unions",
    "trade unions": "labor unions", "pope": "catholic church",
    "vatican": "catholic church", "opioid": "opioids",
    "global warming": "climate change", "olympics": "olympic sport",
    # §751: the picture audit's probe - subjects every news day names that
    # the tree could not place, in the writer's words and the headline's.
    # Singular storms only: "Hurricanes" is the hockey team (`LEFT_TO_GROW`).
    "hurricane": "tropical storms", "hurricane season": "tropical storms",
    "tropical storm": "tropical storms", "typhoon": "tropical storms",
    "typhoons": "tropical storms",
    "heat wave": "heat waves", "heatwave": "heat waves",
    "heatwaves": "heat waves", "winter storm": "winter storms",
    # No "blizzard" (Activision Blizzard) and no "cyclone" (a roller
    # coaster, Iowa State): each filed other stories as weather.
    "snowstorm": "winter storms",
    "cryptocurrency": "crypto", "cryptocurrencies": "crypto",
    "bitcoin": "crypto", "ethereum": "crypto", "stablecoins": "crypto",
    "monetary policy": "central banks", "rate cut": "interest rates",
    "rate cuts": "interest rates", "rate hike": "interest rates",
    "rate hikes": "interest rates",
    "mortgage": "mortgage rates", "mortgages": "mortgage rates",
    "movie": "film", "movies": "film",
    "streaming services": "streaming business",
    "streaming service": "streaming business",
    "streaming platforms": "streaming business",
    "streaming wars": "streaming business", "netflix": "streaming business",
    "spaceflight": "space technology", "space flight": "space technology",
    "rocket launch": "space technology", "rocket launches": "space technology",
    "spacex": "reusable rockets", "starship": "reusable rockets",
    "iphone": "smartphones", "iphones": "smartphones",
    "ozempic": "weight loss drugs", "wegovy": "weight loss drugs",
    "mounjaro": "weight loss drugs", "zepbound": "weight loss drugs",
    "concert tour": "live touring", "stadium tour": "live touring",
    "stadium dates": "live touring", "tour dates": "live touring",
    "oil tanker": "shipping industry", "oil tankers": "shipping industry",
    "container ships": "shipping industry",
    "shipping lanes": "shipping industry",
    "climbing gym": "rock climbing", "climbing gyms": "rock climbing",
    "bouldering": "rock climbing",
}


def rows() -> list[tuple[str, str]]:
    """Every seed node as `(phrase, parent_id)`, parents before children.

    Flattened here rather than at every call site, because the order is
    load-bearing: `categories.mint` computes a node's depth from its parent's,
    so a child minted first would be minted at depth 1 under a parent that
    does not exist yet and never corrected.
    """
    out: list[tuple[str, str]] = []

    def walk(subtree: dict, parent: str) -> None:
        for phrase, children in subtree.items():
            out.append((phrase, parent))
            walk(children, phrase)

    for facet, subtree in SEED.items():
        walk(subtree, facet)
    return out
