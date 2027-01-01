import os
import SwiftUI
import UIKit

// MARK: - A face travels to its profile (§1037, the owner's option A)
//
// Tap a face and that same picture lifts off its row, glides and grows into
// its place at the top of the profile, which fades in behind it with its
// parts rising one after another; Back sends the same picture home. The
// web's `faceFrom` / `faceHome` / `faceRise` in `Motion`.
//
// The change is made first, as every movement here is (`motion`): the
// profile is opened, or closed, at once and with no movement of its own,
// and what is seen moving is drawn in a window over the app that takes no
// touches - a still copy of the page being left, fading, and the picture.
// So it works alike over a cover and on a navigation stack, and the page is
// live from its first frame. Reduce Motion: none of it.

// MARK: The pictures

/// Every face's picture, once loaded, kept in memory: a face drawn again -
/// on the profile it opens, above all - has its picture on its first frame
/// rather than initials while `AsyncImage` asks for it a second time. A new
/// photo has a new address, so nothing here goes stale.
enum FacePictures {
    private static let kept: NSCache<NSURL, UIImage> = {
        let cache = NSCache<NSURL, UIImage>()
        cache.countLimit = 300
        return cache
    }()

    static func held(_ url: URL?) -> UIImage? {
        guard let url else { return nil }
        return kept.object(forKey: url as NSURL)
    }

    static func load(_ url: URL) async -> UIImage? {
        if let hit = held(url) { return hit }
        guard let (data, _) = try? await URLSession.shared.data(from: url),
              let raw = UIImage(data: data) else { return nil }
        let image = await raw.byPreparingForDisplay() ?? raw
        kept.setObject(image, forKey: url as NSURL)
        return image
    }
}

/// A face as it is drawn everywhere: initials on their colour, the picture
/// over them. Needs nothing from the environment, so the copy in flight is
/// drawn by it too.
struct FaceDrawing: View {
    let name: String
    let handle: String
    let url: URL?
    let size: CGFloat
    var initialsSize: CGFloat? = nil
    @State private var landed: UIImage?

    init(name: String, handle: String, url: URL?, size: CGFloat, initialsSize: CGFloat? = nil) {
        self.name = name
        self.handle = handle
        self.url = url
        self.size = size
        self.initialsSize = initialsSize
    }

    var body: some View {
        let key = handle.isEmpty ? name : handle
        let source = name.isEmpty ? (handle.isEmpty ? "?" : handle) : name
        let letters = PersonFace.initials(source)
        let picture: UIImage? = url == nil ? nil : (FacePictures.held(url) ?? landed)
        ZStack {
            Circle().fill(PersonFace.hue(key))
            Text(letters.isEmpty ? "?" : letters)
                .font(FAMFont.body(initialsSize ?? size * 0.4, .bold))
                .foregroundStyle(FAMColor.ink)
                .lineLimit(1)
                .minimumScaleFactor(0.5)
            if let picture {
                // Held to the circle's size before it is clipped: a photo
                // scaled to fill is larger than its frame, and unclipped it
                // spilled out of the friends pill.
                Image(uiImage: picture).resizable().scaledToFill()
                    .frame(width: size, height: size)
            }
        }
        .frame(width: size, height: size)
        .clipShape(Circle())
        .task(id: url) {
            // The last person's picture is never left on this one.
            landed = nil
            guard let url else { return }
            landed = await FacePictures.load(url)
        }
    }
}

// MARK: Where a face is

/// One face inside something pressable: whose it is and where, in the
/// window. Hidden while its picture is on its way home to it.
final class FaceSpot: ObservableObject {
    @Published var away = false
    /// Drawn now. A row taken away while a profile was open is not, and one
    /// a stack had covered is again once it is uncovered.
    var present = false
    var handle = ""
    var size: CGFloat = 0
    var frame: CGRect = .zero
}

/// Reports a face to the button it is drawn in (`PressSlot`), so a press on
/// the button knows which picture may travel. Nothing outside a button.
struct FaceSpotReader: ViewModifier {
    let handle: String
    let size: CGFloat
    @Environment(\.pressSlot) private var slot
    @StateObject private var spot = FaceSpot()

    @ViewBuilder
    func body(content: Content) -> some View {
        // The small faces on tiles and rows open nobody's profile: not
        // measured, so a scroll past them costs nothing.
        if let slot, !handle.isEmpty, size >= 30 {
            content
                .opacity(spot.away ? 0 : 1)
                .background(GeometryReader { geo in
                    let frame = geo.frame(in: .global)
                    Color.clear
                        .onAppear { note(frame, in: slot) }
                        .onChange(of: frame) { _, now in note(now, in: slot) }
                        .onChange(of: handle) { _, _ in note(frame, in: slot) }
                })
                .onDisappear {
                    spot.present = false
                    slot.faces[ObjectIdentifier(spot)] = nil
                }
        } else {
            content
        }
    }

