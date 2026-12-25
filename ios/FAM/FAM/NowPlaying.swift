import Combine
import Foundation
import SwiftUI
import UIKit

/// One episode as the app asked for it: what it is, where it came from,
/// and what the player should say about it. Built at the tap, before audio.
struct Episode: Equatable {
    var key: EpisodeKey
    var title: String
    var surface: String
    var topicID: String = ""
    /// Typed by the listener (a Go Deeper they wrote): held to their AI answer.
    var own: Bool = false
    var picture: URL?
    /// A tile's title stands; only a typed question's title is replaced by
    /// the writer's (`titleOverridden` on the web).
    var titleOverridden: Bool = true
    /// A replay only, never written anew: a category's episodes, queued
    /// after the one tapped (`cachedOnly` on the web's queue entry).
    var cachedOnly: Bool = false
    /// A kept episode's id (`X-FAM-Episode`): a message's Listen replays the
    /// sender's exact episode (§288); "" asks the question as usual.
    var episodeID: String = ""
    /// A Go Deeper's base: the id of the episode it follows (`heard=`), so
    /// the server knows what that one said. "" for anything else.
    var heardID: String = ""
    /// A myFAM playlist's own episode: the playlist's key while it plays it
    /// (`fromMix`, `mixPlay.key` on the web).
    /// The myFAM mix this episode is played from (§656), sent as `mix` so a
    /// free listener's half of it is counted. Empty off a mix.
    var mixID: String = ""
    var mixKey: String = ""
    /// A Go Deeper off a playlist's episode, or off a follow-up already on
    /// that detour (§519, `mixDetour`): the playlist waits behind it and
    /// carries on from its next episode when this ends, is skipped or fails.
    var mixDetour: String = ""
    /// One of a category's episodes, played or queued from its list
    /// (`fromCategory`): the rest of that list stays queued behind it.
    var fromCategory: Bool = false
    /// One of a DailyFAM rail's tiles queued by its Play all (§543,
    /// `fromRail`): ended, like a category's, by anything else starting.
    var fromRail: Bool = false
    /// Played from the Queue, which keeps a category's list as it is.
    var queued: Bool = false
    /// The ids of what the listener attached (`attach=`): such an episode is
    /// never stored - no history row, no resume, not queueable (§op-attachments).
    var attach: String = ""
    /// A private search or Go Deeper (§282, §285): `private=1`, and no
    /// search / complete / skip event, history row or resume position.
    var isPrivate: Bool = false
    /// A vibe's post playing where it sits (§547, `inPlace`): the full
    /// player does not open over the posts screen while it is showing.
    var inPlace: Bool = false
    /// The tile's team logos (§822, `PLAYER_CARD.tileLogos`): drawn at once,
    /// and they stand - a game card's two sides were read from the
    /// scoreboard, not words. [] off a tile: the card's answer decides.
    var logos: [EpisodeLogo] = []

    /// Whether listening to it may be written down anywhere (history,
    /// resume): not for a private one, nor one built on an attachment.
    var keepsRecord: Bool { !isPrivate && attach.isEmpty }
}

/// A queued episode (§190): client state only, never sent to the server.
struct QueueEntry: Identifiable, Equatable {
    let id = UUID()
    var episode: Episode
}

/// Something just queued, flying to the Queue button or the mini player's
/// picture (`Motion.toQueue`): a 28x22 copy of its picture.
struct QueueFlight: Identifiable, Equatable {
    let id = UUID()
    var picture: URL?
    /// The card it was queued from, in the window, when it is on screen.
    var from: CGRect? = nil
}

/// One tile of the What's next grid.
struct NextUpTile: Identifiable {
    let id = UUID()
    var title: String
    var sub: String
    /// The Go Deeper suggestion, played as a follow-up of this episode.
    var deeper: Bool
    var episode: Episode?
}

/// Everything about the episode playing that is not the audio itself: the
/// thread and the writer's title (`/api/next`), its picture
/// (`/api/episode/card`), its sources, whether it is saved or vibed, the
/// captions, the queue, the What's next grid, and what the taste model and
/// the listening history are told. Ported from the web player
/// (`static/index.html`: `populatePlayer`, `speakText`, `fetchEpisodeThread`,
/// `fetchEpisodeSources`, `askPlayerCard`, `refreshSavedState`, `toggleCC`,
/// `recordFamEvent`, `noteResume`, `noteListen`, `maybeOfferNextUp`).
@MainActor
final class NowPlayingModel: ObservableObject {
    static let finishedShare = 0.85          // FINISHED_SHARE
    static let railHeardShare = 0.5          // RAIL_HEARD_SHARE (§837)
    static let resumeEvery: TimeInterval = 15 // RESUME_EVERY_MS
    static let skipAfter: Double = 5          // a skip counts after 5 s
    /// Where §519 remembered captions on this device ("1" on, "0" off).
    /// Nothing is kept any more (11.16 notes); the old value is removed.
    private static let oldCaptionsKey = "fam.captions"

    @Published private(set) var episode: Episode?
    @Published private(set) var title = ""
    @Published private(set) var explicit = false
    @Published private(set) var thread = ""
    /// The episode's other loose ends (§710), beside `thread` and off the
    /// same `/api/next` answer (`episodeThreads`).
    @Published private(set) var threads: [String] = []
    @Published private(set) var picture: URL?
    @Published private(set) var searcher = ""
    /// The team logos over the picture's bottom left (§822): the tile's,
    /// else `/api/episode/card`'s, which reads the written title too.
    @Published private(set) var logos: [EpisodeLogo] = []
    @Published private(set) var sources: Sources?
    @Published private(set) var saved = false
    @Published private(set) var vibed = false
    /// The save and VIBE! bursts (`Motion.celebrate`): counted up only when
    /// the listener turns one on, never when painted from the server.
    @Published private(set) var savedBurst = 0
    @Published private(set) var vibedBurst = 0
    /// The captions card (§519): off at the start of every episode,
    /// however the last one was heard (11.16 notes).
    @Published private(set) var captionsOn = false
    @Published private(set) var sentences: [String] = []
    @Published private(set) var captionStarts: [Double]?
    @Published private(set) var captionsDone = false
    @Published private(set) var queue: [QueueEntry] = []
    @Published private(set) var nextUp: [NextUpTile] = []
    /// Counts the episodes that ended into the Go Deeper sheet (§886): the
    /// player opens the sheet each time this moves.
    @Published private(set) var endedIntoGoDeeper = 0
    @Published private(set) var toast: Toast?
    /// The friends who listened to the episode playing (§543), drawn top
    /// left of the picture; nil draws nothing (`playerFriends`).
    @Published private(set) var listenedFriends: PlayerFriends?
    /// Who has watched your vibe of the episode playing (§806), drawn
    /// under the friends' faces; nil or empty draws nothing.
    @Published private(set) var storyWatchers: [StoryWatcher]?
    /// A DailyFAM tile's own friends, noted at the tap by its id, so a tile
    /// played from DailyFAM draws them at once (`myFamTopics[bankTopicId]`).
    var tileFriends: [String: PlayerFriends] = [:]
    /// "Added to Queue · Open": whoever is on screen opens the Queue sheet.
    @Published var showQueue = false
    /// Go Deeper is open (`goDeeperIsOpen`): an episode ending under it
    /// starts nothing - no queue, no playlist, no What's next (10.1).
    var goDeeperOpen = false
    /// The VIBE! story editor is up (`vibeComposerIsOpen`, §550).
    var vibeEditorOpen: () -> Bool = { false }
    /// An episode that ended under the open editor: what comes next, held
    /// (`heldForVibe`). Anything else starting drops it.
    var heldForVibe: (() -> Void)?

