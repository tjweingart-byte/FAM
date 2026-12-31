import SwiftUI
import UIKit

// MARK: - Inviting one friend (§1011, sealed-invitation-plan.md 4.1)

/// "Who's it for?", the envelope sealing (`SealedEnvelope`), then the
/// phone's share sheet with the link and nothing else: words beside it split
/// the picture off it in Messages. The link is asked for the moment the name
/// is confirmed, so the animation is over the wait and never adds to it but
/// by its own 1.1 seconds; a link that takes longer finds the envelope
/// sealed and waiting. Left blank, it is the member's own link as before,
/// for a group or anybody.
///
/// It is handed what it needs rather than the app's model, so the recording
/// (`ios/FAM/Demo`) runs this same view.
struct InviteSender: View {
    /// The sender's first name for the card, or "".
    let sender: String
    let make: (String) async throws -> NamedInvite
    /// `share_opened` and `shared` (plan 7.8).
    let stamp: (NamedInvite, String) -> Void
    /// The member's own link, with its words.
    let own: () -> [Any]
    let close: () -> Void

    private enum Stage { case asking, sealing, sharing }

    private struct Sharing: Identifiable {
        let id = UUID()
        let items: [Any]
        let invite: NamedInvite?
    }

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @FocusState private var typing: Bool
    @State private var stage = Stage.asking
    @State private var shown = false
    @State private var name = ""
    /// What the envelope says: the name typed, then as the server keeps it.
    @State private var written = ""
    @State private var problem = ""
    @State private var ms: Double = 0
    @State private var flight: Double = 0
    /// Reduce Motion: the sealed envelope has faded in.
    @State private var settled = false
    /// When the envelope's first frame was, which every wait counts from.
    @State private var began: Date?
    /// Each attempt, so an answer to one that was given up does nothing.
    @State private var run = 0
    /// The envelope has been sealed and waiting for a while: a way out.
    @State private var slow = false
    @State private var sharing: Sharing?

    var body: some View {
        ZStack {
            Color(hex: 0x0A090F).opacity(0.62)
                .ignoresSafeArea()
                .opacity(shown ? 1 : 0)
                .accessibilityHidden(true)
            if stage == .asking {
                ask
                    .opacity(shown ? 1 : 0)
                    .scaleEffect(shown || reduceMotion ? 1 : 0.97)
                    .transition(.opacity)
            }
            if stage == .sealing {
                InviteGlow()
                    .ignoresSafeArea()
                    .opacity(1 - flight)
                    .transition(.opacity)
                    .accessibilityHidden(true)
                envelope
                if slow { cancel }
            }
        }
        .onAppear {
            withAnimation(Motion.anim(Motion.easeOut(Motion.Dur.modalIn), reduce: reduceMotion)) { shown = true }
            typing = true
        }
        // The share sheet's going, sent or not, ends it.
        .sheet(item: $sharing, onDismiss: { leave() }) { load in
            ActivityView(items: load.items, finished: { sent in
                if sent, let invite = load.invite { stamp(invite, "shared") }
            }) { sharing = nil }
            .onAppear { if let invite = load.invite { stamp(invite, "share_opened") } }
        }
    }

    // MARK: Who's it for?

