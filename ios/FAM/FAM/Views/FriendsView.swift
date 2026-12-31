import SwiftUI

/// Friends (`#screen-friends`), laid out as Instagram's: a search pill,
/// then two tabs, Friends | Requests (§747, the owner's 12.2 packet: a
/// follow is a friend request; it was Friends | Following, 11.16 notes;
/// `renderFriends`), then the rows. Requests holds the ones waiting on you,
/// each with Confirm and Delete, then the ones you sent. The note below is
/// from before §747. Under the listener's own people:
/// Suggested for you as a list of rows (never the sideways cards, which
/// the testers' note took out of every screen), your contacts on FAM, your
/// profile link and the invite. A search shows its results and nothing
/// else. Friends are mutual follows
/// (`op-follow-graph`); Following is everyone followed, friends included,
/// as Instagram's is. Somebody who follows this listener and is not
/// followed back sits under Friends in a FOLLOWS YOU group, where following
/// back would put them. Opening the page is what clears "new followers"
/// (`POST /api/friends/seen`) - never the popup. Rows open the profile;
/// Follow flips to "✓ Following" at once, the tick drawing in; Following
/// unfollows in one tap, flipping back at once (the owner's decision 7).
struct FriendsView: View {
    @EnvironmentObject private var model: AppModel
    @EnvironmentObject private var social: SocialModel
    @State private var search = ""
    @State private var found: [FollowPerson]?
    /// The directory has been asked and has not answered (`drawPeopleSearch`'s
    /// `waiting`): no "No one by that name" until it has.
    @State private var asking = false
    @State private var flipping: Set<String> = []
    /// Unfollowed on the tap, before the server has answered (`Motion.follow`).
    @State private var unflipping: Set<String> = []
    /// Your profile link, in the phone's share sheet.
    @State private var sharing: [Any]?
    /// "Who's it for?" (§1017).
    @State private var inviting = false
    /// The tab asked for (`friendsTab`); `shownTab` is the one drawn.
    @State private var tab: FriendsTab = .friends
    /// A friend whose Friends pill was tapped: removing asks first (§747).
    @State private var removing: FollowPerson?
    /// Requests answered and not yet re-read, drawn dimmed.
    @State private var answering: Set<String> = []
    /// Your profile link's QR card (§670).
    @State private var qr: QRSubject?
    @ObservedObject private var find = FindFriendsModel.shared

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            // `.back-row`: the double chevron (stroke 2.6, .85) and "Friends".
            YouBackRow(title: "Friends") { social.back() }
            searchPill
                .padding(.horizontal, 18)
                .task(id: search) { await lookUp() }
            ScrollView {
                // The tabs pinned once they reach the top
                // (`.fr-tabs{ position:sticky }`), the listener's people,
                // then what finds more of them (`friendsFind`); over a
                // search, the results alone.
                LazyVStack(alignment: .leading, spacing: 0, pinnedViews: [.sectionHeaders]) {
                    Section {
                        VStack(alignment: .leading, spacing: 0) {
                            if let found {
                                results(found)
                            } else {
                                graphView
                            }
                        }
                        .padding(.horizontal, 18)
                        .padding(.top, 12)
                        .padding(.bottom, 18)
                    } header: {
                        if found == nil, let g = social.graph {
                            FriendsTabs(tab: shownTab(g), friends: g.friends.count,
                                        requests: (g.requests ?? []).count) { tab = $0 }
                                .padding(.top, 12)
                                .background(FAMColor.background)
                        }
                    }
                    if found == nil {
                        findSection
                            .padding(.horizontal, 18)
                            .padding(.bottom, 24)
                    }
                }
            }
            .scrollDismissesKeyboard(.interactively)
            // A tab opens at its top (`showFriendsTab`: `scrollTop = 0`).
            .id(tab)
            .refreshable { await social.loadGraph() }
        }
        .background(FAMColor.background)
        .toolbar(.hidden, for: .navigationBar)
        .task {
            if model.inviteLink == nil { await model.loadInviteLink() }
        }
        // Your handle, for the invite's "I'm @handle".
        .task { if social.me == nil { await social.loadMe() } }
        .task { await social.friendsOpened() }
        // A friend request's banner opens on Requests (§747).
        .task(id: social.friendsTabAsked) {
            if let asked = social.friendsTabAsked {
                tab = asked
                social.friendsTabAsked = nil
            }
        }
        .task(id: model.listener?.userId) {
            find.prepare(for: model.listener?.userId)
            await find.loadDiscover(api: model.api)
        }
        .famSheet(item: $qr) { subject in ProfileQRCard(subject: subject).famObjects(model) }
        .confirmationDialog("Remove friend?", isPresented: Binding(get: { removing != nil },
                                                                     set: { if !$0 { removing = nil } }),
                            titleVisibility: .hidden) {
            if let p = removing {
                Button("Remove \(displayName(p)) as a friend", role: .destructive) { unfollow(p); removing = nil }
            }
        }
        .sheet(isPresented: Binding(get: { sharing != nil }, set: { if !$0 { sharing = nil } })) {
            ActivityView(items: sharing ?? []) { sharing = nil }
                .tourCover()
        }
        .inviteSender(model, open: $inviting, sender: social.me?.name ?? model.circle?.me?.name ?? "") {
            model.inviteItems(handle: social.myHandle.isEmpty ? (model.circle?.me?.handle ?? "") : social.myHandle)
        }
    }

    // MARK: The search pill

    /// Instagram's: a filled, rounded field with the magnifier in it and
    /// an X that empties it. It searches names as well as handles (§665).
    private var searchPill: some View {
        HStack(spacing: 8) {
            WebIcon(path: Icons.search, size: 15, line: 2.2).foregroundStyle(FAMColor.textMuted)
            TextField("", text: $search, prompt: Text("Search").foregroundColor(FAMColor.textMuted))
                .font(FAMFont.body(13.5))
                .foregroundStyle(FAMColor.text)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
                .submitLabel(.search)
                .accessibilityLabel("Search by name or @handle")
            if !search.isEmpty {
                Button {
                    search = ""
                    found = nil
                } label: {
                    WebIcon(path: Icons.close, size: 11, line: 2.6)
                        .foregroundStyle(FAMColor.textMuted)
                        .frame(width: 28, height: 28)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.press)
                .accessibilityLabel("Clear the search")
            }
        }
        .padding(.leading, 12)
        .padding(.trailing, search.isEmpty ? 12 : 4)
        .frame(minHeight: 38)
        .background(FAMColor.surface2, in: RoundedRectangle(cornerRadius: 11))
    }

    // MARK: Finding friends (§665, §669, §670)

    /// Under the listener's own people: Suggested for you, a row a person;
    /// your contacts on FAM; your profile link; the invite.
    @ViewBuilder private var findSection: some View {
        VStack(alignment: .leading, spacing: 0) {
            if !find.visible(find.discover).isEmpty {
                FindRail(title: "Suggested for you")
                SuggestedList(people: find.discover, via: "suggested")
            }
            ContactsBlock()
            if !social.myHandle.isEmpty {
                ProfileLinkRow(handle: social.myHandle,
                               showQR: { qr = QRSubject(handle: social.myHandle) },
                               share: { sharing = model.profileLinkItems(QRSubject(handle: social.myHandle)) })
                    .padding(.top, 18)
            }
            Button { inviting = true } label: {
                HStack(spacing: 6) {
                    Text("Invite new users").font(FAMFont.body(12.5, .semibold))
                    WebIcon(path: Icons.plus, size: 12, line: 2.6)
                }
                .foregroundStyle(FAMColor.text)
                .frame(maxWidth: .infinity, minHeight: 40)
                .overlay(Capsule().stroke(FAMColor.borderStrong))
                .contentShape(Capsule())
            }
            .buttonStyle(.press)
            .padding(.top, 12)
        }
    }

    // MARK: The graph

    /// The tab drawn (`renderFriends`).
    private func shownTab(_ g: FriendsPage) -> FriendsTab { tab }

    @ViewBuilder private var graphView: some View {
        if let g = social.graph {
            let incoming = g.requests ?? []
            let sent = g.requested ?? []
            if shownTab(g) == .requests {
                if incoming.isEmpty {
                    SocialNote(text: "No friend requests right now.")
                } else {
                    ForEach(incoming) { p in requestRow(p) }
                }
                if !sent.isEmpty {
                    group("Sent", sent, note: "Waiting for them to accept.")
                }
            } else {
                // Whoever came by an invitation leads (the server's order,
                // §1018), so a row's place among them is its place here.
                ForEach(Array(g.friends.enumerated()), id: \.element.id) { i, p in row(p, turn: i) }
                if !incoming.isEmpty {
                    Button { tab = .requests } label: {
                        Text("\(incoming.count) friend request\(incoming.count == 1 ? "" : "s") \u{203A}")
                            .font(FAMFont.body(13, .semibold))
                            .foregroundStyle(FAMColor.copper)
                            .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
                            .padding(.horizontal, 2)
                    }
                    .buttonStyle(.press)
                }
                if g.friends.isEmpty {
                    SocialNote(text: "Nobody yet. Search a @handle above and tap Add friend. When they accept, you\u{2019}re friends.")
                }
            }
        } else if social.graphState == .failed {
            SocialNote(text: "Could not load your friends list.")
        } else {
            SocialNote(text: "Loading\u{2026}")
        }
    }

    /// A request waiting on this listener (§747): the face and name open
    /// the profile; Confirm and Delete answer it.
    private func requestRow(_ p: FollowPerson) -> some View {
        HStack(spacing: 12) {
            Button { social.openPerson(handle: p.handle ?? "", userID: p.userId, name: p.name ?? "",
                                       avatar: p.avatar ?? "") } label: {
                HStack(spacing: 12) {
                    Face(name: p.name ?? "", handle: p.handle ?? "", avatar: p.avatar ?? "", size: 40, initialsSize: 14)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(rowName(p)).font(FAMFont.body(14, .semibold)).foregroundStyle(FAMColor.text)
                        Text("Wants to be friends").font(FAMFont.body(11)).foregroundStyle(FAMColor.textMuted)
                    }
                    Spacer(minLength: 0)
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.press)
            Button { answer(p, yes: true) } label: {
                Text("Confirm").font(FAMFont.body(12, .bold)).foregroundStyle(FAMColor.ink)
                    .padding(.horizontal, 12).frame(minHeight: 34)
                    .background(FAMColor.copper, in: Capsule())
            }
            .buttonStyle(.press)
            Button { answer(p, yes: false) } label: {
                Text("Delete").font(FAMFont.body(12, .medium)).foregroundStyle(FAMColor.text)
                    .padding(.horizontal, 12).frame(minHeight: 34)
                    .overlay(Capsule().stroke(FAMColor.borderStrong))
            }
            .buttonStyle(.press)
        }
        .opacity(answering.contains(p.userId) ? 0.45 : 1)
        .disabled(answering.contains(p.userId))
        .padding(.vertical, 10)
        .padding(.horizontal, 2)
    }

    private func answer(_ p: FollowPerson, yes: Bool) {
        answering.insert(p.userId)
        Task {
            await social.answerRequest(p, yes: yes)
            answering.remove(p.userId)
        }
    }

    /// `.pf-rail` heading with its count, the muted sentence, the rows.
    private func group(_ title: String, _ people: [FollowPerson], note: String) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .firstTextBaseline) {
                Text(title).monoLabel(10, color: FAMColor.copper, tracking: 1.3)
                Spacer()
                Text("\(people.count)").monoLabel(10, tracking: 0.5)
            }
            .padding(.top, 26)
            .padding(.bottom, 2)
            Text(note)
                .font(FAMFont.body(11))
                .foregroundStyle(FAMColor.textFaint)
                .lineSpacing(5.5)
                .padding(.horizontal, 2)
                .padding(.bottom, 6)
            ForEach(people) { p in row(p) }
        }
    }

    // MARK: Search

    @ViewBuilder private func results(_ people: [FollowPerson]) -> some View {
        if people.isEmpty {
            if !asking { SocialNote(text: "No one by that name or handle.") }
        } else {
            ForEach(people) { p in row(p) }
        }
    }

    /// Search on every letter (12.1.26 packet: "the names being shown
    /// should update with each letter that is typed", and no Friends |
    /// Following tabs while searching) - `searchPeople` on the web. From
    /// the first letter the people already held (friends, following,
    /// followers, suggested) that match are shown at once; from two
    /// letters the directory's matches are added under them 90 ms after
    /// the last letter (the server refuses one letter). Failures are silent.
    private func lookUp() async {
        var q = search.trimmingCharacters(in: .whitespaces)
        if q.hasPrefix("@") { q = String(q.dropFirst()) }
        guard !q.isEmpty else {
            found = nil
            asking = false
            return
        }
        let held = heldMatches(q)
        found = held
        guard q.count >= 2 else {
            asking = false
            return
        }
        asking = true
        try? await Task.sleep(nanoseconds: 90_000_000)
        if Task.isCancelled { return }
        let answer = (try? await model.api.people(q)) ?? []
        if Task.isCancelled { return }
        asking = false
        var seen = Set(held.map(\.userId))
        found = held + answer.filter { seen.insert($0.userId).inserted }
    }

    /// `personMatches`: a handle that starts with the letters, or a name
    /// with a word that does.
    private func heldMatches(_ q: String) -> [FollowPerson] {
        let t = q.lowercased()
        var seen = Set<String>()
        var pool: [FollowPerson] = []
        if let g = social.graph { pool += g.friends + g.following + g.followers }
        pool += find.discover
        return pool.filter { p in
            guard seen.insert(p.userId).inserted else { return false }
            if (p.handle ?? "").lowercased().hasPrefix(t) { return true }
            return (" " + (p.name ?? "").lowercased()).contains(" " + t)
        }
    }

    // MARK: A row (`.fr-row`)

    private func row(_ p: FollowPerson, turn: Int = 0) -> some View {
        HStack(spacing: 12) {
            Button { social.openPerson(handle: p.handle ?? "", userID: p.userId, name: p.name ?? "",
                                       avatar: p.avatar ?? "") } label: {
                HStack(spacing: 12) {
                    InviteArrival(invite: p.invitation, name: p.name ?? "", size: 40, turn: min(turn, 5),
                                  seen: { token in Task { await model.api.stampInvite(token, "seen") } }) {
                        Face(name: p.name ?? "", handle: p.handle ?? "", avatar: p.avatar ?? "", size: 40, initialsSize: 14)
                    }
                    VStack(alignment: .leading, spacing: 3) {
                        HStack(spacing: 5) {
                            // `personRow`: the name, else "Someone".
                            Text(rowName(p))
                                .font(FAMFont.body(13.5, .semibold))
                                .foregroundStyle(FAMColor.text)
                                .lineLimit(1)
                            if p.explicit == true { ExplicitBadge() }
                        }
                        if let h = p.handle, !h.isEmpty {
                            Text("@" + h).font(FAMFont.mono(9.5)).foregroundStyle(FAMColor.textMuted)
                        }
                        if let line = p.invitation?.line {
                            Text(line).font(FAMFont.body(11)).foregroundStyle(FAMColor.textMuted)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                        if p.waitlisted == true {
                            Text("Still on the waitlist").monoLabel(10, color: FAMColor.copper)
                        }
                    }
                    Spacer(minLength: 0)
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.press)
            followButton(p)
        }
        .padding(.vertical, 10)
        .padding(.horizontal, 2)
    }

    private func isFollowing(_ p: FollowPerson) -> Bool {
        if flipping.contains(p.userId) { return true }
        if unflipping.contains(p.userId) { return false }
        if let f = p.following, found != nil { return f || social.isFollowing(p.userId) }
        return social.isFollowing(p.userId)
    }

    /// `.pf-btn`: 34 tall, radius 20 - Follow filled copper, Following an
    /// outline with its tick (`FollowPill`, §645), flipped on the tap.
    private func followButton(_ p: FollowPerson) -> some View {
        let on = isFollowing(p)
        return Button {
            if on {
                // Removing a friend asks first; a request sent cancels at once (§747).
                if social.followsMe(p.userId) { removing = p }
                else if !flipping.contains(p.userId) { unfollow(p) }
            } else if !unflipping.contains(p.userId) {
                follow(p)
            }
        } label: {
            FollowPill(following: on, justFollowed: flipping.contains(p.userId), asked: social.followsMe(p.userId))
        }
        .buttonStyle(.press)
        .accessibilityLabel(on ? (social.followsMe(p.userId) ? "Friends with \(displayName(p))" : "Friend request sent to \(displayName(p)), tap to cancel")
                               : "Add \(displayName(p)) as a friend")
    }

    /// `followPerson`: flipped at once; then the search clears and the
    /// graph is re-read; a refusal flips it back with the server's words.
    private func follow(_ p: FollowPerson) {
        flipping.insert(p.userId)
        Task {
            let ok = await social.follow(userID: p.userId, via: found == nil ? "friends_page" : "search")
            flipping.remove(p.userId)
            if ok {
                search = ""
                found = nil
            }
        }
    }

    /// `unfollowPerson`: one tap, "Follow" at once and put back if refused;
    /// then the search clears and the graph is re-read, as after a follow -
    /// a result still saying "Following" would be wrong.
    private func unfollow(_ p: FollowPerson) {
        unflipping.insert(p.userId)
        Task {
            let ok = await social.unfollow(p.userId)
            unflipping.remove(p.userId)
            if ok {
                search = ""
                found = nil
            }
        }
    }

    private func rowName(_ p: FollowPerson) -> String {
        let n = p.name ?? ""
        return n.isEmpty ? "Someone" : n
    }

    private func displayName(_ p: FollowPerson) -> String {
        let n = p.name ?? ""
        return n.isEmpty ? "@" + (p.handle ?? "") : n
    }
}

/// The Friends page's two tabs (`friendsTab`): Friends | Requests (§747).
enum FriendsTab {
    case friends, requests
}

/// Friends | Requests (`.pf-tabs.fr-tabs`, §747): two equal tabs, a copper rule
/// under the one that is on and each with its count, drawn as myFAM's
/// Mixes | Categories are (`PlayfamTabs`).
struct FriendsTabs: View {
    let tab: FriendsTab
    let friends: Int
    let requests: Int
    let pick: (FriendsTab) -> Void

    var body: some View {
        HStack(spacing: 0) {
            button(.friends, "Friends", friends)
            button(.requests, "Requests", requests)
        }
        // The hairline under both; the copper rule of the one on is drawn
        // over it (`margin-bottom:-1px`).
        .background(alignment: .bottom) {
            Rectangle().fill(FAMColor.border).frame(height: 1)
        }
        .padding(.horizontal, 18)
        .accessibilityElement(children: .contain)
        .accessibilityLabel("Friends")
    }

    private func button(_ which: FriendsTab, _ label: String, _ count: Int) -> some View {
        let on = tab == which
        return Button { pick(which) } label: {
            HStack(spacing: 6) {
                Text(label)
                    .font(FAMFont.body(15, .semibold))
                    .foregroundStyle(on ? FAMColor.text : FAMColor.textMuted)
                // `.fr-tabs em`: the count, lighter and muted.
                Text("\(count)")
                    .font(FAMFont.body(15, .medium))
                    .foregroundStyle(FAMColor.textMuted)
            }
            .lineLimit(1)
            .padding(.top, 8)
            .padding(.bottom, 9 + 2.5)
            .frame(maxWidth: .infinity, minHeight: 42)
            .overlay(alignment: .bottom) {
                Rectangle()
                    .fill(on ? FAMColor.copper : Color.clear)
                    .frame(height: 2.5)
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.press)
        .accessibilityLabel("\(label), \(count)")
        .accessibilityAddTraits(on ? .isSelected : [])
    }
}
