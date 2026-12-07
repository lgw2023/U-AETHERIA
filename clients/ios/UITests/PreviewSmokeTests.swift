import XCTest
import UIKit

/// Exercises the actual SwiftUI app with synthetic data. IOS-04 also uses a
/// separately launched Host/Core and its private, disposable persistent profile.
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
        startMock()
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
        startMock()
        selectTab("设置")
        tapButton("action.disconnect")
        selectTab("对话")

        let draft = "offline draft remains unsent"
        typeNewMockDraft(draft)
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
        startMock()
        selectTab("对话")
        typeNewMockDraft("synthetic draft cleared after revoke")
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

        startMock()
        selectTab("对话")
        let draft = "maximum type synthetic draft"
        typeNewMockDraft(draft)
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
        startMock()
        selectTab("对话")
        let draft = "landscape synthetic draft"
        typeNewMockDraft(draft)

        rotateToLandscape()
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
        XCTAssertTrue(app.descendants(matching: .any)
            .matching(identifier: "chat.message.mock-companion-1").firstMatch.waitForExistence(timeout: 5))
        XCTAssertEqual(app.descendants(matching: .any)
            .matching(identifier: "chat.message.mock-companion-1").count, 1)
        capture("landscape-sent-message-after-tab-round-trip")
        selectTab("设置")
        reveal(count)
        XCTAssertEqual(count.label, "1")
    }

    @MainActor
    func testRendererFirstFrameRenewsAfterTabAndBackgroundAndClearsWithCache() throws {
        try launchRendererFixture()
        startMock()
        assertAvatarStatus("合成渲染测试")
        assertAvatarMode("animated")
        let initialGeneration = try rendererGeneration()
        XCTAssertGreaterThan(initialGeneration, 0)
        capture("renderer-first-frame")

        selectTab("设置")
        selectTab("陪伴")
        let returnedGeneration = try rendererGeneration(after: initialGeneration)
        assertAvatarStatus("合成渲染测试")
        assertAvatarMode("animated")
        capture("renderer-tab-return-first-frame")

        XCUIDevice.shared.press(.home)
        let background = XCTNSPredicateExpectation(
            predicate: NSPredicate { candidate, _ in
                guard let application = candidate as? XCUIApplication else { return false }
                return application.state == .runningBackground
                    || application.state == .runningBackgroundSuspended
            }, object: app
        )
        XCTAssertEqual(XCTWaiter.wait(for: [background], timeout: 5), .completed)
        app.activate()
        XCTAssertTrue(app.wait(for: .runningForeground, timeout: 5))
        _ = try rendererGeneration(after: returnedGeneration)
        assertAvatarStatus("合成渲染测试")
        assertAvatarMode("animated")
        capture("renderer-background-return-first-frame")

        selectTab("对话")
        let draft = "synthetic draft cleared with renderer"
        typeNewMockDraft(draft)
        tapButton("keyboard.dismiss")
        selectTab("设置")
        tapButton("action.clearCache")
        tapButton("action.confirmClearCache")
        selectTab("陪伴")

        let absent = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "exists == false"), object: avatarStatus
        )
        XCTAssertEqual(XCTWaiter.wait(for: [absent], timeout: 5), .completed)
        XCTAssertFalse(app.staticTexts.matching(identifier: "avatar.generation").firstMatch.exists)
        let load = app.buttons.matching(identifier: "action.loadSampleCache").firstMatch
        reveal(load)
        XCTAssertTrue(load.isEnabled)
        capture("renderer-cleared-companion")

        selectTab("对话")
        XCTAssertEqual(messageRows.count, 0)
        XCTAssertFalse((draftField.value as? String ?? "").contains(draft))
        XCTAssertFalse(app.buttons.matching(identifier: "action.sendMock").firstMatch.isEnabled)
        capture("renderer-cleared-chat")
    }

    @MainActor
    func testRendererPauseResumeAndReduceMotionFixtureUseFreshStaticFrames() throws {
        try launchRendererFixture()
        startMock()
        assertAvatarStatus("合成渲染测试")
        assertAvatarMode("animated")
        let initialGeneration = try rendererGeneration()

        tapButton("action.pauseAvatar")
        let staticGeneration = try rendererGeneration(after: initialGeneration)
        assertAvatarStatus("合成渲染测试")
        assertAvatarMode("static")
        let pause = app.buttons.matching(identifier: "action.pauseAvatar").firstMatch
        reveal(pause)
        XCTAssertEqual(pause.label, "恢复动态")
        capture("renderer-user-paused-static")

        tapButton("action.pauseAvatar")
        _ = try rendererGeneration(after: staticGeneration)
        assertAvatarStatus("合成渲染测试")
        assertAvatarMode("animated")
        reveal(pause)
        XCTAssertEqual(pause.label, "停止动态")
        capture("renderer-user-resumed")

        try launchRendererFixture(additionalArguments: ["--preview-ui-test-reduce-motion"])
        let scope = XCTAttachment(string:
            "DEBUG process-local Reduce Motion policy fixture. " +
            "The system setting was not changed; this does not claim a system-setting or VoiceOver acceptance run."
        )
        scope.name = "renderer-reduce-motion-fixture-scope"
        scope.lifetime = .keepAlways
        add(scope)
        startMock()
        assertAvatarStatus("合成渲染测试")
        assertAvatarMode("static")
        let fixture = app.staticTexts.matching(identifier: "avatar.reduceMotionFixture").firstMatch
        reveal(fixture)
        XCTAssertTrue(fixture.label.contains("未更改系统设置"))
        let limited = app.buttons.matching(identifier: "action.pauseAvatar").firstMatch
        reveal(limited)
        XCTAssertFalse(limited.isEnabled)
        capture("renderer-reduce-motion-fixture-static")
    }

    @MainActor
    func testRendererFailureAndExplicitRetryDoNotBlockMockConversation() throws {
        try launchRendererFixture(environmentKey: "AETHERIA_RENDERER_FAILURE_URL")
        startMock()
        assertAvatarStatus("角色画面暂不可用")
        let failedGeneration = try rendererGeneration()
        let retry = app.buttons.matching(identifier: "action.retryAvatar").firstMatch
        reveal(retry)
        XCTAssertTrue(retry.isEnabled)
        capture("renderer-load-failure")

        tapButton("action.retryAvatar")
        let retriedGeneration = try rendererGeneration(after: failedGeneration)
        assertAvatarStatus("角色画面暂不可用")
        reveal(retry)
        XCTAssertTrue(retry.isEnabled)
        capture("renderer-explicit-retry-failure")

        selectTab("对话")
        let draft = "synthetic chat while renderer is unavailable"
        typeNewMockDraft(draft)
        tapButton("keyboard.dismiss")
        tapButton("action.sendMock")
        XCTAssertFalse((draftField.value as? String ?? "").contains(draft))
        selectTab("设置")
        let count = app.staticTexts.matching(identifier: "mock.sentCount").firstMatch
        reveal(count)
        XCTAssertEqual(count.label, "1")
        capture("renderer-failure-mock-send-succeeds")

        selectTab("陪伴")
        _ = try rendererGeneration(after: retriedGeneration)
        assertAvatarStatus("角色画面暂不可用")
        selectTab("对话")
        let sent = app.descendants(matching: .any).matching(identifier: "chat.message.mock-user-1")
        XCTAssertEqual(sent.count, 1)
        reveal(sent.firstMatch)
        XCTAssertTrue(sent.firstMatch.label.contains(draft))
        XCTAssertTrue(app.descendants(matching: .any)
            .matching(identifier: "chat.message.mock-companion-1").firstMatch.waitForExistence(timeout: 5))
        XCTAssertEqual(app.descendants(matching: .any)
            .matching(identifier: "chat.message.mock-companion-1").count, 1)
        capture("renderer-failure-keeps-sent-message")
    }

    @MainActor
    func testDialogueStreamRequiresSnapshotAndKeepsNextDraft() {
        launchDialogueFixture()
        enterDialogueDraft("first explicit streaming submission")
        tapDialogueControl("action.sendMock")
        assertDialoguePhase("accepted")
        let requestID = app.staticTexts["dialogue.requestID"].label
        let turnID = app.staticTexts["dialogue.turnID"].label
        XCTAssertFalse(app.descendants(matching: .any)
            .matching(identifier: "chat.message.mock-companion-1").firstMatch.exists)

        tapDialogueControl("action.advanceDialogueFixture")
        assertDialoguePhase("streaming")
        let partial = app.staticTexts["dialogue.partial"]
        XCTAssertTrue(partial.label.contains("Mock 已收到第 1 条预览消息。"))
        enterDialogueDraft("next draft remains editable")
        XCTAssertFalse(app.buttons["action.sendMock"].isEnabled)
        for _ in 0..<3 { tapDialogueControl("action.advanceDialogueFixture") }
        assertDialoguePhase("streaming")
        let completeProvisionalText = partial.label
        tapDialogueControl("action.advanceDialogueFixture")
        assertDialoguePhase("reconciling")
        XCTAssertFalse(app.descendants(matching: .any)
            .matching(identifier: "chat.message.mock-companion-1").firstMatch.exists)
        injectLateDialogueAndWait()
        assertDialoguePhase("reconciling")
        XCTAssertEqual(partial.label, completeProvisionalText)
        capture("dialogue-completion-hint-awaits-snapshot")

        tapDialogueControl("action.reconcileDialogue")
        assertDialoguePhase("completed")
        XCTAssertFalse(partial.exists)
        assertDialogueReply(sequence: 1)
        XCTAssertEqual(draftField.value as? String, "next draft remains editable")
        XCTAssertTrue(app.buttons["action.sendMock"].isEnabled)
        XCTAssertEqual(app.staticTexts["dialogue.requestID"].label, requestID)
        XCTAssertEqual(app.staticTexts["dialogue.turnID"].label, turnID)
        injectLateDialogueAndWait()
        assertDialoguePhase("completed")
        assertDialogueReply(sequence: 1)
        capture("dialogue-committed-once-next-draft-preserved")
        assertSubmissionCount("1")
    }

    @MainActor
    func testDialogueCancellationRetiresStreamBeforeFinalState() {
        launchDialogueFixture()
        enterDialogueDraft("cancel this synthetic generation")
        tapDialogueControl("action.sendMock")
        assertDialoguePhase("accepted")
        tapDialogueControl("action.advanceDialogueFixture")
        assertDialoguePhase("streaming")
        let partial = app.staticTexts["dialogue.partial"].label
        enterDialogueDraft("new draft after stopping")

        tapDialogueControl("action.stopDialogue")
        assertDialoguePhase("cancelRequested")
        XCTAssertTrue(app.staticTexts["dialogue.cancellation"].label.contains("尚未确认回合停止"))
        XCTAssertFalse(app.buttons["action.stopDialogue"].isEnabled)
        injectLateDialogueAndWait()
        assertDialoguePhase("cancelRequested")
        XCTAssertEqual(app.staticTexts["dialogue.partial"].label, partial)
        XCTAssertFalse(app.descendants(matching: .any)
            .matching(identifier: "chat.message.mock-companion-1").firstMatch.exists)
        capture("dialogue-cancel-accepted-not-yet-terminal")

        tapDialogueControl("action.reconcileDialogue")
        assertDialoguePhase("interrupted")
        XCTAssertTrue(app.staticTexts["dialogue.cancellation"].label.contains("停止操作已完成"))
        XCTAssertFalse(app.staticTexts["dialogue.partial"].exists)
        XCTAssertEqual(draftField.value as? String, "new draft after stopping")
        XCTAssertTrue(app.buttons["action.sendMock"].isEnabled)
        injectLateDialogueAndWait()
        assertDialoguePhase("interrupted")
        XCTAssertEqual(app.descendants(matching: .any)
            .matching(identifier: "chat.message.mock-user-1").count, 1)
        XCTAssertEqual(app.descendants(matching: .any)
            .matching(identifier: "chat.message.mock-companion-1").count, 0)
        capture("dialogue-interrupted-late-delta-rejected")
        assertSubmissionCount("1")
    }

    @MainActor
    func testDialogueReconnectAndBackgroundQueryOriginalTurnWithoutResending() {
        launchDialogueFixture()
        enterDialogueDraft("accepted before disconnect")
        tapDialogueControl("action.sendMock")
        assertDialoguePhase("accepted")
        tapDialogueControl("action.advanceDialogueFixture")
        assertDialoguePhase("streaming")
        let requestID = app.staticTexts["dialogue.requestID"].label
        let turnID = app.staticTexts["dialogue.turnID"].label
        enterDialogueDraft("offline draft is a separate submission")

        selectTab("设置")
        tapButton("action.disconnect")
        XCTAssertEqual(app.staticTexts["mock.sentCount"].label, "1")
        selectTab("对话")
        assertDialoguePhase("reconciling")
        XCTAssertEqual(app.staticTexts["dialogue.status"].label, "等待重连后核对")
        XCTAssertFalse(app.buttons["action.reconcileDialogue"].isEnabled)
        let offlinePartial = app.staticTexts["dialogue.partial"].label
        injectLateDialogueAndWait()
        XCTAssertEqual(app.staticTexts["dialogue.partial"].label, offlinePartial)
        XCTAssertEqual(draftField.value as? String, "offline draft is a separate submission")

        selectTab("设置")
        tapButton("action.reconnect")
        XCTAssertEqual(app.staticTexts["mock.sentCount"].label, "1")
        selectTab("对话")
        assertDialoguePhase("completed")
        XCTAssertEqual(app.staticTexts["dialogue.requestID"].label, requestID)
        XCTAssertEqual(app.staticTexts["dialogue.turnID"].label, turnID)
        XCTAssertEqual(draftField.value as? String, "offline draft is a separate submission")
        assertDialogueReply(sequence: 1)
        capture("dialogue-reconnect-queries-original-turn")

        // Only this explicit second send may increase the count. The next scene
        // round trip must recover its authority snapshot without another submit.
        tapDialogueControl("action.sendMock")
        assertDialoguePhase("accepted")
        tapDialogueControl("action.advanceDialogueFixture")
        assertDialoguePhase("streaming")
        let secondRequest = app.staticTexts["dialogue.requestID"].label
        let secondTurn = app.staticTexts["dialogue.turnID"].label
        XCTAssertNotEqual(secondRequest, requestID)
        XCUIDevice.shared.press(.home)
        let background = XCTNSPredicateExpectation(
            predicate: NSPredicate { candidate, _ in
                guard let application = candidate as? XCUIApplication else { return false }
                return application.state == .runningBackground
                    || application.state == .runningBackgroundSuspended
            }, object: app
        )
        XCTAssertEqual(XCTWaiter.wait(for: [background], timeout: 5), .completed)
        app.activate()
        XCTAssertTrue(app.wait(for: .runningForeground, timeout: 5))
        assertDialoguePhase("completed")
        XCTAssertEqual(app.staticTexts["dialogue.requestID"].label, secondRequest)
        XCTAssertEqual(app.staticTexts["dialogue.turnID"].label, secondTurn)
        assertDialogueReply(sequence: 2)
        injectLateDialogueAndWait()
        assertDialoguePhase("completed")
        capture("dialogue-background-return-queries-original-turn")
        assertSubmissionCount("2")
    }

    @MainActor
    func testDialogueClearRevokeAndResetRejectRetiredCallbacks() {
        launchDialogueFixture()
        enterDialogueDraft("clear while streaming")
        tapDialogueControl("action.sendMock")
        assertDialoguePhase("accepted")
        tapDialogueControl("action.advanceDialogueFixture")
        assertDialoguePhase("streaming")
        selectTab("设置")
        tapButton("action.clearCache")
        tapButton("action.confirmClearCache")
        selectTab("对话")
        assertDialoguePhase("idle")
        XCTAssertEqual(messageRows.count, 0)
        injectLateDialogueAndWait()
        assertDialoguePhase("idle")
        XCTAssertEqual(messageRows.count, 0)
        XCTAssertFalse(app.staticTexts["dialogue.partial"].exists)
        reveal(app.descendants(matching: .any).matching(identifier: "chat.empty").firstMatch)
        capture("dialogue-cleared-late-callback-does-not-restore")

        tapDialogueControl("action.loadSampleCache")
        enterDialogueDraft("revoke while streaming")
        tapDialogueControl("action.sendMock")
        assertDialoguePhase("accepted")
        tapDialogueControl("action.advanceDialogueFixture")
        assertDialoguePhase("streaming")
        selectTab("设置")
        tapButton("action.revoke")
        tapButton("action.confirmRevoke")
        selectTab("对话")
        assertDialoguePhase("idle")
        injectLateDialogueAndWait()
        XCTAssertEqual(messageRows.count, 0)
        XCTAssertFalse(draftField.isEnabled)
        XCTAssertFalse(app.staticTexts["dialogue.partial"].exists)
        capture("dialogue-revoked-late-callback-does-not-restore")

        selectTab("设置")
        tapButton("action.reset")
        tapButton("action.confirmReset")
        startMock()
        selectTab("对话")
        enterDialogueDraft("new session after reset")
        tapDialogueControl("action.sendMock")
        assertDialoguePhase("accepted")
        let newRequest = app.staticTexts["dialogue.requestID"].label
        injectLateDialogueAndWait()
        assertDialoguePhase("accepted")
        XCTAssertEqual(app.staticTexts["dialogue.requestID"].label, newRequest)
        XCTAssertFalse(app.staticTexts["dialogue.partial"].exists)
        XCTAssertEqual(app.descendants(matching: .any)
            .matching(identifier: "chat.message.mock-user-1").count, 1)
        XCTAssertEqual(app.descendants(matching: .any)
            .matching(identifier: "chat.message.mock-companion-1").count, 0)
        capture("dialogue-reset-reused-receipt-rejects-old-lease")
        assertSubmissionCount("1")
    }

    @MainActor
    func testCoreSessionCommitsRealCoreReplyOnce() throws {
        try launchCoreFixture()
        let input = "ios04 native persistent operation"
        enterCoreDraft(input)
        tapCoreControl("core.action.send")
        assertCoreLabel("core.status", "Core 回复已核对")
        assertCoreLabel("core.committed", "mock reply")
        XCTAssertEqual(app.staticTexts["core.submitted"].label, input)
        XCTAssertEqual(app.staticTexts.matching(identifier: "core.committed").count, 1)
        XCTAssertFalse(app.staticTexts["core.partial"].exists)
        reveal(app.staticTexts["core.committed"])
        capture("core-default-authoritative-reply")

        let receipt = coreReceipt()
        XCTAssertEqual(readCoreValue("core.phase"), "completed")
        XCTAssertEqual(readCoreValue("core.submissionCount"), "1")
        attachCoreReceipt(receipt, name: "core-default-persistent-receipt")
    }

    @MainActor
    func testCoreSessionCancelUsesActualAcceptedReceipt() throws {
        try launchCoreFixture()
        // The unchanged input is the existing M0 mock adapter's bounded hold
        // scenario. The App and bridge do not fabricate a streaming phase.
        enterCoreDraft("hold")
        tapCoreControl("core.action.send")
        assertCoreLabel("core.partial", "mock")
        enterCoreDraft("next draft after real cancellation")
        tapCoreControl("core.action.cancel")
        assertCoreLabel("core.status", "Core 回合已停止")
        XCTAssertTrue(app.staticTexts["core.cancellation"].label.contains("已受理"))
        XCTAssertFalse(app.staticTexts["core.committed"].exists)
        XCTAssertFalse(app.staticTexts["core.partial"].exists)
        XCTAssertEqual(coreDraft.value as? String, "next draft after real cancellation")
        reveal(app.staticTexts["core.cancellation"])
        capture("core-cancel-real-acceptance-and-terminal")

        let receipt = coreReceipt()
        XCTAssertEqual(readCoreValue("core.phase"), "interrupted")
        XCTAssertEqual(readCoreValue("core.cancelAccepted"), "true")
        XCTAssertEqual(readCoreValue("core.submissionCount"), "1")
        attachCoreReceipt(receipt, name: "core-cancel-persistent-receipt")
    }

    @MainActor
    func testCoreSessionReconnectAndHomePreserveOperationAndDraft() throws {
        try launchCoreFixture()
        enterCoreDraft("hold")
        tapCoreControl("core.action.send")
        assertCoreLabel("core.partial", "mock")
        let nextDraft = "kept across reconnect and Home"
        enterCoreDraft(nextDraft)
        let original = coreReceipt()
        let originalLease = coreAppliedLease()

        tapCoreControl("core.action.disconnect")
        assertCoreLabel("core.connectionStatus", "Core 未连接")
        selectCoreTab("对话")
        XCTAssertEqual(coreDraft.value as? String, nextDraft)
        XCTAssertFalse(app.buttons["core.action.send"].isEnabled)
        selectCoreTab("连接")
        tapCoreControl("core.action.reconnect")
        assertCoreLabel("core.connectionStatus", "Mac Core 已连接")
        waitForCoreAppliedLease(after: originalLease)
        let reconnected = coreReceipt()
        XCTAssertEqual(reconnected, original)
        XCTAssertEqual(readCoreValue("core.submissionCount"), "1")
        let beforeHomeLease = coreAppliedLease()

        XCUIDevice.shared.press(.home)
        app.activate()
        XCTAssertTrue(app.wait(for: .runningForeground, timeout: 10))
        assertCoreLabel("core.connectionStatus", "Mac Core 已连接")
        // Only a successfully applied response from a new callback lease may
        // satisfy this check. A final pre-Home poll uses the old lease.
        waitForCoreAppliedLease(after: beforeHomeLease)
        let foreground = coreReceipt()
        XCTAssertEqual(foreground, original)
        XCTAssertEqual(readCoreValue("core.submissionCount"), "1")
        attachCoreReceipt(foreground, name: "core-home-original-operation",
                          recoveryLeases: (beforeReconnect: originalLease, afterReconnect: beforeHomeLease))
        selectCoreTab("对话")
        XCTAssertEqual(coreDraft.value as? String, nextDraft)
        reveal(coreDraft)
        capture("core-home-keeps-unsent-draft")

        // Finish this actual held operation so the next test sharing the bridge
        // cannot inherit an active job. Cleanup never creates a second submit.
        tapCoreControl("core.action.cancel")
        assertCoreLabel("core.status", "Core 回合已停止")
        XCTAssertEqual(coreDraft.value as? String, nextDraft)
        XCTAssertEqual(coreReceipt(), original)
        XCTAssertEqual(readCoreValue("core.submissionCount"), "1")
    }

    @MainActor
    func testCoreSessionLostSubmitResponseQueriesOriginalOperation() throws {
        try launchCoreFixture(environmentKey: "AETHERIA_CORE_DROP_CONFIG_BASE64")
        let input = "ios04 submitted despite lost HTTP response"
        enterCoreDraft(input)
        tapCoreControl("core.action.send")
        assertCoreLabel("core.status", "Core 结果待核对")
        XCTAssertTrue(app.staticTexts["core.error"].exists)
        XCTAssertFalse(app.staticTexts["core.committed"].exists)
        let originalOperation = coreReceipt().operation
        XCTAssertEqual(readCoreValue("core.submissionCount"), "1")
        selectCoreTab("对话")
        reveal(coreDraft)
        coreDraft.tap()
        app.typeText("unsent after dropped")
        let draftFrame = coreDraft.frame
        let reconcile = app.buttons["core.action.reconcile"]
        XCTAssertTrue(reconcile.isEnabled && reconcile.isHittable)
        reconcile.tap()
        assertCoreLabel("core.status", "Core 回复已核对")
        assertCoreLabel("core.committed", "mock reply")
        XCTAssertEqual(app.staticTexts["core.submitted"].label, input)
        XCTAssertTrue(app.keyboards.firstMatch.exists)
        XCTAssertTrue(coreDraft.isHittable)
        XCTAssertEqual(coreDraft.frame.midY, draftFrame.midY, accuracy: 2)
        app.typeText(" receipt")
        XCTAssertEqual(coreDraft.value as? String, "unsent after dropped receipt")
        tapButton("core.keyboard.dismiss")
        XCTAssertTrue(waitForKeyboardHidden())
        XCTAssertEqual(app.staticTexts.matching(identifier: "core.committed").count, 1)
        reveal(app.staticTexts["core.committed"])
        capture("core-lost-submit-response-reconciles")
        let recovered = coreReceipt()
        XCTAssertEqual(recovered.operation, originalOperation)
        XCTAssertEqual(readCoreValue("core.submissionCount"), "1")
        attachCoreReceipt(recovered, name: "core-lost-response-original-operation")
    }

    private struct CoreReceipt: Equatable {
        let operation: String
        let turn: String
        let generation: String
    }

    @MainActor
    func testCoreHistoryPagingKeepsSnapshotUntilExplicitLatest() throws {
        try launchCoreFixture(environmentKey: "AETHERIA_CORE_HISTORY_CONFIG_BASE64", historyEvidence: true)
        selectCoreTab("历史")
        var pages = [try readHistoryPage()]
        let snapshot = try historyInteger(pages[0], "as_of")
        var seen = Set(try historySequences(pages[0]))
        for _ in 0..<8 {
            guard pages.last?["has_older"] as? Bool == true else { break }
            tapCoreControl("core.history.older")
            let page = try readHistoryPage()
            XCTAssertEqual(try historyInteger(page, "as_of"), snapshot)
            let sequences = try historySequences(page)
            XCTAssertTrue(seen.isDisjoint(with: sequences), "History pages repeated committed records")
            seen.formUnion(sequences)
            pages.append(page)
        }
        XCTAssertGreaterThanOrEqual(pages.count, 3)
        XCTAssertEqual(pages.last?["has_older"] as? Bool, false)
        XCTAssertGreaterThan(seen.count, 40)
        tapCoreControl("core.history.newer")
        let olderPage = try readHistoryPage()
        XCTAssertEqual(try historySequences(olderPage), try historySequences(pages[pages.count - 2]))
        pages.append(olderPage)

        selectCoreTab("对话")
        let input = "ios05 native new message while reading old history"
        enterCoreDraft(input)
        tapCoreControl("core.action.send")
        assertCoreLabel("core.status", "Core 回复已核对")
        assertCoreLabel("core.committed", "mock reply")
        enterCoreDraft("unsent draft while browsing history")
        selectCoreTab("历史")
        let notice = app.staticTexts["core.history.notice"]
        let newMessage = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "label CONTAINS %@", "有新消息"), object: notice
        )
        XCTAssertEqual(XCTWaiter.wait(for: [newMessage], timeout: 10), .completed)
        let preserved = try readHistoryPage()
        XCTAssertEqual(try historyPageData(preserved), try historyPageData(olderPage))
        pages.append(preserved)
        capture("core-history-old-page-new-message-notice")
        tapCoreControl("core.history.latest")
        let latest = try readHistoryPage()
        XCTAssertGreaterThan(try historyInteger(latest, "as_of"), snapshot)
        XCTAssertEqual(latest["has_newer"] as? Bool, false)
        pages.append(latest)
        selectCoreTab("对话")
        XCTAssertEqual(coreDraft.value as? String, "unsent draft while browsing history")
        reveal(coreDraft)
        coreDraft.tap()
        XCTAssertTrue(app.keyboards.firstMatch.waitForExistence(timeout: 5))
        // Re-entering a populated field places the caret at the tap. Choose
        // the end of this LTR fixture explicitly before testing an append.
        coreDraft.coordinate(withNormalizedOffset: CGVector(dx: 0.96, dy: 0.78)).tap()
        app.typeText(" kept")
        XCTAssertEqual(coreDraft.value as? String, "unsent draft while browsing history kept")
        tapButton("core.keyboard.dismiss")
        let operation = try historyOperationEvidence()
        XCTAssertEqual(operation["submission_count"] as? Int, 1)
        XCTAssertEqual(operation["phase"] as? String, "completed")
        let items = try XCTUnwrap(latest["items"] as? [[String: Any]])
        XCTAssertTrue(items.contains { ($0["operation"] as? String) == (operation["operation"] as? String) })
        try attachNativeHistory("history-native-paging", pages: pages, operation: operation)
    }

    @MainActor
    func testCoreHistoryReadingPreservesActiveOperationAndRecovery() throws {
        try launchCoreFixture(environmentKey: "AETHERIA_CORE_HISTORY_CONFIG_BASE64", historyEvidence: true)
        selectCoreTab("历史")
        _ = try readHistoryPage()
        tapCoreControl("core.history.older")
        let before = try readHistoryPage()
        selectCoreTab("对话")
        enterCoreDraft("hold")
        tapCoreControl("core.action.send")
        assertCoreLabel("core.partial", "mock")
        enterCoreDraft("next draft survives independent history")
        let original = coreReceipt()
        selectCoreTab("历史")
        tapCoreControl("core.history.older")
        // Keep the in-flight part short enough for the actual 45-second Core
        // deadline. The full page is independently joined to SQLite later.
        let during = try readHistoryPage(maximumBodyAssertions: 1)
        XCTAssertEqual(try historyInteger(during, "as_of"), try historyInteger(before, "as_of"))
        XCTAssertLessThan(try historySequences(during).last ?? 0, try historySequences(before).first ?? 0)
        selectCoreTab("对话")
        assertCoreLabel("core.partial", "mock")
        XCTAssertEqual(coreDraft.value as? String, "next draft survives independent history")
        tapCoreControl("core.action.cancel")
        assertCoreLabel("core.status", "Core 回合已停止")
        XCTAssertEqual(coreReceipt(), original)
        XCTAssertEqual(readCoreValue("core.submissionCount"), "1")
        let operation = try historyOperationEvidence()
        XCTAssertEqual(operation["phase"] as? String, "interrupted")
        selectCoreTab("连接")
        let beforeReconnect = try historyAppliedLease()
        tapCoreControl("core.action.disconnect")
        selectCoreTab("历史")
        XCTAssertFalse(app.buttons["core.history.older"].isEnabled)
        let offline = try readHistoryPage()
        XCTAssertEqual(try historyPageData(offline), try historyPageData(during))
        selectCoreTab("连接")
        tapCoreControl("core.action.reconnect")
        assertCoreLabel("core.connectionStatus", "Mac Core 已连接")
        waitForHistoryAppliedLease(after: beforeReconnect)
        selectCoreTab("历史")
        assertCoreLabel("core.history.loading", "读取就绪")
        selectCoreTab("连接")
        // Capture the settled response after the history tab's onAppear check.
        // Do not start another status request before entering the background.
        let afterReconnect = try historyAppliedLease()
        XCUIDevice.shared.press(.home)
        let background = XCTNSPredicateExpectation(
            predicate: NSPredicate { candidate, _ in
                guard let application = candidate as? XCUIApplication else { return false }
                return application.state == .runningBackground || application.state == .runningBackgroundSuspended
            }, object: app
        )
        XCTAssertEqual(XCTWaiter.wait(for: [background], timeout: 5), .completed)
        app.activate()
        XCTAssertTrue(app.wait(for: .runningForeground, timeout: 10))
        selectCoreTab("连接")
        waitForHistoryAppliedLease(after: afterReconnect)
        let afterHome = try historyAppliedLease()
        let recovered = try readHistoryPage()
        XCTAssertEqual(try historyPageData(recovered), try historyPageData(during))
        XCTAssertEqual(coreReceipt(), original)
        XCTAssertEqual(readCoreValue("core.submissionCount"), "1")
        selectCoreTab("对话")
        XCTAssertEqual(coreDraft.value as? String, "next draft survives independent history")
        capture("core-history-recovery-preserves-current-operation-and-draft")
        try attachNativeHistory("history-native-active",
                                pages: [before, during, offline, recovered], operation: operation,
                                recovery: ["before_reconnect": beforeReconnect, "after_reconnect": afterReconnect,
                                           "after_home": afterHome])
    }

    @MainActor
    private func readHistoryPage(maximumBodyAssertions: Int = 20) throws -> [String: Any] {
        selectCoreTab("历史")
        let loaded = app.staticTexts["core.history.loaded"]
        XCTAssertTrue(loaded.exists || loaded.waitForExistence(timeout: 10))
        assertCoreLabel("core.history.loading", "读取就绪")
        selectCoreTab("连接")
        let raw = readCoreValue("core.history.receipt")
        let page = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(raw.utf8)) as? [String: Any])
        let items = try XCTUnwrap(page["items"] as? [[String: Any]])
        XCTAssertLessThanOrEqual(items.count, 20)
        selectCoreTab("历史")
        assertCoreLabel("core.history.loading", "读取就绪")
        for item in items.prefix(maximumBodyAssertions) {
            let seq = try historyInteger(item, "seq")
            if (item["content_omitted"] as? NSNumber)?.intValue == 1 {
                XCTAssertTrue(app.staticTexts["core.history.omitted.\(seq)"].exists)
            } else if let content = item["content"] as? String {
                let body = app.staticTexts["core.history.body.\(seq)"]
                XCTAssertTrue(body.exists, "History record \(seq) is missing from the native view")
                XCTAssertEqual(body.label, content)
            } else {
                XCTAssertTrue(app.staticTexts["core.history.noContent.\(seq)"].exists)
            }
        }
        return page
    }

    private func historyInteger(_ value: [String: Any], _ key: String) throws -> Int {
        try XCTUnwrap((value[key] as? NSNumber)?.intValue)
    }

    private func historySequences(_ page: [String: Any]) throws -> [Int] {
        try XCTUnwrap(page["items"] as? [[String: Any]]).map { try historyInteger($0, "seq") }
    }

    private func historyPageData(_ page: [String: Any]) throws -> Data {
        try JSONSerialization.data(withJSONObject: page, options: [.sortedKeys])
    }

    @MainActor
    private func historyAppliedLease() throws -> UInt64 {
        try XCTUnwrap(UInt64(readCoreValue("core.history.appliedLease")))
    }

    @MainActor
    private func waitForHistoryAppliedLease(after previous: UInt64) {
        let label = app.staticTexts["core.history.appliedLease"]
        XCTAssertTrue(label.exists || label.waitForExistence(timeout: 5))
        if let value = UInt64(label.label), value > previous { return }
        let applied = XCTNSPredicateExpectation(
            predicate: NSPredicate { candidate, _ in
                guard let value = UInt64((candidate as? XCUIElement)?.label ?? "") else { return false }
                return value > previous
            }, object: label
        )
        XCTAssertEqual(XCTWaiter.wait(for: [applied], timeout: 15), .completed,
                       "No new history response was applied after recovery")
    }

    @MainActor
    private func historyOperationEvidence() throws -> [String: Any] {
        selectCoreTab("对话")
        let submitted = readCoreValue("core.submitted")
        let response: Any = app.staticTexts["core.committed"].exists
            ? app.staticTexts["core.committed"].label as Any : NSNull()
        let identity = coreReceipt()
        return ["operation": identity.operation, "turn_id": identity.turn, "core_generation": identity.generation,
                "submission_count": try XCTUnwrap(Int(readCoreValue("core.submissionCount"))),
                "submitted_text": submitted, "response": response, "phase": readCoreValue("core.phase")]
    }

    @MainActor
    private func attachNativeHistory(_ scenario: String, pages: [[String: Any]],
                                     operation: [String: Any], recovery: [String: UInt64]? = nil) throws {
        var value: [String: Any] = ["scenario": scenario, "pages": pages, "operation": operation]
        if let recovery { value["recovery_leases"] = recovery }
        let data = try JSONSerialization.data(
            withJSONObject: value,
            options: [.sortedKeys, .prettyPrinted]
        )
        let receipt = XCTAttachment(string: try XCTUnwrap(String(data: data, encoding: .utf8)))
        receipt.name = scenario
        receipt.lifetime = .keepAlways
        add(receipt)
    }

    @MainActor
    func testCoreSearchPagingReturnsToSameResultsAndOriginal() throws {
        try launchCoreFixture(environmentKey: "AETHERIA_CORE_SEARCH_CONFIG_BASE64", searchEvidence: true)
        try submitSearchQuery("ios06", speaker: "user")
        var searches = [[String: Any]]()
        var locations = [[String: Any]]()
        var seen = Set<String>()
        var snapshot = 0
        for index in 0..<12 {
            let record = try readSearchRecord("initial-\(index)")
            let page = try searchPage(record)
            let ids = try searchMessageIDs(record)
            if index == 0 { snapshot = try historyInteger(page, "as_of") }
            XCTAssertEqual(try historyInteger(page, "as_of"), snapshot)
            XCTAssertTrue(seen.isDisjoint(with: ids), "Search repeated messages across batches")
            seen.formUnion(ids)
            searches.append(record)
            if page["next_position"] is NSNull { break }
            tapCoreControl("core.search.continue")
        }
        XCTAssertGreaterThanOrEqual(searches.count, 4)
        XCTAssertGreaterThanOrEqual(seen.count, 70)
        XCTAssertTrue(try searchPage(XCTUnwrap(searches.last))["next_position"] is NSNull)

        // Exercise the speaker filter using actual persistent assistant rows.
        try submitSearchQuery("mock reply", speaker: "assistant")
        let assistant = try readSearchRecord("assistant-filter")
        XCTAssertFalse(try searchItems(assistant).isEmpty)
        XCTAssertTrue(try searchItems(assistant).allSatisfy { $0["kind"] as? String == "assistant" })
        searches.append(assistant)

        try submitSearchQuery("ios06", speaker: "user")
        searches.append(try readSearchRecord("selection-first-batch"))
        tapCoreControl("core.search.continue")
        let selectedResults = try readSearchRecord("selected-results")
        searches.append(selectedResults)
        let items = try searchItems(selectedResults)
        XCTAssertGreaterThan(items.count, 12)
        let selected = items[12]
        let seq = try historyInteger(selected, "seq")
        let messageID = try XCTUnwrap(selected["message_id"] as? String)
        let open = app.buttons["core.search.open.\(seq)"]
        reveal(open)
        let firstFrame = open.frame
        let targetBody = app.staticTexts["core.search.context.body.\(seq)"]
        open.tap()
        XCTAssertTrue(targetBody.waitForExistence(timeout: 10))
        assertFullyVisible(targetBody)
        locations.append(try readLocationRecord("selection-warmup"))
        tapCoreControl("core.search.back")
        XCTAssertEqual(open.frame.minY, firstFrame.minY, accuracy: 2)
        let before = try searchReturnState(selectedResults, selectedSequence: seq)
        XCTAssertEqual(before["selected_message_id"] as? String, messageID)
        tapCoreControl("core.search.open.\(seq)")
        XCTAssertTrue(targetBody.waitForExistence(timeout: 10))
        assertFullyVisible(targetBody)
        locations.append(try readLocationRecord("selected"))
        tapCoreControl("core.search.context.older")
        locations.append(try readLocationRecord("older-context"))
        tapCoreControl("core.search.context.newer")
        let newer = try readLocationRecord("newer-context")
        locations.append(newer)
        let beforeBackCount = try historyInteger(newer, "request_count")
        tapCoreControl("core.search.back")
        let afterRecord = try readSearchRecord("returned-results")
        let after = try searchReturnState(afterRecord, selectedSequence: seq)
        XCTAssertEqual(try searchMessageIDs(afterRecord), try searchMessageIDs(selectedResults))
        XCTAssertEqual(after["selected_message_id"] as? String, messageID)
        XCTAssertEqual(try historyInteger(after, "request_count"), beforeBackCount)
        try assertSearchFramesEqual(before, after)
        capture("core-search-return-preserves-selected-result-and-position")

        selectCoreTab("对话")
        enterCoreDraft("ios06 native new message while reading search results")
        tapCoreControl("core.action.send")
        assertCoreLabel("core.status", "Core 回复已核对")
        assertCoreLabel("core.committed", "mock reply")
        enterCoreDraft("unsent draft while searching history")
        let frozen = try readSearchRecord("frozen-after-completed")
        XCTAssertEqual(try historyPageData(searchPage(frozen)), try historyPageData(searchPage(selectedResults)))
        searches.append(frozen)
        let frozenLocation = try readLocationRecord("frozen-after-completed", verifyVisible: false)
        XCTAssertEqual(try historyPageData(XCTUnwrap(frozenLocation["location"] as? [String: Any])),
                       try historyPageData(XCTUnwrap(newer["location"] as? [String: Any])))
        locations.append(frozenLocation)
        tapCoreControl("core.search.submit")
        let refreshed = try readSearchRecord("refreshed-after-completed")
        XCTAssertGreaterThan(try historyInteger(searchPage(refreshed), "as_of"), snapshot)
        searches.append(refreshed)

        selectCoreTab("对话")
        XCTAssertEqual(coreDraft.value as? String, "unsent draft while searching history")
        reveal(coreDraft)
        coreDraft.tap()
        XCTAssertTrue(app.keyboards.firstMatch.waitForExistence(timeout: 5))
        coreDraft.coordinate(withNormalizedOffset: CGVector(dx: 0.96, dy: 0.78)).tap()
        app.typeText(" kept")
        XCTAssertEqual(coreDraft.value as? String, "unsent draft while searching history kept")
        tapButton("core.keyboard.dismiss")
        let operation = try historyOperationEvidence()
        XCTAssertEqual(operation["submission_count"] as? Int, 1)
        XCTAssertEqual(operation["phase"] as? String, "completed")
        XCTAssertTrue(try searchItems(refreshed).contains {
            $0["operation"] as? String == operation["operation"] as? String
        })
        try attachNativeSearch("search-native-paging", searches: searches, locations: locations,
                               operation: operation,
                               returnState: ["before": before, "after": after,
                                             "before_back_request_count": beforeBackCount])
    }

    @MainActor
    func testCoreSearchEmptyBatchAndActiveOperationSurviveRecovery() throws {
        try launchCoreFixture(environmentKey: "AETHERIA_CORE_SEARCH_CONFIG_BASE64", searchEvidence: true)
        try submitSearchQuery("ios06 oldest", speaker: "all")
        let first = try readSearchRecord("empty-first")
        XCTAssertTrue(try searchItems(first).isEmpty)
        XCTAssertFalse(try searchPage(first)["next_position"] is NSNull)
        XCTAssertTrue(app.staticTexts["core.search.empty"].label.contains("继续查找"))
        var searches = [first]
        var found: [String: Any]?
        for index in 0..<4 {
            tapCoreControl("core.search.continue")
            var next = try readSearchRecord("empty-continue-\(index)")
            if !(try searchItems(next)).isEmpty {
                next["scenario"] = "empty-continued"
                found = next
                searches.append(next)
                break
            }
            searches.append(next)
        }
        let hit = try XCTUnwrap(found)
        let item = try XCTUnwrap(searchItems(hit).first)
        let seq = try historyInteger(item, "seq")
        tapCoreControl("core.search.open.\(seq)")
        let selected = try readLocationRecord("selected")
        selectCoreTab("对话")
        enterCoreDraft("hold")
        tapCoreControl("core.action.send")
        assertCoreLabel("core.partial", "mock")
        enterCoreDraft("next draft survives independent search")
        let originalOperation = coreReceipt()
        selectCoreTab("搜索")
        tapCoreControl("core.search.context.reload")
        // Limit native body assertions while the actual Core's 45-second hold
        // is live; the full accepted page is still joined to SQLite afterwards.
        let during = try readLocationRecord("during-active", maximumBodyAssertions: 1)
        XCTAssertEqual(try historyPageData(XCTUnwrap(during["location"] as? [String: Any])),
                       try historyPageData(XCTUnwrap(selected["location"] as? [String: Any])))
        selectCoreTab("对话")
        assertCoreLabel("core.partial", "mock")
        XCTAssertEqual(coreDraft.value as? String, "next draft survives independent search")
        tapCoreControl("core.action.cancel")
        assertCoreLabel("core.status", "Core 回合已停止")
        XCTAssertEqual(coreReceipt(), originalOperation)
        XCTAssertEqual(readCoreValue("core.submissionCount"), "1")
        let operation = try historyOperationEvidence()
        XCTAssertEqual(operation["phase"] as? String, "interrupted")

        selectCoreTab("连接")
        let beforeReconnect = try XCTUnwrap(UInt64(readCoreValue("core.search.locationLease")))
        let beforeCount = try XCTUnwrap(Int(readCoreValue("core.search.requestCount")))
        tapCoreControl("core.action.disconnect")
        selectCoreTab("搜索")
        XCTAssertFalse(app.buttons["core.search.context.reload"].isEnabled)
        let offline = try readLocationRecord("offline")
        selectCoreTab("连接")
        tapCoreControl("core.action.reconnect")
        assertCoreLabel("core.connectionStatus", "Mac Core 已连接")
        XCTAssertEqual(Int(readCoreValue("core.search.requestCount")), beforeCount)
        selectCoreTab("搜索")
        tapCoreControl("core.search.context.reload")
        let reconnected = try readLocationRecord("reconnected")
        let afterReconnect = try XCTUnwrap((reconnected["applied_lease"] as? NSNumber)?.uint64Value)
        XCTAssertGreaterThan(afterReconnect, beforeReconnect)
        selectCoreTab("连接")
        let countBeforeHome = try XCTUnwrap(Int(readCoreValue("core.search.requestCount")))
        XCUIDevice.shared.press(.home)
        let background = XCTNSPredicateExpectation(
            predicate: NSPredicate { candidate, _ in
                guard let application = candidate as? XCUIApplication else { return false }
                return application.state == .runningBackground || application.state == .runningBackgroundSuspended
            }, object: app
        )
        XCTAssertEqual(XCTWaiter.wait(for: [background], timeout: 5), .completed)
        app.activate()
        XCTAssertTrue(app.wait(for: .runningForeground, timeout: 10))
        selectCoreTab("连接")
        assertCoreLabel("core.connectionStatus", "Mac Core 已连接")
        XCTAssertEqual(Int(readCoreValue("core.search.requestCount")), countBeforeHome)
        selectCoreTab("搜索")
        tapCoreControl("core.search.context.reload")
        let home = try readLocationRecord("home")
        let afterHome = try XCTUnwrap((home["applied_lease"] as? NSNumber)?.uint64Value)
        XCTAssertGreaterThan(afterHome, afterReconnect)
        for record in [offline, reconnected, home] {
            XCTAssertEqual(try historyPageData(XCTUnwrap(record["location"] as? [String: Any])),
                           try historyPageData(XCTUnwrap(selected["location"] as? [String: Any])))
            XCTAssertEqual(record["query"] as? String, "ios06 oldest")
        }
        XCTAssertEqual(coreReceipt(), originalOperation)
        XCTAssertEqual(readCoreValue("core.submissionCount"), "1")
        selectCoreTab("对话")
        XCTAssertEqual(coreDraft.value as? String, "next draft survives independent search")
        reveal(coreDraft)
        coreDraft.tap()
        XCTAssertTrue(app.keyboards.firstMatch.waitForExistence(timeout: 5))
        coreDraft.coordinate(withNormalizedOffset: CGVector(dx: 0.96, dy: 0.78)).tap()
        app.typeText(" kept")
        XCTAssertEqual(coreDraft.value as? String, "next draft survives independent search kept")
        capture("core-search-recovery-keeps-query-original-operation-and-draft")
        try attachNativeSearch("search-native-active", searches: searches,
                               locations: [selected, during, offline, reconnected, home], operation: operation,
                               recovery: ["before_reconnect": beforeReconnect,
                                          "after_reconnect": afterReconnect, "after_home": afterHome])
    }

    @MainActor
    private func submitSearchQuery(_ query: String, speaker: String) throws {
        selectCoreTab("搜索")
        let field = app.descendants(matching: .any).matching(identifier: "core.search.query").firstMatch
        reveal(field)
        field.tap()
        XCTAssertTrue(app.keyboards.firstMatch.waitForExistence(timeout: 5))
        if let existing = field.value as? String, existing != "输入关键词", !existing.isEmpty {
            field.coordinate(withNormalizedOffset: CGVector(dx: 0.96, dy: 0.78)).tap()
            field.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: existing.count))
        }
        field.typeText(query)
        XCTAssertEqual(field.value as? String, query)
        tapButton("core.search.keyboard.dismiss")
        XCTAssertTrue(waitForKeyboardHidden())
        tapCoreControl("core.search.speaker.\(speaker)")
        tapCoreControl("core.search.submit")
    }

    @MainActor
    private func readSearchRecord(_ scenario: String) throws -> [String: Any] {
        selectCoreTab("搜索")
        XCTAssertTrue(app.staticTexts["core.search.loaded"].exists
                      || app.staticTexts["core.search.loaded"].waitForExistence(timeout: 10))
        assertCoreLabel("core.search.loading", "读取就绪")
        selectCoreTab("连接")
        var record = try XCTUnwrap(JSONSerialization.jsonObject(
            with: Data(readCoreValue("core.search.receipt").utf8)) as? [String: Any])
        record["scenario"] = scenario
        selectCoreTab("搜索")
        for item in try searchItems(record) {
            let seq = try historyInteger(item, "seq")
            let summary = app.staticTexts["core.search.summary.\(seq)"]
            XCTAssertTrue(summary.exists, "Missing native search result \(seq)")
            XCTAssertEqual(summary.label, item["summary"] as? String)
        }
        return record
    }

    @MainActor
    private func readLocationRecord(_ scenario: String, verifyVisible: Bool = true,
                                    maximumBodyAssertions: Int = 20) throws -> [String: Any] {
        selectCoreTab("搜索")
        if verifyVisible {
            XCTAssertTrue(app.staticTexts["core.search.context.loaded"].exists
                          || app.staticTexts["core.search.context.loaded"].waitForExistence(timeout: 10))
            assertCoreLabel("core.search.loading", "读取就绪")
        }
        selectCoreTab("连接")
        var record = try XCTUnwrap(JSONSerialization.jsonObject(
            with: Data(readCoreValue("core.search.locationReceipt").utf8)) as? [String: Any])
        record["scenario"] = scenario
        selectCoreTab("搜索")
        if verifyVisible {
            let location = try XCTUnwrap(record["location"] as? [String: Any])
            let page = try XCTUnwrap(location["page"] as? [String: Any])
            let items = try XCTUnwrap(page["items"] as? [[String: Any]])
            XCTAssertLessThanOrEqual(items.count, 20)
            for item in items.prefix(maximumBodyAssertions) {
                let seq = try historyInteger(item, "seq")
                if (item["content_omitted"] as? NSNumber)?.intValue == 1 {
                    XCTAssertTrue(app.staticTexts["core.search.context.omitted.\(seq)"].exists)
                } else if let content = item["content"] as? String {
                    let body = app.staticTexts["core.search.context.body.\(seq)"]
                    XCTAssertTrue(body.exists)
                    XCTAssertEqual(body.label, content)
                } else {
                    XCTAssertTrue(app.staticTexts["core.search.context.noContent.\(seq)"].exists)
                }
            }
        }
        return record
    }

    private func searchPage(_ record: [String: Any]) throws -> [String: Any] {
        try XCTUnwrap(record["search"] as? [String: Any])
    }

    private func searchItems(_ record: [String: Any]) throws -> [[String: Any]] {
        try XCTUnwrap(searchPage(record)["items"] as? [[String: Any]])
    }

    private func searchMessageIDs(_ record: [String: Any]) throws -> [String] {
        try searchItems(record).map { try XCTUnwrap($0["message_id"] as? String) }
    }

    @MainActor
    private func searchReturnState(_ record: [String: Any], selectedSequence: Int) throws -> [String: Any] {
        selectCoreTab("连接")
        let selected = readCoreValue("core.search.selectedMessageID")
        let count = try XCTUnwrap(Int(readCoreValue("core.search.requestCount")))
        selectCoreTab("搜索")
        let row = app.staticTexts["core.search.summary.\(selectedSequence)"]
        XCTAssertTrue(row.exists)
        let frame = row.frame
        XCTAssertTrue(app.frame.intersects(frame), "Selected result lost its visible reading position")
        return ["query": try XCTUnwrap(record["query"]), "speaker": try XCTUnwrap(record["speaker"]),
                "message_ids": try searchMessageIDs(record), "selected_message_id": selected,
                "scroll_frame": ["x": frame.origin.x, "y": frame.origin.y,
                                 "width": frame.width, "height": frame.height], "request_count": count]
    }

    private func assertSearchFramesEqual(_ before: [String: Any], _ after: [String: Any]) throws {
        let first = try XCTUnwrap(before["scroll_frame"] as? [String: Any])
        let second = try XCTUnwrap(after["scroll_frame"] as? [String: Any])
        for key in ["x", "y", "width", "height"] {
            XCTAssertEqual(try XCTUnwrap((first[key] as? NSNumber)?.doubleValue),
                           try XCTUnwrap((second[key] as? NSNumber)?.doubleValue), accuracy: 2)
        }
    }

    @MainActor
    private func attachNativeSearch(_ scenario: String, searches: [[String: Any]], locations: [[String: Any]],
                                    operation: [String: Any], returnState: [String: Any]? = nil,
                                    recovery: [String: UInt64]? = nil) throws {
        var value: [String: Any] = ["scenario": scenario, "searches": searches,
                                   "locations": locations, "operation": operation]
        if let returnState { value["return_state"] = returnState }
        if let recovery { value["recovery_leases"] = recovery }
        let data = try JSONSerialization.data(withJSONObject: value, options: [.sortedKeys, .prettyPrinted])
        let receipt = XCTAttachment(string: try XCTUnwrap(String(data: data, encoding: .utf8)))
        receipt.name = scenario
        receipt.lifetime = .keepAlways
        add(receipt)
    }

    @MainActor
    func testCoreConversationsSelectionPreservesDraftsAndIsolatesReaders() throws {
        let fixture = try conversationFixture(dropped: false)
        let a = try XCTUnwrap(fixture["conversation_a_id"] as? String)
        let b = try XCTUnwrap(fixture["conversation_b_id"] as? String)
        try launchCoreFixture(environmentKey: "AETHERIA_CORE_CONVERSATIONS_CONFIG_BASE64", conversationsEvidence: true)
        var sessions = [try conversationSession("initial-a")]
        let directory = try initialConversationDirectory()
        let beforeSame = try conversationBindingLease()
        let current = try conversationButton(a)
        XCTAssertFalse(current.isEnabled)
        current.tap()
        let afterSame = try conversationBindingLease()
        XCTAssertEqual(afterSame, beforeSame)

        selectCoreTab("对话")
        let draftA = "ios07 native draft A"
        enterCoreDraft(draftA)
        selectCoreTab("历史")
        let historyA = try readHistoryPage()
        try submitSearchQuery("mock reply", speaker: "assistant")
        let searchA = try readSearchRecord("conversation-a")
        let hit = try XCTUnwrap(searchItems(searchA).first)
        tapCoreControl("core.search.open.\(try historyInteger(hit, "seq"))")
        let locationA = try readLocationRecord("conversation-a", maximumBodyAssertions: 3)

        try chooseConversation(b)
        sessions.append(try conversationSession("selected-b"))
        let cleared = ["history": readCoreValue("core.conversations.historyCleared") == "true",
                       "search_results": readCoreValue("core.conversations.searchCleared") == "true",
                       "search_location": readCoreValue("core.conversations.locationCleared") == "true"]
        XCTAssertTrue(cleared.values.allSatisfy { $0 })
        selectCoreTab("对话")
        XCTAssertFalse(app.staticTexts["core.submitted"].exists)
        let draftB = "ios07 native draft B"
        enterCoreDraft(draftB)

        try chooseConversation(a)
        sessions.append(try conversationSession("returned-a"))
        selectCoreTab("对话")
        let restoredA = try XCTUnwrap(coreDraft.value as? String)
        XCTAssertEqual(restoredA, draftA)
        tapCoreControl("core.action.send")
        assertCoreLabel("core.status", "Core 回复已核对")
        let operationA = try conversationOperation("selection-a")
        selectCoreTab("对话")
        enterCoreDraft("ios07 next draft A")

        try chooseConversation(b)
        sessions.append(try conversationSession("returned-b"))
        selectCoreTab("对话")
        let restoredB = try XCTUnwrap(coreDraft.value as? String)
        XCTAssertEqual(restoredB, draftB)
        tapCoreControl("core.action.send")
        assertCoreLabel("core.status", "Core 回复已核对")
        let operationB = try conversationOperation("selection-b")
        XCTAssertNotEqual(operationA["operation"] as? String, operationB["operation"] as? String)
        XCTAssertEqual(operationA["conversation_id"] as? String, a)
        XCTAssertEqual(operationB["conversation_id"] as? String, b)
        selectCoreTab("历史")
        tapCoreControl("core.history.latest")
        let historyB = try readHistoryPage()
        XCTAssertEqual(historyB["conversation_id"] as? String, b)
        XCTAssertFalse(try XCTUnwrap(historyB["items"] as? [[String: Any]]).contains {
            $0["content"] as? String == draftA
        })
        try submitSearchQuery("mock reply", speaker: "assistant")
        let searchB = try readSearchRecord("conversation-b")
        XCTAssertEqual(searchB["conversation_id"] as? String, b)
        XCTAssertTrue(Set(try searchMessageIDs(searchA)).isDisjoint(with: try searchMessageIDs(searchB)))

        selectCoreTab("对话")
        let nextDraft = "ios07 next draft B"
        enterCoreDraft(nextDraft)
        selectCoreTab("连接")
        let beforeReconnect = coreAppliedLease()
        tapCoreControl("core.action.disconnect")
        tapCoreControl("core.action.reconnect")
        waitForCoreAppliedLease(after: beforeReconnect)
        sessions.append(try conversationSession("reconnected-b"))
        let reconnectLease = coreAppliedLease()
        let reconnectB = coreReceipt()
        XCTAssertEqual(readCoreValue("core.conversationID"), b)
        selectCoreTab("对话")
        let afterReconnect = try XCTUnwrap(coreDraft.value as? String)
        XCTAssertEqual(afterReconnect, nextDraft)
        try conversationHomeAndReconcile()
        sessions.append(try conversationSession("home-b"))
        let homeLease = coreAppliedLease()
        let homeB = coreReceipt()
        XCTAssertEqual(reconnectB, homeB)
        XCTAssertEqual(homeB.operation, operationB["operation"] as? String)
        XCTAssertEqual(homeB.turn, operationB["turn_id"] as? String)
        XCTAssertEqual(homeB.generation, operationB["core_generation"] as? String)
        XCTAssertEqual(readCoreValue("core.conversationID"), b)
        selectCoreTab("对话")
        let afterHome = try XCTUnwrap(coreDraft.value as? String)
        XCTAssertEqual(afterHome, nextDraft)
        capture("core-conversations-drafts-and-selected-scope")
        try attachNativeConversations("conversation-native-selection", directory: directory, sessions: sessions,
            operations: [operationA, operationB],
            checks: ["drafts": ["a_before": draftA, "a_restored": restoredA, "b_before": draftB,
                                "b_restored": restoredB, "next_before_reconnect": nextDraft,
                                "next_after_reconnect": afterReconnect, "next_after_home": afterHome],
                     "same_id": ["before_lease": beforeSame, "after_lease": afterSame],
                     "cleared_readers": cleared,
                     "original_operation": ["after_reconnect": reconnectB.operation, "after_home": homeB.operation],
                     "recovery_leases": ["before_reconnect": beforeReconnect, "after_reconnect": reconnectLease,
                                         "after_home": homeLease]],
            history: [historyA, historyB], searches: [searchA, searchB], locations: [locationA])
    }

    @MainActor
    func testCoreConversationsPendingOperationBlocksSelectionAndRecovers() throws {
        let fixture = try conversationFixture(dropped: true)
        let a = try XCTUnwrap(fixture["conversation_a_id"] as? String)
        let b = try XCTUnwrap(fixture["conversation_b_id"] as? String)
        try launchCoreFixture(environmentKey: "AETHERIA_CORE_CONVERSATIONS_DROP_CONFIG_BASE64", conversationsEvidence: true)
        var sessions = [try conversationSession("initial-a")]
        let directory = try initialConversationDirectory()
        // Preload the target page before starting Core's existing 45-second
        // hold. Pending checks stay short; recovery also checks its terminal.
        _ = try conversationButton(b, refresh: false)
        selectCoreTab("对话")
        enterCoreDraft("hold")
        tapCoreControl("core.action.send")
        assertCoreLabel("core.status", "Core 结果待核对")
        let draft = "ios07 pending draft A"
        enterCoreDraft(draft)
        let original = coreReceipt().operation
        let unknownBlocked = !(try conversationButton(b, refresh: false)).isEnabled
        XCTAssertTrue(unknownBlocked)
        selectCoreTab("对话")
        tapCoreControl("core.action.reconcile")
        assertCoreLabel("core.partial", "mock")
        let activeBlocked = !(try conversationButton(b, refresh: false)).isEnabled
        XCTAssertTrue(activeBlocked)
        selectCoreTab("对话")
        tapCoreControl("core.action.cancel")
        assertCoreLabel("core.status", "Core 回合已停止")
        let operation = try conversationOperation("active-cancelled")
        let afterCancel = try XCTUnwrap(operation["operation"] as? String)
        XCTAssertEqual(afterCancel, original)
        selectCoreTab("连接")
        let beforeReconnect = coreAppliedLease()
        tapCoreControl("core.action.disconnect")
        let offlineBlocked = !(try conversationButton(b, refresh: false)).isEnabled
        XCTAssertTrue(offlineBlocked)
        selectCoreTab("连接")
        tapCoreControl("core.action.reconnect")
        waitForCoreAppliedLease(after: beforeReconnect)
        let afterReconnectLease = coreAppliedLease()
        let afterReconnectOperation = coreReceipt().operation
        XCTAssertEqual(afterReconnectOperation, original)
        selectCoreTab("对话")
        let afterReconnectDraft = try XCTUnwrap(coreDraft.value as? String)
        XCTAssertEqual(afterReconnectDraft, draft)
        try conversationHomeAndReconcile()
        let afterHomeLease = coreAppliedLease()
        let afterHomeOperation = coreReceipt().operation
        XCTAssertEqual(afterHomeOperation, original)
        selectCoreTab("对话")
        let afterHomeDraft = try XCTUnwrap(coreDraft.value as? String)
        XCTAssertEqual(afterHomeDraft, draft)
        try chooseConversation(b)
        sessions.append(try conversationSession("selected-b"))
        try chooseConversation(a)
        sessions.append(try conversationSession("returned-a"))
        selectCoreTab("对话")
        let returnedDraft = try XCTUnwrap(coreDraft.value as? String)
        XCTAssertEqual(returnedDraft, draft)
        reveal(coreDraft)
        coreDraft.tap()
        XCTAssertTrue(app.keyboards.firstMatch.waitForExistence(timeout: 5))
        coreDraft.coordinate(withNormalizedOffset: CGVector(dx: 0.96, dy: 0.78)).tap()
        app.typeText(" kept")
        let appendedDraft = try XCTUnwrap(coreDraft.value as? String)
        XCTAssertEqual(appendedDraft, draft + " kept")
        tapButton("core.keyboard.dismiss")
        capture("core-conversations-pending-recovery-original-draft")
        try attachNativeConversations("conversation-native-active", directory: directory, sessions: sessions,
            operations: [operation],
            checks: ["blocked": ["unknown": unknownBlocked, "active": activeBlocked, "offline": offlineBlocked],
                     "original_operation": ["before": original, "after_reconnect": afterReconnectOperation,
                                            "after_home": afterHomeOperation, "after_cancel": afterCancel],
                     "drafts": ["before": draft, "after_reconnect": afterReconnectDraft,
                                "after_home": afterHomeDraft, "after_return": returnedDraft, "after_append": appendedDraft],
                     "recovery_leases": ["before_reconnect": beforeReconnect,
                                         "after_reconnect": afterReconnectLease, "after_home": afterHomeLease]])
    }

    private func conversationFixture(dropped: Bool) throws -> [String: Any] {
        let key = dropped ? "AETHERIA_CORE_CONVERSATIONS_DROP_FIXTURE_BASE64" : "AETHERIA_CORE_CONVERSATIONS_FIXTURE_BASE64"
        let encoded = try XCTUnwrap(ProcessInfo.processInfo.environment[key])
        let data = try XCTUnwrap(Data(base64Encoded: encoded))
        return try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? [String: Any])
    }

    @MainActor
    private func initialConversationDirectory() throws -> [[String: Any]] {
        selectCoreTab("会话")
        var records = [[String: Any]]()
        var seen = Set<String>()
        for index in 0..<4 {
            let record = try conversationDirectory("initial-\(index)")
            let page = try XCTUnwrap(record["conversations"] as? [String: Any])
            let items = try XCTUnwrap(page["items"] as? [[String: Any]])
            let ids = try items.map { try XCTUnwrap($0["conversation_id"] as? String) }
            XCTAssertTrue(seen.isDisjoint(with: ids))
            seen.formUnion(ids)
            records.append(record)
            if record["has_next"] as? Bool != true { break }
            tapCoreControl("core.conversations.next")
        }
        XCTAssertEqual(records.count, 2)
        XCTAssertEqual(seen.count, 18)
        XCTAssertEqual(records.last?["has_next"] as? Bool, false)
        return records
    }

    @MainActor
    private func conversationDirectory(_ scenario: String) throws -> [String: Any] {
        selectCoreTab("会话")
        XCTAssertTrue(app.staticTexts["core.conversations.loaded"].waitForExistence(timeout: 10))
        assertCoreLabel("core.conversations.loading", "读取就绪")
        selectCoreTab("连接")
        var record = try XCTUnwrap(JSONSerialization.jsonObject(
            with: Data(readCoreValue("core.conversations.receipt").utf8)) as? [String: Any])
        record["scenario"] = scenario
        let page = try XCTUnwrap(record["conversations"] as? [String: Any])
        let items = try XCTUnwrap(page["items"] as? [[String: Any]])
        selectCoreTab("会话")
        for item in items {
            let id = try XCTUnwrap(item["conversation_id"] as? String)
            let number = try historyInteger(item, "number")
            let expected = item["title"] as? String ?? "会话 \(number)"
            XCTAssertEqual(app.staticTexts["core.conversations.title.\(id)"].label, expected)
        }
        return record
    }

    @MainActor
    private func conversationButton(_ id: String, refresh: Bool = true) throws -> XCUIElement {
        selectCoreTab("会话")
        if refresh { tapCoreControl("core.conversations.refresh") }
        assertCoreLabel("core.conversations.loading", "读取就绪")
        for _ in 0..<3 {
            let button = app.buttons["core.conversations.select.\(id)"]
            if button.exists { reveal(button); return button }
            let next = app.buttons["core.conversations.next"]
            if !next.isEnabled { break }
            tapCoreControl("core.conversations.next")
            assertCoreLabel("core.conversations.loading", "读取就绪")
        }
        XCTFail("Expected conversation was not present in the real Core directory")
        throw CoreFixtureError.missingConfiguration
    }

    @MainActor
    private func chooseConversation(_ id: String) throws {
        let button = try conversationButton(id)
        XCTAssertTrue(button.isEnabled)
        button.tap()
        XCTAssertTrue(app.navigationBars["Core 对话"].waitForExistence(timeout: 10))
        assertCoreLabel("core.connectionStatus", "Mac Core 已连接")
        selectCoreTab("连接")
        assertCoreLabel("core.conversationID", id)
    }

    @MainActor
    private func conversationSession(_ scenario: String) throws -> [String: Any] {
        selectCoreTab("连接")
        var record = try XCTUnwrap(JSONSerialization.jsonObject(
            with: Data(readCoreValue("core.conversations.sessionReceipt").utf8)) as? [String: Any])
        record["scenario"] = scenario
        return record
    }

    @MainActor
    private func conversationBindingLease() throws -> UInt64 {
        selectCoreTab("连接")
        return try XCTUnwrap(UInt64(readCoreValue("core.conversations.bindingLease")))
    }

    @MainActor
    private func conversationOperation(_ scenario: String) throws -> [String: Any] {
        var record = try historyOperationEvidence()
        let session = try conversationSession(scenario)
        for key in ["protocol", "bridge_id", "owner_id", "character_id", "conversation_id", "core_generation"] {
            record[key] = try XCTUnwrap(session[key])
        }
        record["scenario"] = scenario
        return record
    }

    @MainActor
    private func conversationHomeAndReconcile() throws {
        selectCoreTab("连接")
        let before = coreAppliedLease()
        XCUIDevice.shared.press(.home)
        let background = XCTNSPredicateExpectation(predicate: NSPredicate { candidate, _ in
            guard let application = candidate as? XCUIApplication else { return false }
            return application.state == .runningBackground || application.state == .runningBackgroundSuspended
        }, object: app)
        XCTAssertEqual(XCTWaiter.wait(for: [background], timeout: 5), .completed)
        app.activate()
        XCTAssertTrue(app.wait(for: .runningForeground, timeout: 10))
        selectCoreTab("对话")
        tapCoreControl("core.action.reconcile")
        selectCoreTab("连接")
        waitForCoreAppliedLease(after: before)
    }

    @MainActor
    private func attachNativeConversations(_ scenario: String, directory: [[String: Any]],
                                           sessions: [[String: Any]], operations: [[String: Any]],
                                           checks: [String: Any], history: [[String: Any]] = [],
                                           searches: [[String: Any]] = [],
                                           locations: [[String: Any]] = []) throws {
        var checkFields = checks
        let recovery = checkFields.removeValue(forKey: "recovery_leases")
        var value: [String: Any] = ["protocol": 1, "scenario": scenario, "directory": directory,
                                  "sessions": sessions, "operations": operations, "checks": checkFields,
                                  "history_pages": history, "searches": searches, "locations": locations]
        if let recovery { value["recovery_leases"] = recovery }
        let data = try JSONSerialization.data(withJSONObject: value, options: [.sortedKeys, .prettyPrinted])
        let receipt = XCTAttachment(string: try XCTUnwrap(String(data: data, encoding: .utf8)))
        receipt.name = scenario
        receipt.lifetime = .keepAlways
        add(receipt)
    }

    @MainActor
    func testExplicitRolesPreserveWorkspaceAndDraftThroughRestart() throws {
        let encoded = try XCTUnwrap(ProcessInfo.processInfo.environment["AETHERIA_CORE_ROLES_FIXTURE_BASE64"])
        let info = try XCTUnwrap(JSONSerialization.jsonObject(with: XCTUnwrap(Data(base64Encoded: encoded))) as? [String: Any])
        func id(_ key: String) throws -> String { try XCTUnwrap(info[key] as? String) }
        let a = try id("a"), a1 = try id("a1"), b = try id("b"), b1 = try id("b1"), b2 = try id("b2")
        try launchCoreFixture(environmentKey: "AETHERIA_CORE_ROLES_CONFIG_BASE64",
                              conversationsEvidence: true, management: true, contextReset: true, roles: true)
        var bindings = [String]()
        func bound(_ role: String, _ chat: String) throws {
            let row = try conversationSession("role")
            XCTAssertEqual(row["character_id"] as? String, role)
            XCTAssertEqual(row["conversation_id"] as? String, chat)
            bindings.append(try XCTUnwrap(row["conversation_id"] as? String))
            selectCoreTab("对话")
        }
        func browse(_ role: String) {
            selectCoreTab("会话")
            tapCoreControl("core.roles.refresh")
            let first = app.buttons.matching(NSPredicate(format: "identifier BEGINSWITH %@", "core.roles.role.")).firstMatch
            XCTAssertTrue(first.waitForExistence(timeout: 8))
            let button = app.buttons["core.roles.role.\(role)"]
            if !button.exists { tapCoreControl("core.roles.next") }
            tapCoreControl("core.roles.role.\(role)")
        }
        func choose(_ role: String, _ chat: String) {
            browse(role)
            tapCoreControl("core.roles.select.\(chat)")
        }

        try bound(a, a1)
        enterCoreDraft("alpha unsent")
        try submitSearchQuery("role alpha history", speaker: "user")
        let searchA = try readSearchRecord("alpha")
        let hit = try XCTUnwrap(searchItems(searchA).first)
        tapCoreControl("core.search.open.\(try historyInteger(hit, "seq"))")
        let original = try readLocationRecord("alpha", maximumBodyAssertions: 2)
        tapCoreControl("core.search.back")
        XCTAssertEqual(try searchMessageIDs(readSearchRecord("return")), try searchMessageIDs(searchA))
        selectCoreTab("会话")
        tapCoreControl("core.roles.next")
        browse(try id("empty"))
        XCTAssertTrue(app.staticTexts["core.roles.empty"].waitForExistence(timeout: 8))
        choose(b, b1)
        XCTAssertTrue(app.staticTexts["core.roles.error"].waitForExistence(timeout: 8))
        selectCoreTab("对话")
        XCTAssertEqual(coreDraft.value as? String, "alpha unsent")
        choose(b, b1)
        try bound(b, b1)
        XCTAssertNotEqual(coreDraft.value as? String, "alpha unsent")
        selectCoreTab("连接")
        for key in ["historyCleared", "searchCleared", "locationCleared"] {
            XCTAssertEqual(readCoreValue("core.conversations." + key), "true")
        }
        selectCoreTab("对话")
        enterCoreDraft("hold")
        tapCoreControl("core.action.send")
        assertCoreLabel("core.partial", "mock")
        selectCoreTab("会话")
        XCTAssertFalse(app.buttons["core.roles.refresh"].isEnabled)
        selectCoreTab("对话")
        tapCoreControl("core.action.cancel")
        assertCoreLabel("core.status", "Core 回合已停止")
        let operation = try conversationOperation("bravo")
        selectCoreTab("对话")
        enterCoreDraft("bravo unsent")
        var management = [[String: Any]]()
        openManagement()
        try managementTarget(b2, records: &management)
        editManagementTitle("bravo second")
        managementConfirm("rename", target: b2)
        XCTAssertTrue(app.staticTexts["core.management.error"].waitForExistence(timeout: 10))
        management.append(try managementRecord("pending"))
        closeManagement()
        XCTAssertFalse(app.buttons["core.roles.refresh"].isEnabled)
        openManagement()
        managementTap("reconcile")
        _ = try managementResult("rename", records: &management)
        closeManagement()
        choose(b, b2)
        try bound(b, b2)
        XCTAssertNotEqual(coreDraft.value as? String, "bravo unsent")
        tapCoreControl("core.reset.open")
        tapCoreControl("core.reset.confirm")
        assertCoreLabel("core.reset.pending", "上下文重置结果待核对。请核对原请求，草稿仍然保留。")
        let command = try resetRecord("unknown")
        selectCoreTab("会话")
        XCTAssertFalse(app.buttons["core.roles.refresh"].isEnabled)
        selectCoreTab("连接")
        tapCoreControl("core.action.disconnect")
        tapCoreControl("core.action.reconnect")
        assertCoreLabel("core.connectionStatus", "Mac Core 已连接")
        assertCoreLabel("core.conversationID", b2)
        XCUIDevice.shared.press(.home)
        app.activate()
        selectCoreTab("对话")
        tapCoreControl("core.reset.recover")
        assertCoreLabel("core.reset.status", "当前上下文第 2 代。草稿仍待发送。")
        let recovered = try resetRecord("recovered")
        XCTAssertEqual(recovered["result_key"] as? String, command["request_key"] as? String)
        XCTAssertEqual(recovered["character_id"] as? String, b)
        XCTAssertEqual(recovered["conversation_id"] as? String, b2)
        choose(b, b1)
        try bound(b, b1)
        XCTAssertEqual(coreDraft.value as? String, "bravo unsent")
        XCTAssertFalse(app.staticTexts["core.submitted"].exists)
        choose(a, a1)
        try bound(a, a1)
        XCTAssertEqual(coreDraft.value as? String, "alpha unsent")
        capture("ios10-returned-role-draft")
        selectCoreTab("连接")
        let trace = try XCTUnwrap(app.staticTexts["core.roles.trace"].value as? String)
        let record: [String: Any] = ["bridge_id": try id("bridge_id"), "bindings": bindings,
            "observations": try JSONSerialization.jsonObject(with: Data(trace.utf8)),
            "operation": try XCTUnwrap(operation["operation"]), "search": searchA, "original": original, "management": management,
            "reset_key": try XCTUnwrap(command["request_key"]), "reset_before": command, "reset_after": recovered]
        let data = try JSONSerialization.data(withJSONObject: record, options: [.sortedKeys])
        let attachment = XCTAttachment(string: String(decoding: data, as: UTF8.self))
        attachment.name = "roles-native"
        attachment.lifetime = .keepAlways
        add(attachment)
    }

    @MainActor
    func testCoreIntegratedWorkspace() throws {
        continueAfterFailure = false
        let payload = try XCTUnwrap(ProcessInfo.processInfo.environment["AETHERIA_CORE_WORKSPACE_FIXTURE_BASE64"])
        let fixture = try XCTUnwrap(JSONSerialization.jsonObject(with: XCTUnwrap(Data(base64Encoded: payload))) as? [String: Any])
        let anchor = try XCTUnwrap(fixture["anchor"] as? [String: String])
        let memoryID = try XCTUnwrap(fixture["memory_id"] as? String)
        let memoryVersion = try XCTUnwrap(fixture["memory_version"] as? Int)
        try launchCoreFixture(environmentKey: "AETHERIA_CORE_WORKSPACE_CONFIG_BASE64", conversationsEvidence: true,
                              management: true, contextReset: true, roles: true, memory: true, persona: true)
        let originalText = "ios14 original turn"
        let draft = "ios14 unsent draft"
        enterCoreDraft(originalText)
        tapCoreControl("core.action.send")
        assertCoreLabel("core.status", "Core 回复已核对")
        let operation = coreReceipt()

        selectCoreTab("对话")
        enterCoreDraft(draft)
        capture("workspace-chat-draft")
        selectCoreTab("历史")
        XCTAssertTrue(app.staticTexts["core.history.loaded"].waitForExistence(timeout: 10))
        capture("workspace-history")
        tapCoreControl("core.history.search")
        try submitSearchQuery("ios14 original", speaker: "user")
        let search = try readSearchRecord("workspace")
        let result = try XCTUnwrap(try searchItems(search).first)
        XCTAssertEqual(try searchItems(search).count, 1)
        let seq = try historyInteger(result, "seq")
        tapCoreControl("core.search.open.\(seq)")
        assertCoreLabel("core.search.context.body.\(seq)", originalText)
        let location = try XCTUnwrap(try readLocationRecord("workspace")["location"] as? [String: Any])
        let page = try XCTUnwrap(location["page"] as? [String: Any])
        let rows = try XCTUnwrap(page["items"] as? [[String: Any]])
        let original = try XCTUnwrap(rows.first { ($0["seq"] as? Int) == seq })
        capture("workspace-search-original")

        func navigate(_ destination: String) {
            let menu = app.navigationBars.buttons["core.workspace.menu"]
            XCTAssertTrue(menu.waitForExistence(timeout: 4), "Current reader has no workspace navigation")
            XCTAssertTrue(menu.isHittable)
            menu.tap()
            let button = app.buttons["core.workspace." + destination]
            XCTAssertTrue(button.waitForExistence(timeout: 4) && button.isHittable)
            button.tap()
        }

        navigate("memory")
        XCTAssertTrue(app.navigationBars["角色长期记忆"].waitForExistence(timeout: 6))
        let activeMemory = app.segmentedControls.buttons["有效记忆"]
        reveal(activeMemory)
        activeMemory.tap()
        let memory = app.buttons["memory.row." + memoryID]
        reveal(memory)
        memory.tap()
        XCTAssertTrue(app.staticTexts["版本 \(memoryVersion) · fact"].waitForExistence(timeout: 8))
        let memoryContent = readCoreValue("memory.detail.content")
        tapCoreControl("memory.evidence")
        XCTAssertTrue(app.staticTexts["会话 " + (anchor["conversation_id"] ?? "")].waitForExistence(timeout: 8))
        let memoryTrace = try XCTUnwrap(app.staticTexts["memory.trace"].value as? String)
        capture("workspace-memory-version-and-source")

        navigate("persona")
        XCTAssertTrue(app.navigationBars["角色人格"].waitForExistence(timeout: 6))
        XCTAssertTrue(app.staticTexts["当前人格版本 1"].waitForExistence(timeout: 8))
        tapCoreControl("persona.action.pause")
        XCTAssertTrue(app.alerts.buttons["确认暂停自动成长"].waitForExistence(timeout: 5))
        capture("workspace-persona-version-and-confirmation")
        app.alerts.buttons["确认暂停自动成长"].tap()
        assertCoreLabel("persona.status", "历史结局待核对，已保留原请求。")
        XCTAssertTrue(app.buttons["persona.recover"].isEnabled)
        XCUIDevice.shared.press(.home)
        app.activate()
        XCTAssertTrue(app.buttons["persona.recover"].waitForExistence(timeout: 10))

        navigate("chat")
        XCTAssertTrue(app.navigationBars["Core 对话"].waitForExistence(timeout: 6))
        reveal(coreDraft)
        XCTAssertEqual(coreDraft.value as? String, draft)
        XCTAssertFalse(app.buttons["core.action.send"].isEnabled)
        capture("workspace-chat-pending-after-home")

        // Return to the same pending command without submitting it again.
        tapCoreControl("core.workspace.pendingPersona")
        tapCoreControl("persona.recover")
        assertCoreLabel("persona.paused", "已暂停")
        let personaTrace = try XCTUnwrap(app.staticTexts["persona.trace"].value as? String)
        navigate("chat")
        XCTAssertTrue(app.navigationBars["Core 对话"].waitForExistence(timeout: 6))
        reveal(coreDraft)
        XCTAssertEqual(coreDraft.value as? String, draft)
        XCTAssertTrue(app.buttons["core.action.send"].isEnabled)
        try app.performAccessibilityAudit(for: .textClipped)
        capture("workspace-chat-reconciled")
        XCTAssertEqual(coreReceipt(), operation)
        XCTAssertEqual(readCoreValue("core.submissionCount"), "1")
        let originalKeys = ["seq", "message_id", "content", "operation", "turn_id"]
        let record: [String: Any] = [
            "bridge_id": try XCTUnwrap(anchor["bridge_id"]), "operation": operation.operation, "turn_id": operation.turn,
            "original": original.filter { originalKeys.contains($0.key) }, "draft": draft, "submission_count": 1,
            "memory_version": memoryVersion, "memory_content": memoryContent,
            "memory": try JSONSerialization.jsonObject(with: Data(memoryTrace.utf8)),
            "persona": try JSONSerialization.jsonObject(with: Data(personaTrace.utf8)),
        ]
        let attachment = XCTAttachment(data: try JSONSerialization.data(withJSONObject: record), uniformTypeIdentifier: "public.json")
        attachment.name = "workspace-native"
        attachment.lifetime = .keepAlways
        add(attachment)
    }

    @MainActor
    func testCorePersonaControlAndHistoricalOutcome() throws {
        continueAfterFailure = false
        let payload = try XCTUnwrap(ProcessInfo.processInfo.environment["AETHERIA_CORE_PERSONA_FIXTURE_BASE64"])
        let info = try XCTUnwrap(JSONSerialization.jsonObject(with: XCTUnwrap(Data(base64Encoded: payload))) as? [String: Any])
        let anchor = try XCTUnwrap(info["anchor"] as? [String: String])
        try launchCoreFixture(environmentKey: "AETHERIA_CORE_PERSONA_CONFIG_BASE64", conversationsEvidence: true,
                              management: true, contextReset: true, roles: true, memory: true, persona: true)
        enterCoreDraft("ios12 retained draft")
        func open() { tapCoreControl("core.persona.open") }
        func leave() { app.navigationBars["角色人格"].buttons.firstMatch.tap() }
        func top() {
            guard let scroll = contentScrollView else { return }
            for _ in 0..<12 {
                let picker = app.segmentedControls.firstMatch
                if picker.exists && visibleContentFrame.contains(picker.frame) { return }
                scroll.swipeDown(velocity: .fast)
            }
        }
        func pane(_ name: String) {
            top()
            let button = app.segmentedControls.buttons[name]
            reveal(button)
            button.tap()
        }
        func act(_ identifier: String, _ name: String) {
            tapCoreControl(identifier)
            let confirm = app.alerts.buttons["确认" + name]
            XCTAssertTrue(confirm.waitForExistence(timeout: 4))
            confirm.tap()
        }
        func selectCandidate(_ id: String) {
            top()
            tapCoreControl("persona.refresh")
            tapCoreControl("persona.moreCandidates")
            tapCoreControl("persona.candidate." + id)
        }
        func field() { tapCoreControl("persona.field.interest") }
        func input(_ id: String, _ text: String) {
            let field = app.descendants(matching: .any).matching(identifier: id).firstMatch
            reveal(field)
            field.tap()
            field.typeText(text)
            app.buttons["persona.keyboard"].tap()
        }
        func workspace(_ role: String, _ chat: String) {
            leave()
            selectCoreTab("会话")
            tapCoreControl("core.roles.refresh")
            tapCoreControl("core.roles.role." + role)
            tapCoreControl("core.roles.select." + chat)
            XCTAssertTrue(app.navigationBars["Core 对话"].waitForExistence(timeout: 8))
            open()
        }
        open()
        if let mode = ProcessInfo.processInfo.environment["AETHERIA_CORE_PERSONA_LAYOUT_BASE64"],
           let data = Data(base64Encoded: mode), let layout = String(data: data, encoding: .utf8) {
            if layout == "landscape-keyboard" { rotateToLandscape() }
            defer { XCUIDevice.shared.orientation = .portrait }
            field()
            let valueField = app.descendants(matching: .any).matching(identifier: "persona.value").firstMatch
            reveal(valueField)
            valueField.tap()
            valueField.typeText("layout")
            XCTAssertTrue(app.keyboards.firstMatch.exists)
            capture("persona-layout-" + layout)
            app.buttons["persona.keyboard"].tap()
            XCTAssertFalse(app.keyboards.firstMatch.exists)
            input("persona.scene", "outside")
            tapCoreControl("persona.action.edit")
            let confirm = app.alerts.buttons["确认保存字段"]
            XCTAssertTrue(confirm.waitForExistence(timeout: 5) && confirm.isEnabled)
            try app.performAccessibilityAudit(for: .textClipped)
            capture("persona-confirmation-" + layout)
            app.alerts.buttons["取消"].tap()
            XCTAssertEqual(valueField.value as? String, "layout")
            leave()
            XCTAssertTrue(app.navigationBars["Core 对话"].exists)
            return
        }
        XCTAssertTrue(app.staticTexts["当前人格版本 1"].waitForExistence(timeout: 8))
        pane("成长建议")
        let declined = try XCTUnwrap(info["reject"] as? String)
        let suggestion = try XCTUnwrap(info["suggestion"] as? String)
        selectCandidate(declined)
        act("persona.action.reject", "拒绝建议")
        selectCandidate(suggestion)
        XCTAssertTrue(app.staticTexts.containing(NSPredicate(format: "label CONTAINS %@", "模型未引用")).firstMatch.exists)
        act("persona.action.edit_candidate", "保存候选编辑")
        selectCandidate(suggestion)
        act("persona.action.accept", "接受建议")
        pane("当前人格")
        field()
        act("persona.action.lock", "锁定字段")
        field()
        input("persona.value", "garden")
        input("persona.scene", "outside")
        act("persona.action.edit", "保存字段")
        field()
        act("persona.action.lock", "解锁字段")
        workspace(try XCTUnwrap(anchor["character_id"]), try XCTUnwrap(info["secondary"] as? String))
        XCTAssertTrue(app.staticTexts["当前人格版本 3"].waitForExistence(timeout: 8))
        workspace(try XCTUnwrap(info["peer"] as? String), try XCTUnwrap(info["other"] as? String))
        XCTAssertTrue(app.staticTexts["当前人格版本 1"].waitForExistence(timeout: 8))
        workspace(try XCTUnwrap(anchor["character_id"]), try XCTUnwrap(anchor["conversation_id"]))
        field()
        act("persona.clear", "清除字段")
        pane("版本历史")
        tapCoreControl("persona.version.2")
        XCTAssertTrue(app.staticTexts["没有有效字段"].exists)
        act("persona.action.rollback", "回滚为新版本")
        pane("当前人格")
        act("persona.action.pause", "暂停自动成长")
        XCTAssertTrue(app.buttons["persona.recover"].waitForExistence(timeout: 10))
        leave()
        selectCoreTab("会话")
        XCTAssertFalse(app.buttons["core.roles.refresh"].isEnabled)
        selectCoreTab("连接")
        tapCoreControl("core.action.disconnect")
        tapCoreControl("core.action.reconnect")
        assertCoreLabel("core.connectionStatus", "Mac Core 已连接")
        selectCoreTab("对话")
        open()
        tapCoreControl("persona.recover")
        assertCoreLabel("persona.paused", "已暂停")
        act("persona.action.pause", "恢复自动成长")
        field()
        act("persona.action.lock", "锁定字段")
        assertCoreLabel("persona.status", "结果仍未知，已保留原请求。")
        tapCoreControl("persona.recover")
        assertCoreLabel("persona.status", "原请求未提交，请重新核对后确认。")
        let trace = try XCTUnwrap(app.staticTexts["persona.trace"].value as? String)
        let observations = try JSONSerialization.jsonObject(with: Data(trace.utf8))
        let result: [String: Any] = ["bridge_id": try XCTUnwrap(anchor["bridge_id"]), "observations": observations]
        let attachment = XCTAttachment(data: try JSONSerialization.data(withJSONObject: result), uniformTypeIdentifier: "public.json")
        attachment.name = "persona-native"
        attachment.lifetime = .keepAlways
        add(attachment)
    }


    @MainActor
    func testCoreMemoryReviewVersionsSourcesAndHistoricalOutcome() throws {
        continueAfterFailure = false
        let encoded = try XCTUnwrap(ProcessInfo.processInfo.environment["AETHERIA_CORE_MEMORY_FIXTURE_BASE64"])
        let info = try XCTUnwrap(JSONSerialization.jsonObject(with: XCTUnwrap(Data(base64Encoded: encoded))) as? [String: Any])
        let anchor = try XCTUnwrap(info["anchor"] as? [String: String])
        func id(_ key: String) throws -> String { try XCTUnwrap(info[key] as? String) }
        try launchCoreFixture(environmentKey: "AETHERIA_CORE_MEMORY_CONFIG_BASE64", conversationsEvidence: true,
                              management: true, contextReset: true, roles: true, memory: true)
        enterCoreDraft("ios11 retained draft")
        func openMemory() { tapCoreControl("core.memory.open") }
        func leaveMemory() { app.navigationBars["角色长期记忆"].buttons.firstMatch.tap() }
        func section(_ name: String) {
            let button = app.segmentedControls.buttons[name]
            reveal(button)
            button.tap()
        }
        func row(_ content: String) -> XCUIElement {
            app.buttons.matching(NSPredicate(format: "identifier BEGINSWITH %@ AND label CONTAINS %@", "memory.row.", content)).firstMatch
        }
        func select(_ content: String) {
            let button = row(content)
            XCTAssertTrue(button.waitForExistence(timeout: 8))
            reveal(button)
            button.tap()
        }
        func act(_ action: String, _ name: String) {
            tapCoreControl("memory.action." + action)
            let alert = app.alerts.firstMatch
            XCTAssertTrue(alert.waitForExistence(timeout: 5))
            if action == "forget" { XCTAssertTrue(alert.staticTexts.containing(NSPredicate(format: "label CONTAINS %@", "原始聊天记录仍然保留")).firstMatch.exists) }
            alert.buttons["确认" + name].tap()
        }
        func edit(_ text: String) {
            let field = app.descendants(matching: .any).matching(identifier: "memory.draft").firstMatch
            reveal(field)
            tapCoreControl("memory.clearDraft")
            XCTAssertTrue(app.keyboards.firstMatch.waitForExistence(timeout: 5))
            field.typeText(text)
            app.buttons["memory.keyboard"].tap()
            XCTAssertEqual(field.value as? String, text)
        }
        func selectChat(_ role: String, _ chat: String) {
            if app.navigationBars["角色长期记忆"].exists { leaveMemory() }
            selectCoreTab("会话")
            tapCoreControl("core.roles.refresh")
            tapCoreControl("core.roles.role." + role)
            tapCoreControl("core.roles.select." + chat)
            XCTAssertTrue(app.navigationBars["Core 对话"].waitForExistence(timeout: 8))
            openMemory()
            section("有效记忆")
        }
        if let code = ProcessInfo.processInfo.environment["AETHERIA_CORE_MEMORY_LAYOUT_BASE64"],
           let data = Data(base64Encoded: code), let mode = String(data: data, encoding: .utf8) {
            if mode == "landscape-keyboard" { rotateToLandscape() }
            defer { XCUIDevice.shared.orientation = .portrait }
            openMemory()
            tapCoreControl("memory.refresh")
            tapCoreControl("memory.row." + (try id("candidate")))
            let field = app.descendants(matching: .any).matching(identifier: "memory.draft").firstMatch
            reveal(field)
            field.tap()
            XCTAssertTrue(app.keyboards.firstMatch.waitForExistence(timeout: 5))
            XCTAssertEqual(field.value as? String, "喜欢：咖啡")
            capture("ios11-layout-draft-keyboard")
            app.buttons["memory.keyboard"].tap()
            tapCoreControl("memory.action.accept")
            let confirm = app.alerts.buttons["确认接受"]
            XCTAssertTrue(confirm.waitForExistence(timeout: 5) && confirm.isEnabled && confirm.isHittable)
            if mode == "landscape-keyboard" { XCTAssertGreaterThan(app.frame.width, app.frame.height) }
            capture("ios11-layout-confirmation")
            let evidence: [String: Any] = ["mode": mode, "window": [app.frame.width, app.frame.height],
                "confirm_frame": [confirm.frame.minX,confirm.frame.minY,confirm.frame.width,confirm.frame.height],
                "confirm_label": confirm.label, "confirm_enabled": confirm.isEnabled]
            let attachment = XCTAttachment(string: String(decoding: try JSONSerialization.data(withJSONObject: evidence), as: UTF8.self))
            attachment.name = "ios11-layout-observation"
            attachment.lifetime = .keepAlways
            add(attachment)
            app.alerts.buttons["取消"].tap()
            leaveMemory()
            XCTAssertEqual(coreDraft.value as? String, "ios11 retained draft")
            return
        }
        openMemory()
        section("有效记忆")
        XCTAssertTrue(app.staticTexts["没有符合条件的记忆"].waitForExistence(timeout: 5))
        section("待审候选")
        tapCoreControl("memory.row." + (try id("candidate")))
        tapCoreControl("memory.evidence")
        tapCoreControl("memory.moreSources")
        act("accept", "接受")
        XCTAssertTrue(app.buttons["memory.recover"].waitForExistence(timeout: 8))
        leaveMemory()
        selectCoreTab("会话")
        XCTAssertFalse(app.buttons["core.roles.refresh"].isEnabled)
        selectCoreTab("连接")
        tapCoreControl("core.action.disconnect")
        tapCoreControl("core.action.reconnect")
        assertCoreLabel("core.connectionStatus", "Mac Core 已连接")
        XCUIDevice.shared.press(.home)
        app.activate()
        selectCoreTab("对话")
        openMemory()
        tapCoreControl("memory.recover")
        assertCoreLabel("memory.status", "Core 已确认提交。可重新读取当前版本。")
        section("有效记忆")
        select("喜欢：咖啡")
        tapCoreControl("memory.evidence")
        XCTAssertTrue(app.buttons["memory.moreSources"].waitForExistence(timeout: 8))
        section("待审候选")
        select("喜欢：绿茶")
        edit("喜欢：红茶")
        act("edit", "保存候选编辑")
        tapCoreControl("memory.refresh")
        select("喜欢：红茶")
        act("update", "更新同题记忆")
        section("有效记忆")
        select("喜欢：红茶")
        edit("喜欢：茶")
        act("correct", "纠正记忆")
        tapCoreControl("memory.refresh")
        select("喜欢：茶")
        let role = try XCTUnwrap(anchor["character_id"])
        selectChat(role, try id("secondary"))
        select("喜欢：茶")
        selectChat(try id("peer"), try id("other"))
        XCTAssertTrue(app.staticTexts["没有符合条件的记忆"].waitForExistence(timeout: 8))
        selectChat(role, try XCTUnwrap(anchor["conversation_id"]))
        select("喜欢：茶")
        act("forget", "停止使用")
        assertCoreLabel("memory.status", "Core 已确认停止在本机使用（suppressed_local）。")
        tapCoreControl("memory.refresh")
        XCTAssertTrue(app.staticTexts["没有符合条件的记忆"].waitForExistence(timeout: 8))
        var history = [[String: Any]]()
        func readOriginalHistory() throws {
            leaveMemory()
            selectCoreTab("历史")
            tapCoreControl("core.history.latest")
            var page = try readHistoryPage()
            history.append(page)
            while page["has_older"] as? Bool == true {
                tapCoreControl("core.history.older")
                page = try readHistoryPage()
                history.append(page)
            }
        }
        try readOriginalHistory()
        selectCoreTab("对话")
        selectChat(role, try id("secondary"))
        try readOriginalHistory()
        selectCoreTab("对话")
        selectChat(role, try XCTUnwrap(anchor["conversation_id"]))
        section("待审候选")
        tapCoreControl("memory.row." + (try id("reject")))
        act("reject", "拒绝")
        tapCoreControl("memory.refresh")
        tapCoreControl("memory.row." + (try id("undelivered")))
        act("reject", "拒绝")
        tapCoreControl("memory.recover")
        assertCoreLabel("memory.status", "结果仍未知，保留原请求。")
        tapCoreControl("memory.recover")
        assertCoreLabel("memory.status", "原请求未提交。请重新读取目标后确认。")
        let trace = try XCTUnwrap(app.staticTexts["memory.trace"].value as? String)
        let record: [String: Any] = ["bridge_id": try XCTUnwrap(anchor["bridge_id"]), "history": history,
            "observations": try JSONSerialization.jsonObject(with: Data(trace.utf8))]
        leaveMemory()
        XCTAssertEqual(coreDraft.value as? String, "ios11 retained draft")
        let data = try JSONSerialization.data(withJSONObject: record, options: [.sortedKeys])
        let attachment = XCTAttachment(string: String(decoding: data, as: UTF8.self))
        attachment.name = "memory-native"
        attachment.lifetime = .keepAlways
        add(attachment)
    }

    private enum CoreFixtureError: Error { case missingConfiguration }

    @MainActor
    private func launchCoreFixture(environmentKey: String = "AETHERIA_CORE_CONFIG_BASE64",
                                   historyEvidence: Bool = false, searchEvidence: Bool = false,
                                   conversationsEvidence: Bool = false, management: Bool = false,
                                   contextReset: Bool = false, roles: Bool = false, memory: Bool = false, persona: Bool = false) throws {
        guard let encoded = ProcessInfo.processInfo.environment[environmentKey],
              let data = Data(base64Encoded: encoded),
              (try? JSONSerialization.jsonObject(with: data)) is [String: Any] else {
            XCTFail("Missing Core fixture configuration. Run the complete iOS validation entry point.")
            throw CoreFixtureError.missingConfiguration
        }
        app.terminate()
        app.launchArguments = ["--preview-core-session"]
        if persona { app.launchArguments += ["--preview-core-persona", "--preview-persona-evidence"] }
        if memory { app.launchArguments += ["--preview-core-memory", "--preview-memory-evidence"] }
        if roles { app.launchArguments += ["--preview-core-roles", "--preview-role-evidence"] }
        if management { app.launchArguments += ["--preview-core-management", "--preview-management-evidence"] }
        if contextReset {
            app.launchArguments += ["--preview-core-context-reset", "--preview-context-reset-evidence"]
        }
        if historyEvidence { app.launchArguments.append("--preview-history-evidence") }
        if searchEvidence { app.launchArguments.append("--preview-search-evidence") }
        if conversationsEvidence {
            app.launchArguments += ["--preview-core-conversations", "--preview-conversations-evidence",
                                    "--preview-history-evidence", "--preview-search-evidence"]
        }
        // Preserve Base64 through .xctestrun and never attach the secret-bearing
        // launch configuration to XCResult or test failure messages.
        app.launchEnvironment["AETHERIA_CORE_CONFIG_BASE64"] = encoded
        app.launch()
        XCTAssertTrue(app.navigationBars["Core 对话"].waitForExistence(timeout: 10))
        assertCoreLabel("core.connectionStatus", "Mac Core 已连接")
        XCTAssertFalse(app.descendants(matching: .any)
            .matching(identifier: "mock.disclosure").firstMatch.exists)
    }

    @MainActor
    private var coreDraft: XCUIElement {
        app.descendants(matching: .any).matching(identifier: "core.draft").firstMatch
    }

    @MainActor
    private func enterCoreDraft(_ text: String) {
        reveal(coreDraft)
        coreDraft.tap()
        coreDraft.typeText(text)
        tapButton("core.keyboard.dismiss")
        XCTAssertTrue(waitForKeyboardHidden())
        XCTAssertEqual(coreDraft.value as? String, text)
    }

    @MainActor
    private func tapCoreControl(_ identifier: String, file: StaticString = #filePath, line: UInt = #line) {
        let control = app.buttons.matching(identifier: identifier).firstMatch
        reveal(control, file: file, line: line)
        if (identifier.hasPrefix("core.history.") || identifier.hasPrefix("core.search.")
            || identifier.hasPrefix("core.conversations.")), !control.isEnabled {
            let enabled = XCTNSPredicateExpectation(predicate: NSPredicate(format: "enabled == true"), object: control)
            XCTAssertEqual(XCTWaiter.wait(for: [enabled], timeout: 10), .completed, file: file, line: line)
        }
        XCTAssertTrue(control.isEnabled, "Core control is disabled: \(identifier)", file: file, line: line)
        control.tap()
    }

    @MainActor
    private func assertCoreLabel(_ identifier: String, _ value: String,
                                 file: StaticString = #filePath, line: UInt = #line) {
        let element = app.staticTexts.matching(identifier: identifier).firstMatch
        XCTAssertTrue(element.exists || element.waitForExistence(timeout: 10), "Missing Core label \(identifier)", file: file, line: line)
        if element.label == value { return }
        let expected = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "label == %@", value), object: element
        )
        XCTAssertEqual(XCTWaiter.wait(for: [expected], timeout: 15), .completed,
                       "Core did not reach \(value)", file: file, line: line)
    }

    @MainActor
    private func selectCoreTab(_ label: String, file: StaticString = #filePath, line: UInt = #line) {
        let tab = app.tabBars.buttons[label]
        let title = ["连接": "Core 连接", "历史": "Core 历史", "搜索": "Core 搜索", "会话": "Core 会话"][label] ?? "Core 对话"
        let screen = app.navigationBars[title]
        XCTAssertTrue(tab.exists || tab.waitForExistence(timeout: 5), file: file, line: line)
        if !tab.isSelected { tab.tap() }
        var opened = screen.exists || screen.waitForExistence(timeout: 5)
        if !opened && !tab.isSelected {
            XCTContext.runActivity(named: "Retry unselected Core tab \(label)") { activity in
                let before = XCTAttachment(string: app.debugDescription)
                before.name = "core-tab-not-selected-before-retry"
                before.lifetime = .keepAlways
                activity.add(before)
                tab.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5)).tap()
            }
            opened = screen.exists || screen.waitForExistence(timeout: 5)
        }
        XCTAssertTrue(opened, file: file, line: line)
        XCTAssertTrue(tab.isSelected, file: file, line: line)
    }

    @MainActor
    private func readCoreValue(_ identifier: String) -> String {
        let element = app.staticTexts.matching(identifier: identifier).firstMatch
        XCTAssertTrue(element.exists || element.waitForExistence(timeout: 5), "Missing Core receipt field \(identifier)")
        return element.label
    }

    @MainActor
    private func coreReceipt() -> CoreReceipt {
        selectCoreTab("连接")
        let value = CoreReceipt(operation: readCoreValue("core.operationID"),
                                turn: readCoreValue("core.turnID"),
                                generation: readCoreValue("core.generation"))
        XCTAssertNotEqual(value.operation, "none")
        XCTAssertNotEqual(value.generation, "none")
        return value
    }

    @MainActor
    private func coreAppliedLease() -> UInt64 {
        guard let value = UInt64(readCoreValue("core.appliedLease")) else {
            XCTFail("Missing numeric Core response lease")
            return 0
        }
        return value
    }

    @MainActor
    private func waitForCoreAppliedLease(after previous: UInt64) {
        let label = app.staticTexts.matching(identifier: "core.appliedLease").firstMatch
        XCTAssertTrue(label.exists || label.waitForExistence(timeout: 5))
        if let value = UInt64(label.label), value > previous { return }
        let applied = XCTNSPredicateExpectation(
            predicate: NSPredicate { candidate, _ in
                guard let value = UInt64((candidate as? XCUIElement)?.label ?? "") else { return false }
                return value > previous
            }, object: label
        )
        XCTAssertEqual(XCTWaiter.wait(for: [applied], timeout: 15), .completed,
                       "No authoritative Core response arrived for the new callback lease")
    }

    @MainActor
    private func attachCoreReceipt(_ value: CoreReceipt, name: String,
                                   recoveryLeases: (beforeReconnect: UInt64, afterReconnect: UInt64)? = nil) {
        XCTAssertNotEqual(value.turn, "none")
        var fields =
            "operation=\(value.operation)\nturn=\(value.turn)\ncore_generation=\(value.generation)\n" +
            "owner_id=\(readCoreValue("core.ownerID"))\n" +
            "character_id=\(readCoreValue("core.characterID"))\n" +
            "conversation_id=\(readCoreValue("core.conversationID"))\n" +
            "local_explicit_submission_count=\(readCoreValue("core.submissionCount"))\n" +
            "applied_response_lease=\(readCoreValue("core.appliedLease"))\n"
        if let recoveryLeases {
            fields += "lease_before_reconnect=\(recoveryLeases.beforeReconnect)\n"
            fields += "lease_after_reconnect=\(recoveryLeases.afterReconnect)\n"
        }
        let receipt = XCTAttachment(string: fields)
        receipt.name = name
        receipt.lifetime = .keepAlways
        add(receipt)
    }

    @MainActor
    private func launchDialogueFixture() {
        app.terminate()
        app.launchArguments = ["--preview-dialogue-manual"]
        app.launch()
        let scope = XCTAttachment(string:
            "DEBUG manual in-memory dialogue script. Each advance uses the normal driver/state API. " +
            "Late probes use actual retired callback tokens. No network, provider or system setting is used."
        )
        scope.name = "dialogue-manual-fixture-scope"
        scope.lifetime = .keepAlways
        add(scope)
        startMock()
        selectTab("对话")
        assertDialoguePhase("idle")
    }

    @MainActor
    private func typeNewMockDraft(_ text: String, file: StaticString = #filePath, line: UInt = #line) {
        reveal(draftField, file: file, line: line)
        draftField.tap()
        XCTAssertTrue(app.keyboards.firstMatch.waitForExistence(timeout: 5), file: file, line: line)
        // Observe the first edit before delivering the rest to the focused
        // keyboard. Keep the complete value as the precondition for the next action.
        let first = String(text.prefix(1))
        app.typeText(first)
        XCTAssertEqual(draftField.value as? String, first, file: file, line: line)
        app.typeText(String(text.dropFirst()))
        XCTAssertEqual(draftField.value as? String, text, file: file, line: line)
    }

    @MainActor
    private func enterDialogueDraft(_ text: String) {
        typeNewMockDraft(text)
        tapButton("keyboard.dismiss")
        XCTAssertTrue(waitForKeyboardHidden())
        XCTAssertEqual(draftField.value as? String, text)
    }

    @MainActor
    private func injectLateDialogueAndWait(file: StaticString = #filePath, line: UInt = #line) {
        let counter = app.staticTexts.matching(identifier: "dialogue.probeCount").firstMatch
        XCTAssertTrue(counter.waitForExistence(timeout: 5), file: file, line: line)
        guard let previous = Int(counter.label) else {
            XCTFail("Missing numeric late-delivery probe count", file: file, line: line)
            return
        }
        tapDialogueControl("action.injectLateDialogueFixture", file: file, line: line)
        // An unchanged result is meaningful only after the actual injection
        // control ran. The count persists across cache clear, revoke and reset.
        let delivered = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "label == %@", String(previous + 1)), object: counter
        )
        XCTAssertEqual(XCTWaiter.wait(for: [delivered], timeout: 5), .completed,
                       "Late callback injection did not execute exactly once", file: file, line: line)
    }

    @MainActor
    private func assertDialoguePhase(_ phase: String, file: StaticString = #filePath, line: UInt = #line) {
        let label = app.staticTexts.matching(identifier: "dialogue.phase").firstMatch
        XCTAssertTrue(label.waitForExistence(timeout: 5), file: file, line: line)
        let expected = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "label == %@", phase), object: label
        )
        XCTAssertEqual(XCTWaiter.wait(for: [expected], timeout: 5), .completed,
                       "Dialogue did not reach \(phase), observed \(label.label)", file: file, line: line)
    }

    @MainActor
    private func assertDialogueReply(sequence: Int, file: StaticString = #filePath, line: UInt = #line) {
        let reply = app.descendants(matching: .any)
            .matching(identifier: "chat.message.mock-companion-\(sequence)")
        XCTAssertTrue(reply.firstMatch.waitForExistence(timeout: 5), file: file, line: line)
        XCTAssertEqual(reply.count, 1, file: file, line: line)
        XCTAssertTrue(reply.firstMatch.label.contains("Mock 已收到第 \(sequence) 条预览消息。"), file: file, line: line)
        XCTAssertFalse(reply.firstMatch.label.contains("迟到片段不得恢复"), file: file, line: line)
        XCTAssertEqual(app.descendants(matching: .any)
            .matching(identifier: "chat.message.mock-user-\(sequence)").count, 1, file: file, line: line)
    }

    @MainActor
    private func assertSubmissionCount(_ value: String, file: StaticString = #filePath, line: UInt = #line) {
        selectTab("设置", file: file, line: line)
        let count = app.staticTexts.matching(identifier: "mock.sentCount").firstMatch
        reveal(count, file: file, line: line)
        XCTAssertEqual(count.label, value, file: file, line: line)
    }

    private enum RendererFixtureError: Error {
        case missingConfiguration
    }

    @MainActor
    private func launchRendererFixture(
        environmentKey: String = "AETHERIA_RENDERER_URL", additionalArguments: [String] = []
    ) throws {
        // Xcode normalizes literal URL values in .xctestrun environments as paths.
        guard let encoded = ProcessInfo.processInfo.environment[environmentKey + "_BASE64"],
              let bytes = Data(base64Encoded: encoded),
              let endpoint = String(data: bytes, encoding: .utf8),
              endpoint.hasPrefix("http://127.0.0.1:") else {
            XCTFail("Missing renderer fixture configuration: \(environmentKey). Run the complete iOS validation entry point.")
            throw RendererFixtureError.missingConfiguration
        }
        app.terminate()
        app.launchArguments = [
            "--preview-renderer-url", endpoint, "--preview-renderer-test-diagnostics"
        ] + additionalArguments
        app.launch()
        XCTAssertTrue(app.navigationBars["陪伴"].waitForExistence(timeout: 5))
    }

    @MainActor
    private var avatarStatus: XCUIElement {
        app.staticTexts.matching(identifier: "avatar.status").firstMatch
    }

    @MainActor
    private func assertAvatarStatus(_ label: String, file: StaticString = #filePath, line: UInt = #line) {
        let status = avatarStatus
        XCTAssertTrue(status.waitForExistence(timeout: 5), file: file, line: line)
        reveal(status, file: file, line: line)
        let expected = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "label == %@", label), object: status
        )
        XCTAssertEqual(XCTWaiter.wait(for: [expected], timeout: 15), .completed,
                       "Renderer did not reach \(label)", file: file, line: line)
    }

    @MainActor
    private func assertAvatarMode(_ mode: String, file: StaticString = #filePath, line: UInt = #line) {
        let element = app.staticTexts.matching(identifier: "avatar.mode").firstMatch
        XCTAssertTrue(element.waitForExistence(timeout: 5), file: file, line: line)
        reveal(element, file: file, line: line)
        let expected = XCTNSPredicateExpectation(
            predicate: NSPredicate(format: "label == %@", mode), object: element
        )
        XCTAssertEqual(XCTWaiter.wait(for: [expected], timeout: 5), .completed,
                       "Renderer did not select \(mode)", file: file, line: line)
    }

    @MainActor
    private func rendererGeneration(
        after previous: UInt64? = nil, file: StaticString = #filePath, line: UInt = #line
    ) throws -> UInt64 {
        let element = app.staticTexts.matching(identifier: "avatar.generation").firstMatch
        XCTAssertTrue(element.waitForExistence(timeout: 5), file: file, line: line)
        reveal(element, file: file, line: line)
        if let previous {
            let advanced = XCTNSPredicateExpectation(
                predicate: NSPredicate { candidate, _ in
                    guard let label = (candidate as? XCUIElement)?.label,
                          let generation = UInt64(label) else { return false }
                    return generation > previous
                }, object: element
            )
            XCTAssertEqual(XCTWaiter.wait(for: [advanced], timeout: 15), .completed,
                           "Renderer request identity did not advance", file: file, line: line)
        }
        return try XCTUnwrap(UInt64(element.label), "Missing numeric renderer generation", file: file, line: line)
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
        let tabBar = app.tabBars.firstMatch
        let tab = tabBar.buttons[label]
        XCTAssertTrue(tab.waitForExistence(timeout: 5), "Missing tab \(label)", file: file, line: line)
        let screen = app.navigationBars[label]
        if !tab.isSelected {
            tab.tap()
        }
        var opened = screen.waitForExistence(timeout: 5)
        if !opened && !tab.isSelected {
            // UIKit did not select this item after the synthesized touch.
            // Re-resolve its visible bounds for one explicit coordinate tap.
            XCTContext.runActivity(named: "Retry unselected tab \(label) using its visible center") { activity in
                let beforeRetry = XCTAttachment(string: app.debugDescription)
                beforeRetry.name = "tab-not-selected-before-retry"
                beforeRetry.lifetime = .keepAlways
                activity.add(beforeRetry)
                tab.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5)).tap()
            }
            opened = screen.waitForExistence(timeout: 5)
        }
        XCTAssertTrue(opened, "The \(label) screen did not open", file: file, line: line)
        XCTAssertTrue(tab.isSelected, "The \(label) tab is not selected", file: file, line: line)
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
    private func startMock(file: StaticString = #filePath, line: UInt = #line) {
        let start = app.buttons.matching(identifier: "action.connectMock").firstMatch
        reveal(start, file: file, line: line)
        start.tap()
        let online = app.staticTexts.matching(NSPredicate(
            format: "identifier == %@ AND label == %@", "connection.status", "Mock 在线"
        )).firstMatch
        var connected = online.waitForExistence(timeout: 5)
        if !connected && start.exists {
            XCTContext.runActivity(named: "Retry Mock start while the start control is still available") { _ in
                reveal(start, file: file, line: line)
                start.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5)).tap()
            }
            connected = online.waitForExistence(timeout: 5)
        }
        XCTAssertTrue(connected, "Mock did not start", file: file, line: line)
    }

    @MainActor
    private func tapDialogueControl(_ identifier: String, file: StaticString = #filePath, line: UInt = #line) {
        let button = app.buttons.matching(identifier: identifier).firstMatch
        // An AX hit point can still fall near the floating tab bar when the
        // composer or panel moves. Scroll the whole control into the viewport.
        reveal(button, file: file, line: line)
        XCTAssertTrue(button.isEnabled, "Dialogue control is disabled: \(identifier)", file: file, line: line)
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
            // XCTest can fail while resolving a hit point for an offscreen element.
            if element.exists && visible.contains(element.frame) && element.isHittable { return }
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
    private func rotateToLandscape(file: StaticString = #filePath, line: UInt = #line) {
        // The keyboard can own windows that still report portrait geometry after rotation.
        // Measure the window containing app navigation and wait for UIKit to lay out its scene.
        let window = app.windows.containing(.navigationBar, identifier: nil).firstMatch
        func waitForWindow(landscape: Bool) -> Bool {
            let ready = XCTNSPredicateExpectation(predicate: NSPredicate { _, _ in
                guard window.exists else { return false }
                let frame = window.frame
                return landscape ? frame.width > frame.height : frame.height > frame.width
            }, object: nil)
            return XCTWaiter.wait(for: [ready], timeout: 8) == .completed
        }
        XCUIDevice.shared.orientation = .landscapeLeft
        if !waitForWindow(landscape: true) {
            XCUIDevice.shared.orientation = .portrait
            XCTAssertTrue(waitForWindow(landscape: false), file: file, line: line)
            XCUIDevice.shared.orientation = .landscapeLeft
            XCTAssertTrue(waitForWindow(landscape: true), file: file, line: line)
        }
        XCTAssertGreaterThan(app.frame.width, app.frame.height, file: file, line: line)
    }

    @MainActor
    private func capture(_ name: String) {
        let attachment = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        attachment.name = name
        attachment.lifetime = .keepAlways
        add(attachment)
    }
}

