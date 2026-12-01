import SwiftUI

// MARK: - yourFAM: Listening and Rankings (PROBLEMS.md §727)
//
// The owner's picks from the round-five deck, in place of the Vibes /
// Playlists grid under yourFAM's header (which is unchanged). **Listening**
// (L1, `psListeningHTML`): the ring of sound - sixty bars, one arc per
// category as long as its share, biggest from twelve o'clock - with your #1
// subject in the middle, then minutes, stories and day streak, the longest
// streak and since when minutes count, and a bar per category. Tapping a
// colour on the ring, or a category's bar, opens that category in place
// (L2): the other arcs fade, the middle shows its share, chips switch
// between categories, a card lists its subjects, and the middle or "All
// categories" closes it. **Rankings** (R2, `psRankingsHTML`): where you
// stand on FAM and among the people you follow, a rank with a dot on a line
// for each category, and whose taste is closest to yours (that card opens
// them). Everything is `GET /api/profile/stats` (your own only); nothing is
// drawn that the server did not count (`op-profile-hub`).

/// The two tabs, Week / Month / All time, and the page under them
/// (`drawProfileStats`). State lives on `YouModel`, so it survives redraws
/// and goes with the account at sign-out.
struct ProfileStatsSection: View {
    @EnvironmentObject private var you: YouModel

    var body: some View {
        VStack(spacing: 0) {
            tabs
            VStack(spacing: 0) {
                StatsPeriodPicker()
                page
            }
            .padding(.top, 14)
            .padding(.bottom, 8)
        }
        // `drawProfileStats` reads the shown period whenever the page is
        // drawn: held answers older than a minute are read again, a failed
        // one after ten seconds (`YouModel.refreshStats`). Unstructured, so
        // leaving the tab never cancels a read into a failure.
        .onAppear { Task { await you.refreshStats() } }
        .onChange(of: you.statsPeriod) { _, _ in Task { await you.refreshStats() } }
        .onChange(of: you.statsTab) { _, _ in Task { await you.refreshStats() } }
    }

    // MARK: Listening | Rankings

    /// The hub's tab bar as it was for Vibes | Playlists: Geist Mono
    /// labels, a hairline, and one copper underline sliding to the tab
    /// (§645 `shelf-switch` A, 250 ms; Reduce Motion: it jumps).
    private var tabs: some View {
        HStack(spacing: 0) {
            tabButton("Listening", 0)
            tabButton("Rankings", 1)
        }
        .overlay(alignment: .bottom) { Rectangle().fill(FAMColor.border).frame(height: 1) }
        .overlay(alignment: .bottom) { SlidingRule(count: 2, index: you.statsTab, duration: 0.25) }
        .padding(.top, 20)
    }

    private func tabButton(_ title: String, _ which: Int) -> some View {
        let on = you.statsTab == which
        return Button { you.statsTab = which } label: {
            Text(title)
                .monoLabel(10.5, color: on ? FAMColor.text : FAMColor.textFaint, tracking: 1.89)
                .frame(maxWidth: .infinity)
                .frame(minHeight: 34)
                .contentShape(Rectangle())
        }
        .buttonStyle(.press)
        .accessibilityAddTraits(on ? .isSelected : [])
    }

    // MARK: The page

    @ViewBuilder private var page: some View {
        if let d = you.stats[you.statsPeriod] {
            if !d.account {
                SocialNote(text: "Sign up to keep your listening and see your stats here.")
            } else if you.statsTab == 0 {
                // The page nudges out the way the tab moved and the other
                // slides in, as the grid did (`tabSwap`).
                VStack(spacing: 0) {
                    if let l = d.listening { StatsListeningPage(l: l) }
                }
                .transition(.tabSwap(forward: you.statsTab == 1))
            } else {
                VStack(spacing: 0) {
                    if let r = d.rankings { StatsRankingsPage(r: r) }
                }
                .transition(.tabSwap(forward: you.statsTab == 1))
            }
        } else if you.statsFailed.contains(you.statsPeriod) {
            Button { Task { await you.retryStats() } } label: {
                SocialNote(text: "Your stats could not be loaded. Tap to try again.")
                    .contentShape(Rectangle())
            }
            .buttonStyle(.press)
        } else {
            SocialNote(text: "Loading\u{2026}")
        }
    }
}

