import SwiftUI
import UIKit

/// Sign up and log in, after the web's (`screen-auth`): a back row to the
/// welcome screen with the heading, the sub line, Apple and Google (iOS
/// only), mono labels over rounded fields, what went wrong above the
/// button, and the line that switches between the two.
///
/// **Sign up is the web's waitlist join** (decision 1, `signupGoesToWaitlist`):
/// every web sign-up goes to `/waitlist`, whose form asks for the email
/// alone (§606 took the password; §749 the terms box and the profile), and
/// carries the invite code a link brought (`referral_code`). The account is
/// put on the list and shown its place; the terms, the password and the
/// profile are the app's setup once let in. Log in is
/// the app's own form (`submitAuthForm`): its sentences are said before any
/// request, and the button is never greyed out.
struct AuthView: View {
    @EnvironmentObject private var model: AppModel

    /// Sign up (the join) when true, Log in when false.
    @State private var making: Bool
    /// Back to the welcome screen (`backToWelcome`).
    let back: () -> Void

    @State private var email = ""
    @State private var password = ""
    /// The join's optional phone number (§791), as typed.
    @State private var phone = ""
    @State private var showPassword = false
    @State private var working = false
    @State private var problem = ""
    /// A plain line under the log-in form ("That email is already on FAM…").
    @State private var note = ""
    /// "Forgot password?" is drawn only when this server can send the
    /// code (`/api/auth/reset`, §244), and only on Log in.
    @State private var resetAvailable = false
    @State private var resetting = false
    @FocusState private var field: Field?

    enum Field { case email, password, phone }

    init(making: Bool, back: @escaping () -> Void) {
        _making = State(initialValue: making)
        self.back = back
    }

    var body: some View {
        Group {
            if resetting {
                // Its back arrow is `backToWelcome()`, as the web's; its
                // "Remembered it? Log in" is the log-in form again.
                ResetPasswordView(initialEmail: email, back: { resetting = false },
                                  toWelcome: { resetting = false; back() })
            } else {
                form
            }
        }
        .task {
            if let status = try? await model.api.resetStatus() { resetAvailable = status.available }
        }
        .task(id: making) {
            // The address is focused as the form opens (`showAuthForm`).
            try? await Task.sleep(nanoseconds: 350_000_000)
            field = .email
        }
    }

