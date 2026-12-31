import SwiftUI
import UIKit

// The sheets and overlays the player opens, each ported from the web's
// (`static/index.html`): Go Deeper (`openGoDeeper`), the ⋯ menu
// (`openPlayerMenu`), Sources (`openSources`), Playback
// (`openSpeedLengthModal`), the Queue (`openQueue`), VIBE! (`toggleEcho`),
// Share (`openShareModal`) and What's next (`maybeOfferNextUp`). Go Deeper,
// Sources and Playback are the web's centred modals, drawn over the player
// (`OverlayModal`); the captions card is in PlayerParts.swift. Words are the
// web's own.

// MARK: - Go Deeper

/// "Go deeper" (`#goDeeperOverlay`): the suggestion chip ("Pick up the
/// thread" - the episode's `<<NEXT:>>`, or the line filled in after the store,
/// §807; no chip until one lands, never a line built from the title), the box, the six lengths, Cancel / Continue. The
/// episode keeps playing under it; one that ends under it starts nothing
/// (`goDeeperIsOpen`). Over the player it is the centred modal (`close`);
/// from a message it is a sheet.
struct GoDeeperSheet: View {
    @EnvironmentObject private var now: NowPlayingModel
    @Environment(\.dismiss) private var dismiss
    /// An episode a message carries, before it has been played
    /// (`goDeeperOnShared`): the follow-up builds on it, not on the player.
    var base: SharedEpisode? = nil
    /// Where a follow-up of `base` goes (the chat plays it).
    var onGo: ((String, Double, Bool) -> Void)? = nil
    /// Set when drawn as the player's modal: how it closes.
    var close: (() -> Void)? = nil
    /// The episode check (`#surveyPulse`), when an episode ended into this
    /// sheet (§886: the What's next card it rode on is gone).
    var episodeCheck: AnyView? = nil
    @State private var typed = ""
    @State private var minutes: Double = 1.5
    @State private var baseThread = ""
    /// A shared episode's other loose ends (§710), off the same answer.
    @State private var baseThreads: [String] = []
    /// The AI question is up over the sheet (`withAiConsent`): one ask at a time.
    @State private var asking = false
    @FocusState private var typing: Bool
    /// The line the chip shows (`goDeeperShown`, §643): a new `<<NEXT:>>`
    /// line is not drawn while a finger is on the chip or for 300 ms after
    /// it lifts, and what is sent is what was on screen at touch-down
    /// (`goDeeperHold`) - never a line swapped in under the finger.
    @State private var shownLine = ""
    /// A new suggestion writes itself in, left to right (round three,
    /// §643 `go-deeper-box` B: 320 ms, the title's old wipe).
    @State private var lineReveal: CGFloat = 1
    @State private var held = false
    @State private var holdUntil = Date.distantPast
    @State private var pressedLine: String?

    /// The chip's line: the one shown, else (before the first frame has
    /// kept one) the suggestion.
    private var chipLine: String { shownLine.isEmpty ? suggestion : shownLine }

    private static let lengths: [Double] = [1, 1.5, 2, 3, 4, 5]

    private var thread: String { base == nil ? now.thread : baseThread }
    /// The other ways down (`goDeeperThreads`, §710): only beside the
    /// episode's own NEXT line, never the lead again, at most three.
    private var otherThreads: [String] {
        guard !thread.isEmpty else { return [] }
        let list = base == nil ? now.threads : baseThreads
        return Array(list.filter { !$0.isEmpty && $0 != thread }.prefix(3))
    }

    /// The way down, or nothing (§807): "What's the bigger story behind
    /// <title>?" asked for the episode just heard, so it is gone.
    private var suggestion: String { thread }

    var body: some View {
        if close == nil {
            form
                .padding(20)
                .background(FAMColor.surface)
        } else {
            form
        }
    }

    private func shut() {
        if let close { close() } else { dismiss() }
    }