    /// Who of your friends listened: everybody counted, and the faces
    /// (newest first) the pill and its sheet draw.
    struct PlayerFriends: Equatable {
        let count: Int
        let faces: [FriendFace]
    }

    struct Toast: Identifiable, Equatable {
        let id = UUID()
        let text: String
        var action: String?
    }

    let api: FAMAPI
    private let player: StreamPlayer
    /// Who to ask to play an episode (the app model, which owns the loading screen).
    var playEpisode: ((Episode) -> Void)?
    /// A typed Go Deeper opens the loading screen on the press (§643's
    /// loader-arrives B, §682): the speller's wait runs under step one. The
    /// app model's `cancelSeq` says whether Cancel came meanwhile.
    var openLoaderEarly: (() -> Void)?
    var closeLoaderEarly: (() -> Void)?
    var cancelMark: (() -> Int)?
    /// "Saved for Later · Open": the shelf (`openSaved`).
    var openSaved: () -> Void = {}
    var signedIn: () -> Bool = { false }
    /// The player's own save answered (§691): the query, the minutes and
    /// whether it is now on the shelf, so a playlist's row for the same
    /// episode carries the same heart (`noteMixSaved`).
    var savedChanged: (String, Double, Bool) -> Void = { _, _, _ in }

    /// A save made off the player - a playlist row's heart (§691,
    /// `toggleMixRowSave` → `setSaved`): if it is the episode on the
    /// player, the player's own control follows.
    func noteSaved(query: String, minutes: Double, on: Bool) {
        guard let ep = episode, ep.key.query == query, ep.key.minutes == minutes else { return }
        saved = on
    }
    /// Whether the full player is on screen: What's next is offered there
    /// only, never under the mini bar (`post-episode-grid`).
    var playerShowing: () -> Bool = { true }
    /// Whether the phone is offline (`AppModel.isOffline`). What's next is
    /// not offered then (build 13's audit, the web's §694 review): with one
    /// tile enough to show it, its only tile would be a Go Deeper that
    /// cannot run.
    var offline: () -> Bool = { false }
    /// Private search is on (`privateSearch`): a Go Deeper started now is
    /// private too (§285).
    var privateOn: () -> Bool = { false }
    /// FAM's speller, for a typed follow-up (`acCorrectQuestion`).
    var speller: Speller?
    /// The AI question (`withAiConsent`): asked before any Go Deeper, the
    /// suggestion's too, with Go Deeper still open (`confirmGoDeeper`).
    var ensureConsent: () async -> Bool = { true }
    /// The tab under the player (`stack[0]` on the web): what a follow-up
    /// and What's next's tiles say they came from (`historySurface`).
    var tabSurface: () -> String = { "other" }
    /// The search page's Length (`selectedLengthMinutes`), for a tile that
    /// is not a browse surface's (`episodeMinutes`).
    var searchLength: () -> Double = { FAMAPI.browseMinutes }
    /// `/api/next` answered for the episode playing: the app model asks
    /// whether its subject is worth following (§696, `maybeAskFollow`) -
    /// the episode, and the brief's subject when the answer carried one.
    var askFollow: (Episode, String) -> Void = { _, _ in }
    /// Something was queued: its picture flies to the Queue (`Motion.toQueue`).
    @Published var queueFlight: QueueFlight?

    private var run = 0
    private var reported = false
    /// Half of this episode heard: its tile is off the rails (§837).
    private var halfHeard = false
    private var lastResume = Date.distantPast
    private var titleFinal = false
    private var sourcesShown = false
    /// What the picture is (`PLAYER_CARD`): a borrowed one (`fallback`) may
    /// be replaced by any later answer, a placed one only by nothing.
    private var cardBorrowed = false
    private var cardPlaced = false
    private var cancellables = Set<AnyCancellable>()
    private var toastAction: (() -> Void)?

    init(api: FAMAPI, player: StreamPlayer) {
        self.api = api
        self.player = player
        // Pausing sends the position at once, as the web does.
        player.$phase
            .removeDuplicates()
            .sink { [weak self] phase in
                MainActor.assumeIsolated {
                    if phase == .paused { self?.sendResume() }
                }
            }
            .store(in: &cancellables)
        // Leaving the app sends the position too (`pagehide` on the web).
        NotificationCenter.default.publisher(for: UIApplication.didEnterBackgroundNotification)
            .sink { [weak self] _ in
                MainActor.assumeIsolated { self?.sendResume() }
            }
            .store(in: &cancellables)
        // The lock screen and Control Center show what the player shows:
        // the written title once it lands, and the picture as it settles
        // (a tile's, else `/api/episode/card`'s).
        $title.combineLatest($picture)
            .removeDuplicates { $0.0 == $1.0 && $0.1 == $1.1 }
            .sink { [weak self] title, picture in
                MainActor.assumeIsolated {
                    self?.player.showOnLockScreen(title: title, picture: picture)
                }
            }
            .store(in: &cancellables)
    }

    // MARK: - An episode's life