// MARK: - Week / Month / All time (`psPeriodHTML`)

private struct StatsPeriodPicker: View {
    @EnvironmentObject private var you: YouModel

    private static let periods = ["week", "month", "all"]

    private static func word(_ period: String) -> String {
        switch period {
        case "week": return "Week"
        case "all": return "All time"
        default: return "Month"
        }
    }

    var body: some View {
        HStack(spacing: 0) {
            ForEach(Self.periods, id: \.self) { period in
                segment(period, Self.word(period))
            }
        }
        .padding(3)
        .background(FAMColor.surface, in: Capsule())
        .accessibilityElement(children: .contain)
        .accessibilityLabel("Time")
    }

    private func segment(_ id: String, _ word: String) -> some View {
        let on = you.statsPeriod == id
        return Button { you.setStatsPeriod(id) } label: {
            Text(word)
                .font(FAMFont.body(12, on ? .semibold : .regular))
                .foregroundStyle(on ? FAMColor.background : FAMColor.textMuted)
                .multilineTextAlignment(.center)
                .padding(.horizontal, 4)
                .frame(maxWidth: .infinity)
                // A floor, never a height (`large-text`).
                .frame(minHeight: 30)
                .background {
                    if on { Capsule().fill(FAMColor.text) }
                }
                .contentShape(Capsule())
        }
        .buttonStyle(.press)
        .accessibilityAddTraits(on ? .isSelected : [])
    }
}

// MARK: - Colours (`PS_COLOURS`, `psColour`)

/// One colour per heading, the same on the ring, the bars and the ranks;
/// anything else takes one of three by its place.
enum StatsColour {
    static let named: [String: UInt32] = [
        "sports": 0xD9A441, "world": 0xE2694F, "science": 0x6FA287, "money": 0x8C7FD0,
        "tech": 0x4F8FCB, "business": 0xB5774A, "health": 0xD46A9B, "culture": 0x9C8F5E,
    ]
    static let spare: [UInt32] = [0x8A83A0, 0x6E8FA8, 0xA8846E]

    static func of(_ id: String, _ index: Int) -> Color {
        Color(hex: named[id] ?? spare[abs(index) % spare.count])
    }
}

/// `psNumber` and `psWord` / `plural`.
private func statsNumber(_ n: Int) -> String { n.formatted() }

private func statsWord(_ n: Int, _ one: String, _ many: String) -> String { n == 1 ? one : many }

/// `.ps-card`: the surface, 16 pt corners, 12 / 14 padding, a 4 pt edge
/// in the category's colour on the left (none on the ranks card).
private extension View {
    func statsCard(edge: Color?) -> some View {
        self
            .padding(.vertical, 12)
            .padding(.leading, edge == nil ? 14 : 18)
            .padding(.trailing, 14)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(FAMColor.surface)
            .overlay(alignment: .leading) {
                if let edge { edge.frame(width: 4) }
            }
            .clipShape(RoundedRectangle(cornerRadius: 16, style: .continuous))
            .padding(.top, 10)
    }
}

// MARK: - Listening (L1, L2)

private struct StatsListeningPage: View {
    let l: StatsListening
    @EnvironmentObject private var you: YouModel
    /// `.ps-row-l`'s 96 px and `.ps-row-r`'s 36 px, grown with the text.
    @ScaledMetric(relativeTo: .body) private var labelWidth: CGFloat = 96
    @ScaledMetric(relativeTo: .caption) private var shareWidth: CGFloat = 36
    /// At the accessibility sizes the name takes a line of its own and the
    /// bar and share go under it: side by side they need more than a phone
    /// is wide (`large-text`).
    @Environment(\.dynamicTypeSize) private var typeSize

    var body: some View {
        if l.stories == 0 && l.minutes == 0 {
            SocialNote(text: "Nothing heard in \(l.periodWords) yet. Listen to a story and it shows here.")
        } else {
            filled
        }
    }

    private var pickedIndex: Int? {
        l.categories.firstIndex { $0.id == you.statsCategory }
    }

    private func pick(_ id: String) {
        withAnimation(Motion.anim(.easeOut(duration: 0.2))) { you.pickStatsCategory(id) }
    }

