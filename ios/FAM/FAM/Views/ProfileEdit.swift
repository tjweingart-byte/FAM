import PhotosUI
import SwiftUI
import UIKit
import UniformTypeIdentifiers

// MARK: - Your picture (`pickAvatar`, `saveAvatar`, the photo editor)

/// A photo chosen and waiting in the editor.
struct EditingPhoto: Identifiable {
    let id = UUID()
    let image: UIImage
}

/// Changing your picture, from Edit profile or Settings: with none, where
/// the photo comes from (library, camera, file - the choices iOS's own file
/// input offers the web); with one, Move and scale (when the original was
/// chosen on this phone), Choose a different photo, Remove photo. Every
/// photo goes through the editor and leaves as 256 px JPEG.
@MainActor
final class AvatarFlow: ObservableObject {
    @Published var menu = false
    @Published var sources = false
    @Published var library = false
    @Published var camera = false
    @Published var files = false
    @Published var item: PhotosPickerItem?
    @Published var editing: EditingPhoto?

    func start(hasPicture: Bool) {
        if hasPicture { menu = true } else { sources = true }
    }

    /// A second presentation waits for the first to finish closing.
    func later(_ run: @escaping () -> Void) {
        Task { @MainActor in
            try? await Task.sleep(nanoseconds: 350_000_000)
            run()
        }
    }
}

extension View {
    /// The sheets, pickers and editor of `AvatarFlow`; `save` gets the new
    /// picture as a data URL, or "" to take it off.
    func avatarFlow(_ flow: AvatarFlow, model: AppModel, save: @escaping (String) -> Void) -> some View {
        modifier(AvatarFlowModifier(flow: flow, model: model, save: save))
    }
}

struct AvatarFlowModifier: ViewModifier {
    @ObservedObject var flow: AvatarFlow
    let model: AppModel
    let save: (String) -> Void

    func body(content: Content) -> some View {
        content
            .famSheet(isPresented: $flow.menu) { menuSheet }
            .famSheet(isPresented: $flow.sources) { sourcesSheet }
            .photosPicker(isPresented: $flow.library, selection: $flow.item, matching: .images)
            .fileImporter(isPresented: $flow.files, allowedContentTypes: [.image]) { result in
                picked(file: result)
            }
            .fullScreenCover(isPresented: $flow.camera) {
                CameraPicker { data in
                    flow.camera = false
                    if let data {
                        flow.later { open(data) }
                    }
                }
                .ignoresSafeArea()
            }
            .famSheet(item: $flow.editing) { e in
                PhotoEditor(image: e.image, save: save)
            }
            .onChange(of: flow.item) { _, item in
                guard let item else { return }
                flow.item = nil
                Task {
                    guard let data = try? await item.loadTransferable(type: Data.self) else {
                        model.nowPlaying.say("Could not read that file")
                        return
                    }
                    flow.later { open(data) }
                }
            }
    }

    private var menuSheet: some View {
        var items: [YouSheetItem] = []
        let source = AvatarSource.load()
        if source == nil {
            items.append(YouSheetItem(label: "This photo was set on another device, so only a new one can be cropped here.",
                                      group: true))
        } else if let source {
            items.append(YouSheetItem(label: "Move and scale") { flow.editing = EditingPhoto(image: source) })
        }
        items.append(YouSheetItem(label: "Choose a different photo") { flow.sources = true })
        items.append(YouSheetItem(label: "Remove photo", danger: true) {
            AvatarSource.clear()
            save("")
        })
        return YouSheet(items: items).environmentObject(model)
    }

    private var sourcesSheet: some View {
        var items: [YouSheetItem] = [YouSheetItem(label: "Choose from library") { flow.library = true }]
        if UIImagePickerController.isSourceTypeAvailable(.camera) {
            items.append(YouSheetItem(label: "Take a photo") { flow.camera = true })
        }
        items.append(YouSheetItem(label: "Choose a file") { flow.files = true })
        return YouSheet(items: items).environmentObject(model)
    }

    private func picked(file result: Result<URL, Error>) {
        guard case let .success(url) = result else { return }
        let reading = url.startAccessingSecurityScopedResource()
        defer { if reading { url.stopAccessingSecurityScopedResource() } }
        guard let data = try? Data(contentsOf: url) else {
            model.nowPlaying.say("Could not read that file")
            return
        }
        flow.later { open(data) }
    }

    /// Downscaled to 1024 px, kept for Move and scale, then the editor.
    private func open(_ data: Data) {
        guard let image = AvatarSource.prepare(data) else {
            model.nowPlaying.say("That file is not an image FAM can read")
            return
        }
        AvatarSource.keep(image)
        flow.editing = EditingPhoto(image: image)
    }
}

/// The circle a picture is cut to, and the dim round it.
struct HoleShape: Shape {
    func path(in rect: CGRect) -> Path {
        var p = Path(rect)
        p.addEllipse(in: rect)
        return p
    }
}

/// "Move and scale" (`#photoOverlay`, shot 15): a 270 pt stage on ink,
/// the circle with a faint ring and the dim round it; drag to move, the
/// slider zooms 1-3x about the middle, the picture always covers the
/// circle; the AI-check sentence before Save; Save cuts 256 px JPEG 0.85.
struct PhotoEditor: View {
    let image: UIImage
    let save: (String) -> Void
    /// A mix's cover (`cover-mode`, `coverChosen`): the whole square kept,
    /// framed rather than cut to a circle, "Position your cover", 360 px.
    var square: Bool = false
    var title: String = "Move and scale"
    var pixels: CGFloat = 256
    @Environment(\.dismiss) private var dismiss
    @State private var zoom: CGFloat = 1
    @State private var offset: CGSize = .zero
    @State private var dragFrom: CGSize?

    private let stage: CGFloat = 270
    private static let ink = Color(hex: 0x18151F)

    var body: some View {
        ModalCard(close: { dismiss() }) {
            HStack(alignment: .top) {
                Text(title)
                    .font(FAMFont.heading(16))
                    .foregroundStyle(FAMColor.text)
                Spacer()
                Button { dismiss() } label: {
                    WebIcon(path: Icons.close, size: 14, line: 2.4)
                        .foregroundStyle(FAMColor.textMuted)
                        .frame(width: 28, height: 28)
                }
                .buttonStyle(.press)
                .accessibilityLabel("Close")
            }
            .padding(.bottom, 12)
            stageView
            Slider(value: zoomBinding, in: 1...3)
                .tint(FAMColor.copper)
                .padding(.top, 14)
                .accessibilityLabel("Zoom")
            Text(MixCover.note)
                .font(FAMFont.body(11))
                .foregroundStyle(FAMColor.textMuted)
                .lineSpacing(4)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 12)
            HStack(spacing: 8) {
                Spacer()
                ModalButton(label: "Cancel") { dismiss() }
                ModalButton(label: "Save", primary: true) { finish() }
            }
            .padding(.top, 12)
        }
    }

    private var stageView: some View {
        let size = shown(zoom)
        return ZStack {
            Self.ink
            Image(uiImage: image)
                .resizable()
                .frame(width: size.width, height: size.height)
                .offset(offset)
            mask
        }
        .frame(width: stage, height: stage)
        .clipShape(RoundedRectangle(cornerRadius: 14))
        .contentShape(Rectangle())
        .gesture(drag)
        .frame(maxWidth: .infinity)
    }

    /// The circle cut out of a wash; a cover's square is kept whole, so
    /// its mask is a frame (`#photoOverlay.cover-mode .photo-mask`).
    @ViewBuilder private var mask: some View {
        if square {
            RoundedRectangle(cornerRadius: 14)
                .stroke(Color(hex: 0xF4EFE4).opacity(0.5), lineWidth: 1.5)
        } else {
            HoleShape()
                .fill(Self.ink.opacity(0.62), style: FillStyle(eoFill: true))
            Circle()
                .stroke(Color(hex: 0xF4EFE4).opacity(0.35), lineWidth: 1)
        }
    }

    private var drag: some Gesture {
        DragGesture(minimumDistance: 0)
            .onChanged { value in
                let start = dragFrom ?? offset
                if dragFrom == nil { dragFrom = offset }
                let moved = CGSize(width: start.width + value.translation.width,
                                   height: start.height + value.translation.height)
                offset = clamp(moved, zoom: zoom)
            }
            .onEnded { _ in dragFrom = nil }
    }

    /// Zoom about the middle: the point under the circle's centre stays.
    private var zoomBinding: Binding<CGFloat> {
        Binding(get: { zoom }, set: { next in
            let ratio = zoom > 0 ? next / zoom : 1
            let scaled = CGSize(width: offset.width * ratio, height: offset.height * ratio)
            zoom = next
            offset = clamp(scaled, zoom: next)
        })
    }

    /// Points per image pixel at zoom 1: the short side fills the stage.
    private var fit: CGFloat {
        let short = min(image.size.width, image.size.height)
        return short > 0 ? stage / short : 1
    }

    private func shown(_ z: CGFloat) -> CGSize {
        CGSize(width: image.size.width * fit * z, height: image.size.height * fit * z)
    }

    private func clamp(_ o: CGSize, zoom z: CGFloat) -> CGSize {
        let size = shown(z)
        let maxX = max(0, (size.width - stage) / 2)
        let maxY = max(0, (size.height - stage) / 2)
        return CGSize(width: min(max(o.width, -maxX), maxX), height: min(max(o.height, -maxY), maxY))
    }

    private func finish() {
        guard let url = cut() else { return }
        dismiss()
        let save = self.save
        Task { @MainActor in
            try? await Task.sleep(nanoseconds: 350_000_000)
            save(url)
        }
    }

    /// The circle's square (or the cover's), 256 px (360 for a cover),
    /// JPEG 0.85, as a data URL (`savePhotoCrop`).
    private func cut() -> String? {
        let perPixel = fit * zoom
        guard perPixel > 0 else { return nil }
        let side = stage / perPixel
        let cx = image.size.width / 2 - offset.width / perPixel
        let cy = image.size.height / 2 - offset.height / perPixel
        let out: CGFloat = pixels
        let k = out / side
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        let renderer = UIGraphicsImageRenderer(size: CGSize(width: out, height: out), format: format)
        let source = image
        let picture = renderer.image { _ in
            let rect = CGRect(x: -(cx - side / 2) * k, y: -(cy - side / 2) * k,
                              width: source.size.width * k, height: source.size.height * k)
            source.draw(in: rect)
        }
        guard let jpeg = picture.jpegData(compressionQuality: 0.85) else { return nil }
        return "data:image/jpeg;base64," + jpeg.base64EncodedString()
    }
}

// MARK: - Edit profile and the first run's "Who are you?" (`screen-identity`)

/// One interest chip in Edit profile.
struct InterestOption: Hashable {
    let id: String
    let label: String
}

