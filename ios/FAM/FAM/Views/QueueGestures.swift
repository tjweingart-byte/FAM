import SwiftUI
import UIKit

// The Queue's gestures (PROBLEMS.md §954, the owner's Spotify queue plan of
// 12.17): a queued row swiped left is taken out, an episode row in a list
// swiped right is queued, and a queued row is moved by its handle. One swipe
// primitive (`SwipeRow`) serves both swipes, so the two never drift apart in
// feel. Spotify's mechanics, thresholds and timings; FAM's colours, type and
// icons. Every number below is from the plan's motion spec (§9) unless it
// says otherwise.

// MARK: - One gesture at a time

/// The one row in a list that is swiping or being dragged, so a second
/// touch is ignored until the first ends, and the list does not scroll
/// under a row that is moving (`scrollDisabled(lock.busy)`).
@MainActor
final class RowGestureLock: ObservableObject {
    @Published private(set) var owner: AnyHashable?
    /// When the last swipe let go: the row's own tap, fired by the same
    /// release, is swallowed for a moment (`tapAllowed`).
    private var lastSwipeEnded = Date.distantPast

    var busy: Bool { owner != nil }

    func take(_ id: AnyHashable) -> Bool {
        if let owner, owner != id { return false }
        owner = id
        return true
    }

    func release(_ id: AnyHashable) {
        guard owner == id else { return }
        owner = nil
        lastSwipeEnded = Date()
    }

    /// False while a row is moving and for 0.35 s after a swipe let go: a
    /// swipe that ends over its own row is never also a tap on it.
    var tapAllowed: Bool {
        owner == nil && Date().timeIntervalSince(lastSwipeEnded) > 0.35
    }
}

// MARK: - Haptics (the plan's §10: recommended, a recording cannot show them)

enum QueueHaptics {
    static func light() { UIImpactFeedbackGenerator(style: .light).impactOccurred() }
    static func medium() { UIImpactFeedbackGenerator(style: .medium).impactOccurred() }
    static func tick() { UISelectionFeedbackGenerator().selectionChanged() }
}

// MARK: - The swipe

/// What a swipe does and how it looks.
struct SwipeSpec {
    enum Side {
        /// Swiped right: the panel opens on the left (add to the Queue).
        case leading
        /// Swiped left: the panel opens on the right (take out of the Queue).
        case trailing
    }
    enum Finish {
        /// The row springs back once released (add to the Queue).
        case springBack
        /// The panel fills the row, holds, and the row leaves (remove).
        case expandAndCollapse
    }

    var side: Side
    /// How far the row must travel to count.
    var threshold: CGFloat
    /// The furthest the row goes, however far the finger does (nil: no cap).
    var maxTravel: CGFloat?
    /// A flick faster than this (points a second) counts at any distance.
    var flick: CGFloat?
    var restColor: Color
    var armedColor: Color
    var restIcon: Color
    var armedIcon: Color
    var icon: Path
    var finish: Finish
    /// A light tick as the panel turns to `armedColor` and back.
    var armHaptic: Bool

    /// Swipe right to queue (§7): gray until 105 pt, then FAM's gold (the
    /// GO DEEPER yellow, ink on it) with a tick; it stops at 118 pt.
    static var addToQueue: SwipeSpec {
        SwipeSpec(side: .leading, threshold: 105, maxTravel: 118, flick: nil,
                  restColor: FAMColor.swipeRest, armedColor: FAMColor.deeper,
                  restIcon: FAMColor.text, armedIcon: FAMColor.ink,
                  icon: Icons.addQueue, finish: .springBack, armHaptic: true)
    }

    /// Swipe left to take out (§6): red from the first point, the trash in
    /// near-black, decided on release - 100 pt or a fast flick.
    static var removeFromQueue: SwipeSpec {
        SwipeSpec(side: .trailing, threshold: 100, maxTravel: nil, flick: 800,
                  restColor: FAMColor.destructive, armedColor: FAMColor.destructive,
                  restIcon: FAMColor.ink, armedIcon: FAMColor.ink,
                  icon: Icons.trash, finish: .expandAndCollapse, armHaptic: false)
    }
}

