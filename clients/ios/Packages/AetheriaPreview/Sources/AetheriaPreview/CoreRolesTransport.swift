import Foundation
#if canImport(FoundationNetworking)
import FoundationNetworking
#endif

public struct CoreRole: Equatable, Identifiable, Sendable, Encodable {
    public let ownerID: String
    public let id: String
    public let displayName: String
    public let permissionVersion: Int
    public let profileVersion: Int

    enum CodingKeys: String, CodingKey {
        case state, ownerID = "owner_id", id = "character_id", displayName = "display_name"
        case permissionVersion = "permission_version", profileVersion = "profile_version"
    }

    init(_ row: [String: Any], owner: String) throws {
        try CoreHistoryWire.keys(row, ["owner_id", "character_id", "display_name", "state", "permission_version", "profile_version"])
        guard row["owner_id"] as? String == owner, row["state"] as? String == "active",
              let name = row["display_name"] as? String, !name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
              name.utf8.count <= 1024 else { throw CorePreviewError.invalidResponse }
        ownerID = owner
        id = try CoreHistoryWire.identifier(row["character_id"])
        guard CoreManagementCommand.identifier(id) else { throw CorePreviewError.invalidResponse }
        displayName = name
        permissionVersion = try CoreHistoryWire.integer(row["permission_version"], minimum: 1)
        profileVersion = try CoreHistoryWire.integer(row["profile_version"], minimum: 1)
    }

    public func encode(to encoder: Encoder) throws {
        var values = encoder.container(keyedBy: CodingKeys.self)
        try values.encode(id, forKey: .id)
        try values.encode(ownerID, forKey: .ownerID)
        try values.encode(displayName, forKey: .displayName)
        try values.encode(permissionVersion, forKey: .permissionVersion)
        try values.encode(profileVersion, forKey: .profileVersion)
        try values.encode("active", forKey: .state)
    }

    func scope(from source: CorePreviewScope, conversation: String) -> CorePreviewScope {
        .init(bridgeID: source.bridgeID, coreGeneration: source.coreGeneration, ownerID: ownerID,
              characterID: id, conversationID: conversation)
    }

    var request: [String: Any] {
        ["target_character_id": id, "expected_permission_version": permissionVersion,
         "expected_profile_version": profileVersion]
    }
}

public struct CoreRolesCursor: Equatable, Sendable, Encodable {
    public let ownerID: String
    public let after: String
    enum CodingKeys: String, CodingKey { case ownerID = "owner_id", after }
}

public struct CoreRolesPage: Equatable, Sendable {
    public let items: [CoreRole]
    public let next: CoreRolesCursor?
}

/// Created only after decoding the target inside the source-bound selection envelope.
public struct CoreRoleSelection: Equatable, Sendable {
    public let source: CorePreviewScope
    public let role: CoreRole
    public let item: CoreConversationItem
    public var scope: CorePreviewScope { role.scope(from: source, conversation: item.id) }
}

protocol CoreRolesTransporting: Sendable {
    func roles(source: CorePreviewScope, cursor: CoreRolesCursor?) async throws -> CoreRolesPage
    func conversations(source: CorePreviewScope, role: CoreRole, cursor: CoreConversationsCursor?) async throws -> CoreConversationsPage
    func select(source: CorePreviewScope, role: CoreRole, item: CoreConversationItem) async throws -> CoreRoleSelection
}

public struct CoreRolesTransport: CoreRolesTransporting {
    let configuration: CorePreviewConfiguration
    private let observe: (@Sendable (Data) -> Void)?
    public init(configuration: CorePreviewConfiguration, observe: (@Sendable (Data) -> Void)? = nil) {
        self.configuration = configuration
        self.observe = observe
    }

    private func record(_ source: CorePreviewScope, _ fields: () throws -> [String: Any]) throws {
        guard let observe else { return }
        var row = try fields()
        row["protocol"] = 1
        row["bridge_id"] = source.bridgeID
        row["core_generation"] = source.coreGeneration
        row["owner_id"] = source.ownerID
        row["character_id"] = source.characterID
        row["conversation_id"] = source.conversationID
        observe(try JSONSerialization.data(withJSONObject: row, options: [.sortedKeys]))
    }

    private func json<T: Encodable>(_ value: T) throws -> Any {
        try JSONSerialization.jsonObject(with: JSONEncoder().encode(value), options: [.fragmentsAllowed])
    }

    public func roles(source: CorePreviewScope, cursor: CoreRolesCursor?) async throws -> CoreRolesPage {
        guard cursor.map({ $0.ownerID == source.ownerID }) ?? true else { throw CorePreviewError.invalidResponse }
        let extra: [String: Any] = ["cursor": cursor.map { ["owner_id": $0.ownerID, "after": $0.after] } as Any? ?? NSNull()]
        let data = try await request("characters", source, extra)
        let root = try CoreManagementWire.envelope(data, scope: source, fields: ["characters"])
        guard let page = root["characters"] as? [String: Any],
              let rows = page["items"] as? [[String: Any]], rows.count <= 16 else { throw CorePreviewError.invalidResponse }
        try CoreHistoryWire.keys(page, ["items", "next_cursor"])
        let items = try rows.map { try CoreRole($0, owner: source.ownerID) }
        var previous = cursor?.after ?? ""
        for item in items {
            guard item.id > previous else { throw CorePreviewError.invalidResponse }
            previous = item.id
        }
        var cursorOut: CoreRolesCursor?
        if !(page["next_cursor"] is NSNull) {
            guard let next = page["next_cursor"] as? [String: Any], next.count == 2,
                  next["owner_id"] as? String == source.ownerID, next["after"] as? String == previous,
                  items.count == 16 else { throw CorePreviewError.invalidResponse }
            cursorOut = .init(ownerID: source.ownerID, after: previous)
        }
        try record(source) { ["characters": ["items": try json(items), "next_cursor": try json(cursorOut)]] }
        return .init(items: items, next: cursorOut)
    }

