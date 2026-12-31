import SwiftUI
import UIKit

// The recording's own way in (§1010, `.github/workflows/ios-recording.yml`):
// the app's sources with `InviteSender` opened on a bare page and a server
// that answers after 300 ms. Never part of the app: `project.yml` builds
// FAM/ alone, and only `demo.yml` adds this folder.
@main
struct InviteDemo: App {
    init() { Stills.write() }

    var body: some Scene {
        WindowGroup { DemoPage().environment(\.colorScheme, .dark) }
    }
}

private struct DemoPage: View {
    @State private var open = false
    @State private var steps: [String] = []

    var body: some View {
        ZStack {
            FAMColor.background.ignoresSafeArea()
            VStack(spacing: 24) {
                Wordmark(size: 34)
                Button("Invite new users +") {
                    var still = Transaction()
                    still.disablesAnimations = true
                    withTransaction(still) { open = true }
                }
                .buttonStyle(EntryButtonStyle(primary: true))
                .padding(.horizontal, 40)
                // What was stamped, for the test to read.
                Text(steps.joined(separator: " ")).font(.caption).foregroundStyle(FAMColor.textFaint)
                    .accessibilityIdentifier("steps")
            }
        }
        .fullScreenCover(isPresented: $open) {
            InviteSender(sender: "Brady", make: { name in
                try await Task.sleep(nanoseconds: 300_000_000)
                if name == "123" { throw FAMError.refused(status: 400, message: "Type their first name, using letters only.") }
                return NamedInvite(token: "demo", firstName: name, link: "https://familiarize.net/i/demo")
            }, stamp: { _, step in steps.append(step) }, own: { [URL(string: "https://familiarize.net/")!] },
               close: {
                   var still = Transaction()
                   still.disablesAnimations = true
                   withTransaction(still) { open = false }
               })
            .presentationBackground(.clear)
        }
    }
}

/// The envelope held at each moment, as one picture in Documents.
@MainActor
private enum Stills {
    static let moments: [(Double, Double)] = [(60, 0), (250, 0), (375, 0), (450, 0), (530, 0), (560, 0),
                                              (600, 0), (650, 0), (725, 0), (800, 0), (800, 0.6)]

    static func write() {
        let names = ["TJ", "Christopher Jonathan", "Zo\u{00EB}", "\u{674E}\u{96F7}"]
        let sheet = VStack(spacing: 0) {
            ForEach(names, id: \.self) { name in
                HStack(spacing: 0) {
                    ForEach(Array(moments.enumerated()), id: \.offset) { _, at in
                        SealedEnvelope(name: name, sender: "Brady", unit: 0.8, sky: 300, ms: at.0, flight: at.1)
                            .frame(width: 250, height: 330, alignment: .bottom)
                            .padding(.bottom, 24)
                    }
                }
            }
        }
        .background(InviteGlow())
        let renderer = ImageRenderer(content: sheet)
        renderer.scale = 1
        guard let data = renderer.uiImage?.jpegData(compressionQuality: 0.85) else { return }
        let folder = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
        try? data.write(to: folder.appendingPathComponent("stills.jpg"))
    }
}
