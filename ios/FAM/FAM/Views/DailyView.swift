import SwiftUI

/// DailyFAM (`screen-myfam` in code, `names-swapped`), ported from the web's
/// screen top to bottom: the centred wordmark; the friends' stories row;
/// Pick up where you left off; then the five rails in the server's order,
/// each headed as the web heads it, its cards carrying the web's save
/// bookmark, ⋯ menu, ready badge, friends pill, live line and hook -
/// eight a rail, scrolled sideways, with nothing behind them (§803).
struct DailyView: View {
    @EnvironmentObject private var model: AppModel
    /// Bumped by every tap on the DailyFAM tab while it is showing.
    @Binding var scrollToTop: Int
    /// Whether the page is at its top: a tap there refetches, a tap
    /// further down only scrolls back up (`openMyFamTab`).
    @State private var atTop = true
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        NavigationStack(path: $model.dailyPath) {
            VStack(spacing: 0) {
                Wordmark(lead: "daily", size: 28)
                    .frame(maxWidth: .infinity, minHeight: 48)
                    // **Search friends**, top right (the owner, 11.24,
                    // §692; `#dailyFriendSearchBtn`): the app's ring and
                    // the magnifier, opening the Friends screen, whose
                    // first field searches by name or @handle. 38 pt from
                    // the edge, where the web's header keeps its circle.
                    .overlay(alignment: .trailing) {
                        Button { model.social.open(.friends) } label: {
                            WebIcon(path: Icons.search, size: 17, line: 2.2)
                                .foregroundStyle(FAMColor.text)
                                .frame(width: 34, height: 34)
                                .overlay(Circle().stroke(FAMColor.borderStrong))
                                .padding(5)
                                .contentShape(Rectangle())
                        }
                        .buttonStyle(.press)
                        .padding(.trailing, 33)
                        .accessibilityLabel("Search friends")
                    }
                    .padding(.top, 4)
                ScrollViewReader { proxy in
                    ScrollView {
                        VStack(spacing: 0) {
                            // Outside the lazy stack, so it is never unloaded
                            // and always says where the top is.
                            Color.clear
                                .frame(height: 0)
                                .id("top")
                                .background(GeometryReader { geo in
                                    Color.clear.preference(key: DailyTopKey.self,
                                                           value: geo.frame(in: .named("dailyScroll")).minY)
                                })
                            LazyVStack(alignment: .leading, spacing: 0) {
                                // No connection, first on the page
                                // (`#offlineBar`, §770): what still plays
                                // and a way back.
                                if model.isOffline { OfflineBar() }
                                if !model.isDemo { FreeMonthCard() }
                                // No "Follow this?" (§886, the owner:
                                // "I no longer want 'Follow ____?' popups
                                // to be anywhere in the app").
                                // Friends' stories need the connection
                                // the page does not have (`.is-offline
                                // .myfam-circle`).
                                FacesRow()
                                    .opacity(model.isOffline ? 0.45 : 1)
                                PickUpBlock()
                                feed
                            }
                            // `#myfamFeed` for the tour: the rails stay lazy,
                            // each reports its bounds, and their union is
                            // the hole's target.
                            .overlayPreferenceValue(TourFeedParts.self) { parts in
                                TourUnionReader(target: .feed, parts: parts)
                            }
                            .padding(.horizontal, 18)
                            .padding(.bottom, 24)
                        }
                    }
                    .coordinateSpace(name: "dailyScroll")
                    .onPreferenceChange(DailyTopKey.self) { y in
                        let top = y >= -2
                        if top != atTop { atTop = top }
                    }
                    .refreshable { await model.loadRails() }
                    .onChange(of: scrollToTop) { _, _ in
                        tabTapped(proxy)
                    }
                    // The tour's friends' step (`scrollIntoView`): back to
                    // the top, where the faces row is; nothing reloads.
                    .onReceive(model.tour.scrolls) { _ in
                        guard !atTop else { return }
                        if reduceMotion {
                            proxy.scrollTo("top", anchor: .top)
                        } else {
                            withAnimation { proxy.scrollTo("top", anchor: .top) }
                        }
                    }
                }
            }
            .background(FAMColor.background)
            .toolbar(.hidden, for: .navigationBar)
            // iOS's own swipe back, with the bar hidden (§682).
            .background(EdgeSwipeBack().frame(width: 0, height: 0))
            .navigationDestination(for: String.self) { key in
                SectionView(key: key)
            }
        }
        // The launch's first feed, asked once who-you-are has answered
        // (this tab is built only then), never a second time.
        .task { await model.firstFeed() }
    }

    /// The rails, or why there are none. A feed that fails to load says so
    /// in place of the rails, even ones already drawn (`loadMyFamFeed`).
    @ViewBuilder private var feed: some View {
        if !model.railsProblem.isEmpty {
            EmptyNote(text: model.railsProblem).padding(.top, 20)
                .tourFeedPart()
        } else if model.rails.isEmpty {
            Skeleton(top: tight ? 0 : 18)
                .tourFeedPart()
        } else {
            // The followed teams' games, above the rails (§696,
            // `teamStripHTML() + html`); nothing when none is held.
            TeamStrip()
            // A followed topic's row with nothing left in it is not a row (§716).
            ForEach(Array(model.rails.filter { !($0.isShelf && $0.topics.isEmpty) }.enumerated()),
                    id: \.element.id) { n, rail in
                RailRow(rail: rail, order: n, tight: n == 0 && tight)
                    .tourFeedPart()
            }
        }
    }

    /// The first rail sits close under the faces when nothing (Pick up)
    /// is between them (CSS `.myfam-circle:not([hidden]) + #goDeeperBlock:empty`).
    private var tight: Bool {
        guard let circle = model.circle, !(circle.circle.isEmpty && circle.me == nil) else { return false }
        guard let page = model.pickUp else { return true }
        return page.resume.isEmpty && page.threads.isEmpty
    }

    /// The DailyFAM tab tapped while showing: from View more back to the
    /// rails, reloaded; scrolled down, back to the top and nothing else; at
    /// the top, the page asked for afresh (`openMyFamTab`).
    private func tabTapped(_ proxy: ScrollViewProxy) {
        if !model.dailyPath.isEmpty {
            model.dailyPath = []
            Task { await model.loadRails() }
            return
        }
        if !atTop {
            withAnimation { proxy.scrollTo("top", anchor: .top) }
            return
        }
        Task { await model.loadRails() }
    }
}

/// Where the top of DailyFAM's page is, in its scroll view.
private struct DailyTopKey: PreferenceKey {
    static let defaultValue: CGFloat = 0
    static func reduce(value: inout CGFloat, nextValue: () -> CGFloat) {
        value = nextValue()
    }
}

/// The loading skeleton (first load only): "Loading" and three blocks.
private struct Skeleton: View {
    /// `.feed-section`'s 18, or none right under the faces.
    var top: CGFloat = 18

    var body: some View {
        VStack(alignment: .leading, spacing: 9) {
            Text("Loading").monoLabel(9.5).padding(.top, top)
            HStack(spacing: 11) {
                ForEach(0..<3, id: \.self) { _ in
                    RoundedRectangle(cornerRadius: 13)
                        .fill(FAMColor.surface)
                        .overlay(RoundedRectangle(cornerRadius: 13).stroke(FAMColor.border))
                        .frame(width: 150, height: 118)
                        .opacity(0.55)
                }
            }
        }
    }
}

/// The free month somebody let off the waitlist may claim (§593, the web's
/// `#freeMonthCard`): the first thing on DailyFAM until it is claimed, its
/// button claiming in place; then what it is and when it runs, with an X
/// that closes it on this phone. The month starts the day the full app is
/// published, never in the beta - the web's words.
struct FreeMonthCard: View {
    @EnvironmentObject private var model: AppModel
    @State private var working = false

    var body: some View {
        if let fm = model.listener?.freeMonth, !(fm.claimed && model.freeMonthClosed) {
            card(fm)
        }
    }

