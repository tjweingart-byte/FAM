import SwiftUI

/// **A game card opens its matchup page** (§865-§866; the web's
/// `openMatchup` / `drawMatchup`, `screen-matchup`). The owner: the popup
/// "looks terrible"; option 9 of ten, "the tile grows into a matchup
/// page", with "the teams records, the odds and the betting line of the
/// game, and ... player stats underneath (not other games happening
/// tonight)".
///
/// Top to bottom: both sides (logo, short name, record) with the start,
/// score, or Live/Final between them; Polymarket's Spread / To win / Total
/// before the game only (`rule:forecast-beside`); the one button that
/// plays the game's episode (a tap only, `rule:player-no-autogen`); then
/// the season sections the sweep read - leaders, a side's top three, team
/// figures as bars. Everything comes from `GET /api/live/matchup`, which
/// reads the server's memory and never a provider (`rule:sweep-on-demand`).
///
/// Heights are floors and the side columns give way before the middle
/// (`rule:large-text`): at the largest text a name wraps, never clips.
struct MatchupView: View {
    @EnvironmentObject private var model: AppModel
    @Environment(\.dismiss) private var dismiss

    let tile: Tile
    let play: (Tile) -> Void

    @State private var page: MatchupPage?
    /// The middle column's width (§875): fixed, so a live game's clock
    /// ("Live · 2:37 - 2nd Quarter") wraps inside it rather than squeezing
    /// both names to a letter a line.
    @ScaledMetric(relativeTo: .body) private var middleWidth: CGFloat = 118
    @State private var failed = false

    private var card: ScoreCard? { tile.card }

