"""The sealed invitation's three measures (PROBLEMS.md §1019,
sealed-invitation-plan.md section 2): read from what each visit and each
invite recorded, before the envelope opened and since."""
from __future__ import annotations

import pathlib

import accounts as accounts_mod
import invites as invites_mod

ROOT = pathlib.Path(__file__).resolve().parent.parent
DAY = 86400.0
CARD, OPENING = 100 * DAY, 110 * DAY


def _store(tmp_path):
    store = invites_mod.InviteVisits(accounts_mod.AccountStore(str(tmp_path / "a.db")))
    store._conn().execute("UPDATE first_run_meta SET value = ? WHERE name = 'opening_since'",
                          (OPENING,))
    return store


def _account(store, user: str, at: float) -> str:
    store._conn().execute("INSERT INTO accounts (user_id, email, password, created)"
                          " VALUES (?, ?, '', ?)", (user, user + "@fam.test", at))
    return user


def _sent(store, who: str, at: float) -> str:
    token = store.named.create(who, "TJ", "waitlist", at=at)["token"]
    store.named.stamp(token, "shared", at)
    return token


def _pages(found: dict) -> dict:
    return {(r["page"], r["by_name"]): (r["opened"], r["moved"], r["itself"], r["joined"])
            for r in found["pages"]}


def test_the_page_is_compared_with_the_ones_before_it(tmp_path):
    store = _store(tmp_path)
    # The page before the card: two visits, one join. Nothing moved on there.
    store.opened("c", "ann", "iphone", "safari", at=CARD - 5 * DAY)
    old = store.opened("c", "ann", "iphone", "safari", at=CARD - 4 * DAY)
    store.claimed(old, _account(store, "u1", CARD - 4 * DAY + 60), at=CARD - 4 * DAY + 60)
    # The card, standing still: by name, moved on and joined.
    token = _sent(store, "ann", CARD)
    visit = store.opened("c", "ann", "iphone", "safari", at=CARD + DAY, token=token)
    store.page_step(visit, "forwarded", CARD + DAY + 3)
    store.claimed(visit, _account(store, "u2", CARD + DAY + 60), at=CARD + DAY + 60)
    # The envelope opening: one by a tap, one who signed in to an old account.
    for step, user in (("fallback", ""), ("forwarded", "u1")):
        visit = store.opened("c", "ann", "iphone", "instagram", at=OPENING + DAY)
        store.page_step(visit, step, OPENING + DAY + 4)
        if user:
            store.claimed(visit, user, at=OPENING + DAY + 60, joined=False)
    # A code that named nobody is nobody's invite, and nor is a demo's.
    store.opened("", "", "iphone", "safari", at=OPENING + DAY)
    store.opened("d", "demo", "iphone", "safari", at=OPENING + DAY)
    found = store.measures(leave_out={"demo"}, now=OPENING + 2 * DAY)
    assert _pages(found) == {("before", False): (2, 0, 0, 1), ("card", True): (1, 1, 1, 1),
                             ("opening", False): (2, 2, 1, 0)}
    assert (found["card_since"], found["opening_since"]) == (CARD, OPENING)
    assert found["read_on"] == OPENING + 14 * DAY
    assert [(r["browser"], r["opened"], r["itself"]) for r in found["browsers"]] == [("instagram", 2, 1)]


def test_a_code_typed_in_the_app_counts_on_the_visit_it_came_from(tmp_path):
    store = _store(tmp_path)
    token = _sent(store, "ann", OPENING)
    for hour in (1, 2, 9):
        store.opened("c", "ann", "iphone", "safari", at=OPENING + hour * 3600, token=token)
    store.named.joined(token, _account(store, "tj", OPENING + 3 * 3600), at=OPENING + 3 * 3600)
    assert _pages(store.measures(now=OPENING + DAY)) == {("opening", True): (3, 0, 0, 1)}
    # Deleting the account takes nothing off the count.
    store.forget("tj")
    assert _pages(store.measures(now=OPENING + DAY)) == {("opening", True): (3, 0, 0, 1)}


def test_invites_per_sender_and_who_sends_another(tmp_path):
    store = _store(tmp_path)
    now = OPENING + 21 * DAY
    # Ann: a friend joined two weeks ago, and she sent another two days on.
    store.named.joined(_sent(store, "ann", now - 15 * DAY), "a1", at=now - 14 * DAY)
    _sent(store, "ann", now - 12 * DAY)
    # Bob: the same, and nothing until the week was up.
    store.named.joined(_sent(store, "bob", now - 15 * DAY), "b1", at=now - 14 * DAY)
    for _ in range(3):
        _sent(store, "bob", now - 2 * DAY)
    # Cat's friend joined yesterday: her week is not up.
    store.named.joined(_sent(store, "cat", now - 3 * DAY), "c1", at=now - DAY)
    # Made and never sent is not sent.
    store.named.create("dan", "Jo", "waitlist", at=now - DAY)
    found = store.measures(now=now)
    assert [(w["sent"], w["senders"]) for w in found["weeks"]] == [(4, 2), (1, 1), (2, 2), (0, 0)]
    assert found["again"] == {"of": 2, "waiting": 1, "sent": 1}


def test_the_opening_is_dated_once_and_an_empty_deployment_is_empty(tmp_path):
    accounts = accounts_mod.AccountStore(str(tmp_path / "a.db"))
    began = invites_mod.InviteVisits(accounts).measures()["opening_since"]
    found = invites_mod.InviteVisits(accounts).measures()
    assert found["opening_since"] == found["card_since"] == began > 0
    assert found["pages"] == found["browsers"] == []
    assert found["again"] == {"of": 0, "waiting": 0, "sent": 0}
    assert invites_mod.FirstRun(accounts).releases() == []


def test_the_waitlist_admin_shows_all_three():
    page = (ROOT / "admin_ui" / "waitlist.html").read_text(encoding="utf-8")
    for key in ("m.weeks", "m.again", "m.pages", "m.browsers", "m.read_on"):
        assert key in page
