import CryptoKit
import CoreFoundation
import Foundation

/// Signed opaque cursor issued by `/ios14/sync-snapshot` or `/ios14/sync-page`.
public struct CoreSyncCursor: Equatable, Sendable {
    public static let streamScope = "character_sync_v1"

    public let version: Int
    public let ownerID: String
    public let characterID: String
    public let pairingID: String
    public let streamScope: String
    public let coreGeneration: String
    public let permissionVersion: Int
    public let sequenceNo: Int
    public let deletionWatermark: Int
    public let signature: String
    public let opaqueJSON: Data

    public init(opaqueJSON: Data) throws {
        guard opaqueJSON.count <= 8_192 else { throw CorePreviewError.invalidResponse }
        let object = try CoreHistoryWire.object(opaqueJSON)
        try CoreHistoryWire.keys(
            object,
            [
                "version", "owner_id", "character_id", "pairing_id", "stream_scope",
                "core_generation", "permission_version", "seq", "deletion_watermark", "signature",
            ])
        version = try CoreHistoryWire.integer(object["version"], minimum: 1)
        ownerID = try CoreHistoryWire.identifier(object["owner_id"])
        characterID = try CoreHistoryWire.identifier(object["character_id"])
        pairingID = try CoreHistoryWire.identifier(object["pairing_id"])
        coreGeneration = try CoreHistoryWire.identifier(object["core_generation"])
        permissionVersion = try CoreHistoryWire.integer(object["permission_version"], minimum: 1)
        sequenceNo = try CoreHistoryWire.integer(object["seq"], minimum: 0)
        deletionWatermark = try CoreHistoryWire.integer(object["deletion_watermark"], minimum: 0)
        guard version == 1,
            pairingID.utf8.count <= 64,
            let scopeValue = object["stream_scope"] as? String, scopeValue == Self.streamScope,
            let sig = object["signature"] as? String, CoreSyncWire.isHex64(sig)
        else { throw CorePreviewError.invalidResponse }
        streamScope = scopeValue
        signature = sig
        self.opaqueJSON = try JSONSerialization.data(withJSONObject: object, options: [.sortedKeys])
    }

    public func matches(scope: CorePreviewScope, pairingID: String) -> Bool {
        ownerID == scope.ownerID && characterID == scope.characterID && self.pairingID == pairingID
    }
}

public struct CoreSyncLocalProgress: Equatable, Sendable {
    public let confirmedSeq: Int
    public let stateDigest: String

    public init(confirmedSeq: Int, stateDigest: String) throws {
        guard confirmedSeq >= 0, CoreSyncWire.isHex64(stateDigest) else {
            throw CorePreviewError.invalidResponse
        }
        self.confirmedSeq = confirmedSeq
        self.stateDigest = stateDigest
    }

    var jsonObject: [String: Any] {
        ["confirmed_seq": confirmedSeq, "state_digest": stateDigest]
    }
}

public struct CoreSyncConversationRecord: Equatable, Sendable, Identifiable {
    public let conversationID: String
    public let state: String
    public let version: Int
    public let createdAt: Int
    public var id: String { conversationID }
}

public struct CoreSyncHistoryRecord: Equatable, Sendable, Identifiable {
    public let seq: Int
    public let conversationID: String
    public let operation: String
    public let turnID: String
    public let kind: String
    public let state: String?
    public let content: String?
    public var id: Int { seq }
}

public struct CoreSyncMemoryRecord: Equatable, Sendable, Identifiable {
    public let memoryID: String
    public let version: Int
    public let memoryType: String
    public let topic: String
    public let content: String
    public let permissionVersion: Int
    public var id: String { memoryID }
}

public struct CoreSyncTombstoneRecord: Equatable, Sendable, Identifiable {
    public let memoryID: String
    public let tombstoneSeq: Int
    public let createdAt: Int
    public var id: String { memoryID }
}

