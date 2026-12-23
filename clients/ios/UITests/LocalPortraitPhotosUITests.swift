import XCTest
import UIKit

@MainActor
final class LocalPortraitPhotosUITests: XCTestCase {
    private let app = XCUIApplication()
    private let residencyDuration = Duration.seconds(180)
    private var originalOrientation: UIDeviceOrientation = .portrait

    override func setUp() async throws {
        continueAfterFailure = false
        originalOrientation = XCUIDevice.shared.orientation
        XCUIDevice.shared.orientation = .portrait
    }

    override func tearDown() async throws {
        app.terminate()
        XCUIDevice.shared.orientation = originalOrientation == .unknown ? .portrait : originalOrientation
    }

    func testPhotosPickerShowsActualPixelsAndIsolatesMock() throws {
        launchEmptyFixture()
        XCTAssertEqual(app.staticTexts["connection.status"].label, "未开始")
        XCTAssertTrue(app.staticTexts["尚未选取图片"].waitForExistence(timeout: 10))
        selectPhoto(.png)
        try verifyPortrait(.png, screenshot: "ios15-first-pixels")

        tapPortraitControl("localPortrait.choose")
        tap(pickerCancel)
        XCTAssertTrue(pickerCancel.waitForNonExistence(timeout: 15))
        try verifyPortrait(.png, screenshot: "ios15-picker-cancel")

        XCUIDevice.shared.press(.home)
        XCTAssertTrue(app.wait(for: .runningBackground, timeout: 10) || app.state == .runningBackgroundSuspended)
        app.activate()
        try verifyPortrait(.png, screenshot: "ios15-foreground-return")

        selectPhoto(.jpeg)
        try verifyPortrait(.jpeg, screenshot: "ios15-oriented-jpeg-replacement")
        selectPhoto(.overLimit)
        let retained = NSPredicate(format: "label CONTAINS %@", "上一张图片已保留")
        expectation(for: retained, evaluatedWith: app.staticTexts["localPortrait.status"])
        waitForExpectations(timeout: 10)
        try verifyPortrait(.jpeg, screenshot: "ios15-oversized-retains")

        tapPortraitControl("localPortrait.clear")
        XCTAssertFalse(app.images["localPortrait.image"].exists)
        XCTAssertTrue(app.staticTexts["尚未选取图片"].waitForExistence(timeout: 10))
        tap(app.buttons["action.connectMock"])
        tap(app.tabBars.buttons["设置"])
        tap(app.buttons["action.disconnect"])
        XCTAssertEqual(app.staticTexts["mock.sentCount"].label, "0")
        tap(app.tabBars.buttons["对话"])
        let draft = app.descendants(matching: .any).matching(identifier: "chat.draft").firstMatch
        tap(draft)
        draft.typeText("Unsent portrait coverage")
        tap(app.buttons["keyboard.dismiss"])
        tap(app.tabBars.buttons["陪伴"])
        XCTAssertEqual(app.staticTexts["connection.status"].label, "Mock 离线")
        selectPhoto(.png)
        try verifyPortrait(.png, screenshot: "ios15-mock-offline-pixels")
        tap(app.tabBars.buttons["对话"])
        XCTAssertEqual(draft.value as? String, "Unsent portrait coverage")
        XCTAssertFalse(app.buttons["action.sendMock"].isEnabled)
        tap(app.tabBars.buttons["设置"])
        XCTAssertEqual(app.staticTexts["mock.sentCount"].label, "0")
        tap(app.buttons["action.clearCache"])
        tap(app.buttons.matching(identifier: "action.confirmClearCache").firstMatch)
        tap(app.tabBars.buttons["陪伴"])
        XCTAssertTrue(app.staticTexts["尚未选取图片"].waitForExistence(timeout: 10))

        selectPhoto(.png)
        tap(app.tabBars.buttons["设置"])
        tap(app.buttons["action.revoke"])
        tap(app.buttons.matching(identifier: "action.confirmRevoke").firstMatch)
        tap(app.tabBars.buttons["陪伴"])
        XCTAssertTrue(app.staticTexts["尚未选取图片"].waitForExistence(timeout: 10))

        selectPhoto(.png)
        tap(app.tabBars.buttons["设置"])
        tap(app.buttons["action.reset"])
        tap(app.buttons.matching(identifier: "action.confirmReset").firstMatch)
        tap(app.tabBars.buttons["陪伴"])
        XCTAssertTrue(app.staticTexts["尚未选取图片"].waitForExistence(timeout: 10))

        selectPhoto(.png)
        app.terminate()
        app.launch()
        XCTAssertTrue(app.staticTexts["尚未选取图片"].waitForExistence(timeout: 10))
        XCTAssertFalse(app.images["localPortrait.image"].exists)
    }

