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
    /// A game's card grows to its teams' whole names (12.8.26, the owner:
    /// "The team names should not be cutoff"), never past this; a name
    /// longer still wraps to a second line (`.sc-name`, max-width 340).
    /// The odds in its middle never wrap, so past the standard text sizes
    /// this grows with their lettering (`LiveCardWidth`, §1004).
    static let mostGame: CGFloat = 360

    /// `clockStale` (§913, the owner 12.14.26: "show the period only when
    /// the clock is past 15 minutes"): a score read more than 15 minutes
    /// ago - the sweep's clock - no longer says the time in the game.
    static let clockFresh: TimeInterval = 15 * 60
    static func clockStale(_ asOf: Double, now: Date = Date()) -> Bool {
        asOf > 0 && now.timeIntervalSince1970 - asOf > clockFresh
    }

    /// `teamBadge`: the first letters of a team's first two words
    /// ("Los Angeles Lakers" -> "LA", §757), never its last two.
    static func badge(_ name: String) -> String {
        let words = name.split(whereSeparator: { $0 == " " || $0 == "\t" || $0 == "\n" })
        return words.prefix(2).compactMap { word in word.first.map { String($0) } }.joined().uppercased()
    }

    /// `scoreStart`: "20:15" UTC today on this phone's clock - "Today
    /// 3:15 PM", or the weekday when this phone's day is another. Anything
    /// else is "Today", never a made-up time. `startsAt` is the game's own
    /// start in epoch seconds (§853): a picked league shows the week, so
    /// the day is read from it, never guessed from "HH:MM".
    static func start(_ utc: String, at startsAt: Double? = nil) -> String {
        if let startsAt, startsAt > 0 {
            let at = Date(timeIntervalSince1970: startsAt)
            let label = Calendar.current.isDateInToday(at)
                ? "Today" : at.formatted(.dateTime.weekday(.abbreviated))
            return label + " " + at.formatted(date: .omitted, time: .shortened)
        }
        let parts = utc.split(separator: ":")
        guard utc.count == 5, parts.count == 2,
              let hour = Int(parts[0]), let minute = Int(parts[1]) else { return "Today" }
        var utcCalendar = Calendar(identifier: .gregorian)
        utcCalendar.timeZone = TimeZone(secondsFromGMT: 0) ?? .current
        let now = Date()
        var day = utcCalendar.dateComponents([.year, .month, .day], from: now)
        day.hour = hour
        day.minute = minute
        guard var at = utcCalendar.date(from: day) else { return "Today" }
        // A time more than six hours gone is tomorrow's, in UTC (§739, as
        // `topics._start_at`): a 7:30 PM Pacific tip-off is 03:30 UTC.
        if at < now.addingTimeInterval(-6 * 3600) { at = at.addingTimeInterval(86400) }
        let label = Calendar.current.isDate(at, inSameDayAs: now)
            ? "Today" : at.formatted(.dateTime.weekday(.abbreviated))
        return label + " " + at.formatted(date: .omitted, time: .shortened)
    }

    /// `teamShort`: a side's short name for the card's top line - the
    /// provider's own ("DAL"), else a short name whole, else its nickname.
    static func teamShort(_ name: String, _ abbr: String) -> String {
        if !abbr.isEmpty { return abbr }
        let trimmed = name.trimmingCharacters(in: .whitespaces)
        if trimmed.count <= 12 { return trimmed }
        let nick = shortTeam(trimmed)
        return nick.isEmpty ? trimmed : nick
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

    /// `liveCardSubject`: what the ask before a card plays names (§833) -
    /// a game by its sides' nicknames ("Spurs vs Grizzlies"), else its title.
    static func subject(game: Tile) -> String {
        guard let card = game.card, !card.away.isEmpty, !card.home.isEmpty else { return game.title }
        let away = shortTeam(card.away), home = shortTeam(card.home)
        return (away.isEmpty ? card.away : away) + " vs " + (home.isEmpty ? card.home : home)
    }

    /// A price as the web prints it (`Number(q.price).toFixed(2)`).
    static func twoPlaces(_ value: Double) -> String {
        String(format: "%.2f", value)
    }

    /// "At close", or the time the price was read on this phone's clock.
    static func asOf(_ quote: StockQuote) -> String {
        if !quote.open, quote.closedAt > 0 {
            let on = Date(timeIntervalSince1970: quote.closedAt)
            if !Calendar.current.isDateInToday(on) {
                return on.formatted(.dateTime.weekday(.abbreviated)) + " close"
            }
        }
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

/// A game's card (`scoreCardHTML`): logos with a centre clock since §913
/// (option 4 of six, the owner 12.14.26) - each logo with its short name,
/// the start time or score between them over the day, the live clock
/// ("Q2 10:53") or Final. A tile with no card draws its title and line
/// (the strip before §720).
struct ScoreCardFace: View {
    @EnvironmentObject private var model: AppModel
    let game: Tile

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            if let card = game.card {
                // Logos with a centre clock (§913, the owner 12.14.26: "much
                // thinner", then "Build option 4"; `scoreCardHTML`). Before
                // kickoff each side's moneyline under its name, and under
                // the start time the source then the spread and total ("The
                // moneyline for each team should be under the logo, and in
                // the middle ... the over/under for the game and the
                // spread"). Every card is the priced card's height, no line
                // drawn empty ("remove the empty space on live and final
                // cards"): a card without prices draws its logos and score
                // larger, centred in the same height.
                let big = !priced(card)
                HStack(alignment: .center, spacing: 10) {
                    side(card.away.isEmpty ? game.title : card.away, abbr: card.awayAbbr,
                         logo: card.awayLogo, line: moneyline(card, home: false), big: big)
                    VStack(spacing: 0) {
                        Text(bigLine(card))
                            .font(FAMFont.mono(big ? 22 : 18, bold: true))
                            .monospacedDigit()
                            .foregroundStyle(FAMColor.text)
                            .lineLimit(1)
                            .fixedSize()
                            .frame(minHeight: big ? 26 : 20)
                        if card.state == "live" || card.state == "final" {
                            // Read again each minute, so a clock going stale
                            // (§913) drops its time with no new score.
                            TimelineView(.periodic(from: .now, by: 60)) { _ in
                                Text(smallLine(card))
                                    .font(FAMFont.mono(big ? 11 : 10, bold: true))
                                    .foregroundStyle(card.state == "live" ? FAMColor.coral : FAMColor.textMuted)
                                    .lineLimit(1)
                                    .fixedSize()
                                    .frame(minHeight: 14)
                            }
                        }
                        if !big {
                            Text("POLYMARKET")
                                .font(FAMFont.mono(8))
                                .tracking(0.6)
                                .foregroundStyle(FAMColor.textFaint)
                                .lineLimit(1)
                                .fixedSize()
                                .frame(minHeight: 11)
                            Text(oddsLine(card).isEmpty ? " " : oddsLine(card))
                                .font(FAMFont.mono(10))
                                .monospacedDigit()
                                .foregroundStyle(FAMColor.textMuted)
                                .lineLimit(1)
                                .fixedSize()
                                .frame(minHeight: 12)
                        }
                    }
                    .frame(maxWidth: .infinity)
                    side(card.home.isEmpty ? game.title : card.home, abbr: card.homeAbbr,
                         logo: card.homeLogo, line: moneyline(card, home: true), big: big)
                }
                .frame(minHeight: 44)
                .accessibilityElement(children: .ignore)
                .accessibilityLabel(spoken(card))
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

    /// `.sc-nums`: the score, else a game to come's start time; a live
    /// score too old to stand leaves it blank, never the start time.
    private func bigLine(_ card: ScoreCard) -> String {
        if card.scored, let away = card.awayScore, let home = card.homeScore {
            return "\(away)\u{2013}\(home)"
        }
        guard card.state == "scheduled" else { return " " }
        // The day only when it is not today (the owner 12.14.26: "Take away
        // the 'Today'"): "7:00 PM", "Tue 7:00 PM".
        let start = LiveCardText.start(card.startsUtc, at: card.startsAt)
        guard let space = start.firstIndex(of: " "), start[..<space] == "Today" else { return start }
        return String(start[start.index(after: space)...])
    }

    /// `.sc-clock`: where a live game stands ("Q2 10:53") or "Final".
    private func smallLine(_ card: ScoreCard) -> String {
        if card.state == "live" {
            var said = !card.clock.isEmpty ? card.clock : card.detail
            // The clock only while it is fresh (§913, `cardClock`): a
            // reading past 15 minutes keeps its period and drops the time.
            if LiveCardText.clockStale(game.liveAsOf),
               let time = said.range(of: #"\s*\d{1,2}(?::\d{2}(?:\.\d)?|\.\d)$"#, options: .regularExpression) {
                said.removeSubrange(time)
            }
            return said.isEmpty ? "Live" : said
        }
        return card.state == "final" ? "Final" : ""
    }

    /// `.sc-side`: a team's logo and short name, then its moneyline on a
    /// priced card; larger on a card without prices (`.is-big`).
    private func side(_ name: String, abbr: String, logo: String, line: String, big: Bool) -> some View {
        VStack(spacing: big ? 2 : 0) {
            mark(name, logo: logo, size: big ? 28 : 20)
            Text(LiveCardText.teamShort(name, abbr))
                .font(FAMFont.mono(10))
                .foregroundStyle(FAMColor.textMuted)
                .lineLimit(1)
                .fixedSize()
                .frame(minHeight: 12)
            if !big {
                Text(line.isEmpty ? " " : line)
                    .font(FAMFont.mono(10, bold: true))
                    .monospacedDigit()
                    .foregroundStyle(FAMColor.text)
                    .lineLimit(1)
                    .fixedSize()
                    .frame(minHeight: 12)
            }
        }
        .frame(minWidth: 34)
    }

    /// Polymarket's prices only before kickoff (§747).
    private func odds(_ card: ScoreCard) -> GameOdds? {
        card.state == "scheduled" ? card.odds : nil
    }

    /// `o.home_moneyline` with a typographic minus ("−245"), or "".
    private func moneyline(_ card: ScoreCard, home: Bool) -> String {
        let line = (home ? odds(card)?.homeMoneyline : odds(card)?.awayMoneyline) ?? ""
        return line.hasPrefix("-") ? "\u{2212}" + line.dropFirst() : line
    }

    /// `scoreOddsText`: "BOS −6.5 · O/U 224.5", the spread's side by its
    /// short name when the server says which, else Polymarket's words.
    private func oddsLine(_ card: ScoreCard) -> String {
        guard let o = odds(card) else { return "" }
        var bits: [String] = []
        if let side = o.spreadSide, let points = o.spreadPoints, !points.isEmpty {
            let team = side == "home" ? LiveCardText.teamShort(card.home, card.homeAbbr)
                : LiveCardText.teamShort(card.away, card.awayAbbr)
            bits.append(team + " " + (points.hasPrefix("-") ? "\u{2212}" + points.dropFirst() : points))
        } else if let spread = o.spread, !spread.isEmpty {
            bits.append(spread.replacingOccurrences(of: " -", with: " \u{2212}"))
        }
        if let total = o.totalPoints, !total.isEmpty { bits.append("O/U " + total) }
        else if let total = o.total, !total.isEmpty { bits.append(total) }
        return bits.joined(separator: " \u{00B7} ")
    }

    /// Whether any of Polymarket's prices are on the card, so it names them.
    private func priced(_ card: ScoreCard) -> Bool {
        !oddsLine(card).isEmpty || !moneyline(card, home: true).isEmpty || !moneyline(card, home: false).isEmpty
    }

    private func spoken(_ card: ScoreCard) -> String {
        let lines = [bigLine(card), smallLine(card)].map { $0.trimmingCharacters(in: .whitespaces) }
            .filter { !$0.isEmpty }
        var said = (["\(card.away) versus \(card.home)"] + lines).joined(separator: ", ")
        if priced(card) {
            let away = moneyline(card, home: false), home = moneyline(card, home: true)
            said += ". Polymarket, a forecast, not a result: "
            if !away.isEmpty || !home.isEmpty { said += "moneyline \(card.away) \(away), \(card.home) \(home). " }
            said += oddsLine(card)
        }
        return said
    }
}

extension ScoreCardFace {
    /// `teamLogoHTML` (§816): the team's logo, FAM's own copy, once it has
    /// loaded - a little larger than the circle, with no circle behind it,
    /// as Google's cards draw them - else the initials on their circle.
    @ViewBuilder
    func mark(_ name: String, logo: String, size: CGFloat = 18) -> some View {
        if let url = model.api.picture(logo) {
            AsyncImage(url: url) { phase in
                if case .success(let image) = phase {
                    image.resizable().scaledToFit()
                        .frame(width: size + 4, height: size + 4)
                        .frame(width: size, height: size)
                        .accessibilityHidden(true)
                } else {
                    initials(name, size: size)
                }
            }
        } else {
            initials(name, size: size)
        }
    }

    private func initials(_ name: String, size: CGFloat = 18) -> some View {
        Text(LiveCardText.badge(name))
            .font(FAMFont.mono(size * 7 / 18, bold: true))
            .foregroundStyle(FAMColor.textMuted)
            .lineLimit(1)
            .minimumScaleFactor(0.7)
            .frame(width: size, height: size)
            .background(FAMColor.text.opacity(0.08), in: Circle())
            .accessibilityHidden(true)
    }
}

/// A price's card (`quoteCardHTML`): the symbol, the company and when it
/// was read (or "At close") on one line (12.4.26: the name joined the
/// symbol's row), then the price and the day's move - a green ▲ or a red
/// ▼ with the size of it in percent.
struct QuoteCardFace: View {
    let quote: StockQuote

    private var up: Bool { quote.change >= 0 }

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            // `.qt-top`: the name gives way first, never the symbol or time.
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Text(quote.symbol)
                    .font(FAMFont.mono(10))
                    .foregroundStyle(FAMColor.textMuted)
                    .lineLimit(1)
                    .fixedSize()
                // `.qt-name`: Geist 12.5 semibold, one line.
                Text(quote.name)
                    .font(FAMFont.body(12.5, .semibold))
                    .foregroundStyle(FAMColor.text)
                    .lineLimit(1)
                    .truncationMode(.tail)
                Spacer(minLength: 0)
                Text(LiveCardText.asOf(quote))
                    .font(FAMFont.mono(10))
                    .foregroundStyle(FAMColor.textMuted)
                    .lineLimit(1)
                    .fixedSize()
            }
            // Spread to the card's height (§918): the price sits on the
            // bottom edge, as the game beside it fills its own.
            Spacer(minLength: 0)
            // `.qt-price`: the price in Geist Mono 18, the move in 12 (§918,
            // "the stocks taller so they match").
            ViewThatFits(in: .horizontal) {
                HStack(alignment: .firstTextBaseline, spacing: 8) { price; move }
                VStack(alignment: .leading, spacing: 2) { price; move }
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(spoken)
    }

    private var price: some View {
        Text(LiveCardText.twoPlaces(quote.price))
            .font(FAMFont.mono(18, bold: true))
            .foregroundStyle(FAMColor.text)
            .fixedSize()
    }

    private var move: some View {
        Text((up ? "\u{25B2} " : "\u{25BC} ") + LiveCardText.twoPlaces(abs(quote.change)) + "%")
            .font(FAMFont.mono(12, bold: true))
            .foregroundStyle(up ? LiveCardColor.up : LiveCardColor.down)
            .fixedSize()
    }

    /// What VoiceOver says for the card: the arrows mean nothing read aloud.
    private var spoken: String {
        let way = up ? "up" : "down"
        return "\(quote.name), \(quote.symbol), \(LiveCardText.twoPlaces(quote.price)), \(way) \(LiveCardText.twoPlaces(abs(quote.change))) percent"
    }
}

/// How wide a card is drawn (`.team-game.is-game` / `.is-quote`,
/// 12.4.26): a game 240 for the whole of a team's name beside the column
/// saying where it stands, a price 172; a card on Explore that can be
/// followed is wider by its star's column (`.has-star`).
enum LiveCardKind {
    case game, quote

    var width: CGFloat { self == .game ? 240 : 172 }
    /// How far past `width` a card may grow for its text: a game's for its
    /// teams' whole names (12.8.26, `.team-game.is-game` max-width 340).
    var grows: CGFloat { self == .game ? 80 : 0 }
    static let star: CGFloat = 44
}

/// **Every game card names its league** (`leagueTag` / `LEAGUE_TAGS` in
/// index.html; the owner 12.16.26: "For the college games, add a way to
/// distinguish which sport", "NCAAW, NCAAM, NCAAF is what they should say",
/// then "For pro games, please also list the abbreviation for the league.
/// This should be on every sports tile"). Keyed on the label the card
/// carries (`topics.LEAGUE_LABELS`); a label not listed is shown as it comes.
enum LeagueTag {
    private static let tags: [String: (short: String, long: String)] = [
        "CFB": ("NCAAF", "College football"), "NCAAF": ("NCAAF", "College football"),
        "NCAAB": ("NCAAM", "Men\u{2019}s college basketball"),
        "NCAAM": ("NCAAM", "Men\u{2019}s college basketball"),
        "NCAAW": ("NCAAW", "Women\u{2019}s college basketball"),
        "NFL": ("NFL", "National Football League"), "NBA": ("NBA", "National Basketball Association"),
        "WNBA": ("WNBA", "Women\u{2019}s National Basketball Association"),
        "MLB": ("MLB", "Major League Baseball"), "NHL": ("NHL", "National Hockey League"),
        "EPL": ("EPL", "Premier League"), "PREMIER LEAGUE": ("EPL", "Premier League"),
        "UCL": ("UCL", "Champions League"), "CHAMPIONS LEAGUE": ("UCL", "Champions League"),
        "LA LIGA": ("La Liga", "La Liga"), "BUNDESLIGA": ("Bundesliga", "Bundesliga"),
    ]

    static func of(_ league: String) -> (short: String, long: String)? {
        let said = league.trimmingCharacters(in: .whitespaces)
        if said.isEmpty { return nil }
        return tags[said.uppercased()] ?? (said, said)
    }
}

/// `.sc-sport`: a game card's league on its top border, right side (the
/// reason, `.lr-why`, keeps the left), over the page's own colour, so the
/// card keeps its one height. Nothing for a tile with no league.
struct LeagueTagLabel: View {
    let league: String

    var body: some View {
        if let tag = LeagueTag.of(league) {
            Text(tag.short)
                .monoLabel(8.5, color: FAMColor.copper, tracking: 8.5 * 0.1)
                .lineLimit(1)
                .fixedSize()
                .padding(.horizontal, 5)
                .background(FAMColor.background)
                .padding(.trailing, 11)
                .offset(y: -6)
                .accessibilityLabel(tag.long)
        }
    }
}

/// `.team-game`'s box: `kind`'s width (grown with the phone's text size),
/// 58 tall at least (a floor), padding 6 10 6 12, radius 14, on the
/// surface with a hairline. `bare` is the box inside an Explore card,
/// which draws its own.
struct LiveCardBox<Content: View>: View {
    var kind: LiveCardKind = .game
    var bare = false
    @ViewBuilder let content: Content
    @ScaledMetric(relativeTo: .body) private var scale: CGFloat = 1

    var body: some View {
        content
            .padding(.leading, 12)
            .padding(.trailing, 10)
            .padding(.vertical, 6)
            .modifier(LiveCardWidth(width: kind.width, grows: kind.grows, on: !bare))
            // 58, games and prices one height (§918, the owner 12.16.26:
            // "made the games thinner and the stocks taller so they
            // match"); 52 since 12.4.26, 68 since the 12.1.26 packet, 86
            // before.
            .frame(minHeight: 58, alignment: .leading)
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

// MARK: - Explore's sport filter (§839)

/// **Pick a league** (§839; §853, the owner 12.10: "Within the button,
/// there shouldn't be sub categories, it should show the most popular at
/// the top with the leagues logo and the name of the league underneath.
/// This should have three columns and scroll vertically"; "the names can
/// be in two rows if they don't fit horizontally the squares should be the
/// same"): the web's `SPORT_LEAGUES`, in its order, with its names, marks
/// and colours. The keys are the server's (`topics.SPORT_FILTER_LEAGUES`).
/// The lettering is drawn only where the league's own mark is not yet
/// approved (§870, the owner 12.11: "This should have actual league
/// logos"); the marks come with the rails (`leagueMarks`).
enum LiveSportFilters {
    struct League {
        let key: String
        /// The name under its square.
        let name: String
        /// What the pill says once picked ("NCAAF").
        let short: String
        /// The lettering in its square.
        let mark: String
        let colour: UInt32
    }

    static let leagues: [League] = [
        League(key: "nfl", name: "NFL", short: "NFL", mark: "NFL", colour: 0x013369),
        League(key: "nba", name: "NBA", short: "NBA", mark: "NBA", colour: 0x1D428A),
        League(key: "ncaaf", name: "College Football", short: "NCAAF", mark: "CFB", colour: 0x14532D),
        League(key: "mlb", name: "MLB", short: "MLB", mark: "MLB", colour: 0x0B2A4A),
        League(key: "nhl", name: "NHL", short: "NHL", mark: "NHL", colour: 0x26262B),
        League(key: "ncaab", name: "Men\u{2019}s College Hoops", short: "NCAAM", mark: "CBB", colour: 0x9A3412),
        League(key: "epl", name: "Premier League", short: "Premier League", mark: "PL", colour: 0x3D195B),
        League(key: "ucl", name: "Champions League", short: "Champions League", mark: "UCL", colour: 0x0E1E5B),
        League(key: "wnba", name: "WNBA", short: "WNBA", mark: "WNBA", colour: 0xC2410C),
        League(key: "laliga", name: "La Liga", short: "La Liga", mark: "LIGA", colour: 0xB91C1C),
        League(key: "bundesliga", name: "Bundesliga", short: "Bundesliga", mark: "BL", colour: 0x7F1D1D),
        League(key: "ncaaw", name: "Women\u{2019}s College Hoops", short: "NCAAW", mark: "WCBB", colour: 0x5B21B6),
    ]

    /// `SPORT_LABEL_KEYS`: a card's league as it says it
    /// (`topics.LEAGUE_LABELS`) -> its key.
    static let labelKeys: [String: String] = [
        "NFL": "nfl", "CFB": "ncaaf", "NBA": "nba", "NCAAB": "ncaab", "NCAAW": "ncaaw",
        "WNBA": "wnba", "MLB": "mlb", "NHL": "nhl", "EPL": "epl", "Premier League": "epl",
        "La Liga": "laliga", "Bundesliga": "bundesliga", "UCL": "ucl", "Champions League": "ucl",
    ]
}

/// `openSportsFilter`'s grid (§853): All sports, then every league, most
/// popular first, three same-sized squares a row, each league's mark in
/// its square and its name under it on up to two lines. It scrolls inside
/// itself; a tap picks.
struct LeagueGrid: View {
    /// The league picked, "" for All.
    let picked: String
    /// Each league's approved mark (§870); a league without one keeps its
    /// lettering, as does a mark that fails to load.
    var marks: [String: LeagueMark] = [:]
    let pick: (LiveSportFilters.League?) -> Void

    private let columns = Array(repeating: GridItem(.flexible(), spacing: 10, alignment: .top), count: 3)

    var body: some View {
        ScrollView {
            LazyVGrid(columns: columns, spacing: 14) {
                allTile
                ForEach(LiveSportFilters.leagues, id: \.key) { league in
                    tile(name: league.name, mark: league.mark, colour: Color(hex: league.colour),
                         logo: marks[league.key], on: picked == league.key) { pick(league) }
                }
            }
            .padding(14)
        }
        .frame(width: 320, height: 440)
        .background(FAMColor.surface)
    }

    /// **All sports** (the owner 12.17.26: "The all sports sign should look
    /// better"): the cream square every league has, holding the four
    /// biggest leagues' marks two by two - all of them at once - and, until
    /// those marks are in hand, the app's own sports glyph in copper.
    static let allMosaic = ["nfl", "nba", "mlb", "nhl"]

    private var allTile: some View {
        let on = picked.isEmpty
        let logos = Self.allMosaic.compactMap { marks[$0]?.logo }.filter { !$0.isEmpty }
        return Button { pick(nil) } label: {
            VStack(spacing: 7) {
                RoundedRectangle(cornerRadius: 18)
                    .fill(Color(hex: 0xF4EFE4))
                    .aspectRatio(1, contentMode: .fit)
                    .overlay {
                        if logos.count == Self.allMosaic.count {
                            Grid(horizontalSpacing: 6, verticalSpacing: 6) {
                                GridRow {
                                    LeagueSquareMark(mark: "", ink: .clear, logo: logos[0], inset: 2)
                                    LeagueSquareMark(mark: "", ink: .clear, logo: logos[1], inset: 2)
                                }
                                GridRow {
                                    LeagueSquareMark(mark: "", ink: .clear, logo: logos[2], inset: 2)
                                    LeagueSquareMark(mark: "", ink: .clear, logo: logos[3], inset: 2)
                                }
                            }
                            .padding(14)
                        } else {
                            Image(systemName: "sportscourt.fill")
                                .font(.system(size: 30, weight: .semibold))
                                .foregroundStyle(FAMColor.copper)
                        }
                    }
                    .overlay(RoundedRectangle(cornerRadius: 18)
                        .strokeBorder(on ? FAMColor.copper : Color.white.opacity(0.08), lineWidth: on ? 3 : 1))
                Text("All sports")
                    .font(FAMFont.body(12.5, .medium))
                    .foregroundStyle(on ? FAMColor.copper : FAMColor.text)
                    .multilineTextAlignment(.center)
                    .lineLimit(2)
                    .minimumScaleFactor(0.8)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.press)
        .accessibilityLabel("All sports")
        .accessibilityAddTraits(on ? .isSelected : [])
    }

    private func tile(name: String, mark: String, colour: Color,
                      ink: Color = Color(hex: 0xF4EFE4), logo: LeagueMark? = nil, on: Bool,
                      action: @escaping () -> Void) -> some View {
        Button(action: action) {
            VStack(spacing: 7) {
                RoundedRectangle(cornerRadius: 18)
                    // A dark mark sits on the light square; a pale one (the
                    // Champions League's star ball) keeps the league's colour.
                    .fill(logo.map { $0.ground == "dark" } == false ? Color(hex: 0xF4EFE4) : colour)
                    .aspectRatio(1, contentMode: .fit)
                    .overlay(
                        LeagueSquareMark(mark: mark, ink: ink, logo: logo?.logo ?? "")
                    )
                    .overlay(RoundedRectangle(cornerRadius: 18)
                        .strokeBorder(on ? FAMColor.copper : Color.white.opacity(0.08), lineWidth: on ? 3 : 1))
                Text(name)
                    .font(FAMFont.body(12.5, .medium))
                    .foregroundStyle(on ? FAMColor.copper : FAMColor.text)
                    .multilineTextAlignment(.center)
                    .lineLimit(2)
                    .minimumScaleFactor(0.8)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.press)
        .accessibilityLabel(name)
        .accessibilityAddTraits(on ? .isSelected : [])
    }
}

/// What a league's square holds: its approved mark, else (none yet, or one
/// that fails to load) FAM's lettering on the league's colour.
private struct LeagueSquareMark: View {
    @EnvironmentObject private var model: AppModel
    let mark: String
    let ink: Color
    let logo: String
    /// The room around a mark inside its square (18 in a league's own
    /// square, less in All sports' two-by-two).
    var inset: CGFloat = 18
    @State private var failed = false

    var body: some View {
        if !logo.isEmpty, !failed, let url = model.api.picture(EpisodeLogo.small(logo)) {
            AsyncImage(url: url) { phase in
                switch phase {
                case .success(let image):
                    image.resizable().scaledToFit().padding(inset)
                case .failure(let error):
                    Color.clear.onAppear { if !EpisodeLogo.cancelled(error) { failed = true } }
                default:
                    Color.clear
                }
            }
        } else {
            Text(mark)
                .font(FAMFont.heading(mark.count > 3 ? 16 : 20, .bold))
                .foregroundStyle(ink)
                .lineLimit(1)
                .minimumScaleFactor(0.6)
                .padding(6)
        }
    }
}

// MARK: - The live rails (§726)

/// What the live rails hold between looks (`MixesModel.rails`): gone with
/// the account and with the app, never stored.
struct LiveRailsHold {
    var page: ExploreLivePage?
    var failed = false
    var filterLabel = ""
    var filterKeys: [String] = []
    var narrowed = false
}

/// The top of myFAM's Playlists since §1000, and of Explore before it
/// (`#liveRails`, §726, the owner 12.1: "build B, but
/// take away the big yellow plus in the top right"; "sports on a rail
/// above markets"): Sports, then Markets, each a sideways row of the same
/// cards as DailyFAM's strip - the listener's own filled, popular ones
/// outlined with its reason on the top border. Every card that can be
/// followed has a star on its right that stays (§731); each heading has a
/// search on its right. Asked again on every arrival on the tab
/// (`exploreAsk`); a read that fails keeps what was last drawn (an old
/// report is withheld by the server, never by a blank here). There is no +
/// for a rail as a whole.
struct ExploreLiveRails: View {
    @EnvironmentObject private var model: AppModel
    @EnvironmentObject private var mixes: MixesModel
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.scenePhase) private var scenePhase

    private var page: ExploreLivePage? {
        get { mixes.rails.page }
        nonmutating set { mixes.rails.page = newValue }
    }
    /// The first read, and every ask after it, went unanswered (§782):
    /// the rails say they could not load, never that there are no games.
    private var failed: Bool {
        get { mixes.rails.failed }
        nonmutating set { mixes.rails.failed = newValue }
    }
    /// The card whose star is asking which of a game's two teams
    /// (`livePicking`); "" when none.
    @State private var picking = ""
    /// The search open over the rails (§731), if any.
    @State private var searching: LiveSearchKind?
    /// The card whose "Hear an episode about…" is open (§833).
    @State private var asking: LiveAsk?
    /// The sport or league picked (`sportsFilter`, §839): what the pill
    /// says ("" is All) and the server's league keys. Kept while the app is
    /// open (`MixesModel.rails`), as the web keeps it, and never stored, so
    /// every launch starts at All.
    private var filterLabel: String {
        get { mixes.rails.filterLabel }
        nonmutating set { mixes.rails.filterLabel = newValue }
    }
    private var filterKeys: [String] {
        get { mixes.rails.filterKeys }
        nonmutating set { mixes.rails.filterKeys = newValue }
    }
    /// A pick whose answer is still out: the cards already drawn are kept
    /// to it until the server's whole day for the league arrives.
    private var narrowed: Bool {
        get { mixes.rails.narrowed }
        nonmutating set { mixes.rails.narrowed = newValue }
    }
    /// The league grid dropped from the pill (`openSportsFilter`, §853).
    @State private var showingLeagues = false

    private var sports: [ExploreLiveItem<Tile>] {
        let held = (page?.sports ?? []).filter { !$0.body.title.isEmpty }
        guard narrowed else { return held }
        return held.filter { filterKeys.contains(LiveSportFilters.labelKeys[$0.body.league] ?? "") }
    }

    private var markets: [ExploreLiveItem<StockQuote>] {
        (page?.markets ?? []).filter { !$0.body.symbol.isEmpty }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            // Both headings are always drawn, each with its search on the
            // right (§731): a team or a stock can be found and favourited
            // from here whatever the rail holds.
            rail("Sports", search: .teams, empty: picked(quiet(sports.isEmpty, nothing: "No games on today\u{2019}s card yet.",
                                                           lost: "Couldn\u{2019}t load games right now.")),
                 filter: true) {
                ForEach(Array(sports.enumerated()), id: \.offset) { i, item in
                    card(item.body.id, popular: item.popular, why: item.why,
                         follow: item.follow, key: "s\(i)", kind: .game, league: item.body.league,
                         play: { asking = LiveAsk(tile: item.body, subject: LiveCardText.subject(game: item.body)) }) {
                        ScoreCardFace(game: item.body)
                    }
                }
            }
            rail("Markets", search: .stocks, empty: quiet(markets.isEmpty, nothing: "No prices right now.",
                                                      lost: "Couldn\u{2019}t load prices right now.")) {
                ForEach(Array(markets.enumerated()), id: \.offset) { i, item in
                    card(item.body.id, popular: item.popular, why: item.why,
                         follow: item.follow, key: "m\(i)", kind: .quote,
                         play: { asking = LiveAsk(tile: item.body.tile, subject: item.body.name, quote: item.body) }) {
                        QuoteCardFace(quote: item.body)
                    }
                }
            }
            if !markets.isEmpty {
                // `rule:tiingo-credit`: credited wherever its data is used.
                Text("Market data powered by Tiingo.")
                    .font(FAMFont.mono(9))
                    .tracking(9 * 0.06)
                    .foregroundStyle(FAMColor.textFaint)
                    .padding(.horizontal, 20)
                    .padding(.top, -4)
            }
        }
        .padding(.top, 4)
        .padding(.bottom, 14)
        .modifier(AskBeforePlaying(asking: $asking) { model.play($0) })
        .task(id: mixes.exploreAsk) { await load() }
        // Kept current while on screen and the app in front (§747), as the
        // web's `livePollTick` does; a search sheet open over it waits.
        .task(id: scenePhase == .active) {
            guard scenePhase == .active else { return }
            while !Task.isCancelled {
                try? await Task.sleep(nanoseconds: AppModel.livePollSeconds * 1_000_000_000)
                if Task.isCancelled { return }
                if searching == nil { await loadQuietly() }
            }
        }
        // The sport filter's two sheets (§839), FAM's own action sheet.
        .sheet(item: $searching, onDismiss: { Task { await load() } }) { kind in
            LiveSearchSheet(kind: kind)
                .environmentObject(model)
                .presentationDetents([.large])
                // "Following X · Undo" and its refusals over the sheet, as
                // the web's line shows over its search screen (§731).
                .overlay(alignment: .bottom) {
                    ToastView()
                        .environmentObject(model.nowPlaying)
                        .padding(.bottom, 24)
                }
        }
    }

    /// The minute's refresh (`loadLiveRails(quiet)`): it draws nothing
    /// while a pick is open, so a card being chosen stays open (§747).
    private func loadQuietly() async {
        guard picking.isEmpty else { return }
        // The first read is still out, asking again by itself (§782).
        if page == nil && !failed { return }
        await load()
    }

    /// What a rail holding no cards says (§782): "Loading…" until there is
    /// an answer - "No games…" is a statement about today, true only of an
    /// answer - and that it could not load once every ask has failed.
    private func quiet(_ isEmpty: Bool, nothing: String, lost: String) -> String? {
        guard isEmpty else { return nil }
        if page != nil { return nothing }
        return failed ? lost : "Loading\u{2026}"
    }

    /// The empty Sports rail under a pick (§839): an answer holding none
    /// of it says so by name, as the web does; "Loading…" and a failed
    /// read keep their own words.
    private func picked(_ line: String?) -> String? {
        guard line != nil, page != nil, !filterLabel.isEmpty else { return line }
        return "No \(filterLabel) games this week."
    }

    /// `setSportsFilter`: the rail empties to what it held of the pick at
    /// once; the server's full day for the league follows.
    private func setSportsFilter(_ label: String, _ keys: [String]) {
        filterLabel = label
        filterKeys = keys
        narrowed = !keys.isEmpty
        picking = ""
        Task { await load() }
    }

    /// `.sf-pill` (§839): what is shown ("All", a sport, or a league such
    /// as "NCAAF"), filled copper once something is picked.
    private var sportsPill: some View {
        let on = !filterLabel.isEmpty
        return Button { showingLeagues = true } label: {
            HStack(spacing: 6) {
                // Whole whenever the row has room (the owner 12.17.26, over
                // "N..." for NHL: "some of the leagues are getting cutoff
                // when you select them"): the label's own width first, and
                // only a row too narrow for it at all shortens it
                // (`large-text`). `layoutPriority` alone still let the
                // label keep the width it had before the pick.
                ViewThatFits(in: .horizontal) {
                    pillText(on ? filterLabel : "All").fixedSize()
                    pillText(on ? filterLabel : "All")
                }
                WebIcon(path: Icons.chevron, size: 14, line: 2.6)
                    .rotationEffect(.degrees(90))
            }
            .foregroundStyle(on ? FAMColor.sigInk : FAMColor.text)
            .padding(.leading, 12)
            .padding(.trailing, 10)
            .frame(minHeight: 32)
            .background(on ? FAMColor.copper : Color.clear, in: RoundedRectangle(cornerRadius: 10))
            .overlay(RoundedRectangle(cornerRadius: 10).stroke(on ? FAMColor.copper : FAMColor.borderStrong, lineWidth: 1))
            .contentShape(Rectangle())
        }
        .buttonStyle(.press)
        // Never cut while the row has room (§853, the owner over a pill
        // reading "N...": "the NFL shouldn't be cutoff"): the pick is sized
        // before the heading and the spacer, so it is whole; only a row too
        // narrow for it at all, at the largest text sizes, shortens it
        // rather than pushing the search off the screen (`large-text`).
        .layoutPriority(1)
        .accessibilityLabel("Show games from: " + (on ? filterLabel : "All sports"))
        // A dropdown from the pill, never a sheet from the bottom (§853):
        // `openSportsFilter`'s grid.
        .popover(isPresented: $showingLeagues, attachmentAnchor: .rect(.bounds), arrowEdge: .top) {
            LeagueGrid(picked: filterKeys.count == 1 ? filterKeys[0] : "",
                       marks: page?.leagueMarks ?? [:]) { league in
                showingLeagues = false
                setSportsFilter(league?.short ?? "", league.map { [$0.key] } ?? [])
            }
            .presentationCompactAdaptation(.popover)
            // The marks are fetched through the app's own address.
            .environmentObject(model)
        }
    }

    private func pillText(_ label: String) -> some View {
        Text(label)
            .font(FAMFont.body(13, .medium))
            .lineLimit(1)
    }

    /// Asked with the pick (§839), on the minute's refresh too; an answer
    /// to a pick since changed is not drawn (the web's `liveRailsReq`).
    private func load() async {
        do {
            // With nothing drawn a failed read asks again by itself (§782).
            let first = page == nil && !failed
            let asked = filterKeys
            let asker = mixes.resets
            let answer = try await FirstLoad.read(retrying: first) { try await model.api.exploreLive(leagues: asked) }
            if Task.isCancelled || asked != filterKeys || asker != mixes.resets { return }
            narrowed = false
            picking = ""
            failed = false
            page = answer
            // What the server says they follow is the truth on every read.
            model.seedLiveFollowed(answer.sports.flatMap(\.following) + answer.markets.flatMap(\.following),
                                   replacing: true)
        } catch {
            // Kept as it was: see the type's note. With nothing drawn, and
            // not merely overtaken by the next arrival, the rails say so.
            if Task.isCancelled { return }
            if page == nil { failed = true }
        }
    }

    /// `.lr-rail`: the heading (Bricolage 16 semibold) with its search on
    /// the right (§731), then the row, stretched to its tallest card,
    /// running to the screen's edge - or, holding nothing, a line saying so.
    private func rail<Cards: View>(_ title: String, search: LiveSearchKind, empty: String?,
                                   filter: Bool = false,
                                   @ViewBuilder cards: () -> Cards) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 8) {
                Text(title)
                    .font(FAMFont.heading(16, .semibold))
                    .foregroundStyle(FAMColor.text)
                    .accessibilityAddTraits(.isHeader)
                // Sports alone: the sport filter beside its heading (§839).
                if filter { sportsPill }
                Spacer(minLength: 0)
                Button { searching = search } label: {
                    WebIcon(path: Icons.search, size: 17, line: 2.2)
                        .foregroundStyle(FAMColor.text)
                        .frame(width: 36, height: 36)
                        .overlay(Circle().stroke(FAMColor.borderStrong))
                        .frame(width: 44, height: 44)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.press)
                .accessibilityLabel(search == .teams ? "Search teams" : "Search stock prices")
            }
            .padding(.leading, 20)
            .padding(.trailing, 12)
            .padding(.bottom, 4)
            if let empty {
                Text(empty)
                    .font(FAMFont.body(13))
                    .foregroundStyle(FAMColor.textMuted)
                    .padding(.horizontal, 20)
            } else {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(alignment: .top, spacing: 9) { cards() }
                        .fixedSize(horizontal: false, vertical: true)
                        .padding(.horizontal, 18)
                        // Room for a card's reason on its top border.
                        .padding(.top, 7)
                        .padding(.bottom, 2)
                }
            }
        }
        .padding(.bottom, 12)
    }

    /// `liveCardHTML`: a card that plays its episode, or - a popular price
    /// nobody follows, with no story held (`id` "") - a still card that
    /// plays nothing; a popular one outlined. No footer (12.4.26): the
    /// reason is a label on the card's top border and the star a column
    /// on its right, so a card is as tall as the strip's. A game asking
    /// which of its two teams opens a row under itself for as long as the
    /// question is up.
    private func card<Face: View>(_ id: String, popular: Bool, why: String, follow: [String],
                                  key: String, kind: LiveCardKind, league: String = "",
                                  play: @escaping () -> Void,
                                  @ViewBuilder face: () -> Face) -> some View {
        let shape = RoundedRectangle(cornerRadius: 14)
        let inner = face()
        let done = follow.first { model.liveFollowed.contains($0) }
        let asking = picking == key && done == nil
        return VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .center, spacing: 0) {
                Group {
                    if id.isEmpty {
                        LiveCardBox(kind: kind, bare: true) { inner }
                            .accessibilityElement(children: .combine)
                    } else {
                        Button(action: play) {
                            LiveCardBox(kind: kind, bare: true) { inner }
                        }
                        .buttonStyle(.press)
                        .accessibilityElement(children: .combine)
                        .accessibilityHint("Plays the episode")
                    }
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
                // No star where following would move nothing, nor while the
                // card asks which team (`liveFootHTML`: the two names alone).
                if !follow.isEmpty && !asking {
                    LiveStar(on: done != nil, names: done.map { [$0] } ?? follow) {
                        if let name = done { unfollow(name) } else { plus(key, follow: follow) }
                    }
                    .frame(width: LiveCardKind.star)
                    .frame(maxHeight: .infinity)
                    .overlay(alignment: .leading) {
                        Rectangle().fill(FAMColor.border).frame(width: 1)
                    }
                }
            }
            if asking { which(follow) }
        }
        .modifier(LiveCardWidth(width: kind.width + (follow.isEmpty ? 0 : LiveCardKind.star), grows: kind.grows))
        .background {
            if !popular { shape.fill(FAMColor.surface) }
        }
        .overlay(shape.stroke(popular ? FAMColor.borderStrong : FAMColor.border))
        // Only the server's reason (§739): "Popular" on a game nobody
        // here follows claimed a crowd never counted. On the top border
        // (`.lr-why`), over the page's own colour.
        .overlay(alignment: .topLeading) {
            if (popular || !follow.isEmpty) && !why.isEmpty && !asking {
                Text(why)
                    .monoLabel(8.5, tracking: 8.5 * 0.1)
                    .lineLimit(1)
                    .fixedSize()
                    .padding(.horizontal, 5)
                    .background(FAMColor.background)
                    .padding(.leading, 11)
                    .offset(y: -6)
            }
        }
        // The game's league on the top border's right (`.sc-sport`).
        .overlay(alignment: .topTrailing) {
            if kind == .game { LeagueTagLabel(league: league) }
        }
        .animation(reduceMotion ? nil : Motion.easeOut(0.18), value: done)
        .animation(reduceMotion ? nil : Motion.easeOut(0.18), value: picking)
    }

    /// `.lr-pick` (`liveFootHTML` while it asks): a game's two short team
    /// names under the card (§731, the 12.01 packet: the star is "like
    /// the person is favoriting the team or stock"); once favourited the
    /// star is a filled check that stays, and pressed again it unfollows.
    private func which(_ follow: [String]) -> some View {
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
        .frame(minHeight: 32)
        .padding(.top, 4)
        .padding(.bottom, 5)
        .overlay(alignment: .top) {
            Rectangle().fill(FAMColor.border).frame(height: 1)
        }
        .padding(.horizontal, 12)
    }

    private var guest: Bool {
        page?.signedIn == false || model.listener?.authenticated != true
    }

    /// `tapRailPlus`: a guest is offered an account; a game asks which
    /// team; anything else follows at once.
    private func plus(_ key: String, follow: [String]) {
        guard !guest else {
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

    /// `unfollowFromRail`: the star now, the unfollow after the Undo line.
    private func unfollow(_ name: String) {
        guard !guest else {
            Task { await model.askForAccount() }
            return
        }
        model.unfollowFromLiveRail(name)
    }
}

/// The star in a card's or a search row's bottom right (§731): an outlined
/// copper star to favourite; once favourited, a filled copper circle with
/// the ink's check, which stays and unfollows when pressed again.
struct LiveStar: View {
    let on: Bool
    let names: [String]
    let tap: () -> Void
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        Button(action: tap) {
            ZStack {
                if on {
                    WebIcon(path: Icons.check, size: 14, line: 2.8)
                        .foregroundStyle(FAMColor.ink)
                        .frame(width: 26, height: 26)
                        .background(FAMColor.copper, in: Circle())
                        .transition(reduceMotion ? .identity : .scale(scale: 0.6).combined(with: .opacity))
                } else {
                    WebIcon(path: LiveStar.star, size: 15, line: 2.2)
                        .foregroundStyle(FAMColor.copper)
                        .frame(width: 26, height: 26)
                        .overlay(Circle().stroke(FAMColor.copper, lineWidth: 1.5))
                        .transition(reduceMotion ? .identity : .scale(scale: 0.6).combined(with: .opacity))
                }
            }
            // A larger target round the 26 pt mark (§734), inside the foot's floor.
            .frame(width: 38, height: 38)
            .contentShape(Rectangle())
        }
        .buttonStyle(.press)
        .animation(reduceMotion ? nil : Motion.easeOut(0.18), value: on)
        .accessibilityLabel(on ? "Following " + (names.first ?? "") + ". Unfollow"
                               : "Follow " + names.joined(separator: " or "))
        .accessibilityAddTraits(on ? .isSelected : [])
    }

    /// The web's `LR_STAR` (`M12 3.6l2.6 5.3 5.8.8-4.2 4.1 1 5.8L12 16.9l-5.2
    /// 2.7 1-5.8-4.2-4.1 5.8-.8z`).
    static let star: Path = {
        var p = Path()
        let points: [CGPoint] = [
            CGPoint(x: 12, y: 3.6), CGPoint(x: 14.6, y: 8.9), CGPoint(x: 20.4, y: 9.7),
            CGPoint(x: 16.2, y: 13.8), CGPoint(x: 17.2, y: 19.6), CGPoint(x: 12, y: 16.9),
            CGPoint(x: 6.8, y: 19.6), CGPoint(x: 7.8, y: 13.8), CGPoint(x: 3.6, y: 9.7),
            CGPoint(x: 9.4, y: 8.9)]
        p.move(to: points[0])
        for point in points.dropFirst() { p.addLine(to: point) }
        p.closeSubpath()
        return p
    }()
}

