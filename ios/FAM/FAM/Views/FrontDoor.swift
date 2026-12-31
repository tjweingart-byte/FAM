import SwiftUI
import UIKit

// The front door and the layers over the whole app: the welcome screen and
// its rotating samples (§181), the FAM intro (§201), the log-out splash,
// the Terms card (§228), the update screen (§208) and the waitlist's status
// page (decision 2). Every word is the web's (static/index.html,
// static/waitlist.html) or the server's.

/// A retired build (426): the server's sentence and its store link.
struct UpdateNotice: Equatable, Identifiable {
    let message: String
    /// `update_url` (APP_STORE_URL); "" when the server has none.
    let link: String
    var id: String { message + "|" + link }

    /// `client_versions.status_for`'s words, for an answer that had none.
    static let fallback = "This version of FAM is no longer supported. Update FAM to keep listening."
}

// MARK: - The front door

/// Signed out: the welcome screen, then Sign up (the waitlist join) or Log
/// in. The welcome screen is not on a stack: Back goes to it by name
/// (`intro-not-on-stack`, `backToWelcome`).
struct FrontDoorView: View {
    enum Door: Hashable { case welcome, signUp, logIn }

    @EnvironmentObject private var model: AppModel
    @State private var door: Door = .welcome
    /// A joint mix's invite opened signed out (`openLinkedJoin`).
    @State private var invite: SheetSpec?

    var body: some View {
        ZStack {
            switch door {
            case .welcome:
                // The two doors (§735): the promise, or an invite's inviter,
                // and the steps before the account.
                DoorFront(door: model.door, signUp: { go(.signUp) }, logIn: { go(.logIn) })
                    .transition(Self.step)
            case .signUp:
                AuthView(making: true, back: { go(.welcome) })
                    .transition(Self.step)
            case .logIn:
                AuthView(making: false, back: { go(.welcome) })
                    .transition(Self.step)
            }
        }
        // Every step of the door is on its dark (§747), the steps between too.
        .doorDark()
        // A shared episode's door (§584): `/waitlist`, which is Sign up here.
        .onChange(of: model.askSignUp) { _, asked in
            guard asked else { return }
            model.askSignUp = false
            go(.signUp)
        }
        // `openLinkedJoin` signed out: the invite waits for the sign-up or
        // log-in, under the web's sheet.
        .onChange(of: model.askJoinSignIn) { _, asked in if asked { askJoin() } }
        .onAppear { if model.askJoinSignIn { askJoin() } }
        .famSheet(item: $invite) { spec in FAMActionSheet(spec: spec) }
    }

    private func askJoin() {
        model.askJoinSignIn = false
        invite = SheetSpec(
            header: "You\u{2019}ve been invited to a joint playlist. Sign up or log in to add topics to it.",
            actions: [
                SheetAction(label: "Sign up") { go(.signUp) },
                SheetAction(label: "Log in") { go(.logIn) },
            ])
    }

    /// The words slide 24 pt and fade between steps (`Motion` "step").
    static let step = AnyTransition.asymmetric(
        insertion: AnyTransition.offset(x: 24).combined(with: .opacity),
        removal: AnyTransition.offset(x: -24).combined(with: .opacity))

    private func go(_ next: Door) {
        withAnimation(.easeOut(duration: 0.26)) { door = next }
    }
}

/// `screen-welcome`: the wordmark, "Listen to anything you want to know
/// about", today's most-played samples turning over, and Sign Up / Log In
/// docked at the foot. "Continue as guest" stays withdrawn (§197).
struct WelcomeView: View {
    let signUp: () -> Void
    let logIn: () -> Void

    var body: some View {
        VStack(spacing: 0) {
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    Wordmark(size: 30)
                        .frame(maxWidth: .infinity)
                        .padding(.bottom, 18)
                    Text("Listen to anything you want to know about")
                        .font(FAMFont.heading(20, .semibold))
                        .foregroundStyle(FAMColor.text)
                        .fixedSize(horizontal: false, vertical: true)
                    SampleCarousel()
                        .padding(.vertical, 22)
                }
                .padding(.horizontal, 22)
                .padding(.top, 34)
            }
            VStack(spacing: 11) {
                Button("Sign Up", action: signUp)
                    .buttonStyle(EntryButtonStyle(primary: true))
                Button("Log In", action: logIn)
                    .buttonStyle(EntryButtonStyle(primary: false))
            }
            .padding(.horizontal, 22)
            .padding(.bottom, 24)
        }
        .background(FAMColor.background.ignoresSafeArea())
    }
}

/// `.entry-btn`: 46 tall, Geist 13.5, copper and bold when primary,
/// outlined otherwise.
struct EntryButtonStyle: ButtonStyle {
    let primary: Bool

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(FAMFont.body(13.5, primary ? .bold : .semibold))
            .foregroundStyle(primary ? FAMColor.ink : FAMColor.text)
            .frame(maxWidth: .infinity, minHeight: 46)
            .background(primary ? FAMColor.copper : Color.clear, in: Capsule())
            .overlay(Capsule().stroke(primary ? FAMColor.copper : FAMColor.borderStrong))
            .opacity(configuration.isPressed ? 0.85 : 1)
            .pressSqueeze(configuration.isPressed)
    }
}

// MARK: - The samples (`loadWelcomeSamples`, the status page's card)

/// Today's three most-played episodes, one at a time, turning every 4.5 s
/// with a 260 ms fade - never away from the one being listened to - with
/// its dots. A tap plays or pauses it in place, as a replay: no player, no
/// navigation, "Starting the episode…" until the first word and the
/// server's sentence if it fails. Hidden, not empty, when there are none.
struct SampleCarousel: View {
    @EnvironmentObject private var model: AppModel
    @EnvironmentObject private var player: StreamPlayer

    @State private var samples: [Tile] = []
    @State private var at = 0
    @State private var fading = false

    static let turnEvery: UInt64 = 4_500_000_000

    var body: some View {
        Group {
            if !samples.isEmpty {
                content
            }
        }
        .task { await load() }
        .task(id: samples.count) { await rotate() }
        .onChange(of: player.phase) { _, phase in
            if phase == .playing { model.sampleStarted() }
        }
    }

