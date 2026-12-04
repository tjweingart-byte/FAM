import PhotosUI
import SwiftUI
import UIKit

/// One of your mixes, or a joint mix you are in (`screen-mixdetail`): the
/// cover and name, who is in it, Share and Invite, Add topics, today's
/// edition to play, the topics in order (drag to reorder), recommended
/// topics, the listen time, and Public / Private. A member sees only what a
/// member may change - topics (`joint-mixes`).
struct MixView: View {
    @EnvironmentObject private var model: AppModel
    @EnvironmentObject private var mixes: MixesModel
    let id: String
    @Binding var path: [MixRoute]

    @State private var people = false
    /// "Rename mix" as the web's centred modal (`showModal`).
    @State private var renameAsk: TextAsk?
    /// The ⋯ menu and its questions - make it yours alone, leave, share
    /// publicly, the cover's - as FAM's own action sheet (`showActionSheet`).
    @State private var actionSheet: SheetSpec?
    @State private var pickingPhoto = false
    @State private var photo: PhotosPickerItem?
    /// The chosen photo in the cover editor ("Position your cover").
    @State private var coverEditing: EditingPhoto?
    @State private var shareItems: [Any]?
    @State private var sharing = false
    @State private var shown: [String] = []
    @State private var seen: Set<String> = []
    @State private var dragging: Int?
    @State private var dragY: CGFloat = 0
    /// The carried row's tilt, from its speed (degrees).
    @State private var dragTilt: Double = 0
    @State private var rowPitch: CGFloat = 62
    /// A reorder shown at once, until the server's answer replaces it (or
    /// a refusal puts the old order back).
    @State private var localOrder: [String]?
    @State private var reorderRun = 0
    /// The listen-time picker: open, and the time on its wheel. Written
    /// once, on Done - never on each turn of the wheel.
    @State private var pickingTime = false
    @State private var draftTime = Date()
    /// "Edit topics" (11.16 notes): every topic's play button is an X that
    /// takes it out of the mix. Ends on Done, on leaving the page, or when
    /// the last topic goes.
    @State private var editing = false
    /// One removal at a time: a second X waits for the first's answer, so
    /// its list is never built from a mix the server has already changed.
    @State private var removing = false
    /// Public / Private as tapped, until the server's answer for the last
    /// tap (`toggleMixVisibility`).
    @State private var shownPublic: Bool?
    @State private var visibilitySeq = 0
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    /// The mix Create has just made (round three, §642 `create-mix` B):
    /// its page fades in over the form rather than being pushed, and
    /// "Add topics to mix" rises as the next step.
    static var justMade: String?
    @State private var fresh: Bool = MixView.justMade != nil
    @State private var stepIn: Bool = MixView.justMade == nil

    private var mix: Mix? { mixes.mix(id) }

    var body: some View {
        VStack(spacing: 0) {
            // "myFAM Playlist" (§691, the owner's 11.24 mock) with nothing
            // under it (11.25 packet #6); the sliders open the playlist's
            // menu, as the three dots did.
            PlaylistHead(back: { back() }) {
                Button { openMenu() } label: {
                    WebIcon(path: PlaylistIcons.sliders, size: 18, line: 2)
                        .foregroundStyle(FAMColor.text)
                        .frame(width: 40, height: 40)
                        .overlay(Circle().stroke(FAMColor.borderStrong))
                        .contentShape(Circle())
                }
                .buttonStyle(.press)
                .accessibilityLabel("Playlist options")
            }
            if let mix {
                ScrollView {
                    VStack(alignment: .leading, spacing: 0) {
                        // The page opens on what plays (§691): the pill and
                        // today's stories; the playlist's own details -
                        // cover, name, who is in it, share and invite - sit
                        // under them.
                        if mix.items.isEmpty {
                            // Nothing to play yet, so the page opens on the
                            // playlist itself - its picture, name, people,
                            // share and invite - with the note and "Add
                            // topics" under that block, never over it
                            // (11.25 packet #6).
                            hero(mix)
                            actions(mix)
                            EmptyNote(text: "Nothing in this playlist yet. Add the topics you want a fresh briefing on every day.")
                                .padding(.top, 4)
                                .padding(.bottom, 16)
                            addTopicsPill
                        } else if isEditing(mix) {
                            // Edit topics: the owner's order - what they
                            // drag, what a reorder sends. Nothing plays
                            // from the page while it is edited.
                            editBar
                            topicList(mix)
                        } else {
                            playSection(mix)
                            playlistRows(mix)
                            addTopicsPill
                            hero(mix)
                            actions(mix)
                        }
                        recommended(mix)
                        if mix.isOwner {
                            listenRow(mix)
                            visibilityRow(mix)
                        }
                    }
                    .padding(.horizontal, 18)
                    .padding(.bottom, 30)
                }
            } else {
                Spacer()
            }
        }
        .background(FAMColor.background)
        .opacity(fresh ? 0 : 1)
        .onAppear { arrive() }
        .toolbar(.hidden, for: .navigationBar)
        .task(id: id) {
            await model.api.noteMixOpen(id, played: false)
            await mixes.loadForPage()
            // The hearts: what is already in Saved for Later (`loadMixSaved`).
            await model.refreshSavedTiles()
            if shown.isEmpty { shuffle() }
        }
        // A topic added anywhere - Add topics, a member - leaves the five,
        // and the next takes its place.
        .onChange(of: mix?.items.count ?? 0) { _, _ in refill() }
        // Leaving the page ends "Edit topics" (`openMix`: `mixEditing = false`).
        .onDisappear { editing = false }
        .famSheet(item: $actionSheet) { spec in FAMActionSheet(spec: spec) }
        .famSheet(isPresented: $people) {
            if let mix {
                MixPeopleSheet(mix: mix)
                    .environmentObject(model)
            }
        }
        // The field starts empty with the current name as its placeholder,
        // as the web's (`renameMix`: `placeholder: m.name`).
        .textModal($renameAsk)
        .photosPicker(isPresented: $pickingPhoto, selection: $photo, matching: .images)
        .onChange(of: photo) { _, item in
            guard let item else { return }
            Task {
                photo = nil
                // Downscaled to 1024 px, then the editor: square, moved and
                // scaled, the AI-check note above Save (`coverChosen`).
                guard let data = try? await item.loadTransferable(type: Data.self),
                      let image = AvatarSource.prepare(data) else {
                    model.nowPlaying.say("That file is not an image FAM can read")
                    return
                }
                later { coverEditing = EditingPhoto(image: image) }
            }
        }
        .famSheet(item: $coverEditing) { e in
            PhotoEditor(image: e.image, save: { cover in applyCover(cover) },
                        square: true, title: "Position your cover", pixels: 360)
                .famThemed()
        }
        .sheet(isPresented: Binding(get: { shareItems != nil }, set: { if !$0 { shareItems = nil } })) {
            ActivityView(items: shareItems ?? []) { shareItems = nil }
                .tourCover()
        }
        .famSheet(isPresented: $sharing) {
            MixShareSheet(id: id, mix: mix, onInvite: {
                sharing = false
                later { Task { await invite() } }
            })
                .environmentObject(model)
        }
        .famSheet(isPresented: $pickingTime) {
            ListenTimeSheet(time: $draftTime) { chosen in
                pickingTime = false
                // The one daily reminder (§562, `setDailyTime`): the web's
                // field saves any time it is given, so this does too.
                let hhmm = Self.hhmm(chosen)
                Task { await mixes.setDailyTime(hhmm) }
            }
        }
    }

    /// Back to the list, asked for afresh (`loadMixes`). Back from a
    /// playlist is back to the playlists, whichever tab the screen was last
    /// left on (§691 review).
    private func back() {
        mixes.playfamTab = .mixes
        path.removeAll()
        Task { await mixes.load() }
    }

