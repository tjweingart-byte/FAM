"""The iOS app (`ios/FAM`) asks for what the server has.

The Swift was written without a compiler to hand (PROBLEMS.md §538). A
compiler would not catch these anyway: a path that is not a route, a field
the server does not send, or a request the waitlist refuses all fail on a
phone, in review. So CI checks that every `/api/v1/...` path routes with the
method the app uses, that every field the app decodes is in the server's
real answer, and that the requests the waitlist must let through still are.
"""
from __future__ import annotations

import inspect
import re
import sys
from pathlib import Path
from urllib.parse import urlencode

from fastapi.testclient import TestClient
from starlette.requests import Request

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import app as appmod  # noqa: E402
import topics as topics_mod  # noqa: E402
from config import BROWSE_MINUTES  # noqa: E402

SWIFT = ROOT / "ios" / "FAM" / "FAM"
API = SWIFT / "API.swift"


def _api() -> str:
    return API.read_text()


def _snake(name: str) -> str:
    return re.sub(r"(?<!^)([A-Z])", r"_\1", name).lower()


def _fields(struct: str) -> set[str]:
    body = re.search(r"struct %s:[^{]*\{(.*?)\n\}" % struct, _api(), re.S)
    assert body, f"no struct {struct} in API.swift"
    return {_snake(m) for m in re.findall(r"^    let (\w+):", body.group(1), re.M)}


_LITERAL = r'"(api/v1/[^"]*)"(\s*\+\s*\w+)?'


def _norm(path: str, tail: str | None = None) -> str:
    """`api/v1/mixes/\\(id)/open` and `"api/v1/mixes/" + id` as the route
    template they hit: every interpolated or appended part is `{}`."""
    path = re.sub(r"\\\([^)]*\)", "{}", path)
    if tail:
        path += "{}"
    return path


def _route(path: str) -> str:
    """A server route with its parameters written `{}`."""
    return re.sub(r"\{[^}]*\}", "{}", path)


def _calls() -> set[tuple[str, str]]:
    """(method, path) for every call the app makes."""
    found = set()
    for verb, lit, tail in re.findall(r'(?:send|sendQuery)\("(GET|POST|DELETE|PATCH)", ' + _LITERAL, _api()):
        found.add((verb, _norm(lit, tail)))
    for lit, tail in re.findall(r'(?:request\("GET", |\bget\()' + _LITERAL, _api()):
        found.add(("GET", _norm(lit, tail)))
    return found


def test_every_path_the_app_names_routes():
    paths = {_norm(lit, tail) for lit, tail in re.findall(_LITERAL, _api())}
    routes = {_route(getattr(r, "path", "")) for r in appmod.app.routes}
    missing = sorted(p for p in paths if "/" + p.replace("api/v1/", "api/") not in routes)
    assert not missing, missing


def test_every_call_routes_with_its_method():
    calls = _calls()
    assert ("GET", "api/v1/myfam") in calls and ("DELETE", "api/v1/account") in calls, calls
    assert ("PATCH", "api/v1/mixes/{}") in calls and ("POST", "api/v1/mixes/{}/open") in calls, calls
    routes = {(m, _route(r.path)) for r in appmod.app.routes
              for m in (getattr(r, "methods", None) or ())}
    missing = sorted((m, p) for m, p in calls
                     if (m, "/" + p.replace("api/v1/", "api/")) not in routes)
    assert not missing, missing


def test_signup_says_the_terms_were_agreed():
    body = re.search(r"func signUp.*?\n    \}", _api(), re.S).group(0)
    assert '"accept_terms": true' in body
    assert '"want_token": true' in body


def test_the_listener_fields_are_sent(monkeypatch):
    monkeypatch.setattr(appmod, "_read_limit", lambda request: None)
    monkeypatch.setattr(appmod, "_rate_limit", lambda request: None)
    c = TestClient(appmod.app)
    headers = {"X-FAM-Client": "ios/1.0.0+2"}
    signup = c.post("/api/v1/auth/signup", headers=headers, json={
        "email": "ios-contract@example.com", "password": "password12",
        "accept_terms": True, "want_token": True}).json()
    fields = _fields("Listener")
    # `activation_needed`, `waitlist` and `home` are `/me`'s alone (§411);
    # a sign-up decodes them nil.
    # `email_private_relay` (§959) is `/me`'s and a provider sign-in's, as
    # `joined_with_provider` is (§960); `moved` is the let-in link's alone.
    mine = {"activation_needed", "waitlist", "home", "password_needed", "email_private_relay",
            "joined_with_provider", "moved"}
    assert fields - mine <= set(signup), sorted(fields - mine - set(signup))
    token = signup["session_token"]
    me = c.get("/api/v1/auth/me", headers={**headers, "Authorization": "Bearer " + token}).json()
    required = fields - {"session_token", "display_name", "status", "moved"}
    assert required <= set(me), sorted(required - set(me))
    # A phone that has no session asks too, and must still decode.
    guest = TestClient(appmod.app).get("/api/v1/auth/me", headers=headers).json()
    assert {"user_id", "email", "authenticated"} <= set(guest)


def test_rails_and_tiles_decode():
    # The endpoint adds these to every tile (`/api/myfam`: cached, the
    # friends who listened); the app decodes them leniently.
    added = {"cached", "friends_listened", "friends_faces"}
    source = inspect.getsource(appmod)
    for name in added:
        assert f'"{name}"' in source, name
    tile = topics_mod.TOPIC_BANK[0].as_dict()
    # `why` is the feed's own (§696, `topics.feed`): only on a Made-for-you
    # tile that is there for a followed topic; the app decodes it leniently.
    assert 'tile["why"] = label' in inspect.getsource(topics_mod)
    added = added | {"why"}
    # `related` / `filler` likewise, on a Made-for-you tile only (§713);
    # `card` on a followed team's game alone (§720, `topics.score_cards`).
    topics_source = inspect.getsource(topics_mod)
    # `related` is no longer sent (§886); an installed app decodes it
    # leniently, so its absence draws nothing.
    assert 'tile["filler"] = FILLER_LABEL' in topics_source
    assert 'd["card"] = card' in topics_source
    # `league` on a game card alone (§734, the card's top right).
    assert 'd["league"] = league_label(_league_of(t))' in topics_source
    added = added | {"related", "filler", "card", "league"}
    # A card's short title and line (§747), written beside the whole ones by
    # `app._short_cards` at the request, so after the contract was recorded.
    assert 'tile["card_title"] = startup.short_title(' in (ROOT / "app.py").read_text()
    added = added | {"card_title", "card_angle"}
    assert _fields("Tile") - added <= set(tile), sorted(_fields("Tile") - added - set(tile))
    # `shelf` is on a followed topic's own row alone (§713, `shelves=1`).
    assert '"shelf": True' in topics_source
    assert _fields("Rail") <= {"key", "title", "topics", "empty_reason", "has_circle", "shelf"}


def test_rails_answer_has_sections(monkeypatch):
    monkeypatch.setattr(appmod, "_read_limit", lambda request: None)
    page = TestClient(appmod.app).get("/api/v1/myfam",
                                      headers={"X-FAM-Client": "ios/1.0.0+2"}).json()
    assert "sections" in page
    for section in page["sections"]:
        # `has_circle` is the friends rail's alone; `shelf` a followed
        # topic's "More X" row's alone (§713, `topics.feed`).
        assert _fields("Rail") - {"has_circle", "shelf"} <= set(section), section.keys()


def test_the_browse_length_is_the_servers():
    kept = re.search(r"static let browseMinutes = ([0-9.]+)", _api())
    assert kept and float(kept.group(1)) == BROWSE_MINUTES


def test_a_waiting_listener_may_play_the_samples(monkeypatch):
    body = re.search(r"func sampleAudio.*?\n    \}", _api(), re.S).group(0)
    items = dict(re.findall(r'URLQueryItem\(name: "(\w+)", value: ([^)]+?)\)', body))
    assert items.get("cached_only") == '"true"'
    q = "how does a heat pump work"
    values = {k: (q if v == "query" else
                  str(BROWSE_MINUTES) if v.startswith("Self.minutes") else v.strip('"'))
              for k, v in items.items()}
    monkeypatch.setattr(appmod, "_welcome_episodes", lambda: [{"query": q}])
    monkeypatch.setattr(appmod, "_audio_is_kept", lambda query, minutes: True)
    request = Request({"type": "http", "method": "GET", "path": "/api/audio",
                       "query_string": urlencode(values).encode(), "headers": []})
    assert appmod._welcome_sample_request(request), values


def test_a_tile_names_its_surface_and_topic():
    body = re.search(r"func audio\(query.*?\n    \}", _api(), re.S).group(0)
    assert 'name: "surface"' in body and 'name: "topic_id"' in body
    # Opus as the web asks (decision 3, §242), and a replay may be a link
    # to its kept file (§252); the player falls back to PCM by itself.
    assert '"fmt", value: "opus"' in body and '"link", value: "1"' in body
    player = (SWIFT / "Player.swift").read_text()
    assert 'fmt: "pcm"' in player and "link_failed" in player
    model = (SWIFT / "AppModel.swift").read_text()
    assert 'surface: "myfam"' in model and 'surface: "search"' in model


def test_trending_searches_decode(monkeypatch):
    monkeypatch.setattr(appmod, "_read_limit", lambda request: None)
    fields = _fields("TrendingSearch")
    # `spelled`: the question as the speller would send it, for a chip with
    # no title (`deriveTitleFromPrompt(spelled || query)`).
    assert fields == {"query", "title", "minutes", "spelled"}, fields
    # What the handler appends for each search, read from its source so an
    # empty deployment still checks the shape.
    import inspect
    source = inspect.getsource(appmod.trending_searches)
    for name in fields:
        assert f'"{name}":' in source or f'["{name}"]' in source, name
    page = TestClient(appmod.app).get("/api/v1/searches/trending",
                                      headers={"X-FAM-Client": "ios/1.0.0+2"}).json()
    assert "searches" in page


