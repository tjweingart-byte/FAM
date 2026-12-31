import SwiftUI
import UIKit

// The two doors (§735, the owner's Round 2 onboarding), on the iPhone: the
// web's `Onboarding` (static/index.html, "THE TWO DOORS") over the same
// endpoints. A fresh download: the promise, then pick topics, free ears and
// the account; an invite link (`/app?invite=<code>`): the inviter, then the
// account. Signed in, every door goes on the same way: Who are you? (the
// first run's own profile form, `IdentityView(.firstRun)`, with no Skip),
// then - where they are still owed - topics and free ears, then dailyFAM.
//
// Where the iPhone differs from the web, on purpose:
// * No alerts step: the iPhone has no notifications yet
//   (`MixesModel.iPhoneLater`), and the web asks only where it can tell -
//   a step with nothing behind it is worse than none (`no-dead-controls`).
//   The free ears still set the daily reminder's time for a browser.
// * While the waitlist runs, Get Started and an invite are the waitlist's
//   join (`AuthView(making: true)`), as the web's door goes straight to its
//   account step (§743).
// * A pick's icon springs into the tray rather than arcing to it.

/// A free ear: when they have one (01-S4).
struct DoorMoment: Identifiable, Hashable {
    let id: String
    let emoji: String
    let label: String
    let at: String
}

/// A label the follow tree offers, and what it is under.
struct DoorLabel: Hashable {
    let label: String
    let under: String
}

/// One topic picked: what is followed, its heading, its line icon.
struct DoorPick: Hashable {
    let label: String
    let kicker: String
    let icon: String
}

/// The inviter an invite link names (`/api/invite/<code>`).
struct DoorInviter: Equatable {
    let code: String
    let name: String
    let avatar: String
    let topics: [String]
    var first: String {
        let word = name.split(separator: " ").first.map(String.init) ?? ""
        return word.isEmpty ? "A friend" : word
    }
}

/// One run through a door: what was picked and where it has got to. Held by
/// the app (`AppModel.door`) because a run outlives a screen: the account
/// is made signed out and the run carries on signed in.
@MainActor
final class DoorModel: ObservableObject {
    enum Flow: Equatable { case fresh, invite, member }
    enum Step: String, Equatable { case topics, moments, account, profile }

    @Published var flow: Flow = .fresh
    @Published var picks: [DoorPick] = []
    /// Moment id -> "HH:MM".
    @Published var moments: [String: String] = [:]
    @Published var inviter: DoorInviter?
    /// Whether the guest half (topics and free ears before the account) is done.
    var guestStepsDone = false
    /// A member's saved topics were read: only then may the run's list
    /// replace them (a failed read must not erase them, as on the web).
    var memberRead = false
    /// The flow of the run that just ended on the welcome screen (§959): its
    /// marks, and where the welcome screen's back returns. nil otherwise.
    private(set) var finished: Flow?
    /// Back from the welcome screen (§959): the signed-in topics read the
    /// saved list again rather than starting empty (`DoorSignedIn.begin`).
    var returning = false
    /// A member's saved topics' stored ids by their label (review, §747,
    /// the web's `storedIds`): saving the label in the id's place would turn
    /// a catalogue entry into typed words.
    var storedIDs: [String: String] = [:]
    /// The follow tree and FAM's popular list, read once.
    @Published var tree: [FollowWorld] = [] {
        didSet {
            teamLogos = Self.logos(in: tree)
            darkGrounds = Self.darkGrounds(in: tree)
            treeIcons = Self.icons(in: tree).merging(catalogueIcons) { own, _ in own }
        }
    }
    /// The onboarding interests' drawings, named by the server beside the
    /// tree (`icons`): the tree's own name wins where both have one.
    private var catalogueIcons: [String: String] = [:]
    /// College Sports (§920): every school and its own sports, from the
    /// tree's `college`. nil from an older server: the college league
    /// circles are drawn as they were.
    @Published var college: CollegeSports? {
        didSet { collegeIndex = Self.index(college) }
    }
    /// What College Sports draws, by folded name.
    struct CollegeIndex {
        var schools: [String: CollegeSchool] = [:]
        /// A picked topic -> (school id, "" for national; sport key).
        var topics: [String: (id: String, sport: String)] = [:]
        /// The old circles' names and the schools as they listed them:
        /// hidden from the circles and from search.
        var hidden: Set<String> = []
        var oldNames: Set<String> = []
    }
    private(set) var collegeIndex = CollegeIndex()
    static let nationalID = "__national"

    private static func index(_ c: CollegeSports?) -> CollegeIndex {
        var out = CollegeIndex()
        guard let c else { return out }
        out.hidden = Set((c.replacesLabels ?? []).map(CollegeSports.fold))
        for s in c.sports { out.topics[CollegeSports.fold(s.national)] = ("", s.key) }
        for g in c.groups {
            for school in g.schools {
                out.schools[school.id] = school
                out.oldNames.insert(CollegeSports.fold(school.displayName))
                for k in school.sports {
                    if let sp = c.sports.first(where: { $0.key == k }) {
                        out.topics[CollegeSports.fold("\(school.school) \(sp.word)")] = (school.id, k)
                    }
                }
            }
        }
        return out
    }

    /// One sport a College Sports row offers: the topic it is saved as and
    /// what the row says.
    struct CollegeItem: Hashable {
        let topic: String
        let label: String
    }

    /// The topic a (school, sport) follow is saved as: "Alabama softball"
    /// (`college_sports.topic`); a national follow is the sport's own name.
    func collegeTopics(_ id: String) -> [CollegeItem] {
        guard let c = college else { return [] }
        if id == Self.nationalID { return c.sports.map { CollegeItem(topic: $0.national, label: $0.label) } }
        guard let school = collegeIndex.schools[id] else { return [] }
        return school.sports.compactMap { k in
            c.sports.first { $0.key == k }.map { CollegeItem(topic: "\(school.school) \($0.word)", label: $0.label) }
        }
    }
    /// Which school (or national, "") a picked label is, if any.
    func collegeOf(_ label: String) -> String? {
        guard college != nil, let hit = collegeIndex.topics[CollegeSports.fold(label)] else { return nil }
        return hit.id.isEmpty ? Self.nationalID : hit.id
    }
    func collegeCount(_ id: String) -> Int { collegeTopics(id).filter { picked($0.topic) }.count }
    /// A label College Sports stands in for: hidden from the circles.
    func collegeReplaced(_ label: String) -> Bool {
        guard college != nil else { return false }
        let k = CollegeSports.fold(label)
        return collegeIndex.hidden.contains(k) || collegeIndex.oldNames.contains(k)
    }
    /// Hidden from search: the schools as the old circles listed them, and
    /// an old circle's name that is not a national follow.
    func collegeOld(_ label: String) -> Bool {
        guard college != nil else { return false }
        let k = CollegeSports.fold(label)
        return collegeIndex.oldNames.contains(k) || (collegeIndex.hidden.contains(k) && collegeIndex.topics[k] == nil)
    }
    /// A school's chip in the tray was tapped: the picker opens it.
    @Published var collegeFocus: String?
    /// The school row the shell scrolls to once it is drawn open.
    @Published var collegeScroll: String?

    /// The labels whose league mark is pale and keeps the dark circle
    /// (§830, `logo_ground`); every other mark sits on the light disc.
    private(set) var darkGrounds: Set<String> = []

    private static func darkGrounds(in tree: [FollowWorld]) -> Set<String> {
        var out = Set<String>()
        for w in tree {
            for sub in w.subtopics ?? [] {
                if sub.logoGround == "dark" { out.insert(sub.label.lowercased()) }
                for m in sub.more ?? [] where m.logoGround == "dark" { out.insert(m.label.lowercased()) }
            }
        }
        return out
    }
    /// Each team's approved logo by its lowercased label (§822, the web's
    /// `logoOf`): read once per tree, the first a label is listed with.
    private(set) var teamLogos: [String: String] = [:]

    private static func logos(in tree: [FollowWorld]) -> [String: String] {
        var map: [String: String] = [:]
        for w in tree {
            for sub in w.subtopics ?? [] {
                // A league's own mark sits on the subject itself (§830).
                if let logo = sub.logo, !logo.isEmpty, map[sub.label.lowercased()] == nil {
                    map[sub.label.lowercased()] = logo
                }
                for m in sub.more ?? [] {
                    guard let logo = m.logo, !logo.isEmpty else { continue }
                    let key = m.label.lowercased()
                    if map[key] == nil { map[key] = logo }
                }
            }
        }
        return map
    }

    /// A team's logo, "" for anything without one.
    func logoOf(_ label: String) -> String { teamLogos[label.lowercased()] ?? "" }

    /// The drawing the server names for every entry (§896, `icon`), by its
    /// lowercased label, the first it is listed with.
    private(set) var treeIcons: [String: String] = [:]

    private static func icons(in tree: [FollowWorld]) -> [String: String] {
        var map: [String: String] = [:]
        for w in tree {
            for sub in w.subtopics ?? [] {
                if let i = sub.icon, !i.isEmpty, map[sub.label.lowercased()] == nil { map[sub.label.lowercased()] = i }
                for m in sub.more ?? [] {
                    if let i = m.icon, !i.isEmpty, map[m.label.lowercased()] == nil { map[m.label.lowercased()] = i }
                }
            }
        }
        return map
    }

    /// A subject's drawing: the server's (§896), else the word list's for a
    /// typed topic the tree does not hold, else its tab's.
    func iconFor(_ label: String, world: String) -> String {
        if let named = treeIcons[label.lowercased()], SubjectIcons.names.contains(named) { return named }
        return Self.icon(label, world: world)
    }
    @Published var popular: [String] = []

    static let allMoments: [DoorMoment] = [
        DoorMoment(id: "coffee", emoji: "\u{2615}", label: "Morning coffee", at: "06:30"),
        DoorMoment(id: "drive", emoji: "\u{1F697}", label: "The drive", at: "07:45"),
        DoorMoment(id: "walk", emoji: "\u{1F6B6}", label: "A walk or workout", at: "12:00"),
        DoorMoment(id: "dinner", emoji: "\u{1F373}", label: "Cooking dinner", at: "18:00"),
        DoorMoment(id: "winding", emoji: "\u{1F319}", label: "Winding down", at: "21:00"),
    ]

    /// The steps of this flow, in order, as the bars count them. "When do
    /// you have a free ear?" is no step of any of them: it is asked after
    /// the first listen (the beta invite spec's phase 2, the owner 12.16:
    /// "topics before listen", "alerts after listen"), by `FreeEarsSheet`.
    var steps: [Step] { Self.steps(for: flow) }

    /// Each flow's steps; one list, so the header cannot disagree with the
    /// run (F3, §959).
    static func steps(for flow: Flow) -> [Step] {
        switch flow {
        case .fresh: return [.topics, .account, .profile]
        case .invite: return [.account, .profile, .topics]
        case .member: return [.profile, .topics]
        }
    }

    /// Every run starts empty: nothing of one person's picks is carried to
    /// the next on this phone (§735's review).
    func reset(_ flow: Flow, inviter: DoorInviter? = nil) {
        self.flow = flow
        self.inviter = inviter
        picks = []
        moments = [:]
        guestStepsDone = false
        memberRead = false
        storedIDs = [:]
        finished = nil
        returning = false
        if let inviter {
            for t in inviter.topics where !picked(t) { picks.append(entry(t)) }
        }
    }

    func picked(_ label: String) -> Bool {
        picks.contains { $0.label.lowercased() == label.lowercased() }
    }

    func toggle(_ label: String, kicker: String = "", world: String = "") {
        if picked(label) {
            picks.removeAll { $0.label.lowercased() == label.lowercased() }
        } else {
            settleUnclear(label)
            picks.append(entry(label, kicker: kicker, world: world))
            UIImpactFeedbackGenerator(style: .light).impactOccurred()
        }
    }

    /// "Giants" followed as words, asked about once and only in Settings'
    /// Topics you follow (§1032): set by `TopicsEditorView`, else empty.
    var unclear: [UnclearFollow] = []

