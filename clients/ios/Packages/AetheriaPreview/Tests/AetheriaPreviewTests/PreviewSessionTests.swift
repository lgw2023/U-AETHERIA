import Foundation
import XCTest
@testable import AetheriaPreview

final class PreviewSessionTests: XCTestCase {
    private let referenceDate = Date(timeIntervalSince1970: 1_700_000_000)

    func testInitialStateHasNoProtectedDataOrEditableDraft() {
        let session = PreviewSession(referenceDate: referenceDate)

        XCTAssertEqual(session.connection, .unpaired)
        XCTAssertNil(session.host)
        assertCacheCleared(session)
        XCTAssertFalse(session.canEditDraft)
        XCTAssertFalse(session.canSend)
    }

    func testConnectLoadsOnlyFixedSyntheticData() {
        var session = PreviewSession(referenceDate: referenceDate)

        XCTAssertTrue(session.connectMock())
        XCTAssertEqual(session.connection, .online)
        XCTAssertEqual(session.host?.id, "synthetic-host")
        XCTAssertEqual(session.character?.id, "synthetic-character")
        XCTAssertEqual(session.messages.count, 2)
        XCTAssertEqual(session.memories.count, 2)
        XCTAssertEqual(session.lastLoadedAt, referenceDate.addingTimeInterval(1))
        XCTAssertFalse(session.cacheIsEmpty)
        XCTAssertTrue(session.canEditDraft)
        XCTAssertFalse(session.canSend)
        XCTAssertEqual(session.sentCount, 0)
        XCTAssertNil(session.lastReceipt)
    }

    func testRepeatedConnectCannotReplaceExistingConversationOrDraft() {
        var session = connected()
        session.setDraft("已显式发送的消息")
        session.sendDraft()
        session.setDraft("未发送草稿")
        let before = session

        XCTAssertFalse(session.connectMock())
        XCTAssertEqual(session, before)

        session.disconnect()
        let offline = session
        XCTAssertFalse(session.connectMock())
        XCTAssertEqual(session, offline)
    }

    func testDisconnectRetainsCachedDataReceiptAndDraft() {
        var session = connected()
        session.setDraft("先在线发送")
        session.sendDraft()
        session.setDraft("之后再发送")
        let before = session

        XCTAssertTrue(session.disconnect())
        XCTAssertEqual(session.connection, .offline)
        XCTAssertEqual(session.host, before.host)
        XCTAssertEqual(session.character, before.character)
        XCTAssertEqual(session.messages, before.messages)
        XCTAssertEqual(session.memories, before.memories)
        XCTAssertEqual(session.draft, before.draft)
        XCTAssertEqual(session.lastReceipt, before.lastReceipt)
        XCTAssertEqual(session.lastLoadedAt, before.lastLoadedAt)
        XCTAssertTrue(session.canEditDraft)
        XCTAssertFalse(session.canSend)
    }

    func testOfflineSubmissionLeavesEveryValueUnchanged() {
        var session = connected()
        session.disconnect()
        session.setDraft("只在当前预览中保留")
        let before = session

        XCTAssertEqual(session.sendDraft(), .notConnected)
        XCTAssertEqual(session, before)
    }

    func testReconnectNeverSubmitsOrReplacesDraft() {
        var session = connected()
        session.setDraft("重连后仍须手动发送")
        let before = session
        session.disconnect()

        XCTAssertTrue(session.reconnect())
        XCTAssertEqual(session, before)
        XCTAssertTrue(session.canSend)
        XCTAssertEqual(session.sentCount, 0)
        XCTAssertNil(session.lastReceipt)

        XCTAssertEqual(session.sendDraft(), .sent(PreviewReceipt(
            id: "mock-receipt-1",
            sequence: 1,
            messageID: "mock-user-1",
            acceptedAt: referenceDate.addingTimeInterval(2)
        )))
        XCTAssertEqual(session.sentCount, 1)
        XCTAssertEqual(session.draft, "")
    }

