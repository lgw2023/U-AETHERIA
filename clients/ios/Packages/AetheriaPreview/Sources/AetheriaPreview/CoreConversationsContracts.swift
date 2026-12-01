import Foundation

/// A candidate chosen explicitly from the same character's directory. The
/// generation is only a hint until the candidate's separate handshake succeeds.
public struct CoreConversationTarget: Equatable, Sendable {
    public let scope: CorePreviewScope
    public var conversationID: String { scope.conversationID }

    public init(scope: CorePreviewScope, conversationID: String) {
        self.scope = CorePreviewScope(bridgeID: scope.bridgeID, coreGeneration: scope.coreGeneration,
                                     ownerID: scope.ownerID, characterID: scope.characterID,
                                     conversationID: conversationID)
    }
}

/// Retains the actual Core continuation without inventing an ID or advancing it
/// locally. The directory is a live active list, not a history snapshot.
public struct CoreConversationsCursor: Equatable, Sendable, Encodable {
    public let ownerID: String
    public let characterID: String
    public let permissionVersion: Int
    public let filterState: String
    public let after: String
    public let opaqueJSON: Data

    enum CodingKeys: String, CodingKey {
        case ownerID = "owner_id", characterID = "character_id"
        case permissionVersion = "permission_version", filterState = "filter_state", after
    }

    public init(opaqueJSON: Data, filterState: String = "active") throws {
        guard opaqueJSON.count <= 8_192 else { throw CorePreviewError.invalidResponse }
        let object = try CoreHistoryWire.object(opaqueJSON)
        try CoreHistoryWire.keys(object, ["owner_id", "character_id", "permission_version", "filter_state", "after"])
        ownerID = try CoreHistoryWire.identifier(object["owner_id"])
        characterID = try CoreHistoryWire.identifier(object["character_id"])
        permissionVersion = try CoreHistoryWire.integer(object["permission_version"], minimum: 1)
        guard ["active", "archived"].contains(filterState),
              object["filter_state"] as? String == filterState else { throw CorePreviewError.invalidResponse }
        self.filterState = filterState
        after = try CoreHistoryWire.identifier(object["after"])
        guard after.utf8.count <= 64 else { throw CorePreviewError.invalidResponse }
        self.opaqueJSON = try JSONSerialization.data(withJSONObject: object, options: [.sortedKeys])
    }

    func matches(_ scope: CorePreviewScope) -> Bool {
        scope.ownerID == ownerID && scope.characterID == characterID
    }
}

public struct CoreConversationsParent: Equatable, Sendable, Encodable {
    public let displayName: String
    public let state: String
    public let permissionVersion: Int

    enum CodingKeys: String, CodingKey {
        case displayName = "display_name", state, permissionVersion = "permission_version"
    }

    fileprivate init(object: [String: Any]) throws {
        try CoreHistoryWire.keys(object, ["display_name", "state", "permission_version"])
        guard let name = object["display_name"] as? String, !name.isEmpty, name.utf8.count <= 1_024,
              let state = object["state"] as? String, ["active", "archived"].contains(state)
        else { throw CorePreviewError.invalidResponse }
        displayName = name
        self.state = state
        permissionVersion = try CoreHistoryWire.integer(object["permission_version"], minimum: 1)
    }
}

public struct CoreConversationItem: Equatable, Sendable, Identifiable, Encodable {
    public let conversationID: String
    public let number: Int
    public let state: String
    public let version: Int
    public let createdAt: Int
    public let title: String?
    public let metadataRevision: Int
    public var id: String { conversationID }
    public var displayTitle: String { title ?? "会话 \(number)" }

    enum CodingKeys: String, CodingKey {
        case conversationID = "conversation_id", number, state, version
        case createdAt = "created_at", title, metadataRevision = "metadata_revision"
    }

    public func encode(to encoder: Encoder) throws {
        var values = encoder.container(keyedBy: CodingKeys.self)
        try values.encode(conversationID, forKey: .conversationID)
        try values.encode(number, forKey: .number)
        try values.encode(state, forKey: .state)
        try values.encode(version, forKey: .version)
        try values.encode(createdAt, forKey: .createdAt)
        try values.encode(title, forKey: .title)
        try values.encode(metadataRevision, forKey: .metadataRevision)
    }

    init(object: [String: Any], expectedState: String = "active") throws {
        try CoreHistoryWire.keys(object, ["conversation_id", "number", "state", "version", "created_at", "title", "metadata_revision"])
        conversationID = try CoreHistoryWire.identifier(object["conversation_id"])
        number = try CoreHistoryWire.integer(object["number"], minimum: 1)
        version = try CoreHistoryWire.integer(object["version"], minimum: 1)
        createdAt = try CoreHistoryWire.integer(object["created_at"], minimum: 1)
        metadataRevision = try CoreHistoryWire.integer(object["metadata_revision"], minimum: 1)
        guard ["active", "archived"].contains(expectedState),
              object["state"] as? String == expectedState else { throw CorePreviewError.invalidResponse }
        state = expectedState
        if object["title"] is NSNull {
            title = nil
        } else {
            guard let text = object["title"] as? String, !text.isEmpty, text.unicodeScalars.count <= 80,
                  text == text.trimmingCharacters(in: CharacterSet(charactersIn: " \t\r\n\u{3000}")),
                  text.unicodeScalars.allSatisfy({ scalar in
                      scalar.value >= 32 && !(127...159).contains(scalar.value)
                          && scalar.value != 0x2028 && scalar.value != 0x2029
                  }) else { throw CorePreviewError.invalidResponse }
            title = text
        }
    }
}