    /// Picking one of the teams takes the bare name's place (`settleUnclear`).
    private func settleUnclear(_ label: String) {
        let want = label.lowercased()
        for u in unclear where u.teams.contains(where: { $0.name.lowercased() == want }) {
            picks.removeAll { $0.label.lowercased() == u.topic.lowercased() }
        }
    }

    func entry(_ label: String, kicker: String = "", world: String = "") -> DoorPick {
        let place = placeOf(label)
        let k = kicker.isEmpty ? (place.kicker.isEmpty ? "Topic" : place.kicker) : kicker
        return DoorPick(label: label, kicker: k, icon: iconFor(label, world: world.isEmpty ? place.world : world))
    }

    /// A label's heading and general topic, from the tree.
    func placeOf(_ label: String) -> (kicker: String, world: String) {
        let want = label.lowercased()
        for w in tree {
            for sub in w.subtopics ?? [] {
                if sub.label.lowercased() == want { return (w.label, w.id) }
                if (sub.more ?? []).contains(where: { $0.label.lowercased() == want }) { return (sub.label, w.id) }
            }
        }
        return ("", "")
    }

    /// Every label the tree offers, with what it is under.
    var allLabels: [DoorLabel] {
        var seen = Set<String>()
        var out: [DoorLabel] = []
        for w in tree {
            for sub in w.subtopics ?? [] {
                let here = [DoorLabel(label: sub.label, under: w.label)]
                    + (sub.more ?? []).map { DoorLabel(label: $0.label, under: sub.label) }
                for item in here where !seen.contains(item.label.lowercased()) {
                    seen.insert(item.label.lowercased())
                    out.append(item)
                }
            }
        }
        return out
    }

    /// The tab's own drawing, as `subject_icons.WORLDS` names it (§896).
    static let worldIcons = ["sports": "trophy", "world": "globe", "tech": "chip", "money": "chart",
                             "culture": "palette", "business": "briefcase", "health": "pulse",
                             "science": "atom", "local": "pin"]
    static let worldTabs = ["sports": "Sports", "world": "News", "tech": "Tech", "money": "Markets",
                            "culture": "Culture", "business": "Business", "health": "Health",
                            "science": "Science"]
    /// The web's `WORD_ICONS`, in its order (§830: each sport its own
    /// drawing, the most particular first).
    private static let wordIcons: [(String, String)] = [
        ("baseball|\\bmlb\\b|world series|padres|yankees|dodgers", "baseball"),
        ("basketball|\\bnba\\b|wnba|euroleague|march madness|draft prospect", "basketball"),
        ("hockey|\\bnhl\\b|stanley cup", "hockey"), ("golf|\\bpga\\b|masters|major championship", "golf"),
        ("tennis|australian open|french open|roland garros|wimbledon|\\batp\\b|\\bwta\\b", "tennis"), ("cricket|indian premier", "cricket"),
        ("rugby|six nations", "rugby"), ("fantasy", "trophy"),
        ("american football|\\bnfl\\b|super bowl|quarterback|college football", "football"),
        ("soccer|football|premier league|la liga|bundesliga|serie a|ligue 1|champions league|\\bmls\\b|major league soccer|world cup|uefa|transfer window", "ball"),
        ("boxing|combat|martial|\\bufc\\b|\\bmma\\b|wrestl", "boxing"), ("cycl|tour de france", "bike"),
        ("horse|derby|equestrian", "horse"), ("olympi|paralympi", "rings"), ("swim|diving", "swim"),
        ("track and field|athletics|marathon|running", "shoe"), ("volleyball", "volleyball"),
        ("pickleball|paddle", "paddle"), ("\\bski(ing)?\\b|snowboard|winter sport|skating", "snow"),
        ("motorsport|formula|nascar|indycar|\\bf1\\b|racing", "car"), ("college|ncaa|high school", "cap"),
        ("world record|trophy|championship", "trophy"), ("betting|odds|salary", "coin"),
        ("athletic training|injur", "pulse"), ("sports media|broadcast", "mic"),
        ("ownership|franchise|stadium|contract|trade deadline", "briefcase"),
        ("film|movie|cinema", "film"),
        // Whole words only (§896), as the web's.
        ("music|\\bsongs?\\b|\\balbums?\\b", "note"), ("\\bbooks?\\b|\\bnovels?\\b", "book"),
        ("\\bfood|\\bcook|\\bchefs?\\b|\\bwine\\b|restaurant", "chef"),
        ("\\bspace\\b|\\brockets?\\b|\\bnasa\\b", "rocket"), ("artificial|\\bai\\b", "sparkles"),
        ("software|\\btech\\b", "chip"), ("\\bgames?\\b|\\bgaming\\b", "gamepad"),
        ("\\bmarkets?\\b|\\bstocks?\\b|econom|\\bfinance\\b|\\bbank|\\brates?\\b|\\bmoney\\b", "chart"),
        ("weather|\\bstorms?\\b", "storm"),
        ("\\belections?\\b|politic|\\bvot(e|es|ing)\\b", "vote"), ("health|medic|mental", "stethoscope"),
        ("\\btravel", "luggage"), ("\\bairlines?\\b", "plane"),
        ("real estate|housing|\\bhomes?\\b", "home"), ("\\bcars?\\b|\\bmotor|automo", "car"),
        ("\\b(pets?|dogs?|cats?|wildlife|animals?)\\b", "paw"),
        ("climate|environment", "leaf"), ("\\blocal\\b|\\bnews\\b$", "pin"),
    ]
    static func icon(_ label: String, world: String) -> String {
        let l = label.lowercased()
        for (pattern, name) in wordIcons where l.range(of: pattern, options: .regularExpression) != nil {
            return name
        }
        return worldIcons[world] ?? "news"
    }

    /// The tree and the popular list (`/api/follow/tree`, `/api/follow/popular`).
    func load(_ api: FAMAPI) async {
        if tree.isEmpty, let t = try? await api.followTree() {
            catalogueIcons = t.icons ?? [:]
            tree = t.worlds ?? []
            college = t.college
            // Every school's logo warmed now, not row by row (§920, PLAN
            // 3.5): a second open draws them from disk.
            let urls = (t.college?.groups ?? []).flatMap(\.schools).compactMap { s -> URL? in
                guard let logo = s.logo, !logo.isEmpty else { return nil }
                return api.picture(EpisodeLogo.small(logo))
            }
            LogoStore.shared.prefetch(urls)
        }
        if popular.isEmpty, let p = try? await api.followPopular() { popular = p }
    }

    /// The end of the run (`arrive`/`save`): the topics, intro done, the
    /// first playlist - then the welcome screen and its first brief (phase
    /// 2), or straight into dailyFAM for an account that had finished its
    /// first run on another phone (`welcome: false`). An account that
    /// already followed things keeps them, plus these; one whose list could
    /// not be read is not written over. The free ears come after the first
    /// listen (`FreeEarsSheet`).
    func arrive(_ model: AppModel, welcome: Bool = true) async {
        let api = model.api
        let labels = picks.map(\.label)
        var body: [String: Any] = ["intro_done": true]
        // Saved topics read first (a member's run, or any run come back from
        // the welcome screen, §959): the run's list is the whole answer, so
        // a pick taken out on the way back stays out.
        if memberRead {
            body["topics"] = labels.map { storedIDs[$0.lowercased()] ?? $0 }
        } else if let prefs = try? await api.preferences(), prefs.saved == true {
            let existing = prefs.topics ?? []
            let have = Set(existing.map { $0.lowercased() })
            body["topics"] = existing + labels.filter { !have.contains($0.lowercased()) }
        }
        // Only the topics are waited for: the rails are drawn from them.
        _ = await model.you.savePreference(body)
        if !labels.isEmpty { Task { _ = try? await api.followMix() } }
        saveMoments(api)
        model.forgetInvite()
        let run = flow
        if welcome {
            model.toWelcome()
        } else {
            model.finishEntry()
        }
        reset(.fresh)
        if welcome { finished = run }
    }

    /// The welcome screen's back (§959, the spec's table): to the run's
    /// last step - the topics, or "Who are you?" for a fresh download, whose
    /// topics came before its account. The topics and `intro_done` are
    /// already saved: the topics step reads them again (`returning`), and
    /// saving the same list twice is the same list. Quitting on the welcome
    /// screen and reopening still goes straight in, as before.
    func backFromWelcome(_ model: AppModel) {
        guard let run = finished else { return }
        flow = run
        finished = nil
        if run == .fresh {
            // Its topics are done; "Who are you?" then arrives again at once.
            guestStepsDone = true
            model.entry = .identity
        } else {
            returning = true
            model.entry = .interests
        }
    }

    /// The free ears as the daily reminder's time, and the listener's zone
    /// (`/api/push/prefs`). Not waited for.
    func saveMoments(_ api: FAMAPI) {
        let chosen = moments
        let picked: [[String: String]] = Self.allMoments.compactMap { m in
            chosen[m.id].map { ["id": m.id, "at": $0] }
        }
        var push: [String: Any] = ["tz": FAMAPI.listenerZone]
        if !picked.isEmpty { push["moments"] = picked }
        let pushBody = push
        Task { _ = try? await api.savePushPrefs(pushBody) }
    }
}

// MARK: - The shell

/// The header (back, step bars, Skip), a page, and the dock (the tray, the
/// button, the link). Dark in either theme, as the deck draws it.
struct DoorShell<Page: View>: View {
    @ObservedObject var door: DoorModel
    let step: DoorModel.Step?
    var back: (() -> Void)?
    var skip: (() -> Void)?
    /// The big button's own action by another route (D4, §959): passed only
    /// when the step may go on; it then takes Skip's corner.
    var forward: (() -> Void)?
    var showTray = false
    let primary: String
    var primaryDisabled = false
    var working = false
    let onPrimary: () -> Void
    var secondary: String?
    var onSecondary: (() -> Void)?
    /// Settings' "Topics you follow" (§747): one step, so no bars and no Skip.
    var editing = false
    @ViewBuilder var page: () -> Page

    var body: some View {
        VStack(spacing: 0) {
            if let step {
                // One header for every first-run screen (D3, §959).
                FirstRunHeader(steps: door.steps, at: door.steps.firstIndex(of: step),
                               back: back, forward: forward, skip: skip, editing: editing)
                    .animation(.easeOut(duration: 0.15), value: forward == nil)
            }
            ScrollViewReader { proxy in
                ScrollView { page().padding(.horizontal, 22).padding(.top, 6).padding(.bottom, 18) }
                    .scrollDismissesKeyboard(.interactively)
                    // A school's tray chip opens its row (§920): brought to the middle.
                    .onChange(of: door.collegeScroll) { _, id in
                        guard let id else { return }
                        withAnimation(.easeOut(duration: 0.3)) { proxy.scrollTo("cs-" + id, anchor: .center) }
                        door.collegeScroll = nil
                    }
            }
            VStack(spacing: 0) {
                if showTray && !door.picks.isEmpty { DoorTray(door: door, picks: door.picks, logos: door.teamLogos) }
                Button(action: onPrimary) {
                    ZStack {
                        if working { ProgressView().tint(FAMColor.ink) } else { Text(primary) }
                    }
                }
                .buttonStyle(EntryButtonStyle(primary: true))
                .opacity(primaryDisabled ? 0.4 : 1)
                .disabled(primaryDisabled || working)
                .animation(.easeOut(duration: 0.15), value: primaryDisabled)
                if let secondary, let onSecondary {
                    Button(secondary, action: onSecondary)
                        .font(FAMFont.body(13, .semibold))
                        .foregroundStyle(FAMColor.text)
                        .frame(maxWidth: .infinity, minHeight: 44)
                        .padding(.top, 4)
                }
            }
            .padding(.horizontal, 22)
            .padding(.top, 8)
            .padding(.bottom, 12)
        }
        .background(DoorBackground().ignoresSafeArea())
        .environment(\.colorScheme, .dark)
        // The edges swipe back and forward, as the header's buttons (D6).
        .firstRunSwipes(back: step == nil ? nil : back, forward: step == nil ? nil : forward,
                        enabled: !working && !editing,
                        // The free ears' sheet and Settings' topics: escape closes them.
                        escapes: step != nil && !editing)
    }
}