    private func card(_ fm: FreeMonthOffer) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .top) {
                Text(fm.claimed ? "FREE MONTH CLAIMED" : "YOU\u{2019}RE OFF THE WAITLIST")
                    .monoLabel(9.5, color: FAMColor.copper, bold: true, tracking: 1.1)
                Spacer(minLength: 8)
                if fm.claimed {
                    Button { model.freeMonthClosed = true } label: {
                        Image(systemName: "xmark")
                            .font(.system(size: 13, weight: .semibold))
                            .foregroundStyle(FAMColor.textMuted)
                            .frame(width: 30, height: 30)
                    }
                    .buttonStyle(.press)
                    .accessibilityLabel("Close")
                }
            }
            Text(fm.claimed ? "A month of FAM Plus is yours" : "Claim your free month of FAM Plus")
                .font(FAMFont.heading(19, .medium))
                .foregroundStyle(FAMColor.text)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 6)
            Text(Self.when(fm) + " Nothing to pay, and nothing is billed after.")
                .font(FAMFont.body(12.5))
                .foregroundStyle(FAMColor.textMuted)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 6)
            if !fm.claimed {
                Button {
                    Task {
                        working = true
                        await model.claimFreeMonth()
                        working = false
                    }
                } label: {
                    Text(working ? "Claiming\u{2026}" : "Claim free month")
                }
                .buttonStyle(EntryButtonStyle(primary: true))
                .disabled(working)
                .padding(.top, 12)
            }
        }
        .padding(.horizontal, 15)
        .padding(.vertical, 14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(FAMColor.surface, in: RoundedRectangle(cornerRadius: 14))
        .overlay(RoundedRectangle(cornerRadius: 14).stroke(FAMColor.copper))
        .padding(.bottom, 14)
    }

    /// `freeMonthWhen`: the launch month, or that it waits for launch.
    static func when(_ fm: FreeMonthOffer) -> String {
        guard let starts = fm.starts, let ends = fm.ends else {
            return "It starts the day the full FAM app is published."
        }
        let f = DateFormatter()
        f.setLocalizedDateFormatFromTemplate("MMMMd")
        return "It runs \(f.string(from: Date(timeIntervalSince1970: starts))) to "
            + "\(f.string(from: Date(timeIntervalSince1970: ends)))."
    }
}

/// `.offline-bar` (§770, option 2 of five): a card at the top of the page
/// with a way back. **Try again** asks FAM itself; **On this device** lists
/// what still plays, and is not drawn when nothing is kept (a dead control
/// is worse than none). Heights are floors (`large-text`).
struct OfflineBar: View {
    @EnvironmentObject private var model: AppModel
    @State private var checking = false
    @State private var listOpen = false

    var body: some View {
        let kept = !model.keptKeys.isEmpty
        VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .top, spacing: 12) {
                Image(systemName: model.pathDown ? "wifi.slash" : "exclamationmark.icloud")
                    .font(.system(size: 18, weight: .medium))
                    .foregroundStyle(FAMColor.copper)
                    .padding(.top, 2)
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 3) {
                    Text(model.pathDown ? "No internet connection" : "FAM isn\u{2019}t answering right now")
                        .font(FAMFont.heading(18, .semibold))
                        .foregroundStyle(FAMColor.text)
                        .fixedSize(horizontal: false, vertical: true)
                    Text(kept
                         ? "Episodes you\u{2019}ve finished on this device still play."
                         : "Nothing is on this device yet. Episodes you finish are kept here to play offline.")
                        .font(FAMFont.body(13))
                        .foregroundStyle(FAMColor.textMuted)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            HStack(spacing: 10) {
                Button {
                    guard !checking else { return }
                    checking = true
                    Task {
                        await model.retryOnline()
                        checking = false
                    }
                } label: {
                    Text("Try again")
                        .font(FAMFont.body(14, .semibold))
                        .foregroundStyle(FAMColor.ink)
                        .padding(.horizontal, 18)
                        .frame(minHeight: 44)
                        .background(FAMColor.copper, in: Capsule())
                }
                .buttonStyle(.press)
                .opacity(checking ? 0.6 : 1)
                .disabled(checking)
                if kept {
                    Button { listOpen = true } label: {
                        Text("On this device")
                            .font(FAMFont.body(14, .semibold))
                            .foregroundStyle(FAMColor.text)
                            .padding(.horizontal, 18)
                            .frame(minHeight: 44)
                            .overlay(Capsule().stroke(FAMColor.borderStrong))
                            .contentShape(Capsule())
                    }
                    .buttonStyle(.press)
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.top, 14)
        .padding(.horizontal, 15)
        .padding(.bottom, 15)
        .background(FAMColor.surface, in: RoundedRectangle(cornerRadius: 14))
        .overlay(RoundedRectangle(cornerRadius: 14).stroke(FAMColor.copper))
        .padding(.horizontal, 16)
        .padding(.top, 2)
        .padding(.bottom, 14)
        .famSheet(isPresented: $listOpen) {
            OnDeviceSheet().environmentObject(model).famThemed()
        }
    }
}

/// **On this device**: every episode kept on this phone, last played first,
/// each a tap away (`openOnDevice`).
struct OnDeviceSheet: View {
    @EnvironmentObject private var model: AppModel
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text("On this device")
                .font(FAMFont.heading(19, .semibold))
                .foregroundStyle(FAMColor.text)
                .accessibilityAddTraits(.isHeader)
                .padding(.horizontal, 22)
                .padding(.top, 16)
                .padding(.bottom, 4)
            ScrollView {
                VStack(spacing: 0) {
                    ForEach(model.keptEpisodes, id: \.key) { row in
                        Button {
                            dismiss()
                            model.playKept(row)
                        } label: {
                            // The queue sheet's row (`queuePic("", "▶")`).
                            HStack(spacing: 12) {
                                Text("\u{25B6}")
                                    .font(FAMFont.mono(11, bold: true))
                                    .foregroundStyle(FAMColor.textMuted)
                                    .frame(width: 42, height: 42)
                                    .background(FAMColor.surface2, in: RoundedRectangle(cornerRadius: 8))
                                    .accessibilityHidden(true)
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(row.title)
                                        .font(FAMFont.body(14, .semibold))
                                        .foregroundStyle(FAMColor.text)
                                        .lineLimit(2)
                                        .multilineTextAlignment(.leading)
                                    Text(FAMAPI.minutes(row.minutes) + " min")
                                        .font(FAMFont.body(11.5))
                                        .foregroundStyle(FAMColor.textMuted)
                                }
                                .frame(maxWidth: .infinity, alignment: .leading)
                            }
                            .frame(maxWidth: .infinity, minHeight: 56, alignment: .leading)
                            .padding(.horizontal, 22)
                            .contentShape(Rectangle())
                        }
                        .buttonStyle(.press)
                    }
                }
            }
            Button { dismiss() } label: {
                Text("Close")
                    .font(FAMFont.body(13, .bold))
                    .foregroundStyle(FAMColor.textMuted)
                    .frame(maxWidth: .infinity)
                    .padding(12)
                    .background(FAMColor.background, in: RoundedRectangle(cornerRadius: 14))
            }
            .buttonStyle(.press)
            .padding(.horizontal, 16)
            .padding(.top, 8)
        }
        .padding(.bottom, 12)
    }
}

// MARK: - A rail

struct RailRow: View {
    @EnvironmentObject private var model: AppModel
    let rail: Rail
    /// Which rail down the page this is, for the arrival's reading order.
    var order = 0
    /// The first rail right under the faces row: its heading 8 on top, not 26.
    var tight = false
    /// `.feed-head .feed-title{ flex:1 1 12em }`: the heading keeps at
    /// least 12 em of its row - em of its own 20, so larger text needs more.
    @ScaledMetric(relativeTo: .title) private var em: CGFloat = 20