public enum CoreSyncEventPayload: Equatable, Sendable {
    case conversationUpsert(CoreSyncConversationRecord)
    case historyAppend(CoreSyncHistoryRecord)
    case memoryUpsert(CoreSyncMemoryRecord)
    case memoryDeleted(CoreSyncTombstoneRecord)
}

public struct CoreSyncEvent: Equatable, Sendable, Identifiable {
    public let sequenceNo: Int
    public let eventID: String
    public let eventType: String
    public let entityKind: String
    public let entityID: String
    public let entityVersion: Int
    public let payload: CoreSyncEventPayload
    public let payloadHash: String
    public var id: String { eventID }
}

public struct CoreSyncSnapshot: Equatable, Sendable {
    public let ownerID: String
    public let characterID: String
    public let pairingID: String
    public let coreGeneration: String
    public let permissionVersion: Int
    public let capturedSeq: Int
    public let deletionWatermark: Int
    public let conversations: [CoreSyncConversationRecord]
    public let history: [CoreSyncHistoryRecord]
    public let memories: [CoreSyncMemoryRecord]
    public let tombstones: [CoreSyncTombstoneRecord]
    public let nextCursor: CoreSyncCursor
    public let stateDigest: String
}

public struct CoreSyncPage: Equatable, Sendable {
    public let pairingID: String
    public let permissionVersion: Int
    public let fromSeq: Int
    public let capturedSeq: Int
    public let deletionWatermark: Int
    public let items: [CoreSyncEvent]
    public let hasMore: Bool
    public let nextCursor: CoreSyncCursor
}

public struct CoreSyncAckReceipt: Equatable, Sendable {
    public let pairingID: String
    public let confirmedSeq: Int
    public let stateDigest: String
    public let status: String
}

/// Atomic value-type receiver projection enforcing D25/D29/D31 invariants.
public struct CoreSyncReceiverProjection: Equatable, Sendable {
    public private(set) var conversations: [String: CoreSyncConversationRecord] = [:]
    public private(set) var history: [Int: CoreSyncHistoryRecord] = [:]
    public private(set) var memories: [String: CoreSyncMemoryRecord] = [:]
    public private(set) var tombstones: [String: CoreSyncTombstoneRecord] = [:]
    public private(set) var seenEventHashes: [String: String] = [:]
    public private(set) var confirmedSeq: Int = 0
    public private(set) var cursor: CoreSyncCursor?

    public init() {}

    public func computeStateDigest() -> String {
        var lines: [String] = []
        for conv in conversations.values.sorted(by: { $0.conversationID < $1.conversationID }) {
            lines.append("C:\(conv.conversationID):\(conv.version):\(conv.state)")
        }
        for item in history.values.sorted(by: { $0.seq < $1.seq }) {
            let st = item.state ?? "-"
            let chash = item.content.map(CoreSyncWire.sha256UTF8) ?? "-"
            lines.append(
                "H:\(item.seq):\(item.conversationID):\(item.operation):\(item.turnID):\(item.kind):\(st):\(chash)")
        }
        for mem in memories.values.sorted(by: { $0.memoryID < $1.memoryID }) where tombstones[mem.memoryID] == nil {
            let thash = CoreSyncWire.sha256UTF8(mem.topic)
            let chash = CoreSyncWire.sha256UTF8(mem.content)
            lines.append(
                "M:\(mem.memoryID):\(mem.version):\(mem.memoryType):\(mem.permissionVersion):\(thash):\(chash)")
        }
        for tomb in tombstones.values.sorted(by: { $0.memoryID < $1.memoryID }) {
            lines.append("T:\(tomb.memoryID):\(tomb.tombstoneSeq)")
        }
        return CoreSyncWire.sha256UTF8(lines.joined(separator: "\n"))
    }

    public func localProgress() throws -> CoreSyncLocalProgress? {
        guard cursor != nil else { return nil }
        return try CoreSyncLocalProgress(confirmedSeq: confirmedSeq, stateDigest: computeStateDigest())
    }

