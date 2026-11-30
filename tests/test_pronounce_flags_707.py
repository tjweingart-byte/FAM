"""Respellings worth a listen (§707, `pronounce_flags.py`).

Pinned here: a flag never changes a respelling; the owner's verdict is the
ruling and belongs to one respelling; code flags what the owner's ear
already found (§677-§679); Hermione's call goes through `agents/models.py`
alone, waits for the owner's signature without holding anyone, cannot write
a respelling, and anything it cannot answer leaves the list as it was.
"""
from __future__ import annotations

import asyncio
import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pronounce_flags as F  # noqa: E402
import voice_bank  # noqa: E402
from agents import models, names, roster, rulebooks  # noqa: E402

RULES = ROOT / "docs" / "agent_rules"
PROPOSAL = ROOT / "docs" / "agent_rule_proposals" / "hermione.md"


@pytest.fixture
def bank(tmp_path):
    b = voice_bank.VoiceBank(str(tmp_path / "voices.db"))
    for name, say, source in (("Gemini", "JEM-ih-nye", "writer"),
                              ("Emery", "EM-uh-ree", "brief"),
                              ("Sagapolutele", "sah-gah-poh-loo-TEH-leh", "brief"),
                              ("Fuad", "foo-AHD", "writer"),
                              ("Iran", "ih-RAHN", "seed"),
                              ("Duet", "doo-ET", "admin")):
        assert b.learn_pronunciation(name, say, source)
    return b


def listed(bank):
    rows = bank.pronunciations()
    counts = F.attach(bank, rows)
    return {r["name"]: r for r in rows}, counts


# ------------------------------------------------------------- code

def test_code_flags_what_the_owner_heard_go_wrong():
    assert F.code_reasons("Emery", "EM-uh-ree", "brief") == ["dictionary_same"]
    assert "dictionary_same" in F.code_reasons("Duet", "doo-ET", "writer")
    assert F.code_reasons("Gemini", "JEM-ih-nye", "writer") == ["dictionary_differs"]
    assert "oo_w" in F.code_reasons("Fuad", "foo-AHD", "writer")
    assert F.code_reasons("Raúl", "rah-OOL", "wikipedia") == ["pause"]
    assert "no_stress" in F.code_reasons("Matthew", "mat-hew", "brief")
    assert F.code_reasons("Okafor", "oh-KAH-for", "brief", "differs") == ["wikipedia_differs"]


def test_code_leaves_a_hard_name_and_a_chosen_one_alone():
    assert F.code_reasons("Sagapolutele", "sah-gah-poh-loo-TEH-leh", "brief") == []
    # The seed respelled a dictionary word on purpose (Iran, §663).
    assert F.code_reasons("Iran", "ih-RAHN", "seed") == []
    # An admin heard theirs: code never flags it, whatever it looks like.
    assert F.code_reasons("Duet", "doo-ET", "admin") == []


def test_every_reason_has_its_sentence_and_one_reader():
    readers = F.CODE_REASONS + F.HEARD_REASONS + F.AGENT_REASONS + F.NOT_FLAGS
    assert sorted(readers) == sorted(F.REASONS) and len(set(readers)) == len(readers)
    allowed = set(F.Finding.model_fields["reason"].annotation.__args__)
    assert allowed == set(F.AGENT_REASONS + F.NOT_FLAGS)


def test_a_run_flags_and_changes_no_respelling(bank):
    before = bank.pronunciations()
    report = F.run_code(bank)
    assert report["read"] == 6 and report["flagged"] == 3
    rows, counts = listed(bank)
    assert counts["flagged"] == 3
    assert [f["reason"] for f in rows["Emery"]["flags"]] == ["dictionary_same"]
    assert rows["Emery"]["flags"][0]["text"] == F.REASONS["dictionary_same"]
    assert not rows["Sagapolutele"]["flagged"] and not rows["Duet"]["flagged"]
    assert [(r["name"], r["say"], r["source"]) for r in bank.pronunciations()] == \
        [(r["name"], r["say"], r["source"]) for r in before]


