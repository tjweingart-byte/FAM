import BackgroundTasks
import FAMSafety
import GoogleSignIn
import SwiftUI

@main
struct FAMApp: App {
    @StateObject private var model = AppModel()
    /// Settings' "Dark mode", on this device only (the web's `fam.theme`):
    /// dark unless it says light (§546).
    @AppStorage(FAMTheme.key) private var theme = FAMTheme.standard

    /// The window's scheme is dark: the theme, or the shared screen.
    private var chromeDark: Bool {
        model.sharedListenShown || FAMTheme.isDark(theme)
    }

    init() {
        // A proper picture cache (a faster start): the cards' pictures
        // (`/api/thumb/…`, `immutable` for a year) come off the disk on
        // the next launch instead of the network. Set before any request,
        // so `URLSession.shared` - AsyncImage's - uses it.
        URLCache.shared = URLCache(memoryCapacity: 50 * 1024 * 1024,
                                   diskCapacity: 300 * 1024 * 1024,
                                   directory: nil)
        // The Keychain's bearer token is the only identity (`listener-header`):
        // no session cookie is ever stored, by any session - the API's, the
        // player's, AsyncImage's - and any an older build kept is dropped.
        FAMAPI.forgetCookies()
    }

    var body: some Scene {
        WindowGroup {
            RootView()
                .environmentObject(model)
                .environmentObject(model.player)
                .environmentObject(model.nowPlaying)
                .environmentObject(model.mixes)
                .environmentObject(model.social)
                .environmentObject(model.you)
                .tint(FAMColor.copper)
                // Every colour resolves in the theme this device chose,
                // whatever the window's scheme is...
                .famThemed()
                // ...and the window's - the status bar, the keyboard, the
                // system's sheets - is that theme, or dark over the shared
                // screen's own dark page (listen.html).
                .preferredColorScheme(chromeDark ? .dark : FAMTheme.scheme(theme))
                // The staging ribbon's window follows it, so it never holds
                // the status bar to the theme it was drawn in.
                .onChange(of: chromeDark) { _, dark in EnvRibbonWindow.restyle(dark: dark) }
                .task { await model.launch() }
                // A tap off a field puts the keyboard away (§648), on every
                // window the app has.
                .onAppear { KeyboardDismisser.shared.install() }
                .onReceive(NotificationCenter.default.publisher(for: UIWindow.didBecomeKeyNotification)) { _ in
                    KeyboardDismisser.shared.install()
                }
                // Google's sign-in comes back to the app through its URL scheme;
                // any other link may carry a waitlist invite code.
                .onOpenURL { url in
                    // The demo page's link (`fam://demo?code=`, §847) is
                    // nobody's sign-in and no shared link.
                    if model.openDemoLink(url) { return }
                    if !GIDSignIn.sharedInstance.handle(url) {
                        model.noteReferral(url)
                        // A shared /s/, /m/ or /j/ link (decision 5).
                        model.openLink(url)
                    }
                }
                // A universal link (`applinks:familiarize.net`) may come as
                // a web activity rather than a URL.
                .onContinueUserActivity(NSUserActivityTypeBrowsingWeb) { activity in
                    guard let url = activity.webpageURL else { return }
                    model.noteReferral(url)
                    model.openLink(url)
                }
        }
        // The remembered DailyFAM page, refreshed while the app is closed
        // (`FeedRefresh`, iOS only): registered here, before launch ends,
        // and asked for each time the app goes to the background.
        .backgroundTask(.appRefresh(FeedRefresh.identifier)) {
            await FeedRefresh.run()
        }
    }
}

/// Which screen the app is on is the server's answer to "who is this":
/// signed out, waiting for a place, or in.
struct RootView: View {
    @EnvironmentObject private var model: AppModel
    @Environment(\.scenePhase) private var scenePhase
    /// The app went to the background since it was last active: a return
    /// passes through `.inactive`, so `old == .background` is never seen.
    @State private var wentAway = false
    @AppStorage(FAMTheme.key) private var theme = FAMTheme.standard

    /// The front door's own toasts (the tabs and the first run draw theirs).
    private var rootToasts: Bool {
        switch model.stage {
        case .opening, .signedOut: return true
        case .waiting: return true
        case .ready: return model.entry == .checking
        }
    }