/// Edit profile and the identity step, one screen (`identityMode`, §5.8).
/// The mode decides three things: the X (edit only), the button ("Save" /
/// "Next") and where saving goes (back to where it was opened from / on to
/// the interests). The first run alone shows "required" and "Skip for
/// now"; editing alone shows your interests and the account. The phone
/// number is off on iOS 1.0 (the owner's decision; APP_STORE.md gap 12).
struct IdentityView: View {
    enum Mode { case edit, firstRun }

    let mode: Mode
    @EnvironmentObject private var model: AppModel
    @EnvironmentObject private var you: YouModel
    @Environment(\.dismiss) private var dismiss
    @StateObject private var flow = AvatarFlow()

    @State private var name = ""
    @State private var handle = ""
    @State private var place = PlaceDraft()
    @State private var handleNote = IdentityView.handleHelp
    @State private var handleBad = false
    /// A new photo shown at once on this device while the image check runs
    /// (§645's changes-land B): "" for one taken off, nil for none.
    @State private var pendingAvatar: String?
    /// The picture is developing (blur 8 -> 0, 1.06 -> 1, 320 ms).
    @State private var developing = false
    /// "Checking photo…" until `/api/me` answers.
    @State private var checkingPhoto = false
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var options: [InterestOption] = []
    @State private var picked: [String] = []
    @State private var typed: [String] = []
    @State private var dirty = false
    @State private var adding = ""
    @State private var nameMissing = false
    @State private var asking = false
    @State private var saving = false
    @State private var filled = false
    @State private var textAsk: TextAsk?
    /// The first run's optional FAM Ambassador code (§648), behind "Have a
    /// FAM Ambassador code?" (§962, D16): for a few people, so it never
    /// pushes a required field down for everyone.
    @State private var ambassadorCode = ""
    @State private var ambassadorOpen = false
    /// The Terms, owed during the first run (§962, D15): a tick above Next,
    /// the same sentence and links as the card, never a card over the form.
    @State private var termsTicked = false
    @State private var termsMissing = false
    private var termsOwed: Bool { !editing && model.termsOwed != nil }
    /// The date's wheels (D18), in a small sheet as a moment's time is.
    @State private var choosingBirth = false
    /// The date of birth, asked here on the first run while the activation
    /// step is owed (§950, the web's `#identityBirthField`): one screen, not
    /// "A few things before you start" after DailyFAM.
    /// Read live from `/api/activation`'s answer, never copied (§958): a
    /// date answered anywhere - here or on the card - makes the field go
    /// and unblocks Next. Only that answer opens the field, never
    /// `/api/auth/me`'s flag alone: the field and the counting notice it
    /// must show (D17) come from the same read, so a failed read shows
    /// neither and the welcome screen's card asks instead, as before.
    private var birthOwed: Bool { !editing && you.activation?.needed == true }
    @State private var birthDate = Date()
    @State private var birthSet = false
    private var birthHelp: String { you.activation?.help?.birthDate ?? "" }
    private var birthNotice: CountingNotice? { you.activation?.counting?.notice }
    /// An under-13 date, asked to be confirmed (`confirm`), and the account
    /// deleted after a yes (`deleted`): the activation card's own answers.
    @State private var birthAsk: String?
    @State private var birthGone: String?
    @FocusState private var focus: Field?

    enum Field { case name, handle }

    static let handleHelp = "Letters, numbers and underscores. This is what people search for."

    private var editing: Bool { mode == .edit }
    /// How many the profile draws: the first five chosen (§1055).
    private var shownInterests: Int { max(1, you.profile?.interestsMax ?? 5) }
    /// How many may be chosen: twelve. A server from before the twelve sends
    /// no limit and takes five.
    private var maxInterests: Int { max(1, you.profile?.interestsLimit ?? shownInterests) }

    var body: some View {
        screen
            .avatarFlow(flow, model: model) { url in savePicture(url) }
            .textModal($textAsk)
            .overlay {
                if asking { RequiredPopup { closeRequired() } }
            }
            .overlay(alignment: .bottom) { ToastView().padding(.bottom, 96) }
            .task { await fill() }
            .alert(birthAsk ?? "", isPresented: Binding(get: { birthAsk != nil },
                                                        set: { if !$0 { birthAsk = nil } })) {
                Button("Yes") { confirmBirth() }
                Button("Change it", role: .cancel) { birthAsk = nil }
            }
            .alert(birthGone ?? "", isPresented: Binding(get: { birthGone != nil },
                                                         set: { if !$0 { birthGone = nil } })) {
                Button("OK") { model.accountErased() }
            }
    }

