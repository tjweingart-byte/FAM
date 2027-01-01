import FAMSafety
import SwiftUI

/// YourFAM, the listener's own profile (`#screen-profile`, `renderProfile`,
/// shots 04-12): the wordmark and the gear, the hero (your face, the name,
/// place · @handle), friends / vibes / playlists, Edit profile and Saved
/// for Later, the interests line the server chose (`op-profile-hub`), and
/// Listening | Rankings (§727, `ProfileStats.swift`), which replaced the
/// Vibes / Playlists grid. Settings and the shelves are pushed on this
/// tab's stack; Edit profile comes up over it and goes back to it.
struct YouView: View {
    @EnvironmentObject private var model: AppModel
    @EnvironmentObject private var social: SocialModel
    @EnvironmentObject private var you: YouModel

    @State private var editing = false
    /// Your QR code (§671).
    @State private var qr: QRSubject?
    @State private var story: StoryReel?
    /// The note composer, from your picture or its (+) (§297).
    @State private var composing: StoryEditorSubject?
    /// Your picture, pressed and held, enlarged in place as a friend's is
    /// (§956); held down before it grows; where it sits on screen.
    @State private var photoZoomed = false
    @State private var photoPressed = false
    @State private var photoFrame: CGRect = .zero
    @AppStorage("storiesSeen") private var seenJSON = "{}"

    /// The top strip's wash (`.screen-top`: copper 24% over the page), in
    /// either theme.
    static let wash = FAMColor.wash

    var body: some View {
        NavigationStack(path: $model.youPath) {
            hub
                .toolbar(.hidden, for: .navigationBar)
                // iOS's own swipe back, with the bar hidden (§682).
                .background(EdgeSwipeBack().frame(width: 0, height: 0))
                .navigationDestination(for: YouRoute.self) { route in
                    YouScreen(route: route)
                        .toolbar(.hidden, for: .navigationBar)
                }
        }
        .pageSheetCover(isPresented: $editing) {
            IdentityView(mode: .edit).famObjects(model)
        }
        .famSheet(item: $qr) { subject in ProfileQRCard(subject: subject).famObjects(model) }
        .fullScreenCover(item: $story) { reel in
            StoryViewer(reel: reel, markSeen: markSeen, seenAt: { seen[$0] ?? 0 },
                        openMine: { showMine() }, origin: reel.origin)
                .environmentObject(model)
                .tourCover()
        }
        .fullScreenCover(item: $composing) { subject in
            GrowsFromPress {
                StoryEditor(subject: subject, openMine: { showMine() })
                    .environmentObject(model)
            }
            .presentationBackground(.clear)
            .tourCover()
        }
        .task(id: model.listener?.userId) {
            await you.loadProfile()
            await social.loadGraph()
            social.checkNewFollowers()
            // The playlists number opens myFAM's playlists (§727): if
            // launch's own ask (§782) has not answered and myFAM has not
            // been shown yet, they are asked now (a faster start).
            if model.mixes.state != .ready { await model.mixes.load() }
        }
    }

    // MARK: - The page

    /// The hub's sections already drawn this session.
    private static let built = ArrivalBook()

    private static func arrive(_ n: Int) -> ArriveOnce {
        ArriveOnce(key: "hub:\(n)", delay: Double(n) * 0.08, book: built, blur: 2, duration: 0.3)
    }

    private var hub: some View {
        ScrollView {
            VStack(spacing: 0) {
                header
                content
            }
            .padding(.horizontal, 18)
            .padding(.top, 2)
            .padding(.bottom, 18)
            .background(alignment: .top) {
                // Attached to the content, so the wash scrolls with it.
                LinearGradient(colors: [Self.wash, FAMColor.background], startPoint: .top, endPoint: .bottom)
                    .frame(height: 290)
            }
        }
        .refreshable {
            await you.loadProfile()
            await you.refreshStats(force: true)
        }
        // The strip under the clock is opaque (`.screen-top`): nothing
        // scrolls under it.
        .clipped()
        .coordinateSpace(name: "youScreen")
        .overlay {
            // While your picture is enlarged, a tap outside it puts it back
            // and presses nothing under the finger; a tap on it does nothing.
            if photoZoomed {
                Color.clear
                    .contentShape(Rectangle())
                    .onTapGesture(coordinateSpace: .named("youScreen")) { at in
                        if FaceZoom.inside(at, frame: photoFrame) { return }
                        withAnimation(FaceZoom.out) { photoZoomed = false }
                    }
            }
        }
        // Left enlarged for another tab or screen: back at rest on return.
        .onDisappear { photoZoomed = false; photoPressed = false }
        .background(FAMColor.background, ignoresSafeAreaEdges: [])
        .background(Self.wash)
    }