    /// Called at the tap, before any audio: an episode that was playing and
    /// is being left counts as skipped if it got far enough - unless a Go
    /// Deeper only interrupts it, to resume it afterwards (`reportSkip`
    /// false: a playlist's episode the owner's detour comes back to).
    func leaving(reportSkip: Bool = true) {
        if reportSkip { reportSkipIfAbandoned() } else { sendResume() }
        stopNextUp()
    }

    // MARK: - The title before the first word (`titleWatch`)

    /// A provisional title (`/api/next`'s `title`) that landed while the
    /// episode was still being made, so the player opens on it rather than
    /// on the question.
    private var earlyTitle: (key: EpisodeKey, title: String)?
    private var titleWatchTask: Task<Void, Never>?

    /// Every 2 s until the first audio, for an episode whose title the
    /// writer's may replace (`titleWatch`); a replay asks nothing.
    func watchTitle(_ ep: Episode) {
        titleWatchTask?.cancel()
        titleWatchTask = nil
        earlyTitle = nil
        guard !ep.titleOverridden, ep.episodeID.isEmpty else { return }
        let api = self.api
        titleWatchTask = Task { [weak self] in
            for _ in 0..<45 {
                try? await Task.sleep(nanoseconds: 2_000_000_000)
                if Task.isCancelled { return }
                let answer = try? await api.next(ep.key, cachedOnly: ep.cachedOnly)
                if Task.isCancelled { return }
                if let t = answer?.title, !t.isEmpty {
                    self?.earlyTitle = (key: ep.key, title: t)
                    return
                }
            }
        }
    }

    /// The first audio is playing: everything the player shows starts here.
    func begin(_ ep: Episode) {
        run += 1
        let mine = run
        episode = ep
        title = ep.title
        titleWatchTask?.cancel()
        titleWatchTask = nil
        if !ep.titleOverridden, let early = earlyTitle, early.key == ep.key { title = early.title }
        earlyTitle = nil
        explicit = false
        thread = ""
        threads = []
        picture = ep.picture
        cardBorrowed = false
        cardPlaced = false
        searcher = ""
        logos = EpisodeLogo.list(ep.logos)
        sources = nil
        sourcesShown = false
        saved = false
        vibed = false
        listenedFriends = nil
        storyWatchers = nil
        stopCaptions()
        captionsOn = false
        sentences = []
        captionStarts = nil
        captionsDone = false
        titleFinal = false
        reported = false
        halfHeard = false
        lastResume = Date()
        stopNextUp()

        if signedIn() {
            let heard = title
            // A private search is nobody's history, its searcher's included
            // (§282); an attachment's episode is never stored.
            // A replay from a category's list or Search DailyFAM is not
            // written down either (`historySurface`: `cachedOnly`).
            if ep.keepsRecord && !ep.cachedOnly {
                Task { await api.noteListen(ep.key, surface: ep.surface, title: heard,
                                            episode: player.episodeID) }
            }
            Task { if let s = try? await api.isSaved(ep.key), mine == run { saved = s } }
        }
        Task { await askCard(mine) }
        Task { await askThread(mine) }
        Task { await askSources(mine) }
        Task { await askFriends(ep, mine) }
        Task { await askWatchers(ep, mine) }
        Task { await watch(mine) }
        // Off at the start of every episode, however the last one was heard
        // (11.16 notes, reversing §519's remembered setting); the key §519
        // wrote is removed (`forgetCaptionsSetting`).
        UserDefaults.standard.removeObject(forKey: Self.oldCaptionsKey)
    }

    /// The episode played to its end.
    func ended() {
        guard let ep = episode else { return }
        // Played to its end: heard, however the bar was moved (§837).
        if !halfHeard && !ep.topicID.isEmpty {
            halfHeard = true
            onHalfHeard?(ep.topicID)
        }
        let whole = player.total
        if signedIn() && ep.keepsRecord {
            Task { await api.noteResume(ep.key, seconds: whole, title: title,
                                        duration: whole, episode: player.episodeID) }
        }
        reportComplete()
        let mine = run
        Task {
            await refreshThreadOnce(mine)
            await refreshSourcesOnce(mine)
        }
        // Ended under an open Go Deeper: the sound stops and the sheet
        // stays up on its own - nothing else starts over it (10.1).
        if goDeeperOpen { return }
        // Ended while the listener is making a vibe of it (§550,
        // `heldForVibe`): the mix, the queue and What's next wait until the
        // editor closes, posted or not, rather than moving on underneath it.
        // The audio itself is not paused; only the moving on waits.
        if vibeEditorOpen() {
            heldForVibe = { [weak self] in self?.carryOn(after: ep, mine) }
            return
        }
        carryOn(after: ep, mine)
    }

    /// What comes after an episode's end (`carryOn`): the playlist's next,
    /// else the Queue's, else What's next on the full player.
    private func carryOn(after ep: Episode, _ mine: Int) {
        // A playlist's episode, or a Go Deeper detour off it, plays the
        // playlist's next instead of offering What's next (`fromMix`, §519).
        if onEnded?(ep) == true { return }
        if let next = queue.first {
            queue.removeFirst()
            playQueued(next)
            return
        }
        // What's next is the full player's, never the mini bar's.
        guard playerShowing() else { return }
        Task { await offerNextUp(mine) }
    }

    /// The VIBE! editor closed (`closeVibeComposer`, §550): what an
    /// episode's end held while it was open goes on now - after a post or a
    /// back alike.
    func vibeEditorClosed() {
        let held = heldForVibe
        heldForVibe = nil
        held?()
    }

    /// The mini player's X, or a new episode replacing this one.
    func stopped() {
        // Nothing held for the vibe editor outlives the episode (§550).
        heldForVibe = nil
        reportSkipIfAbandoned()
        stopCaptions()
        captionsOn = false
        listenedFriends = nil
        storyWatchers = nil
        logos = []
        stopNextUp()
        run += 1
        episode = nil
    }

    // MARK: - Listening, as the taste model and history hear it