    /// **How friends will see you** (10A, §723, `paintIdentityCard`): the
    /// first run only, drawn from what is in the fields and the picture
    /// they chose - never a sample person. "Your name" faint while empty.
    private var idCard: some View {
        let shownName = String(name.drop(while: { $0.isWhitespace }))
        let shownHandle = handle.trimmingCharacters(in: .whitespacesAndNewlines)
        let shownPlace = place.text.trimmingCharacters(in: .whitespacesAndNewlines)
        let avatar = pendingAvatar ?? you.avatar
        let soft = developing && !reduceMotion
        return VStack(alignment: .leading, spacing: 0) {
            // Its label goes with the lede while the date is owed (§962, the
            // owner: "Drop the card's label"): the notice's room.
            if ledeShown {
                Text("How friends will see you")
                    .monoLabel(9.5, color: FAMColor.textMuted, tracking: 1.33)
                    .padding(.top, 4)
                    .padding(.bottom, 7)
            }
            HStack(spacing: 12) {
                // The one avatar (§962, D16): a tap is `pickAvatar`, as the
                // picture row's is on Edit profile.
                Button { flow.start(hasPicture: !avatar.isEmpty) } label: {
                    Group {
                        if shownName.isEmpty && avatar.isEmpty {
                            Circle().fill(FAMColor.border).frame(width: 50, height: 50)
                        } else {
                            Face(name: shownName, handle: shownHandle, avatar: avatar, size: 50, initialsSize: 21)
                        }
                    }
                    .blur(radius: soft ? 8 : 0)
                    .scaleEffect(soft ? 1.06 : 1)
                    .opacity(soft ? 0.4 : 1)
                    .clipShape(Circle())
                    .overlay(alignment: .bottomTrailing) {
                        WebIcon(path: YouIcons.camera, size: 10)
                            .foregroundStyle(FAMColor.ink)
                            .frame(width: 18, height: 18)
                            .background(FAMColor.copper, in: Circle())
                            .padding(1.5)
                            .background(FAMColor.surface, in: Circle())
                            .offset(x: 3, y: 3)
                    }
                    .frame(minWidth: 44, minHeight: 44)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.press)
                .accessibilityLabel(checkingPhoto ? "Checking photo"
                                    : avatar.isEmpty ? "Add a photo" : "Change your photo")
                VStack(alignment: .leading, spacing: 2) {
                    Text(shownName.isEmpty ? "Your name" : shownName)
                        .font(FAMFont.heading(16, shownName.isEmpty ? .medium : .bold))
                        .foregroundStyle(shownName.isEmpty ? FAMColor.textFaint : FAMColor.text)
                        .fixedSize(horizontal: false, vertical: true)
                    if !shownHandle.isEmpty {
                        Text("@" + shownHandle)
                            .font(FAMFont.body(12.5))
                            .foregroundStyle(FAMColor.copper)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    if !shownPlace.isEmpty {
                        Text(shownPlace)
                            .font(FAMFont.body(12))
                            .foregroundStyle(FAMColor.textMuted)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                // A preview of the fields below, read there (VoiceOver).
                .accessibilityHidden(true)
            }
            .padding(.horizontal, 12)
            // Shorter while the date is owed (§962), as the web's
            // `.id-card-tight`: the counting notice's room.
            .padding(.vertical, ledeShown ? 12 : 9)
            // A floor, never a height: large text grows it (`large-text`).
            .frame(minHeight: ledeShown ? 76 : 68)
            .background(FAMColor.surface, in: RoundedRectangle(cornerRadius: 16))
            .overlay(RoundedRectangle(cornerRadius: 16).stroke(FAMColor.border))
            .padding(.bottom, ledeShown ? 16 : 12)
        }
    }

    private var screen: some View {
        VStack(spacing: 0) {
            if editing {
                HStack {
                    Spacer()
                    CloseCircle(label: "Close") { dismiss() }
                }
                .padding(.horizontal, 16)
                .padding(.top, 14)
            } else {
                // The first run's one header (D3, §959): the run's own count,
                // no back - this is the first signed-in step on every run
                // (D7) - and forward once the step may go on (D4).
                let run = model.door.signedInSteps
                FirstRunHeader(steps: run, at: run.firstIndex(of: .profile),
                               back: nil, forward: mayGoOn ? goOn : nil)
                    .animation(.easeOut(duration: 0.15), value: mayGoOn)
            }
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    heading
                    // One avatar (§962, D16): on the first run the card's
                    // face is the photo control; Edit profile keeps its row.
                    if !editing { idCard } else { pictureRow }
                    nameField
                    handleField
                    if editing { interestsBlock }
                    if birthOwed { birthBlock }
                    placeBlock
                    if !editing && model.listener?.ambassador != true { ambassadorBlock }
                    if editing { accountBlock }
                }
                .padding(.horizontal, 40)
                .padding(.top, editing ? 18 : 30)
                .padding(.bottom, 24)
            }
            .scrollDismissesKeyboard(.interactively)
            dock
            // The way out (D7, §959): somebody signed in to the wrong
            // account is not stuck on a required form.
            if !editing { FirstRunSignedInAs().padding(.bottom, 4) }
            // D13 (§961): an Apple or Google account that is somebody's
            // second finds the first, before anything is typed here.
            if !editing { FindMyAccountLine().padding(.horizontal, 40) }
        }
        // The first run's "Who are you?" is on the door's dark (§747); Edit
        // profile, from Settings, keeps the theme.
        .doorDark(!editing)
        // The trailing edge goes on, as forward does (D6); no back here.
        .firstRunSwipes(back: nil, forward: !editing && mayGoOn ? goOn : nil,
                        enabled: !saving && !asking && birthAsk == nil && textAsk == nil
                            && flow.editing == nil && !flow.menu && !flow.sources,
                        // No back here, and Edit profile is a sheet: escape closes it.
                        escapes: false)
    }

    /// Forward may show (D4): everything Next checks before it saves is
    /// there - a name, a handle of three or more, and an owed date of birth.
    /// Next still checks it all again; this only decides whether to offer.
    private var mayGoOn: Bool {
        !editing && !saving
            && !name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            && Self.cleanHandle(handle).count >= 3
            && (!birthOwed || birthSet)
            && (!termsOwed || termsTicked)
    }

    /// Forward and the edge swipe: Next by another route - the same checks
    /// and the same save (D4), never twice for a double tap.
    private func goOn() {
        guard !saving, FirstRunPace.allow() else { return }
        save()
    }

    private var heading: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text(editing ? "Edit profile" : "Who are you?")
                .font(FAMFont.heading(20, .semibold))
                .foregroundStyle(FAMColor.text)
                // No lede while the date is owed (§962, the owner: "Hide
                // lede when date owed"): its room keeps the help line and
                // the counting notice in view on the smallest phone.
                .padding(.bottom, ledeShown ? 0 : 14)
            if ledeShown {
            Text(editing ? "This is how your friends see you."
                         : "Your name and @handle are how friends find you. You can change them any time.")
                .font(FAMFont.body(13))
                .foregroundStyle(FAMColor.textMuted)
                .lineSpacing(5)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 14)
                .padding(.bottom, 26)
            }
        }
    }

    /// The lede and the card's label, except on a first run that owes the
    /// date of birth.
    private var ledeShown: Bool { editing || !birthOwed }

    /// `.id-pic-row`: the 78 pt picture with the copper camera badge, and
    /// "TAP TO CHANGE" / "ADD A PHOTO". A tap is `pickAvatar`.
    private var pictureRow: some View {
        let avatar = pendingAvatar ?? you.avatar
        let soft = developing && !reduceMotion
        return Button { flow.start(hasPicture: !avatar.isEmpty) } label: {
            HStack(spacing: 14) {
                Face(name: name, handle: handle, avatar: avatar, size: 78, initialsSize: 26)
                    .blur(radius: soft ? 8 : 0)
                    .scaleEffect(soft ? 1.06 : 1)
                    .opacity(soft ? 0.4 : 1)
                    .clipShape(Circle())
                    .overlay(alignment: .bottomTrailing) {
                        WebIcon(path: YouIcons.camera, size: 12)
                            .foregroundStyle(FAMColor.ink)
                            .frame(width: 20, height: 20)
                            .background(FAMColor.copper, in: Circle())
                            .padding(2)
                            .background(FAMColor.background, in: Circle())
                    }
                Text(checkingPhoto ? "Checking photo\u{2026}" : (avatar.isEmpty ? "Add a photo" : "Tap to change"))
                    .monoLabel(9, color: FAMColor.textFaint, tracking: 0.72)
                Spacer(minLength: 0)
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.press)
        .accessibilityLabel(avatar.isEmpty ? "Add a photo" : "Change your photo")
        .padding(.top, 4)
        .padding(.bottom, 20)
    }

    private var nameField: some View {
        VStack(alignment: .leading, spacing: 0) {
            FieldLabel(text: "Your name", required: !editing)
            TextField("", text: $name, prompt: Text("Your name").foregroundColor(FAMColor.textFaint))
                .textContentType(.name)
                .focused($focus, equals: .name)
                .submitLabel(.next)
                .onSubmit { focus = .handle }
                .onChange(of: name) { _, value in
                    if !value.trimmingCharacters(in: .whitespaces).isEmpty { nameMissing = false }
                }
                .youInput(missing: nameMissing)
        }
        .padding(.bottom, 13)
    }

    /// The @ inside the field; the handle cleaned as it is typed
    /// (`cleanHandleInput`); the note under it says what is wrong -
    /// "@x is taken." comes from the server at save (Q5).
    private var handleField: some View {
        VStack(alignment: .leading, spacing: 0) {
            FieldLabel(text: "Username")
            HStack(spacing: 4) {
                Text("@")
                    .font(FAMFont.mono(13))
                    .foregroundStyle(FAMColor.textFaint)
                TextField("", text: $handle, prompt: Text("yourhandle").foregroundColor(FAMColor.textFaint))
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .textContentType(.username)
                    .focused($focus, equals: .handle)
                    // Return presses Next / Save, as the web's
                    // `data-enter` does (the owner's 11.14 notes).
                    .submitLabel(editing ? .done : .next)
                    .onSubmit { if !saving { save() } }
                    .onChange(of: handle) { _, value in
                        let clean = Self.cleanHandle(value)
                        if clean != value { handle = clean }
                    }
            }
            .youInput()
            Text(handleNote)
                .font(FAMFont.body(10.5))
                .foregroundStyle(handleBad ? FAMColor.coral : FAMColor.textFaint)
                .lineSpacing(5)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 7)
        }
        .padding(.bottom, 13)
    }

    static func cleanHandle(_ text: String) -> String {
        var s = Substring(text)
        while s.hasPrefix("@") { s = s.dropFirst() }
        let allowed = s.filter { ch in
            ch == "_" || (ch.isASCII && (ch.isLetter || ch.isNumber))
        }
        return String(allowed).lowercased()
    }

    // MARK: Your interests (edit only)

    private var interestsBlock: some View {
        let full = picked.count >= maxInterests
        return VStack(alignment: .leading, spacing: 0) {
            HStack {
                Text("Your interests").monoLabel(10, color: FAMColor.copper, tracking: 1.6)
                Spacer()
                Text("\(picked.count) of \(maxInterests)").monoLabel(10, color: FAMColor.textMuted, tracking: 1)
            }
            Text("Choose up to \(maxInterests), or add your own. They all shape Made for you, and the first \(shownInterests) show on your profile.")
                .font(FAMFont.body(11))
                .foregroundStyle(FAMColor.textMuted)
                .lineSpacing(3)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 6)
                .padding(.bottom, 9)
            FlowRow(spacing: 7) {
                ForEach(options, id: \.id) { row in
                    interestChip(row, full: full)
                }
            }
            HStack(spacing: 8) {
                TextField("", text: $adding,
                          prompt: Text("Add any topic \u{2014} e.g. Surfing, AI, Jazz").foregroundColor(FAMColor.textFaint))
                    .font(FAMFont.body(12))
                    .foregroundStyle(FAMColor.text)
                    .submitLabel(.done)
                    .onSubmit { addTyped() }
                    .padding(.horizontal, 13)
                    .frame(minHeight: 36)
                    .overlay(Capsule().stroke(FAMColor.textFaint, style: StrokeStyle(lineWidth: 1, dash: [3, 3])))
                Button { addTyped() } label: {
                    WebIcon(path: Icons.plus, size: 17)
                        .foregroundStyle(FAMColor.ink)
                        .frame(width: 36, height: 36)
                        .background(FAMColor.paper, in: Circle())
                }
                .buttonStyle(.press)
                .accessibilityLabel("Add this topic")
            }
            .padding(.top, 10)
        }
        .padding(.bottom, 16)
    }

    /// `.yf-int`: copper with a tick when chosen; with twelve chosen the rest
    /// are dim and do nothing. Solid for the five the profile draws, a tint
    /// for the ones chosen past them (§1055, `.extra`).
    /// One width whatever its state (round three, §645 `interest-picker`
    /// B): a 14 pt slot holds a faint + while it is off and the tick, drawn
    /// in (200 ms after 80 ms), while it is on; the weight never changes.
    /// Choosing floods it copper from its middle (250 ms on `--ease-out`);
    /// unchoosing drains it (180 ms on `--ease-in`). Reduce Motion: a plain
    /// colour change.
    private func interestChip(_ row: InterestOption, full: Bool) -> some View {
        let on = picked.contains(row.id)
        let extra = (picked.firstIndex(of: row.id) ?? 0) >= shownInterests
        let dim = !on && full
        let still = Motion.reduced
        return Button { toggle(row) } label: {
            HStack(spacing: 5) {
                ZStack {
                    WebIcon(path: Icons.plus, size: 13)
                        .opacity(on ? 0 : 0.6)
                    Glyph(path: YouIcons.check, box: CGRect(x: 0, y: 0, width: 24, height: 24))
                        .trim(from: 0, to: on ? 1 : 0)
                        .stroke(style: StrokeStyle(lineWidth: 2 * 13 / 24, lineCap: .round, lineJoin: .round))
                        .frame(width: 13, height: 13)
                        .animation(still ? nil : (on ? Motion.easeOut(0.2).delay(0.08) : Motion.easeIn(0.12)),
                                   value: on)
                }
                .frame(width: 14, height: 14)
                Text(row.label)
                    .font(FAMFont.body(12, .medium))
                    .lineLimit(1)
            }
            .foregroundStyle(extra ? FAMColor.text : on ? FAMColor.ink : (dim ? Color(hex: 0x77718A) : FAMColor.textMuted))
            .animation(still ? nil : .easeInOut(duration: 0.15), value: on)
            .padding(.horizontal, 12)
            .frame(minHeight: 30)
            .background {
                GeometryReader { geo in
                    let d = (geo.size.width * geo.size.width + geo.size.height * geo.size.height).squareRoot()
                    Circle()
                        .fill(FAMColor.copper)
                        .opacity(extra ? 0.18 : 1)
                        // A tinted chip taken off keeps its tint while it drains.
                        .animation(still ? nil : (on ? .easeInOut(duration: 0.15)
                                                     : .linear(duration: 0.01).delay(0.18)), value: extra)
                        .frame(width: d, height: d)
                        .scaleEffect(on ? 1 : 0.001)
                        .position(x: geo.size.width / 2, y: geo.size.height / 2)
                        .animation(still ? nil : (on ? Motion.easeOut(0.25) : Motion.easeIn(0.18)), value: on)
                }
                .clipShape(Capsule())
            }
            .overlay(Capsule().stroke(on ? FAMColor.copper : FAMColor.borderStrong))
            .opacity(dim ? 0.6 : 1)
        }
        .buttonStyle(.press)
        .accessibilityAddTraits(on ? .isSelected : [])
        .accessibilityValue(on && !extra ? "On your profile" : "")
    }

    private func toggle(_ row: InterestOption) {
        if let at = picked.firstIndex(of: row.id) {
            picked.remove(at: at)
        } else if picked.count >= maxInterests {
            return
        } else {
            picked.append(row.id)
        }
        dirty = true
    }

    /// Typed text joins the options and is chosen if there is room; it is
    /// added to the stored topics on save, never replacing them.
    private func addTyped() {
        let words = adding.split(whereSeparator: { $0.isWhitespace }).joined(separator: " ")
        let text = String(words.prefix(60))
        guard !text.isEmpty else { return }
        adding = ""
        let existing = options.first { $0.label.lowercased() == text.lowercased() }
        let row = existing ?? InterestOption(id: text, label: text)
        if existing == nil {
            options.append(row)
            typed.append(text)
        }
        if !picked.contains(row.id) && picked.count < maxInterests { picked.append(row.id) }
        dirty = true
    }

    // MARK: Where you are

    private var placeBlock: some View {
        VStack(alignment: .leading, spacing: 0) {
            FieldLabel(text: "Where you are", optional: true)
            // One box, not three (the testers' note): type the town and
            // pick it from the options that come up under it.
            PlaceField(place: $place) { if !saving { save() } }
            Text("Optional. For local episodes \u{2014} and it shows on your profile.")
                .font(FAMFont.body(10.5))
                .foregroundStyle(FAMColor.textFaint)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 7)
        }
        .padding(.bottom, 13)
    }

    // MARK: Date of birth (first run, while owed, §950)

    private var birthBlock: some View {
        VStack(alignment: .leading, spacing: 0) {
            FieldLabel(text: "Date of birth", required: true)
            // Wheels in a small sheet (§962, D18), as a moment's time is
            // picked: "Select your birthday" until one is chosen and Done.
            Button { choosingBirth = true } label: {
                HStack {
                    Text(birthSet ? birthDate.formatted(date: .long, time: .omitted)
                                  : "Select your birthday")
                        .foregroundStyle(birthSet ? FAMColor.text : FAMColor.textFaint)
                    Spacer(minLength: 0)
                    Image(systemName: "chevron.down")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(FAMColor.textFaint)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .modifier(FieldBox())
            .accessibilityLabel("Date of birth")
            .accessibilityValue(birthSet ? birthDate.formatted(date: .long, time: .omitted) : "Not set")
            .sheet(isPresented: $choosingBirth) {
                BirthWheelSheet(start: birthSet ? birthDate : BirthWheelSheet.opening()) { day in
                    birthDate = day
                    birthSet = true
                    choosingBirth = false
                }
                .presentationDetents([.height(360)])
                // Its own dark, as `MomentTimeSheet`'s: a sheet does not take
                // the door's, and the wheels' text would be dark on dark.
                .environment(\.colorScheme, .dark)
            }
            // The help and the counting notice directly under the field,
            // their words the server's and unchanged (§962, D17).
            if !birthHelp.isEmpty {
                Text(birthHelp)
                    .font(FAMFont.body(10.5))
                    .foregroundStyle(FAMColor.textFaint)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.top, 7)
            }
            if let words = birthNotice?.body, !words.isEmpty {
                let path = birthNotice?.privacyUrl ?? ""
                let link = path.isEmpty ? "" : " [Privacy policy](" + model.api.base.absoluteString + path + ")"
                Text((try? AttributedString(markdown: words + link)) ?? AttributedString(words))
                    .font(FAMFont.body(10.5))
                    .foregroundStyle(FAMColor.textFaint)
                    .tint(FAMColor.copper)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.top, 7)
                    .inAppLinks()
            }
        }
        .padding(.bottom, 13)
    }

    /// Sent before the profile (`saveIdentityBirth`): true when the step
    /// may go on. An under-13 date is asked to be confirmed first.
    private func saveBirth(confirmed: Bool = false) async -> Bool {
        guard birthOwed else { return true }
        var body: [String: Any] = ["birth_date": ActivationCard.localDay(birthDate)]
        if confirmed { body["confirm_under_13"] = true }
        do {
            let answer = try await model.api.saveActivation(body)
            if let question = answer.confirm, !question.isEmpty {
                birthAsk = question
                return false
            }
            if answer.deleted == true {
                birthGone = answer.message ?? "We've deleted your account."
                return false
            }
            // The answer read again: `birthOwed` follows it (§958).
            _ = await you.loadActivation()
            return true
        } catch {
            model.nowPlaying.say(SocialModel.sentence(error, else: "Couldn\u{2019}t save your date of birth."))
            return false
        }
    }

    /// "Yes" to the under-13 question: sent again, confirmed.
    private func confirmBirth() {
        birthAsk = nil
        Task { if await saveBirth(confirmed: true) { save() } }
    }

    // MARK: FAM Ambassador (first run only, §648)

    /// `#identityAmbassadorField`: what a person let off the waitlist sees,
    /// so a new ambassador can say so. Optional; Settings has the same row.
    @ViewBuilder
    private var ambassadorBlock: some View {
        if !ambassadorOpen && ambassadorCode.isEmpty {
            // Behind its link (§962, D16): the same field and the same
            // `saveAmbassador` once opened.
            Button { ambassadorOpen = true } label: {
                Text("Have a FAM Ambassador code?")
                    .font(FAMFont.body(12.5, .semibold))
                    .foregroundStyle(FAMColor.copper)
                    .frame(minHeight: 44)
            }
            .buttonStyle(.plain)
            .padding(.bottom, 6)
        } else {
            ambassadorField
        }
    }

    private var ambassadorField: some View {
        VStack(alignment: .leading, spacing: 0) {
            FieldLabel(text: "FAM Ambassador code", optional: true)
            TextField("", text: $ambassadorCode,
                      prompt: Text("FAM-XXXX-XXXX").foregroundColor(FAMColor.textFaint))
                .textInputAutocapitalization(.characters)
                .autocorrectionDisabled()
                .onSubmit { if !saving { save() } }
                .youInput()
            Text("Only if FAM gave you one.")
                .font(FAMFont.body(10.5))
                .foregroundStyle(FAMColor.textFaint)
                .padding(.top, 7)
        }
        .padding(.bottom, 13)
    }

    /// Sent only if one was typed; a wrong one stops the step with the
    /// server's words, as a taken handle does (`saveIdentityAmbassador`).
    private func saveAmbassador() async -> Bool {
        guard !editing, model.listener?.ambassador != true,
              !ambassadorCode.trimmingCharacters(in: .whitespaces).isEmpty else { return true }
        if let problem = await model.enterAmbassadorCode(ambassadorCode) {
            model.nowPlaying.say(problem)
            return false
        }
        return true
    }

    // MARK: Account (edit only)

    private var accountBlock: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text("Account").monoLabel(10, color: FAMColor.copper, tracking: 1.6)
                .padding(.top, 22)
                .padding(.bottom, 8)
            // A relay address reads "Apple · private email" (§960, D10).
            SetRow(label: "Signed in as", value: model.listener?.shownEmail ?? "")
            SetRow(label: PasswordChange.label(you.account)) {
                PasswordChange.open(model: model, account: you.account, ask: $textAsk)
            }
        }
    }

    // MARK: The dock

    private var dock: some View {
        EntryDock {
            if termsOwed { termsTick }
            EntryButton(label: editing ? "Save" : "Next", working: saving) { save() }
            // No Skip once let in (§735, the owner 12.2: "that step is
            // important to have a full profile"); the waitlist's profile keeps it.
            if !editing && model.stage != .ready {
                let missing = name.trimmingCharacters(in: .whitespaces).isEmpty
                Button { skip() } label: {
                    Text("Skip for now")
                        .monoLabel(10.5, color: missing ? FAMColor.textFaint : FAMColor.textMuted, tracking: 0.63)
                        .opacity(missing ? 0.55 : 1)
                        .frame(maxWidth: .infinity)
                        .padding(.top, 14)
                        .padding(.bottom, 2)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.press)
            }
        }
    }

    /// The Terms' tick (§962, D15): `TermsSentence`, the card's words and
    /// links, refused by Next as a missing name is, sent before leaving.
    private var termsTick: some View {
        Button {
            termsTicked.toggle()
            if termsTicked { termsMissing = false }
        } label: {
            HStack(alignment: .top, spacing: 10) {
                Image(systemName: termsTicked ? "checkmark.square.fill" : "square")
                    .font(.system(size: 17))
                    .foregroundStyle(termsTicked ? FAMColor.copper
                                     : termsMissing ? FAMColor.coral : FAMColor.borderStrong)
                TermsSentence()
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .contentShape(Rectangle())
        }
        .buttonStyle(.press)
        .accessibilityAddTraits(termsTicked ? .isSelected : [])
        .padding(.bottom, 12)
    }

    // MARK: Filling and saving

    private func fill() async {
        guard !filled else { return }
        filled = true
        if you.profile == nil { await you.loadProfile() }
        await you.loadPrefs()
        let p = you.profile
        name = p?.name ?? ""
        handle = p?.handle ?? ""
        place = PlaceDraft(saved: you.prefs?.location)
        // Read fresh when the date may be owed; the field, its help and its
        // notice then follow `you.activation` (§958).
        if !editing && model.dateOwed { _ = await you.loadActivation() }
        if !editing, let owed = you.activation, owed.needed == true {
            if let b = owed.birthDate, !b.isEmpty,
               let d = ActivationCard.day.date(from: String(b.prefix(10))) {
                birthDate = d
                birthSet = true
            }
        }
        if !editing && name.isEmpty {
            await you.loadAccount()
            name = you.account?.displayName ?? ""
        }
        var seen: Set<String> = []
        var rows: [InterestOption] = []
        let shown = p?.interestsChosen ?? p?.interestsShown ?? []
        let ranked = p?.interestsRanked ?? []
        for i in shown + ranked where !seen.contains(i.id) {
            seen.insert(i.id)
            rows.append(InterestOption(id: i.id, label: i.label ?? i.id))
        }
        for f in you.prefs?.interestsAll ?? [] where !seen.contains(f.id) {
            seen.insert(f.id)
            rows.append(InterestOption(id: f.id, label: f.label ?? f.id))
        }
        options = rows
        picked = Array(shown.map(\.id).prefix(maxInterests))
        // The keyboard only for an empty name (D19, §960): a name Apple sent
        // or one saved before is there to read, and a keyboard over a
        // filled form hides the fields that are not.
        if !editing && name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            try? await Task.sleep(nanoseconds: 80_000_000)
            focus = .name
        }
    }

    private func save() {
        let n = name.trimmingCharacters(in: .whitespacesAndNewlines)
        let h = Self.cleanHandle(handle)
        handleBad = false
        handleNote = Self.handleHelp
        if !editing && (n.isEmpty || (birthOwed && !birthSet) || (termsOwed && !termsTicked)) {
            nameMissing = n.isEmpty
            termsMissing = termsOwed && !termsTicked
            asking = true
            return
        }
        if n.isEmpty {
            model.nowPlaying.say("A name, please")
            return
        }
        if h.count < 3 {
            handleNote = "A handle needs at least three characters."
            handleBad = true
            return
        }
        saving = true
        let place = self.place.fields
        // The place beside the name, never in its way (`saveIdentity` sends
        // both at once); its failure is said here, not swallowed (Q12).
        let prefs = you
        let placeTask = Task { () -> Bool in await prefs.savePreference(place) }
        Task {
            guard await saveBirth(), await saveAmbassador() else {
                saving = false
                return
            }
            // The Terms agreed before the step is left (§962, D15): the
            // tick sent with the version owed, as the card's Continue does.
            if termsOwed {
                guard await model.acceptTerms() else {
                    saving = false
                    return
                }
            }
            do {
                try await model.api.setMe(name: n, handle: h, avatar: nil)
            } catch {
                saving = false
                let sentence = SocialModel.sentence(error, else: "Could not save that")
                if sentence.lowercased().contains("taken") {
                    handleNote = sentence
                    handleBad = true
                } else {
                    model.nowPlaying.say(sentence)
                }
                return
            }
            if editing { await saveInterests() }
            let placeSaved = await placeTask.value
            await you.loadProfile()
            you.meChanged()
            saving = false
            if !placeSaved {
                model.nowPlaying.say("Could not save where you are")
            } else if editing {
                model.nowPlaying.say("Saved")
            }
            if editing {
                dismiss()
            } else {
                model.entry = .interests
            }
        }
    }

    /// Written only if touched (`identityIntDirty`): the chips shown, and
    /// typed topics added to the stored ones - never in place of them; if
    /// the stored list cannot be read, typed ones are shown but not added.
    private func saveInterests() async {
        guard dirty else { return }
        // An older server knows the five only, by their older name.
        let key = you.profile?.interestsLimit == nil ? "profile_interests" : "chosen_interests"
        var body: [String: Any] = [key: picked]
        if !typed.isEmpty {
            var kept = you.prefs?.topics
            if kept == nil { kept = (try? await model.api.preferences())?.topics }
            if let kept {
                let have = Set(kept.map { $0.lowercased() })
                body["topics"] = kept + typed.filter { !have.contains($0.lowercased()) }
            }
        }
        _ = await you.savePreference(body)
    }

    /// "Skip for now": refused while the name is missing; otherwise the
    /// name goes on the account and the interests come next.
    private func skip() {
        let n = name.trimmingCharacters(in: .whitespacesAndNewlines)
        if n.isEmpty || (birthOwed && !birthSet) || (termsOwed && !termsTicked) {
            nameMissing = n.isEmpty
            termsMissing = termsOwed && !termsTicked
            asking = true
            return
        }
        Task {
            // The date of birth is not skipped (§950): it is the one answer
            // the activation step requires. Nor are owed Terms (§962).
            guard await saveBirth() else { return }
            if termsOwed { guard await model.acceptTerms() else { return } }
            // A failed save is said and the step stays (`skipIdentity`).
            do {
                try await model.api.updateAccount(["display_name": n])
            } catch {
                model.nowPlaying.say(SocialModel.sentence(error, else: "Could not save that"))
                return
            }
            // "Skip for now" skips the code too: a wrong one never blocks it.
            model.entry = .interests
        }
    }

    private func closeRequired() {
        asking = false
        Task { @MainActor in
            try? await Task.sleep(nanoseconds: 100_000_000)
            focus = .name
        }
    }

    /// On this screen the picture is saved with the fields' name and handle.
    private func savePicture(_ url: String) {
        let n = name.trimmingCharacters(in: .whitespacesAndNewlines)
        let h = Self.cleanHandle(handle)
        guard !n.isEmpty, h.count >= 3 else {
            handleNote = "A name and a handle first \u{2014} then the photo."
            handleBad = true
            return
        }
        // Shown at once, developing, with "Checking photo…" under it until
        // the image check answers (§645).
        pendingAvatar = url
        checkingPhoto = true
        develop()
        Task {
            if let refusal = await you.saveAvatar(url, name: n, handle: h) {
                // Refused: the old one develops back and the line says why.
                pendingAvatar = nil
                checkingPhoto = false
                develop()
                model.nowPlaying.say(refusal)
            } else {
                // Saved: the server's copy takes over without developing
                // again.
                checkingPhoto = false
                var still = Transaction()
                still.disablesAnimations = true
                withTransaction(still) { pendingAvatar = nil }
                model.nowPlaying.say("Picture saved")
            }
        }
    }

    /// The picture develops like a print: soft, a little large, faint, then
    /// sharp (320 ms `--ease-out`). Nothing moves with Reduce Motion.
    private func develop() {
        guard !reduceMotion else { return }
        var still = Transaction()
        still.disablesAnimations = true
        withTransaction(still) { developing = true }
        DispatchQueue.main.async {
            withAnimation(Motion.easeOut(Motion.Dur.photoDevelop)) { developing = false }
        }
    }
}

