# FAM — "College Sports" picker: implementation plan

**For:** Claude Code, working in the FAM repo
**Screen:** topic picker → Sports tab ("Pick what you care about")
**Data file:** `college_sports.json` (same folder as this plan)
**Season audited:** 2026-27, as of 2026-12-15

---

## 1. What we're changing and why

Today the Sports tab has two separate league tiles, **College Football** and **College Basketball**. Each opens its own list of teams. Someone who follows Alabama has to find Alabama twice, and there is no way at all to follow Alabama baseball or softball.

People follow a *school*, then care about some of its sports. The picker should work the same way:

1. One tile: **College Sports** (replaces both tiles).
2. Tap it → a list of schools, grouped by conference.
3. Tap **(+)** on a school → that school's sports drop down directly beneath it, and the user picks the ones they want.
4. School logos appear instantly. No blank circles.

### Current state (annotated by Brady)

**Leagues grid — the two tiles to merge into one**

![Leagues grid with College Basketball and College Football circled; note reads "Simplify to one category? College sports"](images/01-leagues-grid-current.png)

**Team list — logos not loading; (+) should open a sport dropdown**

![College Basketball team list under an SEC heading; Alabama, Arkansas and Auburn show blank logo circles. Notes read "Make it so the logos load instantly" and "When you click (+) on a team, all the sports should drop down below it so you can choose to follow certain sports for that college"](images/02-team-list-current.jpg)

---

## 2. Step 0 — read before you write

This plan was written from screenshots, not from the code. Before changing anything, find and report back on:

- The component(s) that render the Sports tab grid, the league drill-in list, the `(+)` button, and the selected-items tray above **Save**.
- Where the leagues and teams come from (hard-coded list, DB table, API) and how a followed item is stored on the user profile.
- Which feed "College Basketball" currently maps to (men's only, or both).
- Where team logos come from and how they are loaded.
- How a followed team becomes a topic for brief generation (what string or ID the pipeline receives).

Post a short summary of what you found and any conflict with this plan **before** starting section 5. If something here contradicts the codebase, the codebase's conventions win for naming and structure; the behaviour in sections 3 and 4 does not change without asking.

---

## 3. Target behaviour

### 3.1 Leagues grid

- Remove the **College Football** and **College Basketball** tiles.
- Add one **College Sports** tile in the same alphabetical position ("College Sports" sorts where "College Basketball" was).
- Every other tile is untouched.

### 3.2 College Sports screen

Same layout as today's drill-in screen (screenshot 2), with these differences:

| Element | Behaviour |
|---|---|
| `‹ All sports` | Unchanged. Returns to the grid. |
| Top row | **College Sports** with `(+)`. Tapping `(+)` drops down the list of sports for *national* coverage (e.g. "College Football — national"). This keeps what people can do today: follow all of college football without picking a school. |
| Conference headings | In the order of `picker_group_order` in the data file: SEC, Big Ten, Big 12, ACC, Pac-12, American, Mountain West, Sun Belt, MAC, Conference USA, Big East. |
| School rows | Logo, display name (e.g. "Alabama Crimson Tide"), `(+)`. Alphabetical within the conference, as in the data file. |
| Search | The existing search bar must find schools by school name or nickname. A query that includes a sport ("alabama softball") opens that school's dropdown. |

### 3.3 The sport dropdown

When the user taps `(+)` on a school:

- The row expands **in place**; its sports appear directly below it, indented, pushing the rest of the list down. No modal, no new screen.
- The list contains **only the sports that school actually has** (the `sports` array for that school). Vanderbilt shows no Softball. Gonzaga shows no Football.
- Order follows `sports[].order` in the data file: Football, Men's Basketball, Women's Basketball, Baseball, Softball, then the rest.
- First item is **All sports** — a shortcut that selects every sport listed for that school.
- Each sport is its own toggle. Tapping a sport follows/unfollows just that sport.
- **Nothing is followed just by opening the dropdown.** Today `(+)` follows immediately; now `(+)` only opens the list. Why: a school with 14 sports should not silently add 14 topics.
- The `(+)` on the school row reflects state: `+` (nothing followed), a count badge (some followed, e.g. "2"), a check (all followed).
- Tapping the row again collapses it. Opening another school collapses the previous one, so the list stays scannable.
- Selections are kept when the dropdown collapses and are committed by **Save**, same as every other topic on this screen.

### 3.4 Selected-items tray

- One chip per school (its logo), not one per sport. Why: following 5 Alabama sports should not fill the tray with 5 identical logos.
- Tapping the chip scrolls to that school and opens its dropdown.

### 3.5 Logos load instantly

Screenshot 2 shows three blank circles (Alabama, Arkansas, Auburn) beside loaded ones. Requirement: **no logo is ever a blank circle, on first open, on a slow connection, or offline.**

Do this in order and stop when the requirement is met:

1. **Find the cause first.** Blank-while-others-load usually means one of: missing/404 URLs for those schools, oversized source images, or images fetched one at a time as rows mount. Check all three and say which it is.
2. **Ship the logos with the app.** There are 152 schools; at ~96 px each this is a small, fixed set. Bundle them as local assets keyed by school `id`, so the list renders from disk with zero network requests. This is the preferred fix.
3. If bundling is not possible in this stack, **prefetch and cache**: warm the full set when the Sports tab opens (not when each row scrolls into view), serve small pre-sized files from a CDN with long cache headers, and persist the cache across launches.
4. **Always render a fallback.** While (or if) an image is unavailable, show the school's initials in the circle. Fixed-size container so nothing shifts when the image arrives.
5. Add a check that fails the build/test run if any school `id` in the data file has no logo asset.

Apply the same loading approach to the pro-league tiles if they share the component.

---

## 4. Data

### 4.1 `college_sports.json`

```
meta                 season, scope, counts
sports[]             key, label, short, order      ← the 14 sports and their display order
picker_group_order   conference headings, in order
schools[]            id, school, nickname, display_name,
                     picker_group        ← heading the school appears under
                     primary_conference  ← where its non-football sports play
                     football            ← { subdivision, conference } or null
                     sports[]            ← keys of the sports the school sponsors
                     needs_review        ← present only on rows flagged in section 6.3
```

Load this as seed data in whatever form the codebase already uses for leagues and teams (see Step 0). Do not hard-code school or sport lists anywhere else; the dropdown must be driven by `schools[].sports`.

### 4.2 What a follow is

A follow is the pair **(school id, sport key)**, e.g. `alabama` + `softball`. National coverage is **(null, sport key)**.

For brief generation, build the topic text from the school name and sport label — "Alabama softball", "Tennessee women's basketball" — not from the nickname. Why: several schools use a different nickname for women's teams (Lady Vols, Cowgirls, Rainbow Wahine), so "Tennessee Volunteers women's basketball" searches worse than "Tennessee women's basketball".

### 4.3 Migrating existing follows

Nobody should lose a team they already follow.

| Existing follow | Becomes |
|---|---|
| A team under College Football | (that school, `football`) |
| A team under College Basketball | (that school, `mbb`) — confirm in Step 0 that the current category is men's |
| "College Football" league itself | (national, `football`) |
| "College Basketball" league itself | (national, `mbb`) |

Write the migration so it can be run twice safely, and log any existing follow that does not match a school `id` in the data file instead of dropping it.

### 4.4 Sports without a live data feed

Football and basketball have structured score/stat feeds available. Most of the other 11 sports do not. Check what the pipeline needs to make a brief for a (school, sport) topic:

- If headlines/research alone are enough, enable all 14 sports.
- If a brief requires a structured feed, add an `enabled` flag per sport, default the unsupported ones to off, and hide them from the dropdown. Report which sports ended up off.

---

## 5. Build order

1. **Step 0 report** (section 2). Wait for a go-ahead if anything conflicts.
2. **Seed data.** Load `college_sports.json`; add the missing-logo check from 3.5.
3. **Follow model + migration** (4.2, 4.3), with tests for each row of the migration table.
4. **Leagues grid.** Swap the two tiles for one (3.1).
5. **College Sports screen** with conference headings and school rows (3.2), no dropdown yet.
6. **Sport dropdown** (3.3) and tray chips (3.4).
7. **Search** for school, nickname and school+sport.
8. **Logos** (3.5).
9. **Brief pipeline**: confirm a (school, sport) follow produces a brief; apply 4.4.
10. **Clean up**: delete the old College Football / College Basketball list code and any now-unused data.

Keep each step a separate commit so any one can be reverted.

---

## 6. The audit

### 6.1 Scope

152 schools:

- all **138 FBS football schools** for 2026 (ten conferences plus independents Notre Dame and UConn), and
- the **14 non-FBS schools** that are full members of those conferences or of the Big East: Gonzaga, Wichita State, UC Davis, Grand Canyon, and ten Big East schools.

This covers everything the two current tiles would reasonably hold for football, plus the major basketball-only programs. The rest of Division I (about 210 more schools — WCC, Atlantic 10, Ivy, etc.) is not included; the data format takes more schools without code changes.

2026-27 realignment is reflected: the rebuilt Pac-12 (Boise State, Colorado State, Fresno State, San Diego State, Utah State, Texas State, Gonzaga); UTEP, Hawaii, UC Davis and Grand Canyon in the Mountain West; North Dakota State and Northern Illinois as Mountain West football-only members; Sacramento State as a MAC football-only member; Louisiana Tech in the Sun Belt.

### 6.2 The 14 sports

Chosen as the team sports with regular national coverage, plus wrestling and women's gymnastics, which are headline sports at the schools that have them (Iowa, Penn State, LSU, Oklahoma).

| Sport | Key | Schools offering it (of 152) |
|---|---|:-:|
| Football | `football` | 142 |
| Men's Basketball | `mbb` | 152 |
| Women's Basketball | `wbb` | 152 |
| Baseball | `baseball` | 135 |
| Softball | `softball` | 129 |
| Women's Volleyball | `wvb` | 150 |
| Men's Soccer | `msoc` | 74 |
| Women's Soccer | `wsoc` | 149 |
| Men's Ice Hockey | `mhockey` | 17 |
| Women's Ice Hockey | `whockey` | 9 |
| Men's Lacrosse | `mlax` | 21 |
| Women's Lacrosse | `wlax` | 51 |
| Wrestling | `wrestling` | 39 |
| Women's Gymnastics | `wgym` | 47 |

Things the dropdown must get right, because they are where a "show every sport for every school" shortcut would be wrong:

- **Only 2 of 16 SEC schools have men's soccer** (Kentucky, South Carolina); most Big 12 and Mountain schools have none either.
- **Power-conference schools with no baseball:** Wisconsin, Colorado, Iowa State, SMU, Syracuse.
- **No softball:** Vanderbilt, USC, Miami, SMU, Wake Forest, Cincinnati, Colorado, Kansas State, TCU, West Virginia, among others.
- **No women's volleyball:** Oklahoma State, UMass.
- **Iowa State dropped women's gymnastics in March 2026** — it must not appear.
- **Hockey and men's lacrosse are rare**: 17 schools have men's hockey, 9 have women's hockey, 21 have men's lacrosse.
- **Ten schools have no football** and four more play FCS football (UC Davis, Butler, Georgetown, Villanova) — still listed as Football for those four.

### 6.3 Rows to double-check

Sponsorship was checked against each conference's 2026-27 sponsorship tables. These rows could not be confirmed line-by-line and carry a `needs_review` note in the data file. Verify each against the school's official athletics site before release:

- **Army** — Non-football sports play in the Patriot League; list is from general knowledge, not the conference table.
- **Navy** — Non-football sports play in the Patriot League; list is from general knowledge, not the conference table.
- **North Dakota State** — Football-only in the Mountain West; wrestling confirmed, other sports from general knowledge.
- **Northern Illinois** — Football-only in the Mountain West; wrestling and gymnastics confirmed, other sports from general knowledge.
- **Sacramento State** — Football-only in the MAC; other sports (Big West) from general knowledge.
- **Delaware** — Source table did not split lacrosse or hockey by gender; split is from general knowledge.
- **Liberty** — Source table did not split lacrosse by gender; women's is from general knowledge.
- **Kennesaw State** — Source table did not split lacrosse by gender; women's is from general knowledge.
- **Washington** — Women's gymnastics added from general knowledge; the extracted table row count was one short.

### 6.4 Full matrix

✓ = school sponsors the sport. `*` = flagged in 6.3. Column keys: FB football, MBB/WBB basketball, BSB baseball, SB softball, WVB women's volleyball, MSOC/WSOC soccer, MIH/WIH ice hockey, MLAX/WLAX lacrosse, WR wrestling, WGYM women's gymnastics.

Schools are listed under the conference where they appear in the picker. Notre Dame (football independent) is under the ACC and UConn (football independent) under the Big East, where their other sports play. Army, Navy, North Dakota State, Northern Illinois and Sacramento State are under their football conference.

### SEC (16)

| School | FB | MBB | WBB | BSB | SB | WVB | MSOC | WSOC | MIH | WIH | MLAX | WLAX | WR | WGYM | Total |
|---|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|
| Alabama | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | – | – | ✓ | 8 |
| Arkansas | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | – | – | ✓ | 8 |
| Auburn | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | – | – | ✓ | 8 |
| Florida | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | ✓ | – | ✓ | 9 |
| Georgia | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | – | – | ✓ | 8 |
| Kentucky | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | – | – | – | ✓ | 9 |
| LSU | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | – | – | ✓ | 8 |
| Mississippi State | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | – | – | – | 7 |
| Missouri | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | – | ✓ | ✓ | 9 |
| Oklahoma | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | – | ✓ | ✓ | 9 |
| Ole Miss | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | – | – | – | 7 |
| South Carolina | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | – | – | – | – | 8 |
| Tennessee | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | – | – | – | 7 |
| Texas | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | – | – | – | 7 |
| Texas A&M | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | – | – | – | 7 |
| Vanderbilt | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | ✓ | – | – | – | ✓ | – | – | 7 |

### Big Ten (18)

| School | FB | MBB | WBB | BSB | SB | WVB | MSOC | WSOC | MIH | WIH | MLAX | WLAX | WR | WGYM | Total |
|---|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|
| Illinois | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | – | ✓ | ✓ | 9 |
| Indiana | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | – | – | ✓ | – | 9 |
| Iowa | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | – | ✓ | ✓ | 9 |
| Maryland | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | ✓ | ✓ | ✓ | ✓ | 12 |
| Michigan | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | ✓ | ✓ | ✓ | 13 |
| Michigan State | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | – | ✓ | ✓ | 11 |
| Minnesota | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | ✓ | ✓ | – | – | ✓ | ✓ | 11 |
| Nebraska | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | – | ✓ | ✓ | 9 |
| Northwestern | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | – | ✓ | ✓ | – | 10 |
| Ohio State | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | 14 |
| Oregon | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | ✓ | – | – | 8 |
| Penn State | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | 14 |
| Purdue | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | – | ✓ | – | 8 |
| Rutgers | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | ✓ | ✓ | ✓ | ✓ | 12 |
| UCLA | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | – | – | – | ✓ | 9 |
| USC | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | ✓ | – | – | – | ✓ | – | – | 7 |
| Washington * | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | – | – | – | ✓ | 9 |
| Wisconsin | ✓ | ✓ | ✓ | – | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | ✓ | – | 10 |

### Big 12 (16)

| School | FB | MBB | WBB | BSB | SB | WVB | MSOC | WSOC | MIH | WIH | MLAX | WLAX | WR | WGYM | Total |
|---|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|
| Arizona | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | – | – | ✓ | 8 |
| Arizona State | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | ✓ | – | – | ✓ | ✓ | ✓ | 11 |
| Baylor | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | – | – | – | 7 |
| BYU | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | – | – | ✓ | 8 |
| Cincinnati | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | ✓ | – | – | – | ✓ | – | – | 7 |
| Colorado | ✓ | ✓ | ✓ | – | – | ✓ | – | ✓ | – | – | – | ✓ | – | – | 6 |
| Houston | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | – | – | – | 7 |
| Iowa State | ✓ | ✓ | ✓ | – | ✓ | ✓ | – | ✓ | – | – | – | – | ✓ | – | 7 |
| Kansas | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | – | – | – | 7 |
| Kansas State | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | ✓ | – | – | – | – | – | – | 6 |
| Oklahoma State | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | ✓ | – | – | – | – | ✓ | – | 7 |
| TCU | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | ✓ | – | – | – | – | – | – | 6 |
| Texas Tech | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | – | – | – | 7 |
| UCF | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | – | – | – | – | 8 |
| Utah | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | ✓ | – | – | ✓ | 9 |
| West Virginia | ✓ | ✓ | ✓ | ✓ | – | ✓ | ✓ | ✓ | – | – | – | – | ✓ | ✓ | 9 |

### ACC (18)

| School | FB | MBB | WBB | BSB | SB | WVB | MSOC | WSOC | MIH | WIH | MLAX | WLAX | WR | WGYM | Total |
|---|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|
| Boston College | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | 11 |
| California | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | – | ✓ | – | ✓ | 10 |
| Clemson | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | – | ✓ | – | ✓ | 10 |
| Duke | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | ✓ | ✓ | ✓ | – | 11 |
| Florida State | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | ✓ | – | – | 8 |
| Georgia Tech | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | – | – | – | – | – | – | 6 |
| Louisville | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | – | ✓ | – | – | 9 |
| Miami | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | ✓ | – | – | – | – | – | – | 6 |
| NC State | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | – | – | ✓ | ✓ | 10 |
| North Carolina | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | ✓ | ✓ | ✓ | ✓ | 12 |
| Notre Dame | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | ✓ | – | – | 11 |
| Pittsburgh | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | – | ✓ | ✓ | ✓ | 11 |
| SMU | ✓ | ✓ | ✓ | – | – | ✓ | ✓ | ✓ | – | – | – | – | – | – | 6 |
| Stanford | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | – | ✓ | ✓ | ✓ | 11 |
| Syracuse | ✓ | ✓ | ✓ | – | ✓ | ✓ | ✓ | ✓ | – | ✓ | ✓ | ✓ | – | – | 10 |
| Virginia | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | ✓ | ✓ | ✓ | – | 11 |
| Virginia Tech | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | – | ✓ | ✓ | – | 10 |
| Wake Forest | ✓ | ✓ | ✓ | ✓ | – | ✓ | ✓ | ✓ | – | – | – | – | – | – | 7 |

### Pac-12 (9)

| School | FB | MBB | WBB | BSB | SB | WVB | MSOC | WSOC | MIH | WIH | MLAX | WLAX | WR | WGYM | Total |
|---|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|
| Boise State | ✓ | ✓ | ✓ | – | ✓ | ✓ | – | ✓ | – | – | – | – | – | ✓ | 7 |
| Colorado State | ✓ | ✓ | ✓ | – | ✓ | ✓ | – | ✓ | – | – | – | – | – | – | 6 |
| Fresno State | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | – | – | – | 7 |
| Gonzaga | – | ✓ | ✓ | ✓ | – | ✓ | ✓ | ✓ | – | – | – | – | – | – | 6 |
| Oregon State | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | – | – | ✓ | ✓ | 10 |
| San Diego State | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | – | ✓ | – | – | 9 |
| Texas State | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | – | – | – | 7 |
| Utah State | ✓ | ✓ | ✓ | – | ✓ | ✓ | – | ✓ | – | – | – | – | – | ✓ | 7 |
| Washington State | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | ✓ | – | – | – | – | – | – | 6 |

### American (15)

| School | FB | MBB | WBB | BSB | SB | WVB | MSOC | WSOC | MIH | WIH | MLAX | WLAX | WR | WGYM | Total |
|---|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|
| Army * | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | ✓ | ✓ | – | 12 |
| Charlotte | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | – | ✓ | – | – | 9 |
| East Carolina | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | ✓ | – | – | 8 |
| Florida Atlantic | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | – | – | – | – | 8 |
| Memphis | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | – | – | – | – | 8 |
| Navy * | ✓ | ✓ | ✓ | ✓ | – | ✓ | ✓ | ✓ | – | – | ✓ | ✓ | ✓ | – | 10 |
| North Texas | ✓ | ✓ | ✓ | – | ✓ | ✓ | – | ✓ | – | – | – | – | – | – | 6 |
| Rice | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | ✓ | – | – | – | – | – | – | 6 |
| South Florida | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | – | ✓ | – | – | 9 |
| Temple | ✓ | ✓ | ✓ | – | – | ✓ | ✓ | ✓ | – | – | – | ✓ | – | ✓ | 8 |
| Tulane | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | – | – | – | – | – | 5 |
| Tulsa | ✓ | ✓ | ✓ | – | ✓ | ✓ | ✓ | ✓ | – | – | – | – | – | – | 7 |
| UAB | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | – | – | – | – | 8 |
| UTSA | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | – | – | – | 7 |
| Wichita State | – | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | – | – | – | – | – | – | 5 |

### Mountain West (12)

| School | FB | MBB | WBB | BSB | SB | WVB | MSOC | WSOC | MIH | WIH | MLAX | WLAX | WR | WGYM | Total |
|---|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|
| Air Force | ✓ | ✓ | ✓ | ✓ | – | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | ✓ | ✓ | 11 |
| Grand Canyon | – | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | – | – | – | – | 7 |
| Hawaii | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | – | – | – | 7 |
| Nevada | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | – | – | – | 7 |
| New Mexico | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | – | – | – | 7 |
| North Dakota State * | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | – | ✓ | – | 8 |
| Northern Illinois * | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | – | – | ✓ | ✓ | 10 |
| San Jose State | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | – | – | – | ✓ | 9 |
| UC Davis (FCS football) | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | – | ✓ | – | ✓ | 10 |
| UNLV | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | – | – | – | – | 8 |
| UTEP | ✓ | ✓ | ✓ | – | ✓ | ✓ | – | ✓ | – | – | – | – | – | – | 6 |
| Wyoming | ✓ | ✓ | ✓ | – | – | ✓ | – | ✓ | – | – | – | – | ✓ | – | 6 |

### Sun Belt (14)

| School | FB | MBB | WBB | BSB | SB | WVB | MSOC | WSOC | MIH | WIH | MLAX | WLAX | WR | WGYM | Total |
|---|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|
| App State | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | – | ✓ | – | 8 |
| Arkansas State | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | ✓ | – | – | – | – | – | – | 6 |
| Coastal Carolina | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | – | ✓ | – | – | 9 |
| Georgia Southern | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | – | – | – | – | 8 |
| Georgia State | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | – | – | – | – | 8 |
| James Madison | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | – | ✓ | – | – | 9 |
| Louisiana | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | – | – | – | 7 |
| Louisiana Tech | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | – | – | – | 7 |
| Marshall | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | – | – | – | – | 8 |
| Old Dominion | ✓ | ✓ | ✓ | ✓ | – | ✓ | ✓ | ✓ | – | – | – | ✓ | – | – | 8 |
| South Alabama | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | – | – | – | 7 |
| Southern Miss | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | – | – | – | 7 |
| Troy | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | – | – | – | 7 |
| UL Monroe | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | – | – | – | 7 |

### MAC (13)

| School | FB | MBB | WBB | BSB | SB | WVB | MSOC | WSOC | MIH | WIH | MLAX | WLAX | WR | WGYM | Total |
|---|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|
| Akron | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | – | ✓ | – | – | 9 |
| Ball State | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | – | – | ✓ | 8 |
| Bowling Green | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | – | – | ✓ | 10 |
| Buffalo | ✓ | ✓ | ✓ | – | ✓ | ✓ | – | ✓ | – | – | – | – | ✓ | – | 7 |
| Central Michigan | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | ✓ | ✓ | ✓ | 10 |
| Eastern Michigan | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | ✓ | – | – | – | ✓ | – | ✓ | 8 |
| Kent State | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | ✓ | ✓ | ✓ | 10 |
| Miami (OH) | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | ✓ | – | – | – | – | – | 8 |
| Ohio | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | – | ✓ | – | 8 |
| Sacramento State * | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | – | – | – | ✓ | 9 |
| Toledo | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | – | – | – | 7 |
| UMass | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | ✓ | ✓ | – | ✓ | ✓ | – | – | 10 |
| Western Michigan | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | – | – | ✓ | 10 |

### Conference USA (10)

| School | FB | MBB | WBB | BSB | SB | WVB | MSOC | WSOC | MIH | WIH | MLAX | WLAX | WR | WGYM | Total |
|---|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|
| Delaware * | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | ✓ | ✓ | – | – | 11 |
| FIU | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | – | – | – | – | 8 |
| Jacksonville State | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | – | – | – | 7 |
| Kennesaw State * | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | ✓ | – | – | 8 |
| Liberty * | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | – | ✓ | – | – | 9 |
| Middle Tennessee | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | – | – | – | 7 |
| Missouri State | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | – | – | – | – | 8 |
| New Mexico State | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | – | – | – | 7 |
| Sam Houston | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | – | – | – | 7 |
| Western Kentucky | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | – | – | – | – | 7 |

### Big East (11)

| School | FB | MBB | WBB | BSB | SB | WVB | MSOC | WSOC | MIH | WIH | MLAX | WLAX | WR | WGYM | Total |
|---|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|
| Butler (FCS football) | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | – | ✓ | – | – | 9 |
| Creighton | – | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | – | – | – | – | 7 |
| DePaul | – | ✓ | ✓ | – | ✓ | ✓ | ✓ | ✓ | – | – | – | – | – | – | 6 |
| Georgetown (FCS football) | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | ✓ | ✓ | – | – | 10 |
| Marquette | – | ✓ | ✓ | – | – | ✓ | ✓ | ✓ | – | – | ✓ | ✓ | – | – | 7 |
| Providence | – | ✓ | ✓ | – | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | – | 9 |
| Seton Hall | – | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | – | – | – | – | 7 |
| St. John's | – | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | ✓ | – | – | – | 8 |
| UConn | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | ✓ | – | – | 11 |
| Villanova (FCS football) | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | – | – | ✓ | ✓ | – | – | 10 |
| Xavier | – | ✓ | ✓ | ✓ | – | ✓ | ✓ | ✓ | – | – | – | ✓ | – | – | 7 |


---

## 7. Done when

- [ ] Sports tab shows one **College Sports** tile; College Football and College Basketball tiles are gone.
- [ ] College Sports lists 152 schools under 11 conference headings in the specified order.
- [ ] Tapping `(+)` on a school opens its sports inline and follows nothing by itself.
- [ ] Alabama's dropdown: Football, Men's Basketball, Women's Basketball, Baseball, Softball, Women's Volleyball, Women's Soccer, Women's Gymnastics — and nothing else.
- [ ] Vanderbilt: no Softball. Gonzaga: no Football. Wisconsin: no Baseball. Iowa State: no Baseball, no Women's Gymnastics. Oklahoma State: no Women's Volleyball.
- [ ] "All sports" on Ohio State selects 14 sports; the row shows a check.
- [ ] Selecting 2 sports for a school shows a "2" badge on its row and one chip in the tray.
- [ ] Search "crimson tide" finds Alabama; "alabama softball" opens Alabama's dropdown.
- [ ] A user who followed Georgia under College Football before the change follows (Georgia, Football) after it, and still gets Georgia football briefs.
- [ ] Opening College Sports in airplane mode on a fresh install shows a logo or initials in every row — never an empty circle.
- [ ] Test suite fails if a school in the data file has no logo asset.
- [ ] A new follow such as (LSU, Baseball) produces a brief end to end.

---

## 8. Decisions made here that Brady can overrule

| Decision | Default in this plan | Alternative |
|---|---|---|
| National (no-school) follows | Kept, via `(+)` on the top "College Sports" row | Drop them; schools only |
| Does `(+)` follow anything by itself? | No — it opens the list | Auto-select Football + Men's Basketball on open |
| Dropdowns open at once | One | Many |
| Tray chips | One per school | One per sport |
| Schools included | 152 (FBS + Big East + four others) | All ~360 Division I schools |
| Sports included | 14 | Add track, golf, tennis, swimming, field hockey, beach volleyball, men's volleyball |

---

## 9. Sources

- 2026 FBS membership: ESPN, "College football realignment: Conference changes for 2026" — https://www.espn.com/college-football/story/_/id/49498819/college-football-conference-changes-realignment-fbs
- Sport sponsorship by school: the 2026-27 sponsorship tables on each conference's Wikipedia article (SEC, Big Ten, Big 12, ACC, Pac-12, American, Mountain West, Sun Belt, MAC, Conference USA, Big East), retrieved December 2026.
- Iowa State gymnastics: AP via ESPN, March 2026 — https://africa.espn.com/college-sports/story/_/id/48092623/iowa-state-discontinues-troubled-women-gymnastics-program
- Sacramento State (MAC football, Big West otherwise): https://africa.espn.com/college-football/story/_/id/47933760/mac-add-sacramento-state-football-only-member

Schools add and drop sports every year. Re-run this audit each July.
