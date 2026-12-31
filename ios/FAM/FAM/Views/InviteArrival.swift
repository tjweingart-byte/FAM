import SwiftUI

// MARK: - A friend who came by an invitation (§1018)
//
// sealed-invitation-plan.md 7.6: beside their name in Your FAM the small
// envelope opens, once, and falls away from their face. It is the sender's
// own envelope (`SealedEnvelope`) run from sealed back to open. In
// milliseconds from being on the screen:
//
//    400  the seal goes, the flap opens and the card rises
//   1300  they are done
//   1700  the envelope drops away; their face is behind it
//   2000  the end
//
// The web's is `envelopeMini` in static/index.html and static/waitlist.html.

enum ArrivalShow {
    static let opens: Double = 0.4
    static let opening: Double = 0.9
    static let goes: Double = 1.7
    static let going: Double = 0.3
    /// Several friends take turns, this far apart.
    static let turn: Double = 0.25
}

/// Their face, under the envelope until it has opened.
struct InviteArrival<Portrait: View>: View {
    let invite: JoinedInvite?
    let name: String
    /// The face's width, and so the envelope's.
    let size: CGFloat
    /// Which of several friends this is, from 0.
    var turn = 0
    /// Told as the envelope opens, so the server never sends it again.
    let seen: (String) -> Void
    @ViewBuilder let portrait: () -> Portrait

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var running = false
    @State private var ms = SealShow.sealed
    @State private var gone: Double = 0

    /// Under the envelope: it waits sealed until it is on the screen.
    private var covered: Bool {
        running || (!reduceMotion && invite.map { !ArrivalsOpened.tokens.contains($0.token) } ?? false)
    }

    var body: some View {
        portrait()
            .opacity(covered ? gone : 1)
            .overlay(alignment: .bottom) {
                if covered {
                    SealedEnvelope(name: name.split(separator: " ").first.map(String.init) ?? "", sender: "",
                                   unit: size / SealedEnvelope.size.width, sky: 0, ms: ms, flight: 0)
                        .offset(y: 10 * gone)
                        .opacity(1 - gone)
                        .allowsHitTesting(false)
                        .accessibilityHidden(true)
                }
            }
            .background {
                if invite != nil {
                    GeometryReader { box in
                        Color.clear.onChange(of: onScreen(box.frame(in: .global)), initial: true) { _, there in
                            if there { open() }
                        }
                    }
                }
            }
    }

    private func onScreen(_ box: CGRect) -> Bool {
        let screen = UIScreen.main.bounds
        return box.minY >= 40 && box.maxY <= screen.maxY - 30 && box.minX >= 0 && box.maxX <= screen.maxX
    }

    private func open() {
        guard let invite, !running, !ArrivalsOpened.tokens.contains(invite.token) else { return }
        running = !reduceMotion
        ArrivalsOpened.tokens.insert(invite.token)
        seen(invite.token)
        guard running else { return }
        let wait = ArrivalShow.turn * Double(turn)
        withAnimation(.linear(duration: ArrivalShow.opening).delay(ArrivalShow.opens + wait)) {
            ms = SealShow.slide.start
        }
        withAnimation(.easeIn(duration: ArrivalShow.going).delay(ArrivalShow.goes + wait)) {
            gone = 1
        } completion: {
            running = false
        }
    }
}

/// The invitations whose envelope has opened since the app was opened: what
/// the pages hold still says "came by invitation" until they are read again.
@MainActor
private enum ArrivalsOpened {
    static var tokens: Set<String> = []
}