/// #2A2733 with a copper glow, as the deck draws every page.
struct DoorBackground: View {
    var body: some View {
        ZStack {
            Color(hex: 0x2A2733)
            RadialGradient(colors: [Color(hex: 0xE0B563).opacity(0.13), .clear],
                           center: .init(x: 0.85, y: 0.05), startRadius: 0, endRadius: 360)
        }
    }
}

/// The picked icons, a slot each, and the next empty one dashed (G7).
/// College Sports picks share one chip per school (§920, PLAN 3.4: five
/// Alabama sports are one Alabama chip); a tap on it opens that school.
struct DoorTray: View {
    @ObservedObject var door: DoorModel
    let picks: [DoorPick]
    /// The tree's team logos (`DoorModel.teamLogos`): a picked team's slot
    /// wears its logo, the glyph back if the file fails (§822, `trayHTML`).
    var logos: [String: String] = [:]

    private struct Slot: Hashable {
        let key: String
        let pick: DoorPick
        let school: String?
    }

    private var slots: [Slot] {
        var seen = Set<String>(), out: [Slot] = []
        for p in picks {
            let school = door.collegeOf(p.label)
            let key = school.map { "cs-" + $0 } ?? p.label.lowercased()
            if seen.insert(key).inserted { out.append(Slot(key: key, pick: p, school: school)) }
        }
        return out
    }

    var body: some View {
        let shown = slots
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                ForEach(shown, id: \.key) { slot in
                    if let id = slot.school {
                        Button { door.collegeFocus = id } label: {
                            if id == DoorModel.nationalID {
                                SubjectIcon(name: "football", size: 18)
                                    .foregroundStyle(DoorIconGradient.picked)
                                    .frame(width: 34, height: 34)
                                    .background(FAMColor.surface, in: Circle())
                            } else {
                                SchoolLogo(school: door.collegeIndex.schools[id], side: 34)
                            }
                        }
                        .buttonStyle(.plain)
                        .transition(.scale(scale: 0.8).combined(with: .opacity))
                        .accessibilityLabel(id == DoorModel.nationalID ? "College Sports"
                                            : (door.collegeIndex.schools[id]?.displayName ?? slot.pick.label))
                        .accessibilityHint("Shows its sports")
                    } else {
                        TeamLogoIcon(logo: logos[slot.pick.label.lowercased()] ?? "", side: 34) {
                            SubjectIcon(name: slot.pick.icon, size: 18)
                                .foregroundStyle(DoorIconGradient.picked)
                                .frame(width: 34, height: 34)
                                .background(FAMColor.surface, in: RoundedRectangle(cornerRadius: 10))
                        }
                        .transition(.scale(scale: 0.8).combined(with: .opacity))
                        .accessibilityLabel(slot.pick.label)
                    }
                }
                ForEach(0..<max(1, 5 - shown.count), id: \.self) { _ in
                    RoundedRectangle(cornerRadius: 10)
                        .strokeBorder(FAMColor.borderStrong, style: StrokeStyle(lineWidth: 1.5, dash: [4, 3]))
                        .frame(width: 34, height: 34)
                }
            }
            .animation(.spring(response: 0.35, dampingFraction: 0.7), value: picks)
        }
        .padding(.bottom, 10)
    }
}

/// G5: each headline line rises out of its own mask, 80 ms apart; the last
/// word in copper. With Reduce Motion the lines only fade.
struct DoorHeadline: View {
    let lines: [String]
    var copperLast = false
    var size: CGFloat = 27
    var center = false
    @Environment(\.accessibilityReduceMotion) private var reduce
    @State private var shown = false

    var body: some View {
        VStack(alignment: center ? .center : .leading, spacing: 0) {
            ForEach(lines.indices, id: \.self) { i in
                Text(lines[i])
                    .font(FAMFont.heading(size, .bold))
                    .foregroundStyle(copperLast && i == lines.count - 1 ? FAMColor.copper : FAMColor.text)
                    .offset(y: shown || reduce ? 0 : size * 1.2)
                    .opacity(reduce ? (shown ? 1 : 0) : 1)
                    .frame(maxWidth: .infinity, alignment: center ? .center : .leading)
                    .clipped()
                    .animation(reduce ? .linear(duration: 0.15)
                               : .timingCurve(0.32, 0.72, 0, 1, duration: 0.3).delay(0.12 + Double(i) * 0.08),
                               value: shown)
            }
        }
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isHeader)
        .padding(.vertical, 8)
        .onAppear { shown = true }
    }
}

// MARK: - The front of the door (signed out)

/// Signed out: the promise (01-S2) or an invite's inviter (06-S1), then the
/// guest's steps. Log In and the waitlist's join are `FrontDoorView`'s.
struct DoorFront: View {
    @EnvironmentObject private var model: AppModel
    @ObservedObject var door: DoorModel
    let signUp: () -> Void
    let logIn: () -> Void
    @State private var page: DoorModel.Step?
    @State private var askingCode = false
    /// The last move went back (§959): pages come in from the leading edge.
    @State private var backward = false

    var body: some View {
        ZStack {
            switch page {
            case nil:
                if let inviter = door.inviter, door.flow == .invite {
                    InviterPage(inviter: inviter, join: { start(.invite) }, logIn: logIn)
                        .transition(Self.slide(back: backward))
                } else {
                    PromisePage(getStarted: { start(.fresh) }, invite: { askingCode = true }, logIn: logIn)
                        .transition(Self.slide(back: backward))
                }
            case .topics?, .moments?:
                // No free ears before the account (phase 2): they follow
                // the first listen.
                DoorTopicsStep(door: door, back: { go(nil) }, next: { go(.account) })
                    .transition(Self.slide(back: backward))
            case .account?, .profile?:
                DoorAccountStep(door: door, back: { go(door.flow == .invite ? nil : .topics) })
                    .transition(Self.slide(back: backward))
            }
        }
        .task { await openInvite() }
        .onChange(of: model.inviteCode) { _, _ in Task { await openInvite() } }
        .sheet(isPresented: $askingCode) {
            InviteCodeSheet { code in
                askingCode = false
                model.noteInvite(code)
            }
            .presentationDetents([.height(280)])
            .environment(\.colorScheme, .dark)
        }
    }

    /// G2: the page pushes in from the right, 340 ms; Reduce Motion fades.
    static let push = AnyTransition.asymmetric(
        insertion: .move(edge: .trailing).combined(with: .opacity),
        removal: .move(edge: .leading).combined(with: .opacity))

    /// Back is the push reversed, in from the leading edge (§959); Reduce
    /// Motion fades either way.
    static func slide(back: Bool) -> AnyTransition {
        if Motion.reduced { return .opacity }
        return back ? .asymmetric(insertion: .move(edge: .leading).combined(with: .opacity),
                                  removal: .move(edge: .trailing).combined(with: .opacity))
                    : push
    }

    private func start(_ flow: DoorModel.Flow) {
        Task {
            // While the waitlist runs, joining is the waitlist's
            // (`waitlist-gate`), an invite's code as its referral.
            if await model.knowWaitlist() {
                if flow == .invite { model.keepReferral(door.inviter?.code ?? model.inviteCode) }
                signUp()
                return
            }
            if flow == .fresh { door.reset(.fresh) }
            go(door.steps.first)
        }
    }

    private func go(_ next: DoorModel.Step?) {
        // A fast double tap or swipe never moves twice (shared, §959).
        guard FirstRunPace.allow() else { return }
        if next == .account { door.guestStepsDone = true }
        let order = { (s: DoorModel.Step?) in s.flatMap { door.steps.firstIndex(of: $0) } ?? -1 }
        let back = order(next) < order(page)
        if back != backward {
            // The page on screen takes the new direction before it leaves,
            // so it goes out the way the next one comes in.
            backward = back
            DispatchQueue.main.async { move(next) }
        } else {
            move(next)
        }
    }

    private func move(_ next: DoorModel.Step?) {
        withAnimation(.timingCurve(0.32, 0.72, 0, 1, duration: 0.34)) { page = next }
    }

    /// An invite a link or the code sheet carried: its inviter, or the
    /// ordinary door when it names nobody.
    private func openInvite() async {
        let code = model.inviteCode
        guard !code.isEmpty else { return }
        if await model.knowWaitlist() {
            // The waitlist's join, carrying the code as its referral.
            model.keepReferral(code)
            signUp()
            return
        }
        await door.load(model.api)
        do {
            let found = try await model.api.invite(code)
            door.reset(.invite, inviter: found)
            withAnimation(.easeOut(duration: 0.24)) { page = nil }
        } catch FAMError.refused(let status, _) where status == 404 {
            // A code that names nobody: the ordinary door.
            model.forgetInvite()
            model.nowPlaying.say("That invite code didn\u{2019}t work.")
        } catch {
            // Offline or the server away: the code is kept for the next try.
            model.nowPlaying.say("Could not open the invite just now.")
        }
    }
}

/// 01-S2: the promise. Initials only - an illustration, never anybody's
/// account (`no-dead-controls`); the pill says no count.
///
/// Sign in with Apple is offered the moment the app opens (the beta invite
/// spec's phase 2): somebody who claimed a place with Apple on the invite
/// page is signed in by one confirmation, the same Apple ID across FAM's
/// app and website. Log in with email is the other way in, and keeps its
/// password (the owner 12.16). Get Started, the waitlist's join, is a link
/// under them: it was the biggest button, and a tester let in by email
/// pressed it and made a second account (§744).
struct PromisePage: View {
    let getStarted: () -> Void
    let invite: () -> Void
    let logIn: () -> Void
    @Environment(\.accessibilityReduceMotion) private var reduce
    @State private var shown = false
    @State private var problem = ""
    @State private var working = false

    private let faces: [(String, UInt32, CGFloat, CGFloat, CGFloat)] = [
        ("M", 0xF4B24D, 0.5, 0.16, 64), ("J", 0x86D39A, 0.16, 0.10, 40), ("S", 0x9EC3F2, 0.84, 0.04, 40),
        ("A", 0xF2A5B5, 0.12, 0.64, 34), ("D", 0xC6B4F2, 0.86, 0.62, 38),
    ]

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack {
                Wordmark(size: 26).foregroundStyle(FAMColor.copper)
                Spacer()
            }
            .frame(minHeight: 44)
            GeometryReader { geo in
                ZStack(alignment: .topLeading) {
                    ForEach(faces.indices, id: \.self) { i in
                        let f = faces[i]
                        Text(f.0)
                            .font(FAMFont.heading(f.4 * 0.42, .bold))
                            .foregroundStyle(FAMColor.ink)
                            .frame(width: f.4, height: f.4)
                            .background(Color(hex: f.1), in: Circle())
                            .scaleEffect(shown || reduce ? 1 : 0)
                            .opacity(shown ? 1 : 0)
                            .animation(reduce ? .linear(duration: 0.15)
                                       : .timingCurve(0.2, 1.3, 0.4, 1, duration: 0.35).delay(0.08 + Double(i) * 0.08),
                                       value: shown)
                            .position(x: geo.size.width * f.2, y: geo.size.height * f.3 + f.4 / 2)
                    }
                    Text("\u{1F3A7} Listening together")
                        .font(FAMFont.body(10.5, .semibold))
                        .foregroundStyle(FAMColor.paper)
                        .padding(.horizontal, 9).padding(.vertical, 4)
                        .background(Color(hex: 0xA87520), in: Capsule())
                        .opacity(shown ? 1 : 0)
                        .animation(.easeOut(duration: 0.24).delay(0.48), value: shown)
                        .position(x: geo.size.width / 2, y: geo.size.height * 0.62)
                }
            }
            .frame(height: 190)
            .accessibilityHidden(true)
            .padding(.vertical, 12)
            DoorHeadline(lines: ["Never left out", "of the", "conversation."], copperLast: true, size: 34)
            Text("Short audio stories on what you care about \u{2014} and what your family and friends are listening to.")
                .font(FAMFont.body(13)).foregroundStyle(FAMColor.textMuted)
                .fixedSize(horizontal: false, vertical: true)
                .opacity(shown ? 1 : 0).animation(.easeOut(duration: 0.24).delay(0.56), value: shown)
            Spacer(minLength: 24)
            ProviderButtons(making: false, problem: $problem, working: $working,
                            showGoogle: false, continues: true)
            // D14 (§961): the line, as the caption of the button it names.
            Text("Joined with your email?")
                .font(FAMFont.body(12.5, .semibold))
                .foregroundStyle(FAMColor.textMuted)
                .frame(maxWidth: .infinity)
                .padding(.top, 12)
                .accessibilityHidden(true)
            Button("Log in with email", action: logIn)
                .buttonStyle(EntryButtonStyle(primary: false))
                .disabled(working)
                .padding(.top, 10)
            if !problem.isEmpty {
                Label(problem, systemImage: "exclamationmark.circle.fill")
                    .font(FAMFont.body(12.5)).foregroundStyle(FAMColor.coral)
                    .padding(.top, 8)
            }
            // Side by side, or stacked when larger text would squeeze them
            // (`large-text`).
            ViewThatFits {
                HStack(spacing: 18) {
                    Button("New to FAM? Get Started", action: getStarted)
                    Button("I Have an Invite", action: invite)
                }
                VStack(spacing: 0) {
                    Button("New to FAM? Get Started", action: getStarted).frame(minHeight: 44)
                    Button("I Have an Invite", action: invite).frame(minHeight: 44)
                }
            }
            .font(FAMFont.body(13, .semibold)).foregroundStyle(FAMColor.text)
            .frame(maxWidth: .infinity, minHeight: 44).padding(.top, 4)
            .disabled(working)
        }
        .padding(.horizontal, 22)
        .padding(.top, 8)
        .padding(.bottom, 12)
        .background(DoorBackground().ignoresSafeArea())
        .environment(\.colorScheme, .dark)
        .onAppear { shown = true }
    }
}

