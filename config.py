"""Central configuration.

Every value can be overridden with an environment variable so the app can be
tuned without touching code (12-factor style).
"""
from __future__ import annotations

import os
import pathlib
from dataclasses import dataclass, field

import credentials
import spend_guard
import voice_store
import website_episodes as website_episodes_mod
from paths import data_path


def shared_env_path() -> pathlib.Path:
    """The per-machine settings file, alongside the shared voice store.

    `~/.fam/env` is deliberately outside any project folder. A key kept in a
    project `.env` is lost every time the app is unpacked somewhere new, and
    the workaround for that is pasting the key again - into a terminal, into a
    chat, into whatever is to hand. One file per machine, set once.
    """
    override = os.environ.get("FAM_ENV_FILE")
    if override:
        return pathlib.Path(override).expanduser()
    return pathlib.Path.home() / ".fam" / "env" if pathlib.Path.home() else pathlib.Path(".fam-env")


def key_source() -> str:
    """Where the key in force came from. A key that works is not much comfort
    when you cannot tell which file the app actually read.

    A secrets provider is asked about first because it is the one source that
    is not a file you can go and look at, so it is the one worth naming.
    """
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return "nowhere - no key is set"
    if "ANTHROPIC_API_KEY" in credentials.SOURCES:
        return credentials.SOURCES["ANTHROPIC_API_KEY"]
    project = pathlib.Path(__file__).resolve().parent / ".env"
    for path, label in ((project, "the project .env"), (shared_env_path(), str(shared_env_path()))):
        try:
            if any(line.strip().lstrip("export ").startswith("ANTHROPIC_API_KEY=")
                   for line in path.read_text().splitlines()):
                return label
        except (OSError, UnicodeDecodeError):
            continue
    return "the environment"


def _dotenv_values() -> dict[str, str]:
    """Read the .env files without applying them.

    Parsed separately from being applied for one reason: `FAM_SECRETS` may
    itself be set in a .env, and the secrets provider has to run *before* the
    files are applied so that a real environment variable still outranks it.
    Reading first and applying after is what lets both be true.

    The shell scripts source .env before starting the server, so for a long
    time nothing in Python needed to. Then `python app.py` - which app.py
    itself offers, in its __main__ block - started the server without it, the
    key was invisible, and the app fell back to the canned demo script while
    .env sat there with a perfectly good key in it. Reading it here means the
    key is found however the app is started.
    """
    # Tests must not change result because of what is in a developer's .env -
    # a key there would flip the app out of demo mode mid-suite. conftest.py
    # sets this before anything imports config.
    if os.environ.get("FAM_IGNORE_DOTENV"):
        return {}
    lines: list[str] = []
    # ~/.fam/env first, project .env second, so the project can override the
    # machine-wide setting. The shared file exists for the same reason
    # ~/.fam/voices does: every new copy of the app is a fresh folder with no
    # .env in it, and re-pasting a key into each one is how keys get pasted
    # into the wrong places.
    for path in (shared_env_path(), pathlib.Path(__file__).resolve().parent / ".env"):
        try:
            lines += path.read_text().splitlines()
        except (OSError, UnicodeDecodeError):
            continue
    if not lines:
        return {}
    # Last occurrence wins, which is what `source .env` does. A loader that took
    # the first would disagree with the shell scripts about the same file - and
    # a .env that has been appended to twice (an old key, then the corrected
    # one) would authenticate with the wrong one, silently.
    found: dict[str, str] = {}
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, _, value = line.partition("=")
        name, value = name.strip(), value.strip()
        # Tolerate `export FOO=bar` and quoted values, which is what people
        # actually write in a .env.
        if name.startswith("export "):
            name = name[len("export "):].strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if name:
            found[name] = value
    return found


def _load_dotenv() -> None:
    """Resolve every credential, in the order that needs no human.

        1. the process environment    a platform dashboard, a CI secret, -e
        2. FAM_SECRETS               fetched now, so rotation needs no redeploy
        3. the project .env          a project pinning its own key
        4. ~/.fam/env                the per-machine store (PROBLEMS.md 53)

    A real environment variable always wins: nothing below it overwrites one,
    so `MODEL=... python app.py` still overrides every file and every provider.
    """
    values = _dotenv_values()
    # The provider can be named in a .env - that is how a laptop configures it
    # once - so lift that one variable before asking the provider anything.
    if credentials.PROVIDER_VAR in values and not os.environ.get(credentials.PROVIDER_VAR):
        os.environ[credentials.PROVIDER_VAR] = values[credentials.PROVIDER_VAR]
    # `FAM_IGNORE_DOTENV` silences the provider as well as the files. The name
    # says dotenv, but what conftest.py sets it for is "no ambient credentials
    # in this process", and a suite that shelled out to a developer's secrets
    # manager would be neither hermetic nor fast.
    #
    # A provider that is configured and cannot be read is loud and not fatal.
    # Not fatal, because the .env files below may still hold a usable key and
    # an app that refuses to start has answered a question nobody asked. Loud,
    # because the alternative is falling through to the canned script with no
    # reason given - the silent success this project has lost the most time to.
    #
    # Zero spend (staging, §172) is decided first and asks the provider
    # nothing: a secrets manager is where the paid keys live, so the one
    # deployment that must not hold them does not fetch them.
    zero_spend = spend_guard.wanted()[0]
    if not os.environ.get("FAM_IGNORE_DOTENV") and not zero_spend:
        try:
            credentials.load()
        except credentials.SecretsUnavailable:
            pass  # already logged, and reported by health and preflight
    for name, value in values.items():
        if name not in os.environ:
            os.environ[name] = value
    # After every source has been applied, so a key in a .env is removed too,
    # and before the pool is primed or `Settings` reads anything.
    spend_guard.apply()
    # Everything is now resolved, so the pool has its final contents. Publish
    # its head: `ANTHROPIC_API_KEYS` is a form only `credentials` reads, and a
    # deployment that set only that would otherwise have keys and send none.
    credentials.prime()


_load_dotenv()


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


#: How a researched episode gets its facts.
#:
#: **`perplexity` is the default since §357**, at the owner's direction
#: (`parallel` was, from §258): Perplexity's Search API retrieves first and
#: hands the writer an evidence packet to read, with `parallel` - a second,
#: independent index - as the second look and the first rung below it, and
#: GDELT as the free floor. The retrieval is a bounded, timed step this
#: codebase can measure.
#:
#: The default needs a credential (PERPLEXITY_API_KEY), and a deployment
#: without one falls to Parallel, then GDELT (when `GDELT=1`). The app says
#: so at startup and on every /api/health, because a missing credential
#: discovered on a listener's first researched question is the shape of
#: failure this project has paid for most.
#:
#: **`gdelt` is the keyless one** (§109). A retriever in its own right and the
#: ladder's floor: weaker than the web backends - an article index with no
#: passages - and available to a deployment with no retrieval credential.
#:
#: **A retired value is replaced, loudly, never refused.** `claude` (§135:
#: the model never searches the web for FAM) was a working value once, so a
#: deployment may still set it; it runs on the default backend and is told
#: so at startup and on /api/health, because a refusal would stop the server
#: booting on the deploy that removed it.
#:
#: Any other value outside this tuple is refused - at import by
#: `Settings.__post_init__`, and again at retrieval time by `research.retrieve`
#: - rather than falling back to one silently. What the *ladder* does when a
#: rung comes back empty is a different thing, and it is recorded on the
#: packet every time (`fell_back_from`).
RESEARCH_BACKENDS = ("parallel", "perplexity", "gdelt")

#: Values `RESEARCH_BACKEND` used to accept, run as the default instead.
#: "exa" since §279: the vendor is gone from the code, but a dashboard may
#: still name it, and refusing it would make the merge a server that will
#: not boot.
RETIRED_RESEARCH_BACKENDS = ("claude", "exa")

#: The ones among them that send a query to a paid search vendor (§258).
WEB_RESEARCH_BACKENDS = ("parallel", "perplexity")

#: What a deployment gets when it says nothing. Named rather than repeated as a
#: literal, for the same reason as DEFAULT_PIPELINE.
#: Perplexity since §357, at the owner's direction: on the §356 comparison it
#: matched Parallel's evidence and grades at half the search time, and its
#: terms let FAM keep what it returns (docs/PROVIDER_TERMS.md); Parallel's do
#: not. Parallel is now the second look.
DEFAULT_RESEARCH_BACKEND = "perplexity"

#: How long an episode is when nobody has said. A minute and a half (§332,
#: the owner's: "2 minutes feels too long and 1 minute feels too short"); it
#: was one since §305, two since §147, three before that.
#:
#: Named here because it was a literal `3` in about twenty places - every
#: endpoint's `Query` default, the client's two length controls, prefetch,
#: and half the tools - which is the shape a number takes when nobody can
#: change it without missing one. `DEPTH_BANDS` says what each band of minutes
#: is *for*; this says which one somebody who has expressed no preference
#: lands in.
DEFAULT_MINUTES = 1.5
#: The cheapest current model: the profile-photo check (§225) and, since
#: §261, the brief. §227 moved the brief, composer, placer and thumbnails
#: onto it; §249 moved them back to `MODEL` at the owner's direction; §261
#: moved the brief alone back, at medium effort.
SMALL_MODEL = "claude-haiku-5-5"
#: **What "no limit on the brief" is to a caller that must name one** (§602):
#: the Anthropic client's own request timeout, ten minutes. The brief itself
#: sets no limit (`EI_TIMEOUT_SECONDS=0`); the agent layer refuses a call
#: without one, so C3P0's half of the brief is given this.
NO_BRIEF_LIMIT_SECONDS = 600.0

#: How long every episode is that searchFAM did not ask for (§147, at the
#: owner's direction): myFAM, DailyFAM, the Trending bank and prefetch. Only
#: search offers a length; everything else is a minute and a half (§332; one
#: since §305, two before it), fixed in code and never in the environment,
#: because minutes are in the cache key and a background edition written at
#: one length and tapped at another is a whole edition nobody finds.
BROWSE_MINUTES = 1.5


def as_minutes(value, default=0):
    """A length in minutes, to the nearest half minute (§332).

    Minutes were whole numbers until the standard episode became a minute and
    a half, and they are in the cache key, the saved/shared/social rows and
    every endpoint. Every place that used to say `int(minutes)` says this
    instead: a whole length stays an `int`, so `1` and `1.0` are one key and
    every key written before §332 still matches; only a half minute is a
    float. Anything that is not a number is `default`.
    """
    try:
        halves = round(float(value) * 2)
    except (TypeError, ValueError, OverflowError):
        return default
    return halves // 2 if halves % 2 == 0 else halves / 2

#: The length at and under which an episode gets the configured evidence
#: packet unchanged (`research.packet_size`). Two, as it was when the browse
#: length was: §305 made browse episodes one minute and left search's
#: evidence exactly where it was, so a two-minute search is not handed a
#: source more than it had.
PACKET_BASE_MINUTES = 2

#: How much of an episode prefetch pays for in advance. See `prefetch_level`.
#: Named here rather than repeated as literals so "the levels" is one fact in
#: one place: `Settings`, `prefetch.LEVELS` and the tests all read it from here.
PREFETCH_LEVELS = ("brief", "script")

#: **There is no from-knowledge cover any more.** `ANSWER_FIRST` used to start
#: a second, tool-less model call that began speaking immediately while
#: research was still reading, and hand over mid-episode. It was deleted in
#: PROBLEMS.md §108, not switched off: the cover half wrote the first ten
#: seconds of every researched episode with no brief, no evidence and no idea
#: what the episode was about, which is exactly the "confusing opening" the
#: listener reported - and a knob left behind gets turned back on, which this
#: one was, by a line in `Dockerfile.gpu`.
#:
#: Nothing is spoken now until the writer holds the whole picture.


#: Which generation pipeline a request runs through.
#:
#: `phase6` is production and is `DEFAULT_PIPELINE` below: a character-bounded
#: script buffer between the model reader and the voice, so synthesis falling
#: behind can never stop the reader, and speech-sized chunks after the first.
#: The first chunk keeps its own latency path - the first complete speakable
#: thought, no word floor.
#:
#: `legacy` is the older path: `pipeline._start` pumps every sentence into a
#: bounded queue the synthesiser drains, one sentence per synthesis call, so a
#: slow voice stops the model reading. It is kept, and kept tested, for the
#: baseline half of a comparison run and for the equivalence suite. Nothing
#: selects it automatically.
#:
#: Both stay listed because rolling back must remain one environment variable
#: and a restart. A value outside this tuple is refused - at import by
#: `Settings.__post_init__`, and again at request time by `pipeline._phase6` -
#: rather than falling back to either.
STREAMING_PIPELINES = ("legacy", "phase6")

#: Which machine fills the one production voice slot. See `voice_backend`.
VOICE_BACKENDS = ("chatterbox", "remote", "none")

#: How the app reaches a remote voice. Both are the same worker image.
VOICE_TRANSPORTS = ("runpod", "http")

#: Whether FAM may find a worker for itself (`voice_control.ladder()`) or must
#: use only the address it was given. `off` is the pre-§112 behaviour.
VOICE_DISCOVERY = ("auto", "off")

#: What a deployment gets when it says nothing. Named rather than repeated as a
#: literal, so "the default" is one fact in one place: `Settings`, the health
#: report and the tests all read it from here.
DEFAULT_PIPELINE = "phase6"


