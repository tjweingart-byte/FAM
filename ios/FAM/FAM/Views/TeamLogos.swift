import CryptoKit
import SwiftUI
import UIKit

/// **Team logos** (TEAM_LOGOS.md steps 4-5, PROBLEMS.md §822-§823, ported
/// for build 20): what `logos` carries on a tile or `/api/episode/card` -
/// at most two, the server's decision - drawn as discs laid over a picture,
/// never painted into it and never a picture or a tile of their own (the
/// owner, 12.9: "The logos shouldn't populate the rails or replace the
/// episode thumbnails"). Each crest whole on a soft light disc with a dark
/// ring, so it reads on a light picture as on a dark one; two overlap a
/// little, away first (`.tl-disc`). Asked at the small size
/// (`teamLogoSrc`). A file that fails hides the whole row: a game is a pair
/// or nothing (`teamLogoFailed`).
struct TeamLogoRow: View {
    @EnvironmentObject private var model: AppModel
    let logos: [EpisodeLogo]
    /// The disc's side (`--tl-side`): 46 on the player, 28 on a tile, 17 on
    /// the mini player, 16 in a small square picture's corner.
    var side: CGFloat = 28
    /// The dark ring's width: 1.5, or 1 on the small ones.
    var ring: CGFloat = 1.5
    /// The light disc's drop shadow, off on the small ones (`box-shadow`).
    var shadow = true

    /// The files that failed, by address: a new list (the next episode,
    /// or the card's answer after the tile's) is drawn afresh, never hidden
    /// for an earlier list's failure.
    @State private var failed: Set<String> = []

    private var shown: [EpisodeLogo] { EpisodeLogo.list(logos) }

    var body: some View {
        if !shown.isEmpty && !shown.contains(where: { failed.contains($0.url) }) {
            HStack(spacing: -side * 0.22) {
                ForEach(Array(shown.enumerated()), id: \.offset) { _, logo in
                    disc(logo)
                }
            }
            .allowsHitTesting(false)
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(EpisodeLogo.label(shown))
            .accessibilityAddTraits(.isImage)
            .id(shown.map(\.url).joined(separator: "|"))
        }
    }

    private func disc(_ logo: EpisodeLogo) -> some View {
        ZStack {
            Circle().fill(Color(hex: 0xF4EFE4))
            if let url = model.api.picture(EpisodeLogo.small(logo.url)) {
                AsyncImage(url: url) { phase in
                    switch phase {
                    case .success(let image):
                        image.resizable().scaledToFit()
                            .frame(width: side * 0.74, height: side * 0.74)
                    case .failure(let error):
                        // A load cancelled by scrolling away is not a
                        // missing file (`onerror` never fires for it).
                        Color.clear.onAppear { if !EpisodeLogo.cancelled(error) { failed.insert(logo.url) } }
                    default:
                        Color.clear
                    }
                }
            }
        }
        .frame(width: side, height: side)
        .overlay(Circle().stroke(Color(red: 20 / 255, green: 18 / 255, blue: 28 / 255).opacity(0.85),
                                 lineWidth: ring))
        .shadow(color: .black.opacity(shadow ? 0.35 : 0), radius: shadow ? 3 : 0, y: shadow ? 1 : 0)
    }
}

/// The picker's icon box with a team's logo (`icoHTML`, §822): the logo on
/// a light disc, and the subject's drawing back if the file fails.
struct TeamLogoIcon<Glyph: View>: View {
    @EnvironmentObject private var model: AppModel
    let logo: String
    let side: CGFloat
    /// The box as it is drawn without a logo, the fallback.
    @ViewBuilder let glyph: () -> Glyph

    /// §919: the glyph is drawn until the logo is in hand, from the logo
    /// cache, so a row is never an empty disc - not on a slow connection,
    /// not while a cancelled load waits, not offline. It was a blank cream
    /// disc while `AsyncImage` loaded, and stayed blank when a list redraw
    /// cancelled the load (the three empty circles in the owner's packet).
    var body: some View {
        if let url = model.api.picture(EpisodeLogo.small(logo)), !logo.isEmpty {
            CachedLogo(url: url, side: side) { glyph() }
        } else {
            glyph()
        }
    }
}

/// **Logos load once and stay** (§919, PLAN 3.5): every team logo the
/// picker draws goes through here. A file is fetched once - concurrent asks
/// share one fetch, and a view that scrolls away never cancels it - kept in
/// memory and in the app's Caches folder across launches, so a second open
/// draws from disk with no request. `prefetch` warms a whole list (every
/// school, when the follow tree arrives) rather than row by row.
@MainActor
final class LogoStore {
    static let shared = LogoStore()