def test_the_loading_screen_keeps_the_webs_clock():
    """The five steps' timings are the web's (§148, §263), read from
    static/index.html, so the two screens cannot drift apart."""
    web = (ROOT / "static" / "index.html").read_text()
    swift = (SWIFT / "Views" / "LoadingView.swift").read_text()
    pairs = {
        "GEN_STEP_MIN_MS": "stepMin",
        "GEN_STEP_FIRST_MIN_MS": "firstStepMin",
        "GEN_STEP_POLL_MS": "poll",
        "GEN_STEP_FIRST_POLL_MS": "firstPoll",
        "GEN_STEP_LAST_BEAT_MS": "lastBeat",
        "GEN_MIN_VISIBLE_MS": "minVisible",
    }
    for js, name in pairs.items():
        ms = re.search(r"var %s = (\d+);" % js, web)
        assert ms, js
        seconds = re.search(r"static let %s: TimeInterval = ([0-9.]+)" % name, swift)
        assert seconds, name
        assert abs(float(seconds.group(1)) * 1000 - int(ms.group(1))) < 1e-6, (js, name)
    # The same five labels, in the same order.
    labels = re.findall(r'<li data-step="\d"><span class="fam-step-dot">.*?</span><span>([^<]+)</span></li>',
                        web)
    assert labels and all(f'"{label}"' in swift for label in labels), labels


def test_the_loading_screen_gives_up_as_the_web_does():
    """§497: the give-up time and its two sentences are the web's, and the
    voice's own wait is a field `/api/progress` really sends."""
    web = (ROOT / "static" / "index.html").read_text()
    swift = (SWIFT / "Views" / "LoadingView.swift").read_text()
    for js, name in {"GEN_QUIET_MS": "quiet", "GEN_VOICE_MARGIN_MS": "voiceMargin"}.items():
        ms = re.search(r"var %s = (\d+);" % js, web)
        seconds = re.search(r"static let %s: TimeInterval = ([0-9.]+)" % name, swift)
        assert ms and seconds, (js, name)
        assert abs(float(seconds.group(1)) * 1000 - int(ms.group(1))) < 1e-6, (js, name)
    for js in ("GEN_SERVER_SILENT", "GEN_VOICE_SLOW"):
        words = re.search(r'var %s = "([^"]+)";' % js, web)
        assert words and f'"{words.group(1)}"' in swift, js
    assert "let voiceWait: Double?" in _api()
    assert "voice_wait=_voice_wait()" in (ROOT / "app.py").read_text()


def test_progress_asks_about_the_same_episode_as_the_audio():
    """`/api/progress` is keyed like the audio request: the same fields."""
    def names(fn: str) -> set[str]:
        body = re.search(r"func %s\(.*?\n    \}" % fn, _api(), re.S).group(0)
        return set(re.findall(r'URLQueryItem\(name: "(\w+)"', body))
    # `fmt` is how to send it and `own` whose words they are; neither is the key.
    # `fmt` is how to send it, `own` whose words, `cached_only` a replay;
    # none of them changes which episode it is.
    # `episode` names a kept episode to replay exactly (§173, §288): it
    # never writes, so the loading screen has nothing to ask about it.
    # `ask_reading` lets the server ask which reading of a name is meant
    # (300, §426); the reading chosen (`reading`) is part of the key, so
    # both requests carry that.
    # searchFAM's four are not the key either (`pipeline.key_for`): `voice`
    # and `voice_picked` choose how it is spoken, not what is written (the
    # loading screen's marks are the script's); `private` decides where it
    # is filed, not which episode; `attach` makes an episode with no key at
    # all, and `/api/progress` takes no attachments - the web's
    # `trackGenSteps` sends exactly these same fields.
    # `link` asks for a replay's kept file instead of a stream (§252).
    not_key = {"fmt", "link", "own", "cached_only", "episode", "ask_reading",
               "voice", "voice_picked", "private", "attach",
               # §656: which mix it plays from - counted, never the key.
               "mix",
               # §693: which episode a Go Deeper follows - what the writer
               # is shown, never the key (`context` names the parent).
               "heard"}
    assert names("audio") - not_key == names("progress"), (names("audio"), names("progress"))


def test_the_players_side_channels_decode_what_the_server_sends():
    """Every field the player decodes from /api/next, /api/sources,
    /api/transcript, /api/episode/card, /api/saved and /api/share is a key
    the server writes somewhere - a renamed key would fail on a phone."""
    server = "\n".join(p.read_text() for p in ROOT.glob("*.py"))
    for struct in ("NextThread", "Sources", "SourceItem", "Transcript", "EpisodeCard",
                   "SavedState", "SharedLink", "NextUpPage",
                   # A refused episode: "Which one do you mean?" and the limit
                   # screen (§426, `showLimitReached`).
                   "AudioRefusal", "QuotaVerdict",
                   # A replay answered with a link to its kept Opus (§252).
                   "AudioLinkBody",
                   # A shared /s/ link opened in the app (decision 5), and the
                   # bank's tags for Recommended topics (`itemTags`).
                   "SharePayload", "BankTopic", "BankPage",
                   # DailyFAM: View more, Pick up, the faces row, the library.
                   "SectionPage", "TileGroup", "PickUpPage", "PickUpThread", "PickUpResume",
                   "SavedPage", "SavedItem", "CirclePage", "CirclePerson", "CircleMe", "Story",
                   # The story editor's layout, its stickers and @tags (§213, §297).
                   "StoryStyle", "StorySticker", "StoryTag",
                   "CatalogPage", "CatalogEpisode", "FriendFace", "RailsPage",
                   # Friends who listened, on the player (§543, `/api/listened`).
                   "ListenedPage",
                   # myFAM: mixes, the catalogue, sharing, push, the episode's topic.
                   "Mix", "MixItem", "MixPerson", "MixOwner", "RecommendedTopics", "Catalogue",
                   "Subject", "MixInvite", "MixShare", "ShareTarget", "PushStatus", "EpisodeTopic",
                   # A story card handed to Instagram or Snapchat (§558), and the
                   # notification choices on /api/push and /api/push/prefs (§562).
                   "StoryHandoff", "PushPrefs", "PushPrefsAnswer",
                   "ProfileSummary", "ProfileInterest",
                   # What changed since you last listened (§545): R5 on the
                   # card, Q5's bubbles inside the mix.
                   "MixSignal", "MixSince", "MixSinceSide",
                   # The category chips and panel on the myFAM tab (§500).
                   "CategoriesPage", "CategoryFacet", "CategoryNode", "CategoryEpisodes",
                   "CategorySub", "CategoryEpisode",
                   # Mixes | Categories' list and the morning dot (§550).
                   "CategoryChild", "FreshMixes",
                   # Messages, friends and a friend's profile (§213, §282, §285).
                   "InboxPage", "InboxThread", "ChatMember", "ChatMessage", "ChatSender",
                   "NoticeGroup", "ChatPage", "ChatWith", "SentMessage", "GroupAnswer",
                   "UnreadAnswer", "NoticePage", "FollowPerson", "FriendsPage", "FollowCounts",
                   "FollowAnswer", "PeoplePage", "PersonPage", "PersonMix", "PersonVibe",
                   "PersonFriend", "ProfileEcho",
                   # A grid vibe as posts: the line, likes, who heard it and
                   # the replies under it (§547, `vibe-posts`).
                   "VibePostsPage", "VibePostPerson", "VibePost", "VibePostLine",
                   "VibePostHeard", "VibeReply", "VibeRepliesPage", "VibeLikeAnswer",
                   # YourFAM: the hub, Settings, Edit profile, Saved for Later,
                   # the listening history and My Vibe (`op-profile-hub`).
                   "AccountInfo", "MyProfile", "MyVibe", "ProfileMix", "MyPreferences",
                   "PlaceInfo", "FacetLabel", "ResetStatus", "ResetStarted", "Activation",
                   "ActivationGender", "ActivationHelp", "ActivationCounting", "CountingNotice",
                   "ActivationAnswer", "PlansPage", "PlanTier", "PlanLimit", "VoicesPage",
                   "VoiceOption", "SavedShelf", "SavedFolder", "FolderAnswer", "HistoryPage",
                   "HistoryItem", "VibesPage", "VibeRow",
                   # searchFAM: the speller, attachments, trending searches.
                   "SpellAnswer", "AttachedFile", "TrendingSearch",
                   # The loading screen: the give-up time and the server's note
                   # (§497, `genStatusNote`).
                   "ServerHealth", "ServerHealthEnvironment",
                   "ServerHealthCredentials",
                   # The front door: the waitlist's status page (decision 2),
                   # its friend search, the client's status and the Terms (§228).
                   "WaitlistMe", "WaitlistFamPerson", "WaitlistDetails", "WaitlistPeople",
                   "WaitlistPerson", "WaitlistAdded", "ClientStatus", "TermsState",
                   "ConsentTermsPage"):
        body = re.search(r"struct %s:[^{]*\{(.*?)\n\}" % struct, _api(), re.S)
        assert body, struct
        for field in {_snake(m) for m in re.findall(r"^    let (\w+):", body.group(1), re.M)}:
            assert f'"{field}"' in server, (struct, field)


def test_listening_is_recorded_like_the_web():
    """The taste model hears iOS: complete at 85%, skip, progress, history."""
    now = (SWIFT / "NowPlaying.swift").read_text()
    web = (ROOT / "static" / "index.html").read_text()
    share = re.search(r"var FINISHED_SHARE = ([0-9.]+);", web).group(1)
    assert f"static let finishedShare = {share}" in now
    for kind in ('"complete"', '"skip"', '"search"'):
        assert kind in now, kind
    assert "api.noteResume(" in now and "api.noteListen(" in now