    var body: some View {
        stages
            // A shared episode for somebody not let in yet (§584): the
            // listen page over the front door or the status page.
            .overlay { SharedListenLayer() }
            .overlay(alignment: .bottom) {
                if rootToasts { ToastView().padding(.bottom, 40) }
            }
            // The Terms (§228) and the update screen (§208) over everything,
            // then the FAM intro and the log-out splash, which take no touches.
            .overlay { TermsLayer() }
            .overlay { IntroLayer(run: model.introRun) }
            .overlay { SplashLayer(shown: model.splash) }
            .overlay {
                if let notice = model.updateRequired {
                    UpdateRequiredView(notice: notice)
                }
            }
            // Back in the foreground (§329): the voice is asked for now.
            .onChange(of: scenePhase) { _, new in
                if new == .background {
                    wentAway = true
                    model.wentToBack()
                    // An Undo line's held request goes as the app leaves
                    // the screen (`flushSnackCommit` on `pagehide`).
                    model.nowPlaying.flushCommit()
                    // The next background refresh of the DailyFAM page
                    // (`FeedRefresh`): only for an account let in, never a
                    // table demo's (§847).
                    if !model.isDemo { FeedRefresh.schedule() }
                } else if new == .active && wentAway {
                    wentAway = false
                    model.cameToFront()
                }
                // A scene disconnected and connected again takes the
                // ribbon's window with it: put it back on the live one.
                if new == .active { EnvRibbonWindow.reattach() }
            }
            // A link held since a cold start, once the server has said who
            // this is; let in, the shared screen gives way to the app.
            .onChange(of: model.stage) { _, _ in model.stageSettled() }
            // A staging server's ribbon over every screen (`.env-ribbon`).
            .onChange(of: model.envRibbon) { _, words in
                EnvRibbonWindow.show(words, dark: model.sharedListenShown || FAMTheme.isDark(theme))
            }
            .onChange(of: model.entry) { _, step in
                if model.stage == .waiting && step == .interests { model.entry = nil }
            }
    }

    private var stages: some View {
        Group {
            switch model.stage {
            case .opening:
                Wordmark(size: 30)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            case .signedOut:
                FrontDoorView()
            case .waiting:
                // No profile while waiting (§749): the status page alone;
                // who you are comes in the first run once let in.
                WaitingView()
            case .ready:
                // The first run's steps after an account (`afterAccount`):
                // who you are, then your interests - then the app.
                switch model.entry {
                case .checking:
                    Wordmark(size: 30)
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                case .identity:
                    IdentityView(mode: .firstRun)
                case .interests:
                    // The door's own steps after Who are you? (§735): an
                    // invite's or a member's topics and free ears, then in.
                    DoorSignedIn(door: model.door)
                case .password:
                    PasswordFirstView()
                case .welcome:
                    // The inviter and the first brief, one tap away (phase 2).
                    FirstBriefView()
                case nil:
                    // Drawn afresh for another account (`accountEpoch`).
                    MainTabs()
                        .id(model.accountEpoch)
                }
            }
        }
        .background(FAMColor.background.ignoresSafeArea())
        // The activation step the first time it is owed (§411, §414): the
        // web's card over the app, with no X - the date is required.
        .famSheet(item: $model.owedActivation) { owed in
            ActivationCard(activation: owed, owed: true)
                .famObjects(model)
                .interactiveDismissDisabled(true)
                .famThemed()
        }
        // "When do you have a free ear?" after the first listen (phase 2),
        // once the player is closed.
        .fullScreenCover(isPresented: $model.askFreeEars) {
            FreeEarsSheet()
                .famObjects(model)
                // The tour waits behind it (§594).
                .tourCover()
        }
        .onChange(of: model.showPlayer) { _, _ in model.offerFreeEars() }
        .onChange(of: model.entry) { _, _ in model.offerFreeEars() }
        .onChange(of: model.stage) { _, _ in model.offerFreeEars() }
        .overlay { LoadingLayer(loading: model.loading) }
        // "Which one do you mean?" and the limit screen (`onGenerationFailed`).
        .overlay { RefusalLayer() }
        // The AI question as the web's centred card (`aiConsentOverlay`),
        // over everything here; the player and the social covers draw it too.
        .overlay { ConsentLayer(consent: model.consent, say: { model.nowPlaying.say($0) }) }
    }
}

/// Voice search's screen while it is open.
/// It opens as a circle out of the mic just pressed and closes back into
/// it (round three, §643 `voice-sheet` B); opened by the wake word, out of
/// the middle of the screen, where the orb is. Reduce Motion: at once.
struct VoiceSearchLayer: View {
    @ObservedObject var voice: VoiceSearchModel
    /// Where this opening grew from, for the close.
    @State private var origin: CGPoint?

    var body: some View {
        ZStack {
            if voice.isOpen {
                VoiceSearchView(voice: voice)
                    .transition(.circleOut(from: centre))
            }
        }
        .onChange(of: voice.isOpen) { _, open in
            if open { origin = Self.pressed() }
        }
    }

    private var centre: CGPoint {
        let screen = UIScreen.main.bounds
        let middle = CGPoint(x: screen.midX, y: screen.midY)
        return (voice.isOpen ? Self.pressed() : origin) ?? middle
    }

    /// The button pressed a moment ago (the mic), as its middle.
    private static func pressed() -> CGPoint? {
        guard let face = PlayerMotion.shared.pressedCircle() else { return nil }
        return CGPoint(x: face.midX, y: face.midY)
    }
}

