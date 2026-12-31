"""The last check on a sports episode's scores before they are spoken (§259).

The live block tells the writer that every score and every period comes from
the scoreboard. A prompt is a request, and the night it was not met a listener
heard "first quarter" about a game that had finished: the scoreboard's provider
had refused the account, and the writer took the state from a live blog written during the
game. **A wrong score is the one error a sports listener never forgives**, so
the rule is enforced here, in code, on every sentence before the voice sees it.

What is checked, per sentence, against what the scoreboard said (`plan.live`):

* **A score** - two numbers joined by "-", "–" or "to", as digits or as words -
  must be one the scoreboard's own sentences contain: tonight's score, a
  team's record, its last result. Anything else is removed, unless the
  sentence is plainly about another season or an earlier game and says nothing
  about now.
* **Where the game stands** - a quarter, half, period or inning said as now
  ("it's the first quarter", "still in the third"), or "under way" - is kept
  only while the scoreboard says the game is under way, and only the period it
  names. A finished game has no current quarter; a game with no scoreboard has
  no state we know.
* **A result** - who won, said about this game - is kept only when the
  scoreboard says final, and only the right way round.
* **Who is ahead** in a game under way - only the side the scoreboard says.

* **How it went** (§880) - a side said to have led for a long stretch is
  removed when the scoreboard's breaks say it led at none, and another
  sport's word for a part ("three periods" of an NBA game) is put right
  (`reword`), or removed when its count is past the league's parts.

With no scoreboard at all (no provider, a refused account, a timeout, a stuck
feed) every one of those is removed, because nothing could vouch for it.

Removed means not spoken: dropped from the stream like `OpeningGuard`'s
openings, logged at warning and kept on `ScriptNotes.score_drops` so a prompt
rule that fails is seen. Deliberately narrow - numbers, periods, results - so a
sports episode's story survives it; only the claims a scoreboard owns are
held to the scoreboard.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Optional

import live_facts
import live_route

log = logging.getLogger("fam.score_guard")

# --------------------------------------------------------------------------
# Numbers, as a script writes them for a voice
# --------------------------------------------------------------------------
_UNITS = {
    "zero": 0, "nothing": 0, "nil": 0, "one": 1, "two": 2, "three": 3,
    "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
    "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
    "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19,
}
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60,
         "seventy": 70, "eighty": 80, "ninety": 90}
_ONES = "one|two|three|four|five|six|seven|eight|nine"
_WORD_NUM = (rf"(?:(?:{'|'.join(_TENS)})(?:[- ](?:{_ONES}))?"
             rf"|{'|'.join(sorted(_UNITS, key=len, reverse=True))})")
#: "one hundred seventeen" is one number: a basketball score said for the
#: voice. Read as "seventeen" it made 117-103 a 17-1 score (§883's eval).
_HUNDRED = rf"(?:(?:a|one)\s+hundred(?:\s+and)?(?:\s+{_WORD_NUM})?)"
_NUM = rf"(?:\d{{1,3}}|{_HUNDRED}|{_WORD_NUM})"

#: What follows a pair of numbers that are not a score: a range of yards or
#: minutes, a defensive front, a share.
_NOT_A_SCORE_AFTER = re.compile(
    r"^\s*(?:-\s*)?(?:yards?|yd|minutes?|seconds?|hours?|days?|weeks?|months?|"
    r"years?|percent|per ?cent|%|million|billion|thousand|miles?|inch(?:es)?|"
    r"feet|foot|degrees?|defen[cs]e|front|scheme|formation|base|split|ratio|"
    r"times|o'clock|am\b|pm\b|p\.m\.|a\.m\.|underdogs?|favou?rites?|odds|"
    r"shots?|chance|"
    # A count, not a score (D11, S1.2): "two to three games", "ten to
    # fourteen points", "a three to four point favorite", "two to three
    # starts". Not "win": "a 120-119 win" is a result's score (§903).
    r"games?|points?|pts\b|starts?|snaps?|carries|possessions?|picks?|spots?|"
    r"places?|strokes?|seasons?|wins\b|losses\b|"
    # A height, not a score: "the 6-8 forward", "a 6-5 tight end".
    r"(?:power |small |shooting |tight |defensive |offensive |wide |left |"
    r"right |nose |middle |outside )?(?:forwards?|guards?|centers?|centres?|"
    r"wings?|quarterbacks?|receivers?|tackles?|ends?|linem[ae]n|linebackers?|"
    r"safety|safeties|cornerbacks?|rookies?|big man|pitchers?|"
    r"outfielders?|defensem[ae]n|goalies?)\b|"
    # A kickoff or tip-off said aloud: "eight-fifteen Eastern" is a clock,
    # not an 8-15 score (§857), and was dropping the sentence with the time.
    # Only where the zone ends the phrase: "31-24 Central Michigan" and "a
    # 28-21 Eastern Washington win" are scores of schools, held as any is.
    r"(?:eastern|pacific|central|mountain|local|et|est|edt|pt|pst|pdt|ct|cst|"
    r"cdt|mt|mst|mdt|gmt|utc|bst)(?:\s+time\b|(?=\s*(?:[,.;:!?)]|$))|"
    r"(?=\s+(?:on|tonight|tomorrow|and|with|at|from)\b)))", re.I)
#: A tennis sentence: its 6-4s and 7-6s are sets (D11, S1.2).
_TENNIS = re.compile(
    r"\b(?:sets?|tie-?breaks?|break points?|serve|served|aces?|Wimbledon|"
    r"Roland[- ]Garros|French Open|US Open|Australian Open|ATP|WTA|"
    r"straight sets)\b", re.I)
_MONTHS = ("january|february|march|april|may|june|july|august|september|"
           "october|november|december|jan|feb|mar|apr|jun|jul|aug|sep|sept|"
           "oct|nov|dec")
_SCORE = re.compile(
    rf"(?<![\w.:])({_NUM})(\s*(?:-|–|—|\bto\b)\s*)({_NUM})(?![\w%]|[.:]\d)", re.I)


#: A range of things, not a score (§1042): "12 to 15 full-time racing
#: stewards", "20 to 30 employees", "three to five laps". Known by its shape -
#: rising, joined by "to", then the plural it counts - because a list of nouns
#: always missed the next one. A wrong score is the one thing never said, so
#: everything below only ever refuses the reading.
_RANGE_WORD = r"[a-z][a-z'’]*(?:-[a-z]+)*"
_RANGE_OF = re.compile(
    rf"^\s+(?:of (?:the|its|his|her|their|our|those|these) )?"
    rf"(?P<first>(?:{_RANGE_WORD}\s+){{0,3}}?)(?P<noun>people|men|women|children|"
    r"[a-z][a-z'’-]*[^\Wsiu]s)\b")
#: Words that end the phrase: after a real score, the sentence goes on with one.
_NOT_COUNTED = frozenset(
    "a an the and or but nor so yet as at by for from in into of off on onto out over "
    "per than through to under until till up upon with within without about above across "
    "after against along alongside amid amidst among amongst around atop before behind "
    "below beneath beside besides between beyond by despite down during except following "
    "given inside like minus near notwithstanding opposite outside past plus round since "
    "throughout toward towards underneath unlike versus via vs while whilst "
    "when where which who whose that this these those there here then now if because "
    "though although unless whereas once twice again also too just even still only "
    "already always perhaps sometimes afterwards afterward thanks today tonight yesterday "
    "tomorrow early late last next is was are were be been has have had does do did it its "
    "he she his her they their we our you your i my no not all both each every some any "
    "another other others courtesy "
    # What a side is, and what is said of a score.
    "winners losers victors hosts visitors favorites favourites underdogs champions "
    "leaders starters means shows makes leaves puts gives keeps sends moves drops says "
    "comes goes gets takes lifts sees ends wins loses leads trails hurts tells stands "
    "sits remains separates reads feels looks seems flatters matters settles seals "
    "entering heading going".split()) | frozenset(_UNITS) | frozenset(_TENS)
#: What a game is scored or settled in: "2 to 3 goals" may be the score.
_SCORED_IN = frozenset(
    "goals points runs tries touchdowns kicks penalties baskets buckets frames sets legs "
    "games holes strokes shots rounds ends matches innings overtimes tiebreaks tiebreakers "
    "sixes wickets falls maps tests heats bouts victories defeats wins losses draws ties "
    "overs hits aces breaks rubbers innings chukkas tricks majors spares strikes "
    "spot-kicks conversions markers thrillers heartbreakers numbers".split())
#: Said anywhere in the sentence, it is about a contest and the pair a score.
_SCORE_SAID = re.compile(
    r"\b(?:w[io]n|wins|winn\w+|unbeaten|beat\w*|defeat\w*|topp\w+|edg(?:e|ed|es|ing)|"
    r"outlast\w*|rout\w*|blank\w*|down(?:ed|s|ing)|stunn?\w*|lost|los(?:e|es|er|ers|ing|s|ses)|"
    r"fell|falls?|fallen|lead(?!er)\w*|led|trail\w*|tied|ties?|level\w*|drew|draws?|drawn|"
    r"ahead|behind|scor\w+|outscor\w+|unscor\w+|final\w*|semi-?final\w*|quarter-?final\w*|"
    r"record|results?|victor\w*|upsets?|decision|games?|match\w*|half|halftime|halves|"
    r"quarters?|periods?|innings?|overtime|shoot-?outs?|penalt\w+|gap|margin|deficit|"
    r"advantage|cushion|prevail\w*|surviv\w*|crush\w*|hammer\w*|swe(?:pt|ep\w*)|eliminat\w*|"
    r"succumb\w*|thrash\w*|thump\w*|trounc\w*|maul\w*|whipp\w*|humbl\w*|humiliat\w*|"
    r"outplay\w*|outclass\w*|outpoint\w*|overcame|overcome\w*|overpower\w*|overwhelm\w*|"
    r"dominat\w*|dismantl\w*|demolish\w*|destroy\w*|dispatch\w*|knock\w*|"
    r"went through|go(?:es)? through|went under|went out|took (?:it|the|game|set|both)|"
    r"come-?back\w*|came (?:back|from|out|up)|ralli\w+|rally\w*|held (?:on|off)|hung on|"
    r"squeak\w*|slipp\w*|stumbl\w*|collaps\w*|cruis\w*|roll(?:ed|s)|romp\w*|coast(?:ed|s)|"
    r"triumph\w*|conquer\w*|vanquish\w*|bested|clipp?ed|nipp?ed|pipp?ed|stopped|"
    r"suffer\w*|conced\w*|allow\w*|opener|series|play-?offs?|kick-?off|"
    r"tip-?off|buzzer|whistle|visitors?|hosts?|hosted|opponents?|rivals?)\b", re.I)
#: What asks for a quantity, right before one: "roughly three to five", "a
#: department of 12 to 15", "is cutting 20 to 30". Without it the pair stays a
#: score: "bowed out 3 to 4 ...", "a 98 to 101 gap", "a count of 17 to 20".
_ASKS_HOW_MANY = re.compile(
    r"\b(?:roughly|about|around|approximately|nearly|almost|some|maybe|perhaps|probably|"
    r"typically|usually|estimated|up to|at least|at most|as many as|every|another|within|"
    r"(?:department|team|staff|group|panel|crew|fleet|class|force|pool|list|batch|board|"
    r"committee|jury|network|workforce|range|average|maximum|minimum|estimate) of|"
    r"(?:cut|add|hire|employ|bring|need|want|require|include|send|sign|buy|sell|build|"
    r"creat|cost|expect|carr|produc|invit|recruit|replac|plan|visit|"
    r"train|publish|releas|launch|offer|fund|pay|spend)(?:s|es|ed|d|e|y|ies|ied|ing|ting)?|"
    r"lasts|lasted|lasting|brought|sent|bought|sold|built)\s*$", re.I)
#: Where the pair begins its clause, the word after it may be a verb and not a
#: plural: "17 to 20 sinks Michigan". Then the plural needs a verb of its own.
_BEGINS_ITS_CLAUSE = re.compile(r"^\W*(?:[\w'’-]+\s*)?$|\b(?:says?|said)\s*$", re.I)
_ITS_OWN_VERB = re.compile(
    r"\s+(?:have|are|were|will|would|could|can|may|might|must|should)\b")


def _counts_things(text: str, match: "re.Match", a: int, b: int) -> bool:
    """Whether the pair at `match` is a range of things. Refused for a word
    about a contest anywhere in the sentence, a side named, a unit games are
    scored in, or no word before it that asks for a quantity."""
    if a >= b or match.group(2).strip().lower() != "to":
        return False
    before, after = text[:match.start()], text[match.end():]
    found = _RANGE_OF.match(after)
    if not found:
        return False
    words = found["first"].split() + [found["noun"]]
    if any(w in _NOT_COUNTED or w in _SCORED_IN or w.endswith("ly") for w in words):
        return False
    if len(words) > 1 and re.search(r"(?:ing|ed)$", words[0]):
        return False                # "3 to 4 giving visitors ..."
    # This sentence only: evidence is read in longer pieces.
    before = re.split(r"(?<=[.!?])\s+(?=[A-Z\"“])", before)[-1]
    after = re.split(r"(?<=[.!?])\s", after, maxsplit=1)[0]
    rest = after[found.end():]
    asked = _ASKS_HOW_MANY.search(before)
    if _BEGINS_ITS_CLAUSE.search(before):
        if not _ITS_OWN_VERB.match(rest) or (
                before.strip() and not asked and not re.search(r"(?i)\bsa(?:ys?|id)\s*$", before)):
            return False            # "Duke 98 to 101 fans are ..."
    elif not asked or re.match(r"\s+[A-Z]", rest):
        return False                # "... 2 to 3 hands City the title"
    said = before + " " + after
    return not (_SCORE_SAID.search(said) or _ROSTER_RE.search(said))


def _value(token: str) -> Optional[int]:
    token = token.strip().lower()
    if token.isdigit():
        return int(token)
    if token in _UNITS:
        return _UNITS[token]
    hundred = re.match(r"(?:a|one)\s+hundred(?:\s+and)?\s*(.*)$", token)
    if hundred:
        rest = hundred.group(1).strip()
        more = _value(rest) if rest else 0
        return None if more is None else 100 + more
    parts = re.split(r"[- ]", token)
    if parts and parts[0] in _TENS:
        return _TENS[parts[0]] + (_UNITS.get(parts[1], 0) if len(parts) > 1 else 0)
    return None


def scores_in(text: str) -> list:
    """Every `(a, b)` pair in `text` that reads as a score, in the order said.

    Not a year span ("2025-26"), a date ("October 12-13"), a clock, or a
    range with a unit ("five to ten yards", "a 4-3 defense")."""
    return [pair for pair, _start, _end in scores_at(text)]


def scores_at(text: str) -> list:
    """`scores_in`, with where each pair sits: `[((a, b), start, end)]`."""
    out = []
    for match in _SCORE.finditer(text):
        # "twenty-four" is one number, not twenty to four: a tens word
        # joined to a ones word by a hyphen is how a voice script spells it.
        # So is "one hundred and sixty-eight" (§914): read as "one hundred
        # and sixty" to "eight" it was a 160-8 score, and a standings
        # sentence lost its number.
        last = (match.group(1).lower().split() or [""])[-1]
        if (last in _TENS and match.group(2).strip() in ("-", "")
                and match.group(3).lower() in _ONES.split("|")):
            continue
        a, b = _value(match.group(1)), _value(match.group(3))
        if a is None or b is None or a > 200 or b > 200:
            continue
        if _NOT_A_SCORE_AFTER.match(text[match.end():]):
            continue
        if _counts_things(text, match, a, b):
            continue
        before = text[:match.start()].rstrip().lower()
        if re.search(rf"\b(?:{_MONTHS})\.?$", before):
            continue
        # "one to watch" never matches (the second side must be a number);
        # "from one to three" is a range, not a score.
        if re.search(r"\b(?:from|between)$", before):
            continue
        # A series, not a game (D11, S1.2): "the series is level at 2-2",
        # "a 3-1 series lead". A best-of-seven never passes four.
        near = text[max(0, match.start() - 40):match.end() + 25]
        if max(a, b) <= 4 and re.search(r"\bseries\b", near, re.I):
            continue
        # A year said aloud (§943): "the twenty twenty-one to twenty
        # twenty-two season" is no 21-20 score.
        if (re.search(r"\b(?:twenty|nineteen|two thousand(?: and)?)$", before)
                or re.match(rf"^\s+(?:{_WORD_NUM})\b(?!\s*(?:-|–|to)\b)",
                            text[match.end():], re.I)
                and re.match(r"^(?:twenty|nineteen)$", match.group(3).strip(), re.I)):
            continue
        # A clock said aloud (S5, §939): "Boise State at Texas at
        # three-thirty" is a kickoff, not a 3-30 score.
        if (a <= 12 and b in (0, 15, 30, 45) and match.group(2).strip() in ("-", "")
                and re.search(r"\b(?:at|from|until|till|before|after|around|"
                              r"about|by)$", before)):
            continue
        # A set inside a tennis sentence: "won 6-4, 7-6" is a match's sets.
        if max(a, b) in (6, 7) and _TENNIS.search(text):
            continue
        out.append(((a, b), match.start(), match.end()))
    return out


#: Time left on a game's clock, as the scoreboard says it ("5:21 left",
#: "38.4 left"): never a score's numbers.
_CLOCK_LEFT = re.compile(r"\b(?:\d{1,2}:)?\d{1,2}(?:\.\d+)? left\b")

#: The day and the clock a game started at, as the scoreboard says them ("on
#: Saturday 19 December at 19:31 EST", `balldontlie_scores._when`), with a
#: zone that has only an offset ("+0530"): never a score's numbers (§996).
_DAY_AND_CLOCK = re.compile(
    rf"\b\d{{1,2}} (?:{_MONTHS})\b|\b(?:{_MONTHS}) \d{{1,2}}\b"
    r"|\b\d{1,2}:\d{2}\b(?:\s*(?:UTC|GMT)?[+-]\d{1,2}(?::?\d{2})?\b)?", re.I)


def _pairs_in_facts(sentences) -> set:
    """Every unordered pair of numbers a scoreboard sentence contains.

    Generous on purpose: "won 3 and lost 2" vouches for a 3-2 record and
    "beat the Jets 24 to 17" for 24-17, in either order. What it never does
    is vouch for a number the scoreboard did not say."""
    pairs = set()
    for sentence in sentences:
        # A clock is not a score (§952): "with 5:21 left" shares a sentence
        # with the score now, and its numbers paired with the score's would
        # vouch for "60 to 21".
        # Nor is the day it was played or the time it began (§996): "36 to
        # 10 on Saturday 19 December at 19:31" vouched for "31 to 10".
        sentence = _DAY_AND_CLOCK.sub(" ", _CLOCK_LEFT.sub(" ", sentence))
        numbers = [_value(n) for n in re.findall(rf"\b{_NUM}\b", sentence, re.I)]
        numbers = [n for n in numbers if n is not None]
        for i, a in enumerate(numbers):
            for b in numbers[i + 1:]:
                pairs.add(frozenset((a, b)))
    return pairs


_WON = re.compile(rf"\b({_NUM})\s+(?:wins?|victories)\b|\bwon\s+({_NUM})\b", re.I)
_LOST = re.compile(rf"\b({_NUM})\s+(?:loss(?:es)?|defeats)\b|\blost\s+({_NUM})\b",
                   re.I)


#: A scoreboard sentence that is a player's line or an earlier meeting
#: (`balldontlie_scores.box_facts`, `meeting_facts`, §857), not the game's
#: state: its numbers are a line, so only the pairs it states as pairs are
#: vouched for (`_report_pairs`). Every pair of "15 points, 2 rebounds and 3
#: assists in 9 minutes" taken as a score let "the Warriors lead 15 to 9"
#: through. A test holds every line those functions write to this pattern.
_LINE = re.compile(
    r"^(?:Earlier this season |For the .+, from the box score|At the end of )"
    r"|\bin \d+ minutes\b"
    r"|\b(?:completed \d+ of \d+ passes|r[au]n \d+ times? for|caught \d+ pass)", re.I)


def is_line(sentence: str) -> bool:
    """Whether a scoreboard sentence is a player's line, an earlier meeting
    or the score at the end of a finished part (§857, §880) rather than the
    game's own state now."""
    return bool(_LINE.search(sentence or ""))


