import SwiftUI

// MARK: - The first listen (beta-invite-onboarding-spec.md, phase 2)
//
// After "Who are you?" and the topics: a welcome screen with the inviter,
// already a friend, and one play button. The brief waits for the tap (the
// owner 12.16; nothing starts itself, `post-episode-grid`): the inviter's
// latest listen, or the day's top story when the inviter is in private mode
// (the owner 12.16). Any Terms, date of birth or AI question still owed comes
// before it (the owner 12.16: "keep them before audio"). "When do you have a
// free ear?" follows the first listen (the owner 12.16).

extension AppModel {
    /// Where the free ears stand on this phone: "owed" from the welcome
    /// screen until an episode is heard, "due" once one is, gone once
    /// answered or put off.
    static let freeEarsKey = "fam.freeEars"

    /// Heard and not yet asked: the tour waits behind it.
    var freeEarsDue: Bool {
        UserDefaults.standard.string(forKey: Self.freeEarsKey) == "due"
    }

    /// The topics are saved (`DoorModel.arrive`): the welcome screen.
    func toWelcome() {
        UserDefaults.standard.set("owed", forKey: Self.freeEarsKey)
        entry = .welcome
    }

    /// The welcome screen's play button: the first run ends - this phone
    /// has finished it, the tour is owed - and the brief plays on the full
    /// player, by its kept id, so nothing is written. No wordmark hand-off:
    /// the player opens instead.
    func playFirstBrief(_ brief: EntryBrief) {
        leaveWelcome(intro: false)
        var ep = Episode(key: EpisodeKey(query: brief.query, minutes: brief.minutes ?? FAMAPI.browseMinutes),
                         title: (brief.title ?? "").isEmpty ? brief.query : (brief.title ?? ""),
                         surface: "other")
        ep.episodeID = brief.episode ?? ""
        if let picture = brief.picture, let url = URL(string: picture), !picture.isEmpty {
            ep.picture = url
        }
        play(ep)
    }

    /// The welcome screen with no brief to offer: into DailyFAM, as the
    /// first run always ended. The free ears stay owed to the first listen.
    func leaveWelcome(intro: Bool = true) {
        UserDefaults.standard.set(true, forKey: Self.entryKey)
        tour.owe()
        if intro { playIntro() }
        entry = nil
        Task { await loadRails() }
        tour.offerOnce()
    }

    /// `NowPlaying.onHeard`: the first episode heard to its end makes the
    /// owed free ears due.
    func firstListenHeard() {
        guard UserDefaults.standard.string(forKey: Self.freeEarsKey) == "owed" else { return }
        UserDefaults.standard.set("due", forKey: Self.freeEarsKey)
        offerFreeEars()
    }

    /// Ask the free ears now if they are due and nothing is in the way: the
    /// app is open on its tabs and the full player is closed.
    func offerFreeEars() {
        guard freeEarsDue, !askFreeEars, stage == .ready, entry == nil, !showPlayer,
              !isDemo else { return }
        askFreeEars = true
    }

    /// Answered, or "Not now": asked once, never again on this phone.
    func freeEarsDone() {
        UserDefaults.standard.removeObject(forKey: Self.freeEarsKey)
        askFreeEars = false
        tour.offerOnce()
    }
}

/// The welcome screen (`EntryStep.welcome`).
struct FirstBriefView: View {
    @EnvironmentObject private var model: AppModel
    @Environment(\.accessibilityReduceMotion) private var reduce
    @State private var answer: EntryWelcome?
    @State private var loaded = false
    @State private var shown = false
    @State private var tapped = false

    private var inviter: EntryPerson? { answer?.inviter }
    private var brief: EntryBrief? { answer?.brief }

    /// The run that ended here (§959): its marks, all full, and its back.
    private var run: [DoorModel.Step] {
        model.door.finished.map(DoorModel.steps(for:)) ?? []
    }

