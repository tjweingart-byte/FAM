import FAMSafety
import Foundation
import SwiftUI
import UIKit

/// The screens pushed on the YourFAM tab (`navigate` on the web): Settings,
/// Save for Later, the listening history, My Vibe, and - iOS only - the
/// sign-in methods. Edit profile, Where you are and the interests editor
/// are never pushed: they come up over whatever opened them and go back
/// there (`intro-not-on-stack`, quirk Q3 not copied).
enum YouRoute: Hashable {
    case settings, saved, history, myVibe, signInMethods
    /// One of the hub's interest chips (`openInterestAt`).
    case topic(TopicOpen)
    /// Your vibes as posts (§547). Your own grid pushed it until it gave
    /// way to Listening | Rankings (§727); nothing pushes it now, and
    /// `VibePostsOpen.fromYou` keeps its path for when something does.
    case vibePosts(VibePostsOpen)
}

/// The steps after an account is made or signed in (`afterAccount`): who
/// you are, then your interests. `checking` while the server is asked.
enum EntryStep: Equatable {
    case checking, identity, interests
    /// Let in off the waitlist with the email alone (§606): a password
    /// first, before who you are (`password_needed`).
    case password
    /// The welcome screen after the topics (the beta invite spec's phase
    /// 2): the inviter, a friend already, and one play button for the
    /// first brief. It waits for the tap (the owner 12.16).
    case welcome
}

/// What YourFAM knows about the listener: the hub's profile, the
/// preferences Settings edits, the account's details, and the small
/// answers Settings shows on its rows. Everything is the server's; this
/// holds the last answer and asks again when it may have changed.
@MainActor
final class YouModel: ObservableObject {
    @Published private(set) var profile: MyProfile?
    @Published private(set) var profileState: LoadState = .idle
    /// The profile's first read is out and asking again by itself (§782):
    /// a second look meanwhile (the tab opened while launch warms it) asks
    /// once, not three more times of its own.
    private var profileFirstAsk = false
    /// The server has answered for the profile, and for which periods'
    /// numbers, since the last sign-in (§782: the launch report tells an
    /// answer from the kept copy drawn in its place).
    private(set) var profileAnswered = false
    private(set) var statsAnswered: Set<String> = []
    @Published private(set) var prefs: MyPreferences?
    @Published private(set) var account: AccountInfo?
    @Published private(set) var activation: Activation?
    /// The plan's label, or nil until `/api/plans` answers (the web's "—").
    @Published private(set) var planLabel: String?
    @Published private(set) var voices: VoicesPage?
    /// nil while loading (the row shows nothing), else the count.
    @Published private(set) var blockedCount: Int?
    /// Listening (0) or Rankings (1) on the hub (§727, `profileStatTab`);
    /// kept across redraws. They replaced the Vibes / Playlists grid.
    @Published var statsTab = 0
    /// Week / Month / All time (`profileStatPeriod`): "week", "month", "all".
    @Published var statsPeriod = "month"
    /// The category opened in place on the ring (L2, `profileStatCat`); ""
    /// for none.
    @Published var statsCategory = ""
    /// Each period's last answer (`profileStatData`).
    @Published private(set) var stats: [String: ProfileStats] = [:]
    /// Periods whose read failed with nothing held (`{ failed: true }`).
    @Published private(set) var statsFailed: Set<String> = []
    private var statsLoading: Set<String> = []
    /// When each period was last asked (`profileStatAt`).
    private var statsAt: [String: Date] = [:]
    /// Bumped by `reset`, so an answer asked for the last account never
    /// lands on the next one.
    private var statsGeneration = 0
    /// `PS_STALE_MS` and `PS_RETRY_MS`: a period older than a minute is
    /// read again when the page is drawn, a failed one after ten seconds.
    static let statsStale: TimeInterval = 60
    static let statsRetry: TimeInterval = 10
    /// A photo chosen in Settings, shown at once on this device while the
    /// image check runs (§645's changes-land B, §682): nil for none.
    @Published var pendingAvatar: String?
    /// "Checking photo…" until `/api/me` answers.
    @Published var checkingPhoto = false
    /// Saved for Later rows and vibes taken off under their Undo
    /// (`savedPendingRemove`, `vibePendingRemove`, §646): a shelf read
    /// again inside the five seconds leaves them off.
    @Published var savedPendingRemove: Set<String> = []
    @Published var vibePendingRemove: Set<Int> = []