    /// The 1 s watch: 85% heard is finished; progress every 15 s.
    private func watch(_ mine: Int) async {
        while mine == run {
            try? await Task.sleep(nanoseconds: 1_000_000_000)
            guard mine == run, let ep = episode else { return }
            // Half heard: the tile it came from leaves the rails (§837, the
            // owner 12.9: "make it leave after 50% listened"), never the tap.
            if !halfHeard && !ep.topicID.isEmpty && player.total > 0
                && player.position / player.total >= Self.railHeardShare {
                halfHeard = true
                onHalfHeard?(ep.topicID)
            }
            if !reported && player.total > 0 && player.position / player.total >= Self.finishedShare {
                reportComplete()
            }
            if player.playing && Date().timeIntervalSince(lastResume) >= Self.resumeEvery {
                sendResume()
            }
            _ = ep
        }
    }

    private func reportComplete() {
        guard !reported, let ep = episode else { return }
        reported = true
        onHeard?()
        // A private episode's finish is not reported (§282).
        if ep.isPrivate { return }
        Task { await api.event("complete", topicID: ep.topicID, text: ep.key.query,
                               thread: thread, minutes: ep.key.minutes, episode: player.episodeID) }
    }

    private func reportSkipIfAbandoned() {
        // Abandoned part way: past 5 s, before the whole of it arrived.
        guard let ep = episode, !reported, player.position > Self.skipAfter,
              !player.complete else { return }
        reported = true
        if ep.isPrivate { return }
        Task { await api.event("skip", topicID: ep.topicID, text: ep.key.query,
                               minutes: ep.key.minutes, episode: player.episodeID) }
    }

    /// The play still waiting to jump to where it was left (`playToken`,
    /// `pendingResumeSeek`): until it has, its position is not a place to
    /// keep - near nothing, it would erase the one being gone to (§1001).
    var seekingPlay: Int?

    private func sendResume() {
        guard let ep = episode, signedIn(), player.position > 0,
              seekingPlay != player.playToken else { return }
        lastResume = Date()
        // No resume position for a private search (§282), nor for an
        // attachment's episode, which cannot be asked for again.
        guard ep.keepsRecord else { return }
        let duration = player.complete ? player.arrived : 0
        Task { await api.noteResume(ep.key, seconds: player.position, title: title,
                                    duration: duration, episode: player.episodeID) }
    }

    // MARK: - The thread and the writer's title (`fetchEpisodeThread`)

    private func askThread(_ mine: Int) async {
        // At the first word, +6 s and +20 s (`onFirstAudio`); again at the
        // end and when Go Deeper opens.
        await refreshThreadOnce(mine)
        try? await Task.sleep(nanoseconds: 6_000_000_000)
        guard mine == run else { return }
        await refreshThreadOnce(mine)
        try? await Task.sleep(nanoseconds: 14_000_000_000)
        guard mine == run else { return }
        await refreshThreadOnce(mine)
    }

    private func refreshThreadOnce(_ mine: Int) async {
        // A replay may be told about whatever is kept; anything else only
        // about what is current, or it would take a superseded episode's
        // title (`episodeReplay`, §143).
        guard let ep = episode, let answer = try? await api.next(ep.key, cachedOnly: ep.cachedOnly),
              mine == run else { return }
        if thread.isEmpty, let t = answer.thread, !t.isEmpty {
            thread = t
            threads = Array((answer.threads ?? []).prefix(3))
        }
        if answer.explicit == true { explicit = true }
        // "Follow this?" (§696): never off a replay, which has no brief
        // (`if(!episodeReplay) maybeAskFollow(...)`).
        if !ep.cachedOnly { askFollow(ep, answer.subject ?? "") }
        if let t = answer.title, !t.isEmpty, (answer.titleFinal == true || !titleFinal) {
            let becameFinal = answer.titleFinal == true && !titleFinal
            titleFinal = answer.titleFinal == true
            if !ep.titleOverridden && t != title {
                // The wipe is drawn by the title itself (`WipeText`).
                title = t
                // No row to retitle for a category-list replay (`cachedOnly`).
                if signedIn() && ep.keepsRecord && !ep.cachedOnly {
                    Task { await api.noteListen(ep.key, surface: ep.surface, title: t,
                                                episode: player.episodeID, retitle: true) }
                }
            }
            Task { await askCard(mine) }
            if becameFinal { await refreshSourcesOnce(mine) }
        }
    }

    // MARK: - The picture (`askPlayerCard`)

    private func askCard(_ mine: Int) async {
        guard let ep = episode else { return }
        let fromTile = ep.picture != nil
        // The tile's picture as the server drew it (`PLAYER_CARD.tileThumb`):
        // only an `/api/thumb/` path can be placed on a branch.
        let tileThumb = fromTile ? Self.thumbPath(ep.picture) : ""
        guard let card = try? await api.card(ep.key, title: title, episode: player.episodeID,
                                             shown: tileThumb),
              mine == run else { return }
        if let s = card.searcher { searcher = s }
        // `takeCardLogos`: a tile's own logos stand; otherwise each answer's.
        if let got = card.logos, ep.logos.isEmpty {
            let now = EpisodeLogo.list(got)
            if now != logos { logos = now }
        }
        // A tile's picture stays while it is on the episode's branch (§742);
        // filed on another branch (`keeps: false`, §751) the player wears
        // its own, as its vibe and share card will. Each answer decides
        // afresh: when the writer's category lands back on the tile's
        // branch the tile's picture comes back.
        if fromTile && card.placed == true, let keeps = card.keeps {
            let want = keeps ? ep.picture : card.thumb.flatMap { $0.isEmpty ? nil : api.picture($0) }
            if let want, picture != want { picture = want }
            return
        }
        guard let path = card.thumb, !path.isEmpty, let url = api.picture(path) else { return }
        // `askPlayerCard`: a placed answer replaces anything but a tile's
        // picture; any other answer fills an empty picture or replaces a
        // borrowed one that was never placed.
        let may = card.placed == true ? !fromTile : (picture == nil || (cardBorrowed && !cardPlaced))
        guard may else { return }
        cardBorrowed = card.fallback == true
        cardPlaced = cardPlaced || card.placed == true
        if picture != url { picture = url }
    }

    /// `/api/thumb/<row>` of a picture the server drew, else "".
    static func thumbPath(_ url: URL?) -> String {
        guard let url, let parts = URLComponents(url: url, resolvingAgainstBaseURL: true) else { return "" }
        let path = parts.percentEncodedPath
        return path.hasPrefix("/api/thumb/") ? path : ""
    }

    // MARK: - Sources (`fetchEpisodeSources`)

