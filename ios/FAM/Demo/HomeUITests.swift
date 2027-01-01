import XCTest

/// dailyFAM as a listener meets it (§1048): the shortcut grid, its chips,
/// a category into Explore and back, the search bar and its mic. Each stop
/// is photographed, and where the page's parts stand is printed as FRAME
/// lines, to be set beside the web's.
final class HomeUITests: XCTestCase {
    private let app = XCUIApplication()
    private let env = ProcessInfo.processInfo.environment

    override func setUp() { continueAfterFailure = false }

    /// Past the first run and the tour, in a named theme.
    private func open(_ theme: String = "light") {
        app.launchArguments = ["-fam.entryDone", "YES", "-fam.tour", "done", "-fam.theme", theme]
        app.launch()
    }

    func testSignIn() throws {
        open()
        tap(app.buttons["Log in with email"], within: 90)
        type(try XCTUnwrap(env["EMAIL"]), into: app.textFields.firstMatch)
        type(try XCTUnwrap(env["PASSWORD"]), into: app.secureTextFields.firstMatch)
        app.typeText("\n")
        let button = app.buttons["Log In"].exists ? app.buttons["Log In"] : app.buttons["Log in"]
        if button.exists && button.isHittable { button.tap() }
        let search = app.buttons["Search FAM"]
        for _ in 0..<40 where !search.exists {
            putAwayPasswords()
            sleep(1)
        }
        found(search, within: 5)
        putAwayPasswords()
    }

