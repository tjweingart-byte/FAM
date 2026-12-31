import SwiftUI

/// What dailyFAM's shortcut grid holds (`HOME_CHIPS`): All on every open.
enum HomeShows: CaseIterable {
    case all, mixes, categories

    var label: String {
        switch self {
        case .all: return "All"
        case .mixes: return "Playlists"
        case .categories: return "Categories"
        }
    }
}

// MARK: - The shortcut grid

/// **dailyFAM's shortcut grid** (`#homeMixes`, §1045, §1046, §1048): chips
/// with today's date at their right, then small tiles two by two. **All** is
/// the four playlists most played in 30 days (filled from the newest made),
/// then what your friends are listening to and three categories, four beside
/// an odd number of playlists so the grid has no hole; **Playlists** is up to eight and See all playlists;
/// **Categories** up to eight and Explore. A playlist's tile opens it and
/// never plays it; a category's opens Explore on it.
struct HomeGrid: View {
    @EnvironmentObject private var model: AppModel
    @EnvironmentObject private var mixes: MixesModel
    @Binding var shows: HomeShows
    /// The tile's own type size, which decides one column or two.
    @ScaledMetric(relativeTo: .title) private var em: CGFloat = 12

    static let tileHeight: CGFloat = 46
    static let shape = RoundedRectangle(cornerRadius: 8)

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            chips.padding(.top, 12)
            HomeTileLayout(em: em) { tiles }
                .padding(.top, 8)
                .accessibilityElement(children: .contain)
                .accessibilityLabel(shows == .categories ? "Categories"
                                    : shows == .mixes ? "Your playlists" : "Your playlists and categories")
        }
    }

    // MARK: The chips and the date

    /// The date beside the chips where it fits, else on a line of its own
    /// under them, at the right: a chip is never squeezed for it. Read each
    /// minute and on coming back, so it turns at this phone's midnight.
    private var chips: some View {
        TimelineView(.everyMinute) { now in
            let today: String = Self.todayWords(now.date)
            ViewThatFits(in: .horizontal) {
                HStack(spacing: 0) {
                    HStack(spacing: 8) { chipRow }
                    Spacer(minLength: 8)
                    date(today)
                }
                VStack(alignment: .leading, spacing: 8) {
                    ChipFlow(spacing: 8) { chipRow }
                    date(today).frame(maxWidth: .infinity, alignment: .trailing)
                }
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel("Show")
    }

    private var chipRow: some View {
        ForEach(HomeShows.allCases, id: \.self) { chip($0) }
    }

    /// 30 tall, with a tap area of 46 reaching into the space around it.
    private func chip(_ which: HomeShows) -> some View {
        let on = shows == which
        return Button { show(which) } label: {
            Text(which.label)
                .font(FAMFont.body(12.5, .semibold))
                .foregroundStyle(on ? FAMColor.background : FAMColor.text)
                .lineLimit(1)
                .padding(.horizontal, 12)
                .padding(.vertical, 6)
                .frame(minHeight: 30)
                .background(on ? FAMColor.text : Color.clear, in: Capsule())
                .overlay(Capsule().strokeBorder(on ? FAMColor.text : FAMColor.borderStrong))
                .padding(.vertical, 8)
                .padding(.horizontal, 4)
                .contentShape(Rectangle())
        }
        .buttonStyle(.press)
        .padding(.vertical, -8)
        .padding(.horizontal, -4)
        .accessibilityAddTraits(on ? .isSelected : [])
    }

    /// The grid changes in place; nothing navigates (`showHomeGrid`).
    /// Categories that could not be read are asked for again.
    private func show(_ which: HomeShows) {
        shows = which
        if which == .categories && mixes.categoriesFailed {
            Task { await mixes.loadCategories() }
        }
    }

    private func date(_ words: String) -> some View {
        Text(words)
            .font(FAMFont.body(11))
            .foregroundStyle(FAMColor.textMuted)
            .multilineTextAlignment(.trailing)
            .fixedSize(horizontal: false, vertical: true)
    }

    /// "Tuesday December 29" on this phone's clock (`todayWords`, §1026): no
    /// comma, year or ordinal; the month and the day never part.
    static func todayWords(_ date: Date) -> String {
        let format = DateFormatter()
        format.locale = Locale(identifier: "en_US_POSIX")
        format.dateFormat = "EEEE MMMM'\u{00A0}'d"
        return format.string(from: date)
    }

    // MARK: The tiles

    @ViewBuilder private var tiles: some View {
        if shows != .categories {
            playlists(shows == .mixes ? 8 : 4)
        }
        if shows == .mixes {
            link("See all playlists") { model.openPlaylists() }
        }
        if shows == .all {
            friends
            categories(mixes.homeTop(4).count % 2 == 1 ? 4 : 3)
        }
        if shows == .categories {
            categories(8)
            link("Explore") { model.openHomeCategory("") }
        }
    }

    @ViewBuilder private func playlists(_ limit: Int) -> some View {
        let top: [Mix] = mixes.homeTop(limit)
        if !top.isEmpty {
            ForEach(top) { playlist($0) }
        } else if mixes.state == .loading {
            waiting(4)
        } else if mixes.state == .failed {
            Button { Task { await mixes.load() } } label: {
                Text("Your playlists could not load. They\u{2019}re safe \u{2014} tap to try again.")
                    .font(FAMFont.body(12))
                    .foregroundStyle(FAMColor.textMuted)
                    .multilineTextAlignment(.leading)
                    .modifier(HomeWideRow(dashed: true, alignment: .leading))
            }
            .buttonStyle(.press)
            .layoutValue(key: HomeTileLayout.Wide.self, value: true)
        } else {
            Button { model.newPlaylist() } label: {
                HStack(spacing: 8) {
                    WebIcon(path: Icons.plus, size: 18, line: 2.2)
                    Text("Create your first playlist")
                        .font(FAMFont.body(13, .semibold))
                        .multilineTextAlignment(.center)
                }
                .foregroundStyle(FAMColor.text)
                .modifier(HomeWideRow(dashed: true))
            }
            .buttonStyle(.press)
            .layoutValue(key: HomeTileLayout.Wide.self, value: true)
        }
    }

    /// The followed ones first, then the main ones (`homeCategoryTiles`).
    /// Their places wait on a first-ever open; a failure draws the
    /// playlists alone and says nothing.
    @ViewBuilder private func categories(_ limit: Int) -> some View {
        if let list = mixes.homeCategories {
            ForEach(list.prefix(limit)) { category($0) }
        } else if !mixes.categoriesFailed {
            waiting(limit)
        }
    }

    private func playlist(_ mix: Mix) -> some View {
        Button { model.openHomeMix(mix.id) } label: {
            HomeTile {
                HomeMixArt(mix: mix)
            } words: {
                HomeTileName(text: mix.name)
                    .padding(.vertical, 6)
                    .padding(.trailing, 6)
            }
        }
        .buttonStyle(.press)
        .accessibilityLabel("Open playlist \(mix.name)")
    }

    /// **What your friends are listening to** (§1048, `homeFriendsTileHTML`),
    /// on the gold of a friend's ring in the faces above. With nobody added,
    /// the page it opens says so and finds them.
    private var friends: some View {
        let label = ExplorePicker.friendsLabel
        return Button { model.openHomeCategory(FAMAPI.friendsList) } label: {
            HomeTile {
                Color(hex: 0x7A5A2E).overlay {
                    SubjectIcon(name: "users", size: 21)
                        .foregroundStyle(Color(hex: 0xF4EFE4).opacity(0.9))
                }
            } words: {
                HomeTileName(text: label, lines: 3)
                    .padding(.vertical, 4)
                    .padding(.trailing, 6)
            }
        }
        .buttonStyle(.press)
        .accessibilityLabel("\(label), in Explore")
    }

    private func category(_ item: HomeCategory) -> some View {
        Button { model.openHomeCategory(item.id) } label: {
            HomeTile {
                (CategoryPanel.tones[item.facet] ?? FAMColor.surface2)
                    .overlay {
                        // None from a server, or a kept answer, before §1046.
                        if !item.icon.isEmpty {
                            SubjectIcon(name: item.icon, size: 21)
                                .foregroundStyle(Color(hex: 0xF4EFE4).opacity(0.9))
                        }
                    }
            } words: {
                VStack(alignment: .leading, spacing: 2) {
                    HomeTileName(text: item.label)
                    Text("TOP 10").monoLabel(9, tracking: 0.72)
                }
                .padding(.vertical, 4)
                .padding(.trailing, item.followed ? 20 : 6)
            }
            .overlay(alignment: .topTrailing) {
                if item.followed {
                    StarShape().fill(FAMColor.copper).frame(width: 11, height: 11).padding(6)
                }
            }
        }
        .buttonStyle(.press)
        .accessibilityLabel("Open \(item.label) in Explore" + (item.followed ? ", following" : ""))
    }

    /// `.hg-wide.all`: the way to the rest.
    private func link(_ words: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Text(words)
                .font(FAMFont.body(13, .semibold))
                .foregroundStyle(FAMColor.copper)
                .frame(maxWidth: .infinity, minHeight: 44)
                .contentShape(Rectangle())
        }
        .buttonStyle(.press)
        .layoutValue(key: HomeTileLayout.Wide.self, value: true)
    }

    /// `.hg-tile.wait`: the tiles' places, so nothing grows late.
    private func waiting(_ count: Int) -> some View {
        ForEach(0..<count, id: \.self) { _ in
            Self.shape.fill(FAMColor.surface)
                .frame(maxWidth: .infinity, minHeight: Self.tileHeight, maxHeight: .infinity)
                .opacity(0.55)
                .accessibilityHidden(true)
        }
    }
}