def test_provider_sign_in_sends_what_the_server_reads():
    """Sign in with Apple / Google: every body field is a ProviderRequest
    field, the token is asked for, and Apple's one-time code is passed so
    deleting the account can revoke it (5.1.1(v))."""
    body = re.search(r"func signIn\(provider:.*?\n    \}", _api(), re.S).group(0)
    sent = set(re.findall(r'"(\w+)":', body)) | set(re.findall(r'body\["(\w+)"\]', body))
    fields = set(appmod.ProviderRequest.model_fields)
    assert sent <= fields, sorted(sent - fields)
    assert {"provider", "id_token", "nonce", "accept_terms", "authorization_code", "want_token",
            # Apple's name, handed to the app once (§959, D9).
            "full_name"} <= sent
    swift = (SWIFT / "Views" / "ProviderSignIn.swift").read_text()
    # Apple is sent the hash of the nonce; the server gets the raw value.
    assert "request.nonce = Self.sha256(appleNonce)" in swift
    assert 'send(provider: "apple", token: token, nonce: appleNonce' in swift


def test_sign_in_methods_decode_what_the_account_sends(monkeypatch):
    """YourFAM's Sign-in methods read `/api/account`; linking is a provider
    sign-in while signed in, and unlinking is DELETE /api/account/identity."""
    monkeypatch.setattr(appmod, "_read_limit", lambda request: None)
    monkeypatch.setattr(appmod, "_rate_limit", lambda request: None)
    c = TestClient(appmod.app)
    headers = {"X-FAM-Client": "ios/1.0.0+2"}
    token = c.post("/api/v1/auth/signup", headers=headers, json={
        "email": "ios-methods@example.com", "password": "password12",
        "accept_terms": True, "want_token": True}).json()["session_token"]
    page = c.get("/api/v1/account", headers={**headers, "Authorization": "Bearer " + token}).json()
    assert _fields("AccountInfo") <= set(page), sorted(_fields("AccountInfo") - set(page))
    assert page["has_password"] is True
    assert [i["provider"] for i in page["identities"]] == ["email"]
    server = "\n".join(p.read_text() for p in ROOT.glob("*.py"))
    for field in _fields("Identity"):
        assert f'"{field}"' in server, field
    assert ("DELETE", "api/v1/account/identity") in _calls()
    model = (SWIFT / "AppModel.swift").read_text()
    assert "func link(provider:" in model and "acceptTerms: false" in model


def test_a_mix_plays_as_the_web_plays_it():
    """A mix's episode is today's edition on the `dailyfam` surface, at the
    item's own length, dated by the server's prompt when it sends one; its
    loading screen is the glide (§509), and a reorder writes the whole list
    once while add/remove are operations (§498)."""
    model = (SWIFT / "AppModel.swift").read_text()
    mixes = (SWIFT / "Mixes.swift").read_text()
    assert 'surface: "dailyfam"' in model
    assert "minutes: item.minutes" in model
    assert "LoadingModel.Glide(" in model
    assert 'replacingOccurrences(of: "{date}"' in mixes
    assert "item.prompt.isEmpty && !item.dailyPrompt.isEmpty" in mixes
    views = "\n".join(p.read_text() for p in (SWIFT / "Views").glob("Mix*.swift"))
    assert '["topic_ids": items.map(\\.entry)]' in views
    # Add / remove are operations, shown on the tap (§642, `setTopic`).
    assert '[add ? "add" : "remove": [topic]]' in mixes
    assert "mixes.setTopic(mix: id, topic: topicID, add: adding)" in views
    assert '["remove": [item.id]]' in model
    # The server's mix fields the app reads are the ones it writes.
    server = "\n".join(p.read_text() for p in ROOT.glob("*.py"))
    for name in ("listen_at", "listen_tz", "people", "role", "joint", "source_id"):
        assert f'"{name}"' in server, name


def test_the_subject_icons_are_the_webs():
    """`SubjectIcons.swift` is generated from the web's `CAT_ICONS`; a change
    to either without the other fails here."""
    import subprocess
    run = subprocess.run([sys.executable, str(ROOT / "tools" / "ios_icons.py"), "--check"],
                         capture_output=True, text=True)
    assert run.returncode == 0, run.stderr


def test_the_topic_screen_and_story_cards_decode(monkeypatch):
    """The Topic screen behind every interest chip reads `/api/interest`, and
    the share sheets' story cards come from the `card` the share answers carry
    (an SVG the app rasterises to a PNG)."""
    monkeypatch.setattr(appmod, "_read_limit", lambda request: None)
    monkeypatch.setattr(appmod, "_rate_limit", lambda request: None)
    c = TestClient(appmod.app)
    headers = {"X-FAM-Client": "ios/1.0.0+2"}
    page = c.get("/api/v1/interest", headers=headers,
                 params={"id": "f:nfl", "label": "NFL", "filter": "latest", "offset": 0}).json()
    assert _fields("InterestPage") <= set(page), sorted(_fields("InterestPage") - set(page))
    friends = c.get("/api/v1/interest", headers=headers,
                    params={"id": "f:nfl", "label": "NFL", "filter": "friends"}).json()
    assert "reason" in friends and "episodes" in friends
    src = inspect.getsource(appmod.interest_episodes)
    for field in _fields("InterestCard") | _fields("InterestVibedBy"):
        assert f'"{field}"' in src or f"{field}=" in src, field
    share = c.post("/api/v1/share", headers=headers,
                   json={"query": "why is the sky blue", "minutes": 1.5, "title": "Sky"}).json()
    assert _fields("SharedLink") <= set(share), sorted(_fields("SharedLink") - set(share))
    from urllib.parse import urlsplit
    where = urlsplit(share["card"])
    card = c.get(where.path + ("?" + where.query if where.query else ""), headers=headers)
    assert card.status_code == 200 and "<svg" in card.text
    assert '"card"' in inspect.getsource(appmod.share_mix)


def test_hey_fam_hears_what_the_web_hears():
    """`WakeListener`'s phrase is the web's `WAKE_PHRASE` (§158): the same
    greetings and the same spellings of the name."""
    web = (ROOT / "static" / "index.html").read_text()
    found = re.search(r"var WAKE_PHRASE = /\\b\(\?:([^)]*)\)\[\\s,\.!\]\+\(\?:([^)]*)\)", web)
    assert found, "WAKE_PHRASE moved"
    swift = (SWIFT / "WakeWord.swift").read_text()
    for word in found.group(1).split("|") + found.group(2).split("|"):
        plain = word.replace("'?", "['\\u{2019}]?")
        assert plain in swift, word


def test_the_front_door_decodes_what_the_server_sends(monkeypatch, tmp_path):
    """Sign up is the waitlist's join (decision 1): its body is the join's
    fields and its answer carries a token; the status page (decision 2),
    the client's status and the Terms block decode what the server sends."""
    import accounts as accounts_mod
    import preferences as prefs_mod
    import social as social_mod
    import waitlist as waitlist_mod
    acc = accounts_mod.AccountStore(str(tmp_path / "accounts.db"))
    monkeypatch.setattr(appmod, "ACCOUNTS", acc)
    monkeypatch.setattr(appmod, "WAITLIST", waitlist_mod.Waitlist(acc))
    monkeypatch.setattr(appmod, "SOCIAL", social_mod.SocialStore(str(tmp_path / "social.db")))
    monkeypatch.setattr(appmod, "PREFS", prefs_mod.PreferenceStore(str(tmp_path / "prefs.db")))
    monkeypatch.setattr(appmod, "_read_limit", lambda request: None)
    monkeypatch.setattr(appmod, "_rate_limit", lambda request: None)
    body = re.search(r"func joinWaitlist.*?\n    \}", _api(), re.S).group(0)
    sent = set(re.findall(r'"(\w+)":', body))
    assert sent <= set(appmod.WaitlistJoinRequest.model_fields), sorted(sent)
    assert {"email", "password", "referral_code", "want_token"} <= sent
    # No terms box on the join (§749): asked once let in (`checkTerms`).
    assert "accept_terms" not in sent
    # §571: the join asks for a password by the server's own minimum, the
    # same number and sentence the web's page uses.
    import accounts as accounts_mod
    auth_view = (SWIFT / "Views" / "AuthView.swift").read_text(encoding="utf-8")
    card = (SWIFT / "Views" / "FrontDoor.swift").read_text(encoding="utf-8")
    for swift in (auth_view, card):
        assert f"password.count >= {accounts_mod.MIN_PASSWORD}" in swift
        assert f"Use at least {accounts_mod.MIN_PASSWORD} characters for your password." in swift
    c = TestClient(appmod.app)
    headers = {"X-FAM-Client": "ios/1.0.0+2"}
    joined = c.post("/api/v1/waitlist/join", headers=headers, json={
        "email": "ios-join@example.com", "referral_code": "",
        "accept_terms": True, "want_token": True}).json()
    assert {"user_id", "email", "authenticated", "session_token"} <= set(joined), joined
    auth = {**headers, "Authorization": "Bearer " + joined["session_token"]}
    me = c.get("/api/v1/waitlist/me", headers=auth).json()
    assert _fields("WaitlistMe") <= set(me), sorted(_fields("WaitlistMe") - set(me))
    assert _fields("WaitlistDetails") <= set(me["details"])
    people = c.get("/api/v1/waitlist/people", params={"q": "zz"}, headers=auth).json()
    assert "people" in people
    status = c.get("/api/v1/client-status", headers=headers).json()
    assert _fields("ClientStatus") <= set(status), status
    terms = c.get("/api/v1/consent", headers=auth).json()["terms"]
    assert _fields("TermsState") <= set(terms), terms
    who = c.get("/api/v1/auth/me", headers=auth).json()
    assert {"waitlist", "home"} <= set(who)