    /// Atomically replaces the projection only if the snapshot digest matches.
    public mutating func applySnapshot(_ snapshot: CoreSyncSnapshot, scope: CorePreviewScope, pairingID: String) throws {
        guard snapshot.ownerID == scope.ownerID,
            snapshot.characterID == scope.characterID,
            snapshot.pairingID == pairingID,
            snapshot.nextCursor.matches(scope: scope, pairingID: pairingID),
            snapshot.nextCursor.sequenceNo == snapshot.capturedSeq
        else { throw CorePreviewError.invalidResponse }

        var next = CoreSyncReceiverProjection()
        for conv in snapshot.conversations {
            guard next.conversations[conv.conversationID] == nil else { throw CorePreviewError.invalidResponse }
            next.conversations[conv.conversationID] = conv
        }
        for item in snapshot.history {
            guard next.history[item.seq] == nil else { throw CorePreviewError.invalidResponse }
            next.history[item.seq] = item
        }
        for tomb in snapshot.tombstones {
            guard next.tombstones[tomb.memoryID] == nil else { throw CorePreviewError.invalidResponse }
            next.tombstones[tomb.memoryID] = tomb
        }
        for mem in snapshot.memories where next.tombstones[mem.memoryID] == nil {
            guard next.memories[mem.memoryID] == nil else { throw CorePreviewError.invalidResponse }
            next.memories[mem.memoryID] = mem
        }
        next.confirmedSeq = snapshot.capturedSeq
        next.cursor = snapshot.nextCursor
        guard next.computeStateDigest() == snapshot.stateDigest else {
            throw CorePreviewError.invalidResponse
        }
        self = next
    }

    /// Atomically applies a page of events, dedup ledger, and cursor; rolls back on any fault.
    public mutating func applyPage(_ page: CoreSyncPage, scope: CorePreviewScope, pairingID: String) throws {
        guard let currentCursor = cursor,
            currentCursor.matches(scope: scope, pairingID: pairingID),
            page.pairingID == pairingID,
            page.fromSeq == confirmedSeq,
            page.nextCursor.matches(scope: scope, pairingID: pairingID)
        else { throw CorePreviewError.invalidResponse }

        var next = self
        for event in page.items {
            guard CoreSyncWire.payloadSHA256(event.payload) == event.payloadHash else {
                throw CorePreviewError.invalidResponse
            }
            if let priorHash = next.seenEventHashes[event.eventID] {
                guard priorHash == event.payloadHash else { throw CorePreviewError.invalidResponse }
                continue
            }
            guard event.sequenceNo == next.confirmedSeq + 1 else {
                throw CorePreviewError.invalidResponse
            }
            switch event.payload {
            case .conversationUpsert(let conv):
                guard event.entityKind == "conversation", event.entityID == conv.conversationID,
                    event.entityVersion == conv.version
                else { throw CorePreviewError.invalidResponse }
                if let existing = next.conversations[conv.conversationID] {
                    if conv.version >= existing.version {
                        next.conversations[conv.conversationID] = conv
                    }
                } else {
                    next.conversations[conv.conversationID] = conv
                }
            case .historyAppend(let item):
                guard event.entityKind == "history", event.entityID == String(item.seq) else {
                    throw CorePreviewError.invalidResponse
                }
                next.history[item.seq] = item
            case .memoryUpsert(let mem):
                guard event.entityKind == "memory", event.entityID == mem.memoryID,
                    event.entityVersion == mem.version
                else { throw CorePreviewError.invalidResponse }
                if next.tombstones[mem.memoryID] == nil {
                    if let existing = next.memories[mem.memoryID] {
                        if mem.version >= existing.version {
                            next.memories[mem.memoryID] = mem
                        }
                    } else {
                        next.memories[mem.memoryID] = mem
                    }
                }
            case .memoryDeleted(let tomb):
                guard event.entityKind == "memory", event.entityID == tomb.memoryID,
                    event.entityVersion == tomb.tombstoneSeq
                else { throw CorePreviewError.invalidResponse }
                next.memories.removeValue(forKey: tomb.memoryID)
                next.tombstones[tomb.memoryID] = tomb
            }
            next.seenEventHashes[event.eventID] = event.payloadHash
            next.confirmedSeq = event.sequenceNo
        }
        guard page.nextCursor.sequenceNo == next.confirmedSeq else {
            throw CorePreviewError.invalidResponse
        }
        next.cursor = page.nextCursor
        self = next
    }
}