/// The loading screen over everything while an episode is being made.
struct LoadingLayer: View {
    @EnvironmentObject private var model: AppModel
    @ObservedObject var loading: LoadingModel
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private var leaving: AnyTransition {
        if loading.handedOff && model.showPlayer {
            return AnyTransition.opacity.animation(.linear(duration: 0.02).delay(0.34))
        }
        if loading.dialHandedOff && model.showPlayer {
            // Its picture is already flying on in the player: the rest
            // goes quickly (150 ms).
            return AnyTransition.opacity.animation(Motion.easeIn(0.15))
        }
        if loading.glide != nil || loading.dial != nil {
            return AnyTransition.opacity.animation(Motion.easeIn(0.15))
        }
        return AnyTransition.opacity.animation(Motion.easeIn(0.16))
    }

    var body: some View {
        if loading.visible {
            // Round three (§643 `loader-arrives` B): in over 200 ms on
            // `--ease-out`, out over 160 ms on `--ease-in` (the glide and
            // the dial go in 150 ms). Handing over to the player, it stays
            // while the player opens through it by the iris (340 ms), then
            // goes. Reduce Motion: at once.
            LoadingView(loading: loading) { model.cancelLoading() }
                .transition(reduceMotion ? .identity : .asymmetric(
                    insertion: AnyTransition.opacity.animation(Motion.easeOut(0.2)),
                    removal: leaving))
        }
    }
}

enum Tab: Hashable {
    case daily, myfam, search, messages, you
}

/// The web's bottom bar (`.tabbar`): dailyFAM, myFAM, the round search
/// button in the middle, Messages (with its unread badge) and yourFAM. The
/// mini player sits just above it, and leaving the player never stops it
/// (`transport`). The notifications poll runs here, every 3 s while the
/// app is in front (`op-social-live`), with its banners and the follower
/// popup over every tab.
struct MainTabs: View {
    @EnvironmentObject private var model: AppModel
    @EnvironmentObject private var player: StreamPlayer
    @EnvironmentObject private var social: SocialModel
    /// Observed for the myFAM tab's morning dot (§550).
    @EnvironmentObject private var mixes: MixesModel
    @EnvironmentObject private var now: NowPlayingModel
    @Environment(\.scenePhase) private var scenePhase
    @State private var tab: Tab = .daily
    @State private var scrollToTop = 0
    /// Where the tab's own page ends on screen: the top of the mini player,
    /// else of the tabs (the toast's floor, `placeAboveBars`).
    @State private var pageBottom: CGFloat = 0
    /// The tabs drawn so far (a faster start): at launch only DailyFAM is
    /// built, so only its data is asked for; every other tab is built - and
    /// asks for its own - the first time it is shown, and stays alive after.
    @State private var built: Set<Tab> = [.daily]
    /// YourFAM has been shown once: its own first look reads the graph.
    @State private var youShown = false
    /// The player's cover, shown and hidden without iOS's slide: the player
    /// grows out of the tapped picture and shrinks into the mini player's
    /// (`PlayerEntrance`). Follows `model.showPlayer`, the close a beat
    /// later so the shrink is seen.
    @State private var playerCover = false
    @StateObject private var playerStage = PlayerStage()
    /// Each open or close of the player, so a close's timer that a reopen
    /// overtook does nothing.
    @State private var playerRun = 0
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    /// The tab bar's binding: a tab never shown before is built first and
    /// shown on the next frame, so it still nudges in from its side.
    private var tabSelection: Binding<Tab> {
        Binding(get: { tab }, set: { show($0) })
    }

    private func show(_ wanted: Tab) {
        if built.contains(wanted) {
            tab = wanted
            return
        }
        built.insert(wanted)
        Task { @MainActor in
            await Task.yield()
            tab = wanted
        }
    }

    /// A rail's View more, and every screen pushed from Messages (a
    /// conversation, a profile, Friends), have no tab bar or mini player.
    private var sectionOpen: Bool {
        (tab == .daily && !model.dailyPath.isEmpty) || (tab == .messages && !social.messagesPath.isEmpty)
            // Your vibes as posts (§547): a screen with no tab bar on the web.
            || (tab == .you && (model.youPath.last?.isVibePosts ?? false))
    }

    /// The mini bar is there from the first word until the episode ends or
    /// its X is pressed (`showNowBar`, `hideNowBar`): not while it is being
    /// made, not once it has finished or failed.
    private var miniShown: Bool {
        player.phase == .playing || player.phase == .buffering || player.phase == .paused
    }

    /// The toast's distance from the bottom: 2 pt above the page's end
    /// (the mini player's top, else the tabs'), never under 16.
    private func toastLift(_ bottom: CGFloat) -> CGFloat {
        guard pageBottom > 0 else { return 96 }
        return max(16, bottom - pageBottom + 2)
    }