    private var filled: some View {
        let cats = l.categories
        let picked = pickedIndex
        return VStack(spacing: 0) {
            if !cats.isEmpty {
                StatsRing(categories: cats, picked: picked.map { cats[$0].id } ?? "",
                          centre: centre(picked), pick: { pick($0) })
            }
            if let i = picked {
                detail(cats[i], at: i)
            } else {
                overview
            }
        }
    }

    /// The middle of the ring: the opened category's share and name, else
    /// "#1" and your top subject (or your top category).
    private func centre(_ picked: Int?) -> StatsRingCentre {
        let cats = l.categories
        if let i = picked {
            let c = cats[i]
            return StatsRingCentre(top: "\(c.share)%", colour: StatsColour.of(c.id, i), words: c.label,
                                   spoken: "\(c.label), \(c.share) percent. Show all categories")
        }
        let label = l.topSubject?.label ?? cats.first?.label ?? ""
        return StatsRingCentre(top: "#1", colour: FAMColor.copper, words: label,
                               spoken: "Your number one: \(label)")
    }

    // MARK: L1

    private var overview: some View {
        let cats = l.categories
        let most = max(1, cats.first?.share ?? 1)
        return VStack(spacing: 0) {
            HStack(spacing: 7) {
                number(l.minutes, statsWord(l.minutes, "minute", "minutes"), hot: false)
                number(l.stories, statsWord(l.stories, "story", "stories"), hot: false)
                number(l.streak, "day streak", hot: true)
            }
            .fixedSize(horizontal: false, vertical: true)
            .padding(.top, 12)
            Text("Longest streak: \(statsNumber(l.longestStreak)) \(statsWord(l.longestStreak, "day", "days")) \u{00B7} \(minutesNote)")
                .font(FAMFont.body(11))
                .foregroundStyle(FAMColor.textMuted)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity)
                .padding(.top, 8)
            if !cats.isEmpty {
                VStack(spacing: 3) {
                    ForEach(Array(cats.enumerated()), id: \.offset) { i, c in
                        row(c, at: i, most: most)
                    }
                }
                .padding(.top, 12)
            }
        }
    }

    /// `.ps-num`: Bricolage 21 over Geist 11; the streak's is coral.
    private func number(_ n: Int, _ word: String, hot: Bool) -> some View {
        VStack(spacing: 1) {
            Text(statsNumber(n))
                .font(FAMFont.heading(21, .semibold))
                .lineLimit(1)
                .minimumScaleFactor(0.6)
            Text(word)
                .font(FAMFont.body(11))
                .opacity(hot ? 0.8 : 1)
                .foregroundStyle(hot ? FAMColor.ink : FAMColor.textMuted)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
        }
        .foregroundStyle(hot ? FAMColor.ink : FAMColor.text)
        .padding(.vertical, 9)
        .padding(.horizontal, 6)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(hot ? FAMColor.coral : FAMColor.surface, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
        .accessibilityElement(children: .combine)
    }

    /// "Listening time counted since Dec 1", or before anything was
    /// measured, "counts from your next story" - never a guessed minute.
    private var minutesNote: String {
        guard let since = l.minutesSince else { return "Listening time counts from your next story" }
        let day = Date(timeIntervalSince1970: since).formatted(.dateTime.month(.abbreviated).day())
        return "Listening time counted since " + day
    }

    private func rowBar(_ colour: Color, _ fraction: Double) -> some View {
        GeometryReader { geo in
            ZStack(alignment: .leading) {
                Capsule().fill(FAMColor.surface)
                Capsule().fill(colour).frame(width: geo.size.width * CGFloat(fraction))
            }
        }
        .frame(height: 8)
    }

    private func rowShare(_ c: StatsCategory) -> some View {
        Text("\(c.share)%")
            .font(FAMFont.mono(11))
            .foregroundStyle(FAMColor.textMuted)
            .lineLimit(1)
    }

    /// `.ps-row`: the dot, the name, the bar as long as its share against
    /// the biggest, the share. A tap opens the category (L2).
    private func row(_ c: StatsCategory, at i: Int, most: Int) -> some View {
        let colour = StatsColour.of(c.id, i)
        let fraction = max(0.04, min(1, Double(c.share) / Double(most)))
        return Button { pick(c.id) } label: {
            Group {
                if typeSize.isAccessibilitySize {
                    VStack(alignment: .leading, spacing: 6) {
                        HStack(spacing: 9) {
                            Circle().fill(colour).frame(width: 10, height: 10)
                            Text(c.label)
                                .font(FAMFont.body(13))
                                .foregroundStyle(FAMColor.text)
                                .fixedSize(horizontal: false, vertical: true)
                                .frame(maxWidth: .infinity, alignment: .leading)
                        }
                        HStack(spacing: 9) {
                            rowBar(colour, fraction)
                            rowShare(c)
                        }
                    }
                } else {
                    HStack(spacing: 9) {
                        Circle().fill(colour).frame(width: 10, height: 10)
                        Text(c.label)
                            .font(FAMFont.body(13))
                            .foregroundStyle(FAMColor.text)
                            .lineLimit(1)
                            .truncationMode(.tail)
                            .frame(width: labelWidth, alignment: .leading)
                        rowBar(colour, fraction)
                        rowShare(c)
                            .frame(width: shareWidth, alignment: .trailing)
                    }
                }
            }
            .padding(.vertical, 6)
            .padding(.horizontal, 2)
            .contentShape(Rectangle())
        }
        .buttonStyle(.press)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(c.label), \(c.share) percent")
        .accessibilityAddTraits(.isButton)
    }

    // MARK: L2

    private func detail(_ pc: StatsCategory, at index: Int) -> some View {
        let cats = l.categories
        let colour = StatsColour.of(pc.id, index)
        return VStack(spacing: 0) {
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 6) {
                    ForEach(Array(cats.enumerated()), id: \.offset) { i, c in
                        chip(c, at: i, on: c.id == pc.id)
                    }
                }
                .padding(.horizontal, 1)
                .padding(.vertical, 1)
            }
            .padding(.top, 10)
            VStack(alignment: .leading, spacing: 0) {
                ViewThatFits(in: .horizontal) {
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        cardCount(pc)
                        Spacer(minLength: 8)
                        cardLabel(pc)
                    }
                    VStack(alignment: .leading, spacing: 2) {
                        cardCount(pc)
                        cardLabel(pc)
                    }
                }
                .padding(.bottom, 4)
                if pc.subjects.isEmpty {
                    Text("No single subject stands out yet")
                        .font(FAMFont.body(13))
                        .foregroundStyle(FAMColor.textMuted)
                        .fixedSize(horizontal: false, vertical: true)
                        .padding(.vertical, 3)
                } else {
                    ForEach(Array(pc.subjects.enumerated()), id: \.offset) { _, s in
                        HStack(alignment: .firstTextBaseline, spacing: 8) {
                            Text(s.label)
                                .font(FAMFont.body(13))
                                .foregroundStyle(FAMColor.text)
                                .fixedSize(horizontal: false, vertical: true)
                            Spacer(minLength: 8)
                            Text(statsNumber(s.stories))
                                .font(FAMFont.mono(12))
                                .foregroundStyle(FAMColor.textMuted)
                        }
                        .padding(.vertical, 3)
                        .accessibilityElement(children: .combine)
                    }
                }
                Button { pick("") } label: {
                    Text("All categories")
                        .font(FAMFont.body(12))
                        .foregroundStyle(FAMColor.copper)
                        .padding(.top, 6)
                        .frame(minHeight: 28, alignment: .bottom)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.press)
            }
            .statsCard(edge: colour)
            strip
        }
    }

    private func cardCount(_ c: StatsCategory) -> some View {
        Text("\(statsNumber(c.stories)) \(statsWord(c.stories, "story", "stories"))")
            .font(FAMFont.heading(16, .semibold))
            .foregroundStyle(FAMColor.text)
            .fixedSize(horizontal: false, vertical: true)
    }

    private func cardLabel(_ c: StatsCategory) -> some View {
        Text(c.label)
            .font(FAMFont.body(11))
            .foregroundStyle(FAMColor.textMuted)
            .fixedSize(horizontal: false, vertical: true)
    }

    /// `.ps-chip`: outlined; the opened one filled with its colour.
    private func chip(_ c: StatsCategory, at i: Int, on: Bool) -> some View {
        Button { pick(c.id) } label: {
            Text(c.label)
                .font(FAMFont.body(12, on ? .semibold : .regular))
                .foregroundStyle(on ? FAMColor.ink : FAMColor.text)
                .lineLimit(1)
                .padding(.horizontal, 12)
                .frame(minHeight: 28)
                .background {
                    if on {
                        Capsule().fill(StatsColour.of(c.id, i))
                    } else {
                        Capsule().strokeBorder(FAMColor.borderStrong, lineWidth: 1)
                    }
                }
                .contentShape(Capsule())
        }
        .buttonStyle(.press)
        .accessibilityAddTraits(on ? .isSelected : [])
    }

    /// `.ps-strip`: "12 min · 7 stories · 3-day streak".
    private var strip: some View {
        // Built a part at a time, so the type checker never sees one long sum.
        var words: Text = Text(statsNumber(l.minutes)).bold().foregroundColor(FAMColor.text)
        words = words + Text(" min \u{00B7} ")
        words = words + Text(statsNumber(l.stories)).bold().foregroundColor(FAMColor.text)
        words = words + Text(" " + statsWord(l.stories, "story", "stories") + " \u{00B7} ")
        words = words + Text(statsNumber(l.streak)).bold().foregroundColor(FAMColor.text)
        words = words + Text("-day streak")
        return words
            .font(FAMFont.body(12))
            .foregroundColor(FAMColor.textMuted)
            .multilineTextAlignment(.center)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity)
            .padding(.top, 10)
    }
}