    @MainActor private func note(_ frame: CGRect, in slot: PressSlot) {
        FaceFlight.shared.know(slot)
        spot.present = true
        spot.handle = handle
        spot.size = size
        spot.frame = frame
        slot.faces[ObjectIdentifier(spot)] = spot
    }
}

// MARK: The flight

@MainActor
final class FaceFlight {
    static let shared = FaceFlight()

    /// A profile's picture (`.yf-hero .yf-photo`).
    static let side: CGFloat = 92

    /// What was last pressed: the faces in it, and the button round them.
    private var press: (faces: [FaceSpot], button: CGRect, at: Date)?
    /// Where a finger last came down, in the window, told by the window
    /// itself (`KeyboardDismisser`). A quick tap in a row that scrolls runs
    /// the button's action before SwiftUI has redrawn it pressed, so
    /// `press` was still empty and nothing ever flew (§1053).
    private var touch: (at: CGPoint, when: Date)?
    /// Every button with a face in it, for the touch to be looked up in.
    private let slots = NSHashTable<PressSlot>.weakObjects()
    /// Where each open profile came from, by `PersonOpen.flight`.
    private var legs: [Int: (spot: FaceSpot, rest: CGRect)] = [:]
    private var last = 0
    private var flying: Flying?

    /// One flight: the window it is drawn in, the page fading away under
    /// the picture, and the picture.
    private final class Flying {
        let id: Int
        let handle: String
        let opening: Bool
        let window: UIWindow
        let page: UIView
        let face: UIView
        let start: CGRect
        let alpha: Float
        var moving = false
        var landed: (() -> Void)?
        weak var spot: FaceSpot?

        init(id: Int, handle: String, opening: Bool, window: UIWindow, page: UIView, face: UIView, start: CGRect, alpha: Float) {
            self.id = id
            self.handle = handle
            self.opening = opening
            self.window = window
            self.page = page
            self.face = face
            self.start = start
            self.alpha = alpha
        }
    }

    func pressed(_ slot: PressSlot) {
        know(slot)
        press = (Array(slot.faces.values), slot.frame, Date())
    }

    func touched(_ at: CGPoint) { touch = (at, Date()) }

    func know(_ slot: PressSlot) { slots.add(slot) }

    /// The press was on something that has gone since (a sheet, a story):
    /// nothing may fly from it.
    func forget() {
        press = nil
        touch = nil
    }

    /// Their face in the button pressed just now, and that button: what the
    /// button said of itself, else the one the finger came down on.
    private func pressedFace(of handle: String) -> (spot: FaceSpot, button: CGRect)? {
        func theirs(_ faces: [FaceSpot]) -> FaceSpot? {
            faces.first { Self.same($0.handle, handle) && $0.frame.width > 4 && $0.size > 4 }
        }
        if let press, Date().timeIntervalSince(press.at) < 1.5, let spot = theirs(press.faces) {
            return (spot, press.button)
        }
        guard let touch, Date().timeIntervalSince(touch.when) < 1.5 else { return nil }
        // The smallest button there: a row may hold another.
        let under = slots.allObjects
            .filter { $0.frame.insetBy(dx: -4, dy: -4).contains(touch.at) }
            .sorted { $0.frame.width * $0.frame.height < $1.frame.width * $1.frame.height }
        for slot in under {
            if let spot = theirs(slot.faces.values.filter(\.present)) { return (spot, slot.frame) }
        }
        return nil
    }

    /// What a flight did, for the simulator's walk to hold it to
    /// (`Demo/film_home.py`). Nothing in the app that ships.
    private static func said(_ words: String) {
        #if DEBUG
        Logger(subsystem: "net.familiarize.fam", category: "face").notice("face flight: \(words, privacy: .public)")
        #endif
    }

    // MARK: Out