    /// A rail with no episodes says why instead, and has no Play all.
    private var empty: Bool {
        rail.topics.isEmpty && !model.emptiedRails.contains(rail.key)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            head
            if empty {
                // The friends rail with nobody followed says nothing, and
                // nothing is said that the server did not send: never an
                // empty dashed box.
                let reason = rail.emptyReason ?? ""
                if !(rail.key == "followers" && rail.hasCircle == false) && !reason.isEmpty {
                    EmptyNote(text: reason)
                }
            } else {
                // A rail emptied by "Not interested" keeps its heading (the
                // web removes only the cards).
                ScrollView(.horizontal, showsIndicators: false) {
                    railCards
                }
                // `scroll-snap-type: x proximity`: a flick settles on a
                // card's leading edge, and may travel past several.
                .scrollTargetBehavior(.viewAligned(limitBehavior: .never))
                .padding(.trailing, -18)
            }
            // The friends rail always ends in the way to find some (10.1 #2):
            // the Friends screen.
            if rail.key == "followers" {
                Button { model.social.open(.friends) } label: {
                    HStack(spacing: 5) {
                        WebIcon(path: Icons.plus, size: 12)
                        Text("Find new friends").font(FAMFont.body(12, .bold))
                    }
                    .foregroundStyle(FAMColor.ink)
                    .padding(.leading, 10)
                    .padding(.trailing, 13)
                    .frame(minHeight: 30)
                    .background(FAMColor.copper, in: Capsule())
                }
                .buttonStyle(.press)
                .padding(.top, 10)
                .accessibilityHint("Opens Friends")
            }
        }
    }

    private var title: some View {
        Text(model.heading(for: rail))
            .font(FAMFont.heading(20))
            .foregroundStyle(FAMColor.text)
            .lineSpacing(5)
            .fixedSize(horizontal: false, vertical: true)
            .padding(.top, tight ? 8 : 26)
            .padding(.bottom, 12)
            .accessibilityAddTraits(.isHeader)
            // Headings arrive only on the page's first draw (`arriveRails`).
            .arriving("heading:" + rail.key, index: -1, rail: order, book: model.arrivals)
    }

    /// The heading and, on a rail with episodes, its Play all (§543,
    /// `.feed-head`): beside the heading while the heading keeps 12 em,
    /// under it when larger text needs the row (§499) - never squeezing it.
    @ViewBuilder private var head: some View {
        if empty {
            title
        } else {
            RailHeadLayout(minHeading: em * 12) {
                title
                RailPlayAll(label: playAllLabel) {
                    model.playRailAll(rail.key)
                }
                .padding(.bottom, 14)
            }
        }
    }

    /// `aria-label="Play all of {title}"`, the heading on one line.
    private var playAllLabel: String {
        let heading = model.heading(for: rail)
        return "Play all of " + heading.replacingOccurrences(of: "\n", with: " ")
    }

    /// The cards, then the end (`.feed-rail`): each a snap target.
    private var railCards: some View {
        HStack(alignment: .top, spacing: 11) {
            // New tiles arrive one after another (§292); tiles
            // already drawn on this phone do not arrive again.
            ForEach(Array(rail.topics.enumerated()), id: \.element.id) { i, tile in
                // 176 wide (§831, the owner 12.9: "they can be a little
                // wider so the thumbnail looks bigger"); each card as tall as
                // its own words, never stretched to its tallest neighbour.
                TileCard(tile: tile, railKey: rail.key, faces: model.friendFaces, width: 176)
                    // Not interested folds it away (round three); a played
                    // tile recedes as its picture flies to yourFAM (§835).
                    .transition(model.leavingHeard.contains(tile.id) ? .heardAway : .foldAway)
                    .arriving(tile.id, index: i, rail: order, book: model.arrivals)
            }
            // No View more at the end (§803, the owner 12.7: "Take away
            // the see more entirely. It should show all 8 episodes for each
            // rail that they can scroll through").
        }
        .scrollTargetLayout()
        .fixedSize(horizontal: false, vertical: true)
        .padding(.trailing, 14)
        .padding(.vertical, 2)
    }

}

/// `.feed-playall` (§543): a copper pill, the catalogue row's filled play
/// at 11 and PLAY ALL in Geist Mono 10 bold, 0.1 em apart, in ink; padding
/// 6 by 11; on one line always (`white-space:nowrap`).
struct RailPlayAll: View {
    let label: String
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: 6) {
                WebFill(path: Icons.rowPlay, size: 11)
                Text("Play all")
                    .monoLabel(10, color: FAMColor.ink, bold: true, tracking: 1.0)
                    .lineLimit(1)
            }
            .foregroundStyle(FAMColor.ink)
            .padding(.vertical, 6)
            .padding(.horizontal, 11)
            .background(FAMColor.copper, in: Capsule())
            .fixedSize()
        }
        .buttonStyle(.press)
        .accessibilityLabel(label)
    }
}

/// `.feed-head` (§543): `flex-wrap:wrap; align-items:flex-end;
/// justify-content:space-between; column-gap:12px`. Two children, the
/// heading then Play all: side by side, bottoms level, while the heading
/// keeps `minHeading` of the row; otherwise Play all wraps under the
/// heading, at its left.
struct RailHeadLayout: Layout {
    var minHeading: CGFloat
    var gap: CGFloat = 12

    private func sideBySide(_ width: CGFloat, _ pill: CGSize) -> Bool {
        width - pill.width - gap >= minHeading
    }

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        guard subviews.count == 2 else {
            return subviews.first?.sizeThatFits(proposal) ?? .zero
        }
        let pill = subviews[1].sizeThatFits(.unspecified)
        let width: CGFloat
        if let given = proposal.width {
            width = given
        } else {
            let ideal = subviews[0].sizeThatFits(.unspecified)
            width = ideal.width + gap + pill.width
        }
        if sideBySide(width, pill) {
            let headWidth = width - pill.width - gap
            let head = subviews[0].sizeThatFits(ProposedViewSize(width: headWidth, height: nil))
            return CGSize(width: width, height: max(head.height, pill.height))
        }
        let head = subviews[0].sizeThatFits(ProposedViewSize(width: width, height: nil))
        return CGSize(width: width, height: head.height + pill.height)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        guard subviews.count == 2 else {
            subviews.first?.place(at: bounds.origin, proposal: ProposedViewSize(width: bounds.width, height: nil))
            return
        }
        let pill = subviews[1].sizeThatFits(.unspecified)
        if sideBySide(bounds.width, pill) {
            let headWidth = bounds.width - pill.width - gap
            let headProposal = ProposedViewSize(width: headWidth, height: nil)
            let head = subviews[0].sizeThatFits(headProposal)
            subviews[0].place(at: CGPoint(x: bounds.minX, y: bounds.maxY - head.height),
                              proposal: headProposal)
            subviews[1].place(at: CGPoint(x: bounds.maxX - pill.width, y: bounds.maxY - pill.height),
                              proposal: ProposedViewSize(pill))
        } else {
            let headProposal = ProposedViewSize(width: bounds.width, height: nil)
            let head = subviews[0].sizeThatFits(headProposal)
            subviews[0].place(at: CGPoint(x: bounds.minX, y: bounds.minY), proposal: headProposal)
            subviews[1].place(at: CGPoint(x: bounds.minX, y: bounds.minY + head.height),
                              proposal: ProposedViewSize(pill))
        }
    }
}

// MARK: - A card

/// `.seed-card` on DailyFAM (§831): a dark card; the picture (or, with
/// none, the web's drawing) at its own 4:3, fading lightly into the card,
/// with the save bookmark and ⋯ top right, team logos bottom left and the
/// friends pill bottom right; then the subject as a gold mono line, the
/// whole title (stepped down when long), the live line and the whole hook. `faces` is the face book of the page
/// the card came from - the rails' or this View more's (`friend_faces`).
struct TileCard: View {
    @EnvironmentObject private var model: AppModel
    let tile: Tile
    let railKey: String
    var faces: [FriendFace] = []
    var width: CGFloat? = 176

    @State private var menu = false
    @State private var menuShare: ShareSubject?
    @State private var menuAddToMix = false
    @State private var friends = false
    /// Held down: the card squeezes like every button (`Motion`'s
    /// `.seed-card`), springing back on release; it plays on the tap as before.
    @State private var pressed = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private static let pillInk = Color(red: 42 / 255, green: 37 / 255, blue: 48 / 255)
    /// The card's own colour and its words', the same in both themes
    /// (`.feed-rail .seed-card`, §831).
    private static let cardInk = Color(hex: 0x1E1A24)
    private static let cardText = Color(hex: 0xF6F1E7)
    private static let cardGold = Color(hex: 0xE0B563)

