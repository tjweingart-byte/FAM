import Foundation
import Security

/// The FAM server, as this app sees it. A native client of the same API the
/// web uses (`ios-native-client`): every path is `/api/v1/...` (`old-clients`),
/// every request names the client (`X-FAM-Client`) and the listener's clock
/// (`X-FAM-TZ`, `listener-clock`), and the listener is the bearer token kept
/// in the Keychain (`listener-header`) - never an id of the app's own.
///
/// `tests/test_ios_app_contract.py` checks in CI that every path here is a
/// route and every field decoded here is in the server's answer.
final class FAMAPI: @unchecked Sendable {
    static let production = URL(string: "https://familiarize.net")!

    /// The server this build talks to (decision 6): `FAMAPIBase` in
    /// Info.plist, written from the `FAM_API_BASE` build setting in
    /// project.yml - production by default, the staging service in the
    /// "FAM Staging" scheme, so the owner chooses per archive. An address,
    /// never a secret; anything but an https address falls back to
    /// production.
    static let configuredBase: URL = {
        var raw = (Bundle.main.object(forInfoDictionaryKey: "FAMAPIBase") as? String ?? "")
            .trimmingCharacters(in: .whitespacesAndNewlines)
        while raw.hasSuffix("/") { raw.removeLast() }
        if raw.hasPrefix("https://"), let url = URL(string: raw) { return url }
        return production
    }()

    let base: URL

    init(base: URL = FAMAPI.configuredBase) {
        self.base = base
    }

    /// `ios/<version>+<build>` (`client_versions.py`).
    static var client: String {
        let info = Bundle.main.infoDictionary ?? [:]
        let version = info["CFBundleShortVersionString"] as? String ?? "0"
        let build = info["CFBundleVersion"] as? String ?? "0"
        return "ios/\(version)+\(build)"
    }

    /// The length every DailyFAM episode is written at (`config.BROWSE_MINUTES`).
    static let browseMinutes = 1.5

    // MARK: - The session token

    var token: String? {
        get { Keychain.read("session") }
        set {
            if let newValue { Keychain.write("session", newValue) } else { Keychain.delete("session") }
        }
    }

    // MARK: - The table demo's session (§847)

    /// A table demo holds this phone's session (§847): the demo's token is
    /// the session's, and the owner's own sign-in waits under a key of its
    /// own until the demo ends.
    static var demoHeld: Bool { Keychain.read("demo") != nil }

    /// The demo's token becomes the session. The owner's own token is put
    /// aside first - once: a second demo taken over a first keeps the
    /// owner's, never the first demo's.
    func beginDemo(token fresh: String) {
        if !Self.demoHeld {
            if let own = token { Keychain.write("session.own", own) } else { Keychain.delete("session.own") }
            Keychain.write("demo", "1")
        }
        token = fresh
    }

    /// The demo is over: the owner's own token is the session again, or
    /// nobody is signed in if nobody was.
    func endDemo() {
        guard Self.demoHeld else { return }
        token = Keychain.read("session.own")
        Keychain.delete("session.own")
        Keychain.delete("demo")
    }

    /// Take a demo an admin started (`fam://demo?code=`, §847): the one-use
    /// code becomes this phone's session. A code used or run out is a 404
    /// whose words say so.
    func claimDemo(code: String) async throws -> Listener {
        let who = try await send("POST", "api/v1/demo/claim",
                                 body: ["code": code, "want_token": true], as: Listener.self)
        guard let fresh = who.sessionToken, !fresh.isEmpty else { throw FAMError.unreadable }
        beginDemo(token: fresh)
        return who
    }

    /// End the demo from inside it (§847): the server erases the dummy
    /// account. A wrong PIN is a 403 whose words say so.
    func exitDemo(pin: String) async throws {
        _ = try await send("POST", "api/v1/demo/exit", body: ["pin": pin], as: OK.self)
    }

    // MARK: - Accounts

    /// Who the server thinks this is (`/api/auth/me`): asked on every open.
    func me() async throws -> Listener {
        try await send("GET", "api/v1/auth/me", as: Listener.self)
    }

    /// Enter a FAM Ambassador code (§648): the account becomes an
    /// ambassador - the tag on its profile and the unlimited plan, free -
    /// and, if it was waiting, is let in (§649). A wrong code is a 400 whose
    /// words say why.
    func enterAmbassadorCode(_ code: String) async throws {
        _ = try await send("POST", "api/v1/ambassador", body: ["code": code], as: Ignored.self)
    }

    /// "Report a problem" on the player (the owner's 11.18 notes, §653):
    /// what the listener typed, the episode on the player - which the
    /// server reads its title, sources and transcript for, so the inbox
    /// shows what was heard - and the player's own log, into /admin's
    /// feedback inbox. A refusal is a 400 whose words say why.
    func reportProblem(_ text: String, episode: Episode?, episodeID: String,
                       playback: String, viewport: String) async throws {
        var body: [String: Any] = [
            "text": text, "screen": "player", "build": Self.client, "page": "ios",
            "viewport": viewport,
            "playback": playback,
        ]
        if let ep = episode {
            var thumb = ""
            if let url = ep.picture {
                thumb = url.path + (url.query.map { "?" + $0 } ?? "")
            }
            body["episode"] = ["q": String(ep.key.query.prefix(500)), "minutes": ep.key.minutes,
                               "context": String(ep.key.context.prefix(300)),
                               "id": episodeID.isEmpty ? ep.episodeID : episodeID,
                               "thumb": thumb]
        }
        _ = try await send("POST", "api/v1/feedback", body: body, as: Ignored.self)
    }

    /// Claim the free month (§593): the same claim as the emailed link, for
    /// the signed-in account.
    func claimFreeMonth() async throws -> FreeMonthOffer {
        try await send("POST", "api/v1/free-month/claim", body: [:],
                       as: FreeMonthClaimed.self).freeMonth
    }

    /// Sign in with email and password. The token comes back in the body
    /// only because it is asked for (`want_token`), and goes to the Keychain.
    /// The let-in link (`/claim/<code>`, §950) opened in the app: its code
    /// becomes this phone's session, for an account that joined with the
    /// email alone. Any other account is a 409 whose words say how it signs
    /// in; a code that names nobody a 404.
    func signInWithLink(code: String) async throws -> Listener {
        let who = try await send("POST", "api/v1/auth/link",
                                 body: ["code": code, "want_token": true], as: Listener.self)
        if let fresh = who.sessionToken { token = fresh }
        return who
    }

    /// "Already joined with an email? Find my account" (§961, D13): from an
    /// account made with Apple or Google, the address's own one-tap link is
    /// mailed to it. The server's one sentence comes back whether or not
    /// the address has an account; an account that is not empty is a 409
    /// whose words say so and name the help contact.
    func findAccount(email: String) async throws -> String {
        try await send("POST", "api/v1/auth/find-account", body: ["email": email],
                       as: FoundAccount.self).detail
    }

    func signIn(email: String, password: String) async throws -> Listener {
        let who = try await send("POST", "api/v1/auth/login",
                                 body: ["email": email, "password": password, "want_token": true],
                                 as: Listener.self)
        if let fresh = who.sessionToken { token = fresh }
        return who
    }

    /// Make an account. An iOS client must say the terms were agreed
    /// (`accept_terms`, §228) or the server answers 400.
    func signUp(email: String, password: String, phone: String = "",
                referral: String = "") async throws -> Listener {
        var body: [String: Any] = ["email": email, "password": password,
                                   "accept_terms": true, "want_token": true]
        // The door's account (§735): a phone if given, an invite's code.
        if !phone.isEmpty { body["phone"] = phone }
        if !referral.isEmpty { body["referral_code"] = String(referral.prefix(64)) }
        let who = try await send("POST", "api/v1/auth/signup", body: body, as: Listener.self)
        if let fresh = who.sessionToken { token = fresh }
        return who
    }

    /// Sign in with Apple or Google (`/api/auth/provider`): the platform's
    /// identity token, the raw nonce it was asked with, and - Apple only -
    /// the one-time code the server exchanges so that deleting the account
    /// can revoke it (5.1.1(v), `apple_tokens.py`). `accept_terms` when the
    /// sign-in may make an account and the box was ticked (§228).
    func signIn(provider: String, idToken: String, nonce: String,
                authorizationCode: String = "", acceptTerms: Bool,
                referral: String = "", fullName: String = "") async throws -> Listener {
        var body: [String: Any] = ["provider": provider, "id_token": idToken, "nonce": nonce,
                                   "accept_terms": acceptTerms, "want_token": true]
        if !authorizationCode.isEmpty { body["authorization_code"] = authorizationCode }
        // The name Apple hands the app on the first authorization only
        // (`full_name`, §960, D9): its token never carries one.
        if !fullName.isEmpty { body["full_name"] = String(fullName.prefix(200)) }
        // The invite code a waitlist link carried (`referral_code`).
        if !referral.isEmpty { body["referral_code"] = String(referral.prefix(64)) }
        let who = try await send("POST", "api/v1/auth/provider", body: body, as: Listener.self)
        if let fresh = who.sessionToken { token = fresh }
        return who
    }

    /// The account's sign-in methods (`/api/account` `identities`).
    func account() async throws -> AccountInfo {
        try await get("api/v1/account", [], as: AccountInfo.self)
    }

    /// Take a provider off the account; the server refuses the last way in.
    func unlink(provider: String) async throws {
        _ = try await sendQuery("DELETE", "api/v1/account/identity",
                                [URLQueryItem(name: "provider", value: provider)], as: Ignored.self)
    }

    func signOut() async {
        _ = try? await send("POST", "api/v1/auth/logout", body: [:], as: OK.self)
        token = nil
        Self.forgetCookies()
    }

    /// No session cookie is ever kept beside the Keychain's token (every
    /// request says `httpShouldHandleCookies = false`, and the app's cookie
    /// store refuses them); anything an older build stored goes too, so a
    /// sign-out whose POST failed cannot leave the last account alive.
    static func forgetCookies() {
        let store = HTTPCookieStorage.shared
        store.cookieAcceptPolicy = .never
        for cookie in store.cookies ?? [] { store.deleteCookie(cookie) }
    }

    /// Delete the account and everything FAM holds about it (5.1.1(v)).
    func deleteAccount() async throws {
        _ = try await send("DELETE", "api/v1/account", as: OK.self)
        token = nil
        Self.forgetCookies()
    }

    // MARK: - Listening

    /// The rails the app shows as "DailyFAM" (`names-swapped`), with the
    /// face book their cards' friends pills point into.
    func rails() async throws -> RailsPage {
        try Self.decodeRails(try await railsData())
    }

    /// The same answer as it came, so the last page that drew can be kept
    /// on the phone for an offline open (`rememberFeed`).
    func railsData() async throws -> Data {
        // No `shelves=1`: the "More X" rows are gone (12.1.26 packet: "Do
        // not add new rails at all ever").
        // `rails`: the ones this page draws (§998), so a rail nobody sees
        // takes no tile from Made for you.
        let items = [URLQueryItem(name: "minutes", value: Self.minutes(Self.browseMinutes)),
                     URLQueryItem(name: "rails", value: Rail.home.joined(separator: ","))]
        let (data, response) = try await readPaced(request("GET", "api/v1/myfam", query: items))
        try Self.check(response, data)
        return data
    }

    /// The picture rows these tiles show, read off their `thumb`
    /// (a thumb of row nba#2 - percent-encoded, with its ?v=1 - reads "nba#2"), as the web's `heldPictures`
    /// does (§742). A tile with no picture adds nothing.
    static func heldPictures(_ tiles: [Tile]) -> [String] {
        tiles.compactMap { tile in
            guard let start = tile.thumb.range(of: "/api/thumb/") else { return nil }
            let rest = tile.thumb[start.upperBound...]
            let name = rest.split(separator: "?", maxSplits: 1,
                                  omittingEmptySubsequences: false).first.map(String.init) ?? ""
            guard !name.isEmpty else { return nil }
            return name.removingPercentEncoding ?? name
        }
    }

    static func decodeRails(_ data: Data) throws -> RailsPage {
        do { return try decoder.decode(RailsPage.self, from: data) } catch { throw FAMError.unreadable }
    }

    /// One rail's View more: up to 16 at a time (§363), `seen` dealt past.
    /// `taken`: the pictures the screen already shows from elsewhere - Made
    /// for you's head, which this app holds - so the page is given none of
    /// them (§742, `heldPictures`). Sent only when there are some.
    func section(_ key: String, seen: [String], pageSize: Int,
                 taken: [String] = []) async throws -> SectionPage {
        var items = [
            URLQueryItem(name: "key", value: key),
            URLQueryItem(name: "minutes", value: Self.minutes(Self.browseMinutes)),
            URLQueryItem(name: "page_size", value: String(pageSize)),
            URLQueryItem(name: "seen", value: seen.joined(separator: ",")),
        ]
        if !taken.isEmpty {
            items.append(URLQueryItem(name: "taken", value: taken.joined(separator: ",")))
        }
        // Made for you cycles through what is written (`SECTION_CYCLES`).
        if key == "from_history" { items.append(URLQueryItem(name: "cycle", value: "cached")) }
        return try await get("api/v1/myfam/section", items, as: SectionPage.self)
    }

    /// Who of your friends listened to the episode playing (§543,
    /// `/api/listened`): the faces a DailyFAM card shows, for any question,
    /// matched as every listen count is. An account only; an empty answer
    /// rather than an error.
    func listened(query: String) async throws -> ListenedPage {
        try await get("api/v1/listened", [URLQueryItem(name: "q", value: String(query.prefix(600)))],
                      as: ListenedPage.self)
    }

    /// Which episodes are saved, so the cards' bookmarks are lit.
    func savedKeys() async throws -> Set<String> {
        let page = try await get("api/v1/saved", [], as: SavedPage.self)
        return Set(page.items.map { "\($0.query)|\(Self.minutes($0.minutes))" })
    }

    func saveTile(query: String, title: String, source: String) async throws {
        // Cut to `SaveRequest`'s limits, so a long field is never a silent 422.
        _ = try await send("POST", "api/v1/saved", body: [
            "query": Self.cut(query, 500), "minutes": Self.browseMinutes,
            "title": Self.cut(title, 200), "source": Self.cut(source, 40),
        ], as: SavedState.self)
    }

    func unsaveTile(query: String) async throws {
        _ = try await sendQuery("DELETE", "api/v1/saved", [
            URLQueryItem(name: "q", value: query),
            URLQueryItem(name: "minutes", value: Self.minutes(Self.browseMinutes)),
        ], as: SavedState.self)
    }

    /// The faces row: friends and people followed, with their stories (§297).
    func circle() async throws -> CirclePage {
        try await get("api/v1/circle", [URLQueryItem(name: "notes", value: "1")], as: CirclePage.self)
    }

    /// The faces row as the server sent it (`famLastCircle`, §641).
    func circleData() async throws -> Data {
        let (data, response) = try await readPaced(request("GET", "api/v1/circle",
                                                           query: [URLQueryItem(name: "notes", value: "1")]))
        try Self.check(response, data)
        return data
    }

    /// The heart a story's like sends as a message (`STORY_LIKE`).
    static let storyLike = "\u{2764}\u{FE0F}"

    /// A reply to a friend's story is a message carrying the episode
    /// (`story-reply`, `postStoryMessage`). A note has no episode: the
    /// message quotes the words it answers instead, and a like reads
    /// "❤️ your story".
    func reply(to userID: String, text: String, story: Story) async throws {
        var body: [String: Any] = ["to": userID, "reply": true]
        if story.kind == "note" {
            var words = text == Self.storyLike ? Self.storyLike + " your story" : text
            let quoted = story.text ?? ""
            if !quoted.isEmpty {
                let cut = String(quoted.prefix(80))
                let more = quoted.count > 80 ? "\u{2026}" : ""
                words += " \u{2014} re: \u{201C}" + cut + more + "\u{201D}"
            }
            body["text"] = words
        } else {
            body["text"] = text
            body["query"] = story.query ?? ""
            body["minutes"] = story.minutes ?? Self.browseMinutes
            body["title"] = story.title ?? ""
        }
        _ = try await send("POST", "api/v1/messages", body: body, as: Ignored.self)
    }

    /// Take a note off your story; a note is only a story, so it is gone
    /// (`removeFromMyStory`). A vibe is deleted with `unvibe` instead.
    func removeNote(_ noteID: Int) async throws {
        let id = String(noteID)
        _ = try await send("DELETE", "api/v1/story/note/" + id, as: OK.self)
    }

    /// While the waitlist runs, an invite is this member's own referral
    /// link (`loadInviteLink`); the status page draws all of it.
    func waitlistMe() async throws -> WaitlistMe {
        try await get("api/v1/waitlist/me", [], as: WaitlistMe.self)
    }

    /// Sign up, the web's way (decision 1): every sign-up goes through the
    /// waitlist (`/waitlist`'s join form) - the email alone, no password
    /// (§296), no terms box (§749: asked once let in, `checkTerms`) and the
    /// invite code a link carried. The account is put on the list; the token comes back
    /// because it is asked for.
    /// The join (§571): the email and a password, set on the account as it
    /// is made. A server from before §571 already took `password` (it was
    /// §296's "old join"), so nothing breaks against one.
    /// A phone number when one was given (§791), already in `+digits`
    /// form (`AuthView.typedPhone`); left out when empty, as before.
    func joinWaitlist(email: String, password: String, referral: String,
                      phone: String = "") async throws -> Listener {
        var body: [String: Any] = ["email": email, "password": password,
                                   "referral_code": String(referral.prefix(64)),
                                   "want_token": true]
        if !phone.isEmpty { body["phone"] = String(phone.prefix(32)) }
        let who = try await send("POST", "api/v1/waitlist/join", body: body, as: Listener.self)
        if let fresh = who.sessionToken { token = fresh }
        return who
    }

    /// The status page's friend search: two characters or more.
    func waitlistPeople(_ words: String) async throws -> [WaitlistPerson] {
        try await get("api/v1/waitlist/people", [URLQueryItem(name: "q", value: words)],
                      as: WaitlistPeople.self).people
    }

    /// Add somebody the search found: a follow; friends once they add back.
    func waitlistAdd(userID: String) async throws -> WaitlistAdded {
        try await send("POST", "api/v1/waitlist/add", body: ["user_id": userID], as: WaitlistAdded.self)
    }

    /// Whether this server writes real episodes (`/api/health`, asked once
    /// at launch): the loading screen's note (`genStatusNote`).
    func health() async throws -> ServerHealth {
        try await get("api/v1/health", [], as: ServerHealth.self)
    }

    /// `retryOnline`'s question (§770): whether FAM itself answers, asked
    /// for six seconds and never from a cache.
    func reaches() async -> Bool {
        var req = request("GET", "api/v1/health")
        req.timeoutInterval = 6
        req.cachePolicy = .reloadIgnoringLocalCacheData
        guard let answer = try? await URLSession.shared.data(for: req),
              let http = answer.1 as? HTTPURLResponse else { return false }
        return (200..<300).contains(http.statusCode)
    }

    /// What the server makes of this build (asked at launch).
    func clientStatus() async throws -> ClientStatus {
        try await get("api/v1/client-status", [], as: ClientStatus.self)
    }

    /// Back in the foreground: start a GPU booting now, not at the tap
    /// (§329). Fire and forget - a lost wake costs only the cold start.
    func voiceWake() async {
        _ = try? await send("POST", "api/v1/voice/wake", body: [:], as: Ignored.self)
    }

    /// The Terms block of `/api/consent` (`checkTerms`).
    func termsState() async throws -> TermsState {
        try await get("api/v1/consent", [], as: ConsentTermsPage.self).terms
    }

    /// "Continue" on the Terms card (`acceptTerms`): `scope: "terms"`.
    func acceptTerms(version: Int) async throws -> TermsState {
        try await send("POST", "api/v1/consent",
                       body: ["scope": "terms", "allow": true, "version": version],
                       as: ConsentTermsPage.self).terms
    }

    /// The heart on a friend's story.
    func rate(query: String, minutes: Double, like: Bool) async {
        _ = try? await send("POST", "api/v1/rate", body: [
            "query": query, "minutes": minutes, "value": like ? 1 : 0,
        ], as: Ignored.self)
    }

    /// Search DailyFAM: the A to Z of episodes other people made.
    func catalog() async throws -> [CatalogEpisode] {
        try await get("api/v1/myfam/catalog", [], as: CatalogPage.self).episodes
    }

    func searchCatalog(_ words: String) async throws -> [CatalogEpisode] {
        try await get("api/v1/myfam/search", [URLQueryItem(name: "q", value: words)],
                      as: CatalogPage.self).episodes
    }

    /// Under the search box: a tap lands on an episode already written.
    func trendingSearches() async throws -> [TrendingSearch] {
        try await send("GET", "api/v1/searches/trending", as: TrendingSearches.self).searches
    }

    /// Today's kept samples, for the waiting screen (open past the waitlist).
    func samples() async throws -> [Tile] {
        try await send("GET", "api/v1/welcome", as: Samples.self).episodes
    }

    /// The audio of one episode, asked as the web asks it (decision 3,
    /// §242, §252): Opus (`fmt=opus`, "fam-opus v1"), and a replay may be
    /// answered with a signed link to its kept Ogg Opus file (`link=1`).
    /// `StreamPlayer` decodes both, and falls back to PCM by itself (the
    /// same request with `fmt=pcm`) if this phone cannot. A DailyFAM tile
    /// names its topic; a search names its length and says it is a search.
    func audio(query: String, minutes: Double, surface: String,
               topicID: String = "", context: String = "", own: Bool = false,
               cachedOnly: Bool = false, episode: String = "",
               reading: String = "", askReading: Bool = false,
               voice: String = "", voicePicked: Bool = false,
               isPrivate: Bool = false, attach: String = "",
               mix: String = "", heard: String = "") -> URLRequest {
        var items = [
            URLQueryItem(name: "q", value: query),
            URLQueryItem(name: "minutes", value: Self.minutes(minutes)),
            URLQueryItem(name: "fmt", value: "opus"),
            URLQueryItem(name: "link", value: "1"),
            URLQueryItem(name: "surface", value: surface),
        ]
        if !topicID.isEmpty { items.append(URLQueryItem(name: "topic_id", value: topicID)) }
        // A follow-up names the episode it follows (Go Deeper), and a typed
        // one is the listener's own words, held to their AI answer.
        if !context.isEmpty { items.append(URLQueryItem(name: "context", value: context)) }
        if own { items.append(URLQueryItem(name: "own", value: "1")) }
        // A replay of an episode somebody else made: never written again.
        if cachedOnly { items.append(URLQueryItem(name: "cached_only", value: "true")) }
        // The exact episode somebody heard (`X-FAM-Episode`, §173, §288): a
        // message's Listen replays the sender's, current or not, and never
        // writes; a 409 says it is no longer kept.
        if !episode.isEmpty { items.append(URLQueryItem(name: "episode", value: episode)) }
        // Which thing a shared name means (§426): the reading chosen is part
        // of the episode's key; `ask_reading` lets the server stop and ask
        // (300 with `readings`) on any tap that may write an episode -
        // never a replay (`askReading` on the web's `playOpts`).
        if !reading.isEmpty { items.append(URLQueryItem(name: "reading", value: reading)) }
        if askReading { items.append(URLQueryItem(name: "ask_reading", value: "1")) }
        // A search's voice (§147), sent for a search only, and `voice_picked`
        // once, on the search after a pick (§447): without it a cached
        // search plays in the voice its audio is already kept in.
        if !voice.isEmpty { items.append(URLQueryItem(name: "voice", value: voice)) }
        if voicePicked { items.append(URLQueryItem(name: "voice_picked", value: "1")) }
        // Private search (§282, §285): off every feed, nobody's author. The
        // server also honours the stored preference whatever is sent.
        if isPrivate { items.append(URLQueryItem(name: "private", value: "1")) }
        // What the listener attached (`/api/attach`): ids, never the file.
        if !attach.isEmpty { items.append(URLQueryItem(name: "attach", value: String(attach.prefix(400)))) }
        // The myFAM mix this plays from (§656): a free listener hears half
        // of one, counted on the server.
        if !mix.isEmpty { items.append(URLQueryItem(name: "mix", value: mix)) }
        // The episode a Go Deeper follows, by its id: the server reads what
        // it said, so the follow-up goes past it instead of rewording it.
        if !heard.isEmpty { items.append(URLQueryItem(name: "heard", value: heard)) }
        var audioRequest = request("GET", "api/v1/audio", query: items)
        // A cold voice may be silent longer than URLSession's 60 s: the
        // loading screen's own give-up (§497, `voice_wait` + 15 s) decides,
        // never the idle timeout.
        audioRequest.timeoutInterval = 300
        return audioRequest
    }

    /// Which of the loading screen's steps the episode being made has
    /// finished (`/api/progress`), asked with exactly the audio request's
    /// key-shaped fields - a different field asks about a different episode.
    func progress(query: String, minutes: Double, surface: String,
                  topicID: String = "", context: String = "",
                  reading: String = "") async throws -> Progress {
        var items = [
            URLQueryItem(name: "q", value: query),
            URLQueryItem(name: "minutes", value: Self.minutes(minutes)),
            URLQueryItem(name: "surface", value: surface),
        ]
        if !topicID.isEmpty { items.append(URLQueryItem(name: "topic_id", value: topicID)) }
        if !context.isEmpty { items.append(URLQueryItem(name: "context", value: context)) }
        if !reading.isEmpty { items.append(URLQueryItem(name: "reading", value: reading)) }
        let (data, response) = try await URLSession.shared.data(
            for: request("GET", "api/v1/progress", query: items))
        try Self.check(response, data)
        return try Self.decoder.decode(Progress.self, from: data)
    }

    // MARK: - The episode playing (the player's side channels)