    public func conversations(source: CorePreviewScope, role: CoreRole, cursor: CoreConversationsCursor?) async throws -> CoreConversationsPage {
        let parentScope = role.scope(from: source, conversation: source.conversationID)
        guard role.ownerID == source.ownerID, cursor.map({ $0.matches(parentScope) && $0.permissionVersion == role.permissionVersion && $0.filterState == "active" }) ?? true
        else { throw CorePreviewError.invalidResponse }
        var fields = role.request
        fields["cursor"] = try cursor.map { try CoreHistoryWire.object($0.opaqueJSON) } as Any? ?? NSNull()
        let data = try await request("conversations", source, fields)
        let root = try CoreManagementWire.envelope(data, scope: source, fields: ["character", "conversations"])
        guard let character = root["character"] as? [String: Any], try CoreRole(character, owner: source.ownerID) == role,
              let raw = root["conversations"] as? [String: Any] else { throw CorePreviewError.invalidResponse }
        let page = try CoreConversationsPage(object: raw)
        guard page.parent.displayName == role.displayName, page.parent.state == "active",
              page.parent.permissionVersion == role.permissionVersion, page.validates(scope: parentScope, cursor: cursor)
        else { throw CorePreviewError.invalidResponse }
        try record(source) { ["character": try json(role), "conversations": try json(page)] }
        return page
    }

    public func select(source: CorePreviewScope, role: CoreRole, item: CoreConversationItem) async throws -> CoreRoleSelection {
        guard role.ownerID == source.ownerID, item.state == "active" else { throw CorePreviewError.invalidResponse }
        var fields = role.request
        fields["target_conversation_id"] = item.id
        fields["expected_version"] = item.version
        fields["expected_metadata_revision"] = item.metadataRevision
        let data = try await request("session", source, fields)
        let selected = try Self.selection(data, source: source, role: role, item: item)
        try record(source) {
            var conversation = try CoreHistoryWire.object(JSONEncoder().encode(selected.item))
            conversation.removeValue(forKey: "created_at")
            return ["selection": ["owner_id": selected.scope.ownerID, "character_id": selected.scope.characterID,
                                  "conversation_id": selected.scope.conversationID, "character": try json(selected.role),
                                  "conversation": conversation]]
        }
        return selected
    }

    static func selection(_ data: Data, source: CorePreviewScope, role: CoreRole, item: CoreConversationItem) throws -> CoreRoleSelection {
        let root = try CoreManagementWire.envelope(data, scope: source, fields: ["selection"])
        guard let row = root["selection"] as? [String: Any], row["owner_id"] as? String == source.ownerID,
              row["character_id"] as? String == role.id, row["conversation_id"] as? String == item.id,
              let character = row["character"] as? [String: Any], try CoreRole(character, owner: source.ownerID) == role,
              var conversation = row["conversation"] as? [String: Any]
        else { throw CorePreviewError.invalidResponse }
        try CoreHistoryWire.keys(row, ["owner_id", "character_id", "conversation_id", "character", "conversation"])
        try CoreHistoryWire.keys(conversation, ["conversation_id", "number", "title", "state", "version", "metadata_revision"])
        // The handshake omits the immutable creation timestamp from the directory.
        conversation["created_at"] = item.createdAt
        guard try CoreConversationItem(object: conversation) == item else { throw CorePreviewError.invalidResponse }
        return .init(source: source, role: role, item: item)
    }

    private func request(_ path: String, _ source: CorePreviewScope, _ fields: [String: Any]) async throws -> Data {
        guard source.valid, source.bridgeID == configuration.bridgeID else { throw CorePreviewError.invalidResponse }
        var body = fields
        body["bridge_id"] = source.bridgeID
        body["core_generation"] = source.coreGeneration
        body["character_id"] = source.characterID
        body["conversation_id"] = source.conversationID
        let url = configuration.baseURL.appendingPathComponent("ios10").appendingPathComponent(path)
        var request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 6)
        request.httpMethod = "POST"
        request.setValue("Bearer \(configuration.token)", forHTTPHeaderField: "Authorization")
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONSerialization.data(withJSONObject: body)
        guard (request.httpBody?.count ?? 0) <= 32768 else { throw CorePreviewError.invalidResponse }
        let (data, response) = try await CorePreviewBoundedRequest().run(request, makeConfiguration: { .ephemeral })
        guard response.statusCode == 200 else {
            if let object = try? CoreHistoryWire.object(data), let error = object["error"] as? [String: Any],
               let code = error["code"] as? String,
               ["version_conflict", "archived", "unsupported_role_selection", "stale_core", "scope_mismatch", "not_found"].contains(code) {
                throw CorePreviewError.server(status: response.statusCode, code: code)
            }
            throw CoreConversationsWire.serverCode(data, status: response.statusCode)
        }
        return data
    }
}