    private var form: some View {
        VStack(alignment: .leading, spacing: 0) {
            ModalTitle(text: "Go deeper")
            Text("Ask a follow-up, or steer where this goes next")
                .monoLabel(9.5, tracking: 0.76)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.bottom, 8)
            if let episodeCheck { episodeCheck }
            if !chipLine.isEmpty {
                chip.padding(.bottom, 10)
            }
            if !otherThreads.isEmpty {
                VStack(spacing: 6) {
                    ForEach(otherThreads, id: \.self) { line in otherThread(line) }
                }
                .padding(.top, -4)
                .padding(.bottom, 10)
            }
            TextField("", text: $typed, prompt: Text("Or type your own follow-up").foregroundColor(FAMColor.textFaint))
                .font(FAMFont.body(13))
                .foregroundStyle(FAMColor.text)
                .focused($typing)
                .padding(.horizontal, 12)
                .frame(minHeight: 41)
                .background(FAMColor.background, in: RoundedRectangle(cornerRadius: 10))
                .overlay(RoundedRectangle(cornerRadius: 10).stroke(FAMColor.borderStrong))
                .submitLabel(.go)
                .onSubmit { confirm() }
            Text("Length (minutes)")
                .monoLabel(9.5, tracking: 0.76)
                .padding(.top, 22)
                .padding(.bottom, 8)
            lengthRow
            // No gap above the buttons: the web's row touches the lengths.
            HStack(spacing: 8) {
                Spacer()
                ModalButton(label: "Cancel") { shut() }
                ModalButton(label: "Continue", primary: true) { confirm() }
            }
        }
        // The way out, top right (`#goDeeperX`, §687): the dim alone was
        // confusing to leave by. 28 pt, 12 from the card's edge.
        .overlay(alignment: .topTrailing) {
            Button { shut() } label: {
                Image(systemName: "xmark")
                    .font(.system(size: 13, weight: .bold))
                    .foregroundStyle(FAMColor.textMuted)
                    .frame(width: 28, height: 28)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.press)
            .accessibilityLabel("Close")
            .offset(x: 8, y: -8)
        }
        .onAppear {
            if shownLine.isEmpty { shownLine = suggestion }
            now.goDeeperOpen = true
            // The episode's own length, rounded to a half and kept to 1-5
            // (`offeredMinutes`).
            let m = ((base?.minutes ?? now.episode?.key.minutes ?? 1.5) * 2).rounded() / 2
            minutes = min(max(m, 1), 5)
        }
        .onDisappear { now.goDeeperOpen = false }
        .onChange(of: suggestion) { _, _ in adoptSuggestion() }
        .task {
            // A shared episode's own predicted follow-up, from what is kept.
            guard let base else { return }
            let key = EpisodeKey(query: base.query, minutes: base.minutes)
            if let next = try? await now.api.next(key, cachedOnly: true) {
                baseThread = next.thread ?? ""
                baseThreads = Array((next.threads ?? []).prefix(3))
            }
        }
    }

    /// A new suggestion is drawn only when no finger is on the chip and
    /// 300 ms have passed since one lifted (`GO_DEEPER_HOLD_MS`).
    private func adoptSuggestion() {
        let next = suggestion
        guard next != shownLine else { return }
        let wait = holdUntil.timeIntervalSinceNow
        if held || wait > 0 {
            Task { @MainActor in
                try? await Task.sleep(nanoseconds: UInt64((max(wait, 0) + 0.05) * 1_000_000_000))
                adoptSuggestion()
            }
            return
        }
        let wipes = !shownLine.isEmpty && !Motion.reduced
        shownLine = next
        if wipes {
            lineReveal = 0
            withAnimation(.timingCurve(0.4, 0, 0.2, 1, duration: 0.32)) { lineReveal = 1 }
        }
    }

    private var chip: some View {
        Button {
            let line = pressedLine ?? chipLine
            pressedLine = nil
            go(line, typed: false)
        } label: {
            // What's next's old lead tile, now this sheet's (§886): the line,
            // then the player's yellow GO DEEPER pill (§884).
            VStack(alignment: .leading, spacing: 9) {
                Text(chipLine.sentenceStart)
                    .font(FAMFont.heading(13.5, .semibold))
                    .foregroundStyle(FAMColor.text)
                    .multilineTextAlignment(.leading)
                    .lineSpacing(12 * 0.35 - 3)
                    .fixedSize(horizontal: false, vertical: true)
                    .mask(alignment: .leading) {
                        GeometryReader { geo in
                            Rectangle().frame(width: geo.size.width * lineReveal)
                        }
                    }
                Text("GO DEEPER")
                    .font(FAMFont.body(10.5, .bold))
                    .tracking(0.63)
                    .foregroundStyle(FAMColor.ink)
                    .padding(.horizontal, 14)
                    .padding(.vertical, 6)
                    .background(FAMColor.deeper, in: Capsule())
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, 14)
            .padding(.top, 12)
            .padding(.bottom, 13)
            .background(FAMColor.surface, in: RoundedRectangle(cornerRadius: 12))
            .overlay(RoundedRectangle(cornerRadius: 12).stroke(FAMColor.deeper, lineWidth: 1.5))
        }
        .buttonStyle(.press)
        // What the chip showed at touch-down is what is sent.
        .simultaneousGesture(DragGesture(minimumDistance: 0)
            .onChanged { _ in
                if !held {
                    held = true
                    pressedLine = chipLine
                }
            }
            .onEnded { _ in
                held = false
                holdUntil = Date().addingTimeInterval(0.3)
            })
    }

    /// One of the other ways down (`.deeper-thread`): quieter than the
    /// lead chip - a hairline, not copper - and sent as FAM's own
    /// suggestion is, as written (`useOtherThread`).
    private func otherThread(_ line: String) -> some View {
        Button { go(line, typed: false, offered: line) } label: {
            Text(line.sentenceStart)
                .font(FAMFont.body(12, .medium))
                .foregroundStyle(FAMColor.text)
                .multilineTextAlignment(.leading)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, 14)
                .padding(.vertical, 9)
                .background(FAMColor.surface, in: RoundedRectangle(cornerRadius: 12))
                .overlay(RoundedRectangle(cornerRadius: 12).stroke(FAMColor.borderStrong))
        }
        .buttonStyle(.press)
    }

    private var lengthRow: some View {
        HStack(spacing: 6) {
            ForEach(Self.lengths, id: \.self) { value in
                lengthPill(value)
            }
        }
    }

    private func lengthPill(_ value: Double) -> some View {
        let on = value == minutes
        return Button { minutes = value } label: {
            Text(FAMAPI.minutes(value))
                .font(FAMFont.mono(9.5, bold: on))
                .foregroundStyle(on ? FAMColor.ink : FAMColor.textMuted)
                .frame(maxWidth: .infinity)
                .padding(.vertical, 8)
                .background(on ? FAMColor.copper : FAMColor.surface, in: Capsule())
                .overlay(Capsule().stroke(on ? FAMColor.copper : FAMColor.borderStrong))
                // The lengths just recolour, 150 ms (round three).
                .animation(Motion.anim(.easeOut(duration: 0.15)), value: on)
        }
        .buttonStyle(.press)
        .accessibilityLabel("\(FAMAPI.minutes(value)) minutes")
        .accessibilityAddTraits(on ? .isSelected : [])
    }

    /// Continue with nothing typed sends the line on the chip (§643).
    private func confirm() {
        let words = typed.trimmingCharacters(in: .whitespacesAndNewlines)
        let line = chipLine
        if words.isEmpty {
            if line.isEmpty { typing = true; return }
            go(line, typed: false)
        } else {
            go(words, typed: words != line)
        }
    }

    /// A Go Deeper question is the listener's words too (consent.py): the
    /// AI question first, for any Go Deeper - the suggestion's too - with
    /// this still open over the player (`confirmGoDeeper`). A message's Go
    /// Deeper is a sheet, which would cover the question, so it closes
    /// first and asks over the conversation.
    /// `offered` is the suggestion the words came from when it was not the
    /// chip's - one of the other threads - so it is not taken for the
    /// listener's own words (`own`, consent.py).
    private func go(_ words: String, typed: Bool, offered: String? = nil) {
        guard !asking else { return }
        if base != nil {
            shut()
            now.goDeeperOpen = false
            let chosen = minutes
            let suggested = offered ?? chipLine
            let send = onGo
            let ensure = now.ensureConsent
            Task { @MainActor in
                guard await ensure() else { return }
                let question = words.trimmingCharacters(in: .whitespacesAndNewlines)
                guard !question.isEmpty, let send else { return }
                // FAM's own suggestion is not the listener's words (`own`).
                send(question, chosen, typed || question != suggested)
            }
            return
        }
        asking = true
        let ensure = now.ensureConsent
        Task { @MainActor in
            let allowed = await ensure()
            asking = false
            guard allowed else { return }
            shut()
            now.goDeeperOpen = false
            now.followUp(words, minutes: minutes, typed: typed,
                         suggested: offered ?? chipLine)
        }
    }
}

// MARK: - The ⋯ menu

