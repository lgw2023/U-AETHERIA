import Foundation
import CryptoKit

public enum CoreHistorySearchSpeaker: String, CaseIterable, Hashable, Sendable, Encodable {
    case all, user, assistant
}

/// Core matches UTF-8 bytes after Python's explicit Unicode whitespace trim.
/// Swift String equality is deliberately not used for literal query identity.
public enum CoreHistorySearchQuery {
    public static func normalize(_ value: String) throws -> String {
        let scalars = Array(value.unicodeScalars)
        var lower = 0
        var upper = scalars.count
        while lower < upper && whitespace(scalars[lower].value) { lower += 1 }
        while upper > lower && whitespace(scalars[upper - 1].value) { upper -= 1 }
        guard (1...128).contains(upper - lower) else {
            throw CorePreviewError.server(status: 400, code: "invalid_request")
        }
        return String(String.UnicodeScalarView(scalars[lower..<upper]))
    }

    static func sameBytes(_ first: String, _ second: String) -> Bool {
        first.utf8.elementsEqual(second.utf8)
    }

    static func hash(_ normalized: String) -> String {
        SHA256.hash(data: Data(normalized.utf8)).map { String(format: "%02x", $0) }.joined()
    }

    private static func whitespace(_ value: UInt32) -> Bool {
        (9...13).contains(value) || (28...32).contains(value) || value == 0x85 || value == 0xa0
            || value == 0x1680 || (0x2000...0x200a).contains(value) || value == 0x2028
            || value == 0x2029 || value == 0x202f || value == 0x205f || value == 0x3000
    }
}

/// A literal-v1 continuation. The complete issued JSON values roundtrip to Core;
/// this client checks bindings but neither verifies nor recreates Core's HMAC.
public struct CoreHistorySearchCursor: Equatable, Sendable, Encodable {
    public let protocolName = "literal-v1"
    public let ownerID: String
    public let characterID: String
    public let conversationID: String
    public let lifecycle: Int
    public let permission: Int
    public let speaker: CoreHistorySearchSpeaker
    public let queryHash: String
    public let order = "seq_desc"
    public let asOf: Int
    public let upper: Int
    public let offset: Int
    public let signature: String
    public let opaqueJSON: Data

    enum CodingKeys: String, CodingKey {
        case protocolName = "protocol", ownerID = "owner_id", characterID = "character_id"
        case conversationID = "conversation_id", lifecycle, permission, speaker, queryHash = "query_hash"
        case order, asOf = "as_of", upper, offset, signature
    }

    public init(opaqueJSON: Data) throws {
        guard opaqueJSON.count <= 8_192 else { throw CorePreviewError.invalidResponse }
        let object = try CoreHistoryWire.object(opaqueJSON)
        try CoreHistoryWire.keys(object, ["protocol", "owner_id", "character_id", "conversation_id",
                                          "lifecycle", "permission", "speaker", "query_hash", "order",
                                          "as_of", "upper", "offset", "signature"])
        ownerID = try CoreHistoryWire.identifier(object["owner_id"])
        characterID = try CoreHistoryWire.identifier(object["character_id"])
        conversationID = try CoreHistoryWire.identifier(object["conversation_id"])
        lifecycle = try CoreHistoryWire.integer(object["lifecycle"], minimum: 1)
        permission = try CoreHistoryWire.integer(object["permission"], minimum: 1)
        asOf = try CoreHistoryWire.integer(object["as_of"], minimum: 1)
        upper = try CoreHistoryWire.integer(object["upper"], minimum: 1)
        offset = try CoreHistoryWire.integer(object["offset"], minimum: 0)
        queryHash = try CoreHistorySearchWire.digest(object["query_hash"])
        signature = try CoreHistorySearchWire.digest(object["signature"])
        guard object["protocol"] as? String == protocolName, object["order"] as? String == order,
              upper <= asOf, let name = object["speaker"] as? String,
              let speaker = CoreHistorySearchSpeaker(rawValue: name)
        else { throw CorePreviewError.invalidResponse }
        self.speaker = speaker
        self.opaqueJSON = try JSONSerialization.data(withJSONObject: object, options: [.sortedKeys])
    }

