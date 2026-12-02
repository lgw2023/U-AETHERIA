import Foundation
import CoreFoundation
#if canImport(FoundationNetworking)
import FoundationNetworking
#endif

public struct CoreResetVersions: Equatable, Encodable, Sendable {
    public let permission: Int
    public let conversation: Int
    public let generation: Int
    public let userSequence: Int

    enum CodingKeys: String, CodingKey {
        case permission = "expected_permission_version"
        case conversation = "expected_version"
        case generation = "expected_context_generation"
        case userSequence = "expected_user_seq"
    }

    fileprivate init(_ row: [String: Any]) throws {
        permission = try CoreHistoryWire.integer(row[CodingKeys.permission.rawValue], minimum: 1)
        conversation = try CoreHistoryWire.integer(row[CodingKeys.conversation.rawValue], minimum: 1)
        generation = try CoreHistoryWire.integer(row[CodingKeys.generation.rawValue], minimum: 1)
        userSequence = try CoreHistoryWire.integer(row[CodingKeys.userSequence.rawValue], minimum: 0)
    }

    fileprivate static let fields: Set<String> = [
        CodingKeys.permission.rawValue, CodingKeys.conversation.rawValue,
        CodingKeys.generation.rawValue, CodingKeys.userSequence.rawValue
    ]
}

public struct CoreResetPreview: Equatable, Sendable {
    public let scope: CorePreviewScope
    public let characterName: String
    public let title: String?
    public let number: Int
    public let pending: [String: Int]
    public let versions: CoreResetVersions
}

public struct CoreResetCommand: Equatable, Sendable {
    public let scope: CorePreviewScope
    public let requestKey: String
    public let versions: CoreResetVersions

    init(preview: CoreResetPreview, requestKey: String) throws {
        guard preview.scope.valid, CoreManagementCommand.identifier(requestKey),
              preview.versions.generation < Int.max else { throw CorePreviewError.invalidResponse }
        scope = preview.scope
        self.requestKey = requestKey
        versions = preview.versions
    }

    public func canReplay(in current: CorePreviewScope) -> Bool {
        current.valid && scope.sameAuthority(as: current)
    }
}

public struct CoreResetReceipt: Equatable, Encodable, Sendable {
    public let conversationID: String
    public let version: Int
    public let metadataRevision: Int
    public let state: String
    public let changed: Bool
    public let contextGeneration: Int
    public let contextBoundary: Int

    enum CodingKeys: String, CodingKey {
        case conversationID = "conversation_id"
        case version, state, changed
        case metadataRevision = "metadata_revision"
        case contextGeneration = "context_generation"
        case contextBoundary = "context_boundary"
    }
}

public struct CoreResetCurrent: Equatable, Encodable, Sendable {
    public let ownerID: String
    public let characterID: String
    public let conversationID: String
    public let number: Int
    public let title: String?
    public let state: String
    public let characterState: String
    public let version: Int
    public let metadataRevision: Int
    public let contextGeneration: Int
    public let contextBoundary: Int

    public var isActive: Bool { state == "active" && characterState == "active" }

    enum CodingKeys: String, CodingKey {
        case ownerID = "owner_id"
        case characterID = "character_id"
        case conversationID = "conversation_id"
        case number, title, state, version
        case characterState = "character_state"
        case metadataRevision = "metadata_revision"
        case contextGeneration = "context_generation"
        case contextBoundary = "context_boundary"
    }

    public func encode(to encoder: Encoder) throws {
        var values = encoder.container(keyedBy: CodingKeys.self)
        try values.encode(ownerID, forKey: .ownerID)
        try values.encode(characterID, forKey: .characterID)
        try values.encode(conversationID, forKey: .conversationID)
        try values.encode(number, forKey: .number)
        try values.encode(title, forKey: .title)
        try values.encode(state, forKey: .state)
        try values.encode(characterState, forKey: .characterState)
        try values.encode(version, forKey: .version)
        try values.encode(metadataRevision, forKey: .metadataRevision)
        try values.encode(contextGeneration, forKey: .contextGeneration)
        try values.encode(contextBoundary, forKey: .contextBoundary)
    }
}