    /// Whether this profile's picture travels to it: their face is in the
    /// button pressed just now. Puts the still copy up; the caller opens
    /// the profile at once, without a movement, and the profile says where
    /// its picture is (`arrive`). 0: opened as any other screen.
    func leave(for person: PersonOpen, picture url: URL?) -> Int {
        let found = pressedFace(of: person.handle)
        Self.said("open, from \(press == nil ? "the touch" : "the press"), face \(found == nil ? "not found" : "found")")
        forget()
        guard !Motion.reduced, let spot = found?.spot, let button = found?.button,
              let window = Self.appWindow,
              window.bounds.contains(CGPoint(x: spot.frame.midX, y: spot.frame.midY)),
              let still = window.snapshotView(afterScreenUpdates: false) else {
            Self.said("none: reduced \(Motion.reduced), window \(Self.appWindow != nil)")
            return 0
        }
        let mid = turn(for: person.handle)
        last += 1
        let id = last
        // Its place at rest: the press had squeezed the button about its
        // middle.
        let squeeze = spot.frame.width / spot.size
        let c = CGPoint(x: button.midX, y: button.midY)
        let x = c.x + (spot.frame.midX - c.x) / squeeze
        let y = c.y + (spot.frame.midY - c.y) / squeeze
        let rest = CGRect(x: x - spot.size / 2, y: y - spot.size / 2, width: spot.size, height: spot.size)
        // Profiles left some other way (a swipe) leave their leg behind.
        legs = legs.filter { $0.key > id - 20 }
        legs[id] = (spot, rest)
        let raised = raise(id: id, opening: true, still: still, over: window, hole: spot.frame,
                      colour: Self.resolved(FAMColor.background),
                      face: FaceDrawing(name: person.name, handle: person.handle, url: url,
                                        size: Self.side, initialsSize: 28),
                      start: mid?.frame ?? spot.frame, alpha: mid.map { 1 - $0.alpha } ?? 1)
        guard let f = raised else {
            legs[id] = nil
            return 0
        }
        flying = f
        // A profile that never says where its picture is (it could not be
        // drawn) is not left under a still copy.
        Task { @MainActor [weak self] in
            try? await Task.sleep(nanoseconds: 500_000_000)
            if !f.moving { self?.finish(f) }
        }
        return id
    }

    /// The profile is on screen: the picture goes to `home`, `begin` lets
    /// its parts rise, and `landed` shows its own picture under the copy.
    func arrive(_ id: Int, home: @escaping () -> CGRect,
                begin: @escaping () -> Void, landed: @escaping () -> Void) {
        guard let f = flying, f.id == id, f.opening, !f.moving else {
            begin()
            landed()
            return
        }
        f.landed = landed
        // Once its place holds still from one frame to the next: a page just
        // put up may take its safe area a frame later.
        Task { @MainActor [weak self] in
            var to = home()
            for _ in 0..<4 {
                try? await Task.sleep(nanoseconds: Self.oneFrame)
                let now = home()
                if now == to { break }
                to = now
            }
            guard let self, self.flying === f, !f.moving else {
                begin()
                landed()
                return
            }
            guard to.width > 4 else {
                begin()
                self.finish(f)
                return
            }
            // Always in the middle, whatever a stack is doing underneath.
            to.origin.x = f.window.bounds.midX - to.width / 2
            begin()
            self.fly(f, to: to, for: Motion.Dur.face, fading: Motion.Dur.facePage)
        }
    }

    // MARK: Home

    /// Back from a profile a face opened: `close` closes it at once and the
    /// picture flies to its slot. False when it did not come from a face,
    /// and Back is any other screen's.
    func home(_ id: Int, from photo: CGRect, name: String, handle: String, picture url: URL?,
              close: () -> Void) -> Bool {
        guard !Motion.reduced, let leg = legs[id], photo.width > 4,
              let window = Self.appWindow,
              let still = window.snapshotView(afterScreenUpdates: false) else { return false }
        legs[id] = nil
        let mid = turn(for: handle)
        // Scrolled past, it comes back in over the top edge.
        let start = CGRect(x: photo.minX, y: max(photo.minY, -photo.height), width: photo.width, height: photo.height)
        // What is under the picture on the page: the wash, 15 % of its way
        // down to the page's own colour.
        let under = Self.mix(Self.resolved(FAMColor.wash), Self.resolved(FAMColor.background), 0.15)
        guard let f = raise(id: id, opening: false, still: still, over: window, hole: photo, colour: under,
                            face: FaceDrawing(name: name, handle: handle, url: url,
                                              size: Self.side, initialsSize: 28),
                            start: mid?.frame ?? start, alpha: mid.map { 1 - $0.alpha } ?? 1) else { return false }
        flying = f
        close()
        let rest = leg.rest, spot = leg.spot
        Task { @MainActor [weak self] in
            // Where their face is now the page is closed: nearly always where
            // it was, on the first look. A row that has moved is given a few
            // frames to be laid out again.
            var slot: CGRect?
            for _ in 0..<5 {
                try? await Task.sleep(nanoseconds: Self.oneFrame)
                let theirs = spot.present && Self.same(spot.handle, handle)
                slot = theirs ? spot.frame : nil
                if let now = slot, abs(now.midX - rest.midX) < 2, abs(now.midY - rest.midY) < 2 {
                    slot = rest
                    break
                }
            }
            guard let self, self.flying === f else { return }
            if let slot, slot.width > 4, f.window.bounds.contains(CGPoint(x: slot.midX, y: slot.midY)) {
                f.spot = spot
                spot.away = true
                self.fly(f, to: slot, for: Motion.Dur.faceBack, fading: Motion.Dur.facePageBack)
            } else {
                self.fade(f, for: Motion.Dur.facePageBack)
            }
        }
        return true
    }

