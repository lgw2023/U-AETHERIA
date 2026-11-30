import Foundation

/// DTOs for IOS-03's local compatibility fixtures, not a production transport.
/// REST shapes follow the current OpenAPI draft. Stream shapes are candidates
/// from websocket.md (OD-023); their local sequence policy is not a wire freeze.
public enum DialoguePreviewContracts {
    public struct SubmitBody: Codable, Equatable, Sendable {
        public let text: String
        public let clientDeviceID: String
        public let conversationID: String?
        public let expectedGeneration: Int?

        private enum CodingKeys: String, CodingKey {
            case text, clientDeviceID = "client_device_id"
            case conversationID = "conversation_id", expectedGeneration = "expected_generation"
        }

        public init(text: String, clientDeviceID: String, conversationID: String? = nil,
                    expectedGeneration: Int? = nil) throws {
            guard text.unicodeScalars.count <= 20_000,
                  expectedGeneration.map({ $0 >= 0 }) ?? true else {
                throw InvalidValue.outsideDraftContract
            }
            self.text = text
            self.clientDeviceID = clientDeviceID
            self.conversationID = conversationID
            self.expectedGeneration = expectedGeneration
        }

        public init(from decoder: Decoder) throws {
            let fields = try decoder.container(keyedBy: CodingKeys.self)
            try self.init(text: fields.decode(String.self, forKey: .text),
                          clientDeviceID: fields.decode(String.self, forKey: .clientDeviceID),
                          conversationID: DialoguePreviewContracts.optional(String.self, .conversationID, in: fields),
                          expectedGeneration: DialoguePreviewContracts.optional(Int.self, .expectedGeneration, in: fields))
        }
    }

    public struct Accepted: Decodable, Equatable, Sendable {
        public enum Status: String, Decodable, Sendable { case accepted, queued }
        public let requestID: String
        public let turnID: String
        public let status: Status

        private enum CodingKeys: String, CodingKey {
            case requestID = "request_id", turnID = "turn_id", status
        }
    }

    public struct CancelBody: Codable, Equatable, Sendable {
        public let expectedGeneration: Int
        public let reason: String?

        private enum CodingKeys: String, CodingKey {
            case expectedGeneration = "expected_generation", reason
        }

        public init(expectedGeneration: Int, reason: String? = nil) throws {
            guard expectedGeneration >= 0, reason.map({ $0.unicodeScalars.count <= 160 }) ?? true else {
                throw InvalidValue.outsideDraftContract
            }
            self.expectedGeneration = expectedGeneration
            self.reason = reason
        }

        public init(from decoder: Decoder) throws {
            try DialoguePreviewContracts.rejectUnexpectedKeys(decoder, allowed: ["expected_generation", "reason"])
            let fields = try decoder.container(keyedBy: CodingKeys.self)
            try self.init(expectedGeneration: fields.decode(Int.self, forKey: .expectedGeneration),
                          reason: DialoguePreviewContracts.optional(String.self, .reason, in: fields))
        }
    }

    public struct Operation: Decodable, Equatable, Sendable {
        public enum Status: String, Decodable, Sendable {
            case accepted, running, completed, failed, unknown, cancelled
        }
        public let operationID: String
        public let status: Status
        public let createdAt: String
        public let updatedAt: String
        public let completedAt: String?
        public let resultResourceType: String?
        public let resultResourceID: String?
        public let errorCode: String?

        private enum CodingKeys: String, CodingKey {
            case operationID = "operation_id", status, createdAt = "created_at"
            case updatedAt = "updated_at", completedAt = "completed_at"
            case resultResourceType = "result_resource_type", resultResourceID = "result_resource_id"
            case errorCode = "error_code"
        }

        public init(from decoder: Decoder) throws {
            try DialoguePreviewContracts.rejectUnexpectedKeys(decoder, allowed: ["operation_id", "status", "created_at", "updated_at",
                                                       "completed_at", "result_resource_type", "result_resource_id", "error_code"])
            let fields = try decoder.container(keyedBy: CodingKeys.self)
            operationID = try fields.decode(String.self, forKey: .operationID)
            status = try fields.decode(Status.self, forKey: .status)
            createdAt = try fields.decode(String.self, forKey: .createdAt)
            updatedAt = try fields.decode(String.self, forKey: .updatedAt)
            completedAt = try DialoguePreviewContracts.optional(String.self, .completedAt, in: fields)
            resultResourceType = try DialoguePreviewContracts.optional(String.self, .resultResourceType, in: fields)
            resultResourceID = try DialoguePreviewContracts.optional(String.self, .resultResourceID, in: fields)
            errorCode = try DialoguePreviewContracts.optional(String.self, .errorCode, in: fields)
        }
    }

    public struct Message: Decodable, Equatable, Sendable {
        public enum Role: String, Decodable, Sendable { case user, assistant, tool, system }
        public enum ContentStatus: String, Decodable, Sendable { case streaming, committed, interrupted, failed }
        public let messageID: String
        public let actorID: String
        public let role: Role
        public let content: String?
        public let contentStatus: ContentStatus
        public let sequenceNumber: Int
        public let createdAt: String
        public let visibilityScope: String?