    private var form: some View {
        VStack(spacing: 0) {
            // `/waitlist` has no title: the join has the way back and the
            // page's wordmark (`lead`); Log in keeps the app's title.
            YouBackRow(title: making ? "" : "Log in") { back() }
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    lead
                    ProviderButtons(making: making, problem: $problem, working: $working)
                        .padding(.top, 20)
                    orRule.padding(.top, 20)
                    if making { joinFields } else { loginFields }
                    switchLine
                }
                .padding(.horizontal, 22)
                .padding(.top, 6)
                .padding(.bottom, 30)
            }
            .scrollDismissesKeyboard(.interactively)
        }
        .doorDark()
    }

    // MARK: The top of the form

    @ViewBuilder
    private var lead: some View {
        if making {
            // The waitlist page's own words (`#landing`), under its wordmark.
            Wordmark(size: 26)
                .accessibilityLabel("FAM")
                .padding(.bottom, 12)
            Text("The social information network")
                .monoLabel(9)
            Text("Listen to everything you want to know about.")
                .font(FAMFont.heading(20, .semibold))
                .foregroundStyle(FAMColor.text)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 8)
            if !model.pendingReferral.isEmpty {
                Text("A friend saved you a spot.")
                    .font(FAMFont.body(13, .semibold))
                    .foregroundStyle(FAMColor.copper)
                    .padding(.top, 10)
            }
            SampleCarousel()
                .padding(.top, 14)
        } else {
            Text("Welcome back.")
                .font(FAMFont.body(13))
                .foregroundStyle(FAMColor.textMuted)
        }
    }

    private var orRule: some View {
        HStack(spacing: 10) {
            Rectangle().fill(FAMColor.border).frame(height: 1)
            Text("or").monoLabel(9)
            Rectangle().fill(FAMColor.border).frame(height: 1)
        }
    }

    // MARK: Sign up: the waitlist join (the email alone; §606, §749)

    private var joinFields: some View {
        VStack(alignment: .leading, spacing: 0) {
            // No visible labels on `/waitlist`: the fields say it (`aria-label`).
            // The email alone (§606, reversing §571): the password is the
            // first step once let in (`PasswordFirstView`).
            emailField(prompt: "Enter your email").padding(.top, 18)
            // `#joinPhone` and `#smsConsent` (§791, the owner 12.7: "an
            // email and an optional phone number").
            TextField("", text: $phone,
                      prompt: Text("Phone number (optional)").foregroundColor(FAMColor.textFaint))
                .keyboardType(.phonePad)
                .textContentType(.telephoneNumber)
                .focused($field, equals: .phone)
                .onChange(of: phone) { _, now in if now.count > 32 { phone = String(now.prefix(32)) } }
                .accessibilityLabel("Phone number, optional")
                .modifier(FieldBox())
                .padding(.top, 10)
            Text("By adding your number, you agree FAM may text you once, when you\u{2019}re let off the waitlist, with a link to claim your free month. Msg & data rates may apply. Reply STOP to opt out, HELP for help. See our [Privacy Policy](https://familiarize.net/privacy).")
                .font(FAMFont.body(11.5))
                .foregroundStyle(FAMColor.textFaint)
                .tint(FAMColor.copper)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 8)
            Button {
                Task { await join() }
            } label: {
                // `#joinBtn`: the words and the arrow after them.
                HStack(spacing: 8) {
                    Text("Join the waitlist")
                    WebIcon(path: Icons.arrowRight, size: 16, line: 2)
                }
            }
            .buttonStyle(EntryButtonStyle(primary: true))
            .disabled(working)
            .padding(.top, 22)
            // `#joinNote`: what went wrong, under the button.
            if !problem.isEmpty { problemLine }
            Button("What is FAM?") { openAbout() }
                .font(FAMFont.body(13, .bold))
                .foregroundStyle(FAMColor.copper)
                .buttonStyle(.press)
                .frame(maxWidth: .infinity)
                .padding(.top, 18)
        }
    }

    // MARK: Log in (`submitAuthForm`)

    private var loginFields: some View {
        VStack(alignment: .leading, spacing: 0) {
            label("Email").padding(.top, 18)
            emailField(prompt: "you@example.com")
            label("Password").padding(.top, 18)
            passwordField
            // `#authLetInNote` (§619).
            Text("Just off the waitlist? Open the link in your \u{201C}you\u{2019}re in\u{201D} email \u{2014} or type your email here and we\u{2019}ll send it again.")
                .font(FAMFont.body(12))
                .foregroundStyle(FAMColor.textMuted)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.top, 8)
            // What went wrong sits above the button (`#authError`).
            if !problem.isEmpty { problemLine }
            Button {
                Task { await logIn() }
            } label: {
                Text(working ? "Logging in\u{2026}" : "Log in")
            }
            .buttonStyle(EntryButtonStyle(primary: true))
            .disabled(working)
            .padding(.top, problem.isEmpty ? 22 : 10)
            if !note.isEmpty {
                Text(note)
                    .font(FAMFont.body(12))
                    .foregroundStyle(FAMColor.textMuted)
                    .lineSpacing(3)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.top, 12)
            }
            if resetAvailable {
                Button("Forgot password?") {
                    problem = ""
                    resetting = true
                }
                .font(FAMFont.body(13, .bold))
                .foregroundStyle(FAMColor.copper)
                .buttonStyle(.press)
                .frame(maxWidth: .infinity)
                .padding(.top, 18)
            }
        }
    }

    private func emailField(prompt: String) -> some View {
        TextField("", text: $email,
                  prompt: Text(prompt).foregroundColor(FAMColor.textFaint))
            .keyboardType(.emailAddress)
            // Remembered only on Log in: signing up is a new identity, so
            // nothing about the last one is offered (`autocomplete`).
            .textContentType(making ? nil : UITextContentType.username)
            .textInputAutocapitalization(.never)
            .autocorrectionDisabled()
            .focused($field, equals: .email)
            .submitLabel(.next)
            .onSubmit { field = making ? .phone : .password }
            .accessibilityLabel("Email")
            .modifier(FieldBox())
    }

    private var passwordField: some View {
        HStack {
            Group {
                if showPassword {
                    TextField("", text: $password,
                              prompt: Text(passwordPrompt).foregroundColor(FAMColor.textFaint))
                } else {
                    SecureField("", text: $password,
                                prompt: Text(passwordPrompt).foregroundColor(FAMColor.textFaint))
                }
            }
            // A new password on Sign up, so iOS offers a strong one.
            .textContentType(making ? .newPassword : .password)
            .accessibilityLabel("Password")
            .textInputAutocapitalization(.never)
            .autocorrectionDisabled()
            .focused($field, equals: .password)
            .submitLabel(.go)
            // `maxlength="1024"` on both forms: the field takes no more.
            .onChange(of: password) { _, typed in
                if typed.count > 1024 { password = String(typed.prefix(1024)) }
            }
            .onSubmit {
                if making { Task { await join() } } else { Task { await logIn() } }
            }
            Button { showPassword.toggle() } label: {
                Image(systemName: showPassword ? "eye.slash" : "eye")
                    .foregroundStyle(FAMColor.textMuted)
            }
            .accessibilityLabel(showPassword ? "Hide password" : "Show password")
            .accessibilityAddTraits(showPassword ? .isSelected : [])
        }
        .modifier(FieldBox())
    }

    /// The join's own words on Sign up; the app's form says "at least 8
    /// characters" on Log in too (`#authPassword`).
    private var passwordPrompt: String {
        making ? "Choose a password (at least 8 characters)" : "at least 8 characters"
    }

    private var problemLine: some View {
        Text(problem)
            .font(FAMFont.body(12.5))
            .foregroundStyle(FAMColor.coral)
            .fixedSize(horizontal: false, vertical: true)
            .padding(.top, 12)
    }

    /// Under the join, the waitlist page's `#toggleLogin` ("Already on the
    /// list? Sign in"); under Log in, the app's `#authSwitch` ("New to FAM?
    /// Sign up"), since the form above it is the app's.
    private var switchLine: some View {
        Button(making ? "Already on the list? Sign in" : "New to FAM? Sign up") { switchMode() }
            .font(FAMFont.body(13, .bold))
            .foregroundStyle(FAMColor.copper)
            .buttonStyle(.press)
            .frame(maxWidth: .infinity)
            .padding(.top, 18)
    }

    /// Between the two without losing what was typed (`switchAuthMode`);
    /// the password is hidden again, as `openAuth` does.
    private func switchMode() {
        making.toggle()
        problem = ""
        note = ""
        showPassword = false
    }

    private func label(_ text: String) -> some View {
        Text(text).monoLabel(9).padding(.bottom, 7)
    }

    private var address: String { email.trimmingCharacters(in: .whitespacesAndNewlines) }

    /// The web's address test (`/^[^\s@]+@[^\s@]+\.[^\s@]+$/`).
    static func looksLikeEmail(_ text: String) -> Bool {
        let parts = text.split(separator: "@", omittingEmptySubsequences: false)
        guard parts.count == 2, !parts[0].isEmpty, !text.contains(" ") else { return false }
        let host = parts[1].split(separator: ".", omittingEmptySubsequences: false)
        return host.count >= 2 && host.allSatisfy { !$0.isEmpty }
    }

    /// The web's `typedPhone` (§791): "" for nothing typed, `+digits` for a
    /// number it can read, nil for one it cannot. `+` and 8-15 digits; `00`
    /// and a country code; ten digits are a US number, eleven starting 1 too.
    static func typedPhone(_ typed: String) -> String? {
        let raw = typed.trimmingCharacters(in: .whitespacesAndNewlines)
        if raw.isEmpty { return "" }
        let digits = raw.filter { $0.isASCII && $0.isNumber }
        if raw.hasPrefix("+") { return (8...15).contains(digits.count) ? "+" + digits : nil }
        if raw.hasPrefix("00") { return (10...17).contains(digits.count) ? "+" + digits.dropFirst(2) : nil }
        if digits.count == 10 { return "+1" + digits }
        if digits.count == 11 && digits.hasPrefix("1") { return "+" + digits }
        return nil
    }

    /// The join (`#joinForm`): checked here, said under the field.
    private func join() async {
        problem = ""
        guard !working else { return }
        guard Self.looksLikeEmail(address) else {
            problem = "That doesn\u{2019}t look like an email address."
            return
        }
        guard let number = Self.typedPhone(phone) else {
            problem = "That doesn\u{2019}t look like a phone number. Outside the US, start with + and your country code."
            field = .phone
            return
        }
        working = true
        defer { working = false }
        do {
            // No password (§606): the server makes the account with none.
            try await model.joinWaitlist(email: address, password: "", phone: number)
        } catch {
            let words = error.localizedDescription
            problem = words
            // The number refused (taken, or not a number the server can
            // text): stay on the join with the box focused, as the web does -
            // never the sign-in, which is for a taken email.
            if words.range(of: "phone|number|country code", options: [.regularExpression, .caseInsensitive]) != nil {
                field = .phone
                return
            }
            // Already on FAM (joined before, on another device): the
            // sign-in, with the address carried over, is the way back.
            if words.contains("already registered") {
                switchMode()
                note = "That email is already on FAM. Sign in with its password \u{2014} or, if you\u{2019}re just off the waitlist, open the link in your \u{201C}you\u{2019}re in\u{201D} email."
            }
        }
    }

    /// Log in (`submitAuthForm`): the sentences first, then the request.
    private func logIn() async {
        guard !working else { return }
        if address.isEmpty {
            problem = "Enter your email address."
            return
        }
        if !Self.looksLikeEmail(address) {
            problem = "That email address doesn\u{2019}t look right."
            return
        }
        // An empty password is sent (§619): an account let in off the
        // waitlist has none yet, and the server signs it in by its email;
        // `beginEntry` then opens `PasswordFirstView`. Any other account is
        // told "do not match" by the server.
        problem = ""
        working = true
        defer { working = false }
        do {
            try await model.signIn(email: address, password: password)
            password = ""
        } catch {
            problem = error.localizedDescription
        }
    }

    /// "What is FAM?": the waitlist page's explainer, in the browser.
    private func openAbout() {
        let base = model.api.base.absoluteString
        if let url = URL(string: base + "/waitlist#about") { UIApplication.shared.open(url) }
    }
}