def _report_pairs(sentences) -> set:
    """What a player's or a team's report vouches for as a pair (§281): a
    pair it states as one ("3-1"), and a record it states as wins and losses
    ("22 wins, 3 losses", "won 40 matches and lost 10").

    Never every pair of its numbers, as `_pairs_in_facts` takes a scoreboard's:
    a season line is "the 2025-26 season ... 29.1 points ... over 26 games",
    and pairing those vouched for "Nuggets lead Lakers 29 to 26"."""
    pairs = set()
    for sentence in sentences:
        pairs |= {frozenset(pair) for pair in scores_in(sentence)}
        won, lost = _WON.search(sentence), _LOST.search(sentence)
        if won and lost:
            a = _value(won.group(1) or won.group(2))
            b = _value(lost.group(1) or lost.group(2))
            if a is not None and b is not None:
                pairs.add(frozenset((a, b)))
    return pairs


# --------------------------------------------------------------------------
# Where a game stands, and who won
# --------------------------------------------------------------------------
_ORDINALS = {"first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3,
             "fourth": 4, "4th": 4, "fifth": 5, "5th": 5, "sixth": 6, "6th": 6,
             "seventh": 7, "7th": 7, "eighth": 8, "8th": 8, "ninth": 9,
             "9th": 9, "tenth": 10, "10th": 10}
_PERIOD = re.compile(
    rf"\b(?P<ord>{'|'.join(_ORDINALS)})\s+(?P<unit>quarter|half|period|inning|"
    rf"innings|set|round)\b"
    r"|\b(?P<q>Q[1-4])\b"
    r"|\b(?P<unit2>quarter|period|inning|half|set|round) (?P<num>[1-9])\b"
    r"|\b(?P<named>half-?time|overtime|two-minute warning|stoppage time|"
    r"extra time|end of regulation|"
    # An inning, never a table (§883): "top of the table" and "top of the
    # Premier League" are a season, and were dropped as a period.
    r"(?:top|bottom) of the (?:first|second|third|fourth|fifth|sixth|seventh|"
    r"eighth|ninth|tenth|eleventh|twelfth|\d{1,2}(?:st|nd|rd|th)|inning))\b", re.I)

#: Words that put a sentence in the present of the game.
_NOW = re.compile(
    r"\b(?:it's|it is|we're|we are|they're|they are|is in|are in|are into|"
    r"is into|currently|right now|"
    r"at the moment|as we speak|as of now|so far tonight|still in|still|"
    r"under ?way|in progress|ongoing|now)\b", re.I)
_UNDER_WAY = re.compile(
    r"\b(?:under ?way|in progress|still (?:going|playing)|being played|"
    # "still on" a game, not "still on the roster" (§941).
    r"still on\b(?=\s*(?:[,.;:!?…]|$|tonight|for tonight|as scheduled))|"
    r"is live|are live|live right now)\b", re.I)

#: Words that put a sentence in another season or an earlier game, where a
#: score belongs to history rather than to this game's scoreboard.
_PAST = re.compile(
    r"\b(?:last (?:season|year|postseason|playoffs?|week|month|meeting|time|"
    r"game|matchup|january|february|december|super bowl)|years? ago|seasons? ago|"
    r"all-time|in history|history|historically|previous(?:ly)?|earlier this "
    r"(?:season|year|month)|back in|since (?:19|20)\d\d|week \d+|"
    r"in (?:19|20)\d\d|(?:19|20)\d\d (?:season|playoffs?|super bowl))\b", re.I)
_TONIGHT = re.compile(
    r"\b(?:tonight|today|this evening|this afternoon|right now|currently|"
    r"just (?:now|moments)|moments ago|minutes ago|this game|tonight's|today's)\b",
    re.I)
_RESULT = re.compile(
    r"\b(?:won|wins|beat|beats|defeated|defeats|topped|edged|held off|"
    r"outlasted|lost|loses|fell to|fall to|victory|final score|final whistle|"
    r"finished|ended|went on to win)\b", re.I)
#: "have won four straight" is a streak, not tonight's result.
_PERFECT = re.compile(r"\b(?:have|has|had)\s+(?:(?:already|now|just|since|"
                      r"never|not|only)\s+)?(?:won|lost|beaten)\b", re.I)
_LEAD = re.compile(
    r"\b(?:lead|leads|leading|are ahead|is ahead|are up|is up|in front)\b", re.I)
#: A claim about where a game stands *now*: who is ahead, or level. Not
#: "leads the league in sacks", which is a season and not this game.
# "Trail" in the Portland Trail Blazers is a name, never who is ahead: read
# as the verb, it kept every sentence naming them from the voice (§980).
_STANDING = re.compile(
    r"\b(?:lead|leads|trail(?!\s+blazers?\b)|trails|are ahead|is ahead|are behind|is behind|"
    r"are leading|is leading|leading by|are trailing|is trailing|trailing by|"
    r"are up|is up|are down|is down|are tied|is tied|tied at|are level|is level|"
    r"level at|in front)\b(?!\s+(?:the|all|every)\s+(?:league|nfl|nba|nhl|mlb|"
    r"afc|nfc|division|conference|nation|country|series|majors|wnba|team|way|"
    # A table, not a game (§883): "Arsenal lead the Premier League".
    r"premier|champions|bundesliga|la liga|serie a|ligue|mls|table|standings|"
    r"title race|group|east|eastern|west|western|sec|acc|big ten|big 12|"
    r"pac-12|big east)\b)",
    re.I)
_LEVEL = re.compile(r"\b(?:tied|level)\b", re.I)
#: After "lead(s)": a race, a table, a category - a season, not this game
#: (D11, S1.2): "leads the MVP race", "leads the championship by twelve".
_LEADS_A_SEASON = re.compile(
    r"^\s+(?:the\s+)?(?:[\w'-]+\s+){0,2}?(?:race|races|standings|championship|"
    r"voting|scoring|chase|pack|field|charts?|polls?|ballot|leaderboard|"
    r"rankings?|order of merit|points table)\b"
    r"|^\s+(?:the\s+)?(?:\w+\s+)?(?:league|team|nfl|nba|nhl|mlb|wnba|"
    r"conference|division|country|nation|tour)\s+in\b", re.I)


#: "lead" said as a noun: after a possessive or a determiner.
_A_LEAD_SAID = re.compile(r"(?:\b(?:their|its|his|her|the|a|an|this|that|"
                          r"whose)|['’]s?)\s+(?:[\w-]+\s+)?$", re.I)
#: A sentence about a table, not a game.
_A_TABLE = re.compile(r"\b(?:table|standings|title race|points? (?:clear|"
                      r"behind|ahead)|games? (?:back|behind|clear)|top seed|"
                      r"first place|in the (?:east|west|eastern|western|afc|nfc|"
                      r"al|nl|conference|division)|(?:second|third|fourth|"
                      r"fifth) (?:at|in|place)|stands at|six points|"
                      r"(?:\w+) points? (?:clear|ahead|behind))\b", re.I)
#: Said of what is to come, over a stretch of the season (§941).
_WILL = re.compile(r"\b(?:will|would|could|might|may|can|should|is going to|"
                   r"are going to)\b", re.I)
_A_STRETCH = re.compile(r"\b(?:next (?:game|week|month|few)|week \d+|"
                        r"(?:games|weeks|days|months) (?:in|left|remaining|to play)|"
                        r"stretch|run of games|schedule|rest of the season|"
                        r"remaining|run-in|run in|christmas|new year|"
                        r"the season)\b", re.I)
