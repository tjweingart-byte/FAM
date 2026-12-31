import FAMSafety
import Foundation
import Network
import SwiftUI
import UIKit

/// What the app knows: who is listening, today's rails, and what is playing.
/// The server decides everything that matters (the rails' order, what an
/// episode says, whether someone is past the waitlist); this holds the
/// answers and asks again when they may have changed.
@MainActor
final class AppModel: ObservableObject {
    enum Stage: Equatable {
        /// Asking the server who this is.
        case opening
        /// No account on this phone yet.
        case signedOut
        /// An account waiting for its place (`waitlist-gate`).
        case waiting
        case ready
    }

    @Published private(set) var stage: Stage = .opening
    @Published private(set) var listener: Listener?
    /// "FAM Ambassador code" (§648), from Settings or the first-run
    /// profile step: nil once it is in, else the server's words for why
    /// not. In, `listener.ambassador` is set at once and the plan is read
    /// again on the next `/api/auth/me`.
    func enterAmbassadorCode(_ code: String) async -> String? {
        let typed = code.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !typed.isEmpty else { return nil }
        do {
            try await api.enterAmbassadorCode(typed)
            listener?.ambassador = true
            return nil
        } catch {
            return (error as? LocalizedError)?.errorDescription ?? "That code didn\u{2019}t work"
        }
    }
    @Published private(set) var rails: [Rail] = []
    @Published private(set) var railsProblem = ""
    @Published private(set) var loadingRails = false
    /// This launch's (or sign-in's) first DailyFAM feed has been asked and
    /// answered: the rails are on screen, so the notifications poll may
    /// start. The other tabs no longer wait on it (§782): they are asked
    /// beside the feed, as soon as `/api/auth/me` has answered.
    @Published private(set) var feedDrawn = false
    @Published var showPlayer = false
    /// "When do you have a free ear?" is on screen (phase 2): asked after
    /// the first listen, once the player is closed (`offerFreeEars`).
    @Published var askFreeEars = false
    /// "taste", or "startup"/"sample": rail 1 is headed "Start here".
    @Published private(set) var tasteSource = "taste"
    /// The face book the cards' friends pills point into.
    @Published private(set) var friendFaces: [FriendFace] = []
    /// The followed teams' held games (`/api/myfam`'s `teams`, §696):
    /// the "Your teams" strip above the rails. Empty draws nothing.
    @Published private(set) var teams: [Tile] = []
    /// The followed companies' prices (`/api/myfam`'s `quotes`, §720), the
    /// strip's "Your stocks" half. Like `teams`, only from a fresh answer.
    @Published private(set) var quotes: [StockQuote] = []
    /// Names followed, as Explore's live rails draw their stars
    /// (`liveFollowed`, §726, §731): seeded from the server on every read of
    /// the rails, then a tap flips one at once; Undo or a failure flips it
    /// back. The card moves into the listener's own only when the rails are
    /// next read, never under their thumb.
    @Published private(set) var liveFollowed: Set<String> = []
    /// "Follow this?" (§696): the subject a search named, waiting on this
    /// phone until it is answered. Drawn first on DailyFAM (`FollowAskCard`).
    @Published private(set) var followAsk: FollowAsk?
    /// How often each search has asked `/api/follow/suggest`, by its
    /// lower-cased question (`followAskTried`): once, then once more when
    /// the brief's subject arrives.
    private var followAskTried: [String: Int] = [:]
    /// `query|minutes` of every saved episode, so bookmarks are lit.
    @Published private(set) var savedTiles: Set<String> = []
    @Published private(set) var circle: CirclePage?
    /// A mix playing as a playlist (§134), and the "finished" overlay.
    @Published private(set) var mixPlay: MixPlaylist?
    @Published var mixDone: String?
    /// The finished mix's played episodes' pictures, for its cards filing
    /// in (round three, §642 `mix-finished` B).
    var mixDonePictures: [URL?] = []
    /// The myFAM tab's stack, and a request to show a tab.
    @Published var mixPath: [MixRoute] = []
    /// The playlist open was opened from dailyFAM's tiles, so Back goes
    /// there (§1001).
    var mixFromDaily = false
    /// Explore was opened by a category on dailyFAM (§1046): « in myFAM's
    /// header, and the swipe from the edge, go back there. Off as soon as
    /// another tab shows, or myFAM's own is pressed.
    @Published var exploreFromDaily = false
    /// searchFAM was opened by dailyFAM's bar (§1047), or by the mic on it:
    /// what it does as it shows (`SearchView.takeAsked`).
    var searchArrival: SearchArrival?
    enum SearchArrival { case caret, voice }
    // In the class, not its extension (§754): Swift keeps no stored
    // property in an extension, and Main's iOS build failed on it there.
    /// The public mix a shared `/m/` link opened (§747): its page ends in
    /// "Want to hear more? Create your own playlist on FAM", as the web's.
    @Published var linkedPublicMix = ""
    @Published var tabRequest: Tab?
    /// DailyFAM's stack: a rail's View more (`screen-section`), which has
    /// no tab bar and no mini player, as on the web.
    @Published var dailyPath: [String] = []
    /// Words for searchFAM's box, from Search DailyFAM's "Search FAM for
    /// it" (`searchFromMyFam`): put in the box, not sent.
    @Published var searchPrefill: String?
    /// The question and attachments a search sent (`searchAsked`, §643):
    /// Cancel - on the loading screen or "Which one do you mean?" - puts
    /// them back in the bar. Cleared once a word is heard, by any other
    /// episode, and by a failure not asked again.
    private(set) var searchAsked: AskedSearch?
    /// What Cancel hands back to searchFAM's bar (it takes it, then clears it).
    @Published var searchRestore: AskedSearch?
    /// Every cancel from the loading screen, so a send held by the speller
    /// under an early loader is dropped (`genCancelSeq`).
    private(set) var cancelSeq = 0
    /// The search page's Length (`selectedLengthMinutes`): the bubble and
    /// the player's Length menu are one choice, back to 1.5 on every return
    /// to the app (SearchView keeps the two in step).
    @Published var searchLength: Double = 1.5
    /// The tab under everything (`stack[0]` on the web), told by the tabs:
    /// what a Go Deeper and What's next's tiles say they came from.
    var shownTab: Tab = .daily
    /// A link the app was opened with (`/s/`, `/m/`, `/j/`), waiting until
    /// somebody is signed in and let in (decision 5).
    var pendingLink: URL?
    /// The last link followed, so one that arrives twice is followed once.
    var lastLink: (link: AppLink, at: Date)?
    /// Tiles marked "Not interested" since the page was drawn, so an open
    /// View more drops them too.
    @Published private(set) var notInterestedIDs: Set<String> = []
    /// Tiles played - half heard, §837 - since launch (`heardTilesNow`, 12.1.26 packet: "After I
    /// listen to an episode, I don't want it to still be displayed when I
    /// reopen the app"): kept off a page drawn before the server knew.
    /// Kept per account and for `heardTileLife` (the web's `fam.heardTiles`,
    /// `HEARD_TILES_MS`): a remade tile comes back a day on, another account
    /// on this phone never inherits the list, and a cold start offline still
    /// leaves a played tile off the remembered page.
    var heardTileIDs: Set<String> {
        let now = Date()
        return Set(heardTiles.filter { now.timeIntervalSince($0.value) < Self.heardTileLife }.keys)
    }
    private var heardTiles: [String: Date] = [:]
    /// A played tile's picture flying to the yourFAM tab (§835).
    @Published var heardFlight: HeardFlight?
    /// Tiles leaving because they were played: they recede rather than
    /// fold (`.heardAway`), their picture already in flight.
    @Published private(set) var leavingHeard: Set<String> = []
    static let heardTileLife: TimeInterval = 20 * 3600
    static let heardTilesKey = "fam.heardTiles"
    /// Stars turned off this session (`liveTurnedOff`): not re-lit by a search.
    private var liveTurnedOff: Set<String> = []

    /// The stored list, if it is this account's - or, at a launch before
    /// the server has said who this is, the last account's (the phone's
    /// token is that account's; the answer reloads it if it is not).
    func loadHeardTiles(trustingStored: Bool = false) {
        heardTiles = [:]
        let who = listener?.userId ?? ""
        guard trustingStored || !who.isEmpty,
              let kept = UserDefaults.standard.dictionary(forKey: Self.heardTilesKey),
              trustingStored || kept["who"] as? String == who,
              let ids = kept["ids"] as? [String: Double] else { return }
        let now = Date()
        for (id, at) in ids {
            let when = Date(timeIntervalSince1970: at)
            if now.timeIntervalSince(when) < Self.heardTileLife { heardTiles[id] = when }
        }
    }

    /// A tile is played once half of it is heard, or it played to its
    /// end (§837, the owner 12.9: "make it leave after 50% listened") -
    /// never on the tap, so one started and left early stays on the rails.
    func markTileHeard(_ id: String) {
        guard !id.isEmpty else { return }
        heardTiles[id] = Date()
        saveHeardTiles()
    }

    private func saveHeardTiles() {
        guard let who = listener?.userId, !who.isEmpty else { return }
        let now = Date()
        heardTiles = heardTiles.filter { now.timeIntervalSince($0.value) < Self.heardTileLife }
        let kept: [String: Any] = ["who": who, "ids": heardTiles.mapValues { $0.timeIntervalSince1970 }]
        UserDefaults.standard.set(kept, forKey: Self.heardTilesKey)
    }

    /// **A played tile leaves while you watch** (§835, the owner 12.9:
    /// "When I finish an episode and go back to the main daily fam page, I
    /// don't want the episode I finished listening to to still be displayed
    /// on the rail"). The rails under the player are the ones drawn before
    /// the tap, so `heardTileIDs` only kept a played tile off the next
    /// read. Called when the player has closed over DailyFAM: every played
    /// tile still drawn leaves - the one on screen sends its picture arcing
    /// into the yourFAM tab with no count on it (option 2 of the six,
    /// `Motion.toYourFam`), the card recedes, the rail closes the gap.
    /// Reduce Motion: they are simply gone.
    func leaveHeardTiles() {
        let off = heardTileIDs
        let here = rails.flatMap { $0.topics }.filter { off.contains($0.id) }
        guard !here.isEmpty else { return }
        let screen = UIScreen.main.bounds
        // A demo has no yourFAM tab to fly to (§847).
        if !Motion.reduced, !isDemo,
           let tile = here.first(where: { PlayerMotion.shared.tiles[$0.id].map { $0.intersects(screen) } ?? false }),
           let card = PlayerMotion.shared.tiles[tile.id] {
            // The picture is the card's top, at its own 4:3.
            let picture = CGRect(x: card.minX, y: card.minY, width: card.width, height: card.width * 3 / 4)
            let flight = HeardFlight(picture: tile.thumb.isEmpty ? nil : api.picture(tile.thumb), from: picture)
            heardFlight = flight
            // Never flown late: a flight the tab bar could not take (no
            // frame for yourFAM yet) is dropped once its time is up.
            DispatchQueue.main.asyncAfter(deadline: .now() + Motion.Dur.flight + 0.1) { [weak self] in
                if self?.heardFlight?.id == flight.id { self?.heardFlight = nil }
            }
        }
        leavingHeard = Set(here.map(\.id))
        // A frame later, so each card is drawn with `.heardAway` first.
        DispatchQueue.main.async { [weak self] in
            guard let self else { return }
            withAnimation(Animation.tileGap) {
                for i in self.rails.indices {
                    let had = !self.rails[i].topics.isEmpty
                    self.rails[i].topics.removeAll { off.contains($0.id) }
                    if had && self.rails[i].topics.isEmpty { self.emptiedRails.insert(self.rails[i].key) }
                }
            }
            // Gone now: a tile of the same id drawn again later (a day on)
            // folds away like any other.
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { [weak self] in
                self?.leavingHeard.subtract(here.map(\.id))
            }
        }
    }
    /// When the app last went to the background (`myfamHiddenAt`).
    private var wentAwayAt: Date?
    /// One visit to the app (§747): set at launch, and again on coming back
    /// after `followAskAwaySeconds` away. "Follow X?" is drawn on at most
    /// `followAskVisits` of them.
    private var appVisit = String(Int(Date().timeIntervalSince1970 * 1000))
    /// The last faces row drawn, as the server sent it.
    private var lastCircleData: Data?
    /// A tile's save in flight (`tileSavePending`) and every tap's start
    /// and settle (`tileSaveSeq`), so a shelf read never undoes a tap.
    private var tileSavePending: [String: Bool] = [:]
    private var tileSaveSeq = 0
    /// Rails whose last card "Not interested" took: their heading and View
    /// more end stay until the page is drawn again (the web removes cards only).
    @Published private(set) var emptiedRails: Set<String> = []
    /// This member's referral link while the waitlist runs, fetched ahead
    /// because a share sheet must open inside the tap (`loadInviteLink`).
    @Published private(set) var inviteLink: String?
    /// The YourFAM tab's stack (Settings, the shelves), and the first-run
    /// step after an account is made or signed in (`afterAccount`).
    @Published var youPath: [YouRoute] = []
    /// How many vibe-posts screens are on screen (§547): while one is, a
    /// post's episode (`Episode.inPlace`) plays where it sits and the full
    /// player does not open (`onGenerationStarted`'s `screen-vibeposts`).
    var vibePostsShowing = 0
    /// The first-run step; when it ends, an activation step held through it
    /// opens (`releaseActivation`, §414).
    @Published var entry: EntryStep? {
        didSet {
            // Out of the first run, or onto its welcome screen: the date of
            // birth is owed before the first brief plays (phase 2, the owner
            // 12.16: "keep them before audio").
            if (entry == nil || entry == .welcome) && oldValue != entry && activationOwed {
                Task { [weak self] in await self?.checkActivation() }
            }
            // Into the first run with the card somehow open (§958, D1): it
            // goes, and the step stays owed for "Who are you?" or the
            // welcome screen's backstop.
            if inFirstRun && owedActivation != nil {
                owedActivation = nil
                activationOwed = true
            }
        }
    }
    /// The first run is about to be decided on this phone (§958, D2): set
    /// synchronously before anything can ask whether the date of birth is
    /// owed, and cleared when `beginEntry` decides. Read `inFirstRun`.
    var firstRunPending = false
    /// The first run is pending or under way on this phone, so the
    /// activation card is held: "Who are you?" is the one place the date
    /// of birth is asked (§958, D1). `.welcome` is outside it - the card
    /// stays the backstop before the first brief (the owner 12.16). The
    /// web's `inFirstRun()`.
    var inFirstRun: Bool {
        if firstRunPending { return true }
        switch entry {
        case .checking, .identity, .interests, .password: return true
        case .welcome, nil: return false
        }
    }
    /// Whether the date of birth is still owed: `/api/activation`'s answer
    /// once read (read again after every save, here or on the card), else
    /// `/api/auth/me`'s. A date answered anywhere is answered everywhere
    /// (§958).
    var dateOwed: Bool {
        if let found = you.activation { return found.needed == true }
        return listener?.activationNeeded == true
    }
    /// The activation step owed at launch (§411, `activation_needed` on
    /// `/api/auth/me`): the web's first-time card, not closable, over the
    /// app until it is answered.
    @Published var owedActivation: Activation?
    /// `/api/auth/me` said the step is owed and it has not been shown yet.
    private var activationOwed = false

    // The front door and account life.

    /// Whether the waitlist runs, from the last `/api/auth/me` (a log-in's
    /// answer leaves it out): nil until the server has said.
    private var waitlistOn: Bool?
    /// Whether the waitlist runs, as the server last said (false until it has).
    var waitlistRuns: Bool { waitlistOn == true }
    /// The two doors' run (§735): what a fresh download or an invite picked
    /// before and after its account.
    let door = DoorModel()
    /// An invite link's code (`/app?invite=`, §735), kept until it is used
    /// or names nobody: the front door opens on its inviter.
    @Published private(set) var inviteCode: String = UserDefaults.standard.string(forKey: AppModel.inviteKey) ?? ""
    /// The app's public home (`APP_HOME_URL`, `/api/auth/me`'s `home`).
    private(set) var home = ""
    /// The FAM mark over everything for half a second on log-out
    /// (`LOGOUT_SPLASH_MS`), so it reads as the app resetting.
    @Published private(set) var splash = false
    /// Bumped whenever the FAM intro plays (§201): every open, and when
    /// signing in or finishing sign-up hands over to DailyFAM.
    @Published private(set) var introRun = 0
    /// When the FAM intro last played: the tour waits until it has gone.
    private(set) var introAt = Date.distantPast
    /// Bumped when the phone changes account without signing out (linking
    /// an Apple ID or Google account that had a FAM account of its own):
    /// every tab is drawn afresh, nothing of the last account left on it.
    @Published private(set) var accountEpoch = 0
    /// The Terms to agree to before going on (§228, `checkTerms`).
    @Published private(set) var termsOwed: TermsState?
    /// This build is retired (426): the update screen over everything.
    @Published private(set) var updateRequired: UpdateNotice?
    /// `deprecated` is said once a launch (`clientStatusSaid`).
    private var deprecatedSaid = false
    /// A sample playing in place on the welcome or status page
    /// (`welcomePlaying`): its question, "" when none; and the line under it.
    @Published private(set) var sampleQuery = ""
    @Published private(set) var sampleNote = ""
    /// A staging or zero-spend server says so on every screen (`.env-ribbon`,
    /// §172): "Staging · ios/1.0+7"; "" for any other server.
    @Published private(set) var envRibbon = ""
    /// The server has no working key (`body.demo-mode`): the player's
    /// "not your episode" badge shows.
    @Published private(set) var demoMode = false
    /// A table demo is on this phone (§847): the admin's `fam://demo` link
    /// put a dummy account's session here, and the app is drawn simplified
    /// - DailyFAM, myFAM and Search - until its Demo pill ends it. Known
    /// from the Keychain before the server has answered, then from
    /// `/api/auth/me`'s `demo`.
    @Published private(set) var isDemo = FAMAPI.demoHeld
    /// The Demo pill's "End this demo?" card is up (§847).
    @Published var demoExitOpen = false
    /// The launch's `open` has run: a demo link that arrives before it
    /// waits in `heldDemoCode` (§847).
    private var opened = false
    private var heldDemoCode: String?
    /// The let-in link's code (§950), held the same way until launch has
    /// asked who this is - else launch's answer could land after it.
    private var heldSignInCode: String?
    private var demoClaiming = false
    /// A shared episode (`/s/<id>`) opened by somebody not let in yet - signed
    /// out or on the waitlist: the listen page's own screen
    /// (`static/listen.html`) over the front door or the status page (§584).
    @Published var sharedListen: SharedListen?
    /// The shared screen's door, for somebody signed out: the front door
    /// goes to Sign up (the waitlist join), as the page's door goes to `/waitlist`.
    @Published var askSignUp = false
    /// A joint mix's invite (`/j/`) opened signed out: the front door asks
    /// with the web's sheet - the invite line, Sign up, Log in.
    @Published var askJoinSignIn = false
    /// The shared screen is up: for somebody not let in yet, or a dead link
    /// for anybody (listen.html's "Nothing to play"). The window's status
    /// bar is dark over it whatever the theme.
    var sharedListenShown: Bool {
        guard let listen = sharedListen else { return false }
        return stage == .signedOut || stage == .waiting || (stage == .ready && listen.expired)
    }
    /// The shared episode's question while its audio is the player's, "" when
    /// none (as `sampleQuery`); the line under the player and how it ended.
    @Published var shareQuery = ""
    @Published var shareNote = ""
    @Published var shareNoteBad = false
    @Published var shareStarted = false
    @Published var shareEnded = false
    /// An invite code a link carried (`referralCode`), kept until an
    /// account is made with it (the web's `famReferral`).
    static let referralKey = "fam.referral"
    /// The invite code a link to the app's door carried (§735).
    static let inviteKey = "fam.invite"
    /// This phone finished the first run (`fam.prefs` `entry: "done"`).
    static let entryKey = "fam.entryDone"
    /// The web's demo episode (`TOPICS.spacex`), played by Return in an
    /// empty search box: its title is its question.
    static let demoQuestion = "SpaceX Starship: This Week's Test Flight"
    /// The account on this phone was last let in (`stage == .ready`): the
    /// next open draws the app at once, the remembered page on it, while
    /// `/api/auth/me` is asked behind it (§546, a faster start).
    static let readyKey = "fam.lastReady"
    /// This open's `/api/auth/me`: the first feed waits on it, so the two
    /// are still never asked together (the owner's call).
    private(set) var whoTask: Task<Bool, Never>?
    let mixes: MixesModel
    /// YourFAM: the profile, Settings and the shelves.
    let you: YouModel
    /// Apple in-app purchase (§657).
    let store: FAMStore
    /// Messages, Friends and profiles, and the notifications poll.
    let social: SocialModel
    /// Where a resumed episode should jump to once enough has arrived.
    private var resumeAt: Double = 0