    func testExplicitSubmissionAddsTrimmedTextFixedReplyAndMatchingReceipt() {
        var session = connected()
        let originalMemories = session.memories
        session.setDraft("  预览文字\n")

        guard case let .sent(receipt) = session.sendDraft() else {
            return XCTFail("An explicit online submission should receive a mock receipt.")
        }

        XCTAssertEqual(session.messages.count, 4)
        XCTAssertEqual(session.messages[2].text, "预览文字")
        XCTAssertEqual(session.messages[2].role, .user)
        XCTAssertEqual(session.messages[2].id, receipt.messageID)
        XCTAssertEqual(session.messages[3].role, .companion)
        XCTAssertEqual(
            session.messages[3].text,
            "Mock 已收到第 1 条预览消息。这是固定的合成回复，未发送到真实 Mac 或模型服务。"
        )
        XCTAssertEqual(session.messages[2].createdAt, receipt.acceptedAt)
        XCTAssertEqual(session.messages[3].createdAt, receipt.acceptedAt)
        XCTAssertEqual(receipt.acceptedAt, referenceDate.addingTimeInterval(2))
        XCTAssertEqual(session.lastReceipt, receipt)
        XCTAssertEqual(session.lastLoadedAt, referenceDate.addingTimeInterval(1))
        XCTAssertEqual(session.memories, originalMemories)
        XCTAssertEqual(session.draft, "")
        XCTAssertFalse(session.canSend)
    }

    func testBlankSubmissionIsACompleteNoOp() {
        for blank in ["", " \n\t ", "\u{3000}\n"] {
            var session = connected()
            session.setDraft(blank)
            let before = session

            XCTAssertFalse(session.canSend)
            XCTAssertEqual(session.sendDraft(), .emptyDraft)
            XCTAssertEqual(session, before)
        }
    }

    func testUnpairedSessionRejectsDraftSendAndConnectionShortcuts() {
        var session = PreviewSession(referenceDate: referenceDate)
        let before = session

        XCTAssertFalse(session.setDraft("不应保留"))
        XCTAssertEqual(session.sendDraft(), .notConnected)
        XCTAssertFalse(session.disconnect())
        XCTAssertFalse(session.reconnect())
        XCTAssertFalse(session.loadSampleCache())
        XCTAssertFalse(session.revoke())
        XCTAssertFalse(session.clearCache())
        XCTAssertFalse(session.reset())
        XCTAssertEqual(session, before)
    }

    func testRevocationClearsProtectedDataAndBlocksAllSessionActions() {
        var session = connected()
        session.setDraft("之前发送")
        session.sendDraft()
        session.setDraft("等待发送")

        XCTAssertTrue(session.revoke())
        XCTAssertEqual(session.connection, .revoked)
        XCTAssertNil(session.host)
        assertCacheCleared(session)
        XCTAssertFalse(session.canEditDraft)
        XCTAssertFalse(session.canSend)
        let revoked = session

        XCTAssertFalse(session.connectMock())
        XCTAssertFalse(session.reconnect())
        XCTAssertFalse(session.disconnect())
        XCTAssertFalse(session.loadSampleCache())
        XCTAssertFalse(session.setDraft("不得重新保留"))
        XCTAssertEqual(session.sendDraft(), .notConnected)
        XCTAssertFalse(session.revoke())
        XCTAssertFalse(session.clearCache())
        XCTAssertEqual(session, revoked)

        XCTAssertTrue(session.reset())
        XCTAssertEqual(session.connection, .unpaired)
        XCTAssertTrue(session.connectMock())
        XCTAssertEqual(session.sentCount, 0)
        XCTAssertEqual(session.messages.count, 2)
    }

    func testLearningRevocationWhileOfflineAlsoClearsCacheAndDraft() {
        var session = connected()
        session.disconnect()
        session.setDraft("离线草稿")

        XCTAssertTrue(session.revoke())
        XCTAssertEqual(session.connection, .revoked)
        XCTAssertNil(session.host)
        assertCacheCleared(session)
    }

    func testClearCacheKeepsHostAndConnectionButRemovesAllProtectedValues() {
        for offline in [false, true] {
            var session = connected()
            session.setDraft("先发送一次")
            session.sendDraft()
            session.setDraft("待清理的草稿")
            if offline { session.disconnect() }
            let host = session.host
            let connection = session.connection

            XCTAssertTrue(session.clearCache())
            XCTAssertEqual(session.connection, connection)
            XCTAssertEqual(session.host, host)
            assertCacheCleared(session)
            XCTAssertTrue(session.canEditDraft)
            XCTAssertFalse(session.canSend)
            let cleared = session
            XCTAssertFalse(session.clearCache())
            XCTAssertEqual(session, cleared)
        }
    }