extension PreviewSmokeTests {
    @MainActor
    private func launchManagement() throws -> [String: String] {
        let config = try XCTUnwrap(ProcessInfo.processInfo.environment["AETHERIA_CORE_MANAGEMENT_FIXTURE_BASE64"])
        let raw = try XCTUnwrap(Data(base64Encoded: config))
        let fixture = try XCTUnwrap(JSONSerialization.jsonObject(with: raw) as? [String: Any])
        try launchCoreFixture(environmentKey: "AETHERIA_CORE_MANAGEMENT_CONFIG_BASE64",
                              conversationsEvidence: true, management: true)
        return fixture.compactMapValues { $0 as? String }
    }

    @MainActor
    private func openManagement() {
        selectCoreTab("会话")
        tapCoreControl("core.management.open")
        XCTAssertTrue(app.navigationBars["会话管理"].waitForExistence(timeout: 5))
    }

    @MainActor
    private func closeManagement() {
        app.navigationBars["会话管理"].buttons["关闭"].tap()
        XCTAssertTrue(app.navigationBars["Core 会话"].waitForExistence(timeout: 5))
    }

    @MainActor
    private func revealManagement(_ element: XCUIElement) {
        XCTAssertTrue(element.waitForExistence(timeout: 5))
        let scroll = app.scrollViews.containing(.staticText, identifier: "core.management.evidence").firstMatch
        let top = max(scroll.frame.minY, app.navigationBars["会话管理"].frame.maxY) + 6
        let bottom = min(scroll.frame.maxY, app.windows.firstMatch.frame.maxY) - 24
        for _ in 0..<32 {
            let frame = element.frame
            if frame.minY >= top && frame.maxY <= bottom && element.isHittable { return }
            let gap = frame.minY < top ? top - frame.minY : bottom - frame.maxY
            let distance = min(max(abs(gap) + 12, 60), (bottom - top) * 0.65)
            let delta = gap > 0 ? distance : -distance
            let center = (top + bottom) / 2
            let start = scroll.coordinate(withNormalizedOffset: .zero)
                .withOffset(CGVector(dx: scroll.frame.width * 0.90, dy: center - delta / 2 - scroll.frame.minY))
            start.press(forDuration: 0.01, thenDragTo: start.withOffset(CGVector(dx: 0, dy: delta)),
                        withVelocity: .slow, thenHoldForDuration: 0.05)
        }
        XCTFail("Management element outside sheet content: \(element.identifier) \(element.frame)")
    }