    let api: FAMAPI
    let safety: SafetyAPI
    let consent: ConsentModel
    let player = StreamPlayer()
    let loading = LoadingModel()
    let nowPlaying: NowPlayingModel
    /// The optional surveys (`surveys.py`, §560).
    let surveys: SurveysModel
    /// The tour of the app after sign-up (§594, §595).
    let tour = TourModel()
    /// The episode behind the loading screen, until its audio is released.
    private var pending: Episode?

    /// The last thing asked to play, so a refusal can be answered and retried.
    private var lastPlay: (() -> Void)?
    /// The episode last asked for (`lastGenerate`): a failure is read against
    /// what was being made, not what is on the player - a follow-up can fail
    /// before it ever reaches the player (§519).
    private var lastAsked: Episode?
    /// The loading screen the last episode asked for (a playlist's glide, a
    /// tile's dial), so asking again after a 409 waits behind the same one.
    private var lastGlide: LoadingModel.Glide?
    private var lastDial: LoadingModel.Dial?
    /// "Which one do you mean?" (§426): a name in the question means more
    /// than one thing; the server's readings, asked before anything is made.
    @Published private(set) var readingAsk: ReadingAsk?
    /// The limit screen (`showLimitReached`): an allowance ran out.
    @Published var limitReached: QuotaVerdict?

    // searchFAM's state shared with Settings and the player.

    /// Private search (§282, §285): one switch in two places - the bubble
    /// and Settings - kept with the account's preferences (`private_search`),
    /// on until it is turned off, covering every search and Go Deeper.
    /// Private search, remembered on this phone so it holds from the first
    /// second after launch - before the server's preferences arrive - and a
    /// search in that window is never recorded (`private-search`). The
    /// server's answer, when it comes, is the truth and replaces it.
    @Published private(set) var privateSearch = UserDefaults.standard.bool(forKey: AppModel.privateKey) {
        didSet { UserDefaults.standard.set(privateSearch, forKey: AppModel.privateKey) }
    }
    static let privateKey = "fam.privateSearch"
    /// The voice bank and the voice searches are spoken in (§147, §447).
    @Published private(set) var voices: VoicesPage?
    /// A voice was picked on the search page for the next search only
    /// (`voicePickedForSearch`); a Settings choice is standing and sets nothing.
    private var voicePicked = false
    /// The player was playing when voice search opened: it carries on if
    /// the listener closes it without searching.
    private var resumeAfterVoice = false
    let speller: Speller
    let attachments: AttachModel
    let voiceSearch = VoiceSearchModel()
    /// "Hey FAM" (§158), opt-in in Settings; listens only while FAM is in
    /// front and nothing is playing, being made, or using the microphone.
    let wake = WakeListener()
    /// The story editor's Speak has the microphone: "Hey FAM" stands aside.
    var storyDictating = false
    /// The story editor is up (a cover over everything, voice search
    /// included): "Hey FAM" stands aside rather than open voice search
    /// where nobody can see it.
    var storyEditing = false

    // Offline listening (the web's `OfflineShelf`, §161).

    /// No connection: the phone has no path, or a request never reached the
    /// server (`isOffline`: a phone can report a network that reaches nothing).
    @Published private(set) var isOffline = false
    /// The keys of every episode kept on this phone (`OfflineShelf.keyOf`).
    @Published private(set) var keptKeys: Set<String> = []
    let shelf = OfflineShelf()
    private let pathMonitor = NWPathMonitor()
    /// The phone itself has no path (§794): only then does the card say
    /// "No internet connection". A request that failed on a phone with a
    /// path is FAM not answering, and the card says that instead.
    @Published private(set) var pathDown = false
    private var requestFailed = false
    /// The stream to keep once it has all arrived, and the episode it is.
    private var keepWatch: (token: Int, episode: Episode)?
    /// The episode playing came off the shelf, not a stream.
    private var playingFromDevice = false
    /// The rail tiles already drawn, so only new ones arrive (`Motion.arriveRails`).
    let arrivals = ArrivalBook()

    // A faster start: every tab asked at once (§782; it was one tab at a
    // time, which a stalled server turned into nothing loading).

    /// The first feed of this launch (after `/api/auth/me`); a second look
    /// waits on this one rather than asking again.
    private var feedTask: Task<Void, Never>?
    /// What is warmed beside the feed, all of it at once (§782); one per
    /// launch or sign-in, dropped with the feed at sign-out.
    private var warmTask: Task<Void, Never>?

    /// One first read of this launch, for the launch report (§782): its
    /// name, how long after `open()` began its answer landed, whether it
    /// was answered, and whether a kept copy was on screen before it.
    private struct LaunchStep {
        let name: String
        let ms: Double
        let ok: Bool
        let fromKept: Bool
    }
    /// When `open()` began, what has landed since, and whether the report
    /// has gone (once per launch).
    private var launchStart = Date()
    private var launchSteps: [LaunchStep] = []
    private var launchReported = false

    init(api: FAMAPI = FAMAPI()) {
        self.api = api
        let tokenSource = api
        safety = SafetyAPI(base: api.base, client: FAMAPI.client,
                           token: { tokenSource.token })
        consent = ConsentModel(api: safety)
        nowPlaying = NowPlayingModel(api: api, player: player)
        mixes = MixesModel(api: api)
        surveys = SurveysModel(api: api)
        social = SocialModel(api: api)
        you = YouModel(api: api, safety: safety)
        // The screens that open on what they last showed (§762).
        mixes.shelf = shelf
        social.shelf = shelf
        you.shelf = shelf
        store = FAMStore(api: api)
        speller = Speller(api: api)
        attachments = AttachModel(api: api)
        // The player calls back on the main queue (its delegate queue).
        player.onRefused = { [weak self] error in
            MainActor.assumeIsolated { self?.refused(error) ?? false }
        }
        player.onReady = { [weak self] cacheHit in
            MainActor.assumeIsolated { self?.loading.ready(cacheHit: cacheHit) }
        }
        player.onFailed = { [weak self] in
            MainActor.assumeIsolated {
                guard let self else { return }
                // A sample played in place says why under its card, and
                // nothing else moves (`playWelcomeSample`'s onError).
                // The shared screen's episode says why under its player
                // (the listen page's `onError`), and nothing else moves.
                if !self.shareQuery.isEmpty {
                    self.shareFailed(self.player.failureWords)
                    return
                }
                if !self.sampleQuery.isEmpty {
                    let words = self.player.failureWords
                    self.sampleEnded(words.isEmpty ? "That episode could not be played just now." : words)
                    return
                }
                // No connection, and this one is on the phone: play it from
                // here (`onError` with `err.network` on the web).
                if self.playFromShelfAfterNetworkFailure() { return }
                // One episode of a playlist (or its detour) that would not
                // play is that episode's failure, not the playlist's.
                if self.mixPlay != nil && self.mixItemFailed() { return }
                self.generationFailed()
            }
        }
        // A replay, the dial and the glide start their audio the moment it
        // arrives; the player opens after the screen's 0.45 s (`genStepsGate`).
        loading.onAudioNow = { [weak self] in
            MainActor.assumeIsolated { self?.player.release() }
        }
        loading.onGiveUp = { [weak self] words in
            MainActor.assumeIsolated { self?.loadingGaveUp(words) }
        }
        loading.onRelease = { [weak self] in
            MainActor.assumeIsolated {
                guard let self else { return }
                // A word is heard: Cancel no longer puts the question back.
                self.searchAsked = nil
                self.player.release()
                // A shared episode or a front-door sample plays on its own
                // screen: no full player is asked for behind it, to open
                // over the tabs after a sign-up (audit 4).
                if !self.shareQuery.isEmpty || !self.sampleQuery.isEmpty { return }
                // A vibe's post plays where it sits (§547): the posts
                // screen's own bar carries it, so no full player over it.
                let inPlace = (self.pending?.inPlace ?? false) && self.vibePostsShowing > 0
                if let ep = self.pending { self.nowPlaying.begin(ep) }
                // The glide marks the playlist's own episode Played only now:
                // a skip before a word, or a failure, is not something that
                // played. A detour is not one of its items.
                if var list = self.mixPlay, let ep = self.pending, !list.key.isEmpty, ep.mixKey == list.key {
                    list.failures = 0
                    list.played.insert(list.pos)
                    self.mixPlay = list
                }
                self.pending = nil
                if !inPlace { self.showPlayer = true }
                self.seekWhenArrived()
                // A stream arrived, so there is a connection whatever was
                // said before.
                if !self.playingFromDevice && self.requestFailed { self.setOffline(false) }
            }
        }
        player.onFinished = { [weak self] in
            MainActor.assumeIsolated {
                guard let self else { return }
                // The shared screen's episode ended: "That's the episode."
                if !self.shareQuery.isEmpty {
                    self.shareFinished()
                    return
                }
                // A sample on the front door is not an episode of the app's.
                if !self.sampleQuery.isEmpty {
                    self.sampleEnded("")
                    return
                }
                self.nowPlaying.ended()
            }
        }
        player.onArrived = { [weak self] in
            MainActor.assumeIsolated { self?.keepIfWhole() }
        }
        keptKeys = shelf.keys
        shelf.onChange = { [weak self] in
            guard let self else { return }
            self.keptKeys = self.shelf.keys
        }
        // The phone's own word for whether there is a network (the web's
        // `online` / `offline` events).
        // Delivered on the main queue, so the handler is on the main actor
        // as every other callback here is (`MainActor.assumeIsolated`).
        pathMonitor.pathUpdateHandler = { [weak self] path in
            let down = path.status != .satisfied
            MainActor.assumeIsolated { self?.pathChanged(down: down) }
        }
        pathMonitor.start(queue: .main)
        nowPlaying.playEpisode = { [weak self] ep in self?.play(ep) }
        nowPlaying.openLoaderEarly = { [weak self] in
            guard let self else { return }
            // Over the player, as the send would: the player goes down for
            // the loading screen (`go` below does the same).
            self.showPlayer = false
            self.loading.openEarly()
        }
        nowPlaying.closeLoaderEarly = { [weak self] in self?.loading.closeEarly() }
        nowPlaying.cancelMark = { [weak self] in self?.cancelSeq ?? 0 }
        nowPlaying.onEnded = { [weak self] ep in self?.mixItemEnded(ep) ?? false }
        nowPlaying.onHalfHeard = { [weak self] id in self?.markTileHeard(id) }
        // An episode heard to its end (85%): the free ears, if owed, are
        // asked once the player is closed (phase 2).
        nowPlaying.onHeard = { [weak self] in self?.firstListenHeard() }
        nowPlaying.detourFor = { [weak self] base in self?.detour(for: base) ?? "" }
        mixes.say = { [weak self] text, action, perform in
            self?.nowPlaying.say(text, action: action, perform: perform)
        }
        nowPlaying.signedIn = { [weak self] in self?.listener?.authenticated == true }
        // No "Follow this?" after a search (§886): nothing is asked.
        nowPlaying.askFollow = { _, _ in }
        // The player's save and a playlist row's heart are one shelf (§691).
        nowPlaying.savedChanged = { [weak self] query, minutes, on in
            guard let self else { return }
            let key = "\(query)|\(FAMAPI.minutes(minutes))"
            if on { self.savedTiles.insert(key) } else { self.savedTiles.remove(key) }
        }
        nowPlaying.playerShowing = { [weak self] in self?.showPlayer ?? false }
        nowPlaying.offline = { [weak self] in self?.isOffline ?? false }
        // The myFAM screen on show is the dot looked at (§550,
        // `#screen-playfam.active`): its tab, with no mix pushed over it.
        mixes.screenShowing = { [weak self] in
            guard let self else { return false }
            // Not Explore opened from a category: the playlists are not on show.
            if self.exploreFromDaily && self.mixes.playfamTab == .categories { return false }
            return self.shownTab == .myfam && self.mixPath.isEmpty
        }
        // An episode ending under the VIBE! editor holds what comes next (§550).
        nowPlaying.vibeEditorOpen = { [weak self] in self?.storyEditing ?? false }
        social.say = { [weak self] text in self?.nowPlaying.say(text) }
        social.undoLine = { [weak self] text, undo, commit in
            self?.nowPlaying.undoLine(text, undo: undo, commit: commit)
        }
        surveys.say = { [weak self] text in self?.nowPlaying.say(text) }
        you.say = { [weak self] text, action, perform in
            self?.nowPlaying.say(text, action: action, perform: perform)
        }
        you.vibeDeleted = { [weak self] in
            // Weak in the task too: a strong capture inside a weak one is
            // what the compiler warned about.
            Task { [weak self] in
                await self?.loadCircle()
                await self?.social.loadMe()
            }
        }
        you.meChanged = { [weak self] in
            // Weak in the task too: a strong capture inside a weak one is
            // what the compiler warned about.
            Task { [weak self] in
                await self?.loadCircle()
                await self?.social.loadMe()
            }
        }
        nowPlaying.openSaved = { [weak self] in self?.openSaved() }
        nowPlaying.speller = speller
        nowPlaying.privateOn = { [weak self] in self?.privateSearch ?? false }
        wirePlayerHooks()
        attachments.say = { [weak self] text in self?.nowPlaying.say(text) }
        you.prefsLoaded = { [weak self] prefs in self?.privateSearch = prefs.privateSearch ?? false }
        voiceSearch.keepsPlayback = { [weak self] in self?.player.isLoaded ?? false }
        voiceSearch.onClosed = { [weak self] in self?.wake.holdAfterVoiceSearch() }
        wake.keepsPlayback = { [weak self] in self?.player.isLoaded ?? false }
        wake.say = { [weak self] text in self?.nowPlaying.say(text) }
        wake.mayListen = { [weak self] in self?.wakeMayListen ?? false }
        wake.heard = { [weak self] rest in self?.wakeHeard(rest) }
        // Off the microphone before the player takes the audio session, on
        // every start and resume, lock screen included.
        player.willStartAudio = { [weak self] in
            if Thread.isMainThread {
                MainActor.assumeIsolated { self?.wake.stop(restore: false) }
            } else {
                Task { @MainActor in self?.wake.stop(restore: false) }
            }
        }
        voiceSearch.onCancel = { [weak self] in
            guard let self, self.resumeAfterVoice else { return }
            self.resumeAfterVoice = false
            self.player.resume()
        }
        social.requestTab = { [weak self] tab in self?.tabRequest = tab }
        tour.app = self
        // "Couldn't reach FAM. Try again." when the AI answer cannot be read.
        consent.unreachable = { [weak self] in self?.nowPlaying.say("Couldn\u{2019}t reach FAM. Try again.") }
        // A deprecated or retired build hears it from any answer (§208).
        ClientStatusWatch.handler = { [weak self] status, words, link in
            MainActor.assumeIsolated { self?.clientNotice(status, words: words, link: link) }
        }
        social.leavePlayer = { [weak self] in
            guard let self, self.showPlayer else { return false }
            self.showPlayer = false
            return true
        }
    }

    // MARK: - Opening and accounts