/// D14 (§961, the owner's yes): one line under the first screen's buttons,
/// for somebody who joined with their email and would otherwise press the
/// biggest button and make a second account (§744). It opens Log in with
/// email. On `PromisePage` that is the button straight under Continue with
/// Apple, so the line is drawn there as its caption, not as a second door.
struct JoinedWithEmailLine: View {
    let logIn: () -> Void

    var body: some View {
        Button(action: logIn) {
            (Text("Joined with your email? ").foregroundColor(FAMColor.textMuted)
             + Text("Log in with email.").foregroundColor(FAMColor.copper))
                .font(FAMFont.body(12.5, .semibold))
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, minHeight: 44)
        }
        .buttonStyle(.plain)
    }
}

/// 06-S1: the person who sent the link, their face ringed in copper,
/// INVITED YOU, and the subjects they follow (none in private mode).
struct InviterPage: View {
    let inviter: DoorInviter
    let join: () -> Void
    let logIn: () -> Void
    @Environment(\.accessibilityReduceMotion) private var reduce
    @State private var shown = false

    var body: some View {
        VStack(spacing: 0) {
            ZStack {
                Wordmark(size: 26).foregroundStyle(FAMColor.copper)
                HStack {
                    Spacer()
                    Button("Log In", action: logIn)
                        .font(FAMFont.body(12.5, .semibold)).foregroundStyle(FAMColor.textMuted)
                        .frame(minWidth: 44, minHeight: 44)
                }
            }
            ZStack {
                Circle().trim(from: 0, to: shown || reduce ? 1 : 0)
                    .stroke(FAMColor.copper, lineWidth: 2.5)
                    .rotationEffect(.degrees(-90))
                    .animation(.easeOut(duration: 0.4).delay(0.12), value: shown)
                AvatarCircle(url: inviter.avatar, initial: String(inviter.first.prefix(1)).uppercased())
                    .frame(width: 78, height: 78)
                    .scaleEffect(shown || reduce ? 1 : 0.6)
                    .animation(.timingCurve(0.2, 1.3, 0.4, 1, duration: 0.35).delay(0.08), value: shown)
            }
            .frame(width: 92, height: 92)
            .padding(.top, 26)
            Text("INVITED YOU")
                .font(FAMFont.mono(8.5, bold: true)).tracking(1)
                .foregroundStyle(FAMColor.ink)
                .padding(.horizontal, 9).padding(.vertical, 3)
                .background(FAMColor.copper, in: Capsule())
                .offset(y: -10 + (shown || reduce ? 0 : -8))
                .opacity(shown ? 1 : 0)
                .animation(.easeOut(duration: 0.22).delay(0.33), value: shown)
            DoorHeadline(lines: ["\(inviter.first) saved", "you a seat."], center: true)
            Text("\(inviter.first) listens to FAM: short audio stories on what they care about."
                 + (inviter.topics.isEmpty ? "" : " Here\u{2019}s what they\u{2019}re hearing."))
                .font(FAMFont.body(13)).foregroundStyle(FAMColor.textMuted)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
            if !inviter.topics.isEmpty {
                FlowChips(items: inviter.topics).padding(.top, 10)
            }
            Spacer(minLength: 24)
            Button("Join \(inviter.first) on FAM", action: join).buttonStyle(EntryButtonStyle(primary: true))
            JoinedWithEmailLine(logIn: logIn).padding(.top, 6)
        }
        .padding(.horizontal, 22)
        .padding(.top, 8)
        .padding(.bottom, 12)
        .background(DoorBackground().ignoresSafeArea())
        .environment(\.colorScheme, .dark)
        .onAppear { shown = true }
    }
}

/// A round face: the picture, else the initial on blue.
struct AvatarCircle: View {
    let url: String
    let initial: String

    var body: some View {
        ZStack {
            Circle().fill(Color(hex: 0x8FB3E8))
            Text(initial).font(FAMFont.heading(32, .bold)).foregroundStyle(FAMColor.ink)
            if let u = URL(string: url), !url.isEmpty {
                AsyncImage(url: u) { image in image.resizable().scaledToFill() } placeholder: { Color.clear }
                    .clipShape(Circle())
            }
        }
    }
}

/// Pills that wrap.
struct FlowChips: View {
    let items: [String]
    var body: some View {
        ViewThatFits {
            HStack(spacing: 7) { chips(items) }
            VStack(spacing: 7) {
                HStack(spacing: 7) { chips(Array(items.prefix((items.count + 1) / 2))) }
                HStack(spacing: 7) { chips(Array(items.dropFirst((items.count + 1) / 2))) }
            }
        }
    }
    private func chips(_ list: [String]) -> some View {
        ForEach(list, id: \.self) { t in
            Text(t).font(FAMFont.body(11.5)).foregroundStyle(FAMColor.text)
                .padding(.horizontal, 11).padding(.vertical, 6)
                .overlay(Capsule().stroke(FAMColor.borderStrong))
        }
    }
}

/// "Have an invite?": the code from the link, or the whole link pasted.
struct InviteCodeSheet: View {
    let use: (String) -> Void
    @State private var code = ""

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Have an invite?").font(FAMFont.heading(19, .bold)).foregroundStyle(FAMColor.text)
            Text("Type the code from your invite, or paste the link.").font(FAMFont.body(13)).foregroundStyle(FAMColor.textMuted)
            TextField("Invite code", text: $code)
                .textInputAutocapitalization(.never).autocorrectionDisabled()
                .padding(12).background(FAMColor.surface, in: RoundedRectangle(cornerRadius: 12))
                .foregroundStyle(FAMColor.text)
                .onSubmit { submit() }
            Button("Continue", action: submit).buttonStyle(EntryButtonStyle(primary: true)).padding(.top, 4)
        }
        .padding(22)
        .frame(maxHeight: .infinity, alignment: .top)
        .background(Color(hex: 0x2A2733).ignoresSafeArea())
    }

    private func submit() {
        let raw = code.trimmingCharacters(in: .whitespacesAndNewlines)
        var found = raw
        if let r = raw.range(of: "(?<=/i/|/invite/|[?&]invite=|[?&]referralCode=)[A-Za-z0-9_-]+",
                             options: .regularExpression) {
            found = String(raw[r])
        }
        let clean = String(found.filter { $0.isLetter || $0.isNumber || $0 == "_" || $0 == "-" }.prefix(64))
        if !clean.isEmpty { use(clean) }
    }
}

// MARK: - Settings' "Topics you follow" (§747)

/// The door's own topic picker, opened from Settings (the owner: "Topics in
/// settings is still the old version"), the web's `Onboarding.editTopics`.
/// Its own `DoorModel`, never the app's run: the listener's topics already
/// picked, "Save" writes the list and closes, Back closes without saving.
/// A list that did not load is never saved over theirs.
struct TopicsEditorView: View {
    @EnvironmentObject private var model: AppModel
    @EnvironmentObject private var you: YouModel
    @Environment(\.dismiss) private var dismiss
    @StateObject private var door = DoorModel()
    @State private var loaded = false
    @State private var failed = false
    @State private var saving = false
    /// Each saved topic's stored id by its lower-cased label (`load`).
    @State private var storedID: [String: String] = [:]

    var body: some View {
        Group {
            if loaded {
                DoorTopicsStep(door: door, back: { dismiss() }, next: save, editing: true)
                    .onDisappear { markAsked() }
            } else {
                VStack(spacing: 14) {
                    if failed {
                        Text("Your topics could not load. Try again in a moment.")
                            .font(FAMFont.body(14)).multilineTextAlignment(.center)
                        Button("Close") { dismiss() }.buttonStyle(EntryButtonStyle(primary: false))
                    } else {
                        ProgressView()
                    }
                }
                .padding(28)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .foregroundStyle(FAMColor.text)
                .background(DoorBackground().ignoresSafeArea())
                .environment(\.colorScheme, .dark)
            }
        }
        .task { await load() }
    }

    private func load() async {
        door.reset(.member)
        await door.load(model.api)
        guard let prefs = try? await model.api.preferences(), prefs.saved == true else {
            failed = true
            return
        }
        door.memberRead = true
        let chosen = prefs.topicsChosen ?? []
        door.picks = chosen.map { door.entry($0.label ?? $0.id) }
        door.unclear = prefs.topicsUnclear ?? []
        // Each saved topic's stored id by its label (review, §747): the
        // label is only for display, and saving it in the id's place would
        // turn a catalogue entry into typed words.
        storedID = [:]
        for t in chosen {
            let key = (t.label ?? t.id).lowercased()
            if !key.isEmpty, storedID[key] == nil { storedID[key] = t.id }
        }
        loaded = true
    }

    /// Asked once, answered or not: a name left as it was goes on being
    /// followed as its words (the web's `leaveEdit`).
    private func markAsked() {
        let asked = door.unclear.map(\.topic)
        guard !asked.isEmpty else { return }
        door.unclear = []
        let api = model.api
        Task { _ = try? await api.savePreferences(["teams_asked": asked]) }
    }

    private func save() {
        guard !saving, door.memberRead else { return }
        saving = true
        let ids = door.picks.map { storedID[$0.label.lowercased()] ?? $0.label }
        Task {
            let ok = await you.savePreference(["topics": ids])
            saving = false
            model.nowPlaying.say(ok ? "Saved" : "Could not save your topics. Try again.")
            if ok {
                await you.loadProfile()
                dismiss()
            }
        }
    }
}

// MARK: - The steps

/// Pick what you care about (01-S3; 06's "Sarah's topics, now yours"):
/// one list with tabs and a search; each pick goes into the tray and the
/// count rolls; Continue opens at one.
struct DoorTopicsStep: View {
    @EnvironmentObject private var model: AppModel
    @ObservedObject var door: DoorModel
    var back: (() -> Void)?
    let next: () -> Void
    /// Opened from Settings (§747, `TopicsEditorView`): "Save", and zero
    /// picks is an answer.
    var editing = false
    @State private var tab = "foryou"
    @State private var search = ""
    @State private var open: Set<String> = []
    /// §747: the league chip picked on a sports world ("" is All).
    @State private var league = ""
    /// §920: the one College Sports row open ("" none; `DoorModel.nationalID`
    /// for the top row's national sports).
    @State private var collegeOpen = ""
    /// The search that last opened a school's row (`collegeSearch`).
    @State private var collegeAutoFor = ""
    private static let collegeLabel = "College Sports"

