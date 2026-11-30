import Foundation

/// Configuration for the private IOS-04 development bridge, not production pairing.
public struct CorePreviewConfiguration: Equatable, Sendable {
    public let baseURL: URL
    public let token: String
    public let bridgeID: String

    public init(base64Encoded value: String) throws {
        guard value.utf8.count <= 8_192, let data = Data(base64Encoded: value),
              let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              Set(object.keys) == ["base_url", "token", "bridge_id"],
              let address = object["base_url"] as? String,
              let token = object["token"] as? String,
              let bridgeID = object["bridge_id"] as? String,
              let url = URL(string: address) else { throw CorePreviewError.invalidConfiguration }
        try self.init(baseURL: url, token: token, bridgeID: bridgeID)
    }

    public init(baseURL: URL, token: String, bridgeID: String) throws {
        guard let parts = URLComponents(url: baseURL, resolvingAgainstBaseURL: false),
              parts.scheme == "http", parts.host == "127.0.0.1",
              let port = parts.port, (1...65_535).contains(port),
              parts.path.isEmpty, parts.user == nil, parts.password == nil,
              parts.query == nil, parts.fragment == nil,
              baseURL.absoluteString == "http://127.0.0.1:\(port)",
              (32...128).contains(token.utf8.count), Self.safeIdentifier(token),
              (16...128).contains(bridgeID.utf8.count), Self.safeIdentifier(bridgeID)
        else { throw CorePreviewError.invalidConfiguration }
        self.baseURL = baseURL
        self.token = token
        self.bridgeID = bridgeID
    }

    static func safeIdentifier(_ value: String) -> Bool {
        !value.isEmpty && value.utf8.count <= 128 && value.utf8.allSatisfy {
            (48...57).contains($0) || (65...90).contains($0) || (97...122).contains($0)
                || $0 == 45 || $0 == 95
        }
    }
}

public enum CorePreviewError: Error, Equatable, Sendable {
    case invalidConfiguration, invalidResponse, responseTooLarge, transport
    case server(status: Int, code: String)

    public var code: String {
        switch self {
        case .invalidConfiguration: return "invalid_configuration"
        case .invalidResponse: return "invalid_response"
        case .responseTooLarge: return "response_too_large"
        case .transport: return "transport"
        case .server(_, let code): return code
        }
    }
}

/// Core's process generation is distinct from the client's callback lease.
public struct CorePreviewScope: Equatable, Sendable {
    public let bridgeID: String
    public let coreGeneration: String
    public let ownerID: String
    public let characterID: String
    public let conversationID: String

    public init(bridgeID: String, coreGeneration: String, ownerID: String,
                characterID: String, conversationID: String) {
        self.bridgeID = bridgeID
        self.coreGeneration = coreGeneration
        self.ownerID = ownerID
        self.characterID = characterID
        self.conversationID = conversationID
    }

    func sameAuthority(as other: Self) -> Bool {
        bridgeID == other.bridgeID && ownerID == other.ownerID
            && characterID == other.characterID && conversationID == other.conversationID
    }

    var valid: Bool {
        [bridgeID, coreGeneration, ownerID, characterID, conversationID]
            .allSatisfy(CorePreviewConfiguration.safeIdentifier)
    }
}

/// These fields are mapped from the existing M0 `get` response.
public struct CorePreviewOperation: Decodable, Equatable, Sendable {
    public let id: String
    public let turnID: String
    public let turnState: String
    public let response: String?
    public let effectState: String?

    enum CodingKeys: String, CodingKey {
        case id, turnID = "turn_id", turnState = "turn_state", response, effectState = "effect_state"
    }

    public init(id: String, turnID: String, turnState: String, response: String?, effectState: String?) {
        self.id = id
        self.turnID = turnID
        self.turnState = turnState
        self.response = response
        self.effectState = effectState
    }

    public init(from decoder: Decoder) throws {
        let values = try decoder.container(keyedBy: CodingKeys.self)
        id = try values.decode(String.self, forKey: .id)
        turnID = try values.decode(String.self, forKey: .turnID)
        turnState = try values.decode(String.self, forKey: .turnState)
        // Required nullable fields are not interchangeable with missing fields.
        response = try values.decode(String?.self, forKey: .response)
        effectState = try values.decode(String?.self, forKey: .effectState)
    }

    var valid: Bool {
        CorePreviewConfiguration.safeIdentifier(id) && CorePreviewConfiguration.safeIdentifier(turnID)
            && CorePreviewConfiguration.safeIdentifier(turnState)
            && (response.map(CorePreviewWire.boundedText) ?? true)
            && (effectState.map(CorePreviewConfiguration.safeIdentifier) ?? true)
    }
}