    @MainActor
    private func managementTap(_ name: String) {
        let button = app.buttons["core.management." + name]
        revealManagement(button)
        XCTAssertTrue(button.isEnabled, name)
        button.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5)).tap()
    }

    @MainActor
    private func managementRecord(_ kind: String) throws -> [String: Any] {
        let text = app.staticTexts["core.management.evidence"]
        let value = try XCTUnwrap(text.value as? String)
        var record = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(value.utf8)) as? [String: Any])
        record["kind"] = kind
        return record
    }

    @MainActor
    private func managementPage(_ filter: String, records: inout [[String: Any]]) throws -> [String] {
        managementTap(filter)
        XCTAssertTrue(app.buttons["core.management.create"].waitForExistence(timeout: 5))
        let rec = try managementRecord("page")
        let page = try XCTUnwrap(rec["page"] as? [String: Any])
        let items = try XCTUnwrap(page["items"] as? [[String: Any]])
        records.append(rec)
        return try items.map { try XCTUnwrap($0["conversation_id"] as? String) }
    }

    @MainActor
    private func managementTarget(_ id: String, archived: Bool = false, records: inout [[String: Any]]) throws {
        var ids = try managementPage(archived ? "archived" : "active", records: &records)
        if !ids.contains(id) { ids = try managementPage("next", records: &records) }
        XCTAssertTrue(ids.contains(id))
        managementTap("target." + id)
        XCTAssertTrue(app.staticTexts["core.management.targetName"].waitForExistence(timeout: 5))
        let rec = try managementRecord("target")
        let target = try XCTUnwrap(rec["target"] as? [String: Any])
        XCTAssertEqual(target["conversation_id"] as? String, id)
        records.append(rec)
    }

    @MainActor
    private func editManagementTitle(_ title: String) {
        let field = app.textFields["core.management.title"]
        if app.buttons["core.management.clearTitle"].exists { managementTap("clearTitle") }
        revealManagement(field)
        field.tap()
        XCTAssertTrue(app.keyboards.firstMatch.waitForExistence(timeout: 5))
        if !title.isEmpty { field.typeText(title) }
        field.typeText("\n")
        XCTAssertTrue(waitForKeyboardHidden())
        if !title.isEmpty { XCTAssertEqual(field.value as? String, title) }
    }

    @MainActor
    private func managementConfirm(_ action: String, target: String? = nil, cancel: Bool = false) {
        managementTap(action)
        let alert = app.alerts["确认会话操作"]
        XCTAssertTrue(alert.waitForExistence(timeout: 5))
        if let target {
            XCTAssertTrue(alert.staticTexts.matching(NSPredicate(format: "label CONTAINS %@", target)).firstMatch.exists)
        }
        alert.buttons[cancel ? "取消" : "确认"].tap()
    }

    @MainActor
    private func managementResult(_ action: String, records: inout [[String: Any]]) throws -> [String: Any] {
        XCTAssertTrue(app.staticTexts["core.management.receipt"].waitForExistence(timeout: 8))
        let row = try managementRecord("result")
        let command = try XCTUnwrap(row["command"] as? [String: Any])
        XCTAssertEqual(command["action"] as? String, action)
        XCTAssertEqual(row["result_key"] as? String, command["request_key"] as? String)
        records.append(row)
        return try XCTUnwrap(row["current"] as? [String: Any])
    }

    @MainActor
    private func attachManagement(_ name: String, _ records: [[String: Any]], _ checks: [String: Any]) throws {
        let data = try JSONSerialization.data(withJSONObject: ["scenario": name, "observations": records,
                                                               "checks": checks], options: [.sortedKeys])
        let attachment = XCTAttachment(string: String(decoding: data, as: UTF8.self))
        attachment.name = name
        attachment.lifetime = .keepAlways
        add(attachment)
    }

    @MainActor
    func testCoreManagementLayoutAndKeyboard() throws {
        let fixture = try launchManagement()
        let id = try XCTUnwrap(fixture["drop_id"])
        var observations = [[String: Any]]()
        openManagement()
        try managementTarget(id, records: &observations)
        let rename = app.buttons["core.management.rename"]
        let field = app.textFields["core.management.title"]
        // Commit no changes in this layout scenario.
        managementTap("clearTitle")
        let layout = String(decoding: Data(base64Encoded: ProcessInfo.processInfo.environment["IOS08_LAYOUT_BASE64"] ?? "") ?? Data(), as: UTF8.self)
        if layout == "landscape" { rotateToLandscape() }
        revealManagement(field)
        field.tap()
        XCTAssertTrue(app.keyboards.firstMatch.waitForExistence(timeout: 5))
        field.typeText("café")
        XCTAssertEqual(field.value as? String, "café")
        capture("ios08-layout-keyboard")
        field.typeText("\n")
        XCTAssertTrue(waitForKeyboardHidden())
        managementConfirm("rename", target: id, cancel: true)
        XCTAssertEqual(field.value as? String, "café")
        XCTAssertTrue(rename.isEnabled)
        let shot = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        shot.name = "ios08-layout-rename"
        shot.lifetime = .keepAlways
        add(shot)
        let window = app.windows.firstMatch.frame
        let frame = rename.frame
        let data = try JSONEncoder().encode([window, frame])
        let bounds = XCTAttachment(string: String(decoding: data, as: UTF8.self))
        bounds.name = "ios08-layout-button-frames"
        bounds.lifetime = .keepAlways
        add(bounds)
    }

    @MainActor
    func testCoreManagementNormal() throws {
        let fixture = try launchManagement()
        let a = try XCTUnwrap(fixture["conversation_a_id"]), b = try XCTUnwrap(fixture["conversation_b_id"])
        var records = [[String: Any]]()
        enterCoreDraft("management draft A")
        try chooseConversation(b)
        selectCoreTab("对话")
        enterCoreDraft("management draft B")
        selectCoreTab("历史")
        tapCoreControl("core.history.latest")
        let before = try readHistoryPage()
        try chooseConversation(a)
        openManagement()
        _ = try managementPage("active", records: &records)
        managementConfirm("create", cancel: true)
        managementConfirm("create")
        let created = try managementResult("create", records: &records)
        XCTAssertTrue(created["title"] is NSNull)
        XCTAssertNotEqual(created["conversation_id"] as? String, a)
        try managementTarget(b, records: &records)
        editManagementTitle("café 08")
        managementConfirm("rename", target: b)
        XCTAssertEqual(try managementResult("rename", records: &records)["title"] as? String, "café 08")
        try managementTarget(b, records: &records)
        editManagementTitle("")
        managementConfirm("rename", target: b)
        XCTAssertTrue(try managementResult("rename", records: &records)["title"] is NSNull)
        try managementTarget(b, records: &records)
        managementConfirm("archive", target: b, cancel: true)
        managementConfirm("archive", target: b)
        XCTAssertEqual(try managementResult("archive", records: &records)["state"] as? String, "archived")
        try managementTarget(b, archived: true, records: &records)
        capture("ios08-archived-restore")
        managementConfirm("restore", target: b)
        XCTAssertEqual(try managementResult("restore", records: &records)["state"] as? String, "active")
        closeManagement()
        selectCoreTab("对话")
        let draftA = try XCTUnwrap(coreDraft.value as? String)
        XCTAssertEqual(draftA, "management draft A")
        try chooseConversation(b)
        selectCoreTab("对话")
        let draftB = try XCTUnwrap(coreDraft.value as? String)
        XCTAssertEqual(draftB, "management draft B")
        selectCoreTab("历史")
        tapCoreControl("core.history.latest")
        let after = try readHistoryPage()
        let items = try XCTUnwrap(before["items"] as? NSArray)
        XCTAssertTrue(items.count > 0)
        XCTAssertEqual(items, after["items"] as? NSArray)
        try attachManagement("management-normal", records, ["draft_a": draftA, "draft_b": draftB,
                             "history_before": before, "history_after": after])
    }

    @MainActor
    func testCoreManagementRecovery() throws {
        let fixture = try launchManagement()
        let id = try XCTUnwrap(fixture["drop_id"])
        var records = [[String: Any]]()
        enterCoreDraft("retained unsent draft")
        openManagement()
        try managementTarget(id, records: &records)
        editManagementTitle("  ios08 lost  ")
        managementConfirm("rename", target: id)
        XCTAssertTrue(app.staticTexts["core.management.error"].waitForExistence(timeout: 10))
        let first = try managementRecord("pending")
        records.append(first)
        let command = try XCTUnwrap(first["command"] as? NSDictionary)
        XCTAssertFalse(app.buttons["core.management.rename"].exists)
        capture("ios08-pending-explicit-reconcile")
        closeManagement()
        let candidate = try conversationButton(id)
        XCTAssertFalse(candidate.isEnabled)
        candidate.tap()
        selectCoreTab("对话")
        XCTAssertFalse(app.buttons["core.action.send"].isEnabled)
        selectCoreTab("连接")
        tapCoreControl("core.action.disconnect")
        tapCoreControl("core.action.reconnect")
        selectCoreTab("对话")
        assertCoreLabel("core.connectionStatus", "Mac Core 已连接")
        openManagement()
        XCTAssertEqual(try managementRecord("pending")["command"] as? NSDictionary, command)
        records.append(try managementRecord("pending"))
        XCUIDevice.shared.press(.home)
        XCTAssertTrue(app.wait(for: .runningBackground, timeout: 5) || app.state == .runningBackgroundSuspended)
        app.activate()
        XCTAssertTrue(app.wait(for: .runningForeground, timeout: 10))
        let last = try managementRecord("pending")
        XCTAssertEqual(last["command"] as? NSDictionary, command)
        records.append(last)
        managementTap("reconcile")
        let current = try managementResult("rename", records: &records)
        XCTAssertEqual(current["title"] as? String, "later authority")
        let receipt = try XCTUnwrap(records.last?["receipt"] as? [String: Any])
        XCTAssertGreaterThan(try historyInteger(current, "metadata_revision"), try historyInteger(receipt, "metadata_revision"))
        closeManagement()
        selectCoreTab("对话")
        let draft = try XCTUnwrap(coreDraft.value as? String)
        XCTAssertEqual(draft, "retained unsent draft")
        try attachManagement("management-recovery", records, ["draft": draft])
    }

    @MainActor
    func testCoreManagementConflictAndPendingChat() throws {
        let fixture = try launchManagement()
        let id = try XCTUnwrap(fixture["conflict_id"]), a = try XCTUnwrap(fixture["conversation_a_id"])
        var records = [[String: Any]]()
        enterCoreDraft("hold")
        tapCoreControl("core.action.send")
        assertCoreLabel("core.partial", "mock")
        openManagement()
        _ = try managementPage("active", records: &records)
        XCTAssertFalse(app.buttons["core.management.create"].isEnabled)
        closeManagement()
        selectCoreTab("对话")
        XCTAssertTrue(app.buttons["core.action.reconcile"].exists)
        tapCoreControl("core.action.cancel")
        assertCoreLabel("core.status", "Core 回合已停止")
        openManagement()
        try managementTarget(a, records: &records)
        XCTAssertFalse(app.buttons["core.management.archive"].isEnabled)
        capture("ios08-current-cannot-archive")
        managementTap("closeTarget")
        try managementTarget(id, records: &records)
        editManagementTitle("confirmed")
        managementConfirm("rename", target: id)
        XCTAssertTrue(app.staticTexts["core.management.error"].waitForExistence(timeout: 8))
        XCTAssertFalse(app.buttons["core.management.rename"].exists)
        let rejected = try managementRecord("conflict")
        records.append(rejected)
        capture("ios08-conflict-refresh")
        try managementTarget(id, records: &records)
        XCTAssertEqual(app.textFields["core.management.title"].value as? String, "external edit")
        editManagementTitle("confirmed")
        managementConfirm("rename", target: id)
        _ = try managementResult("rename", records: &records)
        let rejectedCommand = try XCTUnwrap(rejected["command"] as? [String: Any])
        XCTAssertNotEqual(rejectedCommand["request_key"] as? String, records.last?["result_key"] as? String)
        try attachManagement("management-conflict", records, ["original_operation": coreOperationFromChat()])
    }

    @MainActor
    private func coreOperationFromChat() -> String {
        closeManagement()
        return coreReceipt().operation
    }
}