    /// The screens a survey may be offered on (`SURVEY_OPEN_SCREENS`):
    /// searchFAM, DailyFAM, myFAM, YourFAM, Friends, Messages, Saved for
    /// Later, Listening history and a mix's page - never Settings, View
    /// more, a topic, a profile, a conversation or anything else pushed.
    private var surveyScreen: Bool {
        switch tab {
        case .search:
            return true
        case .daily:
            return model.dailyPath.isEmpty
        case .myfam:
            guard let last = model.mixPath.last else { return true }
            if case .mix = last { return true }
            return false
        case .messages:
            guard let last = social.messagesPath.last else { return true }
            if case .friends = last { return true }
            return false
        case .you:
            guard let last = model.youPath.last else { return true }
            switch last {
            case .saved, .history: return true
            default: return false
            }
        }
    }

    /// Nothing playing, nothing open, a signed-in listener on one of the
    /// tabs (`surveyMomentFree`): the only time an app survey is asked for.
    /// One question a line: a single twelve-term expression of optionals
    /// and `==` is the kind Swift's type checker can give up on.
    private var surveyMomentFree: Bool {
        guard model.listener?.authenticated == true else { return false }
        // A table demo's visitor is asked nothing (§847).
        if model.isDemo { return false }
        guard scenePhase == .active else { return false }
        if model.showPlayer || !surveyScreen { return false }
        switch player.phase {
        case .playing, .buffering, .connecting: return false
        default: break
        }
        if social.follower != nil || social.cover != nil { return false }
        if now.showQueue { return false }
        if model.mixDone != nil { return false }
        // Never over the tour (`if(Tour.on()) return false;`).
        if model.tour.running { return false }
        return true
    }

    /// What arriving on a tab from another one does, from the bar or from
    /// the tour (`openMyFamTab`, `openPlayFAM`, `openMessages`,
    /// `openProfile`); the tab itself is shown by the caller.
    private func arriveOnTab(_ wanted: Tab) {
        switch wanted {
        case .daily:
            model.dailyPath = []
            Task { await model.loadRails() }
        case .myfam:
            // Every arrival opens on Playlists (§1000) and asks for the
            // list afresh; looking at the tab clears its dot
            // (`openPlayFAM`).
            model.mixFromDaily = false
            model.exploreFromDaily = false
            model.mixPath = []
            model.mixes.arrived()
            Task { await model.mixes.load() }
        case .messages:
            // Every arrival opens on the list, read afresh (`openMessages`);
            // the first arrival's read is the list's own, as it is built.
            social.messagesPath = []
            if built.contains(.messages) { Task { await social.loadInbox() } }
        case .you:
            // `openProfile`: the stack reset to the hub, read afresh;
            // the first arrival's read is the page's own, as it is built.
            model.youPath = []
            if built.contains(.you) { Task { await model.you.loadProfile() } }
        case .search:
            break
        }
    }

    /// The tour's `openScreen`: nothing if that tab's root is already
    /// showing, else the tab opened as its own button opens it. It moves
    /// between tab roots only, so nothing playing stops.
    private func tourOpen(_ wanted: Tab) {
        if wanted == tab && tabAtRoot(wanted) { return }
        arriveOnTab(wanted)
        show(wanted)
    }

    private func tabAtRoot(_ which: Tab) -> Bool {
        switch which {
        case .daily: return model.dailyPath.isEmpty
        case .myfam: return model.mixPath.isEmpty
        case .messages: return social.messagesPath.isEmpty
        case .you: return model.youPath.isEmpty
        case .search: return true
        }
    }

    /// "Added to Queue · Open" with the player down.
    private var queueOpen: Binding<Bool> {
        Binding(get: { now.showQueue && !model.showPlayer },
                set: { if !$0 { now.showQueue = false } })
    }

