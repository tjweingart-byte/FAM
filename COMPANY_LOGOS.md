# Company, MLS and motorsport logos - the plan

Status: **steps 1-4 built (PROBLEMS.md §927), 2026-12-16.** The owner:
"Go with those choices" - MLS and motorsport through TheSportsDB; company
logos in the picker only; people keep their genre glyph (option a);
companies from Commons through Wikidata. Step 5 is not scheduled. What is
left is a person's: check `data/company_qids.csv`, fill its `check` rows,
then run Companies on `/admin/episode-logos` in production and approve.

The plan as it was written follows.

> Plan, 2026-12-16, after the category icon audit (PROBLEMS.md §926):
> "Plan a logo pipeline." The audit found 356 selectable entries with no
> logo: 211 companies, 33 people, and the 66 MLS and motorsport teams with
> no source at all. The other 46 (43 teams and 3 league entries) are in
> leagues TheSportsDB already serves, with no file matched or approved yet:
> that is `/admin/episode-logos` work, not this plan's. In the picker's tray
> Apple, Google, Microsoft and Nvidia are four identical Big Tech chips.

This plan extends what `TEAM_LOGOS.md` built for teams, and changes none of
its rules. A logo is a real file, fetched in the background, stored by FAM,
matched in code and approved once by a person. It is a layer over a
painting and is never painted (rule `logos`).

## What the owner decides first

