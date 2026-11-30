import Foundation
import XCTest
@testable import AetheriaPreview

final class DialoguePreviewSessionTests: XCTestCase {
    typealias Session = DialoguePreviewSession

    func testExplicitSubmissionHasStableIdentityPayloadAndAuthorityGeneration() throws {
        var session = Session()
        let token = try XCTUnwrap(session.begin(
            text: "  一次明确提交\n", receiptID: "receipt", characterID: "character",
            conversationID: "conversation", expectedGeneration: 17
        ))
        let request = try XCTUnwrap(session.request)
        XCTAssertEqual(request.text, "一次明确提交")
        XCTAssertEqual(request.receiptID, "receipt")
        XCTAssertEqual(request.characterID, "character")
        XCTAssertEqual(request.conversationID, "conversation")
        XCTAssertEqual(request.expectedGeneration, 17)
        XCTAssertEqual(token.requestID, request.requestID)
        XCTAssertNotEqual(request.requestID, request.idempotencyKey)
        XCTAssertEqual(session.phase, .submitting)
        XCTAssertTrue(session.isBusy)
        XCTAssertFalse(session.canBegin)
        XCTAssertNil(session.begin(text: "不能自动重发", receiptID: "other", characterID: "character"))
        XCTAssertEqual(session.request, request)
    }

    func testInvalidBeginIsAnEntireStateNoOp() {
        let inputs = ["", " \n\t", String(repeating: "界", count: 4_001)]
        for text in inputs {
            var session = Session()
            XCTAssertNil(session.begin(text: text, receiptID: "r", characterID: "c"))
            XCTAssertEqual(session, Session())
        }
        var session = Session()
        XCTAssertNil(session.begin(text: "hello", receiptID: "r", characterID: "c", expectedGeneration: -1))
        XCTAssertNil(session.begin(text: "hello", receiptID: "", characterID: "c"))
        XCTAssertEqual(session, Session())
    }

    func testAcceptedAndQueuedAreOnlyAcceptanceAndDuplicateIsNoOp() throws {
        for status in ["accepted", "queued"] {
            var session = Session()
            let token = try begin(&session)
            XCTAssertTrue(session.receiveAccepted(token: token, requestID: token.requestID, turnID: "turn", status: status))
            XCTAssertEqual(session.phase, .accepted)
            XCTAssertTrue(session.committedMessages.isEmpty)
            XCTAssertTrue(session.partialText.isEmpty)
            let before = session
            XCTAssertFalse(session.receiveAccepted(token: token, requestID: token.requestID, turnID: "turn", status: status))
            XCTAssertEqual(session, before)
        }
    }

    func testWrongRequestIsIgnoredAndInvalidAcceptanceRequiresOriginalQuery() throws {
        var session = Session()
        let token = try begin(&session)
        let original = session
        XCTAssertFalse(session.receiveAccepted(token: token, requestID: "another-request", turnID: "turn"))
        XCTAssertEqual(session, original)
        XCTAssertFalse(session.receiveAccepted(token: token, requestID: token.requestID, turnID: "turn", status: "completed"))
        XCTAssertEqual(session.phase, .reconciling)
        XCTAssertEqual(session.issue, .invalidAcceptance)
        XCTAssertNil(session.callbackToken)
        XCTAssertEqual(session.request, original.request)
        XCTAssertFalse(session.canBegin)
    }

    func testConflictingAcceptedTurnCannotReplaceOriginalIdentity() throws {
        var session = Session()
        let token = try accepted(&session)
        XCTAssertFalse(session.receiveAccepted(token: token, requestID: token.requestID, turnID: "different-turn"))
        XCTAssertEqual(session.turnID, "turn")
        XCTAssertEqual(session.phase, .reconciling)
        XCTAssertEqual(session.issue, .invalidAcceptance)
    }

