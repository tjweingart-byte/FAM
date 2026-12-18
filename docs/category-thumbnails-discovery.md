# Category thumbnails: Phase 0 discovery

Notes for `category-thumbnails-plan.md` (Brady, 16 Dec 2026), written before
any code changed. Answers every question in the plan's Section 4, then lists
where the codebase disagrees with the plan and what I recommend instead.

**The one thing to decide before Phase 1 is item 1 under "Where the plan and
the code disagree".** Everything else can go ahead on the defaults.

---

## Categories page

| Question | Answer |
|---|---|
| Where the page lives | `admin_ui/tracker.html`: one HTML file of plain JavaScript, no framework. The page is `<div class="page" data-page="categories">` (line ~554), reached by hash routing (`#categories`). Tree code is `drawTree` / `ctRows` (line ~2446). |
| How rows are drawn | `ctRows` builds nested `<details><summary class="ct-row">` per node with children, and `<div class="ct-row leaf">` per leaf. Each row: chevron SVG, `.ct-name`, child count, made/heard bar and numbers. |
| What a click does today | A click **anywhere on a `<summary>` row** opens or closes it (native `<details>`). Leaf rows do nothing. The name is **not** a separate click target. So "chevron toggles, name opens the popup" needs the name's click to call `preventDefault()` on the summary toggle. |
| Data the tree gets | `GET /api/admin/categories/tree` → `categories.outline()`: `facets[]`, each `{id, label, size, total, children[]}`, each child `{id, label, source, total, episodes, heard_total, children[]}`. No thumbnail fields yet. |
| Category data model | `categories.CategoryStore`, table `categories` in `categories.db` (SQLite, or Postgres when `DATABASE_URL` is set). Id is a **normalised text name** (`"college football"`: letters, digits, spaces). Parent is `parent_id TEXT`. Depth comes from walking `ancestors()`. |
| Are facets rows? | **No.** The 8 facets are roots defined in code (`topics.TAG_LABELS`: sports→Sport, business, money→Money & markets, tech→Technology, science, health→Health & mind, culture, world). The tree's top-level nodes have a facet as `parent_id`. Facets **do** have pictures of their own in the thumbnail store (they were the first eight painted). |
| Size | Sport alone has ~215 nodes; whole tree ~400+ (reviewed tree, §827). |

## Thumbnails today