    @ViewBuilder private var content: some View {
        if let p = you.profile {
            // The first draw of a session builds top down (round three,
            // §645 `hub-arrival` A): photo, numbers, buttons, interests,
            // the stats - 8 pt up out of a 2 pt blur, 300 ms on
            // `--ease-out`, 80 ms apart. Later opens move nothing.
            hero(p).modifier(Self.arrive(0)).zIndex(1)
            stats(p).modifier(Self.arrive(1))
            buttons(p).modifier(Self.arrive(2))
            interests(p).modifier(Self.arrive(3))
            // Listening | Rankings (§727), in place of the Vibes /
            // Playlists grid; the header above is unchanged.
            recent.modifier(Self.arrive(4))
            ProfileStatsSection().modifier(Self.arrive(5))
        } else if you.profileState == .failed {
            // The web clears the header and offers nothing (Q2): here the
            // gear stays and the page can be asked again.
            SocialNote(text: "Your profile could not load. Nothing is lost \u{2014} try again in a moment.") {
                Button("Try again") { Task { await you.loadProfile() } }
                    .font(FAMFont.body(12, .bold))
                    .foregroundStyle(FAMColor.copper)
                    .buttonStyle(.press)
            }
            .padding(.top, 2)
        } else {
            // Loading says so (§782: the page was blank until the profile
            // answered, and for good when it never did). No motion - the
            // words alone (`rule:motion`).
            SocialNote(text: "Loading\u{2026}")
                .padding(.top, 2)
        }
    }

    /// `.yf-head`: the wordmark centred, the 36 pt gear on the right; no (+)
    /// (`friends-vibes-first`).
    private var header: some View {
        ZStack {
            Wordmark(lead: "your", size: 28)
            HStack {
                Spacer()
                Button { model.youPath.append(.settings) } label: {
                    RoundIcon { WebIcon(path: YouIcons.gear, size: 17) }
                }
                .buttonStyle(.press)
                .accessibilityLabel("Settings")
            }
        }
        .frame(minHeight: 44)
        .padding(.top, 6)
        .padding(.bottom, 2)
    }

    // MARK: - Hero

