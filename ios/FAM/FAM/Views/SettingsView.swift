import FAMSafety
import StoreKit
import SwiftUI

/// Settings (`#screen-settings`, `renderSettings`, shots 20-23): the web's
/// rows in the web's order and words, each an editor, never the first run
/// again (`op-profile-hub`). Toggle rows stay rows whose value reads On /
/// Off, as the web draws them. Dark mode is this device's (`fam.theme`,
/// light by default, §250). "Hey FAM" is drawn worded for iOS (`WakeRow`: it
/// listens only while FAM is open on screen), and only where the phone can
/// recognise speech (`no-dead-controls`). iOS adds what the web
/// has no need of: the sign-in methods (Apple, Google), under Account
/// settings. Friends is reached from the hub's friends count, Messages is a
/// tab - the web's groups, and no others.
struct SettingsView: View {
    @EnvironmentObject private var model: AppModel
    @EnvironmentObject private var you: YouModel
    @EnvironmentObject private var player: StreamPlayer
    @StateObject private var flow = AvatarFlow()

    @State private var editing = false
    @State private var locating = false
    @State private var interestsOpen = false
    @State private var activation: Activation?
    @State private var sheet: SettingsSheet?
    @State private var blocked: [BlockedPerson] = []
    @State private var plans: PlansPage?
    @State private var textAsk: TextAsk?
    @State private var page: LegalPage?
    /// Whether password reset mail works here (`RESET_READY`, `/api/auth/reset`).
    @State private var resetReady = false
    @AppStorage(FAMAPI.zoneKey) private var pinnedZone = ""
    /// "Dark mode", on this device only (`fam.theme`, the web's key).
    @AppStorage(FAMTheme.key) private var theme = FAMTheme.standard

