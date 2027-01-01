import Foundation
import SwiftUI

/// myFAM: your mixes, the subject catalogue they draw on, public mixes, and
/// the playlist a mix plays as (§134). Shown to the listener as "myFAM";
/// in code and on the server these are DailyFAM mixes (`names-swapped`).
///
/// After the web's `screen-playfam`, `screen-mixdetail`, `screen-addtopics`
/// and `screen-publicmix` (PARITY.md). Where the web has a quirk the native
/// app does not copy, it says so: the page updates in place rather than
/// being pushed again, and "Remove from this playlist" sends a `remove`
/// operation rather than the whole list (§498). Delete is one tap and
/// Rename's field starts empty under the current name, as on the web.
@MainActor
final class MixesModel: ObservableObject {
    enum State: Equatable { case loading, ready, failed }

    @Published private(set) var mixes: [Mix] = []
    @Published private(set) var state: State = .loading
    /// The list on screen is the kept copy and the read behind it failed
    /// (§762): "Couldn’t refresh your playlists — showing them as last loaded."
    @Published private(set) var stale = false
    /// The list on screen came from the shelf, not from a read.
    private var fromKept = false
    /// Where the playlists are kept as last answered; this account's,
    /// emptied at sign-out.
    weak var shelf: OfflineShelf?
    @Published private(set) var subjects: [Subject] = []
    @Published private(set) var tagParent: [String: String] = [:]
    @Published private(set) var tagLabels: [String: String] = [:]
    @Published private(set) var recommended: RecommendedTopics?
    /// The shared bank's tags by topic id (`topicBank`): an older bank
    /// episode in a mix ranks Recommended topics by them (`itemTags`).
    @Published private(set) var bankTags: [String: [String]] = [:]
    @Published private(set) var push: PushStatus?
    /// The listener's notification choices (§562, `pushPrefs()`): from
    /// `/api/push`'s `prefs`, then from every save's answer.
    @Published private(set) var pushPrefs: PushPrefs?
    /// Your own profile: the face on a mix that is yours alone, and the
    /// interests the local recommendation order starts from.
    @Published private(set) var me: ProfileSummary?
    /// The categories Explore's dropdown lists, and what you follow (§500).
    @Published private(set) var categories: CategoriesPage?
    /// They could not be read and none are kept: dailyFAM draws its
    /// playlists alone (§1046, `homeCatsState`).
    @Published private(set) var categoriesFailed = false
    /// Which of Explore's lists is on show: Most Played on every launch,
    /// then whatever was picked, for as long as the app is open (§1000).
    @Published var categoryState = CategoryState()
    /// Bumped by every category opened from dailyFAM (§1046): Explore starts
    /// at its top, the list already picked too.
    @Published var exploreOpened = 0
    /// For 450 ms after one is (`justIn`): Explore's cards land under the
    /// same finger and play on a tap, and the second of a double tap is not
    /// for them.
    @Published private(set) var exploreJustIn = false

    func exploreArrived() {
        exploreOpened += 1
        exploreJustIn = true
        let arrival = exploreOpened
        Task { @MainActor in
            try? await Task.sleep(nanoseconds: 450_000_000)
            if exploreOpened == arrival { exploreJustIn = false }
        }
    }
    /// Bumped by every arrival on the tab (`load`): Explore asks for its
    /// list again, so it is never yesterday's (§691).
    @Published private(set) var exploreAsk = 0
    /// Explore's Most Played as last answered, and when (§740, the owner 12.2:
    /// "always taking so long to load"): asked at launch beside DailyFAM's
    /// feed and kept from every answer, so an arrival draws it on its first
    /// frame and the answer then replaces it. Kept on the device too (§782,
    /// `OfflineShelf.exploreFile`, the web's `famLastRanked`), so the next
    /// launch opens on it; never drawn past `exploreKeptFor`, when a card
    /// in it may no longer be kept.
    @Published private(set) var mostPlayed: ExploreList?
    private(set) var mostPlayedAt: Date?
    /// The device's copy has been looked for (§782): once per listener, so
    /// a copy dropped by a block or a report is never read back.
    private var exploreRestored = false
    static let exploreKeptFor: TimeInterval = 6 * 3600
    /// Which of myFAM's two pages is on (§550, `playfamTab`): every arrival
    /// opens on Playlists, the first (§1000).
    @Published var playfamTab: PlayfamTab = .mixes
    /// The scores and prices at the top of Playlists, as last answered, and
    /// the sport picked: turning to Explore and back neither blanks them nor
    /// moves the playlists under them (§1001).
    @Published var rails = LiveRailsHold()
    /// The morning's new mixes (§550, `freshMixes`): the server's word
    /// (`/api/mixes/fresh`) on which mixes this morning's edition wrote and
    /// nobody has played since, and the edition it is.
    @Published private(set) var freshIDs: [String] = []
    @Published private(set) var freshEdition = ""
    /// The edition whose dot was looked at (`fam.mixDotSeen`, the web's own
    /// key): kept on the phone, so the dot is back tomorrow and never twice
    /// today.
    @Published private(set) var mixDotSeen: String = UserDefaults.standard.string(forKey: "fam.mixDotSeen") ?? ""
    /// The myFAM screen itself is on show (`#screen-playfam.active`):
    /// looking at it is looking at the dot.
    var screenShowing: () -> Bool = { false }