    func testOrderedUnicodeDeltasAndIdenticalReplayProduceOneProvisionalText() throws {
        var session = Session()
        let token = try accepted(&session)
        XCTAssertTrue(delta(&session, token, sequence: 1, text: "你好"))
        XCTAssertTrue(delta(&session, token, sequence: 2, text: "👨‍👩‍👧‍👦"))
        let before = session
        XCTAssertFalse(delta(&session, token, sequence: 1, text: "你好"))
        XCTAssertEqual(session, before)
        XCTAssertTrue(delta(&session, token, sequence: 3, text: "e\u{301}"))
        XCTAssertEqual(session.partialText, "你好👨‍👩‍👧‍👦e\u{301}")
        XCTAssertEqual(session.phase, .streaming)
        XCTAssertTrue(session.committedMessages.isEmpty)
    }

    func testReplayWithDifferentContentRetiresStreamAndCannotAppendLateText() throws {
        var session = Session()
        let token = try accepted(&session)
        delta(&session, token, sequence: 1, text: "原文")
        XCTAssertFalse(delta(&session, token, sequence: 1, text: "冲突文本"))
        XCTAssertEqual(session.phase, .reconciling)
        XCTAssertEqual(session.issue, .conflictingDelta)
        XCTAssertFalse(delta(&session, token, sequence: 2, text: "迟到"))
        XCTAssertEqual(session.partialText, "原文")
    }

    func testGapAndOutOfOrderNeverGuessOrCacheMissingPieces() throws {
        for invalid in [0, 2, 99] {
            var session = Session()
            let token = try accepted(&session)
            XCTAssertFalse(delta(&session, token, sequence: invalid, text: "错误次序"))
            XCTAssertEqual(session.phase, .reconciling)
            XCTAssertEqual(session.issue, .sequenceGap)
            XCTAssertTrue(session.partialText.isEmpty)
            XCTAssertFalse(delta(&session, token, sequence: 1, text: "也已迟到"))
        }
    }

    func testWrongTurnCannotAffectCurrentStreamAndMessageConflictRequiresQuery() throws {
        var session = Session()
        let token = try accepted(&session)
        let before = session
        XCTAssertFalse(session.receiveDelta(token: token, turnID: "wrong", messageID: "message", sequence: 1, text: "wrong"))
        XCTAssertEqual(session, before)
        delta(&session, token, sequence: 1, text: "第一条")
        XCTAssertFalse(session.receiveDelta(token: token, turnID: "turn", messageID: "other", sequence: 2, text: "另一个身份"))
        XCTAssertEqual(session.issue, .conflictingDelta)
        XCTAssertEqual(session.partialText, "第一条")
    }

    func testCompletionHintWaitsForAuthoritativeReplacementWithoutAppendingDelta() throws {
        var session = Session()
        let token = try accepted(&session)
        delta(&session, token, sequence: 1, text: "临时文本")
        XCTAssertTrue(session.receiveCompletionHint(token: token, turnID: "turn", messageID: "message", finalSequence: 1))
        XCTAssertEqual(session.phase, .reconciling)
        XCTAssertTrue(session.committedMessages.isEmpty)
        XCTAssertEqual(session.partialText, "临时文本")
        XCTAssertFalse(delta(&session, token, sequence: 2, text: "旧流"))
        let query = try XCTUnwrap(session.beginReconciliation())
        let message = Session.CommittedMessage(id: "message", text: "核对后的最终正文")
        XCTAssertTrue(session.receiveSnapshot(token: query, turnID: "turn", status: "completed", messages: [message]))
        XCTAssertEqual(session.phase, .completed)
        XCTAssertEqual(session.committedMessages, [message])
        XCTAssertEqual(session.partialText, "")
        let completed = session
        XCTAssertFalse(session.receiveSnapshot(token: query, turnID: "turn", status: "completed", messages: [message]))
        XCTAssertEqual(session, completed)
    }

    func testCompletionHintWithMissingFinalSequenceCannotClaimCompletion() throws {
        var session = Session()
        let token = try accepted(&session)
        delta(&session, token, sequence: 1, text: "one")
        XCTAssertFalse(session.receiveCompletionHint(token: token, turnID: "turn", messageID: "message", finalSequence: 2))
        XCTAssertEqual(session.phase, .reconciling)
        XCTAssertEqual(session.issue, .invalidCompletion)
        XCTAssertTrue(session.committedMessages.isEmpty)
    }