#: "the first real test of that lead" (§943): a lead a coming game will test.
#: A lead told in the past tense (§945): "Madrid restored the lead",
#: "Liverpool had the lead at home against Porto through Florian Wirtz",
#: "Arsenal led at the break" - history of a game, said only when a dated
#: report gives that game as decided and nothing in it is said as now.
_LEAD_PAST = re.compile(
    r"\b(?:had|took|restored|regained|retook|held|built|extended|stretched|"
    r"doubled|surrendered|threw away|blew|squandered|gave up|lost)\s+"
    r"(?:(?:a|the|an|their|its|his|her)\s+)?(?:[\w-]+-(?:goal|point|run)\s+)?"
    r"(?:lead|advantage)\b|\b(?:led|had led)\b", re.I)
_LEAD_TESTED = re.compile(r"\btests?\s+(?:of\s+)?(?:that|the|this|their|its|"
                          r"his|her)\s+lead\b", re.I)
#: A score that is a result beside the lead (§941): "City's three-three draw
#: with Chelsea is the reason Arsenal's lead stands at six points".
_RESULT_NOUN_AFTER = re.compile(r"^\s*(?:draw|tie|win|loss|victory|defeat|rout|"
                                r"result|final)\b", re.I)


def _a_live_score(text: str) -> bool:
    """Whether `text` carries a score that is not a result's."""
    return any(not (_RESULT_NOUN_AFTER.match(text[b:])
                    or _RESULT_BEFORE.search(text[:a])
                    or re.search(r"\b(?:lost|won|beat|drew|fell|went down|"
                                 r"were beaten|was beaten)\b[^.;:]{0,40}$",
                                 text[:a], re.I))
               for _pair, a, b in scores_at(text))


#: A lead given up, in a story already told.
_GAVE_UP = re.compile(r"\b(?:surrender(?:ed|ing)|blew|blown|blowing|threw away|"
                      r"throwing away|gave up|giving up|squander(?:ed|ing)|"
                      r"coughed up|let slip|frittered away)\s*$|"
                      r"\b(?:surrender(?:ed|ing)|blew|blowing|threw away|"
                      r"throwing away|gave up|giving up|squander(?:ed|ing)|"
                      r"coughed up|let slip)\s+(?:a|an|the|their|its)\s+"
                      r"(?:[\w-]+\s+)?$", re.I)


#: A day already past, said beside a result: the result is that day's.
_PAST_DAY = re.compile(
    r"\b(?:yesterday|last night|last week|over the weekend|earlier this week|"
    r"on (?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)|"
    r"(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday) night|"
    r"days? ago|in (?:their|its|the) (?:last|previous) (?:game|meeting))\b", re.I)
_CLAUSES = re.compile(r"[,;:—–]|\b(?:so|and|but|while|then|which|before|"
                      r"after|when)\b", re.I)


#: What starts that is not a game (§941): "Bowl season got under way".
_NOT_A_GAME_STARTS = re.compile(
    r"\b(?:season|postseason|playoffs|tournament|free agency|training camp|"
    r"camp|draft|campaign|transfer window|window|spring training|"
    r"preseason|offseason|festival|construction|work|talks|negotiations|"
    r"investigation|process|search|sale|run|streak|stretch|career|tenure|"
    r"rebuild|slide|skid|tradition|rivalry|party|celebration)\s+(?:has\s+|had\s+|have\s+|is\s+|"
    r"are\s+|was\s+|were\s+)?(?:got|gets|get|gotten|been|now|well|already)?"
    r"\s*$", re.I)


def _under_way(text: str) -> bool:
    """Whether `text` says a game is under way now (§941): not a season or
    a process that got under way ("Bowl season got under way on Tuesday"),
    and not a start on a day already past."""
    for m in _UNDER_WAY.finditer(text):
        before = text[max(0, m.start() - 40):m.start()]
        if _NOT_A_GAME_STARTS.search(before):
            continue
        clause = next((c for c in _CLAUSES.split(text[m.start():]) if c), "")
        if re.search(r"\b(?:got|was|were|had)\s*$", before, re.I) and \
                _PAST_DAY.search(text[m.start():m.start() + len(clause) + 1]) \
                and not (_NOW.search(clause.replace(m.group(0), ""))
                         or _TONIGHT.search(clause)):
            continue
        return True
    return False


def _result_tonight(text: str) -> bool:
    """Whether a result is said as tonight's (S5, §939): a result word and a
    word of tonight in one clause, or a result in a clause that names no
    earlier day. "The Celtics won by thirty-one on Monday, so tonight is a
    second meeting" is Monday's result."""
    if not _TONIGHT.search(text):
        return False
    for clause in _CLAUSES.split(text):
        # "eighteen wins", "a seven-game winning streak" are a record.
        if not any(not (m.group(0).lower() in ("wins", "victory")
                        and _counted(clause, m.start()))
                   for m in _RESULT.finditer(clause)):
            continue
        # "Washington has lost seventeen of its twenty-six games, and tonight
        # it faces..." (§945): a perfect tense is a record, not tonight's
        # result, unless its own clause says tonight.
        if _PERFECT.search(clause) and not _TONIGHT.search(clause):
            continue
        if _TONIGHT.search(clause) or not _PAST_DAY.search(clause):
            return True
    return False


#: A record two people share (§1042): "Zach Ertz is tied with Harold
#: Carmichael at 589 catches". Career counts only, never what a box score or a
#: scoreboard is kept in.
_A_SHARED_RECORD = re.compile(
    rf"^(?P<other>\s+with\s+[^,.;:?!]{{2,60}}?)?\s+(?:at|on)\s+(?:\d{{1,5}}|{_NUM})\s+"
    r"(?:(?:career|all-time|straight|total)\s+)?(?:catches|receptions|sacks|titles|"
    r"championships|majors|medals|poles|podiums|caps)\b", re.I)
_THE_GAME = re.compile(r"\b(?:games?|match(?:es)?|contest|it|score\w*|series|sides|teams|clubs)\b",
                       re.I)


def _shares_a_record(text: str, after: str) -> bool:
    found = _A_SHARED_RECORD.match(after)
    return bool(found) and not (_TONIGHT.search(text) or _THE_GAME.search(text)
                                or _ROSTER_RE.search(found["other"] or ""))


def _standing_in(text: str) -> bool:
    """Whether `text` says where a game stands now: who is ahead or level.
    Not "up to fourth", "down to their third-string", "tied for eighth",
    "in front of a home crowd", "leads the MVP race", a series, or "tied"
    with no score, no game and no side it is tied with (D11, S1.2; "the
    Bills are tied with the Rams" is a game, §259's test)."""
    for m in _STANDING.finditer(text):
        word, after = m.group(0).lower(), text[m.end():]
        if re.search(r"\b(?:up|down)$", word) and re.match(r"\s+to\b", after, re.I):
            continue
        if word.endswith("in front") and re.match(r"\s+of\b", after, re.I):
            continue
        if re.search(r"\btied$", word) and re.match(r"\s+for\b", after, re.I):
            continue
        if word.startswith("lead") and _LEADS_A_SEASON.match(after):
            continue
        if re.search(r"\btied\b", word) and _shares_a_record(
                text, after if word.endswith("tied") else text[m.start() + 4:]):
            continue
        # A table's record (§941): "In the East, Boston leads at eighteen and
        # eight, with Miami second" - never said as now or of a part.
        if (word.startswith("lead") and re.match(
                rf"\s+at\s+(?:{_NUM})\s*(?:wins?\s+)?(?:and|-|–)\s*(?:{_NUM})\b",
                after, re.I)
                and _A_TABLE.search(text) and not (
                    _NOW.search(text) or _TONIGHT.search(text) or _period_matches(text))):
            continue
        if word == "lead" and _A_LEAD_SAID.search(text[:m.start()]):
            # A lead as a thing (S5, §939): a table's ("their lead ... this
            # table", "a point behind Dortmund") or one a finished game's
            # story gave up ("lost at home after surrendering a lead") - never
            # one said as now, never beside a score or a part of a game.
            plain = not (_NOW.search(text) or _TONIGHT.search(text)
                         or _a_live_score(text) or _period_matches(text))
            # Or one a stretch of the season will test (§941): "it will
            # test how far that lead really goes", "five games in sixteen
            # days ... where the lead could be tested".
            ahead = (_WILL.search(text) and _A_STRETCH.search(text)) or \
                _LEAD_TESTED.search(text)
            if plain and (_A_TABLE.search(text) or ahead or (
                    _GAVE_UP.search(text[max(0, m.start() - 30):m.start()])
                    and re.search(r"\b(?:lost|won|beat|drew|fell|went down|"
                                  r"were beaten|was beaten)\b", text, re.I))):
                continue
        if re.search(r"\bseries\b", text[max(0, m.start() - 30):m.end() + 20], re.I):
            continue
        if (re.search(r"\b(?:tied|level)\b", word) and not scores_in(text)
                and not re.match(r"\s+(?:with|against|at)\b", after, re.I)
                and not re.search(r"\b(?:game|match|contest|it|score|"
                                  r"scores|scoreline)\b", text, re.I)):
            continue
        return True
    return False


#: What follows an ordinal and a unit that make it a season's, a draft's or
#: a bracket's, not a game's (D11, S1.2): "the first half of the season",
#: "the second round of the draft", "a first round pick", "a second round
#: series".
_NOT_A_PERIOD_AFTER = re.compile(
    r"^\s*(?:of\s+(?:the|this|that|last|next|his|her|their|its)\s+"
    r"(?:\w+\s+)?(?:season|year|schedule|draft|playoffs|postseason|"
    r"tournament|masters|open|campaign|calendar|decade|century|month|series|"
    r"bracket|championships?|cup)\b"
    r"|(?:-\s*)?(?:picks?|selections?|choices?|series|draft|exit|bye|matchups?)\b)",
    re.I)


#: A sentence about a bracket (S5, §939): its "first round" is a stage of
#: the playoffs, not a part of a game - "the College Football Playoff's
#: first round is now set". A golf round stays a period.
_BRACKET = re.compile(r"\b(?:playoffs?|postseason|bracket|byes?|seeds?|seeded|"
                      r"knockout|draft|round of \d+|sits? out|sat out|winners? of|"
                      r"played yet|is set|matchups?)\b", re.I)


def _period_matches(text: str) -> list:
    """`_PERIOD`'s matches that are a game's part: not one followed by "of
    the season", "pick" or "series" (D11, S1.2)."""
    bracket = _BRACKET.search(text)
    return [m for m in _PERIOD.finditer(text)
            if not (m.group("ord") and _NOT_A_PERIOD_AFTER.match(text[m.end():]))
            and not (bracket and (m.group("unit") or m.group("unit2") or "").lower()
                     == "round")]


def _periods_in(text: str) -> list:
    """`(unit, number)` for each period named; named states have number 0."""
    out = []
    for m in _period_matches(text):
        if m.group("ord"):
            unit = m.group("unit").lower().rstrip("s") if m.group("unit").lower() \
                != "innings" else "inning"
            out.append((unit, _ORDINALS[m.group("ord").lower()]))
        elif m.group("q"):
            out.append(("quarter", int(m.group("q")[1])))
        elif m.group("unit2"):
            out.append((m.group("unit2").lower(), int(m.group("num"))))
        else:
            named = m.group("named").lower().replace("-", "")
            out.append((named, 0))
    return out


def _halves_of(periods: list, term: str) -> list:
    """The half a quarter or a half-time break is in (§952), so a game the
    board puts at halftime, or in its 2nd quarter, has not reached "the
    second half": an episode said "halfway through the second half" over a
    half-time score, and a half is not a quarter, so nothing caught it. A
    game at halftime in a quarters league is also at the end of its 2nd
    quarter. Only what the board's own periods imply; never a new state."""
    out = []
    quarters = term == "quarters" or any(u == "quarter" for u, _n in periods)
    for unit, number in periods:
        if unit == "quarter" and 1 <= number <= 4:
            out.append(("half", 1 if number <= 2 else 2))
        elif unit.replace("-", "").replace(" ", "") == "halftime":
            out.append(("half", 1))
            if quarters:
                out.append(("quarter", 2))
    return [p for p in dict.fromkeys(out) if p not in periods]


def _years_other_than_now(text: str) -> bool:
    """Whether the sentence names a year before this one."""
    this_year = datetime.now(timezone.utc).year
    return any(int(y) < this_year
               for y in re.findall(r"\b((?:19|20)\d\d)\b", text))


def _team_words(team: str, other: str) -> str:
    """A regex alternation of what a script may call one side: its city and
    its nickname ("los|angeles|rams"), less any word the other side shares
    ("New York" names neither the Jets nor the Giants)."""
    mine = {w.lower() for w in re.findall(r"[A-Za-z0-9]+", team or "")}
    theirs = {w.lower() for w in re.findall(r"[A-Za-z0-9]+", other or "")}
    words = sorted(w for w in mine - theirs - {"the", "fc", "sc", "cf"} if len(w) > 1)
    return "|".join(re.escape(w) for w in words)


# --------------------------------------------------------------------------
# What a game's parts are called (§880)
# --------------------------------------------------------------------------
#: The scoreboard's term line, as `balldontlie_scores.TERM_LINE` writes it.
_TERM_FACT = re.compile(r"games are played in (quarters|halves|periods|innings);")
#: Each term's words, singular and plural, and how many parts a game has
#: before overtime or extra innings (a count past it is not this sport's).
_TERM_WORDS = {"quarters": ("quarter", "quarters", 4),
               "halves": ("half", "halves", 2),
               "periods": ("period", "periods", 3),
               "innings": ("inning", "innings", 9)}
#: The words that are wrong for a term. "half" is never one: "the second
#: half" is how a basketball or football game is said too, and "the top half
#: of the ninth" is baseball's.
_WRONG_WORDS = {"quarters": ("period", "periods", "inning", "innings"),
                "halves": ("quarter", "quarters", "period", "periods",
                           "inning", "innings"),
                "periods": ("quarter", "quarters", "inning", "innings", "halves"),
                "innings": ("quarter", "quarters", "period", "periods")}