/// A row that slides sideways over a panel behind it (§6, §7, §8). The row
/// follows the finger 1:1; the panel is the row's height, square, as wide as
/// the distance travelled, its icon centred in what shows. Nothing is decided
/// until the finger lifts.
///
/// Gesture rules (§8): a swipe starts only after 12 pt sideways with under
/// 8 pt up or down, so a scroll that started first keeps the touch; once it
/// has started the list stops scrolling (`lock`). A swipe to the right that
/// begins in the screen's first 20 pt is iOS's back swipe. A touch that
/// begins in `reservedTrailing` (the Queue's handle) is never a swipe. Only
/// one row moves at a time.
struct SwipeRow<Content: View>: View {
    let id: AnyHashable
    let spec: SwipeSpec
    @ObservedObject var lock: RowGestureLock
    var enabled: Bool = true
    /// The strip at the row's trailing edge that belongs to something else.
    var reservedTrailing: CGFloat = 0
    /// Called on the release that counts: at once, before any animation.
    let onCommit: () -> Void
    /// `expandAndCollapse` only: the panel has filled the row and held; the
    /// owner may now let the row go (it fades as the rows below close up).
    var onFinished: () -> Void = {}
    let content: () -> Content

    /// Spelled out: the private state below would make the memberwise
    /// initialiser private to this file.
    init(id: AnyHashable, spec: SwipeSpec, lock: RowGestureLock, enabled: Bool = true,
         reservedTrailing: CGFloat = 0, onCommit: @escaping () -> Void,
         onFinished: @escaping () -> Void = {}, @ViewBuilder content: @escaping () -> Content) {
        self.id = id
        self.spec = spec
        self.lock = lock
        self.enabled = enabled
        self.reservedTrailing = reservedTrailing
        self.onCommit = onCommit
        self.onFinished = onFinished
        self.content = content
    }

    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @GestureState private var touching = false
    @State private var offset: CGFloat = 0
    @State private var armed = false
    @State private var phase = Phase.idle
    @State private var width: CGFloat = 0

    private enum Phase { case idle, refused, tracking, settling }

    /// The system back swipe's strip at the screen's left edge.
    static var edgeStrip: CGFloat { 20 }

    var body: some View {
        ZStack(alignment: spec.side == .leading ? .leading : .trailing) {
            panel
            content()
                .offset(x: offset)
        }
        .clipped()
        .background(GeometryReader { g in
            Color.clear
                .onAppear { width = g.size.width }
                .onChange(of: g.size.width) { _, w in width = w }
        })
        .simultaneousGesture(drag)
        .onChange(of: touching) { _, now in
            // A touch the system took away (a sheet, a call) ends no
            // `onEnded`: put the row back as a short swipe would be.
            guard !now else { return }
            DispatchQueue.main.async { if phase == .tracking { cancel() } }
        }
    }

    private var revealed: CGFloat { abs(offset) }

    private var panel: some View {
        let colour = armed ? spec.armedColor : spec.restColor
        return Rectangle()
            .fill(colour)
            .overlay {
                WebIcon(path: spec.icon, size: 24, line: 2)
                    .foregroundStyle(armed ? spec.armedIcon : spec.restIcon)
                    // Centred in what shows, so it drifts as the panel opens.
                    .frame(width: max(revealed, 24))
            }
            .frame(width: revealed)
            .clipped()
            .opacity(revealed > 0.5 ? 1 : 0)
            // Gray to gold in two frames (§7.5), and back.
            .animation(reduceMotion ? nil : .linear(duration: 0.07), value: armed)
            .accessibilityHidden(true)
    }

    private var drag: some Gesture {
        DragGesture(minimumDistance: 12, coordinateSpace: .local)
            .updating($touching) { _, state, _ in state = true }
            .onChanged { v in
                switch phase {
                case .idle: decide(v)
                case .tracking: follow(v.translation.width)
                case .refused, .settling: break
                }
            }
            .onEnded { v in
                switch phase {
                case .tracking: release(v)
                case .refused: phase = .idle
                case .idle, .settling: break
                }
            }
    }

    /// The first sample: sideways enough, the right way, from the right
    /// place, and nobody else moving - or not a swipe at all this touch.
    private func decide(_ v: DragGesture.Value) {
        let dx = v.translation.width, dy = v.translation.height
        // Not decided yet: a touch that has not gone 12 pt sideways (nor
        // 8 pt up or down) waits for the next sample, as the web's
        // `deciding` does. The gesture's first sample comes at 12 pt in any
        // direction, so judging it alone refused nearly every real swipe.
        if abs(dy) < 8 && abs(dx) < 12 { return }
        let rightWay = spec.side == .leading ? dx > 0 : dx < 0
        let fromEdge = spec.side == .leading && v.startLocation.x < Self.edgeStrip
        let fromReserved = reservedTrailing > 0 && width > 0 && v.startLocation.x > width - reservedTrailing
        guard enabled, rightWay, abs(dy) < 8, !fromEdge, !fromReserved, lock.take(id) else {
            phase = .refused
            return
        }
        phase = .tracking
        follow(dx)
    }

