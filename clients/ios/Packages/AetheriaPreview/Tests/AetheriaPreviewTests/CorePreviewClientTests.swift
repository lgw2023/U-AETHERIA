import Foundation
import XCTest
@testable import AetheriaPreview

private let testScope = CorePreviewScope(
    bridgeID: String(repeating: "1", count: 32), coreGeneration: "generation-1",
    ownerID: "owner", characterID: "character", conversationID: "conversation"
)

private struct Reply: Sendable {
    var state: String
    var prefix: String? = nil
    var cursor: Int = 4
    var response: String? = nil
    var accepted: Bool? = nil
    var effect: String? = nil
    var scope: CorePreviewScope? = nil
    var operation: String? = nil
    var turn: String = "turn-one"

    func envelope(_ identity: String, scope currentScope: CorePreviewScope) -> CorePreviewEnvelope {
        .init(scope: scope ?? currentScope,
              operation: .init(id: operation ?? identity, turnID: turn, turnState: state,
                               response: response, effectState: effect),
              prefix: prefix.map { .init(text: $0, cursor: cursor) }, accepted: accepted)
    }
}

/// Deliberately can finish a cancelled call late, so lease checks are exercised
/// independently of whether a particular URLSession cooperates with cancellation.
private actor ScriptedCore: CorePreviewTransporting {
    var authority = testScope
    var submitReply = Reply(state: "running", prefix: "mock")
    var snapshotReplies = [Reply(state: "running", prefix: "mock")]
    var cancelReply = Reply(state: "cancelling", prefix: "mock", accepted: true)
    var loseSubmitResponse = false
    var deferSubmit = false
    var deferSnapshot = false
    private var pendingSubmit: (String, CorePreviewScope, CheckedContinuation<CorePreviewEnvelope, Never>)?
    private var pendingSnapshot: (String, CorePreviewScope, CheckedContinuation<CorePreviewEnvelope, Never>)?
    private(set) var submits: [(String, String)] = []
    private(set) var snapshots: [String] = []
    private(set) var cancellations: [String] = []

    func session() async throws -> CorePreviewEnvelope { .init(scope: authority, displayName: "Synthetic Core") }
    func submit(scope: CorePreviewScope, operationID: String, text: String) async throws -> CorePreviewEnvelope {
        submits.append((operationID, text))
        if loseSubmitResponse { throw CorePreviewError.transport }
        if deferSubmit {
            return await withCheckedContinuation { pendingSubmit = (operationID, scope, $0) }
        }
        return submitReply.envelope(operationID, scope: authority)
    }
    func snapshot(scope: CorePreviewScope, operationID: String) async throws -> CorePreviewEnvelope {
        snapshots.append(operationID)
        if deferSnapshot {
            deferSnapshot = false
            return await withCheckedContinuation { pendingSnapshot = (operationID, scope, $0) }
        }
        let reply = snapshotReplies[0]
        if snapshotReplies.count > 1 { snapshotReplies.removeFirst() }
        return reply.envelope(operationID, scope: authority)
    }
    func cancel(scope: CorePreviewScope, operationID: String) async throws -> CorePreviewEnvelope {
        cancellations.append(operationID)
        return cancelReply.envelope(operationID, scope: authority)
    }
    func setSubmit(_ value: Reply, lost: Bool = false, deferred: Bool = false) {
        submitReply = value; loseSubmitResponse = lost; deferSubmit = deferred
    }
    func setSnapshots(_ values: [Reply], deferred: Bool = false) { snapshotReplies = values; deferSnapshot = deferred }
    func setCancel(_ value: Reply) { cancelReply = value }
    func setScope(_ value: CorePreviewScope) { authority = value }
    func releaseSubmit(_ value: Reply) {
        guard let pending = pendingSubmit else { return }
        pendingSubmit = nil
        pending.2.resume(returning: value.envelope(pending.0, scope: pending.1))
    }
    func releaseSnapshot(_ value: Reply) {
        guard let pending = pendingSnapshot else { return }
        pendingSnapshot = nil
        pending.2.resume(returning: value.envelope(pending.0, scope: pending.1))
    }
    var hasPendingSubmit: Bool { pendingSubmit != nil }
    var hasPendingSnapshot: Bool { pendingSnapshot != nil }
}

@MainActor
final class CorePreviewClientTests: XCTestCase {
    private func make(_ transport: ScriptedCore, polls: Int = 400) throws -> CorePreviewClient {
        let configuration = try CorePreviewConfiguration(baseURL: URL(string: "http://127.0.0.1:43127")!,
                                                          token: String(repeating: "t", count: 43), bridgeID: testScope.bridgeID)
        return CorePreviewClient(configuration: configuration, transport: transport,
                                 pollIntervalNanoseconds: 1_000_000, maximumPolls: polls)
    }