    func testPortraitFitsLandscapeAndControlsRemainReachable() async throws {
        let environment = ProcessInfo.processInfo.environment
        if let endpoint = environment["IOS15_RELEASE_PROBE"] {
            let token = String(repeating: "a", count: 32)
            app.launchArguments = ["--preview-core-session", "--preview-core-persona",
                                   "--preview-core-conversations", "--preview-core-management",
                                   "--preview-core-context-reset", "--preview-core-roles",
                                   "--preview-core-memory", "--preview-renderer-url",
                                   "\(endpoint)/\(token)/", "--preview-renderer-test-diagnostics"]
            let config = try JSONSerialization.data(withJSONObject: [
                "base_url": endpoint, "token": token, "bridge_id": "ios15-release-probe"
            ])
            app.launchEnvironment["AETHERIA_CORE_CONFIG_BASE64"] = config.base64EncodedString()
        }
        if environment["IOS15_ACCESSIBLE_LAYOUT"] == "1" {
            XCTAssertTrue(UIAccessibility.isReduceMotionEnabled)
        }
        launchEmptyFixture()
        XCTAssertTrue(app.navigationBars["陪伴"].exists)
        XCTAssertFalse(app.navigationBars["Core 对话"].exists)
        if environment["IOS15_RELEASE_PROBE"] != nil {
            tap(app.buttons["action.connectMock"])
            XCTAssertTrue(app.staticTexts["avatar.status"].exists)
            XCTAssertEqual(app.staticTexts["avatar.status"].label, "角色占位")
            XCTAssertFalse(app.buttons["action.pauseAvatar"].exists)
            XCTAssertFalse(app.staticTexts["avatar.generation"].exists)
        }
        selectPhoto(.png)
        try verifyPortrait(.png, screenshot: "ios15-portrait-layout")
        if environment["IOS15_RESIDENCY"] == "1" {
            let start = ContinuousClock.now
            let deadline = start + residencyDuration
            print("IOS-15 residency started \(Date().ISO8601Format())")
            while ContinuousClock.now < deadline {
                try await Task.sleep(until: min(.now + .seconds(30), deadline), clock: .continuous)
                XCTAssertEqual(app.state, .runningForeground)
                XCTAssertTrue(app.images["localPortrait.image"].isHittable)
            }
            print("IOS-15 residency ended \(Date().ISO8601Format()) elapsed \(start.duration(to: .now))")
            try verifyPortrait(.png, screenshot: "ios15-residency-end")
        }
        XCUIDevice.shared.orientation = .landscapeLeft
        let window = app.windows.firstMatch
        let rotated = NSPredicate { _, _ in window.frame.width > window.frame.height }
        let rotation = XCTNSPredicateExpectation(predicate: rotated, object: nil)
        await fulfillment(of: [rotation], timeout: 15)
        reveal(app.images["localPortrait.image"])
        XCTAssertTrue(app.images["localPortrait.image"].isHittable)
        capture("ios15-landscape-layout")
        tapPortraitControl("localPortrait.clear")
        XCTAssertFalse(app.images["localPortrait.image"].exists)
        XCTAssertTrue(app.buttons["localPortrait.choose"].exists)
        if environment["IOS15_RESIDENCY"] == "1" {
            app.terminate()
            XCTAssertEqual(app.state, .notRunning)
            app.launch()
            XCTAssertTrue(app.staticTexts["尚未选取图片"].waitForExistence(timeout: 10))
            XCTAssertFalse(app.images["localPortrait.image"].exists)
            capture("ios15-relaunch-empty")
        }
    }

