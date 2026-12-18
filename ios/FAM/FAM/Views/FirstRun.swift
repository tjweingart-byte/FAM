import SwiftUI

// MARK: - One shell for the first run (signup-streamlining-spec.md, phase 2, §953)
//
// Every first-run screen - the door's topics and account, "Who are you?",
// the signed-in topics and the welcome screen - draws the same header: back
// top left, the run's marks and "STEP n OF m" in the middle, forward (or
// Skip) top right (D3). The marks come from `DoorModel`'s list of steps, so
// they cannot disagree with the run (F3). Forward is the step's own big
// button by another route - the same checks and the same save - and is shown
// only when the step may go on (D4, `no-dead-controls`: hidden, never greyed).
// The big button at the bottom stays (D5). Swipes begin at the screen's
// edges only (D6), so the topic tray, the place list and the date wheels
// keep their own drags.

/// The header (D3). `at` is the step's place in `steps`; nil once every
/// step is done (the welcome screen): all bars full, no count.
struct FirstRunHeader: View {
    let steps: [DoorModel.Step]
    let at: Int?
    var back: (() -> Void)?
    var forward: (() -> Void)?
    var skip: (() -> Void)?
    /// Settings' "Topics you follow" (§747): one step, so no bars, no Skip.
    var editing = false

    var body: some View {
        HStack(spacing: 0) {
            Button { back?() } label: {
                Image(systemName: "chevron.left").font(.system(size: 17, weight: .semibold))
                    .frame(minWidth: 44, minHeight: 44)
                    .contentShape(Rectangle())
            }
            .opacity(back == nil ? 0 : 1).disabled(back == nil)
            .accessibilityHidden(back == nil)
            .accessibilityLabel("Back")
            Spacer(minLength: 8)
            if !editing && !steps.isEmpty { marks }
            Spacer(minLength: 8)
            corner
        }
        .foregroundStyle(FAMColor.textMuted)
        .padding(.horizontal, 10)
        .padding(.top, 4)
        // A floor, never a height: larger text grows it (`large-text`).
        .frame(minHeight: 48)
    }

    private var marks: some View {
        let filled = at ?? (steps.count - 1)
        return VStack(spacing: 6) {
            HStack(spacing: 5) {
                ForEach(steps.indices, id: \.self) { i in
                    Capsule().fill(i <= filled ? FAMColor.copper : FAMColor.borderStrong)
                        .frame(width: 26, height: 3)
                        .animation(.easeOut(duration: 0.26).delay(0.12), value: filled)
                }
            }
            if let at {
                Text("STEP \(at + 1) OF \(steps.count)")
                    .font(FAMFont.mono(9)).tracking(1.4).foregroundStyle(FAMColor.textFaint)
                    .fixedSize()
            }
        }
        // One element for VoiceOver (the spec's accessibility box).
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(at.map { "Step \($0 + 1) of \(steps.count)" } ?? "All steps done")
    }

    /// Forward when the step may go on; else Skip where the step has one;
    /// else nothing, keeping the room so the marks stay centred.
    @ViewBuilder private var corner: some View {
        if let forward {
            Button(action: forward) {
                Image(systemName: "chevron.right").font(.system(size: 17, weight: .semibold))
                    .frame(minWidth: 44, minHeight: 44)
                    .contentShape(Rectangle())
            }
            .foregroundStyle(FAMColor.text)
            .accessibilityLabel("Next")
            .transition(.opacity)
        } else if let skip, !editing {
            Button("Skip", action: skip)
                .font(FAMFont.body(12.5, .semibold))
                .frame(minWidth: 44, minHeight: 44)
                .transition(.opacity)
        } else {
            Color.clear.frame(width: 44, height: 44).accessibilityHidden(true)
        }
    }
}

/// A fast double tap or swipe never moves twice (`DoorFront.go`'s 0.3 s
/// guard), shared by every first-run screen and both gestures.
@MainActor
enum FirstRunPace {
    private static var last = Date.distantPast

    static func allow() -> Bool {
        guard Date().timeIntervalSince(last) > 0.3 else { return false }
        last = Date()
        return true
    }
}