    private func wait(_ condition: () -> Bool, file: StaticString = #filePath, line: UInt = #line) async throws {
        for _ in 0..<1_000 {
            if condition() { return }
            try await Task.sleep(nanoseconds: 1_000_000)
        }
        XCTFail("State condition did not become true", file: file, line: line)
    }

    private func connect(_ client: CorePreviewClient) async throws {
        client.connect()
        try await wait { client.state.connection == .online }
    }

    func testOneExplicitSendPreservesOriginalTextAndCommitsOnlyAuthorityResponse() async throws {
        let server = ScriptedCore()
        await server.setSnapshots([Reply(state: "completed", response: "authoritative reply")])
        let client = try make(server)
        defer { client.retire() }
        try await connect(client)
        XCTAssertTrue(client.send(text: "  original 原文\n"))
        let operation = try XCTUnwrap(client.state.operationID)
        XCTAssertFalse(client.send(text: "not automatically queued"))
        try await wait { client.state.phase == .completed }
        XCTAssertEqual(client.state.submittedText, "  original 原文\n")
        XCTAssertEqual(client.state.committedText, "authoritative reply")
        XCTAssertEqual(client.state.partialText, "")
        XCTAssertEqual(client.state.submissionCount, 1)
        XCTAssertEqual(client.state.operationID, operation)
        let submissions = await server.submits
        XCTAssertEqual(submissions.count, 1)
        XCTAssertEqual(submissions[0].0, operation)
        XCTAssertEqual(submissions[0].1, "  original 原文\n")
    }

    func testInputLimitMatchesCoreUnicodeCodePointsAndDoesNotConsumeIdentity() async throws {
        let server = ScriptedCore()
        let client = try make(server)
        defer { client.retire() }
        try await connect(client)
        XCTAssertFalse(client.send(text: " \n"))
        XCTAssertFalse(client.send(text: String(repeating: "e\u{301}", count: 2_001)))
        XCTAssertEqual(client.state.submissionCount, 0)
        XCTAssertNil(client.state.operationID)
        XCTAssertTrue(client.send(text: String(repeating: "e\u{301}", count: 2_000)))
    }

    func testLostSubmitResponseRecoversSameOperationWithoutSecondSubmit() async throws {
        let server = ScriptedCore()
        await server.setSubmit(Reply(state: "running"), lost: true)
        await server.setSnapshots([Reply(state: "completed", response: "persisted despite lost receipt")])
        let client = try make(server)
        defer { client.retire() }
        try await connect(client)
        XCTAssertTrue(client.send(text: "send exactly once"))
        let operation = client.state.operationID
        try await wait { client.state.phase == .unknown }
        XCTAssertEqual(client.state.error, "transport")
        XCTAssertFalse(client.state.canSend)
        XCTAssertTrue(client.state.canReconcile)
        client.reconcile()
        try await wait { client.state.phase == .completed }
        XCTAssertEqual(client.state.operationID, operation)
        XCTAssertEqual(client.state.submissionCount, 1)
        let submits = await server.submits
        let reads = await server.snapshots
        XCTAssertEqual(submits.count, 1)
        XCTAssertEqual(reads, [try XCTUnwrap(operation)])
    }

    func testRepeatedReconciliationDoesNotAddAnotherSubmissionOrReply() async throws {
        let server = ScriptedCore()
        await server.setSubmit(Reply(state: "completed", response: "stored"))
        await server.setSnapshots([Reply(state: "completed", response: "stored")])
        let client = try make(server)
        defer { client.retire() }
        try await connect(client)
        XCTAssertTrue(client.send(text: "one"))
        try await wait { client.state.phase == .completed }
        let operation = client.state.operationID
        let firstLease = client.state.lastAppliedLease
        XCTAssertTrue(client.state.canReconcile)
        client.reconcile()
        try await wait { client.state.lastAppliedLease > firstLease && client.state.phase == .completed }
        XCTAssertEqual(client.state.committedText, "stored")
        XCTAssertEqual(client.state.operationID, operation)
        XCTAssertEqual(client.state.submissionCount, 1)
        let submissions = await server.submits
        XCTAssertEqual(submissions.count, 1)
    }