    var body: some View {
        VStack(spacing: 0) {
            topBar
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    if let card {
                        header(card)
                        odds(card)
                        playButton(card)
                    }
                    ForEach(Array((page?.sections ?? []).enumerated()), id: \.offset) { _, section in
                        sectionView(section)
                    }
                    empty
                }
                .padding(.horizontal, 16)
                .padding(.bottom, 28)
            }
        }
        .background(FAMColor.page.ignoresSafeArea())
        .task { await load() }
    }

    // MARK: - Loading

    private func load() async {
        guard let card, !card.home.isEmpty, !card.away.isEmpty else { return }
        do {
            page = try await model.api.matchup(home: card.home, away: card.away)
            failed = false
        } catch {
            // A failed read says so; the episode still plays (the web's
            // "Season stats couldn't load. The episode still can.").
            failed = true
        }
    }

    // MARK: - The top bar

    private var topBar: some View {
        HStack {
            Button { dismiss() } label: {
                Image(systemName: "chevron.down")
                    .font(.system(size: 17, weight: .semibold))
                    .foregroundStyle(FAMColor.text)
                    .frame(minWidth: 44, minHeight: 44)
            }
            .buttonStyle(.press)
            .accessibilityLabel("Close")
            Spacer()
            if let tag = LeagueTag.of(tile.league) {
                Text(tag.short.uppercased())
                    .font(FAMFont.mono(11))
                    .tracking(1.1)
                    .foregroundStyle(FAMColor.textMuted)
                    .lineLimit(1)
            }
        }
        .padding(.horizontal, 8)
        .padding(.top, 6)
    }

    // MARK: - The header: both sides and where the game stands

    private func header(_ card: ScoreCard) -> some View {
        VStack(spacing: 8) {
            // The league across the top of the header (`.mu-sport`, the
            // owner 12.16.26: NCAAF / NCAAM / NCAAW, and every pro league's
            // abbreviation).
            if let tag = LeagueTag.of(tile.league) {
                Text(tag.short)
                    .monoLabel(11, color: FAMColor.copper, tracking: 11 * 0.08)
                    .lineLimit(1)
                    .padding(.horizontal, 10)
                    .padding(.vertical, 3)
                    .background(FAMColor.text.opacity(0.08), in: Capsule())
                    .padding(.top, -4)
                    .accessibilityLabel(tag.long)
            }
            sides(card)
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 16)
        .background(FAMColor.surface, in: RoundedRectangle(cornerRadius: 20, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 20, style: .continuous).stroke(FAMColor.border, lineWidth: 1))
        .shadow(color: .black.opacity(0.18), radius: 12, y: 6)
        .padding(.top, 8)
        .accessibilityElement(children: .combine)
    }

    /// Both sides and where the game stands, under the league's pill.
    private func sides(_ card: ScoreCard) -> some View {
        HStack(alignment: .top, spacing: 8) {
            side(name: card.away, logo: card.awayLogo, record: page?.awayRecord ?? "")
            middle(card)
                .frame(width: middleWidth)
            side(name: card.home, logo: card.homeLogo, record: page?.homeRecord ?? "")
        }
    }

    private func shortName(_ name: String, _ abbr: String, _ fromPage: String?) -> String {
        LiveCardText.teamShort(name, abbr.isEmpty ? (fromPage ?? "") : abbr)
    }

    /// A side: its logo over its **full** name and record (§875, the
    /// owner: "The full names of the teams should always be visible").
    /// The name wraps between words, up to three lines, and shrinks a
    /// little before a long single word would break; the middle column has
    /// a fixed width, so a live clock never takes the names' room (§874's
    /// "D / E / ..." on a live game).
    private func side(name: String, logo: String, record: String) -> some View {
        VStack(spacing: 6) {
            TeamMark(name: name, logo: logo, size: 44)
            Text(name)
                .font(FAMFont.body(15, .semibold))
                .foregroundStyle(FAMColor.text)
                .lineLimit(3)
                .minimumScaleFactor(0.75)
                .fixedSize(horizontal: false, vertical: true)
            Text(record.isEmpty ? " " : record)
                .font(FAMFont.mono(12.5))
                .foregroundStyle(FAMColor.textMuted)
                .lineLimit(1)
                .minimumScaleFactor(0.8)
                .accessibilityLabel(record.isEmpty ? "" : "record \(record)")
        }
        .multilineTextAlignment(.center)
        .frame(maxWidth: .infinity, alignment: .top)
    }

    /// The score, or Live / Final where a score is withheld as too old -
    /// never the start time for a game already on (§866) - or, before it,
    /// the time and under it the line ("NYY −1.5") or the day.
    @ViewBuilder
    private func middle(_ card: ScoreCard) -> some View {
        let live = card.state == "live"
        VStack(spacing: 3) {
            if card.scored, let away = card.awayScore, let home = card.homeScore {
                Text("\(away) \u{2013} \(home)")
                    .font(FAMFont.mono(19, bold: true))
                    .monospacedDigit()
                    .foregroundStyle(FAMColor.text)
                    .fixedSize()
                Text(live ? (card.detail.isEmpty ? "Live" : "Live \u{00B7} \(card.detail)") : "Final")
                    .font(FAMFont.mono(12))
                    .foregroundStyle(live ? FAMColor.coral : FAMColor.textMuted)
                    .lineLimit(3)
                    .fixedSize(horizontal: false, vertical: true)
                    .multilineTextAlignment(.center)
            } else if live || card.state == "final" {
                Text(live ? "Live" : "Final")
                    .font(FAMFont.mono(17, bold: true))
                    .foregroundStyle(live ? FAMColor.coral : FAMColor.text)
                    .fixedSize()
                if live, !card.detail.isEmpty {
                    Text(card.detail)
                        .font(FAMFont.mono(12))
                        .foregroundStyle(FAMColor.textMuted)
                        .lineLimit(2)
                        .multilineTextAlignment(.center)
                }
            } else {
                let start = LiveCardText.start(card.startsUtc, at: card.startsAt)
                let space = start.firstIndex(of: " ")
                Text(space.map { String(start[start.index(after: $0)...]) } ?? start)
                    .font(FAMFont.mono(17, bold: true))
                    .foregroundStyle(FAMColor.text)
                    .fixedSize()
                let under = spread(card).isEmpty ? (space.map { String(start[..<$0]) } ?? "") : spread(card)
                if !under.isEmpty {
                    Text(under)
                        .font(FAMFont.mono(12))
                        .foregroundStyle(FAMColor.textMuted)
                        .fixedSize()
                }
            }
        }
    }

    // MARK: - The betting line (before the game only)

    /// Polymarket's prices, the page's own read first, then the card's;
    /// none once the game has started (`rule:forecast-beside`).
    private func prices(_ card: ScoreCard) -> GameOdds? {
        guard card.state == "scheduled" else { return nil }
        return page?.odds ?? card.odds
    }

    /// "NYY -1.5" with a true minus sign.
    private func spread(_ card: ScoreCard) -> String {
        guard let raw = prices(card)?.spread, !raw.isEmpty else { return "" }
        let s = priced(raw, card)
        if s.hasPrefix("-") { return "\u{2212}" + s.dropFirst() }
        return s.replacingOccurrences(of: " -", with: " \u{2212}")
    }

    /// A side's name at the start of a price as its abbreviation
    /// ("Nuggets -1.5" -> "DEN -1.5", §872): a full name pushed the Total
    /// off a narrow page.
    private func priced(_ words: String, _ card: ScoreCard) -> String {
        for (full, abbr) in [(card.away, shortName(card.away, card.awayAbbr, page?.awayAbbr)),
                             (card.home, shortName(card.home, card.homeAbbr, page?.homeAbbr))] {
            guard !full.isEmpty, !abbr.isEmpty else { continue }
            let nickname = full.split(separator: " ").last.map(String.init) ?? ""
            for name in [full, nickname] where !name.isEmpty {
                if words.lowercased().hasPrefix(name.lowercased()) {
                    return abbr + words.dropFirst(name.count)
                }
            }
        }
        return words
    }

    @ViewBuilder
    private func odds(_ card: ScoreCard) -> some View {
        if let odds = prices(card),
           !(odds.spread ?? "").isEmpty || odds.winPercent != nil || !(odds.total ?? "").isEmpty {
            let toWin: String = {
                guard let f = odds.favourite, !f.isEmpty, let p = odds.winPercent else { return "\u{2014}" }
                return "\(priced(f, card)) \(p)%"
            }()
            VStack(alignment: .leading, spacing: 6) {
                HStack(spacing: 0) {
                    oddsCell("Spread", spread(card).isEmpty ? "\u{2014}" : spread(card))
                    Rectangle().fill(FAMColor.border).frame(width: 1)
                    oddsCell("To win", toWin)
                    Rectangle().fill(FAMColor.border).frame(width: 1)
                    oddsCell("Total", (odds.total ?? "").isEmpty ? "\u{2014}" : odds.total ?? "")
                }
                .fixedSize(horizontal: false, vertical: true)
                .overlay(RoundedRectangle(cornerRadius: 16, style: .continuous).stroke(FAMColor.border, lineWidth: 1))
                Text("Polymarket\u{2019}s prices before the game \u{2014} a forecast, not a result")
                    .font(FAMFont.mono(10))
                    .foregroundStyle(FAMColor.textFaint)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.horizontal, 2)
            }
            .padding(.top, 10)
            .accessibilityElement(children: .combine)
        }
    }

    private func oddsCell(_ label: String, _ value: String) -> some View {
        VStack(spacing: 2) {
            Text(label.uppercased())
                .font(FAMFont.mono(10))
                .tracking(0.8)
                .foregroundStyle(FAMColor.textFaint)
            Text(value)
                .font(FAMFont.mono(14, bold: true))
                .foregroundStyle(FAMColor.text)
                .lineLimit(2)
                .minimumScaleFactor(0.8)
                .multilineTextAlignment(.center)
        }
        .frame(maxWidth: .infinity)
        .padding(.vertical, 10)
        .padding(.horizontal, 6)
    }

    // MARK: - The one button

    /// `matchupPlayLabel`: the preview, the game so far, how it ended.
    private func playLabel(_ card: ScoreCard) -> String {
        switch card.state {
        case "final": return "Hear how it ended"
        case "live": return "Hear the game so far"
        default: return "Hear the preview"
        }
    }

    private func playButton(_ card: ScoreCard) -> some View {
        Button {
            dismiss()
            play(tile)
        } label: {
            HStack(spacing: 10) {
                Image(systemName: "play.fill").font(.system(size: 14, weight: .bold))
                Text(playLabel(card)).font(FAMFont.body(16, .semibold))
            }
            .foregroundStyle(FAMColor.ink)
            .frame(maxWidth: .infinity, minHeight: 50)
            .background(FAMColor.copper, in: Capsule())
        }
        .buttonStyle(.press)
        .padding(.top, 14)
        .padding(.bottom, 4)
    }

    // MARK: - Sections

    @ViewBuilder
    private func sectionView(_ section: MatchupSection) -> some View {
        switch section.kind {
        case "leaders" where !section.rows.isEmpty:
            box(section.title) {
                columns(section.unit)
                ForEach(Array(section.rows.enumerated()), id: \.offset) { i, row in
                    leaderRow(row)
                    if i < section.rows.count - 1 { Divider().overlay(FAMColor.border) }
                }
            }
        case "ranked" where !(section.home.isEmpty && section.away.isEmpty):
            box(section.title) {
                columns(section.unit)
                let n = max(section.home.count, section.away.count)
                ForEach(0..<n, id: \.self) { i in
                    HStack(alignment: .top, spacing: 12) {
                        PersonCell(person: i < section.away.count ? section.away[i] : nil, home: false)
                        Rectangle().fill(FAMColor.border).frame(width: 1)
                        PersonCell(person: i < section.home.count ? section.home[i] : nil, home: true)
                    }
                    .padding(.vertical, 14)
                    if i < n - 1 { Divider().overlay(FAMColor.border) }
                }
            }
        case "table" where !section.rows.isEmpty:
            box(section.title) {
                GoalieTable(section: section, card: card)
            }
        case "bars" where !section.rows.isEmpty:
            box(section.title) {
                columns("")
                ForEach(Array(section.rows.enumerated()), id: \.offset) { _, row in
                    BarRow(row: row)
                }
            }
        default:
            EmptyView()
        }
    }

    private func box<Content: View>(_ title: String, @ViewBuilder content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            Text(title)
                .font(FAMFont.heading(19, .semibold))
                .foregroundStyle(FAMColor.text)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.bottom, 10)
                .accessibilityAddTraits(.isHeader)
            content()
        }
        .padding(.horizontal, 14)
        .padding(.top, 16)
        .padding(.bottom, 6)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(FAMColor.surface, in: RoundedRectangle(cornerRadius: 20, style: .continuous))
        .padding(.top, 22)
    }

    /// `.mu-cols`: away logo and name, what the figures are, home's.
    @ViewBuilder
    private func columns(_ unit: String) -> some View {
        if let card {
            VStack(spacing: 0) {
                Divider().overlay(FAMColor.border)
                HStack(spacing: 8) {
                    TeamMark(name: card.away, logo: card.awayLogo, size: 24)
                    Text(shortName(card.away, card.awayAbbr, page?.awayAbbr))
                        .font(FAMFont.body(13, .semibold)).lineLimit(1)
                    Text(unit)
                        .font(FAMFont.body(13))
                        .foregroundStyle(FAMColor.textMuted)
                        .multilineTextAlignment(.center)
                        .frame(maxWidth: .infinity)
                    Text(shortName(card.home, card.homeAbbr, page?.homeAbbr))
                        .font(FAMFont.body(13, .semibold)).lineLimit(1)
                    TeamMark(name: card.home, logo: card.homeLogo, size: 24)
                }
                .foregroundStyle(FAMColor.text)
                .padding(.vertical, 8)
                Divider().overlay(FAMColor.border)
            }
            .accessibilityHidden(true)
        }
    }

    private func leaderRow(_ row: MatchupRow) -> some View {
        HStack(alignment: .top, spacing: 6) {
            PersonCell(person: row.awayPerson, home: false)
            Text(row.label)
                .font(FAMFont.body(13.5))
                .foregroundStyle(FAMColor.textMuted)
                .multilineTextAlignment(.center)
                .frame(maxWidth: 96)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxHeight: .infinity)
            PersonCell(person: row.homePerson, home: true)
        }
        .padding(.vertical, 14)
        .accessibilityElement(children: .combine)
    }

    // MARK: - No figures

    /// Only a game the reads cover, not yet read, is promised its figures
    /// (`why` "pending"); one they never cover says so plainly (§866).
    @ViewBuilder
    private var empty: some View {
        let words: String? = failed
            ? "Season stats couldn\u{2019}t load. The episode still can."
            : page.map { $0.sections.isEmpty
                ? ($0.why == "pending"
                   ? "Season stats for this game aren\u{2019}t in yet. They\u{2019}re read with the scores, a few times a day."
                   : "Season stats aren\u{2019}t available for this game.")
                : nil } ?? nil
        if let words {
            Text(words)
                .font(FAMFont.body(13.5))
                .foregroundStyle(FAMColor.textMuted)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.horizontal, 4)
                .padding(.top, 22)
        } else if page == nil {
            ProgressView()
                .frame(maxWidth: .infinity)
                .padding(.top, 28)
                .accessibilityLabel("Loading season stats")
        }
    }
}

