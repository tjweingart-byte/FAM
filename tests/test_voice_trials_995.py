"""/admin/voices (§995): other services' recordings beside FAM's own voice."""
from __future__ import annotations

import asyncio
import io
import json
import zipfile

import numpy as np
import pytest
from fastapi.testclient import TestClient

import app as appmod
import audio_store
import tts
import voice_ahead
import voice_bank
import voice_trials as VT
from tests.test_reference_takes_982 import YES, bank, speech, take  # noqa: F401

SENTENCES = [["It began on a Sunday.", "Nobody saw it coming."], ["By Monday it was over."]]
CLIP = b"ID3 a recording"
URL = "/api/admin/voice/trials"


@pytest.fixture
def bucket(monkeypatch):
    store = audio_store.MemoryAudioStore()
    monkeypatch.setattr(audio_store, "get_store", lambda: store)
    monkeypatch.setattr(VT, "_WORK", {})
    return store


@pytest.fixture
def admin(bucket, monkeypatch):
    monkeypatch.setattr(appmod, "_require_admin", lambda request: None)
    monkeypatch.setattr(appmod, "_admin_configured", lambda: True)
    return TestClient(appmod.app)


def _kept(bucket) -> list:
    return [name for name in bucket.objects if name.startswith(VT.PREFIX)]


def page(**over) -> dict:
    clip = {"file": "a.mp3", "seconds": 9.0, "words": 14, "missed": "", "starts": [0, 3, 6]}
    return {"format": 1, "services": [{"name": "Mistral", "price": "$13", "extra": "dropped"}],
            "stories": [{"id": "sunday", "title": "Sunday", "sections": SENTENCES}],
            "voices": [{"id": "mistral-sky", "service": "Mistral", "name": "Sky", "about": "British woman"},
                       {"id": "fish-rhona", "service": "Fish Audio", "name": "Rhona", "about": ""}],
            "clips": {"mistral-sky": {"sunday": clip},
                      "fish-rhona": {"sunday": {**clip, "file": "b.mp3", "starts": [0, 3]}}}, **over}


def packed(listed=None, clips=(("a.mp3", CLIP), ("b.mp3", CLIP + b"2"))) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("trials.json", json.dumps(listed or page()))
        for name, data in clips:
            z.writestr("clips/" + name, data)
    return out.getvalue()


def test_a_file_brought_in_is_listed_and_plays(admin):
    assert admin.get(URL).json()["stories"] == []
    assert admin.post(URL + "/file", content=packed()).json() == {"recordings": 2, "voices": 2}
    seen = admin.get(URL).json()
    sky = next(v for v in seen["voices"] if v["id"] == "mistral-sky")
    assert seen["stories"][0]["sections"] == SENTENCES and sky["clips"]["sunday"]["starts"] == [0, 3, 6]
    # Starts that do not match the sentences would switch to the wrong place.
    assert next(v for v in seen["voices"] if v["id"] == "fish-rhona")["clips"]["sunday"]["starts"] == []
    assert "extra" not in seen["services"][0]
    heard = admin.get(f"{URL}/clip/{sky['clips']['sunday']['file']}")
    assert heard.content == CLIP and heard.headers["content-type"] == "audio/mpeg"
    rest = admin.get(f"{URL}/clip/{sky['clips']['sunday']['file']}", headers={"Range": "bytes=4-"})
    assert rest.status_code == 206 and rest.content == CLIP[4:]
    assert admin.get(f"{URL}/clip/{'0' * 64}.mp3").status_code == 404
    assert admin.get(f"{URL}/clip/set.json").status_code == 404


def test_a_new_file_replaces_the_old_and_leaves_no_clip_behind(admin, bucket):
    admin.post(URL + "/file", content=packed())
    admin.post(URL + "/file", content=packed(clips=(("a.mp3", CLIP), ("b.mp3", b"new"))))
    kept = {data for name, (data, _) in bucket.objects.items() if "/clips/" in name}
    assert kept == {CLIP, b"new"}
    assert len(_kept(bucket)) == 3


@pytest.mark.parametrize("sent", [
    b"not a zip", packed(page(format=2)), packed(clips=()), packed(page(clips={})),
    packed(page(stories=[{"id": "../x", "title": "", "sections": SENTENCES}])),
    packed(page(voices=[{"id": "fam:ellie", "service": "FAM", "name": "Ellie"}])),
    packed(page(clips={"mistral-sky": {"sunday": {"file": "../../set.json", "seconds": 1}}})),
    packed(page(clips={"mistral-sky": {"elsewhere": {"file": "a.mp3", "seconds": 1}}}))],
    ids=["not-a-zip", "another-format", "no-sound", "no-clips", "story-name", "fams-name", "path", "no-such-story"])