extension PreviewSmokeTests {
    @MainActor
    func testCoreContextReset() throws {
        let encoded = try XCTUnwrap(ProcessInfo.processInfo.environment["AETHERIA_CORE_RESET_FIXTURE_BASE64"])
        let json = try XCTUnwrap(Data(base64Encoded: encoded))
        let fixture = try XCTUnwrap(JSONSerialization.jsonObject(with: json) as? [String: Any])
        let a = try XCTUnwrap(fixture["conversation_a_id"] as? String)
        let b = try XCTUnwrap(fixture["conversation_b_id"] as? String)
        try launchCoreFixture(environmentKey: "AETHERIA_CORE_RESET_CONFIG_BASE64",
                              conversationsEvidence: true, management: true, contextReset: true)

        if let encodedLayout = ProcessInfo.processInfo.environment["AETHERIA_CORE_RESET_LAYOUT_BASE64"] {
            let mode = String(decoding: try XCTUnwrap(Data(base64Encoded: encodedLayout)), as: UTF8.self)
            try resetLayout(mode)
            return
        }
        try chooseConversation(b)
        selectCoreTab("对话")
        enterCoreDraft("isolate draft bravo")
        selectCoreTab("历史")
        tapCoreControl("core.history.latest")
        let historyBeforeB = try readHistoryPage()
        try chooseConversation(a)
        selectCoreTab("对话")

        enterCoreDraft("hold")
        tapCoreControl("core.action.send")
        assertCoreLabel("core.partial", "mock")
        XCTAssertFalse(app.buttons["core.reset.open"].isEnabled)
        tapCoreControl("core.action.cancel")
        assertCoreLabel("core.status", "Core 回合已停止")
        let originalOperation = coreReceipt().operation
        selectCoreTab("对话")
        let draftBeforeReset = "ios09 new generation"
        enterCoreDraft(draftBeforeReset)
        selectCoreTab("历史")
        tapCoreControl("core.history.latest")
        let historyBeforeA = try readHistoryPage()
        let oldItems = try XCTUnwrap(historyBeforeA["items"] as? [[String: Any]])
        let oldMarker = try XCTUnwrap(oldItems.first { $0["content"] as? String == "ios09 legacy alpha" })
        let oldBody = app.staticTexts["core.history.body.\(try historyInteger(oldMarker, "seq"))"]
        reveal(oldBody)
        let oldFrame = oldBody.frame
        selectCoreTab("对话")

        openManagement()
        var management = [[String: Any]]()
        try managementTarget(a, records: &management)
        editManagementTitle("IOS-09 alpha")
        managementConfirm("rename", target: a)
        XCTAssertTrue(app.staticTexts["core.management.pending"].waitForExistence(timeout: 10))
        closeManagement()
        selectCoreTab("对话")
        XCTAssertFalse(app.buttons["core.reset.open"].isEnabled)
        XCTAssertFalse(app.buttons["core.action.send"].isEnabled)
        openManagement()
        managementTap("reconcile")
        _ = try managementResult("rename", records: &management)
        closeManagement()
        selectCoreTab("对话")

        var steps = [[String: Any]]()
        steps.append(try resetPreview("cancel-preview", conversation: a))
        capture("ios09-confirmation-cancel")
        app.buttons["core.reset.cancel"].tap()
        XCTAssertTrue(app.buttons["core.reset.open"].waitForExistence(timeout: 5))
        steps.append(try resetRecord("cancelled"))
        XCTAssertEqual(coreDraft.value as? String, draftBeforeReset)

        steps.append(try resetPreview("conflict-preview", conversation: a))
        tapCoreControl("core.reset.confirm")
        assertCoreLabel("core.reset.status", "上下文或会话已更新。请重新读取预览并确认。")
        steps.append(try resetRecord("conflict"))
        capture("ios09-cas-reconfirm")

        steps.append(try resetPreview("normal-preview", conversation: a))
        tapCoreControl("core.reset.confirm")
        assertCoreLabel("core.reset.status", "当前上下文第 2 代。草稿仍待发送。")
        steps.append(try resetRecord("normal"))
        XCTAssertFalse(app.staticTexts["core.submitted"].exists)
        XCTAssertFalse(app.staticTexts["core.partial"].exists)
        XCTAssertFalse(app.staticTexts["core.committed"].exists)
        XCTAssertEqual(coreDraft.value as? String, draftBeforeReset)
        tapCoreControl("core.action.reconcile")
        assertCoreLabel("core.reset.previousOperation", "此前上下文的原操作")
        assertCoreLabel("core.status", "此前原操作已停止")
        capture("ios09-old-operation-separate")

        let historyRetained = try readHistoryPage()
        XCTAssertEqual(try historyPageData(["items": historyBeforeA["items"] ?? []]),
                       try historyPageData(["items": historyRetained["items"] ?? []]))
        XCTAssertEqual(oldBody.frame.minY, oldFrame.minY, accuracy: 2)
        capture("ios09-history-reading-position")
        try submitSearchQuery("ios09 legacy alpha", speaker: "user")
        let search = try readSearchRecord("reset-old-search")
        let hit = try XCTUnwrap(searchItems(search).first)
        let seq = try historyInteger(hit, "seq")
        let result = app.buttons["core.search.open.\(seq)"]
        reveal(result)
        let initialFrame = result.frame
        result.tap()
        let body = app.staticTexts["core.search.context.body.\(seq)"]
        assertCoreLabel("core.search.context.body.\(seq)", "ios09 legacy alpha")
        reveal(body)
        let location = try readLocationRecord("reset-old-original")
        capture("ios09-original-after-reset")
        tapCoreControl("core.search.back")
        XCTAssertEqual(result.frame.minY, initialFrame.minY, accuracy: 2)
        XCTAssertEqual(try searchMessageIDs(readSearchRecord("reset-return")), try searchMessageIDs(search))

        selectCoreTab("对话")
        let field = coreDraft
        reveal(field)
        field.tap()
        XCTAssertTrue(app.keyboards.firstMatch.waitForExistence(timeout: 5))
        let draftAfterReset = try XCTUnwrap(field.value as? String)
        XCTAssertEqual(draftAfterReset, draftBeforeReset)
        capture("ios09-restored-draft-focus")
        tapButton("core.keyboard.dismiss")
        tapCoreControl("core.action.send")
        assertCoreLabel("core.status", "Core 回复已核对")
        let newOperation = coreReceipt().operation
        selectCoreTab("对话")
        enterCoreDraft("retained draft alpha")
        steps.append(try resetPreview("loss-preview", conversation: a))
        tapCoreControl("core.reset.confirm")
        assertCoreLabel("core.reset.pending", "上下文重置结果待核对。请核对原请求，草稿仍然保留。")
        steps.append(try resetRecord("unknown"))
        XCTAssertFalse(app.buttons["core.reset.cancel"].exists)
        XCTAssertFalse(app.buttons["core.action.send"].isEnabled)

        selectCoreTab("连接")
        tapCoreControl("core.action.disconnect")
        selectCoreTab("对话")
        steps.append(try resetRecord("offline"))
        XCTAssertFalse(app.buttons["core.reset.recover"].isEnabled)
        selectCoreTab("连接")
        tapCoreControl("core.action.reconnect")
        selectCoreTab("对话")
        assertCoreLabel("core.connectionStatus", "Mac Core 已连接")
        steps.append(try resetRecord("reconnected"))
        XCTAssertFalse(try conversationButton(b).isEnabled)
        openManagement()
        _ = try managementPage("active", records: &management)
        XCTAssertFalse(app.buttons["core.management.create"].isEnabled)
        closeManagement()
        selectCoreTab("对话")
        XCUIDevice.shared.press(.home)
        XCTAssertTrue(app.wait(for: .runningBackground, timeout: 5) || app.state == .runningBackgroundSuspended)
        app.activate()
        XCTAssertTrue(app.wait(for: .runningForeground, timeout: 10))
        steps.append(try resetRecord("home"))
        capture("ios09-recovery-original-command")
        tapCoreControl("core.reset.recover")
        assertCoreLabel("core.reset.status", "当前会话或角色已归档。可继续查看历史，发送已暂停。")
        steps.append(try resetRecord("recovered"))
        XCTAssertFalse(app.buttons["core.action.send"].isEnabled)
        XCTAssertFalse(app.buttons["core.reset.open"].isEnabled)
        XCTAssertFalse(app.staticTexts["core.committed"].exists)
        let draftA = try XCTUnwrap(coreDraft.value as? String)
        capture("ios09-recovered-current-archived")

        try chooseConversation(b)
        selectCoreTab("对话")
        let draftB = try XCTUnwrap(coreDraft.value as? String)
        selectCoreTab("历史")
        tapCoreControl("core.history.latest")
        let historyB = try readHistoryPage()
        XCTAssertEqual(try historyPageData(["items": historyBeforeB["items"] ?? []]),
                       try historyPageData(["items": historyB["items"] ?? []]))
        let record: [String: Any] = ["scenario": "reset-native", "observations": steps, "checks": [
            "original_operation": originalOperation, "new_operation": newOperation,
            "draft_a": draftA, "draft_b": draftB, "draft_before_normal": draftBeforeReset,
            "draft_after_normal": draftAfterReset, "history_a": historyRetained, "history_b": historyB,
            "search": search, "location": location
        ]]
        let data = try JSONSerialization.data(withJSONObject: record, options: [.sortedKeys])
        let attachment = XCTAttachment(string: String(decoding: data, as: UTF8.self))
        attachment.name = "reset-native"
        attachment.lifetime = .keepAlways
        add(attachment)
    }