    let api: FAMAPI
    let safety: SafetyAPI
    /// A toast or a snack: the words, an action's label and what it does.
    var say: (String, String?, (() -> Void)?) -> Void = { _, _, _ in }
    /// A vibe was deleted whole: the faces row and the chat's (+) re-read.
    var vibeDeleted: () -> Void = {}
    /// The name, handle or picture changed: whoever shows them re-reads.
    var meChanged: () -> Void = {}
    /// The preferences were read: private search follows the stored switch.
    var prefsLoaded: (MyPreferences) -> Void = { _ in }

    init(api: FAMAPI, safety: SafetyAPI) {
        self.api = api
        self.safety = safety
    }

    /// Where the page and its numbers are kept as last answered (§750,
    /// §762); this account's, emptied at sign-out.
    weak var shelf: OfflineShelf?
    /// `PROFILE_KEEP_MAX`: bigger than this is not worth the storage.
    static let keepMax = 200_000

    /// Signing out forgets everything about the listener.
    func reset() {
        savedPendingRemove = []
        vibePendingRemove = []
        profile = nil
        profileState = .idle
        profileAnswered = false
        statsAnswered = []
        prefs = nil
        account = nil
        activation = nil
        planLabel = nil
        voices = nil
        blockedCount = nil
        // The stats go with the account (`resetProfileStats`, §727's review):
        // the next one never sees the last one's numbers.
        stats = [:]
        statsFailed = []
        statsLoading = []
        statsAt = [:]
        statsGeneration += 1
        statsTab = 0
        statsPeriod = "month"
        statsCategory = ""
        AvatarSource.clear()
    }

    // MARK: - Loading

    /// `loadProfile`: nothing is cleared first - a revisit keeps the old
    /// page until the new one lands; a first open is blank until then.
    func loadProfile() async {
        // The page as last answered for this account (`famLastProfile`,
        // §750), on the first frame while the read is out.
        if profile == nil, let data = shelf?.rememberedRow(OfflineShelf.profileFile),
           let kept = try? FAMAPI.decoder.decode(MyProfile.self, from: data) {
            profile = kept
            profileState = .loaded
        }
        // Nothing drawn: a failed read asks again by itself (§782,
        // `FirstLoad`), "Loading…" on the page meanwhile. Over a drawn
        // page (the kept copy included) it is asked once, as before.
        let first = profile == nil && !profileFirstAsk
        if profile == nil { profileState = .loading }
        let asked = shelf?.account ?? 0
        if first { profileFirstAsk = true }
        defer { if first { profileFirstAsk = false } }
        do {
            let (found, data) = try await FirstLoad.read(retrying: first) { try await api.myProfileKeeping() }
            profile = found
            profileState = .loaded
            profileAnswered = true
            shelf?.rememberRow(data, as: OfflineShelf.profileFile, atMost: Self.keepMax, asked: asked)
        } catch {
            if profile == nil { profileState = .failed }
        }
    }

    /// `drawProfileStats`' read: the shown period when nothing is held, when
    /// what is held is older than `statsStale`, or when a failed read is
    /// older than `statsRetry`; `force` (a pull to refresh) reads it anyway.
    /// One read per period at a time (`loadProfileStats`). A failure keeps
    /// whatever was held; only with nothing held does the page say so.
    func refreshStats(force: Bool = false) async {
        let period = statsPeriod
        // The period as last answered on this device, on the first frame
        // (§762, `famLastStats`): it has no age, so it is read again at
        // once behind what is drawn.
        if stats[period] == nil, let data = shelf?.rememberedRow(OfflineShelf.statsFile(period)),
           let kept = try? FAMAPI.decoder.decode(ProfileStats.self, from: data), kept.account {
            stats[period] = kept
        }
        let age = statsAt[period].map { Date().timeIntervalSince($0) } ?? .infinity
        let due: Bool
        if stats[period] != nil {
            due = age > Self.statsStale
        } else if statsFailed.contains(period) {
            due = age > Self.statsRetry
        } else {
            due = true
        }
        guard force || due, !statsLoading.contains(period) else { return }
        statsLoading.insert(period)
        statsAt[period] = Date()
        let generation = statsGeneration
        let asked = shelf?.account ?? 0
        let read = try? await api.profileStatsKeeping(period: period)
        guard generation == statsGeneration else { return }
        statsLoading.remove(period)
        if let read {
            let answer = read.0
            let data = read.1
            stats[period] = answer
            statsAnswered.insert(period)
            statsFailed.remove(period)
            if answer.account {
                shelf?.rememberRow(data, as: OfflineShelf.statsFile(period), atMost: Self.keepMax, asked: asked)
            }
        } else if stats[period] == nil {
            statsFailed.insert(period)
        }
    }