/// "Please fill out required fields before continuing" (`#identityReqPop`).
struct RequiredPopup: View {
    let close: () -> Void

    var body: some View {
        ZStack {
            Color(hex: 0x0A0810).opacity(0.55)
                .ignoresSafeArea()
                .onTapGesture { close() }
            Text("Please fill out required fields before continuing")
                .font(FAMFont.body(15))
                .foregroundStyle(FAMColor.text)
                .lineSpacing(6)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.top, 28)
                .padding(.leading, 20)
                .padding(.trailing, 46)
                .padding(.bottom, 24)
                .background(FAMColor.surface, in: RoundedRectangle(cornerRadius: 16))
                .overlay(RoundedRectangle(cornerRadius: 16).stroke(FAMColor.borderStrong))
                .overlay(alignment: .topTrailing) {
                    Button(action: close) {
                        WebIcon(path: Icons.close, size: 14, line: 2.4)
                            .foregroundStyle(FAMColor.textMuted)
                            .frame(width: 36, height: 36)
                    }
                    .buttonStyle(.press)
                    .padding(8)
                    .accessibilityLabel("Close")
                }
                .shadow(color: .black.opacity(0.45), radius: 20, y: 18)
                .frame(maxWidth: 340)
                .padding(.horizontal, 16)
        }
        .transition(.opacity)
    }
}