1. **Companies: yes or no, on which surfaces.** The teams decision (lawful
   editorial, nominative use in a news app) was the owner's. Companies are
   the same kind of use, but the owner says so. This plan's step 3 puts
   company logos **only in the topic picker** (the door's rows, the tray,
   Settings' topics). Step 5, on episode pictures, waits for its own yes.
2. **People: recommended no.** People have no logo, only photographs.
   Photographs carry per-file licences (CC BY-SA asks for attribution
   wherever the photo is shown), likeness questions, and a stranger's face
   in a tray of icons. Options:
   - **(a) Recommended.** Keep the genre glyph: a mic for a singer, a
     smile for a comedian. They sit in a labelled list.
   - **(b)** Wikimedia Commons portraits (Wikidata P18), credited in place,
     approved one by one.
   - **(c)** Initials on a disc. This is drawing, not the icon library, so
     the audit's rule asks for your yes.
3. **Source for companies: Wikimedia Commons, through Wikidata**
   (recommended, free, already a FAM provider in `wikimedia.py`). The
   alternatives are paid logo APIs (Brandfetch, logo.dev): one more vendor,
   one more key, a terms review. Commons holds the logos it can license
   (text marks and simple shapes are public domain). Logos that are only on
   English Wikipedia under fair use are not on Commons; they come back
   `missing` and keep their glyph. **Never hotlinked, never taken from
   en.wikipedia's non-free files.**

## 1. MLS and motorsport: the existing pipeline, more leagues (smallest step)

- Add four leagues to `episode_logos.LEAGUES`: MLS, Formula 1, NASCAR Cup and
  IndyCar. TheSportsDB has all four, but **the ids and whether its
  motorsport "teams" are constructors or entries must be read from the live
  API first**. This container cannot reach it with the key; run
  `/admin/episode-logos/run` in production. That is how §819 checked
  the first twelve.
- The production tree holds 30 MLS sides, 11 F1, 14 NASCAR and 11 IndyCar
  teams (`followable_teams`, under `Mls`, `Formula 1`, `NASCAR`, `IndyCar`).
  `match`, `assign`, approval, rebrands and takedowns are unchanged.
- Motorsport names are the risk: "Haas" (F1) and "Haas Factory Team"
  (NASCAR), "Arrow McLaren" (IndyCar) and "McLaren" (F1). `match` is per
  league already, so they cannot cross. A row two teams claim is
  `ambiguous` and waits for a person.
- Cost: four requests a week, plus downloads only for changed badges.

## 2. Companies: one more group in the same store

**Which company is which, decided once, by a person.** Company names are
everyday words ("Apple", "Meta", "Visa", "Shell", "Target"). The wikimedia
rule that an exact label is accepted only when it is unambiguous would leave
half of them unresolved. So:

- `tools/company_qids.py` drafts `data/company_qids.csv`: one row per
  company in both fixed trees (211 today), with its label, heading, the
  Wikidata candidates its exact-label search returned, and the one it
  proposes (an instance of business/enterprise, with the description
  matching the heading's industry). It runs on a machine that reaches
  Wikidata, not here.
- **A person checks the CSV once** and it is committed. Production reads the
  committed id. It never searches at serve time. A company added to the tree
  later appears on `/admin/episode-logos` as `missing` until its row is
  added, as an unmatched team does now.

**The file.**

- Wikidata P154 (logo image) gives a Commons file name.
- Commons serves a rendered PNG at a set width
  (`Special:FilePath/<file>?width=512`), so an SVG never needs rasterising
  here.
- The bytes go to `image_store` as kind `logo`, under a new group
  `companies`, beside `leagues`.
- The existing checks apply: `check_image` (at least 100 px a side) and
  `ground_for` (a white mark keeps the dark circle).
- The licence template on the Commons page (for example `PD-textlogo`,
  `PD-shape`, `Trademarked`) is stored with the row and shown on the review
  page, so the approver sees what they are approving.

**When.**

- Weekly, in the same job.
- One Wikidata request per 50 ids (`wbgetentities`, `MAX_IDS`; **built: 10**, as a
  whole item can be a megabyte), and a
  download only when P154's file changed.
- Requests are counted in `provider_usage`, carry the User-Agent with a
  contact that Wikimedia asks for (`places.user_agent`), and back off on 429.
- **Production only.** Staging spends nothing and leaves the machine for
  nothing (`spend_guard`), and the job says so.

**Approval.** It is the same page, `/admin/episode-logos`, with a Companies
tab. Every file is `pending` until approved. Only `live` is ever read. A
rebrand waits beside the live file, and `blocked` is a takedown.

## 3. The picker draws them (no client change expected)

- `episode_logos.dress_follow_tree` gives a `logo` to a company entry with
  a live file. A company entry is a child of a `subject_icons.HOLDS_NAMED_THINGS`
  heading, or an `under` entry of Industries, Health Industry and the rest.
- Both clients already draw any entry's `logo` on its disc, with its glyph
  underneath for when the file fails. The web does it in `logoOf`; the
  iPhone reads `FollowLeaf.logo`.
- **To verify:** the iPhone's rows and tray draw `logo` for a non-sports
  entry. Today only teams have one.
- Fallback is unchanged: logo, then the heading's glyph. The audit's
  MISSING_LOGO count is the measure.

## 4. Tests and the guard

- Stubbed-network tests, as for teams:
  - matching by the committed id only
  - only `live` is read
  - a pale mark gets the dark ground
  - staging fetches nothing
  - a missing P154 is `missing`, never a guess
- `tests/test_icon_assignments.py` gains a check: every company in the fixed
  trees has a row in `data/company_qids.csv`, or is listed as having none.

## 5. Later, on its own yes: company logos on episode pictures

`episode_logos.for_episode` decides badges for sports only (§820). Putting a
company's mark on an Apple episode's picture extends that decision, the
§742 exception, and the share cards. It is a separate decision with its
own plan.

## Order and size

1. MLS and motorsport (step 1): a day, mostly the live API check and the
   approvals. Most of it can be done in one production run.
2. The company id table (step 2, the drafting tool and one review): a day,
   plus the owner's review.
3. The fetcher, storage, review tab and dressing (steps 2-4): two to three
   days.
4. Episode pictures (step 5): not scheduled.

## Not verifiable from the build container

> **Current (§927):** this container reached TheSportsDB through its proxy
> and Wikidata's item pages (its API answers 429 here), so the four
> leagues' ids and the company ids were read live. Commons' image host is
> not reachable here: **how many of the companies have a usable logo file
> is still not known.** The first production run's report is the first
> number.

This container's network refuses www.wikidata.org and commons.wikimedia.org,
and it has no TheSportsDB key. So:

- **How many of the 211 companies have a P154 logo on Commons is not known.**
  The first production run's report is the first number.
- **TheSportsDB's ids for the four new leagues are not known**, nor how
  well it covers motorsport.
