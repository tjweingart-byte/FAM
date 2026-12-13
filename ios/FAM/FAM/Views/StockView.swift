import SwiftUI

/// **A price card grows into its stock page** (§887; the web's `openStock`
/// / `drawStock`, `screen-stock`). The owner, 12.13.26: "Build option 2" of
/// ten for the popup that "looks terrible".
///
/// Top to bottom: the ticker, name, price and the day's move as the card
/// said them; a month of daily closes as a line; the day's range; the
/// day's figures (open, previous close, high, low, volume); the one button
/// that plays (a tap only, `rule:player-no-autogen`); Tiingo's credit
/// (`rule:tiingo-credit`). Everything past the header comes from
/// `GET /api/live/stock`, which reads the server's memory and never a
/// provider (`rule:sweep-on-demand`); a figure it did not read is a dash,
/// never made up (`rule:live-facts`).
///
/// Heights are floors (`rule:large-text`): the figures wrap, never clip.
struct StockView: View {
    @EnvironmentObject private var model: AppModel
    @Environment(\.dismiss) private var dismiss

    let quote: StockQuote
    let play: (Tile) -> Void

    @State private var page: StockPage?
    @State private var failed = false

    private var price: Double { page?.quote?.price ?? quote.price }
    private var change: Double { page?.quote?.change ?? quote.change }
    private var up: Bool { change >= 0 }

