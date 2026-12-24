"""Build a single self-contained HTML file of the FAM interface.

Why this exists: reviewing the app on a phone used to mean running the server,
being on the same wifi, and finding the laptop's LAN address - or looking at
screenshots, which cannot be tapped. This produces one file with no backend,
no build step and no install, which can be published somewhere and opened on a
phone in one tap.

What it is honest about: it is the *interface*, not the product. There is no
model behind it, so scripts are canned and audio is generated silence at the
right length. Transport controls, progress, swipes, mixes, the topic picker
and the feeds are all real code doing real work against fake data - which is
exactly the layer worth checking on a phone. Anything about writing quality or
time-to-first-audio has to be checked against the real server.

    python preview/build_preview.py            # -> preview/fam-preview.html
"""
from __future__ import annotations

import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"
OUT = ROOT / "preview" / "fam-preview.html"
#: Same page, minus the outer document tags, for publishing as an Artifact.
#: The Artifact host supplies <!doctype>, <head> and <body> itself, so a full
#: document here would nest one inside another and render as text.
OUT_ARTIFACT = ROOT / "preview" / "fam-artifact.html"


def _catalog(episodes: list) -> list:
    """`app.myfam_catalog`'s order, without importing the server."""
    import re as _re

    def key(title):
        folded = _re.sub(r"^[^0-9a-z]+", "", (title or "").casefold())
        first = folded[:1]
        letter = first.upper() if "a" <= first <= "z" else "#"
        return ("~" if letter == "#" else letter, folded)

    out = []
    for e in sorted(episodes, key=lambda e: key(e.get("title") or e["query"])):
        title = e.get("title") or e["query"]
        letter = key(title)[0]
        out.append({"query": e["query"], "title": title,
                    "minutes": e["minutes"], "plays": e.get("plays", 0),
                    "sourced_age_seconds": 0, "explicit": False,
                    "letter": "#" if letter == "~" else letter})
    return out


def _follow_tree() -> dict:
    """`topics.follow_tree()` over a freshly seeded category tree, so the
    preview offers what a deployment does on its first day whatever this
    machine's own tree has grown."""
    import tempfile

    sys.path.insert(0, str(ROOT))
    import categories
    import topics as topics_mod

    was = topics_mod._CATEGORIES
    with tempfile.TemporaryDirectory() as folder:
        store = categories.CategoryStore(str(pathlib.Path(folder) / "tree.db"))
        categories.apply_seed(store)
        topics_mod._CATEGORIES = store
        topics_mod.reset_topic_tags()
        try:
            # Every league's sides, as the server lists them (§894), and
            # each entry's drawing (§896), as `/api/follow/tree` names them.
            import followable_teams
            import subject_icons

            # The catalogue's drawings ride along (`icons`, §926), as there.
            tree = dress_follow_tree(subject_icons.dress_follow_tree(json.loads(json.dumps(
                followable_teams.dress_follow_tree(topics_mod.follow_tree()))),
                catalogue=[i.label for i in topics_mod.INTEREST_CATALOGUE]))
            # College Sports (§920), as `/api/follow/tree` adds it, with
            # whatever school logos the preview embeds.
            return {**tree, "college": _college_block()}
        finally:
            topics_mod._CATEGORIES = was
            topics_mod.reset_topic_tags()


def _college_block() -> dict:
    """`college_sports.follow_block` with the preview's embedded logos."""
    import college_sports
    import episode_logos

    by = {l["key"]: l["url"] for l in preview_logos()
          if l.get("league") in ("ncaaf", "ncaab", "ncaaw") and not l.get("mark")}
    return college_sports.follow_block(lambda name: by.get(episode_logos._key(name), ""))  # noqa: SLF001


#: The follow endpoints both preview builds answer in the page (§696). The
#: preview row mirrors `topics.follow_preview`: what is held about the chosen
#: subjects, and since §720 no composed "What's New This Week" tile - a
#: fixture holds no stories, so the row says so. The server's are the real ones.
def _preview_teams() -> list:
    """The team search's list (§731), from the tree's own seed, as
    `/api/teams/search` names them."""
    sys.path.insert(0, str(ROOT))
    import category_seed

    leagues = (("NFL", category_seed.NFL_TEAMS), ("NBA", category_seed.NBA_TEAMS),
               ("MLB", category_seed.MLB_TEAMS), ("NHL", category_seed.NHL_TEAMS))
    out = []
    for name, node in sorted(category_seed.all_teams().items()):
        league = next((label for label, roster in leagues if node and node in roster), "")
        # A team the tree leaves out has its league by name (§747).
        league = league or next((key.upper() for key, names in category_seed.LEFT_LEAGUE.items()
                                 if name in names), "")
        out.append({"name": " ".join(w if w[:1].isdigit() else w.capitalize()
                                     for w in name.split()),
                    "league": league})
    return out


FOLLOW_JS = """
    var PREVIEW_GAME = { id: "game-preview-nuggets-warriors", title: "Nuggets vs Warriors",
      query: "a preview of the NBA game between the Denver Nuggets and the Golden State Warriors",
      league: "NBA", tags: ["sports"], follow: [],
      card: { state: "scheduled", home: "Golden State Warriors", away: "Denver Nuggets",
              home_abbr: "GS", away_abbr: "DEN", home_score: null, away_score: null,
              detail: "", starts_utc: "02:00",
              odds: { spread: "Nuggets -2.5", favourite: "Denver Nuggets", win_percent: 58, total: "O/U 228.5" } } };
    function previewLeader(name, num, pos, value, sub) {
      return { name: name, number: num, pos: pos, value: value, sub: sub };
    }
    // Baseball's page (§866): starting pitchers first. Layout only - these
    // figures are placeholders, not anybody's season.
    var PREVIEW_MLB_GAME = { id: "game-preview-red-sox-yankees", title: "Red Sox vs Yankees",
      query: "a preview of the MLB game between the Boston Red Sox and the New York Yankees",
      league: "MLB", tags: ["sports"], follow: [],
      card: { state: "scheduled", home: "New York Yankees", away: "Boston Red Sox",
              home_abbr: "NYY", away_abbr: "BOS", home_score: null, away_score: null,
              detail: "", starts_utc: "23:05",
              odds: { spread: "NYY -1.5", favourite: "New York Yankees", win_percent: 56, total: "O/U 8.5" } } };
    var PREVIEW_MLB = {
      league: "mlb", kind: "mlb", home_record: "94-68", away_record: "89-73",
      home_abbr: "NYY", away_abbr: "BOS", source: "BALLDONTLIE", as_of: null,
      odds: PREVIEW_MLB_GAME.card.odds,
      sections: [
        { kind: "leaders", title: "Starting pitchers", unit: "ERA \u00b7 record", rows: [
          { label: "Probable", away: previewLeader("Sample Starter", "50", "SP", "3.12", "13-8 record"),
            home: previewLeader("Sample Ace", "45", "SP", "2.91", "14-6 record") } ] },
        { kind: "leaders", title: "Season leaders", unit: "This season", rows: [
          { label: "Batting average", away: previewLeader("Sample Hitter", "2", "SS", ".301", "176 H, 585 AB"),
            home: previewLeader("Sample Slugger", "99", "RF", ".322", "175 H, 543 AB") },
          { label: "Home runs", away: previewLeader("Sample Power", "28", "1B", "35", ".268 AVG, 102 RBI"),
            home: previewLeader("Sample Slugger", "99", "RF", "51", ".322 AVG, 130 RBI") },
          { label: "ERA", away: previewLeader("Sample Starter", "50", "SP", "3.12", "13-8, 176.2 IP"),
            home: previewLeader("Sample Ace", "45", "SP", "2.91", "14-6, 182.1 IP") },
          { label: "RBI", away: previewLeader("Sample Power", "28", "1B", "102", "35 HR, .268 AVG"),
            home: previewLeader("Sample Slugger", "99", "RF", "130", "51 HR, .322 AVG") } ] },
        { kind: "bars", title: "Team stats", rows: [
          { label: "Runs per game", kind: "split", away: "4.81", home: "5.10", home_share: 51.5 },
          { label: "Runs allowed per game", kind: "split", away: "4.32", home: "3.95", home_share: 47.8 },
          { label: "Batting average", kind: "split", away: ".252", home: ".256", home_share: 50.4 },
          { label: "Home runs", kind: "split", away: "196", home: "231", home_share: 54.1 },
          { label: "ERA", kind: "split", away: "3.98", home: "3.70", home_share: 48.2 } ] } ] };
    // Hockey's page with its goaltenders' table, and football's with sacks
    // and tackles (§871). Layout only - placeholder figures.
    var PREVIEW_NHL_GAME = { id: "game-preview-bruins-rangers", title: "Bruins vs Rangers",
      query: "a preview of the NHL game between the Boston Bruins and the New York Rangers",
      league: "NHL", tags: ["sports"], follow: [],
      card: { state: "scheduled", home: "New York Rangers", away: "Boston Bruins",
              home_abbr: "NYR", away_abbr: "BOS", home_score: null, away_score: null,
              detail: "", starts_utc: "00:00", odds: null } };
    var PREVIEW_NHL = {
      league: "nhl", kind: "nhl", home_record: "17-10-3", away_record: "15-12-4",
      home_abbr: "NYR", away_abbr: "BOS", source: "BALLDONTLIE", as_of: null, odds: null,
      sections: [
        { kind: "leaders", title: "Scoring leaders", unit: "Season totals", rows: [
          { label: "Points", away: previewLeader("Sample Center", "63", "C", "38", "14 G, 24 A"),
            home: previewLeader("Sample Wing", "93", "R", "35", "15 G, 20 A") },
          { label: "Goals", away: previewLeader("Sample Sniper", "88", "R", "17", "6 PPG, 101 S"),
            home: previewLeader("Sample Wing", "93", "R", "15", "5 PPG, 92 S") },
          { label: "Assists", away: previewLeader("Sample Center", "63", "C", "24", "9 PPA, 4 +/-"),
            home: previewLeader("Sample Playmaker", "10", "C", "22", "8 PPA, -2 +/-") } ] },
        { kind: "table", title: "Goaltenders", columns: ["GP", "W-L-OT", "GAA", "SV%", "SO"], rows: [
          { side: "away", person: previewLeader("Sample Keeper", "1", "G", "", ""), cells: ["24", "13-8-2", "2.61", ".912", "2"] },
          { side: "away", person: previewLeader("Sample Backup", "35", "G", "", ""), cells: ["8", "2-4-2", "3.10", ".897", "0"] },
          { side: "home", person: previewLeader("Sample Starter", "31", "G", "", ""), cells: ["26", "15-8-2", "2.34", ".921", "3"] },
          { side: "home", person: previewLeader("Sample Relief", "40", "G", "", ""), cells: ["5", "2-2-1", "2.95", ".903", "0"] } ] },
        { kind: "bars", title: "Team stats", rows: [
          { label: "Goals for per game", kind: "split", away: "3.10", home: "3.33", home_share: 51.8 },
          { label: "Power play %", kind: "pct", away: "21.4%", home: "24.0%", away_fill: 21.4, home_fill: 24.0 } ] } ] };
    var PREVIEW_MATCHUP = {
      league: "nba", kind: "nba", home_record: "12-10", away_record: "12-9",
      home_abbr: "GS", away_abbr: "DEN", source: "BALLDONTLIE", as_of: null,
      odds: PREVIEW_GAME.card.odds,
      sections: [
        { kind: "leaders", title: "Season leaders", unit: "Avg. per game", rows: [
          { label: "Points", away: previewLeader("J. Murray", "27", "G", "26.1", "50.6 FG%, 89.3 FT%"),
            home: previewLeader("Y. Lendeborg", "1", "F", "18.9", "44.8 FG%, 74.2 FT%") },
          { label: "Rebounds", away: previewLeader("N. Jokic", "15", "C", "11.2", "9.0 DRPG, 2.2 ORPG"),
            home: previewLeader("Y. Lendeborg", "1", "F", "7.5", "4.7 DRPG, 2.8 ORPG") },
          { label: "Assists", away: previewLeader("N. Jokic", "15", "C", "9.0", "3.5 TOPG, 36.9 MPG"),
            home: previewLeader("D. Green", "23", "F", "5.9", "2.5 TOPG, 25.7 MPG") } ] },
        { kind: "bars", title: "Team stats", rows: [
          { label: "Points", kind: "split", away: "114.8", home: "112.0", home_share: 49.4 },
          { label: "Points against", kind: "split", away: "109.3", home: "112.7", home_share: 50.8 },
          { label: "Field goal %", kind: "pct", away: "45.0%", home: "46.0%", away_fill: 45, home_fill: 46 },
          { label: "Rebounds", kind: "split", away: "46.4", home: "43.2", home_share: 48.2 },
          { label: "Assists", kind: "split", away: "24.8", home: "26.7", home_share: 51.8 },
          { label: "Blocks", kind: "split", away: "5.6", home: "5.4", home_share: 49.1 },
          { label: "Steals", kind: "split", away: "7.0", home: "9.7", home_share: 58.1 } ] } ] };
    // Explore's live rails (§726, §731): this page holds no scores and no
    // prices, so both rails are empty - their headings and searches still
    // draw. The team search is the tree's own list; a stock search needs
    // Tiingo, which a preview never reaches.
    // One sample game, so a card can be tapped through to its matchup page
    // (§865). Its figures are the owner's own screenshot of the game's
    // page; a preview shows layout, never data.
    // One sample price (§887), so a card can be tapped through to its stock
    // page: the owner's Marvell, figures made up - layout, never data.
    var mkNow = Math.floor(Date.now() / 1000);
    var PREVIEW_QUOTE = { id: "quote-MRVL", symbol: "MRVL", name: "Marvell Technology", price: 84.12,
      change: 3.41, open: true, as_of: mkNow - 300, closed_at: 0, title: "Marvell Technology stock today",
      query: "why Marvell Technology stock moved today", tags: ["money", "markets", "stock market"], follow: [] };
    if (path === "/api/live/stock") {
      var mkCloses = [], mkDay = 86400, mkAt = Math.floor(mkNow / mkDay) * mkDay - 30 * mkDay;
      [74.2, 75.1, 73.8, 72.9, 74.6, 76.3, 77.0, 76.1, 78.4, 79.2, 78.8, 80.5, 79.7, 81.1,
       82.6, 81.9, 80.4, 79.8, 81.3, 81.35].forEach(function (c, i) { mkCloses.push([mkAt + i * mkDay * 1.5, c]); });
      mkCloses.push([mkNow - 300, 84.12]);
      // §892: the four ranges, made up the same way - a wavy line from a
      // start to the shown price, in the market's own steps.
      var mkLine = function (stamps, from, to, swing) {
        return stamps.map(function (t, i) {
          var f = i / (stamps.length - 1);
          return [t, Math.round((from + (to - from) * f + swing * (1 - f) * Math.sin(i * 0.9) * Math.sin(i * 0.23 + 1)) * 100) / 100];
        });
      };
      var mkSession = Math.floor(mkNow / mkDay) * mkDay + 14.5 * 3600, mkSteps = function (start, n, step) {
        var out = []; for (var k = 0; k < n; k++) out.push(start + k * step); return out; };
      var mkWeek = [];
      var mkDays = [];
      for (var mkD = 0; mkDays.length < 5; mkD++) {
        var mkWd = new Date((mkSession - mkD * mkDay) * 1000).getUTCDay();
        if (mkWd > 0 && mkWd < 6) mkDays.unshift(mkSession - mkD * mkDay); }
      mkDays.forEach(function (start) { mkWeek = mkWeek.concat(mkSteps(start, 14, 1800)); });
      var mkHalf = []; for (var mkK = 125; mkK >= 0; mkK--) mkHalf.push(mkAt + 30 * mkDay - mkK * mkDay * 1.45);
      var mkRanges = {
        "1D": { points: mkLine(mkSteps(mkDays[4], 79, 300), 81.6, 84.12, 0.9), base: 81.35 },
        "1W": { points: mkLine(mkWeek, 78.3, 84.12, 1.6) },
        "1M": { points: mkCloses },
        "6M": { points: mkLine(mkHalf, 66.4, 84.12, 4.5) } };
      ["1W", "1M", "6M"].forEach(function (k) { mkRanges[k].base = mkRanges[k].points[0][1]; });
      return json({ symbol: "MRVL", why: "", credit: "Market data powered by Tiingo.", closes: mkCloses, ranges: mkRanges,
        quote: { price: 84.12, change: 3.41, open_price: 81.6, high: 84.9, low: 81.2, prev_close: 81.35,
          volume: 18400000, open: true, as_of: mkNow - 300, closed_at: 0 } });
    }
    if (path === "/api/explore/live") return json({ sports: [PREVIEW_GAME, PREVIEW_MLB_GAME, PREVIEW_NHL_GAME], markets: [PREVIEW_QUOTE], signed_in: true });
    if (path === "/api/live/matchup") return json(qs.get("home") === PREVIEW_MLB_GAME.card.home ? PREVIEW_MLB
      : qs.get("home") === PREVIEW_NHL_GAME.card.home ? PREVIEW_NHL : PREVIEW_MATCHUP);
    // §747: the page's minute poll - nothing held, so nothing moves.
    if (path === "/api/live/now") return json({ teams: [], quotes: [], lines: [] });
    if (path === "/api/teams/search") {
      var tsWords = String(qs.get("q") || "").toLowerCase().split(/\\s+/).filter(Boolean);
      var tsRows = PREVIEW_TEAMS.filter(function (t) {
        var said = t.name.toLowerCase().split(/\\s+/);
        return tsWords.every(function (w) {
          return said.some(function (x) { return x.indexOf(w) === 0; }); });
      }).map(function (t) { return { name: t.name, league: t.league, following: false,
                                    groups: t.league ? [t.league] : [], conference: "" }; });
      // §769: every team, and the top row with a league to follow. A
      // preview holds no colleges and no poll, so no second row is drawn.
      var tsLeagues = ["NFL", "NBA", "MLB", "NHL"].map(function (l) {
        return { key: l, label: l, follow: l, following: false, conferences: [], top25: [] }; });
      return json({ teams: tsWords.length ? tsRows.slice(0, 12) : tsRows,
                    leagues: tsLeagues, signed_in: true });
    }
    if (path === "/api/markets/search") {
      return json({ error: "Stock prices aren\u2019t available in this preview." }, 503);
    }
    if (path === "/api/follow/remove" && method === "POST") {
      return json({ topics: [], following: false });
    }
    if (path === "/api/follow/preview" && method === "POST") {
      return json({ topics: [] });
    }
    if (path === "/api/follow/suggest") return json({ topic: "" });
    if (path === "/api/follow/mix" && method === "POST") {
      return json({ mix: null, made: false });
    }
"""


def follow_js() -> str:
    """`FOLLOW_JS` with the team list it searches (§731)."""
    return ("    var PREVIEW_TEAMS = " + json.dumps(_preview_teams()) + ";\n" + FOLLOW_JS)


