import SwiftUI

/// Which of Explore's lists is on show (§1000): Most Played (nil), the
/// friends' (`FAMAPI.friendsList`) or a main category. `root` and `node`
/// are the same list.
struct CategoryState: Equatable {
    var root: String?
    var node: String?

    var atRest: Bool { root == nil }
}

/// The followed star (`M12 2.8l2.8 5.9 6.4.8-4.7 4.4 1.2 6.4L12 17.2l-5.7 3.1 1.2-6.4-4.7-4.4 6.4-.8z`).
struct StarShape: Shape {
    func path(in r: CGRect) -> Path {
        let pts: [(Double, Double)] = [(12, 2.8), (14.8, 8.7), (21.2, 9.5), (16.5, 13.9), (17.7, 20.3),
                                       (12, 17.2), (6.3, 20.3), (7.5, 13.9), (2.8, 9.5), (9.2, 8.7)]
        var p = Path()
        for (i, pt) in pts.enumerated() {
            let c = CGPoint(x: r.minX + r.width * pt.0 / 24, y: r.minY + r.height * pt.1 / 24)
            if i == 0 { p.move(to: c) } else { p.addLine(to: c) }
        }
        p.closeSubpath()
        return p
    }
}

/// **Explore's dropdown** (§1000, `renderExplorePick`, `openExploreMenu`):
/// the list on show is the page's heading, and a tap on it drops the
/// others - Most Played, what your friends are listening to, then every
/// main category in the server's order. A popover from the heading, as the
/// league grid is (§853), never a sheet from the bottom.
struct ExplorePicker: View {
    @EnvironmentObject private var mixes: MixesModel
    @Environment(\.dynamicTypeSize) private var typeSize
    @Binding var state: CategoryState
    @State private var open = false

    /// dailyFAM's tile says the same (§1046).
    static let friendsLabel = "What your friends are listening to"

    private func label(_ id: String) -> String {
        if id.isEmpty { return "Most Played" }
        if id == FAMAPI.friendsList { return Self.friendsLabel }
        return mixes.categoryLabel(id)
    }

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: 15)
        let now = label(state.node ?? "")
        Button { open = true } label: {
            HStack(spacing: 10) {
                Text(now)
                    .font(FAMFont.heading(17, .semibold))
                    .multilineTextAlignment(.leading)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 0)
                WebIcon(path: Icons.chevron, size: 18, line: 2.6)
                    .rotationEffect(.degrees(open ? -90 : 90))
            }
            .foregroundStyle(FAMColor.text)
            .padding(.leading, 16)
            .padding(.trailing, 14)
            .padding(.vertical, 10)
            .frame(maxWidth: .infinity, minHeight: 50)
            .background(FAMColor.surface, in: shape)
            .overlay(shape.stroke(FAMColor.borderStrong))
            .contentShape(shape)
        }
        .buttonStyle(.press)
        .accessibilityLabel("Showing \(now)")
        .accessibilityHint("Chooses another list")
        .popover(isPresented: $open, attachmentAnchor: .rect(.bounds), arrowEdge: .top) {
            menu.presentationCompactAdaptation(.popover)
        }
        .padding(.horizontal, 18)
        .padding(.bottom, 12)
    }

    /// The first two stay put while the categories scroll under them; at
    /// the accessibility sizes they scroll too, or they would be all there
    /// is room for (`large-text`).
    private var menu: some View {
        VStack(alignment: .leading, spacing: 0) {
            if !typeSize.isAccessibilitySize { pinned }
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    if typeSize.isAccessibilitySize { pinned }
                    ForEach(mixes.categories?.facets ?? []) { row($0.id) }
                }
                .padding(.vertical, 6)
            }
        }
        .padding(.horizontal, 7)
        .frame(width: 320)
        // Shorter where the screen is: a small phone, or a heading grown
        // tall with the text, leaves less than this under it.
        .frame(idealHeight: 490, maxHeight: 490)
        .background(FAMColor.surface)
    }

    private var pinned: some View {
        VStack(alignment: .leading, spacing: 0) {
            row("")
            row(FAMAPI.friendsList)
            Rectangle().fill(FAMColor.border).frame(height: 1).padding(.top, 6)
        }
        .padding(.top, 7)
    }

    private func row(_ id: String) -> some View {
        let on = (state.node ?? "") == id
        return Button {
            open = false
            state = id.isEmpty ? CategoryState() : CategoryState(root: id, node: id)
        } label: {
            HStack(spacing: 9) {
                Text(label(id))
                    .font(FAMFont.body(15, on ? .bold : .medium))
                    .multilineTextAlignment(.leading)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 0)
                if !id.isEmpty && mixes.follows(id) {
                    StarShape().fill(FAMColor.copper).frame(width: 11, height: 11)
                        .accessibilityLabel("Following")
                }
                if on { WebIcon(path: Icons.check, size: 13, line: 3).accessibilityHidden(true) }
            }
            .foregroundStyle(on ? FAMColor.copper : FAMColor.text)
            .padding(.horizontal, 11)
            .padding(.vertical, 9)
            .frame(maxWidth: .infinity, minHeight: 46)
            .contentShape(Rectangle())
        }
        .buttonStyle(.press)
        .accessibilityAddTraits(on ? .isSelected : [])
    }
}