    @MainActor
    private func resetLayout(_ mode: String) throws {
        if mode == "landscape-keyboard" {
            rotateToLandscape()
            XCTAssertGreaterThan(app.frame.width, app.frame.height)
        }
        let fixture = try resetRecord("layout")
        let conversation = try XCTUnwrap(fixture["conversation_id"] as? String)
        enterCoreDraft("layout draft")
        try resetPreview("layout-preview", conversation: conversation)
        capture("ios09-layout-confirmation")
        app.buttons["core.reset.cancel"].tap()
        XCTAssertTrue(app.buttons["core.reset.open"].waitForExistence(timeout: 5))
        let field = coreDraft
        reveal(field)
        field.tap()
        XCTAssertTrue(app.keyboards.firstMatch.waitForExistence(timeout: 5))
        XCTAssertEqual(field.value as? String, "layout draft")
        capture("ios09-layout-draft-keyboard")
        tapButton("core.keyboard.dismiss")
        try resetPreview("layout-confirmation", conversation: conversation)
        let confirm = app.buttons["core.reset.confirm"]
        revealResetConfirmation(confirm)
        capture("ios09-layout-confirm-control")
        let layout: [String: Any] = [
            "mode": mode, "window": [app.frame.width, app.frame.height],
            "confirm_frame": [confirm.frame.minX, confirm.frame.minY, confirm.frame.width, confirm.frame.height],
            "confirm_label": confirm.label, "confirm_enabled": confirm.isEnabled
        ]
        let data = try JSONSerialization.data(withJSONObject: layout, options: [.sortedKeys])
        let attachment = XCTAttachment(string: String(decoding: data, as: UTF8.self))
        attachment.name = "ios09-layout-observation"
        attachment.lifetime = .keepAlways
        add(attachment)
        // The full scenario exercises confirmation and the real write.
        app.buttons["core.reset.cancel"].tap()
    }