/// "I agree to FAM's terms and I'm 13 or older…", its links on the server
/// this build talks to (`/terms`, `/privacy`, relative on the web).
struct TermsSentence: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        Text(sentence)
            .font(FAMFont.body(12.5))
            .foregroundStyle(FAMColor.textMuted)
            .lineSpacing(3)
            .multilineTextAlignment(.leading)
            .fixedSize(horizontal: false, vertical: true)
            // Settings' Terms and Privacy rows' Safari sheet, on the same host.
            .inAppLinks()
    }

    private var sentence: AttributedString {
        let base = model.api.base.absoluteString
        let markdown = "I agree to FAM\u{2019}s terms and I\u{2019}m 13 or older. Review the [terms and conditions](\(base)/terms) and the [privacy policy](\(base)/privacy)."
        return (try? AttributedString(markdown: markdown)) ?? AttributedString(markdown)
    }
}

/// A rounded field (`.auth input`, `.modal-input`): Geist 13, 12 across,
/// 41 tall at least (a floor, so larger text grows it, `large-text`).
struct FieldBox: ViewModifier {
    @Environment(\.famDoorDark) private var onDoor

    func body(content: Content) -> some View {
        content
            .font(FAMFont.body(13))
            .foregroundStyle(FAMColor.text)
            .padding(.horizontal, 12)
            .frame(minHeight: 41)
            // On the door's dark (`.auth-dark .modal-input`) a field is drawn
            // on the surface, so it shows against the glow.
            .background(onDoor ? FAMColor.surface : FAMColor.background, in: RoundedRectangle(cornerRadius: 10))
            .overlay(RoundedRectangle(cornerRadius: 10).stroke(FAMColor.borderStrong))
    }
}