    /// The episode's key-shaped fields, as every side channel asks them.
    private func episodeItems(_ ep: EpisodeKey) -> [URLQueryItem] {
        var items = [
            URLQueryItem(name: "q", value: ep.query),
            URLQueryItem(name: "minutes", value: Self.minutes(ep.minutes)),
        ]
        if !ep.context.isEmpty { items.append(URLQueryItem(name: "context", value: ep.context)) }
        if !ep.reading.isEmpty { items.append(URLQueryItem(name: "reading", value: ep.reading)) }
        return items
    }

    /// The thread to pick up, and the writer's title (`/api/next`).
    func next(_ ep: EpisodeKey, cachedOnly: Bool = false) async throws -> NextThread {
        var items = episodeItems(ep)
        if cachedOnly { items.append(URLQueryItem(name: "cached_only", value: "true")) }
        return try await get("api/v1/next", items, as: NextThread.self)
    }

    /// Where the episode's facts came from (`/api/sources`).
    func sources(_ ep: EpisodeKey) async throws -> Sources {
        try await get("api/v1/sources", episodeItems(ep), as: Sources.self)
    }

    /// The captions so far (`/api/transcript`); never generates.
    func transcript(_ ep: EpisodeKey) async throws -> Transcript {
        try await get("api/v1/transcript", episodeItems(ep), as: Transcript.self)
    }

    /// The episode's picture and who searched it (`/api/episode/card`).
    /// `shown` is the tile's picture as the server drew it (`/api/thumb/...`),
    /// so the answer can say whether it is on the written episode's own
    /// branch (`keeps`, §751).
    func card(_ ep: EpisodeKey, title: String, episode: String, shown: String = "") async throws -> EpisodeCard {
        var items = [
            URLQueryItem(name: "q", value: ep.query),
            URLQueryItem(name: "title", value: title),
            URLQueryItem(name: "minutes", value: Self.minutes(ep.minutes)),
        ]
        if !episode.isEmpty { items.append(URLQueryItem(name: "episode", value: episode)) }
        if !ep.context.isEmpty { items.append(URLQueryItem(name: "context", value: ep.context)) }
        if !shown.isEmpty { items.append(URLQueryItem(name: "shown", value: shown)) }
        return try await get("api/v1/episode/card", items, as: EpisodeCard.self)
    }

    /// Four recommendations after an episode (`/api/nextup`).
    func nextUp(topicID: String, query: String) async throws -> [Tile] {
        try await get("api/v1/nextup", [
            URLQueryItem(name: "topic_id", value: topicID),
            URLQueryItem(name: "q", value: query),
        ], as: NextUpPage.self).topics
    }

    /// Is this episode saved for later?
    func isSaved(_ ep: EpisodeKey) async throws -> Bool {
        try await get("api/v1/saved", episodeItems(ep).filter { $0.name != "context" },
                      as: SavedState.self).saved
    }

    /// `source` says where it was saved from: the player, or a story.
    /// `episode` is the kept episode's id (§612): Saved for Later then
    /// replays that one and never writes it again; "" lets the server name
    /// the one kept under the question.
    func save(_ ep: EpisodeKey, title: String, source: String = "player",
              episode: String = "") async throws {
        _ = try await send("POST", "api/v1/saved", body: [
            "query": Self.cut(ep.query, 500), "minutes": ep.minutes,
            "title": Self.cut(title, 200), "source": Self.cut(source, 40),
            "episode": Self.cut(episode, 80),
        ], as: SavedState.self)
    }

    func unsave(_ ep: EpisodeKey) async throws {
        _ = try await sendQuery("DELETE", "api/v1/saved",
                                episodeItems(ep).filter { $0.name != "context" }, as: SavedState.self)
    }

    /// VIBE! the episode to your story (`/api/vibe`, `echo` in code).
    func vibe(_ ep: EpisodeKey, title: String, thread: String, caption: String,
              episode: String = "") async throws {
        // `EchoRequest`'s limits: query 300, title 200, thread 200, caption
        // 1000; the vibed episode's id (§612) so it replays by id.
        _ = try await send("POST", "api/v1/vibe", body: [
            "query": Self.cut(ep.query, 300), "title": Self.cut(title, 200), "minutes": ep.minutes,
            "thread": Self.cut(thread, 200), "caption": Self.cut(caption, 1000),
            "episode": Self.cut(episode, 80),
        ], as: Ignored.self)
    }

    func unvibe(_ ep: EpisodeKey) async throws {
        _ = try await sendQuery("DELETE", "api/v1/vibe",
                                episodeItems(ep).filter { $0.name != "context" }, as: OK.self)
    }

    /// A share link (`/s/<id>`) and its wording; no account needed.
    func share(_ ep: EpisodeKey, title: String, episode: String = "") async throws -> SharedLink {
        // Which episode (§612), so the link replays it and never writes.
        try await send("POST", "api/v1/share", body: [
            "query": Self.cut(ep.query, 500), "minutes": ep.minutes, "title": Self.cut(title, 200),
            "episode": Self.cut(episode, 80),
        ], as: SharedLink.self)
    }

    /// What the taste model learns from (`/api/event`). Fire and forget.
    func event(_ kind: String, topicID: String = "", text: String, thread: String = "",
               minutes: Double = 0, episode: String = "") async {
        var body: [String: Any] = ["kind": kind, "topic_id": topicID,
                                   "text": String(text.prefix(300)),
                                   "thread": String(thread.prefix(200))]
        if minutes > 0 { body["minutes"] = minutes }
        if !episode.isEmpty { body["episode"] = String(episode.prefix(80)) }
        _ = try? await send("POST", "api/v1/event", body: body, as: Ignored.self)
    }

    /// How far through it is, kept on the account (`POST /api/progress`).
    func noteResume(_ ep: EpisodeKey, seconds: Double, title: String, duration: Double,
                    episode: String) async {
        // `ProgressRequest`'s limits - query 500, title 200, context 300,
        // episode 80 - so a long field never silently loses the position.
        _ = try? await send("POST", "api/v1/progress", body: [
            "query": Self.cut(ep.query, 500), "minutes": ep.minutes, "seconds": min(max(0, seconds), 3600),
            "title": Self.cut(title, 200), "context": Self.cut(ep.context, 300),
            "duration": min(max(0, duration), 3600),
            "episode": Self.cut(episode, 80),
        ], as: Ignored.self)
    }

    /// A field cut to the server's `max_length` (counted in characters, as
    /// Python counts them; the web's `slice`).
    static func cut(_ text: String, _ most: Int) -> String {
        text.count > most ? String(text.prefix(most)) : text
    }

    /// The listening history row (`POST /api/history`).
    func noteListen(_ ep: EpisodeKey, surface: String, title: String, episode: String,
                    retitle: Bool = false) async {
        // The web's cuts (`noteListen`): query 500, title 200, context 300,
        // episode 80 - an over-long field is a 422 that would silently
        // leave the episode out of the history.
        var body: [String: Any] = [
            "query": String(ep.query.prefix(500)), "minutes": ep.minutes, "surface": surface,
            "title": String(title.prefix(200)), "context": String(ep.context.prefix(300)),
            "episode": String(episode.prefix(80)),
        ]
        if retitle { body["retitle"] = true }
        _ = try? await send("POST", "api/v1/history", body: body, as: Ignored.self)
    }

    private func get<T: Decodable>(_ path: String, _ items: [URLQueryItem], as type: T.Type) async throws -> T {
        try await sendQuery("GET", path, items, as: type)
    }

    private func sendQuery<T: Decodable>(_ method: String, _ path: String, _ items: [URLQueryItem],
                                         as type: T.Type) async throws -> T {
        let req = request(method, path, query: items)
        let (data, response) = try await exchange(req)
        try Self.check(response, data)
        do { return try Self.decoder.decode(T.self, from: data) } catch { throw FAMError.unreadable }
    }

    /// One request: a read through `readPaced` (its pace retry), anything
    /// else sent once - a POST is never repeated.
    func exchange(_ req: URLRequest) async throws -> (Data, URLResponse) {
        if req.httpMethod == "GET" {
            return try await readPaced(req)
        }
        return try await URLSession.shared.data(for: req)
    }

    /// A read (a GET), with one patient retry when the server's pace says
    /// "Slow down a moment" (429, `X-FAM-Refused-By: pace`): its
    /// `Retry-After`, five seconds at most, then once more - so a tab's
    /// first load (the feed above all) is not an error sentence because
    /// the 60-in-10-s read allowance was briefly full. A second refusal is
    /// answered as it was before.
    func readPaced(_ req: URLRequest) async throws -> (Data, URLResponse) {
        let first = try await patiently(req)
        guard let wait = Self.paceWait(first.1, first.0) else { return first }
        try? await Task.sleep(nanoseconds: UInt64(wait * 1_000_000_000))
        if Task.isCancelled { return first }
        return try await patiently(req)
    }

    /// `READ_TIMEOUT_MS` (§762): how long a screen's read is waited on
    /// before it is given up and asked once more. URLSession's own limit is
    /// 60 s, which left "Loading…" up for a minute on a stalled answer.
    static let readTimeout: TimeInterval = 8

    /// `TIMED_READS`: the reads a screen draws from, each a plain GET
    /// answered from stores. Never audio, a search, or anything that
    /// writes - those are long on purpose or must not be sent twice.
    /// The web's fifteen, then the nine more this app asks at launch
    /// (§782: the owner's recording, a stalled server and every picture
    /// and tab blank for 50 s on URLSession's 60 s): the feed, the
    /// bookmarks, the voices, the Terms, the invite link, the waitlist's
    /// status, the strip's scores and the two questions asked of the
    /// server itself. Twenty-four in all.
    static let timedReads: Set<String> = [
        "messages", "mixes", "mixes/fresh", "topics", "profile", "profile/stats", "circle",
        "friends", "friends/joined", "preferences", "categories", "explore/ranked",
        "explore/live", "auth/me", "notifications",
        "myfam", "saved", "voices", "consent", "invite", "waitlist/me", "live/now",
        "health", "client-status",
    ]

    /// The path after `api/v1/` when this is one of the timed reads.
    static func timedRead(_ req: URLRequest) -> String? {
        guard req.httpMethod == "GET", let path = req.url?.path,
              let cut = path.range(of: "/api/v1/") else { return nil }
        let name = String(path[cut.upperBound...])
        return timedReads.contains(name) ? name : nil
    }

    /// One of the timed reads waits `readTimeout`, then is asked once more;
    /// the notifications poll asks again by itself in three seconds, so it
    /// is tried once. Anything else is sent as it always was.
    private func patiently(_ req: URLRequest) async throws -> (Data, URLResponse) {
        guard let name = Self.timedRead(req) else {
            return try await URLSession.shared.data(for: req)
        }
        var timed = req
        timed.timeoutInterval = Self.readTimeout
        do {
            return try await URLSession.shared.data(for: timed)
        } catch let error as URLError {
            let again = error.code == .timedOut && name != "notifications" && !Task.isCancelled
            guard again else { throw error }
            return try await URLSession.shared.data(for: timed)
        }
    }

    /// A read's answer beside the bytes it came as, for the screens that
    /// keep their last answer to draw on the first frame (§762).
    private func getKeeping<T: Decodable>(_ path: String, _ items: [URLQueryItem],
                                          as type: T.Type) async throws -> (T, Data) {
        let (data, response) = try await readPaced(request("GET", path, query: items))
        try Self.check(response, data)
        do { return (try Self.decoder.decode(T.self, from: data), data) } catch { throw FAMError.unreadable }
    }

    /// The inbox with its bytes (`rememberInbox`).
    func inboxKeeping() async throws -> (InboxPage, Data) {
        try await getKeeping("api/v1/messages", [], as: InboxPage.self)
    }

    /// One of Explore's lists with its bytes (§782, `famLastRanked`): Most
    /// Played is kept on the device for the next launch.
    func exploreListKeeping(_ id: String) async throws -> (ExploreList, Data) {
        try await getKeeping("api/v1/explore/ranked", [URLQueryItem(name: "list", value: id)],
                             as: ExploreList.self)
    }

    /// Explore's categories with their bytes (§782).
    func categoriesKeeping() async throws -> (CategoriesPage, Data) {
        try await getKeeping("api/v1/categories", [], as: CategoriesPage.self)
    }

    /// How this launch went (§782, `POST /api/client/launch`): how long
    /// each tab's first read took from the app's open and whether it was
    /// answered, so a slow start is seen on /admin rather than on the
    /// owner's recording. Fire and forget - a lost report costs nothing.
    func reportLaunch(totalMs: Double, steps: [[String: Any]]) async {
        let body: [String: Any] = ["total_ms": totalMs, "steps": steps]
        _ = try? await send("POST", "api/v1/client/launch", body: body, as: Ignored.self)
    }

    /// Your playlists with their bytes (`famLastMixes`).
    func mixesKeeping() async throws -> ([Mix], Data) {
        let (page, data) = try await getKeeping("api/v1/mixes", [URLQueryItem(name: "joint", value: "1")],
                                                as: MixesPage.self)
        return (page.mixes, data)
    }

    /// Your profile with its bytes (`famLastProfile`).
    func myProfileKeeping() async throws -> (MyProfile, Data) {
        try await getKeeping("api/v1/profile", [URLQueryItem(name: "notes", value: "1")], as: MyProfile.self)
    }

    /// A period's numbers with their bytes (`famLastStats.<period>`).
    func profileStatsKeeping(period: String) async throws -> (ProfileStats, Data) {
        try await getKeeping("api/v1/profile/stats", [URLQueryItem(name: "period", value: period)],
                             as: ProfileStats.self)
    }

    /// Seconds to wait before asking again, when the answer is the pace's
    /// 429; nil for anything else (the allowance's 429 included).
    static func paceWait(_ response: URLResponse, _ data: Data) -> Double? {
        guard let http = response as? HTTPURLResponse, http.statusCode == 429 else { return nil }
        let by = http.value(forHTTPHeaderField: "X-FAM-Refused-By") ?? ""
        let slow = message(in: data).hasPrefix("Slow down")
        guard by == "pace" || (by.isEmpty && slow) else { return nil }
        let asked = Double(http.value(forHTTPHeaderField: "Retry-After") ?? "") ?? 1
        return min(5, max(0.5, asked))
    }

    /// A sample replayed on the waiting screen: exactly the request the
    /// waitlist lets through (`app._welcome_sample_request`).
    func sampleAudio(query: String) -> URLRequest {
        request("GET", "api/v1/audio", query: [
            URLQueryItem(name: "q", value: query),
            URLQueryItem(name: "minutes", value: Self.minutes(Self.browseMinutes)),
            URLQueryItem(name: "fmt", value: "pcm"),
            URLQueryItem(name: "cached_only", value: "true"),
        ])
    }

    /// A picture path from a tile (`/api/thumb/...`) as a full address.
    func picture(_ path: String) -> URL? {
        guard !path.isEmpty else { return nil }
        return URL(string: path, relativeTo: base)?.absoluteURL
    }

    /// 1.5 stays "1.5"; 2.0 is "2", as the server's keys are written.
    static func minutes(_ value: Double) -> String {
        value == value.rounded() ? String(Int(value)) : String(value)
    }

    // MARK: - Optional surveys (`surveys.py`, PROBLEMS.md §560)

    /// The survey to show at this moment, or nil. Asked only when one can be
    /// shown - the server counts an answer here as offered and does not
    /// offer the same survey again for a day. `moment` is `open` or
    /// `episode_end`.
    func offerSurvey(moment: String) async throws -> Survey? {
        try await send("POST", "api/v1/surveys/offer", body: ["moment": moment],
                       as: SurveyOffer.self).survey
    }

    /// One response: `{question: {"pick": ..., "text": ...}}`, as the web
    /// sends it. A refusal is the server's own sentence.
    func answerSurvey(_ survey: String, answers: [String: Any],
                      episodeID: String = "", episodeTitle: String = "") async throws {
        var body: [String: Any] = ["survey": survey, "answers": answers, "build": Self.client]
        if survey == "episode" {
            body["episode"] = ["id": String(episodeID.prefix(200)),
                               "title": String(episodeTitle.prefix(300))]
        }
        _ = try await send("POST", "api/v1/surveys/answer", body: body, as: Ignored.self)
    }

    /// "Not now": offered again a day later, never after the third.
    func dismissSurvey(_ survey: String) async {
        _ = try? await send("POST", "api/v1/surveys/dismiss", body: ["survey": survey],
                            as: Ignored.self)
    }

    // MARK: - Plumbing

    func request(_ method: String, _ path: String, query: [URLQueryItem] = []) -> URLRequest {
        var parts = URLComponents(url: base.appendingPathComponent(path),
                                  resolvingAgainstBaseURL: false)!
        if !query.isEmpty { parts.queryItems = query }
        var req = URLRequest(url: parts.url!)
        req.httpMethod = method
        // The Keychain's bearer token is the only identity (`listener-header`):
        // the server's session cookie is never stored or sent, so it can
        // never outrank the token (`_session_token` reads the cookie first).
        req.httpShouldHandleCookies = false
        req.setValue(Self.client, forHTTPHeaderField: "X-FAM-Client")
        // The listener's clock (`listener-clock`): the zone pinned in
        // Settings on this device, else the device's own.
        req.setValue(Self.listenerZone, forHTTPHeaderField: "X-FAM-TZ")
        req.setValue("application/json", forHTTPHeaderField: "Accept")
        if let token { req.setValue("Bearer " + token, forHTTPHeaderField: "Authorization") }
        return req
    }

    func send<T: Decodable>(_ method: String, _ path: String, body: [String: Any]? = nil,
                            as type: T.Type) async throws -> T {
        var req = request(method, path)
        if let body {
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
            req.httpBody = try JSONSerialization.data(withJSONObject: body)
        }
        let (data, response) = try await exchange(req)
        try Self.check(response, data)
        do {
            return try Self.decoder.decode(T.self, from: data)
        } catch {
            throw FAMError.unreadable
        }
    }

    static let decoder: JSONDecoder = {
        let d = JSONDecoder()
        d.keyDecodingStrategy = .convertFromSnakeCase
        return d
    }()

    static func check(_ response: URLResponse, _ data: Data) throws {
        if let http = response as? HTTPURLResponse { ClientStatusWatch.seen(http, data) }
        guard let http = response as? HTTPURLResponse, !(200..<300).contains(http.statusCode) else { return }
        let detail = message(in: data)
        // Only a waitlisted account is moved to its status page
        // (`/waitlist/me`); any other refusal of this kind is somebody the
        // server does not know as a member - signed out, to the front door
        // (§217, §231), exactly as the web's fetch wrapper decides.
        if let go = http.value(forHTTPHeaderField: "X-FAM-Waitlist") {
            if go == "/waitlist/me" { throw FAMError.waitlisted(detail) }
            throw FAMError.signedOut(detail)
        }
        if http.value(forHTTPHeaderField: "X-FAM-Consent") == "ai" { throw FAMError.consentRequired }
        if http.statusCode == 401 { throw FAMError.signedOut(detail) }
        throw FAMError.refused(status: http.statusCode, message: detail)
    }

    /// The server's own sentence: `detail` (FastAPI) or `error`.
    static func message(in data: Data) -> String {
        guard let body = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return "" }
        if let text = body["detail"] as? String { return text }
        if let text = body["error"] as? String { return text }
        return ""
    }
}

// MARK: - What the server sends

/// `/api/auth/me`, `/api/auth/login`, `/api/auth/signup` (`Listener.as_dict`).
struct Listener: Decodable, Equatable {
    let userId: String
    let email: String
    let authenticated: Bool
    let displayName: String?
    let status: String?
    let sessionToken: String?
    /// The activation step is still owed (§411): only `/api/auth/me` says
    /// so (a sign-up or log-in answer leaves it out, and it decodes nil).
    let activationNeeded: Bool?
    /// Whether the waitlist runs (`settings.waitlist`): only `/api/auth/me`
    /// says so. The app waits only when this and `waitlisted` are both true,
    /// as the web's `refreshAuth` does (`d.waitlist && d.status === "waitlisted"`).
    let waitlist: Bool?
    /// The app's public home (`APP_HOME_URL`), from `/api/auth/me`: where an
    /// invite sends somebody when there is no referral link.
    let home: String?
    /// The free month somebody let off the waitlist may claim (§593), from
    /// `/api/auth/me` only; nil for everyone else and in an older server's
    /// answer. `var` so a claim can update it in place.
    var freeMonth: FreeMonthOffer?
    /// Let in off the waitlist with the email alone and no way back in yet
    /// (§606): the first step is setting a password. `/api/auth/me` only;
    /// nil from an older server.
    let passwordNeeded: Bool?
    /// A FAM Ambassador (§648): the tag under their name. `var` so entering
    /// a code can set it in place; nil from an older server.
    var ambassador: Bool?
    /// A table demo's dummy account (§847): the simplified app. nil from an
    /// older server.
    let demo: Bool?
    /// The email is an Apple relay address, Hide My Email (§960, D10):
    /// `/api/auth/me` and a sign-in's answer. nil from an older server.
    let emailPrivateRelay: Bool?
    /// Made by Apple or Google with no password (§961, D13): offered "Find
    /// my account". `/api/auth/me` only; nil from an older server.
    let joinedWithProvider: Bool?
    /// The let-in link moved this phone's new Apple or Google sign-in onto
    /// the link's older account (§961): `/api/auth/link` only.
    let moved: Bool?

    /// Waiting for a place while the waitlist runs (`waitlist.WAITLISTED`).
    var waitlisted: Bool { status == "waitlisted" }

    /// The email as "Signed in as" draws it (§960, D10): a relay address
    /// reaches the account but is nobody's own, so it reads "Apple · private
    /// email". The suffix answers for an older server's reply.
    var shownEmail: String {
        Self.shown(email: email, relay: emailPrivateRelay)
    }

    static func shown(email: String, relay: Bool?) -> String {
        if relay == true || email.lowercased().hasSuffix("@privaterelay.appleid.com") {
            return "Apple \u{00B7} private email"
        }
        return email
    }
}

/// `/api/auth/me` `free_month` (§593): whether it is claimed, and the launch
/// month it runs (`starts`/`ends`, epoch seconds), nil until the admin sets
/// the day the full app is published.
struct FreeMonthOffer: Decodable, Equatable {
    let claimed: Bool
    let starts: Double?
    let ends: Double?
}

private struct FreeMonthClaimed: Decodable {
    let freeMonth: FreeMonthOffer
}

struct RailsPage: Decodable {
    let sections: [Rail]
    /// "taste", or "startup"/"sample" while a listener has no history:
    /// rail 1 is then headed "Start here".
    let tasteSource: String?
    let friendFaces: [FriendFace]?
    /// The followed teams' held games (§696, `topics.team_scores`), for
    /// the "Your teams" strip above the rails. Absent from an older
    /// server and from a guest's page: nothing is drawn. Each game carries
    /// its `card` since §720.
    let teams: [Tile]?
    /// The followed companies' prices (§720, `topics.followed_quotes`), the
    /// strip's second half ("Your stocks"). Absent from an older server.
    let quotes: [StockQuote]?
    /// "Follow X?" from listening (§713): the one topic they keep playing
    /// and do not follow. `{}` or absent when there is none.
    let followAsk: ListeningAsk?
}

/// `follow_ask` on the page: the topic, and how many of its episodes were
/// played. Lenient: `{}` decodes to an empty topic, which asks nothing.
struct ListeningAsk: Decodable {
    let topic: String
    let plays: Int?

    enum CodingKeys: String, CodingKey { case topic, plays }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        topic = (try? c.decodeIfPresent(String.self, forKey: .topic)) ?? ""
        plays = try? c.decodeIfPresent(Int.self, forKey: .plays)
    }
}

/// A game's score card (§720, `balldontlie_scores.score_card`, the web's
/// `scoreCardHTML`): where it stands, both sides and, once there is one,
/// the score. `state` is "live", "final" or "scheduled"; "" (the server's
/// `{}`) means the line could not be read back, and the card shows the
/// tile's title and line instead. `startsUtc` is "20:15", UTC, today.
/// Lenient: every field defaults, so a card never takes a tile away.
struct ScoreCard: Decodable, Hashable {
    let state: String
    let home: String
    let away: String
    let homeScore: Int?
    let awayScore: Int?
    let detail: String
    /// `detail` shortened for the card's one line (§913,
    /// `balldontlie_scores.short_clock`): "Q2 10:53". "" from an older
    /// server, and the card shows `detail` whole.
    let clock: String
    let startsUtc: String
    /// The start in epoch seconds (§853), on a game to come: a picked
    /// league shows the week, so the card says its day. nil from a server
    /// or a card without it, and the card reads `startsUtc` as before.
    let startsAt: Double?
    /// Polymarket's prices before kickoff (§747, `game_odds.for_game`);
    /// nil once the game starts or when no market was found.
    let odds: GameOdds?
    /// Each team's logo, FAM's own copy (§816, `/api/team-logo/...`); ""
    /// where none is kept, and the badge keeps its initials.
    let homeLogo: String
    let awayLogo: String
    /// Each side's short name from the provider's catalogue ("DAL"), for
    /// the card's "DAL vs SEA"; "" where it has none.
    let homeAbbr: String
    let awayAbbr: String

