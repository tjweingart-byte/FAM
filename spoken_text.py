"""Numbers and abbreviations the way a person says them, just before the voice.

The 27/09 packet: the voice read "612 yards" as "six, one, two yards", a
10:00 kickoff as "one, zero, zero, zero", a 62-41 record as "six, two, four,
one" and a 37-14 final as "three, seven, one, four" - and abbreviations were
pronounced as though they were words. The prompt already asks for numbers "as
a person says them"; the model mostly obeys and sometimes does not, and a
rule a model mostly obeys is not a rule. Chatterbox has no text normaliser of
its own, so the digits it is handed are the digits it reads.

So the fix lives in code rather than in Claude, and it is deterministic:
`speakable` rewrites the text **handed to the voice** and nothing else. The
script, the cache, the captions and the title keep their digits - "37-14"
reads better than "thirty-seven to fourteen" on a screen - and the audio cache
is keyed on the script and the voice, so this changes no key.

What it knows, in the order it is applied (each a pattern with its own
reading, because "37-14" is a score, "62-41" before "record" is a record, and
"10:00" is a time, and one generic digit rule would read them all the same):

* dotted initials and all-capital initialisms, spelled as letters - "U.S.",
  "NFL", "CEO" - unless the capitals are a word people say ("NASA", "NATO");
* money, percentages, ordinals, decades, times of day, scores and records;
* years, read as years ("nineteen ninety-eight", "twenty twenty-six") unless
  a counted noun follows ("2000 people");
* every other number, as a cardinal - "six hundred twelve".

It never raises: an unexpected shape is left as it was, which is exactly
what the voice was given before this existed.
"""
from __future__ import annotations

import re

_ONES = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight",
         "nine", "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen",
         "sixteen", "seventeen", "eighteen", "nineteen"]
_TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy",
         "eighty", "ninety"]
_SCALES = [(10**12, "trillion"), (10**9, "billion"), (10**6, "million"),
           (1000, "thousand")]


def cardinal(n: int) -> str:
    """612 -> "six hundred twelve". American, so no "and"."""
    if n < 0:
        return "minus " + cardinal(-n)
    if n < 20:
        return _ONES[n]
    if n < 100:
        tens, ones = divmod(n, 10)
        return _TENS[tens] + ("-" + _ONES[ones] if ones else "")
    if n < 1000:
        hundreds, rest = divmod(n, 100)
        return _ONES[hundreds] + " hundred" + (" " + cardinal(rest) if rest else "")
    for size, name in _SCALES:
        if n >= size:
            big, rest = divmod(n, size)
            return cardinal(big) + " " + name + (" " + cardinal(rest) if rest else "")
    return str(n)  # pragma: no cover - every int is below some scale


_ORDINAL_WORDS = {"one": "first", "two": "second", "three": "third",
                  "five": "fifth", "eight": "eighth", "nine": "ninth",
                  "twelve": "twelfth"}


def ordinal(n: int) -> str:
    """23 -> "twenty-third"."""
    words = cardinal(n)
    head, sep, last = words.rpartition("-") if "-" in words.split(" ")[-1] else words.rpartition(" ")
    if last in _ORDINAL_WORDS:
        last = _ORDINAL_WORDS[last]
    elif last.endswith("y"):
        last = last[:-1] + "ieth"
    else:
        last = last + "th"
    return head + sep + last


def year(n: int) -> str:
    """1998 -> "nineteen ninety-eight", 2005 -> "two thousand five",
    2026 -> "twenty twenty-six", 1900 -> "nineteen hundred"."""
    if 2000 <= n <= 2009:
        return cardinal(n)
    high, low = divmod(n, 100)
    if low == 0:
        return cardinal(high) + " hundred"
    if low < 10:
        return cardinal(high) + " oh " + cardinal(low)
    return cardinal(high) + " " + cardinal(low)


def decimal(text: str) -> str:
    """"3.5" -> "three point five", "1,234" -> "one thousand two hundred thirty-four"."""
    text = text.replace(",", "")
    whole, _, frac = text.partition(".")
    out = cardinal(int(whole or "0"))
    if frac:
        out += " point " + " ".join(_ONES[int(d)] for d in frac)
    return out


# ---------------------------------------------------------------------------
# Abbreviations
# ---------------------------------------------------------------------------
#: Capitals people say as a word rather than as letters, whatever the
#: dictionary says. Since §567 most are found in the CMU dictionary instead
#: (`_said_as_word`); this list is for the ones it lacks or gets wrong, and
#: for the short ones (two or three letters) it is never asked about.
#: FAM is here because the website's own episode said "eff ay em" (§775).
SAID_AS_WORDS = frozenset("""
NASA NATO FIFA UEFA OPEC COVID UNESCO UNICEF NAFTA SWAT NASDAQ LASIK SCOTUS
AIDS ASAP PIN RAM ROM LAN WAN GIF JPEG IKEA LEGO SARS MERS NIMBY FOMO YOLO
OK NOAA DARPA ASEAN CERN INTERPOL NORAD ICE FEMA OSHA MAGA LOL
LIV EBITDA CAPTCHA SPAC DACA FAFSA HIPAA UTEP FAANG CONCACAF CONMEBOL
NASCAR DOGE FOX ARM PAC ZIP AXIOS FAM
""".split())

#: Capitals with a spoken form of their own, part word and part letters, or
#: a word that reads wrongly in ordinary case ("Ok").
SAID_AS = {"OK": "okay", "OPENAI": "Open A I", "USAID": "U S Aid",
           "CSPAN": "C Span"}

#: Names the voice stumbles on however they are cased, spelled as they sound
#: (§569). "Nvidia" came out choppy after §567 handed it over in ordinary
#: case: no English word opens "Nv". News style writes "Nvidia", so the
#: capitals rule alone never reached most of them.
SPELLED_AS_SOUNDED = {"nvidia": "Envidia"}
_SOUNDED = re.compile(r"\b(" + "|".join(SPELLED_AS_SOUNDED) + r")\b", re.I)

#: Capitals spelled out although the dictionary has them as an ordinary word:
#: initialisms that collide with one ("WHO" the agency, "SAT" the test).
#: Only words of four letters or more are asked of the dictionary, so a
#: two- or three-letter one needs no entry here.
SAID_AS_LETTERS = frozenset("""
AARP ACLU WNBA NCAA NHRA UNLV USMNT USWNT NYSE NVDA AAPL TSLA GOOGL MSFT AMZN
""".split())

#: How a capitalised word said as a word is handed to the voice: "title"
#: ("Nascar") or as written ("upper", "NASCAR"). Title since §567, at the
#: owner's direction to make the changes known to be right: a voice learned
#: from ordinary text, where capitals mean letters or shouting, so "NASCAR"
#: is the form most likely to come out choppy. Captions keep the capitals.
WORD_CASE = "title"

