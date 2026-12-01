import SwiftUI

// Score cards and price cards (§720), and Explore's live rails (§726),
// after the web piece for piece: `scoreCardHTML`, `quoteCardHTML`,
// `teamBadge`, `scoreStart` (`.team-game`, `.sc-*`, `.qt-*`) and
// `loadLiveRails`, `liveCardHTML`, `liveFootHTML`, `tapRailPlus`,
// `followFromRail`, `shortTeam` (`.lr-*`). The cards are drawn by the
// DailyFAM strip (`TeamStrip`, Views/FollowParts.swift) and by Explore's
// rails alike. Every figure is the server's; nothing here makes one up.

/// The words the cards say, worked out as the web works them out.
enum LiveCardText {
    /// A card grows with the text, never past this (`large-text`): at the
    /// largest sizes 188 x the scale is wider than the phone.
    static let most: CGFloat = 300

    /// `teamBadge`: the first letters of a team's last two words
    /// ("Kansas City Chiefs" -> "CC").
    static func badge(_ name: String) -> String {
        let words = name.split(whereSeparator: { $0 == " " || $0 == "\t" || $0 == "\n" })
        return words.suffix(2).compactMap { word in word.first.map { String($0) } }.joined().uppercased()
    }

    /// `scoreStart`: "20:15" UTC today on this phone's clock - "Today
    /// 3:15 PM", or the weekday when this phone's day is another. Anything
    /// else is "Today", never a made-up time.
    static func start(_ utc: String) -> String {
        let parts = utc.split(separator: ":")
        guard utc.count == 5, parts.count == 2,
              let hour = Int(parts[0]), let minute = Int(parts[1]) else { return "Today" }
        var utcCalendar = Calendar(identifier: .gregorian)
        utcCalendar.timeZone = TimeZone(secondsFromGMT: 0) ?? .current
        let now = Date()
        var day = utcCalendar.dateComponents([.year, .month, .day], from: now)
        day.hour = hour
        day.minute = minute
        guard let at = utcCalendar.date(from: day) else { return "Today" }
        let label = Calendar.current.isDate(at, inSameDayAs: now)
            ? "Today" : at.formatted(.dateTime.weekday(.abbreviated))
        return label + " " + at.formatted(date: .omitted, time: .shortened)
    }

    /// `shortTeam`: "Kansas City Chiefs" -> "Chiefs", "Boston Red Sox" ->
    /// "Red Sox" - the two names a game's + offers in its place.
    static func shortTeam(_ name: String) -> String {
        let words = name.split(separator: " ").map(String.init)
        let pairs: Set<String> = ["red", "white", "blue", "maple", "golden", "trail", "black", "sporting"]
        if words.count > 2, pairs.contains(words[words.count - 2].lowercased()) {
            return words.suffix(2).joined(separator: " ")
        }
        return words.last ?? ""
    }

    /// A price as the web prints it (`Number(q.price).toFixed(2)`).
    static func twoPlaces(_ value: Double) -> String {
        String(format: "%.2f", value)
    }

    /// "At close", or the time the price was read on this phone's clock.
    static func asOf(_ quote: StockQuote) -> String {
        guard quote.open else { return "At close" }
        guard quote.asOf > 0 else { return "" }
        return Date(timeIntervalSince1970: quote.asOf).formatted(date: .omitted, time: .shortened)
    }
}

/// The colours the cards add to the theme: the Live mark (`#b3261e`) and
/// a move up or down (`.qt-up` `#2e9e5b`, `.qt-down` `#d0453b`), the same
/// in both themes as on the web.
enum LiveCardColor {
    static let live = Color(hex: 0xB3261E)
    static let up = Color(hex: 0x2E9E5B)
    static let down = Color(hex: 0xD0453B)
}

/// `.sc-top`: two things at either end of the card's first line, Geist
/// Mono 10 in the muted ink, at least 18 tall.
private struct LiveCardTop<Trailing: View>: View {
    let lead: String
    @ViewBuilder let trailing: Trailing

    var body: some View {
        HStack(spacing: 6) {
            Text(lead)
                .font(FAMFont.mono(10))
                .foregroundStyle(FAMColor.textMuted)
                .lineLimit(1)
                .truncationMode(.tail)
            Spacer(minLength: 0)
            trailing
        }
        .frame(minHeight: 18)
    }
}