    /// A second presentation waits for a confirmation dialog to finish
    /// closing, or it is dropped (as `PlayerMenu.open` does).
    private func later(_ action: @escaping () -> Void) {
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.35, execute: action)
    }

    // MARK: - Hero

    private func hero(_ mix: Mix) -> some View {
        HStack(alignment: .center, spacing: 14) {
            Group {
                if mix.isOwner {
                    Button { tapCover(mix) } label: {
                        MixArt(cover: mix.shownCover, size: 84, radius: 16)
                            .shadow(color: .black.opacity(0.35), radius: 13, y: 12)
                            .overlay(alignment: .bottomTrailing) {
                                CoverBadge(size: 24, glyph: 11, ring: 2).offset(x: 5, y: 5)
                            }
                    }
                    .buttonStyle(.press)
                    .accessibilityLabel(mix.cover.isEmpty ? "Add cover photo" : "Change cover photo")
                } else {
                    MixArt(cover: mix.shownCover, size: 84, radius: 16)
                }
            }
            VStack(alignment: .leading, spacing: 0) {
                HStack(spacing: 8) {
                    Text(mix.name)
                        .font(FAMFont.heading(17, .semibold))
                        .foregroundStyle(FAMColor.text)
                    if mix.isOwner {
                        Button("Change") { startRename(mix) }
                            .font(FAMFont.body(10, .bold))
                            .foregroundStyle(FAMColor.text)
                            .padding(.horizontal, 10)
                            .frame(minHeight: 22)
                            .background(FAMColor.surface2, in: Capsule())
                            .overlay(Capsule().stroke(FAMColor.borderStrong))
                            .buttonStyle(.press)
                            .accessibilityLabel("Rename this playlist")
                    }
                }
                peopleRow(mix)
                Text(heroMeta(mix))
                    .monoLabel(8.5, tracking: 0.51)
                    .padding(.top, 5)
            }
            Spacer(minLength: 0)
        }
        .padding(.top, 8)
        .padding(.bottom, 16)
    }

    private func heroMeta(_ mix: Mix) -> String {
        let kind = mix.joint ? "joint" : (mix.public ? "public" : "private")
        return "\(MixesModel.briefings(mix.items.count)) · daily · \(kind)"
    }

    /// Who is in it (`mixPeopleLine`): a joint mix's people, which open
    /// "Who's in this mix"; a mix that is yours alone shows your own face
    /// and name, and opens nothing.
    @ViewBuilder
    private func peopleRow(_ mix: Mix) -> some View {
        if !mix.people.isEmpty {
            Button { people = true } label: { peopleLine(mix.people) }
                .buttonStyle(.press)
                .padding(.top, 7)
                .accessibilityHint("Shows who is in this playlist")
        } else if let me = mixes.ownFace(fallbackName: model.listener?.displayName) {
            peopleLine([me])
                .padding(.top, 7)
        }
    }

    private func peopleLine(_ people: [MixPerson]) -> some View {
        HStack(spacing: 7) {
            HStack(spacing: -6) {
                ForEach(Array(people.prefix(3).enumerated()), id: \.offset) { _, p in
                    PersonFace(person: p, size: 20)
                }
            }
            Text(MixesModel.peopleLabel(people))
                .font(FAMFont.body(11, .semibold))
                .foregroundStyle(FAMColor.text)
        }
    }

    @ViewBuilder
    private func actions(_ mix: Mix) -> some View {
        if mix.isOwner {
            HStack(spacing: 4) {
                Button { Task { await shareTapped() } } label: {
                    WebIcon(path: Icons.share, size: 19, line: 2).frame(width: 36, height: 36)
                }
                .buttonStyle(.press)
                .accessibilityLabel("Share this playlist")
                Button { Task { await invite() } } label: {
                    WebIcon(path: Icons.invite, size: 20, line: 2).frame(width: 36, height: 36)
                }
                .buttonStyle(.press)
                .accessibilityLabel("Invite collaborators")
                Spacer()
            }
            .foregroundStyle(FAMColor.textMuted)
            .padding(.leading, -6)
            .padding(.bottom, 12)
        }
    }

    /// Just made: in over 240 ms on `--ease-out`, then the next step
    /// rises 8 pt (240 ms, at 420 ms). Reduce Motion: there at once.
    private func arrive() {
        let made = MixView.justMade == id
        MixView.justMade = nil
        guard fresh || !stepIn else { return }
        if !made || reduceMotion {
            fresh = false
            stepIn = true
            return
        }
        withAnimation(Motion.easeOut(0.24)) { fresh = false }
        withAnimation(Motion.easeOut(0.24).delay(0.42)) { stepIn = true }
    }

    private var addTopicsPill: some View {
        Button { path.append(.add(id)) } label: {
            HStack(spacing: 7) {
                WebIcon(path: Icons.plus, size: 13, line: 2.6)
                Text("Add topics to playlist")
            }
            .font(FAMFont.body(12, .bold))
            .foregroundStyle(FAMColor.background)
            .padding(.horizontal, 18)
            .frame(minHeight: 34)
            .background(FAMColor.text, in: Capsule())
        }
        .buttonStyle(.press)
        .frame(maxWidth: .infinity)
        .padding(.bottom, 16)
        .offset(y: stepIn ? 0 : 8)
        .opacity(stepIn ? 1 : 0)
    }

    // MARK: - Edit topics (11.16 notes)

    /// Whether the page is drawn for editing: asked for, and with something
    /// left to remove (`mixEditing && items.length > 0`).
    private func isEditing(_ mix: Mix) -> Bool {
        editing && !mix.items.isEmpty
    }

    /// `.mix-edit-bar`: what the X does, and Done.
    private var editBar: some View {
        HStack(alignment: .center, spacing: 12) {
            Text("Drag to reorder \u{00B7} tap \u{00D7} to remove a topic")
                .font(FAMFont.body(11.5))
                .foregroundStyle(FAMColor.textMuted)
                .lineSpacing(2)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
            Button { editing = false } label: {
                Text("Done")
                    .font(FAMFont.body(12, .bold))
                    .foregroundStyle(FAMColor.ink)
                    .padding(.horizontal, 16)
                    .frame(minHeight: 32)
                    .background(FAMColor.copper, in: Capsule())
            }
            .buttonStyle(.press)
            .accessibilityLabel("Done editing topics")
        }
        .padding(.leading, 14)
        .padding(.trailing, 10)
        .padding(.vertical, 10)
        .background(FAMColor.surface, in: RoundedRectangle(cornerRadius: 12))
        .overlay(RoundedRectangle(cornerRadius: 12).stroke(FAMColor.borderStrong))
        .padding(.bottom, 14)
    }

    /// `editMixTopics`: the ⋯ menu's row, the owner's and a member's
    /// (`joint-mixes`: members edit topics).
    private func editTopics() {
        guard let mix else { return }
        if mix.items.isEmpty {
            model.nowPlaying.say("Nothing in this playlist to remove yet")
            return
        }
        editing = true
    }

    /// `removeMixTopic`: one whole-list write without the topic, as a
    /// reorder's is. The last one out ends the edit.
    private func removeTopic(_ mix: Mix, _ item: MixItem) {
        guard !removing else { return }
        let rest = shownItems(mix).filter { $0.id != item.id }
        guard rest.count < mix.items.count else { return }
        removing = true
        reorderRun += 1
        localOrder = nil
        let gone = item.title.isEmpty ? "that" : item.title
        Task {
            if let saved = await mixes.update(id, ["topic_ids": rest.map(\.entry)]) {
                if saved.items.isEmpty { editing = false }
                let from = saved.name.isEmpty ? "this playlist" : saved.name
                model.nowPlaying.say("Removed \(gone) from \(from)")
            }
            removing = false
        }
    }

    // MARK: - Play

    /// Items that changed since this listener last heard them (§545).
    private func changedCount(_ mix: Mix) -> Int {
        mix.items.filter { $0.since != nil && !$0.quiet }.count
    }

    /// The playlist that is playing, when it is this one (`mixLive`).
    private func live(_ mix: Mix) -> MixPlaylist? {
        guard let list = model.mixPlay, list.mixID == mix.id, !list.order.isEmpty else { return nil }
        return list
    }

    /// **Today's stories, in the order they play** (§691, `.pl-rows`):
    /// best first (§616), or - while this playlist plays - the order it is
    /// playing, each row heard / now playing / up next. The page follows
    /// the player: `model.mixPlay` moving on redraws it.
    private func playlistRows(_ mix: Mix) -> some View {
        let rows: [PlaylistEntry] = mix.pageRows(live: live(mix))
        return VStack(spacing: 0) {
            ForEach(rows) { row in
                // What a tap plays is what the heart saves (`mixItemPrompt`).
                let words: String = MixPlaylist.prompt(row.item).words
                PlaylistRow(item: row.item, state: row.state, adder: adder(mix, row.item),
                            saved: model.isSaved(query: words, minutes: row.item.minutes),
                            play: { rowTapped(mix, row) },
                            save: {
                                model.toggleSaved(query: words, minutes: row.item.minutes,
                                                  title: row.item.shownTitle, source: "myFAM")
                            })
            }
        }
        .overlay(alignment: .top) { Rectangle().fill(FAMColor.border).frame(height: 1) }
        // Edge to edge (`.pl-rows{ margin:6px -18px 14px }`).
        .padding(.horizontal, -18)
        .padding(.top, 14)
        .padding(.bottom, 14)
    }

    /// A row tapped: the one playing pauses and carries on; any other
    /// plays the playlist from there (`playMixFrom`).
    private func rowTapped(_ mix: Mix, _ row: PlaylistEntry) {
        if row.state == .now {
            model.player.toggle()
        } else {
            model.playMix(mix, from: row.item.id)
        }
    }

    /// The page's one button (§691): while this playlist plays, where it
    /// has got to - a tap pauses it; else Q5 (§545): when something
    /// changed, the button starts there and the whole playlist is a link
    /// under it; else "Play Morning · 7 stories".
    @ViewBuilder
    private func playSection(_ mix: Mix) -> some View {
        // What can be played today: a watched topic with nothing new
        // cannot (§706); with none, there is no button.
        let changed = mix.items.filter { $0.since != nil && !$0.quiet }
        let playable = mix.playableCount
        if let list = live(mix) {
            PlaylistPill(name: mix.name, at: max(list.pos, 0) + 1, count: list.order.count) {
                model.player.toggle()
            }
            .padding(.top, 2)
        } else if playable > 0, let first = changed.first {
            MixChangedButton(count: changed.count, isUpdate: first.signal?.isUpdate ?? false) {
                model.playMixChangedFirst(mix)
            }
            .padding(.top, 2)
            MixPlayAllLink(count: playable) { model.playMix(mix, listed: true) }
                .padding(.top, 12)
        } else if playable > 0 {
            PlaylistPill(name: mix.name, at: nil, count: playable) { model.playMix(mix) }
                .padding(.top, 2)
        }
    }

    // MARK: - Topics, in order

    /// The items as drawn: the reorder just made, until the server answers.
    private func shownItems(_ mix: Mix) -> [MixItem] {
        guard let order = localOrder else { return mix.items }
        var byId: [String: MixItem] = [:]
        for item in mix.items { byId[item.id] = item }
        var out: [MixItem] = []
        for itemID in order {
            if let item = byId[itemID] { out.append(item) }
        }
        return out.count == mix.items.count ? out : mix.items
    }

    private func topicList(_ mix: Mix) -> some View {
        let items = shownItems(mix)
        return VStack(spacing: 9) {
            ForEach(Array(items.enumerated()), id: \.element.id) { index, item in
                let lifted = dragging == index
                // Round three (§642 `drag-reorder` B): the carried row
                // lifts to 1.02 and tilts with its speed (at most 2°), the
                // rest dim to .6 (200 ms) and slide by a row as it passes
                // (200 ms on `--ease-in-out`); dropped, it springs into its
                // slot flat (260 ms, no bounce). Reduce Motion: no lift,
                // tilt or dim.
                topicRow(mix, item, index)
                    .animation(Motion.anim(.easeOut(duration: 0.15))) { row in
                        row.scaleEffect(lifted && !Motion.reduced ? 1.02 : 1)
                    }
                    .animation(Motion.anim(.spring(duration: 0.2, bounce: 0))) { row in
                        row.rotationEffect(.degrees(lifted ? dragTilt : 0))
                    }
                    .offset(y: offset(for: index))
                    .animation(lifted ? nil : (dragging == nil ? Self.settle : Motion.easeInOut(0.2)),
                               value: offset(for: index))
                    .animation(Motion.anim(Motion.easeInOut(0.2))) { row in
                        row.opacity(dragging != nil && !lifted && !Motion.reduced ? 0.6 : 1)
                    }
                    .zIndex(lifted ? 2 : 0)
            }
        }
    }

    /// Where a row sits while another is dragged: the dragged one follows
    /// the finger, the ones it passes slide by one row (`transform 140ms`).
    private func offset(for index: Int) -> CGFloat {
        guard let from = dragging else { return 0 }
        if index == from { return dragY }
        let to = target(from)
        if from < to && index > from && index <= to { return -rowPitch }
        if from > to && index < from && index >= to { return rowPitch }
        return 0
    }

    /// The dropped row's spring into its slot (no bounce).
    private static let settle = Animation.spring(duration: 0.26, bounce: 0)

    /// Past either end of the list the row follows less and less: a 64 pt
    /// pull at most (the web's rubber band).
    private func banded(_ y: CGFloat, from: Int) -> CGFloat {
        let count = mix?.items.count ?? 0
        let top = -CGFloat(from) * rowPitch
        let bottom = CGFloat(max(count - 1 - from, 0)) * rowPitch
        if y < top {
            let b = top - y
            return top - 64 * b / (b + 150)
        }
        if y > bottom {
            let b = y - bottom
            return bottom + 64 * b / (b + 150)
        }
        return y
    }

    private func target(_ from: Int) -> Int {
        let count = mix?.items.count ?? 0
        let moved = Int((dragY / rowPitch).rounded())
        return max(0, min(count - 1, from + moved))
    }

    /// Who added an item to a joint mix.
    private func adder(_ mix: Mix, _ item: MixItem) -> MixPerson? {
        guard mix.joint, let at = item.addedBy, at >= 0, at < mix.people.count else { return nil }
        return mix.people[at]
    }

    /// The line under a row (`mixTopicSub`, §570): when the row shows
    /// today's episode title, the topic, then " · Added by ..." on a joint
    /// mix; else "Added by you" / "Added by {name}" / "Added by @handle",
    /// else the item's own line - never "Added by " and nothing.
    private func subLine(_ adder: MixPerson?, _ item: MixItem) -> String {
        var who = ""
        if let adder {
            if adder.you == true { who = "Added by you" }
            else if let name = adder.name, !name.isEmpty { who = "Added by " + name }
            else if let handle = adder.handle, !handle.isEmpty { who = "Added by @" + handle }
        }
        if !item.episodeTitle.isEmpty { return item.title + (who.isEmpty ? "" : " \u{00B7} " + who) }
        return who.isEmpty ? item.subtitle : who
    }

    /// The signal a row is drawn with (Q5): only a changed item's - one
    /// that carries both `since` and `signal`, as the web reads it.
    private func rowSignal(_ item: MixItem) -> MixSignal? {
        item.since == nil ? nil : item.signal
    }

    /// The row's outline: copper while it is dragged; the signal's colour,
    /// 1.5 pt, on a changed topic (`.mix-topic.has-sig`); else the border.
    private func rowStroke(_ signal: MixSignal?, lifted: Bool) -> Color {
        if lifted { return FAMColor.copper }
        if let signal { return FAMColor.signal(signal.isUpdate) }
        return FAMColor.border
    }

    private func topicRow(_ mix: Mix, _ item: MixItem, _ index: Int) -> some View {
        let editingNow = isEditing(mix)
        let removeName: String = item.title.isEmpty ? "this topic" : item.title
        let removeLabel: String = "Remove \(removeName) from this playlist"
        let who = adder(mix, item)
        let lifted = dragging == index
        let signal = rowSignal(item)
        let ring: Color? = signal.map { FAMColor.signal($0.isUpdate) }
        // `.mix-topic.has-sig{ align-items:flex-start }`.
        let align: VerticalAlignment = signal == nil ? .center : .top
        return HStack(alignment: align, spacing: 11) {
            DragDots()
                .foregroundStyle(lifted ? FAMColor.copper : FAMColor.textFaint)
                .frame(width: 22, height: 34)
                .contentShape(Rectangle())
                .gesture(DragGesture(minimumDistance: 2, coordinateSpace: .global)
                    .onChanged { g in
                        if dragging == nil { dragging = index }
                        dragY = banded(g.translation.height, from: dragging ?? index)
                        // ±0.5 pt/ms turns it 2° (`mapRange`), a spring
                        // smoothing it.
                        let v = Double(g.velocity.height) / 500
                        dragTilt = Motion.reduced ? 0 : max(-1, min(1, v)) * 2
                    }
                    .onEnded { _ in drop(mix) })
                .accessibilityLabel("Drag to reorder")
                // `.mix-drag{ margin:-4px -4px -4px -6px }`.
                .padding(.leading, -6)
                .padding(.trailing, -4)
                .padding(.vertical, -4)
            MixTopicPic(item: item, ring: ring)
            VStack(alignment: .leading, spacing: 2) {
                if let signal {
                    MixSignalTag(signal: signal)
                }
                Text(item.shownTitle)
                    .font(FAMFont.heading(12.5, .semibold))
                    .foregroundStyle(FAMColor.text)
                Text(subLine(who, item))
                    .font(FAMFont.body(9.5))
                    .foregroundStyle(FAMColor.textMuted)
                // The "Sat: ..." and "Today: ..." bubbles that sat here
                // (§545's Q5) are gone (11.16 notes); the tag above the
                // title and the row's outline still say what changed.
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            if editingNow {
                // Edit topics (11.16 notes): the play button becomes an X.
                Button { removeTopic(mix, item) } label: {
                    WebIcon(path: Icons.close, size: 12, line: 2.6)
                        .foregroundStyle(FAMColor.textMuted)
                        .frame(width: 30, height: 30)
                        .overlay(Circle().stroke(FAMColor.borderStrong))
                        .contentShape(Circle())
                }
                .buttonStyle(.press)
                .accessibilityLabel(removeLabel)
            } else {
                Button { model.playMix(mix, from: item.id) } label: {
                    PlayTriangle().fill(FAMColor.text).frame(width: 11, height: 11)
                        .frame(width: 30, height: 30)
                        .overlay(Circle().stroke(FAMColor.borderStrong))
                }
                .buttonStyle(.press)
                .accessibilityLabel("Play this one")
            }
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 11)
        .background(FAMColor.surface, in: RoundedRectangle(cornerRadius: 12))
        .overlay(RoundedRectangle(cornerRadius: 12)
            .stroke(rowStroke(signal, lifted: lifted), lineWidth: signal == nil ? 1 : 1.5))
        // On a joint mix, the face of whoever added it (`.mix-topic
        // .mix-face{ left:28px; bottom:6px }`), over the picture's corner.
        .overlay(alignment: .bottomLeading) {
            if let who { PersonFace(person: who, size: 16).offset(x: 28, y: -6) }
        }
        .shadow(color: .black.opacity(lifted ? 0.35 : 0), radius: 11, y: 8)
        .background(GeometryReader { g in
            Color.clear.onAppear { if index == 0 { rowPitch = g.size.height + 9 } }
        })
    }

    /// One whole-list write, as the web does for a reorder. The new order
    /// is drawn at once; the server's answer replaces it, and a refusal
    /// (said in the server's words) puts the old order back.
    private func drop(_ mix: Mix) {
        guard let from = dragging else { return }
        let to = target(from)
        var items = shownItems(mix)
        let moves = to != from && from < items.count && to < items.count
        if moves {
            let moved = items.remove(at: from)
            items.insert(moved, at: to)
        }
        // Into its slot on one spring: the order and the offsets together.
        withAnimation(Motion.anim(Self.settle)) {
            dragging = nil
            dragY = 0
            dragTilt = 0
            if moves { localOrder = items.map(\.id) }
        }
        guard moves else { return }
        reorderRun += 1
        let mine = reorderRun
        Task {
            await mixes.update(id, ["topic_ids": items.map(\.entry)])
            if mine == reorderRun { localOrder = nil }
        }
    }

    // MARK: - Recommended topics

    @ViewBuilder
    private func recommended(_ mix: Mix) -> some View {
        let byId = Dictionary(mixes.subjects.map { ($0.id, $0) }, uniquingKeysWith: { a, _ in a })
        let rows = shown.compactMap { byId[$0] }
            .filter { s in !mix.items.contains { MixesModel.base($0.id) == s.id } }
        if !rows.isEmpty {
            VStack(alignment: .leading, spacing: 0) {
                HStack(alignment: .bottom, spacing: 10) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text("Recommended topics")
                            .font(FAMFont.heading(16, .semibold))
                            .foregroundStyle(FAMColor.text)
                        Text(recommendedSub(mix))
                            .font(FAMFont.body(9.5))
                            .foregroundStyle(FAMColor.textMuted)
                    }
                    Spacer()
                    Button { shuffle() } label: {
                        HStack(spacing: 6) {
                            WebIcon(path: Icons.shuffle, size: 13, line: 2.2)
                            Text("Shuffle")
                        }
                        .font(FAMFont.body(10.5, .semibold))
                        .foregroundStyle(FAMColor.text)
                        .padding(.horizontal, 11)
                        .frame(minHeight: 28)
                        .overlay(Capsule().stroke(FAMColor.borderStrong))
                    }
                    .buttonStyle(.press)
                    .accessibilityLabel("Shuffle recommendations")
                }
                .padding(.bottom, 10)
                ForEach(rows) { s in
                    SubjectRow(subject: s, sub: mixes.subjectSub(s), added: false,
                               label: "Add \(s.label) to this playlist") {
                        // In the mix on the tap (§642's rec-joins): the
                        // suggestion leaves at once and is put back if the
                        // server refuses.
                        let before = shown
                        withAnimation(Motion.anim(Motion.easeInOut(0.25))) {
                            shown.removeAll { $0 == s.id }
                        }
                        Task {
                            if await mixes.setTopic(mix: id, topic: "f:" + s.id, add: true) != nil {
                                model.nowPlaying.say("Added \(s.label) to \(mix.name)")
                                // Topped back up to five (`recommendedHTML`).
                                refill()
                            } else {
                                withAnimation(Motion.anim(Motion.easeInOut(0.25))) { shown = before }
                            }
                        }
                    }
                    .transition(.asymmetric(insertion: .opacity,
                                            removal: .opacity.combined(with: .offset(y: -12))))
                }
            }
            .padding(.top, 13)
        }
    }

    private func recommendedSub(_ mix: Mix) -> String {
        if mixes.recommended?.personalised == true { return "Based on what you listen to" }
        return mix.items.isEmpty ? "Topics to follow, based on your interests" : "Topics to follow, based on this playlist"
    }

    /// Whatever is now in the mix leaves the five, and the next not yet
    /// shown takes its place - round again once the order runs out - so
    /// five stay on offer (`recommendedHTML`, `recNext`).
    private func refill() {
        guard let mix else { return }
        let inMix = Set(mix.items.map { MixesModel.base($0.id) })
        var kept = shown.filter { !inMix.contains($0) }
        if kept.count < 5 {
            let pool = mixes.recommendations(for: mix, excludingMix: true).map(\.id)
            for id in pool where kept.count < 5 && !kept.contains(id) && !seen.contains(id) {
                kept.append(id)
                seen.insert(id)
            }
            for id in pool where kept.count < 5 && !kept.contains(id) {
                kept.append(id)
            }
        }
        if kept != shown { shown = kept }
    }

    /// The next five not yet shown; round again once the catalogue runs out
    /// (`REC_COUNT`).
    private func shuffle() {
        let pool = mixes.recommendations(for: mix, excludingMix: true).map(\.id)
        guard !pool.isEmpty else { return }
        var fresh = pool.filter { !seen.contains($0) }
        if fresh.isEmpty { seen = []; fresh = pool }
        let next = Array(fresh.prefix(5))
        guard !next.isEmpty else { return }
        shown = next
        seen.formUnion(next)
    }

    // MARK: - The daily reminder and visibility (the owner's)

    /// The reminder's time as the field shows it (`mixWhenHTML`): the one
    /// chosen, else when it goes (learned or the default), else none.
    private var reminderTime: String {
        guard let p = mixes.pushPrefs else { return "" }
        return p.dailyAt.isEmpty ? p.dailyTime : p.dailyAt
    }

    /// Bell, what it does, then the time - a pill that opens the picker,
    /// "--:--" when none is known - and Auto (§562: one daily reminder for
    /// all of a person's mixes, never one per mix; the row is that one).
    private func listenRow(_ mix: Mix) -> some View {
        HStack(alignment: .center, spacing: 12) {
            WebIcon(path: Icons.bell, size: 17, line: 2).foregroundStyle(FAMColor.copper)
            VStack(alignment: .leading, spacing: 3) {
                Text("Daily reminder").font(FAMFont.body(12.5)).foregroundStyle(FAMColor.text)
                Text(listenNote(mix))
                    .font(FAMFont.body(10))
                    .foregroundStyle(FAMColor.textMuted)
                    .lineSpacing(4)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: 0)
            Button { openTimePicker(mix) } label: {
                HStack(spacing: 8) {
                    Text(Self.pillLabel(reminderTime))
                        .font(FAMFont.body(12, .bold))
                        .monospacedDigit()
                    WebIcon(path: Icons.clock, size: 12, line: 2)
                }
                .foregroundStyle(FAMColor.ink)
                .padding(.horizontal, 8)
                .padding(.vertical, 6)
                .background(FAMColor.paper, in: RoundedRectangle(cornerRadius: 9))
            }
            .buttonStyle(.press)
            .fixedSize()
            .accessibilityLabel("Daily reminder time")
            .accessibilityValue(reminderTime.isEmpty ? "Not set" : MixesModel.timeLabel(reminderTime))
            if !(mixes.pushPrefs?.dailyAt ?? "").isEmpty {
                Button("Auto") { Task { await mixes.setDailyTime("") } }
                    .font(.system(size: 11))
                    .foregroundStyle(FAMColor.textMuted)
                    .padding(4)
                    .buttonStyle(.press)
                    .fixedSize()
                    .accessibilityLabel("Use the time you usually listen")
            }
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 13)
        .background(FAMColor.surface, in: RoundedRectangle(cornerRadius: 12))
        .overlay(RoundedRectangle(cornerRadius: 12).stroke(FAMColor.border))
        .padding(.top, 14)
    }

    /// The wheel starts on the reminder's time, else on the next whole hour.
    private func openTimePicker(_ mix: Mix) {
        if let set = Self.date(reminderTime) {
            draftTime = set
        } else {
            let hour = (Calendar.current.component(.hour, from: Date()) + 1) % 24
            draftTime = Calendar.current.date(bySettingHour: hour, minute: 0, second: 0, of: Date()) ?? Date()
        }
        pickingTime = true
    }

    /// What the row says (`mixWhenNote`): the server's reason where it
    /// cannot deliver, the reminder's state, and - since iPhone
    /// notifications need Apple's push service, which comes after 1.0 -
    /// that this phone is not told yet (`MixesModel.reminderNote`).
    private func listenNote(_ mix: Mix) -> String {
        mixes.reminderNote
    }

    /// Public / Private (§642's visibility-switch): flipped on the tap - the
    /// knob slides 220 ms in-out, the lock swaps, the words change in place
    /// - and slid back to what the server has if it refuses. Tapped twice,
    /// only the last tap's answer paints (§646).
    private func visibilityRow(_ mix: Mix) -> some View {
        let on = shownPublic ?? mix.public
        return Button {
            let next = !(shownPublic ?? mix.public)
            shownPublic = next
            visibilitySeq += 1
            let mine = visibilitySeq
            Task {
                let saved = await mixes.update(id, ["public": next])
                guard mine == visibilitySeq else { return }
                shownPublic = nil
                if saved != nil {
                    model.nowPlaying.say(next ? "On your profile now" : "Private again")
                }
            }
        } label: {
            HStack(spacing: 14) {
                ZStack(alignment: .leading) {
                    words(isPublic: true).opacity(on ? 1 : 0)
                    words(isPublic: false).opacity(on ? 0 : 1)
                }
                .animation(reduceMotion ? nil : Motion.easeOut(Motion.Dur.colour), value: on)
                Spacer()
                ZStack(alignment: on ? .trailing : .leading) {
                    Capsule().fill(on ? FAMColor.copper : FAMColor.borderStrong).frame(width: 44, height: 24)
                    Circle().fill(on ? FAMColor.ink : FAMColor.textMuted)
                        .frame(width: 18, height: 18)
                        // One lock rides the knob; its shackle opens or
                        // clicks shut just after the knob lands (round
                        // three, §642 `visibility-switch` B).
                        .overlay(KnobLock(open: on, color: on ? FAMColor.copper : FAMColor.surface))
                        .padding(3)
                }
                .animation(reduceMotion ? nil : Motion.easeInOut(Motion.Dur.knob), value: on)
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 13)
            .background(FAMColor.surface, in: RoundedRectangle(cornerRadius: 12))
            .overlay(RoundedRectangle(cornerRadius: 12).stroke(FAMColor.border))
        }
        .buttonStyle(.press)
        .padding(.top, 10)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Public")
        .accessibilityValue(on ? "On" : "Off")
        .accessibilityAddTraits(.isToggle)
    }

    /// The row's words for one state, both laid out so the row never moves.
    private func words(isPublic: Bool) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(isPublic ? "Public" : "Private").font(FAMFont.body(12.5)).foregroundStyle(FAMColor.text)
            Text(isPublic ? "Public will be displayed on your profile" : "Only you can see this playlist")
                .font(FAMFont.body(10)).foregroundStyle(FAMColor.textMuted)
        }
    }

    // MARK: - The ⋯ menu

    /// `openMixMenu`: the owner's rows, or a member's four. A row closes
    /// the sheet, then acts once it has gone (`FAMActionSheet`).
    private func openMenu() {
        guard let mix else { return }
        var rows: [SheetAction] = []
        if mix.isOwner {
            rows.append(SheetAction(label: mix.public ? "Make private" : "Make public") {
                Task {
                    if await mixes.update(id, ["public": !mix.public]) != nil {
                        model.nowPlaying.say(mix.public ? "Private again" : "On your profile now")
                    }
                }
            })
            rows.append(SheetAction(label: "Rename") { startRename(mix) })
            rows.append(SheetAction(label: mix.cover.isEmpty ? "Add a cover photo" : "Change cover") { tapCover(mix) })
            rows.append(SheetAction(label: "Add topics to playlist") { path.append(.add(id)) })
            rows.append(SheetAction(label: "Edit topics") { editTopics() })
            rows.append(SheetAction(label: "Invite collaborators") { Task { await invite() } })
            if mix.joint { rows.append(SheetAction(label: "Make it yours alone") { askAlone() }) }
            rows.append(SheetAction(label: "Share playlist") { Task { await shareTapped() } })
            // One tap, as on the web (`deleteMix`): no second question.
            rows.append(SheetAction(label: "Delete playlist", danger: true) { Task { await delete() } })
        } else {
            rows.append(SheetAction(label: "Add topics to playlist") { path.append(.add(id)) })
            rows.append(SheetAction(label: "Edit topics") { editTopics() })
            // Always offered to a member; with nobody listed it opens
            // nothing (`openMixPeople`'s `!(m.people && m.people.length)`).
            rows.append(SheetAction(label: "Who\u{2019}s in this playlist") {
                if !(self.mix?.people.isEmpty ?? true) { people = true }
            })
            rows.append(SheetAction(label: "Leave this playlist", danger: true) { askLeave() })
        }
        actionSheet = SheetSpec(actions: rows)
    }

    /// `stopJointMix`.
    private func askAlone() {
        let name = mix?.name ?? ""
        actionSheet = SheetSpec(header: "Make \u{201C}\(name)\u{201D} yours alone? The invite link stops working and everyone else is taken off. The topics they added stay.",
                                actions: [SheetAction(label: "Yes, make it mine alone", danger: true) {
                                    Task { await makeAlone() }
                                }])
    }

    /// `leaveMix`.
    private func askLeave() {
        let name = mix?.name ?? ""
        actionSheet = SheetSpec(header: "Leave \u{201C}\(name)\u{201D}? It comes out of your myFAM; the topics you added stay.",
                                actions: [SheetAction(label: "Leave", danger: true) { Task { await leave() } }])
    }

    /// `shareMix` on a private mix: asked before it goes public.
    private func askPublicShare() {
        let name = mix?.name ?? ""
        actionSheet = SheetSpec(header: "Sharing \u{201C}\(name)\u{201D} makes it public: it goes on your profile, and anyone with the link can see it and add it.",
                                actions: [SheetAction(label: "Make public and share") {
                                    Task {
                                        if await mixes.update(id, ["public": true]) != nil { later { sharing = true } }
                                    }
                                }])
    }

    /// `applyCover`: saved, and said.
    private func applyCover(_ cover: String) {
        Task {
            if await mixes.update(id, ["cover": cover]) != nil {
                model.nowPlaying.say(cover.isEmpty ? "Cover removed" : "Cover updated")
            }
        }
    }

    private func tapCover(_ mix: Mix) {
        if mix.cover.isEmpty { pickingPhoto = true; return }
        // `coverTapped`: the two rows of FAM's own sheet.
        actionSheet = SheetSpec(actions: [
            SheetAction(label: "Choose a different photo") { pickingPhoto = true },
            SheetAction(label: "Remove cover", danger: true) {
                Task { if await mixes.update(id, ["cover": ""]) != nil { model.nowPlaying.say("Cover removed") } }
            },
        ])
    }

    /// `renameMix`: the web's modal, empty with the name as its
    /// placeholder; an empty name keeps it open (`showModal` refocuses),
    /// and any name - the same one too - is saved.
    private func startRename(_ mix: Mix) {
        let mixID = id
        renameAsk = TextAsk(title: "Rename playlist", placeholder: mix.name, button: "Save") { name in
            Task { await mixes.update(mixID, ["name": name]) }
        }
    }

    private func delete() async {
        let name = mix?.name ?? ""
        do {
            try await model.api.deleteMix(id)
            mixes.drop(id)
            path.removeAll()
            model.nowPlaying.say("Deleted \(name)")
        } catch {
            model.nowPlaying.say(MixesModel.sentence(error, else: "Could not delete that playlist"))
        }
    }

    private func makeAlone() async {
        do {
            let fresh = try await model.api.stopJointMix(id)
            mixes.keep(fresh)
            model.nowPlaying.say("It’s yours alone now")
        } catch {
            model.nowPlaying.say(MixesModel.sentence(error, else: "Could not change that playlist"))
        }
    }

    private func leave() async {
        let name = mix?.name ?? ""
        do {
            try await model.api.leaveMix(id)
            mixes.drop(id)
            path.removeAll()
            model.nowPlaying.say("You left \(name)")
        } catch {
            model.nowPlaying.say(MixesModel.sentence(error, else: "Could not leave that playlist"))
        }
    }

    // MARK: - Sharing and inviting

    /// Empty: nothing to share. Private: asks before going public. Public:
    /// FAM's share sheet for a mix (`openMixShareModal`).
    private func shareTapped() async {
        guard let mix else { return }
        if mix.items.isEmpty { model.nowPlaying.say("Add a topic before sharing it"); return }
        if !mix.public { askPublicShare(); return }
        sharing = true
    }

    private func invite() async {
        do {
            let link = try await model.api.inviteToMix(id)
            // `navigator.share({title, text, url})`: the mix's name as the
            // subject, the words, and the link made absolute (`/j/<token>`
            // may come back relative).
            let address = URL(string: link.url, relativeTo: model.api.base)?.absoluteURL
            // The words and the link as two items, as `inviteItems` hands
            // them: Messages and Mail draw the link as a link of its own.
            let text = "Help me build “\(link.name)” on FAM — add the topics you want to hear."
            if let address {
                shareItems = [ShareTextItem(text: text, subject: link.name), address]
            } else {
                shareItems = [ShareTextItem(text: text + " " + link.url, subject: link.name)]
            }
        } catch {
            model.nowPlaying.say(MixesModel.sentence(error, else: "Could not make an invite"))
        }
    }

    // MARK: - Dates

    /// "Nov 10" on the device's clock.
    static var today: String {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US")
        f.dateFormat = "MMM d"
        return f.string(from: Date())
    }

    static func hhmm(_ date: Date) -> String {
        let c = Calendar.current.dateComponents([.hour, .minute], from: date)
        return String(format: "%02d:%02d", c.hour ?? 0, c.minute ?? 0)
    }

    static func date(_ hhmm: String) -> Date? {
        let parts = hhmm.split(separator: ":").compactMap { Int($0) }
        guard parts.count == 2 else { return nil }
        return Calendar.current.date(bySettingHour: parts[0], minute: parts[1], second: 0, of: Date())
    }

    /// The time field's text: "07:30 AM", or "--:--" with none set.
    static func pillLabel(_ hhmm: String) -> String {
        let parts = hhmm.split(separator: ":").compactMap { Int($0) }
        guard parts.count == 2 else { return "--:--" }
        let hour = parts[0] % 12 == 0 ? 12 : parts[0] % 12
        let half = parts[0] < 12 ? "AM" : "PM"
        return String(format: "%02d:%02d ", hour, parts[1]) + half
    }
}