#: Each letter's name in ARPAbet without stress, the way the CMU dictionary
#: writes an initialism ("ESPN" = IY EH S P IY EH N). An entry that is
#: exactly its letters' names is said as letters.
_LETTER_PHONES = {
    "A": ("EY",), "B": ("B IY",), "C": ("S IY",), "D": ("D IY",), "E": ("IY",),
    "F": ("EH F",), "G": ("JH IY",), "H": ("EY CH",), "I": ("AY",),
    "J": ("JH EY",), "K": ("K EY",), "L": ("EH L",), "M": ("EH M",),
    "N": ("EH N",), "O": ("OW",), "P": ("P IY",), "Q": ("K Y UW",),
    "R": ("AA R",), "S": ("EH S",), "T": ("T IY",), "U": ("Y UW",),
    "V": ("V IY",), "W": ("D AH B AH L Y UW", "D AH B AH Y UW"),
    "X": ("EH K S",), "Y": ("W AY",), "Z": ("Z IY", "Z EH D"),
}

#: Short words that appear in capitals in ordinary sentences and must not be
#: spelled ("I", "A" at the start of one).
_NOT_ABBREVIATIONS = frozenset({"I", "A"})

#: §925: two- and three-letter words written in capitals for emphasis ("did
#: NOT", "ALL of it"), said as the word. A list, not the dictionary: at this
#: length the dictionary holds "us", "it", "who" and "sec", so "the US" would
#: become "the us". A word is added here only if it is never an initialism
#: a listener would hear spelled.
SAID_FOR_EMPHASIS = frozenset("""
NOT ALL NEW YES BIG OUT HOT TOP WIN WON WAS HAS HAD THE AND BUT FOR YOU ARE
DID WAY OWN ONE TWO TEN YET TOO WHY HOW SHE HIS HER HIM ANY GET GOT NOW
LOT OLD BAD END OFF BE DO GO SO NO WE MY
""".split())

_SPOKEN_ABBREVIATIONS = [
    (re.compile(r"\bvs\.?(?=\s)", re.I), "versus"),
    (re.compile(r"\be\.g\.", re.I), "for example"),
    (re.compile(r"\bi\.e\.", re.I), "that is"),
    (re.compile(r"\betc\.", re.I), "et cetera"),
    (re.compile(r"\bDr\.(?=\s+[A-Z])"), "Doctor"),
    (re.compile(r"\bMr\.(?=\s)"), "Mister"),
    (re.compile(r"\bMrs\.(?=\s)"), "Missus"),
    (re.compile(r"\bNo\.\s*(?=\d)"), "number "),
    (re.compile(r"\bapprox\.", re.I), "approximately"),
    # §925: titles before a name. Only before a capital, so "the gen. of"
    # and a sentence that ends "Rep." are left as written.
    (re.compile(r"\bMt\.(?=\s+[A-Z])"), "Mount"),
    (re.compile(r"\bGov\.(?=\s+[A-Z])"), "Governor"),
    (re.compile(r"\bSen\.(?=\s+[A-Z])"), "Senator"),
    (re.compile(r"\bRep\.(?=\s+[A-Z])"), "Representative"),
    (re.compile(r"\bGen\.(?=\s+[A-Z])"), "General"),
    (re.compile(r"\bProf\.(?=\s+[A-Z])"), "Professor"),
]

#: §925: a month abbreviated before a day or a year, "Dec. 12", "Sept. 11",
#: "Jan. 2027" - the voice read "Dec." as a word. Only before a digit, so
#: "Mar." and "Jun." elsewhere are not touched.
_MONTH_ABBREVIATION = re.compile(
    r"\b(Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept?|Oct|Nov|Dec)\.(?=\s*\d)")
_MONTH_NAMES = {"Jan": "January", "Feb": "February", "Mar": "March",
                "Apr": "April", "Jun": "June", "Jul": "July", "Aug": "August",
                "Sep": "September", "Sept": "September", "Oct": "October",
                "Nov": "November", "Dec": "December"}

#: §925: "St." is Saint before a name ("St. Louis") unless a capitalised
#: word stands before it, which makes it a street ("Main St."); "Jr." and
#: "Sr." after a name. The full stop is kept when it also ended the
#: sentence: at the end, or before a word that opens sentences ("Main St.
#: Then he left"); before any other capital it is part of a name ("the Wall
#: St. Journal"). The word before a street must
#: itself follow a lowercase word, a comma or a house number ("123 Main
#: St."), or open the text with a lowercase word after it ("Main St. is
#: closed", never "In St. Paul"), so the capital that only opens a later sentence
#: ("He left. In St. Paul") does not make one.
_OPENER = r"(?:\s+(?:The|He|She|It|They|We|I|A|An|But|And|Then|In|On|At|This|That|There|So)\b|\s*$)"
_STREET = re.compile(r"(?:(?<=[a-z,\d] )|^(?=[A-Z][a-z]+\s+St\.(?:\s+[a-z]|\s*$)))"
                     r"([A-Z][a-z]+)\s+St\.(" + _OPENER + ")?")
_SAINT = re.compile(r"\bSt\.(?=\s+[A-Z])")
_SUFFIX = re.compile(r"(?<=[A-Za-z]),?\s+(Jr|Sr)\.(" + _OPENER + ")?")

_DOTTED = re.compile(r"\b((?:[A-Za-z]\.){2,})")
#: "AT&T", "S&P", "P&G": letters either side of an ampersand.
_AMPERSAND = re.compile(r"\b([A-Z]{1,3})&([A-Z]{1,3})\b")
#: A Roman numeral after a capitalised name: "World War II", "Super Bowl LX",
#: "Henry VIII". Only I, V, X and L, and two or more of them, so "I" and
#: initialisms made of C, D and M ("DC", "MD") are never read as numbers.
_ROMAN = re.compile(r"\b([A-Z][a-z]+)\s+([IVXL]{2,6})\b(?!['’]?[a-z])")
_ROMAN_VALUES = {"I": 1, "V": 5, "X": 10, "L": 50}
#: Names after which a numeral is counted ("World War Two", "Super Bowl
#: Sixty"); after any other name it is a regnal number ("Henry the Eighth").
_ROMAN_COUNTED = frozenset("""War Bowl Part Chapter Book Round Phase Title Act
Volume Episode Season Stage Level Grade Class Category Type Apollo Artemis Rocky Mark
Gemini Vatican Olympiad Wrestlemania WrestleMania Rule Article Section Tier""".split())
_CAPS = re.compile(r"\b([A-Z]{2,12})(s|'s|’s)?\b")


def _spell(letters: str) -> str:
    return " ".join(letters.upper())


def _dotted(m: re.Match) -> str:
    letters = m.group(1).replace(".", "")
    return _spell(letters)


def roman_value(numeral: str) -> int:
    """"XIV" -> 14, or 0 when it is not a well-formed numeral."""
    total, prev = 0, 0
    for ch in reversed(numeral):
        v = _ROMAN_VALUES[ch]
        total = total - v if v < prev else total + v
        prev = max(prev, v)
    return total if total and _to_roman(total) == numeral else 0


