import XCTest

/// Exercises the actual SwiftUI app with synthetic, in-memory content only.
final class PreviewSmokeTests: XCTestCase {
    @MainActor
    private var app: XCUIApplication!

    @MainActor
    override func setUp() async throws {
        continueAfterFailure = false
        app = XCUIApplication()
        app.launch()
    }

    @MainActor
    override func tearDown() async throws {
        app.terminate()
        app = nil
    }

    @MainActor
    func testFourTabsExposeMockConnectionState() {
        assertConnectionStatus("未开始")
        tapButton("action.connectMock")
        assertConnectionStatus("Mock 在线")
        capture("companion-mock-online")

        for (tab, screen) in [
            ("对话", "chat"), ("记忆", "memories"), ("设置", "settings")
        ] {
            selectTab(tab)
            assertConnectionStatus("Mock 在线")
            capture("\(screen)-mock-online")
        }
    }

    @MainActor
    func testOfflineDraftSurvivesReconnectUntilExplicitSend() {
        tapButton("action.connectMock")
        selectTab("设置")
        tapButton("action.disconnect")
        selectTab("对话")

        let draft = "offline draft remains unsent"
        let field = draftField
        XCTAssertTrue(field.waitForExistence(timeout: 5))
        field.tap()
        field.typeText(draft)
        tapButton("keyboard.dismiss")
        XCTAssertFalse(app.buttons["action.sendMock"].isEnabled)
        capture("chat-offline-draft")

        selectTab("设置")
        XCTAssertEqual(app.staticTexts["mock.sentCount"].label, "0")
        tapButton("action.reconnect")
        XCTAssertEqual(app.staticTexts["mock.sentCount"].label, "0")
        selectTab("对话")
        XCTAssertEqual(draftField.value as? String, draft)
        XCTAssertTrue(app.buttons["action.sendMock"].isEnabled)
        capture("chat-reconnected-unsent-draft")

        tapButton("action.sendMock")
        XCTAssertFalse((draftField.value as? String ?? "").contains(draft))
        selectTab("设置")
        XCTAssertEqual(app.staticTexts["mock.sentCount"].label, "1")
    }

    @MainActor
    func testRevocationRemovesCachedRowsAndDraft() {
        tapButton("action.connectMock")
        selectTab("对话")
        draftField.tap()
        draftField.typeText("synthetic draft cleared after revoke")
        tapButton("keyboard.dismiss")
        XCTAssertGreaterThan(messageRows.count, 0)

        selectTab("设置")
        tapButton("action.revoke")
        tapButton("action.confirmRevoke")
        scrollToTop()
        assertConnectionStatus("Mock 已撤销")

        selectTab("对话")
        XCTAssertTrue(app.descendants(matching: .any).matching(identifier: "chat.empty").firstMatch.waitForExistence(timeout: 5))
        XCTAssertEqual(messageRows.count, 0)
        XCTAssertFalse(draftField.isEnabled)
        XCTAssertFalse((draftField.value as? String ?? "").contains("synthetic draft cleared"))
        capture("chat-revoked-empty")

        selectTab("记忆")
        XCTAssertTrue(app.descendants(matching: .any).matching(identifier: "memories.empty").firstMatch.waitForExistence(timeout: 5))
        XCTAssertEqual(app.descendants(matching: .any).matching(NSPredicate(format: "identifier BEGINSWITH %@", "memory.")).count, 0)
        capture("memories-revoked-empty")
    }

    @MainActor
    private var draftField: XCUIElement {
        app.descendants(matching: .any).matching(identifier: "chat.draft").firstMatch
    }

    @MainActor
    private var messageRows: XCUIElementQuery {
        app.descendants(matching: .any).matching(NSPredicate(format: "identifier BEGINSWITH %@", "chat.message."))
    }

    @MainActor
    private func assertConnectionStatus(_ label: String, file: StaticString = #filePath, line: UInt = #line) {
        let status = app.staticTexts.matching(NSPredicate(format: "identifier == %@ AND label == %@",
                                                          "connection.status", label)).firstMatch
        XCTAssertTrue(status.waitForExistence(timeout: 5), "Missing connection status: \(label)",
                      file: file, line: line)
    }

    @MainActor
    private func selectTab(_ label: String, file: StaticString = #filePath, line: UInt = #line) {
        let tab = app.tabBars.buttons[label]
        XCTAssertTrue(tab.waitForExistence(timeout: 5), "Missing tab \(label)", file: file, line: line)
        tab.tap()
        if label == "设置" { scrollToTop() }
    }

    @MainActor
    private func tapButton(_ identifier: String, file: StaticString = #filePath, line: UInt = #line) {
        let button = app.buttons.matching(identifier: identifier).firstMatch
        for _ in 0..<4 {
            if button.exists && button.isHittable { break }
            app.swipeUp()
        }
        XCTAssertTrue(button.waitForExistence(timeout: 5), "Missing button \(identifier)", file: file, line: line)
        XCTAssertTrue(button.isHittable, "Button is not reachable: \(identifier)", file: file, line: line)
        button.tap()
    }

    @MainActor
    private func scrollToTop() {
        let disclosure = app.descendants(matching: .any).matching(identifier: "mock.disclosure").firstMatch
        for _ in 0..<4 {
            if disclosure.exists && disclosure.isHittable { break }
            app.swipeDown()
        }
    }

    @MainActor
    private func capture(_ name: String) {
        let attachment = XCTAttachment(screenshot: app.screenshot())
        attachment.name = name
        attachment.lifetime = .keepAlways
        add(attachment)
    }
}