    func testCancellationAcceptanceIsNotTurnTerminationOrToolRollback() async throws {
        let server = ScriptedCore()
        await server.setCancel(Reply(state: "running", prefix: "mock", accepted: true, effect: "succeeded"))
        await server.setSnapshots([Reply(state: "running", prefix: "mock", effect: "succeeded")])
        let client = try make(server)
        defer { client.retire() }
        try await connect(client)
        XCTAssertTrue(client.send(text: "hold"))
        try await wait { client.state.phase == .streaming }
        client.cancel()
        try await wait { client.state.cancellationAccepted == true }
        XCTAssertEqual(client.state.phase, .cancelRequested)
        XCTAssertEqual(client.state.effectState, "succeeded")
        XCTAssertFalse(client.state.canCancel)
        XCTAssertNil(client.state.committedText)
        await server.setSnapshots([Reply(state: "cancelled", effect: "succeeded")])
        try await wait { client.state.phase == .interrupted }
        XCTAssertEqual(client.state.effectState, "succeeded")
        XCTAssertEqual(client.state.partialText, "")
        XCTAssertNil(client.state.committedText)
    }

    func testRejectedCancelDoesNotPretendToHaveInterruptedCompletedTurn() async throws {
        let server = ScriptedCore()
        await server.setCancel(Reply(state: "completed", response: "won race", accepted: false))
        let client = try make(server)
        defer { client.retire() }
        try await connect(client)
        XCTAssertTrue(client.send(text: "hold"))
        try await wait { client.state.phase == .streaming }
        client.cancel()
        try await wait { client.state.phase == .completed }
        XCTAssertEqual(client.state.cancellationAccepted, false)
        XCTAssertEqual(client.state.committedText, "won race")
    }

    func testBackgroundRecoveryAppliesANewLeaseAndPreservesOriginalOperation() async throws {
        let server = ScriptedCore()
        let client = try make(server)
        defer { client.retire() }
        try await connect(client)
        XCTAssertTrue(client.send(text: "hold"))
        try await wait { client.state.phase == .streaming }
        let operation = client.state.operationID
        let turn = client.state.turnID
        let applied = client.state.lastAppliedLease
        client.setActive(false)
        XCTAssertFalse(client.state.canSend)
        XCTAssertEqual(client.state.phase, .unknown)
        await server.setSnapshots([Reply(state: "completed", response: "completed while inactive")])
        client.setActive(true)
        try await wait { client.state.phase == .completed && client.state.lastAppliedLease > applied }
        XCTAssertEqual(client.state.operationID, operation)
        XCTAssertEqual(client.state.turnID, turn)
        XCTAssertEqual(client.state.submissionCount, 1)
        let submissions = await server.submits
        XCTAssertEqual(submissions.count, 1)
    }

    func testDisconnectReconnectQueriesOriginalIdentityAndNewGenerationClearsOldPrefix() async throws {
        let server = ScriptedCore()
        let client = try make(server)
        defer { client.retire() }
        try await connect(client)
        XCTAssertTrue(client.send(text: "hold"))
        try await wait { client.state.partialText == "mock" }
        let operation = client.state.operationID
        client.disconnect()
        let nextScope = CorePreviewScope(bridgeID: testScope.bridgeID, coreGeneration: "generation-2",
                                        ownerID: testScope.ownerID, characterID: testScope.characterID,
                                        conversationID: testScope.conversationID)
        await server.setScope(nextScope)
        await server.setSnapshots([Reply(state: "unknown")])
        client.reconnect()
        try await wait { client.state.coreGeneration == "generation-2" && client.state.phase == .unknown }
        XCTAssertEqual(client.state.partialText, "")
        XCTAssertEqual(client.state.operationID, operation)
        XCTAssertEqual(client.state.submissionCount, 1)
        let submissions = await server.submits
        XCTAssertEqual(submissions.count, 1)
    }

    func testReconnectRejectsAChangedAuthorityScope() async throws {
        let server = ScriptedCore()
        let client = try make(server)
        defer { client.retire() }
        try await connect(client)
        client.disconnect()
        await server.setScope(.init(bridgeID: testScope.bridgeID, coreGeneration: "other",
                                    ownerID: testScope.ownerID, characterID: "different-character",
                                    conversationID: "different-conversation"))
        client.reconnect()
        try await wait { client.state.connection == .unavailable }
        XCTAssertEqual(client.state.scope, testScope)
        XCTAssertEqual(client.state.error, "invalid_response")
    }