    static let mixDotSeenKey = "fam.mixDotSeen"
    /// Asked every quarter hour while the app is in front (`startFreshMixChecks`).
    static let freshEvery: UInt64 = 15 * 60 * 1_000_000_000

    let api: FAMAPI
    var say: (String, String?, (() -> Void)?) -> Void = { _, _, _ in }

    init(api: FAMAPI) {
        self.api = api
        Self.live = self
    }

    /// The model in use, for a report sent from a sheet that holds none
    /// (`FAMReportSheet`): it drops the kept Explore (§740).
    static weak var live: MixesModel?

    func mix(_ id: String) -> Mix? { mixes.first { $0.id == id } }

    /// Signed out: nothing of the last account stays (its face included).
    func reset() {
        resets += 1
        followShown = [:]
        followSaved = []
        topicPending = [:]
        mixes = []
        state = .loading
        fromKept = false
        stale = false
        // The push state and the recommendations are the last account's
        // (`pushState = null`, 10.1 third set).
        push = nil
        pushPrefs = nil
        recommended = nil
        bankTags = [:]
        me = nil
        categories = nil
        categoriesAt = nil
        categoriesFailed = false
        // Screened for whoever asked it (blocks, reports): theirs alone,
        // on the device as in memory (§782; the shelf's `clear()` empties
        // the rest).
        mostPlayed = nil
        mostPlayedAt = nil
        exploreRestored = false
        shelf?.forgetRow(OfflineShelf.exploreFile)
        explorePage = nil
        categoryState = CategoryState()
        rails = LiveRailsHold()
        playfamTab = .mixes
        // The previous listener's new mix is not this one's.
        freshIDs = []
        freshEdition = ""
    }

    // MARK: - The morning's new mix (§550)

    /// The dot on the myFAM tab (`drawMixDot`): signed in, a mix new this
    /// morning, and this edition's dot not yet looked at.
    func showsMixDot(signedIn: Bool) -> Bool {
        signedIn && !freshIDs.isEmpty && !freshEdition.isEmpty && mixDotSeen != freshEdition
    }

    /// A mix's card says "New today" until it is played (`isFreshMix`).
    func isFresh(_ id: String) -> Bool { freshIDs.contains(id) }

    /// The tab was looked at (`clearMixDot`): this edition's dot is gone.
    func clearMixDot() {
        guard !freshEdition.isEmpty else { return }
        mixDotSeen = freshEdition
        UserDefaults.standard.set(freshEdition, forKey: Self.mixDotSeenKey)
    }

    /// Played is no longer new (`noteMixOpen(id, true)`).
    func notePlayed(_ id: String) {
        freshIDs.removeAll { $0 == id }
    }

    /// One ask (`checkFreshMixes`): a guest has none; any failure keeps
    /// what was drawn (a dot is never worth an error).
    func checkFreshMixes(signedIn: Bool) async {
        guard signedIn else {
            freshIDs = []
            freshEdition = ""
            return
        }
        guard let answer = try? await api.freshMixes() else { return }
        freshIDs = answer.fresh
        freshEdition = answer.edition
        // Looking at the tab right now is looking at it.
        if screenShowing() { clearMixDot() }
    }

    /// Asked when the app is in front - so on coming back to it too - and
    /// every quarter hour; the edition lands once a morning
    /// (`startFreshMixChecks`). Ends when the task is cancelled.
    func runFreshMixChecks(signedIn: @escaping @MainActor () -> Bool) async {
        while !Task.isCancelled {
            await checkFreshMixes(signedIn: signedIn())
            try? await Task.sleep(nanoseconds: Self.freshEvery)
        }
    }

    /// Every arrival on the screen (`openPlayFAM`): it opens on
    /// **Playlists**, the first page (§1000, reversing §691's Explore first),
    /// and the dot is looked at. Explore keeps the list picked.
    func arrived() {
        playfamTab = .mixes
        clearMixDot()
    }