    var body: some View {
        VStack(spacing: 0) {
            YouBackRow(title: "Settings") { back() }
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    // Private mode leads the page, as the web's (§638).
                    if model.listener?.authenticated == true {
                        privateModeRow
                    }
                    youGroup
                    appearanceGroup
                    listeningGroup
                    // Notifications (§562): an account's stored choices.
                    if model.listener?.authenticated == true {
                        NotificationRows(mixes: model.mixes) { sheet = .daily }
                    }
                    // "Hey FAM" (§158), only where the phone can recognise
                    // speech: after Notifications, as the web draws it.
                    if VoiceSearchModel.available {
                        WakeRow(wake: model.wake)
                    }
                    PrivacyRows(consent: model.consent, open: open)
                    accountGroup
                }
                .padding(.horizontal, 18)
                .padding(.top, 2)
                .padding(.bottom, 18)
            }
        }
        .background(FAMColor.background)
        .modifier(SettingsPresentations(flow: flow, editing: $editing, locating: $locating,
                                        interestsOpen: $interestsOpen, activation: $activation,
                                        sheet: $sheet, textAsk: $textAsk, page: $page,
                                        sheetView: sheetView, savePicture: savePicture))
        .task {
            // `checkResetReady().then(renderSettings)`: the note below the
            // account rows depends on it.
            resetReady = (try? await model.api.resetStatus())?.available ?? false
            await you.loadSettings()
            if model.listener?.authenticated == true { await model.mixes.loadPushState() }
        }
    }

    private func back() {
        if !model.youPath.isEmpty { model.youPath.removeLast() }
    }

    // MARK: - You

    private var youGroup: some View {
        VStack(alignment: .leading, spacing: 0) {
            SetGroup(text: "You", first: true)
            SetRow(label: "Name and handle", value: you.name.isEmpty ? "Not set" : you.name) { editing = true }
            SetRow(label: "Profile picture",
                   value: you.checkingPhoto ? "Checking photo\u{2026}"
                       : ((you.pendingAvatar ?? you.avatar).isEmpty ? "None" : "Set")) {
                flow.start(hasPicture: !you.avatar.isEmpty)
            }
            SetRow(label: "Where you are", value: you.placeLabel) { locating = true }
            SetRow(label: "Date of birth", value: birthValue) { editActivation() }
            SetRow(label: "Gender", value: genderValue) { editActivation() }
            SetRow(label: "Time zone", value: zoneSummary) { sheet = .zone }
        }
    }

    private var birthValue: String {
        guard let a = you.activation else { return "" }
        let b = a.birthDate ?? ""
        return b.isEmpty ? "Not set" : b
    }

    private var genderValue: String {
        guard let a = you.activation else { return "" }
        let g = a.gender ?? ""
        return (a.genders ?? []).first { $0.id == g }?.label ?? "Not set"
    }

    // MARK: - Appearance

    /// The web's row (`setTheme`): "Dark mode", On or Off, a tap turns it
    /// the other way. Light is the default (§250); the choice is this
    /// device's and survives signing out.
    private var appearanceGroup: some View {
        VStack(alignment: .leading, spacing: 0) {
            SetGroup(text: "Appearance")
            SetSwitchRow(label: "Dark mode", isOn: FAMTheme.isDark(theme)) { on in
                theme = on ? FAMTheme.dark : FAMTheme.light
                return true
            }
        }
    }

    // MARK: - Listening

    private var listeningGroup: some View {
        VStack(alignment: .leading, spacing: 0) {
            SetGroup(text: "Listening")
            // "Topics you follow" (§696): the wording is following, on the
            // row and the step it opens; a profile's line is still Interests.
            SetRow(label: "Topics you follow", value: you.interestsSummary) { interestsOpen = true }
            SetRow(label: "Listening history", value: "Last 2 weeks") { model.youPath.append(.history) }
            SetRow(label: "My Vibes") { model.youPath.append(.myVibe) }
            SetRow(label: "Save for Later") { model.youPath.append(.saved) }
            SetRow(label: "Default speed", value: FAMAPI.minutes(player.rate) + "x") { sheet = .speed }
            SetSwitchRow(label: "Keep the voice's pitch", isOn: player.keepsPitch) { on in
                setPitch(on)
                return true
            }
            // Always drawn (`renderSettings`), the label falling back as the
            // web's `voiceLabel` does; a tap with no bank says so.
            SetRow(label: "Voice for your searches", value: voiceValue) { openVoices() }
        }
    }

    private func voiceLabel(_ page: VoicesPage) -> String {
        page.voices.first { $0.id == page.selected }?.label ?? ""
    }

    /// `voiceLabel(selectedVoice)`: the chosen voice, else the bank's
    /// first, else nothing before the bank has loaded (§703).
    private var voiceValue: String {
        guard let page = you.voices, !page.voices.isEmpty else { return "" }
        let chosen = voiceLabel(page)
        return chosen.isEmpty ? page.voices[0].label : chosen
    }

    /// `openVoiceMenu('settings')`: the bank, asked again once if it has
    /// not come; "No voices reported by the server" if it still has none.
    private func openVoices() {
        if let page = you.voices, !page.voices.isEmpty {
            sheet = .voice
            return
        }
        Task {
            await you.reloadVoices()
            if let page = you.voices, !page.voices.isEmpty {
                sheet = .voice
            } else {
                model.nowPlaying.say("No voices reported by the server")
            }
        }
    }

    private func setPitch(_ on: Bool) {
        player.setKeepsPitch(on)
        model.nowPlaying.say(on ? "Speed changes keep the voice's pitch" : "Speed changes will shift the voice's pitch")
    }

    // MARK: - Private mode

    /// `private_mode` (§638): what this listener plays and searches is shown
    /// to nobody; their vibes still reach the people who follow them. The
    /// web's row and note, word for word.
    private var privateModeRow: some View {
        let on = you.prefs?.privateMode ?? false
        return VStack(alignment: .leading, spacing: 0) {
            SetSwitchRow(label: "Private mode", isOn: on) { next in await setPrivateMode(next) }
            SetNote(text: "While it\u{2019}s on, nobody sees what you listen to or search \u{2014} not on friends\u{2019} cards, the friends rail or the player. People who follow you still see what you vibe.")
        }
    }

    /// Flipped on the tap by its row; refused, the row flips back (§647).
    private func setPrivateMode(_ on: Bool) async -> Bool {
        if await you.savePreference(["private_mode": on]) {
            model.nowPlaying.say(on ? "Private mode is on" : "Private mode is off")
            return true
        }
        model.nowPlaying.say("Could not save that")
        return false
    }

    // MARK: - Account settings

    private var accountGroup: some View {
        VStack(alignment: .leading, spacing: 0) {
            SetGroup(text: "Account settings")
            SetRow(label: "Subscription", value: you.planLabel ?? "\u{2014}") { openPlans() }
            // The same switch as searchFAM's Private bubble (§285).
            SetSwitchRow(label: "Private search", isOn: model.privateSearch) { on in
                model.setPrivateSearch(on)
                return true
            }
            SetNote(text: "While it\u{2019}s on, every search and Go Deeper you start stays out of the episode library, off your friends\u{2019} DailyFAM and your listening history, and doesn\u{2019}t teach your feed.")
            SetSwitchRow(label: "Show my name on episodes I searched",
                         isOn: you.prefs?.searchesPublic ?? false) { on in await setSearchesPublic(on) }
            SetNote(text: "When it\u{2019}s on, anyone who opens an episode you searched can see your @handle in the player\u{2019}s menu.")
            // FAM Ambassador (§648): the code an admin gave them, entered once.
            if model.listener?.ambassador == true {
                SetRow(label: "FAM Ambassador code", value: "Ambassador")
            } else {
                SetRow(label: "FAM Ambassador code", value: "Add code") { askAmbassadorCode() }
            }
            // A relay address reads "Apple · private email" (§959, D10).
            SetRow(label: "Signed in as", value: model.listener?.shownEmail ?? "")
            SetRow(label: "Sign-in methods", value: methodsValue) { model.youPath.append(.signInMethods) }
            // "Set a password" whenever the account has none (§571), opening
            // the first-password flow directly (`passwordSettingsRow`).
            SetRow(label: PasswordChange.label(you.account)) {
                PasswordChange.open(model: model, account: you.account, ask: $textAsk)
            }
            SetRow(label: "Log out") { Task { await model.signOut() } }
            SetRow(label: "Delete account", danger: true) { sheet = .delete }
            // The web's note, word for word (`passwordSettingsNote`, §571).
            SetNote(text: Self.passwordNote(hasPassword: you.account?.hasPassword, resetReady: resetReady)
                    + "Deleting your account is immediate and can\u{2019}t be undone.")
        }
    }

    /// `enterAmbassadorCode` (§648): the code in the web's modal; in, a
    /// toast, and the plan read again so Subscription says Unlimited.
    private func askAmbassadorCode() {
        textAsk = TextAsk(title: "FAM Ambassador code", placeholder: "FAM-XXXX-XXXX",
                          button: "Add") { code in
            Task {
                if let problem = await model.enterAmbassadorCode(code) {
                    model.nowPlaying.say(problem)
                } else {
                    model.nowPlaying.say("You\u{2019}re a FAM Ambassador")
                    await you.loadSettings()
                }
            }
        }
    }

    /// `passwordSettingsNote()`: with no password, why to set one; with no
    /// reset mail, to keep it safe; else nothing.
    static func passwordNote(hasPassword: Bool?, resetReady: Bool) -> String {
        if hasPassword == false {
            return "Set a password so you can sign back in on any device"
                + (resetReady ? ". " : "; password reset isn\u{2019}t available yet. ")
        }
        return resetReady ? ""
            : "Password reset isn\u{2019}t available yet, so keep your password somewhere safe. "
    }

    private var methodsValue: String {
        guard let a = you.account else { return "" }
        var names: [String] = []
        if a.hasPassword { names.append("Email") }
        if a.identities.contains(where: { $0.provider == "apple" }) { names.append("Apple") }
        if a.identities.contains(where: { $0.provider == "google" }) { names.append("Google") }
        return names.joined(separator: ", ")
    }

    // MARK: - Time zone (`listener-clock`; on this device only)

    static let zones: [(String, String)] = [
        ("America/New_York", "Eastern"), ("America/Chicago", "Central"),
        ("America/Denver", "Mountain"), ("America/Phoenix", "Arizona"),
        ("America/Los_Angeles", "Pacific"), ("America/Anchorage", "Alaska"),
        ("Pacific/Honolulu", "Hawaii"), ("Europe/London", "London"),
        ("Europe/Paris", "Central Europe"), ("Asia/Kolkata", "India"),
        ("Asia/Tokyo", "Tokyo"), ("Australia/Sydney", "Sydney"),
    ]

    static func zoneLabel(_ id: String) -> String {
        if let known = zones.first(where: { $0.0 == id }) { return known.1 }
        let last = id.split(separator: "/").last.map(String.init) ?? id
        return last.replacingOccurrences(of: "_", with: " ")
    }

    private var zoneSummary: String {
        if !pinnedZone.isEmpty { return Self.zoneLabel(pinnedZone) }
        return "Automatic (" + Self.zoneLabel(TimeZone.current.identifier) + ")"
    }

    private func setZone(_ id: String) {
        pinnedZone = id
        // The daily reminder and quiet hours keep the same clock (§562).
        if model.listener?.authenticated == true {
            let mixes = model.mixes
            Task { await mixes.sendZone() }
        }
        model.nowPlaying.say(id.isEmpty ? "Episodes use this device\u{2019}s time"
                                        : "Episodes use " + Self.zoneLabel(id) + " time")
    }

    // MARK: - The sheets

    @ViewBuilder private func sheetView(_ kind: SettingsSheet) -> some View {
        switch kind {
        case .zone: YouSheet(items: zoneItems).environmentObject(model)
        case .speed: YouSheet(items: speedItems).environmentObject(model)
        case .voice: YouSheet(items: voiceItems).environmentObject(model)
        case .aiOff: YouSheet(items: aiOffItems).environmentObject(model)
        case .blocked: YouSheet(items: blockedItems).environmentObject(model)
        case .delete: YouSheet(items: deleteItems).environmentObject(model)
        case .plans: PlansSheet(page: plans, fetch: true).environmentObject(model)
        case .daily: YouSheet(items: dailyItems).environmentObject(model)
        }
    }

    private var zoneItems: [YouSheetItem] {
        let tick = "  \u{2713}"
        var items = [YouSheetItem(label: "Time zone for your episodes", group: true)]
        let auto = "Automatic (" + Self.zoneLabel(TimeZone.current.identifier) + ")" + (pinnedZone.isEmpty ? tick : "")
        items.append(YouSheetItem(label: auto) { setZone("") })
        for z in Self.zones {
            let id = z.0
            items.append(YouSheetItem(label: z.1 + (pinnedZone == id ? tick : "")) { setZone(id) })
        }
        return items
    }

    /// `openDailyTimeMenu` (§562): when I usually listen, eight times, Off -
    /// the current choice ticked.
    private var dailyItems: [YouSheetItem] {
        let tick = "  \u{2713}"
        let mixes = model.mixes
        let p = mixes.pushPrefs
        let daily = p?.daily ?? false
        let chosen = p?.dailyAt ?? ""
        var items = [YouSheetItem(label: "Daily reminder", group: true)]
        items.append(YouSheetItem(label: "When I usually listen" + (chosen.isEmpty && daily ? tick : "")) {
            Task { await mixes.setDailyTime("") }
        })
        for t in NotificationRows.times {
            items.append(YouSheetItem(label: MixesModel.timeLabel(t) + (daily && chosen == t ? tick : "")) {
                Task { await mixes.setDailyTime(t) }
            })
        }
        items.append(YouSheetItem(label: "Off" + (p?.daily == false ? tick : "")) {
            Task { await mixes.setPushSwitch("daily", on: false) }
        })
        return items
    }

    /// The default speed and, under "Voice", the pitch (`openSpeedMenu`).
    private var speedItems: [YouSheetItem] {
        let tick = "  \u{2713}"
        var items: [YouSheetItem] = []
        let p = player
        for s in [0.5, 0.8, 1.0, 1.2, 1.5, 2.0] {
            items.append(YouSheetItem(label: FAMAPI.minutes(s) + "x" + (s == player.rate ? tick : "")) {
                p.setRate(s)
            })
        }
        items.append(YouSheetItem(label: "Voice", group: true))
        items.append(YouSheetItem(label: "Keep the voice's pitch" + (player.keepsPitch ? tick : "")) {
            setPitch(!p.keepsPitch)
        })
        return items
    }

    /// The voice bank (`openVoiceMenu('settings')`, §147): kept on the
    /// server, so the next search is spoken in it.
    private var voiceItems: [YouSheetItem] {
        let tick = "  \u{2713}"
        var items = [YouSheetItem(label: "Voice for your searches", group: true)]
        let selected = you.voices?.selected ?? ""
        for v in you.voices?.voices ?? [] {
            let id = v.id
            items.append(YouSheetItem(label: v.label + (id == selected ? tick : "")) { chooseVoice(id) })
        }
        return items
    }

    /// A standing choice, not a pick for the next search (§447).
    private func chooseVoice(_ id: String) {
        guard id != (you.voices?.selected ?? "") else { return }
        model.chooseVoice(id, fromSettings: true)
    }

    private var aiOffItems: [YouSheetItem] {
        [YouSheetItem(label: "Stop sending your questions to AI? Searches, Go Deeper and attachments will ask again first.",
                      group: true),
         YouSheetItem(label: "Turn off", danger: true) {
             Task { await model.consent.answer(false) }
         }]
    }

    private var blockedItems: [YouSheetItem] {
        var items = [YouSheetItem(label: "Blocked people \u{00B7} tap to unblock", group: true)]
        for person in blocked {
            let handle = person.handle
            let label = person.name.isEmpty ? "@" + handle : person.name
            let sub = person.name.isEmpty ? "" : "@" + handle
            items.append(YouSheetItem(label: label, sub: sub) { unblock(handle) })
        }
        return items
    }

    private var deleteItems: [YouSheetItem] {
        [YouSheetItem(label: "This deletes everything FAM holds about you, now. It cannot be undone.", group: true),
         YouSheetItem(label: "Delete my account", danger: true) { deleteAccount() }]
    }

    // MARK: - Actions

    private func open(_ action: PrivacyAction) {
        switch action {
        case .aiOff: sheet = .aiOff
        case .aiAsk:
            Task {
                if await model.consent.ensure() { model.nowPlaying.say("Allowed") }
            }
        case .counting(let on): setCounting(on)
        case .blocked: openBlocked()
        case .page(let path): page = LegalPage(url: model.api.base.appendingPathComponent(path))
        case .activationValue: break
        case .tour:
            // `startTourFromSettings`: the same tour, from the top; whatever
            // was open closes into its first screen.
            model.youPath = []
            model.tour.start()
        }
    }

    /// `editActivation`: read afresh, then the editor.
    private func editActivation() {
        Task {
            if let found = await you.loadActivation() {
                activation = found
            } else {
                model.nowPlaying.say("Couldn\u{2019}t reach FAM. Try again.")
            }
        }
    }

    private func setCounting(_ on: Bool) {
        Task {
            do {
                try await model.api.setCounted(on, version: you.activation?.counting?.version)
                _ = await you.loadActivation()
            } catch {
                model.nowPlaying.say("Couldn\u{2019}t save that. Try again.")
            }
        }
    }

    private func openBlocked() {
        Task {
            // A list that could not be read is no list (`loadBlocked`
            // answers []), so the same sentence either way.
            let people = (try? await model.safety.blocked()) ?? []
            if people.isEmpty {
                model.nowPlaying.say("You haven\u{2019}t blocked anyone")
                return
            }
            blocked = people
            sheet = .blocked
        }
    }

    private func unblock(_ handle: String) {
        Task {
            do {
                try await model.safety.unblock(handle: handle)
                model.nowPlaying.say("Unblocked @" + handle)
            } catch {
                model.nowPlaying.say("Couldn\u{2019}t unblock them")
            }
            await you.refreshBlocked()
        }
    }

    /// `openPlans`: open at once on "Loading your plan…", filled when the
    /// server answers.
    private func openPlans() {
        plans = nil
        sheet = .plans
    }

    private func setSearchesPublic(_ on: Bool) async -> Bool {
        if await you.savePreference(["searches_public": on]) {
            model.nowPlaying.say(on ? "Your @handle shows on episodes you searched"
                                    : "Episodes you searched no longer name you")
            return true
        }
        model.nowPlaying.say("Could not save that")
        return false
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

    /// The picture from Settings: with no name or handle yet, the web says
    /// so and opens Edit profile.
    private func savePicture(_ url: String) {
        let name = you.name
        let handle = you.handle
        guard !name.isEmpty, handle.count >= 3 else {
            model.nowPlaying.say("Set your name and handle first")
            editing = true
            return
        }
        // Shown at once - here and on yourFAM - with "Checking photo…"
        // until the image check answers (§645's changes-land B).
        you.pendingAvatar = url
        you.checkingPhoto = true
        Task {
            if let refusal = await you.saveAvatar(url, name: name, handle: handle) {
                you.pendingAvatar = nil
                you.checkingPhoto = false
                model.nowPlaying.say(refusal)
            } else {
                you.checkingPhoto = false
                var still = Transaction()
                still.disablesAnimations = true
                withTransaction(still) { you.pendingAvatar = nil }
                model.nowPlaying.say("Picture saved")
            }
        }
    }
}