    var body: some View {
        VStack(spacing: 0) {
            ZStack {
                DailyView(scrollToTop: $scrollToTop).tabPage(.daily, current: tab)
                if built.contains(.myfam) {
                    MyFAMView(path: $model.mixPath).tabPage(.myfam, current: tab)
                }
                if built.contains(.search) {
                    SearchView(tab: tabSelection, attach: model.attachments, voice: model.voiceSearch,
                               loading: model.loading).tabPage(.search, current: tab)
                }
                if built.contains(.messages) {
                    MessagesView().tabPage(.messages, current: tab)
                }
                if built.contains(.you) {
                    YouView().tabPage(.you, current: tab)
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            // A table demo's way out (§847): a small pill on each tab's own
            // page, never over a screen pushed on one. Bottom right since
            // §852 - the demo is the whole app, and every page's header
            // has its own buttons top right.
            .overlay(alignment: .bottomTrailing) {
                if model.isDemo && tabAtRoot(tab) {
                    DemoPill { model.demoExitOpen = true }
                        .padding(.trailing, 10)
                }
            }
            .background(GeometryReader { geo in
                Color.clear
                    .onAppear { pageBottom = geo.frame(in: .global).maxY }
                    .onChange(of: geo.frame(in: .global).maxY) { _, bottom in pageBottom = bottom }
            })
            // A social screen opened from another tab: over it, with a
            // stack of its own (a face, a story's header, Search friends).
            // Pushed aside under a player pushed in from the right.
            .modifier(UnderPlayer(stage: playerStage))
            .screenCover(item: $social.cover) { cover in
                SocialCoverView(cover: cover)
                    .environmentObject(model)
                    .environmentObject(player)
                    .environmentObject(model.nowPlaying)
                    .environmentObject(model.mixes)
                    .environmentObject(social)
                    .environmentObject(model.you)
                    .overlay { ConsentLayer(consent: model.consent, say: { model.nowPlaying.say($0) }) }
                    .famThemed()
            }
            // A rail's View more is a screen of its own on the web, with
            // neither the tab bar nor the mini player.
            if !sectionOpen {
                if miniShown {
                    MiniPlayer()
                        .padding(.horizontal, 12)
                        .padding(.bottom, 8)
                        // Round three (§640, `mini-player` B): rises 260 ms on
                        // `--ease-out`, drops 190 ms on `--ease-in`; at once
                        // with Reduce Motion.
                        .transition(reduceMotion ? .identity : .asymmetric(
                            insertion: AnyTransition.move(edge: .bottom).combined(with: .opacity)
                                .animation(Motion.easeOut(Motion.Dur.barIn)),
                            removal: AnyTransition.move(edge: .bottom).combined(with: .opacity)
                                .animation(Motion.easeIn(Motion.Dur.barOut))))
                }
                TabBar(tab: tabSelection, unread: social.unread,
                       mixDot: mixes.showsMixDot(signedIn: model.listener?.authenticated == true),
                       onDaily: {
                    // DailyFAM again while on it: back to the rails from View
                    // more, to the top when scrolled, else the page afresh;
                    // arriving from another tab fetches it too (`openMyFamTab`).
                    if tab == .daily {
                        scrollToTop += 1
                    } else {
                        arriveOnTab(.daily)
                    }
                }, onMyFAM: {
                    arriveOnTab(.myfam)
                }, onMessages: {
                    arriveOnTab(.messages)
                }, onYou: {
                    arriveOnTab(.you)
                })
            }
        }
        // The bar rises from behind the tabs (260 ms) and drops (190 ms).
        .animation(reduceMotion ? nil : Motion.easeOut(Motion.Dur.barIn), value: miniShown)
        .famSheet(isPresented: queueOpen) {
            QueueSheet()
                .environmentObject(model)
                .environmentObject(now)
                .famThemed()
        }
        // "End this demo?" (§847), from the Demo pill.
        .famSheet(isPresented: $model.demoExitOpen) {
            DemoExitCard()
                .environmentObject(model)
                .famThemed()
        }
        .overlay(alignment: .top) { SocialBannerLayer() }
        .overlay {
            if let person = social.follower {
                FollowerPopup(person: person)
            }
        }
        .animation(.easeOut(duration: 0.2), value: social.follower)
        .onChange(of: tab) { _, now in
            built.insert(now)
            // The tab under the player (`stack[0]`): a Go Deeper's surface.
            model.shownTab = now
            if now != .myfam && model.exploreFromDaily { model.exploreFromDaily = false }
            social.onMessagesTab = now == .messages
            // YourFAM showing is one of the web's two moments to raise a
            // new follower (`checkNewFollowers`); its first showing does it
            // in the page's own first look.
            if now == .you {
                if youShown {
                    // `loadProfile` on every arrival: new followers, the
                    // unread count (`loadHubMessages`) and the invite link.
                    Task {
                        await social.loadGraph()
                        social.checkNewFollowers()
                        await social.loadInbox()
                        await model.loadInviteLink()
                    }
                }
                youShown = true
            }
        }
        // A shared link that waited for the tabs (decision 5).
        .onAppear {
            model.shownTab = tab
            model.openPendingLink()
        }
        // Search DailyFAM's "Search FAM for it" before searchFAM was ever
        // shown: built now, and it takes the words as it starts.
        .onChange(of: model.searchPrefill) { _, prefill in
            if prefill != nil && !built.contains(.search) { show(.search) }
        }
        // The poll: while the app is in front only; back in front, at once -
        // and only once DailyFAM's feed is on screen (a faster start).
        .task(id: scenePhase == .active && model.feedDrawn) {
            guard scenePhase == .active, model.feedDrawn else { return }
            await social.runNotifications()
        }
        // Scores and prices keep themselves current (§747): every minute
        // while DailyFAM is the tab in front.
        .task(id: scenePhase == .active && model.feedDrawn && tab == .daily) {
            guard scenePhase == .active, model.feedDrawn, tab == .daily else { return }
            while !Task.isCancelled {
                try? await Task.sleep(nanoseconds: AppModel.livePollSeconds * 1_000_000_000)
                if Task.isCancelled { return }
                await model.refreshLiveNow()
            }
        }
        // The morning's new mix (§550): asked with the notifications - so
        // again on every return to the app - and every quarter hour.
        .task(id: scenePhase == .active && model.feedDrawn) {
            guard scenePhase == .active, model.feedDrawn else { return }
            let app: AppModel = model
            await mixes.runFreshMixChecks(signedIn: { app.listener?.authenticated == true })
        }
        // New message: the web's centred card over every tab and the bar.
        .overlay { NewMessageLayer() }
        // A played tile's picture on its way to the yourFAM tab (§835).
        .overlay { HeardFlightLayer() }
        .overlay(alignment: .bottom) {
            // Just above whatever is lowest that it must not cover: the mini
            // player when it is up, else the tabs; 16 with neither
            // (`placeAboveBars`).
            GeometryReader { geo in
                ToastView()
                    .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .bottom)
                    .padding(.bottom, toastLift(geo.frame(in: .global).maxY))
            }
            // Only an action takes a tap; the line leaves the page under it
            // pressable (`.snack.show .snack-act{ pointer-events:auto }`).
            .allowsHitTesting(now.toast?.action != nil)
        }
        // A survey is due (`#surveyInvite`, §560): asked, never opened on
        // its own; just above the bars, where the toast sits.
        .overlay(alignment: .bottom) {
            // Waits off every screen not in `SURVEY_OPEN_SCREENS`, and
            // comes back with them.
            if surveyScreen {
                GeometryReader { geo in
                    SurveyInvite(surveys: model.surveys)
                        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .bottom)
                        .padding(.bottom, toastLift(geo.frame(in: .global).maxY))
                }
            }
        }
        .background(SurveySheetHost(surveys: model.surveys))
        // The day-3 check-in and the two-week wrap-up: a few seconds after
        // the app settles in front, then every minute for a while if the
        // moment is not free, and again on every return (`startSurveyChecks`).
        .task(id: scenePhase == .active && model.feedDrawn) {
            guard scenePhase == .active, model.feedDrawn else { return }
            try? await Task.sleep(nanoseconds: 6_000_000_000)
            for _ in 0..<15 {
                if Task.isCancelled { return }
                if surveyMomentFree {
                    await model.surveys.offerOnOpen(free: true)
                    return
                }
                try? await Task.sleep(nanoseconds: 60_000_000_000)
            }
        }
        // Voice search (§151): full screen over the tabs and the mini player.
        .overlay { VoiceSearchLayer(voice: model.voiceSearch) }
        .overlay {
            ZStack {
                if let name = model.mixDone {
                    MixDoneOverlay(name: name, pictures: model.mixDonePictures) {
                        model.mixDone = nil
                        show(.myfam)
                        model.mixFromDaily = false
                        model.exploreFromDaily = false
                        model.mixPath = []
                        // `closeMixDone(true)` → `openPlayFAM()` (§691).
                        model.mixes.arrived()
                        Task { await model.mixes.load() }
                    }
                    // `#mixDoneOverlay` is a `.modal-overlay`: in over 200 ms,
                    // the card lifting 14 pt; out over 150, dropping 8.
                    .transition(.famOverlay(reduceMotion: reduceMotion))
                }
            }
            .animation(.easeOut(duration: 0.2), value: model.mixDone)
        }
        // The tour (§594) over the tabs and the bar, above every overlay
        // drawn in place; sheets and covers come over it, and it pauses.
        .overlay { TourOverlay(tour: model.tour) }
        .onReceive(model.tour.opens) { wanted in tourOpen(wanted) }
        .onAppear { model.tour.hosts += 1 }
        .onDisappear { model.tour.hosts -= 1 }
        .onChange(of: model.tabRequest) { _, wanted in
            guard let wanted else { return }
            show(wanted)
            model.tabRequest = nil
            if wanted == .myfam { Task { await model.mixes.load() } }
        }
        // myFAM's mixes are asked at launch beside the feed (§782,
        // `AppModel.warmBehindFeed`), and the tab asks again on arrival.
        .background(FAMColor.background.ignoresSafeArea())
        // Full screen, as the web's player is a screen of its own; the Home
        // mark minimises it and the episode carries on in the mini player.
        .onChange(of: model.showPlayer) { _, shown in movePlayer(shown) }
        // Rebuilt (a new account) with the player already wanted.
        .onAppear { if model.showPlayer && !playerCover { movePlayer(true) } }
        .fullScreenCover(isPresented: Binding(get: { playerCover }, set: { up in
            // A `dismiss()` from inside the player lands here: it goes the
            // way every close does, shrinking first (`movePlayer`).
            if !up && model.showPlayer { model.showPlayer = false }
        })) {
            PlayerEntrance(stage: playerStage) {
                playerScreen
            }
            .presentationBackground(.clear)
        }
    }