    @MainActor
    private func revealResetConfirmation(_ confirm: XCUIElement) {
        let sheetScroll = app.scrollViews.containing(.staticText, identifier: "core.reset.previewEvidence").firstMatch
        let sheetNavigation = app.navigationBars["重新开始上下文"]
        XCTAssertTrue(sheetScroll.exists && sheetNavigation.exists)
        let frame = sheetScroll.frame.intersection(app.windows.firstMatch.frame)
        let top = max(frame.minY, sheetNavigation.frame.maxY)
        let visible = CGRect(x: frame.minX, y: top, width: frame.width, height: frame.maxY - top).insetBy(dx: 4, dy: 4)
        for _ in 0..<16 {
            if confirm.exists, visible.contains(confirm.frame), confirm.isHittable { return }
            let direction: CGFloat = confirm.exists && confirm.frame.minY < visible.minY ? 1 : -1
            let start = sheetScroll.coordinate(withNormalizedOffset: .zero).withOffset(CGVector(
                dx: visible.maxX - sheetScroll.frame.minX - 10, dy: visible.midY - sheetScroll.frame.minY
            ))
            start.press(forDuration: 0.01, thenDragTo: start.withOffset(CGVector(dx: 0, dy: direction * visible.height / 3)),
                        withVelocity: .slow, thenHoldForDuration: 0.05)
        }
        XCTFail("Reset confirmation button is outside the sheet: \(confirm.frame), \(visible)")
    }

    @MainActor
    @discardableResult
    private func resetPreview(_ kind: String, conversation: String) throws -> [String: Any] {
        tapCoreControl("core.reset.open")
        XCTAssertTrue(app.buttons["core.reset.cancel"].waitForExistence(timeout: 10))
        XCTAssertTrue(app.staticTexts["core.reset.heading"].exists)
        XCTAssertTrue(app.descendants(matching: .any)["core.reset.character"].exists)
        XCTAssertTrue(app.descendants(matching: .any)["core.reset.generation"].exists)
        XCTAssertTrue(app.descendants(matching: .any)["core.reset.pendingTurns"].exists)
        assertCoreLabel("core.reset.conversationID", "会话 ID \(conversation)")
        return try resetRecord(kind, identifier: "core.reset.previewEvidence")
    }

    @MainActor
    private func resetRecord(_ kind: String, identifier: String = "core.reset.evidence") throws -> [String: Any] {
        let element = app.staticTexts[identifier]
        XCTAssertTrue(element.waitForExistence(timeout: 5))
        var record = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(element.label.utf8)) as? [String: Any])
        record["kind"] = kind
        return record
    }
}