    /// Asked on every open: who is this, and may they in? The boot chain
    /// (`refreshAuth → bootToFirstScreen → checkTerms → checkActivation`):
    /// the FAM intro over the first screen, the first run on a phone that
    /// never finished it (an account let in off the waitlist), the Terms.
    func open() async {
        // The launch report's clock starts here (§782).
        launchStart = Date()
        launchSteps = []
        launchReported = false
        // Apple's renewals and late purchases reach the server whenever
        // they arrive (§657); a new plan redraws Settings' row.
        store.onPlanChanged = { [weak self] in
            Task { @MainActor in await self?.you.loadSettings() }
        }
        store.start()
        // What the server makes of this build, beside everything else
        // (IOS_APP.md: version 1.0 asks at launch).
        Task { await checkClient() }
        // Whether this server writes real episodes, for the loading
        // screen's note (`genStatusNote`, from `/api/health`).
        Task { await loadHealthNote() }
        // A demo whose session was dropped while the app ran (§847): the
        // owner's own sign-in comes back before anything is asked.
        if api.token == nil, FAMAPI.demoHeld {
            api.endDemo()
            isDemo = false
        }
        guard api.token != nil else {
            firstRunPending = false
            stage = .signedOut
            playIntro()
            // The waitlist switch and the home address, asked as a guest.
            Task { await learnServer() }
            return
        }
        // The last page drawn on this phone, at once, so the tab opens on
        // cards rather than LOADING; the fresh page replaces it on arrival.
        loadHeardTiles(trustingStored: true)
        showRememberedFeed()
        // An account this phone last saw let in, with its first run done:
        // the app is drawn now and the intro plays over it, rather than
        // the wordmark waiting on the server (§546). The answer below
        // corrects it - signed out, or waiting - the moment it lands.
        let drawnAhead = UserDefaults.standard.bool(forKey: Self.readyKey)
            && UserDefaults.standard.bool(forKey: Self.entryKey)
        if drawnAhead {
            stage = .ready
            playIntro()
        }
        // Who this is first; the feed after it, asked by the DailyFAM tab as
        // it opens and waiting on this answer (the owner's call: never the
        // two together). Every other tab is asked beside the feed, the
        // moment this answer is in (§782; the owner, 12.5: yes to asking
        // all tabs at once) - it was "nothing else until the feed is on
        // screen", and a stalled feed held every tab back with it.
        // Before `askWho` can queue `checkActivation` (§958): a phone that
        // has not finished the first run holds the card from here, not from
        // whenever `beginEntry` gets to set `entry`.
        firstRunPending = !UserDefaults.standard.bool(forKey: Self.entryKey)
        let ask = Task { [weak self] () -> Bool in
            guard let self else { return false }
            return await self.askWho(introPlayed: drawnAhead)
        }
        whoTask = ask
        guard await ask.value else {
            firstRunPending = false
            return
        }
        if stage == .ready { startWarm(reporting: true) }
        // Signed in on a phone that never finished the first run (most
        // often somebody let in off the waitlist): the steps a new account
        // gets (`routeFirstScreen` → `afterAccount({fromBoot})`). The feed
        // is already on its way: it waits on the answer alone.
        // A password owed (§606) comes first even on a phone that finished
        // the first run.
        if stage == .ready && (!UserDefaults.standard.bool(forKey: Self.entryKey)
                               || listener?.passwordNeeded == true) {
            // Read first (§962, D15): owed Terms keep "Who are you?" in the
            // run, where its tick asks them.
            await checkTerms()
            await beginEntry(handoff: false)
        } else {
            // Waiting, offline, or a first run already finished: no run to
            // decide, so nothing to hold the card for.
            firstRunPending = false
            if stage == .ready {
                // `routeFirstScreen`: a tour owed from sign-up that a relaunch
                // interrupted before it began, or one owed once to an account
                // from before the tour (§595).
                tour.offerOnce()
            }
            await checkTerms()
        }
    }

    /// `/api/auth/me` at launch, and what its answer decides: true when
    /// the server answered with this account.
    private func askWho(introPlayed: Bool) async -> Bool {
        do {
            let who = try await api.me()
            // The demo this phone held is gone - ended elsewhere, or erased
            // for sitting idle (§847): back to the owner's own sign-in.
            if !who.authenticated, FAMAPI.demoHeld {
                return await afterLostDemo(introPlayed: introPlayed)
            }
            noteLaunch("auth", ok: true)
            arrive(who)
            if !introPlayed { playIntro() }
            noteActivation(who)
            return who.authenticated
        } catch FAMError.signedOut {
            if FAMAPI.demoHeld { return await afterLostDemo(introPlayed: introPlayed) }
            api.token = nil
            UserDefaults.standard.removeObject(forKey: Self.readyKey)
            dropFirstFeed()
            stage = .signedOut
            if !introPlayed { playIntro() }
            // The waitlist switch, as a guest's open asks it (§735's door).
            Task { await learnServer() }
            return false
        } catch {
            // Offline or the server is away: keep the account, show what
            // can be shown, and let the rails say why they are empty.
            noteLaunch("auth", ok: false)
            stage = .ready
            if !introPlayed { playIntro() }
            return false
        }
    }

    // MARK: - The table demo (§847)

    /// The app's launch: `open`, then a demo link that opened the app
    /// (§847), once the app knows who was here before it.
    func launch() async {
        await open()
        opened = true
        if let code = heldDemoCode {
            heldDemoCode = nil
            await claimDemo(code: code)
        }
        if let code = heldSignInCode {
            heldSignInCode = nil
            await signInWithLink(code: code)
        }
    }

    /// `fam://demo?code=…` (§847), the link the admin's demo page shows:
    /// true when the link was that one, whatever became of it.
    func openDemoLink(_ url: URL) -> Bool {
        guard url.scheme?.lowercased() == "fam", url.host?.lowercased() == "demo" else { return false }
        let items = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems ?? []
        let code = (items.first { $0.name == "code" }?.value ?? "")
            .trimmingCharacters(in: .whitespacesAndNewlines)
        guard !code.isEmpty else { return true }
        if opened {
            Task { await claimDemo(code: code) }
        } else {
            heldDemoCode = code
        }
        return true
    }

    /// Take the demo (§847): the code becomes this phone's session, the
    /// owner's own sign-in put aside in the Keychain (`FAMAPI.beginDemo`).
    /// Nothing of the owner's stays on screen - the same clearing a sign-out
    /// does - and every tab is drawn afresh for the dummy account. A code
    /// used or run out changes nothing and says so.
    func claimDemo(code: String) async {
        guard !demoClaiming else { return }
        demoClaiming = true
        defer { demoClaiming = false }
        // An Undo line's held request goes first, under the account it was
        // made by, as at sign-out.
        await nowPlaying.flushCommitBeforeSignOut()
        do {
            let who = try await api.claimDemo(code: code)
            player.stop()
            forgetEverything()
            accountEpoch += 1
            arrive(who)
        } catch {
            nowPlaying.say((error as? LocalizedError)?.errorDescription
                           ?? "That demo could not be started. Try again.")
        }
    }

    /// "End demo" on the Demo pill's card (§847): nil once it has ended,
    /// else the server's words for why not (a wrong PIN). Ended, the server
    /// has erased the dummy account, and this phone is as it was before.
    func endDemo(pin: String) async -> String? {
        await nowPlaying.flushCommitBeforeSignOut()
        do {
            try await api.exitDemo(pin: pin)
        } catch {
            // Already gone on the server - ended elsewhere, or erased for
            // sitting idle (a 401, or the route's 404 for a session that is
            // no demo's): there is only this phone to put back.
            var gone = false
            if case FAMError.signedOut = error { gone = true }
            if case let FAMError.refused(status, _) = error, status == 404 { gone = true }
            if !gone {
                return (error as? LocalizedError)?.errorDescription ?? "Could not end the demo. Try again."
            }
        }
        demoExitOpen = false
        await leaveDemo()
        return nil
    }

    /// Out of the demo (§847): the audio stops, everything of the visitor's
    /// is forgotten as a sign-out forgets it, and the owner's own token is
    /// the session again - then the app loads as after any sign-in, or is
    /// signed out if nobody was signed in before.
    /// The server no longer knows the demo's session while the app is open
    /// (the idle sweep, or another device took the code): the owner's own
    /// sign-in comes back now, rather than at the next launch (§849).
    private func demoWasLost() -> Bool {
        guard FAMAPI.demoHeld else { return false }
        Task { await leaveDemo() }
        return true
    }

    private func leaveDemo() async {
        splash = true
        player.stop()
        forgetEverything()
        api.endDemo()
        accountEpoch += 1
        if api.token != nil {
            await afterSignIn(toast: "")
            // The server could not be asked: the account is kept, as at
            // launch (`askWho`).
            if stage == .signedOut && api.token != nil { stage = .ready }
        } else {
            await learnServer()
        }
        splash = false
    }

    /// At launch the demo's session turned out to be gone (§847): what it
    /// left on this phone is forgotten, and the owner's own sign-in is
    /// asked about instead.
    private func afterLostDemo(introPlayed: Bool) async -> Bool {
        forgetEverything()
        api.endDemo()
        guard api.token != nil else {
            if !introPlayed { playIntro() }
            Task { await learnServer() }
            return false
        }
        return await askWho(introPlayed: introPlayed)
    }

    /// The let-in link (`/claim/<code>`, §950): now if the app has opened,
    /// else once launch is done (`launch`).
    func openSignInLink(code: String) {
        if opened {
            Task { await signInWithLink(code: code) }
        } else {
            heldSignInCode = code
        }
    }

    /// The let-in link opened the app (§950): signed in with no Log In and
    /// no password, straight into the first run. Whatever the phone was
    /// signed in as before is put aside, as a sign-in does. Opened from a
    /// new, empty Apple or Google account after "Find my account" (§961),
    /// the server moved that sign-in onto the link's account (`moved`) and
    /// deleted the empty one: another account, so nothing of the old one
    /// stays on screen or on the phone, as `link` clears it.
    func signInWithLink(code: String) async {
        do {
            // Only an account that was signed in has anything to clear, as
            // `link` clears it; a guest's phone opens the link as before.
            let before = listener?.authenticated == true ? listener?.userId : nil
            let who = try await api.signInWithLink(code: code)
            if let before, before != who.userId {
                player.stop()
                forgetEverything()
                accountEpoch += 1
            }
            arrive(who)
            await afterSignIn(toast: who.moved == true ? "Found your account" : "You're in")
        } catch {
            nowPlaying.say((error as? LocalizedError)?.errorDescription
                           ?? "That link didn't open FAM. Try it again.")
        }
    }

    func signIn(email: String, password: String) async throws {
        arrive(try await api.signIn(email: email, password: password))
        await afterSignIn(toast: "Signed in")
    }

    func signUp(email: String, password: String) async throws {
        arrive(try await api.signUp(email: email, password: password))
        UserDefaults.standard.removeObject(forKey: Self.referralKey)
        await afterSignIn(toast: "Welcome to FAM")
    }

    /// Sign up (decision 1): the web's `/waitlist` join - the email alone
    /// and the invite code a link carried, nothing else (§749: no Terms, no
    /// profile) - then straight to the status page. The Terms and the
    /// profile come once let in. With the waitlist off the account goes in.
    func joinWaitlist(email: String, password: String, phone: String = "") async throws {
        let who = try await api.joinWaitlist(email: email, password: password, referral: pendingReferral,
                                             phone: phone)
        UserDefaults.standard.removeObject(forKey: Self.referralKey)
        // `beginEntry` decides the run (§958): the card waits until it has.
        firstRunPending = true
        arrive(who)
        await refreshWho()
        if stage != .ready { firstRunPending = false }
        if stage == .ready {
            nowPlaying.say("Welcome to FAM")
            // The Terms first (§962, D15): "Who are you?" draws their tick,
            // and the run is decided knowing they are owed.
            await checkTerms()
            await beginEntry()
        }
    }

    /// After any sign-in (`postAuth`): the toast, `/api/auth/me` (whether
    /// the waitlist runs, the activation step), the first run, the Terms.
    private func afterSignIn(toast: String) async {
        // Every sign-in runs `beginEntry`, which decides the run (§958).
        firstRunPending = true
        await refreshWho()
        if stage == .ready && !toast.isEmpty { nowPlaying.say(toast) }
        // The Terms before the run is decided (§962, D15): owed, they are a
        // tick on "Who are you?", and the card holds while the run lasts.
        await checkTerms()
        await beginEntry()
    }

    /// `/api/auth/me` again: the waitlist switch and `activation_needed`
    /// are its alone (a log-in's answer leaves them out).
    /// The first password is set (§606): ask who this is again, so
    /// `password_needed` is false, and carry on with the first run.
    func passwordSet() async {
        firstRunPending = !UserDefaults.standard.bool(forKey: Self.entryKey)
        await refreshWho()
        if UserDefaults.standard.bool(forKey: Self.entryKey) {
            firstRunPending = false
            entry = nil
            // What launch would have offered behind the password (§595).
            tour.offerOnce()
        } else {
            await beginEntry(handoff: false)
        }
    }

    private func refreshWho() async {
        guard let who = try? await api.me() else { return }
        arrive(who)
        noteActivation(who)
    }

    /// Whether the waitlist runs, asked of the server if it has not said
    /// yet: the door routes on it (§735).
    func knowWaitlist() async -> Bool {
        if waitlistOn == nil { await learnServer() }
        return waitlistRuns
    }

    /// Signed out: the waitlist switch and the home address, as a guest.
    private func learnServer() async {
        guard let who = try? await api.me() else { return }
        if let on = who.waitlist { waitlistOn = on }
        if let at = who.home, !at.isEmpty { home = at }
    }

    /// The invite code a link carried (`?referralCode=`), kept until an
    /// account is made (`famReferral`).
    var pendingReferral: String {
        UserDefaults.standard.string(forKey: Self.referralKey) ?? ""
    }

    /// An invite to the door (§735): the link's `invite` code, or one typed.
    func noteInvite(_ code: String) {
        let clean = String(code.filter { $0.isLetter || $0.isNumber || $0 == "_" || $0 == "-" }.prefix(64))
        guard !clean.isEmpty else { return }
        UserDefaults.standard.set(clean, forKey: Self.inviteKey)
        inviteCode = clean
    }

    func forgetInvite() {
        UserDefaults.standard.removeObject(forKey: Self.inviteKey)
        inviteCode = ""
    }

    /// While the waitlist runs, an invite is the waitlist join's referral.
    func keepReferral(_ code: String) {
        UserDefaults.standard.set(String(code.prefix(64)), forKey: Self.referralKey)
        forgetInvite()
    }

    /// The door's account (§735): the app's own sign-up, a phone if given,
    /// an invite's code as its referral - then the first run goes on.
    func doorSignUp(email: String, password: String, phone: String, referral: String) async throws {
        arrive(try await api.signUp(email: email, password: password, phone: phone, referral: referral))
        UserDefaults.standard.removeObject(forKey: Self.referralKey)
        await afterSignIn(toast: "")
    }

    /// Any link that opens the app may carry a waitlist invite code.
    func noteReferral(_ url: URL) {
        let parts = URLComponents(url: url, resolvingAgainstBaseURL: false)
        // The app's own door (`/app?invite=`, §735) - signed out only.
        if let invite = parts?.queryItems?.first(where: { $0.name == "invite" })?.value,
           !invite.isEmpty, stage != .ready {
            noteInvite(invite)
        }
        let code = parts?.queryItems?.first { $0.name == "referralCode" }?.value ?? ""
        let clean = code.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !clean.isEmpty else { return }
        UserDefaults.standard.set(String(clean.prefix(64)), forKey: Self.referralKey)
    }

    // MARK: - The FAM intro, the splash, the client's status

    /// The FAM intro (§201): skipped under Reduce Motion by the layer.
    func playIntro() {
        introRun += 1
        introAt = Date()
    }

    /// `/api/health` once (`genStatusNote`): "Staging: playing the built-in
    /// sample script…", "Playing the built-in sample script…" or "The
    /// server's API key was rejected…", under the steps and in place of the
    /// dial's and the glide's status. Unread, nothing is said.
    private func loadHealthNote() async {
        guard let health = try? await api.health() else { return }
        loading.note = health.loadingNote
        // The staging ribbon on every screen and the player's "not your
        // episode" badge (`.env-ribbon`, `body.demo-mode`), as the web's.
        envRibbon = health.ribbon(client: FAMAPI.client)
        demoMode = health.demoMode
    }

    /// The loading screen gave up (§497): the audio stops and the episode
    /// may be asked again; a playlist's episode is that episode's failure
    /// (`mixItemFailed`), anything else the web's sentence.
    private func loadingGaveUp(_ words: String) {
        player.stop()
        if mixPlay != nil && mixItemFailed() { return }
        pending = nil
        showPlayer = false
        nowPlaying.say(words)
    }

    /// `/api/client-status` at launch.
    private func checkClient() async {
        guard let status = try? await api.clientStatus() else { return }
        if status.updateRequired {
            clientNotice("retired", words: status.message, link: "")
            // The store link is the 426's (`update_url`): one more question
            // hears it, and the watch fills it in.
            _ = try? await api.me()
        } else if status.updateRecommended {
            clientNotice("deprecated", words: status.message, link: "")
        }
    }

    /// `clientStatusSeen`: retired raises the update screen (the server's
    /// sentence and store link); deprecated is said once.
    func clientNotice(_ status: String, words: String, link: String) {
        if status == "retired" {
            let old = updateRequired
            let sentence = words.isEmpty ? (old?.message ?? UpdateNotice.fallback) : words
            let store = link.isEmpty ? (old?.link ?? "") : link
            let next = UpdateNotice(message: sentence, link: store)
            if next != old {
                updateRequired = next
                // Nothing else will work: the player comes down, so the
                // update screen is what shows.
                showPlayer = false
            }
            return
        }
        guard !deprecatedSaid else { return }
        deprecatedSaid = true
        nowPlaying.say(words.isEmpty ? "A newer version of FAM is available in the App Store" : words)
    }

    /// Back in the foreground (`visibilitychange`, §329): a signed-in
    /// listener's voice is asked for now, not at the tap. Never awaited.
    func cameToFront() {
        if let away = wentAwayAt, Date().timeIntervalSince(away) >= Self.followAskAwaySeconds {
            appVisit = String(Int(Date().timeIntervalSince1970 * 1000))
        }
        guard listener?.authenticated == true, stage == .ready else { return }
        let api = self.api
        Task { await api.voiceWake() }
        // Reopening is opening the rails (12.1.26 packet): after a minute
        // or more away they are asked again, so what was heard is gone.
        if let away = wentAwayAt, Date().timeIntervalSince(away) >= 60 {
            Task { await loadRails() }
        }
        wentAwayAt = nil
    }

    /// The app went to the background (`scenePhase`).
    func wentToBack() { wentAwayAt = Date() }

    // MARK: - Scores and prices keep themselves current (§747)

    /// How often DailyFAM asks while it is in front: the web's `LIVE_POLL_MS`.
    static let livePollSeconds: UInt64 = 60

    /// `refreshLiveNow`: the strip's teams and prices as the server holds
    /// them now, and every drawn game tile's line. Only what moved changes,
    /// so a score rolls (`RollingText`) and nothing is reshuffled. A failed
    /// read keeps what is drawn.
    func refreshLiveNow() async {
        guard stage == .ready else { return }
        var ids: [String] = []
        for rail in rails { for t in rail.topics where !t.liveLine.isEmpty && !ids.contains(t.id) { ids.append(t.id) } }
        guard let page = try? await api.liveNow(ids: ids) else { return }
        let newTeams = page.teams ?? []
        if newTeams != teams { teams = newTeams }
        let newQuotes = page.quotes ?? []
        if newQuotes != quotes { quotes = newQuotes }
        let lines = Dictionary((page.lines ?? []).map { ($0.id, $0) }, uniquingKeysWith: { a, _ in a })
        guard !lines.isEmpty else { return }
        for i in rails.indices {
            for j in rails[i].topics.indices {
                guard let now = lines[rails[i].topics[j].id] else { continue }
                var t = rails[i].topics[j]
                t.liveLine = now.liveLine ?? t.liveLine
                t.liveStatus = now.liveStatus ?? t.liveStatus
                t.liveAsOf = now.liveAsOf ?? t.liveAsOf
                if t != rails[i].topics[j] { rails[i].topics[j] = t }
            }
        }
    }

