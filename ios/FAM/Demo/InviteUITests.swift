import XCTest

/// Sends an invite the way a person does, while the simulator is recorded.
final class InviteUITests: XCTestCase {
    override func setUp() { continueAfterFailure = false }

    func testSendingAnInvite() {
        let app = XCUIApplication()
        app.launch()
        sleep(1)

        // A name that cannot be used comes back to the question, still typed.
        app.buttons["Invite new users +"].tap()
        let field = app.textFields.firstMatch
        XCTAssertTrue(field.waitForExistence(timeout: 5))
        field.typeText("123")
        app.buttons["Invite a friend"].tap()
        XCTAssertTrue(app.staticTexts["Type their first name, using letters only."].waitForExistence(timeout: 15))
        XCTAssertEqual(field.value as? String, "123")
        app.buttons["Cancel"].tap()
        XCTAssertTrue(field.waitForNonExistence(timeout: 5))

        app.buttons["Invite new users +"].tap()
        XCTAssertTrue(field.waitForExistence(timeout: 5))
        field.typeText("TJ")
        sleep(1)
        app.buttons["Invite a friend"].tap()
        // The phone's own share sheet, holding the link.
        let sheet = app.otherElements["ActivityListView"]
        XCTAssertTrue(sheet.waitForExistence(timeout: 10))
        sleep(2)
        let shot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        shot.lifetime = .keepAlways
        add(shot)
        // Put away unsent: back to the page, opened but never "shared".
        app.swipeDown(velocity: .fast)
        XCTAssertTrue(sheet.waitForNonExistence(timeout: 5))
        XCTAssertEqual(app.staticTexts["steps"].label, "share_opened")
        XCTAssertTrue(app.buttons["Invite new users +"].isHittable)
    }
}