    /// Arriving on the tab (`loadMixes`): a failure looks like one - the
    /// sentence in place of the list, whatever was drawn before - because
    /// an old list would read as a fresh one. A load after a failure starts
    /// over (§782: the sentence stayed up through the next ask, so a
    /// stalled launch read as broken for good): "Loading your playlists…",
    /// or the kept copy, while the read is out. With nothing fresh drawn
    /// yet the read asks again by itself (`FirstLoad`).
    func load() async {
        let asker = resets
        exploreAsk += 1
        restoreMostPlayed()
        Task { await loadCategories() }
        if state == .failed { state = .loading }
        paintKept()
        // Nothing answered yet (nothing drawn, or only the kept copy).
        let first = state == .loading || fromKept
        do {
            try await FirstLoad.read(retrying: first) { try await read() }
        } catch {
            // Left before it answered: the next arrival asks again.
            if Task.isCancelled { return }
            // Asked for the account before a sign-out: not this one's failure.
            guard asker == resets else { return }
            // With the playlists as last seen on screen they stay, and the
            // line above them says they are not today's.
            if fromKept && !mixes.isEmpty {
                stale = true
            } else {
                state = .failed
            }
        }
    }

    /// The playlists as last seen (§762, `famLastMixes`), on the first
    /// frame while the read is out - only into an empty, unanswered list.
    func paintKept() {
        guard mixes.isEmpty, state == .loading,
              let data = shelf?.rememberedRow(OfflineShelf.mixesFile),
              let kept = try? FAMAPI.decoder.decode(MixesPage.self, from: data),
              !kept.mixes.isEmpty else { return }
        mixes = kept.mixes
        state = .ready
        fromKept = true
    }

    /// One read of the playlists, kept for the next cold open.
    private func read() async throws {
        let asker = resets
        let asked = shelf?.account ?? 0
        let (found, data) = try await api.mixesKeeping()
        // Another account's, asked for before a sign-out: these names are on
        // the first screen, so they are never drawn for the next (§1004).
        guard asker == resets else { return }
        mixes = found
        state = .ready
        fromKept = false
        stale = false
        shelf?.rememberRow(data, as: OfflineShelf.mixesFile, atMost: 300_000, asked: asked)
    }

    /// The mixes, read now, or the reason they could not be (Add to myFAM
    /// Playlist, which says so in a toast rather than an empty sheet).
    func loadOrThrow() async throws {
        try await read()
    }

    // Warmed at launch, before the tab is ever shown (a faster start):
    // the playlists, the categories and Most Played, each asked at once
    // beside DailyFAM's feed (`AppModel.warmBehindFeed`). This reverses
    // "one request after the other - never beside anything else" (§782;
    // the owner, 12.5: yes to asking all tabs at once): a stalled server
    // turned the queue into a minute of nothing loading. The tab's arrival
    // still asks for all three afresh; this only means it draws at once.

    /// The playlists, asked once; true when they were answered.
    func warmPlaylists() async -> Bool {
        let asker = resets
        do {
            try await read()
            return asker == resets
        } catch {
            guard asker == resets else { return false }
            // dailyFAM draws them too (§998): nothing to show says so
            // rather than loading for good.
            if !Task.isCancelled && state == .loading { state = .failed }
            return false
        }
    }

    /// dailyFAM's playlists (§998, `homeMixTiles`): the server's order, then
    /// any it has not placed - past the four, or just made - the newest first.
    func homeTop(_ limit: Int) -> [Mix] {
        let placed = mixes.filter { ($0.top ?? 0) > 0 }.sorted { ($0.top ?? 0) < ($1.top ?? 0) }
        let rest = mixes.filter { ($0.top ?? 0) == 0 }.sorted { $0.createdAt > $1.createdAt }
        return Array((placed + rest).prefix(limit))
    }

    /// dailyFAM's categories (§1046, `homeCategories`): the ones followed, in
    /// the order kept, each with its star, then the main ones not followed,
    /// in the server's order. Nil until there is an answer or a kept one.
    var homeCategories: [HomeCategory]? {
        guard let page = categories else { return nil }
        // A follow or unfollow not yet read back shows as it was asked.
        var mine: [CategoryNode] = page.saved ? page.mine.filter { follows($0.id) } : []
        for id in followShown.keys.sorted() where follows(id) && !mine.contains(where: { $0.id == id }) {
            if let node = page.all.first(where: { $0.id == id }) {
                mine.append(node)
            } else if let main = page.facets.first(where: { $0.id == id }) {
                // The main ones are not in `all`, and are what Explore's list offers.
                mine.append(CategoryNode(id: main.id, label: main.label, facet: main.id, icon: main.icon))
            }
        }
        let followed: [HomeCategory] = mine.map { node in
            // One followed this second has no drawing of its own yet: its heading's.
            let facet: String = self.facet(of: node.id).isEmpty ? (node.facet ?? "") : self.facet(of: node.id)
            let icon: String = node.icon ?? page.facets.first { $0.id == facet }?.icon ?? ""
            return HomeCategory(id: node.id, label: node.label, icon: icon, facet: facet, followed: true)
        }
        let rest: [HomeCategory] = page.facets
            .filter { facet in !mine.contains { $0.id == facet.id } }
            .map { HomeCategory(id: $0.id, label: $0.label, icon: $0.icon ?? "", facet: $0.id, followed: false) }
        return followed + rest
    }