    var body: some View {
        // The card is one Button (the press squeeze is `CardPress`); the
        // save, the ⋯ and the friends pill sit over its picture as an
        // overlay of their own, so each gets its own tap and no Button is
        // ever inside another. A press that turns into a scroll lets go at
        // once, as every Button in a ScrollView does.
        // Offline, a card whose episode is not on this phone is faded
        // (`not-offline`): the picture to .35 and greyed, the words to .5.
        let faded = model.isOffline && !model.isKept(tile)
        Button {
            model.play(tile, railKey: railKey, faces: faces)
        } label: {
            card(faded: faded)
        }
        .buttonStyle(CardPress(pressed: $pressed))
        .background(GeometryReader { geo in
            // Where a queued tile flies from (`Motion.toQueue`'s `from`).
            let frame = geo.frame(in: .global)
            Color.clear
                .onAppear { PlayerMotion.shared.tiles[tile.id] = frame }
                .onChange(of: frame) { _, now in PlayerMotion.shared.tiles[tile.id] = now }
                .onDisappear { PlayerMotion.shared.tiles[tile.id] = nil }
        })
        .accessibilityHint("Plays the episode")
        .overlay(alignment: .top) {
            thumbControls
                .opacity(faded ? 0.35 : 1)
                .grayscale(faded ? 0.7 : 0)
        }
        .animation(pressed ? .easeOut(duration: 0.09) : .spring(response: 0.22, dampingFraction: 0.55)) { content in
            content.scaleEffect(pressed && !reduceMotion ? 0.97 : 1)
        }
        .accessibilityElement(children: .contain)
        .famSheet(isPresented: $menu) { TileMenu(tile: tile, then: { next in menuThen(next) }) }
        // What a menu row opens, once the menu has gone (`showActionSheet`:
        // every row closes the sheet, then acts).
        .famSheet(item: $menuShare) { subject in
            ShareSheet(subject: subject)
                .environmentObject(model)
                .environmentObject(model.nowPlaying)
        }
        .famSheet(isPresented: $menuAddToMix) {
            AddToMixSheet(query: tile.query, title: tile.title)
                .environmentObject(model)
                .environmentObject(model.mixes)
                .environmentObject(model.nowPlaying)
        }
        .famSheet(isPresented: $friends) {
            FriendsListened(count: tile.friendsListened, faces: shownFaces(limit: nil))
        }
    }

    /// A menu row's next screen, 0.35 s after the menu has closed (one
    /// presentation at a time). Go to Queue opens the app's own Queue.
    private func menuThen(_ next: TileMenu.Next) {
        let subject = ShareSubject(key: model.episode(for: tile).key, title: tile.title)
        Task { @MainActor in
            try? await Task.sleep(nanoseconds: 350_000_000)
            switch next {
            case .share: menuShare = subject
            case .addToMix: menuAddToMix = true
            case .queue: model.nowPlaying.showQueue = true
            }
        }
    }