/// Which search the rails opened (§731).
enum LiveSearchKind: String, Identifiable {
    case teams, stocks
    var id: String { rawValue }
}

/// **Search teams / stock prices** (§731, the 12.01 packet): the web's
/// `#screen-livesearch` as a sheet. Teams are the tree's seeded list,
/// answered with no network; a stock is Tiingo's search with its price.
/// Each row has the same star as a card, through the same Undo line.
struct LiveSearchSheet: View {
    let kind: LiveSearchKind
    @EnvironmentObject private var model: AppModel
    @Environment(\.dismiss) private var dismiss
    @State private var text = ""
    @State private var teams: [TeamSearchRow] = []
    @State private var stocks: [StockSearchRow] = []
    @State private var note = ""
    /// §747: the league filter ("" is All), as the web's `liveSearchLeague`.
    @State private var league = ""
    private static let listTop = "list-top"
    /// §769: the top row as the server sent it, and the second row's choice
    /// under a college sport ("" all its teams, "top25", or a conference).
    @State private var topRow: [TeamSearchLeague] = []
    @State private var sub = ""
    @FocusState private var focused: Bool

    /// The chips: the server's top row (§769), else the leagues in the rows
    /// - NFL, NBA, MLB, NHL, then the rest A to Z.
    private var leagues: [String] {
        if !topRow.isEmpty { return topRow.map(\.key) }
        let order = ["NFL", "NBA", "MLB", "NHL"]
        var seen: [String] = []
        for row in teams where !row.league.isEmpty && !seen.contains(row.league) {
            seen.append(row.league)
        }
        return seen.sorted { a, b in
            let i = order.firstIndex(of: a) ?? 99, j = order.firstIndex(of: b) ?? 99
            return i != j ? i < j : a < b
        }
    }