/// `openPlayerMenu`: the episode's picture, title and searcher, then the
/// rows in the web's order with the web's icons (`MENU_ICONS`), and Cancel.
struct PlayerMenu: View {
    @EnvironmentObject private var model: AppModel
    @EnvironmentObject private var now: NowPlayingModel
    @EnvironmentObject private var player: StreamPlayer
    @Environment(\.dismiss) private var dismiss
    @Binding var sheet: PlayerSheet?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) {
                header
                rows
                SheetCancelButton { dismiss() }
            }
            .padding(.bottom, 12)
        }
        .background(FAMColor.surface)
    }

    private var header: some View {
        HStack(spacing: 12) {
            // The picture only when there is one (`menuHead`'s thumb).
            if let pic = now.picture ?? player.picture {
                Picture(url: pic)
                    .frame(width: 44, height: 44)
                    .background(FAMColor.surface2)
                    .clipShape(RoundedRectangle(cornerRadius: 8))
            }
            VStack(alignment: .leading, spacing: 3) {
                Text(now.episode == nil ? player.title : now.title)
                    .font(FAMFont.body(14, .semibold))
                    .foregroundStyle(FAMColor.text)
                    .lineLimit(3)
                    .fixedSize(horizontal: false, vertical: true)
                if !now.searcher.isEmpty {
                    Text(now.searcher)
                        .font(FAMFont.body(11.5))
                        .foregroundStyle(FAMColor.textMuted)
                        .lineLimit(1)
                }
            }
            Spacer(minLength: 0)
        }
        // `.sheet-head`: padding 4 4 12 inside the sheet's 10 top, a faint
        // rule under it and 6 below.
        .padding(.horizontal, 4)
        .padding(.top, 14)
        .padding(.bottom, 12)
        .overlay(alignment: .bottom) { Rectangle().fill(FAMColor.border).frame(height: 1) }
        .padding(.bottom, 6)
    }

    @ViewBuilder private var rows: some View {
        row("Share", Icons.menuShare) { open(.share) }
        row(now.vibed ? "Take back your VIBE!" : "VIBE! to your friends", Icons.reshare) {
            if now.vibed {
                dismiss()
                now.unvibe()
            } else if now.episode == nil {
                dismiss()
                now.say("Play something first")
            } else {
                open(.vibe)
            }
        }
        row(now.saved ? "Remove from Save for Later" : "Save for later", Icons.bookmark) {
            dismiss()
            now.toggleSave()
        }
        row("Closed captions \u{00B7} \(now.captionsOn ? "On" : "Off")", PlayerIcons.captionsMenu) {
            dismiss()
            now.setCaptions(!now.captionsOn)
        }
        Button {
            if (now.episode?.key.query ?? "").isEmpty {
                dismiss()
                now.say("Play something first")
            } else {
                open(.addToMix)
            }
        } label: {
            HStack(spacing: 14) {
                menuIcon(Icons.circlePlus)
                AddToPlaylistLabel()
                Spacer()
            }
            .padding(.horizontal, 22)
            .padding(.vertical, 14)
            .contentShape(Rectangle())
        }
        .buttonStyle(.press)
        if model.canRemoveFromPlayingMix {
            row("Remove from this playlist", PlayerIcons.circleMinus) {
                dismiss()
                model.removeFromPlayingMix()
            }
        }
        row("Add to Queue", Icons.addQueue) {
            dismiss()
            if let ep = now.episode { now.addToQueue(ep) } else { now.say("Nothing to queue") }
        }
        row("Go to Queue", Icons.queue) { open(.queue) }
        // Something wrong with how it played (the owner's 11.18 notes,
        // §653) - not "Report", which is for harmful content.
        row("Report a problem", PlayerIcons.alert) { open(.problem) }
        if now.episode != nil {
            row("Report", PlayerIcons.flag, danger: true) { open(.report) }
        }
    }

    private func open(_ next: PlayerSheet) {
        // One sheet at a time: close this, then open the next.
        sheet = nil
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.35) { sheet = next }
    }

    private func menuIcon(_ path: Path) -> some View {
        WebIcon(path: path, size: 18, line: 1.8)
            .foregroundStyle(FAMColor.textMuted)
            .frame(width: 22)
    }

    private func row(_ label: String, _ icon: Path, danger: Bool = false,
                     action: @escaping () -> Void) -> some View {
        Button(action: action) {
            HStack(spacing: 14) {
                menuIcon(icon)
                Text(label)
                    .font(FAMFont.body(13.5, .semibold))
                    .foregroundStyle(danger ? FAMColor.coral : FAMColor.text)
                Spacer()
            }
            .padding(.horizontal, 22)
            .padding(.vertical, 14)
            .contentShape(Rectangle())
        }
        .buttonStyle(.press)
    }
}

/// "Add to myFAM Playlist", with "myFAM" drawn as the wordmark
/// (`addToPlaylistLabel`, `myFamMark`); read aloud as the words.
struct AddToPlaylistLabel: View {
    var body: some View {
        // "my" in the row's own type; F A M the heading's glyphs, one cap
        // tall and muted like every svg in a menu row (`.menu-row svg`).
        HStack(alignment: .firstTextBaseline, spacing: 0) {
            Text("Add to my")
            FAMLetters(capHeight: 13.5 * 0.7, color: FAMColor.textMuted)
                .padding(.leading, 13.5 * 0.15)
                .alignmentGuide(.firstTextBaseline) { d in d[.bottom] }
            Text(" Playlist")
        }
        .font(FAMFont.body(13.5, .semibold))
        .foregroundStyle(FAMColor.text)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Add to myFAM Playlist")
    }
}

// MARK: - Sources

/// `openSources`: the centred card, "Sources" and a 30 pt round X; a row
/// per publisher (its mark, the headline - green for a live feed, copper
/// for an attachment - and "host · tier · date", ↗ when it opens); the
/// cross-check note under them.
struct SourcesSheet: View {
    @EnvironmentObject private var now: NowPlayingModel
    @Environment(\.openURL) private var openURL
    let close: () -> Void

    var body: some View {
        HStack {
            Text("Sources")
                .font(FAMFont.heading(16, .medium))
                .foregroundStyle(FAMColor.text)
            Spacer()
            Button(action: close) {
                WebIcon(path: Icons.close, size: 14, line: 2)
                    .foregroundStyle(FAMColor.text)
                    .frame(width: 30, height: 30)
                    .overlay(Circle().stroke(FAMColor.borderStrong))
            }
            .buttonStyle(.press)
            .accessibilityLabel("Close")
        }
        .padding(.bottom, 8)
        // The card grows with its rows up to 76% of the screen, then scrolls
        // (`max-height: 76%`). Measured rather than `.frame(maxHeight:)`,
        // which would always take the whole 76%.
        ScrollView {
            list
                .background(GeometryReader { geo in
                    Color.clear
                        .onAppear { listHeight = geo.size.height }
                        .onChange(of: geo.size.height) { _, h in listHeight = h }
                })
        }
        .scrollBounceBehavior(.basedOnSize)
        .frame(height: min(max(listHeight, 40), UIScreen.main.bounds.height * 0.76 - 90))
    }

    @State private var listHeight: CGFloat = 0

    private var list: some View {
        VStack(alignment: .leading, spacing: 0) {
                let items = now.sources?.items ?? []
                if items.isEmpty {
                    Text("No sources for this episode.")
                        .font(FAMFont.body(12))
                        .foregroundStyle(FAMColor.textMuted)
                        .padding(.vertical, 10)
                }
                ForEach(items, id: \.self) { item in
                    sourceRow(item)
                }
                if let r = now.sources?.retrievers, r.count > 1 {
                    Text("Cross-checked across \(r.joined(separator: " and ")).")
                        .font(FAMFont.body(11))
                        .foregroundStyle(FAMColor.textMuted)
                        .padding(.top, 12)
                }
            }
    }

    private func sourceRow(_ item: SourceItem) -> some View {
        Button {
            if let s = item.url, let url = URL(string: s) { openURL(url) }
        } label: {
            HStack(spacing: 12) {
                SourceMark(label: item.label, url: item.url, size: 30)
                VStack(alignment: .leading, spacing: 3) {
                    Text(item.title?.isEmpty == false ? item.title! : item.label)
                        .font(FAMFont.body(12, .semibold))
                        .foregroundStyle(nameColor(item))
                        .multilineTextAlignment(.leading)
                    Text([item.label, item.tier, item.at].compactMap { $0 }.filter { !$0.isEmpty }
                        .joined(separator: " \u{00B7} "))
                        .monoLabel(8, color: FAMColor.textFaint, tracking: 0.48)
                }
                Spacer(minLength: 0)
                if item.url != nil {
                    Text("\u{2197}")
                        .font(FAMFont.body(13))
                        .foregroundStyle(FAMColor.textFaint)
                }
            }
            .padding(.vertical, 10)
            .overlay(alignment: .bottom) { Rectangle().fill(FAMColor.border).frame(height: 1) }
        }
        .buttonStyle(.press)
        .disabled(item.url == nil)
    }

    private func nameColor(_ item: SourceItem) -> Color {
        switch item.kind {
        case "live": return FAMColor.sage
        case "attachment": return FAMColor.copper
        default: return FAMColor.text
        }
    }
}