/// Which bottom sheet Settings has up.
enum SettingsSheet: String, Identifiable {
    case zone, speed, voice, aiOff, blocked, delete, plans, daily
    var id: String { rawValue }
}

/// Settings' Notifications group (§562, `renderSettings`): the daily
/// reminder, big stories and your teams' final scores, kept on the server
/// for the account. Where the server cannot deliver at all, its reason
/// alone, as the web says it. iPhone notifications need Apple's push
/// service, which comes after 1.0, so the group says plainly that this
/// phone is not told yet (`no-dead-controls`): the choices are kept, and
/// govern any browser where the listener allowed FAM's notifications.
struct NotificationRows: View {
    @ObservedObject var mixes: MixesModel
    let openDaily: () -> Void

    /// `openDailyTimeMenu`'s times.
    static let times = ["06:30", "07:00", "07:30", "08:00", "08:30", "12:00", "17:30", "21:00"]

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            SetGroup(text: "Notifications")
            if let push = mixes.push, !push.available {
                SetNote(text: push.reason ?? MixesModel.iPhoneLater)
            } else if let p = mixes.pushPrefs {
                SetRow(label: "Daily reminder", value: mixes.dailyTimeSummary) { openDaily() }
                SetSwitchRow(label: "Big stories", isOn: p.breaking) { on in
                    await mixes.setPushSwitch("breaking", on: on)
                    return mixes.pushPrefs?.breaking == on
                }
                SetSwitchRow(label: "Your teams\u{2019} final scores", isOn: p.finals) { on in
                    await mixes.setPushSwitch("finals", on: on)
                    return mixes.pushPrefs?.finals == on
                }
                SetNote(text: "One reminder a day when all your playlists are ready. Big stories reach you on their own when they name something you follow; a story for everyone is checked by a person first. Nothing arrives between 10 PM and 8 AM except your daily reminder.")
                SetNote(text: MixesModel.iPhoneLater + " Your choices here are kept, and reach any browser where you allowed FAM\u{2019}s notifications.")
            }
        }
    }
}

