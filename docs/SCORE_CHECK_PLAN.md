# The score check: audit and fix plan (12.15.26, decision D11)

**For:** its own Claude Code branch on `tjweingart-byte/FAM`, separate from
`docs/EPISODE_QUALITY_PLAN.md`. Commit as `docs/SCORE_CHECK_PLAN.md`; the
opening prompt is section 8. Delete the file when the last phase ships.

**Audited:** `Main` at `79ec30c`. `score_guard.py` read in full, with the
live block the writer is shown (`live_facts.py`) and the reader that calls
it (`script_generator._ScriptReader`). Line numbers are at that commit.

**Why now:** `/admin` recorded "the score check removed a sentence" on **52
episodes in 7 days**, as often as the clock cut an episode short.

---

## 1. What was and was not seen

Every result marked **run here** came from running `ScoreGuard` on this
commit against sentences written for the test (Appendix A). They are
ordinary sports sentences, not production scripts.

Not seen: which sentences production actually removed, how many of the 52
were right to remove, any sports episode's script, any audio, the
BALLDONTLIE feed. Phase S0 gets the first two, and they decide how much of
what follows matters.

---

## 2. What the check is for

The owner, 10.13 (§259), after an episode put a finished Bills-Rams game
"in the first quarter": **"I don't want it to be possible for the score to
be wrong."** And 12.12: "always look up the scoreboard for a named team or
league" (§883), "let a final stand when two wire reports agree" (§880).

So the check has one job: nothing about a game's score, state or winner is
spoken unless something reliable vouches for it. This audit holds it to
that job, and to the other half of it: it must leave everything else alone.

---

## 3. Findings

### F1. It removes or damages ordinary sentences. Run here.

Twenty-six sentences, none of which says anything about the score, the
period or the winner of the game on the scoreboard:

| Scoreboard on the plan | Removed | Altered | Left alone |
|---|---|---|---|
| None (no game, or the feed did not answer) | 11 | 11 | 4 of 26 |
| Final, and correct (Bills 24, Rams 17; Bills 4-1) | 9 | 6 | 11 of 26 |
| Scheduled (a preview) | 11 | 11 | 4 of 26 |

What it took them for:

| Sentence | Read as | Outcome |
|---|---|---|
| "He will miss two to three games with a hamstring strain." | a 2-3 score | "He will miss games with a hamstring strain." |
| "The 6-8 forward is averaging twenty-four points a game." | a 6-8 score | "The forward is averaging..." |
| "Buffalo opened as a three to four point favorite." | a 3-4 score | removed |
| "Josh Allen leads the MVP race with three weeks to play." | who is ahead in the game | removed |
| "Verstappen leads the championship by twelve points." | who is ahead | removed |
| "The Lakers are up to fourth in the conference standings." | who is ahead ("are up") | removed |
| "Golden State and Phoenix are tied for eighth place." | the game is level | removed |
| "The Rams are down to their third-string left tackle." | who is behind ("are down") | removed |
| "The Bills play in front of a home crowd for the first time in a month." | who is ahead ("in front") | removed |
| "The Bengals struggled badly in the first half of the season." | a period of the game | see F2 |
| "Buffalo took him in the second round of the draft in April." | a period of the game | see F2 |
| "Sinner dropped the second set before closing it out." | a period, no scoreboard | removed |
| "The series is level at 2-2 heading back to Denver." | a 2-2 score | removed |

The three rows of the first table are close because most of these
readings do not depend on the scoreboard at all. A correct scoreboard does
not protect a sentence from being misread.

### F2. Its repair writes sentences that are not sentences. Run here.

Since §903 an unvouched score or period is cut out of its sentence and the
rest is spoken (`ScoreGuard.mend`, `:700`; `without_claims`, `:441`).

| Written | Spoken |
|---|---|
| "The Chiefs are 9-4 and hold the top seed in the conference." | "The Chiefs are and hold the top seed in the conference." |
| "The Knicks, 18-7, host the Hawks, 12-13, on Friday." | "The Knicks,, host the Hawks,, on Friday." |
| "The Bengals struggled badly in the first half of the season." | "The Bengals struggled badly of the season." |
| "Buffalo took him in the second round of the draft in April." | "Buffalo took him of the draft in April." |
| "...a 12-yard pass to Khalil Shakir that made it 21-10." | "...a 12-yard pass to Khalil Shakir that made it." |
| "The Bills come in 4-1, the Rams 3-2." (4-1 **is** on the scoreboard) | "The Bills come in, the Rams." |

