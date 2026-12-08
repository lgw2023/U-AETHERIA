import XCTest
import UIKit

@MainActor
final class LocalPortraitUITests: XCTestCase {
    private let app = XCUIApplication()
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

    func testFilesPickerShowsActualPixelsAndIsolatesMock() throws {
        app.launch()
        XCTAssertEqual(app.staticTexts["connection.status"].label, "未开始")
        XCTAssertTrue(app.staticTexts["尚未选取图片"].exists)
        try selectFile(folder: "IOS-15 A", name: "Portrait")
        try verifyPortrait(color: .pink, screenshot: "ios15-first-pixels")

        app.buttons["localPortrait.choose"].tap()
        tap(pickerCancel)
        try verifyPortrait(color: .pink, screenshot: "ios15-picker-cancel")

        XCUIDevice.shared.press(.home)
        XCTAssertTrue(app.wait(for: .runningBackground, timeout: 10) || app.state == .runningBackgroundSuspended)
        app.activate()
        try verifyPortrait(color: .pink, screenshot: "ios15-foreground-return")

        try selectFile(folder: "IOS-15 B", name: "Portrait")
        try verifyPortrait(color: .green, screenshot: "ios15-same-name-replacement")
        try selectFile(folder: "IOS-15 B", name: "Invalid")
        let retained = NSPredicate(format: "label CONTAINS %@", "上一张图片已保留")
        expectation(for: retained, evaluatedWith: app.staticTexts["localPortrait.status"])
        waitForExpectations(timeout: 10)
        try verifyPortrait(color: .green, screenshot: "ios15-invalid-retains")

        tap(app.buttons["localPortrait.clear"])
        XCTAssertFalse(app.images["localPortrait.image"].exists)
        XCTAssertTrue(app.staticTexts["尚未选取图片"].exists)
        tap(app.buttons["action.connectMock"])
        tap(app.tabBars.buttons["设置"])
        tap(app.buttons["action.disconnect"])
        XCTAssertEqual(app.staticTexts["mock.sentCount"].label, "0")
        tap(app.tabBars.buttons["对话"])
        let draft = app.textViews["chat.draft"]
        tap(draft)
        draft.typeText("Unsent portrait coverage")
        tap(app.buttons["keyboard.dismiss"])
        tap(app.tabBars.buttons["陪伴"])
        XCTAssertEqual(app.staticTexts["connection.status"].label, "Mock 离线")
        try selectFile(folder: "IOS-15 A", name: "Portrait")
        try verifyPortrait(color: .pink, screenshot: "ios15-mock-offline-pixels")
        tap(app.tabBars.buttons["对话"])
        XCTAssertEqual(draft.value as? String, "Unsent portrait coverage")
        tap(app.tabBars.buttons["设置"])
        XCTAssertEqual(app.staticTexts["mock.sentCount"].label, "0")
        tap(app.buttons["action.clearCache"])
        tap(app.buttons["action.confirmClearCache"])
        tap(app.tabBars.buttons["陪伴"])
        XCTAssertTrue(app.staticTexts["尚未选取图片"].exists)

        try selectFile(folder: "IOS-15 A", name: "Portrait")
        tap(app.tabBars.buttons["设置"])
        tap(app.buttons["action.revoke"])
        tap(app.buttons["action.confirmRevoke"])
        tap(app.tabBars.buttons["陪伴"])
        XCTAssertTrue(app.staticTexts["尚未选取图片"].exists)

        try selectFile(folder: "IOS-15 A", name: "Portrait")
        tap(app.tabBars.buttons["设置"])
        tap(app.buttons["action.reset"])
        tap(app.buttons["action.confirmReset"])
        tap(app.tabBars.buttons["陪伴"])
        XCTAssertTrue(app.staticTexts["尚未选取图片"].exists)

        try selectFile(folder: "IOS-15 A", name: "Portrait")
        app.terminate()
        app.launch()
        XCTAssertTrue(app.staticTexts["尚未选取图片"].exists)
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
        app.launch()
        XCTAssertTrue(app.navigationBars["陪伴"].exists)
        XCTAssertFalse(app.navigationBars["Core 对话"].exists)
        if environment["IOS15_RELEASE_PROBE"] != nil {
            tap(app.buttons["action.connectMock"])
            XCTAssertTrue(app.staticTexts["avatar.status"].exists)
            XCTAssertEqual(app.staticTexts["avatar.status"].label, "角色占位")
            XCTAssertFalse(app.buttons["action.pauseAvatar"].exists)
            XCTAssertFalse(app.staticTexts["avatar.generation"].exists)
        }
        try selectFile(folder: "IOS-15 A", name: "Portrait")
        try verifyPortrait(color: .pink, screenshot: "ios15-portrait-layout")
        if environment["IOS15_RESIDENCY"] == "1" {
            let start = ContinuousClock.now
            let deadline = start + .seconds(1800)
            print("IOS-15 residency started \(Date().ISO8601Format())")
            while ContinuousClock.now < deadline {
                try await Task.sleep(until: min(.now + .seconds(30), deadline), clock: .continuous)
                XCTAssertEqual(app.state, .runningForeground)
                XCTAssertTrue(app.images["localPortrait.image"].isHittable)
            }
            print("IOS-15 residency ended \(Date().ISO8601Format()) elapsed \(start.duration(to: .now))")
            try verifyPortrait(color: .pink, screenshot: "ios15-residency-end")
        }
        XCUIDevice.shared.orientation = .landscapeLeft
        let window = app.windows.firstMatch
        let rotated = NSPredicate { _, _ in window.frame.width > window.frame.height }
        let rotation = XCTNSPredicateExpectation(predicate: rotated, object: nil)
        await fulfillment(of: [rotation], timeout: 15)
        reveal(app.images["localPortrait.image"])
        XCTAssertTrue(app.images["localPortrait.image"].isHittable)
        capture("ios15-landscape-layout")
        tap(app.buttons["localPortrait.clear"])
        XCTAssertFalse(app.images["localPortrait.image"].exists)
        XCTAssertTrue(app.buttons["localPortrait.choose"].exists)
        if environment["IOS15_RESIDENCY"] == "1" {
            app.terminate()
            XCTAssertEqual(app.state, .notRunning)
            app.launch()
            XCTAssertTrue(app.staticTexts["尚未选取图片"].exists)
            XCTAssertFalse(app.images["localPortrait.image"].exists)
            capture("ios15-relaunch-empty")
        }
    }