def test_the_surveys_decode_what_the_server_sends(monkeypatch):
    """§560 on iOS: the offer, every survey's questions, and the answer the
    app sends (`Surveys.swift` `payload`) is one the server keeps."""
    import surveys as surveys_mod

    monkeypatch.setattr(appmod, "_read_limit", lambda request: None)
    monkeypatch.setattr(appmod, "_rate_limit", lambda request: None)
    c = TestClient(appmod.app)
    headers = {"X-FAM-Client": "ios/1.0.0+2"}
    token = c.post("/api/v1/auth/signup", headers=headers, json={
        "email": "ios-survey@example.com", "password": "password12",
        "accept_terms": True, "want_token": True}).json()["session_token"]
    auth = {**headers, "Authorization": "Bearer " + token}
    offer = c.post("/api/v1/surveys/offer", headers=auth, json={"moment": "episode_end"}).json()
    assert _fields("SurveyOffer") <= set(offer)
    survey = offer["survey"]
    assert _fields("Survey") <= set(survey), sorted(_fields("Survey") - set(survey))
    # Every key a question carries is one the app decodes (the rest would be
    # silently lost), and every field the app requires is sent.
    question_fields = _fields("SurveyQuestion")
    for sid in surveys_mod.SURVEYS:
        for q in surveys_mod.definition(sid)["questions"]:
            assert set(q) <= question_fields, (sid, sorted(set(q) - question_fields))
            assert {"id", "kind", "text"} <= set(q)
            for o in q.get("options", []):
                assert _fields("SurveyOption") == set(o)
            if "show_if" in q:
                assert set(q["show_if"]) == {"question", "in"}
            # The decoder's snake-case conversion would rename a detail key
            # with an underscore; none has one.
            assert all("_" not in k for k in q.get("detail", {}))
    # What `payload` sends: option ids, a list, a number, a box.
    r = c.post("/api/v1/surveys/answer", headers=auth, json={
        "survey": "episode", "build": "ios/1.0.0+2",
        "answers": {"rating": {"pick": "meh"}, "off": {"pick": ["name"], "text": "Saquon"}},
        "episode": {"id": "abc", "title": "Why the Eagles lost"}})
    assert r.status_code == 200, r.text
    r = c.post("/api/v1/surveys/answer", headers=auth, json={
        "survey": "day3", "answers": {"routine": {"pick": 7}, "role": {"text": "Coach"}}})
    assert r.status_code == 200, r.text
    assert c.post("/api/v1/surveys/dismiss", headers=auth,
                  json={"survey": "wrap"}).status_code == 200
    # The app's calls are the routes it names.
    api = _api()
    for path in ("api/v1/surveys/offer", "api/v1/surveys/answer", "api/v1/surveys/dismiss"):
        assert f'"POST", "{path}"' in api, path


def test_the_notification_choices_decode_what_the_server_sends(monkeypatch):
    """§562 on iOS: `/api/v1/push` carries `prefs` for an account, POST
    `/api/v1/push/prefs` answers with them, and every key the app decodes is
    one the server sends. iPhone delivery (APNs) comes after 1.0, so the app
    says so wherever a choice only reaches a browser (`iPhoneLater`)."""
    monkeypatch.setattr(appmod, "_read_limit", lambda request: None)
    monkeypatch.setattr(appmod, "_rate_limit", lambda request: None)
    c = TestClient(appmod.app)
    headers = {"X-FAM-Client": "ios/1.0.0+2", "X-FAM-TZ": "America/New_York"}
    token = c.post("/api/v1/auth/signup", headers=headers, json={
        "email": "ios-push@example.com", "password": "password12",
        "accept_terms": True, "want_token": True}).json()["session_token"]
    auth = {**headers, "Authorization": "Bearer " + token}
    status = c.get("/api/v1/push", headers=auth).json()
    assert _fields("PushStatus") <= set(status) | {"subscribed"}, status
    assert _fields("PushPrefs") == set(status["prefs"]), status["prefs"]
    r = c.post("/api/v1/push/prefs", headers=auth, json={
        "daily": True, "daily_at": "07:00", "tz": "America/New_York"})
    assert r.status_code == 200, r.text
    answer = r.json()
    assert _fields("PushPrefsAnswer") <= set(answer)
    assert answer["prefs"]["daily_at"] == "07:00"
    assert answer["prefs"]["daily_source"] == "chosen"
    for name in ("breaking", "finals", "daily"):
        r = c.post("/api/v1/push/prefs", headers=auth, json={name: False})
        assert r.status_code == 200 and r.json()["prefs"][name] is False, r.text
    assert ("POST", "api/v1/push/prefs") in _calls()
    mixes = (SWIFT / "Mixes.swift").read_text()
    assert 'static let iPhoneLater = "Notifications on iPhone come in a later version."' in mixes
    settings = (SWIFT / "Views" / "SettingsView.swift").read_text()
    web = (ROOT / "static" / "index.html").read_text()
    times = re.search(r'\[("06:30"[^\]]*)\]\.forEach', web).group(1)
    assert "static let times = [" + times + "]" in settings
    assert "MixesModel.iPhoneLater" in settings


def test_mix_rows_show_todays_episode_title_570():
    """§570 on the iPhone: a mix row reads the server's `episode_title`
    (today's episode) with the topic under it, and the player opens on it;
    the topic's `title` is still what a whole-list write sends back."""
    import inspect
    assert '"episode_title"' in inspect.getsource(appmod._mix_episode_titles)
    api = (SWIFT / "API.swift").read_text()
    assert "let episodeTitle: String" in api
    assert "episodeTitle.isEmpty ? title : episodeTitle" in api
    assert '["query": query, "title": title]' in api
    view = (SWIFT / "Views" / "MixView.swift").read_text()
    assert "Text(item.shownTitle)" in view
    assert 'item.title + (who.isEmpty ? "" : " \\u{00B7} " + who)' in view
    model = (SWIFT / "AppModel.swift").read_text()
    assert "!item.episodeTitle.isEmpty ? item.episodeTitle" in model


# --- Build 7 (§584) ---------------------------------------------------------

def _swift(*parts: str) -> str:
    return (SWIFT.joinpath(*parts)).read_text()


def _listen_page() -> str:
    return (ROOT / "static" / "listen.html").read_text()


def test_a_shared_episode_plays_before_the_app_is_open_584(monkeypatch):
    """A `/s/` link opened by somebody signed out or on the waitlist plays on
    the listen page's own screen, not held until they are let in; its words
    are the page's, and its audio is the request the gate lets through."""
    links = _swift("AppLinks.swift")
    assert "if stage == .signedOut || stage == .waiting, case .episode = link {" in links
    assert "openSharedListenIfHeld()" in links
    assert "api.sharedEpisode(id)" in links and "api.shareOpened(id)" in links
    # Exactly the shared length (1.5 stays 1.5), the share surface, nothing else.
    assert ('api.audio(query: share.question, minutes: share.minutes, surface: "share")'
            in links)
    root = _swift("FAMApp.swift")
    assert "SharedListenLayer()" in root and "model.stageSettled()" in root
    assert "model.askSignUp" in _swift("Views", "FrontDoor.swift")
    view = _swift("Views", "SharedListenView.swift")
    page = _listen_page()
    for words in ["Shared with you", "A FAM episode", "Nothing to play",
                  "This link has expired", " min listen", "Want to hear more?",
                  "This is one episode. FAM makes them about anything you ask.",
                  "Ask your own question", "Browse episodes",
                  "FAM makes an episode about anything you ask.",
                  "Ask FAM anything of your own and it will make you an episode."]:
        assert words in page, words
        assert words in view, words
    assert "Create your own episodes on FAM &rarr;" in page
    assert "Create your own episodes on FAM \\u{2192}" in view
    for words in ["Starting the episode", "That", "s the episode.",
                  "That episode could not be played just now."]:
        assert words in page and words in links, words
    assert "FAMAPI.minutes(share.minutes)" in view
    # The request the app builds for that tap passes the waitlist's gate.
    body = re.search(r"func audio\(query.*?\n    \}", _api(), re.S).group(0)
    assert 'URLQueryItem(name: "fmt", value: "opus")' in body
    monkeypatch.setattr(appmod.SHARES, "is_shared",
                        lambda q, minutes: q == "why is the sky blue" and minutes == "1.5")
    values = {"q": "why is the sky blue", "minutes": "1.5", "fmt": "opus",
              "link": "1", "surface": "share"}
    request = Request({"type": "http", "method": "GET", "path": "/api/audio",
                       "query_string": urlencode(values).encode(), "headers": []})
    assert appmod._shared_episode_request(request)
    # Swift's `FAMAPI.minutes(1.5)` is "1.5", never "1".
    assert "value == value.rounded() ? String(Int(value)) : String(value)" in _api()
    read = Request({"type": "http", "method": "GET", "path": "/api/share/abc123",
                    "query_string": b"", "headers": []})
    assert appmod._shared_episode_request(read)


def test_settings_password_note_is_the_webs_584():
    """Settings' note under the account rows is `passwordSettingsNote()`:
    it depends on `has_password` and on `/api/auth/reset`'s `available`."""
    web = (ROOT / "static" / "index.html").read_text()
    settings = _swift("Views", "SettingsView.swift")
    for words in ["Set a password so you can sign back in on any device",
                  "; password reset isn\\u2019t available yet. ",
                  "Password reset isn\\u2019t available yet, so keep your password somewhere safe. "]:
        assert words in web, words
        assert words.replace("\\u2019", "\\u{2019}") in settings, words
    assert "resetReady = (try? await model.api.resetStatus())?.available ?? false" in settings
    assert "passwordNote(hasPassword: you.account?.hasPassword, resetReady: resetReady)" in settings
    assert 'fetch("/api/auth/reset")' in web


def test_share_targets_are_keyed_as_the_server_keys_them_584():
    """`.convertFromSnakeCase` may rewrite a dictionary's keys; the share
    targets are put back to the server's snake_case wherever they are read,
    so `instagram_story` / `snapchat_story` reach the sheet's order and
    hand-off either way."""
    import sharing
    api = _api()
    assert "static func serverKeyed<Value>(" in api and "static func snakeKey(" in api
    assert api.count("targets = ShareTarget.serverKeyed(") == 2
    social = _swift("Views", "SocialShare.swift")
    for key in ("instagram_story", "snapchat_story"):
        assert key in inspect.getsource(sharing)
        assert f'"{key}"' in social

    def snake(key: str) -> str:  # SnakeKey, as written in Swift
        return re.sub(r"(?<!^)([A-Z])", r"_\1", key).lower()

    assert snake("instagramStory") == "instagram_story"
    assert snake("instagram_story") == "instagram_story"
    assert snake("sms") == "sms"