    /// The card as drawn: the picture, the title, the line, the hook.
    private func card(faded: Bool) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            thumb
                .opacity(faded ? 0.35 : 1)
                .grayscale(faded ? 0.7 : 0)
            VStack(alignment: .leading, spacing: 0) {
                // The subject, under the picture and never on it (§831, the
                // owner: "the topic should be in the format of the
                // screenshot, not in the top left or covering the thumbnail
                // at all"): `.seed-topic`, Geist Mono 8.5, gold, upper case.
                if !tile.tagText.isEmpty {
                    Text(tile.tagText)
                        .monoLabel(8.5, color: Self.cardGold, tracking: 0.85)
                        .fixedSize(horizontal: false, vertical: true)
                        .padding(.bottom, 3)
                }
                // Four lines of words, shared (§895, `fitSeedWords`): a
                // hidden two lines of title and two of line set the height
                // at any text size, and the words lie over it, so every
                // tile on a rail is one height.
                wordsFrame
                    .hidden()
                    .overlay(alignment: .topLeading) { words }
                    .clipped()
            }
            .padding(.horizontal, 10)
            .padding(.top, 7)
            .padding(.bottom, 10)
            .opacity(faded ? 0.5 : 1)
        }
        .frame(width: width, alignment: .leading)
        .frame(maxWidth: width == nil ? .infinity : nil, alignment: .leading)
        .background(Self.cardInk)
        .clipShape(RoundedRectangle(cornerRadius: 13))
        .contentShape(Rectangle())
    }

    /// The picture's own controls, laid exactly over it (4:3 at the card's
    /// width, from the top): save and ⋯ top right, the friends pill bottom
    /// right. Everything else here is clear and lets the tap through.
    private var thumbControls: some View {
        let onPicture = !tile.thumb.isEmpty && model.api.picture(tile.thumb) != nil
        return Color.clear
            .aspectRatio(4 / 3, contentMode: .fit)
            .overlay { bottomRow(onPicture: onPicture, controls: true) }
            .overlay(alignment: .topTrailing) {
                // Save and ⋯, top right: the web's 13 pt outline bookmark (an
                // outline on sage once saved) and its filled dots. Not drawn
                // offline (`.is-offline .seed-acts`): neither can reach FAM.
                if !model.isOffline {
                    acts.padding(6)
                }
            }
    }

    private var acts: some View {
        let saved = model.isSaved(tile)
        return HStack(spacing: 5) {
            // The web's words, with the toggle's state as a trait
            // (`aria-label` "Save {title} for later", `aria-pressed`).
            actButton(on: saved, label: "Save \(tile.title) for later") {
                // Lit on the tap, crossing on the icon spring (§641).
                IconSwap(key: saved) {
                    WebIcon(path: Icons.bookmark, size: 13, line: 2.2)
                }
            } action: {
                model.toggleSave(tile)
            }
            .accessibilityAddTraits(saved ? .isSelected : [])
            actButton(on: false, label: "More options for \(tile.title)") {
                WebFill(path: Icons.dots(2.2), size: 13)
            } action: {
                menu = true
            }
        }
    }

    private var words: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text(tile.cardHeading)
                .font(FAMFont.heading(titleSize, .semibold))
                .foregroundStyle(Self.cardText)
                .lineSpacing(titleSpacing)
                .lineLimit(2)
                .fixedSize(horizontal: false, vertical: true)
                .multilineTextAlignment(.leading)
            if !tile.liveLine.isEmpty { liveLine.padding(.top, 5) }
            // Why it is here, when the answer is "you follow it" (§696,
            // `seedBecauseHTML`): a line of its own; the hook stays the
            // episode's.
            // Else what it sits next to, else the filler's honest
            // words (§713).
            if !becauseText.isEmpty { because.padding(.top, 5) }
            // Right under the title (the owner: "and right under the title").
            hook.lineLimit(hookLines).padding(.top, 2)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    /// Two lines of title and two of line, never drawn: the words' height.
    private var wordsFrame: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text("A\nA").font(FAMFont.heading(12, .semibold)).lineSpacing(12 * 0.08)
            Text("A\nA").font(FAMFont.body(10)).lineSpacing(2).padding(.top, 2)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    /// The line's share of the four (§895): three under a title short enough
    /// to be one line whatever its letters (`startup.TITLE_ONE_LINE_CHARS`),
    /// two under a longer one, one fewer for a score or a filler line. The
    /// web measures the title as drawn; here the server's count decides.
    private var hookLines: Int {
        var lines = tile.cardHeading.count <= 18 ? 3 : 2
        if !tile.liveLine.isEmpty { lines -= 1 }
        if !becauseText.isEmpty { lines -= 1 }
        return max(1, lines)
    }

    private var titleSize: CGFloat {
        // A little smaller than before (§831, the owner: "Text is too big").
        tile.cardHeading.count > 72 ? 10.5 : tile.cardHeading.count > 48 ? 11 : 12
    }

    /// Line heights 1.28, 1.25, 1.24 over the face's own (about 1.2).
    private var titleSpacing: CGFloat {
        tile.cardHeading.count > 72 ? titleSize * 0.04 : tile.cardHeading.count > 48 ? titleSize * 0.05 : titleSize * 0.08
    }

    /// The tile's friends, resolved against this page's face book.
    private func shownFaces(limit: Int?) -> [FriendFace] {
        var out: [FriendFace] = []
        for i in tile.friendsFaces where faces.indices.contains(i) {
            out.append(faces[i])
            if let limit, out.count >= limit { break }
        }
        return out
    }

    private var thumb: some View {
        let url = tile.thumb.isEmpty ? nil : model.api.picture(tile.thumb)
        return ZStack {
            // The drawing always, the picture over it: one that fails, or
            // has not landed, leaves the subject's drawing (`seedThumbOpen`).
            SeedThumb(icon: tile.icon)
            if let url {
                Picture(url: url, clearGround: true, blurUp: true)
            }
            // A light fade into the card (§831, the owner: "fade out a
            // little less"): the picture's lowest 38%, never to solid.
            GeometryReader { g in
                LinearGradient(colors: [Self.cardInk.opacity(0), Self.cardInk.opacity(0.7)],
                               startPoint: .top, endPoint: .bottom)
                    .frame(height: g.size.height * 0.38)
                    .frame(maxHeight: .infinity, alignment: .bottom)
            }
            .allowsHitTesting(false)
            .accessibilityHidden(true)
            // The team logos bottom left and the friends who listened
            // bottom right, on one line. A tappable pill is drawn by
            // `thumbControls` over this one.
            bottomRow(onPicture: url != nil, controls: false)
            // No "ready" marker (§731, the 12.01 packet: "Remove 'ready'
            // from tiles" - a listener found one that still made them wait).
        }
        // The whole picture, at its own 4:3 - never the web's 96 pt strip,
        // which cropped the top and bottom off every one (the owner, on iOS).
        .aspectRatio(4 / 3, contentMode: .fit)
        .clipped()
    }

    private func actButton<Icon: View>(on: Bool, label: String, @ViewBuilder icon: () -> Icon,
                                       action: @escaping () -> Void) -> some View {
        Button(action: action) {
            icon()
                .foregroundStyle(on ? FAMColor.ink : Color(hex: 0xF4EFE4))
                .frame(width: 24, height: 24)
                .background(on ? FAMColor.sage : Color(red: 26 / 255, green: 22 / 255, blue: 34 / 255).opacity(0.62),
                            in: Circle())
        }
        .buttonStyle(.press)
        .accessibilityLabel(label)
    }

    /// The team logos bottom left and the friends who listened bottom right
    /// (`seedCornerHTML(t, "")`, `seedFriendsHtml`), drawn twice in one
    /// layout: in the picture (`controls: false`) everything that is not a
    /// button, and over it (`controls: true`) only the tappable pill - each
    /// place keeps the other's room with a hidden copy, so both rows line up
    /// exactly. The subject is no longer here: it is a line under the
    /// picture (§831).
    @ViewBuilder private func bottomRow(onPicture: Bool, controls: Bool) -> some View {
        if tile.friendsListened > 0 || !tile.logos.isEmpty {
            let shown = shownFaces(limit: 3)
            let tappable = !shown.isEmpty
            HStack(alignment: .center, spacing: 6) {
                // The episode's team logos (§823): a badge on the picture
                // only, so the controls' pass draws none.
                if !controls && !tile.logos.isEmpty {
                    TeamLogoRow(logos: tile.logos, side: 28)
                }
                Spacer(minLength: 0)
                if tile.friendsListened > 0 {
                    if controls && tappable {
                        friendsButton(shown)
                    } else if !controls && !tappable {
                        friendsLook(shown).fixedSize()
                    } else {
                        friendsLook(shown).fixedSize().hidden()
                    }
                }
            }
            // Logos at left 9 / bottom 8 on a picture, 12 / 9 on the
            // drawing; the friends pill at right 8 (`.seed-friends`).
            .padding(.leading, onPicture ? 9 : 12)
            .padding(.trailing, 8)
            .padding(.bottom, onPicture ? 8 : 9)
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .bottom)
        }
    }

    /// Up to three overlapped faces and a copper "+N" (the rest); a tap
    /// lists who listened and never plays the card. With no faces in the
    /// answer, the words alone, which do nothing (`seedFriendsHtml`).
    private func friendsButton(_ shown: [FriendFace]) -> some View {
        let n = tile.friendsListened
        let label = n == 1 && !shown.isEmpty ? "\(shown[0].name) listened" : "\(n) friends listened"
        return Button { friends = true } label: { friendsLook(shown) }
            .buttonStyle(.press)
            .fixedSize()
            .accessibilityLabel(label)
    }

    @ViewBuilder private func friendsLook(_ shown: [FriendFace]) -> some View {
        let n = tile.friendsListened
        if shown.isEmpty {
            Text("\(n) friend\(n == 1 ? "" : "s") listened")
                .font(FAMFont.body(9, .semibold))
                .foregroundStyle(FAMColor.ink)
                .padding(.horizontal, 6)
                .padding(.vertical, 2)
                .background(FAMColor.copper, in: RoundedRectangle(cornerRadius: 4))
        } else {
            let more = n - shown.count
            HStack(spacing: 5) {
                HStack(spacing: -6) {
                    ForEach(Array(shown.enumerated()), id: \.offset) { i, face in
                        Face(name: face.name, handle: face.handle ?? "", avatar: face.avatar ?? "",
                             size: 22, initialsSize: 9)
                            // A ring in the pill's own colour, so each overlapped face reads whole.
                            .overlay(Circle().stroke(Self.pillInk.opacity(0.88), lineWidth: 1.5))
                            .zIndex(Double(3 - i))
                    }
                }
                if more > 0 {
                    Text("+\(more)")
                        .font(FAMFont.mono(10, bold: true))
                        .foregroundStyle(FAMColor.copper)
                }
            }
            .padding(.leading, 3)
            .padding(.trailing, more > 0 ? 7 : 3)
            .padding(.vertical, 3)
            .frame(minHeight: 30)
            .background(Self.pillInk.opacity(0.88), in: Capsule())
            .overlay(Capsule().stroke(Color(red: 237 / 255, green: 230 / 255, blue: 214 / 255).opacity(0.18)))
        }
    }

    /// A game's line, with how old it is; copper and dotted only while live
    /// and fresh (`seedLiveHtml`: in progress, and no time or under 20 min).
    private var liveLine: some View {
        let age = Date().timeIntervalSince1970 - tile.liveAsOf
        let fresh = tile.liveAsOf == 0 || age < 20 * 60
        let live = tile.liveStatus == "in_progress" && fresh
        var text = tile.liveLine
        if tile.liveAsOf > 0 {
            let mins = Int((age / 60).rounded())
            if mins >= 20 {
                text += mins < 90 ? " \u{00B7} \(mins) min ago"
                                  : " \u{00B7} \(Int((Double(mins) / 60).rounded())) h ago"
            }
        }
        return HStack(spacing: 5) {
            if live { Circle().fill(Self.cardGold).frame(width: 6, height: 6) }
            // A score or clock that moved rolls and warms (round three).
            RollingText(text: text, font: FAMFont.mono(8.5, bold: live),
                        color: live ? Self.cardGold : Self.cardText.opacity(0.8), tracking: 0.17)
                .lineLimit(1)
                .truncationMode(.tail)
        }
    }

    /// `.seed-because`: Geist Mono 8.5, spaced 0.08em, upper case, copper;
    /// it wraps, never cut.
    private var becauseText: String {
        // A followed topic's own tile says nothing (the owner, 12.8), nor
        // does the subject next door (§886: "remove the 'because you
        // follow' line").
        if !tile.why.isEmpty || !tile.related.isEmpty { return "" }
        return tile.filler
    }

    private var because: some View {
        // `.seed-because.filler` is faint: filler, said as filler.
        let filler = tile.why.isEmpty && tile.related.isEmpty
        return Text(becauseText)
            .monoLabel(8.5, color: filler ? Self.cardText.opacity(0.62) : Self.cardGold, tracking: 0.68)
            .lineSpacing(1)
            .multilineTextAlignment(.leading)
            .fixedSize(horizontal: false, vertical: true)
    }

    /// The hook: the angle, else the subtitle, else the rail's own reason
    /// with its bold part in copper (`seedHook`).
    private var hook: some View {
        let text: Text
        if !tile.hook.isEmpty {
            text = Text(tile.hook)
        } else {
            switch railKey {
            case "missed": text = Text("Went past you").bold().foregroundColor(FAMColor.copper) + Text(" this week")
            case "followers": text = Text("Your friends").bold().foregroundColor(FAMColor.copper) + Text(" played this")
            case "might_like": text = Text("Next to").bold().foregroundColor(FAMColor.copper) + Text(" your taste, not more of it")
            case "from_history": text = Text("Because of what you have played")
            default: text = Text("Playing across FAM now")
            }
        }
        // Held to its share of the tile's four lines by `words` (§895).
        return text
            .font(FAMFont.body(10))
            .foregroundStyle(Self.cardText.opacity(0.86))
            .lineSpacing(2)
            .fixedSize(horizontal: false, vertical: true)
    }
}

/// A person's face: their picture, else initials on their colour - the
/// web's `personAvHTML`, coloured by `personHue(handle || name)` and
/// lettered by `deriveInitials(name || handle)`, as `PersonFace` is.
struct Face: View {
    let name: String
    let handle: String
    let avatar: String
    var size: CGFloat = 22
    /// The initials' size where the web gives one (else 40% of the face).
    var initialsSize: CGFloat? = nil

    @EnvironmentObject private var model: AppModel

    var body: some View {
        let key = handle.isEmpty ? name : handle
        let source = name.isEmpty ? (handle.isEmpty ? "?" : handle) : name
        let letters = PersonFace.initials(source)
        ZStack {
            Circle().fill(PersonFace.hue(key))
            Text(letters.isEmpty ? "?" : letters)
                .font(FAMFont.body(initialsSize ?? size * 0.4, .bold))
                .foregroundStyle(FAMColor.ink)
                .lineLimit(1)
                .minimumScaleFactor(0.5)
            if let url = model.api.picture(avatar) {
                // Held to the circle's size before it is clipped: a photo
                // scaled to fill is larger than its frame, and unclipped it
                // spilled out of the friends pill.
                AsyncImage(url: url) { image in image.resizable().scaledToFill() } placeholder: { Color.clear }
                    .frame(width: size, height: size)
            }
        }
        .frame(width: size, height: size)
        .clipShape(Circle())
        .accessibilityHidden(true)
    }
}