/// The mix page's ⋯ (`.head-dots`): three 3.5 pt dots.
struct HeadDots: View {
    var body: some View {
        HStack(spacing: 3) {
            ForEach(0..<3, id: \.self) { _ in
                Circle().fill(FAMColor.textMuted).frame(width: 3.5, height: 3.5)
            }
        }
        .padding(8)
        .frame(minWidth: 36, minHeight: 36)
        .contentShape(Rectangle())
    }
}

/// The copper camera badge on a cover (`.nm-cam`).
struct CoverBadge: View {
    var size: CGFloat = 24
    var glyph: CGFloat = 11
    var ring: CGFloat = 2

    var body: some View {
        WebIcon(path: Icons.camera, size: glyph, line: 2.2)
            .foregroundStyle(FAMColor.ink)
            .frame(width: size, height: size)
            .background(FAMColor.copper, in: Circle())
            .overlay(Circle().stroke(FAMColor.background, lineWidth: ring))
            .accessibilityHidden(true)
    }
}

/// "Play today's N episodes" (`.mix-play`): the mix page's and a public
/// mix's, the same button.
struct MixPlayButton: View {
    let count: Int
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: 8) {
                PlayTriangle().fill(FAMColor.ink).frame(width: 13, height: 13)
                Text(count == 1 ? "Play today’s 1 episode" : "Play today’s \(count) episodes")
            }
            .font(FAMFont.body(12.5, .bold))
            .foregroundStyle(FAMColor.ink)
            .frame(maxWidth: .infinity, minHeight: 43)
            .background(FAMColor.copper, in: Capsule())
        }
        .buttonStyle(.press)
    }
}