/// A team's logo, FAM's own copy (§816), else its initials on a circle -
/// as the card's `mark` draws it.
struct TeamMark: View {
    @EnvironmentObject private var model: AppModel
    let name: String
    let logo: String
    var size: CGFloat = 26

    var body: some View {
        if let url = model.api.picture(logo) {
            AsyncImage(url: url) { phase in
                if case .success(let image) = phase {
                    image.resizable().scaledToFit()
                        .frame(width: size, height: size)
                } else {
                    initials
                }
            }
            .accessibilityHidden(true)
        } else {
            initials
        }
    }

    private var initials: some View {
        Text(LiveCardText.badge(name))
            .font(FAMFont.mono(size * 0.3, bold: true))
            .foregroundStyle(FAMColor.textMuted)
            .lineLimit(1)
            .minimumScaleFactor(0.6)
            .frame(width: size, height: size)
            .background(FAMColor.text.opacity(0.08), in: Circle())
            .accessibilityHidden(true)
    }
}

/// `.mu-p`: a shirt-number badge and the figure large, the name with its
/// position, and the line under it. The home side reads from the right.
private struct PersonCell: View {
    let person: MatchupPerson?
    let home: Bool

    var body: some View {
        VStack(alignment: home ? .trailing : .leading, spacing: 4) {
            if let p = person {
                HStack(spacing: 10) {
                    if home {
                        value(p)
                        badge(p)
                    } else {
                        badge(p)
                        value(p)
                    }
                }
                (Text(p.name).font(FAMFont.body(13.5, .semibold)).foregroundStyle(FAMColor.text)
                 + Text(p.pos.isEmpty ? "" : " " + p.pos).font(FAMFont.body(12.5)).foregroundStyle(FAMColor.textMuted))
                    .multilineTextAlignment(home ? .trailing : .leading)
                    .fixedSize(horizontal: false, vertical: true)
                if !p.sub.isEmpty {
                    Text(p.sub)
                        .font(FAMFont.body(12))
                        .foregroundStyle(FAMColor.textMuted)
                        .multilineTextAlignment(home ? .trailing : .leading)
                        .fixedSize(horizontal: false, vertical: true)
                }
            } else {
                Text("Not listed")
                    .font(FAMFont.body(12.5))
                    .foregroundStyle(FAMColor.textFaint)
            }
        }
        .frame(maxWidth: .infinity, alignment: home ? .trailing : .leading)
    }