/// What a privacy row asks Settings to do.
enum PrivacyAction {
    case aiOff, aiAsk, counting(Bool), blocked, page(String), activationValue
    /// "Take the tour" (§594): Settings closes into its first screen.
    case tour
}

/// Everything Settings presents, kept out of its body.
private struct SettingsPresentations<Sheet: View>: ViewModifier {
    @EnvironmentObject private var model: AppModel
    @ObservedObject var flow: AvatarFlow
    @Binding var editing: Bool
    @Binding var locating: Bool
    @Binding var interestsOpen: Bool
    @Binding var activation: Activation?
    @Binding var sheet: SettingsSheet?
    @Binding var textAsk: TextAsk?
    @Binding var page: LegalPage?
    let sheetView: (SettingsSheet) -> Sheet
    let savePicture: (String) -> Void

    func body(content: Content) -> some View {
        content
            .avatarFlow(flow, model: model, save: savePicture)
            .textModal($textAsk)
            .famSheet(item: $sheet) { kind in sheetView(kind) }
            .sheet(item: $page) { p in SafariView(url: p.url).ignoresSafeArea().tourCover() }
            .pageSheetCover(isPresented: $editing) { IdentityView(mode: .edit).famObjects(model) }
            .pageSheetCover(isPresented: $locating) { LocationView().famObjects(model) }
            .pageSheetCover(isPresented: $interestsOpen) { TopicsEditorView().famObjects(model) }
            .famSheet(item: $activation) { a in
                ActivationCard(activation: a).famObjects(model)
            }
    }
}

extension Activation: Identifiable {
    var id: String { (birthDate ?? "") + "|" + (gender ?? "") }
}

/// Privacy and safety (App Store 1.2, 5.1.2(i)): the AI answer, being
/// counted, blocked people, and the three pages. Observes the consent so
/// its row follows a yes given anywhere.
struct PrivacyRows: View {
    @ObservedObject var consent: ConsentModel
    let open: (PrivacyAction) -> Void
    @EnvironmentObject private var you: YouModel

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            SetGroup(text: "Privacy and safety")
            // Asks first, and moves on the answer (§645).
            SetSwitchRow(label: "Send my questions to AI", isOn: consent.current?.given == true,
                         asks: true) { _ in
                open(consent.current?.given == true ? .aiOff : .aiAsk)
                return true
            }
            SetNote(text: "FAM writes episodes for what you ask with Anthropic\u{2019}s Claude, and searches for sources with Parallel and Perplexity. Turn this off and you can still listen to everything FAM writes ahead.")
            SetSwitchRow(label: "Count me in FAM\u{2019}s totals", isOn: counted) { on in
                await setCounting(on)
            }
            SetNote(text: "FAM counts what groups of listeners hear, by age group, gender and region, only in groups of 100 or more. You\u{2019}re never picked out, and none of it is shown or sent to anyone.")
            SetRow(label: "Blocked people", value: blockedValue) { open(.blocked) }
            SetRow(label: "Terms and conditions") { open(.page("terms")) }
            SetRow(label: "Privacy policy") { open(.page("privacy")) }
            SetRow(label: "Help and support") { open(.page("support")) }
            // The first run's tour (§594), from the top.
            SetRow(label: "Take the tour") { open(.tour) }
        }
    }

    private var counted: Bool { you.activation?.counting?.counted ?? false }

    /// Flipped on the tap; refused, back with the web's sentence.
    private func setCounting(_ on: Bool) async -> Bool {
        do {
            try await you.api.setCounted(on, version: you.activation?.counting?.version)
            _ = await you.loadActivation()
            return true
        } catch {
            you.say("Couldn\u{2019}t save that. Try again.", nil, nil)
            return false
        }
    }

    /// "Allowed", "Off", "Not asked yet", or nothing while it loads.
    private var aiValue: String {
        guard let c = consent.current else { return "" }
        if c.given { return "Allowed" }
        return c.asked ? "Off" : "Not asked yet"
    }

    private var blockedValue: String {
        guard let n = you.blockedCount else { return "" }
        return n == 0 ? "None" : String(n)
    }
}