Two separate faults. The cut is made wherever the number sits, with no
test of what is left beyond five words and a first word kept. And
`without_claims` removes **every** score in the sentence, including one
the scoreboard vouches for: the last row loses a correct record because
the sentence also held one it could not check.

§903's own first eval found four mends that changed the meaning and pinned
them one by one. These are the same fault, unpinned.

### F3. It does not keep the promise. Run here.

With a correct final on the plan (Bills 24, Rams 17), every one of these
was **spoken**:

- "The final was Rams 27, Bills 20."
- "Los Angeles scored 31 points and Buffalo managed 10."
- "Buffalo was held to ten points, the Rams put up thirty-one."
- "It ended thirty-one, ten."
- "The Rams came away with the win in Buffalo."

A score is only seen when it is written as two numbers joined by a hyphen,
a dash or "to" (`_SCORE`, `:90`). A winner is only seen through a fixed
list of result words (`_RESULT`, `:244`), and the wrong way round only
within thirty to forty characters of the team's name. A writer that phrases a wrong score any
other way is not stopped. "Not possible for the score to be wrong" is not
true today.

### F4. One game's scoreboard judges every sentence of the episode

The check is on for every question whose brief says sports
(`self.active`, `:506`), whether or not there is a game. The scoreboard,
when there is one, is one game or one team. Every other number pair in the
episode - another team's record, last week's result, a series, a score at
the half - is "not on the scoreboard", because it could not be.

Three ordinary scripts, run here:

| Script | Spoken as written |
|---|---|
| A recap, scoreboard final and correct, 9 sentences | 5 |
| League news with no single game, 7 sentences | 2 |
| A preview, game scheduled, 6 sentences | 3 |

In the recap, the half-time score and the score after a touchdown go, with
"The Bills are tied for the best record in the conference" (read as a
level game). In the news script only the injury line and a history line
survive.

### F5. With no scoreboard, the writer is told to do what the house rules forbid

`live_facts.py:646`, shown whenever the feed has nothing: "say plainly
that the current state is not something we have, and carry on." The house
rules, `script_generator.py:967`: "**Never say what you do not have**, or
mention your material at all." `MaterialGuard` then removes the sentence
the first instruction asked for; §882's eval caught one that got through
("Its result is not something we can give you yet").

The same block says "Do not state a result, do not describe it in the past
tense" (`:643`). That is right for a game that may be going on. It is
applied just the same to a game that ended last week in a sport the feed
does not carry, where three reports in the evidence give the result. §882
found the consequence: a Premier League episode of 26 seconds that never
said who was top.

### F6. Nobody can see what it does

- The notice records the first removed sentence of an episode, once
  (`script_generator.py:3565`). An episode that lost one sentence and one
  that lost six count the same.
- Altered sentences raise no notice at all. They are on
  `ScriptNotes.score_drops` as "mended, kept" (`:3369`), which nothing
  stores.
- There is no kept list of what was removed and whether that was right, so
  each fix so far (§857, §880, §883, §903, §914) was found by one episode
  and pinned by one test.

### The cause under all six

The check reads prose with patterns and treats a match as a claim:

- two numbers with a hyphen or "to" between them **is** a score;
- "lead", "up", "down", "tied", "in front" **is** who is ahead;
- an ordinal before "half", "round", "set" or "quarter" **is** where the
  game stands.

Sports writing is full of all three that mean something else, so it over
fires (F1, F4); and a claim written any other way is not seen, so it under
fires (F3). Each past fix added an exception to one pattern. The list of
exceptions will not end, because the patterns do not know what a sentence
is about.

---

## 4. The rule this plan builds to

**The scoreboard owns its own game. Reporting owns every other game. A
pattern acts only on a sentence it can show is about the scoreboard's
game.**

1. *Its own game*: a sentence that names a side on the scoreboard, or says
   tonight / this game / the game. Held to the scoreboard, strictly, in
   every way a score can be written.
2. *Any other game, team or season*: held to the evidence the writer was
   given, the way `figure_guard` holds a markets episode's prices to its
   material. A score the evidence states about that team may be said. One
   it does not state may not.
3. *A live state* - what period it is, who is ahead now, "under way" - is
   the scoreboard's alone, never an article's. That is §259 and it does
   not change.
4. *Everything else* is not the check's business.

---

## 5. The work, in order

House rules as ever: read `rule:score-guard`, `rule:live-facts`,
`rule:cutoff-guards` in full first; one PROBLEMS.md section per phase;
`./dev.sh check`; paid runs only through `writing.yml` on the owner's yes.
Nothing here needs the voice worker rebuilt.

### Phase S0 - See what it does (no change for a listener)