/// The listen time's picker: the wheel, then Done. One write, on Done.
struct ListenTimeSheet: View {
    @Binding var time: Date
    let done: (Date) -> Void
    @Environment(\.dismiss) private var dismiss
    @Environment(\.dynamicTypeSize) private var typeSize

    var body: some View {
        VStack(spacing: 0) {
            // At the accessibility sizes the heading has a row of its own
            // under Cancel and Done (`large-text`).
            Group {
                if typeSize.isAccessibilitySize {
                    VStack(spacing: 6) {
                        HStack {
                            cancelButton
                            Spacer()
                            doneButton
                        }
                        heading
                    }
                } else {
                    HStack {
                        cancelButton
                        Spacer()
                        heading
                        Spacer()
                        doneButton
                    }
                }
            }
            .padding(.horizontal, 20)
            .padding(.top, 18)
            DatePicker("", selection: $time, displayedComponents: .hourAndMinute)
                .datePickerStyle(.wheel)
                .labelsHidden()
                .accessibilityLabel("Daily reminder time")
            Spacer(minLength: 0)
        }
        .background(FAMColor.surface)
    }

    private var cancelButton: some View {
        Button("Cancel") { dismiss() }
            .font(FAMFont.body(13, .semibold))
            .foregroundStyle(FAMColor.textMuted)
    }