    func matches(_ scope: CorePreviewScope, query: String, speaker: CoreHistorySearchSpeaker) -> Bool {
        ownerID == scope.ownerID && characterID == scope.characterID && conversationID == scope.conversationID
            && self.speaker == speaker && queryHash == CoreHistorySearchQuery.hash(query)
    }

    func follows(_ previous: Self) -> Bool {
        ownerID == previous.ownerID && characterID == previous.characterID && conversationID == previous.conversationID
            && lifecycle == previous.lifecycle && permission == previous.permission && speaker == previous.speaker
            && queryHash == previous.queryHash && asOf == previous.asOf
            && (upper < previous.upper || (upper == previous.upper && offset > previous.offset))
    }
}

/// The signed, exact message identity supplied by conversation_search.
public struct CoreHistorySearchTarget: Equatable, Sendable, Encodable {
    public let protocolName = "locate-v1"
    public let ownerID: String
    public let characterID: String
    public let conversationID: String
    public let lifecycle: Int
    public let permission: Int
    public let seq: Int
    public let messageID: String
    public let operation: String
    public let turnID: String
    public let query: String
    public let asOf: Int
    public let signature: String
    public let opaqueJSON: Data

    enum CodingKeys: String, CodingKey {
        case protocolName = "protocol", ownerID = "owner_id", characterID = "character_id"
        case conversationID = "conversation_id", lifecycle, permission, seq, messageID = "message_id"
        case operation, turnID = "turn_id", query, asOf = "as_of", signature
    }

    public init(opaqueJSON: Data) throws {
        guard opaqueJSON.count <= 8_192 else { throw CorePreviewError.invalidResponse }
        let object = try CoreHistoryWire.object(opaqueJSON)
        try CoreHistoryWire.keys(object, ["protocol", "owner_id", "character_id", "conversation_id",
                                          "lifecycle", "permission", "seq", "message_id", "operation",
                                          "turn_id", "query", "as_of", "signature"])
        ownerID = try CoreHistoryWire.identifier(object["owner_id"])
        characterID = try CoreHistoryWire.identifier(object["character_id"])
        conversationID = try CoreHistoryWire.identifier(object["conversation_id"])
        lifecycle = try CoreHistoryWire.integer(object["lifecycle"], minimum: 1)
        permission = try CoreHistoryWire.integer(object["permission"], minimum: 1)
        seq = try CoreHistoryWire.integer(object["seq"], minimum: 1)
        messageID = try CoreHistoryWire.identifier(object["message_id"])
        operation = try CoreHistoryWire.identifier(object["operation"])
        turnID = try CoreHistoryWire.identifier(object["turn_id"])
        asOf = try CoreHistoryWire.integer(object["as_of"], minimum: 1)
        signature = try CoreHistorySearchWire.digest(object["signature"])
        guard let query = object["query"] as? String, object["protocol"] as? String == protocolName,
              seq <= asOf, let normalized = try? CoreHistorySearchQuery.normalize(query),
              CoreHistorySearchQuery.sameBytes(query, normalized)
        else { throw CorePreviewError.invalidResponse }
        self.query = query
        self.opaqueJSON = try JSONSerialization.data(withJSONObject: object, options: [.sortedKeys])
    }

    func matches(_ scope: CorePreviewScope) -> Bool {
        ownerID == scope.ownerID && characterID == scope.characterID && conversationID == scope.conversationID
    }
}

public struct CoreHistorySearchItem: Equatable, Sendable, Identifiable, Encodable {
    public let seq: Int
    public let messageID: String
    public let operation: String
    public let turnID: String
    public let conversationID: String
    public let kind: String
    public let occurredAt: Int?
    public let title: String?
    public let number: Int
    public let state: String
    public let lifecycle: Int
    public let summary: String
    public let target: CoreHistorySearchTarget
    public var id: String { messageID }

    enum CodingKeys: String, CodingKey {
        case seq, messageID = "message_id", operation, turnID = "turn_id", conversationID = "conversation_id"
        case kind, occurredAt = "occurred_at", title, number, state, lifecycle, summary, target
    }

