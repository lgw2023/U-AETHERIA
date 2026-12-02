import Foundation
import XCTest
@testable import AetheriaPreview

private let scope = CorePreviewScope(bridgeID: "bridge-123456789", coreGeneration: "gen-one",
                                     ownerID: "owner", characterID: "character", conversationID: "chat-a")

private func identity(_ value: CorePreviewScope) -> [String: Any] {
    ["owner_id": value.ownerID, "character_id": value.characterID, "conversation_id": value.conversationID]
}

private func envelope(_ extra: [String: Any], scope value: CorePreviewScope = scope) throws -> Data {
    var row = identity(value)
    row["bridge_id"] = value.bridgeID
    row["core_generation"] = value.coreGeneration
    row["protocol"] = 1
    return try JSONSerialization.data(withJSONObject: row.merging(extra) { _, new in new })
}

private func previewRow(_ value: CorePreviewScope = scope) -> [String: Any] {
    identity(value).merging(["character_name": "伴侣", "title": NSNull(), "number": 1, "pending": ["running": 2],
        "expected_permission_version": 1, "expected_version": 3, "expected_context_generation": 1,
        "expected_user_seq": 0]) { _, new in new }
}

private func validPreview(_ value: CorePreviewScope = scope) throws -> CoreResetPreview {
    try CoreResetWire.preview(envelope(["preview": previewRow(value)], scope: value), scope: value)
}

private func resultRows(_ value: CorePreviewScope) -> (receipt: [String: Any], current: [String: Any]) {
    let receipt: [String: Any] = ["conversation_id": value.conversationID, "version": 3, "metadata_revision": 2,
        "state": "active", "changed": true, "context_generation": 2, "context_boundary": 0]
    let current = identity(value).merging(["number": 1, "title": "later", "state": "archived",
        "character_state": "active", "version": 4, "metadata_revision": 2, "context_generation": 3,
        "context_boundary": 8]) { _, new in new }
    return (receipt, current)
}

final class CoreContextResetWireTests: XCTestCase {
    func testPreviewRequiresExactScopeAndTypes() throws {
        let expected = try validPreview()
        XCTAssertEqual(expected.pending, ["running": 2])
        XCTAssertEqual(expected.versions.userSequence, 0)
        XCTAssertEqual(expected.versions.conversation, 3)
        let invalid: [[String: Any]] = [
            ["conversation_id": "chat-b"], ["owner_id": "foreign"], ["character_name": ""],
            ["title": " x "], ["number": true], ["expected_version": 1.5], ["expected_user_seq": -1],
            ["expected_context_generation": 0], ["pending": ["unknown": 0]], ["pending": ["queued": true]],
            ["pending": ["completed": 1]], ["pending": ["unknown": Int.max, "queued": 1]], ["extra": 1]
        ]
        for patch in invalid {
            let row = previewRow().merging(patch) { _, new in new }
            XCTAssertThrowsError(try CoreResetWire.preview(envelope(["preview": row]), scope: scope), "\(patch)")
        }
        XCTAssertThrowsError(try CoreResetWire.preview(envelope(["preview": previewRow(), "core_generation": "retired"]),
                                                      scope: scope))
    }

    func testReceiptAndCurrentCheckKeyBoundaryGenerationAndArchiveIndependently() throws {
        let command = try CoreResetCommand(preview: validPreview(), requestKey: "fixed-key")
        let (receipt, current) = resultRows(scope)
        func decode(_ key: String, _ receipt: [String: Any], _ current: [String: Any]) throws -> CoreResetResult {
            try CoreResetWire.result(envelope(["request_key": key, "receipt": receipt, "current": current]),
                                     scope: scope, command: command)
        }
        let result = try decode("fixed-key", receipt, current)
        XCTAssertEqual(result.receipt.contextGeneration, 2)
        XCTAssertEqual(result.receipt.contextBoundary, 0)
        XCTAssertEqual(result.current.contextGeneration, 3)
        XCTAssertEqual(result.current.contextBoundary, 8)
        XCTAssertFalse(result.current.isActive)
        XCTAssertThrowsError(try decode("other-key", receipt, current))
        for bad: [String: Any] in [["context_generation": 1], ["context_boundary": 1],
                                   ["changed": 1], ["changed": false], ["version": 4]] {
            XCTAssertThrowsError(try decode("fixed-key", receipt.merging(bad) { _, new in new }, current))
        }
        for bad: [String: Any] in [["context_generation": 1], ["context_generation": 2],
                                   ["character_id": "another-role"], ["version": 3]] {
            XCTAssertThrowsError(try decode("fixed-key", receipt, current.merging(bad) { _, new in new }))
        }
    }
}