/// A game's card (`scoreCardHTML`): where it stands - the clock and a red
/// Live, Final, or the start on this phone's clock - then the away side
/// above the home side, each a badge, a name and, once there is one, a
/// score; the side behind at the final whistle dimmed. A tile with no
/// card draws its title and line (the strip before §720).
struct ScoreCardFace: View {
    let game: Tile

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            if let card = game.card {
                top(card)
                side(card.away, mine: card.awayScore, theirs: card.homeScore, card: card)
                side(card.home, mine: card.homeScore, theirs: card.awayScore, card: card)
            } else {
                Text(game.title)
                    .font(FAMFont.body(12.5, .semibold))
                    .foregroundStyle(FAMColor.text)
                    .multilineTextAlignment(.leading)
                    .fixedSize(horizontal: false, vertical: true)
                if !game.liveLine.isEmpty {
                    Text(game.liveLine)
                        .font(FAMFont.mono(10.5))
                        .foregroundStyle(FAMColor.copper)
                        .multilineTextAlignment(.leading)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    @ViewBuilder
    private func top(_ card: ScoreCard) -> some View {
        switch card.state {
        case "live":
            LiveCardTop(lead: card.detail) {
                // `.sc-live`: Geist 10 bold, white on red, radius 6.
                Text("Live")
                    .font(FAMFont.body(10, .bold))
                    .foregroundStyle(Color.white)
                    .padding(.horizontal, 7)
                    .padding(.vertical, 2)
                    .background(LiveCardColor.live, in: RoundedRectangle(cornerRadius: 6))
                    .fixedSize()
            }
        case "final":
            LiveCardTop(lead: "Final") { EmptyView() }
        default:
            LiveCardTop(lead: LiveCardText.start(card.startsUtc)) { EmptyView() }
        }
    }

    /// `.sc-side`: badge 22, the name on one line, the score in Geist Mono
    /// 14 semibold; `is-behind` in the muted ink.
    private func side(_ name: String, mine: Int?, theirs: Int?, card: ScoreCard) -> some View {
        let behind = card.scored && card.state == "final" && (mine ?? 0) < (theirs ?? 0)
        let ink = behind ? FAMColor.textMuted : FAMColor.text
        let shown = name.isEmpty ? game.title : name
        return HStack(spacing: 8) {
            Text(LiveCardText.badge(shown))
                .font(FAMFont.mono(8.5, bold: true))
                .foregroundStyle(FAMColor.textMuted)
                .lineLimit(1)
                .minimumScaleFactor(0.7)
                .frame(width: 22, height: 22)
                .background(FAMColor.text.opacity(0.08), in: Circle())
                .accessibilityHidden(true)
            Text(shown)
                .font(FAMFont.body(12.5))
                .foregroundStyle(ink)
                .lineLimit(1)
                .truncationMode(.tail)
                .frame(maxWidth: .infinity, alignment: .leading)
            if card.scored, let score = mine {
                Text(String(score))
                    .font(FAMFont.mono(14, bold: true))
                    .foregroundStyle(ink)
                    .fixedSize()
            }
        }
    }
}

/// A price's card (`quoteCardHTML`): the symbol and when it was read (or
/// "At close"), the company, then the price and the day's move - a green
/// ▲ or a red ▼ with the size of it in percent.
struct QuoteCardFace: View {
    let quote: StockQuote

    private var up: Bool { quote.change >= 0 }

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            LiveCardTop(lead: quote.symbol) {
                Text(LiveCardText.asOf(quote))
                    .font(FAMFont.mono(10))
                    .foregroundStyle(FAMColor.textMuted)
                    .lineLimit(1)
            }
            // `.qt-name`: Geist 12.5 semibold, one line.
            Text(quote.name)
                .font(FAMFont.body(12.5, .semibold))
                .foregroundStyle(FAMColor.text)
                .lineLimit(1)
                .truncationMode(.tail)
            // `.qt-price`: the price in Geist Mono 16, the move in 11.
            ViewThatFits(in: .horizontal) {
                HStack(alignment: .firstTextBaseline, spacing: 8) { price; move }
                VStack(alignment: .leading, spacing: 2) { price; move }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(spoken)
    }

    private var price: some View {
        Text(LiveCardText.twoPlaces(quote.price))
            .font(FAMFont.mono(16, bold: true))
            .foregroundStyle(FAMColor.text)
            .fixedSize()
    }

    private var move: some View {
        Text((up ? "\u{25B2} " : "\u{25BC} ") + LiveCardText.twoPlaces(abs(quote.change)) + "%")
            .font(FAMFont.mono(11, bold: true))
            .foregroundStyle(up ? LiveCardColor.up : LiveCardColor.down)
            .fixedSize()
    }

    /// What VoiceOver says for the card: the arrows mean nothing read aloud.
    private var spoken: String {
        let way = up ? "up" : "down"
        return "\(quote.name), \(quote.symbol), \(LiveCardText.twoPlaces(quote.price)), \(way) \(LiveCardText.twoPlaces(abs(quote.change))) percent"
    }
}

/// `.team-game`'s box: 188 wide (grown with the phone's text size), 86 tall
/// at least (a floor), padding 10 12, radius 14, on the surface with a
/// hairline. `bare` is the box inside an Explore card, which draws its own.
struct LiveCardBox<Content: View>: View {
    var bare = false
    @ViewBuilder let content: Content
    @ScaledMetric(relativeTo: .body) private var width: CGFloat = 188

    var body: some View {
        content
            .padding(.horizontal, 12)
            .padding(.vertical, 10)
            .frame(width: bare ? nil : min(width, LiveCardText.most), alignment: .topLeading)
            .frame(minHeight: 86, alignment: .topLeading)
            .background {
                if !bare {
                    RoundedRectangle(cornerRadius: 14).fill(FAMColor.surface)
                }
            }
            .overlay {
                if !bare {
                    RoundedRectangle(cornerRadius: 14).stroke(FAMColor.border)
                }
            }
            .contentShape(RoundedRectangle(cornerRadius: 14))
    }
}

// MARK: - Explore's live rails (§726)

/// The top of Explore (`#liveRails`, §726, the owner 12.1: "build B, but
/// take away the big yellow plus in the top right"; "sports on a rail
/// above markets"): Sports, then Markets, each a sideways row of the same
/// cards as DailyFAM's strip - the listener's own filled, popular ones
/// outlined with a foot line saying why and a + of their own. Asked again
/// on every arrival on the tab (`exploreAsk`); a rail that holds nothing is
/// not drawn, and a read that fails keeps what was last drawn (an old
/// report is withheld by the server, never by a blank here). There is no +
/// for a rail as a whole.
struct ExploreLiveRails: View {
    @EnvironmentObject private var model: AppModel
    @EnvironmentObject private var mixes: MixesModel
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    @State private var page: ExploreLivePage?
    /// The card whose + is asking which of a game's two teams
    /// (`livePicking`); "" when none.
    @State private var picking = ""

    private var sports: [ExploreLiveItem<Tile>] {
        (page?.sports ?? []).filter { !$0.body.title.isEmpty }
    }

    private var markets: [ExploreLiveItem<StockQuote>] {
        (page?.markets ?? []).filter { !$0.body.symbol.isEmpty }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            // Always something to hang the ask on, so an empty answer is
            // asked again on the next arrival.
            Color.clear.frame(height: 0)
            if !sports.isEmpty {
                rail("Sports") {
                    ForEach(Array(sports.enumerated()), id: \.offset) { i, item in
                        card(item.body.id, popular: item.popular, why: item.why,
                             follow: item.follow, key: "s\(i)", play: { model.play(item.body) }) {
                            ScoreCardFace(game: item.body)
                        }
                    }
                }
            }
            if !markets.isEmpty {
                rail("Markets") {
                    ForEach(Array(markets.enumerated()), id: \.offset) { i, item in
                        card(item.body.id, popular: item.popular, why: item.why,
                             follow: item.follow, key: "m\(i)", play: { model.play(item.body.tile) }) {
                            QuoteCardFace(quote: item.body)
                        }
                    }
                }
                // `rule:tiingo-credit`: credited wherever its data is used.
                Text("Market data powered by Tiingo.")
                    .font(FAMFont.mono(9))
                    .tracking(9 * 0.06)
                    .foregroundStyle(FAMColor.textFaint)
                    .padding(.horizontal, 20)
                    .padding(.top, -4)
            }
        }
        .padding(.top, sports.isEmpty && markets.isEmpty ? 0 : 4)
        .padding(.bottom, sports.isEmpty && markets.isEmpty ? 0 : 14)
        .task(id: mixes.exploreAsk) { await load() }
    }

    private func load() async {
        do {
            let answer = try await model.api.exploreLive()
            if Task.isCancelled { return }
            picking = ""
            page = answer
        } catch {
            // Kept as it was: see the type's note.
        }
    }

    /// `.lr-rail`: the heading (Bricolage 16 semibold), then the row,
    /// stretched to its tallest card, running to the screen's edge.
    private func rail<Cards: View>(_ title: String, @ViewBuilder cards: () -> Cards) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            Text(title)
                .font(FAMFont.heading(16, .semibold))
                .foregroundStyle(FAMColor.text)
                .accessibilityAddTraits(.isHeader)
                .padding(.horizontal, 20)
                .padding(.bottom, 8)
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(alignment: .top, spacing: 9) { cards() }
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.horizontal, 18)
                    .padding(.bottom, 2)
            }
        }
        .padding(.bottom, 12)
    }

    /// `liveCardHTML`: a card that plays its episode, or - a popular price
    /// nobody follows, with no story held (`id` "") - a still card that
    /// plays nothing; a popular one outlined, with its foot.
    private func card<Face: View>(_ id: String, popular: Bool, why: String, follow: [String],
                                  key: String, play: @escaping () -> Void,
                                  @ViewBuilder face: () -> Face) -> some View {
        let shape = RoundedRectangle(cornerRadius: 14)
        let inner = face()
        return VStack(alignment: .leading, spacing: 0) {
            Group {
                if id.isEmpty {
                    LiveCardBox(bare: true) { inner }
                        .accessibilityElement(children: .combine)
                } else {
                    Button(action: play) {
                        LiveCardBox(bare: true) { inner }
                    }
                    .buttonStyle(.press)
                    .accessibilityElement(children: .combine)
                    .accessibilityHint("Plays the episode")
                }
            }
            .frame(maxHeight: .infinity, alignment: .top)
            if popular {
                foot(key, why: why, follow: follow)
            }
        }
        .modifier(LiveCardWidth())
        .background {
            if !popular { shape.fill(FAMColor.surface) }
        }
        .overlay(shape.stroke(popular ? FAMColor.borderStrong : FAMColor.border))
    }

    /// `liveFootHTML`: the reason, then a copper +; a filled check once
    /// followed; a game's two short team names in place of the + while it
    /// asks which. No + where following would move nothing.
    private func foot(_ key: String, why: String, follow: [String]) -> some View {
        let done = follow.first { model.liveFollowed.contains($0) }
        return HStack(spacing: 6) {
            if picking == key && done == nil {
                HStack(spacing: 6) {
                    ForEach(follow, id: \.self) { name in
                        Button { pick(name) } label: {
                            Text(LiveCardText.shortTeam(name))
                                .font(FAMFont.body(11.5, .semibold))
                                .foregroundStyle(FAMColor.copper)
                                .lineLimit(1)
                                .truncationMode(.tail)
                                .padding(.horizontal, 8)
                                .padding(.vertical, 4)
                                .frame(maxWidth: .infinity, minHeight: 28)
                                .overlay(Capsule().stroke(FAMColor.copper, lineWidth: 1.5))
                        }
                        .buttonStyle(.press)
                        .accessibilityLabel("Follow " + name)
                    }
                }
            } else {
                Text(why.isEmpty ? "Popular" : why)
                    .monoLabel(9.5, tracking: 9.5 * 0.1)
                    .lineLimit(1)
                Spacer(minLength: 0)
                if let name = done {
                    // `.lr-plus.on`: copper, the ink's check.
                    WebIcon(path: Icons.check, size: 14, line: 2.8)
                        .foregroundStyle(FAMColor.ink)
                        .frame(width: 28, height: 28)
                        .background(FAMColor.copper, in: Circle())
                        .accessibilityElement()
                        .accessibilityLabel("Following " + name)
                        .transition(reduceMotion ? .identity : .scale(scale: 0.6).combined(with: .opacity))
                } else if !follow.isEmpty {
                    Button { plus(key, follow: follow) } label: {
                        WebIcon(path: Icons.plus, size: 14, line: 2.6)
                            .foregroundStyle(FAMColor.copper)
                            .frame(width: 28, height: 28)
                            .overlay(Circle().stroke(FAMColor.copper, lineWidth: 1.5))
                            // A larger target round the 28 pt mark, inside
                            // the foot's 40 pt floor.
                            .frame(width: 38, height: 38)
                    }
                    .buttonStyle(.press)
                    .accessibilityLabel("Follow " + follow.joined(separator: " or "))
                }
            }
        }
        .frame(minHeight: 40)
        .padding(.top, 6)
        .padding(.bottom, 8)
        .overlay(alignment: .top) {
            Rectangle().fill(FAMColor.border).frame(height: 1)
        }
        .padding(.horizontal, 12)
        .animation(reduceMotion ? nil : Motion.easeOut(0.18), value: done)
        .animation(reduceMotion ? nil : Motion.easeOut(0.18), value: picking)
    }

    /// `tapRailPlus`: a guest is offered an account; a game asks which
    /// team; anything else follows at once.
    private func plus(_ key: String, follow: [String]) {
        guard page?.signedIn != false, model.listener?.authenticated == true else {
            Task { await model.askForAccount() }
            return
        }
        if follow.count > 1 {
            picking = key
            return
        }
        if let name = follow.first { pick(name) }
    }

    /// `followFromRail`: the check now, the follow after the Undo line.
    private func pick(_ name: String) {
        picking = ""
        model.followFromLiveRail(name)
    }
}

/// `.lr-card`'s width: the strip's 188, grown with the phone's text size.
private struct LiveCardWidth: ViewModifier {
    @ScaledMetric(relativeTo: .body) private var width: CGFloat = 188

    func body(content: Content) -> some View {
        content.frame(width: min(width, LiveCardText.most))
    }
}
