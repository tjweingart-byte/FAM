import SwiftUI

/// **A price card grows into its stock page** (§887; the web's `openStock`
/// / `drawStock`, `screen-stock`). The owner, 12.13.26: "Build option 2" of
/// ten for the popup that "looks terrible".
///
/// Top to bottom: the ticker, name, price and the day's move as the card
/// said them; the chart - 1D, 1W, 1M, 6M pills over a line with prices on
/// the left and times along the bottom, and a dot to drag that reads the
/// price at a moment into a bubble and the header (§892, the owner
/// 12.14.26: "Build option 1"; the web's `stockChartHTML`); the day's range; the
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
    /// The range picked, "" for the page's first (the day when it has it).
    @State private var range = ""
    /// The moment the dot is on; nil for the line's last point.
    @State private var index: Int?

    private var price: Double { page?.quote?.price ?? quote.price }
    private var change: Double { page?.quote?.change ?? quote.change }
    private var up: Bool { change >= 0 }

    private static let since = ["1D": "today", "1W": "past week", "1M": "past month", "6M": "past 6 months"]

    /// The line drawn: the picked range, else the day, else the month.
    private var current: (key: String, line: StockRange)? {
        let offered = page?.offered ?? []
        return offered.first { $0.key == range } ?? offered.first { $0.key == "1D" }
            ?? offered.first { $0.key == "1M" } ?? offered.first
    }

    /// The point the dot is on and its move from the range's start; nil
    /// when there is no line.
    private var reading: (price: Double, stamp: Double, move: Double, last: Bool)? {
        guard let cur = current, let lastPoint = cur.line.points.last else { return nil }
        let n = cur.line.points.count
        let at = min(max(index ?? n - 1, 0), n - 1)
        let point = cur.line.points[at]
        let base = cur.line.base > 0 ? cur.line.base : cur.line.points[0][1]
        let last = at == n - 1
        let shown = last ? (lastPoint[1] > 0 ? price : point[1]) : point[1]
        return (shown, point[0], (last ? lastPoint[1] : point[1]) - base, last)
    }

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
        Text(Self.money(reading?.price ?? price))
            .font(FAMFont.mono(32, bold: true))
            .foregroundStyle(FAMColor.text)
            .fixedSize()
    }

    @ViewBuilder
    private var move: some View {
        if let r = reading, let cur = current {
            // The range's move, from its start (the day's from the
            // previous close, as the card's is).
            let base = cur.line.base > 0 ? cur.line.base : cur.line.points[0][1]
            let rose = r.move >= 0
            let pct = base > 0 ? abs(r.move) / base * 100 : 0
            Text((rose ? "\u{25B2} +" : "\u{25BC} \u{2212}") + LiveCardText.twoPlaces(abs(r.move))
                 + " (" + LiveCardText.twoPlaces(pct) + "%)")
                .font(FAMFont.mono(15, bold: true))
                .foregroundStyle(rose ? LiveCardColor.up : LiveCardColor.down)
                .fixedSize()
                .accessibilityLabel((rose ? "up " : "down ") + LiveCardText.twoPlaces(pct) + " percent")
        } else {
            Text((up ? "\u{25B2} " : "\u{25BC} ") + LiveCardText.twoPlaces(abs(change)) + "%")
                .font(FAMFont.mono(15, bold: true))
                .foregroundStyle(up ? LiveCardColor.up : LiveCardColor.down)
                .accessibilityLabel((up ? "up " : "down ") + LiveCardText.twoPlaces(abs(change)) + " percent")
        }
    }

    /// As the card says it: the time read, "At close", or "Fri close" -
    /// and the range's span; while the dot is off the end, its moment and
    /// what the move is measured from.
    private var when: String {
        let said = LiveCardText.asOf(quote)
        let card = quote.open && !said.isEmpty ? "As of " + said : said
        guard let cur = current, let r = reading else { return card }
        if r.last { return (card.isEmpty ? "" : card + " \u{00B7} ") + (Self.since[cur.key] ?? "") }
        let from = cur.key == "1D" ? "prev close" : StockTime.format(cur.line.points[0][0], cur.key)
        return StockTime.format(r.stamp, cur.key, long: true) + " \u{00B7} since " + from
    }

    // MARK: - The chart (§892)

    @ViewBuilder
    private var chart: some View {
        VStack(spacing: 10) {
            if let cur = current {
                let offered = page?.offered ?? []
                if offered.count > 1 {
                    HStack(spacing: 4) {
                        ForEach(offered.map { $0.key }, id: \.self) { key in
                            let on = key == cur.key
                            Button {
                                range = key
                                index = nil
                            } label: {
                                Text(key)
                                    .font(FAMFont.mono(13, bold: true))
                                    .foregroundStyle(on ? FAMColor.surface : FAMColor.textMuted)
                                    .frame(maxWidth: .infinity, minHeight: 36)
                                    .background(on ? FAMColor.text : Color.clear, in: Capsule())
                                    .contentShape(Capsule())
                            }
                            .buttonStyle(.plain)
                            .accessibilityLabel(StockTime.names[key] ?? key)
                            .accessibilityAddTraits(on ? .isSelected : [])
                        }
                    }
                    .padding(4)
                    .background(FAMColor.border, in: Capsule())
                    .padding(.horizontal, 6)
                }
                StockChart(line: cur.line, key: cur.key, index: $index)
                    .frame(height: 210)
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
            : "The chart arrives with the next markets read."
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

/// A stock page's line (§892; the web's `stockChartHTML` and
/// `stockPoint`): prices on the left, times along the bottom, faint
/// gridlines, a fill coloured by the range's way. Dragging anywhere on it
/// moves the dot to that moment; a bubble over the dot says the price and
/// time, and the page's header follows `index`.
struct StockChart: View {
    let line: StockRange
    let key: String
    @Binding var index: Int?

    private let left: CGFloat = 46
    private let right: CGFloat = 8
    private let top: CGFloat = 40
    private let bottom: CGFloat = 24

    var body: some View {
        GeometryReader { geo in
            let pts = line.points
            let n = pts.count
            let scale = StockScale(values: pts.map { $0[1] })
            let w = geo.size.width
            let h = geo.size.height
            let plotW = max(1, w - left - right)
            let plotH = max(1, h - top - bottom)
            let span = max(scale.high - scale.low, 0.0001)
            let x: (Int) -> CGFloat = { i in left + plotW * CGFloat(i) / CGFloat(max(1, n - 1)) }
            let y: (Double) -> CGFloat = { v in top + plotH * CGFloat((scale.high - v) / span) }
            let at = min(max(index ?? n - 1, 0), n - 1)
            let base = line.base > 0 ? line.base : pts[0][1]
            let colour = pts[n - 1][1] >= base ? LiveCardColor.up : LiveCardColor.down
            let dot = pts[at][1] >= base ? LiveCardColor.up : LiveCardColor.down
            let stroke = Path { p in
                for i in pts.indices {
                    let point = CGPoint(x: x(i), y: y(pts[i][1]))
                    if i == 0 { p.move(to: point) } else { p.addLine(to: point) }
                }
            }
            ZStack(alignment: .topLeading) {
                ForEach(scale.ticks, id: \.self) { t in
                    Path { p in
                        p.move(to: CGPoint(x: left, y: y(t)))
                        p.addLine(to: CGPoint(x: w - right, y: y(t)))
                    }
                    .stroke(FAMColor.text.opacity(0.08), lineWidth: 1)
                    Text(scale.label(t))
                        .font(FAMFont.mono(10.5))
                        .foregroundStyle(FAMColor.textMuted)
                        .lineLimit(1)
                        .frame(width: left - 7, alignment: .trailing)
                        .position(x: (left - 7) / 2, y: y(t))
                }
                ForEach(StockTime.ticks(pts, key)) { tick in
                    Text(tick.label)
                        .font(FAMFont.mono(10.5))
                        .foregroundStyle(FAMColor.textMuted)
                        .lineLimit(1)
                        .fixedSize()
                        .position(x: x(tick.id), y: h - 9)
                }
                Path { p in
                    p.addPath(stroke)
                    p.addLine(to: CGPoint(x: x(n - 1), y: h - bottom))
                    p.addLine(to: CGPoint(x: x(0), y: h - bottom))
                    p.closeSubpath()
                }
                .fill(LinearGradient(colors: [colour.opacity(0.28), colour.opacity(0)],
                                     startPoint: .top, endPoint: .bottom))
                stroke.stroke(colour, style: StrokeStyle(lineWidth: 2.2, lineCap: .round, lineJoin: .round))
                Path { p in
                    p.move(to: CGPoint(x: x(at), y: top))
                    p.addLine(to: CGPoint(x: x(at), y: h - bottom))
                }
                .stroke(FAMColor.text.opacity(0.45), style: StrokeStyle(lineWidth: 1, dash: [3, 4]))
                Circle()
                    .fill(dot.opacity(0.22))
                    .frame(width: 22, height: 22)
                    .position(x: x(at), y: y(pts[at][1]))
                Circle()
                    .fill(dot)
                    .overlay(Circle().stroke(FAMColor.text, lineWidth: 2))
                    .frame(width: 11, height: 11)
                    .position(x: x(at), y: y(pts[at][1]))
                VStack(spacing: 0) {
                    Text(StockView.money(pts[at][1])).font(FAMFont.mono(11.5, bold: true))
                    Text(StockTime.format(pts[at][0], key)).font(FAMFont.mono(11)).opacity(0.72)
                }
                .foregroundStyle(FAMColor.surface)
                .padding(.horizontal, 9)
                .padding(.vertical, 3)
                .background(FAMColor.text, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
                .fixedSize()
                .position(x: min(max(x(at), 52), w - 52), y: 17)
            }
            .contentShape(Rectangle())
            .gesture(DragGesture(minimumDistance: 0).onChanged { drag in
                let i = Int(((drag.location.x - left) / plotW * CGFloat(n - 1)).rounded())
                let moved = min(max(i, 0), n - 1)
                if moved != index { index = moved }
            })
            .accessibilityElement(children: .ignore)
            .accessibilityLabel("Price over time")
            .accessibilityValue(StockView.money(pts[at][1]) + ", " + StockTime.format(pts[at][0], key, long: true))
            .accessibilityAdjustableAction { direction in
                switch direction {
                case .increment: index = min(at + 1, n - 1)
                case .decrement: index = max(at - 1, 0)
                default: break
                }
            }
        }
    }
}

/// The left axis: four or so round prices spanning the line, a little
/// beyond its high and low.
struct StockScale {
    let low: Double
    let high: Double
    let step: Double
    let ticks: [Double]

    init(values: [Double]) {
        let lo0 = values.min() ?? 0, hi0 = values.max() ?? 1
        let spread = hi0 - lo0
        let pad = spread > 0 ? spread * 0.06 : 1
        let lo = lo0 - pad, hi = hi0 + pad
        let raw = (hi - lo) / 4
        let mag = pow(10, floor(log10(raw)))
        let step = [1, 2, 2.5, 5, 10].map { $0 * mag }.first { $0 >= raw } ?? raw
        self.step = step
        low = floor(lo / step) * step
        high = ceil(hi / step) * step
        var marks: [Double] = []
        var v = low
        while v <= high + step / 1000 {
            marks.append(v)
            v += step
        }
        ticks = marks
    }

    func label(_ v: Double) -> String {
        step < 1 ? String(format: "%.2f", v) : String(format: "%.0f", v)
    }
}

/// A bottom-axis label and the point it sits under.
struct StockTick: Identifiable {
    let id: Int
    let label: String
}

/// Times as the market keeps them: an in-day line in New York's clock, a
/// daily close by its date (the web's `stockWhen` and `stockTicks`).
enum StockTime {
    static let names = ["1D": "Day", "1W": "Week", "1M": "Month", "6M": "6 months"]

    static func intraday(_ key: String) -> Bool { key == "1D" || key == "1W" }

    static func zone(_ key: String) -> TimeZone {
        (intraday(key) ? TimeZone(identifier: "America/New_York") : TimeZone(identifier: "UTC")) ?? .current
    }

    private static func formatter(_ key: String, _ pattern: String) -> DateFormatter {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.timeZone = zone(key)
        f.dateFormat = pattern
        return f
    }

    static func format(_ stamp: Double, _ key: String, long: Bool = false) -> String {
        let pattern: String
        switch (intraday(key), long) {
        case (true, false): pattern = key == "1D" ? "h:mm a" : "EEE h:mm a"
        case (true, true): pattern = "EEE, MMM d, h:mm a"
        case (false, false): pattern = "MMM d"
        case (false, true): pattern = "EEE, MMM d, yyyy"
        }
        let said = formatter(key, pattern).string(from: Date(timeIntervalSince1970: stamp))
        return intraday(key) && long ? said + " ET" : said
    }

    /// Where the bottom axis is labelled: each even hour, each session,
    /// each week, each month - wherever the line crosses one.
    static func ticks(_ pts: [[Double]], _ key: String) -> [StockTick] {
        guard pts.count > 1 else { return [] }
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = zone(key)
        let pattern = ["1D": "h a", "1W": "EEE", "1M": "MMM d"][key] ?? "MMM"
        let f = formatter(key, pattern)
        func part(_ p: [Double]) -> Int {
            let d = Date(timeIntervalSince1970: p[0])
            switch key {
            case "1D": return calendar.component(.hour, from: d) / 2
            case "1W": return calendar.component(.day, from: d)
            case "1M": return Int(floor((p[0] / 86400 + 3) / 7))
            default: return calendar.component(.month, from: d)
            }
        }
        let n = Double(pts.count)
        var out: [StockTick] = []
        for i in 1..<pts.count where part(pts[i]) != part(pts[i - 1]) {
            if Double(i) > n * 0.04 && Double(i) < n * 0.97 {
                out.append(StockTick(id: i, label: f.string(from: Date(timeIntervalSince1970: pts[i][0]))))
            }
        }
        return out
    }
}
