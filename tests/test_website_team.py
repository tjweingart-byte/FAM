"""The website's Our team section (the owner's 12.6 packet, PROBLEMS.md §786).

Five people, each with a picture, a name, a title, a LinkedIn link and an
email (§787), and a
top-bar link that scrolls to them.
"""
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
PAGE = (ROOT / "static" / "waitlist.html").read_text(encoding="utf-8")

TEAM = [
    ("ian-solomon", "Ian Solomon", "Cofounder and CEO",
     "https://www.linkedin.com/in/ianmsolomon/"),
    ("tj-weingart", "TJ Weingart", "Cofounder and CTO",
     "https://www.linkedin.com/in/tj-weingart-119801326/"),
    ("brady-weingart", "Brady Weingart", "Cofounder and COO",
     "https://www.linkedin.com/in/brady-weingart-61b0a62b2/"),
    ("quinn-spieker", "Quinn Spieker", "VP of Operations",
     "https://www.linkedin.com/in/quinn-spieker/"),
    ("angelo-celli", "Angelo Celli", "Head of Marketing",
     "https://www.linkedin.com/in/angelo-celli-1b823b251/"),
]


def _section():
    return PAGE.split('id="ourTeam"', 1)[1].split("</section>", 1)[0]


def test_the_top_bar_links_to_our_team():
    bar = PAGE.split('<header class="hm hm-nav">', 1)[1].split("</header>", 1)[0]
    assert 'href="#ourTeam">Our team</a>' in bar
    assert bar.index("Our story") < bar.index("Our team") < bar.index("Join the waitlist")
    assert PAGE.count('id="ourTeam"') == 1


def test_every_person_has_a_picture_name_title_and_linkedin_in_order():
    section = _section()
    last = -1
    for slug, name, title, url in TEAM:
        card = section.split(f'src="/team/{slug}.jpg"', 1)[1].split("</li>", 1)[0]
        assert f'<h3 class="tm-name">{name}</h3>' in card
        assert f'<p class="tm-title">{title}</p>' in card
        assert f'href="{url}" target="_blank" rel="noopener noreferrer"' in card
        mail = f"{name.split()[0].lower()}@familiarize.net"
        assert f'<a class="tm-mail" href="mailto:{mail}">{mail}</a>' in card
        here = section.index(f"/team/{slug}.jpg")
        assert here > last
        last = here
    assert section.count('class="tm-card"') == len(TEAM)


def test_the_pictures_ship_small_square_and_bare():
    for slug, *_ in TEAM:
        photo = ROOT / "static" / "team" / f"{slug}.jpg"
        assert photo.stat().st_size < 150_000
        with Image.open(photo) as im:
            assert im.width == im.height <= 800 and not im.getexif()