/// "Say “Hey FAM” to search", On / Off, and the note under it. The web's
/// note says the microphone listens "whenever FAM is open"; iOS lets no app
/// listen in the background, so here it is "open on screen", and it says so.
struct WakeRow: View {
    @ObservedObject var wake: WakeListener

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            SetSwitchRow(label: "Say \u{201C}Hey FAM\u{201D} to search", isOn: wake.isOn) { on in
                wake.set(on)
                return true
            }
            SetNote(text: "Say \u{201C}Hey FAM\u{201D} or \u{201C}What\u{2019}s up FAM\u{201D} to search by voice. While it\u{2019}s on, the microphone listens whenever FAM is open on your screen and nothing is playing. iPhone lets no app listen in the background, so it stops when you leave FAM.")
        }
    }
}

// MARK: - Your details: date of birth, place, gender (`#activationOverlay`)

/// "Your details" (shot 35): the date (required, under 13 asked to be
/// confirmed, §411), one box for the place, the gender chips (the chosen
/// one tapped again clears it), the counting notice with its Privacy
/// policy link, Continue once a date is set. Every help line is the server's.
struct ActivationCard: View {
    let activation: Activation
    /// The first time it is owed, at launch (`openActivation(false)`): the
    /// server's title, no X and no closing by the backdrop - the date is
    /// required - and nothing toasted on Continue.
    var owed = false
    @EnvironmentObject private var model: AppModel
    @EnvironmentObject private var you: YouModel
    @Environment(\.dismiss) private var dismiss
    @State private var date = Date()
    @State private var dateSet = false
    @State private var place = ""
    @State private var placeShown = ""
    @State private var gender = ""
    @State private var confirm: String?
    @State private var gone: String?
    @State private var working = false

    var body: some View {
        ModalCard(close: { if gone == nil && !owed { dismiss() } }) {
            if let gone {
                // The web draws the message as the card's `modal-title`.
                Text(gone)
                    .font(FAMFont.heading(16, .medium))
                    .foregroundStyle(FAMColor.text)
                    .fixedSize(horizontal: false, vertical: true)
                ModalButton(label: "OK", primary: true, wide: true) { finishGone() }
                    .padding(.top, 16)
            } else if let confirm {
                confirmView(confirm)
            } else {
                // A small phone, a large text size or the keyboard scrolls
                // the card rather than cutting it (§589).
                ScrollsWhenTall { form }
            }
        }
        .onAppear { fill() }
    }