    private var content: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text("Most played today")
                .font(FAMFont.mono(10.5))
                .tracking(0.84)
                .textCase(.uppercase)
                .foregroundStyle(FAMColor.textMuted)
                .padding(.bottom, 8)
            card(samples[min(at, samples.count - 1)])
                .opacity(fading ? 0 : 1)
            if samples.count > 1 { dots.padding(.top, 9) }
            if !model.sampleNote.isEmpty {
                Text(model.sampleNote)
                    .font(FAMFont.body(12))
                    .foregroundStyle(FAMColor.textMuted)
                    .frame(maxWidth: .infinity)
                    .multilineTextAlignment(.center)
                    .padding(.top, 6)
            }
        }
    }

    private func isPlaying(_ tile: Tile) -> Bool {
        model.sampleQuery == tile.query && player.playing
    }

    private func card(_ tile: Tile) -> some View {
        let playing = isPlaying(tile)
        let title = tile.title.isEmpty ? tile.query : tile.title
        return Button { model.toggleSample(tile) } label: {
            VStack(alignment: .leading, spacing: 0) {
                picture(tile, playing: playing)
                VStack(alignment: .leading, spacing: 0) {
                    Text(title)
                        .font(FAMFont.heading(15, .semibold))
                        .foregroundStyle(FAMColor.text)
                        .multilineTextAlignment(.leading)
                        .fixedSize(horizontal: false, vertical: true)
                    if !tile.hook.isEmpty {
                        Text(tile.hook)
                            .font(FAMFont.body(12))
                            .foregroundStyle(FAMColor.textMuted)
                            .lineSpacing(2)
                            .multilineTextAlignment(.leading)
                            .fixedSize(horizontal: false, vertical: true)
                            .padding(.top, 6)
                    }
                }
                .padding(.horizontal, 11)
                .padding(.top, 10)
                .padding(.bottom, 12)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(FAMColor.surface, in: RoundedRectangle(cornerRadius: 13))
            .overlay(RoundedRectangle(cornerRadius: 13).stroke(FAMColor.border))
            .clipShape(RoundedRectangle(cornerRadius: 13))
        }
        .buttonStyle(.press)
        .accessibilityLabel((playing ? "Pause " : "Play ") + title)
    }

    /// The rail's picture at 16:9, the drawing under it, the facet on its
    /// cream label and the copper play / pause.
    private func picture(_ tile: Tile, playing: Bool) -> some View {
        let url = model.api.picture(tile.thumb)
        return ZStack(alignment: .bottomLeading) {
            if let url {
                // `.seed-img`: blurs up when it lands late.
                Picture(url: url, blurUp: true)
            } else {
                Rectangle().fill(FAMColor.thumb)
                SeedThumb(icon: tile.icon)
            }
            // The team logos over the facet's label, one stack (§823,
            // `seedCornerHTML`), as on a rail's card.
            if !tile.tagText.isEmpty || !tile.logos.isEmpty {
                VStack(alignment: .leading, spacing: 4) {
                    if !tile.logos.isEmpty {
                        TeamLogoRow(logos: tile.logos, side: 28)
                    }
                    if !tile.tagText.isEmpty {
                        Text(tile.tagText)
                            .font(FAMFont.mono(8))
                            .tracking(0.8)
                            .textCase(.uppercase)
                            .foregroundStyle(Color(hex: 0x2A2530))
                            .padding(.horizontal, 6)
                            .padding(.top, 3)
                            .padding(.bottom, 2)
                            .background(Color(hex: 0xEDE6D6).opacity(0.92), in: RoundedRectangle(cornerRadius: 4))
                    }
                }
                .padding(.leading, 9)
                .padding(.bottom, 8)
            }
        }
        .aspectRatio(16.0 / 9.0, contentMode: .fit)
        .frame(maxWidth: .infinity)
        .clipped()
        .overlay(alignment: .bottomTrailing) {
            Image(systemName: playing ? "pause.fill" : "play.fill")
                .font(.system(size: 13, weight: .bold))
                .foregroundStyle(FAMColor.ink)
                .frame(width: 34, height: 34)
                .background(FAMColor.copper, in: Circle())
                .padding(.trailing, 10)
                .padding(.bottom, 9)
        }
    }

    private var dots: some View {
        HStack(spacing: 6) {
            ForEach(0..<samples.count, id: \.self) { i in
                Button { turn(to: i) } label: {
                    Circle()
                        .fill(i == at ? FAMColor.copper : FAMColor.borderStrong)
                        .frame(width: 6, height: 6)
                        .padding(5)
                        .contentShape(Rectangle())
                }
                // `.ws-dot` is a button, so it squeezes as every one does.
                .buttonStyle(.press)
                .accessibilityLabel("Sample \(i + 1)")
            }
        }
        .frame(maxWidth: .infinity)
    }

    private func load() async {
        let found = (try? await model.api.samples()) ?? []
        samples = Array(found.prefix(3))
        // Back with a sample still playing: stay on it.
        at = max(0, samples.firstIndex { $0.query == model.sampleQuery } ?? 0)
    }

    private func rotate() async {
        guard samples.count > 1 else { return }
        while !Task.isCancelled {
            try? await Task.sleep(nanoseconds: Self.turnEvery)
            if Task.isCancelled { return }
            // Never turn away from the one being listened to.
            if model.sampleQuery.isEmpty { turn(to: at + 1) }
        }
    }

    private func turn(to index: Int) {
        guard !samples.isEmpty else { return }
        withAnimation(.easeInOut(duration: 0.26)) { fading = true }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.26) {
            let count = max(1, samples.count)
            at = ((index % count) + count) % count
            withAnimation(.easeInOut(duration: 0.26)) { fading = false }
        }
    }
}

// MARK: - The FAM intro (§201, `playEntryHandoff`)

/// Four beats, about 1.8 s, over a screen that is already there (a picture
/// only - it takes no touches): the wordmark in the middle, the F and M
/// fold into the A (260 ms in, 420 ms), the chevron charges copper to
/// yellow in two pulses (from 700 ms, 560 ms), and the page slides off to
/// the left with the mark going with it (1320 ms, 480 ms). Skipped under
/// Reduce Motion, as on the web. The web's panel holds a copy of the page
/// being left; here it is the page's own background (the closest picture a
/// SwiftUI overlay can draw), which is exactly what the web shows on opening.
struct IntroLayer: View {
    let run: Int
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    @State private var shown = false
    @State private var folded = false
    @State private var charged = false
    @State private var slid = false