    private func askSources(_ mine: Int) async {
        // At the first word (a tester, 11.24: "the sources pop up midway
        // through the episode"): the research is done before a word is
        // written and the server has published who it read by then, so the
        // strip is on the player as it opens. Then +2 s, +6 s, +20 s, and
        // every 8 s while playing until shown (75 tries) for the episode
        // whose sources really do land late.
        await refreshSourcesOnce(mine)
        try? await Task.sleep(nanoseconds: 2_000_000_000)
        guard mine == run else { return }
        if !sourcesShown { await refreshSourcesOnce(mine) }
        try? await Task.sleep(nanoseconds: 4_000_000_000)
        guard mine == run else { return }
        if !sourcesShown { await refreshSourcesOnce(mine) }
        try? await Task.sleep(nanoseconds: 14_000_000_000)
        await refreshSourcesOnce(mine)
        var tries = 0
        while mine == run && !sourcesShown && tries < 75 {
            try? await Task.sleep(nanoseconds: 8_000_000_000)
            if player.playing { await refreshSourcesOnce(mine) }
            tries += 1
        }
    }

    private func refreshSourcesOnce(_ mine: Int) async {
        guard let ep = episode, let found = try? await api.sources(ep.key), mine == run else { return }
        // An empty answer never wipes sources already showing.
        if found.items.isEmpty && (sources?.items.isEmpty == false) { return }
        if !found.items.isEmpty || found.known { sources = found }
        if !found.items.isEmpty { sourcesShown = true }
    }

    /// Friends who listened, on the player (§543, `loadPlayerFriends`):
    /// accounts only, never a private search or an attached episode. A
    /// DailyFAM tile already knows its faces; anything else asks the server
    /// by the question. Nothing at all rather than an empty pill.
    private func askFriends(_ ep: Episode, _ mine: Int) async {
        guard ep.keepsRecord, signedIn() else { return }
        let query = ep.key.query
        guard !query.isEmpty else { return }
        if !ep.topicID.isEmpty, let known = tileFriends[ep.topicID], !known.faces.isEmpty {
            if mine == run { listenedFriends = known }
            return
        }
        let answer: ListenedPage?
        do {
            answer = try await api.listened(query: query)
        } catch {
            answer = nil
        }
        guard let page = answer, mine == run else { return }
        let faces = page.faces ?? []
        guard !faces.isEmpty else { return }
        let count = max(faces.count, page.count ?? 0)
        listenedFriends = PlayerFriends(count: count, faces: faces)
    }

    /// Who watched your vibe of this episode (§806): accounts only, never a
    /// private search or an attached episode (neither can be vibed). Nothing
    /// at all rather than an empty pill.
    private func askWatchers(_ ep: Episode, _ mine: Int) async {
        guard ep.keepsRecord, signedIn(), !ep.key.query.isEmpty else { return }
        guard let list = try? await api.episodeStoryViewers(ep.key), mine == run else { return }
        storyWatchers = list.isEmpty ? nil : list
    }

    /// One more look, when Go Deeper opens - and, while it stays open with
    /// no line, a few more (`askThreadWhileOpen`): a line filled in after the
    /// store (§807) lands seconds after the episode is kept.
    func lookAgain() {
        let mine = run
        Task {
            await refreshThreadOnce(mine)
            await refreshSourcesOnce(mine)
            for _ in 0..<4 {
                try? await Task.sleep(nanoseconds: 4_000_000_000)
                guard mine == run, goDeeperOpen, thread.isEmpty else { return }
                await refreshThreadOnce(mine)
            }
        }
    }

    // MARK: - Save and VIBE!

    /// The kept id of the episode on the player (§612): the one the server
    /// said it served (`X-FAM-Episode`), else the one it was asked for by.
    private func keptID(_ ep: Episode) -> String {
        if episode == ep, !player.episodeID.isEmpty { return player.episodeID }
        return ep.episodeID
    }

    /// Taken off the shelf on Save for Later: if it is the episode on the
    /// player, its save goes off too (`removeSaved`).
    func savedRemoved(query: String, minutes: Double) {
        guard let ep = episode, ep.key.query == query, ep.key.minutes == minutes else { return }
        saved = false
    }

    /// `saveForLater`: lit once the server has it - the burst and "Saved
    /// for Later · Open" after its OK, its own sentence on a no. Taking it
    /// off says "Removed from Saved for Later · Undo", and Undo puts back
    /// the episode taken off, not whatever plays by then.
    func toggleSave() {
        guard let ep = episode else { say("Play something first"); return }
        guard signedIn() else { say("Could not save that"); return }
        let heard = title
        // The episode heard, by its id (`X-FAM-Episode`, §612), taken now
        // so an Undo puts back this one whatever plays by then.
        let kept = keptID(ep)
        if saved {
            Task {
                do {
                    try await api.unsave(ep.key)
                    if self.episode == ep { self.saved = false }
                    savedChanged(ep.key.query, ep.key.minutes, false)
                    // The Task already holds self; the Undo holds it too (no weak
                    // capture inside a strong one).
                    say("Removed from Saved for Later", action: "Undo") {
                        self.resave(ep, title: heard, episode: kept)
                    }
                } catch {
                    say("Could not take that off")
                }
            }
        } else {
            Task {
                do {
                    try await api.save(ep.key, title: heard, episode: kept)
                    if self.episode == ep {
                        self.saved = true
                        self.savedBurst += 1
                    }
                    savedChanged(ep.key.query, ep.key.minutes, true)
                    say("Saved for Later", action: "Open") { self.openSaved() }
                } catch {
                    say((error as? FAMError)?.errorDescription ?? "Could not save that")
                }
            }
        }
    }

    /// Undo after taking an episode off the shelf: that episode, saved
    /// again; the player's save lit only if it is still the one playing.
    private func resave(_ ep: Episode, title: String, episode: String) {
        Task {
            do {
                try await api.save(ep.key, title: title, episode: episode)
                if let now = self.episode, now.key.query == ep.key.query, now.key.minutes == ep.key.minutes {
                    self.saved = true
                }
                savedChanged(ep.key.query, ep.key.minutes, true)
            } catch {
                say("Could not save that")
            }
        }
    }

