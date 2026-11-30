import XCTest
import UIKit

/// Exercises the actual SwiftUI app with synthetic, in-memory content only.
final class PreviewSmokeTests: XCTestCase {
    @MainActor
    private var app: XCUIApplication!

    @MainActor
    private var originalOrientation: UIDeviceOrientation = .portrait

    @MainActor
    override func setUp() async throws {
        continueAfterFailure = false
        originalOrientation = XCUIDevice.shared.orientation
        XCUIDevice.shared.orientation = .portrait
        app = XCUIApplication()
        app.launch()
    }

    @MainActor
    override func tearDown() async throws {
        app.terminate()
        app = nil
        XCUIDevice.shared.orientation = originalOrientation == .unknown ? .portrait : originalOrientation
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
        reveal(field)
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
        reveal(draftField)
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
    func testMaximumTypeFixtureCanReadComposerAndSend() throws {
        app.terminate()
        app.launchArguments = ["--preview-ui-test-max-type"]
        app.launch()
        let fixture = XCTAttachment(string:
            "DEBUG launch fixture: SwiftUI DynamicTypeSize.accessibility5. " +
            "No system preference was changed. This is not a VoiceOver or Reduce Motion test. " +
            "Text clipping audits inspect the currently visible screen; help and send are scrolled into view separately."
        )
        fixture.name = "max-type-fixture-scope"
        fixture.lifetime = .keepAlways
        add(fixture)

        tapButton("action.connectMock")
        selectTab("对话")
        let draft = "maximum type synthetic draft"
        reveal(draftField)
        draftField.tap()
        draftField.typeText(draft)
        XCTAssertTrue(app.keyboards.firstMatch.waitForExistence(timeout: 5))
        XCTAssertEqual(draftField.value as? String, draft)
        capture("accessibility5-fixture-keyboard-shown")
        try app.performAccessibilityAudit(for: .textClipped)

        tapButton("keyboard.dismiss")
        XCTAssertTrue(waitForKeyboardHidden())

        let send = app.buttons.matching(identifier: "action.sendMock").firstMatch
        reveal(send)
        XCTAssertEqual(send.label, "发送到 Mock")
        XCTAssertTrue(send.isEnabled)
        assertFullyVisible(send)
        capture("accessibility5-fixture-send-visible")
        try app.performAccessibilityAudit(for: .textClipped)

        let help = app.staticTexts.matching(identifier: "chat.inputHelp").firstMatch
        reveal(help)
        XCTAssertEqual(help.label, "草稿与示例仅保留在本次运行，结束本次运行后清空。")
        assertFullyVisible(help)
        capture("accessibility5-fixture-help-visible")
        try app.performAccessibilityAudit(for: .textClipped)

        tapButton("action.sendMock")
        XCTAssertFalse((draftField.value as? String ?? "").contains(draft))
        selectTab("设置")
        let count = app.staticTexts.matching(identifier: "mock.sentCount").firstMatch
        reveal(count)
        XCTAssertEqual(count.label, "1")
    }

    @MainActor
    func testLandscapeDraftKeyboardSendAndTabRoundTrip() throws {
        tapButton("action.connectMock")
        selectTab("对话")
        let draft = "landscape synthetic draft"
        reveal(draftField)
        draftField.tap()
        draftField.typeText(draft)
        XCTAssertTrue(app.keyboards.firstMatch.waitForExistence(timeout: 5))

        XCUIDevice.shared.orientation = .landscapeLeft
        let landscape = XCTNSPredicateExpectation(
            predicate: NSPredicate { element, _ in
                guard let window = element as? XCUIElement else { return false }
                return window.frame.width > window.frame.height
            },
            object: app.windows.firstMatch
        )
        XCTAssertEqual(XCTWaiter.wait(for: [landscape], timeout: 5), .completed)
        XCTAssertEqual(draftField.value as? String, draft)
        XCTAssertTrue(app.keyboards.firstMatch.exists)
        capture("landscape-draft-keyboard-shown")

        tapButton("keyboard.dismiss")
        XCTAssertTrue(waitForKeyboardHidden())
        reveal(draftField)
        draftField.tap()
        XCTAssertTrue(app.keyboards.firstMatch.waitForExistence(timeout: 5))
        XCTAssertEqual(draftField.value as? String, draft)
        draftField.typeText("1")
        let editedDraft = try XCTUnwrap(draftField.value as? String)
        XCTAssertEqual(editedDraft.count, draft.count + 1)
        XCTAssertEqual(editedDraft.replacingOccurrences(of: "1", with: ""), draft)
        capture("landscape-draft-keyboard-reopened")
        tapButton("keyboard.dismiss")
        XCTAssertTrue(waitForKeyboardHidden())

        tapButton("action.sendMock")
        XCTAssertFalse((draftField.value as? String ?? "").contains(editedDraft))
        capture("landscape-after-explicit-send")
        selectTab("设置")
        let count = app.staticTexts.matching(identifier: "mock.sentCount").firstMatch
        reveal(count)
        XCTAssertEqual(count.label, "1")
        selectTab("记忆")
        selectTab("陪伴")
        selectTab("对话")

        let sent = app.descendants(matching: .any).matching(identifier: "chat.message.mock-user-1")
        XCTAssertEqual(sent.count, 1)
        reveal(sent.firstMatch)
        XCTAssertTrue(sent.firstMatch.label.contains(editedDraft))
        XCTAssertEqual(app.descendants(matching: .any)
            .matching(identifier: "chat.message.mock-companion-1").count, 1)
        capture("landscape-sent-message-after-tab-round-trip")
        selectTab("设置")
        reveal(count)
        XCTAssertEqual(count.label, "1")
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
        reveal(status, file: file, line: line)
    }

    @MainActor
    private func selectTab(_ label: String, file: StaticString = #filePath, line: UInt = #line) {
        let tab = app.tabBars.buttons[label]
        XCTAssertTrue(tab.waitForExistence(timeout: 5), "Missing tab \(label)", file: file, line: line)
        tab.tap()
        XCTAssertTrue(app.navigationBars[label].waitForExistence(timeout: 5),
                      "The \(label) screen did not open", file: file, line: line)
        if label == "设置" { scrollToTop() }
    }

    @MainActor
    private func tapButton(_ identifier: String, file: StaticString = #filePath, line: UInt = #line) {
        let button = app.buttons.matching(identifier: identifier).firstMatch
        if !button.isHittable { reveal(button, file: file, line: line) }
        XCTAssertTrue(button.waitForExistence(timeout: 5), "Missing button \(identifier)", file: file, line: line)
        XCTAssertTrue(button.isHittable, "Button is not reachable: \(identifier)", file: file, line: line)
        button.tap()
    }

    @MainActor
    private func scrollToTop() {
        guard let scroll = contentScrollView else { return }
        let disclosure = app.descendants(matching: .any).matching(identifier: "mock.disclosure").firstMatch
        for _ in 0..<4 {
            if disclosure.exists && disclosure.isHittable { break }
            scroll.swipeDown()
        }
    }

    @MainActor
    private var contentScrollView: XCUIElement? {
        for element in [app.scrollViews.firstMatch, app.collectionViews.firstMatch, app.tables.firstMatch] {
            if element.exists { return element }
        }
        return nil
    }

    @MainActor
    private var visibleContentFrame: CGRect {
        var frame = app.windows.firstMatch.frame
        if let scroll = contentScrollView { frame = frame.intersection(scroll.frame) }
        if app.navigationBars.firstMatch.exists {
            let top = max(frame.minY, app.navigationBars.firstMatch.frame.maxY)
            frame = CGRect(x: frame.minX, y: top, width: frame.width, height: max(0, frame.maxY - top))
        }
        for obstruction in [app.tabBars.firstMatch, app.keyboards.firstMatch] where obstruction.exists {
            let bottom = min(frame.maxY, obstruction.frame.minY)
            frame.size.height = max(0, bottom - frame.minY)
        }
        return frame
    }

    @MainActor
    private func reveal(_ element: XCUIElement, file: StaticString = #filePath, line: UInt = #line) {
        for _ in 0..<16 {
            let visible = visibleContentFrame
            if element.exists && element.isHittable && visible.contains(element.frame) { return }
            guard let scroll = contentScrollView else { break }
            guard visible.height > 0, visible.width > 0,
                  scroll.frame.height > 0, scroll.frame.width > 0 else { break }

            let movingDown: Bool
            let gap: CGFloat
            if element.exists {
                // A label taller than the available viewport cannot pass this
                // visibility check by repeatedly scrolling it.
                guard element.frame.height <= visible.height else { break }
                if element.frame.minY < visible.minY {
                    movingDown = true
                    gap = visible.minY - element.frame.minY
                } else if element.frame.maxY > visible.maxY {
                    movingDown = false
                    gap = element.frame.maxY - visible.maxY
                } else {
                    break
                }
            } else {
                movingDown = false
                gap = visible.height * 0.35
            }

            // Derive a small drag from the current AX frames. Whole-view swipes
            // can overshoot a nearby label and oscillate at accessibility sizes.
            let distance = min(max(gap + visible.height * 0.05, visible.height * 0.1),
                               visible.height * 0.35)
            let direction: CGFloat = movingDown ? 1 : -1
            let startY = visible.midY - direction * distance / 2
            let endY = visible.midY + direction * distance / 2
            let normalizedX = (visible.minX + visible.width * 0.9 - scroll.frame.minX) / scroll.frame.width
            let start = scroll.coordinate(withNormalizedOffset: CGVector(
                dx: normalizedX, dy: (startY - scroll.frame.minY) / scroll.frame.height
            ))
            let end = scroll.coordinate(withNormalizedOffset: CGVector(
                dx: normalizedX, dy: (endY - scroll.frame.minY) / scroll.frame.height
            ))
            start.press(forDuration: 0.01, thenDragTo: end, withVelocity: .slow, thenHoldForDuration: 0.05)
        }
        XCTAssertTrue(element.waitForExistence(timeout: 5), "Missing element", file: file, line: line)
        assertFullyVisible(element, file: file, line: line)
    }

    @MainActor
    private func assertFullyVisible(_ element: XCUIElement, file: StaticString = #filePath, line: UInt = #line) {
        XCTAssertTrue(element.isHittable, "Element cannot be reached", file: file, line: line)
        XCTAssertGreaterThan(element.frame.width, 0, file: file, line: line)
        XCTAssertGreaterThan(element.frame.height, 0, file: file, line: line)
        XCTAssertTrue(visibleContentFrame.contains(element.frame),
                      "Element frame \(element.frame) exceeds visible content \(visibleContentFrame)",
                      file: file, line: line)
    }

    @MainActor
    private func waitForKeyboardHidden() -> Bool {
        let hidden = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "exists == false"), object: app.keyboards.firstMatch
        )
        return XCTWaiter.wait(for: [hidden], timeout: 5) == .completed
    }

    @MainActor
    private func capture(_ name: String) {
        let attachment = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        attachment.name = name
        attachment.lifetime = .keepAlways
        add(attachment)
    }
}