    private var doneButton: some View {
        Button("Done") { done(time) }
            .font(FAMFont.body(13, .bold))
            .foregroundStyle(FAMColor.copper)
    }

    private var heading: some View {
        Text("Daily reminder")
            .font(FAMFont.heading(16, .semibold))
            .foregroundStyle(FAMColor.text)
            .multilineTextAlignment(.center)
            .fixedSize(horizontal: false, vertical: true)
    }
}

/// "Who's in this mix" (`openMixPeople`): each person with Owner or Can
/// add topics; a row with a handle opens that person's profile (yours
/// does not).
struct MixPeopleSheet: View {
    @EnvironmentObject private var model: AppModel
    let mix: Mix
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            SheetGroupLabel(text: "\(mix.name) · a joint playlist")
            ScrollView {
                VStack(spacing: 0) {
                    ForEach(Array(mix.people.enumerated()), id: \.offset) { _, p in
                        let handle = p.handle ?? ""
                        if handle.isEmpty || p.you == true {
                            row(p)
                        } else {
                            Button {
                                dismiss()
                                model.social.openAfterClose(.person(PersonOpen(handle: handle, name: p.name ?? "",
                                                                               avatar: p.avatar ?? "")))
                            } label: {
                                row(p).contentShape(Rectangle())
                            }
                            .buttonStyle(.press)
                        }
                    }
                }
            }
            SheetCancelButton { dismiss() }
        }
        .padding(.top, 10)
        .padding(.bottom, 12)
        .background(FAMColor.surface)
    }

    private func name(_ p: MixPerson) -> String {
        var who = ""
        if let n = p.name, !n.isEmpty {
            who = n
        } else if let h = p.handle, !h.isEmpty {
            who = "@" + h
        } else {
            who = "Someone"
        }
        return p.you == true ? who + " (you)" : who
    }

    private func row(_ p: MixPerson) -> some View {
        HStack(spacing: 12) {
            PersonFace(person: p, size: 34)
            VStack(alignment: .leading, spacing: 2) {
                Text(name(p))
                    .font(FAMFont.body(13.5, .semibold))
                    .foregroundStyle(FAMColor.text)
                    .lineLimit(1)
                Text(p.owner == true ? "Owner" : "Can add topics")
                    .font(FAMFont.body(11.5, .medium))
                    .foregroundStyle(FAMColor.textMuted)
            }
            Spacer(minLength: 0)
        }
        .padding(.horizontal, 22)
        .padding(.vertical, 12)
        .accessibilityElement(children: .combine)
    }
}

