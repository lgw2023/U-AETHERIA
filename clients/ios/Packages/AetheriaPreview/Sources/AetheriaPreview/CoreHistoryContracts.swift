import Foundation
import CoreFoundation

/// An issued Core cursor. Its fields and signature are retained verbatim as
/// JSON values; the client never creates a replacement anchor or signature.
public struct CoreHistoryCursor: Equatable, Sendable, Encodable {
    public enum Direction: String, Sendable, Encodable { case older, newer }

    public let ownerID: String
    public let characterID: String
    public let conversationID: String
    public let version: Int
    public let lifecycle: Int
    public let permission: Int
    public let direction: Direction
    public let anchor: Int
    public let asOf: Int
    public let signature: String
    public let opaqueJSON: Data

    enum CodingKeys: String, CodingKey {
        case ownerID = "owner_id", characterID = "character_id", conversationID = "conversation_id"
        case version, lifecycle, permission, direction, anchor, asOf = "as_of", signature
    }

    public init(opaqueJSON: Data) throws {
        guard opaqueJSON.count <= 8_192 else { throw CorePreviewError.invalidResponse }
        let object = try CoreHistoryWire.object(opaqueJSON)
        try CoreHistoryWire.keys(object, ["owner_id", "character_id", "conversation_id", "version",
                                          "lifecycle", "permission", "direction", "anchor", "as_of", "signature"])
        ownerID = try CoreHistoryWire.identifier(object["owner_id"])
        characterID = try CoreHistoryWire.identifier(object["character_id"])
        conversationID = try CoreHistoryWire.identifier(object["conversation_id"])
        version = try CoreHistoryWire.integer(object["version"], minimum: 1)
        lifecycle = try CoreHistoryWire.integer(object["lifecycle"], minimum: 1)
        permission = try CoreHistoryWire.integer(object["permission"], minimum: 1)
        anchor = try CoreHistoryWire.integer(object["anchor"], minimum: 1)
        asOf = try CoreHistoryWire.integer(object["as_of"], minimum: 1)
        guard version == 1, anchor <= asOf,
              let value = object["direction"] as? String, let direction = Direction(rawValue: value),
              let signature = object["signature"] as? String, signature.utf8.count == 64,
              signature.utf8.allSatisfy({ (48...57).contains($0) || (97...102).contains($0) })
        else { throw CorePreviewError.invalidResponse }
        self.direction = direction
        self.signature = signature
        // Whitespace and key order are not part of the Core HMAC. Every field
        // value, including the opaque signature, is passed back unchanged.
        self.opaqueJSON = try JSONSerialization.data(withJSONObject: object, options: [.sortedKeys])
    }

    func matches(_ scope: CorePreviewScope) -> Bool {
        ownerID == scope.ownerID && characterID == scope.characterID && conversationID == scope.conversationID
    }
}

public struct CoreHistoryItem: Equatable, Sendable, Identifiable, Encodable {
    public let seq: Int
    public let operation: String
    public let turnID: String
    public let kind: String
    public let state: String?
    public let sourceEventID: String?
    public let messageID: String?
    public let content: String?
    public let contentOmitted: Bool
    public var id: Int { seq }

    enum CodingKeys: String, CodingKey {
        case seq, operation, turnID = "turn_id", kind, state
        case sourceEventID = "source_event_id", messageID = "message_id", content, contentOmitted = "content_omitted"
    }

    public func encode(to encoder: Encoder) throws {
        var values = encoder.container(keyedBy: CodingKeys.self)
        try values.encode(seq, forKey: .seq)
        try values.encode(operation, forKey: .operation)
        try values.encode(turnID, forKey: .turnID)
        try values.encode(kind, forKey: .kind)
        try values.encode(state, forKey: .state)
        try values.encode(sourceEventID, forKey: .sourceEventID)
        try values.encode(messageID, forKey: .messageID)
        try values.encode(content, forKey: .content)
        try values.encode(contentOmitted ? 1 : 0, forKey: .contentOmitted)
    }

    fileprivate init(object: [String: Any]) throws {
        try CoreHistoryWire.keys(object, ["seq", "operation", "turn_id", "kind", "state",
                                          "source_event_id", "message_id", "content", "content_omitted"])
        seq = try CoreHistoryWire.integer(object["seq"], minimum: 1)
        operation = try CoreHistoryWire.identifier(object["operation"])
        turnID = try CoreHistoryWire.identifier(object["turn_id"])
        kind = try CoreHistoryWire.identifier(object["kind"])
        guard ["user", "assistant", "tool_call", "tool_result", "terminal"].contains(kind)
        else { throw CorePreviewError.invalidResponse }
        state = try CoreHistoryWire.nullableIdentifier(object["state"])
        sourceEventID = try CoreHistoryWire.nullableIdentifier(object["source_event_id"])
        messageID = try CoreHistoryWire.nullableIdentifier(object["message_id"])
        content = try CoreHistoryWire.nullableText(object["content"])
        let omitted = try CoreHistoryWire.integer(object["content_omitted"], minimum: 0)
        guard omitted <= 1, omitted == 0 || content == nil else { throw CorePreviewError.invalidResponse }
        contentOmitted = omitted == 1
    }
}