    func testPersistentPortraitColdStartReplacementAndEveryClear() throws {
        launchEmptyFixture()
        assertPortraitStatus("尚未选取图片")
        selectPhoto(.png)
        try verifyPortrait(.png, screenshot: "ios16-temporary-png")
        try diskCheckpoint("temporary", expected: "empty")
        try relaunchEmpty(checkpoint: "temporary-relaunch")

        selectPhoto(.png)
        savePortrait()
        try diskCheckpoint("first-save", expected: "png")
        try relaunchRestored(.png, checkpoint: "first-cold-restore")
        selectPhoto(.jpeg)
        assertPortraitStatus("当前为临时预览，下次启动仍恢复此前保存的图片。")
        try verifyPortrait(.jpeg, screenshot: "ios16-temporary-oriented-jpeg")
        try diskCheckpoint("temporary-replacement", expected: "png")
        try relaunchRestored(.png, checkpoint: "temporary-replacement-relaunch")

        selectPhoto(.jpeg)
        savePortrait()
        try relaunchRestored(.jpeg, checkpoint: "replacement-cold-restore")
        selectPhoto(.overLimit)
        let rejected = NSPredicate(format: "label CONTAINS %@", "上一张图片已保留")
        expectation(for: rejected, evaluatedWith: app.staticTexts["localPortrait.status"])
        waitForExpectations(timeout: 10)
        try verifyPortrait(.jpeg, screenshot: "ios16-invalid-replacement-keeps-jpeg")
        try relaunchRestored(.jpeg, checkpoint: "invalid-replacement-relaunch")
        tapPortraitControl("localPortrait.clear")
        try relaunchEmpty(checkpoint: "clear-picture")

        for (operation, confirmation) in [("clearCache", "ClearCache"), ("revoke", "Revoke"), ("reset", "Reset")] {
            selectPhoto(.png)
            savePortrait()
            if operation == "revoke" {
                tap(app.buttons["action.connectMock"])
            }
            tap(app.tabBars.buttons["设置"])
            XCTAssertEqual(app.staticTexts["mock.sentCount"].label, "0")
            tap(app.buttons["action.\(operation)"])
            tap(app.buttons.matching(identifier: "action.confirm\(confirmation)").firstMatch)
            tap(app.tabBars.buttons["陪伴"])
            try relaunchEmpty(checkpoint: "settings-\(operation)")
        }
    }

    func testPersistentPortraitColdStartLayoutAndResidency() async throws {
        let environment = ProcessInfo.processInfo.environment
        if environment["IOS16_ACCESSIBLE_LAYOUT"] == "1" {
            XCTAssertTrue(UIAccessibility.isReduceMotionEnabled)
        }
        launchEmptyFixture()
        selectPhoto(.png)
        savePortrait()
        try relaunchRestored(.png, checkpoint: "residency-cold-restore")

        if environment["IOS16_RESIDENCY"] == "1" {
            try diskCheckpoint("residency-start", expected: "png")
            let start = ContinuousClock.now
            let deadline = start + residencyDuration
            print("IOS-16 residence started \(Date().ISO8601Format()) \(start)")
            while ContinuousClock.now < deadline {
                try await Task.sleep(until: min(.now + .seconds(30), deadline), clock: .continuous)
                XCTAssertEqual(app.state, .runningForeground)
                XCTAssertTrue(app.images["localPortrait.image"].isHittable)
            }
            let end = ContinuousClock.now
            print("IOS-16 residence ended \(Date().ISO8601Format()) \(end) elapsed \(start.duration(to: end))")
            try diskCheckpoint("residency-end", expected: "png")
            try verifyPortrait(.png, screenshot: "ios16-residency-finish")
            app.terminate()
            XCTAssertEqual(app.state, .notRunning)
            try diskCheckpoint("residency-exit", expected: "png")
            app.launch()
            assertPortraitStatus("已从本机恢复外观。")
        }

        XCUIDevice.shared.press(.home)
        XCTAssertTrue(app.wait(for: .runningBackground, timeout: 10) || app.state == .runningBackgroundSuspended)
        app.activate()
        try verifyPortrait(.png, screenshot: "ios16-restored-after-home")
        XCUIDevice.shared.orientation = .landscapeLeft
        let window = app.windows.firstMatch
        let rotated = NSPredicate { _, _ in window.frame.width > window.frame.height }
        await fulfillment(of: [XCTNSPredicateExpectation(predicate: rotated, object: nil)], timeout: 15)
        let portrait = app.images["localPortrait.image"]
        reveal(portrait)
        XCTAssertTrue(portrait.isHittable)
        XCTAssertTrue(visibleContentFrame.contains(portrait.frame))
        capture("ios16-restored-landscape")
        tapPortraitControl("localPortrait.clear")
        try relaunchEmpty(checkpoint: "layout-cleanup")
    }