def test_nothing_here_can_change_how_a_name_is_said():
    src = (ROOT / "pronounce_flags.py").read_text()
    for call in ("learn_pronunciation(", "forget_pronunciation(", ".set(",
                 ".remove(", ".learn(", ".hold(", "pronunciation.learn"):
        assert call not in src, call


# ------------------------------------------------------------- the ear

def test_right_retires_the_flags_and_wrong_keeps_the_row(bank):
    F.run_code(bank)
    assert F.verdict(bank, "Emery", "right")["say"] == "EM-uh-ree"
    F.verdict(bank, "Sagapolutele", "wrong")
    rows, counts = listed(bank)
    assert rows["Emery"]["verdict"] == "right" and not rows["Emery"]["flagged"]
    # Nothing flagged it, and the owner's ear is enough to keep it listed.
    assert rows["Sagapolutele"]["flagged"] and not rows["Sagapolutele"]["flags"]
    assert counts == {"flagged": 3, "wrong": 1, "right": 1}
    # A later run does not bring a retired flag back.
    F.run_code(bank)
    assert not listed(bank)[0]["Emery"]["flagged"]


def test_a_verdict_belongs_to_one_respelling(bank):
    F.run_code(bank)
    F.verdict(bank, "Sagapolutele", "wrong")
    bank.learn_pronunciation("Sagapolutele", "sang-ah-poh-loo-TEH-leh", "admin")
    rows, _ = listed(bank)
    assert rows["Sagapolutele"]["verdict"] == "" and not rows["Sagapolutele"]["flagged"]
    # And a flag set on the old respelling says nothing about the new one.
    bank.learn_pronunciation("Emery", "EM-er-ee", "admin")
    assert listed(bank)[0]["Emery"]["flags"] == []


def test_a_verdict_is_taken_back_and_refused_when_it_is_not_one(bank):
    F.verdict(bank, "Emery", "wrong")
    assert F.verdict(bank, "Emery", "")["verdict"] == ""
    assert bank.pronunciation_verdicts() == []
    with pytest.raises(ValueError):
        F.verdict(bank, "Emery", "perfect")
    with pytest.raises(ValueError):
        F.verdict(bank, "Nobody", "right")


def test_the_recogniser_is_measured_against_the_ear(bank):
    # Iran: the recogniser heard "eef-rahn" and the owner heard it right (§678).
    bank.keep_voice_check({"word": "Iran", "expected": "ih-RAHN",
                           "heard_say": "eef-rahn", "verdict": "differs"})
    bank.keep_voice_check({"word": "Gemini", "expected": "JEM-ih-nye",
                           "heard_say": "je-mi-nye", "verdict": "matches"})
    # A hearing of an older respelling says nothing about this one.
    bank.keep_voice_check({"word": "Fuad", "expected": "foo-AD",
                           "heard_say": "fwad", "verdict": "differs"})
    F.verdict(bank, "Iran", "right")
    F.verdict(bank, "Gemini", "wrong")
    F.verdict(bank, "Fuad", "wrong")
    marks = F.calibration(bank)
    assert marks["judged"] == 2 and marks["agreed"] == 0
    assert marks["ear_right_machine_wrong"] == 1 and marks["ear_wrong_machine_right"] == 1


# ------------------------------------------------------------- heard

def test_two_hearings_of_one_name():
    assert F.heard_reason(0.9, 0.9, "matches") == "plain_as_close"
    assert F.heard_reason(0.4, 0.2, "differs") == "heard_differs"
    assert F.heard_reason(0.9, 0.3, "matches") == ""
    # Both garbled: the plain spelling is no better, so it is the respelling's.
    assert F.heard_reason(0.3, 0.4, "differs") == "heard_differs"
    assert F.heard_reason(None, None, "heard") == ""