    /// VIBE! it to your story, with a caption; or take it back.
    func vibe(caption: String) async -> Bool {
        guard let ep = episode else { say("Play something first"); return false }
        do {
            try await api.vibe(ep.key, title: title, thread: thread, caption: caption,
                               episode: keptID(ep))
            if episode == ep { vibed = true }
            say("Vibed to your story")
            // VIBED bursts 300 ms after the composer closes (`toggleEcho`).
            Task {
                try? await Task.sleep(nanoseconds: 300_000_000)
                if self.episode == ep { self.vibedBurst += 1 }
            }
            return true
        } catch {
            say((error as? FAMError)?.errorDescription ?? "Could not vibe that")
            return false
        }
    }

    /// A vibe posted from the story editor (`postVibeStory`): VIBE! is lit
    /// only if the episode playing is still the one vibed, and VIBED bursts
    /// 300 ms after the editor has gone back to it.
    func vibedFromEditor(_ key: EpisodeKey) {
        guard let ep = episode, ep.key.query == key.query, ep.key.minutes == key.minutes else { return }
        vibed = true
        Task {
            try? await Task.sleep(nanoseconds: 300_000_000)
            if self.episode == ep { self.vibedBurst += 1 }
        }
    }

    func unvibe() {
        guard let ep = episode else { say("Play something first"); return }
        Task {
            do {
                try await api.unvibe(ep.key)
                vibed = false
                storyWatchers = nil
                snack("Vibe taken back")
            } catch {
                say("Could not take that back")
            }
        }
    }

    // MARK: - Captions (`toggleCC`, `fetchCaptions`, `captionIndexNow`)

    private var captionTask: Task<Void, Never>?

    /// The listener's toggle - the Captions pill, the card's X, a swipe
    /// down, the menu row - for this episode only: nothing is remembered
    /// (`toggleCC`, 11.16 notes).
    func setCaptions(_ on: Bool) {
        guard on != captionsOn else { return }
        captionsOn = on
        if on { startCaptions() } else { stopCaptions() }
    }

    private func startCaptions() {
        captionTask?.cancel()
        let mine = run
        captionTask = Task {
            while !Task.isCancelled && mine == run && captionsOn {
                if !captionsDone, let ep = episode, let t = try? await api.transcript(ep.key), mine == run {
                    sentences = t.sentences
                    captionStarts = (t.starts?.count == t.sentences.count) ? t.starts : nil
                    captionsDone = t.done
                }
                try? await Task.sleep(nanoseconds: 1_200_000_000)
            }
        }
    }

    private func stopCaptions() {
        captionTask?.cancel()
        captionTask = nil
    }

    /// The sentence being said now: by its measured start when the server
    /// has timings, else by its share of the characters.
    func captionIndex(at position: Double, total: Double) -> Int? {
        guard !sentences.isEmpty else { return nil }
        if let starts = captionStarts {
            return starts.lastIndex(where: { $0 <= position + 0.12 }) ?? 0
        }
        let lengths = sentences.map { Double(max($0.count, 1)) }
        let all = lengths.reduce(0, +)
        let target = min(max(position / max(total, 1), 0), 1) * all
        var sum = 0.0
        for (i, n) in lengths.enumerated() {
            sum += n
            if target < sum { return i }
        }
        return sentences.count - 1
    }

    // MARK: - The queue (§190)

    /// Asked when an episode ends, before the queue: true if a mix's
    /// playlist took over.
    var onEnded: ((Episode) -> Bool)?
    /// Half of a tile's episode heard (§837): the app model marks the tile
    /// played, so the rails leave it out.
    var onHalfHeard: ((String) -> Void)?
    /// An episode heard to its end - 85%, FAM's finished (phase 2: the free
    /// ears follow the first listen).
    var onHeard: (() -> Void)?
    /// The playlist a follow-up of this episode is a detour of (§519,
    /// `mixDetourFor`), "" when none.
    var detourFor: ((Episode) -> String)?

    /// Queues `ep` and says so ("Added to Queue · Open"). It goes after
    /// whatever the listener queued themselves and ahead of the rest of a
    /// Play all (§954, the Spotify queue: `manualEnd`). `open` is what Open
    /// does where the root's Queue cannot show (a screen cover, the
    /// catalogue); nil opens the root's. Returns the new entry's id.
    /// A swipe (§954's Feature C) passes `fly: false` - the row itself
    /// said where it went - and `sayAfter` 0.25, the line rising a beat after
    /// the release, as Spotify's does.
    @discardableResult
    func addToQueue(_ ep: Episode, from: CGRect? = nil, open: (() -> Void)? = nil,
                    fly: Bool = true, sayAfter: Double = 0) -> UUID? {
        // Never stored, so there is nothing to play later (`queueable`).
        guard ep.attach.isEmpty else {
            say("An episode about an attachment can\u{2019}t be queued")
            return nil
        }
        let entry = QueueEntry(episode: ep)
        queue.insert(entry, at: manualEnd)
        // It flies from wherever it was to the Queue (`Motion.toQueue`).
        if fly { queueFlight = QueueFlight(picture: ep.picture, from: from) }
        // Several adds in a row keep one line up, its clock restarted
        // (`say` keeps a line that reads the same).
        let line: () -> Void = { [weak self] in
            self?.say("Added to Queue", action: "Open") { [weak self] in
                if let open { open() } else { self?.showQueue = true }
            }
        }
        if sayAfter > 0 {
            DispatchQueue.main.asyncAfter(deadline: .now() + sayAfter) { line() }
        } else {
            line()
        }
        return entry.id
    }

    /// Where the listener's own next pick goes (§954): just after the last
    /// entry they queued themselves, so a Play all's rest stays behind
    /// everything they chose; at the front when they have queued nothing.
    private var manualEnd: Int {
        let auto = categoryQueued.union(railQueued)
        guard let last = queue.lastIndex(where: { !auto.contains($0.id) }) else { return 0 }
        return last + 1
    }

    /// Moves one entry to `index` among what is still to come (§954, the
    /// Queue's handle). `index` is where it ends up, clamped to the list;
    /// false when it is not queued or already there (nothing changed).
    /// Now playing is never in `queue`, so it can never be moved past.
    @discardableResult
    func moveInQueue(_ id: UUID, to index: Int) -> Bool {
        guard let from = queue.firstIndex(where: { $0.id == id }) else { return false }
        let to = max(0, min(index, queue.count - 1))
        guard to != from else { return false }
        let entry = queue.remove(at: from)
        queue.insert(entry, at: to)
        return true
    }