    enum CodingKeys: String, CodingKey {
        case state, home, away, homeScore, awayScore, detail, clock, startsUtc, startsAt, odds, homeLogo, awayLogo
        case homeAbbr, awayAbbr
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        state = (try? c.decodeIfPresent(String.self, forKey: .state)) ?? ""
        home = (try? c.decodeIfPresent(String.self, forKey: .home)) ?? ""
        away = (try? c.decodeIfPresent(String.self, forKey: .away)) ?? ""
        homeScore = (try? c.decodeIfPresent(Int.self, forKey: .homeScore)) ?? nil
        awayScore = (try? c.decodeIfPresent(Int.self, forKey: .awayScore)) ?? nil
        detail = (try? c.decodeIfPresent(String.self, forKey: .detail)) ?? ""
        clock = (try? c.decodeIfPresent(String.self, forKey: .clock)) ?? ""
        startsUtc = (try? c.decodeIfPresent(String.self, forKey: .startsUtc)) ?? ""
        startsAt = (try? c.decodeIfPresent(Double.self, forKey: .startsAt)) ?? nil
        odds = (try? c.decodeIfPresent(GameOdds.self, forKey: .odds)) ?? nil
        homeLogo = (try? c.decodeIfPresent(String.self, forKey: .homeLogo)) ?? ""
        awayLogo = (try? c.decodeIfPresent(String.self, forKey: .awayLogo)) ?? ""
        homeAbbr = (try? c.decodeIfPresent(String.self, forKey: .homeAbbr)) ?? ""
        awayAbbr = (try? c.decodeIfPresent(String.self, forKey: .awayAbbr)) ?? ""
    }

    /// Both scores are there (`c.home_score !== null`): a live score too
    /// old to stand comes without them (`SCORE_CARD_MAX_AGE`).
    var scored: Bool { homeScore != nil && awayScore != nil }
}

/// A game's Polymarket prices (§747): each part optional, as the web's
/// `scoreOddsHTML` reads them.
struct GameOdds: Decodable, Hashable {
    let favourite: String?
    let winPercent: Int?
    let spread: String?
    let total: String?
    /// §913 (`game_odds.parse_event`): each side's moneyline ("-245",
    /// "+245"), the spread's side ("home"/"away") and points, the total's
    /// number. nil from an older server or a market not priced.
    let homeMoneyline: String?
    let awayMoneyline: String?
    let spreadSide: String?
    let spreadPoints: String?
    let totalPoints: String?

    /// "Eagles −3.5 · Eagles 64% · O/U 47.5", or "" when it holds nothing.
    var line: String {
        var bits: [String] = []
        if let s = spread, !s.isEmpty {
            bits.append(s.replacingOccurrences(of: " -", with: " \u{2212}"))
        }
        if let f = favourite, let p = winPercent, !f.isEmpty { bits.append("\(f) \(p)%") }
        if let t = total, !t.isEmpty { bits.append(t) }
        return bits.joined(separator: " \u{00B7} ")
    }
}

/// A game's matchup page (`GET /api/live/matchup`, §865-§866; the web's
/// `drawMatchup`): both records, the betting line while the game has not
/// started, then the season sections the sweep read. Read from the
/// server's memory only; a game it has not seen has no sections, and
/// `why` says whether figures are coming ("pending") or never will
/// ("unseen", "off"). Lenient throughout: a field it cannot read is empty, never an error.
/// A price card's stock page (§887, `/api/live/stock`): the price as the
/// card shows it, the day's figures from the same sweep (`nil` when it did
/// not read one - never a made-up figure), and a month of daily closes,
/// `[unix time, close]` oldest first. `why` says why there is no chart:
/// "off" where nothing reads one, "pending" before the sweep has.
struct StockPage: Decodable {
    struct Figures: Decodable {
        let price: Double?
        let change: Double?
        let openPrice: Double?
        let high: Double?
        let low: Double?
        let prevClose: Double?
        let volume: Double?
        let open: Bool
        let asOf: Double
        let closedAt: Double

        enum CodingKeys: String, CodingKey {
            case price, change, openPrice, high, low, prevClose, volume, open, asOf, closedAt
        }

        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            price = try? c.decodeIfPresent(Double.self, forKey: .price)
            change = try? c.decodeIfPresent(Double.self, forKey: .change)
            openPrice = try? c.decodeIfPresent(Double.self, forKey: .openPrice)
            high = try? c.decodeIfPresent(Double.self, forKey: .high)
            low = try? c.decodeIfPresent(Double.self, forKey: .low)
            prevClose = try? c.decodeIfPresent(Double.self, forKey: .prevClose)
            volume = try? c.decodeIfPresent(Double.self, forKey: .volume)
            open = (try? c.decodeIfPresent(Bool.self, forKey: .open)) ?? false
            asOf = (try? c.decodeIfPresent(Double.self, forKey: .asOf)) ?? 0
            closedAt = (try? c.decodeIfPresent(Double.self, forKey: .closedAt)) ?? 0
        }
    }

    let symbol: String
    let quote: Figures?
    let closes: [[Double]]
    /// The lines a page picks between (§892): "1D", "1W", "1M", "6M",
    /// only those the server has read.
    let ranges: [String: StockRange]
    let why: String

    /// The order the range pills are drawn in (`CHART_RANGES`).
    static let rangeOrder = ["1D", "1W", "1M", "6M"]

    enum CodingKeys: String, CodingKey { case symbol, quote, closes, ranges, why }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        symbol = (try? c.decodeIfPresent(String.self, forKey: .symbol)) ?? ""
        quote = try? c.decodeIfPresent(Figures.self, forKey: .quote)
        closes = ((try? c.decodeIfPresent([[Double]].self, forKey: .closes)) ?? [])
            .filter { $0.count >= 2 }
        ranges = ((try? c.decodeIfPresent([String: StockRange].self, forKey: .ranges)) ?? [:])
            .filter { $0.value.points.count >= 2 }
        why = (try? c.decodeIfPresent(String.self, forKey: .why)) ?? ""
    }

    /// The ranges to offer, in order; a server from before §892 sends the
    /// month alone, as `closes`.
    var offered: [(key: String, line: StockRange)] {
        let held = Self.rangeOrder.compactMap { key in ranges[key].map { (key: key, line: $0) } }
        if !held.isEmpty { return held }
        return closes.count >= 2 ? [(key: "1M", line: StockRange(points: closes, base: closes[0][1]))] : []
    }
}

/// One of a stock page's lines (§892): `[unix time, price]` oldest first,
/// and the price its change is measured from (the previous close for the
/// day, else the line's first point).
struct StockRange: Decodable {
    let points: [[Double]]
    let base: Double

    enum CodingKeys: String, CodingKey { case points, base }

    init(points: [[Double]], base: Double) {
        self.points = points
        self.base = base
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        points = ((try? c.decodeIfPresent([[Double]].self, forKey: .points)) ?? [])
            .filter { $0.count >= 2 }
        base = (try? c.decodeIfPresent(Double.self, forKey: .base)) ?? 0
    }
}

struct MatchupPage: Decodable {
    let league: String
    let kind: String
    let homeRecord: String
    let awayRecord: String
    let homeAbbr: String
    let awayAbbr: String
    let sections: [MatchupSection]
    let odds: GameOdds?
    let why: String

    enum CodingKeys: String, CodingKey {
        case league, kind, homeRecord, awayRecord, homeAbbr, awayAbbr, sections, odds, why
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        league = (try? c.decodeIfPresent(String.self, forKey: .league)) ?? ""
        kind = (try? c.decodeIfPresent(String.self, forKey: .kind)) ?? ""
        homeRecord = (try? c.decodeIfPresent(String.self, forKey: .homeRecord)) ?? ""
        awayRecord = (try? c.decodeIfPresent(String.self, forKey: .awayRecord)) ?? ""
        homeAbbr = (try? c.decodeIfPresent(String.self, forKey: .homeAbbr)) ?? ""
        awayAbbr = (try? c.decodeIfPresent(String.self, forKey: .awayAbbr)) ?? ""
        // Every part decodes leniently, so one odd section is never the page.
        sections = (try? c.decodeIfPresent([MatchupSection].self, forKey: .sections)) ?? []
        odds = (try? c.decodeIfPresent(GameOdds.self, forKey: .odds)) ?? nil
        why = (try? c.decodeIfPresent(String.self, forKey: .why)) ?? ""
    }
}

/// One of a matchup page's sections: `leaders` (a row a category, each
/// side's leader), `ranked` (each side's top three), `bars` (team
/// figures, the home side's share of a bar) or `table` (hockey's
/// goaltenders, §871: `columns` heads each row's `cells`).
struct MatchupSection: Decodable {
    let kind: String
    let title: String
    let unit: String
    let rows: [MatchupRow]
    let home: [MatchupPerson]
    let away: [MatchupPerson]
    let columns: [String]

    enum CodingKeys: String, CodingKey { case kind, title, unit, rows, home, away, columns }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        kind = (try? c.decodeIfPresent(String.self, forKey: .kind)) ?? ""
        title = (try? c.decodeIfPresent(String.self, forKey: .title)) ?? ""
        unit = (try? c.decodeIfPresent(String.self, forKey: .unit)) ?? ""
        rows = (try? c.decodeIfPresent([MatchupRow].self, forKey: .rows)) ?? []
        home = (try? c.decodeIfPresent([MatchupPerson].self, forKey: .home)) ?? []
        away = (try? c.decodeIfPresent([MatchupPerson].self, forKey: .away)) ?? []
        columns = (try? c.decodeIfPresent([String].self, forKey: .columns)) ?? []
    }
}

/// A row of a section. On `leaders` each side is a person (nil: not
/// listed); on `bars` each side is a figure already written ("118.2",
/// "47.2%"), with `homeShare` the home side's part of the bar and, for a
/// percentage, each side's own fill out of 100. On `table` a row is one
/// player: his `side` ("away" or "home"), `person` and `cells`.
struct MatchupRow: Decodable {
    let label: String
    let kind: String
    let side: String
    let person: MatchupPerson?
    let cells: [String]
    let homePerson: MatchupPerson?
    let awayPerson: MatchupPerson?
    let homeFigure: String
    let awayFigure: String
    let homeShare: Double?
    let homeFill: Double?
    let awayFill: Double?

    enum CodingKeys: String, CodingKey {
        case label, kind, side, person, cells, home, away, homeShare, homeFill, awayFill
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        label = (try? c.decodeIfPresent(String.self, forKey: .label)) ?? ""
        kind = (try? c.decodeIfPresent(String.self, forKey: .kind)) ?? ""
        side = (try? c.decodeIfPresent(String.self, forKey: .side)) ?? ""
        person = (try? c.decodeIfPresent(MatchupPerson.self, forKey: .person)) ?? nil
        cells = (try? c.decodeIfPresent([String].self, forKey: .cells)) ?? []
        homePerson = (try? c.decodeIfPresent(MatchupPerson.self, forKey: .home)) ?? nil
        awayPerson = (try? c.decodeIfPresent(MatchupPerson.self, forKey: .away)) ?? nil
        homeFigure = (try? c.decodeIfPresent(String.self, forKey: .home)) ?? ""
        awayFigure = (try? c.decodeIfPresent(String.self, forKey: .away)) ?? ""
        homeShare = (try? c.decodeIfPresent(Double.self, forKey: .homeShare)) ?? nil
        homeFill = (try? c.decodeIfPresent(Double.self, forKey: .homeFill)) ?? nil
        awayFill = (try? c.decodeIfPresent(Double.self, forKey: .awayFill)) ?? nil
    }
}

/// A player on a matchup page: "J. Murray", shirt number, position, the
/// figure drawn large ("26.1") and the line under it ("50.6 FG%").
struct MatchupPerson: Decodable, Hashable {
    let name: String
    let number: String
    let pos: String
    let value: String
    let sub: String

    enum CodingKeys: String, CodingKey { case name, number, pos, value, sub }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        name = (try? c.decodeIfPresent(String.self, forKey: .name)) ?? ""
        number = (try? c.decodeIfPresent(String.self, forKey: .number)) ?? ""
        pos = (try? c.decodeIfPresent(String.self, forKey: .pos)) ?? ""
        value = (try? c.decodeIfPresent(String.self, forKey: .value)) ?? ""
        sub = (try? c.decodeIfPresent(String.self, forKey: .sub)) ?? ""
    }
}

/// A followed company's price (§720, `topics.followed_quotes`; the web's
/// `quoteCardHTML`), or on Explore a big mover's (§726). `id`, `title`,
/// `query` and `tags` are the tile a tap plays; a popular mover nobody
/// follows has `id` "" and plays nothing. `change` is the day's move in
/// percent; `open` whether the market is, `asOf` when the price was read
/// (epoch seconds). Lenient throughout: one odd price never empties the
/// page it rides on.
struct StockQuote: Decodable, Hashable {
    let id: String
    let symbol: String
    let name: String
    let price: Double
    let change: Double
    let open: Bool
    let asOf: Double
    /// A price past the sweep's window (12.1.26, `shown_quote`): when it
    /// closed, so the card says "Fri close". 0 otherwise.
    let closedAt: Double
    let title: String
    let query: String
    let tags: [String]

    enum CodingKeys: String, CodingKey {
        case id, symbol, name, price, change, open, asOf, closedAt, title, query, tags
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = (try? c.decodeIfPresent(String.self, forKey: .id)) ?? ""
        symbol = (try? c.decodeIfPresent(String.self, forKey: .symbol)) ?? ""
        name = (try? c.decodeIfPresent(String.self, forKey: .name)) ?? ""
        price = (try? c.decodeIfPresent(Double.self, forKey: .price)) ?? 0
        change = (try? c.decodeIfPresent(Double.self, forKey: .change)) ?? 0
        open = (try? c.decodeIfPresent(Bool.self, forKey: .open)) ?? false
        asOf = (try? c.decodeIfPresent(Double.self, forKey: .asOf)) ?? 0
        closedAt = (try? c.decodeIfPresent(Double.self, forKey: .closedAt)) ?? 0
        title = (try? c.decodeIfPresent(String.self, forKey: .title)) ?? ""
        query = (try? c.decodeIfPresent(String.self, forKey: .query)) ?? ""
        tags = (try? c.decodeIfPresent([String].self, forKey: .tags)) ?? []
    }

    /// The tile a tap plays (`startBankTopic(q.id)`): the held market
    /// story about the company, else "what is moving X stock today" under
    /// its `quote-` id, which the server answers from the listener's own
    /// subjects.
    var tile: Tile {
        let heading = title.isEmpty ? name : title
        return Tile(id: id, title: heading, query: query.isEmpty ? heading : query, tags: tags)
    }
}

/// One card on Explore's live rails (§726, `topics.score_rails`): a game
/// (`Tile` with its `card`) or a price (`StockQuote`), plus what the rail
/// adds - `popular` (outlined, with a foot line), `why` ("Popular", "Big
/// mover") and `follow`, the names its + may follow (empty: no +, since a
/// + that moved nothing would be a dead control).
struct ExploreLiveItem<Body: Decodable>: Decodable {
    let body: Body
    let popular: Bool
    let why: String
    let follow: [String]
    /// Which of `follow` the listener already follows (§731): the star is
    /// a check for these, and pressed again it unfollows.
    let following: [String]

    private enum Extra: String, CodingKey {
        case popular, why, follow, following
    }

    init(from decoder: Decoder) throws {
        body = try Body(from: decoder)
        let c = try decoder.container(keyedBy: Extra.self)
        popular = (try? c.decodeIfPresent(Bool.self, forKey: .popular)) ?? false
        why = (try? c.decodeIfPresent(String.self, forKey: .why)) ?? ""
        follow = (try? c.decodeIfPresent([String].self, forKey: .follow)) ?? []
        following = (try? c.decodeIfPresent([String].self, forKey: .following)) ?? []
    }
}

/// One row of the team search beside the Sports rail (§731,
/// `/api/teams/search`): a seeded major-league team, its league, and
/// whether the listener follows it.
struct TeamSearchRow: Decodable, Hashable {
    let name: String
    let league: String
    let following: Bool
    /// §769: the chips this team is under (a school is NCAAF, NCAAM and
    /// NCAAW); its one league from a server before that.
    let groups: [String]
    /// Its conference ("Mountain West"), "" for a team that is no school.
    let conference: String
    /// 12.14.26: a school's conference per college chip ("NCAAF": "FBS
    /// Independents", "NCAAM": "ACC"); empty from a server before that.
    let conferences: [String: String]

    /// The conference it plays the chip's sport in.
    func conference(in chip: String) -> String { conferences[chip] ?? conference }

    enum CodingKeys: String, CodingKey { case name, league, following, groups, conference, conferences }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        name = (try? c.decodeIfPresent(String.self, forKey: .name)) ?? ""
        league = (try? c.decodeIfPresent(String.self, forKey: .league)) ?? ""
        following = (try? c.decodeIfPresent(Bool.self, forKey: .following)) ?? false
        let said = (try? c.decodeIfPresent([String].self, forKey: .groups)) ?? []
        groups = said.isEmpty ? (league.isEmpty ? [] : [league]) : said
        conference = (try? c.decodeIfPresent(String.self, forKey: .conference)) ?? ""
        conferences = (try? c.decodeIfPresent([String: String].self, forKey: .conferences)) ?? [:]
    }
}

/// A team in a college sport's Top 25 (§769): its place in the week's AP
/// poll, and its game on today's card when it has one.
struct RankedTeam: Decodable, Hashable {
    let rank: Int
    let name: String
    let following: Bool
    let card: ScoreCard?

    enum CodingKeys: String, CodingKey { case rank, name, following, card }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        rank = (try? c.decodeIfPresent(Int.self, forKey: .rank)) ?? 0
        name = (try? c.decodeIfPresent(String.self, forKey: .name)) ?? ""
        following = (try? c.decodeIfPresent(Bool.self, forKey: .following)) ?? false
        card = (try? c.decodeIfPresent(ScoreCard.self, forKey: .card)) ?? nil
    }
}

/// One chip of the team search's top row (§769): the league, the topic
/// that follows all of it, and for a college sport its major conferences
/// and Top 25.
struct TeamSearchLeague: Decodable, Hashable {
    let key: String
    let label: String
    let follow: String
    let following: Bool
    let conferences: [String]
    let top25: [RankedTeam]

    enum CodingKeys: String, CodingKey { case key, label, follow, following, conferences, top25 }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        key = (try? c.decodeIfPresent(String.self, forKey: .key)) ?? ""
        label = (try? c.decodeIfPresent(String.self, forKey: .label)) ?? key
        follow = (try? c.decodeIfPresent(String.self, forKey: .follow)) ?? ""
        following = (try? c.decodeIfPresent(Bool.self, forKey: .following)) ?? false
        conferences = (try? c.decodeIfPresent([String].self, forKey: .conferences)) ?? []
        top25 = (try? c.decodeIfPresent([RankedTeam].self, forKey: .top25)) ?? []
    }
}

struct TeamSearchPage: Decodable {
    let teams: [TeamSearchRow]
    /// §769: the top row; empty from a server before that.
    let leagues: [TeamSearchLeague]

    enum CodingKeys: String, CodingKey { case teams, leagues }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        teams = (try? c.decodeIfPresent([TeamSearchRow].self, forKey: .teams)) ?? []
        leagues = (try? c.decodeIfPresent([TeamSearchLeague].self, forKey: .leagues)) ?? []
    }
}

/// One row of the stock search beside the Markets rail (§731,
/// `/api/markets/search`): the listing, its price and move when one
/// stands (`nil` otherwise - never a made-up figure), and what its star
/// may follow.
struct StockSearchRow: Decodable, Hashable {
    let symbol: String
    let name: String
    let price: Double?
    let change: Double?
    let follow: [String]
    let following: [String]

    enum CodingKeys: String, CodingKey { case symbol, name, price, change, follow, following }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        symbol = (try? c.decodeIfPresent(String.self, forKey: .symbol)) ?? ""
        name = (try? c.decodeIfPresent(String.self, forKey: .name)) ?? ""
        price = try? c.decodeIfPresent(Double.self, forKey: .price)
        change = try? c.decodeIfPresent(Double.self, forKey: .change)
        follow = (try? c.decodeIfPresent([String].self, forKey: .follow)) ?? []
        following = (try? c.decodeIfPresent([String].self, forKey: .following)) ?? []
    }
}

struct StockSearchPage: Decodable {
    let stocks: [StockSearchRow]

    enum CodingKeys: String, CodingKey { case stocks }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        stocks = (try? c.decodeIfPresent([StockSearchRow].self, forKey: .stocks)) ?? []
    }
}

/// `GET /api/explore/live` (§726): Sports above Markets, each the
/// listener's own first, then popular ones; `signed_in` whether the
/// server knows an account (a guest's + is offered sign-up). A rail that
/// will not decode is an empty rail, never a failed page.
/// `GET /api/live/now` (§747): the strip's teams and prices as the server
/// holds them now, and the game lines of the tiles asked about.
struct LiveNowPage: Decodable {
    let teams: [Tile]?
    let quotes: [StockQuote]?
    let lines: [LiveNowLine]?
}

struct LiveNowLine: Decodable {
    let id: String
    let liveLine: String?
    let liveStatus: String?
    let liveAsOf: Double?
}

struct ExploreLivePage: Decodable {
    let sports: [ExploreLiveItem<Tile>]
    let markets: [ExploreLiveItem<StockQuote>]
    let signedIn: Bool?
    /// Each league whose mark is approved (§870, `league_marks`): the
    /// league picker draws it in the league's square. Absent from older
    /// servers, and then every square keeps its lettering.
    let leagueMarks: [String: LeagueMark]

    enum CodingKeys: String, CodingKey {
        case sports, markets, signedIn, leagueMarks
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        sports = (try? c.decodeIfPresent([ExploreLiveItem<Tile>].self, forKey: .sports)) ?? []
        markets = (try? c.decodeIfPresent([ExploreLiveItem<StockQuote>].self, forKey: .markets)) ?? []
        signedIn = (try? c.decodeIfPresent(Bool.self, forKey: .signedIn)) ?? nil
        // Keyed by league ids: put back as the server sent them (§584).
        leagueMarks = ShareTarget.serverKeyed((try? c.decodeIfPresent([String: LeagueMark].self, forKey: .leagueMarks)) ?? nil) ?? [:]
    }
}

/// A league's approved mark (`team_logos.filter_marks`).
struct LeagueMark: Decodable, Hashable {
    let logo: String
    /// "dark" when the mark is pale and keeps the league's colour behind
    /// it, else "light".
    var ground: String? = nil
}

/// A face a card's "friends listened" pill points into (`friend_faces`).
struct FriendFace: Decodable, Hashable {
    let name: String
    let handle: String?
    let avatar: String?
    /// The E mark before a flagged name (§224).
    let explicit: Bool?
}

/// `/api/listened` (§543): the friends who listened to one question -
/// `count` all of them, `faces` the newest first. Lenient: anything
/// missing decodes as nobody.
struct ListenedPage: Decodable {
    let count: Int?
    let faces: [FriendFace]?
}

/// `/api/myfam/section`.
struct SectionPage: Decodable {
    let key: String
    let topics: [Tile]
    let emptyReason: String?
    let ready: Int?
    let total: Int?
    let more: Bool?
    let wrapped: Bool?
    let caughtUp: Bool?
    let friendFaces: [FriendFace]?
    let groups: [TileGroup]?
    /// The page's size when it was dealt one (`page_size`): Refresh is
    /// offered only then (`renderSection`).
    let pageSize: Int?
}

/// Trending's View more, by continent: Worldwide first (§174).
struct TileGroup: Decodable, Identifiable {
    let key: String
    let label: String
    let yours: Bool?
    let topics: [Tile]
    var id: String { key }
}

struct SavedPage: Decodable { let items: [SavedItem] }

struct SavedItem: Decodable {
    let query: String
    let minutes: Double
    let title: String?
    /// The shelf's own row id, its folder ("" unfiled) and where it was
    /// saved from (`saved.SavedItem.as_dict`); a pointer, never an episode id.
    let id: String?
    let folderId: String?
    let source: String?
    /// The episode that was saved (§612): played by id, never written again.
    let episode: String?
}

/// `/api/circle?notes=1`.
struct CirclePage: Decodable {
    var circle: [CirclePerson]
    var me: CircleMe?

    /// How long a story is up, in seconds (`CIRCLE_VIBE_WINDOW`).
    static let storyLife: Double = 24 * 3600

    /// The row without the stories that have come down since it was asked
    /// for (`dropOldStories`, §1036): it is drawn from the copy this phone
    /// kept, and stays drawn while the app is open.
    func current(at now: Double = Date().timeIntervalSince1970) -> CirclePage {
        var page = self
        let from = now - Self.storyLife
        for i in page.circle.indices {
            page.circle[i].stories.removeAll { $0.at < from }
        }
        if let mine = page.me?.stories {
            page.me?.stories = mine.filter { $0.at >= from }
        }
        return page
    }
}

struct CirclePerson: Decodable, Identifiable {
    let userId: String
    let name: String
    let handle: String
    let avatar: String
    /// Their stories up now: the only thing that rings a face (§1036).
    var stories: [Story]
    var id: String { userId }
}

struct CircleMe: Decodable {
    let name: String?
    let handle: String?
    let avatar: String?
    var stories: [Story]?
}

/// A vibe on someone's story, or a note (`kind: "note"`, no episode).
/// `style` is the editor's layout (a note's background, the text's face,
/// size and place, stickers); `tags` the people @mentioned on it.
struct Story: Decodable, Identifiable, Hashable {
    let id: Int
    let kind: String?
    let query: String?
    let title: String?
    let minutes: Double?
    let caption: String?
    let text: String?
    let at: Double
    let style: StoryStyle?
    let tags: [StoryTag]?
    /// Posted to Close Friends only.
    let close: Bool?
    /// The vibed episode (§612): played by id, never written again.
    let episode: String?
}

/// A story's layout (`social.clean_style` / `clean_note_style`). Every
/// field optional and read leniently: a layout the app cannot read draws
/// the plain page rather than dropping the faces row. A vibe's picture is
/// framed (`frame`), sized (`zoom`) and moved (`tx`, `ty`); a note has a
/// background (`bg`) instead.
struct StoryStyle: Decodable, Hashable {
    let bg: String?
    let font: String?
    let size: Double?
    let cx: Double?
    let cy: Double?
    let frame: String?
    let zoom: Double?
    let tx: Double?
    let ty: Double?
    let thumb: String?
    let stickers: [StorySticker]