    /// A world's leagues, most teams first, as the web's `leaguesOf`: a
    /// league with fewer than four entries under it is not a chip.
    private func leagues(_ w: FollowWorld) -> [String] {
        var count: [String: Int] = [:], order: [String] = []
        for sub in w.subtopics ?? [] {
            for m in sub.more ?? [] {
                guard let u = m.under, !u.isEmpty else { continue }
                if count[u] == nil { order.append(u) }
                count[u, default: 0] += 1
            }
        }
        return order.filter { (count[$0] ?? 0) >= 4 }
            .sorted { (count[$0] ?? 0) != (count[$1] ?? 0) ? (count[$0] ?? 0) > (count[$1] ?? 0) : $0 < $1 }
    }

    private func leagueChips(_ w: FollowWorld, _ all: [String]) -> some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                ForEach([""] + all, id: \.self) { l in
                    let on = l == league
                    Button(l.isEmpty ? "All" : l) { league = l }
                        .font(FAMFont.body(13, .semibold))
                        .foregroundStyle(on ? FAMColor.background : FAMColor.text)
                        .padding(.horizontal, 14)
                        .frame(minHeight: 34)
                        .background(on ? FAMColor.text : Color.clear, in: Capsule())
                        .overlay(Capsule().stroke(on ? FAMColor.text : FAMColor.borderStrong, lineWidth: 1))
                        .accessibilityAddTraits(on ? .isSelected : [])
                }
            }
            .padding(.vertical, 10)
        }
    }

    var body: some View {
        DoorShell(door: door, step: .topics, back: back, skip: next,
                  // Forward once something is picked: Continue by another route (D4).
                  forward: !editing && !door.picks.isEmpty ? next : nil, showTray: true,
                  primary: editing ? "Save"
                      : door.picks.isEmpty ? "Continue" : "Continue \u{00B7} \(door.picks.count) picked",
                  primaryDisabled: !editing && door.picks.isEmpty, onPrimary: next, editing: editing) {
            VStack(alignment: .leading, spacing: 0) {
                DoorHeadline(lines: door.flow == .invite && door.inviter != nil
                             ? ["\(door.inviter!.first)\u{2019}s topics,", "now yours"]
                             : ["Pick what you", "care about"])
                HStack(spacing: 8) {
                    Image(systemName: "magnifyingglass").foregroundStyle(FAMColor.textMuted)
                    TextField("Search any topic, team, or company", text: $search)
                        .textInputAutocapitalization(.never).autocorrectionDisabled()
                        .foregroundStyle(FAMColor.text)
                        .onSubmit { followTyped() }
                }
                .padding(.horizontal, 12).frame(height: 42)
                .background(FAMColor.surface, in: RoundedRectangle(cornerRadius: 12))
                tabs
                list
            }
        }
        .task { await door.load(model.api) }
        .onChange(of: door.collegeFocus) { _, id in
            guard let id else { return }
            door.collegeFocus = nil
            withAnimation(.easeOut(duration: 0.2)) {
                tab = "sports"; search = ""; league = Self.collegeLabel; collegeOpen = id
            }
            DispatchQueue.main.async { door.collegeScroll = id }
        }
    }

    private var tabs: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 4) {
                tabButton("foryou", "For You")
                ForEach(door.tree, id: \.id) { w in tabButton(w.id, DoorModel.worldTabs[w.id] ?? w.label) }
            }
        }
        .padding(.vertical, 8)
    }

    private func tabButton(_ id: String, _ label: String) -> some View {
        Button {
            withAnimation(.easeOut(duration: 0.24)) { tab = id; search = "" }
        } label: {
            VStack(spacing: 6) {
                Text(label).font(FAMFont.body(12.5, .semibold))
                    .foregroundStyle(tab == id ? FAMColor.text : FAMColor.textMuted)
                Capsule().fill(tab == id ? FAMColor.copper : .clear).frame(height: 2)
            }
            .padding(.horizontal, 8).frame(minHeight: 40)
        }
        .accessibilityAddTraits(tab == id ? .isSelected : [])
    }

    @ViewBuilder private var list: some View {
        let term = search.trimmingCharacters(in: .whitespaces)
        VStack(alignment: .leading, spacing: 0) {
            if !term.isEmpty {
                collegeSearch(term)
                // The schools come from College Sports (§920), not as the
                // old league circles listed them.
                let all = door.allLabels.filter { !door.collegeOld($0.label) }
                let lower = term.lowercased()
                let found = (all.filter { $0.label.lowercased().hasPrefix(lower) }
                             + all.filter { !$0.label.lowercased().hasPrefix(lower) && $0.label.lowercased().contains(lower) })
                    .prefix(30)
                if !found.contains(where: { $0.label.lowercased() == lower }) {
                    row(term, "Follow what you typed", "")
                }
                ForEach(Array(found), id: \.self) { m in row(m.label, m.under, door.placeOf(m.label).world) }
            } else if tab == "foryou" {
                forYou
            } else if let w = door.tree.first(where: { $0.id == tab }), w.id == "sports" {
                sportsView(w)
            } else if let w = door.tree.first(where: { $0.id == tab }) {
                let all = leagues(w)
                if !all.isEmpty { leagueChips(w, all) }
                if !league.isEmpty && all.contains(league) {
                    let home = (w.subtopics ?? []).first { ($0.more ?? []).contains { $0.under == league } }
                    row(league, home?.label ?? w.label, w.id, quiet: true)
                    let teams = (w.subtopics ?? []).flatMap { $0.more ?? [] }.filter { $0.under == league }
                        .map(\.label).sorted { $0.lowercased() < $1.lowercased() }
                    // A league whose teams have logos is a grid of them, each
                    // name under its logo (§822); one with none stays a list.
                    if teams.contains(where: { !door.logoOf($0).isEmpty }) {
                        LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 10), count: 3),
                                  spacing: 10) {
                            ForEach(teams, id: \.self) { t in teamCell(t, league, w.id) }
                        }
                        .padding(.top, 12)
                        .padding(.bottom, 6)
                    } else {
                        ForEach(teams, id: \.self) { t in row(t, league, w.id, quiet: true) }
                    }
                } else {
                // §896: in a list where some rows open, one that does not
                // keeps the arrow's room, so every + stands in one column;
                // the arrow is drawn only on a subject with something under it.
                let opens = (w.subtopics ?? []).contains { !($0.more ?? []).isEmpty }
                ForEach(w.subtopics ?? [], id: \.label) { sub in
                    HStack(spacing: 0) {
                        row(sub.label, w.label, w.id, quiet: true)
                        if !(sub.more ?? []).isEmpty {
                            Button { toggleOpen(sub.label) } label: {
                                Image(systemName: open.contains(sub.label) ? "minus" : "chevron.right")
                                    .foregroundStyle(FAMColor.textMuted).frame(width: 40, height: 44)
                            }
                            .accessibilityLabel("What is under \(sub.label)")
                        } else if opens {
                            Color.clear.frame(width: 40, height: 44).accessibilityHidden(true)
                        }
                    }
                    if open.contains(sub.label) {
                        ForEach(sub.more ?? [], id: \.label) { leaf in
                            HStack(spacing: 0) {
                                row(leaf.label, sub.label, w.id, quiet: true)
                                Color.clear.frame(width: 40, height: 44).accessibilityHidden(true)
                            }
                            .padding(.leading, 22)
                        }
                    }
                }
                }
            }
        }
    }

    // MARK: the Sports tab as ESPN's Browse page (§830)

    /// What is under a subject (the web's `kidsOf`): its own children
    /// (`more` without `under`) and whatever is listed under it by name.
    private func kids(_ w: FollowWorld, _ label: String) -> [FollowLeaf] {
        let want = label.lowercased()
        var seen = Set<String>()
        var out: [FollowLeaf] = []
        for sub in w.subtopics ?? [] {
            for m in sub.more ?? [] {
                let under = (m.under ?? "").lowercased()
                let direct = sub.label.lowercased() == want && under.isEmpty
                let k = m.label.lowercased()
                if (direct || under == want) && k != want && !seen.contains(k) {
                    seen.insert(k)
                    out.append(m)
                }
            }
        }
        // A college side sorts by its conference's place first (12.14.26).
        return out.sorted { a, b in
            let ra = a.conference == nil ? Int.max : (a.conferenceRank ?? Int.max)
            let rb = b.conference == nil ? Int.max : (b.conferenceRank ?? Int.max)
            return ra != rb ? ra < rb : a.label.lowercased() < b.label.lowercased()
        }
    }

    /// The leagues (marked by the server) wherever the tree has them, then
    /// every other sport, each A to Z (the web's `sportsCircles`).
    private func circles(_ w: FollowWorld) -> (leagues: [String], sports: [String]) {
        var leagues: [String] = [], sports: [String] = []
        var seen = Set<String>()
        for sub in w.subtopics ?? [] {
            let k = sub.label.lowercased()
            if !seen.contains(k) {
                seen.insert(k)
                if (sub.league ?? "").isEmpty { sports.append(sub.label) } else { leagues.append(sub.label) }
            }
            for m in sub.more ?? [] where !(m.league ?? "").isEmpty && !seen.contains(m.label.lowercased()) {
                seen.insert(m.label.lowercased())
                leagues.append(m.label)
            }
        }
        // College Sports stands in for the college league circles (§920),
        // and for the tree's own subject of that name.
        if door.college != nil {
            leagues = leagues.filter { !door.collegeReplaced($0) } + [Self.collegeLabel]
            sports = sports.filter { $0.lowercased() != Self.collegeLabel.lowercased() }
        }
        return (leagues.sorted { $0.lowercased() < $1.lowercased() },
                sports.sorted { $0.lowercased() < $1.lowercased() })
    }

    /// Leagues, then Sports, a circle each; or one subject opened: back to
    /// the circles, its own row, then what is under it as rows, logo left.
    @ViewBuilder private func sportsView(_ w: FollowWorld) -> some View {
        if league == Self.collegeLabel, let c = door.college {
            collegeView(w, c)
        } else if !league.isEmpty {
            Button {
                withAnimation(.easeOut(duration: 0.2)) { league = "" }
            } label: {
                Text("\u{2039} All sports")
                    .font(FAMFont.body(12.5, .semibold))
                    .foregroundStyle(FAMColor.textMuted)
                    .frame(minHeight: 40)
            }
            .buttonStyle(.plain)
            // A league's own row follows every game of it; a sport is
            // never followed whole (§841), so it has none - unless it was
            // followed before, and the row is how it is let go.
            // What is under it A to Z, one row each with its logo on the
            // left (the owner's 12.13.26 packet II; it was a grid, §822).
            // Rows on a tab carry no tab label, and where some open the rest
            // keep the arrow's room (§896).
            let under = kids(w, league)
            let opens = under.contains { !kids(w, $0.label).isEmpty }
            if isLeague(w, league) || door.picked(league) {
                HStack(spacing: 0) {
                    row(league, w.label, w.id, quiet: true)
                    if opens { Color.clear.frame(width: 40, height: 44).accessibilityHidden(true) }
                }
            }
            // A college league is broken down by conference (the owner
            // 12.14.26), a heading over each conference's schools.
            ForEach(Array(under.enumerated()), id: \.element.label) { i, k in
                let more = kids(w, k.label)
                if let conf = k.conference, i == 0 || under[i - 1].conference != conf {
                    section(conf)
                }
                HStack(spacing: 0) {
                    row(k.label, league, w.id, quiet: true)
                    if !more.isEmpty {
                        Button { toggleOpen(k.label) } label: {
                            Image(systemName: open.contains(k.label) ? "minus" : "chevron.right")
                                .foregroundStyle(FAMColor.textMuted).frame(width: 40, height: 44)
                        }
                        .accessibilityLabel("What is under \(k.label)")
                    } else if opens {
                        Color.clear.frame(width: 40, height: 44).accessibilityHidden(true)
                    }
                }
                if open.contains(k.label) {
                    ForEach(more, id: \.label) { m in
                        HStack(spacing: 0) {
                            row(m.label, k.label, w.id, quiet: true)
                            Color.clear.frame(width: 40, height: 44).accessibilityHidden(true)
                        }
                        .padding(.leading, 22)
                    }
                }
            }
        } else {
            let c = circles(w)
            if !c.leagues.isEmpty {
                section("Leagues")
                circleGrid(c.leagues, w)
            }
            if !c.sports.isEmpty {
                section("Sports")
                circleGrid(c.sports, w)
            }
        }
    }

    // MARK: College Sports (§920, docs/college-sports/PLAN.md)

    /// The one College Sports circle: the college football mark; ringed
    /// when any school's sport is followed. A tap opens every school.
    private func collegeCell(_ w: FollowWorld) -> some View {
        let any = door.picks.contains { door.collegeOf($0.label) != nil }
        return VStack(spacing: 9) {
            Button {
                withAnimation(.easeOut(duration: 0.2)) { league = Self.collegeLabel }
            } label: {
                SportCircle(logo: door.logoOf("College Football"), icon: "cap", on: any,
                            lightDisc: !door.darkGrounds.contains("college football"))
            }
            .buttonStyle(.plain)
            .accessibilityLabel("College Sports, opens every school")
            .accessibilityAddTraits(any ? .isSelected : [])
            Text(Self.collegeLabel)
                .font(FAMFont.body(12.5, .medium))
                .foregroundStyle(FAMColor.textMuted)
                .multilineTextAlignment(.center)
        }
        .frame(maxWidth: .infinity, alignment: .top)
    }

    /// Back to the circles; the College Sports row for the national
    /// sports; each conference's heading over its schools, A to Z.
    @ViewBuilder private func collegeView(_ w: FollowWorld, _ c: CollegeSports) -> some View {
        Button {
            withAnimation(.easeOut(duration: 0.2)) { league = ""; collegeOpen = "" }
        } label: {
            Text("\u{2039} All sports")
                .font(FAMFont.body(12.5, .semibold))
                .foregroundStyle(FAMColor.textMuted)
                .frame(minHeight: 40)
        }
        .buttonStyle(.plain)
        collegeRow(DoorModel.nationalID, w)
        ForEach(c.groups, id: \.label) { g in
            section(g.label)
            // Lazy: 366 schools, each drawn as it scrolls in.
            LazyVStack(alignment: .leading, spacing: 0) {
                ForEach(g.schools, id: \.id) { s in collegeRow(s.id, w) }
            }
        }
    }

    /// A school's row: its circle, its name, and a (+) that says how much
    /// of it is followed - +, the count, or a check. A tap opens its
    /// sports below it, closing the one open; it follows nothing itself.
    @ViewBuilder private func collegeRow(_ id: String, _ w: FollowWorld) -> some View {
        let national = id == DoorModel.nationalID
        let school = national ? nil : door.collegeIndex.schools[id]
        let name = national ? Self.collegeLabel : (school?.displayName ?? "")
        let items = door.collegeTopics(id)
        let n = door.collegeCount(id)
        let isOpen = collegeOpen == id
        Button {
            UIImpactFeedbackGenerator(style: .light).impactOccurred()
            withAnimation(.easeOut(duration: 0.2)) { collegeOpen = isOpen ? "" : id }
        } label: {
            HStack(spacing: 12) {
                if national {
                    TeamLogoIcon(logo: door.logoOf("College Football"), side: 34) {
                        SubjectIcon(name: "football", size: 20)
                            .foregroundStyle(n > 0 ? AnyShapeStyle(DoorIconGradient.picked) : AnyShapeStyle(DoorIconGradient.quiet))
                            .frame(width: 34, height: 34)
                    }
                } else {
                    SchoolLogo(school: school, side: 34)
                }
                Text(name).font(FAMFont.body(14, n > 0 ? .semibold : .medium))
                    .foregroundStyle(n > 0 ? FAMColor.text : FAMColor.textMuted)
                    .multilineTextAlignment(.leading)
                Spacer(minLength: 8)
                if n > 0 && n < items.count {
                    Text("\(n)")
                        .font(FAMFont.body(12.5, .bold))
                        .foregroundStyle(FAMColor.ink)
                        .frame(width: 28, height: 28)
                        .background(FAMColor.copper, in: Circle())
                        .transition(.scale.combined(with: .opacity))
                } else {
                    DoorCheck(on: n > 0)
                }
            }
            .padding(.vertical, 9)
            .frame(minHeight: 54)
            .contentShape(Rectangle())
            .overlay(alignment: .bottom) {
                Rectangle().fill(isOpen ? .clear : FAMColor.border).frame(height: 1)
            }
        }
        .buttonStyle(.plain)
        .id("cs-" + id)
        .accessibilityLabel(name + (n > 0 ? ", \(n) followed" : ""))
        .accessibilityHint(isOpen ? "Closes its sports" : "Opens its sports")
        if isOpen {
            collegeDrop(id, name: name, items: items, national: national, world: w.id)
                .transition(.opacity.combined(with: .move(edge: .top)))
        }
    }

    /// The sports a row opens to, indented below it: All sports, then each
    /// of its own sports, every one its own follow (PLAN 3.3).
    private func collegeDrop(_ id: String, name: String, items: [DoorModel.CollegeItem],
                             national: Bool, world: String) -> some View {
        let all = !items.isEmpty && items.allSatisfy { door.picked($0.topic) }
        return VStack(alignment: .leading, spacing: 0) {
            Button {
                withAnimation(.easeOut(duration: 0.15)) {
                    for t in items where door.picked(t.topic) == all {
                        door.toggle(t.topic, kicker: name, world: world)
                    }
                }
            } label: {
                HStack {
                    Text("All sports").font(FAMFont.body(13.5, .semibold)).foregroundStyle(FAMColor.copper)
                    Spacer(minLength: 8)
                    DoorCheck(on: all)
                }
                .frame(minHeight: 44).contentShape(Rectangle())
                .overlay(alignment: .bottom) { Rectangle().fill(FAMColor.border).frame(height: 1) }
            }
            .buttonStyle(.plain)
            .accessibilityLabel("All sports for \(name)")
            .accessibilityAddTraits(all ? .isSelected : [])
            ForEach(items, id: \.topic) { t in
                let on = door.picked(t.topic)
                Button {
                    withAnimation(.easeOut(duration: 0.15)) { door.toggle(t.topic, kicker: name, world: world) }
                } label: {
                    HStack {
                        Text(national ? "\(t.label) \u{2014} national" : t.label)
                            .font(FAMFont.body(13.5, on ? .semibold : .medium))
                            .foregroundStyle(on ? FAMColor.text : FAMColor.textMuted)
                        Spacer(minLength: 8)
                        DoorCheck(on: on)
                    }
                    .frame(minHeight: 44).contentShape(Rectangle())
                    .overlay(alignment: .bottom) {
                        if t.topic != items.last?.topic { Rectangle().fill(FAMColor.border).frame(height: 1) }
                    }
                }
                .buttonStyle(.plain)
                .accessibilityLabel(national ? "\(t.label), national" : "\(name) \(t.label)")
                .accessibilityAddTraits(on ? .isSelected : [])
            }
        }
        .padding(.leading, 46)
        .padding(.bottom, 6)
        .overlay(alignment: .bottom) { Rectangle().fill(FAMColor.border).frame(height: 1) }
    }

    /// Search (PLAN 3.2): a school by its name or nickname, the web's
    /// `csSearch`; a sport's name at the end ("alabama softball") opens
    /// that school's sports.
    @ViewBuilder private func collegeSearch(_ term: String) -> some View {
        if let c = door.college {
            let hits = collegeHits(term, c)
            if !hits.schools.isEmpty {
                section(Self.collegeLabel)
                ForEach(hits.schools, id: \.id) { s in collegeRow(s.id, door.tree.first { $0.id == "sports" } ?? FollowWorld(id: "sports", label: "Sports", subtopics: [])) }
                    .onAppear {
                        // Once per typed search: the row can still be closed.
                        if let open = hits.open, collegeAutoFor != term { collegeOpen = open; collegeAutoFor = term }
                    }
            }
        }
    }

    private func collegeHits(_ term: String, _ c: CollegeSports) -> (schools: [CollegeSchool], open: String?) {
        var q = CollegeSports.fold(term)
        var sport: CollegeSport?
        for s in c.sports.sorted(by: { $0.word.count > $1.word.count }) {
            // Men's basketball is "duke basketball" as often as not.
            let words = ([s.word, s.label, s.short] + (s.key == "mbb" ? ["basketball"] : []))
                .map(CollegeSports.fold).filter { !$0.isEmpty }
            if let wd = words.first(where: { q == $0 || q.hasSuffix(" " + $0) }) {
                sport = s
                q = String(q.dropLast(wd.count)).trimmingCharacters(in: .whitespaces)
                break
            }
        }
        guard !q.isEmpty else { return ([], nil) }
        var ranked: [(CollegeSchool, Int)] = []
        for g in c.groups {
            for s in g.schools {
                var rank = -1
                for n in s.names ?? [] {
                    if n == q { rank = max(rank, 2) }
                    else if n.hasPrefix(q) { rank = max(rank, 1) }
                    else if (" " + n).contains(" " + q) { rank = max(rank, 0) }
                }
                if rank >= 0 && (sport == nil || s.sports.contains(sport!.key)) { ranked.append((s, rank)) }
            }
        }
        let top = ranked.enumerated().sorted { a, b in
            a.element.1 != b.element.1 ? a.element.1 > b.element.1 : a.offset < b.offset
        }.prefix(8).map { $0.element }
        let open = (sport != nil && (top.first?.1 ?? -1) >= 1) ? top.first?.0.id : nil
        return (top.map { $0.0 }, open)
    }

    private func circleGrid(_ labels: [String], _ w: FollowWorld) -> some View {
        LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 8), count: 3), spacing: 16) {
            ForEach(labels, id: \.self) { l in sportCell(l, w) }
        }
        .padding(.top, 12)
        .padding(.bottom, 8)
    }

    /// Whether the server marked this label a league (`league`).
    private func isLeague(_ w: FollowWorld, _ label: String) -> Bool {
        let want = label.lowercased()
        for sub in w.subtopics ?? [] {
            if sub.label.lowercased() == want && !(sub.league ?? "").isEmpty { return true }
            for m in sub.more ?? [] where m.label.lowercased() == want && !(m.league ?? "").isEmpty { return true }
        }
        return false
    }

    /// One circle: a tap opens what is under it, and a circle that opens
    /// has no check - a sport is never followed whole (§841). A subject
    /// with nothing under it is followed by the tap, its check in the corner.
    @ViewBuilder private func sportCell(_ label: String, _ w: FollowWorld) -> some View {
        if label == Self.collegeLabel && door.college != nil {
            collegeCell(w)
        } else {
            plainCell(label, w)
        }
    }

    private func plainCell(_ label: String, _ w: FollowWorld) -> some View {
        let on = door.picked(label)
        // A league always opens, to its teams (the owner's 12.13.26 packet II).
        let opens = !kids(w, label).isEmpty || isLeague(w, label)
        return VStack(spacing: 9) {
            Button {
                if opens {
                    withAnimation(.easeOut(duration: 0.2)) { league = label }
                } else {
                    withAnimation(.easeOut(duration: 0.15)) { door.toggle(label, kicker: w.label, world: w.id) }
                }
            } label: {
                SportCircle(logo: door.logoOf(label), icon: door.iconFor(label, world: w.id), on: on,
                            lightDisc: !door.darkGrounds.contains(label.lowercased()))
            }
            .buttonStyle(.plain)
            .accessibilityLabel(opens ? "\(label), opens what is under it" : label)
            .accessibilityAddTraits(on ? .isSelected : [])
            .overlay(alignment: .topTrailing) {
                if !opens {
                    Button {
                        withAnimation(.easeOut(duration: 0.15)) { door.toggle(label, kicker: w.label, world: w.id) }
                    } label: {
                        DoorCheck(on: on)
                            .background(Circle().fill(FAMColor.background))
                            .scaleEffect(24.0 / 26.0)
                            .frame(width: 44, height: 44)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .offset(x: 14, y: -12)
                    .accessibilityLabel(on ? "Unfollow \(label)" : "Follow \(label)")
                }
            }
            Text(label)
                .font(FAMFont.body(12.5, .medium))
                .foregroundStyle(FAMColor.textMuted)
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
        }
        .frame(maxWidth: .infinity, alignment: .top)
    }

    @ViewBuilder private var forYou: some View {
        if editing {
            ForEach(door.unclear, id: \.topic) { u in
                section("Which \(u.topic) do you follow?")
                ForEach(u.teams, id: \.name) { t in row(t.name, t.league, "sports") }
            }
        }
        if door.flow == .invite, let inviter = door.inviter, !inviter.topics.isEmpty {
            section("From \(inviter.first)", link: ("Keep all", {
                for t in inviter.topics where !door.picked(t) { door.toggle(t) }
            }))
            ForEach(inviter.topics, id: \.self) { t in row(t, door.placeOf(t).kicker, door.placeOf(t).world) }
        }
        if !door.popular.isEmpty {
            section("Popular on FAM")
            ForEach(door.popular, id: \.self) { t in row(t, door.placeOf(t).kicker, door.placeOf(t).world) }
        }
        let starts = door.tree.filter { !($0.subtopics ?? []).isEmpty }
        if !starts.isEmpty {
            section("Start with")
            ForEach(starts, id: \.id) { w in row((w.subtopics ?? [])[0].label, w.label, w.id) }
        } else if door.popular.isEmpty {
            Text("Topics could not load. Type any topic above to follow it.")
                .font(FAMFont.body(12.5)).foregroundStyle(FAMColor.textMuted).padding(.vertical, 14)
        }
    }

    private func section(_ title: String, link: (String, () -> Void)? = nil) -> some View {
        HStack {
            Text(title.uppercased()).font(FAMFont.mono(9.5)).tracking(1.3).foregroundStyle(FAMColor.textFaint)
            Spacer()
            if let link {
                Button(link.0, action: link.1).font(FAMFont.body(11.5, .semibold)).foregroundStyle(FAMColor.copper)
            }
        }
        .padding(.top, 16).padding(.bottom, 4)
    }

    /// `quiet` (§896): a row on a tab draws no small label - it was the
    /// tab's own name on every row. It stays where rows come from every
    /// tab (For You, search).
    private func row(_ label: String, _ kicker: String, _ world: String, quiet: Bool = false) -> some View {
        let on = door.picked(label)
        return Button {
            withAnimation(.easeOut(duration: 0.15)) { door.toggle(label, kicker: kicker, world: world) }
        } label: {
            HStack(spacing: 12) {
                // A team's logo on a light disc in the icon box (§822,
                // `icoHTML`), in its colours whatever the state; its drawing
                // back if the file fails. A drawing has no box (§897, Mix I):
                // grey until picked, then the FAM gradient.
                TeamLogoIcon(logo: door.logoOf(label), side: 34) {
                    SubjectIcon(name: door.iconFor(label, world: world), size: 20)
                        .foregroundStyle(on ? AnyShapeStyle(DoorIconGradient.picked) : AnyShapeStyle(DoorIconGradient.quiet))
                        .frame(width: 34, height: 34)
                }
                VStack(alignment: .leading, spacing: 1) {
                    if !quiet {
                        Text(kicker.uppercased()).font(FAMFont.mono(8.5)).tracking(1.2).foregroundStyle(FAMColor.textFaint)
                    }
                    Text(label).font(FAMFont.body(14, on ? .semibold : .medium))
                        .foregroundStyle(on ? FAMColor.text : FAMColor.textMuted)
                        .multilineTextAlignment(.leading)
                }
                Spacer(minLength: 8)
                DoorCheck(on: on)
            }
            .padding(.vertical, 9)
            .frame(minHeight: 54)
            .contentShape(Rectangle())
            .overlay(alignment: .bottom) { Rectangle().fill(FAMColor.border).frame(height: 1) }
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(on ? .isSelected : [])
    }

    /// One team in a league's grid (§822, `teamHTML`): its logo, its name
    /// under it, a row's check in the corner; a tap is a row's.
    private func teamCell(_ label: String, _ kicker: String, _ world: String) -> some View {
        let on = door.picked(label)
        return Button {
            withAnimation(.easeOut(duration: 0.15)) { door.toggle(label, kicker: kicker, world: world) }
        } label: {
            VStack(spacing: 8) {
                TeamLogoIcon(logo: door.logoOf(label), side: 58) {
                    SubjectIcon(name: door.iconFor(label, world: world), size: 24)
                        .foregroundStyle(FAMColor.copper)
                        .frame(width: 58, height: 58)
                        .background(FAMColor.surface, in: RoundedRectangle(cornerRadius: 10))
                }
                Text(label)
                    .font(FAMFont.body(12.5, .semibold))
                    .foregroundStyle(FAMColor.text)
                    .multilineTextAlignment(.center)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
            .padding(.top, 12)
            .padding(.horizontal, 6)
            .padding(.bottom, 10)
            .overlay(RoundedRectangle(cornerRadius: 14).stroke(on ? FAMColor.copper : FAMColor.border, lineWidth: 1))
            .overlay(alignment: .topTrailing) {
                DoorCheck(on: on).scaleEffect(20.0 / 26.0).frame(width: 20, height: 20).padding(6)
            }
            .contentShape(RoundedRectangle(cornerRadius: 14))
        }
        .buttonStyle(.plain)
        .accessibilityLabel(label)
        .accessibilityAddTraits(on ? .isSelected : [])
    }

    private func toggleOpen(_ label: String) {
        if open.contains(label) { open.remove(label) } else { open.insert(label) }
    }

    private func followTyped() {
        let term = search.trimmingCharacters(in: .whitespaces)
        guard !term.isEmpty, !door.picked(term) else { return }
        let listed = door.allLabels.first { $0.label.lowercased() == term.lowercased() }
        door.toggle(listed?.label ?? term, kicker: listed?.under ?? "Topic")
    }
}

/// A circle on the Sports tab (§830, ESPN's Browse page): the league's
/// mark, else the sport's drawing, on a dark disc; ringed copper when
/// followed. A mark that fails to load leaves the drawing.
struct SportCircle: View {
    @EnvironmentObject private var model: AppModel
    let logo: String
    let icon: String
    let on: Bool
    /// The light disc under a dark mark; off for a pale one (`logo_ground`).
    var lightDisc = true
    var side: CGFloat = 84
    @State private var failed = ""

    var body: some View {
        ZStack {
            Circle().fill(RadialGradient(colors: [Color(hex: 0x4A4757), Color(hex: 0x2F2C3A)],
                                         center: UnitPoint(x: 0.34, y: 0.28),
                                         startRadius: 0, endRadius: side * 0.72))
            if !logo.isEmpty, failed != logo, let url = model.api.picture(EpisodeLogo.small(logo)) {
                // The light disc every logo sits on, so a dark mark reads.
                if lightDisc { Circle().fill(Color(hex: 0xF4EFE4)).padding(side * 0.09) }
                AsyncImage(url: url) { phase in
                    switch phase {
                    case .success(let image):
                        image.resizable().scaledToFit()
                            .frame(width: side * 0.56, height: side * 0.56)
                    case .failure(let error):
                        Color.clear.onAppear { if !EpisodeLogo.cancelled(error) { failed = logo } }
                    default:
                        Color.clear
                    }
                }
            } else {
                SubjectIcon(name: icon, size: side * 0.45)
                    .foregroundStyle(Color(hex: 0xF4EFE4))
            }
        }
        .frame(width: side, height: side)
        .overlay(Circle().stroke(on ? FAMColor.copper : .clear, lineWidth: 2))
        .accessibilityHidden(true)
    }
}

/// G8: a ring with a + that fills copper and draws a tick.
/// The + (§896): open, a ring the eye finds with a + in the text's colour;
/// picked, copper with a tick, and a pop as it fills (in, past, home, 180
/// ms, the web's `codePop`); with reduced motion, no pop.
struct DoorCheck: View {
    let on: Bool
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var pop: CGFloat = 1
    var body: some View {
        ZStack {
            Circle().fill(on ? FAMColor.copper : .clear)
            Circle().stroke(on ? FAMColor.copper : FAMColor.textFaint, lineWidth: 1.6)
            Image(systemName: on ? "checkmark" : "plus")
                .font(.system(size: 11, weight: .bold))
                .foregroundStyle(on ? FAMColor.ink : FAMColor.text)
                .transition(.scale.combined(with: .opacity))
        }
        .frame(width: 28, height: 28)
        .scaleEffect(pop)
        .animation(.easeOut(duration: 0.15), value: on)
        .onChange(of: on) { _, now in
            guard now, !reduceMotion else { return }
            withAnimation(.easeOut(duration: 0.06)) { pop = 0.85 }
            withAnimation(.spring(response: 0.18, dampingFraction: 0.55).delay(0.06)) { pop = 1 }
        }
    }
}

/// A topic's drawing in the picker (§897, the web's `--ico-*`): quiet grey
/// until picked, then copper to rose to violet, top left to bottom right.
enum DoorIconGradient {
    // The door is dark in either appearance (§735), so dark's colours only.
    static let quiet = Color(hex: 0xCFC8DE)
    static let picked = LinearGradient(
        stops: [.init(color: Color(hex: 0xF2C46B), location: 0),
                .init(color: Color(hex: 0xE88FA8), location: 0.55),
                .init(color: Color(hex: 0x9F8CF0), location: 1)],
        startPoint: .topLeading, endPoint: .bottomTrailing)
}

/// When do you have a free ear? (01-S4): the moments they listen; the one
/// daily reminder goes at the first (rule `mix-listen-time`).
struct DoorMomentsStep: View {
    @ObservedObject var door: DoorModel
    var back: (() -> Void)?
    let next: () -> Void
    /// Asked on its own after the first listen (`FreeEarsSheet`, phase 2):
    /// no step bars and no tray, Done and "Not now".
    var alone = false
    var notNow: (() -> Void)?
    @State private var editing: String?

    var body: some View {
        DoorShell(door: door, step: alone ? nil : .moments, back: back, skip: next,
                  forward: alone ? nil : next, showTray: !alone,
                  primary: alone ? "Done" : "Continue", onPrimary: next,
                  secondary: alone ? "Not now" : nil, onSecondary: alone ? notNow : nil) {
            VStack(alignment: .leading, spacing: 9) {
                DoorHeadline(lines: ["When do you have", "a free ear?"])
                Text("Your FAM is written before the first one, and we\u{2019}ll tell you when it\u{2019}s ready. Change it anytime in Settings.")
                    .font(FAMFont.body(13)).foregroundStyle(FAMColor.textMuted)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.bottom, 8)
                ForEach(DoorModel.allMoments) { m in momentRow(m) }
            }
        }
        .sheet(item: Binding(get: { editing.map { MomentID(id: $0) } }, set: { editing = $0?.id })) { item in
            MomentTimeSheet(label: DoorModel.allMoments.first { $0.id == item.id }?.label ?? "",
                            at: door.moments[item.id] ?? "06:30") { at in
                door.moments[item.id] = at
                editing = nil
            }
            .presentationDetents([.height(320)])
            .environment(\.colorScheme, .dark)
        }
    }

    private func momentRow(_ m: DoorMoment) -> some View {
        let on = door.moments[m.id] != nil
        // The row toggles; its time is a control of its own beside it, never
        // a button inside a button (the outer one would swallow the tap).
        let toggle: () -> Void = {
            withAnimation(.easeOut(duration: 0.2)) {
                if on { door.moments[m.id] = nil } else {
                    door.moments[m.id] = m.at
                    UIImpactFeedbackGenerator(style: .light).impactOccurred()
                }
            }
        }
        return HStack(spacing: 12) {
            Text(m.emoji).font(.system(size: 20)).frame(width: 28)
            VStack(alignment: .leading, spacing: 2) {
                Text(m.label).font(FAMFont.body(14, .semibold)).foregroundStyle(FAMColor.text)
                if let at = door.moments[m.id] {
                    Button(clock(at)) { editing = m.id }
                        .buttonStyle(.plain)
                        .font(FAMFont.body(11.5, .semibold)).foregroundStyle(FAMColor.copper)
                        .accessibilityLabel("\(m.label) at \(clock(at)), change the time")
                        .transition(.move(edge: .bottom).combined(with: .opacity))
                }
            }
            Spacer()
            DoorCheck(on: on)
        }
        .padding(.horizontal, 12)
        .frame(minHeight: 58)
        .background(on ? FAMColor.copper.opacity(0.16) : FAMColor.surface, in: RoundedRectangle(cornerRadius: 14))
        .overlay(RoundedRectangle(cornerRadius: 14).stroke(on ? FAMColor.copper : FAMColor.border, lineWidth: 1.5))
        .contentShape(RoundedRectangle(cornerRadius: 14))
        .onTapGesture(perform: toggle)
        .accessibilityElement(children: .contain)
        .accessibilityAddTraits(on ? [.isButton, .isSelected] : .isButton)
        .accessibilityAction(named: Text(on ? "Remove \(m.label)" : "Add \(m.label)"), toggle)
    }

    /// "06:30" as "6:30 AM".
    func clock(_ hhmm: String) -> String {
        let parts = hhmm.split(separator: ":")
        guard parts.count == 2, let h = Int(parts[0]) else { return hhmm }
        return "\(h % 12 == 0 ? 12 : h % 12):\(parts[1]) \(h < 12 ? "AM" : "PM")"
    }
}

private struct MomentID: Identifiable { let id: String }

/// A moment's time, on the system's wheel.
struct MomentTimeSheet: View {
    let label: String
    let done: (String) -> Void
    @State private var time: Date

    init(label: String, at: String, done: @escaping (String) -> Void) {
        self.label = label
        self.done = done
        let parts = at.split(separator: ":").compactMap { Int($0) }
        var c = DateComponents()
        c.hour = parts.first ?? 6
        c.minute = parts.count > 1 ? parts[1] : 30
        _time = State(initialValue: Calendar.current.date(from: c) ?? Date())
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(label).font(FAMFont.heading(19, .bold)).foregroundStyle(FAMColor.text)
            Text("When does it usually start?").font(FAMFont.body(13)).foregroundStyle(FAMColor.textMuted)
            DatePicker("", selection: $time, displayedComponents: .hourAndMinute)
                .datePickerStyle(.wheel).labelsHidden().frame(maxWidth: .infinity)
            Button("Done") {
                let c = Calendar.current.dateComponents([.hour, .minute], from: time)
                done(String(format: "%02d:%02d", c.hour ?? 6, c.minute ?? 30))
            }
            .buttonStyle(EntryButtonStyle(primary: true))
        }
        .padding(22)
        .background(Color(hex: 0x2A2733).ignoresSafeArea())
    }
}

