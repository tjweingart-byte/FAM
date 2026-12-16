import SwiftUI
import UIKit

/// One face chosen in the share sheet: who it goes to, the name the toast
/// says ("Maya", a group's name) and the one the button says ("@maya").
struct SharePick: Equatable {
    let to: String
    let label: String
    let handle: String

    /// One, two, or the first and how many more (`shareNames`): a label
    /// naming everyone would not fit the button.
    static func names(_ names: [String]) -> String {
        switch names.count {
        case 0: return ""
        case 1: return names[0]
        case 2: return names[0] + " and " + names[1]
        default: return names[0] + " and \(names.count - 1) others"
        }
    }

    /// "Share with @maya and @tj" (`drawShareChoice`).
    static func button(_ picks: [SharePick]) -> String {
        picks.isEmpty ? "" : "Share with " + names(picks.map(\.handle))
    }
}

/// Sending inside FAM (`#shareOverlay`, shots 45-48): GROUPS (only when you
/// are in one) and FRIENDS (mutual follows only, §520), each with a
/// round search that filters the faces drawn; a tap selects, a second tap
/// unselects, and any number can be chosen at once (12.15, at the owner's
/// direction); "Share with @maya and @tj" sends one message to each, and
/// Cancel takes the whole choice back. What is sent is the caller's
/// (`send`): an episode with the id of the one heard (§288 - the web's
/// sheet drops it), or a mix's link.
struct SendInsideFAM: View {
    @EnvironmentObject private var social: SocialModel
    /// Sends to an id: nil when sent, else why not. Says nothing itself;
    /// `SocialModel.sendShares` says how the whole choice went.
    let send: (_ to: String) async -> String?
    let sent: () -> Void
    /// Given, the choice is confirmed in the host's bottom row (Cancel turns
    /// into "Cancel | Share with @x" in the same cell, nothing above it
    /// moving) instead of a bar of its own here (round three, §643
    /// `share-pick` C).
    var choice: Binding<[SharePick]>? = nil
    /// The host's send in flight: the choice cannot change while it is.
    var sending: Bool = false

    @State private var ownPicks: [SharePick] = []
    @State private var ownSending = false
    @State private var groupSearch: String?
    @State private var friendSearch: String?

