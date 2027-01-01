"""The real interface, on a real database.

`build_preview.py` ships `static/index.html` with every `fetch` answered from
fixtures baked in at build time. That proves layout, flow and interaction on a
phone, and it proves nothing about storage: tap the same tile twice and the
second tap is the same canned JSON as the first.

This builder takes the *same* interface and swaps only that one layer. The
fixture shim becomes a small API implemented against the Artifact `db`
capability, so the app runs against documents that persist across reloads and
are shared by everyone who opens the page. Nothing in `static/index.html` is
modified — the app cannot tell the difference, which is the point: what you are
clicking is the shipped frontend, not a mock of it.

What stays synthetic, because a browser cannot do it:

* **/api/audio** returns silence of the right length, exactly as the fixture
  preview does. There is no Piper and no Claude in a published page, so no
  script is written and no audio is spoken.
* **/api/voices** and **/api/health** are reference data, not state, and come
  from the same fixtures as before. So do **/api/sources** and
  **/api/transcript**, because both read a script a published page never
  writes. **/api/topics** is the fixture bank, ordered by this listener's real
  taste when the mix picker asks for `ranked=1`.

Everything else — the event log, impressions with their section and algo, the
listener table, sessions, accounts, mixes and echoes — is real.

The one honest divergence from the server: the session token lives in
`localStorage` rather than an HttpOnly cookie, because a published page has no
cookie of its own. The shim says so in the badge it renders.

    python preview/build_live_preview.py
"""
from __future__ import annotations

import json
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import build_preview as bp  # noqa: E402

STATIC = bp.STATIC
OUT = HERE / "fam-live.html"
OUT_ARTIFACT = HERE / "fam-live-artifact.html"

#: Reference data only. Everything stateful is served from the database.
STATIC_PATHS = ("/api/voices", "/api/health", "/api/attach",
                # The tier table. Reference data: it is the same for every
                # viewer, and nothing in the database changes it.
                "/api/plans",
                # What the follow screen offers (§696): the shared tree.
                "/api/follow/tree",
                # Provenance and the transcript. Both are read off a script
                # that a published page never writes - there is no Claude here
                # and no cache to write into - so they come from the fixtures,
                # like the silence that stands in for the audio. What is worth
                # looking at on a phone is the corner cluster, the overlap and
                # the caption highlight walking the script, and a page with
                # neither would preview none of it.
                "/api/sources", "/api/transcript")