    public func encode(to encoder: Encoder) throws {
        var values = encoder.container(keyedBy: CodingKeys.self)
        try values.encode(seq, forKey: .seq)
        try values.encode(messageID, forKey: .messageID)
        try values.encode(operation, forKey: .operation)
        try values.encode(turnID, forKey: .turnID)
        try values.encode(conversationID, forKey: .conversationID)
        try values.encode(kind, forKey: .kind)
        try values.encode(occurredAt, forKey: .occurredAt)
        try values.encode(title, forKey: .title)
        try values.encode(number, forKey: .number)
        try values.encode(state, forKey: .state)
        try values.encode(lifecycle, forKey: .lifecycle)
        try values.encode(summary, forKey: .summary)
        try values.encode(target, forKey: .target)
    }

    init(object: [String: Any]) throws {
        try CoreHistoryWire.keys(object, ["seq", "message_id", "operation", "turn_id", "conversation_id", "kind",
                                          "occurred_at", "title", "number", "state", "lifecycle", "summary", "target"])
        seq = try CoreHistoryWire.integer(object["seq"], minimum: 1)
        messageID = try CoreHistoryWire.identifier(object["message_id"])
        operation = try CoreHistoryWire.identifier(object["operation"])
        turnID = try CoreHistoryWire.identifier(object["turn_id"])
        conversationID = try CoreHistoryWire.identifier(object["conversation_id"])
        kind = try CoreHistoryWire.identifier(object["kind"])
        state = try CoreHistorySearchWire.lifecycleState(object["state"])
        number = try CoreHistoryWire.integer(object["number"], minimum: 1)
        lifecycle = try CoreHistoryWire.integer(object["lifecycle"], minimum: 1)
        occurredAt = object["occurred_at"] is NSNull ? nil : try CoreHistoryWire.integer(object["occurred_at"], minimum: 1)
        title = try CoreHistoryWire.nullableText(object["title"])
        guard let summary = object["summary"] as? String,
              let value = object["target"] as? [String: Any] else { throw CorePreviewError.invalidResponse }
        target = try .init(opaqueJSON: JSONSerialization.data(withJSONObject: value, options: [.sortedKeys]))
        guard ["user", "assistant"].contains(kind), (title?.unicodeScalars.count ?? 0) <= 80,
              summary.utf8.count <= target.query.utf8.count + 102,
              Data(summary.utf8).range(of: Data(target.query.utf8)) != nil,
              seq == target.seq, messageID == target.messageID, operation == target.operation,
              turnID == target.turnID, conversationID == target.conversationID, lifecycle == target.lifecycle
        else { throw CorePreviewError.invalidResponse }
        self.summary = summary
    }
}

/// One scanned segment, which can legitimately contain no hits and a next cursor.
public struct CoreHistorySearchPage: Equatable, Sendable, Encodable {
    public let items: [CoreHistorySearchItem]
    public let nextCursor: CoreHistorySearchCursor?
    public let asOf: Int
    public let scanned: Int
    public let scannedBytes: Int

    enum CodingKeys: String, CodingKey {
        case items, nextCursor = "next_cursor", asOf = "as_of", scanned, scannedBytes = "scanned_bytes"
    }

    public func encode(to encoder: Encoder) throws {
        var values = encoder.container(keyedBy: CodingKeys.self)
        try values.encode(items, forKey: .items)
        try values.encode(nextCursor, forKey: .nextCursor)
        try values.encode(asOf, forKey: .asOf)
        try values.encode(scanned, forKey: .scanned)
        try values.encode(scannedBytes, forKey: .scannedBytes)
    }