// MARK: - The ring (`psRingHTML`)

/// What the middle of the ring says, and what VoiceOver says for it.
struct StatsRingCentre {
    let top: String
    let colour: Color
    let words: String
    let spoken: String
}

/// `PS_BARS` bars round a circle in a 440-unit box (the web's viewBox),
/// each category given bars in proportion to its stories (at least one),
/// biggest from twelve o'clock; under each arc, an invisible wedge takes
/// the tap. The middle closes an opened category.
private struct StatsRing: View {
    let categories: [StatsCategory]
    let picked: String
    let centre: StatsRingCentre
    let pick: (String) -> Void

    static let bars = 60
    /// The web's 200 px ring and 92 px middle: a picture, fixed as there;
    /// the middle's words shrink rather than spill.
    private static let size: CGFloat = 200
    private static let middle: CGFloat = 92

    /// `psRingHTML`'s counts: rounded shares, at least one each, then the
    /// biggest trimmed (first of equals) or the first topped up to sixty.
    static func counts(_ cats: [StatsCategory]) -> [Int] {
        let total = max(1, cats.reduce(0) { $0 + $1.stories })
        var counts = cats.map { max(1, Int((Double(bars * $0.stories) / Double(total)).rounded())) }
        var sum = counts.reduce(0, +)
        while sum > bars, let big = counts.indices.max(by: { counts[$0] < counts[$1] }), counts[big] > 0 {
            counts[big] -= 1
            sum -= 1
        }
        while sum < bars && !counts.isEmpty {
            counts[0] += 1
            sum += 1
        }
        return counts
    }