// MARK: - Playback (`openSpeedLengthModal`)

/// "Playback": Speed, a white row that opens its choices as an action
/// sheet; Done. No Length or Voice row (the owner, 11.24 and 11.25, §693):
/// both are picked before a search, on the search page (the voice in
/// Settings too); picked here, either threw away the episode playing and
/// made it again from the start.
struct PlaybackSheet: View {
    @EnvironmentObject private var model: AppModel
    @EnvironmentObject private var player: StreamPlayer
    @EnvironmentObject private var now: NowPlayingModel
    let close: () -> Void
    /// The action sheet a row opens (speed).
    let open: (PlayerSheet) -> Void

    var body: some View {
        ModalTitle(text: "Playback")
        field("Speed", "\(FAMAPI.minutes(player.rate))x") { open(.speed) }
        ModalButton(label: "Done", primary: true, wide: true) { close() }
            .padding(.top, 4)
    }

    private func field(_ label: String, _ value: String, action: @escaping () -> Void) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(label).monoLabel(9.5, tracking: 0.76)
            Button(action: action) {
                Text(value)
                    .font(FAMFont.body(13, .semibold))
                    .foregroundStyle(FAMColor.text)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, 12)
                    .frame(minHeight: 39)
                    .background(FAMColor.background, in: RoundedRectangle(cornerRadius: 10))
                    .overlay(RoundedRectangle(cornerRadius: 10).stroke(FAMColor.borderStrong))
            }
            .buttonStyle(.press)
            .accessibilityLabel("\(label): \(value)")
        }
        .padding(.bottom, 14)
    }
}

// MARK: - The queue

/// `openQueue` (§519): "Queue", then Now playing (its picture, or ▶; the
/// detour line while Go Deeper is a detour of a playlist), "Next from
/// {mix}" numbered from the next one and not tappable, and "Next in queue"
/// - a tap plays it and ends any playlist.
///
/// **Spotify's queue** (PROBLEMS.md §954, the owner's plan of 12.17): each
/// row under "Next in queue" has a three-line handle at its right in place
/// of the ×. Dragging the handle moves the episode, at once, no long press;
/// the rest of the row still scrolls the list. A row swiped left shows red
/// with a bin and, past 100 pt or on a flick, is taken out on release (Undo
/// on the line, as the × had). Now playing and the playlist's rows never
/// move. VoiceOver has Move up, Move down and Remove from queue on each row.
struct QueueSheet: View {
    /// Before a queued row plays: where the player cannot open over the
    /// screen the Queue was opened on (the catalogue), that screen closes.
    var beforePlay: () -> Void = {}

    /// Spelled out: the private state below would make the memberwise
    /// initialiser private to this file.
    init(beforePlay: @escaping () -> Void = {}) {
        self.beforePlay = beforePlay
    }

    @EnvironmentObject private var model: AppModel
    @EnvironmentObject private var now: NowPlayingModel
    @Environment(\.dismiss) private var dismiss
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    @StateObject private var lock = RowGestureLock()
    @State private var scroller = ListScroller()
    /// Rows swiped out: gone from the queue at the release, drawn where they
    /// were until their red has filled the row and held.
    @State private var leaving: [Leaving] = []
    /// Swiped rows fade as they go (the × slid them out).
    @State private var swiped: Set<UUID> = []
    @State private var heights: [UUID: CGFloat] = [:]
    @State private var hint = false

    // The handle's drag (§5).
    @State private var dragID: UUID?
    @State private var dragFrom = 0
    @State private var target = 0
    @State private var fingerY: CGFloat = 0
    @State private var scrolledBy: CGFloat = 0
    @State private var settleID: UUID?
    @State private var settleY: CGFloat = 0
    @GestureState private var handleDown = false