    enum CodingKeys: String, CodingKey { case bg, font, size, cx, cy, frame, zoom, tx, ty, thumb, stickers }

    init(from decoder: Decoder) throws {
        let c = try? decoder.container(keyedBy: CodingKeys.self)
        bg = try? c?.decodeIfPresent(String.self, forKey: .bg)
        font = try? c?.decodeIfPresent(String.self, forKey: .font)
        size = try? c?.decodeIfPresent(Double.self, forKey: .size)
        cx = try? c?.decodeIfPresent(Double.self, forKey: .cx)
        cy = try? c?.decodeIfPresent(Double.self, forKey: .cy)
        frame = try? c?.decodeIfPresent(String.self, forKey: .frame)
        zoom = try? c?.decodeIfPresent(Double.self, forKey: .zoom)
        tx = try? c?.decodeIfPresent(Double.self, forKey: .tx)
        ty = try? c?.decodeIfPresent(Double.self, forKey: .ty)
        thumb = try? c?.decodeIfPresent(String.self, forKey: .thumb)
        let found = try? c?.decodeIfPresent([StorySticker].self, forKey: .stickers)
        stickers = found ?? []
    }

    /// Whether the editor laid this out at all (`storyHasLayout`).
    var isEmpty: Bool {
        bg == nil && font == nil && size == nil && cx == nil && cy == nil && frame == nil && zoom == nil
            && tx == nil && ty == nil && thumb == nil && stickers.isEmpty
    }
}

/// A sticker on a story: an emoji or a word, where it sits, its scale and turn.
struct StorySticker: Decodable, Hashable {
    let k: String
    let x: Double
    let y: Double
    let s: Double
    let r: Double

    enum CodingKeys: String, CodingKey { case k, x, y, s, r }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        k = (try? c.decodeIfPresent(String.self, forKey: .k)) ?? ""
        x = (try? c.decodeIfPresent(Double.self, forKey: .x)) ?? 0.5
        y = (try? c.decodeIfPresent(Double.self, forKey: .y)) ?? 0.5
        s = (try? c.decodeIfPresent(Double.self, forKey: .s)) ?? 1
        r = (try? c.decodeIfPresent(Double.self, forKey: .r)) ?? 0
    }
}

/// Somebody @mentioned on a story, and where the tag sits.
struct StoryTag: Decodable, Hashable {
    let handle: String
    let name: String
    let x: Double
    let y: Double

    enum CodingKeys: String, CodingKey { case handle, name, x, y }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        handle = (try? c.decodeIfPresent(String.self, forKey: .handle)) ?? ""
        name = (try? c.decodeIfPresent(String.self, forKey: .name)) ?? ""
        x = (try? c.decodeIfPresent(Double.self, forKey: .x)) ?? 0.5
        y = (try? c.decodeIfPresent(Double.self, forKey: .y)) ?? 0.3
    }
}

/// `/api/waitlist/me`, the two fields an invite needs.
/// `/api/waitlist/me`: everything the web's status page (`/waitlist/me`)
/// draws (decision 2) - the place, the line, the referral link, Your FAM.
struct WaitlistMe: Decodable {
    let waitlist: Bool?
    let referralLink: String?
    let status: String?
    let admin: Bool?
    let name: String?
    let place: Int?
    let total: Int?
    let cutoff: Int?
    let placesUntil: Int?
    let inNextBatch: Bool?
    let referralCode: String?
    let invites: Int?
    /// Whether the account already names who invited it (phase 2): false
    /// offers the invite code screen once; nil from an older server, which
    /// offers nothing.
    let invited: Bool?
    /// Five friends earn a free month (§577); absent from an older server.
    let freeMonth: WaitlistFreeMonth?
    let fam: [WaitlistFamPerson]?
    let details: WaitlistDetails?
}

/// `free_month` on `/api/waitlist/me` (§577): how many of the five friends
/// have joined with the link, whether the month is earned, and - once an
/// admin has set the day the whole app goes live - when it runs.
struct WaitlistFreeMonth: Decodable, Hashable {
    let needed: Int
    let invites: Int
    let remaining: Int
    let earned: Bool
    /// Seconds since the epoch, or nil until the launch day is set.
    let starts: Double?
    let ends: Double?
}

/// One of "Your FAM" on the status page: a friend, or somebody who joined
/// with this account's link.
struct WaitlistFamPerson: Decodable, Hashable {
    let name: String?
    let handle: String?
    let avatar: String?
    let initials: String?
    let invited: Bool?
    let waitlisted: Bool?
    var invitation: JoinedInvite? = nil
}

/// A friend who joined by an invitation made for them by name (§1018): its
/// token, and what to say ("TJ opened your invitation and joined FAM.").
/// The server sends it until the app has shown it (`stampInvite`, `seen`).
struct JoinedInvite: Decodable, Hashable {
    let token: String
    let line: String
}

/// The status page's own details: `has_password` false for an email-only
/// join (§606), whose sign-out is warned about first; its password is the
/// first step once let in (`PasswordFirstView`).
struct WaitlistDetails: Decodable, Hashable {
    let email: String?
    let hasPassword: Bool?
}

/// `/api/waitlist/people`: the status page's friend search.
struct WaitlistPeople: Decodable {
    let people: [WaitlistPerson]
}

struct WaitlistPerson: Decodable, Hashable, Identifiable {
    let userId: String
    let name: String
    let handle: String
    let avatar: String
    let initials: String
    let waitlisted: Bool
    let added: Bool
    let friend: Bool
    var id: String { userId }
}

/// `/api/waitlist/add`.
struct WaitlistAdded: Decodable {
    let ok: Bool
    let friend: Bool?
}

/// `/api/client-status` (`client_versions.status_for`): what the server
/// makes of this build - asked at launch (IOS_APP.md: 1.0 must).
struct ClientStatus: Decodable {
    let status: String
    let supported: Bool
    let updateRecommended: Bool
    let updateRequired: Bool
    let message: String
}

/// `X-FAM-Client-Status` on any answer, and a 426 (§172, §208): the app is
/// told on the main queue - `deprecated` to say once that a newer FAM is
/// out, `retired` (or the 426) to raise the update screen with the server's
/// sentence and its `update_url` (APP_STORE_URL).
enum ClientStatusWatch {
    /// Set by the app: the status ("deprecated" / "retired"), the 426's
    /// sentence and its store link ("" when the answer had none).
    static var handler: ((String, String, String) -> Void)?

    static func seen(_ http: HTTPURLResponse, _ data: Data) {
        let header = http.value(forHTTPHeaderField: "X-FAM-Client-Status") ?? ""
        let retired = http.statusCode == 426 || header == "retired"
        guard retired || header == "deprecated" else { return }
        var words = ""
        var link = ""
        if http.statusCode == 426,
           let body = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
            words = body["error"] as? String ?? ""
            link = body["update_url"] as? String ?? ""
        }
        let status = retired ? "retired" : "deprecated"
        DispatchQueue.main.async { ClientStatusWatch.handler?(status, words, link) }
    }
}

/// The Terms block of `/api/consent` (§228, `consent.describe_terms`).
struct TermsState: Decodable, Equatable {
    let version: Int
    let accepted: Bool
    let acceptedVersion: Int?
}

/// `/api/consent`, read for its `terms` block only (FAMSafety reads `ai`).
struct ConsentTermsPage: Decodable {
    let terms: TermsState
}

/// `/api/myfam/catalog` and `/api/myfam/search`.
struct CatalogPage: Decodable { let episodes: [CatalogEpisode] }

struct CatalogEpisode: Decodable, Hashable {
    let query: String
    let title: String
    let minutes: Double
    let plays: Int?
    let sourcedAgeSeconds: Double?
    let explicit: Bool?
    let letter: String?
    let thumb: String?
    /// Its team logos (§821), a pair in the picture's corner (§823).
    @LenientLogos var logos: [EpisodeLogo]?
}

/// One row of DailyFAM: "Made for you", "Trending", …
struct Rail: Decodable, Identifiable, Equatable {
    let key: String
    let title: String
    var topics: [Tile]
    /// What an empty rail says, in the server's words (`_empty_reason`).
    let emptyReason: String?
    /// A followed topic's own "More X" row (§713): no screen behind it, so
    /// no View more; and with nothing left in it, not a row at all (§716).
    let shelf: Bool?
    var isShelf: Bool { shelf == true }
    var id: String { key }

    /// The rails dailyFAM draws, by key (§998, the web's `HOME_RAILS`).
    static let home = ["from_history", "world_trending"]
}

/// A tile: a title and an angle, scripted on tap (`tile-title-angle`).
struct Tile: Decodable, Identifiable, Hashable {
    let id: String
    let title: String
    let subtitle: String
    let angle: String
    let query: String
    let thumb: String
    /// The subject printed on the picture ("TECH"), `thumb_facet`.
    let thumbFacet: String
    /// Written already: plays at once ("ready").
    let cached: Bool
    /// Whether a tap would play kept audio, on the pages that say so: a
    /// table demo's tiles (§849). nil everywhere else.
    var playable: Bool? = nil
    /// A game's line ("Eagles 21 - 17 Cowboys, Q3") and how live it is.
    var liveLine: String
    var liveStatus: String
    var liveAsOf: Double
    let friendsListened: Int
    /// Indexes into the page's `friend_faces`.
    let friendsFaces: [Int]
    /// The subject tags; the first labels a card with no `thumb_facet`.
    let tags: [String]
    /// The drawing a card with no picture shows (`seedThumbSVG`).
    let icon: String
    /// Why a Made-for-you card is here, when the answer is "you follow
    /// it" (§696): the followed topic's name, drawn as "Because you follow
    /// X" on a line of its own. "" on every other tile and from an older
    /// server.
    let why: String
    /// When `why` is empty: the followed subject a card sits next to
    /// ("Related to X", `chosen_kin`, §713), else the filler's words
    /// ("More to explore"). Both "" from an older server.
    let related: String
    let filler: String
    /// A followed team's game as a score card (§720, `teams[].card`; on
    /// Explore's Sports rail too, §726). nil on every other tile, from an
    /// older server, and when the server could not read the line back.
    let card: ScoreCard?
    /// A game card's league, its top right ("NBA", "CFB", "EPL"; 12.1.26
    /// packet: "always have the league in the top right"). "" when unknown
    /// or from an older server.
    let league: String
    /// The card's own short title and line (§747, `card_title` and
    /// `card_angle`): `title` and `angle` stay whole for the player, the
    /// queue and history. "" from an older server.
    let cardTitle: String
    let cardAngle: String
    /// The episode's team logos (§821, `logos`): a badge over the picture's
    /// bottom left corner, never a picture of its own (§823). [] for none
    /// and from an older server.
    var logos: [EpisodeLogo] = []

    /// The title a card draws: its short one, else the whole one.
    var cardHeading: String { cardTitle.isEmpty ? title : cardTitle }

    enum CodingKeys: String, CodingKey {
        case id, title, subtitle, angle, query, thumb, thumbFacet, cached
        case liveLine, liveStatus, liveAsOf, friendsListened, friendsFaces, tags, icon, why, related, filler
        case card, league, cardTitle, cardAngle, logos, playable
    }

    /// Lenient: a tile from any rail decodes even if a field is missing,
    /// so one shape change never empties a screen.
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        title = try c.decodeIfPresent(String.self, forKey: .title) ?? ""
        subtitle = try c.decodeIfPresent(String.self, forKey: .subtitle) ?? ""
        angle = try c.decodeIfPresent(String.self, forKey: .angle) ?? ""
        query = try c.decodeIfPresent(String.self, forKey: .query) ?? title
        thumb = try c.decodeIfPresent(String.self, forKey: .thumb) ?? ""
        thumbFacet = try c.decodeIfPresent(String.self, forKey: .thumbFacet) ?? ""
        cached = try c.decodeIfPresent(Bool.self, forKey: .cached) ?? false
        playable = (try? c.decodeIfPresent(Bool.self, forKey: .playable)) ?? nil
        liveLine = try c.decodeIfPresent(String.self, forKey: .liveLine) ?? ""
        liveStatus = try c.decodeIfPresent(String.self, forKey: .liveStatus) ?? ""
        liveAsOf = try c.decodeIfPresent(Double.self, forKey: .liveAsOf) ?? 0
        friendsListened = try c.decodeIfPresent(Int.self, forKey: .friendsListened) ?? 0
        friendsFaces = try c.decodeIfPresent([Int].self, forKey: .friendsFaces) ?? []
        tags = (try? c.decodeIfPresent([String].self, forKey: .tags)) ?? []
        icon = (try? c.decodeIfPresent(String.self, forKey: .icon)) ?? ""
        why = (try? c.decodeIfPresent(String.self, forKey: .why)) ?? ""
        related = (try? c.decodeIfPresent(String.self, forKey: .related)) ?? ""
        filler = (try? c.decodeIfPresent(String.self, forKey: .filler)) ?? ""
        // `{}` (a line the server could not read back) decodes with no
        // state and is dropped: the card then shows the title and line.
        let read = (try? c.decodeIfPresent(ScoreCard.self, forKey: .card)) ?? nil
        card = (read?.state.isEmpty ?? true) ? nil : read
        league = (try? c.decodeIfPresent(String.self, forKey: .league)) ?? ""
        cardTitle = (try? c.decodeIfPresent(String.self, forKey: .cardTitle)) ?? ""
        cardAngle = (try? c.decodeIfPresent(String.self, forKey: .cardAngle)) ?? ""
        logos = EpisodeLogo.list(try? c.decodeIfPresent([EpisodeLogo].self, forKey: .logos))
    }

    /// A tile made here rather than decoded: a followed company's price
    /// card played as a tile (`StockQuote.tile`, §720). Everything not
    /// given is a tile's default.
    init(id: String, title: String, query: String, tags: [String]) {
        self.id = id
        self.title = title
        subtitle = ""
        angle = ""
        self.query = query
        thumb = ""
        thumbFacet = ""
        cached = false
        liveLine = ""
        liveStatus = ""
        liveAsOf = 0
        friendsListened = 0
        friendsFaces = []
        self.tags = tags
        icon = ""
        why = ""
        related = ""
        filler = ""
        card = nil
        league = ""
        cardTitle = ""
        cardAngle = ""
    }

    /// The word on the picture (`seedTagText`): the picture's own facet,
    /// else the first tag.
    var tagText: String { thumbFacet.isEmpty ? (tags.first ?? "") : thumbFacet }
}

/// `/api/searches/trending`: the five most searched questions of the last
/// two hours whose episodes are still current (`trending-searches`).
struct TrendingSearch: Decodable, Hashable {
    let query: String
    let title: String
    let minutes: Double
    /// The question as the speller would have sent it, for a chip with no
    /// title (10.1 #4); `query` is still what is asked.
    let spelled: String?

    /// The episode's own title, else the question made a title
    /// (`deriveTitleFromPrompt(spelled || query)`).
    var label: String {
        if !title.isEmpty { return title }
        let words = (spelled ?? "").isEmpty ? query : (spelled ?? query)
        return SearchTitle.from(words)
    }
}

struct TrendingSearches: Decodable { let searches: [TrendingSearch] }

struct Samples: Decodable { let episodes: [Tile] }

/// `/api/progress`: four marks the pipeline records when each step really
/// finishes, never a timer. `known` false means this worker is not making
/// the episode; the screen then walks the steps when the audio arrives.
struct Progress: Decodable {
    let known: Bool
    let cached: Bool
    let steps: ProgressSteps
    /// How long the voice may take once the script is with it (the
    /// server's REMOTE_VOICE_TIMEOUT), for the give-up time (§497).
    let voiceWait: Double?
}

/// The three things the web reads from `/api/health` for the loading
/// screen's note (`genStatusNote`): demo mode (no key, the sample script),
/// zero spend (staging) and a rejected key.
struct ServerHealth: Decodable {
    let mode: String?
    let environment: ServerHealthEnvironment?
    let credentials: ServerHealthCredentials?

    /// The web's three sentences, in its order; "" for a server that writes.
    var loadingNote: String {
        if mode == "demo" && environment?.zeroSpend == true {
            return "Staging: playing the built-in sample script\u{2026}"
        }
        if mode == "demo" { return "Playing the built-in sample script\u{2026}" }
        if credentials?.state == "rejected" { return "The server's API key was rejected\u{2026}" }
        return ""
    }

    /// The web's `env-ribbon`: "Staging" or "Zero spend", then the client
    /// (always named here: this is never `web/live`); "" for any other server.
    func ribbon(client: String) -> String {
        guard environment?.name == "staging" || environment?.zeroSpend == true else { return "" }
        return (environment?.name == "staging" ? "Staging" : "Zero spend") + " \u{00B7} " + client
    }

    /// `body.demo-mode`: the sample script stands in (`mode == "demo"`), or
    /// the key was rejected.
    var demoMode: Bool { mode == "demo" || credentials?.state == "rejected" }
}

struct ServerHealthEnvironment: Decodable {
    let name: String?
    let zeroSpend: Bool?
}

struct ServerHealthCredentials: Decodable {
    let state: String?
}

struct ProgressSteps: Decodable {
    let contextualized: Bool
    let retrieved: Bool
    let verified: Bool
    let written: Bool

    var marks: [Bool] { [contextualized, retrieved, verified, written] }
}

struct OK: Decodable { let ok: Bool }

/// `/api/account`: how this account signs in.
struct AccountInfo: Decodable {
    let identities: [Identity]
    let hasPassword: Bool
    /// Settings' rows: "Signed in as", the first run's name, and the
    /// activation answers (§411) - theirs, shown to them only.
    let email: String?
    /// Hide My Email (§960, D10). nil from an older server.
    let emailPrivateRelay: Bool?
    let phone: String?
    let displayName: String?
    let birthDate: String?
    let gender: String?
    let counted: Bool?
}

struct Identity: Decodable, Hashable {
    let provider: String
    let email: String?
}

// MARK: - The player's side channels

/// What makes an episode an episode: its question, length and the topic it
/// followed up. Every side channel is asked with exactly these.
struct EpisodeKey: Equatable, Hashable {
    var query: String
    var minutes: Double
    var context: String = ""
    /// The reading the listener chose for a name that means two things
    /// (§426), already joined to `query` as "(reading)"; "" when none.
    var reading: String = ""
}

/// The body of a refused `/api/audio` (`http_error`, §426): the server's
/// sentence, who refused (`refused_by`: "quota", "account"), the allowance's
/// verdict, and - with 300 - the readings of a name to choose between.
struct AudioRefusal: Decodable {
    let error: String?
    let detail: String?
    let refusedBy: String?
    let quota: QuotaVerdict?
    let readings: [String]?
    let likeliest: String?
    /// The one reading that is a team they follow (§1032), taken unasked.
    let chosen: String?
}

/// A replay answered with a link to its kept audio (`_linked_audio`,
/// §252, `X-FAM-Audio-Link: 1`): where the Ogg Opus file is, and its true
/// length in samples at `X-Sample-Rate`.
struct AudioLinkBody: Decodable {
    let link: String
    let frames: Int?
}

/// One bank topic's id and tags (`Topic.as_dict`), for Recommended topics.
struct BankTopic: Decodable {
    let id: String
    let tags: [String]?
}

struct BankPage: Decodable { let topics: [BankTopic] }

/// `sharing.landing_payload`: what a shared link plays.
struct SharePayload: Decodable {
    let id: String
    let title: String
    let question: String
    let minutes: Double
    /// The link preview's picture (`image`), for the lock screen.
    let image: String?
    /// Whether the App Store is where the page's other doors go (`has_app`):
    /// "Ask your own question" and "Browse episodes" are drawn only then.
    let hasApp: Bool?
}

/// `quotas.Verdict.as_dict`: the limit screen's words and numbers.
struct QuotaVerdict: Decodable, Equatable {
    let title: String?
    let message: String?
    let limit: Int?
    let used: Int?
    let unlimited: Bool?
    let resetsAt: Double?
}

/// `/api/next`.
struct NextThread: Decodable {
    let thread: String?
    /// The episode's other loose ends (`<<THREADS:>>`, §710): more ways
    /// down, offered under Go Deeper's chip. Absent from older servers.
    let threads: [String]?
    let title: String?
    let titleFinal: Bool?
    let sourcedAt: Double?
    let explicit: Bool?
    /// Who or what the episode's brief said it is about, while its live
    /// track lasts (§696): handed to `/api/follow/suggest`. Never stored,
    /// so a replay has none.
    let subject: String?
}

/// `/api/sources`.
struct Sources: Decodable {
    let items: [SourceItem]
    let retrievers: [String]
    let known: Bool
}

struct SourceItem: Decodable, Hashable {
    let label: String
    let kind: String?
    let tier: String?
    let at: String?
    let title: String?
    let url: String?
}

/// `/api/transcript`.
struct Transcript: Decodable {
    let sentences: [String]
    let done: Bool
    let starts: [Double]?
}

/// `/api/episode/card`.
struct EpisodeCard: Decodable {
    let thumb: String?
    /// The picture is borrowed from the episode's category, not its own
    /// (`fallback`): a later answer may replace it (`askPlayerCard`).
    let fallback: Bool?
    let placed: Bool?
    let searcher: String?
    /// Asked with `shown` (§751): whether the tile's picture is on the
    /// written episode's own branch. Absent when nothing was shown.
    let keeps: Bool?
    /// The episode's team logos (§822), read from the question and the
    /// written title under its own category. Absent from an older server.
    @LenientLogos var logos: [EpisodeLogo]?
}

/// `logos` on a row whose decoding is synthesized (`CatalogEpisode`,
/// `CategoryEpisode`, `EpisodeCard`): anything that is not a list reads as
/// none, so a malformed `logos` never fails the row, its page or its card.
@propertyWrapper
struct LenientLogos: Decodable, Hashable {
    var wrappedValue: [EpisodeLogo]?

    init(wrappedValue: [EpisodeLogo]?) { self.wrappedValue = wrappedValue }

    init(from decoder: Decoder) throws {
        wrappedValue = try? decoder.singleValueContainer().decode([EpisodeLogo].self)
    }
}

extension KeyedDecodingContainer {
    /// A missing or unreadable `logos` is nil, never an error.
    func decode(_ type: LenientLogos.Type, forKey key: Key) throws -> LenientLogos {
        (try? decodeIfPresent(type, forKey: key)) ?? LenientLogos(wrappedValue: nil)
    }
}

/// One team logo an episode wears (§821, `episode_logos.for_response`):
/// `/api/logo/<league>/<key>.png?v=<crc>`, approved files only. At most two,
/// the server's decision - a game is a pair or nothing.
struct EpisodeLogo: Decodable, Hashable {
    let team: String
    let league: String
    let url: String

    enum CodingKeys: String, CodingKey { case team, league, url }

    /// Never throws: a null or a non-object in the list decodes with no
    /// address and is dropped by `list`, so it never fails a page.
    init(from decoder: Decoder) throws {
        let c = try? decoder.container(keyedBy: CodingKeys.self)
        team = (try? c?.decodeIfPresent(String.self, forKey: .team)) ?? ""
        league = (try? c?.decodeIfPresent(String.self, forKey: .league)) ?? ""
        url = (try? c?.decodeIfPresent(String.self, forKey: .url)) ?? ""
    }

    /// A picture load that was cancelled (a row scrolled away) rather than
    /// refused: never a reason to hide the logos.
    static func cancelled(_ error: Error) -> Bool {
        if error is CancellationError { return true }
        return (error as? URLError)?.code == .cancelled
    }

    /// Those with an address, two at most (`teamLogosHTML`).
    static func list(_ got: [EpisodeLogo]?) -> [EpisodeLogo] {
        Array((got ?? []).filter { !$0.url.isEmpty }.prefix(2))
    }

    /// `teamLogosLabel`: "Philadelphia Eagles and Dallas Cowboys logos".
    static func label(_ list: [EpisodeLogo]) -> String {
        let names = list.map(\.team).filter { !$0.isEmpty }
        guard !names.isEmpty else { return "" }
        return names.joined(separator: " and ") + (names.count > 1 ? " logos" : " logo")
    }

    /// `teamLogoSrc`: the server's `/api/logo/` asked at the small size;
    /// any other address as it is.
    static func small(_ url: String) -> String {
        guard url.hasPrefix("/api/logo/") else { return url }
        return url + (url.contains("?") ? "&" : "?") + "size=small"
    }
}

struct NextUpPage: Decodable { let topics: [Tile] }

struct SavedState: Decodable { let saved: Bool }

/// `POST /api/share`: the link, and per-target wording.
struct SharedLink: Decodable {
    let url: String
    /// Keyed as the server keys them (`instagram_story`, `snapchat_story`),
    /// whatever the decoder's key strategy did to a dictionary's keys.
    let targets: [String: ShareTarget]?
    /// The story card (`/api/share/card?share=`), absolute where the server
    /// knows its own address, else a path on it.
    let card: String?
    /// The player card a FAM link makes in Messages, for a story (11.12
    /// notes): alone as a PNG sticker (`/api/share/<id>/sticker.png`) and
    /// centred on a 9:16 JPEG (`story.jpg`). Absent from an older server,
    /// which keeps `card`.
    let storySticker: String?
    let storyImage: String?
    /// The link's own picture (`/api/share/<id>/preview.jpg`), handed to
    /// Messages and Mail with the link as a rich link (§601). Absent from
    /// an older server: the link then goes bare and Messages reads the page.
    let preview: String?
    /// False when the server has no public address: the link only works
    /// on its own network.
    let `public`: Bool?

    enum CodingKeys: String, CodingKey { case url, targets, card, storySticker, storyImage, preview, `public` }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        url = try c.decode(String.self, forKey: .url)
        targets = ShareTarget.serverKeyed(try c.decodeIfPresent([String: ShareTarget].self, forKey: .targets))
        card = try c.decodeIfPresent(String.self, forKey: .card)
        storySticker = try c.decodeIfPresent(String.self, forKey: .storySticker)
        storyImage = try c.decodeIfPresent(String.self, forKey: .storyImage)
        preview = try c.decodeIfPresent(String.self, forKey: .preview)
        `public` = try c.decodeIfPresent(Bool.self, forKey: .`public`)
    }
}