    /// `Motion.screen(…, "player-open" / "player-close")`: the cover comes
    /// and goes at once; what is seen moving is drawn inside it. The player
    /// is up - live, playing - from the first frame either way.
    private func movePlayer(_ shown: Bool) {
        var still = Transaction()
        still.disablesAnimations = true
        playerRun += 1
        let mine = playerRun
        if shown {
            if playerCover {
                // Opened again while it was closing: it stays.
                playerStage.phase = .shown
                return
            }
            // The search loader handing over opens the player by its iris
            // (§643 `loader-to-player` C); anything else grows from the
            // picture pressed, or is pushed in.
            let chevrons = PlayerMotion.shared.chevrons
            if model.loading.handedOff && !reduceMotion && chevrons != .zero {
                playerStage.iris = CGPoint(x: chevrons.midX, y: chevrons.midY)
                playerStage.from = nil
            } else if model.loading.dialHandedOff && !reduceMotion,
                      let dial = PlayerMotion.shared.dial, dial.frame != .zero {
                // One picture: the dial's own flies on into the player.
                playerStage.iris = nil
                playerStage.from = dial
            } else {
                playerStage.iris = nil
                playerStage.from = PlayerMotion.shared.growFrom()
            }
            playerStage.into = nil
            playerStage.phase = .opening
            withTransaction(still) { playerCover = true }
        } else {
            guard playerCover else { return }
            playerStage.into = sectionOpen ? nil : PlayerMotion.shared.mini
            playerStage.phase = .closing
            let wait = playerStage.closeDuration(reduceMotion: reduceMotion)
            DispatchQueue.main.asyncAfter(deadline: .now() + wait) {
                guard !model.showPlayer, mine == playerRun else { return }
                withTransaction(still) { playerCover = false }
                // Back on DailyFAM: a tile played from it files itself to
                // yourFAM (§835, `leaveHeardTiles`).
                if tab == .daily && !sectionOpen { model.leaveHeardTiles() }
            }
        }
    }