def test_the_unread_are_the_least_trusted_first_and_never_the_ruled(bank):
    F.verdict(bank, "Emery", "right")
    bank.keep_flag("Fuad", F.HEARD, "foo-AHD", False, "fine")
    order = [r["name"] for r in F._unread(bank, F.HEARD)]
    assert order == ["Sagapolutele", "Gemini", "Iran", "Duet"]
    # A changed respelling is unread again.
    bank.learn_pronunciation("Fuad", "foo-AD", "admin")
    assert "Fuad" in [r["name"] for r in F._unread(bank, F.HEARD)]


# ------------------------------------------------------------- Hermione

def rows(*names_):
    table = {"Gemini": ("JEM-ih-nye", "writer"), "Fuad": ("foo-AHD", "writer")}
    return [{"name": n, "say": table[n][0], "source": table[n][1],
             "context": f"{n} was in the news.", "heard": "je-mi-nye"} for n in names_]


def review(*findings):
    return F.Review(findings=[F.Finding(name=n, flag=flag, reason=r, why=w)
                              for n, flag, r, w in findings])


GOOD = review(("Gemini", True, "ordinary_word", "Gemini is an everyday word the voice knows."),
              ("Fuad", False, "unsure", "I cannot tell how this name is said."))


def answers(*values, status="ok"):
    seen = []

    async def ask(request):
        seen.append(request)
        value = values[min(len(seen) - 1, len(values) - 1)]
        return SimpleNamespace(ok=status == "ok", status=status, reason="why",
                               value=value, cost_usd=0.001)
    return ask, seen


def test_his_request_is_his_own_and_carries_no_listener_words():
    req = F.request(rows("Gemini", "Fuad"),
                    [{"name": "Iran", "say": "ih-RAHN", "voiced": "Irrahn",
                      "verdict": "right", "heard_say": "eef-rahn"}])
    assert (req.agent, req.switch_setting, req.model_setting, req.rule_book) == \
        ("pronunciation", "pronunciation_agent", "pronunciation_model", "hermione.md")
    assert req.surface == "background" and req.timeout > 0 and req.max_tokens > 0
    assert not req.carries_listener_words
    tags = {tag: text for tag, text in req.material}
    assert set(tags) == {"evidence", "script", "teaching"}
    assert "voiced form: Jeminye" in tags["evidence"]
    assert 'voiced "Irrahn": the owner heard it right' in tags["teaching"]
    assert "eef-rahn" in tags["teaching"]
    # The schema has nowhere to put a respelling.
    assert set(F.Finding.model_fields) == {"name", "flag", "reason", "why"}


def test_his_flags_are_kept_beside_the_respelling(bank):
    ask, seen = answers(GOOD)
    flagged, dollars, why = asyncio.run(F.read_batch(bank, rows("Gemini", "Fuad"), [], ask))
    assert (flagged, dollars, why) == (1, 0.001, "") and len(seen) == 1
    listed_rows, _ = listed(bank)
    flag = listed_rows["Gemini"]["flags"][0]
    assert (flag["by"], flag["reason"]) == ("agent", "ordinary_word")
    assert "everyday word" in flag["why"]
    assert not listed_rows["Fuad"]["flagged"]          # unsure is read, not flagged
    assert [r["name"] for r in F._unread(bank, F.AGENT_BY)] == \
        ["Emery", "Sagapolutele", "Iran", "Duet"]
    assert bank.pronunciations()[2]["say"] == "foo-AHD"