LIVE_SHIM = r"""
<script>
/* ---- Live shim ----------------------------------------------------------
   Stands in for the Python server, the way build_preview's shim does, except
   that the stateful half is a real database rather than fixtures. Every route
   below mirrors the response shape app.py returns, so static/index.html runs
   unmodified and cannot tell which one it is talking to.

   Identity note: the real server keeps the session token in an HttpOnly
   cookie the page cannot read. A published page has no cookie of its own, so
   this keeps it in localStorage instead. That is the only place the demo
   diverges, and the badge says so. ------------------------------------- */
(function () {
  // No server behind this page, so no /waitlist: sign-up stays in the app.
  window.FAM_PREVIEW = true;
  var FIXTURES = __FIXTURES__;
  var SAMPLE_RATE = 22050;
  var ALGO = __ALGO__;
  var TAG_WORDS = __TAG_WORDS__;   // topics.TAG_WORDS, verbatim
  var TAG_LABELS = __TAG_LABELS__; // topics.TAG_LABELS, verbatim
  var TAG_PARENT = __TAG_PARENT__; // topics.TAG_PARENT, verbatim
  var LANGUAGES = __LANGUAGES__;   // preferences.LANGUAGES, verbatim
  var TAG_SHORT = __TAG_SHORT__;   // topics.TAG_SHORT, verbatim
  var PICKER_SIZE = __PICKER_SIZE__;          // topics.PICKER_SIZE
  var PICKER_ORDER = __PICKER_ORDER__;        // topics.PICKER_DEFAULT_ORDER
  var STARTUP = __STARTUP__;                  // topics.STARTUP_TOPICS
  var STARTUP_STEP = __STARTUP_STEP__;        // topics.STARTUP_PRIOR_STEP
  var STARTUP_BY_ID = {}; STARTUP.forEach(function (t) { STARTUP_BY_ID[t.id] = t; });
  var INTEREST_WEIGHT = __INTEREST_WEIGHT__;
  var VOLATILE = __VOLATILE__;     // cache.research_words(), verbatim
  var NEAR = __NEAR__;             // the shipped CACHE_VECTOR thresholds
  var realFetch = window.fetch.bind(window);
__MIX_ITEMS__

  // ------------------------------------------------------------ db plumbing
  var db = null, MEM = {}, COLS =
    ["sessions", "accounts", "people", "events", "scripts", "mixes", "echoes",
     "prefs", "feedback", "comments", "comment_likes", "notes", "vibe_likes"];
  var cache = {}; COLS.forEach(function (c) { cache[c] = []; });
  var UID = "", EMAIL = "", TOKEN = "";
  //: Conversations, for the life of the page only - see the note on
  //: `/api/messages` below for why they are not in the artifact db.
  var THREADS = {}, NEXT_MSG_ID = 1;
  //: Listening time this page measured (§727), as the server's
  //: `listen_time` does: the audio the position advanced, held to the clock
  //: at 2x. Kept for this visit only - the preview's database has no table
  //: for it - and so it starts at nothing on every load.
  var LISTEN = { seconds: 0, since: 0, query: "", pos: 0, at: 0 };
  //: Listening history (§142), in this page's memory.
  var PREVIEW_HISTORY = [];
  var PREVIEW_AUTHED = function () { return !!EMAIL; };
  //: Followers already announced to this listener (§142), as `social.announced`.
  var ANNOUNCED = {};
  var NOTIFY = { head: 0, pending: [], follows: [] };

  window.famPreviewNotify = function (item) {
    if (item && item.follow) { NOTIFY.follows.push(item.follow); return; }
    NOTIFY.pending.push(item);
  };
  var badge = null;

  function now() { return Date.now() / 1000; }
  function rid() { return Math.random().toString(36).slice(2, 11); }
  function rows(c) {
    if (db) return cache[c] || [];
    return Object.keys(MEM[c] || {}).map(function (id) {
      var o = { id: id }, d = MEM[c][id];
      for (var k in d) o[k] = d[k];
      return o;
    });
  }
  function put(c, id, data) {
    if (db) return db.doc(c + "/" + id).set(data);
    MEM[c] = MEM[c] || {}; MEM[c][id] = data; paint();
    return Promise.resolve();
  }
  function addDoc(c, data) { return put(c, rid(), data); }
  function getOne(c, id) {
    if (db) return db.doc(c + "/" + id).get().then(function (s) { return s.exists ? s.data() : null; });
    return Promise.resolve((MEM[c] || {})[id] || null);
  }
  function del(c, id) {
    if (db) return db.doc(c + "/" + id).delete();
    if (MEM[c]) delete MEM[c][id];
    paint(); return Promise.resolve();
  }

  // ---------------------------------------------------------- the topic bank
  // The app decides what to say about audio from /api/health. The fixture body
  // has no `mode`, so it fell through to "Audio server unreachable - start it
  // with ./run.sh" - true of a server, and useless advice inside a published
  // page. `demo` is the honest state here: there is no key, so no script is
  // written and nothing is spoken.
  FIXTURES["/api/health"] = {
    ok: true, mode: "demo", demo: true, engine: "prototype",
    credentials: { state: "absent" }, research_words: [],
    sample_rate: SAMPLE_RATE, min_minutes: 1, max_minutes: 10
  };

  var BANK = FIXTURES["/api/topics"].topics;
  var BY_ID = {}; BANK.forEach(function (t) { BY_ID[t.id] = t; });

  // cache.normalize_query, in JS: lowercase, strip punctuation, drop filler,
  // sort what is left — so two phrasings are one row and one payment.
  var FILLER = ("a an the of for on in to and is are was were please give me tell about " +
    "what whats who how why can you i want would like do does explain describe " +
    "summarize summarise recap briefing podcast episode some any there this that with").split(" ");
  function normalize(q) {
    var seen = {}, out = [];
    String(q).toLowerCase().replace(/[^\w\s]/g, " ").split(/\s+/).forEach(function (t) {
      if (t && FILLER.indexOf(t) === -1 && !seen[t]) { seen[t] = 1; out.push(t); }
    });
    return out.sort().join(" ");
  }
  function keyFor(q, m) { return normalize(q).replace(/\s+/g, "-").slice(0, 60) + "--" + m + "m"; }

  // ------------------------------------------------- near matching, in the browser
  // A port of embeddings.py and cache.comparable, so the panel can show the
  // near-match cache deciding rather than describe it. Same features, same
  // constants, same guards, same order.
  //
  // One honest difference: Python hashes features with blake2b and this uses a
  // 32-bit FNV-1a, because a browser has no blake2b and pulling one in for a
  // prototype is not worth it. Both are signed hashing over the same feature
  // set, so which pairs match agrees; the score can differ in the third
  // decimal. Nothing compares a vector across the two - the browser store is
  // its own - so the difference cannot produce a wrong answer, only a
  // slightly different number on screen.
  var DIMS = 256, ORDER = 3, NGRAM_WEIGHT = 0.15;
  var NUMERALS = {
    zero: "0", one: "1", two: "2", three: "3", four: "4", five: "5", six: "6",
    seven: "7", eight: "8", nine: "9", ten: "10", eleven: "11", twelve: "12",
    thirteen: "13", fourteen: "14", fifteen: "15", sixteen: "16",
    seventeen: "17", eighteen: "18", nineteen: "19", twenty: "20",
    first: "1", second: "2", third: "3", fourth: "4", fifth: "5", sixth: "6",
    seventh: "7", eighth: "8", ninth: "9", tenth: "10"
  };
  function tokensOf(text) {
    var out = [];
    String(text).toLowerCase().replace(/[^\w\s]/g, " ").split(/\s+/).forEach(function (t) {
      if (t) out.push(NUMERALS[t] || t);
    });
    return out;
  }
  function numbersOf(text) {
    var set = {};
    tokensOf(text).forEach(function (t) { if (/^\d+$/.test(t)) set[t] = 1; });
    return Object.keys(set).sort().join(",");
  }
  function slotSign(feature) {
    var h = 2166136261;
    for (var i = 0; i < feature.length; i++) {
      h ^= feature.charCodeAt(i);
      h = (h + (h << 1) + (h << 4) + (h << 7) + (h << 8) + (h << 24)) >>> 0;
    }
    return [h % DIMS, (h >>> 31) ? 1 : -1];
  }
  function embed(text) {
    var v = new Array(DIMS), i;
    for (i = 0; i < DIMS; i++) v[i] = 0;
    tokensOf(text).forEach(function (word) {
      var ss = slotSign("w:" + word);
      v[ss[0]] += ss[1];
      var padded = "^" + word + "$";
      for (var j = 0; j < Math.max(1, padded.length - ORDER + 1); j++) {
        var g = slotSign("g:" + padded.substr(j, ORDER));
        v[g[0]] += g[1] * NGRAM_WEIGHT;
      }
    });
    var n = 0;
    for (i = 0; i < DIMS; i++) n += v[i] * v[i];
    n = Math.sqrt(n);
    if (n) for (i = 0; i < DIMS; i++) v[i] /= n;
    return v;
  }
  function cosine(a, b) {
    if (!a || !b || a.length !== b.length) return 0;
    var s = 0;
    for (var i = 0; i < a.length; i++) s += a[i] * b[i];
    return s;
  }

  // cache.research_reason: the word list plus the three shapes that make a
  // question a current one without using any of its words.
  function needsFresh(q) {
    var text = String(q).toLowerCase();
    var toks = text.replace(/[^\w\s]/g, " ").split(/\s+/);
    for (var i = 0; i < toks.length; i++) {
      if (toks[i] && VOLATILE.indexOf(toks[i]) > -1) return true;
    }
    var thisYear = new Date().getFullYear(), m, re = /\b(20\d\d)\b/g;
    while ((m = re.exec(text))) { if (Number(m[1]) >= thisYear - 1) return true; }
    if (/\bwho(?:'s|s)?\b.{0,20}\b(is|are|was|runs|leads|owns|heads|won|makes)\b/.test(text)) return true;
    return /\bhow (?:many|much)\b/.test(text);
  }

  // cache.comparable: "" if these may share an episode, else why not. The
  // reason is the point - the panel prints it, so a refusal is legible.
  function comparable(asked, stored) {
    if (numbersOf(asked) !== numbersOf(stored)) return "different numbers";
    if (needsFresh(asked) !== needsFresh(stored)) {
      return "one needs today's facts, the other does not";
    }
    var a = tokensOf(normalize(asked)), b = tokensOf(normalize(stored));
    if (!a.length || !b.length) return "nothing left after normalising";
    var both = {}, all = {}, n = 0;
    b.forEach(function (t) { both[t] = 1; });
    a.concat(b).forEach(function (t) { all[t] = 1; });
    a.forEach(function (t) { if (both[t]) n++; });
    var overlap = n / Object.keys(all).length;
    if (overlap < NEAR.overlap) {
      return "only " + overlap.toFixed(2) + " of the words in common";
    }
    return "";
  }

  // cache.best_match, over the rows already in the browser store.
  function bestMatch(query, minutes) {
    var want = embed(normalize(query)), best = null;
    rows("scripts").forEach(function (r) {
      if (!r.vector || r.minutes !== minutes || r.expires <= now()) return;
      var score = cosine(want, r.vector);
      if (score < NEAR.threshold || (best && score <= best.score)) return;
      if (comparable(query, r.query)) return;
      best = { id: r.id, query: r.query, score: score };
    });
    return best;
  }

  // topics.tags_for_text: the same keyword pass the server uses, so an episode
  // someone typed is categorised the same way a bank tile is.
  function tagsForText(text) {
    var low = " " + String(text).toLowerCase().replace(/[^\w\s]/g, " ") + " ";
    var seen = {};
    Object.keys(TAG_WORDS).forEach(function (tag) {
      for (var i = 0; i < TAG_WORDS[tag].length; i++) {
        if (low.indexOf(" " + TAG_WORDS[tag][i]) !== -1) {
          seen[tag] = 1;
          // A matched subtag brings its facet, exactly as the server does.
          if (TAG_PARENT[tag]) seen[TAG_PARENT[tag]] = 1;
          return;
        }
      }
    });
    return Object.keys(seen).sort();
  }

  // topics.facets_only: anything a listener reads speaks in the eight words
  // they were offered, never in a subtag nobody chose.
  function facetsOnly(tags) {
    var out = [];
    (tags || []).forEach(function (tag) {
      var f = TAG_PARENT[tag] || tag;
      if (TAG_LABELS[f] && out.indexOf(f) === -1) out.push(f);
    });
    return out;
  }

  // The real pipeline gets the follow-up from the model's trailing <<NEXT:>>
  // line and stores it beside the script. There is no model here, so this is a
  // deterministic stand-in keyed on the episode's own category - enough for
  // Go Deeper to be driven by what was actually listened to, which is the
  // behaviour being shown, rather than by a fixture.
  var FOLLOW = {
    sports: "what that changes for next season",
    business: "who actually profits from it",
    money: "what it does to prices",
    tech: "how it is actually built",
    science: "what the evidence still cannot settle",
    culture: "why it caught on when it did",
    health: "what the research does not claim",
    world: "who it leaves out"
  };
  // Cut on a word, never mid-word: these become card titles, and
  // "...does to interes" is the kind of thing nobody ships on purpose.
  function shorten(text, words) {
    var parts = String(text).split(/\s+/).filter(Boolean).slice(0, words || 5);
    return parts.join(" ").replace(/[,.;:\u2014-]+$/, "");
  }
  function followUp(topicId, text) {
    var t = BY_ID[topicId];
    var tags = t ? (t.tags || []) : tagsForText(text || "");
    var lead = FOLLOW[tags[0]] || "What happens next";
    var subject = t
      // Six words carries a whole bank title ("New College Football Arms
      // Race"); a typed question rarely needs more before it reads as a topic.
      ? shorten(t.title.replace(/^(The|A|An|How|Why|What|Inside)\s+/i, ""), 6)
      : shorten(String(text || "").replace(/^(how|why|what|who|when|tell me about)\s+/i, ""), 5);
    if (!subject) return lead.charAt(0).toUpperCase() + lead.slice(1);
    return lead.charAt(0).toUpperCase() + lead.slice(1) + " \u2014 " + subject.toLowerCase();
  }

  // ------------------------------------------------------------- the reads
  // topics.EventStore.for_user: behavioural rows only. Impressions are
  // excluded here and nowhere else, which is what stops the feed training on
  // what it already showed.
  function behavioural(uid) {
    return rows("events").filter(function (e) {
      return e.user_id === uid && e.kind !== "impression";
    });
  }
  var WEIGHT = __EVENT_WEIGHT__;          // topics.EVENT_WEIGHT, verbatim
  var ANCESTOR_SHARE = __ANCESTOR_SHARE__; // topics.ANCESTOR_SHARE
  // topics.tag_shares over the two levels this page knows: the most
  // specific tag takes the whole signal, its facet ANCESTOR_SHARE of it.
  function tagShares(tags) {
    var out = {}, above = {};
    tags.forEach(function (g) { if (TAG_PARENT[g]) above[TAG_PARENT[g]] = 1; });
    tags.forEach(function (g) {
      if (!g || above[g]) return;
      out[g] = 1;
      var p = TAG_PARENT[g];
      if (p && (out[p] || 0) < ANCESTOR_SHARE) out[p] = ANCESTOR_SHARE;
    });
    return out;
  }
  // topics.taste (§202): behaviour spread over the tree and normalised to a
  // peak of 1, then each chosen interest held at INTEREST_WEIGHT on top -
  // a constant that no amount of listening shrinks.
  function taste(uid, seed) {
    var s = {}, t = now(), HALF = 14 * 86400;
    behavioural(uid).forEach(function (e) {
      var w = (WEIGHT[e.kind] || 0) * Math.pow(0.5, Math.max(0, t - e.at) / HALF);
      if (!w) return;
      var sh = tagShares(e.tags ? String(e.tags).split(",") : []);
      Object.keys(sh).forEach(function (g) { s[g] = (s[g] || 0) + w * sh[g]; });
    });
    var peak = 0;
    Object.keys(s).forEach(function (g) { peak = Math.max(peak, Math.abs(s[g])); });
    if (peak) Object.keys(s).forEach(function (g) { s[g] = s[g] / peak; });
    (seed || []).forEach(function (g) {
      if (TAG_LABELS[g]) s[g] = INTEREST_WEIGHT + Math.max(0, s[g] || 0);
    });
    return s;
  }
  // `topics._tally_listens`, over this page's own log: listens per tile by
  // everybody but `skip`, inside [since, until). One listener's play and
  // completion of the same tile are one listen.
  function listens(since, until, skip) {
    var per = {};
    rows("events").forEach(function (e) {
      if (e.user_id === skip || !e.topic_id || e.at < since || e.at >= until) return;
      if (e.kind !== "play" && e.kind !== "complete") return;
      var k = e.user_id + "\u0000" + e.topic_id;
      var c = per[k] || (per[k] = { id: e.topic_id, p: 0, c: 0 });
      if (e.kind === "play") c.p++; else c.c++;
    });
    var out = {};
    Object.keys(per).forEach(function (k) {
      var c = per[k];
      out[c.id] = (out[c.id] || 0) + Math.max(c.p, c.c);
    });
    return out;
  }
  // Whether a tile's script is in this database's own cache. Any length: the
  // preview's feed does not carry the page's length the way the server does.
  function isCached(query) {
    return rows("scripts").some(function (r) {
      return r.query === query && r.expires > now();
    });
  }
  function playedIds(uid) {
    var s = {};
    behavioural(uid).forEach(function (e) {
      if (e.topic_id && (e.kind === "play" || e.kind === "complete")) s[e.topic_id] = 1;
    });
    return s;
  }
  // topics._affinity: how well one tile matches a taste profile, normalised
  // by tag count so a tile with six tags is not simply worth more than one
  // with two. Named rather than inlined because two rails score with it.
  function affinity(t, profile) {
    var s = 0;
    (t.tags || []).forEach(function (g) { s += (profile[g] || 0); });
    return s / Math.sqrt((t.tags || []).length || 1);
  }

  // `topics.startup_profile`. Global play counts, the declared order behind
  // them, and a gentle decay so the eight are actually ordered rather than
  // sorted on id.
  function startupPrior() {
    var counts = {}, seen = false;
    rows("events").forEach(function (e) {
      if (!e.topic_id || (e.kind !== "play" && e.kind !== "complete")) return;
      var t = BY_ID[e.topic_id];
      if (!t) return;
      facetsOnly(t.tags || []).forEach(function (f) {
        counts[f] = (counts[f] || 0) + 1; seen = true;
      });
    });
    var order = Object.keys(TAG_LABELS).sort(function (a, b) {
      var d = (counts[b] || 0) - (counts[a] || 0);
      return d || (PICKER_ORDER.indexOf(a) - PICKER_ORDER.indexOf(b));
    });
    if (!seen) order = PICKER_ORDER.slice();
    var prior = {};
    order.forEach(function (f, i) { prior[f] = 1 - i * STARTUP_STEP; });
    return { prior: prior, source: seen ? "played" : "default" };
  }

  // topics.chosen_taste (§705): what Made for you is ranked on - the chosen
  // interests at INTEREST_WEIGHT and nothing this listener has played.
  function chosenTaste(seed) {
    var s = {};
    (seed || []).forEach(function (g) {
      if (TAG_LABELS[g]) s[g] = INTEREST_WEIGHT;
    });
    return s;
  }

  function feed() {
    var profile = chosenTaste(myPrefs().interests), mine = playedIds(UID),
        used = {}, out = {};
    // `topics.build_feed`'s `cold`: nothing chosen, whatever was played
    // (§705) - which is every first viewer of this page, so this branch is
    // the one it normally draws.
    var cold = Object.keys(profile).length === 0;
    var startup = cold ? startupPrior() : null;
    function take(list, n) {
      var got = [];
      for (var i = 0; i < list.length && got.length < n; i++) {
        var t = list[i];
        if (t && !used[t.id] && !mine[t.id]) { used[t.id] = 1; got.push(t); }
      }
      return got;
    }
    var scored = BANK.map(function (t) {
      return { t: t, s: affinity(t, profile) };
    }).filter(function (x) { return x.s > 0; }).sort(function (a, b) { return b.s - a.s; });

    // `topics.rank_most_played`: cached episodes only, ranked by total
    // listens by everybody, a finished listen counted once
    // (`_tally_listens`); `take` then drops what this listener has heard.
    var counts = listens(now() - 30 * 86400, Infinity, null);
    var byCount = Object.keys(counts).sort(function (a, b) { return counts[b] - counts[a]; })
      .map(function (id) { return BY_ID[id]; })
      .filter(function (t) { return t && isCached(t.query); });

    // Filled most-constrained first, exactly as build_feed does: the personal
    // sections choose before the generic ones can claim the bank.
    // `topics.rank_startup`: the startup questions lead by construction and
    // the bank tops up behind them. Nothing here is about *this* listener, so
    // the heading says "Start here" rather than "Made for you" - which is
    // what `taste_source` below tells the interface.
    if (cold) {
      var lead = STARTUP.slice().sort(function (a, b) {
        var d = affinity(b, startup.prior) - affinity(a, startup.prior);
        return d || (a.id < b.id ? -1 : 1);
      });
      out.from_history = take(lead, 6);
      if (out.from_history.length < 6) {
        out.from_history = out.from_history.concat(
          take(BANK.map(function (t) {
            return { t: t, s: affinity(t, startup.prior) };
          }).sort(function (a, b) { return b.s - a.s; })
            .map(function (x) { return x.t; }), 6 - out.from_history.length));
      }
    } else {
      out.from_history = take(scored.map(function (x) { return x.t; }), 6);
    }
    // The friends rail. Empty in the browser by construction, and honestly
    // so: it reads the follow graph, this page has no server and therefore no
    // graph, and showing co-listener overlap here would preview the exact
    // thing the rail was renamed to stop doing.
    out.followers = [];
    // Exploration, from the same ranking the Explore New screen uses - so the
    // screen and anything that shows this ranking cannot disagree about what
    // is adjacent to a taste. Still filled here, in FILL_ORDER position, so
    // the personal sections still choose before it and it still takes tiles
    // out of the bank before the crowd rows see them - but it is in
    // `topics.UNSHELVED` and has no rail of its own, so nothing below draws
    // it. Deleting the fill would change what the *other* rails contain.
    out.might_like = take(exploreNewBody(myPrefs().interests).topics, 6);
    // `topics.rank_most_played`: plays and nothing else. It used to be
    // `byCount.concat(BANK)`, which is what made this row never empty and the
    // heading a claim the data could not back. On a live-preview database
    // with no listening in it this row is now honestly empty, which is the
    // whole point of the change and is what the app does.
    out.most_played = take(byCount, 6);
    // The world row. Empty in the browser by construction: its inventory is
    // the live story pool, which a server sweeps and composes in the
    // background, and a published page has no server. The honest empty state
    // is exactly what the app shows with no live source configured - which is
    // the shipped state - so this previews the real thing rather than faking
    // a feed.
    out.world_trending = [];
    return { picked: out, personalised: !cold,
             taste_source: cold ? "startup" : "taste",
             startup_order: startup ? startup.source : "" };
  }

  // `topics.rank_missed`: cached episodes other listeners played three to
  // seven days ago that this listener never heard, most-listened first. No
  // impressions, no story pool, no top-up - the owner's rule. (Scripts here
  // carry no provenance, so the live-feed exclusion has nothing to exclude.)
  function missedRail(taken) {
    var counts = listens(now() - 7 * 86400, now() - 3 * 86400, UID);
    var mine = playedIds(UID);
    return Object.keys(counts)
      .filter(function (id) {
        return !mine[id] && !taken[id] && BY_ID[id] && isCached(BY_ID[id].query);
      })
      .sort(function (a, b) { return (counts[b] - counts[a]) || (a < b ? -1 : 1); })
      .map(function (id) { return BY_ID[id]; })
      .slice(0, 4);
  }

  // `topics.SECTIONS`, in order. Trending sits second, where Explore New used
  // to - the row about today was under two rows about what the listener
  // already likes, which is the worst place on the page for it. Explore New
  // is `topics.UNSHELVED`: ranked, reachable from its own screen, and not a
  // rail. Keep this list and `topics.SECTIONS` in step or the preview shows a
  // page the app does not.
  var SECTIONS = [
    ["from_history", "Made for you", "Play an episode and this fills with picks for you."],
    ["world_trending", "Trending", "FAM isn't connected to a live news source yet."],
    ["missed", "What you missed last week", "You\u2019re all caught up on last week."],
    ["most_played", "Most played episodes today",
     "Once people start listening, the most-played episodes show up here."],
    ["followers", "What your friends are listening to",
     "Follow friends to hear what they\u2019re listening to."]
  ];

  // `topics.popular_facets`, in the browser and over the same event rows.
  // Global on purpose: the first run asks this of somebody with no history of
  // their own, so the only honest signal is what everybody else plays.
  var facetPlayCounted = false;
  function popularFacets() {
    var counts = {}, seen = false;
    rows("events").forEach(function (e) {
      if (!e.topic_id || (e.kind !== "play" && e.kind !== "complete")) return;
      var t = BY_ID[e.topic_id];
      if (!t) return;
      facetsOnly(t.tags || []).forEach(function (f) {
        counts[f] = (counts[f] || 0) + 1; seen = true;
      });
    });
    facetPlayCounted = seen;
    if (!seen) return PICKER_ORDER.slice(0, PICKER_SIZE);
    return Object.keys(TAG_LABELS).sort(function (a, b) {
      var d = (counts[b] || 0) - (counts[a] || 0);
      return d || (PICKER_ORDER.indexOf(a) - PICKER_ORDER.indexOf(b));
    }).slice(0, PICKER_SIZE);
  }

  // `topics.my_facets`, in the browser and over *this* listener's rows.
  // The sibling of `popularFacets` and a different question: the first run
  // asks somebody with no history, Settings asks somebody who has been using
  // the app. Three sources in order - what they played, what they chose, then
  // the declared order as filler - because a wheel is six discs or it is a
  // broken wheel.
  function myFacets() {
    var counts = {}, out = [], seen = {}, source = "";
    rows("events").forEach(function (e) {
      if (e.user_id !== UID || !e.topic_id) return;
      if (e.kind !== "play" && e.kind !== "complete") return;
      var t = BY_ID[e.topic_id];
      if (!t) return;
      facetsOnly(t.tags || []).forEach(function (f) {
        counts[f] = (counts[f] || 0) + 1;
      });
    });
    Object.keys(counts).filter(function (f) { return TAG_LABELS[f]; })
      .sort(function (a, b) {
        return (counts[b] - counts[a])
          || (PICKER_ORDER.indexOf(a) - PICKER_ORDER.indexOf(b));
      }).forEach(function (f) { out.push(f); seen[f] = 1; });
    if (out.length) source = "listened";
    (myPrefs().interests || []).forEach(function (f) {
      if (TAG_LABELS[f] && !seen[f]) { out.push(f); seen[f] = 1;
                                       source = source || "chosen"; }
    });
    PICKER_ORDER.forEach(function (f) {
      if (out.length >= PICKER_SIZE || seen[f]) return;
      out.push(f); seen[f] = 1; source = source || "default";
    });
    return { ids: out.slice(0, PICKER_SIZE), source: source || "default" };
  }

  // `rails`: the rows this page draws, by key (§997); none asks for all.
  function myfamBody(rails) {
    var wanted = String(rails || "").split(",").filter(Boolean);
    // A guest's page is the evergreen bank on every rail (§154), built by
    // `topics.guest_feed` at build time exactly as the server builds it.
    if (!EMAIL) return JSON.parse(JSON.stringify(FIXTURES["/api/myfam:guest"]));
    var f = feed(), shown = [];
    // Filled after the rest, from what they were shown on previous loads and
    // did not play, and never repeating a tile the page is already showing.
    var claimed = {};
    Object.keys(f.picked).forEach(function (k) {
      (f.picked[k] || []).forEach(function (t) { claimed[t.id] = 1; });
    });
    f.picked.missed = missedRail(claimed);
    var sections = SECTIONS.filter(function (s) {
      return !wanted.length || wanted.indexOf(s[0]) !== -1;
    }).map(function (s) {
      var list = f.picked[s[0]] || [];
      list.forEach(function (t) { shown.push({ id: t.id, section: s[0] }); });
      return { key: s[0], title: s[1], topics: list, empty_reason: list.length ? "" : s[2] };
    });
    // One impression row per tile, carrying its shelf and the ranking version.
    // For an account only, like the server: what the algorithm learns belongs
    // to an account and a guest is never written into the log (§127).
    if (UID && EMAIL && shown.length) {
      shown.forEach(function (x) {
        addDoc("events", {
          user_id: UID, kind: "impression", topic_id: x.id, text: "",
          // `topics.tags_for_id`: the bank, then the startup set. Without
          // the second, an impression on a cold-start tile is logged with no
          // tags and the rail teaches the preview nothing.
          tags: (((BY_ID[x.id] || STARTUP_BY_ID[x.id] || {}).tags) || []).join(","), at: now(),
          thread: "", section: x.section, algo: ALGO
        });
      });
    }
    return { sections: sections, personalised: f.personalised,
             taste_source: f.taste_source, startup_order: f.startup_order,
             algo: ALGO };
  }

  function profileBody() {
    var beh = behavioural(UID), t = taste(UID);
    var person = rows("people").filter(function (p) { return p.id === UID; })[0] || {};
    var c = { play: 0, complete: 0, search: 0 };
    beh.forEach(function (e) { if (c[e.kind] !== undefined) c[e.kind]++; });
    var myEchoes = rows("echoes").filter(function (e) { return e.user_id === UID; });
    return {
      listener: UID,
      played: c.play, finished: c.complete, searched: c.search,
      open_threads: threads().length,
      // Top four categories by episodes actually listened to, not by decayed
      // taste weight: the profile is answering "what do you listen to", and a
      // count is the honest answer to that. Ties break on taste so the order
      // is stable rather than arbitrary.
      subjects: categories(4),
      since: beh.length ? Math.min.apply(null, beh.map(function (e) { return e.at; })) : 0,
      name: person.name || "", handle: person.handle || "",
      joined: person.joined || 0, last_seen: person.last_seen || 0,
      known: !!person.id,
      avatar: person.avatar || "",
      // Nobody else is in this database, so the graph is honestly empty
      // rather than seeded with people who do not exist.
      follows: { following: 0, followers: 0, friends: 0 },
      echo_count: myEchoes.length,
      mixes: rows("mixes").filter(function (m) { return m.user_id === UID && m.public; })
        .map(shapeMix),
      echoes: myEchoes.slice(0, 12).map(function (e) {
        return { id: e.id, query: e.query, title: e.title, minutes: e.minutes,
                 thread: e.thread || "", at: e.at,
                 by: person.name || "", handle: person.handle || "" };
      }),
      // The interests row, decided here exactly as `topics.ranked_interests`
      // and `topics.profile_interests` decide it on the server: ranked by
      // what they listen to, cut to four, pinned set winning outright. The
      // page draws and never decides, so the preview has to answer the same
      // question the server does or the row it shows is not the row.
      interests_max: PROFILE_INTEREST_SLOTS,
      interests_limit: INTERESTS_CHOSEN_MAX,
      interests_chosen: tickedInterests(),
      interests_ranked: rankedInterests(),
      interests_pinned: (myPrefs().profile_interests || []).slice(),
      interests_shown: profileInterests().shown,
      interests_source: profileInterests().source,
      // The place they gave, under their name (10.7), as the server says it.
      location: locationBody(EMAIL ? myPrefs() : null).label,
      // The YourFAM avatar row. Nobody else is in this database, so it is
      // honestly empty - the Invite circle is the whole row.
      circle: [],
      // Your own story (10.6 #1): your vibes of the last 24 hours, oldest
      // first, not taken down - what `stories_among` returns for you.
      stories: myStoryItems()
    };
  }
  // Your own story: your vibes and notes (§297) of the last 24 hours, oldest
  // first, not taken down - what `stories_among(..., notes=True)` returns.
  function myStoryItems() {
    var vibes = rows("echoes").filter(function (e) {
        return e.user_id === UID && !e.unstoried && e.at >= now() - 86400; })
      .map(function (e) {
        return { id: e.id, query: e.query, title: e.title || "", minutes: e.minutes,
                 thread: e.thread || "", at: e.at, caption: e.caption || "",
                 style: e.style || {}, tags: [], close: e.audience === "close" };
      });
    var notes = rows("notes").filter(function (n) {
        return n.user_id === UID && n.at >= now() - 86400; })
      .map(function (n) {
        return { id: n.id, kind: "note", text: n.text || "", style: n.style || {}, at: n.at };
      });
    return vibes.concat(notes).sort(function (a, b) { return a.at - b.at; });
  }

  // The one facet an episode is about, as `app._topic_label` reads it.
  function topicLabel(query, title) {
    var tags = tagsForText(String(query || "") + " " + String(title || ""))
      .filter(function (t) { return TAG_LABELS[t]; });
    return tags.length ? TAG_LABELS[tags[0]] : "";
  }

  // `/api/interest`, the Topic screen: finished episodes in this database on
  // the subject, freshest first, then the bank as the evergreen tail - the
  // same order and the same tagging the server uses. Generates nothing.
  function interestBody(id, label, filter, offset, limit) {
    var name = TAG_LABELS[id] || label || id;
    var tags = TAG_LABELS[id] ? [id] : tagsForText(name);
    var specific = tags.filter(function (t) { return !TAG_LABELS[t]; });
    if (specific.length) tags = specific;
    var words = String(name).toLowerCase().replace(/&/g, " ").split(/\s+/)
      .filter(function (w) { return w.length >= 3; });
    function on(text) {
      var got = tagsForText(text);
      if (tags.some(function (t) { return got.indexOf(t) !== -1; })) return true;
      var low = String(text).toLowerCase();
      return words.length > 0 && words.every(function (w) { return low.indexOf(w) !== -1; });
    }
    if (filter === "friends") {
      return { label: name, episodes: [], more: false,
               reason: "Follow friends to see what they vibe on this." };
    }
    var seen = {}, cards = [];
    function add(q, title, minutes, source, age) {
      var k = String(q).toLowerCase();
      if (!q || seen[k]) return;
      seen[k] = 1;
      cards.push({ query: q, title: title || (q.charAt(0).toUpperCase() + q.slice(1)),
                   minutes: minutes || 0, source: source, age_seconds: age });
    }
    rows("scripts").filter(function (s) { return s.expires > now(); })
      .sort(function (a, b) { return b.created - a.created; })
      .forEach(function (s) {
        if (on(s.query)) add(s.query, "", s.minutes, "cache", Math.max(0, now() - s.created));
      });
    BANK.forEach(function (t) {
      if ((t.tags || []).some(function (x) { return tags.indexOf(x) !== -1; })) {
        add(t.query, t.title, 0, "bank", null);
      }
    });
    return { label: name, episodes: cards.slice(offset, offset + limit),
             more: cards.length > offset + limit,
             reason: cards.length ? "" : "Nothing on this yet. Search it, and yours is the first." };
  }

  //: Mirrors `topics.PROFILE_INTEREST_SLOTS` / `preferences.PROFILE_INTERESTS_MAX`.
  var PROFILE_INTEREST_SLOTS = 5;
  //: Mirrors `preferences.INTERESTS_CHOSEN_MAX` (§1055).
  var INTERESTS_CHOSEN_MAX = 12;

  // Every interest this listener could put on their profile, best match
  // first. Facets scored against the family they head - a listener whose
  // history is spread across four tech subjects is not less interested in
  // technology than one who only plays chips - plus any named subject they
  // chose from the catalogue or typed into its search.
  function rankedInterests() {
    var t = taste(UID), chosen = (myPrefs().interests || []), rows_ = [], seen = {};
    Object.keys(TAG_LABELS).forEach(function (facet) {
      var family = [facet].concat(Object.keys(TAG_PARENT).filter(function (sub) {
        return TAG_PARENT[sub] === facet;
      }));
      var score = family.reduce(function (sum, tag) {
        return sum + (t[tag] || 0);
      }, 0) / Math.sqrt(family.length);
      if (score <= 0 && chosen.indexOf(facet) === -1) return;
      seen[facet] = 1;
      rows_.push({ score: score, sharp: 0, label: TAG_LABELS[facet],
                   row: { id: facet, label: TAG_LABELS[facet], kind: "facet" } });
    });
    (myPrefs().topics || []).forEach(function (id) {
      if (seen[id]) return;
      seen[id] = 1;
      var entry = CATALOGUE.filter(function (c) { return c.id === id; })[0];
      var label = entry ? entry.label : id;
      var tags = entry ? entry.tags : tagsForText(label);
      var score = tags.length
        ? tags.reduce(function (sum, tag) { return sum + (t[tag] || 0); }, 0)
          / Math.sqrt(tags.length)
        : 0;
      // A named subject is a sharper statement than the facet above it, so
      // on a tie it goes first.
      rows_.push({ score: score, sharp: -1, label: label,
                   row: { id: id, label: label, kind: "topic" } });
    });
    rows_.sort(function (a, b) {
      return (b.score - a.score) || (a.sharp - b.sharp)
             || a.label.toLowerCase().localeCompare(b.label.toLowerCase());
    });
    return rows_.map(function (r) { return r.row; });
  }

  // What Edit profile opens with ticked: `app._ticked_interests` (§1055).
  function tickedInterests() {
    var mine = myPrefs(), row = profileInterests(INTERESTS_CHOSEN_MAX);
    if (row.source === "pinned") return row.shown;
    var own = (mine.interests || []).concat(mine.topics || []);
    return rankedInterests().filter(function (r) {
      return own.indexOf(r.id) !== -1 && (mine.hidden_interests || []).indexOf(r.id) === -1;
    }).slice(0, PROFILE_INTEREST_SLOTS);
  }

  function profileInterests(limit) {
    var ranked = rankedInterests();
    var pinned = (myPrefs().profile_interests || []);
    if (pinned.length) {
      var by = {};
      ranked.forEach(function (r) { by[r.id] = r; });
      return { shown: pinned.slice(0, limit || PROFILE_INTEREST_SLOTS).map(function (id) {
        return by[id] || { id: id,
                           label: (CATALOGUE.filter(function (c) { return c.id === id; })[0] || {}).label
                                  || TAG_LABELS[id] || id,
                           kind: "topic" };
      }), source: "pinned" };
    }
    var hidden = (myPrefs().hidden_interests || []);
    return { shown: ranked.filter(function (r) {
      return hidden.indexOf(r.id) === -1;
    }).slice(0, PROFILE_INTEREST_SLOTS), source: "top" };
  }

  // Every episode this listener actually heard, categorised, most-played first.
  // Free-text searches are categorised with the same keyword pass the server
  // uses, so "why the Fed keeps rates high" counts as money like a tile would.
  function categories(n) {
    var counts = {}, t = taste(UID);
    behavioural(UID).forEach(function (e) {
      if (e.kind !== "play" && e.kind !== "complete") return;
      var tags = e.tags ? String(e.tags).split(",").filter(Boolean) : [];
      if (!tags.length) tags = tagsForText(e.text || "");
      tags.forEach(function (g) { counts[g] = (counts[g] || 0) + 1; });
    });
    // Facets, for the same reason the rails are: these are printed on the
    // profile as the subjects someone listens to.
    return facetsOnly(Object.keys(counts)
      .sort(function (a, b) {
        return (counts[b] - counts[a]) || ((t[b] || 0) - (t[a] || 0)) || a.localeCompare(b);
      })
    ).slice(0, n || 4);
  }

  // yourFAM's Listening and Rankings tabs (§727), answered as
  // `profile_stats` answers them, from this database. A story is a finished
  // episode here - the page keeps no heard listens - filed under its first
  // heading and its most specific tag. Nobody else is in this database, so
  // the field is one listener, under `MIN_FIELD`, and nothing is ranked.
  function statsBody(period) {
    period = { week: "week", all: "all" }[period] || "month";
    if (!EMAIL) return { account: false, period: period };
    var words = { week: "the last 7 days", month: "the last 30 days", all: "all time" }[period];
    var since = period === "all" ? 0 : now() - (period === "week" ? 7 : 30) * 86400;
    var seen = {}, days = {}, cats = {}, subs = {};
    behavioural(UID).forEach(function (e) {
      if (e.kind !== "complete") return;
      days[Math.floor(e.at / 86400)] = 1;
      if (e.at < since) return;
      var q = String(e.text || "").toLowerCase().trim();
      if (!q || seen[q]) return;
      seen[q] = 1;
      var tags = e.tags ? String(e.tags).split(",").filter(Boolean) : tagsForText(e.text || "");
      var facet = "";
      tags.forEach(function (g) { if (!facet) facet = TAG_LABELS[g] ? g : (TAG_PARENT[g] || ""); });
      if (!facet) return;
      cats[facet] = (cats[facet] || 0) + 1;
      tags.forEach(function (g) {
        if (TAG_PARENT[g] === facet) {
          subs[facet] = subs[facet] || {};
          subs[facet][g] = (subs[facet][g] || 0) + 1;
        }
      });
    });
    var stories = Object.keys(seen).length;
    var filed = Object.keys(cats).reduce(function (n, k) { return n + cats[k]; }, 0);
    var label = function (g) { return TAG_LABELS[g] || g.replace(/-/g, " ").replace(/\b\w/g, function (c) { return c.toUpperCase(); }); };
    var list = Object.keys(cats).sort(function (a, b) { return cats[b] - cats[a] || (a < b ? -1 : 1); })
      .map(function (k) {
        var s = Object.keys(subs[k] || {}).sort(function (a, b) { return subs[k][b] - subs[k][a]; });
        return { id: k, label: label(k), stories: cats[k], share: Math.round(100 * cats[k] / filed),
                 subjects: s.slice(0, 4).map(function (g) { return { id: g, label: label(g), stories: subs[k][g] }; }) };
      });
    var top = null;
    list.forEach(function (c) { c.subjects.forEach(function (s) {
      if (!top || s.stories > top.stories) top = { id: s.id, label: s.label, stories: s.stories, category: c.id };
    }); });
    var dayList = Object.keys(days).map(Number).sort(function (a, b) { return a - b; });
    var today = Math.floor(now() / 86400), current = 0, longest = 0, run = 0;
    dayList.forEach(function (d, i) { run = i && d === dayList[i - 1] + 1 ? run + 1 : 1; longest = Math.max(longest, run); });
    if (dayList.length && dayList[dayList.length - 1] >= today - 1) {
      current = 1;
      for (var i = dayList.length - 1; i > 0 && dayList[i] === dayList[i - 1] + 1; i--) current++;
    }
    var mine = { field: 1, top: null };
    return {
      account: true, period: period,
      listening: { period: period, period_words: words, minutes: Math.floor(LISTEN.seconds / 60),
                   minutes_since: LISTEN.since || null, stories: stories, streak: current,
                   longest_streak: longest, categories: list, unfiled: stories - filed, top_subject: top },
      rankings: { period: period, period_words: words, stories: stories, fam: mine,
                  follows: null, follow_count: 0, categories: list.map(function (c) {
                    return { id: c.id, label: c.label, stories: c.stories, field: 1, top: null };
                  }), matches: [] }
    };
  }

  // Go Deeper: the follow-up each recently heard episode left behind.
  function threads() {
    var seen = {}, out = [];
    // Anything actually heard, newest first - a play counts, not only a
    // completion, so the section moves as soon as you listen to something.
    behavioural(UID)
      .filter(function (e) { return e.kind === "play" || e.kind === "complete"; })
      .sort(function (a, b) { return b.at - a.at; })
      .forEach(function (e) {
        var thread = e.thread || followUp(e.topic_id, e.text);
        if (!thread || seen[thread]) return;
        seen[thread] = 1;
        var t = BY_ID[e.topic_id];
        out.push({
          thread: thread, title: thread,
          from_title: t ? t.title : (e.text || "an episode"), at: e.at
        });
      });
    return out.slice(0, 8);
  }

  // ------------------------------------------------------------ preferences
  // One row per listener, and - like the server - only read back for one with
  // an account. An anonymous listener's answers live in their own browser and
  // arrive as a hint on the request, which is what `hint` below is.
  //: The longest any one part of a location may be - `preferences.MAX_PLACE`.
  //: A place name, not a sentence.
  var MAX_PLACE = 60;

  function locationBody(stored) {
    if (!stored) return { city: "", region: "", country: "", label: "" };
    var parts = [stored.city, stored.region, stored.country]
      .filter(function (p) { return !!p; });
    return { city: stored.city || "", region: stored.region || "",
             country: stored.country || "", label: parts.join(", ") };
  }

  function myPrefs() {
    var row = rows("prefs").filter(function (r) { return r.id === UID; })[0];
    return {
      interests: row && row.interests ? String(row.interests).split(",").filter(Boolean) : [],
      hidden_interests: row && row.hidden_interests
        ? String(row.hidden_interests).split(",").filter(Boolean) : [],
      language: (row && row.language) || "en",
      weekly_recap: row ? row.weekly_recap !== 0 : true,
      recap_week: (row && row.recap_week) || "",
      // Newline-separated, like the server's column and for the same reason:
      // a typed topic may perfectly reasonably contain a comma, and a
      // separator a value can contain is a value that silently becomes two.
      topics: row && row.topics
        ? String(row.topics).split("\n").filter(Boolean) : [],
      // Which interests to draw on the profile, at most four. Empty is a real
      // answer and means "choose for me" - see `preferences.clean_profile_interests`.
      // Newline-separated like `topics`, and for the same reason: it holds
      // the same two kinds of value and one of them is free text.
      profile_interests: row && row.profile_interests
        ? String(row.profile_interests).split("\n").filter(Boolean) : [],
      // Three columns rather than one string, like the server's: the ranker
      // reads city and region and deliberately ignores country, and splitting
      // a stored string back apart on a comma is a parser waiting to meet a
      // place whose name contains one.
      city: (row && row.city) || "",
      region: (row && row.region) || "",
      country: (row && row.country) || "",
      intro_done: !!(row && row.intro_done)
    };
  }

  // `topics_chosen`: what they chose, resolved for display. Derived here the
  // way the server derives it rather than stored resolved, so a subject added
  // to the catalogue later starts resolving for whoever typed it first.
  function chosenTopicsBody(ids) {
    return (ids || []).map(function (id) {
      var listed = CATALOGUE.filter(function (c) { return c.id === id; })[0];
      return { id: id, label: listed ? listed.label : id,
               icon: listed ? listed.icon : "news", typed: !listed };
    });
  }

  function hintedInterests(qs) {
    if (EMAIL) return myPrefs().interests;
    // No cap - the vocabulary is the only bound, as on the server (§99).
    return String(qs.get("interests") || "").split(",")
      .filter(function (g) { return TAG_LABELS[g]; });
  }

  // topics.rank_next_up: the feed's own signals over a profile seeded with the
  // episode that just ended, never a second recommender.
  function nextUpBody(topicId, text, seed) {
    var profile = taste(UID, seed);
    var heard = BY_ID[topicId] ? (BY_ID[topicId].tags || []) : tagsForText(text || "");
    heard.forEach(function (g) { profile[g] = (profile[g] || 0) + 3.0; });
    var mine = playedIds(UID), picks = [], taken = {};
    if (topicId) taken[topicId] = 1;
    function add(list, skipPlayed) {
      for (var i = 0; i < list.length && picks.length < 4; i++) {
        var t = list[i];
        if (!t || taken[t.id]) continue;
        if (skipPlayed && mine[t.id]) continue;
        taken[t.id] = 1; picks.push(t);
      }
    }
    var scored = BANK.map(function (t) {
      var sc = 0; (t.tags || []).forEach(function (g) { sc += (profile[g] || 0); });
      return { t: t, s: sc / Math.sqrt((t.tags || []).length || 1) };
    }).filter(function (x) { return x.s > 0; })
      .sort(function (a, b) { return b.s - a.s; })
      .map(function (x) { return x.t; });
    add(scored, true);
    add(BANK, true);
    add(BANK, false);   // four tiles is the layout; two empty squares is not
    if (UID && EMAIL) {
      picks.forEach(function (t) {
        addDoc("events", {
          user_id: UID, kind: "impression", topic_id: t.id, text: "",
          tags: (t.tags || []).join(","), at: now(), thread: "",
          section: "next_up", algo: ALGO
        });
      });
    }
    return { topics: picks, algo: ALGO };
  }

  // topics.rank_might_like: adjacent to a taste rather than inside it. The
  // strongest tag is suppressed on purpose - that is the whole signal.
  function exploreNewBody(seed) {
    var profile = taste(UID, seed), mine = playedIds(UID);
    var keys = Object.keys(profile);
    var top = keys.sort(function (a, b) { return profile[b] - profile[a]; })[0];
    var muted = {};
    keys.forEach(function (g) { if (g !== top) muted[g] = profile[g]; });
    var picks = [], taken = {};
    function add(list) {
      for (var i = 0; i < list.length && picks.length < 6; i++) {
        var t = list[i];
        if (!t || taken[t.id] || mine[t.id]) continue;
        taken[t.id] = 1; picks.push(t);
      }
    }
    if (keys.length) {
      add(BANK.map(function (t) {
        var sc = 0; (t.tags || []).forEach(function (g) { sc += (muted[g] || 0); });
        if ((t.tags || []).some(function (g) { return profile[g] === undefined; })) sc *= 1.4;
        return { t: t, s: sc };
      }).filter(function (x) { return x.s > 0; })
        .sort(function (a, b) { return b.s - a.s; })
        .map(function (x) { return x.t; }));
    }
    add(BANK);
    return {
      topics: picks, personalised: keys.length > 0,
      reason: keys.length
        ? "Next to what you already listen to, rather than more of it."
        : "A spread across the whole bank, until there is something to be next to.",
      algo: ALGO
    };
  }

  function commentRows(q, m) {
    return rows("comments").filter(function (c) { return c.query === q && c.minutes === Number(m); });
  }
  function likesOf(cid) {
    return rows("comment_likes").filter(function (l) { return l.comment_id === cid; }).length;
  }
  function commentDict(c) {
    var p = rows("people").filter(function (x) { return x.id === c.user_id; })[0] || {};
    return { id: c.cid, parent_id: c.parent_id || 0, text: c.text, at: c.at,
             name: p.name || "", handle: p.handle || "", avatar: p.avatar || "",
             likes: likesOf(c.cid),
             liked: rows("comment_likes").some(function (l) {
               return l.comment_id === c.cid && l.user_id === UID; }),
             mine: c.user_id === UID };
  }
  // A vibe's replies (§547), the same shape, by the vibe.
  function vibeRepliesBody(echoId) {
    var all = rows("comments").filter(function (c) { return c.echo_id === echoId; })
      .sort(function (a, b) { return a.at - b.at; });
    var tops = [], byId = {};
    all.forEach(function (c) {
      var d = commentDict(c);
      if (c.parent_id) { if (byId[c.parent_id]) byId[c.parent_id].replies.push(d); return; }
      d.replies = []; byId[c.cid] = d; tops.push(d);
    });
    return tops.sort(function (a, b) { return (b.likes - a.likes) || (b.at - a.at); });
  }
  // `social.comments`: most liked then newest, replies oldest first under them.
  function commentsBody(q, m) {
    var all = commentRows(q, m).sort(function (a, b) { return a.at - b.at; });
    var tops = [], byId = {};
    all.forEach(function (c) {
      var d = commentDict(c);
      if (c.parent_id) { if (byId[c.parent_id]) byId[c.parent_id].replies.push(d); return; }
      d.replies = []; byId[c.cid] = d; tops.push(d);
    });
    return tops.sort(function (a, b) { return (b.likes - a.likes) || (b.at - a.at); });
  }
  __PREVIEW_PICTURE__

  function exploreBody(limit) {
    var labels = {};
    rows("echoes").forEach(function (e) {
      if (e.user_id === UID) return;
      var p = rows("people").filter(function (x) { return x.id === e.user_id; })[0];
      labels[e.query] = (p && p.name) || "Someone";
    });
    var eps = rows("scripts")
      // Other people's, and only other people's. An episode this listener
      // generated is dropped from their own feed; one with no author - a
      // warmed script, or a row written before this existed - belongs to
      // everybody and stays.
      .filter(function (s) { return s.expires > now() && s.author !== UID
                                    // Searched episodes only (§147).
                                    && s.origin === "search"; })
      .sort(function (a, b) { return b.created - a.created; })
      .slice(0, limit || 30)
      .map(function (s) {
        return {
          query: s.query,
          title: String(s.query).charAt(0).toUpperCase() + String(s.query).slice(1),
          minutes: s.minutes, plays: s.hits || 0, thread: s.thread || "",
          age_seconds: Math.max(0, now() - s.created),
          vibed: !!labels[s.query],
          comments: commentRows(s.query, s.minutes).length
        };
      });
    return { episodes: eps };
  }

  // Search DailyFAM (§181, 10.2 feedback): other people's cached episodes,
  // any surface, A to Z by title with the letter each is filed under -
  // `/api/myfam/catalog`'s shape and order (`_catalog_sort_key`).
  function catalogKey(title) {
    var folded = String(title || "").toLowerCase().replace(/^[^0-9a-z]+/, "");
    var first = folded.charAt(0);
    var letter = first >= "a" && first <= "z" ? first.toUpperCase() : "#";
    return [letter === "#" ? "~" : letter, folded];
  }
  function catalogBody() {
    var best = {};
    rows("scripts").forEach(function (s) {
      if (!(s.expires > now()) || s.author === UID || !s.query) return;
      var title = String(s.query).charAt(0).toUpperCase() + String(s.query).slice(1);
      var held = best[title.toLowerCase()];
      if (held && held.plays >= (s.hits || 0)) return;
      best[title.toLowerCase()] = {
        query: s.query, title: title, minutes: s.minutes, plays: s.hits || 0,
        sourced_age_seconds: Math.max(0, now() - s.created), explicit: false,
        thumb: previewPicture(s.query)
      };
    });
    var eps = Object.keys(best).map(function (k) { return best[k]; });
    eps.sort(function (a, b) {
      var ka = catalogKey(a.title), kb = catalogKey(b.title);
      return ka[0] < kb[0] ? -1 : ka[0] > kb[0] ? 1 : ka[1] < kb[1] ? -1 : ka[1] > kb[1] ? 1 : 0;
    });
    eps.forEach(function (e) {
      var l = catalogKey(e.title)[0];
      e.letter = l === "~" ? "#" : l;
    });
    return { episodes: eps };
  }
  // The closest by shared words - the server ranks by `cache.rank_similar`,
  // which a page without the embedder stands in for this way.
  function myfamSearchBody(q) {
    var words = normalize(q).split(" ").filter(Boolean);
    var scored = catalogBody().episodes.map(function (e) {
      var have = normalize(e.query).split(" ");
      var n = words.filter(function (w) { return have.indexOf(w) !== -1; }).length;
      return { e: e, n: n };
    }).filter(function (x) { return x.n > 0; });
    scored.sort(function (a, b) { return b.n - a.n; });
    return { episodes: scored.slice(0, 12).map(function (x) { return x.e; }) };
  }

  // `mixes.items` is the comma-joined id list: `f:nfl~Eagles` for a
  // followed subject (built by the same rules as `mixes.followed_item`, see
  // MIX_ITEMS_JS), a bank id for an older mix, `q:<words>` for a typed one.
  function shapeMix(m) {
    var ids = String(m.items || "").split(",").filter(Boolean);
    var items = ids.map(function (id) {
      var followed = mixFollowItem(id, CATALOGUE);
      if (followed) return followed;
      var t = BY_ID[id];
      return t ? { id: t.id, title: t.title, query: t.query, custom: false,
                   subtitle: t.subtitle, icon: t.icon }
               : mixTypedItem(id.replace(/^q:/, ""));
    });
    return { id: m.id, name: m.name, items: items, cover: m.cover || "",
             topics: items.filter(function (i) { return !i.custom; }),
             topic_ids: items.filter(function (i) { return !i.custom; }).map(function (i) { return i.id; }),
             custom_count: items.filter(function (i) { return i.custom; }).length,
             public: !!m.public, created_at: m.created_at || 0, updated_at: m.updated_at || 0,
             source_id: m.source_id || "",
             from: m.source_user ? (function (o) { return { name: o.name, handle: o.handle }; })(
               ownerOf(m.source_user)) : undefined };
  }
  // dailyFAM's four (§997, `mixes.top_for_user`): most played first, then
  // the newest made. This page's own count of plays.
  var MIX_PLAYS = {};
  function topMixes(list) {
    list.slice().sort(function (a, b) {
      return (MIX_PLAYS[b.id] || 0) - (MIX_PLAYS[a.id] || 0) || b.created_at - a.created_at;
    }).forEach(function (m, i) { m.top = i < 4 ? i + 1 : 0; });
    return list;
  }
  function ownerOf(uid) {
    var p = rows("people").filter(function (r) { return r.id === uid; })[0] || {};
    return { name: p.name || "", handle: p.handle || "", avatar: "" };
  }
  // A mix as somebody other than its owner sees it (`app._public_mix`).
  function publicShape(m) {
    var body = shapeMix(m), owner = ownerOf(m.user_id);
    body.items.forEach(function (i) {
      if (i.custom) i.subtitle = "Typed in by " + (owner.handle ? "@" + owner.handle : owner.name || "another listener");
    });
    delete body.topics; delete body.from;
    body.owner = owner;
    body.mine = m.user_id === UID;
    body.added = rows("mixes").some(function (r) { return r.user_id === UID && r.source_id === m.id; });
    return body;
  }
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

  // ---------------------------------------------------------------- session
  function mint(forUid) {
    var token = "t_" + rid() + rid();
    var uid = forUid || ("anon_" + rid() + rid());
    return put("sessions", token, {
      user_id: uid, created: now(), expires: now() + 90 * 86400, last_used: now()
    }).then(function () {
      TOKEN = token; UID = uid;
      try { localStorage.setItem("fam_live_session", token); } catch (e) {}
      return getOne("people", uid).then(function (p) {
        return put("people", uid, {
          name: (p && p.name) || "", handle: (p && p.handle) || "",
          joined: (p && p.joined) || now(), last_seen: now()
        });
      });
    });
  }
  function resume() {
    var t = null;
    try { t = localStorage.getItem("fam_live_session"); } catch (e) {}
    if (!t) return mint(null);
    return getOne("sessions", t).then(function (s) {
      if (!s || s.expires < now()) return mint(null);
      TOKEN = t; UID = s.user_id;
      return getOne("accounts", UID).then(function (a) {
        EMAIL = a ? a.email : "";
        return getOne("people", UID).then(function (p) {
          return put("people", UID, {
            name: (p && p.name) || "", handle: (p && p.handle) || "",
            joined: (p && p.joined) || now(), last_seen: now()
          });
        });
      });
    });
  }

  // --------------------------------------------------------------- the wire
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

  // The share wording, from sharing.py at build time, so the preview and the
  // server cannot show different copy for the same button.
  var SHARE_TEMPLATES = __SHARE_TEMPLATES__;
  /* The first run's interest catalogue, from topics.py at build time. */
  var CATALOGUE = __CATALOGUE__;
__WRITING_SIM__
  function silence(seconds, cached) {
    var total = Math.round(seconds * SAMPLE_RATE), sent = 0;
    return Promise.resolve(new Response(new ReadableStream({
      pull: function (c) {
        if (sent >= total) { c.close(); return; }
        var n = Math.min(SAMPLE_RATE, total - sent); sent += n;
        c.enqueue(new Uint8Array(n * 2));
        return new Promise(function (r) { setTimeout(r, 60); });
      }
    }), { status: 200, headers: { "Content-Type": "audio/L16", "X-Sample-Rate": String(SAMPLE_RATE),
                                  "X-FAM-Cache": cached === false ? "miss" : "hit" } }));
  }

  var ACCOUNT_REQUIRED = "You need an account for this. Signing up keeps the "
    + "listening you have already done \u2014 it does not start you over.";

  var READY = null;   // resolves once storage and the session are settled

  function handle(path, method, qs, body) {
    // ---- identity
    if (path === "/api/auth/me") {
      var meAcct = rows("accounts").filter(function (a) { return a.id === UID; })[0];
      var amb = !!(EMAIL && meAcct && meAcct.ambassador);
      return json({ user_id: UID, email: EMAIL, authenticated: !!EMAIL, ambassador: amb,
                    tier: amb ? "unlimited" : "free" });
    }
    // FAM Ambassadors (§648). This preview has no admin page to make codes,
    // so any code of the real shape (FAM-XXXX-XXXX) is taken; the server
    // takes only one an admin made, and only once.
    if (path === "/api/ambassador" && method === "POST") {
      var ambAcct = rows("accounts").filter(function (a) { return a.id === UID; })[0];
      if (!ambAcct) return json({ error: ACCOUNT_REQUIRED }, 401);
      var raw = String(body.code || "").toUpperCase().replace(/[^A-Z0-9]/g, "").replace(/^FAM/, "");
      if (raw.length !== 8) return json({ error: "That code isn\u2019t right. Check it and try again." }, 400);
      var withAmb = {};
      Object.keys(ambAcct).forEach(function (k) { if (k !== "id") withAmb[k] = ambAcct[k]; });
      withAmb.ambassador = true;
      return put("accounts", UID, withAmb).then(function () {
        return json({ ambassador: true, code: "FAM-" + raw.slice(0, 4) + "-" + raw.slice(4) });
      });
    }
    if (path === "/api/auth/signup") {
      var em = String(body.email || "").trim().toLowerCase();
      if (!/^[^@\s]+@[^@\s]+\.[^@\s.]{2,}$/.test(em)) return json({ error: "That does not look like an email address." }, 400);
      if (rows("accounts").some(function (a) { return a.email === em; })) return json({ error: "That email is already registered." }, 400);
      if (rows("accounts").some(function (a) { return a.id === UID; })) return json({ error: "This listener already has an account. Log out first." }, 400);
      // Attaches to the id this listener already has: same user_id, so the
      // events, mixes and echoes above are simply theirs now.
      // Email and phone land on one account, which is what the sign-up
      // screen asks for. The number is not verified here or on the server.
      var ph = String(body.phone || "").trim();
      return put("accounts", UID, {
        email: em, phone: ph,
        password: "(scrypt hash - this prototype stores no credential)",
        created: now(), last_login: now()
      }).then(function () {
        EMAIL = em; paint();
        return json({ user_id: UID, email: em, phone: ph, authenticated: true });
      });
    }
    if (path === "/api/auth/login") {
      var e2 = String(body.email || "").trim().toLowerCase();
      var acct = rows("accounts").filter(function (a) { return a.email === e2; })[0];
      if (!acct) return json({ error: "That email and password do not match." }, 401);
      var old = TOKEN;
      return mint(acct.id).then(function () {
        if (old) del("sessions", old);       // a fresh token, never the old one
        EMAIL = acct.email; paint();
        return json({ user_id: UID, email: EMAIL, authenticated: true });
      });
    }
    // The account's own fields: the first run's required phone number and,
    // with Skip, the name (10.8 packet).
    if (path === "/api/account") {
      var mineAcct = rows("accounts").filter(function (a) { return a.id === UID; })[0];
      if (!mineAcct) return json({ error: "Sign in first." }, 401);
      var shown = function (a) {
        return { user_id: UID, email: a.email || "", phone: a.phone || "",
                 display_name: a.display_name || "" };
      };
      if (method !== "POST") return json(shown(mineAcct));
      var upd = {};
      Object.keys(mineAcct).forEach(function (k) { if (k !== "id") upd[k] = mineAcct[k]; });
      if (body.phone !== undefined && body.phone !== null) upd.phone = String(body.phone).trim();
      if (body.display_name !== undefined && body.display_name !== null) {
        upd.display_name = String(body.display_name).trim().slice(0, 60);
      }
      return put("accounts", UID, upd).then(function () { paint(); return json(shown(upd)); });
    }
    if (path === "/api/auth/logout") {
      var gone = TOKEN;
      EMAIL = "";
      try { localStorage.removeItem("fam_live_session"); } catch (e) {}
      return mint(null).then(function () {
        if (gone) del("sessions", gone);
        paint();
        return json({ ok: true });
      });
    }
    if (path === "/api/auth/password") return json({ ok: true });
    // The two doors (§735): the invite door's sample inviter.
    if (path === "/api/invite") return json({ code: "PREVIEW1", link: location.href.split("?")[0] + "?invite=PREVIEW1" });
    // An invite by name (§1008): the link is this page's; the envelope and
    // the landing page are the server's own and are not in a preview.
    if (path === "/api/invite/named") return json({ token: "PREVIEW1", first_name: (body && body.first_name) || "TJ",
      link: location.href.split("?")[0] + "?invite=PREVIEW1" });
    if (path.indexOf("/api/invite/named/") === 0) return json({ ok: true });
    if (path.indexOf("/api/invite/") === 0) {
      return json({ name: "Sarah Lin", handle: "sarah", avatar: "", code: path.slice(12),
                    topics: ["Wine country", "Personal Finance", "San Diego Padres"] });
    }
    if (path === "/api/follow/popular") return json({ topics: [] });
    // Forgot password (§244). This prototype sends no mail and stores no
    // credential, so any six digits are the code for a known address.
    if (path === "/api/auth/reset") return json({ available: true, reason: "" });
    if (path === "/api/auth/reset/start") {
      return json({ ok: true, message: "If that address has a FAM account, a 6-digit code is on its way. It works for 15 minutes." });
    }
    if (path === "/api/auth/reset/finish") {
      var e3 = String(body.email || "").trim().toLowerCase();
      var racct = rows("accounts").filter(function (a) { return a.email === e3; })[0];
      if (!racct || !/^\d{6}$/.test(String(body.code || ""))) {
        return json({ error: "That code is wrong or has expired. Ask for a new one." }, 400);
      }
      var old3 = TOKEN;
      return mint(racct.id).then(function () {
        if (old3) del("sessions", old3);
        EMAIL = racct.email; paint();
        return json({ user_id: UID, email: EMAIL, authenticated: true });
      });
    }

    // ---- the surfaces
    if (path === "/api/myfam") return json(myfamBody(qs.get("rails")));
    if (path === "/api/profile") return json(profileBody());
    if (path === "/api/profile/stats") return json(statsBody(qs.get("period")));
    // The rails screen's face row (§195): nobody else is in this database.
    // Your own face leads it (§297), with the (+) to your story.
    if (path === "/api/circle") {
      if (!EMAIL) return json({ circle: [] });
      var meRow = rows("people").filter(function (p) { return p.id === UID; })[0] || {};
      return json({ circle: [], me: { name: meRow.name || "", handle: meRow.handle || "",
                                      avatar: meRow.avatar || "", stories: myStoryItems() } });
    }
    // A story with no episode (§297): words on a background, and stickers,
    // clamped as `social.clean_note_style` clamps them.
    if (path === "/api/story/note" && method === "POST") {
      if (!EMAIL) return json({ detail: "You need an account for this." }, 401);
      var BGS = ["ink", "copper", "sunset", "ocean", "forest", "berry", "dusk", "cream", "night", "candy"];
      var nst = body.style || {};
      var ntext = String(body.text || "").replace(/\s+/g, " ").trim().slice(0, 280);
      var nstk = (nst.stickers || []).slice(0, 12);
      if (!ntext && !nstk.length) return json({ detail: "Write something, or add a sticker." }, 400);
      var nid = rid();
      var nrow = { user_id: UID, text: ntext, at: now(),
                   style: { bg: BGS.indexOf(nst.bg) >= 0 ? nst.bg : "ink", font: nst.font || "strong",
                            size: Math.max(14, Math.min(48, Number(nst.size) || 24)),
                            cx: Number(nst.cx) || 0.5, cy: Number(nst.cy) || 0.5, stickers: nstk } };
      return put("notes", nid, nrow).then(function () {
        paint();
        return json({ id: nid, kind: "note", text: ntext, style: nrow.style, at: nrow.at });
      });
    }
    var unnote = /^\/api\/story\/note\/(.+)$/.exec(path);
    if (unnote && method === "DELETE") {
      var mineN = rows("notes").filter(function (n) {
        return n.user_id === UID && String(n.id) === decodeURIComponent(unnote[1]); })[0];
      if (!mineN) return json({ ok: false });
      return del("notes", mineN.id).then(function () { paint(); return json({ ok: true }); });
    }
    // Nothing for a guest, and resume positions from this page's own memory
    // for an account - the server keeps them per account (§127), and a
    // preview with no second device has nothing to gain from a table.
    if (path === "/api/progress") {
      if (!EMAIL) return json({ ok: true, remembered: false });
      var pq = String(body.query || ""), pm = Number(body.minutes || 0);
      var ps = Number(body.seconds || 0);
      var tnow = now();
      if (LISTEN.query === pq && LISTEN.at) {
        var credit = Math.max(0, Math.min(ps - LISTEN.pos, (tnow - LISTEN.at) * 2, 120));
        if (credit > 0 && !LISTEN.since) LISTEN.since = tnow;
        LISTEN.seconds += credit;
      }
      LISTEN.query = pq; LISTEN.pos = ps; LISTEN.at = tnow;
      // Kept until 85% heard (§997): the history carries on from it.
      var whole = Number(body.duration || 0) || pm * 60;
      var keep = ps >= 20 && ps <= pm * 60 - 30;
      // Begun in Explore: listed only while it is unfinished (§1003).
      for (var hx = PREVIEW_HISTORY.length - 1; hx >= 0; hx--)
        if (PREVIEW_HISTORY[hx].surface === "explore" && PREVIEW_HISTORY[hx].query === pq) PREVIEW_HISTORY.splice(hx, 1);
      if (ps >= 20 && ps < whole * 0.85 && !PREVIEW_HISTORY.some(function (h) { return h.query === pq && h.minutes === pm; }))
        PREVIEW_HISTORY.unshift({ query: pq, minutes: pm, surface: "explore", title: String(body.title || ""),
                                  context: String(body.context || ""), at: tnow, episode: String(body.episode || "") });
      PREVIEW_HISTORY.forEach(function (h) {
        if (h.query === pq && h.minutes === pm && h.context === String(body.context || "")) {
          h.seconds = ps >= 20 && ps < whole * 0.85 ? ps : 0; h.duration = Number(body.duration || 0);
        }
      });
      return json({ ok: true, remembered: true, resumable: keep });
    }
    if (path === "/api/messages/typing") return json({ ok: true });
    if (path === "/api/explore") return json(exploreBody(Number(qs.get("limit") || 30)));

    // ---- a vibe as a post (§547). This database has one listener, so the
    // posts are your own; likes are `vibe_likes` and replies are `comments`
    // filed under the vibe (`echo_id`), shared with everyone who opens the
    // page, as the server shares them with everyone who may see the vibe.
    if (path === "/api/vibe/posts") {
      if (String(qs.get("handle") || "").trim()) {
        return json({ error: "There is nobody else in this preview's database." }, 404);
      }
      var me = rows("people").filter(function (x) { return x.id === UID; })[0] || {};
      var mine = rows("echoes").filter(function (e) { return e.user_id === UID; })
        .sort(function (a, b) { return b.at - a.at; });
      return json({ person: { name: me.name || "", handle: me.handle || "", avatar: me.avatar || "",
                              explicit: false },
                    mine: true, more: false,
                    posts: mine.map(function (e) {
        var likes = rows("vibe_likes").filter(function (l) { return l.echo_id === e.id; });
        var thread = vibeRepliesBody(e.id);
        return { id: e.id, query: e.query, title: e.title || "", minutes: e.minutes || 3,
                 at: e.at, caption: e.caption || "",
                 line: e.line ? { text: e.line, at: e.line_at >= 0 ? e.line_at : null } : null,
                 likes: likes.length,
                 liked: likes.some(function (l) { return l.user_id === UID; }),
                 replies: rows("comments").filter(function (c) { return c.echo_id === e.id; }).length,
                 top_reply: thread[0] || null, heard: { count: 0, faces: [] },
                 thumb: previewPicture(e.query + " " + (e.title || "")), topic: "" };
      }) });
    }
    var vpLike = /^\/api\/vibe\/([^\/]+)\/like$/.exec(path);
    if (vpLike) {
      if (!EMAIL) return json({ detail: ACCOUNT_REQUIRED }, 401);
      var vpId = decodeURIComponent(vpLike[1]), vpDoc = UID + "_" + vpId;
      var vpJob = body.on === false ? del("vibe_likes", vpDoc)
        : put("vibe_likes", vpDoc, { user_id: UID, echo_id: vpId, at: now() });
      return vpJob.then(function () {
        return json({ id: vpId, liked: body.on !== false,
                      likes: rows("vibe_likes").filter(function (l) { return l.echo_id === vpId; }).length });
      });
    }
    var vrLike = /^\/api\/vibe\/replies\/(\d+)\/like$/.exec(path);
    if (vrLike) {
      if (!EMAIL) return json({ detail: ACCOUNT_REQUIRED }, 401);
      var vrl = Number(vrLike[1]), vrlDoc = UID + "_" + vrl;
      var vrlJob = body.on === false ? del("comment_likes", vrlDoc)
        : put("comment_likes", vrlDoc, { user_id: UID, comment_id: vrl, at: now() });
      return vrlJob.then(function () {
        return json({ id: vrl, likes: likesOf(vrl), liked: body.on !== false });
      });
    }
    var vrDel = /^\/api\/vibe\/replies\/(\d+)$/.exec(path);
    if (vrDel && method === "DELETE") {
      var vrdId = Number(vrDel[1]);
      var vrdRow = rows("comments").filter(function (c) { return c.cid === vrdId && c.echo_id; })[0];
      var vrdPost = vrdRow && rows("echoes").some(function (e) {
        return e.id === vrdRow.echo_id && e.user_id === UID; });
      if (!vrdRow || (vrdRow.user_id !== UID && !vrdPost)) return json({ ok: false });
      var vrdJobs = [];
      rows("comments").forEach(function (c) {
        if (c.cid === vrdId || c.parent_id === vrdId) {
          rows("comment_likes").forEach(function (l) {
            if (l.comment_id === c.cid) vrdJobs.push(del("comment_likes", l.id)); });
          vrdJobs.push(del("comments", c.id));
        }
      });
      return Promise.all(vrdJobs).then(function () { return json({ ok: true }); });
    }
    var vpRep = /^\/api\/vibe\/([^\/]+)\/replies$/.exec(path);
    if (vpRep && method === "GET") {
      var vrId = decodeURIComponent(vpRep[1]);
      return json({ replies: vibeRepliesBody(vrId),
                    count: rows("comments").filter(function (c) { return c.echo_id === vrId; }).length,
                    mine: rows("echoes").some(function (e) { return e.id === vrId && e.user_id === UID; }) });
    }
    if (vpRep && method === "POST") {
      if (!EMAIL) return json({ detail: ACCOUNT_REQUIRED }, 401);
      var vrText = String(body.text || "").replace(/\s+/g, " ").trim().slice(0, 500);
      if (!vrText) return json({ detail: "Write something first." }, 400);
      var vrEcho = decodeURIComponent(vpRep[1]);
      var vrHost = body.parent_id ? rows("comments").filter(function (c) {
        return c.cid === Number(body.parent_id) && c.echo_id === vrEcho; })[0] : null;
      var vrCid = Math.floor(Date.now() * 100 + Math.random() * 100);
      var vrRow = { cid: vrCid, user_id: UID, query: "", minutes: 0, echo_id: vrEcho,
                    parent_id: vrHost ? (vrHost.parent_id || vrHost.cid) : 0, text: vrText, at: now() };
      return put("comments", String(vrCid), vrRow).then(function () { return json(commentDict(vrRow)); });
    }
    // ---- comments on an episode (10.5 #8), in the artifact db so every
    // viewer of this page reads one thread per episode, as `social.comments`
    // gives everyone who hears it. Reading is open; writing and liking take
    // an account; only the author deletes.
    if (path === "/api/comments" && method === "GET") {
      var cq = qs.get("q") || "", cm = Number(qs.get("minutes") || 3);
      var tops = commentsBody(cq, cm);
      return json({ comments: tops, count: commentRows(cq, cm).length });
    }
    if (path === "/api/comments" && method === "POST") {
      if (!EMAIL) return json({ detail: ACCOUNT_REQUIRED }, 401);
      var text = String(body.text || "").replace(/\s+/g, " ").trim().slice(0, 500);
      if (!text) return json({ detail: "Write something first." }, 400);
      var parent = 0;
      if (body.parent_id) {
        var host = rows("comments").filter(function (c) { return c.cid === Number(body.parent_id); })[0];
        if (!host || host.query !== body.query || host.minutes !== Number(body.minutes)) {
          return json({ detail: "That comment is not here any more." }, 400);
        }
        parent = host.parent_id || host.cid;
      }
      // Numbers, as the server's are: the page writes them into onclick.
      var cid = Math.floor(Date.now() * 100 + Math.random() * 100);
      var row = { cid: cid, user_id: UID, query: String(body.query || ""),
                  minutes: Number(body.minutes || 3), parent_id: parent, text: text, at: now() };
      return put("comments", String(cid), row).then(function () {
        return json(commentDict(row));
      });
    }
    var likeM = /^\/api\/comments\/(\d+)\/like$/.exec(path);
    if (likeM) {
      if (!EMAIL) return json({ detail: ACCOUNT_REQUIRED }, 401);
      var lid = Number(likeM[1]), likeDoc = UID + "_" + lid;
      var job = body.on === false ? del("comment_likes", likeDoc)
        : put("comment_likes", likeDoc, { user_id: UID, comment_id: lid, at: now() });
      return job.then(function () {
        return json({ id: lid, likes: likesOf(lid), liked: body.on !== false });
      });
    }
    var delM = /^\/api\/comments\/(\d+)$/.exec(path);
    if (delM && method === "DELETE") {
      var did = Number(delM[1]);
      var own = rows("comments").filter(function (c) { return c.cid === did; })[0];
      if (!own || own.user_id !== UID) return json({ ok: false });
      var gone = rows("comments").filter(function (c) { return c.cid === did || c.parent_id === did; });
      var jobs = [];
      gone.forEach(function (c) {
        rows("comment_likes").forEach(function (l) {
          if (l.comment_id === c.cid) jobs.push(del("comment_likes", l.id));
        });
        jobs.push(del("comments", c.id));
      });
      return Promise.all(jobs).then(function () { return json({ ok: true }); });
    }

    // The picture behind the reel and the player (`/api/episode/card`). The
    // server picks an approved photo; this page has none, so it draws the
    // tile's own line art for the words, which is what a tile without a
    // photo shows.
    if (path === "/api/episode/card") {
      return json({ thumb: previewPicture((qs.get("q") || "") + " " + (qs.get("title") || "")),
                    fallback: false, searcher: "",
                    logos: previewLogos((qs.get("q") || "") + " " + (qs.get("title") || "")) });
    }
    if (path === "/api/myfam/catalog") return json(catalogBody());
    if (path === "/api/myfam/search") return json(myfamSearchBody(qs.get("q") || ""));
    // The search box's trending searches (10.1 #3): searched episodes still
    // current, most played first, one per question - as the server reads them.
    if (path === "/api/searches/trending") {
      var seenQ = {};
      return json({ searches: rows("scripts")
        .filter(function (s) { return s.expires > now() && s.origin === "search"
                                      && (!s.current_until || s.current_until > now()); })
        .sort(function (a, b) { return (b.hits || 0) - (a.hits || 0); })
        .filter(function (s) {
          var k = String(s.query).toLowerCase().trim();
          if (!k || seenQ[k]) return false;
          seenQ[k] = true; return true;
        })
        .slice(0, 8)
        .map(function (s) { return { query: s.query, title: s.title || "",
                                     spelled: s.query, minutes: s.minutes }; }) });
    }
    if (path === "/api/interest") {
      return json(interestBody(qs.get("id") || "", qs.get("label") || "",
                               qs.get("filter") || "latest",
                               Number(qs.get("offset") || 0), Number(qs.get("limit") || 6)));
    }
    if (path === "/api/next") {
      var t = threads()[0];
      // The title comes from the fixtures for the same reason the transcript
      // does: it is written by the model on a trailing marker line, and a
      // published page has no Claude and no cache to read one back out of.
      // It is here at all so the swap the player does a few seconds in is
      // visible on a phone rather than only in the code.
      return json({ thread: t ? t.thread : "",
                    title: (FIXTURES["/api/next"] || {}).title || "",
                    title_final: true,
                    summary: (FIXTURES["/api/next"] || {}).summary || "" });
    }

    // Consent, reporting and blocking (consent.py, moderation.py): the
    // answers are kept for as long as the page is open.
    if (path === "/api/consent" && method === "POST") {
      var cAsk = body || {};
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
        var svOk = !!EMAIL && (!navigator.webdriver || window.FAM_PREVIEW_SURVEYS)
          && !(svWant === "day3" && window.__famSurveyOpened);
        if (svOk && svWant === "day3") window.__famSurveyOpened = true;
        return json({ survey: svOk ? FIXTURES["/api/surveys"].surveys.filter(function (x) {
          return x.id === svWant; })[0] : null });
      }
      if (path === "/api/surveys/answer") {
        if (!svBody.answers || !Object.keys(svBody.answers).length)
          return json({ error: "Pick at least one answer, or tap Not now." }, 400);
        var svId = rid();
        return put("surveys", svId, {
          user_id: UID, survey: svBody.survey, answers: svBody.answers,
          episode: svBody.episode || null, created: now()
        }).then(function () { paint(); return json({ ok: true, id: svId }); });
      }
      return json({ ok: true });
    }
    if (path === "/api/report" && method === "POST") {
      return json({ ok: true, id: "preview", hidden: true,
                    message: "Thanks for telling us. We review every report within "
                             + FIXTURES["/api/report"].review_hours + " hours." });
    }
    if (path === "/api/block") {
      var bAsk = method === "POST" ? (body || {}).handle : qs.get("handle");
      var bList = FIXTURES["/api/blocks"].people;
      if (method === "POST") {
        if (bAsk && !bList.some(function (p) { return p.handle === bAsk; }))
          bList.unshift({ name: "", handle: bAsk, avatar: "" });
        return json({ ok: true, blocked: true });
      }
      FIXTURES["/api/blocks"].people = bList.filter(function (p) { return p.handle !== bAsk; });
      return json({ ok: true, blocked: false });
    }
    // Instant feedback (feedback.py): the button under the phone. Kept in the
    // artifact db, so the panel's `feedback` tab is this demo's inbox and a
    // report can be resolved there, as /admin does on the server.
    if (path === "/api/feedback") {
      var fbText = String(body.text || "").trim();
      if (!fbText) return json({ error: "Say what went wrong - the report is empty." }, 400);
      if (fbText.length > 4000) return json({ error: "That is longer than a report can be (4000 characters). Trim it and send it again." }, 400);
      var fbId = rid();
      // Typed on the audio player: keep the episode's title, sources and
      // transcript beside the report, as feedback.episode_snapshot does.
      // Here they are the fixtures the player itself was shown.
      var fbEp = null;
      if (body.episode && body.episode.q) {
        var src = FIXTURES["/api/sources"] || {};
        var tr = FIXTURES["/api/transcript"] || {};
        fbEp = {
          query: String(body.episode.q), minutes: body.episode.minutes || 0,
          title: body.episode.title || (FIXTURES["/api/next"] || {}).title || "",
          // The picture the player showed (10.10 #3): this page's own line
          // art, or one of the server's thumbnails - nothing else is kept.
          thumb: /^(data:image\/|\/api\/thumb\/)/.test(String(body.episode.thumb || ""))
            ? String(body.episode.thumb) : "",
          sources: (src.items || []).map(function (x) {
            return { label: x.label || "", title: x.title || "", at: x.at || "",
                     tier: x.tier || "", kind: x.kind || "", url: x.url || "" };
          }),
          transcript: (tr.sentences || []).slice(), transcript_cut: false
        };
      }
      return put("feedback", fbId, {
        user_id: EMAIL ? UID : "", text: fbText, screen: body.screen || "",
        build: body.build || "", page: body.page || "", viewport: body.viewport || "",
        created: now(), resolved_at: 0, state: "open", episode: fbEp
      }).then(function () { paint(); return json({ ok: true, id: fbId }); });
    }

    if (path === "/api/event") {
      if (!EMAIL) return json({ ok: true, remembered: false });
      var tags = body.topic_id && BY_ID[body.topic_id]
        ? (BY_ID[body.topic_id].tags || []).join(",") : "";
      return addDoc("events", {
        user_id: UID, kind: body.kind, topic_id: body.topic_id || "",
        text: body.text || "", tags: tags, at: now(), thread: body.thread || "",
        section: "", algo: ""
      }).then(function () { paint(); return json({ ok: true }); });
    }

    if (path === "/api/me") {
      var nm = String(body.name || "").trim().slice(0, 40);
      var hd = String(body.handle || "").trim().replace(/^@/, "").toLowerCase().slice(0, 24);
      if (!nm) return json({ error: "Give yourself a name." }, 400);
      if (!/^[a-z0-9_.]{2,24}$/.test(hd)) return json({ error: "A handle is 2-24 letters, numbers, dots or underscores." }, 400);
      if (rows("people").some(function (p) { return p.handle === hd && p.id !== UID; })) {
        return json({ error: "@" + hd + " is taken." }, 400);
      }
      var was = rows("people").filter(function (p) { return p.id === UID; })[0] || {};
      // `undefined` leaves the picture alone, "" removes it - the same two
      // requests the real endpoint distinguishes, because a client that does
      // not know about pictures must not delete one by renaming.
      var pic = (body.avatar === undefined || body.avatar === null)
        ? (was.avatar || "") : String(body.avatar);
      if (pic && pic.slice(0, 11) !== "data:image/") {
        return json({ error: "A profile picture has to be an image from your device." }, 400);
      }
      return put("people", UID, {
        name: nm, handle: hd, avatar: pic,
        joined: was.joined || now(), last_seen: now()
      }).then(function () { paint(); return json({ user_id: UID, name: nm,
                                                   handle: hd, avatar: pic }); });
    }

    if (path === "/api/echo" && method === "DELETE") {
      var q = qs.get("q") || "", mins = Number(qs.get("minutes") || 3);
      var found = rows("echoes").filter(function (e) {
        return e.user_id === UID && e.query === q && e.minutes === mins;
      })[0];
      if (found) {
        // A vibe deleted takes its post's likes and replies (§547).
        var postJobs = [del("echoes", found.id)];
        rows("vibe_likes").forEach(function (l) {
          if (l.echo_id === found.id) postJobs.push(del("vibe_likes", l.id)); });
        rows("comments").forEach(function (c) {
          if (c.echo_id === found.id) postJobs.push(del("comments", c.id)); });
        return Promise.all(postJobs).then(function () { paint(); return json({ ok: true }); });
      }
      return json({ ok: false });
    }
    if (path === "/api/echo") {
      var already = rows("echoes").filter(function (e) {
        return e.user_id === UID && e.query === body.query && e.minutes === body.minutes;
      })[0];
      var id = already ? already.id : rid();
      return put("echoes", id, {
        user_id: UID, query: body.query, title: body.title || "",
        minutes: body.minutes || 3, thread: body.thread || "", at: now(),
        // The line said with it (10.5 #9), cut and replaced as the server does.
        caption: String(body.caption || "").replace(/\s+/g, " ").trim().slice(0, 150),
        // Its story layout and who it is for (10.6 #2). Nobody else is in
        // this database, so nobody can be tagged and the tags are dropped,
        // as the server drops a handle outside the graph.
        style: body.style || {}, audience: body.audience === "close" ? "close" : "",
        unstoried: false,
        // The line (§547): kept when none is sent, as the server keeps it.
        line: body.line != null ? String(body.line).replace(/\s+/g, " ").trim().slice(0, 300)
                                : (already && already.line) || "",
        line_at: body.line != null ? (body.line && body.line_at >= 0 ? Number(body.line_at) : -1)
                                   : (already && already.line_at != null ? already.line_at : -1)
      }).then(function () { paint(); return json({ id: id, query: body.query, at: now() }); });
    }
    // Taking one of your vibes off your story (10.6 #1): it stays a vibe.
    var unstory = /^\/api\/vibe\/story\/(.+)$/.exec(path);
    if (unstory && method === "DELETE") {
      var mineE = rows("echoes").filter(function (e) {
        return e.user_id === UID && String(e.id) === decodeURIComponent(unstory[1]); })[0];
      if (!mineE) return json({ ok: false });
      var kept = {};
      for (var ek in mineE) if (ek !== "id") kept[ek] = mineE[ek];
      kept.unstoried = true;
      return put("echoes", mineE.id, kept).then(function () { paint(); return json({ ok: true }); });
    }
    // Close friends (10.6 #2): nobody else is here to pick.
    if (path === "/api/close-friends") {
      if (!EMAIL) return json({ error: "You need an account for this." }, 401);
      if (method === "POST") return json({ detail: "Pick somebody you follow." }, 404);
      return json({ people: [], count: 0 });
    }
    // Group chats (10.6 #4): a group needs two other people, and this
    // database has none - said, not faked.
    if (path === "/api/messages/groups") {
      if (!EMAIL) return json({ error: "You need an account for this." }, 401);
      return json({ detail: "You can start a group with people you follow." }, 400);
    }

    // `/api/vibe` is `/api/echo` under the product's name - one store, two
    // paths, exactly as the server does it.
    if (path === "/api/vibe") return handle("/api/echo", method, qs, body);
    if (path === "/api/vibes") {
      var mine = rows("echoes").filter(function (e) { return e.user_id === UID; })
        .sort(function (a, b) { return b.at - a.at; });
      var who = rows("people").filter(function (p) { return p.id === UID; })[0] || {};
      var vfiles = window.__famVibeFiles || {};
      return json({ count: mine.length, folders: window.__famVibeFolders || [],
                    vibes: mine.map(function (e) {
        return { id: e.id, query: e.query, title: e.title, minutes: e.minutes,
                 thread: e.thread || "", at: e.at, caption: e.caption || "",
                 by: who.name || "", handle: who.handle || "",
                 folder_id: vfiles[e.query + "|" + (e.minutes || 0)] || "" };
      }) });
    }

    // ---- the follow graph and messages
    //
    // This database has exactly one listener in it - itself - so every one of
    // these is honestly empty rather than seeded with people who do not
    // exist. An empty friends list is a fact about this deployment; three
    // invented contacts would be a claim about the world.
    //
    // It is also why an Explore card here never carries `vibed_by`: that tag
    // needs a *friend* who both generated the episode and vibed it, and there
    // is nobody here to be one. The fixture build shows it instead.

    // ---- §142: listening history, autocorrect, delete chat, one-time follows
    //
    // History is kept in this page's memory, the shape `/api/history` answers
    // with and the same rules: two weeks, newest first, one row per episode
    // per surface, and Explore refused.
    if (path === "/api/history" && method === "POST") {
      var hb = body;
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
      var sb = body;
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
      if (!EMAIL) return json({ error: "You need an account for this." }, 401);
      if (body.user_id) ANNOUNCED[body.user_id] = true;
      return json({ ok: true });
    }
    if (path === "/api/messages/thread" && method === "DELETE") {
      if (!EMAIL) return json({ error: "You need an account for this." }, 401);
      delete THREADS[qs.get("with") || ""];
      return json({ ok: true, unread: 0 });
    }
    if (path === "/api/friends") {
      return json({ following: [], followers: [], friends: [],
                    new_followers: [], announce: [], requests: [], requested: [],
                    counts: { following: 0, followers: 0, friends: 0 } });
    }
    if (path === "/api/friends/seen") return json({ ok: true });
    if (path === "/api/person") {
      return json({ error: "There is nobody else in this preview's database." }, 404);
    }
    if (path === "/api/people") return json({ people: [] });
    // Where you are, one box (§704): a few places, so the list can be seen.
    if (path === "/api/places/suggest") {
      const typed = (qs.get("q") || "").trim().toLowerCase();
      const known = [["Huntington Beach", "California", "United States"],
                     ["Huntington", "West Virginia", "United States"],
                     ["Huntington", "New York", "United States"],
                     ["Huntsville", "Alabama", "United States"],
                     ["Houston", "Texas", "United States"],
                     ["New York", "New York", "United States"],
                     ["Los Angeles", "California", "United States"],
                     ["Chicago", "Illinois", "United States"],
                     ["London", "England", "United Kingdom"],
                     ["Toronto", "Ontario", "Canada"]];
      return json({ places: typed.length < 2 ? [] : known
        .filter(p => p[0].toLowerCase().startsWith(typed.split(",")[0].trim()))
        .slice(0, 6)
        .map(p => ({ city: p[0], region: p[1], country: p[2], label: p.join(", ") })) });
    }
    if (path === "/api/friends/follow") {
      return json({ error: "There is nobody else in this preview's database." }, 404);
    }
    // ---- conversations
    //
    // This database has one listener in it, so there is genuinely nobody to
    // talk to - and that is what the inbox says. What is *not* honest is
    // refusing to send: the thing worth driving here is the conversation
    // updating itself (§107), and a shim that 404s every send would report a
    // working chat as broken and a broken one as working, because neither
    // ever draws a message.
    //
    // So a thread is kept in memory for the life of the page, with the same
    // `since`/`head` contract the server answers. Nothing is written to the
    // artifact db: a conversation with yourself is not this store's business,
    // and the panel beside the page would show it as data somebody has.
    if (path === "/api/messages" && method === "GET") {
      var open = Object.keys(THREADS).filter(function (k) {
        return THREADS[k].length; });
      return json({
        threads: open.map(function (k) {
          return { thread: k, with: k, name: "Someone", handle: "",
                   last: THREADS[k][THREADS[k].length - 1], unread: 0 };
        }),
        unread: 0
      });
    }
    if (path === "/api/messages/thread") {
      var withId = qs.get("with") || "";
      var since = Number(qs.get("since") || 0);
      var all = THREADS[withId] || [];
      var head = all.length ? all[all.length - 1].id : since;
      // Who they are, as the server says (`messages_thread`): from the
      // preview's people, or left out so the chat keeps the name and handle
      // it was opened with - a made-up "Someone" with no handle took the
      // Report and Block rows off its menu (§222).
      var withWho = ownerOf(withId);
      return json({
        with: withWho.handle ? { user_id: withId, name: withWho.name || withWho.handle,
                                 handle: withWho.handle, avatar: "" } : null,
        messages: since ? all.filter(function (m) { return m.id > since; })
                        : all.slice(),
        partial: !!since, head: head
      });
    }
    if (path === "/api/messages" && method === "POST") {
      var to = body.to || "";
      if (!to) return json({ error: "There is nobody to send that to." }, 400);
      if (!THREADS[to]) THREADS[to] = [];
      var written = {
        id: NEXT_MSG_ID++, thread: to, mine: true,
        kind: body.query ? "episode" : "text", text: body.text || "",
        query: body.query || "", minutes: body.minutes || 3,
        title: body.title || "", at: now(),
        topic: body.query ? topicLabel(body.query, body.title) : ""
      };
      THREADS[to].push(written);
      // The written row: the sender draws their message immediately and swaps
      // this in for it, because it carries the id the poll de-duplicates on.
      return json({ ok: true, message: written });
    }
    // The drop-down's poll. Nothing arrives on its own - there is no second
    // listener here - so this reports silence, which is the honest answer and
    // the one the banner has to survive. `famPreviewNotify` makes something
    // arrive, and is how the smoke check drives the poll rather than the
    // banner: calling the banner directly would pass with the poll unplugged.
    if (path === "/api/notifications") {
      if (qs.get("bootstrap")) {
        return json({ messages: [], follows: [], head: NOTIFY.head, unread: 0 });
      }
      var pending = NOTIFY.pending.splice(0, NOTIFY.pending.length);
      pending.forEach(function (m) {
        NOTIFY.head = Math.max(NOTIFY.head, m.id || 0); });
      return json({ messages: pending,
                    // Never somebody already announced (§142).
                    follows: NOTIFY.follows.splice(0, NOTIFY.follows.length)
                      .filter(function (p) { return !ANNOUNCED[p.user_id]; }),
                    head: NOTIFY.head, unread: 0 });
    }

    // ---- "View more": one rail, at full length
    if (path === "/api/myfam/section" && !EMAIL) {
      var guestSect = FIXTURES["/api/myfam/section:guest:" + (qs.get("key") || "")];
      return guestSect ? json(pageSection(JSON.parse(JSON.stringify(guestSect)), qs))
                       : json({ error: "No such section." }, 404);
    }
    if (path === "/api/myfam/section") {
      var wantKey = qs.get("key") || "most_played";
      var sect = myfamBody().sections.filter(function (x) {
        return x.key === wantKey; })[0];
      if (!sect) return json({ error: "No such section." }, 404);
      var taken = {};
      sect.topics.forEach(function (x) { taken[x.id] = true; });
      var mins = Number(qs.get("minutes") || 3);
      // Genuinely cached, from this database's own script table - which is
      // the point of the live preview: the badge means something here.
      // Only Made for you tops up from the bank; the crowd rails and What you
      // missed hold cached episodes and nothing else.
      var more = wantKey === "from_history"
        ? BANK.filter(function (x) { return !taken[x.id]; }) : [];
      var all = sect.topics.concat(more)
        .map(function (x) {
          var copy = {}; for (var k in x) copy[k] = x[k];
          copy.cached = rows("scripts").some(function (row) {
            return row.query === x.query && row.minutes === mins
                && row.expires > now();
          });
          return copy;
        });
      all.sort(function (a, b) { return (a.cached === b.cached) ? 0 : (a.cached ? -1 : 1); });
      return json(pageSection({ key: wantKey, title: sect.title, topics: all,
                    ready: all.filter(function (x) { return x.cached; }).length,
                    minutes: mins, empty_reason: "", personalised: true,
                    // `build_section` carries this for the same reason the
                    // feed does: the rail and the screen it opens are one
                    // ranking, so they must agree about whose it is.
                    taste_source: myfamBody().taste_source,
                    algo: "live" }, qs));
    }

    // The bank, in this listener's taste order when the picker asks for it.
    // `ranked=1` is what makes the mix picker's "Suggested for you" heading
    // true; without it the heading said that over the bank in `topic.id`
    // order. A sort and never a filter: the whole bank comes back either way.
    if (path === "/api/topics") {
      if (qs.get("ranked") !== "1") return json(FIXTURES["/api/topics"]);
      var bankProfile = taste(UID, myPrefs().interests);
      if (!Object.keys(bankProfile).length) {
        return json({ topics: FIXTURES["/api/topics"].topics,
                      personalised: false });
      }
      var ordered = BANK.slice().sort(function (a, b) {
        var d = affinity(b, bankProfile) - affinity(a, bankProfile);
        return d || (a.id < b.id ? -1 : 1);
      });
      return json({ topics: ordered, personalised: true });
    }

    // ---- preferences and what plays next
    if (path === "/api/preferences" && method === "GET") {
      var stored = myPrefs();
      var mineNow = myFacets();
      return json({
        // The six the picker draws, most played across this store first -
        // `topics.popular_facets` in the browser, over the same event rows.
        // Six of eight: the picker narrows, the vocabulary does not, which is
        // why `interests_all` is here beside it.
        interests_available: popularFacets().map(function (g) {
          return { id: g, label: TAG_LABELS[g], short: TAG_SHORT[g] };
        }),
        interests_all: Object.keys(TAG_LABELS).map(function (g) {
          return { id: g, label: TAG_LABELS[g] };
        }),
        interests_source: facetPlayCounted ? "played" : "default",
        interests_yours: mineNow.ids.map(function (g) {
          return { id: g, label: TAG_LABELS[g], short: TAG_SHORT[g] };
        }),
        interests_yours_source: mineNow.source,
        catalogue: CATALOGUE,
        tag_parent: TAG_PARENT,
        tag_labels: TAG_LABELS,
        languages: LANGUAGES,
        language_active: false,
        account: !!EMAIL, saved: !!EMAIL,
        account_required: ACCOUNT_REQUIRED,
        interests: EMAIL ? stored.interests : [],
        hidden_interests: EMAIL ? stored.hidden_interests : [],
        public_interests: EMAIL
          ? stored.interests.filter(function (g) {
              return stored.hidden_interests.indexOf(g) === -1; })
          : [],
        language: EMAIL ? stored.language : "en",
        weekly_recap: stored.weekly_recap, recap_week: stored.recap_week,
        topics: EMAIL ? stored.topics : [],
        topics_chosen: chosenTopicsBody(EMAIL ? stored.topics : []),
        intro_done: EMAIL ? stored.intro_done : false,
        // Where they say they are. `label` is derived here rather than stored
        // for the same reason `preferences.Location.label` is a property: two
        // places writing it is two places that can disagree about the commas.
        location: locationBody(EMAIL ? stored : null)
      });
    }
    // Following one more topic from inside the app (§696) is a save of the
    // chosen topics with one added.
    if (path === "/api/follow" && method === "POST") {
      if (!EMAIL) return json({ error: ACCOUNT_REQUIRED }, 401);
      body = { topics: (myPrefs().topics || []).concat([String(body.topic || "")]) };
      path = "/api/preferences";
      // Answered as `/api/follow` answers, not as a preferences save does:
      // the app reads `following` before it says so (§697). The fixture
      // left it out, so the card said the list was full (§699).
      var followOne = true;
    }
    // Unfollowing (§731) is a save of the chosen topics with that one gone.
    if (path === "/api/follow/remove" && method === "POST") {
      if (!EMAIL) return json({ error: ACCOUNT_REQUIRED }, 401);
      var goneKey = String(body.topic || "").toLowerCase().replace(/\s+/g, " ").trim();
      body = { topics: (myPrefs().topics || []).filter(function (t) {
        return String(t).toLowerCase().replace(/\s+/g, " ").trim() !== goneKey; }) };
      path = "/api/preferences";
      var unfollowOne = true;
    }
    var init = { body: JSON.stringify(body) };
__FOLLOW_JS__
    if (path === "/api/preferences" && method === "POST") {
      if (!EMAIL) return json({ error: ACCOUNT_REQUIRED }, 401);
      var was = myPrefs();
      var chosen = (body.interests !== undefined && body.interests !== null)
        ? body.interests.filter(function (g) { return TAG_LABELS[g]; })
        : was.interests;
      var hidden = (body.hidden_interests !== undefined
                    && body.hidden_interests !== null)
        ? body.hidden_interests.filter(function (g) { return TAG_LABELS[g]; })
        : was.hidden_interests;
      // Not filtered against the catalogue, which is the point of item 13:
      // a listener may type a subject that is not on the list, and refusing
      // it is the app telling them their interest is invalid. Emptied and
      // de-duplicated the way `preferences.clean_topics` does.
      var subjects = (body.topics !== undefined && body.topics !== null)
        ? body.topics.map(function (t) { return String(t || "").trim(); })
            .filter(Boolean)
        : was.topics;
      var seenTopic = {};
      subjects = subjects.filter(function (t) {
        var k = t.toLowerCase();
        if (seenTopic[k]) return false;
        seenTopic[k] = true;
        return true;
      });
      var pinned = (body.chosen_interests !== undefined
                    && body.chosen_interests !== null)
        ? body.chosen_interests.map(function (t) { return String(t || "").trim(); })
            .filter(Boolean).slice(0, INTERESTS_CHOSEN_MAX)
        : was.profile_interests.filter(function (t) {
            return was.topics.indexOf(t) === -1 || subjects.indexOf(t) !== -1; });
      // A ticked interest is a chosen one: `preferences.with_ticked`.
      if (body.chosen_interests) {
        var before = tickedInterests().map(function (r) { return r.id; });
        chosen = chosen.filter(function (g) {
          return pinned.indexOf(g) !== -1 || before.indexOf(g) === -1; });
        pinned.forEach(function (t) {
          if (TAG_LABELS[t]) { if (chosen.indexOf(t) === -1) chosen.push(t); }
          else if (before.indexOf(t) === -1 && !seenTopic[t.toLowerCase()]) subjects.push(t);
        });
      }
      // Each part merged on its own, like `PreferenceStore.save`: the Where
      // you are editor sends a corrected city without resending a country
      // that has not changed.
      var place = function (key) {
        return (body[key] !== undefined && body[key] !== null)
          ? String(body[key] || "").trim().slice(0, MAX_PLACE)
          : (was[key] || "");
      };
      return put("prefs", UID, {
        interests: chosen.join(","),
        hidden_interests: hidden.join(","),
        topics: subjects.join("\n"),
        profile_interests: pinned.join("\n"),
        city: place("city"),
        region: place("region"),
        country: place("country"),
        language: body.language !== undefined && body.language !== null
          ? body.language : was.language,
        weekly_recap: body.weekly_recap !== undefined && body.weekly_recap !== null
          ? (body.weekly_recap ? 1 : 0) : (was.weekly_recap ? 1 : 0),
        recap_week: was.recap_week,
        intro_done: body.intro_done !== undefined && body.intro_done !== null
          ? (body.intro_done ? 1 : 0) : (was.intro_done ? 1 : 0),
        updated: now()
      }).then(function () {
        paint();
        return json(followOne ? { topics: myPrefs().topics || [], following: true }
                    : unfollowOne ? { topics: myPrefs().topics || [], following: false }
                              : myPrefs());
      });
    }
    if (path === "/api/nextup") {
      return json(nextUpBody(qs.get("topic_id") || "", qs.get("q") || "",
                             hintedInterests(qs)));
    }

    // Other listeners' public mixes - DailyFAM's search. This build's
    // database is shared by everybody looking at the link, so a mix another
    // viewer made public really is somebody else's, and shows up here.
    // Searching is open to all, like the server; adding needs an account.
    if (path === "/api/mixes/public" && method === "GET") {
      var pq = (qs.get("q") || "").trim();
      return json({ query: pq, mixes: rows("mixes").filter(function (m) {
        return m.public && m.user_id !== UID && m.items;
      }).sort(function (a, b) { return (b.updated_at || 0) - (a.updated_at || 0); })
        .map(publicShape).filter(function (m) { return publicMixMatches(m, pq); })
        .slice(0, 40) });
    }
    if (path.indexOf("/api/mixes/public/") === 0) {
      var pid = path.split("/").pop();
      var prow = rows("mixes").filter(function (m) {
        return m.id === pid && (m.public || m.user_id === UID); })[0];
      return prow ? json(publicShape(prow))
                  : json({ error: "That mix is private or no longer exists." }, 404);
    }
    if (/^\/api\/mixes\/[^/]+\/card$/.test(path)) {
      return json({ error: "Not available in this build." }, 404);
    }
    // Mixes are kept for you, so they need an account - see ACCOUNT_REQUIRED
    // in app.py. Mirrored here rather than left open, because a preview that
    // is more permissive than the server hides exactly this decision.
    // The example playlist a guest sees under the wall (§154). Open to all.
    if (path === "/api/mixes/sample") return json(FIXTURES["/api/mixes/sample"]);
    // The morning's new mix (§550): a preview has no edition, so every mix
    // of the listener's with topics counts as written this morning until
    // one is played today. A guest has none, as on the server.
    if (path === "/api/mixes/fresh") {
      if (!EMAIL) return json({ fresh: [], edition: "" });
      var today = new Date().toISOString().slice(0, 10);
      var fresh = rows("mixes").filter(function (m) {
        return m.user_id === UID && (m.items || []).length
          && !(m.played_at && new Date(m.played_at * 1000).toISOString().slice(0, 10) === today);
      }).map(function (m) { return m.id; });
      return json({ fresh: fresh, edition: fresh.length ? today + "T05:00" : "" });
    }
    if (path.indexOf("/api/mixes") === 0 && !EMAIL) {
      return json({ error: ACCOUNT_REQUIRED }, 401);
    }
    // "Recommended topics" (11.7 packet): the catalogue's own order, what the
    // server answers for somebody whose history it cannot rank.
    if (path.indexOf("/api/mixes/recommended") === 0) {
      return json({ order: CATALOGUE.map(function (c) { return "f:" + c.id; }), personalised: false });
    }
    // Joint mixes: the invite link, and turning it off. This build does not
    // join anybody to anything.
    var inviteVerb = path.match(/^\/api\/mixes\/([^/]+)\/invite$/);
    if (inviteVerb) {
      var inv = rows("mixes").filter(function (m) { return m.id === inviteVerb[1] && m.user_id === UID; })[0];
      if (!inv) return json({ error: "That mix no longer exists." }, 404);
      return json(method === "DELETE" ? shapeMix(inv) : { url: "/j/preview-" + inv.id, name: inv.name, members: 0 });
    }
    if (path === "/api/mixes/join") {
      return json({ error: "That invite has been turned off, or the mix no longer exists." }, 404);
    }
    if (path === "/api/mixes" && method === "GET") {
      return json({
        mixes: topMixes(rows("mixes").filter(function (m) { return m.user_id === UID; }).map(shapeMix)),
        starters: FIXTURES["/api/mixes"].starters
      });
    }
    if (path === "/api/mixes" && method === "POST") {
      var mid = rid();
      return put("mixes", mid, {
        user_id: UID, name: body.name || "New mix",
        items: (body.topic_ids || []).map(function (e) {
          return typeof e === "string" ? e : ("q:" + mixTypedQuery(e.query));
        }).join(","),
        created_at: now(), updated_at: now(), public: body.public === false ? 0 : 1,
        cover: typeof body.cover === "string" ? body.cover : ""
      }).then(function () {
        paint();
        return json(shapeMix(rows("mixes").filter(function (m) { return m.id === mid; })[0]));
      });
    }
    var mixVerb = path.match(/^\/api\/mixes\/([^/]+)\/(add|share)$/);
    if (mixVerb && mixVerb[2] === "add" && method === "DELETE") {
      var copies = rows("mixes").filter(function (m) {
        return m.user_id === UID && m.source_id === mixVerb[1]; });
      if (!copies.length) return json({ error: "That mix is not in your DailyFAM." }, 404);
      return Promise.all(copies.map(function (m) { return del("mixes", m.id); }))
        .then(function () { paint(); return json({ ok: true }); });
    }
    if (mixVerb && method === "POST") {
      if (mixVerb[2] === "share") {
        var mine = rows("mixes").filter(function (m) {
          return m.id === mixVerb[1] && m.user_id === UID; })[0];
        if (!mine) return json({ error: "That mix no longer exists." }, 404);
        if (!mine.public) return json({ error: "Only a public mix can be shared. Make it public first." }, 409);
        return json(mixShareBody(shapeMix(mine)));
      }
      var src = rows("mixes").filter(function (m) {
        return m.id === mixVerb[1] && m.public; })[0];
      if (!src) return json({ error: "That mix is private or no longer exists." }, 404);
      if (src.user_id === UID) return json({ error: "That mix is already yours." }, 400);
      var own = rows("mixes").filter(function (m) { return m.user_id === UID; });
      if (own.some(function (m) { return m.source_id === src.id; }))
        return json({ error: "That mix is already in your DailyFAM." }, 400);
      var owner = ownerOf(src.user_id);
      var newName = src.name;
      if (own.some(function (m) { return m.name.toLowerCase() === newName.toLowerCase(); }))
        newName = src.name + " \u00b7 " + (owner.handle ? "@" + owner.handle : owner.name || "copy");
      var cid = rid();
      return put("mixes", cid, {
        user_id: UID, name: newName, items: src.items, created_at: now(), updated_at: now(),
        public: 0, cover: src.cover || "", source_id: src.id, source_user: src.user_id
      }).then(function () {
        paint();
        return json(shapeMix(rows("mixes").filter(function (m) { return m.id === cid; })[0]));
      });
    }
    // Opening or playing a mix (§359): the preview writes nothing ahead.
    if (path.indexOf("/api/mixes/") === 0 && /\/open$/.test(path) && method === "POST") {
      if (body.played) MIX_PLAYS[path.split("/")[3]] = (MIX_PLAYS[path.split("/")[3]] || 0) + 1;
      return json({ ok: true, dormant: false, writing: false });
    }
    if (path.indexOf("/api/mixes/") === 0) {
      var mixId = path.split("/").pop();
      var cur = rows("mixes").filter(function (m) { return m.id === mixId && m.user_id === UID; })[0];
      if (!cur) return json({ error: "That mix no longer exists." }, 404);
      if (method === "DELETE") return del("mixes", mixId).then(function () { paint(); return json({ ok: true }); });
      // A (+) sends operations (§498), merged into the mix as it stands.
      if (body.topic_ids === undefined && (body.add || body.remove)) {
        var gone = (body.remove || []).map(function (r) { return String(r).toLowerCase(); });
        body.topic_ids = String(cur.items || "").split(",").filter(Boolean).filter(function (sid) {
          var f = mixFollowItem(sid, CATALOGUE);
          var shown = f ? f.id : (BY_ID[sid] ? sid : mixTypedItem(sid.replace(/^q:/, "")).id);
          return gone.indexOf(shown.toLowerCase()) === -1;
        }).map(function (sid) {
          return /^q:/.test(sid) ? { query: sid.slice(2) } : sid;
        }).concat(body.add || []);
      }
      return put("mixes", mixId, {
        user_id: UID,
        name: body.name !== undefined ? body.name : cur.name,
        items: body.topic_ids !== undefined
          ? body.topic_ids.map(function (e) {
              return typeof e === "string" ? e : ("q:" + mixTypedQuery(e.query));
            }).join(",")
          : cur.items,
        created_at: cur.created_at, updated_at: now(),
        public: body.public !== undefined ? (body.public ? 1 : 0) : cur.public,
        cover: body.cover !== undefined ? String(body.cover || "") : (cur.cover || ""),
        source_id: cur.source_id || "", source_user: cur.source_user || ""
      }).then(function () {
        paint();
        return json(shapeMix(rows("mixes").filter(function (m) { return m.id === mixId; })[0]));
      });
    }

    // ---- save for later, and sharing ----
    // Held in the fixture object rather than in the artifact db: the shelf is
    // per-listener and this build's db is shared by everyone looking at the
    // link, so persisting it would show one viewer another viewer's saves.
    // The flow is what this preview is for; the storage has its own tests.
    if (path.indexOf("/api/saved?") === 0 && method === "GET") {
      var askQ = new URLSearchParams(path.split("?")[1] || "");
      if (askQ.get("q")) {
        return json({ saved: FIXTURES["/api/saved"].items.some(function (i) {
          return i.query === askQ.get("q")
            && String(i.minutes) === String(askQ.get("minutes")); }) });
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
      var shelf = FIXTURES["/api/saved"];
      var already = shelf.items.filter(function (i) {
        return i.query === body.query && i.minutes === body.minutes; })[0];
      var item = already || {
        id: "sav_" + rid(), folder_id: body.folder_id || "",
        query: body.query, minutes: body.minutes || 2,
        title: body.title || body.query, source: body.source || "",
        created: now(), last_played: 0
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
      var vf = body;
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
      if (fold) fold.name = body.name || fold.name;
      return json({ ok: true, folder: fold || null });
    }
    if (path === "/api/saved/folders" && method === "POST") {
      var folder = { id: "fld_" + rid(), name: body.name, created: now(), items: 0 };
      (body.kind === "vibe" ? VFOLD : FIXTURES["/api/saved"].folders).push(folder);
      return json({ ok: true, folder: folder });
    }
    if (path.indexOf("/api/saved/") === 0) {
      var bits = path.split("/");
      var sid = bits[3], verb = bits[4] || "";
      var shelf2 = FIXTURES["/api/saved"];
      var found = shelf2.items.filter(function (i) { return i.id === sid; })[0];
      if (verb === "move" && found) { found.folder_id = body.folder_id || ""; recount(); }
      if (verb) return json({ ok: true, item: found || null });
      if (method === "DELETE") {
        var at = shelf2.items.indexOf(found);
        if (at >= 0) shelf2.items.splice(at, 1);
        return json({ ok: true });
      }
    }
    if (path === "/api/share" && method === "POST") {
      var link = "/s/preview";
      var made = {};
      SHARE_TEMPLATES.forEach(function (t) {
        made[t.key] = {
          target: t.key, label: t.label, kind: t.kind,
          needs_image: t.needs_image, url: link, subject: "",
          text: t.text.replace("{title}", body.title || "A FAM episode")
                      .replace("{question}", body.query || "")
                      .replace("{minutes}", body.minutes || 3)
                      .replace("{url}", link)
        };
      });
      return json({ share: { id: "preview" }, url: link, public: false,
                    card: "/api/share/card?share=preview", targets: made });
    }

    // Explore (§691): reference data from the fixtures, as the fixture
    // preview answers it - a published page writes no episodes to file.
    if (path === "/api/explore/ranked") {
      var rankedFixture = JSON.parse(JSON.stringify(
        FIXTURES["/api/explore/ranked:" + (qs.get("list") || "most_played")]
        || { episodes: [], more: [], empty: "no_listens" }));
      rankedFixture.episodes.concat(rankedFixture.more).forEach(function (e) {
        if (!e.thumb) e.thumb = previewPicture(e.query + " " + (e.title || ""));
      });
      return json(rankedFixture);
    }
    if (FIXTURES[path]) return json(FIXTURES[path]);
    return json({ error: "Not available in this build." }, 404);
  }

  // Every lookup the cache has resolved, newest first. The panel reads this:
  // a hit rate is a number, and this is the thing the number is made of.
  var LOG = [];
  var EPISODE_COST = 0.0096;   // measured, see PROBLEMS.md 68

  // The script cache on the generation path, in the order the pipeline does
  // it: exact key, then - only on a miss - the near-match scan, then write.
  function touchScript(query, minutes, origin) {
    var key = keyFor(query, minutes);
    return getOne("scripts", key).then(function (hit) {
      var live = hit && hit.expires > now();
      if (live) return bump(key, hit, "exact", query, null);

      var near = bestMatch(query, minutes);
      if (near) {
        return getOne("scripts", near.id).then(function (row) {
          if (!row) return write(key, query, minutes, near, origin);
          return bump(near.id, row, "near", query, near);
        });
      }
      return write(key, query, minutes, null, origin);
    });
  }
  function bump(id, row, how, asked, near) {
    note(how, asked, near, row.query);
    var d = {};
    for (var k in row) d[k] = row[k];
    d.hits = (row.hits || 0) + 1;
    return put("scripts", id, d).then(function () { paint(); return true; });
  }
  function write(key, query, minutes, near, origin) {
    note("miss", query, near, "");
    return put("scripts", key, {
      query: query, minutes: minutes,
      sentences: "(no model call in this build)",
      created: now(), expires: now() + 86400, hits: 1,
      thread: "what that changes next",
      // Stamped on the write, from the listener whose tap paid for it - the
      // same place the server does it. See cache.recent.
      author: UID,
      // Which surface wrote it (§147). Explore shows searches only.
      origin: origin || "",
      // The two columns the near-match cache added. The vector is written
      // here, on the write, for the reason the whole design turns on: doing
      // it on the read would put work in front of the first word.
      bucket: "m" + minutes + ":hashing:" + DIMS,
      vector: embed(normalize(query))
    }).then(function () { paint(); return false; });
  }
  // Why a lookup landed where it did. A near miss records the closest thing
  // it found and the guard that refused it, because "no match" with no reason
  // is the kind of report this project keeps getting caught by.
  function note(how, asked, near, matched) {
    var why = "";
    if (how === "miss") {
      var closest = null;
      rows("scripts").forEach(function (r) {
        if (!r.vector || r.expires <= now()) return;
        var sc = cosine(embed(normalize(asked)), r.vector);
        if (!closest || sc > closest.score) closest = { query: r.query, score: sc, minutes: r.minutes };
      });
      if (closest && closest.score >= 0.3) {
        // The guard that refused it, or - if no guard did - the fact that it
        // did not score high enough. Those are the only two ways to miss.
        why = comparable(asked, closest.query) ||
          "scored " + closest.score.toFixed(3) + ", under the " + NEAR.threshold + " threshold";
        near = { query: closest.query, score: closest.score };
      } else if (closest) {
        // Naming a "closest" that scored near zero is worse than saying
        // nothing: it reads as a near miss when the cache simply held nothing
        // on the subject.
        why = "nothing in the cache is about this";
      } else {
        why = "nothing in the cache yet";
      }
    }
    LOG.unshift({
      how: how, asked: asked, matched: matched,
      score: near ? near.score : 0, near: near ? near.query : "", why: why,
      at: now()
    });
    LOG = LOG.slice(0, 40);
  }

  var STATIC_SET = {};
  __STATIC_PATHS__.forEach(function (p) { STATIC_SET[p] = 1; });

  window.fetch = function (input, init) {
    var url = typeof input === "string" ? input : (input && input.url) || "";
    if (url.indexOf("/api/") === -1) return realFetch(input, init);
    var path = url.split("?")[0];
    var method = ((init && init.method) || "GET").toUpperCase();
    var qs = new URLSearchParams(url.split("?")[1] || "");
    var body = {};
    try { body = JSON.parse((init && init.body) || "{}"); } catch (e) {}

    if (path === "/api/audio") {
      // A guest's tap on the sample pages plays only kept audio, and a
      // preview keeps none - so it is refused as the server refuses it (§154).
      var gSurface = qs.get("surface") || "", gTopic = qs.get("topic_id") || "";
      if (!EMAIL && (gSurface === "myfam" || gSurface === "dailyfam" || BY_ID[gTopic])) {
        return json({ error: "Create a free account to hear this one. Episodes "
                      + "are made fresh for listeners with an account.",
                      refused_by: "account" }, 403);
      }
      var mins = Math.max(1, Number(qs.get("minutes") || 1));
      var q = qs.get("q") || "";
      // The play is recorded server-side in the real app, from the audio
      // request, because a play that reached the server is a fact.
      READY.then(function () {
        // Where the tap came from (§147): only a search's episode is
        // stamped so Explore will show it.
        touchScript(q, mins, qs.get("cached_only") ? "" : (qs.get("surface") || "search"));
        var tid = qs.get("topic_id") || "";
        if (!EMAIL) return;   // a guest's play is served, not remembered (§127)
        addDoc("events", {
          user_id: UID, kind: "play", topic_id: tid, text: q,
          // Free text is categorised on the way in, exactly as app.py does it,
          // so the profile can count it.
          tags: (tid && BY_ID[tid] ? (BY_ID[tid].tags || []) : tagsForText(q)).join(","),
          at: now(), thread: followUp(tid, q), section: "", algo: ""
        }).then(paint);
      });
      return afterWrite(beginWrite(q), function (cached) {
        return silence(mins * 60, cached);
      });
    }
    if (path === "/api/progress" && method !== "POST") return json(writeProgress(qs.get("q") || ""));
    if (STATIC_SET[path] && path !== "/api/attach") return Promise.resolve(json(FIXTURES[path]));
    if (path === "/api/attach") {
      if (method === "DELETE") return Promise.resolve(json({ ok: true }));
      var stub = FIXTURES["/api/attach"];
      return Promise.resolve(json({
        id: "live-" + rid(), kind: body.kind || "document",
        name: body.name || body.url || stub.name,
        chars: body.kind === "image" ? 0 : stub.chars,
        url: body.url || "", preview: stub.preview
      }));
    }
    return READY.then(function () {
      return Promise.resolve(handle(path, method, qs, body));
    });
  };

  // ------------------------------------------------------------- inspector
  // The panel beside the app. Its whole job is to make the storage visible:
  // which collection each tap lands in, what the row looks like, and the two
  // counters that carry the design - every event row against the subset the
  // ranking is allowed to read, and the cache hit rate that decides the bill.
  var COLTAB = "events", panel = null, OPEN = {};
  var SCHEMA = {
    events:   ["kind", "topic_id", "tags", "section", "algo", "at"],
    scripts:  ["id", "query", "minutes", "hits", "bucket", "expires"],
    people:   ["id", "name", "handle", "joined", "last_seen"],
    sessions: ["id", "user_id", "expires", "last_used"],
    accounts: ["id", "email", "created", "last_login"],
    mixes:    ["name", "user_id", "items", "public"],
    echoes:   ["user_id", "query", "minutes", "at"],
    prefs:    ["id", "interests", "city", "country"],
    feedback: ["state", "text", "screen", "created"],
    comments: ["user_id", "query", "minutes", "parent_id", "text", "at"],
    comment_likes: ["user_id", "comment_id", "at"]
  };
  var FILE = {
    events: "myfam.db", scripts: "scripts.db", people: "social.db",
    sessions: "accounts.db", accounts: "accounts.db", mixes: "mixes.db",
    echoes: "social.db", prefs: "preferences.db", feedback: "feedback.db",
    comments: "social.db", comment_likes: "social.db"
  };
  var fresh = {}, lastSeenIds = {};

  function esc(v) {
    return String(v).replace(/[&<>"]/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c];
    });
  }
  function fmt(col, r, f) {
    var v = f === "id" ? r.id : r[f];
    if (v === undefined || v === "" || v === null) return '<i>-</i>';
    // A 256-float vector is data, but printing it is not showing it. The
    // shape is what tells you the row is embedded and which space it is in.
    if (Array.isArray(v)) return '<em class="vec">' + v.length + ' floats</em>';
    if (["at", "created", "joined", "last_seen", "last_login", "expires", "last_used"].indexOf(f) > -1) {
      return new Date(v * 1000).toLocaleTimeString();
    }
    if (col === "events" && f === "kind") {
      return '<em class="' + (v === "impression" ? "imp" : "beh") + '">' + esc(v) + '</em>';
    }
    var t = String(v);
    return esc(t.length > 30 ? t.slice(0, 29) + "\u2026" : t);
  }

  function paint() {
    if (!panel) return;
    // Mark rows that appeared since the last paint, so a write is visible.
    COLS.forEach(function (c) {
      var ids = {};
      rows(c).forEach(function (r) {
        ids[r.id] = 1;
        if (lastSeenIds[c] && !lastSeenIds[c][r.id]) fresh[r.id] = Date.now();
      });
      lastSeenIds[c] = ids;
    });

    var all = rows("events");
    var imps = all.filter(function (e) { return e.kind === "impression"; }).length;
    var sc = rows("scripts");
    var plays = sc.reduce(function (a, x) { return a + (x.hits || 0); }, 0);
    var hits = Math.max(0, plays - sc.length);
    var rate = plays ? Math.round(hits / plays * 100) : 0;

    panel.querySelector(".fd-state").textContent =
      db ? "connected \u00b7 persistent and shared" : "in memory \u00b7 nothing is kept";
    panel.querySelector(".fd-dot").className = "fd-dot " + (db ? "on" : "off");

    panel.querySelector(".fd-metrics").innerHTML =
      metric("rows in events", all.length, (all.length - imps) + " behavioural + " + imps + " impressions", "") +
      metric("the ranking reads", all.length - imps, "impressions excluded, so the feed cannot train on itself", "good") +
      metric("cache hit rate", rate + "%", hits + " of " + plays + " plays reused a script", rate >= 50 ? "good" : "warn") +
      metric("model spend", "$" + (sc.length * 0.0096).toFixed(3), "$" + (hits * 0.0096).toFixed(3) + " saved by the cache", "");

    panel.querySelector(".fd-tabs").innerHTML =
      '<button class="fd-tab live' + (COLTAB === "@log" ? " on" : "") + '" data-col="@log">' +
      'cache activity <u>' + LOG.length + '</u></button>' +
      COLS.map(function (c) {
        return '<button class="fd-tab' + (COLTAB === c ? " on" : "") + '" data-col="' + c + '">' +
          c + ' <u>' + rows(c).length + '</u></button>';
      }).join("");

    if (COLTAB === "@log") { panel.querySelector(".fd-table").innerHTML = activity(); return; }

    var fields = SCHEMA[COLTAB];
    var list = rows(COLTAB).slice().sort(function (a, b) {
      return (b.at || b.created || b.last_seen || b.joined || 0) -
             (a.at || a.created || a.last_seen || a.joined || 0);
    }).slice(0, 60);
    panel.querySelector(".fd-table").innerHTML =
      '<thead><tr>' + fields.map(function (f) { return '<th>' + f + '</th>'; }).join("") + '</tr></thead>' +
      '<tbody>' + (list.length ? list.map(function (r) {
        var isNew = fresh[r.id] && Date.now() - fresh[r.id] < 6000;
        var open = OPEN[r.id];
        return '<tr class="fd-row' + (isNew ? ' new' : '') + (open ? ' open' : '') +
          '" data-row="' + esc(r.id) + '">' + fields.map(function (f) {
            return '<td>' + fmt(COLTAB, r, f) + '</td>';
          }).join("") + '</tr>' + (open ? document_(r, fields.length) : '') +
          (open && COLTAB === "feedback"
            ? '<tr class="fd-doc"><td colspan="' + fields.length + '"><button class="fd-btn" data-fb="' +
              esc(r.id) + '">' + (r.resolved_at ? "Reopen" : "Resolve") + '</button>' +
              (r.episode && r.episode.thumb ? ' <img class="fd-thumb" src="' + esc(r.episode.thumb) + '" alt="">' : '') +
              (r.episode ? ' <button class="fd-btn" data-fbep="' + esc(r.id) + '">' +
                           (EPOPEN[r.id] ? "Hide episode" : "Episode") + '</button>' : '') +
              (r.episode && EPOPEN[r.id] ? feedbackEpisode(r.episode) : '') +
              '</td></tr>'
            : '');
      }).join("") :
        '<tr><td colspan="' + fields.length + '" class="fd-empty">No rows yet in <b>' +
        COLTAB + '</b> &mdash; it lives in <b>' + FILE[COLTAB] + '</b>.</td></tr>') + '</tbody>';
  }

  // The episode a report was typed on (9.30 #6): title, sources, transcript.
  var EPOPEN = {};
  function feedbackEpisode(e) {
    var src = e.sources || [], lines = e.transcript || [];
    return '<div class="fd-ep"><b>' + esc(e.title || e.query || "Untitled episode") + '</b>' +
      '<div class="fd-ep-h">Sources &middot; ' + src.length + '</div>' +
      (src.length ? '<ol>' + src.map(function (x) {
        return '<li>' + esc(x.label) + (x.title ? ' &mdash; ' + esc(x.title) : '') +
          (x.at ? ' <i>' + esc(x.at) + '</i>' : '') + '</li>';
      }).join("") + '</ol>' : '<div>No sources recorded.</div>') +
      '<div class="fd-ep-h">Transcript</div>' +
      '<p>' + (lines.length ? esc(lines.join(" ")) : 'No transcript found.') + '</p></div>';
  }

  // The whole document, for a row someone clicked. The table above shows the
  // handful of fields that fit; this is everything the store actually holds,
  // which is the difference between a summary of the data and the data.
  function document_(r, span) {
    var keys = Object.keys(r).sort();
    return '<tr class="fd-doc"><td colspan="' + span + '"><dl>' + keys.map(function (k) {
      var v = r[k];
      if (Array.isArray(v)) {
        if (k === "vector") {
          // The first six coordinates of a 256-slot hashed vector are almost
          // always zero, so printing them showed a column of 0.000 and said
          // nothing. The occupied slots and the unit norm are what actually
          // describe it.
          var nz = v.filter(function (n) { return n !== 0; });
          var mag = Math.sqrt(v.reduce(function (a, n) { return a + n * n; }, 0));
          v = v.length + " floats \u00b7 " + nz.length + " non-zero \u00b7 |v| = " +
            mag.toFixed(3) + " \u2014 " +
            nz.slice(0, 5).map(function (n) { return n.toFixed(3); }).join(", ") + ", \u2026";
        } else {
          v = "[" + v.join(", ") + "]";
        }
      } else if (v && typeof v === "object") {
        v = JSON.stringify(v);
      }
      return '<dt>' + esc(k) + '</dt><dd>' + esc(String(v)) + '</dd>';
    }).join("") + '</dl></td></tr>';
  }

  // Every cache lookup, and what decided it. This is the near-match cache
  // working rather than being described: an exact hit, a near hit with the
  // question it actually matched and the cosine, or a miss with the guard
  // that refused the closest thing there was.
  function activity() {
    if (!LOG.length) {
      return '<tbody><tr><td class="fd-empty">Nothing looked up yet. Search for ' +
        'something, then search for the same thing in different words.</td></tr></tbody>';
    }
    var near = LOG.filter(function (l) { return l.how === "near"; }).length;
    var hits = LOG.filter(function (l) { return l.how !== "miss"; }).length;
    return '<tbody>' +
      '<tr><td class="fd-sum">' + hits + ' of ' + LOG.length + ' lookups reused a script' +
      (near ? ', ' + near + ' of them only because of near matching &mdash; $' +
        (near * EPISODE_COST).toFixed(4) + ' that exact keys would have spent' : '') +
      '</td></tr>' +
      LOG.map(function (l) {
        var tag = l.how === "exact" ? "EXACT HIT" : l.how === "near" ? "NEAR HIT" : "MISS";
        var detail = l.how === "near"
          ? 'matched <b>' + esc(l.matched) + '</b> at ' + l.score.toFixed(3) +
            ' &mdash; every guard passed'
          : l.how === "exact"
            ? 'same normalised question, so the same key'
            : (l.near
                ? 'closest was <b>' + esc(l.near) + '</b> &mdash; ' + esc(l.why)
                : esc(l.why));
        return '<tr class="fd-log ' + l.how + '"><td>' +
          '<span class="fd-tag">' + tag + '</span> ' + esc(l.asked) +
          '<em>' + detail + '</em></td></tr>';
      }).join("") + '</tbody>';
  }
  function metric(label, value, note, tone) {
    return '<div class="fd-metric ' + (tone || "") + '"><span>' + label + '</span><b>' +
      value + '</b><em>' + note + '</em></div>';
  }

  function makePanel() {
    panel = document.getElementById("famDb");
    if (!panel) return;

    // Gather the app's own top-level nodes into one grid cell. Done here, not
    // in the markup: a wrapper element inserted around the body was closed
    // early by the app's own HTML, which left every section as its own grid
    // child. Scripts are left where they are - they do not render, so they
    // create no cell, and moving one is a needless risk.
    var stage = document.createElement("div");
    stage.id = "famStage";
    document.body.insertBefore(stage, panel);
    Array.prototype.slice.call(document.body.children).forEach(function (el) {
      if (el === stage || el === panel || el.tagName === "SCRIPT") return;
      stage.appendChild(el);
    });
    panel.innerHTML =
      '<div class="fd-head"><h2>Live database</h2>' +
      '<p>Every tap on the phone writes here. New rows are green; click any row ' +
      'for the whole document. <b>cache activity</b> shows each search resolving.</p>' +
      '<div class="fd-status"><i class="fd-dot"></i><span class="fd-state"></span></div></div>' +
      '<div class="fd-metrics"></div>' +
      '<div class="fd-tabs"></div>' +
      '<div class="fd-scroll"><table class="fd-table"></table></div>' +
      '<div class="fd-foot"><button class="fd-btn" id="fdReset">Clear all data</button>' +
      '<button class="fd-btn" id="fdCold">As a new listener</button>' +
      '<span class="fd-note">Session token is in localStorage here; the server uses an HttpOnly cookie.</span></div>';
    panel.querySelector(".fd-tabs").addEventListener("click", function (e) {
      var b = e.target.closest(".fd-tab"); if (!b) return;
      COLTAB = b.getAttribute("data-col"); paint();
    });
    panel.querySelector(".fd-scroll").addEventListener("click", function (e) {
      // Resolving a report is a toggle on the row, never a delete - the
      // server's inbox keeps the same shape (feedback.resolve).
      var fbep = e.target.closest("[data-fbep]");
      if (fbep) {
        var eid = fbep.getAttribute("data-fbep");
        if (EPOPEN[eid]) delete EPOPEN[eid]; else EPOPEN[eid] = 1;
        paint();
        return;
      }
      var fb = e.target.closest("[data-fb]");
      if (fb) {
        var rep = rows("feedback").filter(function (x) { return x.id === fb.getAttribute("data-fb"); })[0];
        if (!rep) return;
        var next = {}; for (var k in rep) if (k !== "id") next[k] = rep[k];
        next.resolved_at = rep.resolved_at ? 0 : now();
        next.state = next.resolved_at ? "resolved" : "open";
        put("feedback", rep.id, next).then(paint);
        return;
      }
      var tr = e.target.closest(".fd-row"); if (!tr) return;
      var id = tr.getAttribute("data-row");
      if (OPEN[id]) delete OPEN[id]; else OPEN[id] = 1;
      paint();
    });
    // Both buttons wipe and reload; they differ only in whether this
    // listener is seeded afterwards. Written as one function so the two
    // cannot drift into wiping different things - which is how one of them
    // would end up leaving a row behind and showing a state that is neither.
    function wipeAndReload(cold) {
      var jobs = [];
      COLS.forEach(function (c) { rows(c).forEach(function (r) { jobs.push(del(c, r.id)); }); });
      Promise.all(jobs).then(function () {
        try {
          localStorage.removeItem("fam_live_session");
          if (cold) localStorage.setItem("fam_live_cold", "1");
          else localStorage.removeItem("fam_live_cold");
        } catch (e) {}
        location.reload();
      });
    }

    document.getElementById("fdReset").onclick = function () {
      if (!confirm("Delete every document this prototype has written?")) return;
      wipeAndReload(false);
    };
    document.getElementById("fdCold").onclick = function () {
      if (!confirm("Start over as somebody with no account and no chosen "
                   + "interests? myFAM will open on the startup topics.")) return;
      wipeAndReload(true);
    };
    paint();
    setInterval(paint, 2000);   // ages out the green highlight

    // The app's own DEMO MODE sentence tells you to add a key to .env and
    // restart. Accurate for a server, meaningless in a published page, so say
    // what is actually true of this build instead. The app's element and
    // styling are left alone - only the words change.
    setTimeout(function () {
      var el = document.getElementById("audioMode");
      if (!el) return;
      el.style.color = "var(--copper)";
      el.textContent = "PROTOTYPE \u00b7 the database on the right is real and every tap is " +
        "stored; there is no model and no speech engine here, so playback is silence of the " +
        "right length and no script is written.";
      var canned = document.getElementById("famLoadingStatus");
      if (canned) canned.textContent = "Prototype \u2014 no script is being written\u2026";
    }, 1200);
  }
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", makePanel);
  } else { makePanel(); }

  // ------------------------------------------------------------------ seed
  // The equivalent of tools/seed_demo.py, and there for the same reason it is:
  // Explore replays other listeners' episodes and by design cannot generate
  // one, so on an empty database it stays blank however much you tap it. Runs
  // once, only when the store is genuinely empty, so a real visit is never
  // overwritten.
  function seedIfEmpty() {
    if (rows("scripts").length || rows("events").length) return Promise.resolve();
    var people = [["anon_seed_rachel", "Rachel", "rachel"],
                  ["anon_seed_sam", "Sam", "sam"],
                  ["anon_seed_priya", "Priya", "priya"]];
    var picks = BANK.slice(0, 8);
    var jobs = [];
    people.forEach(function (p, i) {
      jobs.push(put("people", p[0], {
        name: p[1], handle: p[2], joined: now() - 86400 * 40, last_seen: now() - 3600 * (i + 1)
      }));
      picks.slice(i, i + 4).forEach(function (t, j) {
        jobs.push(addDoc("events", {
          user_id: p[0], kind: "complete", topic_id: t.id, text: t.query,
          tags: (t.tags || []).join(","), at: now() - 3600 * (2 + i * 3 + j),
          thread: "", section: "", algo: ""
        }));
        // Embedded on the way in, like every other write - otherwise the
        // seeded episodes are invisible to near matching and a first visit
        // could only ever miss.
        jobs.push(put("scripts", keyFor(t.query, 3), {
          query: t.query, minutes: 3, sentences: "(seeded — no model call)",
          created: now() - 3600 * (1 + j), expires: now() + 86400,
          hits: 1 + ((i + j) % 4), thread: "what that changes next",
          // Whose episode it is. The seeded ones belong to the seeded
          // listeners, which is what lets this preview show the real rule:
          // Explore is *other people's*, so an episode generated here drops
          // off this listener's own feed and the seeded ones stay.
          author: p[0],
          // Seeded as other listeners' searches, which is all Explore shows.
          origin: "search",
          bucket: "m3:hashing:" + DIMS, vector: embed(normalize(t.query))
        }));
      });
    });
    // One echo, so an Explore card carries a name rather than "someone asked".
    jobs.push(addDoc("echoes", {
      user_id: "anon_seed_rachel", query: picks[0].query, title: picks[0].title,
      minutes: 3, thread: "", at: now() - 1800
    }));
    return Promise.all(jobs);
  }

  // Two mixes and a finished episode for whoever is looking, so DailyFAM,
  // Go Deeper and the profile are not empty on a first visit either.
  //: Set by the inspector's "As a new listener" button. It suppresses
  //: `seedMine` and nothing else, which is exactly the difference between the
  //: two states worth looking at: the crowd's history still seeds Explore and
  //: the most-played row (other people's listening is not this listener's
  //: taste), and *this* listener has said nothing and done nothing - so the
  //: page draws the startup set under "Start here" rather than a rail ranked
  //: off one seeded completion. There is no other way to see that state here:
  //: "Clear all data" re-seeds on reload, by design, because Go Deeper and
  //: the profile are empty without it.
  function coldStartRequested() {
    try { return localStorage.getItem("fam_live_cold") === "1"; }
    catch (e) { return false; }
  }

  function seedMine() {
    if (coldStartRequested()) return Promise.resolve();
    if (rows("mixes").some(function (m) { return m.user_id === UID; })) return Promise.resolve();
    var jobs = [];
    jobs.push(put("mixes", rid(), {
      user_id: UID, name: "Morning Run",
      items: ["f:nfl~Eagles", "f:nfl", "f:stocks~Nvidia", BANK[0].id].join(","),
      created_at: now() - 86400, updated_at: now() - 86400, public: 1
    }));
    jobs.push(put("mixes", rid(), {
      user_id: UID, name: "Market Watch",
      items: BANK.slice(4, 7).map(function (t) { return t.id; }).join(","),
      created_at: now() - 3600, updated_at: now() - 3600, public: 0
    }));
    var t0 = BANK[2];
    jobs.push(addDoc("events", {
      user_id: UID, kind: "complete", topic_id: t0.id, text: t0.query,
      tags: (t0.tags || []).join(","), at: now() - 7200,
      thread: "how those agents are actually evaluated", section: "", algo: ""
    }));
    jobs.push(addDoc("echoes", {
      user_id: UID, query: t0.query, title: t0.title, minutes: 3, thread: "", at: now() - 5400
    }));
    return Promise.all(jobs);
  }

  // ------------------------------------------------------------- bootstrap
  READY = new Promise(function (resolve) {
    var settle = function () {
      seedIfEmpty().then(seedMine).then(function () { paint(); resolve(); })
        .catch(function () { paint(); resolve(); });
    };
    if (!window.claude || !window.claude.use) return resume().then(settle);
    window.claude.use("db").then(function (ns) {
      if (!ns) return resume().then(settle);        // no storage: run in memory
      db = ns;
      var pending = COLS.length;
      COLS.forEach(function (c) {
        db.collection(c).onSnapshot(function (snap) {
          cache[c] = snap.docs.map(function (d) {
            var o = { id: d.id }, data = d.data() || {};
            for (var k in data) o[k] = data[k];
            return o;
          });
          paint();
          if (pending > 0 && --pending === 0) resume().then(settle);
        }, function () { if (pending > 0 && --pending === 0) resume().then(settle); });
      });
      // Never hang the app on storage that does not answer.
      setTimeout(function () { if (pending > 0) { pending = 0; resume().then(settle); } }, 6000);
    }).catch(function () { resume().then(settle); });
  });
})();
</script>
"""