    private var memory: [URL: UIImage] = [:]
    private var inFlight: [URL: Task<UIImage?, Never>] = [:]
    private var refused: Set<URL> = []
    private let folder: URL? = {
        guard let caches = FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask).first else { return nil }
        let dir = caches.appendingPathComponent("team-logos", isDirectory: true)
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        return dir
    }()

    private func file(_ url: URL) -> URL? {
        let digest = SHA256.hash(data: Data(url.absoluteString.utf8)).map { String(format: "%02x", $0) }.joined()
        return folder?.appendingPathComponent(digest + ".png")
    }

    /// The image already in hand, from memory or disk; never the network.
    func cached(_ url: URL) -> UIImage? {
        if let hit = memory[url] { return hit }
        guard let path = file(url), let data = try? Data(contentsOf: path), let image = UIImage(data: data) else { return nil }
        memory[url] = image
        return image
    }

    /// The image, fetched once if it is not in hand. nil when the file is
    /// refused (a 404): the caller keeps its initials or drawing.
    func load(_ url: URL) async -> UIImage? {
        if let hit = cached(url) { return hit }
        if refused.contains(url) { return nil }
        if let running = inFlight[url] { return await running.value }
        let task = Task<UIImage?, Never> { [weak self] in
            for attempt in 0..<2 {
                if attempt > 0 { try? await Task.sleep(nanoseconds: 800_000_000) }
                guard let got = try? await URLSession.shared.data(from: url) else { continue }
                let (data, response) = got
                let code = (response as? HTTPURLResponse)?.statusCode ?? 200
                if code == 404 || code == 410 { self?.refused.insert(url); return nil }
                guard (200..<300).contains(code), let image = UIImage(data: data) else { continue }
                if let path = self?.file(url) { try? data.write(to: path, options: .atomic) }
                return image
            }
            return nil
        }
        inFlight[url] = task
        let image = await task.value
        inFlight[url] = nil
        if let image { memory[url] = image }
        return image
    }

    /// Warm a list, six at a time, in the background.
    func prefetch(_ urls: [URL]) {
        let wanted = urls.filter { memory[$0] == nil && inFlight[$0] == nil && !refused.contains($0) }
        guard !wanted.isEmpty else { return }
        Task(priority: .utility) {
            var index = 0
            while index < wanted.count {
                let batch = wanted[index..<min(index + 6, wanted.count)]
                await withTaskGroup(of: Void.self) { group in
                    for url in batch { group.addTask { _ = await self.load(url) } }
                }
                index += 6
            }
        }
    }
}

/// A logo from `LogoStore` on its light disc, `fallback` under it until
/// (and unless) it arrives. A fixed box: nothing moves when it lands.
struct CachedLogo<Fallback: View>: View {
    let url: URL
    let side: CGFloat
    @ViewBuilder let fallback: () -> Fallback
    @State private var image: UIImage?

    var body: some View {
        ZStack {
            if let image {
                Circle().fill(Color(hex: 0xF4EFE4))
                Image(uiImage: image).resizable().scaledToFit()
                    .frame(width: side * 0.7, height: side * 0.7)
                    .transition(.opacity)
            } else {
                fallback()
            }
        }
        .frame(width: side, height: side)
        .accessibilityHidden(true)
        .task(id: url) {
            if let hit = LogoStore.shared.cached(url) { image = hit; return }
            let got = await LogoStore.shared.load(url)
            withAnimation(.easeOut(duration: 0.12)) { image = got }
        }
    }
}

/// A school's circle on College Sports (§919): its initials on the light
/// disc always, its logo over them once in hand. Never an empty circle.
struct SchoolLogo: View {
    @EnvironmentObject private var model: AppModel
    let school: CollegeSchool?
    var side: CGFloat = 34

    var body: some View {
        let initials = ZStack {
            Circle().fill(Color(hex: 0xF4EFE4))
            Text(school?.initials ?? "")
                .font(FAMFont.mono(side * 0.3, bold: true))
                .foregroundStyle(Color(hex: 0x2F2C3A))
                .minimumScaleFactor(0.6)
                .lineLimit(1)
                .padding(side * 0.12)
        }
        .frame(width: side, height: side)
        if let logo = school?.logo, !logo.isEmpty, let url = model.api.picture(EpisodeLogo.small(logo)) {
            CachedLogo(url: url, side: side) { initials }
        } else {
            initials.accessibilityHidden(true)
        }
    }
}