enum CoreSyncWire {
    static let allowedHistoryKinds: Set<String> = ["user", "assistant", "tool_call", "tool_result", "terminal"]
    static let allowedMemoryTypes: Set<String> = ["fact", "summary", "reflection", "model"]

    static func isHex64(_ value: String) -> Bool {
        value.utf8.count == 64 && value.utf8.allSatisfy { (48...57).contains($0) || (97...102).contains($0) }
    }

    static func sha256UTF8(_ text: String) -> String {
        let digest = SHA256.hash(data: Data(text.utf8))
        return digest.map { String(format: "%02x", $0) }.joined()
    }

    /// Produces exact Python `json.dumps(..., ensure_ascii=True, sort_keys=True, separators=(",", ":"))` bytes.
    static func canonicalPythonASCIIJSON(_ object: [String: Any]) -> Data {
        func encodeScalar(_ text: String) -> String {
            var out = "\""
            for scalar in text.unicodeScalars {
                let v = scalar.value
                switch v {
                case 0x22: out += "\\\""
                case 0x5C: out += "\\\\"
                case 0x08: out += "\\b"
                case 0x0C: out += "\\f"
                case 0x0A: out += "\\n"
                case 0x0D: out += "\\r"
                case 0x09: out += "\\t"
                case 0x20...0x7E: out.unicodeScalars.append(scalar)
                case 0x00...0xFFFF:
                    out += String(format: "\\u%04x", v)
                default:
                    let adjusted = v - 0x10000
                    let high = 0xD800 + (adjusted >> 10)
                    let low = 0xDC00 + (adjusted & 0x3FF)
                    out += String(format: "\\u%04x\\u%04x", high, low)
                }
            }
            out += "\""
            return out
        }

        func encodeValue(_ value: Any) -> String {
            if value is NSNull { return "null" }
            if let str = value as? String { return encodeScalar(str) }
            if let num = value as? NSNumber {
                if CFGetTypeID(num) == CFBooleanGetTypeID() {
                    return num.boolValue ? "true" : "false"
                }
                return num.stringValue
            }
            if let dict = value as? [String: Any] {
                let parts = dict.keys.sorted().map { key in
                    "\(encodeScalar(key)):\(encodeValue(dict[key]!))"
                }
                return "{\(parts.joined(separator: ","))}"
            }
            return "null"
        }

        return Data(encodeValue(object).utf8)
    }

    static func payloadSHA256(_ payload: CoreSyncEventPayload) -> String {
        let raw: [String: Any]
        switch payload {
        case .conversationUpsert(let conv):
            raw = [
                "conversation_id": conv.conversationID,
                "created_at": conv.createdAt,
                "state": conv.state,
                "version": conv.version,
            ]
        case .historyAppend(let item):
            raw = [
                "content": item.content as Any? ?? NSNull(),
                "conversation_id": item.conversationID,
                "kind": item.kind,
                "operation": item.operation,
                "seq": item.seq,
                "state": item.state as Any? ?? NSNull(),
                "turn_id": item.turnID,
            ]
        case .memoryUpsert(let mem):
            raw = [
                "content": mem.content,
                "memory_id": mem.memoryID,
                "memory_type": mem.memoryType,
                "permission_version": mem.permissionVersion,
                "topic": mem.topic,
                "version": mem.version,
            ]
        case .memoryDeleted(let tomb):
            raw = [
                "created_at": tomb.createdAt,
                "memory_id": tomb.memoryID,
                "tombstone_seq": tomb.tombstoneSeq,
            ]
        }
        let digest = SHA256.hash(data: canonicalPythonASCIIJSON(raw))
        return digest.map { String(format: "%02x", $0) }.joined()
    }