    /// The categories; true when it was answered.
    func warmCategories() async -> Bool {
        await loadCategories()
    }

    /// When they last came from the server, for dailyFAM's own ask
    /// (`CATEGORIES_FRESH_MS`): the answer carries the whole tree, some
    /// 70 KB, for a few tiles. Explore asks on every arrival, as before.
    private var categoriesAt: Date?

    func freshenCategories() async {
        if let at = categoriesAt, Date().timeIntervalSince(at) < 5 * 60 { return }
        _ = await loadCategories()
    }

    /// Explore's Most Played (§740), its first list; true when it was
    /// answered for the listener who asked.
    func warmMostPlayed() async -> Bool {
        let asker = resets
        let asked = shelf?.account ?? 0
        guard let read = try? await api.exploreListKeeping(FAMAPI.mostPlayed),
              asker == resets else { return false }
        keepMostPlayed(read.0, bytes: read.1, asked: asked)
        return true
    }

    /// The list Explore last drew, and which it was: turning to Playlists
    /// takes the panel down, and turning back draws it at once (§1004). Not
    /// published: only the panel reads it, as it opens. Never older than
    /// Most Played's own kept copy may be.
    private var explorePage: (list: String, page: ExploreList, at: Date)?

    func holdExplore(_ page: ExploreList, as list: String) {
        explorePage = (list: list, page: page, at: Date())
    }

    func heldExplore(_ list: String) -> ExploreList? {
        guard let held = explorePage, held.list == list,
              Date().timeIntervalSince(held.at) < Self.exploreKeptFor else { return nil }
        return held.page
    }

    /// Counts `reset`s: an answer asked for before one (another account's,
    /// screened for them) is never kept for whoever comes after (§740).
    private(set) var resets = 0

    /// A block or a report changes what Explore may show (§740): no page
    /// screened before it is drawn again.
    func forgetMostPlayed() {
        explorePage = nil
        mostPlayed = nil
        mostPlayedAt = nil
        // The device's copy too (§782), and it is not looked for again.
        exploreRestored = true
        shelf?.forgetRow(OfflineShelf.exploreFile)
    }

    /// Explore's Most Played, kept from an answer (§740) - and, with the bytes it
    /// came as, on the device for the next launch (§782). `asked`: the
    /// shelf's account when the read went out (`shelfAccount`), so an
    /// answer that lands after a sign-out is never kept for the next
    /// listener.
    func keepMostPlayed(_ page: ExploreList, bytes: Data? = nil, asked: Int = 0) {
        mostPlayed = page
        mostPlayedAt = Date()
        guard let bytes else { return }
        shelf?.rememberRow(bytes, as: OfflineShelf.exploreFile, atMost: Self.exploreKeepMax, asked: asked)
    }

    /// Which listener the shelf holds now, read before a request whose
    /// answer will be kept.
    var shelfAccount: Int { shelf?.account ?? 0 }

    /// The largest list or category tree worth keeping on the device.
    static let exploreKeepMax = 600_000

    /// The device's copy of Most Played into memory when memory holds none (§782),
    /// with the time it was kept - the file's own date - so `exploreKeptFor`
    /// still decides whether it is drawn.
    func restoreMostPlayed() {
        guard mostPlayed == nil, !exploreRestored, let shelf else { return }
        exploreRestored = true
        guard let at = shelf.rememberedRowDate(OfflineShelf.exploreFile),
              Date().timeIntervalSince(at) < Self.exploreKeptFor,
              let data = shelf.rememberedRow(OfflineShelf.exploreFile),
              let kept = try? FAMAPI.decoder.decode(ExploreList.self, from: data) else { return }
        mostPlayed = kept
        mostPlayedAt = at
    }

    /// The kept Most Played, or nil when there is none or it is too old to draw.
    var keptMostPlayed: ExploreList? {
        guard let page = mostPlayed, let at = mostPlayedAt,
              Date().timeIntervalSince(at) < Self.exploreKeptFor else { return nil }
        return page
    }