/// Edge swipes (D6): from the leading edge runs back, from the trailing edge
/// runs forward, under the same conditions as the header's buttons. Off
/// while a save is in flight (`enabled`); a sheet, an alert or the photo
/// editor covers the strips while it is up. VoiceOver's escape runs back.
struct FirstRunSwipes: ViewModifier {
    var back: (() -> Void)?
    var forward: (() -> Void)?
    var enabled = true
    /// Whether VoiceOver's escape runs back here. False on a screen that is
    /// presented as a sheet or has no back (Edit profile, the free ears after
    /// the first listen): there escape must still close the sheet, not be
    /// caught by an action that does nothing (§953 review). Fixed per screen,
    /// so the branch below never swaps the view's identity.
    var escapes = true
    /// The header's height: the strips start under it, so its buttons keep
    /// their whole target.
    var top: CGFloat = 56

    /// How wide an edge is: narrower than the 22 pt the door's pages, tray
    /// and dock are inset, so nothing that scrolls sideways sits under it.
    static let edge: CGFloat = 18

    @ViewBuilder func body(content: Content) -> some View {
        let swiped = content
            .overlay(alignment: .topLeading) { strip(back, leading: true) }
            .overlay(alignment: .topTrailing) { strip(forward, leading: false) }
        if escapes {
            swiped.accessibilityAction(.escape) { if enabled, let back { back() } }
        } else {
            swiped
        }
    }

    @ViewBuilder private func strip(_ action: (() -> Void)?, leading: Bool) -> some View {
        if enabled, let action {
            Color.clear
                .frame(width: Self.edge)
                .frame(maxHeight: .infinity)
                .contentShape(Rectangle())
                .gesture(
                    DragGesture(minimumDistance: 12, coordinateSpace: .local)
                        .onEnded { drag in
                            // Inward, mostly sideways, and far enough to mean it.
                            let inward = leading ? drag.translation.width : -drag.translation.width
                            guard inward > 60, abs(drag.translation.height) < inward else { return }
                            action()
                        }
                )
                .padding(.top, top)
                .accessibilityHidden(true)
        }
    }
}

extension View {
    /// `FirstRunSwipes`.
    func firstRunSwipes(back: (() -> Void)?, forward: (() -> Void)?, enabled: Bool = true,
                        escapes: Bool = true) -> some View {
        modifier(FirstRunSwipes(back: back, forward: forward, enabled: enabled, escapes: escapes))
    }
}

/// The way out of the first run (D7): on the first signed-in step, where
/// back is hidden, a line says who is signed in, with "Not you? Log out".
/// An Apple account's private relay address is never drawn as the person's
/// email (D10): it says "Apple · private email".
struct FirstRunSignedInAs: View {
    @EnvironmentObject private var model: AppModel
    @State private var confirm = false

    static func who(name: String?, email: String) -> String {
        let named = (name ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        if !named.isEmpty { return named }
        if email.lowercased().hasSuffix("@privaterelay.appleid.com") { return "Apple \u{00B7} private email" }
        return email
    }

    var body: some View {
        if let who = model.listener, who.authenticated {
            let shown = Self.who(name: who.displayName, email: who.email)
            HStack(spacing: 4) {
                if !shown.isEmpty {
                    Text("Signed in as \(shown).")
                        .foregroundStyle(FAMColor.textFaint)
                        .lineLimit(1)
                        .truncationMode(.middle)
                }
                Button("Not you? Log out") { confirm = true }
                    .foregroundStyle(FAMColor.textMuted)
                    .fixedSize()
            }
            .font(FAMFont.body(12))
            .frame(maxWidth: .infinity, minHeight: 32)
            .alert("Log out?", isPresented: $confirm) {
                Button("Log out") { Task { await model.signOut() } }
                Button("Cancel", role: .cancel) {}
            } message: {
                Text("You can sign in again from the first screen.")
            }
        }
    }
}

extension DoorModel {
    /// The run a signed-in first-run screen belongs to (F3). On the door,
    /// `steps`; a fresh download whose guest half was never done is a let-in
    /// member's run (`DoorSignedIn.begin` makes it one), so "Who are you?"
    /// counts as that run's first step before `begin` has run.
    var signedInSteps: [Step] {
        flow == .fresh && !guestStepsDone ? Self.steps(for: .member) : steps
    }
}
