# Team logos on episode pictures - the plan

Status, **as of 2026-12-13 (PROBLEMS.md §1-§888): steps 1-5 built** - the
data layer (PROBLEMS.md §819: `episode_logos.py`, `/admin/episode-logos`, the
key wiring), the decision (§820: `episode_logos.for_episode`), the API (§821:
`logos` on every picture-bearing response, `/api/logo/`) and the player, the
share cards and the topic picker (§822), and tiles (§823: a badge on each
tile's own picture). Since then: the score cards' logos on the iPhone and
league marks (§830, §842), nothing left out (§845), Approve all per league
(§846), and the league picker in the leagues' own logos (§870). The rule is
`rule:logos` (`docs/claude/constraints.md`). Push and lock-screen artwork
(step 6) are not built. PROBLEMS.md §818 is the plan's log entry.

## What the owner decided (2026-12-08)

- Professional and NCAA team logos go on the pictures of episodes about those
  teams. The owner's research: this is lawful editorial (nominative) use in a
  news app.
- Source: **TheSportsDB**, premium key, as `SPORTSDB_API_KEY` on the `fam`
  service in Render.
- **A logo is an exception to "no picture twice on one screen" (§742)**: two
  Eagles episodes on one rail both wear the Eagles logo. "The logos
  immediately provide context to the user on what the episode is about."
- Logos appear on tiles, **the player and share cards**.

## The principle: a logo is a layer, never a painting

The painted picture stays exactly as it is - one per branch of the tree,
painted with every name removed, and the checker still **rejects** any logo
the image model draws (THUMBNAILS.md). An image model asked for a logo draws
a near-miss, and a distorted mark is worse, legally and visually, than none.

The real file is drawn **over** the painting as a badge. The painting carries
the mood and keeps a screen varied (§742 still holds for paintings); the logo
says whose story it is. So:

| Layer | Source | Varies across a screen | Rule |
|---|---|---|---|
| Painting | Gemini, approved per node | yes (§742 `spread`) | no logos, ever |
| Logo badge | TheSportsDB file, stored by FAM | no - same team, same logo | real mark, unaltered |

## 1. Getting the files: once, in the background, onto our storage

- **One job reads TheSportsDB's team lists per league** and stores each team's
  badge. Confirmed against the live v2 API on 2026-12-08:
  - `GET https://www.thesportsdb.com/api/v2/json/list/teams/<idLeague>` lists
    a league's teams (`{"list": [...]}`, each with `idTeam`, `strTeam`,
    `strTeamShort`, `strBadge`, `strLogo`, `strColour1-3`);
    `.../lookup/team/<idTeam>` gives one (`{"lookup": [...]}`). The key goes
    in the `X-API-KEY` header.
  - League ids: NFL `4391` (32 teams), NBA `4387` (30), MLB `4424` (30), NHL
    `4380` (32) - **every pro team has a `strBadge`**.
  - **`strBadge` is the crest - use it.** `strLogo` is a wide wordmark,
    `strEquipment` a helmet or jersey; neither is the badge.
  - Images live on `r2.thesportsdb.com` as transparent PNGs, 512x512, with
    size suffixes on the same URL: `/tiny` 100, `/small` and `/preview` 200,
    `/medium` 350.

  It runs in the background on a schedule
  (weekly, `episode_logos.REFRESH_DAYS` = 7, checked every six hours; plus
  an admin "refresh now") - **never on a tap, a page load or a
  share** (`sweep-on-demand`, `tile-title-angle`: nothing on the page-load
  path awaits).
- **We download the file and serve it ourselves**, never hotlink
  TheSportsDB's image URL: a share card opened a thousand times must not hit
  their server, a changed URL must not blank our cards, and a takedown needs
  a list of exactly what we publish. Stored like the paintings
  (`image_store` / R2): their `/small` (200 px) for badges and the 512 px
  original for share cards.
- **The key**: `config.py` reads `SPORTSDB_API_KEY`; `spend_guard.py` lists
  it so staging never holds it (`zero-spend-staging`); `render.yaml` lists it
  under `fam` with `sync: false`; `.env.example` has it commented
  (`settings-copied`). v2 sends it as the `X-API-KEY` header; never logged
  (`log_redaction.py`), never in a feedback report.
- Ceilings: premium is about 100 requests a minute (TheSportsDB's stated
  limit, as of 2026-12-08); the refresh pauses
  `EPISODE_LOGOS_PAUSE_SECONDS` (0.7 s) between requests, about 86 a
  minute. A full refresh of every league is a few hundred requests - spread
  it, record it in `provider_usage`, and a refused endpoint is not re-asked
  that day.