    static func decodeConversation(_ obj: [String: Any]) throws -> CoreSyncConversationRecord {
        try CoreHistoryWire.keys(obj, ["conversation_id", "state", "version", "created_at"])
        let cid = try CoreHistoryWire.identifier(obj["conversation_id"])
        let state = try CoreHistoryWire.identifier(obj["state"])
        guard ["active", "archived"].contains(state) else { throw CorePreviewError.invalidResponse }
        let version = try CoreHistoryWire.integer(obj["version"], minimum: 1)
        let createdAt = try CoreHistoryWire.integer(obj["created_at"], minimum: 0)
        return .init(conversationID: cid, state: state, version: version, createdAt: createdAt)
    }

    static func decodeHistory(_ obj: [String: Any]) throws -> CoreSyncHistoryRecord {
        try CoreHistoryWire.keys(obj, ["seq", "conversation_id", "operation", "turn_id", "kind", "state", "content"])
        let seq = try CoreHistoryWire.integer(obj["seq"], minimum: 1)
        let cid = try CoreHistoryWire.identifier(obj["conversation_id"])
        let op = try CoreHistoryWire.identifier(obj["operation"])
        let tid = try CoreHistoryWire.identifier(obj["turn_id"])
        let kind = try CoreHistoryWire.identifier(obj["kind"])
        guard allowedHistoryKinds.contains(kind) else { throw CorePreviewError.invalidResponse }
        let state = try CoreHistoryWire.nullableIdentifier(obj["state"])
        let content = try CoreHistoryWire.nullableText(obj["content"])
        return .init(seq: seq, conversationID: cid, operation: op, turnID: tid, kind: kind, state: state, content: content)
    }

    static func decodeMemory(_ obj: [String: Any]) throws -> CoreSyncMemoryRecord {
        try CoreHistoryWire.keys(obj, ["memory_id", "version", "memory_type", "topic", "content", "permission_version"])
        let mid = try CoreHistoryWire.identifier(obj["memory_id"])
        let ver = try CoreHistoryWire.integer(obj["version"], minimum: 1)
        let mtype = try CoreHistoryWire.identifier(obj["memory_type"])
        guard allowedMemoryTypes.contains(mtype),
            let topic = obj["topic"] as? String, topic.unicodeScalars.count <= 256,
            let content = obj["content"] as? String, content.unicodeScalars.count <= 4_000
        else { throw CorePreviewError.invalidResponse }
        let pver = try CoreHistoryWire.integer(obj["permission_version"], minimum: 1)
        return .init(memoryID: mid, version: ver, memoryType: mtype, topic: topic, content: content, permissionVersion: pver)
    }

    static func decodeTombstone(_ obj: [String: Any]) throws -> CoreSyncTombstoneRecord {
        try CoreHistoryWire.keys(obj, ["memory_id", "tombstone_seq", "created_at"])
        let mid = try CoreHistoryWire.identifier(obj["memory_id"])
        let tseq = try CoreHistoryWire.integer(obj["tombstone_seq"], minimum: 1)
        let createdAt = try CoreHistoryWire.integer(obj["created_at"], minimum: 0)
        return .init(memoryID: mid, tombstoneSeq: tseq, createdAt: createdAt)
    }