    /// The filter as drawn: a league the rows no longer hold is All, as the
    /// web's `liveTeamsHTML` resets `liveSearchLeague` (§747), so typing
    /// never leaves a filter on that shows nothing.
    private var chosenLeague: String { leagues.contains(league) ? league : "" }

    private var typed: Bool { !text.trimmingCharacters(in: .whitespaces).isEmpty }

    /// The chosen league's own row of the answer, nil under All.
    private var chosenTop: TeamSearchLeague? { topRow.first { $0.key == chosenLeague } }

    /// The second row under a college sport: Top 25 when a poll is held,
    /// then the major conferences (`liveTeamsHTML`'s `subs`).
    private var subs: [(String, String)] {
        guard let lg = chosenTop else { return [] }
        var out: [(String, String)] = lg.top25.isEmpty ? [] : [("top25", "Top 25")]
        for conference in lg.conferences { out.append((conference, conference)) }
        return out
    }

    private var chosenSub: String { subs.contains { $0.0 == sub } ? sub : "" }

    /// The team rows in sections: one league's, or under All the listener's
    /// own teams (with nothing typed) and then one per league.
    private var teamSections: [(String, [TeamSearchRow])] {
        // The web's `localeCompare`: "Baylor" before "BYU", "Liberty" before "LSU".
        let byName: (TeamSearchRow, TeamSearchRow) -> Bool = {
            $0.name.localizedCaseInsensitiveCompare($1.name) == .orderedAscending
        }
        let league = chosenLeague
        if !league.isEmpty {
            let conference = chosenSub == "top25" ? "" : chosenSub
            let kept: [TeamSearchRow] = teams.filter { row in
                guard row.groups.contains(league) else { return false }
                return conference.isEmpty || row.conference(in: league) == conference
            }
            // Typing never leaves a filter on that shows nothing (§747):
            // what was typed for is shown wherever it is.
            if typed && kept.isEmpty { return [("", teams.sorted(by: byName))] }
            // A college sport with no conference picked: a section per
            // conference, in the server's order (the owner 12.14.26: "it
            // should be broken down by conference").
            let confs = chosenTop?.conferences ?? []
            if chosenSub.isEmpty && !confs.isEmpty {
                var out: [(String, [TeamSearchRow])] = []
                for c in confs + [""] {
                    let group = kept.filter { row in
                        let mine = row.conference(in: league)
                        return c.isEmpty ? !confs.contains(mine) : mine == c
                    }
                    if !group.isEmpty { out.append((c.isEmpty ? "Other" : c, group.sorted(by: byName))) }
                }
                return out
            }
            return [("", kept.sorted(by: byName))]
        }
        let mine = typed ? [] : teams.filter { $0.following || model.liveFollowed.contains($0.name) }
        var out: [(String, [TeamSearchRow])] = []
        if !mine.isEmpty { out.append(("Your teams", mine.sorted(by: byName))) }
        let mineNames = Set(mine.map(\.name))
        for l in leagues + [""] {
            let group = teams.filter { ($0.groups.first ?? "") == l && !mineNames.contains($0.name) }
            if !group.isEmpty { out.append((l.isEmpty ? "Other" : l, group.sorted(by: byName))) }
        }
        return out
    }