    private struct Leaving {
        let entry: QueueEntry
        let at: Int
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text("Queue")
                .font(FAMFont.heading(19, .semibold))
                .foregroundStyle(FAMColor.text)
                .padding(.horizontal, 22)
                .padding(.top, 16)
                .padding(.bottom, 4)
                .accessibilityAddTraits(.isHeader)
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    group("Now playing")
                    nowRow
                    mixRows
                    group("Next in queue")
                    if hint && now.queue.count >= 2 {
                        Text(QueueHint.text)
                            .font(FAMFont.body(11.5))
                            .foregroundStyle(FAMColor.textFaint)
                            .padding(.horizontal, 22)
                            .padding(.bottom, 6)
                            .transition(.opacity)
                    }
                    if shown.isEmpty {
                        empty("Your queue is empty. Add episodes from the three dots on the player or on a DailyFAM tile, or swipe one right in a list.")
                    }
                    VStack(spacing: 0) {
                        ForEach(Array(shown.enumerated()), id: \.element.id) { index, entry in
                            queueRow(entry, place: index + 1)
                                .offset(y: shift(entry.id))
                                .zIndex(entry.id == dragID || entry.id == settleID ? 1 : 0)
                                // A neighbour makes way in 180 ms; the
                                // dragged row follows the finger, unanimated.
                                .animation(entry.id == dragID || reduceMotion ? nil : Motion.easeInOut(0.18),
                                           value: target)
                                .transition(swiped.contains(entry.id) ? .opacity : .rowRemoval)
                        }
                    }
                    .onPreferenceChange(QueueRowHeights.self) { heights = $0 }
                }
                .animation(Animation.rowFold, value: now.queue)
                .background(ScrollViewFinder(scroller: scroller))
            }
            .scrollDisabled(lock.busy)
            Button { dismiss() } label: {
                Text("Close")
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
        .padding(.bottom, 12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(FAMColor.surface)
        .onAppear {
            hint = QueueHint.due && now.queue.count >= 2
            if hint { QueueHint.opened() }
        }
        .onDisappear { cancelDrag(animated: false) }
        // The queue changed under a drag (an episode ended and the first
        // entry began, a Play all added its rest): the slots the drag was
        // measuring are gone, so it goes back where it was, nothing moved.
        // A drop's own move changes the queue after `dragID` is cleared.
        .onChange(of: now.queue.map(\.id)) { _, _ in
            if dragID != nil { cancelDrag(animated: false) }
        }
        .onChange(of: handleDown) { _, down in
            // A touch the system took away ends no `onEnded`: back where it was.
            guard !down else { return }
            DispatchQueue.main.async { if dragID != nil { cancelDrag(animated: true) } }
        }
    }

    /// The queue as drawn: the queue itself, with each row swiped out still
    /// in its old place until it has gone.
    private var shown: [QueueEntry] {
        var list = now.queue
        for gone in leaving where !list.contains(where: { $0.id == gone.entry.id }) {
            list.insert(gone.entry, at: min(gone.at, list.count))
        }
        return list
    }

    private func group(_ text: String) -> some View {
        Text(text)
            .monoLabel(9, color: FAMColor.textFaint, tracking: 1.08)
            .padding(.horizontal, 22)
            .padding(.top, 16)
            .padding(.bottom, 4)
    }

    private func empty(_ text: String) -> some View {
        Text(text)
            .font(FAMFont.body(12.5))
            .foregroundStyle(FAMColor.textFaint)
            .fixedSize(horizontal: false, vertical: true)
            .padding(.horizontal, 22)
            .padding(.top, 6)
            .padding(.bottom, 8)
    }

    @ViewBuilder private var nowRow: some View {
        if now.episode == nil {
            empty("Nothing is playing.")
        } else {
            let detourLine = (model.playingDetour && model.mixPlay != nil)
                ? "Going deeper \u{00B7} \(model.mixPlay?.name ?? "your playlist") carries on after" : ""
            HStack(spacing: 12) {
                pic(now.picture, mark: "\u{25B6}", now: true)
                texts(now.title, sub: detourLine, now: true)
                Spacer(minLength: 0)
            }
            .padding(.leading, 22)
            .padding(.trailing, 14)
            .padding(.vertical, 7)
            .frame(minHeight: 56)
        }
    }

    /// The playlist's episode a Go Deeper interrupted: it comes back first,
    /// where it was (the owner's call, PARITY.md), so it heads the list.
    private var resuming: InterruptedItem? {
        model.playingDetour ? model.mixPlay?.interrupted : nil
    }

    @ViewBuilder private var mixRows: some View {
        if let list = model.mixPlay, !model.mixUpNext.isEmpty || resuming != nil {
            let name = list.name.isEmpty ? "your playlist" : list.name
            let offset = resuming == nil ? 0 : 1
            group("Next from \(name)")
            if let back = resuming {
                HStack(spacing: 12) {
                    pic(back.episode.picture, mark: "1", now: false)
                    texts(back.episode.title, sub: name, now: false)
                    Spacer(minLength: 0)
                }
                .padding(.leading, 22)
                .padding(.trailing, 14)
                .padding(.vertical, 7)
                .frame(minHeight: 56)
            }
            ForEach(Array(model.mixUpNext.enumerated()), id: \.offset) { index, item in
                HStack(spacing: 12) {
                    pic(nil, mark: "\(index + 1 + offset)", now: false)
                    texts(item.title.isEmpty ? item.query : item.title, sub: name, now: false)
                    Spacer(minLength: 0)
                }
                .padding(.leading, 22)
                .padding(.trailing, 14)
                .padding(.vertical, 7)
                .frame(minHeight: 56)
            }
        }
    }

    // MARK: A queued row

    /// The handle's touch target: the full row height, 48 pt wide, its
    /// glyph's centre 24 pt from the trailing edge (§5.1).
    private static let handleWidth: CGFloat = 48

    private func queueRow(_ entry: QueueEntry, place: Int) -> some View {
        let lifted = entry.id == dragID
        let title = entry.episode.title
        return SwipeRow(id: entry.id, spec: .removeFromQueue, lock: lock,
                        enabled: dragID == nil && !swiped.contains(entry.id),
                        reservedTrailing: Self.handleWidth,
                        onCommit: { swipeOut(entry) },
                        onFinished: { letGo(entry.id) }) {
            HStack(spacing: 12) {
                Button {
                    guard lock.tapAllowed else { return }
                    dismiss()
                    beforePlay()
                    model.stopEpisode()
                    now.playFromQueue(entry)
                } label: {
                    HStack(spacing: 12) {
                        pic(entry.episode.picture, mark: "\(place)", now: false)
                        texts(title, sub: "Queued", now: false)
                        Spacer(minLength: 0)
                    }
                    .padding(.leading, 22)
                    .padding(.vertical, 7)
                    .frame(minHeight: 56)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.press)
                handle(entry)
            }
            // Opaque, so the panel shows only where the row has moved off;
            // a lifted row is a step lighter than the sheet (§5.3).
            .background(lifted ? FAMColor.surface2 : FAMColor.surface)
            .animation(reduceMotion ? nil : Motion.easeOut(0.12), value: lifted)
        }
        .shadow(color: Color.black.opacity(lifted ? 0.35 : 0), radius: lifted ? 8 : 0, x: 0, y: 0)
        .background(GeometryReader { g in
            Color.clear.preference(key: QueueRowHeights.self, value: [entry.id: g.size.height])
        })
        .accessibilityElement(children: .combine)
        .accessibilityLabel(title)
        .accessibilityHint("Queued")
        .accessibilityAction(named: "Move up") { step(entry.id, by: -1) }
        .accessibilityAction(named: "Move down") { step(entry.id, by: 1) }
        .accessibilityAction(named: "Remove from queue") { removeByAction(entry.id) }
    }

    private func handle(_ entry: QueueEntry) -> some View {
        QueueHandleGlyph()
            .foregroundStyle(FAMColor.text)
            .frame(width: Self.handleWidth)
            .frame(maxHeight: .infinity)
            .contentShape(Rectangle())
            .gesture(DragGesture(minimumDistance: 1, coordinateSpace: .global)
                .updating($handleDown) { _, down, _ in down = true }
                .onChanged { g in
                    if dragID == nil { pickUp(entry.id) }
                    guard dragID == entry.id else { return }
                    fingerY = g.translation.height
                    scroller.follow(fingerY: g.location.y)
                    retarget()
                }
                .onEnded { _ in if dragID == entry.id { drop() } })
            .accessibilityLabel("Reorder")
            .accessibilityHint(entry.episode.title)
    }

    // MARK: Swipe out (§6)

    private func swipeOut(_ entry: QueueEntry) {
        guard let at = now.queue.firstIndex(where: { $0.id == entry.id }) else { return }
        // Out of the queue now - an episode ending in the next half second
        // must never start it - and drawn in place until its red has held.
        leaving.append(Leaving(entry: entry, at: at))
        swiped.insert(entry.id)
        var still = Transaction()
        still.disablesAnimations = true
        withTransaction(still) { _ = now.removeFromQueue(id: entry.id) }
        hintDone()
        voiceOverSays("Removed from queue")
    }

    /// The red has filled the row and held: the row fades as the rows below
    /// close up (200 ms).
    private func letGo(_ id: UUID) {
        withAnimation(reduceMotion ? .linear(duration: 0.15) : Motion.easeInOut(0.2)) {
            leaving.removeAll { $0.entry.id == id }
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { swiped.remove(id) }
    }

    private func removeByAction(_ id: UUID) {
        withAnimation(Motion.anim(Motion.easeInOut(0.2))) { _ = now.removeFromQueue(id: id) }
        hintDone()
        voiceOverSays("Removed from queue")
    }

    // MARK: Drag to reorder (§5)

    /// The rows' natural tops, in queue order, from their measured heights.
    private func height(_ id: UUID) -> CGFloat { heights[id] ?? 56 }

    private func top(of index: Int, in ids: [UUID]) -> CGFloat {
        ids.prefix(index).reduce(0) { $0 + height($1) }
    }

    /// The dragged row's offset from its own slot, kept between the top of
    /// the first slot and the bottom of the last.
    private var dragOffset: CGFloat {
        guard let id = dragID else { return 0 }
        let ids = now.queue.map(\.id)
        let mine = top(of: dragFrom, in: ids)
        let total = ids.reduce(0) { $0 + height($1) }
        let y = fingerY + scrolledBy
        return min(max(y, -mine), total - height(id) - mine)
    }

    private func shift(_ id: UUID) -> CGFloat {
        if id == dragID { return dragOffset }
        if id == settleID { return settleY }
        guard let moving = dragID, let i = now.queue.firstIndex(where: { $0.id == id }) else { return 0 }
        let h = height(moving)
        if dragFrom < target && i > dragFrom && i <= target { return -h }
        if target < dragFrom && i >= target && i < dragFrom { return h }
        return 0
    }

    private func pickUp(_ id: UUID) {
        guard settleID == nil, leaving.isEmpty,
              let from = now.queue.firstIndex(where: { $0.id == id }), lock.take(id) else { return }
        dragFrom = from
        target = from
        fingerY = 0
        scrolledBy = 0
        dragID = id
        scroller.moved = { d in
            scrolledBy += d
            retarget()
        }
        QueueHaptics.medium()
    }

    /// Where the row would land: past each neighbour's middle, that
    /// neighbour makes way.
    private func retarget() {
        guard let id = dragID else { return }
        let ids = now.queue.map(\.id)
        let centre = top(of: dragFrom, in: ids) + dragOffset + height(id) / 2
        var place = 0
        var y: CGFloat = 0
        for other in ids {
            let h = height(other)
            if other != id && y + h / 2 < centre { place += 1 }
            y += h
        }
        if place != target {
            target = place
            QueueHaptics.tick()
        }
    }

    /// The order is set the moment the finger lifts; the row then settles
    /// into its slot over 200 ms.
    private func drop() {
        guard let id = dragID else { return }
        scroller.stop()
        let before = now.queue.map(\.id)
        let drawnAt = top(of: dragFrom, in: before) + dragOffset
        let to = target
        var rest = before
        rest.removeAll { $0 == id }
        let landsAt = top(of: to, in: rest)
        var still = Transaction()
        still.disablesAnimations = true
        withTransaction(still) {
            if now.moveInQueue(id, to: to) {
                hintDone()
                voiceOverSays("Moved to position \(to + 1) of \(now.queue.count)")
            }
            dragID = nil
            target = 0
            fingerY = 0
            scrolledBy = 0
            settleID = id
            settleY = drawnAt - landsAt
        }
        QueueHaptics.light()
        settle(id, animated: !reduceMotion)
    }

    /// The dropped (or put back) row eases into its slot, then the list is free.
    private func settle(_ id: UUID, animated: Bool) {
        let finish = {
            if settleID == id { settleID = nil }
            lock.release(id)
        }
        guard animated else {
            settleY = 0
            finish()
            return
        }
        withAnimation(Motion.easeOut(0.2)) { settleY = 0 } completion: { finish() }
    }

    /// Back to its own slot, nothing changed (the system took the touch,
    /// the sheet went, or the dragged episode began to play).
    private func cancelDrag(animated: Bool) {
        guard let id = dragID else { return }
        scroller.stop()
        let back = dragOffset
        var still = Transaction()
        still.disablesAnimations = true
        withTransaction(still) {
            dragID = nil
            target = 0
            fingerY = 0
            scrolledBy = 0
            settleID = id
            settleY = back
        }
        settle(id, animated: animated && !reduceMotion)
    }

    /// VoiceOver's Move up / Move down.
    private func step(_ id: UUID, by delta: Int) {
        guard let i = now.queue.firstIndex(where: { $0.id == id }) else { return }
        let to = i + delta
        guard to >= 0, to < now.queue.count else { return }
        withAnimation(Motion.anim(Motion.easeInOut(0.18))) { _ = now.moveInQueue(id, to: to) }
        hintDone()
        voiceOverSays("Moved to position \(to + 1) of \(now.queue.count)")
    }

    private func hintDone() {
        QueueHint.done()
        if hint { withAnimation(Motion.anim(Motion.easeOut(0.2))) { hint = false } }
    }

    /// `.q-pic`: 42 pt, radius 8, the picture or its place in line.
    private func pic(_ url: URL?, mark: String, now playing: Bool) -> some View {
        ZStack {
            FAMColor.surface2
            if let url {
                AsyncImage(url: url) { image in
                    image.resizable().scaledToFill()
                } placeholder: { Color.clear }
            } else {
                Text(mark)
                    .font(FAMFont.mono(playing ? 12 : 11, bold: true))
                    .foregroundStyle(playing ? FAMColor.copper : FAMColor.textMuted)
            }
        }
        .frame(width: 42, height: 42)
        .clipShape(RoundedRectangle(cornerRadius: 8))
        .accessibilityHidden(true)
    }

    private func texts(_ title: String, sub: String, now playing: Bool) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(title)
                .font(FAMFont.body(14, .semibold))
                .foregroundStyle(playing ? FAMColor.copper : FAMColor.text)
                .lineLimit(3)
                .fixedSize(horizontal: false, vertical: true)
            if !sub.isEmpty {
                Text(sub)
                    .font(FAMFont.body(11.5))
                    .foregroundStyle(FAMColor.textMuted)
                    .lineLimit(1)
            }
        }
    }
}