    func testCancellationRetiresOldStreamButAcceptedOperationIsNotTurnTerminal() throws {
        var session = Session()
        let token = try accepted(&session)
        delta(&session, token, sequence: 1, text: "可见片段")
        let cancel = try XCTUnwrap(session.requestCancellation())
        XCTAssertNotEqual(cancel, token)
        XCTAssertEqual(session.phase, .cancelRequested)
        XCTAssertFalse(session.canCancel)
        XCTAssertFalse(session.canBegin)
        XCTAssertFalse(delta(&session, token, sequence: 2, text: "迟到正文"))
        XCTAssertFalse(session.receiveCompletionHint(token: token, turnID: "turn", messageID: "message", finalSequence: 1))
        XCTAssertTrue(session.receiveCancellationAccepted(token: cancel, operationID: "cancel-op"))
        XCTAssertEqual(session.cancellation?.status, "accepted")
        XCTAssertEqual(session.phase, .cancelRequested)
        XCTAssertEqual(session.partialText, "可见片段")
        let query = try XCTUnwrap(session.beginReconciliation())
        XCTAssertTrue(session.receiveSnapshot(token: query, turnID: "turn", status: "interrupted", messages: [], cancellationStatus: "completed"))
        XCTAssertEqual(session.phase, .interrupted)
        XCTAssertEqual(session.cancellation?.status, "completed")
        XCTAssertTrue(session.partialText.isEmpty)
    }

    func testCompletedCancelOperationDoesNotResolveUnknownTurnOrUnknownTool() throws {
        var session = Session()
        let token = try accepted(&session)
        session.receiveToolStatus(token: token, turnID: "turn", toolCallID: "tool", status: "unknown")
        let cancel = try XCTUnwrap(session.requestCancellation())
        session.receiveCancellationAccepted(token: cancel, operationID: "cancel-op")
        let query = try XCTUnwrap(session.beginReconciliation())
        XCTAssertTrue(session.receiveSnapshot(token: query, turnID: "turn", status: "future-state", messages: [], cancellationStatus: "completed"))
        XCTAssertEqual(session.phase, .unknown)
        XCTAssertEqual(session.cancellation?.status, "completed")
        XCTAssertEqual(session.tools["tool"], "unknown")
        XCTAssertTrue(session.canReconcile)
        XCTAssertFalse(session.canBegin)
    }

    func testImmediateCancelOperationStatusStillRequiresOriginalTurnQuery() throws {
        for status in ["completed", "failed", "unknown", "cancelled"] {
            var session = Session()
            _ = try accepted(&session)
            let cancel = try XCTUnwrap(session.requestCancellation())
            XCTAssertTrue(session.receiveCancellationAccepted(token: cancel, operationID: "cancel-op", status: status))
            XCTAssertEqual(session.cancellation?.status, status)
            XCTAssertEqual(session.phase, .cancelRequested)
            XCTAssertFalse(session.canBegin)
            XCTAssertTrue(session.canReconcile)
        }
    }

    func testCancellingNeverRollsBackAnAlreadyCompletedTool() throws {
        var session = Session()
        let token = try accepted(&session)
        XCTAssertTrue(session.receiveToolStatus(token: token, turnID: "turn", toolCallID: "tool", status: "completed"))
        let cancel = try XCTUnwrap(session.requestCancellation())
        session.receiveCancellationAccepted(token: cancel, operationID: "op")
        let query = try XCTUnwrap(session.beginReconciliation())
        session.receiveSnapshot(token: query, turnID: "turn", status: "cancelled", messages: [], cancellationStatus: "completed", tools: ["tool": "cancelled"])
        XCTAssertEqual(session.phase, .interrupted)
        XCTAssertEqual(session.tools["tool"], "completed")
    }