/// Explore's panel (`drawCategoryPanel`; §691's cards, §999's order): the
/// ten most heard this week with their numbers, then "More stories" without
/// any. A category's sit under Play all and Follow. The server's order is
/// the order drawn.
struct CategoryPanel: View {
    @EnvironmentObject private var model: AppModel
    @EnvironmentObject private var mixes: MixesModel
    /// "" is Most Played, else `FAMAPI.friendsList` or a category.
    let list: String

    @State private var page: ExploreList?
    @State private var failed = false
    @State private var following = false
    /// What `page` was asked for; while another loads, the last page stays,
    /// inert (`aria-busy`, `inert`, §642/§646).
    @State private var pageNode = ""
    /// The answer has taken 300 ms: the waiting cards may show.
    @State private var slow = false
    /// When they came up.
    @State private var slowSince = Date.distantPast
    /// The list the newest load is for, read by its 300 ms timer.
    @State private var loading = ""
    /// The story whose "Add to playlist" was tapped (`addExploreToPlaylist`).
    @State private var adding: CategoryEpisode?
    /// What the server is asked for.
    private var asked: String { list.isEmpty ? FAMAPI.mostPlayed : list }
    private var isCategory: Bool { !list.isEmpty && list != FAMAPI.friendsList }
    private var busy: Bool { page != nil && pageNode != asked }
    @Environment(\.dynamicTypeSize) private var typeSize