    private func badge(_ p: MatchupPerson) -> some View {
        Text(p.number.isEmpty ? LiveCardText.badge(p.name) : "#" + p.number)
            .font(FAMFont.mono(11, bold: true))
            .foregroundStyle(FAMColor.text)
            .lineLimit(1)
            .minimumScaleFactor(0.6)
            .frame(width: 38, height: 38)
            .background(home ? FAMColor.text.opacity(0.10) : FAMColor.copper.opacity(0.28), in: Circle())
            .accessibilityHidden(true)
    }

    private func value(_ p: MatchupPerson) -> some View {
        Text(p.value)
            .font(FAMFont.heading(26, .bold))
            .foregroundStyle(FAMColor.text)
            .lineLimit(1)
            .minimumScaleFactor(0.7)
    }
}

/// `.mu-bar-row`: both figures over a bar - shared between the sides for
/// a count, each side's own half filled out of 100 for a percentage. Away
/// is the copper stripe, home the muted ink, as on the web.
private struct BarRow: View {
    let row: MatchupRow

    var body: some View {
        VStack(spacing: 8) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(row.awayFigure.isEmpty ? "\u{2014}" : row.awayFigure)
                    .font(FAMFont.body(15, .semibold))
                Text(row.label)
                    .font(FAMFont.body(13))
                    .foregroundStyle(FAMColor.textMuted)
                    .multilineTextAlignment(.center)
                    .frame(maxWidth: .infinity)
                    .fixedSize(horizontal: false, vertical: true)
                Text(row.homeFigure.isEmpty ? "\u{2014}" : row.homeFigure)
                    .font(FAMFont.body(15, .semibold))
            }
            .foregroundStyle(FAMColor.text)
            track
                .frame(height: 8)
                .accessibilityHidden(true)
        }
        .padding(.top, 10)
        .padding(.bottom, 12)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(row.label): away \(row.awayFigure), home \(row.homeFigure)")
    }

    @ViewBuilder
    private var track: some View {
        if row.kind == "pct" {
            HStack(spacing: 4) {
                half(fill: row.awayFill ?? 0, away: true)
                half(fill: row.homeFill ?? 0, away: false)
            }
        } else {
            GeometryReader { geo in
                let share = min(max((row.homeShare ?? 50) / 100, 0), 1)
                let room = max(geo.size.width - 4, 0)
                HStack(spacing: 4) {
                    Capsule().fill(FAMColor.copper).frame(width: room * (1 - share))
                    Capsule().fill(FAMColor.textMuted).frame(width: room * share)
                }
            }
        }
    }

    /// A percentage's half: away fills from the middle leftward, home from
    /// the middle rightward, each out of its own 100.
    private func half(fill: Double, away: Bool) -> some View {
        GeometryReader { geo in
            let part = geo.size.width * min(max(fill / 100, 0), 1)
            ZStack(alignment: away ? .trailing : .leading) {
                Capsule().fill(FAMColor.text.opacity(0.08))
                Capsule().fill(away ? FAMColor.copper : FAMColor.textMuted).frame(width: part)
            }
        }
    }
}