    static let chargeAt = 0.7

    var body: some View {
        // The mark sits where the opening's wordmark sits (centred in the
        // safe area), so the opening hands over without a jump; the panel
        // reaches the edges.
        GeometryReader { geo in
            if shown {
                ZStack {
                    FAMColor.background
                        .shadow(color: Color.black.opacity(0.35), radius: 16, x: 12)
                        .ignoresSafeArea()
                        .offset(x: slid ? -(geo.size.width + 40) : 0)
                    IntroMark(folded: folded, charged: charged)
                        .offset(x: slid ? -26 : 0)
                        .opacity(slid ? 0 : 1)
                }
                .frame(width: geo.size.width, height: geo.size.height)
            }
        }
        .allowsHitTesting(false)
        .accessibilityHidden(true)
        .onChange(of: run) { _, _ in play() }
    }

    private func play() {
        // Already playing: a second ask goes straight in.
        guard !shown, !reduceMotion else { return }
        folded = false
        charged = false
        slid = false
        shown = true
        after(0.26) {
            withAnimation(.timingCurve(0.6, 0, 0.3, 1, duration: 0.42)) { folded = true }
        }
        // Two pulses to the bright yellow, holding there (30 / 45 / 75 %).
        after(Self.chargeAt) { withAnimation(.easeInOut(duration: 0.168)) { charged = true } }
        after(Self.chargeAt + 0.168) { withAnimation(.easeInOut(duration: 0.084)) { charged = false } }
        after(Self.chargeAt + 0.252) { withAnimation(.easeInOut(duration: 0.168)) { charged = true } }
        after(1.32) {
            withAnimation(.timingCurve(0.55, 0, 0.35, 1, duration: 0.48)) { slid = true }
        }
        after(1.82) { shown = false }
    }

    private func after(_ seconds: Double, _ work: @escaping () -> Void) {
        DispatchQueue.main.asyncAfter(deadline: .now() + seconds, execute: work)
    }
}

/// The wordmark with each letter its own: F and M fold into the A (to its
/// centre, at 0.4, fading), and the A grows to 1.8 as the mark.
struct IntroMark: View {
    let folded: Bool
    let charged: Bool
    /// The splash's 30 pt wordmark (`Wordmark(size: 30)`), so the opening
    /// hands over without a jump.
    var capHeight: CGFloat = 30 * 0.68

    var body: some View {
        let c = capHeight
        let line = c * 2.9 / 16.9
        let style = StrokeStyle(lineWidth: line, lineCap: .round, lineJoin: .round)
        let fWidth = c * 12.9 / 16.9
        let mWidth = c * 14.9 / 16.9
        // From each letter's centre to the A's.
        let toAFromF = fWidth / 2 + c * 0.13 + c / 2
        let toAFromM = c / 2 + c * 0.22 + mWidth / 2
        let aColor = charged ? FAMColor.deeper : FAMColor.copper
        return HStack(spacing: 0) {
            Glyph(path: FAMLetters.f, box: CGRect(x: 4.55, y: 4.55, width: 12.9, height: 16.9))
                .stroke(FAMColor.copper, style: style)
                .frame(width: fWidth, height: c)
                .scaleEffect(folded ? 0.4 : 1)
                .offset(x: folded ? toAFromF : 0)
                .opacity(folded ? 0 : 1)
            Glyph(path: FAMLetters.a, box: CGRect(x: 3.55, y: 4.55, width: 16.9, height: 16.9))
                .stroke(aColor, style: style)
                .frame(width: c, height: c)
                .scaleEffect(folded ? 1.8 : 1)
                .padding(.leading, c * 0.13)
                .padding(.trailing, c * 0.22)
            Glyph(path: FAMLetters.m, box: CGRect(x: 4.55, y: 4.55, width: 14.9, height: 16.9))
                .stroke(FAMColor.copper, style: style)
                .frame(width: mWidth, height: c)
                .scaleEffect(folded ? 0.4 : 1)
                .offset(x: folded ? -toAFromM : 0)
                .opacity(folded ? 0 : 1)
        }
    }
}

/// The log-out splash: the FAM mark over everything (`showSplash`), faded
/// out over .35 s.
struct SplashLayer: View {
    let shown: Bool

    var body: some View {
        ZStack {
            if shown {
                FAMColor.background
                    .ignoresSafeArea()
                    .overlay { Wordmark(size: 30) }
                    .transition(.opacity)
            }
        }
        .animation(.easeOut(duration: 0.35), value: shown)
    }
}

// MARK: - The Terms, agreed (§228, `#termsOverlay`)

/// Over everything, with no way past but Continue: "We've updated our
/// Terms" for an account that agreed to an older version, "One thing
/// before you go on" for one that never did. Continue waits for the tick.
/// Held while the first run is under way (§962, D15): there the Terms are
/// a tick on "Who are you?", above Next, and the card never opens over it.
struct TermsLayer: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        ZStack {
            if let owed = model.termsOwed, !model.inFirstRun {
                OverlayModal(close: {}) {
                    TermsCard(owed: owed)
                }
                .transition(.opacity)
            }
        }
        .animation(.easeOut(duration: 0.2), value: model.termsOwed)
    }
}

struct TermsCard: View {
    @EnvironmentObject private var model: AppModel
    let owed: TermsState
    @State private var agreed = false
    @State private var working = false

    var body: some View {
        ModalTitle(text: owed.acceptedVersion != nil ? "We\u{2019}ve updated our Terms"
                                                     : "One thing before you go on")
        Text("To keep using your FAM account, please agree to FAM\u{2019}s terms.")
            .font(FAMFont.body(12.5))
            .foregroundStyle(FAMColor.textMuted)
            .lineSpacing(5)
            .fixedSize(horizontal: false, vertical: true)
        Button { agreed.toggle() } label: {
            HStack(alignment: .top, spacing: 10) {
                Image(systemName: agreed ? "checkmark.square.fill" : "square")
                    .font(.system(size: 17))
                    .foregroundStyle(agreed ? FAMColor.copper : FAMColor.borderStrong)
                TermsSentence()
            }
        }
        .buttonStyle(.press)
        .accessibilityAddTraits(agreed ? .isSelected : [])
        .padding(.top, 14)
        HStack {
            Spacer()
            ModalButton(label: "Continue", primary: true, enabled: agreed && !working) {
                working = true
                Task {
                    await model.acceptTerms()
                    working = false
                }
            }
        }
        .padding(.top, 16)
    }
}