/// An account waiting for its place: the web's whole status page
/// (`/waitlist/me`, decision 2), in `WaitlistStatusPage`.
struct WaitingView: View {
    @EnvironmentObject private var model: AppModel
    /// The invite code screen first (phase 2), once per account on this
    /// phone, when the account names no inviter.
    @State private var askingCode = false

    var body: some View {
        ZStack {
            if askingCode {
                InviteCodeScreen(done: answered)
                    .transition(.opacity)
            } else {
                WaitlistStatusPage()
                    .transition(.opacity)
            }
        }
        .task { await ask() }
    }

    private var key: String { "fam.inviteAsked." + (model.listener?.userId ?? "") }

    private func ask() async {
        guard model.listener?.userId != nil, !UserDefaults.standard.bool(forKey: key),
              let page = try? await model.api.waitlistMe(),
              page.status == "waitlisted", page.invited == false else { return }
        withAnimation(.easeOut(duration: 0.2)) { askingCode = true }
    }

    private func answered() {
        UserDefaults.standard.set(true, forKey: key)
        withAnimation(.easeOut(duration: 0.2)) { askingCode = false }
    }
}

/// "Reset password" (`[op-identity]`, §244, shots 91-93), on the log-in
/// screen: the email first, then the emailed 6-digit code and a new
/// password. Every answer is the server's own sentence; a bad code says so
/// under the button. Done, the phone is signed in, as a log-in is.
struct ResetPasswordView: View {
    @EnvironmentObject private var model: AppModel
    let initialEmail: String
    let back: () -> Void
    /// The back arrow (`backToWelcome`).
    let toWelcome: () -> Void