    // MARK: - The Terms, agreed (§228)

    /// `checkTerms`, after the open and every sign-in: an account that
    /// never agreed (an Apple or Google one made from Log in, an older
    /// release) or agreed to an older version is asked once.
    func checkTerms() async {
        guard stage == .ready, listener?.authenticated == true else { return }
        // A demo's Terms were recorded when it was started (§847).
        if isDemo { return }
        guard let terms = try? await api.termsState() else { return }
        termsOwed = terms.accepted ? nil : terms
    }

    /// Continue on the Terms card, or Next on "Who are you?" with the tick
    /// (§962, D15): true once the Terms are agreed.
    @discardableResult
    func acceptTerms() async -> Bool {
        guard let owed = termsOwed else { return true }
        if let now = try? await api.acceptTerms(version: owed.version), now.accepted {
            termsOwed = nil
            return true
        }
        nowPlaying.say("Couldn\u{2019}t save that. Try again.")
        return false
    }

    // MARK: - Samples in place (`playWelcomeSample`, the status page's card)

    /// A tap plays or pauses in place: a replay, no player, no navigation.
    func toggleSample(_ tile: Tile) {
        if sampleQuery == tile.query && player.isLoaded {
            player.toggle()
            return
        }
        sampleQuery = tile.query
        sampleNote = "Starting the episode\u{2026}"
        player.play(title: tile.title, picture: api.picture(tile.thumb),
                    request: api.sampleAudio(query: tile.query),
                    minutes: FAMAPI.browseMinutes, holdStart: false)
    }

    /// The first word: the note goes.
    func sampleStarted() {
        if !sampleQuery.isEmpty && sampleNote.hasPrefix("Starting") { sampleNote = "" }
    }

    /// Ended or failed: the card is a play button again, with why if it failed.
    private func sampleEnded(_ why: String) {
        sampleQuery = ""
        sampleNote = why
    }

    /// Past the front door the sample is not one of the app's players
    /// (`stopWelcomeSampleLeaving`).
    func stopSample() {
        guard !sampleQuery.isEmpty else { return }
        player.stop()
        sampleQuery = ""
        sampleNote = ""
    }

    // MARK: - The activation step (§411, §414)

    /// `checkActivation` after `refreshAuth`: a log-in's answer does not
    /// say whether the step is owed, so `/api/auth/me` is asked, as the web
    /// asks it after every sign-in.
    func askActivation() async {
        guard stage == .ready, let who = try? await api.me() else { return }
        noteActivation(who)
    }

    private func noteActivation(_ who: Listener) {
        // Never asked of a demo (§847).
        guard who.authenticated, who.activationNeeded == true, who.demo != true else { return }
        activationOwed = true
        Task { [weak self] in await self?.checkActivation() }
    }

    /// `checkActivation`: held through sign-up's own steps (a new account
    /// is asked its name and place first); then `/api/activation`, and the
    /// card if it is still owed.
    func checkActivation() async {
        // Held through the first run (§958, D1: "Who are you?" asks the date
        // there) and through "Set your password"; tested before the read
        // and again after it (D2): a guard read before a network call says
        // nothing about the moment it returns. Failing, the step stays owed
        // for the `entry` `didSet` to try again.
        func may() -> Bool {
            activationOwed && stage == .ready && !inFirstRun && owedActivation == nil
                && listener?.passwordNeeded != true
        }
        guard may() else { return }
        guard let found = await you.loadActivation() else { return }
        guard may() else { return }
        activationOwed = false
        if found.needed == true { owedActivation = found }
    }

    /// "Forgot password?" finished (§244): the code and the new password
    /// sign this phone in, like a log-in.
    func finishReset(email: String, code: String, password: String) async throws {
        arrive(try await api.resetFinish(email: email, code: code, new: password))
        // "Password changed. You're signed in." is the reset screen's own.
        await afterSignIn(toast: "")
    }

    /// The password changed in Settings: the server ended every session,
    /// this one too, so this phone signs in again with the new password -
    /// held only for this call, the new token to the Keychain as any
    /// log-in's is. False when that sign-in could not be made: the dead
    /// token is dropped and the phone is on the log-in screen.
    /// `/api/auth/password` signs out every device, this one included, and
    /// the web lets it: its `postAuth` toasts, then `refreshAuth` finds this
    /// tab signed out too. So does this phone - no quiet sign-in again with
    /// the new password. Returns whether this device is still signed in
    /// (always false now; kept so the caller's shape does not change).
    func changePassword(current: String, new: String) async throws -> Bool {
        try await api.changePassword(current: current, new: new)
        player.stop()
        api.token = nil
        forgetEverything()
        return false
    }

    func signIn(provider: String, idToken: String, nonce: String,
                authorizationCode: String = "", acceptTerms: Bool,
                fullName: String = "") async throws {
        arrive(try await api.signIn(provider: provider, idToken: idToken, nonce: nonce,
                                    authorizationCode: authorizationCode, acceptTerms: acceptTerms,
                                    referral: pendingReferral, fullName: fullName))
        UserDefaults.standard.removeObject(forKey: Self.referralKey)
        // A new Apple or Google account made from Log in never ticked the
        // box: `checkTerms` (in `afterSignIn`) asks it once (§228).
        await afterSignIn(toast: acceptTerms ? "Welcome to FAM" : "Signed in")
    }

    /// Link Apple or Google to the account signed in now (`sign_in_with`
    /// case 2). If that Apple ID or Google account already has a FAM account
    /// of its own, the server signs in to that one instead - said plainly.
    func link(provider: String, idToken: String, nonce: String,
              authorizationCode: String = "", fullName: String = "") async throws {
        let before = listener?.userId
        // The name names the account only if it has none (§960, D9).
        let who = try await api.signIn(provider: provider, idToken: idToken, nonce: nonce,
                                       authorizationCode: authorizationCode, acceptTerms: false,
                                       fullName: fullName)
        let name = provider == "apple" ? "Apple ID" : "Google account"
        if who.userId != before {
            // Another account: nothing of the old one stays on screen or on
            // the phone - the same clearing a sign-out does, the new token
            // kept - and every tab is drawn afresh for the new one.
            player.stop()
            forgetEverything()
            accountEpoch += 1
            arrive(who)
            nowPlaying.say("That \(name) already had its own FAM account, so you're signed in to it now.")
            Task { [weak self] in await self?.afterSignIn(toast: "") }
        } else {
            arrive(who)
            nowPlaying.say(provider == "apple" ? "Apple is linked to your account" : "Google is linked to your account")
        }
    }

    /// Log out (`logOut`): the FAM mark over the screen for half a second
    /// while everything of theirs is forgotten, then the front door.
    func signOut() async {
        let began = Date()
        splash = true
        player.stop()
        // An Undo line's held request goes first, under this account, and
        // the line is hidden (`logOut`, §647: at most 1.5 s).
        await nowPlaying.flushCommitBeforeSignOut()
        await api.signOut()
        forgetEverything()
        let left = 0.5 - Date().timeIntervalSince(began)
        if left > 0 { try? await Task.sleep(nanoseconds: UInt64(left * 1_000_000_000)) }
        splash = false
    }

    func deleteAccount() async throws {
        player.stop()
        // An Undo line's held request goes first, as at sign-out, and the
        // line with it.
        await nowPlaying.flushCommitBeforeSignOut()
        try await api.deleteAccount()
        forgetEverything()
        nowPlaying.say("Account deleted")
    }

    private func arrive(_ who: Listener) {
        guard who.authenticated else {
            api.token = nil
            UserDefaults.standard.removeObject(forKey: Self.readyKey)
            stage = .signedOut
            return
        }
        if let on = who.waitlist { waitlistOn = on }
        if let at = who.home, !at.isEmpty { home = at }
        let another = listener?.userId != who.userId
        listener = who
        // The simplified app, for a table demo's dummy account (§847).
        if isDemo != (who.demo == true) { isDemo = who.demo == true }
        // This account's played tiles, as this phone last kept them (§734).
        if another { loadHeardTiles() }
        // Waiting only when the server says the waitlist runs and this
        // account is on it (`d.waitlist && d.status === "waitlisted"`); a
        // log-in's answer leaves `waitlist` out, so the last word on it
        // stands until `/api/auth/me` is asked again.
        let held = who.waitlisted && (waitlistOn ?? true)
        // Let in from the front door or the status page: nothing played
        // there opens the full player over the tabs.
        if !held && stage != .ready { showPlayer = false }
        stage = held ? .waiting : .ready
        UserDefaults.standard.set(!held, forKey: Self.readyKey)
        if !held { stopSample() }
        // At launch the AI question's answer and the search settings are
        // asked beside the feed (`warmBehindFeed`); once the app is running
        // (a link, a new password) they are asked again at once, as before.
        guard feedDrawn else { return }
        Task { await consent.load() }
        // Painted from the stored preference, so private search is on from
        // the first search after a launch (`loadPreferences`).
        if !held { Task { await loadSearchSettings() } }
    }

    func forgetEverything() {
        stopSample()
        // The free ears were this account's first run's (phase 2).
        UserDefaults.standard.removeObject(forKey: Self.freeEarsKey)
        askFreeEars = false
        // The played tiles are this account's (§734): the next one starts clear.
        heardTiles = [:]
        liveTurnedOff = []
        UserDefaults.standard.removeObject(forKey: Self.heardTilesKey)
        // The next person on this phone starts a run of their own (§735).
        door.reset(.fresh)
        forgetInvite()
        stopSharedAudio()
        termsOwed = nil
        // Search DailyFAM's way back and searchFAM's Length are the last
        // listener's too.
        catalogReturn = false
        searchLength = 1.5
        // DailyFAM's own: the faces row, the lit bookmarks, the
        // friends on the cards, the tiles turned down and "Start here"
        // (`goDeeperData`, `savedTileQueries`, §127) - the next listener
        // never sees the last one's while a reload is on its way.
        circle = nil
        friendFaces = []
        savedTiles = []
        tileSavePending = [:]
        tileSaveSeq += 1
        lastCircleData = nil
        notInterestedIDs = []
        emptiedRails = []
        tasteSource = "taste"
        teams = []
        quotes = []
        liveFollowed = []
        // "Follow this?" names a search: never the next account's (§697).
        forgetFollowAsk()
        forgetDevicePrefs()
        // The tour as this phone knew it was theirs (§595).
        tour.forget()
        activationOwed = false
        owedActivation = nil
        firstRunPending = false
        listener = nil
        // No account, no demo (§847); `arrive` says so again for a demo's.
        isDemo = false
        demoExitOpen = false
        you.reset()
        youPath = []
        entry = nil
        showPlayer = false
        nowPlaying.stopped()
        nowPlaying.tileFriends = [:]
        consent.forget()
        rails = []
        mixes.reset()
        social.reset()
        mixPlay = nil
        mixFromDaily = false
        exploreFromDaily = false
        mixPath = []
        dailyPath = []
        inviteLink = nil
        dropFirstFeed()
        // The episodes and the page kept on this phone are this listener's
        // (`forgetOfflineCopies`): the next person on it starts clean.
        shelf.clear()
        keptKeys = []
        keepWatch = nil
        requestFailed = false
        isOffline = pathDown
        privateSearch = false
        voices = nil
        voicePicked = false
        attachments.clear()
        if voiceSearch.isOpen { voiceSearch.close(sending: true) }
        UserDefaults.standard.removeObject(forKey: Self.readyKey)
        // No DailyFAM page is fetched for nobody while the app is closed.
        FeedRefresh.cancel()
        stage = .signedOut
    }

    /// The web's `forgetLocalPrefs` and the device half of
    /// `forgetOfflineCopies`: the speed and the pitch lock, "Hey FAM", the
    /// pinned time zone, the first run's "done" and the stories seen are
    /// this listener's, not the phone's. The theme stays (its own key on
    /// the web too).
    private func forgetDevicePrefs() {
        player.setRate(1)
        player.setKeepsPitch(true)
        wake.forget()
        let store = UserDefaults.standard
        for key in ["speed", "pitch_lock", FAMAPI.zoneKey, "storiesSeen", Self.entryKey] {
            store.removeObject(forKey: key)
        }
        FAMAPI.forgetCookies()
    }

    // MARK: - DailyFAM

    /// The page, and with it the faces row, the saved bookmarks and Your
    /// playlists - as `loadMyFamFeed` does on the web.
    func loadRails() async {
        loadingRails = true
        defer { loadingRails = false }
        // The rails first, then the faces row, the playlists and the bookmarks
        // (a faster start: the cards are what the listener came for).
        do {
            let data = try await api.railsData()
            if Task.isCancelled { return }
            let page = try FAMAPI.decodeRails(data)
            rails = Self.homeRails(page.sections)
            emptiedRails = []
            // A tile turned down under its Undo stays off a read that lands
            // inside the five seconds (`notInterestedPending`).
            let off = notInterestedIDs.union(heardTileIDs)
            for i in rails.indices where !off.isEmpty {
                let had = !rails[i].topics.isEmpty
                rails[i].topics.removeAll { off.contains($0.id) }
                if had && rails[i].topics.isEmpty { emptiedRails.insert(rails[i].key) }
            }
            tasteSource = page.tasteSource ?? "taste"
            friendFaces = page.friendFaces ?? []
            // Only ever from a fresh answer (`myFamTeams = data.teams || []`):
            // a remembered page's score is never drawn as today's.
            teams = page.teams ?? []
            // The same for the prices (`myFamQuotes = data.quotes || []`).
            quotes = page.quotes ?? []
            railsProblem = ""
            if requestFailed { setOffline(false) }
            // No "Follow X?" from listening either (§886).
            // Remembered only once it has drawn, so a page that fails to
            // draw is never the one an offline open falls back to.
            shelf.rememberFeed(data)
        } catch FAMError.waitlisted {
            stage = .waiting
        } catch {
            // Dropped (signed out meanwhile): nothing to say about it.
            if Task.isCancelled { return }
            // No connection: the last page drawn, with what is on this
            // phone at full brightness and the rest faded.
            let network = error is URLError
            if network || isOffline, let last = shelf.rememberedFeed() {
                setOffline(true)
                rails = Self.homeRails(last.sections)
                for i in rails.indices { rails[i].topics.removeAll { heardTileIDs.contains($0.id) } }
                emptiedRails = []
                tasteSource = last.tasteSource ?? "taste"
                friendFaces = last.friendFaces ?? []
                railsProblem = ""
            } else {
                railsProblem = "Your feed could not load. Search still works — try again in a moment."
            }
        }
        async let faces: Void = loadCircle()
        async let saves: Void = loadSavedTiles()
        // Launch asks for the playlists beside the first feed
        // (`warmPlaylists`); every later read of the page asks again.
        async let lists: Void = refreshHomePlaylists()
        _ = await (faces, saves, lists)
    }

    private func refreshHomePlaylists() async {
        guard feedDrawn, !isOffline else { return }
        // The grid's categories too (`loadMyFamFeed`): one that failed comes back.
        async let cats: Void = mixes.freshenCategories()
        _ = await (mixes.warmPlaylists(), cats)
    }

    /// The rails dailyFAM draws (§998, `HOME_RAILS`): Made for you and
    /// Trending, and a followed topic's own row - whatever an older server,
    /// or a page kept from before, sent.
    static func homeRails(_ sections: [Rail]) -> [Rail] {
        sections.filter { $0.isShelf || Rail.home.contains($0.key) }
    }

    // MARK: - A faster start

    /// The last DailyFAM page this phone drew (`famLastFeed`), shown at
    /// launch while the fresh one is asked - only into an empty page.
    private func showRememberedFeed() {
        guard rails.isEmpty, let last = shelf.rememberedFeed() else { return }
        showRememberedRows()
        rails = Self.homeRails(last.sections)
        tasteSource = last.tasteSource ?? "taste"
        friendFaces = last.friendFaces ?? []
    }

    /// This launch's first feed, asked once, after `/api/auth/me` has
    /// answered: the DailyFAM tab starts it, and anything else that asks
    /// for the first feed waits on the same one.
    @discardableResult
    func startFirstFeed() -> Task<Void, Never> {
        if let feedTask { return feedTask }
        let task = Task { [weak self] in
            guard let self else { return }
            // The remembered page was on screen before the answer (§782).
            let kept = !self.rails.isEmpty
            await self.loadRails()
            if Task.isCancelled { return }
            self.noteLaunch("feed", ok: self.railsProblem.isEmpty && !self.isOffline, fromKept: kept)
            self.feedArrived()
        }
        feedTask = task
        return task
    }

    /// The DailyFAM tab's first look: the feed already asked, or asked now
    /// (after a sign-in, which has no launch feed).
    func firstFeed() async {
        if rails.isEmpty { showRememberedFeed() }
        // Drawn ahead of `/api/auth/me` (§546): the feed still waits for
        // its answer, and is not asked at all if it says signed out or
        // waiting.
        if let whoTask { _ = await whoTask.value }
        guard stage == .ready, api.token != nil else { return }
        await startFirstFeed().value
    }

    /// Signed out (or the account turned out to be gone): the next listener
    /// starts with a feed of their own.
    private func dropFirstFeed() {
        feedTask?.cancel()
        feedTask = nil
        warmTask?.cancel()
        warmTask = nil
        feedDrawn = false
    }

    /// The feed is on screen: the poll may start (MainTabs watches
    /// `feedDrawn`). The other tabs were asked beside it at launch
    /// (`open`); after a sign-in, which has no launch, they are asked now -
    /// at once, with no three-second wait (§782).
    private func feedArrived() {
        guard !feedDrawn else { return }
        feedDrawn = true
        startWarm(reporting: false)
    }

    /// Every tab's first read, started once per launch or sign-in (§782):
    /// from `open()` the moment `/api/auth/me` has answered with this
    /// account, else from the first feed's arrival. `dropFirstFeed` cancels
    /// it and lets the next listener's start. A launch's warm ends by
    /// sending the launch report.
    private func startWarm(reporting: Bool) {
        guard warmTask == nil else { return }
        warmTask = Task { [weak self] in
            await self?.warmBehindFeed()
            if Task.isCancelled { return }
            if reporting { await self?.sendLaunchReport() }
        }
    }