    init(object: [String: Any]) throws {
        try CoreHistoryWire.keys(object, ["items", "next_cursor", "as_of", "scanned", "scanned_bytes"])
        guard try CoreHistoryWire.asciiEncodedSize(object) <= CoreHistoryWire.maximumPageBytes
        else { throw CorePreviewError.responseTooLarge }
        asOf = try CoreHistoryWire.integer(object["as_of"], minimum: 0)
        scanned = try CoreHistoryWire.integer(object["scanned"], minimum: 0)
        scannedBytes = try CoreHistoryWire.integer(object["scanned_bytes"], minimum: 0)
        guard let rows = object["items"] as? [[String: Any]], rows.count <= 20,
              scanned <= 128, scannedBytes <= 256 * 1024, rows.count <= scanned
        else { throw CorePreviewError.invalidResponse }
        items = try rows.map { try CoreHistorySearchItem(object: $0) }
        if object["next_cursor"] is NSNull { nextCursor = nil }
        else {
            guard let cursor = object["next_cursor"] as? [String: Any] else { throw CorePreviewError.invalidResponse }
            nextCursor = try .init(opaqueJSON: JSONSerialization.data(withJSONObject: cursor, options: [.sortedKeys]))
        }
        guard asOf > 0 || (items.isEmpty && nextCursor == nil && scanned == 0 && scannedBytes == 0),
              scanned > 0 || scannedBytes == 0, items.isEmpty || scannedBytes > 0,
              nextCursor == nil || (nextCursor?.asOf == asOf && scanned > 0)
        else { throw CorePreviewError.invalidResponse }
        var previous: Int?
        var messages = Set<String>()
        var turns: [String: String] = [:]
        for item in items {
            guard item.seq <= asOf, previous.map({ item.seq < $0 }) ?? true,
                  messages.insert(item.messageID).inserted, item.target.asOf == asOf,
                  turns[item.operation].map({ $0 == item.turnID }) ?? true
            else { throw CorePreviewError.invalidResponse }
            previous = item.seq
            turns[item.operation] = item.turnID
        }
        if let nextCursor, let last = items.last {
            guard nextCursor.upper < last.seq else { throw CorePreviewError.invalidResponse }
        }
    }

    func validatesRequest(scope: CorePreviewScope, query: String, speaker: CoreHistorySearchSpeaker,
                          cursor: CoreHistorySearchCursor?) -> Bool {
        let binding = items.first?.target
        for item in items {
            guard item.target.matches(scope), CoreHistorySearchQuery.sameBytes(item.target.query, query),
                  speaker == .all || item.kind == speaker.rawValue,
                  item.target.permission == binding?.permission, item.lifecycle == binding?.lifecycle,
                  item.number == items.first?.number, item.state == items.first?.state
            else { return false }
        }
        if let nextCursor {
            guard nextCursor.matches(scope, query: query, speaker: speaker) else { return false }
            if let binding, nextCursor.lifecycle != binding.lifecycle || nextCursor.permission != binding.permission { return false }
        }
        if let cursor {
            guard cursor.matches(scope, query: query, speaker: speaker), asOf == cursor.asOf,
                  items.allSatisfy({ $0.seq <= cursor.upper && $0.lifecycle == cursor.lifecycle
                                      && $0.target.permission == cursor.permission }),
                  nextCursor.map({ $0.follows(cursor) }) ?? true
            else { return false }
        }
        return true
    }
}

public struct CoreHistorySearchEnvelope: Equatable, Sendable {
    public let scope: CorePreviewScope
    public let query: String
    public let speaker: CoreHistorySearchSpeaker
    public let search: CoreHistorySearchPage
    public init(scope: CorePreviewScope, query: String, speaker: CoreHistorySearchSpeaker, search: CoreHistorySearchPage) {
        self.scope = scope; self.query = query; self.speaker = speaker; self.search = search
    }
}

public struct CoreHistoryLocation: Equatable, Sendable, Encodable {
    public let page: CoreHistoryPage
    public let state: String
    public let characterState: String

    enum CodingKeys: String, CodingKey { case page, state, characterState = "character_state" }

    init(object: [String: Any]) throws {
        try CoreHistoryWire.keys(object, ["page", "state", "character_state"])
        guard let value = object["page"] as? [String: Any] else { throw CorePreviewError.invalidResponse }
        page = try .init(object: value)
        state = try CoreHistorySearchWire.lifecycleState(object["state"])
        characterState = try CoreHistorySearchWire.lifecycleState(object["character_state"])
    }