def load_fixtures() -> dict:
    """Canned API responses, built from the real bank so the preview shows the
    same topics the app would. Imported rather than duplicated - a fixture that
    drifts from the code is worse than no fixture."""
    sys.path.insert(0, str(ROOT))
    import consent as consent_mod
    import entitlements
    import moderation as moderation_mod
    import mixes as mixes_mod
    import preferences as prefs_mod
    import stories as stories_mod
    import topics as topics_mod
    import trending as trending_mod
    import sharing

    bank = [t.as_dict() for t in topics_mod.TOPIC_BANK]
    by_id = {t["id"]: t for t in bank}

    # What a live story tile looks like, produced by the real conversion
    # rather than described here. Templated rather than composed - no model
    # runs at build time - which is exactly the tile a deployment with no API
    # key serves, so the preview shows the floor of the feature rather than
    # its best case.
    live_tiles = [
        t.as_dict() for t in topics_mod.topics_from_stories([
            stories_mod.template(stories_mod.Signal(
                subject=item.subject, observation=item.why_now,
                domain=stories_mod.ATTENTION, source="fixture feed",
                tags=topics_mod.tags_for_text(f"{item.subject} {item.query}"),
                strength=max(0.2, 1.0 - 0.1 * max(0, item.rank - 1)),
                suggested_query=item.query, suggested_angle=item.why_now))
            for item in trending_mod.FakeTrendingSource.SUBJECTS_AS_ITEMS()
        ])
    ]

    # **Trending, as the story pool builds it since §135**: real clustered
    # stories ranked by how many outlets run them, worldwide and region by
    # region, and a game carrying its score line. Invented, like every
    # fixture here, and run through the real conversion and the real ranker
    # - `rank_world` for the rail and `trending_groups` for "View more" - so
    # the preview shows the page those functions build rather than a
    # description of it. Ranked for a listener in the United States.
    import geography

    def trending_story(subject, title, angle, coverage, countries, tags,
                       domain=stories_mod.ATTENTION, live_line="",
                       live_status="", hint=""):
        scope, key, label = geography.scope_for(countries, hint)
        return stories_mod.Story(
            subject=subject, title=title, angle=angle,
            query=f"{subject}: what is happening and why it matters",
            domain=domain, source="fixture feed", tags=tuple(tags),
            strength=min(1.0, 0.25 + coverage / 60.0),
            first_seen=__import__("time").time() - 3600,
            shelf_life=stories_mod.DOMAIN_SHELF_LIFE[domain],
            countries=tuple(countries), coverage=coverage, region_hint=hint,
            geo_scope=scope, geo_key=key, geo=label,
            live_line=live_line, live_status=live_status,
            live_as_of=__import__("time").time() - 300 if live_line else 0.0)

    everywhere = (("united states", 0.35), ("united kingdom", 0.25),
                  ("india", 0.2), ("japan", 0.2))
    trending_stories = [
        trending_story("the ceasefire talks in Cairo", "The Ceasefire Talks",
                       "What each side is actually asking for", 58,
                       everywhere, ("world",)),
        trending_story("the chip export rules", "The New Chip Export Rules",
                       "Who they hit, and who they miss", 41, everywhere,
                       ("tech",)),
        trending_story("Chiefs vs Bills", "Chiefs vs Bills",
                       "The matchup inside the matchup", 22,
                       (("united states", 1.0),), ("sports",),
                       domain=stories_mod.SPORTS,
                       live_line="Live \u00b7 Chiefs 21\u201314 Bills \u00b7 Third Quarter",
                       live_status="in_progress"),
        trending_story("the Ohio school funding vote", "Ohio's School Funding Vote",
                       "Why a state budget fight went national", 14,
                       (("united states", 1.0),), ("world",)),
        trending_story("the French rail strike", "France's Rail Strike",
                       "What the unions want this time", 19,
                       (("france", 0.8), ("united kingdom", 0.2)), ("world",)),
        trending_story("the Delhi heatwave", "The Delhi Heatwave",
                       "How hot a city can get before it stops", 16,
                       (("india", 1.0),), ("science",)),
        trending_story("the Bank of Japan decision", "The Bank of Japan's Move",
                       "Why the yen cares more than anyone", 12,
                       (("japan", 0.7), ("south korea", 0.3)), ("money",)),
    ]
    trending_tiles = topics_mod.topics_from_stories(trending_stories)
    trending_rail = [t.as_dict() for t in topics_mod.rank_world(
        trending_tiles, "US")]
    trending_view = [
        {"key": g["key"], "label": g["label"], "yours": g["yours"],
         "topics": [dict(x.as_dict(), cached=False) for x in g["topics"]]}
        for g in topics_mod.trending_groups(trending_tiles, "US")]

    def section(key, title, ids):
        # A live story tile is passed through as a dict - its inventory is not
        # the bank - and a bank id is looked up. **Copied either way**: the
        # same tile can be listed on two rails and the same bank entry is in
        # `/api/topics` as well, so a caller marking one `cached` would
        # otherwise mark it everywhere it appears.
        topics = [dict(t if isinstance(t, dict) else by_id[t])
                  for t in ids if isinstance(t, dict) or t in by_id]
        return {"key": key, "title": title, "topics": topics, "empty_reason": ""}

    # Keyed by section rather than zipped against SECTIONS in order. The zip
    # was silently truncating: a fourth section arrived and the fixture kept
    # producing three, so the preview showed a page the code no longer builds
    # and the smoke test blamed the interface. A missing key now fails loudly
    # here, where the fixture is, instead of vanishing.
    myfam_picks = {
        # Two live stories in front of the bank, because Made for you is the
        # one rail that draws on both inventories and a fixture showing only
        # one of them previews half the rail.
        "from_history": (live_tiles[:2]
                         + ["chip-supply", "energy-grid", "founder-motivation",
                            "hormuz"]),
        "might_like": ["hollywood-comebacks", "food-supply", "anxiety-loop",
                       "training-load", "pricing-psychology"],
        "followers": ["stadium-money", "sleep-science", "space-race", "longevity-claims"],
        # The crowd row leads with what is already written, so a few of these
        # carry `cached` - the badge and the ordering are the whole point of
        # that rail and are invisible on a fixture that marks none.
        #
        # These are bank topics and that is still consistent with the rule
        # that this row holds plays and nothing else: the whole fixture is a
        # *used* deployment seen by a guest, so listeners have played these
        # and a guest is who the bank is offered to. A fixture of an empty
        # deployment would preview four empty rails, which is a real state
        # and a useless thing to check a layout against.
        "most_played": ["ai-agents", "fed-next-move", "housing-market",
                        "operator-ceos", "habits-research", "transfer-window"],
        # The world row. Built from the live story pool's own conversion
        # rather than the bank, because its whole point is that its inventory
        # is not FAM's - and a fixture that drew it from the bank would
        # preview a page the app cannot build. These are invented, like every
        # other fixture here, and the preview's own badge says the page is
        # running on fixtures.
        # The ones Made for you did not claim. The real feed fills the
        # personal rail first and gives this what is left, because the two
        # draw on one pool now and a page showing the same tile twice reads as
        # a bug - so a fixture that repeated them would preview a page the app
        # does not build.
        "world_trending": trending_rail,
        # What this listener was shown last week and did not take. Eight,
        # because the rail's own size is eight and a fixture that showed six
        # would preview a shorter row than the app builds. Bank topics only:
        # a live story that was offered last week has usually expired and
        # fallen out of the pool by now, and the real rail cannot resolve one
        # it no longer holds - so neither should the preview.
        "missed": ["sleep-science", "longevity-claims", "song-breaks-internet",
                   "restaurant-scene", "space-race", "morning-mindset",
                   "the-trade", "pricing-psychology"],
    }
    missing = [k for k, _ in topics_mod.SECTIONS if k not in myfam_picks]
    if missing:
        raise SystemExit(
            f"the myFAM fixture has no topics for {', '.join(missing)} - add "
            f"them to myfam_picks, or the preview shows fewer rails than the "
            f"app builds")
    myfam = {
        "personalised": True,
        "minutes": 2,
        "sections": [section(key, title, myfam_picks[key])
                     for key, title in topics_mod.SECTIONS],
    }
    # What the two cached rows look like on a seeded deployment. Invented,
    # like every fixture here, and marked on the rows that would really carry
    # it - a "ready" badge on Trending would preview a page the app does not
    # build, because that row's tiles are new by construction.
    for row in myfam["sections"]:
        if row["key"] == "most_played":
            for index, tile in enumerate(row["topics"]):
                tile["cached"] = index < 3
        # Friends' faces (§363, §393) on a few cards, as `/api/myfam` marks
        # them: a count and up to three face indexes on the tiles a friend
        # played, no field on the rest.
        if row["key"] in ("from_history", "followers"):
            for index, tile in enumerate(row["topics"][:3]):
                tile["friends_faces"] = ([0, 1, 2, 3], [3], [1, 2, 0])[index]
                tile["friends_listened"] = len(tile["friends_faces"])
    myfam["friend_faces"] = [
        {"name": "Maya Ortiz", "handle": "maya", "avatar": ""},
        {"name": "Jonah Reed", "handle": "jonah", "avatar": ""},
        {"name": "Priya Shah", "handle": "priya", "avatar": ""},
        {"name": "Sam Cole", "handle": "samc", "avatar": ""},
    ]

    # Through the real `mixes.clean_items`, so a fixture mix is exactly the
    # shape the server stores - followed subjects, one narrowed to a team and
    # beside the whole league, an older bank episode, a typed topic (§137).
    def mix(mix_id, name, entries, public=False):
        return mixes_mod.Mix(mix_id, "preview", name, mixes_mod.clean_items(entries),
                             0, 0, public).as_dict()

    mixes = {
        "mixes": [
            mix("m1", "Morning", ["f:stocks~Nvidia", "f:ai", "fed-next-move"],
                public=True),
            mix("m2", "At the gym", ["f:nfl~Eagles", "f:nfl", "f:basketball~Lakers"]),
            mix("m3", "Wind down", ["sleep-science",
                                    {"query": "what my council is doing about the high street"}]),
        ],
        "starters": [{"name": n, "topic_ids": list(i)} for n, i in mixes_mod.STARTER_MIXES],
    }
    # dailyFAM's order (§995, `mixes.top_for_user`): three of the four
    # places, so the "Create playlist" tile shows too.
    for place, one in enumerate(mixes["mixes"], 1):
        one["top"] = place
    # What changed since the listener last heard each mix (§545), the shape
    # `app._mix_signals` serves: R5 on Morning's card (trending) and At the
    # gym's (a result in), Q5's bubbles on the items. Invented, like every
    # fixture; the pictures are crops of the landing page's own tiles.
    _signal_fixtures(mixes["mixes"])

    # Other listeners' public mixes, for DailyFAM's search and their
    # profiles - the shape `/api/mixes/public` answers in, owner included.
    def public_mix(mix_id, name, entries, owner):
        body = mix(mix_id, name, entries, public=True)
        body.pop("topics", None)
        for item in body["items"]:
            if item.get("custom"):
                item["subtitle"] = "Typed in by @" + owner[1]
        return dict(body, owner={"name": owner[0], "handle": owner[1], "avatar": ""},
                    mine=False, added=False)

    public_mixes = {"mixes": [
        public_mix("pb1", "Gym", ["f:nfl~Eagles", "f:ai",
                                  {"query": "AI updates", "title": "AI updates"}],
                   ("Beth Solomon", "beth")),
        public_mix("pb2", "Morning brief", ["f:stocks~Nvidia", "f:news"],
                   ("Mike Solomon", "mike")),
        public_mix("pb3", "Wind down", ["f:music", "f:space"],
                   ("Rachel Solomon", "rachel")),
        public_mix("pb4", "Game day", ["f:nfl", "f:basketball~Lakers"],
                   ("Nadia Okoro", "nadia")),
        public_mix("pb5", "Morning", ["f:health", "f:ai"],
                   ("Beth Solomon", "beth")),
    ]}

    # One card carries a friend's vibe, which is the whole of that tag: a
    # friend both generated the episode and vibed it. The others do not, so
    # the preview shows both states rather than one.
    explore = {"episodes": [
        {"query": q, "title": q[:1].upper() + q[1:], "minutes": m,
         "plays": p, "thread": th, "age_seconds": age,
         "vibed": m == 5,
         **({"vibed_by": {"name": "Rachel Solomon", "handle": "rachels",
                          "avatar": ""}} if m == 5 else {})}
        for q, m, p, th, age in [
            ("why the strait of hormuz moves the oil price", 3, 4,
             "why the shipping lanes run through Omani water", 140),
            ("what habit research actually shows about lasting change", 2, 2,
             "why streaks break in the third week", 900),
            ("how reusable rockets changed the economics of spaceflight", 5, 7,
             "what happens when launch gets cheaper than shipping", 4000),
            ("a good mindset for when I wake up in the morning", 1, 3,
             "why a flat morning cortisol curve might mean burnout", 9000),
            ("what the Federal Reserve is likely to do about interest rates", 3, 9,
             "who actually loses when rates stay high", 30000),
            ("how a city's food supply chain actually works", 4, 1,
             "the three days of stock nobody plans for", 100000),
        ]
    ]}

    # The Topic screen's episodes, per facet, decided at build time by the
    # same tagging the server's `/api/interest` uses: finished episodes from
    # the Explore fixture first, then the bank as the evergreen tail.
    interest = {}
    for tag in topics_mod.TAG_LABELS:
        cards = []
        for ep in explore["episodes"]:
            if tag in topics_mod.tags_for_text(ep["query"]):
                cards.append({"query": ep["query"], "title": ep["title"],
                              "minutes": ep["minutes"], "source": "cache",
                              "age_seconds": ep["age_seconds"]})
        for t in topics_mod.TOPIC_BANK:
            if tag in topics_mod.topic_tags(t):
                cards.append({"query": t.query, "title": t.title, "minutes": 0,
                              "source": "bank", "age_seconds": None,
                              "angle": t.subtitle})
        interest[tag] = cards

    # Categories as filter chips (the 11.3 packet): `/api/categories`'s
    # shape with the eight facets and nothing followed, and each facet's
    # episodes today from the Explore fixture and the bank, most played
    # first - so the chips have something to filter to in a preview.
    categories = {"facets": [{"id": tag, "label": label, "children": []}
                             for tag, label in topics_mod.TAG_LABELS.items()],
                  "all": [], "mine": [], "saved": False}
    category_pages = {}
    for tag, label in topics_mod.TAG_LABELS.items():
        rows = [{"query": c["query"], "title": c["title"],
                 "minutes": c["minutes"] or 1.5, "plays": 0, "key": "",
                 "mixes": 0, "popularity": 0, "made_age_seconds": 0,
                 "sourced_age_seconds": 0, "explicit": False, "node": tag,
                 "node_label": label, "thumb": "", "trending": False,
                 "hook": c.get("angle", "")}
                for c in interest.get(tag, [])][:14]
        for row in rows:
            row["plays"] = next((e["plays"] for e in explore["episodes"]
                                 if e["query"] == row["query"]), 0)
        rows.sort(key=lambda row: -row["plays"])
        category_pages["/api/categories/episodes:" + tag] = {
            "id": tag, "label": label, "facet": tag, "sort": "popular", "q": "",
            "subcategories": [], "episodes": rows}
    # Explore's "All" (§691): a couple from every facet, one row a story,
    # the first few marked as the Trending edition's.
    everything, seen_all = [], set()
    for depth in range(2):
        for page in list(category_pages.values()):
            if depth < len(page["episodes"]):
                row = page["episodes"][depth]
                if row["query"] not in seen_all:
                    seen_all.add(row["query"])
                    everything.append(dict(row, trending=len(everything) < 3))
    category_pages["/api/categories/episodes:all"] = {
        "id": "all", "label": "All", "facet": "", "sort": "trending", "q": "",
        "subcategories": [], "episodes": everything}

    # Explore's lists (§996, §997): `/api/explore/ranked`'s shape. Nobody has
    # listened to anything in a preview, so its numbers only show the layout.
    def _ranked(which, label, rows, places=10):
        return {"list": which, "label": label, "window_days": 7, "empty": "",
                "episodes": [dict(r, rank=n) for n, r in enumerate(rows[:places], 1)],
                "more": [dict(r, rank=0) for r in rows[places:]]}
    category_pages["/api/explore/ranked:most_played"] = _ranked(
        "most_played", "Most Played", everything)
    category_pages["/api/explore/ranked:friends"] = _ranked(
        "friends", "What your friends are listening to", everything[4:9])
    for tag, label in topics_mod.TAG_LABELS.items():
        category_pages["/api/explore/ranked:" + tag] = _ranked(
            tag, label, category_pages["/api/categories/episodes:" + tag]["episodes"])

    # A guest's page (§154): the evergreen bank on every rail, and the example
    # DailyFAM playlist. Nothing is kept in a preview, so no tile is playable
    # and a guest's tap opens the sign-up sheet exactly as the server's 403
    # would.
    def _unplayable(tiles):
        for tile in tiles:
            tile["cached"] = False
            tile["playable"] = False
        return tiles

    guest_myfam = topics_mod.guest_feed()
    for section in guest_myfam["sections"]:
        _unplayable(section["topics"])
    guest_sections = {}
    for key, _title in topics_mod.SECTIONS:
        body = topics_mod.guest_section(key)
        _unplayable(body["topics"])
        body.update(ready=0, minutes=2)
        guest_sections["/api/myfam/section:guest:" + key] = body
    sample_name, sample_ids = topics_mod.GUEST_SAMPLE_MIX
    sample_items = _unplayable([
        {"id": t.id, "title": t.title, "query": t.query, "custom": False,
         "subtitle": t.subtitle, "icon": t.icon, "daily_prompt": "",
         "prompt": "", "minutes": 2}
        for t in (topics_mod.BANK_BY_ID[i] for i in sample_ids)])

    import time as _time
    import surveys as surveys_mod
    return {
        # The optional surveys (surveys.py), drawn from the real definitions.
        "/api/surveys": {"surveys": [surveys_mod.definition(sid)
                                     for sid in surveys_mod.SURVEYS]},
        "/api/interest": interest,
        "/api/myfam": myfam,
        "/api/myfam:guest": guest_myfam,
        **guest_sections,
        "/api/mixes/sample": {
            "mix": {"id": "sample", "name": sample_name, "sample": True,
                    "items": sample_items, "topics": sample_items,
                    "topic_ids": list(sample_ids), "custom_count": 0,
                    "public": False, "cover": "", "source_id": "",
                    "created_at": 0, "updated_at": 0},
            "note": ("An example playlist. Create an account to make your "
                     "own - named for when you listen, fresh every morning.")},
        # Trending's "View more", grouped by where each story is trending -
        # built by `topics.trending_groups`, as the server builds it (§135).
        "/api/myfam/section:world_trending": {
            "key": "world_trending", "title": "Trending",
            "topics": [x for g in trending_view for x in g["topics"]],
            "groups": trending_view, "ready": 0, "empty_reason": "",
            "personalised": True, "taste_source": "taste"},
        # The sign-up screen's samples, in `/api/welcome`'s shape: the whole
        # tile (title, hook, picture) as the rail draws it (10.1 packet).
        "/api/welcome": {"episodes": [
            {**t.as_dict(), "minutes": 2} for t in topics_mod.TOPIC_BANK[:3]]},
        "/api/mixes": mixes,
        "/api/mixes/public": public_mixes,
        "/api/topics": {"topics": bank},
        # The preview never reads a real file: it stands in for the extraction
        # so the flow and the chips can be exercised on a phone.
        "/api/attach": {"id": "preview-attachment", "kind": "document",
                        "name": "Attached file", "chars": 4200, "url": "",
                        "preview": "A stand-in for extracted text."},
        "/api/explore": explore,
        "/api/categories": categories,
        **category_pages,
        # Search DailyFAM's A to Z catalogue (10.2 feedback), in
        # `/api/myfam/catalog`'s shape: the Explore fixture's episodes by
        # title, each with the letter it is filed under.
        "/api/myfam/catalog": {"episodes": _catalog(explore["episodes"])},
        # The search box's trending searches (10.1 #3): the Explore
        # fixture's questions, most played first, as the server orders them.
        "/api/searches/trending": {"searches": [
            {"query": e["query"], "title": "", "spelled": e["query"],
             "minutes": e["minutes"]}
            for e in sorted(explore["episodes"], key=lambda e: -e["plays"])]},
        # The thread and the episode's own title, from the same call. Both are
        # written by the model on trailing marker lines and read back out of
        # the cache, so a preview with no Claude has to stand in for both -
        # and the title is the whole point of the swap the player does a few
        # seconds in, which a fixture without one would show none of.
        "/api/next": {"thread": "why the shipping lanes run through Omani water",
                      "title": "The Two-Mile Lane That Moves the Oil",
                      "title_final": True,
                      "summary": "Why a strait two miles wide sets the price "
                                 "of a barrel, and what insurers have to do "
                                 "with it."},
        # Resume positions and the typing note are written to the server now
        # (§127). The preview keeps neither; it only has to answer.
        "/api/progress": {"ok": True, "remembered": True, "resumable": True},
        "/api/messages/typing": {"ok": True},
        # Who this episode drew on. Invented, like every fixture here - the
        # point on a phone is the corner cluster, the overlap and the popup,
        # none of which a preview with no sources would ever draw. A live
        # feed and an article read differently in the list, so there is one
        # of each.
        "/api/sources": {
            "known": True,
            "retrievers": ["parallel", "gdelt"],
            "items": [
                {"label": "reuters.com", "kind": "article", "tier": "wire service",
                 "at": "2026-09-16", "title": "Shipping rates climb as tankers reroute",
                 "url": "https://www.reuters.com/"},
                {"label": "ft.com", "kind": "article", "tier": "national paper",
                 "at": "2026-09-16", "title": "Insurers widen the war-risk zone",
                 "url": "https://www.ft.com/"},
                {"label": "apnews.com", "kind": "article", "tier": "wire service",
                 "at": "2026-09-15", "title": "Two more cargoes divert south",
                 "url": "https://apnews.com/"},
                {"label": "Polymarket", "kind": "live", "tier": "live feed",
                 "at": "2026-09-17T08:40:00", "title": "", "url": ""},
            ],
        },
        # The sentences the voice is reading, for live captions. The preview's
        # audio is silence of the right length, so the highlight walks the
        # script on the same clock it would against a real voice.
        # `live` and `done` are what the panel stops polling on now - a poll
        # count could only ever say "we have asked enough times", which is not
        # the same claim as "there is nothing here". The fixture is a finished
        # episode, so it is done.
        "/api/transcript": {"known": True, "live": False, "done": True,
                            "sentences": [
            "Tanker traffic through the strait is down about a fifth this week.",
            "The reason is not the shooting, it is the paperwork.",
            "War-risk insurance is priced daily, and on Monday the underwriters "
            "widened the zone by ninety miles.",
            "That pushed a dozen ships outside the cover they had already paid for.",
            "A captain with no cover does not sail, whatever the cargo is worth.",
            "So the queue at the southern end is now four days long.",
            "Freight rates followed within hours, because the ships that are "
            "still moving can name their price.",
            "The oil price barely moved, which is the part worth sitting with.",
            "Traders have been reading this strait for fifty years and they "
            "price the insurance, not the headlines.",
        ]},
        # Two open threads; the shim seeds two part-heard episodes alongside
        # them, so Go Deeper opens as a full grid rather than one lonely card.
        # "Pick up where you left off": two part-heard episodes and two
        # follow-ups, each with the one-line summary the section draws (§127).
        "/api/godeeper": {
            "resume": [
                {"query": "why everyone is talking about AI agents", "minutes": 7,
                 "seconds": 259, "title": "The Agents Are Coming for Your Inbox",
                 "summary": "What an AI agent actually does, and why every big "
                            "lab shipped one in the same month.", "at": 0},
                {"query": "who actually makes the world's chips", "minutes": 6,
                 "seconds": 50, "title": "Who Actually Makes the World's Chips",
                 "summary": "One company in Taiwan, the machines it cannot live "
                            "without, and why that worries everyone.", "at": 0},
            ],
            "threads": [
                {"thread": "why the shipping lanes run through Omani water",
                 "title": "The Two-Mile Lane That Moves the Oil",
                 "from_title": "Why the Strait of Hormuz Moves the Oil Price",
                 "summary": "Follows on from Why the Strait of Hormuz Moves "
                            "the Oil Price.", "at": 0},
                {"thread": "how NIL money changed college football recruiting",
                 "title": "The New College Football Arms Race",
                 "from_title": "Who Really Pays for a Stadium",
                 "summary": "Follows on from Who Really Pays for a Stadium.",
                 "at": 0},
            ],
            "similar": [],
        },
        # A deployment with a bank of voices (§147, §703: the bank and
        # nothing else, its oldest the one a search starts on). A search is
        # spoken in the one chosen; every
        # other surface draws one per episode, so this is the only list a
        # listener sees.
        "/api/voices": {"voices": [
            {"id": "remote:nova", "label": "Nova", "engine": "remote",
             "detail": "Warm, unhurried"},
            {"id": "remote:ellis", "label": "Ellis", "engine": "remote",
             "detail": "Bright, quick"},
            {"id": "remote:maya", "label": "Maya", "engine": "remote",
             "detail": "Low and steady"},
        ], "default": "remote:nova", "selected": "remote:nova"},
        "/api/voices/choice": {"ok": True},
        # The preview shows a signed-in listener, because that is the state
        # with something to look at - the signed-out one is two buttons.
        "/api/auth/me": {
            "user_id": "preview-listener",
            "email": "ian@example.com",
            "authenticated": True,
        },
        "/api/profile": {
            "listener": "preview-listener", "played": 34, "finished": 21,
            "searched": 12, "open_threads": 2,
            "subjects": ["tech", "money", "science", "health"],
            # The interests row, decided by the server and drawn by the page.
            # Four, ranked by what they listen to - `interests_ranked` is the
            # whole list the editor offers and `interests_source` says whether
            # the four were pinned or chosen, because those look identical on
            # screen and the copy under them is only true of one.
            "interests_max": 5,
            # Under the name (10.7).
            "location": "San Francisco, CA, USA",
            "interests_shown": [
                {"id": "tech", "label": "Technology", "kind": "facet"},
                {"id": "money", "label": "Money & markets", "kind": "facet"},
                {"id": "science", "label": "Science", "kind": "facet"},
                {"id": "health", "label": "Health", "kind": "facet"},
            ],
            "interests_ranked": [
                {"id": "tech", "label": "Technology", "kind": "facet"},
                {"id": "money", "label": "Money & markets", "kind": "facet"},
                {"id": "science", "label": "Science", "kind": "facet"},
                {"id": "health", "label": "Health", "kind": "facet"},
                {"id": "world", "label": "World", "kind": "facet"},
                {"id": "culture", "label": "Culture", "kind": "facet"},
                {"id": "sports", "label": "Sport", "kind": "facet"},
            ],
            "interests_pinned": [],
            "interests_source": "top",
            "since": _time.time() - 63 * 86400,
            # **Unnamed to start**, which is what a first run actually is.
            # It used to be "Ian Solomon" / "iansolomon", so the preview
            # showed a first run to somebody who already had a name and a
            # handle - and offered that name as a placeholder to everybody
            # else. `POST /api/me` fills these in, the way the app does.
            "name": "", "handle": "",
            "joined": _time.time() - 63 * 86400,
            "echo_count": 7,
            # The picture and the follow graph the profile now draws. Both
            # come from the server in the real app - see social.py.
            "avatar": "",
            "follows": {"following": 3, "followers": 2, "friends": 2},
            "mixes": [
                {"id": "m1", "name": "Morning Run", "public": True,
                 "items": [{"id": "x"}] * 14, "topics": [], "topic_ids": [],
                 "custom_count": 0, "created_at": 0, "updated_at": 0},
                {"id": "m2", "name": "Market Watch", "public": True,
                 "items": [{"id": "x"}] * 9, "topics": [], "topic_ids": [],
                 "custom_count": 0, "created_at": 0, "updated_at": 0},
                {"id": "m3", "name": "Kids' Questions", "public": True,
                 "items": [{"id": "x"}] * 21, "topics": [], "topic_ids": [],
                 "custom_count": 0, "created_at": 0, "updated_at": 0},
            ],
            "echoes": [
                {"title": "The Two-Mile Lane That Moves the Oil", "minutes": 4,
                 "query": "why the strait of hormuz moves the oil price", "asked": True},
                {"title": "How a City's Food Supply Chain Works", "minutes": 4,
                 "query": "how a city's food supply chain actually works", "asked": False},
                {"title": "Who Actually Makes the World's Chips", "minutes": 6,
                 "query": "why semiconductor manufacturing is concentrated", "asked": True},
                {"title": "What We Actually Know About Sleep", "minutes": 5,
                 "query": "what sleep research actually establishes", "asked": False},
            ],
        },
        "/api/health": {"ok": True, "demo": True, "engine": "preview"},
        "/api/event": {"ok": True},
        # The preview's listener has said yes to the AI notice, so a search
        # plays; Settings > Privacy and safety turns it off to see the
        # question (consent.py). Words from the real module, never a copy.
        "/api/consent": {"ai": {**consent_mod.describe(None), "asked": True,
                                "given": True,
                                "answered_version": consent_mod.VERSION},
                         # Agreed at sign-up (§228), so the re-accept sheet
                         # stays down unless a check takes this back.
                         "terms": {**consent_mod.describe_terms(None), "accepted": True,
                                   "accepted_version": consent_mod.TERMS_VERSION}},
        "/api/report": {"reasons": [{"id": i, "label": label}
                                    for i, label in moderation_mod.REASONS],
                        "kinds": list(moderation_mod.KINDS),
                        "review_hours": moderation_mod.REVIEW_HOURS,
                        "contact": ""},
        "/api/blocks": {"people": []},
        # The plans sheet the limit screen opens. Built from the real tier
        # table rather than a copy typed here, for the same reason as the
        # vocabulary below: a preview that shows tiers the server does not have
        # is a preview of a different product. `current` is "free" because a
        # preview has no session to read one from.
        "/api/plans": {**entitlements.catalogue(), "current": "free"},
        # What the follow screen offers (§696), from the real tree.
        "/api/follow/tree": _follow_tree(),
        # The intro's two pages. Built from the real vocabulary rather than a
        # list typed out here: a picker offering a facet the ranker does not
        # score is the exact drift this module refuses to introduce.
        "/api/preferences": {
            # Six of the eight, as the picker shows them. An empty fixture log
            # means this is `popular_facets`' declared order rather than a
            # measurement, which is exactly what a fresh deployment gets and
            # what `interests_source` is here to say.
            "interests_available": [
                {"id": tag, "label": topics_mod.TAG_LABELS[tag],
                 "short": topics_mod.TAG_SHORT[tag]}
                for tag in topics_mod.PICKER_DEFAULT_ORDER[:topics_mod.PICKER_SIZE]],
            "interests_all": [{"id": tag, "label": label}
                              for tag, label in topics_mod.TAG_LABELS.items()],
            "interests_source": "default",
            # Settings' wheel: this listener's own listening. The fixture has
            # no per-listener log, so it is the same declared order and says
            # so - which is exactly what `my_facets` returns for somebody the
            # app has never seen.
            "interests_yours": [
                {"id": tag, "label": topics_mod.TAG_LABELS[tag],
                 "short": topics_mod.TAG_SHORT[tag]}
                for tag in topics_mod.PICKER_DEFAULT_ORDER[:topics_mod.PICKER_SIZE]],
            "interests_yours_source": "default",
            # Imported rather than copied, like every other fixture here, so
            # the catalogue the preview shows cannot drift from the real one.
            "catalogue": [i.as_dict() for i in topics_mod.INTEREST_CATALOGUE],
            "tag_parent": dict(topics_mod.TAG_PARENT),
            "tag_labels": dict(topics_mod.TAG_LABELS),
            "languages": [dict(lang) for lang in prefs_mod.LANGUAGES],
            "language_active": prefs_mod.LANGUAGE_ACTIVE,
            "account": True, "saved": True,
            "account_required": "You need an account for this.",
            "interests": [], "hidden_interests": [], "public_interests": [],
            "language": "en", "weekly_recap": True,
            "recap_week": "", "intro_done": False,
            # Empty rather than a plausible-looking city. A fixture that
            # arrived pre-filled with somewhere would make the Where you are
            # editor look like it had already been used, which is the
            # invented-contacts mistake in a smaller place.
            "location": {"city": "", "region": "", "country": "", "label": ""},
        },
        "/api/nextup": {
            "topics": [by_id[i] for i in
                       ["energy-grid", "chip-supply", "space-race", "housing-market"]
                       if i in by_id],
            "algo": topics_mod.ALGO_VERSION,
        },
        "/api/explorenew": {
            "topics": [by_id[i] for i in
                       ["hollywood-comebacks", "food-supply", "anxiety-loop",
                        "training-load", "pricing-psychology", "space-race"]
                       if i in by_id],
            "personalised": True,
            "reason": "Next to what you already listen to, rather than more of it.",
            "algo": topics_mod.ALGO_VERSION,
        },
        # The shelf, with two episodes already on it. Not empty, because an
        # empty-state preview shows the empty state and nothing else.
        "/api/saved": {
            # No folders: a listener makes their own (after §161), and a
            # made-up one shown as theirs is what §96 took off the shelf.
            "folders": [],
            "items": [
                {"id": "sav_1", "folder_id": "",
                 "query": "why semiconductor manufacturing is concentrated",
                 "minutes": 2, "title": "Who Actually Makes the World's Chips",
                 "source": "player", "created": 0, "last_played": 0},
                {"id": "sav_2", "folder_id": "",
                 "query": "how electricity grids handle intermittent renewable power",
                 "minutes": 5, "title": "What the Grid Does When the Wind Drops",
                 "source": "explore", "created": 0, "last_played": 0},
            ],
        },
        "/api/share/targets": {"targets": [
            {"key": t.key, "label": t.label, "kind": t.kind,
             "needs_image": t.needs_image, "max_chars": t.max_chars}
            for t in sharing.TARGETS]},
    }