    var body: some View {
        let counts = Self.counts(categories)
        let starts = counts.indices.map { i in counts[..<i].reduce(0, +) }
        let step = 360.0 / Double(Self.bars)
        return ZStack {
            ForEach(Array(categories.enumerated()), id: \.offset) { i, c in
                let first = starts[i]
                let count = counts[i]
                StatsBars(first: first, count: count)
                    .stroke(StatsColour.of(c.id, i),
                            style: StrokeStyle(lineWidth: 9 * Self.size / 440, lineCap: .round))
                    .opacity(!picked.isEmpty && picked != c.id ? 0.22 : 1)
                    .contentShape(StatsWedge(from: Double(first) * step - step / 2,
                                             to: Double(first + count) * step - step / 2))
                    .onTapGesture { pick(c.id) }
                    .accessibilityElement()
                    .accessibilityLabel("\(c.label), \(c.share) percent")
                    .accessibilityAddTraits(.isButton)
                    .accessibilityAction { pick(c.id) }
            }
            Button { pick("") } label: {
                VStack(spacing: 2) {
                    Text(centre.top)
                        .font(FAMFont.mono(11))
                        .foregroundStyle(centre.colour)
                        .lineLimit(1)
                    Text(centre.words)
                        .font(FAMFont.heading(15, .semibold))
                        .foregroundStyle(FAMColor.text)
                        .multilineTextAlignment(.center)
                        .lineLimit(2)
                        .minimumScaleFactor(0.5)
                }
                .padding(.horizontal, 6)
                .frame(width: Self.middle, height: Self.middle)
                .background(Circle().fill(FAMColor.surface))
                .contentShape(Circle())
            }
            .buttonStyle(.press)
            .accessibilityLabel(centre.spoken)
        }
        .frame(width: Self.size, height: Self.size)
        .frame(maxWidth: .infinity)
        .padding(.top, 16)
        .padding(.bottom, 6)
    }
}