STAGE = """
<style>
/* The app is untouched; it is simply put in the left column of a stage and an
   inspector added on the right. Only .toast is position:fixed in the app, and
   it is fixed to the viewport either way, so nothing here disturbs it. */
  body { background: #14111c; }
  #famStage { min-width: 0; display: flex; flex-direction: column; align-items: center; }
  #famDb {
    display: none; min-width: 0; color: #f1eef7;
    font-family: 'Public Sans', -apple-system, 'Segoe UI', Helvetica, Arial, sans-serif;
  }
  @media (min-width: 1040px) {
    /* The app needs about 620px; everything past that is dead space beside a
       phone, and the table would rather have it. */
    body { display: grid; grid-template-columns: minmax(0, 640px) minmax(420px, 1fr);
           align-items: start; gap: 0; justify-content: center; }
    #famStage { justify-self: center; width: 100%; }
    #famDb { display: block; position: sticky; top: 0; height: 100vh;
             border-left: 1px solid #3a3348; background: #1c1926;
             display: flex; flex-direction: column; }
  }
  /* Below that width the phone is the whole point; the panel goes underneath
     rather than squeezing it. */
  @media (max-width: 1039px) {
    #famDb { display: block; border-top: 1px solid #3a3348; background: #1c1926; }
  }
  /* On a phone the app is the whole screen and nothing else is on it. */
  @media (max-width: 520px) {
    #famDb { display: none !important; }
    body { background: var(--bg); }
  }
  #famDb .fd-head { padding: 16px 18px 13px; border-bottom: 1px solid #3a3348; }
  #famDb h2 { font-family: 'Bricolage Grotesque', sans-serif; font-size: 19px; font-weight: 600;
              margin: 0 0 4px; color: #f1eef7; letter-spacing: -.01em; }
  #famDb .fd-head p { margin: 0; font-size: 12.5px; color: #a79eba; line-height: 1.45; }
  #famDb .fd-status { display: flex; align-items: center; gap: 7px; margin-top: 9px;
                      font-family: 'Geist Mono', monospace; font-size: 10.5px; color: #a79eba; }
  #famDb .fd-dot { width: 7px; height: 7px; border-radius: 50%; background: #7c7391; }
  #famDb .fd-dot.on { background: #6bc2a8; box-shadow: 0 0 0 3px rgba(107,194,168,.16); }
  #famDb .fd-dot.off { background: #de8fa8; }
  #famDb .fd-metrics { display: grid; grid-template-columns: 1fr 1fr; gap: 1px;
                       background: #3a3348; border-bottom: 1px solid #3a3348; }
  #famDb .fd-metric { background: #1c1926; padding: 11px 14px; }
  #famDb .fd-metric span { font-family: 'Geist Mono', monospace; font-size: 9px;
                           letter-spacing: .09em; text-transform: uppercase; color: #7c7391; }
  #famDb .fd-metric b { display: block; font-family: 'Bricolage Grotesque', sans-serif;
                        font-size: 21px; line-height: 1.15; margin: 1px 0 2px; }
  #famDb .fd-metric em { font-style: normal; display: block; font-size: 11px;
                         color: #a79eba; line-height: 1.35; }
  #famDb .fd-metric.good b { color: #6bc2a8; }
  #famDb .fd-metric.warn b { color: #e9bc63; }
  #famDb .fd-tabs { display: flex; flex-wrap: wrap; gap: 5px; padding: 11px 14px;
                    border-bottom: 1px solid #3a3348; }
  #famDb .fd-tab { background: #262233; border: 1px solid #3a3348; border-radius: 7px;
                   padding: 4px 9px; font-family: 'Geist Mono', monospace;
                   font-size: 10.5px; color: #a79eba; cursor: pointer; }
  #famDb .fd-tab.on { background: #302a40; color: #f1eef7; border-color: #8a6a22; }
  #famDb .fd-tab u { text-decoration: none; color: #e9bc63; font-weight: 700; }
  #famDb .fd-scroll { flex: 1; overflow: auto; }
  #famDb table { width: 100%; border-collapse: collapse;
                 font-family: 'Geist Mono', monospace; font-size: 10.5px; }
  #famDb th { position: sticky; top: 0; background: #262233; text-align: left;
              padding: 7px 10px; font-size: 9px; letter-spacing: .07em;
              text-transform: uppercase; color: #7c7391; font-weight: 500;
              border-bottom: 1px solid #3a3348; white-space: nowrap; }
  #famDb td { padding: 6px 10px; border-bottom: 1px solid #2a2536; color: #a79eba;
              white-space: nowrap; }
  #famDb td i { color: #5d5670; font-style: normal; }
  #famDb tr.new td { background: #17322c; }
  #famDb td em { font-style: normal; padding: 1px 5px; border-radius: 4px;
                 font-size: 9px; font-weight: 700; letter-spacing: .04em;
                 text-transform: uppercase; }
  #famDb td em.imp { background: #1e2739; color: #86a9de; }
  #famDb td em.beh { background: #17322c; color: #6bc2a8; }
  #famDb td em.vec { background: #2b2440; color: #b79ae0; }
  #famDb .fd-tab.live { border-color: #6bc2a8; color: #cfe9df; }
  #famDb .fd-row { cursor: pointer; }
  #famDb .fd-row:hover td { background: #262233; }
  #famDb .fd-row.open td { background: #262233; color: #f1eef7; }
  /* The whole document under the row it belongs to. Wraps, unlike the table
     above it, because the point is to read the values rather than scan them. */
  #famDb .fd-doc td { white-space: normal; background: #16131f; padding: 9px 12px 11px; }
  #famDb .fd-doc dl { margin: 0; display: grid; grid-template-columns: 88px 1fr;
                      gap: 3px 10px; }
  #famDb .fd-doc dt { color: #7c7391; font-size: 9.5px; letter-spacing: .05em;
                      text-transform: uppercase; padding-top: 1px; }
  #famDb .fd-doc dd { margin: 0; color: #dcd6e8; font-size: 10.5px;
                      word-break: break-word; }
  #famDb .fd-sum { white-space: normal; background: #1f1b2b; color: #dcd6e8;
                   padding: 10px 12px; font-size: 11px; line-height: 1.5; }
  #famDb .fd-log td { white-space: normal; line-height: 1.5; color: #dcd6e8;
                      padding: 9px 12px; }
  #famDb .fd-log em { display: block; margin-top: 4px; padding: 0; background: none;
                      text-transform: none; letter-spacing: 0; font-weight: 400;
                      font-size: 10px; color: #a79eba; }
  #famDb .fd-log b { color: #f1eef7; font-weight: 600; }
  #famDb .fd-tag { display: inline-block; margin-right: 6px; padding: 1px 6px;
                   border-radius: 4px; font-size: 9px; font-weight: 700;
                   letter-spacing: .05em; }
  #famDb .fd-log.exact .fd-tag { background: #17322c; color: #6bc2a8; }
  #famDb .fd-log.near .fd-tag  { background: #2b2440; color: #c4a6f0; }
  #famDb .fd-log.miss .fd-tag  { background: #3a2430; color: #de8fa8; }
  #famDb .fd-empty { white-space: normal; padding: 20px; text-align: center; color: #a79eba; }
  #famDb .fd-foot { padding: 10px 14px; border-top: 1px solid #3a3348;
                    display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
  #famDb .fd-btn { background: #262233; border: 1px solid #3a3348; border-radius: 7px;
                   padding: 6px 11px; font-size: 12px; color: #a79eba; cursor: pointer;
                   font-family: inherit; }
  #famDb .fd-btn:hover { color: #f1eef7; border-color: #8a6a22; }
  #famDb .fd-thumb { width: 64px; aspect-ratio: 4/3; object-fit: cover; border-radius: 5px;
    border: 1px solid #3a3348; vertical-align: middle; background: #262233; }
  #famDb .fd-ep { margin-top: 9px; color: #dcd6e8; font-size: 10.5px; line-height: 1.45; }
  #famDb .fd-ep-h { margin: 8px 0 3px; color: #7c7391; font-size: 9.5px;
    letter-spacing: .05em; text-transform: uppercase; }
  #famDb .fd-ep ol { margin: 0; padding-left: 16px; }
  #famDb .fd-ep p { margin: 0; max-height: 220px; overflow: auto; }
  #famDb .fd-note { font-family: 'Geist Mono', monospace; font-size: 9.5px;
                    color: #7c7391; line-height: 1.4; flex: 1; min-width: 150px; }
</style>
"""