def test_an_answer_that_writes_a_respelling_is_sent_back():
    r = rows("Gemini", "Fuad")
    assert F.refused(r, GOOD) == ""
    bad = review(("Gemini", True, "wrong_sound", "It should be JEM-ih-nee."),
                 ("Fuad", False, "fine", "ok"))
    assert "writes a respelling (JEM-ih-nee)" in F.refused(r, bad)
    # Quoting the row's own respelling or voiced form is not writing one.
    own = review(("Gemini", True, "wrong_sound", "JEM-ih-nye is voiced Jeminye, a well-known word."),
                 ("Fuad", False, "fine", "ok"))
    assert F.refused(r, own) == ""
    # Nor is quoting what it was handed, or an ordinary hyphenated word.
    r[0]["dictionary"] = "JE-muh-neye"
    quoted = review(("Gemini", True, "wrong_sound",
                     "The dictionary's JE-muh-neye and the recogniser's je-mi-nye differ; "
                     "an X-ray or a T-shirt is no respelling, nor is al-Assad."),
                    ("Fuad", False, "fine", "ok"))
    assert F.refused(r, quoted) == ""
    # A name of several words: each word of its respelling is its own.
    two = [{"name": "Xi Jinping", "say": "SHEE jin-PING", "source": "seed"}]
    assert F.refused(two, review(("Xi Jinping", True, "wrong_stress",
                                  "jin-PING stresses the second syllable."))) == ""


def test_an_answer_must_cover_the_names_given_and_keep_flag_and_reason_together():
    r = rows("Gemini", "Fuad")
    assert "names given" in F.refused(r, review(("Gemini", False, "fine", "ok")))
    assert "names given" in F.refused(r, review(
        ("Gemini", False, "fine", "ok"), ("Fuad", False, "fine", "ok"),
        ("Iran", True, "wrong_sound", "x")))
    assert "needs a reason" in F.refused(r, review(
        ("Gemini", True, "fine", "ok"), ("Fuad", False, "fine", "ok")))
    assert "needs a reason" in F.refused(r, review(
        ("Gemini", False, "wrong_stress", "ok"), ("Fuad", False, "fine", "ok")))


def test_sent_back_twice_is_written_off_and_unanswered_keeps_nothing(bank):
    bad = review(("Gemini", False, "fine", "ok"))
    ask, seen = answers(bad, bad)
    flagged, dollars, why = asyncio.run(F.read_batch(bank, rows("Gemini", "Fuad"), [], ask))
    # Written off as unsure, so the same twenty are not at the head of the
    # queue on every run; nothing is flagged and the run goes on.
    assert len(seen) == 2 and flagged == 0 and why == ""
    kept = {f["name"]: f for f in bank.pronunciation_flags()}
    assert set(kept) == {"Gemini", "Fuad"}
    assert all(f["flag"] == 0 and f["reason"] == "unsure" and "sent back twice" in f["why"]
               for f in kept.values())
    assert not any(r["flagged"] for r in listed(bank)[0].values())
    ask, _ = answers(bad, GOOD)
    assert asyncio.run(F.read_batch(bank, rows("Gemini", "Fuad"), [], ask))[2] == ""
    ask, _ = answers(None, status="held")
    before = bank.pronunciation_flags()
    flagged, _d, why = asyncio.run(F.read_batch(bank, rows("Gemini"), [], ask))
    assert flagged == 0 and "held" in why and bank.pronunciation_flags() == before


def test_unsigned_the_real_layer_sends_nothing(bank):
    """Until the owner signs `hermione.md` it is not an agent: the layer
    refuses before anything leaves, and the list is as it was."""
    flagged, dollars, why = asyncio.run(F.read_batch(bank, rows("Gemini", "Fuad"), []))
    assert flagged == 0 and dollars == 0.0 and "did not answer" in why
    assert bank.pronunciation_flags() == []
    assert F.agent_status() == {"name": "Hermione", "may_run": False,
                                "why_not": "waiting for the owner's signature on hermione.md"}


def test_nothing_but_the_model_layer_calls_a_model():
    src = (ROOT / "pronounce_flags.py").read_text()
    for word in ("anthropic_client", "messages.create", "ANTHROPIC_API_KEY"):
        assert word not in src, word


# ------------------------------------------------------------- waiting (§707)