#: How a mix entry becomes an item, for both preview shims (§137). The
#: server's own rules - `mixes.followed_item`, `mixes.daily_prompt` - in the
#: browser, with every phrase and limit injected from `mixes.py` rather than
#: typed here, so the one thing a shim could get wrong is the assembly.
MIX_ITEMS_JS = r"""
  var MIX_RULES = __MIX_RULES__;
  function mixCleanFocus(text) {
    return String(text).replace(/[,~|]/g, " ").replace(/\s+/g, " ").trim()
      .slice(0, MIX_RULES.max_focus).trim();
  }
  function mixDailyPrompt(item) {
    if (!(item.follow || item.custom)) return "";
    var head;
    if (item.focus && item.focus.length) {
      var shown = item.focus.join(" and ");
      head = "The latest on " + shown + " (" + item.topic_label + ") as of " + MIX_RULES.date
        + ". Cover only " + shown + ", not " + item.topic_label + " in general";
    } else if (item.custom && !item.follow) {
      head = MIX_RULES.typed_head.split("{topic}").join(item.query);
    } else {
      head = "The latest on " + item.query + " as of " + MIX_RULES.date;
    }
    var endings = (item.custom && !item.follow) ? MIX_RULES.typed_endings : MIX_RULES.endings;
    for (var i = 0; i < endings.length; i++) {
      var whole = head + endings[i];
      if (whole.split(MIX_RULES.date).join(MIX_RULES.longest).length <= MIX_RULES.max_prompt) return whole;
    }
    return head + endings[endings.length - 1];
  }
  // `f:nfl` or `f:nfl~Eagles`: a followed catalogue subject. null for
  // anything else, including an id naming no subject.
  function mixFollowItem(id, catalogue) {
    id = String(id);
    if (id.indexOf("f:") !== 0) return null;
    var cut = id.indexOf("~"), base = cut === -1 ? id : id.slice(0, cut);
    var c = catalogue.filter(function (x) { return x.id === base.slice(2); })[0];
    if (!c) return null;
    var focus = [];
    (cut === -1 ? [] : id.slice(cut + 1).split("|")).forEach(function (part) {
      var f = part;
      try { f = decodeURIComponent(part); } catch (e) {}
      f = mixCleanFocus(f);
      var have = focus.map(function (x) { return x.toLowerCase(); });
      if (f && have.indexOf(f.toLowerCase()) === -1) focus.push(f);
    });
    var shown = focus.join(", ");
    var item = {
      id: base + (focus.length ? "~" + focus.map(encodeURIComponent).join("|") : ""),
      title: focus.length ? c.label + " \u00b7 " + shown : c.label,
      query: c.label, custom: false,
      subtitle: focus.length ? "Focused on " + shown + " \u00b7 new briefing every day"
                             : "New briefing every day",
      icon: c.icon, follow: true, base: base, focus: focus, topic_label: c.label
    };
    item.daily_prompt = mixDailyPrompt(item);
    return item;
  }
  // A typed topic as the store keeps it: whole, up to the server's
  // MAX_QUERY, with the commas that separate stored items taken out.
  function mixTypedQuery(query) {
    return String(query || "").replace(/,/g, " ").replace(/\s+/g, " ").trim()
      .slice(0, MIX_RULES.max_query);
  }
  // `topic_title.heuristic`, the server's rule for naming a long typed
  // topic when no model is asked (11.7 packet): its word lists are the
  // server's own, passed in as MIX_RULES.title, so the two cannot drift. A
  // preview never calls the model, so this is the name it shows.
  function mixShortTitle(query) {
    var R = MIX_RULES.title;
    var text = String(query || "").replace(/\s+/g, " ").trim().replace(/[?.! ]+$/, "");
    if (!text) return "";
    var words = text.match(/[A-Za-z0-9][A-Za-z0-9'&.+-]*/g) || [];
    function cap(t) {
      return /[A-Z]/.test(t.split(" ")[0].slice(1)) ? t : t.charAt(0).toUpperCase() + t.slice(1);
    }
    function clip(t) {
      t = t.replace(/\s+/g, " ").trim();
      if (t.length <= R.max_chars) return t;
      var c = t.slice(0, R.max_chars), sp = c.lastIndexOf(" ");
      return sp > 0 ? c.slice(0, sp) : c;
    }
    if (words.length <= R.short_words) return clip(cap(text));
    var low = " " + text.toLowerCase() + " ";
    function has(list) { return list.some(function (d) { return low.indexOf(" " + d + " ") !== -1; }); }
    var daily = has(R.daily), weekly = !daily && has(R.weekly);
    R.weekly.concat(R.daily, R.framing).forEach(function (ph) { low = low.split(" " + ph + " ").join(" "); });
    var surv = low.split(/\s+/).filter(Boolean), kept = [], at = 0;
    words.forEach(function (w, n) {
      var l = w.toLowerCase();
      if (at < surv.length && surv[at] === l) {
        at++;
        if (R.filler.indexOf(l) === -1 || (n > 0 && /^[A-Z]/.test(w))) kept.push(w);
      }
    });
    if (!kept.length) kept = words.slice(0, R.short_words);
    var lead = daily ? "Daily" : weekly ? "Weekly" : "";
    var take = kept.slice(0, R.max_words - (lead ? 1 : 0));
    function isName(w) { return /[A-Z]/.test(w.slice(1)) || /\d/.test(w) || (/^[A-Z]/.test(w) && w.length > 1); }
    return clip(lead ? lead + " " + take.map(function (w) { return isName(w) ? w : w.toLowerCase(); }).join(" ")
                     : cap(take.join(" ")));
  }
  function mixTypedItem(query, title) {
    query = String(query || "").replace(/\s+/g, " ").trim();
    var item = { id: "q:" + query.toLowerCase().slice(0, 40), query: query,
                 title: title || mixShortTitle(query),
                 custom: true, subtitle: "Added by you", icon: "leaf" };
    item.daily_prompt = mixDailyPrompt(item);
    return item;
  }
"""