    var body: some View {
        VStack(spacing: 0) {
            topBar
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    header
                    chart
                    if let figures = page?.quote {
                        range(figures)
                        today(figures)
                    }
                    playButton
                    Text("Market data powered by Tiingo.")
                        .font(FAMFont.mono(10))
                        .foregroundStyle(FAMColor.textFaint)
                        .frame(maxWidth: .infinity)
                }
                .padding(.horizontal, 16)
                .padding(.top, 8)
                .padding(.bottom, 28)
            }
        }
        .background(FAMColor.page.ignoresSafeArea())
        .task { await load() }
    }

    private func load() async {
        do {
            page = try await model.api.stock(symbol: quote.symbol)
            failed = false
        } catch {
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
            Text("STOCK")
                .font(FAMFont.mono(11))
                .tracking(1.1)
                .foregroundStyle(FAMColor.textMuted)
        }
        .padding(.horizontal, 8)
        .padding(.top, 6)
    }

    // MARK: - The header: the card's own figures

    private var header: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(quote.symbol)
                    .font(FAMFont.mono(12))
                    .tracking(1)
                    .foregroundStyle(FAMColor.textMuted)
                    .fixedSize()
                Text(quote.name.isEmpty ? quote.symbol : quote.name)
                    .font(FAMFont.heading(21, .semibold))
                    .foregroundStyle(FAMColor.text)
                    .fixedSize(horizontal: false, vertical: true)
            }
            ViewThatFits(in: .horizontal) {
                HStack(alignment: .firstTextBaseline, spacing: 12) { bigPrice; move }
                VStack(alignment: .leading, spacing: 4) { bigPrice; move }
            }
            Text(when)
                .font(FAMFont.mono(11.5))
                .foregroundStyle(FAMColor.textMuted)
        }
        .padding(16)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(FAMColor.surface, in: RoundedRectangle(cornerRadius: 20, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 20, style: .continuous).stroke(FAMColor.border, lineWidth: 1))
        .accessibilityElement(children: .combine)
    }

    private var bigPrice: some View {
        Text(Self.money(price))
            .font(FAMFont.mono(32, bold: true))
            .foregroundStyle(FAMColor.text)
            .fixedSize()
    }

    private var move: some View {
        Text((up ? "\u{25B2} " : "\u{25BC} ") + LiveCardText.twoPlaces(abs(change)) + "%")
            .font(FAMFont.mono(15, bold: true))
            .foregroundStyle(up ? LiveCardColor.up : LiveCardColor.down)
            .accessibilityLabel((up ? "up " : "down ") + LiveCardText.twoPlaces(abs(change)) + " percent")
    }

    /// As the card says it: the time read, "At close", or "Fri close".
    private var when: String {
        let said = LiveCardText.asOf(quote)
        return quote.open && !said.isEmpty ? "As of " + said : said
    }

    // MARK: - The month's line

    @ViewBuilder
    private var chart: some View {
        let closes = page?.closes ?? []
        VStack(spacing: 4) {
            if closes.count >= 2 {
                StockLine(points: closes.map { $0[1] })
                    .frame(height: 150)
                    .accessibilityLabel("A month of closing prices, from \(Self.money(closes.first![1])) to \(Self.money(closes.last![1]))")
                HStack {
                    Text(Self.day(closes.first![0]))
                    Spacer(minLength: 6)
                    Text("Month high \(Self.money(closes.map { $0[1] }.max() ?? 0)) \u{00B7} low \(Self.money(closes.map { $0[1] }.min() ?? 0))")
                        .multilineTextAlignment(.center)
                    Spacer(minLength: 6)
                    Text(Self.day(closes.last![0]))
                }
                .font(FAMFont.mono(10.5))
                .foregroundStyle(FAMColor.textFaint)
                .padding(.horizontal, 8)
            } else {
                Text(waiting)
                    .font(FAMFont.mono(11.5))
                    .foregroundStyle(FAMColor.textMuted)
                    .multilineTextAlignment(.center)
                    .frame(maxWidth: .infinity, minHeight: 120)
                    .padding(.horizontal, 18)
            }
        }
        .padding(.vertical, 12)
        .padding(.horizontal, 6)
        .background(FAMColor.surface, in: RoundedRectangle(cornerRadius: 20, style: .continuous))
    }

    /// What an empty chart promises: only what will come.
    private var waiting: String {
        if failed { return "The chart could not be read just now." }
        guard let page else { return "" }
        return page.why == "off" ? "No chart is read for this company."
            : "The month\u{2019}s chart arrives with the next markets read."
    }

    // MARK: - The day's range and figures

    @ViewBuilder
    private func range(_ f: StockPage.Figures) -> some View {
        if let low = f.low, let high = f.high, high > low {
            VStack(alignment: .leading, spacing: 10) {
                label("Day\u{2019}s range")
                GeometryReader { geo in
                    let at = max(0, min(1, (price - low) / (high - low)))
                    ZStack(alignment: .leading) {
                        Capsule().fill(FAMColor.border).frame(height: 6)
                        Circle()
                            .fill(FAMColor.text)
                            .overlay(Circle().stroke(FAMColor.surface, lineWidth: 3))
                            .frame(width: 14, height: 14)
                            .offset(x: at * (geo.size.width - 14))
                    }
                    .frame(maxHeight: .infinity)
                }
                .frame(height: 14)
                HStack {
                    Text(Self.money(low))
                    Spacer()
                    Text(Self.money(high))
                }
                .font(FAMFont.mono(12.5))
                .foregroundStyle(FAMColor.text)
            }
            .padding(.horizontal, 16)
            .padding(.vertical, 14)
            .background(FAMColor.surface, in: RoundedRectangle(cornerRadius: 20, style: .continuous))
            .accessibilityElement(children: .ignore)
            .accessibilityLabel("Day's range \(Self.money(low)) to \(Self.money(high))")
        }
    }

    private func today(_ f: StockPage.Figures) -> some View {
        let rows: [(String, String)] = [
            ("Open", Self.money(f.openPrice)), ("Prev close", Self.money(f.prevClose)),
            ("High", Self.money(f.high)), ("Low", Self.money(f.low)),
            ("Volume", Self.volume(f.volume)),
            ("Change", (up ? "+" : "\u{2212}") + LiveCardText.twoPlaces(abs(change)) + "%"),
        ]
        return VStack(alignment: .leading, spacing: 0) {
            label("Today").padding(.bottom, 10)
            LazyVGrid(columns: [GridItem(.flexible(), spacing: 16), GridItem(.flexible())], spacing: 0) {
                ForEach(rows, id: \.0) { row in
                    VStack(spacing: 0) {
                        Divider().overlay(FAMColor.border)
                        HStack(alignment: .firstTextBaseline) {
                            Text(row.0).font(FAMFont.body(13.5)).foregroundStyle(FAMColor.textMuted)
                            Spacer(minLength: 6)
                            Text(row.1).font(FAMFont.mono(13.5, bold: true)).foregroundStyle(FAMColor.text)
                        }
                        .padding(.vertical, 9)
                        .accessibilityElement(children: .combine)
                    }
                }
            }
        }
        .padding(.horizontal, 16)
        .padding(.top, 14)
        .padding(.bottom, 4)
        .background(FAMColor.surface, in: RoundedRectangle(cornerRadius: 20, style: .continuous))
    }

    private func label(_ text: String) -> some View {
        Text(text.uppercased())
            .font(FAMFont.mono(10.5))
            .tracking(1)
            .foregroundStyle(FAMColor.textMuted)
            .accessibilityAddTraits(.isHeader)
    }

    // MARK: - The one button

    private var playButton: some View {
        Button {
            dismiss()
            play(quote.tile)
        } label: {
            HStack(spacing: 10) {
                Image(systemName: "play.fill").font(.system(size: 14, weight: .bold))
                Text("Hear what moved \(quote.name.isEmpty ? quote.symbol : quote.name)")
                    .font(FAMFont.body(16, .semibold))
                    .multilineTextAlignment(.center)
            }
            .foregroundStyle(FAMColor.ink)
            .padding(.horizontal, 16)
            .frame(maxWidth: .infinity, minHeight: 50)
            .background(FAMColor.copper, in: Capsule())
        }
        .buttonStyle(.press)
        .padding(.top, 2)
    }

    // MARK: - Words

    static func money(_ value: Double?) -> String {
        guard let value, value != 0 else { return "\u{2014}" }
        return value.formatted(.number.precision(.fractionLength(2)))
    }

    static func volume(_ value: Double?) -> String {
        guard let v = value, v > 0 else { return "\u{2014}" }
        if v >= 1e9 { return String(format: "%.2fB", v / 1e9) }
        if v >= 1e6 { return String(format: "%.1fM", v / 1e6) }
        if v >= 1e3 { return String(format: "%.1fK", v / 1e3) }
        return String(Int(v))
    }

    static func day(_ stamp: Double) -> String {
        var style = Date.FormatStyle.dateTime.month(.abbreviated).day()
        style.timeZone = TimeZone(identifier: "UTC") ?? .current
        return Date(timeIntervalSince1970: stamp).formatted(style)
    }
}