    private var playerScreen: some View {
            PlayerView()
                .environmentObject(model)
                .environmentObject(player)
                .environmentObject(model.nowPlaying)
                .environmentObject(model.mixes)
                .environmentObject(social)
                .environmentObject(model.you)
                // A message that lands while the player is up still drops
                // down over it (the web's banner sits over every screen);
                // its tap takes the player down first (`leavePlayer`).
                .overlay(alignment: .top) { SocialBannerLayer().environmentObject(social) }
                // A typed Go Deeper asks the AI question over the player.
                .overlay { ConsentLayer(consent: model.consent, say: { model.nowPlaying.say($0) }) }
                .environmentObject(playerStage)
                .famThemed()
    }
}

struct TabBar: View {
    @Binding var tab: Tab
    /// The Messages badge (`[data-msg-badge]`): unread messages.
    var unread: Int = 0
    /// The morning's new mix (§550, `[data-mix-dot]`): a copper dot on myFAM.
    var mixDot: Bool = false
    var onDaily: () -> Void = {}
    var onMyFAM: () -> Void = {}
    var onMessages: () -> Void = {}
    var onYou: () -> Void = {}
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        // Five equal slots with the search in the middle, as the web's five
        // tabs sit.
        HStack(alignment: .bottom, spacing: 0) {
            // The 11.9 packet's labels (§519); the screens' meanings stay
            // swapped (§185).
            item(.daily, "dailyFAM", Icons.daily, tone: Icons.dailyTone)
            item(.myfam, "myFAM", Icons.myfam, tone: Icons.myfamTone, dot: mixDot)
            centre
            item(.messages, "Messages", Icons.messages, tone: Icons.messages, badge: unread)
            item(.you, "yourFAM", Icons.you, tone: Icons.youTone)
        }
        .padding(.horizontal, 8)
        .padding(.top, 10)
        .padding(.bottom, 4)
        .background(FAMColor.background.ignoresSafeArea(edges: .bottom))
        .overlay(alignment: .top) { Rectangle().fill(FAMColor.border).frame(height: 1) }
    }

    private func item(_ which: Tab, _ label: String, _ icon: Path, tone: Path? = nil,
                      badge: Int = 0, dot: Bool = false) -> some View {
        let on = tab == which
        let color = on ? FAMColor.copper : FAMColor.textMuted
        return Button {
            if which == .daily { onDaily() }
            if which == .myfam { onMyFAM() }
            if which == .messages { onMessages() }
            if which == .you { onYou() }
            tab = which
        } label: {
            VStack(spacing: 3) {
                ZStack {
                    // The web's `.tone`: a filled shape under the strokes,
                    // faint until the tab is on.
                    if let tone {
                        Glyph(path: tone, box: CGRect(x: 0, y: 0, width: 24, height: 24))
                            .fill(color.opacity(on ? 0.45 : 0.16))
                            .frame(width: 20, height: 20)
                    }
                    WebIcon(path: icon, size: 20)
                        .foregroundStyle(color)
                }
                .tabIconPop(on)
                .frame(width: 44, height: 28)
                .background(on ? FAMColor.copper.opacity(0.18) : Color.clear, in: Capsule())
                // The dot's wash and colour change over 200 ms
                // (`.tabbar .tab .dot`, `.tone`).
                .animation(.easeInOut(duration: 0.2), value: on)
                .overlay(alignment: .topTrailing) {
                    // The unread count pops in and shrinks away
                    // (`Motion.badge`).
                    ZStack {
                        if badge > 0 {
                            // Round three (§643 `unread-badge` A): in from .7
                            // as it fades (220 ms on `--ease-out`), out to .7
                            // (160 ms on `--ease-in`); the number rolls.
                            TabBadge(count: badge, bumps: !reduceMotion)
                                .transition(reduceMotion ? .identity : .asymmetric(
                                    insertion: AnyTransition.scale(scale: 0.7).combined(with: .opacity)
                                        .animation(Motion.easeOut(0.22)),
                                    removal: AnyTransition.scale(scale: 0.7).combined(with: .opacity)
                                        .animation(Motion.easeIn(0.16))))
                        }
                    }
                    .offset(x: 7, y: -4)
                    .animation(reduceMotion ? nil : Motion.easeOut(0.22), value: badge > 0)
                }
                .overlay(alignment: .topTrailing) {
                    // `.tab-badge.tab-new`: a plain 9 pt copper dot, no
                    // number, ringed 2 pt in the bar's colour, top -2 right -4.
                    // Round three (§642 `morning-dot` A): it pops on as a
                    // count does and shrinks away when myFAM is opened.
                    ZStack {
                        if dot {
                            Circle()
                                .fill(FAMColor.copper)
                                .frame(width: 9, height: 9)
                                .padding(2)
                                .background(FAMColor.background, in: Circle())
                                .transition(.dotPop)
                                .accessibilityHidden(true)
                        }
                    }
                    .offset(x: 4 + 2, y: -2 - 2)
                    .animation(reduceMotion ? nil : Motion.easeOut(0.24), value: dot)
                }
                // The labels stop growing at the largest standard size, as
                // Apple's own tab bar does - five slots cannot hold
                // "Messages" at the accessibility sizes - and a long press
                // shows the tab large instead (the Large Content Viewer).
                Text(label)
                    .font(FAMFont.mono(8.5, bold: on))
                    .foregroundStyle(on ? FAMColor.copper : FAMColor.textMuted)
                    .animation(.easeInOut(duration: 0.16), value: on)
                    .lineLimit(1)
                    .dynamicTypeSize(...DynamicTypeSize.xxxLarge)
            }
            .frame(maxWidth: .infinity)
        }
        .buttonStyle(.press)
        // The tour's hole round the yourFAM tab
        // (`.tabbar .tab[data-tab=profile]`).
        .tourTarget(which == .you ? .youTab : nil)
        .accessibilityShowsLargeContentViewer {
            WebIcon(path: icon, size: 20)
            Text(label)
        }
        .accessibilityLabel(badge > 0 ? "\(label), \(badge) unread"
                            : (dot ? "\(label), A new playlist is ready" : label))
        .accessibilityAddTraits(on ? .isSelected : [])
    }

    /// The round search button, raised out of the bar; copper when it is on.
    private var centre: some View {
        let on = tab == .search
        let color = on ? FAMColor.ink : FAMColor.text
        return Button { tab = .search } label: {
            ZStack {
                Glyph(path: Icons.searchTone, box: CGRect(x: 0, y: 0, width: 24, height: 24))
                    .fill(color.opacity(on ? 0.45 : 0.16))
                    .frame(width: 22, height: 22)
                WebIcon(path: Icons.search, size: 22, line: 2.2)
                    .foregroundStyle(color)
            }
                .frame(width: 50, height: 50)
                .background(on ? FAMColor.copper : FAMColor.surface, in: Circle())
                .overlay(Circle().stroke(on ? FAMColor.copper : FAMColor.borderStrong))
                // `.tabbar .tab.centre .dot`: 140 ms; none with Reduce Motion.
                .animation(reduceMotion ? nil : .easeInOut(duration: 0.14), value: on)
                .shadow(color: .black.opacity(0.18), radius: 9, y: 6)
                .offset(y: -14)
                .padding(.bottom, -14)
        }
        .buttonStyle(.press)
        .frame(maxWidth: .infinity)
        .accessibilityLabel("Search")
        .accessibilityAddTraits(on ? .isSelected : [])
    }
}

/// `.tab-badge`: coral, at least 14 x 14, radius 7, white Geist Mono 8
/// bold; "9+" above nine; drawn on the icon's top right. Round three
/// (§643 `unread-badge` A): the number rolls up when it grows and down
/// when it falls (300 ms on `--ease-in-out`); no pop, no bump.
struct TabBadge: View {
    let count: Int
    /// Whether the number rolls (off with Reduce Motion).
    var bumps = false

    var body: some View {
        label
            .contentTransition(bumps ? .numericText(value: Double(count)) : .identity)
            .animation(bumps ? Motion.easeInOut(Motion.Dur.roll) : nil, value: count)
    }

    private var label: some View {
        Text(count > 9 ? "9+" : "\(count)")
            .font(FAMFont.mono(8, bold: true))
            .monospacedDigit()
            .foregroundStyle(Color.white)
            .padding(.horizontal, 3)
            .frame(minWidth: 14, minHeight: 14)
            .background(FAMColor.coral, in: Capsule())
            .accessibilityHidden(true)
    }
}