    func testLocalPortraitFeedbackIsExplicitAndProcessLocal() throws {
        launchEmptyFixture()
        assertPortraitStatus("尚未选取图片")
        XCTAssertFalse(app.buttons["localPortrait.greet"].exists)
        selectPhoto(.png)
        try verifyPortrait(.png, screenshot: "ios17-before-feedback")
        assertFeedbackStatus("本机固定互动：轻触图片或打招呼。")
        tap(app.images["localPortrait.image"])
        assertFeedbackStatus("本机固定互动：你好。")
        assertFeedbackStatus("本机固定互动：轻触图片或打招呼。")
        try verifyPortrait(.png, screenshot: "ios17-after-feedback")

        tapPortraitControl("localPortrait.toggleFeedback")
        assertFeedbackStatus("本机固定互动已暂停。")
        XCTAssertFalse(app.buttons["localPortrait.greet"].isEnabled)
        tap(app.images["localPortrait.image"])
        assertFeedbackStatus("本机固定互动已暂停。")
        tap(app.tabBars.buttons["设置"])
        XCTAssertEqual(app.staticTexts["mock.sentCount"].label, "0")
        tap(app.tabBars.buttons["陪伴"])
        assertFeedbackStatus("本机固定互动已暂停。")
        XCUIDevice.shared.press(.home)
        XCTAssertTrue(app.wait(for: .runningBackground, timeout: 10) || app.state == .runningBackgroundSuspended)
        app.activate()
        assertFeedbackStatus("本机固定互动已暂停。")
        tapPortraitControl("localPortrait.toggleFeedback")
        assertFeedbackStatus("本机固定互动：轻触图片或打招呼。")
        tapPortraitControl("localPortrait.greet")
        assertFeedbackStatus("本机固定互动：你好。")
        tap(app.tabBars.buttons["设置"])
        tap(app.tabBars.buttons["陪伴"])
        assertFeedbackStatus("本机固定互动：轻触图片或打招呼。")

        selectPhoto(.jpeg)
        assertFeedbackStatus("本机固定互动：轻触图片或打招呼。")
        try verifyPortrait(.jpeg, screenshot: "ios17-replacement")
        try diskCheckpoint("ios17-interaction-does-not-save", expected: "empty")
        tapPortraitControl("localPortrait.clear")
        assertPortraitStatus("尚未选取图片")
        XCTAssertFalse(app.buttons["localPortrait.greet"].exists)
        try relaunchEmpty(checkpoint: "ios17-clear")
    }

    private func assertFeedbackStatus(_ text: String, file: StaticString = #filePath, line: UInt = #line) {
        let status = app.staticTexts["localPortrait.feedback"]
        let predicate = NSPredicate(format: "exists == true AND label == %@", text)
        let result = XCTWaiter.wait(for: [XCTNSPredicateExpectation(predicate: predicate, object: status)], timeout: 10)
        XCTAssertEqual(result, .completed, "Expected feedback: \(text)", file: file, line: line)
    }

    // Only reset at test boundaries. In-test cold launches must observe real persistence.
    private func launchEmptyFixture() {
        app.launch()
        let status = app.staticTexts["localPortrait.status"]
        XCTAssertTrue(status.waitForExistence(timeout: 10))
        if status.label == "已从本机恢复外观。" {
            tapPortraitControl("localPortrait.clear")
        }
        assertPortraitStatus("尚未选取图片")
        XCTAssertFalse(app.images["localPortrait.image"].exists)
    }

    private func savePortrait() {
        tapPortraitControl("localPortrait.save")
        assertPortraitStatus("已保存到本机，下次启动自动恢复。")
    }

    private func assertPortraitStatus(_ text: String, file: StaticString = #filePath, line: UInt = #line) {
        let status = app.staticTexts["localPortrait.status"]
        let expected = NSPredicate(format: "label == %@", text)
        let result = XCTWaiter.wait(for: [XCTNSPredicateExpectation(predicate: expected, object: status)], timeout: 10)
        XCTAssertEqual(result, .completed, "Expected \(text), saw \(status.label)", file: file, line: line)
    }

    private func relaunchRestored(_ fixture: Fixture, checkpoint: String) throws {
        app.terminate()
        XCTAssertEqual(app.state, .notRunning)
        app.launch()
        XCTAssertEqual(app.staticTexts["connection.status"].label, "未开始")
        assertPortraitStatus("已从本机恢复外观。")
        try verifyPortrait(fixture, screenshot: "ios16-\(checkpoint)")
        try diskCheckpoint(checkpoint, expected: fixture == .png ? "png" : "jpeg")
    }

