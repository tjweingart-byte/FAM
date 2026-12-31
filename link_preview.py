"""The picture a shared link previews with in Messages, WhatsApp, X and the rest.

A FAM link used to arrive as words: the page named the Instagram story card
as its `og:image`, and that card is an SVG at 9:16. Messages and most link
previewers draw only JPEG or PNG, and want a square or wide picture, so they
skipped it and showed the title and the site. Spotify's link arrives as its
album art with the song under it; this is FAM's version of that (§559, the
owner's pick from four drawn options: the episode's art, with a play button).

`draw` makes a 1200x1200 JPEG:

* **With a picture** - the episode's own picture (the one the player shows,
  `thumbnails.pick_for_player`), cropped square, the FAM logo (the drawn
  wordmark, on a dark plate) in the top left and a copper play button bottom right. No words on it: the
  bubble prints the title under the picture, as Spotify's does.
* **Without one** - the episode has no approved picture: its title set large
  on FAM's dark ground with the length, the same play button. A link never
  previews as nothing.

The play button is drawn on, not a control: Messages makes the whole bubble
one tap, which opens the episode. Pure: bytes in, bytes out, no network, no
model, nothing stored. Never raises - `None` means "draw nothing", and the
page then names no picture rather than a broken one.

The typefaces are the app's own (Bricolage Grotesque, Geist), read from the
iOS bundle's copies; a machine without them draws in Pillow's default face
rather than failing.
"""
from __future__ import annotations

import io
import logging
from pathlib import Path
from typing import Optional

log = logging.getLogger(__name__)

SIZE = 1200
QUALITY = 86
#: WhatsApp drops a link preview whose image is over about 300 KB (§601),
#: so the link picture steps its quality down until it fits under this.
MAX_BYTES = 280_000
INK = (24, 21, 31)
PAPER = (244, 239, 228)
COPPER = (224, 181, 99)
GROUND = (42, 39, 51)
MUTED = (171, 163, 196)

FONT_DIR = Path(__file__).resolve().parent / "ios" / "FAM" / "FAM" / "Fonts"


def _font(name: str, size: int):
    from PIL import ImageFont

    try:
        return ImageFont.truetype(str(FONT_DIR / name), size)
    except OSError:
        try:
            return ImageFont.load_default(size)
        except TypeError:  # Pillow before 10.1 takes no size
            return ImageFont.load_default()


def _square(picture: bytes):
    from PIL import Image, ImageOps

    im = Image.open(io.BytesIO(picture))
    im = ImageOps.exif_transpose(im).convert("RGB")
    w, h = im.size
    side = min(w, h)
    left, top = (w - side) // 2, (h - side) // 2
    return im.crop((left, top, left + side, top + side)).resize(
        (SIZE, SIZE), Image.LANCZOS)


# The wordmark's strokes (`FAMLetters` in the app, `.wm-f` / `.wm-a` on the
# web): F, the chevron A that is the mark, and M, in their 24-unit boxes.
# Each letter is (its box's left, top, width, height, its strokes), and a
# stroke is a list of points; the F's corner is a quarter circle, sampled.
def _f_strokes() -> list[list[tuple[float, float]]]:
    import math

    arc = [(9.2 - 3.2 * math.cos(math.radians(a)), 9.2 - 3.2 * math.sin(math.radians(a)))
           for a in range(0, 91, 10)]
    return [[(6, 20), (6, 9.2), *arc, (16, 6)], [(6, 13), (14, 13)]]


LETTERS = (
    (4.55, 4.55, 12.9, 16.9, _f_strokes()),
    (3.55, 4.55, 16.9, 16.9, [[(5, 13), (12, 6), (19, 13)], [(5, 20), (12, 13), (19, 20)]]),
    (4.55, 4.55, 14.9, 16.9, [[(6, 20), (6, 6), (12, 15), (18, 6), (18, 20)]]),
)
#: The gaps either side of the A, in cap heights (`FAMLetters`' padding).
A_BEFORE, A_AFTER = 0.13, 0.22
#: Stroke width over cap height, as the app draws it.
STROKE = 2.9 / 16.9


def wordmark_width(cap: float) -> float:
    """How wide the wordmark is at a cap height of `cap` pixels."""
    return cap * (sum(w for _, _, w, _, _ in LETTERS) / 16.9 + A_BEFORE + A_AFTER)


def _wordmark(im, x: float, y: float, cap: float, colour=COPPER) -> None:
    """The FAM wordmark, drawn into `im` with its top left at (x, y) and
    `cap` pixels tall: round caps and joins, smoothed by drawing at four
    times the size and shrinking."""
    from PIL import Image, ImageDraw

    k = 4
    pad = cap * STROKE
    w, h = wordmark_width(cap) + 2 * pad, cap + 2 * pad
    layer = Image.new("L", (int(w * k) + 1, int(h * k) + 1), 0)
    d = ImageDraw.Draw(layer)
    scale = cap / 16.9 * k
    line = max(1, round(cap * STROKE * k))
    left = pad * k
    for i, (bx, by, bw, _bh, strokes) in enumerate(LETTERS):
        if i == 1:
            left += A_BEFORE * cap * k
        for stroke in strokes:
            pts = [(left + (px - bx) * scale, pad * k + (py - by) * scale) for px, py in stroke]
            d.line(pts, fill=255, width=line, joint="curve")
            for px, py in (pts[0], pts[-1]):
                d.ellipse((px - line / 2, py - line / 2, px + line / 2, py + line / 2), fill=255)
        left += bw * scale
        if i == 1:
            left += A_AFTER * cap * k
    mask = layer.resize((int(w) + 1, int(h) + 1), Image.LANCZOS)
    im.paste(Image.new("RGB", mask.size, colour), (round(x - pad), round(y - pad)), mask)