def ShareTarget_snake(key):
    """`ShareTarget.snakeKey` as the app runs it: an upper-case letter
    becomes "_" and its lower case."""
    out = ""
    for ch in key:
        if ch.isupper():
            out += ("_" if out else "") + ch.lower()
        else:
            out += ch
    return out


def test_every_server_keyed_dictionary_is_put_back_to_snake_case_584():
    """Audit 4: survey `detail` and the catalogue's `tag_parent` / `tag_labels`
    are dictionaries keyed by server ids. A future id with an underscore
    (`college_football`) must not come back camel-cased, so each goes
    through the same `serverKeyed` as the share targets."""
    api = _api()
    assert "static func serverKeyed<Value>(" in api
    assert "detail = ShareTarget.serverKeyed(" in api
    assert "tagParent = ShareTarget.serverKeyed(" in api
    assert "tagLabels = ShareTarget.serverKeyed(" in api
    # Every [String: ...] the app decodes is one of the known, normalised ones.
    decoded = re.findall(r"^    let (\w+): \[String: (\w+)\]\??", api, re.M)
    normalised = {"targets", "detail", "tagParent", "tagLabels", "products", "leagueMarks"}
    # §892: a stock page's `ranges` is keyed "1D" / "1W" / "1M" / "6M" - no
    # underscore for the decoder to touch, and `serverKeyed` would turn
    # "1D" into "1_d", so it is decoded as sent.
    assert "ranges = ShareTarget.serverKeyed(" not in api
    assert ShareTarget_snake("1D") != "1D"
    normalised |= {"ranges"}
    # §901: a team search row's `conferences` is keyed by chip ("NCAAF",
    # "NCAAM", "NCAAW") - no underscore, decoded as sent, as `ranges` is.
    assert "conferences = ShareTarget.serverKeyed(" not in api
    normalised |= {"conferences"}
    assert {name for name, _ in decoded} == normalised
    for name, _ in decoded:
        assert name in normalised or re.search(r"%s = ShareTarget\.serverKeyed\(" % name, api), name


def test_staging_ribbon_and_demo_badge_584():
    """A staging or zero-spend server's ribbon on every screen and the
    player's "not your episode" badge on a server with no working key."""
    web = (ROOT / "static" / "index.html").read_text()
    assert '(env.name === "staging" ? "Staging" : "Zero spend")' in web
    assert ">not your episode</span>" in web
    api = _api()
    assert '(environment?.name == "staging" ? "Staging" : "Zero spend") + " \\u{00B7} " + client' in api
    assert 'var demoMode: Bool { mode == "demo" || credentials?.state == "rejected" }' in api
    model = _swift("AppModel.swift")
    assert "envRibbon = health.ribbon(client: FAMAPI.client)" in model
    assert "demoMode = health.demoMode" in model
    ribbon = _swift("Views", "EnvRibbon.swift")
    assert 'Text("not your episode")' in ribbon
    assert "EnvRibbonWindow.show(words, dark:" in _swift("FAMApp.swift")
    assert "if model.demoMode {" in _swift("Views", "PlayerView.swift")
    health = TestClient(appmod.app).get("/api/v1/health").json()
    assert "mode" in health and "environment" in health


def test_an_empty_search_plays_the_demo_like_the_web_584():
    """Return in an empty box: the web's `generate("spacex")`, its title as
    the question, at the search page's Length, on searchFAM."""
    web = (ROOT / "static" / "index.html").read_text()
    assert 'if(!typed){ sendSearch("", ""); return; }' in web
    assert 'generate("spacex");' in web
    assert "spacex:{title:\"SpaceX Starship: This Week's Test Flight\"" in web
    model = _swift("AppModel.swift")
    assert "static let demoQuestion = \"SpaceX Starship: This Week's Test Flight\"" in model
    assert "EpisodeKey(query: Self.demoQuestion, minutes: minutes)" in model
    search = _swift("Views", "SearchView.swift")
    assert "guard !typed.isEmpty || !attach.isEmpty else { return }" not in search


# --- Build 7, the second audit (§584 addendum) -------------------------------

def test_a_shared_or_sample_play_leaves_no_full_player_behind_584():
    """A shared episode or a sample plays on its own screen: `onRelease`
    asks for no full player while one is active, and arriving from the
    front door or the status page clears any that was asked for."""
    model = _swift("AppModel.swift")
    release = model[model.index("loading.onRelease = {"):]
    release = release[:release.index("player.onFinished = {")]
    early = release.index("if !self.shareQuery.isEmpty || !self.sampleQuery.isEmpty { return }")
    assert early < release.index("if !inPlace { self.showPlayer = true }")
    assert "if !held && stage != .ready { showPlayer = false }" in model
    links = _swift("AppLinks.swift")
    assert "if sharedListen != nil || !shareQuery.isEmpty { showPlayer = false }" in links


def test_the_shared_screen_moves_and_reads_as_listen_html_584():
    view = _swift("Views", "SharedListenView.swift")
    page = _listen_page()
    # One motion: the play button to 0.95 over 120 ms `ease`; nothing else
    # squeezes, and the screen has no entrance.
    assert ".play:active{ transform:scale(0.95); }" in page
    assert "transition:transform 0.12s ease;" in page
    assert ".scaleEffect(configuration.isPressed ? 0.95 : 1)" in view
    assert ".timingCurve(0.25, 0.1, 0.25, 1, duration: 0.12)" in view
    assert ".buttonStyle(.press)" not in view
    assert view.count(".buttonStyle(ListenStillStyle())") == 3
    assert ".transition(" not in view
    # The bar seeks once, on release, and leaves a vertical drag to the scroll.
    bar = view[view.index("private var bar: some View {"):view.index("private var statusWords")]
    assert "player.seek(to:" in bar and ".onEnded" in bar
    changed = bar[bar.index(".onChanged"):bar.index(".onEnded")]
    assert "player.seek(" not in changed
    assert "abs(drag.translation.width) > abs(drag.translation.height)" in changed
    assert "minimumDistance: 0" not in bar
    # "--:--" for a dead link; the footnote at `.doors p`'s 13.5 with no gap.
    assert '<span id="len">--:--</span>' in page
    assert 'Text(nothing ? "--:--" : Self.clock(total))' in view
    assert ".doors p{\n    font-size:13.5px;" in page
    foot = view[view.index('Text("FAM makes an episode about anything you ask.")'):]
    assert ".font(FAMFont.body(13.5))" in foot[:200] and ".padding(.bottom, 14)" in foot[:400]
    # No waiting state: only the wordmark until the share is read.
    assert "if listen.loaded {" in view
    # The window's status bar is dark over it whatever the theme.
    app = _swift("FAMApp.swift")
    # `darkChrome` was the charcoal private search's, gone with it (§637).
    assert "model.sharedListenShown || FAMTheme.isDark(theme)" in app
    assert "EnvRibbonWindow.restyle(dark: dark)" in app
    assert "EnvRibbonWindow.reattach()" in app
    ribbon = _swift("Views", "EnvRibbon.swift")
    assert "static func restyle(dark: Bool)" in ribbon and "static func reattach()" in ribbon
    assert "setNeedsStatusBarAppearanceUpdate()" in ribbon


def test_links_for_somebody_signed_out_or_with_a_dead_share_584():
    """`/j/` signed out is the web's sheet; a dead `/s/` for a member is the
    listen page's expired state; a phone drawn ahead waits for `/api/auth/me`."""
    web = (ROOT / "static" / "index.html").read_text()
    words = "You’ve been invited to a joint playlist. Sign up or log in to add topics to it."
    assert words in web
    door = _swift("Views", "FrontDoor.swift")
    assert words.replace("’", "\\u{2019}") in door
    assert 'SheetAction(label: "Sign up") { go(.signUp) }' in door
    assert 'SheetAction(label: "Log in") { go(.logIn) }' in door
    links = _swift("AppLinks.swift")
    assert "askJoinSignIn = true" in links
    assert 'nowPlaying.say("This link has expired")' not in links
    assert "sharedListen = SharedListen(id: id, loaded: true, expired: true)" in links
    assert "if let who = self.whoTask { _ = await who.value }" in links
    model = _swift("AppModel.swift")
    assert "(stage == .ready && listen.expired)" in model
    # The status page's own cards go when a shared link arrives over them.
    assert ".onChange(of: model.sharedListen?.id) { _, id in" in door


def test_share_sheets_carry_the_webs_title_text_and_link_584():
    mix = _swift("Views", "MixView.swift")
    assert "shareItems = [ShareTextItem(text: text, subject: link.name), address]" in mix
    door = _swift("Views", "FrontDoor.swift")
    assert 'ShareTextItem(text: "Come get early access to FAM with me.", subject: "FAM")' in door
    waitlist = (ROOT / "static" / "waitlist.html").read_text()
    assert 'navigator.share({ title: "FAM", text: "Come get early access to FAM with me.", url: l })' in waitlist
    assert "func shareItems()" not in _swift("NowPlaying.swift")


def test_legal_links_in_sentences_open_in_the_apps_safari_584():
    parts = _swift("Views", "YouParts.swift")
    assert "struct InAppLinks: ViewModifier" in parts
    assert "SafariView(url: p.url)" in parts
    assert ".inAppLinks()" in _swift("Views", "AuthView.swift")
    assert ".inAppLinks()" in _swift("Views", "SettingsView.swift")