/// The card's press (`Motion`'s `.seed-card`): draws the card exactly as
/// it is and reports whether a finger is on it, so the card and the
/// controls laid over its picture squeeze together.
private struct CardPress: ButtonStyle {
    @Binding var pressed: Bool

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .modifier(PressRecording(pressed: configuration.isPressed))
            .onChange(of: configuration.isPressed) { _, down in
                pressed = down
            }
    }
}

// MARK: - A card's ⋯ menu

struct TileMenu: View {
    @EnvironmentObject private var model: AppModel
    @Environment(\.dismiss) private var dismiss
    let tile: Tile
    /// What a row opens, asked of the card once this menu has closed.
    enum Next { case share, addToMix, queue }
    var then: ((Next) -> Void)? = nil
    @State private var sharing: ShareSubject?
    @State private var queue = false
    @State private var addToMix = false

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 12) {
                // The picture only when the tile has one (`openTileMenu`).
                if let url = model.api.picture(tile.thumb) {
                    Picture(url: url)
                        .frame(width: 44, height: 44)
                        .clipShape(RoundedRectangle(cornerRadius: 8))
                }
                // The title, else the question (`menuHead`).
                Text(tile.title.isEmpty ? tile.query : tile.title)
                    .font(FAMFont.body(14, .semibold))
                    .foregroundStyle(FAMColor.text)
                    .lineLimit(2)
            }
            .padding(.horizontal, 22)
            .padding(.vertical, 16)
            Divider()
            // "Share this FAM" for this tile's episode (`openShareModal`
            // from `openTileMenu`): to a friend or a group inside FAM, or
            // anywhere else.
            row("Share", Icons.menuShare) {
                if let then { dismiss(); then(.share) } else {
                    sharing = ShareSubject(key: model.episode(for: tile).key, title: tile.title)
                }
            }
            // "Add to {myFAM wordmark} Playlist" (`addToPlaylistLabel`), as
            // the player's menu draws it.
            Button {
                if tile.query.isEmpty {
                    dismiss()
                    model.nowPlaying.say("Play something first")
                } else if let then {
                    dismiss()
                    then(.addToMix)
                } else {
                    addToMix = true
                }
            } label: {
                HStack(spacing: 14) {
                    WebIcon(path: Icons.circlePlus, size: 18, line: 1.8)
                        .foregroundStyle(FAMColor.textMuted)
                    AddToPlaylistLabel()
                    Spacer()
                }
                .padding(.horizontal, 22)
                .padding(.vertical, 14)
                .contentShape(Rectangle())
            }
            .buttonStyle(.press)
            row("Add to Queue", Icons.addQueue) { dismiss(); model.addToQueue(tile) }
            row("Go to Queue", Icons.queue) {
                if let then { dismiss(); then(.queue) } else { queue = true }
            }
            row("Not interested", Icons.frown) { dismiss(); model.notInterested(tile) }
            // The web's `.sheet-cancel` pill.
            SheetCancelButton { dismiss() }
                .padding(.bottom, 12)
        }
        .background(FAMColor.surface)
        // Room to grow at the larger text sizes (`large-text`).
        .famSheet(item: $sharing, onDismiss: { dismiss() }) { subject in
            ShareSheet(subject: subject)
                .environmentObject(model)
                .environmentObject(model.nowPlaying)
        }
        .famSheet(isPresented: $queue) {
            QueueSheet()
                .environmentObject(model)
                .environmentObject(model.nowPlaying)
        }
        .famSheet(isPresented: $addToMix, onDismiss: { dismiss() }) {
            AddToMixSheet(query: tile.query, title: tile.title)
                .environmentObject(model)
                .environmentObject(model.mixes)
                .environmentObject(model.nowPlaying)
        }
    }

    /// A row with the web's `MENU_ICONS` glyph, 18 pt at stroke 1.8.
    private func row(_ label: String, _ icon: Path, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            HStack(spacing: 14) {
                WebIcon(path: icon, size: 18, line: 1.8)
                    .foregroundStyle(FAMColor.textMuted)
                Text(label).font(FAMFont.body(13.5, .semibold)).foregroundStyle(FAMColor.text)
                Spacer()
            }
            .padding(.horizontal, 22)
            .padding(.vertical, 14)
            .contentShape(Rectangle())
        }
        .buttonStyle(.press)
    }
}

/// "N friends listened" (`#friendsListenedOverlay`, §394): a centred
/// card, not a sheet - the title, a bordered round close, and a row a
/// friend with their face, name and @handle; a row with a handle opens
/// that friend's profile once the card has closed.
struct FriendsListened: View {
    @EnvironmentObject private var model: AppModel
    @Environment(\.dismiss) private var dismiss
    let count: Int
    let faces: [FriendFace]

    var body: some View {
        ZStack {
            Color.clear
                .contentShape(Rectangle())
                .ignoresSafeArea()
                .onTapGesture { dismiss() }
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 0) {
                HStack(alignment: .center) {
                    Text(count == 1 ? "1 friend listened" : "\(count) friends listened")
                        .font(FAMFont.heading(16, .medium))
                        .foregroundStyle(FAMColor.text)
                    Spacer()
                    Button { dismiss() } label: {
                        WebIcon(path: Icons.close, size: 14, line: 2.4)
                            .foregroundStyle(FAMColor.text)
                            .frame(width: 30, height: 30)
                            .overlay(Circle().stroke(FAMColor.borderStrong))
                    }
                    .buttonStyle(.press)
                    .accessibilityLabel("Close")
                }
                .padding(.bottom, 10)
                ForEach(Array(faces.enumerated()), id: \.offset) { i, face in
                    // Only a row with a handle opens anything; one without
                    // is plain words at full strength, not a dimmed button.
                    if (face.handle ?? "").isEmpty {
                        listenedRow(i, face)
                    } else {
                        Button { openProfile(face) } label: { listenedRow(i, face) }
                            .buttonStyle(.press)
                    }
                }
            }
            .padding(20)
            .frame(width: 312)
            .background(FAMColor.surface, in: RoundedRectangle(cornerRadius: 18))
            .overlay(RoundedRectangle(cornerRadius: 18).stroke(FAMColor.borderStrong))
            .shadow(color: .black.opacity(0.35), radius: 20, y: 20)
        }
        // A centred card over the dim the overlay draws (`famSheet`).
        .modalLayout()
    }

    /// `f.name || f.handle || "A friend"`.
    private func listenedName(_ face: FriendFace) -> String {
        if !face.name.isEmpty { return face.name }
        if let h = face.handle, !h.isEmpty { return h }
        return "A friend"
    }

    private func openProfile(_ face: FriendFace) {
        let handle = face.handle ?? ""
        guard !handle.isEmpty else { return }
        dismiss()
        let route = SocialRoute.person(PersonOpen(handle: handle, name: face.name, avatar: face.avatar ?? ""))
        // Opened from the player's faces (§543): the player goes down once
        // this card has, and the profile opens over the tabs.
        guard model.showPlayer else {
            model.social.openAfterClose(route)
            return
        }
        let social = model.social
        Task { @MainActor in
            try? await Task.sleep(nanoseconds: 350_000_000)
            _ = social.leavePlayer()
            social.openAfterClose(route)
        }
    }

    private func listenedRow(_ i: Int, _ face: FriendFace) -> some View {
        HStack(spacing: 11) {
            Face(name: face.name, handle: face.handle ?? "", avatar: face.avatar ?? "",
                 size: 30, initialsSize: 12)
            VStack(alignment: .leading, spacing: 4) {
                HStack(spacing: 5) {
                    if face.explicit == true { ExplicitBadge() }
                    Text(listenedName(face))
                        .font(FAMFont.body(12, .semibold))
                        .foregroundStyle(FAMColor.text)
                        .lineLimit(1)
                }
                if let h = face.handle, !h.isEmpty {
                    Text("@" + h).monoLabel(8, color: FAMColor.textFaint, tracking: 0.48)
                }
            }
            Spacer(minLength: 0)
            // `.src-go`: the way in, on a row that opens a profile.
            if let h = face.handle, !h.isEmpty {
                WebIcon(path: Icons.chevron, size: 13, line: 2)
                    .foregroundStyle(FAMColor.textFaint)
            }
        }
        .padding(.vertical, 10)
        .overlay(alignment: .bottom) {
            if i < faces.count - 1 {
                Rectangle().fill(FAMColor.border).frame(height: 1)
            }
        }
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }
}