/// `.hg-wide`: a row across both columns.
private struct HomeWideRow: ViewModifier {
    var dashed = false
    var alignment: Alignment = .center

    func body(content: Content) -> some View {
        content
            .fixedSize(horizontal: false, vertical: true)
            .padding(.horizontal, 13)
            .padding(.vertical, 8)
            .frame(maxWidth: .infinity, minHeight: HomeGrid.tileHeight, alignment: alignment)
            .overlay {
                if dashed {
                    HomeGrid.shape.strokeBorder(FAMColor.borderStrong,
                                                style: StrokeStyle(lineWidth: 1, dash: [4, 3]))
                }
            }
            .contentShape(HomeGrid.shape)
    }
}

/// `.hg-tile`: a picture 46 across at the left, as tall as the tile, and the
/// words beside it. 46 is a floor (`large-text`).
private struct HomeTile<Art: View, Words: View>: View {
    @ViewBuilder let art: () -> Art
    @ViewBuilder let words: () -> Words

    var body: some View {
        HStack(spacing: 9) {
            art()
                .frame(width: HomeGrid.tileHeight)
                .frame(minHeight: HomeGrid.tileHeight, maxHeight: .infinity)
                .clipped()
                .accessibilityHidden(true)
            words()
                .frame(maxWidth: .infinity, alignment: .leading)
        }
        .frame(maxWidth: .infinity, minHeight: HomeGrid.tileHeight, maxHeight: .infinity, alignment: .leading)
        .background(FAMColor.surface)
        .clipShape(HomeGrid.shape)
        .contentShape(HomeGrid.shape)
    }
}