    /// One frame at 60 a second.
    private static let oneFrame: UInt64 = 17_000_000

    /// Their face is not there any more (unfriended from the profile, a row
    /// drawn in another order): the page fades and the picture with it.
    private func fade(_ f: Flying, for time: Double) {
        f.moving = true
        UIView.animate(withDuration: time, delay: 0, options: [.curveEaseOut], animations: {
            f.page.alpha = 0
            f.face.alpha = 0
        }, completion: { [weak self] _ in self?.finish(f) })
    }

    // MARK: Drawing it

    private func raise(id: Int, opening: Bool, still: UIView, over window: UIWindow, hole: CGRect, colour: UIColor,
                       face drawing: FaceDrawing, start: CGRect, alpha: Float) -> Flying? {
        guard let scene = window.windowScene else { return nil }
        // Drawn outside the app's own views, so it is told the text size:
        // initials are the same size in flight as on the page.
        let text = DynamicTypeSize(window.traitCollection.preferredContentSizeCategory) ?? .large
        let renderer = ImageRenderer(content: drawing.environment(\.dynamicTypeSize, text))
        renderer.scale = window.screen.scale
        guard let image = renderer.uiImage else { return nil }

        let over = UIWindow(windowScene: scene)
        over.frame = window.frame
        over.windowLevel = window.windowLevel + 1
        over.backgroundColor = .clear
        over.isUserInteractionEnabled = false
        over.accessibilityElementsHidden = true
        // The status bar is drawn for the window on top: the same as under.
        over.overrideUserInterfaceStyle = window.traitCollection.userInterfaceStyle
        let root = UIViewController()
        root.view.backgroundColor = .clear
        root.view.isUserInteractionEnabled = false
        over.rootViewController = root

        let page = UIView(frame: over.bounds)
        still.frame = page.bounds
        page.addSubview(still)
        // The picture has left the page: its place there is empty.
        let gone = UIView(frame: hole.insetBy(dx: -0.5, dy: -0.5))
        gone.backgroundColor = colour
        gone.layer.cornerRadius = gone.bounds.width / 2
        page.addSubview(gone)
        page.layer.opacity = alpha
        root.view.addSubview(page)

        let box = CGRect(x: 0, y: 0, width: Self.side, height: Self.side)
        let face = UIView(frame: box)
        let picture = UIImageView(image: image)
        picture.frame = box
        picture.layer.cornerRadius = Self.side / 2
        picture.clipsToBounds = true
        face.addSubview(picture)
        face.layer.shadowPath = UIBezierPath(ovalIn: box).cgPath
        face.layer.shadowColor = UIColor.black.cgColor
        face.layer.shadowOffset = CGSize(width: 0, height: 14)
        face.layer.shadowRadius = 15
        face.layer.shadowOpacity = 0
        face.center = CGPoint(x: start.midX, y: start.midY)
        let s = start.width / Self.side
        face.transform = CGAffineTransform(scaleX: s, y: s)
        root.view.addSubview(face)

        over.isHidden = false
        return Flying(id: id, handle: drawing.handle, opening: opening, window: over, page: page, face: face, start: start, alpha: alpha)
    }