/// The account (01-S6 / 06-S2), the owner's 12.2: email, a password, a
/// phone if they like, and the Terms ticked - or Log in. The same
/// `/api/auth/signup` the web's door calls; an invite's code rides on it.
struct DoorAccountStep: View {
    @EnvironmentObject private var model: AppModel
    @ObservedObject var door: DoorModel
    var back: (() -> Void)?
    @State private var logIn = false
    @State private var email = ""
    @State private var password = ""
    @State private var country = "+1"
    @State private var phone = ""
    @State private var agreed = false
    @State private var working = false
    @State private var problem = ""
    @State private var showPassword = false

    /// While the waitlist runs, joining is the email alone (§749, the web's
    /// `joining`): no password, phone or Terms until let in. Get Started goes
    /// to the waitlist's join itself (`start`), so this is the door reached
    /// before the server turned the gate on.
    private var joining: Bool { !logIn && model.waitlistRuns }

    static let codes = ["+1", "+44", "+61", "+64", "+353", "+33", "+49", "+34", "+39", "+31", "+52", "+55", "+91", "+81"]

    var body: some View {
        DoorShell(door: door, step: .account, back: back,
                  primary: logIn ? "Log In" : joining ? "Join the Waitlist" : "Create Account",
                  working: working, onPrimary: submit) {
            VStack(alignment: .leading, spacing: 12) {
                DoorHeadline(lines: door.flow == .invite && door.inviter != nil
                             ? ["Join \(door.inviter!.first)", "on FAM"]
                             : joining ? ["Join the", "waitlist"] : ["Create your", "account"])
                Text(logIn ? "Welcome back."
                     : joining ? "Your email, and a phone number if you like. You\u{2019}ll join the waitlist and see your place."
                     : door.flow == .invite ? "Your email and a password, so your FAM is yours on any device."
                     : "So your topics and times are here tomorrow, on any device.")
                    .font(FAMFont.body(13)).foregroundStyle(FAMColor.textMuted)
                field("Email") {
                    TextField("you@example.com", text: $email)
                        .keyboardType(.emailAddress).textContentType(.emailAddress)
                        .textInputAutocapitalization(.never).autocorrectionDisabled()
                }
                if !joining {
                field("Password") {
                    // The eye, as the web's door has (§738) and AuthView's field.
                    HStack {
                        Group {
                            if showPassword {
                                TextField(logIn ? "your password" : "at least 8 characters", text: $password)
                            } else {
                                SecureField(logIn ? "your password" : "at least 8 characters", text: $password)
                            }
                        }
                        .textContentType(logIn ? .password : .newPassword)
                        .textInputAutocapitalization(.never).autocorrectionDisabled()
                        Button { showPassword.toggle() } label: {
                            Image(systemName: showPassword ? "eye.slash" : "eye")
                                .foregroundStyle(FAMColor.textMuted)
                        }
                        .accessibilityLabel(showPassword ? "Hide password" : "Show password")
                        .accessibilityAddTraits(showPassword ? .isSelected : [])
                    }
                }
                }
                // The join takes one too (§791).
                if !logIn {
                    field("Phone \u{00B7} optional") {
                        HStack {
                            Menu(country) {
                                ForEach(Self.codes, id: \.self) { c in Button(c) { country = c } }
                            }
                            .foregroundStyle(FAMColor.text)
                            TextField("(888) 888-8888", text: $phone)
                                .keyboardType(.phonePad).textContentType(.telephoneNumber)
                        }
                    }
                    if joining {
                        Text("By adding your number, you agree FAM may text you once, when you\u{2019}re let off the waitlist, with a link to claim your free month. Msg & data rates may apply. Reply STOP to opt out, HELP for help. See our [Privacy Policy](https://familiarize.net/privacy).")
                            .font(FAMFont.body(11.5)).foregroundStyle(FAMColor.textMuted)
                            .tint(FAMColor.copper)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                if !problem.isEmpty {
                    Label(problem, systemImage: "exclamationmark.circle.fill")
                        .font(FAMFont.body(12.5)).foregroundStyle(FAMColor.coral)
                }
                Button(logIn ? "New to FAM? Create an account" : "Already have an account? Log in") {
                    logIn.toggle(); problem = ""; showPassword = false
                }
                .font(FAMFont.body(12.5, .semibold)).foregroundStyle(FAMColor.text).underline()
                .frame(maxWidth: .infinity, minHeight: 44)
                if !logIn && !joining {
                    Button { agreed.toggle(); problem = "" } label: {
                        HStack(alignment: .top, spacing: 9) {
                            Image(systemName: agreed ? "checkmark.square.fill" : "square")
                                .foregroundStyle(agreed ? FAMColor.copper : FAMColor.textMuted)
                            Text("I agree to FAM\u{2019}s [terms and conditions](https://familiarize.net/terms) and the [privacy policy](https://familiarize.net/privacy), and I\u{2019}m 13 or older.")
                                .font(FAMFont.body(11.5)).foregroundStyle(FAMColor.textMuted)
                                .tint(FAMColor.copper)
                                .multilineTextAlignment(.leading)
                        }
                    }
                    .buttonStyle(.plain)
                    .accessibilityAddTraits(agreed ? .isSelected : [])
                }
            }
        }
    }

    private func field<F: View>(_ label: String, @ViewBuilder _ content: () -> F) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(label.uppercased()).font(FAMFont.mono(9.5)).tracking(1.3).foregroundStyle(FAMColor.textFaint)
            content()
                .padding(.horizontal, 12).frame(minHeight: 44)
                .background(FAMColor.surface, in: RoundedRectangle(cornerRadius: 12))
                .foregroundStyle(FAMColor.text)
        }
    }