/// `.hg-name`: two lines at most.
private struct HomeTileName: View {
    let text: String
    var lines = 2

    var body: some View {
        Text(text)
            .font(FAMFont.heading(12, .semibold))
            .foregroundStyle(FAMColor.text)
            .lineLimit(lines)
            .truncationMode(.tail)
            .multilineTextAlignment(.leading)
            .fixedSize(horizontal: false, vertical: true)
    }
}

/// A playlist's picture: its cover, else today's lead picture, else its
/// colour under the folder (`coverOf`).
private struct HomeMixArt: View {
    @EnvironmentObject private var model: AppModel
    let mix: Mix

    var body: some View {
        let cover: String = mix.shownCover
        MixDeckHue.color(mix.id)
            .overlay {
                if let image = MixCover.image(cover) {
                    Image(uiImage: image).resizable().scaledToFill()
                } else if cover.hasPrefix("/"), let url = model.api.picture(cover) {
                    AsyncImage(url: url) { $0.resizable().scaledToFill() } placeholder: { folder }
                } else {
                    folder
                }
            }
    }

    private var folder: some View {
        WebIcon(path: Icons.folder, size: 20, line: 1.9)
            .foregroundStyle(Color(hex: 0x18151F).opacity(0.6))
    }
}

/// `.hg-grid`: two columns 8 apart, every tile in a row as tall as its
/// tallest, and one column where half the row cannot hold a long word beside
/// the picture and the star, 72 and 5.75 of the tiles' em (larger text on a
/// phone), so a name is never squeezed until its words
/// split. A `Wide` child takes the whole row.
struct HomeTileLayout: Layout {
    struct Wide: LayoutValueKey { static let defaultValue = false }

    var em: CGFloat
    var gap: CGFloat = 8

    private struct Row {
        var tiles: [Int]
        var width: CGFloat
        var height: CGFloat
    }