// MARK: - The update screen (426, `clientStatusSeen`)

/// A retired build: nothing else would work, so this is all there is - the
/// server's sentence and the store link it sent. With no link, the App
/// Store app itself is opened (the closest place an iPhone updates from).
struct UpdateRequiredView: View {
    let notice: UpdateNotice

    var body: some View {
        VStack(spacing: 0) {
            Spacer()
            Wordmark(size: 30).padding(.bottom, 26)
            Text("Update FAM")
                .font(FAMFont.heading(20, .semibold))
                .foregroundStyle(FAMColor.text)
            Text(notice.message)
                .font(FAMFont.body(13.5))
                .foregroundStyle(FAMColor.textMuted)
                .multilineTextAlignment(.center)
                .lineSpacing(4)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 12)
            Spacer()
            Button("Update FAM") { openStore() }
                .buttonStyle(EntryButtonStyle(primary: true))
                .padding(.bottom, 24)
        }
        .padding(.horizontal, 28)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(FAMColor.background.ignoresSafeArea())
    }

    private func openStore() {
        let link = notice.link.isEmpty ? "itms-apps://apps.apple.com/" : notice.link
        if let url = URL(string: link) { UIApplication.shared.open(url) }
    }
}

// MARK: - The waitlist's status page (`/waitlist/me`, decision 2)

/// "<First>, you're a / Founding FAM member · #place", today's samples,
/// the place card (or "You're in." with Open FAM), "Move up the list" with
/// the link to copy and share, Your FAM with its invite slots and the
/// friend search, and the menu: Sign out, Delete account (no profile while
/// waiting, §749 - it comes once let in).
struct WaitlistStatusPage: View {
    @EnvironmentObject private var model: AppModel

