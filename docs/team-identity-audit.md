# Team identity: Phase 0 audit

2026-12-31. For Brady and TJ, answering Phase 0 of the "Team identity fix"
plan. Read-only: nothing in the app had changed when this was written.

> **Update, 2026-12-31:** approved, and Phase 0.5 is built (PROBLEMS.md §1024).
> Schools wearing a pro team's picture: 85 of 265 in football and 119 of 365 in
> basketball before, none after. Phases 1 to 4, the registry, the resolver,
> every stage that reads it and the gate, are built too (§1025, §1028, §1029, §1030). Phases 5
> and 6 are not. The
> build also found a fourth copy of the fault, not listed below: the category
> vocabulary read "Tigers" as Detroit in any sports question. The text below is
> the audit as it was written.

## The answer

The Cal episode wore the Chicago Bears because **FAM's category tree treats
the word "bears" as another name for the Chicago Bears.** "Golden Bears"
contains "bears", so the picture step picked the Chicago Bears' picture.

- The reviewed category tree loaded on 12-09 (§827) came with
  `docs/fam-categories-handoff/data/aliases.csv`. Line 67 is
  `bears -> Chicago Bears`; `tigers -> Detroit Tigers` is line 875.
- §895 (12-14) made it a rule that a nickname several teams share is never a
  name for one of them, and cleaned FAM's own list. It did not reach the
  owner's list. **67 such nicknames are still loaded**; 66 name a pro team.
- Production has a picture at `chicago bears`: painted players in real Bears
  uniforms, a recognisable number 18. That is the incident's image as
  described.

It is not a cache and not an image model. FAM paints one picture per category,
ahead of time, and chooses one **each time an episode is drawn**. No picture
is stored with an episode, so fixing the choice also fixes old episodes.

## Reproduced

The owner's tree was rebuilt here from the repo's own migration (732
categories, the number production reports) with every category given a picture.
Words: "California Golden Bears quarterback transfer portal" plus the title.

| The episode is filed under | Picture chosen |
|---|---|
| `college football` | college football (right) |
| `college sports` | **Chicago Bears** |
| `sports business` | **Chicago Bears** |
| nothing yet | **Chicago Bears** |

So it goes wrong when the filing is broad, missing or about business, which a
transfer portal story easily is.

**Not known:** how that episode was filed. Its record is in production's
database, which this session cannot read. "Cal QB Plans Transfer Portal Entry"
alone does not trigger it, so the question behind the episode must have said
"Bears". If it was reported with Instant feedback, the report in `/admin`
keeps the question and the picture.

## How big it is

Every Division I school, as "<School> <Nickname> quarterback (or guard)
enters the transfer portal":

| | Football (265) | Basketball (365) |
|---|---|---|
| Wears a pro team, filed under nothing | 85 | 119 |
| Wears a pro team, filed under `college sports` | 84 | 118 |
| Wears a pro team, filed exactly right | 0 | 0 |
| **Tagged** with a pro team even when filed exactly right | 85 | 119 |

These are made-up headlines, not real episodes: they show who is exposed, not
how often it happens. For the real baseline, run this on production (free,
read-only):

```bash
python tools/team_identity_report.py
```

## Where a team is only a word

| Step | What it is given | Finding |
|---|---|---|
| Filing (Nando) | Question and brief | `category_collisions.py` lists 20 names with two meanings. **None has a college meaning**, and "quarterback" counts as NFL. "California Golden Bears quarterback" gives the model the hint `nfl`; "Louisville Cardinals quarterback", `arizona cardinals`. It is a hint, not a decision, but a wrong one. |
| Research | Query text | No team identity. Nothing drops an article about another team with the same name. |
| **Scores and facts** | Question text | **A wrong team's facts can get in.** If a story says "NFL" (a draft prospect, say), "Golden Bears" matches the Chicago Bears on the NFL scoreboard, and "Louisville Cardinals" matches Arizona (`balldontlie_scores.teams_named`). Shown on that function; not seen in a real script. |
| Script | Brief and articles | No rule that the first mention names the school or city. |
| Title | Same | No check that it identifies the team. |
| Picture | Question, title, category | The incident. |
| Team logo | Question, title, category | Mostly safe: it knows leagues and draws nothing when unsure. Wrong only if the episode is filed under the wrong league. |
| Made for you | Tags | A Cal story is tagged `chicago bears` and `nfl`, so it can reach Bears followers. §895's level check covers games only, not news. |

