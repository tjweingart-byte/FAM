import SwiftUI

// MARK: - The table demo's way out (§847)

/// "Demo", top right of each tab's own page while a table demo is on this
/// phone (§847): small and quiet - mono 9, muted, a hairline capsule - with
/// a 44 pt target round it. It opens "End this demo?".
struct DemoPill: View {
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            Text("Demo")
                .monoLabel(9, bold: true)
                .lineLimit(1)
                .fixedSize()
                .padding(.horizontal, 10)
                .frame(minHeight: 24)
                .background(FAMColor.surface, in: Capsule())
                .overlay(Capsule().stroke(FAMColor.borderStrong))
                .padding(.vertical, 10)
                .padding(.leading, 12)
                .contentShape(Rectangle())
        }
        .buttonStyle(.press)
        .accessibilityLabel("End the demo")
    }
}

/// "End this demo?" (§847): the centred card - what ending does, the PIN
/// the demo was started with (digits; empty when it was started without
/// one), Back and End demo. A refusal is the server's own sentence ("That
/// PIN is not right.") under the field; ended, the card goes with the demo.
struct DemoExitCard: View {
    @EnvironmentObject private var model: AppModel
    @State private var pin = ""
    @State private var problem = ""
    @State private var working = false

    var body: some View {
        ModalCard(close: { close() }) {
            Text("End this demo?")
                .font(FAMFont.heading(16, .medium))
                .foregroundStyle(FAMColor.text)
                .padding(.bottom, 6)
            Text("Everything from it is erased.")
                .font(FAMFont.body(12.5))
                .foregroundStyle(FAMColor.textMuted)
                .fixedSize(horizontal: false, vertical: true)
                .padding(.bottom, 14)
            ModalField(placeholder: "PIN", text: $pin, plain: true,
                       onReturn: { end() })
                .keyboardType(.numberPad)
                .onChange(of: pin) { _, typed in
                    // Digits only, eight at most, as the demo page takes them.
                    let digits = String(typed.filter { ("0"..."9").contains($0) }.prefix(8))
                    if digits != typed { pin = digits }
                    if !problem.isEmpty { problem = "" }
                }
                .accessibilityLabel("PIN")
            if !problem.isEmpty {
                Text(problem)
                    .font(FAMFont.body(12))
                    .foregroundStyle(FAMColor.coral)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.top, 8)
            }
            HStack(spacing: 8) {
                Spacer()
                ModalButton(label: "Back", enabled: !working) { close() }
                ModalButton(label: working ? "Ending\u{2026}" : "End demo", primary: true,
                            enabled: !working) { end() }
            }
            .padding(.top, 16)
        }
    }

    private func close() {
        guard !working else { return }
        model.demoExitOpen = false
    }

    private func end() {
        guard !working else { return }
        working = true
        let typed = pin
        Task {
            // nil once it has ended: the model has closed this card and put
            // the phone back as it was.
            if let words = await model.endDemo(pin: typed) {
                problem = words
                working = false
            }
        }
    }
}