// MARK: - Pick up where you left off

/// `#goDeeperBlock`: up to four cards, alternating an episode left part way
/// (time left and a bar) and a thread to pick up (GO DEEPER · 1.5 MIN);
/// nothing at all when there is nothing to pick up.
struct PickUpBlock: View {
    @EnvironmentObject private var model: AppModel

    private enum Card: Hashable {
        case resume(PickUpResume)
        case thread(PickUpThread)

        /// Which card this is, whatever its time left.
        var key: String {
            switch self {
            case .resume(let r): return "r:" + r.query.lowercased()
            case .thread(let t): return "t:" + t.thread.lowercased()
            }
        }
    }

    private var cards: [Card] {
        guard let page = model.pickUp else { return [] }
        var out: [Card] = []
        var r = page.resume.makeIterator()
        var t = page.threads.makeIterator()
        var takeResume = true
        while out.count < 4 {
            if takeResume, let next = r.next() { out.append(.resume(next)) }
            else if let next = t.next() { out.append(.thread(next)) }
            else if let next = r.next() { out.append(.resume(next)) }
            else { break }
            takeResume.toggle()
        }
        return out
    }

    var body: some View {
        let shown = cards
        if !shown.isEmpty {
            VStack(alignment: .leading, spacing: 10) {
                Text("Pick up where you left off")
                    .monoLabel(9.5, color: FAMColor.copper, bold: true)
                    .padding(.top, 18)
                // One row that scrolls sideways (12.9.26 packet, §833), as
                // the web's `.gd-grid`: each card a little under half the
                // row, so a third shows its edge when there is one.
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(alignment: .top, spacing: 10) {
                        // Keyed by what it is, so time left rolls in place and
                        // an X folds the card away (round three).
                        ForEach(shown, id: \.key) { card in
                            cardView(card)
                                .containerRelativeFrame(.horizontal) { width, _ in (width - 20) / 2.25 }
                                .transition(.foldAway)
                        }
                    }
                    .fixedSize(horizontal: false, vertical: true)
                }
            }
            // Room before "Your teams and stocks" under it (§833).
            .padding(.bottom, model.teams.isEmpty && model.quotes.isEmpty ? 0 : 12)
        }
    }

    @ViewBuilder private func cardView(_ card: Card) -> some View {
        switch card {
        case .resume(let r):
            let whole = (r.duration ?? 0) > 0 ? r.duration! : r.minutes * 60
            // A resume's provisional title is the web's `deriveTitleFromPrompt`.
            cardBody(title: r.title.isEmpty ? SearchTitle.from(r.query) : r.title,
                 meta: "\(clock(max(0, whole - r.seconds))) left", copperMeta: false,
                 progress: min(r.seconds / max(whole, 1), 1),
                 dismissKey: r.query) { model.playPickUp(resume: r) }
        case .thread(let t):
            cardBody(title: t.title, meta: "Go deeper · 1.5 min", copperMeta: true,
                 progress: nil, dismissKey: t.thread) { model.playPickUp(thread: t) }
        }
    }

    // The title alone (12.8.26 packet, the owner: "just have the title,
    // not the descriptive sentences"): the summary is decoded, never drawn.
    private func cardBody(title: String, meta: String, copperMeta: Bool,
                      progress: Double?, dismissKey: String, play: @escaping () -> Void) -> some View {
        // The card is a button with the web's squeeze; the X is laid over
        // it, outside it, so a tap on the X never also plays the card.
        Button(action: play) {
        VStack(alignment: .leading, spacing: 4) {
                Text(title)
                    .font(FAMFont.heading(10.5, .medium))
                    .foregroundStyle(FAMColor.text)
                    .lineLimit(4)
                    .multilineTextAlignment(.leading)
                    .padding(.trailing, 14)
                Spacer(minLength: 0)
                // Time left that moved rolls and warms (round three).
                RollingText(text: meta, font: FAMFont.mono(7.5),
                            color: copperMeta ? FAMColor.copper : FAMColor.textMuted, tracking: 7.5 * 0.14)
                    .textCase(.uppercase)
            }
            .padding(.horizontal, 11)
            .padding(.top, 7)
            .padding(.bottom, 8)
            .frame(maxWidth: .infinity, minHeight: 80, alignment: .topLeading)
            .background(FAMColor.surface)
            .overlay(alignment: .bottomLeading) {
                if let progress {
                    GeometryReader { geo in
                        ZStack(alignment: .leading) {
                            Rectangle().fill(FAMColor.borderStrong)
                            Rectangle().fill(FAMColor.copper).frame(width: geo.size.width * progress)
                                .animation(Motion.anim(Motion.easeInOut(0.3)), value: progress)
                        }
                    }
                    .frame(height: 3)
                }
            }
            .clipShape(RoundedRectangle(cornerRadius: 12))
            .overlay(RoundedRectangle(cornerRadius: 12).stroke(FAMColor.border))
            .contentShape(Rectangle())
        }
            .buttonStyle(.press)
            .accessibilityElement(children: .combine)
            .accessibilityAddTraits(.isButton)
            .accessibilityAction(.default, play)
            .overlay(alignment: .topTrailing) {
                // The 20 pt X in a 44 pt zone (`.gd-x::after`, §641), its
                // glyph still 4 pt in from the corner.
                Button { model.dismissPickUp(query: dismissKey) } label: {
                    WebIcon(path: Icons.close, size: 9, line: 3)
                        .foregroundStyle(FAMColor.textMuted)
                        .frame(width: 20, height: 20)
                        .frame(width: 44, height: 44)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.press)
                .padding(-8)
                .accessibilityLabel("Dismiss \(title)")
            }
    }
}

// MARK: - View more

/// A rail's whole section (`openSection`): 16 at a time, two across,
/// Refresh deals the next 16; Made for you cycles through what is written
/// and says when you are caught up; Trending is grouped by continent.
struct SectionView: View {
    @EnvironmentObject private var model: AppModel
    @Environment(\.dismiss) private var dismiss
    let key: String

    @State private var page: SectionPage?
    @State private var seen: [String] = []
    @State private var loading = false
    @State private var failed = false
    @State private var wrappedNote = ""
    /// Counts the pages dealt, so each one scrolls back to the top.
    @State private var dealt = 0
    /// Refresh's arrow: whole turns made on taps, and the spin a slow page
    /// earns (after 300 ms, held at least 500 ms).
    @State private var turns: Double = 0
    @State private var spinning = false
    @State private var spunAt = Date.distantPast
    /// Which cards of which page have arrived already.
    @State private var arrivals = ArrivalBook()
    /// The rail's own tiles, drawn from the first frame of the push until
    /// the first page lands (`openSection`'s preview, §641).
    @State private var preview: [Tile]?

    /// Made for you cycles through what is written (`SECTION_CYCLES`).
    private var cycles: Bool { key == "from_history" }