    /// `retryProfileStats`: "Tap to try again" asks at once.
    func retryStats() async {
        statsFailed.remove(statsPeriod)
        statsAt[statsPeriod] = nil
        await refreshStats()
    }

    /// `setProfileStatPeriod`: another period closes the opened category.
    func setStatsPeriod(_ period: String) {
        guard period != statsPeriod else { return }
        statsPeriod = period
        statsCategory = ""
    }

    /// `pickProfileStatCat`: the same category again (or "") closes it.
    func pickStatsCategory(_ id: String) {
        statsCategory = statsCategory == id ? "" : id
    }

    func loadPrefs() async {
        if let found = try? await api.preferences() {
            prefs = found
            prefsLoaded(found)
        }
    }

    func loadAccount() async {
        if let found = try? await api.account() { account = found }
    }

    /// Everything Settings' rows show, asked together; a failure leaves a
    /// row's value as it was, never a made-up one.
    func loadSettings() async {
        async let p: Void = loadPrefs()
        async let a: Void = loadAccount()
        async let r: Void = loadSmallAnswers()
        _ = await (p, a, r)
    }

    private func loadSmallAnswers() async {
        if let page = try? await api.plans() {
            let current = page.current ?? "free"
            let tier = page.tiers.first { $0.name == current }
            planLabel = tier?.label ?? tier?.name ?? current
        }
        if let found = try? await api.activation() { activation = found }
        if let found = try? await api.voices() { voices = found }
        if let people = try? await safety.blocked() { blockedCount = people.count }
    }

    /// The voice bank again, for Settings' "Voice for your searches" tapped
    /// before it had loaded (`openVoiceMenu('settings')`).
    func reloadVoices() async {
        if let found = try? await api.voices() { voices = found }
    }

    func loadActivation() async -> Activation? {
        if let found = try? await api.activation() {
            activation = found
            return found
        }
        return nil
    }

    func refreshBlocked() async {
        if let people = try? await safety.blocked() { blockedCount = people.count }
    }

    // MARK: - What the rows say

    /// The place: the preferences' label, else the profile's - never "Not
    /// set" while the hero shows one (Q13).
    var placeLabel: String {
        if let label = prefs?.location?.label, !label.isEmpty { return label }
        if let label = profile?.location, !label.isEmpty { return label }
        return "Not set"
    }

    var name: String { profile?.name ?? "" }
    var handle: String { profile?.handle ?? "" }
    var avatar: String { profile?.avatar ?? "" }

    /// "Formula 1, Science, Jazz +2", or "None chosen" (`chosenSummary`).
    var interestsSummary: String {
        let labels = facetLabels
        var names: [String] = (prefs?.interests ?? []).map { labels[$0] ?? $0 }
        for t in prefs?.topicsChosen ?? [] { names.append(t.label ?? t.id) }
        if names.isEmpty { return "None chosen" }
        let shown = names.prefix(3).joined(separator: ", ")
        return names.count > 3 ? shown + " +\(names.count - 3)" : shown
    }

    var facetLabels: [String: String] {
        var out: [String: String] = [:]
        for f in prefs?.interestsAll ?? [] { out[f.id] = f.label ?? f.id }
        return out
    }

    // MARK: - Writes

    /// Delete a vibe whole (`DELETE /api/vibe`): off the grid, the story,
    /// My Vibe and its folder. Spliced here at once on success, then the
    /// profile is read again quietly.
    func deleteVibe(query: String, minutes: Double) async -> Bool {
        do {
            try await api.deleteVibe(query: query, minutes: minutes)
        } catch {
            return false
        }
        await loadProfile()
        vibeDeleted()
        return true
    }

    /// `saveAvatar`: `/api/me` writes all three, so the name and handle ride
    /// along. Returns the refusal's sentence, or nil once saved.
    func saveAvatar(_ avatar: String, name: String, handle: String) async -> String? {
        do {
            try await api.setMe(name: name, handle: handle, avatar: avatar)
        } catch {
            return SocialModel.sentence(error, else: "Could not save that picture")
        }
        await loadProfile()
        meChanged()
        return nil
    }