    static let tones: [String: Color] = [
        "sports": Color(hex: 0x56402F), "money": Color(hex: 0x2F4A3E), "business": Color(hex: 0x4A4632),
        "tech": Color(hex: 0x3B3A66), "science": Color(hex: 0x2C4A55), "health": Color(hex: 0x3D4A30),
        "culture": Color(hex: 0x5A3A30), "world": Color(hex: 0x2C415A),
    ]

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            if let page {
                if isCategory { actions(page.all) }
                if page.episodes.isEmpty { none(page) }
                cards(page.episodes)
                if !page.more.isEmpty {
                    Text("More stories")
                        .font(FAMFont.heading(16, .semibold))
                        .foregroundStyle(FAMColor.text)
                        .padding(.horizontal, 2)
                        .padding(.top, 8)
                        .padding(.bottom, 10)
                        .accessibilityAddTraits(.isHeader)
                    cards(page.more)
                }
            } else if failed {
                note("Could not load this list right now.", button: "Try again") { Task { await load() } }
            } else if slow {
                waiting
            }
        }
        .padding(.horizontal, 18)
        // Play all, Follow and the cards do nothing while the next loads.
        .allowsHitTesting(!busy)
        // Asked again with every arrival on the tab (`exploreAsk`), so it
        // is never yesterday's.
        .task(id: asked + "|" + String(mixes.exploreAsk)) { await load() }
        // Back from "Find friends": somebody added there fills this list.
        .onReceive(model.social.$cover.dropFirst()) { cover in
            if cover == nil && list == FAMAPI.friendsList { Task { await load() } }
        }
        .famSheet(item: $adding) { e in
            AddToMixSheet(query: e.query, title: e.title.isEmpty ? e.query : e.title)
                .environmentObject(model)
                .environmentObject(model.mixes)
                .environmentObject(model.nowPlaying)
        }
    }

    private func cards(_ stories: [CategoryEpisode]) -> some View {
        ForEach(Array(stories.enumerated()), id: \.offset) { _, e in
            ExploreCard(episode: e, kicker: mixes.exploreKicker(e),
                        tone: Self.tones[mixes.facet(of: e.node ?? "")] ?? FAMColor.surface2,
                        // One card, one episode: nothing of the page is
                        // queued behind it, so it ends on What's next (11.25
                        // packet #1). Play all still queues the page.
                        play: { model.playExplore(e) },
                        add: { adding = e })
        }
    }

    private func load() async {
        failed = false
        let wanted = asked
        loading = wanted
        // Most Played as last answered (§740), on this frame and
        // live to the touch: asked at launch beside DailyFAM's feed, so the
        // first arrival is answered too. The answer below replaces it. A new
        // launch reads it off the device (§782).
        if list.isEmpty && pageNode != wanted { mixes.restoreMostPlayed() }
        if list.isEmpty && pageNode != wanted, let kept = mixes.keptMostPlayed {
            page = kept
            pageNode = wanted
        }
        // Back from Playlists to the list that was open: its cards as they
        // were, replaced by the answer (`loadCategoryEpisodes`, §1004).
        if page == nil, let held = mixes.heldExplore(wanted) {
            page = held
            pageNode = wanted
        }
        if pageNode != wanted {
            // The waiting cards only after 300 ms (`lateLoader`); until then
            // the last list stays, inert, and never longer than that under
            // another's name.
            slow = false
            Task { @MainActor in
                try? await Task.sleep(nanoseconds: 300_000_000)
                guard loading == wanted, pageNode != wanted, !failed else { return }
                page = nil
                pageNode = ""
                slow = true
                slowSince = Date()
            }
        }
        do {
            let asker = mixes.resets
            let account = mixes.shelfAccount
            // With nothing drawn a failed read asks again by itself
            // (§782, `FirstLoad`); over a drawn page it is asked once.
            let read = try await FirstLoad.read(retrying: pageNode != wanted) {
                try await model.api.exploreListKeeping(wanted)
            }
            if Task.isCancelled { return }
            // Asked for the listener before a sign-out: not this one's.
            if asker != mixes.resets { return }
            // "Try again" and the way back from Find friends are not
            // cancelled by a new pick: a list chosen since is the one on
            // show (`if(req !== catReq) return`, §1001).
            guard loading == wanted else { return }
            // Waiting cards that came up stay half a second, so they never
            // flash (`Motion.DUR.spinnerMin`).
            if slow && page == nil {
                let left = 0.5 - Date().timeIntervalSince(slowSince)
                if left > 0 { try? await Task.sleep(nanoseconds: UInt64(left * 1_000_000_000)) }
                if Task.isCancelled || asker != mixes.resets || loading != wanted { return }
            }
            let answer = read.0
            mixes.holdExplore(answer, as: wanted)
            page = answer
            pageNode = wanted
            // Most Played is kept, on the device too (§782).
            if wanted == FAMAPI.mostPlayed { mixes.keepMostPlayed(answer, bytes: read.1, asked: account) }
        } catch {
            // A load overtaken by the next node's says nothing.
            if Task.isCancelled || loading != wanted { return }
            // What is drawn is this list's own, as last answered: it
            // stays, and still plays (§740).
            if page != nil && pageNode == wanted { return }
            failed = true
            page = nil
            pageNode = ""
        }
    }

    /// Why nothing on this list is numbered (`exploreNoneHTML`).
    @ViewBuilder
    private func none(_ page: ExploreList) -> some View {
        if list == FAMAPI.friendsList && page.empty == "no_friends" {
            note("Add friends to see what they\u{2019}re listening to.",
                 button: "Find friends") { model.social.open(.friends) }
        } else if list == FAMAPI.friendsList {
            note("Your friends haven\u{2019}t listened to anything this week.")
        } else if isCategory {
            note("No top stories in \(page.label) this week.")
        } else {
            note("Nothing played yet this week. Check back soon.")
        }
    }

    /// `.xp-none`, and its copper button when there is something to do.
    private func note(_ text: String, button: String = "", action: @escaping () -> Void = {}) -> some View {
        VStack(spacing: 12) {
            Text(text)
                .font(FAMFont.body(13))
                .foregroundStyle(FAMColor.textMuted)
                .multilineTextAlignment(.center)
                .lineSpacing(4)
                .fixedSize(horizontal: false, vertical: true)
            if !button.isEmpty {
                Button(action: action) {
                    Text(button)
                        .font(FAMFont.body(13, .bold))
                        .foregroundStyle(FAMColor.ink)
                        .padding(.horizontal, 20)
                        .padding(.vertical, 8)
                        .frame(minHeight: 44)
                        .background(FAMColor.copper, in: Capsule())
                }
                .buttonStyle(.press)
            }
        }
        .frame(maxWidth: .infinity)
        .padding(18)
    }

    /// Three cards' room while the first answer is out (`.xp-wait`).
    private var waiting: some View {
        VStack(spacing: 12) {
            ForEach(0..<3, id: \.self) { _ in
                RoundedRectangle(cornerRadius: 18).fill(FAMColor.surface)
                    .overlay(RoundedRectangle(cornerRadius: 18).stroke(FAMColor.border))
                    .frame(height: 148)
            }
        }
        .opacity(0.6)
        .accessibilityElement()
        .accessibilityLabel("Loading stories")
    }

    private func actions(_ stories: [CategoryEpisode]) -> some View {
        let total = max(1, Int(stories.reduce(0) { $0 + ($1.minutes ?? FAMAPI.browseMinutes) }.rounded()))
        // Follow under Play all at the accessibility sizes (`large-text`).
        let layout = typeSize.isAccessibilitySize
            ? AnyLayout(VStackLayout(alignment: .leading, spacing: 8))
            : AnyLayout(HStackLayout(spacing: 8))
        return layout {
            if !stories.isEmpty {
                Button { model.playCategory(stories, from: 0) } label: {
                    HStack(spacing: 7) {
                        PlayTriangle().fill(FAMColor.ink).frame(width: 13, height: 13)
                        Text("Play all \(stories.count) · \(total) min")
                    }
                    .font(FAMFont.body(13, .bold))
                    .foregroundStyle(FAMColor.ink)
                    .frame(maxWidth: .infinity, minHeight: 44)
                    .background(FAMColor.copper, in: Capsule())
                }
                .buttonStyle(.press)
            }
            followButton
        }
        .padding(.top, 4)
        .padding(.bottom, 10)
    }

    private var followButton: some View {
        let on = mixes.follows(list)
        return Button {
            guard mixes.categories?.saved == true else { return }
            guard !following else { return }
            following = true
            // Following on the tap (§642); refused, it flips back.
            Task { _ = await mixes.toggleFollow(list); following = false }
        } label: {
            Text(on ? "Following" : "Follow")
                .font(FAMFont.body(12, .bold))
                .foregroundStyle(on ? FAMColor.ink : FAMColor.text)
                .padding(.horizontal, 14)
                .frame(minHeight: 44)
                .background(on ? FAMColor.paper : Color.clear, in: Capsule())
                .overlay(Capsule().stroke(on ? FAMColor.paper : FAMColor.borderStrong))
        }
        .buttonStyle(.press)
    }
}