    /// All together, beside the feed (§782; the owner, 12.5: yes to asking
    /// all tabs at once). This reverses "one after another, never
    /// together": the owner's recording showed what that queue does when
    /// the server stalls - Explore, Playlists and yourFAM each waiting on
    /// the read before it, every tab blank for most of a minute. The read
    /// allowance is 60 in 10 s and this is eleven reads, so it is not spent.
    /// What is asked: the AI question's answer and the search settings (so
    /// private search is on from the first search or Go Deeper), the
    /// facets' names (the tuning dial's "Tuning in to …"), the invite link
    /// (a share sheet must open inside the tap), myFAM's playlists,
    /// categories and Explore's Most Played, and yourFAM's page and its numbers
    /// (§750) - so every tab draws at once.
    private func warmBehindFeed() async {
        guard listener != nil, stage == .ready else { return }
        async let asked: Void = warmConsent()
        async let prefs: Void = warmPrefs()
        async let bank: Void = warmVoices()
        async let names: Void = warmVocabulary()
        async let invite: Void = warmInvite()
        async let playlists: Void = warmPlaylists()
        async let categories: Void = warmCategories()
        async let explore: Void = warmExplore()
        async let rails: Void = warmLiveRails()
        async let page: Void = warmProfile()
        async let numbers: Void = warmStats()
        _ = await (asked, prefs, bank, names, invite)
        _ = await (playlists, categories, explore, rails, page, numbers)
    }

    private func warmConsent() async {
        if Task.isCancelled { return }
        if consent.current == nil { await consent.load() }
    }

    private func warmPrefs() async {
        if Task.isCancelled { return }
        if listener?.waitlisted != true, you.prefs == nil { await you.loadPrefs() }
    }

    private func warmVoices() async {
        if Task.isCancelled { return }
        guard listener?.waitlisted != true, voices == nil else { return }
        if let page = try? await api.voices() { voices = page }
    }

    private func warmVocabulary() async {
        if Task.isCancelled { return }
        await mixes.loadVocabulary()
    }

    private func warmInvite() async {
        if Task.isCancelled { return }
        if inviteLink == nil { await loadInviteLink() }
    }

    /// myFAM's playlists: the kept copy on screen first, then the answer.
    private func warmPlaylists() async {
        if Task.isCancelled { return }
        mixes.paintKept()
        let kept = !mixes.mixes.isEmpty
        let ok = await mixes.warmPlaylists()
        noteLaunch("playlists", ok: ok, fromKept: kept)
    }

    private func warmCategories() async {
        if Task.isCancelled { return }
        let kept = mixes.categories != nil || shelf.remembers(OfflineShelf.categoriesFile)
        let ok = await mixes.warmCategories()
        noteLaunch("categories", ok: ok, fromKept: kept)
    }

    /// Explore's Most Played (§740): the device's copy into memory first (§782),
    /// so the tab's first frame has it, then the answer.
    private func warmExplore() async {
        if Task.isCancelled { return }
        mixes.restoreMostPlayed()
        let kept = mixes.keptMostPlayed != nil
        let ok = await mixes.warmMostPlayed()
        noteLaunch("explore", ok: ok, fromKept: kept)
    }

    /// The scores and prices over the playlists (§1001), as the web asks a
    /// second after launch: the playlists do not move down when they land.
    private func warmLiveRails() async {
        if Task.isCancelled { return }
        guard listener?.waitlisted != true, mixes.rails.page == nil else { return }
        let asker = mixes.resets
        guard let answer = try? await api.exploreLive(leagues: []), asker == mixes.resets,
              mixes.rails.page == nil, mixes.rails.filterKeys.isEmpty else { return }
        mixes.rails.page = answer
        seedLiveFollowed(answer.sports.flatMap(\.following) + answer.markets.flatMap(\.following),
                         replacing: true)
    }

    /// yourFAM's page (§750): a first open was blank until it answered.
    /// Only once: a page already in hand is the tab's own to refresh.
    private func warmProfile() async {
        if Task.isCancelled { return }
        guard listener?.waitlisted != true, you.profile == nil else { return }
        let kept = shelf.remembers(OfflineShelf.profileFile)
        await you.loadProfile()
        noteLaunch("profile", ok: you.profileAnswered, fromKept: kept)
    }

    /// yourFAM's numbers for the shown period (§750).
    private func warmStats() async {
        if Task.isCancelled { return }
        guard listener?.waitlisted != true else { return }
        let period = you.statsPeriod
        let kept = shelf.remembers(OfflineShelf.statsFile(period))
        await you.refreshStats()
        noteLaunch("stats", ok: you.statsAnswered.contains(period), fromKept: kept)
    }

    // MARK: - The launch report (§782)

    /// One first read's answer landed: kept once per name, and only until
    /// the report has gone.
    private func noteLaunch(_ name: String, ok: Bool, fromKept: Bool = false) {
        guard !launchReported, !launchSteps.contains(where: { $0.name == name }) else { return }
        let ms = (Date().timeIntervalSince(launchStart) * 1000).rounded()
        launchSteps.append(LaunchStep(name: name, ms: ms, ok: ok, fromKept: fromKept))
    }

    /// The launch as it went, told to the server once (§782,
    /// `FAMAPI.reportLaunch`): after every tab's first read has landed or
    /// failed, and the feed's with them.
    private func sendLaunchReport() async {
        guard !launchReported else { return }
        if let feedTask { await feedTask.value }
        guard !launchReported, !Task.isCancelled, api.token != nil else { return }
        launchReported = true
        var steps: [[String: Any]] = []
        for step in launchSteps {
            let row: [String: Any] = ["name": step.name, "ms": step.ms, "ok": step.ok,
                                      "from_kept": step.fromKept]
            steps.append(row)
        }
        let total = (Date().timeIntervalSince(launchStart) * 1000).rounded()
        await api.reportLaunch(totalMs: total, steps: steps)
    }

    func loadCircle() async {
        guard let data = try? await api.circleData() else { return }
        // An identical answer draws nothing (`rememberLateRow`, §641).
        if data == lastCircleData && circle != nil { return }
        guard let found = try? FAMAPI.decoder.decode(CirclePage.self, from: data) else { return }
        circle = found
        lastCircleData = data
        shelf.rememberRow(data, as: Self.circleFile)
    }

    /// While the waitlist runs an invite is this member's referral link;
    /// otherwise the app's own address is used (`inviteFriends`).
    func loadInviteLink() async {
        // `/api/invite` (§735): the referral link while the waitlist runs,
        // the app's invite door once it is off. An older server: the
        // waitlist's own answer, as before.
        if let link = try? await api.myInvite(), !link.isEmpty { inviteLink = link; return }
        guard let me = try? await api.waitlistMe() else { return }
        if me.waitlist == true, let link = me.referralLink, !link.isEmpty { inviteLink = link }
    }

    /// The words an invite sends, with the link: "Come listen with me on
    /// FAM — I'm @handle." and the referral link or the app's address.
    func inviteText(handle: String) -> String {
        // The server's home (`AUTH.home`), else the address this build talks to.
        let url = inviteLink ?? ((home.isEmpty ? api.base.absoluteString : home) + "/")
        let who = handle.isEmpty ? "" : " \u{2014} I'm @" + handle
        return "Come listen with me on FAM" + who + ". " + url
    }

    /// The faces row as this phone last drew it, painted on
    /// the first frame (`paintRememberedLateRows`, §641); the shelf is this
    /// account's and goes at sign-out.
    private static let circleFile = "last-circle.json"

    private func showRememberedRows() {
        if circle == nil, let data = shelf.rememberedRow(Self.circleFile),
           let found = try? FAMAPI.decoder.decode(CirclePage.self, from: data) {
            circle = found
            lastCircleData = data
        }
    }

    /// The shelf read again for a playlist's hearts (§691, `loadMixSaved`).
    func refreshSavedTiles() async { await loadSavedTiles() }

    private func loadSavedTiles() async {
        // Offline the bookmarks are not drawn and not asked for (`loadTileSaves`).
        if isOffline { return }
        // A read that started before a tap began or settled is dropped, and
        // a tap still in flight wins over any read (§647: `tileSaveSeq`,
        // `tileSavePending`).
        let seq = tileSaveSeq
        guard let keys = try? await api.savedKeys(), seq == tileSaveSeq else { return }
        var now = keys
        for (key, on) in tileSavePending {
            if on { now.insert(key) } else { now.remove(key) }
        }
        savedTiles = now
    }

    /// "Made for you,\nMonday evening" - or "Start here" with no history yet.
    func madeForTitle(multiline: Bool = true) -> String {
        let now = Date()
        let hour = Calendar.current.component(.hour, from: now)
        let part = hour < 12 ? "morning" : hour < 18 ? "afternoon" : "evening"
        // Always the English day name, as the web's own list (`madeForTitle`).
        let weekday = Calendar.current.component(.weekday, from: now)
        let names = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
        let day = names[(weekday - 1 + 7) % 7]
        let lead = (tasteSource == "startup" || tasteSource == "sample") ? "Start here," : "Made for you,"
        return lead + (multiline ? "\n" : " ") + day + " " + part
    }

    /// A rail's heading, as the web draws it (`SECTION_TITLE`).
    func heading(for rail: Rail) -> String {
        if rail.key == "from_history" { return madeForTitle() }
        let known = Self.sectionTitle(rail.key)
        return known.isEmpty ? rail.title : known
    }

    /// `SECTION_TITLE`: "" for a key the web does not name.
    static func sectionTitle(_ key: String) -> String {
        switch key {
        case "world_trending": return "Trending"
        default: return ""
        }
    }

    func isSaved(_ tile: Tile) -> Bool {
        savedTiles.contains("\(tile.query)|\(FAMAPI.minutes(FAMAPI.browseMinutes))")
    }

    /// The card's bookmark (`saveTile`, §641's tile-save B): it lights on
    /// the tap and says so at once; a refusal puts it back and says why.
    func toggleSave(_ tile: Tile) {
        let key = "\(tile.query)|\(FAMAPI.minutes(FAMAPI.browseMinutes))"
        let on = !savedTiles.contains(key)
        if on { savedTiles.insert(key) } else { savedTiles.remove(key) }
        tileSaveSeq += 1
        tileSavePending[key] = on
        if on {
            nowPlaying.say("Saved for Later", action: "Open") { [weak self] in self?.openSaved() }
        } else {
            nowPlaying.snack("Removed from Saved for Later")
        }
        Task {
            do {
                if on {
                    try await api.saveTile(query: tile.query, title: tile.title, source: "myfam")
                } else {
                    try await api.unsaveTile(query: tile.query)
                }
                settleTileSave(key, asked: on, saved: on)
                if on { await api.event("save", topicID: tile.id, text: tile.query) }
            } catch {
                // Put back only if this was the last tap on it.
                if settleTileSave(key, asked: on, saved: !on) {
                    nowPlaying.say(on ? "Could not save that" : "Could not take that off")
                }
            }
        }
    }

    /// A tile's save answered: drawn as the server has it, unless a later
    /// tap on the same tile asked otherwise (its own answer settles it).
    /// True when this answer was the one drawn.
    @discardableResult
    private func settleTileSave(_ key: String, asked: Bool, saved: Bool) -> Bool {
        tileSaveSeq += 1
        guard tileSavePending[key] == asked else { return false }
        tileSavePending[key] = nil
        if saved { savedTiles.insert(key) } else { savedTiles.remove(key) }
        return true
    }

    /// An episode a message carries, by its own length: is it saved?
    func isSaved(query: String, minutes: Double) -> Bool {
        savedTiles.contains("\(query)|\(FAMAPI.minutes(minutes))")
    }

    /// A message card's bookmark (`saveSharedEpisode`): "Saved for Later" /
    /// "Removed from Saved for Later", or "Could not save that".
    /// `source` says where it was saved from: a message's card, or a
    /// playlist row's heart ("myFAM", §691), which also moves the player's
    /// own save when the row is the episode playing.
    func toggleSaved(query: String, minutes: Double, title: String, episode: String = "",
                     source: String = "message") {
        let key = "\(query)|\(FAMAPI.minutes(minutes))"
        let on = savedTiles.contains(key)
        if on { savedTiles.remove(key) } else { savedTiles.insert(key) }
        nowPlaying.noteSaved(query: query, minutes: minutes, on: !on)
        Task {
            do {
                if on {
                    try await api.unsaveShared(query: query, minutes: minutes)
                    nowPlaying.snack("Removed from Saved for Later")
                } else {
                    try await api.saveShared(query: query, minutes: minutes, title: title,
                                             episode: episode, source: source)
                    nowPlaying.say("Saved for Later", action: "Open") { self.openSaved() }
                }
            } catch {
                if on { savedTiles.insert(key) } else { savedTiles.remove(key) }
                nowPlaying.noteSaved(query: query, minutes: minutes, on: on)
                nowPlaying.say("Could not save that")
            }
        }
    }

    /// A shared episode's Listen (`playSharedEpisode`): the sender's exact
    /// episode when the message names one, else the question.
    /// `privately` (12.1.26 packet, held down on a friend's episode:
    /// "Listen as a private search"): played as a Private search plays -
    /// no play recorded, no history, shown to nobody (`private-search`).
    func playShared(query: String, minutes: Double, title: String, episode: String,
                    privately: Bool = false) {
        guard !query.isEmpty else { return }
        var ep = Episode(key: EpisodeKey(query: query, minutes: minutes),
                         title: title.isEmpty ? query : title, surface: "other")
        ep.episodeID = episode
        ep.isPrivate = privately
        play(ep)
    }

    /// "Not interested" from a card's ⋯ (§499, §641's remove-tile B): the
    /// tile leaves every rail and any open View more at once; "Got it —
    /// you’ll see less like this" with Undo for 5 s, and `not_interested`
    /// is recorded only when the line goes (`tileNotInterested`). Undo puts
    /// the tile back where it was.
    func notInterested(_ tile: Tile) {
        var places: [(key: String, index: Int)] = []
        // The tile folds away and the others close in (round three's
        // `remove-tile` B); Undo brings it back on the same curve.
        withAnimation(Animation.tileGap) {
            for i in rails.indices {
                guard let at = rails[i].topics.firstIndex(where: { $0.id == tile.id }) else { continue }
                places.append((key: rails[i].key, index: at))
                rails[i].topics.removeAll { $0.id == tile.id }
                if rails[i].topics.isEmpty { emptiedRails.insert(rails[i].key) }
            }
            notInterestedIDs.insert(tile.id)
        }
        let text = tile.query.isEmpty ? tile.title : tile.query
        nowPlaying.undoLine("Got it — you’ll see less like this", undo: { [weak self] in
            guard let self else { return }
            withAnimation(Animation.tileGap) {
                self.notInterestedIDs.remove(tile.id)
                for place in places {
                    guard let r = self.rails.firstIndex(where: { $0.key == place.key }),
                          !self.rails[r].topics.contains(where: { $0.id == tile.id }) else { continue }
                    self.rails[r].topics.insert(tile, at: min(place.index, self.rails[r].topics.count))
                    self.emptiedRails.remove(place.key)
                }
            }
        }, commit: { [weak self] in
            guard let self else { return }
            await self.api.event("not_interested", topicID: tile.id, text: text)
        })
    }

    func addToQueue(_ tile: Tile) {
        if isDemo && tile.playable != true {  // §849, the web's `playRefused`
            nowPlaying.say(AppModel.demoOnlySearch)
            return
        }
        // It flies from the card whose ⋯ queued it, when that is on screen.
        nowPlaying.addToQueue(episode(for: tile), from: PlayerMotion.shared.tiles[tile.id])
    }

    func episode(for tile: Tile) -> Episode {
        var ep = Episode(key: EpisodeKey(query: tile.query, minutes: FAMAPI.browseMinutes),
                         title: tile.title, surface: "myfam", topicID: tile.id,
                         picture: api.picture(tile.thumb))
        // Its team logos, drawn at once rather than after the card (§822).
        ep.logos = tile.logos
        return ep
    }

    /// Search DailyFAM: an episode somebody else made, replayed.
    /// A replay (`cachedOnly`, so no history row, as `historySurface`),
    /// titled by its question when it has no title (`playMyFamSearch`).
    func playCatalog(_ item: CatalogEpisode) {
        startPlaying(catalogEpisode(item), cachedOnly: true)
    }

    /// A catalogue row as played or queued: a replay only (`cachedOnly`).
    func catalogEpisode(_ item: CatalogEpisode) -> Episode {
        var ep = Episode(key: EpisodeKey(query: item.query, minutes: item.minutes),
                         title: item.title.isEmpty ? item.query : item.title, surface: "",
                         picture: api.picture(item.thumb ?? ""))
        ep.cachedOnly = true
        return ep
    }

    /// Search DailyFAM's tap closed the list for the player: it comes back
    /// once the player or the loading screen has gone and nothing else
    /// (the limit screen, "Which one do you mean?") stands in its place.
    @Published var catalogReturn = false

    func catalogShouldReturn() -> Bool {
        guard catalogReturn, !loading.visible, !showPlayer else { return false }
        guard limitReached == nil, readingAsk == nil else { return false }
        catalogReturn = false
        return true
    }

    // MARK: - Playing

    /// A DailyFAM tile: written ahead, at the browse length (`op-taste-scoring`),
    /// behind DailyFAM's wait (§592, `startBankTopic`): no steps, audio
    /// never held. `railKey` is the rail the card was tapped on.
    /// `faces` is the face book of the page the card is on, so the player
    /// draws the tile's friends at once (§543); none leaves it to ask.
    /// §849: in a table demo only a search makes an episode. A tile plays
    /// when the server says its audio is already kept; the rest are titles
    /// and pictures, and a tap says where to go instead of waking the voice.
    static let demoOnlySearch = "Search for anything to hear an episode made for you"