/// The month's closes as a line over a fading fill, coloured by the
/// month's way, the last point marked (the web's `stockChartHTML`).
struct StockLine: View {
    let points: [Double]

    var body: some View {
        GeometryReader { geo in
            let pad: CGFloat = 10
            let low = points.min() ?? 0, high = points.max() ?? 1
            let span = (high - low) == 0 ? 1 : high - low
            let colour = (points.last ?? 0) >= (points.first ?? 0) ? LiveCardColor.up : LiveCardColor.down
            let place: (Int) -> CGPoint = { i in
                let x = pad + (geo.size.width - 2 * pad) * (points.count == 1 ? 1 : CGFloat(i) / CGFloat(points.count - 1))
                let y = pad + (geo.size.height - 2 * pad) * CGFloat(1 - (points[i] - low) / span)
                return CGPoint(x: x, y: y)
            }
            let line = Path { p in
                for i in points.indices {
                    if i == 0 { p.move(to: place(i)) } else { p.addLine(to: place(i)) }
                }
            }
            ZStack(alignment: .topLeading) {
                Path { p in
                    p.addPath(line)
                    p.addLine(to: CGPoint(x: place(points.count - 1).x, y: geo.size.height - 2))
                    p.addLine(to: CGPoint(x: place(0).x, y: geo.size.height - 2))
                    p.closeSubpath()
                }
                .fill(LinearGradient(colors: [colour.opacity(0.28), colour.opacity(0)],
                                     startPoint: .top, endPoint: .bottom))
                line.stroke(colour, style: StrokeStyle(lineWidth: 2.2, lineCap: .round, lineJoin: .round))
                Circle()
                    .fill(colour)
                    .frame(width: 8, height: 8)
                    .position(place(points.count - 1))
            }
        }
    }
}