    private var picked: [SharePick] { choice?.wrappedValue ?? ownPicks }
    private var busy: Bool { sending || ownSending }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            if !social.groups.isEmpty {
                section("Groups", search: $groupSearch, prompt: "Search your groups")
                groupFaces
            }
            section("Friends", search: $friendSearch, prompt: "Search your friends")
                .padding(.top, social.groups.isEmpty ? 0 : 18)
            friendFaces
            if !ownPicks.isEmpty && choice == nil { confirmBar }
        }
        // Both asked afresh on every open (`loadShareContacts`); what was
        // drawn last time stays while they answer.
        .task {
            await social.loadGraph()
            await social.loadInbox()
        }
    }

    /// The section's mono label and its 30 pt round search toggle.
    private func section(_ title: String, search: Binding<String?>, prompt: String) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                // `.gc-label`: Geist Mono 9.5, tracking .76, muted.
                Text(title).monoLabel(9.5, tracking: 0.76)
                Spacer()
                let on = search.wrappedValue != nil
                Button {
                    search.wrappedValue = on ? nil : ""
                } label: {
                    // `.share-find`: muted on a hairline; `.on` copper (shot 47).
                    WebIcon(path: Icons.magnifier, size: 15)
                        .foregroundStyle(on ? FAMColor.copper : FAMColor.textMuted)
                        .frame(width: 30, height: 30)
                        .overlay(Circle().stroke(on ? FAMColor.copper : FAMColor.borderStrong))
                        .contentShape(Circle())
                }
                .buttonStyle(.press)
                .accessibilityLabel(prompt)
            }
            if search.wrappedValue != nil {
                ModalField(placeholder: prompt,
                           text: Binding(get: { search.wrappedValue ?? "" }, set: { search.wrappedValue = $0 }),
                           plain: true)
            }
        }
        .padding(.bottom, 10)
    }

    /// By name or handle, a leading "@" ignored (`filterShareSection`).
    private func matches(_ words: String?, _ parts: [String]) -> Bool {
        var q = (words ?? "").trimmingCharacters(in: .whitespaces).lowercased()
        if q.hasPrefix("@") { q = String(q.dropFirst()) }
        guard !q.isEmpty else { return true }
        return parts.joined(separator: " ").lowercased().contains(q)
    }

    @ViewBuilder private var groupFaces: some View {
        let shown = social.groups.filter { matches(groupSearch, [$0.name ?? ""]) }
        if shown.isEmpty {
            line("No group matches that")
        } else {
            faces {
                ForEach(shown) { g in
                    let name = (g.name ?? "").isEmpty ? "Group" : (g.name ?? "")
                    // "Sent to <group name|the group>" (`confirmShareContact`).
                    let said = (g.name ?? "").isEmpty ? "the group" : name
                    let pick = SharePick(to: g.with, label: said, handle: name)
                    Button { toggle(pick) } label: {
                        PickFace(name: name, handle: "", avatar: g.avatar ?? "",
                                 on: picked.contains { $0.to == pick.to }, label: name)
                    }
                    .buttonStyle(.press)
                }
            }
        }
    }

    @ViewBuilder private var friendFaces: some View {
        let people = social.reachable.filter { matches(friendSearch, [$0.name ?? "", $0.handle ?? ""]) }
        if social.reachable.isEmpty {
            switch social.graphState {
            case .idle, .loading: line("Loading\u{2026}")
            case .failed: line("Could not load your people")
            case .loaded: line(SocialModel.nobodyToSend)
            }
        } else if people.isEmpty {
            line("Nobody matches that")
        } else {
            faces {
                ForEach(people) { p in
                    let first = socialFirstName(p.name ?? "", handle: p.handle ?? "")
                    let handle = p.handle ?? ""
                    let pick = SharePick(to: p.userId, label: first,
                                         handle: handle.isEmpty ? first : "@" + handle)
                    Button { toggle(pick) } label: {
                        PickFace(person: p, on: picked.contains { $0.to == pick.to })
                    }
                        .buttonStyle(.press)
                }
            }
        }
    }

    private func faces<Content: View>(@ViewBuilder _ content: () -> Content) -> some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(alignment: .top, spacing: 12) { content() }
                .padding(3)
        }
        .padding(.horizontal, -3)
    }

    /// `.sh-name.share-none`: Geist Mono 7.5, faint (shot 47).
    private func line(_ text: String) -> some View {
        Text(text)
            .font(FAMFont.mono(7.5))
            .tracking(0.15)
            .foregroundStyle(FAMColor.textFaint)
            .fixedSize(horizontal: false, vertical: true)
            .padding(.vertical, 4)
    }

    /// Adds the face to the choice, or takes it back out.
    private func toggle(_ pick: SharePick) {
        guard !busy else { return }
        var now = picked
        if let at = now.firstIndex(where: { $0.to == pick.to }) {
            now.remove(at: at)
        } else {
            now.append(pick)
        }
        if let choice { choice.wrappedValue = now } else { ownPicks = now }
    }

    /// Cancel · Share with @handle; "Sending…" while it goes.
    private var confirmBar: some View {
        HStack(spacing: 8) {
            ModalButton(label: "Cancel") { if !ownSending { ownPicks = [] } }
            ModalButton(label: ownSending ? "Sending\u{2026}" : SharePick.button(ownPicks),
                        primary: true, wide: true, enabled: !ownSending) { go() }
        }
        .padding(.top, 14)
    }

    /// One message to each face chosen; any refused stay chosen.
    private func go() {
        let picks = ownPicks
        guard !picks.isEmpty, !ownSending else { return }
        ownSending = true
        let send = self.send
        Task {
            let failed = await social.sendShares(picks) { await send($0.to) }
            ownSending = false
            ownPicks = failed
            if failed.isEmpty { sent() }
        }
    }
}

/// ANYWHERE ELSE: the server's destinations (`sharing.TARGETS`) as the
/// web's grid (`.sh-grid`): four to a row, each a 40 pt circle with its
/// glyph, the name, and how it goes - Copy is the clipboard; a destination
/// opens its app with the words (Facebook and LinkedIn drop them, so they
/// go to the clipboard too); Instagram and Snapchat get the story card
/// (`shareStoryCard`) - the server's SVG drawn to a 1080x1920 PNG here and
/// handed straight to that app's story editor when the server sends its
/// hand-off (`StoryHandoff`), else to iOS's share sheet with the words;
/// anything else goes to iOS's share sheet.
/// Then the note when the server has no public address.
struct ShareTargetRows: View {
    @EnvironmentObject private var model: AppModel
    @Environment(\.openURL) private var openURL
    let url: String
    let targets: [String: ShareTarget]
    let isPublic: Bool
    /// The story card's address from the share answer ("" for none).
    var card: String = ""
    /// What the card's file is called (`fam-episode.png` / `fam-mix.png`).
    var cardName: String = "fam-episode.png"
    /// The player card for a story (11.12 notes): the whole 9:16 picture
    /// and the card alone as a sticker; "" from an older server or a mix,
    /// which keep `card`.
    var storyImage: String = ""
    var storySticker: String = ""
    /// The link's preview picture (`preview` on `/api/share`, §601):
    /// handed to Messages and Mail with the link so they send the tile.
    var preview: String = ""
    let done: () -> Void
    @State private var activity: [Any]?
    @State private var making = false