    /// `fromMatchup`: pressed on a game's matchup page, whose wait is its
    /// two teams (§1026, the web's `loaderGame`).
    func play(_ tile: Tile, railKey: String = "", faces: [FriendFace] = [], fromMatchup: Bool = false) {
        if isDemo && tile.playable != true {
            nowPlaying.say(AppModel.demoOnlySearch)
            return
        }
        if isOffline && !isKept(tile) {
            nowPlaying.say("You\u{2019}re offline, and this one isn\u{2019}t on your device yet")
            return
        }
        if !faces.isEmpty { noteTileFaces(tile, faces: faces) }
        // Not marked here: half heard marks it (§837, `markTileHeard`).
        var ep = Episode(key: EpisodeKey(query: tile.query, minutes: FAMAPI.browseMinutes),
                         title: tile.title, surface: "myfam", topicID: tile.id,
                         picture: api.picture(tile.thumb))
        // Its team logos, drawn at once rather than after the card (§822).
        ep.logos = tile.logos
        let waiting = (fromMatchup ? gameDial(for: tile) : nil) ?? dial(for: tile, railKey: railKey)
        startPlaying(ep, dial: waiting)
        // No picture on the tile (a game card): the player's own, asked for
        // once, and the wait develops onto it (§886, the web's
        // `/api/episode/card` in `paintLoadingVariant`).
        if waiting.picture == nil && !waiting.game {
            let api = self.api, loading = self.loading, key = ep.key, title = ep.title
            Task { @MainActor in
                guard let card = try? await api.card(key, title: title, episode: ""),
                      let url = api.picture(card.thumb ?? "") else { return }
                loading.adoptPicture(url, title: waiting.title)
            }
        }
    }

    /// A tile's friends who listened, resolved against its page's face
    /// book and kept by its id for the player (§543, `myFamTopics`).
    func noteTileFaces(_ tile: Tile, faces: [FriendFace]) {
        var shown: [FriendFace] = []
        for i in tile.friendsFaces where faces.indices.contains(i) {
            shown.append(faces[i])
        }
        if shown.isEmpty {
            nowPlaying.tileFriends[tile.id] = nil
            return
        }
        let count = max(shown.count, tile.friendsListened)
        nowPlaying.tileFriends[tile.id] = NowPlayingModel.PlayerFriends(count: count, faces: shown)
    }

    /// **Play all on a rail** (§543, `playRailAll`): the first tile plays
    /// exactly as a tap on it does (the dial, the browse length) and the
    /// rest of the rail goes into the ordinary queue behind it, marked
    /// `fromRail`, so the full player plays each straight after the last,
    /// the Queue shows them and each can be taken out. Like a category's
    /// Play all, a second Play all replaces what the first queued, anything
    /// else starting ends it (`startPlaying` → `dropCategoryQueue`), and
    /// what the listener queued themselves stays. Offline, only what is on
    /// this phone. (The web's guest rule - only tiles already made - has
    /// nothing to act on here: the app is an account's alone.)
    func playRailAll(_ railKey: String) {
        let all = rails.first(where: { $0.key == railKey })?.topics ?? []
        var tiles: [Tile] = []
        for t in all {
            if t.id.isEmpty || t.query.isEmpty { continue }
            if isDemo && t.playable != true { continue }
            if isOffline && !isKept(t) { continue }
            tiles.append(t)
        }
        guard let first = tiles.first else {
            if isDemo && !all.isEmpty { nowPlaying.say(AppModel.demoOnlySearch); return }
            nowPlaying.say(isOffline ? "None of these are on your device yet" : "Nothing to play here yet")
            return
        }
        // A second Play all replaces what the first (or a category) queued.
        nowPlaying.dropCategoryQueue()
        for t in tiles { noteTileFaces(t, faces: friendFaces) }
        play(first, railKey: railKey)
        var rest: [Episode] = []
        for t in tiles.dropFirst() {
            // `title: t.title || t.query`, as the web's queue entry.
            var ep = episode(for: t)
            if ep.title.isEmpty { ep.title = t.query }
            rest.append(ep)
        }
        nowPlaying.replaceRailQueue(rest)
    }

    /// What DailyFAM's wait shows (§592, `paintLoadingVariant("daily")`):
    /// the heading of the rail the tile is on, its picture, its title, and
    /// up to three friends who listened - kept for it by `noteTileFaces`,
    /// so with none the picture develops instead.
    func dial(for tile: Tile, railKey: String) -> LoadingModel.Dial {
        var key = ""
        let holds: (Rail) -> Bool = { rail in rail.topics.contains(where: { other in other.id == tile.id }) }
        // The first rail holding the tile, in the page's order, whichever
        // one was tapped - as the web finds it in `railTiles`.
        if let found = rails.first(where: holds) {
            key = found.key
        }
        let heading = key == "from_history" ? madeForTitle(multiline: false) : Self.sectionTitle(key)
        var title = tile.title
        if title.hasSuffix(" \u{00B7} today") { title = String(title.dropLast(" \u{00B7} today".count)) }
        let friends = nowPlaying.tileFriends[tile.id]
        let faces = Array((friends?.faces ?? []).prefix(3))
        var out = LoadingModel.Dial(heading: heading, picture: api.picture(tile.thumb), title: title,
                                    faces: faces,
                                    friendsLine: faces.isEmpty ? ""
                                        : Self.friendsListenedLine(faces, count: friends?.count ?? faces.count),
                                    ready: tile.cached)
        if let card = tile.card, !card.home.isEmpty, !card.away.isEmpty {
            out.teams = [card.away, card.home]
            out.teamLogos = [api.picture(card.awayLogo), api.picture(card.homeLogo)]
        }
        return out
    }

    /// **A game heard from its matchup page** (§1026, `loaderGameHTML`): one
    /// wait for every sport - its two logos and "Home vs Away", the sides in
    /// the same order, and no rail, friends or painting, which only some
    /// games have. nil for a tile that names no two sides.
    func gameDial(for tile: Tile) -> LoadingModel.Dial? {
        guard let card = tile.card, !card.home.isEmpty, !card.away.isEmpty else { return nil }
        var out = LoadingModel.Dial(heading: "", picture: nil, title: card.home + " vs " + card.away,
                                    ready: tile.cached)
        out.game = true
        out.teams = [LiveCardText.teamShort(card.home, card.homeAbbr),
                     LiveCardText.teamShort(card.away, card.awayAbbr)]
        out.teamLogos = [api.picture(card.homeLogo), api.picture(card.awayLogo)]
        return out
    }

    /// "Maya listened", "Maya and Jordan listened", "Maya, Jordan and 4
    /// others listened" (the web's `friendsListenedLine`).
    static func friendsListenedLine(_ faces: [FriendFace], count: Int) -> String {
        // The web's `f.name || (f.handle ? "@" + f.handle : "A friend")`.
        let names = faces.map { face -> String in
            if !face.name.isEmpty { return face.name }
            if let handle = face.handle, !handle.isEmpty { return "@" + handle }
            return "A friend"
        }
        let n = max(faces.count, count)
        guard let first = names.first else { return "" }
        if n <= 1 { return first + " listened" }
        if n == 2 && names.count >= 2 { return names[0] + " and " + names[1] + " listened" }
        let shown = Array(names.prefix(2))
        let rest = n - shown.count
        return shown.joined(separator: ", ") + " and \(rest) " + (rest == 1 ? "other" : "others") + " listened"
    }

    /// A sample on the waiting screen: a replay, nothing written.
    func playSample(_ tile: Tile) {
        let request = api.sampleAudio(query: tile.query)
        var made = Episode(key: EpisodeKey(query: tile.query, minutes: FAMAPI.browseMinutes),
                           title: tile.title, surface: "", picture: api.picture(tile.thumb))
        made.logos = tile.logos
        let ep = made
        let go = { [weak self] in
            guard let self else { return }
            self.nowPlaying.leaving()
            self.pending = ep
            self.loading.start(ask: { nil })
            self.player.play(title: tile.title, picture: ep.picture, request: request,
                             minutes: FAMAPI.browseMinutes, holdStart: true)
        }
        lastPlay = go
        go()
    }

    // MARK: - searchFAM

    /// What search reads at launch: the private switch and the voice bank.
    func loadSearchSettings() async {
        await you.loadPrefs()
        if let page = try? await api.voices() { voices = page }
    }

    /// The lock or Settings (`setPrivateSearch`): painted at once, saved
    /// with the account, "Could not save that" if it was not. The toast is
    /// where what it does is said (11.16 notes: no note under the bubbles).
    func setPrivateSearch(_ on: Bool) {
        privateSearch = on
        privateSearchSeq += 1
        let mine = privateSearchSeq
        nowPlaying.say(on ? "Private search on \u{00B7} kept out of history and feeds" : "Private search off")
        Task {
            if !(await you.savePreference(["private_search": on])) {
                // Refused: the lock and the Settings row flip back, unless
                // a later tap has moved them since (§645, §647).
                if mine == privateSearchSeq { privateSearch = !on }
                nowPlaying.say("Could not save that")
            }
        }
    }

    /// Every tap on private search, so only the last one's refusal moves it.
    private var privateSearchSeq = 0

    /// The voice searches are spoken in (`voiceItem`): a pick on the search
    /// page is for the next search (`voice_picked`, §447); one in Settings is
    /// a standing choice. Kept on the server either way.
    func chooseVoice(_ id: String, fromSettings: Bool) {
        if !fromSettings { voicePicked = true }
        if let page = voices {
            if id == (page.selected ?? "") { return }
            voices = VoicesPage(selected: id, voices: page.voices)
        }
        Task {
            try? await api.chooseVoice(id)
            await you.loadSettings()
        }
    }

    /// The voice a search is sent in: the listener's choice, else none (the
    /// server's own default).
    var searchVoice: String { voices?.selected ?? "" }

    /// A search: the listener's own words, so the AI question comes first
    /// (5.1.2(i), `consent.py`) - asked before the tap's wait, never inside it
    /// (`sendSearch`). `query` is asked, `title` (every spelling fixed) is
    /// the provisional title until the writer's lands. With only an
    /// attachment, the fixed summarise question, titled with its name.
    /// Returns whether it was sent, so the box and the chips clear.
    @discardableResult
    func sendSearch(query: String, title: String, minutes: Double, typed asked: String = "") async -> Bool {
        guard await consent.ensure() else {
            loading.closeEarly()
            return false
        }
        if attachments.pending {
            loading.closeEarly()
            nowPlaying.say("Still reading that attachment")
            return false
        }
        let attach = attachments.ids
        var question = query.trimmingCharacters(in: .whitespacesAndNewlines)
        let typed = !question.isEmpty
        if !typed && !attach.isEmpty { question = AttachModel.summarise }
        // Nothing typed and nothing attached: the web's demo episode
        // (`generate("spacex")`), its curated title, at the search's Length.
        guard !question.isEmpty else {
            play(Episode(key: EpisodeKey(query: Self.demoQuestion, minutes: minutes),
                         title: Self.demoQuestion, surface: "search",
                         picture: nil, titleOverridden: true))
            return true
        }
        let shown: String
        if !typed && !attach.isEmpty {
            shown = attachments.firstName
        } else {
            shown = NowPlayingModel.titleFromPrompt(title.isEmpty ? question : title)
        }
        var ep = Episode(key: EpisodeKey(query: question, minutes: minutes),
                         title: shown, surface: "search",
                         picture: nil, titleOverridden: !attach.isEmpty)
        ep.attach = attach
        ep.isPrivate = privateSearch
        // What someone searches is the clearest statement of interest they
        // make - unless it is private.
        let asked = question
        if !privateSearch { Task { await api.event("search", text: asked) } }
        // Kept for a Cancel to put back, then the attachment goes with the
        // question it belonged to.
        searchAsked = AskedSearch(text: asked.isEmpty ? query : asked, slots: attachments.items,
                                  query: question)
        attachments.clear()
        play(ep)
        return true
    }

    /// Cancel's way back to the bar (`restoreAskedSearch`).
    private func restoreAskedSearch() {
        guard let asked = searchAsked else { return }
        searchAsked = nil
        searchRestore = asked
    }

    /// A trending search is a search (`runTrendSearch`): the same question
    /// at the length its episode was written for, so it lands on the
    /// episode already written; private when private search is on.
    func playTrending(_ t: TrendingSearch, minutes chosen: Double) {
        // `exploreMinutes: t.minutes || 0`: with none of its own, the length
        // the search page has chosen.
        var ep = Episode(key: EpisodeKey(query: t.query, minutes: t.minutes > 0 ? t.minutes : chosen),
                         title: t.label, surface: "search",
                         picture: nil, titleOverridden: !t.title.isEmpty)
        ep.isPrivate = privateSearch
        if !privateSearch { Task { await api.event("search", text: t.query) } }
        play(ep)
    }

    /// `wakeShouldRun`, apart from the app being in front: in the app, no
    /// voice search, no episode playing or being made.
    private var wakeMayListen: Bool {
        guard stage == .ready, entry == nil, listener != nil else { return false }
        if voiceSearch.isOpen || storyDictating || storyEditing || owedActivation != nil { return false }
        if loading.visible || player.playing { return false }
        return true
    }

    /// `wakeUp`: heard. Voice search is drawn over searchFAM, and its X says
    /// it goes back there, so searchFAM is what is under it - the player or
    /// a social screen closes first.
    private func wakeHeard(_ rest: String) {
        let go: () -> Void = { [weak self] in
            guard let self else { return }
            self.tabRequest = .search
            self.openVoiceSearch(seed: rest)
        }
        if showPlayer {
            showPlayer = false
            Task { @MainActor in
                // The player's shrink (340 ms) and its cover gone.
                try? await Task.sleep(nanoseconds: 420_000_000)
                go()
            }
        } else {
            social.closeCover(go)
        }
    }

    /// The mic: voice search opens and listens at once. Whatever is playing
    /// pauses while the microphone has the audio. `seed` is what followed
    /// "hey FAM".
    func openVoiceSearch(seed: String = "") {
        guard VoiceSearchModel.available else {
            nowPlaying.say("This phone can't turn speech into a search")
            return
        }
        wake.stop(restore: false)
        if player.playing {
            player.pause()
            resumeAfterVoice = true
        } else {
            resumeAfterVoice = false
        }
        voiceSearch.present(seed: seed)
    }

    /// A voice search was sent: what was playing stays paused for it.
    func voiceSearchSent() {
        resumeAfterVoice = false
    }

    /// Cancel from the loading screen's X: the episode is not wanted.
    func cancelLoading() {
        cancelSeq += 1
        loading.stop()
        pending = nil
        player.stop()
        nowPlaying.say("Cancelled")
        // The question and its attachments back in the bar (§643).
        restoreAskedSearch()
    }

    /// The mini player's X: stop it (`transport`).
    func stopEpisode() {
        nowPlaying.stopped()
        player.stop()
    }

    /// Every play: the loading screen first, the audio held behind it, the
    /// player opened when the five steps are done (`search-no-cover`). A
    /// typed follow-up asks the AI question first, like a search.
    func play(_ ep: Episode, resumeAt: Double = 0) {
        // "Hey FAM" never listens while an episode is being made (§158).
        wake.stop()
        if ep.own && consent.current?.given != true {
            Task {
                guard await consent.ensure() else { return }
                startPlaying(ep, resumeAt: resumeAt, cachedOnly: ep.cachedOnly)
            }
            return
        }
        // A queued category episode stays a replay (`cachedOnly`).
        startPlaying(ep, resumeAt: resumeAt, cachedOnly: ep.cachedOnly)
    }

    private func startPlaying(_ ep: Episode, resumeAt: Double = 0, cachedOnly: Bool = false,
                              glide: LoadingModel.Glide? = nil, dial: LoadingModel.Dial? = nil) {
        // Something started on its own: whatever an ended episode held for
        // the vibe editor is not "next" any more (§550, `generate`).
        nowPlaying.heldForVibe = nil
        // Any other episode: a Cancel has nothing of the search to put back.
        if let asked = searchAsked, !ep.key.query.hasPrefix(asked.query) { searchAsked = nil }
        // A playlist's own episode, and a Go Deeper detour off it, keep the
        // playlist; anything else started on the player ends it - a search,
        // a tile, What's next, a shared episode, the Queue, a category (§519).
        let interrupting = noteInterruption(by: ep)
        if !keepsPlaylist(ep) { mixPlay = nil }
        // Something else started: the rest of a category's list is not this
        // episode's "next" (§500 review). The Queue and the category keep it.
        if !ep.queued && !ep.fromCategory { nowPlaying.dropCategoryQueue() }
        self.resumeAt = resumeAt
        lastGlide = glide
        lastDial = dial
        // Which reading of a name is asked on any tap that may write an
        // episode, never on a replay (§426).
        let askReading = !cachedOnly && ep.episodeID.isEmpty
        // The voice is sent only for a search (§147), and "picked" once, on
        // the next search after a pick (§447).
        let searched = ep.surface == "search"
        let voice = searched ? searchVoice : ""
        let picked = searched && voicePicked
        if searched { voicePicked = false }
        let request = api.audio(query: ep.key.query, minutes: ep.key.minutes, surface: ep.surface,
                                topicID: ep.topicID, context: ep.key.context, own: ep.own,
                                cachedOnly: cachedOnly, episode: ep.episodeID,
                                reading: ep.key.reading, askReading: askReading,
                                voice: voice, voicePicked: picked,
                                isPrivate: ep.isPrivate, attach: ep.attach,
                                mix: ep.mixID, heard: ep.heardID)
        let api = self.api
        let go = { [weak self] in
            guard let self else { return }
            // A playlist's episode a Go Deeper only interrupts is not
            // skipped: it comes back where it was (the owner's call).
            self.nowPlaying.leaving(reportSkip: !interrupting)
            self.nowPlaying.watchTitle(ep)
            self.showPlayer = false
            self.pending = ep
            self.lastAsked = ep
            // Offline, and this one is on the phone: no steps to check off,
            // the kept samples played (`fromDevice` on the web).
            if self.isOffline && ep.attach.isEmpty && self.shelf.has(ep.key) {
                self.playFromShelf(ep, glide: glide, dial: dial)
                return
            }
            self.playingFromDevice = false
            self.loading.start(ask: {
                try? await api.progress(query: ep.key.query, minutes: ep.key.minutes,
                                        surface: ep.surface, topicID: ep.topicID,
                                        context: ep.key.context, reading: ep.key.reading)
            }, glide: glide, dial: dial)
            self.player.play(title: ep.title, picture: ep.picture, request: request,
                             minutes: ep.key.minutes, holdStart: true)
            // Kept on this phone once all of it has arrived, so it plays
            // offline next time - never an attachment's (the listener's own
            // document), exactly as the web's `keepWhenWhole`.
            self.keepWatch = ep.attach.isEmpty ? (token: self.player.playToken, episode: ep) : nil
        }
        lastPlay = go
        go()
    }

    /// A resumed episode jumps to where it was left once that much has
    /// arrived (`pendingResumeSeek`).
    private func seekWhenArrived() {
        let at = resumeAt
        resumeAt = 0
        guard at > 0 else { return }
        // As long as it takes, while this episode is the one playing
        // (`pendingResumeSeek`): another play, a stop or a failure ends it.
        let token = player.playToken
        nowPlaying.seekingPlay = token
        Task {
            defer { if nowPlaying.seekingPlay == token { nowPlaying.seekingPlay = nil } }
            while player.playToken == token {
                if player.seekLimit >= at { player.seek(to: at); return }
                if player.complete { player.seek(to: min(at, player.seekLimit)); return }
                if player.phase == .failed || player.phase == .idle { return }
                try? await Task.sleep(nanoseconds: 250_000_000)
            }
        }
    }