/// `.mu-table` (§871): hockey's goaltenders, a row a goalie - his team's
/// logo and name, then `columns`' figures. The name column gives way
/// first and wraps; the figures stay on one line (`rule:large-text`: at
/// the accessibility sizes each goalie's figures go under his name).
private struct GoalieTable: View {
    @Environment(\.dynamicTypeSize) private var typeSize
    let section: MatchupSection
    let card: ScoreCard?

    private var stacked: Bool { typeSize.isAccessibilitySize }

    var body: some View {
        VStack(spacing: 0) {
            Divider().overlay(FAMColor.border)
            if !stacked {
                HStack(spacing: 4) {
                    Text("GOALIE").frame(maxWidth: .infinity, alignment: .leading)
                    ForEach(Array(section.columns.enumerated()), id: \.offset) { i, c in
                        Text(c).frame(width: width(i))
                    }
                }
                .font(FAMFont.mono(10))
                .tracking(0.6)
                .foregroundStyle(FAMColor.textFaint)
                .lineLimit(1)
                .padding(.vertical, 8)
                .accessibilityHidden(true)
                Divider().overlay(FAMColor.border)
            }
            ForEach(Array(section.rows.enumerated()), id: \.offset) { i, row in
                line(row)
                if i < section.rows.count - 1 { Divider().overlay(FAMColor.border) }
            }
        }
    }