    /// Asked with every arrival on the tab; a failure keeps the last
    /// answer. The tree as last answered is kept on the device (§782) and
    /// drawn while the first read is out, so the dropdown's names are there on a cold
    /// open. True when the server answered.
    @discardableResult
    func loadCategories() async -> Bool {
        if categories == nil, let data = shelf?.rememberedRow(OfflineShelf.categoriesFile),
           let kept = try? FAMAPI.decoder.decode(CategoriesPage.self, from: data) {
            categories = kept
        }
        if categoriesFailed { categoriesFailed = false }
        let asker = resets
        let asked = shelf?.account ?? 0
        // Never older than what is drawn: a slow answer from before a
        // follow would take its star back (the web's `catDataReq`).
        categoryAsks += 1
        let ask = categoryAsks
        let saved = followSaved
        let answer = try? await api.categoriesKeeping()
        guard asker == resets, ask > categoryDrawn else { return false }
        guard let read = answer else {
            if categories == nil && !Task.isCancelled { categoriesFailed = true }
            return false
        }
        categories = read.0
        categoryDrawn = ask
        // Read back: the answer says it now. Not before - a follow whose
        // read failed was undone by the next one's whole list (§1052).
        for id in saved { followShown[id] = nil }
        followSaved.subtract(saved)
        categoriesAt = Date()
        shelf?.rememberRow(read.1, as: OfflineShelf.categoriesFile, atMost: Self.exploreKeepMax, asked: asked)
        return true
    }

    func follows(_ id: String) -> Bool {
        // A tap not yet answered reads as it asked (§642).
        if let shown = followShown[id] { return shown }
        return categories?.mine.contains { $0.id == id } ?? false
    }

    /// Follow or unfollow tapped and not yet read back, by node.
    @Published private(set) var followShown: [String: Bool] = [:]
    /// Those the server has kept, until a list read since says so.
    private var followSaved: Set<String> = []
    /// The asks so far, and the one whose answer is drawn.
    private var categoryAsks = 0
    private var categoryDrawn = 0

    /// Follow or unfollow one node (§642's category-follow): Following on
    /// the tap, the whole list sent, put back if refused; the list is read
    /// back afterwards without anyone waiting for it.
    func toggleFollow(_ id: String) async -> Bool {
        guard let page = categories else { return false }
        var ids = page.mine.map(\.id)
        for (other, on) in followShown where other != id {
            if on { if !ids.contains(other) { ids.append(other) } } else { ids.removeAll { $0 == other } }
        }
        let adding = !follows(id)
        if adding { if !ids.contains(id) { ids.append(id) } } else { ids.removeAll { $0 == id } }
        followShown[id] = adding
        followSaved.remove(id)
        // An answer asked for before this tap knows nothing of it.
        categoryAsks += 1
        categoryDrawn = categoryAsks
        let asker = resets
        do {
            try await api.followCategories(ids)
            guard asker == resets else { return false }
            if followShown[id] == adding { followSaved.insert(id) }
            say(adding ? "Added to your categories" : "Removed from your categories", nil, nil)
            Task { @MainActor in await self.loadCategories() }
            return true
        } catch {
            guard asker == resets else { return false }
            if followShown[id] == adding { followShown[id] = nil }
            say(Self.sentence(error, else: "Could not save that"), nil, nil)
            return false
        }
    }

    /// The subject catalogue and the facets' names (`/api/preferences`,
    /// once): the mix pages read it.
    func loadVocabulary() async {
        guard subjects.isEmpty, let page = try? await api.catalogue() else { return }
        subjects = page.catalogue
        tagParent = page.tagParent ?? [:]
        tagLabels = page.tagLabels ?? [:]
    }

    /// The catalogue, the recommended order and whether this server can
    /// push - asked once a mix page opens (`openMix`).
    func loadForPage() async {
        await loadVocabulary()
        if let rec = try? await api.recommendedTopics() { recommended = rec }
        if bankTags.isEmpty, let bank = try? await api.topicBank() {
            var tags: [String: [String]] = [:]
            for t in bank { tags[t.id] = t.tags ?? [] }
            bankTags = tags
        }
        await loadPushState()
        if me == nil, let found = try? await api.profile() { me = found }
    }

    /// The face a mix with nobody else in it shows (`mixOwnerFace`): your
    /// own name, handle and picture as your profile has them - nil when
    /// none is known, so nothing is drawn rather than something invented.
    func ownFace(fallbackName: String?) -> MixPerson? {
        let name = (me?.name ?? "").isEmpty ? (fallbackName ?? "") : (me?.name ?? "")
        let handle = me?.handle ?? ""
        if name.isEmpty && handle.isEmpty { return nil }
        return MixPerson(name: name, handle: handle, avatar: me?.avatar, owner: true, you: nil)
    }

    /// The server's answer replaces the local copy, by id (`saveMix`).
    func keep(_ mix: Mix) {
        // Its place on dailyFAM is the list's to say, not one answer's.
        if let i = mixes.firstIndex(where: { $0.id == mix.id }) {
            var kept = mix
            if kept.top == nil { kept.top = mixes[i].top }
            mixes[i] = kept
        } else {
            mixes.append(mix)
        }
    }

    func drop(_ id: String) {
        mixes.removeAll { $0.id == id }
    }

    /// A topic added or taken out on the tap and not yet answered, by
    /// "mix|topic" (lower-cased): the rows read it first (§642).
    @Published private(set) var topicPending: [String: Bool] = [:]