    /// 1:1 with the finger, only toward the panel; past the threshold, an
    /// add resists and stops at its cap (§7.6).
    private func follow(_ dx: CGFloat) {
        var d = spec.side == .leading ? max(0, dx) : max(0, -dx)
        if let cap = spec.maxTravel, d > spec.threshold {
            let room = max(cap - spec.threshold, 1)
            let over = d - spec.threshold
            d = min(cap, spec.threshold + room * (1 - 1 / (over / room * 1.6 + 1)))
        }
        offset = spec.side == .leading ? d : -d
        // 8 pt of hysteresis so the colour never flickers at the line.
        let nowArmed = armed ? d >= spec.threshold - 8 : d >= spec.threshold
        if nowArmed != armed {
            armed = nowArmed
            if spec.armHaptic { QueueHaptics.light() }
        }
    }

    private func release(_ v: DragGesture.Value) {
        let travelled = revealed
        let vx = v.velocity.width
        let flicked = spec.flick.map { spec.side == .trailing ? vx < -$0 : vx > $0 } ?? false
        let counts: Bool
        switch spec.finish {
        case .springBack: counts = armed
        case .expandAndCollapse: counts = travelled >= spec.threshold || flicked
        }
        counts ? commit() : cancel()
    }

    /// The spring back (§7.8, §9): about 250 ms with a few points of
    /// overshoot (damping about 0.75); Reduce Motion: a 150 ms linear return.
    private var springBack: Animation {
        reduceMotion ? .linear(duration: 0.15) : .spring(duration: 0.25, bounce: 0.25)
    }

    private func cancel() {
        phase = .settling
        withAnimation(springBack) { offset = 0 } completion: { done() }
    }

    private func commit() {
        phase = .settling
        onCommit()
        switch spec.finish {
        case .springBack:
            // The panel keeps its colour while it closes.
            withAnimation(springBack) { offset = 0 } completion: { done() }
        case .expandAndCollapse:
            QueueHaptics.light()
            if reduceMotion {
                // No expand and hold: the row simply fades out (§9).
                done()
                onFinished()
                return
            }
            // Red fills the row as the row slides off (150 ms), holds 120 ms,
            // then the owner lets it go.
            let full = max(width, revealed)
            withAnimation(Motion.easeOut(0.15)) {
                offset = spec.side == .trailing ? -full : full
            } completion: {
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.12) {
                    done()
                    onFinished()
                }
            }
        }
    }

    private func done() {
        armed = false
        phase = .idle
        lock.release(id)
    }
}

// MARK: - The handle

/// The Queue's drag handle (§3): three square-ended lines, 15 x 9 pt, about
/// 1.7 pt thick with 2 pt between them, in the text colour.
struct QueueHandleGlyph: View {
    var body: some View {
        Canvas { ctx, size in
            let line = size.height * 1.7 / 9
            let gap = (size.height - line * 3) / 2
            for i in 0..<3 {
                let y = CGFloat(i) * (line + gap)
                ctx.fill(Path(CGRect(x: 0, y: y, width: size.width, height: line)), with: .foreground)
            }
        }
        .frame(width: 15, height: 9)
        .accessibilityHidden(true)
    }
}

// MARK: - Scrolling the list under a drag

/// The `UIScrollView` a SwiftUI `ScrollView` is drawn with, so a row dragged
/// near the list's top or bottom edge can scroll it (§5.3): within 60 pt of
/// an edge the list moves, faster the closer the finger is, on a display
/// link that also runs while the finger is down (`.common`).
@MainActor
final class ListScroller: NSObject {
    weak var scrollView: UIScrollView?
    /// Points a second; negative is up.
    private(set) var speed: CGFloat = 0
    /// Told how far the list really moved each frame.
    var moved: ((CGFloat) -> Void)?
    private var link: CADisplayLink?
    private var last: CFTimeInterval = 0