    /// The last entry the listener queued for this tile (its ⋯ says
    /// "Remove from Queue" while there is one).
    func queuedEntry(topicID: String) -> QueueEntry? {
        guard !topicID.isEmpty else { return nil }
        return queue.last { $0.episode.topicID == topicID }
    }

    /// Something else started (§500 review): the rest of a category's list
    /// is not its "next". What the listener queued themselves stays.
    /// A rail's Play all (§543) ends the same way (`generate` clears
    /// `fromRail` beside `fromCategory`).
    func dropCategoryQueue() {
        guard !categoryQueued.isEmpty || !railQueued.isEmpty else { return }
        let gone = categoryQueued.union(railQueued)
        queue.removeAll { gone.contains($0.id) }
        categoryQueued = []
        railQueued = []
    }

    private func playQueued(_ entry: QueueEntry) {
        var ep = entry.episode
        ep.queued = true
        playEpisode?(ep)
    }

    /// What a category tap queued: replaced by the next category tap,
    /// leaving what the listener queued alone (`playCategoryList`).
    private var categoryQueued: Set<UUID> = []

    func replaceCategoryQueue(_ episodes: [Episode]) {
        queue.removeAll { categoryQueued.contains($0.id) }
        let fresh = episodes.map { QueueEntry(episode: $0) }
        categoryQueued = Set(fresh.map(\.id))
        queue.append(contentsOf: fresh)
    }

    /// What a rail's Play all queued (§543, `fromRail`): replaced, with a
    /// category's, by the next Play all; what the listener queued
    /// themselves stays (`playRailAll`).
    private var railQueued: Set<UUID> = []

    func replaceRailQueue(_ episodes: [Episode]) {
        let gone = categoryQueued.union(railQueued)
        queue.removeAll { gone.contains($0.id) }
        categoryQueued = []
        var fresh: [QueueEntry] = []
        for ep in episodes {
            var marked = ep
            marked.fromRail = true
            fresh.append(QueueEntry(episode: marked))
        }
        railQueued = Set(fresh.map { $0.id })
        queue.append(contentsOf: fresh)
    }

    func removeFromQueue(_ entry: QueueEntry) {
        removeFromQueue(id: entry.id)
    }

    /// Takes one entry out at once - a swipe's commit, before its row has
    /// finished leaving, so an episode ending meanwhile never plays it
    /// (§954) - and offers Undo, which puts it back where it was.
    @discardableResult
    func removeFromQueue(id: UUID) -> Bool {
        guard let i = queue.firstIndex(where: { $0.id == id }) else { return false }
        let entry = queue.remove(at: i)
        say("Removed from Queue", action: "Undo") { [weak self] in
            guard let self, !self.queue.contains(where: { $0.id == entry.id }) else { return }
            self.queue.insert(entry, at: min(i, self.queue.count))
        }
        return true
    }

    func playFromQueue(_ entry: QueueEntry) {
        guard let i = queue.firstIndex(of: entry) else { return }
        queue.remove(at: i)
        playQueued(entry)
    }

    func playQueueNext() {
        guard let next = queue.first else { return }
        queue.removeFirst()
        playQueued(next)
    }

    // MARK: - What's next (`maybeOfferNextUp`)

    // **Nothing on the card starts by itself** (PROBLEMS.md §686, at the
    // owner's direction): the lead used to start a Go Deeper after 15 s,
    // which ended on this same card, so a player left alone chained new
    // episodes for as long as it was left. Every tile waits for a tap.
    //
    // **And only the listener takes it away** (11.25 packet #1): a tile, the
    // search box, Back, or a tap outside the card. No timer closes it. It is
    // offered with even one tile (the "fewer than two shows nothing" rule
    // went, as on the web), and after an Explore card's episode like any
    // other - a replay (`cachedOnly`) is not left out. Still not offered:
    // while a playlist or the Queue plays through (`carryOn`), under an open
    // Go Deeper (`ended`), or off the full player.

    // **One sheet, not two** (§886, the owner's 12.13.26 packet): an
    // episode that ends on the full player opens the Go Deeper sheet, its
    // suggestion drawn as What's next's lead tile was - and nothing else.
    private func offerNextUp(_ mine: Int) async {
        guard episode != nil, !offline(), mine == run, !goDeeperOpen else { return }
        endedIntoGoDeeper += 1
    }

    func stopNextUp() {
        nextUp = []
    }

    func playNextUp(_ index: Int) {
        guard index < nextUp.count else { return }
        let tile = nextUp[index]
        stopNextUp()
        if tile.deeper {
            followUp(tile.title, minutes: episode?.key.minutes ?? FAMAPI.browseMinutes, typed: false)
        } else if let ep = tile.episode {
            playEpisode?(ep)
        }
    }

    // MARK: - Go Deeper (`startFollowUp`)

    /// A follow-up of the episode playing: its title is the context, and a
    /// typed one is the listener's own words.
    /// `suggested`: the line the chip showed, which is FAM's own words -
    /// not whatever suggestion has landed since (§643).
    func followUp(_ words: String, minutes: Double, typed: Bool, suggested: String? = nil) {
        guard let base = episode else { return }
        let question = words.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !question.isEmpty else { return }
        let context = title
        // A typed follow-up is a search, corrected whole at send as the
        // search box's is (`acCorrectQuestion`); FAM's own suggestion - the
        // thread, or the line built from the title - is sent as written and
        // is not the listener's words (`own`, consent.py).
        let own = typed || question != (suggested ?? goDeeperSuggestion)
        guard own, let speller else {
            startFollowUp(question, base: base, context: context, minutes: minutes, own: own)
            return
        }
        let seq = cancelMark?() ?? 0
        openLoaderEarly?()
        Task {
            let fixed = await speller.correct(question)
            // Cancelled on the loader meanwhile: nothing is sent.
            guard (cancelMark?() ?? 0) == seq else {
                closeLoaderEarly?()
                return
            }
            startFollowUp(fixed.query, base: base, context: context, minutes: minutes, own: true)
        }
    }