    static func decodeEvent(_ obj: [String: Any]) throws -> CoreSyncEvent {
        try CoreHistoryWire.keys(
            obj,
            [
                "sequence_no", "event_id", "event_type", "entity_kind",
                "entity_id", "entity_version", "payload", "payload_hash",
            ])
        let seq = try CoreHistoryWire.integer(obj["sequence_no"], minimum: 1)
        let eid = try CoreHistoryWire.identifier(obj["event_id"])
        guard let etype = obj["event_type"] as? String,
            let ekind = obj["entity_kind"] as? String,
            let entityID = obj["entity_id"] as? String, CorePreviewConfiguration.safeIdentifier(entityID),
            let rawPayload = obj["payload"] as? [String: Any],
            let phash = obj["payload_hash"] as? String, isHex64(phash)
        else { throw CorePreviewError.invalidResponse }
        let ever = try CoreHistoryWire.integer(obj["entity_version"], minimum: 1)

        let payload: CoreSyncEventPayload
        switch etype {
        case "conversation.upsert":
            payload = .conversationUpsert(try decodeConversation(rawPayload))
        case "history.append":
            payload = .historyAppend(try decodeHistory(rawPayload))
        case "memory.upsert":
            payload = .memoryUpsert(try decodeMemory(rawPayload))
        case "memory.deleted":
            payload = .memoryDeleted(try decodeTombstone(rawPayload))
        default:
            throw CorePreviewError.invalidResponse
        }
        let event = CoreSyncEvent(
            sequenceNo: seq,
            eventID: eid,
            eventType: etype,
            entityKind: ekind,
            entityID: entityID,
            entityVersion: ever,
            payload: payload,
            payloadHash: phash)
        guard payloadSHA256(payload) == phash else { throw CorePreviewError.invalidResponse }
        return event
    }

    static func decodeSnapshot(_ data: Data, scope: CorePreviewScope) throws -> CoreSyncSnapshot {
        guard data.count <= CorePreviewWire.maximumBytes else { throw CorePreviewError.responseTooLarge }
        let root = try CoreHistoryWire.object(data)
        try CoreHistoryWire.keys(root, CoreHistoryWire.envelopeKeys.union(["snapshot"]))
        guard scope.valid, try CoreHistoryWire.integer(root["protocol"], minimum: 1) == 1,
            root["bridge_id"] as? String == scope.bridgeID,
            root["core_generation"] as? String == scope.coreGeneration,
            root["owner_id"] as? String == scope.ownerID,
            root["character_id"] as? String == scope.characterID,
            root["conversation_id"] as? String == scope.conversationID,
            let snap = root["snapshot"] as? [String: Any]
        else { throw CorePreviewError.invalidResponse }

        try CoreHistoryWire.keys(
            snap,
            [
                "owner_id", "character_id", "pairing_id", "core_generation", "permission_version",
                "captured_seq", "deletion_watermark", "conversations", "history", "memories",
                "tombstones", "next_cursor", "state_digest",
            ])
        let ownerID = try CoreHistoryWire.identifier(snap["owner_id"])
        let characterID = try CoreHistoryWire.identifier(snap["character_id"])
        let pairingID = try CoreHistoryWire.identifier(snap["pairing_id"])
        let generation = try CoreHistoryWire.identifier(snap["core_generation"])
        let perm = try CoreHistoryWire.integer(snap["permission_version"], minimum: 1)
        let captured = try CoreHistoryWire.integer(snap["captured_seq"], minimum: 0)
        let watermark = try CoreHistoryWire.integer(snap["deletion_watermark"], minimum: 0)
        guard let rawConvs = snap["conversations"] as? [[String: Any]],
            let rawHist = snap["history"] as? [[String: Any]],
            let rawMems = snap["memories"] as? [[String: Any]],
            let rawTombs = snap["tombstones"] as? [[String: Any]],
            let rawCursor = snap["next_cursor"] as? [String: Any],
            let digest = snap["state_digest"] as? String, isHex64(digest)
        else { throw CorePreviewError.invalidResponse }

        let cursorData = try JSONSerialization.data(withJSONObject: rawCursor, options: [.sortedKeys])
        let nextCursor = try CoreSyncCursor(opaqueJSON: cursorData)
        return CoreSyncSnapshot(
            ownerID: ownerID,
            characterID: characterID,
            pairingID: pairingID,
            coreGeneration: generation,
            permissionVersion: perm,
            capturedSeq: captured,
            deletionWatermark: watermark,
            conversations: try rawConvs.map(decodeConversation),
            history: try rawHist.map(decodeHistory),
            memories: try rawMems.map(decodeMemory),
            tombstones: try rawTombs.map(decodeTombstone),
            nextCursor: nextCursor,
            stateDigest: digest)
    }