def _tile_crop(name: str) -> str:
    """A square crop of a landing tile's painted picture, as a data URL -
    a preview has no approved photos, and R5 is a picture-led card."""
    import base64
    import io

    from PIL import Image

    tile = ROOT / "tools" / "landing" / "tiles" / f"{name}.jpg"
    with Image.open(tile) as im:
        buf = io.BytesIO()
        im.convert("RGB").crop((100, 68, 188, 156)).save(buf, "JPEG", quality=85)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


#: Each fixture topic's picture (§545), by item id - crops of the landing
#: page's tiles standing in for the approved pictures a preview lacks. The
#: typed council topic has none, so the row shows its icon, as the app does
#: when nothing is approved.
ROW_PICTURES = {
    "f:stocks~Nvidia": "friends-2", "f:ai": "friends-3", "fed-next-move": "trending-5",
    "f:nfl~Eagles": "trending-4", "f:nfl": "friends-1", "f:basketball~Lakers": "foryou-3",
    "sleep-science": "trending-6",
}


#: Today's episode of some fixture topics (§570, §691): the title and one
#: line a playlist's row shows once the edition has written it. Invented
#: for the preview, like every fixture; the rest show the topic alone.
ROW_EPISODES = {
    "f:stocks~Nvidia": ("Why chip stocks had their worst day since 2022",
                        "One export rule, and a quarter of the sector's value."),
    "f:ai": ("A call for shared limits on AI",
             "What is in the proposal, and which labs have answered it."),
    "f:nfl~Eagles": ("Eagles beat the Cowboys in overtime",
                     "The fourth-down call that decided it, and what it changes."),
    "f:basketball~Lakers": ("The Lakers' week, in three games",
                            "Two wins, one loss, and a rotation that changed."),
}


def _signal_fixtures(mixes: list) -> None:
    by_id = {m["id"]: m for m in mixes}
    crops: dict = {}
    for m in mixes:
        for item in m["items"]:
            if item["id"] in ROW_EPISODES:
                item["episode_title"], item["episode_hook"] = ROW_EPISODES[item["id"]]
            tile = ROW_PICTURES.get(item["id"])
            item["picture"] = crops.setdefault(tile, _tile_crop(tile)) if tile else ""
    morning, gym = by_id["m1"], by_id["m2"]
    nvidia = next(i for i in morning["items"] if i["id"].startswith("f:stocks~"))
    nvidia["signal"] = {"kind": "trending", "label": "Trending",
                        "headline": "Why chip stocks had their worst day since 2022"}
    nvidia["since"] = {"then": {"day": "Mon", "title": "An export rule on chips is rumoured"},
                       "now": {"title": "The rule passed and chip stocks fell"}}
    morning["signal"] = {"kind": "trending", "label": "Trending", "item_id": nvidia["id"],
                         "topic": nvidia["title"],
                         "headline": nvidia["signal"]["headline"],
                         "picture": _tile_crop("friends-2")}
    eagles = next(i for i in gym["items"] if i["id"].startswith("f:nfl~"))
    eagles["signal"] = {"kind": "update", "label": "Major update",
                        "headline": "Eagles beat the Cowboys in overtime"}
    eagles["since"] = {"then": None, "now": {"title": "Eagles beat the Cowboys in overtime"}}
    gym["signal"] = {"kind": "update", "label": "Major update", "item_id": eagles["id"],
                     "topic": eagles["title"], "headline": eagles["signal"]["headline"],
                     "picture": _tile_crop("trending-4")}
    # Today's order (§616): what changed first, then the rest as the owner
    # put them - the shape `app._mix_today` serves - and the cover's tiles
    # and headline from it, so a mix with no photo shows today's picture.
    for m in mixes:
        items = m["items"]
        ordered = ([i for i in items if i.get("signal")]
                   + [i for i in items if not i.get("signal")])
        m["today_order"] = [i["id"] for i in ordered]
        thumbs = []
        for i in ordered:
            if i.get("picture") and i["picture"] not in thumbs:
                thumbs.append(i["picture"])
        m["thumbs"] = thumbs[:4]
        m["cover_tiles"] = [{"picture": i["picture"], "label": i["title"], "ready": n == 0}
                            for n, i in enumerate([i for i in ordered if i.get("picture")][:3])]
        lead = next((i for i in ordered if i.get("signal")), None)
        for i in ordered:
            if i.get("signal"):
                i["today_why"] = i["signal"]["kind"]
        if lead is not None:
            m["headline"] = {"item_id": lead["id"], "topic": lead["title"],
                             "title": lead["signal"]["headline"],
                             "why": lead["signal"]["kind"], "picture": lead.get("picture", "")}


def mix_items_js() -> str:
    sys.path.insert(0, str(ROOT))
    import mixes as mixes_mod
    import topic_title
    return MIX_ITEMS_JS.replace("__MIX_RULES__", json.dumps({
        "title": {"framing": list(topic_title._FRAMING), "daily": list(topic_title._DAILY),
                  "weekly": list(topic_title._WEEKLY),
                  "filler": sorted(topic_title._FILLER),
                  "short_words": topic_title.SHORT_WORDS,
                  "max_words": topic_title.MAX_WORDS, "max_chars": topic_title.MAX_CHARS},
        "date": mixes_mod.DAILY_DATE, "longest": mixes_mod.LONGEST_DATE,
        "max_prompt": mixes_mod.MAX_PROMPT, "max_focus": mixes_mod.MAX_FOCUS,
        "max_query": mixes_mod.MAX_QUERY,
        "endings": list(mixes_mod.DAILY_ENDINGS),
        "typed_head": mixes_mod.TYPED_HEAD,
        "typed_endings": list(mixes_mod.TYPED_ENDINGS)}))


# --- Team logos in a preview (§822) ------------------------------------------
#
# A published preview cannot reach `/api/logo/`, so the logos it draws are
# embedded, read from a folder on the machine that builds it:
# `PREVIEW_LOGOS_DIR` (default `~/.fam/preview-logos`), its `manifest.json`
# naming each file `{"file", "team", "league", "key"}`. No folder, no logos:
# CI and any machine without one build the preview as before. Never fetched
# here - `tools/preview_logos.py` fills the folder, with the owner's key.

def preview_logos() -> list:
    """`[{team, league, key, url}]`, `url` a data address, or []."""
    import base64
    import os

    folder = pathlib.Path(os.environ.get("PREVIEW_LOGOS_DIR")
                          or pathlib.Path.home() / ".fam" / "preview-logos")
    try:
        manifest = json.loads((folder / "manifest.json").read_text())
    except (OSError, ValueError):
        return []
    out = []
    for row in manifest if isinstance(manifest, list) else ():
        try:
            data = (folder / row["file"]).read_bytes()
        except (OSError, KeyError, TypeError):
            continue
        ground = ""
        if row.get("mark"):
            import team_logos

            ground = team_logos.ground_for(data)
        out.append({"team": row.get("team", ""), "league": row.get("league", ""),
                    "key": row.get("key", ""), "mark": bool(row.get("mark")), "ground": ground,
                    "url": "data:image/png;base64," + base64.b64encode(data).decode()})
    return out


def dress_follow_tree(tree: dict) -> dict:
    """The tree with each team's embedded logo, as the server's
    `episode_logos.dress_follow_tree` gives it the address of its own."""
    sys.path.insert(0, str(ROOT))
    # A league's mark on its subject (§830), as `team_logos.dress_follow_tree`
    # gives it - read by `league_of` alone, so a build never opens the
    # logo store.
    import team_logos

    logos = preview_logos()
    marks = {l["league"]: l["url"] for l in logos if l.get("mark")}
    grounds = {l["league"]: l.get("ground", "light") for l in logos if l.get("mark")}

    def mark(entry: dict) -> None:
        found = team_logos.league_of(entry.get("label", ""))
        if found:
            entry["league"] = found
            if marks.get(found):
                entry["logo"] = marks[found]
                entry["logo_ground"] = grounds.get(found, "light")

    for world in tree.get("worlds") or ():
        for sub in world.get("subtopics") or ():
            mark(sub)
            for m in sub.get("more") or ():
                mark(m)
    if not logos:
        return tree
    import episode_logos
    import topics as topics_mod

    by = {(l["league"], l["key"]): l["url"] for l in logos}
    for world in tree.get("worlds") or ():
        for sub in world.get("subtopics") or ():
            for m in sub.get("more") or ():
                league = topics_mod.LEAGUE_KEYS.get(m.get("under") or "", "")
                url = by.get((league, episode_logos._key(m.get("label", ""))))
                if url:
                    m["logo"] = url
    return tree


#: Which logos an episode wears in a preview: the full team names its words
#: say, in the order said, at most two, both of one league - the shape of
#: `episode_logos.for_episode`'s answer, by a much simpler reading.
PREVIEW_LOGOS_JS = r"""
  var PREVIEW_LOGOS = __PREVIEW_LOGOS__;
  var PREVIEW_NICK = {};
  PREVIEW_LOGOS.forEach(function (l) {
    l.nick = l.key.split(" ").pop();
    PREVIEW_NICK[l.nick] = PREVIEW_NICK[l.nick] === undefined ? l : null;
  });
  function previewLogos(words, sports) {
    var said = " " + String(words || "").replace(/[^A-Za-z0-9]+/g, " ") + " ";
    var w = said.toLowerCase();
    var found = [], seen = {};
    PREVIEW_LOGOS.forEach(function (l) {
      var at = w.indexOf(" " + l.key + " ");
      // Or its nickname ("Chiefs"), as the server reads one: naming one
      // team only, written with a capital, in a sports episode ("rockets"
      // in a space story is not Houston).
      if (at === -1 && sports && PREVIEW_NICK[l.nick] === l) {
        at = said.indexOf(" " + l.nick.charAt(0).toUpperCase() + l.nick.slice(1) + " ");
      }
      if (at !== -1 && !seen[l.league + l.key]) { seen[l.league + l.key] = 1; found.push({ at: at, l: l }); }
    });
    found.sort(function (a, b) { return a.at - b.at; });
    var out = found.slice(0, 2).map(function (f) { return f.l; });
    if (out.length === 2 && out[0].league !== out[1].league) out = out.slice(0, 1);
    return out.map(function (l) { return { team: l.team, league: l.league, url: l.url }; });
  }
  // Every episode-shaped row a response carries (a `query`) gets `logos`, as
  // the server's `episode_logos.attach` gives every tile its own (§821). Only
  // when this preview has logos: without them every response is untouched.
  function previewDressLogos(body) {
    if (!PREVIEW_LOGOS.length) return body;
    (function walk(o, depth) {
      if (!o || typeof o !== "object" || depth > 6) return;
      if (Array.isArray(o)) { o.forEach(function (x) { walk(x, depth + 1); }); return; }
      if (typeof o.query === "string" && !(o.logos && o.logos.length)) {
        var sporty = (o.tags || []).indexOf("sports") !== -1
          || /sport|football|basketball|baseball|hockey|nfl|nba|mlb|nhl/i.test(String(o.category || o.node || ""));
        o.logos = previewLogos(o.query + " " + (o.title || ""), sporty);
      }
      Object.keys(o).forEach(function (k) { if (k !== "logos") walk(o[k], depth + 1); });
    })(body, 0);
    return body;
  }
"""


def preview_picture_js() -> str:
    """`PREVIEW_PICTURE_JS` and the embedded logos, for both builds."""
    return PREVIEW_PICTURE_JS + PREVIEW_LOGOS_JS.replace(
        "__PREVIEW_LOGOS__", json.dumps([l for l in preview_logos() if not l.get("mark")]))


#: The picture behind the reel and the player in a preview (10.5 #8b). The
#: server answers `/api/episode/card` with an approved photo
#: (`thumbnails.pick_for_player`); a preview has no photos, so it draws the
#: line art a tile without a photo shows, on the tile's paper, chosen from
#: the episode's words. Shared by both preview builds.
PREVIEW_PICTURE_JS = r"""
  var PREVIEW_ART = {
    sports: '<circle cx="80" cy="60" r="26" fill="none" stroke="#2A2530" stroke-width="2.2"/><path d="M58 60h44M80 34v52M64 42l32 36M96 42L64 78" stroke="#2A2530" stroke-width="1.4" fill="none"/>',
    business: '<rect x="44" y="55" width="14" height="37" fill="none" stroke="#2A2530" stroke-width="2"/><rect x="64" y="40" width="14" height="52" fill="none" stroke="#2A2530" stroke-width="2"/><rect x="84" y="24" width="14" height="68" fill="none" stroke="#2A2530" stroke-width="2"/><rect x="104" y="47" width="14" height="45" fill="none" stroke="#2A2530" stroke-width="2"/>',
    tech: '<rect x="52" y="34" width="56" height="48" rx="14" fill="none" stroke="#2A2530" stroke-width="2.2"/><circle cx="70" cy="58" r="4" fill="#2A2530"/><circle cx="90" cy="58" r="4" fill="#2A2530"/><line x1="80" y1="34" x2="80" y2="20" stroke="#2A2530" stroke-width="2"/><circle cx="80" cy="17" r="3" fill="none" stroke="#2A2530" stroke-width="2"/>',
    rocket: '<path d="M80 20 L98 62 L98 84 L62 84 L62 62 Z" fill="none" stroke="#2A2530" stroke-width="2.2"/><path d="M62 74 L44 90 M98 74 L116 90" stroke="#2A2530" stroke-width="2"/><circle cx="80" cy="46" r="6" fill="none" stroke="#2A2530" stroke-width="1.8"/>',
    food: '<line x1="56" y1="20" x2="56" y2="58" stroke="#2A2530" stroke-width="2"/><line x1="66" y1="20" x2="66" y2="58" stroke="#2A2530" stroke-width="2"/><line x1="76" y1="20" x2="76" y2="58" stroke="#2A2530" stroke-width="2"/><path d="M53 58 Q66 70 79 58 L70 92 L62 92Z" fill="none" stroke="#2A2530" stroke-width="2"/>',
    leaf: '<path d="M80 22C112 40 112 82 80 98C48 82 48 40 80 22Z" fill="none" stroke="#2A2530" stroke-width="2.2"/><path d="M80 30v62" stroke="#2A2530" stroke-width="1.6"/>'
  };
  var PREVIEW_ART_WORDS = [
    // Word starts, so a plural or a "-flight" still counts.
    ["sports", /\b(nfl|nba|golf|football|soccer|game|league|eagles|chiefs|team|season|cup)/],
    ["rocket", /\b(rocket|space|orbit|nasa|launch)/],
    ["tech", /\b(ai\b|chip|agent|tech|software|robot|cable)/],
    ["business", /\b(fed\b|federal reserve|rate|market|stock|oil|price|econom|bank|money|inflation)/],
    ["food", /\b(food|supply|farm|restaurant|cook|drink)/]
  ];
  function previewPicture(words) {
    var w = String(words || "").toLowerCase(), kind = "leaf";
    for (var i = 0; i < PREVIEW_ART_WORDS.length; i++) {
      if (PREVIEW_ART_WORDS[i][1].test(w)) { kind = PREVIEW_ART_WORDS[i][0]; break; }
    }
    return "data:image/svg+xml;utf8," + encodeURIComponent(
      // Portrait and the drawing small in the middle, so it survives being
      // cropped to cover both a whole phone (the reel) and a 4:3 box (the
      // player).
      '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 160 200">'
      + '<rect width="160" height="200" fill="#F4EFE4"/>'
      + '<path d="M-10 130 Q35 65 75 105 T170 75" fill="none" stroke="#2A2530" stroke-width="1.2" opacity="0.22"/>'
      + '<g transform="translate(80 100) scale(0.55) translate(-80 -60)">'
      + PREVIEW_ART[kind] + '</g></svg>');
  }
"""

#: The loading screen's five steps, walked the way a written episode walks
#: them (§148). Shared by both preview shims, which answer `/api/audio` and
#: `/api/progress` from it. A question asked for the first time in the page is
#: "written" - its audio held back while the marks pass on a clock with uneven
#: steps, because the variance is what the screen is for - and asked again it
#: is a replay. Under a browser driver it is off (every play a replay, so the
#: smoke test is not ten seconds per tap); `window.famPreviewWrites = true`
#: turns it on there, which is how the smoke test walks it.
WRITING_SIM_JS = r"""
  var WRITES = {};
  // Seconds each step takes: the brief, the retrieval, the writer's planning,
  // its first sentence, the first audio. Jittered per episode.
  var WRITE_STEPS = [2.6, 0.7, 6.4, 1.3, 0.9];
  var PROGRESS_NAMES = ["contextualized", "retrieved", "verified", "written"];
  function simulatesWriting() {
    if (typeof window.famPreviewWrites === "boolean") return window.famPreviewWrites;
    return !navigator.webdriver;
  }
  function beginWrite(q) {
    if (!simulatesWriting() || (WRITES[q] && WRITES[q].done)) return null;
    var at = 0, marks = WRITE_STEPS.map(function (s) {
      at += s * (0.7 + Math.random() * 0.6);
      return at;
    });
    return (WRITES[q] = { started: Date.now(), marks: marks, done: false });
  }
  function writeProgress(q) {
    var steps = {};
    var w = WRITES[q];
    var t = w ? (Date.now() - w.started) / 1000 : 0;
    PROGRESS_NAMES.forEach(function (name, i) {
      steps[name] = !!w && (w.done || t >= w.marks[i]);
    });
    return { known: !!w, cached: false, steps: steps };
  }
  // `respond(cached)` builds the audio response once the write has finished.
  function afterWrite(w, respond) {
    if (!w) return respond(true);
    return new Promise(function (r) {
      setTimeout(r, w.marks[w.marks.length - 1] * 1000);
    }).then(function () { w.done = true; return respond(false); });
  }
"""