    private func startFollowUp(_ question: String, base: Episode, context: String,
                               minutes: Double, own: Bool) {
        // With private search on, a Go Deeper is private too (§285): no
        // event, no history, written under nobody's name and listed nowhere.
        let hush = privateOn()
        if !hush { Task { await api.event("search", text: question) } }
        var ep = Episode(key: EpisodeKey(query: question, minutes: minutes, context: context),
                         title: Self.titleFromPrompt(question),
                         // The tab under the player, as the web's
                         // `stack[0] === "home"` decides it.
                         surface: tabSurface() == "search" ? "search" : "other",
                         own: own,
                         picture: nil, titleOverridden: false)
        ep.isPrivate = hush
        ep.heardID = player.episodeID
        // Going deeper on a playlist's episode is a detour, never the end of
        // the playlist (§519); a Go Deeper on that follow-up is the same one.
        ep.mixDetour = detourFor?(base) ?? ""
        playEpisode?(ep)
    }

    /// Go Deeper's suggestion (`goDeeperSuggestionText`): the episode's
    /// `<<NEXT:>>` thread, or nothing - never a line built from its title,
    /// which asked for the episode just heard (§807).
    var goDeeperSuggestion: String { thread }

    /// A search's provisional title (`deriveTitleFromPrompt`, `SearchTitle`).
    static func titleFromPrompt(_ text: String) -> String {
        SearchTitle.from(text)
    }

    /// A question as a provisional title, until the writer's lands.
    static func titleFromQuestion(_ q: String) -> String {
        var t = q.trimmingCharacters(in: .whitespacesAndNewlines)
        while let last = t.last, "?.!".contains(last) { t.removeLast() }
        guard let first = t.first else { return q }
        return first.uppercased() + t.dropFirst()
    }

    // MARK: - Toasts

    func say(_ text: String, action: String? = nil, perform: (() -> Void)? = nil) {
        // A new line replaces the last: a commit it was holding goes now
        // (`flushSnackCommit(true)`).
        flushCommit()
        toastAction = perform
        // The same words again while they are up (four episodes swiped into
        // the Queue in a row, §954) keep the line where it is - no second
        // card rising - and restart its clock.
        let t: Toast
        if let up = toast, up.text == text, up.action == action { t = up } else { t = Toast(text: text, action: action) }
        toast = t
        toastRun += 1
        let mine = toastRun
        // A plain toast 2.2 s, one with an action (Undo, Open) 5 s
        // (`toast`, `snack`, `SNACK_ACTION_MS`, §640).
        let wait: UInt64 = action == nil ? 2_200_000_000 : 5_000_000_000
        Task {
            try? await Task.sleep(nanoseconds: wait)
            if toast?.id == t.id && toastRun == mine { toast = nil }
        }
    }

    /// Each line's clock: one that a repeat restarted does nothing.
    private var toastRun = 0

    /// What an action did, with nothing to tap (`snack(msg)` with no
    /// action): the same line for 2.4 s, where a plain toast is 2.2.
    func snack(_ text: String) {
        flushCommit()
        toastAction = nil
        let t = Toast(text: text, action: nil)
        toast = t
        Task {
            try? await Task.sleep(nanoseconds: 2_400_000_000)
            if toast?.id == t.id { toast = nil }
        }
    }

    func toastTapped() {
        let act = toastAction
        let wasPending = pendingCommit != nil && toast?.id == pendingCommitLine
        toast = nil
        toastAction = nil
        if wasPending {
            // Undo before the line went: the request is never sent. (An
            // Undo whose commit has gone cannot be tapped: its line went
            // with it, §646.)
            pendingCommit = nil
            pendingCommitLine = nil
        }
        act?()
    }

    // MARK: - The Undo line (`snack(msg, {label, run, done})`, §641-§647)

    /// The request an Undo line holds back: sent once, when the line goes
    /// without its Undo - time up, replaced by another line, the app sent to
    /// the background, or a sign-out (`action.done`, `flushSnackCommit`).
    private var pendingCommit: (() async -> Void)?
    /// The line that holds it.
    private var pendingCommitLine: UUID?

    /// "Removed · Undo": the change is already made on screen; `undo` puts
    /// it back; `commit` is the request, sent only when the line goes. A
    /// refusal is the commit's to put right (it rolls back and says so).
    func undoLine(_ text: String, action: String = "Undo",
                  undo: @escaping () -> Void, commit: @escaping () async -> Void) {
        say(text, action: action, perform: undo)
        guard let line = toast?.id else { return }
        pendingCommit = commit
        pendingCommitLine = line
        Task { [weak self] in
            try? await Task.sleep(nanoseconds: UInt64(Motion.Dur.undoLine * 1_000_000_000))
            guard let self, self.pendingCommitLine == line else { return }
            self.flushCommit()
        }
    }

    /// Sends a held commit now and takes its line down (`flushSnackCommit`,
    /// `endSnackLine`): an Undo after this does nothing. Returns the
    /// request, so a sign-out can wait for it.
    @discardableResult
    func flushCommit() -> Task<Void, Never>? {
        guard let commit = pendingCommit, let line = pendingCommitLine else { return nil }
        pendingCommit = nil
        pendingCommitLine = nil
        if toast?.id == line {
            toast = nil
            toastAction = nil
        }
        // A commit sent as the app leaves the screen is given the time iOS
        // allows a background task, as the web's is `keepalive`.
        let keep = CommitKeepAlive()
        keep.begin()
        return Task { @MainActor in
            await commit()
            keep.end()
        }
    }

    /// Sign-out (`logOut`): any held commit goes under this account, waited
    /// for at most 1.5 s (`LOGOUT_COMMIT_WAIT_MS`), and the line is hidden
    /// whatever it offered.
    func flushCommitBeforeSignOut() async {
        let task = flushCommit()
        toast = nil
        toastAction = nil
        guard let task else { return }
        await withTaskGroup(of: Void.self) { group in
            group.addTask { await task.value }
            group.addTask { try? await Task.sleep(nanoseconds: 1_500_000_000) }
            _ = await group.next()
            group.cancelAll()
        }
    }
}

/// Keeps the app running while an Undo line's commit goes out as it leaves
/// the screen (the web's `keepalive`).
@MainActor
private final class CommitKeepAlive {
    private var id: UIBackgroundTaskIdentifier = .invalid

    func begin() {
        id = UIApplication.shared.beginBackgroundTask(withName: "FAM undo commit") { [weak self] in
            MainActor.assumeIsolated { self?.end() }
        }
    }

    func end() {
        guard id != .invalid else { return }
        UIApplication.shared.endBackgroundTask(id)
        id = .invalid
    }
}
