import Foundation
import XCTest
@testable import AetheriaPreview

final class PreviewStreamingTests: XCTestCase {
    func testStreamingSendAcceptsOnlyUserAndReceiptBeforeFinalSnapshot() throws {
        var preview = connected()
        preview.setDraft("  一条流式消息\n")
        let receipt = try sent(&preview)
        XCTAssertEqual(preview.messages.count, 3)
        XCTAssertEqual(preview.messages.last?.id, receipt.messageID)
        XCTAssertEqual(preview.messages.last?.text, "一条流式消息")
        XCTAssertEqual(preview.messages.last?.role, .user)
        XCTAssertEqual(preview.sentCount, 1)
        XCTAssertEqual(preview.draft, "")
        XCTAssertEqual(preview.lastReceipt, receipt)
    }

    func testFinalReplyProjectionIsOnceAndPreservesNewDraft() throws {
        var preview = connected()
        preview.setDraft("发送")
        let receipt = try sent(&preview)
        preview.setDraft("下一条尚未提交")
        XCTAssertTrue(preview.completeStreamingReply(receiptID: receipt.id, text: "最终正文"))
        XCTAssertEqual(preview.messages.count, 4)
        XCTAssertEqual(preview.messages.last?.id, "mock-companion-1")
        XCTAssertEqual(preview.messages.last?.createdAt, receipt.acceptedAt)
        XCTAssertEqual(preview.draft, "下一条尚未提交")
        let before = preview
        XCTAssertFalse(preview.completeStreamingReply(receiptID: receipt.id, text: "最终正文"))
        XCTAssertFalse(preview.completeStreamingReply(receiptID: receipt.id, text: "迟到替换"))
        XCTAssertEqual(preview, before)
    }

    func testCacheClearAndRevocationRetirePendingReply() throws {
        for revoke in [false, true] {
            var preview = connected()
            preview.setDraft("发送")
            let receipt = try sent(&preview)
            if revoke { preview.revoke() } else { preview.clearCache() }
            XCTAssertFalse(preview.completeStreamingReply(receiptID: receipt.id, text: "迟到"))
            XCTAssertTrue(preview.messages.isEmpty)
            XCTAssertEqual(preview.sentCount, 0)
            XCTAssertNil(preview.lastReceipt)
        }
    }

    func testReconnectKeepsPendingIdentityAndDraftWithoutAnotherSubmission() throws {
        var preview = connected()
        preview.setDraft("原始发送")
        let receipt = try sent(&preview)
        preview.disconnect()
        preview.setDraft("离线编辑 👨‍👩‍👧‍👦")
        XCTAssertFalse(preview.completeStreamingReply(receiptID: receipt.id, text: "离线不得投递"))
        XCTAssertTrue(preview.reconnect())
        XCTAssertEqual(preview.sentCount, 1)
        XCTAssertEqual(preview.lastReceipt, receipt)
        XCTAssertEqual(preview.draft, "离线编辑 👨‍👩‍👧‍👦")
        XCTAssertTrue(preview.completeStreamingReply(receiptID: receipt.id, text: "核对出的原始回复"))
        XCTAssertEqual(preview.sentCount, 1)
        XCTAssertEqual(preview.messages.filter { $0.role == .user && $0.id.hasPrefix("mock-") }.count, 1)
    }

    func testRejectedStreamingAttemptsPreserveEverything() {
        var preview = PreviewSession()
        XCTAssertEqual(preview.beginStreamingDraft(), .notConnected)
        XCTAssertEqual(preview, PreviewSession())
        preview.connectMock()
        let before = preview
        XCTAssertEqual(preview.beginStreamingDraft(), .emptyDraft)
        XCTAssertEqual(preview, before)
        preview.clearCache()
        preview.setDraft("无角色草稿")
        let noCharacter = preview
        XCTAssertEqual(preview.beginStreamingDraft(), .noCharacter)
        XCTAssertEqual(preview, noCharacter)
    }

    func testCompletedSynchronousReplyCannotBeOverwrittenByStreamingProjection() {
        var preview = connected()
        preview.setDraft("原同步回归")
        preview.sendDraft()
        let before = preview
        XCTAssertFalse(preview.completeStreamingReply(receiptID: "mock-receipt-1", text: "覆盖"))
        XCTAssertEqual(preview, before)
    }

    func testManyStreamingRepliesRetainTheExistingBoundedCache() throws {
        var preview = connected()
        for number in 1...100 {
            preview.setDraft("第 \(number) 条")
            let receipt = try sent(&preview)
            XCTAssertTrue(preview.completeStreamingReply(receiptID: receipt.id, text: "回复 \(number)"))
        }
        XCTAssertEqual(preview.messages.count, PreviewSession.messageLimit)
        XCTAssertEqual(preview.messages.last?.id, "mock-companion-100")
        XCTAssertEqual(preview.sentCount, 100)
    }

    func testDialogueLeaseRejectsCrossResetCallbackEvenWhenPreviewReceiptNumberRepeats() throws {
        var preview = connected()
        var dialogue = DialoguePreviewSession()
        preview.setDraft("旧发送")
        let receipt = try sent(&preview)
        let old = try XCTUnwrap(dialogue.begin(text: "旧发送", receiptID: receipt.id, characterID: "character"))
        dialogue.receiveAccepted(token: old, requestID: old.requestID, turnID: "turn")
        dialogue.fail(token: old)
        let oldQuery = try XCTUnwrap(dialogue.beginReconciliation())
        preview.reset()
        dialogue.retire()
        preview.connectMock()
        preview.setDraft("新发送")
        let freshReceipt = try sent(&preview)
        XCTAssertEqual(freshReceipt.id, receipt.id)
        let fresh = try XCTUnwrap(dialogue.begin(text: "新发送", receiptID: freshReceipt.id, characterID: "character"))
        let before = preview
        if dialogue.receiveSnapshot(token: oldQuery, turnID: "turn", status: "completed", messages: [.init(id: "message", text: "旧回复")]) {
            preview.completeStreamingReply(receiptID: receipt.id, text: "旧回复")
        }
        XCTAssertEqual(preview, before)
        XCTAssertNotEqual(fresh.requestID, old.requestID)
    }

    private func connected() -> PreviewSession {
        var preview = PreviewSession()
        preview.connectMock()
        return preview
    }

    private func sent(_ preview: inout PreviewSession) throws -> PreviewReceipt {
        guard case let .sent(receipt) = preview.beginStreamingDraft() else {
            XCTFail("Expected explicit local submission")
            throw NSError(domain: "PreviewStreamingTests", code: 1)
        }
        return receipt
    }
}