    private func chipRow(_ items: [(String, String)], chosen: String, small: Bool,
                         pick: @escaping (String) -> Void) -> some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                ForEach(items, id: \.0) { item in
                    let on = item.0 == chosen
                    Button(item.1) { pick(item.0) }
                        .font(FAMFont.body(small ? 12 : 13, .semibold))
                        .foregroundStyle(on ? FAMColor.background : FAMColor.text)
                        .padding(.horizontal, small ? 12 : 14)
                        .frame(minHeight: small ? 30 : 34)
                        .background(on ? FAMColor.text : Color.clear, in: Capsule())
                        .overlay(Capsule().stroke(on ? FAMColor.text : FAMColor.borderStrong, lineWidth: 1))
                        .accessibilityAddTraits(on ? .isSelected : [])
                }
            }
            .padding(.horizontal, 18)
            .padding(.bottom, 10)
        }
    }

    private var leagueChips: some View {
        var items: [(String, String)] = [("", "All")]
        for l in leagues { items.append((l, l)) }
        return chipRow(items, chosen: chosenLeague, small: false) { picked in
            league = picked
            sub = ""
        }
    }

    /// §769: Top 25 and the conferences, under a college sport's chip.
    private var subChips: some View {
        let items: [(String, String)] = [("", "All")] + subs
        return chipRow(items, chosen: chosenSub, small: true) { picked in sub = picked }
    }

    /// The row that follows a whole league (§769, the owner: "have the
    /// league as an option to follow. This would display all the scores of
    /// that league"), above its teams.
    private func leagueRow(_ lg: TeamSearchLeague) -> some View {
        let on = model.liveFollowed.contains(lg.follow)
        return HStack(spacing: 12) {
            // `lg.label.slice(0, 4)`: "NFL", "NCAA", "Prem" - a team's
            // badge (first letters) would say "N" for every league.
            Text(String(lg.label.prefix(4)))
                .font(FAMFont.mono(8.5, bold: true))
                .foregroundStyle(FAMColor.textMuted)
                .lineLimit(1)
                .minimumScaleFactor(0.7)
                .frame(width: 28, height: 28)
                .background(FAMColor.text.opacity(0.08), in: Circle())
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text(lg.label)
                    .font(FAMFont.body(14, .semibold))
                    .foregroundStyle(FAMColor.text)
                    .lineLimit(1)
                // As written, not in capitals (`.ls-main > i`).
                Text("Every \(lg.label) score")
                    .font(FAMFont.mono(10))
                    .tracking(0.6)
                    .foregroundStyle(FAMColor.textMuted)
                    .lineLimit(1)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            LiveStar(on: on, names: [lg.follow]) { toggle(lg.follow, on: on, symbol: "") }
        }
        .padding(.horizontal, 18)
        .frame(minHeight: 56)
        .overlay(alignment: .bottom) { Rectangle().fill(FAMColor.border).frame(height: 1) }
    }

    /// `liveRankGameLine`: a ranked team's game on today's card, in a line.
    private func gameLine(_ name: String, _ card: ScoreCard?) -> String {
        guard let c = card, !c.state.isEmpty else { return "" }
        let home: Bool = c.home == name
        let other: String = LiveCardText.shortTeam(home ? c.away : c.home)
        let versus: String = (home ? "vs " : "at ") + other
        if c.state == "scheduled" {
            let at: String = LiveCardText.start(c.startsUtc, at: c.startsAt)
            return "\(versus) \u{00B7} \(at)"
        }
        let word: String = c.state == "live" ? "Live" : "Final"
        guard let h = c.homeScore, let a = c.awayScore else { return "\(word) \(versus)" }
        let mine: Int = home ? h : a
        let theirs: Int = home ? a : h
        return "\(word) \u{00B7} \(mine)\u{2013}\(theirs) \(versus)"
    }

    /// A team of the Top 25: its number, its name, its game, its star.
    private func rankedRow(_ team: RankedTeam) -> some View {
        let on = model.liveFollowed.contains(team.name)
        let line = gameLine(team.name, team.card)
        return HStack(spacing: 12) {
            Text("\(team.rank)")
                .font(FAMFont.mono(12, bold: true))
                .foregroundStyle(FAMColor.textMuted)
                .monospacedDigit()
                .frame(width: 22, alignment: .trailing)
            badge(team.name)
            VStack(alignment: .leading, spacing: 2) {
                Text(team.name)
                    .font(FAMFont.body(14, .semibold))
                    .foregroundStyle(FAMColor.text)
                    .lineLimit(1)
                if !line.isEmpty {
                    Text(line)
                        .font(FAMFont.mono(10))
                        .foregroundStyle(team.card?.state == "live" ? FAMColor.copper : FAMColor.textMuted)
                        .lineLimit(1)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            LiveStar(on: on, names: [team.name]) { toggle(team.name, on: on, symbol: "") }
        }
        .padding(.horizontal, 18)
        .frame(minHeight: 56)
        .overlay(alignment: .bottom) { Rectangle().fill(FAMColor.border).frame(height: 1) }
        .accessibilityElement(children: .combine)
    }

    private func badge(_ name: String) -> some View {
        Text(LiveCardText.badge(name))
            .font(FAMFont.mono(8.5, bold: true))
            .foregroundStyle(FAMColor.textMuted)
            .frame(width: 28, height: 28)
            .background(FAMColor.text.opacity(0.08), in: Circle())
            .accessibilityHidden(true)
    }

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 8) {
                Text(kind == .teams ? "Search teams" : "Search stock prices")
                    .font(FAMFont.heading(20, .semibold))
                    .foregroundStyle(FAMColor.text)
                    .accessibilityAddTraits(.isHeader)
                Spacer(minLength: 0)
                Button("Done") { dismiss() }
                    .font(FAMFont.body(15, .semibold))
                    .foregroundStyle(FAMColor.copper)
            }
            .padding(.horizontal, 18)
            .padding(.top, 18)
            .padding(.bottom, 10)
            HStack(spacing: 8) {
                WebIcon(path: Icons.search, size: 15, line: 2)
                    .foregroundStyle(FAMColor.textMuted)
                TextField(kind == .teams ? "Any team" : "A company or ticker", text: $text)
                    .font(FAMFont.body(15))
                    .foregroundStyle(FAMColor.text)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .submitLabel(.search)
                    .focused($focused)
            }
            .padding(.horizontal, 14)
            .frame(minHeight: 44)
            .background(FAMColor.surface, in: Capsule())
            .padding(.horizontal, 16)
            .padding(.bottom, 8)
            if kind == .teams && leagues.count > 1 { leagueChips }
            if kind == .teams && !subs.isEmpty { subChips }
            ScrollViewReader { list in
            ScrollView {
                LazyVStack(spacing: 0) {
                    Color.clear.frame(height: 0).id(Self.listTop)
                    if kind == .teams, !typed, chosenSub == "top25", let lg = chosenTop {
                        ForEach(lg.top25, id: \.rank) { team in rankedRow(team) }
                    } else if kind == .teams {
                        if !typed, chosenSub.isEmpty, let lg = chosenTop, !lg.follow.isEmpty {
                            leagueRow(lg)
                        }
                        ForEach(teamSections, id: \.0) { section in
                            if !section.0.isEmpty {
                                Text(section.0.uppercased())
                                    .font(FAMFont.mono(9.5))
                                    .tracking(1.3)
                                    .foregroundStyle(FAMColor.textFaint)
                                    .frame(maxWidth: .infinity, alignment: .leading)
                                    .padding(.horizontal, 18)
                                    .padding(.top, 14)
                                    .padding(.bottom, 4)
                                    .accessibilityAddTraits(.isHeader)
                            }
                            ForEach(section.1, id: \.name) { row in teamRow(row) }
                        }
                    } else {
                        ForEach(stocks, id: \.symbol) { row in stockRow(row) }
                    }
                    if !note.isEmpty {
                        Text(note)
                            .font(FAMFont.body(13))
                            .foregroundStyle(FAMColor.textMuted)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .padding(18)
                    }
                    if kind == .stocks && stocks.contains(where: { $0.price != nil }) {
                        Text("Market data powered by Tiingo.")
                            .font(FAMFont.mono(9))
                            .foregroundStyle(FAMColor.textFaint)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .padding(18)
                    }
                }
            }
            .scrollDismissesKeyboard(.interactively)
            // A league picked opens at its top (`pickLiveLeague`:
            // `scrollTop = 0`), where its own row is.
            .onChange(of: league) { _, _ in list.scrollTo(Self.listTop, anchor: .top) }
            }
        }
        .background(FAMColor.background)
        // Teams answer as each letter is typed (no network); stocks once
        // typing pauses, never per letter.
        .task(id: text) {
            if kind == .stocks {
                try? await Task.sleep(nanoseconds: 350_000_000)
                if Task.isCancelled { return }
            }
            await search()
        }
        .onAppear { focused = true }
    }

    private func search() async {
        let q = text.trimmingCharacters(in: .whitespaces)
        do {
            if kind == .teams {
                let page = try await model.api.teamsSearch(q)
                if Task.isCancelled { return }
                teams = page.teams
                topRow = page.leagues
                // Three typed lists, then joined: one expression of chained
                // `+` over key paths is more than the type checker will
                // work out in time (the build's error at this line).
                let followedTeams: [String] = page.teams.filter { $0.following }.map { $0.name }
                let followedLeagues: [String] = page.leagues.filter { $0.following }.map { $0.follow }
                var followedRanked: [String] = []
                for league in page.leagues {
                    for team in league.top25 where team.following { followedRanked.append(team.name) }
                }
                model.seedLiveFollowed(followedTeams + followedLeagues + followedRanked, replacing: false)
                note = teams.isEmpty && !q.isEmpty ? "Nothing found for \u{201C}\(q)\u{201D}." : ""
            } else {
                guard !q.isEmpty else { stocks = []; note = ""; return }
                note = "Searching\u{2026}"
                let page = try await model.api.marketsSearch(q)
                if Task.isCancelled { return }
                stocks = page.stocks
                model.seedLiveFollowed(page.stocks.flatMap(\.following), replacing: false)
                note = stocks.isEmpty ? "Nothing found for \u{201C}\(q)\u{201D}." : ""
            }
        } catch {
            if Task.isCancelled { return }
            if kind == .stocks { stocks = [] } else { teams = [] }
            // The server's words when it said any ("Stock prices aren't
            // available right now."); else the web's own line.
            if let said = error as? FAMError, case .refused = said { note = error.localizedDescription }
            else { note = "Could not search right now." }
        }
    }

    private func teamRow(_ row: TeamSearchRow) -> some View {
        let on = model.liveFollowed.contains(row.name)
        return HStack(spacing: 12) {
            badge(row.name)
            VStack(alignment: .leading, spacing: 2) {
                Text(row.name)
                    .font(FAMFont.body(14, .semibold))
                    .foregroundStyle(FAMColor.text)
                    .lineLimit(1)
                if !row.league.isEmpty {
                    Text(row.league).monoLabel(10, tracking: 0.6)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            LiveStar(on: on, names: [row.name]) { toggle(row.name, on: on, symbol: "") }
        }
        .padding(.horizontal, 18)
        .frame(minHeight: 56)
        .overlay(alignment: .bottom) { Rectangle().fill(FAMColor.border).frame(height: 1) }
    }

    private func stockRow(_ row: StockSearchRow) -> some View {
        let done = row.follow.first { model.liveFollowed.contains($0) }
        let up = (row.change ?? 0) >= 0
        return HStack(spacing: 12) {
            Text(row.symbol)
                .font(FAMFont.mono(11, bold: true))
                .foregroundStyle(FAMColor.textMuted)
                .lineLimit(1)
                .frame(width: 52, alignment: .leading)
            VStack(alignment: .leading, spacing: 2) {
                Text(row.name)
                    .font(FAMFont.body(14, .semibold))
                    .foregroundStyle(FAMColor.text)
                    .lineLimit(1)
                if let price = row.price {
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        Text(LiveCardText.twoPlaces(price))
                            .font(FAMFont.mono(15, bold: true))
                            .foregroundStyle(FAMColor.text)
                        if let change = row.change {
                            Text((up ? "\u{25B2} " : "\u{25BC} ") + LiveCardText.twoPlaces(abs(change)) + "%")
                                .font(FAMFont.mono(11, bold: true))
                                .foregroundStyle(up ? LiveCardColor.up : LiveCardColor.down)
                        }
                    }
                } else {
                    Text("No price right now")
                        .font(FAMFont.body(12))
                        .foregroundStyle(FAMColor.textMuted)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            if !row.follow.isEmpty {
                LiveStar(on: done != nil, names: done.map { [$0] } ?? row.follow) {
                    toggle(done ?? row.follow[0], on: done != nil, symbol: row.symbol)
                }
            }
        }
        .padding(.horizontal, 18)
        .frame(minHeight: 56)
        .overlay(alignment: .bottom) { Rectangle().fill(FAMColor.border).frame(height: 1) }
    }

    private func toggle(_ name: String, on: Bool, symbol: String) {
        guard model.listener?.authenticated == true else {
            dismiss()
            Task { await model.askForAccount() }
            return
        }
        if on { model.unfollowFromLiveRail(name) } else { model.followFromLiveRail(name, symbol: symbol) }
    }
}

/// `.lr-card`'s width: its kind's, and its star's column where it has
/// one, grown with the phone's text size.
struct LiveCardWidth: ViewModifier {
    let width: CGFloat
    /// How much wider it may grow for its text (`LiveCardKind.grows`); 0
    /// is a fixed width.
    var grows: CGFloat = 0
    var on = true
    @ScaledMetric(relativeTo: .body) private var scale: CGFloat = 1
    /// `mostGame` grown as the odds' own lettering grows (`max(320px, 24em)`
    /// on the web, §1001). The row scrolls sideways, so a wide card fits.
    @ScaledMetric(relativeTo: .caption) private var odds: CGFloat = 320

    @ViewBuilder
    func body(content: Content) -> some View {
        let least = min(width * scale, LiveCardText.most)
        if !on {
            content
        } else if grows > 0 {
            // At least `least`, as wide as its text wants up to the cap: a
            // sideways row proposes no width, so this is the text's own.
            content.frame(minWidth: least,
                          maxWidth: max(least, min((width + grows) * scale, max(LiveCardText.mostGame, odds))),
                          alignment: .leading)
        } else {
            content.frame(width: least, alignment: .leading)
        }
    }
}


/// A tap on a game or a price, waiting on its answer (§833).
struct LiveAsk {
    let tile: Tile
    let subject: String
    /// A price's card (§887): it opens its stock page.
    var quote: StockQuote? = nil
}

/// **A game or a price asks before it makes anything** (12.9.26 packet,
/// §833, the owner: "it should not automatically generate an episode, but
/// a popup that says 'hear an episode about spurs vs grizzlies'"), as the
/// web's `askLiveCard`. **A game opens its matchup page** instead (§865,
/// the owner: the popup "looks terrible"): records, the betting line,
/// season stats and one button that plays. **A price opens its stock
/// page** (§887, the owner 12.13.26: "Build option 2"): chart, day's range
/// and figures, one button. Anything else keeps the popup: one button
/// naming it, and Cancel.
struct AskBeforePlaying: ViewModifier {
    @EnvironmentObject private var model: AppModel
    @Binding var asking: LiveAsk?
    let play: (Tile) -> Void

    /// A game with both sides named (`t.card && t.card.home && t.card.away`).
    static func isGame(_ tile: Tile) -> Bool {
        guard let card = tile.card else { return false }
        return !card.home.isEmpty && !card.away.isEmpty
    }

    /// Whether a tap opens a page rather than the popup.
    static func hasPage(_ ask: LiveAsk) -> Bool {
        isGame(ask.tile) || !(ask.quote?.symbol.isEmpty ?? true)
    }

    func body(content: Content) -> some View {
        content
            .confirmationDialog(
                "",
                isPresented: Binding(get: { asking.map { !Self.hasPage($0) } ?? false },
                                     set: { if !$0 { asking = nil } }),
                titleVisibility: .hidden,
                presenting: asking
            ) { ask in
                Button("Hear an episode about \(ask.subject)") { play(ask.tile) }
                Button("Cancel", role: .cancel) {}
            }
            .sheet(isPresented: Binding(get: { asking.map { Self.hasPage($0) } ?? false },
                                        set: { if !$0 { asking = nil } })) {
                if let ask = asking, let quote = ask.quote, !Self.isGame(ask.tile) {
                    StockView(quote: quote, play: play)
                        .environmentObject(model)
                        .presentationDetents([.large])
                        .presentationDragIndicator(.visible)
                        .presentationCornerRadius(24)
                } else if let ask = asking {
                    // Its wait is its two teams, whatever the sport (§1019).
                    MatchupView(tile: ask.tile, play: { model.play($0, fromMatchup: true) })
                        .environmentObject(model)
                        .presentationDetents([.large])
                        .presentationDragIndicator(.visible)
                        .presentationCornerRadius(24)
                }
            }
    }
}
