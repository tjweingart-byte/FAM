import SwiftUI
import UIKit

// A played tile files itself to yourFAM (§835, the owner's pick of six,
// 12.9: option 2 "Files itself to yourFAM", "without the numbering next to
// yourFAM"). Coming back to DailyFAM after an episode, the tile's picture
// lifts a little and arcs into the yourFAM tab - the queue's curve
// (`QueueFlightPath`), from the picture's own size down to the tab's icon,
// fading over its last fifth, 360 ms on `--ease-in-out` - while the card
// recedes and the rail closes the gap (`AppModel.leaveHeardTiles`). The
// tab gets no count. Reduce Motion: no flight; the tile is just gone.
// The web's `Motion.toYourFam`.

/// The picture leaving, in the window.
struct HeardFlight: Identifiable, Equatable {
    let id = UUID()
    var picture: URL?
    var from: CGRect
}

/// Over every tab and the bar: the copy in flight, while there is one.
struct HeardFlightLayer: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        GeometryReader { geo in
            let origin = geo.frame(in: .global).origin
            if let flight = model.heardFlight, let tab = TourFrames.shared.frame(.youTab), tab != .zero {
                HeardGhost(picture: flight.picture,
                           from: flight.from.offsetBy(dx: -origin.x, dy: -origin.y),
                           to: CGPoint(x: tab.midX - origin.x, y: tab.minY + 14 - origin.y)) {
                    if model.heardFlight?.id == flight.id { model.heardFlight = nil }
                }
                .id(flight.id)
            }
        }
        .allowsHitTesting(false)
        .accessibilityHidden(true)
    }
}

/// The copy, flown once on appearing.
struct HeardGhost: View {
    let picture: URL?
    let from: CGRect
    let to: CGPoint
    let done: () -> Void
    @State private var t: CGFloat = 0

    var body: some View {
        face
            .modifier(HeardFlightPath(t: t, from: from, to: to))
            .onAppear {
                withAnimation(Motion.easeInOut(Motion.Dur.flight)) { t = 1 }
                DispatchQueue.main.asyncAfter(deadline: .now() + Motion.Dur.flight + 0.02) { done() }
            }
    }

    private var face: some View {
        ZStack {
            FAMColor.surface
            if let picture {
                AsyncImage(url: picture) { image in
                    image.resizable().scaledToFill()
                } placeholder: {
                    FAMColor.copper.opacity(0.45)
                }
            } else {
                FAMColor.copper.opacity(0.45)
            }
        }
        .clipShape(RoundedRectangle(cornerRadius: 10))
    }
}

/// `toQueue`'s arc (bulging 15 % of the way upward), from the picture's
/// size to 20 pt wide: a lift of 4 % at the start, the shrink over the
/// first four fifths, the fade over the last fifth.
struct HeardFlightPath: ViewModifier, Animatable {
    var t: CGFloat
    let from: CGRect
    let to: CGPoint

    var animatableData: CGFloat {
        get { t }
        set { t = newValue }
    }

    func body(content: Content) -> some View {
        let start = CGPoint(x: from.midX, y: from.midY)
        let dx = to.x - start.x
        let dy = to.y - start.y
        let d = max(1, (dx * dx + dy * dy).squareRoot())
        var nx = -dy / d
        var ny = dx / d
        if ny > 0 {
            nx = -nx
            ny = -ny
        }
        let cx = dx / 2 + nx * 0.3 * d
        let cy = dy / 2 + ny * 0.3 * d
        let u = 1 - t
        let x = 2 * u * t * cx + t * t * dx
        let y = 2 * u * t * cy + t * t * dy
        let end = min(1, 20 / max(from.width, 1))
        let lift = 1 + 0.04 * CGFloat(sin(Double.pi * Double(min(1, t * 2.5))))
        let size = 1 - (1 - end) * min(1, t * 1.25)
        let k = lift * size
        let fade: Double = t < 0.8 ? 1 : Double(max(0, (1 - t) / 0.2))
        return content
            .frame(width: from.width * k, height: from.height * k)
            .opacity(fade)
            .position(x: start.x + x, y: start.y + y)
    }
}

extension AnyTransition {
    /// A played tile's card as its picture flies off (§835): it recedes -
    /// fading to .95 over 150 ms on `--ease-in`, the web's `relist` leave -
    /// while the others close in. Reduce Motion: at once.
    static var heardAway: AnyTransition {
        if Motion.reduced { return .identity }
        return .asymmetric(
            insertion: .identity,
            removal: AnyTransition.scale(scale: 0.95).combined(with: .opacity)
                .animation(Motion.easeIn(0.15)))
    }
}