    @State private var page: WaitlistMe?
    @State private var problem = ""
    /// The settings button's menu, as FAM's own action sheet.
    @State private var menu: SheetSpec?
    @State private var confirmDelete = false
    @State private var confirmSignOut = false
    @State private var share: [Any]?
    /// "Who's it for?" (§1017).
    @State private var inviting = false
    /// "Have a FAM Ambassador code?" (§649): the code, its refusal, and
    /// whether it is being sent.
    @State private var ambassadorCode = ""
    @State private var ambassadorProblem = ""
    @State private var ambassadorSending = false
    /// The arrivals already said at the top (§1018).
    @State private var told: Set<String> = []

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) {
                top
                Button { openAbout() } label: {
                    HStack(spacing: 6) {
                        Text("Learn more about FAM")
                        // `.learn-btn svg`: the page's right arrow.
                        WebIcon(path: Icons.arrowRight, size: 17, line: 2.2)
                    }
                    .font(FAMFont.body(12.5, .semibold))
                    .foregroundStyle(FAMColor.copper)
                }
                .buttonStyle(.press)
                .padding(.top, 14)
                hello.padding(.top, 18)
                SampleCarousel().padding(.top, 18)
                if let page {
                    placeOrGranted(page).padding(.top, 18)
                    if page.status != "active" { ambassadorCard.padding(.top, 14) }
                    shareCard.padding(.top, 14)
                    WaitlistFamSection(page: page, invite: { inviting = true }, copy: { copyLink() },
                                       reload: { await load() })
                        .padding(.top, 22)
                }
                if !problem.isEmpty {
                    Text(problem)
                        .font(FAMFont.body(12.5))
                        .foregroundStyle(FAMColor.coral)
                        .fixedSize(horizontal: false, vertical: true)
                        .padding(.top, 14)
                }
                // iOS's own: ask again now rather than reopening the app.
                Button("Check again") { Task { await model.open() } }
                    .buttonStyle(OutlineButtonStyle())
                    .frame(maxWidth: .infinity)
                    .padding(.top, 26)
                // D13 (§961): joined by email, then Continue with Apple.
                FindMyAccountLine().padding(.top, 10)
            }
            .padding(.horizontal, 22)
            .padding(.bottom, 30)
        }
        .refreshable { await load() }
        .background(FAMColor.background.ignoresSafeArea())
        .task { await load() }
        // A row closes the sheet, then acts once it has gone.
        .famSheet(item: $menu) { spec in FAMActionSheet(spec: spec) }
        .alert("Delete your FAM account?", isPresented: $confirmDelete) {
            Button("Delete", role: .destructive) { deleteAccount() }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("Your place in line, your profile and your invites go with it. This can\u{2019}t be undone.")
        }
        .alert("Sign out?", isPresented: $confirmSignOut) {
            Button("Sign out") { Task { await model.signOut() } }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("You don\u{2019}t have a password yet, so you can\u{2019}t sign back in until you\u{2019}re let in \u{2014} we\u{2019}ll send you a link then. Sign out anyway?")
        }
        .sheet(isPresented: Binding(get: { share != nil }, set: { if !$0 { share = nil } })) {
            ActivityView(items: share ?? []) { share = nil }
        }
        .inviteSender(model, open: $inviting, sender: page?.name ?? "") { ownItems }
        // A shared link while one of this page's cards is up: the cards go,
        // so the shared screen is not drawn underneath them (audit 4).
        .onChange(of: model.sharedListen?.id) { _, id in
            guard id != nil else { return }
            menu = nil
            share = nil
            inviting = false
            confirmDelete = false
            confirmSignOut = false
        }
    }

    private var top: some View {
        HStack {
            Wordmark(size: 26)
            Spacer()
            Button {
                menu = SheetSpec(actions: [
                    SheetAction(label: "Sign out") { signOut() },
                    SheetAction(label: "Delete account", danger: true) { confirmDelete = true },
                ])
            } label: {
                Image(systemName: "gearshape")
                    .font(.system(size: 18, weight: .medium))
                    .foregroundStyle(FAMColor.text)
                    .frame(width: 40, height: 40)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.press)
            .accessibilityLabel("Settings")
        }
        .padding(.top, 14)
    }

    /// `drawPlace`'s greeting.
    private var hello: some View {
        let first = (page?.name ?? "").split(separator: " ").first.map(String.init) ?? ""
        let place = page?.place ?? 0
        let granted = page?.status == "active"
        let tag = (place > 0 && !granted) ? " \u{00B7} #" + Self.count(place) : ""
        return VStack(alignment: .leading, spacing: 2) {
            Text(first.isEmpty ? "You\u{2019}re a" : first + ", you\u{2019}re a")
                .font(FAMFont.heading(22, .medium))
                .foregroundStyle(FAMColor.textMuted)
            Text("Founding FAM member" + tag)
                .font(FAMFont.heading(26, .semibold))
                .foregroundStyle(FAMColor.text)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    @ViewBuilder
    private func placeOrGranted(_ page: WaitlistMe) -> some View {
        if page.status == "active" {
            WaitlistCard {
                Text("You\u{2019}re in.")
                    .font(FAMFont.heading(30, .semibold))
                    .foregroundStyle(FAMColor.text)
                Text("Your friends are already there. Set up your profile in the app.")
                    .font(FAMFont.body(13))
                    .foregroundStyle(FAMColor.textMuted)
                    .padding(.top, 6)
                Button("Open FAM") { Task { await model.open() } }
                    .buttonStyle(EntryButtonStyle(primary: true))
                    .padding(.top, 16)
            }
        } else {
            WaitlistPlaceCard(page: page)
        }
    }

    /// The web's `#ambCard` (§649, the owner 11.18): a FAM Ambassador code
    /// lets its account off the waitlist now; in, the app opens.
    private var ambassadorCard: some View {
        WaitlistCard {
            Text("Have a FAM Ambassador code?")
                .font(FAMFont.heading(20, .semibold))
                .foregroundStyle(FAMColor.text)
            Text("Enter it and you\u{2019}re in, now.")
                .font(FAMFont.body(13))
                .foregroundStyle(FAMColor.textMuted)
                .padding(.top, 6)
            TextField("", text: $ambassadorCode,
                      prompt: Text("FAM-XXXX-XXXX").foregroundColor(FAMColor.textFaint))
                .textInputAutocapitalization(.characters)
                .autocorrectionDisabled()
                .submitLabel(.go)
                .onSubmit { enterAmbassadorCode() }
                .youInput()
                .padding(.top, 14)
            if !ambassadorProblem.isEmpty {
                Text(ambassadorProblem)
                    .font(FAMFont.body(12.5))
                    .foregroundStyle(FAMColor.coral)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.top, 8)
            }
            Button(ambassadorSending ? "Letting you in\u{2026}" : "Let me in") { enterAmbassadorCode() }
                .buttonStyle(EntryButtonStyle(primary: true))
                .disabled(ambassadorSending)
                .padding(.top, 14)
        }
    }

    private func enterAmbassadorCode() {
        let code = ambassadorCode.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !code.isEmpty, !ambassadorSending else { return }
        ambassadorProblem = ""
        ambassadorSending = true
        Task {
            if let problem = await model.enterAmbassadorCode(code) {
                ambassadorProblem = problem
                ambassadorSending = false
                return
            }
            model.nowPlaying.say("You\u{2019}re a FAM Ambassador")
            // Let in: `/api/auth/me` again, and the app opens as it does
            // for anybody let in (its first step may be the password).
            await model.open()
            ambassadorSending = false
        }
    }

    private var shareCard: some View {
        WaitlistCard {
            Text("Move up the list")
                .font(FAMFont.heading(18, .semibold))
                .foregroundStyle(FAMColor.text)
            Text("Share the waitlist to five friends to earn a free month!")
                .font(FAMFont.body(13))
                .foregroundStyle(FAMColor.textMuted)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 6)
            if let fm = page?.freeMonth {
                WaitlistFreeMonthProgress(month: fm)
                    .padding(.top, 12)
            }
            HStack(spacing: 8) {
                Text(link)
                    .font(FAMFont.body(12.5))
                    .foregroundStyle(FAMColor.text)
                    .lineLimit(1)
                    .truncationMode(.middle)
                    .textSelection(.enabled)
                    .padding(.horizontal, 12)
                    .frame(maxWidth: .infinity, minHeight: 40, alignment: .leading)
                    .background(FAMColor.background, in: RoundedRectangle(cornerRadius: 10))
                    .overlay(RoundedRectangle(cornerRadius: 10).stroke(FAMColor.borderStrong))
                    .accessibilityLabel("Your invite link")
                Button("Copy") { copyLink() }
                    .buttonStyle(OutlineButtonStyle())
            }
            .padding(.top, 12)
            Button { share = ownItems } label: {
                HStack(spacing: 8) {
                    Text("Share your link")
                    // `.cta svg`: the same arrow as the join's.
                    WebIcon(path: Icons.arrowRight, size: 20, line: 2)
                }
            }
            .buttonStyle(EntryButtonStyle(primary: true))
            .padding(.top, 12)
        }
    }

    /// The referral link, never relative (`link()`).
    private var link: String {
        let raw = page?.referralLink ?? ""
        if raw.hasPrefix("http") { return raw }
        return model.api.base.absoluteString + raw
    }

    private func copyLink() {
        UIPasteboard.general.string = link
        model.nowPlaying.say("Invite link copied")
    }

    /// `shareLink()`: the web's title ("FAM", an email's subject), its words
    /// and this member's own link.
    private var ownItems: [Any] {
        var items: [Any] = [ShareTextItem(text: "Come get early access to FAM with me.", subject: "FAM")]
        if let url = URL(string: link) { items.append(url) }
        return items
    }

    private func load() async {
        do {
            page = try await model.api.waitlistMe()
            problem = ""
            // Your FAM is further down, so who came is said at the top too,
            // once (§1018); their envelope opens when it is scrolled to.
            if let came = page?.fam?.compactMap(\.invitation).first(where: { !told.contains($0.token) }) {
                told.insert(came.token)
                model.nowPlaying.say(came.line)
            }
        } catch FAMError.signedOut {
            await model.open()
        } catch {
            problem = SocialModel.sentence(error, else: "Something went wrong. Try again.")
        }
    }

    /// Joined with the email alone (§606): no password while waiting, so a
    /// signed-out member is back in only from the let-in link. Said first.
    private func signOut() {
        if page?.details?.hasPassword == false {
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.35) { confirmSignOut = true }
            return
        }
        Task { await model.signOut() }
    }

    private func deleteAccount() {
        Task {
            do {
                try await model.deleteAccount()
            } catch {
                model.nowPlaying.say(SocialModel.sentence(error, else: "Could not delete that"))
            }
        }
    }

    private func openAbout() {
        let base = model.api.base.absoluteString
        if let url = URL(string: base + "/waitlist#about") { UIApplication.shared.open(url) }
    }

    static func count(_ n: Int) -> String {
        let f = NumberFormatter()
        f.numberStyle = .decimal
        f.locale = Locale(identifier: "en_US")
        return f.string(from: NSNumber(value: n)) ?? String(n)
    }
}