/// One destination (`sharing._rendered`): its label, the words, and where
/// to send them - `destination` empty when the platform takes an image or
/// the server has no public address.
struct ShareTarget: Decodable {
    let text: String?
    let label: String?
    let kind: String?
    let needsImage: Bool?
    let subject: String?
    let destination: String?
    /// Instagram's or Snapchat's own hand-off (`sharing.story_handoffs`),
    /// on a story destination when the server has the platform's id; nil
    /// keeps iOS's share sheet.
    let handoff: StoryHandoff?

    /// The targets keyed as the server sends them. `.convertFromSnakeCase`
    /// may turn a dictionary's `instagram_story` into `instagramStory`
    /// (Foundation's behaviour has differed between releases), which
    /// `ShareTargetRows.order`, its glyphs and the story hand-off would miss:
    /// every key goes back to snake_case, so it holds either way.
    /// Any dictionary keyed by server ids is put back the same way
    /// (`SurveyQuestion.detail`, `Catalogue.tagParent` / `tagLabels`).
    static func serverKeyed<Value>(_ targets: [String: Value]?) -> [String: Value]? {
        guard let targets else { return nil }
        var out: [String: Value] = [:]
        for (key, value) in targets { out[snakeKey(key)] = value }
        return out
    }

    /// `instagramStory` -> `instagram_story`; `instagram_story`, `sms` as they are.
    static func snakeKey(_ key: String) -> String {
        var out = ""
        for ch in key {
            if ch.isUppercase {
                if !out.isEmpty { out.append("_") }
                out.append(contentsOf: ch.lowercased())
            } else {
                out.append(ch)
            }
        }
        return out
    }
}

/// A story destination's native hand-off: the card goes on the pasteboard
/// under the platform's keys and `url` opens its app (`StoryHandoff.swift`).
struct StoryHandoff: Decodable {
    let platform: String
    let url: String
    /// Instagram: the Facebook App ID (already in `url`).
    let appId: String?
    /// Snapchat: the Snap Kit client id.
    let clientId: String?
}

/// An answer whose body nothing reads.
struct Ignored: Decodable {}

/// A first load that failed asks again by itself (§782: the owner's
/// recording - Playlists on "could not load", yourFAM blank, until the app
/// was closed and opened again): up to three more times, after 2 s, 5 s
/// and 10 s. Only for a screen with nothing drawn yet - a refresh over
/// what is drawn is asked once, as before. It stops when the task is
/// cancelled, and never re-asks an answer that says who may not come in.
@MainActor
enum FirstLoad {
    /// Seconds waited before each further ask.
    static let waits: [UInt64] = [2, 5, 10]

    static func read<T>(retrying: Bool = true, _ ask: () async throws -> T) async throws -> T {
        var tried = 0
        while true {
            do {
                return try await ask()
            } catch FAMError.signedOut(let words) {
                throw FAMError.signedOut(words)
            } catch FAMError.waitlisted(let words) {
                throw FAMError.waitlisted(words)
            } catch FAMError.consentRequired {
                throw FAMError.consentRequired
            } catch {
                guard retrying, tried < waits.count, !Task.isCancelled else { throw error }
                try await Task.sleep(nanoseconds: waits[tried] * 1_000_000_000)
                tried += 1
            }
        }
    }
}

/// `/api/surveys/offer` (`surveys.definition`): the survey to show, or null.
struct SurveyOffer: Decodable {
    let survey: Survey?
}

/// One survey as the client draws it (`surveys.SURVEYS`).
struct Survey: Decodable, Identifiable, Equatable {
    let id: String
    let title: String
    let intro: String
    let questions: [SurveyQuestion]
}

/// A question: `single`, `multi`, `scale` (1-10) or `text`.
struct SurveyQuestion: Decodable, Identifiable, Equatable {
    let id: String
    let kind: String
    let text: String
    let options: [SurveyOption]?
    /// Shown only when another question's answer is one of these.
    let showIf: SurveyShowIf?
    /// An option whose own box asks a question ("name" -> "Which name?").
    /// Keyed by option id exactly as the server sends it
    /// (`ShareTarget.serverKeyed`), so an id with an underscore still matches.
    let detail: [String: String]?
    /// An "Other" chip with a box.
    let other: Bool?
    let min: Int?
    let max: Int?
    let low: String?
    let high: String?
    let placeholder: String?

    enum CodingKeys: String, CodingKey {
        case id, kind, text, options, showIf, detail, other, min, max, low, high, placeholder
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        kind = try c.decode(String.self, forKey: .kind)
        text = try c.decode(String.self, forKey: .text)
        options = try c.decodeIfPresent([SurveyOption].self, forKey: .options)
        showIf = try c.decodeIfPresent(SurveyShowIf.self, forKey: .showIf)
        detail = ShareTarget.serverKeyed(try c.decodeIfPresent([String: String].self, forKey: .detail))
        other = try c.decodeIfPresent(Bool.self, forKey: .other)
        min = try c.decodeIfPresent(Int.self, forKey: .min)
        max = try c.decodeIfPresent(Int.self, forKey: .max)
        low = try c.decodeIfPresent(String.self, forKey: .low)
        high = try c.decodeIfPresent(String.self, forKey: .high)
        placeholder = try c.decodeIfPresent(String.self, forKey: .placeholder)
    }
}

struct SurveyOption: Decodable, Identifiable, Equatable {
    let id: String
    let label: String
}

struct SurveyShowIf: Decodable, Equatable {
    let question: String
    let `in`: [String]
}


enum FAMError: LocalizedError, Equatable {
    case waitlisted(String)
    case consentRequired
    case signedOut(String)
    case refused(status: Int, message: String)
    case unreadable

    var errorDescription: String? {
        switch self {
        case .waitlisted(let text):
            return text.isEmpty ? "FAM is open to members only while the waitlist is running." : text
        case .consentRequired:
            return "FAM needs your yes before your question goes to the AI."
        case .signedOut(let text):
            return text.isEmpty ? "Sign in to keep going." : text
        case let .refused(status, message):
            return message.isEmpty ? "The server answered \(status)." : message
        case .unreadable:
            return "The server's answer could not be read."
        }
    }
}

// MARK: - searchFAM: the speller, attachments (`autocorrect-at-send`, `op-attachments`)

extension FAMAPI {
    /// FAM's own speller behind the keyboard (`/api/spell`, §142): `nil` for
    /// every word it is not sure about. No account needed.
    func spell(_ words: [String], first: [Bool]) async throws -> SpellAnswer {
        try await send("POST", "api/v1/spell", body: ["words": Array(words.prefix(40)),
                                                     "first": Array(first.prefix(40))],
                       as: SpellAnswer.self)
    }

    /// Extract a document, photo or link once, when it is added (never on
    /// the generation path). `data` is the file's base64; a link sends `url`.
    func attach(kind: String, name: String, data: String = "", url: String = "") async throws -> AttachedFile {
        var body: [String: Any] = ["kind": kind, "name": String(name.prefix(300))]
        if !data.isEmpty { body["data"] = data }
        if !url.isEmpty { body["url"] = String(url.prefix(2000)) }
        return try await send("POST", "api/v1/attach", body: body, as: AttachedFile.self)
    }

    /// × on a chip: fire and forget (the server expires it anyway).
    func detach(_ id: String) async {
        _ = try? await sendQuery("DELETE", "api/v1/attach", [URLQueryItem(name: "id", value: id)],
                                 as: OK.self)
    }
}

/// `POST /api/spell`: one correction per word asked, `nil` to leave it.
struct SpellAnswer: Decodable {
    let corrections: [String?]
    let available: Bool?
}

/// `POST /api/attach` (`Attachment.as_dict`): never the payload.
struct AttachedFile: Decodable {
    let id: String
    let kind: String
    let name: String
    let chars: Int?
    let url: String?
    let preview: String?
}

// MARK: - Keychain

/// The session token, kept where iOS keeps passwords. A cookie jar is cleared
/// under conditions the app does not control; the Keychain is not.
enum Keychain {
    private static let service = "net.familiarize.fam"

    static func read(_ key: String) -> String? {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: key,
            kSecReturnData as String: true,
            kSecMatchLimit as String: kSecMatchLimitOne,
        ]
        var found: AnyObject?
        guard SecItemCopyMatching(query as CFDictionary, &found) == errSecSuccess,
              let data = found as? Data else { return nil }
        return String(data: data, encoding: .utf8)
    }

    static func write(_ key: String, _ value: String) {
        delete(key)
        let item: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: key,
            kSecValueData as String: Data(value.utf8),
            // Readable while the phone is locked, so a locked phone that is
            // playing can still ask for the next episode.
            kSecAttrAccessible as String: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly,
        ]
        SecItemAdd(item as CFDictionary, nil)
    }

    static func delete(_ key: String) {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: key,
        ]
        SecItemDelete(query as CFDictionary)
    }
}

// MARK: - myFAM: mixes (`/api/mixes`, `mixes.py`)
//
// The listener sees this surface as "myFAM"; code and routes keep the old
// name, DailyFAM mixes (`names-swapped`). A mix is topic ids, never audio
// (`op-dailyfam-mixes`); its episodes are written each morning.

extension FAMAPI {
    /// Your mixes, joined ones included (`joint=1`; without it they are left out).
    func mixes() async throws -> [Mix] {
        try await get("api/v1/mixes", [URLQueryItem(name: "joint", value: "1")], as: MixesPage.self).mixes
    }

    /// Made by naming it, empty, public unless said otherwise (`mix-made-by-naming`).
    func createMix(name: String, topics: [Any] = [], cover: String = "") async throws -> Mix {
        var body: [String: Any] = ["name": name, "topic_ids": topics]
        if !cover.isEmpty { body["cover"] = cover }
        return try await send("POST", "api/v1/mixes", body: body, as: Mix.self)
    }

    /// Any of name, public, cover, listen_at/listen_tz, add, remove, topic_ids.
    func updateMix(_ id: String, _ body: [String: Any]) async throws -> Mix {
        try await send("PATCH", "api/v1/mixes/" + id, body: body, as: Mix.self)
    }

    func deleteMix(_ id: String) async throws {
        _ = try await send("DELETE", "api/v1/mixes/" + id, as: Ignored.self)
    }

    /// Which of this listener's mixes this morning's edition wrote and
    /// nobody has played since, and the edition it is (§550, the dot on the
    /// myFAM tab). A guest gets an empty answer, never a 401.
    func freshMixes() async throws -> FreshMixes {
        try await get("api/v1/mixes/fresh", [], as: FreshMixes.self)
    }

    /// Opened or played: keeps the mix out of dormancy (`mix-dormancy`).
    func noteMixOpen(_ id: String, played: Bool) async {
        _ = try? await send("POST", "api/v1/mixes/\(id)/open", body: ["played": played], as: Ignored.self)
    }

    func recommendedTopics() async throws -> RecommendedTopics {
        try await get("api/v1/mixes/recommended", [], as: RecommendedTopics.self)
    }

    /// The subjects a mix can follow (`/api/preferences` → catalogue).
    func catalogue() async throws -> Catalogue {
        try await get("api/v1/preferences", [], as: Catalogue.self)
    }

    func inviteToMix(_ id: String) async throws -> MixInvite {
        try await send("POST", "api/v1/mixes/\(id)/invite", as: MixInvite.self)
    }

    /// "Make it yours alone": the invite link stops working, members go.
    func stopJointMix(_ id: String) async throws -> Mix {
        try await send("DELETE", "api/v1/mixes/\(id)/invite", as: Mix.self)
    }

    func joinMix(token: String) async throws -> Mix {
        try await send("POST", "api/v1/mixes/join", body: ["token": token], as: Mix.self)
    }

    /// The shared bank with each topic's tags (`/api/topics?ranked=1`):
    /// an older bank episode in a mix ranks Recommended topics by its tags
    /// (`itemTags`, `bankById`), as the web's `topicBank` does.
    func topicBank() async throws -> [BankTopic] {
        try await get("api/v1/topics", [URLQueryItem(name: "ranked", value: "1")], as: BankPage.self).topics
    }

    /// One share, for a universal link to `/s/<id>` (decision 5): the same
    /// payload the landing page is drawn from (`/api/share/{id}`).
    func sharedEpisode(_ id: String) async throws -> SharePayload {
        try await get("api/v1/share/" + id, [], as: SharePayload.self)
    }

    /// Somebody looked at a shared episode (the landing page's open count).
    func shareOpened(_ id: String) async {
        _ = try? await send("POST", "api/v1/share/\(id)/open", as: Ignored.self)
    }

    func leaveMix(_ id: String) async throws {
        _ = try await send("POST", "api/v1/mixes/\(id)/leave", as: Ignored.self)
    }

    func publicMixes(_ words: String) async throws -> [Mix] {
        try await get("api/v1/mixes/public", [URLQueryItem(name: "q", value: words)], as: MixesPage.self).mixes
    }

    func publicMix(_ id: String) async throws -> Mix {
        try await get("api/v1/mixes/public/" + id, [], as: Mix.self)
    }

    /// (+) on somebody else's public mix: a private copy, not a link.
    func addPublicMix(_ id: String) async throws -> Mix {
        try await send("POST", "api/v1/mixes/\(id)/add", as: Mix.self)
    }

    func removePublicMix(_ id: String) async throws {
        _ = try await send("DELETE", "api/v1/mixes/\(id)/add", as: Ignored.self)
    }

    func shareMix(_ id: String) async throws -> MixShare {
        try await send("POST", "api/v1/mixes/\(id)/share", as: MixShare.self)
    }

    func pushStatus() async throws -> PushStatus {
        try await get("api/v1/push", [], as: PushStatus.self)
    }

    /// Changes what this listener is told and when (§562, `savePushPrefs`):
    /// any of `daily`, `daily_at` ("HH:MM", or "" for the learned time),
    /// `breaking`, `finals`, and `tz`. Answers with the choices as kept.
    func savePushPrefs(_ changes: [String: Any]) async throws -> PushPrefsAnswer {
        try await send("POST", "api/v1/push/prefs", body: changes, as: PushPrefsAnswer.self)
    }

    /// Your own profile (`/api/profile`): the name, handle and picture a
    /// solo mix's people line shows, and the interests the local
    /// recommendation order starts from (`profileNow`).
    func profile() async throws -> ProfileSummary {
        try await get("api/v1/profile", [], as: ProfileSummary.self)
    }

    /// One interest's episodes (`/api/interest`, the Topic screen behind
    /// every interest chip): `latest` or `friends`, a page at `offset`.
    /// Generates nothing.
    func interest(id: String, label: String, filter: String, offset: Int) async throws -> InterestPage {
        try await get("api/v1/interest", [URLQueryItem(name: "id", value: id),
                                          URLQueryItem(name: "label", value: label),
                                          URLQueryItem(name: "filter", value: filter),
                                          URLQueryItem(name: "offset", value: String(offset))],
                      as: InterestPage.self)
    }

    /// A story card's SVG (`sharing.story_card`), from the address the share
    /// answer gave. The session goes only to this server, never elsewhere.
    func storyCardSVG(_ card: String) async throws -> String {
        guard let url = URL(string: card, relativeTo: base)?.absoluteURL else { throw FAMError.unreadable }
        var req = URLRequest(url: url)
        req.httpMethod = "GET"
        req.setValue(Self.client, forHTTPHeaderField: "X-FAM-Client")
        req.setValue(Self.listenerZone, forHTTPHeaderField: "X-FAM-TZ")
        if url.host == base.host, let token {
            req.setValue("Bearer " + token, forHTTPHeaderField: "Authorization")
        }
        let (data, response) = try await readPaced(req)
        try Self.check(response, data)
        guard let text = String(data: data, encoding: .utf8), text.contains("<svg") else {
            throw FAMError.unreadable
        }
        return text
    }

    /// A share's drawn picture (`/api/share/<id>/sticker.png`, `story.jpg`),
    /// from the address the share answer gave; only to this server.
    func shareImage(_ address: String) async throws -> Data {
        guard let url = URL(string: address, relativeTo: base)?.absoluteURL else { throw FAMError.unreadable }
        var req = URLRequest(url: url)
        req.httpMethod = "GET"
        req.setValue(Self.client, forHTTPHeaderField: "X-FAM-Client")
        if url.host == base.host, let token {
            req.setValue("Bearer " + token, forHTTPHeaderField: "Authorization")
        }
        let (data, response) = try await readPaced(req)
        try Self.check(response, data)
        // A PNG or a JPEG, not a page of words.
        let head = [UInt8](data.prefix(2))
        guard head == [0x89, 0x50] || head == [0xFF, 0xD8] else { throw FAMError.unreadable }
        return data
    }

    /// What an episode is about, as a mix topic (`/api/episode/topic`).
    func episodeTopic(query: String, title: String) async throws -> EpisodeTopic {
        try await get("api/v1/episode/topic", [URLQueryItem(name: "q", value: query),
                                                URLQueryItem(name: "title", value: title)],
                      as: EpisodeTopic.self)
    }
}

struct MixesPage: Decodable {
    let mixes: [Mix]
}

/// `GET /api/mixes/fresh` (§550): the mixes new this morning and the
/// edition's id. Lenient: anything missing is no dot.
struct FreshMixes: Decodable {
    let fresh: [String]
    let edition: String

    enum CodingKeys: String, CodingKey {
        case fresh, edition
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        fresh = (try? c.decode([String].self, forKey: .fresh)) ?? []
        edition = (try? c.decode(String.self, forKey: .edition)) ?? ""
    }
}

/// The parts of `/api/profile` myFAM reads. Lenient: everything optional.
struct ProfileSummary: Decodable {
    let name: String?
    let handle: String?
    let avatar: String?
    /// The interests pills (`profile_interests`): a subject (`kind`
    /// "topic") or a facet.
    let interestsShown: [ProfileInterest]?
    /// Every interest they chose, up to twelve (§1053); absent from an
    /// older server.
    let interestsChosen: [ProfileInterest]?
    /// Your own vibes, newest first (a chat's (+) offers them).
    let echoes: [ProfileEcho]?
}

struct ProfileInterest: Decodable {
    let id: String
    let label: String?
    let kind: String?
    /// A league's mark or a team's approved logo (§830); absent otherwise.
    var logo: String? = nil
}

/// A mix as its owner, a member or a stranger sees it (`_mix_out`,
/// `public_dict`, `_public_mix`). Lenient: a field one view leaves out
/// decodes to its empty value.
struct Mix: Decodable, Identifiable, Equatable {
    let id: String
    let name: String
    let items: [MixItem]
    let `public`: Bool
    let cover: String
    let sourceId: String
    /// "HH:MM", or "" - the owner's view only (`mix-listen-time`).
    let listenAt: String
    /// "owner" or "member".
    let role: String
    let joint: Bool
    let people: [MixPerson]
    /// A copy's original owner.
    let from: MixOwner?
    /// Somebody else's public mix: who made it, whether it is yours,
    /// whether you have added it.
    let owner: MixOwner?
    let mine: Bool
    let added: Bool
    /// What changed since this listener last heard the mix (§545, R5 on
    /// the card): nil when nothing did, or from a server before §545.
    let signal: MixSignal?
    /// Today's order (§616, `_mix_today`): item ids, best stories first,
    /// a new order every day. What Play plays; `items` stays the owner's
    /// order. Empty from an older server.
    let todayOrder: [String]
    /// Up to four pictures in today's order: the default cover of a mix
    /// with no photo of its own ("a thumbnail can be the default").
    let thumbs: [String]
    /// The item the card previews: today's episode title, else a story's.
    let headline: MixHeadline?
    /// The stack on the card's cover (option A, §616): today's first three
    /// stories with a picture, best first.
    let coverTiles: [MixCoverTile]
    /// dailyFAM's four (§998): 1 to 4, or 0; nil when the answer does not
    /// say (one playlist saved, an older server).
    var top: Int?
    let createdAt: Double

    var isOwner: Bool { role != "member" }

    /// What the mix's picture is: its own cover, else today's lead
    /// picture (`coverOf`), else "" and the folder is drawn.
    var shownCover: String { !cover.isEmpty ? cover : (thumbs.first ?? "") }

    /// The items in today's order (`todayOrder`): the server's ids first,
    /// then anything it did not name in the owner's order; the owner's
    /// order alone from an older server.
    var playOrder: [Int] {
        // A watched topic with nothing new is not played (§706, `todayOrder`).
        var left = items.indices.filter { !items[$0].quiet }
        var out: [Int] = []
        for id in todayOrder {
            if let at = left.firstIndex(where: { items[$0].id == id }) {
                out.append(left.remove(at: at))
            }
        }
        return out + left
    }

    /// The items that can be played today (`playable` on the web).
    var playableCount: Int { items.filter { !$0.quiet }.count }
    /// Topics, and none with anything new (§716).
    var allQuiet: Bool { playableCount == 0 && items.contains { $0.quiet } }

    enum CodingKeys: String, CodingKey {
        case id, name, items, `public`, cover, sourceId, listenAt, role, joint, people, from, owner, mine, added
        case signal, todayOrder, thumbs, headline, coverTiles, top, createdAt
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        top = try? c.decode(Int.self, forKey: .top)
        createdAt = (try? c.decode(Double.self, forKey: .createdAt)) ?? 0
        name = (try? c.decode(String.self, forKey: .name)) ?? ""
        items = (try? c.decode([MixItem].self, forKey: .items)) ?? []
        `public` = (try? c.decode(Bool.self, forKey: .`public`)) ?? false
        cover = (try? c.decode(String.self, forKey: .cover)) ?? ""
        sourceId = (try? c.decode(String.self, forKey: .sourceId)) ?? ""
        listenAt = (try? c.decode(String.self, forKey: .listenAt)) ?? ""
        role = (try? c.decode(String.self, forKey: .role)) ?? "owner"
        joint = (try? c.decode(Bool.self, forKey: .joint)) ?? false
        people = (try? c.decode([MixPerson].self, forKey: .people)) ?? []
        from = try? c.decode(MixOwner.self, forKey: .from)
        owner = try? c.decode(MixOwner.self, forKey: .owner)
        mine = (try? c.decode(Bool.self, forKey: .mine)) ?? false
        added = (try? c.decode(Bool.self, forKey: .added)) ?? false
        signal = try? c.decode(MixSignal.self, forKey: .signal)
        todayOrder = (try? c.decode([String].self, forKey: .todayOrder)) ?? []
        thumbs = (try? c.decode([String].self, forKey: .thumbs)) ?? []
        headline = try? c.decode(MixHeadline.self, forKey: .headline)
        coverTiles = (try? c.decode([MixCoverTile].self, forKey: .coverTiles)) ?? []
    }
}

/// One tile of the stack on a mix card's cover (`cover_tiles`): its
/// picture, its topic and whether today's episode is written.
struct MixCoverTile: Decodable, Equatable {
    let picture: String
    let label: String
    let ready: Bool

    enum CodingKeys: String, CodingKey { case picture, label, ready }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        picture = (try? c.decode(String.self, forKey: .picture)) ?? ""
        label = (try? c.decode(String.self, forKey: .label)) ?? ""
        ready = (try? c.decode(Bool.self, forKey: .ready)) ?? false
    }
}

/// The headline a mix card previews (§616, `_mix_today`): which item, its
/// topic, today's episode title or the story's headline, and why it leads
/// ("update", "trending", "covered" or "").
struct MixHeadline: Decodable, Equatable {
    let itemId: String
    let topic: String
    let title: String
    let why: String
    let picture: String

    enum CodingKeys: String, CodingKey { case itemId, topic, title, why, picture }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        itemId = (try? c.decode(String.self, forKey: .itemId)) ?? ""
        topic = (try? c.decode(String.self, forKey: .topic)) ?? ""
        title = (try? c.decode(String.self, forKey: .title)) ?? ""
        why = (try? c.decode(String.self, forKey: .why)) ?? ""
        picture = (try? c.decode(String.self, forKey: .picture)) ?? ""
    }
}

/// One topic in a mix (`MixItem.as_dict`): a followed subject (`f:nfl`,
/// `f:nfl~Eagles`), a typed one (`q:...`) or an old bank id.
struct MixItem: Decodable, Identifiable, Equatable {
    let id: String
    let title: String
    let query: String
    let custom: Bool
    let subtitle: String
    /// "{date}" is filled with today's date (`mixes.daily_prompt`).
    let dailyPrompt: String
    /// Already dated for today's edition; wins when both are sent (§143).
    let prompt: String
    let minutes: Double
    let follow: Bool
    /// An index into the mix's `people` (joint mixes).
    let addedBy: Int?
    /// The subject's catalogue icon (`catIcon`), drawn when no picture is
    /// approved; "leaf" falls back to the news icon, as on the web.
    let icon: String
    /// The picture the player would draw for this item (§545,
    /// `_mix_pictures`): an `/api/...` path, or "" for none.
    let picture: String
    /// Trending / Major update since this listener last heard it (§545).
    let signal: MixSignal?
    /// Q5's two bubbles: what was last heard, and what is true today.
    let since: MixSince?
    /// Today's episode's own title once the edition has written it (§570,
    /// `_mix_episode_titles`); "" until then, and from an older server.
    /// `title` stays the topic's name: a whole-list write sends it back.
    let episodeTitle: String
    /// Today's episode's one line (§691, `episode_hook`): its stored
    /// summary, "" when there is none or from an older server.
    let episodeHook: String
    /// Heard today by this listener (§691, `heard_today`): the playlist's
    /// page draws it as one quiet line with a tick.
    let heardToday: Bool
    /// A watched topic with nothing new today (§706, §716): not played,
    /// not counted, drawn as "Nothing new since …". `quietSince` is when it
    /// last had news (epoch seconds), 0 when it never has. Both off from an
    /// older server.
    let quiet: Bool
    let quietSince: Double