    /// Back to the run's last step (the spec's table), until Play is
    /// tapped; none when this phone does not know the run (`no-dead-controls`).
    private var back: (() -> Void)? {
        guard !tapped, model.door.finished != nil else { return nil }
        return {
            guard !tapped, FirstRunPace.allow() else { return }
            model.door.backFromWelcome(model)
        }
    }

    var body: some View {
        VStack(spacing: 0) {
            // The first run's one header (D3, §959): no forward - Play is the
            // only action here (the owner 12.16).
            FirstRunHeader(steps: run, at: nil, back: back)
                .padding(.horizontal, -22)
            Wordmark(size: 26).foregroundStyle(FAMColor.copper)
                .frame(maxWidth: .infinity)
                .padding(.top, 2)
            if !loaded {
                Spacer()
                ProgressView().tint(FAMColor.copper)
                Spacer()
            } else {
                ScrollView {
                    VStack(spacing: 0) {
                        if let inviter { face(inviter).padding(.top, 22) }
                        DoorHeadline(lines: headline, center: true)
                            .padding(.top, inviter == nil ? 30 : 4)
                        Text(subline)
                            .font(FAMFont.body(13)).foregroundStyle(FAMColor.textMuted)
                            .multilineTextAlignment(.center)
                            .fixedSize(horizontal: false, vertical: true)
                            .padding(.top, 8)
                        if let brief { card(brief).padding(.top, 22) }
                    }
                }
                .scrollBounceBehavior(.basedOnSize)
                // The only action (the spec's decision table): one large
                // play button, or - with nothing to play - the way in.
                Button(action: go) {
                    HStack(spacing: 9) {
                        if brief != nil { Image(systemName: "play.fill") }
                        Text(brief != nil ? "Play" : "Start listening")
                    }
                    .font(FAMFont.body(17, .bold))
                    .foregroundStyle(FAMColor.ink)
                    .frame(maxWidth: .infinity, minHeight: 60)
                    .background(FAMColor.copper, in: Capsule())
                }
                .buttonStyle(.press)
                .disabled(tapped)
                .accessibilityLabel(brief.map { "Play \($0.title ?? $0.query)" } ?? "Start listening")
                .padding(.top, 12)
            }
        }
        .padding(.horizontal, 22)
        .padding(.bottom, 12)
        .background(DoorBackground().ignoresSafeArea())
        .environment(\.colorScheme, .dark)
        .firstRunSwipes(back: back, forward: nil)
        .task { await load() }
    }

    private var headline: [String] {
        if let inviter {
            return answer?.friends == true ? ["You and \(inviter.first)", "are friends on FAM."]
                : ["\(inviter.first) invited you", "to FAM."]
        }
        return ["Welcome", "to FAM."]
    }

    private var subline: String {
        guard let brief else { return "Your FAM is ready. Tap below to start listening." }
        if brief.source == "inviter", let inviter {
            return "\(inviter.first) listened to this. Tap play to hear it too."
        }
        return "Today\u{2019}s top story. Tap play to hear it."
    }

    private func face(_ person: EntryPerson) -> some View {
        ZStack {
            Circle().trim(from: 0, to: shown || reduce ? 1 : 0)
                .stroke(FAMColor.copper, lineWidth: 2.5)
                .rotationEffect(.degrees(-90))
                .animation(.easeOut(duration: 0.4).delay(0.12), value: shown)
            AvatarCircle(url: person.avatar ?? "", initial: String(person.first.prefix(1)).uppercased())
                .frame(width: 78, height: 78)
        }
        .frame(width: 92, height: 92)
        .accessibilityHidden(true)
        .onAppear { shown = true }
    }