def build() -> pathlib.Path:
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    audio_js = (STATIC / "fam-audio.js").read_text(encoding="utf-8")

    html, n = re.subn(r'<script src="[^"]*fam-audio\.js"[^>]*></script>',
                      # A function, so the script goes in verbatim: a string
                      # replacement reads its "\\n" as a newline (§685).
                      lambda _m: "<script>\n" + audio_js + "\n</script>", html)
    if n != 1:
        raise SystemExit("could not inline fam-audio.js - has the script tag changed?")

    # topics.ALGO_VERSION, so an impression row carries the same stamp the
    # server would write rather than a number invented here.
    sys.path.insert(0, str(HERE.parent))
    import cache  # noqa: E402
    import preferences as prefs_mod  # noqa: E402
    import sharing  # noqa: E402
    import topics  # noqa: E402
    from config import settings  # noqa: E402

    shim = (LIVE_SHIM
            .replace("__WRITING_SIM__", bp.WRITING_SIM_JS)
            .replace("__FOLLOW_JS__", bp.follow_js())
            .replace("__FIXTURES__", json.dumps(bp.load_fixtures()))
            .replace("__ALGO__", json.dumps(topics.ALGO_VERSION))
            .replace("__MIX_ITEMS__", bp.mix_items_js())
            .replace("__PREVIEW_PICTURE__", bp.preview_picture_js())
            .replace("__SHARE_TEMPLATES__", json.dumps([
                {"key": t.key, "label": t.label, "kind": t.kind,
                 "needs_image": t.needs_image, "text": t.template,
                 "mix_text": sharing.MIX_TEMPLATES[t.key][0]}
                for t in sharing.TARGETS]))
            .replace("__TAG_WORDS__", json.dumps(
                {k: list(v) for k, v in topics.TAG_WORDS.items()}))
            # The intro's vocabulary, from the modules that own it. Typed out
            # here it would drift, and a picker offering a facet the ranker
            # does not score is the drift that matters.
            .replace("__TAG_LABELS__", json.dumps(topics.TAG_LABELS))
            # The first run's catalogue, from the module that owns it, for the
            # same reason as the vocabulary above.
            .replace("__CATALOGUE__", json.dumps(
                [i.as_dict() for i in topics.INTEREST_CATALOGUE]))
            # Subtag -> facet. The preview reimplements tags_for_text in JS,
            # so without this it would match subtags and never fold them up,
            # and the preview would rank differently from the server it is
            # supposed to be showing.
            .replace("__TAG_PARENT__", json.dumps(topics.TAG_PARENT))
            .replace("__LANGUAGES__", json.dumps([dict(l) for l in prefs_mod.LANGUAGES]))
            .replace("__TAG_SHORT__", json.dumps(topics.TAG_SHORT))
            # How many facets the picker shows, and the order to show them in
            # when nothing has been played. From the module that owns them, so
            # the preview cannot draw a different first run from the server.
            .replace("__PICKER_SIZE__", json.dumps(topics.PICKER_SIZE))
            .replace("__PICKER_ORDER__", json.dumps(
                list(topics.PICKER_DEFAULT_ORDER)))
            # The cold-start set, from `startup.py`, and the prior's decay
            # from `topics`. A published page opened by somebody new *is* a
            # cold start - no account, no interests, an empty database - so
            # this is the one state this build shows by default, and typing
            # the eight questions out here would make the preview drift from
            # the page it exists to show.
            .replace("__STARTUP__", json.dumps(
                [t.as_dict() for t in topics.STARTUP_TOPICS]))
            .replace("__STARTUP_STEP__", json.dumps(topics.STARTUP_PRIOR_STEP))
            .replace("__INTEREST_WEIGHT__", json.dumps(topics.INTEREST_WEIGHT))
            .replace("__EVENT_WEIGHT__", json.dumps(topics.EVENT_WEIGHT))
            .replace("__ANCESTOR_SHARE__", json.dumps(topics.ANCESTOR_SHARE))
            .replace("__VOLATILE__", json.dumps(sorted(cache.research_words())))
            .replace("__NEAR__", json.dumps({
                "threshold": settings.cache_vector_threshold,
                "overlap": settings.cache_vector_overlap,
            }))
            .replace("__STATIC_PATHS__", json.dumps(list(STATIC_PATHS))))

    at = html.index("<script>")
    html = html[:at] + shim + html[at:]

    # The inspector is appended; the app's own nodes are gathered into a stage
    # column by the shim at load time rather than by wrapping them here. An
    # HTML wrapper was tried first and the app's markup closed it early, so
    # body ended up with seven grid children instead of two.
    html = html.replace("</head>", STAGE + "</head>", 1)
    html = html.replace("</body>", '\n<aside id="famDb"></aside>\n</body>', 1)

    OUT.write_text(html, encoding="utf-8")
    return OUT


def build_artifact(html: str) -> pathlib.Path:
    head = re.search(r"<head[^>]*>(.*?)</head>", html, re.S)
    body = re.search(r"<body[^>]*>(.*?)</body>", html, re.S)
    if not head or not body:
        raise SystemExit("could not split the document - has the shell changed?")
    head_inner = re.sub(r"<meta[^>]*charset[^>]*>", "", head.group(1))
    head_inner = re.sub(r"<meta[^>]*viewport[^>]*>", "", head_inner)
    OUT_ARTIFACT.write_text(head_inner.strip() + "\n" + body.group(1).strip(), encoding="utf-8")
    return OUT_ARTIFACT


if __name__ == "__main__":
    path = build()
    art = build_artifact(path.read_text(encoding="utf-8"))
    for f in (path, art):
        print(f"{f}  ({f.stat().st_size / 1024:.0f} KB)")