    private var pickerCancel: XCUIElement {
        app.buttons.matching(NSPredicate(format: "label IN %@", ["Cancel", "取消"])).firstMatch
    }

    private func selectFile(folder: String, name: String) throws {
        tap(app.buttons["localPortrait.choose"])
        XCTAssertTrue(pickerCancel.waitForExistence(timeout: 15), app.debugDescription)
        // The system picker restores its most recent location.
        let browse = app.tabBars.buttons.matching(NSPredicate(format: "label IN %@", ["Browse", "浏览"])).firstMatch
        let local = app.cells.matching(NSPredicate(format: "label IN %@",
                                                   ["On My iPhone", "我的 iPhone", "我的iPhone"])).firstMatch
        let fixtures = app.cells["IOS-15 Fixtures"]
        let directory = app.cells[folder]
        let title = app.buttons.matching(NSPredicate(format: "label BEGINSWITH %@", folder + ",")).firstMatch
        let target = app.cells[name]
        for _ in 0..<6 {
            if title.exists {
                tap(target)
                return
            }
            if directory.exists {
                tap(directory)
                tap(target)
                return
            }
            if fixtures.exists {
                tap(fixtures)
                continue
            }
            if local.exists {
                tap(local)
                continue
            }
            if browse.exists && !browse.isSelected {
                browse.tap()
                continue
            }
            let back = app.buttons["BackButton"]
            if back.exists {
                back.tap()
                continue
            }
            if browse.exists { browse.tap() }
        }
        XCTFail("System Files picker could not reach \(folder). \(app.debugDescription)")
    }

    private enum TestFailure: Error { case portraitMissing }
    private enum FixtureColor { case pink, green }

    private func verifyPortrait(color: FixtureColor, screenshot: String) throws {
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
        switch color {
        case .pink:
            XCTAssertGreaterThan(pixels[0], 180)
            XCTAssertLessThan(pixels[1], 90)
            XCTAssertGreaterThan(pixels[2], 100)
        case .green:
            XCTAssertLessThan(pixels[0], 100)
            XCTAssertGreaterThan(pixels[1], 110)
            XCTAssertLessThan(pixels[2], 120)
        }
        XCTAssertLessThan(abs(Int(pixels[4]) - Int(pixels[5])), 40, "Transparent half shows neutral panel")
        XCTAssertLessThan(abs(Int(pixels[5]) - Int(pixels[6])), 40)
        capture(screenshot)
    }

    private func reveal(_ element: XCUIElement) {
        for _ in 0..<5 {
            if element.isHittable { return }
            let frame = element.frame
            let window = app.windows.firstMatch.frame
            if !frame.isEmpty && frame.midY < window.midY {
                app.swipeDown(velocity: .slow)
            } else {
                app.swipeUp(velocity: .slow)
            }
        }
    }

    private func tap(_ element: XCUIElement, file: StaticString = #filePath, line: UInt = #line) {
        XCTAssertTrue(element.waitForExistence(timeout: 10), "\(element)\n\(app.debugDescription)", file: file, line: line)
        reveal(element)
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