def test_he_waits_for_the_signature_without_holding_anyone():
    entry = ("Hermione", "hermione.md", "pronunciation_agent", ("pronunciation_model",))
    assert names.PROPOSED == {"pronunciation": entry}
    assert "pronunciation" not in names.AGENTS and "pronunciation" not in roster.ROSTER
    assert roster.PROPOSED["pronunciation"].rule_book == "hermione.md"
    assert not roster.PROPOSED["pronunciation"].sees_listener_words
    # Its book is outside the signed folder, so every signed agent still runs.
    assert PROPOSAL.exists() and not (RULES / "hermione.md").exists()
    rulebooks.reset()
    for role, (_n, book, _s, _m) in names.AGENTS.items():
        assert rulebooks.check(book).ok, role


def test_the_pending_manifest_is_the_signed_one_plus_his_book():
    signed = json.loads((RULES / rulebooks.MANIFEST).read_text())
    pending = json.loads((RULES / rulebooks.PENDING).read_text())
    assert pending["version"] == signed["version"] + 1
    assert {k: v for k, v in pending["books"].items() if k != "hermione.md"} == signed["books"]
    assert pending["books"]["hermione.md"] == rulebooks.sha256(PROPOSAL.read_bytes())
    # The exact bytes the lock will compute once its book is in the folder.
    paths = dict(rulebooks.book_paths(RULES), **{"hermione.md": PROPOSAL})
    assert (RULES / rulebooks.PENDING).read_bytes() == \
        rulebooks.manifest_for(paths, pending["version"])


def test_his_book_reads_like_every_other_and_says_what_the_code_holds_him_to():
    text = PROPOSAL.read_text()
    assert "governing copy outside Claude" in text.split("\n", 4)[2]
    assert "## You must always" in text and "## You must never" in text
    assert "Change, add or remove a respelling" in text
    assert "Write a respelling of your own" in text
    assert re.search(r"one retry only when FAM's code sends\s+your answer back", text)


# ------------------------------------------------------------- the page

def test_the_admin_page_has_the_queue_and_the_ear():
    page = (ROOT / "admin_ui" / "tracker.html").read_text()
    for needle in ('id="flagRun"', 'id="flagHear"', 'id="flagAgent"',
                   'data-sayf="flagged"', "data-verdict", "data-hear-sentence",
                   "/api/admin/pronunciations/flags", "/api/admin/pronunciations/verdict",
                   "/api/admin/pronunciations/hear-sentence"):
        assert needle in page, needle
    # The chips are counted by position: Worth a listen is the second.
    chips = re.findall(r'data-sayf="(\w+)"', page.split('id="sayFilter"')[1].split("</div>")[0])
    assert chips == ["all", "flagged", "differs", "unchecked"]


# ------------------------------------------------------------- the endpoints

ADMIN = {"X-Admin-Token": "secret"}


class _Cache:
    def __init__(self, episodes):
        self.episodes = episodes

    def recent(self, limit=40, **_):
        return [{"key": k, "title": t} for k, (t, _) in list(self.episodes.items())[:limit]]

    def get(self, key, current=True):
        return self.episodes[key][1]


@pytest.fixture
def served(bank, monkeypatch):
    from fastapi.testclient import TestClient

    import app as appmod
    import pronunciation

    voice_bank.reset(bank)
    pronunciation.reset(pronunciation.Lexicon(bank, seed=False))
    monkeypatch.setattr(appmod, "_rate_limit", lambda request: None)
    monkeypatch.setattr(appmod, "ADMIN_TOKEN", "secret")
    monkeypatch.setattr(appmod, "SCRIPT_CACHE", _Cache(
        {"k": ("A title", ["Sagapolutele threw four touchdowns last night."])}))
    yield TestClient(appmod.app), bank
    pronunciation.reset(None)
    voice_bank.reset(None)