    enum CodingKeys: String, CodingKey {
        case id, title, query, custom, subtitle, dailyPrompt, prompt, minutes, follow, addedBy
        case icon, picture, signal, since, episodeTitle, episodeHook, heardToday, quiet, quietSince
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = try c.decode(String.self, forKey: .id)
        title = (try? c.decode(String.self, forKey: .title)) ?? ""
        query = (try? c.decode(String.self, forKey: .query)) ?? ""
        custom = (try? c.decode(Bool.self, forKey: .custom)) ?? false
        subtitle = (try? c.decode(String.self, forKey: .subtitle)) ?? ""
        dailyPrompt = (try? c.decode(String.self, forKey: .dailyPrompt)) ?? ""
        prompt = (try? c.decode(String.self, forKey: .prompt)) ?? ""
        minutes = (try? c.decode(Double.self, forKey: .minutes)) ?? FAMAPI.browseMinutes
        follow = (try? c.decode(Bool.self, forKey: .follow)) ?? false
        addedBy = try? c.decode(Int.self, forKey: .addedBy)
        icon = (try? c.decode(String.self, forKey: .icon)) ?? "leaf"
        picture = (try? c.decode(String.self, forKey: .picture)) ?? ""
        signal = try? c.decode(MixSignal.self, forKey: .signal)
        since = try? c.decode(MixSince.self, forKey: .since)
        episodeTitle = (try? c.decode(String.self, forKey: .episodeTitle)) ?? ""
        episodeHook = (try? c.decode(String.self, forKey: .episodeHook)) ?? ""
        heardToday = (try? c.decode(Bool.self, forKey: .heardToday)) ?? false
        quiet = (try? c.decode(Bool.self, forKey: .quiet)) ?? false
        quietSince = (try? c.decode(Double.self, forKey: .quietSince)) ?? 0
    }

    /// `quietLine`: "Nothing new since Tuesday" - calendar days on the
    /// phone's clock, a date past six days, "yet" when it never had news.
    var quietLine: String {
        guard quietSince > 0 else { return "Nothing new yet" }
        let cal = Calendar.current
        let then = Date(timeIntervalSince1970: quietSince)
        let days = cal.dateComponents([.day], from: cal.startOfDay(for: then),
                                      to: cal.startOfDay(for: Date())).day ?? 0
        if days < 1 { return "Nothing new since earlier today" }
        if days == 1 { return "Nothing new since yesterday" }
        let f = DateFormatter()
        f.locale = Locale.current
        f.setLocalizedDateFormatFromTemplate(days <= 6 ? "EEEE" : "MMMd")
        return "Nothing new since " + f.string(from: then)
    }

    /// What a row and the player call it (§570): today's episode by its
    /// own title, else the topic.
    var shownTitle: String { episodeTitle.isEmpty ? title : episodeTitle }

    /// What the server is asked to keep for this entry in a whole-list
    /// write: the id, or a typed topic's words and title (so it is never
    /// renamed).
    var entry: Any { custom ? ["query": query, "title": title] as [String: Any] : id }
}

/// What changed in a mix since this listener last heard it (§545,
/// `signals.Found.card`): on the mix, the strongest of its items' (R5) with
/// the topic and the story's picture; on an item, its kind, label and
/// headline. Lenient: a field one place leaves out decodes to "".
struct MixSignal: Decodable, Equatable {
    /// "trending" or "update".
    let kind: String
    /// "Trending" or "Major update", as the server words it.
    let label: String
    let itemId: String
    let topic: String
    let headline: String
    /// The story's picture (the player's own picker), or "".
    let picture: String

    /// Anything but "update" is drawn as Trending (`mixSignalCardHTML`).
    var isUpdate: Bool { kind == "update" }

    enum CodingKeys: String, CodingKey {
        case kind, label, itemId, topic, headline, picture
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        kind = (try? c.decode(String.self, forKey: .kind)) ?? ""
        label = (try? c.decode(String.self, forKey: .label)) ?? ""
        itemId = (try? c.decode(String.self, forKey: .itemId)) ?? ""
        topic = (try? c.decode(String.self, forKey: .topic)) ?? ""
        headline = (try? c.decode(String.self, forKey: .headline)) ?? ""
        picture = (try? c.decode(String.self, forKey: .picture)) ?? ""
    }
}

/// Q5's bubbles (`signals.bubbles`): `then` is nil when the listener has
/// never heard this topic - one bubble, never an invented "before".
struct MixSince: Decodable, Equatable {
    let then: MixSinceSide?
    let now: MixSinceSide?

    enum CodingKeys: String, CodingKey {
        case then, now
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        then = try? c.decode(MixSinceSide.self, forKey: .then)
        now = try? c.decode(MixSinceSide.self, forKey: .now)
    }
}

/// One bubble: the day it was heard ("Mon"; "" for today's) and its title.
struct MixSinceSide: Decodable, Equatable {
    let day: String
    let title: String

    enum CodingKeys: String, CodingKey {
        case day, title
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        day = (try? c.decode(String.self, forKey: .day)) ?? ""
        title = (try? c.decode(String.self, forKey: .title)) ?? ""
    }
}

struct MixPerson: Decodable, Equatable, Hashable {
    let name: String?
    let handle: String?
    let avatar: String?
    let owner: Bool?
    let you: Bool?
}

struct MixOwner: Decodable, Equatable {
    let name: String?
    let handle: String?

    /// `@handle`, else the name, else "another listener" (`ownerLabel`).
    var label: String {
        if let handle, !handle.isEmpty { return "@" + handle }
        if let name, !name.isEmpty { return name }
        return "another listener"
    }
}

struct RecommendedTopics: Decodable {
    /// `f:<id>` in the order to offer them.
    let order: [String]
    let personalised: Bool
}

struct Catalogue: Decodable {
    let catalogue: [Subject]
    /// Keyed by tag exactly as the server sends them (`ShareTarget.serverKeyed`):
    /// a tag such as `college_football` must not come back `collegeFootball`.
    let tagParent: [String: String]?
    let tagLabels: [String: String]?

    enum CodingKeys: String, CodingKey { case catalogue, tagParent, tagLabels }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        catalogue = try c.decode([Subject].self, forKey: .catalogue)
        tagParent = ShareTarget.serverKeyed(try c.decodeIfPresent([String: String].self, forKey: .tagParent))
        tagLabels = ShareTarget.serverKeyed(try c.decodeIfPresent([String: String].self, forKey: .tagLabels))
    }
}

/// A subject a mix can follow; `focus_picks` are the teams and companies
/// inside it ("eagles" finds NFL · Eagles).
struct Subject: Decodable, Identifiable, Hashable {
    let id: String
    let label: String
    let icon: String?
    let tags: [String]?
    let focusPicks: [String]?
}

struct MixInvite: Decodable {
    let url: String
    let name: String
}

struct MixShare: Decodable {
    let url: String
    let `public`: Bool
    /// Keyed as the server keys them (`ShareTarget.serverKeyed`).
    let targets: [String: ShareTarget]?
    /// The mix's story card (`/api/mixes/{id}/card`).
    let card: String?
    /// False for everyone but an admin (§752): a playlist goes outside FAM
    /// from an admin only, so the sheet keeps its people and loses every
    /// destination. Absent (an older server) is true, as the web's
    /// `d.external !== false`.
    let external: Bool
    /// What a message inside FAM carries (§752): the words with the link,
    /// sent to every sheet, admin or not.
    let message: String?
    /// The playlist's link card for a story (§768): the whole 9:16 picture
    /// and the card alone as a sticker. Absent from an older server, which
    /// keeps `card`.
    let storyImage: String?
    let storySticker: String?

    enum CodingKeys: String, CodingKey { case url, `public`, targets, card, external, message, storyImage, storySticker }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        url = try c.decode(String.self, forKey: .url)
        `public` = try c.decode(Bool.self, forKey: .`public`)
        targets = ShareTarget.serverKeyed(try c.decodeIfPresent([String: ShareTarget].self, forKey: .targets))
        card = try c.decodeIfPresent(String.self, forKey: .card)
        external = (try? c.decodeIfPresent(Bool.self, forKey: .external)) ?? true
        message = try? c.decodeIfPresent(String.self, forKey: .message)
        storyImage = (try? c.decodeIfPresent(String.self, forKey: .storyImage)) ?? nil
        storySticker = (try? c.decodeIfPresent(String.self, forKey: .storySticker)) ?? nil
    }
}

struct PushStatus: Decodable {
    let available: Bool
    let reason: String?
    let subscribed: Bool?
    /// The listener's notification choices (§562), for an account only;
    /// nil from a server before them.
    let prefs: PushPrefs?
}

/// `prefs` on `/api/push` and `/api/push/prefs` (`app._push_choices`): the
/// three switches, the chosen time ("" = learned), and when the daily
/// reminder goes (`daily_time`, "HH:MM") and why (`daily_source`: chosen,
/// mix, learned or default). Every field decoded tolerantly.
struct PushPrefs: Decodable, Equatable {
    let daily: Bool
    let dailyAt: String
    let breaking: Bool
    let finals: Bool
    let dailyTime: String
    let dailySource: String
    /// The first run's moments (§735): when they have a free ear. The daily
    /// reminder goes at the first; empty for anybody who never picked.
    let moments: [PushMoment]

    private enum CodingKeys: String, CodingKey {
        case daily, dailyAt, breaking, finals, dailyTime, dailySource, moments
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        daily = (try? c.decode(Bool.self, forKey: .daily)) ?? true
        dailyAt = (try? c.decode(String.self, forKey: .dailyAt)) ?? ""
        breaking = (try? c.decode(Bool.self, forKey: .breaking)) ?? true
        finals = (try? c.decode(Bool.self, forKey: .finals)) ?? true
        dailyTime = (try? c.decode(String.self, forKey: .dailyTime)) ?? ""
        dailySource = (try? c.decode(String.self, forKey: .dailySource)) ?? ""
        moments = (try? c.decode([PushMoment].self, forKey: .moments)) ?? []
    }
}

/// One picked moment (§735): `coffee`, `drive`, `walk`, `dinner` or
/// `winding`, at "HH:MM".
struct PushMoment: Codable, Equatable {
    let id: String
    let at: String
}

/// `POST /api/push/prefs`.
struct PushPrefsAnswer: Decodable {
    let ok: Bool?
    let prefs: PushPrefs?
}

/// `GET /api/interest`: the cards, whether there are more, and - for an
/// empty page - the server's sentence why.
struct InterestPage: Decodable {
    let label: String?
    let episodes: [InterestCard]
    let more: Bool?
    let reason: String?
}

/// One card on the Topic screen: a question and its original length; a
/// friend's vibe says who.
struct InterestCard: Decodable, Hashable {
    let query: String
    let title: String?
    let minutes: Double?
    let source: String?
    let vibedBy: InterestVibedBy?
}

struct InterestVibedBy: Decodable, Hashable {
    let name: String?
    let handle: String?
    let avatar: String?
}

/// A catalogue subject (`id` like `f:nfl~Eagles`), or a typed topic
/// (`id` empty, `query` its words).
struct EpisodeTopic: Decodable {
    let id: String
    let label: String
    let title: String
    let query: String?
}

// MARK: - Categories on the myFAM tab (§229, §500, `your-categories`)

extension FAMAPI {
    /// The tree's facets, every node, and the ones you follow.
    func categories() async throws -> CategoriesPage {
        try await get("api/v1/categories", [], as: CategoriesPage.self)
    }

    /// Follow or unfollow: the whole followed list, in order.
    func followCategories(_ ids: [String]) async throws {
        _ = try await send("POST", "api/v1/categories/mine", body: ["categories": ids], as: Ignored.self)
    }

    /// Explore's two lists that are not a category (§999), by the server's
    /// names for them.
    static let mostPlayed = "most_played"
    static let friendsList = "friends"
}

struct CategoriesPage: Decodable {
    let facets: [CategoryFacet]
    let all: [CategoryNode]
    let mine: [CategoryNode]
    /// Signed in: following is kept.
    let saved: Bool
}

struct CategoryFacet: Decodable, Identifiable, Hashable {
    let id: String
    let label: String
    /// Its drawing's name (`SubjectIcons`, §1046); nil from an older server.
    let icon: String?
}

struct CategoryNode: Decodable, Identifiable, Hashable {
    let id: String
    let label: String
    let facet: String?
    /// Its drawing's name, on a followed one only (§1046).
    let icon: String?
}

/// One of dailyFAM's category tiles.
struct HomeCategory: Identifiable, Hashable {
    let id: String
    let label: String
    let icon: String
    let facet: String
    let followed: Bool
}

/// `GET /api/explore/ranked` (§999): the ten most heard this week, each
/// with its `rank`, then `more`, unnumbered. `empty` says why nothing is
/// numbered: `no_friends`, `no_listens`, or "".
struct ExploreList: Decodable {
    let label: String
    let episodes: [CategoryEpisode]
    let more: [CategoryEpisode]
    let empty: String?

    /// In the order drawn, and played by Play all.
    var all: [CategoryEpisode] { episodes + more }
}

struct CategoryEpisode: Decodable, Identifiable, Hashable {
    let query: String
    let title: String
    let minutes: Double?
    let plays: Int?
    let thumb: String?
    let explicit: Bool?
    let nodeLabel: String?
    /// The category it is filed under (Explore's kicker reads its facet).
    let node: String?
    /// Its one line (§691, `hook`): the episode's own stored summary, ""
    /// when it has none - the card then draws no line. Nil from a server
    /// before §691.
    let hook: String?
    /// One of the Trending edition's stories (§691); they come first.
    let trending: Bool?
    /// The heard-episode id (11.25 packet; `X-FAM-Episode`'s form, what a
    /// history row replays with `?episode=`): the card plays exactly this
    /// episode, so one the cache has since moved past still plays. Nil or
    /// "" from an older server - the card then replays by its question.
    let episode: String?
    /// How long ago it was made (`made_age_seconds`): the card's "Today",
    /// "Yesterday", then a date. Nil when the server does not say.
    let madeAgeSeconds: Double?
    /// Its place on one of Explore's lists (§999), 1 to 10; 0 or nil is a
    /// story with no number.
    let rank: Int?
    /// Its team logos (§821), a pair in the picture's corner (§823).
    @LenientLogos var logos: [EpisodeLogo]?

    var id: String { query + "|" + String(minutes ?? 0) }
}

// MARK: - Messages, friends and profiles (`messages.py`, `social.py`)
//
// `op-social-live`: the message cursor is the server's `head`, a row id,
// never a timestamp, and it belongs to the client; `bootstrap` announces
// nothing. `listener-id-server`: nobody's id is ever sent as "me" - only the
// other person's, and only one the server itself handed out (`/api/friends`,
// `/api/people`). `/api/person` carries no id at all (`op-friend-profile`).

extension FAMAPI {
    /// Every conversation, newest first, and the Messages badge (`renderThreadList`).
    func inbox() async throws -> InboxPage {
        try await get("api/v1/messages", [], as: InboxPage.self)
    }

    /// One conversation (`openThreadWith`), or - with `since` - only what
    /// arrived after that row id (the 2 s poll). Reading marks it read.
    func chat(with: String, since: Int = 0) async throws -> ChatPage {
        var items = [URLQueryItem(name: "with", value: with)]
        if since > 0 { items.append(URLQueryItem(name: "since", value: String(since))) }
        return try await get("api/v1/messages/thread", items, as: ChatPage.self)
    }

    /// Delete a chat - for this listener only (§142).
    func deleteChat(with: String) async throws -> UnreadAnswer {
        try await sendQuery("DELETE", "api/v1/messages/thread",
                            [URLQueryItem(name: "with", value: with)], as: UnreadAnswer.self)
    }

    /// Words, or an episode (`query` set) - with `episode`, the id of the
    /// one the sender heard, so the friend replays exactly that (§288).
    /// `reply` marks a reply to, or a like on, a vibe (§282).
    func sendMessage(to: String, text: String = "", query: String = "", minutes: Double = 0,
                     title: String = "", episode: String = "", reply: Bool = false) async throws -> SentMessage {
        var body: [String: Any] = ["to": to]
        if !text.isEmpty { body["text"] = text }
        if !query.isEmpty {
            body["query"] = query
            body["minutes"] = minutes
            body["title"] = title
            if !episode.isEmpty { body["episode"] = episode }
        }
        if reply { body["reply"] = true }
        return try await send("POST", "api/v1/messages", body: body, as: SentMessage.self)
    }

    /// "I am typing to this person" - held five seconds by the server.
    func noteTyping(to: String) async {
        _ = try? await send("POST", "api/v1/messages/typing", body: ["to": to], as: Ignored.self)
    }

    func startGroup(userIDs: [String], name: String) async throws -> GroupAnswer {
        try await send("POST", "api/v1/messages/groups", body: ["user_ids": userIDs, "name": name],
                       as: GroupAnswer.self)
    }

    func renameGroup(_ gid: String, name: String) async throws -> GroupAnswer {
        try await send("PATCH", "api/v1/messages/groups/\(gid)", body: ["name": name], as: GroupAnswer.self)
    }

    /// A `data:` URL, or "" to take the photo off. The server checks it.
    func setGroupPhoto(_ gid: String, avatar: String) async throws -> GroupAnswer {
        try await send("POST", "api/v1/messages/groups/\(gid)/photo", body: ["avatar": avatar],
                       as: GroupAnswer.self)
    }

    func leaveGroup(_ gid: String) async throws -> UnreadAnswer {
        try await send("DELETE", "api/v1/messages/groups/\(gid)", as: UnreadAnswer.self)
    }

    /// The drop-downs' poll: `bootstrap` first (the cursor, nothing to
    /// announce), then `since` the cursor the client holds.
    func notifications(since: Int, bootstrap: Bool) async throws -> NoticePage {
        let items = bootstrap ? [URLQueryItem(name: "bootstrap", value: "1")]
                              : [URLQueryItem(name: "since", value: String(since))]
        return try await get("api/v1/notifications", items, as: NoticePage.self)
    }

    /// The follow graph (`/api/friends`): friends are derived, never stored.
    func friends() async throws -> FriendsPage {
        try await get("api/v1/friends", [], as: FriendsPage.self)
    }

    /// Opening Friends is what clears "new followers" - never the popup.
    func friendsSeen() async {
        _ = try? await send("POST", "api/v1/friends/seen", as: Ignored.self)
    }

    /// The popup or banner for this follower was shown: once, ever (§142).
    func followerAnnounced(_ userID: String) async {
        _ = try? await send("POST", "api/v1/friends/announced", body: ["user_id": userID], as: Ignored.self)
    }

    /// Follow by the id the graph or a search returned, or by handle (a
    /// friend of a friend has no id on this side). `via` is where the
    /// Follow was tapped (§669, `social.FOLLOW_VIA`), never who.
    func follow(userID: String = "", handle: String = "", via: String = "") async throws {
        var body: [String: Any] = [:]
        if !userID.isEmpty { body["user_id"] = userID } else { body["handle"] = handle }
        if !via.isEmpty { body["via"] = via }
        _ = try await send("POST", "api/v1/friends/follow", body: body, as: FollowAnswer.self)
    }

    /// Follow several at once (§669): contacts' Follow all. One request
    /// and one pace; whoever cannot be followed is skipped.
    func followAll(userIDs: [String], via: String) async throws -> FollowAllAnswer {
        try await send("POST", "api/v1/friends/follow-all",
                       body: ["user_ids": Array(userIDs.prefix(50)), "via": via], as: FollowAllAnswer.self)
    }

    /// "Suggested for you" (§665): with a handle, who that person follows -
    /// only once this listener follows them; without, Discover people.
    func suggested(handle: String = "") async throws -> [FollowPerson] {
        let items = handle.isEmpty ? [] : [URLQueryItem(name: "handle", value: handle)]
        return try await get("api/v1/friends/suggested", items, as: PeoplePage.self).people
    }

    /// "Your contacts on FAM" (§665): the contacts this listener let the
    /// app read, matched on the server and forgotten there. The request
    /// names the listener's clock (`X-FAM-TZ`) as every request does, which
    /// is how a number saved without +1 is read (§674).
    func contacts(_ entries: [ContactEntry]) async throws -> [FollowPerson] {
        let body: [String: Any] = ["contacts": entries.prefix(2000).map { e in
            ["name": String(e.name.prefix(120)),
             "tel": Array(e.tel.prefix(8).map { String($0.prefix(120)) }),
             "email": Array(e.email.prefix(8).map { String($0.prefix(120)) })] as [String: Any]
        }]
        return try await send("POST", "api/v1/friends/contacts", body: body, as: PeoplePage.self).people
    }

    /// "Molly just joined FAM" (§669): newcomers who have this listener in
    /// their contacts, each shown once.
    func joined() async throws -> [FollowPerson] {
        try await get("api/v1/friends/joined", [], as: PeoplePage.self).people
    }

    /// The "just joined" card went up: the notice is forgotten.
    func joinedSeen(_ userID: String) async {
        _ = try? await send("POST", "api/v1/friends/joined/seen", body: ["user_id": userID], as: Ignored.self)
    }

    func unfollow(userID: String) async throws {
        _ = try await sendQuery("DELETE", "api/v1/friends/follow",
                                [URLQueryItem(name: "user_id", value: userID)], as: FollowAnswer.self)
    }

    /// Confirm or Delete a friend request (§747, `answerFriendRequest`).
    func answerFriendRequest(userID: String, yes: Bool) async throws {
        _ = try await send("POST", yes ? "api/v1/friends/requests/accept" : "api/v1/friends/requests/decline",
                           body: ["user_id": userID], as: FollowAnswer.self)
    }

    /// Remove a friend (§747, `removeFriend`): neither follows the other after.
    func removeFriend(userID: String) async throws {
        _ = try await send("POST", "api/v1/friends/remove", body: ["user_id": userID], as: FollowAnswer.self)
    }

    /// Find somebody by handle or name (two letters at least).
    func people(_ words: String) async throws -> [FollowPerson] {
        try await get("api/v1/people", [URLQueryItem(name: "q", value: words)], as: PeoplePage.self).people
    }

    /// Somebody's profile: what they chose to publish, no id.
    func person(handle: String, userID: String = "") async throws -> PersonPage {
        let items = handle.isEmpty ? [URLQueryItem(name: "user_id", value: userID)]
                                   : [URLQueryItem(name: "handle", value: handle)]
        return try await get("api/v1/person", items, as: PersonPage.self)
    }

    /// The Saved for Later shelf with its titles, for a chat's (+).
    func savedItems() async throws -> [SavedItem] {
        try await get("api/v1/saved", [], as: SavedPage.self).items
    }

    /// Save or unsave an episode a message carries (`saveSharedEpisode`).
    /// `episode` is the sent episode's id (§612), so the save replays it.
    func saveShared(query: String, minutes: Double, title: String, episode: String = "",
                    source: String = "message") async throws {
        _ = try await send("POST", "api/v1/saved", body: [
            "query": Self.cut(query, 500), "minutes": minutes, "title": Self.cut(title, 200),
            "source": Self.cut(source, 40), "episode": Self.cut(episode, 80),
        ], as: SavedState.self)
    }

    func unsaveShared(query: String, minutes: Double) async throws {
        _ = try await sendQuery("DELETE", "api/v1/saved", [
            URLQueryItem(name: "q", value: query),
            URLQueryItem(name: "minutes", value: Self.minutes(minutes)),
        ], as: SavedState.self)
    }
}

/// `GET /api/messages`.
struct InboxPage: Decodable {
    let threads: [InboxThread]
    let unread: Int
}

/// One row of the inbox: a person (`with` is their id) or a group (`g:...`).
struct InboxThread: Decodable, Identifiable {
    let with: String
    let group: Bool?
    let name: String?
    let handle: String?
    let avatar: String?
    let explicit: Bool?
    let members: [ChatMember]?
    let unread: Int?
    let last: ChatMessage?

    var id: String { with }

    /// Lenient about `last`: a group whose last line came from somebody
    /// blocked is sent with that line blanked, and one malformed preview
    /// must not cost the listener the whole list.
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        with = try c.decode(String.self, forKey: .with)
        group = try c.decodeIfPresent(Bool.self, forKey: .group)
        name = try c.decodeIfPresent(String.self, forKey: .name)
        handle = try c.decodeIfPresent(String.self, forKey: .handle)
        avatar = try c.decodeIfPresent(String.self, forKey: .avatar)
        explicit = try c.decodeIfPresent(Bool.self, forKey: .explicit)
        members = try? c.decodeIfPresent([ChatMember].self, forKey: .members)
        unread = try c.decodeIfPresent(Int.self, forKey: .unread)
        // `try?` flattens (Swift 5): nil whether absent or unreadable.
        last = try? c.decodeIfPresent(ChatMessage.self, forKey: .last)
    }

    private enum CodingKeys: String, CodingKey {
        case with, group, name, handle, avatar, explicit, members, unread, last
    }
}

/// Somebody in a group (`_group_view`): no listener id, by design.
struct ChatMember: Decodable, Hashable {
    let name: String
    let handle: String
    let avatar: String
    let me: Bool
}

/// A message (`Message.as_dict`), as a conversation, the inbox's last
/// line and a notification carry it. `kind` is text, episode or system.
struct ChatMessage: Decodable, Hashable {
    let id: Int
    let thread: String?
    let mine: Bool?
    let kind: String?
    let text: String?
    let query: String?
    let minutes: Double?
    let title: String?
    let at: Double?
    let episode: String?
    let topic: String?
    let finished: Bool?
    let from: ChatSender?
    let fromName: String?
    let group: NoticeGroup?
}