def test_the_front_door_words_are_the_webs_584():
    auth = _swift("Views", "AuthView.swift")
    web = (ROOT / "static" / "index.html").read_text()
    assert "New to FAM? <button" in web and ">Sign up</button>" in web
    assert '"Already on the list? Sign in" : "New to FAM? Sign up"' in auth
    assert "New here? Get early access" not in auth
    assert 'YouBackRow(title: making ? "" : "Log in")' in auth
    join = auth[auth.index("private var joinFields"):auth.index("private var loginFields")]
    assert 'label("Email")' not in join and 'label("Password")' not in join
    assert '.accessibilityLabel("Email")' in auth and '.accessibilityLabel("Password")' in auth
    assert "That password is too long." not in auth
    assert "if typed.count > 1024 { password = String(typed.prefix(1024)) }" in auth
    door = _swift("Views", "FrontDoor.swift")
    assert "That password is too long." not in door and 'Saving\\u{2026}" : "Set password"' not in door
    # Both of §619's boxes, one helper.
    assert "if typed.count > 1024 { text.wrappedValue = String(typed.prefix(1024)) }" in door
    assert ".font(FAMFont.body(15, month.earned ? .semibold : .regular))" in door
    assert ".fm-line{ margin-top:10px; font-size:15px;" in (ROOT / "static" / "waitlist.html").read_text()
    for sf in ("arrow.up.right", "square.and.arrow.up", 'systemName: "link"'):
        assert sf not in door, sf
    assert "WebIcon(path: Icons.personPlus, size: 18, line: 1.7)" in door
    assert door.count("WebIcon(path: Icons.arrowRight") >= 2


def test_social_details_are_the_webs_584():
    chat = _swift("Views", "ChatView.swift")
    assert 'if !who.loaded || who.members.isEmpty { return "See who' not in chat
    assert 'Button { if m.handle.isEmpty { dismiss() } else { after { open(m) } } } label: {' in chat
    assert ".disabled(m.handle.isEmpty)" not in chat
    assert '"Remove from Saved for Later" : "Save for later"' not in chat
    assert 'TextField("Group name"' not in chat
    assert "let name = newName\n" in chat
    assert "member: Bool" not in chat
    assert "let friend: Bool?" not in _api()[_api().index("struct ChatMember"):][:400]
    person = _swift("Views", "PersonView.swift")
    assert "missing" not in person and "StoryViewer(" not in person and "storiesSeen" not in person
    settings = _swift("Views", "SettingsView.swift")
    assert 'model.nowPlaying.say("You haven\\u{2019}t blocked anyone")' in settings
    stories = _swift("Views", "Stories.swift")
    assert "a drag down" not in stories
    mixview = _swift("Views", "MixView.swift")
    assert 'if !(self.mix?.people.isEmpty ?? true) { people = true }' in mixview


def test_motion_matches_the_web_where_audit_4_found_it_did_not_584():
    app = _swift("FAMApp.swift")
    assert ".transition(.famOverlay(reduceMotion: reduceMotion))" in app
    done = _swift("Views", "MyFAMView.swift")
    assert ".liftsIn()\n            .dropsOnLeave()" in done
    sheets = _swift("Views", "PlayerSheets.swift")
    nextup = sheets[sheets.index("struct NextUpOverlay"):][:2000]
    assert ".transition(.famOverlay(reduceMotion: reduceMotion))" in nextup
    assert ".dropsOnLeave()" in nextup and "let still = shown || reduceMotion" in nextup
    assert ".tapSqueeze()" in _swift("Views", "Stories.swift")
    assert ".tapSqueeze()" in _swift("Views", "MixScreens.swift")
    assert ".buttonStyle(.plain)" not in _swift("Views", "FrontDoor.swift")
    assert ".transition(.identity)" in _swift("Views", "VibePosts.swift")
    motion = _swift("Motion.swift")
    # Round three (§682): the fold keeps its 180 ms wait, on `--ease-in-out`.
    assert "Motion.easeInOut(Motion.Dur.reflow).delay(Motion.Dur.rowOut)" in motion
    assert motion.count("if UIAccessibility.isReduceMotionEnabled") >= 2
    parts = _swift("Views", "SocialParts.swift")
    assert ".transition(comesAndGoes)" in parts and "if reduceMotion { return fade }" in parts
    social = _swift("Social.swift")
    assert "withAnimation(.easeIn(duration: 0.2)) { banner = nil }" not in social


def test_the_join_asks_no_password_and_a_let_in_account_sets_one_first_606():
    """§606: the iPhone's join is the email and the Terms box, and an
    account let in with no way back in sets a password before anything."""
    auth = _swift("Views", "AuthView.swift")
    join = auth[auth.index("private var joinFields"):auth.index("private var loginFields")]
    assert "passwordField" not in join
    act = auth[auth.index("private func join() async"):auth.index("private func logIn() async")]
    assert 'joinWaitlist(email: address, password: ""' in act   # §809 adds the phone
    assert "Enter your password." not in act
    assert "let passwordNeeded: Bool?" in _api()
    you = _swift("YourFAM.swift")
    begin = you[you.index("func beginEntry("):you.index("func finishEntry()")]
    # §950: nothing routes to it any more - the let-in link signs them in,
    # and a password is Settings'. The screen is kept for an old route.
    assert "passwordNeeded == true" not in begin
    assert "case .password:\n                    PasswordFirstView()" in _swift("FAMApp.swift")
    door = _swift("Views", "FrontDoor.swift")
    assert "struct PasswordFirstView: View" in door and "WaitlistPasswordCard" not in door
    assert "model.api.setPassword(password)" in door


def test_the_first_password_is_typed_twice_and_the_email_alone_signs_in_619():
    """§619: the first password has a Confirm field, each box its own eye,
    and a mismatch is said before any request; Log in sends an empty
    password, which signs a let-in account in to set one."""
    door = _swift("Views", "FrontDoor.swift")
    fields = door[door.index("struct FirstPasswordFields"):door.index("struct WaitlistCard")]
    assert fields.count("secret(text: $") == 2
    assert '"Confirm password"' in fields and "showConfirm" in fields
    assert fields.count('Image(systemName: shown.wrappedValue ? "eye.slash" : "eye")') == 1
    assert "Those passwords don\\u{2019}t match." in fields
    assert fields.index("confirm == password") < fields.index("api.setPassword")
    auth = _swift("Views", "AuthView.swift")
    act = auth[auth.index("private func logIn() async"):]
    act = act[:act.index("\n    }\n")]
    assert "password.isEmpty" not in act
    # §950: the email alone no longer signs in; the note points at the link.
    assert "Leave the password empty" not in auth
    assert "Just off the waitlist? Open the link in your" in auth


def test_the_let_in_link_opens_the_app_signed_in_950():
    """§950: `/claim/<code>` is a universal link; the app trades its code
    for a session (`/api/auth/link`) whatever screen it is on, then goes
    into the first run with no password asked."""
    links = _swift("AppLinks.swift")
    assert 'case "claim": return .signIn(value)' in links
    opened = links[links.index("func openLink(_ url: URL)"):]
    assert opened.index("if case .signIn(let code) = link") < opened.index("pendingLink = url")
    assert 'send("POST", "api/v1/auth/link"' in _api()
    model = _swift("AppModel.swift")
    # The whole function (§960 made it longer: it clears a signed-in phone).
    signin = model[model.index("func signInWithLink(code: String) async {"):].split("\n    func ", 1)[0]
    assert "arrive(who)" in signin and "afterSignIn" in signin
    # Held until launch has asked who this is, as the demo link is.
    launch = model[model.index("func launch() async {"):][:500]
    assert "heldSignInCode" in launch and "openSignInLink(code: code)" in links
    door = _swift("Views", "Door.swift")
    assert "case .member: return [.profile, .topics]" in door


# --- The tour (§594, §595) ---------------------------------------------------

def _unescape_swift(text: str) -> str:
    return re.sub(r"\\u\{([0-9A-Fa-f]+)\}", lambda m: chr(int(m.group(1), 16)), text)


def _web_tour() -> str:
    web = (ROOT / "static" / "index.html").read_text()
    block = web[web.index("var Tour = (function(){"):]
    return block[:block.index("var OWED")]


def test_the_tour_has_the_webs_seven_steps_594():
    """The same cards in the same order: kickers, titles, bodies, the Next
    labels and the screen each opens (names swapped, `names-swapped`: the
    web's `myfam` rails are the `.daily` tab, `playfam` the `.myfam` tab)."""
    web = _web_tour()
    swift = _unescape_swift(_swift("Tour.swift"))
    swift = swift[swift.index("static var steps"):swift.index("@Published private(set) var visible")]
    # Explore | Playlists (§691) is on the iPhone since build 12 (§692): the
    # two myFAM cards are compared like the rest, Explore first.
    assert len(re.findall(r'title: "([^"]+)"', web)) == 7
    assert re.findall(r"target: \.(\w+)Tab, kicker: \"myFAM\"", swift) == ["categories", "mixes"]
    for field in ("kicker", "title", "next"):
        mine = re.findall(field + r': "([^"]+)"', swift)
        theirs = re.findall(field + r': "([^"]+)"', web)
        assert mine == theirs, (field, mine, theirs)
    assert re.findall(r'body: "([^"]+)"', swift) == re.findall(r'body: "([^"]+)"', web)
    # "Ask anything" follows whether the mic is drawn, as the web's does.
    for words in ('"Type, talk or attach a file."', '"Type or attach a file."',
                  '" FAM looks it up and tells you the story, one to five minutes long."'):
        assert words in web and words in swift, words
    assert "VoiceSearchModel.available ?" in swift
    tabs = {"myfam": "daily", "home": "search", "playfam": "myfam",
            "messages": "messages", "profile": "you"}
    assert [tabs[s] for s in re.findall(r'screen: "(\w+)"', web)] == \
        re.findall(r"TourStep\(screen: \.(\w+)", swift)
    # The optional step is the friends' row, passed over when it is not drawn.
    assert web.count("optional: true") == 1 and swift.count("isOptional: true") == 1
    assert "target: .circle, isOptional: true" in swift
    # The tabs' meanings: `openMyFamTab` is the dailyFAM tab, `openPlayFAM`
    # the myFAM tab.
    app = _swift("FAMApp.swift")
    arrive = app[app.index("private func arriveOnTab"):][:1600]
    assert "(`openPlayFAM`)" in arrive[arrive.index("case .myfam:"):arrive.index("case .messages:")]
    assert 'item(.daily, "dailyFAM"' in app and 'item(.myfam, "myFAM"' in app