public struct CoreResetResult: Equatable, Sendable {
    public let scope: CorePreviewScope
    public let requestKey: String
    public let receipt: CoreResetReceipt
    public let current: CoreResetCurrent
}

enum CoreResetWire {
    private static let scopeFields: Set<String> = ["owner_id", "character_id", "conversation_id"]
    private static let pendingStates: Set<String> = ["queued", "dispatching", "running", "cancelling", "unknown"]

    private static func matches(_ row: [String: Any], _ scope: CorePreviewScope) -> Bool {
        row["owner_id"] as? String == scope.ownerID && row["character_id"] as? String == scope.characterID
            && row["conversation_id"] as? String == scope.conversationID
    }

    private static func title(_ value: Any?) throws -> String? {
        if value is NSNull { return nil }
        guard let title = value as? String, CoreManagementCommand.validTitle(title),
              !title.isEmpty, CoreManagementCommand.canonicalTitle(title) == title
        else { throw CorePreviewError.invalidResponse }
        return title
    }

    static func preview(_ data: Data, scope: CorePreviewScope) throws -> CoreResetPreview {
        let envelope = try CoreManagementWire.envelope(data, scope: scope, fields: ["preview"])
        guard let row = envelope["preview"] as? [String: Any], matches(row, scope),
              let name = row["character_name"] as? String, !name.isEmpty, name.utf8.count <= 1024,
              let pending = row["pending"] as? [String: Any], Set(pending.keys).isSubset(of: pendingStates)
        else { throw CorePreviewError.invalidResponse }
        try CoreHistoryWire.keys(row, scopeFields.union(CoreResetVersions.fields)
            .union(["character_name", "title", "number", "pending"]))
        let counts = try pending.mapValues { try CoreHistoryWire.integer($0, minimum: 1) }
        guard counts.values.reduce(0, { $0.addingReportingOverflow($1).overflow ? Int.max : $0 + $1 }) < Int.max
        else { throw CorePreviewError.invalidResponse }
        return .init(scope: scope, characterName: name, title: try title(row["title"]),
                     number: try CoreHistoryWire.integer(row["number"], minimum: 1),
                     pending: counts, versions: try CoreResetVersions(row))
    }

    static func result(_ data: Data, scope: CorePreviewScope, command: CoreResetCommand) throws -> CoreResetResult {
        let envelope = try CoreManagementWire.envelope(data, scope: scope, fields: ["request_key", "receipt", "current"])
        guard command.canReplay(in: scope), envelope["request_key"] as? String == command.requestKey,
              let raw = envelope["receipt"] as? [String: Any], let row = envelope["current"] as? [String: Any],
              raw["conversation_id"] as? String == scope.conversationID, raw["state"] as? String == "active",
              let flag = raw["changed"] as? NSNumber, CFGetTypeID(flag) == CFBooleanGetTypeID(), flag.boolValue,
              matches(row, scope), let state = row["state"] as? String, ["active", "archived"].contains(state),
              let characterState = row["character_state"] as? String, ["active", "archived"].contains(characterState)
        else { throw CorePreviewError.invalidResponse }
        try CoreHistoryWire.keys(raw, ["conversation_id", "version", "metadata_revision", "state", "changed",
                                      "context_generation", "context_boundary"])
        try CoreHistoryWire.keys(row, scopeFields.union(["number", "title", "state", "character_state", "version",
                                                         "metadata_revision", "context_generation", "context_boundary"]))
        let receipt = CoreResetReceipt(conversationID: scope.conversationID,
            version: try CoreHistoryWire.integer(raw["version"], minimum: 1),
            metadataRevision: try CoreHistoryWire.integer(raw["metadata_revision"], minimum: 1),
            state: "active", changed: true,
            contextGeneration: try CoreHistoryWire.integer(raw["context_generation"], minimum: 1),
            contextBoundary: try CoreHistoryWire.integer(raw["context_boundary"], minimum: 0))
        let current = CoreResetCurrent(ownerID: scope.ownerID, characterID: scope.characterID,
            conversationID: scope.conversationID, number: try CoreHistoryWire.integer(row["number"], minimum: 1),
            title: try title(row["title"]), state: state, characterState: characterState,
            version: try CoreHistoryWire.integer(row["version"], minimum: 1),
            metadataRevision: try CoreHistoryWire.integer(row["metadata_revision"], minimum: 1),
            contextGeneration: try CoreHistoryWire.integer(row["context_generation"], minimum: 1),
            contextBoundary: try CoreHistoryWire.integer(row["context_boundary"], minimum: 0))
        guard receipt.version == command.versions.conversation,
              receipt.contextGeneration - 1 == command.versions.generation,
              receipt.contextBoundary == command.versions.userSequence,
              current.version >= receipt.version, current.metadataRevision >= receipt.metadataRevision,
              current.contextGeneration >= receipt.contextGeneration, current.contextBoundary >= receipt.contextBoundary,
              current.version != receipt.version || current.state == receipt.state,
              current.contextGeneration != receipt.contextGeneration || current.contextBoundary == receipt.contextBoundary
        else { throw CorePreviewError.invalidResponse }
        return .init(scope: scope, requestKey: command.requestKey, receipt: receipt, current: current)
    }
}