    func topicShown(mix: String, topic: String) -> Bool? {
        topicPending[mix + "|" + topic.lowercased()]
    }

    /// Add or remove one topic, shown on the tap; the last tap's answer
    /// settles it, and a refusal puts it back (`update` says why).
    @discardableResult
    func setTopic(mix: String, topic: String, add: Bool) async -> Mix? {
        let key = mix + "|" + topic.lowercased()
        topicPending[key] = add
        let saved = await update(mix, [add ? "add" : "remove": [topic]])
        if topicPending[key] == add { topicPending[key] = nil }
        return saved
    }

    /// Any write to a mix: the answer kept, the server's sentence said on a no.
    @discardableResult
    func update(_ id: String, _ body: [String: Any]) async -> Mix? {
        do {
            let mix = try await api.updateMix(id, body)
            keep(mix)
            return mix
        } catch {
            say(Self.sentence(error, else: "Could not save that playlist"), nil, nil)
            return nil
        }
    }

    static func sentence(_ error: Error, else fallback: String) -> String {
        if case let FAMError.refused(_, message) = error, !message.isEmpty { return message }
        if case let FAMError.signedOut(message) = error, !message.isEmpty { return message }
        return fallback
    }

    // MARK: - Notifications (§562)

    /// `/api/push`, asked once (`loadPushState`; Settings and a mix page).
    func loadPushState() async {
        guard push == nil, let found = try? await api.pushStatus() else { return }
        push = found
        pushPrefs = found.prefs
    }

    /// `dailyTimeSummary`: when the daily reminder goes and where that came
    /// from, in one phrase ("" before the choices are known).
    var dailyTimeSummary: String {
        guard let p = pushPrefs else { return "" }
        if !p.daily { return "Off" }
        let when = Self.timeLabel(p.dailyTime)
        if p.dailySource == "learned" { return when + " (when you usually listen)" }
        if p.dailySource == "default" { return when + " (until we learn when you listen)" }
        return when
    }

    /// The honest sentence wherever a choice only reaches a phone through
    /// Apple's push service, which the server does not send yet (APNs
    /// comes after 1.0): the choice is kept, and governs any browser where
    /// the listener allowed FAM's notifications.
    static let iPhoneLater = "Notifications on iPhone come in a later version."

    /// `mixWhenNote`, for this phone: the server's reason where it cannot
    /// deliver at all, the reminder's state, and the sentence above.
    var reminderNote: String {
        guard let push = push else { return "One reminder a day for all your playlists." }
        if !push.available {
            let reason = push.reason ?? ""
            return reason.isEmpty ? Self.iPhoneLater : reason
        }
        guard let p = pushPrefs else {
            return "One reminder a day for all your playlists. " + Self.iPhoneLater
        }
        if !p.daily { return "Your daily reminder is off. Turn it on in Settings." }
        if push.subscribed == true {
            return "We\u{2019}ll tell you in your browser at " + dailyTimeSummary
                + ", once a day for all your playlists. " + Self.iPhoneLater
        }
        return "One reminder a day for all your playlists, at " + dailyTimeSummary + ". " + Self.iPhoneLater
    }

    /// `savePushPrefs`: one or more choices, with the listener's clock
    /// (`listenerZone`); the server's sentence on a refusal.
    @discardableResult
    func savePushPrefs(_ changes: [String: Any]) async -> Bool {
        var body = changes
        body["tz"] = FAMAPI.listenerZone
        do {
            let answer = try await api.savePushPrefs(body)
            if let prefs = answer.prefs { pushPrefs = prefs }
            return true
        } catch {
            say(Self.sentence(error, else: "That could not be saved."), nil, nil)
            return false
        }
    }

    /// `setDailyTime`: "HH:MM", or "" for when they usually listen. This
    /// phone cannot be told yet, so the toast says so unless a browser of
    /// theirs is (`afterPushChoice`).
    func setDailyTime(_ hhmm: String) async {
        guard await savePushPrefs(["daily": true, "daily_at": hhmm]) else { return }
        if push?.subscribed == true {
            say("We\u{2019}ll tell you at " + dailyTimeSummary, nil, nil)
        } else {
            say("Saved \u{2014} notifications on iPhone come in a later version", nil, nil)
        }
    }

    /// `setPushSwitch`: `daily`, `breaking` or `finals`, On or Off.
    func setPushSwitch(_ name: String, on: Bool) async {
        guard await savePushPrefs([name: on]) else { return }
        say(on ? "On" : "Off", nil, nil)
    }

    /// Settings pinned another zone (`setTimeZone`): the reminder and the
    /// quiet hours keep the same clock. Quiet, as the web's is.
    func sendZone() async {
        guard pushPrefs != nil else { return }
        if let answer = try? await api.savePushPrefs(["tz": FAMAPI.listenerZone]),
           let prefs = answer.prefs {
            pushPrefs = prefs
        }
    }