    private static let pageSize = 16

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 10) {
                Button { dismiss() } label: {
                    WebIcon(path: Icons.back, size: 20, line: 2.6).foregroundStyle(FAMColor.text)
                }
                .buttonStyle(.press)
                .accessibilityLabel("Back")
                Text(title)
                    .font(FAMFont.heading(19, .medium))
                    .foregroundStyle(FAMColor.text)
                    // Wraps rather than clips at a larger text size
                    // (`large-text`, §499): never cut to two lines by Refresh.
                    .fixedSize(horizontal: false, vertical: true)
                Spacer()
                if canRefresh {
                    Button {
                        guard !loading else { return }
                        // The arrow turns once on the tap (400 ms); it only
                        // spins on if the page is not here in 300 ms, and
                        // then for at least 500 ms (round three).
                        if !Motion.reduced {
                            withAnimation(Motion.easeInOut(0.4)) { turns += 1 }
                        }
                        Task { await load() }
                    } label: {
                        HStack(spacing: 6) {
                            WebIcon(path: Icons.refresh, size: 13, line: 2.4)
                                .rotationEffect(.degrees(turns * 360))
                                .rotationEffect(.degrees(spinning ? 360 : 0))
                                .animation(spinning ? .linear(duration: 0.6).repeatForever(autoreverses: false) : .default,
                                           value: spinning)
                            Text("Refresh").font(FAMFont.body(12.5, .semibold))
                                .fixedSize()
                        }
                        .foregroundStyle(FAMColor.text)
                        .padding(.horizontal, 13)
                        .frame(minHeight: 32)
                        .overlay(Capsule().stroke(FAMColor.borderStrong))
                    }
                    .accessibilityLabel("Show different episodes")
                }
            }
            .padding(.horizontal, 18)
            .padding(.top, 16)
            .padding(.bottom, 10)
            ScrollViewReader { proxy in
            ScrollView {
                VStack(alignment: .leading, spacing: 11) {
                    Color.clear.frame(height: 0).id("sectionTop")
                    Text(reason)
                        .font(FAMFont.body(12.5))
                        .foregroundStyle(FAMColor.textMuted)
                        .lineSpacing(4)
                        // `.xn-reason`: 16 to the grid (the stack gives 11).
                        .padding(.bottom, 5)
                    if page?.caughtUp == true {
                        caughtUp
                    } else if let groups = page?.groups, !groups.isEmpty {
                        ForEach(Array(groups.enumerated()), id: \.element.id) { n, group in
                            VStack(alignment: .leading, spacing: 2) {
                                Text(group.label).font(FAMFont.heading(17)).foregroundStyle(FAMColor.text)
                                if group.yours == true {
                                    Text("Where you are").monoLabel(8.5, color: FAMColor.copper)
                                }
                            }
                            // The first group sits right under the reason.
                            .padding(.top, n == 0 ? 0 : 14)
                            // Trending's grouped grid arrives too (§641).
                            grid(group.topics)
                        }
                    } else if page == nil, let preview, !failed {
                        grid(preview, arrive: false)
                    } else {
                        grid(page?.topics ?? [])
                    }
                }
                .padding(.horizontal, 18)
                .padding(.bottom, 20)
            }
            // Every page opens at its top (`loadSectionPage`).
            .onChange(of: dealt) { _, _ in
                proxy.scrollTo("sectionTop", anchor: .top)
            }
            }
        }
        .background(FAMColor.background)
        .toolbar(.hidden, for: .navigationBar)
        .onAppear {
            // The rail's own tiles ride in with the push (§641).
            if page == nil && preview == nil {
                let tiles = model.rails.first(where: { $0.key == key })?.topics ?? []
                if !tiles.isEmpty { preview = tiles }
            }
        }
        .task { if page == nil { await load() } }
    }

    private var title: String {
        if key == "from_history" { return model.madeForTitle(multiline: false) }
        let known = AppModel.sectionTitle(key)
        return known.isEmpty ? "More" : known
    }

    /// Offered when a refresh can show something new; a cycling rail until
    /// it is caught up (`renderSection`).
    private var canRefresh: Bool {
        guard let page else { return false }
        if cycles { return page.caughtUp != true }
        return (page.pageSize ?? 0) > 0 && (page.total ?? 0) > page.topics.count
    }

    private var reason: String {
        if failed { return "Could not load this section. Everything else still works, and this fills in when the server is back." }
        guard let page else { return preview == nil ? "Loading…" : "" }
        if cycles && page.caughtUp == true { return "" }
        if page.topics.isEmpty && page.caughtUp != true { return page.emptyReason ?? "Nothing in this section yet." }
        // No "N of these play instantly" (§731): the claim the tiles'
        // "ready" marker made, and that marker is gone.
        return wrappedNote
    }

    /// Two across; "Not interested" takes a card off here as well as off
    /// the rails. Faces resolve against this page's own `friend_faces`.
    private func grid(_ tiles: [Tile], arrive: Bool = true) -> some View {
        let shown = tiles.filter { !model.notInterestedIDs.contains($0.id) }
        let faces = page?.friendFaces ?? (page == nil ? model.friendFaces : [])
        let round = dealt
        return LazyVGrid(columns: [GridItem(.flexible(), spacing: 11), GridItem(.flexible())], spacing: 11) {
            ForEach(Array(shown.enumerated()), id: \.element.id) { i, tile in
                sectionCard(tile, faces: faces, at: arrive ? i : 6, round: round)
            }
        }
    }

    /// The first six cards of every page dealt arrive, 30 ms apart
    /// (`Motion.arrive`, §641); a card already drawn by the preview does not.
    /// A Refresh deals the next page (round three, `section-refresh` B):
    /// the old cards slip 24 pt off to the left as they fade (160 ms on
    /// `--ease-in`) and the new ones come in 24 pt from the right (260 ms
    /// on `--ease-out`, 30 ms apart). Reduce Motion: swapped at once.
    @ViewBuilder private func sectionCard(_ tile: Tile, faces: [FriendFace], at n: Int, round: Int) -> some View {
        let card = TileCard(tile: tile, railKey: key, faces: faces, width: nil)
            .transition(Motion.reduced ? .identity : .asymmetric(
                insertion: .identity,
                removal: AnyTransition.offset(x: -24).combined(with: .opacity)
                    .animation(Motion.easeIn(Motion.Dur.cardOut))))
        if n < 6 {
            card.modifier(ArriveOnce(key: "section:\(round):" + tile.id, delay: Double(n) * Motion.Dur.stagger,
                                     book: arrivals, rise: round > 1 ? 0 : 8, dx: round > 1 ? 24 : 0))
        } else {
            card
        }
    }



    private var caughtUp: some View {
        VStack(spacing: 6) {
            Text("You’re all caught up").font(FAMFont.heading(22, .semibold)).foregroundStyle(FAMColor.text)
            Text("That’s every episode ready on your topics right now. New ones arrive as the day’s stories are written.")
                .font(FAMFont.body(13))
                .foregroundStyle(FAMColor.textMuted)
                .multilineTextAlignment(.center)
                .padding(.bottom, 12)
            Button("Start again from the top") {
                guard !loading else { return }
                seen = []
                Task { await load() }
            }
            .buttonStyle(OutlineButtonStyle())
        }
        .frame(maxWidth: .infinity)
        .padding(.vertical, 48)
        .padding(.horizontal, 16)
    }

    private func load() async {
        loading = true
        let started = dealt
        DispatchQueue.main.asyncAfter(deadline: .now() + Motion.Dur.spinnerAfter) {
            guard loading, dealt == started, !spinning else { return }
            spunAt = Date()
            spinning = true
        }
        defer {
            loading = false
            if spinning {
                let held = Date().timeIntervalSince(spunAt)
                let wait = max(0, Motion.Dur.spinnerMin - held)
                DispatchQueue.main.asyncAfter(deadline: .now() + wait) {
                    if !loading { spinning = false }
                }
            }
        }
        // Made for you's first page starts with the rail's own tiles, so
        // it is never "caught up" before they are shown (`loadSectionPage`).
        let head = (cycles && seen.isEmpty)
            ? (model.rails.first(where: { $0.key == key })?.topics ?? []) : []
        do {
            // The head's pictures too, so the page wears none of them (§742).
            var next = try await model.api.section(key, seen: seen + head.map(\.id),
                                                   pageSize: max(1, Self.pageSize - head.count),
                                                   taken: FAMAPI.heldPictures(head))
            failed = false
            if !head.isEmpty {
                let topics = head + next.topics
                next = SectionPage(key: next.key, topics: topics, emptyReason: next.emptyReason,
                                   ready: topics.filter(\.cached).count, total: next.total,
                                   more: next.more, wrapped: next.wrapped, caughtUp: false,
                                   friendFaces: next.friendFaces, groups: next.groups,
                                   pageSize: next.pageSize)
            }
            let before = seen.count
            if next.wrapped == true { seen = [] }
            for tile in next.topics where !seen.contains(tile.id) { seen.append(tile.id) }
            if next.wrapped == true {
                wrappedNote = "That was all \(next.total ?? next.topics.count) for this rail, so these are the first again."
            } else if next.more == false && !cycles && before > 0 {
                // Never on Made for you, which ends "all caught up" instead.
                wrappedNote = "The last of this rail. Refresh starts again from the top."
            } else {
                wrappedNote = ""
            }
            // The preview's cards are already on screen: they stay put.
            if dealt == 0, let preview {
                for tile in preview { arrivals.seen.insert("section:1:" + tile.id) }
            }
            // A Refresh deals: the old cards slip away as the new arrive.
            if dealt > 0 && !Motion.reduced {
                withAnimation(Motion.easeIn(Motion.Dur.cardOut)) { page = next }
            } else {
                page = next
            }
            dealt += 1
        } catch {
            failed = true
        }
    }
}