@dataclass(frozen=True)
class Settings:
    # --- Claude -----------------------------------------------------------
    anthropic_api_key: str = field(
        default_factory=lambda: os.environ.get("ANTHROPIC_API_KEY", "")
    )
    # Speed IS the product here: the listener must hear an answer within about
    # a second. Opus with web search took 20-30s to produce its first sentence,
    # which no amount of clever buffering can disguise. Sonnet 5 answers from
    # what it knows almost immediately. MODEL=claude-opus-5 for depth over speed.
    model: str = field(default_factory=lambda: os.environ.get("MODEL", "claude-sonnet-5"))
    max_output_tokens: int = _env_int("MAX_OUTPUT_TOKENS", 16000)
    # HTTP/2 to api.anthropic.com is broken by some proxies and TLS-inspecting
    # middleboxes, which surfaces only as "Connection error". HTTP/1.1 is the
    # default here and is pinned explicitly in anthropic_client.py. Set
    # ANTHROPIC_HTTP2=1 (and `pip install h2`) to opt back in.
    anthropic_http2: bool = field(
        default_factory=lambda: os.environ.get("ANTHROPIC_HTTP2", "0") not in ("0", "false", "False", "")
    )
    # low | medium | high | xhigh | max. How much hidden reasoning the writing
    # call does before its first word.
    #
    # **`low`, at the owner's explicit direction (PROBLEMS.md §129)**, which
    # reverses §108's `high`. §108 raised it because openings were confused -
    # a model that "started talking before it had worked out what it was going
    # to say". But §108 made that change in the same commit that deleted the
    # from-knowledge cover half and the search tool on the writing call, and
    # the cover half is what wrote those openings; nothing ever separated what
    # effort bought from what the deletions bought. What `high` costs is hidden
    # thinking in front of the first word, none of it audible - by reading the
    # path the largest single wait on search, not yet measured (§128's
    # `episode timing` block is what measures it).
    #
    # What stays from §108 is everything about *order*: the writer still holds
    # the brief and the evidence before its first token, still carries no
    # tools, and the prompt still asks it to decide the whole piece before it
    # opens. Only the thinking budget for doing so is smaller.
    #
    # Unheard at `low` since the cover was removed - there is no key where this
    # was changed - so the openings are the first thing to listen to. `EFFORT`
    # in the environment overrides this, and `/api/health` says which is in
    # force (`writer_effort_source`), because a dashboard value left at `high`
    # would silently undo this change on every push.
    effort: str = field(default_factory=lambda: os.environ.get("EFFORT", "low"))
    # **The writer's own model: Haiku 5.5, at the owner's direction (§272)**,
    # at `EFFORT` (`low`). Its own setting rather than `MODEL`, on purpose:
    # `MODEL` is in every episode's cache key (`cache.cache_key`), so moving
    # it would orphan every kept episode and empty Trending searches; and
    # the composer, placer, thumbnails and the admin's questions stay on
    # `MODEL`. Not in the cache key, as the edition writer is not (§269): a
    # tap still finds the episode a previous writer wrote. One the account
    # cannot use is caught at boot and the writer falls back to `MODEL`.
    # `WRITER_MODEL=claude-sonnet-5` restores the Sonnet writer without a
    # deploy of code.
    writer_model: str = field(
        default_factory=lambda: os.environ.get("WRITER_MODEL") or SMALL_MODEL)
    # **The writer for the two editions alone** (§269): Trending and DailyFAM
    # write before anybody taps, so a cheaper writer can be tried there and
    # listened to before it goes near a listener who is waiting. Empty means
    # `MODEL` / `EFFORT`, which is what every edition was written with before.
    # Not in the cache key, on purpose: a tap must find the episode the
    # edition wrote, and the trial is that it does. Metering records the
    # model each episode was actually written on.
    edition_writer_model: str = field(
        default_factory=lambda: os.environ.get("EDITION_WRITER_MODEL", ""))
    # **The writer's effort where nobody waits: medium** (the owner,
    # 2026-11-18, §654, after Claude per episode rose; §522 had it at high):
    # the editions, the write-ahead and prefetch's script warms are written
    # before anybody taps, and all of them go out batched. searchFAM keeps
    # `EFFORT` (low), so the first word is not moved. `EDITION_WRITER_EFFORT`,
    # when set, still wins for an edition's episode. Not in the cache key.
    # `AHEAD_WRITER_EFFORT=high` restores §522.
    ahead_writer_effort: str = field(
        default_factory=lambda: os.environ.get("AHEAD_WRITER_EFFORT", "medium").strip())
    edition_writer_effort: str = field(
        default_factory=lambda: os.environ.get("EDITION_WRITER_EFFORT", ""))
    # Prompt caching on the writer's instructions (§179). The system prompt -
    # the house rules and the style example, ~2,500 tokens - is identical on
    # every writer call, so it is marked cacheable: a call inside the TTL of
    # the last one reads it at a tenth of the input price and starts sooner.
    # The words sent and the words written are unchanged. `PROMPT_CACHE=0`
    # sends the plain string, exactly as before. `PROMPT_CACHE_TTL` is `5m`
    # (a write costs 1.25x, pays for itself on the second call inside five
    # minutes) or `1h` (2x, needs three calls an hour).
    prompt_cache: bool = field(
        default_factory=lambda: os.environ.get("PROMPT_CACHE", "1")
        not in ("0", "false", "False"))
    prompt_cache_ttl: str = field(
        default_factory=lambda: os.environ.get("PROMPT_CACHE_TTL", "5m"))
    # **The writer's cache warmed at the tap** (§270, `writer_warm.py`): a
    # searched episode whose writer has not run for five minutes sends a
    # `max_tokens: 0` request beside its brief, so the writer's instructions
    # are cached by the time it asks. Only while somebody is listening; its
    # cost is about one cache read. `0` lets the writer read them cold.
    writer_warm: bool = field(
        default_factory=lambda: os.environ.get("WRITER_WARM", "1")
        not in ("0", "false", "False", ""))
    # always | auto | never. **The default is now `always`** - every episode is
    # researched before it is written.
    #
    # This reverses `auto`, and the reversal is about arithmetic rather than
    # taste. `auto` was written when "search" meant Anthropic's server-side
    # `web_search` tool, which front-loads 10-25 seconds; at that price a
    # keyword guess about which questions "read as time-sensitive" was worth
    # making, because the ones guessed wrong only lost freshness while the ones
    # guessed right saved half a minute. With a web search backend -
    # DEFAULT_RESEARCH_BACKEND above - retrieval is about half a second, and at
    # that price the guess costs more than it saves: every question it gets
    # wrong is answered from memory that may be years stale, and nothing
    # observable is bought for the ones it gets right.
    #
    # The specific failure that ended it: "49ers game last night" was logged as
    # `SEARCH no - nothing in it reads as time-sensitive`. A keyword list can
    # always be widened one more word, and the next question it misses is
    # already written.
    #
    # `auto` and `never` are kept, and are what `write.py`, `compare_search.py`
    # and a deployment without a search key use. They are not production.
    # A request can still say search=1 or search=0 explicitly and win.
    search_mode: str = field(
        default_factory=lambda: (
            "always" if os.environ.get("ENABLE_WEB_SEARCH", "") in ("1", "true", "True")
            else os.environ.get("SEARCH_MODE", "always").lower()
        )
    )
    #: Kept so existing callers and the health report still have a boolean to
    #: read; "does this specific episode search" is now a per-question answer.
    enable_web_search: bool = field(
        default_factory=lambda: os.environ.get("ENABLE_WEB_SEARCH", "0") not in ("0", "false", "False", "")
    )
    max_web_searches: int = _env_int("MAX_WEB_SEARCHES", 3)  # a ceiling, not a target
    # parallel | perplexity | gdelt - see RESEARCH_BACKENDS above.
    # Only consulted when an episode is actually being researched; an
    # unresearched one costs nothing either way.
    research_backend: str = field(
        default_factory=lambda: os.environ.get(
            "RESEARCH_BACKEND", DEFAULT_RESEARCH_BACKEND).strip().lower())
    # The retired value `research_backend` was set to and replaced from, or
    # "" - see `__post_init__`. Reported, never read to decide anything.
    research_backend_replaced: str = ""
    # How much evidence a researched episode is handed: 10 results fetched
    # (Parallel's and Perplexity's fast price covers up to 10),
    # the top 6 in the packet (5 in §276, 6 since §286), 3 passages each - what every two-minute
    # episode gets, and so every myFAM, DailyFAM and Trending episode
    # (§276). It was 3 sources x 2 passages (the hand-measured 2026-09-05
    # benchmark), about 3 KB, and lists, tables, schedules and rankings were
    # the first thing it cut. Longer episodes get more
    # (`research.packet_size`). The cost is prompt tokens - roughly a
    # thousand more per researched episode - never another search; set 3
    # and 2 to go back.
    search_num_results: int = _env_int("SEARCH_NUM_RESULTS", 10)
    search_packet_sources: int = _env_int("SEARCH_PACKET_SOURCES", 6)
    search_highlights_per_source: int = _env_int("SEARCH_HIGHLIGHTS_PER_SOURCE", 3)
    # Whether the evidence packet carries a publication date and a grade
    # beside each source.
    #
    # **On, and this is the cheapest quality fix in the codebase.** The packet
    # used to be title plus passages, so an episode was asked whether
    # something happened last night or two days ago from evidence with no dates
    # in it. Set to 0 only to reproduce the hand-measured 2026-09-05
    # benchmark, whose numbers were taken on the undated shape.
    search_dated_packet: bool = field(
        default_factory=lambda: os.environ.get("SEARCH_DATED_PACKET", "1")
        not in ("0", "false", "False", ""))
    # Whether a packet missing what the brief asked for buys one more search.
    #
    # One, never more, and never a model call to rephrase - the second search
    # drops the recency window and searches the resolved subject. A retry costs
    # about half a second and a fifth of a cent, and only on episodes that were
    # going to be thin; an unbounded loop would put an unbounded wait in front
    # of the first word.
    research_retry: bool = field(
        default_factory=lambda: os.environ.get("RESEARCH_RETRY", "1")
        not in ("0", "false", "False", ""))
    # Where that one retry goes (§258): another web backend's index, because
    # the same index asked again tends to miss the same way. `same` keeps it
    # on the configured backend; a backend with no key is skipped the same
    # way, so a deployment with only one search key loses nothing.
    research_second_look: str = field(
        default_factory=lambda: os.environ.get(
            "RESEARCH_SECOND_LOOK", "").strip().lower() or "parallel")
    # How long one search request may take before it counts as failed and
    # the ladder moves on. A search sits in front of the first word.
    search_timeout_seconds: float = _env_float("SEARCH_TIMEOUT_SECONDS", 8.0)
    # Parallel's mode (§258). `fast` is its sub-second preset at $1/1k;
    # `turbo` is faster and `basic`/`advanced` cost $5/1k. Always sent:
    # Parallel defaults to `advanced` when it is omitted.
    parallel_mode: str = field(
        default_factory=lambda: os.environ.get(
            "PARALLEL_MODE", "").strip().lower() or "fast")
    # The most excerpt text Parallel returns per page, cut into passages.
    # 3,000 since §276 (was 1,500); 4,000 since §286, so the four passages of
    # up to 1,000 characters a four-minute episode reads each have a page to
    # come from. Parallel's price is per request, not per character.
    parallel_chars_per_result: int = _env_int("PARALLEL_CHARS_PER_RESULT", 4000)
    # Perplexity's search type (`fast` at $1/1k, `web` at $5/1k) and how much
    # of each page it returns.
    perplexity_search_type: str = field(
        default_factory=lambda: os.environ.get(
            "PERPLEXITY_SEARCH_TYPE", "").strip().lower() or "fast")
    # 1,024 since §276 (was 512), for the same reason as Parallel's 3,000.
    perplexity_tokens_per_page: int = _env_int("PERPLEXITY_TOKENS_PER_PAGE", 1024)
    # The most one passage holds when a page's excerpt text is cut up. 500
    # (the size of the highlights every packet was first measured on) until
    # §286 doubled it: §276 doubled what a page sends, but the packet still
    # read it in pieces of at most 500 characters, so a source gave the
    # writer 1,500 of the 3,000 fetched - fewer when its paragraphs were
    # short, which `research.passages` now packs together.
    search_passage_chars: int = _env_int("SEARCH_PASSAGE_CHARS", 1000)

    # --- Episode intelligence --------------------------------------------
    # The layer between the typed question and the search - see
    # `episode_intelligence.py` for what it is and why it sits there.
    #
    # **On.** It costs one model call in front of the first word on the search
    # path, which breaks CLAUDE.md's one-sentence spec, and that was a
    # deliberate decision: the writing is the product, and a fast episode about
    # the wrong thing is worth less than a slower one about the right thing.
    # The browse surfaces pay none of it - there the brief is built before the
    # tap. Set to 0 to get the old behaviour exactly: the raw query goes to
    # the search, no structure, no why-now, no temporal cautions.
    episode_intelligence: bool = field(
        default_factory=lambda: os.environ.get("EPISODE_INTELLIGENCE", "1")
        not in ("0", "false", "False", ""))
    # Understanding a request is a small, well-specified extraction, not the
    # writing. **Haiku 5.5 at medium effort, at the owner's direction
    # (PROBLEMS.md §261)**, reversing §249 for the brief only: Haiku at
    # medium scores above Sonnet 5 at low on reasoning and level with it on
    # what it knows, at about a tenth of the brief's cost. Medium, not low,
    # buys back the checking a smaller model needs; §227's degraded briefs
    # were mostly the 1,200-token ceiling (§248). It does not follow `MODEL`:
    # `render.yaml` sets MODEL, so following it would keep production on
    # Sonnet. `EI_MODEL=claude-sonnet-5 EI_EFFORT=low` restores §249's brief
    # without a deploy of code.
    ei_model: str = field(
        default_factory=lambda: os.environ.get("EI_MODEL") or SMALL_MODEL)
    ei_effort: str = field(
        default_factory=lambda: os.environ.get("EI_EFFORT", "medium"))
    # **C3P0's effort ahead of the tap** (the owner, 2026-10-30, §346 and
    # decided item 36). When the contextualizer works on a brief written
    # before any tap - an edition, the write-ahead, prefetch - its call runs
    # at this effort; a brief a listener waits on keeps `EI_EFFORT`. Read
    # only by C3P0's call (§375): with the agents off nothing reads it.
    # Medium since §900 (the owner, 2026-12-14): at high he ran on every
    # prefetched brief and was most of Claude's rise per episode;
    # `EI_AHEAD_EFFORT=high` restores it without a deploy of code.
    ei_ahead_effort: str = field(
        default_factory=lambda: os.environ.get("EI_AHEAD_EFFORT", "medium"))
    # A ceiling on the brief's thinking and its JSON together; a brief that
    # hits it is cut off mid-JSON and searched as the raw query (§248). 1200
    # was sized on Sonnet 5, whose briefs ran ~400-1,200 tokens and sometimes
    # touched it, so 3000 gives them room. Only what is used is billed: on
    # Sonnet a brief that used all 3000 would cost ~$0.03 (~$0.012 at 1200),
    # an ordinary one is unchanged. The wall-clock bound is
    # `EI_TIMEOUT_SECONDS`, not this.
    ei_max_tokens: int = _env_int("EI_MAX_TOKENS", 3000)
    # **No time limit on the brief** (§602, at the owner's direction: "Brief
    # took too long shouldn't be an option, it produces an empty episode").
    # `0` is no limit: the brief is waited for, and only a call that fails
    # (an error, a refusal, no room) degrades it. Any number above 0 puts
    # §268's ceiling back, past which the raw query is searched - 8 s was
    # the search path's until §602. The client's own request timeout still
    # ends a connection that hangs, as a failure.
    ei_timeout_seconds: float = _env_float("EI_TIMEOUT_SECONDS", 0.0)
    # The same for a brief nobody is waiting on (§268: prefetch and the two
    # editions, 30 s until §602). `0` is no limit.
    ei_ahead_timeout_seconds: float = _env_float("EI_AHEAD_TIMEOUT_SECONDS", 0.0)
    # **A brief written ahead is asked again when the connection fails it**
    # (§796): how many more times, after `AHEAD_RETRY_PAUSES` (15 s, 1 min,
    # 3 min), a call ahead of the tap is repeated when it timed out, the
    # connection dropped or the service was busy. Nobody is waiting, and a
    # brief given up on is a plainer episode kept in the cache. Never on
    # searchFAM, where a listener is. `0` gives up at once, as before.
    ei_ahead_retries: int = _env_int("EI_AHEAD_RETRIES", 3)
    # **The framing apart from the routing** (§603, at the owner's
    # direction): `why_now`, `structure` and `cautions` - read by the
    # writer alone - are their own call, so the search waits on a smaller
    # one; on searchFAM they finish beside the research. `0` keeps them in
    # the understanding part, as §268 built it.
    ei_frame_apart: bool = field(
        default_factory=lambda: os.environ.get("EI_FRAME_APART", "1")
        not in ("0", "false", "False", ""))
    # **A second call when the first is slow** (§603, at the owner's
    # direction, at the same effort - §268's declined hedge was a low-effort
    # one). On searchFAM only: a brief part that has not answered in this
    # many seconds is asked again, identically, and whichever answers first
    # is taken; the other is cancelled. Cures a call slow for the service's
    # reasons, at one more Haiku call (~$0.001) on those briefs alone. 6 s
    # sits under §375's p90 (6.6-7.4 s) for the whole brief, so roughly the
    # slowest one in ten. `0` is one call, as before.
    ei_hedge_seconds: float = _env_float("EI_HEDGE_SECONDS", 6.0)
    # **How long the brief's cached instructions live** (§602): `1h` by
    # default, where the writer's follow `PROMPT_CACHE_TTL` (5m). A search
    # comes minutes apart, so at five minutes nearly every brief read its
    # ~3,000-token instructions cold, three times over (each part has its
    # own answer shape, so its own cache entry); at an hour they are read
    # from the cache. A write costs 2x instead of 1.25x - on Haiku about
    # $0.0006 an hour for all three parts. Empty follows `PROMPT_CACHE_TTL`.
    ei_prompt_cache_ttl: str = field(
        default_factory=lambda: os.environ.get("EI_PROMPT_CACHE_TTL", "1h"))
    # **The brief as two calls at once** (§268): one works out the request
    # (intent, subject, window, cautions, domain, place), the other words
    # the searches and names the episode. Each writes about half, so each
    # finishes in about half the time, and they run side by side. `0` sends
    # the one call every brief made before.
    ei_split: bool = field(
        default_factory=lambda: os.environ.get("EI_SPLIT", "1")
        not in ("0", "false", "False", ""))
    # **Worked example briefs in the brief's instructions** (§268), sent as
    # one cacheable block with them. A smaller model follows an example
    # better than a rule; `0` sends the instructions alone, for comparing.
    ei_examples: bool = field(
        default_factory=lambda: os.environ.get("EI_EXAMPLES", "1")
        not in ("0", "false", "False", ""))
    # **The plan of the piece as a third part of the split brief** (§270, at
    # the owner's direction): beats, the opening's slots and what the ending
    # lands on, from the question alone and stating no fact, so the writer
    # checks a shape against the evidence instead of designing one in front
    # of the first word. `0` sends the two parts §268 sent.
    ei_outline: bool = field(
        default_factory=lambda: os.environ.get("EI_OUTLINE", "1")
        not in ("0", "false", "False", ""))
    # **Trending and Start here ask the brief's first call alone** (§1039).
    # A story whose answer is a result is never written ahead, and that call
    # is the one that says so; the other three are bought only for a story
    # that will be written, unchanged. `0` sends all four at once, as before.
    edition_result_first: bool = field(
        default_factory=lambda: (os.environ.get("EDITION_RESULT_FIRST", "").strip()
                                 or "1") not in ("0", "false", "False"))
    # How long a searched brief waits for the outline once the other two
    # parts are in; past it the writer plans the piece itself, as before.
    ei_outline_grace_seconds: float = _env_float("EI_OUTLINE_GRACE_SECONDS", 0.5)
    # **Episode quality** (§309, `episode_quality.py`). Every written episode
    # is measured in code for free; the model grader reads it afterwards,
    # never in front of a listener, and only where this says: `off` (the
    # default until the owner sets a budget), `ahead` (episodes written
    # before a tap - prefetch, Trending, DailyFAM) or `all`.
    quality_grade: str = field(
        default_factory=lambda: os.environ.get("QUALITY_GRADE", "off"))
    # How long a written episode's quality record is kept, and the evidence
    # it was written from (§763). Each record holds the script again.
    quality_keep_days: int = _env_int("QUALITY_KEEP_DAYS", 60)
    quality_evidence_days: int = _env_int("QUALITY_EVIDENCE_DAYS", 14)
    # The grader is not the writer: a stronger model, so Haiku is not
    # marking its own work. Empty follows `MODEL`.
    quality_grader_model: str = field(
        default_factory=lambda: os.environ.get("QUALITY_GRADER_MODEL")
        or os.environ.get("MODEL", "claude-sonnet-5"))
    quality_grader_effort: str = field(
        default_factory=lambda: os.environ.get("QUALITY_GRADER_EFFORT", "medium"))
    # A ceiling on grades per day, so a busy day cannot become a bill.
    quality_grade_daily: int = _env_int("QUALITY_GRADE_DAILY", 200)
    # Fewer episodes than this and a node is not ranked; the page points to
    # its nearest ancestor that has enough.
    quality_min_episodes: int = _env_int("QUALITY_MIN_EPISODES", 5)
    # **The evidence cut to what the episode can use** (§270,
    # `evidence_digest.py`): Haiku with thinking off picks which of the
    # packet's sentences to keep - numbers only, never words of its own - and
    # the writer reads those. Off until `write.py --compare ...+digest` says
    # it shortens the writer's thinking. Every failure, and any cut that would
    # lose what the brief asked to establish, leaves the packet as it was.
    evidence_digest: bool = field(
        default_factory=lambda: os.environ.get("EVIDENCE_DIGEST", "0")
        not in ("0", "false", "False", ""))
    evidence_digest_model: str = field(
        default_factory=lambda: os.environ.get("EVIDENCE_DIGEST_MODEL") or SMALL_MODEL)
    # A ceiling, as the brief's is: past it the writer reads the whole packet.
    # It runs beside the wait for the live lookup and the forecast, so part
    # of it is hidden; a listener never waits longer than this for it.
    evidence_digest_timeout_seconds: float = _env_float(
        "EVIDENCE_DIGEST_TIMEOUT_SECONDS", 2.5)
    evidence_digest_ahead_timeout_seconds: float = _env_float(
        "EVIDENCE_DIGEST_AHEAD_TIMEOUT_SECONDS", 15.0)
    # Sentence numbers only, with thinking off: a few hundred tokens at most.
    evidence_digest_max_tokens: int = _env_int("EVIDENCE_DIGEST_MAX_TOKENS", 1024)
    # A packet shorter than this is read whole: the call costs about a
    # second, and a short packet costs the writer less than that to read.
    evidence_digest_min_chars: int = _env_int("EVIDENCE_DIGEST_MIN_CHARS", 2500)
    # The window applied to a question about a moment when the brief names no
    # other. Two weeks is wide enough to catch a story that broke over a
    # weekend and narrow enough to keep an old well-ranked explainer out of the
    # evidence for "what happened last night".
    ei_default_recency_days: int = _env_int("EI_DEFAULT_RECENCY_DAYS", 14)

    # --- live facts ------------------------------------------------------
    # The route around the article index, for the questions an index is
    # structurally too slow for. See `live_facts.py` and LIVE_FACTS.md.
    #
    # On by default because the *registry* is what matters: with no provider
    # configured it costs one dictionary lookup and its whole effect is that
    # the writer is told there is no live feed - which is the honest state and
    # the one that stops a score being invented. `LIVE_FACTS=0` silences even
    # that, and is for offline `write.py` runs rather than for production.
    live_facts: bool = field(
        default_factory=lambda: os.environ.get("LIVE_FACTS", "1")
        not in ("0", "false", "False", ""))
    # Which provider serves each domain. Empty means none, and none is
    # reported rather than hidden. `fake` is a deterministic stand-in for
    # tests and demos and must be selected explicitly - never a fallback,
    # which is §51 and §61 applied to facts: a stand-in that can be
    # reached by accident is one that reaches a listener.
    live_sports_provider: str = field(
        default_factory=lambda: os.environ.get("LIVE_SPORTS_PROVIDER", "").strip())
    live_markets_provider: str = field(
        default_factory=lambda: os.environ.get("LIVE_MARKETS_PROVIDER", "").strip())
    live_elections_provider: str = field(
        default_factory=lambda: os.environ.get("LIVE_ELECTIONS_PROVIDER", "").strip())
    # Per-provider and whole-lookup ceilings. Small on purpose: this sits in
    # front of the first word, and the one-sentence spec was amended once for
    # EI and not again. A provider that cannot answer in a second and a half
    # is a provider the listener should not be waiting for.
    live_timeout_seconds: float = _env_float("LIVE_TIMEOUT_SECONDS", 1.5)
    live_total_timeout_seconds: float = _env_float("LIVE_TOTAL_TIMEOUT_SECONDS", 2.5)
    # How long the live lookup may run while the search beside it is still
    # running (§265). The first word never waits longer for it than the
    # ceiling above: past the evidence it is given only what is left of that.
    live_patient_seconds: float = _env_float("LIVE_PATIENT_SECONDS", 8.0)
    # How long one entity's facts may be reused, by status. In-progress is
    # short enough to only collapse a burst of simultaneous listeners; final
    # does not move, so it is generous.
    live_cache_in_progress_seconds: float = _env_float(
        "LIVE_CACHE_IN_PROGRESS_SECONDS", 10.0)
    live_cache_scheduled_seconds: float = _env_float(
        "LIVE_CACHE_SCHEDULED_SECONDS", 300.0)
    live_cache_final_seconds: float = _env_float(
        "LIVE_CACHE_FINAL_SECONDS", 900.0)
    # What the fake scoreboard pretends is happening: scheduled, in_progress
    # or final. Here rather than read from the environment inside
    # `live_sources`, because every knob this app has belongs in one place -
    # a setting read somewhere else is a setting the hermetic test cannot see
    # and a developer's shell can leak into a suite.
    live_fake_sports_status: str = field(
        default_factory=lambda: os.environ.get(
            "LIVE_FAKE_SPORTS_STATUS", "in_progress").strip())

    # --- local news and weather (§194) ------------------------------------
    # A question about one town is answered from that town's own outlets,
    # collected ahead of time from their RSS feeds, then from its county's,
    # then from a web search limited to the town's known outlets - and never from
    # GDELT, at the owner's direction. See `local_news.py`.
    local_news: bool = field(
        default_factory=lambda: os.environ.get("LOCAL_NEWS", "1")
        not in ("0", "false", "False", ""))
    # How often a healthy feed is asked for new items, in minutes. A feed that
    # publishes weekly is asked less often than this (`local_news.next_poll`);
    # this is the floor, never a promise.
    local_news_poll_minutes: int = _env_int("LOCAL_NEWS_POLL_MINUTES", 30)
    # How far back a stored item still counts as news about a place, in days.
    local_news_window_days: int = _env_int("LOCAL_NEWS_WINDOW_DAYS", 14)
    # How long a stored item is kept at all, in days (§208): pruned once a day,
    # never below the window above, and each outlet's newest few always stay.
    local_news_keep_days: int = _env_int("LOCAL_NEWS_KEEP_DAYS", 30)
    # Weather for the place a question names: the US National Weather Service
    # first, Open-Meteo everywhere else and whenever NWS fails. See `weather.py`.
    weather: bool = field(
        default_factory=lambda: os.environ.get("WEATHER", "1")
        not in ("0", "false", "False", ""))
    # A place's forecast is fetched the first time it is asked about, then
    # refreshed at these hours *in the place's own time*, for as long as it was
    # asked about in the last 30 days - twice a day, at the owner's direction.
    weather_sweep_hours: str = field(
        default_factory=lambda: os.environ.get("WEATHER_SWEEP_HOURS", "5,17").strip())
    # Whether a US question also asks NWS for the warnings in force at that
    # moment (one free call): severe weather is the one thing a twelve-hour
    # old sweep must not be trusted for.
    weather_live_alerts: bool = field(
        default_factory=lambda: os.environ.get("WEATHER_LIVE_ALERTS", "1")
        not in ("0", "false", "False", ""))
    # Open-Meteo's free endpoint is for non-commercial use only, so it is
    # never used unless this says so explicitly - for a developer's machine,
    # never production. Production uses `OPEN_METEO_API_KEY` (the $29 plan).
    open_meteo_keyless: bool = field(
        default_factory=lambda: os.environ.get("OPEN_METEO_KEYLESS", "0")
        not in ("0", "false", "False", ""))
    # Open-Meteo's paid key (the $29 plan), for weather outside the US, when
    # NWS fails, and for place names. Calls read it through
    # `credentials.active`; it is here so the settings list is complete.
    open_meteo_api_key: str = field(
        default_factory=lambda: os.environ.get("OPEN_METEO_API_KEY", "").strip())
    # Who FAM's feed collector and weather requests say they are. NWS asks
    # every caller for a contact; a polite feed reader gives one too.
    fetch_contact: str = field(
        default_factory=lambda: os.environ.get(
            "FAM_CONTACT_EMAIL", "admin@familiarize.net").strip())

    # --- world trending --------------------------------------------------
    # The myFAM row that says what the *world* is paying attention to, as
    # opposed to "Most played episodes today", which is this app's own play
    # counts. A different subsystem from live facts on purpose - see
    # `trending.py`: one changes what is offered, the other what is said.
    #
    # On by default for the same reason `live_facts` is: with no source
    # configured its whole effect is that the row is honestly empty and says
    # why, which is the state worth shipping.
    trending: bool = field(
        default_factory=lambda: os.environ.get("TRENDING", "1")
        not in ("0", "false", "False", ""))
    # Empty means none, and none is shipped. `fake` is a deterministic
    # stand-in for tests and demos and must be asked for by name.
    trending_source: str = field(
        default_factory=lambda: os.environ.get("TRENDING_SOURCE", "").strip())
    # How long one refresh serves. This is the row's whole economics: one
    # upstream call per window, shared by every listener. Fifteen minutes
    # matches how fast a global news index actually moves.
    trending_ttl_seconds: float = _env_float("TRENDING_TTL_SECONDS", 900.0)
    # Generous next to the live-facts ceiling, because this never sits in
    # front of the first word - it refreshes in the background and myFAM
    # renders from the cache.
    trending_timeout_seconds: float = _env_float("TRENDING_TIMEOUT_SECONDS", 8.0)
    trending_max_items: int = _env_int("TRENDING_MAX_ITEMS", 6)

    # --- myFAM's story pool ----------------------------------------------
    # What "Made for you" and "Trending" are built from: live data turned
    # into candidate episodes - a title and an angle, never a script. See
    # `stories.py` for the cost design and MYFAM.md for the whole of it.
    #
    # On by default, and on the same reasoning as `trending` and `live_facts`:
    # the *registry* is what matters. With no provider configured its whole
    # effect is that myFAM offers its evergreen bank and `/api/health` says
    # which sources are missing and why - which is the state worth shipping,
    # because the alternative is a gap nobody can see.
    stories: bool = field(
        default_factory=lambda: os.environ.get("STORIES", "1")
        not in ("0", "false", "False", ""))
    # Empty means every source this build knows, each of which reports itself
    # as not configured when its credential is absent. A comma-separated list
    # narrows it - see `story_sources.BUILDERS` for the names.
    stories_sources: str = field(
        default_factory=lambda: os.environ.get("STORIES_SOURCES", "").strip())
    # One sweep and one composition serve every listener for this long. This
    # is the whole economics of the browse page, and the per-source floors in
    # `story_sources` keep the providers with daily quotas off this clock.
    # This is the *tick*: how often the pool asks whichever sources are due.
    # Each source keeps its own floor (§156) - sports and markets every tick,
    # the news sweep and prediction markets every two hours below - so
    # fifteen minutes here costs a news sweep only when one is due.
    stories_ttl_seconds: float = _env_float("STORIES_TTL_SECONDS", 900.0)
    # How often the pool refreshes itself with nobody looking (§135). It used
    # to refresh only when somebody drew myFAM and found it stale, so a quiet
    # hour left Trending an hour old for the next listener and today's scores
    # stale. A background loop on the same clock keeps both
    # current. 0 switches the loop off and leaves the page-load trigger.
    stories_background_seconds: float = _env_float(
        "STORIES_BACKGROUND_SECONDS", 900.0)
    # **How often the slow sources are swept (§156, at the owner's
    # direction).** GDELT's news sweep (~32 paced requests), the trending
    # registry and Polymarket answer "what is the world talking about" and
    # "what is the crowd betting on", which move over hours; sports scores
    # and market prices move over minutes and stay on the tick above. Every
    # story the slow sources found is carried between their sweeps
    # (`refresh`'s `still`), so the pool does not thin out in between, and a
    # game keeps the news coverage it was corroborated with (`_seen_again`).
    # The category tree is unaffected: it reads every story the pool holds.
    stories_news_interval_seconds: float = _env_float(
        "STORIES_NEWS_INTERVAL_SECONDS", 7200.0)
    # The markets sweep's floor (Tiingo). Two hours since §191, at the owner's direction: what
    # matters is a large move, which is still a large move two hours later,
    # and markets are heading for 24-hour trading, so it is not limited to
    # the US session. Was fifteen minutes (§156). On Tiingo the whole
    # watchlist is one request a sweep: twelve a day.
    stories_markets_interval_seconds: float = _env_float(
        "STORIES_MARKETS_INTERVAL_SECONDS", 7200.0)
    # How often a followed sport is swept while one of its games is on
    # (§191). Only then, but whoever is looking (§709).
    stories_sports_interval_seconds: float = _env_float(
        "STORIES_SPORTS_INTERVAL_SECONDS", 900.0)
    # How recently somebody drew myFAM (§191): the first look after a longer
    # quiet spell starts a refresh at once rather than at the next tick.
    # Since §709 the sports sweep no longer waits on it: a game on is swept
    # whoever is looking.
    stories_demand_seconds: float = _env_float("STORIES_DEMAND_SECONDS", 1800.0)
    # Generous, because this never sits in front of the first word: the pool
    # refreshes in the background and myFAM renders from whatever it holds.
    stories_timeout_seconds: float = _env_float("STORIES_TIMEOUT_SECONDS", 12.0)

    # Whether a model writes the titles and angles. Off gives the templated
    # tiles instead - which is exactly what a deployment with no API key gets,
    # and is a real product rather than a placeholder. Kept as a switch so the
    # two can be compared on one machine.
    stories_compose: bool = field(
        default_factory=lambda: os.environ.get("STORIES_COMPOSE", "1")
        not in ("0", "false", "False", ""))
    # One call per refresh window for every listener, so this is the cheapest
    # model call in the product and still the one that decides what the whole
    # browse page says. Same model as the rest of the app (§249).
    stories_model: str = field(
        default_factory=lambda: os.environ.get("STORIES_MODEL") or os.environ.get("MODEL")
        or "claude-sonnet-5")
    stories_effort: str = field(
        default_factory=lambda: os.environ.get("STORIES_EFFORT", "low"))
    # Room for a first sweep's worth of tiles: since §135 the GDELT sweep
    # finds stories in every region, so a cold pool composes thirty rather
    # than eight.
    stories_max_tokens: int = _env_int("STORIES_MAX_TOKENS", 6000)
    # A ceiling rather than a target. Nobody is waiting on this - a slow
    # composition costs one window of freshness, never a listener's wait.
    stories_compose_timeout_seconds: float = _env_float(
        "STORIES_COMPOSE_TIMEOUT_SECONDS", 45.0)

    # --- the category tree ------------------------------------------------
    #
    # Whether the vocabulary grows itself at all. On: the sweep that refreshes
    # the story pool also reads the event log for subjects people have
    # actually been searching for and mints nodes for the ones enough
    # different listeners used. Off leaves `topics.py`'s hand-written eight
    # facets and twenty-nine subtags exactly as they were, which is what every
    # deployment ran on before this existed.
    categories: bool = field(
        default_factory=lambda: os.environ.get("CATEGORIES", "1")
        not in ("0", "false", "False", ""))
    # Whether a model places a new subject in the tree. Off - or with no key -
    # a subject still gets a parent, from the facet its own sightings were
    # tagged with and from containment against the nodes already there; what
    # it does not get is the *levels nobody typed*. "American football" and
    # "NFL" exist only because a model named them, and no amount of reading
    # what listeners wrote invents a level none of them wrote.
    #
    # The same shape as `stories_compose`, and for the same reason: a
    # deployment with no key gets a real, shallower vocabulary rather than a
    # broken one, and `degraded` on every node says which it is looking at.
    categories_place: bool = field(
        default_factory=lambda: os.environ.get("CATEGORIES_PLACE", "1")
        not in ("0", "false", "False", ""))
    # One call per sweep for the whole deployment, batching every new subject
    # at once. The placer and the auditor (category_gate) read it. Haiku since
    # §900 (the owner, 2026-12-14, for cost); it followed `MODEL` from §249.
    # `CATEGORIES_MODEL=claude-sonnet-5` restores that without a deploy.
    categories_model: str = field(
        default_factory=lambda: os.environ.get("CATEGORIES_MODEL") or SMALL_MODEL)
    categories_effort: str = field(
        default_factory=lambda: os.environ.get("CATEGORIES_EFFORT", "low"))
    # **The category screen's model, its own** (§900, the owner, 2026-12-14):
    # a background sweep that judges candidates against the tree, on Haiku.
    # The placer and the auditor read `CATEGORIES_MODEL`, also Haiku since
    # §900. `CATEGORY_SCREEN_MODEL=claude-sonnet-5` moves the screen alone.
    category_screen_model: str = field(
        default_factory=lambda: os.environ.get("CATEGORY_SCREEN_MODEL") or SMALL_MODEL)
    categories_max_tokens: int = _env_int("CATEGORIES_MAX_TOKENS", 4000)
    # A ceiling, not a target. Nobody waits on this: the tree that exists is
    # used and the new subjects are placed on the next sweep.
    categories_place_timeout_seconds: float = _env_float(
        "CATEGORIES_PLACE_TIMEOUT_SECONDS", 30.0)
    # The gate (category_gate.py, §779): a second look at every grown
    # category before it is painted - code for duplicates, then one batched
    # model call a sweep on whether the tree needs it. What it does not keep
    # waits for the owner on /admin. With no key nothing is held back.
    categories_gate: bool = field(
        default_factory=lambda: os.environ.get("CATEGORIES_GATE", "1")
        not in ("0", "false", "False", ""))
    # Categories judged per sweep, new ones first; the rest of the existing
    # tree follows at this pace (twelve sweeps a day).
    categories_gate_batch: int = _env_int("CATEGORIES_GATE_BATCH", 40)
    # §826: one resolver for every reader that turns words into a node
    # (category_resolve.py) - aliases, then the same name as a plural,
    # another spelling, another order or with a filler word, before the
    # phrase match. 0 restores the phrase match alone.
    categories_resolver: bool = field(
        default_factory=lambda: os.environ.get("CATEGORIES_RESOLVER", "1")
        not in ("0", "false", "False", ""))
    # §826: nothing grows the tree while a listener is listening. With this
    # 0 (the default) what the sweep, the writer and the stories would have
    # minted is written to a list of candidates instead, an agent screens
    # each one (category_screen.py) and the owner has the final say on
    # /admin. 1 restores growth on its own (and the placer).
    categories_grow: bool = field(
        default_factory=lambda: os.environ.get("CATEGORIES_GROW", "0")
        not in ("0", "false", "False", ""))
    # The screening agent (§826): one batched call a sweep, the placer's
    # model and settings. 0, or no key, leaves candidates unscreened -
    # still listed for the owner, with code's findings.
    categories_screen: bool = field(
        default_factory=lambda: os.environ.get("CATEGORIES_SCREEN", "1")
        not in ("0", "false", "False", ""))
    categories_screen_batch: int = _env_int("CATEGORIES_SCREEN_BATCH", 20)
    # What a candidate must show before the agent may propose it as a new
    # category (OPERATING-RULES 5; starting values, tune with real use):
    # episodes the writer filed under its words, and different people who
    # searched it, within the window. Below either, it waits.
    candidate_min_episodes: int = _env_int("CANDIDATE_MIN_EPISODES", 12)
    candidate_min_people: int = _env_int("CANDIDATE_MIN_PEOPLE", 10)
    candidate_window_days: int = _env_int("CANDIDATE_WINDOW_DAYS", 30)
    # The deepest a proposed category may sit (facet = 0). Four under the
    # eight top-level categories the owner kept (decision A, 2026-12-09).
    categories_max_depth: int = _env_int("CATEGORIES_MAX_DEPTH", 4)
    # The photo check (image_check.py, §224): one model call per profile
    # picture or mix cover, before strangers can see it. On by default; with
    # no key (staging) a photo goes through unchecked and the log says so.
    image_check: bool = field(
        default_factory=lambda: os.environ.get("IMAGE_CHECK", "1")
        not in ("0", "false", "False", ""))
    # Its own model, not MODEL: a yes/no on one small picture does not need
    # the writer's model, and at the owner's direction (§225) it runs on the
    # cheapest current one - about $0.0002 a photo.
    image_check_model: str = field(
        default_factory=lambda: os.environ.get("IMAGE_CHECK_MODEL") or SMALL_MODEL)
    image_check_max_tokens: int = _env_int("IMAGE_CHECK_MAX_TOKENS", 2000)
    # Somebody is waiting on the save; past this the photo is let through
    # unchecked rather than lost.
    image_check_timeout_seconds: float = _env_float("IMAGE_CHECK_TIMEOUT_SECONDS", 12.0)
    # A short name for a long topic typed into a mix (topic_title.py, the
    # 11.7 packet): one small model call when the topic is added, never on a
    # listening path; with no key, no consent or 0 here, a rule in code names
    # it instead, so a topic is never left untitled.
    topic_title: bool = field(
        default_factory=lambda: os.environ.get("TOPIC_TITLE", "1")
        not in ("0", "false", "False", ""))
    topic_title_model: str = field(
        default_factory=lambda: os.environ.get("TOPIC_TITLE_MODEL") or SMALL_MODEL)
    topic_title_max_tokens: int = _env_int("TOPIC_TITLE_MAX_TOKENS", 400)
    # Somebody is waiting on the add; past this the rule names it.
    topic_title_timeout_seconds: float = _env_float("TOPIC_TITLE_TIMEOUT_SECONDS", 4.0)
    # Go Deeper's lines filled in (§807, go_deeper.py): when a script was
    # stored without its <<NEXT:>> line - a third of them in §710's eval -
    # one small call reads the finished script and writes the way down and
    # the other threads. After the store, never on a listening path; with no
    # key or 0 here the chip is simply not offered.
    go_deeper_fill: bool = field(
        default_factory=lambda: os.environ.get("GO_DEEPER_FILL", "1")
        not in ("0", "false", "False", ""))
    go_deeper_fill_model: str = field(
        default_factory=lambda: os.environ.get("GO_DEEPER_FILL_MODEL") or SMALL_MODEL)
    go_deeper_fill_max_tokens: int = _env_int("GO_DEEPER_FILL_MAX_TOKENS", 600)
    go_deeper_fill_timeout_seconds: float = _env_float(
        "GO_DEEPER_FILL_TIMEOUT_SECONDS", 30.0)
    # How far back the promotion sweep reads. Long enough that a subject
    # somebody was interested in last month still counts toward the listener
    # threshold, short enough that the vocabulary tracks what people are
    # asking about now rather than what they asked a year ago.
    categories_window_days: int = _env_int("CATEGORIES_WINDOW_DAYS", 45)

    # --- Thumbnails: one picture per branch of the category tree (§160) ---
    #
    # Whether the background sweep paints pictures for nodes that have none.
    # Off by default, like every other thing here that spends money on its
    # own: serving a picture that exists costs nothing and is always on, and
    # `tools/thumbnails.py` or `/admin/thumbnails` can paint with this off.
    thumbnails: bool = field(
        default_factory=lambda: os.environ.get("THUMBNAILS", "0")
        not in ("0", "false", "False", ""))
    # Google AI Studio key for the image model. `GOOGLE_API_KEY` is accepted as well
    # because it is what Google's own tools write.
    gemini_api_key: str = field(
        default_factory=lambda: (os.environ.get("GEMINI_API_KEY", "")
                                 or os.environ.get("GOOGLE_API_KEY", "")).strip())
    # Gemini 3.1 Flash Image, the named successor to Imagen 4, which Google
    # shut down on 2026-08-17 (§164). An `imagen-*` name still takes the old
    # request shape; a name the key cannot call is replaced at run time by
    # the best image model it can, and the log says which.
    thumbnails_image_model: str = field(
        default_factory=lambda: os.environ.get(
            "THUMBNAILS_IMAGE_MODEL", "gemini-3.1-flash-image"))
    # The house style's reference pictures (§166): every JPEG/PNG/WebP in
    # this folder is attached to each Gemini image request as the look to
    # match. Relative paths are from the project root; `0` or empty sends
    # none, and the painter then has the words of `HOUSE_STYLE` alone.
    thumbnails_style_dir: str = field(
        default_factory=lambda: os.environ.get(
            "THUMBNAILS_STYLE_DIR", "thumbnail_style").strip())
    # The list price of one image from that model, for the spend record.
    # An estimate for a 1K image; set it from the pricing page.
    thumbnails_image_price: float = _env_float("THUMBNAILS_IMAGE_PRICE", 0.067)
    # The model that writes scenes and checks pictures for logos and people:
    # Haiku since §900 (the owner, 2026-12-14, for cost); it followed `MODEL`
    # from §249. `THUMBNAILS_MODEL=claude-sonnet-5` with the two prices below
    # at 2.0 / 10.0 restores that.
    thumbnails_model: str = field(
        default_factory=lambda: os.environ.get("THUMBNAILS_MODEL") or SMALL_MODEL)
    # Its list prices, per million tokens, for the spend record - Haiku 5.5's.
    # Change them with THUMBNAILS_MODEL.
    thumbnails_claude_input_per_mtok: float = _env_float(
        "THUMBNAILS_CLAUDE_INPUT_PER_MTOK", 0.10)
    thumbnails_claude_output_per_mtok: float = _env_float(
        "THUMBNAILS_CLAUDE_OUTPUT_PER_MTOK", 0.50)
    # How many paid paintings a node gets per run. One by default (§169): a picture that fails a check is held for a
    # person rather than paid for again. Raise it to repaint on a logo, text,
    # a real person or a real product.
    thumbnails_attempts: int = _env_int("THUMBNAILS_ATTEMPTS", 1)
    # What `tools/thumbnails.py plan` budgets per node.
    thumbnails_expected_attempts: float = _env_float(
        "THUMBNAILS_EXPECTED_ATTEMPTS", 1.0)
    # The ceiling on images requested per rolling day, across the deployment.
    # A new node waits for tomorrow rather than a runaway spending tonight.
    thumbnails_daily_images: int = _env_int("THUMBNAILS_DAILY_IMAGES", 60)
    # How many pictures a broad node holds (the owner 11.9): a facet or a
    # node directly under one (football, elections and politics, ...), so one
    # picture is not on every episode that lands on a broad subject. Painted
    # after every node has its first. 1 turns it off.
    thumbnails_broad_pictures: int = _env_int("THUMBNAILS_BROAD_PICTURES", 4)
    # Which broad nodes get them (§778): only the this-many most searched
    # nodes under the facets (and the facets themselves), and only those
    # with at least the minimum of kept searches at or under them. Every broad node holding four painted hundreds of pictures for
    # subjects searched once. 0 nodes paints no more extras at all.
    thumbnails_broad_nodes: int = _env_int("THUMBNAILS_BROAD_NODES", 10)
    thumbnails_broad_min_searches: int = _env_int(
        "THUMBNAILS_BROAD_MIN_SEARCHES", 3)
    # How many nodes one background sweep paints.
    thumbnails_per_sweep: int = _env_int("THUMBNAILS_PER_SWEEP", 20)
    # §826 (the owner, 2026-12-09): no first picture for a category that has
    # none - it borrows the nearest painted one above it. 1 paints them again.
    thumbnails_new_nodes: bool = field(
        default_factory=lambda: os.environ.get("THUMBNAILS_NEW_NODES", "0")
        not in ("0", "false", "False", ""))
    # Nodes per scene-writing call.
    thumbnails_writer_batch: int = _env_int("THUMBNAILS_WRITER_BATCH", 25)
    thumbnails_timeout_seconds: float = _env_float(
        "THUMBNAILS_TIMEOUT_SECONDS", 120.0)
    # Which clean pictures still wait for a person: `flagged` holds the ones
    # whose subject is a real named thing (a team, a company), `all` holds
    # every one, `none` publishes on the checker's word alone.
    thumbnails_review: str = field(
        default_factory=lambda: os.environ.get("THUMBNAILS_REVIEW", "flagged")
        if os.environ.get("THUMBNAILS_REVIEW", "flagged") in ("flagged", "all", "none")
        else "flagged")

    # How far a price has to move before it is worth an episode. A market
    # where nothing moved more than a percent has no story in it, and offering
    # one anyway is how a browse page fills with tiles nobody wants.
    stories_market_move_percent: float = _env_float(
        "STORIES_MARKET_MOVE_PERCENT", 3.0)
    # Polymarket is keyless, so without a switch of its own it would be the
    # one source that turned itself on - and on a fresh deployment it would
    # then be the *only* live source, which would make the browse page a
    # betting slip. It is also the source a deployment is most likely to want
    # to decline outright. So it ships off and is named, like every other live
    # provider in this app: nothing here is absent and quiet.
    stories_polymarket: bool = field(
        default_factory=lambda: os.environ.get("STORIES_POLYMARKET", "0")
        not in ("0", "false", "False", ""))
    # The symbols the markets sweep quotes (one Tiingo request). Empty is
    # the named list in `story_sources.WATCHLIST`; a fixed watchlist is the
    # honest cheap version of "what moved today".
    markets_watchlist: str = field(
        default_factory=lambda: os.environ.get("MARKETS_WATCHLIST", "").strip())

    # --- GDELT -----------------------------------------------------------
    # A second article index beside the web search, and the source behind the story
    # pool's news. Keyless, so the only switch that matters is this one.
    #
    # **Read from GDELT's 15-minute export files, never its search API**
    # (§211, at the owner's direction). The DOC API allows one request every
    # five seconds per address, and Render's address is shared: 384 of 384
    # failed on 1/10. The exports are plain files - one download every
    # fifteen minutes whatever the traffic - and everything FAM asks of GDELT
    # is answered from the copy on disk (`gdelt.py`). No listener's tap ever
    # reaches GDELT.
    #
    # Ships OFF: the container's egress proxy blocks GDELT, so nothing in this
    # build has fetched a real file. Turn it on somewhere with network, run
    # `python tools/gdelt_probe.py`, and leave it on once that passes.
    gdelt: bool = field(
        default_factory=lambda: os.environ.get("GDELT", "0")
        not in ("0", "false", "False", ""))
    gdelt_max_records: int = _env_int("GDELT_MAX_RECORDS", 20)
    # Where the export files are published. `lastupdate.txt` there names the
    # newest file every fifteen minutes.
    gdelt_export_base: str = field(
        default_factory=lambda: os.environ.get(
            "GDELT_EXPORT_BASE", "http://data.gdeltproject.org/gdeltv2").strip())
    # How often `lastupdate.txt` is read. GDELT publishes every 15 minutes,
    # so asking more often finds nothing new.
    gdelt_export_poll_seconds: float = _env_float(
        "GDELT_EXPORT_POLL_SECONDS", 900.0)
    # Where in each poll period the poll lands (§220): this many seconds past
    # the quarter hour, on GDELT's clock rather than the boot's. A file named
    # by `lastupdate.txt` is not always served yet the moment it is named, and
    # a poll that drifted by each sync's length kept landing in that gap.
    gdelt_export_poll_offset_seconds: float = _env_float(
        "GDELT_EXPORT_POLL_OFFSET_SECONDS", 450.0)
    # When a named file is not served yet, the next look comes this soon
    # rather than a whole period later (§220).
    gdelt_export_wait_seconds: float = _env_float(
        "GDELT_EXPORT_WAIT_SECONDS", 120.0)
    # A download that times out, drops, or meets a 5xx/429 is asked once more
    # after this long, inside the same sync (§220).
    gdelt_export_retry_seconds: float = _env_float(
        "GDELT_EXPORT_RETRY_SECONDS", 10.0)
    # One download - a file is ~10-40 MB zipped.
    gdelt_export_timeout_seconds: float = _env_float(
        "GDELT_EXPORT_TIMEOUT_SECONDS", 120.0)
    # How much news the copy holds. A day covers the story sweep's 12 hours
    # and the volume's 24; the disk is shared with every other store.
    gdelt_export_keep_hours: float = _env_float("GDELT_EXPORT_KEEP_HOURS", 24.0)
    # Articles kept per file (the theme counts are taken over all of them).
    gdelt_export_rows_per_file: int = _env_int("GDELT_EXPORT_ROWS_PER_FILE", 1500)
    # Where the copy lives when the stores are in Postgres (§763): 1 (the
    # default) keeps it in a file on this machine, out of the listeners'
    # database - it is a day of downloaded news, rewritten every fifteen
    # minutes, and a restart downloads it again. 0 puts it back in Postgres.
    gdelt_export_local: bool = os.environ.get("GDELT_EXPORT_LOCAL", "1") != "0"
    # §764: days a "this tile was shown" row is kept. Fatigue, the engagement
    # table and the learned order read exactly this window.
    impression_keep_days: int = _env_int("IMPRESSION_KEEP_DAYS", 14)
    # §764: the database plan's memory, so /api/health can say how much of it
    # the stored data would fill. Set it to the plan; it changes nothing else.
    database_memory_mb: int = _env_int("DATABASE_MEMORY_MB", 1024)
    # §782: megabytes of picture bytes kept in memory (`picture_cache`, which
    # reads the variable itself so a test can change it). 0 turns it off.
    picture_cache_mb: int = _env_int("PICTURE_CACHE_MB", 48)
    # §800: a picture kept in the bucket is answered with a redirect to a
    # signed link, so the bucket sends its bytes, not this process
    # (`image_store.links_on`, which reads the variable itself). 0 sends the
    # bytes from here, as before.
    picture_links: bool = os.environ.get("PICTURE_LINKS", "1").strip().lower() not in ("0", "false", "no", "off")
    # §789: while a request is slow, count what every thread is running
    # (`slow_stacks`, which reads the variable itself). 0 turns it off.
    slow_stacks: bool = os.environ.get("SLOW_STACKS", "1") != "0"
    # Files fetched behind the newest when the copy is behind - after a boot
    # or an outage - so a first sweep has more than fifteen minutes to read.
    gdelt_export_backfill_files: int = _env_int("GDELT_EXPORT_BACKFILL_FILES", 8)
    # Syncs a file may fail in before it is written off rather than asked at
    # every poll while it is in the backfill window (10.16 #4).
    gdelt_export_file_tries: int = _env_int("GDELT_EXPORT_FILE_TRIES", 3)
    # Quick looks (every GDELT_EXPORT_WAIT_SECONDS) a named file not yet
    # served gets before it waits for the ordinary poll (10.16 #4).
    gdelt_export_max_waits: int = _env_int("GDELT_EXPORT_MAX_WAITS", 2)
    # Whether a researched episode searches the copy as well as the web. It costs
    # GDELT nothing now; it costs the episode a local read.
    gdelt_cross_check: bool = field(
        default_factory=lambda: os.environ.get("GDELT_CROSS_CHECK", "0")
        not in ("0", "false", "False", ""))

    # --- The reference look: Wikipedia and Wikidata (§278) ---------------
    # Beside the main search, when the brief names a person or organisation,
    # its Wikipedia summary and Wikidata's facts (born, age computed in code,
    # current positions) join the packet as ONE extra source after the web
    # sources - background, never a current state. Never on an
    # outcome-dependent, weather or local question. See `wikimedia.py`.
    wikipedia: bool = field(
        default_factory=lambda: os.environ.get("WIKIPEDIA", "1")
        not in ("0", "false", "False", ""))
    # Wikimedia Enterprise's On-demand API (a free account is 50,000
    # requests a month). Empty: Wikipedia's keyless summary only.
    wikimedia_enterprise_username: str = field(
        default_factory=lambda: os.environ.get(
            "WIKIMEDIA_ENTERPRISE_USERNAME", "").strip())
    wikimedia_enterprise_password: str = field(
        default_factory=lambda: os.environ.get(
            "WIKIMEDIA_ENTERPRISE_PASSWORD", ""))
    # Enterprise requests a calendar month (UTC) before the keyless summary
    # takes over. Counted in `wikimedia.db`, so a restart does not reset it.
    wikimedia_monthly_requests: int = _env_int("WIKIMEDIA_MONTHLY_REQUESTS", 45000)
    # One request to Wikimedia.
    wikipedia_timeout_seconds: float = _env_float("WIKIPEDIA_TIMEOUT_SECONDS", 2.0)
    # How long past the main search the reference may still arrive. It never
    # holds the first word longer than this; later than this it is dropped.
    wikipedia_grace_seconds: float = _env_float("WIKIPEDIA_GRACE_SECONDS", 0.5)

    # --- The history archive (§308, `history_archive.py`) -----------------
    # Every written episode's articles are kept (intake, for Consuela the
    # housekeeper to digest, docs/FAM_AGENTS.md) with the episode's
    # source list; the facts it keeps are recalled beside the search as
    # dated earlier reporting. Never a private search or an attachment.
    archive: bool = field(
        default_factory=lambda: os.environ.get("ARCHIVE", "1")
        not in ("0", "false", "False", ""))
    # `sqlite` (ARCHIVE_DB, the default: tests, staging, a fresh clone) or
    # `atlas` (MongoDB Atlas, MONGODB_URI from FAM_SECRETS). `atlas` with no
    # URI turns the archive off and says so; it never falls back to the disk.
    archive_backend: str = field(
        default_factory=lambda: os.environ.get("ARCHIVE_BACKEND", "sqlite")
        .strip().lower())
    archive_db_name: str = field(
        default_factory=lambda: os.environ.get("ARCHIVE_DB_NAME", "fam").strip()
        or "fam")
    # One call to Atlas. A failure backs the archive off for a minute.
    archive_timeout_seconds: float = _env_float("ARCHIVE_TIMEOUT_SECONDS", 2.0)
    # The recall beside the search: how long past the main packet it may
    # still arrive (never longer in front of the first word), how many facts
    # it may add, and how close (cosine) a fact must be to the question.
    archive_recall: bool = field(
        default_factory=lambda: os.environ.get("ARCHIVE_RECALL", "1")
        not in ("0", "false", "False", ""))
    archive_grace_seconds: float = _env_float("ARCHIVE_GRACE_SECONDS", 0.5)
    archive_recall_limit: int = _env_int("ARCHIVE_RECALL_LIMIT", 6)
    archive_min_similarity: float = _env_float("ARCHIVE_MIN_SIMILARITY", 0.45)
    # Undigested articles kept before the oldest are dropped.
    archive_intake_max: int = _env_int("ARCHIVE_INTAKE_MAX", 500000)

    # How far apart the boot's background jobs start (§144): the story sweep
    # at once, the trending bank one stagger later, the DailyFAM edition two.
    # On 24/09 all three started in the same second, and EI timed out and
    # GDELT refused under the load of one minute. 0 starts them together.
    boot_stagger_seconds: float = _env_float("BOOT_STAGGER_SECONDS", 60.0)

    # --- the DailyFAM edition (§143, `daily_edition.py`) ------------------
    # Every DailyFAM episode is written in the background, before anybody
    # taps it: at these hours on this zone's wall clock, one episode per
    # distinct subject across every mix, dated for that day's edition. A tap
    # is an ordinary cache hit. A subject added between editions is written
    # in the background the moment its mix is saved. EI runs on every one.
    daily_edition: bool = field(
        default_factory=lambda: os.environ.get("DAILY_EDITION", "1")
        not in ("0", "false", "False", ""))
    daily_edition_timezone: str = field(
        default_factory=lambda: os.environ.get(
            "DAILY_EDITION_TIMEZONE", "America/New_York").strip())
    daily_edition_hours: str = field(
        default_factory=lambda: os.environ.get(
            "DAILY_EDITION_HOURS", "5").strip())
    # "Your myFAM is ready" (`push.py`, §562): one a day per person, at their
    # chosen or learned time, never when episodes are written.
    # Web Push needs a VAPID key pair (`python tools/vapid_keys.py` makes
    # one) and `requirements-push.txt`; without them every listen time is
    # kept and the interface says notifications are not set up yet.
    mix_reminders: bool = field(
        default_factory=lambda: os.environ.get("MIX_REMINDERS", "1")
        not in ("0", "false", "False", ""))
    vapid_public_key: str = field(
        default_factory=lambda: os.environ.get("VAPID_PUBLIC_KEY", "").strip())
    vapid_private_key: str = field(
        default_factory=lambda: os.environ.get("VAPID_PRIVATE_KEY", "").strip())
    # Who a push service contacts about this server's notifications.
    vapid_subject: str = field(
        default_factory=lambda: os.environ.get("VAPID_SUBJECT", "").strip())
    # Big stories and followed finals on the phone (`push_stories.py`, §562).
    # A story that names a subject somebody follows is told to them once
    # this many distinct outlets run it; a story for everybody is proposed in
    # /admin/push past the second bar and the ratio over the next-biggest,
    # and goes only once the owner approves it. 0 turns a kind off.
    push_breaking: bool = field(
        default_factory=lambda: os.environ.get("PUSH_BREAKING", "1")
        not in ("0", "false", "False", ""))
    push_breaking_followed_outlets: int = _env_int("PUSH_BREAKING_FOLLOWED_OUTLETS", 15)
    push_breaking_everyone_outlets: int = _env_int("PUSH_BREAKING_EVERYONE_OUTLETS", 40)
    push_breaking_ratio: float = _env_float("PUSH_BREAKING_RATIO", 2.0)
    push_finals: bool = field(
        default_factory=lambda: os.environ.get("PUSH_FINALS", "1")
        not in ("0", "false", "False", ""))
    # --- the watcher (§706, `watch.py`) -----------------------------------
    # News about what somebody follows, found as it emerges: every
    # `WATCH_SECONDS` each followed subject is matched against the headlines
    # of the last `WATCH_WINDOW_HOURS` in the GDELT copy (a local read), and
    # one small model call judges the matches. A yes is a tile on Made for
    # you and the episode a playlist holding the subject plays, for as long
    # as it is still being reported within `WATCH_EVENT_HOURS`. Needs an
    # Anthropic key and something to read or ask (the GDELT copy, GNews or
    # a web search key, §712); without them it makes nothing and every
    # surface is as it was. `WATCH=0` turns it off.
    watch: bool = field(
        default_factory=lambda: os.environ.get("WATCH", "1")
        not in ("0", "false", "False", ""))
    watch_seconds: float = _env_float("WATCH_SECONDS", 900.0)
    watch_window_hours: float = _env_float("WATCH_WINDOW_HOURS", 6.0)
    watch_event_hours: float = _env_float("WATCH_EVENT_HOURS", 48.0)
    # Distinct outlets a story needs before the judge is asked about it.
    watch_min_outlets: int = _env_int("WATCH_MIN_OUTLETS", 2)
    # Ceilings on one pass: subjects looked for (most followed first) and
    # stories shown to the judge (most outlets first).
    watch_max_subjects: int = _env_int("WATCH_MAX_SUBJECTS", 500)
    watch_max_judged: int = _env_int("WATCH_MAX_JUDGED", 30)
    watch_timeout_seconds: float = _env_float("WATCH_TIMEOUT_SECONDS", 45.0)
    # What the watcher asks besides reading the copy (§712, at the owner's
    # direction; no Tiingo, §713): each service has its own requests-a-day ceiling (0 = never
    # asked) and the hours before one subject is asked about again. GNews's
    # is **inside** the day's `GNEWS_DAILY_REQUESTS` (§848): the watcher may
    # spend at most this, and never into `GNEWS_TRENDING_RESERVE`
    # (`trending_bank.gnews_room_outside`). The web search (Perplexity
    # and Parallel, taking turns) is paid per request and kept for subjects
    # nothing else found anything about.
    watch_gnews_daily: int = _env_int("WATCH_GNEWS_DAILY", 600)
    watch_gnews_hours: float = _env_float("WATCH_GNEWS_HOURS", 3.0)
    watch_search_daily: int = _env_int("WATCH_SEARCH_DAILY", 100)
    watch_search_hours: float = _env_float("WATCH_SEARCH_HOURS", 8.0)
    # Followed companies whose tickers join Tiingo's markets sweep (§714),
    # most followed first; still one request a sweep. 0 adds none.
    watch_listings: int = _env_int("WATCH_LISTINGS", 40)
    # A followed company's own bars (§715, at the owner's direction): a
    # move this size is a story for its followers (never above
    # `STORIES_MARKET_MOVE_PERCENT`; 0 uses that), and one this size is
    # said plainly on the card and told to their phones (`PUSH_MOVES`).
    watch_move_percent: float = _env_float("WATCH_MOVE_PERCENT", 1.5)
    watch_big_move_percent: float = _env_float("WATCH_BIG_MOVE_PERCENT", 6.0)
    push_moves: bool = field(
        default_factory=lambda: os.environ.get("PUSH_MOVES", "1")
        not in ("0", "false", "False", ""))
    # The judge's model: a small call (`rule:small-calls-haiku`).
    watch_model: str = field(
        default_factory=lambda: os.environ.get(
            "WATCH_MODEL", SMALL_MODEL).strip() or SMALL_MODEL)
    # Email (`mail.py`, §244): the delivery password reset needs. Any SMTP
    # provider (Resend, Postmark, SES, Gmail); SMTP_PASSWORD is a credential
    # and is read through `credentials`, never from here. Without a host and
    # a sender, "Forgot password?" is not drawn and the server says why.
    smtp_host: str = field(
        default_factory=lambda: os.environ.get("SMTP_HOST", "").strip())
    smtp_port: int = field(
        default_factory=lambda: int(os.environ.get("SMTP_PORT", "587") or 587))
    smtp_username: str = field(
        default_factory=lambda: os.environ.get("SMTP_USERNAME", "").strip())
    # The From line, e.g. "FAM <hello@yourdomain.com>"; the provider must
    # have verified the address. Nothing invents one.
    mail_from: str = field(
        default_factory=lambda: os.environ.get("MAIL_FROM", "").strip())
    # Texts (`sms.py`, §587): Twilio, for the "you're off the waitlist"
    # notice. TWILIO_AUTH_TOKEN is a credential, read through `credentials`.
    # TWILIO_FROM is a +E.164 number or a Messaging Service id (MG...).
    twilio_account_sid: str = field(
        default_factory=lambda: os.environ.get("TWILIO_ACCOUNT_SID", "").strip())
    twilio_from: str = field(
        default_factory=lambda: os.environ.get("TWILIO_FROM", "").strip())
    # The length DailyFAM episodes are written and played at is
    # `BROWSE_MINUTES` (§147) - no longer a setting, because only searchFAM
    # offers a length.
    # Ceilings on one edition. Subjects followed by the most mixes are
    # written first; anything past a ceiling is written on the tap instead,
    # and the edition's report says how many.
    # Both editions write before anybody taps, so their writer calls go
    # through the Message Batches API at half price (§179): each edition
    # prepares every episode (brief, evidence) as before, then sends the
    # writers as one batch and reads each answer with the same reader a
    # stream uses. A batch that fails, or has not ended within
    # `EDITION_BATCH_WAIT_SECONDS`, is cancelled and what it did not answer
    # is written live - a saving never costs an episode. `EDITION_BATCH=0`
    # writes every episode live, as before.
    edition_batch: bool = field(
        default_factory=lambda: os.environ.get("EDITION_BATCH", "1")
        not in ("0", "false", "False"))
    edition_batch_wait_seconds: float = _env_float(
        "EDITION_BATCH_WAIT_SECONDS", 3600.0)
    edition_batch_poll_seconds: float = _env_float(
        "EDITION_BATCH_POLL_SECONDS", 30.0)
    # The mixes' edition, Trending and "Start here" buy their briefs at half
    # price too (§1040), the same requests in a batch. The wait is one cap for
    # the whole edition, cancelling included; past it the rest are asked live.
    edition_batch_briefs: bool = field(
        default_factory=lambda: (os.environ.get("EDITION_BATCH_BRIEFS", "").strip()
                                 or "1") not in ("0", "false", "False"))
    edition_brief_wait_seconds: float = _env_float(
        "EDITION_BRIEF_WAIT_SECONDS", 900.0)
    # Prefetch's script warms batched too (§654, the owner: "the writer for
    # episodes written ahead should be batched"): a cycle prepares each warm
    # as before, then sends its writers as one batch at half price, read by
    # the same `_ScriptReader`, under the editions' wait and poll; what the
    # batch does not answer is written live. Only at PREFETCH_LEVEL=script.
    # `PREFETCH_BATCH=0` writes each warm live, as before.
    prefetch_batch: bool = field(
        default_factory=lambda: os.environ.get("PREFETCH_BATCH", "1")
        not in ("0", "false", "False"))
    # Lifted at the owner's direction (§359): 0 is no ceiling, so every
    # subject an active mix follows is written ahead. Settable again here.
    daily_edition_max_episodes: int = _env_int("DAILY_EDITION_MAX_EPISODES", 0)
    daily_edition_max_dollars: float = _env_float("DAILY_EDITION_MAX_DOLLARS", 0.0)
    # A mix nobody has played (or made, or edited) in this many hours is
    # dormant (§359): the edition skips it, and opening it writes it. A
    # subject an active mix also follows is written all the same. 0 writes
    # every mix every morning, as before.
    daily_edition_active_hours: float = _env_float("DAILY_EDITION_ACTIVE_HOURS", 48.0)
    # Episodes an edition writes at once (§359), both editions. With the
    # ceilings lifted an edition can be thousands of episodes.
    edition_concurrency: int = _env_int("EDITION_CONCURRENCY", 6)
    # How long an edition episode about a game in progress stays current
    # (§359, at the owner's direction): its title, hook and category stay on
    # the tile, and a tap after this writes a new one. 0 is never current.
    edition_in_progress_seconds: float = _env_float("EDITION_IN_PROGRESS_SECONDS", 1800.0)
    # --- the myFAM rails edition (§359, `rails_edition.py`) ---------------
    # Every story the live pool holds - what Made for you ranks - written
    # whole at these hours on `DAILY_EDITION_TIMEZONE`'s clock, so a tap on
    # a rail tile is a cache hit and only the voice is left. A sports story
    # it wrote is held on the shelf until the next rails edition. No
    # ceiling by default (0); `RAILS_EDITION=0` leaves the rails to the tap.
    #
    # **Off by default since §706, at the owner's direction**: the rails are
    # a title and a direction again and the script is written on the tap -
    # followed topics now put far more tiles on them than one edition could
    # afford to write whole. The mixes' edition is untouched: a playlist
    # played in the last `DAILY_EDITION_ACTIVE_HOURS` is still written ahead.
    rails_edition: bool = field(
        default_factory=lambda: os.environ.get("RAILS_EDITION", "0")
        not in ("0", "false", "False", ""))
    rails_edition_hours: str = field(
        default_factory=lambda: os.environ.get(
            "RAILS_EDITION_HOURS", "5,17").strip())
    rails_edition_max_episodes: int = _env_int("RAILS_EDITION_MAX_EPISODES", 0)
    rails_edition_max_dollars: float = _env_float("RAILS_EDITION_MAX_DOLLARS", 0.0)
    # --- one budget for everything written ahead (§568, `ahead_budget.py`) --
    # Dollars a day, shared by the mixes' edition (myFAM on the listener's
    # screen), the rails edition and prefetch (DailyFAM on the screen). Each
    # stops at its own ceilings above or this one, whichever comes first, and
    # /admin says which. The day is the edition day (05:00 to 05:00 on
    # `DAILY_EDITION_TIMEZONE`). 0 is no shared ceiling: nothing changes.
    ahead_daily_dollars: float = _env_float("AHEAD_DAILY_DOLLARS", 0.0)
    # The fraction of it (0-1) only DailyFAM's writers - the rails edition
    # and prefetch - may spend, so the 05:00 mixes' edition cannot spend it
    # all first. 0 holds nothing back.
    ahead_dailyfam_share: float = _env_float("AHEAD_DAILYFAM_SHARE", 0.0)
    # How long to wait before trying a failed edition again.
    daily_edition_retry_seconds: float = _env_float(
        "DAILY_EDITION_RETRY_SECONDS", 1800.0)

    # --- the trending bank (§139, `trending_bank.py`, TRENDING.md) --------
    # Trending is an *edition*: built twice a day for every listener, its
    # episodes written ahead of the tap, and read by the rail between builds.
    # GNews is the only source: no fallback, and never the live pool. If
    # GNews cannot answer, the last edition stays up and the build retries.
    trending_bank: bool = field(
        default_factory=lambda: os.environ.get("TRENDING_BANK", "1")
        not in ("0", "false", "False", ""))
    # How many stories, and so how many episodes, one edition holds.
    trending_bank_size: int = _env_int("TRENDING_BANK_SIZE", 10)
    # When editions are built: hours of the day on this zone's wall clock.
    # A named zone rather than an offset, so 5am stays 5am across DST.
    trending_bank_timezone: str = field(
        default_factory=lambda: os.environ.get(
            "TRENDING_BANK_TIMEZONE", "America/New_York").strip())
    trending_bank_hours: str = field(
        default_factory=lambda: os.environ.get(
            "TRENDING_BANK_HOURS", "5,17").strip())
    # The bank writes at `BROWSE_MINUTES` (§147), the length every myFAM tap
    # asks for - minutes are in the cache key.
    # Whether an edition writes its episodes, or only its tiles. Off, a tap
    # writes the episode as any live tile does.
    trending_bank_write: bool = field(
        default_factory=lambda: os.environ.get("TRENDING_BANK_WRITE", "1")
        not in ("0", "false", "False", ""))
    # Whether each edition slot also writes the eight "Start here" questions
    # (`startup.STARTUP_TOPICS`) ahead of the tap, so their cards carry the
    # episode's own title - the company, the film, the finding - instead of
    # "A Big Company's Newest Bet" (9.29 packet). Off, a card is named only
    # after somebody's tap has written it (§161). Needs no GNews key.
    startup_write_ahead: bool = field(
        default_factory=lambda: os.environ.get("STARTUP_WRITE_AHEAD", "1")
        not in ("0", "false", "False", ""))
    # How long to wait before trying a failed edition again.
    trending_bank_retry_seconds: float = _env_float(
        "TRENDING_BANK_RETRY_SECONDS", 1800.0)
    # An edition older than this is not shown: yesterday's trending is not
    # trending. 36 hours is three missed builds.
    trending_bank_max_age_hours: float = _env_float(
        "TRENDING_BANK_MAX_AGE_HOURS", 36.0)

    # --- Communities to reach (`/admin/groups`, communities.py, §579) -------
    # Facebook groups, subreddits, X Communities, Discord servers and Slack
    # communities about FAM's subjects, found by web search through the
    # research backends, and Reddit's and X's read-only APIs where their keys
    # are set (§581) - never a signed-in scrape.
    # Each search is billed, so a run and a day are both capped.
    communities_max_searches: int = max(0, _env_int("COMMUNITIES_MAX_SEARCHES", 20))
    communities_daily_searches: int = max(0, _env_int("COMMUNITIES_DAILY_SEARCHES", 60))
    # Subjects one run searches, each on every chosen platform.
    communities_subjects: int = max(1, _env_int("COMMUNITIES_SUBJECTS", 5))
    # Leads one run reads (pitches and a message each) and leaves on the page.
    communities_shortlist: int = max(1, _env_int("COMMUNITIES_SHORTLIST", 12))
    # The pitches and the first message are Egan's (§580, `outreach_*`
    # with the other agents' settings); without him they are composed in code.

    # --- The ad agent (`/admin/ads`, §1006, rule:ad-agent) ------------------
    # One run stops at whichever comes first: this many minutes (never more
    # than 60, whatever this says) or this many tokens. The ceiling is
    # provisional until the pilot measures what a week uses.
    ad_run_minutes: float = _env_float("AD_RUN_MINUTES", 60.0)
    ad_run_tokens: int = max(0, _env_int("AD_RUN_TOKENS", 40_000))
    # A clip is scored with this many likes or this many shares.
    ad_min_likes: int = max(0, _env_int("AD_MIN_LIKES", 10_000))
    ad_min_shares: int = max(0, _env_int("AD_MIN_SHARES", 1_000))
    # The most clips one run scores, and the most it lists of each kind.
    ad_judge_limit: int = max(1, _env_int("AD_JUDGE_LIMIT", 30))
    ad_shortlist_attention: int = max(0, _env_int("AD_SHORTLIST_ATTENTION", 9))
    ad_shortlist_problem: int = max(0, _env_int("AD_SHORTLIST_PROBLEM", 4))

    # --- GNews (gnews.io), the bank's source -------------------------------
    # The key is the statement of intent: unset, Trending is empty and says so.
    gnews_key: str = field(
        default_factory=lambda: os.environ.get("GNEWS_KEY", "").strip())
    gnews_lang: str = field(
        default_factory=lambda: os.environ.get("GNEWS_LANG", "en").strip())
    # One top-headlines call per category (worldwide) and one per country
    # (general news) - fourteen requests with these defaults.
    gnews_categories: str = field(
        default_factory=lambda: os.environ.get(
            "GNEWS_CATEGORIES",
            "general,world,nation,business,technology,entertainment,sports,"
            "science,health").strip())
    gnews_countries: str = field(
        default_factory=lambda: os.environ.get(
            "GNEWS_COUNTRIES", "us,gb,ca,au,in").strip())
    # Articles per request. The free plan returns at most 10; Essential 25.
    gnews_max_articles: int = _env_int("GNEWS_MAX_ARTICLES", 10)
    # How many of the leading candidates get one search each, to count how
    # widely the story is being run (`totalArticles`). The popularity the
    # edition ranks on. 0 ranks on the headline feeds alone.
    gnews_corroborate: int = _env_int("GNEWS_CORROBORATE", 12)
    gnews_timeout_seconds: float = _env_float("GNEWS_TIMEOUT_SECONDS", 10.0)
    # The free plan allows one request a second; a little over, so a slow
    # clock never trips it.
    gnews_request_gap_seconds: float = _env_float(
        "GNEWS_REQUEST_GAP_SECONDS", 1.2)
    # The app's own ceiling on requests per UTC day, below the plan's so a
    # rebuild loop can never spend it. 100 is the free plan; Essential is
    # 1,000. Counted in the bank's database, so it holds across restarts.
    gnews_daily_requests: int = _env_int("GNEWS_DAILY_REQUESTS", 90)
    # How many of those requests are Trending's and nobody else's (§848, the
    # owner 12.10: "We need to limit GNews use for anything outside of
    # trending, there should be enough for trending everyday"). Everything
    # else that asks GNews - the watcher - is inside `GNEWS_DAILY_REQUESTS`
    # and may only spend what is left once this is set aside. 80 is three
    # editions of 26 requests: the day's two and one rebuilt.
    gnews_trending_reserve: int = _env_int("GNEWS_TRENDING_RESERVE", 80)

    # --- live provider credentials ---------------------------------------
    # One per vendor. Empty means that vendor is not configured, which
    # `/api/health` reports as its own state - never as "there is no live
    # information in the world". Keys are never written into source; these
    # come through the same chain as every other credential (process env >
    # FAM_SECRETS > .env > ~/.fam/env). See CREDENTIALS.md.
    # --- Player facts (§275) -------------------------------------------
    # A player's season figures and the league's injury report, beside the
    # scoreboard - never instead of it. Off with 0; nothing is asked without
    # BALLDONTLIE_API_KEY either way. See `balldontlie.py`.
    # The deeper sports outlines (§857): a preview by players, injuries and
    # play style, a game under way by who is carrying it and who is quiet.
    # Off until measured; see `episode_intelligence.SPORTS_DEPTH_SHAPES`.
    sports_depth: bool = field(
        default_factory=lambda: os.environ.get("SPORTS_DEPTH", "0")
        not in ("0", "false", "False", ""))
    player_facts: bool = field(
        default_factory=lambda: os.environ.get("PLAYER_FACTS", "1")
        not in ("0", "false", "False", ""))
    balldontlie_api_key: str = field(
        default_factory=lambda: os.environ.get("BALLDONTLIE_API_KEY", "").strip())
    # The plan bought on BALLDONTLIE's dashboard: free | all-star | goat |
    # all-access (every sport and endpoint, §419; FAM's plan). One
    # account covers every league. Nothing in an answer says which plan a key
    # is on, so the deploy says it, and an endpoint the plan does not reach
    # is not asked (`balldontlie.ENDPOINT_TIERS`). Free reaches players and
    # teams only - no injuries and no season figures.
    balldontlie_tier: str = field(
        default_factory=lambda: os.environ.get(
            "BALLDONTLIE_TIER", "free").strip().lower())
    # Which leagues a player is searched in when the question names none,
    # in order (`balldontlie.LEAGUES` keys). Empty is the built-in order.
    balldontlie_leagues: str = field(
        default_factory=lambda: os.environ.get("BALLDONTLIE_LEAGUES", "").strip())
    # How many leagues one unplaced name may be searched in. Each is one
    # request against the plan's per-minute limit.
    balldontlie_max_searches: int = _env_int("BALLDONTLIE_MAX_SEARCHES", 4)
    # How long one player's or team's report is reused, in seconds. Season
    # figures move once a game and an injury report a few times a day.
    balldontlie_cache_seconds: int = _env_int("BALLDONTLIE_CACHE_SECONDS", 900)
    balldontlie_base: str = field(
        default_factory=lambda: os.environ.get(
            "BALLDONTLIE_BASE", "https://api.balldontlie.io").strip().rstrip("/"))
    # --- TheSportsDB: team logos for the score cards (§816) ---------------
    # The premium key (12.8.26, the owner: "Go with TheSportsDB"); its V2 API
    # takes it in the X-API-KEY header. Unset, every card keeps its initials.
    sportsdb_api_key: str = field(
        default_factory=lambda: os.environ.get("SPORTSDB_API_KEY", "").strip())
    # The most new teams looked up in a day (a day's new cards are a few
    # dozen; this is a stop, not a pace).
    sportsdb_daily_lookups: int = _env_int("SPORTSDB_DAILY_LOOKUPS", 400)
    # --- Episode logos (§819, TEAM_LOGOS.md) ------------------------------
    # The same key, read by a second background job (`episode_logos.refresh`)
    # for the logos episodes wear; nothing a listener does reaches TheSportsDB.
    # 0 turns every logo off: nothing is fetched and none is read.
    episode_logos: bool = field(
        default_factory=lambda: os.environ.get("EPISODE_LOGOS", "1")
        not in ("0", "false", "False", ""))
    # Seconds between the refresh's requests: 0.7 stays inside TheSportsDB's
    # 100 a minute on the premium plan.
    episode_logos_pause_seconds: float = _env_float("EPISODE_LOGOS_PAUSE_SECONDS", 0.7)
    # --- Tiingo: market prices (§290, §418) -------------------------------
    # Markets: a quote from IEX and a ticker search; the only markets
    # provider. With the key set it is the markets provider. TIINGO_PLAN is
    # the plan bought: free | power | commercial | redistribution. The free
    # plan has FAM's own stops (45/hour, 950/day); a paid plan has none
    # (§421). The two ceilings set a stop on any plan; 0 means "from the plan".
    tiingo_api_key: str = field(
        default_factory=lambda: os.environ.get("TIINGO_API_KEY", "").strip())
    tiingo_hourly_requests: int = _env_int("TIINGO_HOURLY_REQUESTS", 0)
    tiingo_daily_requests: int = _env_int("TIINGO_DAILY_REQUESTS", 0)
    tiingo_plan: str = field(
        default_factory=lambda: os.environ.get("TIINGO_PLAN", "free").strip().lower())
    # Which plan each licensed provider is on, as bought on its dashboard
    # (§207). Nothing in the provider's answer says so, and the free plans of
    # both are licensed for development / personal use only - so the deploy
    # says it, and `/admin` and `/api/health` flag a free plan in use.
    # GNews: free | essential | business | enterprise.
    gnews_plan: str = field(
        default_factory=lambda: os.environ.get("GNEWS_PLAN", "free").strip().lower())
    ap_elections_key: str = field(
        default_factory=lambda: os.environ.get("AP_ELECTIONS_KEY", "").strip())
    ddhq_key: str = field(
        default_factory=lambda: os.environ.get("DDHQ_KEY", "").strip())
    # §747: Polymarket's prices for today's games (favourite, spread, total)
    # on a sports card before kickoff, asked on the sports sweep's clock
    # (`game_odds.py`). Keyless; off on staging (`spend_guard.FORCED`).
    game_odds: bool = field(
        default_factory=lambda: os.environ.get("GAME_ODDS", "1")
        not in ("0", "false", "False", ""))
    # §865: each game's season leaders and team figures for its matchup
    # page, read from BALLDONTLIE on the sports sweep's clock (`matchup.py`).
    # Off on staging (`spend_guard.FORCED`).
    matchup_stats: bool = field(
        default_factory=lambda: os.environ.get("MATCHUP_STATS", "1")
        not in ("0", "false", "False", ""))
    # §876: the pages' figures kept in MongoDB Atlas beside the archive
    # (`matchup_store.py`), read back at boot. Only where the archive is on
    # Atlas; off elsewhere, and on staging (`spend_guard.FORCED`).
    matchup_store: bool = field(
        default_factory=lambda: os.environ.get("MATCHUP_STORE", "1")
        not in ("0", "false", "False", ""))
    # §887: a company's stock page charts its last month of daily closes,
    # read from Tiingo inside the markets sweep for the companies people
    # follow, once a day each and at most this many a sweep. 0 reads none.
    # Off on staging (`spend_guard.FORCED`).
    stock_history_per_sweep: int = _env_int("STOCK_HISTORY_PER_SWEEP", 8)
    # §911: on a paid Tiingo plan the cap above is lifted to everything due,
    # and every company a price card can show is read, not only the
    # followed. The chart job reads what is due this often, whoever is
    # looking (`story_sources.fill_charts_forever`).
    stock_charts_seconds: int = _env_int("STOCK_CHARTS_SECONDS", 900)
    # Polymarket's public read API needs no credential.
    polymarket_base: str = field(
        default_factory=lambda: os.environ.get(
            "POLYMARKET_BASE", "https://gamma-api.polymarket.com").strip())

    # --- Prefetch ---------------------------------------------------------
    # Writing the episode before anybody asks for it - see `prefetch.py`.
    #
    # **On, at the owner's direction** (PROBLEMS.md §105). It shipped off on
    # the tier system's reasoning - the mechanism ready, the policy decided
    # with numbers - and the policy is now decided for the one surface that
    # can answer for itself: myFAM knows what somebody might tap before they
    # tap it, so the seconds episode intelligence costs there are seconds
    # nobody has to pay. What is on is the **cheap half** (see
    # `prefetch_level`): a brief, never a whole episode, so a wrong guess
    # costs one small model call rather than a script nobody hears.
    #
    # The ceilings below still bound it, `/api/health` still reports which
    # state a deploy is in, and `PREFETCH=0` restores the old behaviour
    # exactly: every tap pays for its own brief.
    prefetch: bool = field(
        default_factory=lambda: os.environ.get("PREFETCH", "1")
        not in ("0", "false", "False", ""))
    # brief | script - how much is paid in advance.
    #
    # `brief` runs contextual relevance only and keeps the result: one small
    # model call, and it removes the seconds episode intelligence costs. The
    # tap still pays retrieval and writing. `script` writes the whole episode,
    # so the tap pays nothing at all and a wrong guess costs a full episode.
    # Starting at `brief` buys most of the felt improvement for a fraction of
    # the waste, which is the right place to start with no hit rate in hand.
    prefetch_level: str = field(
        default_factory=lambda: os.environ.get("PREFETCH_LEVEL", "brief").strip().lower())
    # At `script` a question whose answer is a result is never written ahead:
    # the warm stops after its brief and keeps it for a tap (§1039). `0` stops
    # after the brief's first call and keeps nothing, so that tap waits for
    # its own brief. The owner's choice: money against the wait.
    prefetch_result_briefs: bool = field(
        default_factory=lambda: (os.environ.get("PREFETCH_RESULT_BRIEFS", "").strip()
                                 or "1") not in ("0", "false", "False"))
    # How many candidates one cycle may warm. Sources are interleaved, so this
    # is shared across them rather than being per source.
    prefetch_per_cycle: int = _env_int("PREFETCH_PER_CYCLE", 6)
    # A hard daily ceiling, in two currencies because they fail differently:
    # the count stops a runaway loop, the dollars stop a *correct* loop being
    # expensive - a 10-minute researched episode costs several times a
    # 1-minute one, so counting episodes alone does not bound the bill.
    prefetch_daily_episodes: int = _env_int("PREFETCH_DAILY_EPISODES", 50)
    # Briefs are counted apart from episodes and have their own ceiling,
    # because they cost a fraction of one. Counting a brief as an episode made
    # 50 briefs the whole day's warming - six per cycle, one cycle per browse -
    # so a deployment on the shipped level would stop before lunch with five
    # cents of the two dollars below spent, and nothing would say why.
    prefetch_daily_briefs: int = _env_int("PREFETCH_DAILY_BRIEFS", 400)
    prefetch_daily_dollars: float = _env_float("PREFETCH_DAILY_DOLLARS", 2.0)
    # How long the server must have gone without generating for a real
    # listener before it will spend on a guess. A speculative episode that
    # delays a real one has inverted the entire point of prefetching.
    prefetch_quiet_seconds: float = _env_float("PREFETCH_QUIET_SECONDS", 20.0)
    # The shortest gap between two cycles warmed for the same listener.
    #
    # myFAM schedules a cycle when it is drawn, and a browse page is drawn
    # often - opening the tab, coming back from a player, a pull to refresh.
    # Without a clock on it, one listener flicking between tabs would spend
    # the whole daily ceiling on the same six tiles. Five minutes is longer
    # than a browse and shorter than an episode, so a listener who comes back
    # to a genuinely different page gets a genuinely new cycle.
    prefetch_cycle_seconds: float = _env_float("PREFETCH_CYCLE_SECONDS", 300.0)
    # How long a warmed brief stays usable. A brief is a claim about *now* - a
    # why-now hypothesis and a recency window built this morning are wrong by
    # this evening - and a stale brief is worse than none, because it would
    # make the episode confidently about the wrong day.
    prefetch_brief_ttl_seconds: float = _env_float(
        "PREFETCH_BRIEF_TTL_SECONDS", 3600.0)
    # legacy | phase6 - see STREAMING_PIPELINES above.
    #
    # **phase6 is production.** It defaulted to `legacy` until the Phase 6 path
    # had been measured through the real interface; that is now done. Validated
    # on an RTX 4090 running this server with Chatterbox and the real prompt:
    # synthesis began before the model finished writing, playback stayed
    # continuous with no gap reaching the listener, the duration ceiling held,
    # and the first chunk was one complete thought with no word floor.
    #
    # `legacy` is kept, and kept tested, for exactly two things: the baseline
    # half of a comparison run (`tools/pod_production_test.sh` measures both on
    # one card), and the equivalence suite that proves the user-visible
    # contract survives the change of execution strategy. Nothing selects it
    # automatically - reaching it takes setting this variable by hand.
    #
    # An unrecognised value is refused at import rather than falling back: a
    # typo that quietly picks a pipeline is exactly the silent-success failure
    # this project has paid for more than once. `pipeline._phase6` refuses one
    # again at request time, so neither gate stands alone.
    streaming_pipeline: str = field(
        default_factory=lambda: os.environ.get(
            "STREAMING_PIPELINE", DEFAULT_PIPELINE).strip().lower()
    )

    cache_enabled: bool = field(
        default_factory=lambda: os.environ.get("CACHE_ENABLED", "1") not in ("0", "false", "False")
    )
    cache_backend: str = field(default_factory=lambda: os.environ.get("CACHE_BACKEND", "sqlite"))
    # Absolute, and derived from the project root when unset - a bare
    # filename would follow the working directory and quietly open a
    # different, empty cache. See paths.data_path.
    cache_path: str = field(
        default_factory=lambda: data_path("CACHE_PATH", "scripts.db")
    )
    # How long every cached episode is **kept**: one week, whatever it is
    # about (§143, at the owner's direction). Kept is not the same as
    # current - see `cache_ttl_seconds` below - and a kept episode carries
    # the time its information was sourced (`scripts.sourced_at`), which is
    # what decides whether a new request may be served it. The replay surface
    # (Explore, `cached_only`) plays anything kept, with that stamp on it;
    # every other request - a search, a tile, a shared link - is served only
    # one that is still current, and otherwise writes a new one.
    cache_life_seconds: int = _env_int("CACHE_LIFE_SECONDS", 7 * 86400)
    # How long an ordinary (evergreen) episode stays *current* - servable to
    # a new request as the answer. A week since §143 (it was a day), so an
    # evergreen episode is current for as long as it is kept.
    cache_ttl_seconds: int = _env_int("CACHE_TTL_SECONDS", 7 * 86400)
    # How long an episode about something time-sensitive stays current
    # ("latest", "today", a one-day evidence window, a result, a fixture
    # still to come). Still kept for `cache_life_seconds`, stamped with when
    # it was sourced. Two hours since §173 (it was fifteen minutes, thirty for
    # a scheduled game): the owner asked "upcoming dodgers game" twice
    # twenty-eight minutes apart and paid for two different episodes. A game
    # *in progress* is still never current - `ttl_for` returns 0 for it.
    cache_ttl_volatile: int = _env_int("CACHE_TTL_VOLATILE", 7200)
    # How long an episode written from a game card's tap while the game is
    # under way stays current (§859, the owner 12.10: "During the game, it
    # should be cached for 15 minutes"): `cache.game_ttl`. A preview is
    # current until kick-off and a final for `cache_ttl_seconds`. 0 restores
    # "a game in progress is never current" for those taps.
    game_live_cache_seconds: int = _env_int("GAME_LIVE_CACHE_SECONDS", 900)
    # How long an evergreen episode may be kept alive by being played (§134).
    # A play of an entry written at the ordinary ceiling pushes its expiry a
    # full `cache_ttl_seconds` forward, up to this age from when it was
    # written. The voice is a rented GPU, so an episode that keeps being
    # played is exactly the one whose stored audio is worth keeping - and a
    # fixed day from the first write threw it away on the busiest ones.
    # Anything shorter-lived (volatile words, a result-dependent question, a
    # one-day evidence window, a scheduled fixture) never slides, so nothing
    # here can make a claim about *now* outlive the window it was true in.
    # 0 turns sliding off and restores the fixed lifetime exactly.
    cache_max_age_seconds: int = _env_int("CACHE_MAX_AGE_SECONDS", 30 * 86400)
    # Use a small model to canonicalise queries before looking them up. Raises
    # the hit rate across differently-worded requests, at the cost of one fast
    # call (~400ms) in front of every request. See cache.canonical_key.
    cache_semantic_key: bool = field(
        default_factory=lambda: os.environ.get("CACHE_SEMANTIC_KEY", "0") not in ("0", "false", "False")
    )
    canonical_key_model: str = field(
        default_factory=lambda: os.environ.get("CANONICAL_KEY_MODEL", "claude-haiku-4-5")
    )

    # Match a question against *near* neighbours in the cache, not only the
    # identical one. The vector is computed when a script is written, so a
    # lookup costs a local scan (microseconds) rather than the model call
    # CACHE_SEMANTIC_KEY pays on every request. See embeddings.py.
    #
    # **On by default since §107**, which reverses the note this comment used
    # to carry. That note said to turn it on "once tools/bench_vector_cache.py
    # has been run on traffic that looks like yours", and the bench has now
    # been run:
    #
    #     without it   9 of 41 re-phrasings found an existing episode
    #     with it     23 of 41, with no false match at any threshold
    #     cost        8.93 ms scanning 400 vectors, on the miss path only
    #
    # Fourteen episodes not written, at roughly a cent each, for nine
    # milliseconds spent only when the exact key already missed. Nothing here
    # calls a model, so this is the one place in FAM where sharing more costs
    # nothing to try.
    #
    # The risk it accepts, unchanged and worth restating: a false near match
    # plays a confident answer to a question nobody asked, which breaks the
    # first duty of an episode. What makes it acceptable is *what refuses the
    # wrong pairs*. In the bench every must-not-collapse pair is refused by a
    # guard - identical numbers, lexical overlap, agreement about needing
    # today's facts - rather than by the cosine sitting just above it. The
    # cosine is the weak half and is measurably carrying nothing: the control
    # line, guards alone with the vector ignored, finds the same 23. That is
    # what a lexical embedding is worth, and it is the number to re-read on
    # the day a real sentence model is installed in ~/.fam/embed.
    #
    # That day was §131, and the number did not move: with all-MiniLM-L6-v2
    # the shipped point still finds 23/41, because the overlap guard decides.
    # Without the guard it finds 37 and serves "how old is the eiffel tower"
    # for "how tall" at 0.879 - so these defaults stand, and the model's
    # recall waits on a cross-encoder to check it.
    #
    # `CACHE_VECTOR=0` restores the old behaviour exactly.
    cache_vector: bool = field(
        default_factory=lambda: os.environ.get("CACHE_VECTOR", "1") not in ("0", "false", "False")
    )
    # Keep each episode's finished audio beside its script, so a cached episode
    # is replayed from the database and never synthesised again (§132, at the
    # owner's direction). The voice runs on a rented GPU, and replaying cached
    # episodes through it was the largest line on the bill. `0` restores
    # re-synthesis on every play exactly.
    audio_cache: bool = field(
        default_factory=lambda: os.environ.get("AUDIO_CACHE", "1") not in ("0", "false", "False")
    )
    # The byte ceiling for kept audio, least recently played out first. With
    # a bucket (§237) it bounds only the hot copy beside each row; an evicted
    # hot copy is read from the bucket next time, and without one an evicted
    # episode keeps its script and costs one re-synthesis. **Unset** means
    # 512 with the stores on the disk and 128 with them in Postgres (§252),
    # where the hot copy is database storage at the database's price
    # (`cache.audio_ceiling_mb`). Any value set wins. 0 = none.
    audio_cache_max_mb: int = _env_int("AUDIO_CACHE_MAX_MB", -1)
    # §237: how kept audio is packed. `opus` (the default) at
    # AUDIO_OPUS_BITRATE is about a twelfth of zlib's size for speech; it is
    # decoded back to the same PCM before it is streamed. `zlib` restores
    # §132's packing exactly. Opus needs PyAV and a rate it carries (24 kHz
    # production voices do); anything else is packed as zlib and says so.
    audio_codec: str = field(
        default_factory=lambda: os.environ.get("AUDIO_CODEC", "opus").strip().lower() or "opus"
    )
    audio_opus_bitrate: int = _env_int("AUDIO_OPUS_BITRATE", 24000)
    # How Opus packs it (§983). `voip`, its speech mode, is what every episode
    # has had; it came back 3 to 7 dB quieter between 4 and 8 kHz, where "s",
    # "t" and "f" live, at 24 and at 48 kbps alike. `clear` (libopus's
    # `lowdelay`) keeps that band for 8 to 21% more bytes. The packets are
    # ordinary Opus either way. `clear` since the owner heard
    # both (2026-12-24); episodes already kept stay as they were packed.
    audio_opus_mode: str = field(
        default_factory=lambda: os.environ.get("AUDIO_OPUS_MODE", "clear").strip().lower() or "clear")
    # §242: send Opus to a client that asks for it (`/api/audio?fmt=opus`),
    # at AUDIO_OPUS_BITRATE - about a sixteenth of raw PCM's bytes. A kept
    # Opus episode is passed through as stored; anything else is encoded as it
    # streams. 0 = always answer with PCM; the player falls back by itself.
    audio_stream_opus: bool = field(
        default_factory=lambda: os.environ.get("AUDIO_STREAM_OPUS", "1").strip() not in ("0", "false", "no", "off")
    )
    # §252: a replay whose Opus is in the bucket may be read by the client
    # straight from R2 - a signed link good for AUDIO_LINK_SECONDS - instead
    # of through this server, whose bandwidth is billed and R2's is not. Only
    # for a client that asks (`/api/audio?link=1`); a first play is streamed
    # as it is voiced either way. 0 = always stream, exactly as before.
    audio_links: bool = field(
        default_factory=lambda: os.environ.get("AUDIO_LINKS", "1").strip() not in ("0", "false", "no", "off")
    )
    audio_link_seconds: int = _env_int("AUDIO_LINK_SECONDS", 300)
    # §237: where kept audio lives. "" (the default) keeps it in scripts.db
    # as before; `r2` puts each episode in a Cloudflare R2 bucket and keeps
    # only its object name here, with the SQLite blob as a hot copy under
    # AUDIO_CACHE_MAX_MB. Credentials are R2_ACCESS_KEY_ID and
    # R2_SECRET_ACCESS_KEY (through FAM_SECRETS like every key).
    audio_store: str = field(
        default_factory=lambda: os.environ.get("AUDIO_STORE", "").strip().lower()
    )
    audio_bucket: str = field(
        default_factory=lambda: os.environ.get("AUDIO_BUCKET", "").strip()
    )
    r2_account_id: str = field(
        default_factory=lambda: os.environ.get("R2_ACCOUNT_ID", "").strip()
    )
    # How long every episode's audio is kept (§237, at the owner's
    # direction: a week, so recent listening plays it). After that, audio
    # somebody saved, shared or vibed moves to the bucket's Infrequent Access
    # class and the rest is deleted. The bucket's own lifecycle rule deletes
    # `recent/` a day later as a backstop (deploy/r2-lifecycle.json).
    audio_recent_days: int = _env_int("AUDIO_RECENT_DAYS", 7)

    # Cosine a near match must clear, and the share of words it must literally
    # share. Both measured, not chosen: tools/bench_vector_cache.py sweeps them
    # against 41 re-phrasings that should collapse and 20 pairs that must not.
    # This is the highest-recall setting at which *every* must-not-collapse
    # pair is refused by a guard rather than by the threshold - so there is no
    # near miss waiting for a query slightly unlike the ones measured.
    cache_vector_threshold: float = _env_float("CACHE_VECTOR_THRESHOLD", 0.68)
    cache_vector_overlap: float = _env_float("CACHE_VECTOR_OVERLAP", 0.6)
    # Rows a near-match scan will look at, newest first.
    cache_vector_scan: int = _env_int("CACHE_VECTOR_SCAN", 400)

    # --- Duration / pacing ------------------------------------------------
    min_minutes: int = 1
    max_minutes: int = 10
    # Words per minute a natural narrator hits. Used to size the script.
    target_wpm: float = _env_float("TARGET_WPM", 150.0)
    # How far the pacing controller may push the voice to hit the clock.
    min_wpm: float = _env_float("MIN_WPM", 115.0)
    max_wpm: float = _env_float("MAX_WPM", 185.0)
    # Accept anything inside this fraction of the requested length.
    duration_tolerance: float = _env_float("DURATION_TOLERANCE", 0.03)

    # --- Audio ------------------------------------------------------------
    sample_rate: int = _env_int("SAMPLE_RATE", 22050)
    channels: int = 1
    sample_width: int = 2  # 16-bit signed little-endian PCM

    # --- TTS --------------------------------------------------------------
    # auto | espeak | say | debug
    # A **development** override, not a production setting. Production does
    # not choose an engine: there is one production slot
    # (`tts.PRODUCTION_ENGINES`), filled by Chatterbox. This names a
    # development engine for deterministic local tests, and `auto` - the
    # default, and the only value a deployment should ever have - means "the
    # production engine, or a placeholder tone if this machine cannot run it".
    # It cannot name a production engine into existence: nothing here is one.
    tts_engine: str = field(default_factory=lambda: os.environ.get("TTS_ENGINE", "auto"))
    # --- Which machine speaks --------------------------------------------
    # chatterbox | remote. Fills the one production slot.
    #
    # `chatterbox` is Chatterbox in this process, on this machine's card. It is
    # the default, and the default is load-bearing: a hosted or rented voice
    # must never be reachable because nothing else happened to be installed.
    # That is the guard PROBLEMS.md §61 removed with WellSaid - `default_voice()`
    # returns the first offered voice, so merely registering a second engine
    # made it what every listener got - and this is it, re-added deliberately.
    # Nothing here auto-detects: a deployment that wants the remote voice says
    # so, and one that says nothing gets the in-process engine it always had.
    #
    # `remote` is the same Chatterbox on a card somewhere else, reached over
    # HTTP by `remote_voice.py`. Same weights, same reference recording, same
    # generation settings - so this changes where the GPU is and what it costs,
    # not what a listener hears.
    #
    # `none` is no voice of FAM's own (§1015): RunPod may be deleted, whatever
    # its settings still say. Mistral reads, with nothing behind it.
    voice_backend: str = field(
        default_factory=lambda: os.environ.get("VOICE_BACKEND", "chatterbox"))
    # --- The remote voice, when VOICE_BACKEND=remote ----------------------
    # runpod | http. The transport, and the only thing that differs between
    # RunPod Serverless (sleeps when idle, pays per second) and an always-on
    # pod (never cold, pays per hour). One worker image serves both, so moving
    # between them is this line plus the endpoint - never a code change.
    remote_voice_transport: str = field(
        default_factory=lambda: os.environ.get("REMOTE_VOICE_TRANSPORT", "runpod"))
    # transport=runpod: the endpoint id from the RunPod console, and the key
    # that authorises a job on it. The key goes through the credential chain
    # (process env, FAM_SECRETS, .env, ~/.fam/env) like every other secret.
    runpod_endpoint_id: str = field(
        default_factory=lambda: os.environ.get("RUNPOD_ENDPOINT_ID", ""))
    runpod_api_key: str = field(
        default_factory=lambda: os.environ.get("RUNPOD_API_KEY", ""))
    runpod_base_url: str = field(
        default_factory=lambda: os.environ.get(
            "RUNPOD_BASE_URL", "https://api.runpod.ai/v2"))
    # transport=http: the pod's base URL, and the shared secret it checks. An
    # exposed port with no token is somebody else's free TTS service billed to
    # your pod, so the worker warns at every boot when it is unset.
    remote_voice_url: str = field(
        default_factory=lambda: os.environ.get("REMOTE_VOICE_URL", ""))
    remote_voice_token: str = field(
        default_factory=lambda: os.environ.get("REMOTE_VOICE_TOKEN", ""))
    # The rate the worker's model emits. 24000 is Chatterbox's, and it must be
    # right *before* the first request: `app.py` writes the stream header from
    # `engine.sample_rate` before any audio has been asked for. The engine
    # refuses a reply that disagrees rather than playing it at the wrong pitch.
    remote_voice_sample_rate: int = _env_int("REMOTE_VOICE_SAMPLE_RATE", 24000)
    # Long enough to cover a cold serverless worker: container boot plus a ~10s
    # model load, on top of the synthesis itself. This is a ceiling on the
    # worst case, not a target - a warm worker answers a chunk in a couple of
    # seconds, and `remote_voice.wake()` exists so the worst case is rare.
    remote_voice_timeout: float = _env_float("REMOTE_VOICE_TIMEOUT", 180.0)
    remote_voice_connect_timeout: float = _env_float(
        "REMOTE_VOICE_CONNECT_TIMEOUT", 10.0)
    # How many chunks may be in flight at once. In-process Chatterbox is
    # pinned at one because a single card cannot run concurrent generations
    # safely; that is a property of the card, not of the interface, so a
    # remote backend that can fan out across workers sets its own ceiling.
    remote_voice_concurrency: int = _env_int("REMOTE_VOICE_CONCURRENCY", 4)
    # Which reference the worker clones, when it offers more than one. Blank
    # means the worker's own default, which is reference_3.
    remote_voice_id: str = field(
        default_factory=lambda: os.environ.get("REMOTE_VOICE_ID", ""))
    # Don't send a second wake within this many seconds: a serverless worker
    # that is already booting does not boot faster for being asked twice, and
    # each ask is a queued job.
    remote_voice_wake_interval: float = _env_float(
        "REMOTE_VOICE_WAKE_INTERVAL", 60.0)
    # How many always-on ("active") workers the RunPod endpoint keeps, as set
    # in its console (§578). 0 is a pure pay-per-second endpoint. Above 0,
    # nothing is asleep, so no wake job is sent, and at most this many chunks
    # are in flight at once (the lower of this and REMOTE_VOICE_CONCURRENCY):
    # a chunk queued behind a busy active worker makes RunPod boot a flex
    # worker, billed for its boot, the chunk and its idle timeout.
    remote_voice_active_workers: int = _env_int("REMOTE_VOICE_ACTIVE_WORKERS", 0)
    # Voice ahead (§610, at the owner's direction): while an always-on
    # worker has nobody to voice, it voices the myFAM and DailyFAM episodes
    # the editions already wrote, and keeps the audio, so a tap replays it.
    # Only with an always-on worker (REMOTE_VOICE_ACTIVE_WORKERS above 0, a
    # pod, or a card in-process): on a pay-per-second endpoint the same
    # work would be a bill. A listener always comes first - nothing starts
    # while one is being voiced, nor for VOICE_AHEAD_QUIET_SECONDS after.
    voice_ahead: bool = field(
        default_factory=lambda: os.environ.get("VOICE_AHEAD", "1") not in ("0", "false", "False"))
    voice_ahead_quiet_seconds: float = _env_float("VOICE_AHEAD_QUIET_SECONDS", 3.0)
    # Which written-ahead episodes it voices, by the cache row's origin.
    voice_ahead_origins: str = field(default_factory=lambda: os.environ.get(
        "VOICE_AHEAD_ORIGINS", "myfam,dailyfam,trending,startup,push,prefetch"))
    # Episodes looked at per pass, newest first.
    voice_ahead_scan: int = _env_int("VOICE_AHEAD_SCAN", 300)
    # Flex workers FAM may make RunPod start beside the active ones (§613):
    # the console's Max workers less its Active workers. With an active
    # worker, chunks in flight are the active plus these (capped by
    # REMOTE_VOICE_CONCURRENCY); one over the active count waits in RunPod's
    # queue, which goes to whichever worker frees first or boots a flex one,
    # billed per second for its boot, the chunk and the idle timeout. 0 keeps
    # §578: nothing ever queues, so no flex worker ever starts.
    remote_voice_flex_workers: int = _env_int("REMOTE_VOICE_FLEX_WORKERS", 0)
    # §783: while RunPod's own answer for the endpoint can be read (its
    # workersMin and workersMax, a free read every voice supervisor beat),
    # it replaces the two settings above, so scaling the voice is one change
    # in the endpoint's console. The settings are used whenever RunPod
    # cannot be read. 0 uses the settings always (before §783).
    remote_voice_workers_from_runpod: bool = field(
        default_factory=lambda: os.environ.get(
            "REMOTE_VOICE_WORKERS_FROM_RUNPOD", "1").strip().lower()
        not in ("0", "false", "no", "off"))
    # The hybrid (§784, docs/operations/HYBRID_VOICE_PLAN.md): a pod is the
    # always-on card and the RunPod endpoint, at Active workers 0, only takes
    # a listener's chunk the pod cannot take in time. Background voicing
    # never leaves the pod, and no wake is sent while the pod is healthy.
    # 0 is the behaviour before §784 exactly.
    remote_voice_hybrid: bool = field(
        default_factory=lambda: os.environ.get(
            "REMOTE_VOICE_HYBRID", "0").strip().lower()
        not in ("0", "false", "no", "off", ""))
    # A listener's chunk goes to an idle endpoint worker only when the pod's
    # queue would make it wait longer than this.
    hybrid_overflow_seconds: float = _env_float("HYBRID_OVERFLOW_SECONDS", 1.0)
    # What a cold endpoint worker is assumed to cost until enough slow starts
    # have been measured to replace it (§329 measured ~73 s before §783).
    hybrid_cold_start_seconds: float = _env_float("HYBRID_COLD_START_SECONDS", 73.0)
    # The pod watchdog (§965, docs/operations/POD_WATCHDOG_PLAN.md): with the
    # hybrid on, a pod gone for POD_WATCHDOG_MINUTES (two witnesses) is
    # replaced from the owner's template, the endpoint holding one warm worker
    # meanwhile. The only code that writes to RunPod. Off by default.
    pod_watchdog: bool = field(
        default_factory=lambda: os.environ.get(
            "POD_WATCHDOG", "0").strip().lower()
        not in ("0", "false", "no", "off", ""))
    pod_watchdog_minutes: float = _env_float("POD_WATCHDOG_MINUTES", 10.0)
    pod_watchdog_cooldown_hours: float = _env_float("POD_WATCHDOG_COOLDOWN_HOURS", 6.0)
    pod_bridge_hours: float = _env_float("POD_BRIDGE_HOURS", 12.0)
    pod_template_id: str = field(
        default_factory=lambda: os.environ.get("POD_TEMPLATE_ID", "").strip())
    # RunPod's GPU type ids, tried in order (a v2 create takes one type).
    pod_gpu_types: str = field(
        default_factory=lambda: os.environ.get(
            "POD_GPU_TYPES",
            "NVIDIA GeForce RTX 3090,NVIDIA GeForce RTX 4090").strip())
    # Only pods whose name starts with this are ever counted, made or ended.
    pod_name_prefix: str = field(
        default_factory=lambda: os.environ.get(
            "POD_NAME_PREFIX", "fam-voice").strip())
    # Just-in-time voicing on a shared worker (§614): an episode waits while
    # its listener already has this many seconds of audio in hand, so the
    # worker serves somebody else, and an episode left part-way voices no
    # more than this past where they stopped. 0 voices as far ahead as it
    # can (before §614). Never applies to a voice on this machine.
    voice_lead_seconds: float = _env_float("VOICE_LEAD_SECONDS", 25.0)
    # --- Finding the worker, rather than being told where it is ----------
    # `voice_control.py` is the whole of this. The settings below decide how
    # hard FAM works to keep its own address for the voice correct while
    # RunPod moves pods around underneath it. PROBLEMS.md §112.
    #
    # auto | off. `off` is exactly the behaviour before the ladder existed:
    # the configured transport and address, nothing discovered, no failover.
    # An escape hatch for debugging, not a product decision - every rung of
    # the ladder is the same worker image speaking the same voice.
    voice_discovery: str = field(
        default_factory=lambda: os.environ.get("VOICE_DISCOVERY", "auto"))
    # The pod to look for through RunPod's API, by **name or id**, comma
    # separated if there is more than one. A name survives a pod being
    # destroyed and recreated from the same template; an id does not, which is
    # why the name is the thing to set.
    runpod_pod: str = field(
        default_factory=lambda: (os.environ.get("RUNPOD_POD")
                                 or os.environ.get("RUNPOD_POD_ID", "")))
    # RunPod's API, asked in this order (§179): REST v2, the one with long-term
    # support; REST v1, which RunPod retires on 2026-11-15 (410 Gone after);
    # GraphQL, rate limited from 2026-10-27 and retired in January 2027. The
    # older two stay as later rungs until their dates pass, so a v2 change
    # costs a rung rather than the voice.
    runpod_api_url: str = field(
        default_factory=lambda: os.environ.get(
            "RUNPOD_API_URL", "https://api.runpod.io/v2"))
    runpod_rest_url: str = field(
        default_factory=lambda: os.environ.get(
            "RUNPOD_REST_URL", "https://rest.runpod.io/v1"))
    runpod_graphql_url: str = field(
        default_factory=lambda: os.environ.get(
            "RUNPOD_GRAPHQL_URL", "https://api.runpod.io/graphql"))
    # The port inside the worker container. RunPod's proxy URL is built from
    # it, and a mismatch here is the 404 that reads like a missing route
    # (PROBLEMS.md §78).
    voice_worker_port: int = _env_int("VOICE_WORKER_PORT", 8001)
    # Whether a worker may be reached over plain HTTP on the open internet.
    #
    # Off, because the bearer token and every sentence of the script ride on
    # that connection in clear. It exists because the alternative turned out
    # to be worse: RunPod's proxy is the only TLS address a pod has, and that
    # proxy is Cloudflare, which refuses server-to-server requests it serves
    # to a browser - so on a pod the choice is a raw TCP port or no voice at
    # all (PROBLEMS.md §117). Switching it on is a decision about *this*
    # deployment's threat model, which is why it is a variable somebody sets
    # rather than a default somebody discovers.
    #
    # It widens nothing on its own: a plain address still has to be verified
    # like any other, and the token still has to match.
    voice_allow_plain_http: bool = field(
        default_factory=lambda: os.environ.get(
            "VOICE_ALLOW_PLAIN_HTTP", "0") not in ("0", "false", "False")
    )
    # A registration that has not been renewed inside this many seconds stops
    # being offered. Five minutes is five missed heartbeats.
    voice_registry_ttl: float = _env_float("VOICE_REGISTRY_TTL", 300.0)
    # The shared secret a worker presents to say where it is. **Unset means
    # registration is refused**, because an open registration endpoint lets
    # anybody redirect every script FAM writes to a machine of their own.
    voice_registry_token: str = field(
        default_factory=lambda: os.environ.get("VOICE_REGISTRY_TOKEN", ""))
    # How long a verified endpoint is trusted without being checked again.
    # The synth path pays nothing inside this window.
    voice_verify_ttl: float = _env_float("VOICE_VERIFY_TTL", 120.0)
    # How often the supervisor re-checks, so a pod that died is known before
    # a listener finds out. 0 switches the background loop off; the request
    # path still resolves on demand.
    voice_supervise_seconds: float = _env_float("VOICE_SUPERVISE_SECONDS", 60.0)
    # A ceiling on a control-plane probe. These run in front of a listener on
    # the first request after a change, so they are short by design: a health
    # check that hangs is worse than one that fails.
    voice_probe_timeout: float = _env_float("VOICE_PROBE_TIMEOUT", 8.0)
    # How long a failed endpoint is sorted to the back of the ladder. Never
    # dropped - if it is all there is, a stale failure must not be the reason
    # nobody can speak.
    voice_retry_seconds: float = _env_float("VOICE_RETRY_SECONDS", 60.0)
    # --- Chatterbox: the production voice --------------------------------
    # Where the model runs. `auto` picks cuda, then mps, and refuses cpu -
    # Chatterbox on a CPU is slower than speech, so an episode would starve.
    chatterbox_device: str = field(
        default_factory=lambda: os.environ.get("CHATTERBOX_DEVICE", "auto"))
    # The recording Chatterbox clones. Per-machine state, never in the repo:
    # it is somebody's voice. Defaults to reference_3.wav in the shared voice
    # folder, and a rights record must sit beside it clearing consent,
    # commercial use and synthetic voice, or the engine reports unavailable.
    chatterbox_reference: str = field(
        default_factory=lambda: os.environ.get("CHATTERBOX_REFERENCE", ""))
    # Each chunk's sampling is seeded from the voice and the words (§176), so
    # the same sentence in the same voice comes out the same every time, and
    # an episode is not a fresh roll of the accent on every chunk. `0` returns
    # to unseeded sampling, which is what every judgement before §176 heard.
    chatterbox_seeded: bool = field(
        default_factory=lambda: os.environ.get("CHATTERBOX_SEEDED", "1")
        .strip().lower() not in ("0", "false", "no", "off"))
    # One pace for a whole episode (`pace_level.py`, the owner's 11.12
    # notes): Chatterbox picks its own tempo per chunk, so the voice sped up
    # and slowed down at the seams. Each chunk is stretched (WSOLA, pitch
    # kept) towards the episode's median pace, by at most PACE_LEVEL_MAX
    # either way, when it is further off than PACE_LEVEL_DEADBAND. `0` off.
    pace_level: bool = field(
        default_factory=lambda: os.environ.get("PACE_LEVEL", "1")
        .strip().lower() not in ("0", "false", "no", "off"))
    pace_level_max: float = _env_float("PACE_LEVEL_MAX", 0.15)
    pace_level_deadband: float = _env_float("PACE_LEVEL_DEADBAND", 0.04)
    # Mixed into every chunk's seed. Seeding makes a bad take permanent -
    # the same sentence comes out the same way every time - so changing this
    # re-rolls every sentence at once. Blank is the default roll.
    chatterbox_seed_salt: str = field(
        default_factory=lambda: os.environ.get("CHATTERBOX_SEED_SALT", "").strip())
    # A reading that runs about twice its words' length (the same sentence
    # said twice, which Chatterbox's English model does not guard against)
    # is taken once more from a second seed, keeping the take nearer the
    # planned length (§652, `tts.ChatterboxEngine._retake_if_said_twice`).
    # Set on the voice worker. `0` keeps every first take.
    chatterbox_retake: bool = field(
        default_factory=lambda: os.environ.get("CHATTERBOX_RETAKE", "1")
        .strip().lower() not in ("0", "false", "no", "off"))
    # A reading with a held, sung note after its words - half a second of one
    # vowel at twice the speaking pitch (the owner, 12.10) - is taken once
    # more from a second seed, keeping the take without it; when both sing,
    # the note is silenced (§856, `squeal.py`). Set on the voice worker.
    # `0` keeps every first take as it came.
    chatterbox_squeal_retake: bool = field(
        default_factory=lambda: os.environ.get("CHATTERBOX_SQUEAL_RETAKE", "1")
        .strip().lower() not in ("0", "false", "no", "off"))
    # §446: Chatterbox's speech-token loop without the work it throws away
    # (`chatterbox_speed.py`): every layer's attention maps and hidden states
    # on every token, which forces eager attention, and a CPU wait after every
    # token. Same settings, same seeded draws; SDPA instead of eager attention
    # is the one numerical difference, so it is off until a card has measured
    # it (`tools/bench_voice_speed.py`) and `verify_voice.py --fingerprint`
    # passes with it on. Only ever runs on chatterbox-tts 0.1.7's English model.
    chatterbox_fast: bool = field(
        default_factory=lambda: os.environ.get("CHATTERBOX_FAST", "0")
        .strip().lower() in ("1", "true", "yes", "on"))
    # With the fast loop: the transformer in bf16. Changes the numbers more
    # than SDPA does, so it is a separate switch and must be listened to.
    chatterbox_bf16: bool = field(
        default_factory=lambda: os.environ.get("CHATTERBOX_BF16", "0")
        .strip().lower() in ("1", "true", "yes", "on"))
    # With the fast loop: `torch.compile` the transformer. Set
    # TORCHINDUCTOR_CACHE_DIR to a folder on the network volume, or every cold
    # worker spends 20-60 s compiling before its first chunk.
    chatterbox_compile: bool = field(
        default_factory=lambda: os.environ.get("CHATTERBOX_COMPILE", "0")
        .strip().lower() in ("1", "true", "yes", "on"))
    # How many tokens pass between checks for the end of speech - the loop's
    # only CPU wait. Tokens after the stop token are discarded, so this costs
    # at most this many wasted steps at a chunk's end and changes no audio.
    chatterbox_eos_check_every: int = _env_int("CHATTERBOX_EOS_CHECK_EVERY", 16)
    # The fingerprint of the recording every voice worker must clone (§176):
    # the sha256 `tools/pack_for_pod.py` prints. Set, a worker reporting a
    # different recording is refused rather than used - a swapped pod used to
    # change the voice in silence. Blank checks nothing and reports it.
    voice_reference_sha256: str = field(
        default_factory=lambda: os.environ.get("VOICE_REFERENCE_FINGERPRINT", "")
        .strip().lower())
    # Per-machine voice state lives in one shared per-user folder
    # (~/.fam/voices by default), NOT inside the project, so a new version of
    # the app finds it already there instead of fetching it again. This is
    # where Chatterbox's reference recording lives. Override with
    # FAM_VOICES_DIR. See voice_store.py.
    voices_dir: str = field(default_factory=lambda: str(voice_store.voices_dir()))
    espeak_binary: str = field(
        default_factory=lambda: os.environ.get("ESPEAK_BIN", "espeak-ng")
    )
    espeak_voice: str = field(default_factory=lambda: os.environ.get("ESPEAK_VOICE", "en-us"))
    # macOS `say`: present on every Mac, so nothing needs installing there.
    say_binary: str = field(default_factory=lambda: os.environ.get("SAY_BIN", "say"))
    say_voice: str = field(default_factory=lambda: os.environ.get("SAY_VOICE", ""))

    # --- Server -----------------------------------------------------------
    host: str = field(default_factory=lambda: os.environ.get("HOST", "0.0.0.0"))
    port: int = _env_int("PORT", 8000)
    # Simple abuse guard: seconds between generations from one client.
    rate_limit_seconds: float = _env_float("RATE_LIMIT_SECONDS", 3.0)
    # How many of those seconds may be spent at once. A hard gate refused the
    # second of two taps a listener genuinely makes - switching voice, or
    # tapping the episode again while it was still loading - so the pace is a
    # small bucket instead. The sustained rate is unchanged; only a burst is
    # forgiven. 1 restores the old one-at-a-time gate.
    rate_limit_burst: int = _env_int("RATE_LIMIT_BURST", 3)
    # The cheap endpoints - JSON reads and cache lookups - need a ceiling, not
    # a pace. Opening a tab fires several at once, so anything that throttles
    # a burst throttles correct use. 0 switches it off.
    read_limit_per_window: int = _env_int("READ_LIMIT_PER_WINDOW", 60)
    # --- Public API -------------------------------------------------------
    # Tier quotas. **Off by default and in production** (§519 turned them off;
    # `render.yaml` sets `ENFORCE_QUOTAS=0` on `fam`; admin accounts are unlimited in
    # `app._tier`, and `/api/admin/plan` moves anyone else). The whole mechanism stays - tiers, limits, counters,
    # reservations, refunds, the refusal and the screen it raises - and
    # `ENFORCE_QUOTAS=1` turns it on in one place on the day the product
    # decides to. What is deliberately not happening yet is *refusing a
    # listener*, because nothing sells them a way past a refusal: there is no
    # payment (ACCOUNTS.md), so an enforced free tier is a wall with no door.
    #
    # This was on by default, and the reasoning was sound as far as it went:
    # the thing it protects is a GPU and a metered API key reachable by anyone
    # who has the URL, and a ceiling that has to be switched on is a ceiling
    # that is off on the machine nobody checked. Two things answer that while
    # it is off. `_rate_limit` still paces every generation per listener, so
    # the server cannot be spun faster than it could before; and `metering.py`
    # still records every episode and what it cost, so spend is *visible*
    # even where it is not *capped*. Visible-and-uncapped is a deliberate
    # position for a beta with no checkout, not an oversight - and it is the
    # one thing to revisit before this is open to strangers at scale.
    enforce_quotas: bool = field(
        default_factory=lambda: os.environ.get("ENFORCE_QUOTAS", "0")
        not in ("0", "false", "False", "")
    )
    # Browser origins allowed to call this server, comma separated. Empty means
    # same-origin only, which is what a localhost run and the bundled interface
    # want. A native app is not a browser and sends no Origin, so it needs
    # nothing here - this exists for a web client served from somewhere else.
    #
    # Deliberately not defaulted to "*": with credentialed requests the browser
    # refuses that combination anyway, so a wildcard here would be a setting
    # that looks permissive, is not, and hides the real fix.
    api_origins: str = field(default_factory=lambda: os.environ.get("API_ORIGINS", ""))
    # Audiences accepted from a Google or Apple identity token, comma
    # separated: the iOS bundle id, and any web client id. Empty means that
    # provider is switched off, and `/api/health` says so rather than the
    # sign-in button failing at the point somebody presses it.
    google_client_ids: str = field(
        default_factory=lambda: os.environ.get("GOOGLE_CLIENT_IDS", ""))
    apple_client_ids: str = field(
        default_factory=lambda: os.environ.get("APPLE_CLIENT_IDS", ""))
    # Sign in with Apple on the web invite page (`/invite/<code>`; the owner
    # 12.16, beta-invite-onboarding-spec.md): the Services ID made for the
    # website in the Apple Developer account. It must also be listed in
    # `apple_client_ids`, which is what the server verifies against. Unset,
    # or not listed, the page draws no Apple button - never one that fails
    # when pressed (`no-dead-controls`) - and claims by email alone.
    apple_web_services_id: str = field(
        default_factory=lambda: os.environ.get("APPLE_WEB_SERVICES_ID", "").strip())
    # Where this server is reachable from the internet, for share links.
    # Unset, a share still works and its link comes back relative - what must
    # never happen is a link that names `localhost` being posted to LinkedIn,
    # so nothing here invents a host. `sharing.py` says so, and the interface
    # shows the share as not-yet-public rather than pretending.
    public_base_url: str = field(
        default_factory=lambda: os.environ.get("PUBLIC_BASE_URL", "").rstrip("/"))
    # The app's own address, the one people are sent to (the owner, 10.1:
    # familiarize.net). An invite from the Friends page names this rather
    # than whatever host the page happens to be open on - a preview, a
    # Render URL - and a referral link falls back to it when the request
    # names no public host. Not the same as `public_base_url`: that one says
    # where *this* server is reached, which on staging is not here.
    app_home_url: str = field(
        default_factory=lambda: os.environ.get(
            "APP_HOME_URL", "https://familiarize.net").strip().rstrip("/"))
    # Where a share recipient is sent when they press anything that is not
    # play. Unset on every deployment until the app actually ships, and
    # nothing here invents a URL: an App Store link that 404s is a worse
    # first impression than no button, so the landing page draws those
    # controls only when this is set (see `sharing.landing_payload`). The
    # same rule `public_base_url` above keeps, for the same reason.
    app_store_url: str = field(
        default_factory=lambda: os.environ.get("APP_STORE_URL", "").strip())
    # Where an invite sends an iPhone once FAM is open (§1008): the App Store
    # page made for invites (a custom product page, whose first screenshot is
    # the opened envelope). Unset, an invite goes to `app_store_url`; with
    # neither, an invite forwards nobody and claims on its own page.
    app_store_invite_url: str = field(
        default_factory=lambda: os.environ.get("APP_STORE_INVITE_URL", "").strip())
    # How many invites by name one member may make in an hour (0 = no
    # limit): each is a public page and a picture to draw.
    invites_per_hour: int = _env_int("INVITES_PER_HOUR", 30)
    # The iPhone beta's public TestFlight link (https://testflight.apple.com
    # /join/...), which the "you're off the waitlist" email carries with the
    # steps to install it (§720, `waitlist_notify.beta_steps`). Unset, the
    # email says nothing about an iPhone app - the rule `app_store_url` keeps.
    testflight_url: str = field(
        default_factory=lambda: os.environ.get("TESTFLIGHT_URL", "").strip())
    # The website's playable episodes (§732, `website_episodes`): share
    # links, share ids or episode titles, separated by `|`. Each plays on the
    # homepage and is the `/s/<id>` link with its door to the waitlist.
    website_episodes: str = field(
        default_factory=lambda: os.environ.get(
            "WEBSITE_EPISODES", website_episodes_mod.DEFAULT).strip())
    # The iOS app's identity, for universal links (APP_STORE.md): Apple's
    # ten-character Team ID from the developer account, and the app's bundle
    # id. Both unset until the account exists, and then
    # `/.well-known/apple-app-site-association` answers 404 rather than
    # naming an app that is not there - the same rule as `app_store_url`.
    # The published contact for reports and the terms (App Store 1.2): an
    # address that a person reads. Unset, the terms page and the report sheet
    # point at the in-app report button alone - which Apple will not accept
    # on its own, so set it before submitting (APP_STORE.md).
    support_email: str = field(
        default_factory=lambda: os.environ.get("SUPPORT_EMAIL", "").strip())
    # Who is emailed when a report arrives (`moderation.ReportAlerts`), so
    # the 24-hour promise does not rest on remembering to open /admin. Unset,
    # SUPPORT_EMAIL is told; with neither, nobody is, and /api/health says so.
    moderation_email: str = field(
        default_factory=lambda: os.environ.get("MODERATION_EMAIL", "").strip())
    apple_team_id: str = field(
        default_factory=lambda: os.environ.get("APPLE_TEAM_ID", "").strip())
    # The two story hand-offs (`sharing.story_handoffs`, SHARING.md). Both
    # are public identifiers that ship inside the app, not credentials:
    # Meta's Facebook App ID, which `instagram-stories://share` has required
    # as `source_application` since January 2023, and the Snap Kit OAuth
    # client id that Creative Kit Lite's `snapchat://creativekit/preview`
    # checks against the app's bundle id. Set here rather than built into
    # the app so a TestFlight build turns them on with no new build. Unset,
    # the story destinations go through iOS's share sheet as before.
    instagram_app_id: str = field(
        default_factory=lambda: os.environ.get("INSTAGRAM_APP_ID", "").strip())
    snapchat_client_id: str = field(
        default_factory=lambda: os.environ.get("SNAPCHAT_CLIENT_ID", "").strip())
    # Sign in with Apple's server key (`apple_tokens.py`): the Key ID of a
    # key with "Sign in with Apple" enabled. The key itself is a credential,
    # APPLE_PRIVATE_KEY, read through `credentials` and never from here. With
    # both and APPLE_TEAM_ID, a deleted account's Apple link is revoked, as
    # App Store guideline 5.1.1(v) requires of an app using Apple sign-in.
    apple_key_id: str = field(
        default_factory=lambda: os.environ.get("APPLE_KEY_ID", "").strip())
    ios_bundle_id: str = field(
        default_factory=lambda: os.environ.get("IOS_BUNDLE_ID", "").strip())
    # The pre-launch waitlist (WAITLIST.md). On, the app is closed to anybody
    # whose account is not 'active': guests and waitlisted accounts are sent
    # to /waitlist, every new account starts 'waitlisted', and the app's API
    # answers them 403. Off by default so a development server and the test
    # suite are the app as it was; production turns it on until launch, and
    # launch is setting it back to 0.
    # The table demo (§847): how long a demo's dummy account may sit unused
    # before the sweep erases it. Its exit control and the next demo on the
    # same device erase it sooner; this catches a closed tab.
    demo_idle_hours: float = _env_float("DEMO_IDLE_HOURS", 2.0)
    waitlist: bool = field(
        default_factory=lambda: os.environ.get("WAITLIST", "0")
        not in ("0", "false", "False", ""))
    # Invite counts that unlock something, comma separated. What each unlock
    # *gives* is not decided yet; the page counts down to the next one.
    waitlist_unlocks: str = field(
        default_factory=lambda: os.environ.get("WAITLIST_UNLOCKS", "1,3,5"))
    # How many new invites one code may credit in an hour (0 = no cap).
    # Nothing about a signup is verified, so without this a script with one
    # code and made-up addresses could buy the front of the line. Past the
    # cap people still join; they just do not move the inviter up.
    waitlist_referrals_per_hour: int = _env_int("WAITLIST_REFERRALS_PER_HOUR", 20)
    # Viral Loops: referral tracking, fraud checks and email, never the source
    # of truth. Both unset means nothing is sent and every call waits in the
    # outbox (viral_loops.py). The token is server-only.
    viral_loops_api_token: str = field(
        default_factory=lambda: os.environ.get("VIRAL_LOOPS_API_TOKEN", "").strip())
    viral_loops_campaign_id: str = field(
        default_factory=lambda: os.environ.get("VIRAL_LOOPS_CAMPAIGN_ID", "").strip())
    # **The agents** (docs/FAM_AGENTS.md, PROBLEMS.md §340-§347). `AGENTS`
    # is the one switch over all of them and is off: with it off no agent
    # runs and listeners hear exactly what they heard before the agents
    # existed. Each agent then has its own switch, also off.
    agents: bool = field(
        default_factory=lambda: os.environ.get("AGENTS", "0")
        not in ("0", "false", "False", ""))
    contextualizer: bool = field(
        default_factory=lambda: os.environ.get("CONTEXTUALIZER", "0")
        not in ("0", "false", "False", ""))
    # C3P0's title is the episode's title while he works (decided item 1,
    # §375); 0 keeps the writer's `<<TITLE:>>` with C3P0 otherwise on.
    contextualizer_titles: bool = field(
        default_factory=lambda: os.environ.get("CONTEXTUALIZER_TITLES", "1")
        not in ("0", "false", "False", ""))
    categorizer: bool = field(
        default_factory=lambda: os.environ.get("CATEGORIZER", "0")
        not in ("0", "false", "False", ""))
    retriever: bool = field(
        default_factory=lambda: os.environ.get("RETRIEVER", "0")
        not in ("0", "false", "False", ""))
    # Not `EDITOR`: most machines already set that for a text editor, and
    # `EDITOR=vim` would read as on (the owner, 2026-10-30).
    editor_agent: bool = field(
        default_factory=lambda: os.environ.get("EDITOR_AGENT", "0")
        not in ("0", "false", "False", ""))
    supervisor: bool = field(
        default_factory=lambda: os.environ.get("SUPERVISOR", "0")
        not in ("0", "false", "False", ""))
    housekeeper: bool = field(
        default_factory=lambda: os.environ.get("HOUSEKEEPER", "0")
        not in ("0", "false", "False", ""))
    it_agent: bool = field(
        default_factory=lambda: os.environ.get("IT_AGENT", "0")
        not in ("0", "false", "False", ""))
    # Egan, the outreach agent (§580, `/admin/groups`). His rule book was
    # signed in §583 (manifest version 9); off until this and AGENTS are set,
    # and while off the page composes in code.
    outreach_agent: bool = field(
        default_factory=lambda: os.environ.get("OUTREACH_AGENT", "0")
        not in ("0", "false", "False", ""))
    # Hermione, the pronunciation agent (§707, /admin's "How names are
    # said"): flags respellings worth a listen and changes none. Signed in
    # §708; off until this and AGENTS are set, and code and the recogniser
    # flag without it.
    pronunciation_agent: bool = field(
        default_factory=lambda: os.environ.get("PRONUNCIATION_AGENT", "0")
        not in ("0", "false", "False", ""))
    # The Judge (§1006, `/admin/ads`): scores the clips an ad could open on.
    # Its rule book waits for the owner's signature; until then its calls are
    # refused whatever this says, and clips are ranked by their numbers.
    ad_judge_agent: bool = field(
        default_factory=lambda: os.environ.get("AD_JUDGE_AGENT", "0")
        not in ("0", "false", "False", ""))
    # **Each agent's model, its own setting** (§346, the owner's decisions of
    # 2026-10-30): `vendor:model-id`, an exact model and never a moving
    # alias, and never `MODEL` - an empty value means the agent makes no
    # model call (code only). `agents/models.py` refuses anything else. The
    # editor's ahead-of-the-tap model is Haiku 5.5 at high effort, the owner's
    # choice on the comparison (§437, §440); the grounding checker is not a
    # model setting.
    overlord_planner_model: str = field(
        default_factory=lambda: os.environ.get("OVERLORD_PLANNER_MODEL", "").strip())
    contextualizer_model: str = field(
        default_factory=lambda: os.environ.get(
            "CONTEXTUALIZER_MODEL", "anthropic:claude-haiku-5-5").strip())
    categorizer_model: str = field(
        default_factory=lambda: os.environ.get(
            "CATEGORIZER_MODEL", "anthropic:claude-haiku-5-5").strip())
    # Nando's answer key (§381): the stronger model that grades his filings
    # in the background, nightly. Opus until §503, when the owner moved it to
    # Sonnet for cost - still stronger than Nando's Haiku, as nando.md rule
    # 12 asks.
    categorizer_judge_model: str = field(
        default_factory=lambda: os.environ.get(
            "CATEGORIZER_JUDGE_MODEL", "anthropic:claude-sonnet-5-5").strip())
    # The second answer key of the owner's one-time comparison (§503): Opus
    # re-grades at most `NANDO_CALIBRATION_EPISODES` episodes once, so the
    # owner can see how often Sonnet agrees with it. Never nightly.
    categorizer_calibration_model: str = field(
        default_factory=lambda: os.environ.get(
            "CATEGORIZER_CALIBRATION_MODEL", "anthropic:claude-opus-5-5").strip())
    retriever_model: str = field(
        default_factory=lambda: os.environ.get("RETRIEVER_MODEL", "").strip())
    editor_model: str = field(
        default_factory=lambda: os.environ.get(
            "EDITOR_MODEL", "anthropic:claude-haiku-5-5").strip())
    editor_search_model: str = field(
        default_factory=lambda: os.environ.get(
            "EDITOR_SEARCH_MODEL", "anthropic:claude-haiku-5-5").strip())
    supervisor_model: str = field(
        default_factory=lambda: os.environ.get(
            "SUPERVISOR_MODEL", "anthropic:claude-haiku-5-5").strip())
    # Mclovin's nightly reviewer (§440, step 4): the stronger model that
    # reviews his verdicts on real episodes, sentence by sentence, in the
    # background - Opus, as Nando's answer key (§381).
    supervisor_judge_model: str = field(
        default_factory=lambda: os.environ.get(
            "SUPERVISOR_JUDGE_MODEL", "anthropic:claude-opus-5-5").strip())
    supervisor_screen_model: str = field(
        default_factory=lambda: os.environ.get(
            "SUPERVISOR_SCREEN_MODEL", "anthropic:claude-haiku-5-5").strip())
    housekeeper_model: str = field(
        default_factory=lambda: os.environ.get(
            "HOUSEKEEPER_MODEL", "anthropic:claude-haiku-5-5").strip())
    housekeeper_review_model: str = field(
        default_factory=lambda: os.environ.get(
            "HOUSEKEEPER_REVIEW_MODEL", "anthropic:claude-sonnet-5-5").strip())
    it_model: str = field(
        default_factory=lambda: os.environ.get(
            "IT_MODEL", "anthropic:claude-haiku-5-5").strip())
    it_summary_model: str = field(
        default_factory=lambda: os.environ.get(
            "IT_SUMMARY_MODEL", "anthropic:claude-sonnet-5-5").strip())
    outreach_model: str = field(
        default_factory=lambda: os.environ.get(
            "OUTREACH_MODEL", "anthropic:claude-haiku-5-5").strip())
    pronunciation_model: str = field(
        default_factory=lambda: os.environ.get(
            "PRONUNCIATION_MODEL", "anthropic:claude-haiku-5-5").strip())
    ad_judge_model: str = field(
        default_factory=lambda: os.environ.get(
            "AD_JUDGE_MODEL", "anthropic:claude-haiku-5-5").strip())
    # **The rule-book lock** (§348, `agents/rulebooks.py`). Where the rule
    # books are read from (empty: `docs/agent_rules/`), the owner's public
    # key (always the committed `docs/agent_rules/owner.pub`, whatever
    # `AGENT_RULES_DIR` names; when set it must be that same key and never
    # replaces it), and Shakespeare's journalism playbook, which
    # the signed manifest covers too (empty: `docs/journalism_playbook.md`).
    # There is no setting that skips the check.
    agent_rules_dir: str = field(
        default_factory=lambda: os.environ.get("AGENT_RULES_DIR", "").strip())
    agent_rules_public_key: str = field(
        default_factory=lambda: os.environ.get("AGENT_RULES_PUBLIC_KEY", "").strip())
    editor_playbook: str = field(
        default_factory=lambda: os.environ.get("EDITOR_PLAYBOOK", "").strip())
    # **Each agent's ceilings** (§349, `agents/roster.py`): the time limit
    # and the call size of one model call, read by the roster. Placeholders
    # until each agent's own phase measures them - nothing calls a model
    # yet. C3P0 and Nando's main work rides inside the brief's call, so the
    # brief's `EI_*` ceilings are theirs; these are for Nando's tie call,
    # Shakespeare's outline (on search, and ahead of the tap), Mclovin's
    # check of one unsure sentence, and the background agents' calls.
    categorizer_timeout_seconds: float = _env_float("CATEGORIZER_TIMEOUT_SECONDS", 8.0)
    categorizer_max_tokens: int = _env_int("CATEGORIZER_MAX_TOKENS", 300)
    # The answer key's one call (§381): it reads the whole tree and the
    # script, in the background, so it may take its time.
    categorizer_judge_timeout_seconds: float = _env_float(
        "CATEGORIZER_JUDGE_TIMEOUT_SECONDS", 60.0)
    categorizer_judge_max_tokens: int = _env_int("CATEGORIZER_JUDGE_MAX_TOKENS", 400)
    # How many written episodes one nightly run grades at most (§381).
    # 10 since §503 (the owner, for cost; 50 before).
    nando_judge_per_run: int = _env_int("NANDO_JUDGE_PER_RUN", 10)
    # Grade only episodes where Nando, the writer and the composer do not all
    # agree (§503): three filers agreeing is taken as right without a call.
    nando_judge_disagreements_only: bool = field(
        default_factory=lambda: os.environ.get("NANDO_JUDGE_DISAGREEMENTS_ONLY", "1")
        not in ("0", "false", "False", ""))
    # How many episodes the one-time comparison reads (§503).
    nando_calibration_episodes: int = _env_int("NANDO_CALIBRATION_EPISODES", 100)
    # The answer key through the Message Batches API (§501): every token at
    # half price, answered within the day; nobody waits at 03:00. Sent by
    # the nightly run, collected every `NANDO_JUDGE_COLLECT_SECONDS`. 0 asks
    # each grade live, one at a time, as before.
    nando_judge_batch: bool = field(
        default_factory=lambda: os.environ.get("NANDO_JUDGE_BATCH", "1")
        not in ("0", "false", "False", ""))
    nando_judge_collect_seconds: float = _env_float("NANDO_JUDGE_COLLECT_SECONDS", 300.0)
    editor_timeout_seconds: float = _env_float("EDITOR_TIMEOUT_SECONDS", 8.0)
    editor_ahead_timeout_seconds: float = _env_float("EDITOR_AHEAD_TIMEOUT_SECONDS", 60.0)
    # Measured (§437): at high effort Haiku 5.5 spent 4,000 tokens thinking
    # and was cut off before answering; the answer itself is a few hundred.
    editor_max_tokens: int = _env_int("EDITOR_MAX_TOKENS", 16000)
    # Shakespeare's effort ahead of the tap (§437): high, as the comparison
    # runs both Haiku and Sonnet (decided item 37). On searchFAM: low.
    editor_effort: str = field(
        default_factory=lambda: os.environ.get("EDITOR_EFFORT", "high").strip())
    # Decided item 37's two weeks (§454): with it on, half the episodes
    # written ahead of the tap - by a hash of the question and length - are
    # written without Shakespeare, and each records its arm, so listening
    # (left in 20 s, heard 85%) can be compared. Off: he plans every one.
    editor_trial: bool = field(
        default_factory=lambda: os.environ.get("EDITOR_TRIAL", "0")
        not in ("0", "false", "False", ""))
    # Shakespeare on searchFAM, in tandem with the writer (§456): he plans
    # (`EDITOR_SEARCH_MODEL`, low effort) while the writer opens from the
    # packets as today; once `EDITOR_TANDEM_OPENING_WORDS` are spoken the
    # writer waits for his plan until `EDITOR_TANDEM_WAIT_SECONDS` from its
    # start, and a second writer call writes the rest from it. Late or no
    # plan: the first call carries on as today. Never in front of the first
    # word. Off: search is written as it always was.
    editor_tandem: bool = field(
        default_factory=lambda: os.environ.get("EDITOR_TANDEM", "0")
        not in ("0", "false", "False", ""))
    # Shakespeare's worked plans (§521): beside the house examples in his
    # `<teaching>`, a plan for several of them - the packet it was made
    # from, his answer, and the example it became (`examples/plans/`). Off:
    # he is shown the finished examples alone, as before.
    editor_worked_plans: bool = field(
        default_factory=lambda: os.environ.get("EDITOR_WORKED_PLANS", "1")
        not in ("0", "false", "False", ""))
    # The house examples matched to the story (§521): the writer's request
    # names the one or two examples of the episode's facet
    # (`examples/facets.json`), and Shakespeare is told which worked plans
    # are closest. In the request, never the cached system block. **Off by
    # default since §527**: on the 50 frozen questions it bought nothing
    # (+0.03 [-0.12, +0.18]) and cost repetition (-0.37 [-0.71, -0.04]).
    # Off: the request is byte for byte what it was.
    example_matching: bool = field(
        default_factory=lambda: os.environ.get("EXAMPLE_MATCHING", "0")
        not in ("0", "false", "False", ""))
    # Before-and-after pairs in the writer's instructions (§522): each the
    # same episode twice from the same sources, a flawed draft and the house
    # voice, made before launch (`tools/teaching_pairs.py`) and approved
    # into `examples/pairs/`. Fixed text in the cached system block. Off:
    # the instructions without them.
    teaching_pairs: bool = field(
        default_factory=lambda: os.environ.get("TEACHING_PAIRS", "1")
        not in ("0", "false", "False", ""))
    # What the voice can perform, said to the writer (§790): one more
    # bullet in its format rules (`script_generator.VOICE_SHAPE_NOTE`) - a
    # dash, a colon and a semicolon reach the voice as commas, so a turn
    # gets its own sentence; short sentences where the piece turns; a
    # question in the middle and a rare exclamation mark allowed. **Off
    # until measured** (`tools/editor_eval.py --arms none,none_voice_note`):
    # the last change to the writer's instructions that looked obviously
    # better was marked lower (§629). Off: the instructions byte for byte.
    voice_shape: bool = field(
        default_factory=lambda: os.environ.get("VOICE_SHAPE", "0")
        not in ("0", "false", "False", ""))
    # Written for the ear (§980, voice quality plan, Packet 6): the rhythm
    # the voice needs, said to every writer (`ear_rules.note`), shown by
    # examples written that way (`examples/ear/`, in place of the house
    # examples), counted by the one contract and asked for by the revision
    # an episode written ahead already gets. The voice takes its rhythm from
    # the words; these scripts averaged about 17 words a sentence, all long.
    # Wins over `VOICE_SHAPE`, which says some of the same things. On
    # since the owner heard two pairs and preferred it (§981); its rules are
    # not kept by every script (`tools/length_eval.py --arms ear`). 0: the
    # prompts, limits and checks as they were, byte for byte.
    write_for_ear: bool = field(
        default_factory=lambda: os.environ.get("WRITE_FOR_EAR", "1")
        not in ("0", "false", "False", ""))
    # How an episode opens and lands (§1011, `frame_rules.py`): the lede a
    # promise in 30 words, the close two sentences that pay it off, shown by
    # `examples/frame/` and counted by the one contract. Laid over
    # `WRITE_FOR_EAR`, and nothing without it. **Off until the owner has
    # compared the two** (`tools/length_eval.py --arms frame`). 0: the
    # prompts, limits and checks byte for byte.
    story_frame: bool = field(
        default_factory=lambda: os.environ.get("STORY_FRAME", "0")
        not in ("0", "false", "False", ""))
    # The body in beats (§1041, `beat_rules.py`): one angle, two or three
    # beats, each sentence following from the one before, and the rhythm of
    # §980 loosened in the body alone (the owner, 2026-12-31). Laid over
    # `WRITE_FOR_EAR`, and nothing without it. **Off until the owner has
    # compared the two** (`tools/length_eval.py --arms beats`). 0: the
    # prompts, limits and checks byte for byte.
    body_beats: bool = field(
        default_factory=lambda: os.environ.get("BODY_BEATS", "0")
        not in ("0", "false", "False", ""))
    # The one rewrite of an episode written ahead sends back only the
    # sentences it changes (§1012, `script_edits.py`), instead of the whole
    # script. **On since 2026-12-31**, the owner's word on two measured runs
    # (`tools/length_eval.py --arms rewrites`). 0: the whole script again.
    rewrite_edits: bool = field(
        default_factory=lambda: os.environ.get("REWRITE_EDITS", "1")
        not in ("0", "false", "False", ""))
    # How many sentences the voice gets at a time (§975, Packet 2). Pitch and
    # pace carry from one sentence to the next only inside one call, so every
    # boundary between calls is a seam. `sentence` is how it has always been:
    # chunks of about 28 words, but any wait before the first word is taken
    # for the listener running out, and most sentences go alone. `joined` is
    # the same chunks with that clock put right. `thought` is a section at a
    # time, 200-350 characters, sized to the audio in hand. `thought` since
    # the owner compared them by ear (§1002, 2026-12-24); unset or unknown is
    # `thought`, and `sentence` is the way back.
    voice_chunking: str = field(
        default_factory=lambda: (lambda v: v if v in ("sentence", "joined") else "thought")(
            os.environ.get("VOICE_CHUNKING", "").strip().lower()))
    # Only speakable text reaches the voice (§974, Packet 1 of the voice
    # quality plan): a section label the writer typed ("The angle.") is
    # never said, and a team's record is read as one ("five and nine", not
    # "five to nine"). A label read aloud is dead air on both sides of a word
    # that means nothing to a listener; the owner confirmed "The angle." is
    # one (2026-12-21). On since 2026-12-24 at the owner's word (§995); 0 is the
    # way back.
    speakable_text: bool = field(
        default_factory=lambda: os.environ.get("VOICE_SPEAKABLE_TEXT", "1")
        not in ("0", "false", "False", ""))
    # How much feeling an episode is read with (§792, `voice_register`):
    # sport and entertainment at a livelier setting, anything grave and
    # everything else at today's, chosen by a table in code. The value names
    # the listening trial's step used for "lively" - warmer, lively or most
    # (`expression_trial.STEPS`). **Empty until one has been heard** on
    # /admin's "How much feeling" card: the voice is called exactly as before.
    voice_register: str = field(
        default_factory=lambda: os.environ.get("VOICE_REGISTER", ""))
    # --- Content-driven length (rule:content-driven-length) --------------
    # Browse episodes (myFAM, DailyFAM, Trending, Start here, push) are
    # planned first and budgeted from the plan (`episode_length.py`,
    # `episode_length_config.json`); search and Go Deeper never are.
    # `legacy` is the instant rollback for every type at once; empty reads
    # the per-type switch in the config file.
    length_mode: str = field(
        default_factory=lambda: os.environ.get("LENGTH_MODE", "").strip().lower())
    # Structured scripts (PROBLEMS.md §882): a myFAM or DailyFAM episode's
    # writer answers in JSON - angle, lede, nut graf, body points, body,
    # close - read as it streams, and code holds the sentence limits and the
    # word cap. `0` puts them back to plain text at once (search and Go
    # Deeper are plain text either way).
    structured_scripts: bool = field(
        default_factory=lambda: os.environ.get("STRUCTURED_SCRIPTS", "1")
        not in ("0", "false", "False"))
    # Structured scripts in tagged sections, not JSON (PROBLEMS.md §930,
    # decision D12): `tags` asks a myFAM or DailyFAM writer for <lede>,
    # <nut>, <body> of <p>s and <close>, nothing escaped; `json` is the
    # prompt and reader as they were. `json` until the examples are
    # rewritten in tags (P4.2), so the format and examples change together.
    structured_format: str = field(
        default_factory=lambda: os.environ.get("STRUCTURED_FORMAT", "json").strip().lower()
        or "json")
    # The close is kept, in code (PROBLEMS.md §929, rule:close-is-kept): a
    # prose script (search, Go Deeper) that runs past its words has its body
    # cut from the bottom and its last sentence or two still said, instead of
    # stopping wherever the clock runs out. `0` restores the old reader.
    close_reserve: bool = field(
        default_factory=lambda: os.environ.get("CLOSE_RESERVE", "1")
        not in ("0", "false", "False"))
    # The pause between sections (PROBLEMS.md §931, P5.1, rule:section-gap):
    # seconds of silence before a sentence that opens a paragraph, the nut
    # graf or the close, in place of the 0.12 s between sentences. The owner
    # tunes it by ear (/admin's voice speeds card plays it); `0.12` is the
    # delivery as it was.
    section_gap: float = field(
        default_factory=lambda: _env_float("SECTION_GAP", 0.35))
    # The joins between takes (§976, Packet 3, `seams.py`). Off, a join is the
    # silence two clips happen to carry plus the gap. On, each clip is
    # trimmed to its speech, levelled and faded, and the two numbers below are
    # what is heard, to 0.05 s: `SEAM_GAP` between takes in a section,
    # `SEAM_SECTION_GAP` before a new one (`SECTION_GAP` is then not read).
    # On since the owner heard shorter pauses at 1x (§993, 2026-12-24); 0 is
    # the old joins.
    voice_seams: bool = field(
        default_factory=lambda: os.environ.get("VOICE_SEAMS", "1")
        in ("1", "true", "True"))
    seam_gap: float = field(default_factory=lambda: _env_float("SEAM_GAP", 0.30))
    seam_section_gap: float = field(
        default_factory=lambda: _env_float("SEAM_SECTION_GAP", 0.50))
    # Mistral reading an admin's own plays (§1009, `mistral_voice.py`): off,
    # and with it on still nobody but an admin who chose it on /admin/voices.
    # The ceiling is dollars a UTC day; an episode costs about 2 cents.
    mistral_voice: bool = field(
        default_factory=lambda: os.environ.get("MISTRAL_VOICE", "0")
        in ("1", "true", "True"))
    mistral_daily_dollars: float = field(
        default_factory=lambda: _env_float("MISTRAL_DAILY_DOLLARS", 1.0))
    # Mistral as the voice everybody hears (§1010): off. On, FAM's own voice
    # (VOICE_BACKEND) only finishes an episode Mistral fails in. MISTRAL_VOICES
    # empty is `mistral_voice.LISTENERS_HEAR`, and the first is the house voice;
    # both ceilings are dollars a UTC day, FAM's and
    # fam-worker's together (§1014), and voicing ahead counts towards the first.
    mistral_listeners: bool = field(
        default_factory=lambda: os.environ.get("MISTRAL_LISTENERS", "0")
        in ("1", "true", "True"))
    mistral_voices: str = field(
        default_factory=lambda: os.environ.get("MISTRAL_VOICES", ""))
    mistral_listener_dollars: float = field(
        default_factory=lambda: _env_float("MISTRAL_LISTENER_DOLLARS", 25.0))
    # Episodes voiced before anyone asks: about 3 cents each, heard or not.
    mistral_ahead_dollars: float = field(
        default_factory=lambda: _env_float("MISTRAL_AHEAD_DOLLARS", 2.0))
    # Pieces in flight at once. Its first tier serves 24,000 characters a minute.
    mistral_concurrency: int = field(
        default_factory=lambda: _env_int("MISTRAL_CONCURRENCY", 8))
    # Whether private searches and attached files go to Mistral too (the owner,
    # §1014: yes). 0 keeps them with FAM's own voice, and refuses to read them
    # once there is none.
    mistral_private: bool = field(
        default_factory=lambda: os.environ.get("MISTRAL_PRIVATE", "1")
        in ("1", "true", "True"))
    # What listeners are told (`consent.py`, /privacy): on before MISTRAL_LISTENERS,
    # because the privacy policy promises word in the app before a change.
    mistral_notice: bool = field(
        default_factory=lambda: os.environ.get("MISTRAL_NOTICE", "0")
        in ("1", "true", "True"))
    # The last touch on the sound (§983, Packet 8, `finishing.py`): rumble cut
    # below `FINISH_HIGHPASS_HZ`, `FINISH_WARMTH_DB` more below about
    # `FINISH_WARMTH_HZ` (0, none: the owner heard both and chose it), loud syllables eased by
    # `FINISH_COMPRESS_RATIO` from `FINISH_COMPRESS_FROM_DB` against the target,
    # and the episode brought to `FINISH_LUFS` with peaks under
    # `FINISH_PEAK_DB`: -2, since Opus adds 1 to 2 dB back when it packs an
    # episode, and what is heard must not reach 0. -16 LUFS is what
    # Apple asks of a podcast; four takes measured about -17.8 without it. On since
    # the owner heard it (2026-12-24); 0 plays the voice as it comes.
    voice_finish: bool = field(
        default_factory=lambda: os.environ.get("VOICE_FINISH", "1")
        in ("1", "true", "True"))
    finish_highpass_hz: float = field(
        default_factory=lambda: _env_float("FINISH_HIGHPASS_HZ", 70.0))
    finish_warmth_db: float = field(
        default_factory=lambda: _env_float("FINISH_WARMTH_DB", 0.0))
    finish_warmth_hz: float = field(
        default_factory=lambda: _env_float("FINISH_WARMTH_HZ", 150.0))
    finish_compress_ratio: float = field(
        default_factory=lambda: _env_float("FINISH_COMPRESS_RATIO", 2.0))
    finish_compress_from_db: float = field(
        default_factory=lambda: _env_float("FINISH_COMPRESS_FROM_DB", -2.0))
    finish_lufs: float = field(default_factory=lambda: _env_float("FINISH_LUFS", -16.0))
    finish_peak_db: float = field(default_factory=lambda: _env_float("FINISH_PEAK_DB", -2.0))
    # Does each take sound like the rest of its episode (§978, Packet 4,
    # `take_gate.py`)? `off`; `ahead`: judged only while nobody is listening
    # (voiced ahead, or finished in the background); `all`: on a tap too,
    # where a take is made again only while the audio in hand outlasts it. A
    # failing take is read again `VOICE_GATE_RETAKES` times at most.
    # The owner chose `ahead` (2026-12-22: "Ahead only"). **Off until the owner
    # has heard it**; then `ahead`, not `all`.
    voice_gate: str = field(
        default_factory=lambda: (lambda v: v if v in ("ahead", "all") else "off")(
            os.environ.get("VOICE_GATE", "").strip().lower()))
    voice_gate_retakes: int = field(
        default_factory=lambda: max(0, _env_int("VOICE_GATE_RETAKES", 2)))
    # What a take is seeded from (§978). `words`: the voice and the text, so a
    # sentence is always the same reading (§176). `episode`: one seed for every
    # take of an episode. Anything else is `words`.
    voice_seed: str = field(
        default_factory=lambda: "episode" if os.environ.get(
            "VOICE_SEED", "").strip().lower() == "episode" else "words")
    # An episode that came out short or lost its close is continued at the
    # tap, once, from what was said and the same material (PROBLEMS.md
    # §903): the writer's own request with the heard script after it, read
    # by the same guards. `0` lets it end where it ended.
    continue_short: bool = field(
        default_factory=lambda: os.environ.get("CONTINUE_SHORT", "1")
        not in ("0", "false", "False"))
    # The planner's effort ahead of the tap (editions, write-ahead) and on a
    # tap that found nothing written, where it runs beside the writer.
    length_planner_effort: str = field(
        default_factory=lambda: os.environ.get("LENGTH_PLANNER_EFFORT", "medium"))
    length_planner_tap_effort: str = field(
        default_factory=lambda: os.environ.get("LENGTH_PLANNER_TAP_EFFORT", "low"))
    # On a tap, the writer opens on the lead while the planner works; after
    # this many words it waits for the plan until this many seconds from its
    # start, then writes the rest from it. Late: it finishes on its own.
    length_tap_opening_words: int = _env_int("LENGTH_TAP_OPENING_WORDS", 30)
    length_tap_wait_seconds: float = _env_float("LENGTH_TAP_WAIT_SECONDS", 7.0)
    editor_tandem_opening_words: int = _env_int("EDITOR_TANDEM_OPENING_WORDS", 30)
    editor_tandem_wait_seconds: float = _env_float("EDITOR_TANDEM_WAIT_SECONDS", 7.0)
    # 2 s and 500 tokens, the owner's (§453): at 1 s and 300 most of his
    # second looks timed out or ran out of room (§452). Also the deadline
    # for one sentence's code checks, which take well under a millisecond.
    supervisor_timeout_seconds: float = _env_float("SUPERVISOR_TIMEOUT_SECONDS", 2.0)
    # The small model on pages the source screen cannot settle (§442): ahead
    # of the tap only, one call an episode, so it may take its time.
    supervisor_screen_timeout_seconds: float = _env_float(
        "SUPERVISOR_SCREEN_TIMEOUT_SECONDS", 20.0)
    supervisor_screen_max_tokens: int = _env_int("SUPERVISOR_SCREEN_MAX_TOKENS", 2000)
    supervisor_max_tokens: int = _env_int("SUPERVISOR_MAX_TOKENS", 500)
    # **Mclovin reads the finished script** (§990, `agents/supervisor_facts.py`):
    # one call against the packets, ahead of the tap only, then the writer's
    # rewrite. Off; and on does nothing under a `mclovin.md` that does not
    # let a model read a whole script (v4, signed 2026-12-23, does: §991).
    supervisor_fact_check: bool = field(
        default_factory=lambda: os.environ.get("SUPERVISOR_FACT_CHECK", "0")
        not in ("0", "false", "False", ""))
    supervisor_facts_timeout_seconds: float = _env_float(
        "SUPERVISOR_FACTS_TIMEOUT_SECONDS", 60.0)
    supervisor_facts_max_tokens: int = _env_int("SUPERVISOR_FACTS_MAX_TOKENS", 4000)
    # **Mclovin's sentence checks** (§435): which ones send a failing
    # sentence back to the writer; the rest only count. A check joins this
    # list once the planted-mistake eval passes it (§440,
    # `tools/mclovin_eval.py`); figures have not yet. The one-sentence quote
    # limit enforces since the owner signed mclovin.md v2 (§441).
    supervisor_enforce: str = field(
        default_factory=lambda: os.environ.get(
            "SUPERVISOR_ENFORCE",
            "quote,quote_length,website,advice,superlative,dates,mixed").strip())
    # The writer's one rewrite of a failing sentence: its time limit (the
    # sentences behind it wait in order) and how many an episode may ask.
    # Late, or past the count, the sentence is left out.
    supervisor_repair_timeout_seconds: float = _env_float(
        "SUPERVISOR_REPAIR_TIMEOUT_SECONDS", 2.0)
    supervisor_max_repairs: int = _env_int("SUPERVISOR_MAX_REPAIRS", 4)
    # The rewrite's token ceiling (§921): high enough that it is never spent
    # before the sentence ends - at 300 a reply could stop mid-word and be
    # spoken. A reply that ends on its ceiling is left out all the same.
    supervisor_repair_max_tokens: int = _env_int("SUPERVISOR_REPAIR_MAX_TOKENS", 1000)
    # His nightly review's one call per sentence, and how many sentences a
    # night (§440): half his flags, half a sample of what he passed.
    supervisor_judge_timeout_seconds: float = _env_float(
        "SUPERVISOR_JUDGE_TIMEOUT_SECONDS", 60.0)
    supervisor_judge_max_tokens: int = _env_int("SUPERVISOR_JUDGE_MAX_TOKENS", 4000)
    supervisor_review_per_run: int = _env_int("SUPERVISOR_REVIEW_PER_RUN", 40)
    # **The grounding checker** (§440, step 5; §438): which one, empty for
    # none - none is installed until the owner decides on §438's analysis -
    # and the scores that pass, fail and leave unsure (the unsure band
    # takes the small model's second look while `support` is enforced).
    supervisor_grounding: str = field(
        default_factory=lambda: os.environ.get("SUPERVISOR_GROUNDING", "").strip())
    supervisor_grounding_high: float = _env_float("SUPERVISOR_GROUNDING_HIGH", 0.8)
    supervisor_grounding_low: float = _env_float("SUPERVISOR_GROUNDING_LOW", 0.2)
    housekeeper_timeout_seconds: float = _env_float("HOUSEKEEPER_TIMEOUT_SECONDS", 60.0)
    housekeeper_max_tokens: int = _env_int("HOUSEKEEPER_MAX_TOKENS", 6000)
    # **Consuela's consolidation** (§399): a dry run until the owner turns
    # it off - she chooses and the choice is reported, nothing is written.
    # Articles per call, and calls per run of her task.
    housekeeper_dry_run: bool = field(
        default_factory=lambda: os.environ.get("HOUSEKEEPER_DRY_RUN", "1")
        not in ("0", "false", "False"))
    housekeeper_batch_articles: int = _env_int("HOUSEKEEPER_BATCH_ARTICLES", 8)
    housekeeper_batches_per_run: int = _env_int("HOUSEKEEPER_BATCHES_PER_RUN", 5)
    # **Consuela's dedupe** (§401): a dry run - the merges she would make are
    # reported, nothing is marked - until the owner sets 0, and even then
    # only once her automated eval shows no wrong merge for the models set
    # (decided item 33). A repeat she marks is kept this many days before it
    # is deleted for good (consuela.md, always 11). Pairs asked of the model
    # per run, at most.
    housekeeper_dedupe_dry_run: bool = field(
        default_factory=lambda: os.environ.get("HOUSEKEEPER_DEDUPE_DRY_RUN", "1")
        not in ("0", "false", "False"))
    housekeeper_superseded_days: float = _env_float("HOUSEKEEPER_SUPERSEDED_DAYS", 30.0)
    housekeeper_dedupe_pairs: int = _env_int("HOUSEKEEPER_DEDUPE_PAIRS", 200)
    # **Her full comb** (§402, decided item 18): the whole archive combed for
    # duplicates every this-many days, a page a night until it is through.
    housekeeper_comb_days: float = _env_float("HOUSEKEEPER_COMB_DAYS", 7.0)
    # **Whose material Consuela may store** (§397, decided items 8 and 25;
    # consuela.md, never 8): the providers the owner has approved - GDELT
    # (with its citation), Tiingo, BALLDONTLIE (2026-10-28), Perplexity
    # (2026-11-02) and GNews (2026-11-03; Polymarket pending) - and FAM's own
    # records. Applied to everything the archive keeps, whether or not
    # Consuela runs (§429); `history_archive.REFUSED` (Parallel's terms;
    # Finnhub and API-Sports, no longer used) cannot be approved here.
    housekeeper_approved_providers: tuple = field(
        default_factory=lambda: tuple(
            p.strip().lower() for p in os.environ.get(
                "HOUSEKEEPER_APPROVED_PROVIDERS",
                "fam,gdelt,tiingo,balldontlie,perplexity,gnews").split(",") if p.strip()))
    it_timeout_seconds: float = _env_float("IT_TIMEOUT_SECONDS", 60.0)
    it_max_tokens: int = _env_int("IT_MAX_TOKENS", 1000)
    # Egan's one call per community (§580): nobody waits on it, a person
    # pressed a button; one retry when code sends his answer back.
    outreach_timeout_seconds: float = _env_float("OUTREACH_TIMEOUT_SECONDS", 45.0)
    outreach_max_tokens: int = _env_int("OUTREACH_MAX_TOKENS", 1200)
    # The Judge scores up to thirty clips in one call (§1006); one retry.
    ad_judge_timeout_seconds: float = _env_float("AD_JUDGE_TIMEOUT_SECONDS", 180.0)
    ad_judge_max_tokens: int = _env_int("AD_JUDGE_MAX_TOKENS", 7500)
    # Hermione reads twenty respellings a call (§707): nobody waits on it, an
    # admin pressed a button; one retry when code sends its answer back.
    pronunciation_timeout_seconds: float = _env_float("PRONUNCIATION_TIMEOUT_SECONDS", 60.0)
    pronunciation_max_tokens: int = _env_int("PRONUNCIATION_MAX_TOKENS", 3000)
    # **Keith's usage monitors** (§483, keith.md "always" 6): the owner's
    # monthly budget per service in dollars, "anthropic=200,r2=5".
    # Empty: the spend is shown with no share of anything. A warning at
    # IT_WARN_SHARE of a limit, urgent at IT_URGENT_SHARE or when the month's
    # pace will pass it. Read hourly, only while IT_AGENT is on.
    it_budgets: str = field(
        default_factory=lambda: os.environ.get("IT_BUDGETS", "").strip())
    # Which loops this process runs (§795): "all" (one process, as before),
    # "web" (serves listeners; the jobs in `worker_role.WORKER_LOOPS` run
    # elsewhere) or "worker" (runs those jobs; serves no listener).
    fam_role: str = field(
        default_factory=lambda: os.environ.get("FAM_ROLE", "all").strip().lower() or "all")
    # Keith's incidents (§488): how often a round reads FAM's records (never
    # faster than Netenyahu's own tick), and how many of one kind of error in
    # an hour open an incident.
    it_watch_seconds: float = _env_float("IT_WATCH_SECONDS", 300.0)
    # Keith's fixes the owner has switched on (§490), by name:
    # reverify_voice, rerun_job, hold_agent. Empty: observe only - each fix
    # that would apply is written to the fix report as "would".
    it_fixes: str = field(default_factory=lambda: os.environ.get("IT_FIXES", "").strip())
    # Where an urgent incident is emailed (decided items 10 and 23: the
    # owner's Admin@familiarize.net), set in the environment, never here.
    it_alert_email: str = field(
        default_factory=lambda: os.environ.get("IT_ALERT_EMAIL", "").strip())
    it_incident_errors: int = _env_int("IT_INCIDENT_ERRORS", 3)
    # What an episode costs against the owner's plan (§492): the agents per
    # episode against IT_COST_PLAN_AGENTS_CENTS (the Cost table's 0.45), all
    # of Claude per episode against IT_COST_PLAN_CLAUDE_CENTS (the owner's
    # 1.0), over IT_COST_DAYS; IT_COST_WELL_ABOVE times the plan is urgent
    # and emailed. Watched, never capped.
    it_cost_plan_agents_cents: float = _env_float("IT_COST_PLAN_AGENTS_CENTS", 0.45)
    it_cost_plan_claude_cents: float = _env_float("IT_COST_PLAN_CLAUDE_CENTS", 1.0)
    it_cost_days: float = _env_float("IT_COST_DAYS", 7.0)
    it_cost_well_above: float = _env_float("IT_COST_WELL_ABOVE", 1.5)
    # The other way (§810): the agents per episode under IT_COST_WELL_BELOW
    # times their plan, with AGENTS on, is urgent - agents that spend
    # nothing are agents that are not working. 0 turns it off.
    it_cost_well_below: float = _env_float("IT_COST_WELL_BELOW", 0.25)
    # A slow rise (§1039): Claude per episode over the last 7 whole days at
    # IT_COST_RISE times the 7 before, with the dollars up too, is a warning
    # that names what grew - before the plan's own alert. 0 turns it off.
    it_cost_rise: float = _env_float("IT_COST_RISE", 1.2)
    it_warn_share: float = _env_float("IT_WARN_SHARE", 0.80)
    it_urgent_share: float = _env_float("IT_URGENT_SHARE", 0.95)
    # Atlas's monitor (§484): which project and cluster the Admin API is asked
    # about. Not secrets; its read-only key pair, ATLAS_PUBLIC_KEY and
    # ATLAS_PRIVATE_KEY, comes through FAM_SECRETS.
    atlas_project_id: str = field(
        default_factory=lambda: os.environ.get("ATLAS_PROJECT_ID", "").strip())
    atlas_cluster: str = field(
        default_factory=lambda: os.environ.get("ATLAS_CLUSTER", "").strip())
    atlas_api_url: str = field(
        default_factory=lambda: os.environ.get(
            "ATLAS_API_URL", "https://cloud.mongodb.com").strip())
    # R2's monitor (§485): Cloudflare's GraphQL analytics, read with
    # CLOUDFLARE_ANALYTICS_TOKEN (FAM_SECRETS) for the account R2_ACCOUNT_ID.
    # Render's monitor (§486): the API, the `fam` service and its Postgres
    # instance by name, read with RENDER_API_KEY (FAM_SECRETS); the workspace's
    # included outbound bandwidth, copied from the owner's Billing page
    # (Pro: 25 GB, 2026-11-06).
    render_api_url: str = field(
        default_factory=lambda: os.environ.get(
            "RENDER_API_URL", "https://api.render.com/v1").strip())
    render_service_id: str = field(
        default_factory=lambda: os.environ.get("RENDER_SERVICE_ID", "").strip())
    render_postgres_name: str = field(
        default_factory=lambda: os.environ.get("RENDER_POSTGRES_NAME", "fam-db").strip())
    render_bandwidth_included_gb: float = _env_float("RENDER_BANDWIDTH_INCLUDED_GB", 25.0)
    cloudflare_graphql_url: str = field(
        default_factory=lambda: os.environ.get(
            "CLOUDFLARE_GRAPHQL_URL",
            "https://api.cloudflare.com/client/v4/graphql").strip())
    # **Netenyahu's background loop** (§350): how often it claims due agent
    # tasks, and at most how many per round. Started only when `AGENTS=1`.
    overlord_tick_seconds: float = _env_float("OVERLORD_TICK_SECONDS", 300.0)
    overlord_max_tasks_per_tick: int = _env_int("OVERLORD_MAX_TASKS_PER_TICK", 3)
    # How much *audio* must exist before the response starts. A quantity, not
    # a delay: at TARGET_WPM this is 3.75 words, so any ordinary opening
    # sentence satisfies it on the first chunk and it costs nothing. It exists
    # because models stream in bursts, and because it is the last point at
    # which a failed generation can still become an HTTP error rather than a
    # silent empty episode. See app.PREROLL_SECONDS.
    preroll_seconds: float = _env_float("PREROLL_SECONDS", 1.5)

    def __post_init__(self) -> None:
        """Refuse a configuration that names a pipeline that does not exist.

        Deliberately at construction, so it also catches
        `dataclasses.replace(settings, ...)`, which several call sites use,
        and not only the environment. The app failing to start is the
        correct outcome: a misconfigured deployment that serves the wrong
        generation path is worse than one that refuses to serve.
        """
        if self.preroll_seconds <= 0:
            # Zero is not "no preroll", it is a broken contract: on `fmt=wav`
            # the 44-byte header alone satisfies a zero gate, the
            # empty-episode guard then fires, and a perfectly good episode
            # comes back as a 502.
            raise ValueError(
                f"PREROLL_SECONDS={self.preroll_seconds} must be greater than "
                "zero. At zero a streamed WAV's header alone satisfies the "
                "gate and every episode is refused as empty."
            )
        if self.streaming_pipeline not in STREAMING_PIPELINES:
            raise ValueError(
                f"STREAMING_PIPELINE={self.streaming_pipeline!r} is not a "
                f"pipeline. Use one of: {', '.join(STREAMING_PIPELINES)}."
            )
        if self.voice_backend not in VOICE_BACKENDS:
            # Refused at construction, like the pipeline above and for the same
            # reason: a typo here ("runpod" where "remote" was meant) would
            # otherwise fall through to no production engine at all, and the
            # deployment would serve a placeholder tone that sounds like a
            # broken GPU rather than a misspelled variable.
            raise ValueError(
                f"VOICE_BACKEND={self.voice_backend!r} is not a voice backend. "
                f"Use one of: {', '.join(VOICE_BACKENDS)}.")
        if self.voice_backend == "remote":
            if self.remote_voice_transport not in VOICE_TRANSPORTS:
                raise ValueError(
                    f"REMOTE_VOICE_TRANSPORT={self.remote_voice_transport!r} is "
                    f"not a transport. Use one of: {', '.join(VOICE_TRANSPORTS)}.")
            if self.remote_voice_sample_rate <= 0:
                raise ValueError(
                    f"REMOTE_VOICE_SAMPLE_RATE={self.remote_voice_sample_rate} "
                    "must be positive: it is the rate the stream header claims "
                    "before the first byte of audio exists.")
            if self.remote_voice_concurrency < 1:
                raise ValueError(
                    f"REMOTE_VOICE_CONCURRENCY={self.remote_voice_concurrency} "
                    "must be at least 1; zero would deadlock every episode.")
            if self.remote_voice_active_workers < 0:
                raise ValueError(
                    f"REMOTE_VOICE_ACTIVE_WORKERS={self.remote_voice_active_workers} "
                    "must be 0 (a pay-per-second endpoint) or the number of "
                    "active workers set in the RunPod console.")
            if self.remote_voice_flex_workers < 0:
                raise ValueError(
                    f"REMOTE_VOICE_FLEX_WORKERS={self.remote_voice_flex_workers} "
                    "must be 0 (never start a flex worker) or the console's "
                    "Max workers less its Active workers.")
            if str(self.voice_discovery).strip().lower() not in VOICE_DISCOVERY:
                # Refused rather than treated as `off`: a typo that quietly
                # switched discovery off would look exactly like the old
                # behaviour, which is the failure the ladder exists to end.
                raise ValueError(
                    f"VOICE_DISCOVERY={self.voice_discovery!r} is not a "
                    f"setting. Use one of: {', '.join(VOICE_DISCOVERY)}.")
        if self.research_backend in RETIRED_RESEARCH_BACKENDS:
            # **Replaced, loudly, rather than refused** (§135). It was a
            # working value until the change that removed it, so a deployment
            # may still carry it in its dashboard - and refusing it here would
            # turn merging that change into a server that will not boot. It
            # runs as the default backend instead; the startup log and
            # `/api/health` (`research.backend_replaced`) both say so.
            object.__setattr__(self, "research_backend_replaced",
                               self.research_backend)
            object.__setattr__(self, "research_backend", DEFAULT_RESEARCH_BACKEND)
        if self.research_second_look in RETIRED_RESEARCH_BACKENDS:
            # The same reasoning for the second look (§279): a retired vendor
            # means "the configured backend", which is what `same` says.
            object.__setattr__(self, "research_second_look", "same")
        if self.research_second_look not in ("same",) + WEB_RESEARCH_BACKENDS:
            raise ValueError(
                f"RESEARCH_SECOND_LOOK={self.research_second_look!r} is not a "
                f"web search backend. Use one of: same, "
                f"{', '.join(WEB_RESEARCH_BACKENDS)}.")
        if self.balldontlie_tier not in ("free", "all-star", "goat", "all-access"):
            raise ValueError(
                f"BALLDONTLIE_TIER={self.balldontlie_tier!r} is not one of "
                "BALLDONTLIE's plans: free, all-star, goat, all-access. Refusing rather "
                "than guessing a plan upward and spending refused requests.")
        if self.tiingo_plan not in ("free", "power", "commercial", "redistribution"):
            raise ValueError(
                f"TIINGO_PLAN={self.tiingo_plan!r} is not one of Tiingo's "
                "plans: free, power, commercial, redistribution. Refusing "
                "rather than guessing its request limits.")
        if self.parallel_mode not in ("turbo", "fast", "basic", "advanced"):
            raise ValueError(
                f"PARALLEL_MODE={self.parallel_mode!r} is not one of Parallel's "
                "modes: turbo, fast, basic, advanced.")
        if self.perplexity_search_type not in ("fast", "web"):
            raise ValueError(
                f"PERPLEXITY_SEARCH_TYPE={self.perplexity_search_type!r} is not "
                "one of: fast, web.")
        if self.research_backend not in RESEARCH_BACKENDS:
            raise ValueError(
                f"RESEARCH_BACKEND={self.research_backend!r} is not a research "
                f"backend. Use one of: {', '.join(RESEARCH_BACKENDS)}."
            )
        if self.prefetch_level not in PREFETCH_LEVELS:
            raise ValueError(
                f"PREFETCH_LEVEL={self.prefetch_level!r} is not a warm level. "
                f"Use one of: {', '.join(PREFETCH_LEVELS)}. Refusing rather "
                "than picking one - an unrecognised level that quietly meant "
                "`script` would spend a full episode per guess."
            )
        for name in ("search_num_results", "search_packet_sources",
                     "search_highlights_per_source"):
            if getattr(self, name) < 1:
                raise ValueError(
                    f"{name.upper()}={getattr(self, name)} must be at least 1. "
                    "Zero would send Claude an empty evidence packet and call "
                    "it research.")
        if self.search_packet_sources > self.search_num_results:
            raise ValueError(
                f"SEARCH_PACKET_SOURCES={self.search_packet_sources} exceeds "
                f"SEARCH_NUM_RESULTS={self.search_num_results}: the packet "
                "cannot hold more sources than were fetched.")

    @property
    def bytes_per_second(self) -> int:
        return self.sample_rate * self.channels * self.sample_width


settings = Settings()


def describe_key(key: str = "") -> str:
    """A safe fingerprint of the key in force, for error messages.

    "invalid x-api-key" looks the same whichever wrong key produced it, and the
    first question is always whether the one being sent is the one you think.
    Never prints enough to be a secret: a prefix, a length and the last four.
    """
    # The key in force outranks the one `settings` captured at import: after a
    # rotation or a failover they are different strings, and the whole point of
    # a fingerprint is to say which one was actually sent.
    key = key or credentials.active("ANTHROPIC_API_KEY") or settings.anthropic_api_key
    if not key:
        return "no key configured"
    shape = "looks like an API key" if key.startswith("sk-ant-") else (
        "DOES NOT start with sk-ant- - is this an API key?")
    return f"{key[:8]}...{key[-4:]} ({len(key)} chars, {shape})"