    private func submit() {
        guard !working else { return }
        let mail = email.trimmingCharacters(in: .whitespacesAndNewlines)
        if mail.isEmpty || !mail.contains("@") { problem = "Enter your email address."; return }
        let joining = self.joining
        if !logIn && !joining && password.count < 8 { problem = "Use at least 8 characters for your password."; return }
        if !logIn && !joining && !agreed { problem = "Tick the box to agree to the Terms and conditions."; return }
        let digits = phone.filter(\.isNumber)
        working = true
        problem = ""
        Task {
            do {
                if logIn {
                    try await model.signIn(email: mail, password: password)
                    // An account that had finished its first run goes
                    // straight in: what this run picked is still theirs,
                    // plus what they followed (the web's `save`).
                    if door.guestStepsDone && model.stage == .ready && model.entry == nil {
                        await door.arrive(model, welcome: false)
                    }
                } else if joining {
                    // The waitlist's join: the email and an invite's code.
                    if let code = door.inviter?.code, !code.isEmpty { model.keepReferral(code) }
                    try await model.joinWaitlist(email: mail, password: "",
                                                 phone: digits.isEmpty ? "" : country + digits)
                } else {
                    try await model.doorSignUp(email: mail, password: password,
                                               phone: digits.isEmpty ? "" : country + digits,
                                               referral: door.inviter?.code ?? "")
                }
            } catch {
                problem = SocialModel.sentence(error, else: "That did not work. Try again.")
            }
            working = false
        }
    }
}