public struct CorePreviewPrefix: Decodable, Equatable, Sendable {
    public let text: String
    public let cursor: Int

    public init(text: String, cursor: Int) {
        self.text = text
        self.cursor = cursor
    }
}

public struct CorePreviewEnvelope: Decodable, Equatable, Sendable {
    public let protocolVersion: Int
    public let bridgeID: String
    public let coreGeneration: String
    public let ownerID: String
    public let characterID: String
    public let conversationID: String
    public let displayName: String?
    public let operation: CorePreviewOperation?
    public let prefix: CorePreviewPrefix?
    /// The actual M0 cancellation receipt. No separate cancellation ID exists.
    public let accepted: Bool?

    enum CodingKeys: String, CodingKey {
        case protocolVersion = "protocol", bridgeID = "bridge_id", coreGeneration = "core_generation"
        case ownerID = "owner_id", characterID = "character_id", conversationID = "conversation_id"
        case displayName = "display_name", operation, prefix, accepted
    }

    public init(scope: CorePreviewScope, displayName: String? = nil,
                operation: CorePreviewOperation? = nil, prefix: CorePreviewPrefix? = nil,
                accepted: Bool? = nil) {
        protocolVersion = 1
        bridgeID = scope.bridgeID
        coreGeneration = scope.coreGeneration
        ownerID = scope.ownerID
        characterID = scope.characterID
        conversationID = scope.conversationID
        self.displayName = displayName
        self.operation = operation
        self.prefix = prefix
        self.accepted = accepted
    }

    public var scope: CorePreviewScope {
        .init(bridgeID: bridgeID, coreGeneration: coreGeneration, ownerID: ownerID,
              characterID: characterID, conversationID: conversationID)
    }
}

enum CorePreviewWire {
    static let maximumBytes = 131_072
    private static let safeErrorCodes: Set<String> = [
        "invalid_request", "invalid_cursor", "not_found", "id_conflict", "queue_full", "archived", "stale_owner",
        "persistence_failed", "unavailable", "stopping", "core_rejected", "core_unavailable",
        "core_identity_mismatch", "bridge_unavailable", "bridge_busy", "stale_core",
        "scope_mismatch", "unauthorized", "invalid_origin", "request_too_large",
        "response_too_large", "unsupported_content_type", "method_not_allowed", "unsupported_history_search",
        "invalid_core_search", "invalid_core_location"
    ]
    enum Kind { case session, operation, cancellation }

    static func boundedText(_ text: String) -> Bool {
        text.utf8.count <= 65_536 && text.unicodeScalars.count <= 16_384
    }

    static func decode(_ data: Data, kind: Kind, bridgeID: String) throws -> CorePreviewEnvelope {
        guard data.count <= maximumBytes else { throw CorePreviewError.responseTooLarge }
        do {
            guard let object = try JSONSerialization.jsonObject(with: data) as? [String: Any]
            else { throw CorePreviewError.invalidResponse }
            var keys: Set<String> = ["protocol", "bridge_id", "core_generation", "owner_id", "character_id", "conversation_id"]
            switch kind {
            case .session: keys.insert("display_name")
            case .operation: keys.formUnion(["operation", "prefix"])
            case .cancellation: keys.formUnion(["operation", "prefix", "accepted"])
            }
            guard Set(object.keys) == keys else { throw CorePreviewError.invalidResponse }
            let reply = try JSONDecoder().decode(CorePreviewEnvelope.self, from: data)
            guard reply.protocolVersion == 1, reply.bridgeID == bridgeID, reply.scope.valid
            else { throw CorePreviewError.invalidResponse }
            switch kind {
            case .session:
                guard let name = reply.displayName, !name.isEmpty, name.utf8.count <= 1_024
                else { throw CorePreviewError.invalidResponse }
            case .operation, .cancellation:
                guard let operation = reply.operation, operation.valid else { throw CorePreviewError.invalidResponse }
                if let prefix = reply.prefix {
                    guard prefix.cursor >= 0, boundedText(prefix.text) else { throw CorePreviewError.invalidResponse }
                }
                if case .cancellation = kind, reply.accepted == nil { throw CorePreviewError.invalidResponse }
            }
            return reply
        } catch let error as CorePreviewError { throw error }
        catch { throw CorePreviewError.invalidResponse }
    }

    static func serverCode(_ data: Data, status: Int) -> CorePreviewError {
        if let root = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
           let error = root["error"] as? [String: Any], let code = error["code"] as? String,
           safeErrorCodes.contains(code) {
            return .server(status: status, code: code)
        }
        return .server(status: status, code: "http_error")
    }
}