def test_the_list_carries_the_flags_and_the_ear_rules(served):
    client, bank = served
    assert client.post("/api/admin/pronunciations/flags", json={}).status_code == 404
    r = client.post("/api/admin/pronunciations/flags", json={"agent": True},
                    headers=ADMIN).json()
    assert r["code"]["flagged"] == 3
    # Unsigned: nothing is queued for it, and the page is told why.
    assert r["agent_queued"] == 0 and "signature" in r["agent_why_not"]
    page = client.get("/api/admin/pronunciations", headers=ADMIN).json()
    by = {x["name"]: x for x in page["pronunciations"]}
    assert by["Emery"]["flagged"] and by["Emery"]["flags"][0]["by"] == "code"
    assert page["flagging"]["counts"]["flagged"] == 3
    assert page["flagging"]["agent"]["may_run"] is False
    ok = client.post("/api/admin/pronunciations/verdict",
                     json={"name": "Emery", "verdict": "right"}, headers=ADMIN)
    assert ok.json() == {"name": "Emery", "say": "EM-uh-ree", "verdict": "right"}
    page = client.get("/api/admin/pronunciations", headers=ADMIN).json()
    by = {x["name"]: x for x in page["pronunciations"]}
    assert not by["Emery"]["flagged"] and by["Emery"]["say"] == "EM-uh-ree"
    bad = client.post("/api/admin/pronunciations/verdict",
                      json={"name": "Emery", "verdict": "meh"}, headers=ADMIN)
    assert bad.status_code == 400


def test_a_name_is_heard_in_the_sentence_an_episode_said_it_in(served, monkeypatch):
    import pronunciation
    import voice_check

    client, bank = served
    sent = []

    async def fake(text):
        sent.append(text)
        return {"pcm": b"\0\0" * 10, "rate": 24000, "heard": ""}

    monkeypatch.setattr(voice_check, "say_and_hear", fake)
    before = (bank.pronunciations(), bank.voice_checks())
    r = client.post("/api/admin/pronunciations/hear-sentence",
                    json={"name": "Sagapolutele"}, headers=ADMIN).json()
    assert r["sentence"].startswith("Sagapolutele threw")
    # The voice is handed the respelling inside the sentence, as an episode is.
    voiced = pronunciation.voiced("sah-gah-poh-loo-TEH-leh")
    assert sent[0].startswith(voiced + " threw") and r["audio"].startswith("data:audio/wav")
    # A name no recent episode said is heard in the carrier sentence.
    r = client.post("/api/admin/pronunciations/hear-sentence",
                    json={"name": "Fuad"}, headers=ADMIN).json()
    assert r["sentence"] == "Tonight's story starts with Fuad, and it ends there too."
    assert (bank.pronunciations(), bank.voice_checks()) == before


def _heard_setup(bank, monkeypatch, heard_as):
    import pronunciation
    import voice_check

    voice_bank.reset(bank)
    pronunciation.reset(pronunciation.Lexicon(bank, seed=False))
    sent = []

    async def fake(text):
        sent.append(text)
        return {"pcm": b"\0\0", "rate": 24000, "heard": heard_as(text)}

    monkeypatch.setattr(voice_check, "say_and_hear", fake)
    return sent


def _heard_teardown():
    import pronunciation

    pronunciation.reset(None)
    voice_bank.reset(None)


def test_hearing_a_pair_says_the_respelling_then_the_name(bank, monkeypatch):
    # Both spellings come back as the same sounds: the respelling adds nothing.
    sent = _heard_setup(bank, monkeypatch, lambda text: "ɛməɹi")
    try:
        row = {"name": "Emery", "say": "EM-uh-ree", "source": "brief"}
        result = asyncio.run(F.hear_pair(bank, row))
        assert sent == [F.handed("Emery", "EM-uh-ree", "brief"), "Emery"] and sent[0] != "Emery"
        assert result["reason"] == "plain_as_close" and "as spelled heard" in result["why"]
        flags = {f["by"]: f for f in bank.pronunciation_flags()}
        assert flags["heard"]["flag"] == 1 and flags["heard"]["say"] == "EM-uh-ree"
        assert {r["name"]: r["say"] for r in bank.pronunciations()}["Emery"] == "EM-uh-ree"
    finally:
        _heard_teardown()


