import XCTest
import Foundation
@testable import AetheriaPreview

final class CoreConversationManagementTests: XCTestCase {
    private let scope = CorePreviewScope(bridgeID: "bridge-123456789", coreGeneration: "gen-one",
                                         ownerID: "owner", characterID: "character", conversationID: "chat-a")

    private func item(id: String = "chat-b", state: String = "active", version: Int = 1,
                      revision: Int = 1, title: String? = nil) -> [String: Any] {
        ["conversation_id": id, "number": 2, "created_at": 1000,
         "state": state, "version": version, "metadata_revision": revision,
         "title": title as Any? ?? NSNull()]
    }

    private func envelope(_ extra: [String: Any]) throws -> Data {
        let common: [String: Any] = ["protocol": 1, "bridge_id": scope.bridgeID,
            "core_generation": scope.coreGeneration, "owner_id": scope.ownerID,
            "character_id": scope.characterID, "conversation_id": scope.conversationID]
        return try JSONSerialization.data(withJSONObject: common.merging(extra) { _, rhs in rhs })
    }

    func testTitleMatchesCoreScalarAndWhitespaceSemantics() {
        XCTAssertNil(CoreManagementCommand.canonicalTitle(" \t\u{3000}\n"))
        XCTAssertEqual(CoreManagementCommand.canonicalTitle("  e\u{301} "), "e\u{301}")
        XCTAssertTrue(CoreManagementCommand.validTitle(String(repeating: "🌱", count: 80)))
        XCTAssertFalse(CoreManagementCommand.validTitle(String(repeating: "🌱", count: 81)))
        XCTAssertFalse(CoreManagementCommand.validTitle("bad\nline"))
        XCTAssertFalse(CoreManagementCommand.validTitle("x\u{2028}y"))
    }

    func testCurrentBindingCannotBeArchived() throws {
        let current = try CoreConversationItem(object: item(id: "chat-a"))
        XCTAssertThrowsError(try CoreManagementCommand(scope: scope, action: .archive,
                                                        target: current, permissionVersion: 1))
    }

    func testReplayAllowsGenerationChangeButNotAuthorityChange() throws {
        let target = try CoreConversationItem(object: item())
        let command = try CoreManagementCommand(scope: scope, action: .rename, target: target,
                                                permissionVersion: 3, title: " e\u{301} ", requestKey: "fixed-key")
        let next = CorePreviewScope(bridgeID: scope.bridgeID, coreGeneration: "gen-two",
                                    ownerID: scope.ownerID, characterID: scope.characterID, conversationID: scope.conversationID)
        XCTAssertTrue(command.canReplay(in: next))
        let other = CorePreviewScope(bridgeID: scope.bridgeID, coreGeneration: "gen-two",
                                     ownerID: scope.ownerID, characterID: scope.characterID, conversationID: "chat-b")
        XCTAssertFalse(command.canReplay(in: other))
        XCTAssertEqual(command.payload()["request_key"] as? String, "fixed-key")
        XCTAssertEqual(command.payload()["expected_metadata_revision"] as? Int, 1)
        XCTAssertEqual(Data((command.payload()["title"] as! String).utf8), Data(" e\u{301} ".utf8))
    }

    func testArchivedDirectoryIsExplicitAndOldActiveParserRemainsStrict() throws {
        let parent: [String: Any] = ["display_name": "Synthetic", "state": "active", "permission_version": 1]
        let page: [String: Any] = ["parent": parent, "items": [item(state: "archived")], "next_cursor": NSNull()]
        let data = try envelope(["conversations": page])
        XCTAssertEqual(try CoreManagementWire.page(data, scope: scope, filterState: "archived", cursor: nil).page.items.first?.state,
                       "archived")
        XCTAssertThrowsError(try CoreConversationsWire.decodePage(data, scope: scope, cursor: nil))
    }

    func testHistoricalReceiptDoesNotOverwriteLaterCurrentProjection() throws {
        let target = try CoreConversationItem(object: item())
        let command = try CoreManagementCommand(scope: scope, action: .rename, target: target,
                                                permissionVersion: 1, title: "old", requestKey: "fixed-key")
        let receipt: [String: Any] = ["conversation_id": "chat-b", "state": "active", "version": 1,
                                      "metadata_revision": 2, "changed": true]
        let result = try CoreManagementWire.result(envelope(["request_key": "fixed-key", "action": "rename",
            "receipt": receipt, "current": item(version: 3, revision: 4, title: "later")]), scope: scope, command: command)
        XCTAssertEqual(result.metadataRevision, 2)
        XCTAssertEqual(result.current.metadataRevision, 4)
        XCTAssertEqual(result.current.title, "later")
    }