// MARK: - VIBE!

/// VIBE! (`toggleEcho` → `openVibeComposer`): the story editor on the
/// episode playing, holding that episode, so a card that turns underneath
/// does not change what is posted. Its picture is the player's, as a path
/// on the server, else the one `/api/episode/card` gives (`StoryEditor`).
struct VibeComposer: View {
    @EnvironmentObject private var model: AppModel
    @EnvironmentObject private var now: NowPlayingModel
    @EnvironmentObject private var player: StreamPlayer
    /// The snack's View: your story, read again.
    var openMine: (() -> Void)? = nil

    var body: some View {
        StoryEditor(subject: subject, openMine: openMine)
            .environmentObject(model)
    }

    private var subject: StoryEditorSubject {
        let key = now.episode?.key ?? EpisodeKey(query: "", minutes: FAMAPI.browseMinutes)
        let thumb = StoryEditorSubject.thumbPath(now.picture ?? player.picture)
        // The episode heard, by its id (§612).
        return .episode(key, title: now.title, thumb: thumb, thread: now.thread,
                        episode: player.episodeID)
    }
}

// MARK: - Share

/// "Share this FAM" (`openShareModal`, shots 45-48): send it inside FAM to
/// a group or a person - with the id of the episode heard, so they hear
/// that one (§288) - or ANYWHERE ELSE through the server's destinations
/// (`POST /api/share`), with iOS's share sheet for the rest. Opened from a
/// tile's or a story's ⋯ it shares that episode (`openShareModal(ep)`),
/// else the one playing.
struct ShareSheet: View {
    @EnvironmentObject private var model: AppModel
    @EnvironmentObject private var now: NowPlayingModel
    @Environment(\.dismiss) private var dismiss
    @State private var link: SharedLink?
    @State private var problem = ""
    /// The rows' own height, so the card is as tall as they are and
    /// scrolls past 500 pt (one copy of the rows: a picked friend is kept).
    @State private var rowsHeight: CGFloat = 0
    /// The faces picked above, any number: the bottom row is their Share
    /// (`share-pick` C).
    @State private var choice: [SharePick] = []
    @State private var choiceSending = false
    /// What a tile's or a story's ⋯ shares; nil for the episode playing.
    let subject: ShareSubject?

    init(subject: ShareSubject? = nil) {
        self.subject = subject
    }

    /// The episode this sheet shares: the caller's, else the one playing
    /// with the id of the one heard (`X-FAM-Episode`).
    private var current: ShareSubject? {
        if let subject { return subject }
        guard let ep = now.episode else { return nil }
        return ShareSubject(key: ep.key, title: now.title, episode: model.player.episodeID)
    }