extension ChatMessage {
    /// What the composer draws at once, before the server answers.
    init(draftText: String, query: String = "", minutes: Double = 0, title: String = "") {
        self.init(id: 0, thread: nil, mine: true, kind: query.isEmpty ? "text" : "episode",
                  text: draftText, query: query, minutes: minutes, title: title,
                  at: Date().timeIntervalSince1970, episode: nil, topic: nil, finished: nil,
                  from: nil, fromName: nil, group: nil)
    }
}

struct ChatSender: Decodable, Hashable {
    let userId: String?
    let name: String?
    let handle: String?
    let avatar: String?
}

/// A notification's group (`/api/notifications`): the id opens it.
struct NoticeGroup: Decodable, Hashable {
    let userId: String
    let name: String?
}

/// `GET /api/messages/thread`.
struct ChatPage: Decodable {
    let with: ChatWith
    let typing: Bool?
    let messages: [ChatMessage]
    let partial: Bool?
    let head: Int
}

/// Who a conversation is with: a person, or a group and its people.
struct ChatWith: Decodable, Hashable {
    let userId: String?
    let name: String?
    let handle: String?
    let avatar: String?
    let explicit: Bool?
    let group: Bool?
    let named: Bool?
    let members: [ChatMember]?
    /// A group holding people this listener is not friends with: the
    /// server's sentence saying who (§520); "" otherwise.
    let warning: String?
}

struct SentMessage: Decodable {
    let message: ChatMessage?
}

struct GroupAnswer: Decodable {
    let group: ChatWith?
}

struct UnreadAnswer: Decodable {
    let unread: Int?
}

/// `GET /api/notifications`.
struct NoticePage: Decodable {
    let messages: [ChatMessage]
    let follows: [FollowPerson]
    let head: Int
    let unread: Int
}

/// A person in the follow graph, a search result or a new follower.
struct FollowPerson: Decodable, Hashable, Identifiable {
    let userId: String
    let name: String?
    let handle: String?
    let avatar: String?
    let explicit: Bool?
    let waitlisted: Bool?
    let followsBack: Bool?
    let following: Bool?
    /// Suggested for you (§665): why this card, in the server's words
    /// ("Follows you", "4 mutuals", "Suggested for you").
    let reason: String?
    /// Your contacts on FAM (§665): the name from this listener's own
    /// address book, sent back from the request and kept nowhere.
    let contactName: String?
    /// They came by an invitation made for them (§1018), until it has been
    /// shown here.
    var invitation: JoinedInvite? = nil

    var id: String { userId }
}

/// One address-book entry for `/api/friends/contacts` (`ContactEntry`).
struct ContactEntry: Hashable {
    var name: String
    var tel: [String]
    var email: [String]
}

/// `POST /api/friends/follow-all`.
struct FollowAllAnswer: Decodable {
    let followed: Int?
    let skipped: Int?
    let counts: FollowCounts?
}

/// `GET /api/friends`.
struct FriendsPage: Decodable {
    let following: [FollowPerson]
    let followers: [FollowPerson]
    let friends: [FollowPerson]
    let counts: FollowCounts?
    let newFollowers: [FollowPerson]?
    let announce: [FollowPerson]?
    /// Friend requests (§747): waiting on this listener, and sent by them.
    let requests: [FollowPerson]?
    let requested: [FollowPerson]?
}

struct FollowCounts: Decodable, Hashable {
    let friends: Int?
    let following: Int?
    let followers: Int?
}

struct FollowAnswer: Decodable {
    let counts: FollowCounts?
}

struct PeoplePage: Decodable {
    let people: [FollowPerson]
}

/// `GET /api/person`: only what they chose to publish, and no id.
struct PersonPage: Decodable {
    let name: String
    let handle: String
    let avatar: String?
    let explicit: Bool?
    let location: String?
    let mixes: [PersonMix]?
    let vibes: [PersonVibe]?
    let vibeCount: Int?
    /// A story of theirs is up now: the ring (§1036).
    let story: Bool?
    let interests: [String]?
    let interestLabels: [String]?
    /// Beside each label, its league's mark or team's logo ("" for neither,
    /// §830); absent from an older server.
    let interestLogos: [String]?
    let friendCount: Int?
    /// Their friends - only for a friend of theirs; nil otherwise.
    let friends: [PersonFriend]?
    /// True when this listener does not follow them: vibes and interests
    /// are withheld, not empty (§638).
    let locked: Bool?
    /// They are in private mode (§638).
    let `private`: Bool?
    /// A FAM Ambassador (§648): the tag under their name.
    let ambassador: Bool?
    /// "Followed by Brady, Ian, and 45 others" (§666/§667): the people this
    /// listener follows who follow them; absent from an older server.
    let mutuals: PersonMutuals?
}

/// `mutuals` on `/api/person`: all of them counted, the first 30 named.
struct PersonMutuals: Decodable, Hashable {
    let count: Int?
    let people: [PersonFriend]?
}

struct PersonMix: Decodable, Hashable, Identifiable {
    let id: String
    let name: String?
    let cover: String?
    let thumb: String?
    let added: Bool?
    let mine: Bool?
}

struct PersonVibe: Decodable, Hashable, Identifiable {
    let id: Int
    let query: String
    let title: String?
    let minutes: Double?
    let at: Double?
    let topic: String?
    let thumb: String?
}

struct PersonFriend: Decodable, Hashable {
    let name: String?
    let handle: String
    let avatar: String?
    let explicit: Bool?
    let following: Bool?
}

/// A vibe of your own (`/api/profile` `echoes`), for a chat's (+).
struct ProfileEcho: Decodable, Hashable {
    let query: String
    let title: String?
    let minutes: Double?
}

// MARK: - YourFAM: your profile, Settings and the shelves (`op-profile-hub`)
//
// The listener's own profile, what Settings edits, Saved for Later
// (`save-pointer`: a question and a length, never an episode id), the
// listening history (`heard-is-kept`: each row replays its episode id) and
// My Vibe. Every write goes to the server; only the time zone pin, speed and
// pitch live on the device (Q11).

extension FAMAPI {
    /// The UserDefaults key of the pinned time zone ("" or absent: automatic).
    static let zoneKey = "fam.prefs.time_zone"

    /// The zone every request names (`X-FAM-TZ`): the pin, else the device's.
    static var listenerZone: String {
        if let pinned = UserDefaults.standard.string(forKey: zoneKey), !pinned.isEmpty,
           TimeZone(identifier: pinned) != nil {
            return pinned
        }
        return TimeZone.current.identifier
    }

    /// Your own profile hub (`/api/profile?notes=1`, `renderProfile`).
    func myProfile() async throws -> MyProfile {
        try await get("api/v1/profile", [URLQueryItem(name: "notes", value: "1")], as: MyProfile.self)
    }

    /// yourFAM's Listening and Rankings tabs (§727, `loadProfileStats`):
    /// your own numbers for "week", "month" or "all". Only ever your own -
    /// the server takes the listener from the session, never a parameter
    /// (`[listener-id-server]`). A guest is answered `account: false`.
    func profileStats(period: String) async throws -> ProfileStats {
        try await get("api/v1/profile/stats", [URLQueryItem(name: "period", value: period)],
                      as: ProfileStats.self)
    }

    /// `/api/me` writes the name, handle and picture together: `avatar` nil
    /// leaves the picture alone, "" takes it off (`set_me`).
    func setMe(name: String, handle: String, avatar: String?) async throws {
        var body: [String: Any] = ["name": name, "handle": handle]
        if let avatar { body["avatar"] = avatar }
        _ = try await send("POST", "api/v1/me", body: body, as: Ignored.self)
    }

    /// What is on offer and what this listener chose (`/api/preferences`).
    func preferences() async throws -> MyPreferences {
        try await get("api/v1/preferences", [], as: MyPreferences.self)
    }

    /// Any of: city, region, country, chosen_interests, topics, interests,
    /// searches_public, private_search, intro_done, tour_done.
    @discardableResult
    func savePreferences(_ body: [String: Any]) async throws -> MyPreferences {
        try await send("POST", "api/v1/preferences", body: body, as: MyPreferences.self)
    }

    /// The places a few typed letters could mean, for "Where you are"'s
    /// one box: each a city, its region and country and the line to show.
    /// At most six; none when the catalogue cannot be asked or knows none.
    func placeSuggestions(_ words: String) async throws -> [PlaceInfo] {
        try await get("api/v1/places/suggest", [URLQueryItem(name: "q", value: words)], as: PlacesPage.self).places
    }

    /// The account's own details (`POST /api/account`): the first run's name.
    func updateAccount(_ body: [String: Any]) async throws {
        _ = try await send("POST", "api/v1/account", body: body, as: Ignored.self)
    }

    /// Change the password. The server ends every session, this one too, so
    /// the caller signs in again with the new one.
    func changePassword(current: String, new: String) async throws {
        _ = try await send("POST", "api/v1/auth/password", body: ["current": current, "new": new], as: OK.self)
    }

    /// A first password, for an account made with Apple or Google.
    func setPassword(_ new: String) async throws {
        _ = try await send("POST", "api/v1/auth/password/set", body: ["new": new], as: OK.self)
    }

    /// Whether this server can email a reset code (`/api/auth/reset`, §244).
    func resetStatus() async throws -> ResetStatus {
        try await get("api/v1/auth/reset", [], as: ResetStatus.self)
    }

    /// Email a code to the account at this address; the same answer whether
    /// or not it has one.
    func resetStart(email: String) async throws -> ResetStarted {
        try await send("POST", "api/v1/auth/reset/start", body: ["email": email], as: ResetStarted.self)
    }

    /// The code and the new password: signs this phone in.
    func resetFinish(email: String, code: String, new: String) async throws -> Listener {
        let who = try await send("POST", "api/v1/auth/reset/finish",
                                 body: ["email": email, "code": code, "new": new, "want_token": true],
                                 as: Listener.self)
        if let fresh = who.sessionToken { token = fresh }
        return who
    }

    /// The activation answers and the words their editor draws (§411).
    func activation() async throws -> Activation {
        try await get("api/v1/activation", [], as: Activation.self)
    }

    /// Save the date of birth, gender and place. A 409 asks to confirm an
    /// under-13 date (`confirm`); `deleted` means the account is gone.
    func saveActivation(_ body: [String: Any]) async throws -> ActivationAnswer {
        var req = request("POST", "api/v1/activation")
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try JSONSerialization.data(withJSONObject: body)
        let (data, response) = try await URLSession.shared.data(for: req)
        if let http = response as? HTTPURLResponse, http.statusCode == 409,
           let answer = try? Self.decoder.decode(ActivationAnswer.self, from: data) {
            return answer
        }
        try Self.check(response, data)
        return (try? Self.decoder.decode(ActivationAnswer.self, from: data))
            ?? ActivationAnswer(confirm: nil, deleted: nil, message: nil)
    }

    /// "Count me in FAM's totals" (§411 decision 2).
    func setCounted(_ allow: Bool, version: Int?) async throws {
        var body: [String: Any] = ["scope": "demographics", "allow": allow]
        if let version { body["version"] = version }
        _ = try await send("POST", "api/v1/consent", body: body, as: Ignored.self)
    }

    /// Every tier and the one this listener is on (`/api/plans`); no prices.
    /// Whether searches and Go Deepers are counted for this listener - the
    /// free tier's one a week (§656). False when unknown.
    func asksCapped() async -> Bool {
        // Kept a minute, so the card after each episode does not wait on a
        // round trip (`asksCapped` on the web).
        if let kept = Self.asksCappedMemo.read(), Date().timeIntervalSince(kept.at) < 60 {
            return kept.value
        }
        guard let page = try? await get("api/v1/entitlements", [], as: AskAllowance.self)
        else { return false }
        let value = page.enforced == true && page.usage?.ask?.unlimited == false
        Self.asksCappedMemo.write(AskMemo(at: Date(), value: value))
        return value
    }
    private static let asksCappedMemo = LockedMemo<AskMemo>()

    func plans() async throws -> PlansPage {
        try await get("api/v1/plans", [], as: PlansPage.self)
    }

    /// What Apple's sheet needs (§657): this account's `appAccountToken`
    /// and each plan's App Store product id.
    func appleSetup() async throws -> AppleSetup {
        try await get("api/v1/billing/apple", [], as: AppleSetup.self)
    }

    /// A StoreKit 2 transaction, as Apple signed it: the server checks the
    /// signature and that it was bought by this account, then sets the plan.
    func appleTransaction(_ jws: String) async throws -> AppleVerdict {
        try await send("POST", "api/v1/billing/apple", body: ["transaction": jws],
                       as: AppleVerdict.self)
    }

    /// The FAM plan's one-use code for somebody to join with (§656).
    func famPlanInvite() async throws -> String {
        try await send("POST", "api/v1/billing/fam/invite", body: [:],
                       as: FamPlanCode.self).code
    }

    /// Email a code to a .edu address (§658): the Student plan is sold only
    /// to a verified one. Returns the address it went to.
    func studentStart(_ email: String) async throws -> String {
        try await send("POST", "api/v1/billing/student", body: ["email": email],
                       as: StudentSent.self).sentTo
    }

    /// The code from that email; true once verified.
    func studentConfirm(_ code: String) async throws -> Bool {
        try await send("POST", "api/v1/billing/student/confirm", body: ["code": code],
                       as: StudentVerdict.self).verified
    }

    func famPlanJoin(_ code: String) async throws {
        _ = try await send("POST", "api/v1/billing/fam/join", body: ["code": code],
                           as: Ignored.self)
    }

    /// The voice bank and the voice searches are spoken in (§147).
    func voices() async throws -> VoicesPage {
        try await get("api/v1/voices", [], as: VoicesPage.self)
    }

    func chooseVoice(_ id: String) async throws {
        _ = try await send("POST", "api/v1/voices/choice", body: ["voice": id], as: Ignored.self)
    }

    /// The whole shelf with its folders (`/api/saved`); filtered here.
    func shelf() async throws -> SavedShelf {
        try await get("api/v1/saved", [], as: SavedShelf.self)
    }

    func removeSaved(_ id: String) async throws {
        _ = try await send("DELETE", "api/v1/saved/\(id)", as: Ignored.self)
    }

    /// Fire and forget: the shelf orders itself by what is come back to.
    func playedSaved(_ id: String) async {
        _ = try? await send("POST", "api/v1/saved/\(id)/played", body: [:], as: Ignored.self)
    }

    /// File a saved episode; "" takes it out of any folder.
    func moveSaved(_ id: String, folderID: String) async throws {
        _ = try await send("POST", "api/v1/saved/\(id)/move", body: ["folder_id": folderID], as: Ignored.self)
    }

    /// A folder of the listener's own: `kind` "saved" or "vibe".
    func createFolder(name: String, kind: String) async throws -> SavedFolder {
        try await send("POST", "api/v1/saved/folders", body: ["name": name, "kind": kind],
                       as: FolderAnswer.self).folder
    }

    func renameFolder(_ id: String, name: String) async throws {
        _ = try await send("POST", "api/v1/saved/folders/\(id)", body: ["name": name], as: FolderAnswer.self)
    }

    /// Its episodes are unfiled, never deleted.
    func deleteFolder(_ id: String) async throws {
        _ = try await send("DELETE", "api/v1/saved/folders/\(id)", as: Ignored.self)
    }

    /// Two weeks of listening, newest first; one surface or all.
    func history(surface: String) async throws -> HistoryPage {
        let items = surface.isEmpty ? [] : [URLQueryItem(name: "surface", value: surface)]
        return try await get("api/v1/history", items, as: HistoryPage.self)
    }

    /// Everything you have vibed, with your vibe folders (`/api/vibes`).
    func myVibes() async throws -> VibesPage {
        // The server's default (40), as the web's `loadMyVibe` asks it.
        try await get("api/v1/vibes", [], as: VibesPage.self)
    }

    func fileVibe(query: String, minutes: Double, folderID: String) async throws {
        _ = try await send("POST", "api/v1/vibes/file",
                           body: ["query": query, "minutes": minutes, "folder_id": folderID],
                           as: Ignored.self)
    }

    /// Delete a vibe whole: the grid, the story, My Vibe and its folder.
    func deleteVibe(query: String, minutes: Double) async throws {
        let answer = try await sendQuery("DELETE", "api/v1/vibe", [
            URLQueryItem(name: "q", value: query),
            URLQueryItem(name: "minutes", value: Self.minutes(minutes)),
        ], as: OK.self)
        if !answer.ok { throw FAMError.refused(status: 400, message: "") }
    }
}

/// `GET /api/profile?notes=1`: the hub. Lenient - every field optional.
struct MyProfile: Decodable {
    let name: String?
    let handle: String?
    let avatar: String?
    /// The place as they wrote it ("Austin, TX, USA").
    let location: String?
    let follows: FollowCounts?
    let echoCount: Int?
    /// The newest twelve vibes, each with its picture.
    let echoes: [MyVibe]?
    /// Public mixes only, each with its picture.
    let mixes: [ProfileMix]?
    let interestsShown: [ProfileInterest]?
    let interestsRanked: [ProfileInterest]?
    let interestsPinned: [String]?
    /// How many the profile draws, five.
    let interestsMax: Int?
    /// Everything chosen in Edit profile, in the order chosen, and how many
    /// may be (twelve, §1053). Absent from an older server.
    let interestsChosen: [ProfileInterest]?
    let interestsLimit: Int?
    /// Your own story: your vibes and notes of the last 24 hours.
    let stories: [Story]?
}

/// One vibe on the hub's grid (`Echo.as_dict` plus `thumb`).
struct MyVibe: Decodable, Hashable, Identifiable {
    let id: Int
    let query: String
    let title: String?
    let minutes: Double?
    let at: Double?
    let thumb: String?
}

/// One public mix on the hub (`public_dict` plus `thumb`).
struct ProfileMix: Decodable, Hashable, Identifiable {
    let id: String
    let name: String?
    let cover: String?
    let thumb: String?
}

// MARK: - yourFAM's Listening and Rankings (§727, `profile_stats.py`)
//
// `GET /api/profile/stats?period=week|month|all`. Every field is read
// leniently - a missing or mistyped one falls back to nothing, never a
// failed page - and a whole number is taken whichever way Python wrote it.

/// The whole answer: `account` false for a guest, who has nothing kept.
struct ProfileStats: Decodable {
    let account: Bool
    let period: String
    let listening: StatsListening?
    let rankings: StatsRankings?

    enum CodingKeys: String, CodingKey { case account, period, listening, rankings }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        account = (try? c.decodeIfPresent(Bool.self, forKey: .account)) ?? false
        period = (try? c.decodeIfPresent(String.self, forKey: .period)) ?? "month"
        listening = (try? c.decodeIfPresent(StatsListening.self, forKey: .listening)) ?? nil
        rankings = (try? c.decodeIfPresent(StatsRankings.self, forKey: .rankings)) ?? nil
    }
}

/// A whole number from a JSON number, an int or a float (`round` in
/// Python 3 sends an int, but a float must not empty the page).
private func statsInt<K: CodingKey>(_ c: KeyedDecodingContainer<K>, _ key: K) -> Int? {
    if let n = (try? c.decodeIfPresent(Int.self, forKey: key)) ?? nil { return n }
    if let d = (try? c.decodeIfPresent(Double.self, forKey: key)) ?? nil, d.isFinite {
        return Int(d.rounded())
    }
    return nil
}

/// The Listening tab (L1/L2, `profile_stats.listening`).
struct StatsListening: Decodable {
    /// "the last 7 days", "the last 30 days", "all time".
    let periodWords: String
    let minutes: Int
    /// When minutes started counting (a UTC day's start, in seconds), nil
    /// before any were measured: "counts from your next story".
    let minutesSince: Double?
    let stories: Int
    let streak: Int
    let longestStreak: Int
    /// Biggest first, as the ring draws them from twelve o'clock.
    let categories: [StatsCategory]
    let unfiled: Int
    let topSubject: StatsSubject?

    enum CodingKeys: String, CodingKey {
        case periodWords, minutes, minutesSince, stories, streak, longestStreak, categories, unfiled, topSubject
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        periodWords = (try? c.decodeIfPresent(String.self, forKey: .periodWords)) ?? ""
        minutes = statsInt(c, .minutes) ?? 0
        minutesSince = (try? c.decodeIfPresent(Double.self, forKey: .minutesSince)) ?? nil
        stories = statsInt(c, .stories) ?? 0
        streak = statsInt(c, .streak) ?? 0
        longestStreak = statsInt(c, .longestStreak) ?? 0
        categories = (try? c.decodeIfPresent([StatsCategory].self, forKey: .categories)) ?? []
        unfiled = statsInt(c, .unfiled) ?? 0
        topSubject = (try? c.decodeIfPresent(StatsSubject.self, forKey: .topSubject)) ?? nil
    }
}

/// One heading you listened to: its share of your filed stories and its
/// top subjects (`SUBJECTS_SHOWN`).
struct StatsCategory: Decodable, Identifiable {
    let id: String
    let label: String
    let stories: Int
    /// 0-100.
    let share: Int
    let subjects: [StatsSubject]

    enum CodingKeys: String, CodingKey { case id, label, stories, share, subjects }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = (try? c.decodeIfPresent(String.self, forKey: .id)) ?? ""
        label = (try? c.decodeIfPresent(String.self, forKey: .label)) ?? ""
        stories = statsInt(c, .stories) ?? 0
        share = statsInt(c, .share) ?? 0
        subjects = (try? c.decodeIfPresent([StatsSubject].self, forKey: .subjects)) ?? []
    }
}

/// A subject under a heading, and `top_subject` (which also names its
/// heading in `category`, not read here).
struct StatsSubject: Decodable, Identifiable {
    let id: String
    let label: String
    let stories: Int

    enum CodingKeys: String, CodingKey { case id, label, stories }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = (try? c.decodeIfPresent(String.self, forKey: .id)) ?? ""
        label = (try? c.decodeIfPresent(String.self, forKey: .label)) ?? ""
        stories = statsInt(c, .stories) ?? 0
    }
}

/// The Rankings tab (R2, `profile_stats.rankings`).
struct StatsRankings: Decodable {
    let periodWords: String
    let stories: Int
    /// Among everyone on FAM.
    let fam: StatsRank?
    /// Among the people you follow; nil when you follow nobody comparable.
    let follows: StatsRank?
    let followCount: Int
    let categories: [StatsCategoryRank]
    /// Closest first; every one carries a handle, so it always opens somebody.
    let matches: [StatsMatch]

    enum CodingKeys: String, CodingKey {
        case periodWords, stories, fam, follows, followCount, categories, matches
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        periodWords = (try? c.decodeIfPresent(String.self, forKey: .periodWords)) ?? ""
        stories = statsInt(c, .stories) ?? 0
        fam = (try? c.decodeIfPresent(StatsRank.self, forKey: .fam)) ?? nil
        follows = (try? c.decodeIfPresent(StatsRank.self, forKey: .follows)) ?? nil
        followCount = statsInt(c, .followCount) ?? 0
        categories = (try? c.decodeIfPresent([StatsCategoryRank].self, forKey: .categories)) ?? []
        matches = (try? c.decodeIfPresent([StatsMatch].self, forKey: .matches)) ?? []
    }
}

/// A field's size and "top N%"; `top` nil when there is nothing of yours
/// to rank or the field is under `MIN_FIELD` ("too few to rank").
struct StatsRank: Decodable {
    let field: Int
    let top: Int?

    enum CodingKeys: String, CodingKey { case field, top }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        field = statsInt(c, .field) ?? 0
        top = statsInt(c, .top)
    }
}

/// Your rank within one heading you listen to.
struct StatsCategoryRank: Decodable, Identifiable {
    let id: String
    let label: String
    let stories: Int
    let field: Int
    let top: Int?

    enum CodingKeys: String, CodingKey { case id, label, stories, field, top }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = (try? c.decodeIfPresent(String.self, forKey: .id)) ?? ""
        label = (try? c.decodeIfPresent(String.self, forKey: .label)) ?? ""
        stories = statsInt(c, .stories) ?? 0
        field = statsInt(c, .field) ?? 0
        top = statsInt(c, .top)
    }
}

/// Somebody you follow and how alike your tastes are, 0-100.
struct StatsMatch: Decodable {
    let name: String
    let handle: String
    let avatar: String
    let match: Int

    enum CodingKeys: String, CodingKey { case name, handle, avatar, match }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        name = (try? c.decodeIfPresent(String.self, forKey: .name)) ?? ""
        handle = (try? c.decodeIfPresent(String.self, forKey: .handle)) ?? ""
        avatar = (try? c.decodeIfPresent(String.self, forKey: .avatar)) ?? ""
        match = statsInt(c, .match) ?? 0
    }
}

/// `GET/POST /api/preferences`: the parts YourFAM reads.
struct MyPreferences: Decodable {
    let location: PlaceInfo?
    let interests: [String]?
    let topics: [String]?
    let profileInterests: [String]?
    let interestsAll: [FacetLabel]?
    let topicsChosen: [FacetLabel]?
    /// Follows that are a name several teams have, not yet asked about.
    let topicsUnclear: [UnclearFollow]?
    let catalogue: [Subject]?
    let searchesPublic: Bool?
    let privateSearch: Bool?
    /// Private mode (§638): plays and searches shown to nobody.
    let privateMode: Bool?
    let introDone: Bool?
    /// The tour was finished or skipped on this account (§594): written by
    /// the tour, read so another phone does not offer it again (§595).
    let tourDone: Bool?
    /// The answer is an account's own (`saved`), not a guest's defaults.
    let saved: Bool?
}

struct PlaceInfo: Decodable, Equatable {
    let city: String?
    let region: String?
    let country: String?
    let label: String?
}

/// `/api/places/suggest`.
struct PlacesPage: Decodable {
    let places: [PlaceInfo]
}

/// A follow that is only a name several teams share ("Giants"), and the teams
/// it may be, each with its league (§1032, `topics_unclear`).
struct UnclearFollow: Decodable {
    let topic: String
    let teams: [UnclearTeam]
}