    private func rows(_ width: CGFloat, _ subviews: Subviews) -> [Row] {
        let half: CGFloat = (width - gap) / 2
        // A 320-wide phone keeps two (the web's `max-width:340px`): one
        // would be a screen of tiles.
        let two = half >= (width <= 304 ? em * 9.5 : max(em * 9.5, 72 + em * 5.75))
        var groups: [[Int]] = []
        // The last row has a place left in it.
        var open = false
        for i in subviews.indices {
            let wide: Bool = subviews[i][Wide.self]
            if wide || !two || !open {
                groups.append([i])
                open = two && !wide
            } else {
                groups[groups.count - 1].append(i)
                open = false
            }
        }
        return groups.map { group in
            let wide: Bool = subviews[group[0]][Wide.self]
            let each: CGFloat = max(0, wide || !two ? width : half)
            let height: CGFloat = group.map { i in
                subviews[i].sizeThatFits(ProposedViewSize(width: each, height: nil)).height
            }.max() ?? 0
            return Row(tiles: group, width: each, height: height)
        }
    }

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let width: CGFloat = proposal.width ?? 354
        let all = rows(width, subviews)
        let heights: CGFloat = all.reduce(0) { $0 + $1.height }
        return CGSize(width: width, height: heights + gap * CGFloat(max(0, all.count - 1)))
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        var y: CGFloat = bounds.minY
        for row in rows(bounds.width, subviews) {
            var x: CGFloat = bounds.minX
            for i in row.tiles {
                subviews[i].place(at: CGPoint(x: x, y: y),
                                  proposal: ProposedViewSize(width: row.width, height: row.height))
                x += row.width + gap
            }
            y += row.height + gap
        }
    }
}

// MARK: - The door to searchFAM

/// **The search bar** (`#homeSearch`, §1047, `search-bar`): searchFAM's bar at
/// rest, holding no words. A tap opens searchFAM with the caret in its box;
/// the mic opens it listening, and is not drawn where speech cannot be read
/// (`no-dead-controls`).
struct HomeSearchBar: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        HStack(spacing: 0) {
            Button { model.openHomeSearch() } label: {
                HStack(spacing: 10) {
                    WebIcon(path: Icons.search, size: 18, line: 2)
                    Text(SearchView.placeholder)
                        .font(FAMFont.body(15))
                        .multilineTextAlignment(.leading)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .padding(.leading, 17)
                .padding(.trailing, 6)
                .padding(.vertical, 7)
                .frame(maxWidth: .infinity, minHeight: 46, alignment: .leading)
                .contentShape(Rectangle())
            }
            .buttonStyle(.press)
            .accessibilityLabel("Search FAM")
            if VoiceSearchModel.available {
                Button { model.openHomeVoice() } label: {
                    WebIcon(path: SearchIcons.mic, size: 18, line: 2)
                        .frame(width: 46)
                        .frame(minHeight: 46)
                        .padding(.trailing, 5)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.press)
                .accessibilityLabel("Search by voice")
            }
        }
        .foregroundStyle(FAMColor.textMuted)
        .background(FAMColor.surface, in: Capsule())
        .overlay(Capsule().strokeBorder(FAMColor.borderStrong))
        .padding(.top, 12)
    }
}

// MARK: - Where they lead

extension AppModel {
    /// **A tile's category, open in Explore** (§1046, `openHomeCategory`; the
    /// owner: "If they tap on a category here it should direct them to that
    /// page"). « and the swipe from the edge go back to dailyFAM where it
    /// was. "" is Most Played, Explore's own first list. The tab's dot stays:
    /// this arrival does not show the playlists.
    func openHomeCategory(_ id: String) {
        mixFromDaily = false
        exploreFromDaily = true
        mixes.playfamTab = .categories
        mixes.categoryState = id.isEmpty ? CategoryState() : CategoryState(root: id, node: id)
        mixes.exploreArrived()
        mixPath = []
        tabRequest = .myfam
    }

    /// Back from it (`goBack`).
    func backToDaily() {
        exploreFromDaily = false
        tabRequest = .daily
    }

    /// The search bar tapped (§1047, `openHomeSearch`).
    func openHomeSearch() {
        searchArrival = .caret
        tabRequest = .search
    }

    /// Its mic (`openHomeVoice`): as "hey FAM" does, searchFAM first, so the
    /// voice sheet's X goes back to searchFAM.
    func openHomeVoice() {
        searchArrival = .voice
        tabRequest = .search
    }
}