def _to_roman(n: int) -> str:
    out = ""
    for v, sym in ((50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"),
                   (4, "IV"), (1, "I")):
        while n >= v:
            out, n = out + sym, n - v
    return out


def _roman(m: re.Match) -> str:
    name, numeral = m.group(1), m.group(2)
    n = roman_value(numeral)
    if not n:
        return m.group(0)
    if name in _ROMAN_COUNTED:
        return f"{name} {cardinal(n).title()}"
    return f"{name} the {ordinal(n).title()}"


def _ampersand(m: re.Match) -> str:
    return _spell(m.group(1)) + " and " + _spell(m.group(2))


def _spelled_as_letters(word: str, phones: str) -> bool:
    """Whether a dictionary entry is only the word's letters, named."""
    said = re.sub(r"\d", "", phones).split()
    i = 0
    for letter in word:
        for option in _LETTER_PHONES.get(letter, ()):
            part = option.split()
            if said[i:i + len(part)] == part:
                i += len(part)
                break
        else:
            return False
    return i == len(said)


def _said_as_word(word: str) -> bool:
    """Whether a word in capitals is said as a word ("NASCAR") rather than
    letter by letter ("ESPN") - §567.

    Up to §567 only `SAID_AS_WORDS` was a word and everything else of two to
    six capitals was spelled, so NASCAR and NVIDIA reached the voice as
    "N A S C A R" and "N V I D I A". Now, from four letters, the CMU
    dictionary decides: an entry that is the letters' names is spelled, any
    other entry is a word. Not in it: spelled up to six letters (UCLA,
    MSNBC), a word from seven (as the voice always had them). Two or three
    letters are spelled unless listed - the dictionary would make "AI",
    "WHO" and "SEC" into "eye", "who" and "sec".
    """
    if word in SAID_AS_LETTERS:
        return False
    if word in SAID_AS_WORDS:
        return True
    if len(word) < 4:
        return False
    import hard_words

    found = hard_words.peek()
    phones = found.get(word.lower()) if found else None
    if phones:
        return not _spelled_as_letters(word, phones)
    # Unknown, or the dictionary not loaded yet: what the voice did before.
    return len(word) > 6


def _caps(m: re.Match) -> str:
    word, tail = m.group(1), m.group(2) or ""
    if word in _NOT_ABBREVIATIONS:
        return m.group(0)
    if word in SAID_AS:
        return SAID_AS[word] + tail
    if word in SAID_FOR_EMPHASIS and not tail:
        said = word.lower()
        before = m.string[:m.start()].rstrip()
        if not before or before[-1] in ".!?\"“":
            said = said.capitalize()
        return said
    if _said_as_word(word):
        return (word.capitalize() if WORD_CASE == "title" else word) + tail
    return _spell(word) + tail


# ---------------------------------------------------------------------------
# Numbers
# ---------------------------------------------------------------------------
_NUM = r"\d{1,3}(?:,\d{3})+|\d+"
_DASH = r"\s*[-–—]\s*"
_SCALE_WORDS = r"(?:thousand|million|billion|trillion)"

_MONEY = re.compile(r"([$€£¥])\s?(" + _NUM + r")(?:\.(\d{1,2}))?(?:\s?(" + _SCALE_WORDS + r"|[kKmMbB]n?)\b)?")
_FIGURE = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
#: §925: a range of percentages or figures, "4.25%-4.50%", "10-15 percent",
#: "3.5-4.2": said with "to". Whole numbers alone are left to `_PAIR` and
#: `_RECORD`, which know a score from a record.
_PERCENT_RANGE = re.compile(r"(?<![\d.])(" + _FIGURE + r")\s?%?" + _DASH
                            + r"(" + _FIGURE + r")\s?(?:%|percent\b)")
_DECIMAL_RANGE = re.compile(r"(?<![\d.])(\d+\.\d+)\s*[-–—]\s*(\d+\.\d+)(?![\d]|\.\d)")
#: §925: feet and inches, "6'2\"" - a height, "six foot two".
_FEET_INCHES = re.compile(r"\b(\d)\s?['’′]\s?(\d{1,2})\s?(?:\"|”|″|''|’’)?(?![\d\w])")
#: §925: "=" between words or figures is "equals"; it reached the voice as a
#: symbol.
_EQUALS = re.compile(r"(?<=[\w)])\s*=\s*(?=[\w(−-])")
#: §925: a unit after a number, as words; the number is left for the number
#: rules. Units that are also ordinary words or endings ("m", "g", "s", "in",
#: "x") count only glued to the number ("100m", "2.9s", "2in", "3x"); "s"
#: only after a decimal, so "his 30s" and "the 1990s" stay what they are.
_UNITS = {"km/h": ("kilometer per hour", "kilometers per hour"),
          "kph": ("kilometer per hour", "kilometers per hour"),
          "mph": ("mile per hour", "miles per hour"),
          "km": ("kilometer", "kilometers"), "cm": ("centimeter", "centimeters"),
          "mm": ("millimeter", "millimeters"), "kg": ("kilogram", "kilograms"),
          "lbs": ("pound", "pounds"), "lb": ("pound", "pounds"),
          "ft": ("foot", "feet"), "ms": ("millisecond", "milliseconds"),
          "pts": ("point", "points"), "bps": ("basis point", "basis points"),
          "m": ("meter", "meters"), "g": ("gram", "grams"),
          "in": ("inch", "inches"), "s": ("second", "seconds"),
          "°F": ("degree Fahrenheit", "degrees Fahrenheit"),
          "°C": ("degree Celsius", "degrees Celsius"),
          "°": ("degree", "degrees")}
_UNIT = re.compile(
    r"(?<![\w.,])(" + _FIGURE + r")(?:"
    r"\s?(km/h|kph|mph|km|cm|mm|kg|lbs|lb|ft|ms|pts|bps|°F|°C|°)"
    r"|(m|g|in|s|x))(?![\w/])")
#: "4x100m": a relay, "four by one hundred meters".
_BY = re.compile(r"(?<![\w.])(\d+)x(?=\d)")
#: "in his 30s": a decade of age or temperature, "thirties".
_SHORT_DECADE = re.compile(r"(?<![\d'’.,])\b([1-9])0s\b")
#: Glued "m" is a million, not meters, before a word that counts things:
#: "5m people", "2.5m viewers" - and meters before "hurdles" or "relay".
_MILLION_AFTER = re.compile(r"\s+(?:people|(?!hurdles\b)[a-z]{3,}s)\b")

_PERCENT = re.compile(r"(" + _NUM + r")(?:\.(\d+))?\s?(?:%|percent\b)")
_ORDINAL = re.compile(r"\b(\d+)(st|nd|rd|th)\b", re.I)
_DECADE = re.compile(r"(?:\b(1[1-9]|20)(\d)0s\b|['’](\d)0s\b)")
_TIME = re.compile(r"\b(\d{1,2}):(\d{2})(?!\d)(?:\s?([ap])\.?\s?m\.?(?=\W|$))?", re.I)
_HOUR_AMPM = re.compile(r"\b(\d{1,2})\s?([ap])\.?\s?m\b\.?", re.I)
#: A record, not a score: only when the words after it say so. "Season",
#: "run" and "start" were here and read "beat Arsenal 3-1 this season" and
#: "a 12-5 run" as records; they only count as "on the season".
_RECORD = re.compile(r"\b(\d{1,3})" + _DASH + r"(\d{1,3})(?:" + _DASH + r"(\d{1,3}))?(?=\s+(?:\w+\s+){0,2}?(?:record|mark|in (?:the )?(?:division|conference|league)|on the (?:season|year)))", re.I)
#: §974: more records, read only with `VOICE_SPEAKABLE_TEXT`. "They are 5-9"
#: was said "five to nine", a score. A score, a range or odds read as a record
#: is as wrong, so each shape needs a *team*: "they", "we" or a name in
#: capitals. "The teams are 1-1", "their lead fell to 2-1" and "tickets are
#: 10-15" have none, and the first version misread all three.
_FIGURES = r"(?P<a>\d{1,3})[-–](?P<b>\d{1,3})(?:[-–](?P<c>\d{1,3}))?(?![-–\d])"
#: The sentence ends or turns after a record; after a score comes "up", "down".
_AFTER_RECORD = (r"(?=\s*(?:[.,;!?]|$)|\s+(?:and|but|with|since|this season|through"
                 r"|at home|on the (?:road|season|year)"
                 r"|after (?:beating|losing|winning|falling|dropping|an? (?:\d{1,3}[-–]\d{1,3} )?(?:win|loss|defeat)))\b)")
_RECORD_SHAPES = (
    # "They are 5-9", "The Cowboys are now 5-9": a name is never the
    # sentence's first word alone, where "Tickets" wears a capital too.
    re.compile(r"(?:\b(?:[Tt]hey|[Ww]e)\s+are|\b(?:They|We|they|we)['’]re"
               r"|(?<=\w )[A-Z][\w'’]*\s+are)\s+(?:now\s+|just\s+|still\s+)?"
               + _FIGURES + _AFTER_RECORD),
    # "Dallas fell to 5-9", "to improve to 10-3", "..., falling to 5-9".
    re.compile(r"(?:\b(?P<subject>[Tt]hey|[Ww]e|[A-Z][\w'’]*)\s+(?:have\s+|has\s+|had\s+)?"
               r"(?:improved|fell|fallen|dropped|moved)|\bto improve|,\s+(?:improving|falling|dropping))"
               r"\s+to\s+(?:just\s+)?" + _FIGURES + _AFTER_RECORD),
    # "a 5-9 start".
    re.compile(r"(?<=\ba )" + _FIGURES + r"(?=\s+(?:start|team|season)\b)"),
)
#: Sentence openers that fall *to* a figure and are nobody's record.
_NOT_A_TEAM = frozenset("odds chances scores support approval turnout prices rates "
                        "temperatures temps lead ratio margin it that this".split())

#: Three numbers in a row that are not a record: "a 1-2-3 inning".
_TRIPLE = re.compile(r"\b(\d{1,2})-(\d{1,2})-(\d{1,2})\b(?![-\d])")
#: A phone number, read digit by digit in its three groups.
_PHONE = re.compile(r"(?<![\d-])\(?(\d{3})\)?[-. ](\d{3})[-.](\d{4})(?![\d-])")
#: "2019-2023", "the 2024-25 season".
_YEAR_RANGE = re.compile(r"\b(1[1-9]\d\d|20\d\d)[-–](1[1-9]\d\d|20\d\d|\d\d)\b(?![-\d])")
#: "9/11", "24/7", "1/2" - never a full date with a second slash.
_SLASH = re.compile(r"(?<![\d/])(\d{1,2})/(\d{1,2})(?![\d/])")
_FRACTIONS = {(1, 2): "one half", (1, 3): "one third", (2, 3): "two thirds",
              (1, 4): "one quarter", (3, 4): "three quarters"}
#: A whole number and a fraction ("4-1/4 percent", "5 1/2", "4¼"), or a
#: fraction of a percent. Read before percents and pairs: "4 to 4-1/4 percent",
#: as the Fed writes its range, was said "four to four to one/four percent"
#: (§980).
_MIXED = re.compile(r"(?<![\d/.,-])(\d{1,3})(?:[- ](1/2|1/3|2/3|1/4|3/4)(?![\d/])|([½⅓⅔¼¾]))(\s*%)?")
_PART_PERCENT = re.compile(r"(?<![\d/])(1/2|1/3|2/3|1/4|3/4)(?:(\s*%)|(?=\s*(?:percent|per cent)\b))")
_AND_A = {"1/2": "a half", "1/3": "a third", "2/3": "two thirds",
          "1/4": "a quarter", "3/4": "three quarters",
          "½": "a half", "⅓": "a third", "⅔": "two thirds",
          "¼": "a quarter", "¾": "three quarters"}
#: A minus sign in front of a number, not a hyphen inside a word ("COVID-19").
_NEGATIVE = re.compile(r"(?<![\w)\]])[-−](?=\d)")
_SPECIAL = [(re.compile(r"\b401\(k\)", re.I), "four oh one K")]
#: "49ers", "76ers": the number and its ending are one word.
_NUMBER_ERS = re.compile(r"\b(\d{1,3})ers\b")
_PAIR = re.compile(r"\b(\d{1,3})" + _DASH + r"(\d{1,3})\b(?![-–—\d])")
_YEAR = re.compile(r"\b(1[1-9]\d\d|20\d\d)\b(?!\s*(?:,\d|\.\d))")
#: A decimal, its whole part grouped or not ("48,712.35", §925: it was read
#: as an integer and then ".35"); a full stop after it ends the sentence and
#: is not a second decimal point.
_DECIMAL = re.compile(r"(?<![\d.,])((?:\d{1,3}(?:,\d{3})+|\d+)\.\d+)(?!\d|\.\d)(?=([A-Za-z])?)")
_INTEGER = re.compile(r"(?<![\d.A-Za-z])(" + _NUM + r")(?!\d)(?=([A-Za-z])?)")
#: Capital letters stuck to a number: "Q3", "F1", "G7", "B12" - and a
#: code (§288) such as a gene or protein, "ZBTB44", "CD4", "IL22", which the
#: voice was handed raw and hesitated over, halfway through a first line.
#: Only letters with no vowel among them are spelled: "COP29" and "COVID19"
#: are said as words, as "NATO" is.
_LETTER_NUMBER = re.compile(
    r"\b(?:([A-Z])(\d{1,2})|([B-DF-HJ-NP-TV-Z]{2,5})(\d{1,3}))\b")
#: A full date written with slashes, American order: "9/27/2026".
_DATE = re.compile(r"(?<![\d/])(\d{1,2})/(\d{1,2})/(\d{4}|\d{2})(?![\d/])")
_MONTHS = ["January", "February", "March", "April", "May", "June", "July",
           "August", "September", "October", "November", "December"]

#: A word after a four-digit number that makes it a count, not a year. A
#: list rather than "any word ending in s", which took "is", "was", "his" and
#: "results" and read "In 2024 his team" as "two thousand twenty-four".
_COUNTED = re.compile(r"\s+(?:people|persons|yards|feet|miles|meters|metres|"
                      r"kilometers|kilometres|acres|tons|tonnes|points|votes|"
                      r"jobs|troops|homes|houses|fans|dollars|euros|pounds|"
                      r"units|cars|workers|employees|students|cases|deaths|"
                      r"calories|followers|members|residents|copies|visitors|"
                      r"games|runs|hits|steps|words|pages|years|days|hours|"
                      r"minutes|seconds|times|of\s+(?:them|those|these))\b", re.I)
#: A word before one that makes it a year whatever follows.
_YEAR_BEFORE = re.compile(r"\b(?:in|since|from|by|until|till|of|during|before|"
                          r"after|circa|around|early|late|mid|summer|winter|"
                          r"spring|fall|autumn|January|February|March|April|May|"
                          r"June|July|August|September|October|November|"
                          r"December)\s*$", re.I)


#: Each currency sign's name, singular and plural (§925 added the three
#: after the dollar: "€4.5bn" reached the voice as "€four point five bn").
_CURRENCIES = {"$": ("dollar", "dollars"), "€": ("euro", "euros"),
               "£": ("pound", "pounds"), "¥": ("yen", "yen")}


def _money(m: re.Match) -> str:
    one, many = _CURRENCIES[m.group(1)]
    whole, cents, scale = m.group(2), m.group(3), (m.group(4) or "").lower()
    scale = {"k": "thousand", "m": "million", "mn": "million", "b": "billion",
             "bn": "billion"}.get(scale, scale)
    if scale:
        amount = decimal(whole + ("." + cents if cents else ""))
        return f"{amount} {scale} {many}"
    n = int(whole.replace(",", ""))
    out = cardinal(n) + (" " + one if n == 1 else " " + many)
    if cents and int(cents):
        out += " " + cardinal(int(cents.ljust(2, "0")))
    return out


def _unit(m: re.Match) -> str:
    number, spaced, glued = m.group(1), m.group(2), m.group(3)
    unit = spaced or glued
    after = m.string[m.end():]
    if unit == "s" and "." not in number:
        return m.group(0)
    if unit == "x":
        return number + (" by " if after[:1].isdigit() else " times")
    if unit == "m" and _MILLION_AFTER.match(after):
        return number + " million"
    one, many = _UNITS[unit]
    return number + " " + (one if number == "1" else many)


def _percent_range(m: re.Match) -> str:
    return decimal(m.group(1)) + " to " + decimal(m.group(2)) + " percent"


def _decimal_range(m: re.Match) -> str:
    return decimal(m.group(1)) + " to " + decimal(m.group(2))


def _feet_inches(m: re.Match) -> str:
    inches = int(m.group(2))
    if inches > 11:
        return m.group(0)
    return cardinal(int(m.group(1))) + " foot" + (" " + cardinal(inches) if inches else "")


def _percent(m: re.Match) -> str:
    return decimal(m.group(1) + ("." + m.group(2) if m.group(2) else "")) + " percent"


def _ordinal(m: re.Match) -> str:
    return ordinal(int(m.group(1)))


def _decade_word(tens: int) -> str:
    return "tens" if tens == 1 else _TENS[tens].replace("y", "ies")


def _decade(m: re.Match) -> str:
    if m.group(3) is not None:
        tens = int(m.group(3))
        return _decade_word(tens) if tens >= 1 else m.group(0)
    century, tens = int(m.group(1)), int(m.group(2))
    if tens == 0:
        return "two thousands" if century == 20 else cardinal(century) + " hundreds"
    return cardinal(century) + " " + _decade_word(tens)


def _meridiem(letter: str) -> str:
    return " A M" if letter.lower() == "a" else " P M"


def _stop(m: re.Match) -> str:
    """The full stop a "p.m." swallowed, when it was also the sentence's."""
    return "." if m.group(0).endswith(".") and not m.string[m.end():].strip() else ""


def _time(m: re.Match) -> str:
    hour, minute, ampm = int(m.group(1)), int(m.group(2)), m.group(3)
    if minute > 59:
        return m.group(0)
    if hour > 24:
        # Not a clock: a duration, "a 25:00 5K".
        return cardinal(hour) + (" " + cardinal(minute) if minute else " minutes")
    if minute == 0:
        spoken = cardinal(hour) + ("" if ampm else " o'clock")
    elif minute < 10:
        spoken = cardinal(hour) + " oh " + cardinal(minute)
    else:
        spoken = cardinal(hour) + " " + cardinal(minute)
    return spoken + (_meridiem(ampm) + _stop(m) if ampm else "")


def _hour_ampm(m: re.Match) -> str:
    hour = int(m.group(1))
    if hour > 12:
        return m.group(0)
    return cardinal(hour) + _meridiem(m.group(2)) + _stop(m)


def _record(m: re.Match) -> str:
    parts = [cardinal(int(g)) for g in m.groups() if g is not None]
    if len(parts) == 3:
        return f"{parts[0]}, {parts[1]} and {parts[2]}"
    return f"{parts[0]} and {parts[1]}"


def _record_words(m: re.Match) -> str:
    """The match with its figures said as a record (§974)."""
    found = m.groupdict()
    figures = [int(found[g]) for g in "abc" if found.get(g)]
    if (found.get("subject") or "").lower() in _NOT_A_TEAM or sum(figures) == 100:
        return m.group(0)                      # "They are 50-50", "60-40"
    parts = [cardinal(n) for n in figures]
    said = (" and ".join(parts) if len(parts) == 2
            else f"{parts[0]}, {parts[1]} and {parts[2]}")
    return m.group(0)[:m.start("a") - m.start()] + said


def _triple(m: re.Match) -> str:
    return ", ".join(cardinal(int(g)) for g in m.groups())


def _phone(m: re.Match) -> str:
    return ", ".join(" ".join(_ONES[int(d)] for d in g) for g in m.groups())


def _year_range(m: re.Match) -> str:
    first, second = m.group(1), m.group(2)
    tail = year(int(second)) if len(second) == 4 else cardinal(int(second))
    return year(int(first)) + " to " + tail


def _slash(m: re.Match) -> str:
    a, b = int(m.group(1)), int(m.group(2))
    return _FRACTIONS.get((a, b)) or f"{cardinal(a)} {cardinal(b)}"


def _mixed(m: re.Match) -> str:
    return f"{cardinal(int(m.group(1)))} and {_AND_A[m.group(2) or m.group(3)]}" + (
        " percent" if m.group(4) else "")


def _part_percent(m: re.Match) -> str:
    return _FRACTIONS[tuple(int(n) for n in m.group(1).split("/"))] + (
        " percent" if m.group(2) else "")


def _pair(m: re.Match) -> str:
    return cardinal(int(m.group(1))) + " to " + cardinal(int(m.group(2)))


def _number_ers(m: re.Match) -> str:
    words = cardinal(int(m.group(1)))
    return words + ("rs" if words.endswith("e") else "ers")


def _letter_number(m: re.Match) -> str:
    if m.group(1):
        return m.group(1) + " " + cardinal(int(m.group(2)))
    # Letter by letter, as "ZBTB 44" already read: "Z B T B forty-four".
    return " ".join(m.group(3)) + " " + cardinal(int(m.group(4)))


def _date(m: re.Match) -> str:
    month, day, yr = int(m.group(1)), int(m.group(2)), m.group(3)
    if not (1 <= month <= 12 and 1 <= day <= 31):
        return m.group(0)
    full = int(yr) if len(yr) == 4 else 2000 + int(yr)
    return f"{_MONTHS[month - 1]} {ordinal(day)}, {year(full)}"


def _spaced(words: str, m: re.Match) -> str:
    """A number glued to a unit ("3.5mm", "1.5x") keeps a space before it."""
    return words + (" " if m.group(2) else "")


def _year(m: re.Match) -> str:
    tail = m.string[m.end():m.end() + 24]
    head = m.string[max(0, m.start() - 24):m.start()]
    if _COUNTED.match(tail) and not _YEAR_BEFORE.search(head):
        return cardinal(int(m.group(1)))
    return year(int(m.group(1)))


def _integer(m: re.Match) -> str:
    return _spaced(cardinal(int(m.group(1).replace(",", ""))), m)


#: Dashes used as punctuation (§576). Chatterbox's own clean-up
#: (`chatterbox.tts.punc_norm`, run inside every `generate`) turns "—" and
#: "–" into "-" *after* it has softened " - " into a comma, so "won—again—on
#: Sunday" reached the model as "won-again-on Sunday", three words glued into
#: one, and "won – again" as "won - again". Here they become what a reader
#: hears: a comma's pause. An unspaced en dash between words
#: ("Paris–Roubaix") is a space. Number ranges are words before this runs.
_EM_DASH = re.compile(r"\s*—+\s*")
_SPACED_DASH = re.compile(r"\s+[-–]+\s+")
_EN_DASH = re.compile(r"(?<=\w)–(?=\w)")
_COMMA_TIDY = [(re.compile(r"\s+,"), ","), (re.compile(r",(\s*,)+"), ","),
               (re.compile(r",\s*([.!?;:])"), r"\1"), (re.compile(r"^\s*,\s*"), "")]


def _dashes(text: str) -> str:
    text = _EM_DASH.sub(", ", text)
    text = _SPACED_DASH.sub(", ", text)
    text = _EN_DASH.sub(" ", text)
    text = text.replace("–", ", ")
    for pattern, put in _COMMA_TIDY:
        text = pattern.sub(put, text)
    return text


# ---------------------------------------------------------------------------
# What was still misread (§985), said right with `VOICE_SPEAKABLE_TEXT` on
# ---------------------------------------------------------------------------
_LARGE = r"(?:\s?(" + _SCALE_WORDS + r"|[kKmMbB]n?)\b)?"
#: "$3-$4 billion", "$900 million-$1.2 billion", "$20-25": said "three dollars-four
#: billion dollars". The scale before the dash, when there is none, is the one after.
#: With "to" only where the first amount leans on the second's scale ("$3 to $4
#: billion"): in "rose $3 to $47" the two are different amounts.
_MONEY_RANGE = re.compile(r"([$€£¥])\s?(" + _FIGURE + r")" + _LARGE + _DASH
                          + r"(?:\1\s?)?(" + _FIGURE + r")" + _LARGE
                          + r"(?![\d%]|\s?percent)")
_MONEY_TO = re.compile(r"([$€£¥])\s?(" + _FIGURE + r")()\s+to\s+\1\s?(" + _FIGURE
                       + r")\s?(" + _SCALE_WORDS + r"|[kKmMbB]n?)\b")
#: "a $4.2 billion deal": one dollar figure describing a thing is singular,
#: "a four point two billion dollar deal". Only after "a" or "an", and never
#: before a word that starts something else ("a $4 billion in new money").
_MONEY_ADJECTIVE = re.compile(
    r"(\b[Aa]n?\s+(?:(?:record|further|new|single|reported|total)\s+)?)([$€£¥])\s?("
    + _FIGURE + r")" + _LARGE + r"(?=[- ](?!(?:" + _SCALE_WORDS[3:-1] + r"|a|an|and|as|at|by|for|from|in|into|is|it|of|on|or"
    r"|over|per|that|the|this|to|up|was|with|each|more|less|he|she|they|we)\b)[a-z])")
#: "$0.35", "35¢": cents, not "zero dollars thirty-five". "$1.05" was "one
#: dollar five". Never before a scale: "$0.35 billion".
_CENTS = re.compile(r"\$\s?(\d+)\.(\d\d)(?![\d.]*\d)(?!\s?(?:" + _SCALE_WORDS + r"|[kKmMbB]n?\b))")
_CENT_SIGN = re.compile(r"(?<![\d.,])(?:(" + _FIGURE + r")" + _DASH + r")?(" + _FIGURE + r")\s?¢")
#: "$3.459" a gallon: past two places it is a decimal, not dollars and cents.
_FINE_MONEY = re.compile(r"([$€£¥])\s?(\d+\.\d{3,})(?!\d|\.\d|\s?(?:" + _SCALE_WORDS
                         + r"|[kKmMbB]n?)\b)")
_MONTH_NAME = (r"(January|February|March|April|May|June|July|August|September|October"
               r"|November|December)")
#: "December 3" is "December third". Not a count that happens to follow a
#: month ("In December 12 teams"), a percentage, a clock or a year.
_MONTH_DAY = re.compile(
    r"(?<![\w-])" + _MONTH_NAME
    + r"\s+(\d{1,2})(?:(\s*[-–]\s*|\s+(?:to|through|and)\s+(?=\d\d?(?:[.,;:!?]\D|\W*$)))(\d{1,2}))?"
    r"(?![\d:%/]|[.,]\d|st\b|nd\b|rd\b|th\b|[-–]\d|\s*(?:percent|" + _SCALE_WORDS + r")\b)")
_MONTH_AS_WHEN = re.compile(r"\b(?:in|during|last|this|next|early|late|mid)[\s-]+$", re.I)
#: ".25 percent" and ".25%" - said ".twenty-five percent" - ".312" and ".5".
_BARE_DECIMAL = re.compile(r"(?<![\w.,)$€£¥])\.(\d+)(?!\d|\.\d)(\s?(?:%|percent\b))?")
_MEASURED = re.compile(r"\s*-?(?:inch|mile|second|ounce|gram|liter|meter|pound|of an?\b)", re.I)
#: A sign in front of a percentage or money: "-0.4%" was "-zero point four".
#: Never the dash of a range, "4.25% -4.50%" or "3 -4%".
_SIGN = re.compile(r"(?<![\w)\]%])(?<![\d%] )([-−+])(?=[$€£¥]\d|" + _FIGURE + r"\s?(?:%|percent\b))")
_PLUS = re.compile(r"(?<![\w)])\+(?=\d)")
_AND_MORE = re.compile(r"(?<=\d)\+(?![\d\w])")
_ABOUT = re.compile(r"(?<!\w)~\s?(?=[$€£¥]?\d)")
_HASH = re.compile(r"(?<![\w&])#(?=\d)")
_HALVES = {"½": "half", "¼": "quarter", "¾": "three quarters", "⅓": "third", "⅔": "two thirds"}
#: A fraction with no whole number before it; "4½" is `_MIXED`'s (§980), and
#: "4 ½" is closed up for it.
_VULGAR = re.compile(r"(?<![\d½¼¾⅓⅔])([½¼¾⅓⅔])(\s*%)?")
_MIXED_APART = re.compile(r"(?<=\d)\s(?=[½¼¾⅓⅔])")
#: A race or a lap: "1:27.4", said "one twenty-seven.four".
_LAP = re.compile(r"(?<![\d:])(\d{1,2}):([0-5]\d)\.(\d{1,3})(?!\d)")
#: A marathon or a flight: "2:01:09", said "two oh one:nine" (§995).
_DURATION = re.compile(r"(?<![\d:])(\d{1,2}):([0-5]\d):([0-5]\d)(?![\d:]|\.\d)")
#: "US$5", said "USfive dollars" (§995). Other dollars keep their letter: whose
#: they are matters, and dropping it would say something untrue.
_US_DOLLARS = re.compile(r"\bUS\$(?=\s?\d)")
#: "a .45 caliber pistol" is "forty-five", not "point four five" (§995).
_CALIBER = re.compile(r"(?<![\w.])\.(22|25|32|38|40|44|45|50)(?=[- ](?:caliber|calibre|rifle|pistol"
                      r"|handgun|revolver|Magnum|magnum|rounds?|bullets?|cartridges?|gun)\b)")
_LETTER_PAIR = re.compile(r"\b([A-Z])/([A-Z])\b")
_YEARS_SHORT = re.compile(r"(?<=\d)-yr\b")
_FORMULAS = re.compile(r"\b(CO2|H2O|MI5|MI6)\b")
_FORMULA_WORDS = {"CO2": "C O two", "H2O": "H two O", "MI5": "M I five", "MI6": "M I six"}
#: The six tickers `SAID_AS_LETTERS` holds, which are never anything else, as
#: the company a person would say. In brackets after its name, one is dropped.
_TICKERS = {"NVDA": "Nvidia", "AAPL": "Apple", "TSLA": "Tesla", "GOOGL": "Alphabet",
            "MSFT": "Microsoft", "AMZN": "Amazon"}
_TICKER = r"(" + "|".join(_TICKERS) + r")\b"
_TICKER_ASIDE = re.compile(r"\s*\((?:(?:NASDAQ|Nasdaq|NYSE):\s?)?" + _TICKER + r"\)")
_TICKER_ALONE = re.compile(r"(?<![\w$])\$?" + _TICKER)


def _large(scale) -> str:
    return {"k": "thousand", "m": "million", "mn": "million", "b": "billion",
            "bn": "billion"}.get((scale or "").lower(), (scale or "").lower())


def _fine_money(m: re.Match) -> str:
    return decimal(m.group(2)) + " " + _CURRENCIES[m.group(1)][1]


def _money_range(m: re.Match) -> str:
    sign, low, scale, high, scale_after = m.groups()
    if not scale_after and (scale or "." in low or "." in high):
        # "$3.50-$4.25", "$5 million to 6": two amounts, each said whole.
        both = f"{sign}{low}{' ' + _large(scale) if scale else ''} to {sign}{high}"
        return _MONEY.sub(_money, _CENTS.sub(_cents, _FINE_MONEY.sub(_fine_money, both)))
    first = decimal(low) + (" " + _large(scale) if scale and _large(scale) != _large(scale_after) else "")
    return (first + " to " + decimal(high)
            + (" " + _large(scale_after) if scale_after else "") + " " + _CURRENCIES[sign][1])


def _money_adjective(m: re.Match) -> str:
    before, sign, figure, scale = m.groups()
    if not scale and "." in figure:
        cents = re.fullmatch(r"0\.(\d\d)", figure)
        if sign == "$" and cents and int(cents.group(1)):
            return before + cardinal(int(cents.group(1))) + " cent"   # "a $0.35 dividend"
        return m.group(0)                      # "a $5.50 ticket"
    return (before + decimal(figure) + (" " + _large(scale) if scale else "")
            + " " + _CURRENCIES[sign][0])


def _cents(m: re.Match) -> str:
    dollars, cents = int(m.group(1)), int(m.group(2))
    if not cents or (dollars and cents > 9):
        return m.group(0)                      # "$5.00", "$3.12": `_money` says them
    said = cardinal(cents) + (" cent" if cents == 1 else " cents")
    if not dollars:
        return said
    return cardinal(dollars) + (" dollar" if dollars == 1 else " dollars") + " and " + said


def _month_day(m: re.Match) -> str:
    month, day, join, last = m.group(1), int(m.group(2)), m.group(3) or "", m.group(4)
    head, tail = m.string[:m.start()], m.string[m.end():]
    if not 1 <= day <= 31 or (last and not day < int(last) <= 31):
        return m.group(0)
    if _COUNTED.match(tail) or (_MONTH_AS_WHEN.search(head) and re.match(r"\s+[a-z]", tail)):
        return m.group(0)
    return month + " " + ordinal(day) + (
        (join if join.strip().isalpha() else " to ") + ordinal(int(last)) if last else "")


def _bare_decimal(m: re.Match) -> str:
    digits, percent = m.group(1), m.group(2)
    if percent or len(digits) != 3 or digits[0] == "0" or _MEASURED.match(m.string[m.end():]):
        return "point " + " ".join(_ONES[int(d)] for d in digits) + (" percent" if percent else "")
    # Three figures are an average: ".312" is "three twelve", ".305" "three oh five".
    hundreds, rest = _ONES[int(digits[0])], int(digits[1:])
    return hundreds + (" hundred" if not rest else (" oh " if rest < 10 else " ") + cardinal(rest))


def _vulgar(m: re.Match) -> str:
    part = _HALVES[m.group(1)]
    return (part if " " in part else "one " + part) + (" percent" if m.group(2) else "")


def _lap(m: re.Match) -> str:
    seconds = int(m.group(2))
    return (cardinal(int(m.group(1))) + (" oh " if seconds < 10 else " ") + cardinal(seconds)
            + " point " + " ".join(_ONES[int(d)] for d in m.group(3)))


def _duration(m: re.Match) -> str:
    parts = [cardinal(n) + " " + unit + ("" if n == 1 else "s")
             for n, unit in zip(map(int, m.groups()), ("hour", "minute", "second")) if n]
    return " and ".join(filter(None, (", ".join(parts[:-1]), *parts[-1:]))) or m.group(0)


def _still_misread(text: str) -> str:
    """Every shape above, before the ordinary rules see the figures. Order
    matters: a range is read before the amounts in it, a sign before its number."""
    out = _TICKER_ASIDE.sub("", text)
    out = _TICKER_ALONE.sub(lambda m: _TICKERS[m.group(1)], out)
    out = _FORMULAS.sub(lambda m: _FORMULA_WORDS[m.group(1)], out)
    out = _LETTER_PAIR.sub(r"\1 \2", out)
    out = _YEARS_SHORT.sub("-year", out)
    out = _HASH.sub("number ", out)
    out = _ABOUT.sub("roughly ", out)
    out = _VULGAR.sub(_vulgar, _MIXED_APART.sub("", out))
    out = _LAP.sub(_lap, _DURATION.sub(_duration, out))
    out = _CALIBER.sub(lambda m: cardinal(int(m.group(1))), _US_DOLLARS.sub("$", out))
    out = _MONEY_RANGE.sub(_money_range, out)
    out = _MONEY_TO.sub(_money_range, out)
    out = _MONEY_ADJECTIVE.sub(_money_adjective, out)
    out = _SIGN.sub(lambda m: "plus " if m.group(1) == "+" else "minus ", out)
    out = _CENTS.sub(_cents, out)
    out = _FINE_MONEY.sub(_fine_money, out)
    out = _CENT_SIGN.sub(lambda m: (decimal(m.group(1)) + " to " if m.group(1) else "") + decimal(m.group(2))
                         + (" cent" if m.group(2) == "1" else " cents"), out)
    out = _BARE_DECIMAL.sub(_bare_decimal, out)
    out = _PLUS.sub("plus ", out)
    out = _AND_MORE.sub(" plus", out)
    return _MONTH_DAY.sub(_month_day, out)


def strict() -> bool:
    """`VOICE_SPEAKABLE_TEXT` (§974), read at each call."""
    try:
        from config import settings

        return bool(settings.speakable_text)
    except Exception:  # noqa: BLE001
        return False


#: A script's own part names (`structured_script.ALIASES` and the plan's
#: list), which a writer sometimes types as a line of the script: "The
#: angle." was heard as a sentence of its own (§974). Whole sentences only,
#: and only names no story uses that way - "The end.", "The lead." and "The
#: hook." may be a story's own words and are left out.
_LABEL = (r"(?:the\s+)?(?:angle|lede|nut\s*[- ]?\s*(?:graf|graph|paragraph)"
          r"|body(?:\s+(?:points|text|paragraphs?))?|close|closing|kicker"
          r"|outro|intro|conclusion)")
_LABEL_SENTENCE = re.compile(rf"^\W*{_LABEL}(?:\s+(?:one|two|three|\d))?\W*$", re.I)
#: "Angle: Dallas is back." keeps its sentence. Only the two names that mean
#: nothing outside a newsroom, and "Angle": "The close: 48,000" is markets.
_LABEL_LEAD = re.compile(
    r"^\W*(?:the\s+)?(?:lede|nut\s*[- ]?\s*(?:graf|graph)|angle)\s*[:–—]\s*(?=\w)", re.I)


def without_label(sentence: str) -> str:
    """`sentence` without a script's part name: "" when it is only one.
    Pure: whether to use it is the caller's (`strict`)."""
    text = str(sentence or "")
    if _LABEL_SENTENCE.match(text):
        return ""
    lead = _LABEL_LEAD.match(text)
    if not lead:
        return text
    rest = text[lead.end():]
    return rest[:1].upper() + rest[1:]


#: §925 (`rule:voice-text-is-words`): what the voice may be handed after
#: `speakable`. Letters, apostrophes, in-word hyphens, spaces and . , ? !;
#: quotes and brackets are silent; colons, semicolons and ellipses are turned
#: into pauses by Chatterbox's own clean-up (`punc_norm`), so they are words'
#: punctuation too. Anything else - a digit, "=", "°", "€", "+", "/" - is
#: residue.
_ALLOWED_MARKS = set(".,?!'’‘\"“”()[]:;…") | {" "}


def residue(text: str) -> list:
    """The tokens in `text` (as handed to the voice) holding something that
    is not a word or its punctuation, each once, in order. Pure; never
    raises."""
    found: list = []
    try:
        for token in (text or "").split():
            core = token
            bad = False
            for i, ch in enumerate(core):
                if ch.isalpha() or ch in _ALLOWED_MARKS:
                    continue
                if ch == "-" and 0 < i < len(core) - 1 \
                        and core[i - 1].isalpha() and core[i + 1].isalpha():
                    continue
                bad = True
                break
            if bad and token not in found:
                found.append(token)
    except Exception:  # noqa: BLE001 - a report is never worth an episode
        return []
    return found


def speakable(text: str) -> str:
    """`text` with numbers and abbreviations written as they are said.

    Only ever applied to what the voice is given. Never raises; on any
    surprise the text goes to the voice as it was.
    """
    if not text:
        return text
    try:
        out = text
        for pattern, words in _SPOKEN_ABBREVIATIONS:
            out = pattern.sub(words, out)
        for pattern, words in _SPECIAL:
            out = pattern.sub(words, out)
        out = _MONTH_ABBREVIATION.sub(lambda m: _MONTH_NAMES[m.group(1)], out)
        out = _STREET.sub(lambda m: m.group(1) + " Street" + ("." + m.group(2) if m.group(2) is not None else ""), out)
        out = _SAINT.sub("Saint", out)
        out = _SUFFIX.sub(lambda m: (" Junior" if m.group(1) == "Jr" else " Senior") + ("." + m.group(2) if m.group(2) is not None else ""), out)
        out = _FEET_INCHES.sub(_feet_inches, out)
        if strict():
            out = _still_misread(out)
        out = _EQUALS.sub(" equals ", out)
        out = _AMPERSAND.sub(_ampersand, out)
        out = _ROMAN.sub(_roman, out)
        out = _PHONE.sub(_phone, out)
        out = _DATE.sub(_date, out)
        out = _NUMBER_ERS.sub(_number_ers, out)
        out = _LETTER_NUMBER.sub(_letter_number, out)
        out = _MONEY.sub(_money, out)
        out = _MIXED.sub(_mixed, out)
        out = _PART_PERCENT.sub(_part_percent, out)
        out = _PERCENT_RANGE.sub(_percent_range, out)
        out = _PERCENT.sub(_percent, out)
        out = _DECIMAL_RANGE.sub(_decimal_range, out)
        out = _BY.sub(r"\1 by ", out)
        out = _UNIT.sub(_unit, out)
        out = _ORDINAL.sub(_ordinal, out)
        out = _DECADE.sub(_decade, out)
        out = _SHORT_DECADE.sub(lambda m: _decade_word(int(m.group(1))), out)
        out = _TIME.sub(_time, out)
        out = _HOUR_AMPM.sub(_hour_ampm, out)
        out = _YEAR_RANGE.sub(_year_range, out)
        out = _RECORD.sub(_record, out)
        if strict():
            for shape in _RECORD_SHAPES:
                out = shape.sub(_record_words, out)
        out = _TRIPLE.sub(_triple, out)
        out = _PAIR.sub(_pair, out)
        out = _SLASH.sub(_slash, out)
        out = _YEAR.sub(_year, out)
        out = _NEGATIVE.sub("minus ", out)
        out = _DECIMAL.sub(lambda m: _spaced(decimal(m.group(1)), m), out)
        out = _INTEGER.sub(_integer, out)
        # Abbreviations last, so the "A M" and "P M" written above, and any
        # letters a number rule produced, are not re-read.
        out = _DOTTED.sub(_dotted, out)
        out = _SOUNDED.sub(lambda m: SPELLED_AS_SOUNDED[m.group(1).lower()], out)
        out = _CAPS.sub(_caps, out)
        out = _dashes(out)
        return out
    except Exception:  # noqa: BLE001 - the voice still gets words
        return text