def test_a_file_that_is_not_one_is_refused_and_changes_nothing(admin, bucket, sent):
    refused = admin.post(URL + "/file", content=sent)
    assert refused.status_code == 400 and refused.json()["error"].endswith(".")
    assert not _kept(bucket)


def test_a_file_too_big_is_refused(admin, bucket, monkeypatch):
    monkeypatch.setattr(VT, "MAX_FILE", 100)
    assert admin.post(URL + "/file", content=packed()).status_code == 413
    assert not _kept(bucket)


class _Voice:
    name, sample_rate, takes_ask = "chatterbox", 24000, False

    def __init__(self):
        self.asked = []

    async def synth(self, text, wpm, voice=None, **kw):
        self.asked.append((text, voice))
        t = np.arange(int(24000 * max(.4, len(text) / 16)))
        return (np.sin(2 * np.pi * 150 * t / 24000) * 8000).astype("<i2").tobytes()


@pytest.fixture
def voice(bank, take, monkeypatch):  # noqa: F811
    bank.add("arthur", "Arthur", take, YES)
    engine, waited = _Voice(), []

    async def free(_):
        waited.append(1)
    monkeypatch.setattr(voice_ahead, "wait_for_the_active_worker", free)
    monkeypatch.setattr(tts, "engine_for_voice", lambda v: engine)
    engine.waited = waited
    return engine


def _ours(client):
    return next(v for v in client.get(URL).json()["voices"] if v["id"] == "fam:arthur")


def _record(client, monkeypatch):
    """Ask for the story as the page does, then let it be read: a test's
    server has no loop left between two requests for it to run on."""
    started = []
    monkeypatch.setattr(VT, "read_in", lambda voice, stories: started.append((voice, stories)) or len(stories))
    assert client.post(URL + "/read", json={"voice": "arthur", "stories": ["sunday"]}).json() == {"started": 1}

    async def go():
        assert READ_IN(*started[0]) == 1 and READ_IN(*started[0]) == 0     # not twice at once
        assert _ours(client)["work"] == {"sunday": "waiting"}
        await asyncio.gather(*VT._TASKS)
    asyncio.run(go())
    return _ours(client)


READ_IN = VT.read_in


def test_fams_voice_records_the_same_story_when_no_listener_needs_it(admin, voice, bucket, monkeypatch):
    admin.post(URL + "/file", content=packed())
    assert not _ours(admin)["clips"]
    made = _record(admin, monkeypatch)["clips"]["sunday"]
    assert {v for _, v in voice.asked} == {"arthur"} and voice.waited
    said = " ".join(t for t, _ in voice.asked)
    assert all(s.split()[0] in said for part in SENTENCES for s in part)
    assert len(made["starts"]) == 3 and made["seconds"] > 3 and not made["old"]
    assert admin.get(f"{URL}/clip/{made['file']}").content[:1] == b"\xff"      # an MP3 frame
    # A new file of the others' recordings leaves FAM's own where it is...
    admin.post(URL + "/file", content=packed())
    assert _ours(admin)["clips"]["sunday"]["file"] == made["file"]
    # ...but not once the story's words are different.
    admin.post(URL + "/file", content=packed(page(stories=[
        {"id": "sunday", "title": "Sunday", "sections": [["A.", "B."], ["C."]]}])))
    assert not _ours(admin)["clips"]


def test_a_reading_from_before_the_voice_changed_says_so(admin, voice, monkeypatch):
    admin.post(URL + "/file", content=packed())
    before = _record(admin, monkeypatch)["clips"]["sunday"]["file"]
    monkeypatch.setitem(tts.CHATTERBOX_GENERATION, "exaggeration", 0.5)
    assert _ours(admin)["clips"]["sunday"]["old"]
    again = _record(admin, monkeypatch)["clips"]["sunday"]
    assert not again["old"]
    # The same bytes are the same clip; otherwise the old one is gone.
    assert (again["file"] == before) == (admin.get(f"{URL}/clip/{before}").status_code == 200)