    /// A setting written to the server (`savePreferences`); the answer is
    /// kept beside what the GET said, never in place of it.
    func savePreference(_ body: [String: Any]) async -> Bool {
        do {
            try await api.savePreferences(body)
        } catch {
            return false
        }
        await loadPrefs()
        return true
    }
}

/// The original of the picture last chosen here, so "Move and scale" can
/// cut it again (`fam.avatar.source`): on this phone only, at most 1024 px.
enum AvatarSource {
    private static var file: URL? {
        FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask).first?
            .appendingPathComponent("fam-avatar-source.jpg")
    }

    static func keep(_ image: UIImage) {
        guard let file, let data = image.jpegData(compressionQuality: 0.9) else { return }
        try? data.write(to: file, options: .atomic)
    }

    static func load() -> UIImage? {
        guard let file, let data = try? Data(contentsOf: file) else { return nil }
        return UIImage(data: data)
    }

    static var exists: Bool { load() != nil }

    static func clear() {
        guard let file else { return }
        try? FileManager.default.removeItem(at: file)
    }

    /// Read a chosen file, upright and at most 1024 px on its long edge
    /// (`downscale` before the editor).
    static func prepare(_ data: Data) -> UIImage? {
        guard let source = UIImage(data: data), source.size.width > 0, source.size.height > 0 else {
            return nil
        }
        let long = max(source.size.width, source.size.height)
        let scale = min(1, 1024 / long)
        let size = CGSize(width: (source.size.width * scale).rounded(),
                          height: (source.size.height * scale).rounded())
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        let renderer = UIGraphicsImageRenderer(size: size, format: format)
        return renderer.image { _ in
            source.draw(in: CGRect(origin: .zero, size: size))
        }
    }
}

// MARK: - The app model's YourFAM side

extension AppModel {
    /// "Saved for Later · Open" (`openSaved`): the shelf, from anywhere - the
    /// player and any cover over the tabs are taken down first.
    func openSaved() {
        var wait = false
        if showPlayer {
            showPlayer = false
            wait = true
        }
        if social.cover != nil {
            social.cover = nil
            wait = true
        }
        let go = { [weak self] in
            guard let self else { return }
            self.tabRequest = .you
            self.youPath = [.saved]
            Task { await self.you.loadProfile() }
        }
        if wait {
            Task { @MainActor in
                try? await Task.sleep(nanoseconds: 600_000_000)
                go()
            }
        } else {
            go()
        }
    }

    /// A saved episode (`playSaved`): a pointer, so it plays by its question
    /// and length, and the shelf is told it was played.
    func playSaved(_ item: SavedItem) {
        // The web's `playSaved` plays it by setting the chosen length
        // (`selectedLengthMinutes = item.minutes`), so searchFAM's Length
        // follows it until the next return to the app puts it back to 1.5.
        if item.minutes > 0 { searchLength = item.minutes }
        play(savedEpisode(item))
        if let id = item.id, !id.isEmpty {
            let api = self.api
            Task { await api.playedSaved(id) }
        }
    }

    /// A history row (`playHistory`): the episode that was heard, by its id
    /// (§173) - never written again; under the tab it was first heard on.
    /// One left part way carries on from there (§998).
    func playHistory(_ item: HistoryItem) {
        play(historyEpisode(item), resumeAt: item.seconds ?? 0)
    }

    /// A saved episode as played or queued: a pointer, by its question and
    /// length; the saved episode by its id (§612), and a 409 (no longer
    /// kept) asks the question instead (`onGenerationFailed`).
    func savedEpisode(_ item: SavedItem) -> Episode {
        let title = (item.title ?? "").isEmpty ? item.query : (item.title ?? "")
        var ep = Episode(key: EpisodeKey(query: item.query, minutes: item.minutes),
                         title: title, surface: "other", titleOverridden: false)
        ep.episodeID = item.episode ?? ""
        return ep
    }

    /// A history row as played or queued: the episode that was heard, by
    /// its id, under the tab it was first heard on.
    func historyEpisode(_ item: HistoryItem) -> Episode {
        let title = item.title ?? ""
        var ep = Episode(key: EpisodeKey(query: item.query, minutes: item.minutes, context: item.context ?? ""),
                         title: title.isEmpty ? item.query : title,
                         surface: item.surface ?? "other",
                         titleOverridden: !title.isEmpty)
        ep.episodeID = item.episode ?? ""
        // One begun in Explore stays a replay, and unwritten (§1003).
        ep.cachedOnly = item.surface == "explore"
        return ep
    }