/// "You're in. Set your password" (§606, the web's
/// `#screen-password-first`): the first step for an account let in off the
/// waitlist with the email alone (`/api/auth/me` `password_needed`). It sets
/// the first with `/api/auth/password/set`. No X and no skip: without it,
/// signing out is locked out. The app's own rule and sentences; the log-in's
/// show/hide eye. (§571's status-page card is gone: waiting needs none.)
struct PasswordFirstView: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) {
                Text("You\u{2019}re in. Set your password")
                    .font(FAMFont.heading(26, .semibold))
                    .foregroundStyle(FAMColor.text)
                    .fixedSize(horizontal: false, vertical: true)
                Text("You joined the waitlist with just your email. Choose a password and type it twice, so you can sign in on any device.")
                    .font(FAMFont.body(14))
                    .foregroundStyle(FAMColor.textMuted)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.top, 8)
                FirstPasswordFields(done: { await model.passwordSet() })
                    .padding(.top, 18)
            }
            .padding(.horizontal, 22)
            .padding(.top, 48)
        }
        .doorDark()
    }
}

/// The password, typed twice (§619), each field with its own show/hide
/// eye, and the Set button (§606's first step).
struct FirstPasswordFields: View {
    @EnvironmentObject private var model: AppModel
    /// What happens once it is set.
    let done: () async -> Void

    @State private var password = ""
    @State private var confirm = ""
    @State private var showPassword = false
    @State private var showConfirm = false
    @State private var working = false
    @State private var problem = ""
    @FocusState private var field: Field?

    enum Field { case password, confirm }

    /// `drawPasswordMatch`: both typed, the same, and long enough.
    private var matched: Bool { !confirm.isEmpty && confirm == password && password.count >= 8 }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text("Password").monoLabel(9).padding(.bottom, 7)
            secret(text: $password, shown: $showPassword,
                   prompt: "Choose a password (at least 8 characters)",
                   label: "Password", which: .password)
                .onSubmit { field = .confirm }
                .submitLabel(.next)
            Text("Confirm password").monoLabel(9).padding(.top, 14).padding(.bottom, 7)
            secret(text: $confirm, shown: $showConfirm,
                   prompt: "Type it again",
                   label: "Confirm password", which: .confirm)
                .onSubmit { Task { await set() } }
                .submitLabel(.go)
            // "Passwords match" with a tick once they agree (9B, §723,
            // `drawPasswordMatch`); never "don't match" while the second
            // is still being typed - that is said on Set password.
            if matched {
                HStack(spacing: 6) {
                    WebIcon(path: Icons.check, size: 15, line: 3)
                    Text("Passwords match")
                        .font(FAMFont.body(12.5, .semibold))
                }
                .foregroundStyle(FAMColor.sage)
                .padding(.top, 8)
                .transition(.opacity)
                .accessibilityElement(children: .combine)
                .accessibilityAddTraits(.updatesFrequently)
            }
            if !problem.isEmpty {
                Text(problem)
                    .font(FAMFont.body(12.5))
                    .foregroundStyle(FAMColor.coral)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.top, 10)
            }
            Button {
                Task { await set() }
            } label: {
                // The page only disables it while it works (`#pwSetBtn`).
                Text("Set password")
            }
            .buttonStyle(EntryButtonStyle(primary: true))
            .disabled(working)
            .padding(.top, 12)
        }
    }

    /// One password box with the eye on its right (`.pw-row`).
    private func secret(text: Binding<String>, shown: Binding<Bool>,
                        prompt: String, label: String, which: Field) -> some View {
        HStack {
            Group {
                if shown.wrappedValue {
                    TextField("", text: text,
                              prompt: Text(prompt).foregroundColor(FAMColor.textFaint))
                } else {
                    SecureField("", text: text,
                                prompt: Text(prompt).foregroundColor(FAMColor.textFaint))
                }
            }
            .textContentType(.newPassword)
            .textInputAutocapitalization(.never)
            .autocorrectionDisabled()
            .accessibilityLabel(label)
            .focused($field, equals: which)
            // `maxlength="1024"`: the field takes no more.
            .onChange(of: text.wrappedValue) { _, typed in
                if typed.count > 1024 { text.wrappedValue = String(typed.prefix(1024)) }
                problem = ""
            }
            Button { shown.wrappedValue.toggle() } label: {
                Image(systemName: shown.wrappedValue ? "eye.slash" : "eye")
                    .foregroundStyle(FAMColor.textMuted)
            }
            .accessibilityLabel(shown.wrappedValue ? "Hide password" : "Show password")
            .accessibilityAddTraits(shown.wrappedValue ? .isSelected : [])
        }
        .modifier(FieldBox())
    }

    private func set() async {
        guard !working else { return }
        guard !password.isEmpty else {
            problem = "Enter your password."
            return
        }
        guard password.count >= 8 else {
            problem = "Use at least 8 characters for your password."
            return
        }
        guard !confirm.isEmpty else {
            problem = "Type your password again to confirm it."
            return
        }
        guard confirm == password else {
            problem = "Those passwords don\u{2019}t match."
            return
        }
        problem = ""
        working = true
        defer { working = false }
        do {
            try await model.api.setPassword(password)
            password = ""
            confirm = ""
            showPassword = false
            showConfirm = false
            model.nowPlaying.say("Password set")
            await done()
        } catch {
            problem = SocialModel.sentence(error, else: "That did not work")
        }
    }
}

/// The status page's `.card`.
struct WaitlistCard<Content: View>: View {
    @ViewBuilder var content: () -> Content

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            content()
        }
        .padding(18)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(FAMColor.surface, in: RoundedRectangle(cornerRadius: 16))
        .overlay(RoundedRectangle(cornerRadius: 16).stroke(FAMColor.border))
    }
}