/// Share a mix (`openMixShareModal`): FAM's share sheet titled "Share this
/// mix" - to a group or a person inside FAM (the link's words as a
/// message), then the server's destinations from `/api/mixes/{id}/share`.
/// Copy is the clipboard; a destination opens its app with the words; the
/// rest go to iOS's share sheet; Instagram and Snapchat get the mix's story
/// card as a picture (`ShareTargetRows`).
struct MixShareSheet: View {
    @EnvironmentObject private var model: AppModel
    @Environment(\.dismiss) private var dismiss
    let id: String
    /// The playlist as the link will show it (§741, `drawShareMixHead`).
    var mix: Mix? = nil
    /// "Invite to edit": the owner's collaborator link (`shareMixInvite`).
    var onInvite: (() -> Void)? = nil

    @State private var link: MixShare?
    @State private var problem = ""

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text("Share this playlist")
                .font(FAMFont.heading(16, .semibold))
                .foregroundStyle(FAMColor.text)
                .padding(.horizontal, 22)
                .padding(.top, 20)
                .padding(.bottom, 14)
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    if let mix { head(mix) }
                    // To a person or a group inside FAM: the link's words,
                    // as a message (`shareSubject.kind == "mix"`).
                    SendInsideFAM(send: { to, label in await sendInside(to: to, label: label) },
                                  sent: { dismiss() })
                    // A playlist goes outside FAM from an admin only (§752):
                    // for everyone else no "Anywhere else" over nothing.
                    if link?.external != false {
                        Text("Anywhere else").monoLabel(9.5, tracking: 0.76)
                            .padding(.top, 20)
                            .padding(.bottom, 4)
                    }
                    if let link, !link.external {
                        EmptyView()
                    } else if let link {
                        ShareTargetRows(url: link.url, targets: link.targets ?? [:],
                                        isPublic: link.public,
                                        card: link.card ?? "", cardName: "fam-playlist.png",
                                        storyImage: link.storyImage ?? "",
                                        storySticker: link.storySticker ?? "") { dismiss() }
                    } else {
                        Text(problem.isEmpty ? "Making a link\u{2026}" : problem)
                            .font(FAMFont.body(12))
                            .foregroundStyle(FAMColor.textMuted)
                            .padding(.vertical, 14)
                    }
                }
                .padding(.horizontal, 22)
            }
            SheetCancelButton { dismiss() }
        }
        .padding(.bottom, 12)
        .background(FAMColor.surface)
        .environmentObject(model.social)
        // The toast over the sheet: a send's refusal in the server's words
        // ("You can message people who follow you back.") would be under it.
        .overlay(alignment: .bottom) {
            ToastView()
                .environmentObject(model.nowPlaying)
                .padding(.bottom, 70)
        }
        .task { await load() }
    }

    /// The top of the sheet (§741, `drawShareMixHead`): the playlist as the
    /// link will show it, then Share | Invite to edit - Invite is the
    /// owner's collaborator link, which a joint playlist's member cannot make.
    @ViewBuilder
    private func head(_ mix: Mix) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 10) {
                if !mix.shownCover.isEmpty {
                    MixArt(cover: mix.shownCover, size: 46, radius: 10)
                }
                VStack(alignment: .leading, spacing: 2) {
                    Text(mix.name)
                        .font(FAMFont.body(14, .semibold))
                        .foregroundStyle(FAMColor.text)
                        .lineLimit(1).truncationMode(.tail)
                    Text("\(MixesModel.briefings(mix.items.count)) · daily · public")
                        .font(FAMFont.body(11.5))
                        .foregroundStyle(FAMColor.textMuted)
                }
                Spacer(minLength: 0)
            }
            .padding(9)
            .background(RoundedRectangle(cornerRadius: 12).fill(FAMColor.surface2))
            if mix.role != "member", let onInvite {
                HStack(spacing: 8) {
                    mode("Share", "They add their own copy", on: true) {}
                    mode("Invite to edit", "They add topics to yours", on: false) { onInvite() }
                }
                .accessibilityElement(children: .contain)
                .accessibilityLabel("What the link does")
            }
        }
        .padding(.bottom, 14)
    }

    private func mode(_ title: String, _ detail: String, on: Bool, _ tap: @escaping () -> Void) -> some View {
        Button(action: tap) {
            VStack(alignment: .leading, spacing: 1) {
                Text(title).font(FAMFont.body(12.5, .bold)).foregroundStyle(FAMColor.text)
                Text(detail).font(FAMFont.body(11)).foregroundStyle(FAMColor.textMuted)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.vertical, 8).padding(.horizontal, 10)
            .background(RoundedRectangle(cornerRadius: 10)
                .strokeBorder(on ? FAMColor.copper : FAMColor.surface2, lineWidth: 1))
        }
        .buttonStyle(.press)
        .accessibilityAddTraits(on ? .isSelected : [])
    }

    private func load() async {
        do {
            link = try await model.api.shareMix(id)
        } catch {
            problem = MixesModel.sentence(error, else: "Could not make a share link")
        }
    }

    /// The SMS words with the link, as a message; before the link is made,
    /// "Still making the link — try again in a moment".
    private func sendInside(to: String, label: String) async -> Bool {
        guard let link else {
            model.nowPlaying.say("Still making the link \u{2014} try again in a moment")
            return false
        }
        // An admin's sheet has destinations; everyone's has the message (§752).
        let words = link.targets?["sms"]?.text ?? link.targets?["copy"]?.text
            ?? link.message ?? link.url
        guard !words.isEmpty else {
            model.nowPlaying.say("Still making the link \u{2014} try again in a moment")
            return false
        }
        return await model.social.sendShare(to: to, label: label, text: words)
    }
}