    @State private var email = ""
    @State private var code = ""
    @State private var password = ""
    @State private var showPassword = false
    @State private var sent = false
    @State private var note = ResetPasswordView.firstNote
    @State private var problem = ""
    @State private var working = false
    @FocusState private var focus: Field?

    enum Field { case email, code }

    static let firstNote = "We\u{2019}ll email a code to the address on your account. Signed up with only a phone number? Reset needs an email address on the account."

    var body: some View {
        VStack(spacing: 0) {
            YouBackRow(title: "Reset password") { toWelcome() }
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    Text("Enter the email on your account.")
                        .font(FAMFont.body(13))
                        .foregroundStyle(FAMColor.textMuted)
                        .padding(.bottom, 18)
                    label("Email")
                    TextField("", text: $email,
                              prompt: Text("you@example.com").foregroundColor(FAMColor.textFaint))
                        .keyboardType(.emailAddress)
                        .textContentType(.username)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .focused($focus, equals: .email)
                        // Return presses the button, as the web's form does
                        // (the owner's 11.14 notes).
                        .submitLabel(.go)
                        .onSubmit { if !working { Task { await go() } } }
                        .modifier(FieldBox())
                    if sent { codeFields }
                    // Under the fields, over the button, as the web's
                    // `#resetError` (shot 93).
                    if !problem.isEmpty {
                        Text(problem)
                            .font(FAMFont.body(12.5))
                            .foregroundStyle(FAMColor.coral)
                            .fixedSize(horizontal: false, vertical: true)
                            .padding(.top, 12)
                    }
                    Button {
                        Task { await go() }
                    } label: {
                        Text(buttonLabel)
                    }
                    .buttonStyle(CopperButtonStyle())
                    .disabled(working)
                    .padding(.top, problem.isEmpty ? 18 : 12)
                    Text(note)
                        .font(FAMFont.body(12))
                        .foregroundStyle(FAMColor.textFaint)
                        .lineSpacing(4)
                        .fixedSize(horizontal: false, vertical: true)
                        .padding(.top, 18)
                    if sent {
                        Button("Send a new code") { Task { await send() } }
                            .font(FAMFont.body(13, .bold))
                            .foregroundStyle(FAMColor.copper)
                            .buttonStyle(.press)
                            .frame(maxWidth: .infinity)
                            .padding(.top, 22)
                    }
                    HStack(spacing: 6) {
                        Text("Remembered it?").foregroundStyle(FAMColor.textMuted)
                        Button("Log in") { back() }
                            .fontWeight(.bold)
                            .foregroundStyle(FAMColor.copper)
                    }
                    .font(FAMFont.body(13))
                    .frame(maxWidth: .infinity)
                    .padding(.top, 24)
                }
                .padding(.horizontal, 22)
                .padding(.bottom, 30)
            }
            .scrollDismissesKeyboard(.interactively)
        }
        .doorDark()
        .onAppear {
            if email.isEmpty { email = initialEmail }
            // The address is focused as the form opens (`openReset`).
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.35) { focus = .email }
        }
    }

    /// "Email me a code", then "Set new password" - "Saving…" while the
    /// new one is saved (`submitReset`).
    private var buttonLabel: String {
        if !sent { return "Email me a code" }
        return working ? "Saving\u{2026}" : "Set new password"
    }

    private var codeFields: some View {
        VStack(alignment: .leading, spacing: 0) {
            label("6-digit code").padding(.top, 18)
            TextField("", text: $code, prompt: Text("123456").foregroundColor(FAMColor.textFaint))
                .keyboardType(.numberPad)
                .textContentType(.oneTimeCode)
                .focused($focus, equals: .code)
                // Digits only, then six at most (`resetCodeTyped`, 8A,
                // §723): a pasted "419 273" is the code, not "419 27".
                .onChange(of: code) { _, typed in
                    // 0-9 only, as the web's `\D` strips: another script's
                    // digits become 0-9, a "½" goes.
                    let digits = String(typed.compactMap { $0.wholeNumberValue }
                        .map(String.init).joined().prefix(6))
                    if digits != typed { code = digits }
                }
                .modifier(FieldBox())
            label("New password").padding(.top, 18)
            HStack {
                Group {
                    if showPassword {
                        TextField("", text: $password,
                                  prompt: Text("at least 8 characters").foregroundColor(FAMColor.textFaint))
                    } else {
                        SecureField("", text: $password,
                                    prompt: Text("at least 8 characters").foregroundColor(FAMColor.textFaint))
                    }
                }
                .textContentType(.newPassword)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
                .submitLabel(.go)
                .onSubmit { if !working { Task { await go() } } }
                Button { showPassword.toggle() } label: {
                    Image(systemName: showPassword ? "eye.slash" : "eye")
                        .foregroundStyle(FAMColor.textMuted)
                }
                .accessibilityLabel(showPassword ? "Hide password" : "Show password")
            }
            .modifier(FieldBox())
        }
    }

    private func label(_ text: String) -> some View {
        Text(text).monoLabel(9).padding(.bottom, 7)
    }

    private var address: String { email.trimmingCharacters(in: .whitespacesAndNewlines) }

    private func go() async {
        if sent { await finish() } else { await send() }
    }

    /// Step 1, and "Send a new code": the server's `message` becomes the
    /// note, else the web's own sentence.
    private func send() async {
        problem = ""
        guard AuthView.looksLikeEmail(address) else {
            problem = "Enter the email address on your account."
            return
        }
        working = true
        defer { working = false }
        do {
            let answer = try await model.api.resetStart(email: address)
            let said = answer.message ?? ""
            note = said.isEmpty ? "If that address has a FAM account, a code is on its way." : said
            sent = true
            showPassword = false
            // The code is what is typed next (`sendResetCode`).
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.35) { focus = .code }
        } catch {
            problem = error.localizedDescription
        }
    }

    private func finish() async {
        problem = ""
        let digits = String(code.filter { $0.isNumber })
        guard digits.count == 6 else {
            problem = "Enter the 6-digit code from the email."
            return
        }
        guard password.count >= 8 else {
            problem = "Use at least 8 characters for your password."
            return
        }
        working = true
        defer { working = false }
        do {
            try await model.finishReset(email: address, code: digits, password: password)
            model.nowPlaying.say("Password changed. You're signed in.")
        } catch {
            problem = error.localizedDescription
        }
    }
}

// MARK: - The door's dark for the whole sign-up (§747)

private struct FAMDoorDarkKey: EnvironmentKey {
    static let defaultValue = false
}

extension EnvironmentValues {
    /// Drawn on the door's dark and glow (`.auth-dark`), whatever the theme.
    var famDoorDark: Bool {
        get { self[FAMDoorDarkKey.self] }
        set { self[FAMDoorDarkKey.self] = newValue }
    }
}

extension View {
    /// The owner's 12.2 packet (§747, `.auth-dark`): "I want the entire
    /// login/signup process to have this background. Not the light mode" -
    /// Log in, Sign up, the reset, the first password and the first run's
    /// "Who are you?" on the door's dark and copper glow, whichever theme
    /// the phone keeps. Edit profile, from Settings, keeps the theme.
    func doorDark(_ on: Bool = true) -> some View {
        modifier(DoorDark(on: on))
    }
}

private struct DoorDark: ViewModifier {
    let on: Bool

    func body(content: Content) -> some View {
        if on {
            content
                .background(DoorBackground().ignoresSafeArea())
                .environment(\.colorScheme, .dark)
                .environment(\.famDoorDark, true)
        } else {
            content.background(FAMColor.background.ignoresSafeArea())
        }
    }
}