    /// Along a path that dips 14 pt and lifts 10 % off the page at its
    /// middle, over a shadow, on `--ease-out`.
    private func fly(_ f: Flying, to end: CGRect, for time: Double, fading: Double) {
        f.moving = true
        let a = f.start, steps = 16
        var places: [NSValue] = [], sizes: [NSNumber] = [], shades: [NSNumber] = [], times: [NSNumber] = []
        for i in 0...steps {
            let p = CGFloat(i) / CGFloat(steps)
            let up: CGFloat = i == steps ? 0 : sin(p * .pi)
            let w = a.width + (end.width - a.width) * p
            places.append(NSValue(cgPoint: CGPoint(x: a.midX + (end.midX - a.midX) * p,
                                                   y: a.midY + (end.midY - a.midY) * p + 14 * up)))
            sizes.append(NSNumber(value: Double(w / Self.side * (1 + 0.1 * up))))
            shades.append(NSNumber(value: Double(0.45 * up)))
            times.append(NSNumber(value: Double(p)))
        }
        let curve = CAMediaTimingFunction(controlPoints: 0.32, 0.72, 0, 1)
        func along(_ key: String, _ values: [Any]) {
            let move = CAKeyframeAnimation(keyPath: key)
            move.values = values
            move.keyTimes = times
            move.duration = time
            move.timingFunction = curve
            f.face.layer.add(move, forKey: key)
        }
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        f.face.center = CGPoint(x: end.midX, y: end.midY)
        let s = end.width / Self.side
        f.face.transform = CGAffineTransform(scaleX: s, y: s)
        along("position", places)
        along("transform.scale", sizes)
        along("shadowOpacity", shades)
        let fade = CABasicAnimation(keyPath: "opacity")
        fade.fromValue = f.alpha
        fade.toValue = 0
        fade.duration = fading
        fade.timingFunction = curve
        f.page.layer.opacity = 0
        f.page.layer.add(fade, forKey: "opacity")
        CATransaction.commit()
        Task { @MainActor [weak self] in
            try? await Task.sleep(nanoseconds: UInt64(time * 1_000_000_000))
            guard let self, self.flying === f else { return }
            // The real picture is there, under the copy, before it goes.
            Self.said(f.opening ? "landed on the profile" : "landed at home")
            f.spot?.away = false
            f.landed?()
            f.landed = nil
            try? await Task.sleep(nanoseconds: 50_000_000)
            self.finish(f)
        }
    }

    /// A flight turned back, or begun again, half way: the next goes on
    /// from where the picture is - that person's. Someone else's, tapped
    /// meanwhile, ends this one and starts from its own place.
    private func turn(for handle: String) -> (frame: CGRect, alpha: Float)? {
        guard let f = flying else { return nil }
        let face = f.face.layer.presentation() ?? f.face.layer
        let page = f.page.layer.presentation() ?? f.page.layer
        let now = (frame: face.frame, alpha: page.opacity)
        finish(f)
        return Self.same(f.handle, handle) ? now : nil
    }

    private func finish(_ f: Flying) {
        f.spot?.away = false
        f.landed?()
        f.landed = nil
        f.window.isHidden = true
        f.window.rootViewController = nil
        if flying === f { flying = nil }
    }

    // MARK: Helpers

    private static func same(_ a: String, _ b: String) -> Bool {
        func plain(_ s: String) -> String { (s.hasPrefix("@") ? String(s.dropFirst()) : s).lowercased() }
        return !b.isEmpty && plain(a) == plain(b)
    }

    private static var appWindow: UIWindow? {
        let scenes = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }
        return scenes.flatMap(\.windows).first { $0.isKeyWindow }
    }

    /// A colour in the theme this device chose, not the window's.
    private static func resolved(_ colour: Color) -> UIColor {
        let stored = UserDefaults.standard.string(forKey: FAMTheme.key) ?? FAMTheme.standard
        let style: UIUserInterfaceStyle = FAMTheme.isDark(stored) ? .dark : .light
        return UIColor(colour).resolvedColor(with: UITraitCollection(userInterfaceStyle: style))
    }

    private static func mix(_ a: UIColor, _ b: UIColor, _ t: CGFloat) -> UIColor {
        var r0: CGFloat = 0, g0: CGFloat = 0, b0: CGFloat = 0, a0: CGFloat = 0
        var r1: CGFloat = 0, g1: CGFloat = 0, b1: CGFloat = 0, a1: CGFloat = 0
        a.getRed(&r0, green: &g0, blue: &b0, alpha: &a0)
        b.getRed(&r1, green: &g1, blue: &b1, alpha: &a1)
        return UIColor(red: r0 + (r1 - r0) * t, green: g0 + (g1 - g0) * t, blue: b0 + (b1 - b0) * t, alpha: 1)
    }
}

/// The profile's parts rise into place one after another behind the
/// picture (`faceRise`): name and place, the numbers, the buttons, their
/// interests, then everything under them - each 14 pt over 220 ms, 35 ms
/// apart from 70 ms.
struct FaceRise: ViewModifier {
    let step: Int
    let risen: Bool

    func body(content: Content) -> some View {
        content
            .opacity(risen ? 1 : 0)
            .offset(y: risen ? 0 : 14)
            .animation(Motion.anim(Motion.easeOut(Motion.Dur.facePart)
                .delay(Motion.Dur.facePartAt + Motion.Dur.faceStagger * Double(step))), value: risen)
    }
}