/// A face (`mixFaceHTML`): the picture where one is set, over two-letter
/// initials on the person's colour - the web's `SRC_HUES`, picked by
/// `personHue` (a hash of "@" + handle, else name), so one person is the
/// same colour on every surface. Ringed in the card colour.
struct PersonFace: View {
    @EnvironmentObject private var model: AppModel
    let person: MixPerson
    var size: CGFloat = 20

    /// `SRC_HUES`.
    static let hues: [UInt32] = [0xC9A876, 0x8FAE9A, 0xC3A8E0, 0xE2694F, 0x8FB4D9, 0xD9B38F]

    /// `personHue(text)` = `srcHue("@" + text)`: sum = (sum * 31 + UTF-16
    /// unit) % 9973 over the string, then one of six.
    static func hue(_ text: String) -> Color {
        var sum = 0
        for unit in ("@" + text).utf16 {
            sum = (sum * 31 + Int(unit)) % 9973
        }
        return Color(hex: hues[sum % hues.count])
    }

    /// `deriveInitials`: the first letters of the first two words, else the
    /// first two characters, without a leading "@".
    static func initials(_ text: String) -> String {
        var clean = text.trimmingCharacters(in: .whitespacesAndNewlines)
        if clean.hasPrefix("@") { clean = String(clean.dropFirst()) }
        let words = clean.split(whereSeparator: { $0.isWhitespace })
        if words.count >= 2, let a = words[0].first, let b = words[1].first {
            return (String(a) + String(b)).uppercased()
        }
        return String(clean.prefix(2)).uppercased()
    }