def test_a_server_with_no_voice_says_so_on_the_page(admin, voice, monkeypatch):
    class Tone(_Voice):
        name = "tone"
    monkeypatch.setattr(tts, "engine_for_voice", lambda v: Tone())
    admin.post(URL + "/file", content=packed())
    ours = _record(admin, monkeypatch)
    assert "does not speak on this server" in ours["work"]["sunday"] and not ours["clips"]
    assert admin.post(URL + "/read", json={"voice": "nobody", "stories": ["sunday"]}).status_code == 400
    assert admin.post(URL + "/read", json={"voice": "arthur", "stories": ["other"]}).status_code == 400


def test_picks_are_counted_for_every_voice_heard(admin):
    admin.post(URL + "/file", content=packed())
    both = ["fish-rhona", "mistral-sky"]
    admin.post(URL + "/pick", json={"story": "sunday", "heard": both, "picked": "fish-rhona"})
    seen = admin.post(URL + "/pick", json={"story": "sunday", "heard": both, "picked": ""}).json()
    assert seen["tally"] == {"fish-rhona": {"heard": 2, "picked": 1}, "mistral-sky": {"heard": 2, "picked": 0}}
    for bad in ({"heard": both, "picked": "fam:x"}, {"heard": ["fish-rhona"] * 2, "picked": ""},
                {"heard": ["fish-rhona", "gone"], "picked": ""}):
        assert admin.post(URL + "/pick", json={"story": "sunday", **bad}).status_code == 400


def test_nobody_but_an_admin_and_nowhere_to_keep_it(bucket, monkeypatch):
    client = TestClient(appmod.app)
    assert client.get(URL).status_code == 404
    assert client.post(URL + "/file", content=packed()).status_code == 404
    assert client.get(f"{URL}/clip/{'0' * 64}.mp3").status_code == 404
    for path, body in (("/read", {"voice": "a", "stories": ["b"]}),
                       ("/pick", {"story": "a", "heard": ["b", "c"], "picked": ""})):
        assert client.post(URL + path, json=body).status_code == 404
    assert not _kept(bucket)
    monkeypatch.setattr(appmod, "_require_admin", lambda request: None)
    monkeypatch.setattr(audio_store, "get_store", lambda: None)
    assert "no audio bucket" in client.get(URL).json()["error"]


# --- making the file (never on a server) --------------------------------------

def test_the_stories_and_the_cast():
    from tools.bakeoff import corpus, trials

    known = trials.stories()
    assert len(known) == 7 and all(len(s["sections"]) >= 4 and corpus.spoken(s) for s in known)
    jobs = trials.jobs()
    names = {j[0] for j in jobs}
    assert len({(j[0], j[3]) for j in jobs}) == len(jobs) and all(VT._ID.match(n) for n in names)
    assert {n for n in names if not n.endswith("-directed")} == {j[0] for j in jobs if j[3] == trials.SHORT}
    assert sum(n.endswith("-directed") for n in names) == 4


def test_each_service_is_directed_its_own_way():
    from tools.bakeoff import trials
    from tools.bakeoff.voices import Voxtral

    assert trials.words_for("A3", "One.\n\nTwo.", True) == "One.\n\nTwo."
    assert trials.words_for("A4", "One.\n\nTwo.", True).count(trials.DIRECTION) == 2
    assert trials.words_for("A4", "One.", False) == "One."
    speaker = Voxtral({"it": "v"})
    assert "expressiveness" not in speaker.request("x", "v", 1)["json"]
    speaker.extra = {"expressiveness": 2.5}
    assert speaker.request("x", "v", 1)["json"]["expressiveness"] == 2.5


def test_where_a_sentence_starts():
    from tools.bakeoff import trials

    lines = ["It rose 4%.", "Nobody knew why.", "Then it fell."]
    heard = [(" It", .1, .3), (" rose", .3, .6), (" 4", .6, .9), ("%.", .9, 1.2),
             (" Nobody", 1.6, 1.9), (" new", 1.9, 2.1), (" why.", 2.1, 2.4),
             (" Then", 3.0, 3.2), (" it", 3.2, 3.3), (" fell.", 3.3, 3.8)]
    assert trials.starts_of(lines, heard, 4.0) == [0.0, 1.55, 2.95]
    # The second was not caught: it is put between the two that were.
    missing = trials.starts_of(lines, heard[:4] + heard[7:], 4.0)
    assert missing[0] == 0 and 0 < missing[1] < missing[2] == 2.95
    assert trials.starts_of(lines, [], 4.0) == sorted(trials.starts_of(lines, [], 4.0))