    func validatesRequest(scope: CorePreviewScope, target: CoreHistorySearchTarget, cursor: CoreHistoryCursor?) -> Bool {
        guard target.matches(scope), page.matches(scope), page.lifecycle == target.lifecycle,
              page.permission == target.permission, target.seq <= page.asOf, page.asOf <= target.asOf, !page.items.isEmpty
        else { return false }
        if let cursor { return page.validatesRequest(cursor: cursor) }
        guard let original = page.items.first(where: { $0.seq == target.seq }),
              original.messageID == target.messageID, original.operation == target.operation,
              original.turnID == target.turnID, ["user", "assistant"].contains(original.kind)
        else { return false }
        return original.contentOmitted || original.content.map {
            Data($0.utf8).range(of: Data(target.query.utf8)) != nil
        } == true
    }
}

public struct CoreHistoryLocationEnvelope: Equatable, Sendable {
    public let scope: CorePreviewScope
    public let location: CoreHistoryLocation
    public init(scope: CorePreviewScope, location: CoreHistoryLocation) { self.scope = scope; self.location = location }
}

enum CoreHistorySearchWire {
    static func digest(_ value: Any?) throws -> String {
        guard let text = value as? String, text.utf8.count == 64,
              text.utf8.allSatisfy({ (48...57).contains($0) || (97...102).contains($0) })
        else { throw CorePreviewError.invalidResponse }
        return text
    }

    static func lifecycleState(_ value: Any?) throws -> String {
        guard let text = value as? String, ["active", "archived"].contains(text) else { throw CorePreviewError.invalidResponse }
        return text
    }

    static func decodeSearch(_ data: Data, scope: CorePreviewScope, query: String,
                             speaker: CoreHistorySearchSpeaker, cursor: CoreHistorySearchCursor?) throws -> CoreHistorySearchEnvelope {
        let object = try envelope(data, fields: ["query", "speaker", "search"], scope: scope)
        guard let echoed = object["query"] as? String, CoreHistorySearchQuery.sameBytes(echoed, query),
              object["speaker"] as? String == speaker.rawValue, let value = object["search"] as? [String: Any]
        else { throw CorePreviewError.invalidResponse }
        let page = try CoreHistorySearchPage(object: value)
        guard page.validatesRequest(scope: scope, query: query, speaker: speaker, cursor: cursor)
        else { throw CorePreviewError.invalidResponse }
        return .init(scope: scope, query: echoed, speaker: speaker, search: page)
    }

    static func decodeLocation(_ data: Data, scope: CorePreviewScope, target: CoreHistorySearchTarget,
                               cursor: CoreHistoryCursor?) throws -> CoreHistoryLocationEnvelope {
        let object = try envelope(data, fields: ["location"], scope: scope)
        guard let value = object["location"] as? [String: Any] else { throw CorePreviewError.invalidResponse }
        let location = try CoreHistoryLocation(object: value)
        guard location.validatesRequest(scope: scope, target: target, cursor: cursor)
        else { throw CorePreviewError.invalidResponse }
        return .init(scope: scope, location: location)
    }

    private static func envelope(_ data: Data, fields: Set<String>, scope: CorePreviewScope) throws -> [String: Any] {
        guard data.count <= CorePreviewWire.maximumBytes else { throw CorePreviewError.responseTooLarge }
        let object = try CoreHistoryWire.object(data)
        try CoreHistoryWire.keys(object, CoreHistoryWire.envelopeKeys.union(fields))
        guard scope.valid, try CoreHistoryWire.integer(object["protocol"], minimum: 1) == 1
        else { throw CorePreviewError.invalidResponse }
        guard object["bridge_id"] as? String == scope.bridgeID,
              object["core_generation"] as? String == scope.coreGeneration,
              object["owner_id"] as? String == scope.ownerID,
              object["character_id"] as? String == scope.characterID,
              object["conversation_id"] as? String == scope.conversationID
        else { throw CorePreviewError.server(status: 502, code: "core_identity_mismatch") }
        return object
    }
}