/// A point `radius` from `centre`, `angle` radians clockwise from twelve.
private func statsPoint(_ centre: CGPoint, _ radius: CGFloat, _ angle: Double) -> CGPoint {
    CGPoint(x: centre.x + radius * CGFloat(sin(angle)), y: centre.y - radius * CGFloat(cos(angle)))
}

/// One arc's bars: bar `i` points out from radius 118 at `i` × 6°, as long
/// as `psBarLength(i)` - fixed, so a redraw is still.
private struct StatsBars: Shape {
    let first: Int
    let count: Int

    func path(in rect: CGRect) -> Path {
        let unit = min(rect.width, rect.height) / 440
        let mid = CGPoint(x: rect.midX, y: rect.midY)
        var path = Path()
        guard count > 0 else { return path }
        for i in first..<(first + count) {
            let angle = Double(i) * 6 * Double.pi / 180
            let length = CGFloat(34 + ((i * 37) % 13) * 6)
            path.move(to: statsPoint(mid, 118 * unit, angle))
            path.addLine(to: statsPoint(mid, (118 + length) * unit, angle))
        }
        return path
    }
}

/// `psWedge`: the ring between radius 100 and 210 from `from` to `to`
/// degrees, the tap area of one arc.
private struct StatsWedge: Shape {
    let from: Double
    let to: Double

    func path(in rect: CGRect) -> Path {
        let unit = min(rect.width, rect.height) / 440
        let mid = CGPoint(x: rect.midX, y: rect.midY)
        let steps = max(2, Int((to - from) / 3) + 1)
        var path = Path()
        for k in 0...steps {
            let a = (from + (to - from) * Double(k) / Double(steps)) * Double.pi / 180
            let p = statsPoint(mid, 210 * unit, a)
            if k == 0 { path.move(to: p) } else { path.addLine(to: p) }
        }
        for k in stride(from: steps, through: 0, by: -1) {
            let a = (from + (to - from) * Double(k) / Double(steps)) * Double.pi / 180
            path.addLine(to: statsPoint(mid, 100 * unit, a))
        }
        path.closeSubpath()
        return path
    }
}

// MARK: - Rankings (R2, `psRankingsHTML`)