SHIM = """
<script>
/* ---- Preview shim -------------------------------------------------------
   Stands in for the Python server so this file works on its own. Every fetch
   the app makes is answered from fixtures baked in at build time; /api/audio
   returns silence of the right length so the transport, the progress bar and
   the reel timing all behave exactly as they do against the real server.
   Nothing here touches the network. -------------------------------------- */
(function () {
  // No server behind this page, so no /waitlist: sign-up stays in the app.
  window.FAM_PREVIEW = true;
  var FIXTURES = __FIXTURES__;
  var SAMPLE_RATE = 22050;
  var realFetch = window.fetch.bind(window);
__MIX_ITEMS__
  var mixes = JSON.parse(JSON.stringify(FIXTURES["/api/mixes"]));
  //: Go Deeper tiles closed with their X, for this page's lifetime.
  var GD_DISMISSED = {};
  var nextMixId = 100;
  //: Other listeners' public mixes. Mutable: adding one marks it added.
  var PUBLIC_MIXES = JSON.parse(JSON.stringify(FIXTURES["/api/mixes/public"])).mixes;

  // `mixes.match_score`, in the few lines a preview needs: every word typed
  // must be in the mix's name, a topic in it, or its owner.
  function publicMixMatches(m, q) {
    var hay = [m.name, m.owner.name, m.owner.handle]
      .concat(m.items.map(function (i) {
        return [i.title, i.query, (i.focus || []).join(" "), i.topic_label || "",
                String(i.base || "").replace(/^f:/, "").replace(/-/g, " ")].join(" ");
      })).join(" ").toLowerCase().match(/[A-Za-z0-9_']+/g) || [];
    // Word prefixes, as `mixes._has_word` does: "ai" is not in "daily".
    return q.toLowerCase().split(/\s+/).map(function (w) { return w.replace(/^@/, ""); })
      .filter(Boolean).every(function (w) {
        return hay.some(function (t) { return t.indexOf(w) === 0; }); });
  }

  // A shared mix's wording per destination, from `sharing.MIX_TEMPLATES`.
  function mixShareBody(m) {
    var titles = m.items.map(function (i) { return i.title; });
    var topics = titles.length > 4
      ? titles.slice(0, 4).join(", ") + " and " + (titles.length - 4) + " more"
      : titles.join(", ");
    var link = "/m/" + m.id, made = {};
    SHARE_TEMPLATES.forEach(function (t) {
      made[t.key] = {
        target: t.key, label: t.label, kind: t.kind,
        needs_image: t.needs_image, url: link, subject: "", destination: "",
        text: t.mix_text.replace("{name}", m.name).replace("{topics}", topics)
                        .replace("{url}", link)
      };
    });
    return { url: link, public: false, card: "/api/mixes/" + m.id + "/card", targets: made };
  }

  // "View more" pages (§165): the first `page_size` tiles not in `seen`,
  // starting again from the top once everything has been shown - the same
  // rule as `topics.page_section`, so Refresh behaves here as it does live.
  function pageSection(body, qs) {
    var size = Number(qs.get("page_size") || 0);
    var all = body.topics || [];
    body.total = all.length;
    if (!size) { body.page_size = 0; body.more = false; body.wrapped = false; return body; }
    var seen = {};
    (qs.get("seen") || "").split(",").forEach(function (x) { if (x) seen[x] = true; });
    var fresh = all.filter(function (t) { return !seen[t.id]; });
    var wrapped = all.length > 0 && !fresh.length;
    if (wrapped) fresh = all;
    var page = fresh.slice(0, size);
    var shown = {};
    page.forEach(function (t) { shown[t.id] = true; });
    body.topics = page;
    body.page_size = size;
    body.more = fresh.length > page.length;
    body.wrapped = wrapped;
    if (body.groups) {
      body.groups = body.groups.map(function (g) {
        var copy = {}; for (var k in g) copy[k] = g[k];
        copy.topics = g.topics.filter(function (t) { return shown[t.id]; });
        return copy;
      }).filter(function (g) { return g.topics.length; });
    }
    if ("ready" in body) body.ready = page.filter(function (t) { return t.cached; }).length;
    return body;
  }
  function json(body, status, extraHeaders) {
    var headers = { "Content-Type": "application/json" };
    Object.keys(extraHeaders || {}).forEach(function (k) {
      headers[k] = extraHeaders[k];
    });
    return Promise.resolve(new Response(JSON.stringify(previewDressLogos(body)), {
      status: status || 200, headers: headers
    }));
  }

  // The share wording, taken from sharing.py at build time so the preview and
  // the server cannot show different copy for the same button.
  var SHARE_TEMPLATES = __SHARE_TEMPLATES__;

  // Silence, streamed in chunks, so the player's buffering logic runs for real.
__WRITING_SIM__
  function silence(seconds, cached) {
    var total = Math.round(seconds * SAMPLE_RATE);
    var sent = 0;
    var stream = new ReadableStream({
      pull: function (c) {
        if (sent >= total) { c.close(); return; }
        var n = Math.min(SAMPLE_RATE, total - sent);
        sent += n;
        c.enqueue(new Uint8Array(n * 2));
        return new Promise(function (r) { setTimeout(r, 60); });
      }
    });
    return Promise.resolve(new Response(stream, {
      status: 200,
      headers: { "Content-Type": "audio/L16", "X-Sample-Rate": String(SAMPLE_RATE),
                 "X-FAM-Cache": cached === false ? "miss" : "hit" }
    }));
  }

  /* The people this preview knows. Three of them, and they are *labelled* as
     a preview rather than presented as a contact list: the real app reads
     `/api/friends`, and this stands in for it so the flow can be walked on a
     phone. */
  // What the notification poll has waiting. Empty in ordinary use - a fixture
  // has no second listener typing into it - and filled by
  // `window.famPreviewNotify`, which is how the smoke test makes a message or
  // a follow *arrive* rather than asserting that a banner can be drawn by
  // hand. The difference matters: the bug being guarded against is the poll
  // never reaching the banner, and a test that calls the banner directly
  // would pass with the poll unplugged.
  var NOTIFY = { head: 0, pending: [], follows: [] };
  //: Listening history (§142), for the life of the page.
  var PREVIEW_HISTORY = [];
  // Signed out until this device has finished the first run, as a real
  // first open is: a signed-in device that never finished it is somebody let
  // in off the waitlist, and the app takes them through setup, not the
  // welcome screen (§214). Afterwards the preview is the signed-in listener.
  try {
    var donePrefs = JSON.parse(localStorage.getItem("fam.prefs") || "{}") || {};
    if (donePrefs.entry !== "done") FIXTURES["/api/auth/me"].authenticated = false;
  } catch (e) {}
  var PREVIEW_AUTHED = function () {
    return !!(FIXTURES["/api/auth/me"] && FIXTURES["/api/auth/me"].authenticated);
  };

  window.famPreviewNotify = function (item) {
    if (item && item.follow) { NOTIFY.follows.push(item.follow); return; }
    NOTIFY.pending.push(item);
  };

__PREVIEW_PICTURE__
  // Comments, for this page's lifetime. Seeded on every Explore
  // episode by people in the fixture graph, with a reply and likes, so the
  // sheet shows what a thread looks like (10.5 #8f).
  var COMMENTS = [], NEXT_COMMENT = 1;
  (function () {
    var eps = ((FIXTURES["/api/explore"] || {}).episodes || []);
    var ago = function (mins) { return Date.now() / 1000 - mins * 60; };
    var add = function (ep, who, text, mins, parent, likes) {
      var likers = {};
      for (var i = 0; i < likes; i++) likers["fan" + i] = 1;
      var row = { id: NEXT_COMMENT++, user_id: who, query: ep.query, minutes: ep.minutes,
                  parent_id: parent || 0, text: text, at: ago(mins), likers: likers };
      COMMENTS.push(row);
      return row.id;
    };
    eps.forEach(function (ep) {
      var top = add(ep, "u_beth", "I had no idea it worked like this. Sending it to my brother.", 16 * 60, 0, 12);
      add(ep, "u_mike", "Same, the middle part was the bit nobody explains.", 15 * 60, top, 3);
      add(ep, "u_rachel", "@beth he's going to ask you about it at dinner", 14 * 60, top, 1);
      add(ep, "u_nadia", "Would love a Go Deeper on the last point.", 3 * 60, 0, 4);
      add(ep, "u_rachel", "Played this twice on the way in.", 40, 0, 0);
    });
  })();
  function likeCount(c) { return Object.keys(c.likers).length; }
  function commentRows(q, m) {
    return COMMENTS.filter(function (c) { return c.query === q && c.minutes === Number(m); });
  }
  function commentDict(c) {
    var p = c.user_id === "me" ? { name: "You", handle: "you" }
      : (PEOPLE.all.filter(function (x) { return x.user_id === c.user_id; })[0] || {});
    return { id: c.id, parent_id: c.parent_id, text: c.text, at: c.at,
             name: p.name || "", handle: p.handle || "", avatar: p.avatar || "",
             likes: likeCount(c), liked: !!c.likers.me, mine: c.user_id === "me" };
  }
  // Replies under a vibe's post (§547): the same thread shape, by vibe.
  var VIBE_POSTS = {};
  (function () {
    var at = Date.now() / 1000;
    COMMENTS.push({ id: NEXT_COMMENT++, user_id: "u_beth", query: "", minutes: 0, echo_id: 5000,
                    parent_id: 0, text: "This is the clearest version of it I have heard.",
                    at: at - 7200, likers: { fan1: 1, fan2: 1 } });
    COMMENTS.push({ id: NEXT_COMMENT++, user_id: "u_mike", query: "", minutes: 0, echo_id: 5000,
                    parent_id: 0, text: "Sending this to my dad.", at: at - 3600, likers: {} });
  })();
  function vibeReplyBody(echoId) {
    var tops = [], byId = {};
    COMMENTS.filter(function (c) { return c.echo_id === echoId; }).slice()
      .sort(function (a, b) { return a.at - b.at; }).forEach(function (c) {
        var d = commentDict(c);
        if (c.parent_id) { if (byId[c.parent_id]) byId[c.parent_id].replies.push(d); return; }
        d.replies = []; byId[c.id] = d; tops.push(d);
      });
    return tops.sort(function (a, b) { return (b.likes - a.likes) || (b.at - a.at); });
  }
  function commentsBody(q, m) {
    var tops = [], byId = {};
    commentRows(q, m).slice().sort(function (a, b) { return a.at - b.at; }).forEach(function (c) {
      var d = commentDict(c);
      if (c.parent_id) { if (byId[c.parent_id]) byId[c.parent_id].replies.push(d); return; }
      d.replies = []; byId[c.id] = d; tops.push(d);
    });
    return tops.sort(function (a, b) { return (b.likes - a.likes) || (b.at - a.at); });
  }

  var PEOPLE = {
    all: [
      // A picture, so the preview shows faces where somebody has set one and
      // initials where they have not (§127). Drawn, like every fixture.
      { user_id: "u_beth", name: "Beth Solomon", handle: "beth",
        avatar: "data:image/svg+xml;utf8," + encodeURIComponent(
          '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 40 40">'
          + '<rect width="40" height="40" fill="#7FC4D4"/>'
          + '<circle cx="20" cy="16" r="7" fill="#F4EFE4"/>'
          + '<path d="M7 38c2-8 7-12 13-12s11 4 13 12z" fill="#F4EFE4"/></svg>') },
      { user_id: "u_mike", name: "Mike Solomon", handle: "mike" },
      { user_id: "u_rachel", name: "Rachel Solomon", handle: "rachel" },
      // Follows and is not followed back, so the asymmetry the graph is built
      // around is visible on a phone - and so the follower popup and the
      // unread badge have something real to draw.
      { user_id: "u_nadia", name: "Nadia Okoro", handle: "nadia" }
    ],
    following: ["u_beth", "u_mike", "u_rachel"],
    followers: ["u_beth", "u_rachel", "u_nadia"],
    // Friends of a friend nobody here follows (§285): found through a
    // friend's profile, opened by handle, followed by handle.
    others: [
      { user_id: "u_theo", name: "Theo Park", handle: "theo" },
      { user_id: "u_lena", name: "Lena Ruiz", handle: "lena" }
    ],
    vibes: [
      { id: 1, query: "why the strait of hormuz moves the oil price",
        title: "The Two-Mile Lane That Moves the Oil", minutes: 3,
        thread: "", at: 0, by: "You", handle: "you" },
      { id: 2, query: "what the Federal Reserve is likely to do about interest rates",
        title: "The Fed's Next Move, Explained", minutes: 3,
        thread: "", at: 0, by: "You", handle: "you" }
    ],
    threads: {
      u_beth: [
        { id: 1, thread: "u_beth", mine: true, kind: "episode", text: "",
          query: "how reusable rockets changed the economics of spaceflight",
          minutes: 5, title: "Inside the New Space Race", topic: "Science",
          at: Date.now() / 1000 - 3 * 86400 },
        { id: 2, thread: "u_beth", mine: false, kind: "text",
          text: "didn't realize they scrubbed this launch twice before it flew",
          query: "", minutes: 0, title: "", at: Date.now() / 1000 - 3 * 86400 + 600 }
      ],
      u_mike: [
        { id: 3, thread: "u_mike", mine: false, kind: "episode", text: "",
          query: "what the Federal Reserve is likely to do about interest rates", minutes: 3,
          title: "The Fed's Next Move, Explained", topic: "Money & markets",
          finished: true, at: Date.now() / 1000 - 5400 },
        { id: 4, thread: "u_mike", mine: false, kind: "text",
          text: "the part at minute 2 is exactly our pitch",
          query: "", minutes: 0, title: "", at: Date.now() / 1000 - 5300 }
      ]
    },
    byId: function (id) {
      return this.all.concat(this.others).filter(function (p) { return p.user_id === id; })[0];
    },
    // Their friends, as `/api/person` gives them to a friend of theirs.
    friendsOf: function (who) {
      var self = this;
      var mutual = this.following.indexOf(who.user_id) !== -1
                && this.followers.indexOf(who.user_id) !== -1;
      var theirs = this.all.concat(this.others).filter(function (p) {
        return p.user_id !== who.user_id && p.user_id !== "u_nadia"; });
      return { friend_count: theirs.length,
               friends: mutual ? theirs.map(function (p) {
                 return { name: p.name, handle: p.handle, avatar: p.avatar || "",
                          explicit: false,
                          following: self.following.indexOf(p.user_id) !== -1 };
               }) : null };
    },
    graph: function () {
      var self = this;
      var pick = function (ids) {
        return ids.map(function (id) { return self.byId(id); })
                  .filter(Boolean)
                  .map(function (p) {
                    return { user_id: p.user_id, name: p.name,
                             handle: p.handle, avatar: p.avatar || "", at: 0 };
                  });
      };
      var friends = this.following.filter(function (id) {
        return self.followers.indexOf(id) !== -1; });
      // Somebody who has followed and not been followed back, so the popup
      // and the badge both have something to show on a phone. `new_followers`
      // is cleared by POST /api/friends/seen, the way the server clears it.
      var fresh = this.seenFollowers
        ? []
        : pick(this.followers.filter(function (id) {
            return self.following.indexOf(id) === -1; })
          ).map(function (p) {
            return { user_id: p.user_id, name: p.name, handle: p.handle,
                     avatar: "", at: 0, follows_back: false };
          });
      var told = this.announced;
      // Friend requests (§747), read off the graph as the server reads them.
      var requests = pick(this.followers.filter(function (id) {
        return self.following.indexOf(id) === -1; }));
      var requested = pick(this.following.filter(function (id) {
        return self.followers.indexOf(id) === -1; }));
      return { following: pick(this.following), followers: pick(this.followers),
               friends: pick(friends), new_followers: fresh,
               requests: requests, requested: requested,
               // Only who has never been announced (§142), like the server.
               announce: fresh.filter(function (p) { return !told[p.user_id]; }),
               counts: { following: this.following.length,
                         followers: this.followers.length,
                         friends: friends.length } };
    },
    seenFollowers: false,
    //: Followers the popup or banner has already announced (§142).
    announced: {},
    //: The YourFAM avatar row, the shape `/api/profile`'s `circle` has:
    //: friends first, then follows, each flagged from a vibe or an unread
    //: message the fixture actually holds.
    circle: function () {
      var self = this, g = this.graph(), seen = {}, out = [];
      g.friends.concat(g.following).forEach(function (p) {
        if (seen[p.user_id]) return;
        seen[p.user_id] = true;
        out.push({ user_id: p.user_id, name: p.name, handle: p.handle,
                   avatar: p.avatar || "", friend: g.friends.some(function (f) {
                     return f.user_id === p.user_id; }),
                   vibed: p.user_id === "u_beth",
                   fresh: p.user_id === "u_beth" || !!self.unread[p.user_id],
                   // Beth's vibes of the last 24 hours, as stories.
                   stories: p.user_id === "u_beth" ? [
                     { query: "why the fed held rates in september", minutes: 2, thread: "",
                       title: "Why the Fed Held Rates", at: Date.now() / 1000 - 5 * 3600,
                       // What she said with it (10.5 #9), drawn on the story.
                       caption: "This is the clearest explanation of rates I've heard" },
                     { query: "what the eagles changed on offense", minutes: 2, thread: "",
                       title: "What the Eagles Changed on Offense", at: Date.now() / 1000 - 40 * 60,
                       // Composed in the story editor (10.6 #2): the picture
                       // framed round, a caption in Strong, two stickers, a tag.
                       id: 92, caption: "Mike you need this before Sunday",
                       style: { font: "strong", size: 26, cx: 0.5, cy: 0.79, frame: "round",
                                zoom: 1, tx: 0, ty: -0.04,
                                thumb: previewPicture("what the eagles changed on offense"),
                                stickers: [{ k: "🔥", x: 0.82, y: 0.13, s: 1.2, r: 12 },
                                           { k: "MUST LISTEN", x: 0.27, y: 0.64, s: 1, r: -8 }] },
                       tags: [{ handle: "mike", name: "Mike Solomon", x: 0.5, y: 0.9 }] }
                   ] : [] });
      });
      return out;
    },
    //: Unread per conversation, cleared when the conversation is opened.
    unread: { u_mike: 1 },
    //: Your own story (10.6 #1): what you vibed in the last 24 hours, drawn
    //: on your picture. One is up, so the ring shows on YourFAM.
    myStories: [
      { id: 91, query: "why the strait of hormuz moves the oil price", minutes: 3, thread: "",
        title: "The Two-Mile Lane That Moves the Oil", at: Date.now() / 1000 - 2 * 3600,
        caption: "", style: {}, tags: [], close: false }
    ],
    //: Close friends, by id (10.6 #2).
    closeFriends: ["u_beth"],
    //: Group chats (10.6 #4): the group and its people; its messages are in
    //: `threads` under its id, like a conversation.
    groups: {},
    //: What another listener has chosen to publish. Only ever these three
    //: things: public mixes, vibes, and interests they have not hidden. A
    //: play count here would be a fixture of something the server has no
    //: endpoint for.
    published: function (handle) {
      var who = this.all.concat(this.others).filter(function (p) { return p.handle === handle; })[0];
      if (!who) return null;
      var circle = this.friendsOf(who);
      return {
        friend_count: circle.friend_count, friends: circle.friends,
        name: who.name, handle: who.handle, avatar: "", joined: 0,
        mixes: PUBLIC_MIXES.filter(function (m) { return m.owner.handle === who.handle; }),
        vibes: [
          { id: 1, query: "how reusable rockets changed the economics of spaceflight",
            title: "Inside the New Space Race", minutes: 5, thread: "", at: 0,
            by: who.name, handle: who.handle },
          { id: 2, query: "why the strait of hormuz moves the oil price",
            title: "The Two-Mile Lane That Moves the Oil", minutes: 3,
            thread: "", at: 0, by: who.name, handle: who.handle }
        ],
        vibe_count: 2,
        interests: ["tech", "world"],
        interest_labels: ["Technology", "World"],
        location: "Austin, TX, USA",
        follows: { following: 3, followers: 4, friends: 2 }
      };
    },
    groupView: function (gid) {
      var self = this, g = this.groups[gid] || { name: "", members: [] };
      var members = g.members.map(function (id) {
        var p = self.byId(id) || { name: "Someone", handle: "" };
        return { name: p.name, handle: p.handle, avatar: p.avatar || "", me: false };
      }).concat([{ name: "You", handle: "you", avatar: "", me: true }]);
      var name = g.name || members.filter(function (m) { return !m.me; })
        .map(function (m) { return m.name.split(" ")[0]; }).join(", ");
      return { user_id: gid, group: true, name: name || "Group", named: !!g.name,
               handle: "", avatar: g.avatar || "", members: members };
    },
    inbox: function () {
      var self = this;
      var rows = Object.keys(this.threads).map(function (id) {
        var msgs = self.threads[id];
        var last = msgs[msgs.length - 1];
        if (self.groups[id]) {
          var gv = self.groupView(id);
          return { thread: id, with: id, group: true, name: gv.name, handle: "", avatar: gv.avatar,
                   members: gv.members, last: last, unread: self.unread[id] || 0 };
        }
        var who = self.byId(id) || { name: "Someone", handle: "" };
        return { thread: id, with: id, name: who.name, handle: who.handle,
                 avatar: who.avatar || "", last: last, unread: self.unread[id] || 0 };
      });
      var total = rows.reduce(function (n, r) { return n + r.unread; }, 0);
      return { threads: rows, unread: total };
    }
  };

  window.fetch = function (input, init) {
    var url = typeof input === "string" ? input : (input && input.url) || "";
    if (url.indexOf("/api/") === -1) return realFetch(input, init);
    var path = url.split("?")[0];
    var method = ((init && init.method) || "GET").toUpperCase();
    var qs = new URLSearchParams((url.split("?")[1] || ""));

    if (path === "/api/audio") {
      var secs = Math.max(1, Number(qs.get("minutes") || 1)) * 60;
      return afterWrite(beginWrite(qs.get("q") || ""), function (cached) {
        return silence(secs, cached);
      });
    }
    if (path === "/api/progress") return json(writeProgress(qs.get("q") || ""));
    if (path === "/api/attach") {
      if (method === "DELETE") return json({ ok: true });
      // Echo the name back so the chip reads like the real thing. No file is
      // ever parsed here - the preview has no server.
      var sent = JSON.parse((init && init.body) || "{}");
      var stub = FIXTURES["/api/attach"];
      return json({
        id: "preview-" + Math.random().toString(36).slice(2, 8),
        kind: sent.kind || "document",
        name: sent.name || sent.url || stub.name,
        chars: sent.kind === "image" ? 0 : stub.chars,
        url: sent.url || "", preview: stub.preview
      });
    }
    // Consent, reporting and blocking (consent.py, moderation.py): the
    // answers are kept for as long as the page is open.
    if (path === "/api/consent" && method === "POST") {
      var cAsk = JSON.parse((init && init.body) || "{}");
      var cAll = FIXTURES["/api/consent"];
      if (cAsk.scope === "terms") {
        if (!cAsk.allow) return json({ error: "To stop agreeing to the Terms, delete your account in Settings." }, 400);
        cAll.terms.accepted = true;
        cAll.terms.accepted_version = cAll.terms.version;
        return json({ ai: cAll.ai, terms: cAll.terms });
      }
      var cAi = cAll.ai;
      cAi.asked = true;
      cAi.given = !!cAsk.allow;
      cAi.answered_version = cAi.version;
      return json({ ai: cAi, terms: cAll.terms });
    }
    // The optional surveys (surveys.py). The preview offers the episode check
    // on every What's next card and the day-3 check-in once per page, so both
    // can be seen - but not under the smoke run (navigator.webdriver), whose
    // checks press tiles the invite would sit over, unless a check asks.
    if (path.indexOf("/api/surveys/") === 0) {
      var svBody = (typeof body === "object" && body) ? body
        : JSON.parse((init && init.body) || "{}");
      if (path === "/api/surveys/offer") {
        var svWant = svBody.moment === "episode_end" ? "episode" : "day3";
        var svOk = PREVIEW_AUTHED() && (!navigator.webdriver || window.FAM_PREVIEW_SURVEYS)
          && !(svWant === "day3" && window.__famSurveyOpened);
        if (svOk && svWant === "day3") window.__famSurveyOpened = true;
        return json({ survey: svOk ? FIXTURES["/api/surveys"].surveys.filter(function (x) {
          return x.id === svWant; })[0] : null });
      }
      if (path === "/api/surveys/answer") {
        if (!svBody.answers || !Object.keys(svBody.answers).length)
          return json({ error: "Pick at least one answer, or tap Not now." }, 400);
        (window.__famSurveyAnswers = window.__famSurveyAnswers || []).push(svBody);
        return json({ ok: true, id: "preview" });
      }
      return json({ ok: true });
    }
    if (path === "/api/report" && method === "POST") {
      return json({ ok: true, id: "preview", hidden: true,
                    message: "Thanks for telling us. We review every report within "
                             + FIXTURES["/api/report"].review_hours + " hours." });
    }
    if (path === "/api/block") {
      var bAsk = method === "POST" ? JSON.parse((init && init.body) || "{}").handle
                                   : new URLSearchParams(url.split("?")[1] || "").get("handle");
      var bList = FIXTURES["/api/blocks"].people;
      if (method === "POST") {
        if (bAsk && !bList.some(function (p) { return p.handle === bAsk; }))
          bList.unshift({ name: "", handle: bAsk, avatar: "" });
        return json({ ok: true, blocked: true });
      }
      FIXTURES["/api/blocks"].people = bList.filter(function (p) { return p.handle !== bAsk; });
      return json({ ok: true, blocked: false });
    }
    // Enough of an account for the entry flow to be walked end to end. There
    // are no credentials here and nothing is checked - the point is the
    // screens, and a preview that cannot get past its own sign-up form is a
    // preview of one screen.
    if (path === "/api/auth/signup" || path === "/api/auth/login") {
      var creds = JSON.parse((init && init.body) || "{}");
      var me = FIXTURES["/api/auth/me"];
      if (creds.email) me.email = creds.email;
      if (creds.phone) me.phone = creds.phone;
      me.authenticated = true;
      return json(me);
    }
    // The two doors (§735): the invite door shows a sample inviter for any
    // code, and nothing here is followed widely enough to be "popular".
    if (path === "/api/invite") return json({ code: "PREVIEW1", link: location.href.split("?")[0] + "?invite=PREVIEW1" });
    if (path.indexOf("/api/invite/") === 0) {
      return json({ name: "Sarah Lin", handle: "sarah", avatar: "", code: path.slice(12),
                    topics: ["Wine country", "Personal Finance", "San Diego Padres"] });
    }
    if (path === "/api/follow/popular") return json({ topics: [] });
    if (path === "/api/push") {
      return json({ available: true, public_key: "", reason: "", subscribed: false,
                    prefs: { daily: true, daily_at: "", breaking: true, finals: true, moments: [],
                             daily_time: "07:30", daily_source: "default" } });
    }
    if (path === "/api/push/prefs") return json({ ok: true, prefs: {} });
    // Forgot password (§244). No mail leaves a preview: any six digits are
    // the code, so the two steps can be walked.
    if (path === "/api/auth/reset") return json({ available: true, reason: "" });
    if (path === "/api/auth/reset/start") {
      return json({ ok: true, message: "If that address has a FAM account, a 6-digit code is on its way. It works for 15 minutes." });
    }
    if (path === "/api/auth/reset/finish") {
      var rs = JSON.parse((init && init.body) || "{}");
      var me2 = FIXTURES["/api/auth/me"];
      if (rs.email) me2.email = rs.email;
      me2.authenticated = true;
      return json(me2);
    }
    // The account's own fields: the first run's required phone number and,
    // with Skip, the name (10.8 packet).
    if (path === "/api/account") {
      var acct = FIXTURES["/api/auth/me"];
      if (method === "POST") {
        var up = JSON.parse((init && init.body) || "{}");
        if (up.phone !== undefined && up.phone !== null) acct.phone = up.phone;
        if (up.display_name !== undefined && up.display_name !== null) acct.display_name = up.display_name;
      }
      return json({ user_id: acct.user_id || "", email: acct.email || "",
                    phone: acct.phone || "", display_name: acct.display_name || "" });
    }
    if (path === "/api/auth/logout") {
      FIXTURES["/api/auth/me"].authenticated = false;
      return json({ ok: true });
    }
    // The intro's answers, kept for as long as the page is open. The real
    // server refuses this without an account; the preview fixture is a
    // signed-in listener, so it accepts.
    if (path === "/api/preferences" && method === "POST") {
      var chosen = JSON.parse((init && init.body) || "{}");
      var stored = FIXTURES["/api/preferences"];
      ["interests", "hidden_interests", "topics", "language", "weekly_recap",
       "intro_done", "profile_interests"].forEach(function (k) {
        if (chosen[k] !== undefined && chosen[k] !== null) stored[k] = chosen[k];
      });
      // Where they say they are. Each part merged on its own, like
      // `PreferenceStore.save`, so the Where you are editor can send a
      // corrected city without resending a country that has not changed -
      // and `label` is derived rather than stored, for the same reason
      // `preferences.Location.label` is a property.
      stored.location = stored.location
        || { city: "", region: "", country: "", label: "" };
      ["city", "region", "country"].forEach(function (k) {
        if (chosen[k] !== undefined && chosen[k] !== null) {
          stored.location[k] = String(chosen[k] || "").trim().slice(0, 60);
        }
      });
      stored.location.label = [stored.location.city, stored.location.region,
                               stored.location.country]
        .filter(function (p) { return !!p; }).join(", ");
      // The pinned row, straight back onto the profile the page is about to
      // redraw. The real server recomputes the whole row from it; the fixture
      // only has to agree about what a pin does, which is that it wins and
      // says so.
      if (chosen.profile_interests !== undefined
          && chosen.profile_interests !== null) {
        var mine = FIXTURES["/api/profile"];
        var by = {};
        (mine.interests_ranked || []).forEach(function (r) { by[r.id] = r; });
        mine.interests_pinned = chosen.profile_interests.slice(0, 5);
        mine.interests_source = mine.interests_pinned.length ? "pinned" : "top";
        if (mine.interests_pinned.length) {
          mine.interests_shown = mine.interests_pinned.map(function (id) {
            return by[id] || { id: id, label: id, kind: "topic" };
          });
        } else {
          mine.interests_shown = (mine.interests_ranked || []).slice(0, 5);
        }
      }
      // `topics_chosen` is the resolved form the interface draws, and the
      // real server derives it from `topics` rather than being told it. The
      // preview does the same derivation so the two cannot disagree about the
      // shape - a fixture that returned a hand-written list would go on
      // passing after the server stopped producing that list.
      stored.topics_chosen = (stored.topics || []).map(function (id) {
        var listed = (stored.catalogue || []).filter(function (c) {
          return c.id === id;
        })[0];
        return { id: id, label: listed ? listed.label : id,
                 icon: listed ? listed.icon : "news", typed: !listed };
      });
      return json(stored);
    }
    // --- people, messages and vibes -----------------------------------
    // The prototype used to hold three invented contacts in the page itself.
    // They are server data now, so the preview has to stand in for the
    // server - the flow being looked at on a phone is "find someone, send
    // them an episode, see it in the thread", and a fixture that never
    // changed would show the first frame of it and stop.
    if (path === "/api/me" && method === "POST") {
      var who = JSON.parse((init && init.body) || "{}");
      var mine = FIXTURES["/api/profile"];
      if (who.name) mine.name = who.name;
      if (who.handle) mine.handle = who.handle;
      if (who.avatar !== undefined && who.avatar !== null) mine.avatar = who.avatar;
      return json(mine);
    }
    // The same faces on their own, for the top of the rails screen (§195).
    // Your own face leads it (§297), with the (+) to your story.
    if (path === "/api/circle") {
      var meP = FIXTURES["/api/profile"];
      return json({ circle: PEOPLE.circle(),
                    me: { name: meP.name || "", handle: meP.handle || "", avatar: meP.avatar || "",
                          stories: PEOPLE.myStories.slice() } });
    }
    // A story with no episode (§297), onto your own story for this page.
    if (path === "/api/story/note" && method === "POST") {
      var nb = JSON.parse((init && init.body) || "{}");
      var note = { id: "n" + Date.now(), kind: "note", text: String(nb.text || "").slice(0, 280),
                   style: nb.style || {}, at: Date.now() / 1000 };
      PEOPLE.myStories.push(note);
      return json(note);
    }
    var unnote = /^\/api\/story\/note\/(.+)$/.exec(path);
    if (unnote && method === "DELETE") {
      PEOPLE.myStories = PEOPLE.myStories.filter(function (v) { return String(v.id) !== decodeURIComponent(unnote[1]); });
      return json({ ok: true });
    }
    // yourFAM's Listening and Rankings tabs (§727): a fixed listener's
    // numbers, the shape `/api/profile/stats` sends. Layout only - the
    // numbers are made up for the fixture, like every number on this page.
    if (path === "/api/profile/stats") {
      var per = { week: "week", all: "all" }[qs.get("period")] || "month";
      var scale = { week: 0.25, month: 1, all: 4 }[per];
      var words = { week: "the last 7 days", month: "the last 30 days", all: "all time" }[per];
      var cats = [
        ["sports", "Sport", 38, [["Eagles", 41], ["Phillies", 17], ["F1", 9]]],
        ["world", "World", 22, [["Elections", 19], ["Courts", 12], ["Congress", 9]]],
        ["science", "Science", 18, [["Space", 21], ["Climate", 14]]],
        ["money", "Money & markets", 12, [["Fed rates", 15], ["Rent", 10]]],
        ["culture", "Culture", 10, [["Film & TV", 8]]]
      ].map(function (c) {
        return { id: c[0], label: c[1], share: c[2], stories: Math.max(1, Math.round(c[2] * 2.14 * scale)),
                 subjects: c[3].map(function (x) { return { id: x[0].toLowerCase(), label: x[0],
                   stories: Math.max(1, Math.round(x[1] * scale)) }; }) };
      });
      var tops = { sports: 3, world: 15, science: 9, money: 40, culture: 22 };
      return json({ account: true, period: per,
        listening: { period: per, period_words: words, minutes: Math.round(2840 * scale),
                     minutes_since: Date.now() / 1000 - 40 * 86400, stories: Math.round(214 * scale),
                     streak: 23, longest_streak: 31, categories: cats, unfiled: 0,
                     top_subject: { id: "eagles", label: "Eagles", stories: Math.max(1, Math.round(41 * scale)), category: "sports" } },
        rankings: { period: per, period_words: words, stories: Math.round(214 * scale),
                    fam: { field: 1200, top: 6 }, follows: { field: 13, top: 18 }, follow_count: 12,
                    categories: cats.map(function (c) { return { id: c.id, label: c.label, stories: c.stories,
                                                                 field: 400, top: tops[c.id] }; })
                      .sort(function (a, b) { return a.top - b.top; }),
                    matches: [{ name: "Jordan Lee", handle: "jordan", avatar: "", match: 87 },
                              { name: "Priya Shah", handle: "priya", avatar: "", match: 81 },
                              { name: "Sam Ortiz", handle: "sam", avatar: "", match: 74 }] } });
    }
    if (path === "/api/profile") {
      var prof = FIXTURES["/api/profile"];
      prof.circle = PEOPLE.circle();
      prof.stories = PEOPLE.myStories.slice();
      return json(prof);
    }
    if (path === "/api/interest") {
      var iid = qs.get("id") || "", ilabel = qs.get("label") || iid;
      var cards = [];
      if (qs.get("filter") === "friends") {
        // What the people this listener follows vibed, on the subject. The
        // fixture's friends vibed two things; matched on the facet's words.
        var onIt = {};
        (FIXTURES["/api/interest"][iid] || []).forEach(function (c) { onIt[c.query] = true; });
        cards = PEOPLE.published("beth").vibes.filter(function (v) {
          return onIt[v.query];
        }).map(function (v) {
          return { query: v.query, title: v.title, minutes: v.minutes, source: "vibe",
                   vibed_by: { name: "Beth Solomon", handle: "beth", avatar: "" } };
        });
        return json({ label: ilabel, episodes: cards, more: false,
                      reason: cards.length ? "" : "Nobody you follow has vibed anything on this yet." });
      }
      cards = (FIXTURES["/api/interest"][iid] || []).slice();
      var off = Number(qs.get("offset") || 0), lim = Number(qs.get("limit") || 6);
      return json({ label: (FIXTURES["/api/preferences"].interests_all || []).filter(function (r) {
                      return r.id === iid; }).map(function (r) { return r.label; })[0] || ilabel,
                    episodes: cards.slice(off, off + lim), more: cards.length > off + lim,
                    reason: cards.length ? "" : "Nothing on this yet. Search it, and yours is the first." });
    }

    // ---- §142: listening history, autocorrect, delete chat, one-time follows
    //
    // History is kept in this page's memory, the shape `/api/history` answers
    // with and the same rules: two weeks, newest first, one row per episode
    // per surface, and Explore refused.
    if (path === "/api/history" && method === "POST") {
      var hb = JSON.parse((init && init.body) || "{}");
      var surfaces = ["myfam", "dailyfam", "search", "other"];
      if (!PREVIEW_AUTHED()) return json({ ok: true, remembered: false });
      if (surfaces.indexOf(hb.surface) === -1) return json({ ok: true, remembered: false });
      var hctx = hb.context || "";
      var twin = PREVIEW_HISTORY.filter(function (h) {
        return h.query === hb.query && h.minutes === hb.minutes
            && h.context === hctx && h.surface === hb.surface; })[0];
      if (hb.retitle) {
        PREVIEW_HISTORY.forEach(function (h) {
          if (h.query === hb.query && h.minutes === hb.minutes
              && h.context === hctx && hb.title) h.title = hb.title; });
        return json({ ok: true, remembered: true });
      }
      if (twin) PREVIEW_HISTORY.splice(PREVIEW_HISTORY.indexOf(twin), 1);
      PREVIEW_HISTORY.unshift({ query: hb.query, minutes: hb.minutes, surface: hb.surface,
                                title: hb.title || (twin ? twin.title : ""),
                                context: hb.context || "", at: Date.now() / 1000 });
      return json({ ok: true, remembered: true });
    }
    if (path === "/api/history") {
      if (!PREVIEW_AUTHED()) return json({ error: "You need an account for this." }, 401);
      var hs = qs.get("surface") || "";
      var cutoff = Date.now() / 1000 - 14 * 86400;
      return json({ items: PREVIEW_HISTORY.filter(function (h) {
                      return h.at >= cutoff && (!hs || h.surface === hs); }),
                    surfaces: ["myfam", "dailyfam", "search", "other"], days: 14 });
    }
    // A handful of the corrections `autocorrect.py` makes, so the behaviour
    // can be felt on a phone. The real list is the server's; this has no
    // dictionary and says nothing about any word it does not know.
    if (path === "/api/spell") {
      var sb = JSON.parse((init && init.body) || "{}");
      var FIX = { teh: "the", recieve: "receive", definately: "definitely",
                  tomorow: "tomorrow", becuase: "because", wiht: "with",
                  taht: "that", im: "I'm", dont: "don't", thats: "that's",
                  goverment: "government", leage: "league" };
      return json({ available: true, corrections: (sb.words || []).map(function (w, i) {
        var low = String(w || "").toLowerCase();
        if (w !== low && !((sb.first || [])[i] && w.slice(1) === low.slice(1))) return null;
        var fix = FIX[low] || null;
        if (fix && w !== low) fix = fix.charAt(0).toUpperCase() + fix.slice(1);
        return fix;
      }) });
    }
    if (path === "/api/friends/announced") {
      if (!PREVIEW_AUTHED()) return json({ error: "You need an account for this." }, 401);
      var ab = JSON.parse((init && init.body) || "{}");
      if (ab.user_id) PEOPLE.announced[ab.user_id] = true;
      return json({ ok: true });
    }
    if (path === "/api/messages/thread" && method === "DELETE") {
      if (!PREVIEW_AUTHED()) return json({ error: "You need an account for this." }, 401);
      var gone = qs.get("with") || "";
      delete PEOPLE.threads[gone];
      PEOPLE.unread[gone] = 0;
      return json({ ok: true, unread: PEOPLE.inbox().unread });
    }
    if (path === "/api/friends") return json(PEOPLE.graph());
    if (path === "/api/friends/seen") {
      PEOPLE.seenFollowers = true;
      return json({ ok: true });
    }
    if (path === "/api/person") {
      var found = PEOPLE.published(
        String(qs.get("handle") || "").replace(/^@/, ""));
      return found ? json(found)
                   : json({ error: "No listener by that handle." }, 404);
    }
    if (path === "/api/people") {
      var term = (qs.get("q") || "").toLowerCase();
      return json({ people: PEOPLE.all.filter(function (p) {
        return term.length >= 2 &&
          (p.handle.indexOf(term) === 0 || p.name.toLowerCase().indexOf(term) !== -1);
      }).map(function (p) {
        return { user_id: p.user_id, name: p.name, handle: p.handle,
                 avatar: "", following: PEOPLE.following.indexOf(p.user_id) !== -1 };
      }) });
    }
    if (path === "/api/friends/follow" && method === "POST") {
      var asked = JSON.parse((init && init.body) || "{}");
      var who = asked.user_id || (PEOPLE.all.concat(PEOPLE.others).filter(function (p) {
        return asked.handle && p.handle === asked.handle; })[0] || {}).user_id;
      if (who && PEOPLE.following.indexOf(who) === -1) PEOPLE.following.push(who);
      return json({ ok: true, counts: PEOPLE.graph().counts });
    }
    if (path === "/api/friends/requests/accept" || path === "/api/friends/requests/decline"
        || path === "/api/friends/remove") {
      var ans = JSON.parse((init && init.body) || "{}").user_id || "";
      if (path.slice(-6) === "accept") {
        if (ans && PEOPLE.following.indexOf(ans) === -1) PEOPLE.following.push(ans);
      } else {
        var fi = PEOPLE.followers.indexOf(ans);
        if (fi !== -1) PEOPLE.followers.splice(fi, 1);
        if (path.slice(-6) === "remove") {
          var gi = PEOPLE.following.indexOf(ans);
          if (gi !== -1) PEOPLE.following.splice(gi, 1);
        }
      }
      return json({ ok: true, counts: PEOPLE.graph().counts });
    }
    if (path === "/api/friends/follow" && method === "DELETE") {
      var drop = PEOPLE.following.indexOf(qs.get("user_id"));
      if (drop !== -1) PEOPLE.following.splice(drop, 1);
      return json({ ok: true, counts: PEOPLE.graph().counts });
    }
    if (path === "/api/messages" && method === "GET") return json(PEOPLE.inbox());
    if (path === "/api/messages/thread") {
      var withId = qs.get("with") || "";
      // `since` is what makes an open conversation live, so the preview has
      // to answer it the way the server does: only what arrived after that
      // id, and a cursor back either way. A stub that ignored it would let
      // the poll look like it was working while replacing the conversation
      // with itself every two seconds.
      var since = Number(qs.get("since") || 0);
      var all = (PEOPLE.threads[withId] || []).slice();
      var fresh = since ? all.filter(function (m) { return m.id > since; }) : all;
      // Opening a conversation reads it, the way `mark_read` does.
      if (!since) PEOPLE.unread[withId] = 0;
      var head = all.length ? all[all.length - 1].id : since;
      return json({
        with: PEOPLE.groups[withId] ? PEOPLE.groupView(withId)
          : PEOPLE.byId(withId) || { user_id: withId, name: "Someone", handle: "" },
        messages: fresh, partial: !!since, head: head
      });
    }
    // Group chats (10.6 #4), the server's shape.
    if (path === "/api/messages/groups" && method === "POST") {
      if (!PREVIEW_AUTHED()) return json({ detail: "You need an account for this." }, 401);
      var gb = JSON.parse((init && init.body) || "{}");
      var gids = (gb.user_ids || []).filter(function (u) { return !!PEOPLE.byId(u); });
      if (gids.length < 2) return json({ detail: "Pick at least two people for a group." }, 400);
      var gid = "g:preview" + (Object.keys(PEOPLE.groups).length + 1);
      PEOPLE.groups[gid] = { name: String(gb.name || "").trim().slice(0, 60), members: gids };
      PEOPLE.threads[gid] = [{ id: 1, thread: gid, mine: true, kind: "system",
        text: "started the group", query: "", minutes: 0, title: "", at: Date.now() / 1000 }];
      return json({ ok: true, group: PEOPLE.groupView(gid) });
    }
    // A group's picture (10.11 packet).
    var gphoto = /^\/api\/messages\/groups\/(.+)\/photo$/.exec(path);
    if (gphoto && method === "POST") {
      var gp = decodeURIComponent(gphoto[1]);
      if (!PEOPLE.groups[gp]) return json({ detail: "You are not in that group." }, 404);
      PEOPLE.groups[gp].avatar = String(JSON.parse((init && init.body) || "{}").avatar || "");
      return json({ ok: true, group: PEOPLE.groupView(gp) });
    }
    var gpath = /^\/api\/messages\/groups\/(.+)$/.exec(path);
    if (gpath) {
      var gk = decodeURIComponent(gpath[1]);
      if (!PEOPLE.groups[gk]) return json({ detail: "You are not in that group." }, 404);
      if (method === "PATCH") {
        PEOPLE.groups[gk].name = String(JSON.parse((init && init.body) || "{}").name || "").trim().slice(0, 60);
        return json({ ok: true, group: PEOPLE.groupView(gk) });
      }
      delete PEOPLE.groups[gk];
      delete PEOPLE.threads[gk];
      return json({ ok: true, unread: PEOPLE.inbox().unread });
    }
    // Close friends (10.6 #2).
    if (path === "/api/close-friends") {
      if (!PREVIEW_AUTHED()) return json({ detail: "You need an account for this." }, 401);
      if (method === "POST") {
        var cfb = JSON.parse((init && init.body) || "{}");
        var at = PEOPLE.closeFriends.indexOf(cfb.user_id);
        if (cfb.on && at === -1) PEOPLE.closeFriends.push(cfb.user_id);
        if (!cfb.on && at !== -1) PEOPLE.closeFriends.splice(at, 1);
        return json({ ok: true, close: !!cfb.on, count: PEOPLE.closeFriends.length });
      }
      var cg = PEOPLE.graph(), cseen = {}, crows = [];
      cg.friends.concat(cg.following, cg.followers).forEach(function (p) {
        if (cseen[p.user_id]) return;
        cseen[p.user_id] = true;
        crows.push({ user_id: p.user_id, name: p.name, handle: p.handle, avatar: p.avatar || "",
                     close: PEOPLE.closeFriends.indexOf(p.user_id) !== -1 });
      });
      return json({ people: crows, count: PEOPLE.closeFriends.length });
    }
    // Taking your own vibe off your story (10.6 #1).
    var unstory = /^\/api\/vibe\/story\/(\d+)$/.exec(path);
    if (unstory && method === "DELETE") {
      var before = PEOPLE.myStories.length;
      PEOPLE.myStories = PEOPLE.myStories.filter(function (v) { return v.id !== Number(unstory[1]); });
      return json({ ok: PEOPLE.myStories.length !== before });
    }
    // The drop-down's poll. Nothing arrives on its own in a fixture - there
    // is no second listener typing - so this reports the cursor and silence,
    // which is the honest fixture answer and the one the banner has to
    // survive. `famPreviewNotify` below is how the smoke test makes something
    // happen.
    if (path === "/api/notifications") {
      if (qs.get("bootstrap")) {
        return json({ messages: [], follows: [], head: NOTIFY.head,
                      unread: PEOPLE.inbox().unread });
      }
      var pending = NOTIFY.pending.splice(0, NOTIFY.pending.length);
      pending.forEach(function (m) { NOTIFY.head = Math.max(NOTIFY.head, m.id); });
      return json({ messages: pending,
                    // Never somebody already announced, as the server
                    // filters `unannounced=True` (§142).
                    follows: NOTIFY.follows.splice(0, NOTIFY.follows.length)
                      .filter(function (p) { return !PEOPLE.announced[p.user_id]; }),
                    head: NOTIFY.head, unread: PEOPLE.inbox().unread });
    }
    if (path === "/api/messages" && method === "POST") {
      var sent = JSON.parse((init && init.body) || "{}");
      var to = sent.to || "";
      if (!PEOPLE.threads[to]) PEOPLE.threads[to] = [];
      var written = {
        id: PEOPLE.threads[to].length + 1, thread: to, mine: true,
        kind: sent.query ? "episode" : "text", text: sent.text || "",
        query: sent.query || "", minutes: sent.minutes || 3,
        title: sent.title || "", at: Date.now() / 1000
      };
      PEOPLE.threads[to].push(written);
      // The written row, because the sender draws their message immediately
      // and then swaps this in for it - it carries the id the poll
      // de-duplicates on, and without it the same message arrives twice.
      return json({ ok: true, message: written });
    }
    // ---- comments on an episode (10.5 #8), `social.comments`' shape: most
    // liked then newest, replies oldest first under them. Explore's episodes
    // arrive with a thread so the sheet can be looked at.
    if (path === "/api/comments" && method === "GET") {
      var cq = qs.get("q") || "", cm = Number(qs.get("minutes") || 3);
      return json({ comments: commentsBody(cq, cm), count: commentRows(cq, cm).length });
    }
    if (path === "/api/comments" && method === "POST") {
      if (!PREVIEW_AUTHED()) return json({ detail: "You need an account for this." }, 401);
      var cb = JSON.parse((init && init.body) || "{}");
      var ctext = String(cb.text || "").replace(/\s+/g, " ").trim().slice(0, 500);
      if (!ctext) return json({ detail: "Write something first." }, 400);
      var cparent = 0;
      if (cb.parent_id) {
        var chost = COMMENTS.filter(function (c) { return c.id === Number(cb.parent_id); })[0];
        if (!chost || chost.query !== cb.query || chost.minutes !== Number(cb.minutes)) {
          return json({ detail: "That comment is not here any more." }, 400);
        }
        cparent = chost.parent_id || chost.id;
      }
      var crow = { id: NEXT_COMMENT++, user_id: "me", query: String(cb.query || ""),
                   minutes: Number(cb.minutes || 3), parent_id: cparent, text: ctext,
                   at: Date.now() / 1000, likers: {} };
      COMMENTS.push(crow);
      return json(commentDict(crow));
    }
    var clike = /^\/api\/comments\/(\d+)\/like$/.exec(path);
    if (clike) {
      if (!PREVIEW_AUTHED()) return json({ detail: "You need an account for this." }, 401);
      var lb = JSON.parse((init && init.body) || "{}");
      var lrow = COMMENTS.filter(function (c) { return c.id === Number(clike[1]); })[0];
      if (!lrow) return json({ detail: "That comment is not here any more." }, 404);
      if (lb.on === false) delete lrow.likers.me; else lrow.likers.me = 1;
      return json({ id: lrow.id, likes: likeCount(lrow), liked: lb.on !== false });
    }
    var cdel = /^\/api\/comments\/(\d+)$/.exec(path);
    if (cdel && method === "DELETE") {
      var did = Number(cdel[1]);
      var drow = COMMENTS.filter(function (c) { return c.id === did; })[0];
      if (!drow || drow.user_id !== "me") return json({ ok: false });
      COMMENTS = COMMENTS.filter(function (c) { return c.id !== did && c.parent_id !== did; });
      return json({ ok: true });
    }
    if (path === "/api/explore") {
      var ex = JSON.parse(JSON.stringify(FIXTURES["/api/explore"]));
      (ex.episodes || []).forEach(function (e) {
        e.comments = commentRows(e.query, e.minutes).length;
      });
      return json(ex);
    }
    // The picture behind the reel and the player: see PREVIEW_PICTURE_JS.
    if (path === "/api/episode/card") {
      return json({ thumb: previewPicture((qs.get("q") || "") + " " + (qs.get("title") || "")),
                    fallback: false, searcher: "",
                    logos: previewLogos((qs.get("q") || "") + " " + (qs.get("title") || "")) });
    }
    // ---- a vibe as a post (§547): `/api/vibe/posts`' shape, from the same
    // vibes the grids draw; likes and replies kept on the page, replies in
    // COMMENTS under the vibe's id (`echo_id`) so they never reach an
    // episode's own thread.
    if (path === "/api/vibe/posts") {
      var vph = String(qs.get("handle") || "").replace(/^@/, "");
      var vsrc = vph ? PEOPLE.published(vph)
                     : { name: "You", handle: "you", avatar: "", vibes: PEOPLE.vibes };
      if (!vsrc) return json({ error: "No listener by that handle." }, 404);
      var vlines = ((FIXTURES["/api/transcript"] || {}).sentences || []);
      var vnow = Date.now() / 1000;
      return json({ person: { name: vsrc.name, handle: vsrc.handle, avatar: vsrc.avatar || "",
                              explicit: false },
                    mine: !vph, more: false,
                    posts: (vsrc.vibes || []).map(function (v, i) {
        // A friend's posts get ids of their own, apart from each other
        // friend's and from yours (yours are under 5000).
        var pid = vph ? 5000 + (PEOPLE.all.concat(PEOPLE.others).map(function (x) {
                          return x.handle; }).indexOf(vph) + 1) * 100 + i
                      : (v.id || i + 1);
        var st = VIBE_POSTS[pid] || (VIBE_POSTS[pid] = { likes: (i * 5 + 3) % 9, liked: false });
        var rows = COMMENTS.filter(function (c) { return c.echo_id === pid; });
        var tops = vibeReplyBody(pid);
        var line = vlines.length && i % 2 === 0
          ? { text: vlines[(i * 2 + 1) % vlines.length], at: 12 + i * 9 } : null;
        return { id: pid, query: v.query, title: v.title || v.query, minutes: v.minutes || 3,
                 at: v.at || vnow - (i * 2 + 1) * 86400, caption: v.caption || "",
                 line: line, likes: st.likes, liked: st.liked, replies: rows.length,
                 top_reply: tops[0] || null,
                 heard: { count: i % 3, faces: [] },
                 thumb: previewPicture(v.query + " " + (v.title || "")),
                 topic: "" };
      }) });
    }
    var vplike = /^\/api\/vibe\/(\d+)\/like$/.exec(path);
    if (vplike) {
      if (!PREVIEW_AUTHED()) return json({ detail: "You need an account for this." }, 401);
      var vpl = JSON.parse((init && init.body) || "{}");
      var vps = VIBE_POSTS[Number(vplike[1])] || (VIBE_POSTS[Number(vplike[1])] = { likes: 0, liked: false });
      var von = vpl.on !== false;
      if (von !== vps.liked) vps.likes = Math.max(0, vps.likes + (von ? 1 : -1));
      vps.liked = von;
      return json({ id: Number(vplike[1]), likes: vps.likes, liked: von });
    }
    var vrl = /^\/api\/vibe\/replies\/(\d+)\/like$/.exec(path);
    if (vrl) {
      if (!PREVIEW_AUTHED()) return json({ detail: "You need an account for this." }, 401);
      var vrlb = JSON.parse((init && init.body) || "{}");
      var vrlr = COMMENTS.filter(function (c) { return c.id === Number(vrl[1]) && c.echo_id; })[0];
      if (!vrlr) return json({ detail: "That reply is not here any more." }, 404);
      if (vrlb.on === false) delete vrlr.likers.me; else vrlr.likers.me = 1;
      return json({ id: vrlr.id, likes: likeCount(vrlr), liked: vrlb.on !== false });
    }
    var vrd = /^\/api\/vibe\/replies\/(\d+)$/.exec(path);
    if (vrd && method === "DELETE") {
      var vrdId = Number(vrd[1]);
      var vrdRow = COMMENTS.filter(function (c) { return c.id === vrdId && c.echo_id; })[0];
      if (!vrdRow || (vrdRow.user_id !== "me" && vrdRow.echo_id >= 5000)) return json({ ok: false });
      COMMENTS = COMMENTS.filter(function (c) { return c.id !== vrdId && c.parent_id !== vrdId; });
      return json({ ok: true });
    }
    var vprep = /^\/api\/vibe\/(\d+)\/replies$/.exec(path);
    if (vprep && method === "GET") {
      var vrid = Number(vprep[1]);
      return json({ replies: vibeReplyBody(vrid),
                    count: COMMENTS.filter(function (c) { return c.echo_id === vrid; }).length,
                    mine: vrid < 5000 });
    }
    if (vprep && method === "POST") {
      if (!PREVIEW_AUTHED()) return json({ detail: "You need an account for this." }, 401);
      var vrb = JSON.parse((init && init.body) || "{}");
      var vrt = String(vrb.text || "").replace(/\s+/g, " ").trim().slice(0, 500);
      if (!vrt) return json({ detail: "Write something first." }, 400);
      var vhost = vrb.parent_id ? COMMENTS.filter(function (c) {
        return c.id === Number(vrb.parent_id) && c.echo_id === Number(vprep[1]); })[0] : null;
      var vrow = { id: NEXT_COMMENT++, user_id: "me", query: "", minutes: 0,
                   echo_id: Number(vprep[1]), parent_id: vhost ? (vhost.parent_id || vhost.id) : 0,
                   text: vrt, at: Date.now() / 1000, likers: {} };
      COMMENTS.push(vrow);
      return json(commentDict(vrow));
    }
    if (path === "/api/vibes") {
      var vfiles = window.__famVibeFiles || {};
      return json({ vibes: PEOPLE.vibes.map(function (v) {
                      var o = {}; for (var k in v) o[k] = v[k];
                      o.folder_id = vfiles[v.query + "|" + (v.minutes || 0)] || "";
                      return o; }),
                    folders: window.__famVibeFolders || [],
                    count: PEOPLE.vibes.length });
    }
    if (path === "/api/vibe" || path === "/api/echo") {
      var vibeBody = method === "POST"
        ? JSON.parse((init && init.body) || "{}")
        : { query: qs.get("q"), minutes: Number(qs.get("minutes") || 3) };
      if (method === "DELETE") {
        PEOPLE.vibes = PEOPLE.vibes.filter(function (v) {
          return v.query !== vibeBody.query; });
        return json({ ok: true });
      }
      PEOPLE.vibes.unshift({
        id: PEOPLE.vibes.length + 1, query: vibeBody.query,
        title: vibeBody.title || vibeBody.query, minutes: vibeBody.minutes || 3,
        thread: "", at: Date.now() / 1000, by: "You", handle: "you",
        caption: String(vibeBody.caption || "").replace(/\s+/g, " ").trim().slice(0, 150)
      });
      // And on your story, laid out as it was composed (10.6 #1, #2).
      PEOPLE.myStories = PEOPLE.myStories.filter(function (v) { return v.query !== vibeBody.query; });
      PEOPLE.myStories.push({
        id: 100 + PEOPLE.vibes.length, query: vibeBody.query,
        title: vibeBody.title || vibeBody.query, minutes: vibeBody.minutes || 3, thread: "",
        at: Date.now() / 1000, caption: PEOPLE.vibes[0].caption, style: vibeBody.style || {},
        tags: (vibeBody.tags || []).map(function (t) {
          var who = PEOPLE.all.filter(function (p) { return p.handle === t.handle; })[0];
          return who ? { handle: who.handle, name: who.name, x: t.x, y: t.y } : null;
        }).filter(Boolean),
        close: vibeBody.audience === "close" });
      return json(PEOPLE.vibes[0]);
    }
    // "View more" on a rail. The real endpoint reorders the same bank the
    // feed does and marks what is already written; here the bank is the
    // fixture, and a few are marked ready so the ordering and the badge can
    // be looked at on a phone.
    if (path === "/api/myfam/section") {
      var wantKey = qs.get("key") || "most_played";
      var grouped = FIXTURES["/api/myfam/section:" + wantKey];
      if (grouped) {
        var copy = JSON.parse(JSON.stringify(grouped));
        copy.minutes = Number(qs.get("minutes") || 3);
        return json(pageSection(copy, qs));
      }
      var section = FIXTURES["/api/myfam"].sections.filter(function (s) {
        return s.key === wantKey; })[0];
      if (!section) return json({ error: "No such section." }, 404);
      var seen = {};
      section.topics.forEach(function (t) { seen[t.id] = true; });
      var rest = FIXTURES["/api/topics"].topics.filter(function (t) {
        return !seen[t.id]; });
      var all = section.topics.concat(rest).map(function (t, i) {
        var copy = {}; for (var k in t) copy[k] = t[k];
        copy.cached = (i % 3 === 0);
        return copy;
      });
      all.sort(function (a, b) { return (a.cached === b.cached) ? 0 : (a.cached ? -1 : 1); });
      return json(pageSection({
        key: wantKey, title: section.title, topics: all,
        ready: all.filter(function (t) { return t.cached; }).length,
        minutes: Number(qs.get("minutes") || 3),
        empty_reason: "", personalised: true,
        algo: "preview"
      }, qs));
    }
    if (path === "/api/mixes" && method === "GET") return json(mixes);
    // The morning's new mix (§550): the fixture's first mix is this
    // morning's, so the dot on the myFAM tab can be seen.
    if (path === "/api/mixes/fresh") {
      var firstMix = (mixes.mixes || [])[0];
      return json({ fresh: firstMix ? [firstMix.id] : [],
                    edition: firstMix ? new Date().toISOString().slice(0, 10) + "T05:00" : "" });
    }
    // "Recommended topics" in the listener's order (11.7 packet). A preview
    // has no listening history, so it is the catalogue's own order - what
    // the server answers for somebody who has played nothing.
    if (path.indexOf("/api/mixes/recommended") === 0) {
      return json({ order: FIXTURES["/api/preferences"].catalogue.map(function (c) { return "f:" + c.id; }),
                    personalised: false });
    }
    // Joint mixes: the invite link, and turning it off. Nobody else is in a
    // preview to open it.
    var inviteVerb = path.match(/^\/api\/mixes\/([^/]+)\/invite$/);
    if (inviteVerb) {
      var inv = mixes.mixes.filter(function (m) { return m.id === inviteVerb[1]; })[0];
      if (!inv) return json({ error: "That mix no longer exists." }, 404);
      return json(method === "DELETE" ? inv : { url: "/j/preview-" + inv.id, name: inv.name, members: 0 });
    }
    if (path === "/api/mixes/join") {
      return json({ error: "That invite has been turned off, or the mix no longer exists." }, 404);
    }
    if (path === "/api/mixes" && method === "POST") {
      var body = JSON.parse((init && init.body) || "{}");
      var made = buildMix("m" + (nextMixId++), body.name || "New mix",
                          body.topic_ids || [], body.public !== false, body.cover || "");
      mixes.mixes.push(made);
      return json(made);
    }
    // Other listeners' mixes: search, one opened, the (+), and sharing.
    if (path === "/api/mixes/public" && method === "GET") {
      var pq = (qs.get("q") || "").trim();
      return json({ query: pq, mixes: PUBLIC_MIXES.filter(function (m) {
        return publicMixMatches(m, pq); }) });
    }
    if (path.indexOf("/api/mixes/public/") === 0) {
      var one = PUBLIC_MIXES.filter(function (m) { return m.id === path.split("/").pop(); })[0];
      return one ? json(one) : json({ error: "That mix is private or no longer exists." }, 404);
    }
    var mixVerb = path.match(/^\/api\/mixes\/([^/]+)\/(add|share)$/);
    if (mixVerb && mixVerb[2] === "add" && method === "DELETE") {
      var had = mixes.mixes.length;
      mixes.mixes = mixes.mixes.filter(function (m) { return m.source_id !== mixVerb[1]; });
      if (mixes.mixes.length === had) return json({ error: "That mix is not in your DailyFAM." }, 404);
      PUBLIC_MIXES.forEach(function (m) { if (m.id === mixVerb[1]) m.added = false; });
      return json({ ok: true });
    }
    if (mixVerb && method === "POST") {
      if (mixVerb[2] === "add") {
        var src = PUBLIC_MIXES.filter(function (m) { return m.id === mixVerb[1]; })[0];
        if (!src) return json({ error: "That mix is private or no longer exists." }, 404);
        if (src.added) return json({ error: "That mix is already in your DailyFAM." }, 400);
        var name = src.name;
        if (mixes.mixes.some(function (m) { return m.name.toLowerCase() === name.toLowerCase(); }))
          name = src.name + " \u00b7 @" + src.owner.handle;
        var copy = buildMix("m" + (nextMixId++), name, src.items, false, src.cover || "");
        copy.source_id = src.id;
        copy.from = { name: src.owner.name, handle: src.owner.handle };
        mixes.mixes.push(copy);
        src.added = true;
        return json(copy);
      }
      var mine = mixes.mixes.filter(function (m) { return m.id === mixVerb[1]; })[0];
      if (!mine) return json({ error: "That mix no longer exists." }, 404);
      if (!mine.public) return json({ error: "Only a public mix can be shared. Make it public first." }, 409);
      return json(mixShareBody(mine));
    }
    if (path.indexOf("/api/mixes/") === 0) {
      var id = path.split("/").pop();
      var at = mixes.mixes.findIndex(function (m) { return m.id === id; });
      if (at === -1) return json({ error: "That mix no longer exists." }, 404);
      if (method === "DELETE") { mixes.mixes.splice(at, 1); return json({ ok: true }); }
      var patch = JSON.parse((init && init.body) || "{}");
      var current = mixes.mixes[at];
      // A (+) sends operations (§498), merged into the mix as it stands.
      if (patch.topic_ids === undefined && (patch.add || patch.remove)) {
        var gone = (patch.remove || []).map(function (r) { return String(r).toLowerCase(); });
        patch.topic_ids = current.items.filter(function (i) {
          return gone.indexOf(i.id.toLowerCase()) === -1;
        }).map(function (i) {
          return i.custom ? { query: i.query, title: i.title } : i.id;
        }).concat(patch.add || []);
      }
      mixes.mixes[at] = buildMix(id, patch.name || current.name,
        patch.topic_ids !== undefined ? patch.topic_ids : current.items,
        patch.public !== undefined ? patch.public : current.public,
        patch.cover !== undefined ? String(patch.cover || "") : current.cover);
      if (current.from) {
        mixes.mixes[at].from = current.from;
        mixes.mixes[at].source_id = current.source_id;
      }
      return json(mixes.mixes[at]);
    }
    // Save for later. Kept in memory for the life of the page: the point of
    // the preview is the flow - press save, watch the icon go green, press it
    // again - and a fixture that never changed would show the first frame of
    // it and stop.
    //
    // The `q=` form is the save control asking whether it is lit, which is
    // what draws its state when an episode starts.
    if (path.indexOf("/api/saved?") === 0 && method === "GET") {
      var askQ = new URLSearchParams(path.split("?")[1] || "");
      if (askQ.get("q")) {
        var isOn = FIXTURES["/api/saved"].items.some(function (i) {
          return i.query === askQ.get("q")
            && String(i.minutes) === String(askQ.get("minutes")); });
        return json({ saved: isOn });
      }
    }
    if (path.indexOf("/api/saved") === 0 && method === "DELETE"
        && path.indexOf("/api/saved/") !== 0) {
      var offQ = new URLSearchParams(path.split("?")[1] || "");
      var shelfOff = FIXTURES["/api/saved"];
      shelfOff.items = shelfOff.items.filter(function (i) {
        return !(i.query === offQ.get("q")
                 && String(i.minutes) === String(offQ.get("minutes"))); });
      return json({ ok: true, saved: false });
    }
    if (path === "/api/saved" && method === "POST") {
      var wanted = JSON.parse((init && init.body) || "{}");
      var shelf = FIXTURES["/api/saved"];
      var already = shelf.items.filter(function (i) {
        return i.query === wanted.query && i.minutes === wanted.minutes; })[0];
      var item = already || {
        id: "sav_" + Math.random().toString(36).slice(2, 8),
        folder_id: wanted.folder_id || "", query: wanted.query,
        minutes: wanted.minutes || 2, title: wanted.title || wanted.query,
        source: wanted.source || "", created: Date.now() / 1000,
        last_played: 0
      };
      if (!already) shelf.items.unshift(item);
      return json({ ok: true, saved: true, item: item });
    }
    // Folders on both shelves (after §161): the saved shelf's live in its
    // fixture, the vibe shelf's here, and a vibe's folder is keyed on the
    // episode as the server keys it.
    if (!window.__famVibeFolders) { window.__famVibeFolders = []; window.__famVibeFiles = {}; }
    var VFOLD = window.__famVibeFolders, VFILE = window.__famVibeFiles;
    var recount = function () {
      var sv = FIXTURES["/api/saved"];
      (sv.folders || []).forEach(function (f) {
        f.items = sv.items.filter(function (i) { return i.folder_id === f.id; }).length; });
      VFOLD.forEach(function (f) {
        f.items = Object.keys(VFILE).filter(function (k) { return VFILE[k] === f.id; }).length; });
    };
    if (path === "/api/vibes/file" && method === "POST") {
      var vf = JSON.parse((init && init.body) || "{}");
      if (vf.folder_id && !VFOLD.some(function (f) { return f.id === vf.folder_id; }))
        return json({ error: "No such folder." }, 400);
      var vkey = vf.query + "|" + (vf.minutes || 0);
      if (vf.folder_id) VFILE[vkey] = vf.folder_id; else delete VFILE[vkey];
      recount();
      return json({ ok: true, folder_id: vf.folder_id || "" });
    }
    if (path.indexOf("/api/saved/folders/") === 0) {
      var fid = path.split("/")[4];
      var inSaved = FIXTURES["/api/saved"].folders;
      var list = inSaved.some(function (f) { return f.id === fid; }) ? inSaved : VFOLD;
      var fold = list.filter(function (f) { return f.id === fid; })[0];
      if (method === "DELETE") {
        if (fold) list.splice(list.indexOf(fold), 1);
        FIXTURES["/api/saved"].items.forEach(function (i) { if (i.folder_id === fid) i.folder_id = ""; });
        Object.keys(VFILE).forEach(function (k) { if (VFILE[k] === fid) delete VFILE[k]; });
        recount();
        return json({ ok: true });
      }
      if (fold) fold.name = JSON.parse((init && init.body) || "{}").name || fold.name;
      return json({ ok: true, folder: fold || null });
    }
    if (path === "/api/saved/folders" && method === "POST") {
      var named = JSON.parse((init && init.body) || "{}");
      var folder = { id: "fld_" + Math.random().toString(36).slice(2, 8),
                     name: named.name, created: Date.now() / 1000, items: 0 };
      (named.kind === "vibe" ? VFOLD : FIXTURES["/api/saved"].folders).push(folder);
      return json({ ok: true, folder: folder });
    }
    if (path.indexOf("/api/saved/") === 0) {
      var parts = path.split("/");
      var savedId = parts[3];
      var verb = parts[4] || "";
      var shelf2 = FIXTURES["/api/saved"];
      var found = shelf2.items.filter(function (i) { return i.id === savedId; })[0];
      if (verb === "move" && found) {
        found.folder_id = JSON.parse((init && init.body) || "{}").folder_id || "";
        recount();
      }
      if (verb === "played" || verb === "move") {
        return json({ ok: true, item: found || null });
      }
      if (method === "DELETE") {
        var where = shelf2.items.indexOf(found);
        if (where >= 0) shelf2.items.splice(where, 1);
        return json({ ok: true });
      }
    }
    // A share link and its per-destination wording. The URL is deliberately a
    // preview one and `public` is false, so the sheet shows the same "this
    // link is not public yet" line the real server shows without one set.
    if (path === "/api/share" && method === "POST") {
      var ep = JSON.parse((init && init.body) || "{}");
      var link = "/s/preview";
      var made = {};
      SHARE_TEMPLATES.forEach(function (t) {
        made[t.key] = {
          target: t.key, label: t.label, kind: t.kind,
          needs_image: t.needs_image, url: link, subject: "",
          text: t.text.replace("{title}", ep.title || "A FAM episode")
                      .replace("{question}", ep.query || "")
                      .replace("{minutes}", ep.minutes || 3)
                      .replace("{url}", link)
        };
      });
      return json({ share: { id: "preview" }, url: link, public: false,
                    card: "/api/share/card?share=preview", targets: made });
    }
    if (path === "/api/godeeper/dismiss") {
      GD_DISMISSED[String(JSON.parse((init && init.body) || "{}").query || "").toLowerCase()] = true;
      return json({ ok: true });
    }
    if (path === "/api/godeeper") {
      var gd = FIXTURES["/api/godeeper"] || {};
      var gdShown = function (q) { return !GD_DISMISSED[String(q || "").toLowerCase()]; };
      return json({
        resume: (gd.resume || []).filter(function (r) { return gdShown(r.query); }),
        threads: (gd.threads || []).filter(function (t) { return gdShown(t.thread); }),
        similar: (gd.similar || []).filter(function (t) { return gdShown(t.query); })
      });
    }
    if (path === "/api/explore/ranked") {
      var rankedFixture = JSON.parse(JSON.stringify(
        FIXTURES["/api/explore/ranked:" + (qs.get("list") || "most_played")]
        || { episodes: [], more: [], empty: "no_listens" }));
      rankedFixture.episodes.concat(rankedFixture.more).forEach(function (e) {
        if (!e.thumb) e.thumb = previewPicture(e.query + " " + (e.title || ""));
      });
      return json(rankedFixture);
    }
    if (path === "/api/categories/episodes") {
      var catPageFixture = JSON.parse(JSON.stringify(
        FIXTURES["/api/categories/episodes:" + (qs.get("id") || "")]
        || { episodes: [], subcategories: [] }));
      // A preview has no approved photos: the stand-in the player draws.
      catPageFixture.episodes.forEach(function (e) {
        if (!e.thumb) e.thumb = previewPicture(e.query + " " + (e.title || ""));
      });
      return json(catPageFixture);
    }
    if (path === "/api/follow" && method === "POST") {
      var fwBody = JSON.parse((init && init.body) || "{}");
      var fwPrefs = FIXTURES["/api/preferences"];
      fwPrefs.topics = (fwPrefs.topics || []).concat([String(fwBody.topic || "")]);
      return json({ topics: fwPrefs.topics, following: true });
    }
__FOLLOW_JS__
    if (FIXTURES[path]) return json(FIXTURES[path]);
    return json({ error: "Not available in the preview build." }, 404);
  };

  function buildMix(id, name, entries, isPublic, cover) {
    var bank = {};
    FIXTURES["/api/topics"].topics.forEach(function (t) { bank[t.id] = t; });
    var catalogue = FIXTURES["/api/preferences"].catalogue;
    var seen = {};
    var items = entries.map(function (e) {
      if (typeof e === "string" && e.indexOf("f:") === 0) return mixFollowItem(e, catalogue);
      if (typeof e === "string") {
        var t = bank[e];
        return t ? { id: t.id, title: t.title, query: t.query, custom: false,
                     subtitle: t.subtitle, icon: t.icon } : null;
      }
      if (e && e.custom !== undefined) return e;           // already an item
      if (e && e.query) return mixTypedItem(e.query, e.title);
      return null;
    }).filter(function (i) {
      if (!i || seen[i.id.toLowerCase()]) return false;
      return (seen[i.id.toLowerCase()] = true);
    });
    return { id: id, name: name, items: items, cover: cover || "",
             topics: items.filter(function (i) { return !i.custom; }),
             topic_ids: items.filter(function (i) { return !i.custom; })
                             .map(function (i) { return i.id; }),
             custom_count: items.filter(function (i) { return i.custom; }).length,
             public: !!isPublic, created_at: 0, updated_at: 0 };
  }

  // Part-heard episodes are the server's now (§127) - see the
  // `/api/godeeper` fixture, which carries two of them.

  // Say what this is, once, without covering anything up.
  window.addEventListener("load", function () {
    var bar = document.createElement("div");
    bar.textContent = "Preview build \\u00b7 interface only \\u00b7 no scripts, no audio";
    // Top, not bottom: at the bottom it sat over the tab bar, which is the
    // one piece of chrome a preview must never obscure.
    bar.style.cssText = "position:fixed;left:0;right:0;top:0;z-index:9999;" +
      "padding:4px 8px;text-align:center;font:600 9px/1.3 monospace;" +
      "letter-spacing:.06em;color:#0d0b12;background:#d4a853;";
    document.body.appendChild(bar);
    setTimeout(function () { bar.style.transition = "opacity .6s"; bar.style.opacity = "0"; }, 6000);
    setTimeout(function () { bar.remove(); }, 7000);
  });
})();
</script>
"""