    private func relaunchEmpty(checkpoint: String) throws {
        assertPortraitStatus(checkpoint == "temporary-relaunch" ? "当前为临时预览。" : "尚未选取图片")
        try diskCheckpoint("\(checkpoint)-before", expected: "empty")
        app.terminate()
        XCTAssertEqual(app.state, .notRunning)
        app.launch()
        assertPortraitStatus("尚未选取图片")
        XCTAssertFalse(app.images["localPortrait.image"].exists)
        try diskCheckpoint(checkpoint, expected: "empty")
    }

    /// The Release app receives no instrumentation. An optional loopback
    /// observer in the test runner verifies disk state at these UI boundaries.
    private func diskCheckpoint(_ name: String, expected: String) throws {
        guard let endpoint = ProcessInfo.processInfo.environment["IOS16_DISK_OBSERVER"] else { return }
        let url = try XCTUnwrap(URL(string: "\(endpoint)/\(name)/\(expected)"))
        let observed = expectation(description: "Disk checkpoint \(name)")
        URLSession.shared.dataTask(with: url) { _, response, error in
            XCTAssertNil(error)
            XCTAssertEqual((response as? HTTPURLResponse)?.statusCode, 204)
            observed.fulfill()
        }.resume()
        wait(for: [observed], timeout: 15)
    }

    private var pickerCancel: XCUIElement { app.buttons["Cancel"] }

    private enum Fixture: Int { case overLimit, png, jpeg }
    private enum TestFailure: Error { case portraitMissing }

    private func selectPhoto(_ fixture: Fixture) {
        tapPortraitControl("localPortrait.choose")
        XCTAssertTrue(pickerCancel.waitForExistence(timeout: 15), app.debugDescription)
        let image = app.images.matching(identifier: "PXGGridLayout-Info").element(boundBy: fixture.rawValue)
        XCTAssertTrue(image.waitForExistence(timeout: 20), app.debugDescription)
        let window = app.windows.firstMatch
        let origin = app.coordinate(withNormalizedOffset: .zero)
        func visibleCenter() -> CGPoint? {
            let bounds = window.frame
            let frame = image.frame
            let center = CGPoint(x: frame.midX, y: frame.midY)
            guard !frame.isEmpty, bounds.contains(center),
                  bounds.intersection(frame).height >= frame.height * 0.6 else { return nil }
            return center
        }
        if visibleCenter() == nil {
            // At the largest text size the system privacy message can fill
            // the sheet and move even the first row below the screen.
            let closePrivacyMessage = app.buttons.matching(NSPredicate(
                format: "label IN %@ AND identifier != %@", ["Close", "关闭"], "Cancel"
            )).firstMatch
            if closePrivacyMessage.exists {
                let close = closePrivacyMessage.frame
                origin.withOffset(CGVector(dx: close.midX, dy: close.midY)).tap()
            }
            let visible = XCTNSPredicateExpectation(predicate: NSPredicate { _, _ in
                visibleCenter() != nil
            }, object: nil)
            XCTAssertEqual(XCTWaiter.wait(for: [visible], timeout: 10), .completed, app.debugDescription)
        }
        // The Photos grid is hosted by a system process. On iOS 26.5 its
        // accessibility images expose frames but do not have a hit point.
        guard let center = visibleCenter() else { return XCTFail("Photo moved out of reach") }
        origin.withOffset(CGVector(dx: center.x, dy: center.y)).tap()
        XCTAssertTrue(pickerCancel.waitForNonExistence(timeout: 15), app.debugDescription)
    }

