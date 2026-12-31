import SwiftUI
import UIKit

// MARK: - The sealed invitation, as its sender sees it (§1017)
//
// sealed-invitation-plan.md 6.2, the friend's opening run backwards. In
// milliseconds from the name being confirmed:
//
//      0  the open envelope rises into view, the card standing out of it
//    250  the card slides down into it
//    450  the flap closes
//    650  the seal is stamped on; it lands at 800, with a light tap
//    700  the envelope flies up and off the top - when the link is ready
//   1100  the share sheet
//
// The object is the one on the message's picture (`link_preview._envelope`)
// and on the invite page (`static/invite.html`): the same units, papers,
// wax, wordmark and handwriting. `tests/test_invite_sender_1017.py` holds
// the three together.

/// One movement: when it starts and how long it takes, in milliseconds.
struct SealBeat {
    let start: Double
    let length: Double

    /// How far through it `ms` is, 0 to 1, on `curve`.
    func at(_ ms: Double, _ curve: UnitCurve) -> Double {
        curve.value(at: min(1, max(0, (ms - start) / length)))
    }
}

enum SealShow {
    static let rise = SealBeat(start: 0, length: 250)
    static let slide = SealBeat(start: 250, length: 250)
    static let flap = SealBeat(start: 450, length: 200)
    static let stamp = SealBeat(start: 650, length: 150)
    /// The envelope is sealed: it may leave from `flyFrom`, and stays here
    /// for as long as the link takes.
    static let sealed: Double = 800
    static let flyFrom: Double = 700
    static let flyLength: Double = 400
    /// Reduce Motion: the sealed envelope fades in, and is there this long
    /// before the share sheet.
    static let fade: Double = 300
    static let still: Double = 700

    static let out = UnitCurve.bezier(startControlPoint: UnitPoint(x: 0.2, y: 0.8),
                                      endControlPoint: UnitPoint(x: 0.2, y: 1))
    static let between = UnitCurve.bezier(startControlPoint: UnitPoint(x: 0.65, y: 0),
                                          endControlPoint: UnitPoint(x: 0.35, y: 1))
    static let away = UnitCurve.bezier(startControlPoint: UnitPoint(x: 0.55, y: 0),
                                       endControlPoint: UnitPoint(x: 1, y: 0.45))
}

/// The envelope at one moment. Everything on it is worked out from `ms` and
/// `flight`, so one linear animation drives the lot, and only position,
/// scale, rotation and opacity ever change.
struct SealedEnvelope: View, Animatable {
    /// The friend's first name; the sender's, or "" for none.
    let name: String
    let sender: String
    /// Points to a unit: the envelope is 280 units by 190.
    let unit: CGFloat
    /// How far up the flight takes it, in points.
    let sky: CGFloat
    var ms: Double
    /// 0 at rest, 1 gone.
    var flight: Double

    var animatableData: AnimatablePair<Double, Double> {
        get { AnimatablePair(ms, flight) }
        set {
            ms = newValue.first
            flight = newValue.second
        }
    }

    static let size = CGSize(width: 280, height: 190)
    static let seal: CGFloat = 72

    private enum Paper {
        static let flap = Color(hex: 0xF8F0DF), bottom = Color(hex: 0xF5EBD5)
        static let left = Color(hex: 0xEEE1C4), right = Color(hex: 0xE9DBBC)
        static let back = Color(hex: 0xD8C6A2), lining = Color(hex: 0xE0D0B0)
        static let writing = Color(hex: 0x3B2A20)
    }

