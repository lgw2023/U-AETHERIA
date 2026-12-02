import XCTest
@testable import AetheriaPreview

private actor HeldRoleSelection: CoreRolesTransporting {
    let role: CoreRole
    let page: CoreConversationsPage
    var pending: CheckedContinuation<CoreRoleSelection, Never>?
    init(role: CoreRole, page: CoreConversationsPage) { self.role = role; self.page = page }
    func roles(source: CorePreviewScope, cursor: CoreRolesCursor?) -> CoreRolesPage { .init(items: [role], next: nil) }
    func conversations(source: CorePreviewScope, role: CoreRole, cursor: CoreConversationsCursor?) -> CoreConversationsPage { page }
    func select(source: CorePreviewScope, role: CoreRole, item: CoreConversationItem) async -> CoreRoleSelection {
        await withCheckedContinuation { pending = $0 }
    }
    var waiting: Bool { pending != nil }
    func release(_ selection: CoreRoleSelection) {
        pending?.resume(returning: selection)
        pending = nil
    }
}

@MainActor
final class CoreRolesTests: XCTestCase {
    let source = ConversationsFixtureValues.scope
    func roleRow(_ id: String) -> [String: Any] {
        ["owner_id": source.ownerID, "character_id": id, "display_name": "Twin", "state": "active",
         "permission_version": 4, "profile_version": 6]
    }

    func testHandshakeChecksSourceAndNestedTargetIdentitiesAndVersions() throws {
        let character = roleRow("second")
        let role = try CoreRole(character, owner: source.ownerID)
        let item = try XCTUnwrap(ConversationsFixtureValues.page().page.items.first)
        var row = try XCTUnwrap(JSONSerialization.jsonObject(with: JSONEncoder().encode(item)) as? [String: Any])
        row.removeValue(forKey: "created_at")
        let selection: [String: Any] = ["owner_id": source.ownerID, "character_id": role.id, "conversation_id": item.id,
                                        "character": character, "conversation": row]
        func decode(_ selected: [String: Any], anchored: CorePreviewScope) throws -> CoreRoleSelection {
            let root = HistoryFixtureValues.envelope(selected, field: "selection", scope: anchored)
            return try CoreRolesTransport.selection(JSONSerialization.data(withJSONObject: root), source: source, role: role, item: item)
        }
        let valid = try decode(selection, anchored: source)
        XCTAssertNotEqual(valid.scope, valid.source)
        XCTAssertThrowsError(try decode(selection, anchored: valid.scope))
        for key in ["owner_id", "character_id", "conversation_id"] {
            var changed = selection
            changed[key] = "foreign"
            XCTAssertThrowsError(try decode(changed, anchored: source), key)
        }
        for key in ["owner_id", "character_id", "permission_version", "profile_version", "state", "display_name"] {
            var changed = character
            changed[key] = key.hasSuffix("version") ? 8 as Any : "foreign"
            var selected = selection
            selected["character"] = changed
            XCTAssertThrowsError(try decode(selected, anchored: source), key)
        }
        for key in ["conversation_id", "version", "metadata_revision", "number", "title", "state"] {
            var changed = row
            changed[key] = 7
            var selected = selection
            selected["conversation"] = changed
            XCTAssertThrowsError(try decode(selected, anchored: source), key)
        }
    }

    func testParkedRoleDraftCapacityRestoresAtLimitAndRejectsStaleSource() throws {
        let page = try ConversationsFixtureValues.page().page
        let role = try CoreRole(roleRow("other"), owner: source.ownerID)
        let initialRole = try CoreRole(roleRow(source.characterID), owner: source.ownerID)
        var scope = source
        var vault = CoreConversationDrafts()
        for i in 0..<8 {
            let selected = CoreRoleSelection(source: scope, role: role, item: page.items[i])
            let next = try vault.preparingSelection(selected, from: scope, currentDraft: "draft-\(i)")
            vault = next.vault
            scope = selected.scope
        }
        XCTAssertEqual(vault.parkedCount, 8)
        let full = vault
        let ninth = CoreRoleSelection(source: scope, role: initialRole, item: page.items[9])
        XCTAssertThrowsError(try vault.preparingSelection(ninth, from: scope, currentDraft: "keep")) {
            XCTAssertEqual($0 as? CoreConversationDraftError, .capacity)
        }
        XCTAssertThrowsError(try vault.preparingSelection(ninth, from: source, currentDraft: "keep"))
        let back = CoreRoleSelection(source: scope, role: role, item: page.items[0])
        let limit = String(repeating: "🦜", count: 4_000)
        XCTAssertThrowsError(try vault.preparingSelection(back, from: scope, currentDraft: limit + "x"))
        XCTAssertEqual(vault, full)
        XCTAssertEqual(try vault.preparingSelection(back, from: scope, currentDraft: limit).draft, "draft-1")
        XCTAssertThrowsError(try vault.preparingSwitch(from: source, currentDraft: "", to: scope))
    }

    func testLateSuccessfulSelectionCannotApplyAfterLossAndRebindToSameSource() async throws {
        let page = try ConversationsFixtureValues.page().page
        let role = try CoreRole(roleRow("other"), owner: source.ownerID)
        let server = HeldRoleSelection(role: role, page: page)
        let client = CoreRolesClient(transport: server) { _ in }
        client.bind(source)
        client.roles()
        try await wait { client.state.directory != nil }
        client.browse(role)
        try await wait { client.state.conversations != nil }
        var applied = false
        client.select(page.items[0]) { _ in applied = true }
        try await wait { await server.waiting }
        client.bind(nil)
        client.bind(source)
        await server.release(.init(source: source, role: role, item: page.items[0]))
        for _ in 0..<20 { await Task.yield() }
        XCTAssertFalse(applied)
        XCTAssertFalse(client.state.selecting)
        XCTAssertNil(client.state.directory)
        XCTAssertNil(client.state.conversations)
    }

    private func wait(_ condition: () async -> Bool) async throws {
        for _ in 0..<500 {
            if await condition() { return }
            try await Task.sleep(nanoseconds: 1_000_000)
        }
        XCTFail("Role request did not reach expected phase")
    }
}