// MARK: - Signed in: the door's remaining steps

/// After Who are you?, the steps a run still owes: an invite's or a let-in
/// member's topics; a fresh download's were done before the account, so it
/// goes straight to the welcome screen.
struct DoorSignedIn: View {
    @EnvironmentObject private var model: AppModel
    @ObservedObject var door: DoorModel
    @State private var step: DoorModel.Step?
    @State private var arriving = false

    var body: some View {
        ZStack {
            switch step {
            case .topics?:
                // Then the welcome screen and the first brief (phase 2); the
                // free ears follow the first listen. Back is "Who are you?"
                // (§959): its answers are saved, so it shows them again.
                DoorTopicsStep(door: door, back: { backToIdentity() }, next: { arrive() })
                    .transition(DoorFront.push)
            default:
                DoorBackground().ignoresSafeArea()
                    .overlay { ProgressView().tint(FAMColor.copper) }
            }
        }
        .task { await begin() }
    }

    private func begin() async {
        if door.flow == .fresh && door.guestStepsDone { arrive(); return }
        // The tree first: the picks' headings and icons are read off it.
        await door.load(model.api)
        if door.flow == .fresh {
            // Let in off the waitlist, or signed in on a phone that never
            // finished: the member's steps, from their saved topics.
            door.reset(.member)
            await readSaved()
        } else if door.returning {
            // Back from the welcome screen (§959): what was saved, not an
            // empty list.
            door.returning = false
            await readSaved()
        }
        go(.topics)
    }

    /// The saved topics as the run's picks, with their stored ids (§747).
    private func readSaved() async {
        guard let prefs = try? await model.api.preferences(), prefs.saved == true else { return }
        door.memberRead = true
        let chosen = prefs.topicsChosen ?? []
        door.picks = chosen.map { door.entry($0.label ?? $0.id) }
        door.storedIDs = [:]
        for t in chosen {
            let key = (t.label ?? t.id).lowercased()
            if !key.isEmpty, door.storedIDs[key] == nil { door.storedIDs[key] = t.id }
        }
    }

    /// Topics' back (§959): "Who are you?" again, its answers read back
    /// from what was saved; the date of birth is gone once answered (D8).
    /// The picks stay on `door` for the way forward again.
    private func backToIdentity() {
        guard !arriving, FirstRunPace.allow() else { return }
        model.entry = .identity
    }

    private func go(_ next: DoorModel.Step) {
        withAnimation(.timingCurve(0.32, 0.72, 0, 1, duration: 0.34)) { step = next }
    }

    private func arrive() {
        guard !arriving else { return }
        arriving = true
        withAnimation(.easeIn(duration: 0.2)) { step = nil }
        Task { await door.arrive(model) }
    }
}