    private var hueKey: String {
        if let h = person.handle, !h.isEmpty { return h }
        return person.name ?? ""
    }

    private var initialsText: String {
        if let n = person.name, !n.isEmpty { return Self.initials(n) }
        if let h = person.handle, !h.isEmpty { return Self.initials(h) }
        return "?"
    }

    var body: some View {
        ZStack {
            Circle().fill(Self.hue(hueKey))
            Text(initialsText)
                .font(FAMFont.body(max(7, size * 0.4), .bold))
                .foregroundStyle(FAMColor.ink)
                .lineLimit(1)
                .minimumScaleFactor(0.6)
            if let avatar = person.avatar, !avatar.isEmpty, let url = model.api.picture(avatar) {
                FadeInImage(url: url, duration: 0.2) { $0.resizable().scaledToFill() }
            }
        }
        .frame(width: size, height: size)
        .clipShape(Circle())
        .overlay(Circle().stroke(FAMColor.surface, lineWidth: 1.5))
        .accessibilityHidden(true)
    }
}

/// A subject offered to a mix (`addTopicsRow`, also Recommended topics):
/// the subject's own icon in a cream tile, name, "{Facet} · new briefing
/// every day", and a round button with "+" - or, once in the mix, a copper
/// border and "✓".
struct SubjectRow: View {
    let subject: Subject?
    var title: String? = nil
    var icon: String? = nil
    let sub: String
    let added: Bool
    let label: String
    let action: () -> Void

    var body: some View {
        HStack(spacing: 11) {
            SubjectIcon(name: icon ?? subject?.icon ?? "news", size: 17)
                .foregroundStyle(FAMColor.copper)
                .frame(width: 32, height: 32)
                .background(added ? Color(red: 224 / 255, green: 181 / 255, blue: 99 / 255).opacity(0.16)
                            : FAMColor.surface2, in: RoundedRectangle(cornerRadius: 9))
            VStack(alignment: .leading, spacing: 2) {
                Text(title ?? subject?.label ?? "")
                    .font(FAMFont.heading(12.5, .semibold))
                    .foregroundStyle(FAMColor.text)
                    .lineSpacing(2)
                Text(sub).font(FAMFont.body(9.5)).foregroundStyle(FAMColor.textMuted)
            }
            Spacer(minLength: 4)
            Button(action: action) {
                // + and ✓ share one cell and cross on the icon swap; the
                // fill and edge turn over 150 ms (§642's topic-toggle).
                IconSwap(key: added) {
                    Text(added ? "✓" : "+")
                        .font(.system(size: 15))
                        .foregroundStyle(added ? FAMColor.ink : FAMColor.text)
                }
                    .frame(width: 30, height: 30)
                    .background(added ? FAMColor.copper : Color.clear, in: Circle())
                    .overlay(Circle().stroke(added ? FAMColor.copper : FAMColor.borderStrong))
                    .animation(Motion.anim(Motion.easeOut(Motion.Dur.colour)), value: added)
            }
            .buttonStyle(.press)
            .accessibilityLabel(label)
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 11)
        .background(FAMColor.surface, in: RoundedRectangle(cornerRadius: 12))
        .overlay(RoundedRectangle(cornerRadius: 12).stroke(added ? FAMColor.copper : FAMColor.border))
        .padding(.bottom, 9)
    }
}

/// Six dots: the drag handle (`.mix-drag`).
struct DragDots: View {
    var body: some View {
        Canvas { ctx, size in
            let sx = size.width / 12, sy = size.height / 16
            for (x, y) in [(3.0, 3.0), (9, 3), (3, 8), (9, 8), (3, 13), (9, 13)] {
                ctx.fill(Path(ellipseIn: CGRect(x: (x - 1.4) * sx, y: (y - 1.4) * sy, width: 2.8 * sx, height: 2.8 * sy)),
                         with: .foreground)
            }
        }
        .frame(width: 12, height: 16)
    }
}

/// The filled play triangle the web draws (`M8 5v14l11-7z`).
struct PlayTriangle: Shape {
    func path(in r: CGRect) -> Path {
        var p = Path()
        p.move(to: CGPoint(x: r.minX + r.width * 8 / 24, y: r.minY + r.height * 5 / 24))
        p.addLine(to: CGPoint(x: r.minX + r.width * 8 / 24, y: r.minY + r.height * 19 / 24))
        p.addLine(to: CGPoint(x: r.minX + r.width * 19 / 24, y: r.minY + r.height * 12 / 24))
        p.closeSubpath()
        return p
    }
}


/// The Public / Private knob's lock: its shackle lifts 3 pt and turns 20°
/// open (180 ms on `--ease-out`, once the knob's 220 ms move has landed)
/// and drops back shut. Reduce Motion: at once.
private struct KnobLock: View {
    let open: Bool
    let color: Color
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        ZStack {
            KnobShackle()
                .stroke(color, style: StrokeStyle(lineWidth: 1.4, lineCap: .round))
                .frame(width: 5, height: 5)
                .rotationEffect(.degrees(open ? -20 : 0), anchor: .bottomTrailing)
                .offset(y: open ? -5.5 : -2.5)
            RoundedRectangle(cornerRadius: 1.2)
                .fill(color)
                .frame(width: 8, height: 6)
                .offset(y: 2)
        }
        .frame(width: 10, height: 12)
        .animation(reduceMotion ? nil : Motion.easeOut(Motion.Dur.shackle).delay(Motion.Dur.knob), value: open)
        .accessibilityHidden(true)
    }
}

/// The shackle: two legs and the arc over them.
private struct KnobShackle: Shape {
    func path(in rect: CGRect) -> Path {
        var p = Path()
        let r = rect.width / 2
        p.move(to: CGPoint(x: rect.minX, y: rect.maxY))
        p.addLine(to: CGPoint(x: rect.minX, y: rect.minY + r))
        p.addArc(center: CGPoint(x: rect.midX, y: rect.minY + r), radius: r,
                 startAngle: .degrees(180), endAngle: .degrees(0), clockwise: false)
        p.addLine(to: CGPoint(x: rect.maxX, y: rect.maxY))
        return p
    }
}