private struct StatsRankingsPage: View {
    let r: StatsRankings
    @EnvironmentObject private var social: SocialModel

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            head
            followsLine
            if !r.categories.isEmpty {
                VStack(alignment: .leading, spacing: 12) {
                    ForEach(Array(r.categories.enumerated()), id: \.offset) { i, c in
                        categoryRank(c, at: i)
                    }
                }
                .statsCard(edge: nil)
            }
            match
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    /// "Top 12%" over "of everyone listening on FAM · the last 30 days";
    /// with nothing heard, how to be ranked; with too few, says so.
    @ViewBuilder private var head: some View {
        Group {
            if let top = r.fam?.top {
                ViewThatFits(in: .horizontal) {
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        bigTop(top)
                        famWords
                    }
                    VStack(alignment: .leading, spacing: 2) {
                        bigTop(top)
                        famWords
                    }
                }
            } else if r.stories == 0 {
                muted("Hear a story in \(r.periodWords) and you are ranked here.")
            } else {
                muted("Not enough listeners in \(r.periodWords) to rank yet.")
            }
        }
        .padding(.top, 14)
    }

    private func bigTop(_ top: Int) -> some View {
        Text("Top \(top)%")
            .font(FAMFont.heading(26, .bold))
            .foregroundStyle(FAMColor.copper)
            .fixedSize(horizontal: false, vertical: true)
    }

    private var famWords: some View {
        muted("of everyone listening on FAM \u{00B7} \(r.periodWords)")
    }

    private func muted(_ words: String) -> some View {
        Text(words)
            .font(FAMFont.body(12))
            .foregroundStyle(FAMColor.textMuted)
            .fixedSize(horizontal: false, vertical: true)
    }

    /// "Top 20% of the 6 people you follow" (`r.follows && r.follows.top`);
    /// nothing otherwise, as on the web.
    @ViewBuilder private var followsLine: some View {
        if let top = r.follows?.top {
            let people = statsWord(r.followCount, "person", "people")
            muted("Top \(top)% of the \(r.followCount) \(people) you follow")
                .padding(.top, 6)
        }
    }

    /// The category's name in its colour, "Top N%" or "Too few to rank",
    /// and the dot on a line from least to most listening (the words say
    /// it, so the dot never has to).
    private func categoryRank(_ c: StatsCategoryRank, at i: Int) -> some View {
        let words = c.top.map { "Top \($0)%" } ?? "Too few to rank"
        return VStack(alignment: .leading, spacing: 7) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(c.label)
                    .font(FAMFont.body(13, .semibold))
                    .foregroundStyle(StatsColour.of(c.id, i))
                    .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 8)
                Text(words)
                    .font(FAMFont.mono(12))
                    .foregroundStyle(FAMColor.copper)
                    .multilineTextAlignment(.trailing)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if let top = c.top { StatsTrack(top: top) }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(c.label), \(words)")
    }

    /// The closest taste among the people you follow, opening them; the
    /// next two named under it. Following nobody: a card opening Find
    /// friends.
    @ViewBuilder private var match: some View {
        if let m = r.matches.first {
            Button {
                social.openPerson(handle: m.handle, name: m.name, avatar: m.avatar)
            } label: {
                HStack(spacing: 12) {
                    Face(name: m.name, handle: m.handle, avatar: m.avatar, size: 40, initialsSize: 14)
                    VStack(alignment: .leading, spacing: 2) {
                        Text("\(Self.firstName(m)) \u{00B7} \(m.match)% match")
                            .font(FAMFont.heading(15, .semibold))
                            .foregroundStyle(FAMColor.text)
                            .fixedSize(horizontal: false, vertical: true)
                        muted("Closest taste among the people you follow")
                    }
                    Spacer(minLength: 0)
                }
                .statsCard(edge: FAMColor.sage)
                .contentShape(Rectangle())
            }
            .buttonStyle(.press)
            if r.matches.count > 1 {
                muted("Then " + r.matches.dropFirst().map { "\(Self.firstName($0)) \($0.match)%" }
                    .joined(separator: " \u{00B7} "))
                    .padding(.top, 6)
            }
        } else if r.followCount == 0 {
            Button { social.open(.friends) } label: {
                VStack(alignment: .leading, spacing: 2) {
                    Text("Whose taste is closest to yours?")
                        .font(FAMFont.heading(15, .semibold))
                        .foregroundStyle(FAMColor.text)
                        .fixedSize(horizontal: false, vertical: true)
                    muted("Follow people to see your match with each.")
                }
                .statsCard(edge: FAMColor.sage)
                .contentShape(Rectangle())
            }
            .buttonStyle(.press)
        }
    }

    /// `firstName`: the first word of the name, else the handle.
    static func firstName(_ m: StatsMatch) -> String {
        let n = m.name.isEmpty ? m.handle : m.name
        return n.split(separator: " ").first.map(String.init) ?? n
    }
}

/// `.ps-track`: a 6 pt line from the second surface to copper, and a 16 pt
/// paper dot ringed in the page's colour at (100 - top)% along it.
private struct StatsTrack: View {
    let top: Int

    var body: some View {
        GeometryReader { geo in
            let x = geo.size.width * CGFloat(100 - min(100, max(0, top))) / 100
            ZStack(alignment: .leading) {
                Capsule()
                    .fill(LinearGradient(colors: [FAMColor.surface2, FAMColor.copper],
                                         startPoint: .leading, endPoint: .trailing))
                    .frame(height: 6)
                Circle()
                    .fill(FAMColor.paper)
                    .overlay(Circle().strokeBorder(FAMColor.background, lineWidth: 3))
                    .frame(width: 16, height: 16)
                    .offset(x: x - 8)
            }
            .frame(width: geo.size.width, height: 16, alignment: .leading)
        }
        .frame(height: 16)
        .accessibilityHidden(true)
    }
}
