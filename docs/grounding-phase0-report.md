# Factual grounding, phase 0: where "Lakers" came from

> The "Proposed first change: team matching" below was built the same day:
> PROBLEMS.md §1019.

2026-12-31. Read-only trace of the card "Anthony Davis traded to Warriors" /
"Why the Lakers traded Anthony Davis to Warriors" (Lakers and Warriors logos,
Lakers picture). No code was changed. The plan this answers is the owner's
"FAM: factual grounding plan"; its phases are named here as it names them.

## The answer

**Most likely, one wrong match, made before anything was researched.** The
card is a watcher tile (`watch.py`) for somebody who follows the **Lakers**.
The watcher decided the Davis trade was Lakers news because FAM's saved list
of "people the Lakers turn on" is written by a small model from memory. The
subtitle, the Lakers logo and the picture all follow from that.

| Step | What happens | Status |
|---|---|---|
| 1. `watch.enrich` | Haiku is sent only the words "Los Angeles Lakers" and asked for "the few people it currently turns on ... head coach and star player". No date, no source. | Read in code |
| 2. `watch.run_pass` | The answer is saved and never asked for again (only a spec with `source == "code"` is enriched). It never expires. | Read in code |
| 3. `watch._about` | A headline naming a listed person counts as naming the team. "Anthony Davis traded to Warriors" is **not** a Lakers headline by the team's names, and **is** one if Davis is on the list. | Reproduced |
| 4. `watch.judge` | The model sees `subject: Los Angeles Lakers (team)` and the headlines, is asked if the subject is what the story is about, and writes title, subtitle and question. Nothing says memory is stale. Nothing checks the names in its answer. | Read in code |
| 5. `watch._subject_node` | The tile's category becomes `los angeles lakers`. | Reproduced |
| 6. `episode_logos.subjects` | The category's team is always a logo, then the teams the words name: Lakers, Warriors, in the order on the card. | Reproduced |
| 7. `thumbnails.pick_for_tile` | The picture is the library's picture for the category node: the Lakers'. | Read in code |

**Fixing the subtitle alone would not fix the card.** Under category
`los angeles lakers`:

| Words on the tile | Logos drawn |
|---|---|
| The title alone, no subtitle | Lakers, Warriors |
| "Why the Warriors traded for Anthony Davis" | Lakers, Warriors |
| "Why the Wizards traded Anthony Davis to the Warriors ..." | none (it counts three teams) |
| The same words under category `nba` | Wizards, Warriors |

### How sure this is

**Not confirmed: that Davis is on the saved Lakers list, and that this card
is a watcher tile.** Both are in production's database, which this session
cannot reach. The evidence for it: it produces all three errors at once and
in the right order. The other candidate is a Trending tile
(`stories.compose`), whose model could also have invented the seller; that
gives the same subtitle and logos, but the Lakers picture would then need the
composer to have filed the story under the Lakers too.

This settles it (read-only; Render, service `fam`, Shell):

```bash
python -c "
import watch
s = watch.store()
print(s.spec('los angeles lakers'))
for e in s.remembered(0):
    if 'davis' in (e.title + ' ' + e.query).lower():
        print(e.label, '|', e.title, '|', e.angle, '|', e.query, '|', e.why, e.urls)
"
```

`people=(... 'anthony davis' ...)` and a row labelled "Los Angeles Lakers"
confirm it. Watcher rows are deleted two weeks after the story was last seen.

## The plan's other questions

**Did the sources name Washington?** Not known. The judge reads at most five
headlines, never an article. The headlines are not stored, only their
addresses (`watch_events.urls`). GNews also returns a one-line description
of each article, and `watch.ask_gnews` throws it away.

**Is the script wrong too?** Not known; it could not be read from here. A
tile's script is written on the tap, from the tile's `query`, and that query
was written by the step that got the seller wrong. The writer does read dated
sources and is told they beat its memory. It is also told that something
"long settled" may come from memory, which can include a player's old teams.
The captions quoted in PROBLEMS.md §1005 are from an episode about the same
trade; they do not name the Lakers, and it may be a different episode.

**Where do the logos come from?** Code, not a model: names read out of the
tile's question and title, plus its category. The code did what it was built
to do with wrong words. It has no idea of a team's role: "Davis, who won a
title with the Lakers, is traded to Warriors" draws the Lakers.

**How is the art made?** No picture is made for an episode. Each category has
a library picture, painted once or uploaded by a person. The painter's rules
already forbid team kit and numbers, and a checker rejects them, so a picture
with #15 and #77 was probably uploaded or approved by hand. Worth a look on
the thumbnails page: it can appear on any Lakers episode.

**Is enough stored to do this again?** No. Kept: the tile's words, article
addresses, the judge's one-line reason, and for a written episode its sources
and passages (`history_archive`). Not kept: the headlines the judge read, and
which name matched.