    func testRejectsWrongKeyTargetBooleanAndSameRevisionWrongTitle() throws {
        let target = try CoreConversationItem(object: item())
        let command = try CoreManagementCommand(scope: scope, action: .rename, target: target,
                                                permissionVersion: 1, title: "new", requestKey: "fixed-key")
        let valid: [String: Any] = ["conversation_id": "chat-b", "state": "active", "version": 1,
                                    "metadata_revision": 2, "changed": true]
        for (key, receipt, row) in [
            ("other-key", valid, item(revision: 2, title: "new")),
            ("fixed-key", valid.merging(["conversation_id": "foreign"]) { _, rhs in rhs }, item(revision: 2, title: "new")),
            ("fixed-key", valid.merging(["changed": 1]) { _, rhs in rhs }, item(revision: 2, title: "new")),
            ("fixed-key", valid, item(revision: 2, title: "wrong"))
        ] {
            XCTAssertThrowsError(try CoreManagementWire.result(envelope(["request_key": key, "action": "rename",
                "receipt": receipt, "current": row]), scope: scope, command: command))
        }
    }
}

private actor ManagementLostReplyTransport: CoreConversationManagementTransporting {
    private(set) var commands: [CoreManagementCommand] = []
    private let pageValue: CoreConversationsPage
    private let created: CoreConversationItem

    init(page: CoreConversationsPage, created: CoreConversationItem) {
        pageValue = page
        self.created = created
    }

    func page(scope: CorePreviewScope, filterState: String, cursor: CoreConversationsCursor?) async throws -> CoreConversationsPageEnvelope {
        .init(scope: scope, page: pageValue)
    }
    func target(scope: CorePreviewScope, id: String) async throws -> CoreManagementTarget {
        .init(item: created, permissionVersion: 1)
    }
    func execute(scope: CorePreviewScope, command: CoreManagementCommand) async throws -> CoreManagementResult {
        commands.append(command)
        if commands.count == 1 { throw CorePreviewError.transport }
        return .init(requestKey: command.requestKey, action: command.action,
                     conversationID: created.conversationID, version: 1, metadataRevision: 1,
                     state: "active", changed: true, current: created)
    }
}

@MainActor
final class CoreManagementRecoveryTests: XCTestCase {
    func testLostWriteRetainsOriginalCommandAndRequiresExplicitReconcile() async throws {
        let scope = CorePreviewScope(bridgeID: "bridge-123456789", coreGeneration: "gen-one",
                                     ownerID: "owner", characterID: "character", conversationID: "chat-a")
        let config = try CorePreviewConfiguration(baseURL: XCTUnwrap(URL(string: "http://127.0.0.1:8765")),
                                                  token: String(repeating: "a", count: 32), bridgeID: scope.bridgeID)
        let raw: [String: Any] = ["conversation_id": "chat-b", "number": 2, "created_at": 1000,
                                  "state": "active", "version": 1, "metadata_revision": 1, "title": NSNull()]
        let created = try CoreConversationItem(object: raw)
        let page = try CoreConversationsPage(object: [
            "parent": ["display_name": "Synthetic", "state": "active", "permission_version": 1],
            "items": [], "next_cursor": NSNull()])
        let server = ManagementLostReplyTransport(page: page, created: created)
        let client = CoreConversationManagementClient(configuration: config, transport: server)
        client.bind(scope: scope, active: true, online: true)
        XCTAssertTrue(client.loadFirst(filterState: "active"))
        try await wait { client.state.page != nil && !client.state.isBusy }
        let original = try CoreManagementCommand(scope: scope, action: .create, permissionVersion: 1,
                                                requestKey: "fixed-create")
        XCTAssertTrue(client.submit(original))
        try await wait { client.state.error == "transport" && !client.state.isBusy }
        XCTAssertEqual(client.state.pending, original)
        XCTAssertFalse(client.submit(original))
        let next = CorePreviewScope(bridgeID: scope.bridgeID, coreGeneration: "gen-two",
                                    ownerID: scope.ownerID, characterID: scope.characterID, conversationID: scope.conversationID)
        client.bind(scope: scope, active: false, online: false)
        client.bind(scope: next, active: true, online: true)
        for _ in 0..<20 { await Task.yield() }
        let before = await server.commands
        XCTAssertEqual(before, [original])
        XCTAssertEqual(client.state.pending, original)
        XCTAssertTrue(client.reconcile())
        try await wait { client.state.result != nil && !client.state.isBusy }
        let after = await server.commands
        XCTAssertEqual(after, [original, original])
        XCTAssertNil(client.state.pending)
        XCTAssertEqual(client.state.result?.current, created)
    }

    private func wait(_ condition: () -> Bool) async throws {
        for _ in 0..<1000 {
            if condition() { return }
            try await Task.sleep(nanoseconds: 1_000_000)
        }
        XCTFail("Management state did not reach expected condition")
    }
}