    func testReconnectAfterClearDoesNotRestoreCachedContent() {
        var session = connected()
        session.disconnect()
        session.clearCache()
        session.setDraft("重连后还需要选定示例角色")
        let draft = session.draft

        XCTAssertTrue(session.reconnect())
        XCTAssertTrue(session.cacheIsEmpty)
        XCTAssertEqual(session.draft, draft)
        XCTAssertFalse(session.canSend)
        XCTAssertEqual(session.sendDraft(), .noCharacter)
        XCTAssertEqual(session.sentCount, 0)
        XCTAssertTrue(session.messages.isEmpty)
    }

    func testExplicitSampleReloadPreservesNewDraftWithoutSendingIt() {
        var session = connected()
        session.clearCache()
        session.setDraft("重新载入后也不能自动发送")

        XCTAssertTrue(session.loadSampleCache())
        XCTAssertEqual(session.draft, "重新载入后也不能自动发送")
        XCTAssertEqual(session.messages.count, 2)
        XCTAssertEqual(session.memories.count, 2)
        XCTAssertEqual(session.sentCount, 0)
        XCTAssertNil(session.lastReceipt)
        XCTAssertEqual(session.lastLoadedAt, referenceDate.addingTimeInterval(2))
        XCTAssertTrue(session.canSend)
    }

    func testSampleReloadNeverOverwritesExistingConversation() {
        var session = connected()
        session.setDraft("保留这条显式消息")
        session.sendDraft()
        let before = session

        XCTAssertFalse(session.loadSampleCache())
        XCTAssertEqual(session, before)
    }

    func testSampleReloadWhileOfflineIsRejectedWithoutChangingDraft() {
        var session = connected()
        session.clearCache()
        session.disconnect()
        session.setDraft("仍然离线")
        let before = session

        XCTAssertFalse(session.loadSampleCache())
        XCTAssertEqual(session, before)
    }

    func testNoSelectedCharacterRejectsSendAndPreservesDraft() {
        var session = connected()
        session.clearCache()
        session.setDraft("先等示例角色恢复")
        let before = session

        XCTAssertFalse(session.canSend)
        XCTAssertEqual(session.sendDraft(), .noCharacter)
        XCTAssertEqual(session, before)
    }

    func testResetProducesTheOriginalStateIncludingSyntheticClock() {
        var session = connected()
        session.setDraft("消息")
        session.sendDraft()
        session.disconnect()
        session.setDraft("待发送")

        XCTAssertTrue(session.reset())
        XCTAssertEqual(session, PreviewSession(referenceDate: referenceDate))
        XCTAssertTrue(session.connectMock())
        XCTAssertEqual(session, connected())
    }

    func testCacheClearDoesNotReuseReceiptOrMessageIdentifiers() {
        var session = connected()
        session.setDraft("第一条")
        guard case let .sent(first) = session.sendDraft() else {
            return XCTFail("Expected first mock receipt.")
        }
        session.clearCache()
        session.loadSampleCache()
        session.setDraft("第二条")
        guard case let .sent(second) = session.sendDraft() else {
            return XCTFail("Expected second mock receipt.")
        }

        XCTAssertEqual(first.sequence, 1)
        XCTAssertEqual(second.sequence, 2)
        XCTAssertNotEqual(first.id, second.id)
        XCTAssertNotEqual(first.messageID, second.messageID)
        XCTAssertEqual(session.sentCount, 1)
        XCTAssertEqual(second.acceptedAt, referenceDate.addingTimeInterval(4))
    }

    func testSubmittingAgainWithoutNewDraftDoesNotDuplicateAReceipt() {
        var session = connected()
        session.setDraft("一次显式提交")
        session.sendDraft()
        let before = session

        XCTAssertEqual(session.sendDraft(), .emptyDraft)
        XCTAssertEqual(session, before)
    }