## Steps that write visible words or tags without seeing an article

| Step | What it sees | Told memory is stale? | Risk |
|---|---|---|---|
| `watch.enrich` (who belongs to a team or company) | The subject's name | No | **The likely cause.** Decides matches for every followed subject |
| `watch.judge` (tile title, subtitle, question) | Up to 5 headlines | No | **High** |
| `stories.compose` (Trending and live tiles) | Headlines, cut to 120 characters | Told it has "researched nothing", not that its memory is old | **High** |
| `episode_intelligence` brief (search query, spare title, category) | The question | Yes, "months out of date" | Medium: a false premise in the question is searched as asked |
| `agents/contextualizer` title, when that agent is on | The question and brief | Only checked that one word of it is said in the script | Medium |
| `go_deeper.fill` (next lines, missing summary) | The finished script | "Name only what the script itself named" | Low |
| `topic_title` (a short name for a long typed topic) | The listener's words | n/a | Low |
| `episode_logos`, `thumbnails` | The words and category above | Code | They repeat upstream mistakes |

`stories.pin_query` adds to this: if the judge's question names none of the
followed subject's names or listed people, those names are appended to it,
so a wrong match also reaches the search.

This is not only sports. The same call lists a company's chief executive, so
news about somebody who has left can be filed under the old company.

## Where the plan does not fit this codebase

1. **Phase 1.** The card is written before anything is retrieved, so a fact
   sheet "immediately after retrieval" cannot protect it. The card needs its
   own small one, from the headlines and descriptions; the script's comes
   from the articles.
2. **Phase 1's retrieval note.** Exa is gone. Search is Perplexity, Parallel,
   then GDELT, and dates are already stored and used.
3. **Phase 2.** Logos are already picked by code. What they lack is roles.
4. **Phase 3, the script.** A check that reads the whole script exists and is
   off (`SUPERVISOR_FACT_CHECK`, §990). It runs only on episodes written ahead,
   because on a tap or a search it would sit in front of the first word
   (`latency-start-earlier`). The plan's gate has to respect that.
5. **Phase 4.** There is no art prompt per episode to rebuild. The fix is the
   right category, and removing the picture with numbers.
6. **Phase 5.** BALLDONTLIE is already the paid sports provider, and its
   player rows carry the player's team. The roster cross-check can come first,
   not last.
7. **Phase 6.** Reporting an episode already exists, with a "False or
   misleading" reason (`moderation.REASONS`) and a review queue on `/admin`.
8. **Regression set.** There is no Anthropic key in CI. The checks that are
   code can run there on saved headlines; the model steps need a paid run.

## Proposed first change: team matching

Small, no new model call, and each part stops this card on its own terms.

1. **A remembered person no longer proves a match.** A headline that names
   only a person counts for a team when BALLDONTLIE has that player on that
   team, or when the headline or its description names the team too. Where
   neither can say (coaches, executives, other subjects), the headline or
   description must name the subject. Saved lists are rebuilt on a clock
   instead of kept for ever.
2. **A tile may only name what its headlines name.** After the judge and after
   the composer, code reads the teams in the title, subtitle and question. One
   that no headline or description names drops the subtitle, or the tile when
   it is in the title or question. On the saved words this flags exactly
   "Lakers". It must use the reader that knows everyday nicknames: "Warriors"
   alone is one, and the plain name index does not see it.
3. **Logos and picture follow the teams in the story, not the follow.** If the
   followed team is not in the headlines, it gives the tile no category, so no
   logo and no picture.
4. **Keep the evidence.** Store the headlines and the name that matched.

What it costs: some true stories that name only a player are lost where no
source ties them to the team. Today those are exactly the ones matched on
memory.

After that, in order: the same "your memory is out of date" rule in the judge
and composer, roles (from / to / background) on the tile, and then the fact
sheet for scripts.

## Reproducing it

With `pip install -r requirements.txt`, from the repository root:

```python
import dataclasses, categories, topics, watch, episode_logos as logos
tree = topics.category_tree(); categories.apply_seed(tree)
logos._INDEX.update(at=0.0, names={}, nodes={})
title = "Anthony Davis traded to Warriors"
words = "Why the Lakers traded Anthony Davis to Warriors " + title
spec = watch.code_spec("los angeles lakers", "Los Angeles Lakers")
watch._about(spec, title)                                                  # False
watch._about(dataclasses.replace(spec, people=("anthony davis",)), title)  # True
watch._subject_node(("los angeles lakers",), words)   # 'los angeles lakers'
logos.subjects(words, "los angeles lakers")           # Lakers, Warriors
logos.subjects(title, "los angeles lakers")           # Lakers, Warriors
```

The headlines used here are the card's own title, not the outlets' originals,
which were not stored.