- **No key, no logos**: every surface draws exactly what it draws today. A
  test pins that.

## 2. Matching their teams to ours - code, a table, a person

TheSportsDB's team is not our team until it is matched. A wrong logo is
worse than none (`live-facts`: resolution from the provider's catalogue,
never a model).

- A table `episode_logos` keyed by **our** team key
  (`followable_teams.key_of` + league, the same keys the follow stars and
  `balldontlie` games use): `sportsdb_id`, `file`, `crc`, `fetched_at`,
  `status` (`live` / `held` / `blocked`), `approved_by`.
- Matching is by league first, then name through
  `followable_teams.same_team` (which already handles clubs' several names
  and schools' mascots). Anything that matches two of ours, or none, is
  **held** for /admin, not guessed.
- **Every logo is approved by a person once** on an /admin page beside
  `/admin/thumbnails`: TheSportsDB's artwork is contributed by its users, so
  an old crest, an alternate mark or a wrong school can arrive. Pro leagues
  are ~124 files - one sitting. A new file for an approved team (a rebrand)
  goes back to `held` and the old one stays until approved.
- **Blocked** is a per-team switch on the same page: one takedown request is
  one click, no redeploy.

Rollout order, each measured before the next: NFL, NBA, MLB, NHL ->
WNBA, MLS, Premier League -> NCAA football and men's/women's basketball,
Power 4 and the week's Top 25 first. Schools enforce their marks more
actively than most pro teams.

**NCAA coverage, measured live 2026-12-08:**

| League | id | Teams | With a badge |
|---|---|---:|---:|
| NCAA Division 1 Football | `4479` | 322 | 310 (the 12 without are small programmes) |
| NCAA Division I Basketball Mens | `4607` | 390 | 390 |
| NCAA Division I Basketball Women | `5789` | 360 | 360 |
| WNBA | `4516` | 15 | 15 |

All 68 Power 4 schools (`power_conferences.CONFERENCES`) have a badge in
football and men's basketball, and 67 in women's (TCU women is not listed).
A contact sheet of 24 big programmes across the three sports showed current,
clean marks, with three things the matcher and the review page must handle:

- **Names differ by sport** for one school: "Miami (FL)" in football and
  women's, plain "Miami" in men's; "UConn" / "Connecticut" / "UConn Women";
  "UCF Knights". Match per league, hold what is unsure - never carry a match
  across sports by name.
- **Each sport is its own upload**, never the same file: usually the same mark
  (Alabama, Ohio State), sometimes a real sport variant (Duke basketball's D),
  sometimes an **outdated mark** (Utah football's is the retired
  drum-and-feather). One school can therefore wear different logos by sport
  unless review picks one; the review page shows a school's sports side by
  side.
- **Stale rows exist**: men's basketball lists both "Houston Baptist" and its
  2022 name "Houston Christian". Only teams we can match to our own catalogue
  are ever fetched, so stale rows are ignored, not cleaned.

## 3. Which episodes wear a logo - decided in code

**Built (§820)** as `episode_logos.subjects` (the rules) and
`episode_logos.for_episode` (the rules plus which logos are approved). As built,
beyond what is below: names are read longest first and never overlap ("Miami
Heat" is never also Miami the school); an everyday nickname ("Eagles",
"Heat") names a team only when written with a capital *and* the category is
its league, and anywhere else in sports it makes the episode too uncertain to
draw at all; the category keeps only teams of its league or sport; a school
with no sport in its category or words wears the first sport with an approved
logo (football, then men's, then women's basketball); a pair is drawn only
when both sides have an approved logo in one sport.

At most two, never guessed, from what the episode is **about**:

1. **A game** (a sweep card, a `game-<league>-<id>` tap, a recap/preview whose
   live plan names both sides): both teams, from the provider's team ids.
2. **One team**: the episode's category is a team node, or
   `thumbnails._named_subject` finds a team at `SUBJECT_DEPTH` - the same
   reading that already gives a Seahawks odds episode the Seahawks' painting
   (§282). For a watcher tile, `watch._subject_node`.
3. **Otherwise none**: a league-wide story, "five teams chasing a wildcard",
   a team named in passing, a player story with no team in its subject.

Names that are also everyday words (Heat, Magic, Thunder) are already
handled by `followable_teams.EVERYDAY` / `LEFT_TO_GROW`; ambiguous schools
(Miami FL / Miami OH) need their league. One function decides it,
`episode_logos.for_episode(text, category, game=None) -> list`, used by every
surface, so the tile, the player and the share card can never disagree (the
same reason `pick_for_player` is shared today).

## 4. The API before the screen

**Built (§821).** Where `logos` is: every rail tile (`topics.Topic.as_dict`,
from the tile's words and category), every screen of tiles
(`thumbnails.spread` calls `episode_logos.attach`, which gives a game card its
two sides and a row without logos its own - the rails page, View more (gone
since §803), Explore New, the A-Z catalogue), a written tile's redraw, the player's
`/api/episode/card`, and the rows built with `_picture_url` (a profile's
vibes and playlists' episodes, posts). Always a list, `[]` when none. The
endpoint is `/api/logo/<league>/<key-with-dashes>.png?v=<crc>`, approved
logos only (a takedown is a 404 at once), `&size=small` for a 200 px badge.
No contract was added: contracts are cut when a client ships, and an added
field keeps every installed client's contract passing.

One new field, added beside the picture everywhere a picture is returned -
rail tiles, View more, Explore, catalogue rows, `/api/episode/card`, vibes,
the share page's JSON:

```json
"logos": [{"team": "Philadelphia Eagles", "league": "nfl",
           "url": "/api/logo/nfl/philadelphia-eagles.png?v=3f2a91c0"}]
```

- Additive, so every installed client keeps working (`old-clients`); a
  contract for the new release pins it.
- Served at `/api/logo/<league>/<team>.png?v=<crc>`, cacheable for a year
  (the crc changes the URL). `/api/logo/` (and the score cards'
  `/api/team-logo/`) are in `app.PICTURE_PREFIXES`, so vibes, feedback
  reports, share pages and the iPhone accept them like `/api/thumb/`.
- `logos` is empty for a blocked team, with `EPISODE_LOGOS=0`, or with no key.

## 5. Drawing it

**Tiles and the player (client-drawn)** - `static/index.html` and the iOS app:

- A badge in the picture's bottom-left on a soft light disc (logos are built
  for light backgrounds; the app is dark and the paintings are busy). Two
  for a game, overlapping slightly, away team first.
- **Never recoloured, cropped, outlined or tinted**: the mark is shown as
  published. Scale only.
- Placed clear of what already sits on the picture: the facet word, the
  player's captions (on the picture, §player-layout), and the mini player's
  side crop (§193). Check with `tools/shots.py` at large phone text
  (`large-text`).
- An image that fails to load draws nothing - the painting alone, as today
  (`no-dead-controls`).

**Share cards and anything that must be one image (server-composited)** -
`link_preview.draw` / `wide` / `post`, and later push images and the iOS
lock-screen artwork, which take a single picture:

- Composited in Pillow from our stored file, at the share-card size, in the
  same corner. The card's FAM wordmark and play button stay where they are;
  the logo never sits next to FAM's mark as if one brand.
- The share page's preview cache keys on the logo's crc too, so a
  re-approved logo redraws the card.

## 6. Guardrails that keep it news use

- **Editorial only**: logos appear on episode pictures and nowhere else - not
  in FAM's branding, the website's marketing, ads, App Store screenshots or
  the waitlist landing page's art. A test asserts `/api/logo/` is not
  referenced by `pages/` or the website's static marketing.
- *(Superseded by §842.)* **No league or NCAA marks** (the NFL shield, the
  NCAA disc) in the first version: their owners enforce hardest and they add
  little. Since §842 a league's own mark is a row of the same review and is
  drawn - on the picker's circle and a profile's interest pill only - once
  the owner approves it (see "League marks" below).
- **Kill switch**: `EPISODE_LOGOS` (default `1` once built, `0` turns every
  surface back to today's pictures), in `/api/health` alongside the other
  settings (`server-says-build`).
- **App Store**: guideline 5.2 lets review ask for authority to use
  third-party marks. Keep the written reasoning and TheSportsDB's terms
  with `APP_STORE.md` before the build that shows logos is submitted.
- The paintings' checker keeps rejecting logos - a real logo on top of a
  painted fake one is the failure this layering exists to prevent.

## 7. Build order

1. **Data** (no screen changes): `episode_logos.py`, the store, the fetch job,
   the matcher, the /admin approval and block page, the key wiring. Tests
   with recorded TheSportsDB responses - no key, no network
   (`tests-no-key`).
2. **Decision**: `episode_logos.for_episode` and its tests - games, single
   teams, everyday-word teams, ambiguous schools, league-wide stories with
   none.
3. **API**: the `logos` field on every picture-bearing response,
   `/api/logo/`, `PICTURE_PREFIXES`, a release contract.
4. **Player, share cards and the picker** (asked for; built, §822): the
   badge in the player and mini player; Pillow compositing in
   `link_preview`; the topic picker's teams wear their logos, a league's
   teams a grid of logos with each name under it (the owner, 12.9: "If
   people are selecting sports teams, it should show the logo, and the name
   of the team below the logo").
5. **Tiles** (built, §823): rails, View more (since removed, §803), the welcome samples, Explore,
   the catalogue - switched on together. A badge on the tile's own picture,
   bottom left over its subject chip; never the picture, never a tile of its
   own (the owner, 12.9: "The logos shouldn't populate the rails or replace
   the episode thumbnails").
6. **Later**: push images, iOS lock-screen artwork.

Each step ends with `./dev.sh check` and the preview republished
(`ship-loop`). The `logos` rule is in `docs/claude/constraints.md`, cited
beside `player-layout` in CLAUDE.md.

## Open questions

- Do soccer clubs (Premier League, MLS) come in the first wave or after NCAA?
- **Answered by default in step 2, the owner may change either:** a player
  story wears its team's logo only when its category is that team (the words
  naming only the player draw none); a game is drawn away team first in US
  leagues and home team first in soccer, each league's own convention, and in
  the order named when it comes from an episode's words.

## League marks (§842)

A league's own mark (NFL, Premier League, Formula One - `team_logos.LEAGUE_MARKS`)
is a row of this same review, under the group `leagues` (`episode_logos.MARKS`),
keyed by our league key. The refresh reads each by TheSportsDB's league id
(`/lookup/league/<id>`), with the teams every week and at once whenever a league
has no row; a badge waits as pending, a league with none is listed missing and
can be assigned by hand with TheSportsDB's league id. The picker's circle and a
profile's interest pill wear a mark only once it is approved, from
`/api/logo/leagues/<key>.png`.

## Nothing left out (§845)

The owner, 12.10, looking at 411 live and 2,772 missing: "Make sure nothing
is left out." Two causes, both fixed in `episode_logos`:

- **A college side is its school.** The provider's catalogue names a side
  with its mascot ("Abilene Christian Wildcats"), TheSportsDB the school
  alone, and only exact names matched - so every catalogue school was
  missing, some 850 Division I badges TheSportsDB has. `match` now tries a
  college side's name less a one- or two-word mascot, exactly, in the same
  league; never a row another of our teams is named outright (Miami (FL) is
  never Miami (OH)'s), and two sides reaching one school are ambiguous
  unless one dropped fewer words ("Southern Jaguars" is Southern).
- **A club its league no longer lists is searched by name.** TheSportsDB's
  lists are this season's (as of 2026-12-10): West Ham, Burnley and Wolves are in the
  Championship, Girona, Mallorca and Oviedo in La Liga 2, Heidenheim, St Pauli
  and Wolfsburg in 2. Bundesliga. A missing pro team or club is looked up
  with `/search/team/<name>` and taken only when it is the same sport, a
  current first team (never `_Defunct`, an under-21 or a women's side) and
  one of its names (`pick_searched`). "Alavés" is "Deportivo Alavés" in
  TheSportsDB's list (`ALSO_CALLED`). A miss is not searched again for 30 days
  (`SEARCH_AGAIN_DAYS`), and a run searches at most `SEARCHES_PER_RUN` (400).

What stays missing is not on TheSportsDB: the provider's catalogue also
holds opponents outside Division I, which TheSportsDB does not list. A
team that is there under another name ("McNeese State" for "McNeese
Cowboys") is assigned by hand with its id. The Connecticut Sun's row is
under `_Defunct` (the WNBA's list has the Houston Comets): left missing
until the owner decides it is the same team.

**Is TheSportsDB still needed once every logo is stored?** The files are
FAM's - a cancelled key leaves every approved logo drawing. The key keeps
the weekly refresh (a rebrand, a promoted club, an expansion team), the
score cards' first lookup of a new side (`team_logos`), and Assign.

**Approve all (§846).** With one league picked, Team logos offers "Approve
all N waiting in <LEAGUE>": every pending badge and rebrand in that league,
after a confirm. Nothing else moves, and there is no button for every league
at once.