    func testWalk() throws {
        open()
        let friends = app.buttons["What your friends are listening to, in Explore"]
        let nfl = app.buttons["Open NFL in Explore, following"]
        found(app.buttons["Open playlist Sunday reset"], within: 60)
        found(nfl, within: 20)
        sleep(4)
        shoot("first")
        frames()

        press("Categories")
        found(app.buttons["Open Sport in Explore"], within: 5)
        shoot("categories")
        press("Playlists")
        found(app.buttons["See all playlists"], within: 5)
        XCTAssertTrue(app.buttons["Open playlist Tech at lunch"].exists)
        shoot("playlists")
        press("All")

        let back = app.buttons["Back to dailyFAM"]
        tap(nfl, within: 5)
        found(back, within: 10)
        found(app.buttons["Showing NFL"], within: 10)
        sleep(2)
        shoot("explore")
        back.tap()
        // A main one followed there has its star on coming back, at once.
        press("Categories")
        press("Open Sport in Explore")
        found(app.buttons["Showing Sport"], within: 10)
        press("Follow")
        back.tap()
        found(app.buttons["Open Sport in Explore, following"], within: 3)
        press("All")
        tap(friends, within: 10)
        found(back, within: 10)
        found(app.buttons["Showing What your friends are listening to"], within: 10)
        sleep(2)
        shoot("friends")
        // The swipe from the edge does what « does.
        let edge = app.coordinate(withNormalizedOffset: CGVector(dx: 0.01, dy: 0.11))
        edge.press(forDuration: 0.05, thenDragTo: app.coordinate(withNormalizedOffset: CGVector(dx: 0.7, dy: 0.11)))
        found(friends, within: 10)
        XCTAssertTrue(friends.isHittable, "the edge swipe did not go back to dailyFAM")
        // By its tab there is no «.
        press("myFAM")
        sleep(1)
        XCTAssertFalse(back.exists, "a way back after arriving by the tab")
        press("dailyFAM")

        tap(app.buttons["Search FAM"], within: 10)
        found(app.keyboards.firstMatch, within: 8)
        app.typeText("who won")
        sleep(1)
        shoot("search")
        // Words in the box: the mic opens the box, not the voice sheet.
        press("dailyFAM")
        let close = app.buttons["Close voice search, back to searchFAM"]
        press("Search by voice")
        found(app.keyboards.firstMatch, within: 8)
        XCTAssertFalse(close.exists)
        app.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: 7))
        press("dailyFAM")
        press("Search by voice")
        found(close, within: 10)
        sleep(1)
        shoot("voice")
        close.tap()
        sleep(1)
        XCTAssertFalse(app.buttons["Open playlist Sunday reset"].exists
                       && app.buttons["Open playlist Sunday reset"].isHittable, "the X left searchFAM")
    }

    /// A face in the row travels to its profile and home (§1037), from the
    /// smaller faces and over the grid (§1052). `film_home.py` counts the
    /// flights the app says it made; this holds that the profile opens, Back lands on dailyFAM with the
    /// face still in its row, and it can be done again at once.
    func testFace() throws {
        open()
        let face = app.buttons.matching(NSPredicate(format: "label BEGINSWITH 'View Christopher'")).firstMatch
        found(face, within: 60)
        sleep(4)
        let at = face.frame
        // Two quick taps and a slower press: a quick one runs the button's
        // action before it has been drawn pressed (§1053).
        for turn in 1...3 {
            if turn < 3 { face.tap() } else { face.press(forDuration: 0.4) }
            found(app.staticTexts["Christopher Day"], within: 10)
            sleep(1)
            shoot("profile-\(turn)")
            press("Back")
            found(app.buttons["Search FAM"], within: 10)
            sleep(1)
            XCTAssertTrue(face.isHittable, "the face is not back in its row")
            XCTAssertEqual(face.frame, at, "the face came home to another place")
        }
        shoot("home-again")
    }

    /// Settings asks once which team a bare "Giants" means (§1052).
    func testWhichGiants() throws {
        open()
        press("yourFAM")
        press("Settings")
        let row = app.buttons.matching(NSPredicate(format: "label BEGINSWITH 'Topics you follow'")).firstMatch
        for _ in 0..<6 where !(row.exists && row.isHittable) { app.swipeUp() }
        tap(row, within: 10)
        let asked = app.staticTexts["WHICH GIANTS DO YOU FOLLOW?"]
        found(asked, within: 20)
        shoot("giants")
        press(app.buttons.matching(NSPredicate(format: "label CONTAINS 'New York Giants'")).firstMatch.label)
        sleep(1)
        shoot("giants-picked")
        press("Save")
        for _ in 0..<20 where asked.exists { usleep(500_000) }
        XCTAssertFalse(asked.exists, "Save did not close the list")
        sleep(2)
        for _ in 0..<6 where !(row.exists && row.isHittable) { app.swipeUp() }
        tap(row, within: 10)
        found(app.staticTexts["POPULAR ON FAM"].exists ? app.staticTexts["POPULAR ON FAM"] : app.staticTexts["START WITH"], within: 20)
        XCTAssertFalse(asked.exists, "it was asked twice")
    }

    /// The page alone, in another theme or at another text size.
    func testLook() throws {
        open(try XCTUnwrap(env["THEME"]))
        found(app.buttons["Open NFL in Explore, following"], within: 60)
        sleep(4)
        shoot(try XCTUnwrap(env["NAME"]))
        frames()
    }

    // MARK: Hands

    private func shoot(_ name: String) {
        guard let out = env["OUT"] else { return }
        let to = URL(fileURLWithPath: out).appendingPathComponent(name + ".png")
        do { try XCUIScreen.main.screenshot().pngRepresentation.write(to: to) } catch { XCTFail("\(error)") }
    }

    private func frames() {
        for name in ["Your story", "All", "Playlists", "Categories", "Open playlist Leg day",
                     "Open playlist Morning commute", "Open playlist Markets open", "Open playlist Sunday reset",
                     "What your friends are listening to, in Explore", "Open NFL in Explore, following",
                     "Search FAM", "Search by voice"] {
            let thing = app.buttons[name].firstMatch
            if thing.exists { print("FRAME \(env["NAME"] ?? "first") \(name): \(thing.frame)") }
        }
        let play = app.buttons.matching(NSPredicate(format: "label BEGINSWITH 'Play all of'")).firstMatch
        if play.exists { print("FRAME \(env["NAME"] ?? "first") \(play.label): \(play.frame)") }
    }

    private func found(_ thing: XCUIElement, within: TimeInterval, line: UInt = #line) {
        if !thing.waitForExistence(timeout: within) {
            shoot("failed")
            XCTFail("not on the screen: \(app.debugDescription)", line: line)
        }
    }

    private func tap(_ thing: XCUIElement, within: TimeInterval, line: UInt = #line) {
        found(thing, within: within, line: line)
        thing.tap()
    }

    /// The one on the page in front: the other tabs' pages stay alive, and
    /// some of their buttons share a name.
    private func press(_ name: String, line: UInt = #line) {
        for _ in 0..<20 {
            if let one = app.buttons.matching(identifier: name).allElementsBoundByIndex.first(where: { $0.isHittable }) {
                one.tap()
                return
            }
            usleep(500_000)
        }
        shoot("failed")
        XCTFail("no \(name) to press: \(app.debugDescription)", line: line)
    }

    private func type(_ words: String, into field: XCUIElement, line: UInt = #line) {
        tap(field, within: 10, line: line)
        field.typeText(words)
    }

    /// iOS offers to save the password it saw typed.
    private func putAwayPasswords() {
        let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")
        for asker in [app, springboard] where asker.buttons["Not Now"].exists { asker.buttons["Not Now"].tap() }
    }
}
