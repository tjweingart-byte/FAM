import XCTest

/// The whole invitation, driven as two people would (§1018). Each test is
/// one turn on one phone; `film_loop.py` runs them in order.
final class LoopUITests: XCTestCase {
    private let app = XCUIApplication()

    override func setUp() { continueAfterFailure = false }

    /// The sender's phone, before the film: signed in, on the waitlist.
    func testSignIn() throws {
        let env = ProcessInfo.processInfo.environment
        app.launch()
        tap(app.buttons["Log in with email"], within: 60)
        type(try XCTUnwrap(env["EMAIL"]), into: app.textFields.firstMatch)
        type(try XCTUnwrap(env["PASSWORD"]), into: app.secureTextFields.firstMatch)
        app.typeText("\n")
        let button = app.buttons["Log In"].exists ? app.buttons["Log In"] : app.buttons["Log in"]
        if button.exists && button.isHittable { button.tap() }
        let mine = app.staticTexts["Move up the list"]
        let uninvited = app.buttons["Join the waitlist without one"]
        for _ in 0..<30 where !mine.exists {
            putAwayPasswords()
            // By its place: iOS's "Save password?" can slide over the button
            // between the look and the tap, and `tap()` then ends the test
            // (§1030). The next time round puts it away.
            if uninvited.exists && uninvited.isHittable {
                uninvited.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5)).tap()
            }
            sleep(1)
        }
        found(mine, within: 5)
        putAwayPasswords()
    }

    /// The sender's phone: Your FAM, "Who's it for?", the envelope, the
    /// phone's own share sheet.
    func testSend() {
        app.launch()
        found(app.staticTexts["Move up the list"], within: 60)
        sleep(1)
        let plus = app.buttons["Invite someone"].firstMatch
        scroll(to: plus)
        sleep(1)
        plus.tap()
        type("TJ", into: app.textFields.firstMatch)
        sleep(1)
        app.buttons["Invite a friend"].tap()
        found(app.otherElements["ActivityListView"], within: 15)
        sleep(2)
    }

    /// The friend's phone: the link opened in Safari, the envelope, the
    /// email, their place in line. A card for nobody is opened first: a
    /// simulator's Safari draws its first page seconds late.
    func testJoin() throws {
        let env = ProcessInfo.processInfo.environment
        let safari = XCUIApplication(bundleIdentifier: "com.apple.mobilesafari")
        XCUIDevice.shared.system.open(try XCTUnwrap(URL(string: XCTUnwrap(env["BASE"]) + "/i/nobody")))
        XCTAssertTrue(safari.wait(for: .runningForeground, timeout: 60))
        sleep(12)
        putAwayTips(safari)
        sleep(2)
        XCUIDevice.shared.system.open(try XCTUnwrap(URL(string: XCTUnwrap(env["LINK"]))))
        sleep(8)
        let email = safari.webViews.textFields.firstMatch
        found(email, within: 30, in: safari)
        sleep(1)
        // A tip over the page takes the tap meant for what is under it.
        for _ in 0..<5 where !safari.keyboards.firstMatch.exists {
            putAwayTips(safari)
            email.tap()
            _ = safari.keyboards.firstMatch.waitForExistence(timeout: 3)
        }
        putAwayTips(safari)
        email.typeText("tj@fam.test\n")
        let place = safari.webViews.staticTexts.containing(NSPredicate(format: "label CONTAINS 'in line'")).firstMatch
        found(place, within: 15, in: safari)
        sleep(3)
    }

    /// The sender's phone again: who came, and the envelope opening beside
    /// them in Your FAM.
    func testTold() {
        app.launch()
        let line = app.staticTexts["TJ opened your invitation and joined the list."]
        found(app.staticTexts["Move up the list"], within: 60)
        found(line.firstMatch, within: 10)
        scroll(to: app.buttons["Invite someone"].firstMatch)
        sleep(5)
        XCTAssertTrue(app.staticTexts["TJ"].exists)
    }

    // MARK: Hands

    private func found(_ thing: XCUIElement, within: TimeInterval, in app: XCUIApplication? = nil,
                       line: UInt = #line) {
        if !thing.waitForExistence(timeout: within) {
            XCTFail("not on the screen: \((app ?? self.app).debugDescription)", line: line)
        }
    }

    private func tap(_ thing: XCUIElement, within: TimeInterval, line: UInt = #line) {
        found(thing, within: within, line: line)
        thing.tap()
    }

    private func type(_ words: String, into field: XCUIElement, line: UInt = #line) {
        tap(field, within: 10, line: line)
        field.typeText(words)
    }

    private func scroll(to thing: XCUIElement) {
        for _ in 0..<8 where !(thing.exists && thing.isHittable) { app.swipeUp(velocity: .slow) }
    }

    /// Safari's own first-run tips.
    private func putAwayTips(_ safari: XCUIApplication) {
        for name in ["Continue", "Close"] {
            let button = safari.buttons[name].firstMatch
            if button.exists && button.isHittable { button.tap() }
        }
    }

    /// iOS offers to save the password it saw typed.
    private func putAwayPasswords() {
        let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        for asker in [app, springboard] where asker.buttons["Not Now"].exists { asker.buttons["Not Now"].tap() }
    }
}