    func testSameReferenceDateAndActionsProduceIdenticalResults() {
        var first = PreviewSession(referenceDate: referenceDate)
        var second = PreviewSession(referenceDate: referenceDate)
        for index in 0..<10 {
            if index == 0 {
                first.connectMock()
                second.connectMock()
            }
            first.setDraft("合成内容 \(index)")
            second.setDraft("合成内容 \(index)")
            first.disconnect()
            second.disconnect()
            first.reconnect()
            second.reconnect()
            XCTAssertEqual(first.sendDraft(), second.sendDraft())
            XCTAssertEqual(first, second)
        }
    }

    func testRejectedTransitionsDoNotAdvanceClock() {
        var session = connected()
        XCTAssertFalse(session.reconnect())
        XCTAssertFalse(session.connectMock())
        XCTAssertFalse(session.loadSampleCache())
        XCTAssertEqual(session.sendDraft(), .emptyDraft)
        session.disconnect()
        XCTAssertFalse(session.disconnect())
        session.setDraft("离线拒绝")
        XCTAssertEqual(session.sendDraft(), .notConnected)
        session.reconnect()

        guard case let .sent(receipt) = session.sendDraft() else {
            return XCTFail("Expected explicit mock send after reconnect.")
        }
        XCTAssertEqual(receipt.acceptedAt, referenceDate.addingTimeInterval(2))
    }

    func testChatHistoryRemainsBoundedAndKeepsCompleteLatestPairs() {
        var session = connected()
        for index in 1...100 {
            session.setDraft("第 \(index) 条")
            guard case .sent = session.sendDraft() else {
                return XCTFail("Expected explicit mock submission \(index).")
            }
        }

        XCTAssertEqual(session.messages.count, PreviewSession.messageLimit)
        XCTAssertEqual(session.messages.first?.id, "mock-user-71")
        XCTAssertEqual(session.messages.last?.id, "mock-companion-100")
        XCTAssertEqual(Set(session.messages.map(\.id)).count, PreviewSession.messageLimit)
        XCTAssertEqual(session.sentCount, 100)
        XCTAssertEqual(session.lastReceipt?.sequence, 100)
        for pairStart in stride(from: 0, to: session.messages.count, by: 2) {
            XCTAssertEqual(session.messages[pairStart].role, .user)
            XCTAssertEqual(session.messages[pairStart + 1].role, .companion)
        }
    }

    func testDraftLimitPreservesWholeExtendedGraphemeClusters() {
        var session = connected()
        let family = "👨‍👩‍👧‍👦"
        let longDraft = String(repeating: family, count: PreviewSession.draftLimit + 3)

        XCTAssertTrue(session.setDraft(longDraft))
        XCTAssertEqual(session.draft.count, PreviewSession.draftLimit)
        XCTAssertEqual(session.draft, String(repeating: family, count: PreviewSession.draftLimit))
        XCTAssertFalse(session.setDraft(longDraft))
        XCTAssertTrue(session.canSend)

        guard case .sent = session.sendDraft() else {
            return XCTFail("A bounded nonblank draft should be accepted.")
        }
        XCTAssertEqual(session.messages[2].text.count, PreviewSession.draftLimit)
    }

    func testDraftIsIndependentOfCacheAndCanBeClearedAfterCacheWasEmpty() {
        var session = connected()
        session.clearCache()
        session.disconnect()
        session.setDraft("离线新草稿")

        XCTAssertTrue(session.cacheIsEmpty)
        XCTAssertTrue(session.clearCache())
        XCTAssertEqual(session.draft, "")
        XCTAssertEqual(session.connection, .offline)
        XCTAssertNotNil(session.host)
        assertCacheCleared(session)
    }

    private func connected() -> PreviewSession {
        var session = PreviewSession(referenceDate: referenceDate)
        session.connectMock()
        return session
    }

    private func assertCacheCleared(
        _ session: PreviewSession,
        file: StaticString = #filePath,
        line: UInt = #line
    ) {
        XCTAssertTrue(session.cacheIsEmpty, file: file, line: line)
        XCTAssertNil(session.character, file: file, line: line)
        XCTAssertTrue(session.messages.isEmpty, file: file, line: line)
        XCTAssertTrue(session.memories.isEmpty, file: file, line: line)
        XCTAssertEqual(session.draft, "", file: file, line: line)
        XCTAssertNil(session.lastLoadedAt, file: file, line: line)
        XCTAssertNil(session.lastReceipt, file: file, line: line)
        XCTAssertEqual(session.sentCount, 0, file: file, line: line)
    }
}