    var body: some View {
        let rise = SealShow.rise.at(ms, SealShow.out)
        let slide = SealShow.slide.at(ms, SealShow.between)
        // 180 is open, standing up behind the card; 0 is closed.
        let turn = 180 * (1 - SealShow.flap.at(ms, SealShow.between))
        let stamp = SealShow.stamp.at(ms, .easeIn)
        let away = SealShow.away.value(at: min(1, max(0, flight)))
        ZStack(alignment: .topLeading) {
            RoundedRectangle(cornerRadius: u(8))
                .fill(Paper.back)
                .shadow(color: .black.opacity(0.42), radius: u(17), y: u(14))
            if turn > 90 { flap(turn) }
            card.offset(x: u(18), y: u(12 - 142 * (1 - slide)))
            front
            if turn <= 90 { flap(turn) }
            if ms >= SealShow.stamp.start {
                wax
                    .scaleEffect(2.4 - 1.4 * stamp)
                    .opacity(min(1, stamp * 3))
                    .offset(x: u(140 - Self.seal / 2), y: u(114 - Self.seal / 2))
            }
        }
        .frame(width: u(Self.size.width), height: u(Self.size.height), alignment: .topLeading)
        .rotationEffect(.degrees(-3))
        .scaleEffect(1 - 0.2 * away)
        .offset(y: u(240) * (1 - rise) - sky * away)
        .opacity(min(1, rise * 2))
    }

    private func u(_ units: CGFloat) -> CGFloat { units * unit }

    // MARK: The envelope

    /// Paper-toned triangles, cut to the envelope's rounded edge, and the
    /// address in handwriting.
    private var front: some View {
        ZStack(alignment: .topLeading) {
            Fold(points: [(0, 0), (0.5, 0.56), (0, 1)]).fill(Paper.left)
            Fold(points: [(1, 0), (0.5, 0.56), (1, 1)]).fill(Paper.right)
            Fold(points: [(0, 1), (0.5, 0.5), (1, 1)]).fill(Paper.bottom)
            let address = InviteWords.address(name)
            // Handwriting leans out of its own box, and iOS cuts it off at the
            // box's edge ("TJ" came out as "Tj"): a hard space each side is
            // room for it.
            Text("\u{00A0}" + address.words + "\u{00A0}")
                .font(.custom(InviteWords.writing, fixedSize: u(address.size)))
                .foregroundStyle(Paper.writing)
                .fixedSize()
                .position(x: u(140), y: u(168))
        }
        .frame(width: u(Self.size.width), height: u(Self.size.height))
        .clipShape(RoundedRectangle(cornerRadius: u(8)))
    }

    /// The flap, hinged on the envelope's top edge: its outside while it lies
    /// over the front, its inside once past edge-on. Its corners sit in from
    /// the envelope's while it stands open, where they would poke out past
    /// the rounded ones.
    private func flap(_ turn: Double) -> some View {
        let open = turn > 90
        let inset = open ? 0.016 : 0
        return Fold(points: [(inset, 0), (1 - inset, 0), (0.5, 1)])
            .fill(open ? Paper.lining : Paper.flap)
            .frame(width: u(Self.size.width), height: u(114))
            .clipShape(UnevenRoundedRectangle(topLeadingRadius: open ? 0 : u(8),
                                              topTrailingRadius: open ? 0 : u(8)))
            .shadow(color: Color(hex: 0x785C3C).opacity(open ? 0 : 0.35), radius: u(3), y: u(2))
            .rotation3DEffect(.degrees(turn), axis: (x: 1, y: 0, z: 0), anchor: .top, perspective: 0.4)
    }

    // MARK: The wax seal

    /// Dark wine wax lit from the upper left, a darker ring inside its edge,
    /// and the FAM wordmark as it is, 64% of its width and always in its own
    /// copper, whatever the app's theme.
    private var wax: some View {
        let side = u(Self.seal)
        return Circle()
            .fill(RadialGradient(colors: [Color(hex: 0x923042), Color(hex: 0x541424)],
                                 center: UnitPoint(x: 0.35, y: 0.3), startRadius: 0, endRadius: side * 0.745))
            .overlay(Circle().strokeBorder(Color(hex: 0x3E0C18).opacity(0.55), lineWidth: u(4)))
            .overlay(FAMLetters(capHeight: side * 0.64 / FAMLetters.widthToCap, color: Color(hex: 0xE0B563)))
            .frame(width: side, height: side)
            .shadow(color: Color(hex: 0x3C0A10).opacity(0.45), radius: u(4), y: u(3))
    }

    // MARK: The card