    private func hero(_ p: MyProfile) -> some View {
        VStack(spacing: 0) {
            photo(p)
                .zIndex(1)
                .opacity(you.checkingPhoto ? 0.6 : 1)
                .animation(Motion.anim(.easeOut(duration: 0.15)), value: you.checkingPhoto)
            if you.checkingPhoto {
                Text("Checking photo\u{2026}")
                    .monoLabel(9, color: FAMColor.textFaint, tracking: 0.72)
                    .padding(.top, 6)
            }
            // Both wrap, centred, rather than being cut (`large-text`).
            Text(nameLine(p))
                .font(FAMFont.heading(24, .semibold))
                .foregroundStyle(FAMColor.text)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 12)
            Text(placeLine(p))
                .font(FAMFont.body(12))
                .foregroundStyle(FAMColor.textMuted)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 5)
            if model.listener?.ambassador == true { AmbassadorTag().padding(.top, 5) }
        }
        .frame(maxWidth: .infinity)
        .padding(.top, 8)
    }

    private func nameLine(_ p: MyProfile) -> String {
        let n = p.name ?? ""
        return n.isEmpty ? "Set up your profile" : n
    }

    /// "Philadelphia, PA, USA · @maya", "@maya", "… · no handle yet".
    private func placeLine(_ p: MyProfile) -> String {
        let place = p.location ?? ""
        let h = p.handle ?? ""
        let at = h.isEmpty ? "no handle yet" : "@" + h
        return place.isEmpty ? at : place + " \u{00B7} " + at
    }

    /// Your face: with a story up, the ring (copper while any of it is
    /// unseen, faint once seen) and a tap opens it; with none, a tap opens
    /// the note composer. The (+) badge - a button of its own beside the
    /// face, never inside it - always adds to your story (§297, account
    /// only). The picture is changed in Edit profile and Settings (Q4).
    private func photo(_ p: MyProfile) -> some View {
        let mine = p.stories ?? []
        let name = p.name ?? ""
        let handle = p.handle ?? ""
        // A photo changed in Settings shows at once, faint while it is
        // checked (§682).
        let avatar = you.pendingAvatar ?? p.avatar ?? ""
        let account = model.listener?.authenticated == true
        return ZStack(alignment: .bottomTrailing) {
            if !avatar.isEmpty {
                // A picture: held, it enlarges (§956); a tap does what it
                // always did - your story when ringed, else a note.
                Group {
                    if mine.isEmpty {
                        Face(name: name, handle: handle, avatar: avatar, size: 92, initialsSize: 28)
                    } else {
                        ZStack {
                            Circle().strokeBorder(ringColor(mine), lineWidth: 2)
                            Face(name: name, handle: handle, avatar: avatar, size: 86, initialsSize: 28)
                        }
                        .frame(width: 94, height: 94)
                    }
                }
                .modifier(FaceZoom(enabled: true, zoomed: $photoZoomed, pressed: $photoPressed,
                                   frame: $photoFrame, space: "youScreen",
                                   tap: { if !mine.isEmpty { openMyStory(p) } else if account { compose() } }))
                .accessibilityLabel(mine.isEmpty ? (account ? "Add to your story" : "Your picture") : "Your story")
            } else if mine.isEmpty && !account {
                Face(name: name, handle: handle, avatar: avatar, size: 92, initialsSize: 28)
            } else if mine.isEmpty {
                Button { compose() } label: {
                    Face(name: name, handle: handle, avatar: avatar, size: 92, initialsSize: 28)
                }
                .buttonStyle(.press)
                .accessibilityLabel("Add to your story")
            } else {
                Button { openMyStory(p) } label: {
                    ZStack {
                        Circle().strokeBorder(ringColor(mine), lineWidth: 2)
                        Face(name: name, handle: handle, avatar: avatar, size: 86, initialsSize: 28)
                    }
                    .frame(width: 94, height: 94)
                }
                .buttonStyle(.press)
                .accessibilityLabel("Your story")
            }
            if account && !photoZoomed {
                // `.yf-hero .yf-add`: 24 pt, the text colour, a 3 pt border
                // of the page, at the picture's bottom right.
                Button { compose() } label: {
                    ZStack {
                        Circle().fill(FAMColor.background).frame(width: 30, height: 30)
                        Circle().fill(FAMColor.text).frame(width: 24, height: 24)
                        WebIcon(path: Icons.plus, size: 11).foregroundStyle(FAMColor.background)
                    }
                    .contentShape(Circle())
                }
                .buttonStyle(.press)
                .accessibilityLabel("Add to your story")
            }
        }
    }

    private func compose() {
        guard model.listener?.authenticated == true else { return }
        GrowsFromPressOrigin.present { composing = .note() }
    }

    /// The snack's View after posting: your story, read again.
    private func showMine() {
        Task { @MainActor in
            await model.loadCircle()
            await you.loadProfile()
            try? await Task.sleep(nanoseconds: 350_000_000)
            // Not out of a face: nothing to grow from (`growStory` needs one pressed).
            if let p = you.profile { openMyStory(p, grows: false) }
        }
    }

    private func ringColor(_ stories: [Story]) -> Color {
        let last = stories.map(\.at).max() ?? 0
        return last > (seen["me"] ?? 0) ? FAMColor.copper : FAMColor.textFaint
    }

    // MARK: - Stats

    /// Three numbers, each a door. Friends opens Friends; vibes opens My
    /// Vibe (`openMyVibe`) and playlists myFAM's playlists
    /// (`openPlayFAM('mixes')`, §727): the grid they used to turn is gone,
    /// and a number that opens nothing is a dead control (`no-dead-controls`).
    private func stats(_ p: MyProfile) -> some View {
        let friends = p.follows?.friends ?? 0
        let vibes = p.echoCount ?? (p.echoes ?? []).count
        let mixes = (p.mixes ?? []).count
        let fresh = social.graph?.newFollowers?.count ?? 0
        return HStack(spacing: 0) {
            stat(friends, friends == 1 ? "friend" : "friends", badge: fresh) {
                social.open(.friends)
            }
            stat(vibes, vibes == 1 ? "vibe" : "vibes", badge: 0) {
                model.youPath.append(.myVibe)
            }
            stat(mixes, mixes == 1 ? "playlist" : "playlists", badge: 0) {
                model.openPlaylists()
            }
        }
        .padding(.top, 16)
    }

    /// A number (Bricolage 21 semibold) over its word (Geist 11 muted).
    /// Friends carries the new-followers count, cleared by opening Friends
    /// (Q10: the web fetches it and draws nothing).
    private func stat(_ n: Int, _ word: String, badge: Int, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            VStack(spacing: 2) {
                Text("\(n)")
                    .font(FAMFont.heading(21, .semibold))
                    .foregroundStyle(FAMColor.text)
                    .overlay(alignment: .topTrailing) {
                        if badge > 0 {
                            TabBadge(count: badge).offset(x: 14, y: -2)
                        }
                    }
                Text(word)
                    .font(FAMFont.body(11))
                    .foregroundStyle(FAMColor.textMuted)
            }
            .frame(maxWidth: .infinity)
            .padding(.vertical, 4)
            .contentShape(Rectangle())
        }
        .buttonStyle(.press)
        .accessibilityElement(children: .combine)
        .accessibilityHint(badge > 0 ? "\(badge) new" : "")
    }

    // MARK: - Edit profile, Saved for Later

    private func buttons(_ p: MyProfile) -> some View {
        let unnamed = (p.name ?? "").isEmpty
        return HStack(spacing: 7) {
            Button { editing = true } label: {
                Text(unnamed ? "Set up profile" : "Edit profile")
                    .font(FAMFont.body(12, .medium))
                    .foregroundStyle(FAMColor.text)
                    .padding(.horizontal, 14)
                    .frame(minHeight: 34)
                    .overlay(Capsule().stroke(FAMColor.borderStrong))
                    .contentShape(Capsule())
            }
            .buttonStyle(.press)
            Button { model.youPath.append(.saved) } label: {
                HStack(spacing: 7) {
                    WebIcon(path: YouIcons.bookmark, size: 14)
                    Text("Saved for Later").font(FAMFont.body(12, .medium))
                }
                // Outlined like Edit profile, never filled white (§1053).
                .foregroundStyle(FAMColor.text)
                .padding(.horizontal, 14)
                .frame(minHeight: 34)
                .overlay(Capsule().stroke(FAMColor.borderStrong))
                .contentShape(Capsule())
            }
            .buttonStyle(.press)
            // Find your friends (§665) and your QR code (§671), squares
            // after the two; the QR only once there is a handle to link.
            square(FindIcons.addPerson, label: "Find friends") { social.open(.friends) }
            if let h = p.handle, !h.isEmpty {
                square(FindIcons.qr, label: "Show your QR code") { qr = QRSubject(handle: h) }
            }
        }
        .frame(maxWidth: .infinity)
        .padding(.top, 14)
    }

    private func square(_ icon: Path, label: String, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            WebIcon(path: icon, size: 15)
                .foregroundStyle(FAMColor.text)
                .frame(width: 34, height: 34)
                .overlay(RoundedRectangle(cornerRadius: 10).stroke(FAMColor.borderStrong))
                .contentShape(RoundedRectangle(cornerRadius: 10))
        }
        .buttonStyle(.press)
        .accessibilityLabel(label)
    }

    // MARK: - Interests (`interests_shown`, at most `interests_max`)

    /// One line that scrolls sideways, cut at the edge on purpose; the
    /// server chose them and the order. Each chip opens its Topic screen
    /// (`openInterestAt`).
    private func interests(_ p: MyProfile) -> some View {
        let limit = max(1, p.interestsMax ?? 5)
        let shown = Array((p.interestsShown ?? []).prefix(limit))
        return VStack(alignment: .leading, spacing: 9) {
            Text("Interests").monoLabel(10, color: FAMColor.copper, tracking: 1.6)
            if shown.isEmpty {
                Button { editing = true } label: {
                    Text("Add interests in Edit profile")
                        .font(FAMFont.body(11))
                        .italic()
                        .foregroundStyle(FAMColor.textMuted)
                        .padding(.horizontal, 11)
                        .frame(minHeight: 26)
                        .overlay(Capsule().stroke(FAMColor.borderStrong))
                        .contentShape(Capsule())
                }
                .buttonStyle(.press)
            } else {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 7) {
                        ForEach(shown, id: \.id) { i in
                            // A label, never a door (§662).
                            InterestChip(label: i.label ?? i.id, logo: i.logo ?? "", height: 26, size: 11)
                        }
                    }
                    .padding(.vertical, 1)
                    .padding(.horizontal, 1)
                    .padding(.bottom, 2)
                }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.top, 16)
    }

    /// `.yf-recent` (§998, the owner: "You should be able to listen to the
    /// episodes you didnt finish in the recently listened episodes in
    /// YourFAM"): the two weeks of episodes, which were only behind Settings.
    private var recent: some View {
        let shape = RoundedRectangle(cornerRadius: 14)
        return Button { model.youPath.append(.history) } label: {
            HStack(spacing: 12) {
                VStack(alignment: .leading, spacing: 2) {
                    Text("Recently listened")
                        .font(FAMFont.body(14, .semibold))
                        .foregroundStyle(FAMColor.text)
                    Text("Finish anything you left part way")
                        .font(FAMFont.body(12))
                        .foregroundStyle(FAMColor.textMuted)
                }
                .multilineTextAlignment(.leading)
                .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 0)
                WebIcon(path: Icons.chevron, size: 16, line: 2.4)
                    .foregroundStyle(FAMColor.textFaint)
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 10)
            .frame(maxWidth: .infinity, minHeight: 56, alignment: .leading)
            .background(FAMColor.surface, in: shape)
            .overlay(shape.stroke(FAMColor.border))
            .contentShape(shape)
        }
        .buttonStyle(.press)
        .padding(.top, 18)
    }

    // MARK: - Your story

    private var seen: [String: Double] {
        (try? JSONDecoder().decode([String: Double].self, from: Data(seenJSON.utf8))) ?? [:]
    }

    private func markSeen(_ id: String, _ at: Double) {
        var map = seen
        map[id] = max(map[id] ?? 0, at)
        if let data = try? JSONEncoder().encode(map) { seenJSON = String(decoding: data, as: UTF8.self) }
    }

    private func openMyStory(_ p: MyProfile, grows: Bool = true) {
        let mine = p.stories ?? []
        guard !mine.isEmpty else { return }
        var reel = StoryReel(people: [StoryPerson(id: "me", name: "Your story", handle: p.handle ?? "",
                                                  avatar: p.avatar ?? "", stories: mine, mine: true)],
                             start: 0)
        if grows {
            presentGrowing(reel: &reel) { story = $0 }
        } else {
            story = reel
        }
    }
}

/// A screen on the YourFAM stack.
struct YouScreen: View {
    let route: YouRoute

    var body: some View {
        switch route {
        case .settings: SettingsView()
        case .saved: SavedView()
        case .history: HistoryView()
        case .myVibe: MyVibeView()
        case .signInMethods: SignInMethodsView()
        case .topic(let open): TopicView(open: open)
        case .vibePosts(let open): VibePostsView(open: open)
        }
    }
}