def build() -> pathlib.Path:
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    audio_js = (STATIC / "fam-audio.js").read_text(encoding="utf-8")

    # Inline the player: one file, so it can be opened from anywhere.
    html, n = re.subn(r'<script src="[^"]*fam-audio\.js"[^>]*></script>',
                      # A function, so the script goes in verbatim: a string
                      # replacement reads its "\\n" as a newline (§685).
                      lambda _m: "<script>\n" + audio_js + "\n</script>", html)
    if n != 1:
        raise SystemExit("could not inline fam-audio.js - has the script tag changed?")

    sys.path.insert(0, str(ROOT))
    import sharing

    fixtures = load_fixtures()
    # A followed league wears its mark in its profile pill (§830), when this
    # machine has the marks to embed.
    marks = {l["league"]: l["url"] for l in preview_logos() if l.get("mark")}
    if marks.get("nfl"):
        mine = fixtures["/api/profile"]
        pill = {"id": "NFL", "label": "NFL", "kind": "topic", "logo": marks["nfl"]}
        mine["interests_shown"] = [pill] + mine["interests_shown"][:3]
        mine["interests_ranked"] = [pill] + mine["interests_ranked"]
    # Where each caption sentence starts, the way the server measures it
    # (§127) - here at an even fifteen characters a second, which is close
    # enough to a voice for the one-sentence panel to be judged on a phone.
    transcript = fixtures["/api/transcript"]
    at, starts = 0.0, []
    for line in transcript["sentences"]:
        starts.append(round(at, 2))
        at += len(line) / 15.0 + 0.35
    transcript["starts"] = starts
    shim = (SHIM.replace("__WRITING_SIM__", WRITING_SIM_JS)
               .replace("__FOLLOW_JS__", follow_js())
               .replace("__FIXTURES__", json.dumps(fixtures))
               .replace("__MIX_ITEMS__", mix_items_js())
               .replace("__PREVIEW_PICTURE__", preview_picture_js())
               .replace("__SHARE_TEMPLATES__", json.dumps([
                   {"key": t.key, "label": t.label, "kind": t.kind,
                    "needs_image": t.needs_image, "text": t.template,
                    "mix_text": sharing.MIX_TEMPLATES[t.key][0]}
                   for t in sharing.TARGETS])))
    # The shim has to be installed before the first line of app code runs, so
    # it goes immediately before the first inline <script> in the document.
    at = html.index("<script>")
    html = html[:at] + shim + html[at:]

    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(html, encoding="utf-8")
    return OUT


def build_artifact(html: str) -> pathlib.Path:
    """Strip the outer document tags so the Artifact wrapper can supply them.

    Everything else is kept verbatim, including the Google Fonts link - the
    one external host the Artifact CSP admits, and the one this app uses.
    """
    head = re.search(r"<head[^>]*>(.*?)</head>", html, re.S)
    body = re.search(r"<body[^>]*>(.*?)</body>", html, re.S)
    if not head or not body:
        raise SystemExit("could not split the document - has the shell changed?")
    head_inner = head.group(1)
    # The host already sets charset and viewport; ours would be duplicates.
    head_inner = re.sub(r"<meta[^>]*charset[^>]*>", "", head_inner)
    head_inner = re.sub(r"<meta[^>]*viewport[^>]*>", "", head_inner)
    OUT_ARTIFACT.write_text(head_inner.strip() + "\n" + body.group(1).strip(),
                            encoding="utf-8")
    return OUT_ARTIFACT


if __name__ == "__main__":
    path = build()
    art = build_artifact(path.read_text(encoding="utf-8"))
    for f in (path, art):
        print(f"{f}  ({f.stat().st_size / 1024:.0f} KB)")