    // MARK: - Subjects

    func subject(_ id: String) -> Subject? { subjects.first { $0.id == id } }

    /// Add topics' suggestions (`renderAddTopics`): "{Facet} · new
    /// briefing every day", "Topic · new briefing every day" with none.
    func addTopicsSub(_ s: Subject) -> String {
        (facetLabel(s) ?? "Topic") + " · new briefing every day"
    }

    /// "{Facet} · new briefing every day", or just the second half.
    func subjectSub(_ s: Subject) -> String {
        if let facet = facetLabel(s) { return "\(facet) · new briefing every day" }
        return "new briefing every day"
    }

    func facetLabel(_ s: Subject) -> String? {
        guard let tag = s.tags?.first else { return nil }
        var top = tag
        var seen = 0
        while let up = tagParent[top], !up.isEmpty, seen < 8 { top = up; seen += 1 }
        return tagLabels[top] ?? tagLabels[tag]
    }

    /// The base subject of an item id (`f:nfl~Eagles` → `nfl`).
    static func base(_ id: String) -> String {
        guard id.hasPrefix("f:") else { return id }
        let rest = id.dropFirst(2)
        return String(rest.split(separator: "~", maxSplits: 1).first ?? "")
    }

    /// The order to offer subjects in: the server's when personalised,
    /// else the catalogue in the listener's interest order, re-ranked by
    /// facet overlap with what the mix already holds (`recRanked`).
    /// Subjects already in the mix are left out when `excludingMix`.
    func recommendations(for mix: Mix?, excludingMix: Bool) -> [Subject] {
        let inMix = Set((mix?.items ?? []).map { Self.base($0.id) })
        var ordered: [Subject]
        if let rec = recommended, rec.personalised {
            // The server's order only (`recRanked`): what it does not rank
            // is not recommended.
            let byId = Dictionary(subjects.map { ($0.id, $0) }, uniquingKeysWith: { a, _ in a })
            var named: Set<String> = []
            ordered = []
            for id in rec.order {
                guard let s = byId[Self.base(id)], !named.contains(s.id) else { continue }
                named.insert(s.id)
                ordered.append(s)
            }
        } else {
            ordered = byMixFacets(followRanked(), mix: mix)
        }
        return excludingMix ? ordered.filter { !inMix.contains($0.id) } : ordered
    }

    /// A subject's tags and the parent of each (`facetsOf`).
    private func facets(_ tags: [String]) -> Set<String> {
        var out: Set<String> = []
        for g in tags {
            out.insert(g)
            if let up = tagParent[g], !up.isEmpty { out.insert(up) }
        }
        return out
    }

    /// The catalogue in interest order (`followRanked`): a chosen subject
    /// first, then subjects under a chosen facet. Interests are your
    /// profile's (`interests_chosen`, up to twelve), else every facet.
    private func followRanked() -> [Subject] {
        var want: [String: Int] = [:]
        let chosen = me?.interestsChosen ?? []
        let shown = chosen.isEmpty ? (me?.interestsShown ?? []) : chosen
        if shown.isEmpty {
            for facet in tagLabels.keys { want[facet] = 2 }
        } else {
            for row in shown {
                if row.kind == "topic" {
                    if let c = subject(row.id) {
                        want["id:" + c.id] = 3
                        for g in c.tags ?? [] { want[g] = max(want[g] ?? 0, 1) }
                    }
                } else {
                    want[row.id] = 2
                }
            }
        }
        var scored: [(subject: Subject, score: Int, index: Int)] = []
        for (index, c) in subjects.enumerated() {
            var score = want["id:" + c.id] ?? 0
            for k in facets(c.tags ?? []) { score = max(score, want[k] ?? 0) }
            scored.append((subject: c, score: score, index: index))
        }
        scored.sort { a, b in a.score != b.score ? a.score > b.score : a.index < b.index }
        return scored.map { $0.subject }
    }

    /// The catalogue in the listener's interest order (`followRanked`),
    /// for Add topics' teams and topics.
    func interestOrder() -> [Subject] { followRanked() }

    /// Tags for anything that can sit in a mix (`itemTags`): a followed
    /// subject's, an older bank episode's, or none for a typed topic.
    private func itemTags(_ id: String) -> [String] {
        let base = Self.base(id)
        if id.hasPrefix("f:"), let c = subject(base) { return c.tags ?? [] }
        return bankTags[base] ?? []
    }

    /// Re-ranked by how many of the mix's items share each facet.
    private func byMixFacets(_ ranked: [Subject], mix: Mix?) -> [Subject] {
        var want: [String: Int] = [:]
        for item in mix?.items ?? [] {
            let tags = itemTags(item.id)
            for k in facets(tags) { want[k] = (want[k] ?? 0) + 1 }
        }
        if want.isEmpty { return ranked }
        var scored: [(subject: Subject, score: Int, index: Int)] = []
        for (index, c) in ranked.enumerated() {
            var score = 0
            for k in facets(c.tags ?? []) { score += want[k] ?? 0 }
            scored.append((subject: c, score: score, index: index))
        }
        scored.sort { a, b in a.score != b.score ? a.score > b.score : a.index < b.index }
        return scored.map { $0.subject }
    }