        private enum CodingKeys: String, CodingKey {
            case messageID = "message_id", actorID = "actor_id", role, content
            case contentStatus = "content_status", sequenceNumber = "sequence_no"
            case createdAt = "created_at", visibilityScope = "visibility_scope"
        }

        public init(from decoder: Decoder) throws {
            try DialoguePreviewContracts.rejectUnexpectedKeys(decoder, allowed: ["message_id", "actor_id", "role", "content", "content_status",
                                                       "sequence_no", "created_at", "visibility_scope"])
            let fields = try decoder.container(keyedBy: CodingKeys.self)
            messageID = try fields.decode(String.self, forKey: .messageID)
            actorID = try fields.decode(String.self, forKey: .actorID)
            role = try fields.decode(Role.self, forKey: .role)
            content = try DialoguePreviewContracts.optional(String.self, .content, in: fields)
            contentStatus = try fields.decode(ContentStatus.self, forKey: .contentStatus)
            sequenceNumber = try fields.decode(Int.self, forKey: .sequenceNumber)
            guard sequenceNumber >= 0 else { throw InvalidValue.outsideDraftContract }
            createdAt = try fields.decode(String.self, forKey: .createdAt)
            visibilityScope = try DialoguePreviewContracts.optional(String.self, .visibilityScope, in: fields)
        }
    }

    public struct TurnSnapshot: Decodable, Equatable, Sendable {
        public let turnID: String
        /// The current GET turn schema has no enum. Future statuses remain data
        /// for the local state machine to reconcile, never implicit completion.
        public let status: String
        public let messages: [Message]?

        private enum CodingKeys: String, CodingKey { case turnID = "turn_id", status, messages }

        public init(from decoder: Decoder) throws {
            let fields = try decoder.container(keyedBy: CodingKeys.self)
            turnID = try fields.decode(String.self, forKey: .turnID)
            status = try fields.decode(String.self, forKey: .status)
            messages = try DialoguePreviewContracts.optional([Message].self, .messages, in: fields)
        }
    }

    /// Candidate payload only. Sequence starts at one in this local Mock; this
    /// policy is deliberately not exported to the public OpenAPI/Event Registry.
    public struct Delta: Decodable, Equatable, Sendable {
        public let turnID: String
        public let messageID: String
        public let sequence: Int
        public let textDelta: String

        private enum CodingKeys: String, CodingKey {
            case turnID = "turn_id", messageID = "message_id", sequence, textDelta = "text_delta"
        }

        public init(from decoder: Decoder) throws {
            let fields = try decoder.container(keyedBy: CodingKeys.self)
            turnID = try fields.decode(String.self, forKey: .turnID)
            messageID = try fields.decode(String.self, forKey: .messageID)
            sequence = try fields.decode(Int.self, forKey: .sequence)
            textDelta = try fields.decode(String.self, forKey: .textDelta)
            guard sequence > 0 else { throw InvalidValue.outsideLocalCandidate }
        }
    }

    /// A stream completion hint is not a committed message or a turn snapshot.
    public struct CompletedHint: Decodable, Equatable, Sendable {
        public let turnID: String
        public let messageID: String
        public let finalSequence: Int

        private enum CodingKeys: String, CodingKey {
            case turnID = "turn_id", messageID = "message_id", finalSequence = "final_sequence"
        }

        public init(from decoder: Decoder) throws {
            let fields = try decoder.container(keyedBy: CodingKeys.self)
            turnID = try fields.decode(String.self, forKey: .turnID)
            messageID = try fields.decode(String.self, forKey: .messageID)
            finalSequence = try fields.decode(Int.self, forKey: .finalSequence)
            guard finalSequence >= 0 else { throw InvalidValue.outsideLocalCandidate }
        }
    }

    public enum InvalidValue: Error { case outsideDraftContract, outsideLocalCandidate }

    private struct FieldKey: CodingKey {
        let stringValue: String
        let intValue: Int? = nil
        init?(stringValue: String) { self.stringValue = stringValue }
        init?(intValue: Int) { return nil }
    }

    /// An optional property may be absent, but the current schemas do not make
    /// its value nullable. decodeIfPresent would silently accept JSON null.
    private static func optional<T: Decodable, Key: CodingKey>(
        _ type: T.Type, _ key: Key, in fields: KeyedDecodingContainer<Key>
    ) throws -> T? {
        try fields.contains(key) ? fields.decode(type, forKey: key) : nil
    }

    private static func rejectUnexpectedKeys(_ decoder: Decoder, allowed: Set<String>) throws {
        let fields = try decoder.container(keyedBy: FieldKey.self)
        guard fields.allKeys.allSatisfy({ allowed.contains($0.stringValue) }) else {
            throw InvalidValue.outsideDraftContract
        }
    }
}