    /// The web's centred `.modal-card` ("Share this FAM" over the dim, a
    /// tap on the dim or Cancel closes it), its rows scrolling inside it
    /// once they are taller than the card may be.
    var body: some View {
        ModalCard(close: { dismiss() }) {
            Text("Share this FAM")
                .font(FAMFont.heading(16, .medium))
                .foregroundStyle(FAMColor.text)
                .padding(.bottom, 14)
            ScrollView {
                shareRows
                    .background(GeometryReader { geo in
                        Color.clear
                            .onAppear { rowsHeight = geo.size.height }
                            .onChange(of: geo.size.height) { _, height in rowsHeight = height }
                    })
            }
            .scrollBounceBehavior(.basedOnSize)
            .frame(height: min(max(rowsHeight, 60), 500))
            // One cell: Cancel, or Cancel | Share with @x, crossing over
            // 150 ms; nothing above it moves.
            ZStack {
                ModalButton(label: "Cancel", wide: true) { dismiss() }
                    .opacity(choice.isEmpty ? 1 : 0)
                    .allowsHitTesting(choice.isEmpty)
                    .accessibilityHidden(!choice.isEmpty)
                HStack(spacing: 8) {
                    ModalButton(label: "Cancel") { if !choiceSending { choice = [] } }
                    ModalButton(label: choiceSending ? "Sending\u{2026}" : SharePick.button(choice),
                                primary: true, wide: true, enabled: !choiceSending) { shareChoice() }
                }
                .opacity(choice.isEmpty ? 0 : 1)
                .allowsHitTesting(!choice.isEmpty)
                .accessibilityHidden(choice.isEmpty)
            }
            .animation(Motion.anim(Motion.easeOut(0.15)), value: choice)
            .padding(.top, 16)
        }
        .environmentObject(model.social)
        // The toast over the sheet: a send's refusal in the server's words
        // ("You can message people who follow you back.") would be under it.
        .overlay(alignment: .bottom) {
            ToastView()
                .environmentObject(model.nowPlaying)
                .padding(.bottom, 70)
        }
        .task { await makeLink() }
    }

    private var shareRows: some View {
        VStack(alignment: .leading, spacing: 0) {
            SendInsideFAM(send: { to in await sendInside(to: to) },
                          sent: { dismiss() }, choice: $choice, sending: choiceSending)
            Text("Anywhere else").monoLabel(9.5, tracking: 0.76)
                .padding(.top, 20)
                .padding(.bottom, 4)
            if let link {
                ShareTargetRows(url: link.url, targets: link.targets ?? [:],
                                isPublic: link.public ?? true,
                                card: link.card ?? "",
                                storyImage: link.storyImage ?? "",
                                storySticker: link.storySticker ?? "",
                                preview: link.preview ?? "") { dismiss() }
            } else {
                Text(problem.isEmpty ? "Making a link\u{2026}" : problem)
                    .font(FAMFont.body(12))
                    .foregroundStyle(FAMColor.textMuted)
                    .padding(.vertical, 10)
            }
        }
    }

    /// The bottom row's Share: one message to each face chosen. All sent,
    /// the sheet goes; any refused stay chosen, and the sheet stays.
    private func shareChoice() {
        let picks = choice
        guard !picks.isEmpty, !choiceSending else { return }
        choiceSending = true
        Task {
            let failed = await model.social.sendShares(picks) { await sendInside(to: $0.to) }
            choiceSending = false
            choice = failed
            if failed.isEmpty { dismiss() }
        }
    }

    private func makeLink() async {
        guard let ep = current else {
            problem = "Play something first"
            return
        }
        do {
            link = try await model.api.share(ep.key, title: ep.title, episode: ep.episode)
        } catch {
            // The server's sentence, else the web's (`loadShareTargets`).
            problem = SocialModel.sentence(error, else: "Could not make a share link")
        }
    }

    /// By its question and length, and - for the episode playing - the id
    /// of the one heard.
    /// nil when sent, else why not (`SocialModel.sendShares` says it).
    private func sendInside(to: String) async -> String? {
        guard let ep = current else { return "Play something first" }
        return await model.social.sendShare(to: to, query: ep.key.query,
                                            minutes: ep.key.minutes, title: ep.title,
                                            episode: ep.episode)
    }
}

/// An episode a tile's or a story's ⋯ hands the share sheet.
struct ShareSubject: Identifiable {
    let id = UUID()
    let key: EpisodeKey
    let title: String
    var episode: String = ""
}

struct ActivityView: UIViewControllerRepresentable {
    let items: [Any]
    /// Whether it was sent, where the caller asks (an invite, §1010).
    var finished: ((Bool) -> Void)? = nil
    let done: () -> Void

    func makeUIViewController(context: Context) -> UIActivityViewController {
        let vc = UIActivityViewController(activityItems: items, applicationActivities: nil)
        vc.completionWithItemsHandler = { _, sent, _, _ in
            finished?(sent)
            done()
        }
        return vc
    }

    func updateUIViewController(_ vc: UIActivityViewController, context: Context) {}
}

// MARK: - What's next

/// After an episode (`post-episode-grid`): "What’s next", four tiles - the
/// first Go Deeper's own suggestion, none of them starting by itself
/// (§686) - the search box and "Back to search" / "Back to DailyFAM". The dim fades in over 200 ms
/// (`mo-in`) while the card rises 8 pt out of a 2 pt blur over 280 ms
/// (round three); it closes as every modal does, 150 ms with the card
/// dropping 8 pt. Reduce Motion: there and gone at once.
struct NextUpOverlay: View {
    @EnvironmentObject private var now: NowPlayingModel
    @EnvironmentObject private var model: AppModel
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    let onBack: () -> Void
    @State private var words = ""
    @State private var shown = false
    @FocusState private var typing: Bool

    var body: some View {
        let still = shown || reduceMotion
        ZStack {
            Color(red: 10 / 255, green: 9 / 255, blue: 15 / 255).opacity(0.62).ignoresSafeArea()
                // Tapping out of the card puts it away and leaves the
                // player where it is (11.25 packet #1): with a tile, the
                // search box and Back, the only ways it goes - nothing
                // closes it by itself.
                .contentShape(Rectangle())
                .onTapGesture { now.stopNextUp() }
                .accessibilityHidden(true)
            card
                .opacity(still ? 1 : 0)
                .offset(y: still ? 0 : 8)
                .blur(radius: still ? 0 : 2)
                .dropsOnLeave()
        }
        .transition(.famOverlay(reduceMotion: reduceMotion))
        .onAppear {
            guard !reduceMotion else { shown = true; return }
            // Round three (§640, `nextup` B): one soft 8 pt rise, a 2 pt
            // blur clearing, 280 ms on `--ease-out`.
            withAnimation(Motion.easeOut(Motion.Dur.nextUp)) { shown = true }
        }
        .task {
            await model.surveys.offerEpisode(id: model.player.episodeID, title: now.title,
                                             signedIn: model.listener?.authenticated == true)
        }
        .onDisappear { model.surveys.clearPulse() }
    }

    /// With the episode check open, or the keyboard up for the search box,
    /// the card can outgrow a small phone: it scrolls then, and only then.
    private var card: some View {
        ScrollsWhenTall { cardContent }
        .padding(18)
        .background(FAMColor.surface, in: RoundedRectangle(cornerRadius: 20))
        .overlay(RoundedRectangle(cornerRadius: 20).stroke(FAMColor.borderStrong))
        .shadow(color: .black.opacity(0.35), radius: 20, y: 20)
        .padding(.horizontal, 27)
    }