    func testOfflineAndBackgroundRecoveryRetainSubmissionAndRequireFreshQuery() throws {
        for reason in [Session.Suspension.offline, .background] {
            var session = Session()
            let stream = try accepted(&session)
            delta(&session, stream, sequence: 1, text: "断开前")
            let request = session.request
            XCTAssertTrue(session.suspend(reason))
            XCTAssertFalse(session.canReconcile)
            XCTAssertNil(session.beginReconciliation())
            XCTAssertFalse(delta(&session, stream, sequence: 2, text: "断开后"))
            XCTAssertTrue(session.resume())
            XCTAssertNil(session.callbackToken)
            XCTAssertEqual(session.request, request)
            XCTAssertEqual(session.turnID, "turn")
            let query = try XCTUnwrap(session.beginReconciliation())
            XCTAssertNotEqual(query, stream)
            XCTAssertEqual(query.requestID, stream.requestID)
            XCTAssertFalse(session.canBegin)
            session.receiveSnapshot(token: query, turnID: "turn", status: "completed", messages: [.init(id: "message", text: "已在Mock完成")])
            XCTAssertEqual(session.request, request)
            XCTAssertEqual(session.phase, .completed)
        }
    }

    func testLostAcceptanceKeepsOriginalRequestAndMockAuthorityMayResolveIt() throws {
        var session = Session()
        let pending = try begin(&session)
        let request = session.request
        session.suspend(.offline)
        XCTAssertFalse(session.receiveAccepted(token: pending, requestID: pending.requestID, turnID: "turn"))
        session.resume()
        let query = try XCTUnwrap(session.beginReconciliation())
        session.receiveSnapshot(token: query, turnID: "original-mock-turn", status: "completed", messages: [])
        XCTAssertEqual(session.request, request)
        XCTAssertEqual(session.turnID, "original-mock-turn")
        XCTAssertEqual(session.phase, .completed)
        XCTAssertTrue(session.committedMessages.isEmpty)
    }

    func testNewerQueryLeaseRejectsOutOfOrderSnapshots() throws {
        var session = Session()
        let token = try accepted(&session)
        session.fail(token: token)
        let first = try XCTUnwrap(session.beginReconciliation())
        let second = try XCTUnwrap(session.beginReconciliation())
        XCTAssertFalse(session.receiveSnapshot(token: first, turnID: "turn", status: "completed", messages: [.init(id: "message", text: "旧快照")]))
        XCTAssertTrue(session.receiveSnapshot(token: second, turnID: "turn", status: "interrupted", messages: []))
        XCTAssertEqual(session.phase, .interrupted)
        XCTAssertTrue(session.committedMessages.isEmpty)
    }

    func testUnknownWireStatusStaysQueryableWithoutAutomaticNewSubmission() throws {
        var session = Session()
        let token = try accepted(&session)
        session.fail(token: token)
        let request = session.request
        let query = try XCTUnwrap(session.beginReconciliation())
        XCTAssertTrue(session.receiveSnapshot(token: query, turnID: "turn", status: "some-new-server-state", messages: []))
        XCTAssertEqual(session.phase, .unknown)
        XCTAssertFalse(session.canBegin)
        XCTAssertFalse(session.canCancel)
        XCTAssertTrue(session.canReconcile)
        XCTAssertEqual(session.request, request)
    }

    func testSnapshotWithDuplicateMessageIDsOrWrongTurnDoesNotReplaceState() throws {
        for messages in [[Session.CommittedMessage(id: "duplicate", text: "a"), .init(id: "duplicate", text: "b")], [.init(id: "", text: "empty id")]] {
            var session = Session()
            let token = try accepted(&session)
            session.fail(token: token)
            let query = try XCTUnwrap(session.beginReconciliation())
            XCTAssertFalse(session.receiveSnapshot(token: query, turnID: "turn", status: "completed", messages: messages))
            XCTAssertEqual(session.issue, .invalidSnapshot)
            XCTAssertTrue(session.committedMessages.isEmpty)
        }
        var session = Session()
        let token = try accepted(&session)
        session.fail(token: token)
        let query = try XCTUnwrap(session.beginReconciliation())
        XCTAssertFalse(session.receiveSnapshot(token: query, turnID: "other-turn", status: "completed", messages: []))
        XCTAssertEqual(session.turnID, "turn")
    }