/// One bounded, ascending page of committed Core history. There is deliberately
/// no accumulating message cache or local pagination index in this model.
public struct CoreHistoryPage: Equatable, Sendable, Encodable {
    public let ownerID: String
    public let characterID: String
    public let conversationID: String
    public let version: Int
    public let lifecycle: Int
    public let permission: Int
    public let asOf: Int
    public let items: [CoreHistoryItem]
    public let older: CoreHistoryCursor?
    public let newer: CoreHistoryCursor?

    enum CodingKeys: String, CodingKey {
        case ownerID = "owner_id", characterID = "character_id", conversationID = "conversation_id"
        case version, lifecycle, permission, asOf = "as_of", items, older, newer
    }

    public func encode(to encoder: Encoder) throws {
        var values = encoder.container(keyedBy: CodingKeys.self)
        try values.encode(ownerID, forKey: .ownerID)
        try values.encode(characterID, forKey: .characterID)
        try values.encode(conversationID, forKey: .conversationID)
        try values.encode(version, forKey: .version)
        try values.encode(lifecycle, forKey: .lifecycle)
        try values.encode(permission, forKey: .permission)
        try values.encode(asOf, forKey: .asOf)
        try values.encode(items, forKey: .items)
        try values.encode(older, forKey: .older)
        try values.encode(newer, forKey: .newer)
    }

    fileprivate init(object: [String: Any]) throws {
        try CoreHistoryWire.keys(object, ["owner_id", "character_id", "conversation_id", "version",
                                          "lifecycle", "permission", "as_of", "items", "older", "newer"])
        guard try CoreHistoryWire.asciiEncodedSize(object) <= CoreHistoryWire.maximumPageBytes
        else { throw CorePreviewError.responseTooLarge }
        ownerID = try CoreHistoryWire.identifier(object["owner_id"])
        characterID = try CoreHistoryWire.identifier(object["character_id"])
        conversationID = try CoreHistoryWire.identifier(object["conversation_id"])
        version = try CoreHistoryWire.integer(object["version"], minimum: 1)
        lifecycle = try CoreHistoryWire.integer(object["lifecycle"], minimum: 1)
        permission = try CoreHistoryWire.integer(object["permission"], minimum: 1)
        asOf = try CoreHistoryWire.integer(object["as_of"], minimum: 0)
        guard version == 1, let rows = object["items"] as? [[String: Any]], rows.count <= 20
        else { throw CorePreviewError.invalidResponse }
        items = try rows.map { try CoreHistoryItem(object: $0) }
        older = try CoreHistoryWire.cursor(object["older"])
        newer = try CoreHistoryWire.cursor(object["newer"])
        guard (items.isEmpty && asOf == 0 && older == nil && newer == nil) || !items.isEmpty
        else { throw CorePreviewError.invalidResponse }
        var previous = 0
        var turns: [String: String] = [:]
        var messageIDs = Set<String>()
        var sourceIDs = Set<String>()
        for item in items {
            guard item.seq > previous, item.seq <= asOf,
                  turns[item.operation].map({ $0 == item.turnID }) ?? true
            else { throw CorePreviewError.invalidResponse }
            if let identifier = item.messageID, !messageIDs.insert(identifier).inserted {
                throw CorePreviewError.invalidResponse
            }
            if let identifier = item.sourceEventID, !sourceIDs.insert(identifier).inserted {
                throw CorePreviewError.invalidResponse
            }
            previous = item.seq
            turns[item.operation] = item.turnID
        }
        for (cursor, direction, anchor) in [(older, CoreHistoryCursor.Direction.older, items.first?.seq),
                                            (newer, CoreHistoryCursor.Direction.newer, items.last?.seq)] {
            guard let cursor else { continue }
            guard cursor.ownerID == ownerID, cursor.characterID == characterID,
                  cursor.conversationID == conversationID, cursor.version == version,
                  cursor.lifecycle == lifecycle, cursor.permission == permission,
                  cursor.asOf == asOf, cursor.direction == direction, cursor.anchor == anchor
            else { throw CorePreviewError.invalidResponse }
        }
    }

    func matches(_ scope: CorePreviewScope) -> Bool {
        ownerID == scope.ownerID && characterID == scope.characterID && conversationID == scope.conversationID
    }

    func validatesRequest(cursor: CoreHistoryCursor?) -> Bool {
        guard let cursor else { return newer == nil && (items.last?.seq ?? 0) == asOf }
        guard !items.isEmpty, ownerID == cursor.ownerID, characterID == cursor.characterID,
              conversationID == cursor.conversationID, version == cursor.version,
              lifecycle == cursor.lifecycle, permission == cursor.permission, asOf == cursor.asOf
        else { return false }
        return items.allSatisfy { cursor.direction == .older ? $0.seq < cursor.anchor : $0.seq > cursor.anchor }
    }
}