// MARK: - Changing the password (`changePassword`)

@MainActor
enum PasswordChange {
    /// The row's words (§571, the web's `passwordSettingsRow`): "Set a
    /// password" whenever `/api/account` says there is none; otherwise, or
    /// before the answer is in, "Change password".
    static func label(_ account: AccountInfo?) -> String {
        account?.hasPassword == false ? "Set a password" : "Change password"
    }

    /// The row's tap: the first-password flow directly when there is none,
    /// else `start`, which asks the server before choosing.
    static func open(model: AppModel, account: AccountInfo?, ask: Binding<TextAsk?>) {
        if account?.hasPassword == false {
            askFirst(model: model, ask: ask)
        } else {
            start(model: model, ask: ask)
        }
    }

    /// "Set a password" (`setFirstPassword`).
    static func askFirst(model: AppModel, ask: Binding<TextAsk?>) {
        ask.wrappedValue = TextAsk(title: "Set a password", placeholder: "at least 8 characters",
                                   button: "Set", secure: true) { new in
            PasswordChange.setFirst(model: model, new)
        }
    }

    /// An account with no password sets a first one; otherwise the current
    /// one, then the new - and every device is signed out, this one too,
    /// as on the web.
    static func start(model: AppModel, ask: Binding<TextAsk?>) {
        Task {
            let info = try? await model.api.account()
            if info?.hasPassword == false {
                askFirst(model: model, ask: ask)
            } else {
                ask.wrappedValue = TextAsk(title: "Current password", placeholder: "",
                                           button: "Next", secure: true) { current in
                    ask.wrappedValue = TextAsk(title: "New password", placeholder: "at least 8 characters",
                                               button: "Change", secure: true) { new in
                        PasswordChange.change(model: model, current: current, new: new)
                    }
                }
            }
        }
    }

    private static func setFirst(model: AppModel, _ new: String) {
        guard new.count >= 8 else {
            model.nowPlaying.say("Use at least 8 characters for your password.")
            return
        }
        guard new.count <= 1024 else {
            model.nowPlaying.say("That password is too long.")
            return
        }
        Task {
            do {
                try await model.api.setPassword(new)
                model.nowPlaying.say("Password set")
                await model.you.loadAccount()
            } catch {
                model.nowPlaying.say(SocialModel.sentence(error, else: "That did not work"))
            }
        }
    }

    private static func change(model: AppModel, current: String, new: String) {
        Task {
            do {
                // The web's words (`askCurrentPassword`); the server has
                // signed this device out too, so it lands on the front door.
                let still = try await model.changePassword(current: current, new: new)
                model.nowPlaying.say("Password changed \u{2014} other devices signed out")
                if still { await model.you.loadAccount() }
            } catch {
                model.nowPlaying.say(SocialModel.sentence(error, else: "That did not work"))
            }
        }
    }
}

// MARK: - Where you are, in one box

/// What "Where you are"'s one box holds: the words in it, and the place
/// they stand for when they came from the saved place or from an option.
/// The server still keeps a city, a region and a country (`preferences
/// .Location`: the ranker reads the first two and ignores the third), so
/// this is what turns one line back into the three.
struct PlaceDraft: Equatable {
    var text = ""
    /// The place `heldText` was written from: the saved one, or an option
    /// picked. It is what gets saved while the words are still those.
    private var held: PlaceInfo?
    private var heldText = ""

    init() {}

    init(saved: PlaceInfo?) {
        guard let saved else { return }
        let line = Self.line(saved)
        guard !line.isEmpty else { return }
        text = line
        held = saved
        heldText = line
    }

    /// "Huntington Beach, California, United States"; empty parts drop out.
    static func line(_ p: PlaceInfo) -> String {
        [p.city, p.region, p.country].compactMap { $0 }
            .map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
            .filter { !$0.isEmpty }
            .joined(separator: ", ")
    }

    private var typed: String { text.trimmingCharacters(in: .whitespacesAndNewlines) }

    /// The words are still the place they were filled from, so there is
    /// nothing to look up.
    var settled: Bool { held != nil && typed == heldText }

    mutating func pick(_ option: PlaceInfo) {
        let line = Self.line(option)
        text = line
        held = option
        heldText = line
    }

    /// The three fields the server saves. A place picked or left as it was
    /// goes as it is held; anything else typed is cut at its commas - town,
    /// region, country - so a place the list did not offer is still saved
    /// (a plain "Huntington Beach" is the city); an empty box clears it.
    var fields: [String: Any] {
        if typed.isEmpty { return ["city": "", "region": "", "country": ""] }
        if settled, let held {
            return ["city": (held.city ?? "").trimmingCharacters(in: .whitespacesAndNewlines),
                    "region": (held.region ?? "").trimmingCharacters(in: .whitespacesAndNewlines),
                    "country": (held.country ?? "").trimmingCharacters(in: .whitespacesAndNewlines)]
        }
        let parts = typed.split(separator: ",")
            .map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }
            .filter { !$0.isEmpty }
        return ["city": parts.first ?? "",
                "region": parts.count > 1 ? parts[1] : "",
                "country": parts.count > 2 ? parts[2...].joined(separator: ", ") : ""]
    }
}