private actor DelayedResetTransport: CoreContextResetTransporting {
    struct Sent: Equatable {
        var scope: CorePreviewScope
        var command: CoreResetCommand
    }
    private(set) var sent: [Sent] = []
    private var writes: [CheckedContinuation<CoreResetResult, Error>] = []

    func preview(scope: CorePreviewScope) async throws -> CoreResetPreview {
        try validPreview(scope)
    }

    func execute(scope: CorePreviewScope, command: CoreResetCommand) async throws -> CoreResetResult {
        sent.append(.init(scope: scope, command: command))
        return try await withCheckedThrowingContinuation { writes.append($0) }
    }

    func release(_ error: CorePreviewError? = nil) throws {
        let callback = writes.removeFirst()
        if let error { callback.resume(throwing: error); return }
        let request = sent[sent.count - writes.count - 1]
        let rows = resultRows(request.scope)
        let body = try envelope(["request_key": request.command.requestKey, "receipt": rows.receipt, "current": rows.current],
                                scope: request.scope)
        callback.resume(returning: try CoreResetWire.result(body, scope: request.scope, command: request.command))
    }
}

@MainActor
final class CoreContextResetStateTests: XCTestCase {
    private func makeClient(_ server: DelayedResetTransport) throws -> CoreContextResetClient {
        let config = try CorePreviewConfiguration(baseURL: XCTUnwrap(URL(string: "http://127.0.0.1:8765")),
                                                  token: String(repeating: "a", count: 32), bridgeID: scope.bridgeID)
        let client = CoreContextResetClient(configuration: config, transport: server)
        client.bind(scope: scope, active: true, online: true)
        return client
    }

    func testCancelDoesNotWriteAndConfirmedConflictRequiresFreshPreview() async throws {
        let server = DelayedResetTransport()
        let client = try makeClient(server)
        XCTAssertTrue(client.preview())
        try await wait { client.state.preview != nil }
        client.dismissPreview()
        XCTAssertNil(client.state.preview)
        XCTAssertFalse(client.confirm())
        let initial = await server.sent
        XCTAssertEqual(initial, [])
        XCTAssertTrue(client.preview())
        try await wait { client.state.preview != nil }
        XCTAssertTrue(client.confirm())
        try await wait { await server.sent.count == 1 }
        let original = try XCTUnwrap(client.state.pending)
        client.dismissPreview()
        XCTAssertEqual(client.state.pending, original)
        try await server.release(.server(status: 409, code: "version_conflict"))
        try await wait { client.state.error == "version_conflict" }
        XCTAssertNil(client.state.pending)
        XCTAssertFalse(client.confirm())
        XCTAssertFalse(client.recover())
        XCTAssertTrue(client.preview())
        try await wait { client.state.preview != nil }
        XCTAssertTrue(client.confirm())
        try await wait { await server.sent.count == 2 }
        XCTAssertNotEqual(client.state.pending?.requestKey, original.requestKey)
        try await server.release()
        try await wait { client.state.result != nil }
    }

    func testLateWriteReplyIsRetiredAndExplicitRecoveryChangesOnlyProcessGeneration() async throws {
        let server = DelayedResetTransport()
        let client = try makeClient(server)
        XCTAssertTrue(client.preview())
        try await wait { client.state.preview != nil }
        XCTAssertTrue(client.confirm())
        try await wait { await server.sent.count == 1 }
        let original = try XCTUnwrap(client.state.pending)
        let wrong = CorePreviewScope(bridgeID: scope.bridgeID, coreGeneration: "gen-two",
                                     ownerID: "foreign", characterID: scope.characterID, conversationID: scope.conversationID)
        client.bind(scope: scope, active: false, online: true)
        client.bind(scope: wrong, active: true, online: true)
        XCTAssertFalse(client.recover())
        try await server.release() // Transport deliberately ignores cancellation.
        let next = CorePreviewScope(bridgeID: scope.bridgeID, coreGeneration: "gen-two",
                                    ownerID: scope.ownerID, characterID: scope.characterID, conversationID: scope.conversationID)
        client.bind(scope: next, active: true, online: true)
        XCTAssertNil(client.state.result)
        XCTAssertEqual(client.state.error, "reset_unknown")
        XCTAssertEqual(client.state.pending, original)
        XCTAssertTrue(client.recover())
        try await wait { await server.sent.count == 2 }
        let observed = await server.sent
        XCTAssertEqual(observed, [.init(scope: scope, command: original), .init(scope: next, command: original)])
        try await server.release()
        try await wait { client.state.result != nil }
        XCTAssertTrue(client.state.isArchived)
        XCTAssertNil(client.state.pending)
        XCTAssertEqual(client.state.result?.receipt.contextGeneration, 2)
        XCTAssertEqual(client.state.result?.current.contextGeneration, 3)
    }

    private func wait(_ condition: () async -> Bool) async throws {
        for _ in 0..<1000 {
            if await condition() { return }
            try await Task.sleep(nanoseconds: 1_000_000)
        }
        XCTFail("Reset state did not reach expected condition")
    }
}