/// `#placeCard`: the exact place, the biggest thing on the page, its
/// sentence, and the You → Full access rail with its five ticks.
struct WaitlistPlaceCard: View {
    let page: WaitlistMe

    var body: some View {
        WaitlistCard {
            HStack(alignment: .center, spacing: 14) {
                Text(placeText)
                    .font(FAMFont.heading(40, .bold))
                    .foregroundStyle(FAMColor.copper)
                    .minimumScaleFactor(0.6)
                    .lineLimit(1)
                VStack(alignment: .leading, spacing: 3) {
                    Text("Your place on the waitlist").monoLabel(9)
                    Text(sentence)
                        .font(FAMFont.body(13))
                        .foregroundStyle(FAMColor.text)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            rail.padding(.top, 18)
            Text("Invite friends to move up faster.")
                .font(FAMFont.body(12))
                .foregroundStyle(FAMColor.textMuted)
                .padding(.top, 10)
        }
    }

    private var placeText: String {
        let place = page.place ?? 0
        return place > 0 ? "#" + WaitlistStatusPage.count(place) : "\u{2014}"
    }

    /// `drawPlace`'s three sentences.
    private var sentence: String {
        if page.inNextBatch == true { return "You\u{2019}re in the next batch. Keep an eye on your inbox." }
        if (page.cutoff ?? 0) > 0, let until = page.placesUntil {
            return WaitlistStatusPage.count(until) + (until == 1 ? " place" : " places") + " until full access."
        }
        let total = page.total ?? 0
        return total > 0 ? "Out of " + WaitlistStatusPage.count(total) + " on the list." : "You\u{2019}re moving up the list."
    }

    /// How much of the line in front of them is already inside the cutoff.
    private var share: Double {
        if page.inNextBatch == true { return 1 }
        let place = Double(page.place ?? 0)
        let cutoff = Double(page.cutoff ?? 0)
        guard place > 0, cutoff > 0 else { return 0 }
        return min(1, cutoff / place)
    }

    private var rail: some View {
        VStack(spacing: 6) {
            HStack {
                Text("You").monoLabel(9)
                Spacer()
                Text("Full access").monoLabel(9)
            }
            GeometryReader { geo in
                railBody(width: geo.size.width)
            }
            .frame(height: 14)
        }
        .accessibilityHidden(true)
    }

    private func railBody(width: CGFloat) -> some View {
        let inner = max(0, width - 24)
        let frac = CGFloat(share)
        return ZStack(alignment: .leading) {
            Capsule().fill(FAMColor.border).frame(height: 4).padding(.horizontal, 12)
            Capsule().fill(FAMColor.copper).frame(width: inner * frac, height: 4).padding(.leading, 12)
            ForEach(1...5, id: \.self) { i in
                Circle()
                    .fill(CGFloat(i) / 6 <= frac ? FAMColor.copper : FAMColor.borderStrong)
                    .frame(width: 6, height: 6)
                    .offset(x: 12 + inner * CGFloat(i) / 6 - 3)
            }
            Circle()
                .fill(FAMColor.copper)
                .frame(width: 14, height: 14)
                .overlay(Circle().stroke(FAMColor.background, lineWidth: 2))
                .offset(x: 12 + inner * min(frac, 0.97) - 7)
            Circle()
                .stroke(FAMColor.copper, lineWidth: 2)
                .frame(width: 10, height: 10)
                .offset(x: width - 12 - 5)
        }
    }
}

/// "Your FAM": the friend search while on the list (by name or handle, or
/// an email or number typed whole; nobody found is the invite card), then
/// the faces - invitees first - with "in FAM" under anybody already in,
/// and at least three empty slots that invite.
struct WaitlistFamSection: View {
    @EnvironmentObject private var model: AppModel
    let page: WaitlistMe
    let invite: () -> Void
    let copy: () -> Void
    let reload: () async -> Void

    @State private var words = ""
    @State private var found: [WaitlistPerson] = []
    @State private var searched = ""
    @State private var adding: Set<String> = []

    private var searching: Bool { page.admin == true || page.status != "active" }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                Text("Your FAM").monoLabel(9)
                Spacer()
                // The web's Share here copies the link (`copyLink`).
                Button { copy() } label: {
                    HStack(spacing: 5) {
                        WebIcon(path: Icons.personPlus, size: 18, line: 1.7)
                        Text("Share")
                    }
                    .font(FAMFont.mono(10))
                    .foregroundStyle(FAMColor.text)
                }
                .buttonStyle(.press)
            }
            if searching { searchField.padding(.top, 12) }
            if searching && !searched.isEmpty { results.padding(.top, 10) }
            faces.padding(.top, 14)
            // Who came by an invitation made for them (§1018).
            ForEach((page.fam ?? []).compactMap(\.invitation), id: \.token) { came in
                Text(came.line)
                    .font(FAMFont.body(12.5))
                    .foregroundStyle(FAMColor.textMuted)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.top, 10)
            }
        }
        .task(id: words) { await search() }
    }

    private var searchField: some View {
        HStack(spacing: 8) {
            Image(systemName: "magnifyingglass")
                .font(.system(size: 13, weight: .semibold))
                .foregroundStyle(FAMColor.textFaint)
            TextField("", text: $words,
                      prompt: Text("Search friends on the waitlist...").foregroundColor(FAMColor.textFaint))
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
                .font(FAMFont.body(13))
                .foregroundStyle(FAMColor.text)
                .accessibilityLabel("Search friends on the waitlist by name, email or phone number")
        }
        .padding(.horizontal, 12)
        .frame(minHeight: 40)
        .background(FAMColor.surface, in: Capsule())
        .overlay(Capsule().stroke(FAMColor.borderStrong))
    }

    private var results: some View {
        VStack(alignment: .leading, spacing: 8) {
            ForEach(found) { person in
                resultRow(person)
            }
            inviteCard
        }
    }

    private func resultRow(_ p: WaitlistPerson) -> some View {
        let done = p.added || p.friend
        let label = p.friend ? "Friends" : (p.added ? "Added" : "Add")
        return HStack(spacing: 10) {
            Face(name: p.name, handle: p.handle, avatar: p.avatar, size: 36)
            VStack(alignment: .leading, spacing: 2) {
                Text(p.name.isEmpty ? "@" + p.handle : p.name)
                    .font(FAMFont.body(13, .bold))
                    .foregroundStyle(FAMColor.text)
                Text(p.waitlisted ? "On the waitlist" : "In FAM")
                    .font(FAMFont.body(11.5))
                    .foregroundStyle(FAMColor.textMuted)
            }
            Spacer(minLength: 6)
            ModalButton(label: label, primary: !done, enabled: !done && !adding.contains(p.userId)) {
                add(p)
            }
        }
        .padding(10)
        .background(FAMColor.surface, in: RoundedRectangle(cornerRadius: 12))
        .overlay(RoundedRectangle(cornerRadius: 12).stroke(FAMColor.border))
    }

    private var inviteCard: some View {
        HStack(spacing: 10) {
            Image(systemName: "person.2")
                .font(.system(size: 15))
                .foregroundStyle(FAMColor.copper)
                .frame(width: 36, height: 36)
            Text("Can\u{2019}t find your friend on the waitlist? Invite them and move up the waitlist!")
                .font(FAMFont.body(12))
                .foregroundStyle(FAMColor.textMuted)
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 6)
            ModalButton(label: "Invite", primary: true) { invite() }
        }
        .padding(10)
        .background(FAMColor.surface, in: RoundedRectangle(cornerRadius: 12))
        .overlay(RoundedRectangle(cornerRadius: 12).stroke(FAMColor.border))
    }

    private var faces: some View {
        let people = page.fam ?? []
        let empty = max(3, 5 - people.count)
        return ScrollView(.horizontal, showsIndicators: false) {
            HStack(alignment: .top, spacing: 14) {
                ForEach(Array(people.enumerated()), id: \.offset) { i, p in
                    famFace(p, turn: min(i, 5))
                }
                ForEach(0..<empty, id: \.self) { _ in
                    Button { invite() } label: {
                        Image(systemName: "plus")
                            .font(.system(size: 16, weight: .medium))
                            .foregroundStyle(FAMColor.textMuted)
                            .frame(width: 52, height: 52)
                            .overlay(Circle().stroke(FAMColor.borderStrong, style: StrokeStyle(lineWidth: 1.2, dash: [4, 3])))
                    }
                    .buttonStyle(.press)
                    .accessibilityLabel("Invite someone")
                }
            }
        }
        // The card rises past the row's top as an envelope opens.
        .scrollClipDisabled()
    }

    private func famFace(_ p: WaitlistFamPerson, turn: Int) -> some View {
        let name = p.name ?? ""
        let handle = p.handle ?? ""
        let first = (name.isEmpty ? handle : name).split(separator: " ").first.map(String.init) ?? ""
        return VStack(spacing: 4) {
            InviteArrival(invite: p.invitation, name: name, size: 52, turn: turn,
                          seen: { token in Task { await model.api.stampInvite(token, "seen") } }) {
                Face(name: name, handle: handle, avatar: p.avatar ?? "", size: 52)
            }
            Text(first)
                .font(FAMFont.body(11.5, .semibold))
                .foregroundStyle(FAMColor.text)
                .lineLimit(1)
            if p.waitlisted != true {
                Text("in FAM").monoLabel(8)
            }
        }
        .frame(width: 58)
    }

    /// Typing waits a moment (250 ms), then asks from two characters.
    private func search() async {
        let term = words.split(whereSeparator: { $0.isWhitespace }).joined(separator: " ")
        guard term.count >= 2 else {
            found = []
            searched = ""
            return
        }
        try? await Task.sleep(nanoseconds: 250_000_000)
        if Task.isCancelled { return }
        let people = (try? await model.api.waitlistPeople(term)) ?? []
        if Task.isCancelled { return }
        found = people
        searched = term
    }

    private func add(_ p: WaitlistPerson) {
        adding.insert(p.userId)
        Task {
            do {
                let answer = try await model.api.waitlistAdd(userID: p.userId)
                let friend = answer.friend == true
                let named = p.name.isEmpty ? "@" + p.handle : p.name
                found = found.map { row in
                    guard row.userId == p.userId else { return row }
                    return WaitlistPerson(userId: row.userId, name: row.name, handle: row.handle,
                                          avatar: row.avatar, initials: row.initials,
                                          waitlisted: row.waitlisted, added: true, friend: friend)
                }
                model.nowPlaying.say(friend ? "You and " + named + " are FAM"
                                            : "Added. They\u{2019}re FAM when they add you back.")
                if friend { await reload() }
            } catch {
                model.nowPlaying.say(SocialModel.sentence(error, else: "Something went wrong. Try again."))
            }
            adding.remove(p.userId)
        }
    }
}