    /// An episode row swiped right in a list (§954's Feature C): queued at
    /// once, the line a beat later. `open` is Open's where the root's Queue
    /// cannot show.
    func queueSwiped(_ ep: Episode, open: (() -> Void)? = nil) {
        nowPlaying.addToQueue(ep, open: open, fly: false, sayAfter: 0.25)
        voiceOverSays("Added to queue")
    }

    /// One of your own vibes (`playOwnVibe`): the vibed episode by its id
    /// (§612), else by its question and length.
    func playOwnVibe(query: String, minutes: Double?, title: String?, episode: String = "") {
        let words = title ?? ""
        var ep = Episode(key: EpisodeKey(query: query, minutes: minutes ?? FAMAPI.browseMinutes),
                         title: words.isEmpty ? query : words, surface: "other")
        ep.episodeID = episode
        play(ep)
    }

    /// After a sign-up or a sign-in (`afterAccount`): the interests already
    /// done - straight in; who they are already set (a name, a handle and a
    /// place) - the interests; otherwise who they are first. Any failure
    /// lets them in rather than holding the app shut. Going straight in
    /// hands over to DailyFAM with the FAM intro (`finishEntry`), except
    /// from the app's own opening, where the intro has already played
    /// (`afterAccount({fromBoot: true})`).
    func beginEntry(handoff: Bool = true) async {
        // The run is decided here, on every exit (§958): from here `entry`
        // says whether the first run holds the activation card.
        defer { firstRunPending = false }
        guard stage == .ready else { return }
        // A table demo is past every first-run step (§847): no profile, no
        // interests, no tour.
        if isDemo {
            entry = nil
            return
        }
        // No password first (§950, reversing §606): the let-in link signs
        // them in, and Settings' "Set a password" is there whenever they
        // want one. `.password` stays for nothing but an old route.
        entry = .checking
        guard let prefs = try? await api.preferences() else {
            // Let straight in: the gate goes *before* `entry` does, so the
            // `didSet`'s `checkActivation` asks an account that still owes
            // the date of birth (one from before §411) once, by the card
            // (§958).
            firstRunPending = false
            entry = nil
            if handoff { playIntro() }
            // `finishEntry`'s offer: owed from a first run, or once for an
            // account from before the tour (§594, §595).
            tour.offerOnce()
            return
        }
        if prefs.introDone == true {
            UserDefaults.standard.set(true, forKey: AppModel.entryKey)
            firstRunPending = false
            entry = nil
            if handoff { playIntro() }
            tour.offerOnce()
            return
        }
        let profile = try? await api.myProfile()
        let place = prefs.location
        let hasPlace = !(place?.city ?? "").isEmpty || !(place?.region ?? "").isEmpty
            || !(place?.country ?? "").isEmpty
        let named = !(profile?.name ?? "").isEmpty && !(profile?.handle ?? "").isEmpty
        // Already set up: on to the interests (`afterIdentity`). Find
        // your friends is not a sign-up step any more: it is the Friends
        // page, found from the app.
        // A date of birth still owed is asked on Who are you? (§950), read
        // live so a date already answered is not asked again (§958).
        // Terms owed are ticked there too (§962, D15), never a card over it.
        entry = (named && hasPlace && !dateOwed && termsOwed == nil) ? .interests : .identity
    }

    /// The first run finished or skipped (`finishEntry`): into DailyFAM.
    func finishEntry() {
        // This phone has finished the first run (`entry: "done"`), and the
        // wordmark hands them into DailyFAM (`beginEntryHandoff`, §201).
        UserDefaults.standard.set(true, forKey: AppModel.entryKey)
        // The tour is owed from here, the end of sign-up's own steps
        // (`finishIntro`, §594), and starts once the hand-off and the
        // activation step are out of the way.
        tour.owe()
        playIntro()
        // The tabs are drawn afresh, on DailyFAM.
        entry = nil
        Task { await loadRails() }
        tour.offerOnce()
    }

    /// The account is gone (an under-13 date confirmed, §411): forget it all.
    func accountErased() {
        player.stop()
        api.token = nil
        forgetEverything()
    }
}

/// The objects every FAM screen reads, for a screen presented over others.
extension View {
    func famObjects(_ model: AppModel) -> some View {
        self.environmentObject(model)
            .environmentObject(model.player)
            .environmentObject(model.nowPlaying)
            .environmentObject(model.mixes)
            .environmentObject(model.social)
            .environmentObject(model.you)
    }
}