    private func card(_ brief: EntryBrief) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            ZStack {
                RoundedRectangle(cornerRadius: 14).fill(FAMColor.surface)
                if let picture = brief.picture, let url = URL(string: picture), !picture.isEmpty {
                    AsyncImage(url: url) { image in image.resizable().scaledToFill() } placeholder: { Color.clear }
                }
            }
            .aspectRatio(4.0 / 3.0, contentMode: .fit)
            .clipShape(RoundedRectangle(cornerRadius: 14))
            .accessibilityHidden(true)
            Text(brief.title ?? brief.query)
                .font(FAMFont.heading(18, .semibold))
                .foregroundStyle(FAMColor.text)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    private func load() async {
        answer = try? await model.api.entryWelcome()
        withAnimation(.easeOut(duration: 0.2)) { loaded = true }
    }

    private func go() {
        guard !tapped else { return }
        tapped = true
        if let brief { model.playFirstBrief(brief) } else { model.leaveWelcome() }
    }
}

/// "When do you have a free ear?" after the first listen: the door's own
/// step, on its own - Done saves the times, "Not now" puts it off for good.
struct FreeEarsSheet: View {
    @EnvironmentObject private var model: AppModel
    @StateObject private var door = DoorModel()

    var body: some View {
        DoorMomentsStep(door: door, back: nil, next: save, alone: true, notNow: { model.freeEarsDone() })
    }

    private func save() {
        door.saveMoments(model.api)
        model.freeEarsDone()
    }
}

/// The invite code screen (phase 2): an account in line that arrived
/// without claiming an invite - a forwarded link, the App Store - may type
/// its friend's code, or paste the link. The waitlist is the other choice.
/// Asked once per account on this phone, and only when the server says the
/// account names no inviter (`invited` on `/api/waitlist/me`).
struct InviteCodeScreen: View {
    @EnvironmentObject private var model: AppModel
    let done: () -> Void
    @State private var code = ""
    @State private var working = false
    @State private var problem = ""

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Wordmark(size: 26).foregroundStyle(FAMColor.copper)
                .frame(maxWidth: .infinity)
                .padding(.top, 8)
            DoorHeadline(lines: ["Did a friend", "invite you?"])
                .padding(.top, 24)
            Text("Type the code from their invite, or paste the link. You\u{2019}ll be friends on FAM, and they move up the waitlist.")
                .font(FAMFont.body(13)).foregroundStyle(FAMColor.textMuted)
                .fixedSize(horizontal: false, vertical: true)
            TextField("", text: $code, prompt: Text("Invite code or link").foregroundColor(FAMColor.textFaint))
                .textInputAutocapitalization(.never).autocorrectionDisabled()
                .submitLabel(.go)
                .onSubmit { submit() }
                .padding(.horizontal, 12).frame(minHeight: 48)
                .background(FAMColor.surface, in: RoundedRectangle(cornerRadius: 12))
                .foregroundStyle(FAMColor.text)
                .padding(.top, 6)
            if !problem.isEmpty {
                Label(problem, systemImage: "exclamationmark.circle.fill")
                    .font(FAMFont.body(12.5)).foregroundStyle(FAMColor.coral)
            }
            Spacer(minLength: 24)
            Button(action: submit) {
                ZStack {
                    if working { ProgressView().tint(FAMColor.ink) } else { Text("Add my invite") }
                }
            }
            .buttonStyle(EntryButtonStyle(primary: true))
            .disabled(working || code.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
            Button("Join the waitlist without one", action: done)
                .font(FAMFont.body(13, .semibold)).foregroundStyle(FAMColor.text)
                .frame(maxWidth: .infinity, minHeight: 44)
        }
        .padding(.horizontal, 22)
        .padding(.bottom, 12)
        .background(DoorBackground().ignoresSafeArea())
        .environment(\.colorScheme, .dark)
    }

    private func submit() {
        let typed = code.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !typed.isEmpty, !working else { return }
        working = true
        problem = ""
        Task {
            do {
                let answer = try await model.api.waitlistInvite(typed)
                let who = answer.inviter?.first ?? "your friend"
                model.nowPlaying.say("You and \(who) are friends on FAM")
                done()
            } catch {
                problem = SocialModel.sentence(error, else: "That invite code didn\u{2019}t work.")
            }
            working = false
        }
    }
}