def test_the_tour_is_offered_kept_and_forgotten_as_the_web_does_594():
    web = (ROOT / "static" / "index.html").read_text()
    tour = _swift("Tour.swift")
    # Settings' row, after Help and support, from the top.
    assert 'settingsRow("Help and support", "", "openLegal(\'support\')")\n' in web
    assert 'settingsRow("Take the tour", "", "startTourFromSettings()")' in web
    settings = _swift("Views", "SettingsView.swift")
    help_row = settings.index('SetRow(label: "Help and support")')
    assert settings.index('SetRow(label: "Take the tour") { open(.tour) }') > help_row
    assert "model.tour.start()" in settings
    # tour_done read back and written, as the web's `offerOnce` / `finish`.
    assert "let tourDone: Bool?" in _api() and "let saved: Bool?" in _api()
    assert "answer.tourDone == true" in tour and "answer.saved == true" in tour
    assert 'savePreference(["tour_done": true])' in tour
    assert "d.tour_done" in web and "savePreferences({ tour_done: true })" in web
    # Owed at the end of the first run, offered on every way in.
    you = _swift("YourFAM.swift")
    finish = you[you.index("func finishEntry()"):][:900]
    assert "tour.owe()" in finish and "tour.offerOnce()" in finish
    begin = you[you.index("func beginEntry("):you.index("func finishEntry()")]
    assert begin.count("tour.offerOnce()") == 2
    model = _swift("AppModel.swift")
    opening = model[model.index("func open() async"):model.index("private func askWho")]
    assert "tour.offerOnce()" in opening
    # Signing out forgets it, as `logOut` does.
    assert "Tour.forget();" in web
    forget = model[model.index("func forgetEverything()"):][:2500]
    assert "tour.forget()" in forget
    sign_out = model[model.index("func signOut() async"):][:400]
    assert "forgetEverything()" in sign_out
    # The survey waits for it (`if(Tour.on()) return false;`).
    assert "if(Tour.on()) return false;" in web
    app = _swift("FAMApp.swift")
    moment = app[app.index("private var surveyMomentFree"):][:1200]
    assert "if model.tour.running { return false }" in moment
    # The device's word and the account's, exactly the web's states.
    assert 'static let owedMark = "owed"' in tour and 'static let doneMark = "done"' in tour
    assert 'stored = ""' in tour
    # Two clear looks 450 ms apart; a seq counter; Back walks the history.
    assert "450_000_000" in tour and "clear >= 2" in tour
    assert "mine == self.seq" in tour
    assert "while let last = shownSteps.last, last >= at { shownSteps.removeLast() }" in tour


def test_the_tour_flag_decodes_from_the_servers_answer_594(monkeypatch):
    monkeypatch.setattr(appmod, "_read_limit", lambda request: None)
    monkeypatch.setattr(appmod, "_rate_limit", lambda request: None)
    c = TestClient(appmod.app)
    headers = {"X-FAM-Client": "ios/1.0.0+2"}
    signup = c.post("/api/v1/auth/signup", headers=headers, json={
        "email": "ios-tour-594@example.com", "password": "password12",
        "accept_terms": True, "want_token": True}).json()
    auth = {**headers, "Authorization": "Bearer " + signup["session_token"]}
    read = c.get("/api/v1/preferences", headers=auth).json()
    assert {"tour_done", "saved"} <= _fields("MyPreferences")
    assert _fields("MyPreferences") <= set(read), sorted(_fields("MyPreferences") - set(read))
    assert read["tour_done"] is False and read["saved"] is True
    wrote = c.post("/api/v1/preferences", headers=auth, json={"tour_done": True}).json()
    assert wrote["tour_done"] is True
    assert c.get("/api/v1/preferences", headers=auth).json()["tour_done"] is True


def test_the_iphone_catches_up_part_one_651():
    """§681: round three's shared motion foundations, the deferred-commit
    Undo line and the optimistic edits, read from the Swift source."""
    motion = (SWIFT / "Motion.swift").read_text()
    # The web's named tokens, one copy (`--ease-out` .32,.72,0,1 ...).
    assert ".timingCurve(0.32, 0.72, 0, 1, duration: duration)" in motion
    assert ".timingCurve(0.55, 0, 1, 0.45, duration: duration)" in motion
    assert ".timingCurve(0.77, 0, 0.175, 1, duration: duration)" in motion
    assert ".spring(duration: 0.5, bounce: 0.15)" in motion
    assert ".spring(duration: 0.35, bounce: 0)" in motion
    assert "static let undoLine = 5.0" in motion
    assert "struct IconSwap<" in motion
    # Reduced motion is all off: no 120 ms crossfade is left anywhere.
    for path in SWIFT.rglob("*.swift"):
        text = path.read_text()
        assert "reduceMotion ? .easeInOut(duration: 0.12)" not in text, path.name
        assert "reduced ? 0.12" not in text, path.name

    now = (SWIFT / "NowPlaying.swift").read_text()
    assert "func undoLine(" in now and "func flushCommit()" in now
    assert "5_000_000_000" in now  # an action line stays five seconds
    app = (SWIFT / "FAMApp.swift").read_text()
    assert "model.nowPlaying.flushCommit()" in app  # the app leaving sends it
    model = (SWIFT / "AppModel.swift").read_text()
    assert "await nowPlaying.flushCommitBeforeSignOut()" in model
    # Not interested and Pick up's X send their request only when the line goes.
    ni = model.split("func notInterested(", 1)[1].split("\n    }\n", 1)[0]
    assert "undoLine(" in ni and ni.index("undoLine(") < ni.index('"not_interested"')
    pick = model.split("func dismissPickUp(", 1)[1].split("\n    }\n", 1)[0]
    assert "undoLine(" in pick and "loadPickUp" not in pick
    # A tile's save lights on the tap; a read in flight never undoes it.
    save = model.split("func toggleSave(_ tile: Tile)", 1)[1].split("\n    }\n", 1)[0]
    assert save.index("savedTiles.insert(key)") < save.index("try await api.saveTile")
    assert "tileSaveSeq" in model and "tileSavePending" in model

    social = (SWIFT / "Social.swift").read_text()
    assert "func goneChat(" in social and "threadsGone" in social
    assert '"Liked your vibe"' in social and '"Replied to your vibe: "' in social
    assert "failed = true" in social and "sendingShown" in social
    assert "chatMemory" in social and "func markRead(" in social
    assert 'say("Following")' not in social and 'say("Unfollowed")' not in social
    chat = (SWIFT / "Views" / "ChatView.swift").read_text()
    assert "Not sent \\u{00B7} Tap to retry" in chat
    assert "askDelete" not in chat and "askLeave" not in chat
    assert ".opacity(line.row.pending ? 0.55 : 1)" not in chat

    you = (SWIFT / "Views" / "YouParts.swift").read_text()
    assert "struct SetSwitchRow" in you and ".accessibilityAddTraits(.isToggle)" in you
    settings = (SWIFT / "Views" / "SettingsView.swift").read_text()
    for label in ("Dark mode", "Keep the voice's pitch", "Private mode", "Private search",
                  "Show my name on episodes I searched", "Big stories"):
        assert f'SetSwitchRow(label: "{label}"' in settings, label
    shelves = (SWIFT / "Views" / "Shelves.swift").read_text()
    assert 'undoLine("Removed"' in shelves and 'undoLine("Vibe taken back"' in shelves

    search = (SWIFT / "Views" / "SearchView.swift").read_text()
    assert "model.loading.openEarly()" in search and "takeRestore" in search
    assert "restoreAskedSearch()" in model
    sheets = (SWIFT / "Views" / "PlayerSheets.swift").read_text()
    assert "pressedLine ?? chipLine" in sheets


def test_the_iphone_catches_up_part_two_652():
    """§682: round three's motion on every page, read from the Swift source
    (none of it compiled here: the Mac build is the first compile)."""
    motion = (SWIFT / "Motion.swift").read_text()
    views = SWIFT / "Views"
    parts = (views / "PlayerParts.swift").read_text()
    player = (views / "PlayerView.swift").read_text()
    # Play / pause and the side buttons cross on the shared icon swap; the
    # ring and the sparks are gone; the title rolls up.
    glyph = parts[parts.index("struct PlayPauseGlyph"):][:1500]
    assert "IconSwap(key: playing)" in glyph
    assert "sparkOpacity" not in parts and "ringOpacity" not in parts
    assert "Motion.easeOut(Motion.Dur.title)" in parts
    assert "IconSwap(key: on)" in player
    # Pictures land colour first: no blur-up left on a card or the player.
    assert ".blur(radius: sharp ? 0 : 8)" not in player
    assert ".blur(radius: sharp ? 0 : 8)" not in (views / "Shared.swift").read_text()
    # The queue's arc: 360 ms, a 15 % bulge, the count rolling, no bump.
    flight = (views / "QueueFlight.swift").read_text()
    assert "Motion.easeInOut(Motion.Dur.flight)" in flight and "0.3 * d" in flight
    assert "queueBump" not in player and ".numericText(value: Double(count))" in player
    # The loader: rows rise, ticks draw with a thread, the heartbeat ring
    # keeps pulsing under Reduce Motion, the iris into the player.
    loading = (views / "LoadingView.swift").read_text()
    assert ".trim(from: 0, to: done ? 1 : 0)" in loading
    assert "struct RowRise" in loading and "static func beat(" in loading
    assert "if reduced {" in loading and "0.35 + 0.65 * eased" in loading
    assert "handedOff" in loading and "case none, grow, shrink, iris" in motion
    # The five steps' timing is untouched.
    assert "static let stepMin: TimeInterval = 2.0" in loading
    assert "static let firstStepMin: TimeInterval = 0.5" in loading
    # Rails arrive out of a blur, six tiles at most; Refresh deals.
    assert "blur: 2, duration: Motion.Dur.arrive" in motion
    daily = (views / "DailyView.swift").read_text()
    assert "RollingText(" in daily and ".transition(.foldAway)" in daily
    assert "dx: round > 1 ? 24 : 0" in daily
    # Voice search grows from the mic, a ripple per word.
    voice = (SWIFT / "VoiceSearch.swift").read_text()
    assert "VoiceRipple()" in voice and "VoiceWaves(level:" not in voice
    assert ".transition(.circleOut(from: centre))" in (SWIFT / "FAMApp.swift").read_text()
    # Sheets slide from the bottom edge; modals grow from .97.
    assert "Motion.Dur.sheetIn" in motion and "0.97" in motion
    # The sliding underlines, the deck's deal, the drag's tilt.
    assert "SlidingRule(" in (views / "CategoryViews.swift").read_text()
    # yourFAM's tabs moved with Listening | Rankings (§727, build 14).
    assert "SlidingRule(" in (views / "ProfileStats.swift").read_text()
    assert "fanned" in (views / "MixDeck.swift").read_text()
    assert "dragTilt" in (views / "MixView.swift").read_text()
    # A friend's story turns under the finger.
    stories = (views / "Stories.swift").read_text()
    assert "func followTurn(" in stories and "func endTurn(" in stories
    # Page sheets and the edge swipe back.
    assert "func pageSheetCover<" in motion and "struct EdgeSwipeBack" in motion
    settings = (views / "SettingsView.swift").read_text()
    assert ".pageSheetCover(isPresented: $editing)" in settings
    assert "you.checkingPhoto = true" in settings