_COUNTS = {"first": 1, "1st": 1, "opening": 1, "one": 1, "1": 1,
           "second": 2, "2nd": 2, "two": 2, "2": 2,
           "third": 3, "3rd": 3, "three": 3, "3": 3,
           "fourth": 4, "4th": 4, "four": 4, "4": 4,
           "fifth": 5, "5th": 5, "five": 5, "5": 5,
           "sixth": 6, "6th": 6, "six": 6, "6": 6,
           "seventh": 7, "7th": 7, "seven": 7, "7": 7,
           "eighth": 8, "8th": 8, "eight": 8, "8": 8,
           "ninth": 9, "9th": 9, "nine": 9, "9": 9,
           "final": 0, "last": 0}
_CARDINALS = {"one", "two", "three", "four", "five", "six", "seven", "eight",
              "nine", "1", "2", "3", "4", "5", "6", "7", "8", "9"}
_PART = re.compile(
    rf"\b(?P<n>{'|'.join(sorted(_COUNTS, key=len, reverse=True))})(?P<gap>[ -])"
    r"(?P<word>quarters?|periods?|innings?|halves)\b(?!\s+of\b)", re.I)


#: The scoreboard's line for a game one side led at every break
#: (`balldontlie_scores.flow_facts`).
_NEVER_LED = re.compile(
    r"^At the end of every \w+(?: so far)?, (.+?) were ahead; (.+?) did not lead "
    r"at the end of any\.$")
#: A side said to have led for a long stretch: "had led for much of the
#: night", "led most of the game", "led from the first quarter on", "led
#: wire to wire", "in front throughout".
_LED_LONG = re.compile(
    r"\b(?:led|had led|was leading|were leading|had been leading|was ahead|"
    r"were ahead|had been ahead|was in front|were in front|controlled|"
    r"dominated)\b[^.?!]{0,40}?\b(?:much of|most of|for long stretches|all "
    r"(?:night|game|evening|afternoon)|throughout|the whole|wire to wire|from "
    r"start to finish|from the (?:opening|first|start|tip|jump)|for (?:three|"
    r"two) (?:quarters|periods|innings|halves))", re.I)


def _wrong_parts(text: str, term: str) -> list:
    """The matches in `text` that call a game's part by another sport's
    word ("three periods" of an NBA game). Only a part with a count or an
    ordinal before it, and never "a period of" anything."""
    wrong = _WRONG_WORDS.get(term, ())
    return [m for m in _PART.finditer(text) if m.group("word").lower() in wrong]


# --------------------------------------------------------------------------
# A final two wire reports agree on (§880)
# --------------------------------------------------------------------------
#: The packet's label for a wire service, paper of record or primary source
#: (`research.TIER_LABELS["primary"]`); copied, not imported, so this module
#: stays free of research's imports - a test holds the two equal.
WIRE_LABEL = "wire service, paper of record or primary source"
_BLOCK = re.compile(r"^SOURCE \d+\s*$", re.M)
#: A sentence that reports a game as decided. "finished" and "ended" are not
#: here: "the first half ended 61-55" is two reports of a game under way.
_FINAL_WORDS = re.compile(
    r"\b(?:beat|beats|defeated|defeats|topped|edged|held off|outlasted|won|"
    r"final score|went on to win|rout(?:ed)? of|win over|victory over)\b"
    # A score's win or loss with its opponent (§945: "with a 4-2 win at
    # Arsenal"), never the bare noun ("a win at Arsenal would...").
    r"|\b\d+\s*-\s*\d+\s+(?:win|victory|loss|defeat)\s+(?:at|over|against|to|in)\b",
    re.I)


def wire_finals(evidence: str) -> set:
    """The scores at least two wire reports state as a game's result: each
    in a sentence with a result word and no period named, in sources graded
    wire, paper of record or primary, with different titles (one page read
    twice is one report). The owner, 12.12: "let a final stand when two wire
    reports agree" - only where there is no scoreboard (§880)."""
    seen: dict = {}
    if not evidence:
        return set()
    starts = [m.start() for m in _BLOCK.finditer(evidence)]
    for i, start in enumerate(starts):
        block = evidence[start: starts[i + 1] if i + 1 < len(starts) else len(evidence)]
        if f"Source type: {WIRE_LABEL}" not in block:
            continue
        title = re.search(r"^Title:\s*(.*)$", block, re.M)
        name = " ".join((title.group(1) if title else f"#{i}").lower().split())
        body = "\n".join(line for line in block.splitlines()
                         if not re.match(r"(?:SOURCE \d+|Published:|Source type:)", line))
        for sentence in re.split(r"(?<=[.!?])\s+|\n+| - |\u2014", body):
            if not _FINAL_WORDS.search(sentence) or _periods_in(sentence):
                continue
            for pair in scores_in(sentence):
                seen.setdefault(frozenset(pair), set()).add(name)
    return {pair for pair, titles in seen.items() if len(titles) >= 2}


# --------------------------------------------------------------------------
# Reporting owns every other game (D11, S2)
# --------------------------------------------------------------------------
#: The grades whose sources may vouch for a score (SD1: "any grade the packet
#: already accepts" - the three a search result is graded into). The
#: encyclopedia and FAM's archive label themselves "never a current state".
REPORTING_GRADES = ("wire service, paper of record or primary source",
                    "established outlet",
                    "not on FAM's list of known outlets - weigh it accordingly")
_PUBLISHED = re.compile(r"^Published:\s*(?:last revised\s+)?(\d{4}-\d{2}-\d{2})", re.M)
#: A capitalised name a script calls a side by, when it is not a roster team
#: ("Arsenal", "Sinner", "Manchester City").
_PROPER = re.compile(r"\b[A-Z][a-z'’-]+(?:\s+[A-Z][a-z'’-]+)*")
#: Capitalised words that are never a side: a sentence's ordinary first
#: words, days, months and the parts of a game.
_NOT_A_NAME = frozenset("""
    The A An He She It They We You I His Her Its Their Our This That These
    Those In On At By For With From After Before When While As If But And Or
    So Then Now Today Tonight Yesterday Tomorrow Last Next Earlier Later
    Monday Tuesday Wednesday Thursday Friday Saturday Sunday January February
    March April May June July August September October November December
    Game Week Season Half Quarter Period Set Round Inning Final Overtime
    Eastern Western Pacific Central Mountain Time Here There What Who Why How
    Both Neither Each Every One Two Three Four Five Six Seven Eight Nine Ten
    Meanwhile Elsewhere Also However Still Yet Instead Plus Already Only Just
    Despite Although Though Until Since Over Under Even Again Now Afterwards
""".split())
#: A competition is no side (§945, the branch review): "In the Premier
#: League, Arsenal beat Chelsea" made every Premier League sentence that
#: game's.
_A_COMPETITION = frozenset("""
    League Cup Conference Division Championship Championships Series Bowl
    Playoff Playoffs Tournament Open Trophy Shield Final Finals Stage Phase
""".split())
#: Each roster team, by every way a script names it: its full name, its
#: nickname and its city (`live_route.ROSTER`). A city names every team of
#: it ("New York"), so a mention is a set of teams.
_ROSTER_NAMES: dict = {}
for _teams in live_route.ROSTER.values():
    for _full, _ in _teams:
        _parts = _full.split()
        _nick = (" ".join(_parts[-2:]) if _parts[-2] in (
            "Red", "White", "Blue", "Maple", "Golden", "Trail") else _parts[-1])
        _city = _full[: len(_full) - len(_nick)].strip()
        for _name in {_full, _nick, _city} - {""}:
            _ROSTER_NAMES.setdefault(_name, set()).add(_full)
_ROSTER_RE = re.compile(r"\b(?:" + "|".join(
    re.escape(n) for n in sorted(_ROSTER_NAMES, key=len, reverse=True)) + r")\b")


def teams_named(text: str) -> list:
    """`[(start, end, teams)]` for each side `text` names: a roster team by
    its full name, nickname or city (a set of full names), else a
    capitalised name ("Arsenal", "Sinner") as itself, lower-cased."""
    found, taken = [], []
    for m in _ROSTER_RE.finditer(text):
        found.append((m.start(), m.end(), frozenset(_ROSTER_NAMES[m.group(0)])))
        taken.append((m.start(), m.end()))
    for m in _PROPER.finditer(text):
        if any(a < m.end() and m.start() < b for a, b in taken):
            continue
        words = [w for w in m.group(0).split()
                 if re.sub(r"['’]s$", "", w) not in _NOT_A_NAME]
        if not words or any(w in _A_COMPETITION for w in words):
            continue
        found.append((m.start(), m.end(), frozenset({" ".join(words).lower()})))
    return sorted(found, key=lambda t: t[0])


def is_result_score(text: str, start: int, end: int) -> bool:
    """Whether the pair at `text[start:end]` is a game's result, not a
    side's record or label ("the Jets (5-8)", "the 3-2 Dolphins", "the
    Chiefs are 9-4", "the Knicks, 18-7,")."""
    before, after = text[:start], text[end:]
    label = (re.search(r"\(\s*$", before) or re.match(r"^\s*\)", after)
             or (re.search(r",\s*$", before) and re.match(r"^\s*[,.;]", after))
             or (re.search(r"\bthe\s*$", before, re.I) and re.match(r"^\s+[A-Z]", after))
             or re.search(r"\b(?:are|is|was|were|improved to|fell to|dropped to|"
                          r"moved to|sits? at|stands? at)\s*$", before, re.I))
    return bool(_FINAL_WORDS.search(text)) and not label


def _pair_teams(text: str, start: int, end: int, named: list) -> frozenset:
    """Whose a pair is: a record or label ("the Jets (5-8)", "the 3-2
    Dolphins", "the Chiefs are 9-4") is the nearest side's alone; a result's
    score ("Kansas City beat Denver 27-20") is every side the sentence names.
    So the evidence's Dolphins record never vouches for the Jets."""
    if not named:
        return frozenset()
    if is_result_score(text, start, end):
        out = set()
        for _a, _b, teams in named:
            out |= teams
        return frozenset(out)
    nearest = min(named, key=lambda t: min(abs(t[0] - end), abs(t[1] - start)))
    return nearest[2]


def _all_teams(named: list) -> frozenset:
    out = set()
    for _a, _b, teams in named:
        out |= teams
    return frozenset(out)


#: A score inside a game, not its result (S2.3, SD5): "led 10-7 at the
#: half", "made it 21-10", "cut it to three".
_IN_GAME = re.compile(
    r"\b(?:made it|making it|led|trailed|leading|trailing|cut it to|cut the "
    r"(?:lead|deficit) to|pulled within|went up|tied it|at the half|half-?time|"
    r"at the break|going into)\b", re.I)


#: Where a source's sentence turns to another game (§945): ", and", ";",
#: ", while", ", but".
_SOURCE_CLAUSE = re.compile(r";\s*|,\s+(?=(?:and|while|but|whereas|as)\b)", re.I)
#: Words that make two names a game's sides (§945).
_A_FIXTURE = re.compile(r"\b(?:hosts?|hosted|faces?|faced|plays?|played|visits?|"
                        r"visited|against|vs\.?|versus|meets?|met|takes? on|took on|"
                        r"drew with|draws? with|lost to|loses to|fell to)\b", re.I)
#: A sentence that looks ahead, so no game in it is decided (§945).
_AHEAD = re.compile(r"\b(?:heading into|ahead of|going into|will|would|could|"
                    r"set to|upcoming|preview|before (?:their|the|its|his|her|"
                    r"this|next) \w*\s*(?:game|match|meeting|showdown))\b", re.I)


class Reporting:
    """What the evidence says, per source, for the score check (D11, S2):
    each dated source's pairs with whose they are, and the games it reports
    as over. Read once from `plan.evidence`, as `wire_finals` is."""

    def __init__(self, evidence: str) -> None:
        #: `(pair, teams)` a dated source of an accepted grade states.
        self.pairs: list = []
        #: `teams` of each game a dated source reports as decided.
        self.finished: list = []
        #: `(pair, teams)` of every pair a dated source states, with every
        #: side its sentence names: a season record's (§942).
        self.records: list = []
        #: Every name a source gives as a side of a game (§945): "Liverpool
        #: host Everton" - a sentence naming one is that game's, never the
        #: game before it (`ScoreGuard._reported_over`).
        self.sides: set = set()
        if not evidence:
            return
        starts = [m.start() for m in _BLOCK.finditer(evidence)]
        for i, start in enumerate(starts):
            block = evidence[start: starts[i + 1] if i + 1 < len(starts) else len(evidence)]
            if not any(f"Source type: {g}" in block for g in REPORTING_GRADES):
                continue
            if not _PUBLISHED.search(block):
                continue    # never from an undated source (S2.1)
            body = "\n".join(line for line in block.splitlines() if not re.match(
                r"(?:SOURCE \d+|Title:|Published:|Source type:|Key evidence:)", line))
            for whole in re.split(r"(?<=[.!?])\s+|\n+", body):
                # Each clause its own (§945, the branch review): "Arsenal beat
                # Chelsea 2-1 on Saturday, and Liverpool host Everton" gives
                # 2-1 to Arsenal and Chelsea, never to Liverpool and Everton.
                for sentence in _SOURCE_CLAUSE.split(whole):
                    named = teams_named(sentence)
                    if len(named) > 1 and (_FINAL_WORDS.search(sentence)
                                           or _A_FIXTURE.search(sentence)):
                        self.sides |= _all_teams(named)
                    for pair, a, b in scores_at(sentence):
                        teams = _pair_teams(sentence, a, b, named)
                        if teams:
                            self.pairs.append((frozenset(pair), teams))
                        self.records.append((frozenset(pair), _all_teams(named)))
                    # A game reported as decided (S2.2): a result word, no
                    # period named, nothing said as now - §880's test for a
                    # final, without its two sources (SD2).
                    # Won in overtime is still won (§943).
                    extra = [p for p in _periods_in(sentence)
                             if p[0] not in ("overtime", "extra time")]
                    # Never a perfect tense or a look ahead (§945): "have won
                    # four straight heading into Sunday's game" is no result.
                    if (named and _FINAL_WORDS.search(sentence)
                            and not extra and not _NOW.search(sentence)
                            and not _PERFECT.search(sentence)
                            and not _AHEAD.search(whole)):
                        self.finished.append(_all_teams(named))

    def vouches(self, pair, teams) -> bool:
        """Whether a dated source states `pair` for one of `teams`."""
        pair = frozenset(pair)
        return bool(teams) and any(p == pair and _meets(teams, t) for p, t in self.pairs)

    def vouches_record(self, pair, groups) -> bool:
        """Whether a dated source states `pair` as a record of a team in
        every one of `groups`, or, with no group, at all (§942): "He had gone
        21-5" names nobody a check could hold it to."""
        pair = frozenset(pair)
        return any(p == pair and all(_meets(g, t) for g in groups)
                   for p, t in self.records)

    def over_any(self, groups) -> bool:
        """Whether a dated source reports a game of any one of `groups` as
        decided: a sentence that names its players ("Raya saved Mbappé's
        shot") names whichever of them a report does (§943)."""
        return any(_meets(g, f) for g in groups if g for f in self.finished)

    def over(self, groups) -> bool:
        """Whether a dated source reports a game of every side in `groups`
        (each the set of teams one mention could be) as decided (S2.2)."""
        groups = [g for g in groups if g]
        return bool(groups) and any(all(_meets(g, f) for g in groups)
                                    for f in self.finished)