    /// The record column is the widest ("13-8-2"); the others are a few
    /// characters. Scaled with the text.
    @ScaledMetric(relativeTo: .caption) private var unit: CGFloat = 9
    private func width(_ i: Int) -> CGFloat {
        let chars: [CGFloat] = [3, 7, 4.5, 4.5, 2.5]
        return unit * (i < chars.count ? chars[i] : 4)
    }

    @ViewBuilder
    private func line(_ row: MatchupRow) -> some View {
        let home = row.side == "home"
        let name = HStack(spacing: 8) {
            if let card {
                TeamMark(name: home ? card.home : card.away, logo: home ? card.homeLogo : card.awayLogo, size: 22)
            }
            Text(row.person?.name ?? "")
                .font(FAMFont.body(13, .semibold))
                .foregroundStyle(FAMColor.text)
                .fixedSize(horizontal: false, vertical: true)
        }
        Group {
            if stacked {
                VStack(alignment: .leading, spacing: 6) {
                    name
                    ForEach(Array(zip(section.columns, row.cells).enumerated()), id: \.offset) { _, pair in
                        Text("\(pair.0) \(pair.1)")
                            .font(FAMFont.mono(12.5))
                            .foregroundStyle(FAMColor.text)
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            } else {
                HStack(spacing: 4) {
                    name.frame(maxWidth: .infinity, alignment: .leading)
                    ForEach(Array(row.cells.enumerated()), id: \.offset) { i, v in
                        Text(v)
                            .font(FAMFont.mono(12.5))
                            .foregroundStyle(FAMColor.text)
                            .lineLimit(1)
                            .minimumScaleFactor(0.8)
                            .frame(width: width(i))
                    }
                }
            }
        }
        .padding(.vertical, 11)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(([row.person?.name ?? ""] + zip(section.columns, row.cells).map { "\($0.0) \($0.1)" })
            .joined(separator: ", "))
    }
}