/// The box and its options: from two letters, 250 ms after the last one,
/// the places the server's catalogue offers for them (`/api/places/suggest`)
/// are listed under the box, and a tap fills it. No options is not an
/// error: the words typed are what is saved.
struct PlaceField: View {
    @EnvironmentObject private var model: AppModel
    @Binding var place: PlaceDraft
    /// Return, as every field on these screens: the screen's own button.
    let onReturn: () -> Void
    @State private var options: [PlaceInfo] = []

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            TextField("", text: $place.text, prompt: Text("City or town").foregroundColor(FAMColor.textFaint))
                .textInputAutocapitalization(.words)
                .autocorrectionDisabled()
                .onSubmit(onReturn)
                .youInput()
                .task(id: place.text) { await lookUp() }
            if !options.isEmpty {
                VStack(spacing: 0) {
                    ForEach(Array(options.enumerated()), id: \.offset) { n, option in
                        if n > 0 { Rectangle().fill(FAMColor.border).frame(height: 1) }
                        Button {
                            place.pick(option)
                            options = []
                        } label: {
                            row(option)
                        }
                        .buttonStyle(.press)
                    }
                }
                .background(FAMColor.surface, in: RoundedRectangle(cornerRadius: 10))
                .overlay(RoundedRectangle(cornerRadius: 10).stroke(FAMColor.border))
                .accessibilityElement(children: .contain)
                .accessibilityLabel("Places")
            }
        }
    }

    /// The town, then where it is, smaller: "Huntington Beach" over
    /// "California, United States".
    private func row(_ option: PlaceInfo) -> some View {
        let town = (option.city ?? "").isEmpty ? PlaceDraft.line(option) : (option.city ?? "")
        let rest = [option.region, option.country].compactMap { $0 }.filter { !$0.isEmpty }
            .joined(separator: ", ")
        return VStack(alignment: .leading, spacing: 2) {
            Text(town)
                .font(FAMFont.body(13, .semibold))
                .foregroundStyle(FAMColor.text)
            if !rest.isEmpty && !(option.city ?? "").isEmpty {
                Text(rest)
                    .font(FAMFont.body(11))
                    .foregroundStyle(FAMColor.textMuted)
            }
        }
        .multilineTextAlignment(.leading)
        .frame(maxWidth: .infinity, minHeight: 42, alignment: .leading)
        .padding(.horizontal, 12)
        .padding(.vertical, 5)
        .contentShape(Rectangle())
    }

    private func lookUp() async {
        let words = place.text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard words.count >= 2, !place.settled else {
            options = []
            return
        }
        try? await Task.sleep(nanoseconds: 250_000_000)
        if Task.isCancelled { return }
        let found = (try? await model.api.placeSuggestions(words)) ?? []
        // An answer to letters since typed over is not shown.
        if Task.isCancelled { return }
        options = found
    }
}

// MARK: - Where you are (`screen-location`)

/// Its own screen with an X and Save, opened from Settings, going back to
/// where it was opened from. The web's words, the note under the box
/// included (the owner's call over Q6).
struct LocationView: View {
    @EnvironmentObject private var model: AppModel
    @EnvironmentObject private var you: YouModel
    @Environment(\.dismiss) private var dismiss
    @State private var place = PlaceDraft()
    @State private var saving = false

    var body: some View {
        VStack(spacing: 0) {
            HStack {
                Spacer()
                CloseCircle(label: "Close") { dismiss() }
            }
            .padding(.horizontal, 16)
            .padding(.top, 14)
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    Text("Where you are")
                        .font(FAMFont.heading(20, .semibold))
                        .foregroundStyle(FAMColor.text)
                    Text("So we can offer you episodes about where you live. It shows on your profile.")
                        .font(FAMFont.body(13))
                        .foregroundStyle(FAMColor.textMuted)
                        .lineSpacing(5)
                        .fixedSize(horizontal: false, vertical: true)
                        .padding(.top, 14)
                        .padding(.bottom, 26)
                    // One box (the testers' note): type the town, pick it
                    // from the options under it.
                    FieldLabel(text: "City or town")
                    PlaceField(place: $place) { if !saving { save() } }
                        .padding(.bottom, 13)
                    // The web's note, word for word (`#locNote`, the owner's call).
                    Text("Only you can see this.")
                        .font(FAMFont.body(10.5))
                        .foregroundStyle(FAMColor.textFaint)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .padding(.horizontal, 40)
                .padding(.top, 18)
            }
            .scrollDismissesKeyboard(.interactively)
            EntryDock {
                EntryButton(label: "Save", working: saving) { save() }
            }
        }
        .background(FAMColor.background.ignoresSafeArea())
        .overlay(alignment: .bottom) { ToastView().padding(.bottom, 96) }
        .task {
            await you.loadPrefs()
            place = PlaceDraft(saved: you.prefs?.location)
        }
    }

    private func save() {
        saving = true
        let body = place.fields
        Task {
            let ok = await you.savePreference(body)
            saving = false
            model.nowPlaying.say(ok ? "Saved" : "Could not save that")
            // Closed either way, as the web's `saveLocation` closes it.
            dismiss()
            if ok { await you.loadProfile() }
        }
    }
}

// MARK: - The follow step (`screen-intro`: from Settings, and the first run)

/// Something followed: a subject off the tree (its label is its id), an
/// entry of the old A to Z list, or words somebody typed.
struct ChosenTopic: Hashable {
    let id: String
    let label: String
}

/// A label the tree offers and what it is under, for the search
/// (`followLabels`): a subject under its general topic, the rest under
/// their subject.
struct FollowListed: Hashable {
    let label: String
    let under: String
}

/// "What topics do you want to follow?" (§696, `rule:follow-topics`; it
/// replaced §142's A to Z list). Two pages on one screen, as the web's
/// `screen-intro`: the eight general topics, then "Get specific" - a
/// section per chosen one whose chips are the tree's subjects under it
/// (`/api/follow/tree`, the server's order); a subject's first tap follows
/// it and opens a drawer of everything beneath, with a box that narrows
/// them or follows what is typed. The search above both pages finds across
/// the whole tree and follows anything typed. The Made for you row these
/// choices lead with is drawn in the dock as they are made
/// (`/api/follow/preview`). From Settings: an X that keeps nothing, and
/// Save. On the first run: "Start listening" and "Skip for now", then the
/// app - and what was chosen becomes a first mix (`/api/follow/mix`).
struct InterestsView: View {
    enum Mode { case settings, firstRun }

    /// How many of a general topic's subjects are drawn before "More"
    /// (`FOLLOW_FIRST`), and of a drawer's before it says how many more
    /// (`FOLLOW_LEAVES`).
    static let firstSubjects = 9
    static let firstLeaves = 16

    let mode: Mode
    @EnvironmentObject private var model: AppModel
    @EnvironmentObject private var you: YouModel
    @Environment(\.dismiss) private var dismiss
    /// The general topics chosen (`introSelection`): "sports", "tech", ...
    @State private var facets: [String] = []
    /// Everything followed (`chosenTopics`), saved as a list of ids.
    @State private var chosen: [ChosenTopic] = []
    /// The offered tree, or nil until it has arrived (`FOLLOW_TREE`).
    @State private var tree: FollowTree?
    @State private var treeFailed = false
    /// 1 the general topics, 2 each chosen one opened (`followPage`).
    @State private var page = 1
    /// Which subject's drawer is open in each general topic (`followOpen`).
    @State private var open: [String: String] = [:]
    /// A section showing all its subjects (`followAll`).
    @State private var showAll: Set<String> = []
    /// What is typed in each open drawer's box, by general topic.
    @State private var filters: [String: String] = [:]
    @State private var search = ""
    @State private var loaded = false
    /// The stored choices were read: an editor that never read them must
    /// not save an empty list over them.
    @State private var prefsRead = false
    @State private var saving = false
    /// The Made for you row for what is ticked; nil while nothing is.
    @State private var preview: [Tile]?
    @State private var previewTask: Task<Void, Never>?

    private var fromSettings: Bool { mode == .settings }

    var body: some View {
        VStack(spacing: 0) {
            if fromSettings {
                HStack {
                    Spacer()
                    CloseCircle(label: "Back to Settings") { dismiss() }
                }
                .padding(.horizontal, 16)
                .padding(.top, 14)
            } else {
                StepMarks(step: 3)
            }
            ScrollViewReader { proxy in
                ScrollView {
                    VStack(alignment: .leading, spacing: 0) {
                        Color.clear.frame(height: 0).id("followTop")
                        Text(page == 2 ? "Get specific" : "What topics do you want to follow?")
                            .font(FAMFont.heading(20, .semibold))
                            .foregroundStyle(FAMColor.text)
                            .fixedSize(horizontal: false, vertical: true)
                        Text(subLine)
                            .font(FAMFont.body(11.5))
                            .foregroundStyle(FAMColor.textMuted)
                            .fixedSize(horizontal: false, vertical: true)
                            .padding(.top, 8)
                        TextField("", text: $search,
                                  prompt: Text("Search, or type any topic").foregroundColor(FAMColor.textFaint))
                            .textInputAutocapitalization(.never)
                            .submitLabel(.done)
                            .onSubmit { addSearchTyped() }
                            .youInput()
                            .padding(.top, 14)
                            .padding(.bottom, 4)
                            .accessibilityLabel("Search, or type any topic to follow")
                        found
                        if !chosen.isEmpty { tray }
                        Text(pickedLine)
                            .font(FAMFont.mono(9.5))
                            .tracking(0.5)
                            .foregroundStyle(FAMColor.copper)
                            .frame(minHeight: 12)
                            .padding(.top, 6)
                            .padding(.bottom, 2)
                        pageBody
                        Text("Saved to your account, so they follow you to any device.")
                            .font(FAMFont.body(11.5))
                            .foregroundStyle(FAMColor.textFaint)
                            .fixedSize(horizontal: false, vertical: true)
                            .padding(.top, 16)
                    }
                    .padding(.horizontal, 40)
                    .padding(.top, fromSettings ? 18 : 30)
                    .padding(.bottom, 24)
                }
                .scrollDismissesKeyboard(.interactively)
                // The second page opens at its top (`scroller.scrollTop = 0`).
                .onChange(of: page) { _, _ in proxy.scrollTo("followTop", anchor: .top) }
            }
            dock
        }
        .background(FAMColor.background.ignoresSafeArea())
        .overlay(alignment: .bottom) { ToastView().padding(.bottom, 96) }
        .task { await load() }
        // The row is asked for again on every change (`paintFollowPreview`).
        .onChange(of: chosen) { _, _ in paintPreview() }
        .onChange(of: facets) { _, _ in paintPreview() }
        .onDisappear { previewTask?.cancel() }
    }

    /// `#introSub`.
    private var subLine: String {
        if page == 2 { return "Tap a subject to follow it and see what is under it." }
        return fromSettings ? "Tap a topic to follow or unfollow it, or type your own."
                            : "Pick a few to start. Next, you make each one yours."
    }

    /// `#introPicked`: "Following 3 topics".
    private var pickedLine: String {
        let n = chosen.count
        if n == 0 { return "" }
        return n == 1 ? "Following 1 topic" : "Following \(n) topics"
    }

    private var term: String { search.trimmingCharacters(in: .whitespacesAndNewlines) }