    private var form: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .top) {
                Text(owed ? (activation.title ?? "A few things before you start") : "Your details")
                    .font(FAMFont.heading(16))
                    .foregroundStyle(FAMColor.text)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer()
                if !owed {
                    CloseCircle(label: "Close") { dismiss() }
                }
            }
            .padding(.bottom, 10)
            FieldLabel(text: "Date of birth")
            DatePicker("", selection: dateBinding, in: ...Date(), displayedComponents: .date)
                .labelsHidden()
                .datePickerStyle(.compact)
                .tint(FAMColor.copper)
                // Until a date is picked the field says so, rather than
                // showing today as if it were an answer. The picker stays
                // underneath, nearly clear (UIKit ignores taps below 0.01),
                // so a tap still opens its calendar.
                .opacity(dateSet ? 1 : 0.02)
                .overlay {
                    if !dateSet {
                        Text("Select your birthday")
                            .font(FAMFont.body(13))
                            .foregroundStyle(FAMColor.textFaint)
                            .lineLimit(1)
                            .minimumScaleFactor(0.7)
                            .padding(.horizontal, 8)
                            .frame(maxWidth: .infinity, maxHeight: .infinity)
                            .background(FAMColor.background, in: RoundedRectangle(cornerRadius: 6))
                            .allowsHitTesting(false)
                            .accessibilityHidden(true)
                    }
                }
                .accessibilityLabel("Date of birth")
                .accessibilityValue(dateSet ? "" : "Not set")
            help(activation.help?.birthDate)
            FieldLabel(text: "Where you live", optional: true).padding(.top, 12)
            TextField("", text: $place, prompt: Text("Town or city").foregroundColor(FAMColor.textFaint))
                // Return presses Continue once it can (the owner's 11.14 notes).
                .submitLabel(.go)
                .onSubmit { if dateSet && !working { submit(confirmed: false) } }
                .youInput()
            help(activation.help?.location)
            FieldLabel(text: "Gender", optional: true).padding(.top, 12)
            FlowRow(spacing: 8) {
                ForEach(activation.genders ?? [], id: \.id) { g in genderChip(g) }
            }
            help(activation.help?.gender)
            notice
            ModalButton(label: "Continue", primary: true, wide: true, enabled: dateSet && !working) {
                submit(confirmed: false)
            }
            .padding(.top, 14)
        }
    }

    private var dateBinding: Binding<Date> {
        Binding(get: { date }, set: { date = $0; dateSet = true })
    }

    @ViewBuilder private func help(_ text: String?) -> some View {
        if let text, !text.isEmpty {
            Text(text)
                .font(FAMFont.body(11))
                .foregroundStyle(FAMColor.textMuted)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 6)
        }
    }

    private func genderChip(_ g: ActivationGender) -> some View {
        let on = gender == g.id
        return Button { gender = on ? "" : g.id } label: {
            Text(g.label)
                .font(FAMFont.body(12))
                .foregroundStyle(on ? FAMColor.ink : FAMColor.text)
                .padding(.horizontal, 12)
                .frame(minHeight: 32)
                .background(on ? FAMColor.copper : FAMColor.background, in: Capsule())
                .overlay(Capsule().stroke(on ? FAMColor.copper : FAMColor.borderStrong))
        }
        .buttonStyle(.press)
        .accessibilityAddTraits(on ? .isSelected : [])
    }

    /// The counting notice, worded by the server, with its Privacy policy link.
    @ViewBuilder private var notice: some View {
        let n = activation.counting?.notice
        let words = n?.body ?? ""
        if !words.isEmpty {
            let path = n?.privacyUrl ?? ""
            let address = model.api.base.absoluteString + path
            let link = path.isEmpty ? "" : " [Privacy policy](" + address + ")"
            let text = (try? AttributedString(markdown: words + link)) ?? AttributedString(words)
            Text(text)
                .font(FAMFont.body(11.5))
                .foregroundStyle(FAMColor.textMuted)
                .tint(FAMColor.copper)
                .lineSpacing(4)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 12)
                .inAppLinks()
        }
    }

    private func confirmView(_ question: String) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            Text(question)
                .font(FAMFont.heading(16))
                .foregroundStyle(FAMColor.text)
                .fixedSize(horizontal: false, vertical: true)
            // `.modal-btns.stack`: Yes above Change it, both full width.
            VStack(spacing: 8) {
                ModalButton(label: "Yes", primary: true, wide: true, enabled: !working) { submit(confirmed: true) }
                ModalButton(label: "Change it", wide: true) { confirm = nil }
            }
            .padding(.top, 16)
        }
    }

    private func fill() {
        if let b = activation.birthDate, !b.isEmpty, let d = Self.day.date(from: String(b.prefix(10))) {
            date = d
            dateSet = true
        }
        let label = activation.location?.label ?? ""
        place = label
        placeShown = label
        gender = activation.gender ?? ""
    }

    static let day: DateFormatter = {
        let f = DateFormatter()
        f.calendar = Calendar(identifier: .gregorian)
        f.locale = Locale(identifier: "en_US_POSIX")
        f.timeZone = TimeZone(identifier: "UTC")
        f.dateFormat = "yyyy-MM-dd"
        return f
    }()

    private func submit(confirmed: Bool) {
        guard dateSet else { return }
        var body: [String: Any] = ["birth_date": Self.localDay(date), "gender": gender]
        let typed = place.trimmingCharacters(in: .whitespacesAndNewlines)
        if typed != placeShown {
            body["city"] = typed
            body["region"] = NSNull()
            body["country"] = NSNull()
        }
        if confirmed { body["confirm_under_13"] = true }
        working = true
        Task {
            do {
                let answer = try await model.api.saveActivation(body)
                working = false
                if let question = answer.confirm, !question.isEmpty {
                    confirm = question
                    return
                }
                if answer.deleted == true {
                    gone = answer.message ?? "We've deleted your account."
                    return
                }
                if !owed { model.nowPlaying.say("Saved") }
                _ = await you.loadActivation()
                await you.loadPrefs()
                dismiss()
            } catch {
                working = false
                model.nowPlaying.say(SocialModel.sentence(error, else: "Couldn\u{2019}t save that. Try again."))
            }
        }
    }

    /// The day the picker shows, in the phone's own calendar.
    static func localDay(_ d: Date) -> String {
        let c = Calendar.current.dateComponents([.year, .month, .day], from: d)
        return String(format: "%04d-%02d-%02d", c.year ?? 2000, c.month ?? 1, c.day ?? 1)
    }

    private func finishGone() {
        dismiss()
        let app = model
        Task { @MainActor in
            try? await Task.sleep(nanoseconds: 350_000_000)
            app.accountErased()
        }
    }
}

// MARK: - Subscription (`openPlans`, shot 36)

/// "YOUR PLAN": the plan this account is on, then (§657) the three plans
/// for sale with Apple's price, bought through Apple's sheet; Manage
/// subscription, the FAM plan's code, joining one, and Restore purchases.
/// The server decides every plan - a purchase is sent there signed, and
/// the sheet re-reads `/api/plans` afterwards.
struct PlansSheet: View {
    let page: PlansPage?
    /// Asked as it opens (`openPlans`, from the limit card's "See plans"):
    /// "Loading your plan…" until the answer, then the plans or why not.
    var fetch: Bool = false
    @EnvironmentObject private var model: AppModel
    @Environment(\.dismiss) private var dismiss
    @State private var fetched: PlansPage?
    /// The plans have been asked for and answered (or not).
    @State private var asked = false
    @State private var joining = false
    @State private var joinCode = ""
    /// Apple's products for the three plans, once loaded (`FAMStore.load`).
    @State private var products: [String: Product] = [:]
    /// A purchase or restore is under way: the plan rows wait.
    @State private var busy = false
    @State private var productsAsked = false
    /// The Student plan's .edu check (§658): the address, then the code.
    @State private var studentStep: StudentStep?
    @State private var studentEmail = ""
    @State private var studentCode = ""
    @State private var studentSentTo = ""

    enum StudentStep { case email, code }