    func testLocalBufferLimitsBoundUnicodeBytesAndDeltaBookkeeping() throws {
        let oversized = [String(repeating: "a", count: Session.partialCharacterLimit + 1),
                         "e" + String(repeating: "\u{301}", count: Session.partialByteLimit / 2 + 1)]
        for text in oversized {
            var session = Session()
            let token = try accepted(&session)
            XCTAssertFalse(delta(&session, token, sequence: 1, text: text))
            XCTAssertEqual(session.issue, .bufferLimit)
            XCTAssertTrue(session.partialText.isEmpty)
        }
        var session = Session()
        let token = try accepted(&session)
        for index in 1...Session.deltaLimit {
            XCTAssertTrue(delta(&session, token, sequence: index, text: ""))
        }
        XCTAssertFalse(delta(&session, token, sequence: Session.deltaLimit + 1, text: ""))
        XCTAssertEqual(session.issue, .bufferLimit)
    }

    func testSnapshotPayloadLimitAndToolCollectionAreBounded() throws {
        var session = Session()
        let token = try accepted(&session)
        for index in 1...Session.toolLimit {
            XCTAssertTrue(session.receiveToolStatus(token: token, turnID: "turn", toolCallID: "tool-\(index)", status: "running"))
        }
        XCTAssertFalse(session.receiveToolStatus(token: token, turnID: "turn", toolCallID: "overflow", status: "running"))
        XCTAssertEqual(session.tools.count, Session.toolLimit)
        session.fail(token: token)
        let query = try XCTUnwrap(session.beginReconciliation())
        let huge = Session.CommittedMessage(id: "message", text: String(repeating: "x", count: Session.partialByteLimit + 1))
        XCTAssertFalse(session.receiveSnapshot(token: query, turnID: "turn", status: "completed", messages: [huge]))
        XCTAssertEqual(session.issue, .invalidSnapshot)
        XCTAssertTrue(session.committedMessages.isEmpty)
    }

    func testRetirementClearsContentAndNeverReusesOldCallbackIdentity() throws {
        var session = Session()
        let old = try accepted(&session)
        delta(&session, old, sequence: 1, text: "之前的文本")
        session.receiveToolStatus(token: old, turnID: "turn", toolCallID: "tool", status: "running")
        XCTAssertTrue(session.retire())
        XCTAssertFalse(session.retire())
        XCTAssertEqual(session.phase, .idle)
        XCTAssertNil(session.request)
        XCTAssertTrue(session.partialText.isEmpty)
        XCTAssertTrue(session.tools.isEmpty)
        let new = try accepted(&session)
        XCTAssertGreaterThan(new.lease, old.lease)
        XCTAssertNotEqual(new.requestID, old.requestID)
        XCTAssertFalse(delta(&session, old, sequence: 1, text: "跨重置迟到"))
        XCTAssertTrue(delta(&session, new, sequence: 1, text: "新的"))
        XCTAssertEqual(session.partialText, "新的")
    }

    func testTransportFailureIsUnknownWhileAuthoritativeFailurePermitsNextSend() throws {
        var session = Session()
        let token = try accepted(&session)
        XCTAssertTrue(session.fail(token: token))
        XCTAssertEqual(session.phase, .unknown)
        XCTAssertEqual(session.issue, .transport)
        XCTAssertFalse(session.canBegin)
        XCTAssertFalse(session.fail(token: token))
        let query = try XCTUnwrap(session.beginReconciliation())
        session.receiveSnapshot(token: query, turnID: "turn", status: "failed", messages: [])
        XCTAssertEqual(session.phase, .failed)
        XCTAssertTrue(session.canBegin)
        XCTAssertFalse(session.isBusy)
        let next = try begin(&session)
        XCTAssertNotEqual(next.requestID, token.requestID)
        XCTAssertNil(session.turnID)
        XCTAssertNil(session.cancellation)
        XCTAssertTrue(session.committedMessages.isEmpty)
    }

    private func begin(_ session: inout Session) throws -> Session.CallbackToken {
        try XCTUnwrap(session.begin(text: "用户输入", receiptID: "receipt", characterID: "character"))
    }

    private func accepted(_ session: inout Session) throws -> Session.CallbackToken {
        let token = try begin(&session)
        XCTAssertTrue(session.receiveAccepted(token: token, requestID: token.requestID, turnID: "turn"))
        return token
    }

    @discardableResult
    private func delta(_ session: inout Session, _ token: Session.CallbackToken, sequence: Int, text: String) -> Bool {
        session.receiveDelta(token: token, turnID: "turn", messageID: "message", sequence: sequence, text: text)
    }
}
