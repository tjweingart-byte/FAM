# FAM official documentation

Formal reference documentation for FAM: how it works end to end, what it
costs, what it stores, and everything the owner has asked for. A new person
starts with **ONBOARDING.md** and follows its curriculum.

The documents fall in three groups: the **official reference** (published
as one page, see the end), **planning and agent documents** (Markdown only),
and **supporting material**. Every file and folder in `docs/` is listed.

**Official reference** (in the published page)

| Document | Answers |
|---|---|
| [**ONBOARDING.md**](ONBOARDING.md) | The entry point for training. What FAM is, the vocabulary, the architecture in one picture, the life of one episode, the rules newcomers break, a day-by-day curriculum, how to work and ship, how to operate production, and where to look anything up. |
| [**BACKEND.md**](BACKEND.md) | How the server is wired. The life of a search episode stage by stage, every background job and its schedule, where every rail and section is sourced from and its fallbacks, every route, every call to an outside service, the admin surfaces, staging vs production. |
| [**FRONTEND.md**](FRONTEND.md) | How the app is wired. Boot, the screen system and navigation stack, every screen and the endpoints it calls, search, the player and its one transport, audio streaming in the browser, offline, social, share pages, admin pages, and how the previews and smoke run test it. |
| [**DATA.md**](DATA.md) | What is stored and where (Postgres or SQLite, the R2 bucket, MongoDB Atlas, the RunPod volume, process memory, the phone). How much. The guardrails and size caps. How long each thing is kept. The database-to-tile wiring of the ranking algorithm (the full algorithm is generated in `algorithm/ALGORITHM.md`). |
| [**PRODUCT_HISTORY.md**](PRODUCT_HISTORY.md) | Everything the owner has asked for, by area, with the PROBLEMS.md section where it was decided and whether it is current, changed or reversed (§1-§888). The reversals, and what is still open. |
| [**FINANCIAL.md**](FINANCIAL.md) | What each part of the process costs per episode and per listener. How the bill changes from 100 to 100,000 listeners. At what point each provider (RunPod, Render, BALLDONTLIE, Tiingo, Polymarket, GNews, GDELT, Perplexity, Parallel, NWS, Open-Meteo, Claude, Chatterbox) hits a rate limit, and what the next step costs. |
| [**SCALING_TIMELINE.md**](SCALING_TIMELINE.md) | When to change each outside service, by stage, by a number you can see on `/admin`, or by a provider's date. What to change it to, and what it costs. The launch checklist. |

**Planning, agents and prompts** (Markdown only)