    private func tapPortraitControl(_ identifier: String, file: StaticString = #filePath, line: UInt = #line) {
        let button = app.buttons[identifier]
        XCTAssertTrue(button.waitForExistence(timeout: 10), file: file, line: line)
        reveal(button)
        let reachable = NSPredicate { _, _ in
            button.isEnabled && button.isHittable && self.visibleContentFrame.contains(button.frame)
        }
        let ready = XCTNSPredicateExpectation(predicate: reachable, object: nil)
        XCTAssertEqual(XCTWaiter.wait(for: [ready], timeout: 5), .completed, "Control is unreachable: \(identifier)",
                       file: file, line: line)
        button.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5)).tap()
    }

    private func verifyPortrait(_ fixture: Fixture, screenshot: String) throws {
        let portrait = app.images["localPortrait.image"]
        guard portrait.waitForExistence(timeout: 10) else {
            XCTFail(app.staticTexts["localPortrait.status"].label)
            throw TestFailure.portraitMissing
        }
        XCTAssertEqual(portrait.label, "已选取的静态图片")
        reveal(portrait)
        let shot = portrait.screenshot()
        let cg = try XCTUnwrap(UIImage(data: shot.pngRepresentation)?.cgImage)
        XCTAssertEqual(Double(cg.width) / Double(cg.height), 2, accuracy: 0.06)
        var pixels = [UInt8](repeating: 0, count: 8)
        pixels.withUnsafeMutableBytes { bytes in
            let context = CGContext(data: bytes.baseAddress, width: 2, height: 1,
                                    bitsPerComponent: 8, bytesPerRow: 8,
                                    space: CGColorSpace(name: CGColorSpace.sRGB)!,
                                    bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
            context.interpolationQuality = .none
            context.draw(cg, in: CGRect(x: 0, y: 0, width: 2, height: 1))
        }
        switch fixture {
        case .png:
            XCTAssertGreaterThan(pixels[0], 180)
            XCTAssertLessThan(pixels[1], 90)
            XCTAssertGreaterThan(pixels[2], 100)
            XCTAssertLessThan(abs(Int(pixels[4]) - Int(pixels[5])), 40, "Transparent half shows neutral panel")
            XCTAssertLessThan(abs(Int(pixels[5]) - Int(pixels[6])), 40)
        case .jpeg:
            XCTAssertLessThan(pixels[0], 100)
            XCTAssertGreaterThan(pixels[1], 110)
            XCTAssertLessThan(pixels[2], 120)
            XCTAssertLessThan(pixels[4], 100)
            XCTAssertLessThan(pixels[5], 110)
            XCTAssertGreaterThan(pixels[6], 175, "EXIF orientation places blue on the right")
        case .overLimit:
            XCTFail("The oversized fixture must never display")
        }
        capture(screenshot)
    }

    private var visibleContentFrame: CGRect {
        var visible = app.windows.firstMatch.frame
        if app.scrollViews.firstMatch.exists { visible = visible.intersection(app.scrollViews.firstMatch.frame) }
        let bar = app.navigationBars.firstMatch
        if bar.exists {
            let top = max(visible.minY, bar.frame.maxY)
            visible = CGRect(x: visible.minX, y: top, width: visible.width, height: visible.maxY - top)
        }
        if app.tabBars.firstMatch.exists {
            visible.size.height = min(visible.maxY, app.tabBars.firstMatch.frame.minY) - visible.minY
        }
        return visible
    }

    private func reveal(_ element: XCUIElement) {
        for _ in 0..<12 {
            let visible = visibleContentFrame
            let frame = element.frame
            if visible.contains(frame), element.isHittable { return }
            guard visible.height > 0, !frame.isEmpty, frame.height <= visible.height else { return }
            let displacement = frame.minY < visible.minY ? visible.minY - frame.minY : visible.maxY - frame.maxY
            guard displacement != 0 else { return }
            let delta = min(max(abs(displacement) + 48, 120), max(120, visible.height * 0.45))
            let x = visible.minX + visible.width * 0.9
            let y = visible.midY
            let drag = displacement > 0 ? delta : -delta
            let origin = app.coordinate(withNormalizedOffset: .zero)
            let start = origin.withOffset(CGVector(dx: x, dy: y - drag / 2))
            let end = origin.withOffset(CGVector(dx: x, dy: y + drag / 2))
            start.press(forDuration: 0.01, thenDragTo: end, withVelocity: .slow, thenHoldForDuration: 0.05)
        }
    }

    private func tap(_ element: XCUIElement, file: StaticString = #filePath, line: UInt = #line) {
        XCTAssertTrue(element.waitForExistence(timeout: 10), "\(element)\n\(app.debugDescription)", file: file, line: line)
        if !element.isHittable { reveal(element) }
        XCTAssertTrue(element.isHittable, "\(element)", file: file, line: line)
        element.tap()
    }

    private func capture(_ name: String) {
        let attachment = XCTAttachment(screenshot: app.screenshot())
        attachment.name = name
        attachment.lifetime = .keepAlways
        add(attachment)
    }
}