#: The badge's plate, top left, unchanged since §559; the wordmark sits in it.
BADGE = (40, 40, 250, 140)
BADGE_CAP = 52


def _badge(im) -> None:
    """The FAM wordmark - the logo, not the word typed (the owner's 11.12
    notes) - on the same dark rounded plate, top left."""
    from PIL import ImageDraw

    left, top, right, bottom = BADGE
    ImageDraw.Draw(im).rounded_rectangle(BADGE, radius=24, fill=INK)
    width = wordmark_width(BADGE_CAP)
    _wordmark(im, left + (right - left - width) / 2, top + (bottom - top - BADGE_CAP) / 2,
              BADGE_CAP)


# --- Team logos (TEAM_LOGOS.md step 4, §822) ---------------------------------
#
# A sports episode's picture carries the same logos the player draws over
# it: each crest on a soft light disc, two overlapping a little for a game,
# in the corner nothing else uses. Laid over the picture, never painted
# into it, never recoloured or cropped - a crest is scaled to fit its disc
# whole. A logo that will not open is left out, and a game then draws
# neither side.

#: The disc's colour, and how much of it the crest fills.
LOGO_DISC = (244, 239, 228)
LOGO_FILL = 0.74
#: How far a game's second disc overlaps the first, as a share of a disc.
LOGO_OVERLAP = 0.22


def _crests(logos) -> list:
    """The logos that open, as RGBA images; [] unless every one does."""
    from PIL import Image

    out = []
    for data in logos or ():
        try:
            out.append(Image.open(io.BytesIO(data)).convert("RGBA"))
        except Exception:  # noqa: BLE001 - a broken file draws nothing
            log.warning("link preview: a team logo would not open")
            return []
    return out[:2]


def logos_width(count: int, side: int) -> int:
    """How wide `count` discs of `side` pixels are, overlapping."""
    if count <= 0:
        return 0
    return round(side + (count - 1) * side * (1 - LOGO_OVERLAP))