## What already exists

Phase 1 is mostly a merge. `episode_logos.our_teams()` already keys every team
FAM can follow by league and full name, with other names; it lacks the
provider's id, colours and a spoken name. Beside it, team names also live in
`category_seed`, `power_conferences`, `college_conferences`,
`followable_teams`, `live_route.ROSTER`, `category_collisions` and the
owner's tree. Only two schools, Cal and UCLA, are categories of their own.

## Where the plan does not fit

| Plan | What FAM does | Proposal |
|---|---|---|
| Phase 3: a picture brief per episode, `must_not_show`, cache keyed on `team_id` | One picture per category, no per-episode image, no such cache | Choose the picture by `team_id`; otherwise the sport's |
| Phase 4: a gate before publishing, regenerate or hold | A search streams while it is being written, so there is no "before" | Gate episodes written ahead. For searches, settle the team before writing and check picture and title in code |
| Gate check 6: a vision model per episode | The same few pictures are reused, so it would re-check them forever | Check each team picture once, when it is added |
| Resolver step 5: a separate model call | The brief call already picks from a closed list and can say "ambiguous" (§375, §426) | Use that call; no added cost |
| Retrieval through Exa | Exa is gone; it is Perplexity, then Parallel, then GDELT | Same rule, applied there |
| Phase 5: ask when a search is ambiguous; team search with leagues | Both exist (§426, §746) | Keep them; the `team_id` is read from the follow's words, not stored beside them (built, §1032) |
| Phase 6: regenerate pictures | Pictures are chosen when drawn | Move the category and the picture follows, on cards already shared too; scripts about the wrong team are retired (`tools/team_backfill.py`, built, §1033) |

One conflict is with the owner's own rules. `OPERATING-RULES.md` says team
"nicknames and short forms are aliases", and `rule:taste-tree` exempts the
owner's entries from §895. The plan's P1 says the opposite.

## Proposed Phase 0.5

1. **A shared nickname no longer stands for one team**, wherever the name was
   loaded from. Measured here: Chicago is gone from every row above, and
   exposed basketball schools fall from 119 to 15. The "nothing yet" row then
   picks California scenery, because the school's name is also the state's;
   item 2 is for that too.
2. **A school's full name is read before any nickname inside it**, so "Golden
   Bears" is never "Bears" nor California the state. This is meant to clear the last 15 without giving
   up "Lakers" because Mercyhurst uses it too. Not yet built or measured.
3. **College meanings in `category_collisions.py`**, and "quarterback" stops
   meaning NFL.
4. **The scoreboard follows the same two rules**, closing the facts leak.

The cost: a headline that says only "Bears", with nothing else to go on, gets
a general sports picture. That is the plan's P5.

## Decisions

Needed for Phase 0.5:

1. **May shared nicknames stop being aliases in your reviewed tree?** Full
   names are untouched. Recommended: yes.

From the plan's section 13, for later phases:

2. **Sports feed:** settled. BALLDONTLIE's all-access plan covers every league.
3. **Picture style:** the live team pictures checked (Bears, Cardinals, Eagles,
   Tigers, Panthers) show real uniforms and marks, and the NFL, college
   football and college sports ones real logos. FAM's own rule keeps logos out
   of paintings. Worth settling before Phase 3.
4. **Confidence, hold or publish, user reporting:** no finding changes the
   plan's suggestions.