    func testWrongOperationTurnAndGenerationResponsesAreRejected() async throws {
        for reply in [
            Reply(state: "completed", response: "wrong op", operation: "other"),
            Reply(state: "completed", response: "wrong turn", turn: "other-turn"),
            Reply(state: "completed", response: "wrong generation", scope: .init(
                bridgeID: testScope.bridgeID, coreGeneration: "stale", ownerID: testScope.ownerID,
                characterID: testScope.characterID, conversationID: testScope.conversationID))
        ] {
            let server = ScriptedCore()
            await server.setSnapshots([reply])
            let client = try make(server)
            try await connect(client)
            XCTAssertTrue(client.send(text: "hold"))
            try await wait { client.state.phase == .unknown }
            XCTAssertNil(client.state.committedText)
            XCTAssertEqual(client.state.error, "invalid_response")
            client.retire()
        }
    }

    func testFullPrefixReplacesOnCursorRegressionAndMissingPrefixClearsIt() async throws {
        let server = ScriptedCore()
        let client = try make(server)
        defer { client.retire() }
        try await connect(client)
        XCTAssertTrue(client.send(text: "hold"))
        try await wait { client.state.partialText == "mock" }
        await server.setSnapshots([Reply(state: "running", prefix: "x", cursor: 1)])
        try await wait { client.state.partialText == "x" }
        XCTAssertNotEqual(client.state.partialText, "mockx")
        await server.setSnapshots([Reply(state: "running")])
        try await wait { client.state.partialText.isEmpty }
        XCTAssertNil(client.state.committedText)
    }

    func testUnknownOrIncompleteCompletionBlocksANewSend() async throws {
        for reply in [Reply(state: "future-server-state"), Reply(state: "completed")] {
            let server = ScriptedCore()
            await server.setSubmit(reply)
            let client = try make(server)
            try await connect(client)
            XCTAssertTrue(client.send(text: "one"))
            try await wait { client.state.phase == .unknown }
            XCTAssertFalse(client.send(text: "must not replace unknown"))
            XCTAssertEqual(client.state.submissionCount, 1)
            XCTAssertNil(client.state.committedText)
            client.retire()
        }
    }

    func testLateSubmitAfterRetirementCannotRestoreClearedContent() async throws {
        let server = ScriptedCore()
        await server.setSubmit(Reply(state: "running"), deferred: true)
        let client = try make(server)
        try await connect(client)
        XCTAssertTrue(client.send(text: "old content"))
        for _ in 0..<100 {
            if await server.hasPendingSubmit { break }
            try await Task.sleep(nanoseconds: 1_000_000)
        }
        let pending = await server.hasPendingSubmit
        XCTAssertTrue(pending)
        client.retire()
        await server.releaseSubmit(Reply(state: "completed", response: "must not return"))
        try await Task.sleep(nanoseconds: 5_000_000)
        XCTAssertEqual(client.state, CorePreviewSession())
    }

    func testOlderQueryCannotOverwriteNewerQueryResult() async throws {
        let server = ScriptedCore()
        await server.setSubmit(Reply(state: "running"), lost: true)
        await server.setSnapshots([Reply(state: "completed", response: "new result")], deferred: true)
        let client = try make(server)
        defer { client.retire() }
        try await connect(client)
        XCTAssertTrue(client.send(text: "one"))
        try await wait { client.state.phase == .unknown }
        client.reconcile()
        for _ in 0..<100 {
            if await server.hasPendingSnapshot { break }
            try await Task.sleep(nanoseconds: 1_000_000)
        }
        let pending = await server.hasPendingSnapshot
        XCTAssertTrue(pending)
        client.reconcile()
        try await wait { client.state.phase == .completed }
        let applied = client.state.lastAppliedLease
        await server.releaseSnapshot(Reply(state: "completed", response: "stale result"))
        try await Task.sleep(nanoseconds: 5_000_000)
        XCTAssertEqual(client.state.committedText, "new result")
        XCTAssertEqual(client.state.lastAppliedLease, applied)
    }

    func testPollingIsBoundedAndLeavesOriginalOperationQueryable() async throws {
        let server = ScriptedCore()
        let client = try make(server, polls: 2)
        defer { client.retire() }
        try await connect(client)
        XCTAssertTrue(client.send(text: "hold"))
        try await wait { client.state.error == "poll_limit" }
        XCTAssertEqual(client.state.phase, .unknown)
        XCTAssertTrue(client.state.canReconcile)
        XCTAssertFalse(client.state.canSend)
        let reads = await server.snapshots
        let submissions = await server.submits
        XCTAssertEqual(reads.count, 2)
        XCTAssertEqual(submissions.count, 1)
    }
}