/// The free month's progress on the share card (§577), as the web's
/// `drawFreeMonth`: one bar per friend of the five, filled as each joins
/// with the link, and the line under it - how many more, or that it is
/// earned and when it runs.
struct WaitlistFreeMonthProgress: View {
    let month: WaitlistFreeMonth

    private var filled: Int { month.earned ? month.needed : min(month.invites, month.needed) }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 8) {
                ForEach(0..<max(month.needed, 0), id: \.self) { i in
                    Capsule()
                        .fill(i < filled ? FAMColor.copper : FAMColor.borderStrong)
                        .frame(height: 8)
                        .frame(maxWidth: .infinity)
                }
            }
            .accessibilityHidden(true)
            Text(Self.line(month))
                .font(FAMFont.body(15, month.earned ? .semibold : .regular))
                .foregroundStyle(month.earned ? FAMColor.copper : FAMColor.textMuted)
                .fixedSize(horizontal: false, vertical: true)
        }
        .accessibilityElement(children: .combine)
    }

    /// The web's sentences, word for word.
    static func line(_ m: WaitlistFreeMonth) -> String {
        if m.earned {
            if let starts = m.starts, let ends = m.ends {
                return "Free month earned: \(day(starts)) to \(day(ends))."
            }
            return "Free month earned. It starts the day FAM opens to everyone."
        }
        return "\(m.invites) of \(m.needed) friends joined. \(m.remaining) more for a free month."
    }

    /// "December 1": the launch day is midnight UTC, so read it in UTC.
    private static func day(_ t: Double) -> String {
        let f = DateFormatter()
        f.setLocalizedDateFormatFromTemplate("MMMMd")
        f.timeZone = TimeZone(identifier: "UTC")
        return f.string(from: Date(timeIntervalSince1970: t))
    }
}