    // MARK: What is followed

    /// Whether this label is followed, whatever its capitals (`followsLabel`).
    private func follows(_ label: String) -> Bool {
        let want = label.lowercased()
        return chosen.contains { $0.label.lowercased() == want || $0.id.lowercased() == want }
    }

    /// `setFollowLabel`: a tree label is stored as the topic itself.
    private func setFollow(_ label: String, _ on: Bool) {
        let want = label.lowercased()
        chosen.removeAll { $0.label.lowercased() == want || $0.id.lowercased() == want }
        if on {
            chosen.append(ChosenTopic(id: label, label: label))
        } else {
            closeDrawer(label)
        }
    }

    /// An unfollowed subject's drawer shuts with it, wherever it was taken
    /// off (§697: its chip stayed "open", so the next tap did nothing to see).
    private func closeDrawer(_ label: String) {
        let want = label.lowercased()
        for (world, opened) in open where opened.lowercased() == want {
            open[world] = nil
        }
    }

    /// Every label the tree offers (`followLabels`), once each.
    private var listed: [FollowListed] {
        var out: [FollowListed] = []
        var seen: Set<String> = []
        for world in tree?.worlds ?? [] {
            for sub in world.subtopics ?? [] {
                if seen.insert(sub.label.lowercased()).inserted {
                    out.append(FollowListed(label: sub.label, under: world.label))
                }
                for leaf in sub.more ?? [] where seen.insert(leaf.label.lowercased()).inserted {
                    out.append(FollowListed(label: leaf.label, under: sub.label))
                }
            }
        }
        return out
    }

    /// Whatever is typed, followed as it is - or as the listed subject of
    /// that name, when there is one (`followTyped`).
    private func followTyped(_ raw: String) {
        let want = raw.lowercased()
        let match = listed.first { $0.label.lowercased() == want }
        if follows(match?.label ?? raw) { return }
        if let match {
            setFollow(match.label, true)
        } else {
            chosen.append(ChosenTopic(id: raw, label: raw))
        }
    }

    // MARK: The search across the whole tree (`renderTopicCatalog`)

    /// What starts with the words first, then what holds them: eight at most.
    private func matches(_ all: [FollowListed], _ want: String) -> [FollowListed] {
        let starts = all.filter { $0.label.lowercased().hasPrefix(want) }
        let holds = all.filter {
            let label = $0.label.lowercased()
            return !label.hasPrefix(want) && label.contains(want)
        }
        return Array((starts + holds).prefix(8))
    }

    @ViewBuilder private var found: some View {
        let raw = term
        if !raw.isEmpty {
            let all = listed
            let want = raw.lowercased()
            let exact = all.contains { $0.label.lowercased() == want }
            // "Follow <what they typed>", when it is not listed or followed
            // already: what a person can follow is not limited to the list.
            if !exact && !follows(raw) { typedRow(raw) }
            ForEach(Array(matches(all, want).enumerated()), id: \.offset) { _, row in
                foundRow(row)
            }
        }
    }