public struct CoreConversationsPage: Equatable, Sendable, Encodable {
    public let parent: CoreConversationsParent
    public let items: [CoreConversationItem]
    public let nextCursor: CoreConversationsCursor?

    enum CodingKeys: String, CodingKey { case parent, items, nextCursor = "next_cursor" }

    public func encode(to encoder: Encoder) throws {
        var values = encoder.container(keyedBy: CodingKeys.self)
        try values.encode(parent, forKey: .parent)
        try values.encode(items, forKey: .items)
        try values.encode(nextCursor, forKey: .nextCursor)
    }

    init(object: [String: Any], filterState: String = "active") throws {
        guard ["active", "archived"].contains(filterState) else { throw CorePreviewError.invalidResponse }
        try CoreHistoryWire.keys(object, ["parent", "items", "next_cursor"])
        guard try CoreHistoryWire.asciiEncodedSize(object) <= CoreHistoryWire.maximumPageBytes
        else { throw CorePreviewError.responseTooLarge }
        guard let parent = object["parent"] as? [String: Any],
              let rows = object["items"] as? [[String: Any]], rows.count <= 16
        else { throw CorePreviewError.invalidResponse }
        self.parent = try CoreConversationsParent(object: parent)
        items = try rows.map { try CoreConversationItem(object: $0, expectedState: filterState) }
        if object["next_cursor"] is NSNull {
            nextCursor = nil
        } else {
            guard let cursor = object["next_cursor"] as? [String: Any] else { throw CorePreviewError.invalidResponse }
            nextCursor = try CoreConversationsCursor(opaqueJSON: JSONSerialization.data(withJSONObject: cursor, options: [.sortedKeys]), filterState: filterState)
        }
        var previous = ""
        var numbers = Set<Int>()
        for item in items {
            guard item.conversationID > previous, numbers.insert(item.number).inserted
            else { throw CorePreviewError.invalidResponse }
            previous = item.conversationID
        }
        if let nextCursor {
            guard items.count == 16, nextCursor.after == items.last?.conversationID,
                  nextCursor.permissionVersion == self.parent.permissionVersion
            else { throw CorePreviewError.invalidResponse }
        }
    }

    func validates(scope: CorePreviewScope, cursor: CoreConversationsCursor?) -> Bool {
        guard nextCursor.map({ $0.matches(scope) }) ?? true else { return false }
        guard let cursor else { return true }
        return cursor.matches(scope) && cursor.permissionVersion == parent.permissionVersion
            && items.allSatisfy { $0.conversationID > cursor.after }
            && (nextCursor.map { $0.after > cursor.after } ?? true)
    }
}

public struct CoreConversationsPageEnvelope: Equatable, Sendable {
    public let scope: CorePreviewScope
    public let page: CoreConversationsPage
    public init(scope: CorePreviewScope, page: CoreConversationsPage) { self.scope = scope; self.page = page }
}

enum CoreConversationsWire {
    static func decodePage(_ data: Data, scope: CorePreviewScope,
                           cursor: CoreConversationsCursor?) throws -> CoreConversationsPageEnvelope {
        guard data.count <= CorePreviewWire.maximumBytes else { throw CorePreviewError.responseTooLarge }
        let object = try CoreHistoryWire.object(data)
        try CoreHistoryWire.keys(object, CoreHistoryWire.envelopeKeys.union(["conversations"]))
        guard scope.valid, try CoreHistoryWire.integer(object["protocol"], minimum: 1) == 1,
              object["bridge_id"] as? String == scope.bridgeID,
              object["core_generation"] as? String == scope.coreGeneration,
              object["owner_id"] as? String == scope.ownerID,
              object["character_id"] as? String == scope.characterID,
              object["conversation_id"] as? String == scope.conversationID,
              let payload = object["conversations"] as? [String: Any]
        else { throw CorePreviewError.invalidResponse }
        let page = try CoreConversationsPage(object: payload)
        guard cursor.map({ $0.filterState == "active" }) ?? true,
              page.validates(scope: scope, cursor: cursor) else { throw CorePreviewError.invalidResponse }
        return .init(scope: scope, page: page)
    }

    static func serverCode(_ data: Data, status: Int) -> CorePreviewError {
        if let root = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
           let error = root["error"] as? [String: Any], let code = error["code"] as? String,
           ["unsupported_conversation_manager", "invalid_core_conversation"].contains(code) {
            return .server(status: status, code: code)
        }
        return CorePreviewWire.serverCode(data, status: status)
    }
}