    private var shown: PlansPage? { fetched ?? page }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    Text("Your plan").monoLabel(9.5, color: FAMColor.textFaint, tracking: 1.14)
                        .padding(.bottom, 14)
                    if let page = shown {
                        content(page)
                    } else if fetch && !asked {
                        Text("Loading your plan\u{2026}")
                            .font(FAMFont.body(12))
                            .foregroundStyle(FAMColor.textMuted)
                    } else {
                        Text("Plans could not load. Check your connection and try again.")
                            .font(FAMFont.body(12))
                            .foregroundStyle(FAMColor.textMuted)
                    }
                }
                .padding(.horizontal, 22)
                .padding(.top, 20)
            }
            SheetCancelLabel(label: "Close") { dismiss() }
        }
        .padding(.bottom, 12)
        .background(FAMColor.surface)
        .task {
            async let loaded: Void = model.store.load()
            if fetch || page == nil { fetched = try? await model.api.plans() }
            asked = true
            await loaded
            products = model.store.products
            productsAsked = true
        }
        .alert("Verify you\u{2019}re a student",
               isPresented: Binding(get: { studentStep == .email },
                                    set: { if !$0 && studentStep == .email { studentStep = nil } })) {
            TextField("you@school.edu", text: $studentEmail)
                .textInputAutocapitalization(.never)
                .keyboardType(.emailAddress)
            Button("Send code") { sendStudentCode() }
            Button("Cancel", role: .cancel) { studentStep = nil }
        } message: {
            Text("The Student plan is for college students. Enter your school email - it ends in .edu.")
        }
        .alert("Enter your code",
               isPresented: Binding(get: { studentStep == .code },
                                    set: { if !$0 && studentStep == .code { studentStep = nil } })) {
            TextField("6-digit code", text: $studentCode)
                .keyboardType(.numberPad)
            Button("Verify") { confirmStudent() }
            Button("Cancel", role: .cancel) { studentStep = nil }
        } message: {
            Text("We sent a code to \(studentSentTo).")
        }
        .alert("Join a FAM plan", isPresented: $joining) {
            TextField("Code", text: $joinCode)
                .textInputAutocapitalization(.characters)
            Button("Join") { join() }
            Button("Cancel", role: .cancel) { joinCode = "" }
        } message: {
            Text("Enter the code the person paying for the FAM plan gave you.")
        }
    }

    @ViewBuilder private func content(_ page: PlansPage) -> some View {
        let current = page.current ?? "free"
        let mine = page.tiers.first { $0.name == current }
        let sub = page.subscription
        let paying = !(sub?.plan ?? "").isEmpty
        row(name: mine?.label ?? current, blurb: mine?.blurb,
            detail: mine.map(Self.limits), tick: true)
        if paying {
            action("Manage subscription",
                   sub?.store == "apple" ? "Change or cancel it with Apple"
                                         : "You subscribed on the web \u{2014} manage it there") {
                if sub?.store == "apple" { manageWithApple() }
            }
        }
        if sub?.plan == "fam" {
            action("Invite someone to your FAM plan",
                   "\(sub?.famMembers ?? 0) of 3 places taken") { invite() }
        }
        if !paying && current != "unlimited" {
            ForEach(page.offers ?? [], id: \.plan) { offer in
                let product = products[offer.plan]
                row(name: offer.label, blurb: offer.blurb,
                    detail: product.map { $0.displayPrice + " a month" }, tick: false) {
                    buy(offer.plan)
                }
                .disabled(product == nil || busy)
            }
            if productsAsked && (page.offers ?? []).isEmpty == false && products.isEmpty {
                EmptyNote(text: "Subscriptions couldn\u{2019}t load from the App Store. Try again in a minute.")
                    .padding(.top, 6)
            }
            if (sub?.famMemberOf ?? "").isEmpty {
                action("Have a FAM plan code?", "Join somebody\u{2019}s FAM plan") { joining = true }
            }
            action("Restore purchases", "Already subscribed with this Apple ID") { restore() }
            Text(terms)
                .font(FAMFont.body(10.5))
                .foregroundStyle(FAMColor.textFaint)
                .lineSpacing(2)
                .fixedSize(horizontal: false, vertical: true)
                .inAppLinks()
                .padding(.top, 14)
        }
    }

    /// App Review 3.1.2: what an auto-renewing subscription is, beside it.
    private var terms: AttributedString {
        let base = model.api.base.absoluteString
        let markdown = "Payment is charged to your Apple ID. Subscriptions renew monthly unless cancelled at least 24 hours before the period ends; manage or cancel them in your Apple ID settings. [Terms](\(base)/terms) \u{00B7} [Privacy](\(base)/privacy)"
        return (try? AttributedString(markdown: markdown)) ?? AttributedString(markdown)
    }

    private func row(name: String, blurb: String?, detail: String?, tick: Bool,
                     tap: (() -> Void)? = nil) -> some View {
        Button { tap?() } label: {
            HStack(alignment: .top, spacing: 14) {
                ZStack {
                    Circle().fill(tick ? FAMColor.copper : Color.clear)
                    Circle().stroke(tick ? FAMColor.copper : FAMColor.borderStrong, lineWidth: 1.5)
                    if tick {
                        WebIcon(path: YouIcons.check, size: 11, line: 3).foregroundStyle(FAMColor.ink)
                    }
                }
                .frame(width: 20, height: 20)
                .padding(.top, 2)
                VStack(alignment: .leading, spacing: 5) {
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        Text(name)
                            .font(FAMFont.heading(15, .semibold))
                            .foregroundStyle(FAMColor.text)
                        if tick { Text("Your plan").monoLabel(8.5, color: FAMColor.copper, bold: true) }
                    }
                    if let blurb, !blurb.isEmpty {
                        Text(blurb)
                            .font(FAMFont.body(12))
                            .foregroundStyle(FAMColor.textMuted)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    if let detail, !detail.isEmpty {
                        Text(detail).monoLabel(8.5, color: FAMColor.textFaint, tracking: 0.85)
                            .padding(.top, 2)
                    }
                }
                Spacer(minLength: 0)
            }
            .padding(.vertical, 12)
            .contentShape(Rectangle())
        }
        .buttonStyle(.press)
        .disabled(tap == nil)
    }

    private func action(_ name: String, _ blurb: String, _ run: @escaping () -> Void) -> some View {
        row(name: name, blurb: blurb, detail: nil, tick: false, tap: run)
    }

    private func refresh() {
        Task {
            fetched = try? await model.api.plans()
            await model.you.loadSettings()
        }
    }

    private func buy(_ plan: String) {
        // §658: Student only for a verified .edu address - checked before
        // Apple's sheet, since a purchase cannot be taken back here.
        if plan == "student" && shown?.student?.verified != true {
            studentStep = .email
            return
        }
        busy = true
        Task {
            defer { busy = false }
            do {
                switch try await model.store.buy(plan) {
                case .bought:
                    model.nowPlaying.say("You\u{2019}re subscribed. Thank you.")
                    refresh()
                case .pending:
                    model.nowPlaying.say("Waiting for approval \u{2014} your plan starts when it\u{2019}s approved")
                case .cancelled:
                    break
                }
            } catch is FAMStore.Unconfirmed {
                // Apple charged; only FAM's side is missing (§657 review).
                model.nowPlaying.say("Apple took your payment, but FAM couldn\u{2019}t confirm it yet. Tap Restore purchases to try again.")
            } catch {
                model.nowPlaying.say("That purchase didn\u{2019}t go through, and you weren\u{2019}t charged.")
            }
        }
    }

    private func sendStudentCode() {
        let email = studentEmail.trimmingCharacters(in: .whitespacesAndNewlines)
        studentStep = nil
        guard !email.isEmpty else { return }
        Task {
            do {
                studentSentTo = try await model.api.studentStart(email)
                studentCode = ""
                studentStep = .code
            } catch {
                model.nowPlaying.say(Self.words(error, or: "That email couldn\u{2019}t be checked. Use one that ends in .edu."))
            }
        }
    }

    private func confirmStudent() {
        let code = studentCode
        studentStep = nil
        Task {
            do {
                if try await model.api.studentConfirm(code) {
                    fetched = try? await model.api.plans()
                    model.nowPlaying.say("You\u{2019}re verified as a student")
                    buy("student")
                }
            } catch {
                model.nowPlaying.say(Self.words(error, or: "That code isn\u{2019}t right. Try again."))
            }
        }
    }

    /// The server's own sentence when it sent one, else `fallback`.
    static func words(_ error: Error, or fallback: String) -> String {
        if case let FAMError.refused(_, message) = error, !message.isEmpty { return message }
        return fallback
    }

    private func restore() {
        busy = true
        Task {
            defer { busy = false }
            let restored = (try? await model.store.restore()) ?? false
            model.nowPlaying.say(restored ? "Your subscription is back"
                                          : "No subscription found for this Apple ID")
            refresh()
        }
    }

    private func manageWithApple() {
        Task {
            if let scene = UIApplication.shared.connectedScenes.first as? UIWindowScene {
                try? await AppStore.showManageSubscriptions(in: scene)
                refresh()
            }
        }
    }

    private func invite() {
        Task {
            do {
                let code = try await model.api.famPlanInvite()
                UIPasteboard.general.string = code
                model.nowPlaying.say("Your FAM plan code is \(code) \u{2014} copied. It works once.")
            } catch {
                model.nowPlaying.say("Couldn\u{2019}t make a code. Try again.")
            }
        }
    }

    private func join() {
        let code = joinCode.trimmingCharacters(in: .whitespacesAndNewlines)
        joinCode = ""
        guard !code.isEmpty else { return }
        Task {
            do {
                try await model.api.famPlanJoin(code)
                model.nowPlaying.say("You\u{2019}re on the FAM plan")
                refresh()
            } catch {
                model.nowPlaying.say("That code didn\u{2019}t work. Ask for a new one.")
            }
        }
    }

    /// `planLimits`: "1 searches and Go Deepers a week · Unlimited episodes".
    static func limits(_ tier: PlanTier) -> String {
        let limits = tier.limits ?? []
        if limits.isEmpty { return "No ceiling" }
        let parts: [String] = limits.map { l in
            let per = l.window == "week" ? "a week" : "a day"
            let what = l.resource == "explore" ? "Explore episodes"
                : l.resource == "ask" ? "searches and Go Deepers" : "episodes"
            let count = l.count ?? 0
            if l.unlimited == true || count < 0 { return "Unlimited " + what }
            return "\(count) " + what + " " + per
        }
        return parts.joined(separator: "  \u{00B7}  ")
    }
}

