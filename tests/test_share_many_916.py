"""Sharing to several people at once (PROBLEMS.md §916).

The share sheet chose one face at a time: a second tap moved the choice, so
an episode reached one friend per open of the sheet. Now every tap adds or
takes back a face, and one Share sends a message to each of them - on the
web and on the iPhone."""
from __future__ import annotations

import os
import re
import subprocess
import textwrap

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INDEX = open(os.path.join(ROOT, "static", "index.html"), encoding="utf-8").read()
IOS = os.path.join(ROOT, "ios", "FAM", "FAM")


def swift(*parts: str) -> str:
    return open(os.path.join(IOS, *parts), encoding="utf-8").read()


def js_function(name: str) -> str:
    start = INDEX.index(f"function {name}(")
    depth, i = 0, INDEX.index("{", start)
    while True:
        if INDEX[i] == "{":
            depth += 1
        elif INDEX[i] == "}":
            depth -= 1
            if depth == 0:
                return INDEX[start:i + 1]
        i += 1


def run_js(body: str) -> str:
    """Runs the sheet's own functions in node against a stub page."""
    names = ("shareNames", "shareHandle", "shareFirstName", "shareChosenPeople",
             "sendToContact", "confirmShareContact")
    src = "\n".join(js_function(n) for n in names)
    prog = textwrap.dedent("""
        var shareContacts = [], shareChosen = [], shareSending = false, shareSheetSeq = 0;
        var shareSubject = { kind: "episode" };
        var said = [], closed = 0, drawn = 0, sentTo = [];
        function drawShareChoice(){ drawn++; }
        function closeShareModal(){ closed++; }
        function snack(m){ said.push(m); }
        function toast(m){ said.push(m); }
        var document = { getElementById: function(){ return null; } };
        var failFor = {};
        function sendEpisodeToContact(p, done){
          sentTo.push(p.user_id);
          if(failFor[p.user_id]) done(false, failFor[p.user_id]); else done(true, "ok");
        }
        function sendMixToContact(p, done){ sendEpisodeToContact(p, done); }
    """) + src + "\n" + body
    out = subprocess.run(["node", "-e", prog], capture_output=True, text=True, check=True)
    return out.stdout.strip()


PEOPLE = """
shareContacts = [
  { user_id: "a", name: "Maya Lin", handle: "maya" },
  { user_id: "b", name: "Tj Weingart", handle: "tj" },
  { user_id: "c", name: "Ian", handle: "ian" },
  { user_id: "g:1", name: "Boeing fans", group: true }
];
"""


def test_a_second_face_joins_the_first_rather_than_replacing_it():
    out = run_js(PEOPLE + """
        sendToContact(0); sendToContact(1);
        console.log(JSON.stringify(shareChosen));
        sendToContact(0);
        console.log(JSON.stringify(shareChosen));
    """)
    assert out.splitlines() == ["[0,1]", "[1]"]


def test_the_button_names_one_two_or_the_first_and_the_rest():
    out = run_js(PEOPLE + """
        console.log(shareNames([shareContacts[0]], shareHandle));
        console.log(shareNames([shareContacts[0], shareContacts[3]], shareHandle));
        console.log(shareNames(shareContacts, shareHandle));
    """)
    assert out.splitlines() == ["@maya", "@maya and Boeing fans", "@maya and 3 others"]


def test_one_share_sends_to_everyone_chosen_and_closes():
    out = run_js(PEOPLE + """
        sendToContact(0); sendToContact(1); sendToContact(3);
        confirmShareContact();
        console.log(JSON.stringify([sentTo, said, closed, shareChosen]));
    """)
    assert out == '[["a","b","g:1"],["Sent to Maya and 2 others"],1,[]]'


def test_a_refused_send_keeps_only_that_face_chosen():
    out = run_js(PEOPLE + """
        failFor.b = "You can message people who follow you back.";
        sendToContact(0); sendToContact(1);
        confirmShareContact();
        console.log(JSON.stringify([sentTo, said, closed, shareChosen]));
    """)
    assert out == ('[["a","b"],["Sent to Maya \u2014 not to Tj: You can message '
                   'people who follow you back."],0,[1]]')


def test_the_iphone_chooses_many_and_sends_to_each():
    share = swift("Views", "SocialShare.swift")
    assert "var choice: Binding<[SharePick]>?" in share
    assert "now.append(pick)" in share and "now.remove(at: at)" in share
    assert "struct ShareChoice" not in share, "the single-choice type is back"
    sheet = swift("Views", "PlayerSheets.swift")
    assert "@State private var choice: [SharePick] = []" in sheet
    assert "model.social.sendShares(picks)" in sheet
    social = swift("Social.swift")
    assert "func sendShares(_ picks: [SharePick]" in social
    assert "for pick in picks { results.append((pick, await each(pick))) }" in social
    # The mix sheet uses the same faces, and so the same many-at-once send.
    assert "SendInsideFAM(send: { to in await sendInside(to: to) }" in swift("Views", "MixView.swift")


def test_swift_and_web_name_a_choice_the_same_way():
    share = swift("Views", "SocialShare.swift")
    assert 'names[0] + " and \\(names.count - 1) others"' in share
    assert '" and " + rest + " others"' in js_function("shareNames")


def test_nobody_left_to_name_says_nothing_rather_than_throwing():
    out = run_js(PEOPLE + """
        console.log(JSON.stringify(shareNames([], shareHandle)));
        shareChosen = [0]; shareContacts = [];
        confirmShareContact();
        console.log(JSON.stringify([said, sentTo]));
    """)
    assert out.splitlines() == ['""', "[[],[]]"]