| Question | Answer |
|---|---|
| How a category's picture is stored | `thumbnails.py`, table `thumbnails` in `thumbnails.db`, **one row per node, keyed by the node id** (`node_id TEXT PRIMARY KEY`). The row holds the picture itself (`image` BLOB: either the bytes, or a pointer into the R2 bucket, §330), `mime`, `status` (`approved` / `review` / `rejected` / `failed`), `scene`, `check_json`, `created_at`, `updated_at`, plus a "pending repaint" set of columns. There is no category→thumbnail foreign key: the category *is* the key. |
| Several pictures per category | **Yes, already.** Broad nodes hold up to 4 (§507, §778): extra rows `football#2`, `football#3`, ... beside `football`. An episode on the node wears one of them, chosen by scene words or a stable hash (`choose_picture`). The admin "Add…" upload also makes these. |
| Category with no picture | **The app falls back.** `pick_for_tile` / `pick_for_player` borrow the nearest painted ancestor, then the facet (§214), marked `thumb_borrowed`. So the popup's "Inherited from X" state is needed. |
| Where files live | `image_store.py`: with a bucket (`AUDIO_STORE=r2`), `images/thumb/<sha256>.webp`, **content-addressed**; the row keeps a pointer. Without one (staging, tests) the bytes stay in the row. Served by `GET /api/thumb/<node>?v=<updated_at>` with a one-year immutable cache. A bucket object is deleted (`_release`) when no row points at it any more. |
| Resizing service / CDN | None. Pillow (13.0) on the server does all resizing. |
| The existing Thumbnails page | `/admin/thumbnails` (`admin_ui/thumbnails.html`, PROBLEMS.md §160, §813). Lists every row with status, approves/rejects/repaints generated pictures, and since §813 has **Replace…** and **Add…** upload on every card (`POST /api/admin/thumbnails/upload`, `thumbnails.upload`). It must keep working. |
| Exact spec of stored pictures | **4:3, 480×360, WebP (quality 80), ~30 KB.** `STORED_WIDTH, STORED_HEIGHT = 480, 360` in `thumbnails.py`. Every stored picture, painted or uploaded, goes through `_resize`, so this is uniform. (No database here to sample 20 real files from; the constant and `_resize` guarantee it.) The player and tiles show 4:3 (rule `player-layout`, §192). |
| Today's upload rules | Any file Pillow can read (JPEG, PNG, WebP, **GIF**), up to 12 MB (`MAX_UPLOAD_BYTES`), **centre-cropped to 4:3** and scaled to 480×360. EXIF rotation applied, transparency drawn white. This is the auto-crop the plan's D6 forbids. |
| Dates | Every row has `created_at` (kept across replacements) and `updated_at` (the picture's version; also bumped by approve/reject). So every existing picture has a date; `updated_at` is the closest to "when this picture was made". No "Date unknown" case for legacy rows, unless we choose to treat status-change bumps as unreliable. |
| How the app gets the picture | Tile and player payloads carry `thumb` = `/api/thumb/<row>?v=<updated_at>`. A new picture is a new `updated_at`, so a new URL: no cache shows the old one. Other server processes pick up the change within 30 s (`REFRESH_SECONDS`). |

## Platform

| Question | Answer |
|---|---|
| Server | FastAPI, one large `app.py`. |
| Admin front end | Plain JS in single HTML files; `api(path, body)` helper (`fetch`, JSON, same-origin cookie). No component library and **no modal yet**: the native `<dialog>` element is the natural choice (focus trap and Esc for free). |
| Admin auth | `_require_admin(request)` on every `/api/admin/*` route (admin accounts from `FAM_ADMIN_ACCOUNTS`). Pages are shells; the endpoints check. |
| Upload transport | Existing upload sends JSON with a `data:` URL, not multipart. I'll keep that convention. |
| Image library | Pillow 13 (reads size, decodes, resizes, can compute a dominant colour). |
| Tests | pytest (`tests/test_thumbnails.py` 79 tests, `tests/test_admin_category_tree.py`). Playwright is installed; smoke runs (`tools/smoke_*.py`) cover the app, not admin. `./dev.sh check` is the gate. |

---

## Where the plan and the code disagree

### 1. P1 (library table, category points at it by id): recommend an adaptation

The plan assumed a category points at an image. Here the picture row **is**
the category (keyed by node id), and about a dozen read paths depend on that:
`pick`, `pick_for_tile`, `pick_for_player`, `choose_picture`, `spread`, the
approved map, `/api/thumb/<node>`, `rename` (tree migration), extras
`node#N`, the review page. Moving all of them to a join is a large, risky
change to every tile and the player, for no gain the admin can see.

**Recommended: keep the node rows as they are, and add the library beside
them in `thumbnails.db`.**

- New table `thumbnail_library` (the name `thumbnails` is taken): `id`,
  `sha256` (unique), `image` (bucket pointer or bytes, like the node row),
  `mime`, `width`, `height`, `bytes`, `title`, `dominant_hex`, `hue`,
  `saturation`, `lightness`, `origin_node`, `source`
  (`upload` / `generated` / `legacy`), `created_at`, `created_by`.
- New column `thumbnails.library_id`: which library image a node row wears.
- **Assigning** an image to a category writes that library image into the
  node's own row (`put`), with a new `updated_at`. Every existing reader keeps
  working unchanged, and the app sees a new URL.
- **P2 holds:** the bucket is content-addressed, so "copying" is copying a
  pointer, not bytes, and `_release` will also count library rows before
  deleting an object. A replaced picture stays in the library and can be
  picked again. (Without a bucket the ~30 KB bytes are duplicated into the
  row; acceptable.)
- `category_thumbnail_history` as in the plan, keyed by node id.
- "Used by N" = node rows with that `library_id`.
- Backfill: one library row per distinct `sha256` across all node rows
  (approved ones, plus held/rejected ones as unused library entries? See
  question Q6), `origin_node` = shallowest node using it.

This is "the smaller and safer change" the plan's Section 5 allows for. I
won't start Phase 1 until Brady agrees, because the plan says not to swap
approaches quietly.

### 2. A2, the upload spec: use the stored shape

Proposed `THUMBNAIL_SPEC`, from what exists:

- Types: JPEG, PNG, WebP (sniffed from bytes). GIF and SVG refused.
- Aspect: **4:3** ±1%.
- Minimum: **480×360** (the stored size). Larger is scaled down to 480×360
  WebP; never up, never cropped.
- Max file: **12 MB** (today's `MAX_UPLOAD_BYTES`).

The plan's placeholder (16:9, 1280×720) would be wrong here: tiles and the
player are 4:3. Brady may prefer a higher minimum (e.g. 960×720) so pictures
stay sharp on phones at 2×; but stored pictures are 480×360 today, so a
higher minimum buys nothing until the stored size changes too.

### 3. Several pictures per category

Broad categories already hold up to four. The plan's popup shows one. Default:
the popup shows and replaces the category's **main** picture (row `node`),
and lists its extra pictures underneath as small read-only previews with a
link to `/admin/thumbnails` to manage them.

### 4. Pictures waiting for review

A row can be `review`, `rejected` or `failed`, or have a repaint pending. The
popup will show the live picture only, and say "A new picture is waiting for
review on the Thumbnails page" when one is.

### 5. The existing Thumbnails page keeps its own upload

It centre-crops. Default: leave it as it is (the plan says don't break it); the
strict gate applies to the new popup only. Worth deciding whether both
should eventually use the same strict gate.

### 6. Preview size

Stored pictures are already 480×360 / ~30 KB, so no separate `preview_url` is
needed: the grid uses the stored picture.

---

## Questions for Brady (A1–A4 plus new ones)

| # | Question | Default if no answer |
|---|---|---|
| **Q0** | **Accept the library-beside-the-rows design (item 1 above)?** | Blocking: I wait for a yes. |
| A1 | Upload: automatic allow/deny, or a preview with Allow/Deny first? | Automatic, with Undo. |
| A2 | Spec: JPEG/PNG/WebP, 4:3, at least 480×360, at most 12 MB? | Yes, as listed. |
| A3 | Facets have pictures of their own: make facet headers clickable? | Yes, they have rows. |
| A4 | Tiny thumbnail or "missing" marker on each tree row? | Not built. |
| Q5 | Extra pictures (`node#2`...): show read-only in the popup? | Yes, read-only, link to Thumbnails page. |
| Q6 | Put rejected/failed/held pictures in the library as choosable? | No: only pictures that were approved at some point. |
| Q7 | Should `/admin/thumbnails`' own Replace/Add use the strict gate too? | No, unchanged. |