def reported_finished(plan) -> bool:
    """Whether, with no scoreboard, the dated reporting states the game asked
    about as decided (D11, S4.2), and the question says nothing of tonight or
    now: the writer may then tell its result, as that day's. The same test
    the check applies to a period (`Reporting.over`, S2.2), so the writer is
    told what the check will let through. Sports only; never with a
    scoreboard that answered, which owns the game."""
    live = getattr(plan, "live", None)
    brief = getattr(plan, "brief", None)
    if live is None or str(getattr(live, "domain", "")) != "sports" \
            or getattr(live, "outcome", "") == live_facts.FACTS:
        return False
    query = str(getattr(plan, "query", "") or "")
    subject = str(getattr(brief, "subject", "") or "")
    if (_NOW.search(query) or _TONIGHT.search(query)
            or re.search(r"\b(?:live|so far|score now|winning)\b", query, re.I)):
        return False
    asked = f"{query} {subject}"
    groups = [frozenset(_ROSTER_NAMES[m.group(0)])
              for m in _ROSTER_RE.finditer(asked.title())]
    if not groups:
        groups = [t for _a, _b, t in teams_named(subject)]
    evidence = str(getattr(plan, "evidence", "") or "")
    return bool(groups) and bool(evidence) and Reporting(evidence).over(groups)


#: A season's record, not a game's score (§942): "went 12-1", "finished
#: 6-6 this season", "a 6-6 record", "are now 12-1 and the No. 4 seed".
_RECORD_BEFORE = re.compile(
    r"\b(?:went|gone|go|goes|going|finished|finish|finishes|record of|"
    r"improved to|improves to|fell to|falls to|dropped to|drops to|moved to|"
    r"moves to|evened (?:its|their) record at)\s*$", re.I)
_RECORD_AFTER = re.compile(
    r"^\s*(?:records?\b|on the (?:season|year)\b|this (?:season|year)\b|"
    r"overall\b|in conference\b|in (?:league|conference|division) play\b|"
    r"at home\b|on the road\b|in (?:\w+|\d+) (?:years|seasons)\b|"
    r"over (?:\w+|\d+) (?:years|seasons)\b|(?:,\s*)?and (?:the )?(?:no\.|number) "
    r"\w+ seed\b|(?:,\s*)?good for\b)", re.I)


#: A record under a coach (§945): "Under Pettine, Dallas is 1-2 and has
#: allowed 35 points a game" - the sentence opens on whose stretch it is.
_UNDER_A_COACH = re.compile(r"^(?:Under|Since)\s+[A-Z][\w'’-]+(?:\s+[A-Z][\w'’-]+)*"
                            r"(?:\s+took over)?,")
_IS_RECORD = re.compile(r"\b(?:is|are|was|were|sits?|stands?|stood)\s*$", re.I)


def _record_at(text: str, start: int, end: int) -> bool:
    """Whether the pair at `text[start:end]` is said as a season's record."""
    return bool(_RECORD_BEFORE.search(text[:start]) or _RECORD_AFTER.match(text[end:])
                or (_UNDER_A_COACH.match(text) and _IS_RECORD.search(text[:start])))


def _meets(group, teams) -> bool:
    """Whether one mention's teams are among `teams`: the same roster team,
    or a name said in part ("Sinner" of "Jannik Sinner")."""
    if group & teams:
        return True
    return any(" " not in g and g in t.split() for g in group for t in teams
               if " " in t)


#: Words that lead into a score and go with it: "by a score of", "by".
_SCORE_LEAD = re.compile(r"(?:,?\s*\bby(?:\s+a\s+score\s+of)?|,?\s*\bat)\s*$", re.I)
#: Words that lead into a period and go with it: "early in the", "at".
_PERIOD_LEAD = re.compile(
    # "just before", "right after", "shortly before" (§943: "made it four
    # just before halftime" was cut to "made it four just.").
    r"(?:,?\s*(?:\b(?:early|late|midway|deep|just|right|shortly|soon|moments|"
    r"seconds|minutes|well)\s+)?(?:\b(?:in|into|during|at|"
    r"through|midway through|by|before|after|until|to start|to open|to end|"
    r"at the start of|at the end of|at the half of|going into)\s+)?"
    r"(?:\bthe\s+)?)$", re.I)
#: The fewest words a mended sentence keeps (§903): fewer is a fragment.
MENDED_LEAST = 5
#: A period phrase is cut only after a preposition (§903, the first paid
#: eval): "won the fourth quarter 33-18" cut to "won" said the game was won,
#: and "when the fourth quarter began" cut to "when began" was no sentence.
_PERIOD_PREP = re.compile(
    r"\b(?:in|into|during|at|through|by|before|after|until|of|to start|"
    r"to open|to end|going into)\s+(?:the\s+)?$", re.I)
#: Time left in a period: "five minutes left in the third quarter" cut to
#: "five minutes left" puts the moment at the end of the game.
_TIME_LEFT = re.compile(r"\b(?:left|remaining|to go|to play)\s*,?\s*$", re.I)
#: A score that is what a side led or trailed by: "Los Angeles led 118-113"
#: cut to "Los Angeles led" says nothing a listener can place.
_LED_BY = re.compile(
    r"\b(?:led|leads|lead|leading|trailed|trails|trail(?!\s+blazers?\b)|trailing|tied|up|down|"
    r"ahead|behind)\s*$", re.I)


#: A noun that is a count of something: taking the number in front of it
#: out leaves "he is points ahead" (§914), which no listener can use.
_COUNTED = re.compile(
    r"^\s*(?:points?|pts|goals?|runs?|strokes?|shots?|seconds?|minutes?|"
    r"laps?|yards?|places?|spots?|positions?|tries|wickets?|hundredths|"
    r"tenths)\b", re.I)
#: Not a count: "a 120-119 win" is the score of a result and mends to "a
#: win" (§903), so result words are left off `_COUNTED`.


#: Where a score can be cut out and leave a sentence (D11, S1.1). After a
#: result word and what it governs: "won 31-10", "beat the Packers 31-24".
_RESULT_BEFORE = re.compile(
    r"\b(?:won|wins?|beat|beats|beating|defeated|defeats|topped|edged|held off|"
    r"outlasted|lost|loses|losing|fell to|falls? to|routed|blanked|downed|"
    r"went on to win)"
    r"(?:\s+(?!(?:and|but|or|then|after|before|when|while|as|because)\b)"
    r"[A-Za-z][\w.'’-]*){0,6}\s*$", re.I)
#: ... or before one, as its size: "a 31-10 win over Miami".
_RESULT_AFTER = re.compile(
    r"^\s*(?:win|wins|victory|victories|loss|losses|defeat|rout|triumph|"
    r"decision|upset|thriller|shutout)\b", re.I)
#: ... or as a label before a team: "the 3-2 Dolphins".
_LABEL_BEFORE = re.compile(r"\bthe\s*$", re.I)
_TEAM_AFTER = re.compile(r"^\s+[A-Z]")
#: ... or set off by commas after a team: "the Knicks, 18-7, host", "over
#: Czechia, four to three."
_TEAM_COMMA_BEFORE = re.compile(r"\b[A-Z][\w.'’-]*\s*,\s*$")
_COMMA_OR_END_AFTER = re.compile(r"^\s*(?:,|[.!?…]|$)")
#: Words after a period phrase that make it part of something else: "the
#: first half of the season", "a second round pick", "a first round series".
#: Cut there, what is left is not a sentence ("struggled badly of the season").
_PERIOD_BELONGS = re.compile(
    r"^\s*(?:of|pick|picks|selection|choice|draft|series|exit|matchup|"
    r"appearance|berth|bye|sweep|upset|loss|win|game|games|leader|leaders|"
    # What the period did (§1042): "never led after the second half began" was
    # spoken as "never led began".
    r"began|begins|starts|started|opened|opens|ended|ends|closed|closes)\b",
    re.I)
#: A word a clause cannot end on, or stand before "and" with nothing between:
#: "that made it.", "The Chiefs are and hold", "The Bills come in, the Rams."
_DANGLING = re.compile(
    r"\b(?:it|at|to|in|into|of|by|for|from|with|than|the|a|an|and|or|but|"
    r"is|are|was|were|be|been|am|made|make|makes|come|comes|came|managed|"
    r"put|puts|leaves|left)\s*$", re.I)
_SEAM_END = re.compile(r"^\s*(?:[,.;:!?…)]|$|(?:and|but|or)\b)", re.I)
#: A word that needs what was cut, whatever follows the cut (S5's second
#: run, §941): "Cleveland fell to 10-16 in that same game" was spoken as
#: "Cleveland fell to in that same game". An article is not one: "a 24-17
#: win" is "a win".
_NEEDS_OBJECT = re.compile(
    r"\b(?:it|at|to|in|into|of|by|for|from|with|than|is|are|was|were|be|"
    r"been|am|made|make|makes|come|comes|came|managed|put|puts|leaves|left|"
    r"sit|sits|stand|stands|improved|improves|moved|moves|dropped|drops)\s*$",
    re.I)


def _score_place(text: str, start: int, end: int) -> Optional[int]:
    """Where the cut for the score at `text[start:end]` begins, or None when
    no cut there leaves a sentence (D11, S1.1): after a result word, as a
    result's size or a team's label, or set off by commas after a team.
    Anywhere else - after "are", "is", "made it", "come in", "at" - the
    sentence is not repaired."""
    before, after = text[:start], text[end:]
    lead = _SCORE_LEAD.search(before)
    head = before[:lead.start()] if lead else before
    if lead is None and _LED_BY.search(before):
        return None          # what a side led by: no sentence is left
    if lead is not None and re.search(r"\bat\s*$", lead.group(0), re.I):
        return None          # "tied at 14-14", "level at 2-2": the claim itself
    if _RESULT_BEFORE.search(head):
        return lead.start() if lead else start
    if lead is not None:
        return None
    if re.search(r"\b(?:a|an)\s*$", before, re.I) and _RESULT_AFTER.match(after):
        return start
    if _LABEL_BEFORE.search(before) and _TEAM_AFTER.match(after):
        return start
    comma = _TEAM_COMMA_BEFORE.search(before)
    if comma and _COMMA_OR_END_AFTER.match(after):
        return before.rindex(",")
    return None


def _pair_at(match: "re.Match") -> Optional[frozenset]:
    a, b = _value(match.group(1)), _value(match.group(3))
    return None if a is None or b is None else frozenset((a, b))


#: ", fifteen of them" before a period phrase (§943).
_A_SHARE = re.compile(rf",\s*(?:{_NUM}|all|most|half|many)\s+of\s+(?:them|those|"
                      r"his|her|their|its)(?:\s+[\w-]+)?\s*$", re.I)


def without_claims(sentence: str, keep=()) -> str:
    """`sentence` with every unvouched score and every period phrase taken
    out, with the words that lead into them ("by", "early in the"), or ""
    when what is left would not be a sentence (§903, D11 S1.1).

    `keep` is the pairs the scoreboard vouches for: they stay (D11, F2 -
    "The Bills come in 4-1, the Rams 3-2" lost the Bills' true record with
    the Rams' unchecked one). A score is cut only where a sentence is left
    (`_score_place`); a period phrase only when the words after it are not
    part of it ("of the season"); and the result is refused when it opens
    on what was cut, keeps under `MENDED_LEAST` words, or leaves a clause
    ending on a word that needs one after it ("that made it.")."""
    text = " ".join(str(sentence or "").split())
    if not text:
        return ""
    keep = {frozenset(p) for p in keep}
    spans = []
    for m in _SCORE.finditer(text):
        if not scores_in(text[m.start():m.end()] + text[m.end():][:40]):
            continue
        if _pair_at(m) in keep:
            continue
        place = _score_place(text, m.start(), m.end())
        if place is None:
            return ""
        end = m.end()
        if text[place:place + 1] == ",":
            # Set off by commas: both go. "the Knicks, 18-7, host" ->
            # "the Knicks host".
            trailing = re.match(r"\s*,", text[end:])
            if trailing:
                end += trailing.end()
        spans.append((place, end))
    for m in _period_matches(text):
        before = text[:m.start()]
        if not _PERIOD_PREP.search(before):
            return ""    # the period is what the sentence is about
        if _PERIOD_BELONGS.match(text[m.end():]):
            return ""    # "in the first half of the season": no cut leaves one
        lead = _PERIOD_LEAD.search(before)
        start = lead.start() if lead and lead.group(0).strip() else m.start()
        if _TIME_LEFT.search(text[:start]):
            return ""    # time left in that period, not in the game
        end = m.end()
        # A share of a total said for the period goes with it (§943):
        # "scored twenty-two, fifteen of them in the fourth quarter" is not
        # "scored twenty-two, fifteen of them".
        share = _A_SHARE.search(text[:start])
        if share:
            start = share.start()
        # "in the first half alone" is not "seven times alone".
        alone = re.match(r"\s+alone\b", text[end:], re.I)
        if alone:
            end += alone.end()
        spans.append((start, end))
    if not spans:
        return ""
    spans.sort()
    if spans[0][0] <= 0:
        return ""        # the sentence opened on it: no sentence is left
    if any(_COUNTED.match(text[end:]) for _, end in spans):
        return ""        # "is points ahead": what was counted lost its number
    out, at = [], 0
    for start, end in spans:
        if start < at:
            start = at
        out.append(text[at:start])
        # The seam: what is left before the cut, then what follows it.
        if _DANGLING.search(text[:start]) and _SEAM_END.match(text[end:]):
            return ""    # "that made it.", "The Chiefs are and hold"
        if _NEEDS_OBJECT.search(text[:start]):
            return ""    # "fell to in that same game"
        at = max(at, end)
    out.append(text[at:])
    fixed = "".join(out)
    if re.search(r",\s*,", fixed):
        return ""
    fixed = re.sub(r"\s+([,.;:!?])", r"\1", fixed)
    fixed = re.sub(r",\s*([.;:!?])", r"\1", fixed)
    fixed = re.sub(r"\b(a|an)\s+(an?)\b", r"\2", fixed, flags=re.I)
    fixed = " ".join(fixed.split()).strip(" ,;")
    if not re.search(r"[.!?…][\"'’”)\]]*$", fixed):
        fixed += "."
    # "a  win" when the score sat between them: "an 8-2 win" -> "a win".
    fixed = re.sub(r"\ban\s+(?=[bcdfghjklmnpqrstvwxyz])", "a ", fixed, flags=re.I)
    if len(re.findall(r"[A-Za-z0-9']+", fixed)) < MENDED_LEAST:
        return ""
    return fixed