def _logos(im, logos, x: float, y: float, side: int) -> None:
    """Draw the logos into `im`, their discs' row with its top left at
    (x, y), each disc `side` pixels across. Nothing when there are none."""
    from PIL import Image, ImageDraw

    crests = _crests(logos)
    if not crests:
        return
    k = 4
    ring = max(2, side // 40)
    step = side * (1 - LOGO_OVERLAP)
    for n, crest in enumerate(crests):
        left, top = round(x + n * step), round(y)
        # A disc drawn large and shrunk, for a smooth edge; a dark ring so
        # it reads on a light picture as on a dark one, as the play button.
        disc = Image.new("L", (side * k, side * k), 0)
        ImageDraw.Draw(disc).ellipse((0, 0, side * k - 1, side * k - 1), fill=255)
        disc = disc.resize((side, side), Image.LANCZOS)
        inner = Image.new("L", (side * k, side * k), 0)
        ImageDraw.Draw(inner).ellipse((ring * k, ring * k, (side - ring) * k - 1,
                                       (side - ring) * k - 1), fill=255)
        inner = inner.resize((side, side), Image.LANCZOS)
        im.paste(Image.new("RGB", (side, side), INK), (left, top), disc)
        im.paste(Image.new("RGB", (side, side), LOGO_DISC), (left, top), inner)
        fit = crest.copy()
        room = round(side * LOGO_FILL)
        fit.thumbnail((room, room), Image.LANCZOS)
        im.paste(fit, (left + (side - fit.size[0]) // 2,
                       top + (side - fit.size[1]) // 2), fit)


def _play(d, cx: int = SIZE - 150, cy: int = SIZE - 150, r: int = 96) -> None:
    """A copper disc with a dark triangle, with a soft ring so it reads on a
    light picture as well as a dark one."""
    d.ellipse((cx - r - 6, cy - r - 6, cx + r + 6, cy + r + 6), fill=INK)
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=COPPER)
    k = r * 0.42
    d.polygon([(cx - k * 0.75, cy - k), (cx - k * 0.75, cy + k),
               (cx + k * 1.05, cy)], fill=INK)


def _wrap(d, text: str, font, width: int, most: int = 0) -> list[str]:
    """`text` in lines no wider than `width`, at most `most` of them (0: as
    many as it takes); the last one ends in an ellipsis when it had to be
    cut. A shared episode's title is never cut (§615): its callers pass no
    `most` and make the type smaller instead (`_fitted`)."""
    lines: list[str] = []
    current = ""
    for word in text.split():
        trial = f"{current} {word}".strip()
        if d.textlength(trial, font=font) <= width or not current:
            current = trial
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    if most and len(lines) > most:
        lines = lines[:most]
        last = lines[-1]
        while last and d.textlength(last + "…", font=font) > width:
            last = last.rsplit(" ", 1)[0] if " " in last else last[:-1]
        lines[-1] = last + "…"
    return lines


#: The cover's title sizes, largest first, and the room they share: the
#: title is set at the largest size whose lines fit, so a long one is
#: smaller, never cut (§615).
COVER_SIZES = (108, 92, 78, 66, 56, 48, 40)
COVER_ROOM = 640


def _fitted(d, text: str, face: str, sizes, width: int, room: int):
    """`(font, lines, line height)` at the largest size in `sizes` whose
    lines fit in `room`; the smallest if none does - every word either way."""
    for size in sizes:
        font = _font(face, size)
        lines = _wrap(d, text, font, width)
        step = round(size * 1.15)
        if len(lines) * step <= room:
            break
    return font, lines, step


def _cover(title: str, minutes: float, label: str = ""):
    """No picture: the title on FAM's dark ground, a copper glow behind it.
    `label` replaces the length pill's words (a playlist's "DAILY PLAYLIST")."""
    from PIL import Image, ImageDraw, ImageFilter

    im = Image.new("RGB", (SIZE, SIZE), GROUND)
    glow = ImageDraw.Draw(im)
    glow.ellipse((-500, -600, 900, 700), fill=(84, 66, 52))
    im = im.filter(ImageFilter.GaussianBlur(160))
    _wordmark(im, 96, 110, 70)
    d = ImageDraw.Draw(im)
    font, lines, step = _fitted(d, title or "A FAM episode",
                                "BricolageGrotesque-SemiBold.ttf",
                                COVER_SIZES, 1000, COVER_ROOM)
    y = 330
    for line in lines:
        d.text((96, y), line, font=font, fill=PAPER)
        y += step
    pill = label or _length(minutes)
    small = _font("GeistMono-Bold.ttf", 34)
    w = d.textlength(pill, font=small)
    d.rounded_rectangle((96, y + 50, 96 + w + 54, y + 50 + 72), radius=36,
                        fill=COPPER)
    d.text((123, y + 65), pill, font=small, fill=INK)
    return im


#: The square's logos: their disc, bottom left, level with the play button.
PREVIEW_LOGO = 176


def _preview(picture: Optional[bytes], title: str, minutes: float, label: str = "",
             logos=()):
    """The square preview as an image: the picture with the badge, else the
    cover; the play button on either, and a sports episode's team logos
    bottom left, level with it (§822)."""
    from PIL import ImageDraw

    im = None
    if picture:
        try:
            im = _square(picture)
            _badge(im)
        except Exception:  # noqa: BLE001 - an unreadable picture
            log.warning("link preview: the episode's picture would not "
                        "open; drawing the cover instead")
            im = None
    if im is None:
        im = _cover(title, minutes, label)
        # The cover's title runs down to the foot: top right, level with
        # the wordmark, instead.
        side = PREVIEW_LOGO
        _logos(im, logos, SIZE - 96 - logos_width(min(2, len(logos or ())), side), 80, side)
    else:
        _logos(im, logos, 54, SIZE - 150 - PREVIEW_LOGO // 2, PREVIEW_LOGO)
    _play(ImageDraw.Draw(im))
    return im


def _jpeg(im) -> bytes:
    """`im` as a JPEG under `MAX_BYTES` where that can be had: quality
    first; a picture still too big after that (very fine detail) is drawn
    smaller, which every previewer scales anyway."""
    data = b""
    w, h = im.size
    for scale in (1.0, 0.8, 2 / 3, 8 / 15):
        frame = im if scale == 1.0 else im.resize((round(w * scale), round(h * scale)))
        for quality in (QUALITY, 80, 74, 68, 60):
            out = io.BytesIO()
            frame.save(out, format="JPEG", quality=quality, optimize=True)
            data = out.getvalue()
            if len(data) <= MAX_BYTES:
                return data
    return data


def draw(picture: Optional[bytes], title: str, minutes: float,
         label: str = "", logos=()) -> Optional[bytes]:
    """The preview as JPEG bytes; `None` only if Pillow itself fails.
    `label` replaces the length's words where they are drawn; `logos` are
    the team logos' image bytes (`episode_logos.picture_bytes`)."""
    try:
        return _jpeg(_preview(picture, title, minutes, label, logos))
    except Exception:  # noqa: BLE001 - a preview is never worth a 500
        log.exception("link preview: could not draw")
        return None


# --- A playlist's picture (§741) ---------------------------------------------
#
# A playlist link previews with today's episodes, the way an album's link
# shows its art: four pictures of their own in a two-by-two grid, or the one
# there is. It is handed to `draw` and `wide` as one picture, so the badge,
# the play button and the wide card's layout are the episode link's own.

#: A playlist's label where an episode's length is drawn.
PLAYLIST_LABEL = "DAILY PLAYLIST"


def mosaic(pictures: list) -> Optional[bytes]:
    """Up to four pictures as one square picture (PNG bytes): a 2x2 grid of
    four, else the first one alone; `None` for none. Unreadable pictures are
    skipped. Never raises."""
    try:
        from PIL import Image

        tiles = []
        for data in pictures or ():
            if not data:
                continue
            try:
                tiles.append(_square(data))
            except Exception:  # noqa: BLE001 - one bad picture is skipped
                log.warning("link preview: a playlist picture would not open")
            if len(tiles) == 4:
                break
        if not tiles:
            return None
        if len(tiles) < 4:
            im = tiles[0]
        else:
            half = SIZE // 2
            gap = 6
            im = Image.new("RGB", (SIZE, SIZE), GROUND)
            for n, tile in enumerate(tiles):
                small = tile.resize((half - gap // 2, half - gap // 2), Image.LANCZOS)
                im.paste(small, ((n % 2) * (half + gap // 2), (n // 2) * (half + gap // 2)))
        out = io.BytesIO()
        im.save(out, format="PNG")
        return out.getvalue()
    except Exception:  # noqa: BLE001 - a preview is never worth a 500
        log.exception("link preview: could not draw a playlist's grid")
        return None


# --- The wide card, for Facebook (§621) -------------------------------------
#
# Facebook draws a link's picture at 1.91:1 and crops a square one to that
# strip: the badge and the play button of the square preview fell outside
# it, and what was left was a picture with nothing saying it is audio. A
# group's admin, after a post of a FAM link reached 168 people with no
# clicks: "users scroll past them without a visual hook. Adding the episode
# title directly on the thumbnail will definitely help." So Facebook's
# crawler is named this picture instead (`sharing.wants_wide`): 1200x630,
# the owner's pick of two drawn layouts - **the picture beside the words**:
# the episode's picture, square and untouched, on the left; the wordmark,
# the length, the title and the play button on FAM's ground on the right.
# With no picture of its own, the same words across the whole card.
#
# **A long title is cut here, with an ellipsis** (the owner, on seeing one
# set small enough to fit: "way too much text"). The drawings made
# for a feed (this, the post photo, the clip) are where §615's "never cut"
# gives way: a feed is scrolled, not read, and
# Facebook prints the whole title under the picture anyway. Messages and
# the rest keep the wordless square (§559).

WIDE = (1200, 630)
WIDE_MARGIN = 50
#: Beside a picture: the title's sizes, largest first, the height its lines
#: share, and the most lines it is given at the smallest size.
WIDE_SIZES = (58, 52, 46, 40)
WIDE_ROOM = 260
WIDE_LINES = 4
#: With no picture, across the card: larger, and three lines.
WIDE_COVER_SIZES = (76, 66)
WIDE_COVER_ROOM = 270
WIDE_COVER_LINES = 3
WIDE_COVER_WIDTH = 860


def _length(minutes: float) -> str:
    # A half minute stays a half minute (§332). The owner, 12.3.26: "Change
    # to say 1.5 minute AUDIO episode" - a link's card says what it plays.
    try:
        length = max(0.5, float(minutes or 1))
    except (TypeError, ValueError):
        length = 1.0
    return f"{length:g} MINUTE AUDIO EPISODE"


def _clipped(d, text: str, sizes, width: int, room: int, most: int):
    """`(font, lines, line height)`: the largest size whose lines fit in
    `room`; at the smallest, at most `most` lines, the last ending in an
    ellipsis."""
    font, lines, step = _fitted(d, text, "BricolageGrotesque-SemiBold.ttf",
                                sizes, width, room)
    if len(lines) > most:
        lines = _wrap(d, text, font, width, most)
    return font, lines, step


#: The wide card's logo disc: on the picture's bottom left, or top right of
#: the card with no picture.
WIDE_LOGO = 116


def _wide(picture: Optional[bytes], title: str, minutes: float, label: str = "",
          logos=()):
    """The wide card as an image."""
    from PIL import Image, ImageDraw, ImageFilter, ImageOps

    w, h = WIDE
    title = title or "A FAM episode"
    left = None
    if picture:
        try:
            src = ImageOps.exif_transpose(Image.open(io.BytesIO(picture))).convert("RGB")
            left = ImageOps.fit(src, (h, h), Image.LANCZOS)
        except Exception:  # noqa: BLE001 - an unreadable picture
            log.warning("link preview: the episode's picture would not "
                        "open; drawing the wide cover instead")
    if left is None:
        im = Image.new("RGB", WIDE, GROUND)
        ImageDraw.Draw(im).ellipse((-400, -500, 800, 500), fill=(84, 66, 52))
        im = im.filter(ImageFilter.GaussianBlur(140))
        _badge(im)
        d = ImageDraw.Draw(im)
        _play(d, cx=w - 150, cy=h - 150, r=84)
        font, lines, step = _clipped(d, title, WIDE_COVER_SIZES, WIDE_COVER_WIDTH,
                                     WIDE_COVER_ROOM, WIDE_COVER_LINES)
        x, y = 60, h - 60 - len(lines) * step
        small = _font("GeistMono-Bold.ttf", 26)
        _logos(im, logos, w - 40 - logos_width(min(2, len(logos or ())), WIDE_LOGO),
               40, WIDE_LOGO)
    else:
        im = Image.new("RGB", WIDE, GROUND)
        im.paste(left, (0, 0))
        _logos(im, logos, 30, h - 30 - WIDE_LOGO, WIDE_LOGO)
        x = h + WIDE_MARGIN
        _wordmark(im, x, 54, 44)
        d = ImageDraw.Draw(im)
        _play(d, cx=x + 62, cy=h - 112, r=58)
        font, lines, step = _clipped(d, title, WIDE_SIZES, w - x - WIDE_MARGIN,
                                     WIDE_ROOM, WIDE_LINES)
        y = 180
        small = _font("GeistMono-Bold.ttf", 24)
    d.text((x, y - 44), label or _length(minutes), font=small, fill=COPPER)
    for line in lines:
        d.text((x, y), line, font=font, fill=PAPER)
        y += step
    return im


def wide(picture: Optional[bytes], title: str, minutes: float,
         label: str = "", logos=()) -> Optional[bytes]:
    """The wide card as JPEG bytes; `None` only if Pillow itself fails."""
    try:
        return _jpeg(_wide(picture, title, minutes, label, logos))
    except Exception:  # noqa: BLE001 - a preview is never worth a 500
        log.exception("link preview: could not draw the wide card")
        return None


# --- The photo for a native post (§622) -------------------------------------
#
# Facebook holds back a post that links out, whatever the link looks like:
# the group admin's post of a FAM link reached 168 people where his posts
# reach thousands. What is not held back is a photo. So this is the episode
# as a photo somebody posts themselves - 1080x1350, the tallest a feed
# shows whole - with the link put in the first comment by the person
# posting. The picture on top; under it the length, the title, the
# episode's one line (its hook, as a card draws it) and where to listen,
# because the photo itself carries no link. FAM posts nothing: this is a
# file a person downloads.

POST = (1080, 1350)
POST_PICTURE = 720
POST_MARGIN = 64
POST_TITLE_SIZES = (72, 64, 56)
POST_TITLE_ROOM = 250
POST_TITLE_LINES = 3
POST_HOOK_LINES = 3


#: The post photo's logo disc: on the picture's bottom left, or top right
#: with no picture.
POST_LOGO = 150


def _post(picture: Optional[bytes], title: str, hook: str, minutes: float,
          host: str, logos=()):
    """The photo as an image."""
    from PIL import Image, ImageDraw, ImageFilter, ImageOps

    w, h = POST
    m = POST_MARGIN
    title = title or "A FAM episode"
    im = Image.new("RGB", POST, GROUND)
    top = 0
    if picture:
        try:
            src = ImageOps.exif_transpose(Image.open(io.BytesIO(picture))).convert("RGB")
            im.paste(ImageOps.fit(src, (w, POST_PICTURE), Image.LANCZOS), (0, 0))
            top = POST_PICTURE
        except Exception:  # noqa: BLE001 - an unreadable picture
            log.warning("link preview: the episode's picture would not "
                        "open; drawing the post without it")
    if not top:
        ImageDraw.Draw(im).ellipse((-500, -600, 900, 700), fill=(84, 66, 52))
        im = im.filter(ImageFilter.GaussianBlur(170))
        _wordmark(im, m, 110, 70)
        _logos(im, logos, w - m - logos_width(min(2, len(logos or ())), POST_LOGO),
               80, POST_LOGO)
    else:
        _logos(im, logos, m - 24, POST_PICTURE - 40 - POST_LOGO, POST_LOGO)
    d = ImageDraw.Draw(im)
    width = w - 2 * m
    # With a picture the words start under it; without one they are set
    # larger and lower, as the cover's are.
    sizes = POST_TITLE_SIZES if top else (96, 84, 72)
    room = POST_TITLE_ROOM if top else 420
    most = POST_TITLE_LINES if top else 4
    font, lines, step = _clipped(d, title, sizes, width, room, most)
    y = top + 62 if top else 330
    d.text((m, y), _length(minutes), font=_font("GeistMono-Bold.ttf", 28), fill=COPPER)
    y += 56
    for line in lines:
        d.text((m, y), line, font=font, fill=PAPER)
        y += step
    hook = " ".join((hook or "").split())
    if hook:
        hook_font = _font("Geist-Regular.ttf", 36)
        y += 18
        # As many whole lines as there is room for above the foot.
        fits = min(POST_HOOK_LINES, (h - 190 - y) // 48)
        for line in (_wrap(d, hook, hook_font, width, fits) if fits > 0 else ()):
            d.text((m, y), line, font=hook_font, fill=MUTED)
            y += 48
    # The foot: the play button, and where to listen - the photo has no link.
    cy = h - 108
    _play(d, cx=m + 56, cy=cy, r=52)
    x = m + 56 + 52 + 30
    d.text((x, cy - 46), "LISTEN TO THE FULL EPISODE",
           font=_font("GeistMono-Bold.ttf", 24), fill=COPPER)
    d.text((x, cy - 8), host or "familiarize.net",
           font=_font("Geist-SemiBold.ttf", 36), fill=PAPER)
    if top:
        _wordmark(im, w - m - wordmark_width(40), cy - 20, 40)
    return im


def post(picture: Optional[bytes], title: str, hook: str, minutes: float,
         host: str = "", logos=()) -> Optional[bytes]:
    """The photo for a native post as JPEG bytes; `None` only if Pillow
    fails. Not held to `MAX_BYTES`: it is uploaded by a person, not fetched
    by a previewer."""
    try:
        out = io.BytesIO()
        _post(picture, title, hook, minutes, host, logos).save(
            out, format="JPEG", quality=90, optimize=True)
        return out.getvalue()
    except Exception:  # noqa: BLE001 - never worth a 500
        log.exception("link preview: could not draw the post photo")
        return None


# --- The player card, for Instagram and Snapchat stories (11.12 notes) ------
#
# The owner: a story should carry the card a FAM link makes in Messages - the
# picture with the logo and the play button, the title and the site under it
# - not the words-only story card (`sharing.story_card`). `card` is that
# bubble on its own, rounded, with clear corners: Instagram takes it as a
# sticker the person can move and size. `story` is it centred on a 9:16
# ground (the picture blurred and darkened behind it), for Snapchat and the
# share sheet, which take a whole picture.

#: The card's width, its corner, and the strip under the picture.
CARD_WIDTH = 900
CARD_RADIUS = 46
#: The strip is the dark one Messages draws in the owner's screenshot
#: (12.4: "make the strip dark like my screenshot", then "make episodes
#: dark too"); it was light (236, 232, 224) until §768.
STRIP = (74, 71, 86)
STRIP_TITLE = (244, 239, 228)
STRIP_HOST = (176, 171, 190)
STORY = (1080, 1920)


def _card(picture: Optional[bytes], title: str, minutes: float, host: str,
          label: str = "", logos=()):
    """The card as an RGBA image (clear outside its rounded corners).

    With a `label` (a playlist's "DAILY PLAYLIST") the top is the wide card
    a pasted playlist link shows in Messages - the picture beside the logo,
    the label, the name and the play button - where an episode's is its
    square (the owner's drawing, 12.4: "I want the Instagram story tile for
    playlists to look like this")."""
    from PIL import Image, ImageDraw

    if label:
        top_h = round(CARD_WIDTH * WIDE[1] / WIDE[0])
        square = _wide(picture, title, minutes, label, logos).resize((CARD_WIDTH, top_h),
                                                              Image.LANCZOS)
    else:
        top_h = CARD_WIDTH
        square = _preview(picture, title, minutes, logos=logos).resize((CARD_WIDTH, CARD_WIDTH),
                                                          Image.LANCZOS)
    measure = ImageDraw.Draw(square)
    title_font = _font("Geist-SemiBold.ttf", 46)
    host_font = _font("Geist-Regular.ttf", 34)
    pad = 44
    # Every line of the title (§615): the strip grows to hold it.
    lines = _wrap(measure, title or "A FAM episode", title_font, CARD_WIDTH - 2 * pad)
    strip_h = 40 + 58 * len(lines) + 12 + 42 + 36
    card = Image.new("RGBA", (CARD_WIDTH, top_h + strip_h), STRIP + (255,))
    card.paste(square, (0, 0))
    d = ImageDraw.Draw(card)
    y = top_h + 40
    for line in lines:
        d.text((pad, y), line, font=title_font, fill=STRIP_TITLE)
        y += 58
    d.text((pad, y + 12), host or "familiarize.net", font=host_font, fill=STRIP_HOST)
    mask = Image.new("L", card.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, card.size[0] - 1, card.size[1] - 1),
                                           radius=CARD_RADIUS, fill=255)
    card.putalpha(mask)
    return card


def card(picture: Optional[bytes], title: str, minutes: float,
         host: str = "", label: str = "", logos=()) -> Optional[bytes]:
    """The player card as PNG bytes (a sticker); `None` only if Pillow fails."""
    try:
        out = io.BytesIO()
        _card(picture, title, minutes, host, label, logos).save(out, format="PNG", optimize=True)
        return out.getvalue()
    except Exception:  # noqa: BLE001 - never worth a 500
        log.exception("story card: could not draw")
        return None


def _ground(picture: Optional[bytes]):
    """The story's 9:16 ground: the picture filling it, blurred and
    darkened, else FAM's dark ground with a copper glow."""
    from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageOps

    w, h = STORY
    if picture:
        try:
            im = ImageOps.exif_transpose(Image.open(io.BytesIO(picture))).convert("RGB")
            im = ImageOps.fit(im, (w // 4, h // 4), Image.LANCZOS)
            im = im.filter(ImageFilter.GaussianBlur(14)).resize((w, h), Image.LANCZOS)
            return ImageEnhance.Brightness(im).enhance(0.42)
        except Exception:  # noqa: BLE001 - the plain ground instead
            pass
    im = Image.new("RGB", (w, h), GROUND)
    ImageDraw.Draw(im).ellipse((-500, -400, 1100, 1100), fill=(84, 66, 52))
    return im.filter(ImageFilter.GaussianBlur(180))


def story(picture: Optional[bytes], title: str, minutes: float,
          host: str = "", label: str = "", logos=()) -> Optional[bytes]:
    """The whole 1080x1920 story, the card centred, as JPEG bytes."""
    try:
        from PIL import Image, ImageFilter

        ground = _ground(picture)
        c = _card(picture, title, minutes, host, label, logos)
        x = (STORY[0] - c.size[0]) // 2
        y = (STORY[1] - c.size[1]) // 2
        shadow = Image.new("L", ground.size, 0)
        shadow.paste(c.getchannel("A"), (x, y + 18))
        shadow = shadow.filter(ImageFilter.GaussianBlur(28))
        ground.paste(Image.new("RGB", ground.size, (0, 0, 0)), (0, 0),
                     shadow.point(lambda v: int(v * 0.55)))
        ground.paste(c, (x, y), c)
        out = io.BytesIO()
        ground.save(out, format="JPEG", quality=QUALITY, optimize=True)
        return out.getvalue()
    except Exception:  # noqa: BLE001 - never worth a 500
        log.exception("story: could not draw")
        return None


# --- The sealed invitation (§1008, sealed-invitation-plan.md) -----------------
#
# An invite's picture: the envelope front on, "for TJ" in handwriting, the wax
# seal with the FAM wordmark, and a drawn "Open". Measured in the plan's own
# units, an envelope 280 wide and 190 tall, scaled together. The landing page
# draws the same object from the same numbers.

#: The invitation's two shapes. Which one Messages shows larger is being tried
#: on real phones; the square is what a link names until that is answered.
INVITE_SHAPES = {"square": (1200, 1200), "tall": (1200, 1500)}
ENVELOPE = (280, 190)
ENVELOPE_RADIUS = 8
#: Paper, lightest first: the flap, the bottom fold, the left, the right.
PAPERS = ((248, 240, 223), (245, 235, 213), (238, 225, 196), (233, 219, 188))
#: The wax, lit from the upper left, and the darker ring inside its edge. Dark
#: wine, so the wordmark's copper reads on it (the owner's pick, 12.30).
WAX_LIT, WAX_DEEP, WAX_RING = (146, 48, 66), (84, 20, 36), (62, 12, 24)
SEAL = 72
#: The flap's tip, which the seal sits on.
SEAL_AT = (140, 114)
#: The wordmark's share of the seal's width.
SEAL_LOGO = 0.64
#: Handwriting ink: dark brown, never black.
WRITING = (59, 42, 32)
WRITING_FACE = "Caveat-SemiBold.ttf"


def _drawable(font, text: str) -> bool:
    """Whether `font` holds every letter of `text`: a missing one is drawn as
    the font's empty box, which on an envelope is worse than no name."""
    try:
        missing = font.getmask("\U0010fffd")
        blank = (missing.size, bytes(missing))
        for c in set(text):
            if c.isspace():
                continue
            mask = font.getmask(c)
            if (mask.size, bytes(mask)) == blank:
                return False
        return True
    except Exception:  # noqa: BLE001 - said as a nameless envelope
        return False


def _address(name: str, u: float) -> tuple[str, int]:
    """What the envelope is addressed to and the size it is written at, in
    pixels, at `u` pixels a unit: as large as the room below the seal and the
    envelope's width allow. A name the handwriting cannot spell leaves "for
    you"."""
    size = round(35 * u)
    words = f"for {name}" if name else "for you"
    if name and not _drawable(_font(WRITING_FACE, size), words):
        words = "for you"
    while size > 18 * u and _font(WRITING_FACE, size).getlength(words) > 236 * u:
        size -= 2
    return words, size


def handwriting(name: str = "") -> Optional[tuple[bytes, int, int]]:
    """The envelope's address on its own, for the page's envelope: a clear
    PNG, and its width and height in the envelope's units. The page draws it
    as a picture so the handwriting is there in the first frame, the same as
    the message's preview, whatever fonts have arrived. `None` if Pillow
    fails: an envelope with no address is still an envelope."""
    from PIL import Image, ImageDraw

    try:
        u = 3.4                                 # three pixels a point, and a little
        words, size = _address(name, u)
        font = _font(WRITING_FACE, size)
        wide = round((font.getlength(words) + 0.5 * size) / u) + 1
        high = 44
        ink = Image.new("L", (round(wide * u), round(high * u)), 0)
        ImageDraw.Draw(ink).text((ink.width / 2, ink.height / 2), words,
                                 font=font, fill=255, anchor="mm")
        # Sixteen strengths of one ink: a tenth of the size of full colour.
        levels = ink.point(lambda v: v // 17).convert("P")
        levels.putpalette(list(WRITING) * 16 + [0] * (768 - 48))
        out = io.BytesIO()
        levels.save(out, "PNG", optimize=True, bits=4,
                    transparency=bytes(i * 17 for i in range(16)))
        return out.getvalue(), wide, high
    except Exception:  # noqa: BLE001
        log.exception("link preview: could not write an envelope's address")
        return None


def _radial(size: int, lit, deep):
    """A disc's ground, lit from the upper left: `lit` there, `deep` away."""
    from PIL import Image

    small = 96
    im = Image.new("RGB", (small, small))
    px = im.load()
    for y in range(small):
        for x in range(small):
            t = min(1.0, ((x / small - 0.35) ** 2 + (y / small - 0.30) ** 2) ** 0.5 / 0.78)
            px[x, y] = tuple(round(a + (b - a) * t) for a, b in zip(lit, deep))
    return im.resize((size, size), Image.BICUBIC)


def _seal(im, cx: float, cy: float, side: int) -> None:
    """The wax seal, `side` pixels across, with the wordmark whole on it."""
    from PIL import Image, ImageDraw, ImageFilter

    k = 3
    n = side * k
    disc = Image.new("L", (n, n), 0)
    ImageDraw.Draw(disc).ellipse((0, 0, n - 1, n - 1), fill=255)
    disc = disc.resize((side, side), Image.LANCZOS)
    left, top = round(cx - side / 2), round(cy - side / 2)
    shadow = Image.new("L", im.size, 0)
    shadow.paste(disc.point(lambda v: v * 120 // 255), (left, top + side // 16))
    shadow = shadow.filter(ImageFilter.GaussianBlur(side / 18))
    im.paste(Image.new("RGB", im.size, (60, 16, 10)), (0, 0), shadow)
    im.paste(_radial(side, WAX_LIT, WAX_DEEP), (left, top), disc)
    edge = max(2, round(side * 0.055))
    ring = Image.new("L", (n, n), 0)
    d = ImageDraw.Draw(ring)
    d.ellipse((0, 0, n - 1, n - 1), fill=150)
    d.ellipse((edge * k, edge * k, n - 1 - edge * k, n - 1 - edge * k), fill=0)
    ring = ring.resize((side, side), Image.LANCZOS)
    im.paste(Image.new("RGB", (side, side), WAX_RING), (left, top), ring)
    cap = side * SEAL_LOGO / wordmark_width(1.0)
    _wordmark(im, cx - side * SEAL_LOGO / 2, cy - cap / 2, cap)


def _envelope(im, left: int, top: int, width: int, name: str) -> None:
    """The sealed envelope, `width` pixels wide, addressed to `name`."""
    from PIL import Image, ImageDraw, ImageFilter

    u = width / ENVELOPE[0]
    height = round(ENVELOPE[1] * u)
    k = 2
    w, h = width * k, height * k
    art = Image.new("RGB", (w, h), PAPERS[3])
    d = ImageDraw.Draw(art)
    d.polygon([(0, 0), (w / 2, h * 0.56), (0, h)], fill=PAPERS[2])
    d.polygon([(w, 0), (w / 2, h * 0.56), (w, h)], fill=PAPERS[3])
    d.polygon([(0, h), (w / 2, h * 0.5), (w, h)], fill=PAPERS[1])
    # The flap lies over the folds, so its edge throws a soft line on them.
    flap = [(0, 0), (w, 0), (w / 2, h * 0.6)]
    shade = Image.new("L", (w, h), 0)
    ImageDraw.Draw(shade).polygon([(x, y + 3 * u * k) for x, y in flap], fill=90)
    shade = shade.filter(ImageFilter.GaussianBlur(3 * u * k))
    art.paste(Image.new("RGB", (w, h), (120, 92, 60)), (0, 0), shade)
    ImageDraw.Draw(art).polygon(flap, fill=PAPERS[0])
    # Everything is cut to the envelope's rounded edge, the flap with it.
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w - 1, h - 1),
                                           radius=ENVELOPE_RADIUS * u * k, fill=255)
    art = art.resize((width, height), Image.LANCZOS)
    mask = mask.resize((width, height), Image.LANCZOS)
    shadow = Image.new("L", im.size, 0)
    shadow.paste(mask.point(lambda v: v * 150 // 255), (left, top + round(9 * u)))
    shadow = shadow.filter(ImageFilter.GaussianBlur(12 * u))
    im.paste(Image.new("RGB", im.size, (8, 6, 10)), (0, 0), shadow)
    im.paste(art, (left, top), mask)

    d = ImageDraw.Draw(im)
    words, size = _address(name, u)
    d.text((left + width / 2, top + 168 * u), words,
           font=_font(WRITING_FACE, size), fill=WRITING, anchor="mm")
    _seal(im, left + SEAL_AT[0] * u, top + SEAL_AT[1] * u, round(SEAL * u))


#: The card inside the envelope: how wide a name may run on it, in units, and
#: the sizes it is tried at (sealed-invitation-plan.md 5.5).
CARD_NAME_ROOM, CARD_NAME_SIZES = 212, range(44, 23, -2)


def card_name_size(name: str) -> int:
    """The largest size, in units, "{name}," fits on the page's card at, or 0
    when it does not fit at the smallest. A name the brand's face has no
    letters for is set by the phone's own, counted a full square a letter."""
    try:
        for size in CARD_NAME_SIZES:
            font = _font("BricolageGrotesque-Bold.ttf", size)
            wide = (font.getlength(f"{name},") if _drawable(font, name)
                    else size * (len(name) + 0.4))
            if wide <= CARD_NAME_ROOM:
                return size
        return 0
    except Exception:  # noqa: BLE001 - the nameless card is still a card
        log.exception("link preview: could not measure an invited name")
        return 0


def _invitation(name: str, shape: str):
    from PIL import Image, ImageDraw, ImageFilter

    w, h = INVITE_SHAPES[shape]
    im = Image.new("RGB", (w, h), INK)
    glow = ImageDraw.Draw(im)
    glow.ellipse((w * 0.02, h * 0.02, w * 0.98, h * 0.84), fill=(92, 54, 46))
    im = im.filter(ImageFilter.GaussianBlur(150))
    width = 1080
    tall = round(width * ENVELOPE[1] / ENVELOPE[0])
    pill_w, pill_h, gap = 420, 124, 84
    top = (h - tall - gap - pill_h) // 2
    _envelope(im, (w - width) // 2, top, width, name)
    y = top + tall + gap
    pill = Image.new("L", (pill_w * 4, pill_h * 4), 0)
    ImageDraw.Draw(pill).rounded_rectangle((0, 0, pill_w * 4 - 1, pill_h * 4 - 1),
                                           radius=pill_h * 2, fill=255)
    pill = pill.resize((pill_w, pill_h), Image.LANCZOS)
    im.paste(Image.new("RGB", (pill_w, pill_h), COPPER), ((w - pill_w) // 2, y), pill)
    d = ImageDraw.Draw(im)
    d.text((w / 2, y + pill_h / 2), "Open", font=_font("Geist-SemiBold.ttf", 58),
           fill=INK, anchor="mm")
    return im


def invitation(name: str = "", shape: str = "square") -> Optional[bytes]:
    """The picture an invite link previews with: a sealed envelope "for
    {name}", or "for you" with none. `None` only if Pillow itself fails."""
    try:
        return _jpeg(_invitation(name, shape if shape in INVITE_SHAPES else "square"))
    except Exception:  # noqa: BLE001 - a link without a picture still works
        log.exception("link preview: could not draw an invitation")
        return None