**S0.1 Keep every decision.** `ScoreGuard` records each sentence it
touches as `{reason class, sentence, outcome (removed / altered), what it
became, scoreboard outcome, league}`; the list goes on the quality row
beside `measures`. A notice per episode stays; its detail becomes the
counts ("removed 3, altered 2").

**S0.2 `tools/score_check_report.py`, read-only.** Fourteen days: by
reason class, by scoreboard outcome (facts / none / failed / no entity),
by league, by surface; the fifty most recent sentences with what they
became. `--json`.

**S0.3 A labelled set.** The owner pastes the detail of the "score check
removed a sentence" row from `/admin` now, and marks each of the report's
fifty as "right to remove" or "should have been said". Those, with
Appendix A's forty-odd, become `tests/fixtures/score_sentences.json`: the
set every later phase is measured on. Half an hour of the owner's time
replaces guessing.

### Phase S1 - Stop the damage (code only)

**S1.1 A repair is whole or it is not made.** *Why:* F2.
- `without_claims` takes out only the pairs `why_not` could not vouch
  for; a vouched score stays.
- A score is cut only from a place that leaves a sentence: after a result
  word ("won 31-10", "a 31-10 win over Miami"), as a label before a team
  ("the 3-2 Dolphins"), or set off by commas after one ("the Knicks,
  18-7, host"). Anywhere else - after "are", "is", "made it", "come in",
  "at" - the sentence is not repaired.
- A period phrase is cut only when the words after it do not belong to it
  ("of the season", "of the draft", "pick", "series" all do).
- What is left is checked before it is spoken: no doubled comma, no comma
  before the full stop, no "are and", no clause ending on "it", "at",
  "to", "in" or a bare verb from a short list. Failing that, the sentence
  is removed as before §903 and recorded as such.
*Tests:* the six rows of F2 each come out either as a clean sentence or
not at all; §903's pinned mends unchanged.

**S1.2 Three patterns stop matching what they are not.** *Why:* F1.
- *Not a score:* a pair followed by a counted noun (yards, minutes and
  weeks are exempt today; add games, points, starts, snaps, carries,
  possessions, picks, spots, places, strokes, seasons, wins, losses, and
  "point favorite / underdog"); a height (a pair before forward, guard, center, wing,
  quarterback, receiver, tackle, end, or "-foot-"); a series ("series",
  "games to"); a set score inside a tennis sentence.
- *Not a period:* an ordinal + half / round / quarter / set followed by
  "of the season / year / schedule / draft / playoffs / tournament /
  Masters / Open", or "round pick", or "round series".
- *Not who is ahead:* "lead(s)" before race, standings, championship,
  voting, scoring, the league in, the team in; "up to", "down to", "tied
  for", "in front of"; "tied" with no score and no "game".
*Tests:* F1's thirteen rows are left alone with no scoreboard and with
one; every existing test in `test_score_guard_259.py`, `_914.py`,
`test_league_scoreboard_883.py`, `test_settled_facts_880.py` still passes.

**S1.3 The check asks whose sentence it is.** *Why:* F4, and the rule in
section 4. A sentence is the scoreboard's when it names a side on it
(`_team_words`, both sides, already built at `:293`) or matches
`_TONIGHT`, or the episode's question is about that one game and the
sentence names no other team. Only those are held to the scoreboard's
pairs, periods, leader and winner. Every other sentence goes to S2.
With no scoreboard at all there is no "its own game": every sentence goes
to S2, and the live-state rules (period now, who leads now, under way)
still remove as today.
> **Decided 12.16 (PROBLEMS.md §925):** a period with no scoreboard is
> still held, said as now or not, unless reporting says the game is over
> (S2.2). "Keep it held."
*Tests:* the three scripts of F4: the recap keeps "tied for the best
record" and "the 3-2 Dolphins" (subject to S2); the news script keeps its
MVP, injury and standings lines.

### Phase S2 - Reporting owns the rest (decisions SD1, SD2)

**S2.1 A score about another game or team is held to the evidence.**
`ScoreGuard` reads `plan.evidence` once (as `wire_finals` does, `:379`)
into, per source block: its grade, its date, and for each sentence the
team words and number pairs it holds. A pair in a script sentence is
vouched for when a source sentence holds the same pair and a team the
script sentence names (or, where the script sentence names none, the
episode's subject). How many sources, and of what grade, is SD1.
Never from an undated source; never a pair the evidence gives for a
different team.

**S2.2 A finished game with no scoreboard may be told from reporting**
(SD2): when the evidence reports it as a result (`_FINAL_WORDS`, no period
named) in a source published after the game's day. A live state never.
This widens §880's "two wire reports agree" from the score alone to the
result, for games that are over.

**S2.3 Scores inside the scoreboard's own game** (SD5): "led 10-7 at the
half", "made it 21-10". Where the feed gives the parts (NBA's
`flow_facts`) they are already vouched. Where it does not, they are held
to the evidence like S2.1, and only on a game the scoreboard says is
final.

*Tests:* a record the evidence states for the Chiefs is said and one it
does not state is not; the evidence's Dolphins record does not vouch for
the Jets; an article from before the game vouches for nothing about it.

### Phase S3 - Keep the promise for the scoreboard's own game

**S3.1 Every way a score is written.** *Why:* F3. In a sentence that is
the scoreboard's (S1.3) and names both sides, or one side and a result
word: collect every number up to 200 that is not followed by a unit
(`_NOT_A_SCORE_AFTER` and S1.2's nouns) and is not a date, a clock or a
count of something named. If two of them are not a pair the scoreboard
holds, the sentence is held. That catches "Rams 27, Bills 20", "scored
31 points and Buffalo managed 10", "thirty-one, ten".

**S3.2 The winner, however it is said.** For a final: a sentence naming
the losing side as the subject of win, victory, came away with, took,
survived, prevailed, got past, or naming the winning side as the subject
of loss, defeat, fell, dropped, went down - anywhere in the sentence, not
within forty characters - is held.

**S3.3 Hand the writer the sentence.** The live block for a final ends
with the result as a line to use as written ("Say the result in these
words: the Bills beat the Rams twenty-four to seventeen"), and lists the
pairs the scoreboard vouches for, so the writer is not left to rephrase
the one fact that must be exact.

**S3.4 A code-filled score** (SD3, not built here): the writer marks the
place and the code writes the number, so the scoreboard's own score
cannot be wrong by construction. Worth doing once structured scripts are
in tagged sections (`docs/EPISODE_QUALITY_PLAN.md` P4.8), not before: the
quality plan's own findings are that marker formats drift at effort `low`.

*Tests:* F3's five sentences are all held; their right-way-round twins
are all spoken.

> **Built 12.16 (PROBLEMS.md §926):** S3.1-S3.3. S3.1 also holds a side's
> number that is not its own on the board, which catches the right pair
> the wrong way round; S3.4 not built.

### Phase S4 - What the writer is told (prompt change; fixtures on purpose)

**S4.1 The no-scoreboard block stops asking for a banned sentence.**
*Why:* F5. `live_facts.py:632-651`: remove "say plainly that the current
state is not something we have"; say instead what the house rules say -
write what is established and leave the rest out, with no word about what
FAM has or lacks.

**S4.2 It tells a finished game from a live one.** Two blocks, chosen in
code from the dates: a game that may be under way keeps today's strict
wording; a game whose day is past says a result may be told from the
reporting below, as that day's result, and that a current state never
may.

**S4.3 The writer is told what will be held**, in one line: scores are
said only for teams the scoreboard or the reporting gives them for.

> **Built 12.16 (PROBLEMS.md §927):** S4.1-S4.3. S4.2's "dates" are the
> evidence's own (a dated source states the game decided); the brief has no
> game date without a scoreboard.

### Phase S5 - Know it worked

- On `tests/fixtures/score_sentences.json`: no altered sentence that is
  not a sentence; at least 95% of "should have been said" spoken; every
  "right to remove" still held; every planted wrong score and wrong
  winner for the scoreboard's game held.
- `tools/length_eval.py` on `tools/length_eval_sports.txt` through
  `writing.yml`, on the owner's yes: removals and alterations per episode
  before and after, and every removed sentence read by a person.
- `/admin`: the notice's weekly count, with S0.1's classes beside it.

---

## 6. Decisions for the owner

| | Decision | Recommended | Why |
|---|---|---|---|
| SD1 | What vouches for a score about *another* game or team: one dated source that names the team, two that agree, or only wire and primary sources | One dated source naming the team, any grade the packet already accepts | These are settled facts the evidence was fetched to supply. Two-source agreement was decided for the night's own final with no scoreboard, a harder case |
| SD2 | A finished game with no scoreboard: may its result be told from reporting published after it | Yes | The failure §259 was written for was a *live* state taken from a live blog. A week-old result is not that, and deleting it is what makes sports episodes hollow |
| SD3 | A code-filled score for the scoreboard's own game | Later, after tagged sections | It is the only thing that makes a wrong score impossible rather than unlikely, and it depends on a format the writer follows |
| SD4 | A sentence that cannot be repaired cleanly: remove it, or ask the writer to rewrite it once | Remove at a tap; rewrite once when written ahead | A rewrite in front of a listener is a wait, and the one-sentence rewrite has its own defect (quality plan, P1.1) |
| SD5 | Scores inside the scoreboard's game that the feed does not give | Allow when the reporting states them and the game is final | A recap without its turning points is a list of who played |

S0 and S1 need none of these. S2 needs SD1, SD2 and SD5.

---

## 7. Not verified

- Whether production's 52 removals look like Appendix A's sentences. S0.3
  is first for that reason. If most are right to remove, S1 still stands
  (F2 and F3 are faults whatever the mix) and S2 shrinks.
- How often the feed has no scoreboard for a sports question, and why.
- That reading the evidence for pairs (S2.1) is fast enough on the
  speaking path. `wire_finals` already does a version of it once per
  episode; the new index is built once, at the first sentence.
- S1.2's lists are from forty sentences. They will miss some.
- S3.1 will hold some true sentences that carry two unrelated numbers. The
  labelled set says how many.
- Nothing here was run against BALLDONTLIE or a writer, and nothing was
  listened to.

---

## 8. Opening prompt for the branch

> Build `docs/SCORE_CHECK_PLAN.md`, phases in order, one PROBLEMS.md
> section and one push per phase. Read first: `CLAUDE.md`,
> `docs/claude/constraints.md` (`score-guard`, `live-facts`,
> `cutoff-guards`, `sports-injuries-last`), `score_guard.py` whole, and
> PROBLEMS.md §259, §275, §281, §857, §880, §882, §883, §903, §914
> through `PROBLEMS_INDEX.md`. Check CI on `Main` first.
>
> Start with S0.1, S0.2 and S1.1. Write Appendix A's tables as failing
> tests before changing anything. Then stop: tell me what to paste for
> S0.3, and wait for my answers to SD1, SD2 and SD5 before Phase S2. Do
> not loosen any rule about a live state: what period it is, who is ahead
> now, and "under way" stay the scoreboard's alone.

---

## Appendix A - What was run

`ScoreGuard(NS(brief=NS(live_domain="sports"), live=<board>, evidence=""))`,
each sentence through `mend`, a fresh guard per sentence.

Boards: none; final (`"Buffalo Bills beat Los Angeles Rams 24 to 17."`,
`"The Buffalo Bills have won 4 and lost 1 in the regular season so far."`);
scheduled (`"Buffalo Bills play Los Angeles Rams on Sunday."` and the same
record line).

**A.1 Twenty-six sentences that claim nothing about the scoreboard's game.**
Outcome with no board / with the final board (R removed, A altered, ok).

| Sentence | None | Final |
|---|---|---|
| He will miss two to three games with a hamstring strain. | A | A |
| The 6-8 forward is averaging twenty-four points a game. | A | A |
| The Chiefs are 9-4 and hold the top seed in the conference. | A | A |
| The Knicks, 18-7, host the Hawks, 12-13, on Friday. | A | A |
| The Bengals struggled badly in the first half of the season. | A | ok |
| Buffalo took him in the second round of the draft in April. | A | ok |
| They have not won a first round series since the move. | R | ok |
| Josh Allen leads the MVP race with three weeks to play. | R | R |
| Verstappen leads the championship by twelve points. | R | R |
| The Lakers are up to fourth in the conference standings. | R | R |
| Golden State and Phoenix are tied for eighth place. | R | R |
| The Rams are down to their third-string left tackle. | R | R |
| The Bills play in front of a home crowd for the first time in a month. | R | R |
| Boston leads the series three games to one. | ok | ok |
| The series is level at 2-2 heading back to Denver. | R | R |
| Sinner dropped the second set before closing it out. | R | ok |
| She shot a 66 in the third round to move into contention. | A | ok |
| Buffalo's defense has allowed ten to fourteen points in each of its wins. | R | R |
| Buffalo opened as a three to four point favorite. | R | R |
| Kansas City beat Denver 27-20 on Thursday to stay on top of the division. | A | A |
| Arsenal won 2-1 at Anfield on Saturday. | A | A |
| The Celtics won that series in five games last spring. | ok | ok |
| Allen has thrown eleven touchdown passes in the fourth quarter this year. | A | ok |
| The Rams score more in the second half than any team in football. | A | ok |
| He signed a four-year extension worth one hundred twenty million dollars. | ok | ok |
| Buffalo plays three of its last four on the road. | ok | ok |

**A.2 Three scripts** (F4): sentence by sentence in section 3, F2 and F4.

**A.3 Five wrong claims about the scoreboard's game** (F3): all spoken.