/// The sheet's white bar with another word than Cancel ("Close").
struct SheetCancelLabel: View {
    let label: String
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Text(label)
                .font(FAMFont.body(13, .bold))
                .foregroundStyle(FAMColor.textMuted)
                .frame(maxWidth: .infinity)
                .padding(12)
                .background(FAMColor.background, in: RoundedRectangle(cornerRadius: 14))
        }
        .buttonStyle(.press)
        .padding(.horizontal, 16)
        .padding(.top, 8)
    }
}

// MARK: - Sign-in methods (iOS only)

/// How this account signs in, and linking Apple or Google to it, so a
/// later "Sign in with Apple" lands here rather than making a new account
/// (the server never joins accounts by email). Unlink while another way in
/// remains (`unlink_identity`).
struct SignInMethodsView: View {
    @EnvironmentObject private var model: AppModel
    @State private var info: AccountInfo?
    @State private var linkProblem = ""
    @State private var linking = false

    var body: some View {
        VStack(spacing: 0) {
            YouBackRow(title: "Sign-in methods") {
                if !model.youPath.isEmpty { model.youPath.removeLast() }
            }
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    SetGroup(text: "How you sign in", first: true)
                    if info?.hasPassword == true {
                        methodRow("Email and password", linked: true, provider: nil)
                    }
                    methodRow("Apple", linked: isLinked("apple"), provider: "apple")
                    if ProviderButtons.googleConfigured {
                        methodRow("Google", linked: isLinked("google"), provider: "google")
                    }
                    if !linkProblem.isEmpty {
                        Text(linkProblem)
                            .font(FAMFont.body(12))
                            .foregroundStyle(FAMColor.coral)
                            .padding(.bottom, 8)
                    }
                    SetNote(text: "Link Apple or Google here and they sign you in to this account.")
                        .padding(.top, 6)
                }
                .padding(.horizontal, 18)
                .padding(.top, 2)
                .padding(.bottom, 18)
            }
        }
        .background(FAMColor.background)
        .task(id: model.listener?.userId) { info = try? await model.api.account() }
    }

    private func isLinked(_ provider: String) -> Bool {
        info?.identities.contains(where: { $0.provider == provider }) ?? false
    }

    @ViewBuilder
    private func methodRow(_ name: String, linked: Bool, provider: String?) -> some View {
        if linked {
            HStack(spacing: 10) {
                Text(name)
                    .font(FAMFont.body(13, .semibold))
                    .foregroundStyle(FAMColor.text)
                    .frame(maxWidth: .infinity, alignment: .leading)
                Image(systemName: "checkmark.circle.fill").foregroundStyle(FAMColor.sage)
                    .accessibilityLabel("Linked")
                if let provider, canUnlink(provider) {
                    Button("Unlink") { unlink(provider) }
                        .font(FAMFont.body(12, .semibold))
                        .foregroundStyle(FAMColor.coral)
                        .buttonStyle(.press)
                }
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 13)
            .frame(minHeight: 45)
            .background(FAMColor.surface, in: RoundedRectangle(cornerRadius: 12))
            .overlay(RoundedRectangle(cornerRadius: 12).stroke(FAMColor.border))
            .padding(.bottom, 8)
        } else if let provider {
            VStack(alignment: .leading, spacing: 8) {
                Text("Link \(name)").font(FAMFont.body(13, .semibold)).foregroundStyle(FAMColor.text)
                ProviderButtons(making: false, problem: $linkProblem, working: $linking,
                                linking: true, showApple: provider == "apple", showGoogle: provider == "google")
                    .onChange(of: linking) { _, busy in
                        if !busy { Task { info = try? await model.api.account() } }
                    }
            }
            .padding(14)
            .background(FAMColor.surface, in: RoundedRectangle(cornerRadius: 12))
            .overlay(RoundedRectangle(cornerRadius: 12).stroke(FAMColor.border))
            .padding(.bottom, 8)
        }
    }

    /// The server's rule (`unlink_identity`): another way in must remain.
    private func canUnlink(_ provider: String) -> Bool {
        if info?.hasPassword == true { return true }
        return info?.identities.contains(where: { $0.provider != provider }) ?? false
    }

    private func unlink(_ provider: String) {
        Task {
            do {
                try await model.api.unlink(provider: provider)
                info = try? await model.api.account()
            } catch {
                linkProblem = error.localizedDescription
            }
        }
    }
}