    private var cardContent: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text("What\u{2019}s next")
                .font(FAMFont.heading(16, .semibold))
                .foregroundStyle(FAMColor.text)
                .padding(.bottom, 3)
            Text("Tap one to keep listening")
                .monoLabel(9, color: FAMColor.textFaint, tracking: 0.63)
                .padding(.bottom, 14)
            // The episode check (`#surveyPulse`): only when the server offers it.
            SurveyPulse(surveys: model.surveys, onTouch: {})
            LazyVGrid(columns: [GridItem(.flexible(), spacing: 9), GridItem(.flexible())], spacing: 9) {
                ForEach(Array(now.nextUp.enumerated()), id: \.element.id) { index, tile in
                    tileView(tile, index: index)
                }
            }
            searchBox.padding(.top, 12)
            Button {
                now.stopNextUp()
                onBack()
            } label: {
                Text(now.episode?.surface == "search" ? "Back to search" : "Back to DailyFAM")
                    .monoLabel(10, color: FAMColor.textMuted, tracking: 0.7)
                    .frame(maxWidth: .infinity)
                    .padding(11)
            }
            .buttonStyle(.press)
            .padding(.top, 14)
        }
    }

    private func tileView(_ tile: NextUpTile, index: Int) -> some View {
        let lead = index == 0 && tile.deeper
        return Button { now.playNextUp(index) } label: {
            VStack(alignment: .leading, spacing: 0) {
                Text(tile.title)
                    .font(FAMFont.heading(12.5, .semibold))
                    .foregroundStyle(FAMColor.text)
                    .lineLimit(3)
                    .multilineTextAlignment(.leading)
                Spacer(minLength: 9)
                if lead {
                    // The player's yellow GO DEEPER pill (the owner's 12.12
                    // note), so the way down reads as the same button.
                    Text("GO DEEPER")
                        .font(FAMFont.body(10.5, .bold))
                        .tracking(0.63)
                        .foregroundStyle(FAMColor.ink)
                        .padding(.horizontal, 14)
                        .padding(.vertical, 6)
                        .background(FAMColor.deeper, in: Capsule())
                } else {
                    Text(tile.sub)
                        .monoLabel(8, color: FAMColor.textFaint, tracking: 0.48)
                        .lineLimit(2)
                        .multilineTextAlignment(.leading)
                }
            }
            .frame(maxWidth: .infinity, minHeight: 82, alignment: .topLeading)
            .padding(.horizontal, 12)
            .padding(.top, 12)
            .padding(.bottom, 13)
            .background(FAMColor.background)
            .clipShape(RoundedRectangle(cornerRadius: 14))
            .overlay(RoundedRectangle(cornerRadius: 14).stroke(lead ? FAMColor.deeper : FAMColor.border))
        }
        .buttonStyle(.press)
    }

    private var searchBox: some View {
        HStack(spacing: 6) {
            TextField("", text: $words, prompt: Text("Search for anything").foregroundColor(FAMColor.textFaint))
                .font(FAMFont.body(16))
                .foregroundStyle(FAMColor.text)
                .focused($typing)
                .submitLabel(.search)
                .onSubmit(search)
                .padding(.vertical, 11)
            Button(action: search) {
                WebIcon(path: Icons.search, size: 15, line: 2.2)
                    .foregroundStyle(FAMColor.copper)
                    .frame(width: 32, height: 32)
            }
            .buttonStyle(.press)
            .accessibilityLabel("Search")
        }
        .padding(.leading, 12)
        .padding(.trailing, 6)
        .background(FAMColor.background, in: RoundedRectangle(cornerRadius: 12))
        .overlay(RoundedRectangle(cornerRadius: 12).stroke(typing ? FAMColor.copper : FAMColor.border))
    }

    private func search() {
        let text = words.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { typing = true; return }
        now.stopNextUp()
        now.followUp(text, minutes: now.episode?.key.minutes ?? FAMAPI.browseMinutes, typed: true)
    }
}


/// "Report a problem" from the player's ⋯ menu (the owner's 11.18 notes,
/// §653). What the listener types goes to /admin's feedback inbox with the
/// episode on the player - the server keeps its title, sources and
/// transcript - and the player's own log: when it connected, when the
/// first audio came and was released, every stall, refill, reconnect and
/// format fallback. That log was kept on the phone and never left it, and
/// it is what tells a sentence the voice said twice from one the phone
/// played twice. The words stay in the box if sending fails.
struct ProblemReportSheet: View {
    @EnvironmentObject private var model: AppModel
    @EnvironmentObject private var now: NowPlayingModel
    @EnvironmentObject private var player: StreamPlayer
    @Environment(\.dismiss) private var dismiss
    @State private var text = ""
    @State private var sending = false
    @State private var problem = ""
    @FocusState private var focused: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            SheetGroupLabel(text: "Report a problem")
            Text("What happened? This episode and the player\u{2019}s log are sent with it.")
                .font(FAMFont.body(13))
                .foregroundStyle(FAMColor.textMuted)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.horizontal, 22)
            TextField("e.g. The first sentence was said twice.", text: $text, axis: .vertical)
                .font(FAMFont.body(14.5))
                .foregroundStyle(FAMColor.text)
                .lineLimit(4...8)
                .focused($focused)
                .padding(12)
                .background(FAMColor.background, in: RoundedRectangle(cornerRadius: 12))
                .overlay(RoundedRectangle(cornerRadius: 12).stroke(FAMColor.border))
                .padding(.horizontal, 18)
            if !problem.isEmpty {
                Text(problem)
                    .font(FAMFont.body(12.5))
                    .foregroundStyle(FAMColor.coral)
                    .padding(.horizontal, 22)
            }
            Button { send() } label: {
                Text(sending ? "Sending\u{2026}" : "Send report")
                    .font(FAMFont.body(13.5, .bold))
                    .foregroundStyle(FAMColor.ink)
                    .frame(maxWidth: .infinity)
                    .padding(12)
                    .background(FAMColor.copper, in: RoundedRectangle(cornerRadius: 14))
            }
            .buttonStyle(.press)
            .disabled(sending)
            .padding(.horizontal, 18)
            SheetCancelButton { dismiss() }
        }
        .padding(.top, 10)
        .padding(.bottom, 12)
        .background(FAMColor.surface)
        .onAppear { focused = true }
    }

    private func send() {
        let words = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !words.isEmpty else {
            problem = "Say what went wrong first."
            return
        }
        guard !sending else { return }
        sending = true
        problem = ""
        let api = model.api
        let episode = now.episode
        let id = player.episodeID
        // The phone's state at the moment of the report, then its log.
        let state = "phase \(player.phase) · at \(Int(player.position))s of \(Int(player.arrived))s arrived"
        let log = ([state] + player.lines).joined(separator: "\n")
        let size = UIScreen.main.bounds.size
        let viewport = "\(Int(size.width))x\(Int(size.height))"
        Task { @MainActor in
            do {
                try await api.reportProblem(words, episode: episode, episodeID: id,
                                            playback: log, viewport: viewport)
                dismiss()
                now.say("Thanks \u{2014} your report is in")
            } catch let error as FAMError {
                if case let .refused(_, message) = error, !message.isEmpty {
                    problem = message
                } else {
                    problem = "The report was not sent. Try again."
                }
            } catch {
                problem = "The report was not sent. Try again."
            }
            sending = false
        }
    }
}

extension String {
    /// A suggestion drawn as a sentence: its first letter capital (the web's
    /// `sentenceStart`). Only the drawing changes; what is sent is as written.
    var sentenceStart: String {
        guard let first = first else { return self }
        return first.uppercased() + dropFirst()
    }
}