    static let edge: CGFloat = 60
    static let fastest: CGFloat = 900

    /// The list's visible frame in the window.
    var visibleFrame: CGRect? {
        guard let sv = scrollView else { return nil }
        return sv.convert(sv.bounds, to: nil)
    }

    /// Where the finger is (window coordinates) sets the speed.
    func follow(fingerY y: CGFloat) {
        guard let f = visibleFrame else { speed = 0; return }
        if y < f.minY + Self.edge {
            speed = -Self.fastest * min(1, 1 - max(0, y - f.minY) / Self.edge)
        } else if y > f.maxY - Self.edge {
            speed = Self.fastest * min(1, 1 - max(0, f.maxY - y) / Self.edge)
        } else {
            speed = 0
        }
        if speed != 0 && link == nil {
            let l = CADisplayLink(target: self, selector: #selector(step(_:)))
            l.add(to: .main, forMode: .common)
            link = l
            last = 0
        }
    }

    func stop() {
        link?.invalidate()
        link = nil
        speed = 0
        moved = nil
    }

    @objc private func step(_ l: CADisplayLink) {
        let dt = last == 0 ? l.duration : l.timestamp - last
        last = l.timestamp
        guard let sv = scrollView, speed != 0 else { return }
        let top = -sv.adjustedContentInset.top
        let bottom = max(top, sv.contentSize.height - sv.bounds.height + sv.adjustedContentInset.bottom)
        let y = min(bottom, max(top, sv.contentOffset.y + speed * CGFloat(dt)))
        let d = y - sv.contentOffset.y
        guard d != 0 else { return }
        sv.contentOffset.y = y
        moved?(d)
    }
}

/// Put in a `ScrollView`'s content: finds the scroll view it is drawn in.
struct ScrollViewFinder: UIViewRepresentable {
    let scroller: ListScroller

    func makeUIView(context: Context) -> UIView {
        let v = UIView()
        v.isUserInteractionEnabled = false
        return v
    }

    func updateUIView(_ v: UIView, context: Context) {
        let scroller = self.scroller
        DispatchQueue.main.async {
            var s = v.superview
            while let cur = s, !(cur is UIScrollView) { s = cur.superview }
            scroller.scrollView = s as? UIScrollView
        }
    }
}

/// Each queued row's measured height (rows are one or two lines, so a
/// neighbour moves by the dragged row's real height, never a constant).
struct QueueRowHeights: PreferenceKey {
    static var defaultValue: [UUID: CGFloat] = [:]
    static func reduce(value: inout [UUID: CGFloat], nextValue: () -> [UUID: CGFloat]) {
        value.merge(nextValue(), uniquingKeysWith: { $1 })
    }
}

/// The Queue's one-time hint (§11): shown under "Next in queue" while two or
/// more are queued, until the first reorder or swipe-out, or three openings.
enum QueueHint {
    static let doneKey = "fam.queueHint.done"
    static let opensKey = "fam.queueHint.opens"
    static let text = "Drag \u{2261} to reorder \u{00B7} Swipe left to remove"

    static var due: Bool {
        let d = UserDefaults.standard
        return !d.bool(forKey: doneKey) && d.integer(forKey: opensKey) < 3
    }

    static func opened() {
        let d = UserDefaults.standard
        d.set(d.integer(forKey: opensKey) + 1, forKey: opensKey)
    }

    static func done() { UserDefaults.standard.set(true, forKey: doneKey) }
}

/// Says a result to VoiceOver ("Moved to position 2 of 6").
func voiceOverSays(_ text: String) {
    UIAccessibility.post(notification: .announcement, argument: text)
}

// MARK: - Swipe right to queue, on a list's episode row (§7)

extension View {
    /// An episode row in a vertical list that queues its episode when swiped
    /// right past 105 pt (§954's Feature C). Never on a card in a sideways
    /// shelf: a sideways swipe there scrolls the shelf. `ground` is the
    /// list's own colour, laid under the row so the panel shows only where
    /// the row has moved off. VoiceOver: "Add to queue".
    func swipeToQueue(id: AnyHashable, lock: RowGestureLock, ground: Color,
                      queue: @escaping () -> Void) -> some View {
        SwipeRow(id: id, spec: .addToQueue, lock: lock, onCommit: queue) {
            self.background(ground)
        }
        .accessibilityAction(named: "Add to queue", queue)
    }
}