public struct CoreHistoryPageEnvelope: Equatable, Sendable {
    public let scope: CorePreviewScope
    public let page: CoreHistoryPage
    public init(scope: CorePreviewScope, page: CoreHistoryPage) { self.scope = scope; self.page = page }
}

public struct CoreHistoryStatusEnvelope: Equatable, Sendable {
    public let scope: CorePreviewScope
    public let historySequence: Int
    public let lifecycle: Int
    public init(scope: CorePreviewScope, historySequence: Int, lifecycle: Int) {
        self.scope = scope; self.historySequence = historySequence; self.lifecycle = lifecycle
    }
}

enum CoreHistoryWire {
    static let maximumPageBytes = 120 * 1024
    static let envelopeKeys: Set<String> = ["protocol", "bridge_id", "core_generation", "owner_id",
                                            "character_id", "conversation_id"]

    static func decodePage(_ data: Data, scope: CorePreviewScope,
                           cursor: CoreHistoryCursor?) throws -> CoreHistoryPageEnvelope {
        let object = try envelope(data, field: "history", scope: scope)
        guard let history = object["history"] as? [String: Any] else { throw CorePreviewError.invalidResponse }
        let page = try CoreHistoryPage(object: history)
        guard page.matches(scope), page.validatesRequest(cursor: cursor) else { throw CorePreviewError.invalidResponse }
        return .init(scope: scope, page: page)
    }

    static func decodeStatus(_ data: Data, scope: CorePreviewScope) throws -> CoreHistoryStatusEnvelope {
        let object = try envelope(data, field: "history_status", scope: scope)
        guard let status = object["history_status"] as? [String: Any] else { throw CorePreviewError.invalidResponse }
        try keys(status, ["history_seq", "lifecycle"])
        return .init(scope: scope, historySequence: try integer(status["history_seq"], minimum: 0),
                     lifecycle: try integer(status["lifecycle"], minimum: 1))
    }

    private static func envelope(_ data: Data, field: String, scope: CorePreviewScope) throws -> [String: Any] {
        guard data.count <= CorePreviewWire.maximumBytes else { throw CorePreviewError.responseTooLarge }
        let value = try object(data)
        try keys(value, envelopeKeys.union([field]))
        guard scope.valid, try integer(value["protocol"], minimum: 1) == 1,
              value["bridge_id"] as? String == scope.bridgeID,
              value["core_generation"] as? String == scope.coreGeneration,
              value["owner_id"] as? String == scope.ownerID,
              value["character_id"] as? String == scope.characterID,
              value["conversation_id"] as? String == scope.conversationID
        else { throw CorePreviewError.invalidResponse }
        return value
    }

    static func object(_ data: Data) throws -> [String: Any] {
        do {
            guard let value = try JSONSerialization.jsonObject(with: data) as? [String: Any]
            else { throw CorePreviewError.invalidResponse }
            return value
        } catch { throw CorePreviewError.invalidResponse }
    }

    static func keys(_ object: [String: Any], _ expected: Set<String>) throws {
        guard Set(object.keys) == expected else { throw CorePreviewError.invalidResponse }
    }

    static func integer(_ value: Any?, minimum: Int) throws -> Int {
        guard let number = value as? NSNumber, CFGetTypeID(number) != CFBooleanGetTypeID(),
              !["f", "d"].contains(String(cString: number.objCType)),
              let integer = Int(number.stringValue), integer >= minimum
        else { throw CorePreviewError.invalidResponse }
        return integer
    }

    static func identifier(_ value: Any?) throws -> String {
        guard let text = value as? String, CorePreviewConfiguration.safeIdentifier(text)
        else { throw CorePreviewError.invalidResponse }
        return text
    }

    static func nullableIdentifier(_ value: Any?) throws -> String? {
        if value is NSNull { return nil }
        return try identifier(value)
    }

    static func nullableText(_ value: Any?) throws -> String? {
        if value is NSNull { return nil }
        guard let text = value as? String, text.utf8.count <= maximumPageBytes
        else { throw CorePreviewError.invalidResponse }
        return text
    }

    static func cursor(_ value: Any?) throws -> CoreHistoryCursor? {
        if value is NSNull { return nil }
        guard let object = value as? [String: Any] else { throw CorePreviewError.invalidResponse }
        return try CoreHistoryCursor(opaqueJSON: JSONSerialization.data(withJSONObject: object, options: [.sortedKeys]))
    }

    /// Match the authority's ensure_ascii JSON budget, including non-BMP text.
    static func asciiEncodedSize(_ value: Any) throws -> Int {
        let data = try JSONSerialization.data(withJSONObject: value, options: [.sortedKeys, .withoutEscapingSlashes])
        guard let text = String(data: data, encoding: .utf8) else { throw CorePreviewError.invalidResponse }
        return text.unicodeScalars.reduce(0) { $0 + ($1.value < 128 ? 1 : ($1.value <= 0xffff ? 6 : 12)) }
    }
}