    /// The server said no. The AI question is asked and the episode tried
    /// again on a yes; the waitlist moves the app to its waiting screen.
    private func refused(_ error: FAMError) -> Bool {
        // A front-door sample refused is that sample's failure, said under
        // its card; nothing else moves.
        if !sampleQuery.isEmpty || !shareQuery.isEmpty { return false }
        switch error {
        case .consentRequired:
            loading.stop()
            consent.forget()
            let retry = lastPlay
            Task {
                if await consent.ensure() { retry?() }
            }
            return true
        case .waitlisted:
            loading.stop()
            stage = .waiting
            showPlayer = false
            return true
        case .signedOut:
            loading.stop()
            showPlayer = false
            if demoWasLost() { return true }
            api.token = nil
            forgetEverything()
            return true
        case let .refused(status, _) where status == 409 && !(pending?.episodeID.isEmpty ?? true):
            // The sender's episode is no longer kept (`askIfGone`): the
            // question is asked instead, as a message always played before §288.
            guard var again = pending else { return false }
            again.episodeID = ""
            loading.stop()
            // A resumed episode (Recently listened, a playlist's after a detour) still
            // goes back to where it was, behind the same loading screen.
            if again.own {
                play(again, resumeAt: resumeAt)
            } else {
                startPlaying(again, resumeAt: resumeAt, cachedOnly: again.cachedOnly,
                             glide: lastGlide, dial: lastDial)
            }
            return true
        case let .refused(status, _) where status == 300 && (player.refusal?.readings?.count ?? 0) > 1:
            // A name that means two things (§426): which one, then the same
            // episode again with the reading chosen (`askReading`).
            guard let ep = pending ?? lastAsked else { return false }
            loading.stop()
            pending = nil
            showPlayer = false
            let readings = Array((player.refusal?.readings ?? []).prefix(4))
            readingAsk = ReadingAsk(question: ep.key.query, readings: readings, episode: ep)
            // Exactly one of them is a team they follow: that one, unasked
            // (§1032, the web's `askReading`).
            if let chosen = player.refusal?.chosen, !chosen.isEmpty { answerReading(chosen) }
            return true
        case let .refused(status, _) where status == 429 && player.refusal?.refusedBy == "quota"
            && player.refusal?.quota != nil:
            // An allowance running out is not a failure to generate: the
            // limit screen, in the server's words, and the playlist is over
            // - the next would be refused the same way (`endMixQueue`).
            loading.stop()
            pending = nil
            mixPlay = nil
            showPlayer = false
            limitReached = player.refusal?.quota
            return true
        case let .refused(status, message):
            // An allowance running out (429, `X-FAM-Quota`) or a plan that
            // does not cover it (402): the next item would be refused the
            // same way, so the playlist is over (`endMixQueue`), said in
            // the server's own sentence. The player still shows why.
            if (status == 429 || status == 402) && mixPlay != nil {
                mixPlay = nil
                if !message.isEmpty { nowPlaying.say(message) }
            }
            return false
        default:
            return false
        }
    }

    /// Anything else that would not play (`onGenerationFailed`): said in the
    /// server's words, else "Could not generate that briefing".
    private func generationFailed() {
        loading.stop()
        pending = nil
        // Not asked again: nothing for a later Cancel to put back.
        searchAsked = nil
        // With the player on screen, back first (`onGenerationFailed`).
        showPlayer = false
        let words = player.failureWords
        nowPlaying.say(words.isEmpty ? "Could not generate that briefing" : words)
    }

    /// The listener's answer to "Which one do you mean?": the choice joins
    /// the question - "how did United do (Manchester United)" - so saving,
    /// sharing and history name it as they name any question (§432), and the
    /// same episode is asked again. Cancel (nil) leaves it unplayed.
    func answerReading(_ choice: String?) {
        guard let ask = readingAsk else { return }
        readingAsk = nil
        guard let choice, !choice.isEmpty else {
            // Cancel puts the question back in the bar (§643).
            restoreAskedSearch()
            return
        }
        var ep = ask.episode
        let asked = ep.key.query
        if !asked.hasSuffix("(" + choice + ")") { ep.key.query = asked + " (" + choice + ")" }
        ep.key.reading = choice
        play(ep)
    }
}

/// A search as it was sent: the words in the bar, its attachments, and the
/// question the episode was asked as.
struct AskedSearch: Equatable {
    let text: String
    let slots: [AttachSlot]
    let query: String
}

/// "Which one do you mean?": the question asked and the server's readings.
struct ReadingAsk: Equatable {
    let question: String
    let readings: [String]
    let episode: Episode
}

// MARK: - myFAM: a mix playing as a playlist (§134)

extension AppModel {
    /// Open one of your mixes from anywhere: the myFAM tab, its page.
    func openMix(_ id: String) {
        tabRequest = .myfam
        // Back from it is back to the playlists (§691).
        mixes.playfamTab = .mixes
        mixFromDaily = false
        mixPath = [.mix(id)]
        showPlayer = false
    }

    /// A tile of dailyFAM's "Your playlists": the same page, and Back is
    /// dailyFAM.
    func openHomeMix(_ id: String) {
        openMix(id)
        mixFromDaily = true
    }

    /// myFAM's playlists from anywhere (`openPlayFAM('mixes')`): yourFAM's
    /// playlists number (§727) - the list itself, no mix opened on it.
    func openPlaylists() {
        tabRequest = .myfam
        // Looking at the list: the morning's dot goes too.
        mixes.arrived()
        mixFromDaily = false
        mixPath = []
        showPlayer = false
    }

    /// New playlist from dailyFAM (§998, `makeHomeMix`): myFAM's own
    /// screen for it. Its X, and Back from the playlist it makes, are
    /// dailyFAM again (`closeMixPage` → `goBack`, §1004).
    func newPlaylist() {
        tabRequest = .myfam
        mixes.playfamTab = .mixes
        mixFromDaily = true
        mixPath = [.new]
        showPlayer = false
    }

    /// Somebody else's public mix from anywhere (a profile's Mixes tile):
    /// the myFAM tab, its public page.
    func openPublicMix(_ id: String, fromLink: Bool = false) {
        linkedPublicMix = fromLink ? id : ""
        tabRequest = .myfam
        mixes.playfamTab = .mixes
        mixFromDaily = false
        exploreFromDaily = false
        mixPath = [.publicMix(id)]
        showPlayer = false
    }

    /// Play a mix in today's order (§616, `mix.playOrder`: best stories
    /// first, a new order every day), from one of its items when one is
    /// given, round to the ones before it (`startMixQueue`); `listed` plays
    /// the owner's order instead ("or play all from the top"). Somebody
    /// else's public mix plays the same way.
    func playMix(_ mix: Mix, from itemID: String? = nil, listed: Bool = false) {
        if isDemo { nowPlaying.say(AppModel.demoOnlySearch); return }
        guard !mix.items.isEmpty else { nowPlaying.say("Add a topic first"); return }
        // A watched topic with nothing new has no episode today (§706).
        if let itemID, let item = mix.items.first(where: { $0.id == itemID }), item.quiet {
            nowPlaying.say("Nothing new on " + (item.title.isEmpty ? "this" : item.title) + " yet")
            return
        }
        let sequence = listed ? mix.items.indices.filter { !mix.items[$0].quiet } : mix.playOrder
        guard !sequence.isEmpty else { nowPlaying.say("Nothing new on these topics yet"); return }
        let start = itemID.flatMap { id in sequence.firstIndex { mix.items[$0].id == id } } ?? 0
        let order = Array(sequence[start...]) + Array(sequence[..<start])
        mixPlay = MixPlaylist(mixID: mix.id, name: mix.name, items: mix.items, order: order, pos: 0,
                              mine: mixes.mix(mix.id) != nil)
        playMixItem()
    }

    /// "Start with what changed" (Q5, §545, `playWhatChanged`): the items
    /// that changed since this listener last heard them first, in the mix's
    /// own order, then the rest in theirs. Nothing changed: from the top.
    func playMixChangedFirst(_ mix: Mix) {
        if isDemo { nowPlaying.say(AppModel.demoOnlySearch); return }
        guard !mix.items.isEmpty else { nowPlaying.say("Add a topic first"); return }
        var first: [Int] = []
        var rest: [Int] = []
        // Each half in today's order (§616).
        for index in mix.playOrder {   // quiet topics are not in it (§716)
            if mix.items[index].since != nil {
                first.append(index)
            } else {
                rest.append(index)
            }
        }
        guard !first.isEmpty else { playMix(mix); return }
        mixPlay = MixPlaylist(mixID: mix.id, name: mix.name, items: mix.items, order: first + rest, pos: 0,
                              mine: mixes.mix(mix.id) != nil)
        playMixItem()
    }

    /// One item, as today's edition, behind the glide (`playMixItem`). Each
    /// play gets a key of its own (`mixPlay.key`): an end, a skip or a
    /// failure arriving for anything else moves nothing.
    private func playMixItem() {
        guard var list = mixPlay, let item = list.current else { return }
        list.key = UUID().uuidString
        mixPlay = list
        let (words, dated) = MixPlaylist.prompt(item)
        var ep = Episode(key: EpisodeKey(query: words, minutes: item.minutes),
                         // Today's episode by its own name once written (§570).
                         title: !item.episodeTitle.isEmpty ? item.episodeTitle
                             : (dated ? item.title + " · today" : item.title),
                         surface: "dailyfam",
                         topicID: (item.custom || item.follow) ? "" : item.id)
        ep.mixKey = list.key
        ep.mixID = list.mixID
        let glide = LoadingModel.Glide(mixName: list.name,
                                       titles: list.order.map { list.items[$0].title },
                                       pos: list.pos, played: list.played,
                                       first: list.pos == 0,
                                       pictures: list.order.map { api.picture(list.items[$0].picture) })
        // Any mix played - somebody else's public one too - keeps it out of
        // dormancy (`playMixItem`: `noteMixOpen(mixPlay.id, true)`).
        if !list.mixID.isEmpty {
            // Played is no longer new (§550).
            mixes.notePlayed(list.mixID)
            Task { await api.noteMixOpen(list.mixID, played: true) }
        }
        startPlaying(ep, glide: glide)
    }

    /// The playlist a follow-up of `base` is a detour of (`mixDetourFor`):
    /// the playlist's own episode, or a follow-up already on its detour.
    func detour(for base: Episode) -> String {
        guard let list = mixPlay, !list.key.isEmpty else { return "" }
        return (base.mixKey == list.key || base.mixDetour == list.key) ? list.key : ""
    }

    /// Whether starting `ep` leaves the playlist playing (§519): only its
    /// own episode and a detour off it do.
    private func keepsPlaylist(_ ep: Episode) -> Bool {
        guard let list = mixPlay, !list.key.isEmpty else { return false }
        return ep.mixKey == list.key || ep.mixDetour == list.key
    }

    /// A detour starting off the playlist's own episode part way through
    /// keeps where that episode was, so it can resume there (the owner's
    /// call: Go Deeper only interrupts the playlist - it never skips one).
    /// An episode already finished keeps nothing: the playlist then carries
    /// on with the next. Nested follow-ups keep the first interruption.
    /// True when it kept one: that episode is paused for the detour, not
    /// skipped.
    @discardableResult
    private func noteInterruption(by ep: Episode) -> Bool {
        guard var list = mixPlay, !list.key.isEmpty, ep.mixDetour == list.key,
              let current = nowPlaying.episode, current.mixKey == list.key else { return false }
        let midway = player.phase == .playing || player.phase == .buffering || player.phase == .paused
        var kept = false
        if midway && player.position > 0 {
            list.interrupted = InterruptedItem(episode: current, episodeID: player.episodeID,
                                               position: player.position)
            kept = true
        } else {
            list.interrupted = nil
        }
        mixPlay = list
        return kept
    }

    /// An episode ended: for the playlist's own episode, the playlist's
    /// next; for a detour off it, back to the interrupted episode (or the
    /// next, if it had finished); else nothing (false lets the queue, or
    /// What's next, carry on).
    func mixItemEnded(_ ep: Episode) -> Bool {
        guard var list = mixPlay, !list.key.isEmpty else { return false }
        guard ep.mixKey == list.key || ep.mixDetour == list.key else { return false }
        // One played through (`mixOnEnd`).
        list.failures = 0
        mixPlay = list
        if ep.mixDetour == list.key { return resumeMix() }
        return advanceMix()
    }

    /// The detour is over (ended, skipped or failed): the interrupted
    /// episode resumes from where it was - the same audio by its episode id,
    /// sought once that much has arrived, as a resume from Recently listened does - and the
    /// playlist carries on after it. The owner's call; the web's §519 moves
    /// on to the next episode instead (PARITY.md, the player).
    private func resumeMix() -> Bool {
        guard var list = mixPlay, let back = list.interrupted else { return advanceMix() }
        list.interrupted = nil
        list.key = UUID().uuidString
        mixPlay = list
        var ep = back.episode
        ep.mixKey = list.key
        ep.mixDetour = ""
        if !back.episodeID.isEmpty { ep.episodeID = back.episodeID }
        let glide = LoadingModel.Glide(mixName: list.name,
                                       titles: list.order.map { list.items[$0].title },
                                       pos: list.pos, played: list.played,
                                       first: false,
                                       pictures: list.order.map { api.picture(list.items[$0].picture) })
        startPlaying(ep, resumeAt: back.position, glide: glide)
        return true
    }

    /// The next one in the playlist, from the playlist's own episode - never
    /// from a detour's follow-up (`advanceMix`) - or the end of it.
    private func advanceMix() -> Bool {
        guard var list = mixPlay else { return false }
        if list.pos + 1 < list.order.count {
            list.pos += 1
            mixPlay = list
            playMixItem()
            return true
        }
        return finishMix()
    }

    /// The player's next while a mix plays (`skipMixItem`): during a detour
    /// it moves on from the playlist's episode too. With no playlist it is
    /// the queue's next.
    func skipMixItem() {
        guard var list = mixPlay else {
            stopEpisode()
            nowPlaying.playQueueNext()
            return
        }
        // A skip is the listener moving on, not a failure: the count of
        // failures in a row starts again (`skipMixItem`).
        list.failures = 0
        mixPlay = list
        // Skipping a detour goes back to the interrupted episode (the
        // owner's call); skipping the playlist's own episode moves on. A
        // detour is read from the player or from what is still being made
        // (`lastGenerate`): a skip while a Go Deeper follow-up loads is a
        // skip of that follow-up.
        let moved = (playingDetour || askingDetour) ? resumeMix() : advanceMix()
        if !moved { nowPlaying.playQueueNext() }
    }

    /// The player's back while a mix plays (`prevMixItem`, §550, the owner:
    /// "a way to go backwards an episode too, not just forward"): the
    /// episode before this one in the playlist, asked by the same dated
    /// prompt so it replays from what is kept; on the first, this one again
    /// from the start. Off a Go Deeper follow-up, back is the playlist's
    /// episode it came off, as skip is. Only a playlist has a "before".
    func prevMixItem() {
        guard var list = mixPlay else { return }
        list.failures = 0
        mixPlay = list
        if playingDetour || askingDetour {
            _ = resumeMix()
            return
        }
        list.interrupted = nil
        list.pos = max(0, list.pos - 1)
        mixPlay = list
        playMixItem()
    }

    /// After the last item: the listener's Queue carries on, else the
    /// player stops and says the mix is done (`finishMix`).
    private func finishMix() -> Bool {
        let name = mixPlay?.name ?? "myFAM"
        if let list = mixPlay {
            mixDonePictures = list.order.enumerated()
                .filter { list.played.contains($0.offset) }
                .map { api.picture(list.items[$0.element].picture) }
        } else {
            mixDonePictures = []
        }
        mixPlay = nil
        if !nowPlaying.queue.isEmpty { return false }
        stopEpisode()
        loading.stop()
        showPlayer = false
        mixDone = name
        return true
    }

    /// Something being made for the playlist could not play
    /// (`mixItemFailed`). Read from what was asked for (`lastGenerate`): a
    /// detour's follow-up that failed goes back to the playlist; the
    /// playlist's own episode moves on to the next, unless two failed in a
    /// row or there is no connection. False when it was neither.
    @discardableResult
    func mixItemFailed() -> Bool {
        guard var list = mixPlay, !list.key.isEmpty else { return false }
        let asked = lastAsked
        if let off = asked, off.mixDetour == list.key, off.mixKey != list.key {
            loading.stop()
            nowPlaying.say("That follow-up couldn\u{2019}t play \u{2014} back to your playlist.")
            // Past the last item, the listener's Queue carries on (`finishMix`).
            if !resumeMix() { nowPlaying.playQueueNext() }
            return true
        }
        guard let mine = asked, mine.mixKey == list.key, let item = list.current else { return false }
        loading.stop()
        let title = item.title.isEmpty ? "That episode" : item.title
        list.failures += 1
        mixPlay = list
        // No connection: the next one would fail the same way.
        if player.lastFailureWasNetwork {
            mixPlay = nil
            nowPlaying.say("\(title) couldn\u{2019}t play (no connection), so the playlist stopped.")
            return true
        }
        if list.failures >= 2 {
            mixPlay = nil
            nowPlaying.say("\(title) couldn\u{2019}t play, and neither could the one before it, so the playlist stopped.")
            return true
        }
        let last = list.pos + 1 >= list.order.count
        nowPlaying.say("\(title) couldn\u{2019}t play" + (last ? "." : " \u{2014} playing the next one."))
        // The last one failed with something queued: the Queue plays, as
        // the web's `finishMix` plays it.
        if !advanceMix() { nowPlaying.playQueueNext() }
        return true
    }

    /// The items still to come, for the Queue sheet's "Next from {mix}".
    var mixUpNext: [MixItem] {
        guard let list = mixPlay, list.pos + 1 < list.order.count else { return [] }
        return list.order[(list.pos + 1)...].map { list.items[$0] }
    }