def test_a_respelling_the_voice_is_not_handed_is_never_compared_with_itself(bank, monkeypatch):
    """Detroit is on the plain list, so its model respelling is not used:
    both hearings would be of "Detroit" (the review of §707)."""
    bank.learn_pronunciation("Detroit", "dih-TROYT", "brief")
    sent = _heard_setup(bank, monkeypatch, lambda text: "dɪtɹɔɪt")
    try:
        row = {"name": "Detroit", "say": "dih-TROYT", "source": "brief"}
        result = asyncio.run(F.hear_pair(bank, row))
        assert sent == ["Detroit"] and result["reason"] == ""
        flag = [f for f in bank.pronunciation_flags() if f["name"] == "Detroit"][0]
        assert flag["flag"] == 0 and "not compared" in flag["why"]
        # And it is not queued to be heard or read in the first place.
        assert "Detroit" not in [r["name"] for r in F._unread(bank, F.AGENT_BY)]
    finally:
        _heard_teardown()


def test_what_the_voice_is_handed_not_the_respelling_joined():
    assert F.handed("Emery", "EM-uh-ree", "brief") == "Emaree"
    # On the plain list and nobody's choice: not used. An admin's is.
    assert F.handed("Detroit", "dih-TROYT", "brief") == ""
    assert F.handed("Detroit", "dih-TROYT", "admin") != ""
    # Capitals respelled as letters' names are left for spoken_text (§679).
    assert F.handed("ASML", "ay-ess-em-EL", "writer") == ""
    assert F.handed("NVIDIA", "en-VID-ia", "seed") == "Envidia"
    # So code has nothing to say about a respelling that is not used.
    assert F.code_reasons("Detroit", "dih-TROYT", "brief") == []
    assert F.code_reasons("ASML", "ay-ess-em-EL", "writer") == []
    rows = [{"name": "ASML", "say": "ay-ess-em-EL", "source": "writer"}]
    assert "voiced form: ASML" in dict(F.material(rows))["evidence"]


def test_a_verdict_is_on_the_letters_that_were_heard(bank, monkeypatch):
    """The same respelling joined differently is not what the owner heard."""
    F.verdict(bank, "Emery", "right")
    assert listed(bank)[0]["Emery"]["verdict"] == "right"
    monkeypatch.setattr(F, "handed", lambda name, say, source: "Emmuhree")
    assert listed(bank)[0]["Emery"]["verdict"] == ""
    assert "Emery" in [r["name"] for r in F._unread(bank, F.HEARD)]


def test_one_name_the_voice_chokes_on_does_not_hold_the_queue(bank, monkeypatch):
    calls = []

    async def pair(_bank, row):
        calls.append(row["name"])
        if row["name"] == "Emery":
            raise RuntimeError("bad text")
        return {"name": row["name"], "reason": "", "why": ""}

    monkeypatch.setattr(F, "hear_pair", pair)

    async def go():
        assert F.hear_in_background(bank) == 6
        while F.STATE["heard"]["running"]:
            await asyncio.sleep(0)

    asyncio.run(go())
    assert calls[0] == "Emery" and len(calls) == 6 and F.STATE["heard"]["done"] == 5
    written_off = [f for f in bank.pronunciation_flags() if f["name"] == "Emery"][0]
    assert written_off["reason"] == "unsure" and "could not be heard" in written_off["why"]

    # A voice that is down fails every name: two in a row stops, nothing written off.
    async def down(_bank, row):
        raise RuntimeError("worker down")

    monkeypatch.setattr(F, "hear_pair", down)
    bank2 = voice_bank.VoiceBank(bank.path + ".2")
    bank2.learn_pronunciation("Okafor", "oh-KAH-for", "brief")
    bank2.learn_pronunciation("Sagapolutele", "sah-gah-poh-loo-TEH-leh", "brief")
    bank2.learn_pronunciation("Wembanyama", "wem-ban-YAH-mah", "brief")

    async def go2():
        assert F.hear_in_background(bank2) == 3
        while F.STATE["heard"]["running"]:
            await asyncio.sleep(0)

    asyncio.run(go2())
    assert "worker down" in F.STATE["heard"]["error"] and bank2.pronunciation_flags() == []