    static func decodePage(_ data: Data, scope: CorePreviewScope) throws -> CoreSyncPage {
        guard data.count <= CorePreviewWire.maximumBytes else { throw CorePreviewError.responseTooLarge }
        let root = try CoreHistoryWire.object(data)
        try CoreHistoryWire.keys(root, CoreHistoryWire.envelopeKeys.union(["page"]))
        guard scope.valid, try CoreHistoryWire.integer(root["protocol"], minimum: 1) == 1,
            root["bridge_id"] as? String == scope.bridgeID,
            root["core_generation"] as? String == scope.coreGeneration,
            root["owner_id"] as? String == scope.ownerID,
            root["character_id"] as? String == scope.characterID,
            root["conversation_id"] as? String == scope.conversationID,
            let pg = root["page"] as? [String: Any]
        else { throw CorePreviewError.invalidResponse }

        try CoreHistoryWire.keys(
            pg,
            [
                "pairing_id", "permission_version", "from_seq", "captured_seq",
                "deletion_watermark", "items", "has_more", "next_cursor",
            ])
        let pairingID = try CoreHistoryWire.identifier(pg["pairing_id"])
        let perm = try CoreHistoryWire.integer(pg["permission_version"], minimum: 1)
        let fromSeq = try CoreHistoryWire.integer(pg["from_seq"], minimum: 0)
        let captured = try CoreHistoryWire.integer(pg["captured_seq"], minimum: 0)
        let watermark = try CoreHistoryWire.integer(pg["deletion_watermark"], minimum: 0)
        guard let rawItems = pg["items"] as? [[String: Any]], rawItems.count <= 32,
            let hasMoreNum = pg["has_more"] as? NSNumber, CFGetTypeID(hasMoreNum) == CFBooleanGetTypeID(),
            let rawCursor = pg["next_cursor"] as? [String: Any]
        else { throw CorePreviewError.invalidResponse }

        let cursorData = try JSONSerialization.data(withJSONObject: rawCursor, options: [.sortedKeys])
        let nextCursor = try CoreSyncCursor(opaqueJSON: cursorData)
        return CoreSyncPage(
            pairingID: pairingID,
            permissionVersion: perm,
            fromSeq: fromSeq,
            capturedSeq: captured,
            deletionWatermark: watermark,
            items: try rawItems.map(decodeEvent),
            hasMore: hasMoreNum.boolValue,
            nextCursor: nextCursor)
    }

    static func decodeAck(_ data: Data, scope: CorePreviewScope) throws -> CoreSyncAckReceipt {
        guard data.count <= CorePreviewWire.maximumBytes else { throw CorePreviewError.responseTooLarge }
        let root = try CoreHistoryWire.object(data)
        try CoreHistoryWire.keys(root, CoreHistoryWire.envelopeKeys.union(["ack"]))
        guard scope.valid, try CoreHistoryWire.integer(root["protocol"], minimum: 1) == 1,
            root["bridge_id"] as? String == scope.bridgeID,
            root["core_generation"] as? String == scope.coreGeneration,
            root["owner_id"] as? String == scope.ownerID,
            root["character_id"] as? String == scope.characterID,
            root["conversation_id"] as? String == scope.conversationID,
            let ack = root["ack"] as? [String: Any]
        else { throw CorePreviewError.invalidResponse }

        try CoreHistoryWire.keys(ack, ["pairing_id", "confirmed_seq", "state_digest", "status"])
        let pairingID = try CoreHistoryWire.identifier(ack["pairing_id"])
        let seq = try CoreHistoryWire.integer(ack["confirmed_seq"], minimum: 0)
        guard let digest = ack["state_digest"] as? String, isHex64(digest),
            let status = ack["status"] as? String, ["initialized", "confirmed", "advanced"].contains(status)
        else { throw CorePreviewError.invalidResponse }
        return CoreSyncAckReceipt(pairingID: pairingID, confirmedSeq: seq, stateDigest: digest, status: status)
    }
}