    private var card: some View {
        let size = InviteWords.cardSize(name)
        return VStack(spacing: 0) {
            Text("FAM \u{00B7} EARLY ACCESS")
                .font(.custom("Geist-Bold", fixedSize: u(11.8)))
                .tracking(u(1.4))
                .foregroundStyle(Color(hex: 0x7D2A3A))
            if size > 0 {
                Text(name + ",")
                    .font(.custom("BricolageGrotesque-Bold", fixedSize: u(size)))
                    .padding(.top, u(4))
                Text("your spot is saved.")
                    .font(.custom("Geist-Bold", fixedSize: u(18.5)))
                    .padding(.top, u(3))
            } else {
                Text("Your spot is saved.")
                    .font(.custom("BricolageGrotesque-Bold", fixedSize: u(24)))
                    .padding(.top, u(10))
            }
            if !sender.isEmpty {
                Text("Saved for you by " + sender)
                    .font(.custom("Geist-Regular", fixedSize: u(11.8)))
                    .foregroundStyle(Color(hex: 0x5B4C42))
                    .padding(.top, u(8))
            }
        }
        .lineLimit(1)
        .minimumScaleFactor(0.6)
        .foregroundStyle(FAMColor.ink)
        .padding(.horizontal, u(12))
        .frame(width: u(244), height: u(166))
        .background(LinearGradient(colors: [Color(hex: 0xFFFDF7), Color(hex: 0xFBF0DA)],
                                   startPoint: .topLeading, endPoint: .bottomTrailing),
                    in: RoundedRectangle(cornerRadius: u(9)))
        .shadow(color: .black.opacity(0.22), radius: u(6), y: u(3))
    }
}

/// A triangle of paper, its corners as shares of its box.
private struct Fold: Shape {
    let points: [(Double, Double)]

    func path(in rect: CGRect) -> Path {
        var p = Path()
        p.addLines(points.map { CGPoint(x: rect.minX + rect.width * $0.0, y: rect.minY + rect.height * $0.1) })
        p.closeSubpath()
        return p
    }
}

/// What fits, and at what size, in the envelope's units: the server's rules
/// for the message's picture (`link_preview._address`, `card_name_size`), so
/// the sender sees what their friend will get.
enum InviteWords {
    static let writing = "Caveat-SemiBold"

    /// "for TJ", or "for you" when there is no name or the handwriting has
    /// no letters for it.
    static func address(_ name: String) -> (words: String, size: CGFloat) {
        var words = name.isEmpty ? "for you" : "for " + name
        if !drawable(words, writing) { words = "for you" }
        var size: CGFloat = 35
        while size > 18 && width(words, writing, size) > 236 { size -= 1 }
        return (words, size)
    }

    /// The name's size on the card, 44 down to 24, or 0 when it does not fit
    /// at all: then the card is the one without a name.
    static func cardSize(_ name: String) -> CGFloat {
        if name.isEmpty { return 0 }
        for size in stride(from: CGFloat(44), through: 24, by: -2)
        where width(name + ",", "BricolageGrotesque-Bold", size) <= 212 {
            return size
        }
        return 0
    }

    private static func width(_ words: String, _ face: String, _ size: CGFloat) -> CGFloat {
        let font = UIFont(name: face, size: size) ?? .systemFont(ofSize: size)
        return (words as NSString).size(withAttributes: [.font: font]).width
    }

    private static func drawable(_ words: String, _ face: String) -> Bool {
        guard let font = UIFont(name: face, size: 12) else { return false }
        let letters = Array(words.utf16)
        var glyphs = [CGGlyph](repeating: 0, count: letters.count)
        return CTFontGetGlyphsForCharacters(font as CTFont, letters, &glyphs, letters.count)
    }
}

/// Behind the envelope: FAM's ink with a warm glow, as on the invite page.
struct InviteGlow: View {
    var body: some View {
        RadialGradient(stops: [.init(color: Color(hex: 0x4A2A26), location: 0),
                               .init(color: Color(hex: 0x241A22), location: 0.56),
                               .init(color: Color(hex: 0x18151F), location: 1)],
                       center: UnitPoint(x: 0.5, y: 0.48), startRadius: 0, endRadius: 460)
    }
}
