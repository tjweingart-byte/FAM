import SwiftUI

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

    /// The address that failed: another logo in this box is asked afresh.
    @State private var failed = ""

    var body: some View {
        if logo.isEmpty || failed == logo {
            glyph()
        } else if let url = model.api.picture(EpisodeLogo.small(logo)) {
            ZStack {
                Circle().fill(Color(hex: 0xF4EFE4))
                AsyncImage(url: url) { phase in
                    switch phase {
                    case .success(let image):
                        image.resizable().scaledToFit()
                            .frame(width: side * 0.7, height: side * 0.7)
                    case .failure(let error):
                        Color.clear.onAppear { if !EpisodeLogo.cancelled(error) { failed = logo } }
                    default:
                        Color.clear
                    }
                }
            }
            .frame(width: side, height: side)
            .accessibilityHidden(true)
        } else {
            glyph()
        }
    }
}