    /// The player's "Remove from this playlist": a `remove` operation, never
    /// the whole list (§498); this episode plays on and the next one follows.
    /// Somebody else's public mix, or an entry already gone from the mix:
    /// "That playlist has changed", as the web says (`mixById` finds none).
    func removeFromPlayingMix() {
        guard var list = mixPlay, !list.mixID.isEmpty, list.removedKey != list.key else { return }
        guard list.mine, let item = list.current,
              mixes.mix(list.mixID)?.items.contains(where: { $0.id == item.id }) == true else {
            nowPlaying.say("That playlist has changed")
            return
        }
        list.removedKey = list.key
        mixPlay = list
        let name = list.name
        let mixID = list.mixID
        Task {
            guard let saved = await mixes.update(mixID, ["remove": [item.id]]) else { return }
            spliceFromPlaylist(mixID: mixID, itemID: item.id)
            nowPlaying.snack("Removed from \(saved.name.isEmpty ? name : saved.name)")
        }
    }

    /// Out of the running order too, by id - the playlist may have moved on
    /// meanwhile - with the position stepped back when it was at or before
    /// it, so the next item still follows (`removeFromPlayingMix`).
    private func spliceFromPlaylist(mixID: String, itemID: String) {
        guard var list = mixPlay, list.mixID == mixID else { return }
        guard let at = list.order.firstIndex(where: { list.items[$0].id == itemID }) else { return }
        list.order.remove(at: at)
        var played: Set<Int> = []
        for p in list.played {
            if p < at { played.insert(p) } else if p > at { played.insert(p - 1) }
        }
        list.played = played
        if at <= list.pos { list.pos -= 1 }
        mixPlay = list
    }

    /// Only while the playlist plays its own entry - not during a detour
    /// (`openPlayerMenu`: `mixPlay.id && mixPlay.key === current`, and not
    /// once it was taken out). Any mix, as the web shows it - somebody
    /// else's public one too, where the tap says the playlist has changed.
    var canRemoveFromPlayingMix: Bool {
        guard let list = mixPlay, !list.mixID.isEmpty, !list.key.isEmpty,
              nowPlaying.episode?.mixKey == list.key else { return false }
        return list.removedKey != list.key
    }

    /// What was asked last - still loading, or playing - is a detour of
    /// the playlist (`lastGenerate.mixDetour`), not one of its own items.
    var askingDetour: Bool {
        guard let list = mixPlay, !list.key.isEmpty, let asked = lastAsked else { return false }
        return asked.mixDetour == list.key && asked.mixKey != list.key
    }

    /// The Queue's "Going deeper · {mix} carries on after": the episode on
    /// the player is a detour of the playlist playing.
    var playingDetour: Bool {
        guard let list = mixPlay, !list.key.isEmpty else { return false }
        return nowPlaying.episode?.mixDetour == list.key
    }

    /// A category's episode as the player takes it: replay only, never
    /// written anew. No surface: a category replay is not a DailyFAM
    /// edition (`categoryQueueEntry`, `surface: ""`). When the row names
    /// the heard episode (11.25 packet, `episode`) it is replayed by that
    /// id, as a history row is - one the cache has since moved past still
    /// plays; a 409 (no longer kept) asks again by the question, still a
    /// replay (`refused`).
    private func categoryEpisode(_ e: CategoryEpisode, queued: Bool) -> Episode {
        var made = Episode(key: EpisodeKey(query: e.query, minutes: e.minutes ?? FAMAPI.browseMinutes),
                           title: e.title.isEmpty ? e.query : e.title, surface: "",
                           picture: api.picture(e.thumb ?? ""))
        made.cachedOnly = true
        made.episodeID = e.episode ?? ""
        // Only Play all's: the rest of its list stays queued behind it.
        made.fromCategory = queued
        return made
    }

    /// **One Explore card's play** (11.25 packet #1): that one episode and
    /// nothing queued behind it, so it ends on What's next. Until then a
    /// tap queued the rest of the page after it, the next story started by
    /// itself, and the card the owner asked to see never came. What an
    /// earlier Play all queued goes (`startPlaying` → `dropCategoryQueue`);
    /// what the listener queued themselves stays.
    func playExplore(_ episode: CategoryEpisode) {
        startPlaying(categoryEpisode(episode, queued: false), cachedOnly: true)
    }

    /// **Play all** inside a category: the first plays and the rest of the
    /// list is queued after it (`playCategoryList`).
    func playCategory(_ list: [CategoryEpisode], from index: Int) {
        guard index < list.count else {
            nowPlaying.say("Nothing has been made in this category today yet")
            return
        }
        // The rest of the category after the one played, never the ones
        // above it (`list.slice(1)` of what was played from).
        var rest: [Episode] = []
        if index + 1 < list.count {
            for e in list[(index + 1)...] { rest.append(categoryEpisode(e, queued: true)) }
        }
        nowPlaying.replaceCategoryQueue(rest)
        startPlaying(categoryEpisode(list[index], queued: true), cachedOnly: true)
    }
}

// MARK: - Offline listening (`OfflineShelf`, §161)

extension AppModel {
    /// A card's episode is on this phone (`on-device` on the web).
    func isKept(_ tile: Tile) -> Bool {
        keptKeys.contains(OfflineShelf.keyOf(query: tile.query, minutes: FAMAPI.browseMinutes, context: ""))
    }

    /// Every episode kept on this phone, last played first (`OfflineShelf.list`).
    var keptEpisodes: [OfflineEpisode] {
        shelf.index.values.sorted { $0.at > $1.at }
    }

    /// One of them, played from here: the shelf's own key - question,
    /// length, parent - so nothing is asked of the server (`playOnDevice`).
    func playKept(_ row: OfflineEpisode) {
        play(Episode(key: EpisodeKey(query: row.query, minutes: row.minutes, context: row.context),
                     title: row.title, surface: "other"))
    }

    /// **Try again** on the offline card (`retryOnline`, §770): FAM itself
    /// is asked (`verify-not-inspect`). An answer redraws the page; none
    /// says so, and the card stays.
    func retryOnline() async {
        guard await api.reaches() else {
            nowPlaying.say(pathDown ? "Still no connection" : "FAM still isn\u{2019}t answering")
            return
        }
        setOffline(false)
        await loadRails()
    }

    /// `setOffline`: what a failed (or a successful) request says about the
    /// connection, beside the phone's own word.
    func setOffline(_ off: Bool) {
        requestFailed = off
        let now = pathDown || requestFailed
        if now != isOffline { isOffline = now }
    }

    /// The network came or went. Coming back clears what a failed request
    /// said, as the web's `online` event does.
    fileprivate func pathChanged(down: Bool) {
        pathDown = down
        if !down { requestFailed = false }
        let now = pathDown || requestFailed
        if now != isOffline { isOffline = now }
    }

    /// The stream the player was asked for has all arrived: kept, if the
    /// server said it may be and the player has not moved on (`keepWhenWhole`).
    fileprivate func keepIfWhole() {
        guard let watch = keepWatch, watch.token == player.playToken else { return }
        keepWatch = nil
        guard let whole = player.wholeEpisode() else { return }
        shelf.put(watch.episode.key, title: watch.episode.title, rate: whole.rate, samples: whole.samples)
        keptKeys = shelf.keys
    }

    /// The kept samples, behind the same loading screen a replay has: all
    /// five done, released after a moment (`playFromDevice`).
    fileprivate func playFromShelf(_ ep: Episode, glide: LoadingModel.Glide?, dial: LoadingModel.Dial?) {
        guard let row = shelf.entry(ep.key) else { return }
        keepWatch = nil
        playingFromDevice = true
        loading.start(ask: { nil }, glide: glide, dial: dial)
        Task {
            let stored = await shelf.samples(for: row)
            // Something else was asked for meanwhile, or the wait was cancelled.
            guard pending == ep else { return }
            guard let stored, !stored.isEmpty else {
                loading.stop()
                pending = nil
                nowPlaying.say("That episode isn\u{2019}t on this device.")
                return
            }
            player.playStored(title: ep.title, picture: ep.picture, rate: row.rate, stored: stored,
                              holdStart: true)
        }
    }

    /// A stream that never reached the server, for an episode on the shelf:
    /// offline it is, and it plays from here. False when it was not that.
    fileprivate func playFromShelfAfterNetworkFailure() -> Bool {
        guard player.lastFailureWasNetwork, !playingFromDevice, let ep = lastAsked,
              ep.attach.isEmpty, shelf.has(ep.key) else { return false }
        setOffline(true)
        pending = ep
        playFromShelf(ep, glide: lastGlide, dial: lastDial)
        return true
    }
}

// MARK: - "Follow this?" (§696, `rule:follow-topics`)

/// The subject a search named, and the search it came from.
struct FollowAsk: Codable, Equatable {
    let topic: String
    let q: String
    /// From listening (§713): how many episodes on it they have played;
    /// nil for a question a search raised. Optional, so a question kept by
    /// an earlier build still decodes.
    var plays: Int? = nil
    /// The visits it has been drawn on (§747, the web's `ask.seen`).
    var seen: [String]? = nil
}

/// What this phone keeps about "Follow this?": the question waiting, and
/// the subjects answered "Not now" (lower-cased, the last fifty).
struct FollowAskState: Codable, Equatable {
    var ask: FollowAsk?
    var no: [String]?
}

/// The state with whose it is (`{who, data}`, §697): a second account on
/// this phone never sees the first one's search.
struct FollowAskKept: Codable {
    var who: String
    var data: FollowAskState
}

extension AppModel {
    /// Where "Follow this?" is kept on this phone (the web's `fam.followAsk`).
    static let followAskKey = "fam.followAsk"
    /// The + on a popular card on Explore's live rails (`followFromRail`,
    /// §726): the check at once, "Following X · Undo", and `POST
    /// /api/follow` only once the line's five seconds pass (the Undo
    /// line's commit, `snack`'s `done`, §641). A refusal undoes it and says
    /// "Could not follow X"; a full list says so. Never for a guest
    /// (`askForAccount`).
    func followFromLiveRail(_ name: String, symbol: String = "") {
        guard !name.isEmpty, !liveFollowed.contains(name) else { return }
        liveFollowed.insert(name)
        let who = listener?.userId
        nowPlaying.undoLine("Following " + name, undo: { [weak self] in
            _ = self?.liveFollowed.remove(name)
        }, commit: { [weak self] in
            guard let self else { return }
            do {
                let answer = try await self.api.followTopic(name, symbol: symbol)
                guard answer.following != false else {
                    self.liveFollowed.remove(name)
                    self.nowPlaying.say(AppModel.followFullLine)
                    return
                }
            } catch {
                guard self.listener?.userId == who else { return }
                self.liveFollowed.remove(name)
                self.nowPlaying.say("Could not follow " + name)
            }
        })
    }

    /// A lit star pressed again (§731, `setLiveFollow(name, false)`): the
    /// star at once, "Unfollowed X · Undo", and `POST /api/follow/remove`
    /// once the line's five seconds pass. Still followed through a wider
    /// choice, the check comes back and says so.
    func unfollowFromLiveRail(_ name: String) {
        guard !name.isEmpty, liveFollowed.contains(name) else { return }
        liveFollowed.remove(name)
        liveTurnedOff.insert(name)
        let who = listener?.userId
        nowPlaying.undoLine("Unfollowed " + name, undo: { [weak self] in
            _ = self?.liveFollowed.insert(name)
            self?.liveTurnedOff.remove(name)
        }, commit: { [weak self] in
            guard let self else { return }
            do {
                let answer = try await self.api.unfollowTopic(name)
                if answer.following == true {
                    self.liveFollowed.insert(name)
                    self.nowPlaying.say(name + " is still followed through your interests")
                }
            } catch {
                guard self.listener?.userId == who else { return }
                self.liveFollowed.insert(name)
                self.nowPlaying.say("Could not unfollow " + name)
            }
        })
    }

    /// What the server says is followed, on every read of the rails
    /// (§731): the stars start from the truth, not from this session.
    func seedLiveFollowed(_ names: [String], replacing: Bool) {
        if replacing { liveFollowed = Set(names); liveTurnedOff = []; return }
        // A search only adds what this session has not turned off: an
        // unfollow inside its Undo is not lit again by a read (§731).
        liveFollowed.formUnion(names.filter { !liveTurnedOff.contains($0) })
    }

    /// A guest's + (`tapRailPlus`: `openAuth("signup")`). The app's tabs are
    /// an account's alone, so a server that answers `signed_in: false` does
    /// not know this session: to the front door and its Sign up, as every
    /// other signed-out answer goes (§217, `refused(.signedOut)`).
    func askForAccount() async {
        // An Undo line's held request goes first, under this session, as
        // at sign-out (§647).
        await nowPlaying.flushCommitBeforeSignOut()
        showPlayer = false
        if demoWasLost() { return }
        api.token = nil
        forgetEverything()
    }

    /// "The list is full" (§697, review fix 8): the server kept nothing,
    /// so the card never says "Following X".
    static let followFullLine = "You follow as many topics as FAM keeps. Remove one in Settings first."

    /// `followAskState`: what is kept, only if it is this listener's.
    private func followAskState() -> FollowAskState {
        guard let data = UserDefaults.standard.data(forKey: Self.followAskKey),
              let kept = try? JSONDecoder().decode(FollowAskKept.self, from: data),
              kept.who == (listener?.userId ?? "") else { return FollowAskState() }
        return kept.data
    }

    /// `saveFollowAsk`: kept with the listener's id, as the remembered
    /// feed is the listener's (§697).
    private func saveFollowAsk(_ state: FollowAskState) {
        let kept = FollowAskKept(who: listener?.userId ?? "", data: state)
        guard let data = try? JSONEncoder().encode(kept) else { return }
        UserDefaults.standard.set(data, forKey: Self.followAskKey)
    }

    /// Signing out (`forgetOfflineCopies`): the question, the "Not now"s
    /// and what was already asked all go.
    fileprivate func forgetFollowAsk() {
        UserDefaults.standard.removeObject(forKey: Self.followAskKey)
        followAsk = nil
        followAskTried = [:]
    }

    /// A question left unanswered stops (§747, the owner: "if I go on the
    /// app more than once and don't click this stop recommending it"): drawn
    /// on at most two visits, then put away as a "Not now". The web's
    /// `FOLLOW_ASK_VISITS` and `FOLLOW_ASK_AWAY_MS`.
    static let followAskVisits = 2
    static let followAskAwaySeconds: TimeInterval = 30 * 60

    /// `followAskSeen`: this visit counted; false once it has had its visits.
    private func followAskSeen(_ state: inout FollowAskState) -> Bool {
        guard var ask = state.ask else { return false }
        let seen = ask.seen ?? []
        if seen.contains(appVisit) { return true }
        if seen.count >= Self.followAskVisits {
            state.ask = nil
            state.no = Array(((state.no ?? []) + [ask.topic.lowercased()]).suffix(50))
            saveFollowAsk(state)
            return false
        }
        ask.seen = seen + [appVisit]
        state.ask = ask
        saveFollowAsk(state)
        return true
    }

    /// `paintFollowAsk`: the card shows what is kept for this listener.
    func paintFollowAsk() {
        var state = listener?.authenticated == true ? followAskState() : FollowAskState()
        let ask = state.ask != nil && followAskSeen(&state) ? state.ask : nil
        let shown = (ask?.topic.isEmpty ?? true) ? nil : ask
        if shown != followAsk { followAsk = shown }
    }

    /// After a search (`maybeAskFollow`): the server names the one subject
    /// worth following. Never for a private search or a guest, never one
    /// already followed, never one they said "Not now" to. Asked once per
    /// question, then once more when the brief's subject arrives.
    func maybeAskFollow(_ ep: Episode, subject: String) {
        guard listener?.authenticated == true, !privateSearch, !ep.isPrivate,
              ep.surface == "search" else { return }
        let query = ep.key.query
        let key = query.lowercased()
        let tries = followAskTried[key] ?? 0
        if key.isEmpty || tries >= 2 || (tries == 1 && subject.isEmpty) { return }
        followAskTried[key] = subject.isEmpty ? 1 : 2
        let who = listener?.userId
        Task { [weak self] in
            guard let self else { return }
            guard let topic = try? await self.api.followSuggest(query: query, subject: subject),
                  !topic.isEmpty else { return }
            // Signed out, or another account, while it was asked.
            guard self.listener?.authenticated == true, self.listener?.userId == who else { return }
            var state = self.followAskState()
            if (state.no ?? []).contains(topic.lowercased()) { return }
            state.ask = FollowAsk(topic: topic, q: query)
            self.saveFollowAsk(state)
            self.paintFollowAsk()
        }
    }

    /// `noteListeningAsk` (§713): the server names the one topic they keep
    /// playing and do not follow (`follow_ask` on the page). What they
    /// play never orders Made for you; it may ask this. One question at a
    /// time, never one they said "Not now" to, never one already followed.
    func noteListeningAsk(_ found: ListeningAsk?) {
        guard listener?.authenticated == true, let found, !found.topic.isEmpty else { return }
        var state = followAskState()
        if state.ask != nil { return }
        if (state.no ?? []).contains(found.topic.lowercased()) { return }
        if you.prefs?.topicsChosen?.contains(where: { $0.id == found.topic }) == true { return }
        state.ask = FollowAsk(topic: found.topic, q: "", plays: found.plays ?? 0)
        saveFollowAsk(state)
    }

    /// `answerFollowAsk`: "Not now" is remembered on this phone; Follow
    /// adds the topic (`POST /api/follow`) and the page is drawn around it.
    func answerFollowAsk(_ yes: Bool) {
        var state = followAskState()
        guard let ask = state.ask else { return }
        state.ask = nil
        if !yes {
            state.no = Array(((state.no ?? []) + [ask.topic.lowercased()]).suffix(50))
            saveFollowAsk(state)
            paintFollowAsk()
            return
        }
        saveFollowAsk(state)
        paintFollowAsk()
        let who = listener?.userId
        Task { [weak self] in
            guard let self else { return }
            do {
                let answer = try await self.api.followTopic(ask.topic)
                // The server says whether it was kept: a full list keeps nothing.
                guard answer.following == true else {
                    // Not asked again on every page: the list is full until
                    // they make room (§716).
                    if self.listener?.userId == who {
                        var full = self.followAskState()
                        full.no = Array(((full.no ?? []) + [ask.topic.lowercased()]).suffix(50))
                        self.saveFollowAsk(full)
                    }
                    self.nowPlaying.say(AppModel.followFullLine)
                    return
                }
                self.nowPlaying.say("Following " + ask.topic)
                // Settings' row and the rails are rebuilt around it at once.
                await self.you.loadPrefs()
                await self.loadRails()
            } catch {
                // Not followed: the question comes back rather than vanishing.
                guard self.listener?.authenticated == true, self.listener?.userId == who else { return }
                var again = self.followAskState()
                again.ask = ask
                self.saveFollowAsk(again)
                self.paintFollowAsk()
                self.nowPlaying.say("Could not follow that just now.")
            }
        }
    }
}