    // MARK: - People

    /// The people line under a mix's name (`mixPeopleLine`).
    static func peopleLabel(_ people: [MixPerson]) -> String {
        func name(_ p: MixPerson, lower: Bool) -> String {
            if p.you == true { return lower ? "you" : "You" }
            if let n = p.name, !n.isEmpty { return n }
            if let h = p.handle, !h.isEmpty { return "@" + h }
            return ""
        }
        guard let first = people.first else { return "" }
        if people.count == 1 { return name(first, lower: false) }
        if people.count == 2 { return "\(name(first, lower: false)) and \(name(people[1], lower: true))" }
        return "\(name(first, lower: false)) + \(people.count - 1)"
    }

    /// "joint · Sam's" / "joint · with 2 others" (`jointLabel`).
    static func jointLabel(_ m: Mix) -> String {
        if !m.isOwner {
            let owner = m.people.first { $0.owner == true }
            let who = owner?.name.flatMap { $0.isEmpty ? nil : $0 }
                ?? owner?.handle.flatMap { $0.isEmpty ? nil : "@" + $0 } ?? "another listener"
            return "joint · \(who)’s"
        }
        let others = m.people.filter { $0.owner != true && $0.you != true }.count
        if others == 0 { return "joint" }
        return others == 1 ? "joint · with 1 other" : "joint · with \(others) others"
    }

    static func briefings(_ n: Int) -> String { n == 1 ? "1 briefing" : "\(n) briefings" }

    /// 24-hour "HH:MM" as the web shows it: "7:05 AM".
    static func timeLabel(_ hhmm: String) -> String {
        let parts = hhmm.split(separator: ":").compactMap { Int($0) }
        guard parts.count == 2 else { return hhmm }
        let h = parts[0] % 12 == 0 ? 12 : parts[0] % 12
        return String(format: "%d:%02d %@", h, parts[1], parts[0] < 12 ? "AM" : "PM")
    }
}

/// myFAM's two tabs (§550, `showPlayfamTab`; §691): `categories`, shown as
/// **Explore**, and `mixes`, shown as **Playlists** and first (§1000). The cases
/// keep the old names, as the web's ids do (`names-swapped`).
enum PlayfamTab: Equatable {
    case mixes
    case categories
}

/// A mix playing as a playlist (`mixPlay`): which item, which have played.
struct MixPlaylist: Equatable {
    var mixID: String
    var name: String
    var items: [MixItem]
    /// Indexes into `items`, in the order they play.
    var order: [Int]
    var pos: Int
    var failures = 0
    /// Items whose first audio arrived (the glide's "Played").
    var played: Set<Int> = []
    /// Somebody else's public mix: not yours to edit, not yours to note.
    var mine: Bool
    /// The episode the playlist is on (`mixPlay.key`): a fresh key for each
    /// item played, carried by that episode (`Episode.mixKey`) and by any Go
    /// Deeper detour off it (`Episode.mixDetour`, §519).
    var key: String = ""
    /// The playlist's episode a Go Deeper interrupted part way, to resume
    /// where it was once the detour is over (the owner's call, differing
    /// from the web's §519, which moves on to the next episode).
    var interrupted: InterruptedItem?
    /// The episode key already taken out of its mix (`mixPlay.removedKey`):
    /// a second press must not take the one before it.
    var removedKey: String = ""
    /// Nil while `pos` is -1: the item playing was taken out of the
    /// playlist and the next one is still to come.
    var current: MixItem? { pos >= 0 && pos < order.count ? items[order[pos]] : nil }

    /// "Thursday, November 12, 2026", for `{date}` (the device's clock).
    static func today() -> String {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US")
        f.dateFormat = "EEEE, MMMM d, yyyy"
        return f.string(from: Date())
    }

    /// The words an item is asked for as today's edition (`playMixItem`).
    static func prompt(_ item: MixItem) -> (words: String, dated: Bool) {
        if !item.prompt.isEmpty && !item.dailyPrompt.isEmpty { return (item.prompt, true) }
        if !item.dailyPrompt.isEmpty {
            return (item.dailyPrompt.replacingOccurrences(of: "{date}", with: today()), true)
        }
        return (item.query, false)
    }
}

/// The playlist's episode as a detour left it: the episode, the id of the
/// audio heard (`X-FAM-Episode`, so the same audio replays, never rewritten)
/// and the position to seek back to.
struct InterruptedItem: Equatable {
    var episode: Episode
    var episodeID: String
    var position: Double
}