    /// `.cat-add-typed`: the dashed (+) and "Follow <words>".
    private func typedRow(_ raw: String) -> some View {
        Button { addSearchTyped() } label: {
            HStack(spacing: 11) {
                WebIcon(path: Icons.plus, size: 23, line: 1.6)
                    .foregroundStyle(FAMColor.textMuted)
                    .frame(width: 46, height: 46)
                    .overlay(RoundedRectangle(cornerRadius: 13)
                        .stroke(FAMColor.borderStrong, style: StrokeStyle(lineWidth: 1, dash: [3, 3])))
                (Text("Follow ") + Text(raw).bold().foregroundColor(FAMColor.text))
                    .font(FAMFont.body(12.5))
                    .foregroundStyle(FAMColor.textMuted)
                    .multilineTextAlignment(.leading)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 0)
            }
            .padding(.vertical, 12)
            .padding(.horizontal, 4)
            .contentShape(Rectangle())
        }
        .buttonStyle(.press)
    }

    /// `.cat-row`: the name, what it is under, and the 28 pt copper (+) -
    /// sage ✓ once followed. The whole row toggles.
    private func foundRow(_ row: FollowListed) -> some View {
        let on = follows(row.label)
        return Button { setFollow(row.label, !on) } label: {
            HStack(spacing: 13) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(row.label)
                        .font(FAMFont.body(14, .bold))
                        .foregroundStyle(FAMColor.text)
                        .multilineTextAlignment(.leading)
                        .fixedSize(horizontal: false, vertical: true)
                    Text(row.under)
                        .font(FAMFont.body(11))
                        .foregroundStyle(FAMColor.textMuted)
                        .multilineTextAlignment(.leading)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                WebIcon(path: on ? YouIcons.check : Icons.plus, size: 13, line: 3)
                    .foregroundStyle(FAMColor.ink)
                    .frame(width: 28, height: 28)
                    .background(on ? FAMColor.sage : FAMColor.copper, in: Circle())
            }
            .padding(.vertical, 10)
            .padding(.horizontal, 2)
            .contentShape(Rectangle())
        }
        .buttonStyle(.press)
        .accessibilityLabel(row.label + ", " + row.under)
        .accessibilityValue(on ? "Following" : "")
    }

    /// The search's words as a topic of their own (`addTypedInterest`): the
    /// row above the results, and the keyboard's return.
    private func addSearchTyped() {
        let raw = term
        guard !raw.isEmpty else { return }
        followTyped(raw)
        search = ""
    }

    // MARK: Everything followed (`#followFollowing`)

    /// `.intro-facet`: copper, 30 tall (a floor), the name and a small X
    /// that takes it off.
    private var tray: some View {
        WrapRow(spacing: 7) {
            ForEach(chosen, id: \.self) { topic in
                Button { unfollow(topic) } label: {
                    HStack(spacing: 6) {
                        Text(topic.label)
                            .font(FAMFont.body(12, .semibold))
                            .multilineTextAlignment(.leading)
                            .fixedSize(horizontal: false, vertical: true)
                        WebIcon(path: Icons.close, size: 10, line: 3)
                    }
                    .foregroundStyle(FAMColor.ink)
                    .padding(.leading, 13)
                    .padding(.trailing, 11)
                    .padding(.vertical, 5)
                    .frame(minHeight: 30)
                    .background(FAMColor.copper, in: RoundedRectangle(cornerRadius: 15))
                }
                .buttonStyle(.press)
                .accessibilityLabel("Unfollow " + topic.label)
            }
        }
        .padding(.top, 10)
    }

    /// `removeFollowed`.
    private func unfollow(_ topic: ChosenTopic) {
        closeDrawer(topic.label)
        chosen.removeAll { $0.id == topic.id }
    }

    // MARK: The two pages (`renderFollowBody`)

    @ViewBuilder private var pageBody: some View {
        if let worlds = tree?.worlds, !worlds.isEmpty {
            if page == 2 {
                sections(worlds)
            } else {
                worldGrid(worlds)
            }
        } else {
            Text(treeFailed ? "Topics could not load. You can still type your own above."
                            : "Loading topics\u{2026}")
                .font(FAMFont.body(11.5))
                .foregroundStyle(FAMColor.textFaint)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.vertical, 18)
        }
    }

    /// `.fw-worlds`: the general topics, two to a row.
    private func worldGrid(_ worlds: [FollowWorld]) -> some View {
        VStack(spacing: 10) {
            ForEach(Array(stride(from: 0, to: worlds.count, by: 2)), id: \.self) { i in
                HStack(alignment: .top, spacing: 10) {
                    worldCard(worlds[i])
                    if i + 1 < worlds.count {
                        worldCard(worlds[i + 1])
                    } else {
                        Color.clear.frame(maxWidth: .infinity).frame(height: 1)
                    }
                }
                // Both cards of a row as tall as the taller one's words.
                .fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(.top, 14)
    }

    /// `.fw-world`: 78 tall (a floor), radius 16, its own colour, the name
    /// Bricolage 16 semibold at the bottom left; chosen, a copper ring and
    /// the tick top right.
    private func worldCard(_ world: FollowWorld) -> some View {
        let on = facets.contains(world.id)
        return Button { toggleWorld(world.id) } label: {
            Text(world.label)
                .font(FAMFont.heading(16, .semibold))
                .foregroundStyle(FollowHues.cream)
                .multilineTextAlignment(.leading)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.leading, 13)
                // The web's 34 px is room a browser lets a long word run
                // into; Text would break "entertainment" by the letter
                // (build 13's second audit). The tick is top right, the
                // label bottom left.
                .padding(.trailing, 13)
                .padding(.vertical, 12)
                .frame(maxWidth: .infinity, minHeight: 78, maxHeight: .infinity, alignment: .bottomLeading)
                .background(FollowHues.world(world.id), in: RoundedRectangle(cornerRadius: 16))
                .overlay(alignment: .topTrailing) {
                    WebIcon(path: Icons.check, size: 12, line: 3.2)
                        .foregroundStyle(FollowHues.tickInk)
                        .frame(width: 22, height: 22)
                        .background(FollowHues.cream, in: Circle())
                        .padding(9)
                        .opacity(on ? 1 : 0)
                }
                // `box-shadow: 0 0 0 3px var(--bg), 0 0 0 5px var(--copper)`.
                .overlay(RoundedRectangle(cornerRadius: 20)
                    .stroke(FAMColor.copper, lineWidth: 2)
                    .padding(-4)
                    .opacity(on ? 1 : 0))
        }
        .buttonStyle(.press)
        .accessibilityAddTraits(on ? .isSelected : [])
    }

    /// `toggleFollowWorld`.
    private func toggleWorld(_ id: String) {
        if facets.contains(id) {
            facets.removeAll { $0 == id }
        } else {
            facets.append(id)
        }
    }

    /// "Get specific": a section per chosen general topic.
    @ViewBuilder private func sections(_ worlds: [FollowWorld]) -> some View {
        let picked = worlds.filter { facets.contains($0.id) }
        if picked.isEmpty {
            Text("Pick a general topic first, or type any topic above.")
                .font(FAMFont.body(11.5))
                .foregroundStyle(FAMColor.textFaint)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.vertical, 18)
        } else {
            ForEach(picked) { world in
                section(world)
            }
        }
    }

    /// The first few subjects, and any past them that is open or followed.
    private func shownSubjects(_ subs: [FollowSubject], opened: String?, all: Bool) -> [FollowSubject] {
        if all { return subs }
        var shown = Array(subs.prefix(Self.firstSubjects))
        for sub in subs.dropFirst(Self.firstSubjects) where sub.label == opened || follows(sub.label) {
            shown.append(sub)
        }
        return shown
    }

    /// `.fw-sec`: the general topic's name, its subjects as chips in the
    /// server's order, "More" when there are more, and the open subject's
    /// drawer under them.
    private func section(_ world: FollowWorld) -> some View {
        let subs = world.subtopics ?? []
        let opened = open[world.id]
        let all = showAll.contains(world.id)
        let shown = shownSubjects(subs, opened: opened, all: all)
        let drawerOf = subs.first { $0.label == opened }
        return VStack(alignment: .leading, spacing: 0) {
            Text(world.label)
                .monoLabel(10, color: FAMColor.copper, tracking: 1.4)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.horizontal, 2)
                .padding(.bottom, 9)
            WrapRow(spacing: 8) {
                ForEach(Array(shown.enumerated()), id: \.offset) { _, sub in
                    FollowChip(label: sub.label, on: follows(sub.label), open: sub.label == opened) {
                        tapSubject(world.id, sub.label)
                    }
                    .accessibilityHint(subjectHint(open: sub.label == opened))
                }
                if !all && subs.count > shown.count {
                    FollowChip(label: "More \u{203A}", ghost: true) { showAll.insert(world.id) }
                }
            }
            if let drawerOf {
                drawer(world.id, drawerOf)
            }
        }
        .padding(.top, 18)
    }

    private func subjectHint(open: Bool) -> String {
        open ? "Unfollows it and closes what is under it" : "Follows it and shows what is under it"
    }

    /// A subject's chip (`tapFollowSubject`): the first tap follows it and
    /// opens what is under it; a tap on the open one unfollows it and
    /// closes; a tap on a followed one that is closed only opens it.
    private func tapSubject(_ world: String, _ label: String) {
        if open[world] == label {
            setFollow(label, false)
            open[world] = nil
        } else {
            if !follows(label) { setFollow(label, true) }
            open[world] = label
        }
        filters[world] = nil
    }

    private func filter(_ world: String) -> Binding<String> {
        Binding(get: { filters[world] ?? "" }, set: { filters[world] = $0 })
    }

    /// `.fw-drop`: everything under the open subject (`paintFollowLeaves`),
    /// narrowed by what is typed in its box; followed ones first. Sixteen
    /// until something is typed, then forty.
    private func drawer(_ world: String, _ sub: FollowSubject) -> some View {
        let raw = (filters[world] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        let want = raw.lowercased()
        let all = sub.more ?? []
        let narrowed = want.isEmpty ? all : all.filter { $0.label.lowercased().contains(want) }
        let mine = narrowed.filter { follows($0.label) }
        let rest = narrowed.filter { !follows($0.label) }
        let shown = Array((mine + rest).prefix(want.isEmpty ? Self.firstLeaves : 40))
        let exact = all.contains { $0.label.lowercased() == want }
        let canAdd = !raw.isEmpty && !exact && !follows(raw)
        let more = want.isEmpty ? narrowed.count - shown.count : 0
        return VStack(alignment: .leading, spacing: 0) {
            Text("Under " + sub.label)
                .font(FAMFont.body(12, .semibold))
                .foregroundStyle(FAMColor.textMuted)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.horizontal, 2)
                .padding(.bottom, 8)
            TextField("", text: filter(world),
                      prompt: Text("Type a team or topic").foregroundColor(FAMColor.textFaint))
                .textInputAutocapitalization(.never)
                .submitLabel(.done)
                .onSubmit { addTyped(in: world) }
                .youInput()
                .padding(.bottom, 10)
                .accessibilityLabel("Type a team or topic under " + sub.label)
            WrapRow(spacing: 8) {
                ForEach(Array(shown.enumerated()), id: \.offset) { _, leaf in
                    FollowChip(label: leaf.label, on: follows(leaf.label), leaf: true) {
                        setFollow(leaf.label, !follows(leaf.label))
                    }
                }
                if canAdd {
                    FollowChip(label: "Follow \u{201C}" + raw + "\u{201D} +", ghost: true) {
                        addTyped(in: world)
                    }
                } else if more > 0 {
                    drawerNote("\(more) more. Type to find one.")
                } else if shown.isEmpty {
                    drawerNote("Nothing listed under it yet. Type one to follow it.")
                }
            }
            .frame(maxWidth: .infinity, minHeight: 36, alignment: .leading)
        }
        .padding(12)
        .background(FAMColor.surface, in: RoundedRectangle(cornerRadius: 16))
        .overlay(RoundedRectangle(cornerRadius: 16).stroke(FAMColor.border))
        .padding(.top, 10)
        .padding(.bottom, 2)
    }

    /// `.fw-drop-empty`.
    private func drawerNote(_ words: String) -> some View {
        Text(words)
            .font(FAMFont.body(12))
            .foregroundStyle(FAMColor.textMuted)
            .multilineTextAlignment(.leading)
            .fixedSize(horizontal: false, vertical: true)
            .padding(2)
    }

    /// Whatever is typed in a drawer's box, followed (`addFollowTyped`):
    /// its "Follow <words> +" chip, and the keyboard's return.
    private func addTyped(in world: String) {
        let raw = (filters[world] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        guard !raw.isEmpty else { return }
        followTyped(raw)
        filters[world] = nil
    }

    // MARK: The row as it is chosen (`paintFollowPreview`)

    /// The Made for you row these choices lead with, asked of the server
    /// 120 ms after the last change: its own tiles, so the row drawn here
    /// is the row waiting inside. A later answer never overwrites a newer
    /// one (the older ask is cancelled); a failure leaves the row as it was.
    private func paintPreview() {
        previewTask?.cancel()
        let topics = chosen.map(\.id)
        let worlds = facets
        if topics.isEmpty && worlds.isEmpty {
            preview = nil
            return
        }
        let api = model.api
        previewTask = Task {
            try? await Task.sleep(nanoseconds: 120_000_000)
            if Task.isCancelled { return }
            guard let tiles = try? await api.followPreview(interests: worlds, topics: topics) else { return }
            if Task.isCancelled { return }
            preview = tiles
        }
    }

    // MARK: The dock (`#introDockInterests`)

    /// "Next" while there is a second page to go to; otherwise the button
    /// finishes with whatever is followed (`introFinalLabel`).
    private var primaryLabel: String {
        if page == 1 && !facets.isEmpty { return "Next" }
        return fromSettings ? "Save" : "Start listening"
    }

    private var dock: some View {
        EntryDock {
            if let preview {
                FollowPreviewRow(tiles: preview)
            }
            EntryButton(label: primaryLabel, working: saving) { primary() }
            // "Skip for now" on the first page of the first run; "Back" on
            // the second page. Not on the first page from Settings: there
            // is nothing to skip past in an editor.
            if !(page == 1 && fromSettings) {
                Button { secondary() } label: {
                    Text(page == 2 ? "Back" : "Skip for now")
                        .monoLabel(10.5, color: FAMColor.textMuted, tracking: 0.63)
                        .frame(maxWidth: .infinity)
                        .padding(.top, 14)
                        .padding(.bottom, 2)
                        .contentShape(Rectangle())
                }
                .buttonStyle(.press)
                // Not while a save is on its way: Skip's empty save could
                // land after it and undo what was just followed.
                .disabled(saving)
            }
        }
    }

    /// `introPrimary`: the first page leads to the second while a general
    /// topic is chosen; otherwise it saves.
    private func primary() {
        if page == 1 && !facets.isEmpty {
            page = 2
            return
        }
        save()
    }

    /// `introSecondary`.
    private func secondary() {
        if page == 2 {
            page = 1
            return
        }
        skip()
    }

    /// Read again rather than trusted: this is an editor, and saving what
    /// it last happened to hold would overwrite a change from another
    /// device. The tree is asked beside it (`loadIntroCatalog`).
    private func load() async {
        guard !loaded else { return }
        loaded = true
        let api = model.api
        async let offered = try? await api.followTree()
        if let prefs = try? await api.preferences() {
            facets = prefs.interests ?? []
            var stored = (prefs.topicsChosen ?? []).map { ChosenTopic(id: $0.id, label: $0.label ?? $0.id) }
            // Anything followed while the stored list was on its way is kept.
            for topic in chosen where !stored.contains(where: {
                $0.id.lowercased() == topic.id.lowercased() || $0.label.lowercased() == topic.label.lowercased()
            }) {
                stored.append(topic)
            }
            chosen = stored
            prefsRead = true
        }
        if let got = await offered, !(got.worlds ?? []).isEmpty {
            tree = got
        } else {
            treeFailed = true
        }
    }

    /// `saveIntroFromSettings` and `finishIntro`: both vocabularies, as the
    /// web saves them, through the same preference call.
    private func save() {
        // Settings with the stored list never read: nothing is written
        // over it.
        if fromSettings && !prefsRead {
            model.nowPlaying.say("Could not save that")
            return
        }
        saving = true
        let topicIDs = chosen.map(\.id)
        var body: [String: Any] = ["interests": facets, "topics": topicIDs]
        if !fromSettings { body["intro_done"] = true }
        let api = model.api
        Task {
            let ok = await you.savePreference(body)
            saving = false
            if fromSettings {
                model.nowPlaying.say(ok ? "Saved" : "Could not save that")
                if ok {
                    await you.loadProfile()
                    dismiss()
                }
            } else {
                // What they chose becomes their first mix (§696), once the
                // choice is saved: the server reads the saved list, never
                // this screen's, and makes it only for a listener with no
                // mix. Asked once, here, and never from Settings or a skip.
                if !topicIDs.isEmpty {
                    Task { _ = try? await api.followMix() }
                }
                model.finishEntry()
            }
        }
    }

    /// Choosing nothing is an answer: the list cleared, then the app.
    private func skip() {
        Task {
            _ = await you.savePreference(["interests": [String](), "topics": [String](), "intro_done": true])
            model.finishEntry()
        }
    }
}

/// The date of birth on wheels (§962, D18): month, day and year, opening on
/// a year in the middle of FAM's audience rather than today - a calendar
/// that opens on today is the slowest way to enter a birth year. Nothing is
/// set until Done: an untouched picker is not an answer.
struct BirthWheelSheet: View {
    let done: (Date) -> Void
    @State private var day: Date

    /// How many years back the wheels open: the middle of the audience.
    static let openingAge = 30

    static func opening(now: Date = Date()) -> Date {
        Calendar.current.date(byAdding: .year, value: -openingAge, to: now) ?? now
    }

    init(start: Date, done: @escaping (Date) -> Void) {
        self.done = done
        _day = State(initialValue: start)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Date of birth").font(FAMFont.heading(19, .bold)).foregroundStyle(FAMColor.text)
            DatePicker("", selection: $day, in: ...Date(), displayedComponents: .date)
                .datePickerStyle(.wheel).labelsHidden().frame(maxWidth: .infinity)
            Button("Done") { done(day) }
                .buttonStyle(EntryButtonStyle(primary: true))
        }
        .padding(22)
        .background(Color(hex: 0x2A2733).ignoresSafeArea())
    }
}