/// The E before an explicit title - the same badge Search DailyFAM draws
/// (`CatalogView`).
struct ExplicitBadge: View {
    var body: some View {
        Text("E")
            .font(FAMFont.mono(8, bold: true))
            .foregroundStyle(FAMColor.ink)
            .padding(.horizontal, 3)
            // 14 x 14 at the default size, a floor as the E grows (`large-text`).
            .frame(minWidth: 14, minHeight: 14)
            .background(FAMColor.textMuted, in: RoundedRectangle(cornerRadius: 3))
            .accessibilityLabel("Explicit")
    }
}

// MARK: - Playlists | Explore (§550, §1000)

/// Two equal tabs under the wordmark, a copper rule under the one that is
/// on, as Groups | Messages (`.pf-tabs`, `showPlayfamTab`): **Playlists** -
/// scores, stocks and the listener's mixes - and **Explore**. Playlists is
/// the first page and the one an arrival opens on (§1000).
struct PlayfamTabs: View {
    let tab: PlayfamTab
    let pick: (PlayfamTab) -> Void

    var body: some View {
        HStack(spacing: 0) {
            button(.mixes, "Playlists")
            button(.categories, "Explore")
        }
        // The hairline under both; the copper rule of the one on is drawn
        // over it (`margin-bottom:-1px`) - one rule that slides between
        // them (round three, §642 `playfam-tabs` B: 240 ms on
        // `--ease-in-out`).
        .background(alignment: .bottom) {
            Rectangle().fill(FAMColor.border).frame(height: 1)
        }
        .overlay(alignment: .bottom) {
            SlidingRule(count: 2, index: tab == .mixes ? 0 : 1, height: 2.5, duration: 0.24)
        }
        .padding(.horizontal, 18)
        .padding(.bottom, 12)
        .accessibilityElement(children: .contain)
        .accessibilityLabel("myFAM")
    }

    private func button(_ which: PlayfamTab, _ label: String) -> some View {
        let on = tab == which
        return Button { pick(which) } label: {
            Text(label)
                .font(FAMFont.body(15, .semibold))
                .foregroundStyle(on ? FAMColor.text : FAMColor.textMuted)
                .animation(Motion.anim(.easeInOut(duration: 0.15)), value: on)
                .lineLimit(1)
                .padding(.top, 8)
                .padding(.bottom, 9 + 2.5)
                .frame(maxWidth: .infinity, minHeight: 44)
                .contentShape(Rectangle())
        }
        .buttonStyle(.press)
        .accessibilityAddTraits(on ? .isSelected : [])
        // `#pfTabCats` / `#pfTabMixes`: the tour's "Explore" and
        // "Your playlists".
        .tourTarget(which == .mixes ? .mixesTab : .categoriesTab)
    }
}