#: Every major-league team's nickname, as a script says it ("the Chiefs",
#: "the Red Sox"), from `live_route.ROSTER` (D11, S1.3): how a sentence is
#: known to name a team that is not on the scoreboard. A player's name is
#: never one, so "Josh Allen" does not take a sentence off its game.
_NICKNAMES = sorted({
    " ".join(name.split()[-2:]) if name.split()[-2] in (
        "Red", "White", "Blue", "Maple", "Golden", "Trail", "Red") else name.split()[-1]
    for teams in live_route.ROSTER.values() for name, _ in teams}, key=len, reverse=True)
#: The scoreboard's sentences that name its sides: a final, a lead, a level
#: game, one not started (`balldontlie_scores.game_facts`, `_final_said`).
_SIDES_IN_FACT = re.compile(
    r"^(?P<a>.+?) (?:beat|lead) (?P<b>.+?) \S+ to \S+"
    r"|^(?P<c>.+?) and (?P<d>.+?) (?:are level at|drew|have not started|play)\b")


def _sides_of(facts) -> Optional[list]:
    """The scoreboard's sides, as `_team_words` alternations, or None when
    it has none a sentence can name (a race, a card): then every sentence
    is its own, as before S1.3."""
    entity = getattr(facts, "entity", None)
    eid = str(getattr(entity, "id", "") or "")
    label = str(getattr(entity, "label", "") or "")
    pairs = []
    if ":game:" in eid and " at " in label:
        away, home = label.split(" at ", 1)
        pairs.append((away, home))
    elif ":race:" in eid or ":event:" in eid or ":card:" in eid:
        return None
    else:
        for sentence in list(getattr(facts, "facts", []) or []):
            if is_line(sentence):
                continue
            m = _SIDES_IN_FACT.match(sentence)
            if m:
                pairs.append((m.group("a") or m.group("c"), m.group("b") or m.group("d")))
    sides = []
    for a, b in pairs:
        for words in (_team_words(a, b), _team_words(b, a)):
            if words and words not in sides:
                sides.append(words)
    return sides or None


# --------------------------------------------------------------------------
# The scoreboard's own game, however it is said (D11, S3)
# --------------------------------------------------------------------------
#: One number said alone: a side's score written as "Rams 27, Bills 20",
#: "scored 31 points and Buffalo managed 10", "thirty-one, ten" (S3.1).
_SINGLE = re.compile(rf"(?<![\w.:#$/-])({_NUM})(?![\w%]|[.:]\d|\s*(?:-|–|—)\s*\w)", re.I)
#: Only a number that ends a clause, or is a side's points, goals or runs,
#: is a score said alone: never "5 straight", "3 touchdowns", "300 yards".
_SINGLE_ENDS = re.compile(
    r"^\s*(?:(?:points?|pts\b|goals?|runs?)\b)?\s*(?:[,.;:!?…)]|—|–|$|"
    r"\b(?:and|but|while|as|with|in (?:the|a|their|its) (?:win|loss|victory|defeat)\b))",
    re.I)
#: Before a number that is not a score: a margin, a rank, a week, a pick,
#: a count of something named before it.
_NOT_A_SINGLE_BEFORE = re.compile(
    rf"(?:\b(?:by|no\.?|number|week|game|games|round|pick|picks|jersey|top|"
    rf"bottom|of|than|over|under|within|aged?|chapter|day|hole|lap|stage|seed|"
    rf"seeded|ranked|rank|times|out|last|first|{_MONTHS})|#|\$)\s*$", re.I)
#: A sentence that says how the game ended: with one side named, its numbers
#: are the result (S3.1).
_ENDED = re.compile(
    r"\b(?:final|finished|ended|ends|end|won|wins|beat|beats|lost|loses|"
    r"fell|defeated|victory|win|loss|defeat|managed|put up|held to|scored|"
    r"outscored|result)\b", re.I)

#: A record said as "10 and 3": never two scores (S3.1).
_RECORD = re.compile(
    rf"\b(?:improved?|improves|moved?|moves|fell|falls|dropped|drops|evened|"
    rf"evens|are|is|now|sits?|stands?|at|record of|went|go|goes)\s+(?:to\s+)?"
    rf"(?:{_NUM})\s*(?:and|-|–)\s*(?:{_NUM})\b", re.I)
#: A win or a loss said of the side before it (S3.2). A verb: the side
#: named before it, in the same clause, is its subject. A noun: only the
#: side said right before it ("Buffalo's win", "a Rams loss").
_WIN_VERB = re.compile(
    r"\b(?:won|wins|survived|prevailed|went on to win)\b"
    r"|\b(?:came|walked|got|escaped) away with (?:the|a|an) (?:[\w-]+\s+)?"
    r"(?:win|victory)\b"
    r"|\btook (?:the|a|an) (?:[\w-]+\s+)?(?:win|victory|decision)\b", re.I)
_WIN_NOUN = re.compile(r"\b(?:win|victory|triumph)\b", re.I)
#: A win said with its loser after it: the object decides.
_BEAT_SAID = re.compile(
    r"\b(?:beat|beats|defeated|defeats|topped|edged|held off|outlasted|"
    r"got past|routed|blanked|knocked off|downed|rallied past)\b", re.I)
_LOSS_VERB = re.compile(
    r"\b(?:lost|loses)\b|\b(?:fell|falls) to\b|\bwent down\b"
    r"|\bdropped (?:the|a|an) (?:[\w-]+\s+)?(?:game|contest|matchup|decision)\b"
    r"|\b(?:were|was|got) (?:beaten|defeated|edged|routed|blanked|topped)\b",
    re.I)
_LOSS_NOUN = re.compile(r"\b(?:loss|defeat)\b(?!\s+(?:of|column))", re.I)
#: What "won"/"lost" govern when it is not this game: "won the toss", "lost
#: the ball", "won five straight", "fell to 3-4", "lost his helmet".
_GAME_LIKE = re.compile(r"^(?:game|matchup|contest|match|showdown|rematch|"
                        r"meeting|road game|home game|opener|finale|it)\b", re.I)
_DETERMINER = re.compile(r"^\s+(?:the|a|an|its|their|his|her|another|"
                         r"every|each)\s+([\w-]+(?:\s+[\w-]+)?)", re.I)
_A_STREAK = re.compile(
    rf"^\s+(?:\d+|{_WORD_NUM})(?:\s*(?:-|–|to)\s*(?:\d+|{_WORD_NUM}))?"
    r"(?:\s+(?:straight|in a row|of|games|times|consecutive|matches|"
    r"starts|points?|yards?)\b|\s*$|[,.;]?\s*(?:on the season|this season|"
    r"overall))", re.I)


#: A side said not to have lost, or won, and nothing else (§1042): "The Celtics
#: have not lost since Nov. 29", after a win, was removed as saying they lost.
#: The whole sentence, word for word: a side's name, the present perfect, a time.
#: Anything more can be the result itself - "The Bulls beat a team that has not
#: lost since November", "... this season apart from last night".
_MONTH = (r"(?:Jan(?:uary|\.)?|Feb(?:ruary|\.)?|Mar(?:ch|\.)?|Apr(?:il|\.)?|May|June?|July?|"
          r"Aug(?:ust|\.)?|Sept?(?:ember|\.)?|Oct(?:ober|\.)?|Nov(?:ember|\.)?|Dec(?:ember|\.)?)")
_DENIED = re.compile(
    r"^[\"'“‘(]*(?:The )?(?P<side>[A-Z][\w.'’]*(?: [A-Z\d][\w.'’]*){0,3}) "
    r"(?:(?:has|have) (?:still )?not|hasn['’]t|haven['’]t) (?:won|lost)"
    r"(?: a (?:single )?game)?(?: (?:at home|on the road|there|here))?"
    rf"(?: since(?: (?:last season|\d{{4}}|{_MONTH}(?: \d{{1,2}})?(?:,? \d{{4}})?)"
    r"(?: (?:at|in) [A-Z][\w.'’]*(?: [A-Z][\w.'’]*){0,2})?)?"
    r"| (?:all|this) (?:month|season|year)"
    rf"| in {_MONTH}| in (?:a|[a-z]+|\d+) (?:weeks?|months?|years?))?"
    r"[.!]?[\"'”’)]*$")


def _only_denied(text: str) -> bool:
    """Whether the sentence says a side has not lost, or not won, and no more."""
    found = _DENIED.match(" ".join(text.split()))
    return bool(found) and len(teams_named(found["side"])) == 1


def _governs_a_game(after: str, verb: str) -> bool:
    """Whether "won"/"lost"/"fell to" is said of a game, from what follows
    it: not "the toss", "the turnover battle", "five straight", "to 3-4"."""
    if _A_STREAK.match(after):
        return False
    m = _DETERMINER.match(after)
    if m and not _GAME_LIKE.match(m.group(1)):
        return False
    if verb.lower().startswith(("fell", "falls")) and re.match(
            r"^\s+(?:the\s+)?(?:ground|turf|floor|bottom|last|third|fourth|"
            r"second|fifth|\d)", after, re.I):
        return False
    return True


#: A clause boundary a subject is not read across.
_CLAUSE = re.compile(r"[;:]|,\s+(?:but|while|and|as|after|before|when)\b"
                     r"|\b(?:but|while|whereas|after|before|although|though)\b",
                     re.I)


#: A number before "wins", "losses", "victories": a record or a count, not a
#: result (S5's second run, §941) - "the Eagles at four wins and nine
#: losses" was read as the Eagles winning.
_COUNT_BEFORE = re.compile(rf"(?:\b(?:{_NUM})|\d)(?:\s*-\s*|\s+)(?:[\w-]+\s+)?$", re.I)


def _counted(text: str, start: int) -> bool:
    """Whether the word at `start` is a counted noun: "four wins"."""
    return bool(_COUNT_BEFORE.search(text[:start]))


def _scored(sentences) -> list:
    """Each side's score from the scoreboard's first sentence, as
    `(words, score)` - its `_team_words` and its number - or [] (S3.1)."""
    for sentence in list(sentences)[:1]:
        m = re.match(r"(.+?) (?:beat|lead) (.+?) (\d+) to (\d+)\.$", sentence)
        if m:
            return [(_team_words(m.group(1), m.group(2)), int(m.group(3))),
                    (_team_words(m.group(2), m.group(1)), int(m.group(4)))]
        m = re.match(r"(.+?) and (.+?) are level at (\d+) ", sentence)
        if m:
            return [(_team_words(m.group(1), m.group(2)), int(m.group(3))),
                    (_team_words(m.group(2), m.group(1)), int(m.group(3)))]
    return []


#: What a decision is about, from `why_not`'s own words (D11, S0.1): the
#: class `tools/score_check_report.py` counts by. First match wins.
REASON_CLASSES = (
    ("score", re.compile(r"^score ")),
    ("period", re.compile(r"\bnames (?:a|the current) period|says it is the |"
                          r"names a \w+ the game has not|names overtime")),
    ("under way", re.compile(r"under way")),
    ("result", re.compile(r"result|side won|side lost")),
    ("level", re.compile(r"\blevel\b")),
    ("who is ahead", re.compile(r"who is ahead|side leads|side trails")),
    ("led long", re.compile(r"led for a long stretch")),
    ("part word", re.compile(r"calls a part of the game|another sport")),
)


def reason_class(why: str) -> str:
    """The class of a `why_not` reason, or "other"."""
    for name, pattern in REASON_CLASSES:
        if pattern.search(why or ""):
            return name
    return "other"


#: The scoreboard's lookup outcome as the report groups it (D11, S0.2).
BOARD_GROUPS = {live_facts.FACTS: "facts", "none": "none",
                live_facts.NOT_CONFIGURED: "none",
                live_facts.PROVIDER_FAILED: "failed", live_facts.TIMEOUT: "failed",
                live_facts.STALE: "failed",
                live_facts.NO_ENTITY: "no entity", live_facts.NO_FACTS: "no entity"}