struct UnclearTeam: Decodable {
    let name: String
    let league: String
}

/// An id and its name: a facet (`interests_all`) or a chosen subject.
struct FacetLabel: Decodable, Hashable {
    let id: String
    let label: String?
}

/// `GET /api/auth/reset`.
struct ResetStatus: Decodable {
    let available: Bool
    let reason: String?
}

/// `POST /api/auth/reset/start`: the server's sentence.
struct ResetStarted: Decodable {
    let ok: Bool?
    let message: String?
}

/// `GET /api/activation` (`activation.state`).
struct Activation: Decodable {
    let needed: Bool?
    let title: String?
    let birthDate: String?
    let gender: String?
    let location: PlaceInfo?
    let genders: [ActivationGender]?
    let help: ActivationHelp?
    let minAge: Int?
    let counting: ActivationCounting?
}

struct ActivationGender: Decodable, Hashable {
    let id: String
    let label: String
}

struct ActivationHelp: Decodable {
    let birthDate: String?
    let location: String?
    let gender: String?
}

/// Being counted (`describe_demographics`).
struct ActivationCounting: Decodable {
    let version: Int?
    let notice: CountingNotice?
    let asked: Bool?
    let counted: Bool?
}

struct CountingNotice: Decodable {
    let body: String?
    let privacyUrl: String?
}

/// `POST /api/activation`: saved, a question to confirm, or deleted.
struct ActivationAnswer: Decodable {
    let confirm: String?
    let deleted: Bool?
    let message: String?
}

/// `GET /api/plans`.
struct PlansPage: Decodable {
    let tiers: [PlanTier]
    let current: String?
    let enforced: Bool?
    let checkout: Bool?
    /// What is sold (§656), and this account's subscription. Absent from an
    /// older server.
    let offers: [PlanOffer]?
    let subscription: PlanSubscription?
    /// The Student plan's .edu check (§658).
    let student: StudentVerdict?
}

struct AskMemo { let at: Date; let value: Bool }

/// One value behind a lock, for a memo read from any task.
final class LockedMemo<Value>: @unchecked Sendable {
    private let lock = NSLock()
    private var value: Value?
    func read() -> Value? { lock.lock(); defer { lock.unlock() }; return value }
    func write(_ new: Value) { lock.lock(); value = new; lock.unlock() }
}

struct AskAllowance: Decodable {
    struct Usage: Decodable { let ask: Allowance? }
    struct Allowance: Decodable { let unlimited: Bool? }
    let enforced: Bool?
    let usage: Usage?
}

struct StudentSent: Decodable {
    let sentTo: String
}

struct StudentVerdict: Decodable, Hashable {
    let verified: Bool
    let email: String?
    let expires: Double?
}

/// One plan for sale: Student, Single, the FAM plan. The price shown in
/// this app is Apple's (`Product.displayPrice`), never the server's.
struct PlanOffer: Decodable, Hashable {
    let plan: String
    let label: String
    let blurb: String?
    let appleProduct: String?
    let seats: Int?
}

struct PlanSubscription: Decodable, Hashable {
    let plan: String?
    let status: String?
    /// "apple" or "stripe": which store can change or cancel it.
    let store: String?
    let famMemberOf: String?
    let famMembers: Int?
}

struct AppleSetup: Decodable {
    let token: String
    /// Plan -> App Store product id, keyed by the server's plan names (put
    /// back to snake case, as every server-keyed dictionary is).
    let products: [String: String]
    let ownPlan: String?
    let store: String?

    enum CodingKeys: String, CodingKey { case token, products, ownPlan, store }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        token = try c.decode(String.self, forKey: .token)
        products = ShareTarget.serverKeyed(try c.decodeIfPresent([String: String].self,
                                                                 forKey: .products)) ?? [:]
        ownPlan = try c.decodeIfPresent(String.self, forKey: .ownPlan)
        store = try c.decodeIfPresent(String.self, forKey: .store)
    }
}

struct AppleVerdict: Decodable {
    let plan: String?
    let status: String?
    let tier: String?
}

struct FamPlanCode: Decodable {
    let code: String
}

struct PlanTier: Decodable, Hashable {
    let name: String
    let label: String?
    let blurb: String?
    let limits: [PlanLimit]?
}

struct PlanLimit: Decodable, Hashable {
    let resource: String
    let window: String?
    let count: Int?
    let unlimited: Bool?
}

/// `GET /api/voices`.
struct VoicesPage: Decodable {
    let selected: String?
    let voices: [VoiceOption]
}

struct VoiceOption: Decodable, Hashable {
    let id: String
    let label: String
}

/// `GET /api/saved`: the folders, then every item.
struct SavedShelf: Decodable {
    let folders: [SavedFolder]
    let items: [SavedItem]
}

struct SavedFolder: Decodable, Hashable, Identifiable {
    let id: String
    let name: String
    let items: Int?
}

struct FolderAnswer: Decodable {
    let folder: SavedFolder
}

/// `GET /api/history`.
struct HistoryPage: Decodable {
    let items: [HistoryItem]
    let days: Int?
}

/// One heard episode: its question, length, surface and kept episode id.
struct HistoryItem: Decodable, Hashable {
    let query: String
    let minutes: Double
    let surface: String?
    let title: String?
    let context: String?
    let at: Double
    let episode: String?
    /// Where an unfinished episode was left, in seconds, and its real length
    /// once known (§998); 0 when it was finished, nil from an older server.
    let seconds: Double?
    let duration: Double?

    /// How long is left of one left part way; nil when there is nothing to
    /// carry on.
    var left: Double? {
        guard let at = seconds, at > 0 else { return nil }
        return max(0, whole - at)
    }

    var whole: Double { (duration ?? 0) > 0 ? duration ?? 0 : minutes * 60 }
}

/// `GET /api/vibes`.
struct VibesPage: Decodable {
    let vibes: [VibeRow]
    let folders: [SavedFolder]?
    let count: Int?
}

struct VibeRow: Decodable, Hashable, Identifiable {
    let id: Int
    let query: String
    let title: String?
    let minutes: Double?
    /// The vibed episode (§612): played by id, never written again.
    let episode: String?
    let at: Double?
    let folderId: String?
}

// MARK: - A vibe as a post (§547, `vibe-posts`)

extension FAMAPI {
    /// Somebody's vibes as posts, newest first (`GET /api/vibe/posts`); no
    /// handle is your own. `before` pages by the vibe's time.
    func vibePosts(handle: String, before: Double, limit: Int) async throws -> VibePostsPage {
        var items = [URLQueryItem(name: "limit", value: String(min(30, max(1, limit))))]
        if !handle.isEmpty { items.append(URLQueryItem(name: "handle", value: handle)) }
        if before > 0 { items.append(URLQueryItem(name: "before", value: String(before))) }
        return try await get("api/v1/vibe/posts", items, as: VibePostsPage.self)
    }

    /// Like a vibe's post, or take the like back (`POST /api/vibe/{id}/like`).
    func likeVibePost(_ id: Int, on: Bool) async throws -> VibeLikeAnswer {
        try await send("POST", "api/v1/vibe/\(id)/like", body: ["on": on], as: VibeLikeAnswer.self)
    }

    /// A vibe's replies, most liked first, each with its answers.
    func vibeReplies(_ id: Int) async throws -> VibeRepliesPage {
        try await get("api/v1/vibe/\(id)/replies", [], as: VibeRepliesPage.self)
    }

    /// Reply under a vibe, or answer a reply (`parent`); the server cuts
    /// the words to its own limit (`VibeReplyRequest`: 2000 here).
    func postVibeReply(_ id: Int, text: String, parent: Int) async throws -> VibeReply {
        let body: [String: Any] = ["text": Self.cut(text, 2000), "parent_id": max(0, parent)]
        return try await send("POST", "api/v1/vibe/\(id)/replies", body: body, as: VibeReply.self)
    }

    /// Like a reply under a vibe (`POST /api/vibe/replies/{id}/like`).
    func likeVibeReply(_ id: Int, on: Bool) async throws -> VibeLikeAnswer {
        try await send("POST", "api/v1/vibe/replies/\(id)/like", body: ["on": on], as: VibeLikeAnswer.self)
    }

    /// Your own reply, or any reply on your own vibe (`DELETE /api/vibe/replies/{id}`).
    func deleteVibeReply(_ id: Int) async throws -> Bool {
        try await send("DELETE", "api/v1/vibe/replies/\(id)", as: OK.self).ok
    }

    /// This listener watched one item of a friend's story (§803,
    /// `POST /api/story/view`): `kind` is "vibe" or "note".
    func viewStory(kind: String, id: Int) async throws {
        _ = try await send("POST", "api/v1/story/view", body: ["kind": kind, "id": id],
                           as: StoryViewCounted.self)
    }

    /// Who has watched one item of your own story (§803,
    /// `GET /api/story/viewers`), most recent first.
    func storyViewers(kind: String, id: Int) async throws -> [StoryWatcher] {
        let items = [URLQueryItem(name: "kind", value: kind), URLQueryItem(name: "id", value: String(id))]
        return try await get("api/v1/story/viewers", items, as: StoryViewersPage.self).viewers ?? []
    }

    /// Who has watched your vibe of an episode (§806,
    /// `GET /api/story/episode-viewers`): the player's "Seen by". Empty
    /// when you have not vibed it, or nobody has watched it yet.
    func episodeStoryViewers(_ ep: EpisodeKey) async throws -> [StoryWatcher] {
        let items = [URLQueryItem(name: "q", value: Self.cut(ep.query, 300)),
                     URLQueryItem(name: "minutes", value: Self.minutes(ep.minutes))]
        return try await get("api/v1/story/episode-viewers", items, as: StoryViewersPage.self).viewers ?? []
    }
}

/// `POST /api/story/view`'s answer.
struct StoryViewCounted: Decodable { let counted: Bool? }

/// `GET /api/story/viewers`: name, handle and picture - never an id.
struct StoryViewersPage: Decodable { let viewers: [StoryWatcher]? }

struct StoryWatcher: Decodable, Hashable, Identifiable {
    let name: String?
    let handle: String?
    let avatar: String?
    let at: Double?
    var id: String { (handle ?? "") + "|" + (name ?? "") + "|" + String(at ?? 0) }
}

/// `GET /api/vibe/posts`: whose vibes, whether they are yours, the posts
/// and whether there are more. Lenient: anything missing decodes empty.
struct VibePostsPage: Decodable {
    let person: VibePostPerson?
    let mine: Bool?
    let posts: [VibePost]?
    let more: Bool?
}

/// The poster: name, handle, picture and the E mark (§224). No id.
struct VibePostPerson: Decodable, Hashable {
    let name: String?
    let handle: String?
    let avatar: String?
    let explicit: Bool?
}

/// One vibe as a post (`SocialStore.vibe_posts` plus the picture and who
/// heard it).
struct VibePost: Decodable, Hashable, Identifiable {
    let id: Int
    let query: String
    let title: String?
    let minutes: Double?
    /// The vibed episode (§612): played by id, never written again.
    let episode: String?
    /// The moment it was vibed, which the post shows ("Vibed yesterday").
    let at: Double?
    let caption: String?
    /// The sentence the poster picked, and where it starts (or null).
    let line: VibePostLine?
    let likes: Int?
    let liked: Bool?
    let replies: Int?
    let topReply: VibeReply?
    let heard: VibePostHeard?
    let thumb: String?
    let topic: String?
}

/// `line`: the words, and where they start in seconds (null: no time).
struct VibePostLine: Decodable, Hashable {
    let text: String?
    let at: Double?
}

/// `heard`: how many friends heard the episode, and up to three faces.
struct VibePostHeard: Decodable, Hashable {
    let count: Int?
    let faces: [VibePostPerson]?
}

/// A reply under a vibe: the comments sheet's shape (`_comment_dict`),
/// with its answers under `replies` at the top level.
struct VibeReply: Decodable, Hashable, Identifiable {
    let id: Int
    let parentId: Int?
    let text: String?
    let at: Double?
    let name: String?
    let handle: String?
    let avatar: String?
    let explicit: Bool?
    let likes: Int?
    let liked: Bool?
    let mine: Bool?
    let replies: [VibeReply]?
}

/// `GET /api/vibe/{id}/replies`.
struct VibeRepliesPage: Decodable {
    let replies: [VibeReply]?
    let count: Int?
    let mine: Bool?
}

/// A like on a post or a reply: its count and state.
struct VibeLikeAnswer: Decodable {
    let id: Int?
    let likes: Int?
    let liked: Bool?
}

// MARK: - Following topics (§696, `rule:follow-topics`)
//
// The follow step ("What topics do you want to follow?"), the Made for you
// row drawn as topics are chosen, "Follow this?" after a search, and the
// first mix. Every field is optional (`old-clients`): an older server
// answers 404 and the screens say so or draw nothing.

extension FAMAPI {
    /// What the follow screen offers (`/api/follow/tree`): the general
    /// topics, the subjects under each, and what is under those.
    func followTree() async throws -> FollowTree {
        try await get("api/v1/follow/tree", [], as: FollowTree.self)
    }

    /// The Made for you tiles these choices would lead with, before they
    /// are saved (`/api/follow/preview`). Nothing is written or generated.
    func followPreview(interests: [String], topics: [String]) async throws -> [Tile] {
        let body: [String: Any] = ["interests": interests, "topics": topics]
        return try await send("POST", "api/v1/follow/preview", body: body,
                              as: FollowPreviewPage.self).topics ?? []
    }

    /// The one subject worth offering to follow after a search, or ""
    /// (`/api/follow/suggest`). `subject` is `/api/next`'s, when it has one.
    func followSuggest(query: String, subject: String) async throws -> String {
        try await get("api/v1/follow/suggest", [
            URLQueryItem(name: "q", value: String(query.prefix(300))),
            URLQueryItem(name: "subject", value: String(subject.prefix(80))),
        ], as: FollowSuggestion.self).topic ?? ""
    }

    /// Follow one more topic (`POST /api/follow`). `following` false means
    /// the list is full and nothing was kept.
    func followTopic(_ topic: String, symbol: String = "") async throws -> FollowTopicAnswer {
        var body: [String: Any] = ["topic": topic]
        if !symbol.isEmpty { body["symbol"] = symbol }
        return try await send("POST", "api/v1/follow", body: body, as: FollowTopicAnswer.self)
    }

    /// Stop following one topic (`/api/follow/remove`, §731): a lit star
    /// pressed again. `following` true means it is still followed through
    /// a wider choice ("Boston sports").
    func unfollowTopic(_ topic: String) async throws -> FollowTopicAnswer {
        try await send("POST", "api/v1/follow/remove", body: ["topic": topic], as: FollowTopicAnswer.self)
    }

    /// The team search beside the Sports rail (`/api/teams/search`, §731):
    /// the tree's seeded teams, no network behind it.
    func teamsSearch(_ q: String) async throws -> TeamSearchPage {
        try await get("api/v1/teams/search", [URLQueryItem(name: "q", value: q)], as: TeamSearchPage.self)
    }

    /// The stock search beside the Markets rail (`/api/markets/search`,
    /// §731): Tiingo's listings with their prices.
    func marketsSearch(_ q: String) async throws -> StockSearchPage {
        try await get("api/v1/markets/search", [URLQueryItem(name: "q", value: q)], as: StockSearchPage.self)
    }

    /// Explore's live rails (`loadLiveRails`, §726): Sports above Markets,
    /// read from the server's memory only. No `interests`: the server
    /// takes an account's own, as it does for every other call here.
    /// Scores and prices for a page already drawn (`/api/live/now`, §747).
    func liveNow(ids: [String]) async throws -> LiveNowPage {
        try await get("api/v1/live/now", [URLQueryItem(name: "ids", value: ids.prefix(60).joined(separator: ","))],
                      as: LiveNowPage.self)
    }

    /// A game's matchup page (§865): the card's own two names, as the web's
    /// `openMatchup` sends them. Memory only on the server, never a provider.
    func matchup(home: String, away: String) async throws -> MatchupPage {
        try await get("api/v1/live/matchup", [URLQueryItem(name: "home", value: home),
                                              URLQueryItem(name: "away", value: away)],
                      as: MatchupPage.self)
    }

    /// A price card's stock page (§887), by its ticker. Memory only on the
    /// server, never a provider.
    func stock(symbol: String) async throws -> StockPage {
        try await get("api/v1/live/stock", [URLQueryItem(name: "symbol", value: symbol)], as: StockPage.self)
    }

    func exploreLive() async throws -> ExploreLivePage {
        try await exploreLive(leagues: [])
    }

    /// The same under Explore's sport filter (§839): `leagues` is the
    /// picked league keys, comma-separated as the web sends them; none is
    /// All and sends no parameter.
    func exploreLive(leagues: [String]) async throws -> ExploreLivePage {
        let picked = leagues.isEmpty ? [] : [URLQueryItem(name: "leagues", value: leagues.joined(separator: ","))]
        return try await get("api/v1/explore/live", picked, as: ExploreLivePage.self)
    }

    /// "Popular on FAM" (`/api/follow/popular`, §735): offered subjects three
    /// or more accounts follow; empty on a young server or an older one.
    func followPopular() async throws -> [String] {
        try await get("api/v1/follow/popular", [], as: FollowPopularPage.self).topics ?? []
    }

    /// Who an invite link is from (`/api/invite/<code>`, §735); 404 when the
    /// code names nobody.
    func invite(_ code: String) async throws -> DoorInviter {
        // As it is: `request` encodes the path, and encoding it here first made
        // "-" into "%252D", which is nobody's (§1031).
        let page = try await get("api/v1/invite/" + code, [], as: InvitePage.self)
        return DoorInviter(code: page.code ?? code, name: page.name ?? (page.handle.map { "@" + $0 } ?? ""),
                           avatar: page.avatar ?? "", topics: page.topics ?? [])
    }

    /// The welcome screen after the first run's topics (the beta invite
    /// spec's phase 2, `/api/entry/welcome`): the inviter, made a friend if
    /// the claim did not already, and the first brief - the inviter's latest
    /// listen, else the day's top story. A POST because it may connect them.
    func entryWelcome() async throws -> EntryWelcome {
        try await send("POST", "api/v1/entry/welcome", as: EntryWelcome.self)
    }

    /// The invite code screen (phase 2, `/api/waitlist/invite`): an account
    /// in line with no inviter adds its friend's code, or the whole link.
    /// 404 for a code that names nobody; it never lets anybody in.
    func waitlistInvite(_ code: String) async throws -> WaitlistInviteAnswer {
        try await send("POST", "api/v1/waitlist/invite", body: ["code": String(code.prefix(200))],
                       as: WaitlistInviteAnswer.self)
    }

    /// An invite made for one friend (`/api/invite/named`, §1008): a link with
    /// nothing in it but a token. A name that cannot be shown, or too many in
    /// an hour, is refused with a sentence.
    func makeInvite(for name: String) async throws -> NamedInvite {
        try await send("POST", "api/v1/invite/named", body: ["first_name": name], as: NamedInvite.self)
    }

    /// The sender's events: `share_opened`, `shared` when the phone says it
    /// was sent, and `seen`. Nothing waits on them.
    func stampInvite(_ token: String, _ step: String) async {
        _ = try? await send("POST", "api/v1/invite/named/\(token)/step", body: ["step": step],
                            as: InviteStepAnswer.self)
    }

    /// This member's invite link (`/api/invite`, §735): the referral link while
    /// the waitlist runs, the app's invite door once it is off.
    func myInvite() async throws -> String {
        try await get("api/v1/invite", [], as: MyInvitePage.self).link ?? ""
    }

    /// The chosen topics as a first mix, "My topics" (`/api/follow/mix`):
    /// the server makes it once, and only for a listener with no mix.
    /// Returns whether one was made.
    @discardableResult
    func followMix() async throws -> Bool {
        try await send("POST", "api/v1/follow/mix", as: FollowMixAnswer.self).made ?? false
    }
}

/// `/api/entry/welcome` (phase 2). No listener id, ever.
struct EntryWelcome: Decodable {
    let inviter: EntryPerson?
    let friends: Bool?
    let brief: EntryBrief?
}

struct EntryPerson: Decodable, Equatable {
    let name: String?
    let handle: String?
    let avatar: String?

    /// The first word of the name, else the handle, else "Your friend".
    var first: String {
        let word = (name ?? "").split(separator: " ").first.map(String.init) ?? ""
        if !word.isEmpty { return word }
        if let h = handle, !h.isEmpty { return "@" + h }
        return "Your friend"
    }
}

/// The first brief: a kept episode, played by its id.
struct EntryBrief: Decodable, Equatable {
    /// "inviter" (their latest listen) or "top" (the day's top story).
    let source: String?
    let query: String
    let minutes: Double?
    let title: String?
    let episode: String?
    let picture: String?
}

/// `/api/waitlist/invite` (phase 2).
struct WaitlistInviteAnswer: Decodable {
    let ok: Bool?
    let inviter: EntryPerson?
}

/// `/api/follow/popular` (§735).
struct FollowPopularPage: Decodable {
    let topics: [String]?
}

/// `/api/invite/<code>` (§735): no listener id, ever.
struct InvitePage: Decodable {
    let name: String?
    let handle: String?
    let avatar: String?
    let topics: [String]?
    let code: String?
}

/// `/api/invite/named` (§1008).
struct NamedInvite: Decodable {
    let token: String
    let firstName: String?
    let link: String
}

struct InviteStepAnswer: Decodable {
    let ok: Bool?
}

/// `/api/invite` (§735).
struct MyInvitePage: Decodable {
    let code: String?
    let link: String?
}

/// `/api/follow/tree` (`topics.follow_tree`).
struct FollowTree: Decodable {
    let worlds: [FollowWorld]?
    /// The onboarding interests' drawings by lower-cased label (the category
    /// audit, `subject_icons.dress_follow_tree`); absent from older servers.
    var icons: [String: String]? = nil
    /// College Sports (§920): one circle for every school, each school's
    /// own sports under it. Absent from an older server, and then the
    /// college league circles are drawn as before.
    var college: CollegeSports? = nil
}

/// `/api/follow/tree`'s `college` (`college_sports.follow_block`).
struct CollegeSports: Decodable, Hashable {
    let label: String
    /// Every name the college league circles it replaces go by, folded
    /// (`CollegeSports.fold`): those circles are hidden.
    var replacesLabels: [String]? = nil
    let sports: [CollegeSport]
    let groups: [CollegeGroup]

    /// The server's `_fold`: lower case, apostrophes dropped, every other
    /// run of symbols a space.
    static func fold(_ s: String) -> String {
        let lower = s.lowercased().replacingOccurrences(of: "\u{2019}", with: "")
            .replacingOccurrences(of: "'", with: "")
        return lower.components(separatedBy: CharacterSet.alphanumerics.union(CharacterSet(charactersIn: "&")).inverted)
            .filter { !$0.isEmpty }.joined(separator: " ")
    }
}

struct CollegeSport: Decodable, Hashable {
    let key: String
    let label: String
    let short: String
    /// The topic a follow with no school is saved as ("College Football").
    let national: String
    /// How a school's topic ends: "Alabama" + " " + "softball".
    let word: String
}

struct CollegeGroup: Decodable, Hashable {
    let label: String
    let schools: [CollegeSchool]
}

struct CollegeSchool: Decodable, Hashable {
    let id: String
    let school: String
    let nickname: String
    let displayName: String
    let initials: String
    /// The sports it plays, in the data file's order.
    let sports: [String]
    /// Every name search finds it by, folded.
    var names: [String]? = nil
    var logo: String? = nil
}

/// One general topic: "Sports", "News & politics", ... in the server's order.
struct FollowWorld: Decodable, Identifiable, Hashable {
    let id: String
    let label: String
    let subtopics: [FollowSubject]?
}

/// A subject under a general topic, and everything beneath it.
struct FollowSubject: Decodable, Hashable {
    let label: String
    let more: [FollowLeaf]?
    /// Our key when the subject is a league ("nfl", §830,
    /// `team_logos.dress_follow_tree`); absent otherwise.
    var league: String? = nil
    /// The league's own mark, where one is kept.
    var logo: String? = nil
    /// "dark" when the mark is pale and keeps the dark circle, else "light".
    var logoGround: String? = nil
    /// The drawing the server names for it (§896, `subject_icons`).
    var icon: String? = nil
}

/// Something under a subject: a league, a team. Its label is what is followed.
struct FollowLeaf: Decodable, Hashable {
    let label: String
    /// The league a team sits in (§747), for the picker's league chips;
    /// absent on a subject's own children.
    var under: String? = nil
    /// A team's approved logo, read in its league (§822,
    /// `episode_logos.dress_follow_tree`); absent where there is none.
    var logo: String? = nil
    /// Our key when this entry is itself a league (§830).
    var league: String? = nil
    /// "dark" when its mark is pale and keeps the dark circle (§830).
    var logoGround: String? = nil
    /// The drawing the server names for it (§896, `subject_icons`).
    var icon: String? = nil
    /// 12.14.26: a college side's conference in this league ("Pac-12"),
    /// and that conference's place in the league's order.
    var conference: String? = nil
    var conferenceRank: Int? = nil
}

/// `POST /api/follow/preview`.
struct FollowPreviewPage: Decodable {
    let topics: [Tile]?
}

/// `GET /api/follow/suggest`.
struct FollowSuggestion: Decodable {
    let topic: String?
}

/// `POST /api/follow`.
struct FollowTopicAnswer: Decodable {
    let topics: [String]?
    let following: Bool?
}

/// `POST /api/follow/mix`: only whether one was made is read.
struct FollowMixAnswer: Decodable {
    let made: Bool?
}

/// `/api/auth/find-account`'s answer (§961): the one sentence it says.
struct FoundAccount: Decodable {
    let detail: String
}