    private var ask: some View {
        ModalCard(close: { leave() }) {
            ModalTitle(text: "Who's it for?")
            TextField("", text: $name,
                      prompt: Text("First name, or leave blank").foregroundColor(FAMColor.textFaint))
                .focused($typing)
                .submitLabel(.go)
                .onSubmit { send() }
                .textInputAutocapitalization(.words)
                .autocorrectionDisabled()
                .youInput(missing: !problem.isEmpty)
                .onChange(of: name) { _, typed in
                    problem = ""
                    if typed.count > 40 { name = String(typed.prefix(40)) }
                }
                .accessibilityLabel("Your friend's first name")
            if !problem.isEmpty {
                Text(problem)
                    .font(FAMFont.body(12.5))
                    .foregroundStyle(FAMColor.coral)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.top, 8)
            }
            HStack(spacing: 8) {
                Spacer(minLength: 0)
                ModalButton(label: "Cancel") { leave() }
                ModalButton(label: "Invite a friend", primary: true) { send() }
            }
            .padding(.top, 14)
        }
    }

    // MARK: The envelope

    private var envelope: some View {
        GeometryReader { screen in
            let unit = min(1.127, (screen.size.width - 44) / 292.8)
            SealedEnvelope(name: written, sender: sender, unit: unit,
                           sky: screen.size.height * 0.56 + 190 * unit,
                           ms: reduceMotion ? SealShow.sealed : ms, flight: flight)
                .position(x: screen.size.width / 2, y: screen.size.height * 0.56)
        }
        // The whole screen: it flies off the top of it, and the keyboard
        // going away underneath does not move it.
        .ignoresSafeArea()
        .opacity(reduceMotion && !settled ? 0 : 1)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Invitation for " + written)
        .onAppear {
            began = Date()
            if reduceMotion {
                // Sealed from the start, and only fading in (plan 6.3).
                withAnimation(.linear(duration: SealShow.fade / 1000)) { settled = true }
            } else {
                withAnimation(.linear(duration: SealShow.sealed / 1000)) { ms = SealShow.sealed }
            }
        }
    }

    private var cancel: some View {
        VStack {
            Spacer()
            ModalButton(label: "Cancel") { leave() }
                .environment(\.colorScheme, .dark)
                .padding(.bottom, 40)
        }
        .transition(.opacity)
    }

    // MARK: Sending it

    private func send() {
        guard stage == .asking else { return }
        let friend = name.trimmingCharacters(in: .whitespacesAndNewlines)
        typing = false
        problem = ""
        run += 1
        guard !friend.isEmpty else {
            stage = .sharing
            sharing = Sharing(items: own(), invite: nil)
            return
        }
        written = friend
        ms = 0
        flight = 0
        settled = false
        began = nil
        slow = false
        withAnimation(Motion.anim(Motion.easeIn(Motion.Dur.handOver), reduce: reduceMotion)) { stage = .sealing }
        let mine = run
        let tap = UIImpactFeedbackGenerator(style: .light)
        tap.prepare()
        if !reduceMotion {
            Task { @MainActor in
                await reach(SealShow.sealed)
                if mine == run, stage == .sealing { tap.impactOccurred() }
            }
        }
        Task { @MainActor in
            await reach(SealShow.sealed + 1500)
            if mine == run, stage == .sealing, flight == 0 { slow = true }
        }
        Task { @MainActor in
            do {
                let invite = try await make(friend)
                guard mine == run else { return }
                if let kept = invite.firstName, kept != written { written = kept }
                await reach(reduceMotion ? SealShow.still : SealShow.flyFrom)
                guard mine == run, let link = URL(string: invite.link) else { return }
                slow = false
                if !reduceMotion {
                    withAnimation(.linear(duration: SealShow.flyLength / 1000)) { flight = 1 }
                    try? await Task.sleep(nanoseconds: UInt64(SealShow.flyLength * 1_000_000))
                    guard mine == run else { return }
                }
                sharing = Sharing(items: [link], invite: invite)
            } catch {
                guard mine == run else { return }
                // Back to the question, what they typed still in it.
                run += 1
                problem = SocialModel.sentence(error, else: "That invite could not be made. Please try again.")
                withAnimation(Motion.anim(Motion.easeOut(Motion.Dur.modalIn), reduce: reduceMotion)) { stage = .asking }
                typing = true
            }
        }
    }

    /// Waits until `at` milliseconds after the envelope's first frame; not
    /// at all when that has gone by.
    private func reach(_ at: Double) async {
        let left = at / 1000 - Date().timeIntervalSince(began ?? Date())
        if left > 0 { try? await Task.sleep(nanoseconds: UInt64(left * 1_000_000_000)) }
    }

    private func leave() {
        run += 1
        typing = false
        guard !reduceMotion else { return close() }
        withAnimation(Motion.easeIn(Motion.Dur.modalOut)) {
            shown = false
            if stage == .sealing { stage = .sharing }
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + Motion.Dur.modalOut) { close() }
    }
}

/// Puts `InviteSender` over the whole screen, clear and at once: it fades
/// itself in and out.
private struct InviteCover: ViewModifier {
    let model: AppModel
    @Binding var open: Bool
    let sender: String
    let own: () -> [Any]
    @State private var held = false

    func body(content: Content) -> some View {
        content
            .onChange(of: open) { _, now in
                var still = Transaction()
                still.disablesAnimations = true
                withTransaction(still) { held = now }
            }
            .fullScreenCover(isPresented: $held) {
                InviteSender(sender: sender,
                             make: { try await model.api.makeInvite(for: $0) },
                             stamp: { invite, step in
                                 Task { await model.api.stampInvite(invite.token, step) }
                             },
                             own: own,
                             close: { open = false })
                    .famThemed()
                    .presentationBackground(.clear)
                    .tourCover()
            }
    }
}

extension View {
    /// Invite a friend by name. `sender` is this member's display name; the
    /// card signs with its first word. `own` is their own link, for a name
    /// left blank.
    func inviteSender(_ model: AppModel, open: Binding<Bool>, sender: String,
                      own: @escaping () -> [Any]) -> some View {
        modifier(InviteCover(model: model, open: open,
                             sender: sender.split(separator: " ").first.map(String.init) ?? "", own: own))
    }
}