class ScoreGuard:
    """One per episode, beside `OpeningGuard` in `_ScriptReader`.

    Active only on a sports question (`brief.live_domain == "sports"`, or a
    sports scoreboard on the plan): everywhere else a pair of numbers is not
    a scoreboard's business."""

    def __init__(self, plan) -> None:
        brief = getattr(plan, "brief", None)
        live = getattr(plan, "live", None)
        domain = str(getattr(brief, "live_domain", "") or "")
        live_domain = str(getattr(live, "domain", "") or "")
        self.active = domain == "sports" or live_domain == "sports"
        self.dropped: list = []
        #: Every sentence the check touched, as a record (D11, S0.1): what
        #: it was, why, what became of it, against which scoreboard. On the
        #: quality row (`measures["score_check"]`), read by
        #: `tools/score_check_report.py`.
        self.decisions: list = []
        #: The lookup's outcome ("none" when nothing was asked) and the
        #: league its entity is in, for each decision.
        self.board = str(getattr(live, "outcome", "") or "none") \
            if live is not None else "none"
        entity = getattr(getattr(live, "facts", None), "entity", None)
        self.league = (str(getattr(entity, "id", "") or "").split(":")[0]
                       if entity is not None else "")
        #: Sentences spoken with only a score or a period taken out (§903),
        #: as "why: was -> now".
        self.mended: list = []
        self.spoken = 0

        facts = None
        if (live is not None and getattr(live, "outcome", "") == live_facts.FACTS
                and live_domain == "sports"):
            facts = getattr(live, "facts", None)
        #: What the scoreboard established. `unknown` covers every way of not
        #: having one: no provider, a refusal, a timeout, a stuck feed.
        self.status = (facts.status if facts is not None else live_facts.UNKNOWN)
        sentences = list(getattr(facts, "facts", []) or []) if facts else []
        #: Whose sentence is it (D11, S1.3): the scoreboard's sides, as
        #: `_team_words`; None when every sentence is the scoreboard's (a
        #: race, a card, a board whose sides it cannot read); [] with no
        #: scoreboard, when no sentence is.
        self.sides: Optional[list] = _sides_of(facts) if facts is not None else []
        #: One game on the board, not a league's results: a sentence naming
        #: no team at all is then about it.
        #: The same sides as roster teams, so "Buffalo" is the Bills' side
        #: whichever of its names the board used.
        self.side_teams = frozenset(
            t for w in "|".join(self.sides or []).split("|")
            for t in _ROSTER_NAMES.get(w.title(), ()))
        eid = str(getattr(getattr(facts, "entity", None), "id", "") or "")
        self.one_game = bool(self.sides) and (
            ":game:" in eid or (not eid and len(self.sides) == 2))
        self.allowed = _pairs_in_facts(s for s in sentences if not is_line(s))
        self.allowed |= _report_pairs(s for s in sentences if is_line(s))
        #: What the evidence reports (D11, S2), and the teams the question
        #: is about - whose a score is when a sentence names none.
        self._evidence = (str(getattr(plan, "evidence", "") or "")
                          if self.active else "")
        self._reporting: Optional[Reporting] = None
        #: The teams named by the last sentence that named any (§943, the
        #: owner's "Fix all as recommended"): a sentence that names none is
        #: about them - "The comeback came in the second half" after one
        #: about the Spurs. Set as each sentence is decided, in order.
        self._context: list = []
        #: The question asks about tonight or now (§945): no report then
        #: makes a period or a lead history (`_reported_over`).
        query = str(getattr(plan, "query", "") or "")
        self._asked_now = bool(
            _NOW.search(query) or _TONIGHT.search(query)
            or re.search(r"\b(?:live|so far|score now|winning)\b", query, re.I))
        asked = " ".join(str(x or "") for x in (
            getattr(plan, "query", ""), getattr(brief, "subject", "")))
        self.subject = frozenset(t for m in _ROSTER_RE.finditer(asked.title())
                                 for t in _ROSTER_NAMES[m.group(0)])
        #: The finals two wire reports agree on, said when there is no
        #: scoreboard at all (§880); empty otherwise.
        self.wire_finals: set = set()
        if facts is None and self.active:
            self.wire_finals = wire_finals(str(getattr(plan, "evidence", "") or ""))
            if self.wire_finals:
                # The score stands. The game's state is never taken from it:
                # two recaps of an earlier meeting would otherwise make
                # tonight's game "final" and let "won tonight" through. So a
                # result said as tonight's, a period and who is ahead are
                # still removed, as with no scoreboard.
                self.allowed |= self.wire_finals
                log.info("score guard: no scoreboard; a final two wire reports "
                         "agree on stands: %s",
                         sorted(tuple(sorted(p)) for p in self.wire_finals))
        # A player's or a team's report vouches for its own numbers (§275):
        # "22 wins and 3 losses" is a fighter's record, not tonight's score.
        # Pairs only - it never sets the game's status, period or result -
        # and only the pairs it states as pairs (§281): a season's figures
        # are single numbers, and pairing them made any two a "score".
        players = getattr(plan, "players", None)
        if (players is not None
                and getattr(players, "outcome", "") == live_facts.FACTS):
            self.allowed |= _report_pairs(
                list(getattr(getattr(players, "facts", None), "facts", []) or []))
        # Where the game stands now: never a line's period - "At the end of
        # the second quarter" is history, not the clock (§880).
        self.periods = [p for s in sentences if not is_line(s)
                        for p in _periods_in(s)]
        #: The league's word for a game's parts, from the scoreboard's own
        #: term line (`balldontlie_scores.TERM_LINE`), or "".
        self.term = next((m.group(1) for m in map(_TERM_FACT.search, sentences)
                          if m), "")
        self.periods += _halves_of(self.periods, self.term)
        #: The side the scoreboard says led at no break (§880), as
        #: `_team_words` - only when the other led at every one.
        self.never_led = ""
        for sentence in sentences:
            m = _NEVER_LED.match(sentence)
            if m:
                self.never_led = _team_words(m.group(2), m.group(1))
        #: Sentences whose wrong word for a part was put right, as
        #: "was -> now", for the log and the notes.
        self.reworded: list = []
        self.leader = self.trailer = ""
        self.winner = self.loser = ""
        #: Each side's own score on the board (S3.1), as `(words, score)`,
        #: the first named first - the winner on a final; and the same
        #: sides as roster teams.
        self.scored = _scored(sentences) if self.one_game else []
        self.scored_teams = [frozenset(
            t for w in words.split("|") for t in _ROSTER_NAMES.get(w.title(), ()))
            for words, _n in self.scored]
        #: Whether the scoreboard says the sides are level.
        self.level = any(" are level at " in s for s in sentences[:1])
        for sentence in sentences[:1]:
            m = re.match(r"(.+?) (beat|lead) (.+?) \S+ to \S+\.$", sentence)
            if m:
                first = _team_words(m.group(1), m.group(3))
                second = _team_words(m.group(3), m.group(1))
                if m.group(2) == "beat":
                    self.winner, self.loser = first, second
                else:
                    self.leader, self.trailer = first, second

    # ------------------------------------------------------------------
    def owns(self, sentence: str) -> bool:
        """Whether the sentence is about the scoreboard's own game (D11,
        S1.3): it names a side on it; or it names no other team and says
        tonight / this game, or the board is one game. Only those are held to the
        scoreboard's periods, leader and winner. Everything else is held as
        with no scoreboard: a live state (a period now, who is ahead, under
        way) is still never spoken, because nothing vouches for it."""
        if self.sides is None:
            return True
        if not self.sides:
            return False
        text = " ".join(sentence.split())
        if any(re.search(rf"\b(?:{words})\b", text, re.I) for words in self.sides):
            return True
        if self.side_teams and any(t <= self.side_teams or (
                len(t) == 1 and t & self.side_teams)
                for _a, _b, t in teams_named(text) if t & self.side_teams):
            return True
        # Another team named outranks "tonight": "the Chiefs lead the
        # Raiders right now" is not the Bills' game, whatever its board says.
        side_words = set("|".join(self.sides).split("|"))
        if any(re.search(rf"\b{re.escape(n)}\b", text) for n in _NICKNAMES
               if n.split()[-1].lower() not in side_words):
            return False
        return bool(_TONIGHT.search(text)) or self.one_game

    @property
    def reporting(self) -> "Reporting":
        """The evidence read for S2, built at the first sentence that asks
        (about 36 ms for a 55 KB packet, measured 12.16): never before the
        writer's first word."""
        if self._reporting is None:
            self._reporting = Reporting(self._evidence)
        return self._reporting

    def reported(self, text: str, pair, start: int, end: int,
                 owned: bool) -> bool:
        """Whether the evidence vouches for a pair the scoreboard does not
        (D11, S2). Another game's score (S2.1, SD1): one dated source states
        it for the team it is said of - the sentence's, else the question's.
        The scoreboard's own game (S2.3, SD5): only a score inside a game
        the scoreboard says is final ("led 10-7 at the half"), never its
        result, which is the scoreboard's alone."""
        named = teams_named(text)
        # A season's record (§942), whoever's sentence it is: the board
        # vouches for its own (`allowed`); else a dated source stating it for
        # the major-league team the sentence names, or, naming none, at all.
        if (_record_at(text, start, end) and not _IN_GAME.search(text)
                and not _periods_in(text) and not _UNDER_WAY.search(text)):
            roster = [t for _a, _b, t in named
                      if any(" " in x and x[:1].isupper() for x in t)]
            return self.reporting.vouches_record(pair, roster)
        teams = (_pair_teams(text, start, end, named)
                 or (_all_teams(self._context) if not named else frozenset())
                 or self.subject)
        if owned and named and self.sides and not is_result_score(text, start, end):
            # A record said of another team in the board's sentence: "Buffalo
            # hosts the 3-2 Dolphins" - the 3-2 is the Dolphins', S2.1's.
            near = min(named, key=lambda t: min(abs(t[0] - end), abs(t[1] - start)))
            said = text[near[0]:near[1]]
            if not (near[2] & self.side_teams or any(
                    re.search(rf"\b(?:{w})\b", said, re.I) for w in self.sides)):
                owned = False
        # A result on a board that is not final cannot be its own game's
        # (§942): "He had one season, a 6-6 record, and a 45-0 loss to close
        # it" on a scheduled board, naming no team, is another game's, and
        # any dated source stating it vouches for it.
        if (owned and self.status in (live_facts.SCHEDULED, live_facts.IN_PROGRESS)
                and (_RESULT_AFTER.match(text[end:])
                     or _RESULT_NOUN_AFTER.match(text[end:])
                     or _RESULT_BEFORE.search(text[:start]))
                and not _IN_GAME.search(text) and not _periods_in(text)):
            # Never a result naming the board's own sides: the scoreboard
            # overrules the wire (§880's "Golden State beat Denver" on a game
            # not started).
            if not named:
                return self.reporting.vouches_record(pair, [])
        if not owned:
            # With no scoreboard, one dated source of an accepted grade that
            # states the result vouches for it, the asked team's own final
            # included (the owner, 12.16, §944: no agreeing reports needed).
            # A scoreboard that answered still overrules any report.
            return self.reporting.vouches(pair, teams)
        if self.status != live_facts.FINAL:
            return False
        if _RESULT_BEFORE.search(text[:start]) or not (
                _IN_GAME.search(text) or _periods_in(text)):
            return False
        return self.reporting.vouches(pair, teams)

    def _reported_over(self, text: str) -> bool:
        """Whether a dated source reports the game this sentence is about as
        decided: every side it names (its roster teams, else its names),
        else the question's (S2.2)."""
        if self._asked_now:
            # A question about tonight or now (§945): an earlier meeting's
            # report never makes tonight's periods or leads history - the
            # same test `reported_finished` gives the writer.
            return False
        named = teams_named(text)
        roster = [t for _a, _b, t in named if any(" " in x and x[:1].isupper()
                                                  for x in t)]
        if roster:
            return self.reporting.over(roster)
        # Names that are no major-league team - a club, a player (§943):
        # any of them a report gives as decided; else the game the sentence
        # before named (`_context`, §943: "The comeback came in the second
        # half" after a sentence about the Spurs); else the question's.
        names = [t for _a, _b, t in named]
        if names and self.reporting.over_any(names):
            return True
        # A sentence naming a side of another game is that game's, decided
        # or not (§945, the branch review); one naming only a player
        # ("Raya saved Mbappé's shot", §943) is the game in hand.
        if any(_meets(n, self.reporting.sides) for n in names):
            return False
        # Or names two sides of its own: "Liverpool scored twice against
        # Everton" after a sentence about Arsenal.
        if len(names) > 1 and (_A_FIXTURE.search(text) or _FINAL_WORDS.search(text)):
            return False
        context = [t for _a, _b, t in self._context]
        if context and self.reporting.over_any(context):
            return True
        return bool(self.subject) and self.reporting.over([self.subject])

    def vouched_pairs(self, text: str) -> set:
        """Every pair in `text` something vouches for: the scoreboard, two
        wire finals, a report, or the evidence (S2)."""
        owned = self.owns(text)
        return set(self.allowed) | {
            frozenset(pair) for pair, a, b in scores_at(text)
            if self.reported(text, pair, a, b, owned)}

    # ------------------------------------------------------------------
    def _named(self, text: str) -> list:
        """Every name said in `text`, in order, as `(start, end, side)`:
        side is the index in `self.scored`, or None for any other name
        (a player, a city that is no side) (S3)."""
        out = []
        for m in _PROPER.finditer(text):
            words = m.group(0).split()
            start = m.start()
            while words and words[0] in _NOT_A_NAME:
                start += len(words[0]) + 1
                words = words[1:]
            if not words:
                continue
            said = " ".join(words)
            side = None
            for i, (alts, _n) in enumerate(self.scored):
                if alts and re.search(rf"\b(?:{alts})\b", said, re.I):
                    side = i
                    break
            if side is None:
                for i, teams in enumerate(self.scored_teams):
                    if any(t & teams for _a, _b, t in teams_named(said)):
                        side = i
                        break
            out.append((start, m.end(), side))
        return out

    def _subject(self, text: str, names: list, at: int, adjacent: bool = False):
        """The side a verb or noun at `at` is said of: the name before it in
        the same clause, or None. With `adjacent`, only one said right
        before it ("Buffalo's win", "a Rams loss")."""
        before = [n for n in names if n[1] <= at]
        if not before:
            return None
        start, end, side = before[-1]
        between = text[end:at]
        if adjacent:
            return side if re.fullmatch(r"(?:'s|’s|'|’)?\s*", between) else None
        if _CLAUSE.search(between) or len(between) > 60:
            return None
        return side

    def _said_alone(self, text: str) -> str:
        """S3.1: the board's own score said as single numbers - "Rams 27,
        Bills 20", "scored 31 points and Buffalo managed 10", "It ended
        thirty-one, ten" - checked against each side's own number."""
        names = self._named(text)
        taken = [(a, b) for _p, a, b in scores_at(text)]
        taken += [m.span() for m in _RECORD.finditer(text)]
        counted = []
        for m in _SINGLE.finditer(text):
            if any(a <= m.start() < b for a, b in taken):
                continue
            n = _value(m.group(1))
            if n is None or n > 200:
                continue
            if not _SINGLE_ENDS.match(text[m.end():]) or \
                    _NOT_A_SINGLE_BEFORE.search(text[:m.start()]):
                continue
            before = [x for x in names if x[1] <= m.start()]
            side = before[-1][2] if before else None
            if before and side is None:
                continue  # a player's or another name's number
            counted.append((n, side))
        if len(counted) < 2:
            return ""
        sides = {x[2] for x in names if x[2] is not None}
        if len(sides) < 2 and not _ENDED.search(text):
            return ""
        for n, side in counted:
            if side is not None and n != self.scored[side][1]:
                return (f"score {n} is said of a side the scoreboard gives "
                        f"{self.scored[side][1]}")
        values = [n for n, _side in counted]
        if not any(frozenset((a, b)) in self.allowed
                   for i, a in enumerate(values) for b in values[i + 1:]):
            return (f"score {values[0]}-{values[1]} is not on the scoreboard "
                    "(said as two numbers)")
        return ""

    def _wrong_winner(self, text: str) -> str:
        """S3.2: on a final, the loser said as the subject of a win, or the
        winner of a loss, however it is worded and wherever in the
        sentence."""
        names = self._named(text)
        if not any(x[2] is not None for x in names):
            return ""
        if _only_denied(text):
            return ""
        won = "says the losing side won; the scoreboard says they lost"
        lost = "says the winning side lost; the scoreboard says they won"
        for m in _WIN_VERB.finditer(text):
            if m.group(0).lower() in ("won", "wins") and not _governs_a_game(
                    text[m.end():], m.group(0)):
                continue
            if m.group(0).lower() == "wins" and _counted(text, m.start()):
                continue
            if self._subject(text, names, m.start()) == 1:
                return won
        for m in _WIN_NOUN.finditer(text):
            if self._subject(text, names, m.start(), adjacent=True) == 1:
                return won
        for m in _BEAT_SAID.finditer(text):
            after = [x for x in names if x[0] >= m.end()
                     and x[0] - m.end() <= 12]
            if after and after[0][2] == 0:
                return won
        for m in _LOSS_VERB.finditer(text):
            if not _governs_a_game(text[m.end():], m.group(0)):
                continue
            if self._subject(text, names, m.start()) == 0:
                return lost
        for m in _LOSS_NOUN.finditer(text):
            if self._subject(text, names, m.start(), adjacent=True) == 0:
                return lost
        return ""

    def _lead_told(self, text: str) -> bool:
        """Whether a lead in `text` is a decided game's history (§945): told
        in the past tense, with nothing said as now, tonight, a live score or
        a period, about a game a dated report gives as decided - never a
        one-game scoreboard's own sides, whose game the board alone tells
        (§880's flow), and never on a board that is not final."""
        if not _LEAD_PAST.search(text):
            return False
        if (_NOW.search(text) or _TONIGHT.search(text) or _a_live_score(text)
                or _period_matches(text) or _UNDER_WAY.search(text)):
            return False
        if self.status in (live_facts.SCHEDULED, live_facts.IN_PROGRESS):
            return False
        # The board's own sides by any name - "Buffalo" for the Bills (§945,
        # the branch review).
        if self.sides and any(re.search(rf"\b(?:{side})\b", text, re.I)
                              for side in self.sides):
            return False
        if self.side_teams and any(t & self.side_teams
                                   for _a, _b, t in teams_named(text)):
            return False
        return self._reported_over(text)

    def why_not(self, sentence: str) -> str:
        """Why this sentence may not be spoken, or "" when it may."""
        if not self.active or not sentence.strip():
            return ""
        text = " ".join(sentence.split())
        standing = _standing_in(text)
        if standing and self._lead_told(text):
            standing = False
        now = bool(_NOW.search(text) or _TONIGHT.search(text) or standing)
        past = bool(_PAST.search(text) or _years_other_than_now(text))
        history = past and not now
        #: Another game's sentence is judged as if there were no scoreboard
        #: (D11, S1.3): its scores still against what vouches for them, its
        #: live state never.
        owned = self.owns(text)
        status = self.status if owned else live_facts.UNKNOWN

        for pair, start, end in scores_at(text):
            if frozenset(pair) in self.allowed:
                continue
            if history:
                continue
            if self.reported(text, pair, start, end, owned):
                continue
            return (f"score {pair[0]}-{pair[1]} is not on the scoreboard"
                    + ("" if self.allowed else " (there is no scoreboard)"))

        # The board's own score, said as single numbers (S3.1). Never a
        # part's score ("Buffalo scored 10 in the second quarter").
        if (owned and self.scored and not history
                and status in (live_facts.FINAL, live_facts.IN_PROGRESS)
                and not _periods_in(text) and not _IN_GAME.search(text)):
            why = self._said_alone(text)
            if why:
                return why

        if self.term and owned:
            limit = _TERM_WORDS[self.term][2]
            for m in _wrong_parts(text, self.term):
                if _COUNTS[m.group("n").lower()] > limit:
                    return (f"calls a part of the game a {m.group('word').lower()}; "
                            f"this league plays {self.term}")

        if self.never_led and owned and not history and _LED_LONG.search(text) and re.search(
                rf"\b(?:{self.never_led})\b[^.?!]{{0,40}}?{_LED_LONG.pattern}",
                text, re.I):
            return ("says a side led for a long stretch; the scoreboard says "
                    "it led at the end of no part of the game")

        periods = _periods_in(text)
        if periods and not history:
            # Another game's period is judged as with no scoreboard (D11,
            # S1.3): nothing says that game is over, so it is held, as §883
            # pins ("The Yankees scored twice in the top of the ninth"). The
            # plan would hold only a period said as now; the owner, 12.16,
            # "Keep it held" (PROBLEMS.md §936).
            # A game the reporting says is over (S2.2, SD2): its periods are
            # its story, never where it stands - so not one said as now.
            if not owned and not now and self._reported_over(text):
                periods = []
            if periods and status != live_facts.IN_PROGRESS and (now or status in (
                    live_facts.UNKNOWN, live_facts.SCHEDULED)):
                return (f"names a period ({periods[0][0]}) of a game the "
                        f"scoreboard says is {status}")
            if owned and status == live_facts.IN_PROGRESS:
                current = self.periods
                for unit, number in periods:
                    same = [n for u, n in current if u == unit]
                    if now and current and (unit, number) not in current:
                        return (f"says it is the {unit} {number or ''} but the "
                                "scoreboard says otherwise").replace("  ", " ")
                    if now and not current:
                        return "names the current period; the scoreboard does not"
                    if same and number > max(same):
                        return (f"names a {unit} the game has not reached")
                    if unit == "overtime" and ("overtime", 0) not in current:
                        return "names overtime the scoreboard does not"

        if _under_way(text) and status != live_facts.IN_PROGRESS \
                and not history:
            return f"says the game is under way; the scoreboard says {status}"

        lower = text.lower()
        if _RESULT.search(text) and not history and not (
                _PERFECT.search(text) and not _TONIGHT.search(text)):
            if status != live_facts.FINAL and _result_tonight(text):
                return f"states tonight's result; the scoreboard says {status}"
            # The old reach (forty characters), only where S3.2 cannot run:
            # it held "the Rams won the toss" on a Bills win.
            if status == live_facts.FINAL and self.loser and not self.scored and re.search(
                    rf"\b(?:{self.loser})\b[^.?!]{{0,40}}\b(?:won|beat|"
                    rf"defeated|topped|edged|held off|outlasted)\b", lower):
                return "says the losing side won; the scoreboard says they lost"
            if status == live_facts.FINAL and self.winner and not self.scored and re.search(
                    rf"\b(?:{self.winner})\b[^.?!]{{0,30}}\b(?:lost|fell)\b",
                    lower):
                return "says the winning side lost; the scoreboard says they won"

        # Who won, however it is said (S3.2).
        if (owned and status == live_facts.FINAL and not history
                and self.winner and len(self.scored) == 2):
            why = self._wrong_winner(text)
            if why:
                return why

        if standing and not history:
            # Who is ahead is a live state: only a game under way has one,
            # and only the one its scoreboard says.
            if status != live_facts.IN_PROGRESS:
                return f"says who is ahead; the scoreboard says {status}"
            if _LEVEL.search(text) and not self.level:
                return "says the game is level; the scoreboard says it is not"
            if self.trailer and re.search(
                    rf"\b(?:{self.trailer})\b[^.?!]{{0,25}}{_STANDING.pattern}",
                    lower) and not re.search(r"\b(?:trail(?!\s+blazers?\b)|trails|behind|down)\b", lower):
                return "says the trailing side leads; the scoreboard says they trail"
            if self.leader and re.search(
                    rf"\b(?:{self.leader})\b[^.?!]{{0,25}}\b(?:trail(?!\s+blazers?\b)|trails|are behind|"
                    rf"is behind|are down|is down)\b", lower):
                return "says the leading side trails; the scoreboard says they lead"
        return ""

    def _decide(self, why: str, sentence: str, outcome: str, became: str = "",
                cls: str = "") -> None:
        self.decisions.append({
            "reason": cls or reason_class(why), "why": why,
            "sentence": " ".join(str(sentence or "").split()),
            "outcome": outcome, "became": became, "board": self.board,
            "owned": bool(self.owns(sentence)) if self.active else False,
            "status": self.status, "league": self.league})

    def counts(self) -> dict:
        """How many sentences were removed and how many altered (D11, S0.1)."""
        removed = sum(1 for d in self.decisions if d["outcome"] == "removed")
        return {"removed": removed, "altered": len(self.decisions) - removed}

    def reword(self, sentence: str) -> str:
        """The sentence with the league's own word for its parts (§880):
        "tight through three periods" of an NBA game is "tight through three
        quarters". A count past the league's parts ("the fifth quarter" of a
        college half) is left for `why_not`, which removes it - put right, it
        would still be wrong. Only on a sports episode whose scoreboard named
        its league's word; anything else comes back unchanged."""
        if not self.active or not self.term or not sentence:
            return sentence
        singular, plural, limit = _TERM_WORDS[self.term]

        def fix(m: "re.Match") -> str:
            if _COUNTS[m.group("n").lower()] > limit:
                return m.group(0)
            word = m.group("word")
            count = m.group("n").lower()
            # "three periods" -> "three quarters"; "the third period" -> "the
            # third quarter": plural exactly when a cardinal above one.
            plural_wanted = count in _CARDINALS and _COUNTS[count] > 1
            right = plural if plural_wanted else singular
            if word[:1].isupper():
                right = right.capitalize()
            return f"{m.group('n')}{m.group('gap')}{right}"

        fixed = _PART.sub(lambda m: fix(m) if m.group("word").lower()
                          in _WRONG_WORDS.get(self.term, ()) else m.group(0), sentence)
        if fixed != sentence:
            self.reworded.append(f"{sentence.strip()} -> {fixed.strip()}")
            self._decide("another sport's word for a part of the game", sentence,
                         "altered", fixed.strip(), cls="part word")
            log.warning("score guard: a part of the game named in another "
                        "sport's word, put right: %r", fixed.strip()[:160])
        return fixed

    def _remember(self, sentence: str) -> None:
        """Keep what the sentence named, for the next that names nothing."""
        named = teams_named(" ".join(str(sentence or "").split()))
        if len(named) > 1 or any(any(" " in x and x[:1].isupper() for x in t)
                                 for _a, _b, t in named):
            self._context = named
        elif named:
            # A player alone ("In overtime, Carter Bryant hit a late three")
            # adds to the game in hand; it does not replace it.
            self._context = list(self._context) + list(named)

    def mend(self, sentence: str) -> str:
        """The sentence as it may be spoken: itself when nothing in it needs
        the scoreboard, the sentence with only the unvouched score or period
        taken out when that leaves a whole sentence the guard passes (§903),
        else "" - removed, as `allow` removes it.

        Found in §903's Bills-Packers recap, written with no scoreboard:
        removing the whole sentence took "The Bills beat the Packers ... on
        Sunday night" with the score, and an episode can then never say who
        won.
        Only a score's numbers and a period's phrase are taken out; a result
        said as tonight's, who is ahead and "under way" are claims of their
        own and still remove the sentence."""
        why = self.why_not(sentence)
        self._remember(sentence)
        if not why:
            self.spoken += 1
            return sentence
        fixed = (without_claims(sentence, keep=self.vouched_pairs(
            " ".join(sentence.split()))) if self.active else "")
        if fixed and fixed != sentence.strip() and not self.why_not(fixed):
            self.spoken += 1
            self.mended.append(f"{why}: {sentence.strip()} -> {fixed}")
            self._decide(why, sentence, "altered", fixed)
            log.warning("score guard: took out what the scoreboard cannot "
                        "vouch for (%s): %r", why, fixed[:160])
            return fixed
        self.dropped.append(f"{why}: {sentence.strip()}")
        self._decide(why, sentence, "removed")
        log.warning("score guard: removed before it was spoken (%s): %r",
                    why, sentence.strip()[:160])
        return ""

    def allow(self, sentence: str) -> bool:
        why = self.why_not(sentence)
        self._remember(sentence)
        if not why:
            self.spoken += 1
            return True
        self.dropped.append(f"{why}: {sentence.strip()}")
        self._decide(why, sentence, "removed")
        log.warning("score guard: removed before it was spoken (%s): %r",
                    why, sentence.strip()[:160])
        return False

    def rescue(self) -> str:
        """The one line said when the guard removed everything (§259):
        silence is never the answer, and a score nothing vouches for is not
        either."""
        if self.spoken or not self.dropped:
            return ""
        self.spoken += 1
        return ("We can't give you a score or the state of this game that we "
                "can stand behind right now.")