def test_the_iphone_asks_the_date_of_birth_on_who_are_you_950():
    """§950's port: while the activation step is owed, the first run's
    Who are you? asks the date of birth and sends it before the profile;
    an under-13 date is asked to be confirmed; a skip never skips it."""
    edit = _swift("Views", "ProfileEdit.swift")
    assert "if birthOwed { birthBlock }" in edit
    assert "guard await saveBirth(), await saveAmbassador() else {" in edit
    assert 'body["confirm_under_13"] = true' in edit and "model.accountErased()" in edit
    skip = edit[edit.index("private func skip() {"):][:900]
    assert "guard await saveBirth() else { return }" in skip
    you = _swift("YourFAM.swift")
    # §957: read live (`dateOwed`), so a date already answered is not asked again.
    assert "named && hasPlace && !dateOwed" in you


def test_the_iphone_asks_free_ears_after_the_first_listen_950():
    """§950 ported a DailyFAM times card for the let-in run; the beta invite
    spec's phase 2 (§922) had meanwhile moved the free ears after the first
    listen for every run on the iPhone (`FreeEarsSheet`). Merged for build
    29 (§949), the sheet is the one ask: a let-in member's run ends at its
    topics, then the welcome screen, then the sheet once an episode is
    heard - never a card as well."""
    door = _swift("Views", "Door.swift")
    assert "case .member: return [.profile, .topics]" in door
    # §958: the signed-in topics go back to "Who are you?".
    assert "DoorTopicsStep(door: door, back: { backToIdentity() }, next: { arrive() })" in door
    assert "TimesCard" not in door and "oweTimesCard" not in door
    assert "TimesCard" not in _swift("Views", "DailyView.swift")
    model = _swift("AppModel.swift")
    assert "nowPlaying.onHeard = { [weak self] in self?.firstListenHeard() }" in model
    assert "timesCard" not in model and "onFinished = { [weak self] in self?.times" not in model


def test_the_first_run_holds_the_activation_card_by_state_957():
    """§957 (signup streamlining, phase 1, D1 and D2): during the first run
    "Who are you?" is the one place the date of birth is asked. The gate is
    set before `askWho` can queue `checkActivation`, the check is tested
    again after its read, and the form reads whether the date is owed live."""
    model = _swift("AppModel.swift")
    # Set in `open()` before the task that asks who this is.
    opening = model[model.index("func open() async"):model.index("private func askWho")]
    gate = opening.index("firstRunPending = !UserDefaults.standard.bool(forKey: Self.entryKey)")
    assert gate < opening.index("let ask = Task {")
    # ...and on every sign-in, before `/api/auth/me` is asked again.
    signed = model[model.index("private func afterSignIn("):][:400]
    assert signed.index("firstRunPending = true") < signed.index("await refreshWho()")
    joined = model[model.index("func joinWaitlist("):][:900]
    assert joined.index("firstRunPending = true") < joined.index("await refreshWho()")
    password = model[model.index("func passwordSet() async"):][:500]
    assert password.index("firstRunPending =") < password.index("await refreshWho()")
    # The first run, as the web's `inFirstRun()` reads it: `.welcome` is outside.
    first = model[model.index("var inFirstRun: Bool {"):][:400]
    assert "case .checking, .identity, .interests, .password: return true" in first
    assert "case .welcome, nil: return false" in first
    # Tested before the read and again after it.
    check = model.split("func checkActivation() async {", 1)[1].split("\n    }\n", 1)[0]
    read = check.index("await you.loadActivation()")
    assert check.count("guard may() else { return }") == 2
    assert check.index("guard may() else { return }", read) > read
    assert check.index("owedActivation = found") > check.rindex("guard may()")
    # A card open as the run starts goes, and the step stays owed.
    entry = model[model.index("@Published var entry: EntryStep? {"):][:1200]
    assert "if inFirstRun && owedActivation != nil {" in entry
    # Signing out forgets the gate.
    forget = model[model.index("func forgetEverything()"):][:3000]
    assert "firstRunPending = false" in forget
    # `beginEntry` clears it on every exit, and before `entry = nil` on the
    # straight-in exits, so the `didSet` asks an old account once by the card.
    you = _swift("YourFAM.swift")
    begin = you[you.index("func beginEntry("):you.index("func finishEntry()")]
    assert "defer { firstRunPending = false }" in begin
    assert begin.count("firstRunPending = false\n            entry = nil") == 2
    # The form reads the date live: no copy made once in `fill()`.
    edit = _swift("Views", "ProfileEdit.swift")
    assert "@State private var birthOwed" not in edit
    assert "private var birthOwed: Bool { !editing && you.activation?.needed == true }" in edit
    assert "birthOwed = " not in edit
    # The field and its counting notice come from the same read (D17): a
    # failed read shows neither, never the field without the notice.
    assert "private var birthNotice: CountingNotice? { you.activation?.counting?.notice }" in edit
    assert "@State private var birthNotice" not in edit and "@State private var birthHelp" not in edit
    assert "if let found = you.activation { return found.needed == true }" in model


def test_every_first_run_screen_draws_one_header_958():
    """§958 (signup streamlining, phase 2, D3-D8): one header on every
    first-run screen, counted from the run; forward only when the step may
    go on; edge swipes; back where the spec's table gives one; a way out."""
    shell = _swift("Views", "FirstRun.swift")
    for name in ("struct FirstRunHeader: View", "struct FirstRunSwipes: ViewModifier",
                 "enum FirstRunPace", "struct FirstRunSignedInAs: View"):
        assert name in shell, name
    # The count is the run's, never a fixed three (F3).
    assert 'Text("STEP \\(at + 1) OF \\(steps.count)")' in shell
    assert 'accessibilityLabel("Next")' in shell and 'accessibilityLabel("Back")' in shell
    # Forward first, else Skip, else room (D4); nothing greyed.
    corner = shell[shell.index("@ViewBuilder private var corner"):]
    assert corner.index("if let forward") < corner.index("else if let skip")
    assert ".opacity(0.4)" not in shell
    # Edges only (D6), and VoiceOver's escape runs back.
    assert "static let edge: CGFloat = 18" in shell and ".accessibilityAction(.escape)" in shell
    # Review (§958): escape is attached only where it runs back, never on a
    # sheet (Edit profile, the free ears), where it must close the sheet.
    assert "var escapes = true" in shell and "if escapes {" in shell
    assert '"Not you? Log out"' in shell and "model.signOut()" in shell
    # The relay address's words live on `Listener.shownEmail` since §959.
    assert "listener.shownEmail" in shell
    assert '"Apple \\u{00B7} private email"' in (SWIFT / "API.swift").read_text()
    door = _swift("Views", "Door.swift")
    assert "FirstRunHeader(steps: door.steps, at: door.steps.firstIndex(of: step)," in door
    assert "private func header(" not in door and "StepMarks(" not in door
    assert ".firstRunSwipes(" in door
    assert "forward: !editing && !door.picks.isEmpty ? next : nil" in door
    # No first-run topics step is built without a back.
    assert "DoorTopicsStep(door: door, back: nil" not in door
    # The shared double-tap guard, and back is the push reversed.
    assert "guard FirstRunPace.allow() else { return }" in door
    assert "static func slide(back: Bool) -> AnyTransition" in door
    # A run come back from the welcome screen replaces, never merges.
    assert "if memberRead {" in door and "func backFromWelcome(_ model: AppModel)" in door
    edit = _swift("Views", "ProfileEdit.swift")
    first = edit[edit.index("// The first run's one header (D3, §958)"):][:600]
    assert "back: nil, forward: mayGoOn ? goOn : nil" in first
    assert "FirstRunSignedInAs()" in edit
    assert "escapes: step != nil && !editing)" in door and "escapes: false)" in edit
    go_on = edit[edit.index("private func goOn()"):][:200]
    assert "save()" in go_on and "FirstRunPace.allow()" in go_on
    welcome = _swift("Views", "FirstListen.swift")
    view = welcome[welcome.index("struct FirstBriefView: View {"):welcome.index("struct FreeEarsSheet: View {")]
    assert "FirstRunHeader(steps: run, at: nil, back: back)" in view
    assert "model.door.backFromWelcome(model)" in view
    # The web's door: forward in Skip's corner, none on the account.
    page = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    assert 'id="obFwd" onclick="Onboarding.forward()" aria-label="Next" hidden' in page
    may = page.split("function mayGoOn(){", 1)[1].split("\n    }\n", 1)[0]
    assert '"account"' not in may and 'if(name === "topics") return picks.length > 0;' in may
    assert "back: back, skip: skip, forward: forward," in page