    /// The server's order (`sharing.TARGETS`).
    static let order = ["copy", "sms", "email", "whatsapp", "x", "facebook", "linkedin",
                        "reddit", "threads", "instagram_story", "snapchat_story"]

    /// `shareGlyph`.
    static func glyph(_ key: String) -> String {
        switch key {
        case "copy": return "\u{29C9}"
        case "sms": return "\u{2709}"
        case "email": return "@"
        case "whatsapp": return "W"
        case "x": return "X"
        case "facebook": return "f"
        case "linkedin": return "in"
        case "reddit": return "r/"
        case "threads": return "Th"
        case "instagram_story": return "IG"
        case "snapchat_story": return "SC"
        default: return "\u{2197}"
        }
    }

    /// The server's keys in its order, then any it adds later.
    private var keys: [String] {
        var out = Self.order.filter { targets[$0] != nil }
        for k in targets.keys.sorted() where !out.contains(k) { out.append(k) }
        return out
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            let columns = Array(repeating: GridItem(.flexible(), spacing: 6, alignment: .top), count: 4)
            LazyVGrid(columns: columns, alignment: .center, spacing: 10) {
                ForEach(keys, id: \.self) { key in
                    if let t = targets[key] { tile(key, t) }
                }
            }
            .padding(.top, 4)
            if !isPublic {
                Text("This server has no public address set, so the link only works on this network.")
                    .font(FAMFont.mono(7.5))
                    .foregroundStyle(FAMColor.coral)
                    .lineSpacing(4)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.top, 10)
            }
        }
        .sheet(isPresented: Binding(get: { activity != nil }, set: { if !$0 { activity = nil } })) {
            ActivityView(items: activity ?? []) {
                activity = nil
                done()
            }
            .tourCover()
        }
    }

    /// The two that open iOS's share sheet with a rich link (§601) rather
    /// than their `destination`: `sms:` and `mailto:` put the link in as
    /// typed text, which Messages and Mail send bare, without the picture.
    static let richLinked: Set<String> = ["sms", "email"]

    /// Which way a tap goes, said on the tile (`shareHint`).
    private func hint(_ key: String, _ t: ShareTarget) -> String {
        if key == "copy" { return "clipboard" }
        if t.needsImage == true { return "card" }
        if Self.richLinked.contains(key), absoluteLink != nil { return "share sheet" }
        let destination = t.destination ?? ""
        return destination.isEmpty ? "share sheet" : "opens"
    }

    private func tile(_ key: String, _ t: ShareTarget) -> some View {
        let name = t.label ?? key
        return Button { send(key, t) } label: {
            VStack(spacing: 5) {
                Text(Self.glyph(key))
                    .font(FAMFont.body(12, .bold))
                    .foregroundStyle(FAMColor.text)
                    .frame(width: 40, height: 40)
                    .background(FAMColor.surface2, in: Circle())
                    .overlay(Circle().stroke(FAMColor.border))
                Text(name)
                    .font(FAMFont.mono(7.5))
                    .tracking(0.15)
                    .foregroundStyle(FAMColor.textFaint)
                    .multilineTextAlignment(.center)
                    .fixedSize(horizontal: false, vertical: true)
                Text(hint(key, t))
                    .font(FAMFont.mono(6.5))
                    .tracking(0.39)
                    .textCase(.uppercase)
                    .foregroundStyle(FAMColor.copper)
                    .opacity(0.75)
                    .multilineTextAlignment(.center)
                    .padding(.top, 2)
            }
            .frame(maxWidth: .infinity)
            .contentShape(Rectangle())
        }
        .buttonStyle(.press)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(name + ", " + hint(key, t))
        .accessibilityAddTraits(.isButton)
    }

    /// `shareTo`.
    private func send(_ key: String, _ t: ShareTarget) {
        let text = t.text ?? url
        // A story is a picture with a link on it, not a sentence with a URL.
        if t.needsImage == true {
            // Instagram (§648): a story picture cannot be tapped through -
            // only Instagram's Link sticker can, and only the person adds
            // it - so the episode's link is what is left on the clipboard,
            // ready to paste into that sticker.
            shareCard(text: text, handoff: t.handoff,
                      link: key == "instagram_story" ? absoluteLink : nil)
            return
        }
        if key == "copy" {
            UIPasteboard.general.string = text
            model.nowPlaying.snack("Link copied \u{2014} paste it wherever you like")
            done()
            return
        }
        if Self.richLinked.contains(key), let link = absoluteLink {
            shareRich(key, t, link: link, text: text)
            return
        }
        if let destination = t.destination, !destination.isEmpty, let link = URL(string: destination) {
            let dropsText = key == "facebook" || key == "linkedin"
            if dropsText { UIPasteboard.general.string = text }
            openURL(link)
            if dropsText { model.nowPlaying.say("Your words are on the clipboard \u{2014} paste them in") }
            done()
            return
        }
        // A bare link goes as a link (the receiving app draws its card);
        // words go with the server's subject (`title: t.subject`), which
        // Mail takes for the email's subject.
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        if trimmed.hasPrefix("http"), !trimmed.contains(" "), let link = URL(string: trimmed) {
            activity = [link]
        } else {
            activity = [ShareTextItem(text: text, subject: t.subject ?? "")]
        }
    }

    /// The share link when it is one another phone can open; a relative one
    /// (no public address) keeps the old route.
    private var absoluteLink: URL? {
        guard let link = URL(string: url), let scheme = link.scheme,
              scheme == "https" || scheme == "http" else { return nil }
        return link
    }

    /// The episode's (or mix's) title: the story destinations' words are
    /// exactly that (`{title}` / `{name}`).
    private var linkTitle: String {
        targets["instagram_story"]?.text ?? targets["snapchat_story"]?.text ?? ""
    }

    /// iMessage and Email (§601): the share sheet with the link as a rich
    /// link - its title and the server's preview picture - so Messages and
    /// Mail send the tile, as they do for a pasted link. Email keeps its
    /// words and subject above the link (the link itself taken out of the
    /// words, as the tile carries it).
    private func shareRich(_ key: String, _ t: ShareTarget, link: URL, text: String) {
        guard !making else { return }
        making = true
        let api = model.api
        let address = preview
        let title = linkTitle
        Task {
            defer { making = false }
            let image = await api.linkPreviewImage(address)
            let item = RichLinkItem(url: link, title: title, image: image)
            if key == "email" {
                let words = text.replacingOccurrences(of: url, with: "")
                    .trimmingCharacters(in: .whitespacesAndNewlines)
                activity = words.isEmpty ? [item]
                    : [ShareTextItem(text: words, subject: t.subject ?? title), item]
            } else {
                activity = [item]
            }
        }
    }

    /// `shareStoryCard`: "Making your card…", the card fetched and drawn to
    /// a PNG, then - where the server sent the platform's hand-off and the
    /// app is on this phone - straight into Instagram's or Snapchat's story
    /// editor (`StoryHandoff`), else the share sheet with the picture as a
    /// file and the words. A failure is said, never silent.
    private func shareCard(text: String, handoff: StoryHandoff? = nil, link: URL? = nil) {
        guard !making else { return }
        guard !card.isEmpty || !storyImage.isEmpty else {
            model.nowPlaying.say("The card could not be made")
            return
        }
        making = true
        model.nowPlaying.say("Making your card\u{2026}")
        let api = model.api
        let address = card
        let story = storyImage
        let stickerAddress = storySticker
        let name = cardName
        Task {
            defer { making = false }
            var fileName = name
            do {
                // The player card, as a FAM link shows in Messages (11.12
                // notes); the words-only card only from an older server.
                let png: Data
                var sticker: Data?
                if !story.isEmpty {
                    png = try await api.shareImage(story)
                    if handoff?.platform == "instagram", !stickerAddress.isEmpty {
                        sticker = try? await api.shareImage(stickerAddress)
                    }
                    fileName = (name as NSString).deletingPathExtension + ".jpg"
                } else {
                    let svg = try await api.storyCardSVG(address)
                    guard let drawn = StoryCardRenderer.png(svg: svg) else {
                        model.nowPlaying.say("The card could not be drawn")
                        return
                    }
                    png = drawn
                }
                if let handoff, await handoff.send(png: png, sticker: sticker, caption: text, link: link) {
                    done()
                    return
                }
                // The share sheet: the picture alone, so Instagram's and
                // Snapchat's own share extensions take it (a picture with
                // words beside it is refused by some of them); the words
                // wait on the clipboard.
                let file = FileManager.default.temporaryDirectory.appendingPathComponent(fileName)
                try png.write(to: file, options: .atomic)
                if let link {
                    UIPasteboard.general.string = link.absoluteString
                    model.nowPlaying.say("Link copied \u{2014} add Instagram\u{2019}s Link sticker and paste it")
                } else {
                    UIPasteboard.general.string = text
                    model.nowPlaying.say("Your words are on the clipboard \u{2014} paste them in")
                }
                activity = [file]
            } catch {
                model.nowPlaying.say("The card could not be made")
            }
        }
    }
}