| Document | Answers |
|---|---|
| [**PLAN_2027.md**](PLAN_2027.md) | The owner's plan for 2027, from an interview (§635): what is wanted, three priorities and one thing to stop, a target for every month, the five-question Sunday check-in, and what has moved since. Every number is labelled said, estimate or derived. |
| [**EPISODE_STRUCTURE_PLAN.md**](EPISODE_STRUCTURE_PLAN.md), [**EPISODE_STRUCTURE_FINDINGS.md**](EPISODE_STRUCTURE_FINDINGS.md) | The plan of 2026-12-30 for how an episode opens, holds and ends, and what its Phase 0 found: what FAM already does, where the plan and FAM's rules disagree, and the plan's rules scored against 30 scripts. |
| [**EPISODE_COST_PLAN.md**](EPISODE_COST_PLAN.md) | The owner's plan of 2026-12-31 for what Claude costs per episode: the limits, the savings, and the test each must pass. Section 11 is what Phase 0 found (§1038). |
| [**BODY_STORYTELLING_PLAN.md**](BODY_STORYTELLING_PLAN.md), [**BODY_STORYTELLING_FINDINGS.md**](BODY_STORYTELLING_FINDINGS.md) | The plan of 2026-12-31 for the middle of an episode (one angle, beats, linked sentences), and what its Phase 0 found: what is built, where it disagrees with FAM's rules, its checks scored against 50 scripts, and the decisions it waits on. |
| [**FAM_AGENTS.md**](FAM_AGENTS.md) | The guidelines for each of FAM's **ten** agents (`agents/roster.py` `ROSTER`), by the names the owner gave them: Netenyahu (overlord), C3P0 (contextualizer), Shakespeare (editor in chief), Mclovin (script supervisor), Consuela (housekeeper), Sonic (retriever), Keith Wong (IT guy), Nando (categorizer), Egan (outreach, §580) and Hermione (pronunciation, §707). For each: where it sits in the pipeline, its guardrails, how to prompt and break it, plugin options, settings and its rule book; the shared rules, the locked rule books and the cost. All built (§347-§496, §580, §707), each off by default behind its own switch. `python docs/build_agents_html.py` builds the tabbed page (`docs/build/fam-agents.html`). |
| [**agent_rules/**](agent_rules/README.md) | Each agent's signed rule book in plain English - what it must always and must never do - plus `every-agent.md`, `MANIFEST.json` and its `.sig` (manifest version 10, §708), and `owner.pub`. An agent runs only while its book matches the signed manifest; the owner keeps the governing copies outside Claude. |
| [**agent_rule_proposals/**](agent_rule_proposals/README.md) | Where a session puts a proposed change to a rule book while it waits for the owner's signature. The Judge's waits today (§1006). |
| [**journalism_playbook.md**](journalism_playbook.md) | Shakespeare's journalism playbook, v2 (Part 3's story shapes, §524): getting it right, writing for the ear, the shape of a FAM episode, and each category told the way its best reporters tell it. **Signed** under the rule-book manifest (`MANIFEST.json`), so a session never edits it; Shakespeare reads it (`EDITOR_PLAYBOOK`, empty = this file). FAM's own rules win where they differ. |
| [**story_shapes.md**](story_shapes.md) | The reasoning behind the ten story shapes plus `general` (§523-§526): when each is chosen, what it opens on, how its parts connect, what it lands on, what it never does, its example. The wording is signed in the playbook (§534) and is `episode_intelligence.STRUCTURES` word for word; what is built and what is not. |
| [**voice_expression.md**](voice_expression.md) | More feeling in the voice (§790): why it was flat, the `/admin` trial, the recordings, the two Chatterbox settings (0.7 / 0.35 today, §854), the per-category register (built, off), and the writing note (built, off). |
| [**VOICE_QUALITY.md**](VOICE_QUALITY.md) | Phase 0 of the voice quality plan (§977): how the audio is made and joined today, with line references, first measurements, the tools and the three fixed passages, what it changes in the plan, and what the owner decides. |
| [**audio/RECON.md**](audio/RECON.md) | Audio deep dive 2, step 1 (§985): the second audio plan's questions answered from the code, what it asks for that already exists, where it disagrees with the owner's decisions, and what each of its eight decisions needs. Costs: `python tools/cost_model.py`. |
| [**audio/BAKEOFF.md**](audio/BAKEOFF.md) | The blind listening test between FAM's voice and four hosted ones (§986): each provider's facts from its own documents, how to run every step, what it costs, what is still unknown. |
| [**AGENTS_BUILD_PROMPT.md**](AGENTS_BUILD_PROMPT.md) | The prompt that built the agents' groundwork in phases, with the owner's decided items. Run; kept as the record. |
| [**PHASE4_PROMPT.md**](PHASE4_PROMPT.md) | The opening prompt for Phase 4 (Keith Wong and `/admin`). Finished (§480-§496); kept as the record of what was asked. |
| [**AGENTS_TRAINING_PLAN.md**](AGENTS_TRAINING_PLAN.md) | The plan for training Consuela and Sonic (§406), with what is built and measured. |
| [**TRAINING_NEXT_BRANCH.md**](TRAINING_NEXT_BRANCH.md) | The opening prompt for the branch after C1/S1: the answer-key rules, the attribution case, C2 and S3. All but S3 done. |
| [**PROVIDER_TERMS.md**](PROVIDER_TERMS.md) | May FAM keep and reuse what each provider returns? A research note for the owner (§354-§356). |
| [**ACTIVATION_PRIVACY_DRAFT.md**](ACTIVATION_PRIVACY_DRAFT.md) (and its `.pdf`) | The activation step's Privacy Policy and consent wording, with the seven decisions the owner answered (§409-§410). Live in `pages/privacy.html` and `consent.py`. |
| [**fam-categories-handoff/**](fam-categories-handoff/README.md) and [**fam-categories-handoff-instructions.md**](fam-categories-handoff-instructions.md) | The categories audit of 2026-12-08 handed to Claude Code: the spec, operating rules, the plan as built (§826-§834), the proposed tree, migration maps, aliases and `scripts/validate.py`. |
| [**team-identity-audit.md**](team-identity-audit.md) | Why a Cal story wore the Chicago Bears: where a team is carried as a word, how many schools it reaches, and what to change first (§1023). |
| [**team-names-shared.md**](team-names-shared.md) | Generated: every name more than one team has, and which teams (§1025). |
| [**operations/**](operations/README.md) | The backend operations handbook for whoever runs production while the owner is away (§508): `00_SYSTEM_MAP` to `10_RUNBOOKS` (the system map, access, GitHub, Claude Code, Render, RunPod, Cloudflare R2, MongoDB Atlas, every other service, signing off on agent rule books, incident runbooks), `HYBRID_VOICE_PLAN.md` (the pod-plus-endpoint voice, built and off, §784), and `FAM_Backend_Operations.pptx`, built from `slides.md` by `build_deck.py`. |

**Generated, design and supporting material**

| Document | Answers |
|---|---|
| [**algorithm/ALGORITHM.md**](algorithm/ALGORITHM.md) | The ranking algorithm, generated from the code by `tools/algorithm_docs.py` (§202) with its PDF and deck; a test fails when it is stale. Never hand-edited; not in the published page. |
| [**claude/**](claude/) | The full text of each `CLAUDE.md` rule, by topic (`product`, `open-problems`, `constraints`, `next-phase`, `workflow`), under `<!-- rule:ID -->` markers. |
| [**doctrine/**](doctrine/) | The FAM Doctrine the owner wrote (§246), as HTML and PDF. |
| [**legal/**](legal/) | The Terms, Privacy Policy and support page as PDFs (§223). |
| [**motion/round-three/**](motion/round-three/README.md) | The owner's motion picks per page (§640-§645), as the build read them. |
| `build_html.py`, `_page_template.html` | Build the published page (below). |
| `build_agents_html.py` | Builds `FAM_AGENTS.md`'s tabbed page. |

## Rules these documents follow

- **Every number is labelled.** It is either a *code* constant (with its
  file and, where useful, the constant's name - prefer the name to a line
  number, which rots), a *measured* result from `PROBLEMS.md` (with its §), a
  provider's *list price* (dated), or an *estimate* with its working shown.
- **Where a document disagrees with the code, the code wins.** Fix the
  document.
- **The design reasoning lives elsewhere.** `CLAUDE.md` says where the
  product is going and what is settled. `PROBLEMS.md` is the engineering log.
  The topic files at the repository's root (`MYFAM.md`, `TRENDING.md`,
  `LIVE_FACTS.md`, `METERING.md`, `REMOTE_VOICE.md`, `DATABASE.md` and the
  rest) explain *why*. These documents are the *what*, in one place.

## Keeping them current

Update the relevant document in the same change whenever you:

- change a price, budget, TTL, cap or schedule constant in `config.py` or a
  module
- add or remove a store, a background job, or an external provider
- change where a myFAM rail draws from, or its fallback
- add, remove or rewire a screen, an endpoint a screen calls, or the player
  (`FRONTEND.md`), or a route or background job (`BACKEND.md`)
- make a decision the owner asked for (`PRODUCT_HISTORY.md`, one row, with
  its PROBLEMS.md section)

Replace the estimates in `FINANCIAL.md` §4 with real numbers from
`python tools/usage_report.py` once there is a month of production traffic.

## The published version

The seven documents under **Official reference** - ONBOARDING, BACKEND,
FRONTEND, DATA, PRODUCT_HISTORY, FINANCIAL and SCALING_TIMELINE, in that
order (`DOCS` in `docs/build_html.py`) - are published as one page, written
to `docs/build/fam-docs.html`; nothing else in `docs/` is in it:
<https://claude.ai/artifact/1KQ5xwih3Tum77ixi8Gr7E>

Rebuild it from the markdown with `python docs/build_html.py` (it needs
`pip install markdown mdx_truly_sane_lists`), then republish to that URL, so the link never
changes.