public protocol CoreContextResetTransporting: Sendable {
    func preview(scope: CorePreviewScope) async throws -> CoreResetPreview
    func execute(scope: CorePreviewScope, command: CoreResetCommand) async throws -> CoreResetResult
}

public struct CoreContextResetTransport: CoreContextResetTransporting {
    private let configuration: CorePreviewConfiguration

    public init(configuration: CorePreviewConfiguration) { self.configuration = configuration }

    public func preview(scope: CorePreviewScope) async throws -> CoreResetPreview {
        let data = try await request("reset-preview", scope: scope, command: nil)
        return try CoreResetWire.preview(data, scope: scope)
    }

    public func execute(scope: CorePreviewScope, command: CoreResetCommand) async throws -> CoreResetResult {
        guard command.canReplay(in: scope) else { throw CorePreviewError.invalidResponse }
        let data = try await request("reset", scope: scope, command: command)
        return try CoreResetWire.result(data, scope: scope, command: command)
    }

    private func request(_ path: String, scope: CorePreviewScope, command: CoreResetCommand?) async throws -> Data {
        guard scope.valid, scope.bridgeID == configuration.bridgeID else { throw CorePreviewError.invalidResponse }
        var body: [String: Any] = ["bridge_id": scope.bridgeID, "core_generation": scope.coreGeneration,
                                   "character_id": scope.characterID, "conversation_id": scope.conversationID]
        if let command {
            body["request_key"] = command.requestKey
            body["expected_permission_version"] = command.versions.permission
            body["expected_version"] = command.versions.conversation
            body["expected_context_generation"] = command.versions.generation
            body["expected_user_seq"] = command.versions.userSequence
        }
        let url = configuration.baseURL.appendingPathComponent("ios09").appendingPathComponent(path)
        var request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 6)
        request.httpMethod = "POST"
        request.setValue("Bearer \(configuration.token)", forHTTPHeaderField: "Authorization")
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONSerialization.data(withJSONObject: body, options: [.sortedKeys])
        let (data, response) = try await CorePreviewBoundedRequest().run(request, makeConfiguration: { .ephemeral })
        guard response.statusCode == 200 else {
            if let object = try? CoreHistoryWire.object(data), Set(object.keys) == ["error"],
               let error = object["error"] as? [String: Any], Set(error.keys) == ["code"],
               let code = error["code"] as? String, response.statusCode == 409,
               ["version_conflict", "id_conflict", "archived", "unsupported_context_reset", "context_reset_disabled"].contains(code) {
                throw CorePreviewError.server(status: response.statusCode, code: code)
            }
            throw CoreConversationsWire.serverCode(data, status: response.statusCode)
        }
        return data
    }
}
